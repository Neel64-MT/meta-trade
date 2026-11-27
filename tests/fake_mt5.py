from __future__ import annotations

from copier.models import Position


class FakeMt5:
    def __init__(self) -> None:
        self.connected = True
        self.positions_list: list[Position] = []
        self.sent: list[dict] = []
        self.closed: list[dict] = []
        self.modified: list[dict] = []
        self.next_ticket = 1000
        self.fail_send = False
        self.equity = 10_000.0
        self.specs = {"EURUSD": (0.01, 100.0, 0.01), "EURUSD+": (0.01, 100.0, 0.01), "XAUUSD+": (0.01, 50.0, 0.01)}

    def connect(self, path: str, login: int, password: str, server: str) -> str | None:
        self.connected = True
        return None

    def shutdown(self) -> None:
        self.connected = False

    def positions(self) -> list[Position] | None:
        if not self.connected:
            return None
        return list(self.positions_list)

    def symbols(self) -> list[str]:
        return list(self.specs)

    def account_label(self) -> str:
        return "fake"

    def account_equity(self) -> float:
        return float(self.equity)

    def history_closed_tickets(self, lookback_seconds: int = 86400) -> set[int]:
        return set()

    def volume_spec(self, symbol: str) -> tuple[float, float, float]:
        return self.specs.get(symbol, (0.01, 100.0, 0.01))

    def send_market(self, symbol: str, order_type: int, volume: float, sl: float, tp: float, magic: int, comment: str) -> int | None:
        if self.fail_send:
            return None
        ticket = self.next_ticket
        self.next_ticket += 1
        tag = (comment or "")[:31]
        self.sent.append(
            {"symbol": symbol, "type": order_type, "volume": volume, "sl": sl, "tp": tp, "ticket": ticket, "comment": tag}
        )
        self.positions_list.append(
            Position(ticket=ticket, symbol=symbol, type=order_type, volume=volume, sl=sl, tp=tp, comment=tag)
        )
        return ticket

    def close_volume(self, ticket: int, symbol: str, order_type: int, volume: float, magic: int) -> bool:
        self.closed.append({"ticket": ticket, "volume": volume})
        for p in self.positions_list:
            if p.ticket == ticket:
                remain = round(p.volume - volume, 8)
                if remain <= 1e-8:
                    self.positions_list = [x for x in self.positions_list if x.ticket != ticket]
                else:
                    p.volume = remain
                return True
        return False

    def modify_sltp(self, ticket: int, sl: float, tp: float) -> bool:
        self.modified.append({"ticket": ticket, "sl": sl, "tp": tp})
        for p in self.positions_list:
            if p.ticket == ticket:
                p.sl, p.tp = sl, tp
                return True
        return False

    def position_by_ticket(self, ticket: int) -> Position | None:
        for p in self.positions_list:
            if p.ticket == ticket:
                return p
        return None

    def positions_by_comment(self, comment: str) -> list[Position]:
        tag = (comment or "").strip()
        if not tag:
            return []
        return [p for p in self.positions_list if (p.comment or "").strip() == tag]
