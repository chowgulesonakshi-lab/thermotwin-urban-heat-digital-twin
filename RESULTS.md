# ThermoTwin Evaluation Results (v3 — Audited, Deduplicated, Fair)

Generated automatically by `python -m eval.run_all` from `HeatMind-Urban_Heat_Digital_Twin-main/backend/`.
Previous snapshots are preserved verbatim in `eval/results_v1/` and `eval/results_v2/`.

## Status of Sections 1–5

- **Section 1 (Audit & fix bias correction):** **PASS** — Root causes of `n=1,843` and `1.28°C` explained; deduplicated (1 row per obs per variable), enforced `45 min` SYNOP receipt delay, chronological 70/30 within each season, extended `test_no_leakage.py`.
- **Section 2 (Alerts with bias correction):** **PASS** — Recomputed `32.0°C` and `29.5°C` alerts with raw, bias-corrected, and `train_70`-tuned trigger on identical `test_30` rows, reporting hits/misses/false alarms/recall/precision/F1.
- **Section 3 (Honest 3-hourly horizons):** **PASS** — Collapsed `+30/+60/+120/+180m` into one row (*"up to 3 h ahead, verified at 3-hourly station times"*), reporting actual persistence obs age (~3 h) and forecast lead times.
- **Section 4 (Explain propagation error growth):** **PASS** — Identified v2's unfair `20%` missing-cloud fill on `1,420/2,058` records; filled identically in both runs and decomposed MAE into `air_c`, `rh`, `wind_ms`, and `cloud_pct`.
- **Section 5 (Live app matches test):** **PASS (fixed; caveats noted)** — Model matches (`icon_global == icon_seamless`), and `app/services/weather.py` now parses Ogimet timestamps in UTC (`timezone.utc`), runs deduplicated per-IST-hour EMAs (`alpha=0.3`) for both `air_c` and Td-derived `rh`, and skips correction if latest obs `> 6 h` old (live-verified `active=True`, `6/8` buckets; caveat: `/v1/forecast` `past_days=1` is latest cycle and EMA state is in-memory).
- **SOLWEIG model comparison (carried over):** **NOT AVAILABLE** — Both umep-solweig (2026.0.1) and solweig-gpu (2.0.1) require native GDAL/osgeo bindings, which have no cp314 Windows wheel and require OSGeo4W/conda/QGIS not present on this machine.

## Before (v2) vs After (v3) Table

| Metric | v2 | v3 (Audited) | Reason It Changed |
|---|---|---|---|
| Bias `air_c` `test_30` (`n`) | `n=1843`, `1.28→0.996°C` | `n=619`, **`1.187→0.807°C`** | Removed 3× duplicate horizons/EMA updates, switched to per-season 70/30 split, added 45-min SYNOP receipt delay. |
| Bias `rh` `test_30` (`n`) | `n=1842`, `8.118→6.544%` | `n=619`, **`6.434→5.515%`** | Same deduplication, per-season split, and 45-min receipt delay. |
| Alert `32.0°C` `test_30` F1 | overall (all splits): `0.781` | raw `0.735` → corr **`0.849`** (tuned `0.849`) | Now scored strictly on held-out `test_30` with and without bias correction. |
| Alert `29.5°C` `test_30` F1 | overall (all splits): `0.799` | raw `0.765` → corr **`0.878`** (tuned `0.869`) | Same held-out `test_30` comparison with/without bias correction. |
| Propagation overall (amp) | `2.148°C` (`1.447x`) | **`1.907°C` (`1.287x`)** | Filled missing station `cloud_pct` identically in both runs (v2 put `20%` on obs side only). |
| Propagation monsoon `jun_sep` (amp) | `2.848°C` (`1.613x`) | **`2.498°C` (`1.419x`)** | Same fix — removes artificial cloud-cover clearness mismatch (`**3.4` exponent). |

## 1. Audited Bias Correction (`eval/forecast_bias.py`)

