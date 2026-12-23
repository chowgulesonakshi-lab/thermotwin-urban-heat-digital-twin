"""E2: Forecast model selection against real Pune station observations (WMO 43063).

Compares Open-Meteo NWP models covering Pune using the Single Runs API
(forecasts as actually issued, respecting a 5h publication delay) against
real 3-hourly SYNOP observations from IMD Poona / Shivajinagar (WMO 43063,
~7.3 km from zone center) fetched from Ogimet, plus persistence and
hour-of-day climatology baselines.

Usage:
  python -m eval.forecast_model_select
"""
from __future__ import annotations

import json
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from app.services.weather import PUNE_CLIMATE, _diurnal  # noqa: E402
from eval.common import RESULTS_DIR, bias, mae, rmse  # noqa: E402

STATION_ID = "43063"
STATION_NAME = "IMD Poona / Shivajinagar"
STATION_LAT = 18.5333
STATION_LON = 73.8500
STATION_DIST_KM = 7.3

START_DATE = datetime(2026, 4, 1, tzinfo=timezone.utc)
END_DATE = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)

MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_global", "gem_global", "ukmo_seamless"]
HORIZONS_H = [1, 2, 3]
PUB_DELAY_H = 5.0

SYNOP_CACHE = RESULTS_DIR / "pune_synop_43063_2026.json"
RUNS_CACHE = RESULTS_DIR / "single_runs_43063_2026.json"
OUT_PATH = RESULTS_DIR / "forecast_models.json"


def _rh_from_t_td(t_c: float, td_c: float) -> float:
    es = math.exp((17.625 * t_c) / (243.04 + t_c))
    e = math.exp((17.625 * td_c) / (243.04 + td_c))
    return max(1.0, min(100.0, 100.0 * (e / es)))


def parse_synop_line(line: str) -> tuple[str, dict] | None:
    """Parse one Ogimet SYNOP CSV line into (iso_utc, {air_c, rh, wind_ms})."""
    parts = line.strip().split(",", 6)
    if len(parts) < 7:
        return None
    _, y, m, d, hh, mm, msg = parts
    if "NIL" in msg:
        return None
    tokens = msg.replace("=", "").split()
    try:
        idx = tokens.index("AAXX")
        yyggi = tokens[idx + 1]
        iw = yyggi[4] if len(yyggi) >= 5 else "4"
        body = tokens[idx + 3 :]
    except (ValueError, IndexError):
        return None

    # Wind group is the second group after 43063 (first is iRixhVV, second is Nddff)
    wind_ms: float | None = None
    if len(body) >= 2 and len(body[1]) == 5 and body[1][3:5].isdigit():
        ff = int(body[1][3:5])
        if ff < 99:
            wind_ms = ff * 0.514444 if iw in ("3", "4") else float(ff)

    air_c: float | None = None
    td_c: float | None = None
    # Section 1 ends at '333' or '555'
    sec1 = []
    for tok in body[2:]:
        if tok in ("333", "444", "555"):
            break
        sec1.append(tok)

    for tok in sec1:
        if len(tok) == 5 and tok.isdigit():
            if tok.startswith("1") and air_c is None and tok[1] in ("0", "1"):
                sign = -1.0 if tok[1] == "1" else 1.0
                air_c = sign * int(tok[2:5]) / 10.0
            elif tok.startswith("2") and td_c is None and tok[1] in ("0", "1"):
                sign = -1.0 if tok[1] == "1" else 1.0
                td_c = sign * int(tok[2:5]) / 10.0

    if air_c is None:
        return None
    rh = _rh_from_t_td(air_c, td_c) if td_c is not None else None
    ts = datetime(int(y), int(m), int(d), int(hh), int(mm), tzinfo=timezone.utc)
    return ts.isoformat(), {"air_c": round(air_c, 2), "rh": round(rh, 1) if rh is not None else None,
                            "wind_ms": round(wind_ms, 2) if wind_ms is not None else None}


