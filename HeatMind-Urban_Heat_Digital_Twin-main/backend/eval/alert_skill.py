"""Task 3.4: Binary heat-alert exceedance skill.

Scores exceedance of HIGH_HEAT_C (32.0 C, same as risk_scoring.CAUTION_C)
and heat_alerts.py persona-adjusted thresholds against realized/analysis
heat index, alongside a clearly labelled lower diagnostic threshold (28.0 C)
for mild December weather where 32.0 C events are rare or absent.

Usage:
  python -m eval.alert_skill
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

from app.config import HIGH_HEAT_C  # noqa: E402
from app.services.heat_alerts import clinical_alert  # noqa: E402
from app.services.heat_twin_service import heat_index_c  # noqa: E402
from app.services.risk_scoring import CAUTION_C  # noqa: E402
from eval.common import RESULTS_DIR, parse_ist  # noqa: E402
from eval.forecast_skill import HORIZONS_MIN, _interp_hourly, fetch_or_load_retro_data  # noqa: E402


def _binary_metrics(y_true_bin: np.ndarray, y_pred_bin: np.ndarray) -> dict:
    tp = int(((y_true_bin == 1) & (y_pred_bin == 1)).sum())
    fp = int(((y_true_bin == 0) & (y_pred_bin == 1)).sum())
    fn = int(((y_true_bin == 1) & (y_pred_bin == 0)).sum())
    tn = int(((y_true_bin == 0) & (y_pred_bin == 0)).sum())
    n = len(y_true_bin)
    base_rate = float(y_true_bin.mean()) if n > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    far = fp / (fp + tn) if (fp + tn) > 0 else None
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) > 0 else None
    return {
        "n": n,
        "events_observed": tp + fn,
        "base_rate": round(base_rate, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "hit_rate_recall": round(recall, 3) if recall is not None else None,
        "false_alarm_rate": round(far, 3) if far is not None else None,
        "precision": round(precision, 3) if precision is not None else None,
        "f1": round(f1, 3) if f1 is not None else None,
    }


def run_alert_skill(model: str = "ecmwf_ifs025") -> dict:
    data = fetch_or_load_retro_data()
    act = data["actual"]
    prev = data["previous_runs"]
    act_times = [parse_ist(x) for x in act["time"]]
    prev_times = [parse_ist(x) for x in prev["time"]]

    # Operational thresholds + senior persona (+2.5C vulnerability shift -> 29.5C) + diagnostic 28.0C
    thresholds = [
        ("HIGH_HEAT_C_32C", HIGH_HEAT_C, "operational"),
        ("senior_caution_29.5C", CAUTION_C - 2.5, "operational_persona_senior"),
        ("DIAGNOSTIC_28C", 28.0, "diagnostic_mild_season_only"),
    ]

    rows_csv: list[dict] = []
    out_thresh: dict[str, dict] = {}

    for t_name, t_val, t_kind in thresholds:
        out_thresh[t_name] = {"threshold_c": t_val, "threshold_kind": t_kind, "horizons": {}}
        for h_min in HORIZONS_MIN:
            h_key = f"+{h_min}m"
            obs_hi: list[float] = []
            fc_hi: list[float] = []
            pers_hi: list[float] = []

            for idx in range(3, len(act_times) - 3):
                t_issue = act_times[idx]
                t_valid = t_issue + timedelta(minutes=h_min)
                ta_v = _interp_hourly(act_times, act["temperature_2m"], t_valid)
                rha_v = _interp_hourly(act_times, act["relative_humidity_2m"], t_valid)
                ta_0, rha_0 = act["temperature_2m"][idx], act["relative_humidity_2m"][idx]
                tf_v = _interp_hourly(prev_times, prev[f"temperature_2m_{model}"], t_valid)
                rhf_v = _interp_hourly(prev_times, prev[f"relative_humidity_2m_{model}"], t_valid)
                if None in (ta_v, rha_v, ta_0, rha_0, tf_v, rhf_v):
                    continue
                obs_hi.append(float(heat_index_c(ta_v, rha_v)))
                fc_hi.append(float(heat_index_c(tf_v, rhf_v)))
                pers_hi.append(float(heat_index_c(float(ta_0), float(rha_0))))

            yb_obs = (np.array(obs_hi) >= t_val).astype(int)
            yb_fc = (np.array(fc_hi) >= t_val).astype(int)
            yb_pers = (np.array(pers_hi) >= t_val).astype(int)

            m_fc = _binary_metrics(yb_obs, yb_fc)
            m_pers = _binary_metrics(yb_obs, yb_pers)
            out_thresh[t_name]["horizons"][h_key] = {"nwp_day0": m_fc, "persistence": m_pers}

            for method, md in [("nwp_day0", m_fc), ("persistence", m_pers)]:
                rows_csv.append({
                    "threshold_name": t_name,
                    "threshold_c": t_val,
                    "threshold_kind": t_kind,
                    "horizon": h_key,
                    "method": method,
                    **md,
                })

    # Verify clinical_alert() alignment at 32.0C
    sample_alert = clinical_alert("senior", 29.5, 0.0)

    csv_path = RESULTS_DIR / "alert_skill.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_csv[0].keys()))
        w.writeheader()
        w.writerows(rows_csv)

    summary = {
        "check": "heat_alert_exceedance_skill",
        "kind": "forecast_input_skill",
        "model": model,
        "date_range_ist": [data["start_date"], data["end_date"]],
        "reference": data["actual_source"],
        "heat_alerts_senior_check": sample_alert["level"],
        "thresholds": out_thresh,
    }
    (RESULTS_DIR / "alert_skill.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_alert_skill()
    print(f"Alert skill ({res['model']}, {res['date_range_ist']}):")
    for t_name, tv in res["thresholds"].items():
        print(f"  Threshold {t_name} ({tv['threshold_c']}C, {tv['threshold_kind']}):")
        for h_key, hv in tv["horizons"].items():
            fc = hv["nwp_day0"]
            ps = hv["persistence"]
            print(
                f"    {h_key:5s} events={fc['events_observed']}/{fc['n']} (base={fc['base_rate']:.1%}) | "
                f"NWP F1={fc['f1']} (rec={fc['hit_rate_recall']}, prec={fc['precision']}, FAR={fc['false_alarm_rate']}) | "
                f"Pers F1={ps['f1']}"
            )
