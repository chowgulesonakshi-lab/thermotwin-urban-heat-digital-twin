import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.config import TZ
from app.services.weather import (
    BIAS_EMA_ALPHA,
    WeatherService,
    parse_synop_obs,
    rh_from_t_td,
)


def _mock_resp(text: str) -> MagicMock:
    resp = MagicMock()
    resp.text = text
    resp.raise_for_status.return_value = None
    return resp


def _series_for(start_utc: datetime, hours: int = 36, temp: float = 25.0, rh: float = 60.0) -> dict:
    start_ist = start_utc.astimezone(TZ).replace(minute=0, second=0, microsecond=0)
    ts = [start_ist + timedelta(hours=i) for i in range(hours)]
    return {
        "t": ts,
        "temp": [temp] * hours,
        "rh": [rh] * hours,
        "cloud": [20.0] * hours,
        "wind": [2.0] * hours,
        "swr": None,
        "direct": None,
        "apparent": None,
        "wind_dir": None,
        "precip": None,
    }


def _synop_line(ts_utc: datetime, air_c: float, td_c: float | None = None, extra: str = "") -> str:
    sign_t = "1" if air_c < 0 else "0"
    t_tok = f"1{sign_t}{int(round(abs(air_c) * 10)):03d}"
    td_tok = ""
    if td_c is not None:
        sign_d = "1" if td_c < 0 else "0"
        td_tok = f" 2{sign_d}{int(round(abs(td_c) * 10)):03d}"
    return (
        f"43063,{ts_utc.year:04d},{ts_utc.month:02d},{ts_utc.day:02d},{ts_utc.hour:02d},{ts_utc.minute:02d},"
        f"AAXX {ts_utc.day:02d}{ts_utc.hour:02d}4 43063 32970 40000 {t_tok}{td_tok}{extra}="
    )


