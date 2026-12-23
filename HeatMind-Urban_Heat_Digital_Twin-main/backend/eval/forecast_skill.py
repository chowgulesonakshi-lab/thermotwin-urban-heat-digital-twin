"""Task 3.1: Retrospective forecast skill for air temperature and RH.

Compares Open-Meteo archived NWP runs (previous-runs-api: ecmwf_ifs025,
gfs_seamless, icon_seamless) against Open-Meteo realized/analysis values
("model analysis, not independent observation") and two baselines:
  - persistence (latest analysis value held constant across +30m/+1h/+2h/+3h)
  - hour-of-day climatology (PUNE_CLIMATE + _diurnal from weather.py)

Usage:
  python -m eval.forecast_skill
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from app.services.weather import PUNE_CLIMATE, _diurnal  # noqa: E402
from eval.common import (  # noqa: E402
    RESULTS_DIR,
    bias,
    bootstrap_paired_ci,
    mae,
    parse_ist,
    rmse,
)

START_DATE = "2026-11-23"
END_DATE = "2026-12-20"
CACHE_PATH = RESULTS_DIR / "retro_weather_cache.json"
MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless"]
HORIZONS_MIN = [30, 60, 120, 180]


def fetch_or_load_retro_data(force: bool = False) -> dict:
    if CACHE_PATH.exists() and not force:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))

    r_act = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": CENTER[0],
            "longitude": CENTER[1],
            "hourly": "temperature_2m,relative_humidity_2m,cloud_cover,wind_speed_10m,shortwave_radiation",
            "start_date": START_DATE,
            "end_date": END_DATE,
            "timezone": "Asia/Kolkata",
            "wind_speed_unit": "ms",
        },
        timeout=20.0,
    )
    r_act.raise_for_status()
    actual = r_act.json()["hourly"]

    hourly_vars = [
        "temperature_2m",
        "temperature_2m_previous_day1",
        "relative_humidity_2m",
        "relative_humidity_2m_previous_day1",
        "cloud_cover",
        "wind_speed_10m",
        "shortwave_radiation",
    ]
    r_prev = httpx.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": CENTER[0],
            "longitude": CENTER[1],
            "hourly": ",".join(hourly_vars),
            "start_date": START_DATE,
            "end_date": END_DATE,
            "timezone": "Asia/Kolkata",
            "wind_speed_unit": "ms",
            "models": ",".join(MODELS),
        },
        timeout=25.0,
    )
    r_prev.raise_for_status()
    prev = r_prev.json()["hourly"]

    payload = {
        "start_date": START_DATE,
        "end_date": END_DATE,
        "actual_source": "open_meteo_analysis (model analysis, not independent station observation)",
        "forecast_source": "open_meteo_previous_runs_api",
        "models": MODELS,
        "actual": actual,
        "previous_runs": prev,
    }
    CACHE_PATH.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def _interp_hourly(times: list[datetime], vals: list[float | None], target: datetime) -> float | None:
    if not times:
        return None
    # Fast index lookup assuming hourly grid from times[0]
    dt_h = (target - times[0]).total_seconds() / 3600.0
    i = int(np.floor(dt_h))
    if i < 0 or i >= len(times) - 1:
        if i == len(times) - 1 and abs(dt_h - i) < 1e-6:
            v = vals[i]
            return float(v) if v is not None else None
        return None
    v0, v1 = vals[i], vals[i + 1]
    if v0 is None or v1 is None:
        return None
    f = dt_h - i
    return float(v0) + (float(v1) - float(v0)) * f


def _tod_bucket(dt: datetime) -> str:
    h = dt.hour
    if 6 <= h < 11:
        return "morning_06_11"
    if 11 <= h < 14:
        return "midday_11_14"
    if 14 <= h < 18:
        return "afternoon_14_18"
    if 18 <= h < 22:
        return "evening_18_22"
    return "night_22_06"


def _score_pair(yt: list[float], yp: list[float]) -> dict:
    m_pt, m_lo, m_hi = bootstrap_paired_ci(yt, yp, mae)
    r_pt, r_lo, r_hi = bootstrap_paired_ci(yt, yp, rmse)
    b_pt, b_lo, b_hi = bootstrap_paired_ci(yt, yp, bias)
    return {
        "n": len(yt),
        "mae": round(m_pt, 3),
        "mae_ci95": [round(m_lo, 3), round(m_hi, 3)],
        "rmse": round(r_pt, 3),
        "rmse_ci95": [round(r_lo, 3), round(r_hi, 3)],
        "bias": round(b_pt, 3),
        "bias_ci95": [round(b_lo, 3), round(b_hi, 3)],
    }


def run_forecast_skill() -> dict:
    data = fetch_or_load_retro_data()
    act = data["actual"]
    prev = data["previous_runs"]
    act_times = [parse_ist(x) for x in act["time"]]
    prev_times = [parse_ist(x) for x in prev["time"]]

    # Evaluate at every hour from index 3 onward (so -3h persistence is always available)
    # and include half-hour valid times for +30m horizon
    rows_csv: list[dict] = []
    summary_horizons: dict[str, dict] = {}

    for h_min in HORIZONS_MIN:
        h_key = f"+{h_min}m"
        summary_horizons[h_key] = {}

        for var, act_key, prev_prefix in [
            ("air_c", "temperature_2m", "temperature_2m"),
            ("rh", "relative_humidity_2m", "relative_humidity_2m"),
        ]:
            # Collect paired predictions per method
            methods: dict[str, tuple[list[float], list[float], list[str]]] = {
                "persistence": ([], [], []),
                "climatology": ([], [], []),
            }
            for m in MODELS:
                methods[f"{m}_day0"] = ([], [], [])
                methods[f"{m}_prev_day1"] = ([], [], [])

            for idx in range(3, len(act_times) - 3):
                t_issue = act_times[idx]
                t_valid = t_issue + timedelta(minutes=h_min)
                y_true = _interp_hourly(act_times, act[act_key], t_valid)
                y_issue = act[act_key][idx]
                if y_true is None or y_issue is None:
                    continue

                tod = _tod_bucket(t_valid)

                # Persistence
                methods["persistence"][0].append(y_true)
                methods["persistence"][1].append(float(y_issue))
                methods["persistence"][2].append(tod)

                # Climatology (PUNE_CLIMATE + _diurnal)
                tmax, tmin, rh_base = PUNE_CLIMATE[t_valid.month]
                s = _diurnal(t_valid.hour + t_valid.minute / 60.0)
                clim_val = (tmin + (tmax - tmin) * s) if var == "air_c" else (rh_base + 30.0 * (1.0 - s))
                methods["climatology"][0].append(y_true)
                methods["climatology"][1].append(float(clim_val))
                methods["climatology"][2].append(tod)

                # NWP models
                for m in MODELS:
                    v0 = _interp_hourly(prev_times, prev[f"{prev_prefix}_{m}"], t_valid)
                    if v0 is not None:
                        methods[f"{m}_day0"][0].append(y_true)
                        methods[f"{m}_day0"][1].append(v0)
                        methods[f"{m}_day0"][2].append(tod)
                    v1 = _interp_hourly(prev_times, prev[f"{prev_prefix}_previous_day1_{m}"], t_valid)
                    if v1 is not None:
                        methods[f"{m}_prev_day1"][0].append(y_true)
                        methods[f"{m}_prev_day1"][1].append(v1)
                        methods[f"{m}_prev_day1"][2].append(tod)

            var_res: dict[str, dict] = {}
            for m_name, (yt, yp, tods) in methods.items():
                sc = _score_pair(yt, yp)
                # Time-of-day breakdown
                tod_scores = {}
                for b in ("morning_06_11", "midday_11_14", "afternoon_14_18", "evening_18_22"):
                    sub_yt = [y for y, td in zip(yt, tods) if td == b]
                    sub_yp = [p for p, td in zip(yp, tods) if td == b]
                    if sub_yt:
                        tod_scores[b] = {"n": len(sub_yt), "mae": round(mae(sub_yt, sub_yp), 3), "bias": round(bias(sub_yt, sub_yp), 3)}
                sc["by_time_of_day"] = tod_scores
                var_res[m_name] = sc
                rows_csv.append({
                    "horizon": h_key,
                    "variable": var,
                    "method": m_name,
                    "n": sc["n"],
                    "mae": sc["mae"],
                    "mae_ci_lo": sc["mae_ci95"][0],
                    "mae_ci_hi": sc["mae_ci95"][1],
                    "rmse": sc["rmse"],
                    "bias": sc["bias"],
                })
            summary_horizons[h_key][var] = var_res

    # Identify best NWP model by mean air_c MAE across horizons (day0)
    model_maes = {}
    for m in MODELS:
        model_maes[m] = round(
            float(np.mean([summary_horizons[f"+{h}m"]["air_c"][f"{m}_day0"]["mae"] for h in HORIZONS_MIN])), 3
        )
    best_model = min(model_maes, key=model_maes.get)

    csv_path = RESULTS_DIR / "forecast_skill.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_csv[0].keys()))
        w.writeheader()
        w.writerows(rows_csv)

    summary = {
        "check": "retrospective_forecast_skill",
        "kind": "forecast_input_skill",
        "date_range_ist": [START_DATE, END_DATE],
        "actual_source": data["actual_source"],
        "note": (
            "Open-Meteo previous-runs-api stores daily 00:00 UTC runs (day0 = 0-23h lead, "
            "prev_day1 = 24-47h lead). Persistence is computed from the exact issue_time = valid_time - horizon."
        ),
        "best_nwp_model_air_c_day0": best_model,
        "model_mean_air_c_mae_day0": model_maes,
        "horizons": summary_horizons,
    }
    (RESULTS_DIR / "forecast_skill.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_forecast_skill()
    print(f"Date range: {res['date_range_ist']} | Best NWP model (day0 air_c): {res['best_nwp_model_air_c_day0']} ({res['model_mean_air_c_mae_day0']})")
    for h_key, hv in res["horizons"].items():
        ac = hv["air_c"]
        print(
            f"  {h_key:5s} air_c MAE: {res['best_nwp_model_air_c_day0']}_day0={ac[res['best_nwp_model_air_c_day0'] + '_day0']['mae']:.2f}C | "
            f"pers={ac['persistence']['mae']:.2f}C | clim={ac['climatology']['mae']:.2f}C (n={ac['persistence']['n']})"
        )
