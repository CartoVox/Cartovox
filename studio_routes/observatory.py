"""Saved-world sky reads and explicit authored-scenario saves."""
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse, query_value


def get_observatory(_world_id: str, world_dir: str, query: QueryParams,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.sky_observatory import view
    try:
        return JsonResponse(view(world_dir, **{key:query_value(query,key,default) for key,default in
            [('day','0'),('hour','0'),('lat','0'),('lon','0'),('layer','daylight')]}))
    except FileNotFoundError as exc:
        return JsonResponse({'error':str(exc)},404)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return JsonResponse({'error':str(exc)},400)


def get_eclipse_calendar(_world_id: str, world_dir: str, _query: QueryParams,
                         _params: Mapping[str, str]) -> JsonResponse:
    """The year's eclipses with where each is seen best (world/sky_observatory.py)."""
    from world.sky_observatory import eclipse_calendar
    try:
        return JsonResponse(eclipse_calendar(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_impact_history(_world_id: str, world_dir: str, _query: QueryParams,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The world's impact history (world/impact_history.py): its craters,
    largest first, and their numbers by size and age."""
    from world.impact_history import impact_history
    try:
        return JsonResponse(impact_history(world_dir))
    except (FileNotFoundError, LookupError) as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_planet_comparison(_world_id: str, world_dir: str, _query: QueryParams,
                          _params: Mapping[str, str]) -> JsonResponse:
    """The world beside Earth, figure by figure (world/planet_comparison.py)."""
    from world.planet_comparison import compare
    try:
        return JsonResponse(compare(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_star_chart(_world_id: str, world_dir: str, query: QueryParams,
                   _params: Mapping[str, str]) -> RouteResponse:
    """A printable star chart: a hemisphere, both, or tonight's sky over a place."""
    from world.star_chart import FORMATS, draw
    from world.ui_text import language
    try:
        fmt = (query_value(query, 'format', 'svg') or 'svg').lower()
        kind = query_value(query, 'kind', 'north') or 'north'
        place = None
        if kind == 'tonight':
            place = {key: float(query_value(query, key, '0') or 0) for key in ('lat', 'lon', 'day', 'hour')}
            place['name'] = (query_value(query, 'name', '') or '').strip()[:80]
        body = draw(world_dir, kind, fmt, style=query_value(query, 'style', 'print') or 'print',
                    language=language(query_value(query, 'lang', 'en')), place=place)
        if fmt not in FORMATS:
            raise ValueError('A star chart downloads as SVG, PNG or PDF')
        return BinaryResponse(body, FORMATS[fmt], cache_control='no-store')
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_observatory(_world_id: str, world_dir: str, body: Mapping[str, Any],
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.sky_observatory import StaleSky, save
    try:
        return JsonResponse(save(world_dir,body))
    except StaleSky as exc:
        return JsonResponse({'error':str(exc)},409)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return JsonResponse({'error':str(exc)},400)


def get_constellations(_world_id: str, world_dir: str, _query: QueryParams,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The constellation editor's sky: the author's and the generated one
    (world/sky_constellations.py)."""
    from world.sky_constellations import ConstellationConflict, editor
    from world.ui_text import error_body
    try:
        return JsonResponse(editor(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ConstellationConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_constellations(_world_id: str, world_dir: str, body: Mapping[str, Any],
                         _params: Mapping[str, str]) -> JsonResponse:
    """Keep the author's stars and constellations, or say why not."""
    from world.sky_constellations import ConstellationConflict, save
    from world.ui_text import error_body
    try:
        return JsonResponse(save(world_dir, body))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ConstellationConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
