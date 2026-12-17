"""Recipe-aware names for newly created projects; saved names stay put."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

from .config import OPTIONAL_SAVED_DEFAULTS
from .manifest import load_manifest, update_manifest


#: Settings that arrived after worlds were named, left out of the key while
#: they hold their defaults so a world that leaves them alone is named as it
#: was before them: where a disc's warm and cold rings fall
#: (world/disc_shape.py climate_lat_deg), and rings and a second star
#: (world/planetary_system.py). A new PlanetConfig field belongs here too, or
#: every world is renamed (tests/test_creation_names.py pins the key).
LATER_DEFAULTS = {**OPTIONAL_SAVED_DEFAULTS, "disc_warm_ring_deg": 90.0, "disc_climate_scale": 1.0,
                  "disc_cold_ring_deg": 0.0,
                  "disc_faces": 1, "disc_face_light": "flip", "disc_flip_lean_deg": 40.0,
                  "rings_enabled": False, "ring_inner_radii": 1.5,
                  "ring_outer_radii": 2.4, "ring_tilt_deg": 0.0,
                  "ring_optical_depth": 0.6, "ring_colour": "#d9c9a3",
                  "star_system": "single", "companion_mass_solar": 0.6,
                  "companion_luminosity_solar": 0.1, "binary_separation_au": 0.15,
                  "companion_distance_au": 40.0, "companion_longitude_deg": 120.0,
                  "ring_rim_sea_percent": 0.0, "ring_rim_height_m": 1500.0,
                  "ring_landform": "continental", "ring_sectors": 4,
                  "ring_pattern_strength": 0.75, "ring_screens": 1,
                  "ring_daylight": 0.5, "generated_languages": True,
                  "ring_spill_mountains": False, "ring_transit_kmh": 600.0, "ring_air_holder": "walls",
                  "ring_light_source": "central", "ring_spin_hours": 0.0, "ring_radius_km": 0.0,
                  "ring_physics_note": "", "ring_globe": "", "ring_inclination_deg": 0.0,
                  "ring_node_deg": 0.0, "ring_globe_mode": "great_circle", "ring_globe_phase_deg": 0.0,
                  "ring_globe_land_mode": "exact", "ring_lamp_offset_deg": 0.0, "ring_lamp_swing_deg": 0.0,
                  "torus_major_km": 6000.0, "torus_minor_km": 2000.0,
                  "torus_density_gcc": 5.5, "torus_spin_hours": 0.0, "torus_landform": "continental",
                  "torus_pattern_strength": 0.75, "torus_physics_note": "", "torus_tube_scale": 1.0,
                  "runaway_greenhouse": False, "runaway_greenhouse_stage": "steam",
                  "continent_size_grading": 1.0, "island_limit": -1,
                  "craton_min_latitude_deg": 0.0, "region_wind": ()}


def recipe_key(config, *, brief=None, nation_brief=None, tectonic_intent=None,
               terrain_bytes=None, foundation_path="") -> str:
    # Presentation, output paths and machine budgets cannot name a planet.
    fields = dataclasses.asdict(config)
    output = False
    physical = {}
    for name, value in fields.items():
        if name == "out_dir":
            output = True
        if name in LATER_DEFAULTS and value == LATER_DEFAULTS[name]:
            continue
        # These simulation switches live beside rendering settings in config.
        simulation_switch = name in {
            "biome_vocabulary", "extensions_enabled", "use_domestication_hearths"}
        if ((not output or simulation_switch)
                and not name.endswith("_path")):
            physical[name] = value
    brief = dict(brief or {})
    if not brief.get("mountain_guide"):
        # A brief that marks no mountains names its world as it did before
        # briefs could mark them.
        brief.pop("mountain_guide", None)
    source = {"config": physical, "brief": brief,
              "peoples": nation_brief or {}, "tectonics": tectonic_intent or {}}
    if terrain_bytes:
        source["terrain"] = hashlib.sha256(terrain_bytes).hexdigest()
    if foundation_path:
        source["foundation"] = hashlib.sha256(Path(foundation_path).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()[:24]


def reserve_generated_name(world_dir: str, suggested: str) -> str:
    """Disambiguate automatic Library names before maps and lore are written.

    Studio generation jobs run exclusively. Reserve on the manifest so the
    next queued build sees this name, including an unfinished project.
    Author-supplied names do not pass through this function.
    """
    directory = Path(world_dir)
    occupied = set()
    for path in directory.parent.glob("*/world.json"):
        if path.parent == directory:
            continue
        manifest = load_manifest(str(path.parent)) or {}
        occupied.add(str(manifest.get("name") or "").strip().casefold())
    name, number = suggested, 2
    while name.casefold() in occupied:
        name = f"{suggested} {number}"
        number += 1
    update_manifest(world_dir, {"name": name})
    return name
