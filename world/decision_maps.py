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

from .biomes import POLAR_WARMEST_C, too_cold_to_farm_cells
from .sphere import Grid, jump_flood_distance
from .decision_routing import (land_access_days as _multi_source_land_days,
    sailing_cost_surface as _sailing_cost_surface, marine_access, spread_proxy)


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
        "cache": "dynamic-map cache keyed by saved-input identity and recipe version",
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
        "cache": "dynamic-map cache keyed by saved-input identity and recipe version",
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
        "cache": "dynamic-map cache keyed by saved-input identity and recipe version",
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
        {"field": "four seasonal temperatures with the annual mean's fine detail", "units": "deg C",
         "role": "cold and heat constraints", "normalization": "a season below 10 C is fully cold-limited (the polar line, as the farming line reads it); 30 to 42 C heat ramp"},
        {"field": "warmest month and biome", "units": "deg C and class",
         "role": "farming line", "normalization": "no growing window where no month reaches 10 C or the map draws tundra, polar desert or ice (the line settlement kinds and goods read); where a month does, the warmest season is warm enough"},
        {"field": "four seasonal rainfall samples and annual precipitation", "units": "relative samples rescaled to mm/year rates",
         "role": "seasonal moisture", "normalization": "each sample x annual precipitation / its season-weighted mean (as Koppen reads them); 0 to 600 mm/year-rate availability with excess-rain drainage penalty"},
        {"field": "river/lake distance and shallow groundwater", "units": "km and mm",
         "role": "surface-water and groundwater access", "normalization": "250 km distance decay and log 0 to 2500 mm storage"},
        {"field": "reliable rivers and fresh lakes", "units": "driest-season discharge m3/s, channel and lake regime",
         "role": "irrigation", "normalization": "within 35 km of a perennial river still carrying 10 m3/s in its driest season or a fresh lake (the water and reach at which the species ranges grow a crop beside water), a season short of rain is watered as though 600 mm/year fell"},
        {"field": "oases and springs", "units": "aridity, water-table depth m, saturated thickness m",
         "role": "irrigation", "normalization": "within 8 km of dry ground inland of the shore where a water table within 12 m over rock yielding 250 m3/day comes nearest the surface among its neighbours, watered as a reliable river waters"},
        {"field": "flooding rivers", "units": "wettest-season discharge m3/s",
         "role": "seasonal irrigation", "normalization": "within 15 km of a river that is not reliable but carries 30 m3/s in its wettest season, a season's rain is made up to half the 600 mm/year rate (flood-recession farming)"},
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
        "cache": "dynamic-map cache keyed by saved-input identity and recipe version",
        "invalidation_stages": ["climate", "hydrology", "surface", "domestication", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no crop-yield confidence interval",
        "missing": "monthly weather, crop-specific phenology, canal works and the water a river can spare, and farm management",
    },
    "limitations": [
        "Four seasonal samples are not a monthly planting calendar.",
        "Scores are comparative growing-condition proxies, not crop yields.",
        "A season below 10 C is not a window, however good its soil and water (except the warmest season where a month reaches 10 C), and where no month reaches 10 C no season is.",
        "The generic thermal envelope does not replace crop-specific phenology.",
        "Irrigation is read from perennial rivers carrying at least 10 m3/s in their driest season and fresh lakes within 35 km, oases and springs within 8 km, and half-credit flood farming within 15 km of rivers carrying 30 m3/s in their wettest season; deep wells, canal works and how many fields the water can serve are not modelled.",
        "Domestication context describes local potential and wild ancestors, not present-day adoption.",
    ],
})

FLOODPLAIN_EXPOSURE_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "model_version": 2,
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
        "source": "saved world fields plus world summary, canonical transport (legacy GeoJSON fallback), and author overrides",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by saved-field, canonical transport, summary and override identities plus recipe version",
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
    "model_version": 2,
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
        "travel_model": "native spherical marine grid excluding lakes; edge-connected shores and no blocked diagonal corners; nearest reachable origin quay per basin",
        "direction": "outbound solves origin to destination; inbound solves the reversed edge graph from destination to origin",
        "speed": "175 km/day baseline, matching Travel's sailing-ship mode",
        "cost": "mean endpoint friction times arc km times clip(1 - 0.28 wind assistance - 0.22 current assistance, 0.55, 1.75); friction = 1 + 2.4 ice constraint + 1.15 shallow-water penalty",
        "local_opportunity": "maximum source strength x exp(-passable path km / 350), values below 0.01 omitted",
        "catchment": "exp(-min(sailing days, 180) / 18) x (0.35 + 0.65 x destination opportunity)",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world fields and named settlements from world_summary.json",
        "calculation": "deterministic, directional, seasonal, and revision-local",
        "temporal_resolution": "annual conditions or one of four named seasonal samples",
        "cache": "dynamic-map cache keyed by saved-input identities, recipe version, origin, season, direction, property, and drawing scale",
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
        "Sailing days are this wind/ice/depth accessibility model's equivalent cost, not Travel's itinerary time; both use the same native ground barriers.",
        "Ground approaches to the nearest reachable quay are excluded; unreachable marine cells and lakes have no sailing estimate.",
    ],
})

