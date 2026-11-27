from copier.engine import MasterTracker, map_symbol, should_close
from copier.models import Position


def pos(ticket, symbol="EURUSD", volume=1.0, sl=0.0, tp=0.0, typ=0):
    return Position(ticket=ticket, symbol=symbol, type=typ, volume=volume, sl=sl, tp=tp)


def test_disconnect_emits_nothing():
    t = MasterTracker("m1")
    t.seed([pos(1)])
    assert t.update(None) == []
    assert t.update(None) == []


def test_seed_without_copy_existing_skips_opens():
    t = MasterTracker("m1", copy_existing=False)
    events = t.update([pos(1), pos(2)])
    assert events == []
    events = t.update([pos(1), pos(2), pos(3)])
    assert [e.kind for e in events] == ["open"]
    assert events[0].master_ticket == 3


def test_copy_existing_opens_on_first_snapshot():
    t = MasterTracker("m1", copy_existing=True)
    events = t.update([pos(7)])
    assert len(events) == 1
    assert events[0].kind == "open"


def test_partial_and_modify_and_close():
    t = MasterTracker("m1")
    t.seed([pos(1, volume=1.0, sl=1.1, tp=2.2)])
    events = t.update([pos(1, volume=0.4, sl=1.1, tp=2.2)])
    assert events[0].kind == "partial"
    assert events[0].closed_volume == 0.6
    events = t.update([pos(1, volume=0.4, sl=1.2, tp=2.2)])
    assert events[0].kind == "modify"
    events = t.update([])
    assert events[0].kind == "close"


def test_map_symbol():
    mapping = {"XAUUSD": "XAUUSD+", "BTCUSD": ""}
    assert map_symbol("XAUUSD", mapping) == "XAUUSD+"
    assert map_symbol("BTCUSD", mapping) is None
    assert map_symbol("EURUSD", mapping) is None


def test_should_close_when_connected_and_gone():
    # Disconnect: never close from a missing snapshot.
    assert should_close(False, 1, set(), {1}) is False
    # Still open on master: do not close.
    assert should_close(True, 1, {1}, {1}) is False
    # Connected and gone from open book: close immediately (history optional).
    assert should_close(True, 1, set(), set()) is True
    assert should_close(True, 1, set(), {1}) is True
