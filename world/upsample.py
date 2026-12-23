"""Render saved worlds at higher pixel density with explicit drawing contracts.

Scientific scalars use convex interpolation normalized through known samples;
categories and native domain masks keep their saved footprint. Classifiers run
on native evidence before enlargement. Relief artwork may use bicubic heights
and smoothed mask boundaries for appearance, without redefining scientific land,
water or class membership. Neither path adds simulation resolution or evidence.
"""

from __future__ import annotations

from io import BytesIO
import json
import os
import re
import tempfile
import threading
import time
from numbers import Integral
from types import MappingProxyType, SimpleNamespace

import numpy as np
from PIL import Image

from .hazard_maps import REQUIRED_FIELDS as _HAZARD_FIELDS, MONSOON_RECIPE_VERSION
from .grid_for import grid_for
from .sphere import Grid
from .environment_maps import SCALED_VIEWS as ENVIRONMENT_VIEWS
from .natural_colour import (
    REQUIRED_FIELDS as NATURAL_COLOUR_FIELDS,
    OPTIONAL_FIELDS as NATURAL_COLOUR_OPTIONAL_FIELDS,
)
from .ui_text import Text
from .windows_safe import replace_file


# Dashboard density is an absolute multiple of the saved simulation grid. A
# larger value is never relative to the currently displayed file. Enlarging
# beyond 4x stops buying visible detail and starts costing real memory: a 4x
# relief sheet is 5760x2880 for a 1440x720 world before the river overlay's own
# supersampling multiplies it again.
SUPPORTED_SCALES = (1, 2, 3, 4)
MAX_SCALE = SUPPORTED_SCALES[-1]
RESOLUTION_CONTRACT_SCHEMA_VERSION = 1
SCALED_RENDER_CACHE_SCHEMA_VERSION = 3
#: 28: no saved-field picture draws the 30 degree graticule any more (the
#: Grid button over the map is the only grid), and the rivers follow the
#: presentation's switch.
#: 29: the map browser's relief shading and its river courses use the
#: planet's saved radius, not Earth's.
#: 30: the coast is drawn where the land-signed heights cross the datum
#: (``upsample_coast``), not along the cells' edges.
#: 31: the rivers drawn follow the sheet's scale, end at its coast square on
#: and bend through their diagonal steps (world/river_display.py).
#: 32: a river system is drawn only if its whole basin suits the scale.
#: 33: never fewer than the six largest river systems.
#: 34: a river is drawn across a lake the sheet hides along the lake and the
#: ground below its outlet, not over the hills beside it.
#: 35: meanders as long as the river is wide, never finer than a sheet shows.
#: 36: a river through a hidden lake runs on to the lake drawn below it, and a
#: long hidden lake is crossed (up to 64 cells).
#: 37: lakes, salt pans and inland seas' shores are traced between cell
#: centres from the level their water stands at (``upsample_water``), not
#: drawn as blocks of cells.
#: 38: the channel class maps (stream order, river regimes) draw their classes
#: along the rivers' courses, and every class map traces its lakes.
#: 39: the hydrography class maps (stream order, river regimes, upstream
#: catchment) trace their coast from the heights as the relief sheets do.
SCALED_RENDER_VERSION = 39
#: Within this many metres of the level water stands at, a shore cell's
#: height moves the drawn shore off the line half way between its centre
#: and its neighbour's (:func:`level_sign`): toward a lake's centre where
#: its edge cell is shallow, out across the bank where the bank is low. A
#: cell deeper, or higher, than this reads as wholly water, or wholly
#: ground, and between two such cells the shore runs half way.
SHORE_LEVEL_SPAN_M = 25.0
#: The least share of the sign a cell keeps on its own side
#: (:func:`level_sign`): water barely deep, and ground at the level or
#: below it (a lake's outlet, a hollow held at the datum beside an inland
#: sea), move the shore about a quarter of a cell past the cells' edge.
#: Lower, the shore ran along a low bank's cell centres, a staircase again.
SHORE_LEVEL_FLOOR = 0.5
#: The least sign every cell keeps on its own side once smoothed
#: (:func:`shore_sign`), so it stays on its side of the drawn shore.
SHORE_SIGN_MARGIN = 0.05
#: Cells round an inland sea whose shore :func:`upsample_coast` traces from
#: the sea's level as a lake's is; further out the land-signed heights.
INLAND_SEA_REACH_CELLS = 2
#: The level sign is smoothed over this many cells (a Gaussian's sigma)
#: before it is resampled, as the World map's shores are
#: (world/map_tiles.py ``SIGN_SMOOTHING_CELLS``): resampled alone, a shore
#: stepping two cells along for each cell across still followed its cells'
#: edges for half its length.
SHORE_SMOOTHING_CELLS = 0.7
#: A body of water is drawn no smaller than the first share of its cells'
#: area, and no larger than the second (``upsample_water``): a one-cell
#: lake with a shallow edge or steep banks is not a speck, nor one with low
#: banks a flood. Its shore is moved all round to the nearest of the two
#: lines, at most :data:`SHORE_AREA_SHIFT` of the sign.
SHORE_AREA_RANGE = (0.75, 1.25)
SHORE_AREA_SHIFT = 0.5
SCALED_CACHE_MAX_BYTES = 512 * 1024 * 1024
SCALED_CACHE_MIN_EVICTION_AGE_SECONDS = 60

# The saved files a geosite view's named sites are read from beside the
# fields (world/geosite_specs.py FINGERPRINT_FILES): names, features, the
# river graph that names a drowned valley for the river that cut it, and
# the saved edits whose Sculptor stamps are the author's own sites.
GEOSITE_DEPENDENCIES = ("world_brief.json", "lexicon.json", "world_features.geojson",
                        "hydrology_graph.json", "overrides.json")