BORDER_TRADE_RECIPE = MappingProxyType({
    "schema_version": DERIVED_MAP_SCHEMA_VERSION,
    "model_version": 2,
    "id": "border_trade",
    "title": "Border friction & trade dependence",
    "classification": "deterministic political-economy authoring proxy",
    "question": "Where do borders impede movement, and where do connected neighboring resources create dependence or opportunity?",
    "inputs": [
        {"field": "realm", "units": "realm ID",
         "role": "saved political boundaries", "normalization": "shared ground edges between realms and distance to border"},
        {"field": "caravan traversal cost", "units": "equivalent caravan days to network",
         "role": "native-ground access proxy", "normalization": "24 km/day baseline with barrier friction 1 + 3.5 x physical barrier, multiplied by 0.55 on roads"},
        {"field": "saved roads and port settlements", "units": "km from network",
         "role": "network proximity on reachable ground", "normalization": "distance decay over 180 km roads and 250 km physically accessible ports; zero on disconnected ground"},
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
        "trade_opportunity": "resource complementarity x connectivity x exp(-min(access days, 180)/12) x (1 - 0.55 x border friction)",
        "resource_spread": "maximum shared-border contrast x exp(-passable path km / 400), values below 0.01 omitted",
        "range": [0.0, 1.0],
    },
    "provenance": {
        "source": "saved world fields, reachable world_summary ports, canonical transport (legacy GeoJSON fallback), and durable realm-edit records",
        "calculation": "deterministic and revision-local",
        "cache": "dynamic-map cache keyed by saved-field, transport, summary and edit identities plus recipe version",
        "invalidation_stages": ["climate", "surface", "resources", "civilization", "settlement", "render"],
    },
    "uncertainty": {
        "status": "limitations stated; no econometric or conflict probability",
        "missing": "population, production, prices, tariffs, treaties, capacity, demand, institutions, and observed trade flows",
    },
    "limitations": [
        "This is an authoring aid, not a prediction of conflict, trade volume, prosperity, or state behavior.",
        "Days measure access to the nearest saved road/port network, not a complete origin-to-destination itinerary.",
        "Access days are a barrier-based caravan cost proxy, not Travel's itinerary time; lakes and unreachable ground have no estimate.",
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
        return upsample_continuous(source, shape[0] // source.shape[0], bounded=True)
    image = Image.fromarray(source.astype(np.float32), mode="F")
    return np.asarray(image.resize(
        (shape[1], shape[0]), Image.Resampling.BILINEAR), dtype=float)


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
                          *, radius_km: float = 6371.0, plane=None,
                          beyond=None) -> dict[str, np.ndarray]:
    """Calculate the composite and all inspectable component layers.

    ``plane`` (measurements.plane_of) measures on a continent's or a
    region's frame instead of the world's grid, with ``beyond``
    (``plane_beyond``) for the water past its edge."""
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

    grid = plane or Grid(shape[1], shape[0], float(radius_km))
    distance_km = _surface_water_distance(fields, shape, grid, beyond)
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
                            shape: tuple[int, int], grid: Grid, beyond=None) -> np.ndarray:
    surface_water = (np.asarray(fields["is_river"], dtype=bool)
                     | np.asarray(fields["lake"], dtype=bool))
    if surface_water.shape != shape:
        raise ValueError("surface-water masks must match the saved land grid")
    return _distance_km(grid, surface_water, (beyond or {}).get("surface_water"))


def _distance_km(grid, mask: np.ndarray, beyond_km=None) -> np.ndarray:
    """Distance to the nearest cell of ``mask`` on the world's grid, or on a
    frame's plane (measurements.Plane), joined there with ``beyond_km``, the
    world's own distance past the frame's edge; half the world round where
    there is none."""
    from .measurements import Plane, joined_distance_km, plane_distance_km
    if not isinstance(grid, Plane):
        return jump_flood_distance(grid, mask)[0]
    nowhere = np.pi * float(grid.frame.radius_km)
    fine = plane_distance_km(mask, grid.cell_km).astype(np.float64)
    if beyond_km is not None:
        fine = joined_distance_km(fine, grid, beyond_km)
    return np.where(np.isfinite(fine), fine, nowhere)


def plane_beyond(world_dir: str | None, plane, radius_km: float) -> dict[str, np.ndarray]:
    """The world's own distances (km) to its surface water and story assets,
    resampled onto a frame's plane: what water security and floodplain
    exposure read of what lies past the frame's edge."""
    from .field_source import resample_global
    if not world_dir:
        return {}
    height, width = plane.world_shape
    grid = Grid(width, height, float(radius_km))
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        water = np.asarray(data["is_river"], dtype=bool) | np.asarray(data["lake"], dtype=bool)
    out = {"surface_water": jump_flood_distance(grid, water)[0].astype(np.float32)}
    assets = _asset_mask(world_dir, (height, width))
    if assets.any():
        out["assets"] = jump_flood_distance(grid, assets)[0].astype(np.float32)
    return resample_global(out, plane.frame)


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
    from .seasonal_rainfall import precip_rates
    return precip_rates(seasonal_raw, precip_annual, season_weights)


def season_weights_for(world_dir: str | None) -> np.ndarray | None:
    """The saved orbit's season weights, as Koppen uses them."""
    if not world_dir:
        return None
    from .koppen import _season_weights
    return _season_weights(world_dir)


def growing_season_temperatures(fields: Mapping[str, np.ndarray],
                                shape: tuple[int, int]) -> list[np.ndarray]:
    """The four season temperatures the calendar reads, on ``shape``.

    The archive keeps them at half resolution as box means, so a valley and
    the mountain beside it read their average height. On the land grid each
    season is the one shared reading (seasonal_temperature.
    season_temperature_grids: the frame grown to the grid with the annual
    mean's fine detail), which Köppen, the storm and snow maps, a town's
    season table and the travel planner read too: 0.04-0.18 °C from the
    solved seasons (RMSE on land), where the frame alone was 0.5-0.8 °C and
    up to 9.7 °C in a mountain's box. Frames already on ``shape`` (the
    monsoon reads the frames' own grid) are read as they are.
    """
    from .seasonal_temperature import season_temperature_grids
    grown = None
    out = []
    for season in SEASONS:
        frame = np.asarray(fields[f"season_{season}_temperature"])
        if frame.shape == tuple(shape):
            out.append(np.asarray(frame, dtype=float))
            continue
        if grown is None:
            # The annual mean is read only where a frame must be grown to it.
            if np.asarray(fields["temp_annual"]).shape != tuple(shape):
                raise ValueError("the annual temperature must be on the grid the seasons are read on")
            grown = season_temperature_grids(fields)
        out.append(grown[season])
    return out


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
        surface_access: np.ndarray, too_cold: np.ndarray,
        season_peak: np.ndarray | None = None,
        if_warm: bool = False, irrigated: np.ndarray | None = None,
        if_watered: bool = False) -> dict[str, np.ndarray]:
    """Score the four seasonal samples of any set of cells.

    The seasonal inputs carry the season on their first axis; everything
    else has the shape of the cells. The same arithmetic serves the whole
    map and a handful of named places, so a place's window count is the
    count the map draws there.

    A season is warm enough to grow in at ``POLAR_WARMEST_C`` (10 °C), the
    line below which no crop ripens (biomes.too_cold_to_farm_cells, which
    the settlement kind, its goods and its city plan read); below it the
    season is fully cold-limited. A soft 2-10 °C ramp let a cool 7 °C
    spring or autumn score a viable window. ``too_cold`` marks the cells
    too cold to ripen a crop (no month reaches 10 °C, or tundra, polar
    desert or ice): no season there is warm enough, however mild. Where a
    month does reach 10 °C the warmest season is warm enough, read or not
    a few tenths under it: the four samples are moments of the year and
    the warmest month the peak of twelve, so the calendar and the farming
    line agree at every cell. ``season_peak`` is the warmest of the four
    season temperatures, given when ``temperatures`` holds fewer than four.
    ``if_warm`` adds ``scores_if_warm``: what each season would score were
    it warm enough to grow in (the 10 °C season rule alone lifted; a cell
    too cold to farm still scores nothing), which ``seasons_too_cold``
    reads.

    ``irrigated`` is each cell's irrigation credit (``irrigation_credit``;
    True reads as 1): where it is 1 (a reliable river, fresh lake, oasis or
    spring within reach) a season's rain falls short of nothing, as though
    the 600 mm/year rate a crop wants fell (too much rain on poorly drained
    ground still costs what it did); a flooding river's partial credit makes
    a season's rain up to that share of it. A desert town on a great river
    grows crops in every season warm enough, as the Nile's did. ``if_watered`` adds
    ``scores_if_watered``: what each season would score were every cell so
    watered (temperature and soil as they are), which ``seasons_too_dry``
    reads.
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

    temperatures = np.asarray(temperatures, dtype=float)
    too_cold = np.asarray(too_cold, dtype=bool)[None, ...]
    peak = (temperatures.max(axis=0) if season_peak is None
            else np.asarray(season_peak, dtype=float))[None, ...]
    warm_enough = (temperatures >= POLAR_WARMEST_C) | (temperatures >= peak)
    cold_support = np.where(warm_enough & ~too_cold, 1.0, 0.0)
    heat_support = np.clip((42.0 - temperatures) / 12.0, 0.0, 1.0)
    temperature_support = np.minimum(cold_support, heat_support)
    rain_supply = np.clip(precipitation / IRRIGATION_AVAILABILITY_MM_YEAR, 0.0, 1.0)
    if irrigated is not None:
        credit = np.asarray(irrigated, dtype=float)[None, ...]
        rain_supply = np.where(credit > 0.0, np.fmax(rain_supply, credit), rain_supply)
    excess_rain = np.clip((precipitation - 3000.0) / 2500.0, 0.0, 1.0)
    drained = 1.0 - excess_rain * (1.0 - drainage)[None, ...] * 0.55

    def ground(rain_support: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        water = np.clip(
            0.70 * rain_support
            + 0.18 * groundwater_support[None, ...]
            + 0.12 * surface_access[None, ...], 0.0, 1.0)
        return water, 0.55 * water + 0.45 * soil_support[None, ...]

    water_support, ground_support = ground(rain_supply * drained)
    scores = np.clip(temperature_support * ground_support, 0.0, 1.0)
    out = {
        "scores": scores,
        "cold_support": cold_support,
        "heat_support": heat_support,
        "water_support": water_support,
        "soil_support": soil_support,
    }
    if if_warm:
        out["scores_if_warm"] = np.clip(
            np.minimum(np.where(too_cold, 0.0, 1.0), heat_support) * ground_support,
            0.0, 1.0)
    if if_watered:
        out["scores_if_watered"] = np.clip(
            temperature_support * ground(np.broadcast_to(drained, scores.shape))[1], 0.0, 1.0)
    return out


def seasons_too_dry(scores: np.ndarray, scores_if_watered: np.ndarray) -> np.ndarray:
    """Cells too dry to farm: no season is a growing window, but one would
    be were its fields watered. The seasons warm enough to grow in are too
    dry, and no reliable river, fresh lake, oasis or spring lies within reach
    to water them (such a cell is watered already, so it is never marked;
    a flooding river's half credit may still leave one too dry). Seasons on
    the first axis, as ``growing_season_scores`` returns them with
    ``if_watered``.
    """
    return ((np.max(scores, axis=0) < GROWING_WINDOW_THRESHOLD)
            & (np.max(scores_if_watered, axis=0) >= GROWING_WINDOW_THRESHOLD))


def seasons_too_cold(scores: np.ndarray, scores_if_warm: np.ndarray) -> np.ndarray:
    """Cells too cold to farm by their seasons, though a month reaches 10 °C.

    No season is a growing window, but one would be were it warm enough to
    grow in: the seasons with the rain (and soil) for a crop are all under
    ``POLAR_WARMEST_C``, and the warm ones too dry or too hot. On the Dim
    Star test world these are farmland under the warmest-month line whose
    only wet seasons are 7-10 °C. Seasons on the first axis, as
    ``growing_season_scores`` returns them with ``if_warm``.
    """
    return ((np.max(scores, axis=0) < GROWING_WINDOW_THRESHOLD)
            & (np.max(scores_if_warm, axis=0) >= GROWING_WINDOW_THRESHOLD))


#: Lake regimes too salty to water a field (hydrology.LAKE_REGIME_NAMES:
#: a closed saline lake and a seasonal salt pan).
SALINE_LAKE_REGIMES = (3, 5)


#: The channel regime of a river that flows all year (hydrology.
#: CHANNEL_REGIME_NAMES: its driest season carries at least
#: river_perennial_min_discharge_m3s, a set share of its mean).
PERENNIAL_CHANNEL = 1

#: The least a perennial river carries in its driest season
#: (``discharge_min_m3s``, the lowest of its four seasonal flows) for a town
#: to water its fields from it (``reliable_water``). A canal needs about a
#: litre a second for each hectare it waters through a dry season, so
#: 10 m3/s waters some 10,000 ha, 100 km2 of fields: a town's, where the
#: hydrology's own perennial floor (river_perennial_min_discharge_m3s, 2 m3/s)
#: waters a village's.
RELIABLE_RIVER_MIN_M3S = 10.0

#: Existing calendar availability assumption, not rainfall or withdrawn volume.
#: Also used by the irrigated cereal habitat envelopes; excess rain is retained.
IRRIGATION_AVAILABILITY_MM_YEAR = 600.0

#: The saved fields ``reliable_water`` reads, when the world saved them.
RELIABLE_WATER_FIELDS = ("discharge_min_m3s", "channel_regime_id", "lake_regime_id")


def reliable_water(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """Water a people can draw on all year: a fresh lake, or a reliable river.

    The one test the Agricultural calendar waters fields by
    (``irrigated_cells``), the species ranges grow a paddy, a cotton field
    or a date palm beside (species_ranges.Habitat.water, which the markets'
    crops read), and a town is too dry to farm without
    (``seasons_too_dry``), so all of them agree.

    A river is reliable by what the hydrology saves of its flow, not by the
    size of its catchment: one the hydrology calls perennial
    (``channel_regime_id``, when saved; its driest season still flows) that
    still carries ``RELIABLE_RIVER_MIN_M3S`` in its driest season
    (``discharge_min_m3s``). A 50,000 km2 catchment line left compact 576601
    t332 and Dim Star 576601 t326, desert towns on perennial rivers carrying
    21 and 122 m3/s in their driest season, too dry to farm because their
    catchments (41,359 and 44,200 km2) fell just short of it. On the compact
    576601 and 60613 and Dim Star 576601 worlds every town with no rain-fed
    window and a perennial river within reach has one carrying at least
    21 m3/s, while the weakest 1% of the perennial rivers draining over
    50,000 km2 through dry land (aridity under 0.5) carry 3.7-10.6 m3/s:
    the line loses 12-16 watered cells a world, beside those. A great
    catchment that runs dry in a season waters nothing. Closed saline lakes and salt pans water nothing
    (``lake_regime_id``, when saved). A world saved without the dry-season
    flow draws on its lakes alone. Shallow groundwater is not a source here:
    dry ground over a water table within 12 m, the oasis landmarks' line, is
    a fifth to a third of the deserts on the test worlds. It waters fields
    only where it comes out, at an oasis or spring (``groundwater_sources``),
    which ``irrigation_classes`` reads beside this.
    """
    lake = np.asarray(fields["lake"], dtype=bool)
    get = fields.get if hasattr(fields, "get") else (lambda name: None)
    regime = get("lake_regime_id")
    fresh = lake if regime is None else lake & ~np.isin(np.asarray(regime), SALINE_LAKE_REGIMES)
    low_flow = get("discharge_min_m3s")
    if low_flow is None:
        return fresh
    # At the archive's precision, so a build and its saved world agree.
    rivers = (np.asarray(fields["is_river"], dtype=bool)
              & (np.asarray(low_flow, dtype=np.float32) >= np.float32(RELIABLE_RIVER_MIN_M3S)))
    channel = get("channel_regime_id")
    if channel is not None:
        rivers &= np.asarray(channel) == PERENNIAL_CHANNEL
    return fresh | rivers


#: Where groundwater comes out: dry ground (aridity under the Koppen dry
#: line, aquifers.ARID_MOISTURE, where rain alone cannot water a field) that
#: is not a river, lake or salt pan, over a water table within the oasis
#: landmarks' 12 m (geosite_coastal.landmarks: a hand-dug well or a shaduf
#: reaches it, and in the lowest ground it seeps out as springs).
OASIS_MAX_ARIDITY = 1.0
OASIS_WATER_TABLE_M = 12.0
#: ...over rock that yields a useful well: the aquifers' own line
#: (aquifers.USEFUL_YIELD_M3_PER_DAY, 250 m3/day), read per cell from the
#: saved saturated thickness as the aquifers read a body's yield.
OASIS_MIN_YIELD_M3_DAY = 250.0
#: How far an oasis or spring waters fields. Oases are local: the gardens
#: of Siwa, Kharga or al-Hasa reach a few kilometres from their springs and
#: wells, the largest some 10 km, so 8 km. On a grid coarser than that it is
#: the source's own cell.
OASIS_REACH_KM = 8.0
#: A river that is not reliable (``reliable_water``) but whose wettest season
#: (``discharge_peak_m3s``, the highest of its four seasonal flows) carries at
#: least this floods fields enough to sow on its falling water (flood-
#: recession and spate farming: the Nile's basins, the Senegal's walo, the
#: wadis of Yemen). The volume a 10 m3/s dry season gives a town's canals
#: (``RELIABLE_RIVER_MIN_M3S``), three times over, because only about a third
#: of a flood can be led or spread onto fields.
SEASONAL_FLOOD_MIN_M3S = 30.0
#: How far the flood reaches: the floodplain and the spate channels led off
#: it, about 15 km to either side of a broad valley; on a coarser grid, the
#: river's own cell.
SEASONAL_REACH_KM = 15.0
#: What flood farming gives a field, as a share of the 600 mm/year
#: availability a perennial canal gives (``IRRIGATION_AVAILABILITY_MM_YEAR``):
#: one flood a year, and in a poor year half the basin stays dry, so on
#: average half. A partial credit: a season's rain is made up to half.
SEASONAL_IRRIGATION_CREDIT = 0.5

#: Irrigation classes (``irrigation_classes``), strongest first: a cell in
#: reach of more than one source reads the strongest.
IRRIGATION_CLASS_NAMES = {0: "none", 1: "perennial", 2: "oasis", 3: "seasonal"}
#: The share of ``IRRIGATION_AVAILABILITY_MM_YEAR`` each class gives.
IRRIGATION_CREDITS = {0: 0.0, 1: 1.0, 2: 1.0, 3: SEASONAL_IRRIGATION_CREDIT}

#: The saved fields ``groundwater_sources`` reads.
GROUNDWATER_SOURCE_FIELDS = ("aridity", "depth_to_water_m", "aquifer_thickness_m", "salt_pan")
#: Every saved field the irrigation classes read when the world saved it:
#: without one, that source waters nothing.
IRRIGATION_FIELDS = RELIABLE_WATER_FIELDS + GROUNDWATER_SOURCE_FIELDS + ("discharge_peak_m3s",)


def _get(fields: Mapping[str, np.ndarray], name: str):
    return fields.get(name) if hasattr(fields, "get") else None


def well_yield_m3_day(thickness_m: np.ndarray) -> np.ndarray:
    """A sustained well yield from a cell's saved saturated thickness, as
    aquifers.build_aquifers reads a body's: thickness x productivity x 4,
    with productivity the thickness's share of a perfect host's."""
    from .aquifers import MAX_SATURATED_THICKNESS_M
    thickness = np.maximum(np.asarray(thickness_m, dtype=np.float32), np.float32(0.0))
    return np.float32(4.0) * thickness * thickness / np.float32(MAX_SATURATED_THICKNESS_M)


def groundwater_sources(fields: Mapping[str, np.ndarray], plane=None) -> np.ndarray:
    """Oases and springs: the cells where groundwater comes out on dry ground.

    Dry land (aridity under ``OASIS_MAX_ARIDITY``), not a river, lake or salt
    pan, over a water table within ``OASIS_WATER_TABLE_M`` and rock yielding
    ``OASIS_MIN_YIELD_M3_DAY``, where the table comes no further from the
    ground than at any land neighbour: the low point the groundwater flows
    out at. The neighbour test makes them points, not the fifth to a third
    of the deserts over shallow water. Dry ground bordering the sea is not
    one: there the shallow water is the sea's wedge under the shore, brackish
    and evaporating into a coastal sabkha (the Gulf's, the Rann of Kutch's),
    and an arid coast's low ground is where every desert table drains. A
    world saved without the aquifer fields has none. On a frame's ``plane``
    (measurements.plane_of) the neighbours do not wrap round.
    """
    land = np.asarray(fields["land"], dtype=bool)
    if any(_get(fields, name) is None for name in GROUNDWATER_SOURCE_FIELDS):
        return np.zeros(land.shape, dtype=bool)
    # At the archive's precision, so a build and its saved world agree.
    depth = np.asarray(fields["depth_to_water_m"], dtype=np.float32)
    aridity = np.asarray(fields["aridity"], dtype=np.float32)
    thickness = np.asarray(fields["aquifer_thickness_m"], dtype=np.float32)
    surface = (np.asarray(fields["is_river"], dtype=bool) | np.asarray(fields["lake"], dtype=bool)
               | np.asarray(fields["salt_pan"], dtype=bool))
    if not (depth.shape == aridity.shape == thickness.shape == surface.shape == land.shape):
        raise ValueError("groundwater fields must match the saved land grid")
    with np.errstate(invalid="ignore"):
        candidate = (land & ~surface & (aridity < np.float32(OASIS_MAX_ARIDITY))
                     & (depth >= 0) & (depth <= np.float32(OASIS_WATER_TABLE_M))
                     & (well_yield_m3_day(thickness) >= np.float32(OASIS_MIN_YIELD_M3_DAY)))
    if not candidate.any():
        return candidate
    # The shallowest table among its land neighbours (longitude wraps, the
    # poles do not); ties count, so a flat seep is a source along its length.
    table = np.where(land, depth, np.inf).astype(np.float32)
    padded = np.pad(table, ((1, 1), (0, 0)), mode="constant", constant_values=np.inf)
    sea = np.pad(~land, ((1, 1), (0, 0)), mode="constant", constant_values=False)
    shallowest = np.full(land.shape, np.inf, dtype=np.float32)
    shore = np.zeros(land.shape, dtype=bool)
    for dy in (-1, 0, 1):
        band = padded[1 + dy:1 + dy + land.shape[0]]
        water = sea[1 + dy:1 + dy + land.shape[0]]
        for dx in (-1, 0, 1):
            if dy or dx:
                if plane is None:
                    np.minimum(shallowest, np.roll(band, -dx, axis=1), out=shallowest)
                    shore |= np.roll(water, -dx, axis=1)
                else:
                    cols = np.clip(np.arange(land.shape[1]) + dx, 0, land.shape[1] - 1)
                    np.minimum(shallowest, band[:, cols], out=shallowest)
                    shore |= water[:, cols]
    return candidate & ~shore & (depth <= shallowest)


def seasonal_rivers(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """Rivers that flood fields once a year: not reliable (``reliable_water``)
    but carrying ``SEASONAL_FLOOD_MIN_M3S`` in their wettest season. A world
    saved without the seasonal peak has none."""
    river = np.asarray(fields["is_river"], dtype=bool)
    peak = _get(fields, "discharge_peak_m3s")
    if peak is None:
        return np.zeros(river.shape, dtype=bool)
    return (river & ~reliable_water(fields)
            & (np.asarray(peak, dtype=np.float32) >= np.float32(SEASONAL_FLOOD_MIN_M3S)))


def irrigation_sources(fields: Mapping[str, np.ndarray], plane=None) -> tuple:
    """Every irrigation source as (kind, class, source mask, reach km),
    strongest first: the reliable rivers and fresh lakes, the oases and
    springs, the flooding rivers."""
    from .species_ranges import WATER_REACH_KM
    return (("perennial", 1, reliable_water(fields), float(WATER_REACH_KM[0])),
            ("oasis", 2, groundwater_sources(fields, plane), OASIS_REACH_KM),
            ("seasonal", 3, seasonal_rivers(fields), SEASONAL_REACH_KM))


def irrigation_classes(fields: Mapping[str, np.ndarray], *, radius_km: float,
                       plane=None) -> np.ndarray:
    """Each cell's irrigation (``IRRIGATION_CLASS_NAMES``), the strongest in
    reach: 1 perennial, within 35 km of ``reliable_water`` (the reach at which
    the species ranges grow a crop fully beside the same water,
    species_ranges.WATER_REACH_KM); 2 an oasis or spring, within
    ``OASIS_REACH_KM`` of ``groundwater_sources``; 3 seasonal flood farming,
    within ``SEASONAL_REACH_KM`` of ``seasonal_rivers``; else 0. Reach is the
    cell-centre arc distance, so a source's own cell is always in it; on a
    frame's ``plane`` (measurements.plane_of) the distance on its plane."""
    from .measurements import nearest_mask_distance_km, plane_distance_km
    land = np.asarray(fields["land"], dtype=bool)
    out = np.zeros(land.shape, dtype=np.int8)
    for _kind, value, mask, reach in reversed(irrigation_sources(fields, plane)):
        if mask.any():
            distance = (nearest_mask_distance_km(mask, float(radius_km), max_distance_km=reach)
                        if plane is None else plane_distance_km(mask, plane.cell_km))
            out[distance <= reach] = value
    return out


def irrigation_credit(fields: Mapping[str, np.ndarray], *, radius_km: float,
                      plane=None) -> np.ndarray:
    """Each cell's irrigation as a share of the 600 mm/year availability
    (``IRRIGATION_CREDITS``): 1 by a reliable river, fresh lake, oasis or
    spring, ``SEASONAL_IRRIGATION_CREDIT`` by a flooding river, else 0."""
    credits = np.array([IRRIGATION_CREDITS[key] for key in sorted(IRRIGATION_CREDITS)],
                       dtype=np.float32)
    return credits[irrigation_classes(fields, radius_km=radius_km, plane=plane)]


def irrigated_cells(fields: Mapping[str, np.ndarray], *, radius_km: float) -> np.ndarray:
    """The cells whose fields are watered all year: within reach of
    ``reliable_water``, an oasis or a spring (``irrigation_classes`` 1 and 2).
    A flooding river's partial credit is ``irrigation_credit``'s."""
    classes = irrigation_classes(fields, radius_km=radius_km)
    return (classes == 1) | (classes == 2)


def irrigation_source_at(fields: Mapping[str, np.ndarray], row: int, col: int, *,
                         radius_km: float, sources: tuple | None = None) -> dict | None:
    """What waters the fields at one cell, as ``irrigation_classes`` reads
    it: ``{"kind", "row", "col", "distance_km"}`` for the nearest source of
    the strongest class in reach; None where nothing does. ``sources`` is
    ``irrigation_sources(fields)``, for a caller reading many cells."""
    if sources is None:
        sources = irrigation_sources(fields)
    height, width = np.asarray(fields["land"]).shape
    lat0 = np.deg2rad(90.0 - (row + 0.5) * 180.0 / height)
    lon0 = np.deg2rad(-180.0 + (col + 0.5) * 360.0 / width)
    for kind, _value, mask, reach in sources:
        rows, cols = np.nonzero(mask)
        if not rows.size:
            continue
        lat = np.deg2rad(90.0 - (rows + 0.5) * 180.0 / height)
        lon = np.deg2rad(-180.0 + (cols + 0.5) * 360.0 / width)
        haversine = (np.sin((lat - lat0) / 2.0) ** 2
                     + np.cos(lat) * np.cos(lat0) * np.sin((lon - lon0) / 2.0) ** 2)
        distance = 2.0 * float(radius_km) * np.arcsin(np.sqrt(np.clip(haversine, 0.0, 1.0)))
        best = int(np.argmin(distance))
        # A hair over the reach, for the float32 distances the classes use.
        if float(distance[best]) <= reach * (1.0 + 1e-5):
            return {"kind": kind, "row": int(rows[best]), "col": int(cols[best]),
                    "distance_km": round(float(distance[best]), 1)}
    return None


#: The saved fields ``growing_scores_at`` reads.
GROWING_FIELDS = (
    "land", "elevation", "precip_annual", "is_river", "lake", "soil_fertility",
    "soil_depth_m", "soil_drainage", "soil_rockiness", "groundwater_storage_mm",
    "temp_annual", "temp_warmest", "biome_id",
    *(f"season_{season}_temperature" for season in SEASONS),
    *(f"season_{season}_precip_raw" for season in SEASONS))
#: ...and those it reads when the world saved them: which rivers, lakes,
#: oases and springs water fields (``irrigation_classes``).
GROWING_OPTIONAL_FIELDS = IRRIGATION_FIELDS


def growing_scores_at(fields: Mapping[str, np.ndarray], rows, cols, *,
                      radius_km: float = 6371.0,
                      season_weights: np.ndarray | None = None,
                      if_watered: bool = False) -> np.ndarray | dict[str, np.ndarray]:
    """The four seasonal growing scores (season, cell) at a few cells.

    The Agricultural calendar map's own inputs and arithmetic, read at the
    given cells of the saved fields (the seasons' one shared reading,
    ``growing_season_temperatures``; fields watered as
    ``irrigation_credit`` says), so a place's score is the score the map draws
    there. ``if_watered`` returns ``scores``, ``scores_if_watered``,
    ``irrigated`` (fully watered) and ``irrigation_credit``
    (``growing_season_scores``) instead, for a verdict.
    """
    from .grid_sampling import linear_grid
    from .world_meaning import distance_to_mask_km
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    rows = np.atleast_1d(np.asarray(rows, dtype=np.int64))
    cols = np.atleast_1d(np.asarray(cols, dtype=np.int64))

    def at(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)[rows, cols]

    water = (np.asarray(fields["is_river"], dtype=bool)
             | np.asarray(fields["lake"], dtype=bool))
    distance_km = distance_to_mask_km(water, rows, cols, radius_km)
    temperatures = growing_season_temperatures(fields, shape)
    credit = irrigation_credit(fields, radius_km=radius_km)[rows, cols]
    grown = growing_season_scores(
        temperatures=np.stack([values[rows, cols] for values in temperatures]),
        precipitation=seasonal_precip_rates(
            np.stack([linear_grid(fields[f"season_{season}_precip_raw"], shape)[rows, cols]
                      for season in SEASONS]),
            at("precip_annual"), season_weights),
        fertility=at("soil_fertility"), depth_m=at("soil_depth_m"),
        drainage=at("soil_drainage"), rockiness=at("soil_rockiness"),
        slope=growing_slope_at(fields["elevation"], rows, cols, radius_km),
        groundwater_mm=at("groundwater_storage_mm"),
        surface_access=np.exp(-distance_km / 250.0),
        too_cold=too_cold_to_farm_cells(at("temp_warmest"), at("biome_id")),
        irrigated=credit, if_watered=if_watered)
    if if_watered:
        return {"scores": grown["scores"], "scores_if_watered": grown["scores_if_watered"],
                "irrigated": credit >= 1.0, "irrigation_credit": credit}
    return grown["scores"]


def growing_conditions(
        fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0,
        season_weights: np.ndarray | None = None,
        best_only: bool = False,
        if_warm: bool = False, if_watered: bool = False,
        plane=None, beyond=None, measured=None, sites=None) -> dict[str, np.ndarray]:
    """Shared seasonal growing evidence for map readings and scenario harvests.

    History needs only the best score. Evaluate its seasons separately to avoid
    retaining four complete constraint maps that will never be displayed.
    The seasons are their one shared reading (``growing_season_temperatures``).
    Fields are watered as
    ``irrigation_credit`` says. ``if_warm`` adds what the seasons would score
    were they warm enough, and ``if_watered`` what they would score were
    every field watered (``growing_season_scores``): with ``best_only``, the
    best of them as ``best_if_warm`` and ``best_if_watered``. ``plane``
    (measurements.plane_of) measures on a continent's or a region's frame:
    the slope between ground a world cell apart, distances on its plane
    (joined with ``beyond``, plane_beyond, past its edge). ``measured``
    gives any of ``slope``, ``surface_access`` and ``irrigated`` measured
    already (a sharpened window reads them off its own ground and the
    world's, world/sharpen_views.py). With ``best_only`` a boolean grid
    ``sites`` selects the cells to score in row-major order.
    """
    if sites is not None and not best_only:
        raise ValueError("site selection requires best_only")
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("agricultural-calendar land field must be two-dimensional")
    shape = land.shape
    measured = dict(measured or {})

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    grid = None
    if not {"slope", "surface_access"} <= set(measured):
        grid = Grid(shape[1], shape[0], float(radius_km)) if plane is None else plane
    if "slope" in measured:
        slope = measured["slope"]
    elif plane is None:
        slope = growing_slope(field("elevation"), grid)
    else:
        from .environment_maps import plane_relief_and_slope
        slope = plane_relief_and_slope(field("elevation"), plane)[1]
    if "surface_access" in measured:
        surface_access = measured["surface_access"]
    else:
        distance_km = _surface_water_distance(fields, shape, grid, beyond)
        surface_access = np.exp(-distance_km / 250.0)
    from .grid_sampling import linear_grid
    precipitation = seasonal_precip_rates(
        np.stack([linear_grid(fields[f"season_{season}_precip_raw"], shape)
                  for season in SEASONS]),
        field("precip_annual"), season_weights)
    common = dict(
        fertility=field("soil_fertility"), depth_m=field("soil_depth_m"),
        drainage=field("soil_drainage"), rockiness=field("soil_rockiness"),
        slope=slope, groundwater_mm=field("groundwater_storage_mm"),
        surface_access=surface_access,
        too_cold=too_cold_to_farm_cells(field("temp_warmest"), field("biome_id")),
        irrigated=(measured["irrigated"] if "irrigated" in measured
                   else irrigation_credit(fields, radius_km=radius_km, plane=plane)))
    temperatures = growing_season_temperatures(fields, shape)
    if best_only:
        # Surface water and irrigation can cross the edit boundary. Sample
        # *after* measuring those on the globe, before evaluating the four
        # seasons and both counterfactuals (all pointwise).
        if sites is not None:
            cells = np.nonzero(sites)
            common = {key: value[cells] for key, value in common.items()}
            temperatures = [plane_values[cells] for plane_values in temperatures]
            precipitation = precipitation[(slice(None), *cells)]
            shape = cells[0].shape
        best = np.zeros(shape)
        extra = {name: np.zeros(shape) for name, wanted in
                 (("if_warm", if_warm), ("if_watered", if_watered)) if wanted}
        peak = np.maximum.reduce(temperatures)
        for index, season in enumerate(SEASONS):
            scores = growing_season_scores(
                temperatures=temperatures[index][None, ...],
                precipitation=precipitation[index:index+1], season_peak=peak,
                if_warm=if_warm, if_watered=if_watered, **common)
            np.maximum(best, scores['scores'][0], out=best)
            for name, values in extra.items():
                np.maximum(values, scores[f'scores_{name}'][0], out=values)
            del scores
        return {'best': best, **{f'best_{name}': values for name, values in extra.items()}}
    grown = growing_season_scores(temperatures=np.stack(temperatures),
                                  precipitation=precipitation, if_warm=if_warm,
                                  if_watered=if_watered, **common)
    grown["irrigation_credit"] = common["irrigated"]
    return grown


def seasons_farming_limits(fields: Mapping[str, np.ndarray], *,
                           radius_km: float = 6371.0,
                           season_weights: np.ndarray | None = None,
                           plane=None, sites=None, irrigated=None) -> dict[str, np.ndarray]:
    """``seasons_too_cold`` and ``seasons_too_dry`` over a whole grid of
    ``GROWING_FIELDS``, as ``too_cold`` and ``too_dry``: the calendar's own
    reading, one season at a time (``growing_conditions``). A cell can be
    both (its wet seasons cold, its warm one dry and unwatered); a settlement
    reads the cold first. ``plane``: measured on it, as ``growing_conditions``
    measures (a flat world's sheet, world/planar_grid.py). With a boolean
    sites mask only selected cells are scored, all others return False."""
    measured = None if irrigated is None else {"irrigated": irrigated}
    grown = growing_conditions(fields, radius_km=radius_km, season_weights=season_weights,
                               best_only=True, if_warm=True, if_watered=True, plane=plane,
                               sites=sites, measured=measured)
    best = grown['best'][None, ...]
    limits = {"too_cold": seasons_too_cold(best, grown['best_if_warm'][None, ...]),
              "too_dry": seasons_too_dry(best, grown['best_if_watered'][None, ...])}
    if sites is not None:
        for name, values in limits.items():
            result = np.zeros_like(sites, dtype=bool)
            result[sites] = values
            limits[name] = result
    return limits


def seasons_too_cold_cells(fields: Mapping[str, np.ndarray], *,
                           radius_km: float = 6371.0,
                           season_weights: np.ndarray | None = None) -> np.ndarray:
    """``seasons_too_cold`` over a whole grid of ``GROWING_FIELDS``
    (``seasons_farming_limits``)."""
    return seasons_farming_limits(fields, radius_km=radius_km,
                                  season_weights=season_weights)["too_cold"]


def agricultural_calendar_fields(
        fields: Mapping[str, np.ndarray], *,
        radius_km: float = 6371.0,
        season_weights: np.ndarray | None = None,
        plane=None, beyond=None, measured=None) -> dict[str, np.ndarray]:
    """Return four growing-condition samples and best-window constraints
    (on a frame's ``plane`` as ``growing_conditions`` measures there, with
    what is ``measured`` already)."""
    growing = growing_conditions(fields, radius_km=radius_km, season_weights=season_weights,
                                 plane=plane, beyond=beyond, measured=measured)
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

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
        # What waters the fields: 1 a reliable river, fresh lake, oasis or
        # spring, 0.5 a flooding river (irrigation_credit).
        "irrigation_availability": land_only(growing["irrigation_credit"]),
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


def _asset_mask(world_dir: str | None, shape: tuple[int, int], plane=None) -> np.ndarray:
    """Rasterize durable settlements, routes, and author landmarks: on the
    world's grid, or through a frame's plane (measurements.Plane) by their
    latitude and longitude."""
    mask = np.zeros(shape, dtype=bool)
    if not world_dir:
        return mask
    if plane is not None:
        return _plane_asset_mask(world_dir, plane)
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

    from .transport_facts import saved_transport_features
    for feature in saved_transport_features(world_dir):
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


def _asset_points(world_dir: str):
    """The places and road lines _asset_mask marks, in latitude and
    longitude: (points, lines)."""
    points = []
    summary = _read_json(os.path.join(world_dir, "world_summary.json"), {})
    for group in ("cradles", "secondary_centres", "towns"):
        for place in summary.get(group) or []:
            if isinstance(place, Mapping):
                points.append(place)
    overrides = _read_json(os.path.join(world_dir, "overrides.json"), {})
    points += [place for place in overrides.get("custom_pois") or []
               if isinstance(place, Mapping) and place.get("enabled", True)]
    lines = []
    from .transport_facts import saved_transport_features
    for feature in saved_transport_features(world_dir):
        geometry = feature.get("geometry") or {}
        feature_type = str((feature.get("properties") or {}).get("type") or "").lower()
        if "road" not in feature_type and "highway" not in feature_type:
            continue
        coordinates = geometry.get("coordinates") or []
        lines += [coordinates] if geometry.get("type") == "LineString" else (
            coordinates if geometry.get("type") == "MultiLineString" else [])
    return points, lines


def _plane_asset_mask(world_dir: str, plane) -> np.ndarray:
    """_asset_mask on a frame's plane: each place in the cell holding its
    latitude and longitude (a place saved by world cell only, that cell's
    centre), each road traced cell by cell between its points."""
    from .measurements import plane_cells
    frame = plane.frame
    height, width = frame.h, frame.w
    world_rows, world_cols = plane.world_shape
    mask = np.zeros((height, width), dtype=bool)

    def mark(rows, cols):
        rows = np.asarray(rows, dtype=float)
        cols = np.asarray(cols, dtype=float)
        keep = np.isfinite(rows) & np.isfinite(cols)
        r = np.floor(rows[keep]).astype(np.int64)
        c = np.floor(cols[keep]).astype(np.int64)
        inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
        mask[r[inside], c[inside]] = True

    points, lines = _asset_points(world_dir)
    lat, lon = [], []
    for place in points:
        try:
            if place.get("lat") is not None and place.get("lon") is not None:
                lat.append(float(place["lat"]))
                lon.append(float(place["lon"]))
            elif place.get("row") is not None and place.get("col") is not None:
                lat.append(90.0 - (int(place["row"]) + 0.5) * 180.0 / world_rows)
                lon.append(-180.0 + ((int(place["col"]) % world_cols) + 0.5) * 360.0 / world_cols)
        except (TypeError, ValueError):
            continue
    if lat:
        mark(*plane_cells(plane, lat, lon))
    for line in lines:
        try:
            ll = np.asarray([(float(p[1]), float(p[0])) for p in line], dtype=float)
        except (IndexError, TypeError, ValueError):
            continue
        if len(ll) < 2:
            continue
        rows, cols = plane_cells(plane, ll[:, 0], ll[:, 1])
        for r0, c0, r1, c1 in zip(rows[:-1], cols[:-1], rows[1:], cols[1:]):
            if not np.isfinite(r0 + c0 + r1 + c1):
                continue
            steps = int(max(abs(r1 - r0), abs(c1 - c0), 1)) + 1
            t = np.linspace(0.0, 1.0, steps + 1)
            mark(r0 + (r1 - r0) * t, c0 + (c1 - c0) * t)
    return mask


def floodplain_exposure_fields(
        fields: Mapping[str, np.ndarray], *, world_dir: str | None = None,
        radius_km: float = 6371.0, plane=None, beyond=None) -> dict[str, np.ndarray]:
    """Compose solver-scale flood signals with durable story-asset proximity.

    ``plane`` (measurements.plane_of) measures on a continent's or a
    region's frame: distances on its plane (``beyond``, ``plane_beyond``,
    for what lies past its edge), local relief between ground a world cell
    apart, the assets placed by latitude and longitude."""
    land = np.asarray(fields["land"], dtype=bool)
    if land.ndim != 2 or min(land.shape) < 1:
        raise ValueError("floodplain-exposure land field must be two-dimensional")
    shape = land.shape

    def field(name: str) -> np.ndarray:
        return _resize(np.asarray(fields[name]), shape)

    grid = plane or Grid(shape[1], shape[0], float(radius_km))
    floodplain_width = np.maximum(field("floodplain_width_km"), 0.0)
    peak_discharge = np.maximum(field("discharge_peak_m3s"), 0.0)
    stream_order = np.maximum(field("stream_order"), 0.0)
    elevation = field("elevation")
    if plane is None:
        neighbors = grid.neighbors8(elevation)
        local_relief = np.maximum(
            neighbors.max(axis=0), elevation) - np.minimum(
                neighbors.min(axis=0), elevation)
    else:
        # The world's rule reads its neighbouring cells: ground a world
        # cell apart, each the mean of a world cell's worth of frame cells.
        from .measurements import span_neighbours
        near = span_neighbours(elevation, plane.span)
        local_relief = np.maximum.reduce(near) - np.minimum.reduce(near)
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

    surface_distance = _surface_water_distance(fields, shape, grid, beyond)
    water_adjacency = np.exp(-surface_distance / 100.0)
    asset_mask = _asset_mask(world_dir, shape, plane)
    beyond_assets = (beyond or {}).get("assets")
    if asset_mask.any() or beyond_assets is not None:
        asset_distance = _distance_km(grid, asset_mask, beyond_assets)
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
    """Return saved sailing candidates; coast metadata is not shore access."""
    if not world_dir:
        return []
    try:
        from world.travel_inputs import travel_places
        # The marine catchment's origins stay the 90 most suitable towns
        # (and every capital and centre); Travel's pickers list them all.
        places = travel_places(world_dir, town_limit=90).get("places") or []
    except (FileNotFoundError, TypeError, ValueError):
        return []
    return [dict(place) for place in places
            if "ship" in (place.get("modes") or [])]


def reachable_maritime_ports(world_dir: str, fields=None) -> list[dict]:
    """Offer only ports with a quay reachable on the saved native ground.

    Older summaries mark ports by geometric coast distance, which can be
    shorter than a passable ground approach. Keep their authored records,
    but do not offer those candidates as origins for a marine catchment.
    Passing the already-open archive avoids another terrain read in controls.
    """
    if fields is None:
        from .field_source import WorldFieldSource
        return reachable_maritime_ports(
            world_dir, WorldFieldSource(world_dir).fields(("land", "lake")))
    ports = maritime_ports(world_dir)
    if not ports:
        return []
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros_like(land)), dtype=bool)
    if land.ndim != 2 or lake.shape != land.shape:
        raise ValueError("Lake and land masks must share their native grid")
    config = _read_json(os.path.join(world_dir, "world_config.json"), {})
    accesses = marine_access(
        land, lake, ports, float(config.get("radius_km") or 6371.0),
        float(config.get("port_max_coast_km", 160.0)))
    return [port for port in ports if accesses[str(port["id"])]]


