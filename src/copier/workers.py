from __future__ import annotations

import time
from multiprocessing import Queue
from multiprocessing.synchronize import Event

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


def master_loop(master_payload: dict, slave_queues: dict[str, Queue], log_queue: Queue, stop: Event) -> None:
    master = MasterAccount.model_validate(master_payload)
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
        return

    try:
        while not stop.is_set():
            started = time.perf_counter()
            positions = session.positions()
            connected = positions is not None and session.connected
            events = tracker.update(positions)
            open_tickets = {p.ticket for p in (positions or [])}
            history: set[int] = set()
            if any(e.kind == "close" for e in events):
                history = session.history_closed_tickets()
            for event in events:
                payload = {
                    "event": event.model_dump(),
                    "open_tickets": list(open_tickets),
                    "history_closed": list(history),
                    "connected": connected,
                }
                for q in slave_queues.values():
                    try:
                        q.put(payload, timeout=0.2)
                    except Exception:
                        pass
            elapsed = time.perf_counter() - started
            time.sleep(max(0.0, poll - elapsed))
    finally:
        session.shutdown()
        _log(log_queue, LogEvent(ts=time.time(), level="info", master_id=master.id, message="Master worker stopped"))


def slave_loop(master_id: str, slave_payload: dict, event_queue: Queue, log_queue: Queue, stop: Event) -> None:
    slave = SlaveAccount.model_validate(slave_payload)
    tickets = TicketStore()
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
        return

    def emit(event: LogEvent) -> None:
        _log(log_queue, event)

    executor = SlaveExecutor(master_id, slave, session, tickets, emit)
    try:
        while not stop.is_set():
            try:
                payload = event_queue.get(timeout=0.05)
            except Exception:
                continue
            event = CopyEvent.model_validate(payload["event"])
            executor.apply(
                event,
                history_closed=set(payload.get("history_closed") or []),
                open_master=set(payload.get("open_tickets") or []),
                connected=bool(payload.get("connected")),
            )
    finally:
        session.shutdown()
        _log(
            log_queue,
            LogEvent(ts=time.time(), level="info", master_id=master_id, slave_id=slave.id, message="Slave worker stopped"),
        )
