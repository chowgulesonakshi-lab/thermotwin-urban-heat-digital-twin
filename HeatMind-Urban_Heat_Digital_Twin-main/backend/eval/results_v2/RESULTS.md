# ThermoTwin Evaluation Results (v2 — Station-Verified, Zero Look-Ahead)

Generated automatically by `python -m eval.run_all` from `HeatMind-Urban_Heat_Digital_Twin-main/backend/`.
Previous v1 outputs are preserved verbatim in `HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results_v1/`.

## Status of Sections 1–5

- **Section 1 (Station observations as actuals):** PASS — IMD Poona / Shivajinagar (WMO `43063`, `7.32 km` from zone center), raw Ogimet SYNOP `AAXX` reports, no model-fill/interpolation, RH derived from T & Td. *(VAPO audited and unusable: 1 report in IEM ASOS for Apr–Dec 2026.)*
- **Section 2 (Forecasts as issued + anti-leakage test):** PASS — Open-Meteo Single Runs API (`00Z`/`12Z`, conservative per-model publication delays); `eval/test_no_leakage.py` verified 0 leakage violations. Half-hour (`+30m`) values linearly interpolated from hourly forecasts and flagged per row.
- **Section 3 (Hot season + full Apr–Dec 2026):** PASS — `Apr–May`, `Jun–Sep`, `Oct–Dec`, and `Overall` reported with `n`; model picked on earlier 70% of each season, evaluated on later 30%.
- **Section 4a (Station bias correction):** PASS — `eval/forecast_bias.py` completed; `FORECAST_BIAS_CORRECTION` default recommendation: `True`.
- **Section 4b (SOLWEIG comparison):** NOT AVAILABLE — Both umep-solweig (2026.0.1) and solweig-gpu (2.0.1) require native GDAL/osgeo bindings, which have no cp314 Windows wheel and require OSGeo4W/conda/QGIS not present on this machine.
- **Section 5 (Landsat tidy + hot-season scenes):** PASS — Per-scene stats lead; pooled correlation explicitly labelled as mixing day-to-day + spatial variance; warm bias cause stated as a hypothesis.

## Old (v1) vs New (v2) Headline Numbers

| Metric | v1 (Open-Meteo analysis, Nov–Dec) | v2 (WMO 43063 SYNOP, Apr–Dec 2026) | Why It Changed |
|---|---|---|---|
| Best model (`+1/+2/+3h` air MAE) | `ecmwf_ifs025`: `1.24/1.238/1.236°C` | `icon_seamless` (`test_30`): `1.155/1.155/1.187°C` | v1 used fixed `day0` stitched analysis with look-ahead; v2 uses Single Runs (pub-delay gated) vs real station reports across 3 seasons. |
| City feels-like MAE (`+3h`) | `1.187°C` (dir `95.2%`) | `1.45°C` (dir `89.7%`) | Real station T/Td-derived heat index vs published Single Runs over 9 months (city-level ref, not street truth). |
| Alert `32°C` (`+3h` F1) | `0/666` events (n/a) | Apr–May: `F1=0.897` (`189/470` events) | Adding hot season (Apr–May 2026) provides real `32°C` exceedances. |
| Alert `29.5°C` Senior (`+3h` F1) | `0.887` (`n=666`) | `0.799` (`652/2043` events) | Real station heat index over Apr–Dec 2026. |
| Propagation street-mean MAE / amp | `0.641°C` (`0.965x`) | `2.148°C` (`1.447x`) | Driven by real station weather vs `+3h` published Single Run across Apr–Dec (`n=170` frames). |
| Landsat per-scene Spearman `r` (mean) | `0.425` (`3` Nov–Dec scenes) | `0.49` (`7` scenes incl. Apr–May) | Added hot-season cloud-free scenes; leads with per-scene values instead of pooled correlation. |

## 1. Station Observations & Coverage

