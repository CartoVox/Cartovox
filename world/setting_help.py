"""What each setting actually changes — measured, not asserted.

Advanced Settings offers close to three hundred controls, each with at most a
one-line trailing comment beside it and ninety-three with nothing at all. An
author looking at ``magic_cost`` cannot tell whether it moves mountains or only
changes a sentence in the lore, and the honest answer matters: a story
parameter that is quietly assumed to reshape the planet is the same defect as a
physical parameter quietly assumed not to.

So this module answers four questions for every field the studio exposes:

* **What is it** — a plain sentence, authored where the config file had none.
* **What does it reach** — which systems read it. This is *measured* by reading
  the source of every pipeline module and recording where the field is
  actually used, so the answer cannot drift away from the code the way a
  hand-written list would. A field nothing reads is reported as reading
  nothing, which is how two dead controls were found.
* **What would it cost** — how much of the world has to be rebuilt, derived
  from the earliest pipeline stage in its reach.
* **What is it right now** — whether the value in front of the author is the
  built-in default, something the preset chose, or something they changed.

The measurement is the part that makes this different from a help file. Three
prefixes account for essentially every read (``cfg.x``, ``self.cfg.x`` and
``getattr(cfg, "x", ...)``); the handful of fields a driver module reads and
passes on by parameter are declared in :data:`DRIVER_ROUTES`, and a test fails
if a driver grows a read with no declared destination.

Nothing here is a simulation input. The module reads source and config and
returns a description; it never modifies a config, and a test asserts that.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import fields as dataclass_fields
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from world.ui_text import Text
from world.config import (CONFIG, CONFIG_SCHEMA_VERSION, LIMITS,
                          SETTING_CHOICES, PlanetConfig, _HIDDEN_IN_STUDIO,
                          config_schema)

SCHEMA_VERSION = 2
OPTION_CONTRACT_SCHEMA_VERSION = 1

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)


# ---------------------------------------------------------------------------
# The systems a setting can reach
# ---------------------------------------------------------------------------
# ``stage`` is position in the build, and it is what decides rebuild cost: a
# field first read at stage 1 changes everything after it, one read at stage 90
# changes a drawing. ``kind`` is what the author is being told they are
# touching — the distinction UX2 exists to keep honest.
#
# ``None`` for stage means the system is not part of the build at all: an
# inspection surface that reads the setting to report it, or a lab that reruns
# one stage on demand. Those never make a world stale.

SYSTEMS: Tuple[Dict[str, Any], ...] = (
    {"id": "tectonics", "name": "Plate tectonics", "kind": "physical", "stage": 10,
     "detail": "Plates, cratons, boundaries, orogeny and the shape of the land."},
    {"id": "terrain_import", "name": "Imported terrain", "kind": "physical", "stage": 12,
     "detail": "How an author-supplied heightfield is read into elevation."},
    {"id": "seam", "name": "Map seam and centring", "kind": "physical", "stage": 15,
     "detail": "Where the map's left/right edge falls. Rotating it moves every "
               "saved longitude, so it is not purely cosmetic."},
    {"id": "orbit", "name": "Orbit and insolation", "kind": "physical", "stage": 18,
     "detail": "Where the planet is in its year and how much light reaches each latitude."},
    {"id": "climate", "name": "Climate", "kind": "physical", "stage": 20,
     "detail": "Temperature, pressure, winds, currents, moisture transport and rainfall."},
    {"id": "tides", "name": "Tides", "kind": "physical", "stage": 22,
     "detail": "Coastal tidal range from the moon and the sun."},
    {"id": "glaciation", "name": "Glacial history", "kind": "physical", "stage": 25,
     "detail": "Cold-phase ice extent, glacial erosion and retreat deposits."},
    {"id": "hydrology", "name": "Rivers, lakes and erosion", "kind": "physical", "stage": 30,
     "detail": "Depression filling, flow routing, discharge, lakes, deltas and erosion."},
    {"id": "hydrography", "name": "Coastal water", "kind": "physical", "stage": 32,
     "detail": "Shelf seas, estuaries and the shape of inland water."},
    {"id": "biomes", "name": "Biomes", "kind": "biosphere", "stage": 40,
     "detail": "Köppen classification, canopy, reefs and the tree line."},
    {"id": "surface", "name": "Bedrock and soil", "kind": "physical", "stage": 42,
     "detail": "Parent rock, soil depth, fertility and rockiness."},
    {"id": "resources", "name": "Geological resources", "kind": "physical", "stage": 44,
     "detail": "Ore, stone and hydrocarbon prospectivity provinces."},
    {"id": "domestication", "name": "Wild crops and farming", "kind": "biosphere", "stage": 46,
     "detail": "Which founder crops grow where, and where farming could begin."},
    {"id": "civilization", "name": "Settlement suitability", "kind": "society", "stage": 50,
     "detail": "Where people can live, and which places become hearths and cities."},
    {"id": "fantasy", "name": "Places of power", "kind": "narrative", "stage": 55,
     "detail": "The impossible layer: magical regions anchored on physical ground."},
    {"id": "settlement", "name": "Roads, realms and sea lanes", "kind": "society", "stage": 60,
     "detail": "Routes between settlements, political territory and shipping lanes."},
    {"id": "physiography", "name": "Natural regions", "kind": "physical", "stage": 62,
     "detail": "The world's own physiographic regions, derived from relief and climate."},
    {"id": "aquifers", "name": "Aquifers", "kind": "physical", "stage": 64,
     "detail": "Water-bearing bodies, their depth, thickness and recharge."},
    {"id": "names", "name": "Names", "kind": "narrative", "stage": 70,
     "detail": "The naming languages and what every place ends up called."},
    {"id": "render", "name": "Data maps", "kind": "presentation", "stage": 80,
     "detail": "Relief, biome, climate and resource sheets — the measured maps."},
    {"id": "atlas", "name": "Illustrated atlas", "kind": "presentation", "stage": 85,
     "detail": "The drawn cartographic plates, their ink, palette and labels."},
    {"id": "lore", "name": "Lore and prose", "kind": "narrative", "stage": 90,
     "detail": "The written world: history, cultures, religions and the handbook."},

    # Not part of a build. Reading a setting here reports it or reruns one
    # stage on request; it never leaves a committed world out of date.
    {"id": "preview", "name": "Candidate preview", "kind": "tooling", "stage": None,
     "detail": "The fast approximate worlds the seed search offers."},
    {"id": "health", "name": "Simulation health", "kind": "tooling", "stage": None,
     "detail": "The checks that flag when the model is being asked something unrealistic."},
    {"id": "climate_lab", "name": "Climate Lab", "kind": "tooling", "stage": None,
     "detail": "Seasonal scrubber, attribution, profiles and before/after comparison."},
    {"id": "erosion_lab", "name": "Erosion Lab", "kind": "tooling", "stage": None,
     "detail": "The non-destructive erosion bench and its previews."},
    {"id": "coast_lab", "name": "Coast Lab", "kind": "tooling", "stage": None,
     "detail": "What the sea did to the coasts, and a try of other coast settings."},
    {"id": "render_studio", "name": "Render Studio", "kind": "tooling", "stage": None,
     "detail": "Tiled high-resolution and layered render-only export."},
    {"id": "zoom", "name": "Zoom and re-simulation of a window", "kind": "tooling", "stage": None,
     "detail": "The close-up and the downscaled re-simulation of a window."},
    {"id": "nation_brief", "name": "Realm roster", "kind": "tooling", "stage": None,
     "detail": "Checking the realms an author names against the measured ground."},
    {"id": "projection", "name": "Projection and geometry", "kind": "tooling", "stage": None,
     "detail": "Converting between cells, coordinates and distances on the sphere."},
    {"id": "generation_preflight", "name": "Generation cost preflight",
     "kind": "tooling", "stage": None,
     "detail": "Time, selected plate ceiling, output-size range and free-disk "
               "checks shown before a committed build."},
)

_SYSTEM_BY_ID = {s["id"]: s for s in SYSTEMS}

#: Which module belongs to which system. A module missing from here is a
#: failing test rather than a silently unattributed read.
MODULE_SYSTEM: Dict[str, str] = {
    "tectonics": "tectonics",
    "held_lakes": "hydrology",
    "plates": "tectonics",
    "tectonic_intent": "tectonics",
    "tectonic_director": "tectonics",
    "tectonic_provenance": "tectonics",
    # The author's mountain guide is built by the tectonics' own orogeny.
    "mountain_guide": "tectonics",
    "geologic_history": "tectonics",
    "geologic_history_jobs": "tectonics",
    # Age my world: a saved globe's plates run forward (world/geologic_from_world.py).
    "geologic_from_world": "tectonics",
    # Deep Time's saved continuation reads the grid it resumes on.
    "geologic_checkpoint": "tectonics",
    # The stage points a resumed rebuild starts from read the grid it resumes on.
    "stage_points": "tectonics",
    "workshop_shape": "tectonics",
    "frame": "tectonics",
    "terrain_import": "terrain_import",
    # Real Earth: the Earth comparison reads whether the ground is the real ETOPO foundation (K5a).
    "earth_reference": "terrain_import",
    # The import workshop's shared frames (selection, preview, generation).
    "workshop_shape": "terrain_import",
    "relief_guide": "terrain_import",
    # Levels the land the tectonics (or an import) raised.
    "flat_land": "tectonics",
    # Where a disc world's land may stand on its hidden globe.
    "disc_shape": "tectonics",
    # A flat world (docs/design/flat-worlds.md): its grid, plates and relief
    # are its tectonics; its sun is its orbit; the rest of its simulation is
    # its climate.
    "planar_grid": "tectonics",
    "grid_for": "tectonics",
    "flat_tectonics": "tectonics",
    "flat_workshop": "tectonics",
    "flat_sun": "orbit",
    "ringworld": "orbit",
    "ring_globe_detail": "tectonics",
    "ring_landforms": "tectonics",
    "planet_ring": "orbit",
    "real_earth": "terrain_import",
    "earth_coast": "render",
    # Whether a region map holds Earth's measured coast.
    "earth_region_ground": "terrain_import",
    # The measured climate, with the author's warming and seasons laid on it.
    "observed_earth": "climate",
    # The Shaded atlas look (FK-2).
    "shaded_atlas": "render",
    "data_sheets": "render",
    # World Map slope cells carve channels on the saved terrain.
    "world_slope_detail": "hydrology",
    "observed_water": "hydrology",
    # A doughnut planet's size, density and spin: its gravity, day and
    # sunlight round the tube (docs/design/torus-worlds.md).
    "torus_world": "orbit",
    "flat_almanac": "orbit",
    "flat_climate": "climate",
    "flat_currents": "climate",
    "flat_hydrology": "climate",
    "flat_world": "climate",
    # A flat world's ground (soils, resources, crops, aquifers) and its
    # peoples, by the globe's stages on the plane.
    "flat_ground": "surface",
    "flat_peoples": "civilization",
    "flat_publish": "civilization",
    "flat_author": "civilization",
    "flat_regions": "physiography",
    # Wears the shores the tectonics raised back by wave exposure.
    "coastal_erosion": "tectonics",
    # A crisp island's outline, laid on the ground the tectonics raised and
    # drawn on every map finer than its cells; it reads the planet's radius.
    "crisp_coasts": "tectonics",
    "map_intent": "climate",
    "orbit": "orbit",
    # A moon's host: its day, year, tilt, eclipses, light and tide.
    "exomoon": "orbit",
    # Rings, a second star and the sibling planets' sky.
    "planetary_system": "orbit",
    "orrery_chart": "orbit",
    "orrery_editor": "orbit",
    "stellar_neighbourhood": "orbit",
    # Seas boiled away past the runaway-greenhouse edge, when asked: the
    # air the climate is solved under.
    "runaway_greenhouse": "climate",
    "climate": "climate",
    # A strip or ring world's own climate solve.
    "climate_strip": "climate",
    # A tidally locked world's standing circulation, read by the climate.
    "locked_climate": "climate",
    "author_seasons": "climate",
    "climate_zones": "climate",
    # The climate solved again on a saved world's kept terrain.
    "climate_rebuild": "climate",
    # A local rebuild's climate window reads the eddy length.
    "local_climate": "climate",
    # The height of the land ice the climate keeps, which its air reads.
    "ice_sheets": "climate",
    "world_update_job_runners": "climate",
    "tides": "tides",
    # The tide solved on the sea floor, its year and the storms' surge.
    "tide_solver": "tides",
    "tide_year": "tides",
    "storm_surge": "tides",
    # A region world's what-if prevailing wind, laid on the climate's winds.
    "whatif_wind": "climate",
    "glaciation": "glaciation",
    "hydrology": "hydrology",
    # Settled lakes and their per-cell loss laws (lake routing model 2).
    "settled_water": "hydrology",
    # A dam's reservoir and the river's year below it, read from the
    # simulation's seasons (the year's length) on the peoples' rebuild.
    "dams": "settlement",
    "lake_facts": "hydrology",
    "lake_forcing": "hydrology",
    # Bounded drainage cuts on the finished terrain, inside the water stage.
    "drainage_terrain": "hydrology",
    # Overflowing humid basins cut their outlets; it reads the sea level to
    # keep the sea out of a cut.
    "basin_outlets": "hydrology",
    "delta_building": "hydrology",
    # Valleys the sea drowned since the glacial lowstand, after the deltas.
    "coastal_forms": "hydrology",
    # Barriers, lagoons, spits, reefs and atolls, after the drowned valleys.
    "coastal_deposits": "hydrology",
    "built_ground": "hydrology",
    # A local rebuild runs the erosion passes again inside an edit's footprint.
    "local_rebuild": "hydrology",
    # The saved world's runoff sources, drawn ahead for a local rebuild.
    "local_sources": "hydrology",
    # Developer finite-water sessions: the hydrology's own elapsed clock.
    "finite_water_state": "hydrology",
    # A river course's mean flow at its end is its yearly volume over the world's year.
    "hydrology_export": "hydrology",
    # The soil's seasons in order: the hydrology solves them, and the rivers
    # run on what the soil passes on.
    "soil_water": "hydrology",
    # The heightfield datum and its recorded migrations belong to the import.
    "terrain_datum": "terrain_import",
    "terrain_datum_migration": "terrain_import",
    # Ground readings (surface heat, described sand) follow the climate.
    "ground_forcing": "climate",
    "desert_ground": "climate",
    # The cell inspector reads the day length only to word saved readings.
    "cell_inspector": "climate_lab",
    "hydrography": "hydrography",
    "biomes": "biomes",
    "biome_traits": "biomes",
    "custom_biomes": "biomes",
    "author_species": "biomes",
    "surface": "surface",
    "resources": "resources",
    # Places, reaches and names the mineral deposits from the saved geology.
    "deposits": "resources",
    "domestication": "domestication",
    "civilization": "civilization",
    # The world's shape as the trade engine's graph (ES-1).
    "trade_geometry": "civilization",
    # A region map's peoples, settled by the world's suitability weights.
    "region_peoples": "civilization",
    # The author's settlement and realm edits, applied between hearth
    # selection and the realms: it reads realm_source to keep only theirs.
    "feature_edits": "civilization",
    "fantasy": "fantasy",
    # Author-drawn regions place fantasy regions and paint the
    # same layer, so they answer to the same system.
    "region_briefs": "fantasy",
    "settlement": "settlement",
    # Who can reach whom across the sea: read by the sea lanes and the names.
    "contact": "settlement",
    "travel": "settlement",
    "held_passes": "settlement",
    # Which roads a world built from an import gets: generated roads follow
    # who settles it (import_outcomes.road_fields).
    "import_outcomes": "settlement",
    "physiography": "physiography",
    "aquifers": "aquifers",
    "names": "names",
    "naming": "names",
    "render": "render",
    "map_worker": "render",
    "dynamic_maps": "render",
    "environment_maps": "render",
    "map_catalog": "render",
    "map_tiles": "render",
    # Explore in 3D reads a flat world's or ring's shape to build its ground.
    "flythrough": "render",
    # The Satellite map look and its season clouds: drawn from saved fields.
    "satellite": "render",
    "satellite_clouds": "render",
    "satellite_overlays": "render",
    # The weather year, clouds and night over a continent's or region's map.
    "frame_weather": "render",
    "shaded_atlas": "render",
    "sea_ice": "render",
    "hazard_maps": "render",
    "styles": "render",
    "subcell": "render",
    "atlas": "atlas",
    # Atlas closer looks hide lakes the plate would not show.
    "plate_zoom_finer": "atlas",
    # A flat world's plates are framed on its sheet.
    "flat_atlas": "atlas",
    "atlas_stages": "atlas",
    "deferred_atlas": "atlas",
    "author_plates": "atlas",
    # The author's edits to the plates: frames and plates of their own.
    "atlas_plate_edits": "atlas",
    # Plates framed on every saved realm or an author's rectangle after a build.
    "atlas_subjects": "atlas",
    # A campaign's player copy draws the same plates again.
    "player_atlas": "atlas",
    # The bound atlas and its legend read the plates' own drawing settings
    # (the brushes, the palette, whether ley lines are drawn) to key them.
    "pdf_atlas": "atlas",
    "atlas_legend": "atlas",
    "performance": "atlas",
    "generation_quality": "atlas",
    "cartographer_packs": "atlas",
    "labels": "atlas",
    "lore": "lore",
    "handbook": "lore",
    "codex": "lore",
    "lore_map": "lore",
    "preview": "preview",
    "card_climate": "preview",
    "thesis_places": "preview",
    # Candidate search scores throwaway previews against the brief.
    "search": "preview",
    # An imported or drawn map's candidate cards: the build's first steps on
    # a small grid, one per seed.
    "import_candidates": "preview",
    # Create's candidate cards: their ground, the map they read and its shape.
    "candidate_ground": "preview",
    "candidate_import": "preview",
    "candidate_reading": "preview",
    "candidate_shape": "preview",
    # The brief reading's setup checks: advice on coupled settings, never a
    # change to them.
    "create_setup_checks": "preview",
    # The Sculptor's quick look: a coarse climate, river and biome solve over
    # pending edits, like the seed preview a throwaway run.
    "quick_look": "preview",
    # Create's shape candidates: ground, imported foundation, latitude
    # reading and the read-only shape requests behind each card.
    "candidate_ground": "preview",
    "candidate_import": "preview",
    "candidate_reading": "preview",
    "candidate_shape": "preview",
    "health": "health",
    "health_places": "health",
    # Reality check by season (TP-6): reads the saved seasons against Earth.
    "earth_seasons": "health",
    "health_repair": "health",
    "metrics": "health",
    "climate_lab": "climate_lab",
    "climate_explain": "climate_lab",
    # Plays the saved seasons as a year; reads the orbit only to date them.
    "weather_year": "climate_lab",
    "weather_events": "climate_lab",
    "weather_route": "climate_lab",
    "weather_sheet": "climate_lab",
    # Twelve monthly satellite-look plates and a looping GIF from saved seasons.
    "seasonal_plates": "climate_lab",
    # Sky & planet, opened from the Weather drawer: the saved star, orbit
    # and moon drawn as a sky; it saves nothing.
    "sky_observatory": "climate_lab",
    "wind_map": "climate_lab",
    "moon_study": "climate_lab",
    "body_maps": "climate_lab",
    # A place's almanac: the saved sun, moon and tides for one place's year.
    "place_almanac": "climate_lab",
    # A place's weather station card (TP-4), the day's two-level weather
    # (TP-1) and the planet what-if preview (PW-1): readings beside the
    # saved climate that save nothing.
    "station_card": "climate_lab",
    "weather_synoptic": "climate_lab",
    "planet_whatif": "climate_lab",
    # The planet card's own sentences about the spin and the sky; they ask
    # rotation_sign which way the planet turns (HELPER_READS).
    "celestial": "climate_lab",
    # The description reader asks which way the planet turns to say a
    # retrograde cue is already applied.
    "brief": "preview",
    # A place's dossier and the hover reading say where the sun rises.
    "gazetteer": "lore",
    "hover_reading": "render",
    "calendar": "climate_lab",
    "calendar_designer": "climate_lab",
    "sky_dates": "climate_lab",
    "calendar_export": "climate_lab",
    # The sky tool's catalogue drawn as printable star charts.
    "star_chart": "climate_lab",
    # The constellations as lore: seasons, risings, Sky pages and handouts.
    "sky_lore": "climate_lab",
    # The planet beside Earth in Sky & planet; it saves nothing.
    "planet_comparison": "climate_lab",
    "moon_stability": "climate_lab",
    # The impact history the sky tool and World facts read; it saves nothing.
    "impact_history": "climate_lab",
    "erosion_lab": "erosion_lab",
    "coast_lab": "coast_lab",
    "render_studio": "render_studio",
    # Draws and exports saved regional ground without running the simulation.
    "regional_art": "render_studio",
    # A black-and-white map of the saved world at a book's trim; saves nothing
    # but the manuscript figure it is asked for.
    "book_map": "render_studio",
    "downscale": "zoom",
    # The World map's land views read on a sharpened window: its dry line.
    "sharpen_views": "zoom",
    "upsample": "zoom",
    # A child map re-simulated at a finer scale: the HD region's zoom, kept.
    "regional_refinement": "zoom",
    # A marked section baked at finer detail re-simulates its window the same way (K8 [l]).
    "detail_sections": "zoom",
    "regional_refinement_simulation": "zoom",
    # Nested refinement derives the child's inputs from its immediate parent.
    "regional_inheritance": "zoom",
    # Frames each continent of a saved world for a continent map, finer than
    # the world as the zoom is; it reads the saved world, not the settings.
    "continents": "zoom",
    # A continent map's tiles, built finer than the world from it: the
    # window and noise every tile shares, its ground, its geology, and the
    # generation that builds and keeps them (phase C2).
    "continent_tiles": "zoom",
    "continent_terrain": "zoom",
    "continent_geology": "zoom",
    "continent_climate": "zoom",
    "continent_hydrology": "zoom",
    "continent_surface": "zoom",
    "continent_generation": "zoom",
    # A continent's Fine and Finest tiles, built where the author looks as
    # region steps over its own tiles (phases C8 and C10).
    "continent_detail": "zoom",
    # Strokes painted on a continent map, folded back into the world's own
    # edit list and laid on the continent's tiles (phase C9).
    "continent_sculpt": "zoom",
    # Strokes painted on a region map, folded back into the world's edit
    # list and laid on every nested step's tiles.
    "region_sculpt": "zoom",
    # What a continent map's finer ground resolves, named in its realms'
    # tongues, the world's places on it, and where each name is lettered at
    # each zoom (phase C6): read from the built tiles, not the settings.
    "continent_features": "zoom",
    "continent_names": "zoom",
    "continent_places": "zoom",
    "continent_labels": "zoom",
    "continent_gazetteer": "zoom",
    # Region maps: any extent of a world framed like a continent and built
    # in nested steps from the world down to a chosen cell size (phase R1).
    "region_maps": "zoom",
    "region_worlds": "zoom",
    "region_steps": "zoom",
    "region_generation": "zoom",
    "region_surface": "zoom",
    # A saved sheet drawn again at 2-4x its size: the zoom's own promise.
    "sheet_density": "zoom",
    "regions": "zoom",
    "nation_brief": "nation_brief",
    # The Nations panel's preview of the ground a nation would claim.
    "nation_preview": "nation_brief",
    "projection": "projection",
    "sphere": "projection",
    "generation_preflight": "generation_preflight",
    # Prices a build or a rebuild for the grid it runs on; it reads the
    # width and height only to quote the time.
    "build_estimate": "generation_preflight",
    # Validates the saved recipe before recovering an interrupted build.
    "rebuild_recovery": "generation_preflight",
    # The save points between stages that a late edit restarts from (RB1).
    "stage_points": "generation_preflight",
    "rebuild_drafts": "generation_preflight",
    # Restores a saved world's records into its output folder before a
    # rebuild; the folder is the only setting it reads.
    "world_reproduction": "generation_preflight",
    # Execution profiles bound resource use; these reads plan the run rather
    # than changing the solver's physical equations.
    "generation_performance": "generation_preflight",
    "low_memory": "generation_preflight",
    # Coordinates a saved recipe's move between quality tiers; it does not
    # itself simulate any system or make a committed world stale.
    "resolution_upgrade": "generation_preflight",
    # Builds compact calibration worlds at reviewed solver budgets; it reads
    # the same recipe fields the generation preflight explains.
    "calibration_world": "generation_preflight",
}

# A few modules legitimately own more than one domain. ``plates.py`` builds
# the tectonic plate field and also plans illustrated-atlas sheets; attributing
# every read in that file to tectonics made output pixel widths look like
# simulation inputs. Keep the exceptional field/module edge explicit while
# the general case remains source-measured.
MODULE_FIELD_SYSTEM: Dict[Tuple[str, str], str] = {
    ("ringworld", "ring_globe"): "tectonics",
    ("ringworld", "ring_inclination_deg"): "tectonics",
    ("ringworld", "ring_node_deg"): "tectonics",
    ("ringworld", "ring_physics_note"): "atlas",
    ("ringworld", "ring_landform"): "tectonics",
    ("ringworld", "ring_sectors"): "tectonics",
    ("ringworld", "ring_pattern_strength"): "tectonics",
    ("ringworld", "ring_rim_height_m"): "tectonics",
    ("ringworld", "ring_air_holder"): "tectonics",
    ("ringworld", "ring_edge_treatment"): "tectonics",
    ("ringworld", "ring_wall_wear"): "tectonics",
    ("ringworld", "ring_keel_thickness_km"): "atlas",
    ("ringworld", "ring_rim_sea_percent"): "tectonics",
    ("ringworld", "ring_globe_mode"): "tectonics",
    ("ringworld", "ring_path_offsets"): "tectonics",
    ("ringworld", "ring_globe_phase_deg"): "tectonics",
    ("ringworld", "ring_globe_land_mode"): "tectonics",
    ("torus_world", "torus_landform"): "tectonics",
    ("torus_world", "torus_pattern_strength"): "tectonics",
    ("torus_world", "torus_physics_note"): "atlas",
    ("plates", "plate_width_world"): "atlas",
    ("plates", "plate_width_continent"): "atlas",
    ("plates", "plate_width_region"): "atlas",
}

#: Modules that read a setting only to hand it to somebody else. Attributing
#: reach to them would say "magic_source affects the build script", which is
#: true and useless. Where each field they read actually lands is declared
#: below, and a test fails if one of these grows an undeclared read.
#: ``composition`` composes the config the stages read (land shape, planet,
#: brief steps, Advanced): it reads a setting to step it, it does not use it.
DRIVERS = ("generate", "override", "studio", "generation_policy", "composition",
           # Starts a new-world job: hands the seed and intent to generate.
           "job_runners")

#: Where a driver-read field is handed on to. Declared because a parameter
#: passed by position cannot be measured from the source the way an attribute
#: read can — this is the one place the module asserts rather than measures,
#: and it is deliberately small.
DRIVER_ROUTES: Dict[str, Tuple[str, ...]] = {
    "story_seed": ("fantasy", "names", "lore"),
    "terrain_class_steer": ("climate",),
    "center_continents": ("seam",),
    "seam_window_km": ("seam",),
    "radius_km": ("tectonics", "climate", "projection"),
    "seasons": ("climate", "render"),
    "fantasy_enabled": ("fantasy",),
    "magic_source": ("lore",),
    "magic_cost": ("lore",),
    "name_apostrophe_policy": ("names",),
    "name_max_syllables": ("names",),
    "data_map_detail_scale": ("render",),
    "data_map_coast_detail": ("render",),
    "plate_max_continents": ("atlas",),
    "plate_max_regions": ("atlas",),
    "plate_width_world": ("atlas",),
    "plate_width_continent": ("atlas",),
    "plate_width_region": ("atlas",),
}


# ---------------------------------------------------------------------------
# Measuring the reach
# ---------------------------------------------------------------------------

_ATTR_READ = re.compile(
    r"\b(?:cfg|config|self\.cfg|self\.config|planet)\.([a-z_][a-z0-9_]*)")
_GETATTR_READ = re.compile(
    r"getattr\(\s*[A-Za-z_][\w.\[\]\"']*\s*,\s*[\"']([a-z_][a-z0-9_]*)[\"']")

#: Helpers in config.py that read settings on their caller's behalf. config.py
#: is not scanned (it *is* the settings), so a module that asks
#: ``rotation_sign(cfg)`` for the spin reads the spin direction without ever
#: naming it, and Spin direction used to be labelled "Inspection only" while
#: it mirrored every wind belt on the planet.
HELPER_READS: Dict[str, Tuple[str, ...]] = {
    "rotation_sign": ("rotation_direction", "axial_tilt_deg"),
    "spin_direction": ("rotation_direction", "axial_tilt_deg"),
}
_HELPER_CALL = re.compile(r"\b(" + "|".join(HELPER_READS) + r")\(")

_reach_cache: Optional[Dict[str, Dict[str, Tuple[str, ...]]]] = None
#: One measurement at a time: the Create sheet's checklist and setting help
#: both ask for it as the app starts, and each used to read every module.
_reach_lock = threading.Lock()


def _source_files() -> List[Tuple[str, str]]:
    """(module name, path) for everything that could read a config field."""
    out = [("generate", os.path.join(_ROOT, "generate.py")),
           ("studio", os.path.join(_ROOT, "studio.py"))]
    for name in sorted(os.listdir(_HERE)):
        # config.py and presets.py *are* the settings; setting_help and
        # setting_preview only describe them. A read in a describer is not
        # reach — setting_preview calls orbit and sphere, and it is those two
        # modules' own reads that say what the setting touches.
        # stage_checkpoint reads settings to key a saved simulation, which
        # shapes nothing either.
        if name.endswith(".py") and name not in ("__init__.py", "config.py",
                                                 "presets.py", "setting_help.py",
                                                 "setting_preview.py",
                                                 "stage_checkpoint.py"):
            out.append((name[:-3], os.path.join(_HERE, name)))
    return out


def measure_reads(force: bool = False) -> Dict[str, Dict[str, Tuple[str, ...]]]:
    """Which modules read each config field, split into systems and drivers.

    Returns ``{field: {"modules": (...), "drivers": (...)}}``. Fields nothing
    reads are absent, which is the point: :func:`inert_fields` asks for exactly
    that set, and a control nothing reads is a control that does nothing.
    """
    if _reach_cache is not None and not force:
        return _reach_cache
    with _reach_lock:
        if _reach_cache is not None and not force:
            return _reach_cache
        return _measure_reads()


def _measure_reads() -> Dict[str, Dict[str, Tuple[str, ...]]]:
    global _reach_cache

    sources = [(module, path) for module, path in _source_files() if os.path.isfile(path)]
    if not any(module not in DRIVERS for module, _path in sources):
        # An installed build ships no source: the build measured it.
        from .source_facts import load_facts
        facts = load_facts()
        if facts is not None:
            _reach_cache = {name: {"modules": tuple(row["modules"]),
                                   "drivers": tuple(row["drivers"])}
                            for name, row in facts["reads"].items()}
            return _reach_cache

    known = {f.name for f in dataclass_fields(PlanetConfig)}
    modules: Dict[str, set] = {}
    drivers: Dict[str, set] = {}
    for module, path in sources:
        try:
            with open(path, encoding="utf-8") as handle:
                src = handle.read()
        except OSError:
            continue
        found = set()
        # Most modules never consult a config. Skip their text with literal
        # searches before paying for word-boundary matching.
        if "cfg." in src or "config." in src or "planet." in src:
            found.update(match.group(1) for match in _ATTR_READ.finditer(src) if match.group(1) in known)
        for match in _GETATTR_READ.finditer(src):
            if match.group(1) in known:
                found.add(match.group(1))
        if any(name in src for name in HELPER_READS):
            for match in _HELPER_CALL.finditer(src):
                found.update(HELPER_READS[match.group(1)])
        bucket = drivers if module in DRIVERS else modules
        for name in found:
            bucket.setdefault(name, set()).add(module)

    out: Dict[str, Dict[str, Tuple[str, ...]]] = {}
    for name in set(modules) | set(drivers):
        out[name] = {
            "modules": tuple(sorted(modules.get(name, ()))),
            "drivers": tuple(sorted(drivers.get(name, ()))),
        }
    _reach_cache = out
    return out


def systems_for(field: str) -> Tuple[str, ...]:
    """The system ids a field reaches, in build order."""
    record = measure_reads().get(field)
    if not record:
        return ()
    found = set()
    for module in record["modules"]:
        system = MODULE_FIELD_SYSTEM.get((module, field), MODULE_SYSTEM.get(module))
        if system:
            found.add(system)
    if record["drivers"]:
        found.update(DRIVER_ROUTES.get(field, ()))
    order = {s["id"]: i for i, s in enumerate(SYSTEMS)}
    return tuple(sorted(found, key=lambda s: order.get(s, 999)))


def unattributed_modules() -> Dict[str, Tuple[str, ...]]:
    """Modules that read a config field but belong to no declared system.

    A test asks for this to be empty. Without it, a new pipeline module would
    read a dozen settings and every one of them would quietly under-report its
    own reach.
    """
    out: Dict[str, set] = {}
    for field, record in measure_reads().items():
        for module in record["modules"]:
            if module not in MODULE_SYSTEM:
                out.setdefault(module, set()).add(field)
    return {k: tuple(sorted(v)) for k, v in sorted(out.items())}


def undeclared_driver_reads() -> Tuple[str, ...]:
    """Settings a driver reads with nowhere declared for them to land.

    Scoped to the fields the studio actually offers. A hidden field read only
    by the build script has no help panel to be wrong in.
    """
    exposed = {f["name"] for group in config_schema() for f in group["fields"]}
    out = []
    for field, record in measure_reads().items():
        if field not in exposed:
            continue
        if record["drivers"] and not record["modules"] \
                and field not in DRIVER_ROUTES:
            out.append(field)
    return tuple(sorted(out))


def inert_fields() -> Tuple[str, ...]:
    """Studio-exposed settings that nothing in this build reads."""
    reads = measure_reads()
    exposed = [f["name"] for group in config_schema() for f in group["fields"]]
    return tuple(name for name in exposed if name not in reads)


#: Controls the studio offers that nothing reads. There are none, and a test
#: holds it at none: an author is entitled to assume every number in front of
#: them does something.
#:
#: It held two, and both were taken out of PlanetConfig rather than wired up,
#: because measuring what wiring them would have done is what settled it.
#: `lake_seasonal_storage_years` could not bind — every lake this model keeps
#: already holds years of its own throughput, so a dry-season storage test
#: never fires. `atlas_river_meander` had been superseded upstream, by the
#: solved cubic geometry every reach now carries. A field that would do
#: nothing once connected is not an unfinished feature, it is an answered
#: question.
#:
#: If this list grows, that is the finding: wire the field up, or take it out
#: of PlanetConfig and bump ``CONFIG_SCHEMA_VERSION``. Naming it here is the
#: last resort, for a control that genuinely must stay visible while it waits.
KNOWN_INERT: Tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Rebuild cost
# ---------------------------------------------------------------------------
# CartoVox re-runs the whole cascade when it re-simulates, so "cost" here is not
# about which code executes. It is about how much of the world would come out
# different, which is the question an author is actually asking before they
# spend forty minutes.

COSTS: Dict[str, Dict[str, str]] = {
    "none": {
        "id": "none",
        "label": "No effect",
        "detail": "Nothing in this build reads this setting.",
    },
    "presentation": {
        "id": "presentation",
        "label": "Drawing only",
        "detail": "Changes how the world is drawn. The simulated world is "
                  "identical.",
    },
    "narrative": {
        "id": "narrative",
        "label": "Writing and drawing",
        "detail": "Changes what the world is called and what is written about "
                  "it. Not one metre of terrain, and not one settlement, moves.",
    },
    "late": {
        "id": "late",
        "label": "People and places",
        "detail": "The physical planet is unchanged. Settlements, realms, "
                  "routes, names and everything written about them would move.",
    },
    "deep": {
        "id": "deep",
        "label": "Physical simulation",
        "detail": "Re-simulates the planet: a full rebuild.",
    },
    "tooling": {
        "id": "tooling",
        "label": "Inspection only",
        "detail": "Read by a lab or a report rather than by the build. A "
                  "committed world does not go out of date.",
    },
}

#: The stage from which a change is only about people rather than about the
#: planet. Settlement suitability is the first stage that reads a finished
#: physical world rather than producing one.
_LATE_STAGE = 50


def cost_for(field: str) -> Dict[str, str]:
    """How much of the world a change to this field would move."""
    systems = systems_for(field)
    if not systems:
        return dict(COSTS["none"])
    stages = [_SYSTEM_BY_ID[s]["stage"] for s in systems
              if _SYSTEM_BY_ID[s]["stage"] is not None]
    if not stages:
        return dict(COSTS["tooling"])
    earliest = min(stages)
    kinds = {_SYSTEM_BY_ID[s]["kind"] for s in systems
             if _SYSTEM_BY_ID[s]["stage"] is not None}
    if kinds <= {"presentation"}:
        return dict(COSTS["presentation"])
    if kinds <= {"presentation", "narrative"}:
        return dict(COSTS["narrative"])
    if earliest >= _LATE_STAGE:
        return dict(COSTS["late"])
    return dict(COSTS["deep"])


# ---------------------------------------------------------------------------
# What it does not affect
# ---------------------------------------------------------------------------
# Only stated where the assumption would be wrong. Telling an author that the
# tree line does not affect the tree line is noise; telling them that the cost
# of magic does not affect the terrain is the whole point of the item.

#: The systems an author is most likely to assume a setting reaches.
ASSUMED = ("tectonics", "climate", "hydrology", "biomes", "civilization")


def does_not_affect(field: str) -> Tuple[str, ...]:
    """Assumed systems a field demonstrably does not reach.

    Reported only for settings with no physical or biosphere reach at all —
    the case where an author could otherwise believe a narrative or drawing
    control was reshaping the planet.
    """
    systems = systems_for(field)
    if not systems:
        return ()
    kinds = {_SYSTEM_BY_ID[s]["kind"] for s in systems}
    if kinds & {"physical", "biosphere"}:
        return ()
    return tuple(s for s in ASSUMED if s not in systems)


#: Settings whose reach is genuinely surprising in the other direction: an
#: author reads the name and assumes presentation, and it is not. Each one is
#: a claim about measured reach, and a test checks the claim still holds.
SURPRISES: Dict[str, str] = {
    "center_continents": "This looks cosmetic and is not. Rotating the seam "
                         "moves every saved longitude, so a pinned tectonic "
                         "intent or an authored homeland lands somewhere else.",
    "seam_window_km": "Part of the same rotation as centring — it changes "
                      "which longitudes the finished world is stored at.",
    "biome_smoothing_passes": "Despeckling the biome map rewrites the saved "
                              "classification, not just the picture of it. "
                              "Settlement, travel and resources all read it.",
    "desert_min_area_km2": "Folding small deserts rewrites the saved biome "
                           "map, not the rainfall or aridity behind it. The "
                           "aridity sheet still shows every dry patch.",
    "seasons": "The season names are written into the saved seasonal frames, "
               "so renaming them after a build leaves the old names in place.",
}


# ---------------------------------------------------------------------------
# Combinations that are ignored, overridden or expensive
# ---------------------------------------------------------------------------

#: ``gate field -> the settings it switches off``. A gate that is off makes
#: every field behind it inert for that run, and saying so is cheaper than
#: letting somebody tune a glacial erosion ceiling on a world with no ice.
GATES: Dict[str, Tuple[str, ...]] = {
    # The four moon settings are deliberately not here: Sky & planet draws the
    # moon from them with tides off too (see READ_EITHER_WAY).
    "tides_enabled": ("tidal_amplification", "max_tidal_range_m"),
    "exomoon_enabled": (
        "host_mass_jupiter", "host_radius_jupiter", "host_internal_temperature_k",
        "host_obliquity_deg", "exomoon_distance_km", "exomoon_inclination_deg",
        "exomoon_eccentricity", "exomoon_sub_host_lon_deg",
    ),
    "runaway_greenhouse": ("runaway_greenhouse_stage",),
    "rings_enabled": (
        "ring_inner_radii", "ring_outer_radii", "ring_tilt_deg", "ring_optical_depth",
        "ring_colour",
    ),
    "glaciation_enabled": (
        "glacial_history_strength", "glacial_max_cooling_c",
        "glacial_sheet_reach_km", "glacial_max_erosion_m",
        "glacial_max_deposition_m", "glacial_lake_density",
        "glacial_fjord_depth_m",
    ),
    # resource_abundance and resource_mountain_bias also place the mineral
    # deposits, which read them with the model off (see READ_EITHER_WAY).
    "resource_model_enabled": (
        "banded_iron_peak_age_myr",
        "banded_iron_window_myr", "resource_min_prospectivity",
    ),
    # magic_source and magic_cost are deliberately *not* here. They look like
    # they belong behind the fantasy switch and they are not: generate.py
    # writes both into the generation intent unconditionally, and the lore
    # forge reads them from there, so a mundane world still has an account of
    # what magic would cost. Claiming otherwise would be the exact defect this
    # module exists to prevent.
    "fantasy_enabled": (
        "theme_volcanic", "theme_blight", "theme_fey", "theme_ocean",
        "theme_frost", "theme_fungal", "n_themes",
        "power_radius_km", "leyline_max_km", "draw_leylines",
    ),
    # road_coarsen is deliberately not behind roads: it is the grid realm
    # borders are grown on, with roads on or off. realm_reach_km and
    # wilderness_share are not behind realms: the Nations preview reads them
    # either way (see READ_EITHER_WAY).
    "build_roads": (
        "road_max_link_km", "road_wall_elev_m",
        "pass_min_elev_m", "pass_min_climb_m", "pass_min_separation_km",
    ),
    "build_realms": ("n_minor_realms",),
    # port_max_coast_km and port_share are deliberately not here. Turning sea
    # lanes off stops the lanes being routed; it does not stop civilization.py
    # deciding which settlements are ports, which those two still control.
    "build_sea_lanes": ("sea_lane_max_km",),
    # draw_graticule is deliberately not a gate over graticule_step_deg. It
    # switches the grid on the sheets a build saves only; Render Studio draws its own
    # graticule layer and reads the step without consulting it. A gate that is
    # true of one renderer and false of another is worse than no gate.
}


#: ``field -> (switch, reader module, what the sheet says)`` for a setting the
#: switch looks as if it should silence and does not. Each was once claimed as
#: gated; the module named here reads it with the switch off, and a test checks
#: it still does, so the sentence stays a measurement rather than a promise.
READ_EITHER_WAY: Dict[str, Tuple[str, str, str]] = {
    "moon_mass_lunar": ("tides_enabled", "sky_observatory",
                        "Also drawn in Sky & planet, with tides on or off."),
    "moon_distance_km": ("tides_enabled", "sky_observatory",
                         "Also drawn in Sky & planet, with tides on or off."),
    "moon_orbital_period_days": ("tides_enabled", "sky_observatory",
                                 "Also sets the lunar month and is drawn in "
                                 "Sky & planet, with tides on or off."),
    "moon_inclination_deg": ("tides_enabled", "sky_observatory",
                             "Also sets the eclipses drawn in Sky & planet, "
                             "with tides on or off."),
    "realm_reach_km": ("build_realms", "nation_preview",
                       "Also read by the Nations preview, with realm borders "
                       "on or off."),
    "wilderness_share": ("build_realms", "nation_preview",
                         "Also read by the Nations preview, with realm borders "
                         "on or off."),
    "road_coarsen": ("build_roads", "nation_preview",
                     "Also sets the grid realm borders and the Nations "
                     "preview are grown on, with roads on or off."),
    "resource_abundance": ("resource_model_enabled", "deposits",
                           "Also sets how many mineral deposits are placed, "
                           "with the resource model on or off."),
    "resource_mountain_bias": ("resource_model_enabled", "deposits",
                               "Also leans the mineral deposits towards the "
                               "mountains, with the resource model on or off."),
}


#: Settings that pull on the same outcome, each pair with the reason in the
#: author's terms. A tester asked for "showing what settings affect each
#: other would help with chasing down issues": these are the couplings that
#: explain a surprise, not every pair that happens to share a stage. Each
#: entry is ``(settings, reason)``; every setting in it lists the others.
INTERACTIONS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("orbital_distance_au", "star_mass_solar", "year_length_days"),
     "Kepler's law ties them: a wider orbit or a lighter star makes a "
     "longer year. The year is its own setting, so change it with the orbit "
     "(Create offers to), or the calendar and the climate disagree."),
    (("orbital_distance_au", "star_luminosity_solar", "atmospheric_greenhouse_c"),
     "Together they set how much warmth the surface keeps: a brighter star "
     "or a closer orbit can be offset by a thinner greenhouse, and the other "
     "way round."),
    (("longitude_of_periapsis_deg", "precession_period_years", "precession_year",
      "apsidal_precession_period_years", "orbital_eccentricity"),
     "The axis's wobble and the orbit's own turn together walk the closest "
     "approach through the seasons: the build simulates the year of the "
     "cycle chosen, and how much that matters grows with the eccentricity. "
     "On a circular orbit only the pole star moves."),
    (("axial_tilt_deg", "orbital_eccentricity", "year_length_days"),
     "Tilt makes the seasons; eccentricity makes one hemisphere's summers "
     "harsher; the year sets how long each season lasts, and so how far "
     "the seas warm and cool through it."),
    (("target_land_fraction", "continental_crust_fraction"),
     "Both shape how much of the world is dry. Asking for more land "
     "than the crust can hold raises the crust share, and says so in the log."),
    (("global_mean_precip_mm", "subsidence_suppression", "land_recycle",
      "eddy_mixing", "continentality_gain"),
     "The desert levers: less rain overall, stronger sinking air in the "
     "subtropics, less moisture recycled over land and a drier interior all "
     "widen deserts. Raising rain alone barely greens a continent whose "
     "air still sinks."),
    (("n_cradles", "n_secondary", "n_towns", "n_minor_realms"),
     "How many places people found. Every hearth becomes a capital and a "
     "realm, so zero towns and zero minor realms still leaves one realm per "
     "hearth."),
    (("realm_reach_km", "wilderness_share", "n_minor_realms"),
     "They fight: a short reach cannot rule the share of land the "
     "wilderness setting leaves to be ruled, so more minor seats are founded "
     "to fill it unless their number is capped."),
    (("build_roads", "build_realms", "build_sea_lanes", "n_cradles",
      "civilisation"),
     "The civilisation stages. Roads, realms and sea lanes are the slow "
     "part of a build; turning them off speeds a world up a great deal, and "
     "a world with no peoples skips every one of them."),
    (("civilisation", "n_cradles", "n_secondary", "n_towns"),
     "Only the places you place ignores the three counts and keeps exactly "
     "what you drew or pinned; no peoples ignores them and places nothing."),
    (("realm_source", "build_realms", "n_cradles", "n_minor_realms"),
     "Only the realms you draw keeps every hearth as a town and grows no "
     "realm the author did not make, so the hearth and minor-realm counts "
     "set how many towns there are, not how many realms. Realm borders off "
     "draws no borders at all, even round the realms you drew."),
    (("radius_km", "gravity", "day_length_hours"),
     "The planet's size and spin shape its winds: a faster spin or a bigger "
     "world breaks the circulation into more, narrower bands."),
    (("day_length_hours", "rotation_direction"),
     "The day sets how strongly the spin bends the wind; the direction sets "
     "which way. A retrograde world keeps the same bands and runs each one "
     "the other way, so the rain shadows swap sides."),
    (("spin_orbit_resonance", "day_length_hours", "year_length_days",
      "illumination_mode"),
     "A spin locked to its orbit sets the day and the year from Kepler's "
     "law, whatever they say, and tidally locked turns Permanent day/night "
     "on."),
    (("axial_tilt_deg", "obliquity_cycle_amplitude_deg",
      "obliquity_cycle_period_years", "precession_year"),
     "The tilt swings round the axial tilt over its cycle; the year of the "
     "wobble says which tilt of the swing the build simulates."),
    (("season_strength", "season_hold", "axial_tilt_deg"),
     "The tilt makes the seasons and the length of the days; season strength "
     "keeps more or less of the warmth they bring, held at the part of the "
     "year chosen. A world with no summers keeps its long summer nights."),
    (("axial_tilt_deg", "rotation_direction"),
     "Both decide which way the planet really turns. A tilt past 90° turns "
     "the planet over, so it spins against its orbit with the direction on "
     "Prograde, and with it on Retrograde the two cancel and it spins with "
     "its orbit again."),
    (("erosion_passes", "erosion_strength", "fluvial_erosion_scale",
      "hillslope_diffusion_scale", "landscape_erosional_age_myr"),
     "How worn the land is: more passes, a stronger scale or an older "
     "landscape all round off peaks and cut deeper valleys."),
    (("wind_belt_strength", "wind_strength", "max_wind_ms"),
     "How hard the wind blows: the belts set the push between the latitudes, "
     "the strength how hard any push drives the air, and the ceiling caps "
     "the strongest gusts of either."),
    (("river_threshold_km2", "major_river_threshold_km2",
      "river_min_mean_discharge_m3s"),
     "Which streams count as rivers: a smaller catchment threshold or a "
     "lower flow floor draws many more of them."),
    (("moon_mass_lunar", "moon_distance_km", "tidal_amplification"),
     "The tides: a heavier or nearer moon raises them, and the "
     "amplification sets how coasts and shelves magnify them."),
)


def related_for(field: str) -> List[Dict[str, Any]]:
    """Settings this one interacts with, and why (gates included)."""
    related: List[Dict[str, Any]] = []
    seen = set()

    def add(name: str, reason: str, kind: str) -> None:
        if name == field or name in seen:
            return
        seen.add(name)
        related.append({"field": name, "reason": reason, "kind": kind})

    for gate, dependents in GATES.items():
        if field == gate:
            for name in dependents:
                add(name, "Only takes effect while this is on.", "gate")
        elif field in dependents:
            add(gate, "Switches this setting off for the whole run.", "gate")
    for names, reason in INTERACTIONS:
        if field in names:
            for name in names:
                add(name, reason, "interaction")
    return related


#: ``(gate, field, module)`` a reader that cannot see its own gate and is still
#: correctly gated, each with the reason. An exemption is written down rather
#: than the rule being loosened, because every one of these is a claim somebody
#: has to be able to re-check.
GATE_EXEMPTIONS: Dict[Tuple[str, str, str], str] = {
    ("fantasy_enabled", field, module): "generate.py skips the whole fantasy "
                                        "stage when the flag is off, so this "
                                        "module never runs."
    for field, module in (
        ("theme_volcanic", "fantasy"), ("theme_blight", "fantasy"),
        ("theme_fey", "fantasy"), ("theme_ocean", "fantasy"),
        ("theme_frost", "fantasy"), ("theme_fungal", "fantasy"),
        ("n_themes", "fantasy"), ("power_radius_km", "fantasy"),
        ("leyline_max_km", "fantasy"),
    )
}
GATE_EXEMPTIONS.update({
    ("fantasy_enabled", "draw_leylines", "atlas"):
        "atlas.py draws leylines only when it was handed a fantasy layer, and "
        "with the flag off it is handed None.",
    ("glaciation_enabled", "glacial_max_erosion_m", "hydrology"):
        "Used only as a divisor normalising the glacial erosion field, which "
        "Glaciation._empty() fills with zeros when the flag is off.",
    ("glaciation_enabled", "glacial_max_erosion_m", "surface"):
        "Used only as a divisor normalising the glacial erosion field, which "
        "is all zeros when the flag is off.",
    ("glaciation_enabled", "glacial_max_deposition_m", "hydrology"):
        "Used only as a divisor normalising the glacial deposition field, "
        "which is all zeros when the flag is off.",
    ("glaciation_enabled", "glacial_max_deposition_m", "surface"):
        "Used only as a divisor normalising the glacial deposition field, "
        "which is all zeros when the flag is off.",
    # The same drawing code now lives in the stage module; the gates apply
    # for exactly the same reasons.
    ("fantasy_enabled", "draw_leylines", "atlas_stages"):
        "The leyline stage draws only when it was handed a fantasy layer, and "
        "with the flag off it is handed None.",
    ("fantasy_enabled", "draw_leylines", "atlas_legend"):
        "The legend keys a ley line only when the saved fantasy layer holds "
        "one inside a plate, and with the flag off it holds none.",
})


def broken_gates() -> Dict[str, Tuple[str, ...]]:
    """Gate claims a module could not actually honour.

    For a gate to switch a setting off, every module that reads the setting has
    to be able to see the gate — or be listed in :data:`GATE_EXEMPTIONS` with
    the reason it is gated anyway. This is how the graticule step was caught
    claiming to be switched off by a flag Render Studio never reads, and how
    the two port settings were caught being claimed as part of sea lanes when
    they decide which settlements are ports either way.
    """
    reads = measure_reads()
    broken: Dict[str, set] = {}
    for gate, gated in GATES.items():
        gate_readers = set(reads.get(gate, {}).get("modules", ())) \
            | set(reads.get(gate, {}).get("drivers", ()))
        for field in gated:
            record = reads.get(field)
            if not record:
                continue
            blind = (set(record["modules"]) | set(record["drivers"])) - gate_readers
            for module in sorted(blind):
                if (gate, field, module) in GATE_EXEMPTIONS:
                    continue
                broken.setdefault(gate, set()).add(f"{field} (read by {module})")
    return {k: tuple(sorted(v)) for k, v in sorted(broken.items())}

#: Settings that cost real time or memory, with the measurement rather than an
#: adjective. Every figure here is one CartoVox has actually recorded.
EXPENSIVE: Dict[str, str] = {
    "climate_samples_per_year": "Rainfall is the most expensive phase in the "
                                "run. Twelve samples roughly triples it — "
                                "measured 1.9 s to 4.7 s at 240x120, and "
                                "proportionally at full size.",
    "erosion_passes": "Each pass is another full stream-power and hillslope "
                      "solve over the grid.",
    "atlas_supersample": "Time and memory both scale with the square of this. "
                         "A 4200 px continent plate peaks near 24 GB at 3 and "
                         "near 16 GB at 2; drop it to 2 before dropping plate "
                         "width.",
    "plate_width_world": "Atlas plate memory scales with the square of width.",
    "plate_width_continent": "Atlas plate memory scales with the square of width.",
    "plate_width_region": "Atlas plate memory scales with the square of width.",
    "data_map_detail_scale": "Data map cost is linear in pixels, so 4 is "
                             "sixteen times the pixels of 1. Measured 2.4 s "
                             "and 5.3 MB at 3.",
    "n_towns": "Every town is placed against every other for separation.",
    "heat_transport_passes": "Another sweep of meridional heat transport each.",
    "sst_advect_iterations": "Another advection sweep of sea surface "
                             "temperature each.",
    "plate_junction_repair_passes": "Another sweep over the plate raster each.",
}


def warnings_for(field: str, values: Optional[Mapping[str, Any]] = None
                 ) -> List[Dict[str, str]]:
    """Ignored, overridden or expensive — the three things worth interrupting for.

    ``values`` is the author's current settings. Given them, a gated field says
    whether it is *presently* switched off rather than merely gateable, which
    is the difference between a footnote and a warning.
    """
    out: List[Dict[str, str]] = []

    if field in KNOWN_INERT or not systems_for(field):
        out.append({
            "kind": "inert",
            "text": "Nothing in this build reads this setting. Changing it "
                    "has no effect on anything.",
        })

    for gate, gated in GATES.items():
        if field in gated:
            gate_help = _label(gate)
            if values is not None and gate in values and not _truthy(values[gate]):
                out.append({
                    "kind": "ignored",
                    "text": Text("Ignored right now: {setting} is off.", setting=gate_help),
                })
            else:
                out.append({
                    "kind": "gated",
                    "text": Text("Only used when {setting} is on.", setting=gate_help),
                })

    if field in READ_EITHER_WAY:
        out.append({"kind": "either", "text": READ_EITHER_WAY[field][2]})

    if field in GATES:
        count = len(GATES[field])
        out.append({
            "kind": "gate",
            "text": Text("Turning this off makes 1 other setting do nothing.") if count == 1
            else Text("Turning this off makes {count} other settings do nothing.", count=count),
        })

    if field in EXPENSIVE:
        out.append({"kind": "expensive", "text": EXPENSIVE[field]})

    if field in SURPRISES:
        out.append({"kind": "surprise", "text": SURPRISES[field]})

    return out


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def _label(field: str) -> str:
    """A field's own name, as the settings sheet shows it."""
    return field


