from __future__ import annotations

import time
from dataclasses import dataclass, field

from copier.models import CopyEvent, Position


@dataclass
class MasterTracker:
    """Diff master positions. A None snapshot is a disconnect: emit nothing."""

    master_id: str
    seeded: bool = False
    copy_existing: bool = False
    _pos: dict[int, Position] = field(default_factory=dict)

    def seed(self, positions: list[Position]) -> None:
        self._pos = {p.ticket: p for p in positions}
        self.seeded = True

    def update(self, positions: list[Position] | None) -> list[CopyEvent]:
        if positions is None:
            return []

        now = time.perf_counter()
        current = {p.ticket: p for p in positions}
        events: list[CopyEvent] = []

        if not self.seeded:
            if self.copy_existing:
                for p in positions:
                    events.append(self._event("open", p, now))
            self.seed(positions)
            return events

        for ticket, pos in current.items():
            old = self._pos.get(ticket)
            if old is None:
                events.append(self._event("open", pos, now))
                continue
            if pos.volume + 1e-8 < old.volume:
                ev = self._event("partial", pos, now)
                ev.closed_volume = round(old.volume - pos.volume, 8)
                ev.previous_volume = old.volume
                events.append(ev)
            if abs(pos.sl - old.sl) > 1e-8 or abs(pos.tp - old.tp) > 1e-8:
                events.append(self._event("modify", pos, now))

        for ticket, old in self._pos.items():
            if ticket not in current:
                events.append(self._event("close", old, now))

        self._pos = current
        return events

    def _event(self, kind: str, pos: Position, now: float) -> CopyEvent:
        return CopyEvent(
            kind=kind,  # type: ignore[arg-type]
            master_id=self.master_id,
            master_ticket=pos.ticket,
            symbol=pos.symbol,
            type=pos.type,
            volume=pos.volume,
            sl=pos.sl,
            tp=pos.tp,
            detected_at=now,
        )


def map_symbol(master_symbol: str, mapping: dict[str, str]) -> str | None:
    """Return slave symbol, or None if this master symbol is not copied."""
    key = master_symbol.strip()
    if key not in mapping:
        return None
    slave = mapping[key].strip()
    return slave or None


def should_close(
    connected: bool,
    master_ticket: int,
    open_tickets: set[int],
    history_closed: set[int],
) -> bool:
    """Close slaves quickly when the master is still online and the ticket is gone.

    History confirmation is optional (helps on flaky brokers) but must not delay
    exits while connected — a late slave close can lose money. Never close on
    disconnect: a missing snapshot must not wipe slaves.
    """
    if not connected:
        return False
    if master_ticket in open_tickets:
        return False
    # Ticket absent from the live book while connected → treat as closed.
    # history_closed remains available for callers/logging but is not required.
    _ = history_closed
    return True
