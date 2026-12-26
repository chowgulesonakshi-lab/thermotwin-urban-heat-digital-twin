"""Single command to regenerate the complete v3 audited evaluation and RESULTS.md.

Usage (from HeatMind-Urban_Heat_Digital_Twin-main/backend):
  python -m eval.run_all
  python -m eval.run_all --refresh-landsat
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.alert_skill import run_alert_skill  # noqa: E402
from eval.city_feels_skill import run_city_feels_skill  # noqa: E402
from eval.common import RESULTS_DIR  # noqa: E402
from eval.dataset import fetch_single_runs, fetch_station_obs  # noqa: E402
from eval.forecast_bias import run_forecast_bias  # noqa: E402
from eval.forecast_skill import run_forecast_skill  # noqa: E402
from eval.landsat_compare import run_landsat_comparison  # noqa: E402
from eval.make_report import make_report  # noqa: E402
from eval.propagation import run_propagation  # noqa: E402
from eval.solweig_benchmark import run_solweig_benchmark  # noqa: E402
from eval.test_no_leakage import verify_no_leakage  # noqa: E402


def main() -> None:
    refresh_landsat = "--refresh-landsat" in sys.argv

    print("==> [1/9] dataset: WMO 43063 SYNOP + Open-Meteo Single Runs", flush=True)
    fetch_station_obs()
    fetch_single_runs()

    print("==> [2/9] forecast_skill (3-hourly honest horizon)", flush=True)
    fs = run_forecast_skill()
    best = fs["seasons"]["overall"]["chosen_model_on_train_70"]
    print(f"    Overall train_70 winner: {best}", flush=True)

    print("==> [3/9] city_feels_skill (3-hourly honest horizon)", flush=True)
    run_city_feels_skill(best)

    print("==> [4/9] forecast_bias (deduped, 45m receipt delay, per-season 70/30)", flush=True)
    fb = run_forecast_bias(best)
    print(f"    air_c test_30: {fb['variables']['air_c']['heldout_mae_before']} -> {fb['variables']['air_c']['heldout_mae_after']} C (n={fb['variables']['air_c']['n_test_30']})", flush=True)
    print(f"    rh    test_30: {fb['variables']['rh']['heldout_mae_before']} -> {fb['variables']['rh']['heldout_mae_after']} % (n={fb['variables']['rh']['n_test_30']})", flush=True)

    print("==> [5/9] alert_skill (with/without bias correction + tuned trigger)", flush=True)
    run_alert_skill(best)

    print("==> [6/9] test_no_leakage (causality, dedup, receipt delay)", flush=True)
    audit = verify_no_leakage()
    print(f"    {audit}", flush=True)

    print("==> [7/9] propagation (fair identical-fill + input decomposition)", flush=True)
    run_propagation(best)

    print("==> [8/9] solweig_benchmark", flush=True)
    run_solweig_benchmark()

    print("==> [9/9] landsat_compare", flush=True)
    if refresh_landsat or not (RESULTS_DIR / "landsat_compare.json").exists():
        run_landsat_comparison()
    else:
        print("    Using cached landsat_compare.json (pass --refresh-landsat to refetch)", flush=True)

    print("==> make_report -> RESULTS.md + plots", flush=True)
    make_report()
    print("DONE.")


if __name__ == "__main__":
    main()