# ---------------------------------------------------------------------------
# Where the value in front of the author came from
# ---------------------------------------------------------------------------

def provenance(field: str, preset_value: Any, author_value: Any = None,
               ) -> Dict[str, Any]:
    """Built-in default, chosen by the preset, or changed by the author.

    Three-way rather than two, because "not the default" and "not what the
    preset asked for" are different facts and an author reviewing a sheet of
    three hundred numbers needs to tell them apart.
    """
    base = getattr(CONFIG, field, None)
    same = _same(base, preset_value)
    record = {
        "default": _plain(base),
        "preset": _plain(preset_value),
        "from_preset": not same,
    }
    if author_value is None or _same(author_value, preset_value):
        record["source"] = "preset" if not same else "default"
        record["changed"] = False
    else:
        record["source"] = "author"
        record["changed"] = True
        record["value"] = _plain(author_value)
    return record


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 1e-12
        except (TypeError, ValueError):
            return str(a) == str(b)
    return str(a) == str(b)


def _plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return ",".join(str(v) for v in value)
    return value


# ---------------------------------------------------------------------------
# Plain-language definitions
# ---------------------------------------------------------------------------
# The config file's trailing comments are the definition wherever there is one;
# they were written beside the code and are accurate. These fill the ninety-odd
# fields that had no comment at all, which is where an author was being asked
# to set a number with nothing but its variable name to go on.
#
# Anything not listed here falls back to the field note, and the response says
# which of the two it got — a definition whose provenance is invisible is one
# nobody can correct.

