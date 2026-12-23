"""Declarative, transport-neutral adapters for saved-world exports."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import json
from typing import Any
import os
import re
import zipfile

from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse, RouteResponse, error_text, query_flag,
)
from studio_routes.request import resolve_world_directory
from studio_routes.story_canvas import get_story_canvas_export
from world.world_ids import export_stem as _stem
from world.manifest import load_manifest, read_shared_json
from world.ui_text import Text, error_body, sidecars
from world.windows_safe import atomic_write_bytes, replace_file


Query = Mapping[str, Sequence[str]]
RouteAdapter = Callable[
    [str, str, Query, Mapping[str, str]], RouteResponse]


@dataclass(frozen=True)
class WorldExportRoute:
    """One parameterized GET export rooted at a validated saved world."""

    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str,
                 adapter: RouteAdapter) -> WorldExportRoute:
    return WorldExportRoute(
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+)/{suffix}$"),
        adapter=adapter,
    )


def _query_value(query: Query, name: str, default: str = "") -> str:
    values = query.get(name) or ()
    return str(values[0]) if values else default


def _saved_file(world_id: str, world_dir: str, relative_path: str, *,
                download_name: str, content_type: str | None,
                missing_message: str) -> RouteResponse:
    path = os.path.join(world_dir, relative_path)
    if not os.path.exists(path):
        return JsonResponse({"error": missing_message}, 404)
    return FileResponse(
        path, download_name=download_name, content_type=content_type)


def _dynamic_projection_source(world_dir: str, view: str, query: Query):
    """A map drawn on request (Species & varieties, Soils, the calendar...)
    as the source for a projected export, drawn with the choices on screen:
    the species, the property, the classes and overlays shown. It used to be
    refused, and a species export would have had to fall back to a default.
    Returns the source's path relative to the world folder, None when `view`
    is not such a map, or a JsonResponse saying why it cannot be drawn."""
    from world.dynamic_map_types import DYNAMIC_VIEW_IDS
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    if view not in DYNAMIC_VIEW_IDS:
        return None
    from studio_routes.world_read_common import _dynamic_map_options
    try:
        control_spec = dynamic_map_spec(world_dir, view) or {}
        options = _dynamic_map_options(query, control_spec)
        body = render_dynamic_map(world_dir, view, **options)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    # Named for its choices, so a coffee export is not a cattle one.
    choices = [str(options.get(key)) for key in
               ("species", "compare_species", "origin", "season", "direction", "sea_level_delta", "variant")
               if options.get(key) not in (None, "", "none")]
    stem = "_".join([view, *(re.sub(r"[^A-Za-z0-9-]+", "-", value) for value in choices)])
    relative = os.path.join("projection_sources", "dynamic", f"{stem}.png")
    target = os.path.join(world_dir, relative)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    atomic_write_bytes(target, body)
    return relative


def _projection_source(world_dir: str, query: Query, name: str):
    """The clean whole-world sheet a projected export warps: the view on
    screen (``source``), drawn now when it is drawn on request. Returns
    (path, path relative to the world) or a JsonResponse saying why not."""
    source_key = _query_value(query, "source", "relief")
    source_map = {
        "relief": os.path.join("projection_sources", "01_relief.png"),
        "biomes": os.path.join("projection_sources", "02_biomes.png"),
        "style_tolkien": os.path.join("styles", "style_tolkien.png"),
        "style_nautical": os.path.join("styles", "style_nautical.png"),
        "style_modern": os.path.join("styles", "style_modern.png"),
        "style_political": os.path.join("styles", "style_political.png"),
        "style_realms": os.path.join("styles", "style_realms.png"),
        "style_ink": os.path.join("styles", "style_ink.png"),
        "style_grimdark": os.path.join("styles", "style_grimdark.png"),
        "style_imhof": os.path.join("styles", "style_imhof.png"),
    }
    relative_source = source_map.get(source_key)
    if not relative_source:
        dynamic = _dynamic_projection_source(world_dir, source_key, query)
        if isinstance(dynamic, JsonResponse):
            return dynamic
        if dynamic is None:
            return JsonResponse({
                "error": f"Unsupported {name} source"}, 400)
        relative_source = dynamic

    source_path = os.path.realpath(os.path.join(world_dir, relative_source))
    if not source_path.startswith(world_dir + os.sep):
        return JsonResponse(error_body(Text("Invalid source map")), 400)
    if source_key in {"relief", "biomes"} and os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        try:
            from world.upsample import render_scaled_source, sharp_source
            source_path = (render_scaled_source(world_dir, source_key, 1) if query_flag(query, "preview", False)
                           else sharp_source(world_dir, source_key))
        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            source_path = ""
    elif source_key in {
            "style_ink", "style_political", "style_realms",
            "style_grimdark", "style_imhof", "style_tolkien", "style_nautical", "style_modern"}:
        try:
            from world.styles import (
                render_saved_derived_style,
                saved_derived_style_needs_refresh, can_draw_saved_style,
            )
            style_key = source_key.removeprefix("style_")
            if can_draw_saved_style(world_dir) and saved_derived_style_needs_refresh(world_dir, style_key):
                source_path = render_saved_derived_style(world_dir, style_key)
        except (OSError, KeyError, ValueError):
            source_path = ""
    if not os.path.isfile(source_path):
        return JsonResponse(error_body(Text("Source map not found")), 404)
    return source_path, relative_source


def _no_globe(world_dir: str) -> JsonResponse | None:
    """The refusal for a world that has no globe to unroll (world/globe_only.py)."""
    from world.globe_only import refusal
    reason = refusal(world_dir)
    return None if reason is None else JsonResponse(error_body(reason), 409)


def get_projection(world_id: str, world_dir: str, query: Query,
                   params: Mapping[str, str]) -> RouteResponse:
    refused = _no_globe(world_dir)
    if refused is not None:
        return refused
    projection_key = (
        "mercator" if params.get("kind") == "mercator"
        else _query_value(query, "projection"))
    try:
        from world.projection import projection_spec
        projection = projection_spec(projection_key)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)

    source = _projection_source(world_dir, query, projection["name"])
    if isinstance(source, JsonResponse):
        return source
    source_path, relative_source = source

    export_dir = os.path.join(world_dir, "projections", projection["id"])
    source_stem = os.path.splitext(os.path.basename(relative_source))[0]
    # Drawn about the world's own central meridian, as the World map is.
    from world.presentation import split_meridian, with_world_meridian
    drawn = with_world_meridian(world_dir, projection["id"])
    meridian = split_meridian(drawn)[1] if drawn != projection["id"] else 0.0
    turned = f"_{abs(meridian):g}{'e' if meridian > 0 else 'w'}" if meridian else ""
    output_name = f"{source_stem}_{projection['suffix']}{turned}.png"
    output_path = os.path.join(export_dir, output_name)
    try:
        from world.projection import export_projection_image
        if query_flag(query, 'preview', False):
            # The menu requests a small rendering, never the full export
            # and never a write to the author's projections directory.
            from tempfile import TemporaryDirectory
            from pathlib import Path
            with TemporaryDirectory() as directory:
                preview = Path(directory) / "projection.png"
                export_projection_image(source_path, str(preview), projection=drawn, width=320)
                if _query_value(query, "tone") in ("grey", "gray"):
                    from PIL import Image
                    with Image.open(preview) as image:
                        grey = image.convert("LA")
                    grey.save(preview)
                return BinaryResponse(preview.read_bytes(), "image/png", cache_control="no-store")
        export_projection_image(
            source_path, output_path, projection=drawn)
        # "Greyscale": the same picture as plain luminance.
        if _query_value(query, "tone") in ("grey", "gray"):
            from world.heightmap import greyscale_copy
            output_name = output_name[:-len(".png")] + "_grey.png"
            output_path = greyscale_copy(output_path, os.path.join(export_dir, output_name))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        output_path, download_name=f"{_stem(world_dir)}_{output_name}")


def get_heightmap(world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """The saved elevation as a 16-bit or 8-bit greyscale PNG, scale in its text.

    ``ground=bed`` asks for the ground under the ice sheets rather than the
    top of the ice."""
    try:
        if _query_value(query, "format") == "rebuild":
            from world.terrain_snapshot import export
            from world.flat_library import is_flat_world
            # Sheets keep different simulation records. Their portable
            # foundation contains the ground, never a globe's replay data.
            preserve = not is_flat_world(world_dir) and _query_value(query, "preserve_world") != "0"
            return FileResponse(export(world_dir, preserve_world=preserve), download_name=f"{_stem(world_dir)}_rebuild-map.npz",
                                content_type="application/octet-stream")
        from world.heightmap import export_heightmap
        ground = _query_value(query, "ground", "surface") or "surface"
        result = export_heightmap(world_dir, _query_value(query, "bits", "16") or "16", ground)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    bits = result["scale"]["bits"]
    suffix = "_bed" if ground == "bed" else ""
    return FileResponse(result["path"], download_name=f"{_stem(world_dir)}_heightmap_{bits}bit{suffix}.png",
                        content_type="image/png")


def get_engine_pack(world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """The World map's ground for Unity, Unreal Engine or Godot, as a zip
    (world/engine_pack.py): RAW heightmap, splatmaps, rivers, settlements."""
    try:
        from world.engine_pack import disc_grounds, world_ground, write_pack, write_sides
        sides = disc_grounds(world_dir)
        write = write_pack if sides is None else write_sides
        result = write(sides or world_ground(world_dir), os.path.join(world_dir, "exports"),
                       _query_value(query, "engine", "unity"), _query_value(query, "size"),
                       _query_value(query, "tiles", "1"))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type="application/zip", remove_after=True)


def print_tiles_response(ground: Any, world_dir: str, read: Callable[[str], Any]) -> RouteResponse:
    """Interlocking map tiles of ``ground`` (world/print_tiles.py): with
    ``plan=1`` what the set would be, as JSON; otherwise the zip. ``read``
    reads one query value. Shared by the World, continent and region maps."""
    from world.print_tiles import DEFAULTS, plan, write_tiles
    values = {key: read(key) or "" for key in DEFAULTS}
    if str(read("plan") or "") == "1":
        return JsonResponse(plan(ground, values))
    result = write_tiles(ground, os.path.join(world_dir, "exports"), values)
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type="application/zip", remove_after=True)


def get_print_tiles(world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """The World map cut into numbered interlocking tiles for a 3D printer
    (world/print_tiles.py): STL a tile, one 3MF, an assembly sheet PDF."""
    try:
        from world.engine_pack import world_ground
        from world.grid_for import world_config
        if (world_config(world_dir) or {}).get("world_shape") == "flat":
            return JsonResponse(error_body(Text(
                "A flat world is tiled from its continent and region maps: open one and export its tiles there")), 400)
        return print_tiles_response(world_ground(world_dir), world_dir,
                                    lambda name: _query_value(query, name, ""))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_svg(world_id: str, world_dir: str, _query: Query,
            _params: Mapping[str, str]) -> RouteResponse:
    """The world's vector map, redrawn from saved fields when it predates tracing.

    A world whose SVG is missing, or is the old one-rectangle-per-cell kind, is
    redrawn here from its numeric archive. When that redraw fails and an older
    SVG exists, the older one is served: it is the same world, drawn as cells
    rather than traced coastlines. When nothing exists the author is told why
    the redraw failed, rather than that the map was never there.
    """
    svg_path = os.path.join(world_dir, "vectors", "world_map.svg")
    failure: Exception | None = None
    try:
        from world.upsample import render_saved_svg, svg_needs_rebuild
        if svg_needs_rebuild(world_dir):
            svg_path = render_saved_svg(world_dir)
    except (FileNotFoundError, OSError, ValueError, KeyError) as exc:
        failure = exc
    if not os.path.exists(svg_path):
        if failure is not None:
            return JsonResponse({
                "error": ("The SVG map could not be redrawn from this world's "
                          f"saved fields: {failure}"),
            }, 404 if isinstance(failure, FileNotFoundError) else 500)
        return JsonResponse(error_body(Text("SVG map not found")), 404)
    from studio_routes.parsers import query_flag, BinaryResponse
    from world.presentation import load_presentation
    typography = load_presentation(world_dir).get("map_names")
    with_key = query_flag(_query, "key", False)
    download_name = f"{_stem(world_dir)}_world_map.svg"
    if typography or with_key:
        with open(svg_path, "rb") as source:
            body = source.read()
        if typography:
            from world.map_name_style import vector_sheet_style
            body = vector_sheet_style(body, typography)
        if with_key:
            from world.map_key import append_svg_key, catalog_key
            key = catalog_key(world_dir, "vector_sheet")
            if key is not None:
                body = append_svg_key(body, key)
                download_name = None
        return BinaryResponse(body, "image/svg+xml", body_etag=True, download_name=download_name)
    return FileResponse(svg_path, download_name=download_name, content_type="image/svg+xml")


def get_polyhedral_map(world_id: str, world_dir: str, query: Query,
                       params: Mapping[str, str]) -> RouteResponse:
    """The polyhedral world map (world/polyhedral_map.py): the icosahedron's
    twenty faces with a hex grid, climate bands, names and optional glue
    tabs, as PNG, SVG or PDF. ``land=picture`` warps the look on screen
    (``source`` and its choices, as the projection export) onto the faces."""
    refused = _no_globe(world_dir)
    if refused is not None:
        return refused
    land = _query_value(query, "land") or "picture"
    picture = None
    if land == "picture":
        source = _projection_source(world_dir, query, "Polyhedral")
        if isinstance(source, JsonResponse):
            return source
        picture = source[0]
    try:
        from world.polyhedral_map import export_polyhedral_map
        result = export_polyhedral_map(
            world_dir, picture=picture, fmt=_query_value(query, "format") or "png", land=land,
            size=_query_value(query, "size") or None,
            hexes=_query_value(query, "hexes", "10"),
            hex_numbers=_query_value(query, "hex_numbers", "0"),
            bands=_query_value(query, "bands", "1"),
            names=_query_value(query, "names", "1"),
            tabs=_query_value(query, "tabs", "0"),
            orientation=_query_value(query, "orientation") or None,
            folds=_query_value(query, "folds", "1"), lang=_query_value(query, "lang", "en"))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        result["path"], download_name=f"{_stem(world_dir)}_polyhedral_map.{result['format']}",
        content_type=result["content_type"])


def _globe_gore_options(query: Query) -> dict:
    return {"fmt": _query_value(query, "format") or "pdf",
            "gores": _query_value(query, "gores", "12"),
            "caps": _query_value(query, "caps", "0"),
            "paper": _query_value(query, "paper") or "a4",
            "orientation": _query_value(query, "orientation") or "auto",
            "fit": _query_value(query, "fit") or "largest"}


def get_globe_gores_plan(world_id: str, world_dir: str, query: Query,
                         params: Mapping[str, str]) -> RouteResponse:
    """How large the paper globe comes out on the paper chosen, and on how
    many sheets (world/globe_gores.py), before anything is drawn."""
    refused = _no_globe(world_dir)
    if refused is not None:
        return refused
    try:
        from world.globe_gores import plan_layout, plan_summary
        return JsonResponse(plan_summary(plan_layout(**_globe_gore_options(query))))
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def get_globe_gores(world_id: str, world_dir: str, query: Query,
                    params: Mapping[str, str]) -> RouteResponse:
    """Paper globe gores (world/globe_gores.py): 12 or 24 polyconic gores,
    optionally with polar caps, with glue tabs, cut and fold lines, laid out
    on A4, A3, Letter or Tabloid sheets as PDF or SVG. The land is the look
    on screen (``source`` and its choices, as the polyhedral map)."""
    refused = _no_globe(world_dir)
    if refused is not None:
        return refused
    source = _projection_source(world_dir, query, "Globe gores")
    if isinstance(source, JsonResponse):
        return source
    try:
        from world.globe_gores import export_globe_gores
        result = export_globe_gores(world_dir, picture=source[0], **_globe_gore_options(query))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        result["path"], download_name=f"{_stem(world_dir)}_globe_gores.{result['format']}",
        content_type=result["content_type"])


def _schematic_options(query: Query) -> dict:
    return {"fmt": _query_value(query, "format") or "svg",
            "network": _query_value(query, "network") or "all",
            "scope": _query_value(query, "scope") or "world",
            "stations": _query_value(query, "stations") or "hubs",
            "pace": _query_value(query, "pace") or "horse",
            "size": _query_value(query, "size") or "a3"}


def get_schematic_map_plan(world_id: str, world_dir: str, query: Query,
                           params: Mapping[str, str]) -> RouteResponse:
    """How many stations, interchanges and lines a schematic sheet with these
    choices holds, and the landmasses it could show (world/schematic_map.py)."""
    try:
        from world.schematic_map import plan
        return JsonResponse(plan(world_dir, **_schematic_options(query)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)


def get_schematic_map(world_id: str, world_dir: str, query: Query,
                      params: Mapping[str, str]) -> RouteResponse:
    """The world's roads, railways and sea lanes (or its trade, or its ley
    lines) as a transit diagram: lines at 0, 45 and 90 degrees, interchanges
    named, travel times on the lines, as SVG or vector PDF."""
    try:
        from world.schematic_map import export_schematic_map
        result = export_schematic_map(world_dir, **_schematic_options(query))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        result["path"], download_name=f"{_stem(world_dir)}_schematic_map.{result['format']}",
        content_type=result["content_type"])


def get_vector_map(world_id: str, world_dir: str, query: Query,
                   params: Mapping[str, str]) -> RouteResponse:
    """The layered vector map, as SVG or PDF, in the projection on screen.

    Drawn on request from the saved fields (a few seconds on a 1440-cell
    world), so it always carries the world's current names and style. The
    choices are the Export menu's: land fill, layers, paper, projection,
    the turn of the plain grid and, for a PDF, bleed and crop marks, an
    exact poster size and print colour (CMYK). A PDF's measured facts are
    kept beside it for get_vector_map_plan.
    """
    fmt = params.get("format") or "svg"
    try:
        from world.vector_map import export_vector_map
        if fmt == "pdf" and _query_value(query, "colour") == "cmyk":
            from world.pdf_cmyk import UNAVAILABLE, available
            if not available():
                return JsonResponse({"error": UNAVAILABLE, "reason": "cmyk_unavailable"}, 409)
        result = export_vector_map(world_dir, fmt=fmt, **_vector_map_options(query))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    from world.vector_map import vector_file_suffix
    suffix = vector_file_suffix(fmt, result["edges"], result["colour"])
    return FileResponse(
        result["path"],
        download_name=f"{_stem(world_dir)}_vector_map{suffix}.{fmt}",
        content_type=result["content_type"])


def _vector_map_options(query: Query) -> dict:
    """The vector map's choices from a query, as world.vector_map.clean_options takes them."""
    return {
        "projection": _query_value(query, "projection") or None,
        "centre_lon": _query_value(query, "centre_lon", "0") or "0",
        "land": _query_value(query, "land") or None,
        "layers": _query_value(query, "layers") or None,
        "size": _query_value(query, "size") or None,
        "wind_season": _query_value(query, "wind_season") or None,
        "graticule_step": _query_value(query, "graticule_step") or None,
        "edges": _query_value(query, "edges") or None,
        "realm_palette": _query_value(query, "realm_palette") or None,
        "page_width": _query_value(query, "page_width") or None,
        "page_height": _query_value(query, "page_height") or None,
        "page_unit": _query_value(query, "page_unit") or None,
        "colour": _query_value(query, "colour") or None,
        "style": _query_value(query, "style") or None,
        "lang": _query_value(query, "lang") or None,
    }


