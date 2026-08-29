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
from dataclasses import fields as dataclass_fields
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from world.config import CONFIG, LIMITS, PlanetConfig, config_schema

SCHEMA_VERSION = 1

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
    {"id": "render_studio", "name": "Render Studio", "kind": "tooling", "stage": None,
     "detail": "Tiled high-resolution and layered render-only export."},
    {"id": "zoom", "name": "Zoom and re-simulation of a window", "kind": "tooling", "stage": None,
     "detail": "The regional lens and the downscaled re-simulation of a window."},
    {"id": "nation_brief", "name": "Nation Brief", "kind": "tooling", "stage": None,
     "detail": "Reconciling an authored brief against the measured ground."},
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
    "plates": "tectonics",
    "tectonic_intent": "tectonics",
    "tectonic_director": "tectonics",
    "tectonic_provenance": "tectonics",
    "geologic_history": "tectonics",
    "terrain_import": "terrain_import",
    "orbit": "orbit",
    "climate": "climate",
    "tides": "tides",
    "glaciation": "glaciation",
    "hydrology": "hydrology",
    "hydrography": "hydrography",
    "biomes": "biomes",
    "biome_traits": "biomes",
    "surface": "surface",
    "resources": "resources",
    "domestication": "domestication",
    "civilization": "civilization",
    "fantasy": "fantasy",
    "settlement": "settlement",
    "travel": "settlement",
    "physiography": "physiography",
    "aquifers": "aquifers",
    "names": "names",
    "naming": "names",
    "render": "render",
    "dynamic_maps": "render",
    "map_catalog": "render",
    "sea_ice": "render",
    "styles": "render",
    "subcell": "render",
    "atlas": "atlas",
    "deferred_atlas": "atlas",
    "generation_quality": "atlas",
    "cartographer_packs": "atlas",
    "labels": "atlas",
    "lore": "lore",
    "handbook": "lore",
    "codex": "lore",
    "lore_map": "lore",
    "preview": "preview",
    "health": "health",
    "climate_lab": "climate_lab",
    "climate_explain": "climate_lab",
    "erosion_lab": "erosion_lab",
    "render_studio": "render_studio",
    "downscale": "zoom",
    "upsample": "zoom",
    "regions": "zoom",
    "nation_brief": "nation_brief",
    "projection": "projection",
    "sphere": "projection",
    "generation_preflight": "generation_preflight",
    # Coordinates a saved recipe's move between quality tiers; it does not
    # itself simulate any system or make a committed world stale.
    "resolution_upgrade": "generation_preflight",
}

#: Modules that read a setting only to hand it to somebody else. Attributing
#: reach to them would say "magic_source affects the build script", which is
#: true and useless. Where each field they read actually lands is declared
#: below, and a test fails if one of these grows an undeclared read.
DRIVERS = ("generate", "override", "studio")

