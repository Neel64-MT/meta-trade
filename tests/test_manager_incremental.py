from __future__ import annotations

from dataclasses import dataclass, field

from copier.manager import CopierManager
from copier.models import MasterAccount, SlaveAccount, SymbolMap
from copier.store import ConfigStore


@dataclass
class DummyEvent:
    _set: bool = False

    def set(self) -> None:
        self._set = True

    def is_set(self) -> bool:
        return self._set


@dataclass
class DummyProcess:
    name: str = ""
    daemon: bool = False
    _alive: bool = True
    started: bool = False

    def start(self) -> None:
        self.started = True
        self._alive = True

    def join(self, timeout=None) -> None:
        self._alive = False

    def terminate(self) -> None:
        self._alive = False

    def is_alive(self) -> bool:
        return self._alive


@dataclass
class DummyCtx:
    events: list = field(default_factory=list)
    processes: list = field(default_factory=list)

    def Event(self):
        ev = DummyEvent()
        self.events.append(ev)
        return ev

    def Queue(self):
        return object()

    def Process(self, target=None, args=(), name="", daemon=False):
        proc = DummyProcess(name=name, daemon=daemon)
        self.processes.append((proc, target, args, name))
        return proc

    def Manager(self):
        return DummyManager()


class DummyManager:
    def dict(self):
        return {}

    def Queue(self):
        return object()


def _seed(store: ConfigStore, slaves: list[SlaveAccount] | None = None) -> MasterAccount:
    slave_list = slaves or [
        SlaveAccount(
            id="s1",
            name="S1",
            server="TradeMate-Demo",
            login=10002,
            password="SlaveDemo1",
            dry_run=True,
            symbol_maps=[SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD")],
        )
    ]
    master = MasterAccount(
        id="m1",
        name="M1",
        server="TradeMate-Demo",
        login=10001,
        password="MasterDemo1",
        slaves=slave_list,
    )
    store.add_master(master)
    return master


def test_ensure_running_add_slave_keeps_master_stop_event(tmp_path, monkeypatch):
    store = ConfigStore(tmp_path / "config.json")
    _seed(store)
    mgr = CopierManager(store=store)
    ctx = DummyCtx()
    mgr._ctx = ctx
    monkeypatch.setattr(mgr, "_push_log", lambda *_a, **_k: None)
    monkeypatch.setattr(mgr, "_push_status", lambda *_a, **_k: None)
    monkeypatch.setattr(mgr, "_set_link", lambda *_a, **_k: None)

    mgr.ensure_running()
    assert "m1" in mgr._masters
    master_stop = mgr._masters["m1"].stop
    assert master_stop is not None
    assert master_stop.is_set() is False
    first_master_proc = mgr._masters["m1"].process

    store.add_slave(
        "m1",
        SlaveAccount(
            id="s2",
            name="S2",
            server="TradeMate-Demo",
            login=10003,
            password="SlaveDemo2",
            dry_run=True,
            symbol_maps=[SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD")],
        ),
    )
    mgr.ensure_running()

    assert mgr._masters["m1"].stop is master_stop
    assert master_stop.is_set() is False
    assert mgr._masters["m1"].process is first_master_proc
    assert set(mgr._masters["m1"].slaves) == {"s1", "s2"}


def test_ensure_running_remove_slave_only(tmp_path, monkeypatch):
    store = ConfigStore(tmp_path / "config.json")
    _seed(
        store,
        [
            SlaveAccount(id="s1", server="TradeMate-Demo", login=1, password="a", dry_run=True),
            SlaveAccount(id="s2", server="TradeMate-Demo", login=2, password="b", dry_run=True),
        ],
    )
    mgr = CopierManager(store=store)
    ctx = DummyCtx()
    mgr._ctx = ctx
    monkeypatch.setattr(mgr, "_push_log", lambda *_a, **_k: None)
    monkeypatch.setattr(mgr, "_push_status", lambda *_a, **_k: None)
    monkeypatch.setattr(mgr, "_set_link", lambda *_a, **_k: None)

    mgr.ensure_running()
    master_stop = mgr._masters["m1"].stop
    store.delete_slave("m1", "s2")
    mgr.ensure_running()

    assert mgr._masters["m1"].stop is master_stop
    assert master_stop.is_set() is False
    assert set(mgr._masters["m1"].slaves) == {"s1"}
