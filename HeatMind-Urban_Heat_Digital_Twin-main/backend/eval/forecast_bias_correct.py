"""E7: Station bias correction for air temperature and relative humidity.

Corrects the winning Open-Meteo model using an exponentially decaying average of
recent forecast-minus-observed errors for the same hour of day (WMO 43063,
IMD Poona / Shivajinagar). Tunes decay alpha on the earlier 70% of the period
and evaluates MAE before vs after on the held-out later 30%.

Usage:
  python -m eval.forecast_bias_correct
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.common import RESULTS_DIR, mae  # noqa: E402
from eval.forecast_model_select import HORIZONS_H, PUB_DELAY_H, RUNS_CACHE, SYNOP_CACHE  # noqa: E402

MODELS_JSON = RESULTS_DIR / "forecast_models.json"
OUT_PATH = RESULTS_DIR / "forecast_bias_correction.json"
ALPHAS = [0.05, 0.1, 0.15, 0.2, 0.3, 0.4]


def _simulate_bias_correction(pairs: list[dict], var: str, alpha: float) -> tuple[list[float], list[float], list[float]]:
    """Run causal hour-of-day decaying bias correction over chronologically sorted pairs."""
    ema_by_hour: dict[int, float] = {}
    pending: list[tuple[datetime, int, float]] = []  # (valid_dt, hour, err = pred - obs)

    yt, yp_raw, yp_corr = [], [], []
    for rec in pairs:
        t_issue = rec["issue_dt"]
        # Flush observations that were already available at t_issue
        still_pending = []
        for v_dt, hr, err in pending:
            if v_dt <= t_issue:
                prev = ema_by_hour.get(hr)
                ema_by_hour[hr] = err if prev is None else (1.0 - alpha) * prev + alpha * err
            else:
                still_pending.append((v_dt, hr, err))
        pending = still_pending

        obs_v = rec["obs"]
        pred_v = rec["pred"]
        hr = rec["valid_dt"].hour
        bias_est = ema_by_hour.get(hr, 0.0)
        corr_v = pred_v - bias_est
        if var == "rh":
            corr_v = max(1.0, min(100.0, corr_v))

        yt.append(obs_v)
        yp_raw.append(pred_v)
        yp_corr.append(corr_v)
        pending.append((rec["valid_dt"], hr, pred_v - obs_v))

    return yt, yp_raw, yp_corr


def main() -> None:
    if not SYNOP_CACHE.exists() or not RUNS_CACHE.exists() or not MODELS_JSON.exists():
        raise SystemExit("Run `python -m eval.forecast_model_select` first.")

    obs = json.loads(SYNOP_CACHE.read_text(encoding="utf-8"))
    runs = json.loads(RUNS_CACHE.read_text(encoding="utf-8"))
    models_res = json.loads(MODELS_JSON.read_text(encoding="utf-8"))
    model = models_res.get("winner_heldout_air_c") or "icon_global"

    sorted_runs = []
    for k, hdata in runs.items():
        rt = datetime.fromisoformat(k)
        t_idx = {datetime.fromisoformat(t).replace(tzinfo=timezone.utc).isoformat(): i
                 for i, t in enumerate(hdata.get("time", []))}
        sorted_runs.append((rt, {"hourly": hdata, "t_idx": t_idx}))
    sorted_runs.sort(key=lambda x: x[0])

    sorted_obs_times = sorted(datetime.fromisoformat(k) for k in obs.keys())

    report: dict = {"model": model, "station_id": "43063", "variables": {}}
    for var, om_key in (("air_c", f"temperature_2m_{model}"), ("rh", f"relative_humidity_2m_{model}")):
        pairs: list[dict] = []
        for t_valid in sorted_obs_times:
            v_iso = t_valid.isoformat()
            ov = obs[v_iso].get(var)
            if ov is None:
                continue
            for h in HORIZONS_H:
                t_issue = t_valid - timedelta(hours=h)
                cutoff = t_issue - timedelta(hours=PUB_DELAY_H)
                chosen = None
                for rt, rdata in reversed(sorted_runs):
                    if rt <= cutoff and v_iso in rdata["t_idx"]:
                        chosen = rdata
                        break
                if chosen is None:
                    continue
                vi = chosen["t_idx"][v_iso]
                arr = chosen["hourly"].get(om_key)
                pv = arr[vi] if arr and vi < len(arr) else None
                if pv is None:
                    continue
                pairs.append({
                    "valid_dt": t_valid,
                    "issue_dt": t_issue,
                    "horizon_h": h,
                    "obs": float(ov),
                    "pred": float(pv),
                })

        pairs.sort(key=lambda r: (r["issue_dt"], r["valid_dt"]))
        split = int(len(pairs) * 0.7)

        best_alpha = ALPHAS[0]
        best_train_mae = float("inf")
        for a in ALPHAS:
            yt, _, yp_c = _simulate_bias_correction(pairs, var, a)
            m_train = mae(yt[:split], yp_c[:split])
            if m_train < best_train_mae:
                best_train_mae = m_train
                best_alpha = a

        yt, yp_raw, yp_corr = _simulate_bias_correction(pairs, var, best_alpha)
        before_30 = mae(yt[split:], yp_raw[split:])
        after_30 = mae(yt[split:], yp_corr[split:])
        improved = bool(after_30 < before_30)

        report["variables"][var] = {
            "n_total": len(pairs),
            "n_train_70pct": split,
            "n_heldout_30pct": len(pairs) - split,
            "best_alpha": best_alpha,
            "heldout_mae_before": round(before_30, 3),
            "heldout_mae_after": round(after_30, 3),
            "mae_delta": round(after_30 - before_30, 3),
            "improved": improved,
        }

    report["enable_by_default"] = bool(report["variables"]["air_c"]["improved"])
    OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