def fetch_synop_obs(force: bool = False) -> dict[str, dict]:
    obs: dict[str, dict] = {}
    if SYNOP_CACHE.exists() and not force:
        obs = json.loads(SYNOP_CACHE.read_text(encoding="utf-8"))
        # Check if Apr-May 2026 is already present
        has_hot = any(k.startswith("2026-04-") or k.startswith("2026-05-") for k in obs)
        if has_hot and len(obs) > 1200:
            return obs

    import time
    chunks = [
        (datetime(2026, 4, 1, tzinfo=timezone.utc), datetime(2026, 5, 1, tzinfo=timezone.utc)),
        (datetime(2026, 5, 1, 3, tzinfo=timezone.utc), datetime(2026, 5, 31, 21, tzinfo=timezone.utc)),
    ]
    if not obs:
        cur = datetime(2026, 6, 1, tzinfo=timezone.utc)
        while cur <= END_DATE:
            nxt = min(END_DATE, cur + timedelta(days=25))
            chunks.append((cur, nxt))
            cur = nxt + timedelta(hours=3)

    with httpx.Client(timeout=45.0) as client:
        for i, (cur, nxt) in enumerate(chunks):
            if i > 0:
                time.sleep(21)
            for attempt in range(3):
                try:
                    r = client.get(
                        "https://www.ogimet.com/cgi-bin/getsynop",
                        params={
                            "block": STATION_ID,
                            "begin": cur.strftime("%Y%m%d%H%M"),
                            "end": nxt.strftime("%Y%m%d%H%M"),
                        },
                    )
                    if r.status_code == 501:
                        time.sleep(22)
                        continue
                    r.raise_for_status()
                    for line in r.text.splitlines():
                        parsed = parse_synop_line(line)
                        if parsed:
                            obs[parsed[0]] = parsed[1]
                    break
                except Exception as exc:
                    if attempt == 2:
                        print(f"Warning: SYNOP chunk {cur.date()}..{nxt.date()} failed: {exc}")

    SYNOP_CACHE.write_text(json.dumps(obs), encoding="utf-8")
    return obs


def _fetch_one_run(client: httpx.Client, run_dt: datetime) -> tuple[str, dict | None]:
    run_str = run_dt.strftime("%Y-%m-%dT%H:%M")
    try:
        r = client.get(
            "https://single-runs-api.open-meteo.com/v1/forecast",
            params={
                "latitude": STATION_LAT,
                "longitude": STATION_LON,
                "run": run_str,
                "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m",
                "models": ",".join(MODELS),
                "forecast_days": 2,
                "wind_speed_unit": "ms",
            },
            timeout=20.0,
        )
        if r.status_code != 200:
            return run_dt.isoformat(), None
        return run_dt.isoformat(), r.json().get("hourly")
    except Exception:
        return run_dt.isoformat(), None


def fetch_single_runs(force: bool = False) -> dict[str, dict]:
    runs: dict[str, dict] = {}
    if RUNS_CACHE.exists() and not force:
        runs = json.loads(RUNS_CACHE.read_text(encoding="utf-8"))

    run_times: list[datetime] = []
    cur = START_DATE.replace(hour=0, minute=0)
    while cur <= END_DATE:
        for h in (0, 12):
            rt = cur + timedelta(hours=h)
            if rt.isoformat() not in runs:
                run_times.append(rt)
        cur += timedelta(days=2)

    if not run_times:
        return runs

    with httpx.Client(timeout=20.0) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_fetch_one_run, client, rt) for rt in run_times]
            for fut in as_completed(futs):
                k, v = fut.result()
                if v:
                    runs[k] = v

    RUNS_CACHE.write_text(json.dumps(runs), encoding="utf-8")
    return runs


def _score_subset(records: list[dict], var: str) -> dict:
    out: dict[str, dict] = {}
    for h in HORIZONS_H:
        sub = [r for r in records if r["horizon_h"] == h and r["obs"].get(var) is not None]
        h_key = f"+{h}h"
        out[h_key] = {}
        for name in MODELS + ["persistence", "climatology"]:
            yt, yp = [], []
            for r in sub:
                pred = r["preds"].get(name, {}).get(var)
                if pred is not None:
                    yt.append(r["obs"][var])
                    yp.append(pred)
            out[h_key][name] = {
                "n": len(yt),
                "mae": round(mae(yt, yp), 3) if yt else None,
                "rmse": round(rmse(yt, yp), 3) if yt else None,
                "bias": round(bias(yt, yp), 3) if yt else None,
            }
    return out


