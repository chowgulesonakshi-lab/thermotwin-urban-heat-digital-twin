"""v3 Forecast skill verified honestly at 3-hourly WMO 43063 synoptic times.

Because raw IMD Poona / Shivajinagar (WMO 43063) SYNOP reports are 3-hourly,
+30/+60/+120 min are NOT separately tested here. We evaluate one honest row:
"up to 3 h ahead, verified at 3-hourly station times" (issue_utc = valid_utc - 3 h),
recording exact persistence observation age (~3 h) and actual NWP lead time (h).

Usage:
  python -m eval.forecast_skill
"""
from __future__ import annotations

import bisect
import collections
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
from eval.common import RESULTS_DIR, bias, bootstrap_paired_ci, mae, rmse  # noqa: E402
from eval.dataset import (  # noqa: E402
    MAX_MATCH_MIN,
    MODEL_LABELS,
    MODELS,
    PUB_DELAY_H,
    SEASON_ORDER,
    ObsIndex,
    SingleRunsIndex,
    fetch_single_runs,
    fetch_station_obs,
    season_of,
)

HORIZON_MIN = 180  # 3-hourly station cadence -> one honest horizon row
HORIZON_KEY = "up_to_3h"
HORIZON_LABEL = "Up to 3 h ahead, verified at 3-hourly station times"
ROWS_CSV = RESULTS_DIR / "forecast_skill_rows.csv"
SUMMARY_CSV = RESULTS_DIR / "forecast_skill.csv"
SUMMARY_JSON = RESULTS_DIR / "forecast_skill.json"


def _score_pair(yt: list[float], yp: list[float]) -> dict:
    if not yt:
        return {"n": 0, "mae": None, "mae_ci95": [None, None], "rmse": None, "bias": None}
    m_pt, m_lo, m_hi = bootstrap_paired_ci(yt, yp, mae, n_boot=500)
    r_pt, _, _ = bootstrap_paired_ci(yt, yp, rmse, n_boot=500)
    b_pt, _, _ = bootstrap_paired_ci(yt, yp, bias, n_boot=500)
    return {
        "n": len(yt),
        "mae": round(m_pt, 3),
        "mae_ci95": [round(m_lo, 3), round(m_hi, 3)],
        "rmse": round(r_pt, 3),
        "bias": round(b_pt, 3),
    }


def _causal_hour_climatology(obs_idx: ObsIndex, var: str) -> tuple[dict[int, list[datetime]], dict[int, list[float]]]:
    by_hr_times: dict[int, list[datetime]] = collections.defaultdict(list)
    by_hr_cumsum: dict[int, list[float]] = collections.defaultdict(list)
    for t, row in zip(obs_idx.times, obs_idx.rows):
        v = row.get(var)
        if v is None:
            continue
        hr = t.astimezone(TZ).hour
        by_hr_times[hr].append(t)
        prev = by_hr_cumsum[hr][-1] if by_hr_cumsum[hr] else 0.0
        by_hr_cumsum[hr].append(prev + float(v))
    return by_hr_times, by_hr_cumsum


def _query_causal_clim(state: tuple[dict, dict], target_ist: datetime, issue_utc: datetime, min_n: int = 5) -> tuple[float | None, int]:
    by_hr_times, by_hr_cumsum = state
    hr = target_ist.hour
    ts = by_hr_times.get(hr)
    if not ts:
        return None, 0
    n = bisect.bisect_left(ts, issue_utc)
    if n < min_n:
        return None, n
    return by_hr_cumsum[hr][n - 1] / n, n


def season_split_cutoffs(obs_idx: ObsIndex) -> dict[str, datetime]:
    times_by_season: dict[str, list[datetime]] = collections.defaultdict(list)
    for t in obs_idx.times:
        times_by_season[season_of(t.astimezone(TZ))].append(t)
    return {sk: sorted(ts)[int(len(ts) * 0.7)] for sk, ts in times_by_season.items()}


def _stats_summary(vals: list[float]) -> dict:
    if not vals:
        return {"n": 0, "mean": None, "median": None, "min": None, "max": None}
    arr = np.asarray(vals, dtype=float)
    return {
        "n": len(vals),
        "mean": round(float(arr.mean()), 2),
        "median": round(float(np.median(arr)), 2),
        "min": round(float(arr.min()), 2),
        "max": round(float(arr.max()), 2),
    }


