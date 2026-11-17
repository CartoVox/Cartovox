"""Create's Flat world (experimental) sheet (world/flat_world.py, P1).

``POST /api/flat-world/build`` builds a flat world from the sheet's settings
into the data folder's ``flat-worlds/`` (beside the Library, not in it: a
flat world is not yet a Library world) and answers its summary and its
maps' addresses; ``GET /api/flat-world/map`` serves one of its maps. Only
the newest :data:`KEEP_BUILDS` builds are kept.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import time
from collections.abc import Mapping
from typing import Any

from .parsers import BinaryResponse, JsonResponse, QueryParams

#: The sheet's settings, as the config names them.
SHEET_FIELDS = ("flat_outline", "flat_width_km", "flat_height_km", "flat_edge", "flat_sun",
                "flat_sun_height_km", "flat_sun_reach", "flat_season_swing",
                "flat_wind_turn_deg", "target_land_fraction")
#: Cells for each detail, as a globe grid's width x height.
DETAILS = {"sketch": (360, 180), "quick": (720, 360)}
KEEP_BUILDS = 8
_ID = re.compile(r"^flat-[0-9]+-[0-9]+$")


def flat_root() -> str:
    from world.manager import base_dir
    return os.path.join(base_dir(), "flat-worlds")


def _config(body: Mapping[str, Any]):
    from world.config import PlanetConfig, SETTING_CHOICES, clamp_field
    settings = body.get("settings") if isinstance(body.get("settings"), Mapping) else {}
    values: dict[str, Any] = {}
    for name in SHEET_FIELDS:
        if name not in settings:
            continue
        raw = settings[name]
        if name in SETTING_CHOICES:
            allowed = {key for key, _label in SETTING_CHOICES[name]}
            # A custom outline needs a picture the sheet does not take yet.
            if raw in allowed and raw != "mask":
                values[name] = raw
            continue
        try:
            values[name] = clamp_field(name, float(raw))[0]
        except (TypeError, ValueError):
            continue
    width, height = DETAILS.get(str(body.get("detail") or "sketch"), DETAILS["sketch"])
    try:
        seed = int(body.get("seed"))
    except (TypeError, ValueError):
        seed = int(time.time()) % 100000
    seed = max(0, min(seed, 2 ** 31 - 1))
    return PlanetConfig(world_shape="flat", seed=seed, width=width, height=height, **values)


def _trim(root: str) -> None:
    """Keep only the newest builds."""
    try:
        names = [name for name in os.listdir(root) if _ID.match(name)]
    except OSError:
        return
    names.sort(key=lambda name: os.path.getmtime(os.path.join(root, name)), reverse=True)
    for name in names[KEEP_BUILDS:]:
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def post_flat_world_build(body: Mapping[str, Any]) -> JsonResponse:
    """Build a flat world from the sheet and answer its summary and maps."""
    from world.flat_world import MAPS, build
    from world.ui_text import Text, error_body
    cfg = _config(body)
    root = flat_root()
    identifier = f"flat-{cfg.seed}-{int(time.time() * 1000)}"
    cfg = dataclasses.replace(cfg, out_dir=os.path.join(root, identifier))
    try:
        summary = build(cfg)
    except (ValueError, OSError) as exc:
        shutil.rmtree(cfg.out_dir, ignore_errors=True)
        return JsonResponse(error_body(Text("The flat world could not be built.")), 400)
    _trim(root)
    summary["id"] = identifier
    summary["map_urls"] = {name: f"/api/flat-world/map?id={identifier}&name={name}"
                           for name in MAPS}
    return JsonResponse(summary)


def get_flat_world_map(query: QueryParams):
    """One of a flat world's maps, as PNG."""
    from world.flat_world import MAPS, map_png
    from world.ui_text import Text, error_body
    identifier = (query.get("id") or [""])[0]
    name = (query.get("name") or [""])[0]
    if not _ID.match(identifier) or name not in MAPS:
        return JsonResponse(error_body(Text("No such flat world map.")), 404)
    try:
        data = map_png(os.path.join(flat_root(), identifier), name)
    except OSError:
        return JsonResponse(error_body(Text("No such flat world map.")), 404)
    return BinaryResponse(data, content_type="image/png", cache_control="no-cache")
