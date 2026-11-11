"""Read saved geographic evidence and edit portable place shortlists."""
from collections.abc import Mapping
from typing import Any
from studio_routes.parsers import JsonResponse
from world.cell_data import WorldChangedError
from world.map_documents import DocumentConflict
from world import place_finder, place_shortlists
from world.ui_text import Text, error_body


def get_place_finder(_world_id: str, world_dir: str, _query: Mapping, _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(place_finder.catalog(world_dir))
    except WorldChangedError:
        return JsonResponse(error_body(Text("The world changed while reading places. Reload places.")), 409)
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_place_shortlists(_world_id: str, world_dir: str, _query: Mapping, _params: Mapping) -> JsonResponse:
    try:
        return JsonResponse(place_shortlists.read(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def post_place_shortlists(_world_id: str, world_dir: str, body: Mapping[str, Any], _context: Mapping) -> JsonResponse:
    try:
        return JsonResponse(place_shortlists.change(world_dir, dict(body)))
    except DocumentConflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)
