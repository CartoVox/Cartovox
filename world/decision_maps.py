"""Transparent decision-oriented maps composed from saved world fields.

These recipes answer authoring questions without pretending that normalized
indices are new physical simulations. Every composite publishes its inputs,
normalizations, assumptions, limitations, provenance, and component layers.
"""

from __future__ import annotations

import heapq
import json
import math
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
        {"field": "four seasonal rainfall samples", "units": "relative rainfall",
         "role": "dry-season reliability", "normalization": "minimum divided by mean (scale-free)"},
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

MOISTURE_PROVENANCE_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "moisture_provenance",
    "title": "Moisture provenance",
    "classification": "deterministic derivative of saved source tracers",
    "question": "Where does each cell's rain come from, and how much is unresolved?",
    "inputs": [
        {"field": "precip_ocean_source_mm", "units": "mm/year",
         "role": "rain attributed to ocean evaporation",
         "normalization": "share of annual precipitation"},
        {"field": "precip_recycled_source_mm", "units": "mm/year",
         "role": "rain attributed to terrestrial evapotranspiration recycling",
         "normalization": "share of annual precipitation"},
        {"field": "precip_unresolved_source_mm", "units": "mm/year",
         "role": "rain produced by numerical transport that no tracer explains",
         "normalization": "share of annual precipitation"},
        {"field": "precip_annual", "units": "mm/year",
         "role": "denominator", "normalization": "none"},
    ],
    "composite": {
        "formula": "each share = source_mm / max(precip_annual, 0.5 mm)",
        "range": [0.0, 1.0],
        "closure": "the three shares sum to 1 within the health-check tolerance",
    },
    "provenance": {
        "source": "saved world_data.npz moisture provenance fields (schema 1)",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by archive timestamp and recipe version",
        "invalidation_stages": ["climate", "render"],
    },
    "uncertainty": {
        "status": ("the unresolved share is itself the uncertainty layer; "
                   "moisture_provenance.json records the global closure residual"),
        "missing": "worlds saved before moisture provenance carry no source tracers",
    },
    "limitations": [
        "Source attribution follows the climatological moisture-proxy solver, not atmospheric CFD.",
        "A high unresolved share flags numerical transport behavior, not impossible geography.",
        "Shares describe annual climatology; individual storms and years are not modeled.",
        "Older worlds must be re-simulated once before this map is available.",
    ],
})

RIDGE_SYSTEMS_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "ridge_systems",
    "title": "Mountain ridge systems",
    "classification": "deterministic derivative of saved ridge evidence",
    "question": "Which crests read as continuous structural mountain systems?",
    "inputs": [
        {"field": "ridge_evidence", "units": "0 to 1",
         "role": "crest, relief, height, and boundary evidence",
         "normalization": "saved evidence raster"},
        {"field": "ridge_skeleton_id", "units": "system identifier",
         "role": "thinned centerline membership", "normalization": "presence"},
    ],
    "composite": {
        "formula": "evidence shown as saved; centerline = skeleton id > 0",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world_data.npz ridge fields plus ridge_skeleton.json",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by archive timestamp and recipe version",
        "invalidation_stages": ["tectonics", "render"],
    },
    "uncertainty": {
        "status": "each system carries a provenance class; uncertain origins are labelled uplifted_interior",
        "missing": "worlds saved before ridge skeletons carry no evidence raster",
    },
    "limitations": [
        "Centerlines describe solved relief and geological evidence; they do not alter terrain.",
        "Provenance classes are boundary-proximity heuristics, not a unique tectonic history.",
        "Older worlds must be re-simulated once before this map is available.",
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
        {"field": "four seasonal rainfall samples and annual precipitation", "units": "relative samples rescaled to mm/year rates",
         "role": "seasonal moisture", "normalization": "each sample x annual precipitation / its season-weighted mean (as Koppen reads them); 0 to 600 mm/year-rate availability with excess-rain drainage penalty"},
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

MARITIME_ACCESSIBILITY_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "maritime_accessibility",
    "title": "Maritime accessibility & port catchments",
    "classification": "directional travel authoring proxy",
    "question": "What can this port reach in this season, and how different is the return passage?",
    "inputs": [
        {"field": "saved port and coastal-centre locations", "units": "named endpoints",
         "role": "selected origin and destination opportunities", "normalization": "capital 1.0, regional centre 0.7, town 0.4"},
        {"field": "seasonal wind_u and wind_v", "units": "m/s",
         "role": "directional sailing assistance", "normalization": "projection onto each route edge, capped at 12 m/s"},
        {"field": "current_u and current_v", "units": "relative vector",
         "role": "directional ocean-current assistance", "normalization": "projection scaled by the ocean 90th-percentile speed"},
        {"field": "ice_fraction and seasonal temperature", "units": "fraction and deg C",
         "role": "sea-ice/thermal navigation constraint", "normalization": "saved annual ice plus a bounded seasonal freezing proxy"},
        {"field": "elevation-derived water depth and coast connection", "units": "m and relative index",
         "role": "shelf and navigable-coast context", "normalization": "depth and distance-decayed port/coast connection"},
        {"field": "resource_prospectivity, suitability, and settlement tier", "units": "relative indices",
         "role": "reachable settlement/resource opportunity", "normalization": "coastal opportunity multiplied by directional sailing accessibility"},
    ],
    "composite": {
        "travel_model": "single-source eight-neighbour least-cost sailing grid at no coarser than 480 x 240 cells",
        "direction": "outbound solves origin to destination; inbound solves the reversed edge graph from destination to origin",
        "speed": "175 km/day baseline, matching Travel's sailing-ship mode",
        "catchment": "exp(-sailing days / 18) x (0.35 + 0.65 x destination opportunity)",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world fields and named settlements from world_summary.json",
        "calculation": "deterministic, directional, seasonal, and revision-local",
        "temporal_resolution": "annual conditions or one of four named seasonal samples",
        "cache": "dynamic-map cache keyed by archive/report timestamps, recipe version, origin, season, direction, property, and drawing scale",
        "invalidation_stages": ["climate", "hydrology", "resources", "civilization", "settlement", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no voyage-time probability interval",
        "missing": "storms, vessel class, ports/infrastructure capacity, cargo, piracy, detailed sea-ice dynamics, and a literal population field",
    },
    "limitations": [
        "This is a comparative sailing and port-catchment authoring aid, not a nautical navigation chart.",
        "Outbound and inbound passages are solved separately; neither is an unexplained symmetric accessibility score.",
        "Seasonal freezing is a thermal constraint blended with saved annual ice, not a sea-ice dynamics forecast.",
        "Settlement suitability and tier are opportunity proxies, not population, demand, or port throughput.",
        "Resource prospectivity describes geological opportunity, not developed production or cargo volume.",
        "Shelf morphology comes from solver-scale elevation and cannot resolve harbours, reefs, shoals, or channels.",
    ],
})