- **Primary station:** `IMD Poona / Shivajinagar` (WMO `43063`, `18.5333°N, 73.85°E`, elev `555 m`, **`7.32 km`** from South Pune zone center).
- **Source & RH:** Ogimet SYNOP AAXX archive (raw station reports, no model-filled or interpolated values). Derived from dry-bulb T (1snTTT) and dewpoint Td (2snTdTdTd) via Magnus-Tetens.
- **Overall coverage:** `2058/2136` 3-hourly slots (`96.3%`, `78` missing; gaps not filled).
- **VAPO (Pune Airport) audit:** `18.5821°N, 73.9197°E` (`15.16 km`) — IEM ASOS Apr–Dec 2026: `1` report; Ogimet `43064`: `0`; NOAA GHCNh 2026: `9`; Meteostat `model=False`: `1` -> **unusable**.

| Month | Observed Air T | Observed RH | Expected 3h Slots | Missing | Coverage |
|---|---|---|---|---|---|
| `2026-04` | `238` | `238` | `239` | `1` | `99.6%` |
| `2026-05` | `243` | `243` | `248` | `5` | `98.0%` |
| `2026-06` | `236` | `236` | `240` | `4` | `98.3%` |
| `2026-07` | `228` | `228` | `248` | `20` | `91.9%` |
| `2026-08` | `240` | `239` | `248` | `8` | `96.8%` |
| `2026-09` | `235` | `235` | `240` | `5` | `97.9%` |
| `2026-10` | `244` | `244` | `248` | `4` | `98.4%` |
| `2026-11` | `237` | `237` | `240` | `3` | `98.8%` |
| `2026-12` | `157` | `157` | `185` | `28` | `84.9%` |

| IST Hour | Observed | Expected | Missing | Coverage |
|---|---|---|---|---|
| `02:30 IST` | `251` | `267` | `16` | `94.0%` |
| `05:30 IST` | `255` | `267` | `12` | `95.5%` |
| `08:30 IST` | `258` | `267` | `9` | `96.6%` |
| `11:30 IST` | `258` | `267` | `9` | `96.6%` |
| `14:30 IST` | `257` | `267` | `10` | `96.3%` |
| `17:30 IST` | `260` | `267` | `7` | `97.4%` |
| `20:30 IST` | `260` | `267` | `7` | `97.4%` |
| `23:30 IST` | `259` | `267` | `8` | `97.0%` |

## 2. Forecast Skill (Open-Meteo Single Runs API, Publication-Delay Gated)

- **v1 `day0` audit:** CONFIRMED BUG in v1 forecast_skill.py: previous-runs-api `temperature_2m_{m}` (day0) is a single fixed daily 00:00 UTC stitched series independent of issue time T, so +30m/+60m/+120m/+180m evaluated the exact same forecast series (identical MAE 1.24 C) and included look-ahead bias prior to run publication.
- **Publication delays enforced:** `{'ecmwf_ifs025': 6.5, 'ecmwf_ifs': 6.5, 'gfs_seamless': 4.5, 'icon_seamless': 4.0}` (hours after UTC init).
- **Half-hour note:** Open-Meteo Single Runs provides hourly outputs; +30m (and any off-hour) values are linearly interpolated between bounding hourly values (0 rows flagged).
- **Saved rows:** `65494` rows in `forecast_skill_rows.csv` (verified leak-free by `eval/test_no_leakage.py`).

### Model Selection (Earlier 70% `train_70` → Held-Out Later 30% `test_30`)

| Season | Chosen (`train_70`) | `ecmwf_ifs025` (`test_30`) | `gfs_seamless` (`test_30`) | `icon_seamless` (`test_30`) | `ecmwf_ifs` (`test_30`) |
|---|---|---|---|---|---|
| Apr–May 2026 (hot/pre-monsoon) | **`icon_seamless`** | `1.872°C` | `1.15°C` | `1.352°C` | `1.622°C` |
| Jun–Sep 2026 (monsoon) | **`icon_seamless`** | `1.652°C` | `1.784°C` | `1.085°C` | `1.375°C` |
| Oct–Dec 2026 (post-monsoon/cool) | **`icon_seamless`** | `1.49°C` | `2.023°C` | `1.133°C` | `2.559°C` |
| Overall (Apr–Dec 2026) | **`icon_seamless`** | `1.653°C` | `1.71°C` | `1.163°C` | `1.8°C` |

### Held-Out (`test_30`) Air Temp MAE vs Causal Baselines

