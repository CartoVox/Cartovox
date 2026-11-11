"""A book map for the manuscript (world/book_map.py).

``GET /api/worlds/<id>/book-map`` answers the map as PNG, TIFF or PDF for
download; with ``save=1`` it saves the PNG as a manuscript figure under
``renders/manuscript/figures`` and answers its path and caption, as the
chapter figures do (world/manuscript/chapter_figures.py). With
``continents=1`` it answers the continents a map may be drawn of instead.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body

FIELDS = ("trim", "dpi", "ink", "page", "labels", "focus", "format", "title", "units", "borders", "roads")


def get_book_map(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> RouteResponse:
    from world import book_map
    from world.ui_text import language
    try:
        if query_flag(query, "continents"):
            return JsonResponse({"continents": book_map.continent_choices(world_dir)})
        request = book_map.clean_request({name: query_value(query, name, None) for name in FIELDS})
        code = language(query_value(query, "lang", "en"))
        if query_flag(query, "save"):
            return JsonResponse(book_map.save_figure(world_dir, request, code))
        return BinaryResponse(book_map.render(world_dir, request, code),
                              book_map.FORMATS[request["format"]], cache_control="no-store")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, LookupError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