DEFINITIONS: Dict[str, str] = {
    "ring_air_holder": "Terraced walls rise in four steps. A roof seals the belt. A field leaves the edges open.",
    "ring_edge_treatment": "Shelves slope into shallow water. Spillways alternate channels with raised headlands.",
    "ring_wall_wear": "Lower the original wall height to show wear, or keep the walls at their built height.",
    "ring_keel_thickness_km": "Foundation thickness below the floor, drawn in the section and cutaway and counted in the floor's hoop load. Zero omits it.",
    "ring_field_inset_km": "How far the force field stands in from each edge of the belt. The ground outside it is exposed to space: airless, frozen and bare.",
    "ring_globe_mode": "Copy one great circle of a saved globe at its own scale, or "
                       "stretch the whole globe onto the belt: its poles run along "
                       "the rims and its north-south is squeezed against its east-west.",
    "ring_path_offsets": "Bend the belt to include places away from the great circle.",
    "ring_globe_phase_deg": "Slide the saved globe along the belt: which part of it "
                            "sits at the map's east-west seam.",
    "ring_globe_land_mode": "Keep the saved globe's own coasts, or raise or lower its "
                            "sea until the belt holds the land share asked for.",
    "ring_lamp_offset_deg": "Move the central lamp along the spin axis toward one rim, "
                            "as its height above the belt's midline in degrees. The "
                            "brightest, warmest strip moves with it.",
    "ring_lamp_swing_deg": "Let the central lamp bob along the spin axis once a year by "
                           "this many degrees either side: the bright strip swings "
                           "toward each rim in turn and the belt has seasons.",
    # --- the seeds ---
    "story_seed": "A second seed for everything that is story rather than "
                  "ground: places of power, names, lore and city plans. "
                  "-1 follows the world seed exactly. Set on its own it "
                  "redraws the story on identical land; a reseed with the "
                  "story scope sets it for you.",
    # --- imported and drawn terrain ---
    "terrain_sea_level_auto": "Whether the water line of an imported picture "
                              "is read from its own tones -- a terrain "
                              "export's flat clipped ocean, or the gap "
                              "between the tones it draws water and land in "
                              "-- rather than taken from the sea-level "
                              "setting. Off pins it to that setting. Either "
                              "way the import panel shows the level used and "
                              "says where it came from.",
    "terrain_relief_placement": "Where the relief borrowed from the tectonic "
                                "seed gathers inside a coastline mask that "
                                "carries no heights of its own: wherever the "
                                "seed put it, in a belt behind the coasts, "
                                "deep inland, or kept low and rolling. Read "
                                "only for silhouette and colour-map imports.",
    "terrain_land_heights": "Where an imported picture's land heights come "
                            "from. Auto reads its shading, unless the land "
                            "is one flat tone -- a map coloured in rather "
                            "than shaded -- and then CartoVox raises its own "
                            "relief inside your coastline, placed as the "
                            "relief placement says. Picture always reads "
                            "the tones; As a guide follows where the "
                            "highlands, ranges, basins and plains are and "
                            "how high each stands, and lets CartoVox make "
                            "natural ground with ridges, valleys and peaks "
                            "of its own; Raised by CartoVox keeps only the "
                            "coastline.",
    "terrain_guide_strength": "How closely a picture read as a guide is "
                              "followed. 0 keeps only its broadest shape, "
                              "region by region, and mixes in relief from "
                              "the world's seed; 1 follows it down to a "
                              "single range, the seed adding only ridges, "
                              "valleys and texture. Read only when land "
                              "heights or the sea floor are set to As a "
                              "guide.",
    "terrain_ground": "What the simulation may do to imported ground. "
                      "Rebuilt reads a picture's tones onto a real planet's "
                      "height curve and lets ice and rivers wear the "
                      "surface. Kept maps the tones straight onto the height "
                      "range and leaves the land and heights as they came "
                      "in: climate, rivers, biomes and settlements run on "
                      "them without reshaping them. Chosen in the import "
                      "panel; read only for imported worlds.",
    "terrain_height_range": "How a greyscale heightmap's tones become metres. "
                            "Fitted spreads them over a real planet's heights; "
                            "Raw reads them as stored, white the highest summit "
                            "and black the deepest trench; Full range stretches "
                            "the file's own brightest land to the summit and "
                            "darkest sea to the trench; Metres reads black and "
                            "white as the two heights you set.",
    "terrain_height_low_m": "The height black stands at in an imported "
                            "heightmap, when its range is Metres you set.",
    "terrain_height_high_m": "The height white stands at in an imported "
                             "heightmap, when its range is Metres you set.",
    "terrain_sea_floor": "Where an imported picture's sea depths come from. "
                         "Auto reads its shading unless the sea is one flat "
                         "tone, and then CartoVox shapes shelves, basins "
                         "and trenches under it; Picture always reads the "
                         "tones; As a guide keeps where the sea is shallow "
                         "and deep and lets CartoVox shape the floor; "
                         "Shaped by CartoVox keeps only the coastline.",
    "land_relief": "Flat levels all land to a low plain once the ground is "
                   "built, rising from 10 m at the shore to 200 m inland with "
                   "a faint trace of the relief it replaced so rivers still "
                   "drain. The coastline and the sea stay as they were. "
                   "Choose it to sculpt every hill and range yourself.",
    "terrain_range_height_m": "How far the ranges painted on a colour map, "
                              "or drawn on the canvas, rise above the land "
                              "around them. A map with no painted mountains "
                              "does not read it.",
    "terrain_class_steer": "How far the solved climate is pulled toward the "
                           "classes painted on an imported or drawn map: 1 "
                           "is the standard part-way steer, 0 leaves the "
                           "solved climate alone, 1.5 lets the colours "
                           "largely decide. Read only when a map carries "
                           "classes.",
    # --- who rules what ---
    "realm_reach_km": "How far a capital's writ reaches across ordinary "
                      "ground before it stops being obeyed. It caps one "
                      "realm; it does not set the size they come out, "
                      "because most of them stop at a neighbour long before "
                      "the cap. How many capitals there are is solved from "
                      "the wilderness share, so lowering this gives a world "
                      "more and smaller countries rather than more empty "
                      "ground.",
    "n_minor_realms": "How many secondary centres may become additional "
                      "realms. On a generated political map this is the "
                      "minimum and CartoVox may add more to avoid a handful "
                      "of continent-sized empires. When you traced realm "
                      "borders, it is an exact limit: 0 means only the realms "
                      "you drew raise flags of their own.",

    # --- the planet ---
    "illumination_mode": "Rotating gives daily and seasonal stellar forcing. "
                         "Fixed keeps a permanent light and dark hemisphere and "
                         "changes climate, winds, rainfall and water-shaped terrain. "
                         "This is an approximate climate scenario, not a synchronous "
                         "orbital or general circulation solution. Spin still sets "
                         "Coriolis. Axial tilt no longer moves sunlight; orbital "
                         "eccentricity can still vary heating intensity. Rebuild "
                         "a saved world to change its simulated mode.",
    "substellar_lat_deg": "Latitude in degrees north of the point facing the star "
                          "in permanent day/night mode. Its opposite hemisphere "
                          "receives no direct stellar heating.",
    "substellar_lon_deg": "Longitude in degrees east of the point facing the star "
                          "in permanent day/night mode. Moving it moves the "
                          "stationary light/dark boundary around the world.",
    "season_strength": "How much of its yearly temperature swing every place "
                       "keeps. 1 is the seasons the sun gives, 0 the same "
                       "warmth all year, 1.5 hotter summers and colder "
                       "winters. The days still lengthen and shorten with "
                       "the axial tilt.",
    "season_hold": "The part of the year each place stays at as its seasons "
                   "weaken: its yearly average, its winter, for a world "
                   "whose summer never comes, or its summer, for one without "
                   "winters. It does nothing at full season strength.",
    "rotation_direction": "Which way the planet turns against its orbit. "
                          "Prograde is Earth's: the sun rises in the east, "
                          "the trades blow from the east and the storm "
                          "tracks from the west. Retrograde, as Venus, flips "
                          "the sign of the Coriolis force, so every wind "
                          "belt, ocean gyre and rain shadow runs mirror-wise, "
                          "cyclones drift east instead of west, the lunar "
                          "day shortens, and the sun rises in the west. The "
                          "strength of the spin is still the day length. An "
                          "axial tilt past 90° already turns the planet over "
                          "and reverses whichever spin is chosen here, so "
                          "Uranus is a 98° tilt with Prograde chosen, and "
                          "Venus is 177° with Prograde or 3° with Retrograde: "
                          "the same planet either way.",
    "axial_tilt_deg": "How far the spin axis leans from upright against the "
                      "orbit, which is what makes seasons: none at 0°, "
                      "Earth's at 23.4°, and past about 54° the poles take "
                      "more sun across the year than the equator. Past 90° "
                      "the planet lies turned over and spins against its "
                      "orbit, as Uranus (98°) does: 97° gives the seasons of "
                      "an 83° tilt with every wind belt mirrored, and 180° "
                      "is an upright planet spinning backwards. A Retrograde "
                      "spin direction turns it back.",
    "gravity": "Surface gravitational acceleration. In the current model it "
               "sets equilibrium tide height; no other simulation stage reads "
               "this value yet.",
    "tides_enabled": "Whether the world has a tidal model at all. Off leaves "
                     "every coast with no tidal range; the moon itself is "
                     "still in the calendar and in Sky & planet.",
    "moon_distance_km": "How far the dominant moon orbits. Closer means a "
                        "stronger tide, steeply so.",
    "moon_orbital_period_days": "How long the moon takes to go round, in local "
                                "days. Sets the length of a lunar month and "
                                "the derived calendar.",
    "moon_inclination_deg": "How far the moon's orbit is tilted from the "
                            "equator. Spreads the tidal bulge over more "
                            "latitude.",
    "max_tidal_range_m": "A ceiling on the tidal range any coast may reach, so "
                         "a funnelling estuary cannot run away.",
    "world_shape": "A globe, or a disc with an Edge. Create's A disc world "
                   "builds a disc on a hidden globe: the land stands on the "
                   "cap round the globe's pole, which is laid flat as the "
                   "disc, so the globe's bands of climate become rings "
                   "round the hub.",
    "flat_outline": "The outline of a flat world (experimental): a rectangle, "
                    "an ellipse inside the sheet, or a shape from a picture, "
                    "where light is the world. Outside the outline is the "
                    "void.",
    "flat_width_km": "How wide a flat world's sheet is, east to west, in km.",
    "flat_height_km": "How tall a flat world's sheet is, north to south, in km.",
    "flat_edge": "What lies past a flat world's edge: open sea all round (the "
                 "ground sinks to a ring of sea), a wall where the world ends "
                 "(land may reach it), or nothing at all: the world wraps "
                 "round, east to west and north to south, as a torus.",
    "flat_mask_path": "The picture a flat world's custom outline is read from: "
                      "light, opaque pixels are the world.",
    "flat_sun": "A flat world's sun: one that circles above once a day, "
                "nearer the middle in one half of the year and nearer the "
                "edges in the other (seasons, day and night); one that stands "
                "still over the middle (permanent day beneath it, night past "
                "its reach, no seasons); or two suns circling half a day "
                "apart.",
    "flat_sun_height_km": "How high a flat world's sun rides over the plane, in "
                          "km. A low sun lights the ground beneath it much "
                          "more strongly than the ground further off; a high "
                          "one lights the world more evenly.",
    "flat_sun_reach": "How far a flat world's sunlight falls, as a share of "
                      "half the sheet's diagonal. Ground past the reach of the "
                      "sun is in night; a short reach makes long nights and "
                      "cold edges.",
    "flat_season_swing": "How far a flat world's circling sun moves in and out "
                         "over the year, as a share of its path's radius: "
                         "0 has no seasons, 0.9 sweeps from the middle almost "
                         "to the edges.",
    "flat_wind_turn_deg": "How far a flat world's winds are turned from blowing "
                          "straight from high pressure to low, in degrees: the "
                          "rotation the author gives a world that has no "
                          "spinning globe. It sets the world's Coriolis force, "
                          "so it also swings its seas' currents round and "
                          "crowds them against the western shores, and lets "
                          "storms spin. 0 is a world that does not spin; "
                          "positive turns them clockwise.",
    "flat_spin_gradient": "How much a flat world's spin strengthens from the "
                          "foot of the sheet to its top, as a share of the "
                          "spin at the middle across half the sheet. A globe's "
                          "spin strengthens toward its poles, and that change "
                          "is what crowds its seas' strongest currents against "
                          "the western shores; a plane that spins as one has "
                          "none. 0 keeps the spin even (gyres turn "
                          "symmetrically), 0.5 is gentle, 1 brings it to "
                          "nothing at the foot, and past 1 it turns the other "
                          "way there, as a globe's does across its equator. "
                          "Read only when the winds are turned.",
    "disc_rim_deg": "How far the disc reaches from its hub, in degrees of arc "
                    "of its hidden globe: how much of a globe's climate it "
                    "spans from hub to rim. 70 runs from polar ice to the "
                    "subtropics, 30 stays within one or two climates.",
    "disc_warm_ring_deg": "How far from a disc's hub its warmest ring lies, in "
                          "degrees of arc of its hidden globe: the ring with "
                          "the climate of the equator, under the circling "
                          "sun. 90 is the globe's own equator, past any rim "
                          "(an icy hub, the warmth growing toward the rim); "
                          "0 is a warm hub. Past the warmest ring the disc "
                          "cools again.",
    "disc_climate_scale": "How many degrees of climate one degree of arc out "
                          "from a disc's hub crosses: 1 is its globe's own "
                          "belts, more packs the warm and cold rings closer "
                          "(a narrower warm band), less spreads them out.",
    "disc_cold_ring_deg": "How far from a disc's hub a cold ring lies, in "
                          "degrees of arc of its hidden globe: the coldest "
                          "climate falls on it and the disc warms away from "
                          "it toward both the hub and the rim, as fast as "
                          "the ring spacing says, never past the equator's "
                          "warmth. 0 places no cold ring.",
    "disc_faces": "How many faces a disc world has: 1 is a disc with one "
                  "face; 2 gives it a back, its hidden globe's south polar "
                  "cap laid flat behind the front, with the Edge between "
                  "them as the disc's thickness, always sea.",
    "disc_face_light": "Where a two-sided disc's light comes from. A "
                       "coin-flip turns each face to the sun in turn, so "
                       "one face has day while the other has night and "
                       "each face is lit evenly from hub to rim; a sun "
                       "circling the rim lights both faces low, from cold "
                       "hubs to warm rims.",
    "disc_flip_lean_deg": "How far a coin-flip disc's turning axis leans "
                          "from its plane: each face then has the sunlight "
                          "of a globe at this latitude, north on the front "
                          "and south on the back, so their seasons run "
                          "opposite. 15 is warm, 40 temperate, 60 cool.",
    "exomoon_enabled": "Makes the world the moon of a giant planet. The host "
                       "then sets the day (one face always toward it), the "
                       "year and the tilt, eclipses the near side's noon and "
                       "takes the place of the world's own moon.",
    "host_mass_jupiter": "The giant's mass in Jupiters. From 13 it is a brown "
                         "dwarf. Heavier hosts turn the moon faster at the same "
                         "distance and raise larger tides.",
    "host_radius_jupiter": "The giant's radius in Jupiters. A bigger host casts "
                           "a wider shadow, so its eclipses last longer.",
    "host_internal_temperature_k": "How hot the giant glows from its own heat, in "
                                   "kelvin: Jupiter about 100, a young brown dwarf "
                                   "1,000 or more. Its glow warms the near side.",
    "host_obliquity_deg": "How far the giant's equator is tilted from its orbit "
                          "round the star. The moon orbits over that equator, "
                          "so this is most of the moon's own tilt and seasons.",
    "exomoon_distance_km": "How far the moon orbits from the giant's centre. It "
                           "sets the length of the day; it must be outside the "
                           "Roche limit and well inside the host's Hill sphere.",
    "exomoon_inclination_deg": "How far the moon's orbit is tilted from the "
                               "giant's equator. Added to the giant's own tilt.",
    "exomoon_eccentricity": "How far the moon's orbit is from a circle. Above 0 it "
                            "flexes the moon, heating its interior and raising a "
                            "tide once an orbit; 0 gives neither. Close to a "
                            "heavy host the heat raises volcanoes, as on Io.",
    "exomoon_sub_host_lon_deg": "The longitude the giant hangs over. A moon that "
                                "keeps one face toward its host sees it fixed "
                                "there, on the equator, and never on the far "
                                "side; the near side's eclipses and volcanoes "
                                "follow it.",
    "runaway_greenhouse": "Past about 1.1 times Earth's sunlight (the inner edge "
                          "of the habitable zone, Kopparapu et al. 2014, higher "
                          "for heavier planets) a real world's seas boil away. "
                          "Off keeps the seas, as CartoVox always has. On builds "
                          "a world past the edge as the runaway leaves it: the "
                          "old sea floor dry basins and salt flats, thick hot "
                          "air, almost no rain, no life and no peoples. A world "
                          "short of the edge is built as before.",
    "runaway_greenhouse_stage": "How far the runaway has gone. Moist greenhouse: "
                                "the seas drawn back to half their area under "
                                "hot, wet air. Steam world: the seas just boiled "
                                "away, a few bar of hot steam left. Venus: the "
                                "water long lost to space under 92 bar of air "
                                "near 460 °C.",
    "rings_enabled": "Gives the planet rings, as Saturn's. They circle over the "
                     "equator, and in winter their shadow falls across the "
                     "hemisphere the sun has left: a band of shorter, dimmer days "
                     "that cools those latitudes' winters.",
    "ring_inner_radii": "Where the rings begin, in planet radii from the centre: "
                        "1 is the ground. Saturn's main rings start at about 1.24.",
    "ring_outer_radii": "Where the rings end, in planet radii from the centre. "
                        "Wider rings throw their shadow over more latitudes.",
    "ring_tilt_deg": "How far the ring plane is tilted from the equator. Real "
                     "rings settle over the equator (0); a tilted ring is a "
                     "young one, its shadow moving through other latitudes.",
    "ring_optical_depth": "How thick the rings are to light. 0.6 lets 55% "
                          "through when the sun shines straight down on them, "
                          "less when it shines at a slant, as in winter.",
    "ring_colour": "The rings' colour on the 3D globe and in the sky.",
    "star_system": "One star, two close stars the planet circles together, or a "
                   "far companion. A close pair adds its light and mass to the "
                   "first star's; a far companion is a bright point in the sky "
                   "that warms the world only when close.",
    "companion_mass_solar": "The second star's mass in Suns.",
    "companion_luminosity_solar": "The second star's luminosity in Suns. Its "
                                  "light joins the first star's at its distance.",
    "binary_separation_au": "How far apart the two close stars are, in AU. The "
                            "planet's orbit must be several times wider, or the "
                            "pair would throw it out.",
    "companion_distance_au": "How far the far companion is from the first star, "
                             "in AU. The planet must orbit well inside a third "
                             "of it.",
    "companion_longitude_deg": "Where the far companion stands along the "
                               "ecliptic, in degrees from the spring equinox: "
                               "it is up all night when the sun is opposite.",

    # --- tectonics ---
    "n_plates": "How many tectonic plates the lithosphere is broken into. Few "
                "large plates give long simple margins; many give a busy, "
                "crumpled world.",
    "plate_speed_min": "The slowest a plate may drift, in degrees per million "
                       "years. Together with the maximum it bounds boundary "
                       "motion and tectonic intensity.",
    "plate_speed_max": "The fastest a plate may drift, in degrees per million "
                       "years. Together with the minimum it sets how violent "
                       "the margins are.",
    "n_cratons": "How many ancient continental nuclei the world starts with. "
                 "This, more than plate count, is what decides how many "
                 "continents there are.",
    "continent_target": "How many continents to lay down, each with open "
                        "sea around it. 0 leaves it to the cratons, which "
                        "make four to six on most seeds. A Must-have "
                        "continent count sets this for you.",
    "continent_size_grading": "How many times larger the bigger half of the "
                              "counted continents is grown than the smaller "
                              "half. 1 lays them all down near one size. A "
                              "Large and small continents line in Must have "
                              "or Prefer sets this for you.",
    "continent_zones": "Group the continents into this many zones, with "
                       "wider sea between zones than within one. 0 or 1 "
                       "keeps a single group.",
    "continent_cold_zones": "How many of the zones sit toward the poles: the "
                            "first two take the poles themselves, any more "
                            "sit at high latitude between them.",
    "continent_isolated_zones": "How many zones nobody can reach: 1,800 km "
                                "of open ocean around each and no sea lane "
                                "in or out. Cold zones are cut off first.",
    "continent_zone_gap_km": "The open sea kept between two zones that can "
                             "still reach each other. Wider than 900 km, the "
                             "ocean between them is also kept clear of islands, "
                             "so an old world and a new one have nothing to "
                             "hop across. Two worlds across a wide ocean in "
                             "the World Brief sets it.",
    "craton_shape_spread": "How much continents differ from one another in "
                           "temperament. 0 makes every landmass the same kind "
                           "of shape; higher lets one come out wildly lobed.",
    "coastal_deposition": "How much the sea builds on its coasts. Where the "
                          "waves drive sand along a shallow, low-tide coast "
                          "and the rivers or worn cliffs supply it, it builds "
                          "barrier islands with lagoons behind them, cut by "
                          "tidal inlets, and spits running on past the "
                          "corners; in warm, clear, shallow sea away from "
                          "muddy river mouths, reefs fringe the coasts, line "
                          "the shelf edges and cover the banks, with sand "
                          "cays where they are shallowest, and sunken "
                          "volcanoes become atolls. On the Full grid the "
                          "largest barriers, lagoons, spits and atolls are "
                          "built as cells; smaller ones, and every one on "
                          "coarser grids, are recorded for finer maps to "
                          "draw. 1 is the default, 2 doubles the sand and the "
                          "reefs' growth, 0 builds nothing.",
    "coast_raggedness": "How ragged every shore is: the gulfs, peninsulas and "
                        "fringe of islands warped into a coastline. 0 leaves "
                        "the smooth edge of the continental crust; 2 doubles "
                        "every bay. 1 is how CartoVox draws coasts by default.",
    "coastal_erosion": "How hard the sea wears the coasts it reaches. Where "
                       "soft ground lies between hard headlands facing open "
                       "sea under the prevailing wind, the waves hollow it "
                       "into bays and the hard rock stands out as capes and "
                       "cliffs; islets of hard or high rock stand, and a hard "
                       "headland the sea cuts off is left as a stack. Open "
                       "soft shores and sheltered coasts change little. A "
                       "narrow neck of soft ground the swell reaches from "
                       "both sides may be breached into a strait; a hard one "
                       "is never cut through. 0.6, the default, cuts bays up "
                       "to about 230 km deep; 0 leaves every coast as the "
                       "plates drew it. An imported or drawn map keeps the "
                       "coast it was drawn with.",
    "coast_margin_typing": "Keep coasts that face a subduction trench straighter "
                           "and rifted coasts bayed and island-strewn, so a "
                           "continent's outline says which way its plates move. "
                           "Off, every shore is equally ragged.",
    "craton_max_latitude_deg": "How near the poles a continental nucleus may "
                               "be seeded. 90 removes the limit. Land still "
                               "reaches roughly a craton radius further "
                               "poleward than this.",
    "craton_min_latitude_deg": "How near the equator a continental nucleus "
                               "may be seeded. 0 removes the limit. Land "
                               "still reaches roughly a craton radius "
                               "further toward the equator than this. A "
                               "Temperate world line in Must have or Prefer "
                               "sets this for you.",
    "continental_base_m": "The height continental crust sits at before any "
                          "mountain building is added.",
    "oceanic_base_m": "The depth ordinary oceanic crust sits at.",
    "abyssal_floor_m": "The depth of the deep abyssal plain, away from ridges "
                       "and trenches.",
    "trench_depth_m": "How far a subduction trench cuts below the sea floor "
                      "around it where the plates close fastest. At the "
                      "default the deepest trenches sound about 11 km below "
                      "sea level, as Earth's Mariana Trench does. A smaller "
                      "cut gives shallower trenches and leaves the rest of "
                      "the ocean floor where it was; 0 cuts none, so the "
                      "abyssal plain is the deepest water. Trench reach sets "
                      "how wide they are.",
    "collision_reach_km": "How far inland a continental collision raises "
                          "ground. Wider makes broad plateaux; narrower makes "
                          "a single sharp range.",
    "drawn_realm_hold": "How hard a border you drew on the canvas holds its "
                        "ground. At 1, every land cell inside the traced "
                        "border belongs to that realm; water inside it is "
                        "ignored, and ruling distance or wilderness cannot "
                        "punch holes through it. Lower values turn the line "
                        "into an influence: its own ground is cheaper to hold "
                        "and a neighbour's is dearer, while travel cost may "
                        "move the final frontier. 0 ignores drawn borders.",
    "range_spacing_km": "How far apart the parallel ranges inside a mountain "
                        "belt sit — the Andes' three cordilleras, or the "
                        "ridges of a fold belt. Wider gives a belt two or "
                        "three great ranges; narrower gives it many. A grid "
                        "too coarse to draw the spacing asked for widens it "
                        "rather than deliver one-cell ridges.",
    "range_relief_share": "How deeply the valleys between those ranges cut "
                          "into the belt. 0 collapses the belt back to a "
                          "single smooth swell; high values give deep "
                          "intermontane basins between sharp ranges. The "
                          "belt keeps its height either way — the ranges "
                          "rise by what the basins fall.",
    "dissection_m": "How far the ridges and valleys carved into high ground "
                    "stand apart, top to bottom. This is what stops a "
                    "mountain reading as a dome. It is scaled by how much "
                    "rock the tectonics piled up, so plains and cratons are "
                    "untouched however high they lie.",
    "dissection_scale": "How fine that grain is. Higher means shorter "
                        "valleys packed closer together; the grid's own "
                        "resolution caps it, because ridges finer than a few "
                        "cells render as speckle rather than as ground.",
    "ridge_reach_km": "How far a mid-ocean ridge's swell spreads either side "
                      "of its axis.",
    "trench_reach_km": "How far a trench's trough spreads from the plate "
                       "boundary into the plate going down. At the default "
                       "it is about 100 km across where it is more than half "
                       "its full depth; Earth's trenches are 60-70 km across. "
                       "Wider values turn trenches into broad deep basins, "
                       "and a small sea beside one can fill with it.",
    "n_interior_basins": "How many broad shallow sags sit well inside "
                         "landmasses — the Hudson Bay and Baltic effect. A "
                         "few do more for a continent's silhouette than any "
                         "amount of coastal crinkle.",
    "n_igneous_provinces": "How many flood-basalt provinces erupt. These are "
                           "plume heads, the Deccan and Siberian Traps: they "
                           "bury whatever they land on and weather to the "
                           "most fertile ground on the map.",
    "n_hotspots": "How many mantle plumes burn through the plates above them, "
                  "each leaving a chain of islands.",
    "shelf_outer_km": "How far out the continental shelf extends before the "
                      "slope drops away.",
    "shelf_inner_km": "How far out the shallow inner shelf reaches from the "
                      "shore.",
    "slope_depth_m": "The depth at the foot of the continental slope.",
    "shelf_depth_outer_m": "Water depth at the outer edge of the shelf.",
    "shelf_depth_inner_m": "Water depth at the inner edge of the shelf, just "
                           "offshore.",
    "coastal_plain_m": "How high the ground is immediately behind a passive "
                       "coast, before it starts to climb inland.",
    "active_nearshore_depth_m_per_km": "How steeply the sea floor drops away "
                                       "from an active, mountain-backed coast.",
    "noise_octaves": "How many levels of fractal detail are layered onto the "
                     "terrain. More gives finer texture at a cost in time.",
    "noise_base_frequency": "The coarsest wavelength of that fractal detail. "
                            "Lower means broader features.",
    "noise_lacunarity": "How much finer each successive octave of detail is.",
    "noise_gain": "How much quieter each successive octave is. Below 0.5 gives "
                  "smooth ground; above it, rough.",

    # --- seam ---
    "center_continents": "Slide the map's left and right edge into open ocean "
                         "so continents are drawn whole rather than cut in "
                         "half. Longitude is arbitrary on an invented world, "
                         "so this costs nothing physically — but it does move "
                         "the longitudes everything is saved at.",

    # --- climate ---
    "equator_sst_c": "Sea surface temperature at the equator, before "
                     "currents and seasons move it.",
    "polar_sst_c": "Sea surface temperature at the poles, before ice.",
    "atmospheric_greenhouse_c": "A warmer or colder planet: degrees added to "
                                "every temperature before the climate is "
                                "solved, on top of what the star and the "
                                "orbit give. 5 makes the whole world about "
                                "5 °C warmer and -5 about as much colder; "
                                "ice, sea ice, deserts and forests follow. "
                                "On a built world, the Climate Lab compares "
                                "a change and applies it with a rebuild.",
    "lapse_rate_c_per_km": "How fast the air cools with height. Earth's "
                           "environmental average is about 6.5 °C per "
                           "kilometre. This is the single number that decides "
                           "how cold mountains are.",
    "seasons": "The four season names the year is reported in. Rainfall may be "
               "solved at more points than this and is aggregated back into "
               "these four.",
    "max_wind_ms": "A ceiling on surface wind speed, so a steep pressure "
                   "gradient cannot produce a wind the model cannot justify.",
    "wind_belt_strength": "How deep the planet's pressure belts run: the "
                          "equatorial trough, the subtropical highs, the "
                          "subpolar lows and the polar highs the trade winds "
                          "and westerlies blow between. Above 1 the prevailing "
                          "winds blow harder and carry more of the sea's rain "
                          "onto the land; below 1 they slacken, the monsoons "
                          "and the land's own heat lows decide more of the "
                          "weather, and the dry country spreads.",
    "wind_strength": "How hard the same pressure field drives the air. Above "
                     "1 every wind is stronger, so moisture travels further "
                     "inland and the deep interiors get wetter; below 1 the "
                     "air is stiller, rain falls nearer the sea it rose from "
                     "and the continents' hearts dry out. The wind-speed "
                     "ceiling still holds.",
    "climate_samples_per_year": "How many points around the orbit rainfall is "
                                "solved at, then aggregated back into the four "
                                "named seasons. Four is one per season. Twelve "
                                "resolves the ITCZ's migration far better — "
                                "monsoon edges and rain shadows stop snapping "
                                "between quadrants. Must be 4, 8 or 12.",
    "evaporation_rate": "How readily water leaves the surface into the air. "
                        "The tap at the start of the whole moisture budget.",
    "eddy_length_km": "The size of the transient storms that carry moisture "
                      "sideways out of the mean flow.",
    "sst_advect_iterations": "How many sweeps the ocean's surface temperature "
                             "is carried along its currents for.",

    # --- hydrology ---
    "major_river_threshold_km2": "How much catchment a river needs before it "
                                 "counts as a major one and is named and drawn "
                                 "heavier.",
    "river_convergence_min": "How much flow has to have gathered, in "
                             "contributing cells per cell of upstream path, "
                             "before a channel is drawn. Runoff sheeting down a "
                             "smooth slope sits near 1; a valley that has "
                             "captured its neighbours sits well above. Raise it "
                             "for sparser, more clearly dendritic rivers; 0 "
                             "draws every cell over the catchment threshold as "
                             "the previous model did.",
    "erosion_strength": "How fast the land wears down: one multiplier on "
                        "both the rivers' cutting and the slow creep of "
                        "slopes into the valleys. Above 1 peaks come out "
                        "lower and rounder and valleys deeper; below 1 the "
                        "land keeps the sharp, high relief the plates "
                        "raised. The river and hillslope scales sit "
                        "underneath it.",
    "fluvial_erosion_scale": "How hard rivers cut: the erodibility K of the "
                             "stream-power law. Above 1 every river carves a "
                             "deeper valley in the same number of passes; 0 "
                             "lets the rivers cut nothing at all.",
    "stream_power_area_exponent": "How much more a great river cuts than a "
                                  "stream: the area exponent m of the "
                                  "stream-power law E = K A^m S. Earth's "
                                  "rivers sit near 0.45. Higher cuts the big "
                                  "rivers' trunk valleys deeper, and the "
                                  "lowered trunks draw their headwaters down "
                                  "after them; lower spreads the cutting more "
                                  "evenly across small and large streams. A "
                                  "river of about 10,000 km² is asked for the "
                                  "same cut either way. The subtlest of the "
                                  "rules: a few per cent on the rivers' "
                                  "heights at its ends.",
    "hillslope_diffusion_scale": "How fast slopes creep and slump into the "
                                 "valleys below them. Above 1 ridges round "
                                 "off and peaks fall; 0 leaves the slopes as "
                                 "the rivers left them.",
    "delta_min_drainage_km2": "How much catchment a river must carry before a "
                              "delta can form at its mouth. Past it, the river's "
                              "load decides: a big load on a shallow shelf builds "
                              "new land out into the sea, split into "
                              "distributaries.",
    "lake_min_area_km2": "Area needed for the substantial-lake class. Smaller "
                         "freshwater lakes still hold and route water; use Lake "
                         "display profile to hide minor lakes on general maps.",

    # --- glacial history ---
    "glaciation_enabled": "Whether a cold phase is reconstructed at all. Off "
                          "leaves a world with no glacial erosion, no till, "
                          "no ice-carved lakes and no river valleys drowned by "
                          "the sea's rise after it.",

    # --- resources ---
    "resource_model_enabled": "Whether geological resource provinces are "
                              "worked out at all. Off leaves the world with no "
                              "ore, stone or hydrocarbon map.",
    "banded_iron_peak_age_myr": "How long ago this world's ocean first carried "
                                "free oxygen. Banded iron is a dated event, "
                                "not a preference: a world whose crust is all "
                                "younger than the window has none at all.",
    "banded_iron_window_myr": "How wide that oxygenation interval was, either "
                              "side of the peak.",

    # --- biomes ---
    "forest_cover": "How readily trees close in where the climate allows "
                    "them: above 1, woodland takes steppe and savanna on "
                    "drier ground and canopies close; below 1, the land "
                    "stays open. True deserts stay deserts either way.",
    "wetland_cover": "How readily water stands on flat ground: above 1, "
                     "bogs, marshes and swamps spread onto steeper ground "
                     "and narrower floodplains; below 1, the land drains. "
                     "Which kind forms is still the climate's choice: bog "
                     "and fen where it is cool and wet, swamp forest where "
                     "summers are hot, marsh on the rivers elsewhere.",
    "savanna_max_precip_mm": "Above this much annual rain, seasonally dry "
                             "tropics stop being savanna and become forest.",
    "dry_line_scale": "Where dry country begins: a multiplier on Köppen's "
                      "dry line, the rain a place needs at its temperature "
                      "before it stops being steppe. Above 1 more ground "
                      "counts as dry, so steppe and desert spread into "
                      "forest and grassland country; below 1 they shrink to "
                      "the driest hearts. The desert ground and the dunes "
                      "follow the same line.",
    "tropical_wet_floor_mm": "The rainforest line: tropical ground whose "
                             "driest season still gets more than this "
                             "(as a yearly rate) stays rainforest. Raise it "
                             "and monsoon forest and savanna take more of "
                             "the tropics.",
    "temperate_rain_mm": "Temperate ground wetter than this a year grows "
                         "temperate rainforest rather than ordinary forest.",
    "treeline_base_m": "How high trees grow at the equator. The tree line "
                       "falls from here toward the poles, and above it the "
                       "ground is alpine.",
    "tundra_line_c": "The tundra line: where no month gets warmer than this, the ground is tundra, polar desert or ice rather than forest, steppe or desert. Earth's line, Köppen's, is 10 °C. Raise it and tundra spreads toward the equator; lower it and forest and steppe reach further toward the poles.",
    "ice_line_c": "The ice line: where even the warmest month stays below this, the ground is an ice cap, in the polar lowlands and above the tree line alike. Earth's line is 0 °C. Raise it for more ice; lower it for more bare tundra. It never rises above the tundra line.",
    "boreal_line_c": "The boreal line: warm of the tundra line, a coldest month below this makes boreal forest, cold steppe and cold desert rather than temperate country. Earth's line is −8 °C. Raise it and the taiga reaches further from the poles; lower it and temperate forest does.",
    "tropical_line_c": "The tropical line: where the coldest month stays at or above this, the ground is tropical — rainforest, monsoon forest, savanna, scrub or hot desert. Earth's line is 17 °C. Lower it and the tropics widen; raise it and they narrow toward the equator.",
    "desert_line_share": "The desert line, as a share of Köppen's dry line (the rain a place needs at its temperature before it stops being dry): ground with less rain than this share of it is desert. Earth's line is half. Raise it and deserts spread into the steppe around them; lower it and only the driest hearts stay desert.",
    "grassland_line_share": "The forest and grassland line, as a share of Köppen's dry line: ground wetter than the desert line but with less rain than this share of the dry line grows open steppe, grassland and savanna scrub rather than forest. Earth's line is the dry line itself. Raise it and grassland takes forest country; lower it and forest closes in on the plains.",
    "hot_desert_line_c": "The line between hot and cold desert: a desert whose year averages this or warmer is a hot, subtropical desert; a cooler one is a cold desert. Earth's line is 12 °C.",
    "mediterranean_summer_c": "How warm a dry summer must be for Mediterranean woodland: temperate ground whose summer soil runs dry and whose warmest month is warmer than this grows Mediterranean woodland rather than broadleaf forest. Earth's line is 19 °C.",
    "koppen_offset_even_mm": "The aridity threshold used where rain falls "
                             "evenly through the year. Köppen's dry test needs "
                             "to know when the rain comes, not only how much.",
    "koppen_offset_winter_mm": "The aridity threshold used where rain falls "
                               "mostly in the cold half of the year.",
    "reef_max_depth_m": "How deep coral can still build. Below this there is "
                        "not enough light.",
    "reef_min_temp_c": "How cold the water may get before coral cannot live "
                       "there.",
    "shelf_sea_depth_m": "How deep water may be and still be classified as "
                         "shallow shelf sea rather than open ocean.",
    "biome_smoothing_passes": "How hard isolated single-cell biomes are "
                              "removed. 0 leaves the raw classification. This "
                              "rewrites the saved biome map, so settlement, "
                              "travel and resources see the smoothed version.",
    "desert_min_area_km2": "The smallest patch of desert the biome map "
                           "shows as desert. Anything smaller becomes the "
                           "steppe or grassland around it, so dry interiors "
                           "read as a few real deserts rather than a mosaic "
                           "of county-sized ones. 0 keeps every patch.",

    # --- the impossible layer ---
    "fantasy_enabled": "Whether the world has an impossible layer at all. Off "
                       "gives a mundane planet with no places of power.",
    "theme_volcanic": "Allow fire-and-ash themed places of power to be chosen.",
    "theme_blight": "Allow blighted and corrupted themed places of power.",
    "theme_fey": "Allow fey and otherworldly themed places of power.",
    "theme_ocean": "Allow oceanic and drowned themed places of power.",
    "theme_frost": "Allow frostbound themed places of power.",
    "theme_fungal": "Allow fungal themed places of power.",
    "power_radius_km": "How large one place of power is across. A place should "
                       "read as a place — a few hundred kilometres — not as a "
                       "paint spill over a continent.",
    "leyline_max_km": "The longest line that may be drawn between two places "
                      "of power.",
    "magic_source": "Where magic comes from in this world's own account of "
                    "itself: geological, celestial, divine, biological or "
                    "unknown. This is a lore premise. It does not move a "
                    "single metre of terrain.",
    "magic_cost": "What using magic costs in this world's own account of "
                  "itself: low, moderate, high or catastrophic. A story "
                  "parameter — it shapes what is written, not what is "
                  "simulated.",

    # --- naming ---
    "name_family_min": "The fewest distinct language families CartoVox should "
                       "select for the founding hearths. Inside the range "
                       "the land decides: each shore or far-apart region "
                       "with people grows its own family. The available "
                       "family pool and number of hearths can lower this "
                       "floor, while one-family mode fixes it at one.",
    "name_family_max": "The most distinct language families CartoVox should "
                       "select for the founding hearths. Related-cluster "
                       "worlds take one family per language region within "
                       "the minimum-to-maximum range; varied worlds aim for "
                       "this ceiling, and explicit realm locks may exceed it.",

    # --- civilisation ---
    "settled_landmass_min_km2": "Every landmass at least this big gets a named "
                                "city, even if the global draw for hearths "
                                "passed it over entirely.",
    "cradle_min_separation_km": "How far apart the primary hearths must be, so "
                                "a world's first civilisations do not all "
                                "crowd one river.",
    "town_min_separation_km": "How far apart third-tier towns must be.",
    "w_agriculture": "How much weight the ability to grow food carries in "
                     "deciding where people settle. These weights are "
                     "relative and need not sum to one.",
    "w_water": "How much weight fresh water carries in settlement suitability.",
    "w_coast": "How much weight access to the sea carries in settlement "
               "suitability.",
    "w_terrain": "How much weight workable, walkable ground carries in "
                 "settlement suitability.",
    "w_highland": "How much weight defensible high ground carries in "
                  "settlement suitability.",
    "w_season": "How much weight a tolerable seasonal swing carries in "
                "settlement suitability.",
    "generated_lore": "Whether the world writes lore for its peoples as "
                      "suggestions -- histories, faiths, governments, rulers, "
                      "customs, diplomacy and story hooks -- or none at all, "
                      "keeping only realm and culture names, capitals, "
                      "territories and measured trade for an author who "
                      "brings their own lore.",
    "civilisation": "Which towns and settlements the world invents "
                    "(civilization): generated towns, cities and capitals "
                    "around yours, only the places you place (drawn, pinned "
                    "or placed with the Sculptor -- with none placed there "
                    "are none), or no peoples at all -- a physical world with "
                    "no settlements, realms, roads, sea lanes or city plans, "
                    "and a much faster build. Which realms rule them is "
                    "Realms. On a saved world both are changed under Realms & "
                    "settlements on the world dashboard, and the rebuild "
                    "starts at the peoples: the terrain stays as it is.",
    "realm_source": "Which realms -- nations, kingdoms, borders -- the world "
                    "has: generated realms grown from its own hearths around "
                    "yours, or only the realms you draw (traced with the "
                    "Sculptor's Realm tool, named on the realm roster, or "
                    "a capital you placed). Only yours keeps every generated "
                    "town, road and port; the hearths that would have been "
                    "capitals stay towns, and land no realm of yours reaches "
                    "is unclaimed. Clear generated realms on a saved world "
                    "sets this.",
    "build_realms": "Whether realm borders -- the nations and kingdoms -- are "
                    "grown around the capitals at all. Off keeps the towns, "
                    "roads and sea lanes and draws no borders, even round "
                    "the realms you drew (No realm borders under Realms).",
    "build_roads": "Whether roads are routed between settlements at all. "
                   "Off still builds the roads you draw with the Sculptor's "
                   "Road tool (Only the roads I draw under Roads).",
    "drawn_roads": "Whether the roads you draw with the Sculptor's Road tool "
                   "are built. They are built with generated roads off too; "
                   "off as well is No roads under Roads.",
    "pass_min_elev_m": "How high a road's summit must be before that summit "
                       "counts as a pass worth holding with a keep.",
    "pass_min_climb_m": "How much a road must climb before its summit counts "
                        "as a pass.",
    "pass_min_separation_km": "How far apart keeps on passes must be.",
    "build_sea_lanes": "Whether shipping lanes are routed between ports. Off "
                       "still lays the sea lanes you drew or imported (Only my "
                       "sea lanes under Sea lanes).",
    "drawn_sea_lanes": "Whether the sea lanes you drew with the Road tool, or "
                       "brought with an imported map, are laid. They are laid "
                       "with generated lanes off too; off as well is No sea "
                       "lanes under Sea lanes.",
    "sea_lane_max_km": "The longest single open-water crossing a sea lane may "
                       "make.",
    "continent_contact": "What an ocean at least 1,200 km wide means to the "
                         "peoples on either side. Connected lets lanes, trade "
                         "and wars cross it as reach allows. Distant gives "
                         "each side language families of its own. Out of "
                         "contact also lets no sea lane, trade route or "
                         "relation cross it: each side is unaware of the "
                         "other.",

    # --- output ---
    "hillshade_exaggeration": "How much vertical relief is exaggerated in the "
                              "shaded relief. Real terrain shaded truthfully "
                              "reads as flat.",
    "hillshade_azimuth_deg": "Which compass direction the light comes from on "
                             "shaded relief. 315 is the cartographic "
                             "convention of light from the north-west.",
    "draw_graticule": "Whether a latitude and longitude grid is ruled into the "
                      "map sheets saved in the world folder. The map on "
                      "screen and its exports never carry it; use the Grid "
                      "button over the map for a grid you can see and save.",
    "graticule_step_deg": "How many degrees apart the graticule lines are.",
    "draw_titles": "Whether map sheets carry their title block. Off is what "
                   "you want if the sheet is a base for your own artwork.",
    "lake_display_profile": "Which solved lakes are painted on general-purpose "
                            "relief and illustrated maps. Scientific keeps all; "
                            "Balanced and Major hide only small unnamed lakes "
                            "without changing hydrology or exported data.",
    "plate_width_world": "The delivered pixel width of a world atlas plate.",
    "plate_width_continent": "The delivered pixel width of a continent atlas "
                             "plate.",
    "plate_width_region": "The delivered pixel width of a regional atlas plate.",
    "plate_max_continents": "The most continent plates the atlas will draw.",
    "plate_max_regions": "The most regional plates the atlas will draw.",
    # --- plain words for settings that only had a code note -----------------
    # These used to show the note from config.py as their explanation:
    # "primary hearths", "one_family, related_cluster, varied_world",
    # "quiet | balanced | reference", "sea level is solved to hit this".
    "radius_km": "How big the planet is, from its centre to the surface; "
                 "Earth's is 6,371 km. A smaller world has closer horizons "
                 "and less room, and every distance on the maps follows it.",
    "day_length_hours": "How many hours one turn of the planet takes. A "
                        "shorter day spins it faster, which bends the winds "
                        "harder and narrows the climate belts; a very long "
                        "day gives hot days and cold nights.",
    "year_length_days": "How many of the planet's own days one orbit of its "
                        "star takes. It sets how long the seasons last.",
    "star_luminosity_solar": "How bright the star is, where 1 is our Sun. A "
                             "brighter star warms the planet unless the "
                             "planet orbits further out.",
    "orbital_distance_au": "How far the planet orbits from its star, where 1 "
                           "is Earth's distance. Further out is colder and "
                           "the year is longer.",
    "orbital_eccentricity": "How oval the orbit is. 0 is a circle and Earth's "
                            "is about 0.017. A larger value brings the planet "
                            "close to its star for part of the year and far "
                            "away for the rest, so one season is short and "
                            "hot and another long and cold.",
    "surface_pressure_bar": "How thick the air is, where 1 is Earth's. Thicker "
                            "air holds heat, evens out day and night and "
                            "pushes harder at the same wind speed.",
    "ocean_salinity_ppt": "How salty the sea is, in grams of salt per "
                          "kilogram of water; Earth's is about 35. Saltier "
                          "water freezes colder, so sea ice forms later.",
    "target_ice_fraction": "How much of the planet the ice should cover. -1 "
                           "lets the climate decide; a value from 0 to 0.98 "
                           "tunes the climate until the ice covers about "
                           "that share.",
    "moon_mass_lunar": "How heavy the moon is, where 1 is Earth's Moon. A "
                       "heavier moon raises higher tides; 0 is a world "
                       "without a moon.",
    "tidal_amplification": "How much shallow shelves and funnel-shaped bays "
                           "heighten the tide. Above 1 gives larger tidal "
                           "ranges along the coasts.",
    "target_land_fraction": "The share of the surface that is land. The sea "
                            "is raised or lowered until the land covers this "
                            "share.",
    "glacial_sea_level_drop_m": "How far the sea is lowered because water is "
                                "locked up in ice, as in an ice age. Shelves "
                                "and land bridges come out of the water.",
    "relief_scale": "How high the mountains and how deep the valleys are "
                    "overall: 1 is the balanced default, 2 towering, 0.5 "
                    "worn down.",
    "volcanism": "How many and how large the volcanoes are: hotspot islands "
                 "and the volcanic arcs where plates meet.",
    "n_microcontinents": "How many small fragments break off the continents "
                         "and drift as large islands.",
    "island_limit": "How many islands stand above the sea. The largest are "
                    "kept and the rest sink to shallow banks, with the land "
                    "they held added along the coasts. -1 keeps every "
                    "island. A Few islands line in Must have or Prefer, or "
                    "Many islands under Avoid, sets this for you.",
    "max_orogeny_m": "How high the tallest mountain belts can grow where "
                     "continents collide.",
    "continental_crust_fraction": "How much of the globe is continental "
                                  "crust, counting the shallow shelves round "
                                  "the coasts. More crust gives more and "
                                  "larger continents.",
    "orographic_gain": "How much rain falls where wind is pushed up a "
                       "mountainside. Higher gives wetter windward slopes "
                       "and sharper rain shadows behind them.",
    "global_mean_precip_mm": "The planet's whole water budget: the average "
                             "rainfall over the surface in a year. Earth's "
                             "is about 1,000 mm.",
    "region_wind": "A region world's what-if prevailing wind: where it blows "
                   "from and how strongly, over the region and a ring round it "
                   "only. Set from the Weather panel's What-if wind.",
    "itcz_shift_deg": "How far the tropical rain belt moves north and south "
                      "with the seasons. A larger swing gives stronger "
                      "monsoons and wider wet-and-dry tropics.",
    "thermal_pressure_gain": "How strongly land heated in summer draws in "
                             "moist sea air. Higher gives stronger monsoons.",
    "storm_wander_ms": "How far the storm tracks wander from their usual "
                       "path. Higher spreads storms and their rain more "
                       "widely.",
    "hadley_edge_deg": "The latitude of the dry subtropical belt where the "
                       "great deserts lie; Earth's is about 30 degrees.",
    "n_cradles": "How many places the first civilisations rise. Each "
                 "becomes a heartland with its own capital and people.",
    "n_secondary": "How many second-rank centres grow up after the first "
                   "civilisations, such as provincial cities.",
    "n_towns": "How many smaller towns are placed among the larger centres.",
    "irrigation_gain": "How much a river through dry land helps farming. "
                       "Higher lets people settle along desert rivers, as "
                       "along the Nile.",
    "w_resources": "How strongly ore and other resources draw settlers. It "
                   "always counts for less than food and water.",
    "road_coarsen": "How coarse a grid the realms are worked out on. Higher "
                    "is faster and rougher; the roads themselves still follow "
                    "the full map.",
    "road_max_link_km": "The longest gap between two places that one road "
                        "may join.",
    "road_wall_elev_m": "The height above which a road stops climbing "
                        "straight over and looks for a pass.",
    "wilderness_share": "How much land no realm claims. Higher leaves more "
                        "wild country between the realms.",
    "port_max_coast_km": "How close to the sea a settlement must be to "
                         "become a port.",
    "port_share": "Of the settlements close enough to the sea, the share "
                  "that become ports; the better-sheltered come first.",
    "name_max_syllables": "The longest a generated name may be, in "
                          "syllables. Longer names are thrown away and drawn "
                          "again.",
    "name_apostrophe_policy": "Whether names may contain apostrophes. Rare "
                              "keeps one where a language's rules call for "
                              "it; None removes them all.",
    "name_family_relation": "How alike the world's languages sound: one "
                            "family, a cluster of related languages, or a "
                            "varied world of unrelated ones.",
    "name_allowed_families": "The language families names may come from. "
                             "Empty allows the built-in families and any "
                             "tongues of your own.",
    "name_forbidden_families": "Language families names may never come "
                               "from, taken out after the allowed list.",
    "n_themes": "How many of the enabled themes the world's places of power "
                "use. The others stay unused.",
    "draw_leylines": "Whether lines of power are drawn between the places "
                     "of power, as a layer you can show or hide.",
    "palette": "The look of the illustrated maps: CartoVox for printed-atlas "
               "colours, Parchment for an old paper look, or a woodcut print, "
               "a watercolour wash, a medieval portolan or an Admiralty chart, "
               "each with its own ground, sea, coast lines and paper. One plate "
               "can take its own look in the plate editor.",
    "atlas_label_profile": "How many names the illustrated maps letter: "
                           "quiet for few, balanced, or reference for as "
                           "many as fit.",
    "atlas_margin": "Whether the legend and scale bar sit on a paper margin "
                    "round the map rather than over it.",
    "atlas_supersample": "How many samples each pixel of an illustrated map "
                         "is drawn from, along each side. Higher is smoother "
                         "and slower.",
    "data_map_detail_scale": "How much finer than the simulation grid the "
                             "data maps are drawn, from 1 to 4 times.",
    "atlas_village_label_density": "The share of villages and other small "
                                   "places whose names the illustrated maps "
                                   "try to letter.",
    "convergence_gain": "How much rain falls where winds meet: the tropical "
                        "rain belt and the storm tracks. Higher makes both "
                        "wetter.",
    "convective_gain": "How much rain comes from heat and humidity alone, as "
                       "afternoon thunderstorms do. Higher wets the warm, "
                       "humid lands most.",
    "land_recycle": "How much of the rain on land is breathed back by plants "
                    "and falls again further inland. Higher carries rain "
                    "deeper into the continents.",
    "continentality_gain": "How much further summer and winter drift apart "
                           "far from the sea. Higher gives hotter summers and "
                           "colder winters in continental interiors.",
    "temp_profile_exponent": "How quickly it cools from the equator towards "
                             "the poles. Lower keeps the middle latitudes "
                             "warmer for longer.",
    "river_threshold_km2": "How much land must drain into a stream before it "
                           "is drawn as a river. Lower draws more, smaller "
                           "rivers.",
    "lake_min_depth_m": "How deep a hollow must be at its deepest point "
                        "before it is kept as a lake. Lower keeps more, "
                        "shallower lakes.",
    "delta_reach_km": "How far the delta of the largest rivers fans out into "
                      "the sea.",
    "erosion_passes": "How many rounds of river cutting and slope wearing "
                      "the land goes through. More gives deeper valleys and "
                      "softer hills, and takes longer.",
    "glacial_history_strength": "How strongly past ice ages have left their "
                                "mark: carved valleys, moraines and lake "
                                "country. 0 leaves no glacial history.",
    "resource_abundance": "How rich the ground is in ore and other deposits "
                          "overall. Higher marks more and larger mining "
                          "provinces.",
    "treeline_fall_m_per_deg": "How fast the tree line drops towards the "
                               "poles, in metres for each degree of "
                               "latitude.",
    "n_assemblies": "How many groups the ancient continental cores gather "
                    "into. Fewer groups give fewer, larger continents.",
    "craton_radius_km": "The usual size of an ancient continental core. "
                        "Larger cores grow larger continents.",
    "coastal_rise_m_per_km": "How fast the land climbs inland from a quiet "
                             "coast. Higher gives coasts that rise steeply "
                             "rather than wide lowlands.",
    "hotspot_chain_length": "How many islands a mature hotspot chain holds, "
                            "like the Hawaiian islands.",
    # --- plain words for tectonics, hydrology and other internals ---------
    # These showed only their code note from config.py until Delta V16.
    "stellar_irradiance_wm2": "How much sunlight reaches the top of the air "
                              "at 1 AU from a one-Sun star, in watts per "
                              "square metre: Earth's measured 1361 builds "
                              "Earth's own climate. It is multiplied by the "
                              "star's brightness and weakened by distance, so "
                              "raising it warms the whole planet.",
    "star_mass_solar": "The star's mass, where 1 is our Sun. In the build it "
                       "sets the star's share of the tides; the planet sheet "
                       "also uses it to check that the year and brightness "
                       "you chose fit a real star.",
    "longitude_of_periapsis_deg": "The direction of closest approach in degrees from the "
                                  "planet's own northern spring equinox. In a scene, the "
                                  "longitude of perihelion is ϖ = (Ω + ω) mod 360°. Pause at the "
                                  "northern spring equinox and read the planet's longitude around "
                                  "its star. CartoVox uses (Ω + ω − that longitude − 180°) mod 360°. "
                                  "At Earth's March equinox its longitude around the Sun is 180°, "
                                  "giving 102.9° for perihelion. For Mars, the Sun's seasonal longitude at closest approach "
                                  "is 251°, so subtract 180° to get the planet's 71°. A value of "
                                  "90° puts closest approach at northern midwinter and 270° at "
                                  "northern midsummer. This matters on an eccentric orbit.",
    "precession_period_years": "How many years the spin axis takes to wobble "
                               "once round its cone, like a spinning top's: "
                               "the star's and moon's pull on the planet's "
                               "bulge turns it. As it turns, the seasons walk "
                               "round the orbit and the pole star changes. "
                               "Earth's takes about 25,772 years. 0 means no "
                               "wobble; it only matters together with the "
                               "year of the wobble below.",
    "precession_year": "Which year of the wobble the world is built at. 0 "
                       "keeps the closest approach where it is set and the "
                       "sky as drawn; half a wobble later the closest "
                       "approach falls in the opposite season and the pole "
                       "points elsewhere among the stars.",
    "obliquity_cycle_amplitude_deg": "How many degrees the tilt swings either "
                                     "side of the axial tilt over its cycle, as "
                                     "Earth's swings between 22.1° and 24.5°. "
                                     "The build simulates the tilt of its year "
                                     "of the cycle (the year of the wobble), so "
                                     "the seasons, the climate and the sky all "
                                     "take that tilt; Deep Time follows the "
                                     "whole swing. 0 keeps the tilt steady.",
    "obliquity_cycle_period_years": "How many years one swing of the tilt "
                                    "takes; Earth's about 41,000. 0 keeps the "
                                    "tilt steady.",
    "chaotic_obliquity": "For Deep Time: a planet with no large moon to "
                         "steady it has a tilt that wanders, as Mars's does "
                         "between about 0° and 60° over millions of years. "
                         "On, Deep Time's tilt wanders from 25° below the "
                         "axial tilt to 35° above it, smoothly and at "
                         "random, with the tilt swing on top, and the ice "
                         "follows. A build simulates one moment, so it reads "
                         "the axial tilt and its swing alone.",
    "spin_orbit_resonance": "Whether the spin is locked to the orbit. Three "
                            "spins every two orbits, as Mercury, gives a sun "
                            "that takes two whole years to cross the sky; "
                            "tidally locked keeps one face always to the "
                            "star (Permanent day/night). Either sets the day "
                            "and the year from the orbit; the climate still "
                            "averages each spin's sunlight, so it is "
                            "approximate.",
    "apsidal_precession_period_years": "How many years the orbit itself takes "
                                       "to turn once against the stars, its "
                                       "closest approach moving forward round "
                                       "the star (the other planets' pull does "
                                       "this). It adds to the axis's wobble: "
                                       "Earth's 112,000 years and 25,772-year "
                                       "wobble walk its closest approach round "
                                       "the seasons once every 21,000 years. "
                                       "0 means the orbit holds still.",
    "terrain_image_mode": "How an imported picture is read: greys as heights, "
                          "a plain land and water mask, a colour map of "
                          "classes, a transparent silhouette, a coloured "
                          "relief map whose tints are heights, or a contour "
                          "map's coastline. Auto detect chooses from the "
                          "picture itself.",
    "terrain_sea_level_fraction": "Where the water line falls on an imported "
                                  "picture's tones, from 0 (darkest) to 1 "
                                  "(brightest): tones below it become sea. "
                                  "When the water line is read from the "
                                  "picture, this is only a hint for that "
                                  "reading.",
    "terrain_land_max_m": "How high the highest summit of an imported map "
                          "stands, in metres. The brightest land is placed at "
                          "this height and the rest is spread below it along "
                          "an Earth-like curve, so most land stays low.",
    "terrain_ocean_depth_m": "How deep the deepest sea of an imported map "
                             "goes, in metres; the darkest water is placed at "
                             "this depth.",
    "terrain_height_gamma": "Bends how an imported picture's tones become "
                            "heights, on land and under the sea. Above 1 "
                            "keeps more ground low and saves height for the "
                            "brightest tones; below 1 lifts the middle tones "
                            "into broad highlands. 1 keeps the Earth-like "
                            "curve.",
    "plate_boundary_warp": "How ragged the borders between plates are. At 0 "
                           "each plate is a clean shape around its centre; "
                           "higher values bend the borders, and the coasts "
                           "and ranges along them, into wandering lines.",
    "plate_junction_repair_passes": "How many clean-up rounds tidy the points "
                                    "where plates meet. A grid can leave "
                                    "four plates touching at one corner, "
                                    "which real plates do not; each round "
                                    "hands corner cells to a neighbour until "
                                    "only three-way junctions remain.",
    "primary_ridge_count": "How many main spreading systems, mid-ocean ridges "
                           "fed by rising mantle, organise the plates' "
                           "motion. Each sits on a long, mostly oceanic plate "
                           "boundary, and nearby plates move away from it. "
                           "Fewer gives broad, ordered drift; more a busier "
                           "pattern.",
    "plate_motion_coherence": "How strictly plates follow the spreading "
                              "systems. At 1 every plate moves straight away "
                              "from its nearest one, so the motion reads as "
                              "one planet-wide pattern; at 0 each plate keeps "
                              "its own random heading.",
    "plate_motion_twist": "How much each plate also swings around its "
                          "spreading system instead of moving straight away "
                          "from it. 0 is pure spreading; higher adds "
                          "rotation, which turns some head-on collisions into "
                          "sliding boundaries.",
    "ridge_anchor_separation_deg": "The smallest angle across the globe "
                                   "between two main spreading systems, so "
                                   "they stay planet-sized and do not "
                                   "cluster; 42° is about 4,700 km on an "
                                   "Earth-sized world. When there are too few "
                                   "boundaries to keep that gap, it is "
                                   "relaxed.",
    "lone_craton_chance": "The chance that each continental core, after the "
                          "first of its group, drifts far away (about 1,900 "
                          "to 3,900 km on an Earth-sized world) instead of "
                          "welding into the group. Higher gives more "
                          "separate, smaller continents and large islands.",
    "craton_warp": "How much fine noise, with features of roughly 700 km, "
                   "crinkles the outline of continental crust. Higher gives "
                   "ragged coasts rich in peninsulas; lower gives smooth, "
                   "rounded continents.",
    "craton_lobe_reach": "How far each continental core's arms walk out from "
                         "its centre, in multiples of the core's radius. "
                         "Higher stretches continents into long, branching "
                         "shapes; lower keeps them compact.",
    "craton_lobe_taper": "How large each arm of a continent is compared with "
                         "its core. Near 1 the arms stay as wide as the core; "
                         "lower thins them into narrow peninsulas.",
    "craton_gulf_warp": "How strongly a second, broader distortion moves "
                        "whole stretches of the continental outline, carving "
                        "large gulfs and capes like Hudson Bay or the Bay of "
                        "Biscay. Its effect grows on worlds whose continents "
                        "are more lobed.",
    "craton_gulf_scale": "The size of those gulfs and capes: lower makes "
                         "fewer, broader bays; higher makes smaller, more "
                         "frequent ones.",
    "summit_soft_ceiling_m": "The height above which mountains are squeezed "
                             "rather than cut off: past it, extra uplift adds "
                             "only a little height, so stacked ranges, "
                             "volcanoes and noise cannot build impossible "
                             "peaks, yet summits stay distinct. It grows with "
                             "the relief scale.",
    "ridge_height_m": "How high mid-ocean ridges rise above the deep sea "
                      "floor before the narrow rift valley along their crest "
                      "is cut. The swell fades away from the ridge over the "
                      "ridge reach.",
    "arc_continent_reach_km": "How near continental crust must be to a "
                              "colliding plate edge for the collision to "
                              "count as one against a continent: a coastal "
                              "range like the Andes instead of an island arc "
                              "out at sea. It also bounds how far a coast "
                              "counts as an active, steep margin.",
    "arc_probe_km": "How far to each side of a colliding boundary CartoVox "
                    "looks for continental crust when choosing between an "
                    "island arc and a coastal range. Neighbouring cells "
                    "always agree, so the look has to reach a few hundred "
                    "kilometres.",
    "rift_floor_m": "How far the floor of a stalled rift, where a continent "
                    "began to split and stopped, drops below the ground "
                    "around it. On land the rift becomes a chain of "
                    "fault-bounded basins; negative is down.",
    "rift_shoulder_m": "How high the land is pushed up along both sides of a "
                       "stalled rift, like the raised edges of East Africa's "
                       "rift valleys. A stretch of rift that foundered and "
                       "flooded keeps little of it.",
    "rift_segment_share": "How much of a stalled rift's length is sunken "
                          "basin rather than the raised ground between "
                          "basins. Lower breaks a rift into separate lakes "
                          "like Tanganyika and Malawi; 1 makes one continuous "
                          "trough.",
    "rift_segment_scale": "How long each rift basin is: higher makes shorter "
                          "basins (about 318 km at 44), lower longer ones.",
    "rift_sill_floor": "How much of the rift's depth is left on the high "
                       "ground between two basins. 0 closes the trough there "
                       "completely; higher lets it carry on, shallower, so "
                       "the basins join.",
    "rift_sill_uplift_m": "How high the ground between two rift basins is "
                          "raised, so neighbouring basins stay separate lakes "
                          "instead of flooding into one channel.",
    "land_break_m": "How much fine relief is added to land that is both "
                    "narrow and low, so a thin ridge just above the sea "
                    "breaks into a chain of islands and drowned valleys, like "
                    "the Aleutians, instead of one unbroken blade. 0 turns "
                    "it off; wide land is never touched.",
    "land_break_scale": "The size of that added detail: higher gives finer, "
                        "more closely spaced breaks.",
    "land_break_reach_km": "How near the sea land must be, measured inland "
                           "from the shore, to count as narrow and receive "
                           "that detail. Land further inland is left alone.",
    "land_break_relief_m": "How far above the waterline land can stand and "
                           "still receive that detail; higher ground fades "
                           "out of it.",
    "land_break_polar_cap": "The most that detail is strengthened toward the "
                            "poles, where the flat map stretches land east to "
                            "west. 1 keeps it the same at every latitude.",
    "rift_flood_share": "What share of a rift's length is a foundered stretch "
                        "that drops deeper and floods into an arm of the sea "
                        "or a long lake.",
    "rift_flood_gain": "How much deeper a foundered stretch drops than the "
                       "ordinary rift floor: at 1.9 it is nearly three times "
                       "as deep.",
    "interior_basin_km": "The typical radius of an interior basin, a broad "
                         "sag inside a continent where lowlands, lakes or an "
                         "inland sea collect. Each basin varies around it.",
    "interior_basin_depth_m": "How far a typical interior basin sinks at its "
                              "centre. Deep enough, and its floor falls below "
                              "sea level and floods.",
    "interior_basin_depth_spread": "How much basin depths vary around that "
                                   "typical depth: higher makes most basins "
                                   "shallow and a few very deep.",
    "interior_basin_flood_chance": "The chance that each interior basin is "
                                   "drawn deep and wide enough to drown as an "
                                   "inland sea, like the Caspian or Hudson "
                                   "Bay.",
    "interior_basin_wobble": "How irregular a basin's edges are; 0 gives "
                             "smooth oval dishes.",
    "interior_basin_aspect_min": "The least a basin system is stretched along "
                                 "its long axis. Each basin picks a stretch "
                                 "between this and the most, so basins follow "
                                 "old fault lines instead of making round "
                                 "seas.",
    "interior_basin_aspect_max": "The most a basin system is stretched along "
                                 "its long axis; see the least stretch above.",
    "interior_basin_lobes": "How many overlapping sub-basins make up each "
                            "basin system, laid out along its long axis.",
    "igneous_province_km": "The typical radius of a large igneous province, a "
                           "plateau of stacked lava flows like the Deccan "
                           "Traps, left where a mantle plume first reached "
                           "the surface. Each one is drawn somewhat smaller "
                           "or larger.",
    "igneous_province_height_m": "The typical thickness of the stacked lava "
                                 "in a large igneous province, before the "
                                 "world's volcanism and later erosion scale "
                                 "it.",
    "hotspot_island_km": "The radius of one volcano in a hotspot chain like "
                         "Hawaii; older volcanoes down the chain are wider "
                         "and lower. Keep it well under the chain's spacing "
                         "of about 225 km so it stays a string of islands.",
    "hotspot_swell_m": "How high the broad rise under a hotspot chain stands: "
                       "the swell of sea floor its volcanoes sit on.",
    "coastal_transition_km": "How far inland a quiet, passive coast rises "
                             "gradually from the sea. Within this band the "
                             "land is held to a gentle climb up from a "
                             "coastal plain, so the shore does not step "
                             "straight from sea to highland.",
    "active_margin_transition_km": "The same band on an active coast beside a "
                                   "colliding plate edge, like the Andes: "
                                   "narrower, so the land climbs more steeply "
                                   "from the sea.",
    "active_margin_rise_m_per_km": "How fast the land may climb inland on an "
                                   "active coast, in metres per kilometre.",
    "nearshore_depth_m_per_km": "How quickly the sea floor deepens moving "
                                "away from a quiet coast, in metres per "
                                "kilometre, across the near-shore band.",
    "continental_relief_m": "How rough the land is: the height of the random "
                            "hills and hollows laid over continents beneath "
                            "mountains and basins, rougher near active plate "
                            "edges.",
    "oceanic_relief_m": "The same random roughness on the sea floor.",
    "seam_window_km": "How wide a stretch of open ocean CartoVox looks for "
                      "when choosing where to cut the flat map's left and "
                      "right edges, so no continent is split in two. A wider "
                      "window seeks the broadest sea; a narrower one can fit "
                      "the cut through a strait.",
    "ice_albedo_cooling_c": "How much colder ice-covered ground and sea are "
                            "in the yearly mean, because ice reflects "
                            "sunlight back to space. It scales with how much "
                            "of each place is ice; 0 turns the feedback off.",
    "ice_sheet_hold_c": "How much warmer a summer the ice sheets of an ice "
                        "age can survive, in degrees: built ice stands high "
                        "and stays white, so it keeps its own summers cold. 0 "
                        "keeps ice only where bare ground's summers stay "
                        "near freezing; higher keeps bigger sheets.",
    "ocean_thermal_damping": "How much of the sun's seasonal swing in "
                             "temperature the sea keeps in the tropics and "
                             "subtropics; the storm belts' deeper-stirred "
                             "seas keep less. Water stores heat, "
                             "so a low value gives mild, even seasons over "
                             "the ocean. A year longer than the default lets "
                             "more of the swing through.",
    "land_thermal_damping": "How much of the seasonal swing land keeps, "
                            "before distance from the sea raises it further. "
                            "Higher gives hotter summers and colder winters "
                            "inland.",
    "heat_transport_passes": "How strongly air and sea carry heat from the "
                             "equator toward the poles. More passes even out "
                             "temperatures between latitudes, warming the "
                             "poles and cooling the tropics; 0 leaves each "
                             "latitude at what its own sunlight gives.",
    "max_seasonal_swing_c": "A safety rail on how far any season can stray "
                            "from the yearly mean temperature, in degrees. It "
                            "only binds on extreme planets, such as a steep "
                            "tilt, where a sunless season would otherwise "
                            "read hundreds of degrees below zero.",
    "ferrel_edge_deg": "The latitude of the subpolar low, the poleward edge "
                       "of the mid-latitude westerlies where travelling "
                       "storms gather (about 60° north and 65° south on "
                       "Earth). Moving it shifts the stormy belt and the "
                       "polar easterlies beyond it.",
    "itcz_land_boost": "How much further the tropical rain belt follows the "
                       "sun over land than over sea in summer, beyond the "
                       "pull of the land's own heat lows. Higher carries "
                       "monsoon rain deeper into continents.",
    "pressure_smoothing_km": "The size below which temperature contrasts do "
                             "not shape the air pressure map: land and sea "
                             "differences are blurred to this scale before "
                             "they make highs and lows. Larger gives broad, "
                             "smooth pressure systems.",
    "divergence_smoothing_km": "The scale over which rising and sinking air "
                               "is averaged before it decides where rain is "
                               "helped or held back. Smaller keeps finer "
                               "detail but lets numerical ripple band the "
                               "rainfall.",
    "rainout_base": "The baseline rate at which air rains out its moisture "
                    "even without being lifted. It is kept small, because "
                    "rain needs air to rise over mountains or in storms; "
                    "higher drops more rain close to where moist air comes "
                    "ashore.",
    "subsidence_suppression": "How strongly sinking air stops rain, which is "
                              "what makes the subtropical deserts. Near 1 it "
                              "all but shuts off rain where air sinks "
                              "hardest; lower lets moist air rain under the "
                              "subtropical highs anyway.",
    "eddy_mixing": "How much moisture travelling storms spread around, on top "
                   "of what the steady winds carry. Higher evens out "
                   "rainfall and carries moisture further inland; lower "
                   "leaves sharper contrasts between wet and dry.",
    "current_sst_gain": "The most, in degrees, that ocean currents can warm "
                        "or cool the sea surface compared with the average at "
                        "its latitude, as warm currents like the Gulf Stream "
                        "and cold ones off western coasts do.",
    "hydro_depression_epsilon_m": "The least depth a hollow in the ground "
                                  "must have to count as a closed basin that "
                                  "could hold a lake, rather than as flat "
                                  "ground water runs across.",
    "hydro_micro_depression_area_km2": "Hollows smaller than this area, and "
                                       "shallower than the depth below, are "
                                       "treated as quirks of the grid and "
                                       "filled, so rivers run through them "
                                       "instead of stopping in tiny ponds.",
    "hydro_micro_depression_depth_m": "The depth that goes with that area: "
                                      "hollows shallower than this and "
                                      "smaller than that area are filled; "
                                      "deeper ones are kept as possible "
                                      "lakes.",
    "hydro_breach_max_depth_m": "The deepest obstruction a river may cut "
                                "through to drain a hollow too big to fill. "
                                "Deeper rims are kept, and the hollow holds a "
                                "lake or a closed basin.",
    "hydro_breach_max_length_cells": "The longest channel, in grid cells, "
                                     "that may be cut to drain a hollow. A "
                                     "hollow that would need a longer cut "
                                     "keeps its lake.",
    "runoff_infiltration_scale": "How readily rain soaks into soil and rock "
                                 "across the whole planet, multiplying each "
                                 "ground's own permeability. Higher sends "
                                 "more water underground and less straight "
                                 "off the surface, for steadier rivers.",
    "groundwater_baseflow_fraction": "The share of water draining through the "
                                     "soil of permeable ground that "
                                     "recharges the groundwater, which "
                                     "returns it to rivers slowly as "
                                     "baseflow. Tighter ground recharges "
                                     "less, and the rest reaches the rivers "
                                     "sooner.",
    "groundwater_recession_per_year": "How fast aquifers drain into the "
                                      "rivers, per year. Low keeps water "
                                      "underground for longer, so rivers keep "
                                      "flowing through the dry season; high "
                                      "empties it quickly.",
    "vegetation_interception_max": "The largest share of rainfall a full "
                                   "forest canopy catches and returns to the "
                                   "air before it reaches the ground. Thinner "
                                   "vegetation catches proportionally less.",
    "snowmelt_factor_mm_c_day": "How many millimetres of snow melt per day "
                                "for each degree above the melting "
                                "temperature. Higher melts snow earlier and "
                                "brings the spring floods sooner.",
    "snowmelt_base_temperature_c": "The temperature above which snow on the "
                                   "ground starts to melt.",
    "glacier_melt_mm_yr": "Background meltwater, in millimetres a year, that "
                          "ground still holding ice from past glaciation "
                          "feeds into rivers, scaled by how glaciated it is "
                          "and how warm the season is.",
    "river_min_mean_discharge_m3s": "The average flow, in cubic metres per "
                                    "second, at which a channel is drawn as a "
                                    "seasonal river. Lower draws more, "
                                    "smaller rivers; higher keeps only big "
                                    "ones.",
    "river_min_peak_discharge_m3s": "The flood-season peak flow at which a "
                                    "channel that is dry most of the year is "
                                    "still drawn, as a flash or ephemeral "
                                    "river like a wadi. Lower draws more "
                                    "dry-land channels.",
    "river_perennial_min_discharge_m3s": "The least low-season flow, in cubic "
                                         "metres per second, a river needs "
                                         "to count as perennial, flowing all "
                                         "year.",
    "river_perennial_min_fraction": "The least share of its average flow a "
                                    "river's driest season must keep for the "
                                    "river to count as perennial. With the "
                                    "flow above, it separates year-round "
                                    "rivers from seasonal ones.",
    "landscape_erosional_age_myr": "How long, in millions of years, rivers "
                                   "have had to work the land. Older "
                                   "landscapes have more mature channels with "
                                   "wider meanders on gentle ground; it "
                                   "changes how rivers look, not where they "
                                   "run.",
    "sediment_supply_scale": "How much sediment the land sheds into rivers, "
                             "as a multiplier. More gives braided and "
                             "wandering channels and bigger deltas; less "
                             "favours single, stable channels.",
    "bank_cohesion_scale": "How firmly river banks hold together, from "
                           "vegetation and tight ground, as a multiplier. "
                           "Firmer banks resist wandering and favour narrow, "
                           "many-branched channels on flat ground.",
    "floodplain_development": "How wide the floodplains beside rivers are, as "
                              "a multiplier on the width estimated from each "
                              "river's size and how hemmed in its valley is.",
    "channel_meander_scale": "How strongly river courses curve, as a "
                             "multiplier on the curvature the simulation "
                             "allows each stretch from its slope, flow and "
                             "valley. Lower draws straighter courses; steep "
                             "or hemmed-in stretches stay straight whatever "
                             "it is.",
    "channel_braiding_threshold": "How much sediment a river must carry per "
                                  "cubic metre of flow before it splits into "
                                  "braided threads. At 0.62 that is about 1 "
                                  "kg per cubic metre, like the Brahmaputra; "
                                  "each third of the range lower makes "
                                  "braiding ten times easier.",
    "lake_evaporation_scale": "How much water lakes lose to evaporation, as a "
                              "multiplier. Higher shrinks lakes in warm, dry "
                              "places and leaves more basins without an "
                              "outlet.",
    "lake_seepage_mm_yr": "How much water, in millimetres a year, leaks out "
                          "of lakes through their beds into the ground.",
    "lake_closed_salinity_aridity": "How dry a climate must be, from 0 to 1, "
                                    "for a lake with no outlet to turn salt, "
                                    "like the Dead Sea or the Great Salt "
                                    "Lake. Lower makes more salt lakes.",
    "delta_max_slope": "The steepest a river's last stretch to the sea may "
                       "be, as a gradient, for the river to build a delta. "
                       "Steeper rivers carry their load straight out to sea.",
    "delta_max_depth_m": "How deep the sea at a river's mouth may be, as a "
                         "negative height, for a delta to build there. A "
                         "river that drops into deeper water builds none.",
    "soil_profile_depth_m": "How deep a mature soil grows on ordinary, "
                            "workable ground. Weathering, deposits and "
                            "volcanic ash deepen it; erosion, ice scour and "
                            "old shield interiors thin it.",
    "glacial_max_cooling_c": "How much colder the coldest phase of the "
                             "world's ice ages was than today, in degrees. "
                             "That cold phase decides how far the old ice "
                             "sheets spread and how much ground they carved.",
    "glacial_sheet_reach_km": "How far past ice sheets spread out from where "
                              "ice could first settle, on cold high latitudes "
                              "and high mountains, scaled by the strength of "
                              "the glacial history.",
    "glacial_max_erosion_m": "The most ground past ice sheets scraped away on "
                             "ordinary terrain, in metres; deep troughs and "
                             "overdeepened basins can go about a third "
                             "deeper.",
    "glacial_max_deposition_m": "The most till and moraine retreating ice "
                                "left behind, in metres, on gentle ground "
                                "near its old margins.",
    "glacial_lake_density": "How thickly a scoured, once-glaciated landscape "
                            "is dotted with small lakes, tarns and kettle "
                            "ponds, as in Finland or the Canadian Shield, as "
                            "a multiplier.",
    "glacial_fjord_depth_m": "How far below sea level the ice's outlet "
                             "valleys were cut where they reached the coast, "
                             "making fjords. 0 cuts none.",
    "resource_mountain_bias": "How strongly metal deposits are favoured in "
                              "mountain belts near colliding plate edges, as "
                              "copper is in the Andes. 0 leaves them where "
                              "the rock alone puts them.",
    "resource_min_prospectivity": "How promising the ground must be, from 0 "
                                  "to 1, before its best deposit type is "
                                  "mapped as a mineral province. Higher maps "
                                  "fewer, richer provinces.",
    "koppen_offset_summer_mm": "Part of Köppen's rule for where deserts and "
                               "steppes begin: the extra rain, in millimetres "
                               "a year, that a place whose rain falls mostly "
                               "in summer needs to escape the dry climates, "
                               "on top of 20 times its mean temperature. "
                               "Summer rain evaporates faster.",
    "plate_max_dimension": "The longest edge, in pixels, any atlas plate may "
                           "be drawn at, whatever width is asked for. With "
                           "the memory guard on, this machine's free memory "
                           "may lower it further.",
    "atlas_memory_guard": "Sizes each atlas plate to fit the memory this "
                          "machine has free, so a big atlas cannot run out of "
                          "memory halfway. Off draws every plate at the size "
                          "asked for.",
    "atlas_memory_headroom": "The share of free memory one atlas plate may "
                             "use when the memory guard is on. Lower is safer "
                             "while other programs run; higher allows larger "
                             "plates.",
    "atlas_coast_weight_px": "How heavy the inked shoreline is on atlas "
                             "plates; the offshore strokes beside it are "
                             "spaced and sized from it too.",
    "atlas_coast_hachures": "How many concentric strokes, fading outward, "
                            "follow the coast offshore on atlas plates, the "
                            "engraver's way of making water read as water. 0 "
                            "draws none.",
    "atlas_shelf_stroke": "Draws one firmer line on atlas plates where the "
                          "continental shelf drops away into deep water.",
    "atlas_depth_contours": "Draws engraved depth lines, at 2,200 and 4,400 "
                            "m, across the open sea on atlas plates.",
    "atlas_sea_rhumbs": "Draws a faint compass web of rhumb lines over the "
                        "open sea, as on an old portolan chart, centred on "
                        "the deepest water in the frame. Never on regional "
                        "plates.",
    "data_map_coast_detail": "Adds a fine crinkle, smaller than one "
                             "simulation cell, to the coastline drawn on data "
                             "maps such as biomes and climate, from 0 (off) "
                             "to 1. It changes only the drawing.",
    "atlas_coast_detail": "The same fine crinkle on the shoreline of atlas "
                          "plates.",
    "atlas_lake_shore_detail": "A fine irregularity, smaller than one cell, "
                               "along lake shores on atlas plates.",
    "atlas_ground_softness": "How softly the painted ground on atlas plates "
                             "blends from one biome into the next, in grid "
                             "cells of blur.",
    "plate_region_km": "The height, in kilometres, of a regional atlas plate "
                       "that CartoVox frames on its own. A plate framed on a "
                       "whole realm stays at least six tenths of this tall.",
    "brush_variants": "How many differently drawn versions of each painted "
                      "stamp the illustrated atlas draws from, so repeated "
                      "trees, hills and peaks do not look identical.",
}


