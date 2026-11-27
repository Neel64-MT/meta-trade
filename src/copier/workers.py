from __future__ import annotations

import time
import uuid
from multiprocessing import Queue
from multiprocessing.synchronize import Event

from copier.db import CopierDB
from copier.engine import MasterTracker
from copier.executor import SlaveExecutor
from copier.models import CopyEvent, LogEvent, MasterAccount, SlaveAccount
from copier.session_factory import open_broker_session
from copier.tickets import TicketStore


def _log(queue: Queue, event: LogEvent) -> None:
    try:
        queue.put(event.model_dump(), timeout=0.2)
    except Exception:
        pass


def _link(queue: Queue, master_id: str, slave_id: str, state: str, label: str = "") -> None:
    try:
        queue.put(
            {
                "type": "link",
                "master_id": master_id,
                "slave_id": slave_id,
                "state": state,
                "label": label,
            },
            timeout=0.2,
        )
    except Exception:
        pass


def _positions(queue: Queue, master_id: str, positions: list) -> None:
    try:
        queue.put(
            {
                "type": "positions",
                "master_id": master_id,
                "positions": [p.model_dump() if hasattr(p, "model_dump") else p for p in positions],
            },
            timeout=0.2,
        )
    except Exception:
        pass


def master_loop(master_payload: dict, slave_queues, log_queue: Queue, stop: Event) -> None:
    master = MasterAccount.model_validate({**master_payload, "slaves": master_payload.get("slaves") or []})
    db = CopierDB()
    unfinished = db.unfinished_count()
    if unfinished:
        _log(
            log_queue,
            LogEvent(
                ts=time.time(),
                level="info",
                master_id=master.id,
                message=f"{unfinished} unfinished copy event(s) in SQLite (no blind replay)",
            ),
        )
    _link(log_queue, master.id, "", "connecting", "Connecting")
    session, err = open_broker_session(master.login, master.password, master.server, master.mt5_path or "")
    tracker = MasterTracker(master_id=master.id, copy_existing=master.copy_existing)
    poll = max(master.poll_ms, 20) / 1000.0
    _log(
        log_queue,
        LogEvent(
            ts=time.time(),
            level="error" if err else "ok",
            master_id=master.id,
            message=err or f"Master connected {session.account_label()}",
        ),
    )
    if err or session is None:
        _link(log_queue, master.id, "", "error", err or "Connect failed")
        return

    _link(log_queue, master.id, "", "connected", session.account_label())
    last_pos_push = 0.0
    last_catchup = 0.0
    seq = 0
    try:
        while not stop.is_set():
            started = time.perf_counter()
            positions = session.positions()
            connected = positions is not None and session.connected
            events = tracker.update(positions)
            open_tickets = {p.ticket for p in (positions or [])}
            # Never fetch deal history on the close hot path — get_history can take
            # tens of seconds and delays every slave exit (money risk). Live book
            # absence while connected is enough for should_close().
            payload_base = {
                "open_tickets": list(open_tickets),
                "history_closed": [],
                "connected": connected,
            }
            try:
                # Prefer key lookup — Manager.dict.values() can be flaky across proxies.
                q_keys = list(slave_queues.keys())
                queues = [slave_queues[k] for k in q_keys]
            except Exception:
                queues = []

            def _dispatch(event: CopyEvent, event_id: str, *, log_ok: bool) -> None:
                dumped = event.model_dump()
                try:
                    inserted = db.insert_event(
                        event_id=event_id,
                        master_id=master.id,
                        master_ticket=event.master_ticket,
                        kind=event.kind,
                        symbol=event.symbol,
                        side=int(event.type),
                        volume=float(event.volume),
                        sl=float(event.sl),
                        tp=float(event.tp),
                        payload=dumped,
                        seq=seq,
                    )
                except Exception as exc:
                    _log(
                        log_queue,
                        LogEvent(
                            ts=time.time(),
                            level="error",
                            master_id=master.id,
                            message=f"Event insert failed (will retry): {exc}",
                            kind=event.kind,
                        ),
                    )
                    return
                if not inserted:
                    return
                if log_ok:
                    side = "sell" if int(event.type) == 1 else "buy"
                    if event.kind == "open":
                        msg = f"Opened {side} {event.symbol} {event.volume} ticket {event.master_ticket}"
                    elif event.kind == "close":
                        msg = f"Closed {side} {event.symbol} ticket {event.master_ticket}"
                    elif event.kind == "partial":
                        msg = f"Partial close {event.symbol} {event.closed_volume} ticket {event.master_ticket}"
                    else:
                        msg = f"Modified SL/TP {event.sl}/{event.tp} on {event.symbol} ticket {event.master_ticket}"
                    _log(
                        log_queue,
                        LogEvent(
                            ts=time.time(),
                            level="ok",
                            master_id=master.id,
                            message=msg,
                            kind=event.kind,
                        ),
                    )
                if not queues:
                    try:
                        db.set_event_status(event_id, "failed")
                    except Exception:
                        pass
                    _log(
                        log_queue,
                        LogEvent(
                            ts=time.time(),
                            level="error",
                            master_id=master.id,
                            message=f"No slave queue — {event.kind} {event.master_ticket} not delivered",
                            kind=event.kind,
                        ),
                    )
                    return
                payload = {"event": dumped, "event_id": event_id, **payload_base}
                delivered = False
                for q in queues:
                    try:
                        q.put(payload, timeout=1.0)
                        delivered = True
                    except Exception as exc:
                        _log(
                            log_queue,
                            LogEvent(
                                ts=time.time(),
                                level="error",
                                master_id=master.id,
                                message=f"Queue put failed for {event.kind} {event.master_ticket}: {exc}",
                                kind=event.kind,
                            ),
                        )
                if delivered and event.kind == "open":
                    _log(
                        log_queue,
                        LogEvent(
                            ts=time.time(),
                            level="info",
                            master_id=master.id,
                            message=f"Queued open {event.symbol} ticket {event.master_ticket} → {len(queues)} slave(s)",
                            kind=event.kind,
                        ),
                    )
                if not delivered:
                    try:
                        db.set_event_status(event_id, "failed")
                    except Exception:
                        pass
                    _log(
                        log_queue,
                        LogEvent(
                            ts=time.time(),
                            level="error",
                            master_id=master.id,
                            message=f"Slave queue full — {event.kind} {event.master_ticket} will retry",
                            kind=event.kind,
                        ),
                    )

            for event in events:
                seq += 1
                if event.kind in ("open", "close"):
                    event_id = f"{master.id}:{event.master_ticket}:{event.kind}"
                else:
                    event_id = f"{master.id}:{event.master_ticket}:{event.kind}:{seq}:{uuid.uuid4().hex[:8]}"
                _dispatch(event, event_id, log_ok=True)

            # Catch-up: live master positions that never reached success must be re-sent.
            # Fixes zombie masters that insert then die before the slave reads the queue.
            now = time.time()
            if connected and positions and (now - last_catchup) >= 1.0:
                last_catchup = now
                for pos in positions:
                    event_id = f"{master.id}:{pos.ticket}:open"
                    row = db.get_event(event_id)
                    status = (row or {}).get("status") if row else None
                    age = now - float((row or {}).get("created_at") or 0)
                    if status == "success":
                        continue
                    if status == "pending" and age < 2.0:
                        continue
                    if status == "processing" and age < 5.0:
                        continue
                    # Force reclaim so insert_event can re-queue a stuck open.
                    if status in ("pending", "processing"):
                        try:
                            db.set_event_status(event_id, "failed")
                        except Exception:
                            pass
                    seq += 1
                    catch = CopyEvent(
                        kind="open",
                        master_id=master.id,
                        master_ticket=pos.ticket,
                        symbol=pos.symbol,
                        type=pos.type,
                        volume=pos.volume,
                        sl=pos.sl,
                        tp=pos.tp,
                        detected_at=time.perf_counter(),
                    )
                    _dispatch(catch, event_id, log_ok=status in (None, "failed"))

            if now - last_pos_push >= 1.0:
                last_pos_push = now
                _positions(log_queue, master.id, positions or [])
            elapsed = time.perf_counter() - started
            time.sleep(max(0.0, poll - elapsed))
    finally:
        session.shutdown()
        _link(log_queue, master.id, "", "idle", "Stopped")
        _positions(log_queue, master.id, [])
        _log(log_queue, LogEvent(ts=time.time(), level="info", master_id=master.id, message="Master worker stopped"))


