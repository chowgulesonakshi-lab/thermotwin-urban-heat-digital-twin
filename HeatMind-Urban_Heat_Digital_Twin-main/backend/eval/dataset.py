"""Strict, causal station-observation + Open-Meteo Single Runs dataset for ThermoTwin v2 eval.

- Station actuals: raw 3-hourly SYNOP AAXX reports from IMD Poona / Shivajinagar
  (WMO 43063, 18.5333 N, 73.8500 E, 555 m, ~7.32 km from zone center) via Ogimet.
  No model-filled or interpolated values. RH derived from T and Td (Magnus-Tetens).
- VAPO (Pune Airport) audited across IEM ASOS (1 row Apr-Dec 2026), Ogimet 43064
  (0 rows), NOAA GHCNh (9 rows), Meteostat model=False (1 row) -> unusable.
- Forecasts: Open-Meteo Single Runs API (00Z & 12Z runs, 2026-04-02..2026-12-23)
  at zone CENTER (18.4680, 73.8410) for:
    ecmwf_ifs025, gfs_seamless, icon_seamless (== icon_global in config.py),
    ecmwf_ifs (== Open-Meteo best_match default for Pune).
- Strict zero-look-ahead publication delays:
    ecmwf_ifs025 / ecmwf_ifs: 6.5 h, gfs_seamless: 4.5 h, icon_seamless: 4.0 h.

Usage:
  python -m eval.dataset
"""
from __future__ import annotations

import bisect
import collections
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from eval.common import RESULTS_DIR  # noqa: E402

STATION_ID = "43063"
STATION_NAME = "IMD Poona / Shivajinagar"
STATION_LAT = 18.5333
STATION_LON = 73.8500
STATION_ELEV_M = 555

V1_SYNOP_CACHE = BACKEND_DIR / "eval" / "results_v1" / "pune_synop_43063_2026.json"
OBS_CACHE = RESULTS_DIR / "station_obs_43063.json"
COVERAGE_OUT = RESULTS_DIR / "station_coverage.json"
RUNS_CACHE = RESULTS_DIR / "single_runs_2026.json"

OBS_START = datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc)
OBS_END = datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)
# Verified via real API probe: 2026-04-01 returns 400; 2026-04-02 returns 200.
RUN_START = datetime(2026, 4, 2, 0, 0, tzinfo=timezone.utc)
RUN_END = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)

MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless", "ecmwf_ifs"]
MODEL_LABELS = {
    "ecmwf_ifs025": "ecmwf_ifs025",
    "gfs_seamless": "gfs_seamless",
    "icon_seamless": "icon_seamless (== icon_global)",
    "ecmwf_ifs": "ecmwf_ifs (== Open-Meteo best_match default)",
}
# Conservative dissemination delays (hours after UTC cycle init) before a run is treated as published.
PUB_DELAY_H: dict[str, float] = {
    "ecmwf_ifs025": 6.5,
    "ecmwf_ifs": 6.5,
    "gfs_seamless": 4.5,
    "icon_seamless": 4.0,
}

HORIZONS_MIN = [30, 60, 120, 180]
MAX_MATCH_MIN = 20.0
MAX_PERSISTENCE_AGE_H = 6.0

