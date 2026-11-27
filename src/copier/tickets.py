from __future__ import annotations

from pathlib import Path

from copier.db import CopierDB, DB_PATH


def _resolve_db_path(path: Path | None) -> Path:
    if path is None:
        return DB_PATH
    p = Path(path)
    if p.suffix.lower() == ".json":
        return p.with_suffix(".db")
    return p


class TicketStore:
    """Maps (master_id, master_ticket, slave_id) -> slave ticket via SQLite."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = _resolve_db_path(path)
        self._db = CopierDB(self.path)

    def get(self, master_id: str, master_ticket: int, slave_id: str) -> int | None:
        return self._db.get_ticket(master_id, master_ticket, slave_id)

    def has_active(self, master_id: str, master_ticket: int, slave_id: str) -> bool:
        return self._db.has_active_map(master_id, master_ticket, slave_id)

    def claim_open(
        self,
        master_id: str,
        master_ticket: int,
        slave_id: str,
        volume: float = 0.0,
    ) -> bool:
        """Reserve the map row before sending an order so duplicate opens cannot race."""
        return self._db.claim_open(master_id, master_ticket, slave_id, volume)

    def release_claim(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        self._db.release_claim(master_id, master_ticket, slave_id)

    def is_abandoned(self, master_id: str, master_ticket: int, slave_id: str) -> bool:
        return self._db.is_abandoned(master_id, master_ticket, slave_id)

    def bind(
        self,
        master_id: str,
        master_ticket: int,
        slave_id: str,
        slave_ticket: int,
        volume: float = 0.0,
    ) -> None:
        self._db.bind_ticket(master_id, master_ticket, slave_id, slave_ticket, volume)

    def abandon(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        self._db.abandon_ticket(master_id, master_ticket, slave_id)

    def unbind(self, master_id: str, master_ticket: int, slave_id: str) -> None:
        self._db.unbind_ticket(master_id, master_ticket, slave_id)

    @property
    def db(self) -> CopierDB:
        return self._db
