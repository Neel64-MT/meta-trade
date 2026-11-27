from pathlib import Path

from copier.db import CopierDB
from copier.manager import CopierManager
from copier.models import AppConfig, MasterAccount, SlaveAccount, SymbolMap
from copier.store import ConfigStore


def _store(tmp_path: Path) -> ConfigStore:
    path = tmp_path / "config.json"
    cfg = AppConfig(
        masters=[
            MasterAccount(
                id="m1",
                name="Master",
                server="TradeMate-Demo",
                login=10001,
                password="x",
                slaves=[
                    SlaveAccount(
                        id="s1",
                        name="Slave A",
                        server="TradeMate-Demo",
                        login=10002,
                        password="x",
                        symbol_maps=[SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD")],
                    ),
                    SlaveAccount(
                        id="s2",
                        name="Slave B",
                        server="TradeMate-Demo",
                        login=10003,
                        password="x",
                    ),
                ],
            )
        ]
    )
    path.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return ConfigStore(path)


def test_reconciliation_missing_extra_ok(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Point DB at temp so we do not touch project data/
    db_path = tmp_path / "copier.db"
    monkeypatch.setattr("copier.manager.CopierDB", lambda path=None: CopierDB(db_path))
    monkeypatch.setattr("copier.db.DB_PATH", db_path)

    store = _store(tmp_path)
    mgr = CopierManager(store=store)
    mgr.positions["m1"] = [
        {"ticket": 10, "symbol": "EURUSD", "type": 0, "volume": 0.1},
        {"ticket": 11, "symbol": "XAUUSD", "type": 0, "volume": 0.2},
    ]
    db = CopierDB(db_path)
    db.bind_ticket("m1", 10, "s1", 500, 0.1)  # ok for s1 ticket 10
    db.bind_ticket("m1", 99, "s1", 777, 0.1)  # extra on s1

    result = mgr.reconciliation("m1")
    assert result["master_id"] == "m1"
    statuses = {(r["status"], r["master_ticket"], r["slave_id"]) for r in result["rows"]}
    assert ("ok", 10, "s1") in statuses
    assert ("missing_on_slave", 11, "s1") in statuses
    assert ("missing_on_slave", 10, "s2") in statuses
    assert ("extra_on_slave", 99, "s1") in statuses
    assert result["match"] is False
    assert all(r["status"] != "ok" for r in result["unmatched"])


def test_reconciliation_match_empty(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "copier.db"
    monkeypatch.setattr("copier.manager.CopierDB", lambda path=None: CopierDB(db_path))
    store = _store(tmp_path)
    mgr = CopierManager(store=store)
    mgr.positions["m1"] = []
    result = mgr.reconciliation("m1")
    assert result["match"] is True
    assert result["unmatched"] == []
