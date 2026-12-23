# ThermoTwin / HeatMind: Visible Quality and Accuracy Sprint (Agent Prompt)

Paste this whole file into a coding agent (Claude Code, Cursor, etc.) opened at the root of
`chowgulesonakshi-lab/thermotwin-urban-heat-digital-twin`. The hackathon deadline is close, so the work is
**time-boxed and ordered by visible impact**. Stop when time runs out; every finished workstream must leave
the app working.

---

## 1. Goal

Make changes a judge or user **notices within 60 seconds of opening the app**, in two groups:

1. **Quality of life:** things that are currently broken or missing (simulate/2D-3D bugs, no rerouting mid-trip,
   shallow personas, SOS that disappears when you need it).
2. **Accuracy and trust:** outputs that look more credible and more useful (uncertainty ranges, a standard
   comfort index, forecast-based heat alerts, a better forecast source chosen by evidence).

Each workstream below has **acceptance criteria you can demo**. Do not claim a workstream is done until its
criteria pass.

## 2. Repo facts (verified by reading the code; line numbers are approximate)

Project root: `HeatMind-Urban_Heat_Digital_Twin-main/` with `frontend/` (Next.js, React, zustand, MapLibre +
a custom three.js layer) and `backend/` (FastAPI, Python).

**Frontend**
- `lib/store.ts`: `useMap` (mode `map|twin`, origin, destination, compare, selectedRouteId, timeMin, simOffsetMin,
  tempDelta, emergencyOpen, ...) and `usePrefs` (persisted: persona, mode, units, seniorMode, ...).
  `onboarded` is intentionally not persisted.
- `lib/actions.ts`: `runCompare`, `runSimulate`, `resetSimulation`, `setMode`, `setEndpoint`, `clearTrip`.
  **`runCompare` hard-resets `tempDelta: 0`, `simOffsetMin: 0` (and `timeMin: 0` when not silent)**.
  `runSimulate` sets `timeMin: 0` and only calls the API if `compare` exists.
- `lib/navigation.ts`: `useNav` (active, routeId, progressM, offRouteM, simSpeed, paused, forceSimulation),
  `startNavigation`, `stopNavigation`, `advance`, `projectOnto`. **There is no rerouting.** Off-route is only a
  distance the HUD reports.
- `app/page.tsx`: `navRoute = navActive ? compare?.routes.find(r => r.id === navRouteId) ?? null : null`.
  When `navRoute` is null the guidance UI goes away **but `useNav.active` is not cleared**. The 5-minute
  re-baseline (`runCompare({silent:true})`) is skipped while navigating.
- `components/map/TwinMap.tsx`:
  - mode effect (~L527-550) runs `map.easeTo(pitch/bearing)` **only if `!useNav.getState().active`**, and its
    dependency list includes `layerEpoch` and `reduceMotion`, so it can re-fire and reset the camera.
  - chase camera effect (~L561-605) depends on `[ready, navActive, navRouteId, compare, reduceMotion, mode]` and
    returns early if the route is not found.
  - `flyTo` effect (~L950) also returns early while `useNav.active`.
- `lib/hooks.ts`: `useFrameLoader` keys frames by `scenario|base|simOffset|tempDelta`; **a key change calls
  `reset(key)`, which sets all 13 frames to null**, then refetches (2 workers). `useNearestFrame` falls back to
  the closest loaded frame.
- `components/hud/SimulateButton.tsx` (rendered in `app/page.tsx` in the phone rail and the desktop bottom bar;
  both are hidden while guidance is running).
- `components/hud/NavHud.tsx`: guidance card; contains a full `ModeToggle`; shows an off-route notice only.
- `components/shell/GlobalNav.tsx`: the only SOS entry points (desktop pill, phone tab bar).
  **It returns null while `useNav.active`, so SOS vanishes during navigation.** Also hidden on `/onboarding`.
- `components/hud/EmergencySheet.tsx`: same content for every persona; `tel:108` hardcoded; seniors only get
  "I'm okay / Need help", and "Need help" is a **demo that sends nothing** (it says so).
- `lib/personas.ts`: frontend persona list (id, label, icon, blurb, accent). Persona-specific UI today is only
  `MicroRestCard` (worker, gig_worker; fired by a 6 s mock `setTimeout`) and senior mode.
