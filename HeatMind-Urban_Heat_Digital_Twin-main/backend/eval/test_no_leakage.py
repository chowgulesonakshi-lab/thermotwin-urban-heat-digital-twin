"""v3 Anti-leakage and deduplication audit for forecast_skill_rows.csv and forecast_bias_rows.csv.

Checks:
  1. NWP run publication delay: run_utc + PUB_DELAY_H[model] <= issue_utc and published_utc <= issue_utc.
  2. Observation matching window: |obs_utc - valid_utc| <= 20 min.
  3. Persistence causality: persistence_obs_utc <= issue_utc.
  4. Bias correction uniqueness: no duplicate (variable, valid_utc) rows -> each observation updates EMA once.
  5. Bias correction receipt delay: max_obs_utc_used + SYNOP_RECEIPT_DELAY_MIN <= issue_utc
     and max_obs_available_utc_used <= issue_utc.

Usage:
  python -m eval.test_no_leakage
"""
from __future__ import annotations

import csv
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.common import RESULTS_DIR  # noqa: E402
from eval.dataset import MAX_MATCH_MIN, PUB_DELAY_H  # noqa: E402
from eval.forecast_bias import SYNOP_RECEIPT_DELAY_MIN  # noqa: E402

FS_ROWS = RESULTS_DIR / "forecast_skill_rows.csv"
BIAS_ROWS = RESULTS_DIR / "forecast_bias_rows.csv"


def verify_no_leakage() -> dict:
    assert FS_ROWS.exists(), f"Missing {FS_ROWS} — run eval.forecast_skill first."
    n_fs = 0
    seen_fs: set[tuple[str, str, str]] = set()
    with FS_ROWS.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            n_fs += 1
            model = row["model"]
            key = (row["variable"], row["model"], row["valid_utc"])
            assert key not in seen_fs, f"DUPLICATE forecast row: {key}"
            seen_fs.add(key)

            t_issue = datetime.fromisoformat(row["issue_utc"])
            t_run = datetime.fromisoformat(row["run_utc"])
            t_pub = datetime.fromisoformat(row["published_utc"])
            t_valid = datetime.fromisoformat(row["valid_utc"])
            t_obs = datetime.fromisoformat(row["obs_utc"])

            delay = timedelta(hours=PUB_DELAY_H[model])
            assert t_run + delay <= t_issue, (
                f"RUN LEAKAGE at row {n_fs} ({model}): run {t_run} + {delay} > issue {t_issue}"
            )
            assert t_pub <= t_issue, f"PUB LEAKAGE at row {n_fs}: pub {t_pub} > issue {t_issue}"

            obs_off_min = abs((t_obs - t_valid).total_seconds()) / 60.0
            assert obs_off_min <= MAX_MATCH_MIN + 1e-6, (
                f"OBS MATCH VIOLATION at row {n_fs}: offset {obs_off_min:.2f}m > {MAX_MATCH_MIN}m"
            )

            pers_utc = row.get("persistence_obs_utc")
            if pers_utc:
                t_pers = datetime.fromisoformat(pers_utc)
                assert t_pers <= t_issue, (
                    f"PERSISTENCE LEAKAGE at row {n_fs}: pers_obs {t_pers} > issue {t_issue}"
                )

    n_bias = 0
    seen_bias: set[tuple[str, str]] = set()
    receipt_delay = timedelta(minutes=SYNOP_RECEIPT_DELAY_MIN)
    if BIAS_ROWS.exists():
        with BIAS_ROWS.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                n_bias += 1
                key = (row["variable"], row["valid_utc"])
                assert key not in seen_bias, (
                    f"DUPLICATE BIAS ROW (observation would update EMA more than once): {key}"
                )
                seen_bias.add(key)

                t_issue = datetime.fromisoformat(row["issue_utc"])
                t_obs = datetime.fromisoformat(row["obs_utc"])
                t_avail = datetime.fromisoformat(row["obs_available_utc"])
                assert t_avail == t_obs + receipt_delay, (
                    f"RECEIPT DELAY MISMATCH at row {n_bias}: {t_avail} != {t_obs} + {receipt_delay}"
                )

                max_used = row.get("max_obs_utc_used_for_bias")
                if max_used:
                    t_used = datetime.fromisoformat(max_used)
                    assert t_used + receipt_delay <= t_issue, (
                        f"BIAS RECEIPT-DELAY LEAKAGE at row {n_bias}: {t_used} + {receipt_delay} > {t_issue}"
                    )
                max_avail = row.get("max_obs_available_utc_used")
                if max_avail:
                    assert datetime.fromisoformat(max_avail) <= t_issue, (
                        f"BIAS AVAIL LEAKAGE at row {n_bias}: {max_avail} > {t_issue}"
                    )

    return {
        "status": "PASS",
        "forecast_rows_checked": n_fs,
        "bias_rows_checked": n_bias,
        "synop_receipt_delay_min_checked": SYNOP_RECEIPT_DELAY_MIN,
        "duplicate_bias_rows": 0,
    }


if __name__ == "__main__":
    res = verify_no_leakage()
    print(f"ANTI-LEAKAGE AUDIT {res['status']}: {res}")
