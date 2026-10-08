"""Saved World-map view reads and revision-checked commands."""
from collections.abc import Mapping
from typing import Any
from studio_routes.parsers import JsonResponse
from world import map_views
from world.map_documents import DocumentConflict


def get_map_views(_world_id: str, world_dir: str, _query: Mapping,
                  _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(map_views.read(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def post_map_views(_world_id: str, world_dir: str, body: Mapping[str, Any],
                   _context: Mapping) -> JsonResponse:
    try:
        return JsonResponse(map_views.change(world_dir, dict(body)))
    except DocumentConflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)
