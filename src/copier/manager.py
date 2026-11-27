from __future__ import annotations

import json
import multiprocessing as mp
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from copier.db import CopierDB
from copier.models import LogEvent, MasterAccount, SlaveAccount
from copier.store import ConfigStore
from copier.workers import master_loop, slave_loop


def _master_fp(master: MasterAccount) -> str:
    return json.dumps(
        {
            "server": master.server,
            "login": master.login,
            "password": master.password,
            "mt5_path": master.mt5_path,
            "copy_existing": master.copy_existing,
            "poll_ms": master.poll_ms,
        },
        sort_keys=True,
    )


def _slave_fp(slave: SlaveAccount) -> str:
    return json.dumps(
        {
            "server": slave.server,
            "login": slave.login,
            "password": slave.password,
            "mt5_path": slave.mt5_path,
            "dry_run": slave.dry_run,
            "lot_multiplier": slave.lot_multiplier,
            "max_lot": slave.max_lot,
            "reverse": slave.reverse,
            "risk_percent": slave.risk_percent,
            "symbol_maps": [m.model_dump() for m in slave.symbol_maps],
        },
        sort_keys=True,
    )


def _link_key(master_id: str, slave_id: str = "") -> str:
    return f"{master_id}:{slave_id}" if slave_id else master_id


@dataclass
class _SlaveRuntime:
    stop: Any
    process: Any
    queue: Any
    fingerprint: str


@dataclass
class _MasterRuntime:
    stop: Any
    process: Any
    slave_queues: Any
    fingerprint: str
    slaves: dict[str, _SlaveRuntime] = field(default_factory=dict)