def get_vector_map_plan(world_id: str, world_dir: str, query: Query,
                        params: Mapping[str, str]) -> RouteResponse:
    """What a vector map with these choices will be (page size, the way it
    stands, relief resolution, colour) before it is drawn, and what the last
    PDF written with the same choices measured, while it is still that file."""
    try:
        from world.vector_map import vector_map_plan
        if query_flag(query, "preview", False):
            from world.vector_map import build_vector_map, to_svg
            # An image-only preview. Do not write an export or serve authored
            # SVG as an active same-origin document.
            options = _vector_map_options(query)
            options.update(colour="srgb")
            drawing = build_vector_map(world_dir, fmt="svg", **options)
            return BinaryResponse(to_svg(drawing).encode("utf-8"), "application/octet-stream",
                                  cache_control="no-store")
        fmt = "pdf" if _query_value(query, "format") == "pdf" else "svg"
        from world.glyph_fallback import with_script_font_notice
        from world.ui_text import sidecars
        return JsonResponse(sidecars(with_script_font_notice(
            vector_map_plan(world_dir, fmt=fmt, **_vector_map_options(query)), world_dir)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def _star_poster_options(query: Query) -> dict:
    from world.ui_text import language

    return {"size": _query_value(query, "size") or "poster-24x36",
            "page_width": _query_value(query, "page_width") or None,
            "page_height": _query_value(query, "page_height") or None,
            "page_unit": _query_value(query, "page_unit") or None,
            "colour": _query_value(query, "colour") or "cmyk",
            "language": language(_query_value(query, "lang", "en")),
            "orrery": _query_value(query, "orrery") == "1",
            "day": _query_value(query, "day", "0")}


def get_star_poster_plan(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    from world.star_chart import poster_plan
    try:
        from world.glyph_fallback import with_script_font_notice
        from world.ui_text import sidecars
        return JsonResponse(sidecars(with_script_font_notice(
            poster_plan(world_dir, **_star_poster_options(query)), world_dir)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_star_poster(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.star_chart import export_poster
    from world.vector_map import vector_file_suffix

    try:
        options = _star_poster_options(query)
        result = export_poster(world_dir, **options)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    suffix = vector_file_suffix("pdf", "margins", result["colour"])
    return FileResponse(result["path"], download_name=f"{_stem(world_dir)}_star_poster{suffix}.pdf",
                        content_type="application/pdf")


def _features_document(world_dir: str) -> dict:
    """The saved features with the coastline traced fresh from the land mask.

    Shared by the GeoJSON and GeoPackage exports, so the two always carry the
    same features.
    """
    import numpy as np
    from world.terrain_interchange import land_features
    try:
        with open(os.path.join(world_dir, "world_features.geojson"), encoding="utf-8") as stream:
            document = json.load(stream)
    except FileNotFoundError:
        document = {"type": "FeatureCollection", "features": []}
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        land = saved["land"] if "land" in saved else saved["elevation"] > 0
        features = [feature for feature in document.get("features", [])
                    if (feature.get("properties") or {}).get("type") != "Land"]
        # The realms, the cities and towns the saved file leaves out, and
        # the author's story pins (world/gis_places.py).
        from world.gis_places import geojson_features as place_features
        places = place_features(world_dir, saved, features)
        document["features"] = [land_features(land), *features, *places]
    # Pinpointed mineral and gem deposits (world/deposits.py): one more
    # GeoJSON type, so one more GeoPackage layer.
    from world.deposits import geojson_features
    document["features"].extend(geojson_features(world_dir))
    # Volcanoes, caves, coastal landforms and hotspot tracks
    # (world/geosites.py), likewise one layer per type.
    from world.geosites import geojson_features as geosite_features
    document["features"].extend(geosite_features(world_dir))
    # The author's own regions (world/own_regions.py): one more layer.
    from world.own_regions import geojson_features as region_features
    document["features"].extend(region_features(world_dir))
    # The author's Underworld edits (world/underworld_edits.py), when there
    # are any; a world with no edits file keeps the document it had.
    from world.gis_places import underworld_features
    document["features"].extend(underworld_features(world_dir))
    from world.gis_places import reading_order
    document["features"].sort(key=reading_order)
    return document


def _radius_km(world_dir: str) -> float | None:
    try:
        summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        return float((summary.get("planet") or {}).get("radius_km") or 0) or None
    except (OSError, ValueError, TypeError):
        return None


def geojson_download(world_dir: str, document: dict, selection: str,
                     tag: str = "") -> RouteResponse:
    """Keep the coordinate system and other collection metadata for every
    subset. ``tag`` names the file further (a two-sided disc's face)."""
    if selection not in {"all", "rivers", "outline"}:
        return JsonResponse(error_body(Text("Choose All, Just rivers or Just outline.")), 400)
    name = "features"
    if selection != "all":
        kinds = ({"river reach", "river", "rivers"} if selection == "rivers"
                 else {"land", "landmass", "world_outline", "rim"})

        def selected(feature: Mapping[str, Any]) -> bool:
            properties = feature.get("properties") or {}
            return any(str(properties.get(key, "")).lower() in kinds for key in ("kind", "type"))

        document = {**document, "features": [f for f in document["features"] if selected(f)]}
        name = selection
    if tag:
        name = f"{name}_{tag}"
    import tempfile
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"world_{name}.geojson")
    fd, temp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(document, stream, allow_nan=False)
        replace_file(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_{name}.geojson",
                        content_type="application/geo+json")


def get_geojson(world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str], *, features: Callable[[str], dict] | None = None) -> RouteResponse:
    from world.disc_worlds import disc_of, geojson, two_sided
    selection = _query_value(query, "features", "all")
    # A two-sided disc exports each face on its own (world/disc_faces.py).
    face = _query_value(query, "face", "front")
    if face not in ("front", "back"):
        return JsonResponse(error_body(Text("Choose the front or the back")), 400)
    tag = ""
    try:
        if os.path.isfile(os.path.join(world_dir, "world_data.npz")):
            disc = disc_of(world_dir)
            if two_sided(disc):
                tag = face
            document = (geojson(world_dir, face) if disc is not None
                        else (features or _features_document)(world_dir))
        else:
            saved = _saved_file(world_id, world_dir, "world_features.geojson",
                                download_name=f"{_stem(world_dir)}_features.geojson",
                                content_type="application/geo+json", missing_message="GeoJSON not found")
            if selection == "all" or isinstance(saved, JsonResponse):
                return saved
            with open(saved.path, encoding="utf-8") as stream:
                document = json.load(stream)
        return geojson_download(world_dir, document, selection, tag)
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
        return JsonResponse(error_body(Text("Could not export GeoJSON: {error}", error=str(exc))), 400)


def get_geopackage(world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str], *, features: Callable[[str], dict] | None = None) -> RouteResponse:
    """The mapped features as a GeoPackage: one layer per kind, own CRS."""
    from world.geopackage import write
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse(error_body(Text("This world has no saved terrain to export")), 404)
    manifest = load_manifest(world_dir) or {}
    try:
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, "world_features.gpkg")
        write((features or _features_document)(world_dir), target,
              radius_km=_radius_km(world_dir) or 6371.0,
              world_name=str(manifest.get("name") or world_id))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export the GeoPackage: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_features.gpkg",
                        content_type="application/geopackage+sqlite3")


def get_roll_table(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    from world.roll_tables import read, foundry
    try:
        identifier = _query_value(query, 'id', '')
        table = next((row for row in read(world_dir)['tables'] if row['id'] == identifier), None)
        if table is None:
            return JsonResponse(error_body(Text("That roll table is no longer in this world")), 404)
        return JsonResponse(foundry(table))
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_foundry_module(world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world.foundry_module import NotReady, export
    try:
        path = export(world_dir)
    except NotReady as exc:
        return JsonResponse({'error': str(exc), 'reason': 'foundry_not_ready'}, 409)
    except FileNotFoundError as exc:
        return JsonResponse({'error': f'A saved Foundry source is unavailable: {exc}'}, 404)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse({'error': f'Could not export the Foundry module: {error_text(exc)}'}, 400)
    # Each export writes its own uniquely named zip (concurrent downloads
    # never share one); it is removed once sent rather than left in exports/.
    return FileResponse(path, download_name=f'{_stem(world_dir)}_foundry_module.zip',
                        content_type='application/zip', remove_after=True)


def get_free_reader(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.free_reader import build, FILENAME
    import tempfile
    directory = os.path.join(world_dir, 'exports')
    if os.path.islink(directory):
        return JsonResponse(error_body(Text("Reader exports must stay inside this project.")), 400)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.tmp-reader-', dir=directory)
    target = os.path.join(directory, FILENAME)
    try:
        with os.fdopen(fd, 'wb') as stream: stream.write(build())
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    return FileResponse(target, download_name=FILENAME, content_type='text/html; charset=utf-8')


def get_reader_packet(world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """A reader's companion: the entries the author chose, the map, the names and the history."""
    from world.reader_packet import PARTS, build
    entries = [part for part in _query_value(query, "entries", "").split(",") if part]
    parts = [part for part in _query_value(query, "parts", ",".join(PARTS)).split(",") if part]
    try:
        built = build(world_dir, entries, _query_value(query, "title", ""), parts)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, "reader-companion.zip")
        atomic_write_bytes(target, built["zip"])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(Text("Could not write the companion: {error}", error=error_text(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_reader_companion.zip",
                        content_type="application/zip")


def get_player_vault(world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """One campaign's Compendium for its players: a vault of only what they know."""
    from world.player_vault import build
    campaign = _query_value(query, "campaign", "")
    try:
        built = build(world_dir, campaign or None)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"player-vault-{built['campaign']}.zip")
        atomic_write_bytes(target, built["zip"])
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not build the player vault: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_player_vault.zip",
                        content_type="application/zip")


def get_player_atlas(world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """One campaign's bound atlas for its players, from plates already drawn.

    Drawing the plates is a background job (``player-atlas/render``); this
    only binds them, which takes a second or two. Plates not drawn, or drawn
    under rules or plates that have since changed, answer 409 so the page
    starts the job. ``partial=1`` binds a book missing plates that did not
    fit in memory, when the author asks for it by name.
    """
    from world.pdf_atlas import DEFAULT_EDGES, DEFAULT_PAGE, atlas_file_suffix
    from world.player_atlas import NotDrawn, export
    campaign = _query_value(query, "campaign", "")
    page = _query_value(query, "page", DEFAULT_PAGE)
    edges = _query_value(query, "edges", DEFAULT_EDGES)
    try:
        result = export(world_dir, campaign or None, page=page, edges=edges,
                        allow_partial=_query_value(query, "partial", "") == "1")
    except NotDrawn as exc:
        return JsonResponse({**error_body(exc), "reason": "player_atlas_not_drawn"}, 409)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not bind the player atlas: {error}", error=str(exc))), 400)
    return FileResponse(
        result["path"],
        download_name=f"{_stem(world_dir)}_player_atlas_{page}{atlas_file_suffix(True, edges)}.pdf",
        content_type="application/pdf")


def get_token_sheet(world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """Printable tokens for one campaign's table, by its player rules.

    ``characters=all`` adds every character page, met or not: asked for by
    name, never the default.
    """
    from world.token_sheets import export
    campaign = _query_value(query, "campaign", "")
    page = _query_value(query, "page", "a4")
    every = _query_value(query, "characters", "") == "all"
    try:
        result = export(world_dir, campaign or None, page=page, every_character=every)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(result["path"],
                        download_name=f"{_stem(world_dir)}_tokens_{page}{'_every_character' if every else ''}.pdf",
                        content_type="application/pdf")


def get_mesh(world_id: str, world_dir: str, query: Query,
             params: Mapping[str, str]) -> RouteResponse:
    """Export the saved terrain as a mesh, at the detail the caller asked for.

    The default is the world's own grid. It used to be a fixed 256 samples
    across, which on a Full world is 3.2% of the cells the simulation solved,
    with nothing anywhere saying so.
    """
    from world.terrain_interchange import export_mesh
    kind = params["kind"]
    # ``print=solid`` asks for a closed solid in millimetres for a 3D printer
    # rather than the open surface in metres that GIS and 3D tools read.
    printed = None
    if _query_value(query, "print", "") in {"1", "solid", "true"}:
        # ``shape=globe`` asks for the relief on a sphere instead of a slab;
        # its own settings are read only then (world/print_globe.py).
        printed = {key: _query_value(query, key, "") for key in (
            "width_mm", "relief_mm", "base_mm", "sea", "shape", "diameter_mm", "exaggeration",
            "body", "wall_mm", "stand", "drain", "split")}
    detail = _query_value(query, "detail", "full" if printed is None else "half")
    try:
        path = export_mesh(world_dir, kind, detail, printed)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    name = os.path.splitext(os.path.basename(path))[0].replace("-", "_")
    types = {"stl": "model/stl", "glb": "model/gltf-binary", "obj": "model/obj"}
    return FileResponse(path, download_name=f"{_stem(world_dir)}_{name}.{kind}",
                        content_type=types[kind])


def get_kml(world_id: str, world_dir: str, _query: Query,
            _params: Mapping[str, str]) -> RouteResponse:
    """Named places, routes and modelled mineral/fuel deposits as KML."""
    import tempfile
    from world.kml_export import places_kml
    try:
        document = places_kml(world_dir)["kml"]
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, "places.kml")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(document)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export KML: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_places.kml",
                        content_type="application/vnd.google-earth.kml+xml")


def get_lexicon_export(world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """The world's lexicon as CSV, TSV, JSON, Markdown (a page) or a
    Markdown dictionary (``format=dictionary``)."""
    import tempfile
    from world.lexicon import export
    try:
        fmt = _query_value(query, "format", "csv")
        family = _query_value(query, "family", "") or None
        text, extension = export(world_dir, fmt, family=family)
        # The dictionary is its own page beside the Markdown table.
        what = "dictionary" if str(fmt).lower() == "dictionary" else "lexicon"
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"{what}.{extension}")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write(text)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export the lexicon: {error}", error=str(exc))), 400)
    content_types = {
        "csv": "text/csv",
        "tsv": "text/tab-separated-values",
        "json": "application/json",
        "md": "text/markdown",
    }
    return FileResponse(target, download_name=f"{_stem(world_dir)}_{what}.{extension}",
                        content_type=content_types.get(extension, "text/plain"))


def get_interactive(world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """The world map as one offline HTML page whose places can be clicked."""
    import tempfile
    from world.interactive_map import build
    source = _query_value(query, "source", "relief")
    try:
        page = build(world_dir, source)["html"]
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"interactive-map-{source}.html")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(page)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not build the interactive map: {error}", error=str(exc))), 400)
    # Sent as a download (attachment), never shown inside the app's origin.
    return FileResponse(target, download_name=f"{_stem(world_dir)}_interactive_map.html",
                        content_type="text/html; charset=utf-8")


def get_offline_web_map(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    from world.offline_web_map import build, estimate

    try:
        players = query_flag(query, "players")
        campaign = _query_value(query, "campaign", "") or None
        if query_flag(query, "estimate"):
            return JsonResponse(estimate(world_dir, players, campaign))
        path = build(world_dir, for_players=players, campaign_id=campaign,
                     language=_query_value(query, "language", "en"))
        name = "player-web-map.zip" if players else f"{_stem(world_dir)}_web-map.zip"
        return FileResponse(path, download_name=name, content_type="application/zip", remove_after=True)
    except KeyError:
        return JsonResponse(error_body(Text("Choose a campaign before exporting a player web map.")), 404)
    except (OSError, TypeError, ValueError) as error:
        return JsonResponse(error_body(error), 400)


def get_world_website(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    from world.world_website import build, estimate

    try:
        players = query_flag(query, "players")
        campaign = _query_value(query, "campaign", "") or None
        max_level = _query_value(query, "max_level", "") or None
        if query_flag(query, "estimate"):
            return JsonResponse(estimate(world_dir, players=players, campaign_id=campaign, max_level=max_level))
        path = build(world_dir, players=players, campaign_id=campaign,
                     theme=_query_value(query, "theme", "parchment"),
                     max_level=max_level,
                     language=_query_value(query, "language", "en"))
        name = "player-world-website.zip" if players else f"{_stem(world_dir)}_world-website.zip"
        return FileResponse(path, download_name=name, content_type="application/zip", remove_after=True)
    except KeyError:
        return JsonResponse(error_body(Text("Choose a campaign before exporting a player world website.")), 404)
    except (OSError, TypeError, ValueError) as error:
        return JsonResponse(error_body(error), 400)


def get_dynasty_poster(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world import dynasty
    try:
        fmt = (_query_value(query, "format", "svg") or "svg").lower()
        if fmt not in ("svg", "pdf"):
            raise ValueError(Text("Choose SVG or PDF."))
        throne_id = _query_value(query, "throne", "") or None
        stem = _stem(world_dir)
        if fmt == "pdf":
            data = dynasty.poster_pdf(world_dir, throne_id=throne_id)
            return BinaryResponse(data, "application/pdf", cache_control="no-store")
        text = dynasty.poster_svg(world_dir, throne_id=throne_id)
        return BinaryResponse(text.encode("utf-8"), "image/svg+xml; charset=utf-8", cache_control="no-store")
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def get_world_bible(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.world_bible import build, contents

    try:
        players = query_flag(query, "players")
        if query_flag(query, "preview"):
            try:
                return JsonResponse(contents(world_dir, players=players,
                                             campaign_id=_query_value(query, "campaign", "") or None,
                                             language=_query_value(query, "language", "en")))
            except KeyError:
                return JsonResponse(error_body(Text("Choose a campaign before exporting a player World Bible.")))
        format = _query_value(query, "format", "pdf")
        path = build(world_dir, format=format, players=players,
                     campaign_id=_query_value(query, "campaign", "") or None,
                     language=_query_value(query, "language", "en"))
        stem = "player-world-bible" if players else f"{_stem(world_dir)}_world-bible"
        return FileResponse(path, download_name=f"{stem}.{format}", remove_after=True,
                            content_type="application/epub+zip" if format == "epub" else "application/pdf")
    except KeyError:
        return JsonResponse(error_body(Text("Choose a campaign before exporting a player World Bible.")), 404)
    except (OSError, ValueError, TypeError, zipfile.BadZipFile) as error:
        return JsonResponse(error_body(error), 400)


def get_player_handout(world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """One campaign's player view as an offline page players can keep."""
    import tempfile
    from world.player_handout import build
    campaign = _query_value(query, "campaign", "")
    try:
        built = build(world_dir, campaign or None)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"player-handout-{built['campaign']}.html")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(built["html"])
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not build the player handout: {error}", error=str(exc))), 400)
    # Sent as a download (attachment), never shown inside the app's origin.
    return FileResponse(target, download_name=f"{_stem(world_dir)}_player_handout.html",
                        content_type="text/html; charset=utf-8")


def get_campaign_board(world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """One campaign's board as the game master's Markdown: every card, hidden ones too."""
    import tempfile
    from world.campaign import board_markdown
    try:
        built = board_markdown(world_dir, _query_value(query, "campaign", "") or None)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"campaign-board-{built['campaign']}.md")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                stream.write(built["markdown"])
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not export the campaign board: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_campaign_board.md",
                        content_type="text/markdown")


def get_session_sheet(world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """The game master's session sheet (world/session_sheet.py): one printed
    page, or its Markdown with ``format=md``. Its rumours and encounters are
    rolled afresh each time."""
    import tempfile
    from world import session_sheet
    try:
        fmt = _query_value(query, "format", "pdf")
        if fmt not in ("pdf", "md"):
            raise ValueError("The session sheet downloads as PDF or Markdown")
        sheet = session_sheet.build(world_dir, _query_value(query, "campaign", "") or None)
        data = (session_sheet.pdf(sheet, _query_value(query, "paper", "a4")) if fmt == "pdf"
                else session_sheet.markdown(sheet).encode("utf-8"))
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"session-sheet-{sheet['campaign']}.{fmt}")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except KeyError as exc:
        return JsonResponse({"error": error_text(exc)}, 404)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_session_sheet.{fmt}",
                        content_type="application/pdf" if fmt == "pdf" else "text/markdown")


def get_lore_wiki(world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """The Chronicle, Living History, trade runs and pins as a linked
    Markdown wiki, zipped (world/lore_wiki.py). Read only: nothing is written
    to the world."""
    from world.lore_wiki import wiki_zip
    from world.ui_text import language
    try:
        body = wiki_zip(world_dir, language(_query_value(query, "lang", "en")))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(body, "application/zip", download_name=f"{_stem(world_dir)}_lore_wiki.zip")


def get_player_chronicle(world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """The player-safe Chronicle booklet as PDF, or Markdown with ``format=md``."""
    import tempfile
    from world import player_chronicle
    try:
        fmt = _query_value(query, "format", "pdf")
        if fmt not in ("pdf", "md"):
            raise ValueError("The player chronicle downloads as PDF or Markdown")
        campaign = _query_value(query, "campaign", "") or None
        if fmt == "pdf":
            data = player_chronicle.pdf(world_dir, campaign, paper=_query_value(query, "paper", "a4"))
        else:
            data = player_chronicle.markdown(player_chronicle.contents(world_dir, campaign)).encode("utf-8")
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"player-chronicle.{fmt}")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_player_chronicle.{fmt}",
                        content_type="application/pdf" if fmt == "pdf" else "text/markdown")


def get_mbtiles(world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> RouteResponse:
    """A saved whole-world sheet as an MBTiles pyramid for GIS and map apps."""
    from world.mbtiles import build
    source = _query_value(query, "source", "relief")
    manifest = load_manifest(world_dir) or {}
    summary_path = os.path.join(world_dir, "world_summary.json")
    radius = None
    try:
        with open(summary_path, encoding="utf-8") as stream:
            radius = float(((json.load(stream).get("planet") or {}).get("radius_km")) or 0) or None
    except (OSError, ValueError, TypeError):
        radius = None
    try:
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"{source}.mbtiles")
        build(world_dir, target, source, str(manifest.get("name") or world_id), radius)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not build the tiles: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_{source}.mbtiles",
                        content_type="application/x-sqlite3")


def get_xyz_tiles(world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """The MBTiles pyramid as a zip of {z}/{x}/{y}.jpg folders, for web maps."""
    import tempfile
    from world.mbtiles import build_xyz
    source = _query_value(query, "source", "relief")
    manifest = load_manifest(world_dir) or {}
    radius = None
    try:
        with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as stream:
            radius = float(((json.load(stream).get("planet") or {}).get("radius_km")) or 0) or None
    except (OSError, ValueError, TypeError):
        radius = None
    directory = os.path.join(world_dir, "exports")
    try:
        os.makedirs(directory, exist_ok=True)
        # Each request its own zip, removed once sent.
        descriptor, target = tempfile.mkstemp(prefix=".xyz-tiles-", suffix=".zip", dir=directory)
        os.close(descriptor)
        build_xyz(world_dir, target, source, str(manifest.get("name") or world_id), radius)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(Text("Could not build the tiles: {error}", error=str(exc))), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_{source}_tiles.zip",
                        content_type="application/zip", remove_after=True)


def get_vtt_map(world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> RouteResponse:
    from world import vtt_maps
    try:
        keys = ('north', 'south', 'west', 'east')
        values = [_query_value(query, key, '') for key in keys]
        if any(values) and not all(values):
            raise ValueError('Provide all four regional bounds')
        bounds = dict(zip(keys, map(float, values))) if all(values) else None
        kind = _query_value(query, 'format', 'dd2vtt')
        options = dict(long_side=int(_query_value(query, 'px', '4096')),
            stamp_style=_query_value(query, 'stamps', 'drawn'), names=query_flag(query, 'names', True),
            borders=query_flag(query, 'borders', False), numbers=query_flag(query, 'numbers', True),
            compass=query_flag(query, 'compass', True), pins=query_flag(query, 'pins', True),
            pin_names=query_flag(query, 'pin_names', True), players=query_flag(query, 'players', False),
            grid=_query_value(query, 'grid', 'pointy'), numbering=_query_value(query, 'numbering', 'ccrr'))
        path, _meta = vtt_maps.export(world_dir, kind, float(_query_value(query, 'size_km', '100')), bounds,
            project_id=_query_value(query, 'project', ''), reference=query_flag(query, 'reference', False), options=options,
            world_material=query_flag(query, 'world_material', True), pin_mode=_query_value(query, 'pin_mode', 'sparse'))
        return FileResponse(path, download_name=f'{_stem(world_dir)}.atlas-collection.zip' if kind == 'atlas' else f'{_stem(world_dir)}_{kind}_map.zip', content_type='application/zip', remove_after=True)
    except vtt_maps.NotReady as exc:
        return JsonResponse({'error': str(exc), 'reason':'vtt_not_ready'}, 409)
    except MemoryError:
        return JsonResponse(error_body(Text("Choose a smaller VTT picture or region for the memory "
                                            "available.")), 409)
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_hexcrawl(world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> RouteResponse:
    """A region as a hexcrawl sheet: a table, a hex map and a note, zipped.

    With ``format=png`` the same hexes come as an illustrated hex map
    (world/hex_map.py) instead, and ``preview=1`` returns a small one inline.
    """
    import tempfile
    from world.hexcrawl import archive
    try:
        size = float(_query_value(query, "size_km", "100"))
        keys = ("north", "south", "west", "east")
        bounds = ({key: float(_query_value(query, key)) for key in keys}
                  if all(_query_value(query, key) for key in keys) else None)
        if _query_value(query, "format", "sheet") in ("png", "poster"):
            return _hex_map(world_id, world_dir, query, size, bounds)
        if _query_value(query, "format", "sheet") == "key":
            # The keyed booklet alone, printed: the GM's or the players'.
            from world.hex_key import booklet_pdf
            from world.hexcrawl import child_sheet
            sheet = child_sheet(world_dir, size, bounds, _query_value(query, "project", ""),
                                grid=_query_value(query, "grid", "pointy"),
                                numbering=_query_value(query, "numbering", "ccrr"))
            players = query_flag(query, "players", False)
            data = booklet_pdf(world_dir, sheet, players=players, paper=_query_value(query, "paper", "a4"))
            suffix = "-players" if players else ""
            directory = os.path.join(world_dir, "exports")
            os.makedirs(directory, exist_ok=True)
            target = os.path.join(directory, f"hex-key{suffix}-{size:g}km.pdf")
            fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                replace_file(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            return FileResponse(target, download_name=f"{_stem(world_dir)}_hex_key{suffix.replace('-', '_')}_{size:g}km.pdf",
                                content_type="application/pdf")
        # A child map's sheet is read as its hex map is: from its refinement.
        data, _sheet = archive(world_dir, size, bounds, project_id=_query_value(query, "project", ""),
                               grid=_query_value(query, "grid", "pointy"),
                               numbering=_query_value(query, "numbering", "ccrr"),
                               nest=int(_query_value(query, "nest", "0") or 0))
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"hexcrawl-{size:g}km.zip")
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_hexcrawl_{size:g}km.zip",
                        content_type="application/zip")


def _hex_map(world_id: str, world_dir: str, query: Query, size: float,
             bounds: Any) -> RouteResponse:
    """The illustrated hex map: a PNG download, or a small preview inline."""
    import tempfile
    from world import hex_map
    options = {
        "long_side": int(_query_value(query, "px", str(hex_map.DEFAULT_LONG_SIDE))),
        "stamp_style": _query_value(query, "stamps", "drawn"),
        "names": query_flag(query, "names", True),
        "borders": query_flag(query, "borders", False),
        "numbers": query_flag(query, "numbers", True),
        "compass": query_flag(query, "compass", True),
        # The map's pins, and a child map read as its own map (its refined
        # rivers and its pins) rather than as a window on the world.
        "pins": query_flag(query, "pins", True),
        "pin_names": query_flag(query, "pin_names", True),
        "project_id": _query_value(query, "project", ""),
        # A players' copy leaves out what player mode keeps from players.
        "players": query_flag(query, "players", False),
        # The sheet's grid and numbers: the picture is laid as the sheet is.
        "grid": _query_value(query, "grid", "pointy"),
        "numbering": _query_value(query, "numbering", "ccrr"),
    }
    too_big = ("This hex map needs more memory than this computer has free. "
               "Choose a smaller size in pixels, or larger hexes.")
    if query_flag(query, "preview", False):
        try:
            data, _meta = hex_map.png(world_dir, size, bounds, preview=True, **options)
        except MemoryError:
            return JsonResponse({"error": too_big}, 409)
        return BinaryResponse(data, content_type="image/png", cache_control="no-store")
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    if _query_value(query, "format", "png") == "poster":
        # Printed across pages: one hex to the inch, or to fill the pages.
        from world import poster_print
        chosen = poster_print.options(lambda key, default: _query_value(query, key, default))
        try:
            image, meta = hex_map.render(world_dir, size, bounds, **options)
        except MemoryError:
            return JsonResponse({"error": too_big}, 409)
        if _query_value(query, "scale", "") == "hex_inch":
            chosen = {key: chosen[key] for key in ("paper", "orientation")}
            chosen["px_per_inch"] = float(meta["hex_width_px"])
        data, shape = poster_print.tile(image, title=f"{size:g} km hexes", **chosen)
        target = os.path.join(directory, f"hexmap-{size:g}km-poster.pdf")
        with open(target, "wb") as stream:
            stream.write(data)
        return FileResponse(target, download_name=f"{_stem(world_dir)}_hexmap_{size:g}km_poster.pdf",
                            content_type="application/pdf")
    target = os.path.join(directory, f"hexmap-{size:g}km-{options['long_side']}px.png")
    fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(fd)
    try:
        hex_map.write_png(world_dir, temporary, size, bounds, **options)
        replace_file(temporary, target)
    except MemoryError:
        return JsonResponse({"error": too_big}, 409)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return FileResponse(target, download_name=f"{_stem(world_dir)}_hexmap_{size:g}km.png",
                        content_type="image/png")


def get_pdf_atlas(world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """Bind the rendered plates into one print-ready PDF and return it.

    Synchronous, like the other export routes: a real eleven-plate atlas at A3
    measured 7.3 seconds. The plates themselves are the expensive part and they
    already exist by the time anyone can ask for this.
    """
    from world.pdf_atlas import (DEFAULT_COLOUR, DEFAULT_EDGES, DEFAULT_PAGE,
                                 atlas_file_suffix, export_pdf_atlas)
    from world.atlas_freshness import AtlasNeedsReview, AtlasSourceChanged, file_hash

    page = _query_value(query, "page", DEFAULT_PAGE)
    labelled = _query_value(query, "labels", "named") != "unlabelled"
    edges = _query_value(query, "edges", DEFAULT_EDGES)
    colour = _query_value(query, "colour", DEFAULT_COLOUR)
    try:
        if query_flag(query, 'saved', False):
            from world.pdf_atlas import PAGE_SIZES_MM, COLOURS, EDGES
            if page not in PAGE_SIZES_MM or edges not in EDGES or colour not in COLOURS:
                raise ValueError('Choose a supported paper, page edge and colour.')
            path = os.path.join(world_dir, 'exports',
                                f'atlas-{page}{atlas_file_suffix(labelled, edges, colour)}.pdf')
            from world.manifest import read_json
            record = read_json(path + '.json', {}) or {}
            if (not record or record.get('pdf_hash') != file_hash(path)
                    or record.get('source_fingerprint') != _query_value(query, 'source_fingerprint')):
                return JsonResponse(error_body(Text("The requested edition is unavailable or was replaced. "
                                                    "Read the export plan again.")), 409)
            # The world's export stem, as a freshly bound edition is named.
            return FileResponse(path, content_type='application/pdf', download_name=(
                f"{_stem(world_dir)}_atlas_{page}{atlas_file_suffix(labelled, edges, colour)}.pdf"))
        result = export_pdf_atlas(world_dir, page=page, labelled=labelled,
                                  edges=edges, colour=colour,
                                  allow_older=query_flag(query, 'allow_older', False))
    except (AtlasNeedsReview, AtlasSourceChanged) as exc:
        return JsonResponse({'error': str(exc), 'reason': 'atlas_needs_review'}, 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        result["path"],
        download_name=f"{_stem(world_dir)}_atlas_{page}{atlas_file_suffix(labelled, edges, colour)}.pdf",
        content_type="application/pdf")


def get_pdf_atlas_plan(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """What binding would produce, so the size is known before the wait."""
    from world.pdf_atlas import DEFAULT_COLOUR, DEFAULT_EDGES, DEFAULT_PAGE, atlas_plan

    try:
        from world.glyph_fallback import with_script_font_notice
        from world.ui_text import sidecars
        return JsonResponse(sidecars(with_script_font_notice(atlas_plan(
            world_dir,
            page=_query_value(query, "page", DEFAULT_PAGE),
            labelled=_query_value(query, "labels", "named") != "unlabelled",
            edges=_query_value(query, "edges", DEFAULT_EDGES),
            colour=_query_value(query, "colour", DEFAULT_COLOUR),
            allow_older=query_flag(query, 'allow_older', False)), world_dir)))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_script_fonts(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """Which Chinese, Japanese or Korean names this computer cannot draw.
    Han alone is named as Chinese or Japanese characters."""
    from world.glyph_fallback import world_script_font_notice
    from world.ui_text import sidecars
    extra = []
    for key in ("title", "subtitle", "author", "blurb", "name", "text"):
        extra.extend(str(value) for value in (query.get(key) or ()) if value)
    return JsonResponse(sidecars(world_script_font_notice(world_dir, extra)))


def get_vector_zip(world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    """The world sheet as SVG with its GeoJSON, each as its own export sends
    it: the zip a build saves holds neither the realms, towns and pins the
    GeoJSON export adds nor anything edited since."""
    name = f"{_stem(world_dir)}_vectors_bundle.zip"
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return _saved_file(world_id, world_dir, "vectors_bundle.zip", download_name=name,
                           content_type="application/zip", missing_message="Vector bundle zip not found")
    import tempfile
    import zipfile
    parts = []
    for member, adapter in (("world_map.svg", get_svg), ("world_features.geojson", get_geojson)):
        part = adapter(world_id, world_dir, {}, {})
        if part.status != 200:
            return part
        parts.append((member, part))
    directory = os.path.join(world_dir, "exports")
    if os.path.islink(directory):
        return JsonResponse(error_body(Text("Exports must stay inside their world.")), 400)
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".vectors-", suffix=".zip", dir=directory)
    os.close(descriptor)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for member, part in parts:
                if isinstance(part, FileResponse):
                    archive.write(part.path, member)
                else:
                    archive.writestr(member, part.body)
    except BaseException:
        os.unlink(temporary)
        raise
    return FileResponse(temporary, download_name=name, content_type="application/zip", remove_after=True)


#: The map pack: the everyday deliverables in one zip, each drawn by its own
#: route exactly as the Export menu draws it. (file in the zip, route, query)
MAP_PACK = (
    ("maps/relief.png", get_projection, {"projection": ["equirectangular"]}),
    ("maps/relief-robinson.png", get_projection, {"projection": ["robinson"]}),
    ("maps/biomes.png", get_projection, {"projection": ["equirectangular"], "source": ["biomes"]}),
    ("vector/vector-map.svg", get_vector_map, {}),
    ("vector/vector-map.pdf", get_vector_map, {}),
    ("gis/features.geojson", None, {}),
    ("gis/features.gpkg", None, {}),
    ("gis/places.kml", None, {}),
    ("gis/relief.mbtiles", None, {}),
    ("terrain/heightmap-16bit.png", get_heightmap, {"bits": ["16"]}),
)
MAP_PACK_README = """{name}: map pack

Exported by CartoVox. Every file is drawn from the saved world, as the
Export menu draws it on its own.

maps/relief.png              the relief sheet, equirectangular (2:1, longitude
                             and latitude straight across)
maps/relief-robinson.png     the same sheet in the Robinson projection
maps/biomes.png              biomes, equirectangular
vector/vector-map.svg        layered vector map for Inkscape or Illustrator,
                             names as live text, A3, in the world's projection
vector/vector-map.pdf        the same vector map as a one-page PDF
gis/features.geojson         coastline, realms, settlements, roads, rivers,
                             story pins and more, in this world's own degrees
gis/features.gpkg            the same features as GeoPackage layers (QGIS,
                             ArcGIS), with this planet's radius as its CRS
gis/places.kml               named places for Google Earth
gis/relief.mbtiles           relief tiles for map apps and tile servers
terrain/heightmap-16bit.png  16-bit greyscale height; its scale is in the
                             PNG's text

Not included, from the Export menu: the bound atlas, Foundry module, STL and
glTF terrain, hexcrawl, interactive map and the complete project backup.
{missing}"""


def get_map_pack(world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> RouteResponse:
    """The everyday deliverables in one zip: pictures, vector, GIS, terrain."""
    import tempfile
    import zipfile
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse(error_body(Text("This world has no saved terrain to export")), 404)
    from functools import lru_cache, partial
    # Both formats in this download describe the same coastline and places.
    features = lru_cache(maxsize=1)(_features_document)
    adapters = {"gis/features.geojson": partial(get_geojson, features=features),
                "gis/features.gpkg": partial(get_geopackage, features=features),
                "gis/places.kml": get_kml, "gis/relief.mbtiles": get_mbtiles}
    directory = os.path.join(world_dir, "exports")
    if os.path.islink(directory):
        return JsonResponse(error_body(Text("Exports must stay inside their world.")), 400)
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".map-pack-", suffix=".zip", dir=directory)
    os.close(descriptor)
    missing = []
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, adapter, part_query in MAP_PACK:
                adapter = adapter or adapters[name]
                params = {"format": name.rsplit(".", 1)[-1]}
                try:
                    response = adapter(world_id, world_dir, part_query, params)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    response = JsonResponse(error_body(exc), 400)
                if isinstance(response, FileResponse) and response.status == 200:
                    archive.write(response.path, name)
                    if response.remove_after and os.path.exists(response.path):
                        os.unlink(response.path)
                elif isinstance(response, BinaryResponse) and response.status == 200:
                    archive.writestr(name, response.body)
                else:
                    body = getattr(response, "body", {}) or {}
                    reason = body.get("error") if isinstance(body, dict) else ""
                    missing.append(f"{name}: {reason or 'could not be drawn'}")
            manifest = load_manifest(world_dir) or {}
            archive.writestr("README.txt", MAP_PACK_README.format(
                name=str(manifest.get("name") or world_id),
                missing=("\nLeft out, and why:\n" + "\n".join(missing) + "\n") if missing else ""))
    except BaseException:
        os.unlink(temporary)
        raise
    return FileResponse(temporary, download_name=f"{_stem(world_dir)}_map_pack.zip",
                        content_type="application/zip", remove_after=True)


def _is_committed(world_dir: str) -> bool:
    manifest = load_manifest(world_dir) or {}
    project_status = manifest.get("project_status")
    if not project_status:
        project_status = (
            "completed" if manifest.get("active_revision") else "incomplete")
    return project_status == "completed" and bool(
        manifest.get("active_revision"))


def get_project_backup(world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world.document_lock import DocumentBusy
    if not _is_committed(world_dir):
        return JsonResponse(
            error_body(Text("Only a committed world can be backed up")), 409)
    try:
        from world.project_backup import export_project_backup
        from world.storage import read_policy
        include_cache = query_flag(
            query, "include_cache", bool(read_policy()["backups_include_cache"]))
        backup_path = export_project_backup(
            world_dir, include_cache=include_cache)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        backup_path, download_name=f"{_stem(world_dir)}_project.cartovox",
        content_type="application/zip")


def get_world_recipe(world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """Everything this world was built from, as one shareable JSON document."""
    from world.world_recipe import build_recipe
    embed = query_flag(query, "embed_terrain", True)
    try:
        recipe = build_recipe(world_dir, embed_terrain=embed, current_terrain=_query_value(query, "terrain") == "current")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse(recipe)


def get_scientific_zip(world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    try:
        from world.scientific_export import export_scientific_bundle
        zip_path = export_scientific_bundle(world_dir)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        zip_path, download_name=f"{_stem(world_dir)}_scientific_data.zip")


def get_terrain_kit(world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world.terrain_kit import export, NotReady
    try:
        path = export(world_dir)
    except NotReady as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse({'error': str(exc)}, 400)
    return FileResponse(path, download_name=f'{_stem(world_dir)}_terrain_kit.zip',
                        content_type='application/zip', remove_after=True)


def get_export_layers(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    from world.export_layers import WorldChanged, export
    try:
        path = export(world_dir, query.get("layer", ()))
    except WorldChanged as exc:
        return JsonResponse(error_body(exc), 409)
    except FileNotFoundError:
        return JsonResponse(error_body(Text("This world has no saved terrain to export")), 404)
    except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        body = error_body(exc)
        if "i18n" not in body:
            body = error_body(Text("Could not prepare the layer ZIP."))
        return JsonResponse(body, 400)
    return FileResponse(path, download_name=f"{_stem(world_dir)}_layers.zip",
                        content_type="application/zip", remove_after=True)


def get_handbooks_zip(world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """The saved realm handbooks, with the distance chart between the
    capitals drawn as they are downloaded (world/handbook.with_distances)."""
    from world.handbook import with_distances
    saved = os.path.join(world_dir, "realm_handbooks.zip")
    if not os.path.exists(saved):
        return JsonResponse(error_body(Text("Realm handbooks not found")), 404)
    download_name = f"{_stem(world_dir)}_realm_handbooks.zip"
    try:
        body = with_distances(world_dir, saved)
        if body is None:
            return FileResponse(saved, download_name=download_name, content_type="application/zip")
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, "realm_handbooks.zip")
        atomic_write_bytes(target, body)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(Text("Could not write the handbooks: {error}", error=error_text(exc))), 400)
    return FileResponse(target, download_name=download_name, content_type="application/zip")


def _writing_export(world_id: str, world_dir: str, target: str
                    ) -> RouteResponse:
    try:
        from world.writing_interchange import export_writing_bundle
        zip_path = export_writing_bundle(world_dir, target)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        zip_path, download_name=f"{_stem(world_dir)}_{target}_transfer.zip",
        content_type="application/zip")


def get_scrivener(world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    return _writing_export(world_id, world_dir, "scrivener")


def get_ellipsus(world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> RouteResponse:
    return _writing_export(world_id, world_dir, "ellipsus")


def get_codex_zip(world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """The Obsidian vault, zipped from ``codex/`` as it is at this moment."""
    if not os.path.isdir(os.path.join(world_dir, "codex")):
        return JsonResponse(error_body(Text("This world has no Compendium vault yet.")), 404)
    try:
        from world.codex import pack_codex_vault
        path = pack_codex_vault(world_dir)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(
        path, download_name=f"{_stem(world_dir)}_obsidian_vault.zip",
        content_type="application/zip")


def get_ring_system_sheet(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """One-page sheet drawing every ring in a ring system with names, radii, tilts and syzygy."""
    from world import ring_system_sheet
    from world.ui_text import language
    fmt = (_query_value(query, "format", "svg") or "svg").strip().lower()
    paper = (_query_value(query, "paper", "a4") or "a4").strip().lower()
    lang = language(_query_value(query, "lang", "") or _query_value(query, "language", "en"))
    try:
        body = ring_system_sheet.draw(world_dir, fmt=fmt, paper=paper, language=lang)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    return BinaryResponse(
        body,
        ring_system_sheet.FORMATS[fmt],
        cache_control="no-store",
        download_name=f"{_stem(world_dir)}_ring_system_sheet.{fmt}",
    )


def get_beta_docx_export(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """Export one manuscript chapter as a beta-reader .docx document."""
    from world.manuscript import docx_roundtrip
    try:
        preview = query_flag(query, "preview", False)
        res = docx_roundtrip.export_beta_docx(
            world_dir,
            _query_value(query, "book", ""),
            _query_value(query, "chapter", ""), preview=preview,
        )
        if preview:
            return JsonResponse(res)
        return BinaryResponse(res["bytes"], res["content_type"], cache_control="no-store",
                              download_name=res["download_name"])
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def get_full_wrap_cover(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """Export a 300 DPI print-ready full-wrap book cover PDF (front, spine, back, bleed)."""
    from world.manuscript import cover_builder
    try:
        opts = {
            "printer": _query_value(query, "printer", "kdp"),
            "trim": _query_value(query, "trim", "6x9"),
            "stock": _query_value(query, "stock", "cream"),
            "pages": int(_query_value(query, "pages", "300") or "300"),
            "title": _query_value(query, "title", ""),
            "subtitle": _query_value(query, "subtitle", ""),
            "author": _query_value(query, "author", ""),
            "blurb": _query_value(query, "blurb", ""),
            "isbn": _query_value(query, "isbn", ""),
            "font": _query_value(query, "font", "cinzel"),
            "body_font": _query_value(query, "body_font", "atkinson"),
            "map_image": _query_value(query, "map_image", ""),
            "bg_color": _query_value(query, "bg_color", "#181e2a"),
            "text_color": _query_value(query, "text_color", "#f5eedc"),
            "accent_color": _query_value(query, "accent_color", "#cea85c"),
            "shade": int(_query_value(query, "shade", "42") or "42"),
            "crop_marks": _query_value(query, "crop_marks", "1"),
        }
        dpi_val = int(_query_value(query, "dpi", "300") or "300")
        res = cover_builder.render_cover_pdf(world_dir, opts, dpi=dpi_val)
        return BinaryResponse(res["bytes"], res["content_type"], cache_control="no-store",
                              download_name=res["download_name"])
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)
def get_fgu_module(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    """Export a Fantasy Grounds Unity .mod archive with story pins and map."""
    from world.vtt_exporters import export_world_vtt
    try:
        res = export_world_vtt(world_dir, "fgu")
        return BinaryResponse(res["bytes"], res["content_type"], cache_control="no-store",
                              download_name=res["download_name"])
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_owlbear_pack(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """Export an Owlbear Rodeo 2.0 scene + fog JSON pack (.zip)."""
    from world.vtt_exporters import export_world_vtt
    try:
        res = export_world_vtt(world_dir, "owlbear")
        return BinaryResponse(res["bytes"], res["content_type"], cache_control="no-store",
                              download_name=res["download_name"])
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_roll20_pack(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """Export a Roll20 dynamic-lighting wall script + 70px grid-aligned WebP pack (.zip)."""
    from world.vtt_exporters import export_world_vtt
    try:
        res = export_world_vtt(world_dir, "roll20")
        return BinaryResponse(res["bytes"], res["content_type"], cache_control="no-store",
                              download_name=res["download_name"])
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_token_png(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """Render a transparent PNG token or medallion by saved id or live preview params."""
    from world import token_composer
    try:
        tid = _query_value(query, "id", "")
        size_raw = _query_value(query, "size_px", "") or _query_value(query, "size", "")
        size_px = int(size_raw) if size_raw else None
        if tid:
            data = token_composer.render_token_png(world_dir, tid, size_px=size_px)
        else:
            spec = {
                "name": _query_value(query, "name", "Token"),
                "subject_kind": _query_value(query, "subject_kind", "custom"),
                "subject_key": _query_value(query, "subject_key", ""),
                "content": _query_value(query, "content", "monogram"),
                "portrait": _query_value(query, "portrait", ""),
                "monogram": _query_value(query, "monogram", "CV"),
                "font": _query_value(query, "font", ""),
                "ring": _query_value(query, "ring", "gold"),
                "ring_color": _query_value(query, "ring_color", "#8c3b2f"),
                "bg_color": _query_value(query, "bg_color", "#1d2432"),
                "banner_text": _query_value(query, "banner_text", ""),
                "facing_deg": _query_value(query, "facing_deg", ""),
                "status_color": _query_value(query, "status_color", ""),
                "size_px": size_px or 256,
            }
            data = token_composer.render_token_png(world_dir, spec, size_px=size_px or 256)
        return BinaryResponse(data, "image/png", cache_control="no-store")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_composed_token_sheet(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> RouteResponse:
    """Export a 300 DPI printable PDF sheet of saved round tokens."""
    from world import token_composer
    try:
        ids_raw = _query_value(query, "ids", "")
        ids = [i.strip() for i in ids_raw.split(",") if i.strip()] if ids_raw else None
        size_mm = int(_query_value(query, "size_mm", "32") or "32")
        copies = int(_query_value(query, "copies", "1") or "1")
        data = token_composer.render_token_sheet_pdf(world_dir, ids, size_mm=size_mm, copies=copies)
        return BinaryResponse(data, "application/pdf", cache_control="no-store")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


WORLD_EXPORT_ROUTES = (
    _world_route("/api/worlds/{world_id}/export/layers", "export/layers", get_export_layers),
    _world_route('/api/worlds/{world_id}/export/terrain-kit', 'export/terrain-kit', get_terrain_kit),
    _world_route('/api/worlds/{world_id}/export/vtt-map', 'export/vtt-map', get_vtt_map),
    _world_route('/api/worlds/{world_id}/export/roll-table', 'export/roll-table', get_roll_table),
    _world_route('/api/worlds/{world_id}/export/foundry-module', 'export/foundry-module', get_foundry_module),
    _world_route('/api/worlds/{world_id}/export/fgu-module', 'export/fgu-module', get_fgu_module),
    _world_route('/api/worlds/{world_id}/export/owlbear-pack', 'export/owlbear-pack', get_owlbear_pack),
    _world_route('/api/worlds/{world_id}/export/roll20-pack', 'export/roll20-pack', get_roll20_pack),
    _world_route("/api/worlds/{world_id}/export/stl", r"export/(?P<kind>stl)", get_mesh),
    _world_route("/api/worlds/{world_id}/export/obj", r"export/(?P<kind>obj)", get_mesh),
    _world_route("/api/worlds/{world_id}/export/glb", r"export/(?P<kind>glb)", get_mesh),
    _world_route("/api/worlds/{world_id}/export/mercator",
                 r"export/(?P<kind>mercator)", get_projection),
    _world_route("/api/worlds/{world_id}/export/projection",
                 r"export/(?P<kind>projection)", get_projection),
    _world_route("/api/worlds/{world_id}/export/svg", "export/svg", get_svg),
    _world_route("/api/worlds/{world_id}/export/vector-map/svg",
                 r"export/vector-map/(?P<format>svg)", get_vector_map),
    _world_route("/api/worlds/{world_id}/export/vector-map/pdf",
                 r"export/vector-map/(?P<format>pdf)", get_vector_map),
    _world_route("/api/worlds/{world_id}/export/vector-map/plan",
                 "export/vector-map/plan", get_vector_map_plan),
    _world_route("/api/worlds/{world_id}/export/star-poster/plan",
                 "export/star-poster/plan", get_star_poster_plan),
    _world_route("/api/worlds/{world_id}/export/star-poster/pdf",
                 "export/star-poster/pdf", get_star_poster),
    _world_route("/api/worlds/{world_id}/export/polyhedral",
                 "export/polyhedral", get_polyhedral_map),
    _world_route("/api/worlds/{world_id}/export/globe-gores",
                 "export/globe-gores", get_globe_gores),
    _world_route("/api/worlds/{world_id}/export/globe-gores/plan",
                 "export/globe-gores/plan", get_globe_gores_plan),
    _world_route("/api/worlds/{world_id}/export/schematic-map",
                 "export/schematic-map", get_schematic_map),
    _world_route("/api/worlds/{world_id}/export/schematic-map/plan",
                 "export/schematic-map/plan", get_schematic_map_plan),
    _world_route("/api/worlds/{world_id}/export/heightmap",
                 "export/heightmap", get_heightmap),
    _world_route("/api/worlds/{world_id}/export/engine-pack",
                 "export/engine-pack", get_engine_pack),
    _world_route("/api/worlds/{world_id}/export/print-tiles",
                 "export/print-tiles", get_print_tiles),
    _world_route("/api/worlds/{world_id}/export/geojson", "export/geojson",
                 get_geojson),
    _world_route("/api/worlds/{world_id}/export/kml", "export/kml", get_kml),
    _world_route("/api/worlds/{world_id}/export/lexicon", "export/lexicon", get_lexicon_export),
    _world_route("/api/worlds/{world_id}/export/gpkg", "export/gpkg", get_geopackage),
    _world_route("/api/worlds/{world_id}/export/hexcrawl", "export/hexcrawl", get_hexcrawl),
    _world_route("/api/worlds/{world_id}/export/interactive", "export/interactive",
                 get_interactive),
    _world_route("/api/worlds/{world_id}/export/offline-web-map", "export/offline-web-map",
                 get_offline_web_map),
    _world_route("/api/worlds/{world_id}/export/world-website", "export/world-website",
                 get_world_website),
    _world_route("/api/worlds/{world_id}/export/world-bible", "export/world-bible", get_world_bible),
    _world_route("/api/worlds/{world_id}/export/dynasty-poster", "export/dynasty-poster", get_dynasty_poster),
    _world_route("/api/worlds/{world_id}/export/token-png", "export/token-png", get_token_png),
    _world_route("/api/worlds/{world_id}/export/composed-token-sheet", "export/composed-token-sheet", get_composed_token_sheet),
    _world_route("/api/worlds/{world_id}/export/beta-docx", "export/beta-docx", get_beta_docx_export),
    _world_route("/api/worlds/{world_id}/export/full-wrap-cover", "export/full-wrap-cover", get_full_wrap_cover),
    _world_route("/api/worlds/{world_id}/export/player-handout", "export/player-handout",
                 get_player_handout),
    _world_route("/api/worlds/{world_id}/export/campaign-board", "export/campaign-board",
                 get_campaign_board),
    _world_route("/api/worlds/{world_id}/export/story-canvas", "export/story-canvas",
                 get_story_canvas_export),
    _world_route("/api/worlds/{world_id}/export/session-sheet", "export/session-sheet",
                 get_session_sheet),
    _world_route("/api/worlds/{world_id}/export/player-chronicle", "export/player-chronicle",
                 get_player_chronicle),
    _world_route("/api/worlds/{world_id}/export/lore-wiki", "export/lore-wiki", get_lore_wiki),
    _world_route("/api/worlds/{world_id}/export/player-vault", "export/player-vault",
                 get_player_vault),
    _world_route("/api/worlds/{world_id}/export/player-atlas", "export/player-atlas",
                 get_player_atlas),
    _world_route("/api/worlds/{world_id}/export/token-sheet", "export/token-sheet",
                 get_token_sheet),
    _world_route("/api/worlds/{world_id}/export/free-reader", "export/free-reader", get_free_reader),
    _world_route("/api/worlds/{world_id}/export/reader-packet", "export/reader-packet",
                 get_reader_packet),
    _world_route("/api/worlds/{world_id}/export/mbtiles", "export/mbtiles", get_mbtiles),
    _world_route("/api/worlds/{world_id}/export/xyz-tiles", "export/xyz-tiles", get_xyz_tiles),
    _world_route("/api/worlds/{world_id}/export/atlas_pdf", "export/atlas_pdf",
                 get_pdf_atlas),
    _world_route("/api/worlds/{world_id}/export/atlas_pdf/plan",
                 "export/atlas_pdf/plan", get_pdf_atlas_plan),
    _world_route("/api/worlds/{world_id}/export/script-fonts",
                 "export/script-fonts", get_script_fonts),
    _world_route("/api/worlds/{world_id}/export/vector_zip",
                 "export/vector_zip", get_vector_zip),
    _world_route("/api/worlds/{world_id}/export/map-pack",
                 "export/map-pack", get_map_pack),
    _world_route("/api/worlds/{world_id}/export/project_backup",
                 "export/project_backup", get_project_backup),
    _world_route("/api/worlds/{world_id}/recipe", "recipe", get_world_recipe),
    _world_route("/api/worlds/{world_id}/export/scientific_zip",
                 "export/scientific_zip", get_scientific_zip),
    _world_route("/api/worlds/{world_id}/handbooks/zip", "handbooks/zip",
                 get_handbooks_zip),
    _world_route("/api/worlds/{world_id}/export/scrivener",
                 "export/scrivener", get_scrivener),
    _world_route("/api/worlds/{world_id}/export/ellipsus",
                 "export/ellipsus", get_ellipsus),
    _world_route("/api/worlds/{world_id}/codex/zip", "codex/zip",
                 get_codex_zip),
    _world_route("/api/worlds/{world_id}/export/ring-system-sheet",
                 "export/ring-system-sheet", get_ring_system_sheet),
)


def dispatch_world_export_route(
    path: str,
    *,
    query: Query | None,
    worlds_root: str,
) -> RouteResponse | None:
    """Dispatch a registered world export, or return None for compatibility."""

    for route in WORLD_EXPORT_ROUTES:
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
