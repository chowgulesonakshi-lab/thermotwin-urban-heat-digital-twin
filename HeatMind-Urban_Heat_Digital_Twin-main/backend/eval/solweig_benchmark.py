"""Section 4: SOLWEIG / UMEP benchmark check on a 300 m x 300 m South Pune patch.

Records the exact verified setup blockers on Windows Python 3.14 when neither
GDAL/OSGeo4W nor QGIS/conda is installed. Does not fabricate or substitute a
homemade model for SOLWEIG.

Usage:
  python -m eval.solweig_benchmark
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.common import RESULTS_DIR  # noqa: E402

OUT_PATH = RESULTS_DIR / "solweig_benchmark.json"


def run_solweig_benchmark() -> dict:
    try:
        import umep_solweig  # type: ignore  # noqa: F401
    except ImportError as exc:
        payload = {
            "status": "not_available",
            "label": "model comparison (not accuracy against measurements)",
            "patch_size_m": [300, 300],
            "errors_observed": {
                "umep_solweig_import": repr(exc),
                "gdal_binary_wheel_check": (
                    "pip install --no-deps --only-binary=:all: gdal -> "
                    "ERROR: Could not find a version that satisfies the requirement gdal (from versions: none) / "
                    "ERROR: No matching distribution found for gdal (Windows cp314)"
                ),
                "solweig_gpu_runtime_audit": (
                    "solweig-gpu==2.0.1 omits gdal from install_requires, but imports osgeo/gdal at runtime "
                    "in solweig_gpu/{preprocessor,shadow,solweig,utci_process,walls_aspect}.py"
                ),
                "system_tools_check": (
                    "where.exe conda qgis mamba -> not found; C:\\OSGeo4W -> False; C:\\Program Files\\QGIS* -> False"
                ),
            },
            "reason": (
                "Both umep-solweig (2026.0.1) and solweig-gpu (2.0.1) require native GDAL/osgeo bindings, "
                "which have no cp314 Windows wheel and require OSGeo4W/conda/QGIS not present on this machine."
            ),
            "proposed_next_step": (
                "Run in a conda/OSGeo4W environment with `conda install -c conda-forge gdal rasterio` "
                "and `pip install umep-solweig`, on a 300 m x 300 m patch for a hot clear April/May day."
            ),
        }
        OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload

    payload = {
        "status": "available_not_executed",
        "label": "model comparison (not accuracy against measurements)",
        "patch_size_m": [300, 300],
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    res = run_solweig_benchmark()
    print(f"SOLWEIG benchmark status: {res['status']} -> {OUT_PATH}")
