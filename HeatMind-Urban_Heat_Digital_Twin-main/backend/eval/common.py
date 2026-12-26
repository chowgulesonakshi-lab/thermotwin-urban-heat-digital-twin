"""Shared helpers for ThermoTwin evaluation: historical weather injection, IST/UTC, metrics, bootstrap CI."""
from __future__ import annotations

import argparse
import contextlib
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import CENTER, TZ  # noqa: E402
from app.services import heat_twin_service  # noqa: E402
from app.services.heat_twin_service import Frame, HeatTwin  # noqa: E402
from app.services.weather import PUNE_CLIMATE, Weather, _diurnal  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def now_ist() -> datetime:
    return datetime.now(TZ)


def parse_ist(value: str) -> datetime:
    """Parse an ISO timestamp string, defaulting naive timestamps to IST."""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).astimezone(TZ)
    return dt.astimezone(TZ)


# ---------------------------------------------------------------------------
# Metrics and Bootstrap Confidence Intervals
# ---------------------------------------------------------------------------

def mae(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    mask = np.isfinite(yt) & np.isfinite(yp)
    if not mask.any():
        return float("nan")
    return float(np.mean(np.abs(yp[mask] - yt[mask])))


def rmse(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    mask = np.isfinite(yt) & np.isfinite(yp)
    if not mask.any():
        return float("nan")
    return float(np.sqrt(np.mean((yp[mask] - yt[mask]) ** 2)))


def bias(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    """Mean signed error: mean(y_pred - y_true)."""
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    mask = np.isfinite(yt) & np.isfinite(yp)
    if not mask.any():
        return float("nan")
    return float(np.mean(yp[mask] - yt[mask]))


def bias_removed_rmse(y_true: Iterable[float], y_pred: Iterable[float]) -> float:
    """Centered RMSE (standard deviation of residuals) after subtracting mean bias."""
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    mask = np.isfinite(yt) & np.isfinite(yp)
    if not mask.any():
        return float("nan")
    err = yp[mask] - yt[mask]
    return float(np.sqrt(np.mean((err - np.mean(err)) ** 2)))


def bootstrap_ci(
    values: Iterable[float],
    stat_fn: Callable[[np.ndarray], float] = np.mean,
    n_boot: int = 1000,
    ci: float = 0.95,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Return (point_estimate, ci_low, ci_high) via percentile bootstrap."""
    arr = np.asarray(list(values), dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return float("nan"), float("nan"), float("nan")
    point = float(stat_fn(arr))
    if len(arr) < 2:
        return point, point, point
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    boots = np.array([stat_fn(arr[row]) for row in idx], dtype=float)
    alpha = (1.0 - ci) / 2.0
    return point, float(np.quantile(boots, alpha)), float(np.quantile(boots, 1.0 - alpha))


def bootstrap_paired_ci(
    y_true: Iterable[float],
    y_pred: Iterable[float],
    metric_fn: Callable[[np.ndarray, np.ndarray], float],
    n_boot: int = 1000,
    ci: float = 0.95,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Return (point_estimate, ci_low, ci_high) for paired arrays (y_true, y_pred)."""
    yt = np.asarray(list(y_true), dtype=float)
    yp = np.asarray(list(y_pred), dtype=float)
    mask = np.isfinite(yt) & np.isfinite(yp)
    yt, yp = yt[mask], yp[mask]
    if len(yt) == 0:
        return float("nan"), float("nan"), float("nan")
    point = float(metric_fn(yt, yp))
    if len(yt) < 2:
        return point, point, point
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(yt), size=(n_boot, len(yt)))
    boots = np.array([metric_fn(yt[row], yp[row]) for row in idx], dtype=float)
    alpha = (1.0 - ci) / 2.0
    return point, float(np.quantile(boots, alpha)), float(np.quantile(boots, 1.0 - alpha))


# ---------------------------------------------------------------------------
# Historical-Time Runner & Injectable Weather Service (Task 1)
# ---------------------------------------------------------------------------

class InjectedWeatherService:
    """Drop-in replacement for WeatherService using a supplied hourly weather dict.

    Expected `series` keys (matching Open-Meteo hourly JSON):
      - "time" or "t": list of ISO strings or aware datetimes
      - "temperature_2m" or "temp": list[float]
      - "relative_humidity_2m" or "rh": list[float]
      - "cloud_cover" or "cloud": list[float]
      - "wind_speed_10m" or "wind": list[float] (m/s)
      - optional: "shortwave_radiation" / "swr", "direct_radiation" / "direct",
        "apparent_temperature" / "apparent", "wind_direction_10m" / "wind_dir",
        "precipitation" / "precip"
    """

    def __init__(self, series: dict | None, source_label: str = "injected_weather") -> None:
        self.source_label = source_label
        self.last_error: str | None = None
        if series is None:
            self.data = None
            return
        raw_t = series.get("t") if "t" in series else series["time"]
        times = [parse_ist(x) if isinstance(x, str) else x.astimezone(TZ) for x in raw_t]
        self.data = {
            "t": times,
            "temp": series.get("temp") if "temp" in series else series["temperature_2m"],
            "rh": series.get("rh") if "rh" in series else series["relative_humidity_2m"],
            "cloud": series.get("cloud") if "cloud" in series else series.get("cloud_cover"),
            "wind": series.get("wind") if "wind" in series else series["wind_speed_10m"],
            "swr": series.get("swr") if "swr" in series else series.get("shortwave_radiation"),
            "direct": series.get("direct") if "direct" in series else series.get("direct_radiation"),
            "apparent": series.get("apparent") if "apparent" in series else series.get("apparent_temperature"),
            "wind_dir": series.get("wind_dir") if "wind_dir" in series else series.get("wind_direction_10m"),
            "precip": series.get("precip") if "precip" in series else series.get("precipitation"),
        }

    def at(self, when: datetime, scenario: str = "live", temp_delta: float = 0.0) -> Weather:
        when = when.astimezone(TZ)
        h = when.hour + when.minute / 60.0
        if scenario == "demo":
            s = _diurnal(h)
            w = Weather(26.0 + 16.5 * s, 62 - 36 * s, 5.0, 2.0, "demo_scenario")
            w.air_c += temp_delta
            return w

        data = self.data
        w = None
        if data:
            ts = data["t"]
            for i in range(len(ts) - 1):
                if ts[i] <= when <= ts[i + 1]:
                    span = (ts[i + 1] - ts[i]).total_seconds()
                    f = (when - ts[i]).total_seconds() / span if span > 0 else 0.0

                    def lerp(k: str, default: float = 0.0) -> float:
                        s_arr = data.get(k)
                        if not s_arr or s_arr[i] is None or s_arr[i + 1] is None:
                            return default
                        return float(s_arr[i]) + (float(s_arr[i + 1]) - float(s_arr[i])) * f

                    def opt(k: str) -> float | None:
                        s_arr = data.get(k)
                        if not s_arr or s_arr[i] is None or s_arr[i + 1] is None:
                            return None
                        return float(s_arr[i]) + (float(s_arr[i + 1]) - float(s_arr[i])) * f

                    w = Weather(
                        lerp("temp"),
                        lerp("rh"),
                        lerp("cloud", 0.0),
                        lerp("wind"),
                        self.source_label,
                        swr_wm2=opt("swr"),
                        direct_wm2=opt("direct"),
                        apparent_c=opt("apparent"),
                        wind_dir_deg=opt("wind_dir"),
                        precip_mm=opt("precip") or 0.0,
                        stale=False,
                        age_seconds=0,
                    )
                    break
        if w is None:
            tmax, tmin, rh = PUNE_CLIMATE[when.month]
            s = _diurnal(h)
            w = Weather(tmin + (tmax - tmin) * s, rh + 30 * (1 - s), 30.0, 2.5, "climatology_fallback")
        w.air_c += temp_delta
        return w

    def uncertainty_at(self, when: datetime, scenario: str = "live", temp_delta: float = 0.0) -> dict | None:
        """No ensemble forecast exists for injected historical weather."""
        return None


_eval_twin: HeatTwin | None = None


def get_eval_twin() -> HeatTwin:
    global _eval_twin
    if _eval_twin is None:
        _eval_twin = HeatTwin()
    return _eval_twin


@contextlib.contextmanager
def use_weather_service(svc: object) -> Iterator[None]:
    """Temporarily inject a WeatherService-compatible object into heat_twin_service."""
    orig = heat_twin_service.weather_service
    heat_twin_service.weather_service = svc
    try:
        yield
    finally:
        heat_twin_service.weather_service = orig


def run_frame(
    when_ist: datetime | str,
    weather_series: dict | None = None,
    source_label: str = "injected_weather",
    scenario: str = "live",
    temp_delta: float = 0.0,
    twin: HeatTwin | None = None,
    use_cache: bool = False,
) -> Frame:
    """Compute a HeatTwin Frame at an arbitrary timestamp with optional injected weather."""
    when = parse_ist(when_ist) if isinstance(when_ist, str) else when_ist.astimezone(TZ)
    tw = twin or get_eval_twin()
    if weather_series is not None:
        svc = InjectedWeatherService(weather_series, source_label=source_label)
        with use_weather_service(svc):
            if use_cache:
                return tw.frame(when, scenario, temp_delta)
            return tw._compute(when, scenario, temp_delta)
    if use_cache:
        return tw.frame(when, scenario, temp_delta)
    return tw._compute(when, scenario, temp_delta)


def run_frames(
    times_ist: Iterable[datetime | str],
    weather_series: dict | None = None,
    source_label: str = "injected_weather",
    scenario: str = "live",
    temp_delta: float = 0.0,
    twin: HeatTwin | None = None,
) -> list[Frame]:
    """Bulk helper to compute Frames for a sequence of timestamps."""
    tw = twin or get_eval_twin()
    frames: list[Frame] = []
    if weather_series is not None:
        svc = InjectedWeatherService(weather_series, source_label=source_label)
        with use_weather_service(svc):
            for t in times_ist:
                when = parse_ist(t) if isinstance(t, str) else t.astimezone(TZ)
                frames.append(tw._compute(when, scenario, temp_delta))
    else:
        for t in times_ist:
            when = parse_ist(t) if isinstance(t, str) else t.astimezone(TZ)
            frames.append(tw._compute(when, scenario, temp_delta))
    return frames


def main() -> None:
    parser = argparse.ArgumentParser(description="ThermoTwin historical-time runner")
    parser.add_argument("--demo", type=str, help="Run demo scenario at IST timestamp, e.g. 2026-12-15T10:30")
    args = parser.parse_args()
    if args.demo:
        when = parse_ist(args.demo)
        f = run_frame(when, scenario="demo")
        print(
            f"[{when.isoformat()}] scenario=demo | "
            f"air={f.weather.air_c:.1f}C | "
            f"street_mean={f.stats['street_mean_c']:.1f}C | "
            f"street_p99={f.stats['street_max_c']:.1f}C | "
            f"pct_shaded={f.stats['pct_shaded']:.1f}% | "
            f"pct_above_high={f.stats['pct_above_high']:.1f}%"
        )


if __name__ == "__main__":
    main()
