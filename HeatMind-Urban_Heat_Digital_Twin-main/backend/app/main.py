"""HeatMind AI — FastAPI entry point.

Run:  uvicorn app.main:app --reload --port 8000     (from backend/)
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

import math
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .config import ALLOWED_ORIGINS, ANTHROPIC_API_KEY, BBOX, CENTER, COLOR_MAX_C, COLOR_MIN_C, ZONE_CITY, ZONE_NAME
from .db.session import init_db
from .routers import (city_lab, community, equity, heat, open_data, passport, photo, planner, pois, risk,
                      routes, shadow, transit)
from .services.heat_twin_service import get_twin
from .services.modes import table as travel_modes_table
from .services.risk_scoring import weights_table
from .services.transit import describe as transit_describe
from .services.route_planner import get_planner
from .services.weather import base_time, weather_service
from .services.zone import CODE_LABEL, get_zone


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    # Attach a live traffic feed if one is configured. Without a key this is a
    # no-op and the modelled congestion curve stays in place, labelled as modelled.
    from .services.traffic import install as install_traffic
    install_traffic()
    get_planner()  # warm the zone rasters + street graph
    tw = get_twin()
    tw.frame(base_time(), "live")
    yield


app = FastAPI(
    title="HeatMind AI",
    description="A living digital twin of urban heat — street by street, minute by minute, person by person.",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])

for r in (heat.router, shadow.router, pois.router, routes.router, risk.router, passport.router,
          equity.router, planner.router, community.router, open_data.router, photo.router,
          transit.router, city_lab.router):
    app.include_router(r)


@app.get("/api/health", tags=["meta"])
def health():
    return {"ok": True}


@app.get("/api/forecast-skill", tags=["meta"])
def forecast_skill():
    """E5: Return real held-out forecast skill from eval/results/forecast_models.json if present."""
    from pathlib import Path
    import json

    results_dir = Path(__file__).resolve().parent.parent / "eval" / "results"
    models_file = results_dir / "forecast_models.json"
    if not models_file.exists():
        return {"available": False}
    try:
        data = json.loads(models_file.read_text(encoding="utf-8"))
        winner = data.get("winner_heldout_air_c") or "icon_global"
        heldout_air = data.get("heldout_30pct", {}).get("air_c", {})
        horizons = {}
        for h in ("+1h", "+2h", "+3h"):
            m = heldout_air.get(h, {}).get(winner)
            if m:
                horizons[h] = {"mae": m.get("mae"), "n": m.get("n")}
        bias_file = results_dir / "forecast_bias_correction.json"
        bias_note = None
        if bias_file.exists():
            b = json.loads(bias_file.read_text(encoding="utf-8"))
            ac = b.get("variables", {}).get("air_c", {})
            if ac.get("improved"):
                bias_note = f"bias-corrected MAE {ac.get('heldout_mae_after')}°C (was {ac.get('heldout_mae_before')}°C)"
        return {
            "available": True,
            "model": winner,
            "station": data.get("station", {}).get("name"),
            "period_utc": data.get("period_utc"),
            "horizons": horizons,
            "bias_note": bias_note,
        }
    except Exception:
        return {"available": False}


@app.get("/api/meta", tags=["meta"])
def meta():
    z = get_zone()
    return {
        "zone": {"name": ZONE_NAME, "city": ZONE_CITY, "bbox": list(BBOX), "center": list(CENTER),
                 "counts": z.data["meta"]["counts"], "osm_timestamp": z.data["meta"].get("osm_timestamp")},
        "clock": {"now": base_time().isoformat(), "server_tz": "Asia/Kolkata"},
        "color_scale": {"min_c": COLOR_MIN_C, "max_c": COLOR_MAX_C},
        "llm_enabled": bool(ANTHROPIC_API_KEY),
        "weather_error": weather_service.last_error,
        "risk_model": weights_table(),
        "travel_modes": travel_modes_table(),
        "transit": transit_describe(),
        "provenance": [
            {"layer": "Street network", "source": "OpenStreetMap (Overpass)", "status": "real"},
            {"layer": "Building footprints", "source": "Overture Maps + OpenStreetMap", "status": "real"},
            {"layer": "Building heights", "source": "Google Open Buildings 2.5D (2023) + OSM levels where tagged", "status": "real"},
            {"layer": "Land use / water", "source": "ESA WorldCover (2021) + OpenStreetMap", "status": "real"},
            {"layer": "Tree canopy", "source": "Meta/WRI Global Canopy Height (2020) + OSM tree points", "status": "real"},
            {"layer": "Water / rest / shade points", "source": "OSM amenities + seeded points", "status": "mixed"},
            {"layer": "Sun position", "source": "NOAA solar ephemeris", "status": "real"},
            {"layer": "Ambient weather", "source": "Open-Meteo at the live current time (Pune climatology fallback offline)", "status": "mixed"},
            {"layer": "Surface heat", "source": "Physics-informed synthetic model (surface material × sun × shade)", "status": "modelled"},
            {"layer": "Traffic heat", "source": "Modelled road heat; optional fresh TomTom speed samples inform route timing. Unobserved roads and forecasts remain modelled.", "status": "modelled"},
            {"layer": "Industrial heat", "source": "Waste heat from footprints inferred as industrial; the OSM extract carries no industrial tags, so no premises here is confirmed industrial", "status": "modelled"},
            {"layer": "Sky view factor", "source": "Horizon scan of OSM building heights (32 azimuths, 200 m) — Oke canyon geometry", "status": "modelled"},
            {"layer": "Building typology", "source": "OSM building tag where present (37 of 998); geometry + land-use inference otherwise", "status": "mixed"},
            {"layer": "Bus stops", "source": "OpenStreetMap public-transport tags (PMPML operator where recorded)", "status": "real"},
            {"layer": "Bus timetable", "source": "None published for this corridor — headway and ride time are assumed, not scheduled", "status": "modelled"},
            {"layer": "Heat vulnerability index", "source": "Environmental + infrastructure-access proxy (heat × cooling deficit × POI distance) — no demographic or census data used", "status": "modelled"},
        ],
    }


@app.get("/api/zone", tags=["meta"])
def zone():
    z = get_zone()
    return {"meta": z.data["meta"], "buildings": z.buildings_packed(), "surfaces": z.surfaces_geojson(),
            "roads": z.roads_geojson(), "junctions": z.junctions(), "signals": z.signals_geojson(),
            "trees": z.trees_packed(), "places": z.places}


@app.get("/api/anthropogenic", tags=["meta"])
def anthropogenic(time: str | None = None):
    """Traffic-congestion and industrial waste heat at a given time.

    Both are modelled, not measured — see services/anthropogenic.py for why and for the
    seam where a real traffic feed would attach.
    """
    from datetime import datetime

    from .services.anthropogenic import describe

    from .services.traffic import traffic_service

    when = datetime.fromisoformat(time) if time else base_time()
    if when.tzinfo is None:
        when = when.replace(tzinfo=base_time().tzinfo)
    return {**describe(get_zone(), when), "traffic_provider": traffic_service.describe()}


@app.get("/api/zone/fields", tags=["meta"])
def zone_fields():
    """Static raster fields of the twin, for GPU upload by the 3D client.

    These are the *same* arrays the backend physics runs on, so anything the
    renderer derives from them (shadows, ambient occlusion) is consistent with the
    reported temperatures by construction rather than by coincidence.

    `origin` reproduces services.geo's local equirectangular projection exactly,
    which lets the client render in metres east/north of the SW corner and keep
    float32 vertex precision instead of fighting Mercator's 1e-9 scale.
    """
    import base64

    import numpy as np

    from .services import equity as equity_service
    from .services import geo

    z = get_zone()
    h_scale = float(max(1.0, math.ceil(float(z.height.max()))))

    def u8(a: np.ndarray, scale: float = 1.0) -> str:
        v = np.clip(np.asarray(a, dtype=float) * (255.0 / scale), 0, 255).astype(np.uint8)
        return base64.b64encode(v.tobytes()).decode()

    return {
        "rows": geo.ROWS, "cols": geo.COLS, "cell_m": geo.CELL_M,
        "bbox": [geo.S, geo.W, geo.N, geo.E],
        "origin": {
            "lat0": geo.S, "lon0": geo.W,
            "m_per_deg_lat": geo.M_PER_DEG_LAT, "m_per_deg_lon": geo.M_PER_DEG_LON,
            "width_m": geo.WIDTH_M, "height_m": geo.HEIGHT_M,
        },
        "height_scale_m": h_scale,
        "encoding": {
            "height": f"uint8 base64, row-major from N; height_m = v * {h_scale} / 255",
            "canopy": "uint8 base64, canopy fraction = v / 255",
            "svf": "uint8 base64, sky view factor = v / 255 (0 = deep canyon, 1 = open sky)",
            "surface": "uint8 base64, raw surface class codes (see /api/meta provenance)",
            "road": "uint8 base64, 255 = carriageway cell",
            "vuln_static": ("uint8 base64, the time-invariant half of the SDG-10 heat "
                            "vulnerability index in index points: v * 55 / 255. The client "
                            "adds 45 * clamp((feels_c - 30) / 15, 0, 1) from the heat field "
                            "it already holds to get the full 0-100 index."),
        },
        "surface_classes": {str(i): lbl for i, lbl in enumerate(CODE_LABEL) if lbl},
        "height_b64": u8(z.height, h_scale),
        "canopy_b64": u8(z.canopy),
        "svf_b64": u8(z.svf),
        "surface_b64": base64.b64encode(z.surface.astype(np.uint8).tobytes()).decode(),
        "road_b64": base64.b64encode((z.road.astype(np.uint8) * 255).tobytes()).decode(),
        "vuln_static_b64": u8(equity_service.static_vulnerability(), equity_service.STATIC_MAX),
    }