def _shift_neighbour(values: np.ndarray, dy: int, dx: int,
                     fill: float = 0.0) -> np.ndarray:
    """At each cell, read a neighbour while wrapping longitude, not latitude."""
    shifted = np.roll(np.asarray(values), shift=(-dy, -dx), axis=(0, 1))
    if dy > 0:
        shifted[-dy:, :] = fill
    elif dy < 0:
        shifted[:-dy, :] = fill
    return shifted


def _shore_neighbour_max(values: np.ndarray, fill: float = 0.0) -> np.ndarray:
    return np.maximum.reduce([
        _shift_neighbour(values, dy, dx, fill)
        for dy, dx in ((-1,0),(1,0),(0,-1),(0,1))
    ])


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

    lake = np.asarray(fields.get("lake",np.zeros(shape,bool)),dtype=bool)
    if lake.shape != shape:
        raise ValueError("Lake and land masks must share their native grid")
    planning_land = land & ~lake
    passable = ~land & ~lake
    elevation = field("elevation")
    current_u = field("current_u")
    current_v = field("current_v")
    if season == "annual":
        wind_u = field("wind_u")
        wind_v = field("wind_v")
        temperature = field("temp_annual")
    else:
        wind_u = field(f"season_{season}_wind_u")
        wind_v = field(f"season_{season}_wind_v")
        temperature = field(f"season_{season}_temperature")
    annual_ice = np.clip(field("ice_fraction"), 0.0, 1.0)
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
    resource = np.clip(field("resource_prospectivity"), 0.0, 1.0)
    suitability = np.clip(field("suitability"), 0.0, 1.0)
    land_opportunity = np.where(
        planning_land, 0.65 * resource + 0.35 * suitability, 0.0)
    coast = passable & (_shore_neighbour_max(planning_land.astype(float)) > 0.5)
    coast_opportunity = np.where(
        passable, _shore_neighbour_max(land_opportunity), 0.0)
    port_seeds = np.zeros(planning_shape, dtype=float)
    config = _read_json(os.path.join(world_dir,"world_config.json"),{}) if world_dir else {}
    accesses = marine_access(land,lake,ports,float(radius_km),float(config.get("port_max_coast_km",160.)))
    origin_access = accesses[str(origin_id)]
    if not origin_access:
        raise ValueError("No marine shore is reachable from the selected port")
    for port in ports:
        row,col = int(port["row"]),int(port["col"])
        local = max(
            float(resource[min(row, resource.shape[0] - 1),
                           min(col, resource.shape[1] - 1)]),
            float(suitability[min(row, suitability.shape[0] - 1),
                              min(col, suitability.shape[1] - 1)]),
        )
        score = 0.65 * tier_weight.get(str(port.get("tier")), 0.35) + 0.35 * local
        for _distance,path in accesses[str(port["id"])].values():
            cell = path[-1]
            port_seeds[cell] = max(port_seeds[cell], score)

    port_connection = spread_proxy(port_seeds,passable,radius_km,decay_km=350.)
    coastal_connection = np.maximum(
        port_connection,
        np.where(coast, 0.35 + 0.65 * shelf_access, 0.0),
    )
    destination_opportunity = np.maximum(
        port_seeds, 0.55 * coast_opportunity)
    destination_opportunity = spread_proxy(destination_opportunity,passable,radius_km,decay_km=350.)

    route_cost_km, wind_assistance, current_assistance = _sailing_cost_surface(
        passable, cell_cost, wind_u, wind_v, current_u, current_v,
        [path[-1] for _distance,path in origin_access.values()], direction, float(radius_km))
    sailing_days = route_cost_km / 175.0
    reachable = np.isfinite(sailing_days)
    accessibility = np.where(
        reachable, np.exp(-np.minimum(sailing_days, 180.0) / 18.0), 0.0)
    reachable_opportunity = np.clip(
        accessibility * destination_opportunity, 0.0, 1.0)
    catchment = np.clip(
        accessibility * (0.35 + 0.65 * destination_opportunity), 0.0, 1.0)

    def ocean_only(values: np.ndarray, *, unreachable_nan: bool = True):
        source = np.asarray(values, dtype=float)
        mask = passable.copy()
        if unreachable_nan:
            mask &= reachable
        return np.where(mask, source.astype(np.float32), np.nan)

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

    from .transport_facts import saved_transport_features
    for feature in saved_transport_features(world_dir):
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
    lake = np.asarray(fields.get("lake",np.zeros(shape,bool)),dtype=bool)
    if lake.shape != shape:
        raise ValueError("Lake and land masks must share their native grid")
    ground = land & ~lake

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
    for dy, dx in ((-1,0),(1,0),(0,-1),(0,1)):
        other_realm = _shift_neighbour(realm, dy, dx, -999)
        crossing = (ground & _shift_neighbour(ground,dy,dx,False) & (realm >= 0) & (other_realm >= 0)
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
    if ports.any():
        config = _read_json(os.path.join(world_dir,"world_config.json"),{})
        ports[:] = False
        places = maritime_ports(world_dir)
        access = marine_access(land,lake,places,float(radius_km),float(config.get("port_max_coast_km",160.)))
        for place in places:
            if access[str(place['id'])]:
                ports[int(place['row']),int(place['col'])] = True
    network = (roads | ports) & ground
    if network.any():
        road_distance, _road_seed = jump_flood_distance(
            grid, roads & ground) if (roads & ground).any() else (
                np.full(shape, np.pi * float(radius_km)), None)
        port_distance, _port_seed = jump_flood_distance(
            grid, ports & ground) if (ports & ground).any() else (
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

    complementarity = spread_proxy(complementarity,ground,radius_km,decay_km=400.)
    dependency = spread_proxy(dependency,ground,radius_km,decay_km=400.)

    planning_cost = 1.0 + 3.5 * physical_barrier
    planning_cost = np.where(roads & ground, planning_cost * 0.55,
                             planning_cost)
    days = _multi_source_land_days(
        ground, planning_cost, network, float(radius_km))
    reachable = np.isfinite(days)
    access_days = np.where(reachable,days,np.nan)
    access_index = np.where(reachable,np.exp(-np.minimum(days,180.)/12.),0.)
    connectivity = np.where(reachable,connectivity,0.)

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
        return np.where(ground, np.asarray(values, dtype=np.float32), np.nan)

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
        direction: str = "outbound", plane=None) -> dict[str, np.ndarray]:
    """One derived map's fields; ``plane`` (measurements.plane_of) computes
    water security, floodplain exposure or the agricultural calendar on a
    continent's or a region's frame."""
    if plane is not None and view_id not in ("water_security", "floodplain_exposure",
                                             "agricultural_calendar"):
        raise ValueError(f"{view_id} is measured on the world's grid only")
    beyond = plane_beyond(world_dir, plane, radius_km) if plane is not None else None
    if view_id == "water_security":
        return water_security_fields(fields, radius_km=radius_km, plane=plane, beyond=beyond)
    if view_id == "moisture_provenance":
        return moisture_provenance_fields(fields)
    if view_id == "ridge_systems":
        from .ridge_skeleton import ridge_systems_fields
        return ridge_systems_fields(fields)
    if view_id == "agricultural_calendar":
        return agricultural_calendar_fields(
            fields, radius_km=radius_km,
            season_weights=season_weights_for(world_dir), plane=plane, beyond=beyond)
    if view_id == "floodplain_exposure":
        return floodplain_exposure_fields(
            fields, world_dir=world_dir, radius_km=radius_km, plane=plane, beyond=beyond)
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