| Season | Horizon | Chosen Model MAE (`n`) | Persistence MAE | Causal Climatology MAE | Chosen RH MAE |
|---|---|---|---|---|---|
| `apr_may` | `+30m` | `icon_seamless`: `1.344°C` (`n=145`) | `2.821°C` (`n=145`) | `1.392°C` (`n=145`) | `7.677%` |
| `apr_may` | `+60m` | `icon_seamless`: `1.344°C` (`n=145`) | `2.821°C` (`n=145`) | `1.392°C` (`n=145`) | `7.677%` |
| `apr_may` | `+120m` | `icon_seamless`: `1.344°C` (`n=145`) | `2.821°C` (`n=145`) | `1.392°C` (`n=145`) | `7.677%` |
| `apr_may` | `+180m` | `icon_seamless`: `1.376°C` (`n=145`) | `2.821°C` (`n=145`) | `1.392°C` (`n=145`) | `7.559%` |
| `jun_sep` | `+30m` | `icon_seamless`: `1.079°C` (`n=282`) | `1.774°C` (`n=282`) | `2.199°C` (`n=282`) | `5.501%` |
| `jun_sep` | `+60m` | `icon_seamless`: `1.079°C` (`n=282`) | `1.774°C` (`n=282`) | `2.199°C` (`n=282`) | `5.501%` |
| `jun_sep` | `+120m` | `icon_seamless`: `1.079°C` (`n=282`) | `1.774°C` (`n=282`) | `2.199°C` (`n=282`) | `5.501%` |
| `jun_sep` | `+180m` | `icon_seamless`: `1.104°C` (`n=282`) | `1.774°C` (`n=282`) | `2.199°C` (`n=282`) | `5.606%` |
| `oct_dec` | `+30m` | `icon_seamless`: `1.122°C` (`n=192`) | `3.969°C` (`n=183`) | `4.309°C` (`n=192`) | `6.653%` |
| `oct_dec` | `+60m` | `icon_seamless`: `1.122°C` (`n=192`) | `3.969°C` (`n=183`) | `4.309°C` (`n=192`) | `6.653%` |
| `oct_dec` | `+120m` | `icon_seamless`: `1.122°C` (`n=192`) | `3.969°C` (`n=183`) | `4.309°C` (`n=192`) | `6.653%` |
| `oct_dec` | `+180m` | `icon_seamless`: `1.167°C` (`n=192`) | `4.2°C` (`n=191`) | `4.309°C` (`n=192`) | `6.803%` |
| `overall` | `+30m` | `icon_seamless`: `1.155°C` (`n=619`) | `2.681°C` (`n=610`) | `2.664°C` (`n=619`) | `6.368%` |
| `overall` | `+60m` | `icon_seamless`: `1.155°C` (`n=619`) | `2.681°C` (`n=610`) | `2.664°C` (`n=619`) | `6.368%` |
| `overall` | `+120m` | `icon_seamless`: `1.155°C` (`n=619`) | `2.681°C` (`n=610`) | `2.664°C` (`n=619`) | `6.368%` |
| `overall` | `+180m` | `icon_seamless`: `1.187°C` (`n=619`) | `2.77°C` (`n=618`) | `2.664°C` (`n=619`) | `6.434%` |

![Forecast Skill by Season](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/forecast_skill_horizon.png)

## 3. City-Level Feels-Like, Alerts & Propagation (`city-level reference, not street truth`)

Model evaluated: **`icon_seamless`** (overall `train_70` winner).

| Season | Horizon | `n` | NWP Feels MAE | Persistence MAE | Dir. Accuracy | Dir. Acc (`|Δ|≥0.3°C`) |
|---|---|---|---|---|---|---|
| `apr_may` | `+60m` | `471` | `1.445°C` | `3.367°C` | `95.5%` | `96.5%` |
| `apr_may` | `+180m` | `470` | `1.512°C` | `3.355°C` | `95.3%` | `96.3%` |
| `jun_sep` | `+60m` | `934` | `1.48°C` | `1.983°C` | `84.5%` | `90.4%` |
| `jun_sep` | `+180m` | `936` | `1.492°C` | `1.989°C` | `84.5%` | `90.2%` |
| `oct_dec` | `+60m` | `629` | `1.331°C` | `3.468°C` | `93.2%` | `94.6%` |
| `oct_dec` | `+180m` | `637` | `1.343°C` | `3.541°C` | `93.2%` | `94.7%` |
| `overall` | `+60m` | `2034` | `1.426°C` | `2.763°C` | `89.7%` | `93.3%` |
| `overall` | `+180m` | `2043` | `1.45°C` | `2.788°C` | `89.7%` | `93.2%` |

