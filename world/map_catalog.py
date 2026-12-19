"""Describe every rendered world image that CartoVox can present.

The generator intentionally writes human-readable PNG products alongside its
numeric archive.  Keeping the catalogue on the server lets the dashboard show
the complete collection while still reporting missing products honestly for
older or partial worlds.
"""

from __future__ import annotations

import math
import os
import re
import zipfile
from urllib.parse import quote

import numpy as np
from PIL import Image

from .ui_text import Figure, Joined, Text, sidecars
from . import sheet_density
from world.dynamic_map_controls import dynamic_map_spec
from .allocator import release_freed_blocks
from .atlas_projections import ATLAS_PROJECTIONS
from .manifest import read_json, saved_archive
from .map_frame import plate_frame
from .plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME
from .sheet_files import find_sheet, is_sheet, png_name, sheet_name, sheet_stem
from .upsample import (SCALED_RENDER_VERSION, SCALED_SOURCE_DEPENDENCIES,
                       SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY,
                       SUPPORTED_SCALES,
                       dashboard_resolution_contract,
                       scaled_view_required_fields,
                       scaled_view_required_files)


# Schema 36 adds discoverable saved state and county territory maps.
# Schema 37 adds the combined seasonal sailing directions sheet.
# Schema 28 adds saved map palettes and coordinated legend colors.
# Schema 27 adds inspectable coordinate targets for numbered map markers.
# Schema 26 identifies the projection/frame of every map view. Schema 25 adds a reversible sea-level scenario view and its governed
# parameter evidence. Schema 24 adds evidence classes, limitations, and
# provenance-sidecar contracts. Schema 23 adds border-friction/trade-dependence
# maps. Schema 22 adds
# directional seasonal maritime catchments. Schema 21 adds
# floodplain/story-asset exposure. Schema 20 adds the four-
# sample agricultural calendar and limiting-factor views. Schema 19 adds the
# inspectable water-security decision map. Schema 18 adds
# the dedicated landmarks-and-routes planning sheet. Schema 17
# adds a governed contract to every map entry. Schema 16 adds
# labeled/no-label continent and region variants. Schema 15
# adds crust age and igneous provinces. Schema 14 adds selectable
# continuous soil properties. Schema 13 adds
# groundwater bodies. Schema 12 adds annual sea ice and
# potential winter extent. Schema 11 adds
# Köppen climate codes. Schema 10 adds domestication and
# agricultural reach. Schema 9 adds named
# natural regions. Schema 8 advertises every
# field-registry-backed dynamic redraw. Schema 7
# added Render Studio-backed simulation honesty to every resolution
# capability. Schema 6 added the capability shape, schema 5 split the
# illustrated world into named/unlabelled durable products, and schema 4 added
# `geo_frame`.
# Schema 30 says of every view whether its central meridian can be moved.
# Schema 29 adds the geological survey and its optional structural evidence.
# Schema 31 adds Species & varieties, one dynamic view with a species picker.
# Schema 32 adds the `sheet_redraw` density mode: figures, globes and derived
# styles drawn again at a multiple of their own saved size
# (world.sheet_density), and a plain reason on every sheet that has none.
# Schema 33 adds environmental readings and named landmark candidates.
# Schema 34 adds evaporation diagnostics, scenario controls and migration views.
# Schema 35 exposes first-use style rendering and cached/deferred state.
# Schema 38 adds the presentation's `rivers` switch (shown unless the author
# hides them) and the look token's `-norivers` ending.
# Schema 39 adds the Sand seas & dunes view (saved dune fields, crest strokes).
# Schema 40 adds `tasks`, the library's question shortlist (MAP_TASKS).
# Schema 41 adds each view's `search_terms` (MAP_SEARCH_SYNONYMS) and `related`
# maps (MAP_RELATED_FAMILIES).
# Schema 42 adds each view's plain one-line `line` (PLAIN_LINES or its
# shortlist line), shown under its name in the Map layers drawer.
MAP_CATALOG_SCHEMA_VERSION = 42
MAP_CONTRACT_SCHEMA_VERSION = 2
DASHBOARD_RESOLUTION_NOTICE = dashboard_resolution_contract()["notice"]
VECTOR_RESOLUTION_NOTICE = (
    "Vector linework stays sharp at any zoom, but the simulation did not "
    "create coastlines, rivers, settlements, or other features below one "
    "saved simulation cell."
)

PRECIPITATION_BANDS_FILE = "07_precipitation_bands_v1.png"

MAP_GROUPS = (
    {
        "id": "terrain",
        "title": "Terrain & geology",
        "description": "Landform, crust, soils, ice history, and geological potential.",
    },
    {
        "id": "climate",
        "title": "Climate & seasons",
        "description": "Annual climate, seasonal contrasts, and four-season panels.",
    },
    {
        "id": "water_air",
        "title": "Water & atmosphere",
        "description": "Drainage, currents, tides, pressure, and prevailing winds.",
    },
    {
        "id": "life_society",
        "title": "Life & settlement",
        "description": "Biomes, vegetation, settlement suitability, and cultural centres.",
    },
    {
        "id": "cartography",
        "title": "Cartography",
        "description": "Alternate drawing languages for the same simulated world.",
    },
    {
        "id": "atlas",
        "title": "Atlas plates",
        "description": "Illustrated world, continent, and regional sheets.",
    },
    {
        "id": "projections",
        "title": "Projections",
        "description": "Additional projection products already rendered for this world.",
    },
)

#: The questions an author brings to the map library, each answered by a
#: handful of views. The groups above say what a map is made of; these say
#: what it is for, so "where can I farm" does not mean reading 93 titles.
#:
#: A view joins a task by carrying ``"tasks": {task_id: line}`` in its own
#: definition, the line saying in plain words what the view shows. Keeping the
#: membership on the view means a view that is renamed or removed takes its
#: shortlist place with it; tests/test_map_tasks.py holds every task to four
#: to eight views and rejects a tag naming a task that is not here.
MAP_TASKS = (
    {
        "id": "terrain_water",
        "title": "Terrain & water",
        "description": "The shape of the land and where its water runs.",
    },
    {
        "id": "climate",
        "title": "Climate & seasons",
        "description": "How warm and wet each place is, and how the year turns.",
    },
    {
        "id": "life_land",
        "title": "Life & land use",
        "description": "What grows, and where to farm, fish and dig.",
    },
    {
        "id": "peoples",
        "title": "Peoples & borders",
        "description": "Who holds the land, and what they speak and believe.",
    },
    {
        "id": "hazards",
        "title": "Hazards",
        "description": "Where the ground shakes, the water rises or the weather turns dangerous.",
    },
    {
        "id": "travel",
        "title": "Travel & trade",
        "description": "How people and goods would cross land and sea.",
    },
    {
        "id": "story",
        "title": "Story & lore",
        "description": "Named places and scenarios to build a story on.",
    },
    {
        "id": "print",
        "title": "Print & atlas",
        "description": "Finished sheets to print, frame or hand to players.",
    },
)

#: The drawn sheets are made in build_map_catalog rather than defined in
#: STATIC_MAP_VIEWS, so their shortlist places are kept here, by view id.
SHEET_VIEW_TASKS = {
    "atlas_world_named": {"print": "The illustrated world sheet with its names and title"},
    "atlas_world_unlabelled": {"print": "The same sheet without names, for your own lettering"},
    "style_tolkien": {"print": "A warm hand-drawn fantasy sheet"},
    "style_nautical": {"print": "An antique sea chart"},
    "style_modern": {"print": "A clean reference atlas page"},
    "style_ink": {"print": "Black-and-white line art to print or paint over"},
    "vector_sheet": {"print": "Sharp at any size, and opens in Illustrator or Inkscape"},
}


#: One plain line for each view the question shortlist does not already
#: describe (MAP_TASKS lines say the rest), shown under its name in the Map
#: layers drawer: what the map shows, in a map-maker's words rather than the
#: model's. A view with neither reads the first sentence of its description.
PLAIN_LINES = {
    "globes": "The planet seen as a sphere from four sides",
    "tectonics": "The plates the crust is broken into, and how they move",
    "crust_history": "How old the rock is, and where great lava floods spread",
    "soils": "The soil underfoot, from thin rocky ground to black earth",
    "bedrock": "The rock beneath the soil",
    "geological_survey": "A geologist's map of the rock and its faults",
    "rock_types": "The kinds of rock at the surface",
    "rock_families": "Rock made by fire, by layers or by pressure",
    "glacial": "Where ice sheets once lay, and the marks they left",
    "marine_zones": "The sea's living places, from coral shallows to the ice edge",
    "sea_ice": "How far the sea freezes in winter",
    "snow_depth": "How deep the snow lies at its deepest",
    "snow_season": "How many months the snow lies",
    "sea_level_scenario": "The coast if the sea rose or fell",
    "groundwater": "Water held underground, and how easily it is reached",
    "ridge_systems": "Mountain ranges traced as unbroken chains",
    "moisture_provenance": "Whether each place's rain comes from the sea or the land",
    "stream_order": "Rivers ranked from small streams to great rivers",
    "tides": "How far the tide rises and falls on each coast",
    "wind_midwinter": "Pressure and prevailing winds in midwinter",
    "wind_spring": "Pressure and prevailing winds in spring",
    "wind_midsummer": "Pressure and prevailing winds in midsummer",
    "wind_autumn": "Pressure and prevailing winds in autumn",
    "biome_key": "Every biome and its colour on one sheet",
    "biodiversity": "How rich in wild life each place is",
    "uv_exposure": "How strong the midday sun is",
    "seafloor": "The shape of the sea floor: shelves, ridges and trenches",
    "ocean_crust_age": "How old the ocean floor is",
    "rugosity": "How rough or smooth the ground and seabed are",
    "annual_insolation": "How much sunlight each latitude gets in a year",
    "doldrums": "The calm tropical belt where sailing ships stall",
    "dryland_landforms": "Salt pans, canyons, mesas and other dry country",
    "dune_fields": "Sand seas and their dunes",
    "endorheic_basins": "Land whose water never reaches the sea",
    "isotherms": "Average yearly temperature, with a line every 10 °C",
    "mantle_activity": "Hot spots and deep heat beneath the crust",
    "ocean_biodiversity": "Where sea life could feed and gather",
    "annual_evaporation": "How much water the sea and land give up to the air",
    "bioluminescence": "Seas likely to glow at night",
    "biogeographic_regions": "Realms of wild life, parted by sea, mountain and desert",
    "stone_age": "How far early settlers could reach and farm",
    "bronze_age": "Where copper and tin are both within reach",
    "iron_age": "Where farming peoples could reach iron",
    "bird_migration": "Likely flyways between winter and breeding grounds",
    "whale_migration": "Likely whale routes between breeding and feeding seas",
    "waterways": "Rivers, lakes and sea on plain grey land",
    "settlement_distribution": "Where people live, without names",
    "style_political": "Plain white land and blue water to draw on",
    "style_realms": "Realms as they would grow from their first towns",
    "style_grimdark": "A dark, harsh sheet for a grim setting",
    "style_imhof": "Swiss-style shaded relief, warm and cool slopes",
}


def plain_line(view: Mapping[str, Any], task_lines: Mapping[str, str]) -> str:
    """The view's one plain line: its shortlist line, its own, or the first
    sentence of its description."""
    view_id = str(view.get("id") or "")
    line = task_lines.get(view_id) or PLAIN_LINES.get(view_id)
    if line:
        return line
    description = str(view.get("description") or "").strip()
    return re.split(r"(?<=[.!?])\s", description, maxsplit=1)[0].rstrip(".")


def map_tasks(views) -> list[dict]:
    """The question shortlist for one catalogue, in task and definition order.

    Only views the catalogue actually lists are named, so the shortlist can
    never offer a map the full list does not also hold.
    """
    listed = {view.get("id") for view in views}
    lines = {view["id"]: view.get("tasks") or {} for view in STATIC_MAP_VIEWS}
    lines.update(SHEET_VIEW_TASKS)
    tasks = []
    for task in MAP_TASKS:
        rows = [{"id": view_id, "line": tagged[task["id"]]}
                for view_id, tagged in lines.items()
                if task["id"] in tagged and view_id in listed]
        tasks.append({**task, "views": rows})
    return tasks


#: Words an author may search the map list with, each group standing for the
#: others: a view whose title, description or keywords hold any word of a
#: group is found by every word of it, so "rain" finds Annual rainfall and
#: Seasonal rainfall and "earthquake" finds Seismic hazard. Kept to
#: near-synonyms; a loose group would bury the answer in the list.
MAP_SEARCH_SYNONYMS = (
    ("rain", "rainfall", "precipitation", "wet", "wettest"),
    ("height", "elevation", "altitude", "relief", "topography", "hypsometric"),
    ("depth", "bathymetry", "seabed", "seafloor", "sea floor", "ocean floor"),
    ("earthquake", "quake", "seismic", "fault", "tremor"),
    ("temperature", "heat", "warm", "cold", "isotherm", "climate"),
    ("river", "rivers", "stream", "drainage", "watershed", "catchment", "basin"),
    ("farm", "farming", "crop", "crops", "agriculture", "agricultural", "harvest", "fertile", "fertility"),
    ("border", "borders", "nation", "nations", "kingdom", "kingdoms", "country",
     "countries", "realm", "realms", "territory", "territories", "political"),
    ("language", "languages", "tongue", "tongues", "speech"),
    ("faith", "faiths", "religion", "religions", "belief", "gods"),
    ("ice", "glacier", "glacial", "frozen", "snow", "permafrost"),
    ("wind", "winds", "breeze", "pressure", "trade winds"),
    ("desert", "deserts", "dry", "arid", "aridity", "drought", "dune", "dunes"),
    ("volcano", "volcanoes", "volcanic", "lava", "eruption", "geothermal"),
    ("rock", "rocks", "geology", "geological", "stone", "bedrock", "lithology"),
    ("ore", "ores", "metal", "metals", "mining", "mine", "resource", "resources", "mineral", "minerals"),
    ("forest", "forests", "tree", "trees", "woodland", "jungle", "vegetation", "canopy"),
    ("animal", "animals", "wildlife", "creature", "creatures", "fauna", "species", "biodiversity"),
    ("storm", "storms", "hurricane", "typhoon", "cyclone", "cyclones", "tornado", "tornadoes"),
    ("sun", "sunlight", "solar", "insolation", "uv", "ultraviolet"),
    ("trade", "route", "routes", "road", "roads", "travel", "caravan"),
    ("ship", "ships", "shipping", "sailing", "port", "ports", "harbour", "maritime", "sea lanes"),
    ("city", "cities", "town", "towns", "settlement", "settlements", "village", "villages"),
    ("flood", "floods", "flooding", "floodplain", "tsunami", "sea level"),
    ("cave", "caves", "cavern", "karst", "sinkhole", "sinkholes"),
    ("underworld", "underdark", "subterranean", "underground", "tunnels", "deep roads"),
    ("plate", "plates", "tectonic", "tectonics", "crust", "mantle", "rift"),
    ("season", "seasons", "seasonal", "monsoon", "winter", "summer"),
)

#: Views that answer neighbouring questions, each tuple one family in the
#: order its members are worth opening next. A view's related maps are the
#: other members of its families (tests/test_map_related.py holds every id
#: to a real view).
MAP_RELATED_FAMILIES = (
    ("temperature", "isotherms", "seasonal_temperature", "seasonal_range", "koppen", "snow_season"),
    ("precipitation", "seasonal_precipitation", "aridity", "moisture_provenance",
     "annual_evaporation", "monsoon", "koppen"),
    ("drainage", "drainage_basins", "stream_order", "river_regimes", "lake_regimes",
     "endorheic_basins", "waterways", "floodplain_exposure"),
    ("water_security", "groundwater", "river_regimes", "aridity"),
    ("wind_midwinter", "wind_spring", "wind_midsummer", "wind_autumn", "doldrums",
     "sailing_chart", "currents"),
    ("bathymetry", "seafloor", "marine_zones", "fisheries", "ocean_biodiversity",
     "bioluminescence", "sea_ice", "tides", "currents"),
    ("coastal_landforms", "tides", "sea_level_scenario", "tsunami_exposure"),
    ("sea_ice", "snow_depth", "snow_season", "glacial"),
    ("bedrock", "geological_survey", "rock_types", "rock_families", "crust_history",
     "ocean_crust_age", "tectonics", "mantle_activity"),
    ("seismic_hazard", "tsunami_exposure", "volcanoes", "tropical_cyclones",
     "storm_climate", "floodplain_exposure"),
    ("relief", "natural_colour", "rugosity", "ridge_systems", "natural_regions", "landmark_sites"),
    ("dryland_landforms", "dune_fields", "aridity", "endorheic_basins"),
    ("karst", "underworld", "rock_types", "bedrock"),
    ("underworld", "karst", "volcanoes", "groundwater"),
    ("resources", "mantle_activity", "bronze_age", "iron_age"),
    ("soils", "soil_properties", "agricultural_calendar", "domestication", "species_ranges"),
    ("biomes", "vegetation_types", "biodiversity", "biogeographic_regions", "species_ranges",
     "natural_colour", "biome_key"),
    ("annual_insolation", "uv_exposure", "temperature"),
    ("realms", "states", "counties", "languages", "faiths", "spheres_of_influence",
     "border_trade", "style_realms"),
    ("human_migration", "stone_age", "bronze_age", "iron_age", "domestication"),
    ("civilization", "settlement_distribution", "landmarks_routes", "maritime_accessibility",
     "border_trade"),
    ("bird_migration", "whale_migration", "species_ranges"),
)

#: How many related maps a view offers.
RELATED_VIEW_LIMIT = 6