- `components/hud/Profile.tsx`: `setPersona` triggers `runCompare()`.
- `components/hud/NioshWbgtPanel.tsx`, `lib/microRest.ts`, `app/passport/page.tsx` exist and can be reused.

**Backend** (`backend/app/`)
- `services/risk_scoring.py`: `PERSONAS` (student, worker, senior, cyclist, gig_worker) with `speed_ms`,
  `vulnerability_shift_c`, `daily_budget_min`, `rest_interval_min` (gig_worker only), factor weights.
- `services/route_planner.py`: `compare(...)` accepts arbitrary origin/destination/depart; `simulate(...)`
  (~L676) re-runs compare with a time offset and temp delta and returns `simulation.reroute`
  (`suggest_switch`, `score_gain`, message). Route ids are `"{compare_id}-{index}"`, **so every new comparison
  produces new route ids**.
- `services/heat_alerts.py`, `passport_service.py` (`rest_compliance`), `break_planner.py`, `weather.py`
  (Open-Meteo hourly, interpolated, climatology fallback), `prediction_service.py` (`predict`, +0 to 180 min),
  `heat_twin_service.py` (stateless `_compute`; frames carry `stats.street_mean_c`, `weather.air_c`, ...).

**Scope and data (checked in the repo)**
- The model covers **South Pune, Narhe to Swargate** (`config.py` `BBOX = (18.43, 73.82, 18.506, 73.862)`), not
  all of Pune. Do not claim accuracy outside this box.
- `data/buildings.json` already has Overture footprints and Google Open Buildings 2.5D heights (2023);
  `data/canopy.json` has Meta/WRI canopy height (2020) and ESA WorldCover (2021). **Do not replace these.**
  The layer descriptions in `main.py` look out of date; check what `build_zone` actually loads and fix the labels.
- `weather.py` fetches one forecast point (the zone centre) with no `models` parameter and no correction
  against observations.

## 3. Rules

1. **Do not change default numerical behaviour of the heat model.** New outputs are additive and flag-gated
   (env or config), with graceful fallback when an external service or optional package is unavailable.
   **One exception:** the weather-input changes in E2 and E7 may become the default, but only if they beat the
   current forecast on held-out observations.
2. **Verify external APIs and package names from current official docs before coding** (Open-Meteo forecast /
   ensemble / models parameter, Meteostat, `pythermalcomfort`). Do not rely on memory.
3. **No fabricated numbers anywhere in the UI.** Anything shown as accuracy, error or uncertainty must come from
   a computed source and be labelled with what it is (forecast-input uncertainty, estimate, demo).
4. **Be honest about SOS.** The app cannot send SMS or alert anyone itself. Use the device's share sheet or
   `sms:`/`tel:` deep links, and label anything simulated as simulated. Never imply an ambulance or contact was
   notified when it was not.
5. Match the existing design language (`glass`, `glass-strong`, `press`, `pop-in`, `hm-sos`, Tailwind tokens),
   keep touch targets at least 44 px, and keep it usable on a phone and with `reduceMotion`/`seniorMode`.
6. Small, reviewable commits: one per sub-task, message states the user-visible effect.
7. After every workstream run: `npm run lint`, `npx tsc --noEmit` (and `npm run build` before finishing) in
   `frontend/`; `python -m unittest discover -s tests` in `backend/`. Fix what you broke.
8. If the frontend has no test runner, extract new logic into pure functions (for example
   `reconcileNavigation`, `bestDeparture`) and test them only if a runner is already configured or adding one is
   trivial; otherwise add a manual checklist to `DEMO.md`.
9. Ask me at most **one** clarifying question, and only if blocked. Otherwise state assumptions in one line and
   proceed.

## 4. Workstreams (in priority order)

### A. Navigation and simulation reliability (fixes "simulate / 2D-3D not cooperating")

**A1. Decouple guidance from the comparison list (root-cause fix).**
- Store the active `Route` object (a snapshot) in `useNav` when navigation starts (`route: Route | null`).
  `page.tsx`, `NavHud` and `TwinMap` read `useNav.route`, not `compare.routes.find(...)`.
