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

DERIVED_MAP_RECIPES = MappingProxyType({
    "water_security": WATER_SECURITY_RECIPE,
})


def derived_map_recipe(view_id: str) -> dict | None:
    recipe = DERIVED_MAP_RECIPES.get(str(view_id or ""))
    if recipe is None:
        return None
    return {
        **recipe,
        "inputs": [dict(row) for row in recipe["inputs"]],
        "composite": {
            **recipe["composite"],
            "supply_weights": dict(recipe["composite"]["supply_weights"]),
        },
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

    surface_water = (np.asarray(fields["is_river"], dtype=bool)
                     | np.asarray(fields["lake"], dtype=bool))
    if surface_water.shape != shape:
        raise ValueError("surface-water masks must match the saved land grid")
    grid = Grid(shape[1], shape[0], float(radius_km))
    distance_km, _seed = jump_flood_distance(grid, surface_water)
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
