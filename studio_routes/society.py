"""Society, trade and story reads for a saved world.

The name forge (world/name_forge.py) answers JSON and a CSV download. Every
route here reads the world and writes nothing.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query


def _error(exc: BaseException) -> JsonResponse:
    if isinstance(exc, FileNotFoundError):
        return JsonResponse({"error": str(exc)}, 404)
    if isinstance(exc, LookupError):
        return JsonResponse({"error": str(exc)}, 409)
    return JsonResponse({"error": str(exc)}, 400)


def _int(query: Query, name: str, default: int = 0) -> int:
    value = query_value(query, name, "")
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number") from exc


def _forge(world_dir: str, query: Query):
    from world.name_forge import forge
    exclude = [name for name in (query.get("exclude") or ()) if name][:200]
    return forge(world_dir, tongue=(query_value(query, "tongue", "") or "").strip(),
                 realm=(query_value(query, "realm", "") or "").strip(),
                 kind=(query_value(query, "kind", "person") or "person").strip(),
                 count=_int(query, "count", 20), batch=_int(query, "batch", 0),
                 starts=(query_value(query, "starts", "") or "")[:12],
                 contains=(query_value(query, "contains", "") or "")[:12],
                 max_letters=_int(query, "max_letters", 0),
                 meaning=(query_value(query, "meaning", "") or "")[:40], exclude=exclude)


def get_name_forge(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """A batch of names in one of the world's tongues, with the forge's choices."""
    from world.name_forge import catalog
    try:
        body = _forge(world_dir, query)
        body["catalog"] = catalog(world_dir)
        return JsonResponse(body)
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_name_forge_file(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The same batch as a CSV table."""
    from world.name_forge import names_csv
    try:
        return BinaryResponse(names_csv(_forge(world_dir, query)).encode("utf-8"),
                              "text/csv; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)
