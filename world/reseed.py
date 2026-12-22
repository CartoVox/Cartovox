"""Build a saved world again from the same inputs with a different seed.

Replicate loads a world's recipe onto the Create sheet and asks the author to
confirm the foundation coastline again, because a recipe may have come from
another machine. A reseed happens on the machine that holds the world: the
prepared foundation, its class raster and its confirmed interpretation are
already in the world folder, byte for byte what the last build used, so they
go straight into the next build without a second confirmation.

Three scopes decide which seed moves:

* ``world`` -- the world seed. Everything the seed decides changes: the
  relief borrowed inside a coastline mask, any generated land beyond the
  placed map, climate detail, rivers, hearths, names and lore.
* ``story`` -- only the story seed (``story_seed``). The land, climate and
  rivers are rebuilt from the saved settings; places of power, names and lore are drawn again.
* ``terrain`` -- the world seed moves while the story seed stays where it
  was, so names and lore draw from the same stream as far as the new land
  allows.

The plan is a description plus the exact inputs a generation job needs. It
never writes into the source world.
"""
from __future__ import annotations

import os
import secrets
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .manifest import read_json
from .world_recipe import _find_file, build_recipe

SCOPES = ("world", "story", "terrain")
MAX_SEED = 2 ** 31 - 1


def random_seed(avoid: Optional[int] = None) -> int:
    """A fresh seed in the studio's range, never the one being replaced."""
    while True:
        candidate = secrets.randbelow(MAX_SEED - 1) + 1
        if candidate != avoid:
            return candidate


def _guide_files(world_dir: str) -> List[Tuple[str, bytes]]:
    """The guide layers' and combined-map sections' originals in a world
    folder, as (name, bytes)."""
    from .import_guides import GUIDE_KINDS
    found = []
    for kind in GUIDE_KINDS:
        path = _find_file(world_dir, f"source_guide_{kind}")
        if path is not None:
            with open(path, "rb") as handle:
                found.append((os.path.basename(path), handle.read()))
    # The map files a combined picture was made from (world/import_mosaic.py).
    try:
        names = sorted(os.listdir(world_dir))
    except OSError:
        names = []
    for name in names:
        if name.startswith("source_section_"):
            with open(os.path.join(world_dir, name), "rb") as handle:
                found.append((name, handle.read()))
    return found


def _terrain_from_world(world_dir: str, saved: Mapping[str, Any],
                        ) -> Optional[Dict[str, Any]]:
    """The prepared foundation exactly as the last build used it."""
    if not str(saved.get("terrain_heightmap_path") or ""):
        return None
    prepared = _find_file(world_dir, "source_heightfield")
    if prepared is None:
        candidate = os.path.join(world_dir, "source_terrain_snapshot.npz")
        if os.path.isfile(candidate):
            prepared = candidate
    if prepared is None:
        raise ValueError(
            "This world was built on an imported map, but the prepared "
            "foundation is no longer in its folder. Replicate it instead "
            "and choose the map again.")
    with open(prepared, "rb") as handle:
        prepared_bytes = handle.read()
    # The author's original picture can be a gigabyte; the build copies it
    # into the new world from its path (job_runners._write_or_copy), so it
    # is never read into the server here.
    original = _find_file(world_dir, "source_map_original")
    original_name = os.path.basename(original) if original is not None else ""
    from .map_intent import load_sidecar, sidecar_path
    sidecar = load_sidecar(sidecar_path(prepared))
    report = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), None)
    if not isinstance(report, Mapping):
        # A world generated from the command line has no workshop report;
        # the saved configuration still says how the file was read.
        report = {
            "schema_version": 0,
            "source_filename": os.path.basename(prepared),
            "using_kind": str(saved.get("terrain_image_mode") or "auto"),
            "note": "Prepared foundation reused without a workshop report.",
        }
    report = dict(report)
    # The new world hands the drawing's roads and rivers to its own edits
    # again (world/recipe_roads.py, world/recipe_rivers.py); they were this
    # world's, not that one's.
    from .recipe_roads import ADOPTED
    from .recipe_rivers import ADOPTED as RIVERS_ADOPTED
    from .recipe_coasts import ADOPTED as COASTS_ADOPTED, SOURCES as COAST_SOURCES
    for part in ("drawn_canvas", "map_rivers"):
        if isinstance(report.get(part), Mapping):
            report[part] = {key: value for key, value in report[part].items()
                            if key not in (ADOPTED, RIVERS_ADOPTED, COASTS_ADOPTED, COAST_SOURCES)}
    completion = dict(report.get("world_completion") or {})
    completion.setdefault("enabled", bool(saved.get("terrain_complete_world")))
    completion.setdefault("fill", str(saved.get("terrain_completion_fill", "generated")))
    report["world_completion"] = completion
    from .tectonic_guide import load_sidecar as load_plates
    plate_guide = load_plates(prepared)
    if "tectonic" in ((report.get("guides") or {}).get("layers") or {}) and plate_guide is None:
        raise ValueError("This world's confirmed tectonic guide archive is missing; restore it from a project backup.")
    return {
        "bytes": prepared_bytes,
        "filename": os.path.basename(prepared),
        "source_bytes": original if original is not None else prepared_bytes,
        "source_filename": original_name or ("source_map_original" + os.path.splitext(prepared)[1]),
        "preparation": {
            "terrain_image_mode": str(saved.get("terrain_image_mode") or "auto"),
            "terrain_sea_level_fraction": float(
                saved.get("terrain_sea_level_fraction", 0.5) or 0.5),
            # The water line was settled when this world was first built.
            # Reading it again from the archived sheet could move a coastline
            # the author has been working on since.
            "terrain_sea_level_auto": False,
            "class_index": sidecar["class_index"] if sidecar else None,
            # A Köppen guide's zones keep their own names in the raster.
            "class_ids": sidecar["class_ids"] if sidecar else None,
            # Biomes painted on the drawing canvas.
            **({"biome_author": sidecar["biome_author"]}
               if sidecar and sidecar.get("biome_author") is not None else {}),
            # Kept heights and followed biomes hold through a reseed.
            "class_flags": (sidecar or {}).get("flags") or {},
            "guide_files": _guide_files(world_dir),
            **({"tectonic_guide": plate_guide} if plate_guide is not None else {}),
            "report": report,
        },
        "drawn": isinstance(report.get("drawn_canvas"), Mapping),
        "readable": bool(((report.get("reading") or {}) or {}).get("readable")),
        "completed": bool(completion.get("enabled")),
        "categorical": str(saved.get("terrain_image_mode") or "") in (
            "land-water", "colour-map", "transparent-mask", "contour-map"),
        "kind": str(report.get("using_kind") or saved.get("terrain_image_mode") or ""),
    }


