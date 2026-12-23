"""Which way into CartoVox, and what the world is for.

The Create tab opens on "choose a recipe and reproducible seed". That assumes
the author already knows they want the candidate search, and it is why people
who had seen the project kept asking whether CartoVox can import a map, simulate
erosion, or explain its winds. It can do all three. They could not find them.

That is a routing problem, and adding more advanced settings makes it worse.
So this module holds the routing knowledge itself:

* **paths** — the four genuinely different ways to begin a world;
* **purposes** — what the finished world is *for*, which is the question that
  actually decides the settings;
* **actions** — where each answer leads, as a real destination rather than a
  sentence describing where a control is hidden.

It lives in Python rather than in the markup for three reasons: the defaults a
purpose implies are real configuration and belong next to the configuration;
it can be tested, so a path that points at a tab which no longer exists fails
a test rather than a user; and the same answer serves the desktop shell, the
web client and anything else.

This is a routing layer, not a replacement for Advanced Settings. Every
control it sets remains where it was and can still be changed.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

SCHEMA_VERSION = 5

#: Tabs the client can be routed to. Named here so a path pointing somewhere
#: that does not exist is a failing test rather than a dead button.
TABS = ("explorer", "history", "studio", "region-project",
        "atlas", "travel", "campaign", "chronicle",
        "dossier", "manuscript", "archive", "gallery", "scenes",
        "settlement", "tabletop", "make", "discover", "empire")

# The promise an author should read before committing a long run. The exact
# number belongs to the generated world's km-per-cell badge; the invariant is
# knowable before a world exists and should not be hidden at the point of zoom.
# Every finite map-library capability is classified. The seven analytical
# views added after the routing layer are routed through one concise tour task
# that names them and lands on their live selector. The rest were already in
# the visible map library when routing shipped. A new STATIC_MAP_VIEWS entry
# is therefore a failing coverage test until it joins one set (or an explicit
# deliberately-unrouted table is added with a reason).
LATE_MAP_VIEWS = (
    "natural_regions", "domestication", "groundwater", "koppen",
    "sea_ice", "soil_properties", "crust_history",
)

MAP_LIBRARY_VIEWS = (
    "relief", "globes", "tectonics", "soils", "bedrock",
    "geological_survey", "rock_types", "rock_families", "glacial",
    "resources", "temperature", "precipitation", "seasonal_range",
    "aridity", "seasonal_temperature", "seasonal_precipitation",
    "drainage", "drainage_basins", "stream_order", "river_regimes",
    "lake_regimes", "currents", "tides", "wind_midwinter", "wind_spring",
    "wind_midsummer", "wind_autumn", "biomes", "realms", "biome_key",
    "civilization",
    # Crops, livestock, wild animals and plants, one map per species
    # (2026-09-26 tester round).
    "species_ranges",
    # The sea as a living place (2026-09-23 round), listed beside the
    # currents and tides in the library.
    "marine_zones", "fisheries",
    # Sailing directions combine the seasonal winds, the currents and saved
    # sea routes, and sit beside them in Water & air (Delta V9).
    "sailing_chart",
    # Hazard and weather-climate maps (2026-10-02 tester round).
    "seismic_hazard", "tsunami_exposure", "snow_depth", "snow_season",
    "monsoon", "tropical_cyclones", "storm_climate",
    # Life, culture and resources (2026-10-02 tester round).
    "vegetation_types", "biodiversity", "uv_exposure", "languages", "faiths",
    # Volcanoes, karst and coastal landforms as named sites (2026-10-02
    # tester round).
    "volcanoes", "karst", "coastal_landforms",
    # Saved environment diagnostics and planning scenarios (Delta V6).
    "bathymetry", "seafloor", "ocean_crust_age", "rugosity",
    "annual_insolation", "doldrums", "dryland_landforms", "dune_fields", "endorheic_basins",
    "isotherms", "mantle_activity", "ocean_biodiversity", "annual_evaporation",
    "bioluminescence", "biogeographic_regions", "human_migration",
    "stone_age", "bronze_age", "iron_age", "spheres_of_influence",
    "bird_migration", "whale_migration", "landmark_sites",
    # Saved state and county territories, beside Realm territories under
    # Life & settlement (Delta V7 political hierarchy).
    "states", "counties",
    # Natural colour (952d2476) and the clean waterway and settlement maps
    # (411be53d), each listed in the library under its own group.
    "natural_colour", "waterways", "settlement_distribution",
    # The layer under the world, listed under Terrain (1.0.2).
    "underworld",
)

# Decision-oriented maps and the landmark/route sheet joined after the
# scientific tour; they are routed through their own concise tour task.
DECISION_MAP_VIEWS = (
    "water_security", "agricultural_calendar", "floodplain_exposure",
    "maritime_accessibility", "border_trade", "sea_level_scenario",
    "landmarks_routes", "moisture_provenance", "ridge_systems",
)

MAP_VIEW_ROUTES = {
    **{view: "map_library" for view in MAP_LIBRARY_VIEWS},
    **{view: "capability_tour:scientific_maps" for view in LATE_MAP_VIEWS},
    **{view: "capability_tour:decision_maps" for view in DECISION_MAP_VIEWS},
}

# Runtime-discovered catalogue products are families rather than a finite
# source tuple. Their rules are still explicit, so adding a new family is a
# routing decision rather than a filename accident.
RUNTIME_MAP_VIEW_ROUTES = {
    "style_*": "map_library:cartography",
    "vector_sheet": "capability_tour:vector_export",
    "atlas_*": "purpose:atlas",
    "projection_*": "map_library:projections",
}

# Every actual tab-view in index.html has a route. Values name the surface
# that brings an author there; they are intentionally inspectable strings, not
# another navigation implementation.
WORKSPACE_ROUTES = {
    # Import/Draw's doors and Advanced settings (a section of Describe) are
    # Create's too.
    "explorer": "path:generate, path:import, path:draw, path:region, path:disc and "
                "capability_tour:saved_recipes",
    "history": "path:deep_time",
    "studio": "purpose tools and capability tour",
    "region-project": "capability_tour:regional_project",
    "atlas": "purpose:atlas",
    "travel": "purpose:campaign",
    "campaign": "purpose:campaign",
    "chronicle": "purpose:writing",
    "dossier": "purpose:writing",
    "manuscript": "purpose:writing",
    "archive": "world prerequisite and purpose:writing",
    # The Library's child view: every drawn sheet across every world,
    # reached from the Library heading and left by its own Back.
    "gallery": "purpose:atlas",
    # Scenes and Settlement Studio became in-app tabs in Delta V5
    # (c3afb495): Scenes is the World workspace's Scenes tab, and Settlement
    # Studio opens from Scenes' New settlement or a map place's Plan this
    # settlement -- both the campaign purpose's encounter-map road.
    "scenes": "purpose:campaign and the World Scenes tab",
    "settlement": "purpose:campaign via Scenes, New settlement",
    "tabletop": "Library Tabletop and Campaign Open tabletop",
    # Make became its own primary workspace in Delta V7 (fe7d2d4e): the
    # rail's Make button opens its guide cards.
    "make": "primary rail Make and its guides",
    # Discover, the curated shelf of worlds (1.0.2): the rail's Discover
    # button and the Library's own Discover door.
    "discover": "primary rail Discover and the Library's Discover",
    # The Empire Builder (2f9b97ff7), a World child view: the map's
    # right-click menu, Grow empires here.
    "empire": "map location menu, Grow empires here",
}


def _action(label: str, tab: str, detail: str = "",
            element: str = "") -> Dict[str, Any]:
    """One thing an author can actually do, not a description of a control."""
    return {"label": label, "tab": tab, "detail": detail, "element": element}


#: The six ways to begin. These are genuinely different pipelines, not six
#: presets: one starts from a seed, one from an image the author already has,
#: one from a blank ocean the author raises land out of by hand, one from a
#: region of a planet built at fine detail (world/region_worlds.py), one from
#: a disc with an Edge built the same way (world/disc_worlds.py), and one
#: from a simulated geological history.
PATHS: tuple = (
    {
        "id": "generate",
        "name": "Generate a world",
        "summary": "Describe it, compare a few previews and build the one you like.",
        "detail": "Candidate seeds are scored against your brief before you "
                  "build one.",
        "tab": "explorer",
        "first_action": _action("Describe your world", "explorer",
                                "Set the shape of the world you want",
                                "create-describe-title"),
    },
    {
        "id": "import",
        "name": "Import a map",
        "summary": "Climate, rivers and peoples built on your map.",
        "detail": "Your coastline is kept; everything derived from it is "
                  "simulated.",
        "tab": "explorer",
        "first_action": _action("Choose a heightfield", "explorer",
                                "Import terrain from an image or height grid",
                                "terrain-heightfield-file"),
    },
    {
        "id": "draw",
        "name": "Draw a world",
        "summary": "Paint the land; CartoVox simulates the rest.",
        "detail": "What you paint becomes the coastline and relief.",
        "tab": "explorer",
        "first_action": _action("Open the blank canvas", "explorer",
                                "Raise land and relief with brushes on an "
                                "empty ocean",
                                "btn-draw-world"),
    },
    {
        "id": "region",
        "name": "A region as its own world",
        "summary": "A new world that is one county, kingdom or continent, at fine detail.",
        "detail": "From 50 miles across to a continent, as fine as 5 m "
                  "cells; its planet is built quietly around it.",
        "tab": "explorer",
        "first_action": _action("Describe the region", "explorer",
                                "Its size, its detail and what it is like",
                                "region-climate"),
    },
    {
        "id": "disc",
        "name": "A disc world",
        "summary": "One flat, round world with an Edge, not a globe.",
        "detail": "Its climate runs in rings from the hub to the rim, and the "
                  "sea falls away at the Edge.",
        "tab": "explorer",
        "first_action": _action("Describe the disc", "explorer",
                                "Its size, where the sun goes and its Edge",
                                "disc-span"),
    },
    {
        "id": "deep_time",
        "name": "Begin with Deep Time",
        "summary": "Simulate plate history, then keep an era.",
        "detail": "Continents drift for hundreds of millions of years; you "
                  "pick the moment.",
        "tab": "history",
        "first_action": _action("Run a geological history", "history",
                                "Watch continents assemble, then pick an era",
                                "btn-run-history"),
    },
)

#: What the world is *for*. This is the question that decides the settings,
#: and asking it is cheaper than making an author discover eight of them.
#:
#: `config` entries are real fields applied as overrides. They must be
#: settings the studio actually exposes *and* must differ from the default —
#: anything else is either silently dropped or a no-op, and either way the
#: explanation would claim something that did not happen. `tools` are the tabs
#: worth surfacing for this answer. `actions` are what to offer once the world
#: exists.
PURPOSES: tuple = (
    {
        "id": "campaign",
        "name": "Running a game",
        "summary": "Player-safe maps, journeys and session notes.",
        "detail": "Skips the illustrated atlas, so the world is ready in "
                  "minutes.",
        "config": {},
        "atlas": False,
        "nation_brief": True,
        "domestication_intent": True,
        "tools": ("campaign", "travel", "studio", "dossier"),
        "actions": (
            _action("Make a campaign", "campaign",
                    "A spoiler-safe map for the table"),
            _action("Plan a journey", "travel",
                    "Route, distance and what the road costs"),
        ),
    },
    {
        "id": "climate",
        "name": "Studying the climate",
        "summary": "Finer seasonal sampling and the full numeric record.",
        "detail": "Rainfall solved twelve times a year instead of four.",
        # The full numeric grid is already kept by default, so this sets only
        # the thing that is not: rainfall at twelve samples a year.
        "config": {"climate_samples_per_year": 12},
        "atlas": False,
        "nation_brief": False,
        "domestication_intent": False,
        "tools": ("studio", "dossier"),
        "actions": (
            _action("Inspect seasonal winds", "studio",
                    "Winds, pressure and currents through the year"),
            _action("Export the scientific bundle", "studio",
                    "Every solved field, with its provenance"),
        ),
    },
    {
        "id": "atlas",
        "name": "An illustrated atlas",
        "summary": "Hand-drawn plates of the world, its continents and its "
                   "regions.",
        "detail": "The slowest output: the plates often take twenty minutes "
                  "or more.",
        "config": {},
        "atlas": True,
        "nation_brief": False,
        "domestication_intent": False,
        "tools": ("atlas", "studio", "dossier"),
        "actions": (
            _action("Choose atlas plates", "atlas",
                    "Which continents and regions get a plate"),
            _action("Compare cartographic styles", "studio",
                    "Tolkien, nautical, political, ink and more"),
        ),
    },
    {
        "id": "texture_base",
        "name": "A base for my own artwork",
        "summary": "Clean, high-resolution, unlabelled layers to paint over.",
        # No graticule either, but that is every world's default now.
        "detail": "No titles or graticule; data maps drawn above grid "
                  "resolution.",
        "config": {"draw_titles": False, "data_map_detail_scale": 3},
        "atlas": False,
        "nation_brief": False,
        "domestication_intent": False,
        "tools": ("studio", "archive"),
        "actions": (
            _action("Export a clean base", "studio",
                    "Unlabelled relief and coastline"),
            _action("Export vectors", "studio",
                    "Coastlines and rivers as real paths"),
        ),
    },
    {
        "id": "writing",
        "name": "Writing and world building",
        "summary": "Lore, cultures, history and an Obsidian vault.",
        "detail": "Full lore and the linked vault; skips the illustrated "
                  "atlas.",
        "config": {},
        "atlas": False,
        "nation_brief": True,
        "domestication_intent": True,
        "tools": ("dossier", "manuscript", "chronicle", "studio", "archive"),
        "actions": (
            _action("Open the Compendium", "dossier",
                    "Realms, cultures, religions and hooks"),
            _action("Write the book", "manuscript",
                    "Chapters saved as Markdown in the vault"),
            _action("Lay out the chronicle", "chronicle",
                    "Eras and events on the map"),
        ),
    },
)

#: A short discovery route for capabilities that already exist but sit beyond
#: the first committed-world loop.  Each item is phrased as an author task and
#: ends on a real control.  The client may prepare a disclosure or menu before
#: revealing the element, but it must never substitute explanatory copy for
#: the destination itself.
#:
#: `requires_world` is stated by every task rather than defaulted, because the
#: client changes what the step offers on the strength of it: a task that needs
#: a committed world sends the author to open one instead of to a control that
#: cannot do anything yet. A task that quietly omitted the flag would claim it
#: works from an empty library, so `validate` insists on an explicit answer.
#:
#: `used_by` is what counts as having tried the task, using the local control
#: names from web/untried-tools.js (`control:<id>`,
#: `map:<view>`, `do:<attribute>`...). The World workspace's "You have not
#: tried N of these" strip records a task as tried when the author clicks a
#: control with one of these names -- not when the tour opens a menu or
#: selects a map for them, which is done without a click. The same names
#: let the local hint layer recognise familiar controls.
CAPABILITY_TOUR: tuple = (
    {
        # First, because a reader who does not know what the instruments are
        # cannot be helped by being shown a ninth one. A tester put it
        # plainly: "I am VERY overwhelmed and don't know how to use most
        # stuff. There should be a basic tools overview."
        "id": "tools_overview",
        "label": "See what the tools are",
        "summary": "Sculpt reshapes the ground; the other tools look "
                   "closer and check. Nothing changes until you apply it.",
        "tab": "studio",
        # The static container, not the `<details>` the dock builds at
        # runtime: a task has to name a control that can be verified to
        # exist. `prepare` opens the menu inside it.
        "element": "map-hud-tools",
        "prepare": "tools_menu",
        "requires_world": True,
        "used_by": ("control:map-tools-menu",),
    },
    {
        "id": "import_map",
        "label": "Bring in an existing map",
        "summary": "A heightfield or land-and-water image; CartoVox "
                   "simulates the rest.",
        "tab": "explorer",
        "element": "heightfield-drop",
        "requires_world": False,
        # The Create workspace's door, or the file chooser itself.
        "used_by": ("do:open-import", "control:terrain-heightfield-file"),
    },
    {
        "id": "saved_recipes",
        "label": "Save a tuned world recipe",
        "summary": "Save changed Advanced Settings as a named recipe to "
                   "reuse or export.",
        "tab": "explorer",
        "element": "btn-settings-save-recipe",
        "requires_world": False,
        "used_by": ("control:btn-settings-save-recipe",),
    },
    {
        "id": "scientific_maps",
        "label": "Explore the newer scientific maps",
        "summary": "Natural regions, aquifers, Köppen climate, sea ice, "
                   "soils and crust history.",
        "tab": "studio",
        # The library, not the layer bar. A tester followed these two steps
        # and could not find what they named: "It should open the Map Library
        # window where those things are actually selected, took me a while to
        # realize that's where those were."
        "element": "generated-map-library",
        "prepare": "map_views",
        "map_views": LATE_MAP_VIEWS,
        "requires_world": True,
        # Choosing any one of them in the library, not the tour selecting
        # the first for the author.
        "used_by": tuple(f"map:{view}" for view in LATE_MAP_VIEWS),
    },
    {
        "id": "decision_maps",
        "label": "Explore the decision maps",
        "summary": "Water security, growing windows, floods, border "
                   "friction, sea level and routes.",
        "tab": "studio",
        # The library, not the layer bar. A tester followed these two steps
        # and could not find what they named: "It should open the Map Library
        # window where those things are actually selected, took me a while to
        # realize that's where those were."
        "element": "generated-map-library",
        "prepare": "map_views",
        "map_views": DECISION_MAP_VIEWS,
        "requires_world": True,
        "used_by": tuple(f"map:{view}" for view in DECISION_MAP_VIEWS),
    },
    {
        "id": "lands_gazetteer",
        "label": "Explore the land itself",
        "summary": "Every natural region the simulation found. A region "
                   "is the ground; a realm is who claims it.",
        "tab": "dossier",
        "prepare": "codex_view",
        "codex_view": "lands",
        "element": "codex-category-list",
        "requires_world": True,
        "used_by": ("compendium-view:lands",),
    },
    {
        "id": "explain_climate",
        "label": "Explain a local climate",
        "summary": "The measured causes of one place's temperature and "
                   "rainfall.",
        "tab": "studio",
        "element": "btn-climate-explain",
        "requires_world": True,
        "used_by": ("control:btn-climate-explain",),
    },
    {
        "id": "regional_lens",
        "label": "Study one region closely",
        "summary": "A measured lens summary and sharper crop: a temporary close "
                   "view, not a saved place.",
        "tab": "studio",
        "element": "btn-region-lens",
        "requires_world": True,
        "used_by": ("control:btn-region-lens",),
    },
    {
        "id": "regional_project",
        "label": "Author a working map",
        "summary": "A working map with its own notes, pins and routes. "
                   "Yours to annotate.",
        "tab": "region-project",
        "element": "region-project-select",
        "requires_world": True,
        "used_by": ("control:region-project-select",),
    },
    {
        "id": "vector_export",
        "label": "Take out a clean vector base",
        "summary": "An SVG whose coastlines and rivers stay editable "
                   "paths.",
        "tab": "studio",
        "element": "btn-dl-svg",
        "prepare": "export_menu",
        "requires_world": True,
        "used_by": ("control:btn-dl-svg",),
    },
    {
        "id": "render_studio",
        "label": "Compose a large finished map",
        "summary": "Render Studio: large-format size, layers, texture and "
                   "bundles.",
        "tab": "studio",
        "element": "render-studio-summary",
        "prepare": "render_studio",
        "requires_world": True,
        "used_by": ("control:render-studio-summary",),
    },
)

PATH_INDEX = {row["id"]: row for row in PATHS}
PURPOSE_INDEX = {row["id"]: row for row in PURPOSES}

DEFAULT_PATH = "generate"
DEFAULT_PURPOSE = "campaign"


def catalog() -> Dict[str, Any]:
    """Everything a client needs to draw the opening screen."""
    return {
        "schema_version": SCHEMA_VERSION,
        "paths": [dict(row) for row in PATHS],
        "purposes": [
            {key: (list(value) if isinstance(value, tuple) else value)
             for key, value in row.items()}
            for row in PURPOSES
        ],
        "capability_tour": [dict(row) for row in CAPABILITY_TOUR],
        "workspace_routes": dict(WORKSPACE_ROUTES),
        "map_view_routes": dict(MAP_VIEW_ROUTES),
        "runtime_map_view_routes": dict(RUNTIME_MAP_VIEW_ROUTES),
        "default_path": DEFAULT_PATH,
        "default_purpose": DEFAULT_PURPOSE,
        "note": "Every setting it chooses can still be changed here or in Advanced settings.",
    }


def resolve(path_id: str = "", purpose_id: str = "") -> Dict[str, Any]:
    """What a chosen path and purpose imply.

    Unknown answers fall back to the defaults rather than raising: a stale
    bookmark or an older client should still open the Create tab.
    """
    path = PATH_INDEX.get(str(path_id or ""), PATH_INDEX[DEFAULT_PATH])
    purpose = PURPOSE_INDEX.get(str(purpose_id or ""),
                                PURPOSE_INDEX[DEFAULT_PURPOSE])

    overrides = dict(purpose["config"])
    steps: List[Dict[str, Any]] = [dict(path["first_action"])]
    if path["id"] == "import":
        steps.append(_action("Review the imported coastline", "studio",
                             "Check how CartoVox read your map before you build"))
        steps.append(_action(
            "Generate publication atlas" if purpose["atlas"]
            else "Create Quick world",
            "explorer", "Keep your map's land and let CartoVox work out the rest",
            "btn-generate-full"))
    elif path["id"] == "draw":
        steps.append(_action("Review the drawn coastline", "explorer",
                             "Check the coastline CartoVox read from your "
                             "drawing before you build",
                             "import-workshop"))
        steps.append(_action(
            "Generate publication atlas" if purpose["atlas"]
            else "Create Quick world",
            "explorer", "Keep your drawn land and let CartoVox work out the rest",
            "btn-generate-full"))
    elif path["id"] == "region":
        steps.append(_action("Choose a place", "explorer",
                             "Pick one of the places found for it on its planet",
                             "region-candidates"))
        steps.append(_action("Build the region", "explorer",
                             "Build it at the detail you chose", "btn-region-build"))
    elif path["id"] == "disc":
        steps.append(_action("See your disc", "explorer",
                             "Its globe is built and the disc laid flat from it",
                             "region-candidates"))
        steps.append(_action("Build the disc", "explorer",
                             "Build it at the detail you chose", "btn-region-build"))
    elif path["id"] == "deep_time":
        steps.append(_action("Promote an era", "history",
                             "Turn a moment of the history into a world"))
    else:
        # The wizard ends on live pre-commit controls, in the order a first
        # world is actually made: describe, preview candidates, build the one
        # chosen. Previewing a single known seed is the "I have a seed"
        # shortcut beside the search, not a step of this road. Purpose actions
        # such as Open the Compendium are useful only after a world exists and
        # belong in `after_create`.
        steps.extend((
            _action("Find 12 strong matches", "explorer",
                    "Preview candidate worlds that fit your brief",
                    "btn-roll-batch"),
            _action(
                "Generate publication atlas" if purpose["atlas"]
                else "Create Quick world",
                "explorer", "Build and save the world you picked",
                "btn-generate-full"),
        ))

    # Every path starts where its first step is. For a generated world that
    # is the brief: the search scores seeds against it, so focusing the
    # search over an empty brief pointed past the step the author was on.
    next_action = dict(path["first_action"])
    create_surface = {
        "show_generation_toolbar": path["id"] in ("generate", "import",
                                                  "draw"),
        "show_candidate_search": path["id"] == "generate",
        "show_checklist": path["id"] == "generate",
        "show_nation_brief": (
            path["id"] == "generate" and bool(purpose["nation_brief"])),
        # A dedicated author-intent choice, not a purpose default: showing it
        # must never silently relocate the founding hearths of an old world.
        "show_domestication_intent": bool(purpose["domestication_intent"]),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "path": {key: value for key, value in path.items()
                 if key != "first_action"},
        "purpose": {key: (list(value) if isinstance(value, tuple) else value)
                    for key, value in purpose.items() if key != "actions"},
        "overrides": overrides,
        "atlas": bool(purpose["atlas"]),
        # Applied only when a purpose is newly selected. Reopening a saved
        # route must not erase a later manual tier preference.
        "tier": "full" if purpose["atlas"] else "quick",
        "tools": list(purpose["tools"]),
        "steps": steps,
        "next_action": next_action,
        "after_create": [dict(action) for action in purpose["actions"]],
        "create_surface": create_surface,
        "explanation": _explain(path, purpose, overrides),
    }


def _explain(path: Mapping[str, Any], purpose: Mapping[str, Any],
             overrides: Mapping[str, Any]) -> List[str]:
    """Plain sentences for what was decided, so nothing is set silently."""
    # The route's own name stands in the strip beside this, so the lines
    # say only what it decided.
    lines = []
    if purpose["atlas"]:
        lines.append("Illustrated atlas on: often twenty minutes or more.")
    else:
        lines.append("Atlas off, Quick build; draw plates later without re-simulating.")
    for name, value in sorted(overrides.items()):
        lines.append(f"{name} is set to {value}.")
    return lines


def validate() -> List[str]:
    """Complaints about the catalogue itself, for a test to assert on."""
    problems = []
    missing_workspaces = sorted(set(TABS) - set(WORKSPACE_ROUTES))
    stale_workspaces = sorted(set(WORKSPACE_ROUTES) - set(TABS))
    if missing_workspaces:
        problems.append(
            f"unrouted workspaces: {', '.join(missing_workspaces)}")
    if stale_workspaces:
        problems.append(
            f"workspace routes name unknown tabs: {', '.join(stale_workspaces)}")
    overlap = sorted(set(MAP_LIBRARY_VIEWS) & set(LATE_MAP_VIEWS))
    if overlap:
        problems.append(f"map views have two routes: {', '.join(overlap)}")
    tour_ids = {task["id"] for task in CAPABILITY_TOUR}
    for view, route in MAP_VIEW_ROUTES.items():
        if route.startswith("capability_tour:"):
            task_id = route.split(":", 1)[1]
            if task_id not in tour_ids:
                problems.append(
                    f"map view {view!r} points at missing tour task "
                    f"{task_id!r}")
    for row in PATHS:
        if row["tab"] not in TABS:
            problems.append(f"path {row['id']} points at unknown tab "
                            f"{row['tab']!r}")
        if row["first_action"]["tab"] not in TABS:
            problems.append(f"path {row['id']} first action points at "
                             f"unknown tab {row['first_action']['tab']!r}")
        if row["id"] == "deep_time" and not row["first_action"].get("element"):
            problems.append("deep_time first action has no live control")
    for row in PURPOSES:
        if not isinstance(row.get("domestication_intent"), bool):
            problems.append(
                f"purpose {row['id']} does not say whether to offer the "
                "domestication-hearth intent")
        for tab in row["tools"]:
            if tab not in TABS:
                problems.append(f"purpose {row['id']} surfaces unknown tab "
                                f"{tab!r}")
        for action in row["actions"]:
            if action["tab"] not in TABS:
                problems.append(f"purpose {row['id']} action "
                                f"{action['label']!r} points at unknown tab "
                                f"{action['tab']!r}")
    for task in CAPABILITY_TOUR:
        if task["tab"] not in TABS:
            problems.append(f"tour task {task['id']} points at unknown tab "
                            f"{task['tab']!r}")
        if not task.get("element"):
            problems.append(f"tour task {task['id']} has no live control")
        if not isinstance(task.get("requires_world"), bool):
            problems.append(f"tour task {task['id']} does not say whether it "
                            "requires a committed world, so the client cannot "
                            "tell whether its control can do anything yet")
        used_by = task.get("used_by")
        if not used_by or not all(
                isinstance(name, str) and ":" in name for name in used_by):
            problems.append(f"tour task {task['id']} does not say which "
                            "control counts as having tried it, so the "
                            "untried-tools strip could never retire it")
        for view in task.get("map_views", ()):
            expected = f"capability_tour:{task['id']}"
            if MAP_VIEW_ROUTES.get(view) != expected:
                problems.append(
                    f"tour task {task['id']} claims map view {view!r}, but "
                    f"its route is {MAP_VIEW_ROUTES.get(view)!r}")
    from .config import CONFIG, _HIDDEN_IN_STUDIO
    for row in PURPOSES:
        for name, value in row["config"].items():
            if name in _HIDDEN_IN_STUDIO:
                problems.append(
                    f"purpose {row['id']} sets {name}, which the studio does "
                    "not expose, so it would be dropped without saying so")
            elif getattr(CONFIG, name, object()) == value:
                problems.append(
                    f"purpose {row['id']} sets {name} to its own default, "
                    "which does nothing but is announced as if it did")
    if DEFAULT_PATH not in PATH_INDEX:
        problems.append("the default path does not exist")
    if DEFAULT_PURPOSE not in PURPOSE_INDEX:
        problems.append("the default purpose does not exist")
    return problems
