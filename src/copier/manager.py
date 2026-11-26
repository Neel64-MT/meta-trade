from __future__ import annotations

import multiprocessing as mp
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from copier.models import LogEvent
from copier.store import ConfigStore
from copier.workers import master_loop, slave_loop


@dataclass
class CopierManager:
    store: ConfigStore
    logs: deque = field(default_factory=lambda: deque(maxlen=500))
    running: bool = False
    _ctx: mp.context.BaseContext = field(default_factory=lambda: mp.get_context("spawn"))
    _procs: list = field(default_factory=list)
    _stop: mp.synchronize.Event | None = None
    _log_queue: mp.Queue | None = None
    _reader: threading.Thread | None = None
    _subs: list = field(default_factory=list)
    _sub_lock: threading.Lock = field(default_factory=threading.Lock)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=300)
        with self._sub_lock:
            self._subs.append(q)
        q.put_nowait({"type": "status", "running": self.running, "workers": len(self._procs)})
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

    def _push_status(self) -> None:
        self._broadcast({"type": "status", "running": self.running, "workers": len(self._procs)})

    def start(self) -> None:
        if self.running:
            return
        cfg = self.store.get()
        if not cfg.masters:
            raise RuntimeError("Add at least one master account first")
        self._stop = self._ctx.Event()
        self._log_queue = self._ctx.Queue()
        self._procs = []
        for master in cfg.masters:
            if not master.slaves:
                self._push_log(
                    LogEvent(ts=time.time(), level="info", master_id=master.id, message="Master has no slaves; skipped").model_dump()
                )
                continue
            slave_queues = {}
            for slave in master.slaves:
                q = self._ctx.Queue()
                slave_queues[slave.id] = q
                p = self._ctx.Process(
                    target=slave_loop,
                    args=(master.id, slave.model_dump(), q, self._log_queue, self._stop),
                    name=f"slave-{slave.id}",
                    daemon=True,
                )
                p.start()
                self._procs.append(p)
            p = self._ctx.Process(
                target=master_loop,
                args=(master.model_dump(), slave_queues, self._log_queue, self._stop),
                name=f"master-{master.id}",
                daemon=True,
            )
            p.start()
            self._procs.append(p)
        if not self._procs:
            raise RuntimeError("No master/slave pairs to start")
        self.running = True
        self._reader = threading.Thread(target=self._drain_logs, daemon=True)
        self._reader.start()
        self._push_log(LogEvent(ts=time.time(), level="ok", message="Copier started").model_dump())
        self._push_status()

    def ensure_running(self) -> dict:
        """Duplikium-style: a master with slaves starts copying by itself."""
        cfg = self.store.get()
        has_pairs = any(master.slaves for master in cfg.masters)
        if not has_pairs:
            if self.running or self._procs:
                self.stop()
            return self.snapshot()
        if self.running or self._procs:
            self.stop()
        self.start()
        return self.snapshot()

    def stop(self) -> None:
        if not self.running and not self._procs:
            return
        if self._stop is not None:
            self._stop.set()
        for p in self._procs:
            p.join(timeout=3)
            if p.is_alive():
                p.terminate()
        self._procs = []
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
                if not self.running:
                    break
                continue
            if isinstance(item, dict):
                self._push_log(item)

    def snapshot(self) -> dict:
        return {"running": self.running, "workers": len(self._procs), "logs": list(self.logs)[:100]}