# ---------------------------------------------------------------------------
# The hover line
# ---------------------------------------------------------------------------
# What the settings sheet shows beside a setting's name, behind its "i": one
# short sentence (at most fifteen words) for a setting whose name, unit and
# range do not already say what it does. A setting that is a familiar idea
# (radius, gravity, tilt, the graticule) or whose definition only restates
# its name has no entry, so it carries no mark at all. The full definition
# above still feeds search and the "what does this change" disclosure.

HINTS: Dict[str, str] = {
    # --- identity ---
    "story_seed": "Names, lore and places of power on the same land; -1 follows the world seed.",
    # --- the planet ---
    "gravity": "Only the tide model reads it for now.",
    "day_length_hours": "A shorter day gives more, narrower wind and rain bands.",
    "rotation_direction": "Retrograde reverses Coriolis and sunrise; a tilt past 90° reverses it again.",
    "season_strength": "1 keeps the sun's seasons; 0 is the same warmth all year.",
    "season_hold": "The part of the year that stays as the seasons weaken.",
    "axial_tilt_deg": "Past 90° the planet is turned over and spins backwards; 97° has 83°'s seasons.",
    "illumination_mode": "Permanent day/night changes generated climate; spin remains independently authored.",
    "substellar_lat_deg": "Star-facing point, degrees north; used with permanent day/night.",
    "substellar_lon_deg": "Star-facing point, degrees east; used with permanent day/night.",
    "year_length_days": "In local days; follows the orbit when kept in step. Longer years swing wider.",
    "star_mass_solar": "Also sets the solar tide and, with the orbit, the year.",
    "orbital_eccentricity": "0 is a circle; Earth's is about 0.017.",
    "longitude_of_periapsis_deg": "From scene angles, use (Ω + ω − the planet’s longitude at northern spring equinox − 180°) mod 360°.",
    "precession_period_years": "Years for the spin axis to wobble once round its cone; Earth about 25,772.",
    "precession_year": "Which year of the wobble to build; 0 keeps the sky as set.",
    "apsidal_precession_period_years": "Years for the orbit to turn once against the stars; Earth about 112,000.",
    "obliquity_cycle_amplitude_deg": "Degrees the tilt swings either way; Earth about 1.2.",
    "obliquity_cycle_period_years": "Years for one swing of the tilt; Earth about 41,000.",
    "spin_orbit_resonance": "A locked spin sets the day and year from the orbit.",
    "chaotic_obliquity": "Deep Time's tilt wanders tens of degrees, as Mars's.",
    "atmospheric_greenhouse_c": "Warmer or colder planet: degrees added to every temperature before the climate is solved.",
    "ocean_salinity_ppt": "Saltier seas freeze colder.",
    "target_ice_fraction": "-1 lets ice emerge; otherwise the climate is tuned to reach this.",
    "moon_orbital_period_days": "Sets the lunar month of the world's calendar.",
    "moon_inclination_deg": "Spreads the tidal bulge over more latitudes.",
    "tidal_amplification": "How much shelves and funnelled bays amplify the tide.",
    "world_shape": "A disc puts the land on a flat round world with an Edge.",
    "disc_rim_deg": "A wider disc spans more climates from hub to rim.",
    "flat_outline": "The flat world's shape inside its sheet.",
    "flat_width_km": "The flat world's width, east to west.",
    "flat_height_km": "The flat world's height, north to south.",
    "flat_edge": "Sea all round, a wall, or a world that wraps round.",
    "flat_mask_path": "Light pixels of this picture are the world.",
    "flat_sun": "Where the flat world's light comes from.",
    "flat_sun_height_km": "Lower makes the ground under the sun much warmer than the rest.",
    "flat_sun_reach": "Shorter brings longer nights and colder edges.",
    "flat_season_swing": "Higher makes stronger seasons.",
    "flat_wind_turn_deg": "Turns the winds from straight down the pressure gradient.",
    "flat_spin_gradient": "Higher crowds the currents harder against the western shores.",
    "disc_warm_ring_deg": "Lower brings the warmest ring in from the rim toward the hub.",
    "disc_climate_scale": "Higher makes the warm band narrower and the rings closer.",
    "disc_cold_ring_deg": "Above 0 a cold band lies on this ring, warmer toward the hub and rim.",
    "disc_faces": "2 gives the disc a back with peoples of its own.",
    "disc_face_light": "A coin-flip or a sun circling the rim.",
    "disc_flip_lean_deg": "Higher makes both faces cooler, with stronger seasons.",
    "exomoon_enabled": "The host sets day, year and tilt, and eclipses the near side.",
    "host_mass_jupiter": "The giant's mass; 13 Jupiters and more is a brown dwarf.",
    "host_radius_jupiter": "A bigger giant casts a wider shadow and longer eclipses.",
    "host_internal_temperature_k": "The giant's own glow, which warms the near side.",
    "host_obliquity_deg": "The giant's tilt; most of the moon's tilt and seasons.",
    "exomoon_distance_km": "The moon's orbit around the giant; sets the day length.",
    "exomoon_inclination_deg": "The moon's orbit tilt to the giant's equator.",
    "exomoon_eccentricity": "Above 0, tidal heat inside and a tide once an orbit.",
    "exomoon_sub_host_lon_deg": "Where the giant hangs in the sky, over the equator.",
    "runaway_greenhouse": "Past the runaway edge, the seas boil away instead of staying.",
    "runaway_greenhouse_stage": "Shrinking seas, a steam world, or Venus.",
    "rings_enabled": "Rings over the equator; their shadow cools winter latitudes.",
    "ring_inner_radii": "Inner edge in planet radii; 1 is the ground.",
    "ring_outer_radii": "Outer edge; wider rings shade more latitudes.",
    "ring_tilt_deg": "Ring plane's tilt from the equator; real rings sit at 0.",
    "ring_optical_depth": "Thicker rings dim their winter shadow more.",
    "ring_colour": "Colour on the globe and in the sky.",
    "star_system": "One star, a close pair circled together, or a far companion.",
    "companion_mass_solar": "The second star's mass.",
    "companion_luminosity_solar": "The second star's light, added at its distance.",
    "binary_separation_au": "The close pair's distance apart; keep orbits wider.",
    "companion_distance_au": "The far companion's distance from the first star.",
    "companion_longitude_deg": "Where along the ecliptic the companion stands.",
    "max_tidal_range_m": "A cap, so funnelling estuaries cannot run away.",
    "target_land_fraction": "Sea level is solved to reach this share of land.",
    "glacial_sea_level_drop_m": "Sea lowered by water held in ice; dries the shelves.",
    # --- terrain import ---
    "terrain_image_mode": "How an imported picture is read; the import panel sets it.",
    "terrain_sea_level_fraction": "Picture tones below this read as water, unless read from the map.",
    "terrain_sea_level_auto": "Finds the water line in the picture's tones; off uses the sea-level fraction.",
    "terrain_land_max_m": "Height of the imported world's highest summit.",
    "terrain_ocean_depth_m": "Depth of the imported world's deepest trench.",
    "terrain_height_gamma": "Above 1 keeps most land low, with a few sharp peaks.",
    "terrain_height_range": "Raw and Full range read the file linearly, as Gaea and World Machine export it.",
    "terrain_height_low_m": "Below zero for a sea floor; above zero if black is dry land.",
    "terrain_height_high_m": "Everest is 8,849 m.",
    "terrain_relief_placement": "Where borrowed relief gathers inside a coastline that carries no heights.",
    "terrain_land_heights": "Picture reads its shading; guide follows its shape; Raised keeps only the coast.",
    "terrain_sea_floor": "Picture reads the sea's tones; guide follows them; Shaped keeps only the coast.",
    "terrain_guide_strength": "How closely a guide picture is followed: 0 loosely, 1 closely.",
    "terrain_range_height_m": "How high ranges painted or drawn on the map rise above their land.",
    "terrain_ground": "Rebuilt fits heights to a real planet and erodes them; Kept leaves them untouched.",
    "terrain_class_steer": "How far climate bends toward painted classes: 0 none, 1 standard, 1.5 mostly.",
    # --- tectonics: plates ---
    "n_plates": "Few plates give long simple coasts; many give a crumpled world.",
    "plate_junction_repair_passes": "Turns four-way plate crossings into triple junctions.",
    "primary_ridge_count": "Mantle upwellings that organise plate motion.",
    "plate_motion_coherence": "Shared spreading motion versus each plate's own rotation.",
    "plate_motion_twist": "Rotation around each spreading system.",
    "ridge_anchor_separation_deg": "Keeps primary ridge systems apart at planetary scale.",
    # --- tectonics: continents ---
    "n_cratons": "Ancient continental cores; this, more than plates, sets how many continents.",
    "n_assemblies": "Clusters the cratons weld into.",
    "craton_warp": "Warp that shapes coastlines, at about 700 km.",
    "craton_lobe_reach": "How far a continent's arms reach, in craton radii.",
    "craton_lobe_taper": "Each arm's size relative to the one before.",
    "craton_gulf_warp": "Long-wavelength warp that cuts gulfs and capes.",
    "craton_gulf_scale": "Lower gives broader lobes.",
    "craton_shape_spread": "0 makes every landmass alike; higher lets one come out wildly lobed.",
    "continental_crust_fraction": "Share of the globe, shelves included.",
    "n_microcontinents": "Rifted-off fragments and large islands.",
    "island_limit": "Most islands kept above the sea; -1 keeps them all.",
    "continent_target": "0 leaves it to the cratons, usually four to six.",
    "continent_size_grading": "1 keeps counted continents near one size; 2.5 makes two large and two small.",
    "continent_zones": "Groups continents with wider sea between groups; 0 or 1 is one group.",
    "continent_cold_zones": "Zones toward the poles; the first two take the poles.",
    "continent_isolated_zones": "Zones ringed by 1,800 km of ocean with no sea lanes.",
    "continent_zone_gap_km": "Sea between reachable zones; wider keeps its ocean clear of islands.",
    "coast_raggedness": "0 smooth, 1 the default, 2 doubles every bay.",
    "coastal_deposition": "Barrier islands, lagoons, spits, reefs and atolls; 0 builds none.",
    "coast_margin_typing": "Trench-facing coasts stay straight, rifted ones bayed, showing plate motion.",
    "coastal_erosion": "Soft ground between hard headlands becomes bays; hard rock stands as capes.",
    "craton_max_latitude_deg": "How near the poles continents may start; 90 removes the limit.",
    "craton_min_latitude_deg": "How near the equator continents may start; 0 removes the limit.",
    # --- tectonics: relief ---
    "continental_base_m": "Height of continental crust before mountains are added.",
    "max_orogeny_m": "Height of the tallest collision belt.",
    "summit_soft_ceiling_m": "Peaks above this are compressed rather than clipped.",
    "ridge_height_m": "Mid-ocean ridge swell above the abyssal plain.",
    "trench_depth_m": "0 cuts no trenches; the default's deepest are about 11 km, like Earth's.",
    "trench_reach_km": "Wider spreads trenches into broad deep basins; Earth's are 60-70 km across.",
    "range_spacing_km": "Distance between parallel ranges in a belt; wider gives fewer, greater ranges.",
    "range_relief_share": "How deep the valleys between ranges cut; 0 is one smooth swell.",
    "dissection_m": "Ridge-to-valley depth carved into high ground; stops mountains reading as domes.",
    "dissection_scale": "Higher packs shorter valleys closer together; the grid caps it.",
    "collision_reach_km": "Wider makes plateaux; narrower makes one sharp range.",
    "arc_continent_reach_km": "Range at which a continent still overrides an island arc.",
    "arc_probe_km": "How far each side to look for an arc.",
    "rift_floor_m": "Trough depth of a stalled rift.",
    "rift_shoulder_m": "Uplift flanking a stalled rift.",
    "rift_segment_share": "Share of rift length that is graben.",
    "rift_segment_scale": "Higher gives shorter segments.",
    "rift_sill_floor": "Trough depth at a sill between grabens.",
    "rift_sill_uplift_m": "Structural high between grabens.",
    "drawn_realm_hold": "1: drawn borders hold every land cell; lower makes them an influence; 0 ignores.",
    "land_break_m": "Detail added where land is narrow and low.",
    "land_break_scale": "Its wavelength; higher is finer.",
    "land_break_reach_km": "How far inland still counts as narrow.",
    "land_break_relief_m": "How far above the waterline still counts as low.",
    "land_break_polar_cap": "Extra detail where the map stretches near the poles.",
    "rift_flood_share": "Share of rift length that fails and floods.",
    "rift_flood_gain": "Extra depth on a failed segment.",
    "n_interior_basins": "Broad shallow sags inland, like Hudson Bay or the Baltic.",
    "interior_basin_depth_spread": "Spread of basin depths; higher gives a few very deep ones.",
    "interior_basin_flood_chance": "Share deep enough to flood as inland seas.",
    "interior_basin_wobble": "Irregularity; 0 is a perfect dish.",
    "interior_basin_aspect_min": "Least elongation of a basin system.",
    "interior_basin_aspect_max": "Most elongation of a basin system.",
    "interior_basin_lobes": "Overlapping sub-basins per system.",
    "n_igneous_provinces": "Flood-basalt plateaus like the Deccan Traps; they weather to fertile ground.",
    "igneous_province_km": "Radius of each basalt plateau.",
    "igneous_province_height_m": "Thickness of the stacked lava flows.",
    "n_hotspots": "Mantle plumes, each leaving a chain of islands.",
    "hotspot_chain_length": "Islands in a mature chain.",
    "hotspot_island_km": "Radius of one shield volcano.",
    "hotspot_swell_m": "The rise a whole chain sits on.",
    "shelf_outer_km": "Shelf width from the shore to the slope.",
    "shelf_inner_km": "Width of the shallow inner shelf.",
    "slope_depth_m": "Depth at the foot of the continental slope.",
    "shelf_depth_outer_m": "Depth at the shelf's outer edge.",
    "shelf_depth_inner_m": "Depth just offshore.",
    "coastal_plain_m": "Height just behind a passive coast, before it climbs.",
    "coastal_transition_km": "Passive coasts: distance from the shore to interior height.",
    "active_margin_transition_km": "Mountain-backed coasts: distance from the shore to interior height.",
    "coastal_rise_m_per_km": "How fast passive coasts climb inland.",
    "active_margin_rise_m_per_km": "How fast mountain-backed coasts climb inland.",
    "nearshore_depth_m_per_km": "How fast the sea floor drops off a passive coast.",
    "active_nearshore_depth_m_per_km": "How fast the sea floor drops off a mountain-backed coast.",
    "relief_scale": "2 is towering, 0.5 worn down.",
    "volcanism": "Scales hotspots and arc volcanoes.",
    "land_relief": "Flat levels all land to a low plain for you to sculpt.",
    "noise_octaves": "More layers of fine detail; slower.",
    "noise_base_frequency": "Lower gives broader features.",
    "noise_lacunarity": "How much finer each detail layer is.",
    "noise_gain": "Below 0.5 smooth ground; above it, rough.",
    "continental_relief_m": "Noise amplitude on land.",
    "oceanic_relief_m": "Noise amplitude on the sea floor.",
    # --- presentation of the sphere ---
    "center_continents": "Moves the map's edge into open ocean; shifts every saved longitude.",
    "seam_window_km": "Width of open ocean the edge looks for.",
    # --- climate: temperature ---
    "equator_sst_c": "Sea surface temperature at the equator, before currents and seasons.",
    "polar_sst_c": "Sea surface temperature at the poles, before ice.",
    "temp_profile_exponent": "Lower flattens the temperature curve across mid-latitudes.",
    "ice_albedo_cooling_c": "Extra cooling where ice reflects sunlight, bounded.",
    "ice_sheet_hold_c": "Built ice sheets survive summers this much warmer than bare ground.",
    "ocean_thermal_damping": "Share of the seasonal swing kept over water.",
    "land_thermal_damping": "Share of the seasonal swing kept over land.",
    "continentality_gain": "Extra seasonal swing far inland.",
    "lapse_rate_c_per_km": "Cooling with height; Earth's is about 6.5. Decides how cold mountains are.",
    "heat_transport_passes": "Strength of heat carried from the equator to the poles.",
    "max_seasonal_swing_c": "Cap on the seasonal temperature swing.",
    "seasons": "The four season names; rain solved at more points folds into them.",
    # --- climate: circulation ---
    "hadley_edge_deg": "Latitude of the subtropical highs.",
    "ferrel_edge_deg": "Latitude of the subpolar lows.",
    "itcz_shift_deg": "How far the tropical rain belt migrates each way.",
    "itcz_land_boost": "Extra migration over hot land.",
    "thermal_pressure_gain": "Strength of monsoon lows.",
    "pressure_smoothing_km": "Pressure features smaller than this are smoothed away.",
    "divergence_smoothing_km": "Divergence smaller than this is treated as noise.",
    "wind_belt_strength": "Depth of the pressure belts the trades and westerlies blow between.",
    "wind_strength": "How hard pressure drives the wind; higher carries rain further inland.",
    # --- climate: rainfall ---
    "climate_samples_per_year": "4, 8 or 12 points per orbit; 12 resolves monsoons best.",
    "orographic_gain": "Rain on windward slopes.",
    "convergence_gain": "Rain in the tropical belt and the storm tracks.",
    "convective_gain": "Rain from heat and humidity.",
    "rainout_base": "Rain needs uplift, not just time.",
    "subsidence_suppression": "How strongly sinking air suppresses rain.",
    "land_recycle": "Share of rain that transpires back into the air.",
    "eddy_mixing": "Moisture carried sideways by passing storms.",
    "eddy_length_km": "Size of those storms.",
    "storm_wander_ms": "How far storm tracks meander.",
    "global_mean_precip_mm": "The planet's water budget; Earth's is about 1000.",
    # --- climate: ocean ---
    "current_sst_gain": "Most sea-temperature change the currents can carry, in °C.",
    "sst_advect_iterations": "Sweeps of sea temperature along the currents.",
    # --- hydrology ---
    "river_convergence_min": "Raise for sparser, clearly branching rivers; 0 draws every cell over threshold.",
    "hydro_depression_epsilon_m": "Smallest relief counted as a depression.",
    "hydro_micro_depression_area_km2": "Smaller pits are filled as artefacts.",
    "hydro_micro_depression_depth_m": "Shallower pits are filled as artefacts.",
    "hydro_breach_max_depth_m": "Deepest obstruction a river may breach.",
    "hydro_breach_max_length_cells": "Longest path a breach may cut.",
    "runoff_infiltration_scale": "How much rain soaks into soil and rock.",
    "groundwater_baseflow_fraction": "Share of the water draining through the soil that feeds rivers as steady flow.",
    "groundwater_recession_per_year": "How fast aquifers drain.",
    "vegetation_interception_max": "Most rain the canopy can hold.",
    "snowmelt_factor_mm_c_day": "Melt per degree per day.",
    "glacier_melt_mm_yr": "Meltwater from inherited ice.",
    "river_min_mean_discharge_m3s": "Flow needed for a seasonal channel.",
    "river_min_peak_discharge_m3s": "Peak flow needed for a flash channel.",
    "river_perennial_min_discharge_m3s": "Low flow needed for a permanent river.",
    "river_perennial_min_fraction": "Low flow as a share of mean flow, for permanence.",
    "landscape_erosional_age_myr": "Older networks meander wider.",
    "sediment_supply_scale": "More sediment, more braided and wandering channels.",
    "bank_cohesion_scale": "How well banks resist migrating.",
    "channel_meander_scale": "Scales how much channels may curve.",
    "channel_braiding_threshold": "Sediment load needed to braid a reach.",
    "lake_evaporation_scale": "Water lost from lakes to the air.",
    "lake_closed_salinity_aridity": "Aridity above which closed lakes turn saline.",
    "river_threshold_km2": "Catchment needed to draw a river.",
    "major_river_threshold_km2": "Catchment for a major, named river drawn heavier.",
    "erosion_passes": "Rounds of river and hillslope erosion.",
    "erosion_strength": "How fast the land wears down: rivers and slopes together.",
    "fluvial_erosion_scale": "How hard rivers cut their valleys.",
    "stream_power_area_exponent": "How much more great rivers cut than streams.",
    "hillslope_diffusion_scale": "Slope creep and infill only.",
    "delta_min_drainage_km2": "Catchment a river needs before a delta forms.",
    "delta_max_slope": "Steepest final reach, in metres per metre, for a delta.",
    "delta_max_depth_m": "Deepest sea floor at a mouth that still builds a delta.",
    "delta_reach_km": "Fan length for the largest rivers.",
    "lake_min_depth_m": "Depth needed for the substantial-lake class; shallower lakes still hold water.",
    "lake_min_area_km2": "Area needed for the substantial-lake class; not a water-removal threshold.",
    # --- surface ---
    "soil_profile_depth_m": "Mature soil depth on workable ground.",
    # --- glacial history ---
    "glaciation_enabled": "Off: no glacial erosion, till, ice-carved lakes or drowned valleys.",
    "glacial_history_strength": "0 disables; above 1 a stronger ice-age legacy and deeper drowned valleys.",
    "glacial_max_cooling_c": "Ice-age cooling relative to the present.",
    "glacial_sheet_reach_km": "How far ice sheets spread from where snow persists.",
    "glacial_max_deposition_m": "Till and moraine left as the ice retreated.",
    "glacial_lake_density": "Abundance of small lake districts.",
    "glacial_fjord_depth_m": "How deep below the sea outlet glaciers cut fjords; 0 cuts none.",
    # --- resources ---
    "resource_abundance": "Scales every deposit family.",
    "resource_mountain_bias": "Favours metals in fold belts and beside converging plates; 0 keeps the usual spread.",
    "banded_iron_peak_age_myr": "When the ocean first held oxygen; younger crust has no banded iron.",
    "banded_iron_window_myr": "Width of that oxygenation window.",
    "resource_min_prospectivity": "Threshold for mapping a resource province.",
    # --- biomes ---
    "biome_smoothing_passes": "Removes single-cell biomes; rewrites the saved biome map.",
    "desert_min_area_km2": "Smaller deserts become steppe or grassland; 0 keeps every patch.",
    "treeline_base_m": "Tree line at the equator.",
    "tundra_line_c": "Warmest month below this is tundra; Earth 10 °C.",
    "ice_line_c": "Warmest month below this is ice; Earth 0 °C.",
    "boreal_line_c": "Coldest month below this is boreal forest; Earth −8 °C.",
    "tropical_line_c": "Coldest month at or above this is tropical; Earth 17 °C.",
    "desert_line_share": "Rain under this share of the dry line is desert; Earth half.",
    "grassland_line_share": "Rain under this share of the dry line is grassland, not forest.",
    "hot_desert_line_c": "Deserts averaging this or warmer are hot deserts; Earth 12 °C.",
    "mediterranean_summer_c": "Dry summers warmer than this grow Mediterranean woodland; Earth 19 °C.",
    "treeline_fall_m_per_deg": "How fast the tree line falls with latitude.",
    "tropical_wet_floor_mm": "Driest-season rain above this makes rainforest.",
    "temperate_rain_mm": "Rain above this makes temperate rainforest.",
    "savanna_max_precip_mm": "Above this rain, dry tropics become forest.",
    "dry_line_scale": "Above 1 steppe and desert spread; below 1 they shrink.",
    "forest_cover": "Above 1 woodland spreads onto drier ground; below 1 land stays open.",
    "wetland_cover": "Above 1 bogs and marshes spread; below 1 the land drains.",
    "koppen_offset_summer_mm": "Köppen aridity threshold where rain falls in summer.",
    "koppen_offset_even_mm": "Köppen aridity threshold where rain falls evenly.",
    "koppen_offset_winter_mm": "Köppen aridity threshold where rain falls in winter.",
    "shelf_sea_depth_m": "Deeper water counts as open ocean.",
    # --- the impossible layer ---
    "fantasy_enabled": "Off: a mundane planet with no places of power.",
    "n_themes": "How many of the allowed themes are picked.",
    "magic_source": "A lore premise; it moves no terrain.",
    "magic_cost": "A story premise; it shapes the writing, not the simulation.",
    "draw_leylines": "Arcane overlay, kept off the main plates.",
    # --- civilisation ---
    "civilisation": "Generated towns, only yours, or none; saved worlds change it without re-simulating terrain.",
    "realm_source": "Generated realms, or only the ones you draw, describe or found.",
    "generated_lore": "Off keeps names, capitals and borders, and writes no suggested lore.",
    "n_cradles": "Primary hearths where the first civilisations rise.",
    "n_towns": "Third-tier towns, on close-in plates only.",
    "settled_landmass_min_km2": "Every landmass this big gets a named city.",
    "irrigation_gain": "Farming along desert rivers versus rain-fed land.",
    "w_agriculture": "Settlement weights are relative and need not sum to one.",
    "w_resources": "Mining and trade; ranks below food and water.",
    "build_roads": "Off still builds the roads you draw.",
    "road_coarsen": "Grows realm borders on a coarser grid, faster.",
    "road_wall_elev_m": "Above this a road detours to a pass.",
    "build_realms": "Off keeps towns and roads but draws no borders.",
    "realm_reach_km": "Caps one realm's reach; lower gives more, smaller countries.",
    "wilderness_share": "Share of land left unclaimed.",
    "n_minor_realms": "A minimum on generated maps; exact when you traced borders.",
    "pass_min_elev_m": "Summit height before a pass earns a keep.",
    "pass_min_climb_m": "Climb before a summit counts as a pass.",
    "build_sea_lanes": "Off still lays the sea lanes you draw or import.",
    "port_max_coast_km": "A settlement this near the sea can be a port.",
    "port_share": "Share of those, the most sheltered, that become ports.",
    "continent_contact": "Whether peoples across a wide ocean meet, hear rumours, or never know.",
    # --- naming ---
    "name_apostrophe_policy": "Rare keeps each language's rules; Forbid removes apostrophes.",
    "name_family_min": "Fewest language families; the land picks the count within the range.",
    "name_family_max": "Most language families; cut-off shores get their own within this.",
    "name_allowed_families": "Empty allows every installed family.",
    "name_forbidden_families": "Removed after the allowed list is applied.",
    # --- output ---
    "hillshade_exaggeration": "Truthful relief reads flat; this exaggerates it.",
    "hillshade_azimuth_deg": "315 lights from the north-west, the cartographic convention.",
    "atlas_supersample": "Samples per output pixel, per axis.",
    "atlas_memory_guard": "Sizes each plate to fit this machine's memory.",
    "atlas_memory_headroom": "Share of free memory one plate may use.",
    "lake_display_profile": "Hides small unnamed lakes on maps only; hydrology is unchanged.",
    "atlas_village_label_density": "Share of minor settlement labels offered for placement.",
    "atlas_margin": "Legend and scale go on the paper margin, not the map.",
    "atlas_coast_hachures": "Concentric strokes offshore.",
    "atlas_shelf_stroke": "A firmer line at the shelf break.",
    "atlas_depth_contours": "Engraved depth lines in open water.",
    "atlas_sea_rhumbs": "Faint portolan web over the sea.",
    "data_map_detail_scale": "Data maps at 1–4× the grid resolution.",
    "data_map_coast_detail": "Sub-cell shoreline crinkle on data maps; 0 is off.",
    "atlas_coast_detail": "Sub-cell crinkle on atlas shorelines.",
    "atlas_lake_shore_detail": "Sub-cell irregularity on inland water.",
    "atlas_ground_softness": "Blur at biome edges, in grid cells.",
    "plate_region_km": "Height of a regional plate framed around its capital.",
    "brush_variants": "Painted stamp variants per kind.",
}