SEASON_ORDER = ["apr_may", "jun_sep", "oct_dec", "overall"]
SEASON_LABEL = {
    "apr_may": "Apr–May 2026 (hot/pre-monsoon)",
    "jun_sep": "Jun–Sep 2026 (monsoon)",
    "oct_dec": "Oct–Dec 2026 (post-monsoon/cool)",
    "overall": "Overall (Apr–Dec 2026)",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


STATION_DIST_KM = round(haversine_km(CENTER[0], CENTER[1], STATION_LAT, STATION_LON), 2)


def season_of(dt_ist: datetime) -> str:
    m = dt_ist.month
    if m in (4, 5):
        return "apr_may"
    if m in (6, 7, 8, 9):
        return "jun_sep"
    return "oct_dec"


def rh_from_t_td(t_c: float, td_c: float) -> float:
    """Magnus-Tetens relative humidity (%) from dry-bulb T and dewpoint Td in Celsius."""
    es = math.exp((17.625 * t_c) / (243.04 + t_c))
    e = math.exp((17.625 * td_c) / (243.04 + td_c))
    return max(1.0, min(100.0, 100.0 * (e / es)))


def parse_synop_line(line: str) -> tuple[str, dict] | None:
    """Parse one raw Ogimet SYNOP CSV line into (iso_utc, {air_c, td_c, rh, wind_ms, cloud_pct})."""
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

    wind_ms: float | None = None
    cloud_pct: float | None = None
    if len(body) >= 2 and len(body[1]) == 5:
        n_ch = body[1][0]
        if n_ch.isdigit() and 0 <= int(n_ch) <= 8:
            cloud_pct = round(int(n_ch) * 12.5, 1)
        if body[1][3:5].isdigit():
            ff = int(body[1][3:5])
            if ff < 99:
                wind_ms = round(ff * 0.514444 if iw in ("3", "4") else float(ff), 2)

    air_c: float | None = None
    td_c: float | None = None
    sec1 = []
    for tok in body[2:]:
        if tok in ("333", "444", "555"):
            break
        sec1.append(tok)

    for tok in sec1:
        if len(tok) == 5 and tok.isdigit():
            if tok.startswith("1") and air_c is None and tok[1] in ("0", "1"):
                sign = -1.0 if tok[1] == "1" else 1.0
                air_c = round(sign * int(tok[2:5]) / 10.0, 2)
            elif tok.startswith("2") and td_c is None and tok[1] in ("0", "1"):
                sign = -1.0 if tok[1] == "1" else 1.0
                td_c = round(sign * int(tok[2:5]) / 10.0, 2)

    if air_c is None:
        return None
    rh = round(rh_from_t_td(air_c, td_c), 1) if td_c is not None else None
    ts = datetime(int(y), int(m), int(d), int(hh), int(mm), tzinfo=timezone.utc)
    return ts.isoformat(), {
        "air_c": air_c,
        "td_c": td_c,
        "rh": rh,
        "wind_ms": wind_ms,
        "cloud_pct": cloud_pct,
    }


def _expected_months_coverage(obs: dict[str, dict]) -> dict:
    # Expected 3-hourly slots per month in [OBS_START, OBS_END]
    exp_month: collections.Counter[str] = collections.Counter()
    exp_hour: collections.Counter[int] = collections.Counter()
    cur = OBS_START
    while cur <= OBS_END:
        dt_ist = cur.astimezone(TZ)
        exp_month[dt_ist.strftime("%Y-%m")] += 1
        exp_hour[dt_ist.hour] += 1
        cur += timedelta(hours=3)

    got_month: collections.Counter[str] = collections.Counter()
    got_rh_month: collections.Counter[str] = collections.Counter()
    got_hour: collections.Counter[int] = collections.Counter()
    for iso_utc, row in obs.items():
        dt_ist = datetime.fromisoformat(iso_utc).astimezone(TZ)
        mk = dt_ist.strftime("%Y-%m")
        got_month[mk] += 1
        if row.get("rh") is not None:
            got_rh_month[mk] += 1
        got_hour[dt_ist.hour] += 1

    by_month = {}
    for mk in sorted(exp_month):
        e = exp_month[mk]
        g = got_month[mk]
        by_month[mk] = {
            "expected": e,
            "observed_air_c": g,
            "observed_rh": got_rh_month[mk],
            "missing_air_c": e - g,
            "coverage_pct": round(100.0 * g / e, 1) if e else 0.0,
        }

    by_hour_ist = {}
    for hr in sorted(exp_hour):
        e = exp_hour[hr]
        g = got_hour[hr]
        by_hour_ist[f"{hr:02d}:30 IST"] = {
            "expected": e,
            "observed": g,
            "missing": e - g,
            "coverage_pct": round(100.0 * g / e, 1) if e else 0.0,
        }

    total_exp = sum(exp_month.values())
    total_got = sum(got_month.values())
    return {
        "station": {
            "id": STATION_ID,
            "name": STATION_NAME,
            "lat": STATION_LAT,
            "lon": STATION_LON,
            "elevation_m": STATION_ELEV_M,
            "distance_from_zone_center_km": STATION_DIST_KM,
            "source": "Ogimet SYNOP AAXX archive (raw station reports, no model-filled or interpolated values)",
            "rh_method": "Derived from dry-bulb T (1snTTT) and dewpoint Td (2snTdTdTd) via Magnus-Tetens",
        },
        "vapo_audit": {
            "icao": "VAPO",
            "name": "Pune Airport / Lohogaon Aerodrome",
            "lat": 18.5821,
            "lon": 73.9197,
            "elevation_m": 591.9,
            "distance_from_zone_center_km": round(haversine_km(CENTER[0], CENTER[1], 18.5821, 73.9197), 2),
            "iem_asos_2026_04_01_to_12_24_rows": 1,
            "iem_asos_2025_04_01_to_04_10_rows": 0,
            "ogimet_synop_43064_2026_04_01_to_04_05_rows": 0,
            "noaa_ghcnh_2026_rows": 9,
            "meteostat_model_false_2026_rows": 1,
            "status": "unusable_sparse_public_archive",
        },
        "period_utc": [OBS_START.isoformat(), OBS_END.isoformat()],
        "total_expected_3h_slots": total_exp,
        "total_observed_air_c": total_got,
        "total_missing_air_c": total_exp - total_got,
        "overall_coverage_pct": round(100.0 * total_got / total_exp, 1) if total_exp else 0.0,
        "by_month": by_month,
        "by_hour_ist": by_hour_ist,
    }


def fetch_station_obs(force: bool = False) -> dict[str, dict]:
    obs: dict[str, dict] = {}
    if OBS_CACHE.exists() and not force:
        obs = json.loads(OBS_CACHE.read_text(encoding="utf-8"))
        # If Jun-Jul already substantially covered, return cached.
        jun_n = sum(1 for k in obs if k.startswith("2026-06-"))
        jul_n = sum(1 for k in obs if k.startswith("2026-07-"))
        if jun_n >= 150 and jul_n >= 150:
            COVERAGE_OUT.write_text(json.dumps(_expected_months_coverage(obs), indent=2), encoding="utf-8")
            return obs
    elif V1_SYNOP_CACHE.exists() and not force:
        obs = json.loads(V1_SYNOP_CACHE.read_text(encoding="utf-8"))

    # Fetch missing windows from Ogimet respecting its 20s rate limit.
    windows = [
        (datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc), datetime(2026, 6, 30, 21, 0, tzinfo=timezone.utc)),
        (datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc), datetime(2026, 7, 31, 21, 0, tzinfo=timezone.utc)),
        (datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc), datetime(2026, 8, 22, 21, 0, tzinfo=timezone.utc)),
        (datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc), datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)),
    ]
    if force or not obs:
        windows = []
        cur = OBS_START
        while cur <= OBS_END:
            nxt = min(OBS_END, cur + timedelta(days=30))
            windows.append((cur, nxt))
            cur = nxt + timedelta(hours=3)

    with httpx.Client(timeout=45.0) as client:
        for i, (w0, w1) in enumerate(windows):
            if i > 0:
                time.sleep(22)
            for attempt in range(4):
                try:
                    r = client.get(
                        "https://www.ogimet.com/cgi-bin/getsynop",
                        params={
                            "block": STATION_ID,
                            "begin": w0.strftime("%Y%m%d%H%M"),
                            "end": w1.strftime("%Y%m%d%H%M"),
                        },
                    )
                    if r.status_code == 501:
                        time.sleep(23)
                        continue
                    r.raise_for_status()
                    added = 0
                    for line in r.text.splitlines():
                        parsed = parse_synop_line(line)
                        if parsed:
                            obs[parsed[0]] = parsed[1]
                            added += 1
                    print(f"  SYNOP {w0.date()}..{w1.date()}: parsed {added} reports (total={len(obs)})", flush=True)
                    break
                except Exception as exc:
                    print(f"  SYNOP attempt {attempt+1} failed for {w0.date()}..{w1.date()}: {exc}", flush=True)
                    time.sleep(22)

    obs = dict(sorted(obs.items()))
    OBS_CACHE.write_text(json.dumps(obs), encoding="utf-8")
    COVERAGE_OUT.write_text(json.dumps(_expected_months_coverage(obs), indent=2), encoding="utf-8")
    return obs


