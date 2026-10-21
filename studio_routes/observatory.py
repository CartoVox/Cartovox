"""Saved-world sky reads and explicit authored-scenario saves."""
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import JsonResponse, QueryParams, query_value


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


def patch_observatory(_world_id: str, world_dir: str, body: Mapping[str, Any],
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.sky_observatory import save, revision
    try:
        if body.get('revision') != revision(world_dir):
            return JsonResponse({'error':'Sky inputs changed; reopen the explorer before saving'},409)
        return JsonResponse(save(world_dir,body))
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return JsonResponse({'error':str(exc)},400)
