from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from copier.demo_broker import DEMO_ACCOUNTS, demo_close, demo_open, demo_positions, presentation_config
from copier.manager import CopierManager
from copier.models import AppConfig, MasterAccount, SlaveAccount, SymbolMap
from copier.probe import probe_isolated
from copier.servers import search_servers
from copier.store import ConfigStore

STATIC = Path(__file__).parent / "static"
store = ConfigStore()
manager = CopierManager(store=store)

app = FastAPI(title="Meta Trade Copier")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(RequestValidationError)
async def validation_toast(request: Request, exc: RequestValidationError) -> JSONResponse:
    messages = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", []) if p != "body")
        msg = err.get("msg") or "Invalid value"
        if loc == "login" or "login" in loc:
            messages.append("Enter the account login number")
        elif loc == "server" or "server" in loc:
            messages.append("Enter the server name")
        else:
            messages.append(msg.replace("Value error, ", ""))
    return JSONResponse(status_code=400, content={"detail": messages[0] if messages else "Please check the form"})


def _as_login(value) -> int:
    if value is None or value == "":
        raise ValueError("Enter the account login number")
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("Login must be the account number, digits only") from exc


class MasterIn(BaseModel):
    name: str = ""
    server: str
    login: int
    password: str = ""
    mt5_path: str = ""
    copy_existing: bool = False
    poll_ms: int = 50

    @field_validator("login", mode="before")
    @classmethod
    def login_int(cls, value):
        return _as_login(value)


class SlaveIn(BaseModel):
    name: str = ""
    server: str
    login: int
    password: str = ""
    mt5_path: str = ""
    dry_run: bool = True
    lot_multiplier: float = 1.0
    max_lot: float = 10.0
    reverse: bool = False
    risk_percent: float = 0.0

    @field_validator("login", mode="before")
    @classmethod
    def login_int(cls, value):
        return _as_login(value)


class MapsIn(BaseModel):
    symbol_maps: list[SymbolMap] = Field(default_factory=list)


class ProbeIn(BaseModel):
    server: str = ""
    login: int | None = None
    password: str = ""
    mt5_path: str = ""
    master_id: str | None = None
    slave_id: str | None = None

    @field_validator("login", mode="before")
    @classmethod
    def login_int(cls, value):
        if value is None or value == "":
            return None
        return _as_login(value)


def _mask_master(master: MasterAccount) -> dict:
    data = master.model_dump()
    data["has_password"] = bool(master.password)
    data["password"] = ""
    for slave in data["slaves"]:
        slave["has_password"] = bool(slave.get("password"))
        slave["password"] = ""
    return data


def _password(existing: str, incoming: str) -> str:
    return incoming if incoming else existing


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/state")
def state() -> dict:
    cfg = store.get()
    snap = manager.snapshot()
    return {
        "masters": [_mask_master(m) for m in cfg.masters],
        "running": snap["running"],
        "workers": snap["workers"],
        "logs": snap["logs"],
        "links": snap.get("links") or {},
        "positions": snap.get("positions") or {},
    }


@app.post("/api/masters")
def add_master(body: MasterIn) -> dict:
    if not body.password:
        raise HTTPException(400, "Password is required")
    payload = body.model_dump()
    payload["mt5_path"] = (body.mt5_path or "").strip()
    master = MasterAccount(**payload)
    store.add_master(master)
    return _mask_master(master)


