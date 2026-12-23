"""Task 2.1: Verify app/services/solar.py against pvlib for ~1,000 timestamps over 2026.

Usage:
  python -m eval.check_solar
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pvlib

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from app.services.solar import solar_position  # noqa: E402
from eval.common import RESULTS_DIR  # noqa: E402


def _ang_diff_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Smallest signed angular difference a - b in [-180, 180] degrees."""
    return (a - b + 180.0) % 360.0 - 180.0


def run_check(n_samples: int = 1000) -> dict:
    lat, lon = CENTER
    start = datetime(2026, 1, 1, 0, 0, tzinfo=TZ)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=TZ)
    total_sec = (end - start).total_seconds()
    offsets = np.linspace(0, total_sec, n_samples)
    times_ist = [start + timedelta(seconds=float(s)) for s in offsets]

    # Add explicit timezone / day-boundary / year-boundary test cases
    boundary_times = [
        datetime(2026, 1, 1, 0, 5, tzinfo=TZ),    # UTC year boundary (2025-12-31 18:35 UTC)
        datetime(2026, 6, 21, 5, 30, tzinfo=TZ),   # 00:00 UTC on summer solstice
        datetime(2026, 12, 21, 0, 15, tzinfo=TZ),  # IST midnight, previous UTC day
        datetime(2026, 12, 21, 12, 30, tzinfo=TZ), # near solar noon
    ]

    all_times = times_ist + boundary_times
    pd_times = pd.DatetimeIndex(all_times)
    pv = pvlib.solarposition.get_solarposition(pd_times, lat, lon)

    app_elev = np.empty(len(all_times), dtype=float)
    app_az = np.empty(len(all_times), dtype=float)
    for i, t in enumerate(all_times):
        app_elev[i], app_az[i] = solar_position(t, lat, lon)

    pv_app_elev = pv["apparent_elevation"].to_numpy()
    pv_true_elev = pv["elevation"].to_numpy()
    pv_az = pv["azimuth"].to_numpy()

    elev_err_app = np.abs(app_elev - pv_app_elev)
    elev_err_true = np.abs(app_elev - pv_true_elev)
    # Azimuth is only meaningful when sun is above horizon (elev > 1 deg)
    day_mask = pv_app_elev > 1.0
    az_err = np.abs(_ang_diff_deg(app_az, pv_az))

    main_slice = slice(0, n_samples)
    day_main = day_mask[main_slice]

    csv_path = RESULTS_DIR / "solar_check.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time_ist", "time_utc", "app_elev", "pv_app_elev", "elev_err_deg", "app_az", "pv_az", "az_err_deg"])
        for i, t in enumerate(all_times):
            w.writerow([
                t.isoformat(),
                t.astimezone(timezone.utc).isoformat(),
                round(float(app_elev[i]), 4),
                round(float(pv_app_elev[i]), 4),
                round(float(elev_err_app[i]), 4),
                round(float(app_az[i]), 4),
                round(float(pv_az[i]), 4),
                round(float(az_err[i]), 4),
            ])

    boundary_results = []
    for j, t in enumerate(boundary_times):
        idx = n_samples + j
        boundary_results.append({
            "time_ist": t.isoformat(),
            "time_utc": t.astimezone(timezone.utc).isoformat(),
            "elev_err_deg": round(float(elev_err_app[idx]), 4),
            "az_err_deg": round(float(az_err[idx]), 4),
        })

    summary = {
        "check": "solar_position_vs_pvlib",
        "kind": "verification",
        "n_timestamps": n_samples,
        "lat": lat,
        "lon": lon,
        "elevation_vs_apparent_mean_err_deg": round(float(elev_err_app[main_slice].mean()), 4),
        "elevation_vs_apparent_max_err_deg": round(float(elev_err_app[main_slice].max()), 4),
        "elevation_vs_unrefracted_mean_err_deg": round(float(elev_err_true[main_slice].mean()), 4),
        "azimuth_daytime_n": int(day_main.sum()),
        "azimuth_daytime_mean_err_deg": round(float(az_err[main_slice][day_main].mean()), 4),
        "azimuth_daytime_max_err_deg": round(float(az_err[main_slice][day_main].max()), 4),
        "boundary_checks": boundary_results,
    }
    (RESULTS_DIR / "solar_check.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_check()
    print(json.dumps(res, indent=2))
