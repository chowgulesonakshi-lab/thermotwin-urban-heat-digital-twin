"""v3 Heat-alert exceedance skill with & without bias correction on identical test_30 rows.

Compares raw NWP, bias-corrected NWP (air_c + rh from forecast_bias_rows.csv),
and persistence (~3 h old reading) on the exact same held-out per-season test_30
rows for HIGH_HEAT_C (32.0 C) and senior_caution (29.5 C).

Also tunes a lower trigger offset on train_70 ONLY (maximizing F1 to reduce misses)
and evaluates that frozen trigger on test_30, reporting added false alarms.

Usage:
  python -m eval.alert_skill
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

from app.config import HIGH_HEAT_C  # noqa: E402
from app.services.heat_twin_service import heat_index_c  # noqa: E402
from app.services.risk_scoring import CAUTION_C  # noqa: E402
from eval.common import RESULTS_DIR  # noqa: E402
from eval.dataset import SEASON_ORDER, ObsIndex, fetch_station_obs  # noqa: E402

BIAS_ROWS = RESULTS_DIR / "forecast_bias_rows.csv"
OUT_CSV = RESULTS_DIR / "alert_skill.csv"
OUT_JSON = RESULTS_DIR / "alert_skill.json"
TRIGGER_OFFSETS = [0.0, -0.5, -1.0, -1.5, -2.0, -2.5]


def _binary_metrics(y_true_bin: np.ndarray, y_pred_bin: np.ndarray) -> dict:
    tp = int(((y_true_bin == 1) & (y_pred_bin == 1)).sum())
    fp = int(((y_true_bin == 0) & (y_pred_bin == 1)).sum())
    fn = int(((y_true_bin == 1) & (y_pred_bin == 0)).sum())
    tn = int(((y_true_bin == 0) & (y_pred_bin == 0)).sum())
    n = len(y_true_bin)
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    far = fp / (fp + tn) if (fp + tn) > 0 else None
    f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) > 0 else None
    return {
        "n": n,
        "events": tp + fn,
        "hits": tp,
        "misses": fn,
        "false_alarms": fp,
        "tn": tn,
        "recall": round(recall, 3) if recall is not None else None,
        "precision": round(precision, 3) if precision is not None else None,
        "far": round(far, 3) if far is not None else None,
        "f1": round(f1, 3) if f1 is not None else None,
    }


def _load_paired_bias_rows() -> list[dict]:
    by_key: dict[str, dict] = collections.defaultdict(dict)
    with BIAS_ROWS.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            by_key[row["valid_utc"]][row["variable"]] = row

    obs_idx = ObsIndex(fetch_station_obs())
    paired = []
    for valid_utc, d in sorted(by_key.items()):
        if "air_c" not in d or "rh" not in d:
            continue
        ta, rh = d["air_c"], d["rh"]
        from datetime import datetime
        t_issue = datetime.fromisoformat(ta["issue_utc"])
        pers_hit = obs_idx.latest_at_or_before(t_issue)
        hi_pers = (
            float(heat_index_c(pers_hit[1]["air_c"], pers_hit[1]["rh"]))
            if (pers_hit and pers_hit[1].get("air_c") is not None and pers_hit[1].get("rh") is not None)
            else None
        )
        paired.append({
            "valid_utc": valid_utc,
            "season": ta["season"],
            "split": ta["split"],
            "hi_obs": float(heat_index_c(float(ta["observed"]), float(rh["observed"]))),
            "hi_raw": float(heat_index_c(float(ta["forecast_raw"]), float(rh["forecast_raw"]))),
            "hi_corr": float(heat_index_c(float(ta["forecast_corrected"]), float(rh["forecast_corrected"]))),
            "hi_pers": hi_pers,
        })
    return paired


def run_alert_skill(model: str = "icon_seamless") -> dict:
    assert BIAS_ROWS.exists(), "Run eval.forecast_bias before eval.alert_skill."
    paired = _load_paired_bias_rows()
    thresholds = [
        ("HIGH_HEAT_C_32C", HIGH_HEAT_C),
        ("senior_caution_29.5C", CAUTION_C - 2.5),
    ]

    out_thresh: dict[str, dict] = {}
    csv_rows: list[dict] = []

    for t_name, t_val in thresholds:
        # Tune lower trigger offset for corrected NWP on train_70 ONLY (maximizing overall F1)
        tr = [r for r in paired if r["split"] == "train_70"]
        yt_tr = (np.array([r["hi_obs"] for r in tr]) >= t_val).astype(int)
        hc_tr = np.array([r["hi_corr"] for r in tr])
        best_offset = 0.0
        best_tr_f1 = -1.0
        for off in TRIGGER_OFFSETS:
            m_tr = _binary_metrics(yt_tr, (hc_tr >= t_val + off).astype(int))
            f1 = m_tr["f1"] if m_tr["f1"] is not None else -1.0
            if f1 > best_tr_f1:
                best_tr_f1 = f1
                best_offset = off

        seasons_out: dict[str, dict] = {}
        for sk in SEASON_ORDER:
            sub = [r for r in paired if r["split"] == "test_30" and (sk == "overall" or r["season"] == sk)]
            yb = (np.array([r["hi_obs"] for r in sub]) >= t_val).astype(int)
            raw_m = _binary_metrics(yb, (np.array([r["hi_raw"] for r in sub]) >= t_val).astype(int))
            corr_m = _binary_metrics(yb, (np.array([r["hi_corr"] for r in sub]) >= t_val).astype(int))
            tuned_m = _binary_metrics(yb, (np.array([r["hi_corr"] for r in sub]) >= (t_val + best_offset)).astype(int))

            p_sub = [r for r in sub if r["hi_pers"] is not None]
            pers_m = _binary_metrics(
                (np.array([r["hi_obs"] for r in p_sub]) >= t_val).astype(int),
                (np.array([r["hi_pers"] for r in p_sub]) >= t_val).astype(int),
            )
            seasons_out[sk] = {
                "raw_nwp": raw_m,
                "corrected_nwp": corr_m,
                "corrected_tuned_trigger": {
                    "trigger_offset_c": best_offset,
                    "trigger_c": round(t_val + best_offset, 2),
                    "added_false_alarms_vs_raw": tuned_m["false_alarms"] - raw_m["false_alarms"],
                    "added_false_alarms_vs_corr": tuned_m["false_alarms"] - corr_m["false_alarms"],
                    **tuned_m,
                },
                "persistence_3h": pers_m,
            }
            for method, md in (
                ("raw_nwp", raw_m),
                ("corrected_nwp", corr_m),
                ("corrected_tuned_trigger", tuned_m),
                ("persistence_3h", pers_m),
            ):
                csv_rows.append({"threshold": t_name, "threshold_c": t_val, "season": sk, "method": method, **md})

        out_thresh[t_name] = {
            "threshold_c": t_val,
            "tuned_trigger_offset_on_train_70": best_offset,
            "tuned_trigger_c": round(t_val + best_offset, 2),
            "train_70_best_f1": round(best_tr_f1, 3),
            "test_30_by_season": seasons_out,
        }

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)

    res = {
        "check": "heat_alert_exceedance_v3_with_bias_correction",
        "kind": "city_level_reference_not_street_truth",
        "horizon": "up_to_3h (verified at 3-hourly station times)",
        "model": model,
        "thresholds": out_thresh,
    }
    OUT_JSON.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    r = run_alert_skill()
    for t_name, tv in r["thresholds"].items():
        print(f"\n[{t_name}] tuned trigger on train_70: {tv['tuned_trigger_c']}C (offset {tv['tuned_trigger_offset_on_train_70']}C)")
        for sk in SEASON_ORDER:
            s = tv["test_30_by_season"][sk]
            rm, cm, tm = s["raw_nwp"], s["corrected_nwp"], s["corrected_tuned_trigger"]
            print(f"  {sk:8s} ev={rm['events']:3d}/{rm['n']:3d} | raw F1={rm['f1']} (H={rm['hits']},M={rm['misses']},FA={rm['false_alarms']}) | corr F1={cm['f1']} (H={cm['hits']},M={cm['misses']},FA={cm['false_alarms']}) | tuned F1={tm['f1']} (H={tm['hits']},M={tm['misses']},FA={tm['false_alarms']}, +{tm['added_false_alarms_vs_corr']} FA)")
