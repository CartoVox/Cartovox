"""Validated per-world measurement reads and revision-safe saves."""
from collections.abc import Mapping
from typing import Any
from studio_routes.parsers import JsonResponse
from world import map_measurements
from world.document_lock import DocumentBusy
from world.map_documents import DocumentConflict


def get_map_measurements(_world_id: str, world_dir: str, _query: Mapping,
                         _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(map_measurements.read(world_dir))
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse({'error': str(error)}, 400)


def patch_map_measurements(_world_id: str, world_dir: str, body: Mapping[str, Any],
                           _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(map_measurements.save(world_dir, dict(body)))
    except (DocumentBusy, DocumentConflict) as error:
        return JsonResponse({'error': str(error)}, 409)
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse({'error': str(error)}, 400)