### Heat-Alert Exceedance Skill (`32.0°C` & Senior `29.5°C`)

| Threshold | Season | `+180m` Events / `n` | NWP F1 (Recall / FAR) | Persistence F1 |
|---|---|---|---|---|
| 32.0°C (HIGH_HEAT_C) | `apr_may` | `189/470` | `0.897` (`0.852` / `0.032`) | `0.697` |
| 32.0°C (HIGH_HEAT_C) | `jun_sep` | `107/936` | `0.679` (`0.533` / `0.005`) | `0.523` |
| 32.0°C (HIGH_HEAT_C) | `oct_dec` | `70/637` | `0.526` (`0.357` / `0.0`) | `0.486` |
| 32.0°C (HIGH_HEAT_C) | `overall` | `366/2043` | `0.781` (`0.664` / `0.008`) | `0.606` |
| 29.5°C (Senior Caution) | `apr_may` | `268/470` | `0.899` (`0.851` / `0.054`) | `0.782` |
| 29.5°C (Senior Caution) | `jun_sep` | `225/936` | `0.667` (`0.507` / `0.004`) | `0.631` |
| 29.5°C (Senior Caution) | `oct_dec` | `159/637` | `0.779` (`0.642` / `0.002`) | `0.602` |
| 29.5°C (Senior Caution) | `overall` | `652/2043` | `0.799` (`0.681` / `0.011`) | `0.686` |

![Alert Skill Chart](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/alert_skill_chart.png)

### Weather-to-Street Propagation

| Season | `n` Frames | City Feels MAE | Street-Mean MAE (Amp) | Street-p99 MAE (Amp) |
|---|---|---|---|---|
| `apr_may` | `40` | `1.018°C` | `1.268°C` (`1.246x`) | `1.453°C` (`1.427x`) |
| `jun_sep` | `79` | `1.766°C` | `2.848°C` (`1.613x`) | `3.31°C` (`1.874x`) |
| `oct_dec` | `51` | `1.414°C` | `1.753°C` (`1.24x`) | `1.955°C` (`1.383x`) |
| `overall` | `170` | `1.484°C` | `2.148°C` (`1.447x`) | `2.466°C` (`1.662x`) |

![Propagation Chart](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/propagation_chart.png)

## 4. Station Bias Correction & SOLWEIG Comparison

### Station Bias Correction (`eval/forecast_bias.py`, model `icon_seamless`)
> WMO 43063 is 7.32 km outside the Narhe-Swargate corridor; this corrects regional NWP bias, not street-level differences.

| Variable | Best `α` (`train_70`) | `n_test_30` | MAE Before → After | Bias Before → After | Improved? |
|---|---|---|---|---|---|
| `air_c` | `0.1` | `1843` | `1.28` → `0.996` (`-0.284`) | `-0.579` → `+0.000` | **`True`** |
| `rh` | `0.1` | `1842` | `8.118` → `6.544` (`-1.575`) | `-2.221` → `-0.161` | **`True`** |

- **`FORECAST_BIAS_CORRECTION` default:** `True` (enabled only because held-out `air_c` MAE improved).

### SOLWEIG Model Comparison (`eval/solweig_benchmark.py`)
- **Status:** **`not_available`** — Both umep-solweig (2026.0.1) and solweig-gpu (2.0.1) require native GDAL/osgeo bindings, which have no cp314 Windows wheel and require OSGeo4W/conda/QGIS not present on this machine.
  - `umep_solweig_import`: `ModuleNotFoundError("No module named 'umep_solweig'")`
  - `gdal_binary_wheel_check`: `pip install --no-deps --only-binary=:all: gdal -> ERROR: Could not find a version that satisfies the requirement gdal (from versions: none) / ERROR: No matching distribution found for gdal (Windows cp314)`
  - `solweig_gpu_runtime_audit`: `solweig-gpu==2.0.1 omits gdal from install_requires, but imports osgeo/gdal at runtime in solweig_gpu/{preprocessor,shadow,solweig,utci_process,walls_aspect}.py`
  - `system_tools_check`: `where.exe conda qgis mamba -> not found; C:\OSGeo4W -> False; C:\Program Files\QGIS* -> False`

