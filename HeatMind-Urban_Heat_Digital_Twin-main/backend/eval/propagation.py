"""Task 3.2: Error propagation from weather forecast to street-level twin outputs.

For a sample of test times across 2026-11-23..2026-12-20, runs HeatTwin with:
  (a) forecast weather (ECMWF day0 and previous_day1)
  (b) realized/analysis weather (open_meteo_analysis)
at the same valid time, and quantifies how much street-level error (mean feels,
p99 feels, pct_above_high) is inherited from the weather forecast and whether
the twin amplifies it.

Usage:
  python -m eval.propagation
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.common import (  # noqa: E402
    RESULTS_DIR,
    bias,
    bias_removed_rmse,
    bootstrap_paired_ci,
    get_eval_twin,
    mae,
    parse_ist,
    rmse,
    run_frames,
)
from eval.forecast_skill import fetch_or_load_retro_data  # noqa: E402


def _build_series(raw: dict, prefix_map: dict[str, str]) -> dict:
    return {
        "time": raw["time"],
        "temperature_2m": raw[prefix_map["temp"]],
        "relative_humidity_2m": raw[prefix_map["rh"]],
        "cloud_cover": raw[prefix_map["cloud"]],
        "wind_speed_10m": raw[prefix_map["wind"]],
        "shortwave_radiation": raw.get(prefix_map["swr"]),
    }


def run_propagation(model: str = "ecmwf_ifs025") -> dict:
    data = fetch_or_load_retro_data()
    act = data["actual"]
    prev = data["previous_runs"]
    act_times = [parse_ist(x) for x in act["time"]]

    # Sample 4 daytime/evening timestamps per day (09:00, 12:00, 15:00, 18:00 IST)
    # across the 28-day window -> 112 frames per weather source
    sample_times = [t for t in act_times if t.hour in (9, 12, 15, 18)]

    act_series = _build_series(act, {
        "temp": "temperature_2m",
        "rh": "relative_humidity_2m",
        "cloud": "cloud_cover",
        "wind": "wind_speed_10m",
        "swr": "shortwave_radiation",
    })
    day0_series = _build_series(prev, {
        "temp": f"temperature_2m_{model}",
        "rh": f"relative_humidity_2m_{model}",
        "cloud": f"cloud_cover_{model}",
        "wind": f"wind_speed_10m_{model}",
        "swr": f"shortwave_radiation_{model}",
    })
    prev1_series = _build_series(prev, {
        "temp": f"temperature_2m_previous_day1_{model}",
        "rh": f"relative_humidity_2m_previous_day1_{model}",
        "cloud": f"cloud_cover_{model}",
        "wind": f"wind_speed_10m_{model}",
        "swr": f"shortwave_radiation_{model}",
    })

    twin = get_eval_twin()
    f_act = run_frames(sample_times, act_series, source_label="open_meteo_analysis", twin=twin)
    f_day0 = run_frames(sample_times, day0_series, source_label=f"{model}_day0", twin=twin)
    f_prev1 = run_frames(sample_times, prev1_series, source_label=f"{model}_prev_day1", twin=twin)

    metrics = [
        ("city_level_feels_c", "city_level_feels_c"),
        ("street_mean_c", "street_mean_c"),
        ("street_max_c", "street_max_c"),
        ("pct_above_high", "pct_above_high"),
    ]

    rows_csv: list[dict] = []
    out_leads: dict[str, dict] = {}

    for lead_name, f_fc in [("nwp_day0_0_23h", f_day0), ("nwp_prev_day1_24_47h", f_prev1)]:
        lead_res: dict[str, dict] = {}
        for key, label in metrics:
            yt = np.array([f.stats[key] for f in f_act], dtype=float)
            yp = np.array([f.stats[key] for f in f_fc], dtype=float)
            m_pt, m_lo, m_hi = bootstrap_paired_ci(yt, yp, mae)
            r_pt, r_lo, r_hi = bootstrap_paired_ci(yt, yp, rmse)
            br_pt, _, _ = bootstrap_paired_ci(yt, yp, bias_removed_rmse)
            b_pt, _, _ = bootstrap_paired_ci(yt, yp, bias)
            lead_res[label] = {
                "n": len(yt),
                "mae": round(m_pt, 3),
                "mae_ci95": [round(m_lo, 3), round(m_hi, 3)],
                "rmse": round(r_pt, 3),
                "bias_removed_rmse": round(br_pt, 3),
                "bias": round(b_pt, 3),
            }
            rows_csv.append({
                "lead": lead_name,
                "metric": label,
                "n": len(yt),
                "mae": round(m_pt, 3),
                "mae_ci_lo": round(m_lo, 3),
                "mae_ci_hi": round(m_hi, 3),
                "rmse": round(r_pt, 3),
                "bias_removed_rmse": round(br_pt, 3),
                "bias": round(b_pt, 3),
            })

        city_mae = lead_res["city_level_feels_c"]["mae"]
        mean_mae = lead_res["street_mean_c"]["mae"]
        p99_mae = lead_res["street_max_c"]["mae"]
        lead_res["amplification_ratio_mean"] = round(mean_mae / city_mae, 3) if city_mae > 0 else float("nan")
        lead_res["amplification_ratio_p99"] = round(p99_mae / city_mae, 3) if city_mae > 0 else float("nan")
        out_leads[lead_name] = lead_res

    csv_path = RESULTS_DIR / "propagation.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_csv[0].keys()))
        w.writeheader()
        w.writerows(rows_csv)

    summary = {
        "check": "weather_to_street_error_propagation",
        "kind": "end_to_end_propagation",
        "model": model,
        "date_range_ist": data["start_date"] + " to " + data["end_date"],
        "sample_hours_ist": [9, 12, 15, 18],
        "n_frames": len(sample_times),
        "reference": data["actual_source"],
        "leads": out_leads,
    }
    (RESULTS_DIR / "propagation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_propagation()
    print(f"Propagation ({res['model']}, n={res['n_frames']} frames):")
    for lead, lv in res["leads"].items():
        print(
            f"  {lead}: city_feels MAE={lv['city_level_feels_c']['mae']:.2f}C | "
            f"street_mean MAE={lv['street_mean_c']['mae']:.2f}C (amp={lv['amplification_ratio_mean']:.2f}x) | "
            f"street_p99 MAE={lv['street_max_c']['mae']:.2f}C (amp={lv['amplification_ratio_p99']:.2f}x)"
        )
