# 🌡️ ThermoTwin — Urban Heat Digital Twin

**A Street-Level Urban Heat Monitoring, Prediction and Decision-Support Platform**

ThermoTwin is an urban heat digital twin designed for the Narhe–Dhayari region of Pune, Maharashtra, India. It combines interactive 3D visualization, physics-informed heat modelling, short-term heat forecasting, heat-aware route planning, personalized heat-risk assessment, and neighbourhood cooling simulations.

The platform aims to help people understand urban heat conditions at street level, make more informed travel decisions, and explore practical strategies for reducing heat exposure.

> **Demo Area:** Approximately 4 km² around TSSM Bhivarabai Sawant College of Engineering & Research (BSCOER), Narhe–Dhayari, Pune, Maharashtra.

---

## 📌 Project Overview

Urban heat is not distributed equally across a city. Building density, road surfaces, vegetation, sunlight, traffic and surrounding structures can create significant temperature differences between nearby streets.

ThermoTwin addresses this challenge through a digital representation of the neighbourhood that combines mapped urban infrastructure with physics-informed heat modelling.

The platform provides:

- Interactive visualization of urban heat conditions.
- Short-term heat predictions for up to three hours.
- Comparison of routes based on heat exposure and shade.
- Personalized heat-risk explanations.
- Heat exposure tracking through a Digital Heat Passport.
- Simulation of neighbourhood cooling interventions.

---

## ✨ Key Features

### 1. Interactive 3D Urban Heat Digital Twin
- Visualizes buildings, roads, vegetation and surrounding urban infrastructure.
- Displays modelled ground heat and building shadows.
- Uses sun position and urban geometry to represent changing shade conditions.
- Provides an interactive map-based view of the neighbourhood.

### 2. Physics-Informed Heat Modelling
- Estimates pedestrian-level heat conditions using multiple environmental factors.
- Considers solar exposure, building geometry, surface materials and vegetation.
- Models the effects of urban-canyon geometry and sky-view factor.
- Incorporates traffic-related and industrial anthropogenic heat estimates.

### 3. Future Heat Prediction
- Explores heat conditions from the current time up to three hours ahead.
- Uses future solar positions and available weather forecasts.
- Provides forecast keyframes at 15-minute intervals.
- Allows users to explore how heat conditions change over time.

### 4. Heat-Aware Route Planning
- Compares alternative routes based on heat exposure and travel conditions.
- Considers shade, travel mode, route duration and mapped amenities.
- Supports walking, cycling, two-wheelers, cars and buses.
- Provides route comparisons and heat-related trade-offs.

### 5. Personalized Heat Risk Assessment
- Evaluates heat exposure using factors such as peak heat, shade, exertion and rest opportunities.
- Supports different personas, including students, outdoor workers, senior citizens and delivery riders.
- Generates understandable explanations for route-related heat-risk scores.

### 6. Digital Heat Passport
- Tracks heat exposure and shaded travel distance.
- Records rest-stop information and exposure-related metrics.
- Provides progress indicators, streaks and badges.
- Uses anonymous session-based storage.

### 7. City Lab — Cooling Intervention Simulator
- Allows users to explore neighbourhood cooling proposals.
- Simulates interventions such as tree canopy, shaded areas and pavement changes.
- Compares estimated before-and-after heat conditions.
- Supports budget-based proposal exploration.

### 8. Heat Simulation and Explainability
- Allows users to simulate temperature changes and time progression.
- Re-evaluates routes under changed conditions.
- Provides explanations behind heat-risk scores and route recommendations.

---

## 🏗️ System Architecture

ThermoTwin follows a frontend-backend architecture.

| Component | Responsibility |
|---|---|
| Frontend | Interactive user interface, maps, 3D visualization and dashboards |
| Backend | Heat modelling, forecasting, routing and risk calculations |
| Database | Stores application data and anonymous session information |
| Mapping and Geospatial Layer | Represents streets, buildings, amenities and neighbourhood geometry |
| Modelling Layer | Calculates heat conditions, shadows and future scenarios |

### Application Workflow

