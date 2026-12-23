"""Bundled Earth relief for the region picker on Create, and the optional
Real Earth height packs (world/earth_heights.py).

``GET /api/real-earth/heights`` lists the packs with their sizes, what is
installed and any download's progress. ``POST /api/real-earth/heights``
with ``action`` ``download``, ``cancel`` or ``remove`` and ``pack`` (an id)
acts on one; nothing downloads unless the author asks.
"""

from __future__ import annotations

import io
from functools import lru_cache

import numpy as np

from typing import Any, Mapping, TYPE_CHECKING

from studio_routes.parsers import BinaryResponse

if TYPE_CHECKING:
    from studio_routes.parsers import JsonResponse
from studio_routes.world_read_common import Query


def _palette(elevation: np.ndarray) -> np.ndarray:
    """A quiet hypsometric map: sea by depth, land by height, ice by cold
    and altitude, with no labels so a box drawn on it stays the subject."""
    height, width = elevation.shape
    value = np.asarray(elevation, dtype=np.float32)
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    sea = value < 0
    depth = np.clip(-value / 6000.0, 0.0, 1.0)
    rgb[sea] = np.stack([
        28 - 16 * depth[sea],
        (48 - 24 * depth[sea]),
        (86 - 30 * depth[sea]),
    ], axis=-1).clip(0, 255)
    land = ~sea
    top = np.clip(value / 5200.0, 0.0, 1.0)
    green = np.stack([
        74 + 120 * top[land],
        104 + 74 * top[land],
        64 + 40 * top[land],
    ], axis=-1)
    # High ground turns rock and then snow; the polar caps stay pale.
    rock = np.clip((top[land] - 0.42) / 0.58, 0.0, 1.0)[:, None]
    green = green * (1 - rock) + np.array([152.0, 142.0, 128.0]) * rock
    snow = np.clip((top[land] - 0.72) / 0.28, 0.0, 1.0)[:, None]
    green = green * (1 - snow) + np.array([242.0, 244.0, 246.0]) * snow
    rgb[land] = green.clip(0, 255).astype(np.uint8)
    rows = np.abs(np.linspace(90.0, -90.0, height))
    polar = np.clip((rows - 66.0) / 24.0, 0.0, 1.0)[:, None, None]
    rgb = (rgb * (1 - polar) + np.array([238.0, 242.0, 246.0]) * polar).astype(np.uint8)
    return rgb


@lru_cache(maxsize=4)
def _preview(width: int) -> bytes:
    from PIL import Image
    from world.real_earth import BUNDLE, _asset
    with np.load(io.BytesIO(_asset(BUNDLE)), allow_pickle=False) as archive:
        elevation = np.asarray(archive["elevation"])
    rows, cols = elevation.shape
    factor = max(1, int(round(cols / width)))
    sampled = elevation[::factor, ::factor]
    image = Image.fromarray(_palette(sampled), "RGB")
    if image.width != width:
        image = image.resize((width, max(1, width // 2)), Image.Resampling.BILINEAR)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def get_preview(query: Query) -> BinaryResponse:
    """Earth's ground as a small equirectangular PNG for the Real Earth card."""
    from studio_routes.world_read_common import _integer_query
    width = _integer_query(query, "width", "720") or 720
    return BinaryResponse(_preview(max(180, min(1440, width))), "image/png",
                          cache_control="public, max-age=86400")


def get_seasons(query: Query) -> JsonResponse:
    """What an author's seasons make of a Real Earth place, before building:
    ``region`` (a named one, or ``box`` with its four edges) or, for a built
    world, ``lat`` and ``lon``; ``preset``, ``strength`` (a share) and
    ``warmer`` (°C), against Earth's own year."""
    from studio_routes.parsers import JsonResponse
    from world import author_seasons, earth_regions
    from world.ui_text import Text, error_body, sidecars

    def one(name):
        value = query.get(name)
        return value[0] if isinstance(value, (list, tuple)) else value

    def number(name):
        value = one(name)
        if value in (None, ""):
            return None
        try:
            return float(value)
        except ValueError:
            raise ValueError("Enter a number.") from None

    try:
        chosen = {"preset": one("preset") or "earth", "hold": one("hold") or None,
                  "strength": number("strength"), "warmer_c": number("warmer")}
        settings = author_seasons.settings(chosen)
        region = None
        if one("region") not in (None, "", "whole", "earth"):
            region = earth_regions.clean({"region": one("region"), "box": {
                edge: number(edge) for edge in ("west", "east", "south", "north")}})
        at = (number("lat"), number("lon"))
        if None not in at and not (abs(at[0]) <= 90.0 and abs(at[1]) <= 360.0):
            raise ValueError("Enter a number.")
    except ValueError as error:
        return JsonResponse(error_body(error), 400)
    # The whole globe has no one middle: a temperate place everyone can judge.
    lat, lon = ((region["lat"], region["lon"]) if region
                else at if None not in at else (50.0, 10.0))
    seen = author_seasons.measured_preview(lat, lon, settings)
    ground = earth_regions.heights_note(region) if region else None
    pack = None
    if ground:
        from world import earth_heights
        if earth_heights.finest() is None:
            pack = next((row for row in earth_heights.status() if row["quality"] == "1m"
                         and row["published"]), None)
    return JsonResponse(sidecars({
        "meaning": author_seasons.meaning(settings),
        "changed": bool(settings), "reading": seen,
        "ground": ground, "pack": pack}))


def get_heights() -> JsonResponse:
    from studio_routes.parsers import JsonResponse
    from world import earth_heights
    from world.ui_text import sidecars
    return JsonResponse(sidecars({"packs": earth_heights.status()}))


def post_heights(body: Mapping[str, Any]) -> JsonResponse:
    from studio_routes.parsers import JsonResponse
    from world import earth_heights
    from world.ui_text import Text, error_body, sidecars
    actions = {"download": earth_heights.start_download, "cancel": earth_heights.cancel_download,
               "remove": earth_heights.remove}
    action = actions.get(body.get("action") if isinstance(body, dict) else None)
    pack = body.get("pack") if isinstance(body, dict) else None
    if action is None or not isinstance(pack, str):
        return JsonResponse(error_body(Text("Choose a height pack and what to do with it.")), 400)
    try:
        action(pack)
    except (OSError, ValueError) as error:
        return JsonResponse(error_body(error), 400)
    return JsonResponse(sidecars({"packs": earth_heights.status()}))
