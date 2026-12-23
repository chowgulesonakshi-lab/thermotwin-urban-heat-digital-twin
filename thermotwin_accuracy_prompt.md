# ThermoTwin: Verification & Prediction-Accuracy Sprint (Agent Prompt)

Paste this whole file into a coding agent (Claude Code, Cursor, etc.) opened at the root of the repo
`chowgulesonakshi-lab/thermotwin-urban-heat-digital-twin`. Today is 2026-12-20. The hackathon
initial submission is in **3 days**.

---

## 1. Your role and goal

You are helping me produce **defensible, honestly-labelled accuracy numbers** for ThermoTwin, an urban
heat digital twin for South Pune (Narhe to Swargate). I am **not in Pune** and have **no field
ground truth**, so everything must use openly available data and the tools the repo already uses
(Python, FastAPI, NumPy, httpx, SQLite, Open-Meteo).

Deliver, in priority order:

1. A **prospective prediction logger**, started immediately (forward predictions cannot be backfilled).
2. **Verification** that the code and geometry are correct (solar position, shadows, sensitivity).
3. **Prediction-accuracy** measurements by forecast horizon, against baselines.
4. A **Landsat land-surface-temperature comparison** for the spatial heat pattern.
5. A **results page, README section and pitch table** that state exactly what each number does and does not prove.

## 2. Repo facts (already verified by reading the code)

Backend root: `HeatMind-Urban_Heat_Digital_Twin-main/backend/`

- `app/services/heat_twin_service.py`: `HeatTwin._compute(when, scenario, temp_delta)` builds a `Frame`
  from a **stateless** formula:
  - `t_surf = air + gain * intensity * (0.25 + 0.75*exposure) + storage*(1-intensity)`
  - `feels = heat_index(air, RH) + 5.6*intensity*exposure + 0.15*(t_surf-air) + anthro + canyon - cooling`
  - `intensity = clearness * sin(elev)^1.15`; `clearness` is measured from shortwave radiation when available,
    else modelled from cloud cover.
  - Constants (5.6, 0.15, 2.2, 2.4, 0.35, 0.09, per-surface `gain`) are hand-tuned and not fitted to data.
  - `frame()` caches by `(scenario, minute-rounded time, temp_delta)`.
- `app/services/prediction_service.py`: `predict(base, horizon_min, scenario, temp_delta)` computes two frames
  (now and now+horizon) and differences them. Horizons 0-180 min; timeline every 15 min. Method label:
  `physics_informed_nowcast`. **The "future" comes only from sun geometry plus the Open-Meteo hourly forecast.**
- `app/services/weather.py`: `weather_service.at(when, scenario, temp_delta)`; fetches Open-Meteo
  (`temperature_2m, relative_humidity_2m, cloud_cover, wind_speed_10m, shortwave_radiation, ...`,
  `past_days=1, forecast_days=2`), linearly interpolates hourly values, falls back to Pune monthly climatology
  (`PUNE_CLIMATE`) or a synthetic `demo` cosine curve. `base_time()` **always uses the live clock**.
- `app/services/solar.py`, `shadow_engine.py`, `svf.py`: sun position, shadow ray-marching, sky-view factor.
- `app/config.py`: `CENTER=(18.4680, 73.8410)`, `BBOX=(18.4300, 73.8200, 18.5060, 73.8620)`, `CELL_M=10`,
  `TZ=IST (UTC+5:30)`, `HIGH_HEAT_C=32.0`, `USE_SVF_CANYON` env flag.
- `app/services/heat_alerts.py`: alert logic (read it before using it for alert-skill scoring).
- Tests live in `backend/tests/` (unittest). Existing prediction tests only cover horizon parsing.
- The README already states that modelled values are not direct measurements and that synthetic sensor
  demos do not establish accuracy. **Keep that honesty.**

## 3. Hard rules (do not break these)

1. **No fabricated numbers.** Every figure must come from a script that I can re-run. Save raw outputs
   (CSV/JSON) next to the plots.
2. **Label every metric** with what it measures: *verification* (code correct vs. a reference algorithm),
   *forecast-input skill* (weather forecast vs. observations), *end-to-end propagation*, or *real-world
   validation* (Landsat). Only the Landsat comparison tests the model against real temperatures; the rest do not.
3. **Never claim feels-like accuracy against Landsat.** Landsat measures surface temperature, not pedestrian
   thermal comfort.
4. If you report bias-removed RMSE, label it **"bias-removed"** next to the number.
5. If "actuals" are Open-Meteo realized/analysis values rather than station observations, say so on every
   table and plot ("model analysis, not independent observation").
6. Do not tune the model after looking at a result and then report that same result as a test.
7. **Verify external API parameters and endpoint names from current official docs before coding**
   (Open-Meteo forecast / historical-forecast / previous-runs / archive / ensemble, Meteostat, Landsat,
   Planetary Computer / Earth Engine). Do not rely on memory for parameter names or band scale factors.
