from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from copier.models import Position


class Mt5Session(Protocol):
    connected: bool

    def connect(self, path: str, login: int, password: str, server: str) -> str | None: ...
    def shutdown(self) -> None: ...
    def positions(self) -> list[Position] | None: ...
    def symbols(self) -> list[str]: ...
    def account_label(self) -> str: ...
    def account_equity(self) -> float: ...
    def history_closed_tickets(self, lookback_seconds: int = 86400) -> set[int]: ...
    def volume_spec(self, symbol: str) -> tuple[float, float, float]: ...
    def send_market(self, symbol: str, order_type: int, volume: float, sl: float, tp: float, magic: int, comment: str) -> int | None: ...
    def close_volume(self, ticket: int, symbol: str, order_type: int, volume: float, magic: int) -> bool: ...
    def modify_sltp(self, ticket: int, sl: float, tp: float) -> bool: ...
    def position_by_ticket(self, ticket: int) -> Position | None: ...
    def positions_by_comment(self, comment: str) -> list[Position]: ...


def explain_mt5_error(err: Any) -> str:
    raw = str(err or "")
    lower = raw.lower()
    code = None
    if isinstance(err, tuple) and err:
        try:
            code = int(err[0])
        except (TypeError, ValueError):
            code = None
    if code is None:
        match = re.search(r"-?\d{4,5}", raw)
        if match:
            code = int(match.group(0))
    if code == -10003 or "not found" in lower:
        return "MetaTrader 5 was not found. Open this broker’s MT5 on this computer, wait until it loads, then try again."
    if code == -10005 or "timeout" in lower or "ipc" in lower:
        return "Could not talk to MetaTrader 5. Open the terminal, stay logged in, and try Test connection again."
    if code in (-2, -6) or "login" in lower or "authorization" in lower or "invalid" in lower:
        return "Login failed. Check the server name, account number, and password."
    if "no metatrader 5 program" in lower:
        return "No MetaTrader 5 install was found on this computer. Install the broker’s MT5, then try again."
    return "Could not connect to MetaTrader 5. Open the terminal and check server, login, and password."


@dataclass
class ProbeResult:
    ok: bool
    error: str = ""
    symbols: list[str] | None = None
    account: str = ""
    login: int | None = None
    server: str = ""