#: The longest a hover line may run.
HINT_MAX_WORDS = 15


# ---------------------------------------------------------------------------
# The assembled answer
# ---------------------------------------------------------------------------

#: Everyday words for the Advanced search, keyed by a pattern on the field's
#: name. A map-maker searches "volcano", "kingdom" or "fog"; the settings are
#: called n_hotspots, n_minor_realms and evaporation_rate, and their
#: explanations rarely use the word the author has in mind.
SEARCH_WORDS: Tuple[Tuple[str, str], ...] = (
    (r"precip|(?<![a-z])rain|wet_floor|convective|convergence|rainout|orographic|"
     r"subsidence",
     "rain rainfall wet dry drought precipitation"),
    (r"evaporation|recycle|eddy", "humidity fog mist moisture"),
    (r"(?<![a-z])wind|storm|hadley|ferrel|pressure_smoothing",
     "wind storm gale breeze weather"),
    (r"itcz|thermal_pressure", "monsoon tropics rainy season wet season"),
    (r"sst|temp|lapse|swing|continentality|thermal_damping|ice_albedo|greenhouse",
     "temperature heat cold warm climate"),
    (r"seasons|axial_tilt|obliquity|eccentricity|periapsis|precession",
     "seasons summer winter tilt"),
    (r"ice|glaci", "ice glacier frozen snow ice age"),
    (r"snowmelt|glacier_melt", "snow thaw meltwater"),
    (r"volcan|hotspot|igneous|arc_", "volcano volcanic lava eruption islands"),
    (r"plate|craton|orogeny|ridge|trench|rift|tecton|assembl",
     "tectonics plates continents drift mountains"),
    (r"relief|orogeny|summit|(?<![a-z])range_|dissection|land_break|noise_",
     "mountains peaks hills height elevation terrain"),
    (r"coast|shelf|nearshore|margin", "coast coastline shore beach shallow sea"),
    (r"ocean|abyssal|oceanic|salinity|current", "ocean sea deep water"),
    (r"tid|moon", "tide tides moon"),
    (r"river|channel|meander|braid|floodplain|bank_|delta|discharge|stream",
     "river stream water valley"),
    (r"lake|depression|breach", "lake pond basin water"),
    (r"groundwater|infiltration|seepage|aquifer|baseflow", "groundwater springs wells oasis"),
    (r"erosion|hillslope|stream_power|sediment", "erosion weathering valleys canyons"),
    (r"forest|tree|interception", "forest woods trees jungle"),
    (r"desert|dry_line|koppen", "desert arid dry climate zones"),
    (r"savanna|grass", "grassland plains savanna steppe prairie"),
    (r"wetland", "marsh swamp bog fen wetland"),
    (r"tundra|boreal|tropical_line|ice_line|_line_share|hot_desert|mediterranean",
     "biome biomes tundra taiga tropics climate zones lines"),
    (r"reef", "coral reef atoll"),
    (r"soil", "soil farmland fertile"),
    (r"resource|(?<![a-z])ore|banded_iron", "ore mining metal gold iron minerals"),
    (r"theme|fantasy|magic|power_radius|leyline", "magic fantasy arcane places of power"),
    (r"cradle|secondary|town|settle|civilisation|irrigation|^w_",
     "people cities towns villages settlements population"),
    (r"realm|wilderness|contact", "kingdom kingdoms nation empire country borders realms"),
    (r"road|pass_", "roads paths routes travel passes"),
    (r"(?<![a-z])port|sea_lane", "ports harbours ships sailing trade"),
    (r"continent|craton|land_fraction|crust|microcontinent|assembl",
     "continents land landmass islands size shape"),
    (r"basin", "basin lowland inland sea"),
    (r"seed", "seed random reroll"),
    (r"name|syllable|apostrophe|famil", "names language languages naming words"),
    (r"radius_km$|gravity", "size planet world gravity"),
    (r"day_length|rotation|illumination|substellar", "day night spin rotation sun"),
    (r"star|solar|irradiance|luminosity|orbital_distance|year_length", "sun star light year orbit"),
    (r"exomoon|host_", "moon gas giant host planet"),
    (r"ring_|rings_", "rings ring saturn shadow"),
    (r"runaway_greenhouse", "venus boil seas steam runaway greenhouse hot"),
    (r"star_system|companion_|binary_", "binary two suns second star double twin"),
    (r"atlas|plate_width|plate_max|palette|hillshade|graticule|label|draw_titles|brush",
     "map style look illustrated atlas print labels"),
    (r"terrain_", "import heightmap picture drawn map"),
)
_SEARCH_WORDS = tuple((re.compile(pattern), words.split())
                      for pattern, words in SEARCH_WORDS)


