import json
import time

from copier.manager import CopierManager
from copier.store import ConfigStore


def test_backend_pushes_log_to_subscribers(tmp_path):
    manager = CopierManager(store=ConfigStore(tmp_path / "config.json"))
    q = manager.subscribe()
    hello = manager.subscribe()
    first = q.get(timeout=1)
    assert first["type"] == "status"
    manager._push_log({"ts": time.time(), "level": "ok", "message": "Opened EURUSD 0.1", "master_id": "m"})
    payload = q.get(timeout=1)
    assert payload["type"] == "log"
    assert "Opened EURUSD" in payload["event"]["message"]
    assert json.dumps(payload)
    hello.get(timeout=1)
    manager.unsubscribe(q)
    manager.unsubscribe(hello)


def test_ensure_without_slaves_does_not_start(tmp_path):
    manager = CopierManager(store=ConfigStore(tmp_path / "config.json"))
    snap = manager.ensure_running()
    assert snap["running"] is False
    assert snap["workers"] == 0
