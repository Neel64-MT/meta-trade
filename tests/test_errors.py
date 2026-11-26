from copier.mt5_client import explain_mt5_error


def test_10003_is_friendly():
    msg = explain_mt5_error((-10003, "IPC initialize failed, MetaTrader 5 x64 not found"))
    assert "not found" in msg.lower() or "MetaTrader" in msg
    assert "-10003" not in msg
