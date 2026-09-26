"""Declarative adapters for synchronous saved-world mutations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import os
import re
from typing import Any, Literal

from studio_routes.parsers import JsonResponse, error_text
from studio_routes.world_read import unreadable_project_file
from world.manifest import UnreadableProjectFile
from studio_routes.request import resolve_world_directory
from world.manifest import load_manifest, read_json, record_revision


Body = Mapping[str, Any]
RouteAdapter = Callable[[str, str, Body, Mapping[str, str]], JsonResponse]


@dataclass(frozen=True)
class WorldMutationRoute:
    """One synchronous mutation rooted at a validated saved world."""

    method: Literal["PATCH"]
    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str | None,
                 adapter: RouteAdapter) -> WorldMutationRoute:
    tail = "" if suffix is None else f"/{suffix}"
    return WorldMutationRoute(
        method="PATCH",
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+){tail}$"),
        adapter=adapter,
    )


def patch_historical_map(_world_id: str, world_dir: str, body: Body,
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.historical_maps import update_historical_map
        return JsonResponse(update_historical_map(world_dir, body))
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_regional_projects(_world_id: str, world_dir: str, body: Body,
                            _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.regional_projects import update_regional_projects
        return JsonResponse(update_regional_projects(world_dir, body))
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_campaigns(_world_id: str, world_dir: str, body: Body,
                    _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.campaign import update_campaigns
        from world.manager import invalidate_search_index
        result = update_campaigns(world_dir, body)
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_hotspots(_world_id: str, world_dir: str, body: Body,
                   _params: Mapping[str, str]) -> JsonResponse:
    from world.world_hotspots import HotspotConflict, save
    from world.manager import invalidate_search_index
    try:
        result = save(world_dir, body)
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(result)
    except HotspotConflict as exc:
        return JsonResponse({"error": str(exc)}, 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_names_batch(_world_id: str, world_dir: str, body: Body,
                      _params: Mapping[str, str]) -> JsonResponse:
    selections = body.get("selections") or []
    if not isinstance(selections, list) or len(selections) > 120:
        return JsonResponse({
            "error": "Batch selections must be a list of at most 120 names",
        }, 400)
    try:
        from world.lore_override import (
            get_lore_overrides, reapply_to_world, save_lore_overrides,
        )
        from world.manager import invalidate_search_index
        from world.naming import choose_names

        try:
            overrides = get_lore_overrides(world_dir)
        except UnreadableProjectFile as exc:
            return unreadable_project_file(exc)
        result = choose_names(world_dir, selections, locked=True)
        renames = overrides.setdefault("renames", {})
        for selection in result["applied"]:
            bucket, feature_id = selection["entity_id"].split(":", 1)
            renames.setdefault(bucket, {})[feature_id] = selection["selected"]
        save_lore_overrides(world_dir, overrides)
        lore = reapply_to_world(world_dir)
        registry = read_json(
            os.path.join(world_dir, "name_registry.json"), {}) or {}
        manifest = load_manifest(world_dir) or {}
        record_revision(
            world_dir, kind="name_choice",
            label=f"Locked {len(result['applied'])} name alternatives",
            resolved_config=read_json(
                os.path.join(world_dir, "world_config.json"), {}),
            brief=manifest.get("brief"),
            extra={"name_count": len(result["applied"])},
        )
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse({
            "applied": result["applied"], "registry": registry,
            "lore": lore,
        })
    except (KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_name(_world_id: str, world_dir: str, body: Body,
               _params: Mapping[str, str]) -> JsonResponse:
    entity_id = str(body.get("entity_id", ""))
    selected = str(body.get("selected", "")).strip()
    if ":" not in entity_id or not selected:
        return JsonResponse(
            {"error": "entity_id and selected name are required"}, 400)

    from world.lore_override import (
        get_lore_overrides, reapply_to_world, save_lore_overrides,
    )
    from world.manager import invalidate_search_index
    from world.manifest import update_manifest
    from world.naming import choose_name, load_name_choices, write_name_registry

    try:
        overrides = get_lore_overrides(world_dir)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    # An author's meaning travels with the name; absent, a suggested
    # alternative brings its own and any other new name has none.
    meaning = body.get("meaning") if "meaning" in body else None
    choice = choose_name(
        world_dir, entity_id, selected, body.get("locked", True),
        meaning=None if meaning is None else str(meaning))
    bucket, feature_id = entity_id.split(":", 1)
    overrides.setdefault("renames", {}).setdefault(
        bucket, {})[feature_id] = selected
    save_lore_overrides(world_dir, overrides)
    lore = reapply_to_world(world_dir)
    summary = read_json(
        os.path.join(world_dir, "world_summary.json"), {}) or {}
    registry = write_name_registry(
        world_dir, summary.get("names") or {},
        int((load_manifest(world_dir) or {}).get("seed") or 0))
    manifest = update_manifest(world_dir, {"health": {
        "maps_stale": True,
        "reason": "A locked name changed; regenerate map labels when ready.",
    }})
    record_revision(
        world_dir, kind="name_choice", label=f"Locked {selected}",
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
        brief=manifest.get("brief"),
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return JsonResponse({"choice": choice, "registry": registry, "lore": lore})


def patch_lore_overrides(_world_id: str, world_dir: str, body: Body,
                         _params: Mapping[str, str]) -> JsonResponse:
    from world.lore_override import (
        get_lore_overrides, reapply_to_world, save_lore_overrides,
    )
    from world.manager import invalidate_search_index

    overrides = body.get("overrides", body)
    # A whole-document save over a file that cannot be read would replace
    # the author's canon with whatever the browser happened to hold. Refuse
    # until the file on disk is readable again.
    try:
        get_lore_overrides(world_dir)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    save_lore_overrides(world_dir, overrides)
    lore = reapply_to_world(world_dir)
    manifest = load_manifest(world_dir) or {}
    record_revision(
        world_dir, kind="canon_edit", label="Lore and canon edit",
        resolved_config=read_json(
            os.path.join(world_dir, "world_config.json"), {}),
        brief=manifest.get("brief"),
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return JsonResponse({"overrides": overrides, "lore": lore})


def patch_manuscript(_world_id: str, world_dir: str, body: Body,
                     _params: Mapping[str, str]) -> JsonResponse:
    """One authored manuscript command; a stale save answers 409 with the
    current text rather than overwriting it."""
    from world.manager import invalidate_search_index
    from world.manuscript import (
        ManuscriptConflict, ManuscriptNotFound, update_manuscript,
    )

    try:
        result = update_manuscript(world_dir, body)
    except ManuscriptConflict as exc:
        return JsonResponse({"error": str(exc), "conflict": exc.current}, 409)
    except ManuscriptNotFound as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return JsonResponse(result)


def patch_weather_sheet(_world_id: str, world_dir: str, body: Body,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Save this world's chosen year of weather, or forget it."""
    from world.weather_sheet import update_weather_sheet
    try:
        return JsonResponse(update_weather_sheet(world_dir, body or {}))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def patch_presentation(_world_id: str, world_dir: str, body: Body,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Save independent projection and map-color choices for this world."""
    from world.presentation import (PROJECTIONS, describe, projection_options,
                                    save_presentation)
    from world.map_appearance import MAP_STYLES, style_options
    updates = {}
    if "map_style" in body:
        style = str(body["map_style"]).strip().lower()
        if style not in MAP_STYLES:
            return JsonResponse({"error": "Unknown map style"}, 400)
        updates["map_style"] = style
    if "shallows" in body:
        from world.map_appearance import SHALLOWS
        shallows = str(body["shallows"]).strip().lower()
        if shallows not in SHALLOWS:
            return JsonResponse({"error": "Unknown coastal shallows"}, 400)
        updates["shallows"] = shallows
    requested = str((body or {}).get("projection") or "").strip().lower().replace("_", "-")
    if requested and requested not in PROJECTIONS:
        return JsonResponse({"error": "Unknown projection",
                             "options": projection_options()}, 400)
    if "projection" in body:
        updates["projection"] = requested
    try:
        current = save_presentation(world_dir, updates)
    except OSError as exc:
        return JsonResponse({"error": str(exc)}, 400)
    from world.map_appearance import shallows_options
    return JsonResponse({**current, "projection_detail": describe(current["projection"]),
                         "options": projection_options(), "style_options": style_options(),
                         "shallows_options": shallows_options()})


def patch_world(world_id: str, _world_dir: str, body: Body,
                _params: Mapping[str, str]) -> JsonResponse:
    from world.manager import update_world

    result = update_world(world_id, body)
    if result:
        return JsonResponse(result)
    return JsonResponse({"error": "World not found"}, 404)


WORLD_MUTATION_ROUTES = (
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 patch_historical_map),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", patch_regional_projects),
    _world_route("/api/worlds/{world_id}/campaigns", "campaigns",
                 patch_campaigns),
    _world_route("/api/worlds/{world_id}/hotspots", "hotspots", patch_hotspots),
    _world_route("/api/worlds/{world_id}/names/batch", "names/batch",
                 patch_names_batch),
    _world_route("/api/worlds/{world_id}/names", "names", patch_name),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 patch_lore_overrides),
    _world_route("/api/worlds/{world_id}/manuscript", "manuscript",
                 patch_manuscript),
    _world_route("/api/worlds/{world_id}/weather-year/sheet",
                 "weather-year/sheet", patch_weather_sheet),
    _world_route("/api/worlds/{world_id}/presentation", "presentation",
                 patch_presentation),
    _world_route("/api/worlds/{world_id}", None, patch_world),
)


def dispatch_world_mutation_route(
    method: str,
    path: str,
    *,
    body: Body | None,
    worlds_root: str,
) -> JsonResponse | None:
    """Dispatch a synchronous world mutation, or return None."""

    for route in WORLD_MUTATION_ROUTES:
        if route.method != method:
            continue
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        return route.adapter(world_id, world_dir, body or {}, params)
    return None