class RealMt5Session:
    def __init__(self) -> None:
        self.connected = False
        self._mt5: Any = None

    def _load(self) -> Any:
        if self._mt5 is None:
            import MetaTrader5 as mt5

            self._mt5 = mt5
        return self._mt5

    def connect(self, path: str, login: int, password: str, server: str) -> str | None:
        mt5 = self._load()
        kwargs: dict[str, Any] = {"login": int(login), "password": password, "server": server}
        exe = path.strip()
        if exe:
            folder = Path(exe)
            if folder.is_dir():
                for name in ("terminal64.exe", "terminal.exe"):
                    candidate = folder / name
                    if candidate.exists():
                        exe = str(candidate)
                        break
            kwargs["path"] = exe
        if not mt5.initialize(**kwargs):
            err = mt5.last_error()
            self.connected = False
            return explain_mt5_error(err)
        info = mt5.account_info()
        if info is None:
            last = mt5.last_error()
            mt5.shutdown()
            self.connected = False
            return explain_mt5_error(last)
        self.connected = True
        return None

    def shutdown(self) -> None:
        if self._mt5 is not None:
            try:
                self._mt5.shutdown()
            except Exception:
                pass
        self.connected = False

    def positions(self) -> list[Position] | None:
        mt5 = self._load()
        if not self.connected:
            return None
        rows = mt5.positions_get()
        if rows is None:
            # Terminal still up but empty list is () ; None often means IPC failure
            err = mt5.last_error()
            if err and err[0] != 1:
                self.connected = False
                return None
            return []
        return [
            Position(
                ticket=int(p.ticket),
                symbol=str(p.symbol),
                type=int(p.type),
                volume=float(p.volume),
                sl=float(p.sl),
                tp=float(p.tp),
                price_open=float(p.price_open),
                time_msc=int(getattr(p, "time_msc", 0) or 0),
                comment=str(getattr(p, "comment", "") or ""),
            )
            for p in rows
        ]

    def symbols(self) -> list[str]:
        mt5 = self._load()
        rows = mt5.symbols_get()
        if not rows:
            return []
        names = [s.name for s in rows if getattr(s, "visible", True) or getattr(s, "select", False)]
        if not names:
            names = [s.name for s in rows]
        return sorted(set(names))

    def account_label(self) -> str:
        mt5 = self._load()
        info = mt5.account_info()
        if info is None:
            return ""
        return f"{info.login} @ {info.server}"

    def account_equity(self) -> float:
        mt5 = self._load()
        info = mt5.account_info()
        if info is None:
            return 0.0
        return float(getattr(info, "equity", 0) or 0)

    def history_closed_tickets(self, lookback_seconds: int = 86400) -> set[int]:
        import time as _time

        mt5 = self._load()
        now = _time.time()
        deals = mt5.history_deals_get(now - lookback_seconds, now)
        closed: set[int] = set()
        if not deals:
            return closed
        DEAL_ENTRY_OUT = getattr(mt5, "DEAL_ENTRY_OUT", 1)
        DEAL_ENTRY_INOUT = getattr(mt5, "DEAL_ENTRY_INOUT", 2)
        for d in deals:
            entry = int(getattr(d, "entry", -1))
            if entry in (DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT):
                closed.add(int(d.position_id))
        return closed

    def volume_spec(self, symbol: str) -> tuple[float, float, float]:
        mt5 = self._load()
        mt5.symbol_select(symbol, True)
        info = mt5.symbol_info(symbol)
        if info is None:
            return 0.01, 100.0, 0.01
        return float(info.volume_min), float(info.volume_max), float(info.volume_step)

    def _filling(self, symbol: str) -> int:
        mt5 = self._load()
        info = mt5.symbol_info(symbol)
        filling = getattr(info, "filling_mode", 0) if info else 0
        fok = getattr(mt5, "ORDER_FILLING_FOK", 0)
        ioc = getattr(mt5, "ORDER_FILLING_IOC", 1)
        ret = getattr(mt5, "ORDER_FILLING_RETURN", 2)
        if filling & 1:
            return fok
        if filling & 2:
            return ioc
        return ret

    def send_market(self, symbol: str, order_type: int, volume: float, sl: float, tp: float, magic: int, comment: str) -> int | None:
        mt5 = self._load()
        mt5.symbol_select(symbol, True)
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return None
        price = tick.ask if order_type == 0 else tick.bid
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": mt5.ORDER_TYPE_BUY if order_type == 0 else mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": sl,
            "tp": tp,
            "deviation": 30,
            "magic": magic,
            "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(symbol),
        }
        result = mt5.order_send(request)
        if result is None or result.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_DONE_PARTIAL):
            return None
        tag = comment[:31]
        # Prefer live position ticket matched by comment (deal/order ids break closes).
        for _ in range(8):
            rows = self.positions() or []
            for p in reversed(rows):
                if tag and (p.comment or "").strip() == tag:
                    return p.ticket
            pos_id = int(getattr(result, "position", 0) or 0)
            if pos_id and any(p.ticket == pos_id for p in rows):
                return pos_id
            for p in reversed(rows):
                if p.symbol == symbol and p.type == order_type:
                    return p.ticket
            time.sleep(0.05)
        pos_id = int(getattr(result, "position", 0) or 0)
        if pos_id:
            return pos_id
        return int(result.order or result.deal or 0) or None

    def close_volume(self, ticket: int, symbol: str, order_type: int, volume: float, magic: int) -> bool:
        mt5 = self._load()
        pos = self.position_by_ticket(ticket)
        if pos is not None:
            symbol = pos.symbol
            order_type = pos.type
            volume = min(volume, pos.volume) if volume > 0 else pos.volume
        mt5.symbol_select(symbol, True)
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return False
        close_type = mt5.ORDER_TYPE_SELL if order_type == 0 else mt5.ORDER_TYPE_BUY
        price = tick.bid if order_type == 0 else tick.ask
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": ticket,
            "symbol": symbol,
            "volume": volume,
            "type": close_type,
            "price": price,
            "deviation": 30,
            "magic": magic,
            "comment": "copy-close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(symbol),
        }
        result = mt5.order_send(request)
        return bool(result and result.retcode in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_DONE_PARTIAL))

    def modify_sltp(self, ticket: int, sl: float, tp: float) -> bool:
        mt5 = self._load()
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "sl": sl,
            "tp": tp,
        }
        result = mt5.order_send(request)
        return bool(result and result.retcode == mt5.TRADE_RETCODE_DONE)

    def position_by_ticket(self, ticket: int) -> Position | None:
        rows = self.positions()
        if rows is None:
            return None
        for p in rows:
            if p.ticket == ticket:
                return p
        return None

    def positions_by_comment(self, comment: str) -> list[Position]:
        tag = (comment or "").strip()
        if not tag:
            return []
        rows = self.positions() or []
        return [p for p in rows if (p.comment or "").strip() == tag]


def probe_account(path: str, login: int, password: str, server: str) -> ProbeResult:
    session = RealMt5Session()
    try:
        err = session.connect(path, login, password, server)
        if err:
            return ProbeResult(ok=False, error=err)
        return ProbeResult(
            ok=True,
            symbols=session.symbols(),
            account=session.account_label(),
            login=login,
            server=server,
        )
    except ImportError:
        return ProbeResult(ok=False, error="MetaTrader 5 support is missing. Restart the app after installing Python packages.")
    except Exception as exc:
        return ProbeResult(ok=False, error=explain_mt5_error(exc))
    finally:
        session.shutdown()
