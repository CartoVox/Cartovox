"""Full saved-world metric collectors and the full-world calibration cohort.

The structural cohorts in :mod:`world.calibration` measure the fast preview.
This module measures complete saved worlds — the numerical archive, the
hydrology graph, the summary, health, naming, and artifact sizes — so the
broad Phase 7 distribution list (climate, hydrology, ecology, society, health,
performance, memory, artifact size) is recorded from the same pipeline the
author runs.  Every collector tolerates a missing input and reports ``None``
rather than inventing a value.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import dataclasses
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

import numpy as np
from PIL import Image

from .calibration import (
    COHORTS, Cohort, baseline_from_summary, compare_baseline, format_summary,
    render_contact_sheet, summarize_records, calibration_source_snapshot, same_calibration_source,
)
from .manifest import read_json
from .measurements import area_mean
from .process_memory import peak_rss_mb as _peak_rss_mb
from .windows_safe import remove_tree


WORLD_CALIBRATION_SCHEMA_VERSION = 2  # spherical area means and metric gradients

#: Every metric the full-world collector records, with a reader-facing label.
WORLD_METRICS: dict[str, str] = {
    # structural
    "land_fraction": "land fraction",
    "land_component_count": "land components",
    "coast_complexity": "coast complexity (edge cells / sqrt land cells)",
    "polar_land_share": "polar land share",
    # tectonic
    "plate_count": "plates",
    "convergent_boundary_share": "convergent boundary share",
    "divergent_boundary_share": "divergent boundary share",
    "mean_plate_speed": "mean plate speed (field units)",
    "mean_crust_age_myr": "mean surface crust age (Myr)",
    "convergent_elevation_response_m": "convergent boundary uplift (m)",
    # terrain
    "land_elevation_p50_m": "land elevation median (m)",
    "land_elevation_p90_m": "land elevation P90 (m)",
    "land_relief_p90_p10_m": "land relief P90-P10 (m)",
    "mean_land_slope_m_per_km": "mean land slope (m/km)",
    "mountain_cell_share": "land cells at least 1,500 m high (share)",
    "mountain_neighbour_relief_p90_m": "mountain one-cell neighbour relief P90 (m; grid dependent)",
    # climate
    "land_temperature_mean_c": "mean land temperature (°C)",
    "land_precipitation_mean_mm": "mean land precipitation (mm/yr)",
    "land_aridity_mean": "mean land aridity index",
    "land_seasonality_mean_c": "mean land seasonal range (°C)",
    "ocean_temperature_mean_c": "area-weighted ocean temperature (°C)",
    "current_speed_p98": "ocean current speed P98 (relative vector units)",
    "current_neighbor_opposition_share": "opposing adjacent ocean-current vectors (share)",
    "sst_anomaly_abs_p97_c": "absolute SST anomaly from currents and upwelling P97 (°C)",
    "sst_anomaly_zonal_mean_max_c": "maximum absolute ocean zonal-mean SST anomaly (°C)",
    "moisture_closure_relative": "moisture budget closure (relative)",
    "moisture_ocean_share": "ocean-sourced share of precipitation",
    "moisture_recycled_share": "terrestrially recycled share of precipitation",
    "moisture_unresolved_share": "unresolved moisture share",
    "forest_share": "forest biome share of land",
    "grass_share": "grassland/savanna share of land",
    "desert_share": "desert share of land",
    "cold_share": "tundra/ice share of land",
    # hydrology
    "river_cell_share": "river cells share of land",
    "drainage_density_km_per_km2": "drainage density (km/km²)",
    "max_stream_order": "maximum Strahler order",
    "mean_river_length_km": "mean river reach length (km)",
    "basin_count": "drainage basins",
    "mean_basin_area_km2": "mean basin area (km²)",
    "closed_basin_share": "closed-basin share of basins",
    "lake_count": "lakes",
    "lake_area_km2": "lake area (km²)",
    "delta_count": "deltas",
    "land_runoff_mean_mm": "mean land runoff (mm/yr)",
    "ocean_outlet_share": "river outlets reaching the ocean",
    "bifurcation_ratio_mean": "mean Strahler bifurcation ratio (pooled)",
    "bifurcation_ratio_basin_median": "median per-basin Horton bifurcation ratio",
    "bifurcation_ratio_tokunaga": "Horton bifurcation ratio implied by side-branching",
    "hack_exponent": "Hack's law exponent (length vs basin area)",
    "hypsometric_integral_mean": "mean basin hypsometric integral",
    "reach_uphill_share": "share of reaches ending higher than they start",
    "seasonal_flow_closure": "seasonal discharge closure (relative)",
    "water_balance_ratio": "outlet discharge / land runoff volume",
    "delta_coastal_share": "deltas whose mouth touches the sea",
    # ecology
    "soil_fertility_mean": "mean land soil fertility",
    "resource_prospectivity_mean": "mean land resource prospectivity",
    "glacial_land_share": "glaciated share of land",
    "wild_crop_mean": "mean wild crop count",
    # society
    "cradle_count": "civilisation cradles",
    "town_count": "towns",
    "settlement_spacing_km": "mean nearest settlement spacing (km)",
    "route_reachability": "settlements on the main settled landmass",
    "realm_count": "realms",
    "realm_balance": "realm land balance (1 - Gini)",
    "naming_uniqueness": "naming uniqueness (1 - collision share)",
    "health_score": "simulation health score",
    "health_error_count": "health errors",
    "health_warning_count": "health warnings",
    "lore_open_question_count": "open author questions",
    # performance and artifacts
    "build_seconds": "build wall time (s)",
    "peak_rss_mb": "peak resident memory (MB)",
    "output_bytes": "world folder size (bytes)",
    "canonical_bytes": "simulation and map bytes",
    "atlas_plate_bytes": "atlas plate bytes",
    "deferred_plate_count": "deferred atlas plates",
    "atlas_complete": "atlas complete (1/0)",
}

FOREST_TERMS = ("forest", "rain", "taiga", "wood", "jungle", "mangrove")
GRASS_TERMS = ("grass", "savanna", "steppe", "prairie", "shrub", "scrub")
DESERT_TERMS = ("desert", "dune", "arid", "salt")
COLD_TERMS = ("tundra", "ice", "glacier", "polar", "snow")


def _mean(values: np.ndarray | None) -> float | None:
    if values is None or values.size == 0:
        return None
    return float(np.mean(values))


def _flood_components(mask: np.ndarray) -> np.ndarray:
    """Four-connected labels with longitude wrap; -1 outside the mask."""

    height, width = mask.shape
    labels = np.full(mask.shape, -1, dtype=np.int32)
    current = 0
    for start_row, start_col in zip(*np.nonzero(mask)):
        if labels[start_row, start_col] >= 0:
            continue
        stack = [(int(start_row), int(start_col))]
        labels[start_row, start_col] = current
        while stack:
            row, col = stack.pop()
            for d_row, d_col in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n_row = row + d_row
                n_col = (col + d_col) % width
                if n_row < 0 or n_row >= height:
                    continue
                if mask[n_row, n_col] and labels[n_row, n_col] < 0:
                    labels[n_row, n_col] = current
                    stack.append((n_row, n_col))
        current += 1
    return labels


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float,
                  radius_km: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2)
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(a)))


def _gini(values: Sequence[float]) -> float | None:
    array = np.sort(np.asarray([float(v) for v in values if v is not None]))
    if array.size == 0 or float(array.sum()) <= 0:
        return None
    index = np.arange(1, array.size + 1)
    return float((2 * np.sum(index * array)) / (array.size * array.sum())
                 - (array.size + 1) / array.size)


def _biome_groups(biome_areas: Sequence[Mapping[str, Any]]) -> dict[str, float | None]:
    total = sum(float(row.get("area_km2") or 0.0) for row in biome_areas)
    if total <= 0:
        return {"forest_share": None, "grass_share": None,
                "desert_share": None, "cold_share": None}
    shares = {"forest": 0.0, "grass": 0.0, "desert": 0.0, "cold": 0.0}
    for row in biome_areas:
        name = str(row.get("biome") or "").lower()
        if name == "ocean":
            continue
        area = float(row.get("area_km2") or 0.0)
        if any(term in name for term in COLD_TERMS):
            shares["cold"] += area
        elif any(term in name for term in DESERT_TERMS):
            shares["desert"] += area
        elif any(term in name for term in FOREST_TERMS):
            shares["forest"] += area
        elif any(term in name for term in GRASS_TERMS):
            shares["grass"] += area
    land = sum(float(row.get("area_km2") or 0.0) for row in biome_areas
               if str(row.get("biome") or "").lower() != "ocean")
    if land <= 0:
        return {f"{key}_share": None for key in shares}
    return {f"{key}_share": value / land for key, value in shares.items()}


def collect_world_metrics(world_dir: str | Path) -> dict[str, Any]:
    """Return every ``WORLD_METRICS`` key for one saved world."""

    root = Path(world_dir)
    metrics: dict[str, Any] = {key: None for key in WORLD_METRICS}
    notes: list[str] = []
    config = read_json(str(root / "world_config.json"), {}) or {}
    radius_km = float(config.get("radius_km") or 6371.0)
    summary = read_json(str(root / "world_summary.json"), {}) or {}
    archive_path = root / "world_data.npz"
    fields: dict[str, np.ndarray] = {}
    if archive_path.is_file():
        with np.load(archive_path, allow_pickle=False) as archive:
            for name in ("elevation", "land", "temp_annual", "temp_warmest",
                         "temp_coldest", "precip_annual", "aridity",
                         "runoff_annual_mm", "is_river", "stream_order",
                         "drainage_basin_id", "lake", "lake_id",
                         "plate_id", "boundary_type", "plate_velocity_east",
                         "plate_velocity_north", "surface_crust_age_myr",
                         "soil_fertility", "resource_prospectivity",
                         "glacial_intensity", "wild_crop_count", "realm",
                         "precip_ocean_source_mm", "precip_recycled_source_mm",
                         "precip_unresolved_source_mm", "current_u", "current_v",
                         "sst_anomaly"):
                if name in archive:
                    fields[name] = np.asarray(archive[name])
    else:
        notes.append("world_data.npz missing; field metrics unavailable")

    land = fields.get("land")
    if land is not None:
        land = land.astype(bool)
        height, width = land.shape
        latitudes = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
        weights = np.cos(np.radians(latitudes))[:, None] * np.ones((1, width))
        land_weight = float(np.sum(weights * land))
        metrics["land_fraction"] = land_weight / float(np.sum(weights))
        labels = _flood_components(land)
        metrics["land_component_count"] = float(labels.max() + 1)
        coast = land & (
            ~np.roll(land, 1, axis=1) | ~np.roll(land, -1, axis=1)
            | ~np.roll(land, 1, axis=0) | ~np.roll(land, -1, axis=0))
        metrics["coast_complexity"] = (
            float(coast.sum()) / math.sqrt(max(1.0, float(land.sum()))))
        polar = np.abs(latitudes) >= 66.5
        metrics["polar_land_share"] = (
            float(np.sum((weights * land)[polar])) / max(land_weight, 1e-9))
        cell_km = 2 * math.pi * radius_km / width

        elevation = fields.get("elevation")
        if elevation is not None:
            land_elev = elevation[land]
            if land_elev.size:
                metrics["land_elevation_p50_m"] = float(np.percentile(land_elev, 50))
                metrics["land_elevation_p90_m"] = float(np.percentile(land_elev, 90))
                metrics["land_relief_p90_p10_m"] = float(
                    np.percentile(land_elev, 90) - np.percentile(land_elev, 10))
                from .sphere import Grid
                grid = Grid(width, height, radius_km)
                grad_x, grad_y = grid.gradient(elevation.astype(float))
                slope = np.hypot(grad_x, grad_y)
                metrics["mean_land_slope_m_per_km"] = area_mean(slope, weights, land)
                mountain = land & (elevation >= 1500) & np.isfinite(elevation)
                metrics["mountain_cell_share"] = float(mountain.sum()) / max(1, int(land.sum()))
                if mountain.any():
                    grid = Grid(width, height, radius_km)
                    low, high = elevation.copy(), elevation.copy()
                    for dy in (-1, 0, 1):
                        row = grid.roll_y(elevation, dy) if dy else elevation
                        for dx in (-1, 0, 1):
                            if not (dx or dy):
                                continue
                            neighbour = grid.roll_x(row, dx) if dx else row
                            np.minimum(low, neighbour, out=low)
                            np.maximum(high, neighbour, out=high)
                    metrics["mountain_neighbour_relief_p90_m"] = float(
                        np.percentile((high - low)[mountain], 90))

        plate_id = fields.get("plate_id")
        boundary = fields.get("boundary_type")
        if plate_id is not None:
            metrics["plate_count"] = float(len(np.unique(plate_id)))
        if boundary is not None:
            active = boundary > 0
            total = float(active.sum())
            if total:
                # Boundary classes follow the tectonics module: 1 divergent,
                # 2/3 convergent (collision/subduction), higher transform.
                metrics["convergent_boundary_share"] = float(
                    np.sum(np.isin(boundary, (2, 3)))) / total
                metrics["divergent_boundary_share"] = float(
                    np.sum(boundary == 1)) / total
                if elevation is not None and land_elev.size:
                    convergent_land = land & np.isin(boundary, (2, 3))
                    if convergent_land.any():
                        metrics["convergent_elevation_response_m"] = (
                            area_mean(elevation, weights, convergent_land)
                            - area_mean(elevation, weights, land))
        if "plate_velocity_east" in fields and "plate_velocity_north" in fields:
            speed = np.hypot(fields["plate_velocity_east"],
                             fields["plate_velocity_north"])
            metrics["mean_plate_speed"] = area_mean(speed, weights)
        if "surface_crust_age_myr" in fields:
            metrics["mean_crust_age_myr"] = area_mean(fields["surface_crust_age_myr"], weights)

        for key, name in (("land_temperature_mean_c", "temp_annual"),
                          ("land_precipitation_mean_mm", "precip_annual"),
                          ("land_aridity_mean", "aridity"),
                          ("land_runoff_mean_mm", "runoff_annual_mm"),
                          ("soil_fertility_mean", "soil_fertility"),
                          ("resource_prospectivity_mean",
                           "resource_prospectivity"),
                          ("wild_crop_mean", "wild_crop_count")):
            if name in fields:
                metrics[key] = area_mean(fields[name], weights, land)
        if "temp_warmest" in fields and "temp_coldest" in fields:
            metrics["land_seasonality_mean_c"] = area_mean(
                fields["temp_warmest"] - fields["temp_coldest"], weights, land)
        ocean = ~land
        if ocean.any():
            if "temp_annual" in fields:
                metrics["ocean_temperature_mean_c"] = area_mean(fields["temp_annual"], weights, ocean)
            if "current_u" in fields and "current_v" in fields:
                u, v = fields["current_u"], fields["current_v"]
                speed = np.hypot(u, v)
                metrics["current_speed_p98"] = float(np.percentile(speed[ocean], 98))
                moving = ocean & (speed > 1e-6)
                east = moving & np.roll(moving, -1, axis=1)
                south = moving[:-1] & moving[1:]
                east_dot = u * np.roll(u, -1, axis=1) + v * np.roll(v, -1, axis=1)
                south_dot = u[:-1] * u[1:] + v[:-1] * v[1:]
                pairs = int(east.sum() + south.sum())
                metrics["current_neighbor_opposition_share"] = (
                    float(np.count_nonzero(east_dot[east] < 0)
                          + np.count_nonzero(south_dot[south] < 0)) / pairs
                    if pairs else 0.0)
            if "sst_anomaly" in fields:
                anomaly = fields["sst_anomaly"]
                metrics["sst_anomaly_abs_p97_c"] = float(
                    np.percentile(np.abs(anomaly[ocean]), 97))
                row_mean = np.where(ocean, anomaly, 0.0).sum(axis=1) / np.maximum(
                    ocean.sum(axis=1), 1)
                metrics["sst_anomaly_zonal_mean_max_c"] = float(np.max(np.abs(row_mean)))
        if "glacial_intensity" in fields:
            metrics["glacial_land_share"] = area_mean(
                fields["glacial_intensity"] > 0.5, weights, land)
        if "is_river" in fields:
            river = fields["is_river"].astype(bool) & land
            metrics["river_cell_share"] = float(river.sum()) / max(1.0, float(land.sum()))
            metrics["drainage_density_km_per_km2"] = (
                float(river.sum()) * cell_km
                / max(1.0, float(land.sum()) * cell_km * cell_km))
        if "stream_order" in fields:
            order = fields["stream_order"]
            positive = order[order > 0]
            metrics["max_stream_order"] = float(positive.max()) if positive.size else 0.0
        if "lake" in fields:
            lake = fields["lake"].astype(bool)
            metrics["lake_area_km2"] = float(lake.sum()) * cell_km * cell_km
            if "lake_id" in fields:
                ids = fields["lake_id"][lake]
                metrics["lake_count"] = float(len(np.unique(ids))) if ids.size else 0.0
            else:
                metrics["lake_count"] = float(_flood_components(lake).max() + 1)
        if "realm" in fields:
            realm = fields["realm"][land]
            claimed = realm[realm >= 0]
            counts = np.bincount(claimed.astype(np.int64)) if claimed.size else np.zeros(0)
            counts = counts[counts > 0]
            metrics["realm_count"] = float(counts.size)
            gini = _gini(counts.tolist()) if counts.size > 1 else 0.0
            metrics["realm_balance"] = None if gini is None else 1.0 - gini
        if "precip_annual" in fields:
            total_precip = float(np.sum(
                weights * fields["precip_annual"].astype(float)))
            for key, name in (("moisture_ocean_share", "precip_ocean_source_mm"),
                              ("moisture_recycled_share",
                               "precip_recycled_source_mm"),
                              ("moisture_unresolved_share",
                               "precip_unresolved_source_mm")):
                if name in fields and total_precip > 0:
                    metrics[key] = float(np.sum(
                        weights * fields[name].astype(float))) / total_precip

    provenance = read_json(str(root / "moisture_provenance.json"), {}) or {}
    if provenance.get("closure_relative") is not None:
        metrics["moisture_closure_relative"] = float(provenance["closure_relative"])

    metrics.update(_biome_groups(summary.get("biome_areas") or []))

    graph = read_json(str(root / "hydrology_graph.json"), {}) or {}
    basins = graph.get("drainage_basins") or []
    if basins:
        metrics["basin_count"] = float(len(basins))
        areas = [float(row.get("area_km2") or 0.0) for row in basins]
        metrics["mean_basin_area_km2"] = float(np.mean(areas)) if areas else None
        closed = sum(1 for row in basins
                     if str(row.get("terminal_kind") or "").lower()
                     in ("closed_lake", "closed_sink", "sink", "loop"))
        metrics["closed_basin_share"] = closed / len(basins)
    reaches = graph.get("river_reaches") or []
    if reaches:
        lengths = [float(row.get("length_km") or 0.0) for row in reaches]
        metrics["mean_river_length_km"] = float(np.mean(lengths))
    lakes = graph.get("lakes") or []
    if lakes and metrics["lake_count"] is None:
        metrics["lake_count"] = float(len(lakes))
    diagnostics = summary.get("river_diagnostics") or {}
    if diagnostics.get("ocean_outlet_share") is not None:
        metrics["ocean_outlet_share"] = float(diagnostics["ocean_outlet_share"])
    deltas = summary.get("deltas")
    if isinstance(deltas, list):
        metrics["delta_count"] = float(len(deltas))
    elif diagnostics.get("delta_count") is not None:
        metrics["delta_count"] = float(diagnostics["delta_count"])

    cradles = summary.get("cradles") or []
    towns = summary.get("towns") or []
    metrics["cradle_count"] = float(len(cradles))
    metrics["town_count"] = float(len(towns))
    settlements = [row for row in (*cradles, *towns)
                   if row.get("lat") is not None and row.get("lon") is not None]
    if len(settlements) >= 2:
        nearest = []
        for index, row in enumerate(settlements):
            best = None
            for other_index, other in enumerate(settlements):
                if other_index == index:
                    continue
                distance = _haversine_km(
                    float(row["lat"]), float(row["lon"]),
                    float(other["lat"]), float(other["lon"]), radius_km)
                if best is None or distance < best:
                    best = distance
            nearest.append(best)
        metrics["settlement_spacing_km"] = float(np.mean(nearest))
    if land is not None and settlements:
        labels = _flood_components(land)
        components = []
        for row in settlements:
            try:
                r, c = int(row["row"]), int(row["col"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= r < labels.shape[0] and 0 <= c < labels.shape[1]:
                components.append(int(labels[r, c]))
        if components:
            settled = [value for value in components if value >= 0]
            if settled:
                dominant = max(set(settled), key=settled.count)
                metrics["route_reachability"] = (
                    settled.count(dominant) / len(components))
            else:
                metrics["route_reachability"] = 0.0

    registry = read_json(str(root / "name_registry.json"), {}) or {}
    audit = registry.get("audit") or {}
    records = registry.get("records") or []
    if records:
        collisions = float(audit.get("exact_collisions") or 0)
        metrics["naming_uniqueness"] = 1.0 - collisions / len(records)

    health = read_json(str(root / "simulation_health.json"), {}) or {}
    if health:
        if health.get("score") is not None:
            metrics["health_score"] = float(health["score"])
        counts = health.get("counts") or {}
        # simulation_health.json counts them as "errors" and "warnings";
        # reading the singular keys left both at 0, so the cohort's "health
        # reported errors" warning could never fire.
        metrics["health_error_count"] = float(counts.get("errors") or 0)
        metrics["health_warning_count"] = float(counts.get("warnings") or 0)
    lore = read_json(str(root / "world_lore.json"), {}) or {}
    questions = lore.get("author_questions")
    if isinstance(questions, list):
        metrics["lore_open_question_count"] = float(sum(
            1 for row in questions
            if not isinstance(row, dict) or not row.get("answer")))

    from .hydrology_metrics import hydrology_metrics
    try:
        river_metrics = hydrology_metrics(root)["metrics"]
    except (OSError, ValueError, KeyError) as error:
        river_metrics = {}
        notes.append(f"hydrology metrics unavailable: {error}")
    for key in ("bifurcation_ratio_mean", "bifurcation_ratio_basin_median",
                "bifurcation_ratio_tokunaga", "hack_exponent",
                "hypsometric_integral_mean", "reach_uphill_share",
                "seasonal_flow_closure", "water_balance_ratio",
                "delta_coastal_share"):
        if river_metrics.get(key) is not None:
            metrics[key] = float(river_metrics[key])

    from .storage import world_breakdown
    breakdown = world_breakdown(str(root))
    metrics["output_bytes"] = float(breakdown["total_bytes"])
    metrics["canonical_bytes"] = float(breakdown["categories"]["canonical"]["bytes"])
    metrics["atlas_plate_bytes"] = float(
        breakdown["categories"]["atlas_plates"]["bytes"])
    render = summary.get("atlas_render") or {}
    if render:
        metrics["deferred_plate_count"] = float(len(render.get("deferred") or []))
        metrics["atlas_complete"] = 1.0 if render.get("complete") else 0.0

    return {
        "schema_version": WORLD_CALIBRATION_SCHEMA_VERSION,
        "world_dir": str(root),
        "metrics": metrics,
        "available": sorted(key for key, value in metrics.items()
                            if value is not None),
        "missing": sorted(key for key, value in metrics.items() if value is None),
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Full-world cohort execution
# ---------------------------------------------------------------------------

WORLD_COHORTS = {
    "fast": Cohort(
        "fast", "pull-request full-world tendency check",
        COHORTS["fast"].seeds, 180, 90),
    "standard": Cohort(
        "standard", "scheduled full-world calibration",
        COHORTS["standard"].seeds, 360, 180),
    "release": Cohort(
        "release", "release-candidate full-world calibration",
        COHORTS["release"].seeds, 720, 360),
    "full": Cohort(
        "full", "shipping-resolution six-seed calibration without iteration shortcuts",
        COHORTS["fast"].seeds, 1440, 720),
}


def _thumbnail(world_dir: Path) -> str | None:
    from .preview import image_to_base64

    for name in ("01_relief.png", "02_biomes.png"):
        path = world_dir / name
        if path.is_file():
            with Image.open(path) as image:
                return image_to_base64(
                    image.convert("RGB").resize((360, 180)), format="JPEG",
                    quality=80)
    return None


def build_saved_world(seed: int, *, preset: str, width: int, height: int,
                      out_dir: str) -> dict[str, Any]:
    """Generate one compact saved world without atlas plates."""

    from generate import build_world
    from .presets import get_preset_config

    cfg = get_preset_config(preset)
    changes = dict(seed=int(seed), width=int(width), height=int(height), out_dir=out_dir)
    if width < 1440 or height < 720:
        changes.update(moisture_iterations=min(cfg.moisture_iterations, 140),
                       current_iterations=min(cfg.current_iterations, 500))
    cfg = dataclasses.replace(cfg, **changes)
    started = time.time()
    before = _peak_rss_mb()
    stats = build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    return {
        "stats": stats,
        "build_seconds": time.time() - started,
        "peak_rss_mb": max(_peak_rss_mb(), before),
        "simulation_settings": {"width": cfg.width, "height": cfg.height,
                                "moisture_iterations": cfg.moisture_iterations,
                                "current_iterations": cfg.current_iterations},
    }


def _isolated_saved_world(seed: int, **kwargs) -> dict:
    """Keep per-world timing/RSS independent of earlier worlds and collectors."""
    with tempfile.TemporaryDirectory(prefix="cartovox-calibration-worker-") as folder:
        result_path = Path(folder) / "result.json"
        code = """import json, sys
