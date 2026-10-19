"""Shared parsing and response helpers for saved-world reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import wraps
import math
import os

from studio_routes.parsers import JsonResponse, RouteResponse, query_flag, query_value
from world.manifest import UnreadableProjectFile, read_json


Query = Mapping[str, Sequence[str]]


RouteAdapter = Callable[
    [str, str, Query, Mapping[str, str]], RouteResponse]


def document_snapshot_read(adapter: RouteAdapter) -> RouteAdapter:
    """Wait for a save, then read its documents as one local snapshot.

    Use the same lock order as saves, including nested manuscript reads and
    first-open political document completion. No edit-session claim is made.
    """
    @wraps(adapter)
    def read(world_id: str, world_dir: str, query: Query,
             params: Mapping[str, str]) -> RouteResponse:
        from world.document_lock import document_lock
        with document_lock(world_dir, timeout=None):
            return adapter(world_id, world_dir, query, params)
    return read


def _saved_report(world_dir: str, filename: str,
                  missing_message: str) -> JsonResponse:
    report = read_json(os.path.join(world_dir, filename), None)
    if not isinstance(report, dict) or not report:
        return JsonResponse({"error": missing_message}, 404)
    return JsonResponse(report)


def _finite_query(query: Query, name: str, default: str) -> float:
    raw = query_value(query, name, default)
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return value


def _integer_query(query: Query, name: str, default: str) -> int:
    raw = query_value(query, name, default)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc


DYNAMIC_MAP_OVERLAY_KEYS = (
    "rivers", "lakes", "graticule", "labels", "spread", "wild_crops",
    "cradles", "arid_support", "tracks", "active_only",
    "marine_sediments", "land_deposits", "ice_cover",
)


def _dynamic_map_options(query: Query, control_spec: Mapping) -> dict:
    """Read the shared filters used by original and high-density map routes."""

    include_values = query.get("include")
    selected = None
    if include_values is not None:
        raw = include_values[0]
        selected = [] if raw == "_none" else [
            value for value in raw.split(",") if value
        ]
    overlay_defaults = {
        row["key"]: row.get("default", True)
        for row in control_spec.get("overlays", [])
    }
    options = {
        "selected_keys": selected,
        "variant": query_value(query, "variant"),
    }
    for parameter in control_spec.get("parameters") or []:
        key = str(parameter.get("key") or "")
        if key not in {"origin", "season", "direction", "sea_level_delta", "species", "compare_species", "palette", "land_fill"}:
            continue
        values = query.get(key) or ()
        options[key] = values[0] if values else parameter.get("default")
    options.update({
        key: query_flag(query, key, bool(overlay_defaults.get(key, False)))
        for key in DYNAMIC_MAP_OVERLAY_KEYS
    })
    return options


def unreadable_project_file(exc: UnreadableProjectFile) -> JsonResponse:
    """The one answer for a project file that exists but cannot be parsed.

    409 rather than 200-with-empty: the world is in a state the author has
    to look at, and no editor should populate an empty form over it.
    """
    return JsonResponse({
        "error": str(exc),
        "reason": "unreadable_file",
        "file": os.path.basename(getattr(exc, "path", "") or ""),
    }, 409)
