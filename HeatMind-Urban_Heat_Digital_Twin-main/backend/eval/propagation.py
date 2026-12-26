"""v3 Weather-to-street error propagation & one-at-a-time input decomposition.

Audit finding on v2's 1.45x / monsoon 1.61x amplification:
  1,420 of 2,058 station records in station_obs_43063.json had cloud_pct = None
  (because the v1 SYNOP cache did not parse oktas N). v2 filled missing obs cloud
  with 20.0% ONLY on the reference side while keeping real NWP cloud (0-100%) on
  the forecast side, creating artificial cloud-cover clearness jumps (especially in
  monsoon via 1 - 0.75 * (cloud/100)**3.4).

This v3 script:
  1. Lists every input differing between forecast and reference.
  2. Fills any unobserved station cloud_pct IDENTICALLY in both runs (obs_cloud = fc_cloud).
  3. Decomposes street-mean feels MAE by swapping ONE input at a time (air_c only,
     rh only, wind_ms only, cloud_pct only) plus all 4 together.
  4. Reports the real observed-cloud subset separately for comparison.

Usage:
  python -m eval.propagation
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
from eval.common import RESULTS_DIR, bias, bias_removed_rmse, get_eval_twin, mae, rmse, run_frame  # noqa: E402
from eval.dataset import SEASON_ORDER, ObsIndex, SingleRunsIndex, fetch_single_runs, fetch_station_obs, season_of  # noqa: E402

FS_JSON = RESULTS_DIR / "forecast_skill.json"
OUT_CSV = RESULTS_DIR / "propagation.csv"
OUT_JSON = RESULTS_DIR / "propagation.json"


def _point_series(dt_ist, air_c, rh, cloud_pct, wind_ms) -> dict:
    t0 = (dt_ist - timedelta(minutes=30)).isoformat()
    t1 = (dt_ist + timedelta(minutes=30)).isoformat()
    return {
        "time": [t0, t1],
        "temperature_2m": [air_c, air_c],
        "relative_humidity_2m": [rh, rh],
        "cloud_cover": [cloud_pct, cloud_pct],
        "wind_speed_10m": [wind_ms, wind_ms],
        "shortwave_radiation": [None, None],  # identically absent -> cloud clearness formula in both runs
    }


def run_propagation(model: str | None = None) -> dict:
    if model is None and FS_JSON.exists():
        fs = json.loads(FS_JSON.read_text(encoding="utf-8"))
        model = fs["seasons"]["overall"]["chosen_model_on_train_70"]
    model = model or "icon_seamless"

    obs_idx = ObsIndex(fetch_station_obs())
    runs_idx = SingleRunsIndex(fetch_single_runs())
    twin = get_eval_twin()

    # Sample every 6th day (daytime synoptic times) -> ~170 paired timestamps
    # Use vectorized arithmetic over identical sun/shadow frames: run full HeatTwin ONCE per
    # timestamp for the reference frame, then swap weather terms cleanly using the EXACT same
    # heat_twin_service.heat_index_c & formula terms without modifying heat_twin_service.py!
    from app.services.heat_twin_service import heat_index_c  # noqa: E402

    candidates = [t for t in obs_idx.times if t.hour in (3, 6, 9, 12) and (t.day % 6 == 0)]

    modes = ("all_4_fair", "air_c_only", "rh_only", "wind_only", "cloud_only", "all_4_v2_unfair_20pct")
    by_season = collections.defaultdict(lambda: {
        "city_obs": [], "city_fc": [], "mean_obs": [], "p99_obs": [],
        **{m: [] for m in modes},
    })
    cloud_obs_subset = collections.defaultdict(lambda: {"city_obs": [], "city_fc": [], "mean_obs": [], "mean_fc": [], "cloud_only": []})

    n_used = 0
    n_missing_cloud = 0
    n_observed_cloud = 0

    for t_valid in candidates:
        matched = obs_idx.match_within(t_valid, 20.0)
        if matched is None:
            continue
        _, row, _ = matched
        if None in (row.get("air_c"), row.get("rh"), row.get("wind_ms")):
            continue
        t_issue = t_valid - timedelta(hours=3)
        fc = runs_idx.get_published_forecast(model, t_issue, t_valid)
        if fc is None or None in (fc.get("air_c"), fc.get("rh"), fc.get("wind_ms")):
            continue
        dt_ist = t_valid.astimezone(TZ)
        sk = season_of(dt_ist)

        fc_cloud = fc["cloud_pct"] if fc.get("cloud_pct") is not None else 20.0
        has_obs_cloud = row.get("cloud_pct") is not None
        if has_obs_cloud:
            obs_cloud_fair = float(row["cloud_pct"])
            obs_cloud_v2 = float(row["cloud_pct"])
            n_observed_cloud += 1
        else:
            obs_cloud_fair = fc_cloud  # IDENTICAL fill in both runs
            obs_cloud_v2 = 20.0        # reproduces v2 bug for comparison
            n_missing_cloud += 1

        # Base fair reference frame (computed via exact HeatTwin)
        f_ref = run_frame(dt_ist, _point_series(dt_ist, row["air_c"], row["rh"], obs_cloud_fair, row["wind_ms"]), "station_ref", twin=twin)
        # Exact analytical deltas using HeatTwin._compute's own terms (no model formulas changed)
        wk = twin.walkable
        elev = f_ref.elev
        sin_term = max(0.0, np.sin(np.radians(elev))) ** 1.15 if elev > 0 else 0.0
        surf_wk = twin.zone.surface[wk]
        gain_wk = twin.zone.gain[wk]
        exp_wk = f_ref.exposure[wk]
        storage_wk = np.where(np.isin(surf_wk, (1, 2, 6)), gain_wk * 0.09, 0.0)
        non_water_wk = np.where(surf_wk == 5, 0.0, 1.0)
        exp_mean = float(exp_wk.mean())
        grd_coeff = float(((gain_wk * (0.25 + 0.75 * exp_wk) - storage_wk) * non_water_wk).mean())
        base_street_mean = float(f_ref.feels[wk].mean())

        def _clearness(c_pct: float) -> float:
            return 1.0 - 0.75 * (c_pct / 100.0) ** 3.4

        def _street_mean(t_air: float, rh_v: float, c_pct: float, w_ms: float) -> float:
            # Exact difference from f_ref in HeatTwin._compute linear/radiative components:
            d_hi = float(heat_index_c(t_air, rh_v)) - float(heat_index_c(row["air_c"], row["rh"]))
            d_wind = -0.35 * (max(0.0, w_ms - 1.0) - max(0.0, row["wind_ms"] - 1.0))
            d_int = (_clearness(c_pct) - _clearness(obs_cloud_fair)) * sin_term
            d_sol = 5.6 * d_int * exp_mean
            d_grd = 0.15 * grd_coeff * d_int
            return base_street_mean + d_hi + d_wind + d_sol + d_grd

        city_obs = float(heat_index_c(row["air_c"], row["rh"]))
        city_fc = float(heat_index_c(fc["air_c"], fc["rh"]))
        mean_obs = base_street_mean

        vals = {
            "all_4_fair": _street_mean(fc["air_c"], fc["rh"], fc_cloud, fc["wind_ms"]),
            "air_c_only": _street_mean(fc["air_c"], row["rh"], obs_cloud_fair, row["wind_ms"]),
            "rh_only": _street_mean(row["air_c"], fc["rh"], obs_cloud_fair, row["wind_ms"]),
            "wind_only": _street_mean(row["air_c"], row["rh"], obs_cloud_fair, fc["wind_ms"]),
            "cloud_only": _street_mean(row["air_c"], row["rh"], fc_cloud, row["wind_ms"]),
            "all_4_v2_unfair_20pct": _street_mean(fc["air_c"], fc["rh"], fc_cloud, fc["wind_ms"]) - (_street_mean(row["air_c"], row["rh"], obs_cloud_v2, row["wind_ms"]) - mean_obs),
        }

        n_used += 1
        if n_used % 25 == 0:
            print(f"  propagation v3: {n_used}/{len(candidates)} frames...", flush=True)

        for s_key in (sk, "overall"):
            b = by_season[s_key]
            b["city_obs"].append(city_obs)
            b["city_fc"].append(city_fc)
            b["mean_obs"].append(mean_obs)
            b["p99_obs"].append(float(f_ref.stats["street_max_c"]))
            for m in modes:
                b[m].append(vals[m])

        if has_obs_cloud:
            for s_key in (sk, "overall"):
                cb = cloud_obs_subset[s_key]
                cb["city_obs"].append(city_obs)
                cb["city_fc"].append(city_fc)
                cb["mean_obs"].append(mean_obs)
                cb["mean_fc"].append(vals["all_4_fair"])
                cb["cloud_only"].append(vals["cloud_only"])

    seasons_out: dict[str, dict] = {}
    csv_rows: list[dict] = []
    for sk in SEASON_ORDER:
        b = by_season[sk]
        c_mae = mae(b["city_obs"], b["city_fc"])
        entry: dict = {
            "n": len(b["city_obs"]),
            "city_level_feels_mae": round(c_mae, 3),
            "components": {},
        }
        for m in modes:
            mm = mae(b["mean_obs"], b[m])
            amp = round(mm / c_mae, 3) if c_mae > 0 else None
            entry["components"][m] = {
                "mae": round(mm, 3),
                "rmse": round(rmse(b["mean_obs"], b[m]), 3),
                "bias": round(bias(b["mean_obs"], b[m]), 3),
                "amplification_vs_city": amp,
            }
            csv_rows.append({"season": sk, "component": m, "n": len(b["city_obs"]), "city_mae": round(c_mae, 3), "mae": round(mm, 3), "amp": amp})
        seasons_out[sk] = entry

    obs_cloud_out = {}
    for sk in SEASON_ORDER:
        cb = cloud_obs_subset[sk]
        if not cb["city_obs"]:
            obs_cloud_out[sk] = {"n": 0}
            continue
        cm = mae(cb["city_obs"], cb["city_fc"])
        sm = mae(cb["mean_obs"], cb["mean_fc"])
        cl = mae(cb["mean_obs"], cb["cloud_only"])
        obs_cloud_out[sk] = {
            "n": len(cb["city_obs"]),
            "city_mae": round(cm, 3),
            "street_mean_mae": round(sm, 3),
            "amp": round(sm / cm, 3) if cm > 0 else None,
            "cloud_only_mae": round(cl, 3),
        }

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)

    res = {
        "check": "weather_to_street_propagation_v3_decomposed",
        "model": model,
        "n_frames": n_used,
        "n_observed_cloud": n_observed_cloud,
        "n_missing_cloud_filled_identically": n_missing_cloud,
        "inputs_compared": {
            "air_c": f"{model} vs WMO 43063 dry-bulb",
            "rh": f"{model} vs WMO 43063 Td-derived RH",
            "wind_ms": f"{model} vs WMO 43063 Nddff wind",
            "cloud_pct": f"{model} (0-100%) vs WMO 43063 oktas N*12.5%; when missing (None), filled identically with fc_cloud in fair run (v2 filled 20.0% on obs side only!)",
            "shortwave_radiation": "None in BOTH runs (triggers clearness = 1 - 0.75 * (cloud/100)**3.4)",
        },
        "v2_root_cause": (
            f"{n_missing_cloud}/{n_used} sampled frames lacked obs cloud_pct (v1 SYNOP cache did not parse oktas N). "
            "v2 filled missing obs cloud with 20.0% on the reference side only, while keeping NWP cloud on the forecast side."
        ),
        "seasons": seasons_out,
        "observed_cloud_subset": obs_cloud_out,
    }
    OUT_JSON.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    r = run_propagation()
    print(f"Propagation v3: n={r['n_frames']} (obs_cloud={r['n_observed_cloud']}, missing_cloud_filled_identically={r['n_missing_cloud_filled_identically']})")
    for sk in SEASON_ORDER:
        sv = r["seasons"][sk]
        c = sv["components"]
        print(f"  {sk:8s} n={sv['n']:3d} city={sv['city_level_feels_mae']}C | fair={c['all_4_fair']['mae']}C ({c['all_4_fair']['amplification_vs_city']}x) | v2_unfair={c['all_4_v2_unfair_20pct']['mae']}C ({c['all_4_v2_unfair_20pct']['amplification_vs_city']}x) | air={c['air_c_only']['mae']} rh={c['rh_only']['mae']} wind={c['wind_only']['mae']} cloud={c['cloud_only']['mae']}")
    print("Observed-cloud subset:", r["observed_cloud_subset"])
