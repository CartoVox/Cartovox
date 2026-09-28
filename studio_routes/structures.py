"""Shared structure-library HTTP adapters."""
from collections.abc import Callable, Mapping
from typing import Any

from .parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse
from world import structure_library as library, structure_links as links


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
    if identifier and (query.get('originals') or [''])[0] == '1':
        # For a portable archive: the entry with its artwork's originals.
        return response(lambda: JsonResponse({**library.read(identifier), 'originals': library.originals_of(identifier)}))
    return response(lambda: JsonResponse(library.read(identifier) if identifier else library.listing()))


def get_structure_preview(query: QueryParams) -> RouteResponse:
    return response(lambda: BinaryResponse(library.preview((query.get('id') or [''])[0]), content_type='image/png'))


def _originals_from(body: Mapping[str, Any]):
    """Where the map saving a structure keeps its artwork originals, if it said."""
    owner = body.get('owner')
    return links.owner_folder(owner) / 'map_documents' if owner else None


def post_structures(body: Mapping[str, Any]) -> RouteResponse:
    action = body.get('action')
    if action == 'import':
        return response(lambda: JsonResponse(library.import_entries(body.get('entries'))))
    if action == 'save':
        return response(lambda: JsonResponse({'entry': library.create(
            body.get('structure'), body.get('tags', ''), body.get('source'), _originals_from(body))}, 201))
    if action == 'replace':
        return response(lambda: JsonResponse(library.update({**body, 'originals_from': _originals_from(body)})))
    # Linked copies (C-19): bring a structure's originals to the map placing
    # it, list and update the saved maps that hold copies, and undo that.
    if action == 'adopt':
        return response(lambda: JsonResponse(library.adopt_originals(body.get('id'), links.owner_folder(body.get('owner')))))
    if action == 'usage':
        return response(lambda: JsonResponse({'maps': links.usage(library.metadata(body.get('id'))['id'],
                                                                  body.get('digest'), body.get('skip'))}))
    if action == 'update-copies':
        return response(lambda: JsonResponse(links.update_everywhere(library.metadata(body.get('id'))['id'],
                                                                     body.get('skip'))))
    if action == 'undo-copies':
        return response(lambda: JsonResponse(links.undo_everywhere(body.get('changes'))))
    return response(lambda: JsonResponse(library.update(body)))
