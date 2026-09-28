"""Shared artwork-library HTTP adapters."""
from collections.abc import Callable, Mapping
from typing import Any

from .parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import artwork_library as library, structure_links


def response(action: Callable[[], RouteResponse]) -> RouteResponse:
    try:
        return action()
    except library.Conflict as error:
        return JsonResponse({'error': str(error)}, 409)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def get_artwork(query: QueryParams) -> RouteResponse:
    identifier = (query.get('id') or [''])[0]
    if identifier and (query.get('originals') or [''])[0] == '1':
        # For a portable archive: the artwork with its original.
        return response(lambda: JsonResponse({**library.read(identifier), 'originals': library.originals_of(identifier)}))
    return response(lambda: JsonResponse(library.read(identifier) if identifier else library.listing()))


def get_artwork_preview(query: QueryParams) -> RouteResponse:
    return response(lambda: BinaryResponse(library.preview((query.get('id') or [''])[0]), content_type='image/png'))


def _originals_from(body: Mapping[str, Any]):
    """Where the map saving the artwork keeps its original, if it said."""
    owner = body.get('owner')
    return structure_links.owner_folder(owner) / 'map_documents' if owner else None


def post_artwork(body: Mapping[str, Any]) -> RouteResponse:
    action = body.get('action')
    if action == 'import':
        return response(lambda: JsonResponse(library.import_entries(body.get('entries'))))
    if action == 'painted':
        # The painted stamp set, drawn here and filed like an import.
        return response(lambda: JsonResponse(library.add_painted(body.get('look'))))
    if action == 'save':
        return response(lambda: JsonResponse({'entry': library.create(body.get('artwork'), body.get('source'),
                                                                      _originals_from(body))}, 201))
    if action == 'adopt':
        # Bring the artwork's original to the map using it.
        return response(lambda: JsonResponse(library.adopt_originals(
            body.get('id'), structure_links.owner_folder(body.get('owner')))))
    return response(lambda: JsonResponse(library.update(body)))