# One registry owns every dashboard view that may be rebuilt from numerical
# fields.  Static captioned sheets are deliberately absent: scaling those PNGs
# would only enlarge their labels and margins.  Dynamic views are painted from
# the archive at the requested density instead.
SCALED_VIEW_REGISTRY = MappingProxyType({
    'tectonics': {'output':'__dynamic_tectonics.png','renderer':'dynamic',
        'required_fields':('elevation','land','plate_id'),'primary_field':'plate_id',
        # 2: plates recoloured for colour-blind readers (render.PLATE_COLOURS).
        'dynamic_filter':True,'recipe_version':2,
        'optional_fields':('boundary_type','plate_velocity_east','plate_velocity_north'),
        # The key names a plate map's regions as the author did.
        'cache_dependencies':('tectonic_intent.json',)},
    **ENVIRONMENT_VIEWS,
    "natural_colour": {
        "output": "__dynamic_natural_colour.png", "renderer": "dynamic",
        "required_fields": NATURAL_COLOUR_FIELDS,
        "optional_fields": NATURAL_COLOUR_OPTIONAL_FIELDS,
        "dynamic_filter": True, "dynamic_mode": "natural",
        "computed": "natural_colour", "recipe_version": 2,
    },
    "landmark_sites": {
        "output": "__scaled_landmark_sites.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"), "primary_field": "landmark_ground",
        "dynamic_filter": True, "computed": "landmark_sites", "recipe_version": 3,
        "cache_dependencies": GEOSITE_DEPENDENCIES,
    },
    # The subterranean layer read from the surface (world/underworld.py),
    # drawn in its own dark style by world/underworld_maps.py.
    "underworld": {
        "output": "__scaled_underworld.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"), "primary_field": "underworld_biome",
        "dynamic_filter": True, "computed": "underworld", "recipe_version": 1,
        "cache_dependencies": GEOSITE_DEPENDENCIES + ("aquifers.json", "transport_source.json",
                                                       "underworld_edits.json"),
    },
    "relief": {
        "output": "01_relief.png", "renderer": "relief",
        "required_fields": ("elevation", "land"),
        # 1: the sea that never thaws is drawn as ice when zoomed in, too.
        # 2: its edge follows the ocean, with a drift-ice margin (SI2).
        "recipe_version": 2,
        "cache_dependencies": ("hydrology_graph.json",),
    },
    "sea_level_scenario": {
        "output": "__dynamic_sea_level_scenario.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"),
        "primary_field": "sea_level_surface_state", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "sea_level_scenario",
        "recipe_version": 1,
        "variants": (
            {
                "key": "scenario_coastline", "label": "Scenario coastline",
                "field": "sea_level_surface_state", "unit": "surface class",
                "scalar": {
                    "colors": ("#16334f", "#b9a66d", "#55c7a5", "#e26b5f"),
                    "vmin": 0.0, "vmax": 3.0,
                },
                "gradient": ("#16334f", "#b9a66d", "#55c7a5", "#e26b5f"),
                # Drawn as classes, so its key and reading name them.
                "classes": (
                    {"value": 0, "label": "Sea", "color": "#16334f"},
                    {"value": 1, "label": "Land in both", "color": "#b9a66d"},
                    {"value": 2, "label": "Newly exposed land", "color": "#55c7a5"},
                    {"value": 3, "label": "Newly flooded land", "color": "#e26b5f"},
                ),
            },
            {
                "key": "coastline_change", "label": "Exposed / submerged",
                "field": "sea_level_change_class", "unit": "change class",
                "scalar": {
                    "colors": ("#e26b5f", "#d8d1c3", "#55c7a5"),
                    "vmin": -1.0, "vmax": 1.0,
                },
                "gradient": ("#e26b5f", "#d8d1c3", "#55c7a5"),
                "classes": (
                    {"value": -1, "label": "Flooded", "color": "#e26b5f"},
                    {"value": 0, "label": "Unchanged", "color": "#d8d1c3"},
                    {"value": 1, "label": "Exposed", "color": "#55c7a5"},
                ),
            },
            {
                "key": "relative_elevation",
                "label": "Elevation relative to scenario sea level",
                "field": "sea_level_relative_elevation_m", "unit": "m",
                "scalar": {
                    "cmap": "terrain", "vmin": -1000.0, "vmax": 1000.0,
                },
                "gradient": ("#2c7bb6", "#abd9e9", "#f6e8c3", "#8c6d31"),
            },
        ),
    },
    "biomes": {
        "output": "02_biomes.png", "renderer": "biomes",
        "required_fields": ("elevation", "land", "biome_id"),
        "primary_field": "biome_id", "dynamic_filter": True,
        # 1: near-twin swatches (dunes, swamp, mangrove, prairies) told apart.
        # 2: the sea that never thaws is drawn as ice on screen and zoomed in.
        # 3: its edge follows the ocean, with a drift-ice margin (SI2).
        "recipe_version": 3,
        "cache_dependencies": ("hydrology_graph.json",),
    },
    "crust_history": {
        "output": "__scaled_crust_history.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "surface_crust_age_myr",
            "igneous_province_intensity"),
        "primary_field": "surface_crust_age_myr", "dynamic_filter": True,
        "dynamic_mode": "variants",
        "variants": (
            {
                "key": "crust_age", "label": "Surface-parent crust age",
                "field": "surface_crust_age_myr", "unit": "million years",
                "scalar": {"cmap": "viridis", "vmin": 0.0, "vmax": 4000.0,
                           "mask_ocean": True},
                "gradient": ("#440154", "#21918c", "#fde725"),
            },
            {
                "key": "igneous_provinces",
                "label": "Flood-basalt intensity",
                "field": "igneous_province_intensity",
                "unit": "relative index",
                "scalar": {
                    "cmap": "magma", "vmin": 0.0, "vmax": 2.0,
                    "blend_start": 0.02, "blend_full": 0.45,
                },
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
        ),
    },
    "soils": {
        "output": "__scaled_soils.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "soil_id"),
        "primary_field": "soil_id", "dynamic_filter": True,
    },
    "soil_properties": {
        "output": "__scaled_soil_properties.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "soil_fertility", "soil_depth_m",
            "soil_drainage", "soil_rockiness", "soil_organic_carbon"),
        "primary_field": "soil_fertility", "dynamic_filter": True,
        "dynamic_mode": "variants",
        "variants": (
            {
                "key": "fertility", "label": "Fertility",
                "field": "soil_fertility", "unit": "relative index",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffcc", "#78c679", "#006837"),
            },
            {
                "key": "depth", "label": "Profile depth",
                "field": "soil_depth_m", "unit": "metres",
                "scalar": {"cmap": "YlOrBr", "vmin": 0.0, "vmax": 4.0,
                           "mask_ocean": True},
                "gradient": ("#ffffd4", "#fe9929", "#8c2d04"),
            },
            {
                "key": "drainage", "label": "Free drainage",
                "field": "soil_drainage", "unit": "relative index",
                "scalar": {"cmap": "BrBG", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#8c510a", "#f5f5f5", "#01665e"),
            },
            {
                "key": "rockiness", "label": "Rockiness",
                "field": "soil_rockiness", "unit": "relative index",
                "scalar": {"cmap": "copper", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#160b07", "#b36f45", "#ffc77f"),
            },
            {
                "key": "organic_carbon", "label": "Organic carbon",
                "field": "soil_organic_carbon", "unit": "relative index",
                "scalar": {"cmap": "Greens", "vmin": 0.0, "vmax": 0.8,
                           "mask_ocean": True},
                "gradient": ("#f7fcf5", "#74c476", "#00441b"),
            },
        ),
    },
    "bedrock": {
        "output": "__scaled_bedrock.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "bedrock_id"),
        "primary_field": "bedrock_id", "dynamic_filter": True,
    },
    "geological_survey": {
        "output": "__scaled_geological_survey.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "bedrock_id"),
        "primary_field": "bedrock_id", "dynamic_filter": True,
        # 2: units and traces recoloured for colour-blind readers.
        "recipe_version": 2,
    },
    "rock_types": {
        "output": "__scaled_rock_types.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "bedrock_id"),
        "primary_field": "lithology_id", "computed": "lithology",
        "optional_fields": ("lithology_id", "rock_family_id", "surface_cover_id", "present_ice_cover", "continental_crust", "boundary_type", "soil_id", "biome_id", "ice_fraction", "glacial_deposition_m", "geologic_crust_age_myr", "salt_pan", "resource_evaporites"),
        "dynamic_filter": True, "recipe_version": 1,
        "cache_dependencies": ("rock_overrides.json",),
    },
    "rock_families": {
        "output": "__scaled_rock_families.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "bedrock_id"),
        "primary_field": "rock_family_id", "computed": "lithology",
        "optional_fields": ("lithology_id", "rock_family_id", "surface_cover_id", "present_ice_cover", "continental_crust", "boundary_type", "soil_id", "biome_id", "ice_fraction", "glacial_deposition_m", "geologic_crust_age_myr", "salt_pan", "resource_evaporites"),
        "dynamic_filter": True, "recipe_version": 2,
        "cache_dependencies": ("rock_overrides.json",),
    },
    "resources": {
        "output": "__scaled_resources.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"),
        "field_prefix": "resource_", "dynamic_filter": True,
        # 1: four families recoloured for colour-blind readers.
        "recipe_version": 1,
    },
    "natural_regions": {
        "output": "__scaled_natural_regions.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "physiographic_region"),
        "required_files": ("physiography.json",),
        "primary_field": "physiographic_region", "dynamic_filter": True,
    },
    "domestication": {
        "output": "__scaled_domestication.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "farming_potential", "farming_origin",
            "wild_crop_count"),
        "required_files": ("domestication.json",),
        "primary_field": "farming_potential", "dynamic_filter": True,
    },
    "groundwater": {
        "output": "__scaled_groundwater.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "aquifer_id", "depth_to_water_m",
            "aquifer_thickness_m"),
        "required_files": ("aquifers.json",),
        "primary_field": "aquifer_id", "dynamic_filter": True,
    },
    "water_security": {
        "output": "__scaled_water_security.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "aridity", "runoff_annual_mm",
            "groundwater_storage_mm", "suitability", "is_river", "lake",
            "season_midwinter_precip_raw", "season_spring_precip_raw",
            "season_midsummer_precip_raw", "season_autumn_precip_raw"),
        "primary_field": "water_security_index", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "water_security",
        "recipe_version": 3,
        "variants": (
            {
                "key": "security", "label": "Comparative water security",
                "field": "water_security_index", "unit": "authoring index",
                "scalar": {"cmap": "YlGnBu", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffd9", "#41b6c4", "#081d58"),
            },
            {
                "key": "drought_exposure", "label": "Drought exposure",
                "field": "drought_exposure_index", "unit": "authoring index",
                "scalar": {"cmap": "YlOrRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffcc", "#fd8d3c", "#800026"),
            },
            {
                "key": "dry_runoff", "label": "Dry-season runoff proxy",
                "field": "dry_season_runoff_proxy_mm", "unit": "mm/year proxy",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 1200.0,
                           "mask_ocean": True},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
            {
                "key": "surface_access", "label": "Distance to river or lake",
                "field": "surface_water_distance_km", "unit": "km",
                "scalar": {"cmap": "cividis", "vmin": 0.0, "vmax": 1000.0,
                           "mask_ocean": True},
                "gradient": ("#00224e", "#7d7c78", "#fee838"),
            },
            {
                "key": "groundwater", "label": "Shallow groundwater storage",
                "field": "groundwater_storage_mm", "unit": "mm",
                "scalar": {"cmap": "PuBu", "vmin": 0.0, "vmax": 2500.0,
                           "mask_ocean": True},
                "gradient": ("#fff7fb", "#74a9cf", "#023858"),
            },
            {
                "key": "seasonality", "label": "Dry-season reliability",
                "field": "seasonal_reliability", "unit": "minimum / mean",
                "scalar": {"cmap": "viridis", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#440154", "#21918c", "#fde725"),
            },
            {
                "key": "aridity", "label": "Annual moisture adequacy",
                "field": "aridity_ratio", "unit": "x dry threshold",
                "scalar": {"cmap": "BrBG", "vmin": 0.0, "vmax": 2.0,
                           "mask_ocean": True},
                "gradient": ("#8c510a", "#f5f5f5", "#01665e"),
            },
            {
                "key": "settlement_pressure",
                "label": "Settlement-attraction pressure proxy",
                "field": "settlement_attraction", "unit": "saved suitability index",
                "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
        ),
    },
    "agricultural_calendar": {
        "output": "__scaled_agricultural_calendar.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "groundwater_storage_mm", "is_river", "lake",
            "soil_fertility", "soil_depth_m", "soil_drainage",
            "soil_rockiness", "farming_potential", "wild_crop_count",
            "temp_annual", "temp_warmest", "biome_id",
            "season_midwinter_temperature", "season_spring_temperature",
            "season_midsummer_temperature", "season_autumn_temperature",
            "season_midwinter_precip_raw", "season_spring_precip_raw",
            "season_midsummer_precip_raw", "season_autumn_precip_raw",
            "precip_annual"),
        "primary_field": "growing_window_count", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "agricultural_calendar",
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
        # 2: the rainfall samples are rescaled to mm/year by the annual
        # precipitation before they are scored (they are relative units).
        # 3: bounded input/drawing interpolation preserves native missing cells.
        # 4: shared scale-invariant rainfall and periodic sampling at every grid ratio.
        # 5: no window where it is too cold to farm (warmest month, polar biomes).
        # 6: no window in a season below 10 C (the polar line), but the warmest
        #    season of ground where a month reaches it.
        # 7: the seasons at each cell's own height (seasonal_temperature).
        # 8: fields within reach of a reliable river or a fresh lake are
        #    watered in a season short of rain (decision_maps.irrigated_cells).
        # 9: the seasons' one shared reading, the frame with the annual
        #    mean's fine detail (seasonal_temperature.py).
        # 10: a reliable river is a perennial one still carrying 10 m3/s in
        #    its driest season, not a 50,000 km2 catchment
        #    (decision_maps.reliable_water).
        # 11: oases and springs water fields too, flooding rivers half
        #    (decision_maps.irrigation_classes), and the irrigation layer.
        "recipe_version": 11,
        "optional_fields": ("discharge_min_m3s", "channel_regime_id", "lake_regime_id",
                            "aridity", "depth_to_water_m", "aquifer_thickness_m",
                            "salt_pan", "discharge_peak_m3s"),
        "variants": (
            {
                "key": "windows", "label": "Viable growing windows",
                "field": "growing_window_count",
                "unit": "seasonal samples of 4",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 4.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#78c679", "#004529"),
            },
            {
                "key": "midwinter", "label": "Midwinter conditions",
                "field": "growing_midwinter", "unit": "condition index",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#78c679", "#004529"),
            },
            {
                "key": "spring", "label": "Spring conditions",
                "field": "growing_spring", "unit": "condition index",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#78c679", "#004529"),
            },
            {
                "key": "midsummer", "label": "Midsummer conditions",
                "field": "growing_midsummer", "unit": "condition index",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#78c679", "#004529"),
            },
            {
                "key": "autumn", "label": "Autumn conditions",
                "field": "growing_autumn", "unit": "condition index",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#78c679", "#004529"),
            },
            {
                "key": "cold_limit", "label": "Cold constraint at best window",
                "field": "cold_constraint", "unit": "constraint index",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
            {
                "key": "heat_limit", "label": "Heat constraint at best window",
                "field": "heat_constraint", "unit": "constraint index",
                "scalar": {"cmap": "YlOrRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffcc", "#fd8d3c", "#800026"),
            },
            {
                "key": "moisture_limit",
                "label": "Moisture constraint at best window",
                "field": "moisture_constraint", "unit": "constraint index",
                "scalar": {"cmap": "BrBG_r", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#01665e", "#f5f5f5", "#8c510a"),
            },
            {
                "key": "soil_terrain_limit", "label": "Soil & terrain constraint",
                "field": "soil_terrain_constraint", "unit": "constraint index",
                "scalar": {"cmap": "copper_r", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffc77f", "#b36f45", "#160b07"),
            },
            {
                "key": "domestication", "label": "Domestication context",
                "field": "domestication_context", "unit": "context index",
                "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
            {
                "key": "irrigation", "label": "Irrigation",
                "field": "irrigation_availability",
                "unit": "1 river, lake, oasis or spring · 0.5 flood farming",
                "description": "Where fields can be watered when rain falls short: fully within reach of a reliable river, a fresh lake, an oasis or a spring, half on a river that floods in its wet season.",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
        ),
    },
    # One map per species of crop, herd animal, wild animal and plant: where
    # each would thrive from the saved climate, soil, relief and water
    # (world/species_ranges.py). The species is a parameter, not a variant,
    # so forty of them read as one picker rather than forty chips.
    "species_ranges": {
        "output": "__scaled_species_ranges.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
            "precip_annual", "canopy", "soil_fertility", "soil_drainage",
            "is_river", "lake", "biome_id"),
        "optional_fields": ("discharge_min_m3s", "channel_regime_id", "lake_regime_id",
                            "aridity", "depth_to_water_m", "aquifer_thickness_m",
                            "salt_pan", "discharge_peak_m3s"),
        "primary_field": "species_suitability", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "species_ranges",
        # Native ranges keep to their biogeographic realm (biogeography.read_table).
        "cache_dependencies": ("biogeographic_realms.json",),
        # 3: configured planet radius and spherical water proximity.
        # 4: beside the calendar's reliable water (a perennial river still
        #    carrying 10 m3/s in its driest season, or a fresh lake).
        # 6: wheat/barley share the calendar's bounded irrigation availability.
        # 7: ...from oases and springs too, and half from flooding rivers;
        #    the date palm grows at an oasis.
        # 8: suitable cells retain their full range colour at fit.
        # 9: ideal habitat can just thrive in Balanced without its partners.
        "recipe_version": 9,
        "variants": (
            {
                "key": "suitability", "label": "Habitat suitability",
                "field": "species_suitability", "unit": "0 cannot live · 1 thrives",
                # Ground it cannot live on keeps the plain relief, so the range
                # reads as a shape on the world rather than a cream sheet.
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "blend_start": 0.03, "blend_full": 0.15},
                # What the eye sees: the ramp blended over the plain relief
                # (species_ranges.key_rows samples the same blend).
                "gradient": ("#919085", "#d9f0a3", "#77c679", "#228343", "#004529"),
            },
            {
                "key": "difference", "label": "Suitability difference",
                "field": "species_difference", "unit": "first − second (−1 to +1)",
                "description": "Purple favours the second species; green favours the first. Equal suitability is pale. Land and sea cannot be compared.",
                "scalar": {"cmap": "PRGn", "vmin": -1.0, "vmax": 1.0},
                "gradient": ("#40004b", "#f7f7f7", "#00441b"),
            },
            {
                "key": "overlap", "label": "Shared suitability",
                "field": "species_overlap", "unit": "minimum of both (0 to 1)",
                "description": "The weaker of the two habitat envelopes at each cell; not species counts or coexistence evidence.",
                "scalar": {"cmap": "YlGn", "vmin": 0.0, "vmax": 1.0,
                           "blend_start": 0.03, "blend_full": 0.15},
                "gradient": ("#919085", "#d9f0a3", "#77c679", "#228343", "#004529"),
            },
        ),
    },
    "ridge_systems": {
        "output": "__scaled_ridge_systems.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "ridge_evidence", "ridge_skeleton_id"),
        "primary_field": "ridge_evidence", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "ridge_systems",
        "recipe_version": 2,
        "variants": (
            {
                "key": "evidence", "label": "Ridge evidence",
                "field": "ridge_evidence", "unit": "0 to 1",
                "scalar": {"cmap": "YlOrBr", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffe5", "#fe9929", "#662506"),
            },
            {
                "key": "centerlines", "label": "Range centerlines",
                "field": "ridge_centerline", "unit": "presence",
                "scalar": {"cmap": "Greys", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffff", "#7f7f7f", "#000000"),
            },
        ),
    },
    "moisture_provenance": {
        "output": "__scaled_moisture_provenance.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "precip_annual", "precip_ocean_source_mm",
            "precip_recycled_source_mm", "precip_unresolved_source_mm"),
        "primary_field": "moisture_ocean_share", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "moisture_provenance",
        "recipe_version": 2,
        "variants": (
            {
                "key": "ocean", "label": "Ocean-sourced share",
                "field": "moisture_ocean_share", "unit": "share of annual rain",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": False},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
            {
                "key": "recycled", "label": "Recycled land share",
                "field": "moisture_recycled_share",
                "unit": "share of annual rain",
                "scalar": {"cmap": "Greens", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": False},
                "gradient": ("#f7fcf5", "#74c476", "#00441b"),
            },
            {
                "key": "unresolved", "label": "Unresolved share",
                "field": "moisture_unresolved_share",
                "unit": "share of annual rain",
                "scalar": {"cmap": "Purples", "vmin": 0.0, "vmax": 0.5,
                           "mask_ocean": False},
                "gradient": ("#fcfbfd", "#9e9ac8", "#3f007d"),
            },
        ),
    },
    "floodplain_exposure": {
        "output": "__scaled_floodplain_exposure.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "floodplain_width_km",
            "discharge_peak_m3s", "stream_order", "is_river", "lake",
            "runoff_midwinter_mm", "runoff_spring_mm",
            "runoff_midsummer_mm", "runoff_autumn_mm"),
        "primary_field": "floodplain_exposure_index", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "floodplain_exposure",
        "recipe_version": 2,
        "cache_dependencies": (
            "world_summary.json", "world_features.geojson", "transport_source.json", "overrides.json"),
        "variants": (
            {
                "key": "exposure", "label": "Floodplain & story-asset exposure",
                "field": "floodplain_exposure_index", "unit": "authoring index",
                "scalar": {"cmap": "YlOrRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffcc", "#fd8d3c", "#800026"),
            },
            {
                "key": "hazard", "label": "Flood-signal hazard proxy",
                "field": "flood_hazard_proxy", "unit": "authoring index",
                "scalar": {"cmap": "OrRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#fff7ec", "#fc8d59", "#7f0000"),
            },
            {
                "key": "floodplain_width", "label": "Active floodplain width",
                "field": "floodplain_width_km_component", "unit": "km",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 25.0,
                           "mask_ocean": True},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
            {
                "key": "peak_discharge", "label": "Peak channel discharge",
                "field": "peak_discharge_m3s_component", "unit": "m3/s",
                "scalar": {"cmap": "PuBu", "vmin": 0.0, "vmax": 10000.0,
                           "mask_ocean": True},
                "gradient": ("#fff7fb", "#74a9cf", "#023858"),
            },
            {
                "key": "local_relief", "label": "Local relief",
                "field": "local_relief_m", "unit": "m",
                "scalar": {"cmap": "copper", "vmin": 0.0, "vmax": 1000.0,
                           "mask_ocean": True},
                "gradient": ("#160b07", "#b36f45", "#ffc77f"),
            },
            {
                "key": "runoff_seasonality", "label": "Runoff seasonality",
                "field": "runoff_seasonality", "unit": "normalized range",
                "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
            {
                "key": "water_distance", "label": "Distance to river or lake",
                "field": "surface_water_distance_km_flood", "unit": "km",
                "scalar": {"cmap": "cividis", "vmin": 0.0, "vmax": 1000.0,
                           "mask_ocean": True},
                "gradient": ("#00224e", "#7d7c78", "#fee838"),
            },
            {
                "key": "asset_distance",
                "label": "Distance to settlement, road, or author landmark",
                "field": "story_asset_distance_km", "unit": "km",
                "scalar": {"cmap": "viridis_r", "vmin": 0.0, "vmax": 1000.0,
                           "mask_ocean": True},
                "gradient": ("#fde725", "#21918c", "#440154"),
            },
        ),
    },
    "maritime_accessibility": {
        "output": "__scaled_maritime_accessibility.png",
        "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "wind_u", "wind_v",
            "current_u", "current_v", "ice_fraction", "suitability",
            "resource_prospectivity",
            "season_midwinter_temperature", "season_midwinter_wind_u",
            "season_midwinter_wind_v", "season_spring_temperature",
            "season_spring_wind_u", "season_spring_wind_v",
            "season_midsummer_temperature", "season_midsummer_wind_u",
            "season_midsummer_wind_v", "season_autumn_temperature",
            "season_autumn_wind_u", "season_autumn_wind_v"),
        "primary_field": "maritime_catchment_index",
        "dynamic_filter": True, "dynamic_mode": "variants",
        "computed": "maritime_accessibility", "recipe_version": 3,
        "optional_fields": ("lake",),
        "required_files": ("world_summary.json",),
        "cache_dependencies": ("world_summary.json", "world_features.geojson", "transport_source.json"),
        "variants": (
            {
                "key": "catchment", "label": "Directional port catchment",
                "field": "maritime_catchment_index", "unit": "authoring index",
                "scalar": {"cmap": "viridis", "vmin": 0.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#440154", "#21918c", "#fde725"),
            },
            {
                "key": "travel_days", "label": "Sailing access cost",
                "field": "sailing_travel_days", "unit": "equivalent sailing days",
                "scalar": {"cmap": "cividis", "vmin": 0.0, "vmax": 45.0,
                           "mask_land": True},
                "gradient": ("#00224e", "#7d7c78", "#fee838"),
            },
            {
                "key": "wind", "label": "Mean wind assistance on route",
                "field": "wind_route_assistance", "unit": "-1 headwind to +1 following",
                "scalar": {"cmap": "RdBu", "vmin": -1.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#b2182b", "#f7f7f7", "#2166ac"),
            },
            {
                "key": "current", "label": "Mean current assistance on route",
                "field": "current_route_assistance", "unit": "-1 adverse to +1 favorable",
                "scalar": {"cmap": "RdBu", "vmin": -1.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#b2182b", "#f7f7f7", "#2166ac"),
            },
            {
                "key": "sea_ice", "label": "Sea-ice navigation constraint",
                "field": "sea_ice_navigation_constraint", "unit": "constraint index",
                "scalar": {"cmap": "Blues", "vmin": 0.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#f7fbff", "#6baed6", "#08306b"),
            },
            {
                "key": "shelf", "label": "Shelf accessibility proxy",
                "field": "shelf_accessibility", "unit": "morphology index",
                "scalar": {"cmap": "YlGnBu", "vmin": 0.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#ffffd9", "#41b6c4", "#081d58"),
            },
            {
                "key": "port_connection", "label": "Coast & port connection",
                "field": "coastal_port_connection", "unit": "connection index",
                "scalar": {"cmap": "PuBuGn", "vmin": 0.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#fff7fb", "#67a9cf", "#014636"),
            },
            {
                "key": "opportunity",
                "label": "Reachable settlement/resource opportunity",
                "field": "reachable_settlement_resource_opportunity",
                "unit": "opportunity proxy",
                "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 1.0,
                           "mask_land": True},
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
        ),
    },
    "border_trade": {
        "output": "__scaled_border_trade.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "realm", "soil_rockiness", "aridity",
            "temp_coldest", "temp_warmest", "resource_primary_id",
            "resource_prospectivity"),
        "primary_field": "border_friction_index", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "border_trade",
        "recipe_version": 2,
        "optional_fields": ("lake",),
        "required_files": ("world_summary.json",),
        "cache_dependencies": (
            "world_summary.json", "world_features.geojson", "transport_source.json", "overrides.json"),
        "variants": (
            {
                "key": "border_friction", "label": "Border friction",
                "field": "border_friction_index", "unit": "authoring index",
                "scalar": {"cmap": "YlOrRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffcc", "#fd8d3c", "#800026"),
            },
            {
                "key": "trade_dependence", "label": "Trade dependence proxy",
                "field": "trade_dependence_index", "unit": "authoring index",
                "scalar": {"cmap": "PuRd", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#f7f4f9", "#df65b0", "#67001f"),
            },
            {
                "key": "trade_opportunity", "label": "Cross-border trade opportunity",
                "field": "cross_border_trade_opportunity", "unit": "authoring index",
                "scalar": {"cmap": "YlGnBu", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#ffffd9", "#41b6c4", "#081d58"),
            },
            {
                "key": "travel_days", "label": "Caravan access cost to road/port network",
                "field": "trade_network_access_days", "unit": "equivalent caravan days",
                "scalar": {"cmap": "cividis", "vmin": 0.0, "vmax": 30.0,
                           "mask_ocean": True},
                "gradient": ("#00224e", "#7d7c78", "#fee838"),
            },
            {
                "key": "border_crossings", "label": "Border-crossing proximity",
                "field": "border_crossing_proximity", "unit": "proximity index",
                "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#000004", "#b63679", "#fcfdbf"),
            },
            {
                "key": "connectivity", "label": "Reachable road & port proximity",
                "field": "road_port_connectivity", "unit": "proximity index",
                "scalar": {"cmap": "Greens", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#f7fcf5", "#74c476", "#00441b"),
            },
            {
                "key": "resource_complementarity",
                "label": "Cross-border resource complementarity",
                "field": "resource_complementarity", "unit": "prospectivity contrast",
                "scalar": {"cmap": "viridis", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#440154", "#21918c", "#fde725"),
            },
            {
                "key": "terrain_barrier", "label": "Terrain barrier",
                "field": "terrain_barrier_index", "unit": "barrier index",
                "scalar": {"cmap": "copper", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#160b07", "#b36f45", "#ffc77f"),
            },
            {
                "key": "climate_barrier", "label": "Climate barrier",
                "field": "climate_barrier_index", "unit": "barrier index",
                "scalar": {"cmap": "coolwarm", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#3b4cc0", "#dddddd", "#b40426"),
            },
            {
                "key": "authored_state", "label": "Authored frontier state",
                "field": "authored_frontier_state", "unit": "edit proximity",
                "scalar": {"cmap": "plasma", "vmin": 0.0, "vmax": 1.0,
                           "mask_ocean": True},
                "gradient": ("#0d0887", "#cc4778", "#f0f921"),
            },
        ),
    },
    "precipitation": {
        "output": "__scaled_precipitation.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "precip_annual"),
        "primary_field": "precip_annual", "dynamic_filter": True,
    },
    "koppen": {
        "output": "__scaled_koppen.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "temp_warmest",
            "temp_coldest", "precip_annual", "aridity",
            "season_midwinter_temperature", "season_spring_temperature",
            "season_midsummer_temperature", "season_autumn_temperature",
            "season_midwinter_precip_raw", "season_spring_precip_raw",
            "season_midsummer_precip_raw", "season_autumn_precip_raw"),
        "primary_field": "koppen_class", "dynamic_filter": True,
        # 2: each season at the cell's own height, as the Agricultural
        #    calendar reads it (koppen.py).
        # 3: the seasons' one shared reading, the frame with the annual
        #    mean's fine detail (seasonal_temperature.py).
        # 4: separate adjoining classes in the displayed palette.
        "computed": "koppen", "recipe_version": 4,
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
    },
    "sea_ice": {
        "output": "__scaled_sea_ice.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "ice_fraction", "temp_coldest"),
        "primary_field": "sea_ice_class", "dynamic_filter": True,
        "computed": "sea_ice",
    },
    "temperature": {
        "output": "__scaled_temperature.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "temp_annual"),
        "primary_field": "temp_annual", "dynamic_filter": True,
        "dynamic_mode": "scalar",
        "recipe_version": 2,
        "label": "Annual mean temperature", "unit": "\u00b0C",
        # Even about 0 degrees, so the diverging ramp's pale middle is
        # freezing: blue below, red above, as Temperature & isotherms draws it.
        "scalar": {"cmap": "RdYlBu_r", "vmin": -40.0, "vmax": 40.0},
    },
    # The sea as a living place (world/marine.py): what lives in its sunlit
    # water, and where it is rich enough to fish.
    "marine_zones": {
        "output": "__scaled_marine_zones.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "temp_coldest",
            "ice_fraction"),
        "primary_field": "marine_zone_class", "dynamic_filter": True,
        "computed": "marine_zones", "recipe_version": 3,
        "cache_dependencies": GEOSITE_DEPENDENCIES,
    },
    "fisheries": {
        "output": "__scaled_fisheries.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "temp_coldest",
            "ice_fraction"),
        "primary_field": "marine_productivity", "dynamic_filter": True,
        "dynamic_mode": "scalar", "computed": "fisheries",
        "label": "Fisheries: relative ocean productivity", "unit": "index",
        # Poor water dark and blue, rich water bright and green: the open
        # ocean reads as the blue desert it is.
        "scalar": {"vmin": 0.0, "vmax": 0.6, "mask_land": True,
                   "colors": ("#0e1f3d", "#15375f", "#1c5a7c", "#237f8a",
                              "#34a386", "#6cc47a", "#b5dd72")},
    },
    # Volcanoes, caves and coastal landforms read back out of the saved
    # fields as named sites (world/geosites.py, drawn by world/geosite_maps.py).
    "volcanoes": {
        "output": "__scaled_volcanoes.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "boundary_type"),
        "primary_field": "volcanic_ground", "dynamic_filter": True,
        "computed": "volcanoes", "recipe_version": 4,
        "cache_dependencies": GEOSITE_DEPENDENCIES,
    },
    "karst": {
        "output": "__scaled_karst.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "bedrock_id", "precip_annual"),
        "primary_field": "cave_potential", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "karst", "recipe_version": 2,
        "cache_dependencies": GEOSITE_DEPENDENCIES,
        "variants": (
            {
                "key": "caves", "label": "Cave-forming potential",
                "field": "cave_potential", "unit": "index",
                "scalar": {"vmin": 0.0, "vmax": 0.5, "mask_ocean": True,
                           "blend_start": 0.03, "blend_full": 0.18,
                           "colors": ("#c9b6dd", "#a88cc8", "#8463ae",
                                      "#5e418c", "#3a2560")},
                "gradient": ("#a3a093", "#a88cc8", "#8463ae", "#5e418c", "#3a2560"),
            },
            {
                "key": "sinkholes", "label": "Sinkhole potential",
                "field": "sinkhole_potential", "unit": "index",
                "scalar": {"vmin": 0.0, "vmax": 0.9, "mask_ocean": True,
                           "blend_start": 0.03, "blend_full": 0.25,
                           "colors": ("#b9dcc0", "#8cc6a0", "#55a07f",
                                      "#2f8268", "#125445")},
                "gradient": ("#a3a093", "#a9d3b2", "#64ad8a", "#2f8268", "#125445"),
            },
        ),
    },
    "coastal_landforms": {
        "output": "__scaled_coastal_landforms.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"),
        "primary_field": "coastal_class", "dynamic_filter": True,
        "computed": "coastal_landforms", "recipe_version": 2,
        "cache_dependencies": GEOSITE_DEPENDENCIES,
    },
    "seasonal_range": {
        "output": "__scaled_seasonal_range.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_warmest", "temp_coldest"),
        "primary_field": "seasonal_range", "dynamic_filter": True,
        "dynamic_mode": "scalar", "computed": "seasonal_range",
        "label": "Warmest month minus coldest", "unit": "\u00b0C",
        "scalar": {"cmap": "magma", "vmin": 0.0, "vmax": 55.0},
    },
    "aridity": {
        "output": "__scaled_aridity.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "aridity"),
        "primary_field": "aridity", "dynamic_filter": True,
        "dynamic_mode": "scalar",
        # A moisture ratio, not a dryness score: below 1 is arid and below
        # 0.5 is desert, which is the opposite of what the name suggests and
        # is worth stating on the scale itself. 0 to 2 puts the diverging
        # ramp's neutral middle on 1, the arid line (0 to 3 put it at 1.5).
        "recipe_version": 2,
        "label": "Moisture against the K\u00f6ppen dry threshold",
        "unit": "\u00d7 threshold (under 1 is arid)",
        "scalar": {
            "cmap": "BrBG", "vmin": 0.0, "vmax": 2.0,
            "mask_ocean": True,
        },
    },
    "drainage": {
        "output": "__scaled_drainage.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "drainage_km2"),
        "primary_field": "drainage_km2", "dynamic_filter": True,
        "dynamic_mode": "scalar",
        "recipe_version": 2,
        "label": "Upstream catchment", "unit": "km\u00b2",
        # Catchment is a land quantity: the sea keeps the neutral base, and
        # the log ramp's ends come from land cells alone.
        "scalar": {"cmap": "plasma", "log": True, "mask_ocean": True},
    },
    "realms": {
        "output": "__scaled_realms.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "realm"),
        "primary_field": "realm", "dynamic_filter": True,
        # An author's realm colour (world/nations.py) redraws this map, and
        # so do the roster's and an import's drawn colours (_drawn_colours).
        "cache_dependencies": ("lore_overrides.json", "nation_brief.json",
                               "terrain_import_recipe.json"),
    },
    "states": {
        "output": "__scaled_states.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"),
        "required_files": ("provinces.json", "provinces.npz"),
        "cache_dependencies": ("world_lore.json", "lore_overrides.json"),
        # Legacy hierarchy completion checks these before rendering. They do
        # not affect the saved state raster or names and are not pixel inputs.
        "preparation_dependencies": ("divisions.json", "publication_state.json"),
        "primary_field": "political_division", "dynamic_filter": True,
        "computed": "political_divisions", "recipe_version": 1,
    },
    "counties": {
        "output": "__scaled_counties.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land"),
        "required_files": ("provinces.json", "provinces.npz", "divisions.json", "divisions.npz"),
        "cache_dependencies": ("world_lore.json", "lore_overrides.json"),
        "preparation_dependencies": ("publication_state.json",),
        "primary_field": "political_division", "dynamic_filter": True,
        "computed": "political_divisions", "recipe_version": 1,
    },
    "river_regimes": {
        "output": "__scaled_river_regimes.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "channel_regime_id"),
        "primary_field": "channel_regime_id", "dynamic_filter": True,
    },
    "stream_order": {
        "output": "__scaled_stream_order.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "stream_order"),
        "primary_field": "stream_order", "dynamic_filter": True,
    },
    "lake_regimes": {
        "output": "__scaled_lake_regimes.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "lake_regime_id"),
        "primary_field": "lake_regime_id", "dynamic_filter": True,
    },
    "drainage_basins": {
        "output": "__scaled_drainage_basins.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "drainage_basin_id"),
        "primary_field": "drainage_basin_id", "dynamic_filter": True,
    },
    # Hazard and weather-climate maps (world/hazard_maps.py): stated rules
    # over saved fields, computed on request and never written back.
    "seismic_hazard": {
        "output": "__scaled_seismic_hazard.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["seismic_hazard"],
        "primary_field": "seismic_hazard_class", "dynamic_filter": True,
        "computed": "hazard", "recipe_version": 1,
    },
    "tsunami_exposure": {
        "output": "__scaled_tsunami_exposure.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["tsunami_exposure"],
        "primary_field": "tsunami_exposure_class", "dynamic_filter": True,
        "computed": "hazard", "recipe_version": 1,
    },
    "snow_depth": {
        "output": "__scaled_snow_depth.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["snow_depth"],
        "primary_field": "snow_depth_class", "dynamic_filter": True,
        "computed": "hazard", "recipe_version": 2,
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
    },
    "snow_season": {
        "output": "__scaled_snow_season.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["snow_season"],
        "primary_field": "snow_season_class", "dynamic_filter": True,
        "computed": "hazard", "recipe_version": 2,
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
    },
    "monsoon": {
        "output": "__scaled_monsoon.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["monsoon"],
        "primary_field": "monsoon_class", "dynamic_filter": True,
        "computed": "hazard", "recipe_version": MONSOON_RECIPE_VERSION,
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
    },
    "tropical_cyclones": {
        "output": "__scaled_tropical_cyclones.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["tropical_cyclones"],
        "primary_field": "cyclone_passages", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "hazard",
        "recipe_version": 1,
        # The climate's forced shift moves the sea warmth genesis needs
        # (weather_year.storm_warmth_shift_c reads orbital_forcing.json).
        "cache_dependencies": ("weather_sheet.json", "orbital_forcing.json"),
        "variants": (
            {
                "key": "passages", "label": "All tropical cyclones",
                "field": "cyclone_passages", "unit": "a decade within 250 km",
                "description": "Tropical storms and stronger passing within 250 km.",
                "scalar": {"vmin": 0.0, "vmax": 30.0, "blend_start": 0.5,
                           "blend_full": 5.0, "smooth": True,
                           "colors": ("#f4e7c6", "#f0b36a", "#e0703f",
                                      "#b8392f", "#6e1f3a")},
                "gradient": ("#f4e7c6", "#f0b36a", "#e0703f", "#b8392f",
                             "#6e1f3a"),
            },
            {
                "key": "severe", "label": "Hurricane strength",
                "field": "cyclone_severe_passages",
                "unit": "a decade within 250 km",
                "description": "Only while winds reach 33 m/s or more.",
                "scalar": {"vmin": 0.0, "vmax": 20.0, "blend_start": 0.3,
                           "blend_full": 3.0, "smooth": True,
                           "colors": ("#f4e7c6", "#f0b36a", "#e0703f",
                                      "#b8392f", "#6e1f3a")},
                "gradient": ("#f4e7c6", "#f0b36a", "#e0703f", "#b8392f",
                             "#6e1f3a"),
            },
        ),
    },
    "storm_climate": {
        "output": "__scaled_storm_climate.png", "renderer": "dynamic",
        "required_fields": _HAZARD_FIELDS["storm_climate"],
        "primary_field": "storm_thunderstorms", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "hazard",
        # The deep-time era's orbit sets the season weights (koppen._season_weights).
        "cache_dependencies": ("orbital_forcing.json",),
        # 3: each season at the cell's own height, as the Agricultural
        #    calendar reads it (hazard_maps._season_rates).
        # 4: the seasons' one shared reading, the frame with the annual
        #    mean's fine detail (seasonal_temperature.py).
        "recipe_version": 4,
        "variants": tuple(
            {
                "key": key, "label": label, "field": f"storm_{key}",
                "unit": "relative likelihood", "description": description,
                "scalar": {"vmin": 0.0, "vmax": 1.0, "blend_start": 0.04,
                           "blend_full": 0.35, "colors": colors,
                           "smooth": True, "mask_ocean": key != "fog"},
                "gradient": colors,
            }
            for key, label, description, colors in (
                ("thunderstorms", "Thunderstorms",
                 "Seasons both warm and wet; storms build over land.",
                 ("#efe6f3", "#c2a5d6", "#8e63b8", "#5b2f8f", "#2e1550")),
                ("tornadoes", "Tornado-prone plains",
                 "Flat mid-latitude land, humid spring, desert or highland upwind.",
                 ("#f8e3d6", "#eea98a", "#d8654b", "#a8302f", "#5f1424")),
                ("dust", "Dust & sandstorms",
                 "Dry, bare, windy ground; dry lake beds feed the dust.",
                 ("#f6ead0", "#e6c58a", "#cf9a4d", "#a66a2a", "#6b3f16")),
                ("blizzards", "Blizzards",
                 "Strong cold-season wind over open ground, with snow falling or lying.",
                 ("#cfdcec", "#a8c0de", "#7c9fcd", "#4f73b0", "#26427e")),
                ("fog", "Fog",
                 "Coasts over cold water, and calm, humid, cool lowlands and valleys.",
                 ("#e4ecef", "#c4d3da", "#9fb5c1", "#7894a5", "#557286")),
            )
        ),
    },
    # Life, culture and resources (tester round 2026-10-02): readings over
    # saved fields, computed on request, so every saved world has them.
    # Vegetation types split the biomes by climate (world/vegetation_types.py).
    "vegetation_types": {
        "output": "__scaled_vegetation_types.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "biome_id", "temp_coldest", "temp_warmest",
            "precip_annual"),
        "primary_field": "vegetation_class", "dynamic_filter": True,
        # 2: the seasonal rain grown as the Agricultural calendar, Köppen and
        #    the storm map grow it (convex, never below zero).
        # 3: near-twin swatches told apart.
        "computed": "vegetation_types", "recipe_version": 3,
    },
    # Habitat richness and island endemism (world/biodiversity.py).
    "biodiversity": {
        "output": "__scaled_biodiversity.png", "renderer": "dynamic",
        "required_fields": (
            "elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
            "precip_annual", "canopy", "soil_fertility", "soil_drainage",
            "is_river", "lake", "biome_id"),
        "optional_fields": ("discharge_min_m3s", "channel_regime_id", "lake_regime_id"),
        "primary_field": "habitat_richness", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "biodiversity",
        # Native ranges keep to their biogeographic realm (biogeography.read_table).
        "cache_dependencies": ("biogeographic_realms.json",),
        # 3: the species ranges beside the calendar's reliable water.
        "recipe_version": 3,
        "variants": (
            {
                "key": "richness", "label": "Habitat richness",
                "field": "habitat_richness", "unit": "wild species at home",
                "scalar": {"vmin": 0.0, "vmax": 12.0, "mask_ocean": True,
                           "colors": ("#efe9c8", "#c9dc8e", "#86bf6a",
                                      "#3f9a5a", "#1d6e4c", "#0e4436")},
                "gradient": ("#efe9c8", "#c9dc8e", "#86bf6a", "#3f9a5a",
                             "#1d6e4c", "#0e4436"),
            },
            {
                "key": "endemism", "label": "Island endemism",
                "field": "island_endemism", "unit": "0 shared · 1 its own",
                "scalar": {"vmin": 0.0, "vmax": 1.0, "mask_ocean": True,
                           "colors": ("#d9d4c4", "#e8c37a", "#e08a4a",
                                      "#c2483c", "#7f1f3c")},
                "gradient": ("#d9d4c4", "#e8c37a", "#e08a4a", "#c2483c",
                             "#7f1f3c"),
            },
        ),
    },
    # Midday UV as an environmental map (world/uv_exposure.py).
    "uv_exposure": {
        "output": "__scaled_uv_exposure.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "precip_annual"),
        "primary_field": "uv_index_open", "dynamic_filter": True,
        "dynamic_mode": "variants", "computed": "uv_exposure",
        "recipe_version": 2,
        "optional_fields": ('snow_reflection_model_version', 'snow_reflection_midwinter_fraction',
                            'snow_reflection_spring_fraction', 'snow_reflection_midsummer_fraction',
                            'snow_reflection_autumn_fraction', 'snow_reflection_annual_fraction',
                            'snowpack_mm', 'ice_fraction', 'canopy',
                            'orbital_obliquity_deg', 'orbital_eccentricity', 'orbital_precession_deg',
                            'annual_mean_stellar_flux_wm2',
                            'season_midwinter_precip_raw', 'season_spring_precip_raw',
                            'season_midsummer_precip_raw', 'season_autumn_precip_raw'),
        "variants": (
            {
                "key": "open", "label": "Open sky",
                "field": "uv_index_open", "unit": "UV index, noon, year-round",
                "scalar": {"vmin": 0.0, "vmax": 14.0, "mask_ocean": True,
                           "colors": ("#3f7f4a", "#8fbf55", "#f0d040", "#f29a32",
                                      "#e2543c", "#b8397c", "#6b3d9a")},
                "gradient": ("#3f7f4a", "#8fbf55", "#f0d040", "#f29a32",
                             "#e2543c", "#b8397c", "#6b3d9a"),
            },
            {
                "key": "canopy", "label": "Under the canopy",
                "field": "uv_index_canopy", "unit": "UV index, noon, year-round",
                "scalar": {"vmin": 0.0, "vmax": 14.0, "mask_ocean": True,
                           "colors": ("#3f7f4a", "#8fbf55", "#f0d040", "#f29a32",
                                      "#e2543c", "#b8397c", "#6b3d9a")},
                "gradient": ("#3f7f4a", "#8fbf55", "#f0d040", "#f29a32",
                             "#e2543c", "#b8397c", "#6b3d9a"),
            },
        ),
    },
    # Tongue families and faiths by realm (world/culture_maps.py).
    "languages": {
        "output": "__scaled_languages.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "realm"),
        "primary_field": "language_family", "dynamic_filter": True,
        "computed": "languages", "recipe_version": 1,
        "cache_dependencies": ("world_brief.json", "lexicon.json"),
    },
    "faiths": {
        "output": "__scaled_faiths.png", "renderer": "dynamic",
        "required_fields": ("elevation", "land", "realm"),
        "required_files": ("world_lore.json",),
        "cache_dependencies": ("world_lore.json",),
        "primary_field": "faith_region", "dynamic_filter": True,
        "computed": "faiths", "recipe_version": 1,
    },
})
SCALED_SOURCE_FILES = MappingProxyType({
    view: str(spec["output"])
    for view, spec in SCALED_VIEW_REGISTRY.items()
})
SCALED_SOURCE_DEPENDENCIES = (
    "presentation.json",
    "world_data.npz",
    "world_config.json",
    "world_summary.json",
)

_SCALED_RENDER_LOCKS: dict[str, threading.Lock] = {}
_SCALED_RENDER_LOCKS_GUARD = threading.Lock()
_SCALED_CACHE_CLEANUP_LOCKS: dict[str, threading.Lock] = {}

# One registry owns the field semantics used by every saved-field rerender.
# New fields must be classified here before they may be exposed through a
# scaled dashboard view.
FIELD_RESAMPLING = MappingProxyType({
    "geologic_crust_age_myr": "continuous",
    "continental_crust": "categorical",
    "elevation": "continuous",
    "drainage_km2": "continuous",
    "canopy": "continuous",
    "lake_depth_m": "continuous",
    "precip_annual": "continuous",
    "ocean_evaporation_mm": "continuous",
    "land_evapotranspiration_mm": "continuous",
    "evaporation_annual_mm": "continuous",
    "temp_annual": "continuous",
    "temp_warmest": "continuous",
    "temp_coldest": "continuous",
    "aridity": "continuous",
    "suitability": "continuous",
    "ice_fraction": "continuous",
    "ice_thickness_m": "continuous",
    "depth_to_water_m": "continuous",
    "aquifer_thickness_m": "continuous",
    "runoff_annual_mm": "continuous",
    "groundwater_storage_mm": "continuous",
    "water_security_index": "continuous",
    "ridge_evidence": "continuous",
    "ridge_skeleton_id": "categorical",
    "ridge_centerline": "continuous",
    "moisture_ocean_share": "continuous",
    "moisture_recycled_share": "continuous",
    "moisture_unresolved_share": "continuous",
    "precip_ocean_source_mm": "continuous",
    "precip_recycled_source_mm": "continuous",
    "precip_unresolved_source_mm": "continuous",
    "drought_exposure_index": "continuous",
    "dry_season_runoff_proxy_mm": "continuous",
    "surface_water_distance_km": "continuous",
    "seasonal_reliability": "continuous",
    "aridity_ratio": "continuous",
    "settlement_attraction": "continuous",
    "growing_window_count": "continuous",
    "species_suitability": "continuous",
    "species_difference": "continuous",
    "species_overlap": "continuous",
    "growing_midwinter": "continuous",
    "growing_spring": "continuous",
    "growing_midsummer": "continuous",
    "growing_autumn": "continuous",
    "cold_constraint": "continuous",
    "heat_constraint": "continuous",
    "moisture_constraint": "continuous",
    "soil_terrain_constraint": "continuous",
    "domestication_context": "continuous",
    "irrigation_availability": "continuous",
    "discharge_peak_m3s": "continuous",
    "floodplain_width_km": "continuous",
    "runoff_midwinter_mm": "continuous",
    "runoff_spring_mm": "continuous",
    "runoff_midsummer_mm": "continuous",
    "runoff_autumn_mm": "continuous",
    "floodplain_exposure_index": "continuous",
    "flood_hazard_proxy": "continuous",
    "floodplain_width_km_component": "continuous",
    "peak_discharge_m3s_component": "continuous",
    "local_relief_m": "continuous",
    "runoff_seasonality": "continuous",
    "surface_water_distance_km_flood": "continuous",
    "story_asset_distance_km": "continuous",
    "wind_u": "continuous",
    "wind_v": "continuous",
    "current_u": "continuous",
    "current_v": "continuous",
    "resource_prospectivity": "continuous",
    "maritime_catchment_index": "continuous",
    "sailing_travel_days": "continuous",
    "wind_route_assistance": "continuous",
    "current_route_assistance": "continuous",
    "sea_ice_navigation_constraint": "continuous",
    "shelf_accessibility": "continuous",
    "coastal_port_connection": "continuous",
    "reachable_settlement_resource_opportunity": "continuous",
    "border_friction_index": "continuous",
    "trade_dependence_index": "continuous",
    "cross_border_trade_opportunity": "continuous",
    "trade_network_access_days": "continuous",
    "border_crossing_proximity": "continuous",
    "road_port_connectivity": "continuous",
    "resource_complementarity": "continuous",
    "terrain_barrier_index": "continuous",
    "climate_barrier_index": "continuous",
    "authored_frontier_state": "continuous",
    "surface_crust_age_myr": "continuous",
    "igneous_province_intensity": "continuous",
    "soil_fertility": "continuous",
    "soil_depth_m": "continuous",
    "soil_drainage": "continuous",
    "soil_rockiness": "continuous",
    "soil_organic_carbon": "continuous",
    "farming_potential": "continuous",
    "season_midwinter_temperature": "continuous",
    "season_spring_temperature": "continuous",
    "season_midsummer_temperature": "continuous",
    "season_autumn_temperature": "continuous",
    "season_midwinter_precip_raw": "continuous",
    "season_spring_precip_raw": "continuous",
    "season_midsummer_precip_raw": "continuous",
    "season_autumn_precip_raw": "continuous",
    "season_midwinter_wind_u": "continuous",
    "season_midwinter_wind_v": "continuous",
    "season_spring_wind_u": "continuous",
    "season_spring_wind_v": "continuous",
    "season_midsummer_wind_u": "continuous",
    "season_midsummer_wind_v": "continuous",
    "season_autumn_wind_u": "continuous",
    "season_autumn_wind_v": "continuous",
    "physiographic_region": "categorical",
    "farming_origin": "categorical",
    "wild_crop_count": "categorical",
    "bio_realm": "categorical",
    "aquifer_id": "categorical",
    "resource_primary_id": "categorical",
    "soil_id": "categorical",
    "lithology_id": "categorical",
    "rock_family_id": "categorical",
    "surface_cover_id": "categorical",
    "present_ice_cover": "categorical",
    "lithology_authored": "categorical",
    "bedrock_id": "categorical",
    "boundary_type": "categorical",
    'plate_id':'categorical','plate_velocity_east':'continuous','plate_velocity_north':'continuous',
    "biome_id": "categorical",
    "realm": "categorical",
    "channel_regime_id": "categorical",
    "stream_order": "categorical",
    "drainage_basin_id": "categorical",
    "lake_id": "categorical",
    "lake_regime_id": "categorical",
    "lake": "binary_boundary",
    "salt_pan": "binary_boundary",
    "is_river": "binary_boundary",
    "lake_outlet": "binary_boundary",
    "land": "categorical",
})
RESAMPLING_METHODS = MappingProxyType({
    "continuous": "normalized_bilinear_known_samples",
    "categorical": "nearest_neighbor",
    "binary_boundary": "nearest_neighbor",
    "derived": "compute_on_native_grid",
})

# Compatibility aliases for code that reasons about one class of fields. They
# are derived from the registry so the declarations cannot drift apart.
CONTINUOUS_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items() if kind == "continuous")
CATEGORICAL_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items() if kind == "categorical")
BINARY_MASK_FIELDS = tuple(
    name for name, kind in FIELD_RESAMPLING.items()
    if kind == "binary_boundary")

_RESOURCE_FIELD_RE = re.compile(r"^resource_[a-z0-9_]+$")


def dashboard_resolution_contract() -> dict:
    """Return the JSON-safe public contract for high-density map drawings."""
    field_rules = []
    for kind in ("continuous", "categorical", "binary_boundary", "derived"):
        field_rules.append({
            "kind": kind,
            "method": RESAMPLING_METHODS[kind],
            "fields": [
                name for name, field_kind in FIELD_RESAMPLING.items()
                if field_kind == kind
            ],
        })
    return {
        "schema_version": RESOLUTION_CONTRACT_SCHEMA_VERSION,
        "scale_basis": "absolute_multiple_of_saved_simulation_grid",
        "supported_scales": list(SUPPORTED_SCALES),
        "simulation_resolution_unchanged": True,
        "ml_super_resolution": {
            "available": False,
            "status": "out_of_scope",
        },
        "notice": (
            "Higher pixel-density drawings reduce raster blur, but do not "
            "increase simulation resolution or create coastlines, rivers, "
            "settlements, or other features below one saved simulation cell."
        ),
        "field_rules": field_rules,
        "field_rules_scope": "scientific drawings",
        "scientific_missingness": "Exact native footprint; unknown is never zero",
        "artwork_overrides": {
            "elevation": "bicubic",
            # The coast where the land-signed heights cross the datum.
            "land": "signed_height_contour",
            **{name: "bicubic_then_threshold" for name in
               ("lake", "is_river", "salt_pan", "lake_outlet")}},
        "threshold_classes": "Classify native inputs before enlargement",
        "native_decision_overrides": {
            view: "nearest_neighbor_inputs_before_classification"
            for view in ("precipitation", "resources", "domestication")},
        "dynamic_field_pattern_rules": [{
            "pattern": "resource_*",
            "kind": "continuous",
            "method": RESAMPLING_METHODS["continuous"],
        }],
    }


def field_resampling_kind(field_name: str) -> str | None:
    """Return the semantic kind; drawing contracts distinguish science from art."""
    name = str(field_name or "")
    if name in FIELD_RESAMPLING:
        return FIELD_RESAMPLING[name]
    if _RESOURCE_FIELD_RE.fullmatch(name):
        return "continuous"
    return None


def scaled_view_required_fields(view_id: str) -> frozenset[str]:
    """Fields that must exist before a view may advertise sharp redraws."""
    spec = SCALED_VIEW_REGISTRY.get(str(view_id or ""))
    if not spec:
        return frozenset()
    required = set(spec.get("required_fields") or ())
    if spec.get("field_prefix") == "resource_":
        from .resources import RESOURCE_KEYS
        required.update(f"resource_{key}" for key in RESOURCE_KEYS)
    return frozenset(required)


def scaled_view_required_files(view_id: str) -> frozenset[str]:
    """Saved reports a view needs in addition to numerical fields."""
    spec = SCALED_VIEW_REGISTRY.get(str(view_id or ""))
    return frozenset(spec.get("required_files") or ()) if spec else frozenset()


def unread_summary_parts(view_id: str) -> frozenset[str]:
    """The parts of the world summary a build writes after its map is ready
    that this view does not draw. A view that draws the author's or the
    library's words names the summary, or the lore an older world keeps only
    there, in its own spec, and counts it whole."""
    from .freshness import SUMMARY_WRITTEN_LATE
    spec = SCALED_VIEW_REGISTRY.get(str(view_id or "")) or {}
    named = (*(spec.get("required_files") or ()), *(spec.get("cache_dependencies") or ()))
    return (frozenset() if {"world_summary.json", "world_lore.json"} & set(named)
            else SUMMARY_WRITTEN_LATE)


def validate_scale(scale) -> int:
    """Return a canonical dashboard scale or reject an invalid value.

    Query parameters arrive as strings, so the canonical strings ``1`` through
    ``4`` are accepted. Floats, booleans, padded values and heuristic labels
    such as ``auto`` are rejected rather than silently changing the request.
    """
    if isinstance(scale, str):
        if scale not in {str(value) for value in SUPPORTED_SCALES}:
            raise ValueError(Text("scale must be one of 1, 2, 3, or 4"))
        value = int(scale)
    elif isinstance(scale, Integral) and not isinstance(scale, bool):
        value = int(scale)
    else:
        raise ValueError(Text("scale must be one of 1, 2, 3, or 4"))
    if value not in SUPPORTED_SCALES:
        raise ValueError(Text("scale must be one of 1, 2, 3, or 4"))
    return value


def _validate_source(source_key: str) -> str:
    source_key = str(source_key or "")
    if source_key not in SCALED_SOURCE_FILES:
        raise ValueError(Text("view must be one of {views}", views=", ".join(SCALED_SOURCE_FILES)))
    return source_key


def validate_view_variant(source_key: str,
                          variant: str | None = None) -> str | None:
    """Return a registered view variant, or reject an unknown property."""
    source_key = _validate_source(source_key)
    rows = SCALED_VIEW_REGISTRY[source_key].get("variants") or ()
    if not rows:
        if variant not in (None, ""):
            raise ValueError(Text("{view} does not accept a map property", view=source_key))
        return None
    chosen = str(variant or rows[0]["key"])
    valid = {str(row["key"]) for row in rows}
    if chosen not in valid:
        raise ValueError(Text("map property must be one of {properties}", properties=", ".join(sorted(valid))))
    return chosen


def _view_variant_keys(source_key: str) -> tuple[str | None, ...]:
    """Return every independently cached property for one registered view."""
    rows = SCALED_VIEW_REGISTRY[_validate_source(source_key)].get("variants") or ()
    return tuple(str(row["key"]) for row in rows) or (None,)


def _scaled_output_path(world_dir: str, source_key: str, scale: int,
                        variant: str | None = None) -> str:
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    variant = validate_view_variant(source_key, variant)
    filename = SCALED_SOURCE_FILES[source_key]
    if variant:
        stem, extension = os.path.splitext(filename)
        filename = f"{stem}--{variant}{extension}"
    # Generation owns the unqualified Relief and Biomes files. Even at 1x
    # the dashboard paints the current appearance from the saved fields.
    if scale > 1 or source_key in {"relief", "biomes"}:
        stem, extension = os.path.splitext(filename)
        filename = f"{stem}@{scale}x{extension}"
    return os.path.join(world_dir, "projection_sources", filename)


def _scaled_dependency_records(world_dir: str,
                               source_key: str | None = None) -> list[dict]:
    from .freshness import source_record
    records = []
    filenames = list(SCALED_SOURCE_DEPENDENCIES)
    if source_key:
        filenames.extend(sorted(scaled_view_required_files(source_key)))
        filenames.extend(SCALED_VIEW_REGISTRY[source_key].get(
            "cache_dependencies") or ())
    for filename in dict.fromkeys(filenames):
        if filename == "presentation.json":
            # The drawing depends on the look, not on when the file was
            # saved: a change of projection saves this file too, and a
            # return to a look must find the drawing already made in it.
            from .presentation import load_presentation
            appearance = load_presentation(world_dir)
            records.append({"file": filename, **{key: appearance[key]
                            for key in ("map_style", "shallows", "rivers", "planet_palette")
                            if key in appearance}})
            continue
        records.append(source_record(
            world_dir, filename, unread_summary_parts(source_key)))
    return records


def scaled_source_cache_key(world_dir: str, source_key: str,
                            scale: int,
                            variant: str | None = None) -> str:
    """Fingerprint every saved input that can change a scaled drawing."""
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    variant = validate_view_variant(source_key, variant)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(Text("world_data.npz is required to re-render this world"))
    payload = {
        "cache_schema_version": SCALED_RENDER_CACHE_SCHEMA_VERSION,
        "renderer_version": SCALED_RENDER_VERSION,
        "view": source_key,
        "recipe_version": SCALED_VIEW_REGISTRY[source_key].get("recipe_version", 0),
        "variant": variant,
        "scale": scale,
        "dependencies": _scaled_dependency_records(world_dir, source_key),
    }
    from .freshness import digest
    return digest(payload, ensure_ascii=True)


def _scaled_metadata_path(output_path: str) -> str:
    return output_path + ".cache.json"


def _read_scaled_metadata(output_path: str) -> dict:
    try:
        with open(_scaled_metadata_path(output_path), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _is_dynamic_cache_view(view_id: str) -> bool:
    spec = SCALED_VIEW_REGISTRY.get(view_id) or {}
    return spec.get("renderer") == "dynamic"


def _cache_output_records(world_dir: str) -> list[dict]:
    """Known rebuildable cache pairs, without scanning arbitrary world data."""
    records = []
    for view_id in SCALED_VIEW_REGISTRY:
        for variant in _view_variant_keys(view_id):
            for scale in range(1, MAX_SCALE + 1):
                output = _scaled_output_path(
                    world_dir, view_id, scale, variant)
                metadata = _scaled_metadata_path(output)
                files = [
                    path for path in (output, metadata) if os.path.isfile(path)
                ]
                if not files:
                    continue
                size = 0
                last_used_ns = 0
                for path in files:
                    try:
                        stat = os.stat(path)
                    except OSError:
                        continue
                    size += int(stat.st_size)
                    last_used_ns = max(last_used_ns, int(stat.st_mtime_ns))
                records.append({
                    "view": view_id,
                    "variant": variant,
                    "scale": scale,
                    "output": output,
                    "metadata": metadata,
                    "files": files,
                    "size_bytes": size,
                    "last_used_ns": last_used_ns,
                })
    # The denser drawings of saved sheets share this budget and its eviction.
    from .sheet_density import cache_records
    records.extend(cache_records(world_dir))
    return records


def is_rebuildable_scaled_cache_path(relative_path: str) -> bool:
    """Whether a world-relative file belongs to the display cache.

    Exact registered filenames are used instead of a broad glob so an author
    export that happens to contain ``@2x`` is never silently omitted.
    """
    relative = str(relative_path or "").replace("\\", "/")
    if not relative.startswith("projection_sources/"):
        return False
    filename = relative[len("projection_sources/"):]
    if "/" in filename:
        return False
    for view_id in SCALED_SOURCE_FILES:
        for variant in _view_variant_keys(view_id):
            for scale in range(1, MAX_SCALE + 1):
                output = os.path.basename(
                    _scaled_output_path("", view_id, scale, variant))
                if filename in {output, output + ".cache.json"}:
                    return True
    from .sheet_density import is_cache_filename
    if is_cache_filename(filename):
        return True
    # A sidecar left beside a delivered sheet is also disposable.
    return filename in {
        base + ".cache.json"
        for view_id, base in SCALED_SOURCE_FILES.items()
        if not _is_dynamic_cache_view(view_id)
    }


def scaled_cache_usage(world_dir: str) -> dict:
    """Content-free disk accounting for one world's display cache."""
    records = _cache_output_records(world_dir)
    return {
        "file_count": sum(len(record["files"]) for record in records),
        "entry_count": len(records),
        "total_bytes": sum(record["size_bytes"] for record in records),
        "max_bytes": SCALED_CACHE_MAX_BYTES,
    }


def scaled_cache_library_diagnostics(worlds_dir: str) -> dict:
    """Aggregate cache cost without returning world ids, paths, or content."""
    worlds = 0
    entries = files = total = 0
    try:
        children = list(os.scandir(worlds_dir))
    except OSError:
        children = []
    for child in children:
        if not child.is_dir(follow_symlinks=False) or child.name.startswith("."):
            continue
        usage = scaled_cache_usage(child.path)
        if usage["entry_count"]:
            worlds += 1
        entries += usage["entry_count"]
        files += usage["file_count"]
        total += usage["total_bytes"]
    return {
        "worlds_with_cache": worlds,
        "entry_count": entries,
        "file_count": files,
        "total_bytes": total,
        "per_world_max_bytes": SCALED_CACHE_MAX_BYTES,
        "contains_world_content": False,
    }


def _retire_scaled_render_lock(output_path: str) -> None:
    key = os.path.realpath(output_path)
    with _SCALED_RENDER_LOCKS_GUARD:
        lock = _SCALED_RENDER_LOCKS.get(key)
        if lock is None or lock.locked():
            return
        _SCALED_RENDER_LOCKS.pop(key, None)


def cleanup_scaled_cache(
        world_dir: str, *, max_bytes: int = SCALED_CACHE_MAX_BYTES,
        preserve: str | None = None,
        min_age_seconds: float = SCALED_CACHE_MIN_EVICTION_AGE_SECONDS) -> dict:
    """Evict least-recently-used display entries until the cap is met.

    A short grace period prevents a just-returned path from disappearing while
    the threaded HTTP handler is about to stream it. Tests and explicit repair
    actions may pass zero to enforce the cap immediately.
    """
    max_bytes = max(0, int(max_bytes))
    world_key = os.path.realpath(world_dir)
    with _SCALED_RENDER_LOCKS_GUARD:
        cleanup_lock = _SCALED_CACHE_CLEANUP_LOCKS.setdefault(
            world_key, threading.Lock())
    removed = []
    with cleanup_lock:
        records = _cache_output_records(world_dir)
        total = sum(record["size_bytes"] for record in records)
        cutoff_ns = time.time_ns() - int(max(0.0, min_age_seconds) * 1e9)
        for record in sorted(records, key=lambda row: row["last_used_ns"]):
            if total <= max_bytes:
                break
            if os.path.realpath(record["output"]) == os.path.realpath(
                    preserve or ""):
                continue
            if record["last_used_ns"] > cutoff_ns:
                continue
            lock = _scaled_render_lock(record["output"])
            if lock.locked():
                continue
            deleted = 0
            for path in (record["output"], record["metadata"]):
                try:
                    deleted += os.path.getsize(path)
                    os.unlink(path)
                except OSError:
                    continue
            if deleted:
                total = max(0, total - deleted)
                removed.append({
                    "view": record["view"], "scale": record["scale"],
                    "bytes": deleted,
                })
                _retire_scaled_render_lock(record["output"])
    return {
        "removed": removed,
        "total_bytes": total,
        "max_bytes": max_bytes,
        "over_limit": total > max_bytes,
    }


def invalidate_scaled_cache(world_dir: str) -> dict:
    """Delete only rebuildable display caches and derived sidecars."""
    # The kept pictures (world/render_cache.py) are keyed by what they were
    # drawn from, so a rebuild could never be shown a stale one; they go
    # with the rest of the display cache so the space comes back too.
    from .render_cache import clear as clear_render_cache
    clear_render_cache(world_dir)
    removed_files = 0
    removed_bytes = 0
    outputs = []
    source_dir = os.path.join(world_dir, "projection_sources")
    if not os.path.isdir(source_dir):
        return {"removed_files": 0, "removed_bytes": 0}
    for root, _dirs, files in os.walk(source_dir):
        for filename in files:
            path = os.path.join(root, filename)
            relative = os.path.relpath(path, world_dir)
            if not is_rebuildable_scaled_cache_path(relative):
                continue
            try:
                removed_bytes += os.path.getsize(path)
                os.unlink(path)
            except OSError:
                continue
            removed_files += 1
            outputs.append(
                path[:-len(".cache.json")]
                if filename.endswith(".cache.json") else path)
    for output in outputs:
        _retire_scaled_render_lock(output)
    world_key = os.path.realpath(world_dir)
    with _SCALED_RENDER_LOCKS_GUARD:
        cleanup_lock = _SCALED_CACHE_CLEANUP_LOCKS.get(world_key)
        if cleanup_lock is not None and not cleanup_lock.locked():
            _SCALED_CACHE_CLEANUP_LOCKS.pop(world_key, None)
    return {"removed_files": removed_files, "removed_bytes": removed_bytes}


def scaled_source_etag(world_dir: str, source_key: str, scale: int,
                       variant: str | None = None) -> str:
    """Return the strong HTTP validator for a rendered scaled source."""
    output_path = _scaled_output_path(world_dir, source_key, scale, variant)
    metadata = _read_scaled_metadata(output_path)
    cache_key = metadata.get("cache_key")
    if not isinstance(cache_key, str) or len(cache_key) != 64:
        cache_key = scaled_source_cache_key(
            world_dir, source_key, scale, variant)
    return f'"atlas-scaled-{cache_key}"'


def _write_scaled_metadata(world_dir: str, source_key: str, scale: int,
                           variant: str | None, output_path: str,
                           cache_key: str) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(_scaled_metadata_path(output_path), {
        "schema_version": SCALED_RENDER_CACHE_SCHEMA_VERSION,
        "cache_key": cache_key,
        "renderer_version": SCALED_RENDER_VERSION,
        "view": source_key,
        "variant": variant,
        "scale": scale,
        "dependencies": _scaled_dependency_records(world_dir, source_key),
    })


def _archived_scaled_path(world_dir: str, cache_key: str) -> str:
    from .render_cache import directory
    return os.path.join(directory(world_dir), f"scaled-{cache_key}.png")


def _archive_scaled_drawing(world_dir: str, output_path: str,
                            cache_key: str) -> None:
    """Keep a finished drawing under its key in the world's render cache,
    so the next return to this look restores it instead of drawing it.

    A hard link costs no space while the drawing is also the current one;
    a copy is the fallback where a link is refused.
    """
    target = _archived_scaled_path(world_dir, cache_key)
    if os.path.isfile(target):
        return
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        try:
            os.link(output_path, target)
        except OSError:
            _copy_into(output_path, target)
        from .render_cache import prune
        prune(world_dir)
    except OSError:
        return


def _copy_into(source: str, target: str) -> None:
    """Copy a file into place atomically, so no reader sees half of it."""
    import shutil
    descriptor, temporary = tempfile.mkstemp(
        prefix=".tmp-", suffix=".png", dir=os.path.dirname(target))
    os.close(descriptor)
    try:
        shutil.copyfile(source, temporary)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _restore_scaled_drawing(world_dir: str, source_key: str, scale: int,
                            variant: str | None, output_path: str,
                            cache_key: str) -> bool:
    archived = _archived_scaled_path(world_dir, cache_key)
    if not os.path.isfile(archived):
        return False
    try:
        os.utime(archived, None)
        _copy_into(archived, output_path)
        _write_scaled_metadata(world_dir, source_key, scale, variant,
                               output_path, cache_key)
    except OSError:
        return False
    return True


def _scaled_render_lock(output_path: str) -> threading.Lock:
    key = os.path.realpath(output_path)
    with _SCALED_RENDER_LOCKS_GUARD:
        return _SCALED_RENDER_LOCKS.setdefault(key, threading.Lock())


def _wrap_pad(field: np.ndarray, pad: int) -> np.ndarray:
    """Pad longitudinally by wrapping and latitudinally by edge replication."""
    wrapped = np.take(field, np.arange(-pad, field.shape[1] + pad), axis=1, mode="wrap")
    return np.concatenate(
        [wrapped[:1].repeat(pad, axis=0), wrapped,
         wrapped[-1:].repeat(pad, axis=0)], axis=0)


def upsample_continuous(field: np.ndarray, scale: int, *, bounded: bool = False,
                        dtype=np.float64) -> np.ndarray:
    """Resample with a wrapped longitude seam and replicated latitude ends.

    Bounded fields use convex bilinear weights: interpolation cannot invent
    negative costs or indices outside their input range. Other artwork retains
    the existing bicubic smoothing. The resampler works in float32, so
    ``dtype=np.float32`` returns the same values at half the size.
    """
    scale = validate_scale(scale)
    if scale == 1:
        return np.asarray(field, dtype=dtype)
    source = np.asarray(field, dtype=np.float32)
    pad = 2
    padded = _wrap_pad(source, pad)
    height, width = padded.shape
    image = Image.fromarray(padded, mode="F").resize(
        (width * scale, height * scale),
        Image.Resampling.BILINEAR if bounded else Image.Resampling.BICUBIC)
    grown = np.asarray(image, dtype=dtype)
    edge = pad * scale
    return grown[edge:-edge, edge:-edge]


def upsample_scientific(field: np.ndarray, scale: int, *, valid=None) -> np.ndarray:
    """Convex scalar drawing through known samples, retaining their footprint.

    `valid` restricts a field's scientific domain (for example ocean only).
    Values from outside that domain never dilute coastal readings. Unknown
    native cells remain unknown at every density; this is not gap filling or
    an area-conserving redistribution of quantities.
    """
    scale = validate_scale(scale)
    source = np.asarray(field, dtype=float)
    if source.ndim != 2 or not source.size:
        raise ValueError("Scientific resampling needs a nonempty two-dimensional field")
    known = np.isfinite(source)
    if valid is not None:
        domain = np.asarray(valid, dtype=bool)
        if domain.shape != source.shape:
            raise ValueError("Scientific domain must match the field shape")
        known &= domain
    if scale == 1:
        return np.where(known, source, np.nan)
    footprint = upsample_categorical(known, scale)
    if not known.any():
        return np.full(footprint.shape, np.nan)
    # PIL's linear weights are nonnegative. Normalize the values and weights
    # with the same operator to avoid zero-fill attenuation at a missing edge.
    weights = upsample_continuous(known.astype(float), scale, bounded=True)
    magnitude = max(float(np.max(np.abs(source[known]))), np.finfo(float).tiny)
    # Normalize before entering the float32 drawing backend so finite very
    # large or small scientific values do not overflow or vanish there.
    total = upsample_continuous(np.where(known, source / magnitude, 0.), scale, bounded=True)
    result = np.divide(total, weights, out=np.full(total.shape, np.nan), where=weights > 0)
    # Remove backend rounding excursions, not invalid native input values.
    np.clip(result, source[known].min() / magnitude, source[known].max() / magnitude, out=result)
    result *= magnitude
    result[~footprint] = np.nan
    return result


def upsample_categorical(field: np.ndarray, scale: int) -> np.ndarray:
    """Nearest-neighbour repeat. A class index must never be interpolated.

    Blending biome 9 (taiga) and biome 10 (cold steppe) yields 9.5, which is
    not a classification the simulation ever produced.
    """
    scale = validate_scale(scale)
    source = np.asarray(field)
    if scale == 1:
        return source
    return np.repeat(np.repeat(source, scale, axis=0), scale, axis=1)


def upsample_mask(field: np.ndarray, scale: int, threshold: float = 0.5) -> np.ndarray:
    """Smooth an artwork mask's outline by interpolating, then thresholding.

    This changes the displayed boundary, so use it only for graphical relief.
    Scientific domain masks and class maps must use nearest-neighbour repeat;
    a smoother-looking edge is not evidence of subcell geography.
    """
    scale = validate_scale(scale)
    source = np.asarray(field, dtype=bool)
    if scale == 1:
        return source
    return upsample_continuous(source.astype(np.float32), scale) >= threshold


def level_sign(height: np.ndarray, wet: np.ndarray) -> np.ndarray:
    """How far each cell stands from the water's level, as a share of
    :data:`SHORE_LEVEL_SPAN_M`: positive on ``wet`` cells (their depth),
    negative on dry ones (their height above the water beside them), at
    least :data:`SHORE_LEVEL_FLOOR` and at most 1 either way. ``height`` is
    the ground less the level.

    Resampled bilinearly, its zero is the shore: half way between two cells
    that are both further from the level than the span, so a staircase of
    cells is drawn as the smooth line through its edges' midpoints, and
    nearer the cell whose ground lies nearer the level. The heights alone
    put the shore within a hundredth of a cell of a bank a metre high, along
    the cells' own outline.
    """
    share = -np.asarray(height, dtype=float) / SHORE_LEVEL_SPAN_M
    return np.where(np.asarray(wet, dtype=bool),
                    np.clip(share, SHORE_LEVEL_FLOOR, 1.0),
                    np.clip(share, -1.0, -SHORE_LEVEL_FLOOR))


def _gaussian(field: np.ndarray, sigma: float, *, wrap: bool = True) -> np.ndarray:
    """``field`` smoothed by a Gaussian of ``sigma`` cells, longitude
    wrapping and the polar rows repeated, or all edges repeated when planar."""
    reach = max(1, int(np.ceil(3.0 * sigma)))
    offsets = np.arange(-reach, reach + 1)
    weights = np.exp(-0.5 * (offsets / sigma) ** 2)
    weights /= weights.sum()
    values = np.asarray(field, dtype=float)
    padded = _wrap_pad(values, reach) if wrap else np.pad(values, reach, mode="edge")
    rows, columns = np.shape(field)
    across = sum(w * padded[:, reach + k:reach + k + columns] for k, w in zip(offsets, weights))
    return sum(w * across[reach + k:reach + k + rows] for k, w in zip(offsets, weights))


def shore_sign(height: np.ndarray, wet: np.ndarray, *, wrap: bool = True) -> np.ndarray:
    """:func:`level_sign` smoothed over :data:`SHORE_SMOOTHING_CELLS`, every
    cell kept at least :data:`SHORE_SIGN_MARGIN` on its own side, for
    resampling: its zero is a shore drawn as a curve. ``wrap=False`` is a
    projected map window: its opposite sides never become neighbours."""
    wet = np.asarray(wet, dtype=bool)
    smooth = _gaussian(level_sign(height, wet), SHORE_SMOOTHING_CELLS, wrap=wrap)
    return np.where(wet, np.maximum(smooth, SHORE_SIGN_MARGIN),
                    np.minimum(smooth, -SHORE_SIGN_MARGIN))


def _keep_cells(values: np.ndarray, cells: np.ndarray, drawn: np.ndarray,
                scale: int) -> np.ndarray:
    """``drawn`` (``values > 0`` at ``scale``) with no saved cell lost: a
    cell of ``cells`` none of whose block is drawn keeps the pixel of its
    block where ``values`` is highest, and a cell outside them all of whose
    block is drawn keeps its lowest pixel undrawn."""
    rows, columns = cells.shape
    blocks = values.reshape(rows, scale, columns, scale).transpose(0, 2, 1, 3)
    blocks = blocks.reshape(rows, columns, scale * scale)
    inside = blocks > 0.0
    for lost, pick, value in ((cells & ~inside.any(axis=2), np.argmax, True),
                              (~cells & inside.all(axis=2), np.argmin, False)):
        cell_rows, cell_columns = np.nonzero(lost)
        if not cell_rows.size:
            continue
        index = pick(blocks[cell_rows, cell_columns], axis=1)
        drawn[cell_rows * scale + index // scale,
              cell_columns * scale + index % scale] = value
    return drawn


def _dilate(mask: np.ndarray, steps: int) -> np.ndarray:
    """``mask`` grown ``steps`` cells over its eight neighbours, longitude
    wrapping and the polar rows repeated."""
    out = np.asarray(mask, dtype=bool)
    for _ in range(steps):
        padded = _wrap_pad(out, 1)
        grown = out.copy()
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                grown |= padded[dy:dy + out.shape[0], dx:dx + out.shape[1]]
        out = grown
    return out


def upsample_coast(elevation: np.ndarray, land: np.ndarray, scale: int,
                   inland_sea: np.ndarray | None = None) -> np.ndarray:
    """Land for a denser drawing: where the heights cross the datum.

    The saved land as a mask, resampled and thresholded, can only follow
    the cells' edges: at 2x it was the cells themselves, and every shore
    stepped at the cell size, the shallows' glow with it. The heights,
    signed by the saved land (``sea_basins.land_signed_elevation``, so a
    hollow below the datum stays land), are resampled instead and the coast
    drawn where they cross zero, as the interactive map draws it. No saved cell disappears: a lone island, or a one-cell strait,
    whose cell the curve would miss keeps the pixel of its block that lies
    furthest to its own side.

    An inland sea stands in a hollow: the land round it is often a metre
    above the datum or held there below it, and the heights' zero ran along
    those cells' centres, a stepped outline of facets. Within
    :data:`INLAND_SEA_REACH_CELLS` of an ``inland_sea`` cell (and not as
    near the ocean) its shore is traced from the sea's level as a lake's is
    (:func:`level_sign`).
    """
    scale = validate_scale(scale)
    land = np.asarray(land, dtype=bool)
    if scale == 1:
        return land
    from .sea_basins import land_signed_elevation
    signed = land_signed_elevation(np.asarray(elevation, dtype=float), land)
    # Bilinear, never bicubic: a bicubic lobe dips a hollow kept a metre
    # above the datum below it beside high ground, and opens a false sea.
    heights = upsample_continuous(signed, scale, bounded=True)
    if inland_sea is not None and np.any(inland_sea):
        inland_sea = np.asarray(inland_sea, dtype=bool)
        near = (_dilate(inland_sea, INLAND_SEA_REACH_CELLS)
                & ~_dilate(~land & ~inland_sea, INLAND_SEA_REACH_CELLS))
        if near.any():
            shore = -upsample_continuous(shore_sign(signed, ~land), scale, bounded=True)
            heights = np.where(upsample_categorical(near, scale), shore, heights)
    return _keep_cells(heights, land, heights > 0.0, scale)


def traced_land(elevation: np.ndarray, land: np.ndarray, scale: int,
                radius_km: float) -> np.ndarray:
    """The saved land at ``scale`` with its coast traced from the heights
    (:func:`upsample_coast`), an inland sea's shore from its level, as the
    relief sheets draw it."""
    land = np.asarray(land, dtype=bool)
    inland_sea = None
    if validate_scale(scale) > 1 and not land.all():
        from .sea_basins import sea_basins
        grid = Grid(land.shape[1], land.shape[0], float(radius_km), drawing=True)
        inland_sea = sea_basins(grid, ~land)[0] >= 1
    return upsample_coast(elevation, land, scale, inland_sea=inland_sea)


def upsample_water(elevation: np.ndarray, lake: np.ndarray, salt_pan: np.ndarray,
                   depth: np.ndarray | None, drawn_land: np.ndarray, scale: int,
                   lake_id: np.ndarray | None = None):
    """Lakes and salt pans for a denser drawing: ``(lake, salt_pan, water)``
    native masks to the drawn ones, ``water`` (either) for reclassing the
    lakes' own fields with :func:`classes_on_drawn_side`.

    Resampled as masks, a lake was its cells: a one-cell lake a square, a
    large one a staircase. Each is traced as the coast is, between its
    cells' centres, from the level its water stands at (``depth`` above its
    bed, one level to a lake) against the ground beside it
    (:func:`level_sign`): where the bank is low the water reaches across
    more of the cell beside it, where the edge cell is shallow less. A salt
    pan is a flat dry bed and reads as wholly water.

    Each body of water (``lake_id``; a cell without one on its own) is then
    drawn as large as its cells: its shore is moved, all round it, to the
    line holding its cells' area within :data:`SHORE_AREA_RANGE`, so the
    levels shape a lake and the simulation sizes it, and a one-cell lake is
    a rounded pool about as large as its cell rather than a square or a
    speck. The water stays on the drawn land, and no saved lake cell
    is lost.
    """
    scale = validate_scale(scale)
    lake = np.asarray(lake, dtype=bool)
    salt_pan = np.asarray(salt_pan, dtype=bool)
    if scale == 1 or not (lake | salt_pan).any():
        return (upsample_categorical(lake, scale), upsample_categorical(salt_pan, scale),
                upsample_categorical(lake | salt_pan, scale))
    salt_pan = salt_pan & ~lake
    water = lake | salt_pan
    z = np.asarray(elevation, dtype=float)
    stands = np.zeros(z.shape) if depth is None else np.maximum(np.asarray(depth, dtype=float), 0.0)
    level = np.where(lake, z + stands, np.where(salt_pan, z, np.nan))
    # The level of the water beside each dry cell: the highest of its
    # neighbours', so a bank between two lakes reads the nearer surface.
    padded = _wrap_pad(level, 1)
    beside = np.full(z.shape, np.nan)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            beside = np.fmax(beside, padded[dy:dy + z.shape[0], dx:dx + z.shape[1]])
    height = np.where(water, z - level, z - beside)
    height = np.where(salt_pan, -SHORE_LEVEL_SPAN_M, height)
    height = np.where(np.isnan(height), SHORE_LEVEL_SPAN_M, height)
    values = upsample_continuous(shore_sign(height, water), scale, bounded=True)
    if lake_id is not None:
        values = values - _area_shift(values, water, np.asarray(lake_id), scale)
    drawn = _keep_cells(values, water, values > 0.0, scale) & np.asarray(drawn_land, dtype=bool)
    kind = classes_on_drawn_side(np.where(salt_pan, 2, np.where(lake, 1, 0)).astype(np.int8),
                                 water, drawn, scale)
    return drawn & (kind == 1), drawn & (kind == 2), drawn


def _area_shift(values: np.ndarray, water: np.ndarray, lake_id: np.ndarray,
                scale: int) -> np.ndarray:
    """For each pixel within a cell of ``water``, the threshold on
    ``values`` nearest zero that draws its body of water (the nearest water
    cell's ``lake_id``, or that cell alone without one) within
    :data:`SHORE_AREA_RANGE` of its cells' pixels, and within
    :data:`SHORE_AREA_SHIFT` of zero; zero elsewhere."""
    keys = np.where(water & (lake_id >= 0), lake_id.astype(np.int64),
                    int(max(lake_id.max(), 0)) + 1 + np.arange(water.size).reshape(water.shape))
    keys = np.where(water, keys, -1)
    near = upsample_categorical(_dilate(water, 1), scale)
    pixel_keys = classes_on_drawn_side(keys, water, near, scale)
    zone = np.flatnonzero(near.ravel() & (pixel_keys.ravel() >= 0))
    shift = np.zeros(values.size)
    if not zone.size:
        return shift.reshape(values.shape)
    zone_keys = pixel_keys.ravel()[zone]
    zone_values = values.ravel()[zone]
    order = np.lexsort((-zone_values, zone_keys))
    sorted_keys = zone_keys[order]
    bodies, first, available = np.unique(sorted_keys, return_index=True, return_counts=True)
    cells = np.unique(keys[water], return_counts=True)
    wanted = np.zeros(bodies.size, dtype=np.int64)
    wanted[np.searchsorted(bodies, cells[0])] = cells[1] * scale * scale
    ranked = zone_values[order]

    def drawing(count):
        # The threshold drawing ``count`` of a body's pixels: half way
        # between the last kept and the first left out.
        rank = np.clip(count - 1, 0, available - 1)
        last = ranked[first + rank]
        after = ranked[np.minimum(first + rank + 1, first + available - 1)]
        after = np.where(rank + 1 < available, after, last - 1.0)
        return np.where(count > 0, 0.5 * (last + after), ranked[first] + 1.0)

    low, high = SHORE_AREA_RANGE
    at_least = drawing(np.ceil(low * wanted).astype(np.int64))
    at_most = drawing(np.floor(high * wanted).astype(np.int64))
    threshold = np.clip(np.minimum(np.maximum(0.0, at_most), at_least),
                        -SHORE_AREA_SHIFT, SHORE_AREA_SHIFT)
    shift[zone] = threshold[np.searchsorted(bodies, zone_keys)]
    return shift.reshape(values.shape)


def classes_on_drawn_side(classes: np.ndarray, land: np.ndarray,
                          drawn: np.ndarray, scale: int) -> np.ndarray:
    """Saved classes for a denser drawing whose coast is ``drawn``.

    Repeated cell by cell, a class map gives a pixel the coast moved onto
    the sea (or off it) its cell's class from the other side: a sea class on
    drawn land. Those pixels take the class of the nearest cell around them
    on their drawn side instead; every other pixel keeps its own cell's.
    """
    scale = validate_scale(scale)
    out = upsample_categorical(classes, scale)
    land = np.asarray(land, dtype=bool)
    if scale == 1:
        return out
    moved = drawn != upsample_categorical(land, scale)
    pixel_rows, pixel_columns = np.nonzero(moved)
    if not pixel_rows.size:
        return out
    rows, columns = land.shape
    # Pixel centres in cell coordinates, a cell's centre at a whole number.
    v = (pixel_rows + 0.5) / scale - 0.5
    u = (pixel_columns + 0.5) / scale - 0.5
    base_row = np.rint(v).astype(np.int64)
    base_column = np.rint(u).astype(np.int64)
    side = drawn[pixel_rows, pixel_columns]
    best = np.full(pixel_rows.size, np.inf)
    chosen = out[pixel_rows, pixel_columns].copy()
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            cell_row = np.clip(base_row + dr, 0, rows - 1)
            cell_column = base_column + dc
            distance = (v - cell_row) ** 2 + (u - cell_column) ** 2
            cell_column = np.mod(cell_column, columns)
            match = (land[cell_row, cell_column] == side) & (distance < best)
            chosen[match] = classes[cell_row[match], cell_column[match]]
            best = np.where(match, distance, best)
    out[pixel_rows, pixel_columns] = chosen
    return out


def load_saved_config(world_dir: str):
    from .config import CONFIG, apply_dict_overrides

    path = os.path.join(world_dir, "world_config.json")
    saved = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle) or {}
        except (OSError, ValueError):
            saved = {}
    return apply_dict_overrides(CONFIG, saved), saved


def load_scaled_world(world_dir: str, scale: int = 1, *, need_biomes: bool = False,
                      need_river_courses: bool = True):
    """Return (grid, cfg, elevation, land, hydro, biome_id, canopy) at `scale`.

    Lake and delta fields are always read. Restore the drawn river network
    when the caller will ink its courses.

    Raises FileNotFoundError when the world has no saved numeric archive, which
    is the only honest answer for a legacy or partial project.
    """
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(Text("world_data.npz is required to re-render this world"))

    cfg, saved = load_saved_config(world_dir)
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    with np.load(data_path, allow_pickle=False) as data:
        def field(name, default=None):
            if name in data.files:
                return np.asarray(data[name])
            return default

        elevation = upsample_continuous(
            np.asarray(data["elevation"], dtype=float), scale)
        height, width = elevation.shape
        blank_f = np.zeros((height, width), dtype=float)
        blank_b = np.zeros((height, width), dtype=bool)

        # This path draws relief artwork. The coast is drawn where the
        # heights, signed by the recorded land, cross the datum
        # (``upsample_coast``): smooth for appearance, never a new
        # classification, and imported/nonzero-datum land stays land.
        recorded = field("land")
        # Archives without a land mask defined land as ground above the datum.
        native_land = (np.asarray(recorded, dtype=bool) if recorded is not None
                       else np.asarray(data["elevation"]) > 0.0)
        native_elevation = np.asarray(data["elevation"], dtype=float)
        land = traced_land(native_elevation, native_land, scale,
                           float(saved.get("radius_km", cfg.radius_km)))
        # Lakes and salt pans traced from their water's level, as the coast
        # is; their own classes follow the traced water.
        native_lake = (np.asarray(field("lake"), dtype=bool) if field("lake") is not None
                       else np.zeros(native_land.shape, dtype=bool))
        native_pan = (np.asarray(field("salt_pan"), dtype=bool) if field("salt_pan") is not None
                      else np.zeros(native_land.shape, dtype=bool))
        native_water = native_lake | native_pan
        lake, salt_pan, water = upsample_water(
            native_elevation, native_lake, native_pan, field("lake_depth_m"), land, scale,
            lake_id=field("lake_id"))

        def water_class(name, dtype):
            values = field(name)
            if values is None:
                return None
            return classes_on_drawn_side(values.astype(dtype), native_water, water, scale)

        drainage = field("drainage_km2")
        hydro = SimpleNamespace(
            drainage_km2=(upsample_scientific(drainage.astype(float), scale)
                          if drainage is not None else blank_f),
            is_river=(upsample_mask(field("is_river").astype(bool), scale)
                      if field("is_river") is not None else blank_b),
            lake=lake,
            salt_pan=salt_pan,
            lake_id=water_class("lake_id", np.int32),
            lake_regime_id=water_class("lake_regime_id", np.int8),
            lake_depth_m=(upsample_scientific(
                field("lake_depth_m").astype(float), scale)
                if field("lake_depth_m") is not None else None),
            lake_outlet=(upsample_mask(
                field("lake_outlet").astype(bool), scale)
                if field("lake_outlet") is not None else None),
            lake_nodes=list((summary.get("standing_water") or {}).get(
                "nodes") or []),
            names=summary.get("names") or {},
            land=land,
            rivers=[],
        )

        biome_id = canopy = None
        if need_biomes:
            raw_biome = field("biome_id")
            if raw_biome is None:
                raise KeyError(Text("world_data.npz has no biome_id field for a biome map"))
            biome_id = classes_on_drawn_side(
                raw_biome.astype(np.int64), native_land, land, scale)
            raw_canopy = field("canopy")
            canopy = (upsample_scientific(raw_canopy.astype(float), scale)
                      if raw_canopy is not None else blank_f)
        # Drawn denser, a built island keeps its wall (world/built_islands.py):
        # the sea beside it is the sea floor it stands in, every drawn pixel
        # of its paving stands at its height and is Built ground. The land
        # is drawn smooth between cells as before, which along a platform's
        # cells is the line of their shared edges.
        from .built_islands import walls as _walls
        walls = (None if scale == 1 or recorded is None else
                 _walls(np.asarray(data["elevation"], dtype=float),
                        np.asarray(recorded, dtype=bool), field("biome_id")))
        if walls is not None:
            def nearest(values):
                return upsample_categorical(values, scale)
            elevation, built = walls.stand(
                upsample_continuous(walls.sea_floor, scale), land, nearest)
            if biome_id is not None:
                biome_id = walls.classes(biome_id, land, built, nearest)

    grid = grid_for(saved, width, height, float(saved.get("radius_km", cfg.radius_km)), drawing=True)
    # The original sheet is drawn from the live hydrology object. A scaled
    # sheet is rebuilt later from disk, so its equivalent river geometry must
    # be restored from the persisted graph instead of leaving `rivers=[]` and
    # silently dropping every channel when Map detail changes to 2x-4x.
    # Persisted cell ids and routing fields use the simulation's row stride.
    # Decode there, then scale the finished geometry into the drawing grid.
    # Decoding a 720-wide path at 1440 folds its rows into horizontal streaks.
    simulation_grid = Grid(width // scale, height // scale, grid.radius_km, drawing=True)
    # The deltas the build recorded, drawn where the build drew them; read
    # first, so the whole summary is let go before the rivers are rebuilt.
    from .deltas import attach_saved
    attach_saved(hydro, summary, scale, (simulation_grid.h, simulation_grid.w))
    del summary
    hydro.river_reaches = (
        saved_river_reaches(world_dir, simulation_grid, scale=scale, as_lists=False)
        if need_river_courses else [])
    hydro.drawing_scale = scale
    return grid, cfg, elevation, land, hydro, biome_id, canopy


def scaled_ground_surface(world_dir: str, scale: int = 1) -> np.ndarray | None:
    """The described desert ground (``world.desert_ground``) at ``scale``, or
    None for a world where no region names one."""
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "ground_surface" not in data.files:
            return None
        return upsample_categorical(np.asarray(data["ground_surface"], dtype=np.int64), scale)


def scaled_ice_thickness(world_dir: str, scale: int = 1) -> np.ndarray | None:
    """The ice sheets' thickness above the ground (``world.ice_sheets``) at
    ``scale``, or None for a world saved without it."""
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "ice_thickness_m" not in data.files:
            return None
        return np.maximum(upsample_continuous(data["ice_thickness_m"], scale, bounded=True), 0.0)


def scaled_frozen_sea(world_dir: str, scale: int = 1, land=None) -> np.ndarray | None:
    """The sea that never thaws (``world.sea_ice.frozen_sea_cover``) at
    ``scale``, none of it on ``land``; None when the world has none.

    The 1x sheets wash it to ice; without it here a snowball's frozen ocean
    turned to open water as soon as the map was zoomed in."""
    from .sea_ice import frozen_sea_saved
    cover = frozen_sea_saved(world_dir)
    if cover is None or not np.any(cover):
        return None
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        sea = ~np.asarray(data["land"], dtype=bool)
    # Read over the sea alone, so the coast's land cells do not thin the pack.
    cover = np.nan_to_num(upsample_scientific(cover, scale, valid=sea), nan=0.0)
    if land is not None:
        cover = np.where(np.asarray(land, dtype=bool), 0.0, cover)
    return np.clip(cover, 0.0, 1.0).astype(np.float32)


#: The most pixels an export asks this for: a Sketch world at 4x, and one of
#: 1,440 by 720 cells at 3x (4,320 across, 13 seconds, 1.4 GB). At 4x that
#: one takes 2.5 GB, which a picture is not worth on an ordinary computer.
MAX_PICTURE_PIXELS = 10_000_000


def sharp_source(world_dir: str, source_key: str, max_width: int | None = None) -> str:
    """The clean picture an export is made from: drawn at up to four pixels a
    cell, no wider than it needs (``max_width``).

    The saved sheet has one pixel a cell, so a Sketch world's exports were
    360 pixels across, and one that took "the sharpest copy saved" depended
    on what had been looked at before.
    """
    try:
        with open(os.path.join(world_dir, "world_config.json"), encoding="utf-8") as stream:
            config = json.load(stream)
        width, height = int(config["width"]), int(config["height"])
    except (OSError, KeyError, TypeError, ValueError):
        # A world saved without its settings or size: the picture at the size it has.
        return render_scaled_source(world_dir, source_key, 1)
    wanted = [n for n in SUPPORTED_SCALES if n == 1 or width * height * n * n <= MAX_PICTURE_PIXELS]
    if max_width:
        wanted = [n for n in wanted if n == 1 or width * (n - 1) < max_width]
    return render_scaled_source(world_dir, source_key, wanted[-1])


def render_scaled_source(world_dir: str, source_key: str, scale: int = 1,
                         variant: str | None = None) -> str:
    """Re-render one registered saved-field view at `scale`, and cache it.

    The output lives beside the 1x sheet in ``projection_sources/`` so the
    Regional Lens, the Mercator export and anything else that wants a clean
    uncaptioned base can share one cache.
    """
    source_key = _validate_source(source_key)
    scale = validate_scale(scale)
    variant = validate_view_variant(source_key, variant)
    view_spec = SCALED_VIEW_REGISTRY[source_key]
    from .dynamic_map_controls import seasonal_source_issue
    issue = seasonal_source_issue(world_dir, source_key)
    if issue:
        raise ValueError(issue)
    output_path = _scaled_output_path(world_dir, source_key, scale, variant)
    source_dir = os.path.dirname(output_path)
    os.makedirs(source_dir, exist_ok=True)

    # The Studio HTTP server is threaded. Holding one lock per deterministic
    # output lets simultaneous requests share the first build while unrelated
    # worlds, views, and scales continue in parallel.
    with _scaled_render_lock(output_path):
        for attempt in range(2):
            cache_key = scaled_source_cache_key(
                world_dir, source_key, scale, variant)
            metadata = _read_scaled_metadata(output_path)
            if (os.path.isfile(output_path)
                    and metadata.get("cache_key") == cache_key):
                try:
                    os.utime(_scaled_metadata_path(output_path), None)
                except OSError:
                    pass
                cleanup_scaled_cache(world_dir, preserve=output_path)
                return output_path
            # Drawn before -- in another look, or before the projection
            # changed -- and still kept in the world's render cache.
            if _restore_scaled_drawing(world_dir, source_key, scale, variant,
                                       output_path, cache_key):
                cleanup_scaled_cache(world_dir, preserve=output_path)
                return output_path

            renderer = str(view_spec["renderer"])
            from .presentation import load_presentation
            from .planet_palette import EARTH
            presentation = load_presentation(world_dir)
            map_style = presentation["map_style"]
            shallows = presentation["shallows"]
            rivers = presentation["rivers"]
            palette = presentation.get("planet_palette", EARTH)
            if renderer == "dynamic":
                cfg, saved = load_saved_config(world_dir)
                with np.load(os.path.join(world_dir, "world_data.npz"),
                             allow_pickle=False) as data:
                    base_height, base_width = np.asarray(
                        data["elevation"]).shape
                grid = Grid(
                    base_width * scale, base_height * scale,
                    float(saved.get("radius_km", cfg.radius_km)))
                elevation = land = hydro = biome_id = canopy = None
            else:
                has_landcover = False
                if renderer == "relief":
                    # The graphical style blends the land cover in, and any
                    # style paints a built island's ground in its own colour
                    # (world/built_islands.py), so the biomes are read for those.
                    # The Satellite look takes its ground colour from its own
                    # inputs (world/satellite.py scaled_inputs), so it reads
                    # them only for a built island.
                    from .biomes import BIOME_INDEX
                    with np.load(os.path.join(world_dir, "world_data.npz"),
                                 allow_pickle=False) as data:
                        if "biome_id" in data.files:
                            has_landcover = (map_style == "graphical"
                                             or palette != EARTH or bool(np.any(
                                data["biome_id"] == BIOME_INDEX["built_ground"])))
                grid, cfg, elevation, land, hydro, biome_id, canopy = load_scaled_world(
                    world_dir, scale,
                    need_biomes=(renderer == "biomes" or has_landcover),
                    need_river_courses=rivers)

                # No density draws the 30 degree graticule. It used to be ruled
                # into the 1x sheet only, so a whole-map export carried a grid
                # the author never turned on and the map on screen, drawn
                # denser, did not show. The Grid button over the map is the
                # one grid, and the vector map takes it only when it is on.
                import dataclasses
                cfg = dataclasses.replace(
                    cfg,
                    draw_graticule=False,
                    # Generation-time display controls are already absolute
                    # density controls. Applying them after saved-field scaling
                    # would turn a requested 3x drawing into 9x.
                    data_map_detail_scale=1,
                    data_map_coast_detail=0.0,
                )

            from .render import render_biomes, render_relief
            from .render_studio import honesty, honesty_png_metadata

            honesty_report = honesty(
                grid.w // scale, grid.h // scale, grid.radius_km, grid.w)
            png_metadata = honesty_png_metadata(
                honesty_report,
                f"{source_key} {scale}x dashboard drawing",
                software="CartoVox dashboard renderer",
                extra={
                    "view": source_key,
                    "variant": variant,
                    "scale": scale,
                    "simulation_resolution_unchanged": True,
                },
            )

            fd, temporary_path = tempfile.mkstemp(
                prefix=f".tmp-{os.path.basename(output_path)}-",
                suffix=".png", dir=source_dir)
            os.close(fd)
            try:
                if renderer == "relief":
                    satellite = None
                    if map_style == "satellite":
                        from .satellite import scaled_inputs
                        satellite = scaled_inputs(world_dir, scale,
                                                  seed=int(getattr(cfg, "seed", 0) or 0))
                    render_relief(
                        grid, cfg, elevation, land, hydro, temporary_path,
                        names=hydro.names, pnginfo=png_metadata,
                        map_style=map_style, biome_id=biome_id, canopy=canopy,
                        shallows=shallows,
                        ground_surface=scaled_ground_surface(world_dir, scale),
                        draw_rivers=rivers,
                        ice_thickness=scaled_ice_thickness(world_dir, scale),
                        sea_ice=scaled_frozen_sea(world_dir, scale, land),
                        satellite=satellite, palette=palette)
                elif renderer == "biomes":
                    render_biomes(
                        grid, cfg, elevation, land, hydro, biome_id, canopy,
                        temporary_path, pnginfo=png_metadata, map_style=map_style,
                        ground_surface=scaled_ground_surface(world_dir, scale),
                        draw_rivers=rivers,
                        ice_thickness=scaled_ice_thickness(world_dir, scale),
                        sea_ice=scaled_frozen_sea(world_dir, scale, land), palette=palette)
                else:
                    from world.dynamic_maps import render_dynamic_map
                    body = render_dynamic_map(
                        world_dir, source_key, variant=variant, scale=scale)
                    with Image.open(BytesIO(body)) as image:
                        image.save(
                            temporary_path, format="PNG", compress_level=4,
                            pnginfo=png_metadata)

                # A re-simulation or author-visible config/name edit that
                # lands during the draw invalidates it before publication.
                final_key = scaled_source_cache_key(
                    world_dir, source_key, scale, variant)
                if final_key != cache_key:
                    if attempt == 0:
                        continue
                    raise OSError(
                        "the saved world changed while the scaled map was drawing")

                replace_file(temporary_path, output_path)
                temporary_path = ""
                _write_scaled_metadata(world_dir, source_key, scale, variant,
                                       output_path, cache_key)
                _archive_scaled_drawing(world_dir, output_path, cache_key)
                cleanup_scaled_cache(world_dir, preserve=output_path)
                return output_path
            finally:
                if temporary_path:
                    try:
                        os.unlink(temporary_path)
                    except OSError:
                        pass

    raise OSError("scaled map rendering did not produce an output")


def saved_river_reaches(world_dir: str, grid, *, scale: int = 1, select=None,
                        as_lists: bool = True, memo=None) -> list:
    """Rebuild drawable river reaches from the persisted hydrology graph.

    `hydrology_graph.json` keeps the directed network and, since the graph
    began recording them, every reach's routed cells. From those and the
    saved routing fields the shared river-course model rebuilds the same
    bending course the live simulation drew, so a redrawn sheet, the vector
    sheet and the density redraws all carry rivers rather than straight
    legs between endpoints. A graph without cells walks the saved receiver
    field from start to end instead.

    ``select``, given the saved reaches, returns the ones to rebuild (a
    town plan needs only the few about its town). A reach's course reads
    its neighbours' first and last legs, so a selection that keeps them
    rebuilds each course exactly as the whole graph does.

    Each course (``geometry_xy``) is a list of ``[x, y]`` pairs, or with
    ``as_lists=False`` the read-only (n, 2) array it was drawn as: the same
    numbers, and a map sheet, which only reads them back as arrays, held a
    world's courses as lists at several times the size (60 MB on a
    Standard world).

    ``memo`` (world/river_course.CourseMemo) gives back the courses a build
    has just drawn, where drawing them from the saved files would give the
    same to the bit (:func:`keep_drawn_courses`).
    """
    from .manifest import read_json
    from .river_course import lake_outflow_reaches, walk_receivers
    from .river_display import reach_basin

    scale = validate_scale(scale)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    width, height = int(grid.w), int(grid.h)
    # The fields first: their reading's working planes are gone before the
    # graph is parsed.
    fields = _saved_routing_fields(world_dir, width, height)
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    reaches = graph.get("river_reaches") or []
    if select is not None:
        reaches = select(reaches)
    rebuilt = []
    for reach in reaches:
        start, end = reach.get("start"), reach.get("end")
        if not isinstance(start, dict) or not isinstance(end, dict):
            continue
        try:
            first = (int(start["column"]), int(start["row"]))
            last = (int(end["column"]), int(end["row"]))
        except (KeyError, TypeError, ValueError):
            continue
        if first == last:
            continue
        start_cell = first[1] * width + first[0]
        end_cell = last[1] * width + last[0]
        cells = reach.get("cells")
        if not isinstance(cells, list) or len(cells) < 2:
            receiver = fields.get("receiver")
            budget = max(int(reach.get("cell_count", 0) or 0) * 4, 64)
            cells = (walk_receivers(start_cell, end_cell, receiver, budget,
                                    alternate=fields.get("alternate"),
                                    channel=fields.get("is_river"),
                                    drainage=fields.get("drainage"))
                     if receiver is not None else [start_cell, end_cell])
        path = np.asarray([int(v) for v in cells], dtype=np.int64)
        links = {}
        if "lake_outlet_reach" in reach:
            # Where the water of a lake it enters runs on: a drawing that
            # hides the lake carries the river across it
            # (world/river_display.through_hidden_lakes).
            links = {"lake_outlet_reach": int(reach["lake_outlet_reach"])}
        if reach.get("authored"):
            links["authored"] = True
        rebuilt.append({
            **links,
            "id": int(reach.get("id", len(rebuilt))),
            "upstream_reaches": [int(v) for v in reach.get("upstream_reaches", []) or []],
            "downstream_reach": int(reach.get("downstream_reach", -1)),
            "stream_order": int(reach.get("stream_order", 1)),
            "path": path,
            # What a drawing needs to choose and end its rivers on the
            # simulation's grid (world/river_display.py).
            "path_drainage_km2": (fields["drainage"].reshape(-1)[path]
                                  if "drainage" in fields else None),
            "basin_km2": reach_basin({"path": path}, fields.get("basin")),
            "ends_in_sea": ("land" in fields
                            and not bool(fields["land"].reshape(-1)[path[-1]])),
            "morphology": str(reach.get("morphology", "unknown")),
            "sinuosity_target": float(reach.get("sinuosity_target", 1.0) or 1.0),
            "confinement": float(reach.get("confinement", 0.5) or 0.0),
            "length_km": float(reach.get("length_km", 0.0)),
            "mean_discharge_m3s": float(
                reach.get("mean_discharge_m3s", 0.0)),
            "minimum_discharge_m3s": float(
                reach.get("minimum_discharge_m3s", 0.0)),
            "peak_discharge_m3s": float(
                reach.get("peak_discharge_m3s", 0.0)),
            "bankfull_width_m": float(reach.get("bankfull_width_m", 0.0)),
            "bankfull_depth_m": float(reach.get("bankfull_depth_m", 0.0)),
            "floodplain_width_km": float(
                reach.get("floodplain_width_km", 0.0)),
        })
    # The parsed graph is let go before the courses are drawn, and the
    # routing fields once they are: both were held to the end.
    del graph, reaches
    settings = dict(
        land=fields.get("land"), water=fields.get("water"),
        elevation=fields.get("elevation"), lake=fields.get("lake"),
        flow_angle=fields.get("flow_angle"), dlon_km=getattr(grid, "dlon_km", None),
        dlat_km=float(getattr(grid, "dlat_km", 1.0)),
        meander_scale=float(config.get("channel_meander_scale", 1.0)),
        seed=int(config.get("seed", 0) or 0), receiver=fields.get("channel_receiver"))
    # What finds the lakes whose outflow joins a river part-way along.
    outflow_fields = (fields.get("water"), fields.get("channel_receiver"),
                      fields.get("land"), fields.get("drainage"))
    key = _course_key(rebuilt, width, height, settings)
    # An opening map asks for them from two threads at once, its ground's
    # and its picture's: the second waits for the first's rather than drawing
    # the same rivers beside it (12 s of one core each on a Quick world).
    with _COURSES_LOCK:
        drawing = _COURSES_DRAWING.setdefault(key, threading.Lock())
    try:
        with drawing:
            drawn = _held_courses(key)
            if drawn is None:
                drawn = _kept_courses(world_dir, key, len(rebuilt))
            if drawn is None:
                if memo is None:
                    _draw_saved_courses(rebuilt, width, height, settings)
                else:
                    from .river_course import courses_for_reaches
                    courses_for_reaches(rebuilt, width, height, **settings, memo=memo)
                drawn = _hold_courses(key, rebuilt)
                _keep_courses(world_dir, key, drawn)
    finally:
        with _COURSES_LOCK:
            _COURSES_DRAWING.pop(key, None)
    del fields, settings
    for reach, course in zip(rebuilt, drawn):
        if course is None:
            continue
        geometry, fallback, fallback_legs, crossing, side = course
        # As courses_for_reaches scales a course drawn for a larger sheet.
        reach["geometry_xy"] = geometry * float(scale) if scale != 1 else geometry
        if crossing is not False:
            reach["lake_crossing_xy"] = (crossing * float(scale)
                                         if crossing is not None and scale != 1 else crossing)
        reach["geometry_terrain_fallback"] = fallback
        reach["geometry_terrain_fallback_legs"] = fallback_legs
        for name, lines in side.items():
            reach[name] = [line * float(scale) if scale != 1 else line for line in lines]
    if select is None:
        # A lake no river feeds whose outflow joins a river part-way along
        # drains by a short reach of its own, numbered after the rest
        # (world/river_course.py ``lake_outflow_reaches``). A selection may
        # leave out the reaches that tell a join from a river passing by.
        standing, receiver, ground, drainage = outflow_fields
        rebuilt.extend(lake_outflow_reaches(rebuilt, width, height, standing, receiver,
                                            land=ground, drainage=drainage, scale=float(scale)))
    del outflow_fields
    for reach in rebuilt:
        if as_lists:
            for name in SIDE_CHANNELS:
                if name in reach:
                    reach[name] = [np.asarray(line, dtype=float).tolist() for line in reach[name]]
            reach["geometry_xy"] = [[float(x), float(y)] for x, y in reach["geometry_xy"]]
            if reach.get("lake_crossing_xy") is not None:
                reach["lake_crossing_xy"] = [[float(x), float(y)]
                                             for x, y in reach["lake_crossing_xy"]]
        else:
            reach["geometry_xy"] = np.asarray(reach["geometry_xy"], dtype=float)
            reach["geometry_xy"].setflags(write=False)
    return rebuilt


#: The courses :func:`saved_river_reaches` drew last, by what they were drawn from.
_COURSES: dict = {}
_COURSES_LOCK = threading.Lock()
#: One lock for each set of courses being drawn now.
_COURSES_DRAWING: dict = {}
#: What a drawn reach may carry beside its course, a list of lines each: the
#: side channels of a braided one and its cut-off loops (world/river_course.py).
SIDE_CHANNELS = ("braid_xy", "oxbow_xy")
#: The most course geometry held between calls, bytes.
COURSES_HELD_BYTES = 256 * 1024 * 1024


def _course_batches(rows, workers):
    """Keep a whole network on one worker, in saved order. A shared
    cell also couples two otherwise separate rivers (_river_lines)."""
    by_id = {row["id"]: i for i, row in enumerate(rows)}
    if len(by_id) != len(rows) or -1 in by_id:
        return [rows]
    parent = list(range(len(rows)))

    def root(index):
        while index != parent[index]:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    owner = {}
    for i, row in enumerate(rows):
        for link in (*row["upstream_reaches"], row["downstream_reach"],
                     row.get("lake_outlet_reach", -1)):
            if link in by_id:
                parent[root(by_id[link])] = root(i)
        for cell in row["path"]:
            parent[root(owner.setdefault(int(cell), i))] = root(i)
    sizes = {}
    for i, row in enumerate(rows):
        network = root(i)
        sizes[network] = sizes.get(network, 0) + len(row["path"])
    loads = [0] * workers
    assignment = {}
    for network in sorted(sizes, key=sizes.get, reverse=True):
        worker = loads.index(min(loads))
        assignment[network] = worker
        loads[worker] += sizes[network]
    batches = [[] for _ in range(workers)]
    for i, row in enumerate(rows):
        batches[assignment[root(i)]].append(row)
    return [batch for batch in batches if batch]


def _draw_network(batch, width, height, settings, shores):
    from .river_course import courses_for_reaches
    courses_for_reaches(batch, width, height, **settings, _shores=shores)
    return [{key: row[key] for key in ("geometry_xy", "geometry_terrain_fallback",
                                      "geometry_terrain_fallback_legs", "lake_crossing_xy",
                                      *SIDE_CHANNELS)
             if key in row} for row in batch]


def _course_workers(count, width, height):
    # Budget a process and its terrain planes. Small selections cost
    # less than spawning and passing the terrain to two workers.
    if count < 3000:
        return 1
    import multiprocessing
    import __main__
    if multiprocessing.current_process().daemon or getattr(__main__, "__file__", "") == "<stdin>":
        return 1
    from .continent_generation import worker_count
    return worker_count(min(4, count // 1500), worker_bytes=256 * 1024**2 + 96 * width * height)


def _draw_saved_courses(rows, width, height, settings):
    """Draw independent networks together only on large, cold reads.
    The common lake plan needs to see even channels in other networks."""
    from .river_course import courses_for_reaches, _lake_shore_plan

    workers = _course_workers(len(rows), width, height)
    if workers > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool

        batches = _course_batches(rows, workers)
        if len(batches) > 1:
            standing = settings["water"] if settings["water"] is not None else settings["lake"]
            shores = {} if standing is None else _lake_shore_plan(
                rows, {row["id"]: row for row in rows}, width, height,
                np.asarray(standing, dtype=bool), land=settings["land"], receiver=settings["receiver"])
            local = {k: v for k, v in settings.items() if k != "receiver"}
            try:
                from .generation_performance import start_subworker
                with ProcessPoolExecutor(max_workers=len(batches), initializer=start_subworker,
                                         mp_context=multiprocessing.get_context("spawn")) as pool:
                    tasks = [pool.submit(_draw_network, batch, width, height, local,
                                         [shores.get(id(row)) for row in batch]) for batch in batches]
                    results = [task.result() for task in tasks]
            except (BrokenProcessPool, OSError):
                pass  # No row has been changed. Draw here instead.
            else:
                for batch, drawings in zip(batches, results):
                    for row, drawing in zip(batch, drawings):
                        row.update(drawing)
                return
    courses_for_reaches(rows, width, height, **settings)


def keep_drawn_courses(world_dir: str, grid, memo):
    """Keep a finished build's river courses for its map's first drawing.

    The build has just drawn them (``memo``), and the opening picture, the
    map's ground and its tiles each drew them again from the saved files in
    three processes at once, 3 s of one core apiece on a Quick world. Only a
    course whose cells, values and ground are those the build drew it from is
    taken over; any other is drawn here. The memo that took them, or None
    when the build drew none."""
    from .river_course import CourseMemo
    if memo is None or memo.identity is None or not memo.found:
        return None
    taken = CourseMemo({"identity": memo.identity, "fields": memo.fields, "courses": memo.found})
    saved_river_reaches(world_dir, grid, as_lists=False, memo=taken)
    return taken


def _course_key(rows: list, width: int, height: int, settings: dict) -> str:
    """Everything the river-course model reads, by content.

    The World map's tiles, the large and continent maps, the vector sheets
    and the town plans each rebuild every course of a world from its saved
    graph, and a rebuild that changed no river (a name, a realm, a story)
    rewrites the graph with the same reaches in it: a Full world's courses
    took longer to draw again than the rest of a names-only rebuild. The
    key is each reach as rebuilt from the graph and every field and number
    the model is given, so whatever changes a course changes the key.
    """
    import hashlib
    digest = hashlib.sha256(f"{int(width)}x{int(height)}".encode("ascii"))

    def update(label, value):
        if isinstance(value, np.ndarray):
            value = np.ascontiguousarray(value)
            digest.update(f"|{label}:{value.dtype.str}:{value.shape}|".encode("utf-8"))
            digest.update(value.tobytes())
        else:
            digest.update(f"|{label}={value!r}".encode("utf-8"))

    for name in sorted(settings):
        update(name, settings[name])
    for row in rows:
        digest.update(b"|reach")
        for name in sorted(row):
            update(name, row[name])
    return digest.hexdigest()


def _held_courses(key: str):
    with _COURSES_LOCK:
        return _COURSES.get(key)


def _hold_courses(key: str, rows: list) -> list:
    """Each reach's (course, fallback, fallback legs, lake crossing, side
    channels by name), or None for a reach given no course, kept read-only for the next call with the same key."""
    drawn = []
    size = 0
    for row in rows:
        if "geometry_xy" not in row:
            drawn.append(None)
            continue
        geometry = np.asarray(row["geometry_xy"])
        geometry.setflags(write=False)
        size += geometry.nbytes
        # A reach's crossing of the lake it enters, None where none was
        # found, False for a reach that enters none (world/river_course.py).
        crossing = row.get("lake_crossing_xy", False)
        if crossing is not None and crossing is not False:
            crossing = np.asarray(crossing)
            crossing.setflags(write=False)
            size += crossing.nbytes
        side = {}
        for name in SIDE_CHANNELS:
            if row.get(name):
                side[name] = [np.asarray(line) for line in row[name]]
                for line in side[name]:
                    line.setflags(write=False)
                    size += line.nbytes
        drawn.append((geometry, row["geometry_terrain_fallback"],
                      row["geometry_terrain_fallback_legs"], crossing, side))
    with _COURSES_LOCK:
        _COURSES.clear()
        if size <= COURSES_HELD_BYTES:
            _COURSES[key] = drawn
    return drawn


def _courses_cache_key(key: str) -> str:
    from . import render_cache
    # The app's renderer revision is in it: other code, another drawing.
    return render_cache.key("river-courses", COURSES_FILE_VERSION, key)


#: The layout of the courses kept in a world's render cache.
#: 2: with each reach's side channels, which a map drawn from kept courses
#: had lost.
COURSES_FILE_VERSION = 2


def _keep_courses(world_dir: str, key: str, drawn: list) -> None:
    """Keep ``drawn`` (:func:`_hold_courses`) in the world's render cache, so
    a world opened again after the app restarts does not draw every river
    again: the World map's first sheet waited seconds on its courses.

    One uncompressed archive of plain arrays, never a pickle: every course's
    points end to end with their offsets, each reach's fallback, fallback
    legs and lake crossing (none, or one that enters no lake, by code), and
    its side channels' points, their offsets and the reach each is of."""
    from . import render_cache
    import io
    shapes = [None if row is None else row[0] for row in drawn]
    present = np.array([row is not None for row in drawn], dtype=bool)
    points = [shape for shape in shapes if shape is not None]
    crossings = [row[3] if row is not None and row[3] is not None and row[3] is not False
                 else None for row in drawn]
    crossing_state = np.array([2 if row is None or row[3] is False else
                               (1 if row[3] is None else 0) for row in drawn], dtype=np.int8)
    joined = [value for value in crossings if value is not None]
    sides = {}
    for name in SIDE_CHANNELS:
        rows = [(index, line) for index, row in enumerate(drawn) if row is not None
                for line in row[4].get(name, ())]
        sides[f"{name}_reach"] = np.array([index for index, _line in rows], dtype=np.int64)
        sides[f"{name}_ends"] = np.cumsum([len(line) for _index, line in rows], dtype=np.int64)
        sides[f"{name}_points"] = (np.concatenate([line for _index, line in rows]) if rows
                                   else np.zeros((0, 2))).astype(np.float64)
    buffer = io.BytesIO()
    np.savez(buffer, **sides,
             present=present,
             ends=np.cumsum([len(value) for value in points], dtype=np.int64),
             points=(np.concatenate(points) if points else np.zeros((0, 2))).astype(np.float64),
             fallback=np.array([bool(row[1]) if row is not None else False for row in drawn]),
             fallback_legs=np.array([int(row[2]) if row is not None else 0 for row in drawn],
                                    dtype=np.int64),
             crossing_state=crossing_state,
             crossing_ends=np.cumsum([len(value) for value in joined], dtype=np.int64),
             crossing_points=(np.concatenate(joined) if joined else np.zeros((0, 2))).astype(np.float64))
    render_cache.store(world_dir, _courses_cache_key(key), buffer.getvalue())


def _kept_courses(world_dir: str, key: str, count: int):
    """The courses :func:`_keep_courses` kept for ``key``, held as
    :func:`_hold_courses` holds them, or None."""
    from . import render_cache
    import io
    body = render_cache.lookup(world_dir, _courses_cache_key(key))
    if body is None:
        return None
    try:
        with np.load(io.BytesIO(body), allow_pickle=False) as data:
            present, ends, points = data["present"], data["ends"], data["points"]
            fallback, legs = data["fallback"], data["fallback_legs"]
            state, crossing_ends = data["crossing_state"], data["crossing_ends"]
            crossing_points = data["crossing_points"]
            sides = [{} for _ in range(count)]
            side_bytes = 0
            for name in SIDE_CHANNELS:
                line_points, start = data[f"{name}_points"], 0
                line_points.setflags(write=False)
                side_bytes += line_points.nbytes
                for index, end in zip(data[f"{name}_reach"], data[f"{name}_ends"], strict=True):
                    sides[index].setdefault(name, []).append(line_points[start:end])
                    start = end
    except (OSError, ValueError, KeyError, IndexError, EOFError):
        return None
    if len(present) != count or int(present.sum()) != len(ends):
        return None
    drawn, course, crossed = [], 0, 0
    for index in range(count):
        if not present[index]:
            drawn.append(None)
            continue
        geometry = points[(ends[course - 1] if course else 0):ends[course]]
        geometry.setflags(write=False)
        course += 1
        crossing = False if state[index] == 2 else None
        if state[index] == 0:
            crossing = crossing_points[(crossing_ends[crossed - 1] if crossed else 0):
                                       crossing_ends[crossed]]
            crossing.setflags(write=False)
            crossed += 1
        drawn.append((geometry, bool(fallback[index]), int(legs[index]), crossing, sides[index]))
    with _COURSES_LOCK:
        _COURSES.clear()
        if points.nbytes + crossing_points.nbytes + side_bytes <= COURSES_HELD_BYTES:
            _COURSES[key] = drawn
    return drawn


def _saved_routing_fields(world_dir: str, width: int, height: int) -> dict:
    """The saved fields a rebuilt river course needs, at grid size, if kept."""
    path = os.path.join(world_dir, "world_data.npz")
    out: dict = {}
    if not os.path.isfile(path):
        return out
    try:
        with np.load(path, allow_pickle=False) as data:
            def field(name):
                if name not in data.files:
                    return None
                value = np.asarray(data[name])
                return value if value.shape == (height, width) else None
            land = field("land")
            elevation = field("elevation")
            if elevation is not None:
                out["elevation"] = elevation
            if land is None and elevation is not None:
                land = elevation > 0.0
            if land is not None:
                out["land"] = land.astype(bool, copy=False)
            lake = field("lake")
            if lake is not None:
                out["lake"] = lake.astype(bool, copy=False)
            salt = field("salt_pan")
            water = np.zeros((height, width), dtype=bool)
            if lake is not None:
                water |= lake.astype(bool)
            if salt is not None:
                water |= salt.astype(bool)
            out["water"] = water
            angle = field("flow_angle_rad")
            if angle is not None:
                out["flow_angle"] = angle.astype(float, copy=False)
            channel = field("channel_receiver")
            if channel is not None:
                # Which lake a river drains into, and which river leaves
                # one (world/river_course.py ``_lake_shore_plan``).
                out["channel_receiver"] = channel.astype(np.int64, copy=False)
            receiver = field("flow_receiver_a")
            if receiver is not None:
                out["receiver"] = receiver.astype(np.int64, copy=False)
            alternate = field("flow_receiver_b")
            if alternate is not None:
                out["alternate"] = alternate.astype(np.int64, copy=False)
            is_river = field("is_river")
            if is_river is not None:
                out["is_river"] = is_river.astype(bool, copy=False)
            drainage = field("drainage_km2")
            if drainage is not None:
                out["drainage"] = drainage.astype(float, copy=False)
            basin_id = field("drainage_basin_id")
            if basin_id is not None and drainage is not None:
                from .river_display import basin_field
                out["basin"] = basin_field(basin_id, drainage)
    except (OSError, ValueError):
        return {}
    return out


def render_saved_svg(world_dir: str) -> str:
    """Rebuild `vectors/world_map.svg` from the saved fields.

    Worlds generated before the vector export traced real coastlines carry an
    SVG built from one rectangle per land cell — the raster restated, which
    zooms to crisp squares. Rebuilding from the numeric archive gives them the
    same contour-traced coastline a new world gets, without re-simulating.
    """
    from .export import export_svg

    grid, _cfg, elevation, land, hydro, _biome, _canopy = load_scaled_world(
        world_dir, 1)
    hydro.river_reaches = saved_river_reaches(world_dir, grid)
    civ, fantasy, settle = _saved_places(world_dir, grid)
    return export_svg(
        world_dir, grid, land, hydro, civ, fantasy, settle,
        _saved_names(world_dir), elevation=elevation)


def _saved_places(world_dir: str, grid):
    """The capitals, places of power and roads a redrawn sheet carries.

    A rebuilt SVG used to be drawn with none of them, so a world whose sheet
    was redrawn lost every settlement, road and place of power it had shown
    when it was generated. They are all saved: the capitals and places of
    power in the summary, the roads in the atlas source.
    """
    from types import SimpleNamespace

    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    cradles = [dict(entry) for entry in summary.get("cradles") or []
               if isinstance(entry, dict) and "row" in entry and "col" in entry]
    regions = [dict(entry) for entry in summary.get("places_of_power") or []
               if isinstance(entry, dict)]
    roads = []
    try:
        from .feature_routes import saved_routes
        roads = [np.asarray(route["path"]) for route in saved_routes(
            world_dir, (int(grid.h), int(grid.w))) if route["kind"] == "road"]
    except (OSError, KeyError, ValueError):
        roads = []
    # The author's walls, saved apart from the roads (world/walls.py).
    from .walls import saved_settlement_walls
    return (SimpleNamespace(cradles=cradles), SimpleNamespace(regions=regions),
            SimpleNamespace(roads=roads, **saved_settlement_walls(world_dir)))


def _saved_names(world_dir: str) -> dict:
    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names")
    return names if isinstance(names, dict) else {}


def svg_needs_rebuild(world_dir: str) -> bool:
    """True when the stored SVG predates the contour-traced exporter.

    Detected by content rather than a version stamp: the old exporter emitted
    one <rect> per run of land cells, so a stale file has thousands of them
    where a traced one has exactly one — the ocean background. No world needs
    to have been marked in advance for this to work.
    """
    path = os.path.join(world_dir, "vectors", "world_map.svg")
    if not os.path.isfile(path):
        return True
    try:
        with open(path, encoding="utf-8") as handle:
            head = handle.read(400_000)
    except OSError:
        return True
    return head.count("<rect") > 8
