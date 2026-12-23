"""Task 0: Hourly prospective prediction logger for ThermoTwin.

Logs live forward predictions at +30, +60, +120, +180 min horizons to
eval/results/prospective.sqlite3 and eval/results/prospective_predictions.csv.

Usage:
  python -m eval.logger --once            # single run (cron / Task Scheduler)
  python -m eval.logger                   # continuous hourly loop
  python -m eval.logger --interval 3600   # custom interval in seconds
"""
from __future__ import annotations

import argparse
import csv
import logging
import sqlite3
import sys
import time
from datetime import timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.heat_twin_service import get_twin  # noqa: E402
from app.services.weather import base_time, weather_service  # noqa: E402
from eval.common import RESULTS_DIR, now_ist  # noqa: E402

DB_PATH = RESULTS_DIR / "prospective.sqlite3"
CSV_PATH = RESULTS_DIR / "prospective_predictions.csv"
HORIZONS_MIN = (30, 60, 120, 180)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("eval.logger")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_time_ist TEXT NOT NULL,
    valid_time_ist TEXT NOT NULL,
    horizon_min INTEGER NOT NULL,
    air_c REAL,
    rh REAL,
    cloud REAL,
    wind REAL,
    shortwave REAL,
    city_level_feels_c REAL,
    street_mean_c REAL,
    street_max_c REAL,
    pct_shaded REAL,
    pct_above_high REAL,
    weather_source TEXT,
    stale INTEGER,
    error TEXT,
    actual_air_c REAL,
    actual_rh REAL,
    actual_cloud REAL,
    actual_wind REAL,
    actual_shortwave REAL,
    actual_city_feels_c REAL,
    actual_source TEXT,
    filled_at_ist TEXT,
    UNIQUE(issue_time_ist, horizon_min)
);
"""


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(SCHEMA_SQL)
    conn.commit()
    return conn


def export_csv(conn: sqlite3.Connection, csv_path: Path = CSV_PATH) -> None:
    cur = conn.execute(
        """SELECT issue_time_ist, valid_time_ist, horizon_min,
                  air_c, rh, cloud, wind, shortwave,
                  city_level_feels_c, street_mean_c, street_max_c,
                  pct_shaded, pct_above_high, weather_source, stale, error,
                  actual_air_c, actual_rh, actual_cloud, actual_wind,
                  actual_shortwave, actual_city_feels_c, actual_source, filled_at_ist
           FROM predictions
           ORDER BY issue_time_ist, horizon_min"""
    )
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        writer.writerows(rows)


def log_once(db_path: Path = DB_PATH, csv_path: Path = CSV_PATH) -> int:
    """Run one forecast cycle and store rows for +30, +60, +120, +180 min."""
    conn = init_db(db_path)
    twin = get_twin()
    # Force a fresh weather fetch attempt at each logging cycle
    weather_service._fetched = 0.0
    issue = base_time("live")
    issue_iso = issue.isoformat()
    logged = 0

    for h in HORIZONS_MIN:
        valid = issue + timedelta(minutes=h)
        valid_iso = valid.isoformat()
        try:
            f = twin._compute(valid, "live", 0.0)
            w = f.weather
            err = weather_service.last_error
            row = (
                issue_iso,
                valid_iso,
                h,
                round(float(w.air_c), 3),
                round(float(w.rh), 3),
                round(float(w.cloud), 3),
                round(float(w.wind_ms), 3),
                round(float(w.swr_wm2), 3) if w.swr_wm2 is not None else None,
                f.stats["city_level_feels_c"],
                f.stats["street_mean_c"],
                f.stats["street_max_c"],
                f.stats["pct_shaded"],
                f.stats["pct_above_high"],
                w.source,
                1 if w.stale else 0,
                err,
            )
        except Exception as exc:
            log.exception("Failed computing frame for horizon +%dm", h)
            row = (
                issue_iso,
                valid_iso,
                h,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                "error",
                1,
                str(exc)[:300],
            )
        conn.execute(
            """INSERT OR REPLACE INTO predictions (
                   issue_time_ist, valid_time_ist, horizon_min,
                   air_c, rh, cloud, wind, shortwave,
                   city_level_feels_c, street_mean_c, street_max_c,
                   pct_shaded, pct_above_high, weather_source, stale, error
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            row,
        )
        logged += 1

    conn.commit()
    export_csv(conn, csv_path)
    conn.close()
    log.info(
        "Logged %d horizons at issue=%s (weather_error=%s)",
        logged,
        issue_iso,
        weather_service.last_error,
    )
    return logged


def main() -> None:
    parser = argparse.ArgumentParser(description="ThermoTwin prospective prediction logger")
    parser.add_argument("--once", action="store_true", help="Log one cycle and exit")
    parser.add_argument("--interval", type=int, default=3600, help="Loop interval in seconds (default 3600)")
    args = parser.parse_args()

    if args.once:
        log_once()
        return

    log.info("Starting prospective logger loop (interval=%ds). Ctrl+C to stop.", args.interval)
    while True:
        start = time.monotonic()
        try:
            log_once()
        except Exception:
            log.exception("Unexpected error in logger cycle; continuing")
        elapsed = time.monotonic() - start
        sleep_s = max(1.0, args.interval - elapsed)
        log.info("Sleeping %.0fs until next cycle (now_ist=%s)...", sleep_s, now_ist().isoformat())
        time.sleep(sleep_s)


if __name__ == "__main__":
    main()
