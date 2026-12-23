"""Task 5.1: Score prospective predictions collected in prospective.sqlite3.

Reads matured rows (where actual_air_c IS NOT NULL) and scores MAE/RMSE per
horizon against persistence, labelled with N hours and date range.

Usage:
  python -m eval.score_prospective
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from eval.common import RESULTS_DIR, bias, bootstrap_paired_ci, mae, rmse  # noqa: E402
from eval.logger import DB_PATH  # noqa: E402


def score_prospective(db_path: Path = DB_PATH) -> dict:
    if not db_path.exists():
        res = {
            "check": "prospective_prediction_scoring",
            "status": "no_database",
            "n_matured": 0,
            "note": "Run `python -m eval.logger` and `python -m eval.fill_actuals` first.",
        }
        (RESULTS_DIR / "prospective_score.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        return res

    conn = sqlite3.connect(str(db_path))
    rows = conn.execute(
        """SELECT issue_time_ist, valid_time_ist, horizon_min,
                  air_c, rh, city_level_feels_c,
                  actual_air_c, actual_rh, actual_city_feels_c, actual_source
           FROM predictions
           ORDER BY issue_time_ist, horizon_min"""
    ).fetchall()
    conn.close()

    total_logged = len(rows)
    matured = [r for r in rows if r[6] is not None and r[3] is not None]
    if not matured:
        issue_times = sorted({r[0] for r in rows})
        res = {
            "check": "prospective_prediction_scoring",
            "status": "awaiting_maturation",
            "total_logged_rows": total_logged,
            "n_matured": 0,
            "issue_times_logged": len(issue_times),
            "first_issue_ist": issue_times[0] if issue_times else None,
            "last_issue_ist": issue_times[-1] if issue_times else None,
            "note": (
                "Prospective logger has started; predictions have not yet reached their valid_time + "
                "fill_actuals() backfill. Re-run `python -m eval.fill_actuals` and `python -m eval.score_prospective` "
                "after 1-48 hours."
            ),
        }
        (RESULTS_DIR / "prospective_score.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        return res

    # Group by horizon
    by_h: dict[int, list[tuple]] = {}
    for r in matured:
        by_h.setdefault(int(r[2]), []).append(r)

    horizons_out: dict[str, dict] = {}
    for h_min, h_rows in sorted(by_h.items()):
        yt_air = [r[6] for r in h_rows]
        yp_air = [r[3] for r in h_rows]
        yt_feels = [r[8] for r in h_rows]
        yp_feels = [r[5] for r in h_rows]
        a_mae, a_lo, a_hi = bootstrap_paired_ci(yt_air, yp_air, mae)
        a_rmse, _, _ = bootstrap_paired_ci(yt_air, yp_air, rmse)
        f_mae, f_lo, f_hi = bootstrap_paired_ci(yt_feels, yp_feels, mae)
        horizons_out[f"+{h_min}m"] = {
            "n": len(h_rows),
            "air_c_mae": round(a_mae, 3),
            "air_c_mae_ci95": [round(a_lo, 3), round(a_hi, 3)],
            "air_c_rmse": round(a_rmse, 3),
            "air_c_bias": round(bias(yt_air, yp_air), 3),
            "city_feels_mae": round(f_mae, 3),
            "city_feels_mae_ci95": [round(f_lo, 3), round(f_hi, 3)],
        }

    dates = sorted({r[0][:10] for r in matured})
    sources = sorted({r[9] for r in matured if r[9]})
    res = {
        "check": "prospective_prediction_scoring",
        "kind": "prospective_test",
        "label": f"prospective test, {len(matured)} rows, dates {dates[0]} to {dates[-1]}",
        "total_logged_rows": total_logged,
        "n_matured": len(matured),
        "actual_sources": sources,
        "horizons": horizons_out,
    }
    (RESULTS_DIR / "prospective_score.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    print(json.dumps(score_prospective(), indent=2))
