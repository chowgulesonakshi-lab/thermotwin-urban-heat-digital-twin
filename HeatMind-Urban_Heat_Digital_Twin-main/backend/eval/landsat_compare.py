"""Task 4: Spatial comparison of ThermoTwin t_surface against Landsat 8/9 LST.

Fetches 3 cloud-free Landsat 8/9 Collection 2 Level-2 scenes over the South Pune
BBOX from Microsoft Planetary Computer, masks clouds/shadows/water via QA_PIXEL,
converts ST_B10 to Celsius using USGS C2 L2 scale/offset:
  T_K = DN * 0.00341802 + 149.0
  T_C = T_K - 273.15
Aggregates ThermoTwin non-building, non-water t_surface to a 100 m grid over
the BBOX and compares against Landsat LST.

Usage:
  python -m eval.landsat_compare
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import planetary_computer
import pystac_client
import rasterio
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject, transform_bounds
from scipy.stats import pearsonr, spearmanr

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import BBOX, CENTER, TZ  # noqa: E402
from app.services import geo  # noqa: E402
from eval.common import (  # noqa: E402
    RESULTS_DIR,
    bias,
    bias_removed_rmse,
    bootstrap_paired_ci,
    get_eval_twin,
    rmse,
    run_frame,
)

# USGS Landsat Collection 2 Level-2 Surface Temperature (ST_B10) constants
ST_SCALE = 0.00341802
ST_OFFSET = 149.0
KELVIN_TO_C = 273.15

# QA_PIXEL bit masks: dilated cloud (1), cloud (3), cloud shadow (4), snow (5), water (7)
QA_MASK_BITS = (1 << 1) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 7)

SCENE_IDS = [
    "LC09_L2SP_147047_20260414_02_T1",  # hot season, 0.00% cloud
    "LC09_L2SP_147047_20260430_02_T1",  # hot season, 0.07% cloud
    "LC09_L2SP_147047_20260516_02_T1",  # hot season, 1.56% cloud
    "LC09_L2SP_147047_20261007_02_T1",  # post-monsoon, 0.06% cloud
    "LC09_L2SP_147047_20261108_02_T1",  # cool/dry, 0.00% cloud
    "LC08_L2SP_147047_20261202_02_T1",  # cool/dry, 0.27% cloud
    "LC09_L2SP_147047_20261210_02_T1",  # cool/dry, 0.01% cloud
]


def _fetch_weather_for_date(dt_ist: datetime) -> dict:
    """Fetch hourly weather around dt_ist from Open-Meteo (forecast or archive)."""
    d0 = (dt_ist - timedelta(days=1)).strftime("%Y-%m-%d")
    d1 = (dt_ist + timedelta(days=1)).strftime("%Y-%m-%d")
    params = {
        "latitude": CENTER[0],
        "longitude": CENTER[1],
        "hourly": "temperature_2m,relative_humidity_2m,cloud_cover,wind_speed_10m,shortwave_radiation",
        "start_date": d0,
        "end_date": d1,
        "timezone": "Asia/Kolkata",
        "wind_speed_unit": "ms",
    }
    r = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=15.0)
    if r.status_code == 200:
        h = r.json()["hourly"]
        if any(x is not None for x in h["temperature_2m"]):
            return h
    r2 = httpx.get("https://archive-api.open-meteo.com/v1/archive", params=params, timeout=15.0)
    r2.raise_for_status()
    return r2.json()["hourly"]


def _fetch_forecast_for_date(dt_ist: datetime, model: str = "ecmwf_ifs025") -> tuple[dict, dict] | None:
    """Fetch day0 and previous_day1 forecast series from Open-Meteo previous-runs API."""
    d0 = (dt_ist - timedelta(days=1)).strftime("%Y-%m-%d")
    d1 = (dt_ist + timedelta(days=1)).strftime("%Y-%m-%d")
    r = httpx.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": CENTER[0],
            "longitude": CENTER[1],
            "hourly": (
                "temperature_2m,temperature_2m_previous_day1,"
                "relative_humidity_2m,relative_humidity_2m_previous_day1,"
                "cloud_cover,wind_speed_10m,shortwave_radiation"
            ),
            "start_date": d0,
            "end_date": d1,
            "timezone": "Asia/Kolkata",
            "wind_speed_unit": "ms",
            "models": model,
        },
        timeout=15.0,
    )
    if r.status_code != 200:
        return None
    h = r.json()["hourly"]
    if not any(x is not None for x in h["temperature_2m"]):
        return None
    day0 = {
        "time": h["time"],
        "temperature_2m": h["temperature_2m"],
        "relative_humidity_2m": h["relative_humidity_2m"],
        "cloud_cover": h["cloud_cover"],
        "wind_speed_10m": h["wind_speed_10m"],
        "shortwave_radiation": h.get("shortwave_radiation"),
    }
    prev1 = {
        "time": h["time"],
        "temperature_2m": h["temperature_2m_previous_day1"],
        "relative_humidity_2m": h["relative_humidity_2m_previous_day1"],
        "cloud_cover": h["cloud_cover"],
        "wind_speed_10m": h["wind_speed_10m"],
        "shortwave_radiation": h.get("shortwave_radiation"),
    }
    return day0, prev1


def _read_landsat_100m(item, dst_shape: tuple[int, int], dst_transform) -> np.ndarray:
    """Read ST_B10 and QA_PIXEL over BBOX and reproject/average onto 100 m EPSG:4326 grid."""
    signed = planetary_computer.sign(item)
    st_href = signed.assets["lwir11"].href
    qa_href = signed.assets["qa_pixel"].href

    S, W, N, E = BBOX
    with rasterio.open(st_href) as src_st, rasterio.open(qa_href) as src_qa:
        left, bottom, right, top = transform_bounds("EPSG:4326", src_st.crs, W, S, E, N)
        win = rasterio.windows.from_bounds(left, bottom, right, top, src_st.transform).round_offsets().round_lengths()
        st_dn = src_st.read(1, window=win).astype(np.float64)
        qa = src_qa.read(1, window=win).astype(np.uint16)
        win_transform = src_st.window_transform(win)

        valid = (st_dn > 0) & ((qa & QA_MASK_BITS) == 0)
        lst_c = np.where(valid, st_dn * ST_SCALE + ST_OFFSET - KELVIN_TO_C, np.nan).astype(np.float32)

        dst = np.full(dst_shape, np.nan, dtype=np.float32)
        reproject(
            source=lst_c,
            destination=dst,
            src_transform=win_transform,
            src_crs=src_st.crs,
            src_nodata=np.nan,
            dst_transform=dst_transform,
            dst_crs="EPSG:4326",
            dst_nodata=np.nan,
            resampling=Resampling.average,
        )
        return dst


def _aggregate_twin_100m(t_surface: np.ndarray, valid_mask: np.ndarray, block: int = 10) -> tuple[np.ndarray, np.ndarray]:
    """Aggregate 10 m twin t_surface (non-building, non-water) into 100 m blocks."""
    R, C = t_surface.shape
    r_blocks = R // block
    c_blocks = C // block
    ts_crop = t_surface[: r_blocks * block, : c_blocks * block].reshape(r_blocks, block, c_blocks, block)
    mk_crop = valid_mask[: r_blocks * block, : c_blocks * block].reshape(r_blocks, block, c_blocks, block)
    counts = mk_crop.sum(axis=(1, 3))
    sums = np.where(mk_crop, ts_crop, 0.0).sum(axis=(1, 3))
    # Require >= 50% non-building/non-water cells in the 100 m block
    enough = counts >= (block * block * 0.5)
    grid = np.where(enough, sums / np.maximum(counts, 1), np.nan).astype(np.float32)
    return grid, enough


def _score_arrays(lst: np.ndarray, twin: np.ndarray) -> dict:
    mask = np.isfinite(lst) & np.isfinite(twin)
    y_lst = lst[mask].astype(float)
    y_twin = twin[mask].astype(float)
    pr, _ = pearsonr(y_lst, y_twin)
    sr, _ = spearmanr(y_lst, y_twin)
    r_pt, r_lo, r_hi = bootstrap_paired_ci(y_lst, y_twin, rmse, n_boot=500)
    br_pt, br_lo, br_hi = bootstrap_paired_ci(y_lst, y_twin, bias_removed_rmse, n_boot=500)
    b_pt, b_lo, b_hi = bootstrap_paired_ci(y_lst, y_twin, bias, n_boot=500)
    return {
        "n_pixels": int(mask.sum()),
        "pearson_r": round(float(pr), 3),
        "spearman_r": round(float(sr), 3),
        "rmse_c": round(r_pt, 3),
        "rmse_ci95": [round(r_lo, 3), round(r_hi, 3)],
        "bias_removed_rmse_c": round(br_pt, 3),
        "bias_removed_rmse_ci95": [round(br_lo, 3), round(br_hi, 3)],
        "mean_bias_c": round(b_pt, 3),
        "mean_bias_ci95": [round(b_lo, 3), round(b_hi, 3)],
        "landsat_mean_c": round(float(y_lst.mean()), 2),
        "twin_mean_c": round(float(y_twin.mean()), 2),
    }


def run_landsat_comparison() -> dict:
    twin = get_eval_twin()
    non_bldg = (~twin.zone.building) & (twin.zone.surface != 5)
    block = 10  # 10 * 10 m = 100 m thermal resolution
    R_100 = twin.zone.shape[0] // block
    C_100 = twin.zone.shape[1] // block

    S, W, N, E = BBOX
    # Exact geographic extent of the cropped 100 m grid
    lat_n = N
    lat_s = N - (R_100 * block * geo.CELL_M / (111320.0))
    lon_w = W
    lon_e = W + (C_100 * block * geo.CELL_M / (111320.0 * np.cos(np.radians(CENTER[0]))))
    dst_transform = from_bounds(lon_w, lat_s, lon_e, lat_n, C_100, R_100)

    cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
    search = cat.search(collections=["landsat-c2-l2"], ids=SCENE_IDS)
    items_by_id = {it.id: it for it in search.items()}

    scene_results: list[dict] = []
    all_lst: list[np.ndarray] = []
    all_twin: list[np.ndarray] = []
    pixel_rows: list[dict] = []
    map_panels: list[tuple[str, np.ndarray, np.ndarray]] = []

    for sid in SCENE_IDS:
        item = items_by_id[sid]
        dt_utc = item.datetime.astimezone(timezone.utc)
        dt_ist = dt_utc.astimezone(TZ)

        obs_weather = _fetch_weather_for_date(dt_ist)
        f_obs = run_frame(dt_ist, obs_weather, source_label="open_meteo_analysis", twin=twin)
        twin_100, _ = _aggregate_twin_100m(f_obs.t_surface, non_bldg, block=block)
        lst_100 = _read_landsat_100m(item, (R_100, C_100), dst_transform)

        metrics_obs = _score_arrays(lst_100, twin_100)

        # Second pass: forecast weather (day0 ~5.5h ahead, prev_day1 ~29.5h ahead) if available
        fc_passes = {}
        fc_pair = _fetch_forecast_for_date(dt_ist)
        if fc_pair is not None:
            day0_w, prev1_w = fc_pair
            f_d0 = run_frame(dt_ist, day0_w, source_label="ecmwf_day0", twin=twin)
            t_d0, _ = _aggregate_twin_100m(f_d0.t_surface, non_bldg, block=block)
            fc_passes["ecmwf_day0"] = _score_arrays(lst_100, t_d0)

            f_p1 = run_frame(dt_ist, prev1_w, source_label="ecmwf_prev_day1", twin=twin)
            t_p1, _ = _aggregate_twin_100m(f_p1.t_surface, non_bldg, block=block)
            fc_passes["ecmwf_prev_day1"] = _score_arrays(lst_100, t_p1)

        scene_results.append({
            "scene_id": sid,
            "platform": item.properties.get("platform"),
            "cloud_cover_pct": item.properties.get("eo:cloud_cover"),
            "overpass_utc": dt_utc.isoformat(),
            "overpass_ist": dt_ist.isoformat(),
            "air_c_analysis": round(f_obs.weather.air_c, 2),
            "obs_weather_metrics": metrics_obs,
            "forecast_weather_metrics": fc_passes,
        })

        mask = np.isfinite(lst_100) & np.isfinite(twin_100)
        all_lst.append(lst_100[mask])
        all_twin.append(twin_100[mask])
        map_panels.append((f"{sid[:4]} {dt_ist.strftime('%Y-%m-%d %H:%M IST')}", lst_100, twin_100))

        rr, cc = np.where(mask)
        for r, c in zip(rr, cc):
            pixel_rows.append({
                "scene_id": sid,
                "row_100m": int(r),
                "col_100m": int(c),
                "landsat_lst_c": round(float(lst_100[r, c]), 2),
                "twin_t_surface_c": round(float(twin_100[r, c]), 2),
            })

    pooled_lst = np.concatenate(all_lst)
    pooled_twin = np.concatenate(all_twin)
    pooled_metrics = _score_arrays(pooled_lst, pooled_twin)

    # Save CSVs
    with (RESULTS_DIR / "landsat_pixels.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(pixel_rows[0].keys()))
        w.writeheader()
        w.writerows(pixel_rows)

    summary_rows = []
    for sr in scene_results:
        m = sr["obs_weather_metrics"]
        summary_rows.append({
            "scene_id": sr["scene_id"],
            "overpass_ist": sr["overpass_ist"],
            **m,
        })
    with (RESULTS_DIR / "landsat_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    # Plot 1: Scatter plot (note pooled correlation mixes day-to-day + spatial variance)
    fig, ax = plt.subplots(figsize=(7.0, 5.8), dpi=150)
    for (label, lst_g, tw_g) in map_panels:
        mk = np.isfinite(lst_g) & np.isfinite(tw_g)
        ax.scatter(lst_g[mk], tw_g[mk], s=5, alpha=0.22, label=label)
    lo = float(min(pooled_lst.min(), pooled_twin.min())) - 1.0
    hi = float(max(pooled_lst.max(), pooled_twin.max())) + 1.0
    ax.plot([lo, hi], [lo, hi], "k--", lw=1.2, label="1:1 line")
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_xlabel("Landsat 8/9 Collection 2 L2 LST (°C, 100 m, non-building)")
    ax.set_ylabel("ThermoTwin t_surface (°C, 100 m, non-building)")
    ax.set_title(
        f"ThermoTwin t_surface vs Landsat LST (n_scenes={len(scene_results)}, n={pooled_metrics['n_pixels']})\n"
        f"Pooled Spearman r={pooled_metrics['spearman_r']:.2f} (mixes day-to-day + spatial variance); "
        f"Bias={pooled_metrics['mean_bias_c']:+.2f}°C"
    )
    ax.legend(fontsize=7.5, markerscale=2)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "landsat_scatter.png")
    plt.close(fig)

    # Plot 2: Side-by-side spatial maps
    fig, axes = plt.subplots(len(map_panels), 2, figsize=(8, 3.8 * len(map_panels)), dpi=150)
    if len(map_panels) == 1:
        axes = np.array([axes])
    vmin = float(np.nanpercentile(pooled_lst, 2))
    vmax = float(np.nanpercentile(pooled_lst, 98))
    for i, (label, lst_g, tw_g) in enumerate(map_panels):
        im0 = axes[i, 0].imshow(lst_g, cmap="inferno", vmin=vmin, vmax=vmax)
        axes[i, 0].set_title(f"Landsat LST — {label}", fontsize=9)
        axes[i, 0].axis("off")
        im1 = axes[i, 1].imshow(tw_g, cmap="inferno", vmin=vmin, vmax=vmax)
        axes[i, 1].set_title(f"ThermoTwin t_surface — {label}", fontsize=9)
        axes[i, 1].axis("off")
    fig.colorbar(im1, ax=axes.ravel().tolist(), shrink=0.6, label="Surface Temperature (°C)")
    fig.savefig(RESULTS_DIR / "landsat_maps.png", bbox_inches="tight")
    plt.close(fig)

    per_scene_obs = [sr["obs_weather_metrics"] for sr in scene_results]
    per_scene_summary = {
        "mean_pearson_r": round(float(np.mean([m["pearson_r"] for m in per_scene_obs])), 3),
        "mean_spearman_r": round(float(np.mean([m["spearman_r"] for m in per_scene_obs])), 3),
        "median_spearman_r": round(float(np.median([m["spearman_r"] for m in per_scene_obs])), 3),
        "mean_bias_c": round(float(np.mean([m["mean_bias_c"] for m in per_scene_obs])), 3),
        "mean_rmse_c": round(float(np.mean([m["rmse_c"] for m in per_scene_obs])), 3),
        "mean_bias_removed_rmse_c": round(float(np.mean([m["bias_removed_rmse_c"] for m in per_scene_obs])), 3),
    }

    summary = {
        "check": "landsat_c2_l2_surface_temperature_comparison_v2",
        "kind": "real_world_validation",
        "note": (
            "Compares ThermoTwin t_surface (non-building, non-water cells aggregated to 100 m) "
            "against Landsat 8/9 C2 L2 ST_B10. Does NOT validate pedestrian feels-like temperature. "
            "Pooled correlation mixes day-to-day temperature differences with within-scene spatial correlation; "
            "prefer per-scene statistics for spatial pattern assessment."
        ),
        "warm_bias_hypothesis": (
            "Hypothesis (not proven): the warm bias may reflect uncalibrated hand-set surface gain coefficients "
            "in HeatTwin._compute(), emissivity differences vs Landsat ST_B10, 100 m mixed-pixel aggregation, "
            "or Open-Meteo ambient temperature offset."
        ),
        "n_scenes": len(scene_results),
        "per_scene_summary": per_scene_summary,
        "pooled_mixes_day_to_day_and_spatial": pooled_metrics,
        "pooled": pooled_metrics,
        "scenes": scene_results,
    }
    (RESULTS_DIR / "landsat_compare.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_landsat_comparison()
    p = res["pooled"]
    print(
        f"Landsat comparison (n_scenes={res['n_scenes']}, n_pixels={p['n_pixels']}): "
        f"Pearson r={p['pearson_r']}, Spearman r={p['spearman_r']}, "
        f"RMSE={p['rmse_c']}C, bias={p['mean_bias_c']}C, "
        f"bias-removed RMSE={p['bias_removed_rmse_c']}C"
    )
    for sr in res["scenes"]:
        m = sr["obs_weather_metrics"]
        print(
            f"  {sr['scene_id']} ({sr['overpass_ist']}): n={m['n_pixels']}, "
            f"r={m['pearson_r']}, rho={m['spearman_r']}, RMSE={m['rmse_c']}C, "
            f"bias={m['mean_bias_c']}C, brRMSE={m['bias_removed_rmse_c']}C"
        )