def _search_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def search_terms(view: Mapping[str, Any]) -> str:
    """The synonyms a view answers to beyond its own words (MAP_SEARCH_SYNONYMS).

    Only words the view does not already say are added; the map list
    searches them together with the title, description and keywords."""
    own = " ".join(str(view.get(key) or "") for key in ("title", "description", "keywords")).lower()
    words = _search_words(own)
    added = []
    for group in MAP_SEARCH_SYNONYMS:
        if any((term in own) if " " in term else (term in words) for term in group):
            added.extend(term for term in group
                         if term not in added and not ((term in own) if " " in term else (term in words)))
    return " ".join(added)


def related_views(view_id: str, available: set[str]) -> list[str]:
    """The maps worth opening after ``view_id``, from its families, in order."""
    related = []
    for family in MAP_RELATED_FAMILIES:
        if view_id not in family:
            continue
        for other in family:
            if other != view_id and other in available and other not in related:
                related.append(other)
    return related[:RELATED_VIEW_LIMIT]


#: The map groups whose sheets may have their central meridian moved.
#:
#: Turning a sheet re-draws it about a different meridian, so it means
#: something only where the sheet is a plain drawing of the simulated grid.
#: An atlas plate carries a frame, a border and lettering laid out for the
#: sheet it was drawn on; a cartography sheet is a drawing language rather
#: than a projection of the grid; a projections entry is already a finished
#: product at its own meridian. Turning any of those tears the furniture off
#: the map, so they are not offered it.
TURNABLE_MAP_GROUPS = frozenset(
    {"terrain", "climate", "water_air", "life_society"})


def turnable_view(view: Mapping[str, Any]) -> bool:
    """Can this sheet be re-drawn about a different central meridian?

    The same test that decides whether the world's presentation projection
    reaches a sheet at all -- a whole-world drawing, not framed to a window,
    not already a projection product -- narrowed to the groups above. A sheet
    no projection reaches cannot be re-projected about a new meridian either.
    """
    if view.get("group") not in TURNABLE_MAP_GROUPS:
        return False
    if str(view.get("layout") or "world-map") != "world-map":
        return False
    # Not `_projection_id`: by the time this runs the loop above has set it on
    # every sheet the presentation projection reaches, which is the opposite
    # of the set meant here. A pre-rendered projection product is excluded by
    # its group and its layout already.
    if view.get("id") == "vector_sheet":
        return False
    # A sheet framed to a window shows part of the world, so there is no
    # meridian of its own to move.
    framed = bool(view.get("_framed") or view.get("geo_frame"))
    return not (framed and not view.get("dynamic"))


MAP_EVIDENCE_CLASSES = (
    {
        "id": "simulated_field", "label": "Measured in your world",
        "description": (
            "A value your world's own weather, water and ground worked out "
            "and saved."),
    },
    {
        "id": "deterministic_derivative",
        "label": "Worked out from your world",
        "description": (
            "Read the same way every time from what your world saved, such "
            "as a climate type from its warmth and rain."),
    },
    {
        "id": "proxy", "label": "A rough estimate",
        "description": (
            "A comparison to help you plan, built from what can be measured; "
            "not a forecast."),
    },
    {
        "id": "heuristic", "label": "A reasoned guess",
        "description": (
            "A rule of thumb applied to what your world saved; useful, but "
            "not something the world measured."),
    },
    {
        "id": "render_only_detail", "label": "Drawing only",
        "description": (
            "A way of drawing what is already there; it adds no new "
            "geography."),
    },
    {
        "id": "authored_override", "label": "Your own edits",
        "description": (
            "What you wrote or drew, kept apart from what the world made."),
    },
    {
        "id": "scenario", "label": "What-if preview",
        "description": (
            "A what-if you can undo, kept apart from your world until you "
            "keep it."),
    },
)

MAP_EVIDENCE_CLASS_BY_ID = {
    "relief": "simulated_field",
    "sea_level_scenario": "scenario",
    "globes": "render_only_detail",
    "tectonics": "simulated_field",
    "crust_history": "simulated_field",
    "soils": "deterministic_derivative",
    "soil_properties": "deterministic_derivative",
    "bedrock": "deterministic_derivative",
    "geological_survey": "deterministic_derivative",
    "rock_types": "heuristic", "rock_families": "heuristic",
    "glacial": "simulated_field",
    "resources": "proxy",
    "natural_regions": "heuristic",
    "temperature": "simulated_field",
    "precipitation": "simulated_field",
    "seasonal_range": "deterministic_derivative",
    "aridity": "deterministic_derivative",
    "koppen": "deterministic_derivative",
    "sea_ice": "deterministic_derivative",
    "marine_zones": "heuristic",
    "fisheries": "proxy",
    "seasonal_temperature": "simulated_field",
    "seasonal_precipitation": "simulated_field",
    "drainage": "simulated_field",
    "drainage_basins": "deterministic_derivative",
    "groundwater": "simulated_field",
    "water_security": "proxy",
    "moisture_provenance": "deterministic_derivative",
    "ridge_systems": "deterministic_derivative",
    "stream_order": "deterministic_derivative",
    "floodplain_exposure": "proxy",
    "river_regimes": "deterministic_derivative",
    "lake_regimes": "deterministic_derivative",
    "currents": "simulated_field",
    "sailing_chart": "render_only_detail",
    "tides": "simulated_field",
    "maritime_accessibility": "proxy",
    "wind_midwinter": "simulated_field",
    "wind_spring": "simulated_field",
    "wind_midsummer": "simulated_field",
    "wind_autumn": "simulated_field",
    "biomes": "deterministic_derivative",
    "realms": "heuristic",
    "states": "heuristic",
    "counties": "heuristic",
    "border_trade": "proxy",
    "biome_key": "render_only_detail",
    "civilization": "heuristic",
    "landmarks_routes": "authored_override",
    "domestication": "heuristic",
    "agricultural_calendar": "proxy",
    "species_ranges": "proxy",
    "seismic_hazard": "heuristic",
    "tsunami_exposure": "heuristic",
    "snow_depth": "deterministic_derivative",
    "snow_season": "deterministic_derivative",
    "monsoon": "deterministic_derivative",
    "tropical_cyclones": "heuristic",
    "storm_climate": "heuristic",
    "vegetation_types": "heuristic",
    "biodiversity": "heuristic",
    "uv_exposure": "heuristic",
    "languages": "heuristic",
    "faiths": "heuristic",
    "volcanoes": "heuristic",
    "karst": "heuristic",
    "coastal_landforms": "heuristic",
}

EVIDENCE_CLASS_LIMITATIONS = {
    "simulated_field": (
        "Saved at the simulation grid scale; detail below one cell is not simulated."),
    "deterministic_derivative": (
        "Reproducible from saved fields, but classification thresholds remain model choices rather than observations."),
    "proxy": (
        "Comparative authoring aid; it does not predict real events or quantities beyond its named inputs."),
    "heuristic": (
        "A structured plausibility rule, not an observation or an inevitable historical outcome."),
    "render_only_detail": (
        "Changes presentation only; it adds no geography or evidence below the saved simulation grid."),
    "authored_override": (
        "Includes author-owned state; authored claims are preserved separately from simulation evidence."),
    "scenario": (
        "A reversible what-if result; it does not alter the canonical world until explicitly adopted."),
}

MAP_SPECIFIC_LIMITATIONS = {
    "biomes": "Ecological interpretations of modeled climate and terrain, not observed vegetation. Prairie classes refine already open hosts; fire, grazing and grass height are not simulated. Flooded grassland indicates seasonal inundation potential, not measured flood duration. Saved older biome classes remain unchanged until a rebuild.",
    "sailing_chart": (
        "Four saved seasonal wind samples at their saved (possibly coarser) grid; "
        "currents are annual relative vectors, not knots. Sea lanes are mapped "
        "connections, not verified navigation or travel times. Tides, local "
        "shoals, storms and seasonal ice are not resolved on this chart."),
    "rock_types": "Named rock candidates refine broad provinces using a seeded field; no surveyed formations, stratigraphy or metamorphic grade. Materials are possibilities, not reserves.",
    "rock_families": "Modelled bedrock families and author choices; sediment and present-ice overlays are independent of bedrock. Roughness is a separate terrain measurement.",
    "geological_survey": (
        "Broad parent-material provinces and modelled tectonic boundaries; "
        "no surveyed faults, formation stratigraphy, or depositional ages."),
    "sea_level_scenario": (
        "Only the coastline is reclassified from saved elevation; climate, "
        "rivers, lakes, settlements, routes, realms, and ecology are not "
        "re-simulated in this preview."),
    "resources": "Geological prospectivity is not a discovered, proven or economic reserve.",
    "natural_regions": "Regional classes summarize grid-scale terrain and climate; they are not local surveys.",
    "precipitation": "Annual climatology is not a weather or storm forecast.",
    "sea_ice": "Thermal sea-ice classification is not a dynamic ice forecast or navigation product.",
    "marine_zones": "Zones are read from depth, surface temperature, currents and tides; there is no simulated marine ecology, light or nutrient chemistry.",
    "fisheries": "A relative index of where nutrients meet light; not a stock assessment, catch estimate or season.",
    "water_security": "The index is not a drought forecast, yield estimate, or infrastructure model.",
    "ridge_systems": "Centerlines describe solved relief and boundary evidence; provenance classes are heuristics, not a unique tectonic history.",
    "moisture_provenance": "Source shares follow the climatological moisture-proxy solver; the unresolved share is a numerical-transport signal, not a claim of impossible geography.",
    "floodplain_exposure": "No return period, flood depth, defenses, damage, or casualty model is implied.",
    "currents": "Direction and relative strength, normalized within this world; not calibrated speed in m/s or an operational ocean forecast.",
    "tides": "Comparative tidal range is not a harbor prediction or navigation table.",
    "maritime_accessibility": "Sailing catchments are not nautical charts, vessel forecasts, cargo, or port throughput.",
    "realms": "Territory growth does not imply hostility, legitimacy, governance quality, or fixed borders.",
    "states": "Saved first-level political divisions within realms; their titles and names follow the author's Political hierarchy settings.",
    "counties": "Saved second-level political divisions within states or provinces; undivided land does not imply a county government.",
    "border_trade": "The proxy does not predict conflict, trade volume, prosperity, prices, or state behavior.",
    "civilization": "Settlement suitability and generated centres are not population or prosperity estimates.",
    "landmarks_routes": "Generated routes and author landmarks do not imply observed traffic or historical fact.",
    "domestication": "Modelled crop packages and spread ancestry are not a historical reconstruction.",
    "agricultural_calendar": "Four seasonal samples are not a monthly calendar, crop yield, or farm forecast.",
    "seismic_hazard": "Relative hazard from modelled plate seams; no fault catalogue, magnitudes or return periods.",
    "tsunami_exposure": "Relative exposure; no wave heights, run-up or warning times.",
    "snow_depth": "Read from four solved seasons; a single storm's snowfall is not modelled.",
    "snow_season": "Months are interpolated between four solved seasons.",
    "monsoon": "Solstice rain swing per local day, with four-season rainfall share; onset dates are not modelled.",
    "tropical_cyclones": "Counts from 32 seeded years of the weather-year storm model; not a forecast.",
    "storm_climate": "Relative likelihood from stated rules; no storm is simulated.",
    "vegetation_types": "Biomes split by climate thresholds; not a survey of species or stand ages.",
    "biodiversity": "Counts the app's wild species and crop ancestors; not a census of life.",
    "uv_exposure": "A rule over sun height and saved climate; assumes Earth-like ozone and a Sun-like spectrum. New worlds use a reference-year seasonal snow reflection proxy; older worlds use end storage for every season. Neither is measured albedo or glacier age.",
    "languages": "Families follow realm borders; dialects, scripts and minority tongues are the author's.",
    "faiths": "Only faiths the lore records; a generated world asks the question rather than invent one.",
    "volcanoes": "Sites and states are read from plate boundaries, rock and relief; no eruption is simulated and water temperatures are estimates.",
    "karst": "Potential from rock, rain, permeability and relief; caves are placed, not surveyed.",
    "coastal_landforms": "Read from the saved shore and what waves, ice and the rising sea did to it, at grid scale.",
    "species_ranges": "Habitat envelopes from annual climate, soil, relief and rivers (sea species: depth, sea temperature and the fisheries index); not a census of where a species lives, nor a yield or herd-size forecast.",
}


from .environment_maps import CATALOG_VIEWS as ENVIRONMENT_VIEWS, BY_ID as ENVIRONMENT_BY_ID

MAP_EVIDENCE_CLASS_BY_ID.update({key: row["evidence"] for key, row in ENVIRONMENT_BY_ID.items()})
MAP_SPECIFIC_LIMITATIONS.update({key: row["limitation"] for key, row in ENVIRONMENT_BY_ID.items()})
MAP_EVIDENCE_CLASS_BY_ID["landmark_sites"] = "heuristic"
MAP_EVIDENCE_CLASS_BY_ID["underworld"] = "heuristic"
MAP_SPECIFIC_LIMITATIONS["underworld"] = (
    "Read from the saved rock, karst, rifts, heat, aquifers and drainage at grid scale; "
    "caverns, tunnels and portals are placed by rules, not surveyed.")
MAP_EVIDENCE_CLASS_BY_ID["natural_colour"] = "heuristic"
MAP_SPECIFIC_LIMITATIONS["natural_colour"] = (
    "Illustrative colours from saved terrain, biomes and canopy, not satellite observations. "
    "Vegetation dormancy and seasonal water freezing are temperature proxies. "
    "Saved snow reflection is not measured albedo; older worlds use fixed year-end snow "
    "or permanent ice biomes and expose only seasons with saved temperature evidence.")
MAP_SPECIFIC_LIMITATIONS["landmark_sites"] = "Prominent peaks and water-site candidates at grid scale. River drops do not resolve individual waterfalls; groundwater salinity and potability are unknown."

