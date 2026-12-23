"""Task 0: Backfill realized observations/analysis values into prospective.sqlite3.

Prefers Meteostat station observations for Pune if coverage exists for the
target timestamp; otherwise falls back to Open-Meteo realized/analysis values
(labelled 'open_meteo_analysis'). Computes actual_city_feels_c using the
repo's heat_index_c().

Usage:
  python -m eval.fill_actuals
"""
from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from app.services.heat_twin_service import heat_index_c  # noqa: E402
from eval.common import now_ist, parse_ist  # noqa: E402
from eval.logger import CSV_PATH, DB_PATH, export_csv, init_db  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("eval.fill_actuals")


def _try_meteostat(start_utc: datetime, end_utc: datetime) -> dict[datetime, dict] | None:
    """Try fetching hourly station observations near Pune from Meteostat."""
    try:
        import meteostat as ms  # type: ignore
    except ImportError:
        return None
    try:
        # Support both meteostat v1 (Stations/Hourly) and v2 if present
        if hasattr(ms, "Stations") and hasattr(ms, "Hourly"):
            stations = ms.Stations().nearby(CENTER[0], CENTER[1]).fetch(5)
            if stations.empty:
                return None
            s_naive = start_utc.replace(tzinfo=None)
            e_naive = end_utc.replace(tzinfo=None)
            for station_id in stations.index:
                df = ms.Hourly(str(station_id), s_naive, e_naive).fetch()
                if not df.empty and "temp" in df.columns and df["temp"].notna().any():
                    out: dict[datetime, dict] = {}
                    for ts, row in df.iterrows():
                        if row.get("temp") is None or str(row.get("temp")) == "nan":
                            continue
                        dt_utc = ts.to_pydatetime().replace(tzinfo=timezone.utc)
                        wspd = row.get("wspd")
                        wind_ms = float(wspd) / 3.6 if wspd is not None and str(wspd) != "nan" else None
                        rh = float(row["rhum"]) if row.get("rhum") is not None and str(row.get("rhum")) != "nan" else None
                        out[dt_utc] = {
                            "air_c": float(row["temp"]),
                            "rh": rh,
                            "cloud": None,
                            "wind": wind_ms,
                            "shortwave": None,
                            "source": f"meteostat_station_{station_id}",
                        }
                    if out:
                        return out
        elif hasattr(ms, "stations") and hasattr(ms, "hourly"):
            pt = ms.Point(CENTER[0], CENTER[1])
            st = ms.stations.nearby(pt, limit=5)
            ts_data = ms.hourly(st, start_utc.replace(tzinfo=None), end_utc.replace(tzinfo=None))
            df = ts_data.fetch()
            if df is not None and not df.empty and "temp" in df.columns:
                out = {}
                for idx, row in df.iterrows():
                    ts = idx[-1] if isinstance(idx, tuple) else idx
                    if row.get("temp") is None or str(row.get("temp")) == "nan":
                        continue
                    dt_utc = ts.to_pydatetime().replace(tzinfo=timezone.utc)
                    wspd = row.get("wspd")
                    wind_ms = float(wspd) / 3.6 if wspd is not None and str(wspd) != "nan" else None
                    rh = float(row["rhum"]) if row.get("rhum") is not None and str(row.get("rhum")) != "nan" else None
                    out[dt_utc] = {
                        "air_c": float(row["temp"]),
                        "rh": rh,
                        "cloud": None,
                        "wind": wind_ms,
                        "shortwave": None,
                        "source": "meteostat_station",
                    }
                if out:
                    return out
    except Exception as exc:
        log.warning("Meteostat lookup failed (%s); falling back to Open-Meteo analysis.", exc)
    return None


