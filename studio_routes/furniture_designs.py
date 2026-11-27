"""The world's own compass roses and borders (world/furniture_designs.py):
read, saved whole by the Compass and border designer, and previewed from
the very shapes a sheet draws."""
import json
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, query_value
from world import furniture_designs
from world.ui_text import error_body


def get_furniture_designs(_world_id: str, world_dir: str, _query: Mapping,
                          _params: Mapping) -> JsonResponse:
    return JsonResponse(furniture_designs.read(world_dir))


def get_furniture_design_preview(_world_id: str, _world_dir: str, query: Mapping,
                                 _params: Mapping) -> BinaryResponse | JsonResponse:
    """One design as SVG: ``kind`` (compass or border) and ``params``, its
    choices as JSON."""
    try:
        raw = query_value(query, "params", "") or "{}"
        if len(raw) > 4000:
            raise ValueError("the design's choices are too long")
        svg = furniture_designs.preview_svg(query_value(query, "kind", "compass") or "compass", json.loads(raw))
        return BinaryResponse(svg.encode("utf-8"), "image/svg+xml", cache_control="no-store")
    except (ValueError, TypeError) as error:
        return JsonResponse(error_body(error), 400)


def patch_furniture_designs(_world_id: str, world_dir: str, body: Mapping[str, Any],
                            _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(furniture_designs.save(world_dir, body.get("designs")))
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse(error_body(error), 400)
