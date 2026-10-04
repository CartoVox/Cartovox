"""Declarative, transport-neutral adapters for saved-world JSON reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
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
from world.manifest import UnreadableProjectFile, load_manifest, read_json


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
        if key not in {"origin", "season", "direction", "sea_level_delta", "species"}:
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


def get_realm_shapes(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """Every realm's ground as outlines, for tinting the map by relations;
    with ``reach_km``, as the realms stood when each had grown that far."""
    from world.realm_shapes import realm_shapes
    try:
        reach = query_value(query, "reach_km", "")
        return JsonResponse(realm_shapes(world_dir, float(reach) if reach else None))
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({"error": f"The realms could not be traced: {exc}"}, 400)


def get_relations_graph(_world_id: str, world_dir: str, _query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Every recorded relation in the world as one graph (world/relations_graph.py)."""
    from world.relations_graph import graph
    try:
        return JsonResponse(graph(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({"error": f"The web of relations could not be read: {exc}"}, 400)


def get_arms(_world_id: str, world_dir: str, _query: Query,
             _params: Mapping[str, str]) -> JsonResponse:
    """Every realm's coat of arms: the design, its blazon, and its drawing."""
    from world import heraldry
    try:
        heraldry.ensure(world_dir)
        rows = heraldry.realm_arms(world_dir)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({"error": f"The arms could not be drawn: {exc}"}, 400)
    return JsonResponse({"realms": [{**row, "path": heraldry.path_for(row["id"])} for row in rows],
                         "options": heraldry.options()})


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


def get_render_feature_labels(_world_id: str, world_dir: str, _query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Return saved geographic features that can become editable captions."""
    from world.feature_lettering import catalog

    try:
        return JsonResponse(
            catalog(world_dir), body_etag=True,
            cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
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
        # A child map with a refinement is drawn from its own refined data
        # (world/regional_refinement.py); anything else is the saved lens.
        project_id = str(query_value(query, "project_id", "") or "")
        if project_id:
            from world.regional_projects import load_regional_projects
            from world.regional_refinement import refined_sheet
            projects = load_regional_projects(world_dir, decorate=False)["projects"]
            project = next((row for row in projects if row["id"] == project_id), None)
            city_plan = str(query_value(query, "city_plan", "") or "")
            if city_plan:
                # A capital's or seat's plan on its refined site.
                from world.regional_refinement import refined_city_plan
                body = refined_city_plan(world_dir, project, city_plan) if project is not None else None
                if body is None:
                    return JsonResponse({"error": "This child map has no refined plan of that town"}, 404)
                return BinaryResponse(body, "image/png", body_etag=True)
            body = refined_sheet(world_dir, project, str(query_value(query, "view", "relief"))) \
                if project is not None else None
            if body is not None:
                return _projected(BinaryResponse(body, "image/png", body_etag=True), world_dir, query)
        body = render_regional_image(
            world_dir,
            float(query_value(query, "lat", "0")),
            float(query_value(query, "lon", "0")),
            float(query_value(query, "radius_km", "1200")),
            str(query_value(query, "view", "relief")),
        )
        return _projected(BinaryResponse(body, "image/png", body_etag=True), world_dir, query)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _downscale(world_dir: str, query: Query):
    """Re-simulate the window the query names.

    A window is either a centre and a square span (`lat`, `lon`, `span`) or
    a rectangle (`north`, `south`, `west`, `east`); the rectangle is what
    the map's HD region draws. Returns the result and a file-name token
    that identifies the window.
    """
    from world.downscale import resimulate_bounds, resimulate_region

    scale = _integer_query(query, "scale", "4")
    corners = ("north", "south", "west", "east")
    if all(query_value(query, name, "") for name in corners):
        north, south, west, east = (
            _finite_query(query, name, "0") for name in corners)
        result = resimulate_bounds(world_dir, north, south, west, east, scale)
        token = "_".join(
            f"{value:.2f}".replace("-", "m").replace(".", "p")
            for value in result["bounds"])
        return result, f"box_{token}", scale
    lat = _finite_query(query, "lat", "0")
    lon = _finite_query(query, "lon", "0")
    span = _finite_query(query, "span", "12")
    result = resimulate_region(world_dir, lat, lon, span, scale)
    return result, f"{int(lat)}_{int(lon)}_{int(span)}", scale


def get_downscale(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    from world.downscale import summarise

    try:
        result, _token, _scale = _downscale(world_dir, query)
        return JsonResponse(summarise(result))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_downscale_image(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    from world.downscale import WINDOW_STYLES, render_window

    try:
        style = query_value(query, "style", "relief") or "relief"
        if style not in WINDOW_STYLES:
            raise ValueError(
                f"style must be one of {', '.join(WINDOW_STYLES)}")
        result, token, scale = _downscale(world_dir, query)
        suffix = "" if style == "relief" else f"_{style}"
        target = os.path.join(
            world_dir, f"downscale_{token}_{scale}x{suffix}.png")
        render_window(result, target, max_width=2400, style=style)
        return FileResponse(target, content_type="image/png")
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_reading(_world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """A hover line for one cell: Köppen and why, wind and belt, biome."""
    from world.hover_reading import read_point

    try:
        lat = _finite_query(query, "lat", "0")
        lon = _finite_query(query, "lon", "0")
        season = query_value(query, "season", "") or None
        layer = query_value(query, "layer", "") or None
        return JsonResponse(read_point(world_dir, lat, lon, season, layer))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_rainfall_bands(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world.render import PRECIPITATION_BANDS_FILENAME

    try:
        rainfall_path = os.path.join(world_dir, PRECIPITATION_BANDS_FILENAME)
        if not os.path.isfile(rainfall_path):
            from world.projection import render_saved_precipitation
            rainfall_path = render_saved_precipitation(world_dir)
        return _projected(FileResponse(rainfall_path), world_dir, query)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _keyed(response: RouteResponse, world_dir: str, view: str, control_spec: Mapping,
           options: Mapping, query: Query) -> RouteResponse:
    """With ``key=1``, the downloaded picture gains its key in a band beneath
    it (world/map_key.py); otherwise it is returned as it came."""
    if not query_flag(query, "key", False):
        return response
    if not isinstance(response, BinaryResponse) or response.content_type != "image/png":
        return response
    from world.dynamic_maps import drawn_spec
    from world.map_catalog import STATIC_MAP_VIEWS
    from world.map_key import append_key, describe
    control_spec = drawn_spec(world_dir, view, dict(control_spec))
    title = next((row["title"] for row in STATIC_MAP_VIEWS if row["id"] == view), view)
    key = describe(control_spec, title, variant=options.get("variant"),
                   parameters={name: options.get(name) for name in
                               ("origin", "season", "direction", "sea_level_delta", "species")
                               if options.get(name) is not None},
                   selected=options.get("selected_keys"))
    return BinaryResponse(append_key(response.body, key), "image/png",
                          cache_control=response.cache_control, body_etag=True)


def _kept_picture(world_dir: str, query: Query, view: str, parts: tuple,
                  draw: Callable[[], RouteResponse]) -> RouteResponse:
    """A saved-field picture, kept so that a second visit costs nothing.

    The drawing itself is kept further down (the dynamic renderer, the
    scaled sheets). What is kept here is the picture as served: warped into
    a projection, turned, keyed. That warp used to be redone on every
    request, so in any projection but the plain one every visit to a data
    map took a second or two however often it had been seen.

    The address decides how long the browser may keep the answer. One whose
    ``rev`` is the view's current revision and whose ``appearance_revision``
    names the current look names exactly one picture, so the browser need
    not ask again; anything else is revalidated.
    """
    from world import render_cache
    from world.presentation import look, parse_look_token
    from world.upsample import SCALED_VIEW_REGISTRY

    if view not in SCALED_VIEW_REGISTRY:
        return draw()
    try:
        projection, keep_caption, centre_lon = _viewing(query, world_dir)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, 400)
    keyed = query_flag(query, "key", False)
    transformed = (projection != "equirectangular" or not keep_caption
                   or bool(centre_lon) or keyed)
    saved = look(world_dir)
    named = parse_look_token(query_value(query, "appearance_revision"))
    records = render_cache.view_records(world_dir, view)

    def key_for(chosen: tuple[str, str]) -> str:
        return render_cache.key("picture", view, parts, list(chosen), records,
                                projection, keep_caption, round(centre_lon, 4), keyed)

    def answer(body: bytes, cache_key: str, control: str) -> BinaryResponse:
        return BinaryResponse(body, "image/png", cache_control=control,
                              etag=render_cache.etag(cache_key))

    current = render_cache.revision_of(view, records)
    if named and named != saved:
        # An address for a look the world has since left: its picture is
        # still the right answer to it, if it was kept.
        old_key = key_for(named)
        body = render_cache.lookup(world_dir, old_key)
        if body is not None:
            return answer(body, old_key, render_cache.cache_control(
                query_value(query, "rev"), current,
                volatile=render_cache.is_volatile(view)))
    control = render_cache.cache_control(
        query_value(query, "rev") if named == saved else None, current,
        volatile=render_cache.is_volatile(view))
    cache_key = key_for(saved)
    if transformed:
        body = render_cache.lookup(world_dir, cache_key)
        if body is not None:
            return answer(body, cache_key, control)
    response = draw()
    if not isinstance(response, (BinaryResponse, FileResponse)) or response.status != 200:
        return response
    if look(world_dir) != saved or render_cache.view_records(world_dir, view) != records:
        # The world or its look changed while this was drawn.
        return replace(response, cache_control=render_cache.REVALIDATE, etag=None)
    if not transformed:
        # Kept further down already. A drawing in memory is named by its key
        # rather than by hashing it on every request; a file keeps its own.
        permanent = {"cache_control": control} if control == render_cache.IMMUTABLE else {}
        if isinstance(response, BinaryResponse):
            return replace(response, etag=render_cache.etag(cache_key), body_etag=False,
                           **permanent)
        return replace(response, **permanent)
    if isinstance(response, BinaryResponse):
        body = response.body
    else:
        with open(response.path, "rb") as handle:
            body = handle.read()
    # A turned sheet has a value per degree; it is kept in memory only.
    render_cache.store(world_dir, cache_key, body, persist=not centre_lon)
    return answer(body, cache_key, control)


def get_dynamic_map(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.dynamic_maps import dynamic_map_spec, render_dynamic_map

    view = query_value(query, "view", "") or ""
    try:
        control_spec = dynamic_map_spec(world_dir, view) or {}
        options = _dynamic_map_options(query, control_spec)

        def draw() -> RouteResponse:
            body = render_dynamic_map(world_dir, view, **options)
            return _keyed(_projected(BinaryResponse(body, "image/png", body_etag=True),
                                     world_dir, query),
                          world_dir, view, control_spec, options, query)

        return _kept_picture(world_dir, query, view, ("dynamic", 1, options), draw)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _scaled_sheet(world_id: str, world_dir: str, query: Query,
                  view: str) -> RouteResponse:
    """A saved sheet drawn again at a multiple of its own size."""
    from world import sheet_density

    try:
        scale = sheet_density.validate_scale(
            query_value(query, "scale", "") or "")
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, 400)
    try:
        target = sheet_density.render_sheet(world_dir, view, scale)
        etag = sheet_density.etag(world_dir, view, scale)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc), "world_id": world_id,
                             "view": view}, 409)
    except (EOFError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            "error": "The saved world cannot draw this sheet again.",
            "detail": str(exc),
        }, 422)
    except OSError as exc:
        return JsonResponse({
            "error": "The denser sheet is temporarily unavailable.",
            "detail": str(exc),
        }, 503)
    return _projected(FileResponse(
        target, content_type="image/png",
        cache_control="private, no-cache, must-revalidate", etag=etag),
        world_dir, query)


def get_scaled_map(world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    from world.upsample import (
        SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY, render_scaled_source,
        scaled_source_etag, validate_scale, validate_view_variant,
    )

    from world import sheet_density

    view = query_value(query, "view", "") or ""
    if view in sheet_density.SHEET_REGISTRY:
        return _scaled_sheet(world_id, world_dir, query, view)
    if view not in SCALED_SOURCE_FILES:
        return JsonResponse({
            "error": "That view cannot be redrawn from saved numerical fields.",
            "supported_views": [*SCALED_SOURCE_FILES,
                                *sheet_density.sheet_views()],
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
            options = _dynamic_map_options(query, control_spec)

            def draw_dynamic() -> RouteResponse:
                body = render_dynamic_map(world_dir, view, scale=scale, **options)
                return _keyed(_projected(BinaryResponse(body, "image/png", body_etag=True),
                                         world_dir, query),
                              world_dir, view, control_spec, options, query)

            return _kept_picture(world_dir, query, view, ("dynamic", scale, options),
                                 draw_dynamic)

        def draw_sheet() -> RouteResponse:
            if variant is None:
                target = render_scaled_source(world_dir, view, scale)
                etag = scaled_source_etag(world_dir, view, scale)
            else:
                target = render_scaled_source(world_dir, view, scale, variant=variant)
                etag = scaled_source_etag(world_dir, view, scale, variant=variant)
            return _projected(FileResponse(
                target, content_type="image/png",
                cache_control="private, no-cache, must-revalidate", etag=etag),
                world_dir, query)

        return _kept_picture(world_dir, query, view, ("scaled", scale, variant), draw_sheet)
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


def get_hotspots(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.world_hotspots import read

    try:
        return JsonResponse(read(world_dir))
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


def get_living_history(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The Run History panel: the last run, its health, staleness and the pins."""
    from world.living_history import history_status
    try:
        return JsonResponse(history_status(world_dir))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_living_history_eras(_world_id: str, world_dir: str, _query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """Parcel outlines and ownership by year, for redrawing any year in the browser."""
    from world.living_history import history_eras
    try:
        return JsonResponse(history_eras(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc), "reason": "no_history_run"}, 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_living_history_why(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Why is this border here? The events behind it, back to the ground."""
    from world.living_history import why_border
    try:
        lon = _finite_query(query, "lon", "0")
        lat = _finite_query(query, "lat", "0")
        year = _integer_query(query, "year", "0")
        return JsonResponse(why_border(world_dir, lon, lat, year))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc), "reason": "no_history_run"}, 404)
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
    import time

    from world.cell_data import WorldChangedError
    from world.cell_inspector import inspect_world_cell

    try:
        latitude = float(query_value(query, "lat", ""))
        longitude = float(query_value(query, "lon", ""))
        # How far the pointer reaches, from a click that picks features.
        raw_pick = query_value(query, "pick_km", "") or ""
        pick_km = float(raw_pick) if raw_pick else None
        # A read hashes the whole archive twice, which on a slow disk takes
        # longer than the old 25-150 ms pauses, so the retries are bounded by
        # time rather than by count: keep starting fresh reads, with growing
        # pauses, for up to three seconds while a completed edit settles.
        deadline = time.monotonic() + 3.0
        delay, paused = 0.05, 0.0
        while True:
            try:
                cell = inspect_world_cell(world_dir, latitude, longitude,
                                          pick_km=pick_km)
                break
            except WorldChangedError:
                if (paused + delay > 3.0
                        or time.monotonic() + delay > deadline):
                    raise
                time.sleep(delay)
                paused += delay
                delay = min(delay * 2, 0.5)
        return JsonResponse(cell)
    except (TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)


def get_meaning(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """The World panel's "What this world means" findings.

    Its own route rather than part of the world payload: the payload is
    read on every open and must stay a JSON read, while the findings
    decompress a dozen saved fields (about 100 ms, then cached until the
    archive changes). The panel asks for them after it has drawn.
    """
    from world.world_meaning import world_meaning

    try:
        return JsonResponse(world_meaning(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_edits(world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.edit_schema import SCHEMA_VERSION, flatten_operations
    from world.manifest import UnreadableProjectFile
    from world.override import get_world_overrides

    manifest = load_manifest(world_dir) or {}
    try:
        overrides = get_world_overrides(world_dir)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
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
    from world.manifest import UnreadableProjectFile

    try:
        return JsonResponse({"overrides": get_lore_overrides(world_dir)})
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)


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


def get_names(_world_id: str, world_dir: str, _query: Query,
              _params: Mapping[str, str]) -> JsonResponse:
    from world.naming import load_name_choices

    return JsonResponse({
        "registry": read_json(
            os.path.join(world_dir, "name_registry.json"), {}),
        "choices": load_name_choices(world_dir),
    })


def get_lexicon(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """Each tongue this world speaks: its roots, their meanings, the names
    built on them, and which families the world may name in."""
    from world.lexicon import lexicon_view

    try:
        return JsonResponse(lexicon_view(world_dir))
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_names_by_meaning(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Names for one place that mean what the author asks, in its tongue."""
    from world.name_by_meaning import suggest

    try:
        return JsonResponse(suggest(world_dir, query_value(query, "entity", ""),
                                    query_value(query, "meaning", "")))
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_travel_places(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.travel import travel_places
        # ``include``: settlement ids to list even outside the busiest towns,
        # so the Manuscript's "Show the route" can open any journey.
        include = [part.strip() for part in query_value(query, "include", "").split(",") if part.strip()][:8]
        options = {"include": include} if include else {}
        if query_value(query, "year", ""):
            options.update(year=query_value(query, "year"), history_branch=query_value(query, "history_branch", "canon"))
        return JsonResponse(travel_places(world_dir, **options))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_classification(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    from world.planet_classes import classify_planet

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved:
        return JsonResponse(
            {"error": "This world saved no configuration to classify"}, 404)
    return JsonResponse(classify_planet(saved))


def get_erosion_overlay(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    from world import erosion_lab as erosion_lab_mod

    key = query_value(query, "key", "incision") or "incision"
    settings = {}
    for control in erosion_lab_mod.CONTROLS:
        raw = query_value(query, control["id"])
        if raw is not None:
            settings[control["id"]] = raw
    try:
        divisor = int(query_value(
            query, "divisor", str(erosion_lab_mod.DEFAULT_DIVISOR)))
        overlay = erosion_lab_mod.overlay_field(
            world_dir, key, settings, divisor=divisor)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)
    target = os.path.join(world_dir, f"erosion_overlay_{key}.png")
    erosion_lab_mod.render_overlay(overlay, target)
    return FileResponse(target, content_type="image/png")


def get_tectonic_audit(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.tectonic_director import audit
        return JsonResponse(audit(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _climate_coordinates(query: Query) -> tuple[float, float]:
    return (
        _finite_query(query, "lat", "0"),
        _finite_query(query, "lon", "0"),
    )


def get_climate_profiles(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import profiles
        latitude, longitude = _climate_coordinates(query)
        return JsonResponse(profiles(world_dir, latitude, longitude))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_climate_moisture_path(
        _world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import moisture_path
        latitude, longitude = _climate_coordinates(query)
        return JsonResponse(moisture_path(world_dir, latitude, longitude))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_nation_brief(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    from world.names import family_catalog, installed_tongues
    from world.nation_brief import IDENTITIES, load_brief
    from world.tongues import specs_from_world_dir

    report = read_json(
        os.path.join(world_dir, "nation_brief_report.json"), None)
    with installed_tongues(specs_from_world_dir(world_dir)):
        families = family_catalog()
    return JsonResponse({
        "brief": load_brief(world_dir),
        "report": report,
        "identities": [
            {"id": key, **{
                item: value for item, value in spec.items()
                if item in ("label", "needs")
            }}
            for key, spec in IDENTITIES.items()
        ],
        "language_families": families,
    })


def get_climate_seasons(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    at = None
    if query.get("lat") and query.get("lon"):
        try:
            at = {
                "lat": _finite_query(query, "lat", "0"),
                "lon": _finite_query(query, "lon", "0"),
            }
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, 400)
    try:
        from world.climate_lab import seasonal_frames
        return JsonResponse(seasonal_frames(
            world_dir, query_value(query, "layer", "temperature"), at=at))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_weather_year(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """The index of a world's year: steps, dates, layers and overlays."""
    try:
        from world.weather_year import DEFAULT_STEPS, year_index
        return JsonResponse(year_index(
            world_dir, query_value(query, "steps", str(DEFAULT_STEPS))))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_weather_year_frame(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> RouteResponse:
    """One painted frame of the year, at half resolution."""
    try:
        from world.weather_year import DEFAULT_STEPS, frame_png
        ice = (query_value(query, "ice", "1") or "1") not in ("0", "no", "off")
        body = frame_png(
            world_dir, query_value(query, "layer", "rain") or "rain",
            query_value(query, "step", "0"),
            query_value(query, "steps", str(DEFAULT_STEPS)), ice=ice)
        return BinaryResponse(body, "image/png", body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except LookupError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_weather_year_vectors(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """A thinned wind or current field for one step, for particles."""
    try:
        from world.weather_year import (DEFAULT_STEPS, DEFAULT_VECTOR_COLUMNS,
                                        vectors)
        return JsonResponse(vectors(
            world_dir, query_value(query, "kind", "wind") or "wind",
            query_value(query, "step", "0"),
            query_value(query, "steps", str(DEFAULT_STEPS)),
            query_value(query, "columns", str(DEFAULT_VECTOR_COLUMNS))))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except LookupError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_weather_sheet(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """The world's saved weather sheet, or its defaults marked unsaved."""
    from world.weather_sheet import load_weather_sheet
    return JsonResponse(load_weather_sheet(world_dir))


def get_weather_year_events(_world_id: str, world_dir: str, query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """One seeded year of storms sampled from the saved climate."""
    try:
        from world.weather_events import weather_events
        from world.weather_year import DEFAULT_STEPS
        return JsonResponse(weather_events(
            world_dir, seed=query_value(query, "seed", ""),
            steps=query_value(query, "steps", str(DEFAULT_STEPS)),
            frequency=query_value(query, "frequency", ""),
            intensity=query_value(query, "intensity", ""),
            variability=query_value(query, "variability", "")))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_climate_plausibility(
        _world_id: str, world_dir: str, _query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import plausibility
        return JsonResponse(plausibility(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_feature_selection(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.feature_selection import render_feature_selection
        result = render_feature_selection(
            world_dir, query_value(query, "feature_id", "") or "")
        projection = _requested_projection(query, world_dir)
        if projection != "equirectangular" and result.get("overlay"):
            import base64
            from world.presentation import project_png_bytes
            encoded = result["overlay"].split(",", 1)[1]
            projected = project_png_bytes(base64.b64decode(encoded), projection)
            result["overlay"] = ("data:image/png;base64,"
                                 + base64.b64encode(projected).decode("ascii"))
        return JsonResponse(result)
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def _requested_projection(query: Query, world_dir: str = "") -> str:
    """The presentation projection a map request asks for, if any.

    ``projection=world`` means the world's own saved presentation, for a
    caller that does not carry the catalogue (a library thumbnail).
    """
    from world.presentation import load_presentation, normalise_projection
    raw = (query_value(query, "projection", "") or "").strip().lower()
    if raw == "world" and world_dir:
        return load_presentation(world_dir)["projection"]
    return normalise_projection(raw) if raw and raw != "world" else "equirectangular"


def _viewing(query: Query, world_dir: str) -> tuple[str, bool, float]:
    """How a whole-world picture is looked at: projection, caption, meridian."""
    projection = _requested_projection(query, world_dir)
    keep_caption = (query_value(query, "caption", "") or "") not in ("0", "no", "off")
    # Which meridian the sheet is opened at. A viewing gesture, so a turned
    # sheet is never kept on disk: it has three hundred and sixty values.
    try:
        centre_lon = float(query_value(query, "centre_lon", "") or 0.0)
    except (TypeError, ValueError):
        raise ValueError("centre_lon must be a number") from None
    if not math.isfinite(centre_lon):
        raise ValueError("centre_lon must be a number")
    centre_lon = ((centre_lon + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    return projection, keep_caption, centre_lon


def _projected(response: RouteResponse, world_dir: str, query: Query) -> RouteResponse:
    """Serve a whole-world PNG in the requested presentation projection.

    A file is warped once per source revision and kept under
    ``projections/<id>/presentation``; an in-memory render is warped on the
    way out. Anything that is not a PNG, or a request without a projection,
    passes through untouched.
    """
    try:
        projection, keep_caption, centre_lon = _viewing(query, world_dir)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, 400)
    if projection == "equirectangular" and keep_caption and not centre_lon:
        return response
    from world.presentation import (project_png_bytes, project_png_file,
                                    project_png_turned)
    try:
        if isinstance(response, FileResponse):
            if not response.path.lower().endswith(".png") or not os.path.isfile(response.path):
                return response
            if centre_lon:
                return BinaryResponse(
                    project_png_turned(world_dir, response.path, projection,
                                       keep_caption=keep_caption,
                                       centre_lon=centre_lon),
                    "image/png", cache_control=response.cache_control,
                    body_etag=True)
            return FileResponse(
                project_png_file(world_dir, response.path, projection, keep_caption=keep_caption),
                download_name=response.download_name, content_type="image/png",
                cache_control=response.cache_control)
        if isinstance(response, BinaryResponse) and response.content_type == "image/png":
            return BinaryResponse(project_png_bytes(response.body, projection,
                                                    keep_caption=keep_caption,
                                                    centre_lon=centre_lon),
                                  "image/png", cache_control=response.cache_control,
                                  body_etag=True)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": f"The map could not be projected: {exc}"}, 400)
    return response


def get_presentation(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    from world.presentation import describe, load_presentation, projection_options
    from world.map_appearance import shallows_options, style_options
    current = load_presentation(world_dir)
    return JsonResponse({**current, "projection_detail": describe(current["projection"]),
                         "options": projection_options(), "style_options": style_options(),
                         "shallows_options": shallows_options()})


def _manuscript_error(exc: Exception) -> JsonResponse:
    from world.manuscript import ManuscriptNotFound

    status = 404 if isinstance(exc, ManuscriptNotFound) else 400
    return JsonResponse({"error": error_text(exc)}, status)


def get_manuscript(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """Every book the author is writing in this world, with chapter summaries."""
    from world.manuscript import list_manuscript

    try:
        return JsonResponse(list_manuscript(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_chapter(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """One chapter's text and version, plus its history listing."""
    from world.manuscript import read_chapter

    try:
        return JsonResponse(read_chapter(
            world_dir, query_value(query, "book", ""),
            query_value(query, "chapter", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_history(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """An earlier saved copy of a chapter, never the live file."""
    from world.manuscript import read_history

    try:
        return JsonResponse(read_history(
            world_dir, query_value(query, "book", ""),
            query_value(query, "chapter", ""), query_value(query, "stamp", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_search(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """Matches across a book's prose and chapter planning cards."""
    from world.manuscript import search_book

    try:
        flag = lambda name: str(query_value(query, name, "") or "").lower() in ("1", "true", "yes")  # noqa: E731
        return JsonResponse(search_book(
            world_dir, query_value(query, "book", ""),
            query_value(query, "q", ""), case=flag("case"), whole=flag("whole"), regex=flag("regex")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_gazetteer(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """Every named thing in the world, searchable; or the id a bare name means."""
    from world.gazetteer import (
        build_gazetteer_index, find_gazetteer_id, search_gazetteer,
    )

    try:
        resolve = query_value(query, "resolve", "")
        if resolve:
            return JsonResponse({
                "name": resolve, "id": find_gazetteer_id(world_dir, resolve)})
        # The author's own lore is searchable here too (world/lore_scope.py),
        # though never part of the index other readers share.
        from world.lore_scope import with_lore
        index = with_lore(build_gazetteer_index(world_dir), world_dir)
        needle = query_value(query, "q", "")
        kind = query_value(query, "kind", "")
        group = query_value(query, "group", "")
        if needle or kind or group or query_value(query, "limit", ""):
            limit = query_value(query, "limit", "40")
            return JsonResponse(search_gazetteer(
                index, needle, kind, group,
                int(limit) if str(limit).isdigit() else 40))
        return JsonResponse(index)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_gazetteer_entry(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """The writer's dossier for one gazetteer id."""
    from world.gazetteer import build_gazetteer_entry

    entry_id = query_value(query, "id", "")
    if not entry_id:
        return JsonResponse({"error": "A gazetteer id is required"}, 400)
    try:
        return JsonResponse(build_gazetteer_entry(world_dir, entry_id))
    except KeyError as exc:
        return JsonResponse({"error": str(exc).strip("'\"")}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_manuscript_links(_world_id: str, world_dir: str, _query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Vault pages a wiki link can target, for the editor's autocomplete."""
    from world.manuscript import list_link_targets

    try:
        return JsonResponse(list_link_targets(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_figures(_world_id: str, world_dir: str, _query: Query,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Maps and city plans a chapter can embed."""
    from world.manuscript import list_figures

    try:
        return JsonResponse(list_figures(world_dir))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_continuity(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Links without a page and names the world has not heard of, per chapter."""
    from world.manuscript import continuity_report

    try:
        previous = query_value(query, "fingerprint", "")
        if previous:
            from world.manuscript.check_coverage import input_fingerprint
            current = input_fingerprint(world_dir, query_value(query, "book", ""))
            return JsonResponse({"input_fingerprint": current, "fresh": current == previous})
        return JsonResponse(continuity_report(world_dir, query_value(query, "book", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_text(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Every chapter of one book with text and version, for Insights."""
    from world.manuscript import list_book_text

    try:
        return JsonResponse(list_book_text(world_dir, query_value(query, "book", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_context(_world_id: str, world_dir: str, query: Query,
                                 _params: Mapping[str, str]) -> JsonResponse:
    """What the world knows about a scene's place on its day."""
    from world.manuscript.scene_context import scene_context

    try:
        return JsonResponse(scene_context(
            world_dir, query_value(query, "location", ""), query_value(query, "day", None),
            query_value(query, "hour", None), query_value(query, "from", None), query_value(query, "from_day", None),
            mode=query_value(query, 'mode', None), year=query_value(query, 'year', None),
            profile=query_value(query, 'profile', None), party_size=query_value(query, 'party_size', None),
            season=query_value(query, 'season', None),
            history_branch=query_value(query, 'history_branch', None),
            from_year=query_value(query, 'from_year', None), from_hour=query_value(query, 'from_hour', None),
            book=query_value(query, 'book', None), chapter=query_value(query, 'chapter', None),
            scene=query_value(query, 'scene', None), pov=query_value(query, 'pov', None),
            chronology=query_value(query, 'chronology', None), journey_from_id=query_value(query, 'journey_from', None)))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_start(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    from world.manuscript.handoff import review_scene_start
    try:
        options = {'year':query_value(query, 'year'), 'history_branch':query_value(query, 'history_branch', 'canon')} if query_value(query, 'year', '') else {}
        return JsonResponse(review_scene_start(world_dir, query_value(query, 'place', ''), **options))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_scene_map(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """A relief crop around a scene's place, saved as an embeddable figure."""
    from world.manuscript.scene_map import scene_map

    try:
        return JsonResponse(scene_map(world_dir, query_value(query, "location", ""),
                                      query_value(query, "km", None), query_value(query, "sheet", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_chapter_figure(_world_id: str, world_dir: str, query: Query,
                                  _params: Mapping[str, str]) -> JsonResponse:
    """A chapter's journey or its days on the year, saved as an embeddable figure."""
    from world.manuscript.chapter_figures import chapter_figure

    try:
        return JsonResponse(chapter_figure(world_dir, query_value(query, "kind", ""),
                                           query_value(query, "book", ""), query_value(query, "chapter", "")))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_export(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """One book in chapter order as docx, Markdown or a Scrivener package."""
    from world.manuscript import export_book

    try:
        result = export_book(world_dir, query_value(query, "book", ""),
                             query_value(query, "format", "docx"))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type=result["content_type"])


def get_world_file(_world_id: str, world_dir: str, query: Query,
                   params: Mapping[str, str]) -> RouteResponse:
    # Browsers percent-encode the spaces and brackets that vault page names
    # carry (``lands/Mithiath (phys_0035).md``); decode before resolving so
    # the containment check sees the real path.
    relative = urllib.parse.unquote(params.get("path", ""))
    file_path = os.path.realpath(os.path.join(world_dir, relative))
    if not file_path.startswith(world_dir + os.sep):
        return JsonResponse({"error": "Invalid path"}, 400)
    # Presentation requests use the current saved-field drawing, including
    # library cards and globe textures. Raw durable downloads stay archival.
    hero = {"01_relief.png": "relief", "02_biomes.png": "biomes"}.get(relative)
    if hero and (query.get("projection") or query.get("appearance")) and os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        try:
            from world.upsample import render_scaled_source, scaled_view_required_fields
            import numpy as np
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
                can_redraw = set(scaled_view_required_fields(hero)).issubset(data.files)
            if can_redraw:
                def draw() -> RouteResponse:
                    return _projected(FileResponse(
                        render_scaled_source(world_dir, hero, 1),
                        cache_control="private, no-cache", sandboxed=True), world_dir, query)

                # The same picture the scaled route serves at 1x, kept once.
                return _kept_picture(world_dir, query, hero, ("scaled", 1, None), draw)
        except (OSError, KeyError, ValueError) as exc:
            return JsonResponse({"error": f"The map could not be redrawn: {exc}"}, 400)
    # Any file in the folder is served, including ones that arrived inside an
    # imported project. Under a sandbox an HTML or SVG page runs with no
    # origin of its own, so it cannot read the dashboard's session token; a
    # web page is handed over as a download rather than opened.
    page = os.path.splitext(file_path)[1].lower() in (".html", ".htm", ".xhtml", ".xml")
    # An address carrying the file's current revision names exactly these
    # bytes (in the projection it also names), so the browser may keep it.
    from world import render_cache
    revision = query_value(query, "rev")
    control = (render_cache.cache_control(revision, render_cache.file_revision(file_path))
               if revision and not page else "private, no-cache")
    return _projected(FileResponse(
        file_path, cache_control=control, sandboxed=True,
        download_name=os.path.basename(file_path) if page else None), world_dir, query)


PREVIEW_DIR = "previews"
PREVIEW_WIDTH = 360
# Thumbnails take the small size; an inline figure in the Compendium takes the
# larger one. Anything else is refused rather than rendered on demand.
PREVIEW_WIDTHS = (360, 720)


def get_plate_preview(_world_id: str, world_dir: str, query: Query,
                      params: Mapping[str, str]) -> RouteResponse:
    """A small JPEG of a plate or city plan, built once and kept as cache.

    The Atlas thumbnails are 56 pixels wide; loading a 15 MB PNG for each of
    them decoded a quarter of a gigabyte to fill a sidebar. The original
    sheets are untouched -- the viewer and every download still take the
    PNG -- and the preview lives under ``previews/`` so the storage manager
    treats it as rebuildable cache.
    """
    relative = urllib.parse.unquote(params.get("path", "")).replace("\\", "/")
    parts = [part for part in relative.split("/") if part]
    if (len(parts) != 2 or parts[0] not in ("plates", "city_plans", "styles")
            or not parts[1].lower().endswith(".png") or ".." in parts[1]):
        return JsonResponse({"error": "Invalid preview path"}, 400)
    source = os.path.realpath(os.path.join(world_dir, parts[0], parts[1]))
    if not source.startswith(world_dir + os.sep) or not os.path.isfile(source):
        return JsonResponse({"error": "Plate not found"}, 404)
    try:
        width = int((query.get("w") or [PREVIEW_WIDTH])[0])
    except (TypeError, ValueError):
        width = 0
    if width not in PREVIEW_WIDTHS:
        return JsonResponse({"error": "Preview width must be one of "
                             + ", ".join(str(w) for w in PREVIEW_WIDTHS)}, 400)
    preview_dir = os.path.join(world_dir, PREVIEW_DIR, parts[0])
    suffix = "" if width == PREVIEW_WIDTH else f"-{width}"
    preview = os.path.join(preview_dir, parts[1][:-4] + suffix + ".jpg")
    try:
        stale = (not os.path.isfile(preview)
                 or os.path.getmtime(preview) < os.path.getmtime(source))
        if stale:
            from PIL import Image
            os.makedirs(preview_dir, exist_ok=True)
            with Image.open(source) as image:
                image = image.convert("RGB")
                ratio = width / max(1, image.width)
                if ratio < 1.0:
                    image = image.resize(
                        (width, max(1, int(image.height * ratio))),
                        Image.LANCZOS)
                tmp = preview + ".tmp"
                image.save(tmp, "JPEG", quality=82, optimize=True)
                os.replace(tmp, preview)
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": f"Preview could not be built: {exc}"}, 500)
    return FileResponse(preview)


def get_annotations(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """Every author's mark on this world in one vocabulary, measured."""
    from world.annotations import catalogue

    return JsonResponse(catalogue(world_dir), body_etag=True,
                        cache_control="private, no-cache, must-revalidate")


def get_plates(world_id: str, world_dir: str, _query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.author_plates import author_regions
    records = world_plate_records(world_id, world_dir)
    # How many regions of their own the author could frame plates on; the
    # Atlas tab offers "Plates follow my regions" only when there are some.
    records["author_regions"] = len(author_regions(world_dir))
    from world.atlas_freshness import freshness
    named = [dict(row, path=os.path.join(world_dir, "plates", row["file"]))
             for row in records["plates"]
             if row["kind"] != "city" and row["variant"] == "named"]
    records["atlas_freshness"] = freshness(world_dir, named)
    return JsonResponse(records, body_etag=True,
                        cache_control="private, no-cache, must-revalidate")


def world_plate_records(world_id: str, world_dir: str) -> dict:
    """Every drawn sheet of one world: plates, style renders, city plans.

    Shared by the Atlas tab (one world) and the gallery (every world), so a
    sheet is described the same way wherever it appears.
    """
    from world.render_cache import file_revision
    summary = read_json(
        os.path.join(world_dir, "world_summary.json"), {}) or {}
    plate_records = {
        str(row.get("file")): row for row in summary.get("atlas_plates") or []
        if isinstance(row, dict)
    }
    plates = []
    plates_dir = os.path.join(world_dir, "plates")
    if os.path.isdir(plates_dir):
        for filename in sorted(os.listdir(plates_dir)):
            if not filename.endswith(".png"):
                continue
            unlabelled = filename.endswith("-unlabelled.png")
            source_filename = (
                filename[:-len("-unlabelled.png")] + ".png"
                if unlabelled else filename)
            kind = "world" if source_filename.startswith("00-") else (
                "region" if source_filename[:2].isdigit()
                and int(source_filename[:2]) >= 10 else "continent")
            if source_filename == "00-world.png":
                title = (
                    "Illustrated world — no labels" if unlabelled
                    else "Illustrated world — named")
            else:
                base_title = (
                    source_filename[3:-4].replace("-", " ").title()
                    if len(source_filename) > 7 else source_filename)
                record = plate_records.get(os.path.splitext(source_filename)[0]) or {}
                base_title = record.get("title") or base_title
                title = (
                    f"{base_title} — "
                    f"{'no labels' if unlabelled else 'labeled'}")
            variant = "unlabelled" if unlabelled else "named"
            revision = file_revision(os.path.join(plates_dir, filename))
            plates.append({
                "file": filename,
                "source_file": os.path.splitext(source_filename)[0],
                "kind": kind,
                "title": title,
                "variant": variant,
                "label_mode": "none" if variant == "unlabelled" else "full",
                "url": f"/api/worlds/{world_id}/file/plates/{filename}?rev={revision}",
                "preview_url": f"/api/worlds/{world_id}/plate-preview/plates/{filename}?rev={revision}",
            })
    # A style is shown by the name the map viewer gives it ("Swiss analytical
    # relief"), never by its file key ("imhof"); the key stays the id.
    from world.map_catalog import STYLE_DESCRIPTIONS, STYLE_TITLES
    styles = []
    styles_dir = os.path.join(world_dir, "styles")
    if os.path.isdir(styles_dir):
        for filename in sorted(os.listdir(styles_dir)):
            if filename.endswith(".png"):
                key = filename.replace("style_", "").replace(".png", "")
                styles.append({
                    "key": key,
                    "title": STYLE_TITLES.get(
                        key, key.replace("_", " ").strip().capitalize()),
                    "description": STYLE_DESCRIPTIONS.get(key, ""),
                    "file": filename,
                    "url": f"/api/worlds/{world_id}/styles/{key}",
                    "preview_url": f"/api/worlds/{world_id}/plate-preview/styles/{filename}",
                })
    summary = read_json(
        os.path.join(world_dir, "world_summary.json"), {}) or {}
    # City plans sit beside the plates: one sheet per capital and seat.
    from world.city_plans import CITY_PLANS_DIR
    plan_records = {
        str(row.get("file")): row
        for row in (summary.get("city_plans") or []) if isinstance(row, dict)}
    plans_dir = os.path.join(world_dir, CITY_PLANS_DIR)
    if os.path.isdir(plans_dir):
        for filename in sorted(os.listdir(plans_dir)):
            if not filename.endswith(".png"):
                continue
            record = plan_records.get(filename) or {}
            name = str(record.get("name") or filename[:-4].split("-", 1)[-1].replace("-", " ").title())
            role = "capital" if record.get("role") == "capital" else "seat"
            plates.append({
                "file": filename,
                "source_file": os.path.splitext(filename)[0],
                "kind": "city",
                "title": f"{name} — city plan",
                "variant": "named",
                "label_mode": "full",
                "role": role,
                "realm": record.get("realm"),
                "why": record.get("why"),
                "url": f"/api/worlds/{world_id}/file/{CITY_PLANS_DIR}/{filename}",
                "preview_url": f"/api/worlds/{world_id}/plate-preview/{CITY_PLANS_DIR}/{filename}",
            })
    city_plan_count = sum(1 for row in plates if row.get("kind") == "city")
    return {
        "plates": plates,
        "styles": styles,
        "atlas_render": summary.get("atlas_render") or {},
        "city_plans": {
            "count": city_plan_count,
            "available": bool(
                (summary.get("cradles") or [])
                and os.path.isfile(os.path.join(world_dir, "world_data.npz"))),
        },
    }


STYLE_KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")


def get_style(_world_id: str, world_dir: str, query: Query,
              params: Mapping[str, str]) -> RouteResponse:
    style_key = params.get("path", "tolkien")
    if not STYLE_KEY_RE.fullmatch(style_key):
        return JsonResponse({"error": "Invalid style"}, 400)
    style_path = os.path.join(world_dir, "styles", f"style_{style_key}.png")
    if style_key in {"ink", "political", "realms", "grimdark", "imhof"}:
        try:
            from world.styles import (
                render_saved_derived_style,
                saved_derived_style_needs_refresh,
            )
            if saved_derived_style_needs_refresh(world_dir, style_key):
                style_path = render_saved_derived_style(world_dir, style_key)
        except (OSError, KeyError, ValueError):
            pass
    if os.path.exists(style_path):
        return _projected(FileResponse(style_path), world_dir, query)
    return JsonResponse({"error": "Style map not found"}, 404)


def get_voxels(_world_id: str, world_dir: str, query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.voxels import CONTENT_TYPE, encode, voxel_data

    try:
        sample = voxel_data(
            world_dir, detail=_integer_query(query, "detail", "160"),
            lat=_finite_query(query, "lat", "0"),
            lon=_finite_query(query, "lon", "0"),
            span=_finite_query(query, "span", "45") if "span" in query else None,
        )
        # One packed body: two million cells are 40 MB here and were 149 MB
        # as JSON text, most of it digits the display never needed.
        return BinaryResponse(encode(sample), CONTENT_TYPE, body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, 409)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_sculpt_field(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """The saved elevation for the live Sculptor, packed (world.sculpt_preview)."""
    from world.sculpt_preview import FIELD_CONTENT_TYPE, field_payload

    try:
        return BinaryResponse(field_payload(world_dir), FIELD_CONTENT_TYPE,
                              body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": str(exc)}, 422)


def get_settlement_catalog(
        _world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    from world.settlement_context import catalog
    try:
        return JsonResponse(catalog(world_dir, query=query_value(query, 'q', ''), tier=query_value(query, 'tier', ''), offset=_integer_query(query,'offset','0'),limit=_integer_query(query,'limit','50')))
    except (ValueError, OSError) as error:
        return JsonResponse({'error':str(error)},400)


def get_divisions(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """How deep the world is divided, and one province's or division's
    parts with their names (world/divisions.py), for the lore editor."""
    from world.divisions import describe
    try:
        return JsonResponse(describe(world_dir, query_value(query, "parent", "")))
    except (OSError, ValueError) as exc:
        return JsonResponse({"error": f"The divisions could not be read: {exc}"}, 400)


def get_settlement_context(
        world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    from world.settlement_context import settlement_context
    try:
        # region: a refined child map the town was opened from (a county
        # lens); its ground stands in for the world's cell.
        return JsonResponse(settlement_context(world_dir,world_id,query_value(query,'settlement',''),query_value(query,'season','annual'),region=query_value(query,'region','') or None))
    except FileNotFoundError as error:
        return JsonResponse({'error':str(error)},404)
    except (ValueError, OSError, KeyError) as error:
        return JsonResponse({'error':str(error)},400)


def _query_list(query: Query, key: str) -> list[str]:
    """A repeatable, comma-separated query parameter as a list of words."""
    words: list[str] = []
    for value in query.get(key, ()) or ():
        words.extend(part.strip() for part in str(value).split(",") if part.strip())
    return words


def get_deposits(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Named, pinpointed mineral and gem deposits placed from the world's
    own geology, filtered by ``mineral``/``group`` (repeatable or comma
    separated), ``status`` (worked/undiscovered) and ``q``; with ``lat`` and
    ``lon`` the ones within ``radius_km`` of that point, nearest first."""
    from world import deposits

    try:
        lat = query_value(query, "lat", "")
        lon = query_value(query, "lon", "")
        if lat or lon:
            latitude, longitude = float(lat), float(lon)
            reach = query_value(query, "radius_km", "")
            radius = float(reach) if reach else None
            if not (math.isfinite(latitude) and math.isfinite(longitude)
                    and -90.0 <= latitude <= 90.0
                    and (radius is None or 0.0 < radius <= 5000.0)):
                raise ValueError("lat, lon and radius_km must be finite map coordinates")
            return JsonResponse({
                "schema_version": deposits.SCHEMA_VERSION,
                "deposits": deposits.deposits_near(
                    world_dir, latitude, longitude, radius_km=radius, limit=12),
            })
        return JsonResponse(deposits.route_payload(
            world_dir,
            minerals=_query_list(query, "mineral"),
            groups=_query_list(query, "group"),
            status=query_value(query, "status", "") or None,
            query=query_value(query, "q", "") or None,
        ))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_geosites(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """Volcanoes, caves and coastal landforms read from the world's saved
    fields, filtered by ``family`` and ``kind`` (repeatable or comma
    separated) and ``status``; with ``lat`` and ``lon`` the ones within
    ``radius_km`` of that point, nearest first."""
    from world import geosites

    try:
        lat = query_value(query, "lat", "")
        lon = query_value(query, "lon", "")
        if lat or lon:
            latitude, longitude = float(lat), float(lon)
            reach = query_value(query, "radius_km", "")
            radius = float(reach) if reach else None
            if not (math.isfinite(latitude) and math.isfinite(longitude)
                    and -90.0 <= latitude <= 90.0
                    and (radius is None or 0.0 < radius <= 5000.0)):
                raise ValueError("lat, lon and radius_km must be finite map coordinates")
            return JsonResponse({
                "schema_version": geosites.SCHEMA_VERSION,
                "sites": geosites.near(world_dir, latitude, longitude,
                                       radius_km=radius, limit=8),
            })
        return JsonResponse(geosites.route_payload(
            world_dir,
            families=_query_list(query, "family"),
            kinds=_query_list(query, "kind"),
            status=query_value(query, "status", "") or None,
        ))
    except FileNotFoundError as exc:
        return JsonResponse({"error": str(exc)}, 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({"error": str(exc)}, 400)


def get_geology(world_id: str, world_dir: str, query: Query,
                params: Mapping[str, str]) -> JsonResponse:
    from world.lithology import catalogue
    try:
        return JsonResponse(catalogue(world_dir))
    except FileNotFoundError:
        return JsonResponse({"error": "This world has no saved geology grid."}, 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse({"error": str(exc)}, 422)


WORLD_READ_ROUTES = (
    _world_route("/api/worlds/{world_id}/geology", "geology", get_geology),
    _world_route("/api/worlds/{world_id}/deposits", "deposits", get_deposits),
    _world_route("/api/worlds/{world_id}/geosites", "geosites", get_geosites),
    _world_route("/api/worlds/{world_id}/settlement-catalog", "settlement-catalog", get_settlement_catalog),
    _world_route("/api/worlds/{world_id}/settlement-context", "settlement-context", get_settlement_context),
    _world_route("/api/worlds/{world_id}/voxels", "voxels", get_voxels),
    _world_route("/api/worlds/{world_id}/sculpt-field", "sculpt-field",
                 get_sculpt_field),
    _world_route("/api/worlds/{world_id}/calendar", "calendar", get_calendar),
    _world_route("/api/worlds/{world_id}/arms", "arms", get_arms),
    _world_route("/api/worlds/{world_id}/realm-shapes", "realm-shapes", get_realm_shapes),
    _world_route("/api/worlds/{world_id}/divisions", "divisions", get_divisions),
    _world_route("/api/worlds/{world_id}/relations-graph", "relations-graph", get_relations_graph),
    _world_route("/api/worlds/{world_id}/domestication", "domestication",
                 get_domestication),
    _world_route("/api/worlds/{world_id}/aquifers", "aquifers", get_aquifers),
    _world_route("/api/worlds/{world_id}/physiography/{path}",
                 r"physiography/(?P<path>[^/]+)", get_physiography_detail),
    _world_route("/api/worlds/{world_id}/physiography", "physiography",
                 get_physiography),
    _world_route("/api/worlds/{world_id}/lore-map", "lore-map", get_lore_map),
    _world_route("/api/worlds/{world_id}/render-studio/feature-labels",
                 "render-studio/feature-labels", get_render_feature_labels),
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
    _world_route("/api/worlds/{world_id}/reading", "reading", get_reading),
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
    _world_route("/api/worlds/{world_id}/hotspots", "hotspots", get_hotspots),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", get_regional_projects),
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 get_historical_map),
    _world_route("/api/worlds/{world_id}/history", "history", get_living_history),
    _world_route("/api/worlds/{world_id}/history/eras", "history/eras", get_living_history_eras),
    _world_route("/api/worlds/{world_id}/history/why", "history/why", get_living_history_why),
    _world_route("/api/worlds/{world_id}/climate-why", "climate-why",
                 get_climate_why),
    _world_route("/api/worlds/{world_id}/cell", "cell", get_cell),
    _world_route("/api/worlds/{world_id}/meaning", "meaning", get_meaning),
    _world_route("/api/worlds/{world_id}/edits", "edits", get_edits),
    _world_route("/api/worlds/{world_id}/maps", "maps", get_maps),
    _world_route("/api/worlds/{world_id}/presentation", "presentation",
                 get_presentation),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 get_lore_overrides),
    _world_route("/api/worlds/{world_id}/names", "names", get_names),
    _world_route("/api/worlds/{world_id}/lexicon", "lexicon", get_lexicon),
    _world_route("/api/worlds/{world_id}/names/by-meaning", "names/by-meaning",
                 get_names_by_meaning),
    _world_route("/api/worlds/{world_id}/travel/places", "travel/places",
                 get_travel_places),
    _world_route("/api/worlds/{world_id}/classification", "classification",
                 get_classification),
    _world_route("/api/worlds/{world_id}/erosion-lab/overlay",
                 "erosion-lab/overlay", get_erosion_overlay),
    _world_route("/api/worlds/{world_id}/tectonic-director/audit",
                 "tectonic-director/audit", get_tectonic_audit),
    _world_route("/api/worlds/{world_id}/climate-profiles",
                 "climate-profiles", get_climate_profiles),
    _world_route("/api/worlds/{world_id}/climate-moisture-path",
                 "climate-moisture-path", get_climate_moisture_path),
    _world_route("/api/worlds/{world_id}/nation-brief", "nation-brief",
                 get_nation_brief),
    _world_route("/api/worlds/{world_id}/climate-seasons",
                 "climate-seasons", get_climate_seasons),
    _world_route("/api/worlds/{world_id}/weather-year",
                 "weather-year", get_weather_year),
    _world_route("/api/worlds/{world_id}/weather-year/frame",
                 "weather-year/frame", get_weather_year_frame),
    _world_route("/api/worlds/{world_id}/weather-year/vectors",
                 "weather-year/vectors", get_weather_year_vectors),
    _world_route("/api/worlds/{world_id}/weather-year/events",
                 "weather-year/events", get_weather_year_events),
    _world_route("/api/worlds/{world_id}/weather-year/sheet",
                 "weather-year/sheet", get_weather_sheet),
    _world_route("/api/worlds/{world_id}/climate-plausibility",
                 "climate-plausibility", get_climate_plausibility),
    _world_route("/api/worlds/{world_id}/feature-selection",
                 "feature-selection", get_feature_selection),
    _world_route("/api/worlds/{world_id}/gazetteer/entry", "gazetteer/entry",
                 get_gazetteer_entry),
    _world_route("/api/worlds/{world_id}/gazetteer", "gazetteer", get_gazetteer),
    _world_route("/api/worlds/{world_id}/manuscript/chapter",
                 "manuscript/chapter", get_manuscript_chapter),
    _world_route("/api/worlds/{world_id}/manuscript/history",
                 "manuscript/history", get_manuscript_history),
    _world_route("/api/worlds/{world_id}/manuscript/search",
                 "manuscript/search", get_manuscript_search),
    _world_route("/api/worlds/{world_id}/manuscript/links",
                 "manuscript/links", get_manuscript_links),
    _world_route("/api/worlds/{world_id}/manuscript/figures",
                 "manuscript/figures", get_manuscript_figures),
    _world_route("/api/worlds/{world_id}/manuscript/continuity",
                 "manuscript/continuity", get_manuscript_continuity),
    _world_route("/api/worlds/{world_id}/manuscript/scene-context",
                 "manuscript/scene-context", get_manuscript_scene_context),
    _world_route('/api/worlds/{world_id}/manuscript/scene-start', 'manuscript/scene-start', get_manuscript_scene_start),
    _world_route("/api/worlds/{world_id}/manuscript/scene-map",
                 "manuscript/scene-map", get_manuscript_scene_map),
    _world_route("/api/worlds/{world_id}/manuscript/chapter-figure",
                 "manuscript/chapter-figure", get_manuscript_chapter_figure),
    _world_route("/api/worlds/{world_id}/manuscript/text",
                 "manuscript/text", get_manuscript_text),
    _world_route("/api/worlds/{world_id}/manuscript/export",
                 "manuscript/export", get_manuscript_export),
    _world_route("/api/worlds/{world_id}/manuscript", "manuscript",
                 get_manuscript),
    _world_route("/api/worlds/{world_id}/file/{path}",
                 r"file/(?P<path>.*)", get_world_file),
    _world_route("/api/worlds/{world_id}/annotations", "annotations", get_annotations),
    _world_route("/api/worlds/{world_id}/plates", "plates", get_plates),
    _world_route("/api/worlds/{world_id}/plate-preview/{path}",
                 r"plate-preview/(?P<path>.*)", get_plate_preview),
    _world_route("/api/worlds/{world_id}/styles/{path}",
                 r"styles/(?P<path>[^/]+)", get_style),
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
