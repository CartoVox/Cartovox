"""Shared structure-library HTTP adapters."""
from collections.abc import Callable, Mapping
from typing import Any

from .parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import structure_library as library


def response(action: Callable[[], RouteResponse]) -> RouteResponse:
    try:
        return action()
    except library.Conflict as error:
        return JsonResponse({'error': str(error)}, 409)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def get_structures(query: QueryParams) -> RouteResponse:
    identifier = (query.get('id') or [''])[0]
    return response(lambda: JsonResponse(library.read(identifier) if identifier else library.listing()))


def get_structure_preview(query: QueryParams) -> RouteResponse:
    return response(lambda: BinaryResponse(library.preview((query.get('id') or [''])[0]), content_type='image/png'))


def post_structures(body: Mapping[str, Any]) -> RouteResponse:
    if body.get('action') == 'import':
        return response(lambda: JsonResponse(library.import_entries(body.get('entries'))))
    return response(lambda: JsonResponse({'entry': library.create(body.get('structure'), body.get('tags',''), body.get('source'))},201)
                    if body.get('action') == 'save' else JsonResponse(library.update(body)))
