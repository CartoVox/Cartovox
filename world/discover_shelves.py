"""Recipes for the Discover shelves that sit beside the original globe catalogue."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping

SHAPES = {"flat", "region", "disc"}
KINDS = SHAPES | {"city", "ship", "dungeon", "scene", "tabletop", "style"}
SCENE_FILE = re.compile(r"assets/discover/[a-z0-9-]+/scene\.json")


def check_recipe(kind, recipe):
    """Reject recipes that cannot be handed to the named editor."""
    if kind not in KINDS or not isinstance(recipe, Mapping):
        raise ValueError("Unknown Discover shelf or missing recipe")
    if kind == "style":
        from .style_packs import PRESETS, clean_manifest
        valid = recipe.get("preset") in PRESETS or (
            bool(recipe.get("manifest")) and bool(clean_manifest(recipe["manifest"])))
    elif kind in ("scene", "tabletop"):
        valid = SCENE_FILE.fullmatch(str(recipe.get("scene") or ""))
        if kind == "tabletop":
            valid = valid and isinstance(recipe.get("setup"), Mapping)
    else:
        valid = type(recipe.get("seed")) is int and 0 <= recipe["seed"] < (2**48 if kind in {"dungeon", "ship"} else 2**31)
        if kind == "city" and "city" in recipe:
            valid = valid and re.fullmatch(r"assets/discover/[a-z0-9-]+/city\.json", str(recipe["city"]))
        elif kind == "city":
            valid = (valid and recipe.get("water") in {"none", "river", "coast", "island", "lake", "salt"}
                     and recipe.get("farming") in {"temperate", "mediterranean", "tropical", "desert", "steppe", "cold", "forest"}
                     and type(recipe.get("population")) is int and 1 <= recipe["population"] <= 2_000_000)
        elif kind in ("dungeon", "ship"):
            from .site_builder import DUNGEONS, VESSELS
            valid = (valid and recipe.get("kind") in (VESSELS if kind == "ship" else DUNGEONS)
                     and type(recipe.get("variant")) is int and 1 <= recipe["variant"] <= 999999)
        elif kind == "flat":
            valid = valid and recipe.get("detail") in {"quick", "sketch"} and isinstance(recipe.get("settings"), dict)
        else:
            from . import disc_worlds, region_worlds
            if kind == "disc":
                disc_worlds.clean_disc(recipe)
            else:
                region_worlds.clean_size(recipe)
            valid = valid and -90 <= float(recipe["lat"]) <= 90 and -180 <= float(recipe["lon"]) <= 180
    if not valid:
        raise ValueError(f"Invalid {kind} recipe")


def with_build_time(row):
    """Quote the first build, just as Create does. The region cut is chosen later."""
    kind = row.get("kind")
    if kind not in SHAPES:
        return row
    recipe = row["recipe"]
    if kind == "flat":
        from .build_estimate import reference_seconds
        seconds = sum(reference_seconds("generation", recipe["detail"]).values())
    else:
        from . import disc_worlds, region_worlds
        if kind == "disc":
            tier = disc_worlds.host_tier(disc_worlds.clean_disc(recipe))
        else:
            tier = region_worlds.host_tier(region_worlds.clean_size(recipe))
        seconds = region_worlds.host_seconds(tier)
    return {**row, "build_seconds": round(seconds)}


def read_scene(path):
    from .web_assets import WebAssets
    if not SCENE_FILE.fullmatch(path):
        raise ValueError("Invalid Discover scene")
    found = WebAssets.default().read(path)
    if not found:
        raise ValueError("Missing Discover scene")
    return json.loads(found[0])


def use_scene(row, world_id, world_dir):
    from . import scene_projects
    recipe = row["recipe"]
    appearance = read_scene(recipe["scene"])
    scene = scene_projects.create(row["name"], imported_appearance=appearance, link={"world_id": world_id})
    if row["kind"] == "tabletop":
        from .campaign import update_campaigns
        try:
            result = update_campaigns(world_dir, {"action": "create_from_discover", "entry_id": row["id"]})
        except Exception:
            from .windows_safe import remove_tree
            remove_tree(scene_projects.resolve(scene["id"]))
            raise
        from urllib.parse import urlencode
        return {"scene": scene, "url": "/tabletop.html?" + urlencode(
            {"scene": scene["id"], "world_id": world_id, "campaign": result["active_id"]})}
    return {"scene": scene, "url": "/scene-studio.html?scene=" + scene["id"]}
