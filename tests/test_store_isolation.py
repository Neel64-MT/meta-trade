from copier.models import MasterAccount, SlaveAccount, SymbolMap
from copier.store import ConfigStore


def test_two_masters_keep_separate_slaves(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    a = store.add_master(MasterAccount(name="A", server="S1", login=1, password="p", mt5_path="C:\\a"))
    b = store.add_master(MasterAccount(name="B", server="S2", login=2, password="p", mt5_path="C:\\b"))
    store.add_slave(
        a.id,
        SlaveAccount(
            name="A-child",
            server="V",
            login=10,
            password="t",
            mt5_path="C:\\v",
            symbol_maps=[SymbolMap(master_symbol="EURUSD", slave_symbol="EURUSD+")],
        ),
    )
    store.add_slave(b.id, SlaveAccount(name="B-child", server="W", login=11, password="t", mt5_path="C:\\w"))
    cfg = store.get()
    assert len(cfg.masters) == 2
    assert cfg.masters[0].slaves[0].name == "A-child"
    assert cfg.masters[1].slaves[0].name == "B-child"
    assert cfg.masters[0].slaves[0].symbol_maps[0].slave_symbol == "EURUSD+"
    assert cfg.masters[1].slaves[0].symbol_maps == []
