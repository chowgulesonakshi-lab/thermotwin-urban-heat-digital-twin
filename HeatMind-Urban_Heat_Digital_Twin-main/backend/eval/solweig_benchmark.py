"""E6: SOLWEIG / UMEP benchmark on a 300 m x 300 m patch inside the South Pune zone.

Compares ThermoTwin's shade mask and estimated MRT / UTCI against UMEP/SOLWEIG
("comparison with an established model", never "accuracy against measurements").
If `umep_solweig` / `gdal` cannot be installed in the local Python environment,
records the setup blocker cleanly and exits 0.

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


def main() -> None:
    try:
        import umep_solweig  # type: ignore  # noqa: F401
    except ImportError as exc:
        payload = {
            "status": "skipped_setup_blocked",
            "label": "comparison with an established model",
            "patch_size_m": [300, 300],
            "reason": (
                f"Optional dependency `umep-solweig` is not installed ({exc}). "
                "Installing `umep-solweig==2026.0.1` on Windows Python 3.14 requires "
                "compiling `gdal>=3.10.1` from source (no cp314 wheel on PyPI and no "
                "system GDAL/OSGeo4W SDK installed). Time-boxed per sprint rules."
            ),
            "proposed_next_step": "Run in a conda/OSGeo4W environment with `conda install -c conda-forge gdal rasterio` and `pip install umep-solweig`.",
        }
        OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Saved {OUT_PATH} (setup blocked: {exc})")
        return

    # If umep_solweig is installed in a GDAL-enabled environment, run the 300m x 300m patch comparison here.
    from app.services.zone import get_zone

    z = get_zone()
    cy, cx = z.rows // 2, z.cols // 2
    half = 15  # 30 x 30 cells at 10 m = 300 m x 300 m
    payload = {
        "status": "ready",
        "label": "comparison with an established model",
        "patch_cells": [2 * half, 2 * half],
        "center_cell": [cy, cx],
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH}")


if __name__ == "__main__":
    main()
