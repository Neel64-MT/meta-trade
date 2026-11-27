from __future__ import annotations

import hashlib
import time
from collections.abc import Callable

from copier.engine import map_symbol, should_close
from copier.lots import partial_close_volume, risk_volume, slave_volume
from copier.models import CopyEvent, LogEvent, Position, SlaveAccount
from copier.mt5_client import Mt5Session
from copier.tickets import TicketStore

LogFn = Callable[[LogEvent], None]


def magic_for(slave_id: str) -> int:
    digest = hashlib.md5(slave_id.encode("utf-8")).hexdigest()[:8]
    return int(digest, 16) % 1_000_000_000


def master_comment(master_ticket: int) -> str:
    return f"c{master_ticket}"[:31]


class SlaveExecutor:
    def __init__(self, master_id: str, slave: SlaveAccount, session: Mt5Session, tickets: TicketStore, log: LogFn) -> None:
        self.master_id = master_id
        self.slave = slave
        self.session = session
        self.tickets = tickets
        self.log = log
        self.magic = magic_for(slave.id)
        self._maps = {m.master_symbol.strip(): m.slave_symbol for m in slave.symbol_maps}

    def apply(self, event: CopyEvent, history_closed: set[int], open_master: set[int], connected: bool) -> bool:
        """Apply one copy event. Returns False on hard failure (so the event can retry)."""
        if event.kind == "close":
            if not should_close(connected, event.master_ticket, open_master, history_closed):
                if not connected:
                    self._emit("info", "Close ignored while master disconnected", event)
                elif event.master_ticket in open_master:
                    self._emit("info", "Close ignored — master ticket still open", event)
                else:
                    self._emit("info", "Close ignored", event)
                return True
        if event.kind == "open":
            return self._on_open(event)
        if event.kind == "close":
            return self._on_close(event)
        if event.kind == "partial":
            self._on_partial(event)
            return True
        if event.kind == "modify":
            self._on_modify(event)
            return True
        return True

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

    def _order_type(self, event: CopyEvent) -> int:
        order_type = int(event.type)
        if self.slave.reverse:
            return 1 if order_type == 0 else 0
        return order_type

    def _open_volume(self, event: CopyEvent, slave_symbol: str) -> float:
        vmin, vmax, step = self.session.volume_spec(slave_symbol)
        if self.slave.risk_percent and self.slave.risk_percent > 0:
            equity = 0.0
            if hasattr(self.session, "account_equity"):
                try:
                    equity = float(self.session.account_equity() or 0)
                except Exception:
                    equity = 0.0
            return risk_volume(equity, self.slave.risk_percent, self.slave.max_lot, vmin, vmax, step)
        return slave_volume(event.volume, self.slave.lot_multiplier, self.slave.max_lot, vmin, vmax, step)

    def _positions_for_master(self, master_ticket: int) -> list[Position]:
        tag = master_comment(master_ticket)
        finder = getattr(self.session, "positions_by_comment", None)
        if callable(finder):
            return list(finder(tag) or [])
        rows = self.session.positions() or []
        return [p for p in rows if (getattr(p, "comment", "") or "").strip() == tag]

    def _on_open(self, event: CopyEvent) -> bool:
        if self.tickets.is_abandoned(self.master_id, event.master_ticket, self.slave.id):
            self._emit("info", "Skip reopen: slave trade was closed manually", event)
            return True
        if self.tickets.has_active(self.master_id, event.master_ticket, self.slave.id):
            return True
        existing = self.tickets.get(self.master_id, event.master_ticket, self.slave.id)
        if existing is not None:
            return True
        # Broker already has a copy — bind it, do not open again.
        live = self._positions_for_master(event.master_ticket)
        if live:
            self.tickets.bind(self.master_id, event.master_ticket, self.slave.id, live[0].ticket, live[0].volume)
            self._emit("info", f"Skip duplicate — already open slave {live[0].ticket}", event)
            return True
        slave_symbol = map_symbol(event.symbol, self._maps)
        if not slave_symbol:
            self._emit("info", f"Skip {event.symbol}: no symbol map on this slave", event)
            return True
        volume = self._open_volume(event, slave_symbol)
        if volume <= 0:
            self._emit("error", f"Lot rounded to 0 for {slave_symbol}", event)
            return False
        if not self.tickets.claim_open(self.master_id, event.master_ticket, self.slave.id, volume):
            self._emit("info", f"Skip duplicate open for master {event.master_ticket}", event)
            return True
        order_type = self._order_type(event)
        comment = master_comment(event.master_ticket)
        if self.slave.dry_run:
            self.tickets.bind(self.master_id, event.master_ticket, self.slave.id, -event.master_ticket, volume)
            side = "sell" if order_type == 1 else "buy"
            self._emit("info", f"DRY RUN open {side} {slave_symbol} {volume} (master {event.master_ticket})", event)
            return True
        ticket = self.session.send_market(slave_symbol, order_type, volume, event.sl, event.tp, self.magic, comment)
        if ticket is None:
            self.tickets.release_claim(self.master_id, event.master_ticket, self.slave.id)
            self._emit("error", f"Open failed {slave_symbol} {volume}", event)
            return False
        self.tickets.bind(self.master_id, event.master_ticket, self.slave.id, ticket, volume)
        side = "sell" if order_type == 1 else "buy"
        self._emit("ok", f"Opened {side} {slave_symbol} {volume} ticket {ticket}", event)
        return True

    def _resolve_close_targets(self, event: CopyEvent) -> list[Position]:
        """Find every slave position that belongs to this master ticket."""
        found: list[Position] = []
        seen: set[int] = set()
        mapped = self.tickets.get(self.master_id, event.master_ticket, self.slave.id)
        if mapped is not None and mapped > 0:
            pos = self.session.position_by_ticket(mapped)
            if pos is not None:
                found.append(pos)
                seen.add(pos.ticket)
        for pos in self._positions_for_master(event.master_ticket):
            if pos.ticket not in seen:
                found.append(pos)
                seen.add(pos.ticket)
        return found

    def _on_close(self, event: CopyEvent) -> bool:
        if self.slave.dry_run:
            self.tickets.unbind(self.master_id, event.master_ticket, self.slave.id)
            self._emit("info", f"DRY RUN close master {event.master_ticket}", event)
            return True
        targets = self._resolve_close_targets(event)
        if not targets:
            # If the book is unreadable, retry — do not abandon (that caused late exits).
            live = self.session.positions()
            if live is None:
                self._emit("error", "Close deferred — slave positions unavailable", event)
                return False
            if self.tickets.has_active(self.master_id, event.master_ticket, self.slave.id):
                self.tickets.abandon(self.master_id, event.master_ticket, self.slave.id)
                self._emit("info", "Slave position gone — will not reopen", event)
            else:
                self._emit("info", "No slave position left to close", event)
            return True
        closed_any = False
        hard_fail = False
        for pos in targets:
            ok = self.session.close_volume(pos.ticket, pos.symbol, pos.type, pos.volume, self.magic)
            if ok:
                closed_any = True
                self._emit("ok", f"Closed slave {pos.ticket}", event)
            else:
                hard_fail = True
                self._emit("error", f"Close failed slave {pos.ticket}", event)
        if closed_any:
            self.tickets.unbind(self.master_id, event.master_ticket, self.slave.id)
        # Hard fail → retry (stable close event_id can be re-queued after failed status).
        return not hard_fail

    def _slave_pos(self, event: CopyEvent):
        targets = self._resolve_close_targets(event)
        if not targets:
            return None, None
        pos = targets[0]
        return pos.ticket, pos

    def _on_partial(self, event: CopyEvent) -> None:
        ticket, pos = self._slave_pos(event)
        if ticket is None or pos is None:
            return
        if self.slave.dry_run or ticket < 0:
            self._emit("info", f"DRY RUN partial close master {event.master_ticket}", event)
            return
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
