from __future__ import annotations

import json
import os
import time
from typing import Any

from copier.models import Position
from copier.mt5_client import ProbeResult
from copier.store import DATA_DIR

DEMO_SERVER = "TradeMate-Demo"
LEDGER_PATH = DATA_DIR / "demo_ledger.json"
LOCK_PATH = DATA_DIR / "demo_ledger.lock"

DEMO_ACCOUNTS: dict[int, dict[str, str]] = {
    10001: {"password": "MasterDemo1", "name": "Gold Master"},
    10002: {"password": "SlaveDemo1", "name": "Gold Full size"},
    10003: {"password": "SlaveDemo2", "name": "Gold Half lots"},
    10004: {"password": "SlaveDemo3", "name": "Gold Double lots"},
    10011: {"password": "MasterDemo2", "name": "FX Master"},
    10012: {"password": "SlaveDemo4", "name": "FX Same lots"},
    10013: {"password": "SlaveDemo5", "name": "FX Quarter lots"},
    10021: {"password": "MasterDemo3", "name": "Mixed Master"},
    10022: {"password": "SlaveDemo6", "name": "Mixed EUR only"},
    10023: {"password": "SlaveDemo7", "name": "Mixed Gold alias"},
}

DEMO_SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "GOLD"]


def is_demo_server(server: str) -> bool:
    return (server or "").strip().lower() in {DEMO_SERVER.lower(), "demo"}


def _locked(fn):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 8
    while True:
        try:
            handle = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(handle)
            break
        except FileExistsError:
            if time.time() > deadline:
                try:
                    LOCK_PATH.unlink()
                except OSError:
                    pass
                continue
            time.sleep(0.02)
    try:
        return fn()
    finally:
        try:
            LOCK_PATH.unlink()
        except OSError:
            pass


def _empty() -> dict[str, Any]:
    return {"next_ticket": 1, "accounts": {}}


def _load() -> dict[str, Any]:
    if not LEDGER_PATH.exists():
        return _empty()
    try:
        return json.loads(LEDGER_PATH.read_text(encoding="utf-8") or "{}") or _empty()
    except json.JSONDecodeError:
        return _empty()


def _save(data: dict[str, Any]) -> None:
    LEDGER_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _bucket(data: dict[str, Any], login: int) -> dict[str, Any]:
    key = str(int(login))
    accounts = data.setdefault("accounts", {})
    if key not in accounts:
        accounts[key] = {"positions": [], "closed": []}
    return accounts[key]


def demo_open(
    login: int,
    symbol: str,
    side: int,
    volume: float,
    sl: float = 0.0,
    tp: float = 0.0,
    comment: str = "",
) -> int:
    symbol = (symbol or "EURUSD").strip().upper()
    if symbol not in DEMO_SYMBOLS:
        raise ValueError(f"Unknown symbol {symbol}")
    volume = round(float(volume), 2)
    if volume <= 0:
        raise ValueError("Volume must be greater than 0")

    def inner() -> int:
        data = _load()
        bucket = _bucket(data, login)
        ticket = int(data.get("next_ticket") or 1)
        data["next_ticket"] = ticket + 1
        bucket["positions"].append(
            {
                "ticket": ticket,
                "symbol": symbol,
                "type": 1 if side == 1 else 0,
                "volume": volume,
                "sl": float(sl or 0),
                "tp": float(tp or 0),
                "price_open": 1.0,
                "time_msc": int(time.time() * 1000),
                "comment": (comment or "")[:31],
            }
        )
        _save(data)
        return ticket

    return _locked(inner)


def demo_close(login: int, ticket: int, volume: float | None = None) -> bool:
    def inner() -> bool:
        data = _load()
        bucket = _bucket(data, login)
        kept = []
        found = False
        for row in bucket["positions"]:
            if int(row["ticket"]) != int(ticket):
                kept.append(row)
                continue
            found = True
            close_vol = float(volume) if volume is not None else float(row["volume"])
            left = round(float(row["volume"]) - close_vol, 8)
            if left > 1e-8:
                row["volume"] = left
                kept.append(row)
            else:
                bucket["closed"].append(int(ticket))
        bucket["positions"] = kept
        _save(data)
        return found

    return _locked(inner)


def demo_modify(login: int, ticket: int, sl: float, tp: float) -> bool:
    def inner() -> bool:
        data = _load()
        bucket = _bucket(data, login)
        for row in bucket["positions"]:
            if int(row["ticket"]) == int(ticket):
                row["sl"] = float(sl or 0)
                row["tp"] = float(tp or 0)
                _save(data)
                return True
        return False

    return _locked(inner)


def demo_positions(login: int) -> list[Position]:
    def inner() -> list[Position]:
        data = _load()
        bucket = _bucket(data, login)
        out = []
        for row in bucket["positions"]:
            out.append(
                Position(
                    ticket=int(row["ticket"]),
                    symbol=str(row["symbol"]),
                    type=int(row["type"]),
                    volume=float(row["volume"]),
                    sl=float(row.get("sl") or 0),
                    tp=float(row.get("tp") or 0),
                    price_open=float(row.get("price_open") or 0),
                    time_msc=int(row.get("time_msc") or 0),
                    comment=str(row.get("comment") or ""),
                )
            )
        return out

    return _locked(inner)


