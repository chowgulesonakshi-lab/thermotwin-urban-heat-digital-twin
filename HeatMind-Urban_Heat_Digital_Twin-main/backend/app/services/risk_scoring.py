"""Personalized Heat Risk Engine — transparent, persona-weighted 0–100 score (PRD §10)."""
from __future__ import annotations

import math

import numpy as np

# NOAA heat-index bands (°C): caution 27, extreme caution 32, danger 39, extreme danger 52
CAUTION_C = 32.0
DANGER_C = 39.0
EXTREME_C = 52.0

LEVEL = {"Low": 0.25, "Medium": 0.5, "High": 0.8, "Very High": 1.0}

FACTORS = [
    ("duration", "Cumulative exposure duration"),
    ("peak", "Peak instantaneous heat index"),
    ("shade", "Shade availability"),
    ("exertion", "Exertion / pace multiplier"),
    ("rest", "Rest / water point proximity"),
    ("surface", "Road surface radiant heat"),
]

PERSONAS = {
    "student": {
        "label": "Student", "speed_ms": 1.35, "pace_factor": 0.55, "vulnerability_shift_c": 0.0,
        "daily_budget_min": 45, "walks_shady_side": True,
        "weights": {"duration": "High", "peak": "Medium", "shade": "Medium", "exertion": "Low", "rest": "Low",
                    "surface": "Low"},
    },
    "worker": {
        "label": "Outdoor Worker", "speed_ms": 1.25, "pace_factor": 1.0, "vulnerability_shift_c": 1.0,
        "daily_budget_min": 90, "walks_shady_side": True,
        "weights": {"duration": "Very High", "peak": "High", "shade": "High", "exertion": "High", "rest": "High",
                    "surface": "Medium"},
    },
    "senior": {
        "label": "Senior Resident", "speed_ms": 0.95, "pace_factor": 0.7, "vulnerability_shift_c": 2.5,
        "daily_budget_min": 20, "walks_shady_side": True,
        "weights": {"duration": "High", "peak": "Very High", "shade": "High", "exertion": "Low", "rest": "Very High",
                    "surface": "Low"},
    },
    "cyclist": {
        "label": "Cyclist", "speed_ms": 4.2, "pace_factor": 0.8, "vulnerability_shift_c": -1.0,
        "daily_budget_min": 40, "walks_shady_side": False,
        "weights": {"duration": "Medium", "peak": "Medium", "shade": "Low", "exertion": "Medium", "rest": "Low",
                    "surface": "High"},
    },
    "gig_worker": {
        # SDG 10 — Pune's large delivery-rider workforce: full shifts outside, on a two-wheeler,
        # with pay tied to trip count rather than rest. Rest-break compliance is tracked
        # separately (see passport_service.rest_compliance) against a NIOSH-style interval.
        "label": "Delivery Rider", "speed_ms": 6.5, "pace_factor": 1.0, "vulnerability_shift_c": 0.5,
        "daily_budget_min": 60, "walks_shady_side": False, "rest_interval_min": 30,
        "weights": {"duration": "Very High", "peak": "High", "shade": "Low", "exertion": "Very High",
                    "rest": "Very High", "surface": "High"},
    },
}


def weights_table() -> dict:
    return {
        "levels": LEVEL,
        "factors": [{"key": k, "label": lbl} for k, lbl in FACTORS],
        "personas": {p: {"label": v["label"], "weights": {k: {"level": lv, "value": LEVEL[lv]} for k, lv in v["weights"].items()},
                         "speed_ms": v["speed_ms"], "vulnerability_shift_c": v["vulnerability_shift_c"],
                         "daily_budget_min": v["daily_budget_min"]} for p, v in PERSONAS.items()},
        "bands": [{"max": 25, "label": "Low"}, {"max": 45, "label": "Moderate"}, {"max": 65, "label": "High"},
                  {"max": 100, "label": "Extreme"}],
        "thresholds_c": {"caution": CAUTION_C, "danger": DANGER_C, "extreme": EXTREME_C},
    }


def band(score: float) -> str:
    return "Low" if score < 25 else "Moderate" if score < 45 else "High" if score < 65 else "Extreme"