- Add `reconcileNavigation()` for the cases that still must end guidance (destination cleared, trip cancelled,
  arrival + dismiss). Never leave `useNav.active === true` with no route.
- Acceptance: dragging the A/B pins, switching persona or running a new comparison **during guidance** no longer
  makes guidance disappear or leaves the app in a half-navigating state; the 2D/3D toggle changes pitch and
  bearing every time, including during guidance.

**A2. Camera effects.**
- Remove `layerEpoch` and `reduceMotion` from the mode effect's re-fire triggers for camera easing (keep them
  for layer visibility). Camera easing runs on an actual mode change only.
- Acceptance: toggling 2D/3D 10 times in a row, before and during guidance, always lands on the right pitch;
  a data reload never yanks the camera.

**A3. Simulation must persist.**
- `runCompare` must not reset `tempDelta`/`simOffsetMin` unless the user pressed Reset or started a fresh trip
  from scratch. After a re-plan (travel mode, pin drag, persona change) re-apply the active simulation through
  `api.simulate`.
- `runSimulate` must not reset `timeMin`.
- Acceptance: set +5 C, change travel mode, drag a pin, switch persona: the +5 C scenario is still applied and
  visibly shown.

**A4. Simulation feedback and no blank twin.**
- Make frame loading stale-while-revalidate: on key change keep the previous frames displayed until the new
  keyframes arrive (do not null all 13). Track a `frameProgress` (loaded/13) and show it.
- "Run simulation" shows a spinner until at least the nearest frame is loaded, even with no trip planned.
- Add a persistent chip anywhere the map is visible: "Simulating +5 C . Reset" (tap to reset). Show it during
  guidance too, and let the Simulate control be reachable during guidance as a compact action.
- Acceptance: running a simulation never blanks the twin; progress is visible; the chip survives page sections
  and guidance.

### B. Rerouting while navigating

**B1. Reroute from the current position.**
- `rerouteFromHere(reason)`: call `api.compare` with origin = current position (real fix, or the simulated
  position), same destination/persona/mode, depart now. Swap the active route snapshot, reset `progressM` for the
  new geometry, keep guidance running, and show a short toast ("Rerouted: shadier route, +2 min").
- Acceptance: pressing it mid-trip continues guidance on the new route without exiting guidance.

**B2. Auto-reroute on leaving the route.**
- If a real fix stays more than `ON_ROUTE_M` off the line for more than about 10 s, reroute automatically
  (debounced; at most once per minute; never for the simulated walker unless it is forced off-route).
- Acceptance: unit-test the trigger logic with synthetic fixes (pure function).

