"""Transparent decision-oriented maps composed from saved world fields.

These recipes answer authoring questions without pretending that normalized
indices are new physical simulations. Every composite publishes its inputs,
normalizations, assumptions, limitations, provenance, and component layers.
"""

from __future__ import annotations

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

DERIVED_MAP_RECIPES = MappingProxyType({
    "water_security": WATER_SECURITY_RECIPE,
    "agricultural_calendar": AGRICULTURAL_CALENDAR_RECIPE,
})


def derived_map_recipe(view_id: str) -> dict | None:
    recipe = DERIVED_MAP_RECIPES.get(str(view_id or ""))
    if recipe is None:
        return None
    composite = dict(recipe["composite"])
    if "supply_weights" in composite:
        composite["supply_weights"] = dict(composite["supply_weights"])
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


def calculate_derived_map_fields(
        view_id: str, fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    if view_id == "water_security":
        return water_security_fields(fields, radius_km=radius_km)
    if view_id == "agricultural_calendar":
        return agricultural_calendar_fields(fields, radius_km=radius_km)
    raise ValueError(f"unknown derived map recipe: {view_id}")
