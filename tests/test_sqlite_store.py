from pathlib import Path

from copier.db import CopierDB
from copier.tickets import TicketStore


def test_ticket_bind_get_abandon_idempotent(tmp_path: Path):
    store = TicketStore(tmp_path / "tickets.json")
    assert store.get("m1", 10, "s1") is None
    store.bind("m1", 10, "s1", 500, volume=0.2)
    assert store.get("m1", 10, "s1") == 500
    assert store.has_active("m1", 10, "s1")
    store.bind("m1", 10, "s1", 500, volume=0.2)
    assert store.get("m1", 10, "s1") == 500
    store.abandon("m1", 10, "s1")
    assert store.is_abandoned("m1", 10, "s1")
    assert store.get("m1", 10, "s1") is None
    assert not store.has_active("m1", 10, "s1")


def test_unbind_marks_closed(tmp_path: Path):
    store = TicketStore(tmp_path / "copier.db")
    store.bind("m1", 11, "s1", 600)
    store.unbind("m1", 11, "s1")
    assert not store.has_active("m1", 11, "s1")
    assert not store.is_abandoned("m1", 11, "s1")


def test_claim_open_blocks_duplicate(tmp_path: Path):
    store = TicketStore(tmp_path / "claim.db")
    assert store.claim_open("m1", 77, "s1", 0.1) is True
    assert store.has_active("m1", 77, "s1")
    assert store.claim_open("m1", 77, "s1", 0.1) is False
    store.bind("m1", 77, "s1", 9001, 0.1)
    assert store.get("m1", 77, "s1") == 9001
    assert store.claim_open("m1", 77, "s1", 0.1) is False


def test_event_insert_unique_and_status(tmp_path: Path):
    db = CopierDB(tmp_path / "events.db")
    ok = db.insert_event(
        event_id="e1",
        master_id="m1",
        master_ticket=9,
        kind="open",
        symbol="EURUSD",
        side=0,
        volume=0.1,
        payload={"kind": "open"},
        seq=1,
    )
    assert ok is True
    assert db.insert_event("e1", "m1", 9, "open") is False
    ev = db.get_event("e1")
    assert ev is not None
    assert ev["status"] == "pending"
    db.set_event_status("e1", "processing")
    db.set_event_status("e1", "success")
    assert db.get_event("e1")["status"] == "success"
    db.insert_event("e2", "m1", 9, "close")
    db.set_event_status("e2", "failed")
    assert db.unfinished_count() == 1


def test_migrate_tickets_json(tmp_path: Path, monkeypatch):
    import copier.db as dbmod

    tickets_json = tmp_path / "tickets.json"
    tickets_json.write_text(
        '{"m1:42": {"slaves": {"s1": 900}, "abandoned": {"s2": true}}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(dbmod, "TICKETS_JSON", tickets_json)
    db = CopierDB(tmp_path / "copier.db")
    assert db.get_ticket("m1", 42, "s1") == 900
    assert db.is_abandoned("m1", 42, "s2")
