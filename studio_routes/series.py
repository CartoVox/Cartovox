"""Series hub (world/series_hub.py) HTTP routes.

``GET /api/series`` lists all series and available worlds.
``POST /api/series`` creates/renames/deletes series, adds/removes worlds, saves
transit diagrams and shared calendar anchors.
``GET /api/series/diagram?id=<id>&format=svg|pdf`` exports the node-and-route diagram.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import series_hub
from world.ui_text import Text, error_body


def _first(query: QueryParams, key: str, default: str = "") -> str:
    return str((query.get(key) or [default])[0] or default)


def _answer(work) -> RouteResponse:
    try:
        return work()
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(Text("Could not read or save series data: {error}", error=str(exc))), 500)


def get_series(_query: QueryParams) -> RouteResponse:
    return _answer(lambda: JsonResponse(series_hub.listing()))


def get_series_diagram(query: QueryParams) -> RouteResponse:
    def serve() -> RouteResponse:
        sid = _first(query, "id")
        fmt = _first(query, "format", "svg").lower()
        if fmt == "pdf":
            return BinaryResponse(series_hub.diagram_pdf(sid), "application/pdf", cache_control="no-store")
        if fmt == "svg":
            return BinaryResponse(series_hub.diagram_svg(sid).encode("utf-8"),
                                  "image/svg+xml; charset=utf-8", cache_control="no-store")
        raise ValueError(Text("Choose SVG or PDF."))
    return _answer(serve)


def post_series(body: Mapping[str, Any]) -> RouteResponse:
    action = str(body.get("action") or "").strip().lower()
    if action == "create":
        return _answer(lambda: JsonResponse(series_hub.create_series(
            body.get("name"), description=body.get("description", ""),
            style=body.get("style", "star_sector"), worlds=body.get("worlds") or (),
        ), 201))
    if action == "rename":
        return _answer(lambda: JsonResponse(series_hub.rename_series(
            body.get("id"), body.get("name"), description=body.get("description"),
            style=body.get("style"),
        )))
    if action == "add_world":
        return _answer(lambda: JsonResponse(series_hub.add_world(body.get("id"), body.get("world_id"))))
    if action == "remove_world":
        return _answer(lambda: JsonResponse(series_hub.remove_world(body.get("id"), body.get("world_id"))))
    if action == "delete":
        return _answer(lambda: JsonResponse(series_hub.delete_series(body.get("id"))))
    if action == "save_diagram":
        return _answer(lambda: JsonResponse(series_hub.save_diagram(
            body.get("id"), style=body.get("style"), positions=body.get("positions"),
            routes=body.get("routes"),
        )))
    if action == "save_anchor":
        return _answer(lambda: JsonResponse(series_hub.save_anchor(body.get("id"), body)))
    if action == "remove_anchor":
        return _answer(lambda: JsonResponse(series_hub.remove_anchor(body.get("id"), body.get("anchor_id"))))
    return JsonResponse(error_body(Text("Unknown series action.")), 400)
