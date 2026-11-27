from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from copier.store import DATA_DIR

DB_PATH = DATA_DIR / "copier.db"
TICKETS_JSON = DATA_DIR / "tickets.json"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS copy_events (
  event_id TEXT PRIMARY KEY,
  master_id TEXT NOT NULL,
  master_ticket INTEGER NOT NULL,
  kind TEXT NOT NULL,
  symbol TEXT NOT NULL DEFAULT '',
  side INTEGER NOT NULL DEFAULT 0,
  volume REAL NOT NULL DEFAULT 0,
  sl REAL NOT NULL DEFAULT 0,
  tp REAL NOT NULL DEFAULT 0,
  payload_json TEXT NOT NULL DEFAULT '{}',
  seq INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
);
CREATE INDEX IF NOT EXISTS idx_events_status ON copy_events(status);
CREATE INDEX IF NOT EXISTS idx_events_master ON copy_events(master_id, master_ticket);

CREATE TABLE IF NOT EXISTS ticket_maps (
  master_id TEXT NOT NULL,
  master_ticket INTEGER NOT NULL,
  slave_id TEXT NOT NULL,
  slave_ticket INTEGER,
  volume REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  updated_at REAL NOT NULL,
  PRIMARY KEY (master_id, master_ticket, slave_id)
);
CREATE INDEX IF NOT EXISTS idx_ticket_slave ON ticket_maps(slave_id, status);
CREATE INDEX IF NOT EXISTS idx_ticket_master ON ticket_maps(master_id, status);
"""


def _is_locked(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower()


class CopierDB:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # timeout + WAL so master/slave/UI processes can share the file safely.
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
            self._migrate_tickets_json()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _execute(self, sql: str, params: tuple | list = (), *, commit: bool = False):
        """Run SQL with retries on 'database is locked' (cross-process contention)."""
        last: BaseException | None = None
        for attempt in range(12):
            try:
                cur = self._conn.execute(sql, params)
                if commit:
                    self._conn.commit()
                return cur
            except sqlite3.OperationalError as exc:
                last = exc
                if not _is_locked(exc):
                    raise
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                time.sleep(0.02 * (attempt + 1))
        assert last is not None
        raise last

    def _migrate_tickets_json(self) -> None:
        src = TICKETS_JSON
        if not src.exists():
            return
        flag = self.path.with_suffix(self.path.suffix + ".migrated_tickets")
        if flag.exists():
            return
        try:
            data = json.loads(src.read_text(encoding="utf-8") or "{}")
        except Exception:
            return
        now = time.time()
        for key, rec in data.items():
            if ":" not in str(key):
                continue
            master_id, ticket_s = str(key).split(":", 1)
            try:
                master_ticket = int(ticket_s)
            except ValueError:
                continue
            slaves = (rec or {}).get("slaves") or {}
            abandoned = (rec or {}).get("abandoned") or {}
            for slave_id, slave_ticket in slaves.items():
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO ticket_maps
                    (master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at)
                    VALUES (?, ?, ?, ?, 0, 'open', ?)
                    """,
                    (master_id, master_ticket, slave_id, int(slave_ticket), now),
                )
            for slave_id, flag_val in abandoned.items():
                if not flag_val:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO ticket_maps
                    (master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at)
                    VALUES (?, ?, ?, NULL, 0, 'abandoned', ?)
                    ON CONFLICT(master_id, master_ticket, slave_id) DO UPDATE SET
                      status='abandoned', slave_ticket=NULL, updated_at=excluded.updated_at
                    """,
                    (master_id, master_ticket, slave_id, now),
                )
        self._conn.commit()
        flag.write_text("1", encoding="utf-8")

    # --- events ---

    def insert_event(
        self,
        event_id: str,
        master_id: str,
        master_ticket: int,
        kind: str,
        symbol: str = "",
        side: int = 0,
        volume: float = 0.0,
        sl: float = 0.0,
        tp: float = 0.0,
        payload: dict | None = None,
        seq: int = 0,
    ) -> bool:
        """Insert event. Returns False if event_id already exists (unless prior status was failed)."""
        with self._lock:
            row = self._execute(
                "SELECT status FROM copy_events WHERE event_id=?", (event_id,)
            ).fetchone()
            if row is not None:
                # Only failed rows may be reclaimed (pending = already queued / in flight).
                if str(row["status"] or "") != "failed":
                    return False
                self._execute("DELETE FROM copy_events WHERE event_id=?", (event_id,), commit=True)
            try:
                self._execute(
                    """
                    INSERT INTO copy_events
                    (event_id, master_id, master_ticket, kind, symbol, side, volume, sl, tp,
                     payload_json, seq, created_at, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                    """,
                    (
                        event_id,
                        master_id,
                        master_ticket,
                        kind,
                        symbol,
                        side,
                        volume,
                        sl,
                        tp,
                        json.dumps(payload or {}),
                        seq,
                        time.time(),
                    ),
                    commit=True,
                )
                return True
            except sqlite3.IntegrityError:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                return False

    def set_event_status(self, event_id: str, status: str) -> None:
        with self._lock:
            self._execute(
                "UPDATE copy_events SET status=? WHERE event_id=?",
                (status, event_id),
                commit=True,
            )

    def get_event(self, event_id: str) -> dict | None:
        with self._lock:
            row = self._execute(
                "SELECT * FROM copy_events WHERE event_id=?", (event_id,)
            ).fetchone()
        return dict(row) if row else None

    def unfinished_count(self) -> int:
        with self._lock:
            row = self._execute(
                "SELECT COUNT(*) AS c FROM copy_events WHERE status IN ('pending','processing','failed')"
            ).fetchone()
        return int(row["c"] if row else 0)

    # --- ticket maps ---

    def get_ticket(self, master_id: str, master_ticket: int, slave_id: str) -> int | None:
        with self._lock:
            row = self._execute(
                """
                SELECT slave_ticket, status FROM ticket_maps
                WHERE master_id=? AND master_ticket=? AND slave_id=?
                """,
                (master_id, master_ticket, slave_id),
            ).fetchone()
        if not row:
            return None
        if row["status"] in ("abandoned", "pending", "closed"):
            return None
        if row["slave_ticket"] is None or int(row["slave_ticket"]) == 0:
            return None
        return int(row["slave_ticket"])

    def has_active_map(self, master_id: str, master_ticket: int, slave_id: str) -> bool:
        """True when an open/pending map already exists — used for idempotent opens."""
        with self._lock:
            row = self._execute(
                """
                SELECT status FROM ticket_maps
                WHERE master_id=? AND master_ticket=? AND slave_id=?
                  AND status IN ('open', 'pending')
                """,
                (master_id, master_ticket, slave_id),
            ).fetchone()
        return bool(row)

    def claim_open(
        self,
        master_id: str,
        master_ticket: int,
        slave_id: str,
        volume: float = 0.0,
    ) -> bool:
        """Atomically reserve this master ticket for one slave open. Returns False if already claimed."""
        now = time.time()
        with self._lock:
            row = self._execute(
                """
                SELECT status FROM ticket_maps
                WHERE master_id=? AND master_ticket=? AND slave_id=?
                """,
                (master_id, master_ticket, slave_id),
            ).fetchone()
            if row is None:
                self._execute(
                    """
                    INSERT INTO ticket_maps
                    (master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at)
                    VALUES (?, ?, ?, 0, ?, 'pending', ?)
                    """,
                    (master_id, master_ticket, slave_id, float(volume), now),
                    commit=True,
                )
                return True
            if row["status"] in ("open", "pending"):
                return False
            if row["status"] == "abandoned":
                return False
            cur = self._execute(
                """
                UPDATE ticket_maps
                SET slave_ticket=0, volume=?, status='pending', updated_at=?
                WHERE master_id=? AND master_ticket=? AND slave_id=? AND status='closed'
                """,
                (float(volume), now, master_id, master_ticket, slave_id),
                commit=True,
            )
            return cur.rowcount > 0

    def release_claim(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        """Drop a pending claim after a failed send so a later retry can open."""
        with self._lock:
            self._execute(
                """
                DELETE FROM ticket_maps
                WHERE master_id=? AND master_ticket=? AND slave_id=? AND status='pending'
                """,
                (master_id, master_ticket, slave_id),
                commit=True,
            )

    def is_abandoned(self, master_id: str, master_ticket: int, slave_id: str) -> bool:
        with self._lock:
            row = self._execute(
                """
                SELECT status FROM ticket_maps
                WHERE master_id=? AND master_ticket=? AND slave_id=?
                """,
                (master_id, master_ticket, slave_id),
            ).fetchone()
        return bool(row) and row["status"] == "abandoned"

    def bind_ticket(
        self,
        master_id: str,
        master_ticket: int,
        slave_id: str,
        slave_ticket: int,
        volume: float = 0.0,
    ) -> None:
        now = time.time()
        with self._lock:
            self._execute(
                """
                INSERT INTO ticket_maps
                (master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at)
                VALUES (?, ?, ?, ?, ?, 'open', ?)
                ON CONFLICT(master_id, master_ticket, slave_id) DO UPDATE SET
                  slave_ticket=excluded.slave_ticket,
                  volume=excluded.volume,
                  status='open',
                  updated_at=excluded.updated_at
                """,
                (master_id, master_ticket, slave_id, int(slave_ticket), float(volume), now),
                commit=True,
            )

    def abandon_ticket(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        now = time.time()
        with self._lock:
            self._execute(
                """
                INSERT INTO ticket_maps
                (master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at)
                VALUES (?, ?, ?, NULL, 0, 'abandoned', ?)
                ON CONFLICT(master_id, master_ticket, slave_id) DO UPDATE SET
                  status='abandoned', slave_ticket=NULL, updated_at=excluded.updated_at
                """,
                (master_id, master_ticket, slave_id, now),
                commit=True,
            )

    def unbind_ticket(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        now = time.time()
        with self._lock:
            self._execute(
                """
                UPDATE ticket_maps SET status='closed', updated_at=?
                WHERE master_id=? AND master_ticket=? AND slave_id=? AND status!='abandoned'
                """,
                (now, master_id, master_ticket, slave_id),
                commit=True,
            )

    def open_maps_for_master(self, master_id: str) -> list[dict]:
        with self._lock:
            rows = self._execute(
                """
                SELECT master_id, master_ticket, slave_id, slave_ticket, volume, status, updated_at
                FROM ticket_maps
                WHERE master_id=? AND status='open'
                """,
                (master_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_unfinished_events(self) -> int:
        with self._lock:
            cur = self._execute(
                "DELETE FROM copy_events WHERE status IN ('pending','processing','failed')",
                commit=True,
            )
            return int(cur.rowcount or 0)