from pathlib import Path
from world.calibration_world import build_saved_world
result = build_saved_world(int(sys.argv[1]), **json.loads(sys.argv[2]))
result.pop('stats', None)
Path(sys.argv[3]).write_text(json.dumps(result), encoding='utf-8')
"""
        subprocess.run([sys.executable, "-u", "-c", code, str(seed),
                        json.dumps(kwargs), str(result_path)],
                       cwd=Path(__file__).resolve().parents[1], check=True)
        return json.loads(result_path.read_text(encoding="utf-8"))


def run_world_calibration(
    cohort_name: str,
    *,
    preset: str = "balanced",
    out_dir: Path | str = "out/calibration-worlds",
    baseline_path: Path | str | None = None,
    drift_note: str = "",
    world_builder: Callable[..., Mapping[str, Any]] = build_saved_world,
    keep_worlds: bool = False,
    seeds: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Generate the cohort's compact worlds and record every collector."""

    cohort = WORLD_COHORTS[cohort_name]
    source_before = calibration_source_snapshot()
    if seeds is not None:
        cohort = Cohort(cohort.name, cohort.purpose, tuple(int(s) for s in seeds),
                        cohort.width, cohort.height)
    root = Path(out_dir) / f"{cohort.name}-{preset}"
    root.mkdir(parents=True, exist_ok=True)
    worlds_root = root / "worlds"
    worlds_root.mkdir(exist_ok=True)
    records = []
    for seed in cohort.seeds:
        world_dir = worlds_root / f"seed-{seed}"
        if world_dir.exists():
            remove_tree(world_dir)
        try:
            builder = _isolated_saved_world if world_builder is build_saved_world else world_builder
            built = dict(builder(
                seed, preset=preset, width=cohort.width, height=cohort.height,
                out_dir=str(world_dir)))
            collected = collect_world_metrics(world_dir)
            metrics = dict(collected["metrics"])
            metrics["build_seconds"] = float(built.get("build_seconds") or 0.0)
            metrics["peak_rss_mb"] = float(built.get("peak_rss_mb") or 0.0)
            warnings = []
            if metrics.get("health_error_count"):
                warnings.append("simulation health reported errors")
            if metrics.get("moisture_closure_relative") not in (None, 0.0) and (
                    float(metrics["moisture_closure_relative"]) > 1e-8):
                warnings.append("moisture budget did not close")
            if (metrics.get("route_reachability") is not None
                    and metrics["route_reachability"] < 0.5):
                warnings.append("most settlements are off the main landmass")
            records.append({
                "seed": seed, "status": "passed",
                "attempts": 1, "fallback_jobs": 0,
                "simulation_settings": built.get("simulation_settings"),
                "metrics": {key: value for key, value in metrics.items()
                            if value is not None},
                # Build resources are injected after the saved-world collector;
                # report only values that remain unavailable in this record.
                "missing_metrics": [key for key in collected["missing"]
                                    if metrics.get(key) is None],
                "warnings": warnings,
                "thumbnail": _thumbnail(world_dir),
            })
        except Exception as error:  # a failed seed is calibration evidence
            records.append({
                "seed": seed, "status": "failed",
                "attempts": 1, "fallback_jobs": 0,
                "error": f"{type(error).__name__}: {error}",
            })
        finally:
            if not keep_worlds and world_dir.exists():
                shutil.rmtree(world_dir, ignore_errors=True)
    summary = summarize_records(
        records, cohort=cohort, preset=preset, metric_labels=WORLD_METRICS)
    summary["kind"] = "full-world"
    summary["schema_version"] = WORLD_CALIBRATION_SCHEMA_VERSION
    source_after = calibration_source_snapshot()
    summary["source"] = source_after
    summary["source_unchanged"] = same_calibration_source(source_before, source_after)
    summary["execution"] = {"requested_jobs": len(cohort.seeds), "attempted_jobs": len(records),
                            "failed_jobs": summary["failure_count"], "fallback_jobs": 0,
                            "policy": "One attempt per seed; no fallback, retry or substitute world."}
    comparison = None
    if baseline_path:
        baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        comparison = compare_baseline(summary, baseline)
    raw_path = root / "raw.json"
    raw_path.write_text(json.dumps({
        "schema_version": WORLD_CALIBRATION_SCHEMA_VERSION,
        "kind": "full-world",
        "summary": summary, "comparison": comparison, "source_before": source_before,
        "drift_note": drift_note,
        "records": [{key: value for key, value in row.items()
                     if key != "thumbnail"} for row in records],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary_path = root / "summary.md"
    summary_path.write_text(
        format_summary(summary, comparison, drift_note,
                       title="Atlas full-world calibration"),
        encoding="utf-8")
    contact_path = render_contact_sheet(
        records, root / "contact-sheet.png", caption_metrics=(
            ("land_fraction", "land {:.1%}"),
            ("basin_count", "basins {:.0f}"),
            ("health_score", "health {:.0f}"),
        ))
    return {
        "summary": summary, "comparison": comparison,
        "requires_explanation": bool(
            comparison and comparison["requires_explanation"]
            and not drift_note.strip()),
        "raw": str(raw_path), "human_summary": str(summary_path),
        "contact_sheet": str(contact_path),
        "baseline": baseline_from_summary(summary),
    }