def run_forecast_skill() -> dict:
    obs = fetch_station_obs()
    runs = fetch_single_runs()
    obs_idx = ObsIndex(obs)
    runs_idx = SingleRunsIndex(runs)

    clim_state = {
        "air_c": _causal_hour_climatology(obs_idx, "air_c"),
        "rh": _causal_hour_climatology(obs_idx, "rh"),
    }
    split_cutoff = season_split_cutoffs(obs_idx)

    all_rows: list[dict] = []
    buckets: dict[tuple[str, str, str, str], tuple[list[float], list[float]]] = collections.defaultdict(lambda: ([], []))
    leads_by_model: dict[str, list[float]] = collections.defaultdict(list)
    pers_ages_h: list[float] = []

    for t_obs in obs_idx.times:
        matched = obs_idx.match_within(t_obs, MAX_MATCH_MIN)
        if matched is None:
            continue
        obs_dt, obs_row, offset_min = matched
        valid_utc = t_obs
        valid_ist = valid_utc.astimezone(TZ)
        sk = season_of(valid_ist)
        split = "train_70" if valid_utc < split_cutoff[sk] else "test_30"

        t_issue = valid_utc - timedelta(minutes=HORIZON_MIN)
        issue_ist = t_issue.astimezone(TZ)
        pers_hit = obs_idx.latest_at_or_before(t_issue)
        if pers_hit is not None:
            pers_ages_h.append((valid_utc - pers_hit[0]).total_seconds() / 3600.0)

        for var in ("air_c", "rh"):
            y_true = obs_row.get(var)
            if y_true is None:
                continue
            y_pers = pers_hit[1].get(var) if pers_hit else None
            pers_utc = pers_hit[0].isoformat() if (pers_hit and y_pers is not None) else ""
            pers_age_h = round((valid_utc - pers_hit[0]).total_seconds() / 3600.0, 2) if (pers_hit and y_pers is not None) else None
            y_clim, clim_n = _query_causal_clim(clim_state[var], valid_ist, t_issue)

            if y_pers is not None:
                for s_key in (sk, "overall"):
                    for sp_key in (split, "all"):
                        buckets[(s_key, sp_key, var, "persistence_3h")][0].append(float(y_true))
                        buckets[(s_key, sp_key, var, "persistence_3h")][1].append(float(y_pers))
            if y_clim is not None:
                for s_key in (sk, "overall"):
                    for sp_key in (split, "all"):
                        buckets[(s_key, sp_key, var, "climatology_causal")][0].append(float(y_true))
                        buckets[(s_key, sp_key, var, "climatology_causal")][1].append(float(y_clim))

            for m in MODELS:
                fc = runs_idx.get_published_forecast(m, t_issue, valid_utc)
                if fc is None or fc.get(var) is None:
                    continue
                y_fc = float(fc[var])
                if var == "air_c":
                    leads_by_model[m].append(float(fc["lead_h"]))
                all_rows.append({
                    "season": sk,
                    "split": split,
                    "horizon": HORIZON_KEY,
                    "variable": var,
                    "model": m,
                    "issue_utc": t_issue.isoformat(),
                    "issue_ist": issue_ist.isoformat(),
                    "run_utc": fc["run_utc"].isoformat(),
                    "published_utc": fc["published_utc"].isoformat(),
                    "lead_h": fc["lead_h"],
                    "valid_utc": valid_utc.isoformat(),
                    "valid_ist": valid_ist.isoformat(),
                    "obs_utc": obs_dt.isoformat(),
                    "obs_offset_min": round(offset_min, 2),
                    "interpolated_from_hourly": fc["interpolated_from_hourly"],
                    "forecast": round(y_fc, 3),
                    "observed": round(float(y_true), 3),
                    "persistence_3h": round(float(y_pers), 3) if y_pers is not None else "",
                    "persistence_obs_utc": pers_utc,
                    "persistence_age_h": pers_age_h if pers_age_h is not None else "",
                    "climatology": round(float(y_clim), 3) if y_clim is not None else "",
                    "climatology_n_prior": clim_n,
                })
                for s_key in (sk, "overall"):
                    for sp_key in (split, "all"):
                        buckets[(s_key, sp_key, var, m)][0].append(float(y_true))
                        buckets[(s_key, sp_key, var, m)][1].append(y_fc)

    with ROWS_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)

    all_methods = MODELS + ["persistence_3h", "climatology_causal"]
    seasons_out: dict[str, dict] = {}
    summary_csv_rows: list[dict] = []

    for sk in SEASON_ORDER:
        train_mae = {
            m: round(float(mae(*buckets[(sk, "train_70", "air_c", m)])), 3)
            if buckets[(sk, "train_70", "air_c", m)][0] else None
            for m in MODELS
        }
        valid_tr = {m: v for m, v in train_mae.items() if v is not None}
        chosen = min(valid_tr, key=lambda k: valid_tr[k]) if valid_tr else None
        test_mae = {
            m: round(float(mae(*buckets[(sk, "test_30", "air_c", m)])), 3)
            if buckets[(sk, "test_30", "air_c", m)][0] else None
            for m in MODELS
        }

        splits_out: dict[str, dict] = {}
        for sp in ("train_70", "test_30", "all"):
            sp_v: dict[str, dict] = {}
            for var in ("air_c", "rh"):
                sp_v[var] = {}
                for m_name in all_methods:
                    sc = _score_pair(*buckets[(sk, sp, var, m_name)])
                    sp_v[var][m_name] = sc
                    summary_csv_rows.append({
                        "season": sk, "split": sp, "horizon": HORIZON_KEY, "variable": var,
                        "method": m_name, "n": sc["n"], "mae": sc["mae"],
                        "mae_ci_lo": sc["mae_ci95"][0], "mae_ci_hi": sc["mae_ci95"][1],
                        "rmse": sc["rmse"], "bias": sc["bias"],
                    })
            splits_out[sp] = sp_v

        seasons_out[sk] = {
            "chosen_model_on_train_70": chosen,
            "train_70_air_c_mae": train_mae,
            "test_30_air_c_mae": test_mae,
            "split_cutoff_utc": split_cutoff[sk].isoformat() if sk in split_cutoff else None,
            "splits": splits_out,
        }

    with SUMMARY_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary_csv_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_csv_rows)

    res = {
        "check": "forecast_skill_v3_3hourly_honest",
        "kind": "forecast_input_skill_station_verified",
        "station_id": "43063",
        "station_name": "IMD Poona / Shivajinagar (7.32 km from zone center)",
        "horizon": HORIZON_KEY,
        "horizon_label": HORIZON_LABEL,
        "cadence_note": (
            "WMO 43063 SYNOP reports are 3-hourly, so +30/+60/+120 min are NOT separately tested. "
            "Every evaluation uses issue_utc = valid_utc - 3 h and persistence (~3 h old reading)."
        ),
        "persistence_obs_age_hours": _stats_summary(pers_ages_h),
        "forecast_lead_hours_by_model": {m: _stats_summary(leads_by_model[m]) for m in MODELS},
        "models": MODELS,
        "model_labels": MODEL_LABELS,
        "publication_delay_h": PUB_DELAY_H,
        "n_rows_saved": len(all_rows),
        "seasons": seasons_out,
    }
    SUMMARY_JSON.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    r = run_forecast_skill()
    print(f"Saved {r['n_rows_saved']} rows ({r['horizon_label']})")
    print(f"Persistence obs age (h): {r['persistence_obs_age_hours']}")
    print(f"Forecast lead times (h): {r['forecast_lead_hours_by_model']}")
    for sk in SEASON_ORDER:
        so = r["seasons"][sk]
        ch = so["chosen_model_on_train_70"]
        ac = so["splits"]["test_30"]["air_c"]
        print(f"  [{sk:7s}] train_70 winner={ch} | test_30: {ch}={ac[ch]['mae']}C (n={ac[ch]['n']}) | pers(~3h)={ac['persistence_3h']['mae']}C | clim={ac['climatology_causal']['mae']}C")
