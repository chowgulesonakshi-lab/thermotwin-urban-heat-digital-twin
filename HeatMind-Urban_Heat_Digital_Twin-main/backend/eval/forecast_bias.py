"""v3 Audited causal station bias correction (deduplicated, delayed, per-season 70/30).

Audit of v2 bugs fixed here:
  1. v2 stacked 3 horizons (+60/+120/+180m) per observation -> n_test=1,843 (~3x 619)
     AND pushed every observation into `pending` 3 times, triple-updating the EMA.
  2. v2 used a global 70/30 split (test_30 = late Oct-Dec only) instead of the
     per-season chronological 70/30 split used by forecast_skill.py (causing starting
     MAE 1.280 C vs ~1.16 C).
  3. v2 assumed 0-min SYNOP receipt delay; v3 enforces SYNOP_RECEIPT_DELAY_MIN = 45
     (an observation at obs_utc is usable only when obs_utc + 45 min <= issue_utc).

Each unique valid_utc updates the hour-of-day decaying average AT MOST ONCE.
Alpha is tuned on the combined `train_70` across seasons ONLY, then MAE and bias
before/after are reported on held-out `test_30` by season and overall.

Usage:
  python -m eval.forecast_bias
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import TZ  # noqa: E402
from eval.common import RESULTS_DIR, bias, mae, rmse  # noqa: E402
from eval.dataset import (  # noqa: E402
    MAX_MATCH_MIN,
    SEASON_ORDER,
    ObsIndex,
    SingleRunsIndex,
    fetch_single_runs,
    fetch_station_obs,
    season_of,
)
from eval.forecast_skill import season_split_cutoffs  # noqa: E402

FS_JSON = RESULTS_DIR / "forecast_skill.json"
OUT_JSON = RESULTS_DIR / "forecast_bias.json"
OUT_CSV = RESULTS_DIR / "forecast_bias_rows.csv"
SYNOP_RECEIPT_DELAY_MIN = 45
ALPHAS = [0.05, 0.1, 0.15, 0.2, 0.3, 0.4]


def _simulate_dedup_causal(records: list[dict], var: str, alpha: float) -> tuple[list[dict], list[float], list[float], list[float]]:
    """Run strictly causal EMA where each unique observation updates ema_by_hour AT MOST ONCE."""
    ema_by_hour: dict[int, float] = {}
    pending: list[tuple[datetime, datetime, int, float]] = []  # (avail_utc, obs_utc, ist_hr, err)
    updated_obs_keys: set[str] = set()
    rows: list[dict] = []
    yt, yp_raw, yp_corr = [], [], []

    for rec in records:
        t_issue = rec["issue_utc"]
        still_pending = []
        max_avail_used = ""
        max_obs_used = ""
        for avail_dt, obs_dt, hr, err in pending:
            if avail_dt <= t_issue:
                obs_key = obs_dt.isoformat()
                if obs_key not in updated_obs_keys:
                    prev = ema_by_hour.get(hr)
                    ema_by_hour[hr] = err if prev is None else (1.0 - alpha) * prev + alpha * err
                    updated_obs_keys.add(obs_key)
                if not max_avail_used or avail_dt.isoformat() > max_avail_used:
                    max_avail_used = avail_dt.isoformat()
                if not max_obs_used or obs_dt.isoformat() > max_obs_used:
                    max_obs_used = obs_dt.isoformat()
            else:
                still_pending.append((avail_dt, obs_dt, hr, err))
        pending = still_pending

        hr = rec["valid_ist"].hour
        b_est = ema_by_hour.get(hr, 0.0)
        corr = rec["pred"] - b_est
        if var == "rh":
            corr = max(1.0, min(100.0, corr))

        yt.append(rec["obs"])
        yp_raw.append(rec["pred"])
        yp_corr.append(corr)
        rows.append({
            "variable": var,
            "season": rec["season"],
            "split": rec["split"],
            "horizon": "up_to_3h",
            "issue_utc": t_issue.isoformat(),
            "valid_utc": rec["valid_utc"].isoformat(),
            "obs_utc": rec["obs_utc"].isoformat(),
            "obs_available_utc": (rec["obs_utc"] + timedelta(minutes=SYNOP_RECEIPT_DELAY_MIN)).isoformat(),
            "max_obs_utc_used_for_bias": max_obs_used,
            "max_obs_available_utc_used": max_avail_used,
            "bias_applied": round(b_est, 4),
            "observed": round(rec["obs"], 3),
            "forecast_raw": round(rec["pred"], 3),
            "forecast_corrected": round(corr, 3),
        })
        pending.append((
            rec["obs_utc"] + timedelta(minutes=SYNOP_RECEIPT_DELAY_MIN),
            rec["obs_utc"],
            hr,
            rec["pred"] - rec["obs"],
        ))

    return rows, yt, yp_raw, yp_corr


def run_forecast_bias(model: str | None = None) -> dict:
    if model is None and FS_JSON.exists():
        fs = json.loads(FS_JSON.read_text(encoding="utf-8"))
        model = fs["seasons"]["overall"]["chosen_model_on_train_70"]
    model = model or "icon_seamless"

    obs_idx = ObsIndex(fetch_station_obs())
    runs_idx = SingleRunsIndex(fetch_single_runs())
    split_cutoff = season_split_cutoffs(obs_idx)

    report: dict = {
        "check": "station_bias_correction_v3_dedup_delayed",
        "model": model,
        "station_id": "43063",
        "synop_receipt_delay_min": SYNOP_RECEIPT_DELAY_MIN,
        "v2_bug_audit": (
            "1) v2 stacked 3 horizons (+60/+120/+180m) per observation -> n_test=1,843 (~3x 619) "
            "AND pushed each observation into `pending` 3 times, triple-updating ema_by_hour. "
            "2) v2 used a global 70/30 split (test_30 = late Oct-Dec only) instead of forecast_skill.py's "
            "per-season chronological 70/30 split, shifting starting MAE from ~1.16 C to 1.280 C. "
            "3) v2 assumed 0-min SYNOP receipt delay; v3 enforces SYNOP_RECEIPT_DELAY_MIN = 45 min."
        ),
        "note": "WMO 43063 is 7.32 km outside Narhe-Swargate; corrects regional NWP bias, not street-level differences.",
        "variables": {},
    }
    all_saved_rows: list[dict] = []

    for var in ("air_c", "rh"):
        records: list[dict] = []
        for t_obs in obs_idx.times:
            matched = obs_idx.match_within(t_obs, MAX_MATCH_MIN)
            if matched is None:
                continue
            obs_dt, row, _ = matched
            ov = row.get(var)
            if ov is None:
                continue
            valid_ist = t_obs.astimezone(TZ)
            sk = season_of(valid_ist)
            split = "train_70" if t_obs < split_cutoff[sk] else "test_30"
            t_issue = t_obs - timedelta(hours=3)
            fc = runs_idx.get_published_forecast(model, t_issue, t_obs)
            if fc is None or fc.get(var) is None:
                continue
            records.append({
                "season": sk,
                "split": split,
                "issue_utc": t_issue,
                "valid_utc": t_obs,
                "valid_ist": valid_ist,
                "obs_utc": obs_dt,
                "obs": float(ov),
                "pred": float(fc[var]),
            })

        records.sort(key=lambda r: r["valid_utc"])

        # Tune alpha on combined train_70 across seasons ONLY
        best_alpha = ALPHAS[0]
        best_tr_mae = float("inf")
        for a in ALPHAS:
            rows_a, yt_a, _, ypc_a = _simulate_dedup_causal(records, var, a)
            tr_idx = [i for i, r in enumerate(rows_a) if r["split"] == "train_70"]
            m_tr = mae([yt_a[i] for i in tr_idx], [ypc_a[i] for i in tr_idx])
            if m_tr < best_tr_mae:
                best_tr_mae = m_tr
                best_alpha = a

        rows, yt, yp_raw, yp_corr = _simulate_dedup_causal(records, var, best_alpha)
        all_saved_rows.extend(rows)

        # Report held-out test_30 metrics BY SEASON and OVERALL
        by_season_test: dict[str, dict] = {}
        for sk in SEASON_ORDER:
            idxs = [i for i, r in enumerate(rows) if r["split"] == "test_30" and (sk == "overall" or r["season"] == sk)]
            if not idxs:
                by_season_test[sk] = {"n": 0}
                continue
            y_s = [yt[i] for i in idxs]
            r_s = [yp_raw[i] for i in idxs]
            c_s = [yp_corr[i] for i in idxs]
            mb, ma = mae(y_s, r_s), mae(y_s, c_s)
            by_season_test[sk] = {
                "n": len(idxs),
                "mae_before": round(mb, 3),
                "mae_after": round(ma, 3),
                "mae_delta": round(ma - mb, 3),
                "rmse_before": round(rmse(y_s, r_s), 3),
                "rmse_after": round(rmse(y_s, c_s), 3),
                "bias_before": round(bias(y_s, r_s), 3),
                "bias_after": round(bias(y_s, c_s), 3),
                "improved": bool(ma < mb),
            }

        ov = by_season_test["overall"]
        report["variables"][var] = {
            "n_total": len(records),
            "n_train_70": sum(1 for r in rows if r["split"] == "train_70"),
            "n_test_30": ov["n"],
            "best_alpha_train_70": best_alpha,
            "heldout_mae_before": ov["mae_before"],
            "heldout_mae_after": ov["mae_after"],
            "heldout_mae_delta": ov["mae_delta"],
            "heldout_rmse_before": ov["rmse_before"],
            "heldout_rmse_after": ov["rmse_after"],
            "heldout_bias_before": ov["bias_before"],
            "heldout_bias_after": ov["bias_after"],
            "improved": ov["improved"],
            "test_30_by_season": by_season_test,
        }

    report["enable_forecast_bias_correction_default"] = bool(report["variables"]["air_c"]["improved"])

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_saved_rows[0].keys()))
        w.writeheader()
        w.writerows(all_saved_rows)

    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    r = run_forecast_bias()
    for var in ("air_c", "rh"):
        v = r["variables"][var]
        print(f"\n[{var}] alpha={v['best_alpha_train_70']} n_test_30={v['n_test_30']} | MAE {v['heldout_mae_before']} -> {v['heldout_mae_after']} ({v['heldout_mae_delta']:+.3f}) | bias {v['heldout_bias_before']:+.3f} -> {v['heldout_bias_after']:+.3f}")
        for sk in SEASON_ORDER:
            s = v["test_30_by_season"][sk]
            print(f"  {sk:8s} n={s['n']:3d} | MAE {s['mae_before']} -> {s['mae_after']} ({s['mae_delta']:+.3f}) | bias {s['bias_before']:+.3f} -> {s['bias_after']:+.3f}")
