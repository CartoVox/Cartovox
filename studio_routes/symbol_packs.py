"""Your own symbol packs (world/symbol_packs.py) over HTTP.

``GET /api/symbol-packs`` lists the packs on this computer, or one pack's
pictures with ``id``. ``GET /api/symbol-packs/picture`` answers one picture
(``pack``, ``id``, and ``tint`` for a picture that takes the ground's
colour); ``GET /api/symbol-packs/artwork`` answers it as a sheet's artwork
asset for the painting scatter brush. ``POST /api/symbol-packs`` imports a
pack (``action: import`` with ``zip`` or ``files``), adds pictures to one
(``add``), renames (``rename``) or removes it (``delete``).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import symbol_packs
from world.ui_text import Text, error_body, sidecars


def _first(query: QueryParams, key: str) -> str:
    return (query.get(key) or [""])[0]


def _answer(action: Callable[[], RouteResponse]) -> RouteResponse:
    try:
        return action()
    except FileNotFoundError as error:
        return JsonResponse(error_body(error), 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def get_symbol_packs(query: QueryParams) -> RouteResponse:
    pack = _first(query, "id")
    return _answer(lambda: JsonResponse(symbol_packs.symbols(pack) if pack else symbol_packs.listing()))


def get_symbol_pack_picture(query: QueryParams) -> RouteResponse:
    tint = _first(query, "tint")
    return _answer(lambda: BinaryResponse(
        symbol_packs.picture_bytes(_first(query, "pack"), _first(query, "id"), f"#{tint}" if tint else None),
        content_type="image/png", cache_control="private, max-age=3600"))


def get_symbol_pack_artwork(query: QueryParams) -> RouteResponse:
    return _answer(lambda: JsonResponse({"artwork": symbol_packs.artwork(_first(query, "pack"),
                                                                         _first(query, "id"))}))


def post_symbol_packs(body: Mapping[str, Any]) -> RouteResponse:
    action = body.get("action")
    if action == "import":
        # What was left out, and why, rides with its messages (sayAll).
        return _answer(lambda: JsonResponse(sidecars(symbol_packs.import_pack(dict(body))), 201))
    if action == "add":
        return _answer(lambda: JsonResponse(sidecars(symbol_packs.add_files(body.get("id"), body.get("files")))))
    if action == "rename":
        return _answer(lambda: JsonResponse(symbol_packs.rename(body.get("id"), body.get("name"))))
    if action == "delete":
        return _answer(lambda: JsonResponse(symbol_packs.delete(body.get("id"))))
    return JsonResponse(error_body(Text("Unknown symbol pack action")), 400)