@dataclass
class CopierManager:
    store: ConfigStore
    logs: deque = field(default_factory=lambda: deque(maxlen=500))
    running: bool = False
    links: dict = field(default_factory=dict)
    positions: dict = field(default_factory=dict)
    _ctx: mp.context.BaseContext = field(default_factory=lambda: mp.get_context("spawn"))
    _masters: dict[str, _MasterRuntime] = field(default_factory=dict)
    _log_queue: mp.Queue | None = None
    _reader: threading.Thread | None = None
    _mp_manager: Any = None
    _subs: list = field(default_factory=list)
    _sub_lock: threading.Lock = field(default_factory=threading.Lock)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=300)
        with self._sub_lock:
            self._subs.append(q)
        q.put_nowait({"type": "status", "running": self.running, "workers": self._worker_count()})
        if self.links:
            q.put_nowait({"type": "links", "links": dict(self.links)})
        for master_id, positions in self.positions.items():
            q.put_nowait({"type": "positions", "master_id": master_id, "positions": positions})
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._sub_lock:
            self._subs = [s for s in self._subs if s is not q]

    def _broadcast(self, payload: dict) -> None:
        with self._sub_lock:
            targets = list(self._subs)
        dead = []
        for q in targets:
            try:
                q.put_nowait(payload)
            except queue.Full:
                dead.append(q)
        for q in dead:
            self.unsubscribe(q)

    def _push_log(self, item: dict) -> None:
        self.logs.appendleft(item)
        self._broadcast({"type": "log", "event": item})

    def _worker_count(self) -> int:
        total = 0
        for runtime in self._masters.values():
            total += 1 + len(runtime.slaves)
        return total

    def _push_status(self) -> None:
        self._broadcast({"type": "status", "running": self.running, "workers": self._worker_count()})

    def _set_link(self, master_id: str, slave_id: str, state: str, label: str = "") -> None:
        key = _link_key(master_id, slave_id)
        payload = {"state": state, "label": label, "master_id": master_id, "slave_id": slave_id}
        self.links[key] = payload
        self._broadcast({"type": "link", **payload})

    def _handle_link(self, item: dict) -> None:
        master_id = str(item.get("master_id") or "")
        slave_id = str(item.get("slave_id") or "")
        state = str(item.get("state") or "idle")
        label = str(item.get("label") or "")
        if not master_id:
            return
        self._set_link(master_id, slave_id, state, label)

    def _handle_positions(self, item: dict) -> None:
        master_id = str(item.get("master_id") or "")
        if not master_id:
            return
        positions = item.get("positions") or []
        self.positions[master_id] = positions
        self._broadcast({"type": "positions", "master_id": master_id, "positions": positions})

    def _ensure_infra(self) -> None:
        if self._log_queue is None:
            self._log_queue = self._ctx.Queue()
        if self._mp_manager is None:
            self._mp_manager = self._ctx.Manager()
        if self._reader is None or not self._reader.is_alive():
            self._reader = threading.Thread(target=self._drain_logs, daemon=True)
            self._reader.start()

    def _stop_process(self, stop: Any, process: Any, timeout: float = 3.0) -> None:
        try:
            stop.set()
        except Exception:
            pass
        if process is None:
            return
        process.join(timeout=timeout)
        if process.is_alive():
            process.terminate()
            process.join(timeout=1)
        if process.is_alive():
            try:
                process.kill()
            except Exception:
                pass
            process.join(timeout=1)

    def _start_slave(self, master_id: str, slave: SlaveAccount, runtime: _MasterRuntime) -> None:
        assert self._log_queue is not None
        assert self._mp_manager is not None
        # Manager.Queue proxies can live in Manager.dict and be seen by a running master.
        # Plain ctx.Queue cannot — on Windows spawn that raises RuntimeError.
        q = self._mp_manager.Queue()
        stop = self._ctx.Event()
        self._set_link(master_id, slave.id, "connecting", "Connecting")
        process = self._ctx.Process(
            target=slave_loop,
            args=(master_id, slave.model_dump(), q, self._log_queue, stop),
            name=f"slave-{slave.id}",
            daemon=True,
        )
        process.start()
        runtime.slave_queues[slave.id] = q
        runtime.slaves[slave.id] = _SlaveRuntime(stop=stop, process=process, queue=q, fingerprint=_slave_fp(slave))

    def _stop_slave(self, master_id: str, slave_id: str, runtime: _MasterRuntime) -> None:
        slave_rt = runtime.slaves.pop(slave_id, None)
        try:
            runtime.slave_queues.pop(slave_id, None)
        except Exception:
            pass
        if slave_rt is not None:
            self._stop_process(slave_rt.stop, slave_rt.process)
        self._set_link(master_id, slave_id, "idle", "Stopped")

    def _start_master(self, master: MasterAccount) -> None:
        assert self._log_queue is not None
        assert self._mp_manager is not None
        slave_queues = self._mp_manager.dict()
        stop = self._ctx.Event()
        runtime = _MasterRuntime(
            stop=stop,
            process=None,
            slave_queues=slave_queues,
            fingerprint=_master_fp(master),
            slaves={},
        )
        for slave in master.slaves:
            self._start_slave(master.id, slave, runtime)
        self._set_link(master.id, "", "connecting", "Connecting")
        process = self._ctx.Process(
            target=master_loop,
            args=(master.model_dump(exclude={"slaves"}), slave_queues, self._log_queue, stop),
            name=f"master-{master.id}",
            daemon=True,
        )
        process.start()
        runtime.process = process
        self._masters[master.id] = runtime

    def _stop_master(self, master_id: str) -> None:
        runtime = self._masters.pop(master_id, None)
        if runtime is None:
            return
        for slave_id in list(runtime.slaves):
            self._stop_slave(master_id, slave_id, runtime)
        self._stop_process(runtime.stop, runtime.process)
        self.positions.pop(master_id, None)
        self._set_link(master_id, "", "idle", "Stopped")
        self._broadcast({"type": "positions", "master_id": master_id, "positions": []})

    def _restart_master_process(self, master: MasterAccount) -> None:
        runtime = self._masters.get(master.id)
        if runtime is None:
            self._start_master(master)
            return
        self._stop_process(runtime.stop, runtime.process)
        runtime.stop = self._ctx.Event()
        runtime.fingerprint = _master_fp(master)
        self._set_link(master.id, "", "connecting", "Connecting")
        assert self._log_queue is not None
        process = self._ctx.Process(
            target=master_loop,
            args=(master.model_dump(exclude={"slaves"}), runtime.slave_queues, self._log_queue, runtime.stop),
            name=f"master-{master.id}",
            daemon=True,
        )
        process.start()
        runtime.process = process

    def _reconcile_slaves(self, master: MasterAccount) -> None:
        runtime = self._masters.get(master.id)
        if runtime is None:
            self._start_master(master)
            return
        desired = {s.id: s for s in master.slaves}
        for slave_id in list(runtime.slaves):
            if slave_id not in desired:
                self._stop_slave(master.id, slave_id, runtime)
        for slave_id, slave in desired.items():
            existing = runtime.slaves.get(slave_id)
            fp = _slave_fp(slave)
            if existing is None:
                self._start_slave(master.id, slave, runtime)
            elif existing.fingerprint != fp:
                self._stop_slave(master.id, slave_id, runtime)
                self._start_slave(master.id, slave, runtime)

    def start(self) -> None:
        cfg = self.store.get()
        if not cfg.masters:
            raise RuntimeError("Add at least one master account first")
        if not any(master.slaves for master in cfg.masters):
            raise RuntimeError("No master/slave pairs to start")
        self.ensure_running()
        if not self.running:
            raise RuntimeError("No master/slave pairs to start")

    def ensure_running(self) -> dict:
        """Start/stop only account diffs; leave healthy workers alone."""
        with self._lock:
            cfg = self.store.get()
            desired = {m.id: m for m in cfg.masters if m.slaves}
            for master_id in list(self._masters):
                if master_id not in desired:
                    self._stop_master(master_id)
            if not desired:
                if self.running:
                    self.running = False
                    self._push_log(LogEvent(ts=time.time(), level="info", message="Copier stopped").model_dump())
                    self._push_status()
                return self.snapshot()

            self._ensure_infra()
            unfinished = CopierDB().unfinished_count()
            if unfinished and not self.running:
                self._push_log(
                    LogEvent(
                        ts=time.time(),
                        level="info",
                        message=f"{unfinished} unfinished copy event(s) in SQLite (use Unmatched panel; no blind replay)",
                    ).model_dump()
                )
            for master_id, master in desired.items():
                existing = self._masters.get(master_id)
                if existing is None:
                    self._start_master(master)
                    continue
                if existing.fingerprint != _master_fp(master):
                    self._reconcile_slaves(master)
                    self._restart_master_process(master)
                else:
                    self._reconcile_slaves(master)

            was_running = self.running
            self.running = bool(self._masters)
            if self.running and not was_running:
                self._push_log(LogEvent(ts=time.time(), level="ok", message="Copier started").model_dump())
            self._push_status()
            return self.snapshot()

    def reconciliation(self, master_id: str) -> dict:
        """Compare latest master positions vs open ticket_maps for each slave."""
        cfg = self.store.get()
        try:
            master = next(m for m in cfg.masters if m.id == master_id)
        except StopIteration as exc:
            raise KeyError(f"Master {master_id} not found") from exc

        positions = self.positions.get(master_id) or []
        master_tickets: dict[int, dict] = {}
        for pos in positions:
            ticket = int(pos.get("ticket") if isinstance(pos, dict) else pos.ticket)
            symbol = pos.get("symbol") if isinstance(pos, dict) else pos.symbol
            time_msc = pos.get("time_msc") if isinstance(pos, dict) else getattr(pos, "time_msc", 0)
            master_tickets[ticket] = {
                "ticket": ticket,
                "symbol": symbol,
                "time_msc": int(time_msc or 0),
            }

        maps = CopierDB().open_maps_for_master(master_id)
        by_pair: dict[tuple[int, str], dict] = {}
        for row in maps:
            by_pair[(int(row["master_ticket"]), str(row["slave_id"]))] = row

        slave_names = {s.id: (s.name or s.server or s.id) for s in master.slaves}
        rows: list[dict] = []

        for slave in master.slaves:
            for ticket, meta in master_tickets.items():
                mapped = by_pair.get((ticket, slave.id))
                if mapped:
                    rows.append(
                        {
                            "status": "ok",
                            "master_ticket": ticket,
                            "symbol": meta["symbol"],
                            "slave_id": slave.id,
                            "slave_name": slave_names.get(slave.id, slave.id),
                            "slave_ticket": mapped.get("slave_ticket"),
                            "time_msc": meta.get("time_msc") or 0,
                            "updated_at": mapped.get("updated_at"),
                        }
                    )
                else:
                    rows.append(
                        {
                            "status": "missing_on_slave",
                            "master_ticket": ticket,
                            "symbol": meta["symbol"],
                            "slave_id": slave.id,
                            "slave_name": slave_names.get(slave.id, slave.id),
                            "slave_ticket": None,
                            "time_msc": meta.get("time_msc") or 0,
                            "updated_at": None,
                        }
                    )

            for (mticket, sid), mapped in by_pair.items():
                if sid != slave.id:
                    continue
                if mticket in master_tickets:
                    continue
                rows.append(
                    {
                        "status": "extra_on_slave",
                        "master_ticket": mticket,
                        "symbol": "",
                        "slave_id": slave.id,
                        "slave_name": slave_names.get(slave.id, slave.id),
                        "slave_ticket": mapped.get("slave_ticket"),
                        "time_msc": 0,
                        "updated_at": mapped.get("updated_at"),
                    }
                )

        unmatched = [r for r in rows if r["status"] != "ok"]
        return {
            "master_id": master_id,
            "rows": rows,
            "unmatched": unmatched,
            "match": len(unmatched) == 0,
        }

    def stop(self) -> None:
        with self._lock:
            if not self.running and not self._masters:
                return
            for master_id in list(self._masters):
                self._stop_master(master_id)
            self.running = False
            self._push_log(LogEvent(ts=time.time(), level="info", message="Copier stopped").model_dump())
            self._push_status()

    def _drain_logs(self) -> None:
        while True:
            try:
                if self._log_queue is None:
                    break
                item = self._log_queue.get(timeout=0.25)
            except Exception:
                continue
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "link":
                self._handle_link(item)
            elif kind == "positions":
                self._handle_positions(item)
            else:
                self._push_log(item)

    def snapshot(self) -> dict:
        return {
            "running": self.running,
            "workers": self._worker_count(),
            "logs": list(self.logs)[:100],
            "links": dict(self.links),
            "positions": dict(self.positions),
        }
