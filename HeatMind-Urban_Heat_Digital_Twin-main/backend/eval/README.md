# ThermoTwin Evaluation & Verification Suite

All scripts live in `backend/eval/` and write raw CSV/JSON outputs and PNG plots
to `backend/eval/results/`. Run all commands from `HeatMind-Urban_Heat_Digital_Twin-main/backend/`
using the backend `.venv` Python.

## 1. Install evaluation dependencies (one-time)

```powershell
.\.venv\Scripts\pip install matplotlib scipy pvlib meteostat pystac-client planetary-computer rasterio
```

## 2. Prospective prediction logger (Task 0)

Start the hourly logger immediately (leave running in a terminal or schedule hourly):

```powershell
# Continuous hourly loop:
.\.venv\Scripts\python.exe -m eval.logger

# Or single run (e.g. Windows Task Scheduler / cron):
.\.venv\Scripts\python.exe -m eval.logger --once
```

Backfill realized observations/analysis values after valid times pass, and score:

```powershell
.\.venv\Scripts\python.exe -m eval.fill_actuals
.\.venv\Scripts\python.exe -m eval.score_prospective
```

## 3. Historical-time runner & verification (Tasks 1–2)

```powershell
.\.venv\Scripts\python.exe -m eval.common --demo 2026-12-15T10:30
.\.venv\Scripts\python.exe -m eval.check_solar
.\.venv\Scripts\python.exe -m unittest eval.test_shadow_geometry -v
.\.venv\Scripts\python.exe -m eval.sensitivity
```

## 4. Retrospective prediction accuracy (Task 3)

```powershell
.\.venv\Scripts\python.exe -m eval.forecast_skill
.\.venv\Scripts\python.exe -m eval.propagation
.\.venv\Scripts\python.exe -m eval.city_feels_skill
.\.venv\Scripts\python.exe -m eval.alert_skill
```

## 5. Landsat 8/9 LST spatial comparison (Task 4)

```powershell
.\.venv\Scripts\python.exe -m eval.landsat_compare
```

## 6. Generate summary tables & plots (Task 5)

```powershell
.\.venv\Scripts\python.exe -m eval.make_report
```
