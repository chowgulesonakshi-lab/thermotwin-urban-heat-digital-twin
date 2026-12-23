"""Task 2.3: One-at-a-time physical sensitivity check for ThermoTwin.

At 3 representative times (morning 09:00, solar noon 12:30, late afternoon 16:30 IST),
varies one input at a time and checks whether street_mean_c and street_max_c (p99)
move in the physically expected direction.

Usage:
  python -m eval.sensitivity
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import TZ  # noqa: E402
from app.services import heat_twin_service  # noqa: E402
from eval.common import RESULTS_DIR, get_eval_twin, run_frame  # noqa: E402


def _make_constant_series(when: datetime, air_c: float, rh: float, cloud: float, wind_ms: float) -> dict:
    t0 = (when - timedelta(hours=1)).isoformat()
    t1 = (when + timedelta(hours=1)).isoformat()
    return {
        "time": [t0, t1],
        "temperature_2m": [air_c, air_c],
        "relative_humidity_2m": [rh, rh],
        "cloud_cover": [cloud, cloud],
        "wind_speed_10m": [wind_ms, wind_ms],
    }


def run_sensitivity() -> dict:
    twin = get_eval_twin()
    times = [
        ("morning_0900", datetime(2026, 12, 15, 9, 0, tzinfo=TZ)),
        ("noon_1230", datetime(2026, 12, 15, 12, 30, tzinfo=TZ)),
        ("afternoon_1630", datetime(2026, 12, 15, 16, 30, tzinfo=TZ)),
    ]

    # Baseline Pune December daytime conditions (swr omitted so cloud_cover is active)
    base_air, base_rh, base_cloud, base_wind = 28.0, 40.0, 10.0, 2.0

    rows: list[dict] = []
    any_flagged = False

    for label, when in times:
        base_series = _make_constant_series(when, base_air, base_rh, base_cloud, base_wind)
        f_base = run_frame(when, base_series, twin=twin)
        b_mean = f_base.stats["street_mean_c"]
        b_p99 = f_base.stats["street_max_c"]

        def record(perturbation: str, d_mean: float, d_p99: float, expected_sign: str) -> None:
            nonlocal any_flagged
            flagged = False
            if expected_sign == "+" and (d_mean <= 0 or d_p99 < 0):
                flagged = True
            elif expected_sign == "-" and (d_mean >= 0 or d_p99 > 0):
                flagged = True
            elif expected_sign == "+/-0" and False:
                flagged = False
            if flagged:
                any_flagged = True
            rows.append({
                "time_label": label,
                "time_ist": when.isoformat(),
                "perturbation": perturbation,
                "base_mean_c": b_mean,
                "base_p99_c": b_p99,
                "delta_mean_c": round(d_mean, 2),
                "delta_p99_c": round(d_p99, 2),
                "expected_dir": expected_sign,
                "physically_valid": not flagged,
            })

        # 1. Air temp +2 C and -2 C
        f_t_plus = run_frame(when, _make_constant_series(when, base_air + 2.0, base_rh, base_cloud, base_wind), twin=twin)
        record("air_temp_+2C", f_t_plus.stats["street_mean_c"] - b_mean, f_t_plus.stats["street_max_c"] - b_p99, "+")

        f_t_minus = run_frame(when, _make_constant_series(when, base_air - 2.0, base_rh, base_cloud, base_wind), twin=twin)
        record("air_temp_-2C", f_t_minus.stats["street_mean_c"] - b_mean, f_t_minus.stats["street_max_c"] - b_p99, "-")

        # 2. RH +15 and -15 points
        f_rh_plus = run_frame(when, _make_constant_series(when, base_air, base_rh + 15.0, base_cloud, base_wind), twin=twin)
        record("rh_+15pct", f_rh_plus.stats["street_mean_c"] - b_mean, f_rh_plus.stats["street_max_c"] - b_p99, "+")

        f_rh_minus = run_frame(when, _make_constant_series(when, base_air, base_rh - 15.0, base_cloud, base_wind), twin=twin)
        record("rh_-15pct", f_rh_minus.stats["street_mean_c"] - b_mean, f_rh_minus.stats["street_max_c"] - b_p99, "-")

        # 3. Wind 0 vs 5 m/s
        f_w0 = run_frame(when, _make_constant_series(when, base_air, base_rh, base_cloud, 0.0), twin=twin)
        f_w5 = run_frame(when, _make_constant_series(when, base_air, base_rh, base_cloud, 5.0), twin=twin)
        record("wind_0_to_5ms", f_w5.stats["street_mean_c"] - f_w0.stats["street_mean_c"], f_w5.stats["street_max_c"] - f_w0.stats["street_max_c"], "-")

        # 4. Cloud 0% vs 100%
        f_c0 = run_frame(when, _make_constant_series(when, base_air, base_rh, 0.0, base_wind), twin=twin)
        f_c100 = run_frame(when, _make_constant_series(when, base_air, base_rh, 100.0, base_wind), twin=twin)
        record("cloud_0_to_100pct", f_c100.stats["street_mean_c"] - f_c0.stats["street_mean_c"], f_c100.stats["street_max_c"] - f_c0.stats["street_max_c"], "-")

        # 5. Canopy removed vs baseline
        orig_canopy = twin.zone.canopy
        orig_tree_h = twin.zone.tree_height
        orig_cool = twin.zone.canopy_cooling
        try:
            twin.zone.canopy = np.zeros_like(orig_canopy)
            twin.zone.tree_height = np.zeros_like(orig_tree_h)
            twin.zone.canopy_cooling = np.zeros_like(orig_cool)
            f_nocan = run_frame(when, base_series, twin=twin)
            record("canopy_removed", f_nocan.stats["street_mean_c"] - b_mean, f_nocan.stats["street_max_c"] - b_p99, "+")
        finally:
            twin.zone.canopy = orig_canopy
            twin.zone.tree_height = orig_tree_h
            twin.zone.canopy_cooling = orig_cool

        # 6. SVF canyon on vs off
        orig_svf_flag = heat_twin_service.USE_SVF_CANYON
        try:
            heat_twin_service.USE_SVF_CANYON = True
            f_svf_on = run_frame(when, base_series, twin=twin)
            heat_twin_service.USE_SVF_CANYON = False
            f_svf_off = run_frame(when, base_series, twin=twin)
            record(
                "svf_canyon_off_to_on",
                f_svf_on.stats["street_mean_c"] - f_svf_off.stats["street_mean_c"],
                f_svf_on.stats["street_max_c"] - f_svf_off.stats["street_max_c"],
                "redistribute",
            )
        finally:
            heat_twin_service.USE_SVF_CANYON = orig_svf_flag

    csv_path = RESULTS_DIR / "sensitivity.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    summary = {
        "check": "sensitivity_one_at_a_time",
        "kind": "verification",
        "n_cases": len(rows),
        "any_physically_wrong": any_flagged,
        "rows": rows,
    }
    (RESULTS_DIR / "sensitivity.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_sensitivity()
    print(f"Sensitivity cases: {res['n_cases']}, any_physically_wrong={res['any_physically_wrong']}")
    for r in res["rows"]:
        print(
            f"  {r['time_label']:14s} | {r['perturbation']:22s} | "
            f"d_mean={r['delta_mean_c']:+5.2f}C | d_p99={r['delta_p99_c']:+5.2f}C | valid={r['physically_valid']}"
        )
