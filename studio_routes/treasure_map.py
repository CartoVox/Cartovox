"""A treasure map handout (world/treasure_map.py).

``GET /api/worlds/<id>/treasure-map`` answers the map as PNG or PDF for
download. With ``spots=1`` it answers what a map can mark instead: the
landmarks overlay's hoards and the named places.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body

FIELDS = ("site", "lat", "lon", "style", "edges", "stains", "script", "players", "format", "seed")


def get_treasure_map(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    from world import treasure_map
    try:
        if query_flag(query, "spots"):
            return JsonResponse(treasure_map.spots(world_dir))
        values = {name: query_value(query, name, None) for name in FIELDS}
        request = treasure_map.clean_request({name: value for name, value in values.items() if value is not None})
        return BinaryResponse(treasure_map.render(world_dir, request), treasure_map.FORMATS[request["format"]],
                              cache_control="no-store")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, LookupError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