def search_words(field: str) -> List[str]:
    """Everyday words an author may search for to find ``field``.

    Two sources: the words the description reader turns into this setting
    (world/brief.py THESIS_SETTING_CUES, so "fog" finds the evaporation rate
    because "fog" in a description suggests it), and SEARCH_WORDS above.
    """
    from .brief import THESIS_SETTING_CUES, _readable
    words: List[str] = []
    for pattern, values, _label in THESIS_SETTING_CUES:
        if field in values:
            words.extend(_readable(pattern))
    for pattern, extra in _SEARCH_WORDS:
        if pattern.search(field):
            words.extend(extra)
    return list(dict.fromkeys(words))


def help_for(field: str, note: str = "",
             values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Everything the settings sheet can honestly say about one field."""
    authored = DEFINITIONS.get(field)
    definition = authored or (note or "").strip()
    systems = systems_for(field)
    return {
        "field": field,
        "definition": definition,
        "definition_source": "authored" if authored else ("note" if definition else "none"),
        "hint": HINTS.get(field, ""),
        "keywords": search_words(field),
        "affects": [
            {"id": s, "name": _SYSTEM_BY_ID[s]["name"],
             "kind": _SYSTEM_BY_ID[s]["kind"],
             "detail": _SYSTEM_BY_ID[s]["detail"]}
            for s in systems
        ],
        "does_not_affect": [
            {"id": s, "name": _SYSTEM_BY_ID[s]["name"]}
            for s in does_not_affect(field)
        ],
        "cost": cost_for(field),
        "warnings": warnings_for(field, values),
        "range": list(LIMITS[field]) if field in LIMITS else None,
        "related": related_for(field),
    }


#: The Advanced sheet by question. The groups follow the simulation's
#: stages (tectonics, circulation, hydrology), which is how the code is laid
#: out and not how an author thinks: "how wet is it?" spans the rainfall,
#: circulation, rules and biome groups. Each question names the settings
#: that answer it, a few from each stage, and the sheet can show just those.
QUESTIONS: Tuple[Dict[str, Any], ...] = (
    {"id": "wet", "question": "How wet or dry is it?",
     "fields": ("global_mean_precip_mm", "evaporation_rate", "orographic_gain",
                "subsidence_suppression", "land_recycle", "itcz_shift_deg",
                "thermal_pressure_gain", "dry_line_scale", "desert_min_area_km2",
                "savanna_max_precip_mm", "wetland_cover", "forest_cover",
                "desert_line_share", "grassland_line_share")},
    {"id": "warm", "question": "How warm or cold is it?",
     "fields": ("equator_sst_c", "polar_sst_c", "atmospheric_greenhouse_c",
                "star_luminosity_solar", "orbital_distance_au",
                "target_ice_fraction", "ice_albedo_cooling_c",
                "lapse_rate_c_per_km", "glacial_history_strength",
                "tundra_line_c", "tropical_line_c")},
    {"id": "seasons", "question": "How strong are the seasons?",
     "fields": ("axial_tilt_deg", "season_strength", "season_hold",
                "orbital_eccentricity", "year_length_days",
                "seasons", "max_seasonal_swing_c", "continentality_gain")},
    {"id": "relief", "question": "How high and rugged is the land?",
     "fields": ("relief_scale", "max_orogeny_m", "volcanism", "n_plates",
                "range_relief_share", "dissection_m", "erosion_strength",
                "land_relief", "n_hotspots")},
    {"id": "land", "question": "How much land, and what shape?",
     "fields": ("target_land_fraction", "continental_crust_fraction",
                "continent_target", "continent_size_grading", "n_cratons",
                "n_microcontinents", "island_limit", "coast_raggedness",
                "continent_zones", "n_interior_basins")},
    {"id": "coasts", "question": "What are the coasts and seas like?",
     "fields": ("coast_raggedness", "coastal_erosion", "coastal_deposition",
                "shelf_outer_km", "shelf_sea_depth_m", "reef_max_depth_m",
                "moon_mass_lunar", "tidal_amplification", "ocean_salinity_ppt",
                "glacial_fjord_depth_m")},
    {"id": "water", "question": "How many rivers and lakes?",
     "fields": ("river_threshold_km2", "major_river_threshold_km2",
                "lake_min_area_km2", "glacial_lake_density",
                "delta_min_drainage_km2", "channel_meander_scale",
                "floodplain_development", "groundwater_baseflow_fraction")},
    {"id": "people", "question": "Where do people live, and how many?",
     "fields": ("civilisation", "n_cradles", "n_secondary", "n_towns",
                "n_minor_realms", "realm_reach_km", "wilderness_share",
                "build_roads", "port_share", "irrigation_gain")},
    {"id": "names", "question": "What do the names sound like?",
     "fields": ("name_max_syllables", "name_apostrophe_policy",
                "name_family_min", "name_family_max", "name_family_relation",
                "name_allowed_families", "name_forbidden_families")},
    {"id": "magic", "question": "How much magic is there?",
     "fields": ("fantasy_enabled", "n_themes", "theme_volcanic", "theme_blight",
                "theme_fey", "theme_ocean", "theme_frost", "theme_fungal",
                "magic_source", "magic_cost", "power_radius_km", "draw_leylines")},
    {"id": "sky", "question": "What are the planet and its sky like?",
     "fields": ("radius_km", "gravity", "day_length_hours", "rotation_direction",
                "illumination_mode", "star_luminosity_solar", "moon_mass_lunar",
                "exomoon_enabled", "surface_pressure_bar")},
    {"id": "look", "question": "How do the maps look?",
     "fields": ("palette", "atlas_label_profile", "atlas_margin",
                "hillshade_exaggeration", "draw_graticule", "atlas_coast_hachures",
                "atlas_depth_contours", "draw_titles")},
)


def _said(text: Any) -> Any:
    """The sheet's English as a message the client says in the reader's
    language (world/ui_text.py): the same string, remembering its key."""
    if isinstance(text, str) and text.strip() and not isinstance(text, Text):
        return Text(text)
    return text


def _worded(unit: Any) -> bool:
    """Whether a unit's label is words (days, solar masses) rather than a
    symbol every language writes the same (km, °C, AU, bar, ppt)."""
    return isinstance(unit, str) and unit not in ("bar", "ppt") and bool(re.search(r"[a-z]{3,}", unit))


def _said_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """One field's help with every sentence the sheet shows as a message:
    its name, hover line, definition, unit, cost, warnings, the systems it
    reaches and why it works with others. Ids, keywords and numbers stay."""
    for name in ("label", "hint", "definition"):
        record[name] = _said(record.get(name))
    record["affects"] = [dict(row, name=_said(row["name"]), detail=_said(row["detail"]))
                         for row in record.get("affects", [])]
    record["does_not_affect"] = [dict(row, name=_said(row["name"]))
                                 for row in record.get("does_not_affect", [])]
    cost = record.get("cost")
    if isinstance(cost, Mapping):
        record["cost"] = dict(cost, label=_said(cost.get("label")), detail=_said(cost.get("detail")))
    unit = record.get("unit")
    if isinstance(unit, Mapping) and _worded(unit.get("label")):
        record["unit"] = dict(unit, label=_said(unit.get("label")))
    record["warnings"] = [dict(row, text=_said(row["text"])) for row in record.get("warnings", [])]
    record["related"] = [dict(row, reason=_said(row["reason"])) for row in record.get("related", [])]
    return record


def describe(preset_config: Optional[PlanetConfig] = None,
             values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Help for every setting the studio exposes, grouped as the sheet is.

    ``preset_config`` is the configuration the chosen preset resolves to, and
    ``values`` is what the author currently has in the sheet. Both are optional:
    without them the answer is still complete, it simply cannot say which
    values came from where.
    """
    cfg = preset_config or CONFIG
    contracts = option_contract_index(cfg)
    groups = []
    for group in config_schema(cfg):
        entries = []
        for field in group["fields"]:
            name = field["name"]
            record = help_for(name, note=field.get("note", ""), values=values)
            record["provenance"] = provenance(
                name, field["value"],
                None if values is None else values.get(name))
            record.update(contracts[name])
            entries.append(_said_record(record))
        groups.append({"id": group["id"], "name": _said(group["name"]),
                       "fields": entries})
    return {
        "schema_version": SCHEMA_VERSION,
        "groups": groups,
        "systems": [dict(s, name=_said(s["name"]), detail=_said(s["detail"])) for s in SYSTEMS],
        "costs": [dict(COSTS[k], label=_said(COSTS[k]["label"]), detail=_said(COSTS[k]["detail"]))
                  for k in ("deep", "late", "presentation", "tooling", "none")],
        "inert": list(inert_fields()),
        "questions": [{"id": row["id"], "question": _said(row["question"]),
                       "fields": list(row["fields"])} for row in QUESTIONS],
        "note": Text("Which systems a setting reaches is measured by reading the "
                     "source of every pipeline module, not written down by hand, "
                     "so it cannot drift away from the code."),
    }


# ---------------------------------------------------------------------------
# Governed option contracts
# ---------------------------------------------------------------------------
# These records extend the schema and measured help above. They deliberately
# derive consumers and affected stages from ``measure_reads``/``systems_for``;
# writing those relationships down a second time would make drift possible.

SYSTEM_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "tectonics": ("plate fields", "crust fields", "elevation foundation"),
    "terrain_import": ("imported elevation foundation",),
    "seam": ("coordinate frame", "all georeferenced outputs"),
    "orbit": ("orbital forcing", "seasonal insolation"),
    "climate": ("temperature", "wind", "rainfall", "ocean climate"),
    "tides": ("tidal range", "tidal provenance"),
    "glaciation": ("ice history", "glacial erosion", "glacial deposits"),
    "hydrology": ("rivers", "lakes", "discharge", "eroded elevation"),
    "hydrography": ("shelf seas", "estuaries", "coastal water"),
    "biomes": ("biome fields", "canopy", "reefs"),
    "surface": ("bedrock", "soil", "fertility"),
    "resources": ("resource provinces", "prospectivity"),
    "domestication": ("wild crops", "farming suitability"),
    "civilization": ("settlement suitability", "hearths", "cities"),
    "fantasy": ("places of power", "leylines"),
    "settlement": ("roads", "realms", "ports", "sea lanes"),
    "physiography": ("natural regions",),
    "aquifers": ("aquifer bodies", "recharge"),
    "names": ("canonical names", "language families"),
    "render": ("data maps", "map legends", "dynamic map fields"),
    "atlas": ("illustrated atlas plates", "atlas labels"),
    "lore": ("Compendium", "handbooks", "lore exports"),
    "preview": ("candidate previews",),
    "health": ("simulation health report",),
    "climate_lab": ("Climate Lab comparison", "weather year loop"),
    "erosion_lab": ("Erosion Lab preview",),
    "coast_lab": ("Coast Lab depth view", "Coast Lab try"),
    "render_studio": ("Render Studio export",),
    "zoom": ("close-up", "regional re-simulation"),
    "nation_brief": ("realm roster checks",),
    "projection": ("coordinate and distance calculations",),
    "generation_preflight": ("time estimate", "memory estimate", "disk estimate"),
}