STATIC_MAP_VIEWS = (
    {
        "id": "natural_colour", "group": "terrain", "title": "Natural colour",
        "filename": "__dynamic_natural_colour.png", "inspectable": True,
        "description": "A natural-colour terrain view with saved vegetation, rivers, lakes, snow and ice. Choose annual or an available saved season.",
        "tasks": {
            "terrain_water": "The land as it would look from above, forests and snow included",
        },
    },
    {
        "id": "relief", "group": "terrain", "title": "Physical relief",
        "filename": "01_relief.png", "inspectable": True,
        "description": "Hypsometric elevation, shaded relief, rivers, lakes, and coastlines.",
        "tasks": {
            "terrain_water": "How high the land stands, with its rivers, lakes and coasts",
        },
    },
    {
        "id": "globes", "group": "terrain", "title": "Four globe views",
        "filename": "03_globes.png", "layout": "composite",
        "description": "Four orthographic views for judging the planet as a sphere.",
    },
    {
        "id": "tectonics", "group": "terrain", "title": "Tectonic plates",
        "filename": "04_tectonics.png", "inspectable": True, "framed": True,
        "description": "Plate mosaic, motion vectors, and divergent, convergent, and transform boundaries.",
    },
    {
        "id": "crust_history", "group": "terrain",
        "title": "Crust age & igneous provinces",
        "filename": "__dynamic_crust_history.png", "inspectable": True,
        "description": "Compare the age of exposed crust with the footprints of plume-head flood-basalt events.",
    },
    {
        "id": "soils", "group": "terrain", "title": "Soils",
        "filename": "17_soils.png", "inspectable": True, "legend": "soils",
        "description": "The soil that covers each place, from thin rocky ground and acid podzols to black grassland earth, peat and permafrost.",
    },
    {
        "id": "soil_properties", "group": "terrain",
        "title": "Soil properties",
        "filename": "__dynamic_soil_properties.png", "inspectable": True,
        "description": "How fertile, deep, well drained, stony and rich in organic matter each place's soil is, one property at a time.",
        "tasks": {
            "life_land": "Fertile, deep and well-drained ground for farming",
        },
    },
    {
        "id": "bedrock", "group": "terrain", "title": "Bedrock",
        "filename": "17_bedrock.png", "inspectable": True,
        "description": "The rock beneath each place: ancient shields, sedimentary basins, mountain belts, volcanic belts, rifts and carbonate platforms.",
    },
    {
        "id": "geological_survey", "group": "terrain", "title": "Geological survey",
        "filename": "__dynamic_geological_survey.png", "inspectable": True,
        "description": "Survey-style bedrock colors, unit codes, contacts, and saved tectonic boundaries. Broad modelled provinces, not surveyed formations or depositional ages.",
    },
    {
        "id": "rock_types", "group": "terrain", "title": "Rock types",
        "filename": "__dynamic_rock_types.png", "inspectable": True,
        "description": "Named bedrock candidates with independent sediment and present-ice overlays. Inspect a cell to author rock regions.",
        "keywords": "lithology geology granite limestone marble sediments ice quarry stone",
    },
    {
        "id": "rock_families", "group": "terrain", "title": "Rock families",
        "filename": "__dynamic_rock_families.png", "inspectable": True,
        "description": "Igneous, sedimentary and metamorphic bedrock, including beneath marine sediments. Roughness remains a separate map.",
        "keywords": "lithology geology granite limestone marble sediments ice quarry stone",
    },
    {
        "id": "glacial", "group": "terrain", "title": "Glacial legacy",
        "filename": "18_glacial_legacy.png", "inspectable": True, "framed": True,
        "description": "Maximum reconstructed cold-phase ice influence and inherited terrain signal.",
    },
    {
        "id": "resources", "group": "terrain", "title": "Resource prospectivity",
        "filename": "19_resources.png", "inspectable": True, "legend": "resources",
        "description": "The strongest geological resource province, shaded by relative prospectivity.",
        "tasks": {
            "life_land": "Where metals, stone and other resources are likely",
        },
    },
    {
        "id": "volcanoes", "group": "terrain", "title": "Volcanoes & hot springs",
        "filename": "__dynamic_volcanoes.png", "inspectable": True,
        "description": "Volcanoes by state, geysers, hot springs and sea-floor vents.",
        "keywords": "volcano active eruption geyser hot spring thermal baths "
                    "hydrothermal vent black smoker cold seep seamount caldera",
        "tasks": {
            "hazards": "Active and dormant volcanoes, geysers and hot springs",
        },
    },
    {
        "id": "karst", "group": "terrain", "title": "Karst & caves",
        "filename": "__dynamic_karst.png", "inspectable": True,
        "description": "Where limestone dissolves into sinkholes and caves, with named cave systems.",
        "tasks": {
            "story": "Sinkholes and named cave systems",
        },
    },
    {
        "id": "coastal_landforms", "group": "terrain", "title": "Coastal landforms",
        "filename": "__dynamic_coastal_landforms.png", "inspectable": True,
        "description": "Named fjords, estuaries, headlands, cliffs, isthmuses, island arcs and other coastal landforms.",
        "keywords": "fjord sound lagoon barrier cay atoll ria drowned valley estuary firth "
                    "headland cape sea cliffs stacks isthmus island arc spit reef coral",
        "tasks": {
            "terrain_water": "Named fjords, estuaries, cliffs and other coasts",
        },
    },
    {
        "id": "natural_regions", "group": "terrain",
        "title": "Natural regions",
        "filename": "__dynamic_natural_regions.png", "inspectable": True,
        "description": "Named contiguous landscapes derived from landform and climate character, with regional boundaries and river corridors.",
        "tasks": {
            "story": "Named landscapes and the borders between them",
        },
    },
    {
        "id": "seismic_hazard", "group": "terrain", "title": "Seismic hazard",
        "filename": "__dynamic_seismic_hazard.png", "inspectable": True,
        "description": "Earthquake hazard from plate seams, with shallow, intermediate and deep focal zones.",
        "tasks": {
            "hazards": "Where earthquakes strike along the plate seams",
        },
    },
    {
        "id": "tsunami_exposure", "group": "terrain",
        "title": "Tsunami exposure",
        "filename": "__dynamic_tsunami_exposure.png", "inspectable": True,
        "description": "Low coasts that open sea links to subduction and island-arc seams.",
        "tasks": {
            "hazards": "Low coasts open to tsunamis",
        },
    },
    {
        "id": "temperature", "group": "climate", "title": "Annual temperature",
        "filename": "06_temperature_annual.png", "inspectable": True, "framed": True,
        "description": "Mean annual surface temperature in degrees Celsius.",
        "tasks": {
            "climate": "How warm each place is, averaged over the year",
        },
    },
    {
        "id": "precipitation", "group": "climate", "title": "Annual rainfall",
        "filenames": ("07_precipitation_bands_v1.png", "07_precipitation_annual.png"),
        "inspectable": True, "legend": "precipitation", "framed": True,
        "description": "Fixed physical rainfall bands that make wet zones and rain shadows easy to compare.",
        "tasks": {
            "climate": "How much rain falls in a year, and where the rain shadows lie",
        },
    },
    {
        "id": "seasonal_range", "group": "climate", "title": "Seasonal range",
        "filename": "08_seasonal_range.png", "inspectable": True, "framed": True,
        "description": "Temperature difference between the locally coldest and warmest seasons.",
        "tasks": {
            "climate": "How far summer and winter temperatures differ",
        },
    },
    {
        "id": "aridity", "group": "climate", "title": "Aridity",
        "filename": "09_aridity.png", "inspectable": True, "framed": True,
        "description": "Precipitation relative to the Köppen dryness threshold; values below one are dry.",
        "tasks": {
            "climate": "Where the land is dry enough for desert or steppe",
        },
    },
    {
        "id": "koppen", "group": "climate",
        "title": "Köppen climate classification",
        "filename": "__dynamic_koppen.png", "inspectable": True,
        "description": "Conventional Köppen-Geiger codes using saved annual and extreme temperatures, the exact dry threshold, and CartoVox's four solved rainfall seasons.",
        "tasks": {
            "climate": "Climate types by the standard Köppen codes",
        },
    },
    {
        "id": "marine_zones", "group": "water_air",
        "title": "Marine zones",
        "filename": "__dynamic_marine_zones.png", "inspectable": True,
        "keywords": "ocean habitat reef kelp hydrothermal vent black smoker cold seep",
        "description": "The sea as a living place: warm coral shallows, cold kelp coasts, tidal flats, upwelling coasts, sunlit shelf seas, the polar ice edge, warm and cool open ocean, and the deep trenches. Read from depth, surface temperature, currents and tides.",
    },
    {
        "id": "fisheries", "group": "water_air",
        "title": "Fisheries & ocean food",
        "filename": "__dynamic_fisheries.png", "inspectable": True,
        "description": "Where the sea is rich enough to fish: shallow shelves that keep nutrients in the light, coasts where cold water wells up, and the plumes of great rivers. Warm, deep open ocean is a blue desert.",
        "tasks": {
            "life_land": "Where the sea is rich enough to fish",
        },
    },
    {
        "id": "sea_ice", "group": "climate",
        "title": "Sea ice & winter extent",
        "filename": "__dynamic_sea_ice.png", "inspectable": True,
        "description": "The freezing boundary, plus the annual ice cap inside it. The fringe comes from the coldest-phase temperature, which carries the ocean-current signal, so it bends with warm and cold currents. The inner annual cover is the solver's albedo field, solved before ocean heat transport, so its edges follow latitude. This is not a seasonal ice-dynamics simulation.",
    },
    {
        "id": "snow_depth", "group": "climate", "title": "Snow depth",
        "filename": "__dynamic_snow_depth.png", "inspectable": True,
        "description": "Peak seasonal snow depth, from the hydrology's own snow rule.",
    },
    {
        "id": "snow_season", "group": "climate", "title": "Snow season",
        "filename": "__dynamic_snow_season.png", "inspectable": True,
        "description": "Months each year the ground lies under snow.",
    },
    {
        "id": "monsoon", "group": "climate", "title": "Monsoons",
        "filename": "__dynamic_monsoon.png", "inspectable": True,
        "description": "Seasonal rain swing and wind reversal, with the wet-season wind.",
        "tasks": {
            "climate": "Where the rains and winds swing with the seasons",
        },
    },
    {
        "id": "seasonal_temperature", "group": "climate",
        "title": "Seasonal temperature", "filename": "13_seasonal_temperature.png",
        "layout": "seasonal-panel",
        "description": "Midwinter, spring, midsummer, and autumn temperature shown together.",
        "tasks": {
            "climate": "Temperature in each of the four seasons",
        },
    },
    {
        "id": "seasonal_precipitation", "group": "climate",
        "title": "Seasonal rainfall", "filename": "14_seasonal_precipitation.png",
        "layout": "seasonal-panel",
        "description": "Midwinter, spring, midsummer, and autumn precipitation shown together.",
        "tasks": {
            "climate": "Rain in each of the four seasons",
        },
    },
    {
        "id": "drainage", "group": "water_air", "title": "Drainage area",
        "filename": "10_drainage.png", "inspectable": True, "framed": True,
        "description": "Log-scaled upstream catchment area revealing basins and river hierarchy.",
        "tasks": {
            "terrain_water": "How much land drains through each place, so the great rivers stand out",
        },
    },
    {
        "id": "sea_level_scenario", "group": "water_air",
        "title": "Sea-level scenario explorer",
        "filename": "__dynamic_sea_level_scenario.png",
        "inspectable": True,
        "description": (
            "What the coast would look like if the sea rose or fell, and how much land it "
            "would expose or drown. A preview: the saved world and everything built on "
            "it stay as they are."
        ),
    },
    {
        "id": "drainage_basins", "group": "water_air",
        "title": "Watersheds", "filename": "__dynamic_watersheds.png",
        "inspectable": True,
        "description": "The 32 largest watersheds, each the land that drains to one outlet, with dark lines on the divides between them. A lake that overflows belongs to the watershed below it.",
        "tasks": {
            "terrain_water": "Which land drains to which river mouth",
        },
    },
    {
        "id": "groundwater", "group": "water_air",
        "title": "Groundwater & aquifers",
        "filename": "__dynamic_groundwater.png", "inspectable": True,
        "description": "Delineated water-bearing bodies coloured by recharge status; fill strength follows saturated thickness, brightness follows water-table accessibility, and violet outlines mark bodies that can support settlement under arid ground.",
    },
    {
        "id": "water_security", "group": "water_air",
        "title": "Water security & drought resilience",
        "filename": "__dynamic_water_security.png", "inspectable": True,
        "description": "A transparent comparative authoring proxy composed from moisture adequacy, dry-season runoff, shallow groundwater, surface-water access, rainfall seasonality, and settlement attraction. Components are individually viewable; this is not literal reserves or a drought forecast.",
        "tasks": {
            "hazards": "Where water runs short in a drought",
        },
    },
    {
        "id": "ridge_systems", "group": "terrain",
        "title": "Mountain ridge systems",
        "filename": "__dynamic_ridge_systems.png", "inspectable": True,
        "description": "Ridge evidence from crest, relief, height, and plate-boundary proximity, and the thinned centerlines that make ranges read as continuous systems. Descriptive only; elevation is never edited. Worlds saved before ridge skeletons need one re-simulation.",
    },
    {
        "id": "moisture_provenance", "group": "water_air",
        "title": "Moisture provenance",
        "filename": "__dynamic_moisture_provenance.png", "inspectable": True,
        "description": "Where each cell's annual rain comes from: the ocean-evaporated share, the share recycled from land evapotranspiration, and the unresolved share that no tracer explains. Worlds saved before moisture provenance need one re-simulation.",
    },
    {
        "id": "stream_order", "group": "water_air",
        "title": "River hierarchy", "filename": "__dynamic_stream_order.png",
        "inspectable": True,
        "description": "Strahler stream order from the canonical directed channel graph.",
    },
    {
        "id": "floodplain_exposure", "group": "water_air",
        "title": "Floodplain & settlement exposure",
        "filename": "__dynamic_floodplain_exposure.png",
        "inspectable": True,
        "description": "Composes solved floodplain width, channel magnitude, local relief, runoff seasonality, and water adjacency with proximity to saved settlements, roads, and author landmarks. This is an exposure authoring layer, not an engineering flood-frequency model.",
        "tasks": {
            "hazards": "Floodplains, and the towns and roads on them",
        },
    },
    {
        "id": "river_regimes", "group": "water_air",
        "title": "River permanence", "filename": "__dynamic_river_regimes.png",
        "inspectable": True,
        "description": "Perennial, seasonal, and ephemeral channels derived from seasonal discharge and baseflow.",
        "tasks": {
            "terrain_water": "Rivers that always flow, and those that run dry in some seasons",
        },
    },
    {
        "id": "lake_regimes", "group": "water_air",
        "title": "Lake regimes", "filename": "__dynamic_lake_regimes.png",
        "inspectable": True,
        "description": "Open, closed fresh, saline, small freshwater lakes and evaporative pans from scenario water balances; not a measured drying schedule.",
        "tasks": {
            "terrain_water": "Fresh, salt and seasonal lakes",
        },
    },
    {
        "id": "currents", "group": "water_air", "title": "Ocean currents",
        "filename": "11_ocean_currents.png", "inspectable": True,
        "description": "Ocean gyres, current direction, and sea-surface temperature anomalies.",
        "tasks": {
            "travel": "Ocean currents and which way they run",
        },
    },
    {
        "id": "tides", "group": "water_air", "title": "Coastal tides",
        "filename": "16_tidal_range.png", "inspectable": True, "framed": True,
        "description": "Typical low-to-high tidal range after astronomical and coastal amplification.",
    },
    {
        "id": "maritime_accessibility", "group": "water_air",
        "title": "Maritime access & port catchments",
        "filename": "__dynamic_maritime_accessibility.png",
        "inspectable": True,
        "description": "How many days' sailing each sea and coast lies from a chosen port, in a chosen season, outward or homeward, with the winds, currents and ice that help or hinder. An authoring aid, not a navigation chart or a population model.",
        "tasks": {
            "travel": "Sailing time from a chosen port, season by season",
        },
    },
    {
        "id": "tropical_cyclones", "group": "water_air",
        "title": "Tropical cyclones",
        "filename": "__dynamic_tropical_cyclones.png", "inspectable": True,
        "description": "Cyclone passages a decade, from many seeded years of the weather model.",
        "tasks": {
            "hazards": "Where tropical cyclones pass",
        },
    },
    {
        "id": "storm_climate", "group": "water_air", "title": "Storms & fog",
        "filename": "__dynamic_storm_climate.png", "inspectable": True,
        "description": "Thunderstorms, tornado plains, dust storms, blizzards and fog, each a stated rule.",
        "tasks": {
            "hazards": "Thunderstorms, tornadoes, dust storms, blizzards and fog",
        },
    },
    {
        "id": "wind_midwinter", "group": "water_air", "title": "Midwinter winds",
        "filename": "15_winds_1_midwinter.png",
        "description": "Midwinter pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_spring", "group": "water_air", "title": "Spring winds",
        "filename": "15_winds_2_spring.png",
        "description": "Spring pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_midsummer", "group": "water_air", "title": "Midsummer winds",
        "filename": "15_winds_3_midsummer.png",
        "description": "Midsummer pressure field and prevailing surface winds.",
    },
    {
        "id": "wind_autumn", "group": "water_air", "title": "Autumn winds",
        "filename": "15_winds_4_autumn.png",
        "description": "Autumn pressure field and prevailing surface winds.",
    },
    {
        "id": "biomes", "group": "life_society", "title": "Biomes",
        "filename": "02_biomes.png", "inspectable": True,
        "description": "Climate and terrain-derived biomes, including tall and short prairie, montane grassland and seasonal flooded-grassland potential; vegetation density, rivers, lakes and ice. Fire, grazing and flood duration are not simulated.",
        "tasks": {
            "life_land": "Forests, grasslands, deserts and the rest",
        },
    },
    {
        "id": "realms", "group": "life_society", "title": "Realm territories",
        "filename": "styles/style_realms.png", "inspectable": True,
        "description": "The land each realm holds, and the wilderness no realm has claimed.",
        "tasks": {
            "peoples": "Each realm's territory, and the unclaimed wilds",
        },
    },
    {
        "id": "states", "group": "life_society", "title": "States",
        "filename": "__dynamic_states.png", "inspectable": True,
        "description": "First-level territories within each realm: states, provinces or your own titles. Generated automatically from saved realms; edit them in Political hierarchy under Realms & settlements or Borders and places.",
        "tasks": {
            "peoples": "States and provinces inside each realm",
        },
    },
    {
        "id": "counties", "group": "life_society", "title": "Counties",
        "filename": "__dynamic_counties.png", "inspectable": True,
        "description": "Second-level territories within states or provinces: counties, districts or your own titles. Generated automatically by default; a world deliberately set to provinces only, or with too little ground to subdivide, has none.",
        "tasks": {
            "peoples": "Counties and districts inside each state",
        },
    },
    {
        "id": "border_trade", "group": "life_society",
        "title": "Border friction & trade dependence",
        "filename": "__dynamic_border_trade.png", "inspectable": True,
        "description": "Compares caravan access, border crossings, roads/ports, resource contrasts, terrain/climate barriers, and authored frontier state. This is an authoring aid, not a prediction of conflict, trade volume, or prosperity.",
        "tasks": {
            "travel": "Where borders and resources make trade matter",
        },
    },
    {
        "id": "biome_key", "group": "life_society", "title": "Biome key",
        "filename": "05_biome_key.png", "layout": "legend-sheet", "framed": True,
        "description": "The complete biome classification sheet and colour key.",
    },
    {
        "id": "civilization", "group": "life_society", "title": "Settlement",
        "filename": "12_civilisation.png", "inspectable": True,
        "description": "Settlement suitability, named cities and towns, roads, sea lanes, and cultural centres.",
        "tasks": {
            "peoples": "Cities, towns, roads and the ground people would settle",
        },
    },
    {
        "id": "landmarks_routes", "group": "life_society",
        "title": "Landmarks & routes",
        "filename": "20_landmarks_routes.png", "inspectable": True,
        "description": "A story-planning sheet of named centres, roads, sea lanes, held passes, places of power, and author landmarks.",
        "tasks": {
            "travel": "Named centres, roads, sea lanes and held passes",
            "story": "Places of power and your own landmarks, for planning a story",
        },
    },
    {
        "id": "domestication", "group": "life_society",
        "title": "Domestication & farming",
        "filename": "__dynamic_domestication.png", "inspectable": True,
        "description": "Wild-crop package strength, actual agricultural cradles, and first-origin reach; settlement influence remains an explicit world choice.",
        "tasks": {
            "life_land": "Where wild crops grew and farming began",
        },
    },
    {
        "id": "agricultural_calendar", "group": "life_society",
        "title": "Agricultural calendar & growing windows",
        "filename": "__dynamic_agricultural_calendar.png",
        "inspectable": True,
        "description": "In how many of the four seasons each place can grow crops, and what holds it back: cold, heat, drought, poor soil or steep ground. Not a monthly planting calendar or a harvest forecast.",
        "tasks": {
            "life_land": "How many growing seasons each place has",
        },
    },
    {
        "id": "species_ranges", "group": "life_society",
        "title": "Species & varieties",
        "filename": "__dynamic_species_ranges.png",
        "inspectable": True,
        "description": "Where each crop, spice, herd animal, wild animal, plant and sea creature would thrive — coffee, saffron, cattle, honeybees, oak, pearl oysters and more — from this world's temperature, rain, altitude, forest, slope, soil, rivers and seas. Search by name or use (wine, dye, wool) and filter by group. Habitat, not history: whether anyone brought it here is yours to decide.",
        "tasks": {
            "life_land": "Where each crop, herd animal and wild creature would thrive",
        },
    },
    # Life, culture and resources (tester round 2026-10-02).
    {
        "id": "vegetation_types", "group": "life_society",
        "title": "Vegetation types",
        "filename": "__dynamic_vegetation_types.png", "inspectable": True,
        "description": "Forest and grassland kinds, read from each biome's climate, canopy and height.",
        "tasks": {
            "life_land": "Which kinds of forest and grassland grow where",
        },
    },
    {
        "id": "biodiversity", "group": "life_society",
        "title": "Biodiversity",
        "filename": "__dynamic_biodiversity.png", "inspectable": True,
        "description": "How many wild species each place could hold, and island life found nowhere else.",
    },
    {
        "id": "languages", "group": "life_society",
        "title": "Languages",
        "filename": "__dynamic_languages.png", "inspectable": True,
        "description": "Each realm's tongue family, with mixed speech where frontiers meet.",
        "tasks": {
            "peoples": "Which tongues are spoken where",
        },
    },
    {
        "id": "faiths", "group": "life_society",
        "title": "Faiths",
        "filename": "__dynamic_faiths.png", "inspectable": True,
        "description": "The faiths the lore records, over the realms that hold them.",
        "tasks": {
            "peoples": "Which faiths hold which realms",
            "story": "The faiths the lore records, and where they hold sway",
        },
    },
    {
        "id": "uv_exposure", "group": "climate",
        "title": "UV exposure",
        "filename": "__dynamic_uv_exposure.png", "inspectable": True,
        "description": "Annual midday UV from sun, altitude, seasonal cloud, snow reflection and canopy.",
    },
)
STATIC_MAP_VIEWS += ENVIRONMENT_VIEWS + (
    {"id": "sailing_chart", "group": "water_air", "title": "Sailing directions",
     "filename": "__sailing_chart.png", "layout": "seasonal-panel",
     "description": "One sailing chart combines the four saved seasonal winds, annual relative currents, saved sea lanes and named straits. Read arrows in your direction of travel; this is a worldbuilding guide, not verified navigation.",
     "tasks": {"travel": "Winds, currents and sea lanes on one sailing chart"}},
    {"id": "underworld", "title": "Underworld", "group": "terrain",
     "filename": "__dynamic_underworld.png", "inspectable": True,
     "description": "What lies under the world: mega-caverns, tunnels, underground rivers and seas, heat zones and subterranean biomes, with the portals that lead down.",
     "keywords": "underworld underdark subterranean underground cavern caverns tunnel tunnels "
                 "deep roads cave caves underground river underground sea portal cenote sinkhole mine "
                 "lava tube fungal forest crystal cavern",
     "tasks": {"story": "Caverns, tunnels and the portals down into the underworld"}},
    {"id": "landmark_sites", "title": "Landmarks and landforms", "group": "terrain",
     "filename": "__dynamic_landmark_sites.png", "inspectable": True,
     "description": "Named peaks, waterfalls and oases, with canyons, mesas, tepuis, salt flats and the land ice carved: moraines, drumlins, eskers and cirques.",
     "tasks": {"story": "Named peaks, canyons, oases and ice-carved land"}},
)