def _fetch_one_run(client: httpx.Client, run_dt: datetime) -> tuple[str, dict | None, int]:
    run_str = run_dt.strftime("%Y-%m-%dT%H:%M")
    last_code = 0
    for attempt in range(3):
        try:
            r = client.get(
                "https://single-runs-api.open-meteo.com/v1/forecast",
                params={
                    "latitude": CENTER[0],
                    "longitude": CENTER[1],
                    "run": run_str,
                    "hourly": "temperature_2m,relative_humidity_2m,cloud_cover,wind_speed_10m,shortwave_radiation",
                    "models": ",".join(MODELS),
                    "forecast_days": 2,
                    "timezone": "GMT",
                    "wind_speed_unit": "ms",
                },
                timeout=20.0,
            )
            last_code = r.status_code
            if r.status_code == 429:
                time.sleep(3.0 * (attempt + 1))
                continue
            if r.status_code != 200:
                return run_dt.isoformat(), None, last_code
            return run_dt.isoformat(), r.json().get("hourly"), 200
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return run_dt.isoformat(), None, last_code


def fetch_single_runs(force: bool = False) -> dict[str, dict]:
    runs: dict[str, dict] = {}
    if RUNS_CACHE.exists() and not force:
        runs = json.loads(RUNS_CACHE.read_text(encoding="utf-8"))
        # 530/532 cached (the remaining 2 dates returned HTTP 400 on Single Runs API)
        if len(runs) >= 528:
            return runs

    run_times: list[datetime] = []
    cur = RUN_START
    while cur <= RUN_END:
        for hr in (0, 12):
            rt = cur.replace(hour=hr, minute=0, second=0, microsecond=0)
            if rt <= RUN_END and rt.isoformat() not in runs:
                run_times.append(rt)
        cur += timedelta(days=1)

    if not run_times:
        return runs

    print(f"Fetching {len(run_times)} Open-Meteo Single Runs ({RUN_START.date()}..{RUN_END.date()})...", flush=True)
    done = 0
    ok = 0
    codes: collections.Counter[int] = collections.Counter()
    with httpx.Client(timeout=20.0) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_fetch_one_run, client, rt) for rt in run_times]
            for fut in as_completed(futs):
                k, v, code = fut.result()
                done += 1
                codes[code] += 1
                if v:
                    runs[k] = v
                    ok += 1
                if done % 50 == 0 or done == len(run_times):
                    print(f"  Single Runs: {done}/{len(run_times)} (ok={ok}, codes={dict(codes)})", flush=True)
                    RUNS_CACHE.write_text(json.dumps(dict(sorted(runs.items()))), encoding="utf-8")

    runs = dict(sorted(runs.items()))
    RUNS_CACHE.write_text(json.dumps(runs), encoding="utf-8")
    return runs


