"""Validated per-world measurement reads and revision-safe saves, and the
instruments that read the ground along a measurement: its profile and what
a tower on it sees."""
from collections.abc import Mapping
from typing import Any
from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from world import map_measurements
from world.document_lock import DocumentBusy
from world.map_documents import DocumentConflict
from world.ui_text import error_body

#: The chart formats a profile downloads as, with their content types.
PROFILE_TYPES = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf"}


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


def _flag(query: Mapping, name: str) -> bool:
    return str(query_value(query, name, "") or "").lower() in ("1", "true", "yes", "on")


def _failed(error: BaseException) -> JsonResponse:
    from world.ui_text import error_body
    return JsonResponse(error_body(error), 404 if isinstance(error, FileNotFoundError) else 400)


def get_terrain_profile(_world_id: str, world_dir: str, query: Mapping,
                        _params: Mapping) -> RouteResponse:
    """The ground along a measured line (world/terrain_profile.py): its
    reading as JSON, or with ``format`` its chart as SVG, PNG or PDF."""
    from world import terrain_profile
    from world.ui_text import language
    try:
        reading = terrain_profile.profile(world_dir, query_value(query, "path", "") or "")
        fmt = (query_value(query, "format", "json") or "json").lower()
        if fmt == "json":
            return JsonResponse(reading)
        if fmt not in PROFILE_TYPES:
            raise ValueError("A profile downloads as SVG, PNG or PDF")
        title = " ".join(str(query_value(query, "title", "") or "").split())[:120]
        body = terrain_profile.chart(
            reading, fmt=fmt, exaggeration=query_value(query, "exaggeration", ""),
            title=title, language=language(query_value(query, "lang", "en")))
        return BinaryResponse(body, PROFILE_TYPES[fmt], cache_control="no-store")
    except (OSError, ValueError, TypeError) as error:
        return _failed(error)


def get_cutaway_block(_world_id: str, world_dir: str, query: Mapping,
                      _params: Mapping) -> RouteResponse:
    """A block diagram of the ground under a measured line or box
    (world/cutaway.py): what it shows as JSON, or with ``format`` the
    drawing as SVG, PNG or PDF, at a depth, exaggeration and set of layers."""
    from world import cutaway
    from world.ui_text import Text, language
    try:
        reading = cutaway.read_block(world_dir, query_value(query, "path", "") or "",
                                     closed=_flag(query, "closed"))
        fmt = (query_value(query, "format", "json") or "json").lower()
        if fmt == "json":
            return JsonResponse(cutaway.describe(reading))
        if fmt not in PROFILE_TYPES:
            raise ValueError(Text("A cutaway downloads as SVG, PNG or PDF"))
        title = " ".join(str(query_value(query, "title", "") or "").split())[:120]
        body = cutaway.draw(
            reading, fmt=fmt, depth_km=query_value(query, "depth_km", ""),
            exaggeration=query_value(query, "exaggeration", ""),
            layers=query_value(query, "layers", None), title=title,
            language=language(query_value(query, "lang", "en")))
        return BinaryResponse(body, PROFILE_TYPES[fmt], cache_control="no-store")
    except (OSError, ValueError, TypeError) as error:
        return _failed(error)


def get_viewshed(_world_id: str, world_dir: str, query: Mapping,
                 _params: Mapping) -> JsonResponse:
    """What a tower at a point sees (world/viewshed.py)."""
    from world import viewshed
    try:
        return JsonResponse(viewshed.viewshed(
            world_dir, query_value(query, "lat", ""), query_value(query, "lon", ""),
            height_m=query_value(query, "height_m", ""), reach_km=query_value(query, "reach_km", ""),
            refraction=_flag(query, "refraction")))
    except (OSError, ValueError, TypeError) as error:
        return _failed(error)


def get_beacon_chain(_world_id: str, world_dir: str, query: Mapping,
                     _params: Mapping) -> JsonResponse:
    """Whether each tower in a chain sees the next (world/viewshed.py)."""
    from world import viewshed
    try:
        return JsonResponse(viewshed.beacon_chain(
            world_dir, query_value(query, "path", "") or "",
            height_m=query_value(query, "height_m", ""), refraction=_flag(query, "refraction")))
    except (OSError, ValueError, TypeError) as error:
        return _failed(error)
