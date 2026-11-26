from copier.terminals import resolve_mt5_path


def test_keeps_explicit_path():
    assert resolve_mt5_path("LotusFX-Live", r"C:\fake-lotus") == r"C:\fake-lotus"
