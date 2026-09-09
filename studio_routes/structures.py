"""Shared structure-library HTTP adapters."""
from .parsers import JsonResponse, BinaryResponse
from world import structure_library as library


def response(action):
    try:
        return action()
    except library.Conflict as error:
        return JsonResponse({'error': str(error)}, 409)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def get_structures(query):
    identifier = (query.get('id') or [''])[0]
    return response(lambda: JsonResponse(library.read(identifier) if identifier else library.listing()))


def get_structure_preview(query):
    return response(lambda: BinaryResponse(library.preview((query.get('id') or [''])[0]), content_type='image/png'))


def post_structures(body):
    return response(lambda: JsonResponse({'entry': library.create(body.get('structure'), body.get('tags',''), body.get('source'))},201)
                    if body.get('action') == 'save' else JsonResponse(library.update(body)))
