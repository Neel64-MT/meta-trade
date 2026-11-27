from pathlib import Path

from copier.executor import SlaveExecutor
from copier.models import CopyEvent, Position, SlaveAccount, SymbolMap
from copier.tickets import TicketStore
from tests.fake_mt5 import FakeMt5


def make_executor(tmp_path: Path, dry_run=False):
    slave = SlaveAccount(
        id="s1",
        server="Vantage",
        login=1,
        password="x",
        mt5_path="C:\\mt5",
        dry_run=dry_run,
        lot_multiplier=1.0,
        symbol_maps=[SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD+")],
    )
    logs = []
    session = FakeMt5()
    tickets = TicketStore(tmp_path / "tickets.json")
    ex = SlaveExecutor("m1", slave, session, tickets, logs.append)
    return ex, session, tickets, logs


def open_event(**kwargs):
    data = dict(kind="open", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.2, sl=1.0, tp=2.0)
    data.update(kwargs)
    return CopyEvent(**data)


def test_open_maps_symbol_and_is_idempotent(tmp_path):
    ex, session, tickets, logs = make_executor(tmp_path)
    ev = open_event()
    ex.apply(ev, set(), {11}, True)
    ex.apply(ev, set(), {11}, True)
    assert len(session.sent) == 1
    assert session.sent[0]["symbol"] == "EURUSD+"
    assert session.sent[0]["volume"] == 0.2
    assert tickets.get("m1", 11, "s1") == 1000


def test_unmapped_symbol_skipped(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    ex.apply(open_event(symbol="XAUUSD"), set(), {11}, True)
    assert session.sent == []


def test_dry_run_does_not_send(tmp_path):
    ex, session, tickets, logs = make_executor(tmp_path, dry_run=True)
    ex.apply(open_event(), set(), {11}, True)
    assert session.sent == []
    assert tickets.get("m1", 11, "s1") == -11
    assert any("DRY RUN" in e.message for e in logs)


def test_close_when_master_ticket_gone(tmp_path):
    ex, session, tickets, _ = make_executor(tmp_path)
    ex.apply(open_event(), set(), {11}, True)
    close = CopyEvent(kind="close", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.2)
    # Still listed open on master → do not close yet.
    ex.apply(close, history_closed=set(), open_master={11}, connected=True)
    assert session.closed == []
    # Gone from open book while connected → close without waiting for history.
    ex.apply(close, history_closed=set(), open_master=set(), connected=True)
    assert session.closed


def test_disconnect_does_not_close(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    ex.apply(open_event(), set(), {11}, True)
    close = CopyEvent(kind="close", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.2)
    ex.apply(close, history_closed={11}, open_master=set(), connected=False)
    assert session.closed == []


def test_manual_close_not_reopened(tmp_path):
    ex, session, tickets, logs = make_executor(tmp_path)
    ex.apply(open_event(), set(), {11}, True)
    session.positions_list.clear()
    close = CopyEvent(kind="close", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.2)
    ex.apply(close, {11}, set(), True)
    ex.apply(open_event(), set(), {11}, True)
    assert len(session.sent) == 1
    assert any("will not reopen" in e.message or "closed manually" in e.message for e in logs)


def test_partial_and_modify(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    ex.apply(open_event(volume=1.0), set(), {11}, True)
    partial = CopyEvent(
        kind="partial",
        master_id="m1",
        master_ticket=11,
        symbol="EURUSD",
        type=0,
        volume=0.4,
        closed_volume=0.6,
        previous_volume=1.0,
    )
    ex.apply(partial, set(), {11}, True)
    assert session.closed[0]["volume"] == 0.6
    modify = CopyEvent(kind="modify", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.4, sl=1.5, tp=2.5)
    ex.apply(modify, set(), {11}, True)
    assert session.modified[0]["sl"] == 1.5


def test_reverse_flips_buy_to_sell(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    ex.slave.reverse = True
    ex.apply(open_event(type=0), set(), {11}, True)
    assert session.sent[0]["type"] == 1


def test_risk_percent_uses_equity(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    session.equity = 10_000.0
    ex.slave.risk_percent = 1.0
    ex.slave.lot_multiplier = 99.0
    ex.apply(open_event(volume=0.01), set(), {11}, True)
    # 1% of 10000 / 1000 = 0.1 lots
    assert session.sent[0]["volume"] == 0.1


def test_sell_copies_same_side(tmp_path):
    ex, session, _, _ = make_executor(tmp_path)
    ex.apply(open_event(type=1), set(), {11}, True)
    assert session.sent[0]["type"] == 1


def test_close_finds_by_comment_when_map_ticket_wrong(tmp_path):
    ex, session, tickets, _ = make_executor(tmp_path)
    ex.apply(open_event(), set(), {11}, True)
    real = session.positions_list[0]
    # Simulate binding a deal id instead of the position ticket.
    tickets.bind("m1", 11, "s1", 999999, real.volume)
    close = CopyEvent(kind="close", master_id="m1", master_ticket=11, symbol="EURUSD", type=0, volume=0.2)
    ex.apply(close, history_closed=set(), open_master=set(), connected=True)
    assert session.closed
    assert session.closed[0]["ticket"] == real.ticket
    assert not session.positions_list


def test_skip_open_when_comment_already_live(tmp_path):
    ex, session, tickets, logs = make_executor(tmp_path)
    session.positions_list.append(
        Position(ticket=55, symbol="EURUSD+", type=0, volume=0.2, comment="c11")
    )
    ex.apply(open_event(), set(), {11}, True)
    assert session.sent == []
    assert tickets.get("m1", 11, "s1") == 55
    assert any("already open" in e.message for e in logs)
