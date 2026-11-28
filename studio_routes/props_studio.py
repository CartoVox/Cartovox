"""The Props Studio (world/props_studio.py).

``GET /api/worlds/<id>/props`` answers a printable prop -- a broadsheet, a
charter, treaty or warrant, a wanted poster, a field plate, a GM screen or
paper standees -- as PNG or PDF. With ``options=1`` it answers what the
studio can print about instead: the world's towns, realms, character pages,
creatures, species and the author's fonts.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body

FIELDS = ("lang", "kind", "paper", "look", "format", "seed", "decree", "place", "realm", "other", "subject", "scope",
          "campaign", "panels", "font", "script", "note", "preview", "characters", "creatures", "banners", "met")


def get_props(_world_id: str, world_dir: str, query: Query, _params: Mapping[str, str]) -> RouteResponse:
    from world import props_studio
    try:
        if query_flag(query, "options"):
            return JsonResponse(props_studio.options(world_dir))
        values = {name: query_value(query, name, None) for name in FIELDS}
        request = props_studio.clean_request({name: value for name, value in values.items() if value is not None})
        body = props_studio.render(world_dir, request)
        kind = "png" if request["preview"] else request["format"]
        return BinaryResponse(body, props_studio.FORMATS[kind], cache_control="no-store")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, LookupError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
