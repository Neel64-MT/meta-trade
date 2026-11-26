from copier.servers import search_servers


def test_lotus_query_finds_lotusfx():
    rows = search_servers("lotus", extra=[])
    names = [r["name"] for r in rows]
    assert any("LotusFX" in n for n in names)
    assert any(n.endswith("-Live") or "Live" in n for n in names)


def test_vantage_query():
    rows = search_servers("vant")
    assert any("Vantage" in r["name"] for r in rows)


def test_saved_server_is_included():
    rows = search_servers("custom", extra=["CustomBroker-Live"])
    assert any(r["name"] == "CustomBroker-Live" for r in rows)
