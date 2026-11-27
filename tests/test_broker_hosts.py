from copier.broker_hosts import remember_host, remembered_host


def test_remember_and_lookup(tmp_path):
    path = tmp_path / "broker_hosts.json"
    assert remembered_host("LotusFX-Live", path) is None
    remember_host("LotusFX-Live", "web.lotusfx.example", path)
    assert remembered_host("lotusfx-live", path) == "web.lotusfx.example"
    remember_host("LotusFX-Live", "web2.lotusfx.example", path)
    assert remembered_host("LotusFX-Live", path) == "web2.lotusfx.example"
