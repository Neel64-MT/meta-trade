from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from copier.models import Position
from copier.mt5_client import ProbeResult

KNOWN_WEB_HOSTS = {
    "metaquotes-demo": "web.metatrader.app",
}


def _call(fn, timeout: float):
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(fn)
        try:
            return future.result(timeout=timeout)
        except FutureTimeout as exc:
            raise TimeoutError(f"Broker lookup timed out after {int(timeout)}s") from exc


def _side(value: Any) -> int:
    text = str(value).upper()
    if value == 1 or "SELL" in text:
        return 1
    return 0


class DirectMt5Session:
    """Talks to the broker over the network. No MetaTrader desktop app."""

    def __init__(self) -> None:
        self.connected = False
        self._client: Any = None
        self._login = 0
        self._server = ""

    def connect(self, path: str, login: int, password: str, server: str) -> str | None:
        try:
            from mt5direct import MT5Client, discover_from_url
        except ImportError:
            return "Online broker connection is not installed. Run: pip install mt5direct"

        web_url = (path or "").strip()
        last_error: Exception | None = None
        client = None
        server_name = server.strip()
        try:
            if web_url.startswith("http"):
                found = discover_from_url(web_url) or []
                match = next((e for e in found if e.server.lower() == server_name.lower()), None)
                ep = match or (found[0] if found else None)
                if ep is None:
                    return (
                        "That web trader link did not open an MT5 page. "
                        "In Chrome, open the broker’s Web Terminal, copy the address from the top bar, and paste it here."
                    )
                client = MT5Client(host=ep.address, server=ep.server)
            else:
                known = KNOWN_WEB_HOSTS.get(server_name.lower())
                if known:
                    client = MT5Client(host=known, server=server_name)
                else:
                    from mt5direct import resolve_server

                    ep = _call(lambda: resolve_server(server_name), 12)
                    client = MT5Client(host=ep.address, server=ep.server)
            client.connect()
            client.login(int(login), password)
            client.get_symbols()
            client.init_trading()
            try:
                client.start_heartbeat(interval=30)
            except Exception:
                pass
        except Exception as exc:
            last_error = exc
            client = None

        if client is None:
            return self._describe(last_error, server)

        self._client = client
        self._login = int(login)
        self._server = server.strip()
        self.connected = True
        return None

    @staticmethod
    def _describe(exc: Exception | None, server: str) -> str:
        name = type(exc).__name__.lower() if exc else ""
        msg = str(exc or "")
        lower = msg.lower()
        if "servernotfound" in name or "not found" in lower or "no web terminal" in lower:
            return (
                f"We found the server name “{server}”, but not its online trading page. "
                "A web terminal is not a program you install — it is a webpage on the broker’s site. "
                "Open that broker’s Web Terminal in Chrome, copy the address from the top, "
                "paste it in “Web trader link”, then Test connection again."
            )
        if "loginfailed" in name or "login" in lower or "password" in lower:
            return "Login failed. Check the server name, account number, and password."
        if "connectionfailed" in name:
            return "Could not reach the broker. Check your internet connection and try again."
        if msg:
            return f"Could not connect: {msg}"
        return "Could not connect to this broker online."

    def shutdown(self) -> None:
        self.connected = False
        if self._client is not None:
            try:
                if hasattr(self._client, "close"):
                    self._client.close()
                elif hasattr(self._client, "shutdown"):
                    self._client.shutdown()
            except Exception:
                pass
        self._client = None

    def positions(self) -> list[Position] | None:
        if not self.connected or self._client is None:
            return None
        try:
            rows = self._client.get_positions() or []
        except Exception:
            self.connected = False
            return None
        out: list[Position] = []
        for p in rows:
            out.append(
                Position(
                    ticket=int(getattr(p, "ticket", 0)),
                    symbol=str(getattr(p, "symbol", "")),
                    type=_side(getattr(p, "type", 0)),
                    volume=float(getattr(p, "volume", getattr(p, "lots", 0)) or 0),
                    sl=float(getattr(p, "sl", 0) or 0),
                    tp=float(getattr(p, "tp", 0) or 0),
                    price_open=float(getattr(p, "price_open", getattr(p, "price", 0)) or 0),
                )
            )
        return out

    def symbols(self) -> list[str]:
        if self._client is None:
            return []
        names = []
        for s in getattr(self._client, "symbol_list", None) or []:
            name = getattr(s, "name", s)
            if name:
                names.append(str(name))
        if names:
            return sorted(set(names))
        try:
            rows = self._client.get_symbols() or []
        except Exception:
            return []
        return sorted({str(getattr(s, "name", s)) for s in rows if getattr(s, "name", s)})

    def account_label(self) -> str:
        if self._client is None:
            return f"{self._login} @ {self._server}"
        try:
            info = self._client.get_account_info()
            if info is None:
                return f"{self._login} @ {self._server}"
            company = getattr(info, "company", "") or getattr(info, "server", self._server)
            login = getattr(info, "login", self._login)
            return f"{login} @ {company}"
        except Exception:
            return f"{self._login} @ {self._server}"

    def history_closed_tickets(self, lookback_seconds: int = 86400) -> set[int]:
        closed: set[int] = set()
        if self._client is None:
            return closed
        try:
            now = int(time.time())
            deals, _orders = self._client.get_history(from_ts=now - lookback_seconds, to_ts=now)
        except TypeError:
            try:
                deals, _orders = self._client.get_history()
            except Exception:
                return closed
        except Exception:
            return closed
        for d in deals or []:
            entry = str(getattr(d, "entry", getattr(d, "kind", ""))).upper()
            if "OUT" in entry or "CLOSE" in entry or int(getattr(d, "entry", 0) or 0) in (1, 2):
                ticket = int(getattr(d, "position_id", getattr(d, "position", 0)) or 0)
                if ticket:
                    closed.add(ticket)
        return closed

    def volume_spec(self, symbol: str) -> tuple[float, float, float]:
        if self._client is None:
            return 0.01, 100.0, 0.01
        try:
            info = self._client.get_symbol_info(symbol)
            if isinstance(info, dict):
                info = info.get(symbol) or next(iter(info.values()), None)
            if info is None:
                return 0.01, 100.0, 0.01
            return (
                float(getattr(info, "volume_min", 0.01) or 0.01),
                float(getattr(info, "volume_max", 100) or 100),
                float(getattr(info, "volume_step", 0.01) or 0.01),
            )
        except Exception:
            return 0.01, 100.0, 0.01

    def send_market(self, symbol: str, order_type: int, volume: float, sl: float, tp: float, magic: int, comment: str) -> int | None:
        if self._client is None:
            return None
        kwargs = {"sl": sl or 0.0, "tp": tp or 0.0, "comment": (comment or "copy")[:31]}
        try:
            result = self._client.sell(symbol, volume, **kwargs) if order_type == 1 else self._client.buy(symbol, volume, **kwargs)
        except Exception:
            return None
        if result is None:
            return None
        if getattr(result, "retcode", 0) not in (0, 10009, 10011):
            return None
        ticket = int(getattr(result, "position", 0) or getattr(result, "deal", 0) or getattr(result, "order", 0) or 0)
        if ticket:
            return ticket
        rows = self.positions() or []
        for p in reversed(rows):
            if p.symbol == symbol and p.type == order_type:
                return p.ticket
        return None

    def close_volume(self, ticket: int, symbol: str, order_type: int, volume: float, magic: int) -> bool:
        if self._client is None:
            return False
        pos_type = "SELL" if order_type == 1 else "BUY"
        try:
            result = self._client.close_position(symbol, ticket, lots=volume, pos_type=pos_type)
        except TypeError:
            try:
                result = self._client.close_position(symbol, ticket, lots=volume)
            except Exception:
                return False
        except Exception:
            return False
        if result is None:
            return True
        code = getattr(result, "retcode", 0)
        return code in (0, 10009, 10011)

    def modify_sltp(self, ticket: int, sl: float, tp: float) -> bool:
        if self._client is None:
            return False
        pos = self.position_by_ticket(ticket)
        if pos is None:
            return False
        try:
            result = self._client.modify_sl_tp(pos.symbol, ticket, sl=sl, tp=tp)
        except Exception:
            return False
        if result is None:
            return True
        code = getattr(result, "retcode", 0)
        return code in (0, 10009, 10011)

    def position_by_ticket(self, ticket: int) -> Position | None:
        rows = self.positions()
        if rows is None:
            return None
        for p in rows:
            if p.ticket == ticket:
                return p
        return None


def probe_direct(login: int, password: str, server: str) -> ProbeResult:
    session = DirectMt5Session()
    try:
        err = session.connect("", login, password, server)
        if err:
            return ProbeResult(ok=False, error=err)
        return ProbeResult(
            ok=True,
            symbols=session.symbols(),
            account=session.account_label(),
            login=login,
            server=server,
        )
    finally:
        session.shutdown()
