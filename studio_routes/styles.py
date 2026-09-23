"""Shared style-library HTTP adapters."""
from collections.abc import Callable, Mapping
from typing import Any

from .parsers import JsonResponse, QueryParams, RouteResponse
from world import style_library as library


def response(action: Callable[[], RouteResponse]) -> RouteResponse:
    try:
        return action()
    except library.Conflict as error:
        return JsonResponse({'error': str(error)}, 409)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def get_styles(query: QueryParams) -> RouteResponse:
    exporting = (query.get('export') or [''])[0] == '1'
    return response(lambda: JsonResponse(
        library.export_document() if exporting else library.listing()))


def post_styles(body: Mapping[str, Any]) -> RouteResponse:
    action = body.get('action')
    if action == 'save':
        return response(lambda: JsonResponse({'entry': library.create(
            body.get('name'), body.get('values'), body.get('tags', ''))}, 201))
    if action == 'import':
        return response(lambda: JsonResponse({'entries': library.import_document(
            body.get('document'))}, 201))
    return response(lambda: JsonResponse(library.update(body)))