@app.put("/api/masters/{master_id}")
def update_master(master_id: str, body: MasterIn) -> dict:
    try:
        current = store.find_master(master_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    updated = store.update_master(
        master_id,
        name=body.name,
        server=body.server,
        login=body.login,
        password=_password(current.password, body.password),
        mt5_path=(body.mt5_path or current.mt5_path or "").strip(),
        copy_existing=body.copy_existing,
        poll_ms=body.poll_ms,
    )
    return _mask_master(updated)


@app.delete("/api/masters/{master_id}")
def delete_master(master_id: str) -> dict:
    store.delete_master(master_id)
    return {"ok": True}


@app.post("/api/masters/{master_id}/slaves")
def add_slave(master_id: str, body: SlaveIn) -> dict:
    if not body.password:
        raise HTTPException(400, "Password is required")
    try:
        payload = body.model_dump()
        payload["mt5_path"] = (body.mt5_path or "").strip()
        slave = store.add_slave(master_id, SlaveAccount(**payload))
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return slave.model_dump() | {"password": "", "has_password": True}


@app.put("/api/masters/{master_id}/slaves/{slave_id}")
def update_slave(master_id: str, slave_id: str, body: SlaveIn) -> dict:
    try:
        master = store.find_master(master_id)
        current = next(s for s in master.slaves if s.id == slave_id)
    except (KeyError, StopIteration) as exc:
        raise HTTPException(404, "Slave not found") from exc
    updated = store.update_slave(
        master_id,
        slave_id,
        name=body.name,
        server=body.server,
        login=body.login,
        password=_password(current.password, body.password),
        mt5_path=(body.mt5_path or current.mt5_path or "").strip(),
        dry_run=body.dry_run,
        lot_multiplier=body.lot_multiplier,
        max_lot=body.max_lot,
        reverse=body.reverse,
        risk_percent=body.risk_percent,
    )
    data = updated.model_dump()
    data["password"] = ""
    data["has_password"] = True
    return data


@app.delete("/api/masters/{master_id}/slaves/{slave_id}")
def delete_slave(master_id: str, slave_id: str) -> dict:
    try:
        store.delete_slave(master_id, slave_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@app.put("/api/masters/{master_id}/slaves/{slave_id}/maps")
def set_maps(master_id: str, slave_id: str, body: MapsIn) -> dict:
    try:
        updated = store.set_maps(master_id, slave_id, body.symbol_maps)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    data = updated.model_dump()
    data["password"] = ""
    return data


@app.get("/api/servers")
def list_servers(q: str = "") -> dict:
    extra: list[str] = []
    for master in store.get().masters:
        extra.append(master.server)
        extra.extend(s.server for s in master.slaves)
    return {"servers": search_servers(q, extra)}


@app.post("/api/probe")
def probe(body: ProbeIn) -> dict:
    password = body.password
    login = body.login
    server = body.server
    if body.master_id:
        master = store.find_master(body.master_id)
        if body.slave_id:
            slave = next((s for s in master.slaves if s.id == body.slave_id), None)
            if not slave:
                raise HTTPException(404, "Slave not found")
            password = password or slave.password
            login = login if login is not None else slave.login
            server = server or slave.server
        else:
            password = password or master.password
            login = login if login is not None else master.login
            server = server or master.server
    if not password:
        raise HTTPException(400, "Enter the account password")
    if login is None:
        raise HTTPException(400, "Enter the account login number")
    if not server:
        raise HTTPException(400, "Enter the server name")
    web_url = (body.mt5_path or "").strip()
    if not web_url and body.master_id:
        master = store.find_master(body.master_id)
        if body.slave_id:
            slave = next((s for s in master.slaves if s.id == body.slave_id), None)
            web_url = (slave.mt5_path if slave else "") or ""
        else:
            web_url = master.mt5_path or ""
    result = probe_isolated(web_url, login, password, server)
    return result.__dict__


class DemoTradeIn(BaseModel):
    login: int | None = None
    symbol: str = "EURUSD"
    side: str = "buy"
    volume: float = 0.1


@app.post("/api/demo/seed")
def seed_demo() -> dict:
    if manager.running:
        manager.stop()
    masters = presentation_config()
    store.save(AppConfig(masters=masters))
    first = _mask_master(masters[0])
    first["masters"] = [_mask_master(m) for m in masters]
    return first


@app.post("/api/demo/open")
def open_demo_trade(body: DemoTradeIn) -> dict:
    login = body.login
    if login is None:
        cfg = store.get()
        if not cfg.masters:
            raise HTTPException(400, "Add a master first")
        login = cfg.masters[0].login
    if int(login) not in DEMO_ACCOUNTS:
        raise HTTPException(400, "Use a presentation demo login")
    side = 1 if str(body.side).lower() in ("sell", "1") else 0
    try:
        ticket = demo_open(int(login), body.symbol, side, body.volume)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "ticket": ticket, "login": login, "symbol": body.symbol.upper()}


@app.post("/api/demo/close-all")
def close_demo_trades(body: DemoTradeIn) -> dict:
    login = body.login
    if login is None:
        cfg = store.get()
        if not cfg.masters:
            raise HTTPException(400, "Add a master first")
        login = cfg.masters[0].login
    for pos in demo_positions(int(login)):
        demo_close(int(login), pos.ticket)
    return {"ok": True, "login": login}


@app.post("/api/copier/ensure")
def ensure_copier() -> dict:
    try:
        return manager.ensure_running()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/copier/start")
def start_copier() -> dict:
    try:
        manager.start()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return manager.snapshot()


@app.post("/api/copier/stop")
def stop_copier() -> dict:
    manager.stop()
    return manager.snapshot()


@app.get("/api/masters/{master_id}/reconciliation")
def reconciliation(master_id: str) -> dict:
    try:
        return manager.reconciliation(master_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/logs")
def logs() -> dict:
    return {"logs": list(manager.logs)[:200], "running": manager.running, "ts": time.time()}


@app.get("/api/events")
async def events() -> StreamingResponse:
    q = manager.subscribe()

    async def gen():
        try:
            while True:
                payload = await asyncio.to_thread(q.get)
                yield f"data: {json.dumps(payload)}\n\n"
        finally:
            manager.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
