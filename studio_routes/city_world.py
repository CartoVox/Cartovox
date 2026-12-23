"""A world's cities seen from the world (Delta V15): names, the place's city, its ground.

- ``POST /api/worlds/{world_id}/city-names`` names a city's features in its
  place's tongue (world/city_names.py); ``POST /api/city-names`` a blank
  city's, in a chosen family or the default one.
- ``GET /api/worlds/{world_id}/places/{place_id}/city`` is what the dossier,
  the maps and Scenes show of a place's city (world/city_world.py).
- ``POST /api/worlds/{world_id}/city-ground`` reads a city's ground from the
  map again, when the author asks.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from studio_routes.parsers import JsonResponse

Body = Mapping[str, Any]
Query = Mapping[str, Sequence[str]]
Context = Mapping[str, Callable[..., Any]]


def _failure(error: Exception) -> JsonResponse:
    if isinstance(error, FileNotFoundError):
        return JsonResponse({'error': str(error)}, 404)
    return JsonResponse({'error': str(error)}, 400)


def post_city_names(_world_id: str, world_dir: str, body: Body, _context: Context) -> JsonResponse:
    from world.city_names import city_names
    try:
        return JsonResponse(city_names(world_dir, str(body.get('place_id') or ''), body.get('features'),
                                       tongue_id=body.get('tongue_id') or None,
                                       region=body.get('region') or None))
    except (FileNotFoundError, ValueError, TypeError, KeyError, OSError) as error:
        return _failure(error)


def post_blank_city_names(body: Body) -> JsonResponse:
    from world.city_names import blank_city_names
    try:
        return JsonResponse(blank_city_names(body.get('features'), seed=body.get('seed', 0),
                                             tongue_id=body.get('tongue_id') or None,
                                             style=body.get('style') or None,
                                             biome=body.get('biome') or None,
                                             temperature=body.get('temperature')))
    except (ValueError, TypeError, KeyError) as error:
        return _failure(error)


def get_place_city(_world_id: str, world_dir: str, _query: Query,
                   params: Mapping[str, str]) -> JsonResponse:
    from world.city_world import place_city
    try:
        return JsonResponse({'city': place_city(world_dir, params['place_id'])})
    except (FileNotFoundError, ValueError, TypeError, KeyError, OSError) as error:
        return _failure(error)


def post_city_ground(world_id: str, world_dir: str, body: Body, _context: Context) -> JsonResponse:
    from world.city_document import CityConflict
    from world.city_world import refresh_ground, restore_ground
    from world.document_lock import DocumentBusy
    try:
        if body.get('restore') is True:
            return JsonResponse(restore_ground(world_dir, str(body.get('place_id') or '')))
        return JsonResponse(refresh_ground(world_dir, world_id, str(body.get('place_id') or ''),
                                           region=body.get('region') or None))
    except (CityConflict, DocumentBusy) as error:
        return JsonResponse({'error': str(error)}, 409)
    except (FileNotFoundError, ValueError, TypeError, KeyError, OSError) as error:
        return _failure(error)