8. Report **n** and, where cheap, a bootstrap 95% CI for every metric. State small samples as small.
9. Keep changes **behind flags / new files**. Do not change the default behaviour of the running app.
10. Write for a 3-day deadline: prefer simple, readable scripts over frameworks.

## 4. Deliverables and layout

Create `backend/eval/` with:

```
backend/eval/
  common.py              # shared helpers: historical weather injection, IST/UTC handling, metrics, bootstrap CI
  logger.py              # Task 0: hourly prospective prediction logger
  fill_actuals.py        # Task 0: fills realized values after valid time
  check_solar.py         # Task 2.1
  test_shadow_geometry.py# Task 2.2 (unittest, analytic cases)
  sensitivity.py         # Task 2.3
  forecast_skill.py      # Task 3.1
  propagation.py         # Task 3.2
  city_feels_skill.py    # Task 3.3
  alert_skill.py         # Task 3.4
  landsat_compare.py     # Task 4
  score_prospective.py   # Task 5.1
  make_report.py         # builds results tables + plots
  results/               # raw CSV/JSON + PNG plots
RESULTS.md               # human-readable results with limitations
```

Add a short `backend/eval/README.md` with the exact commands to reproduce everything.

## 5. Tasks (in order)

### Task 0: Prospective logger (DO THIS FIRST, ~1 h)

Goal: collect real forward predictions for the next ~48-60 h so there is genuine prospective data at submission.

- `logger.py`: every hour (loop with sleep, or cron-friendly single run), call the twin for horizons
  +30, +60, +120, +180 min. Store to SQLite (`eval/results/prospective.sqlite3`) or CSV, one row per
  (issue_time, horizon): `issue_time_ist`, `valid_time_ist`, `horizon_min`, forecast `air_c`, `rh`,
  `cloud`, `wind`, `shortwave`, twin `city_level_feels_c`, `street_mean_c`, `street_max_c` (p99),
  `pct_shaded`, `pct_above_high`, `weather_source`, `stale`.
- It must tolerate network failures (log the error, continue; record `weather_source`).
- Must work from outside Pune (it queries Pune coordinates).
- `fill_actuals.py`: after each `valid_time`, fetch the realized value. Prefer Meteostat station
  observations for Pune if coverage exists; otherwise Open-Meteo realized/analysis values. Store the
  `actual_source` column. Compute realized heat index from observed T and RH using the repo's
  `heat_index_c`.
- Tell me exactly how to leave it running (laptop awake, or free-tier VM) and how to confirm it's logging.

### Task 1: Historical-time runner (~2-3 h)

- Add an **optional** `when` override and an **injectable hourly weather series** so the twin can be run at
  any past timestamp with any weather (forecast or observed). Do this via new code in `eval/common.py`
  (subclass or wrapper of `WeatherService`) rather than editing `weather.py`'s default path; if a tiny hook
  in the repo is unavoidable, keep it backward compatible and flagged.
- Provide `run_frame(when_ist, weather_series) -> Frame` and a bulk helper.
- Done when: `python -m eval.common --demo 2026-12-15T10:30` prints street mean / p99 / % shaded.

### Task 2: Verification (code correctness; no external ground truth)

**2.1 Solar position** (`check_solar.py`, ~1 h): compare `solar.py` to `pvlib` (or NOAA algorithm) for about
1,000 timestamps spread over a year at `CENTER`. Report mean and max error in degrees for elevation and
azimuth, and any timezone/day-boundary issues.

**2.2 Shadow geometry** (`test_shadow_geometry.py`, ~3 h): synthetic zones with a flat-roof box of height *h*;
shadow length must equal `h / tan(elevation)` in the correct azimuth direction. 5-10 analytic cases
(different heights, elevations, azimuths). Report length error in metres relative to cell size. *Optional:*
compare the real zone's shadow mask against `pybdshadow` on the same footprints and report IoU.

**2.3 Sensitivity table** (`sensitivity.py`, ~2 h): at 3 representative times (morning, noon, late
afternoon) vary one input at a time (air temp +/-2 C, RH +/-15 points, wind 0 to 5 m/s, cloud 0 to 100%,
canopy removed, SVF canyon on/off) and report change in mean street feels and p99. Flag any direction that
is physically wrong (for example, more wind should not warm, more cloud should not raise solar load).

### Task 3: Prediction accuracy (the core)

All scored over about 3-4 weeks of December 2026 unless data is unavailable; state the exact date range used.

**3.1 Retrospective forecast skill** (`forecast_skill.py`, ~3-4 h): use Open-Meteo's archived-forecast /
previous-runs API (check the docs for the right endpoint and variables) so that the forecast value for a
valid time is the one that was *issued earlier*, not a hindcast. For each horizon (+30m, +1h, +2h, +3h) and
for air temperature and RH, report MAE, RMSE and bias against observations, and against two baselines:
**persistence** (latest observation held) and **hour-of-day climatology**. Compare 2-3 available weather models
if the API supports it and name the best. Break out by time of day (morning, midday, afternoon, evening).