**B3. Heat-aware reroute prompt.**
- During guidance, on each 5-minute base tick (currently skipped while navigating) re-score the alternatives
  from the current position. If the recommended route differs and improves heat risk by at least 5 points
  (higher threshold than the backend's 2 so it does not nag), show a banner in `NavHud`: "Shadier route:
  risk -N, +M min. Switch / Dismiss". Dismissal suppresses it for 10 minutes.
- Acceptance: with a simulated +8 C shift the banner appears; Switch changes the route and guidance continues.

**B4. Manual "Alternatives" button** in `NavHud` that lists the other routes from the current position
(label, time, risk, shade) and switches on tap.

### C. SOS everywhere, for every persona

**C1. Persistent SOS.** Add `SosFab` to the root layout, visible on every page except onboarding, **including
during guidance**, positioned so it never covers `NavHud`, the timeline or the tab bar. Opening requires a
deliberate action (press-and-hold about 0.8 s or two taps) to avoid accidents. Keep the existing GlobalNav
entries.

**C2. Emergency contact + honest sharing.**
- Persist an emergency contact (name, phone) and optional second contact in `usePrefs`
  (add to `partialize`). Collect it in onboarding as an optional step, editable in Profile.
- "Share my location": use `navigator.share` when available, otherwise `sms:` / WhatsApp deep link with a
  message containing a maps link to the current coordinates and the current persona. State clearly that the
  user's own messaging app sends it.
- Show both `108` (ambulance) and `112`.

**C3. Persona-specific SOS content** (config-driven, see D1):

| Persona | Extra SOS behaviour |
|---|---|
| Delivery Rider / Cyclist | Top line: "Pull over somewhere shaded before anything else"; large buttons; share location; nearest rest point |
| Outdoor Worker | "Alert supervisor" contact slot; site first-aid reminder; hydration and rest steps |
| Student | Campus security / hostel warden contact slot; nearest indoor cooling place first |
| Senior | "I'm okay / Need help" (already exists) extended with a **check-in timer** (below) |
| All | Call 108/112, share location, nearest water/shade/rest, cool-down steps |

**C4. Senior check-in timer.** While outside and seniorMode/senior persona is on, prompt "Are you okay?"
every N minutes (configurable). If unanswered for a set time, escalate on screen to the SOS sheet with the share
action pre-filled. It must not claim to have notified anyone.

**C5. SOS during guidance.** In the sheet, when guidance is active, each nearby place gets a
"Route me there" button that reuses B1 (`rerouteFromHere` to that POI). Log SOS opens and check-ins in
localStorage and show them in Passport as a simple list.

Acceptance: from any screen and during guidance the SOS control is reachable in at most two actions, every
persona sees at least one persona-specific element in the sheet, and nothing claims a message was sent.

### D. Persona depth (config-driven modules)

**D1. Data model.** Extend `lib/personas.ts` so each persona declares `modules` (home card ids), `sosContacts`
(labels), `defaults` (alerts, check-in interval) and `onboardingQuestions`. Components render from this config
instead of `persona === "..."` conditionals (migrate `MicroRestCard`'s gating).

**D2. A "Persona home" card** on the map screen (desktop bottom bar and phone sheet) rendering that persona's
modules. Each persona gets at least two features that visibly differ:

- **Student:** "Best time to walk": enter up to 3 class times (stored in prefs); compute the coolest departure
  within the next 3 h using the loaded frames' street means and the sun exposure, and show "Leave 12:50: 2.1 C
  cooler than 13:05".
- **Outdoor Worker:** shift start/end, work/rest guidance from the existing NIOSH/WBGT panel, a hydration timer.
- **Senior:** check-in timer (C4), "coolest hour today", caregiver contact shortcut.
- **Cyclist:** shaded-lane share and asphalt-heat warning on route detail; best ride window in the next 3 h.
- **Delivery Rider:** a real shift tracker: online/offline toggle, minutes since last rest vs the persona's
  `rest_interval_min` (30), "rest due" nudge using `recommendRestPoint`, a daily heat-minute budget bar
  from Passport. Replace the 6 s mock timer with the tracker; if no order feed exists, say "manual shift
  tracking" in the UI.

**D3. Persona onboarding.** One or two persona-specific questions (shift hours, class times, caregiver) saved
in prefs; skippable.

Acceptance: switching persona visibly changes the home card, SOS contacts and copy, and nothing persona-specific
leaks into other personas.

### E. Accuracy and trust (visible in the output)

**E1. Uncertainty ranges.** In `weather.py` fetch Open-Meteo ensemble members for air temperature (verify the
current ensemble endpoint and parameters); compute p10/p50/p90 per hour. Add `uncertainty` (air temperature
range) to the frame stats/prediction response and show it next to the headline number
("34 C, range 32-36") in `InsightChip`/Timeline. Label it "forecast-input uncertainty". Fallback: omit when
the ensemble call fails.

**E2. Best forecast model by evidence (high priority).** Add `backend/eval/forecast_model_select.py`.
- Compare the Open-Meteo `models` options that cover Pune with the current default, for air temperature,
  relative humidity and wind, at +1/+2/+3 h (MAE, RMSE, bias; baselines persistence and hour-of-day
  climatology).
- Use **forecasts as they were issued** (Open-Meteo Single Runs API). For each issue time use only the latest
  run that had actually been published by then, allowing for the publication delay. Do not score the stitched
  Historical Forecast series, and note that the Previous Runs API only gives lead offsets in whole days.
- Cover as much of the period from April 2026 as the archive allows, and report the hot months (April-May)
  separately. The last few weeks are winter and may not pick the right model for heat.
- Observations: real station reports near Pune only (for example the METARs for Pune airport, VAPO, or IMD
  Shivajinagar if obtainable). If using Meteostat, **exclude model-filled values**. Record the station, its
  distance from the zone and the missing hours.
- Save `backend/eval/results/forecast_models.json`. Make the winner the default via `OPEN_METEO_MODELS` only if
  it beats the current default on the most recent held-out 30% of the period, and keep the old behaviour as a
  fallback.

**E7. Station bias correction (high priority).** After E2, correct air temperature and humidity using the
recent forecast-minus-observed error for the same hour of day (a decaying average).
- At each step use only observations available at the time the forecast was issued.
- Tune the decay on the earlier 70% of the period and report MAE before and after on the later 30%.
- Flag `FORECAST_BIAS_CORRECTION`. Turn it on by default only if held-out MAE improves. Skip it if the latest
  observation is stale.
- The station is outside the zone, so this corrects the regional forecast, not street-level differences.
  Say so in `SPRINT_NOTES.md`.

**E6. SOLWEIG benchmark (time-box: 4 hours).** Add `backend/eval/solweig_benchmark.py`.
- Run UMEP/SOLWEIG (verify the current install method) on one patch of about 300 m x 300 m inside the zone,
  with heights and canopy taken from the existing data, for one hot clear day.
- SOLWEIG outputs mean radiant temperature, not this app's feels-like. Compare like with like: our shade mask
  against its shadows, and our estimated MRT and UTCI (E3) against its MRT and the UTCI derived from it. Report
  bias, RMSE and spatial correlation, plus maps.
- Label it "comparison with an established model", never "accuracy against measurements".
- Do not change the app's formulas from the result. Report where they disagree and propose changes.
- If setup is not working within the time-box, record why and move on.

**E3. UTCI alongside the current index.** Add a UTCI value (optional dependency `pythermalcomfort`, verify the
package and function signature; fall back silently if not installed) using air temperature, RH, wind and an
estimated mean radiant temperature built from the existing solar/ground radiation terms. Expose `utci_c` and a
stress category, and show it in the insight panel as "Thermal stress (UTCI)". Label MRT as an estimate. The
existing feels-like stays the default.

**E4. Forecast-based heat alerts with lead time.** Use `prediction_service.predict` timeline plus
`heat_alerts.py` thresholds to show "Heat alert in about 45 min: feels 35 C" (persona-adjusted with
`vulnerability_shift_c`). Add a dismissible banner and an optional Notification API prompt for permission; make
it work without push.

**E5. Show real forecast skill, only if it exists.** If E2/E7 results or
`backend/eval/results/forecast_skill.json` is present, render a small "Forecast reliability" line in About/InsightPanel with MAE per
horizon, n and date range; otherwise render nothing.

### F. Do not do in this sprint
Training ML models (including land surface temperature downscaling), LightGBM residuals, pretrained time-series models, or anything that needs ground-truth data
we do not have. The statistical correction in E7 is allowed. Note them in `SPRINT_NOTES.md` as next steps.

## 5. Order and time-box

Do in this order and stop when time is up:
**A1, A3, A4, A2 -> E2, E7, E6 -> C1, C2 -> B1, B3 -> E3, E1, E4 -> D1/D2 (rider and student first) -> C3-C5 -> B2/B4 -> E5 -> D3.**
Reserve the last hours for `DEMO.md`, lint/type/build checks and a full click-through.

## 6. Deliverables

- Code changes grouped in per-workstream commits.
- `DEMO.md`: a 2-minute walkthrough that shows each visible change (steps and expected result), plus a manual
  test checklist.
- `SPRINT_NOTES.md`: what changed, what was deliberately not done, known limitations (SOS cannot message anyone,
  UTCI MRT is an estimate, uncertainty is forecast-input only), and next steps.
- A short final report listing each acceptance criterion as pass or fail, with how you checked it.

## 7. Before you start

1. Read the files named in section 2 and confirm the descriptions still match; correct anything that does not.
2. Run the app and reproduce: (a) toggle 2D/3D during guidance after dragging a pin, (b) run a simulation then
   change travel mode, (c) look for SOS during guidance. Report what you observe in one line each.
3. Check that Open-Meteo ensemble, models and Single Runs endpoints, a Pune station observation source, SOLWEIG and
   `pythermalcomfort` are available from the dev machine.
4. Then start with A1 and report after each workstream with the command or steps to verify it.
