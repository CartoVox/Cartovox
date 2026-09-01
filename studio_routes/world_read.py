"""Declarative, transport-neutral adapters for saved-world JSON reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import math
import os
import re
import urllib.parse
import zipfile

from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse, RouteResponse, error_text,
    query_flag, query_value,
)
from studio_routes.request import resolve_world_directory
from world.manifest import load_manifest, read_json


Query = Mapping[str, Sequence[str]]
RouteAdapter = Callable[
    [str, str, Query, Mapping[str, str]], RouteResponse]


@dataclass(frozen=True)
class WorldReadRoute:
    """One parameterized GET route rooted at a validated saved world."""

    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str,
                 adapter: RouteAdapter) -> WorldReadRoute:
    return WorldReadRoute(
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+)/{suffix}$"),
        adapter=adapter,
    )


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
    "cradles", "arid_support",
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
        if key not in {"origin", "season", "direction", "sea_level_delta"}:
            continue
        values = query.get(key) or ()
        options[key] = values[0] if values else parameter.get("default")
    options.update({
        key: query_flag(query, key, bool(overlay_defaults.get(key, False)))
        for key in DYNAMIC_MAP_OVERLAY_KEYS
    })
    return options


def get_calendar(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Derive the world's calendar from its saved orbital configuration."""

    from world.calendar import build_calendar, date_for_day, describe
    from world.config import load_saved_config

    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    calendar = build_calendar(cfg)
    calendar["summary"] = describe(calendar)
    day = query_value(query, "day", "")
    if day:
        try:
            calendar["date"] = date_for_day(
                calendar, _finite_query(query, "day", "0"))
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, 400)
    return JsonResponse(calendar)


def get_domestication(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "domestication.json",
        "This world has no domestication survey; re-simulate it to derive one",
    )


def get_aquifers(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "aquifers.json",
        "This world has no aquifer survey; re-simulate it to derive one",
    )


