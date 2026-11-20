"""Read and save an individual personal map sketch layer."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import JsonResponse, query_value
from studio_routes.world_read_common import Query
from world import map_sketches
from world.map_documents import DocumentConflict
from world.ui_text import error_body


def get_map_sketches(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    try:
        return JsonResponse(map_sketches.read(world_dir, query_value(query, "layer", "")))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_map_sketches(_world_id: str, world_dir: str, body: Mapping[str, Any],
                      _context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    try:
        return JsonResponse(map_sketches.save(
            world_dir, body.get("layer"), body.get("revision"), body.get("marks")))
    except DocumentConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