def _keeps(recipe: Mapping[str, Any], terrain: Optional[Mapping[str, Any]],
           scope: str) -> List[str]:
    keeps: List[str] = []
    if terrain:
        keeps.append("the coastline you confirmed"
                     + (" and the cover you painted" if terrain["drawn"] and terrain["readable"]
                        else " and the classes read from its colours" if terrain["readable"]
                        else ""))
        drawn = (terrain["preparation"]["report"].get("drawn_canvas") or {})
        drawn_parts = [label for key, label in (
            ("river_count", "rivers"), ("label_count", "labels"),
            ("realm_count", "borders"), ("city_count", "cities"),
            ("road_count", "roads"), ("sea_lane_count", "sea lanes")) if drawn.get(key)]
        if drawn_parts:
            keeps.append("your drawn " + ", ".join(drawn_parts))
        if terrain["completed"]:
            keeps.append("where the map sits on the planet")
        if scope == "story":
            keeps.append("the saved physical seed and simulation settings")
    elif scope == "story":
        keeps.append("the saved physical seed and simulation settings")
    keeps.append(f"the {recipe.get('preset') or 'balanced'} preset")
    count = len(recipe.get("overrides") or {})
    if count:
        keeps.append(f"{count} changed setting{'s' if count != 1 else ''}")
    if recipe.get("brief"):
        keeps.append("the World Brief")
    realms = len((recipe.get("nation_brief") or {}).get("realms") or [])
    if realms:
        keeps.append(f"the realm roster of {realms} realm{'s' if realms != 1 else ''}")
    if recipe.get("tectonic_intent"):
        keeps.append("the tectonic intent")
    return keeps


def _changes(terrain: Optional[Mapping[str, Any]], scope: str) -> List[str]:
    if scope == "story":
        return ["places of power", "every name", "realms, cultures and lore",
                "city plans"]
    land: List[str] = []
    if terrain:
        if terrain["categorical"]:
            land.append("the relief inside your coastline")
        if terrain["completed"]:
            land.append("the generated land beyond your map")
        if not land:
            land.append("the fine detail of the relief")
    else:
        land.append("the continents and their relief")
    land += ["climate detail", "rivers and lakes", "hearths and realms"]
    if scope == "terrain":
        land.append("names and lore only as far as the new land forces them")
    else:
        land += ["every name", "lore"]
    return land


