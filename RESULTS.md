# ThermoTwin Verification & Prediction-Accuracy Results

All numbers below are produced directly by the reproducible scripts in
[backend/eval/](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/README.md) with raw CSV/JSON outputs and plots saved in
[backend/eval/results/](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/).

> **Standing Limitations:**
> - Street-level ground truth is not yet available.
> - The model's coefficients are hand-set and not yet calibrated.
> - Results cover one season (Nov–Dec 2026) in one corridor (South Pune: Narhe to Swargate).
> - "Actuals" that are model-analysis are labelled as such (`Open-Meteo model analysis, not independent station observation`).

---

## 1. Summary & One-Slide Pitch Table

| Check | Reference | Result | Kind / What It Supports |
|---|---|---|---|
| **Solar position** (`check_solar.py`) | `pvlib` SPA (`n = 1,000` timestamps over 2026) | Mean elev error `0.15°` (max `0.80°`), daytime az error `0.43°` (`n = 497`) | *Verification* — code matches reference solar geometry |
| **Shadow geometry** (`test_shadow_geometry.py`) | Analytic `h / tan(elev)` (`n = 8` box cases) | Mean raster length error `3.23 m` (`10 m` cell); polygon error `<= 0.04 m` | *Verification* — ray-marching & polygons match analytic geometry |
| **Sensitivity sanity** (`sensitivity.py`) | Physical sign expectation (`n = 24` cases) | `24/24` perturbations physically valid (`any_physically_wrong = False`) | *Verification* — no sign inversions in T, RH, wind, cloud, canopy |
| **Air-temp forecast skill** (`forecast_skill.py`) | Open-Meteo model analysis (not independent station obs; `2026-11-23` to `2026-12-20`, `n = 666` h) | Best NWP (`ecmwf_ifs025` day0) MAE `1.24 / 1.24 / 1.24°C` vs persistence `1.04 / 2.03 / 2.98°C` at `+1/+2/+3 h` | *Forecast-input skill* — NWP input beats persistence at `+2/+3 h` & climatology (`3.81°C`) at all horizons |
| **City-level feels & direction** (`city_feels_skill.py`) | Heat index of Open-Meteo model analysis (`2026-11-23` to `2026-12-20`, `n = 666` h) | MAE `1.19°C` (`+1 h`), `1.19°C` (`+3 h`); directional accuracy `93.2%–95.2%` | *Forecast-input skill* — city-level warming/cooling direction & magnitude |
| **Weather-to-street propagation** (`propagation.py`) | Twin driven by Open-Meteo analysis (`n = 112` frames, `09/12/15/18 IST`) | Street-mean feels MAE `0.64°C` (`0.965x` city error); p99 MAE `0.64°C` | *End-to-end propagation* — twin does not amplify weather forecast error |
| **Heat-alert exceedance** (`alert_skill.py`) | Heat index of Open-Meteo analysis (`2026-11-23` to `2026-12-20`, `n = 666` h) | `HIGH_HEAT_C (32°C)`: `0/666` events in mild Dec (`FAR=0.0`); Senior (`29.5°C`, `n_events=72`): `F1 = 0.887` vs persistence `0.347` at `+3 h` | *Forecast-input skill* — exceedance skill for senior threshold |
| **Landsat 8/9 LST spatial pattern** (`landsat_compare.py`) | Landsat 8/9 C2 L2 `ST_B10` (`100 m` non-building, `n_scenes = 3`, `n = 10,281` pixels) | Spearman `r = 0.56`, Pearson `r = 0.57`, RMSE `3.99°C`, bias `+2.87°C`, **bias-removed RMSE `2.78°C`** | *Real-world validation* — surface temperature spatial pattern (does **not** validate pedestrian feels-like) |
| **Prospective logger** (`logger.py`, `score_prospective.py`) | Open-Meteo analysis / Meteostat | Started `2026-12-21T20:52+05:30` (`4` rows logged, awaiting maturation) | *Prospective test* — live forward-only audit |

---

## 2. Verification (Code & Geometry Correctness)

> **Note:** Verification checks confirm code and geometric correctness against reference algorithms; they are **not** real-world validation.

- **Solar Position (`check_solar.py`)**: Compared `solar_position()` against `pvlib.solarposition.get_solarposition` across `n = 1,000` timestamps in 2026 at `CENTER (18.4680, 73.8410)` plus 4 IST/UTC day/year boundary checks. Mean apparent-elevation error: `0.1507°` (max `0.7983°`); daytime azimuth mean error (`n = 497`): `0.4289°`.
- **Shadow Geometry (`test_shadow_geometry.py`)**: Tested `8` analytic flat-roof box cases (`h = 12–30 m`, `elev = 20–60°`, `az = 0–315°`). Raster `sun_exposure()` shadow length matched `(h - 1.6 m) / tan(elev)` with mean error `3.23 m` (max `11.17 m` on diagonal, within `1.5x` of the `10 m` cell size); vector `building_shadow_polygons()` matched `h / tan(elev)` within `0.04 m`.
- **Sensitivity Sanity (`sensitivity.py`)**: Tested `24` one-at-a-time perturbations across `09:00`, `12:30`, and `16:30 IST`. All `24/24` moved in the physically expected direction (`air_temp ±2°C`, `RH ±15%`, `wind 0→5 m/s`, `cloud 0→100%`, canopy removal, SVF canyon toggle).

---

## 3. Prediction Skill & Error Propagation (`2026-11-23` to `2026-12-20`)

All retrospective forecast metrics below compare Open-Meteo `previous-runs-api` daily `00:00 UTC` runs (`day0`: `0–23 h` lead; `prev_day1`: `24–47 h` lead) against **Open-Meteo model analysis (not independent station observation)** over `n = 666` hours.