class ObsIndex:
    """Fast UTC-indexed lookup for raw station observations (no interpolation, strict <=20m)."""

    def __init__(self, obs: dict[str, dict]) -> None:
        items = sorted((datetime.fromisoformat(k).astimezone(timezone.utc), v) for k, v in obs.items())
        self.times: list[datetime] = [t for t, _ in items]
        self.rows: list[dict] = [v for _, v in items]

    def match_within(self, target_utc: datetime, max_min: float = MAX_MATCH_MIN) -> tuple[datetime, dict, float] | None:
        """Return (obs_dt_utc, row, abs_offset_min) if a raw report is within max_min, else None."""
        i = bisect.bisect_left(self.times, target_utc)
        best = None
        for j in (i - 1, i):
            if 0 <= j < len(self.times):
                diff_m = abs((self.times[j] - target_utc).total_seconds()) / 60.0
                if diff_m <= max_min and (best is None or diff_m < best[2]):
                    best = (self.times[j], self.rows[j], diff_m)
        return best

    def latest_at_or_before(self, cutoff_utc: datetime, max_age_h: float = MAX_PERSISTENCE_AGE_H) -> tuple[datetime, dict] | None:
        """Persistence helper: latest raw observation strictly <= cutoff_utc and within max_age_h."""
        i = bisect.bisect_right(self.times, cutoff_utc) - 1
        if i < 0:
            return None
        age_h = (cutoff_utc - self.times[i]).total_seconds() / 3600.0
        if age_h > max_age_h:
            return None
        return self.times[i], self.rows[i]