STYLE_TITLES = {
    "tolkien": "Tolkien sepia",
    "nautical": "Antique nautical",
    "modern": "Modern atlas",
    "political": "Clean land & water base",
    "realms": "Simulated realm territories",
    "ink": "Black & white print",
    "grimdark": "Grimdark",
    "imhof": "Swiss analytical relief",
}

STYLE_DESCRIPTIONS = {
    "tolkien": "A warm hand-drawn fantasy sheet with restrained labels and relief marks.",
    "nautical": "A Renaissance-inspired chart with rhumb-line and maritime character.",
    "modern": "A clean contemporary reference atlas treatment.",
    "political": "White land, blue water, and the outer coastline only—no relief, rivers, or internal boundaries.",
    "realms": "Travel-cost territories grown from civilisation centres, with distinct realms, frontiers, and unclaimed wilderness.",
    "ink": "High-contrast monochrome artwork for printing or paint-over work.",
    "grimdark": "An obsidian-and-blood interpretation for a harsher setting.",
    "imhof": "Multidirectional relief after Imhof: warm lit slopes, cool shadows, and lowlands softened by aerial perspective.",
}


# ---------------------------------------------------------------------------
# Governed map contracts
# ---------------------------------------------------------------------------
# Scalable/dynamic maps derive their source fields and files from
# SCALED_VIEW_REGISTRY. Only products that are deliberately absent from that
# registry need a source declaration here. This keeps the renderer allowlist,
# availability checks, and public contract on the same dependency graph.

STATIC_VIEW_SOURCE_FIELDS = {
    "sailing_chart": sheet_density.SAILING_FIELDS,
    "globes": ("elevation", "land", "is_river", "lake"),
    "glacial": ("glacial_intensity", "land"),
    "currents": ("current_u", "current_v", "sst_anomaly", "land"),
    "tides": ("coastal_tidal_range_m", "land"),
    "seasonal_temperature": tuple(
        f"season_{season}_temperature"
        for season in ("midwinter", "spring", "midsummer", "autumn")
    ) + ("land",),
    "seasonal_precipitation": tuple(
        f"season_{season}_precip_raw"
        for season in ("midwinter", "spring", "midsummer", "autumn")
    ) + ("land",),
    "wind_midwinter": (
        "season_midwinter_pressure", "season_midwinter_wind_u",
        "season_midwinter_wind_v", "land",
    ),
    "wind_spring": (
        "season_spring_pressure", "season_spring_wind_u",
        "season_spring_wind_v", "land",
    ),
    "wind_midsummer": (
        "season_midsummer_pressure", "season_midsummer_wind_u",
        "season_midsummer_wind_v", "land",
    ),
    "wind_autumn": (
        "season_autumn_pressure", "season_autumn_wind_u",
        "season_autumn_wind_v", "land",
    ),
    "biome_key": ("biome_id", "land"),
    "civilization": ("suitability", "is_major_river", "land"),
    "landmarks_routes": ("elevation", "land", "is_major_river"),
}

STYLE_SOURCE_FIELDS = {
    "political": ("elevation", "land", "is_river", "lake"),
    "realms": ("elevation", "land", "is_river", "lake", "realm"),
    "ink": ("elevation", "land", "is_river", "lake", "canopy"),
    "grimdark": (
        "elevation", "land", "is_river", "lake", "fantasy_id",
        "fantasy_intensity",
    ),
    "imhof": ("elevation", "land", "is_river", "lake"),
}
DEFAULT_STYLE_SOURCE_FIELDS = (
    "elevation", "land", "biome_id", "canopy", "is_river", "lake",
)
ATLAS_SOURCE_FIELDS = (
    "elevation", "land", "biome_id", "canopy", "is_river", "lake",
    "realm", "fantasy_id", "fantasy_intensity",
)
VECTOR_SOURCE_FIELDS = (
    "elevation", "land", "is_river", "lake", "realm",
)

MAP_FIELD_UNITS = {
    "illumination_fixed": "boolean mask", "illumination_model_version": "version",
    "substellar_lat_deg": "degrees", "substellar_lon_deg": "degrees",
    "elevation": "m", "land": "boolean mask", "is_river": "boolean mask", "salt_pan": "boolean mask",
    "geologic_crust_age_myr": "million years", "continental_crust": "boolean mask",
    "geologic_event_mask": "bit field of deep-time events",
    "geologic_warm_shelf_myr": "million years",
    "orbital_obliquity_deg": "degrees", "orbital_eccentricity": "dimensionless",
    "orbital_precession_deg": "degrees", "orbital_distance_au": "AU",
    "discharge_mean_m3s": "m³/s", "discharge_min_m3s": "m³/s",
    "flow_receiver_a": "flattened cell index (-1 = no receiver)",
    "channel_receiver": "flattened cell index (-1 = no receiver)",
    "is_major_river": "boolean mask", "lake": "boolean mask",
    "plate_id": "plate ID", "boundary_type": "boundary class",
    "boundary_intensity": "relative index",
    "plate_velocity_east": "°/Myr", "plate_velocity_north": "°/Myr",
    "glacial_intensity": "relative index", "glacial_deposition_m": "m",
    "current_u": "relative vector",
    "current_v": "relative vector", "wind_u": "m/s", "wind_v": "m/s",
    "sst_anomaly": "°C",
    "coastal_tidal_range_m": "m", "biome_id": "biome class",
    "suitability": "relative index", "canopy": "fraction",
    "realm": "realm ID", "fantasy_id": "feature class",
    "fantasy_intensity": "relative index", "temp_annual": "°C",
    "temp_warmest": "°C", "temp_coldest": "°C",
    "precip_annual": "mm/year", "aridity": "× Köppen dry threshold",
    "evaporation_annual_mm": "mm/year equivalent",
    "ocean_evaporation_mm": "mm/year equivalent",
    "land_evapotranspiration_mm": "mm/year equivalent",
    "ice_fraction": "fraction", "drainage_km2": "km²",
    "soil_id": "soil class",
    "soil_fertility": "relative index", "soil_depth_m": "m",
    "soil_drainage": "relative index", "soil_rockiness": "relative index",
    "soil_organic_carbon": "relative index", "bedrock_id": "bedrock class",
    "lithology_id": "named rock candidate", "rock_family_id": "rock family",
    "surface_cover_id": "surficial cover class", "present_ice_cover": "boolean",
    "surface_crust_age_myr": "Myr",
    "igneous_province_intensity": "relative index",
    "physiographic_region": "region ID", "bio_realm": "realm ID", "farming_potential": "relative index",
    "farming_origin": "origin ID", "wild_crop_count": "count",
    "aquifer_id": "aquifer ID", "depth_to_water_m": "m",
    "aquifer_thickness_m": "m", "channel_regime_id": "regime class",
    "runoff_annual_mm": "mm/year", "groundwater_storage_mm": "mm",
    "water_security_index": "authoring index",
    "ridge_evidence": "0 to 1",
    "ridge_skeleton_id": "system ID, zero is none",
    "ridge_centerline": "presence",
    "moisture_ocean_share": "share of annual rain",
    "moisture_recycled_share": "share of annual rain",
    "moisture_unresolved_share": "share of annual rain",
    "precip_ocean_source_mm": "mm/year",
    "precip_recycled_source_mm": "mm/year",
    "precip_unresolved_source_mm": "mm/year",
    "drought_exposure_index": "authoring index",
    "dry_season_runoff_proxy_mm": "mm/year proxy",
    "surface_water_distance_km": "km",
    "seasonal_reliability": "minimum / mean",
    "aridity_ratio": "x dry threshold",
    "settlement_attraction": "saved suitability index",
    "growing_window_count": "seasonal samples of 4",
    "species_suitability": "habitat suitability 0-1",
    "species_difference": "first minus second habitat suitability -1 to +1",
    "species_overlap": "minimum of both habitat suitability indices 0-1",
    "vegetation_class": "vegetation class",
    "habitat_richness": "wild species at home",
    "island_endemism": "endemism index",
    "uv_index_open": "UV index",
    "uv_index_canopy": "UV index",
    'snowpack_mm': 'millimetres water equivalent',
    'annual_mean_stellar_flux_wm2': 'W/m²',
    'snow_reflection_model_version': 'version',
    **{f'snow_reflection_{season}_fraction': 'fraction'
       for season in ('midwinter','spring','midsummer','autumn','annual')},
    "language_family": "family class",
    "faith_region": "faith class",
    "growing_midwinter": "condition index",
    "growing_spring": "condition index",
    "growing_midsummer": "condition index",
    "growing_autumn": "condition index",
    "cold_constraint": "constraint index",
    "heat_constraint": "constraint index",
    "moisture_constraint": "constraint index",
    "soil_terrain_constraint": "constraint index",
    "domestication_context": "context index",
    "irrigation_availability": "irrigation share",
    "discharge_peak_m3s": "m3/s",
    "floodplain_width_km": "km",
    "runoff_midwinter_mm": "mm",
    "runoff_spring_mm": "mm",
    "runoff_midsummer_mm": "mm",
    "runoff_autumn_mm": "mm",
    "floodplain_exposure_index": "authoring index",
    "flood_hazard_proxy": "authoring index",
    "floodplain_width_km_component": "km",
    "peak_discharge_m3s_component": "m3/s",
    "local_relief_m": "m",
    "runoff_seasonality": "normalized range",
    "surface_water_distance_km_flood": "km",
    "story_asset_distance_km": "km",
    "resource_primary_id": "resource class",
    "resource_prospectivity": "relative prospectivity",
    "maritime_catchment_index": "authoring index",
    "sailing_travel_days": "days",
    "wind_route_assistance": "-1 headwind to +1 following",
    "current_route_assistance": "-1 adverse to +1 favorable",
    "sea_ice_navigation_constraint": "constraint index",
    "shelf_accessibility": "morphology index",
    "coastal_port_connection": "connection index",
    "reachable_settlement_resource_opportunity": "opportunity proxy",
    "border_friction_index": "authoring index",
    "trade_dependence_index": "authoring index",
    "cross_border_trade_opportunity": "authoring index",
    "trade_network_access_days": "days",
    "border_crossing_proximity": "proximity index",
    "road_port_connectivity": "connectivity index",
    "resource_complementarity": "prospectivity contrast",
    "terrain_barrier_index": "barrier index",
    "climate_barrier_index": "barrier index",
    "authored_frontier_state": "edit proximity",
    "stream_order": "Strahler order", "lake_regime_id": "regime class",
    "drainage_basin_id": "basin ID",
    "dune_type_id": "dune type class", "dune_drift_deg": "degrees from north",
}

for _season in ("midwinter", "spring", "midsummer", "autumn"):
    MAP_FIELD_UNITS[f"season_{_season}_temperature"] = "°C"
    MAP_FIELD_UNITS[f"season_{_season}_pressure"] = "hPa anomaly"
    MAP_FIELD_UNITS[f"season_{_season}_wind_u"] = "m/s"
    MAP_FIELD_UNITS[f"season_{_season}_wind_v"] = "m/s"
    # The saved seasonal rainfall is the climate solver's relative sample
    # (a few units), not millimetres: precip_mm is these scaled so the
    # season-weighted mean is the cell's annual rainfall, which is how the
    # rendered panel, Koppen and the growing window read them.
    MAP_FIELD_UNITS[f"season_{_season}_precip_raw"] = "relative rainfall"


VIEW_INVALIDATION_STAGES = {
    "natural_colour": ("climate", "hydrology", "biomes", "glaciation", "render"),
    "sailing_chart": ("climate", "settlement", "lore", "render"),
    "relief": ("hydrology", "render"),
    "sea_level_scenario": ("tectonics", "render"),
    "globes": ("hydrology", "render"),
    "tectonics": ("tectonics", "render"),
    "crust_history": ("tectonics", "surface", "render"),
    "soils": ("surface", "render"),
    "soil_properties": ("surface", "render"),
    "bedrock": ("surface", "render"),
    "geological_survey": ("tectonics", "surface", "render"),
    "rock_types": ("tectonics", "surface", "render"),
    "rock_families": ("tectonics", "surface", "render"),
    "glacial": ("glaciation", "render"),
    "resources": ("resources", "render"),
    "natural_regions": ("physiography", "render"),
    "temperature": ("climate", "render"),
    "precipitation": ("climate", "render"),
    "seasonal_range": ("climate", "render"),
    "aridity": ("climate", "render"),
    "koppen": ("climate", "render"),
    "sea_ice": ("climate", "render"),
    "marine_zones": ("climate", "hydrology", "render"),
    "fisheries": ("climate", "hydrology", "render"),
    "seasonal_temperature": ("climate", "render"),
    "seasonal_precipitation": ("climate", "render"),
    "drainage": ("hydrology", "render"),
    "drainage_basins": ("hydrology", "render"),
    "groundwater": ("aquifers", "render"),
    "water_security": ("climate", "hydrology", "civilization", "render"),
    "moisture_provenance": ("climate", "render"),
    "ridge_systems": ("tectonics", "render"),
    "stream_order": ("hydrology", "render"),
    "river_regimes": ("hydrology", "render"),
    "lake_regimes": ("hydrology", "render"),
    "currents": ("climate", "render"),
    "tides": ("tides", "render"),
    "wind_midwinter": ("climate", "render"),
    "wind_spring": ("climate", "render"),
    "wind_midsummer": ("climate", "render"),
    "wind_autumn": ("climate", "render"),
    "biomes": ("biomes", "render"),
    "realms": ("settlement", "render"),
    "states": ("settlement", "lore", "render"),
    "counties": ("settlement", "lore", "render"),
    "biome_key": ("biomes", "render"),
    "civilization": ("civilization", "render"),
    "landmarks_routes": ("civilization", "settlement", "fantasy", "render"),
    "domestication": ("domestication", "render"),
    "agricultural_calendar": (
        "climate", "hydrology", "surface", "domestication", "render"),
    "species_ranges": ("climate", "hydrology", "biomes", "surface", "render"),
    "vegetation_types": ("climate", "biomes", "render"),
    "biodiversity": (
        "climate", "hydrology", "biomes", "surface", "domestication", "render"),
    "uv_exposure": ("climate", "hydrology", "glaciation", "surface", "render"),
    "languages": ("settlement", "lore", "render"),
    "faiths": ("settlement", "lore", "render"),
    "volcanoes": ("tectonics", "surface", "resources", "render"),
    "karst": ("climate", "hydrology", "surface", "render"),
    "coastal_landforms": ("tectonics", "glaciation", "tides", "render"),
    "underworld": ("tectonics", "climate", "hydrology", "surface", "resources", "render"),
    "floodplain_exposure": (
        "hydrology", "civilization", "settlement", "lore", "render"),
    "maritime_accessibility": (
        "climate", "hydrology", "resources", "civilization", "settlement",
        "render"),
    "border_trade": (
        "climate", "surface", "resources", "civilization", "settlement",
        "render"),
    "seismic_hazard": ("tectonics", "render"),
    "tsunami_exposure": ("tectonics", "render"),
    "snow_depth": ("climate", "render"),
    "snow_season": ("climate", "render"),
    "monsoon": ("climate", "render"),
    "tropical_cyclones": ("climate", "render"),
    "storm_climate": ("climate", "hydrology", "biomes", "render"),
}
VIEW_INVALIDATION_STAGES.update({
    key: ("tectonics", "climate", "hydrology", "surface", "render")
    for key in (*ENVIRONMENT_BY_ID, "landmark_sites")
})