def plan_reseed(world_dir: str, *, seed: Optional[int] = None,
                scope: str = "world") -> Dict[str, Any]:
    """Everything a generation needs to rebuild this world under a new seed."""
    scope = str(scope or "world")
    if scope not in SCOPES:
        raise ValueError("scope must be world, story or terrain")
    recipe = build_recipe(world_dir, embed_terrain=False)
    if recipe.get("geologic_history_id"):
        raise ValueError(
            "This world was promoted from a deep-time history, which a "
            "reseed cannot carry. Replicate it instead.")
    old_seed = recipe.get("seed")
    if not isinstance(old_seed, int):
        raise ValueError(
            "This world does not record the seed it was built with, so it "
            "cannot be reseeded.")
    saved = recipe.get("resolved_config") or {}
    if not saved:
        raise ValueError("This world has no saved simulation settings. Replicate it instead.")
    edits = read_json(os.path.join(world_dir, "overrides.json"), {})
    edits = dict(edits) if isinstance(edits, Mapping) else {}
    # The roads, rivers and exact coasts the drawing or the imported map
    # brought are edits only because the build put them there; the reseeded world lays them
    # again from the same recipe.
    from .recipe_roads import is_recipe_road
    from .recipe_rivers import is_recipe_river
    from .recipe_coasts import is_recipe_coast
    edits["feature_removals"] = [operation for operation in edits.get("feature_removals") or []
                                 if not (is_recipe_road(operation) or is_recipe_river(operation))]
    edits["elevation_nudges"] = [operation for operation in edits.get("elevation_nudges") or []
                                 if not is_recipe_coast(operation)]
    if any(edits.get(key) for key in ("elevation_nudges", "feature_removals", "custom_pois", "flat_sculpt")):
        raise ValueError(
            "This world has sculpt or feature edits that reseeding cannot replay. "
            "Reseed an unedited revision or use Replicate to choose a new foundation. "
            "The source world and its edits are unchanged.")
    overrides = dict(recipe.get("overrides") or {})
    old_story = saved.get("story_seed", overrides.get("story_seed", -1))
    try:
        old_story = int(old_story)
    except (TypeError, ValueError):
        old_story = -1
    if old_story < 0:
        old_story = old_seed
    if seed is not None:
        seed = int(seed)
        if not 0 <= seed <= MAX_SEED:
            raise ValueError(f"seed must be between 0 and {MAX_SEED}")
    replaced = old_story if scope == "story" else old_seed
    new_seed = seed if seed is not None else random_seed(avoid=replaced)
    if scope == "world":
        world_seed = new_seed
        overrides.pop("story_seed", None)
        story_seed = -1
    elif scope == "story":
        world_seed = old_seed
        overrides["story_seed"] = new_seed
        story_seed = new_seed
    else:
        world_seed = new_seed
        overrides["story_seed"] = old_story
        story_seed = old_story
    resolved_config = dict(saved, seed=world_seed, story_seed=story_seed)
    terrain = _terrain_from_world(world_dir, saved)
    source = dict(recipe.get("source_world") or {})
    lineage = {
        "kind": "reseed",
        "scope": scope,
        "source_world_id": source.get("id"),
        "source_world_name": source.get("name"),
        "source_seed": old_seed,
        "source_story_seed": old_story,
        "seed": world_seed,
        "story_seed": story_seed,
    }
    if terrain:
        report = dict(terrain["preparation"]["report"])
        report["reseeded_from"] = dict(lineage)
        terrain["preparation"]["report"] = report
    keeps = _keeps(recipe, terrain, scope)
    changes = _changes(terrain, scope)
    return {
        "scope": scope,
        "seed": world_seed,
        "story_seed": story_seed,
        "source": {"id": source.get("id"), "name": source.get("name"),
                   "seed": old_seed, "story_seed": old_story},
        "preset": str(recipe.get("preset") or "balanced"),
        "tier": str(recipe.get("tier") or "full"),
        "atlas": bool(recipe.get("atlas", True)),
        # A saved record keeps nulls for options that were never chosen; the
        # request normaliser treats a present null as a bad value.
        "atlas_options": {key: value for key, value
                          in (recipe.get("atlas_options") or {}).items()
                          if value is not None},
        "overrides": overrides,
        "resolved_config": resolved_config,
        "brief": recipe.get("brief"),
        "nation_brief": recipe.get("nation_brief"),
        "tectonic_intent": recipe.get("tectonic_intent"),
        "terrain": terrain,
        "lineage": lineage,
        "keeps": keeps,
        "changes": changes,
        "summary": (
            f"Builds a new world beside {source.get('name') or 'this one'} "
            + (f"with story seed {new_seed} using the saved physical settings"
               if scope == "story" else
               f"with seed {new_seed}"
               + (" and the same story seed" if scope == "terrain" else ""))
            + ". Keeps " + ", ".join(keeps) + ". Changes "
            + ", ".join(changes) + ". Physical simulation is rebuilt; model updates can change the result. The source world is untouched."),
    }


def public_plan(plan: Mapping[str, Any]) -> Dict[str, Any]:
    """The plan without the foundation bytes, for a browser."""
    terrain = plan.get("terrain")
    return {
        key: value for key, value in plan.items() if key not in {"terrain", "resolved_config"}
    } | {
        "terrain": None if not terrain else {
            "filename": terrain["filename"],
            "source_filename": terrain["source_filename"],
            "kind": terrain["kind"],
            "drawn": terrain["drawn"],
            "readable": terrain["readable"],
            "completed": terrain["completed"],
            "has_classes": terrain["preparation"]["class_index"] is not None,
        },
    }