class WeatherBiasCorrectionTests(unittest.TestCase):
    def test_parse_synop_obs_uses_utc_and_stops_at_section_333(self):
        t0 = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
        # Put decoy 10999 / 20999 tokens after 333 to ensure section 1 stops at 333,
        # and a NIL line that must be skipped.
        text = "\n".join([
            _synop_line(t0, 26.0, 14.0, extra=" 333 10999 20999"),
            "43063,2026,12,24,12,00,AAXX 24124 43063 NIL=",
        ])
        parsed = parse_synop_obs(text)
        self.assertEqual(len(parsed), 1)
        ts, air_c, rh = parsed[0]
        self.assertEqual(ts, t0)
        self.assertEqual(ts.tzinfo, timezone.utc)
        self.assertAlmostEqual(air_c, 26.0)
        self.assertAlmostEqual(rh, round(rh_from_t_td(26.0, 14.0), 1))

    def test_fresh_2_7h_utc_synop_is_not_treated_as_stale(self):
        # Regression test for tzinfo=TZ bug: a 2.7h-old 15:00Z report used to look 8.2h old.
        now_utc = datetime.now(timezone.utc).replace(minute=43, second=0, microsecond=0)
        obs_utc = (now_utc - timedelta(hours=2, minutes=43)).replace(minute=0)
        obs_ist = obs_utc.astimezone(TZ)
        data = _series_for(obs_utc - timedelta(hours=6), hours=24, temp=25.0, rh=60.0)
        # Pred=25.0, obs=27.0 -> bias_air = -2.0; pred_rh=60.0, obs_rh~50 -> bias_rh > 0
        obs_rh = round(rh_from_t_td(27.0, 15.7), 1)
        svc = WeatherService()

        with patch("app.services.weather.httpx.get", return_value=_mock_resp(_synop_line(obs_utc, 27.0, 15.7))):
            active = svc._refresh_station_bias(data)

        self.assertTrue(active)
        bias_air, bias_rh = svc._bias_for_hour(obs_ist.hour)
        self.assertAlmostEqual(bias_air, -2.0, places=3)
        self.assertAlmostEqual(bias_rh, 60.0 - obs_rh, places=1)

    def test_stale_synop_over_6h_disables_correction(self):
        now_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        stale_utc = now_utc - timedelta(hours=7)
        data = _series_for(stale_utc - timedelta(hours=2), hours=24, temp=30.0, rh=50.0)
        svc = WeatherService()
        svc._bias_air_by_hour[stale_utc.astimezone(TZ).hour] = 1.5
        svc._bias_active = True

        with patch("app.services.weather.httpx.get", return_value=_mock_resp(_synop_line(stale_utc, 28.0, 16.0))):
            active = svc._refresh_station_bias(data)

        self.assertFalse(active)
        self.assertEqual(svc._bias_for_hour(stale_utc.astimezone(TZ).hour), (0.0, 0.0))

    def test_per_hour_ema_updates_once_per_obs_and_applies_to_air_and_rh(self):
        now_utc = datetime.now(timezone.utc).replace(minute=30, second=0, microsecond=0)
        # Two observations in the same IST hour bucket (24h apart vs 0h duplicate)
        obs1_utc = now_utc - timedelta(hours=2)
        obs_hr = obs1_utc.astimezone(TZ).hour
        other_hr = (obs_hr - 3) % 24
        obs2_utc = obs1_utc - timedelta(hours=3)
        data = _series_for(obs2_utc - timedelta(hours=2), hours=24, temp=30.0, rh=70.0)

        svc = WeatherService()
        # Seed obs1: err_air = +2.0 (pred 30 - obs 28); obs2 in different hour: err_air = -1.0 (pred 30 - obs 31)
        body = "\n".join([
            _synop_line(obs2_utc, 31.0, 18.0),
            _synop_line(obs1_utc, 28.0, 18.0),
        ])
        with patch("app.services.weather.httpx.get", return_value=_mock_resp(body)):
            self.assertTrue(svc._refresh_station_bias(data))

        self.assertAlmostEqual(svc._bias_for_hour(obs_hr)[0], 2.0, places=3)
        self.assertAlmostEqual(svc._bias_for_hour(other_hr)[0], -1.0, places=3)
        # Adjacent hour within BIAS_MAX_HOUR_DIST=2 maps to nearest 3-hourly SYNOP bucket
        self.assertAlmostEqual(svc._bias_for_hour((obs_hr + 1) % 24)[0], 2.0, places=3)

        # Re-fetching the exact same obs must NOT update EMA again
        svc._bias_fetched = 0.0
        with patch("app.services.weather.httpx.get", return_value=_mock_resp(body)):
            self.assertTrue(svc._refresh_station_bias(data))
        self.assertAlmostEqual(svc._bias_for_hour(obs_hr)[0], 2.0, places=3)

        # A brand-new obs in obs_hr (simulate next day same IST hour) updates EMA by BIAS_EMA_ALPHA
        next_obs_utc = obs1_utc + timedelta(hours=24)
        fake_now = next_obs_utc + timedelta(hours=1)
        data2 = _series_for(next_obs_utc - timedelta(hours=2), hours=12, temp=30.0, rh=70.0)
        svc._bias_fetched = 0.0
        with patch("app.services.weather.datetime") as mock_dt:
            mock_dt.now.return_value = fake_now
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
            with patch("app.services.weather.httpx.get", return_value=_mock_resp(_synop_line(next_obs_utc, 26.0, 18.0))):
                self.assertTrue(svc._refresh_station_bias(data2))

        expected_air = (1.0 - BIAS_EMA_ALPHA) * 2.0 + BIAS_EMA_ALPHA * (30.0 - 26.0)
        self.assertAlmostEqual(svc._bias_for_hour(obs_hr)[0], expected_air, places=3)

        # Confirm WeatherService.at() subtracts BOTH air_c and rh biases for obs_hr
        svc._cache = data2
        svc._fetched = time_now = __import__("time").time()
        svc._cache_fetched = time_now
        svc._bias_fetched = time_now
        target = data2["t"][3].replace(hour=obs_hr, minute=30)
        if target < data2["t"][0]:
            target += timedelta(days=1)
        # Put target inside data2 range cleanly by adjusting cache
        t_start = target.replace(minute=0) - timedelta(hours=1)
        svc._cache = {
            **data2,
            "t": [t_start + timedelta(hours=i) for i in range(4)],
            "temp": [30.0] * 4,
            "rh": [70.0] * 4,
            "cloud": [20.0] * 4,
            "wind": [2.0] * 4,
        }
        w = svc.at(target, "live")
        _, expected_rh_bias = svc._bias_for_hour(obs_hr)
        self.assertAlmostEqual(w.air_c, 30.0 - expected_air, places=3)
        self.assertAlmostEqual(w.rh, max(1.0, min(100.0, 70.0 - expected_rh_bias)), places=3)

    def test_rh_correction_clamps_to_valid_range(self):
        now_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        target_ist = now_utc.astimezone(TZ).replace(minute=30)
        svc = WeatherService()
        svc._bias_active = True
        svc._bias_air_by_hour[target_ist.hour] = 0.0
        svc._bias_rh_by_hour[target_ist.hour] = -20.0
        svc._bias_fetched = __import__("time").time()
        svc._fetched = svc._bias_fetched
        svc._cache_fetched = svc._bias_fetched
        t0 = target_ist.replace(minute=0)
        svc._cache = {
            "t": [t0, t0 + timedelta(hours=1)],
            "temp": [30.0, 30.0],
            "rh": [95.0, 95.0],
            "cloud": [20.0, 20.0],
            "wind": [2.0, 2.0],
            "swr": None,
            "direct": None,
            "apparent": None,
            "wind_dir": None,
            "precip": None,
        }
        w = svc.at(target_ist, "live")
        self.assertEqual(w.rh, 100.0)


if __name__ == "__main__":
    unittest.main()