UNIT_DEFINITIONS: Dict[str, Dict[str, str]] = {
    "boolean": {"id": "boolean", "label": "on/off"},
    "choice": {"id": "choice", "label": "choice"},
    "text": {"id": "text", "label": "text"},
    "count": {"id": "count", "label": "count"},
    "ratio": {"id": "ratio", "label": "ratio"},
    "dimensionless": {"id": "dimensionless", "label": "dimensionless"},
    "degree": {"id": "degree", "label": "°"},
    "degree_per_myr": {"id": "degree_per_myr", "label": "°/Myr"},
    "kilometre": {"id": "kilometre", "label": "km"},
    "metre": {"id": "metre", "label": "m"},
    "square_kilometre": {"id": "square_kilometre", "label": "km²"},
    "celsius": {"id": "celsius", "label": "°C"},
    "day": {"id": "day", "label": "days"},
    "hour": {"id": "hour", "label": "hours"},
    "million_year": {"id": "million_year", "label": "Myr"},
    "bar": {"id": "bar", "label": "bar"},
    "ppt": {"id": "ppt", "label": "ppt"},
    "watt_per_m2": {"id": "watt_per_m2", "label": "W/m²"},
    "local_year": {"id": "local_year", "label": "local years"},
    "solar_mass": {"id": "solar_mass", "label": "solar masses"},
    "solar_luminosity": {"id": "solar_luminosity", "label": "solar luminosities"},
    "lunar_mass": {"id": "lunar_mass", "label": "lunar masses"},
    "astronomical_unit": {"id": "astronomical_unit", "label": "AU"},
    "metre_per_second": {"id": "metre_per_second", "label": "m/s"},
    "metre_per_second_squared": {"id": "metre_per_second_squared", "label": "m/s²"},
    "cubic_metre_per_second": {"id": "cubic_metre_per_second", "label": "m³/s"},
    "millimetre": {"id": "millimetre", "label": "mm"},
    "millimetre_per_year": {"id": "millimetre_per_year", "label": "mm/year"},
    "millimetre_per_c_day": {"id": "millimetre_per_c_day", "label": "mm/°C/day"},
    "metre_per_km": {"id": "metre_per_km", "label": "m/km"},
    "metre_per_degree": {"id": "metre_per_degree", "label": "m/°"},
    "pixel": {"id": "pixel", "label": "px"},
    "cell": {"id": "cell", "label": "cells"},
    "version": {"id": "version", "label": "version"},
    "sample_per_year": {"id": "sample_per_year", "label": "samples/year"},
    "sample_per_pixel": {"id": "sample_per_pixel", "label": "samples/px"},
    "per_year": {"id": "per_year", "label": "1/year"},
    "celsius_per_km": {"id": "celsius_per_km", "label": "°C/km"},
    "syllable": {"id": "syllable", "label": "syllables"},
    "family": {"id": "family", "label": "families"},
}

UNIT_OVERRIDES: Dict[str, str] = {
    "gravity": "metre_per_second_squared",
    "stellar_irradiance_wm2": "watt_per_m2",
    # The wobble's settings count the world's own years, as its calendar does.
    "precession_period_years": "local_year",
    "precession_year": "local_year",
    "apsidal_precession_period_years": "local_year",
    "obliquity_cycle_period_years": "local_year",
    "star_luminosity_solar": "solar_luminosity",
    "star_mass_solar": "solar_mass",
    "orbital_distance_au": "astronomical_unit",
    "moon_mass_lunar": "lunar_mass",
    "plate_speed_min": "degree_per_myr",
    "plate_speed_max": "degree_per_myr",
    "max_wind_ms": "metre_per_second",
    "storm_wander_ms": "metre_per_second",
    "river_min_mean_discharge_m3s": "cubic_metre_per_second",
    "river_min_peak_discharge_m3s": "cubic_metre_per_second",
    "river_perennial_min_discharge_m3s": "cubic_metre_per_second",
    "snowmelt_factor_mm_c_day": "millimetre_per_c_day",
    "lapse_rate_c_per_km": "celsius_per_km",
    "hotspot_chain_length": "count",
    "climate_samples_per_year": "sample_per_year",
    "hydro_breach_max_length_cells": "cell",
    "groundwater_recession_per_year": "per_year",
    "name_max_syllables": "syllable",
    "name_family_min": "family",
    "name_family_max": "family",
    "atlas_supersample": "sample_per_pixel",
    "plate_width_world": "pixel",
    "plate_width_continent": "pixel",
    "plate_width_region": "pixel",
    "plate_max_dimension": "pixel",
    "atlas_coast_hachures": "count",
    "plate_max_continents": "count",
    "plate_max_regions": "count",
}