**Why v2 had `n=1,843` and starting MAE `1.280°C` vs `n=619` and `~1.16°C`:** 1) v2 stacked 3 horizons (+60/+120/+180m) per observation -> n_test=1,843 (~3x 619) AND pushed each observation into `pending` 3 times, triple-updating ema_by_hour. 2) v2 used a global 70/30 split (test_30 = late Oct-Dec only) instead of forecast_skill.py's per-season chronological 70/30 split, shifting starting MAE from ~1.16 C to 1.280 C. 3) v2 assumed 0-min SYNOP receipt delay; v3 enforces SYNOP_RECEIPT_DELAY_MIN = 45 min.

- Model: `icon_seamless` | Station: WMO `43063` (`7.32 km` outside corridor) | Receipt delay enforced: **`45 min`**.
- Anti-leakage & deduplication test (`eval/test_no_leakage.py`): `0` duplicate `(variable, valid_utc)` rows, `0` receipt-delay violations, `0` run-publication violations.

### `air_c` (alpha tuned on `train_70`: **`0.3`**, `n_train=1428`, `n_test=619`)

| Season (`test_30`) | `n` | MAE Before → After (Δ) | Bias Before → After | Improved? |
|---|---|---|---|---|
| `apr_may` | `145` | `1.376` → **`0.804`** (`-0.572`) | `-1.151` → `-0.150` | **`True`** |
| `jun_sep` | `282` | `1.104` → **`0.711`** (`-0.393`) | `-0.900` → `-0.025` | **`True`** |
| `oct_dec` | `192` | `1.167` → **`0.951`** (`-0.215`) | `-0.487` → `+0.044` | **`True`** |
| `overall` | `619` | `1.187` → **`0.807`** (`-0.380`) | `-0.831` → `-0.033` | **`True`** |

### `rh` (alpha tuned on `train_70`: **`0.3`**, `n_train=1427`, `n_test=619`)

| Season (`test_30`) | `n` | MAE Before → After (Δ) | Bias Before → After | Improved? |
|---|---|---|---|---|
| `apr_may` | `145` | `7.559` → **`5.492`** (`-2.066`) | `+6.030` → `+1.429` | **`True`** |
| `jun_sep` | `282` | `5.606` → **`4.802`** (`-0.804`) | `+2.991` → `+0.182` | **`True`** |
| `oct_dec` | `192` | `6.803` → **`6.581`** (`-0.221`) | `-0.901` → `-0.065` | **`True`** |
| `overall` | `619` | `6.434` → **`5.515`** (`-0.919`) | `+2.496` → `+0.397` | **`True`** |

## 2. Heat-Alert Exceedance With & Without Bias Correction (`test_30`)

> Reference is station-derived NOAA heat index (city-level reference, not street truth).

### 32.0°C (HIGH_HEAT_C) — Tuned trigger on `train_70`: `31.5°C` (`-0.5°C`)