BORDER_TRADE_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "id": "border_trade",
    "title": "Border friction & trade dependence",
    "classification": "deterministic political-economy authoring proxy",
    "question": "Where do borders impede movement, and where do connected neighboring resources create dependence or opportunity?",
    "inputs": [
        {"field": "realm", "units": "realm ID",
         "role": "saved political boundaries", "normalization": "eight-neighbour realm changes and distance to border"},
        {"field": "caravan traversal cost", "units": "days to network",
         "role": "Travel-time/passability context", "normalization": "24 km/day caravan baseline over slope, rockiness, and climate going"},
        {"field": "saved roads and port settlements", "units": "km from network",
         "role": "cross-border connectivity", "normalization": "distance decay over 180 km roads and 250 km ports"},
        {"field": "resource_primary_id and resource_prospectivity", "units": "resource class and relative prospectivity",
         "role": "cross-border complementarity/dependency", "normalization": "contrasting neighboring classes and prospectivity imbalance"},
        {"field": "elevation, soil rockiness, annual/extreme temperature, and aridity", "units": "m, index, deg C, and moisture ratio",
         "role": "terrain and climate barriers", "normalization": "bounded physical-going components"},
        {"field": "enabled authored realm frontier edits", "units": "author-operation presence",
         "role": "authored political state", "normalization": "distance-decayed active edit anchors"},
    ],
    "composite": {
        "border_friction": "border proximity x (0.45 + 0.55 x physical barrier) x (1 - 0.55 x road/port connectivity)",
        "trade_dependence": "cross-border resource imbalance x (0.35 + 0.65 x connectivity)",
        "trade_opportunity": "resource complementarity x connectivity x (1 - border friction)",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world fields, world_summary ports, GeoJSON roads, and durable realm-edit records",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by archive/feature/edit timestamps and recipe version",
        "invalidation_stages": ["climate", "surface", "resources", "civilization", "settlement", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no econometric or conflict probability",
        "missing": "population, production, prices, tariffs, treaties, capacity, demand, institutions, and observed trade flows",
    },
    "limitations": [
        "This is an authoring aid, not a prediction of conflict, trade volume, prosperity, or state behavior.",
        "Days measure access to the nearest saved road/port network, not a complete origin-to-destination itinerary.",
        "Resource complementarity uses geological prospectivity, not developed production, demand, prices, or cargo.",
        "A saved realm boundary is political state, not evidence of hostility, customs delay, or border closure.",
        "Authored frontier edits are shown as deliberate state but do not receive an invented friction multiplier.",
    ],
})

