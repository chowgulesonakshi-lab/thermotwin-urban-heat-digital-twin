"""Future Heat Prediction — physics-informed nowcast for +30 m / +1 h / +2 h (PRD §10.3).

Sun-angle progression re-runs the Shadow Engine for each horizon; ambient air
temperature/humidity are interpolated from the hourly forecast (Open-Meteo) or
the demo scenario curve. Phase 2 replaces the ambient step with a model trained
on historical LST + weather series.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np

from .heat_twin_service import get_twin

HORIZONS = {"now": 0, "30m": 30, "1h": 60, "2h": 120, "3h": 180}
MAX_HORIZON_MIN = 180
TIMELINE_OFFSETS = list(range(0, MAX_HORIZON_MIN + 1, 15))  # Now → +3h, every 15 min


def parse_horizon(h: str) -> int:
    """Parse a forecast horizon and constrain it to the supported 0–180 minute window."""
    value = h.strip().lower()
    if value in HORIZONS:
        return HORIZONS[value]

    value = value.lstrip("+")
    try:
        if value.endswith("m"):
            amount = value[:-1]
            if not amount.isdecimal():
                raise ValueError
            minutes = int(amount)
        elif value.endswith("h"):
            hours = float(value[:-1])
            if not math.isfinite(hours):
                raise ValueError
            raw_minutes = hours * 60
            if not raw_minutes.is_integer():
                raise ValueError
            minutes = int(raw_minutes)
        else:
            if not value.isdecimal():
                raise ValueError
            minutes = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("horizon must be a whole number of minutes between 0 and 180 (3 hours).") from exc

    if not 0 <= minutes <= MAX_HORIZON_MIN:
        raise ValueError("horizon must be between 0 and 180 minutes (3 hours).")
    return minutes


def predict(base: datetime, horizon_min: int, scenario: str, temp_delta: float = 0.0) -> dict:
    twin = get_twin()
    f0 = twin.frame(base, scenario, temp_delta)
    f1 = twin.frame(base + timedelta(minutes=horizon_min), scenario, temp_delta)
    delta = f1.feels - f0.feels
    wk = twin.walkable
    return {
        "horizon_min": horizon_min,
        "from": twin.describe(f0),
        "to": twin.describe(f1),
        "change": {
            "mean_delta_c": round(float(delta[wk].mean()), 2),
            "pct_warming": round(float((delta[wk] > 0.5).mean() * 100), 1),
            "pct_cooling": round(float((delta[wk] < -0.5).mean() * 100), 1),
            "shade_change_pct": round(f1.stats["pct_shaded"] - f0.stats["pct_shaded"], 1),
            "max_warming_c": round(float(np.percentile(delta[wk], 99)), 1),
            "max_cooling_c": round(float(np.percentile(delta[wk], 1)), 1),
        },
        "method": "physics_informed_nowcast",
    }
