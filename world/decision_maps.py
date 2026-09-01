"""Transparent decision-oriented maps composed from saved world fields.

These recipes answer authoring questions without pretending that normalized
indices are new physical simulations. Every composite publishes its inputs,
normalizations, assumptions, limitations, provenance, and component layers.
"""

from __future__ import annotations

import json
import os
from types import MappingProxyType
from typing import Mapping

import numpy as np
from PIL import Image

from .sphere import Grid, jump_flood_distance


DERIVED_MAP_SCHEMA_VERSION = 1
SEASONS = ("midwinter", "spring", "midsummer", "autumn")

WATER_SECURITY_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "water_security",
    "title": "Water security & drought resilience",
    "classification": "deterministic authoring proxy",
    "question": "Where is water access comparatively robust, and why?",
    "inputs": [
        {"field": "aridity", "units": "x Koppen dry threshold",
         "role": "annual moisture adequacy", "normalization": "0 to 1 by 1.5x"},
        {"field": "runoff_annual_mm", "units": "mm/year",
         "role": "annual renewable surface-water supply", "normalization": "log 0 to 1200 mm"},
        {"field": "groundwater_storage_mm", "units": "mm",
         "role": "shallow groundwater buffer", "normalization": "log 0 to 2500 mm"},
        {"field": "four seasonal precipitation rates", "units": "mm/year rate",
         "role": "dry-season reliability", "normalization": "minimum divided by mean"},
        {"field": "river and lake masks", "units": "km from water",
         "role": "surface-water accessibility", "normalization": "exp(-distance/250 km)"},
        {"field": "suitability", "units": "relative index",
         "role": "settlement-attraction pressure proxy", "normalization": "saved 0 to 1 index"},
    ],
    "composite": {
        "supply_weights": {
            "annual_moisture": 0.24, "dry_season_runoff": 0.22,
            "groundwater_buffer": 0.20, "surface_water_access": 0.18,
            "seasonal_reliability": 0.16,
        },
        "pressure_adjustment": "multiply supply by 1 - 0.18 x settlement attraction",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world_data.npz fields",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by archive timestamp and recipe version",
        "invalidation_stages": ["climate", "hydrology", "civilization", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no numeric confidence interval",
        "missing": "the current archive has no closed moisture-budget residual or demand volume",
    },
    "limitations": [
        "This is a comparative authoring index, not literal water reserves.",
        "Four seasonal samples do not predict individual drought years.",
        "Settlement suitability is attraction pressure, not population or withdrawals.",
        "Aquifer storage is a shallow model proxy, not a pumping-yield forecast.",
        "Infrastructure, water rights, contamination, and engineered storage are not modeled.",
    ],
})

AGRICULTURAL_CALENDAR_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "agricultural_calendar",
    "title": "Agricultural calendar & growing windows",
    "classification": "deterministic authoring proxy",
    "question": "Which of the four solved seasonal samples can support crops, and what limits the best window?",
    "inputs": [
        {"field": "four seasonal temperatures", "units": "deg C",
         "role": "cold and heat constraints", "normalization": "soft 2 to 10 C cold ramp and 30 to 42 C heat ramp"},
        {"field": "four seasonal precipitation rates", "units": "mm/year rate",
         "role": "seasonal moisture", "normalization": "0 to 600 mm/year-rate availability with excess-rain drainage penalty"},
        {"field": "river/lake distance and shallow groundwater", "units": "km and mm",
         "role": "irrigation-access proxy", "normalization": "250 km distance decay and log 0 to 2500 mm storage"},
        {"field": "soil fertility, depth, drainage, and rockiness", "units": "saved field units",
         "role": "soil constraints", "normalization": "bounded component blend"},
        {"field": "elevation-derived local slope", "units": "rise/run",
         "role": "terrain constraint", "normalization": "0 to 0.12 slope"},
        {"field": "farming potential and wild crop count", "units": "relative index and count",
         "role": "domestication context", "normalization": "saved potential plus count capped at six"},
    ],
    "composite": {
        "season_score": "temperature suitability x (0.55 water support + 0.45 soil/terrain support)",
        "viable_threshold": 0.55,
        "window_count": "number of four seasonal samples meeting the threshold",
        "range": [0, 4],
    },
    "provenance": {
        "source": "saved world_data.npz fields",
        "calculation": "deterministic and revision-local",
        "temporal_resolution": "four named seasonal samples per local year",
        "cache": "dynamic-map cache keyed by archive timestamp and recipe version",
        "invalidation_stages": ["climate", "hydrology", "surface", "domestication", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no crop-yield confidence interval",
        "missing": "monthly weather, crop-specific phenology, irrigation infrastructure, and farm management",
    },
    "limitations": [
        "Four seasonal samples are not a monthly planting calendar.",
        "Scores are comparative growing-condition proxies, not crop yields.",
        "The generic thermal envelope does not replace crop-specific phenology.",
        "Surface-water distance and shallow groundwater do not prove irrigation access.",
        "Domestication context describes local potential and wild ancestors, not present-day adoption.",
    ],
})