UNAVAILABLE_REASON_MESSAGES = {
    "required_saved_fields_invalid": (
        "Saved seasonal inputs are invalid. Existing rendered maps remain "
        "available, but this view cannot be rebuilt from those fields."
    ),
    "numerical_archive_unreadable": (
        "The saved numerical archive is unreadable; any durable rendered map "
        "remains available, but CartoVox cannot rebuild this view from fields."
    ),
    "no_saved_numerical_archive": (
        "This world has no saved numerical archive for a field-based redraw."
    ),
    "required_saved_fields_missing": (
        "The saved numerical archive predates one or more fields this map needs."
    ),
    "required_saved_reports_missing": (
        "A saved sidecar report required by this map is missing."
    ),
    "not_generated": "This map product has not been generated for this world.",
    "no_mapped_languages": "No realm language assignments are saved for this world.",
    "no_mapped_faiths": "No faiths in the saved lore could be matched to realm territories.",
}


def _safe_id(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "map"


def _world_stamp(world_dir: str) -> str:
    """A short token that changes whenever the world is rebuilt."""
    for name in ("world_data.npz", "world_summary.json"):
        try:
            return format(os.stat(os.path.join(world_dir, name)).st_mtime_ns
                          // 1_000_000, "x")
        except OSError:
            continue
    return ""


def _with_query(url: str, key: str, value: str) -> str:
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{quote(key, safe='')}={quote(str(value), safe='')}"


_HERO_FILES = {"01_relief.png": "relief", "02_biomes.png": "biomes"}


def _with_picture_revision(url: str, world_dir: str,
                           revisions: dict[str, str | None]) -> str:
    """Add ``rev=``: what the picture at this address is drawn from.

    With the look (``appearance_revision``) and the request's own choices
    already in the address, a current ``rev`` makes it name exactly one
    picture. The server then lets the browser keep it for good and the
    viewer holds it decoded, so returning to a view shows it at once.

    A view an author can redraw in place (lore, the weather sheet, sculpt
    edits) gets none, and is asked for again each time as before.
    """
    from urllib.parse import parse_qs, unquote, urlsplit
    from . import render_cache
    from .upsample import SCALED_VIEW_REGISTRY

    if not url or "rev=" in url:
        return url
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    view_id = None
    if parts.path.endswith(("/dynamic-map", "/scaled-map")):
        view_id = (query.get("view") or [""])[0]
        if view_id not in SCALED_VIEW_REGISTRY:
            return url
    elif "/file/" in parts.path:
        relative = unquote(parts.path.split("/file/", 1)[1])
        if relative in _HERO_FILES and (query.get("projection") or query.get("appearance")):
            view_id = _HERO_FILES[relative]
        else:
            token = f"file:{relative}"
            if token not in revisions:
                path = os.path.realpath(os.path.join(world_dir, relative))
                revisions[token] = (render_cache.file_revision(path)
                                    if path.startswith(os.path.realpath(world_dir) + os.sep)
                                    and os.path.isfile(path) else None)
            return _with_query(url, "rev", revisions[token]) if revisions[token] else url
    else:
        return url
    if view_id not in revisions:
        revisions[view_id] = (None if render_cache.is_volatile(view_id)
                              else render_cache.view_revision(world_dir, view_id))
    return _with_query(url, "rev", revisions[view_id]) if revisions[view_id] else url


def _file_url(world_id: str, relative_path: str) -> str:
    return (
        f"/api/worlds/{quote(world_id, safe='')}/file/"
        f"{quote(relative_path.replace(os.sep, '/'), safe='/')}"
    )


def _first_existing(world_dir: str, filenames) -> str | None:
    for filename in filenames:
        if os.path.isfile(os.path.join(world_dir, filename)):
            return filename
    return None


def _positive_int(value) -> int | None:
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _positive_float(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0.0 else None


def _saved_grid_context(world_dir: str) -> dict:
    """Describe the authoritative grid without hiding durable old products."""
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    columns = _positive_int(config.get("width"))
    rows = _positive_int(config.get("height"))
    radius_km = _positive_float(config.get("radius_km"))
    if radius_km is None:
        radius_km = _positive_float(
            (summary.get("planet") or {}).get("radius_km"))

    data_path = os.path.join(world_dir, "world_data.npz")
    archive_present = os.path.isfile(data_path)
    archive_valid = False
    fields: frozenset[str] = frozenset()
    if archive_present:
        try:
            # Supplying the handle ourselves also closes it when NumPy rejects
            # a truncated ZIP before returning an NpzFile context manager.
            from .windows_safe import open_shared
            with open_shared(data_path, "rb") as archive_handle:
                with np.load(archive_handle, allow_pickle=False) as data:
                    fields = frozenset(data.files)
                    elevation = np.asarray(data["elevation"])
                    if elevation.ndim != 2 or min(elevation.shape) < 1:
                        raise ValueError(
                            "elevation is not a two-dimensional grid")
                    rows, columns = map(int, elevation.shape)
                    archive_valid = True
        except (EOFError, KeyError, OSError, TypeError, ValueError,
                zipfile.BadZipFile):
            archive_valid = False
            fields = frozenset()

    terrain_import = read_json(
        os.path.join(world_dir, "terrain_import.json"), {}) or {}
    world_source = (
        "imported_heightfield" if isinstance(terrain_import, dict)
        and terrain_import else "simulated_world"
    )

    simulation_dimensions = (
        {"width": columns, "height": rows}
        if columns is not None and rows is not None else None
    )
    km_per_cell = None
    honesty_report = None
    if simulation_dimensions and radius_km is not None:
        # Render Studio owns the product's simulation/render honesty formula;
        # the dashboard catalog consumes it rather than duplicating it.
        from .render_studio import honesty
        report = honesty(columns, rows, radius_km, columns)
        km_per_cell = report["simulation"]["km_per_cell"]
        honesty_report = report

    return {
        "world_dir": world_dir,
        "archive_present": archive_present,
        "archive_valid": archive_valid,
        "fields": fields,
        "simulation_dimensions": simulation_dimensions,
        "radius_km": radius_km,
        "km_per_cell": km_per_cell,
        "honesty": honesty_report,
        "world_source": world_source,
    }


def _image_dimensions(world_dir: str, relative_path: str | None) -> dict | None:
    if not relative_path:
        return None
    try:
        with Image.open(os.path.join(world_dir, relative_path)) as image:
            width, height = image.size
    except (OSError, TypeError, ValueError):
        return None
    return {"width": int(width), "height": int(height)}


def _drawing_scale(source: dict | None, simulation: dict | None):
    if not source or not simulation:
        return None
    width_ratio = source["width"] / simulation["width"]
    height_ratio = source["height"] / simulation["height"]
    if not math.isclose(width_ratio, height_ratio, rel_tol=0.01, abs_tol=0.01):
        return None
    rounded = round(width_ratio)
    return rounded if math.isclose(width_ratio, rounded, abs_tol=0.01) else round(
        width_ratio, 3)


def _product_kind(view: dict, context: dict) -> str:
    if view.get("id") == "vector_sheet":
        return "vector"
    if view.get("_source_is_dynamic"):
        return "dynamic"
    layout = view.get("layout")
    if layout in {"composite", "seasonal-panel", "legend-sheet"}:
        return "composite"
    if layout == "atlas-plate":
        return "illustrated"
    if layout == "projection":
        return "projection"
    if str(view.get("id", "")).startswith("style_"):
        return "cartographic_style"
    if context["world_source"] == "imported_heightfield":
        return "imported"
    return "static"


def _original_only_reason(view: dict, product_kind: str, context: dict) -> str:
    if (view.get("id") in SCALED_SOURCE_FILES
            and not context["archive_valid"]):
        return (
            "numerical_archive_unreadable" if context["archive_present"]
            else "no_saved_numerical_archive"
        )
    required_fields = scaled_view_required_fields(view.get("id"))
    if (context["archive_valid"] and required_fields
            and not required_fields.issubset(context["fields"])):
        return "required_saved_fields_missing"
    if view.get("source_issue"):
        return "required_saved_fields_invalid"
    required_files = scaled_view_required_files(view.get("id"))
    if context["archive_valid"] and required_files and not all(
            os.path.isfile(os.path.join(context["world_dir"], filename))
            for filename in required_files):
        return "required_saved_reports_missing"
    if view.get("_unavailable_reason"):
        return view["_unavailable_reason"]
    if not view.get("available"):
        return "not_generated"
    sheet_reason = sheet_density.original_only_reason(view.get("id"))
    if sheet_reason:
        return sheet_reason
    if view.get("id") in sheet_density.SHEET_REGISTRY:
        if not context["archive_valid"]:
            return ("numerical_archive_unreadable" if context["archive_present"]
                    else "no_saved_numerical_archive")
        return "required_saved_fields_missing"
    return {
        "dynamic": "dynamic_view_not_yet_supported",
        "composite": "composite_sheet",
        "illustrated": "illustrated_product",
        "projection": "alternate_projection",
        "cartographic_style": "cartographic_style_not_yet_supported",
        "imported": "imported_product_not_rerenderable",
        "static": "static_product_not_rerenderable",
    }.get(product_kind, "not_rerenderable")


def _resolution_capability(world_id: str, world_dir: str, view: dict,
                           context: dict) -> dict:
    source_dimensions = (
        context["simulation_dimensions"]
        if view.get("_source_is_dynamic")
        else _image_dimensions(world_dir, view.get("_source_file"))
    )
    product_kind = _product_kind(view, context)
    common = {
        "product_kind": product_kind,
        "source_dimensions": source_dimensions,
        "simulation_dimensions": context["simulation_dimensions"],
        "km_per_cell": context["km_per_cell"],
        "world_source": context["world_source"],
        "honesty": {
            "simulation": (
                context["honesty"]["simulation"]
                if context["honesty"] else None
            ),
            "notice": DASHBOARD_RESOLUTION_NOTICE,
        },
    }

    if view.get("id") == "vector_sheet":
        return {
            **common,
            "honesty": {
                **common["honesty"],
                "notice": VECTOR_RESOLUTION_NOTICE,
            },
            "mode": "vector",
            "selector": False,
            "unlimited_sharpness": True,
            "note": (
                "Vector coastlines, lakes, rivers, and roads remain sharp at "
                "any zoom without a raster density selector."
            ),
        }

    view_id = view.get("id")
    required_fields = scaled_view_required_fields(view_id)
    required_files = scaled_view_required_files(view_id)
    can_rerender = bool(
        view_id in SCALED_SOURCE_FILES
        and context["archive_valid"]
        and required_fields.issubset(context["fields"])
        and all(os.path.isfile(os.path.join(world_dir, filename))
                for filename in required_files)
        and context["simulation_dimensions"]
        and not view.get("source_issue")
        # Numeric terrain alone cannot make a computed view drawable. In
        # particular, older worlds may have realms but no language/faith
        # assignments. Do not resurrect a view its own renderer declined.
        and (not SCALED_VIEW_REGISTRY[view_id].get("dynamic_filter")
             or bool(view.get("dynamic")))
    )
    if can_rerender:
        if source_dimensions is None:
            source_dimensions = dict(context["simulation_dimensions"])
            common["source_dimensions"] = source_dimensions
        current_scale = _drawing_scale(
            source_dimensions, context["simulation_dimensions"])
        return {
            **common,
            "mode": "saved_field_rerender",
            "selector": True,
            "supported_scales": list(SUPPORTED_SCALES),
            "endpoint": (
                f"/api/worlds/{quote(world_id, safe='')}/scaled-map"
            ),
            "view": view_id,
            "current_scale": current_scale,
            "current_file_above_1x": bool(
                current_scale is not None and current_scale > 1),
            "simulation_resolution_unchanged": True,
        }

    # A sheet whose page is not one pixel per cell -- a captioned figure,
    # the globes, a derived style -- is drawn again at a multiple of its own
    # size instead, when the saved world holds what it was drawn from.
    sheet = (
        sheet_density.capability(
            world_dir, view_id,
            fields=context["fields"] if context["archive_valid"] else None,
            simulation=context["simulation_dimensions"])
        if view.get("available") and not view.get("source_issue") else None)
    if sheet:
        note = sheet.pop("sheet_note", None)
        return {
            **common,
            "source_dimensions": (
                common["source_dimensions"] or sheet["scale_basis_dimensions"]),
            "honesty": {
                **common["honesty"],
                "notice": (f"{sheet_density.SHEET_NOTICE} {note}"
                           if note else sheet_density.SHEET_NOTICE),
            },
            **sheet,
            "endpoint": (
                f"/api/worlds/{quote(world_id, safe='')}/scaled-map"
            ),
        }

    return {
        **common,
        "mode": "original_only" if view.get("available") else "unavailable",
        "selector": False,
        "reason": _original_only_reason(view, product_kind, context),
    }


def _relief_scale(world_dir: str) -> dict | None:
    """The hypsometric key for the relief sheet.

    Relief is composited by hand in numpy rather than drawn by matplotlib, so
    unlike every other durable plate it ships no colourbar -- and it is the
    view a world opens on. The colours mean elevation and said so nowhere.

    Sampled from the same two ramps `render.py` paints with, across this
    world's own range rather than the ramps' theoretical extent, so the ends
    are depths and heights this planet actually has.
    """
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return None
    try:
        with saved_archive(data_path) as data:
            if "elevation" not in data.files:
                return None
            elevation = np.asarray(data["elevation"], dtype=float)
            land = (np.asarray(data["land"], dtype=bool)
                    if "land" in data.files else None)
    except (EOFError, OSError, ValueError, zipfile.BadZipFile):
        return None
    from .presentation import load_presentation
    look = load_presentation(world_dir)
    return relief_scale_for(elevation, land, look["map_style"], look["shallows"],
                            palette=look.get("planet_palette", "earth"))


def _satellite_scale(low: float, palette="earth") -> dict:
    """The Satellite look's key: its colours are ground cover and sea depth.

    world/satellite.py paints the land from biomes, canopy, snow and ice,
    not from height, so a sea-floor-to-summit ramp named colours the sheet
    does not use. The key is the sea's depth ramp, from this world's
    deepest water to the shore, and a swatch for each kind of ground."""
    from . import satellite
    from .planet_palette import tint

    def hex_of(colour):
        return "#%02x%02x%02x" % tuple(int(round(float(v))) for v in colour[:3])

    deepest = min(low, -1.0)
    stops = []
    for depth, colour in satellite.DEEP_SEA:
        colour = tint(colour, palette, "ocean")
        # The ramp's step just deeper than this world's floor opens the key.
        position = max(0.0, (depth - deepest) / -deepest * 100.0)
        if stops and position == 0.0:
            stops[-1] = "%s 0.0%%" % hex_of(colour)
        else:
            stops.append("%s %.1f%%" % (hex_of(colour), position))
    return {"label": "Sea depth, deepest to the shore", "unit": "m",
            "minimum": deepest, "maximum": 0.0, "gradient": stops, "log": False,
            "swatches": [{"label": label, "colour": colour}
                         for label, colour in satellite_ground_swatches(palette)]}


def satellite_ground_swatches(palette="earth") -> list:
    """The Satellite look's kinds of ground and its lakes, as (label, hex):
    the swatches the World map's key and a continent's key both list."""
    from . import satellite
    from .planet_palette import tint

    def hex_of(colour):
        return "#%02x%02x%02x" % tuple(int(round(float(v))) for v in colour[:3])

    tones = satellite.BIOME_TONES
    swatches = [
        ("Forest", satellite.FOREST, "vegetation"),
        ("Grassland and savanna", tones[18], "vegetation"),
        ("Desert sand", tones[26], "soil"), ("Rocky desert", satellite.ROCKY_DESERT, "rock"),
        ("Tundra and bare rock", satellite.ROCK, "rock"), ("Snow and ice", satellite.SNOW, None),
        ("Lakes", satellite.LAKE, "ocean"),
    ]
    return [(label, hex_of(tint(colour, palette, material) if material else colour))
            for label, colour, material in swatches]


def relief_scale_for(elevation: np.ndarray, land: np.ndarray | None, style: str,
                     shallows: str = "glow", *, palette="earth") -> dict | None:
    """The hypsometric key for heights ``elevation`` in the map style
    ``style``: the World map's relief sheet's (``_relief_scale``), and a
    continent's or a region's over its own range. Its sea is coloured as
    the Shallows choice paints it (map_appearance.sea_colour_depth): a soft
    or rippled sea keeps the colour of 2,000 m up to the shore, a flat sea
    is one colour."""
    elevation = np.asarray(elevation, dtype=float)
    finite = elevation[np.isfinite(elevation)]
    if not finite.size:
        return None
    low = float(finite.min())
    high = float(finite.max())
    if not high > low:
        return None

    if style == "satellite":
        return _satellite_scale(low, palette)

    from .map_appearance import (band_ramp_stops, band_table, below_sea_land_colour,
                                 ramp, ramp_stops, sea_colour_depth, tint_steps)
    from .planet_palette import height_material, tint
    land_stops, sea_stops = ramp_stops(style)
    # Dry ground below the sea's level has a band of its own on the sheet
    # (map_appearance.land_ramp), which a sea-to-summit gradient cannot
    # show: the key names it beside the scale when the world has any.
    swatches = []
    if land is not None and land.shape == elevation.shape and np.any(land & (elevation < 0.0)):
        stops_for_land = band_ramp_stops(style)[0] if tint_steps(style) else land_stops
        hollow = tint(below_sea_land_colour(stops_for_land), palette, "soil")
        swatches.append({"label": "Land below sea level",
                         "colour": "#%02x%02x%02x" % tuple(
                             int(round(float(v))) for v in hollow)})
    if tint_steps(style):
        # A layer-tint sheet is stepped, so its key is: one flat block per band.
        land_bands, sea_bands = band_ramp_stops(style)
        blocks = []
        for table, floor, ceiling in ((band_table(sea_bands), low, 0.0),
                                      (band_table(land_bands), 0.0, high)):
            for index, (start, end, colour) in enumerate(table):
                start = floor if index == 0 else max(floor, start)
                end = ceiling if end is None else min(ceiling, end)
                if end <= start:
                    continue
                left = (start - low) / (high - low) * 100.0
                right = (end - low) / (high - low) * 100.0
                material = "ocean" if ceiling == 0.0 else height_material((start + end) / 2.0)
                colour = tuple(np.rint(tint(colour, palette, material)).astype(int))
                blocks.append("#%02x%02x%02x %.1f%% %.1f%%" % (*colour, left, right))
        return {"label": "Elevation, sea floor to summit", "unit": "m",
                "minimum": low, "maximum": high, "gradient": blocks, "log": False,
                **({"swatches": swatches} if swatches else {})}

    # At the ramps' own breakpoints, and positioned. Even sampling walks past
    # whole bands -- the green lowland tint spans 0 to 150 m and covers a
    # great deal of land, and eleven equal steps across twenty kilometres of
    # relief skip it entirely, so the key would omit a colour the map is full
    # of.
    breakpoints = sorted({
        float(value)
        for value, _ in tuple(sea_stops) + tuple(land_stops)
        if low < float(value) < high
    } | {low, high} | ({float(np.nextafter(0.0, -1.0))} if low < 0 < high else set()))
    stops = []
    for position in breakpoints:
        value = np.array([[float(position)]])
        colour = (ramp(np.maximum(value, 0.0), land_stops) if position >= 0
                  else ramp(sea_colour_depth(value, shallows), sea_stops))
        colour = tint(colour, palette, height_material(position) if position >= 0 else "ocean")
        red, green, blue = np.asarray(colour, dtype=float).reshape(3)[:3]
        percent = (position - low) / (high - low) * 100.0
        stops.append("#%02x%02x%02x %.1f%%" % (
            int(round(red)), int(round(green)), int(round(blue)), percent))
    return {
        "label": "Elevation, sea floor to summit",
        "unit": "m",
        "minimum": low,
        "maximum": high,
        "gradient": stops,
        "log": False,
        **({"swatches": swatches} if swatches else {}),
    }


def _settlement_key() -> dict:
    from .sheet_style import settlement_key
    return settlement_key()


def _landmarks_key() -> dict:
    from .sheet_style import landmarks_key
    return landmarks_key()


def _currents_key() -> dict:
    from .sheet_style import currents_key
    return currents_key()


def _winds_key() -> dict:
    from .sheet_style import winds_key
    return winds_key()


#: Static sheets whose key the app draws from the sheet's own colours.
SHEET_KEYS = {"civilization": _settlement_key, "landmarks_routes": _landmarks_key,
              "currents": _currents_key,
              **{f"wind_{season}": _winds_key
                 for season in ("midwinter", "spring", "midsummer", "autumn")}}


def _view_row(world_id: str, world_dir: str, definition: dict) -> dict:
    # Task membership is published once, as the catalogue's `tasks`.
    row = {key: value for key, value in definition.items()
           if key not in {"filename", "filenames", "framed", "tasks"}}
    row["_framed"] = bool(definition.get("framed"))
    candidates = definition.get("filenames") or (definition["filename"],)
    filename = _first_existing(world_dir, candidates)
    on_demand = not filename
    if not filename:
        from .data_sheets import available as drawable
        filename = next((name for name in candidates if drawable(world_dir, name)), None)
    available = filename is not None
    # The file the dashboard will actually display, which is what its
    # geographic frame has to be measured from.
    served_file = filename
    if definition["id"] == "sailing_chart":
        from .sailing_chart import source_issue
        issue = source_issue(world_dir)
        available = issue is None
        served_file = None
        if available:
            row["url"] = f"/api/worlds/{quote(world_id, safe='')}/scaled-map?view=sailing_chart&scale=1"
            row["download_name"] = "sailing_directions.png"
            row["original_url"] = row["url"]
            row["original_download_name"] = row["download_name"]
        else:
            row["source_issue"] = issue

    # The banded annual-rainfall product can be rebuilt from a saved numeric
    # world, so it is available even when an older world lacks the new PNG.
    if definition["id"] == "precipitation" and os.path.isfile(
            os.path.join(world_dir, "world_data.npz")):
        available = True
        row["url"] = f"/api/worlds/{quote(world_id, safe='')}/rainfall-bands"
        row["download_name"] = PRECIPITATION_BANDS_FILE
        if os.path.isfile(os.path.join(world_dir, PRECIPITATION_BANDS_FILE)):
            served_file = PRECIPITATION_BANDS_FILE
    elif filename and definition["id"] != "sailing_chart":
        row["url"] = _file_url(world_id, filename)
        row["download_name"] = os.path.basename(filename)

    # Dynamic filtering can replace the dashboard source below, but Original
    # must continue to mean the durable product generated with the world.
    if filename and definition["id"] != "sailing_chart":
        row["original_url"] = _file_url(world_id, filename)
        row["original_download_name"] = os.path.basename(filename)

    if definition["id"] == "relief" and available:
        relief_scale = _relief_scale(world_dir)
        if relief_scale:
            row["value_scale"] = relief_scale
    # The Settlement, Landmarks, Ocean currents and Winds sheets are bare
    # plates now, drawn like the maps; their keys are the app's own, from the
    # colours they are painted with (world/render.py).
    if definition["id"] in SHEET_KEYS and available:
        row["value_scale"] = SHEET_KEYS[definition["id"]]()

    from .dynamic_map_controls import seasonal_source_issue
    source_issue = seasonal_source_issue(world_dir, definition["id"])
    if source_issue:
        row["source_issue"] = source_issue
    dynamic = dynamic_map_spec(world_dir, definition["id"])
    if dynamic:
        endpoint = (
            f"/api/worlds/{quote(world_id, safe='')}/dynamic-map"
            f"?view={quote(definition['id'], safe='')}"
        )
        dynamic["endpoint"] = endpoint
        row["dynamic"] = dynamic
        row["url"] = endpoint
        row["download_name"] = f"{definition['id']}_filtered.png"
        available = True
        # A filtered view is painted straight from the saved fields, so it is
        # a bare plate whatever the static sheet behind it looked like.
        served_file = None

    # An analytical sheet draws the world into an axes box inset in a page
    # that also carries a title, tick labels and a colour bar. Saying where
    # that box is stops the dashboard from spreading longitude across the
    # margins. Absent means "the whole raster", which is what a plate wants.
    if served_file and on_demand:
        row["sheet_on_demand"] = True
        if definition.get("framed") and definition.get("layout", "world-map") == "world-map":
            row["frame_on_demand"] = served_file
    elif definition.get("framed") and served_file:
        frame = plate_frame(world_dir, served_file)
        if frame:
            row["geo_frame"] = frame

    row["_source_file"] = served_file
    row["_source_is_dynamic"] = bool(dynamic)
    if not available and definition["id"] in {"languages", "faiths"}:
        row["_unavailable_reason"] = f"no_mapped_{definition['id']}"
    row["available"] = available
    row.setdefault("inspectable", False)
    row.setdefault("layout", "world-map")
    return row


def _atlas_title(filename: str) -> tuple[str, str]:
    if sheet_stem(filename) == "00-world-rectangular":
        return "Illustrated world · Stretched rectangle", "world"
    stem = os.path.splitext(filename)[0]
    prefix = stem[:2]
    kind = "world"
    if prefix.isdigit():
        kind = "region" if int(prefix) >= 10 else (
            "world" if prefix == "00" else "continent")
    title = stem[3:].replace("-", " ").replace("_", " ").title()
    return title or "Atlas plate", kind


def _map_type(view: dict) -> str:
    view_id = str(view.get("id") or "")
    if view_id == "globes":
        return "globe"
    if view_id == "vector_sheet":
        return "vector"
    if view_id.startswith("atlas_") or view.get("layout") == "atlas-plate":
        return "atlas"
    if view_id.startswith("projection_") or view.get("layout") == "projection":
        return "projection"
    if view.get("dynamic"):
        return "dynamic"
    return "static"


PROJECTION_PRESENTATIONS = {
    "equirectangular": {
        "id": "equirectangular", "label": "Equirectangular (Plate Carrée)",
        "property": "equidistant along meridians",
        "coverage": "whole world, including both poles",
        "distortion": "Area and east-west shape distortion grow toward the poles.",
    },
    "mercator": {
        "id": "mercator", "label": "Mercator (world sheet)",
        "property": "conformal", "coverage": "to about ±76° on a 3:2 sheet; polar caps omitted",
        "distortion": "Local angles are preserved; area inflation grows sharply toward the latitude limit.",
    },
    # The Mercator export and map tiles: the standard square.
    "web-mercator": {
        "id": "web-mercator", "label": "Web Mercator (spherical)",
        "property": "conformal", "coverage": "to ±85.051129°; poles omitted",
        "distortion": "Local angles are preserved; area inflation grows sharply toward the latitude limit.",
    },
    "equal-earth": {
        "id": "equal-earth", "label": "Equal Earth",
        "property": "equal-area", "coverage": "whole world, including both poles",
        "distortion": "Relative area is preserved; shapes and angles are intentionally compromised.",
    },
    "mollweide": {
        "id": "mollweide", "label": "Mollweide",
        "property": "equal-area", "coverage": "whole world in an elliptical frame",
        "distortion": "Relative area is preserved; shape distortion grows toward the outer meridians.",
    },
    "robinson": {
        "id": "robinson", "label": "Robinson",
        "property": "compromise", "coverage": "whole world in a rounded frame",
        "distortion": "Area, distance, direction, and shape are balanced rather than strictly preserved.",
    },
    "gott": {
        "id": "gott", "label": "Gott double-sided disk",
        "property": "azimuthal equidistant",
        "coverage": "whole world as two hemispheres: north in the left disk, south in the right",
        "distortion": "Distances from each pole are true and no hemisphere is split; "
                      "shapes and areas stretch toward the equatorial rim where the disks meet.",
    },
    "cahill": {
        "id": "cahill", "label": "Cahill butterfly",
        "property": "polyhedral gnomonic",
        "coverage": "whole world on an octahedron, unfolded round the North Pole",
        "distortion": "Scale varies little across each face; the world is cut along the fold lines between the lobes.",
    },
    "waterman": {
        "id": "waterman", "label": "Waterman butterfly",
        "property": "polyhedral gnomonic",
        "coverage": "whole world on a truncated octahedron, unfolded round the North Pole",
        "distortion": "Scale varies less than on Cahill's octahedron; cuts fall mostly at sea.",
    },
    "dymaxion": {
        "id": "dymaxion", "label": "Dymaxion (Fuller)", "property": "polyhedral equal-area (Snyder)",
        "coverage": "Twenty equal-area faces with editable seams.",
        "distortion": "Areas are true on every face.",
    },
    "icosahedron": {
        "id": "icosahedron", "label": "Polyhedral (icosahedron)",
        "property": "polyhedral equal-area (Snyder)",
        "coverage": "whole world on the twenty faces of an icosahedron, five, ten and five in a strip",
        "distortion": "Areas are true on every face; angles bend by up to 17° near the corners, "
                      "and the world is cut along eleven edges.",
    },
    "orthographic": {
        "id": "orthographic", "label": "Orthographic globe views",
        "property": "perspective", "coverage": "four overlapping hemispheric views",
        "distortion": "Looks globe-like; scale and shape compress toward each visible horizon.",
    },
    **{
        key: {"id": key, "label": name, "coverage": coverage, "property": kind, "distortion": distortion}
        for key, (name, coverage, kind, distortion) in ATLAS_PROJECTIONS.items() if key != "orthographic"
    },
    "local-atlas-frame": {
        "id": "local-atlas-frame", "label": "Local atlas frame",
        "property": "regional presentation", "coverage": "one continent or region",
        "distortion": "This local illustrated frame is not a complete global projection.",
    },
}


def _projection_contract(view: dict) -> dict:
    projection_id = str(view.get("_projection_id") or "")
    if not projection_id and str(view.get("id") or "") == "globes":
        projection_id = "orthographic"
    if (not projection_id and view.get("layout") == "atlas-plate"
            and view.get("kind") in {"continent", "region"}):
        projection_id = "local-atlas-frame"
    projection_id = projection_id or "equirectangular"
    from .icosahedral import is_turn_id
    from .presentation import split_meridian
    sheet, meridian = (split_meridian(projection_id) if "-meridian-" in projection_id
                       else (projection_id, 0.0))
    row = dict(PROJECTION_PRESENTATIONS.get(
        "icosahedron" if is_turn_id(projection_id) else sheet,
        PROJECTION_PRESENTATIONS["equirectangular"]))
    if sheet == "orthographic" and str(view.get("id")) != "globes":
        name, coverage, kind, distortion = ATLAS_PROJECTIONS[sheet]
        row.update(label=name, coverage=coverage, property=kind, distortion=distortion)
    if projection_id.startswith("dymaxion-"):
        row = {**PROJECTION_PRESENTATIONS["dymaxion"], "id": projection_id}
    if is_turn_id(projection_id):
        # The icosahedron turned to keep this world's land whole: the id
        # carries the turn, so the viewer draws every overlay through it.
        row["id"] = projection_id
        row["turn"] = "fewest-cuts"
    if meridian:
        # A flat sheet opened about the author's meridian: the id carries it,
        # so every overlay and pointer reading is drawn through it.
        row["id"] = projection_id
        row["central_meridian"] = meridian
    row["source_grid"] = "equirectangular spherical simulation cells"
    return row


def _domestication_interaction_points(world_dir: str) -> list[dict]:
    """Return the real hit targets behind numbered agricultural cradles."""
    report = read_json(os.path.join(world_dir, "domestication.json"), {}) or {}
    crop_names = {
        str(row.get("id")): str(row.get("name") or row.get("id"))
        for row in (report.get("crops") or [])
        if isinstance(row, dict) and row.get("id")
    }
    points = []
    for index, centre in enumerate(report.get("centres") or [], 1):
        if not isinstance(centre, dict):
            continue
        try:
            latitude = float(centre["latitude_deg"])
            longitude = float(centre["longitude_deg"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(latitude) and math.isfinite(longitude)
                and -90.0 <= latitude <= 90.0):
            continue
        crops = [
            crop_names.get(str(crop), str(crop).replace("_", " ").title())
            for crop in (centre.get("founder_crops") or [])
        ]
        points.append({
            "id": str(centre.get("id") or f"cradle_{index:02d}"),
            "kind": "agricultural_cradle",
            "number": index,
            "label": f"Agricultural cradle #{index}",
            "detail": (f"Founder crops: {', '.join(crops)}" if crops
                       else "Open the saved farming evidence for this cell."),
            "latitude": round(latitude, 6),
            "longitude": round((longitude + 180.0) % 360.0 - 180.0, 6),
            "overlay_key": "cradles",
            "inspector_section": "cell-section-story",
        })
    return points


def _source_field_names(view: dict) -> tuple[str, ...]:
    view_id = str(view.get("id") or "")
    if view_id in SCALED_VIEW_REGISTRY:
        fields = set(scaled_view_required_fields(view_id))
        fields.update((view.get("dynamic") or {}).get("optional_source_fields", ()))
        if view_id == "geological_survey" and any(
                row["key"].startswith("boundary_")
                for row in (view.get("dynamic") or {}).get("categories", [])):
            fields.add("boundary_type")
        return tuple(sorted(fields))
    if view_id in STATIC_VIEW_SOURCE_FIELDS:
        return tuple(STATIC_VIEW_SOURCE_FIELDS[view_id])
    if view_id.startswith("style_"):
        style = view_id.removeprefix("style_")
        return tuple(STYLE_SOURCE_FIELDS.get(
            style, DEFAULT_STYLE_SOURCE_FIELDS))
    if view_id == "vector_sheet":
        return VECTOR_SOURCE_FIELDS
    if view_id.startswith("atlas_"):
        return ATLAS_SOURCE_FIELDS
    # A projection row is a durable output discovered from disk. Its filename
    # does not encode which map was projected, so claiming source fields would
    # be guesswork; the source artifact route below records the honest answer.
    return ()


def _field_unit(field: str) -> str:
    if field in MAP_FIELD_UNITS:
        return MAP_FIELD_UNITS[field]
    if field.startswith("resource_"):
        return "relative prospectivity"
    raise KeyError(f"map source field has no declared unit: {field}")


def _availability_routes(view: dict) -> list[dict]:
    view_id = str(view.get("id") or "")
    routes: list[dict] = []
    definition = next(
        (row for row in STATIC_MAP_VIEWS if row["id"] == view_id), None)
    if definition and view_id != "sailing_chart":
        candidates = definition.get("filenames") or (
            definition.get("filename"),)
        routes.append({
            "id": "durable_product",
            "any_files": [str(item) for item in candidates if item],
            "all_files": [],
            "all_fields": [],
        })
    if view_id in SCALED_VIEW_REGISTRY:
        routes.append({
            "id": "saved_field_render",
            "any_files": [],
            "all_files": [
                "world_data.npz",
                *sorted(scaled_view_required_files(view_id)),
            ],
            "all_fields": sorted(scaled_view_required_fields(view_id)),
        })
    elif view_id == "sailing_chart":
        routes.append({"id": "saved_field_render", "any_files": [],
                       "all_files": ["world_data.npz"],
                       "all_fields": list(sheet_density.SAILING_FIELDS)})
    elif view_id.startswith("style_"):
        style = view_id.removeprefix("style_")
        routes.append({
            "id": "durable_product", "any_files": [
                f"styles/style_{style}.png"],
            "all_files": [], "all_fields": [],
        })
        if style in STYLE_TITLES:
            routes.append({
                "id": "saved_field_render", "any_files": [],
                "all_files": ["world_data.npz"],
                "all_fields": list(_source_field_names(view)),
            })
    elif view_id == "vector_sheet":
        routes.extend([
            {
                "id": "durable_product",
                "any_files": ["vectors/world_map.svg"],
                "all_files": [], "all_fields": [],
            },
            {
                "id": "saved_field_render", "any_files": [],
                "all_files": ["world_data.npz"],
                "all_fields": list(VECTOR_SOURCE_FIELDS),
            },
        ])
    elif view_id.startswith("atlas_"):
        source_file = view.get("_source_file") or (
            os.path.join("plates", sheet_name(sheet_stem(str(view["download_name"]))))
            if view.get("download_name") else None)
        routes.append({
            "id": "durable_product",
            "any_files": [str(source_file)] if source_file else [],
            "all_files": [], "all_fields": [],
        })
    elif view_id.startswith("projection_"):
        source_file = view.get("_source_file") or view.get("download_name")
        routes.append({
            "id": "durable_product",
            "any_files": [str(source_file)] if source_file else [],
            "all_files": [], "all_fields": [],
        })
    return routes


def _availability_contract(view: dict, routes: list[dict]) -> dict:
    if view.get("available"):
        return {
            "status": "available", "reason": None,
            "message": "Available for this saved world.",
            "prerequisites": {"any_of": routes},
        }
    resolution_reason = str(
        (view.get("resolution") or {}).get("reason") or "")
    if view.get("create_action"):
        reason = "not_rendered_but_creatable"
        message = str(view.get("description") or
                      "This map can be created from saved world data.")
    else:
        reason = (resolution_reason
                  if resolution_reason in UNAVAILABLE_REASON_MESSAGES
                  else "not_generated")
        detail = str(view.get("description") or "").strip()
        message = UNAVAILABLE_REASON_MESSAGES[reason]
        if view.get("source_issue"):
            message += " " + view["source_issue"]
        if detail:
            message = f"{message} {detail}"
    return {
        "status": "unavailable", "reason": reason, "message": message,
        "prerequisites": {"any_of": routes},
    }


def _visual_contract(view: dict) -> dict:
    view_id = str(view.get("id") or "")
    dynamic = view.get("dynamic") or {}
    mode = str(dynamic.get("mode") or "")
    value_scale = view.get("value_scale") or dynamic.get("value_scale")
    embedded_legend = view_id in {
        "sailing_chart",
        "tectonics", "glacial", "tides", "biome_key",
        "seasonal_temperature", "seasonal_precipitation",
    }
    if value_scale:
        legend = {"mode": "continuous", "available": True,
                  "source": "value_scale"}
    elif mode == "natural":
        legend = {"mode": "illustrative", "available": True,
                  "source": "dynamic.colour_key"}
    elif mode == "variants":
        legend = {"mode": "variant", "available": True,
                  "source": "dynamic.variants"}
    elif mode == "categories":
        legend = {"mode": "categorical", "available": True,
                  "source": "dynamic.categories"}
    elif view.get("legend"):
        legend = {"mode": "categorical", "available": True,
                  "source": str(view["legend"])}
    elif embedded_legend or view.get("layout") == "legend-sheet":
        legend = {"mode": "embedded", "available": True,
                  "source": "rendered_product"}
    else:
        legend = {
            "mode": "none", "available": False,
            "source": None,
            "reason": "This product communicates through its drawing and description.",
        }

    spec = SCALED_VIEW_REGISTRY.get(view_id) or {}
    if value_scale and spec.get("scalar"):
        palette_id = str(spec["scalar"].get("cmap") or view_id)
    elif mode == "natural":
        palette_id = "natural-colour-illustration"
    elif mode == "variants":
        palette_id = "variant-selectable"
    elif mode == "categories":
        palette_id = "category-colours"
    elif view_id == "relief":
        palette_id = "hypsometric-relief"
    elif view_id.startswith("style_"):
        palette_id = view_id
    else:
        palette_id = "embedded-in-product"

    title = str(view.get("title") or view_id)
    description = str(view.get("description") or "")
    return {
        "palette": {"id": palette_id, "runtime_legend": legend["available"]},
        "legend": legend,
        "accessibility": {
            "alt_text": f"{title} map for the active world",
            "long_description": description,
            "colour_dependency": (
                "legend-supported" if legend["available"]
                else "description-only"
            ),
        },
    }


def _invalidation_stages(view: dict) -> tuple[str, ...]:
    view_id = str(view.get("id") or "")
    if view_id in VIEW_INVALIDATION_STAGES:
        return VIEW_INVALIDATION_STAGES[view_id]
    if view_id == "style_realms":
        return ("settlement", "render")
    if view_id.startswith("style_") or view_id == "vector_sheet":
        return ("render",)
    if view_id.startswith("atlas_"):
        return ("atlas",)
    if view_id.startswith("projection_"):
        return ("render",)
    return ()


def _cache_contract(view: dict, stages: tuple[str, ...]) -> dict:
    view_id = str(view.get("id") or "")
    dynamic = bool(view.get("dynamic"))
    if view_id == "sailing_chart":
        mode = "content-addressed+parameterized"
        key = {"algorithm": "sha256", "function": "world.sheet_density.cache_key",
               "inputs": ["world_data.npz", "world_config.json", "world_summary.json",
                          "transport_source.json", "atlas_source.json", "view_id", "scale",
                          f"sheet_render_version:{sheet_density.SHEET_RENDER_VERSION}"]}
    elif view_id in SCALED_VIEW_REGISTRY:
        spec = SCALED_VIEW_REGISTRY[view_id]
        inputs = [
            *SCALED_SOURCE_DEPENDENCIES,
            *tuple(spec.get("cache_dependencies") or ()),
            *sorted(scaled_view_required_files(view_id)),
            "view_id", "scale", "variant", "dynamic_filters",
            "origin", "season", "direction", "sea_level_delta", "species", "compare_species",
            f"scaled_render_version:{SCALED_RENDER_VERSION}",
        ]
        mode = "content-addressed+parameterized" if dynamic else "content-addressed"
        key = {
            "algorithm": "sha256",
            "function": "world.upsample.scaled_source_cache_key",
            "inputs": list(dict.fromkeys(inputs)),
        }
    elif dynamic:
        mode = "parameterized-memory"
        key = {
            "algorithm": "sha256",
            "function": "world.render_cache.key",
            "inputs": [
                "world_data_path", "world_data_mtime_ns", "view_id",
                "selected_categories", "selected_variant", "overlays",
                "render_config",
            ],
        }
    elif view_id.removeprefix("style_") in STYLE_TITLES:
        mode = "versioned-derived-product"
        key = {
            "algorithm": "saved-source+renderer-version",
            "function": "world.styles.saved_derived_style_needs_refresh",
            "inputs": ["style_id", "DERIVED_STYLE_VERSIONS", "world_data.npz", "world_config.json", "hydrology_graph.json", "names"],
        }
    else:
        mode = "durable-product"
        key = {
            "algorithm": "saved-artifact",
            "function": None,
            "inputs": ["world_id", "download_name"],
        }
    return {
        "mode": mode, "key": key,
        "invalidation_stages": list(stages),
    }


def _evidence_classes_for_view(view: dict) -> tuple[str, ...]:
    view_id = str(view.get("id") or "")
    primary = MAP_EVIDENCE_CLASS_BY_ID.get(view_id)
    if primary is None and (view_id.startswith("style_")
                            or view_id.startswith("atlas_")
                            or view_id.startswith("projection_")
                            or view_id == "vector_sheet"):
        primary = "render_only_detail"
    if primary is None and view_id == "imported_map":
        # The author's own picture, placed over the simulated surroundings.
        primary = "authored_override"
    if primary is None:
        raise KeyError(f"map has no evidence classification: {view_id}")
    classes = [primary]
    if view_id == "sailing_chart":
        classes.extend(("simulated_field", "authored_override"))
    if (view_id in {"realms", "states", "counties", "civilization", "landmarks_routes"}
            or view_id == "style_realms"
            or (view_id.startswith("atlas_")
                and view.get("variant") != "unlabelled")):
        classes.append("authored_override")
    if view_id in {"rock_types", "rock_families"} and (view.get("dynamic") or {}).get("authored_regions"):
        classes.append("authored_override")
    if view_id == "landmarks_routes":
        classes.append("heuristic")
    return tuple(dict.fromkeys(classes))


def _evidence_scale(resolution: dict) -> dict:
    simulation = resolution.get("simulation_dimensions")
    render = resolution.get("source_dimensions")
    km_per_cell = resolution.get("km_per_cell")
    parts = []
    if simulation:
        parts.append(
            Text("{width}×{height} simulation", width=simulation["width"], height=simulation["height"]))
    if km_per_cell is not None:
        parts.append(Text("~{distance} km/cell", distance=Figure(float(km_per_cell), ".1f")))
    if resolution.get("mode") == "vector":
        parts.append(Text("vector drawing"))
    elif render:
        parts.append(Text("{width}×{height} current drawing", width=render["width"], height=render["height"]))
    if not parts:
        parts.append(Text("scale unavailable for this durable product"))
    return {
        "simulation": simulation,
        "render": render,
        "km_per_simulation_cell": km_per_cell,
        "drawing_density_mode": resolution.get("mode"),
        "statement": Joined(parts, " · "),
    }


def _evidence_contract(view: dict, field_names: tuple[str, ...]) -> dict:
    classes = _evidence_classes_for_view(view)
    definitions = {
        row["id"]: row for row in MAP_EVIDENCE_CLASSES}
    primary = classes[0]
    limitations = [Text(EVIDENCE_CLASS_LIMITATIONS[primary])]
    specific = MAP_SPECIFIC_LIMITATIONS.get(str(view.get("id") or ""))
    if specific:
        limitations.insert(0, Text(specific))
    resolution_notice = str(
        ((view.get("resolution") or {}).get("honesty") or {}).get(
            "notice") or "").strip()
    if resolution_notice:
        if resolution_notice.startswith(sheet_density.SHEET_NOTICE + " "):
            sheet_note = resolution_notice.removeprefix(sheet_density.SHEET_NOTICE + " ")
            limitations.append(Joined([Text(sheet_density.SHEET_NOTICE), Text(sheet_note)]))
        else:
            limitations.append(Text(resolution_notice))
    return sidecars({
        "primary_class": primary,
        "primary_label": Text(definitions[primary]["label"]),
        "included_classes": list(classes),
        "classification_summary": Text(definitions[primary]["description"]),
        "known_limitations": limitations,
        "scale": _evidence_scale(view.get("resolution") or {}),
        "provenance": {
            "source_fields": list(field_names),
            "source_kind": (
                "saved_numeric_fields" if field_names
                else "durable_rendered_artifact"),
            "author_state_included": "authored_override" in classes,
            **({'derivation_version': 2,
                'snow_reflection_basis': (((view.get('dynamic') or {}).get('recipe') or {}).get(
                    'snow_reflection', 'saved evidence unavailable'))}
               if view.get('id') == 'uv_exposure' else {}),
        },
    })


def _map_contract(view: dict) -> dict:
    view_id = str(view.get("id") or "")
    field_names = _source_field_names(view)
    routes = _availability_routes(view)
    stages = _invalidation_stages(view)
    map_type = _map_type(view)
    download_name = str(view.get("download_name") or "")
    file_format = "svg" if map_type == "vector" else (
        os.path.splitext(download_name)[1].lstrip(".").lower() or "png")
    resolution = view.get("resolution") or {}
    groups = {group["id"]: group for group in MAP_GROUPS}
    group_id = str(view.get("group") or "")
    return {
        "schema_version": MAP_CONTRACT_SCHEMA_VERSION,
        "id": view_id,
        "label": str(view.get("title") or view_id),
        "group": {
            "id": group_id,
            "label": str((groups.get(group_id) or {}).get("title") or group_id),
        },
        "description": str(view.get("description") or ""),
        "source": {
            "fields": [
                {"id": field, "unit": _field_unit(field)}
                for field in field_names
            ],
            "artifacts": sorted({
                filename
                for route in routes
                for filename in [
                    *route.get("any_files", []), *route.get("all_files", [])]
            } | (set(sheet_density.SHEET_REGISTRY["sailing_chart"]["dependencies"])
                 if view.get("id") == "sailing_chart" else set())),
            "field_provenance": (
                "saved_numeric_fields" if field_names
                else "durable_rendered_artifact"
            ),
        },
        "delivery": {
            "map_type": map_type,
            "layout": str(view.get("layout") or "world-map"),
            "inspectable": bool(view.get("inspectable")),
        },
        "projection": dict(view.get("projection") or _projection_contract(view)),
        "resolution": {
            "simulation": resolution.get("simulation_dimensions"),
            "render": resolution.get("source_dimensions"),
            "km_per_simulation_cell": resolution.get("km_per_cell"),
            "drawing_density_mode": resolution.get("mode"),
            "drawing_density_selectable": bool(resolution.get("selector")),
            "simulation_resolution_unchanged": bool(
                resolution.get("simulation_resolution_unchanged", True)),
        },
        "availability": _availability_contract(view, routes),
        "visual_encoding": _visual_contract(view),
        "evidence": _evidence_contract(view, field_names),
        "cache": _cache_contract(view, stages),
        "export": {
            "direct_download": bool(view.get("available") and view.get("url")),
            "formats": [file_format],
            "high_density_png": bool(resolution.get("selector")),
            "vector": map_type == "vector",
            "provenance_sidecar": True,
        },
        "test_reference": "tests/test_map_contract.py",
    }


def map_contract_report(views_or_catalog) -> dict:
    """Deterministic governance findings for one resolved map catalogue."""
    views = (views_or_catalog.get("views", [])
             if isinstance(views_or_catalog, dict) else list(views_or_catalog))
    ids: dict[str, int] = {}
    for view in views:
        ids[str(view.get("id") or "")] = ids.get(
            str(view.get("id") or ""), 0) + 1
    duplicate_ids = sorted(view_id for view_id, count in ids.items() if count > 1)
    missing_source_units = sorted({
        field.get("id")
        for view in views
        for field in ((view.get("contract") or {}).get("source") or {}).get(
            "fields", [])
        if not field.get("unit")
    })
    missing_invalidation = sorted(
        str(view.get("id") or "") for view in views
        if not ((view.get("contract") or {}).get("cache") or {}).get(
            "invalidation_stages"))
    unavailable_without_reason = sorted(
        str(view.get("id") or "") for view in views
        if not view.get("available") and not (
            ((view.get("contract") or {}).get("availability") or {}).get(
                "reason")
            and ((view.get("contract") or {}).get("availability") or {}).get(
                "message"))
    )
    missing_accessibility = sorted(
        str(view.get("id") or "") for view in views
        if not ((((view.get("contract") or {}).get("visual_encoding") or {}).get(
            "accessibility") or {}).get("alt_text")))
    missing_evidence = sorted(
        str(view.get("id") or "") for view in views
        if not (
            ((view.get("contract") or {}).get("evidence") or {}).get(
                "primary_class")
            and ((view.get("contract") or {}).get("evidence") or {}).get(
                "known_limitations")
            and (((view.get("contract") or {}).get("evidence") or {}).get(
                "scale") or {}).get("statement")
            and ((view.get("contract") or {}).get("export") or {}).get(
                "provenance_sidecar")))
    return {
        "contract_schema_version": MAP_CONTRACT_SCHEMA_VERSION,
        "catalog_schema_version": MAP_CATALOG_SCHEMA_VERSION,
        "summary": {
            "views": len(views),
            "available": sum(bool(view.get("available")) for view in views),
            "unavailable": sum(not bool(view.get("available")) for view in views),
            "duplicate_id": len(duplicate_ids),
            "missing_source_unit": len(missing_source_units),
            "missing_invalidation": len(missing_invalidation),
            "unavailable_without_reason": len(unavailable_without_reason),
            "missing_accessibility": len(missing_accessibility),
            "missing_evidence": len(missing_evidence),
        },
        "findings": {
            "duplicate_id": duplicate_ids,
            "missing_source_unit": missing_source_units,
            "missing_invalidation": missing_invalidation,
            "unavailable_without_reason": unavailable_without_reason,
            "missing_accessibility": missing_accessibility,
            "missing_evidence": missing_evidence,
        },
    }


def apply_picture_revisions(views: list, world_dir: str) -> None:
    """Stamp picture addresses with the build and inputs at their installed location."""
    world_stamp = _world_stamp(world_dir)
    revisions = {}
    for view in views:
        for owner, key in ((view, "url"), (view, "original_url"), (view.get("dynamic") or {}, "endpoint")):
            url = owner.get(key)
            if url:
                if world_stamp:
                    url = _with_query(url, "world_revision", world_stamp)
                owner[key] = _with_picture_revision(url, world_dir, revisions)


def build_map_catalog(world_id: str, world_dir: str, *, with_revisions: bool = True) -> dict:
    """Return the complete ordered dashboard catalogue for one saved world."""
    resolution_context = _saved_grid_context(world_dir)
    views = []
    for item in STATIC_MAP_VIEWS:
        views.append(_view_row(world_id, world_dir, item))
        # Each view reads its own saved fields; what it freed seldom fits the
        # next view's arrays and stays resident on macOS until released.
        release_freed_blocks()
    has_numeric_world = os.path.isfile(os.path.join(world_dir, "world_data.npz"))

    from .styles import saved_derived_style_needs_refresh
    for key, title in STYLE_TITLES.items():
        filename = os.path.join("styles", f"style_{key}.png")
        available = os.path.isfile(os.path.join(world_dir, filename))
        required = {"elevation", "land", "is_river", "lake"}
        can_derive = has_numeric_world and required.issubset(resolution_context["fields"])
        available = available or can_derive
        deferred = can_derive and saved_derived_style_needs_refresh(world_dir, key)
        views.append({
            "id": f"style_{key}",
            "group": "cartography",
            "title": title,
            "description": STYLE_DESCRIPTIONS[key],
            "render_state": "deferred" if deferred else ("ready" if available else "unavailable"),
            "deferred_message": "Drawn from saved world fields when you open or export this style." if deferred else None,
            "available": available,
            "inspectable": True,
            "layout": "world-map",
            "url": (f"/api/worlds/{quote(world_id, safe='')}/styles/{key}"
                    if available else None),
            "download_name": f"style_{key}.png",
            "_source_file": filename if os.path.isfile(
                os.path.join(world_dir, filename)) else None,
        })

    # The picture an author imported, placed where the import put it, so the
    # map they brought stays a map of this world (world.imported_map).
    if os.path.isfile(os.path.join(world_dir, "imported_map.png")):
        views.append({
            "id": "imported_map",
            "group": "cartography",
            "title": "Your map, as imported",
            "description": "The picture you imported, placed where its coastline was read. Around a regional map the simulated world is shown lightly washed. Pins, journeys and places line up over it.",
            "available": True,
            "inspectable": True,
            "layout": "world-map",
            "url": _file_url(world_id, "imported_map.png"),
            "download_name": "imported_map.png",
            "_source_file": "imported_map.png",
        })

    # The vector sheet is the one view that never blurs at any zoom, because
    # it carries traced coastlines rather than pixels. It belongs beside the
    # cartographic styles rather than buried in the export menu.
    if has_numeric_world or os.path.isfile(
            os.path.join(world_dir, "vectors", "world_map.svg")):
        views.append({
            "id": "vector_sheet",
            "group": "cartography",
            "title": "Vector sheet (zooms without blurring)",
            "description": "Traced coastlines, lakes, rivers and roads as scalable vectors. Sharp at any magnification, and the same file opens in Illustrator or Inkscape.",
            "available": True,
            "inspectable": False,
            "layout": "world-map",
            "url": f"/api/worlds/{quote(world_id, safe='')}/export/svg",
            "download_name": f"{world_id}_world_map.svg",
            "_source_file": os.path.join("vectors", "world_map.svg"),
        })

    # Plates are kept as WebP (world/sheet_files.py) and handed out as PNG:
    # ``url`` is the stored file, ``download_name`` the PNG it downloads as.
    plates_dir = os.path.join(world_dir, "plates")
    named_world_path = find_sheet(os.path.join(plates_dir, WORLD_PLATE_FILENAME))
    unlabelled_world_path = find_sheet(os.path.join(
        plates_dir, WORLD_UNLABELLED_FILENAME))
    found_world_plate = named_world_path is not None

    if found_world_plate:
        relative = os.path.join("plates", os.path.basename(named_world_path))
        views.append({
            "id": "atlas_world_named",
            "group": "atlas",
            "title": "Illustrated world — named",
            "description": "The canonical illustrated world sheet with its cartographic names and title.",
            "available": True,
            "inspectable": False,
            "layout": "atlas-plate",
            "url": _file_url(world_id, relative),
            "download_name": png_name(WORLD_PLATE_FILENAME),
            "kind": "world",
            "source_file": "00-world",
            "variant": "named",
            "label_mode": "full",
            "_source_file": relative,
        })

    unlabelled_available = unlabelled_world_path is not None
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    has_world_record = any(
        row.get("kind") == "world"
        and str(row.get("variant") or "named") != "unlabelled"
        for row in [*(summary.get("atlas_plates") or []),
                    *((summary.get("atlas_render") or {}).get("deferred") or [])]
    )
    can_create_unlabelled = (
        not unlabelled_available
        and found_world_plate
        and os.path.isfile(os.path.join(world_dir, "atlas_source.json"))
        and has_numeric_world
        and has_world_record
    )
    unlabelled_relative = os.path.join("plates", os.path.basename(
        unlabelled_world_path or WORLD_UNLABELLED_FILENAME))
    unlabelled_view = {
        "id": "atlas_world_unlabelled",
        "group": "atlas",
        "title": "Illustrated world — no labels",
        "description": (
            "The same illustrated geography and apparatus without names, "
            "named legend rows, or cartouche text."
            if unlabelled_available else
            "Create the no-label companion from saved fields without "
            "re-running the simulation."
            if can_create_unlabelled else
            # No illustrated world at all: the world was built without the
            # atlas, which is not the same as an old world.
            "Whole-world illustrated atlas without names; generate with the "
            "Full atlas option to create it."
            if not found_world_plate else
            "This older world has no saved atlas source for a no-label "
            "companion; re-simulate it once with the current version."
        ),
        "available": unlabelled_available,
        "inspectable": False,
        "layout": "atlas-plate",
        "url": (_file_url(world_id, unlabelled_relative)
                if unlabelled_available else None),
        "download_name": png_name(WORLD_UNLABELLED_FILENAME),
        "kind": "world",
        "source_file": "00-world",
        "variant": "unlabelled",
        "label_mode": "none",
        "_source_file": (
            unlabelled_relative if unlabelled_available else None),
    }
    if can_create_unlabelled:
        unlabelled_view["create_action"] = {
            "label": "Create no-label version",
            "endpoint": (
                f"/api/worlds/{quote(world_id, safe='')}/atlas/render-unlabelled"
            ),
        }
    views.append(unlabelled_view)

    if os.path.isdir(plates_dir):
        for filename in sorted(os.listdir(plates_dir)):
            if not is_sheet(filename):
                continue
            stem = sheet_stem(filename)
            if stem in {sheet_stem(WORLD_PLATE_FILENAME),
                        sheet_stem(WORLD_UNLABELLED_FILENAME)}:
                continue
            unlabelled = stem.lower().endswith("-unlabelled")
            source_filename = png_name(
                stem[:-len("-unlabelled")] if unlabelled else stem)
            title, kind = _atlas_title(source_filename)
            variant = "unlabelled" if unlabelled else "named"
            relative = os.path.join("plates", filename)
            views.append({
                "id": f"atlas_{_safe_id(os.path.splitext(filename)[0])}",
                "group": "atlas",
                "title": f"{title} — {'no labels' if unlabelled else 'labeled'}",
                "description": (
                    f"Illustrated {kind} atlas plate at its authored scale, "
                    f"{'without name-bearing text' if unlabelled else 'with cartographic labels'}."),
                "available": True,
                "inspectable": False,
                "layout": "atlas-plate",
                "url": _file_url(world_id, relative),
                "download_name": png_name(filename),
                "kind": kind,
                "source_file": os.path.splitext(source_filename)[0],
                "variant": variant,
                "label_mode": "none" if unlabelled else "full",
                "_source_file": relative,
            })

    legacy_atlas = "16_atlas_world.png"
    if not found_world_plate and os.path.isfile(os.path.join(world_dir, legacy_atlas)):
        views.append({
            "id": "atlas_world_named", "group": "atlas",
            "title": "Illustrated world — named", "kind": "world",
            "description": "Whole-world illustrated atlas from an earlier CartoVox format.",
            "available": True, "inspectable": False, "layout": "atlas-plate",
            "url": _file_url(world_id, legacy_atlas),
            "download_name": legacy_atlas,
            "source_file": "00-world",
            "variant": "named", "label_mode": "full",
            "_source_file": legacy_atlas,
        })
        found_world_plate = True
    if not found_world_plate:
        views.append({
            "id": "atlas_world_named", "group": "atlas",
            "title": "Illustrated world — named", "kind": "world",
            "description": "Whole-world illustrated atlas; generate with the Full atlas option to create it.",
            "available": False, "inspectable": False, "layout": "atlas-plate",
            "url": None, "download_name": png_name(WORLD_PLATE_FILENAME),
            "source_file": "00-world",
            "variant": "named", "label_mode": "full",
            "_source_file": None,
        })

    projection_dir = os.path.join(world_dir, "projections")
    if os.path.isdir(projection_dir):
        for root, dirs, files in os.walk(projection_dir):
            # ``presentation*`` folders are the viewer's warped copies of
            # saved sheets (see ``presentation.projected_cache_path``), not
            # maps an author made. They are served in place of their source.
            dirs[:] = [name for name in dirs if not name.startswith("presentation")]
            for filename in sorted(files):
                if not filename.lower().endswith(".png"):
                    continue
                relative = os.path.relpath(os.path.join(root, filename), world_dir)
                projection_name = os.path.basename(root).replace("_", " ").title()
                projection_id = os.path.basename(root).replace("_", "-").lower()
                # The export bundle's Mercator sheets are the Web Mercator square.
                projection_id = {"mercator": "web-mercator"}.get(projection_id, projection_id)
                presentation = PROJECTION_PRESENTATIONS.get(projection_id)
                views.append({
                    "id": f"projection_{_safe_id(relative)}",
                    "group": "projections",
                    "title": f"{projection_name}: {os.path.splitext(filename)[0].replace('_', ' ').title()}",
                    "description": (
                        f"{presentation['property'].title()} projection. "
                        f"{presentation['distortion']}" if presentation else
                        "A previously rendered alternate projection of this world."),
                    "available": True, "inspectable": False,
                    "layout": "projection",
                    "url": _file_url(world_id, relative),
                    "download_name": filename,
                    "_projection_id": projection_id,
                    "_source_file": relative,
                })

    from .presentation import load_presentation

    return _catalogue_record(world_id, world_dir, views, load_presentation(world_dir),
                             resolution_context, summary, with_revisions=with_revisions)


def build_opening_map_catalog(world_id: str, world_dir: str) -> dict | None:
    """Describe the saved home relief while the rest of the catalogue loads."""
    from .presentation import load_presentation
    from .region_travel import is_region_world

    presentation = load_presentation(world_dir)
    from .home_fate import stamp as fate_stamp
    if fate_stamp(world_dir):
        return None
    if presentation.get("home_view", "relief") != "relief" or is_region_world(world_dir):
        return None
    definition = next(item for item in STATIC_MAP_VIEWS if item["id"] == "relief")
    relief = _view_row(world_id, world_dir, definition)
    if not relief["available"]:
        return None
    record = _catalogue_record(world_id, world_dir, [relief], presentation,
                               _saved_grid_context(world_dir), {}, with_revisions=True)
    record["record_part"] = "opening"
    record["groups"] = [group for group in record["groups"] if group["id"] == relief["group"]]
    return record


def _catalogue_record(world_id: str, world_dir: str, views: list[dict], presentation: dict,
                      resolution_context: dict, summary: dict, *, with_revisions: bool) -> dict:
    # The world's presentation: every whole-world sheet that is a plain
    # plate is served in its projection, and the viewer projects its
    # overlays to match. Framed analytical figures, globes, atlas plates
    # and the vector sheet keep their own geometry.
    from .presentation import (describe as describe_projection, appearance_revision,
                               viewing_projection, world_parallels)
    from .map_name_style import revision as name_revision
    from .planet_palette import EARTH, options as planet_palette_options, sky_colour
    presentation["appearance_revision"] = appearance_revision(world_dir)
    sky = sky_colour(presentation.get("planet_palette", EARTH))
    if sky:
        presentation["planet_sky"] = sky
    names_revision = name_revision(presentation)
    # The parallels the grid can mark: this world's equator, tropics and
    # polar circles, from the tilt its seasons see.
    presentation["parallels"] = world_parallels(world_dir)
    # The id the sheets are drawn in: the icosahedron's own turn when the
    # author turned it to keep the land off its cuts.
    projection_id = viewing_projection(world_dir, presentation)
    atlas_projections = {
        sheet_stem(os.path.basename(str(row.get("path") or row.get("file") or ""))):
        row["projection"]
        for row in summary.get("atlas_plates") or [] if row.get("projection")
    }
    for view in views:
        if view.get("layout") == "atlas-plate" and view.get("kind") == "world":
            filename = str(view.get("download_name") or "")
            view["_projection_id"] = atlas_projections.get(sheet_stem(filename)) or (
                "equirectangular" if "world-rectangular" in filename else presentation["projection"])
        # A dynamic view is painted as a bare plate whatever the static
        # sheet behind it looked like, so only a static framed figure is left alone.
        framed = bool(view.get("_framed")) and not view.get("dynamic")
        if view["id"] == "globes" and sky and view.get("available"):
            view["url"] = (f"/api/worlds/{quote(world_id, safe='')}/scaled-map?view=globes&scale=1"
                           f"&appearance_revision={presentation['appearance_revision']}")
        if (view.get("layout", "world-map") != "world-map" or framed
                or view.get("id") == "vector_sheet" or view.get("_projection_id")):
            continue
        for key in ("url", "original_url"):
            if view.get(key):
                view[key] = _with_query(view[key], "projection", projection_id)
        if view.get("dynamic"):
            view["dynamic"]["endpoint"] = _with_query(view["dynamic"]["endpoint"], "projection", projection_id)
        if view.get("url") and (view.get("id") in {"relief", "biomes"} or view.get("dynamic")):
            view["url"] = _with_query(view["url"], "appearance", presentation["map_style"])
            view["url"] = _with_query(view["url"], "appearance_revision", presentation["appearance_revision"])
        elif view.get("url") and view["id"].startswith("style_") and sky:
            view["url"] = _with_query(view["url"], "appearance_revision", presentation["appearance_revision"])
        view["_projection_id"] = projection_id

    # A numeric world can rebuild the clean 1x relief even when an old or
    # partial project lost its durable PNG. Make that recovery path visible.
    for view in views:
        if view.get("id") == "domestication":
            view["interaction_points"] = _domestication_interaction_points(world_dir)
        capability = _resolution_capability(
            world_id, world_dir, view, resolution_context)
        if (capability["mode"] == "saved_field_rerender"
                and not view.get("available")):
            view["available"] = True
            view["url"] = (
                f"{capability['endpoint']}?view={quote(view['id'], safe='')}"
                "&scale=1"
            )
            view["download_name"] = SCALED_SOURCE_FILES[view["id"]]
            view["url"] = _with_query(view["url"], "projection", projection_id)
            view["url"] = _with_query(view["url"], "appearance", presentation["map_style"])
            view["url"] = _with_query(view["url"], "appearance_revision", presentation["appearance_revision"])
            if view["id"] == "relief":
                view["value_scale"] = _relief_scale(world_dir)
            # Availability changed after capability construction; its source
            # dimensions already describe the 1x result that route will draw.
        if view.get("url") and (view["id"].startswith("style_") or view["id"] == "vector_sheet"):
            view["url"] = _with_query(view["url"], "name_revision", names_revision)
        view["resolution"] = capability
        from .map_tile_views import FLOW_VIEWS
        from .map_tiles import TERRAIN_VIEWS, VIEWS as TILE_VIEWS
        # The views drawn as viewport tiles: the ground, and the political,
        # culture, ice and storm maps redrawn from their saved cells, and
        # picture sheets with saved flow fields or a settlement network.
        if view["id"] in TILE_VIEWS and (
                view["id"] in TERRAIN_VIEWS or view.get("available")) and (
                capability["mode"] == "saved_field_rerender"
                or view["id"] in FLOW_VIEWS or view["id"] == "civilization"):
            from .map_tiles import capability as tile_capability
            tiles = tile_capability(world_id, world_dir, view["id"])
            if tiles:
                view["resolution"]["tiles"] = tiles
        view["projection"] = _projection_contract(view)
        # Before the private keys below are dropped: the answer depends on
        # them.
        view["turnable"] = turnable_view(view)
        view["contract"] = _map_contract(view)
        view.pop("_source_file", None)
        view.pop("_source_is_dynamic", None)
        view.pop("_projection_id", None)
        view.pop("_framed", None)
        view.pop("_unavailable_reason", None)

    if with_revisions:
        apply_picture_revisions(views, world_dir)
    from .map_appearance import style_options
    can_style = any(view.get("id") == "relief"
                    and view.get("resolution", {}).get("mode") == "saved_field_rerender"
                    for view in views)
    from .home_fate import stamp as fate_stamp
    if fate_stamp(world_dir) and any(v["id"] == "natural_colour" and v["available"] for v in views):
        presentation = {**presentation, "home_view": "natural_colour"}
    available_count = sum(bool(view.get("available")) for view in views)
    shown = {view["id"] for view in views if view.get("available")}
    task_lines = {}
    for task in map_tasks(views):
        for row in task["views"]:
            task_lines.setdefault(row["id"], row["line"])
    for view in views:
        line = plain_line(view, task_lines)
        if line:
            view["line"] = line
        terms = search_terms(view)
        if terms:
            view["search_terms"] = terms
        related = related_views(view["id"], shown)
        if related:
            view["related"] = related
    return {
        "schema_version": MAP_CATALOG_SCHEMA_VERSION,
        "presentation": {**presentation,
                         "projection_detail": describe_projection(projection_id),
                         "planet_palette_options": planet_palette_options() if can_style else [],
                         "style_options": style_options() if can_style else []},
        "contract_schema_version": MAP_CONTRACT_SCHEMA_VERSION,
        "resolution_contract": dashboard_resolution_contract(),
        "evidence_classes": [dict(row) for row in MAP_EVIDENCE_CLASSES],
        "groups": [dict(group) for group in MAP_GROUPS],
        "tasks": map_tasks(views),
        "views": views,
        "available_count": available_count,
        "total_count": len(views),
        "contract_report": map_contract_report(views),
    }