| Season | Events / `n` | Variant | Hits | Misses | False Alarms | Recall | Precision | F1 |
|---|---|---|---|---|---|---|---|---|
| `apr_may` | `70/145` | Raw NWP | `57` | `13` | `1` | `0.814` | `0.983` | `0.891` |
| `apr_may` | `70/145` | Bias-corrected | `63` | `7` | `6` | `0.9` | `0.913` | `0.906` |
| `apr_may` | `70/145` | Corrected + tuned (`31.5°C`, `+5 FA`) | `67` | `3` | `11` | `0.957` | `0.859` | `0.905` |
| `apr_may` | `70/145` | Persistence (~3 h old) | `51` | `19` | `19` | `0.729` | `0.729` | `0.729` |
| `jun_sep` | `22/282` | Raw NWP | `0` | `22` | `2` | `0.0` | `0.0` | `0.0` |
| `jun_sep` | `22/282` | Bias-corrected | `15` | `7` | `5` | `0.682` | `0.75` | `0.714` |
| `jun_sep` | `22/282` | Corrected + tuned (`31.5°C`, `+3 FA`) | `18` | `4` | `8` | `0.818` | `0.692` | `0.75` |
| `jun_sep` | `22/282` | Persistence (~3 h old) | `6` | `16` | `16` | `0.273` | `0.273` | `0.273` |
| `oct_dec` | `3/192` | Raw NWP | `0` | `3` | `0` | `0.0` | `n/a` | `0.0` |
| `oct_dec` | `3/192` | Bias-corrected | `1` | `2` | `1` | `0.333` | `0.5` | `0.4` |
| `oct_dec` | `3/192` | Corrected + tuned (`31.5°C`, `+3 FA`) | `2` | `1` | `4` | `0.667` | `0.333` | `0.444` |
| `oct_dec` | `3/191` | Persistence (~3 h old) | `0` | `3` | `3` | `0.0` | `0.0` | `0.0` |
| `overall` | `95/619` | Raw NWP | `57` | `38` | `3` | `0.6` | `0.95` | `0.735` |
| `overall` | `95/619` | Bias-corrected | `79` | `16` | `12` | `0.832` | `0.868` | `0.849` |
| `overall` | `95/619` | Corrected + tuned (`31.5°C`, `+11 FA`) | `87` | `8` | `23` | `0.916` | `0.791` | `0.849` |
| `overall` | `95/618` | Persistence (~3 h old) | `57` | `38` | `38` | `0.6` | `0.6` | `0.6` |

### 29.5°C (Senior Caution) — Tuned trigger on `train_70`: `29.0°C` (`-0.5°C`)

| Season | Events / `n` | Variant | Hits | Misses | False Alarms | Recall | Precision | F1 |
|---|---|---|---|---|---|---|---|---|
| `apr_may` | `95/145` | Raw NWP | `79` | `16` | `2` | `0.832` | `0.975` | `0.898` |
| `apr_may` | `95/145` | Bias-corrected | `91` | `4` | `8` | `0.958` | `0.919` | `0.938` |
| `apr_may` | `95/145` | Corrected + tuned (`29.0°C`, `+4 FA`) | `93` | `2` | `12` | `0.979` | `0.886` | `0.93` |
| `apr_may` | `95/145` | Persistence (~3 h old) | `77` | `18` | `19` | `0.811` | `0.802` | `0.806` |
| `jun_sep` | `60/282` | Raw NWP | `26` | `34` | `0` | `0.433` | `1.0` | `0.605` |
| `jun_sep` | `60/282` | Bias-corrected | `45` | `15` | `10` | `0.75` | `0.818` | `0.783` |
| `jun_sep` | `60/282` | Corrected + tuned (`29.0°C`, `+6 FA`) | `49` | `11` | `16` | `0.817` | `0.754` | `0.784` |
| `jun_sep` | `60/282` | Persistence (~3 h old) | `32` | `28` | `28` | `0.533` | `0.533` | `0.533` |
| `oct_dec` | `35/192` | Raw NWP | `14` | `21` | `0` | `0.4` | `1.0` | `0.571` |
| `oct_dec` | `35/192` | Bias-corrected | `29` | `6` | `3` | `0.829` | `0.906` | `0.866` |
| `oct_dec` | `35/192` | Corrected + tuned (`29.0°C`, `+8 FA`) | `34` | `1` | `11` | `0.971` | `0.756` | `0.85` |
| `oct_dec` | `34/191` | Persistence (~3 h old) | `16` | `18` | `19` | `0.471` | `0.457` | `0.464` |
| `overall` | `190/619` | Raw NWP | `119` | `71` | `2` | `0.626` | `0.983` | `0.765` |
| `overall` | `190/619` | Bias-corrected | `165` | `25` | `21` | `0.868` | `0.887` | `0.878` |
| `overall` | `190/619` | Corrected + tuned (`29.0°C`, `+18 FA`) | `176` | `14` | `39` | `0.926` | `0.819` | `0.869` |
| `overall` | `189/618` | Persistence (~3 h old) | `125` | `64` | `66` | `0.661` | `0.654` | `0.658` |

