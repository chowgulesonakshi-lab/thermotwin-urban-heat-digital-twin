"""Ambient weather: Open-Meteo (live) or a calibrated Pune heatwave scenario (demo).

Weather is an *input* to the twin — one city-level number that the twin then
breaks apart street by street.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from ..config import CENTER, FORECAST_BIAS_CORRECTION, OPEN_METEO_MODELS, TZ

# Pune monthly climatology (IMD normals, approx): (Tmax, Tmin, RH afternoon %)
PUNE_CLIMATE = {1: (30, 12, 35), 2: (32, 13, 28), 3: (36, 17, 22), 4: (38, 21, 25), 5: (37, 23, 35),
                6: (32, 23, 65), 7: (28, 22, 78), 8: (28, 21, 78), 9: (30, 21, 70), 10: (31, 18, 55),
                11: (30, 15, 45), 12: (29, 12, 40)}


# Haurwitz clear-sky global horizontal irradiance, W/m2, from solar elevation. Used
# only to normalise a *measured* irradiance into the 0..1 clearness the twin already
# runs on, so swapping a modelled sky for a measured one changes no calibration.
def clear_sky_ghi(elev_deg: float) -> float:
    s = math.sin(math.radians(elev_deg))
    if s <= 0.01:
        return 0.0
    return 1098.0 * s * math.exp(-0.059 / s)


@dataclass
class Weather:
    air_c: float
    rh: float
    cloud: float  # 0-100 %
    wind_ms: float
    source: str  # demo_scenario | open_meteo | climatology_fallback
    # Measured shortwave, W/m2. None when the provider did not give one, which is the
    # signal to fall back to the cloud-cover model rather than to invent a number.
    swr_wm2: float | None = None
    direct_wm2: float | None = None
    apparent_c: float | None = None
    wind_dir_deg: float | None = None
    precip_mm: float = 0.0
    stale: bool = False
    age_seconds: int | None = None

    def clearness(self, elev_deg: float) -> tuple[float, str]:
        """Fraction of clear-sky irradiance actually arriving, and where it came from.

        Measured shortwave beats cloud cover as a driver: cloud fraction says nothing
        about optical depth, and Pune's pre-monsoon haze and aerosol routinely cut
        surface irradiance by a third under a sky a satellite calls clear. Below ~5
        degrees of elevation the ratio is numerically unstable and worth nothing, so
        the modelled sky takes over there.
        """
        ghi0 = clear_sky_ghi(elev_deg)
        if self.swr_wm2 is not None and elev_deg > 5.0 and ghi0 > 20.0:
            return max(0.0, min(1.0, self.swr_wm2 / ghi0)), "measured"
        return 1 - 0.75 * (self.cloud / 100) ** 3.4, "modelled_from_cloud"

    def as_dict(self) -> dict:
        d = {"air_c": round(self.air_c, 1), "rh": round(self.rh), "cloud_pct": round(self.cloud),
             "wind_ms": round(self.wind_ms, 1), "source": self.source, "stale": self.stale}
        if self.age_seconds is not None:
            d["age_seconds"] = self.age_seconds
        if self.swr_wm2 is not None:
            d["shortwave_wm2"] = round(self.swr_wm2)
        if self.direct_wm2 is not None:
            d["direct_wm2"] = round(self.direct_wm2)
        if self.apparent_c is not None:
            d["apparent_c"] = round(self.apparent_c, 1)
        if self.wind_dir_deg is not None:
            d["wind_dir_deg"] = round(self.wind_dir_deg)
        if self.precip_mm:
            d["precip_mm"] = round(self.precip_mm, 1)
        return d


def _diurnal(h: float) -> float:
    """0 at ~06:00, 1 at ~15:00 — asymmetric daily temperature curve."""
    if 6 <= h <= 15:
        return 0.5 - 0.5 * math.cos(math.pi * (h - 6) / 9)
    dh = (h - 15) % 24
    return 0.5 + 0.5 * math.cos(math.pi * dh / 15)


def base_time(scenario: str = "live") -> datetime:
    """The live 'now' (rounded to the minute). Every scenario uses the real current time."""
    now = datetime.now(TZ)
    return now.replace(second=0, microsecond=0)


# Station bias correction settings (matched to backend/eval/forecast_bias.py v3)
BIAS_STATION_ID = "43063"
BIAS_EMA_ALPHA = 0.3
BIAS_STALE_HOURS = 6.0
BIAS_MAX_AIR_C = 5.0
BIAS_MAX_RH_PCT = 25.0
BIAS_MAX_HOUR_DIST = 2


def rh_from_t_td(t_c: float, td_c: float) -> float:
    """Magnus-Tetens relative humidity (%) from dry-bulb T and dew point Td (°C)."""
    es = math.exp((17.625 * t_c) / (243.04 + t_c))
    e = math.exp((17.625 * td_c) / (243.04 + td_c))
    return max(1.0, min(100.0, 100.0 * (e / es)))


def parse_synop_obs(text: str) -> list[tuple[datetime, float, float | None]]:
    """Parse Ogimet getsynop CSV lines into sorted UTC (ts_utc, air_c, rh) tuples.

    Ogimet timestamps are UTC and must never be tagged with IST directly.
    Stops section 1 before groups 333/444/555 and skips iRixhVV/Nddff headers.
    """
    by_ts: dict[datetime, tuple[datetime, float, float | None]] = {}
    for line in text.splitlines():
        if "NIL" in line or "AAXX" not in line:
            continue
        parts = line.strip().split(",", 6)
        if len(parts) < 7:
            continue
        _, y, m, d, hh, mm, msg = parts
        tokens = msg.replace("=", "").split()
        try:
            idx = tokens.index("AAXX")
            body = tokens[idx + 3 :]
            ts_utc = datetime(int(y), int(m), int(d), int(hh), int(mm), tzinfo=timezone.utc)
        except (ValueError, IndexError):
            continue

        air_c: float | None = None
        td_c: float | None = None
        for tok in body[2:]:
            if tok in ("333", "444", "555"):
                break
            if len(tok) == 5 and tok.isdigit():
                if tok.startswith("1") and air_c is None and tok[1] in ("0", "1"):
                    sign = -1.0 if tok[1] == "1" else 1.0
                    air_c = round(sign * int(tok[2:5]) / 10.0, 2)
                elif tok.startswith("2") and td_c is None and tok[1] in ("0", "1"):
                    sign = -1.0 if tok[1] == "1" else 1.0
                    td_c = round(sign * int(tok[2:5]) / 10.0, 2)

        if air_c is None:
            continue
        rh = round(rh_from_t_td(air_c, td_c), 1) if td_c is not None else None
        by_ts[ts_utc] = (ts_utc, air_c, rh)
    return [by_ts[k] for k in sorted(by_ts)]


def _interp_at(ts_list: list[datetime], values: list | None, target: datetime) -> float | None:
    if not values:
        return None
    for i in range(len(ts_list) - 1):
        if ts_list[i] <= target <= ts_list[i + 1]:
            if i + 1 >= len(values) or values[i] is None or values[i + 1] is None:
                return None
            span = (ts_list[i + 1] - ts_list[i]).total_seconds()
            if span <= 0:
                return float(values[i])
            f = (target - ts_list[i]).total_seconds() / span
            return float(values[i]) + (float(values[i + 1]) - float(values[i])) * f
    return None


def _lookup_hour_bias(buckets: dict[int, float], hour_ist: int, max_dist: int = BIAS_MAX_HOUR_DIST) -> float:
    if not buckets:
        return 0.0
    if hour_ist in buckets:
        return buckets[hour_ist]
    best_h = None
    best_d = max_dist + 1
    for h in buckets:
        d = min((hour_ist - h) % 24, (h - hour_ist) % 24)
        if d < best_d:
            best_d = d
            best_h = h
    return buckets[best_h] if best_h is not None else 0.0


class WeatherService:
    def __init__(self) -> None:
        self._cache: dict | None = None
        self._fetched = 0.0
        self._cache_fetched = 0.0
        self._bias_air_by_hour: dict[int, float] = {}
        self._bias_rh_by_hour: dict[int, float] = {}
        self._bias_seen_obs: set[str] = set()
        self._bias_active: bool = False
        self._bias_latest_obs_utc: datetime | None = None
        self._bias_fetched = 0.0
        self._ens_cache: dict | None = None
        self._ens_fetched = 0.0
        self._lock = threading.Lock()
        self.last_error: str | None = None

    def _bias_for_hour(self, hour_ist: int) -> tuple[float, float]:
        with self._lock:
            if not self._bias_active:
                return 0.0, 0.0
            return (
                _lookup_hour_bias(self._bias_air_by_hour, hour_ist),
                _lookup_hour_bias(self._bias_rh_by_hour, hour_ist),
            )

    def _refresh_station_bias(self, data: dict) -> bool:
        """Update per-IST-hour decaying EMA bias (forecast - obs) from WMO 43063 SYNOP.

        Matches backend/eval/forecast_bias.py v3:
          - Parses Ogimet timestamps strictly in UTC, then converts to IST.
          - Updates air_c and Td-derived RH hour-of-day EMAs (alpha = 0.3).
          - Updates each unique obs_utc at most once (deduplicated).
          - Skips correction if disabled, unreachable, missing, or latest obs > 6h old.
        Note: Open-Meteo /v1/forecast past_days=1 returns the latest analysis/forecast
        cycle rather than historical Single Runs at fixed lead times.
        """
        if not FORECAST_BIAS_CORRECTION:
            return False
        with self._lock:
            if time.time() - self._bias_fetched < 3600:
                return self._bias_active
        try:
            now_utc = datetime.now(timezone.utc)
            begin = (now_utc - timedelta(hours=24)).strftime("%Y%m%d%H%M")
            end = now_utc.strftime("%Y%m%d%H%M")
            r = httpx.get(
                "https://www.ogimet.com/cgi-bin/getsynop",
                params={"block": BIAS_STATION_ID, "begin": begin, "end": end},
                timeout=4.0,
            )
            r.raise_for_status()
            parsed = [row for row in parse_synop_obs(r.text) if row[0] <= now_utc]
            ts_list = data.get("t", [])
            with self._lock:
                if not parsed or (now_utc - parsed[-1][0]).total_seconds() > BIAS_STALE_HOURS * 3600:
                    self._bias_active = False
                    self._bias_latest_obs_utc = parsed[-1][0] if parsed else None
                else:
                    self._bias_latest_obs_utc = parsed[-1][0]
                    for ts_utc, obs_air, obs_rh in parsed:
                        obs_key = ts_utc.isoformat()
                        if obs_key in self._bias_seen_obs:
                            continue
                        ts_ist = ts_utc.astimezone(TZ)
                        pred_air = _interp_at(ts_list, data.get("temp"), ts_ist)
                        pred_rh = _interp_at(ts_list, data.get("rh"), ts_ist)
                        matched_any = False
                        hr = ts_ist.hour
                        if pred_air is not None:
                            err_air = pred_air - obs_air
                            prev_air = self._bias_air_by_hour.get(hr)
                            updated_air = err_air if prev_air is None else (1.0 - BIAS_EMA_ALPHA) * prev_air + BIAS_EMA_ALPHA * err_air
                            self._bias_air_by_hour[hr] = max(-BIAS_MAX_AIR_C, min(BIAS_MAX_AIR_C, updated_air))
                            matched_any = True
                        if obs_rh is not None and pred_rh is not None:
                            err_rh = pred_rh - obs_rh
                            prev_rh = self._bias_rh_by_hour.get(hr)
                            updated_rh = err_rh if prev_rh is None else (1.0 - BIAS_EMA_ALPHA) * prev_rh + BIAS_EMA_ALPHA * err_rh
                            self._bias_rh_by_hour[hr] = max(-BIAS_MAX_RH_PCT, min(BIAS_MAX_RH_PCT, updated_rh))
                            matched_any = True
                        if matched_any:
                            self._bias_seen_obs.add(obs_key)
                    self._bias_active = bool(self._bias_air_by_hour or self._bias_rh_by_hour)
                self._bias_fetched = time.time()
                return self._bias_active
        except Exception:
            with self._lock:
                self._bias_active = False
                self._bias_fetched = time.time() - 3300  # retry in ~5 min
            return False

    def _fetch(self) -> dict | None:
        with self._lock:
            if self._cache and time.time() - self._fetched < 1800:
                return self._cache
            try:
                params = {
                    "latitude": CENTER[0], "longitude": CENTER[1],
                    "hourly": ("temperature_2m,relative_humidity_2m,cloud_cover,"
                               "wind_speed_10m,wind_direction_10m,apparent_temperature,"
                               "shortwave_radiation,direct_radiation,precipitation"),
                    "timezone": "Asia/Kolkata", "past_days": 1, "forecast_days": 2,
                    "wind_speed_unit": "ms",
                }
                if OPEN_METEO_MODELS:
                    params["models"] = OPEN_METEO_MODELS
                r = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=6.0)
                if r.status_code != 200 and OPEN_METEO_MODELS:
                    params.pop("models", None)
                    r = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=6.0)
                r.raise_for_status()
                h = r.json()["hourly"]
                self._cache = {
                    "t": [datetime.fromisoformat(x).replace(tzinfo=TZ) for x in h["time"]],
                    "temp": h["temperature_2m"], "rh": h["relative_humidity_2m"],
                    "cloud": h["cloud_cover"], "wind": h["wind_speed_10m"],
                    # Optional across providers/versions: absent stays absent rather
                    # than becoming a plausible-looking zero.
                    "swr": h.get("shortwave_radiation"), "direct": h.get("direct_radiation"),
                    "apparent": h.get("apparent_temperature"), "wind_dir": h.get("wind_direction_10m"),
                    "precip": h.get("precipitation"),
                }
                self._fetched = time.time()
                self._cache_fetched = self._fetched
                self.last_error = None
            except Exception as exc:  # network down during demo -> climatology fallback
                self.last_error = str(exc)[:200]
                self._fetched = time.time() - 1500  # retry in ~5 min
            return self._cache

    def at(self, when: datetime, scenario: str, temp_delta: float = 0.0) -> Weather:
        when = when.astimezone(TZ)
        h = when.hour + when.minute / 60
        if scenario == "demo":
            s = _diurnal(h)
            w = Weather(26.0 + 16.5 * s, 62 - 36 * s, 5.0, 2.0, "demo_scenario")
        else:
            data = self._fetch()
            w = None
            if data:
                ts = data["t"]
                for i in range(len(ts) - 1):
                    if ts[i] <= when <= ts[i + 1]:
                        f = (when - ts[i]).total_seconds() / 3600
                        lerp = lambda k: data[k][i] + (data[k][i + 1] - data[k][i]) * f  # noqa: E731

                        def opt(k: str) -> float | None:
                            """Interpolate an optional series, or None if it is absent."""
                            series = data.get(k)
                            if not series or series[i] is None or series[i + 1] is None:
                                return None
                            return series[i] + (series[i + 1] - series[i]) * f

                        if FORECAST_BIAS_CORRECTION:
                            self._refresh_station_bias(data)
                            bias_air, bias_rh = self._bias_for_hour(when.hour)
                        else:
                            bias_air, bias_rh = 0.0, 0.0
                        adj_air = lerp("temp") - bias_air
                        adj_rh = max(1.0, min(100.0, lerp("rh") - bias_rh))
                        w = Weather(adj_air, adj_rh, lerp("cloud"), lerp("wind"), "open_meteo",
                                    swr_wm2=opt("swr"), direct_wm2=opt("direct"),
                                    apparent_c=opt("apparent"), wind_dir_deg=opt("wind_dir"),
                                    precip_mm=opt("precip") or 0.0,
                                    stale=self.last_error is not None,
                                    age_seconds=max(0, int(time.time() - self._cache_fetched)))
                        break
            if w is None:
                tmax, tmin, rh = PUNE_CLIMATE[when.month]
                s = _diurnal(h)
                w = Weather(tmin + (tmax - tmin) * s, rh + 30 * (1 - s), 30.0, 2.5, "climatology_fallback")
        w.air_c += temp_delta
        return w

    def _fetch_ensemble(self) -> dict | None:
        """E1: Fetch Open-Meteo ECMWF ensemble members for air temperature uncertainty."""
        if self._ens_cache and time.time() - self._ens_fetched < 1800:
            return self._ens_cache
        try:
            r = httpx.get(
                "https://ensemble-api.open-meteo.com/v1/ensemble",
                params={
                    "latitude": CENTER[0],
                    "longitude": CENTER[1],
                    "hourly": "temperature_2m",
                    "models": "ecmwf_ifs025",
                    "timezone": "Asia/Kolkata",
                    "forecast_days": 2,
                },
                timeout=5.0,
            )
            r.raise_for_status()
            h = r.json().get("hourly", {})
            ts = [datetime.fromisoformat(x).replace(tzinfo=TZ) for x in h.get("time", [])]
            members = [v for k, v in h.items() if k.startswith("temperature_2m_member") and isinstance(v, list)]
            if ts and members:
                self._ens_cache = {"t": ts, "members": members}
                self._ens_fetched = time.time()
                return self._ens_cache
        except Exception:
            self._ens_fetched = time.time() - 1500
        return self._ens_cache

    def uncertainty_at(self, when: datetime, scenario: str, temp_delta: float = 0.0) -> dict | None:
        """E1: Return p10/p50/p90 air temperature range from ensemble members, or None."""
        if scenario == "demo":
            return None
        ens = self._fetch_ensemble()
        if not ens:
            return None
        when = when.astimezone(TZ)
        ts = ens["t"]
        for i in range(len(ts) - 1):
            if ts[i] <= when <= ts[i + 1]:
                f = (when - ts[i]).total_seconds() / 3600
                vals = []
                for m in ens["members"]:
                    if i + 1 < len(m) and m[i] is not None and m[i + 1] is not None:
                        vals.append(float(m[i]) + (float(m[i + 1]) - float(m[i])) * f + temp_delta)
                if len(vals) >= 3:
                    vals.sort()
                    n = len(vals)
                    p10 = vals[max(0, int(0.1 * (n - 1)))]
                    p50 = vals[int(0.5 * (n - 1))]
                    p90 = vals[min(n - 1, int(0.9 * (n - 1)))]
                    return {
                        "p10_c": round(p10, 1),
                        "p50_c": round(p50, 1),
                        "p90_c": round(p90, 1),
                        "source": "open_meteo_ensemble",
                        "label": "forecast-input uncertainty",
                    }
                break
        return None

    def hourly_outlook(self, start: datetime, scenario: str, hours: int = 3) -> list[dict]:
        return [{"time": (start + timedelta(minutes=30 * i)).isoformat(),
                 **self.at(start + timedelta(minutes=30 * i), scenario).as_dict()} for i in range(hours * 2 + 1)]


weather_service = WeatherService()