def _fetch_open_meteo_analysis(past_days: int = 7) -> list[tuple[datetime, dict]]:
    """Fetch Open-Meteo hourly realized/analysis series for recent days."""
    r = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": CENTER[0],
            "longitude": CENTER[1],
            "hourly": (
                "temperature_2m,relative_humidity_2m,cloud_cover,"
                "wind_speed_10m,shortwave_radiation"
            ),
            "timezone": "Asia/Kolkata",
            "past_days": past_days,
            "forecast_days": 1,
            "wind_speed_unit": "ms",
        },
        timeout=10.0,
    )
    r.raise_for_status()
    h = r.json()["hourly"]
    times = [datetime.fromisoformat(x).replace(tzinfo=TZ) for x in h["time"]]
    out: list[tuple[datetime, dict]] = []
    for i, t in enumerate(times):
        out.append(
            (
                t,
                {
                    "air_c": h["temperature_2m"][i],
                    "rh": h["relative_humidity_2m"][i],
                    "cloud": h["cloud_cover"][i],
                    "wind": h["wind_speed_10m"][i],
                    "shortwave": h["shortwave_radiation"][i] if h.get("shortwave_radiation") else None,
                    "source": "open_meteo_analysis",
                },
            )
        )
    return out


def _interp_series(series: list[tuple[datetime, dict]], target: datetime) -> dict | None:
    target = target.astimezone(TZ)
    for i in range(len(series) - 1):
        t0, d0 = series[i]
        t1, d1 = series[i + 1]
        if t0 <= target <= t1:
            span = (t1 - t0).total_seconds()
            f = (target - t0).total_seconds() / span if span > 0 else 0.0

            def lerp(k: str) -> float | None:
                v0, v1 = d0.get(k), d1.get(k)
                if v0 is None or v1 is None:
                    return None
                return float(v0) + (float(v1) - float(v0)) * f

            return {
                "air_c": lerp("air_c"),
                "rh": lerp("rh"),
                "cloud": lerp("cloud"),
                "wind": lerp("wind"),
                "shortwave": lerp("shortwave"),
                "source": d0["source"],
            }
    return None


def fill_actuals(db_path: Path = DB_PATH, csv_path: Path = CSV_PATH) -> int:
    conn = init_db(db_path)
    now = now_ist()
    pending = conn.execute(
        """SELECT id, valid_time_ist FROM predictions
           WHERE actual_air_c IS NULL"""
    ).fetchall()

    due = [(row_id, parse_ist(vt)) for row_id, vt in pending if parse_ist(vt) <= now]
    if not due:
        log.info("No matured predictions awaiting actuals (total pending=%d).", len(pending))
        conn.close()
        return 0

    min_t = min(vt for _, vt in due).astimezone(timezone.utc) - timedelta(hours=1)
    max_t = max(vt for _, vt in due).astimezone(timezone.utc) + timedelta(hours=1)

    ms_data = _try_meteostat(min_t, max_t)
    om_series = _fetch_open_meteo_analysis(past_days=7)

    updated = 0
    for row_id, vt in due:
        obs = None
        if ms_data:
            # Nearest hour in Meteostat if within 30 min and has both T and RH
            vt_utc = vt.astimezone(timezone.utc)
            nearest = min(ms_data.keys(), key=lambda k: abs((k - vt_utc).total_seconds()))
            if abs((nearest - vt_utc).total_seconds()) <= 1800 and ms_data[nearest]["rh"] is not None:
                obs = ms_data[nearest]
        if obs is None:
            obs = _interp_series(om_series, vt)
        if obs is None or obs["air_c"] is None or obs["rh"] is None:
            continue

        feels = float(heat_index_c(obs["air_c"], obs["rh"]))
        conn.execute(
            """UPDATE predictions
               SET actual_air_c = ?, actual_rh = ?, actual_cloud = ?,
                   actual_wind = ?, actual_shortwave = ?,
                   actual_city_feels_c = ?, actual_source = ?, filled_at_ist = ?
               WHERE id = ?""",
            (
                round(obs["air_c"], 3),
                round(obs["rh"], 3),
                round(obs["cloud"], 3) if obs["cloud"] is not None else None,
                round(obs["wind"], 3) if obs["wind"] is not None else None,
                round(obs["shortwave"], 3) if obs["shortwave"] is not None else None,
                round(feels, 3),
                obs["source"],
                now.isoformat(),
                row_id,
            ),
        )
        updated += 1

    conn.commit()
    export_csv(conn, csv_path)
    conn.close()
    log.info("Filled actuals for %d/%d matured predictions.", updated, len(due))
    return updated


def main() -> None:
    fill_actuals()


if __name__ == "__main__":
    main()