![Alert Skill v3](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/alert_skill_chart.png)

## 3. Honest Horizon Reporting (`up to 3 h ahead, verified at 3-hourly station times`)

> WMO 43063 SYNOP reports are 3-hourly, so +30/+60/+120 min are NOT separately tested. Every evaluation uses issue_utc = valid_utc - 3 h and persistence (~3 h old reading).
- **Persistence (~3 h old reading) actual observation age:** mean `3.09 h`, median `3.0 h`, min `3.0 h`, max `9.0 h`.
- **Actual forecast lead times (`valid_utc - run_utc`):**
  - `ecmwf_ifs025`: mean `16.55 h`, median `16.5 h`, range `12.0–45.0 h` (`n=2046`).
  - `gfs_seamless`: mean `13.74 h`, median `15.0 h`, range `9.0–42.0 h` (`n=2047`).
  - `icon_seamless`: mean `13.64 h`, median `15.0 h`, range `9.0–42.0 h` (`n=2047`).
  - `ecmwf_ifs`: mean `16.55 h`, median `16.5 h`, range `12.0–45.0 h` (`n=2046`).

| Season (`test_30`) | Winner (`train_70`) | `n` | `ecmwf_ifs025` | `gfs_seamless` | `icon_seamless` | `ecmwf_ifs` | Persistence (~3 h) | Causal Clim |
|---|---|---|---|---|---|---|---|---|
| Apr–May 2026 (hot/pre-monsoon) | `icon_seamless` | `145` | `1.843°C` | `1.148°C` | `1.376°C` | `1.6°C` | `2.821°C` | `1.392°C` |
| Jun–Sep 2026 (monsoon) | `icon_seamless` | `282` | `1.637°C` | `1.799°C` | `1.104°C` | `1.353°C` | `1.774°C` | `2.199°C` |
| Oct–Dec 2026 (post-monsoon/cool) | `icon_seamless` | `192` | `1.496°C` | `2.052°C` | `1.167°C` | `2.547°C` | `4.2°C` | `4.309°C` |
| Overall (Apr–Dec 2026) | `icon_seamless` | `619` | `1.641°C` | `1.725°C` | `1.187°C` | `1.781°C` | `2.77°C` | `2.664°C` |

![Forecast Skill v3](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/forecast_skill_horizon.png)

## 4. Explaining Error Growth (`eval/propagation.py`)

**Root cause of v2's `1.45x` / monsoon `1.61x`:** 119/170 sampled frames lacked obs cloud_pct (v1 SYNOP cache did not parse oktas N). v2 filled missing obs cloud with 20.0% on the reference side only, while keeping NWP cloud on the forecast side.

Inputs compared between forecast and reference:
- `air_c`: icon_seamless vs WMO 43063 dry-bulb
- `rh`: icon_seamless vs WMO 43063 Td-derived RH
- `wind_ms`: icon_seamless vs WMO 43063 Nddff wind
- `cloud_pct`: icon_seamless (0-100%) vs WMO 43063 oktas N*12.5%; when missing (None), filled identically with fc_cloud in fair run (v2 filled 20.0% on obs side only!)
- `shortwave_radiation`: None in BOTH runs (triggers clearness = 1 - 0.75 * (cloud/100)**3.4)