FLOODPLAIN_EXPOSURE_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "floodplain_exposure",
    "title": "Floodplain & settlement exposure",
    "classification": "deterministic exposure authoring proxy",
    "question": "Where do solved floodplain signals overlap places and routes authors care about?",
    "inputs": [
        {"field": "floodplain_width_km", "units": "km",
         "role": "active floodplain geometry proxy", "normalization": "0 to 25 km"},
        {"field": "discharge_peak_m3s and stream_order", "units": "m3/s and Strahler order",
         "role": "channel magnitude", "normalization": "log 0 to 10000 m3/s and order 0 to 6"},
        {"field": "elevation-derived local relief", "units": "m",
         "role": "low-relief amplification", "normalization": "inverse 0 to 500 m neighborhood relief"},
        {"field": "four seasonal runoff totals", "units": "mm",
         "role": "runoff seasonality", "normalization": "seasonal range divided by mean"},
        {"field": "river/lake distance", "units": "km",
         "role": "surface-water adjacency", "normalization": "exp(-distance/100 km)"},
        {"field": "saved settlements, roads, and author landmarks", "units": "km from asset",
         "role": "story asset intersection", "normalization": "exp(-distance/180 km)"},
    ],
    "composite": {
        "hazard_weights": {
            "floodplain_width": 0.30, "peak_discharge": 0.20,
            "stream_order": 0.15, "low_relief": 0.15,
            "runoff_seasonality": 0.10, "water_adjacency": 0.10,
        },
        "asset_adjustment": "hazard x (0.35 + 0.65 x asset proximity)",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world fields plus world summary, GeoJSON roads, and author overrides",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by archive and feature-file timestamps plus recipe version",
        "invalidation_stages": ["hydrology", "civilization", "settlement", "lore", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no return-period probability",
        "missing": "hydraulic inundation, levees, drainage works, storm surge, and observed flood frequency",
    },
    "limitations": [
        "This is an exposure authoring layer, not an engineering flood-frequency model.",
        "Floodplain width and peak discharge are solver-scale proxies, not parcel inundation depths.",
        "Asset proximity reports overlap potential, not damage, casualties, or economic loss.",
        "Roads and author landmarks come from the active saved revision and its durable overrides.",
        "Coastal storm surge, defenses, urban drainage, and climate-change scenarios are not modeled.",
    ],
})

DERIVED_MAP_RECIPES = MappingProxyType({
    "water_security": WATER_SECURITY_RECIPE,
    "agricultural_calendar": AGRICULTURAL_CALENDAR_RECIPE,
    "floodplain_exposure": FLOODPLAIN_EXPOSURE_RECIPE,
})


def derived_map_recipe(view_id: str) -> dict | None:
    recipe = DERIVED_MAP_RECIPES.get(str(view_id or ""))
    if recipe is None:
        return None
    composite = dict(recipe["composite"])
    for key, value in tuple(composite.items()):
        if isinstance(value, Mapping):
            composite[key] = dict(value)
    return {
        **recipe,
        "inputs": [dict(row) for row in recipe["inputs"]],
        "composite": composite,
        "provenance": dict(recipe["provenance"]),
        "uncertainty": dict(recipe["uncertainty"]),
        "limitations": list(recipe["limitations"]),
    }


