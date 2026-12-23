"""Task 3.3: City-level feels-like skill and directional change accuracy.

Compares city_level_feels_c (NOAA heat_index_c(air_c, rh)) from Open-Meteo
forecasts against heat_index_c computed from realized/analysis T and RH, per
horizon (+30m, +1h, +2h, +3h), plus persistence and directional accuracy of
warming vs cooling over the horizon.

Usage:
  python -m eval.city_feels_skill
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.heat_twin_service import heat_index_c  # noqa: E402
from eval.common import (  # noqa: E402
    RESULTS_DIR,
    bias,
    bootstrap_ci,
    bootstrap_paired_ci,
    mae,
    parse_ist,
    rmse,
)
from eval.forecast_skill import HORIZONS_MIN, _interp_hourly, fetch_or_load_retro_data  # noqa: E402


def run_city_feels_skill(model: str = "ecmwf_ifs025") -> dict:
    data = fetch_or_load_retro_data()
    act = data["actual"]
    prev = data["previous_runs"]
    act_times = [parse_ist(x) for x in act["time"]]
    prev_times = [parse_ist(x) for x in prev["time"]]

    rows_csv: list[dict] = []
    horizons_out: dict[str, dict] = {}

    for h_min in HORIZONS_MIN:
        h_key = f"+{h_min}m"
        yt_feels: list[float] = []
        yp_nwp: list[float] = []
        yp_pers: list[float] = []
        obs_delta: list[float] = []
        nwp_delta: list[float] = []

        for idx in range(3, len(act_times) - 3):
            t_issue = act_times[idx]
            t_valid = t_issue + timedelta(minutes=h_min)

            t_act_v = _interp_hourly(act_times, act["temperature_2m"], t_valid)
            rh_act_v = _interp_hourly(act_times, act["relative_humidity_2m"], t_valid)
            t_act_0 = act["temperature_2m"][idx]
            rh_act_0 = act["relative_humidity_2m"][idx]

            t_fc_v = _interp_hourly(prev_times, prev[f"temperature_2m_{model}"], t_valid)
            rh_fc_v = _interp_hourly(prev_times, prev[f"relative_humidity_2m_{model}"], t_valid)
            t_fc_0 = prev[f"temperature_2m_{model}"][idx]
            rh_fc_0 = prev[f"relative_humidity_2m_{model}"][idx]

            if None in (t_act_v, rh_act_v, t_act_0, rh_act_0, t_fc_v, rh_fc_v, t_fc_0, rh_fc_0):
                continue

            hi_act_v = float(heat_index_c(t_act_v, rh_act_v))
            hi_act_0 = float(heat_index_c(float(t_act_0), float(rh_act_0)))
            hi_fc_v = float(heat_index_c(t_fc_v, rh_fc_v))
            hi_fc_0 = float(heat_index_c(float(t_fc_0), float(rh_fc_0)))

            yt_feels.append(hi_act_v)
            yp_nwp.append(hi_fc_v)
            yp_pers.append(hi_act_0)
            obs_delta.append(hi_act_v - hi_act_0)
            nwp_delta.append(hi_fc_v - hi_fc_0)

        n_pt, n_lo, n_hi = bootstrap_paired_ci(yt_feels, yp_nwp, mae)
        p_pt, p_lo, p_hi = bootstrap_paired_ci(yt_feels, yp_pers, mae)
        nr_pt, _, _ = bootstrap_paired_ci(yt_feels, yp_nwp, rmse)
        pr_pt, _, _ = bootstrap_paired_ci(yt_feels, yp_pers, rmse)

        obs_d_arr = np.array(obs_delta)
        nwp_d_arr = np.array(nwp_delta)
        dir_match = (np.sign(obs_d_arr) == np.sign(nwp_d_arr)).astype(float)
        dir_acc, dir_lo, dir_hi = bootstrap_ci(dir_match)

        # Non-trivial change subset (|obs_delta| >= 0.3 C)
        sig_mask = np.abs(obs_d_arr) >= 0.3
        sig_dir = float((np.sign(obs_d_arr[sig_mask]) == np.sign(nwp_d_arr[sig_mask])).mean()) if sig_mask.any() else float("nan")
        d_mae, d_lo, d_hi = bootstrap_paired_ci(obs_d_arr, nwp_d_arr, mae)

        horizons_out[h_key] = {
            "n": len(yt_feels),
            "nwp_day0": {
                "mae": round(n_pt, 3),
                "mae_ci95": [round(n_lo, 3), round(n_hi, 3)],
                "rmse": round(nr_pt, 3),
                "bias": round(bias(yt_feels, yp_nwp), 3),
            },
            "persistence": {
                "mae": round(p_pt, 3),
                "mae_ci95": [round(p_lo, 3), round(p_hi, 3)],
                "rmse": round(pr_pt, 3),
                "bias": round(bias(yt_feels, yp_pers), 3),
            },
            "delta_skill": {
                "directional_accuracy": round(dir_acc, 3),
                "directional_accuracy_ci95": [round(dir_lo, 3), round(dir_hi, 3)],
                "directional_accuracy_ge_0.3C": round(sig_dir, 3),
                "n_ge_0.3C": int(sig_mask.sum()),
                "delta_mae": round(d_mae, 3),
                "delta_mae_ci95": [round(d_lo, 3), round(d_hi, 3)],
            },
        }
        rows_csv.append({
            "horizon": h_key,
            "n": len(yt_feels),
            "nwp_mae": round(n_pt, 3),
            "pers_mae": round(p_pt, 3),
            "nwp_rmse": round(nr_pt, 3),
            "pers_rmse": round(pr_pt, 3),
            "dir_acc": round(dir_acc, 3),
            "dir_acc_ge_0.3C": round(sig_dir, 3),
            "delta_mae": round(d_mae, 3),
        })

    csv_path = RESULTS_DIR / "city_feels_skill.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_csv[0].keys()))
        w.writeheader()
        w.writerows(rows_csv)

    summary = {
        "check": "city_level_feels_and_direction_skill",
        "kind": "forecast_input_skill",
        "model": model,
        "date_range_ist": [data["start_date"], data["end_date"]],
        "reference": data["actual_source"],
        "horizons": horizons_out,
    }
    (RESULTS_DIR / "city_feels_skill.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_city_feels_skill()
    print(f"City feels skill ({res['model']}, {res['date_range_ist']}):")
    for h_key, hv in res["horizons"].items():
        print(
            f"  {h_key:5s} MAE: nwp={hv['nwp_day0']['mae']:.2f}C vs pers={hv['persistence']['mae']:.2f}C | "
            f"dir_acc={hv['delta_skill']['directional_accuracy']:.1%} (delta_MAE={hv['delta_skill']['delta_mae']:.2f}C, n={hv['n']})"
        )
