from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


def new_id() -> str:
    return uuid4().hex[:12]


class SymbolMap(BaseModel):
    master_symbol: str
    slave_symbol: str


class SlaveAccount(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str = ""
    server: str
    login: int
    password: str
    mt5_path: str = ""
    dry_run: bool = True
    lot_multiplier: float = 1.0
    max_lot: float = 10.0
    reverse: bool = False
    risk_percent: float = 0.0
    symbol_maps: list[SymbolMap] = Field(default_factory=list)


class MasterAccount(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str = ""
    server: str
    login: int
    password: str
    mt5_path: str = ""
    copy_existing: bool = False
    poll_ms: int = 50
    slaves: list[SlaveAccount] = Field(default_factory=list)


class AppConfig(BaseModel):
    masters: list[MasterAccount] = Field(default_factory=list)


class Position(BaseModel):
    ticket: int
    symbol: str
    type: int
    volume: float
    sl: float = 0.0
    tp: float = 0.0
    price_open: float = 0.0
    time_msc: int = 0
    comment: str = ""


class CopyEvent(BaseModel):
    kind: Literal["open", "close", "partial", "modify"]
    master_id: str
    master_ticket: int
    symbol: str
    type: int
    volume: float
    sl: float = 0.0
    tp: float = 0.0
    closed_volume: float = 0.0
    previous_volume: float = 0.0
    detected_at: float = 0.0


class LogEvent(BaseModel):
    ts: float
    level: str
    master_id: str = ""
    slave_id: str = ""
    message: str
    latency_ms: float | None = None
    kind: str = ""