def _resize(field: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    source = np.asarray(field, dtype=float)
    if source.shape == shape:
        return source
    if source.ndim != 2 or min(source.shape) < 1:
        raise ValueError("decision-map inputs must be two-dimensional")
    if (shape[0] % source.shape[0] == 0
            and shape[1] % source.shape[1] == 0
            and shape[0] // source.shape[0] == shape[1] // source.shape[1]):
        from .upsample import upsample_continuous
        return upsample_continuous(source, shape[0] // source.shape[0])
    image = Image.fromarray(source.astype(np.float32), mode="F")
    return np.asarray(image.resize(
        (shape[1], shape[0]), Image.Resampling.BICUBIC), dtype=float)


def water_security_fields(fields: Mapping[str, np.ndarray],
                          *, radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Calculate the composite and all inspectable component layers."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("water-security land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    aridity = np.maximum(field("aridity"), 0.0)
    runoff = np.maximum(field("runoff_annual_mm"), 0.0)
    groundwater = np.maximum(field("groundwater_storage_mm"), 0.0)
    suitability = np.clip(field("suitability"), 0.0, 1.0)
    seasonal = np.stack([
        np.maximum(field(f"season_{season}_precip_raw"), 0.0)
        for season in SEASONS
    ])
    seasonal_mean = np.mean(seasonal, axis=0)
    seasonal_reliability = np.divide(
        np.min(seasonal, axis=0), np.maximum(seasonal_mean, 1e-6),
        out=np.zeros(shape, dtype=float), where=seasonal_mean > 0.0)
    seasonal_reliability = np.clip(seasonal_reliability, 0.0, 1.0)
    dry_season_runoff = runoff * seasonal_reliability

    grid = Grid(shape[1], shape[0], float(radius_km))
    distance_km = _surface_water_distance(fields, shape, grid)
    surface_access = np.exp(-distance_km / 250.0)

    annual_moisture = np.clip(aridity / 1.5, 0.0, 1.0)
    dry_runoff_index = np.clip(
        np.log1p(dry_season_runoff) / np.log1p(1200.0), 0.0, 1.0)
    groundwater_buffer = np.clip(
        np.log1p(groundwater) / np.log1p(2500.0), 0.0, 1.0)
    supply = (
        0.24 * annual_moisture
        + 0.22 * dry_runoff_index
        + 0.20 * groundwater_buffer
        + 0.18 * surface_access
        + 0.16 * seasonal_reliability
    )
    security = np.clip(supply * (1.0 - 0.18 * suitability), 0.0, 1.0)
    drought_exposure = np.clip(1.0 - (
        0.35 * annual_moisture
        + 0.25 * seasonal_reliability
        + 0.20 * dry_runoff_index
        + 0.20 * groundwater_buffer
    ), 0.0, 1.0)

    def land_only(values: np.ndarray) -> np.ndarray:
        return np.where(land, np.asarray(values, dtype=np.float32), np.nan)

    return {
        "water_security_index": land_only(security),
        "drought_exposure_index": land_only(drought_exposure),
        "dry_season_runoff_proxy_mm": land_only(dry_season_runoff),
        "surface_water_distance_km": land_only(distance_km),
        "groundwater_storage_mm": land_only(groundwater),
        "seasonal_reliability": land_only(seasonal_reliability),
        "aridity_ratio": land_only(aridity),
        "settlement_attraction": land_only(suitability),
    }


def _surface_water_distance(fields: Mapping[str, np.ndarray],
                            shape: tuple[int, int], grid: Grid) -> np.ndarray:
    surface_water = (np.asarray(fields["is_river"], dtype=bool)
                     | np.asarray(fields["lake"], dtype=bool))
    if surface_water.shape != shape:
        raise ValueError("surface-water masks must match the saved land grid")
    distance_km, _seed = jump_flood_distance(grid, surface_water)
    return distance_km


def agricultural_calendar_fields(
        fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Return four growing-condition samples and best-window constraints."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("agricultural-calendar land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    grid = Grid(shape[1], shape[0], float(radius_km))
    elevation = field("elevation")
    east, north = grid.gradient(elevation)
    slope = np.hypot(east, north) / 1000.0
    slope_support = 1.0 - np.clip(slope / 0.12, 0.0, 1.0)

    fertility = np.clip(field("soil_fertility"), 0.0, 1.0)
    depth = np.clip(field("soil_depth_m") / 2.0, 0.0, 1.0)
    drainage = np.clip(field("soil_drainage"), 0.0, 1.0)
    drainage_support = 1.0 - np.clip(
        np.abs(drainage - 0.65) / 0.65, 0.0, 1.0)
    rock_support = 1.0 - np.clip(field("soil_rockiness"), 0.0, 1.0)
    soil_support = np.clip(
        0.34 * fertility + 0.20 * depth + 0.20 * drainage_support
        + 0.14 * rock_support + 0.12 * slope_support, 0.0, 1.0)

    distance_km = _surface_water_distance(fields, shape, grid)
    surface_access = np.exp(-distance_km / 250.0)
    groundwater = np.maximum(field("groundwater_storage_mm"), 0.0)
    groundwater_support = np.clip(
        np.log1p(groundwater) / np.log1p(2500.0), 0.0, 1.0)

    temperatures = np.stack([
        field(f"season_{season}_temperature") for season in SEASONS
    ])
    precipitation = np.stack([
        np.maximum(field(f"season_{season}_precip_raw"), 0.0)
        for season in SEASONS
    ])
    cold_support = np.clip((temperatures - 2.0) / 8.0, 0.0, 1.0)
    heat_support = np.clip((42.0 - temperatures) / 12.0, 0.0, 1.0)
    temperature_support = np.minimum(cold_support, heat_support)
    rain_support = np.clip(precipitation / 600.0, 0.0, 1.0)
    excess_rain = np.clip((precipitation - 3000.0) / 2500.0, 0.0, 1.0)
    rain_support *= 1.0 - excess_rain * (1.0 - drainage)[None, ...] * 0.55
    water_support = np.clip(
        0.70 * rain_support
        + 0.18 * groundwater_support[None, ...]
        + 0.12 * surface_access[None, ...], 0.0, 1.0)
    scores = np.clip(
        temperature_support
        * (0.55 * water_support + 0.45 * soil_support[None, ...]),
        0.0, 1.0)

    best = np.argmax(scores, axis=0)
    selector = best[None, ...]
    best_cold = np.take_along_axis(1.0 - cold_support, selector, axis=0)[0]
    best_heat = np.take_along_axis(1.0 - heat_support, selector, axis=0)[0]
    best_moisture = np.take_along_axis(
        1.0 - water_support, selector, axis=0)[0]
    window_count = np.sum(scores >= 0.55, axis=0).astype(float)
    farming = np.clip(field("farming_potential"), 0.0, 1.0)
    wild_crops = np.clip(field("wild_crop_count") / 6.0, 0.0, 1.0)
    domestication_context = np.clip(
        0.65 * farming + 0.35 * wild_crops, 0.0, 1.0)

    def land_only(values: np.ndarray) -> np.ndarray:
        return np.where(land, np.asarray(values, dtype=np.float32), np.nan)

    result = {
        "growing_window_count": land_only(window_count),
        "cold_constraint": land_only(best_cold),
        "heat_constraint": land_only(best_heat),
        "moisture_constraint": land_only(best_moisture),
        "soil_terrain_constraint": land_only(1.0 - soil_support),
        "domestication_context": land_only(domestication_context),
    }
    for index, season in enumerate(SEASONS):
        result[f"growing_{season}"] = land_only(scores[index])
    return result


def _read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as handle:
            value = json.load(handle)
        return value
    except (OSError, TypeError, ValueError):
        return default


def _asset_mask(world_dir: str | None, shape: tuple[int, int]) -> np.ndarray:
    """Rasterize durable settlements, routes, and author landmarks."""
    mask = np.zeros(shape, dtype=bool)
    if not world_dir:
        return mask
    height, width = shape

    def mark_lat_lon(lat, lon):
        try:
            latitude, longitude = float(lat), float(lon)
        except (TypeError, ValueError):
            return
        row = int(np.clip((90.0 - latitude) / 180.0 * height, 0, height - 1))
        col = int(((longitude + 180.0) / 360.0 * width) % width)
        mask[row, col] = True

    summary = _read_json(os.path.join(world_dir, "world_summary.json"), {})
    for group in ("cradles", "secondary_centres", "towns"):
        for place in summary.get(group) or []:
            if not isinstance(place, Mapping):
                continue
            if place.get("row") is not None and place.get("col") is not None:
                row, col = int(place["row"]), int(place["col"])
                if 0 <= row < height:
                    mask[row, col % width] = True
            else:
                mark_lat_lon(place.get("lat"), place.get("lon"))

    overrides = _read_json(os.path.join(world_dir, "overrides.json"), {})
    for place in overrides.get("custom_pois") or []:
        if isinstance(place, Mapping) and place.get("enabled", True):
            mark_lat_lon(place.get("lat"), place.get("lon"))

    features = _read_json(
        os.path.join(world_dir, "world_features.geojson"), {})
    for feature in features.get("features") or []:
        geometry = feature.get("geometry") or {}
        properties = feature.get("properties") or {}
        feature_type = str(properties.get("type") or "").lower()
        if "road" not in feature_type and "highway" not in feature_type:
            continue
        coordinates = geometry.get("coordinates") or []
        lines = [coordinates] if geometry.get("type") == "LineString" else (
            coordinates if geometry.get("type") == "MultiLineString" else [])
        for line in lines:
            cells = []
            for point in line:
                try:
                    lon, lat = float(point[0]), float(point[1])
                except (IndexError, TypeError, ValueError):
                    continue
                row = int(np.clip(
                    (90.0 - lat) / 180.0 * height, 0, height - 1))
                col = int(((lon + 180.0) / 360.0 * width) % width)
                cells.append((row, col))
            for (r0, c0), (r1, c1) in zip(cells, cells[1:]):
                delta_col = ((c1 - c0 + width // 2) % width) - width // 2
                steps = max(abs(r1 - r0), abs(delta_col), 1)
                for step in range(steps + 1):
                    fraction = step / steps
                    row = int(round(r0 + (r1 - r0) * fraction))
                    col = int(round(c0 + delta_col * fraction)) % width
                    if 0 <= row < height:
                        mask[row, col] = True
    return mask


def floodplain_exposure_fields(
        fields: Mapping[str, np.ndarray], *, world_dir: str | None = None,
        radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Compose solver-scale flood signals with durable story-asset proximity."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("floodplain-exposure land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    grid = Grid(shape[1], shape[0], float(radius_km))
    floodplain_width = np.maximum(field("floodplain_width_km"), 0.0)
    peak_discharge = np.maximum(field("discharge_peak_m3s"), 0.0)
    stream_order = np.maximum(field("stream_order"), 0.0)
    elevation = field("elevation")
    neighbors = grid.neighbors8(elevation)
    local_relief = np.maximum(
        neighbors.max(axis=0), elevation) - np.minimum(
            neighbors.min(axis=0), elevation)
    low_relief = 1.0 - np.clip(local_relief / 500.0, 0.0, 1.0)

    runoff = np.stack([
        np.maximum(field(f"runoff_{season}_mm"), 0.0)
        for season in SEASONS
    ])
    runoff_mean = np.mean(runoff, axis=0)
    runoff_seasonality = np.divide(
        np.max(runoff, axis=0) - np.min(runoff, axis=0),
        np.maximum(runoff_mean, 1e-6),
        out=np.zeros(shape, dtype=float), where=runoff_mean > 0.0)
    runoff_seasonality = np.clip(runoff_seasonality / 2.0, 0.0, 1.0)

    surface_distance = _surface_water_distance(fields, shape, grid)
    water_adjacency = np.exp(-surface_distance / 100.0)
    asset_mask = _asset_mask(world_dir, shape)
    if asset_mask.any():
        asset_distance, _seed = jump_flood_distance(grid, asset_mask)
        asset_proximity = np.exp(-asset_distance / 180.0)
    else:
        asset_distance = np.full(shape, np.pi * float(radius_km))
        asset_proximity = np.zeros(shape, dtype=float)

    width_index = np.clip(floodplain_width / 25.0, 0.0, 1.0)
    discharge_index = np.clip(
        np.log1p(peak_discharge) / np.log1p(10000.0), 0.0, 1.0)
    order_index = np.clip(stream_order / 6.0, 0.0, 1.0)
    hazard = np.clip(
        0.30 * width_index + 0.20 * discharge_index
        + 0.15 * order_index + 0.15 * low_relief
        + 0.10 * runoff_seasonality + 0.10 * water_adjacency,
        0.0, 1.0)
    exposure = np.clip(
        hazard * (0.35 + 0.65 * asset_proximity), 0.0, 1.0)

    def land_only(values: np.ndarray) -> np.ndarray:
        return np.where(land, np.asarray(values, dtype=np.float32), np.nan)

    return {
        "floodplain_exposure_index": land_only(exposure),
        "flood_hazard_proxy": land_only(hazard),
        "floodplain_width_km_component": land_only(floodplain_width),
        "peak_discharge_m3s_component": land_only(peak_discharge),
        "local_relief_m": land_only(local_relief),
        "runoff_seasonality": land_only(runoff_seasonality),
        "surface_water_distance_km_flood": land_only(surface_distance),
        "story_asset_distance_km": land_only(asset_distance),
    }


def calculate_derived_map_fields(
        view_id: str, fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0,
        world_dir: str | None = None) -> dict[str, np.ndarray]:
    if view_id == "water_security":
        return water_security_fields(fields, radius_km=radius_km)
    if view_id == "agricultural_calendar":
        return agricultural_calendar_fields(fields, radius_km=radius_km)
    if view_id == "floodplain_exposure":
        return floodplain_exposure_fields(
            fields, world_dir=world_dir, radius_km=radius_km)
    raise ValueError(f"unknown derived map recipe: {view_id}")