| Season | `n` | City MAE | All 4 Fair (Amp) | v2 Unfair 20% Fill (Amp) | `air_c` only | `rh` only | `wind` only | `cloud` only |
|---|---|---|---|---|---|---|---|---|
| `apr_may` | `40` | `1.022°C` | **`1.134°C` (`1.11x`)** | `1.281°C` (`1.254x`) | `1.204°C` | `1.067°C` | `0.556°C` | `0.0°C` |
| `jun_sep` | `79` | `1.761°C` | **`2.498°C` (`1.419x`)** | `2.847°C` (`1.617x`) | `2.075°C` | `0.628°C` | `0.904°C` | `0.213°C` |
| `oct_dec` | `51` | `1.408°C` | **`1.595°C` (`1.133x`)** | `1.763°C` (`1.252x`) | `1.571°C` | `0.615°C` | `0.255°C` | `0.0°C` |
| `overall` | `170` | `1.481°C` | **`1.907°C` (`1.287x`)** | `2.154°C` (`1.454x`) | `1.719°C` | `0.727°C` | `0.627°C` | `0.099°C` |

Observed-cloud-only subset (where real WMO `43063` oktas `N` were parsed):
- `jun_sep` (`n=51`): city `1.709°C`, street-mean `2.618°C` (`1.532x`), `cloud_only` `0.329°C`.
- `overall` (`n=51`): city `1.709°C`, street-mean `2.618°C` (`1.532x`), `cloud_only` `0.329°C`.

![Propagation v3](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/results/propagation_chart.png)

## 5. Live App vs Evaluation Audit (`app/config.py` & `app/services/weather.py`)

| Check | Evaluation | Live App (After Fix) | Match? |
|---|---|---|---|
| Forecast model | `icon_seamless` | `OPEN_METEO_MODELS = "icon_global"` (live-verified `icon_global == icon_seamless` for Pune) | **YES** (exact same values) |
| Station feed | Ogimet SYNOP `43063` (UTC) | Ogimet SYNOP `43063`, last 24 h (live probe: `active=True`, `latest_utc=2026-12-24 15:00Z`, `6/8` IST buckets; `09Z`/`12Z` were `NIL=`) | **YES** (same source) |
| Timestamp timezone | `timezone.utc` | Fixed in `parse_synop_obs()` (`timezone.utc`, then `.astimezone(TZ)`) | **YES** |
| Bias algorithm | Per-IST-hour decaying EMA (`alpha=0.3`), deduplicated | Per-IST-hour decaying EMA (`BIAS_EMA_ALPHA = 0.3`), deduplicated by `obs_utc`, guardrail clamp `[-5, +5]°C` | **YES** |
| RH bias correction | Per-IST-hour decaying EMA (`alpha=0.3`) | Per-IST-hour decaying EMA (`BIAS_EMA_ALPHA = 0.3`) on Td-derived RH, guardrail clamp `[-25, +25]%`, output clamped `[1, 100]%` | **YES** |
| Stale / missing obs behavior | Excluded (`<= 20 min` match) | Rejects future `ts_utc > now_utc`; sets `_bias_active = False` `(0.0, 0.0)` when unreachable, empty, or latest obs `> 6 h` old | **YES** |

> **Operational caveats (not blocking code parity):** Live Open-Meteo `/v1/forecast` `past_days=1` returns the latest analysis/forecast cycle rather than fixed `valid_utc - 3 h` Single Runs; live EMA state is held in memory (seeded from the past 24 h on restart); no artificial 45-min wait is applied to reports Ogimet has already published.

## 6. Landsat 8/9 LST Summary (unchanged from v2)
- `7` cloud-free scenes incl. Apr–May 2026: mean per-scene Spearman `r = 0.49`, mean RMSE `3.633°C`, mean bias `+0.67°C` (seasonal: negative in Apr–May/Oct, positive in Nov–Dec). Pooled (`n=24033`): Spearman `r = 0.842` (mixes day-to-day + spatial variance). Does **not** validate pedestrian feels-like.

## Station Coverage (`station_coverage.json`)
- IMD Poona / Shivajinagar (WMO `43063`, `7.32 km`): `2058/2136` (`96.3%`). VAPO audited and unusable (`1` report in IEM ASOS).