DERIVED_MAP_RECIPES = MappingProxyType({
    "water_security": WATER_SECURITY_RECIPE,
    "moisture_provenance": MOISTURE_PROVENANCE_RECIPE,
    "ridge_systems": RIDGE_SYSTEMS_RECIPE,
    "agricultural_calendar": AGRICULTURAL_CALENDAR_RECIPE,
    "floodplain_exposure": FLOODPLAIN_EXPOSURE_RECIPE,
    "maritime_accessibility": MARITIME_ACCESSIBILITY_RECIPE,
    "border_trade": BORDER_TRADE_RECIPE,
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


def drought_components(fields: Mapping[str, np.ndarray],
                       shape: tuple[int, int]) -> dict[str, np.ndarray]:
    """The water-security inputs that need no distance search.

    Drought exposure is built from these alone, so a reader that cannot
    afford the surface-water distance (the World panel's findings) still
    measures exactly what the map's drought-exposure layer shows.
    """

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    aridity = np.maximum(field("aridity"), 0.0)
    runoff = np.maximum(field("runoff_annual_mm"), 0.0)
    groundwater = np.maximum(field("groundwater_storage_mm"), 0.0)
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
    annual_moisture = np.clip(aridity / 1.5, 0.0, 1.0)
    dry_runoff_index = np.clip(
        np.log1p(dry_season_runoff) / np.log1p(1200.0), 0.0, 1.0)
    groundwater_buffer = np.clip(
        np.log1p(groundwater) / np.log1p(2500.0), 0.0, 1.0)
    drought_exposure = np.clip(1.0 - (
        0.35 * annual_moisture
        + 0.25 * seasonal_reliability
        + 0.20 * dry_runoff_index
        + 0.20 * groundwater_buffer
    ), 0.0, 1.0)
    return {
        "aridity": aridity,
        "groundwater": groundwater,
        "seasonal_reliability": seasonal_reliability,
        "dry_season_runoff": dry_season_runoff,
        "annual_moisture": annual_moisture,
        "dry_runoff_index": dry_runoff_index,
        "groundwater_buffer": groundwater_buffer,
        "drought_exposure": drought_exposure,
    }


def water_security_fields(fields: Mapping[str, np.ndarray],
                          *, radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Calculate the composite and all inspectable component layers."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("water-security land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    suitability = np.clip(field("suitability"), 0.0, 1.0)
    drought = drought_components(fields, shape)
    aridity = drought["aridity"]
    groundwater = drought["groundwater"]
    seasonal_reliability = drought["seasonal_reliability"]
    dry_season_runoff = drought["dry_season_runoff"]

    grid = Grid(shape[1], shape[0], float(radius_km))
    distance_km = _surface_water_distance(fields, shape, grid)
    surface_access = np.exp(-distance_km / 250.0)

    annual_moisture = drought["annual_moisture"]
    dry_runoff_index = drought["dry_runoff_index"]
    groundwater_buffer = drought["groundwater_buffer"]
    drought_exposure = drought["drought_exposure"]
    supply = (
        0.24 * annual_moisture
        + 0.22 * dry_runoff_index
        + 0.20 * groundwater_buffer
        + 0.18 * surface_access
        + 0.16 * seasonal_reliability
    )
    security = np.clip(supply * (1.0 - 0.18 * suitability), 0.0, 1.0)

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


#: A seasonal sample is a viable growing window at or above this score.
GROWING_WINDOW_THRESHOLD = 0.55


def seasonal_precip_rates(seasonal_raw: np.ndarray, precip_annual: np.ndarray,
                          season_weights: np.ndarray | None = None
                          ) -> np.ndarray:
    """The four saved rainfall samples as mm/year rates.

    ``season_*_precip_raw`` is the climate solver's relative rainfall, before
    it is calibrated to the planet's water budget: a few units, not hundreds
    of millimetres. Read as mm/year it made almost every season too dry to
    grow in. Each cell's samples are scaled so their season-weighted mean is
    that cell's saved annual precipitation -- the reading Koppen
    classification makes of the same fields (``koppen.classify_arrays``).
    """
    seasonal_raw = np.maximum(np.asarray(seasonal_raw, dtype=float), 0.0)
    weights = (np.full(len(SEASONS), 1.0 / len(SEASONS))
               if season_weights is None else
               np.asarray(season_weights, dtype=float))
    if (weights.shape != (len(SEASONS),) or not np.isfinite(weights).all()
            or weights.sum() <= 0):
        weights = np.full(len(SEASONS), 1.0 / len(SEASONS))
    weights = weights / weights.sum()
    raw_annual = np.tensordot(weights, seasonal_raw, axes=(0, 0))
    local_scale = (np.maximum(np.asarray(precip_annual, dtype=float), 0.0)
                   / np.maximum(raw_annual, 1e-9))
    return seasonal_raw * local_scale[None, ...]


def season_weights_for(world_dir: str | None) -> np.ndarray | None:
    """The saved orbit's season weights, as Koppen uses them."""
    if not world_dir:
        return None
    from .koppen import _season_weights
    return _season_weights(world_dir)


def growing_slope(elevation: np.ndarray, grid: Grid) -> np.ndarray:
    """Local slope (rise/run) the growing-window recipe reads."""
    east, north = grid.gradient(elevation)
    return np.hypot(east, north) / 1000.0


def growing_slope_at(elevation: np.ndarray, rows: np.ndarray,
                     cols: np.ndarray, radius_km: float) -> np.ndarray:
    """``growing_slope`` at a few cells, without the whole grid.

    The same neighbours and the same arithmetic as ``Grid.gradient``:
    longitude wraps, and a pole row reads its partner across the pole.
    """
    elevation = np.asarray(elevation, dtype=float)
    height, width = elevation.shape
    rows = np.asarray(rows, dtype=np.int64)
    cols = np.asarray(cols, dtype=np.int64)
    half = width // 2
    lat = np.deg2rad(90.0 - (rows + 0.5) * (180.0 / height))
    dlon_km = np.maximum(
        2.0 * np.pi * radius_km / width * np.cos(lat), 1e-6)
    dlat_km = np.pi * radius_km / height
    east = (elevation[rows, (cols + 1) % width]
            - elevation[rows, (cols - 1) % width]) / (2.0 * dlon_km)
    north_rows = np.where(rows > 0, rows - 1, rows)
    north_cols = np.where(rows > 0, cols, (cols - half) % width)
    south_rows = np.where(rows < height - 1, rows + 1, rows)
    south_cols = np.where(rows < height - 1, cols, (cols - half) % width)
    north = (elevation[north_rows, north_cols]
             - elevation[south_rows, south_cols]) / (2.0 * dlat_km)
    return np.hypot(east, north) / 1000.0


def growing_season_scores(
        *, temperatures: np.ndarray, precipitation: np.ndarray,
        fertility: np.ndarray, depth_m: np.ndarray, drainage: np.ndarray,
        rockiness: np.ndarray, slope: np.ndarray, groundwater_mm: np.ndarray,
        surface_access: np.ndarray) -> dict[str, np.ndarray]:
    """Score the four seasonal samples of any set of cells.

    The seasonal inputs carry the season on their first axis; everything
    else has the shape of the cells. The same arithmetic serves the whole
    map and a handful of named places, so a place's window count is the
    count the map draws there.
    """
    slope_support = 1.0 - np.clip(slope / 0.12, 0.0, 1.0)
    fertility = np.clip(fertility, 0.0, 1.0)
    depth = np.clip(depth_m / 2.0, 0.0, 1.0)
    drainage = np.clip(drainage, 0.0, 1.0)
    drainage_support = 1.0 - np.clip(
        np.abs(drainage - 0.65) / 0.65, 0.0, 1.0)
    rock_support = 1.0 - np.clip(rockiness, 0.0, 1.0)
    soil_support = np.clip(
        0.34 * fertility + 0.20 * depth + 0.20 * drainage_support
        + 0.14 * rock_support + 0.12 * slope_support, 0.0, 1.0)

    groundwater = np.maximum(groundwater_mm, 0.0)
    groundwater_support = np.clip(
        np.log1p(groundwater) / np.log1p(2500.0), 0.0, 1.0)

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
    return {
        "scores": scores,
        "cold_support": cold_support,
        "heat_support": heat_support,
        "water_support": water_support,
        "soil_support": soil_support,
    }


def agricultural_calendar_fields(
        fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0,
        season_weights: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Return four growing-condition samples and best-window constraints."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("agricultural-calendar land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    grid = Grid(shape[1], shape[0], float(radius_km))
    slope = growing_slope(field("elevation"), grid)
    distance_km = _surface_water_distance(fields, shape, grid)
    surface_access = np.exp(-distance_km / 250.0)
    temperatures = np.stack([
        field(f"season_{season}_temperature") for season in SEASONS
    ])
    precipitation = seasonal_precip_rates(
        np.stack([field(f"season_{season}_precip_raw") for season in SEASONS]),
        field("precip_annual"), season_weights)
    growing = growing_season_scores(
        temperatures=temperatures, precipitation=precipitation,
        fertility=field("soil_fertility"), depth_m=field("soil_depth_m"),
        drainage=field("soil_drainage"), rockiness=field("soil_rockiness"),
        slope=slope, groundwater_mm=field("groundwater_storage_mm"),
        surface_access=surface_access)
    scores = growing["scores"]
    cold_support = growing["cold_support"]
    heat_support = growing["heat_support"]
    water_support = growing["water_support"]
    soil_support = growing["soil_support"]

    best = np.argmax(scores, axis=0)
    selector = best[None, ...]
    best_cold = np.take_along_axis(1.0 - cold_support, selector, axis=0)[0]
    best_heat = np.take_along_axis(1.0 - heat_support, selector, axis=0)[0]
    best_moisture = np.take_along_axis(
        1.0 - water_support, selector, axis=0)[0]
    window_count = np.sum(scores >= GROWING_WINDOW_THRESHOLD, axis=0).astype(float)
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


def maritime_ports(world_dir: str | None) -> list[dict]:
    """Return named settlements that can anchor Travel's sailing mode."""
    if not world_dir:
        return []
    try:
        from world.travel_inputs import travel_places
        places = travel_places(world_dir).get("places") or []
    except (FileNotFoundError, TypeError, ValueError):
        return []
    return [dict(place) for place in places
            if "ship" in (place.get("modes") or [])]


def _block_mean(values: np.ndarray, factor: int) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    if factor <= 1:
        return values.copy()
    height, width = values.shape
    padded_height = int(math.ceil(height / factor) * factor)
    padded_width = int(math.ceil(width / factor) * factor)
    padded = np.pad(
        values,
        ((0, padded_height - height), (0, padded_width - width)),
        mode="edge",
    )
    return padded.reshape(
        padded_height // factor, factor,
        padded_width // factor, factor,
    ).mean(axis=(1, 3))


def _shift_neighbour(values: np.ndarray, dy: int, dx: int,
                     fill: float = 0.0) -> np.ndarray:
    """At each cell, read a neighbour while wrapping longitude, not latitude."""
    shifted = np.roll(np.asarray(values), shift=(-dy, -dx), axis=(0, 1))
    if dy > 0:
        shifted[-dy:, :] = fill
    elif dy < 0:
        shifted[:-dy, :] = fill
    return shifted


def _neighbour_max(values: np.ndarray, fill: float = 0.0) -> np.ndarray:
    return np.maximum.reduce([
        _shift_neighbour(values, dy, dx, fill)
        for dy, dx in ((-1, -1), (-1, 0), (-1, 1), (0, -1),
                       (0, 1), (1, -1), (1, 0), (1, 1))
    ])


def _nearest_water(passable: np.ndarray, row: int, col: int,
                   radius: int = 14) -> tuple[int, int]:
    height, width = passable.shape
    row = int(np.clip(row, 0, height - 1))
    col = int(col) % width
    if passable[row, col]:
        return row, col
    best = None
    for reach in range(1, max(1, int(radius)) + 1):
        for dy in range(-reach, reach + 1):
            for dx in range(-reach, reach + 1):
                if max(abs(dy), abs(dx)) != reach:
                    continue
                rr, cc = row + dy, (col + dx) % width
                if 0 <= rr < height and passable[rr, cc]:
                    candidate = (dy * dy + dx * dx, rr, cc)
                    best = min(best, candidate) if best else candidate
        if best:
            return best[1], best[2]
    raise ValueError("No navigable ocean cell lies near that port")


def _sailing_cost_surface(
        passable: np.ndarray, cell_cost: np.ndarray,
        wind_u: np.ndarray, wind_v: np.ndarray,
        current_u: np.ndarray, current_v: np.ndarray,
        start: tuple[int, int], direction: str,
        radius_km: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Solve a directional least-cost tree and its mean route assistance."""
    height, width = passable.shape
    size = height * width
    distance = np.full(size, np.inf, dtype=float)
    physical = np.full(size, np.inf, dtype=float)
    wind_total = np.zeros(size, dtype=float)
    current_total = np.zeros(size, dtype=float)
    start_index = start[0] * width + start[1]
    distance[start_index] = 0.0
    physical[start_index] = 0.0
    queue = [(0.0, start_index)]
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1),
               (0, 1), (1, -1), (1, 0), (1, 1))
    north_step_km = math.pi * float(radius_km) / height
    latitudes = np.pi / 2.0 - (np.arange(height) + 0.5) * np.pi / height
    east_step_km = np.maximum(
        2.0 * np.pi * float(radius_km) * np.cos(latitudes) / width,
        north_step_km * 0.03,
    )
    current_speed = np.hypot(current_u, current_v)
    ocean_current = current_speed[passable & np.isfinite(current_speed)]
    current_scale = max(
        float(np.percentile(ocean_current, 90.0)) if ocean_current.size else 0.0,
        0.05,
    )

    def edge(start_cell: tuple[int, int], end_cell: tuple[int, int]):
        row, col = start_cell
        rr, cc = end_cell
        delta_col = ((cc - col + width // 2) % width) - width // 2
        delta_row = rr - row
        east_km = delta_col * 0.5 * (
            east_step_km[row] + east_step_km[rr])
        north_km = -delta_row * north_step_km
        edge_km = max(math.hypot(east_km, north_km), 1e-6)
        east = east_km / edge_km
        north = north_km / edge_km
        wind_east = 0.5 * (float(wind_u[row, col]) + float(wind_u[rr, cc]))
        wind_north = 0.5 * (float(wind_v[row, col]) + float(wind_v[rr, cc]))
        current_east = 0.5 * (
            float(current_u[row, col]) + float(current_u[rr, cc]))
        current_north = 0.5 * (
            float(current_v[row, col]) + float(current_v[rr, cc]))
        wind_assist = float(np.clip(
            (wind_east * east + wind_north * north) / 12.0, -1.0, 1.0))
        current_assist = float(np.clip(
            (current_east * east + current_north * north) / current_scale,
            -1.0, 1.0))
        directional = float(np.clip(
            1.0 - 0.28 * wind_assist - 0.22 * current_assist,
            0.55, 1.75))
        going = 0.5 * (
            float(cell_cost[row, col]) + float(cell_cost[rr, cc]))
        return edge_km, edge_km * going * directional, wind_assist, current_assist

    while queue:
        score, node = heapq.heappop(queue)
        if score != distance[node]:
            continue
        row, col = divmod(node, width)
        for dy, dx in offsets:
            rr, cc = row + dy, (col + dx) % width
            if rr < 0 or rr >= height or not passable[rr, cc]:
                continue
            neighbour = rr * width + cc
            actual_start, actual_end = (
                ((row, col), (rr, cc)) if direction == "outbound"
                else ((rr, cc), (row, col))
            )
            edge_km, cost, wind_assist, current_assist = edge(
                actual_start, actual_end)
            candidate = score + cost
            if candidate >= distance[neighbour]:
                continue
            previous_km = physical[node]
            route_km = previous_km + edge_km
            distance[neighbour] = candidate
            physical[neighbour] = route_km
            wind_total[neighbour] = wind_total[node] + wind_assist * edge_km
            current_total[neighbour] = (
                current_total[node] + current_assist * edge_km)
            heapq.heappush(queue, (candidate, neighbour))

    physical_grid = physical.reshape(height, width)
    wind_mean = np.divide(
        wind_total.reshape(height, width), physical_grid,
        out=np.zeros((height, width), dtype=float),
        where=np.isfinite(physical_grid) & (physical_grid > 0.0),
    )
    current_mean = np.divide(
        current_total.reshape(height, width), physical_grid,
        out=np.zeros((height, width), dtype=float),
        where=np.isfinite(physical_grid) & (physical_grid > 0.0),
    )
    return distance.reshape(height, width), wind_mean, current_mean


def maritime_accessibility_fields(
        fields: Mapping[str, np.ndarray], *, world_dir: str | None,
        origin_id: str, season: str = "annual", direction: str = "outbound",
        radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Build a directional seasonal sailing catchment from one named port."""
    if season not in {"annual", *SEASONS}:
        raise ValueError("maritime season must be annual, midwinter, spring, midsummer, or autumn")
    if direction not in {"outbound", "inbound"}:
        raise ValueError("maritime direction must be outbound or inbound")
    ports = maritime_ports(world_dir)
    by_id = {str(port["id"]): port for port in ports}
    if str(origin_id) not in by_id:
        raise ValueError("maritime origin must be one of the saved ports")

    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("maritime-accessibility land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    factor = max(1, int(math.ceil(max(shape[0] / 240.0,
                                     shape[1] / 480.0))))
    land_share = _block_mean(land, factor)
    planning_land = land_share >= 0.28
    passable = ~planning_land
    elevation = _block_mean(field("elevation"), factor)
    current_u = _block_mean(field("current_u"), factor)
    current_v = _block_mean(field("current_v"), factor)
    if season == "annual":
        wind_u = _block_mean(field("wind_u"), factor)
        wind_v = _block_mean(field("wind_v"), factor)
        temperature = _block_mean(field("temp_annual"), factor)
    else:
        wind_u = _block_mean(field(f"season_{season}_wind_u"), factor)
        wind_v = _block_mean(field(f"season_{season}_wind_v"), factor)
        temperature = _block_mean(
            field(f"season_{season}_temperature"), factor)
    annual_ice = np.clip(_block_mean(field("ice_fraction"), factor), 0.0, 1.0)
    thermal_ice = np.clip((-temperature - 2.0) / 18.0, 0.0, 1.0)
    ice_constraint = np.maximum(
        annual_ice, thermal_ice if season != "annual" else 0.35 * thermal_ice)
    depth_m = np.maximum(-elevation, 0.0)
    shelf_access = np.exp(-depth_m / 1200.0) * np.clip(depth_m / 20.0, 0.0, 1.0)
    cell_cost = (
        1.0 + 2.4 * ice_constraint
        + 1.15 * np.clip((20.0 - depth_m) / 20.0, 0.0, 1.0)
    )

    planning_shape = passable.shape
    tier_weight = {"Capital": 1.0, "Regional centre": 0.70, "Town": 0.40}
    resource = np.clip(
        _block_mean(field("resource_prospectivity"), factor), 0.0, 1.0)
    suitability = np.clip(
        _block_mean(field("suitability"), factor), 0.0, 1.0)
    land_opportunity = np.where(
        planning_land, 0.65 * resource + 0.35 * suitability, 0.0)
    coast = passable & (_neighbour_max(planning_land.astype(float)) > 0.5)
    coast_opportunity = np.where(
        passable, _neighbour_max(land_opportunity), 0.0)
    port_seeds = np.zeros(planning_shape, dtype=float)
    port_cells: dict[str, tuple[int, int]] = {}
    for port in ports:
        row = int(np.clip(int(port.get("row") or 0) // factor,
                          0, planning_shape[0] - 1))
        col = int(int(port.get("col") or 0) // factor) % planning_shape[1]
        cell = _nearest_water(passable, row, col)
        port_cells[str(port["id"])] = cell
        local = max(
            float(resource[min(row, resource.shape[0] - 1),
                           min(col, resource.shape[1] - 1)]),
            float(suitability[min(row, suitability.shape[0] - 1),
                              min(col, suitability.shape[1] - 1)]),
        )
        score = 0.65 * tier_weight.get(str(port.get("tier")), 0.35) + 0.35 * local
        port_seeds[cell] = max(port_seeds[cell], score)

    port_connection = port_seeds.copy()
    for _step in range(7):
        port_connection = np.maximum(
            port_connection, _neighbour_max(port_connection) * 0.78)
        port_connection = np.where(passable, port_connection, 0.0)
    coastal_connection = np.maximum(
        port_connection,
        np.where(coast, 0.35 + 0.65 * shelf_access, 0.0),
    )
    destination_opportunity = np.maximum(
        port_seeds, 0.55 * coast_opportunity)
    for _step in range(5):
        destination_opportunity = np.maximum(
            destination_opportunity,
            _neighbour_max(destination_opportunity) * 0.80,
        )
        destination_opportunity = np.where(
            passable, destination_opportunity, 0.0)

    route_cost_km, wind_assistance, current_assistance = _sailing_cost_surface(
        passable, cell_cost, wind_u, wind_v, current_u, current_v,
        port_cells[str(origin_id)], direction, float(radius_km))
    sailing_days = route_cost_km / 175.0
    reachable = np.isfinite(sailing_days)
    accessibility = np.where(
        reachable, np.exp(-np.minimum(sailing_days, 180.0) / 18.0), 0.0)
    reachable_opportunity = np.clip(
        accessibility * destination_opportunity, 0.0, 1.0)
    catchment = np.clip(
        accessibility * (0.35 + 0.65 * destination_opportunity), 0.0, 1.0)

    reachable_native = _resize(reachable.astype(float), shape) >= 0.5

    def ocean_only(values: np.ndarray, *, unreachable_nan: bool = True):
        source = np.asarray(values, dtype=float)
        if np.isinf(source).any():
            finite = source[np.isfinite(source)]
            fill = max(float(finite.max()) if finite.size else 0.0, 180.0)
            source = np.where(np.isfinite(source), source, fill)
        expanded = _resize(source, shape)
        mask = ~land
        if unreachable_nan:
            mask &= reachable_native
        return np.where(mask, expanded.astype(np.float32), np.nan)

    return {
        "maritime_catchment_index": ocean_only(catchment),
        "sailing_travel_days": ocean_only(sailing_days),
        "wind_route_assistance": ocean_only(wind_assistance),
        "current_route_assistance": ocean_only(current_assistance),
        "sea_ice_navigation_constraint": ocean_only(ice_constraint),
        "shelf_accessibility": ocean_only(shelf_access),
        "coastal_port_connection": ocean_only(coastal_connection),
        "reachable_settlement_resource_opportunity": ocean_only(
            reachable_opportunity),
    }


def _route_and_political_masks(
        world_dir: str | None, shape: tuple[int, int]
        ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rasterize saved roads, named ports, and authored frontier anchors."""
    height, width = shape
    roads = np.zeros(shape, dtype=bool)
    ports = np.zeros(shape, dtype=bool)
    authored = np.zeros(shape, dtype=bool)
    if not world_dir:
        return roads, ports, authored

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
                row = int(np.clip((90.0 - lat) / 180.0 * height,
                                  0, height - 1))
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
                        roads[row, col] = True

    for port in maritime_ports(world_dir):
        row = int(np.clip(int(port.get("row") or 0), 0, height - 1))
        col = int(port.get("col") or 0) % width
        ports[row, col] = True

    overrides = _read_json(os.path.join(world_dir, "overrides.json"), {})
    for operation in overrides.get("feature_removals") or []:
        if (not isinstance(operation, Mapping)
                or not operation.get("enabled", True)
                or str(operation.get("feature_type") or "") != "realm"):
            continue
        try:
            lat = float(operation.get("lat"))
            lon = float(operation.get("lon"))
        except (TypeError, ValueError):
            continue
        row = int(np.clip((90.0 - lat) / 180.0 * height, 0, height - 1))
        col = int(((lon + 180.0) / 360.0 * width) % width)
        authored[row, col] = True
    return roads, ports, authored


def _multi_source_land_days(passable: np.ndarray, cell_cost: np.ndarray,
                            seeds: np.ndarray,
                            radius_km: float) -> np.ndarray:
    """Caravan days from every land cell to its nearest road/port network."""
    height, width = passable.shape
    distance = np.full(height * width, np.inf, dtype=float)
    queue: list[tuple[float, int]] = []
    for row, col in zip(*np.nonzero(seeds & passable)):
        node = int(row) * width + int(col)
        distance[node] = 0.0
        heapq.heappush(queue, (0.0, node))
    if not queue:
        return distance.reshape(height, width)
    north_step_km = math.pi * float(radius_km) / height
    latitudes = np.pi / 2.0 - (np.arange(height) + 0.5) * np.pi / height
    east_step_km = np.maximum(
        2.0 * np.pi * float(radius_km) * np.cos(latitudes) / width,
        north_step_km * 0.03)
    offsets = ((-1, -1), (-1, 0), (-1, 1), (0, -1),
               (0, 1), (1, -1), (1, 0), (1, 1))
    while queue:
        score, node = heapq.heappop(queue)
        if score != distance[node]:
            continue
        row, col = divmod(node, width)
        for dy, dx in offsets:
            rr, cc = row + dy, (col + dx) % width
            if rr < 0 or rr >= height or not passable[rr, cc]:
                continue
            neighbour = rr * width + cc
            edge_km = math.hypot(
                dy * north_step_km,
                dx * 0.5 * (east_step_km[row] + east_step_km[rr]))
            candidate = score + edge_km * 0.5 * (
                float(cell_cost[row, col]) + float(cell_cost[rr, cc]))
            if candidate < distance[neighbour]:
                distance[neighbour] = candidate
                heapq.heappush(queue, (candidate, neighbour))
    return distance.reshape(height, width) / 24.0


def physical_barrier_fields(fields: Mapping[str, np.ndarray],
                            shape: tuple[int, int],
                            radius_km: float) -> dict[str, np.ndarray]:
    """Terrain and climate that make ground hard to cross.

    The border-friction recipe weighs a frontier by these; they need no
    distance search, so the World panel's findings read them directly.
    """

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    elevation = field("elevation")
    rockiness = np.clip(field("soil_rockiness"), 0.0, 1.0)
    aridity = np.maximum(field("aridity"), 0.0)
    coldest = field("temp_coldest")
    warmest = field("temp_warmest")
    gy, gx = np.gradient(elevation)
    dy_m = max(np.pi * float(radius_km) / shape[0] * 1000.0, 1.0)
    # Grid's cell-centre latitudes, one per row: the same values Grid.lat2d
    # repeats across every column, without building the whole grid.
    latitudes = np.deg2rad(
        90.0 - (np.arange(shape[0]) + 0.5) * (180.0 / shape[0]))[:, None]
    dx_m = np.maximum(
        2.0 * np.pi * float(radius_km) * np.cos(latitudes)
        / shape[1] * 1000.0, 1.0)
    slope = np.hypot(gy / dy_m, gx / dx_m)
    terrain_barrier = np.clip(
        0.68 * np.clip(slope / 0.12, 0.0, 1.0)
        + 0.32 * rockiness, 0.0, 1.0)
    climate_barrier = np.clip(
        0.38 * np.clip((-coldest - 8.0) / 24.0, 0.0, 1.0)
        + 0.32 * np.clip((warmest - 36.0) / 14.0, 0.0, 1.0)
        + 0.30 * np.clip((1.0 - aridity) / 0.8, 0.0, 1.0),
        0.0, 1.0)
    physical_barrier = np.clip(
        0.62 * terrain_barrier + 0.38 * climate_barrier, 0.0, 1.0)
    return {
        "terrain_barrier": terrain_barrier,
        "climate_barrier": climate_barrier,
        "physical_barrier": physical_barrier,
    }


def border_trade_fields(
        fields: Mapping[str, np.ndarray], *, world_dir: str | None = None,
        radius_km: float = 6371.0) -> dict[str, np.ndarray]:
    """Compose political borders with physical access and resource contrasts."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("border-trade land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    realm = np.asarray(fields["realm"])
    if realm.shape != shape:
        realm = np.asarray(Image.fromarray(realm.astype(np.int32), mode="I").resize(
            (shape[1], shape[0]), Image.Resampling.NEAREST))
    resource_id = np.asarray(fields["resource_primary_id"])
    if resource_id.shape != shape:
        resource_id = np.asarray(Image.fromarray(
            resource_id.astype(np.int32), mode="I").resize(
                (shape[1], shape[0]), Image.Resampling.NEAREST))
    prospectivity = np.clip(field("resource_prospectivity"), 0.0, 1.0)
    grid = Grid(shape[1], shape[0], float(radius_km))
    barriers = physical_barrier_fields(fields, shape, radius_km)
    terrain_barrier = barriers["terrain_barrier"]
    climate_barrier = barriers["climate_barrier"]
    physical_barrier = barriers["physical_barrier"]

    border = np.zeros(shape, dtype=bool)
    complementarity = np.zeros(shape, dtype=float)
    dependency = np.zeros(shape, dtype=float)
    for dy, dx in ((-1, -1), (-1, 0), (-1, 1), (0, -1),
                   (0, 1), (1, -1), (1, 0), (1, 1)):
        other_realm = _shift_neighbour(realm, dy, dx, -999)
        crossing = (land & (realm >= 0) & (other_realm >= 0)
                    & (realm != other_realm))
        border |= crossing
        other_id = _shift_neighbour(resource_id, dy, dx, 0)
        other_prospectivity = _shift_neighbour(prospectivity, dy, dx, 0.0)
        contrast = crossing & (resource_id > 0) & (other_id > 0) \
            & (resource_id != other_id)
        complementarity = np.maximum(
            complementarity,
            np.where(contrast, np.minimum(prospectivity,
                                          other_prospectivity), 0.0))
        dependency = np.maximum(
            dependency,
            np.where(crossing,
                     np.clip(other_prospectivity - prospectivity, 0.0, 1.0),
                     0.0))

    roads, ports, authored = _route_and_political_masks(world_dir, shape)
    network = (roads | ports) & land
    if network.any():
        road_distance, _road_seed = jump_flood_distance(
            grid, roads & land) if (roads & land).any() else (
                np.full(shape, np.pi * float(radius_km)), None)
        port_distance, _port_seed = jump_flood_distance(
            grid, ports & land) if (ports & land).any() else (
                np.full(shape, np.pi * float(radius_km)), None)
        connectivity = np.maximum(
            np.exp(-road_distance / 180.0), np.exp(-port_distance / 250.0))
    else:
        connectivity = np.zeros(shape, dtype=float)

    if border.any():
        border_distance, _border_seed = jump_flood_distance(grid, border)
        border_proximity = np.exp(-border_distance / 120.0)
    else:
        border_proximity = np.zeros(shape, dtype=float)

    for _step in range(5):
        complementarity = np.maximum(
            complementarity, _neighbour_max(complementarity) * 0.82)
        dependency = np.maximum(
            dependency, _neighbour_max(dependency) * 0.82)
        complementarity = np.where(land, complementarity, 0.0)
        dependency = np.where(land, dependency, 0.0)

    factor = max(1, int(math.ceil(max(shape[0] / 240.0,
                                     shape[1] / 480.0))))
    planning_land = _block_mean(land, factor) >= 0.28
    planning_network = _block_mean(network, factor) > 0.04
    planning_cost = 1.0 + 3.5 * _block_mean(physical_barrier, factor)
    planning_roads = _block_mean(roads & land, factor) > 0.04
    planning_cost = np.where(planning_roads, planning_cost * 0.55,
                             planning_cost)
    days = _multi_source_land_days(
        planning_land, planning_cost, planning_network, float(radius_km))
    finite_days = days[np.isfinite(days)]
    fill_days = max(float(finite_days.max()) if finite_days.size else 0.0, 90.0)
    access_days = _resize(np.where(np.isfinite(days), days, fill_days), shape)
    access_index = np.exp(-np.minimum(access_days, 180.0) / 12.0)

    authored_proximity = np.zeros(shape, dtype=float)
    if authored.any():
        authored_distance, _authored_seed = jump_flood_distance(grid, authored)
        authored_proximity = np.exp(-authored_distance / 180.0)
    border_friction = np.clip(
        border_proximity * (0.45 + 0.55 * physical_barrier)
        * (1.0 - 0.55 * connectivity), 0.0, 1.0)
    trade_dependence = np.clip(
        dependency * (0.35 + 0.65 * connectivity), 0.0, 1.0)
    trade_opportunity = np.clip(
        complementarity * connectivity * access_index
        * (1.0 - 0.55 * border_friction), 0.0, 1.0)

    def land_only(values: np.ndarray):
        return np.where(land, np.asarray(values, dtype=np.float32), np.nan)

    return {
        "border_friction_index": land_only(border_friction),
        "trade_dependence_index": land_only(trade_dependence),
        "cross_border_trade_opportunity": land_only(trade_opportunity),
        "trade_network_access_days": land_only(access_days),
        "border_crossing_proximity": land_only(border_proximity),
        "road_port_connectivity": land_only(connectivity),
        "resource_complementarity": land_only(complementarity),
        "terrain_barrier_index": land_only(terrain_barrier),
        "climate_barrier_index": land_only(climate_barrier),
        "authored_frontier_state": land_only(authored_proximity),
    }


def moisture_provenance_fields(
        fields: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Share of annual rain from each saved source tracer, land and sea."""

    precip = np.maximum(np.asarray(fields["precip_annual"], dtype=float), 0.0)
    shape = precip.shape
    denominator = np.maximum(precip, 0.5)
    wet = precip > 0.0

    def share(name: str) -> np.ndarray:
        source = np.maximum(np.asarray(fields[name], dtype=float), 0.0)
        if source.shape != shape:
            raise ValueError(f"{name} does not match the precipitation grid")
        values = np.clip(source / denominator, 0.0, 1.0)
        return np.where(wet, values, np.nan).astype(np.float32)

    return {
        "moisture_ocean_share": share("precip_ocean_source_mm"),
        "moisture_recycled_share": share("precip_recycled_source_mm"),
        "moisture_unresolved_share": share("precip_unresolved_source_mm"),
    }


def calculate_derived_map_fields(
        view_id: str, fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0,
        world_dir: str | None = None,
        origin_id: str | None = None, season: str = "annual",
        direction: str = "outbound") -> dict[str, np.ndarray]:
    if view_id == "water_security":
        return water_security_fields(fields, radius_km=radius_km)
    if view_id == "moisture_provenance":
        return moisture_provenance_fields(fields)
    if view_id == "ridge_systems":
        from .ridge_skeleton import ridge_systems_fields
        return ridge_systems_fields(fields)
    if view_id == "agricultural_calendar":
        return agricultural_calendar_fields(
            fields, radius_km=radius_km,
            season_weights=season_weights_for(world_dir))
    if view_id == "floodplain_exposure":
        return floodplain_exposure_fields(
            fields, world_dir=world_dir, radius_km=radius_km)
    if view_id == "maritime_accessibility":
        if not origin_id:
            raise ValueError("maritime accessibility requires an origin port")
        return maritime_accessibility_fields(
            fields, world_dir=world_dir, origin_id=origin_id,
            season=season, direction=direction, radius_km=radius_km)
    if view_id == "border_trade":
        return border_trade_fields(
            fields, world_dir=world_dir, radius_km=radius_km)
    raise ValueError(f"unknown derived map recipe: {view_id}")