def demo_closed(login: int) -> set[int]:
    def inner() -> set[int]:
        data = _load()
        bucket = _bucket(data, login)
        return {int(t) for t in bucket.get("closed") or []}

    return _locked(inner)


class DemoMt5Session:
    """In-app broker for presentations. Same fields as a real account: server, login, password."""

    def __init__(self) -> None:
        self.connected = False
        self._login = 0
        self._server = DEMO_SERVER

    def connect(self, path: str, login: int, password: str, server: str) -> str | None:
        if not is_demo_server(server):
            return "Not a presentation demo server"
        account = DEMO_ACCOUNTS.get(int(login))
        if account is None or account["password"] != password:
            return "Login failed. Use the presentation login and password."
        self._login = int(login)
        self._server = DEMO_SERVER
        self.connected = True

        def inner() -> None:
            data = _load()
            _bucket(data, self._login)
            _save(data)

        _locked(inner)
        return None

    def shutdown(self) -> None:
        self.connected = False

    def positions(self) -> list[Position] | None:
        if not self.connected:
            return None
        return demo_positions(self._login)

    def symbols(self) -> list[str]:
        return list(DEMO_SYMBOLS)

    def account_label(self) -> str:
        name = DEMO_ACCOUNTS.get(self._login, {}).get("name", "")
        return f"{self._login} @ {self._server}" + (f" ({name})" if name else "")

    def account_equity(self) -> float:
        return 10_000.0

    def history_closed_tickets(self, lookback_seconds: int = 86400) -> set[int]:
        return demo_closed(self._login)

    def volume_spec(self, symbol: str) -> tuple[float, float, float]:
        return 0.01, 100.0, 0.01

    def send_market(self, symbol: str, order_type: int, volume: float, sl: float, tp: float, magic: int, comment: str) -> int | None:
        if not self.connected:
            return None
        try:
            return demo_open(self._login, symbol, order_type, volume, sl, tp, comment=comment)
        except ValueError:
            return None

    def close_volume(self, ticket: int, symbol: str, order_type: int, volume: float, magic: int) -> bool:
        if not self.connected:
            return False
        return demo_close(self._login, ticket, volume)

    def positions_by_comment(self, comment: str) -> list[Position]:
        tag = (comment or "").strip()
        if not tag:
            return []
        return [p for p in (self.positions() or []) if (p.comment or "").strip() == tag]

    def modify_sltp(self, ticket: int, sl: float, tp: float) -> bool:
        if not self.connected:
            return False
        return demo_modify(self._login, ticket, sl, tp)

    def position_by_ticket(self, ticket: int) -> Position | None:
        for pos in demo_positions(self._login):
            if pos.ticket == ticket:
                return pos
        return None


def _slave(login: int, lots: float, maps) -> "SlaveAccount":
    from copier.models import SlaveAccount

    info = DEMO_ACCOUNTS[login]
    return SlaveAccount(
        name=info["name"],
        server=DEMO_SERVER,
        login=login,
        password=info["password"],
        dry_run=False,
        lot_multiplier=lots,
        max_lot=10.0,
        symbol_maps=maps,
    )


def presentation_config() -> list:
    from copier.models import MasterAccount, SymbolMap

    fx_gold = [
        SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD"),
        SymbolMap(master_symbol="XAUUSD", slave_symbol="XAUUSD"),
    ]
    gold_alias = [
        SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD"),
        SymbolMap(master_symbol="XAUUSD", slave_symbol="GOLD"),
    ]
    fx_only = [SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD")]
    gold_only = [SymbolMap(master_symbol="XAUUSD", slave_symbol="GOLD")]

    return [
        MasterAccount(
            name=DEMO_ACCOUNTS[10001]["name"],
            server=DEMO_SERVER,
            login=10001,
            password=DEMO_ACCOUNTS[10001]["password"],
            copy_existing=True,
            poll_ms=50,
            slaves=[
                _slave(10002, 1.0, fx_gold),
                _slave(10003, 0.5, gold_alias),
                _slave(10004, 2.0, fx_gold),
            ],
        ),
        MasterAccount(
            name=DEMO_ACCOUNTS[10011]["name"],
            server=DEMO_SERVER,
            login=10011,
            password=DEMO_ACCOUNTS[10011]["password"],
            copy_existing=True,
            poll_ms=50,
            slaves=[
                _slave(10012, 1.0, fx_only),
                _slave(10013, 0.25, fx_only),
            ],
        ),
        MasterAccount(
            name=DEMO_ACCOUNTS[10021]["name"],
            server=DEMO_SERVER,
            login=10021,
            password=DEMO_ACCOUNTS[10021]["password"],
            copy_existing=True,
            poll_ms=50,
            slaves=[
                _slave(10022, 1.0, fx_only),
                _slave(10023, 1.5, gold_only),
            ],
        ),
    ]