class SingleRunsIndex:
    """Indexed Open-Meteo Single Runs with strict zero-look-ahead publication-delay gating."""

    def __init__(self, runs: dict[str, dict]) -> None:
        self.run_dts: list[datetime] = []
        self.run_data: list[dict] = []
        for k in sorted(runs):
            dt = datetime.fromisoformat(k).astimezone(timezone.utc)
            h = runs[k]
            t_list = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in h.get("time", [])]
            self.run_dts.append(dt)
            self.run_data.append({"times": t_list, "hourly": h})

    def get_published_forecast(
        self,
        model: str,
        t_issue_utc: datetime,
        t_valid_utc: datetime,
    ) -> dict | None:
        """Return latest forecast from a run published at or before t_issue_utc.

        Guarantees: run_dt + PUB_DELAY_H[model] <= t_issue_utc.
        Interpolates linearly between adjacent hourly points if t_valid_utc is off-hour
        (sets interpolated_from_hourly=True).
        """
        delay_h = PUB_DELAY_H[model]
        max_run_dt = t_issue_utc - timedelta(hours=delay_h)
        idx = bisect.bisect_right(self.run_dts, max_run_dt) - 1
        while idx >= 0:
            rdt = self.run_dts[idx]
            rdata = self.run_data[idx]
            times = rdata["times"]
            if times and times[0] <= t_valid_utc <= times[-1]:
                dt_h = (t_valid_utc - times[0]).total_seconds() / 3600.0
                i0 = int(math.floor(dt_h))
                frac = dt_h - i0
                hourly = rdata["hourly"]

                def _val(var_prefix: str) -> float | None:
                    arr = hourly.get(f"{var_prefix}_{model}")
                    if not arr or i0 >= len(arr):
                        return None
                    if frac < 1e-6:
                        v = arr[i0]
                        return float(v) if v is not None else None
                    if i0 + 1 >= len(arr) or arr[i0] is None or arr[i0 + 1] is None:
                        return None
                    return float(arr[i0]) + (float(arr[i0 + 1]) - float(arr[i0])) * frac

                air_c = _val("temperature_2m")
                if air_c is not None:
                    return {
                        "model": model,
                        "run_utc": rdt,
                        "published_utc": rdt + timedelta(hours=delay_h),
                        "lead_h": round((t_valid_utc - rdt).total_seconds() / 3600.0, 2),
                        "interpolated_from_hourly": bool(frac >= 1e-6),
                        "air_c": air_c,
                        "rh": _val("relative_humidity_2m"),
                        "cloud_pct": _val("cloud_cover"),
                        "wind_ms": _val("wind_speed_10m"),
                        "shortwave_wm2": _val("shortwave_radiation"),
                    }
            # Fall back to older run only if missing values for t_valid_utc (still strictly published)
            if (max_run_dt - rdt).total_seconds() > 36 * 3600:
                break
            idx -= 1
        return None


def main() -> None:
    print("Step 1/2: Fetching/loading raw WMO 43063 SYNOP observations...")
    obs = fetch_station_obs()
    cov = json.loads(COVERAGE_OUT.read_text(encoding="utf-8"))
    print(f"Station {STATION_ID} ({STATION_DIST_KM} km): {cov['total_observed_air_c']}/{cov['total_expected_3h_slots']} ({cov['overall_coverage_pct']}%)")
    print("Monthly:", {k: f"{v['observed_air_c']}/{v['expected']}" for k, v in cov["by_month"].items()})

    print("Step 2/2: Fetching/loading Open-Meteo Single Runs...")
    runs = fetch_single_runs()
    print(f"Total cached runs: {len(runs)}")


if __name__ == "__main__":
    main()
