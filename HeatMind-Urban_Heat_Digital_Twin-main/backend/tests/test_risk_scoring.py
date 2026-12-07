import unittest

import numpy as np

from app.services.risk_scoring import score_route


def valid_inputs():
    return {
        "persona": "student",
        "seconds": np.array([600.0, 600.0]),
        "lengths": np.array([100.0, 100.0]),
        "feels": np.array([35.0, 40.0]),
        "exposure": np.array([0.2, 0.8]),
        "surface_excess": np.array([2.0, 4.0]),
        "asphalt": np.array([0.5, 1.0]),
        "intensity": 0.8,
        "poi_positions_m": [100.0],
        "total_m": 200.0,
    }


class RouteRiskValidationTests(unittest.TestCase):
    def test_valid_inputs_preserve_existing_score(self):
        result = score_route(**valid_inputs())
        self.assertEqual(result["score"], 31.3)
        self.assertEqual(result["band"], "Moderate")
        self.assertEqual(result["metrics"]["duration_min"], 20.0)
        self.assertEqual(result["metrics"]["distance_m"], 200)

    def test_rejects_unknown_persona(self):
        inputs = valid_inputs()
        inputs["persona"] = "unknown"
        with self.assertRaisesRegex(ValueError, "unknown persona"):
            score_route(**inputs)

    def test_rejects_empty_or_non_one_dimensional_arrays(self):
        for key, value in (("seconds", np.array([])), ("feels", np.array([[35.0, 40.0]]))):
            with self.subTest(key=key):
                inputs = valid_inputs()
                inputs[key] = value
                with self.assertRaises(ValueError):
                    score_route(**inputs)

    def test_rejects_mismatched_array_lengths(self):
        inputs = valid_inputs()
        inputs["lengths"] = np.array([200.0])
        with self.assertRaisesRegex(ValueError, "equal lengths"):
            score_route(**inputs)

    def test_rejects_non_finite_array_values(self):
        for key in ("seconds", "lengths", "feels", "exposure", "surface_excess", "asphalt"):
            with self.subTest(key=key):
                inputs = valid_inputs()
                inputs[key] = np.array([1.0, np.nan])
                with self.assertRaisesRegex(ValueError, "finite"):
                    score_route(**inputs)

    def test_rejects_invalid_durations_and_distances(self):
        for key in ("seconds", "lengths"):
            inputs = valid_inputs()
            inputs[key] = np.array([10.0, 0.0])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "positive"):
                score_route(**inputs)

    def test_rejects_out_of_range_exposure_and_asphalt(self):
        for key in ("exposure", "asphalt"):
            inputs = valid_inputs()
            inputs[key] = np.array([0.2, 1.1])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "between 0 and 1"):
                score_route(**inputs)

    def test_accepts_negative_surface_delta_for_cool_surfaces(self):
        inputs = valid_inputs()
        inputs["surface_excess"] = np.array([-2.0, 1.0])
        result = score_route(**inputs)
        self.assertTrue(np.isfinite(result["score"]))

    def test_rejects_invalid_scalar_inputs(self):
        for key, value in (("intensity", float("nan")), ("total_m", float("inf")),
                           ("mode_exposure", -0.1), ("mode_exertion", -1.0)):
            inputs = valid_inputs()
            inputs[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                score_route(**inputs)

    def test_rejects_invalid_speed(self):
        for speed in (0, -1, float("nan"), float("inf")):
            inputs = valid_inputs()
            inputs["speed_ms"] = speed
            with self.subTest(speed=speed), self.assertRaisesRegex(ValueError, "speed_ms"):
                score_route(**inputs)

    def test_rejects_inconsistent_total_distance(self):
        inputs = valid_inputs()
        inputs["total_m"] = 250.0
        with self.assertRaisesRegex(ValueError, "match the sum"):
            score_route(**inputs)

    def test_rejects_invalid_poi_positions(self):
        for positions in ([-1.0], [201.0], [float("nan")], [[10.0]]):
            inputs = valid_inputs()
            inputs["poi_positions_m"] = positions
            with self.subTest(positions=positions), self.assertRaises(ValueError):
                score_route(**inputs)


if __name__ == "__main__":
    unittest.main()
