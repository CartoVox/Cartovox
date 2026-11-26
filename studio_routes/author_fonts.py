"""Your own fonts (world/author_fonts.py) over HTTP.

``GET /api/fonts`` lists the imported fonts on this computer.
``GET /api/fonts/file?id=<id>`` serves one font file (``.ttf`` or ``.otf``)
for live browser preview and manuscript/map rendering.
``POST /api/fonts`` imports a font, renames one, or removes it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import author_fonts
from world.ui_text import Text, error_body


def _first(query: QueryParams, key: str) -> str:
    return str((query.get(key) or [""])[0] or "")


def _answer(work) -> RouteResponse:
    try:
        return work()
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(Text("Could not read or save your fonts: {error}", error=str(exc))), 500)


def get_fonts(_query: QueryParams) -> RouteResponse:
    return _answer(lambda: JsonResponse(author_fonts.listing()))


def get_font_file(query: QueryParams) -> RouteResponse:
    def serve() -> BinaryResponse:
        data, content_type = author_fonts.font_bytes(_first(query, "id"))
        return BinaryResponse(data, content_type=content_type, cache_control="private, max-age=3600")
    return _answer(serve)


def post_fonts(body: Mapping[str, Any]) -> RouteResponse:
    action = str(body.get("action") or "").strip().lower()
    if action == "import":
        return _answer(lambda: JsonResponse(author_fonts.import_font(dict(body)), 201))
    if action == "rename":
        return _answer(lambda: JsonResponse(author_fonts.rename(body.get("id"), body.get("name"))))
    if action == "delete":
        return _answer(lambda: JsonResponse(author_fonts.delete(body.get("id"))))
    return JsonResponse(error_body(Text("Unknown fonts action.")), 400)