def main() -> None:
    print("Fetching/loading SYNOP observations for WMO 43063...")
    obs = fetch_synop_obs()
    print(f"Loaded {len(obs)} valid SYNOP reports.")

    print("Fetching/loading Open-Meteo Single Runs...")
    runs = fetch_single_runs()
    print(f"Loaded {len(runs)} model runs.")

    # Index runs by parsed datetime sorted ascending
    sorted_runs: list[tuple[datetime, dict]] = []
    for k, hdata in runs.items():
        rt = datetime.fromisoformat(k)
        # Map valid_time_iso -> index
        t_idx = {datetime.fromisoformat(t).replace(tzinfo=timezone.utc).isoformat(): i
                 for i, t in enumerate(hdata.get("time", []))}
        sorted_runs.append((rt, {"hourly": hdata, "t_idx": t_idx}))
    sorted_runs.sort(key=lambda x: x[0])

    sorted_obs_times = sorted(datetime.fromisoformat(k) for k in obs.keys())
    expected_slots = int((END_DATE - START_DATE).total_seconds() // (3 * 3600)) + 1
    missing_slots = max(0, expected_slots - len(obs))

    records: list[dict] = []
    for t_valid in sorted_obs_times:
        v_iso = t_valid.isoformat()
        ob = obs[v_iso]
        t_ist = t_valid.astimezone(TZ)
        tmax, tmin, rh_clim = PUNE_CLIMATE[t_ist.month]
        s_diurnal = _diurnal(t_ist.hour + t_ist.minute / 60.0)
        clim_air = tmin + (tmax - tmin) * s_diurnal
        clim_rh = rh_clim + 30.0 * (1.0 - s_diurnal)

        for h in HORIZONS_H:
            t_issue = t_valid - timedelta(hours=h)
            # Latest run published by t_issue (respecting PUB_DELAY_H)
            cutoff = t_issue - timedelta(hours=PUB_DELAY_H)
            chosen = None
            for rt, rdata in reversed(sorted_runs):
                if rt <= cutoff and v_iso in rdata["t_idx"]:
                    chosen = rdata
                    break
            if chosen is None:
                continue

            vi = chosen["t_idx"][v_iso]
            hourly = chosen["hourly"]
            preds: dict[str, dict] = {}
            for m in MODELS:
                t_arr = hourly.get(f"temperature_2m_{m}")
                rh_arr = hourly.get(f"relative_humidity_2m_{m}")
                w_arr = hourly.get(f"wind_speed_10m_{m}")
                preds[m] = {
                    "air_c": t_arr[vi] if t_arr and vi < len(t_arr) else None,
                    "rh": rh_arr[vi] if rh_arr and vi < len(rh_arr) else None,
                    "wind_ms": w_arr[vi] if w_arr and vi < len(w_arr) else None,
                }

            # Persistence: latest station obs at or before t_issue (within 6h)
            pers_ob = None
            for dt_back in range(0, 7):
                cand = (t_issue - timedelta(hours=dt_back)).replace(minute=0, second=0, microsecond=0).isoformat()
                if cand in obs:
                    pers_ob = obs[cand]
                    break
            preds["persistence"] = pers_ob or {}
            preds["climatology"] = {"air_c": clim_air, "rh": clim_rh, "wind_ms": 2.5}

            records.append({
                "valid_utc": v_iso,
                "month": t_ist.month,
                "horizon_h": h,
                "obs": ob,
                "preds": preds,
            })

    records.sort(key=lambda r: r["valid_utc"])
    unique_times = sorted({r["valid_utc"] for r in records})
    split_idx = int(len(unique_times) * 0.7)
    split_ts = unique_times[split_idx] if unique_times else ""

    hot_records = [r for r in records if r["month"] in (4, 5)]
    heldout_records = [r for r in records if r["valid_utc"] >= split_ts]

    def _mean_air_mae(recs: list[dict]) -> dict[str, float | None]:
        sc = _score_subset(recs, "air_c")
        res = {}
        for m in MODELS:
            vals = [sc[f"+{h}h"][m]["mae"] for h in HORIZONS_H if sc[f"+{h}h"][m]["mae"] is not None]
            res[m] = round(float(np.mean(vals)), 3) if vals else None
        return res

    heldout_air_mae = _mean_air_mae(heldout_records)
    hot_air_mae = _mean_air_mae(hot_records)
    overall_air_mae = _mean_air_mae(records)

    valid_models = {m: v for m, v in heldout_air_mae.items() if v is not None}
    winner = min(valid_models, key=lambda m: valid_models[m]) if valid_models else None

    result = {
        "station": {
            "id": STATION_ID,
            "name": STATION_NAME,
            "lat": STATION_LAT,
            "lon": STATION_LON,
            "distance_from_zone_center_km": STATION_DIST_KM,
            "source": "Ogimet SYNOP archive (real station reports, no model-filled values)",
            "expected_3h_slots": expected_slots,
            "observed_3h_slots": len(obs),
            "missing_3h_slots": missing_slots,
        },
        "period_utc": [START_DATE.date().isoformat(), END_DATE.date().isoformat()],
        "publication_delay_h": PUB_DELAY_H,
        "heldout_split_utc": split_ts,
        "n_eval_records": len(records),
        "n_hot_months_records": len(hot_records),
        "n_heldout_records": len(heldout_records),
        "winner_heldout_air_c": winner,
        "mean_air_c_mae_overall": overall_air_mae,
        "mean_air_c_mae_hot_apr_may": hot_air_mae,
        "mean_air_c_mae_heldout_30pct": heldout_air_mae,
        "overall": {v: _score_subset(records, v) for v in ("air_c", "rh", "wind_ms")},
        "hot_apr_may": {v: _score_subset(hot_records, v) for v in ("air_c", "rh", "wind_ms")},
        "heldout_30pct": {v: _score_subset(heldout_records, v) for v in ("air_c", "rh", "wind_ms")},
    }
    OUT_PATH.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH}")
    print("Mean air_c MAE (overall):", overall_air_mae)
    print("Mean air_c MAE (Apr-May hot):", hot_air_mae)
    print("Mean air_c MAE (held-out 30%):", heldout_air_mae)
    print("Winner (held-out 30%):", winner)


if __name__ == "__main__":
    main()
