from copier.lots import normalize_volume, partial_close_volume, risk_volume, slave_volume


def test_normalize_and_cap():
    assert slave_volume(1.23, 1.0, 10, 0.01, 100, 0.01) == 1.23
    assert slave_volume(1.0, 0.5, 10, 0.01, 100, 0.01) == 0.5
    assert slave_volume(20, 1.0, 5, 0.01, 100, 0.01) == 5.0


def test_step_rounds_down():
    assert normalize_volume(0.019, 0.01, 100, 0.01) == 0.01
    assert normalize_volume(0.004, 0.01, 100, 0.01) == 0.0


def test_partial_proportion():
    # master 1.0 -> 0.4 closed 0.6; slave had 2.0 -> close 1.2
    assert partial_close_volume(2.0, 0.6, 1.0, 0.01, 100, 0.01) == 1.2


def test_risk_volume_from_equity():
    assert risk_volume(10_000, 1.0, 10, 0.01, 100, 0.01) == 0.1
    assert risk_volume(10_000, 2.0, 0.05, 0.01, 100, 0.01) == 0.05
    assert risk_volume(0, 1.0, 10, 0.01, 100, 0.01) == 0.0
    assert risk_volume(10_000, 0, 10, 0.01, 100, 0.01) == 0.0