**3.2 Error propagation to street level** (`propagation.py`, ~3 h): for a set of test times, run the twin
(a) with *forecast* weather and (b) with *observed/analysis* weather for the same valid time. Report the
difference in mean street feels, p99 feels and `pct_above_high` per horizon. This quantifies how much of
street-level error is inherited from the weather forecast, and whether the twin amplifies it.

**3.3 City-level feels and direction of change** (`city_feels_skill.py`, ~2 h): compare the twin's
`city_level_feels_c` forecast with heat index computed from observed T and RH, per horizon (MAE/RMSE vs
persistence). Also report **directional accuracy** of `predict()`'s change (warming vs cooling over the
horizon vs what was observed) and MAE of the delta.

**3.4 Heat-alert skill** (`alert_skill.py`, ~2 h): treat exceedance of `HIGH_HEAT_C` (32 C feels-like) as a
binary event. Per horizon, report hit rate (recall), false-alarm rate, precision, F1, and the same for
persistence. Read `heat_alerts.py` first and, if it uses different thresholds, score those too. Note the event
base rate (December may have few exceedances; if events are very rare, say so and add a lower diagnostic
threshold clearly labelled as such).

### Task 4: Landsat spatial comparison (the one real-world check, ~4-5 h)

- Find **2-3 cloud-free Landsat 8/9 Collection 2 Level-2 scenes** over the BBOX from the last 1-2 months
  (Microsoft Planetary Computer or Google Earth Engine; both free). Record acquisition UTC time and convert to IST.
- Verify the surface-temperature band, scale factor/offset and QA masking from the official docs; mask clouds,
  shadows and water; convert to Celsius.
- For each scene run the twin at the overpass time with that day's observed weather (and, as a second pass,
  with a forecast issued 1h, 2h and 3h earlier for the +horizon comparison), take `t_surface` on **non-building**
  cells only, and aggregate to the satellite grid (about 100 m thermal resolution).
- Report Pearson and Spearman r, RMSE, mean bias, and **bias-removed RMSE (labelled)** per scene, plus a
  scatter plot and side-by-side maps. State n (pixels) and number of scenes (small).
- *Optional:* Sentinel-2 NDVI vs the repo's canopy layer correlation.
- *Stretch (only if everything else is done):* fit one multiplier per surface class for `gain` on one scene and
  test on another; report held-out RMSE before and after. Keep it behind a flag; do not make it the default.

### Task 5: Prospective scoring and packaging

**5.1** `score_prospective.py`: after the logger has run, score MAE/RMSE per horizon against persistence for
the hours collected. Label it "prospective test, N hours, dates X to Y".

**5.2 (optional, ~2 h)** Uncertainty: use Open-Meteo's ensemble API to build 10-90% bands for air temperature
and report empirical coverage. Skip if time is short.

**5.3** `make_report.py` and `RESULTS.md`: one summary table (check, reference, metric, n, what it supports),
plus plots: modelled-vs-Landsat scatter, forecast error vs horizon with baselines, propagation chart, alert skill.

**5.4** README: add a "Verification and prediction skill" section stating what was checked against what,
what has *not* been done (street-level ground truth, ML residual model, monsoon season), and the dates and
sample sizes covered.

**5.5** A one-slide pitch table: three columns (check / reference / result).

## 6. Priority if time runs short

Do in this order and stop when time is up:
**Task 0 (logger)** -> **Task 1** -> **3.1** -> **3.2** -> **3.4** -> **3.3** -> **2.1/2.2** -> **Task 4** -> **2.3** -> **5.x packaging**.
Packaging (5.3-5.5) must get at least a few hours regardless; never leave it for the last hour.

## 7. How to claim results (use this wording style)

Allowed:
- "Solar position agrees with pvlib to within X degrees (n = 1,000 timestamps)."
- "Open-Meteo forecast air-temperature MAE at +1/+2/+3 h is A/B/C C versus persistence D/E/F C (N hours, dates)."
- "Street-level mean feels-like error attributable to weather-forecast error is X C at +3 h."
- "Modelled surface temperature has Spearman r = X against Landsat LST (n scenes = 2, pixels = N)."

Not allowed:
- "Accurate to X C" for feels-like temperature.
- Any accuracy number without n, date range and reference source.
- Calling verification checks "validation".

Standing limitation statements to include verbatim in RESULTS.md: street-level ground truth is not yet
available; the model's coefficients are hand-set and not yet calibrated; results cover one season in one
corridor; "actuals" that are model-analysis are labelled as such.

## 8. Before you start

1. Read the files listed in section 2 and `heat_alerts.py`, then confirm the interfaces above still match.
2. Check network access to Open-Meteo (forecast, historical-forecast / previous-runs, archive, ensemble),
   Meteostat and the Landsat source from my machine; report what is blocked.
3. Ask me at most **one** clarifying question, only if something blocks progress. Otherwise state assumptions
   in one line and proceed.
4. Start with Task 0 and tell me how to launch the logger before doing anything else.
5. After each task, show the command to reproduce it and the key numbers, with n.