1. Urban geographic data is used to represent the selected neighbourhood.
2. The backend processes environmental and spatial information.
3. Physics-informed models estimate heat conditions and future scenarios.
4. The routing engine evaluates alternative travel paths.
5. The risk engine generates personalized heat-risk explanations.
6. The frontend displays the results through interactive maps, visualizations and dashboards.

---

## 🛠️ Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript |
| Styling | Tailwind CSS v4 |
| Maps | MapLibre GL |
| 3D Visualization | Three.js |
| State Management | Zustand |
| Backend | Python, FastAPI |
| Numerical Computing | NumPy |
| Database | SQLite |
| HTTP Client | httpx |
| Testing | Python unittest, ESLint, Next.js Build |

---

## 📊 Verification and Prediction Skill

An evaluation suite in [`backend/eval/`](HeatMind-Urban_Heat_Digital_Twin-main/backend/eval/README.md) measures code/geometry verification, retrospective forecast-input skill, error propagation, and spatial surface-temperature agreement against Landsat 8/9. Full tables, plots, and confidence intervals are in [`RESULTS.md`](RESULTS.md).

- **Verification (`n = 1,000` timestamps, `8` shadow cases, `24` sensitivity checks):** Solar position agrees with `pvlib` SPA to `0.15°` mean elevation error (`0.43°` daytime azimuth); ray-marched shadow lengths match analytic `h / tan(elev)` within `3.23 m` mean (`10 m` grid); `24/24` one-at-a-time input perturbations move in the physically expected direction.
- **Forecast-input skill (`2026-11-23` to `2026-12-20`, `n = 666` hours vs Open-Meteo model analysis, not independent station obs):** `ecmwf_ifs025` day-0 air-temperature MAE is `1.24 / 1.24 / 1.24°C` at `+1/+2/+3 h` vs persistence `1.04 / 2.03 / 2.98°C` and climatology `3.81°C`; city-level feels-like directional accuracy is `93.2%–95.2%`.
- **Error propagation (`n = 112` frames):** Street-mean feels-like error attributable to NWP forecast error is `0.64°C` (`0.965x` city-level error — the twin does not amplify weather forecast error).
- **Real-world spatial check (`n_scenes = 3` cloud-free Landsat 8/9 C2 L2 scenes, `n = 10,281` `100 m` non-building pixels):** Modelled `t_surface` has Spearman `r = 0.56`, Pearson `r = 0.57`, mean bias `+2.87°C`, and **bias-removed RMSE `2.78°C`** against Landsat `ST_B10` (surface temperature only, not pedestrian feels-like).
- **What has *not* been done:** Street-level in-situ sensor ground truth, ML residual calibration, and monsoon/summer seasonal evaluation.
- **Prospective logger:** Started `2026-12-21T20:52+05:30` (`python -m eval.logger`) to collect live forward-only predictions.

---

Important: Modelled heat values are not direct measurements from a dense local sensor network. Estimated cooling outcomes are scenario results, not guaranteed real-world temperature reductions. Synthetic sensor-validation demonstrations do not establish model accuracy.

🔐 Configuration and Security

Optional provider credentials are configured through backend environment variables.

Copy backend/.env.example to backend/.env when required.

Keep API keys and server credentials out of frontend code.

Never commit .env files or expose private credentials in the repository.

🔮 Future Scope

-Potential future enhancements include:

-Integration of satellite-based land surface temperature datasets.

-Expansion of heat modelling to larger urban regions.

-Historical heat analysis and improved model validation using real sensor observations.

-Integration of additional environmental and traffic datasets.

-City-scale geospatial storage and analysis using PostGIS.

-Integration with municipal heat-action planning initiatives.

These are planned directions, not necessarily features currently implemented.

📚 Documentation

For detailed implementation information, modelling explanations, API routes, technical notes and demonstration instructions, refer to:

-Detailed Application README

-Project Documentation

-API Documentation (available after starting the backend)

🎯 Project Goal

ThermoTwin aims to make urban heat information more understandable and actionable by combining geospatial visualization, physics-informed modelling, route intelligence and personalized risk assessment.

Understand the heat. Predict the heat. Navigate the heat. Build cooler neighbourhoods.