def get_physiography(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    return _saved_report(
        world_dir, "physiography.json",
        "This world has no physiographic regions; re-simulate it to derive them",
    )


def get_physiography_detail(_world_id: str, world_dir: str, _query: Query,
                            params: Mapping[str, str]) -> JsonResponse:
    report = get_physiography(_world_id, world_dir, _query, params)
    if report.status != 200:
        return report
    from world.physiography import region_detail

    detail = region_detail(
        report.body, urllib.parse.unquote(params.get("path", "")))
    if detail is None:
        return JsonResponse({"error": "Physiographic region not found"}, 404)
    return JsonResponse(
        detail, body_etag=True,
        cache_control="private, no-cache, must-revalidate")


def get_lore_map(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.lore_map import build_lore_overlay

    try:
        return JsonResponse(build_lore_overlay(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_regions(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    from world.regions import region_catalog

    try:
        return JsonResponse(region_catalog(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_region(_world_id: str, world_dir: str, query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.regions import regional_brief

    try:
        return JsonResponse(regional_brief(
            world_dir,
            float(query_value(query, "lat", "0")),
            float(query_value(query, "lon", "0")),
            float(query_value(query, "radius_km", "1200")),
        ))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_region_image(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    from world.regions import render_regional_image

    try:
        body = render_regional_image(
            world_dir,
            float(query_value(query, "lat", "0")),
            float(query_value(query, "lon", "0")),
            float(query_value(query, "radius_km", "1200")),
            str(query_value(query, "view", "relief")),
        )
        return BinaryResponse(body, "image/png", body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _downscale(world_dir: str, query: Query):
    from world.downscale import resimulate_region

    lat = _finite_query(query, "lat", "0")
    lon = _finite_query(query, "lon", "0")
    span = _finite_query(query, "span", "12")
    scale = _integer_query(query, "scale", "4")
    result = resimulate_region(world_dir, lat, lon, span, scale)
    return result, lat, lon, span, scale


def get_downscale(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    from world.downscale import summarise

    try:
        result, _lat, _lon, _span, _scale = _downscale(world_dir, query)
        return JsonResponse(summarise(result))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_downscale_image(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    from world.downscale import render_window

    try:
        result, lat, lon, span, scale = _downscale(world_dir, query)
        target = os.path.join(
            world_dir,
            f"downscale_{int(lat)}_{int(lon)}_{int(span)}_{scale}x.png")
        render_window(result, target)
        return FileResponse(target, content_type="image/png")
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_rainfall_bands(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world.render import PRECIPITATION_BANDS_FILENAME

    try:
        rainfall_path = os.path.join(world_dir, PRECIPITATION_BANDS_FILENAME)
        if not os.path.isfile(rainfall_path):
            from world.projection import render_saved_precipitation
            rainfall_path = render_saved_precipitation(world_dir)
        return FileResponse(rainfall_path)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_dynamic_map(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.dynamic_maps import dynamic_map_spec, render_dynamic_map

    view = query_value(query, "view", "") or ""
    try:
        control_spec = dynamic_map_spec(world_dir, view) or {}
        body = render_dynamic_map(
            world_dir, view, **_dynamic_map_options(query, control_spec))
        return BinaryResponse(body, "image/png", body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_scaled_map(world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    from world.upsample import (
        SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY, render_scaled_source,
        scaled_source_etag, validate_scale, validate_view_variant,
    )

    view = query_value(query, "view", "") or ""
    if view not in SCALED_SOURCE_FILES:
        return JsonResponse({
            "error": "That view cannot be redrawn from saved numerical fields.",
            "supported_views": list(SCALED_SOURCE_FILES),
        }, 400)
    try:
        scale = validate_scale(query_value(query, "scale", "") or "")
        variant = validate_view_variant(
            view, query_value(query, "variant"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, 400)

    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse({
            "error": (
                "This legacy or import-only world has no saved numerical "
                "archive for a high-density drawing."
            ),
            "world_id": world_id,
            "view": view,
        }, 409)

    try:
        if SCALED_VIEW_REGISTRY[view].get("dynamic_filter"):
            from world.dynamic_maps import dynamic_map_spec, render_dynamic_map
            control_spec = dynamic_map_spec(world_dir, view) or {}
            body = render_dynamic_map(
                world_dir, view, scale=scale,
                **_dynamic_map_options(query, control_spec))
            return BinaryResponse(body, "image/png", body_etag=True)
        if variant is None:
            target = render_scaled_source(world_dir, view, scale)
            etag = scaled_source_etag(world_dir, view, scale)
        else:
            target = render_scaled_source(
                world_dir, view, scale, variant=variant)
            etag = scaled_source_etag(
                world_dir, view, scale, variant=variant)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 409)
    except (EOFError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            "error": "The saved numerical archive cannot render this map.",
            "detail": str(exc),
        }, 422)
    except OSError as exc:
        return JsonResponse({
            "error": "The high-density drawing is temporarily unavailable.",
            "detail": str(exc),
        }, 503)
    return FileResponse(
        target, content_type="image/png",
        cache_control="private, no-cache, must-revalidate", etag=etag)


def get_cartographer_packs(world_id: str, world_dir: str, _query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    from world.cartographer_packs import build_cartographer_packs
    from world.map_catalog import build_map_catalog

    return JsonResponse(build_cartographer_packs(
        build_map_catalog(world_id, world_dir)))


def get_health(_world_id: str, world_dir: str, _query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.health import load_or_build_simulation_health

    try:
        return JsonResponse(load_or_build_simulation_health(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_campaigns(_world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign import load_campaigns

    try:
        return JsonResponse(load_campaigns(world_dir))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_campaign_snapshot_diff(_world_id: str, world_dir: str, query: Query,
                               _params: Mapping[str, str]) -> JsonResponse:
    from world.campaign import compare_snapshots

    try:
        return JsonResponse(compare_snapshots(
            world_dir,
            query_value(query, "campaign_id", "") or "",
            query_value(query, "before", "") or "",
            query_value(query, "after", "") or None,
        ))
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_regional_projects(_world_id: str, world_dir: str, _query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    from world.regional_projects import load_regional_projects

    try:
        return JsonResponse(load_regional_projects(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_historical_map(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.historical_maps import load_historical_map

    try:
        return JsonResponse(load_historical_map(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_climate_why(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.climate_explain import explain

    try:
        latitude = _finite_query(query, "lat", "0")
        longitude = _finite_query(query, "lon", "0")
        return JsonResponse(explain(world_dir, latitude, longitude))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_cell(_world_id: str, world_dir: str, query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    from world.cell_inspector import inspect_world_cell

    try:
        latitude = float(query_value(query, "lat", ""))
        longitude = float(query_value(query, "lon", ""))
        return JsonResponse(inspect_world_cell(world_dir, latitude, longitude))
    except (TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)


def get_edits(world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.edit_schema import SCHEMA_VERSION, flatten_operations
    from world.override import get_world_overrides

    manifest = load_manifest(world_dir) or {}
    overrides = get_world_overrides(world_dir)
    return JsonResponse({
        "schema_version": SCHEMA_VERSION,
        "world_id": world_id,
        "active_revision": manifest.get("active_revision"),
        "operations": flatten_operations(overrides),
        "overrides": overrides,
    })


def get_maps(world_id: str, world_dir: str, _query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    from world.map_catalog import build_map_catalog

    try:
        return JsonResponse(build_map_catalog(world_id, world_dir))
    except (EOFError, OSError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            "error": "The generated map catalogue is temporarily unavailable.",
            "detail": str(exc),
            "world_id": world_id,
        }, 503)


def get_lore_overrides(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.lore_override import get_lore_overrides

    return JsonResponse({"overrides": get_lore_overrides(world_dir)})


def get_names(_world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.naming import load_name_choices

    return JsonResponse({
        "registry": read_json(
            os.path.join(world_dir, "name_registry.json"), {}),
        "choices": load_name_choices(world_dir),
    })


WORLD_READ_ROUTES = (
    _world_route("/api/worlds/{world_id}/calendar", "calendar", get_calendar),
    _world_route("/api/worlds/{world_id}/domestication", "domestication",
                 get_domestication),
    _world_route("/api/worlds/{world_id}/aquifers", "aquifers", get_aquifers),
    _world_route("/api/worlds/{world_id}/physiography/{path}",
                 r"physiography/(?P<path>[^/]+)", get_physiography_detail),
    _world_route("/api/worlds/{world_id}/physiography", "physiography",
                 get_physiography),
    _world_route("/api/worlds/{world_id}/lore-map", "lore-map", get_lore_map),
    _world_route("/api/worlds/{world_id}/regions", "regions", get_regions),
    _world_route("/api/worlds/{world_id}/region/image", "region/image",
                 get_region_image),
    _world_route("/api/worlds/{world_id}/region", "region", get_region),
    _world_route("/api/worlds/{world_id}/downscale/image", "downscale/image",
                 get_downscale_image),
    _world_route("/api/worlds/{world_id}/downscale", "downscale",
                 get_downscale),
    _world_route("/api/worlds/{world_id}/rainfall-bands", "rainfall-bands",
                 get_rainfall_bands),
    _world_route("/api/worlds/{world_id}/dynamic-map", "dynamic-map",
                 get_dynamic_map),
    _world_route("/api/worlds/{world_id}/scaled-map", "scaled-map",
                 get_scaled_map),
    _world_route("/api/worlds/{world_id}/cartographer-packs",
                 "cartographer-packs", get_cartographer_packs),
    _world_route("/api/worlds/{world_id}/health", "health", get_health),
    _world_route("/api/worlds/{world_id}/campaigns/snapshot-diff",
                 "campaigns/snapshot-diff", get_campaign_snapshot_diff),
    _world_route("/api/worlds/{world_id}/campaigns", "campaigns",
                 get_campaigns),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", get_regional_projects),
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 get_historical_map),
    _world_route("/api/worlds/{world_id}/climate-why", "climate-why",
                 get_climate_why),
    _world_route("/api/worlds/{world_id}/cell", "cell", get_cell),
    _world_route("/api/worlds/{world_id}/edits", "edits", get_edits),
    _world_route("/api/worlds/{world_id}/maps", "maps", get_maps),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 get_lore_overrides),
    _world_route("/api/worlds/{world_id}/names", "names", get_names),
)


def dispatch_world_read_route(
    path: str,
    *,
    query: Query | None,
    worlds_root: str,
) -> RouteResponse | None:
    """Dispatch a registered world GET, or return None for compatibility."""

    for route in WORLD_READ_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        return route.adapter(world_id, world_dir, query or {}, params)
    return None
