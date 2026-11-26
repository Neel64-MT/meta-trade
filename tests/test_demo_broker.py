from copier.demo_broker import DemoMt5Session, demo_open, presentation_config
from copier.session_factory import open_broker_session


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr("copier.demo_broker.LEDGER_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr("copier.demo_broker.LOCK_PATH", tmp_path / "ledger.lock")


def test_demo_login_and_copy_fields(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    session, err = open_broker_session(10001, "MasterDemo1", "TradeMate-Demo")
    assert err is None
    assert session is not None
    assert "EURUSD" in session.symbols()
    session.shutdown()


def test_demo_rejects_bad_password(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    session, err = open_broker_session(10001, "wrong", "TradeMate-Demo")
    assert session is None
    assert "Login failed" in err


def test_demo_open_shows_on_master(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    ticket = demo_open(10001, "EURUSD", 0, 0.1)
    session = DemoMt5Session()
    assert session.connect("", 10001, "MasterDemo1", "TradeMate-Demo") is None
    tickets = {p.ticket for p in session.positions() or []}
    assert ticket in tickets
    session.shutdown()


def test_presentation_has_three_masters_and_seven_slaves():
    masters = presentation_config()
    assert len(masters) == 3
    slaves = [s for m in masters for s in m.slaves]
    assert len(slaves) == 7
    assert masters[0].slaves[1].lot_multiplier == 0.5
    assert masters[0].slaves[1].symbol_maps[-1].slave_symbol == "GOLD"
