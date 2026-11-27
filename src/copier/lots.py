from __future__ import annotations

import math


def normalize_volume(volume: float, vmin: float, vmax: float, step: float) -> float:
    if volume <= 0:
        return 0.0
    if step <= 0:
        step = 0.01
    stepped = math.floor((volume + 1e-12) / step) * step
    if stepped + 1e-12 < vmin:
        return 0.0
    stepped = min(vmax, stepped)
    return round(stepped, 8)


def slave_volume(master_volume: float, multiplier: float, max_lot: float, vmin: float, vmax: float, step: float) -> float:
    raw = master_volume * multiplier
    if max_lot > 0:
        raw = min(raw, max_lot)
    return normalize_volume(raw, vmin, vmax, step)


def risk_volume(equity: float, risk_percent: float, max_lot: float, vmin: float, vmax: float, step: float) -> float:
    """Lots from risk% of equity using $1000 notional per 1.0 lot."""
    if equity <= 0 or risk_percent <= 0:
        return 0.0
    raw = (equity * (risk_percent / 100.0)) / 1000.0
    if max_lot > 0:
        raw = min(raw, max_lot)
    return normalize_volume(raw, vmin, vmax, step)


def partial_close_volume(slave_volume_now: float, closed_master: float, previous_master: float, vmin: float, vmax: float, step: float) -> float:
    if previous_master <= 0 or slave_volume_now <= 0:
        return 0.0
    ratio = closed_master / previous_master
    return normalize_volume(slave_volume_now * ratio, vmin, vmax, step)