#: Where a driver-read field is handed on to. Declared because a parameter
#: passed by position cannot be measured from the source the way an attribute
#: read can — this is the one place the module asserts rather than measures,
#: and it is deliberately small.
DRIVER_ROUTES: Dict[str, Tuple[str, ...]] = {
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

_reach_cache: Optional[Dict[str, Dict[str, Tuple[str, ...]]]] = None


def _source_files() -> List[Tuple[str, str]]:
    """(module name, path) for everything that could read a config field."""
    out = [("generate", os.path.join(_ROOT, "generate.py")),
           ("studio", os.path.join(_ROOT, "studio.py"))]
    for name in sorted(os.listdir(_HERE)):
        # config.py and presets.py *are* the settings; setting_help and
        # setting_preview only describe them. A read in a describer is not
        # reach — setting_preview calls orbit and sphere, and it is those two
        # modules' own reads that say what the setting touches.
        if name.endswith(".py") and name not in ("__init__.py", "config.py",
                                                 "presets.py", "setting_help.py",
                                                 "setting_preview.py"):
            out.append((name[:-3], os.path.join(_HERE, name)))
    return out


def measure_reads(force: bool = False) -> Dict[str, Dict[str, Tuple[str, ...]]]:
    """Which modules read each config field, split into systems and drivers.

    Returns ``{field: {"modules": (...), "drivers": (...)}}``. Fields nothing
    reads are absent, which is the point: :func:`inert_fields` asks for exactly
    that set, and a control nothing reads is a control that does nothing.
    """
    global _reach_cache
    if _reach_cache is not None and not force:
        return _reach_cache

    known = {f.name for f in dataclass_fields(PlanetConfig)}
    modules: Dict[str, set] = {}
    drivers: Dict[str, set] = {}
    for module, path in _source_files():
        try:
            with open(path, encoding="utf-8") as handle:
                src = handle.read()
        except OSError:
            continue
        found = set()
        for match in _ATTR_READ.finditer(src):
            if match.group(1) in known:
                found.add(match.group(1))
        for match in _GETATTR_READ.finditer(src):
            if match.group(1) in known:
                found.add(match.group(1))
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
        system = MODULE_SYSTEM.get(module)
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
# Atlas re-runs the whole cascade when it re-simulates, so "cost" here is not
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
        "label": "The whole world",
        "detail": "Reaches the physical simulation, so terrain, climate, water "
                  "and everything downstream of them would come out different. "
                  "This needs a full rebuild.",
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
    "tides_enabled": (
        "moon_mass_lunar", "moon_distance_km", "moon_orbital_period_days",
        "moon_inclination_deg", "tidal_amplification", "max_tidal_range_m",
    ),
    "glaciation_enabled": (
        "glacial_history_strength", "glacial_max_cooling_c",
        "glacial_sheet_reach_km", "glacial_max_erosion_m",
        "glacial_max_deposition_m", "glacial_lake_density",
    ),
    "resource_model_enabled": (
        "resource_abundance", "banded_iron_peak_age_myr",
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
    "build_roads": (
        "road_coarsen", "road_max_link_km", "road_wall_elev_m",
        "pass_min_elev_m", "pass_min_climb_m", "pass_min_separation_km",
    ),
    "build_realms": (
        "realm_max_cost", "wilderness_share", "n_minor_realms",
    ),
    # port_max_coast_km and port_share are deliberately not here. Turning sea
    # lanes off stops the lanes being routed; it does not stop civilization.py
    # deciding which settlements are ports, which those two still control.
    "build_sea_lanes": ("sea_lane_max_km",),
    # draw_graticule is deliberately not a gate over graticule_step_deg. It
    # switches the grid off on the data maps only; Render Studio draws its own
    # graticule layer and reads the step without consulting it. A gate that is
    # true of one renderer and false of another is worse than no gate.
}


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
    ("build_roads", "road_coarsen", "atlas"):
        "Only sets the blur radius of the road overlay, and with roads off "
        "there are no roads to blur.",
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
#: adjective. Every figure here is one Atlas has actually recorded.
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
                    "text": f"Ignored right now: {gate_help} is off.",
                })
            else:
                out.append({
                    "kind": "gated",
                    "text": f"Only used when {gate_help} is on.",
                })

    if field in GATES:
        out.append({
            "kind": "gate",
            "text": "Turning this off makes "
                    f"{len(GATES[field])} other setting"
                    f"{'' if len(GATES[field]) == 1 else 's'} do nothing.",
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
    # --- the planet ---
    "tides_enabled": "Whether the world has a tidal model at all. Off leaves "
                     "every coast with no tidal range.",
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

    # --- tectonics ---
    "n_plates": "How many tectonic plates the lithosphere is broken into. Few "
                "large plates give long simple margins; many give a busy, "
                "crumpled world.",
    "plate_speed_max": "The fastest a plate may drift, in degrees per million "
                       "years. Together with the minimum it sets how violent "
                       "the margins are.",
    "n_cratons": "How many ancient continental nuclei the world starts with. "
                 "This, more than plate count, is what decides how many "
                 "continents there are.",
    "craton_shape_spread": "How much continents differ from one another in "
                           "temperament. 0 makes every landmass the same kind "
                           "of shape; higher lets one come out wildly lobed.",
    "craton_max_latitude_deg": "How near the poles a continental nucleus may "
                               "be seeded. 90 removes the limit. Land still "
                               "reaches roughly a craton radius further "
                               "poleward than this.",
    "continental_base_m": "The height continental crust sits at before any "
                          "mountain building is added.",
    "oceanic_base_m": "The depth ordinary oceanic crust sits at.",
    "abyssal_floor_m": "The depth of the deep abyssal plain, away from ridges "
                       "and trenches.",
    "trench_depth_m": "How deep a subduction trench cuts below the "
                      "surrounding sea floor.",
    "collision_reach_km": "How far inland a continental collision raises "
                          "ground. Wider makes broad plateaux; narrower makes "
                          "a single sharp range.",
    "ridge_reach_km": "How far a mid-ocean ridge's swell spreads either side "
                      "of its axis.",
    "trench_reach_km": "How wide a trench is across.",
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
    "lapse_rate_c_per_km": "How fast the air cools with height. Earth's "
                           "environmental average is about 6.5 °C per "
                           "kilometre. This is the single number that decides "
                           "how cold mountains are.",
    "seasons": "The four season names the year is reported in. Rainfall may be "
               "solved at more points than this and is aggregated back into "
               "these four.",
    "max_wind_ms": "A ceiling on surface wind speed, so a steep pressure "
                   "gradient cannot produce a wind the model cannot justify.",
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
    "erosion_strength": "An overall multiplier on erosion. The separate "
                        "fluvial and hillslope scales sit underneath this.",
    "delta_min_drainage_km2": "How much catchment a river must carry before a "
                              "delta is drawn at its mouth. A delta is only "
                              "drawn where the simulation says one is owed.",
    "lake_min_drainage_km2": "How much catchment must feed a basin before it "
                             "is a lake rather than a damp flat.",
    "lake_min_area_km2": "How large a basin must be to be drawn as a lake at "
                         "all. This is what gives a world a few great lakes "
                         "rather than a rash of puddles.",
    "saltpan_min_depth_m": "How deep a closed basin must be to be a salt pan. "
                           "Much shallower than a lake, because a salt pan is "
                           "shallow by definition.",
    "saltpan_min_drainage_km2": "How much catchment a salt pan needs.",
    "saltpan_evaporative_threshold": "How arid a closed basin must be before "
                                     "it dries to salt rather than holding "
                                     "water.",

    # --- glacial history ---
    "glaciation_enabled": "Whether a cold phase is reconstructed at all. Off "
                          "leaves a world with no glacial erosion, no till and "
                          "no ice-carved lakes.",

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
    "savanna_max_precip_mm": "Above this much annual rain, seasonally dry "
                             "tropics stop being savanna and become forest.",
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
    "name_family_min": "The fewest distinct language families Atlas should "
                       "select for the founding hearths. The available "
                       "family pool and number of hearths can lower this "
                       "floor, while one-family mode fixes it at one.",
    "name_family_max": "The most distinct language families Atlas should "
                       "select for the founding hearths. Related-cluster "
                       "worlds choose within the minimum-to-maximum range; "
                       "varied worlds aim for this ceiling, and explicit "
                       "realm locks may exceed it.",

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
    "build_roads": "Whether roads are routed between settlements at all.",
    "pass_min_elev_m": "How high a road's summit must be before that summit "
                       "counts as a pass worth holding with a keep.",
    "pass_min_climb_m": "How much a road must climb before its summit counts "
                        "as a pass.",
    "pass_min_separation_km": "How far apart keeps on passes must be.",
    "build_sea_lanes": "Whether shipping lanes are routed between ports.",
    "sea_lane_max_km": "The longest single open-water crossing a sea lane may "
                       "make.",

    # --- output ---
    "hillshade_exaggeration": "How much vertical relief is exaggerated in the "
                              "shaded relief. Real terrain shaded truthfully "
                              "reads as flat.",
    "hillshade_azimuth_deg": "Which compass direction the light comes from on "
                             "shaded relief. 315 is the cartographic "
                             "convention of light from the north-west.",
    "draw_graticule": "Whether the latitude and longitude grid is drawn on the "
                      "maps.",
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
}


# ---------------------------------------------------------------------------
# The assembled answer
# ---------------------------------------------------------------------------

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
    }


def describe(preset_config: Optional[PlanetConfig] = None,
             values: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Help for every setting the studio exposes, grouped as the sheet is.

    ``preset_config`` is the configuration the chosen preset resolves to, and
    ``values`` is what the author currently has in the sheet. Both are optional:
    without them the answer is still complete, it simply cannot say which
    values came from where.
    """
    cfg = preset_config or CONFIG
    groups = []
    for group in config_schema(cfg):
        entries = []
        for field in group["fields"]:
            name = field["name"]
            record = help_for(name, note=field.get("note", ""), values=values)
            record["provenance"] = provenance(
                name, field["value"],
                None if values is None else values.get(name))
            entries.append(record)
        groups.append({"id": group["id"], "name": group["name"],
                       "fields": entries})
    return {
        "schema_version": SCHEMA_VERSION,
        "groups": groups,
        "systems": [dict(s) for s in SYSTEMS],
        "costs": [dict(COSTS[k]) for k in
                  ("deep", "late", "presentation", "tooling", "none")],
        "inert": list(inert_fields()),
        "note": "Which systems a setting reaches is measured by reading the "
                "source of every pipeline module, not written down by hand, "
                "so it cannot drift away from the code.",
    }
