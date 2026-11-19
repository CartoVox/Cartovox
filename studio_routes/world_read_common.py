"""Shared parsing and response helpers for saved-world reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import wraps
import math
import os
import threading

from studio_routes.parsers import JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.request import resolve_world_directory
from world.manifest import UnreadableProjectFile, read_json


Query = Mapping[str, Sequence[str]]


RouteAdapter = Callable[
    [str, str, Query, Mapping[str, str]], RouteResponse]


_FIRST_IMPORT = threading.Lock()
_imported = False


def import_snapshot_readers() -> None:
    """Import the manuscript package on one thread at a time.

    It and the gazetteer import each other's modules lazily. Snapshot reads
    held one process-wide lock until they could share it; now two of them
    importing the package for the first time at once (the gazetteer and the
    map lore do at world open) each wait for a module the other is importing,
    and Python answers one with an import deadlock error. (Present in
    ``sys.modules`` is not imported: another thread may be halfway through.)
    """
    global _imported
    if _imported:
        return
    with _FIRST_IMPORT:
        import world.manuscript  # noqa: F401
        _imported = True


def document_snapshot_read(adapter: RouteAdapter) -> RouteAdapter:
    """Wait for a save, then read its documents as one local snapshot.

    Use the same lock order as saves, including nested manuscript reads and
    first-open political document completion. No edit-session claim is made.
    Snapshot reads share the lock with each other, except when divisions
    wait to be published: that read takes it alone and publishes them.
    """
    @wraps(adapter)
    def read(world_id: str, world_dir: str, query: Query,
             params: Mapping[str, str]) -> RouteResponse:
        from world.document_lock import document_lock
        from world.political_maps import publication_pending
        import_snapshot_readers()
        while True:
            with document_lock(world_dir, timeout=None,
                               shared=not publication_pending(world_dir)):
                if os.path.isdir(world_dir):
                    return adapter(world_id, world_dir, query, params)
                # The save we waited for may have moved the folder. Resolve
                # its alias while a new save cannot move it again, then leave
                # this lock before taking a snapshot at the new path.
                root, prior_id = os.path.split(world_dir)
                resolved, error = resolve_world_directory(root, prior_id)
                if error:
                    return JsonResponse(error.body, error.status)
                assert resolved is not None
            world_dir = resolved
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
