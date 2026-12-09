"""Real Earth's map picture and the finer-data offer (K5b).

* ``GET /api/real-earth/preview``: Earth's 0.25° ground as a small
  equirectangular picture, for the box an author draws on the Real Earth
  card. Bundled data only; no network.
* ``GET …/region-maps/{id}/earth-tiles``: what the finer 15 arc-second
  offer would fetch for one region, and what is already cached
  (world/earth_tiles.py). Reads the cache and manifest only.
* ``POST …/region-maps/{id}/earth-tiles`` (studio_routes/jobs.py): start
  the explicit download job.
"""

from __future__ import annotations

import io
import threading
from collections.abc import Mapping

import numpy as np

from studio_routes.parsers import BinaryResponse, JsonResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body, Text

_PREVIEW_LOCK = threading.Lock()
_PREVIEWS = {}


def _palette(elevation: np.ndarray) -> np.ndarray:
    """A quiet hypsometric map: sea by depth, land by height, ice by cold
    and altitude, with no labels so a box drawn on it stays the subject."""
    height, width = elevation.shape
    value = np.asarray(elevation, dtype=np.float32)
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    sea = value < 0
    depth = np.clip(-value / 6000.0, 0.0, 1.0)
    rgb[sea] = np.stack([
        (28 - 16 * depth[sea]) * 255 / 255,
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


def _preview(width: int) -> bytes:
    width = max(180, min(1440, int(width)))
    with _PREVIEW_LOCK:
        if width in _PREVIEWS:
            return _PREVIEWS[width]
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
    body = out.getvalue()
    with _PREVIEW_LOCK:
        _PREVIEWS[width] = body
    return body


def get_preview(query: Query) -> BinaryResponse:
    """Earth's ground as a small equirectangular PNG for the Real Earth card."""
    from studio_routes.world_read_common import _integer_query
    width = _integer_query(query, "width", "720") or 720
    return BinaryResponse(_preview(width), "image/png",
                          cache_control="public, max-age=86400")


def _region(world_dir: str, query: Query) -> tuple:
    from world.region_maps import read_spec
    rid = str(query_value(query, "region", "") or "")
    spec = read_spec(world_dir, rid)
    return spec


def real_earth(world_dir: str) -> str:
    from world.manifest import read_json
    raw = read_json(f"{world_dir}/world_config.json", {}) or {}
    return str(raw.get("real_earth") or "")


def get_region_earth_tiles(_world_id: str, world_dir: str, query: Query
                           ) -> JsonResponse:
    """The finer Earth data offer for one region: tiles, size and cache."""
    from world import earth_tiles
    try:
        if not real_earth(world_dir):
            return JsonResponse({**error_body(Text(
                "Only worlds built on Real Earth have finer Earth data to download.")),
                "reason": "not_real_earth"}, 409)
        spec = _region(world_dir, query)
        found = earth_tiles.status(earth_tiles.bounds_for_spec(spec))
        return JsonResponse({**found, "region": spec.get("id")})
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except (OSError, earth_tiles.EarthTilesError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def region_earth_tiles(world_dir: str, spec: Mapping) -> Mapping | None:
    """A card's own offer, read when the world is Real Earth; None otherwise."""
    from world import earth_tiles
    try:
        if not real_earth(world_dir):
            return None
        return earth_tiles.status(earth_tiles.bounds_for_spec(spec))
    except (OSError, earth_tiles.EarthTilesError, ValueError, TypeError):
        return None
