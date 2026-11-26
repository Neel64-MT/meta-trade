from __future__ import annotations

import hashlib
import time
from collections.abc import Callable

from copier.engine import map_symbol, should_close
from copier.lots import partial_close_volume, slave_volume
from copier.models import CopyEvent, LogEvent, SlaveAccount
from copier.mt5_client import Mt5Session
from copier.tickets import TicketStore

LogFn = Callable[[LogEvent], None]


def magic_for(slave_id: str) -> int:
    digest = hashlib.md5(slave_id.encode("utf-8")).hexdigest()[:8]
    return int(digest, 16) % 1_000_000_000


class SlaveExecutor:
    def __init__(self, master_id: str, slave: SlaveAccount, session: Mt5Session, tickets: TicketStore, log: LogFn) -> None:
        self.master_id = master_id
        self.slave = slave
        self.session = session
        self.tickets = tickets
        self.log = log
        self.magic = magic_for(slave.id)
        self._maps = {m.master_symbol.strip(): m.slave_symbol for m in slave.symbol_maps}

    def apply(self, event: CopyEvent, history_closed: set[int], open_master: set[int], connected: bool) -> None:
        if event.kind == "close":
            if not should_close(connected, event.master_ticket, open_master, history_closed):
                self._emit("info", "Close ignored until master history confirms it", event)
                return
        if event.kind == "open":
            self._on_open(event)
        elif event.kind == "close":
            self._on_close(event)
        elif event.kind == "partial":
            self._on_partial(event)
        elif event.kind == "modify":
            self._on_modify(event)

    def _emit(self, level: str, message: str, event: CopyEvent, extra: str = "") -> None:
        latency = None
        if event.detected_at:
            latency = round((time.perf_counter() - event.detected_at) * 1000, 1)
        self.log(
            LogEvent(
                ts=time.time(),
                level=level,
                master_id=self.master_id,
                slave_id=self.slave.id,
                message=f"{message}{extra}",
                latency_ms=latency,
                kind=event.kind,
            )
        )

    def _on_open(self, event: CopyEvent) -> None:
        if self.tickets.is_abandoned(self.master_id, event.master_ticket, self.slave.id):
            self._emit("info", "Skip reopen: slave trade was closed manually", event)
            return
        existing = self.tickets.get(self.master_id, event.master_ticket, self.slave.id)
        if existing is not None:
            return
        slave_symbol = map_symbol(event.symbol, self._maps)
        if not slave_symbol:
            self._emit("info", f"Skip {event.symbol}: no symbol map on this slave", event)
            return
        vmin, vmax, step = self.session.volume_spec(slave_symbol)
        volume = slave_volume(event.volume, self.slave.lot_multiplier, self.slave.max_lot, vmin, vmax, step)
        if volume <= 0:
            self._emit("error", f"Lot rounded to 0 for {slave_symbol}", event)
            return
        comment = f"c{event.master_ticket}"[:31]
        if self.slave.dry_run:
            self.tickets.bind(self.master_id, event.master_ticket, self.slave.id, -event.master_ticket)
            self._emit("info", f"DRY RUN open {slave_symbol} {volume} (master {event.master_ticket})", event)
            return
        ticket = self.session.send_market(slave_symbol, event.type, volume, event.sl, event.tp, self.magic, comment)
        if ticket is None:
            self._emit("error", f"Open failed {slave_symbol} {volume}", event)
            return
        self.tickets.bind(self.master_id, event.master_ticket, self.slave.id, ticket)
        self._emit("ok", f"Opened {slave_symbol} {volume} ticket {ticket}", event)

    def _slave_pos(self, event: CopyEvent):
        ticket = self.tickets.get(self.master_id, event.master_ticket, self.slave.id)
        if ticket is None:
            return None, None
        if ticket < 0:
            return ticket, None
        pos = self.session.position_by_ticket(ticket)
        if pos is None:
            self.tickets.abandon(self.master_id, event.master_ticket, self.slave.id)
            self._emit("info", "Slave position gone; will not reopen", event)
            return ticket, None
        return ticket, pos

    def _on_close(self, event: CopyEvent) -> None:
        ticket, pos = self._slave_pos(event)
        if ticket is None:
            return
        if self.slave.dry_run or ticket < 0:
            self.tickets.unbind(self.master_id, event.master_ticket, self.slave.id)
            self._emit("info", f"DRY RUN close master {event.master_ticket}", event)
            return
        if pos is None:
            return
        ok = self.session.close_volume(ticket, pos.symbol, pos.type, pos.volume, self.magic)
        if ok:
            self.tickets.unbind(self.master_id, event.master_ticket, self.slave.id)
            self._emit("ok", f"Closed slave {ticket}", event)
        else:
            self._emit("error", f"Close failed slave {ticket}", event)

    def _on_partial(self, event: CopyEvent) -> None:
        ticket, pos = self._slave_pos(event)
        if ticket is None or (pos is None and ticket > 0):
            return
        if self.slave.dry_run or ticket < 0:
            self._emit("info", f"DRY RUN partial close master {event.master_ticket}", event)
            return
        assert pos is not None
        vmin, vmax, step = self.session.volume_spec(pos.symbol)
        vol = partial_close_volume(pos.volume, event.closed_volume, event.previous_volume, vmin, vmax, step)
        if vol <= 0:
            self._emit("info", "Partial volume rounded to 0", event)
            return
        ok = self.session.close_volume(ticket, pos.symbol, pos.type, vol, self.magic)
        if ok:
            self._emit("ok", f"Partial closed {vol} on {ticket}", event)
        else:
            self._emit("error", f"Partial close failed {ticket}", event)

    def _on_modify(self, event: CopyEvent) -> None:
        ticket, pos = self._slave_pos(event)
        if ticket is None:
            return
        if self.slave.dry_run or ticket < 0:
            self._emit("info", f"DRY RUN SL/TP {event.sl}/{event.tp}", event)
            return
        if pos is None:
            return
        ok = self.session.modify_sltp(ticket, event.sl, event.tp)
        if ok:
            self._emit("ok", f"Modified SL/TP on {ticket}", event)
        else:
            self._emit("error", f"Modify failed {ticket}", event)