def slave_loop(master_id: str, slave_payload: dict, event_queue: Queue, log_queue: Queue, stop: Event) -> None:
    slave = SlaveAccount.model_validate(slave_payload)
    tickets = TicketStore()
    db = tickets.db
    _link(log_queue, master_id, slave.id, "connecting", "Connecting")
    session, err = open_broker_session(slave.login, slave.password, slave.server, slave.mt5_path or "")
    _log(
        log_queue,
        LogEvent(
            ts=time.time(),
            level="error" if err else "ok",
            master_id=master_id,
            slave_id=slave.id,
            message=err or f"Slave connected {session.account_label()}",
        ),
    )
    if err or session is None:
        _link(log_queue, master_id, slave.id, "error", err or "Connect failed")
        return

    _link(log_queue, master_id, slave.id, "connected", session.account_label())

    def emit(event: LogEvent) -> None:
        _log(log_queue, event)

    executor = SlaveExecutor(master_id, slave, session, tickets, emit)

    def _safe_status(event_id: str, status: str) -> None:
        if not event_id:
            return
        try:
            db.set_event_status(event_id, status)
        except Exception:
            # Never let SQLite contention kill the slave — copying must continue.
            pass

    try:
        while not stop.is_set():
            try:
                payload = event_queue.get(timeout=0.05)
            except Exception:
                continue
            event = CopyEvent.model_validate(payload["event"])
            event_id = str(payload.get("event_id") or "")
            _safe_status(event_id, "processing")
            try:
                ok = executor.apply(
                    event,
                    history_closed=set(payload.get("history_closed") or []),
                    open_master=set(payload.get("open_tickets") or []),
                    connected=bool(payload.get("connected")),
                )
                _safe_status(event_id, "success" if ok is not False else "failed")
            except Exception as exc:
                _safe_status(event_id, "failed")
                _log(
                    log_queue,
                    LogEvent(
                        ts=time.time(),
                        level="error",
                        master_id=master_id,
                        slave_id=slave.id,
                        message=f"Event failed: {exc}",
                        kind=event.kind,
                    ),
                )
    finally:
        session.shutdown()
        _link(log_queue, master_id, slave.id, "idle", "Stopped")
        _log(
            log_queue,
            LogEvent(ts=time.time(), level="info", master_id=master_id, slave_id=slave.id, message="Slave worker stopped"),
        )
