# ThermoTwin / HeatMind — 2-Minute Demo Walkthrough & Manual Checklist

## 2-Minute Demo Script

1. **Onboarding & Persona Setup (20s)**
   - Open `/` (redirects to `/onboarding`).
   - Pick **Delivery Rider** (or **Student**), optionally enter a class time or shift hours + an emergency contact (skippable), pick a starting point (e.g., *Narhe*), and enter the twin.

2. **Simulation Persistence & 2D/3D Reliability (25s)**
   - Click **Simulate** -> select **+5°C Heat advisory** -> **Run simulation**.
   - **Expected:** The twin does not blank out while loading (stale-while-revalidate), frame progress (`Simulating +5°C · k/13`) appears in the persistent chip, and switching 2D/3D or changing travel mode (*Walk* -> *Cycle*) keeps `+5°C` active.

3. **Navigation, Rerouting & Persistent SOS (45s)**
   - Plan a route (Narhe to Katraj) and click **Start**.
   - **Expected:**
     - **Navigation panel (`NavHud`)** docks cleanly at **bottom-left** (clear of the center map and controls).
     - **2D/3D toggle** inside `NavHud` smoothly switches pitch/bearing every time.
     - **SOS button (`SosFab`)** stays visible at **top-left** during guidance (top-right on desktop planning, top-left icon on mobile planning); requires two taps or a 0.8s hold to open.
     - **Simulate** & **MyLocation** controls stay opposite `NavHud` (bottom-right on desktop, top-right on mobile) and open anchored popovers without overlapping.
     - Inside **Emergency SOS**, see persona-specific headline, `108` & `112` call buttons, **Share my location** (opens OS share sheet or `sms:`/`WhatsApp` with maps link + honest disclaimer), and **Route me there** (`Navigation` icon) on each nearby water/shade POI.
     - In `NavHud`, tap **Alternatives** to inspect and switch routes mid-trip, or **Reroute** to recompute from the current position.

4. **Accuracy, Uncertainty, UTCI & Persona Modules (30s)**
   - End guidance and open **InsightPanel** (tap the temperature chip).
   - **Expected:**
     - City forecast shows **forecast-input uncertainty** (`p10–p90°` from Open-Meteo ECMWF ensemble).
     - **Thermal stress (UTCI)** card shows UTCI °C and stress category, with MRT labelled as an estimate.
     - **Forecast reliability** line shows `icon_global` held-out MAE at `+1h / +2h / +3h` against IMD Poona (WMO 43063).
   - Check the **HeatAlertBanner** (top) for forecast lead-time alerts and the **PersonaHomeCard** (bottom-left) for persona-specific modules (Rider manual shift tracker / Student best departure time).

---

## Manual Test Checklist

- [ ] **A1:** Dragging A/B pins or switching persona during guidance does not drop `NavHud` or leave `useNav.active` orphaned.
- [ ] **A2:** Toggling 2D/3D 10 times before and during guidance always lands on the expected pitch/bearing.
- [ ] **A3:** Setting `+5°C`, changing travel mode, dragging a pin, or switching persona preserves `+5°C`.
- [ ] **A4:** Running a simulation never blanks the twin; `SimStatusChip` shows progress and resets cleanly on tap.
- [ ] **B1/B4:** `Reroute` and `Alternatives` in `NavHud` swap the active route mid-trip without exiting guidance.
- [ ] **B2:** Pure `shouldAutoReroute` triggers only when `!forceSimulation`, `offRouteM > 45`, `offRouteSinceMs` >= 10s, and `lastRerouteMs` >= 60s.
- [ ] **B3:** With `+8°C` active during guidance, `HeatAlertBanner` / `NavHud` shadier-route banner appears when risk drops >= 5.
- [ ] **C1–C5:** `SosFab` visible on all non-onboarding pages including guidance; two-tap/hold opens `EmergencySheet`; contacts persist in `localStorage`; `Route me there` reroutes to POI; `/passport` lists SOS/check-in log.
- [ ] **D1–D3:** Switching between all 5 personas updates `PersonaHomeCard`, `EmergencySheet` headline/contact labels, and onboarding questions.
- [ ] **E1–E7:** Ensemble uncertainty, UTCI, heat alert lead-time banner, and forecast reliability line render when data is available and degrade gracefully when offline.
