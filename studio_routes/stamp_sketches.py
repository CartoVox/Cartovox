"""Stamps sketched in CartoVox (world/stamp_sketches.py) over HTTP.

``GET /api/stamp-sketches`` lists the sketched stamps in the author's symbol
packs, the starting shapes and the packs; ``POST /api/stamp-sketches``
keeps a sketch in a pack (``action: save``); ``POST
/api/stamp-sketches/preview`` answers a PNG (as a data address) of the stamp standing on a map
in a look (``sketch``, ``map_style``).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import JsonResponse, QueryParams, RouteResponse
from world import stamp_sketches
from world.ui_text import Text, error_body


def _answer(action) -> RouteResponse:
    try:
        return action()
    except FileNotFoundError as error:
        return JsonResponse(error_body(error), 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def get_stamp_sketches(_query: QueryParams) -> RouteResponse:
    return _answer(lambda: JsonResponse(stamp_sketches.listing()))


def post_stamp_sketches(body: Mapping[str, Any]) -> RouteResponse:
    if body.get("action") == "save":
        return _answer(lambda: JsonResponse(stamp_sketches.save(body), 201))
    return JsonResponse(error_body(Text("Unknown stamp sketch action")), 400)


def post_stamp_sketch_preview(body: Mapping[str, Any]) -> RouteResponse:
    """The preview as a PNG data address: a POST answers JSON."""
    import base64

    def draw() -> JsonResponse:
        picture = stamp_sketches.preview(body.get("sketch"), body.get("map_style"))
        return JsonResponse({"preview": "data:image/png;base64," + base64.b64encode(picture).decode("ascii")})
    return _answer(draw)
