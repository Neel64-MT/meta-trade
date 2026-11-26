from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from copier.store import DATA_DIR

TICKETS_PATH = DATA_DIR / "tickets.json"


class _FileLock:
    def __init__(self, path: Path) -> None:
        self._path = Path(str(path) + ".lock")
        self._fh = None

    def __enter__(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self._path, "a+b")
        if self._fh.tell() == 0:
            self._fh.write(b"0")
            self._fh.flush()
        if os.name == "nt":
            import msvcrt

            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc) -> None:
        if self._fh is not None:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                try:
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            self._fh.close()
            self._fh = None


class TicketStore:
    """Maps (master_id, master_ticket) -> {slave_id: slave_ticket, abandoned slaves}."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or TICKETS_PATH
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def _load(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8") or "{}")

    def _save(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _guard(self):
        return _FileLock(self.path)

    def _key(self, master_id: str, master_ticket: int) -> str:
        return f"{master_id}:{master_ticket}"

    def get(self, master_id: str, master_ticket: int, slave_id: str) -> int | None:
        with self._lock, self._guard():
            rec = self._load().get(self._key(master_id, master_ticket), {})
            if rec.get("abandoned", {}).get(slave_id):
                return None
            ticket = rec.get("slaves", {}).get(slave_id)
            return int(ticket) if ticket is not None else None

    def is_abandoned(self, master_id: str, master_ticket: int, slave_id: str) -> bool:
        with self._lock, self._guard():
            rec = self._load().get(self._key(master_id, master_ticket), {})
            return bool(rec.get("abandoned", {}).get(slave_id))

    def bind(self, master_id: str, master_ticket: int, slave_id: str, slave_ticket: int) -> None:
        with self._lock, self._guard():
            data = self._load()
            key = self._key(master_id, master_ticket)
            rec = data.setdefault(key, {"slaves": {}, "abandoned": {}})
            rec["slaves"][slave_id] = slave_ticket
            rec["abandoned"].pop(slave_id, None)
            self._save(data)

    def abandon(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        with self._lock, self._guard():
            data = self._load()
            key = self._key(master_id, master_ticket)
            rec = data.setdefault(key, {"slaves": {}, "abandoned": {}})
            rec["slaves"].pop(slave_id, None)
            rec["abandoned"][slave_id] = True
            self._save(data)

    def unbind(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        with self._lock, self._guard():
            data = self._load()
            key = self._key(master_id, master_ticket)
            rec = data.get(key)
            if not rec:
                return
            rec.get("slaves", {}).pop(slave_id, None)
            self._save(data)