## 5. Landsat 8/9 Surface Temperature Comparison (`eval/landsat_compare.py`)

Per-scene values (primary spatial assessment; `100 m` non-building, non-water pixels):

| Scene | Overpass (IST) | Cloud | `n` | Pearson `r` | Spearman `r` | RMSE | Bias (Twin − LST) | Bias-removed RMSE |
|---|---|---|---|---|---|---|---|---|
| `LC09_L2SP_147047_20260414_02_T1` | `2026-04-14T10:57` | `0.0%` | `3438` | `0.532` | `0.542` | `3.248°C` | `-0.50°C` | `3.209°C` |
| `LC09_L2SP_147047_20260430_02_T1` | `2026-04-30T10:57` | `0.07%` | `3438` | `0.474` | `0.483` | `3.369°C` | `+0.22°C` | `3.361°C` |
| `LC09_L2SP_147047_20260516_02_T1` | `2026-05-16T10:57` | `1.56%` | `3438` | `0.495` | `0.499` | `4.259°C` | `-2.64°C` | `3.341°C` |
| `LC09_L2SP_147047_20261007_02_T1` | `2026-10-07T10:57` | `0.06%` | `3438` | `0.645` | `0.632` | `2.759°C` | `-1.01°C` | `2.568°C` |
| `LC09_L2SP_147047_20261108_02_T1` | `2026-11-08T10:57` | `0.0%` | `3438` | `0.499` | `0.491` | `3.252°C` | `+1.90°C` | `2.64°C` |
| `LC08_L2SP_147047_20261202_02_T1` | `2026-12-02T10:57` | `0.27%` | `3429` | `0.363` | `0.398` | `3.664°C` | `+2.55°C` | `2.631°C` |
| `LC09_L2SP_147047_20261210_02_T1` | `2026-12-10T10:58` | `0.01%` | `3414` | `0.348` | `0.386` | `4.879°C` | `+4.15°C` | `2.56°C` |
| **Mean across 7 scenes** | — | — | — | **`0.479`** | **`0.49`** | **`3.633°C`** | **`+0.67°C`** | **`2.901°C`** |

> **Pooled note (secondary, mixes day-to-day + spatial variance):** `n=24033`, Pearson `r=0.828`, Spearman `r=0.842`, RMSE `3.691°C`, bias `+0.66°C`, bias-removed RMSE `3.631°C`.
> **Warm bias hypothesis:** Hypothesis (not proven): the warm bias may reflect uncalibrated hand-set surface gain coefficients in HeatTwin._compute(), emissivity differences vs Landsat ST_B10, 100 m mixed-pixel aggregation, or Open-Meteo ambient temperature offset.

![Landsat Scatter](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/landsat_scatter.png)
![Landsat Spatial Maps](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/landsat_maps.png)

## What We Can Claim (Each Tied to a Result File)

- Solar geometry matches `pvlib` SPA with mean elevation error `0.1507°` (`solar_check.json`).
- Shadow ray-marching matches analytic `h/tan(elev)` with mean error `3.23 m` at `10 m` resolution (`shadow_geometry_check.json`).
- All `24/24` one-at-a-time physical sensitivity perturbations move in the expected direction (`sensitivity.json`).
- Zero look-ahead violations across `65494` evaluated forecast rows vs raw IMD Poona WMO `43063` reports (`forecast_skill_rows.csv`, verified by `test_no_leakage.py`).
- Causal station bias correction on regional NWP `air_c` changed held-out MAE from `1.28` to `0.996°C` (`forecast_bias.json`).
- Within-scene spatial correlation of `t_surface` vs Landsat 8/9 LST averages Spearman `r = 0.49` across `7` cloud-free scenes incl. Apr–May 2026 (`landsat_compare.json`); does **not** validate pedestrian feels-like.
- **Cannot claim:** street-level pedestrian feels-like accuracy (no street sensor network), VAPO airport validation (archive unusable), or SOLWEIG agreement (blocked on Windows GDAL).
