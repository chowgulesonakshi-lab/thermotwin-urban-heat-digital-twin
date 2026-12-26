"""v3 City-level feels-like & directional skill (honest 3-hourly cadence).

Uses raw WMO 43063 SYNOP T & Td-derived RH -> NOAA heat_index_c ("city-level
reference, not street truth") verified at 3-hourly station times (up to 3 h ahead),
comparing against persistence (~3 h old reading).

Usage:
  python -m eval.city_feels_skill
"""
from __future__ import annotations

import collections
import csv
import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import TZ  # noqa: E402
from app.services.heat_twin_service import heat_index_c  # noqa: E402
from eval.common import RESULTS_DIR, bias, bootstrap_ci, bootstrap_paired_ci, mae, rmse  # noqa: E402
from eval.dataset import (  # noqa: E402
    MAX_MATCH_MIN,
    SEASON_ORDER,
    ObsIndex,
    SingleRunsIndex,
    fetch_single_runs,
    fetch_station_obs,
    season_of,
)

FS_JSON = RESULTS_DIR / "forecast_skill.json"
OUT_CSV = RESULTS_DIR / "city_feels_skill.csv"
OUT_JSON = RESULTS_DIR / "city_feels_skill.json"


def run_city_feels_skill(model: str | None = None) -> dict:
    if model is None and FS_JSON.exists():
        fs = json.loads(FS_JSON.read_text(encoding="utf-8"))
        model = fs["seasons"]["overall"]["chosen_model_on_train_70"]
    model = model or "icon_seamless"

    obs_idx = ObsIndex(fetch_station_obs())
    runs_idx = SingleRunsIndex(fetch_single_runs())

    buckets = collections.defaultdict(lambda: {"yt": [], "yp": [], "pers": [], "obs_d": [], "fc_d": []})

    for t_obs in obs_idx.times:
        matched = obs_idx.match_within(t_obs, MAX_MATCH_MIN)
        if matched is None:
            continue
        _, row, _ = matched
        if row.get("air_c") is None or row.get("rh") is None:
            continue
        hi_obs = float(heat_index_c(row["air_c"], row["rh"]))
        sk = season_of(t_obs.astimezone(TZ))
        t_issue = t_obs - timedelta(hours=3)
        pers_hit = obs_idx.latest_at_or_before(t_issue)
        if pers_hit is None or pers_hit[1].get("air_c") is None or pers_hit[1].get("rh") is None:
            continue
        hi_pers = float(heat_index_c(pers_hit[1]["air_c"], pers_hit[1]["rh"]))

        fc_v = runs_idx.get_published_forecast(model, t_issue, t_obs)
        fc_0 = runs_idx.get_published_forecast(model, t_issue, pers_hit[0])
        if fc_v is None or fc_v.get("rh") is None:
            continue
        hi_fc_v = float(heat_index_c(fc_v["air_c"], fc_v["rh"]))
        hi_fc_0 = float(heat_index_c(fc_0["air_c"], fc_0["rh"])) if (fc_0 and fc_0.get("rh") is not None) else None

        for s_key in (sk, "overall"):
            b = buckets[s_key]
            b["yt"].append(hi_obs)
            b["yp"].append(hi_fc_v)
            b["pers"].append(hi_pers)
            if hi_fc_0 is not None:
                b["obs_d"].append(hi_obs - hi_pers)
                b["fc_d"].append(hi_fc_v - hi_fc_0)

    csv_rows = []
    seasons_out: dict[str, dict] = {}
    for sk in SEASON_ORDER:
        b = buckets[sk]
        if not b["yt"]:
            seasons_out[sk] = {"n": 0}
            continue
        n_pt, n_lo, n_hi = bootstrap_paired_ci(b["yt"], b["yp"], mae, n_boot=500)
        p_pt, p_lo, p_hi = bootstrap_paired_ci(b["yt"], b["pers"], mae, n_boot=500)
        nr_pt, _, _ = bootstrap_paired_ci(b["yt"], b["yp"], rmse, n_boot=500)
        pr_pt, _, _ = bootstrap_paired_ci(b["yt"], b["pers"], rmse, n_boot=500)
        obs_d, fc_d = np.array(b["obs_d"]), np.array(b["fc_d"])
        dir_acc, dir_lo, dir_hi = bootstrap_ci((np.sign(obs_d) == np.sign(fc_d)).astype(float), n_boot=500) if len(obs_d) else (float("nan"), float("nan"), float("nan"))
        sig = np.abs(obs_d) >= 0.3
        sig_dir = float((np.sign(obs_d[sig]) == np.sign(fc_d[sig])).mean()) if sig.any() else float("nan")
        d_mae = float(mae(obs_d, fc_d)) if len(obs_d) else float("nan")
        seasons_out[sk] = {
            "n": len(b["yt"]),
            "nwp": {"mae": round(n_pt, 3), "mae_ci95": [round(n_lo, 3), round(n_hi, 3)], "rmse": round(nr_pt, 3), "bias": round(bias(b["yt"], b["yp"]), 3)},
            "persistence_3h": {"mae": round(p_pt, 3), "mae_ci95": [round(p_lo, 3), round(p_hi, 3)], "rmse": round(pr_pt, 3), "bias": round(bias(b["yt"], b["pers"]), 3)},
            "delta_skill": {
                "n_delta": len(obs_d),
                "directional_accuracy": round(dir_acc, 3) if np.isfinite(dir_acc) else None,
                "directional_accuracy_ci95": [round(dir_lo, 3), round(dir_hi, 3)] if np.isfinite(dir_lo) else [None, None],
                "directional_accuracy_ge_0.3C": round(sig_dir, 3) if np.isfinite(sig_dir) else None,
                "n_ge_0.3C": int(sig.sum()),
                "delta_mae": round(d_mae, 3) if np.isfinite(d_mae) else None,
            },
        }
        csv_rows.append({
            "season": sk, "horizon": "up_to_3h", "n": len(b["yt"]),
            "nwp_mae": round(n_pt, 3), "pers_3h_mae": round(p_pt, 3),
            "nwp_rmse": round(nr_pt, 3), "pers_3h_rmse": round(pr_pt, 3),
            "nwp_bias": round(bias(b["yt"], b["yp"]), 3),
            "dir_acc": round(dir_acc, 3) if np.isfinite(dir_acc) else None,
            "dir_acc_ge_0.3C": round(sig_dir, 3) if np.isfinite(sig_dir) else None,
            "delta_mae": round(d_mae, 3) if np.isfinite(d_mae) else None,
        })

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)

    res = {
        "check": "city_level_feels_and_direction_skill_v3",
        "kind": "city_level_reference_not_street_truth",
        "horizon": "up_to_3h (verified at 3-hourly station times)",
        "model": model,
        "reference": "NOAA heat_index_c of raw IMD Poona (WMO 43063) T and Td-derived RH (city-level reference, not street truth)",
        "seasons": seasons_out,
    }
    OUT_JSON.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res