def score_route(*, persona: str, seconds: np.ndarray, lengths: np.ndarray, feels: np.ndarray, exposure: np.ndarray,
                surface_excess: np.ndarray, asphalt: np.ndarray, intensity: float, poi_positions_m: list[float],
                total_m: float, speed_ms: float | None = None, mode_exposure: float = 1.0,
                mode_exertion: float = 1.0) -> dict:
    """Score one route from its per-piece arrays (time-weighted aggregation, PRD §10.1 step 3).

    `speed_ms`, `mode_exposure` and `mode_exertion` carry the travel mode. All three
    default to the pedestrian values, so a walking route scores exactly as it did
    before modes existed and the PRD model is unchanged for it.

    What the mode legitimately changes:
      * `speed_ms` — the pace the rest-gap between water points is measured at. A
        1.2 km gap is a 15-minute exposure on foot and under three minutes on a
        two-wheeler.
      * `mode_exposure` — how much of the direct sun reaches the traveller. A sealed
        cabin does not receive the radiant street load a pedestrian does, so scoring
        a car by the sun on the asphalt overstates its risk badly.
      * `mode_exertion` — metabolic load. A driver sitting still is not exerting, and
        the exertion factor is weighted "Very High" for a delivery rider.
    """
    # Validate the scoring boundary before NumPy operations. These arrays are built
    # from route geometry and model fields; a malformed or non-finite value must not
    # silently become a plausible-looking public risk score.
    if persona not in PERSONAS:
        raise ValueError(f"unknown persona: {persona}")

    vectors = {
        "seconds": seconds, "lengths": lengths, "feels": feels,
        "exposure": exposure, "surface_excess": surface_excess, "asphalt": asphalt,
    }
    checked: dict[str, np.ndarray] = {}
    expected_size: int | None = None
    for name, value in vectors.items():
        try:
            arr = np.asarray(value, dtype=float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} must be a numeric one-dimensional array") from exc
        if arr.ndim != 1 or arr.size == 0:
            raise ValueError(f"{name} must be a non-empty one-dimensional array")
        if expected_size is None:
            expected_size = arr.size
        elif arr.size != expected_size:
            raise ValueError("route input arrays must have equal lengths")
        if not np.isfinite(arr).all():
            raise ValueError(f"{name} must contain only finite values")
        checked[name] = arr

    seconds = checked["seconds"]
    lengths = checked["lengths"]
    feels = checked["feels"]
    exposure = checked["exposure"]
    surface_excess = checked["surface_excess"]
    asphalt = checked["asphalt"]
    if np.any(seconds <= 0):
        raise ValueError("seconds must contain only positive values")
    if np.any(lengths <= 0):
        raise ValueError("lengths must contain only positive values")
    if np.any((exposure < 0) | (exposure > 1)):
        raise ValueError("exposure values must be between 0 and 1")
    if np.any(surface_excess < 0):
        raise ValueError("surface_excess values must be non-negative")
    if np.any((asphalt < 0) | (asphalt > 1)):
        raise ValueError("asphalt values must be between 0 and 1")

    scalar_values = {
        "intensity": intensity, "total_m": total_m,
        "mode_exposure": mode_exposure, "mode_exertion": mode_exertion,
    }
    for name, value in scalar_values.items():
        try:
            valid = math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            raise ValueError(f"{name} must be a finite number")
    intensity = float(intensity)
    total_m = float(total_m)
    mode_exposure = float(mode_exposure)
    mode_exertion = float(mode_exertion)
    if not 0 <= intensity <= 1:
        raise ValueError("intensity must be between 0 and 1")
    if total_m <= 0:
        raise ValueError("total_m must be positive")
    if mode_exposure < 0 or mode_exposure > 1:
        raise ValueError("mode_exposure must be between 0 and 1")
    if mode_exertion < 0:
        raise ValueError("mode_exertion must be non-negative")
    if not math.isclose(float(lengths.sum()), total_m, rel_tol=1e-3, abs_tol=0.1):
        raise ValueError("total_m must match the sum of route segment lengths")

    try:
        speed = None if speed_ms is None else float(speed_ms)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("speed_ms must be a finite positive number") from exc
    if speed is not None and (not math.isfinite(speed) or speed <= 0):
        raise ValueError("speed_ms must be a finite positive number")

    try:
        poi_positions = np.asarray(poi_positions_m, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("poi_positions_m must contain finite route positions") from exc
    if poi_positions.ndim != 1 or not np.isfinite(poi_positions).all():
        raise ValueError("poi_positions_m must be a one-dimensional array of finite positions")
    if np.any((poi_positions < 0) | (poi_positions > total_m)):
        raise ValueError("poi_positions_m must lie within the route distance")

    P = PERSONAS[persona]
    mins = seconds / 60.0
    dur = float(mins.sum())
    f_p = feels + P["vulnerability_shift_c"]
    day = min(1.0, intensity * 1.6) if intensity > 0.03 else 0.0

    dose = float((mins * np.clip(f_p - CAUTION_C, 0, None)).sum())  # °C·min above caution
    minutes_danger = float(mins[f_p >= DANGER_C].sum())
    # Shielding acts on the sun that lands on the person, not on the street: the
    # street is as sunlit as it ever was, the traveller is simply under a roof.
    eff_exposure = exposure * mode_exposure
    shaded = (eff_exposure < 0.35) if day > 0 else np.ones_like(exposure, dtype=bool)
    pct_shaded = float((mins * shaded).sum() / max(dur, 1e-6))
    # The street's own shade, before the vehicle is accounted for. Without this a car
    # route reports "100% shaded" -- true of the occupant, false of the road, and
    # read as the latter by anyone looking at a shade figure. Both are reported and
    # the UI says which is which.
    street_shaded = (exposure < 0.35) if day > 0 else np.ones_like(exposure, dtype=bool)
    pct_shaded_street = float((mins * street_shaded).sum() / max(dur, 1e-6))
    peak = float(np.percentile(f_p, 95))
    mean_f = float((mins * f_p).sum() / max(dur, 1e-6))
    heat_mod = float(np.clip((mean_f - 30) / 16, 0, 1))
    speed = speed_ms if speed_ms is not None else P["speed_ms"]

    stops = sorted([0.0, *poi_positions_m, total_m])
    max_gap_m = max((b - a for a, b in zip(stops[:-1], stops[1:])), default=total_m)
    max_gap_min = max_gap_m / speed / 60
    surf = float((mins * surface_excess).sum() / max(dur, 1e-6))

    raw = {
        "duration": 1 - math.exp(-dose / 220.0),
        "peak": float(np.clip((peak - 34.0) / 20.0, 0, 1)),
        "shade": (1 - pct_shaded) * day,
        "exertion": P["pace_factor"] * mode_exertion * min(1.0, dur / 35.0) * heat_mod,
        "rest": float(np.clip(max_gap_min / 12.0, 0, 1)) * heat_mod,
        "surface": float(np.clip(surf / 18.0, 0, 1)) * mode_exposure,
    }
    w = {k: LEVEL[lv] for k, lv in P["weights"].items()}
    wsum = sum(w.values())
    contrib = {k: w[k] * raw[k] / wsum * 100 for k in raw}
    score = float(sum(contrib.values()))

    factors = [{
        "key": k, "label": lbl, "raw": round(raw[k], 3), "weight": w[k], "weight_level": P["weights"][k],
        "contribution": round(contrib[k], 1),
    } for k, lbl in FACTORS]

    metrics = {
        "duration_min": round(dur, 1), "distance_m": round(float(lengths.sum())),
        "heat_dose": round(dose, 1), "minutes_danger": round(minutes_danger, 1),
        "pct_shaded": round(pct_shaded * 100, 1),
        "pct_shaded_street": round(pct_shaded_street * 100, 1),
        "shielded": mode_exposure < 0.5,
        "peak_feels_c": round(peak - P["vulnerability_shift_c"], 1),
        "mean_feels_c": round(mean_f - P["vulnerability_shift_c"], 1),
        "pct_asphalt": round(float((mins * asphalt).sum() / max(dur, 1e-6)) * 100, 1),
        "max_gap_min": round(max_gap_min, 1), "surface_excess_c": round(surf, 1),
    }
    return {"score": round(score, 1), "band": band(score), "factors": factors, "metrics": metrics}