### 3.1 Air Temperature & RH Forecast-Input Skill (`forecast_skill.py`)

Model comparison (`day0` air temperature MAE across horizons):
- `ecmwf_ifs025`: **`1.236°C`** (best)
- `gfs_seamless`: `1.330°C`
- `icon_seamless`: `2.503°C`

| Horizon | `ecmwf_ifs025` day0 Air MAE [95% CI] | Persistence Air MAE [95% CI] | Climatology Air MAE | `ecmwf_ifs025` day0 RH MAE | Persistence RH MAE |
|---|---|---|---|---|---|
| `+30m` | `1.23°C` `[1.15, 1.32]` | `0.52°C` `[0.49, 0.56]` | `3.81°C` | `5.8%` | `2.1%` |
| `+60m` | `1.24°C` `[1.16, 1.32]` | `1.04°C` `[0.97, 1.11]` | `3.82°C` | `5.9%` | `4.1%` |
| `+120m` | `1.24°C` `[1.16, 1.32]` | `2.03°C` `[1.91, 2.15]` | `3.81°C` | `5.9%` | `7.9%` |
| `+180m` | `1.24°C` `[1.16, 1.32]` | `2.98°C` `[2.81, 3.16]` | `3.81°C` | `5.9%` | `11.5%` |

![Forecast Skill vs Baselines](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/forecast_skill_horizon.png)

### 3.2 Weather-to-Street Error Propagation (`propagation.py`)

Comparing `HeatTwin` driven by `ecmwf_ifs025` forecast vs `HeatTwin` driven by Open-Meteo analysis at the same valid times (`n = 112` frames at `09:00, 12:00, 15:00, 18:00 IST`):
- **Day-0 NWP (`0–23 h` lead)**: City-level feels MAE `0.664°C` `[0.554, 0.795]`; street-mean feels MAE `0.641°C` `[0.540, 0.748]` (amplification `0.965x`); street-p99 feels MAE `0.635°C` (`0.956x`); `pct_above_high` MAE `2.26%`.
- **Previous-Day-1 NWP (`24–47 h` lead)**: City-level feels MAE `0.704°C`; street-mean feels MAE `0.691°C` (`0.982x`); street-p99 feels MAE `0.685°C` (`0.973x`).

![Propagation Chart](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/propagation_chart.png)

### 3.3 City-Level Feels & Directional Change (`city_feels_skill.py`)

- City-level feels-like MAE (`ecmwf_ifs025` day0 vs analysis heat index, `n = 666`): `1.17°C` (`+30m`), `1.19°C` (`+1h`), `1.19°C` (`+2h`), `1.19°C` (`+3h`) vs persistence `0.48 / 0.97 / 1.91 / 2.80°C`.
- Directional accuracy (warming vs cooling sign match): `93.2%` (`+30m`), `93.2%` (`+1h`), `92.8%` (`+2h`), `95.2%` (`+3h`). Delta MAE: `0.20 / 0.39 / 0.62 / 0.72°C`.

### 3.4 Heat-Alert Exceedance Skill (`alert_skill.py`)

- `HIGH_HEAT_C (32.0°C)`: `0/666` observed exceedances in mild Dec 2026 (`FAR = 0.000` for NWP).
- `senior_caution (29.5°C)` (operational `+2.5°C` persona shift in `heat_alerts.py`, `72/666` events = `10.8%` base rate): NWP `F1 = 0.885–0.887` (`recall = 0.806–0.819`, `precision = 0.967–0.983`, `FAR = 0.002–0.003`) vs persistence `0.861 -> 0.347` at `+3 h`.
- `DIAGNOSTIC_28C (28.0°C, diagnostic threshold for mild season only, 23.7% base rate)`: NWP `F1 = 0.924–0.931` vs persistence `0.921 -> 0.525` at `+3 h`.

![Alert Skill Chart](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/alert_skill_chart.png)

---

## 4. Real-World Spatial Check: Landsat 8/9 LST (`landsat_compare.py`)

Compared ThermoTwin `t_surface` (non-building, non-water cells aggregated to `100 m`) against 3 cloud-free Landsat 8/9 Collection 2 Level-2 `ST_B10` scenes (`QA_PIXEL` clouds, cloud shadows, snow, and water masked) over the South Pune BBOX (`n_scenes = 3`, `n = 10,281` 100 m pixels):

| Scene | Overpass (IST) | Cloud | `n` pixels | Pearson `r` | Spearman `r` | RMSE | Mean Bias (Twin − LST) | **Bias-removed RMSE** |
|---|---|---|---|---|---|---|---|---|
| `LC09_L2SP_147047_20261210_02_T1` | `2026-12-10 10:58` | `0.01%` | `3,414` | `0.348` | `0.386` | `4.88°C` | `+4.15°C` | **`2.56°C`** |
| `LC08_L2SP_147047_20261202_02_T1` | `2026-12-02 10:58` | `0.27%` | `3,429` | `0.363` | `0.398` | `3.66°C` | `+2.55°C` | **`2.63°C`** |
| `LC09_L2SP_147047_20261108_02_T1` | `2026-11-08 10:58` | `0.00%` | `3,438` | `0.499` | `0.491` | `3.25°C` | `+1.90°C` | **`2.64°C`** |
| **Pooled (3 scenes)** | — | — | **`10,281`** | **`0.572`** | **`0.560`** | **`3.99°C`** | **`+2.87°C`** | **`2.78°C`** |

> **Important:** Landsat `ST_B10` measures land surface temperature, **not** pedestrian feels-like thermal comfort. The `+2.87°C` positive bias reflects uncalibrated hand-set surface `gain` coefficients in `HeatTwin._compute()`.

![Landsat Scatter](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/landsat_scatter.png)
![Landsat Spatial Maps](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/landsat_maps.png)
