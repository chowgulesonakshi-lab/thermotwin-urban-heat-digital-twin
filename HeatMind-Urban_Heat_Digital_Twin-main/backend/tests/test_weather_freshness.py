import time
import unittest
from datetime import timedelta
from unittest.mock import patch

from app.config import TZ
from app.services.weather import WeatherService


class WeatherFreshnessTests(unittest.TestCase):
    def test_cached_provider_data_is_marked_stale_after_refresh_failure(self):
        service = WeatherService()
        now = __import__("datetime").datetime.now(TZ).replace(minute=0, second=0, microsecond=0)
        service._cache = {
            "t": [now, now + timedelta(hours=1)],
            "temp": [31.0, 32.0],
            "rh": [45.0, 44.0],
            "cloud": [20.0, 25.0],
            "wind": [2.0, 2.5],
            "swr": None,
            "direct": None,
            "apparent": None,
            "wind_dir": None,
            "precip": None,
        }
        service._cache_fetched = time.time() - 4200
        with patch("app.services.weather.httpx.get", side_effect=RuntimeError("offline")):
            weather = service.at(now + timedelta(minutes=30), "live")

        payload = weather.as_dict()
        self.assertEqual(weather.source, "open_meteo")
        self.assertTrue(payload["stale"])
        self.assertGreaterEqual(payload["age_seconds"], 4200)

    def test_demo_weather_is_not_marked_stale(self):
        service = WeatherService()
        weather = service.at(__import__("datetime").datetime.now(TZ), "demo")
        payload = weather.as_dict()
        self.assertFalse(payload["stale"])
        self.assertNotIn("age_seconds", payload)


if __name__ == "__main__":
    unittest.main()
