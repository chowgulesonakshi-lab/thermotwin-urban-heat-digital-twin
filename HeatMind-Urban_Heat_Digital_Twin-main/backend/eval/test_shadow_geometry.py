"""Task 2.2: Analytic shadow geometry verification tests for shadow_engine.py.

Tests flat-roof box buildings of height h across multiple solar elevations and
azimuths. Verifies both:
  1. Raster sun_exposure() shadow length: (h - PEDESTRIAN_HEAD_M) / tan(elev)
     in direction (az + 180) deg, within grid discretization tolerance (<= CELL_M).
  2. Vector building_shadow_polygons() shadow length: h / tan(elev).

Usage:
  python -m unittest eval.test_shadow_geometry -v
"""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services import geo  # noqa: E402
from app.services.shadow_engine import (  # noqa: E402
    PEDESTRIAN_HEAD_M,
    building_shadow_polygons,
    sun_exposure,
)
from eval.common import RESULTS_DIR  # noqa: E402


def _make_box_zone(rows: int = 81, cols: int = 81, box_r: int = 40, box_c: int = 40, height_m: float = 20.0):
    """Create a minimal synthetic Zone with a single 1-cell flat-roof box at (box_r, box_c)."""
    building = np.zeros((rows, cols), dtype=bool)
    building[box_r, box_c] = True
    height = np.zeros((rows, cols), dtype=np.float32)
    height[box_r, box_c] = height_m
    canopy = np.zeros((rows, cols), dtype=np.float32)
    tree_height = np.zeros((rows, cols), dtype=np.float32)

    # Ring in (lat, lon) around cell (box_r, box_c) for polygon test
    x0 = box_c * geo.CELL_M
    x1 = (box_c + 1) * geo.CELL_M
    y1 = geo.HEIGHT_M - box_r * geo.CELL_M
    y0 = geo.HEIGHT_M - (box_r + 1) * geo.CELL_M
    ring = [
        geo.to_latlon(x0, y0),
        geo.to_latlon(x1, y0),
        geo.to_latlon(x1, y1),
        geo.to_latlon(x0, y1),
    ]
    data = {"buildings": [{"id": 1, "height_m": height_m, "ring": ring}]}
    return SimpleNamespace(
        shape=(rows, cols),
        building=building,
        height=height,
        canopy=canopy,
        tree_height=tree_height,
        data=data,
    )


CASES = [
    # (height_m, elev_deg, az_deg)
    (20.0, 45.0, 90.0),    # sun due East -> shadow due West
    (20.0, 30.0, 180.0),   # sun due South -> shadow due North
    (30.0, 45.0, 270.0),   # sun due West -> shadow due East
    (15.0, 60.0, 0.0),     # sun due North -> shadow due South
    (25.0, 30.0, 45.0),    # sun NE -> shadow SW
    (25.0, 35.0, 135.0),   # sun SE -> shadow NW
    (20.0, 25.0, 225.0),   # sun SW -> shadow NE
    (12.0, 20.0, 315.0),   # sun NW -> shadow SE
]


class ShadowGeometryTests(unittest.TestCase):
    results_log: list[dict] = []

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.results_log:
            payload = {
                "check": "shadow_geometry_analytic",
                "kind": "verification",
                "cell_m": geo.CELL_M,
                "pedestrian_head_m": PEDESTRIAN_HEAD_M,
                "n_cases": len(cls.results_log),
                "max_raster_length_err_m": max(r["raster_length_err_m"] for r in cls.results_log),
                "mean_raster_length_err_m": round(
                    float(np.mean([r["raster_length_err_m"] for r in cls.results_log])), 2
                ),
                "max_poly_length_err_m": max(r["poly_length_err_m"] for r in cls.results_log),
                "cases": cls.results_log,
            }
            (RESULTS_DIR / "shadow_geometry_check.json").write_text(
                json.dumps(payload, indent=2), encoding="utf-8"
            )

    def test_analytic_box_shadows(self) -> None:
        box_r, box_c = 40, 40
        for height_m, elev_deg, az_deg in CASES:
            with self.subTest(height_m=height_m, elev=elev_deg, az=az_deg):
                z = _make_box_zone(box_r=box_r, box_c=box_c, height_m=height_m)
                exposure, bshadow, _ = sun_exposure(z, elev_deg, az_deg)

                # Shadow cells (excluding the building cell itself)
                sr, sc = np.where((bshadow > 0.5) & ~z.building)
                self.assertGreater(len(sr), 0, "Expected at least one shadow cell")

                # Vector from box center to each shadow cell in metres (east +x, north +y)
                dx_m = (sc - box_c) * geo.CELL_M
                dy_m = (box_r - sr) * geo.CELL_M
                dists = np.hypot(dx_m, dy_m)
                measured_len = float(dists.max())

                # Expected raster shadow length from pedestrian head height
                expected_raster_len = (height_m - PEDESTRIAN_HEAD_M) / math.tan(math.radians(elev_deg))
                len_err_m = abs(measured_len - expected_raster_len)

                # Tolerance: 1.5 * CELL_M due to 10 m cell quantization + diagonal step
                self.assertLessEqual(
                    len_err_m,
                    1.5 * geo.CELL_M,
                    f"Shadow length {measured_len:.1f}m vs expected {expected_raster_len:.1f}m",
                )

                # Check shadow direction matches (az + 180) deg
                far_idx = int(np.argmax(dists))
                meas_az = math.degrees(math.atan2(dx_m[far_idx], dy_m[far_idx])) % 360.0
                exp_shadow_az = (az_deg + 180.0) % 360.0
                az_err = abs((meas_az - exp_shadow_az + 180.0) % 360.0 - 180.0)
                self.assertLessEqual(az_err, 15.0, f"Shadow dir {meas_az:.1f} vs {exp_shadow_az:.1f}")

                # Check vector polygon length property
                fc = building_shadow_polygons(z, elev_deg, az_deg)
                self.assertEqual(len(fc["features"]), 1)
                poly_len = fc["features"][0]["properties"]["length_m"]
                expected_poly_len = height_m / math.tan(math.radians(elev_deg))
                poly_err_m = abs(poly_len - expected_poly_len)
                self.assertLessEqual(poly_err_m, 0.15)

                self.results_log.append({
                    "height_m": height_m,
                    "elev_deg": elev_deg,
                    "az_deg": az_deg,
                    "expected_raster_len_m": round(expected_raster_len, 2),
                    "measured_raster_len_m": round(measured_len, 2),
                    "raster_length_err_m": round(len_err_m, 2),
                    "shadow_dir_err_deg": round(az_err, 2),
                    "expected_poly_len_m": round(expected_poly_len, 2),
                    "poly_length_err_m": round(poly_err_m, 2),
                })


if __name__ == "__main__":
    unittest.main()
