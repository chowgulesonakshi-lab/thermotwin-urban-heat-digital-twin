import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.routers.heat import heat_predict
from app.services.prediction_service import parse_horizon


class PredictionHorizonTests(unittest.TestCase):
    def test_supported_horizons(self):
        cases = {
            "now": 0,
            "0": 0,
            "30": 30,
            "30m": 30,
            "+30m": 30,
            "1h": 60,
            "1.5h": 90,
            "2h": 120,
            "3h": 180,
            "180m": 180,
            "  +3h  ": 180,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_horizon(value), expected)

    def test_rejects_invalid_or_out_of_range_horizons(self):
        for value in ("", "abc", "-1", "-30m", "181", "181m", "4h", "0.5m",
                      "1.01h", "nan", "inf", "999999999999"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_horizon(value)

    def test_endpoint_returns_422_before_running_prediction(self):
        with patch("app.routers.heat.predict") as predict:
            for value in ("invalid", "181m", "4h"):
                with self.subTest(value=value):
                    with self.assertRaises(HTTPException) as error:
                        heat_predict(horizon=value)
                    self.assertEqual(error.exception.status_code, 422)
            predict.assert_not_called()


if __name__ == "__main__":
    unittest.main()
