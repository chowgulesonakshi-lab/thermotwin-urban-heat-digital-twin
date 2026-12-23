# ThermoTwin / HeatMind — Sprint Notes

## What Changed

- **Workstream A (Navigation & Simulation Reliability):**
  - Decoupled active guidance (`useNav.route` snapshot + `reconcileNavigation`) from `compare.routes` so re-plans do not orphan or drop guidance.
  - Separated 2D/3D camera easing (`prevEasedModeRef`) from `layerEpoch` and `reduceMotion` in `TwinMap.tsx`.
  - Preserved `tempDelta` / `simOffsetMin` across `runCompare` re-plans and stopped `runSimulate` from resetting `timeMin`.
  - Converted `useFrames` to stale-while-revalidate (previous frames stay visible while new keyframes load) and added `SimStatusChip` with `loaded/13` progress and one-tap reset.
- **Workstream B (Mid-Trip Rerouting):**
  - Added `rerouteFromHere` (B1), pure `shouldAutoReroute` trigger (B2, >45m off-route for >10s, max once/min), 5-min heat-aware reroute banner when risk drops >= 5 (B3), and `Alternatives` switcher in `NavHud` (B4).
- **Workstream C (Persistent SOS & Contacts):**
  - Added `SosFab` to root layout (two-tap or 0.8s hold, visible during guidance).
  - Persisted primary & secondary emergency contacts in `usePrefs`, added `108`/`112` buttons, honest `navigator.share` / `sms:` / `WhatsApp` location sharing, persona-specific SOS headlines/sorting, `SeniorCheckInWatcher` timer, POI `Route me there` button, and local SOS/check-in log in `/passport`.
- **Workstream D (Config-Driven Persona Modules):**
  - Extended `lib/personas.ts` with `modules`, `sosHeadline`, `sosContacts`, `defaults`, and `onboardingQuestions`; migrated `MicroRestCard` off hardcoded persona checks.
  - Added `PersonaHomeCard` (Student best departure, Worker shift/hydration, Senior check-in/coolest hour, Cyclist ride window/asphalt note, Delivery Rider manual shift tracker) and optional persona onboarding fields.
- **Workstream E (Accuracy & Trust):**
  - **E1:** Open-Meteo ECMWF ensemble `p10/p50/p90` air temperature uncertainty in `weather.py`, `InsightChip`, `InsightPanel`, and `Timeline`, labelled *"forecast-input uncertainty"*.
  - **E2:** `backend/eval/forecast_model_select.py` scored `ecmwf_ifs025`, `gfs_seamless`, `icon_global`, `gem_global`, and `ukmo_seamless` using Open-Meteo Single Runs API (5h pub delay) against 1,438 real 3-hourly SYNOP observations from IMD Poona / Shivajinagar (WMO 43063, 7.3 km from zone center, Apr–Dec 2026). `icon_global` won on held-out 30% (`MAE 1.206°C`) and is now the `OPEN_METEO_MODELS` default with fallback.
  - **E7:** `backend/eval/forecast_bias_correct.py` tuned hour-of-day decaying bias correction on the first 70% (`alpha = 0.1`); held-out `air_c` MAE improved from `1.200°C` to `1.168°C` (`-0.032°C`), while `rh` did not improve (`6.572%` -> `6.723%`). `FORECAST_BIAS_CORRECTION` defaults to on for `air_c` only, skipping if latest station obs is >6h stale. *Note: WMO 43063 is 7.3 km outside the Narhe–Swargate zone, so this corrects the regional forecast, not street-level differences.*
  - **E6:** `backend/eval/solweig_benchmark.py` added; `umep-solweig` could not be installed in this Windows Python 3.14 environment because `gdal>=3.10.1` requires native GDAL C++ headers to build from source. Documented in `backend/eval/results/solweig_benchmark.json`.
  - **E3:** Added UTCI (`pythermalcomfort==4.9.1`) alongside feels-like using estimated MRT from solar/ground/canyon terms, labelled as an estimate.
  - **E4:** Added `HeatAlertBanner` with persona-adjusted lead time and optional browser `Notification` prompt.
  - **E5:** Added `/api/forecast-skill` and conditional `"Forecast reliability"` display in `InsightPanel`.
  - Updated out-of-date provenance labels in `backend/app/main.py` (Overture footprints, Google Open Buildings 2.5D heights, Meta/WRI canopy, ESA WorldCover).

## Deliberately Not Done (Per Sprint Scope)
- No ML model training (LST downscaling, LightGBM residuals, or pretrained time-series models), as no dense street-level ground-truth sensor network is available.

## Known Limitations & Next Steps
- **SOS:** HeatMind cannot send SMS or alerts by itself; location sharing opens the user's own share sheet / messaging app.
- **UTCI MRT:** Mean radiant temperature is an estimate derived from the twin's solar, ground, and canyon terms, not a 6-directional radiometer measurement.
- **Uncertainty:** Represents forecast-input spread from ECMWF ensemble members only, not street-model parameter uncertainty.
- **Next steps:** Run `eval/solweig_benchmark.py` in a conda/OSGeo4W environment with GDAL + `umep-solweig`; collect mobile traverse measurements in South Pune for street-level validation.