UNIT_SUFFIXES: Tuple[Tuple[str, str], ...] = (
    ("_mm_yr", "millimetre_per_year"),
    ("_m_per_km", "metre_per_km"),
    ("_m_per_deg", "metre_per_degree"),
    ("_km2", "square_kilometre"),
    ("_myr", "million_year"),
    ("_hours", "hour"),
    ("_days", "day"),
    ("_deg", "degree"),
    ("_km", "kilometre"),
    ("_ppt", "ppt"),
    ("_bar", "bar"),
    ("_mm", "millimetre"),
    ("_px", "pixel"),
    ("_c", "celsius"),
    ("_m", "metre"),
)

LABEL_UNIT_SUFFIXES = {
    "solar_mass": "_solar",
    "solar_luminosity": "_solar",
    "lunar_mass": "_lunar",
    "astronomical_unit": "_au",
    "metre_per_second": "_ms",
    "cubic_metre_per_second": "_m3s",
    "millimetre_per_c_day": "_mm_c_day",
    "celsius_per_km": "_c_per_km",
    "sample_per_year": "_per_year",
    "per_year": "_per_year",
    "cell": "_cells",
}

ACRONYMS = {
    "sst": "SST", "itcz": "ITCZ", "au": "AU", "npz": "NPZ",
    "json": "JSON", "koppen": "Köppen", "dpr": "DPR",
}

LABEL_WORDS = {
    "elev": "elevation", "precip": "precipitation", "temp": "temperature",
    "hydro": "hydrology", "advect": "advection", "coast": "coastal",
}

LABEL_OVERRIDES = {
    "story_seed": "Story seed",
    # The rings and the second star, by the Star & orbit panel's own names
    # (web/celestial-settings.js) where they read alone.
    "runaway_greenhouse": "Let the seas boil away (runaway greenhouse)",
    "runaway_greenhouse_stage": "How far it has gone",
    "rings_enabled": "Planetary rings",
    "ring_inner_radii": "Ring inner edge",
    "ring_outer_radii": "Ring outer edge",
    "ring_optical_depth": "Ring thickness to light",
    "ring_tilt_deg": "Ring tilt",
    "ring_colour": "Ring colour",
    "star_system": "Star system",
    "companion_mass_solar": "Second star mass",
    "companion_luminosity_solar": "Second star luminosity",
    "binary_separation_au": "Distance between the two stars",
    "companion_distance_au": "Companion distance",
    "companion_longitude_deg": "Companion position along the ecliptic",
    # A tester looked for "global temperature" and found only a greenhouse.
    "atmospheric_greenhouse_c": "Global temperature (greenhouse)",
    "season_strength": "Season strength",
    "season_hold": "Part of the year kept",
    "rotation_direction": "Spin direction",
    "spin_orbit_resonance": "Spin–orbit lock",
    "stellar_irradiance_wm2": "Solar constant",
    "longitude_of_periapsis_deg": "Longitude of perihelion",
    "precession_period_years": "Wobble period",
    "precession_year": "Year of the wobble",
    "apsidal_precession_period_years": "Orbit turn period",
    "obliquity_cycle_amplitude_deg": "Tilt swing",
    "obliquity_cycle_period_years": "Tilt swing period",
    "chaotic_obliquity": "Chaotic tilt in Deep Time, as Mars",
    "world_shape": "World shape",
    "disc_rim_deg": "Disc's climate span",
    "flat_outline": "Flat world's outline",
    "flat_width_km": "Flat world's width",
    "flat_height_km": "Flat world's height",
    "flat_edge": "Flat world's edge",
    "flat_mask_path": "Flat world's outline picture",
    "flat_sun": "Flat world's sun",
    "flat_sun_height_km": "Flat world's sun height",
    "flat_sun_reach": "Flat world's sunlight reach",
    "flat_season_swing": "Flat world's season swing",
    "flat_wind_turn_deg": "Flat world's wind turn",
    "flat_spin_gradient": "Flat world's spin gradient",
    "disc_warm_ring_deg": "Disc's warmest ring",
    "disc_climate_scale": "Disc's climate ring spacing",
    "disc_cold_ring_deg": "Disc's cold ring",
    "disc_faces": "Disc's faces",
    "disc_face_light": "Two-sided disc's light",
    "disc_flip_lean_deg": "Coin-flip lean",
    "terrain_relief_placement": "Borrowed relief placement",
    "terrain_land_heights": "Land heights from the picture",
    "terrain_sea_floor": "Sea floor from the picture",
    "terrain_height_range": "Heightmap height range",
    "terrain_height_low_m": "Height of black",
    "terrain_height_high_m": "Height of white",
    "terrain_guide_strength": "How closely to follow a guide",
    "terrain_ground": "Imported ground",
    "land_relief": "Land relief",
    "terrain_range_height_m": "Painted range height",
    "terrain_class_steer": "Climate follows painted classes",
    "name_family_min": "Minimum language families",
    "name_family_max": "Maximum language families",
    "name_family_relation": "Language-family relationship",
    "continent_contact": "Contact between continents",
    "continent_zone_gap_km": "Sea between zones",
    "name_allowed_families": "Allowed language families",
    "name_forbidden_families": "Forbidden language families",
    "n_secondary": "Number of secondary hearths",
    "civilisation": "Towns and settlements",
    "realm_source": "Realms",
    "build_realms": "Generate realm borders",
    "drawn_roads": "Build the roads you draw",
    "drawn_sea_lanes": "Lay the sea lanes you draw",
    "generated_lore": "Generated lore",
    "forest_cover": "Forest cover",
    "wind_belt_strength": "Wind belt strength",
    "wind_strength": "Wind strength",
    "erosion_strength": "Erosion rate",
    "fluvial_erosion_scale": "River cutting",
    "stream_power_area_exponent": "Big-river cutting",
    "hillslope_diffusion_scale": "Slope wear",
    "dry_line_scale": "Dry country line",
    "tropical_wet_floor_mm": "Rainforest line",
    "savanna_max_precip_mm": "Savanna line",
    "temperate_rain_mm": "Temperate rainforest line",
    "treeline_base_m": "Tree line at the equator",
    "tundra_line_c": "Tundra line",
    "ice_line_c": "Ice line",
    "boreal_line_c": "Boreal forest line",
    "tropical_line_c": "Tropical line",
    "desert_line_share": "Desert line",
    "grassland_line_share": "Forest and grassland line",
    "hot_desert_line_c": "Hot desert line",
    "mediterranean_summer_c": "Mediterranean summer",
    "wetland_cover": "Wetland cover",
    "realm_reach_km": "How far a capital rules",
    "terrain_sea_level_auto": "Read the water line from the map",
    "global_mean_precip_mm": "Global mean precipitation",
    "plate_width_world": "World plate width",
    "plate_width_continent": "Continent plate width",
    "plate_width_region": "Region plate width",
    "plate_max_dimension": "Maximum plate dimension",
    "plate_max_continents": "Maximum continent plates",
    "plate_max_regions": "Maximum region plates",
}

DEFAULT_RATIONALES: Dict[str, str] = {
    "radius_km": "A slightly smaller-than-Earth baseline keeps distances "
                 "familiar while leaving CartoVox worlds distinct from Earth.",
    "gravity": "Near-Earth gravity keeps the equilibrium tide baseline near "
               "the range used to calibrate the coastal tide model.",
    "axial_tilt_deg": "A near-Earth tilt produces recognizable seasons without "
                      "making the balanced baseline an extreme-season world.",
    "day_length_hours": "A 26-hour day keeps Coriolis circulation Earth-like "
                        "while remaining visibly non-Earth.",
    "rotation_direction": "Prograde is the spin every world was built with, "
                          "and the one the wind-belt names and calibration "
                          "assume.",
    "stellar_irradiance_wm2": "Earth's measured solar constant: the climate is "
                              "calibrated so Earth's own numbers build "
                              "Earth's own weather.",
    "target_land_fraction": "Thirty percent land leaves room for several "
                            "continents, ocean circulation, and meaningful sea travel.",
    "n_plates": "Fifteen plates give planetary-scale boundaries without "
                "turning the map into a dense mosaic.",
    "n_cratons": "Twelve continental nuclei give the continent solver enough "
                 "structural variety for the balanced preset.",
    "climate_samples_per_year": "The default seasonal sampling balances "
                                "moving-rainfall fidelity against the climate "
                                "phase's measured cost.",
    "atlas_supersample": "The default balances line quality against the atlas "
                         "renderer's quadratic memory growth.",
    "data_map_detail_scale": "The default preserves native simulated detail; "
                             "higher drawing density remains an explicit render choice.",
    "atlas_label_profile": "Balanced lettering keeps major geography readable "
                           "without turning every plate into a reference chart.",
    "lake_display_profile": "Balanced display hides only minor unnamed water "
                            "on general maps while preserving every solved lake in data.",
    "coastal_erosion": "0.6 makes coasts more varied, not smoother: on the "
                       "four reference worlds shores grow 2 to 4% longer, "
                       "with more bays and islets, for under 1% of the land.",
    "coastal_deposition": "1 lines 8 to 11% of the reference worlds' shores "
                          "with barrier coast, about 25,000 to 38,000 km, the "
                          "order of Earth's 21,000 km of barrier islands, and "
                          "builds six large barrier and lagoon systems on each "
                          "for about 0.01% more land.",
}

FIELD_INTRODUCED_VERSION: Dict[str, int] = {
    "biome_model_version": 2,
    "climate_samples_per_year": 2,
    "n_igneous_provinces": 2,
    "igneous_province_km": 2,
    "igneous_province_height_m": 2,
    "banded_iron_peak_age_myr": 2,
    "banded_iron_window_myr": 2,
    "tectonic_intent_path": 3,
    "data_map_detail_scale": 4,
    "data_map_coast_detail": 4,
    "use_domestication_hearths": 5,
    "extensions_enabled": 6,
    "biome_vocabulary": 7,
    "atlas_label_profile": 10,
    "lake_display_profile": 11,
    "name_family_min": 12,
    "name_family_max": 12,
    "name_family_relation": 12,
    "name_allowed_families": 12,
    "name_forbidden_families": 12,
    "coast_raggedness": 17,
    "coast_margin_typing": 17,
    "coastal_erosion": 27,
    "civilisation": 18,
    "realm_source": 24,
    "drawn_roads": 25,
    "drawn_sea_lanes": 26,
    "generated_lore": 21,
    "forest_cover": 21,
    "wetland_cover": 23,
    "land_relief": 19,
    "terrain_land_heights": 19,
    "terrain_sea_floor": 19,
    "terrain_ground": 22,
    "rotation_direction": 21,
    "continent_zone_gap_km": 31,
    "continent_contact": 31,
    "terrain_guide_strength": 32,
    "glacial_sea_level_drop_m": 33,
    "ice_sheet_hold_c": 33,
    "glacial_fjord_depth_m": 34,
    "coastal_deposition": 35,
    "exomoon_enabled": 36,
    "host_mass_jupiter": 36,
    "host_radius_jupiter": 36,
    "host_internal_temperature_k": 36,
    "host_obliquity_deg": 36,
    "exomoon_distance_km": 36,
    "exomoon_inclination_deg": 36,
    "exomoon_eccentricity": 36,
    "exomoon_sub_host_lon_deg": 40,
    "world_shape": 38,
    "disc_rim_deg": 38,
    "wind_belt_strength": 39,
    "wind_strength": 39,
    "stream_power_area_exponent": 39,
    "dry_line_scale": 39,
    "disc_warm_ring_deg": 41,
    "disc_climate_scale": 41,
    "disc_cold_ring_deg": 47,
    "disc_faces": 53,
    "disc_face_light": 53,
    "disc_flip_lean_deg": 53,
    "flat_outline": 49,
    "flat_width_km": 49,
    "flat_height_km": 49,
    "flat_edge": 49,
    "flat_mask_path": 49,
    "flat_sun": 49,
    "flat_sun_height_km": 49,
    "flat_sun_reach": 49,
    "flat_season_swing": 49,
    "flat_wind_turn_deg": 49,
    "flat_spin_gradient": 49,
    "terrain_height_range": 42,
    "terrain_height_low_m": 42,
    "terrain_height_high_m": 42,
    "stellar_irradiance_wm2": 46,
    "longitude_of_periapsis_deg": 46,
    "tundra_line_c": 48,
    "ice_line_c": 48,
    "boreal_line_c": 48,
    "tropical_line_c": 48,
    "desert_line_share": 48,
    "grassland_line_share": 48,
    "hot_desert_line_c": 48,
    "mediterranean_summer_c": 48,
    "runaway_greenhouse": 52,
    "runaway_greenhouse_stage": 52,
    "rings_enabled": 51,
    "ring_inner_radii": 51,
    "ring_outer_radii": 51,
    "ring_tilt_deg": 51,
    "ring_optical_depth": 51,
    "ring_colour": 51,
    "star_system": 51,
    "companion_mass_solar": 51,
    "companion_luminosity_solar": 51,
    "binary_separation_au": 51,
    "companion_distance_au": 51,
    "companion_longitude_deg": 51,
}

_POOL_SOLVER_RETIRED = ("Read only by the pre-graph lake and salt-pan solver, "
                        "retired with hydrology models 1 and 2; the lake-node "
                        "solver decides salt pans from each basin's water balance.")

RETIRED_FIELD_MIGRATIONS: Dict[str, Dict[str, Any]] = {
    "hydrology_model_version": {
        "status": "retired", "retired_in": 20, "replacement": None,
        "reason": "Before 1.0 there is one hydrology model (the lake-node, "
                  "channel-tree model 3), so a version records nothing.",
    },
    **{field: {"status": "retired", "retired_in": 20, "replacement": None,
               "reason": _POOL_SOLVER_RETIRED}
       for field in ("lake_shore_depth_m", "lake_min_drainage_km2",
                     "saltpan_min_depth_m", "saltpan_min_drainage_km2",
                     "saltpan_evaporative_threshold")},
    "lake_seasonal_storage_years": {
        "status": "retired", "retired_in": 9, "replacement": None,
        "reason": "The solved lake model already spans the field's entire effective range.",
    },
    "atlas_river_meander": {
        "status": "retired", "retired_in": 9,
        "replacement": "channel_meander_scale",
        "reason": "Solved reach geometry replaced the decorative atlas-only sine.",
    },
    "solar_constant": {
        "status": "retired", "retired_in": 46,
        "replacement": "stellar_irradiance_wm2",
        "reason": "Renamed onto Earth's scale: Earth's measured 1361 W/m2 now "
                  "builds the climate the old default 1395 did, so an old "
                  "value is not read on the new scale.",
    },
    "periapsis_phase_deg": {
        "status": "retired", "retired_in": 46,
        "replacement": "longitude_of_periapsis_deg",
        "reason": "Renamed onto the astronomers' scale, the longitude of "
                  "perihelion from the northern spring equinox (Earth 102.9; "
                  "the old phase 0 is 90), so an old value is not misread.",
    },
}

_LEGACY_FANTASY_FIELDS = {
    "ash_radius_km", "blight_radius_km", "feywood_radius_km",
    "fire_radius_km", "frost_radius_km", "fungal_radius_km",
    "glass_radius_km", "maelstrom_radius_km", "n_ashlands",
    "n_blightlands", "n_feywoods", "n_firelands", "n_frostbound",
    "n_fungal_forests", "n_glasswastes", "n_maelstroms", "n_skylands",
    "n_sunken", "skyland_radius_km", "sunken_radius_km",
}

# These fields stay in PlanetConfig so an old world_config.json remains
# loadable. The current runtime does not read them, and the Studio must not
# imply otherwise by exposing them. The metadata is tied to the current config
# schema version rather than inventing a historical removal version that old
# files did not record.
COMPATIBILITY_FIELD_MIGRATIONS: Dict[str, Dict[str, Any]] = {
    field: {
        "status": "compatibility",
        "readable_through": CONFIG_SCHEMA_VERSION,
        "studio_visibility": "hidden",
        "replacement": "theme weights and n_themes",
        "reason": "Legacy discrete fantasy-region control; current worlds "
                  "derive places of power from the theme model.",
    }
    for field in sorted(_LEGACY_FANTASY_FIELDS)
}
COMPATIBILITY_FIELD_MIGRATIONS.update({
    "atlas_crop_to_land": {
        "status": "compatibility", "readable_through": CONFIG_SCHEMA_VERSION,
        "studio_visibility": "hidden", "replacement": "automatic plate framing",
        "reason": "Current atlas plates choose framing from their plate specification.",
    },
    "globe_size": {
        "status": "compatibility", "readable_through": CONFIG_SCHEMA_VERSION,
        "studio_visibility": "hidden", "replacement": "responsive globe viewport",
        "reason": "The Studio now sizes the globe from its viewport.",
    },
    "rift_reach_km": {
        "status": "compatibility", "readable_through": CONFIG_SCHEMA_VERSION,
        "studio_visibility": "hidden", "replacement": "rift segment controls",
        "reason": "The segmented rift solver supersedes one global reach radius.",
    },
    "subduction_reach_km": {
        "status": "compatibility", "readable_through": CONFIG_SCHEMA_VERSION,
        "studio_visibility": "hidden", "replacement": "trench and arc reach controls",
        "reason": "Trench and volcanic-arc reach are now governed separately.",
    },
})
COMPATIBILITY_ONLY_FIELDS = frozenset(COMPATIBILITY_FIELD_MIGRATIONS)


def unit_for(field: str, value: Any) -> Dict[str, str]:
    """Return one explicit unit, including dimensionless and non-numeric types."""
    if isinstance(value, bool):
        key = "boolean"
    elif field in SETTING_CHOICES:
        key = "choice"
    elif isinstance(value, tuple) or isinstance(value, str):
        key = "text"
    elif field in UNIT_OVERRIDES:
        key = UNIT_OVERRIDES[field]
    elif field.startswith("n_") or field.endswith((
            "_count", "_passes", "_iterations", "_octaves", "_variants")):
        key = "count"
    elif field.endswith(("_fraction", "_share", "_chance", "_probability")):
        key = "ratio"
    else:
        key = next((unit for suffix, unit in UNIT_SUFFIXES
                    if field.endswith(suffix)), "dimensionless")
    return dict(UNIT_DEFINITIONS[key])


def option_label(field: str, unit: Mapping[str, str]) -> str:
    """Human label kept separate from the stable machine id."""
    if field in LABEL_OVERRIDES:
        return LABEL_OVERRIDES[field]
    stem = field
    if unit.get("id") not in ("dimensionless", "count", "boolean", "choice", "text"):
        explicit_suffix = LABEL_UNIT_SUFFIXES.get(unit.get("id"))
        if explicit_suffix and stem.endswith(explicit_suffix):
            stem = stem[:-len(explicit_suffix)]
        for suffix, _unit in UNIT_SUFFIXES:
            if stem.endswith(suffix):
                stem = stem[:-len(suffix)]
                break
    leading_count = stem.startswith("n_")
    leading_weight = stem.startswith("w_")
    if leading_count or leading_weight:
        stem = stem[2:]
    trailing_qualifier = None
    if stem.endswith("_min") or stem.endswith("_max"):
        stem, trailing_qualifier = stem.rsplit("_", 1)
    words = []
    for token in stem.split("_"):
        if token in ACRONYMS:
            words.append(ACRONYMS[token])
        elif token == "min":
            words.append("minimum")
        elif token == "max":
            words.append("maximum")
        else:
            words.append(LABEL_WORDS.get(token, token))
    if trailing_qualifier:
        words.insert(0, "minimum" if trailing_qualifier == "min" else "maximum")
    if leading_count:
        words.insert(0, "number of")
    if leading_weight:
        words.append("weight")
    label = " ".join(words)
    return label[:1].upper() + label[1:]


def step_for(value: Any, unit: Mapping[str, str]) -> Any:
    if isinstance(value, bool) or isinstance(value, (str, tuple)):
        return None
    if isinstance(value, int):
        return 1
    if unit.get("id") == "ratio":
        return 0.01
    if unit.get("id") in ("degree", "celsius"):
        return 0.1
    return "any"


def classification_for(field: str) -> str:
    if field in COMPATIBILITY_ONLY_FIELDS:
        return "compatibility"
    systems = systems_for(field)
    records = [_SYSTEM_BY_ID[item] for item in systems]
    build_records = [item for item in records if item["stage"] is not None]
    if not build_records:
        return "author-state"
    if all(item["kind"] == "presentation" for item in build_records):
        return "render-only"
    return "simulation"


def _resource_effect(field: str, classification: str,
                     cost: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    measured = EXPENSIVE.get(field)
    time_class = "none" if classification == "author-state" else cost["id"]
    time_detail = measured or (
        "No separately measured multiplier; work follows the declared invalidation scope."
        if time_class != "none" else
        "No committed-world rebuild is required.")
    quadratic = field in {
        "atlas_supersample", "plate_width_world", "plate_width_continent",
        "plate_width_region", "plate_max_dimension", "data_map_detail_scale",
    }
    memory_class = "quadratic" if quadratic else (
        "baseline" if classification in ("simulation", "render-only") else "none")
    disk_class = "output-size" if quadratic else (
        "replaced-artifacts" if classification in ("simulation", "render-only") else "none")
    return {
        "time": {"class": time_class, "estimate": time_detail},
        "memory": {
            "class": memory_class,
            "estimate": ("Pixel count grows quadratically with this value."
                         if quadratic else "No separately measured memory multiplier."),
        },
        "disk": {
            "class": disk_class,
            "estimate": ("Larger rendered artifacts increase saved output size."
                         if quadratic else "No separately measured disk multiplier."),
        },
    }


def _default_rationale(field: str, value: Any) -> Dict[str, str]:
    authored = DEFAULT_RATIONALES.get(field)
    if authored:
        return {"source": "authored", "text": authored}
    if field in SETTING_CHOICES:
        label = next((label for choice, label in SETTING_CHOICES[field]
                      if str(choice) == str(value)), str(value))
        text = (f"{label} is the neutral built-in baseline; presets and author "
                "overrides may replace it.")
    else:
        text = ("Balanced built-in baseline; presets and author overrides may "
                "replace it, and the resolved value is saved with the world.")
    return {"source": "baseline-policy", "text": text}


def option_contracts(preset_config: Optional[PlanetConfig] = None
                     ) -> List[Dict[str, Any]]:
    """One deterministic contract for every Studio-exposed PlanetConfig field."""
    cfg = preset_config or CONFIG
    reads = measure_reads()
    contracts: List[Dict[str, Any]] = []
    for group in config_schema(cfg):
        for field_record in group["fields"]:
            field = field_record["name"]
            value = getattr(cfg, field)
            unit = unit_for(field, value)
            systems = systems_for(field)
            stages = []
            artifacts = []
            for system_id in systems:
                system = _SYSTEM_BY_ID[system_id]
                stage_artifacts = list(SYSTEM_ARTIFACTS[system_id])
                artifacts.extend(stage_artifacts)
                stages.append({
                    "id": system_id,
                    "name": system["name"],
                    "stage": system["stage"],
                    "kind": system["kind"],
                    "artifacts": stage_artifacts,
                })
            build_stages = [stage for stage in stages if stage["stage"] is not None]
            earliest = min(build_stages, key=lambda row: row["stage"]) \
                if build_stages else None
            classification = classification_for(field)
            cost = cost_for(field)
            bounds = {
                "bounded": field_record["min"] is not None,
                "min": field_record["min"],
                "max": field_record["max"],
                "rationale": ("Prevents broken or computationally unsafe values."
                              if field_record["min"] is not None else
                              "Unbounded by design; the developer report keeps "
                              "this decision visible."),
            }
            definition = help_for(field, field_record.get("note", ""))["definition"]
            contracts.append({
                "id": field,
                "contract_schema_version": OPTION_CONTRACT_SCHEMA_VERSION,
                "config_schema_version": CONFIG_SCHEMA_VERSION,
                "group": group["id"],
                "label": option_label(field, unit),
                "help": definition,
                "unit": unit,
                "type": field_record["type"],
                "bounds": bounds,
                "step": step_for(value, unit),
                "default": _plain(getattr(CONFIG, field)),
                "default_rationale": _default_rationale(
                    field, getattr(CONFIG, field)),
                "choices": list(field_record.get("choices") or []),
                "runtime_consumers": {
                    "modules": list(reads.get(field, {}).get("modules", ())),
                    "drivers": list(reads.get(field, {}).get("drivers", ())),
                },
                "affected_stages": stages,
                "classification": classification,
                "resource_effect": _resource_effect(field, classification, cost),
                "invalidation": {
                    "mode": ("none" if classification == "author-state" else
                             "render" if classification == "render-only" else
                             "from-stage"),
                    "from_stage": None if earliest is None else {
                        "id": earliest["id"], "name": earliest["name"],
                        "stage": earliest["stage"],
                    },
                    "artifacts": sorted(set(artifacts)),
                },
                "migration": {
                    "status": "current",
                    "introduced_in": FIELD_INTRODUCED_VERSION.get(field, 1),
                    "deprecated_in": None,
                    "replacement": None,
                },
                "test_reference": "tests/test_option_contract.py",
            })
    return contracts


def option_contract_index(preset_config: Optional[PlanetConfig] = None
                          ) -> Dict[str, Dict[str, Any]]:
    return {contract["id"]: contract for contract in option_contracts(preset_config)}


def option_contract_report(preset_config: Optional[PlanetConfig] = None
                           ) -> Dict[str, Any]:
    """Deterministic findings for CI and maintainers; informational is not hidden."""
    contracts = option_contracts(preset_config)
    labels: Dict[str, List[str]] = {}
    for contract in contracts:
        labels.setdefault(contract["label"].casefold(), []).append(contract["id"])
    duplicate_labels = [
        {"label": label, "fields": sorted(fields)}
        for label, fields in sorted(labels.items()) if len(fields) > 1
    ]
    multi_owner = [
        {"field": contract["id"],
         "systems": [stage["id"] for stage in contract["affected_stages"]]}
        for contract in contracts if len(contract["affected_stages"]) > 1
    ]
    unbounded = [contract["id"] for contract in contracts
                 if contract["type"] in ("int", "float")
                 and not contract["bounds"]["bounded"]]
    zero_reader = [contract["id"] for contract in contracts
                   if not any(contract["runtime_consumers"].values())]
    exposed = {contract["id"] for contract in contracts}
    return {
        "contract_schema_version": OPTION_CONTRACT_SCHEMA_VERSION,
        "config_schema_version": CONFIG_SCHEMA_VERSION,
        "summary": {
            "exposed": len(contracts),
            "zero_reader": len(zero_reader),
            "multi_owner": len(multi_owner),
            "duplicate_label": len(duplicate_labels),
            "unbounded_numeric": len(unbounded),
        },
        "findings": {
            "zero_reader": sorted(zero_reader),
            "multi_owner": multi_owner,
            "duplicate_label": duplicate_labels,
            "unbounded_numeric": sorted(unbounded),
            "compatibility_only_exposed": sorted(
                exposed & COMPATIBILITY_ONLY_FIELDS),
        },
        "compatibility": {
            "readable_hidden_fields": sorted(COMPATIBILITY_ONLY_FIELDS),
            "readable_field_metadata": [
                {"field": field, **record}
                for field, record in sorted(
                    COMPATIBILITY_FIELD_MIGRATIONS.items())
            ],
            "retired_fields": [
                {"field": field, **record}
                for field, record in sorted(RETIRED_FIELD_MIGRATIONS.items())
            ],
        },
    }
