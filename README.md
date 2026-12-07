# ThermoTwin — Urban Heat Digital Twin

ThermoTwin is a street-scale urban heat digital twin for the Narhe–Dhayari area of Pune, Maharashtra. It combines an interactive 3D map, physics-informed heat modelling, short-horizon heat forecasts, heat-aware route comparison, personal heat-risk explanations, and a City Lab for exploring cooling interventions.

> **Demo area:** approximately 4 km² around TSSM Bhivarabai Sawant College of Engineering & Research (BSCOER), Narhe / Dhayari, Pune.

## What it does

- **3D urban heat twin:** visualises buildings, streets, canopy, sun exposure, shadows, and modelled ground heat.
- **Heat forecasting:** explores near-term heat conditions up to three hours ahead.
- **Heat-aware routing:** compares routes using heat exposure, shade, travel mode, and mapped amenities.
- **Personal heat risk:** explains route risk for different personas and travel modes.
- **Heat Passport:** tracks exposure and route-related heat metrics using an anonymous session.
- **City Lab:** explores neighbourhood cooling proposals and compares modelled intervention outcomes.

## Repository layout

The application source currently lives in `HeatMind-Urban_Heat_Digital_Twin-main/`:

```text
HeatMind-Urban_Heat_Digital_Twin-main/
├── backend/       FastAPI API, heat models, routing, data and tests
├── frontend/      Next.js, React, MapLibre and Three.js application
├── android/       Android project
├── docs/          Product and demo documentation
├── scripts/       Data and development scripts
├── start-dev.ps1  Windows development launcher
└── start-dev.sh   macOS / Linux development launcher
```

## Run locally

### Requirements

- Python 3.11 or newer
- Node.js 20.9 or newer
- npm

### Windows

From the repository root:

```powershell
cd .\HeatMind-Urban_Heat_Digital_Twin-main
powershell -ExecutionPolicy Bypass -File .\start-dev.ps1
```

### macOS / Linux

```bash
cd HeatMind-Urban_Heat_Digital_Twin-main
chmod +x ./start-dev.sh
./start-dev.sh
```

The app is served at [http://localhost:3000](http://localhost:3000). The FastAPI documentation is at [http://localhost:8000/docs](http://localhost:8000/docs).

### Run checks manually

Backend:

```bash
cd HeatMind-Urban_Heat_Digital_Twin-main/backend
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Frontend:

```bash
cd HeatMind-Urban_Heat_Digital_Twin-main/frontend
npm ci
npm run lint
npm run build
```

## Data provenance and limitations

ThermoTwin deliberately distinguishes measured, mapped, estimated, and modelled information.

- Street geometry, building footprints, mapped amenities, and bus-stop records are sourced from OpenStreetMap.
- Building heights are taken from OSM tags where available and estimated for untagged buildings.
- Tree canopy is estimated; this area does not have a complete tree survey in the project data.
- Heat surfaces and future heat conditions are modelled, not direct measurements from a dense local sensor network.
- Bus headways and ride times are modelled where a published corridor timetable is unavailable.
- Weather uses Open-Meteo when available, with a climatology fallback.

City Lab intervention outputs are scenario estimates, not guaranteed real-world temperature reductions or deployment quotations. The synthetic sensor-validation demo does not establish model accuracy. Consult the in-app provenance and assumptions before interpreting any result.

## Configuration and secrets

Optional provider credentials are configured on the backend. Copy `backend/.env.example` to `backend/.env` and add only the keys you intend to use. Never commit `.env` files or expose server credentials through frontend environment variables.

## Documentation

The detailed technical documentation, API route inventory, modelling notes, and demo walkthrough are in [the application README](HeatMind-Urban_Heat_Digital_Twin-main/README.md) and the [docs directory](HeatMind-Urban_Heat_Digital_Twin-main/docs/).

## Technology

- **Frontend:** Next.js 16, React 19, TypeScript, Tailwind CSS, MapLibre GL, Three.js, Zustand
- **Backend:** FastAPI, Python, NumPy, httpx, SQLite
- **Tests:** Python unittest, ESLint, Next.js production build

## Development

Changes should preserve explicit data provenance, avoid presenting modelled values as live sensor readings, and keep API credentials server-side. The GitHub Actions workflow runs backend tests and frontend lint/build checks on pushes and pull requests.
