from fastapi.testclient import TestClient

from copier.store import ConfigStore
import web.app as webapp


def test_add_master_slave_and_maps(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    webapp.store = store
    webapp.manager.store = store
    client = TestClient(webapp.app)

    r = client.post(
        "/api/masters",
        json={"name": "M", "server": "LotusFX-Live", "login": 8307, "password": "secret", "mt5_path": "C:\\\\mt5a"},
    )
    assert r.status_code == 200
    master_id = r.json()["id"]
    assert r.json()["password"] == ""

    r = client.post(
        f"/api/masters/{master_id}/slaves",
        json={"name": "S", "server": "Vantage", "login": 99, "password": "trade", "mt5_path": "C:\\\\mt5b", "dry_run": True},
    )
    assert r.status_code == 200
    slave_id = r.json()["id"]

    r = client.put(
        f"/api/masters/{master_id}/slaves/{slave_id}/maps",
        json={"symbol_maps": [{"master_symbol": "XAUUSD", "slave_symbol": "XAUUSD+"}]},
    )
    assert r.status_code == 200
    assert r.json()["symbol_maps"][0]["slave_symbol"] == "XAUUSD+"

    state = client.get("/api/state").json()
    assert len(state["masters"]) == 1
    assert len(state["masters"][0]["slaves"]) == 1
    assert state["running"] is False
