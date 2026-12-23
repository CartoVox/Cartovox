"""Map pictures, projections, regional sheets and atlas reads."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
import math
import os
from pathlib import Path
import re
import urllib.parse
import zipfile

from studio_routes.parsers import (
    BinaryResponse,
    FileResponse,
    JsonResponse,
    RouteResponse,
    query_flag,
    query_value,
)
from studio_routes.world_read_common import (
    Query,
    _dynamic_map_options,
    _finite_query,
    _integer_query,
)
from world.manifest import read_json
from world.ui_text import Text, error_body, write_refusal
from world.windows_safe import replace_file


def get_render_feature_labels(_world_id: str, world_dir: str, _query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Return saved geographic features that can become editable captions."""
    from world.feature_lettering import catalog

    try:
        return JsonResponse(
            catalog(world_dir), body_etag=True,
            cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def get_regions(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    from world.regions import region_catalog

    try:
        return JsonResponse(region_catalog(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_region(_world_id: str, world_dir: str, query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.regions import lens_summary

    try:
        return JsonResponse(lens_summary(
            world_dir,
            float(query_value(query, "lat", "0")),
            float(query_value(query, "lon", "0")),
            float(query_value(query, "radius_km", "1200")),
        ))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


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
                    return JsonResponse(error_body(Text("This working map has no refined plan of that town")), 404)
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
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _downscale_window(query: Query):
    """The window and refinement the query names, without re-simulating.

    A window is either a centre and a square span (`lat`, `lon`, `span`) or
    a rectangle (`north`, `south`, `west`, `east`); the rectangle is what
    the map's HD region draws. Returns the clamped bounds, the requested
    scale and a file-name token that identifies the window.
    """
    from world.downscale import clamp_bounds, window_bounds

    scale = _integer_query(query, "scale", "4")
    corners = ("north", "south", "west", "east")
    if all(query_value(query, name, "") for name in corners):
        bounds = clamp_bounds(*(_finite_query(query, name, "0") for name in corners))
        token = "_".join(
            f"{value:.2f}".replace("-", "m").replace(".", "p")
            for value in bounds)
        return bounds, scale, f"box_{token}"
    lat = _finite_query(query, "lat", "0")
    lon = _finite_query(query, "lon", "0")
    span = _finite_query(query, "span", "12")
    return (window_bounds(lat, lon, span), scale,
            f"{int(lat)}_{int(lon)}_{int(span)}")


def _plate_part(query: Query):
    """The part of a plate a query asks for (``part=column,row,count``):
    web/map-sharpen.js splits a plate wider than it draws one into parts,
    each drawn and shown alone. None for the whole plate."""
    from world.downscale import PART_COUNTS

    raw = query_value(query, "part", "") or ""
    if not raw:
        return None
    try:
        column, row, count = (int(value) for value in raw.split(","))
    except ValueError:
        raise ValueError("part must be a column, a row and a count") from None
    if count not in PART_COUNTS or not (0 <= column < count and 0 <= row < count):
        raise ValueError(f"part must be a column and a row under a count of "
                         f"{', '.join(str(value) for value in PART_COUNTS)}")
    return column, row, count


def _downscale(world_dir: str, query: Query):
    """Re-simulate the window the query names, with its biomes when it is
    drawn as them (``style=biomes``)."""
    from world.downscale import resimulate_bounds

    bounds, scale, _token = _downscale_window(query)
    return resimulate_bounds(world_dir, *bounds, scale,
                             biomes=query_value(query, "style", "") == "biomes")


def _downscale_cache(world_dir: str, query: Query, suffix: str) -> Path:
    """Where a re-simulated window's summary or plate is kept.

    In the world's map-tile cache, keyed by the tiles' own revision: a
    derived drawing the storage panel can reclaim, never a saved file, and
    found again on the next visit to the same window without re-simulating.
    It was written beside the world's saved files, where every HD region
    an author ever drew stayed as part of the world.
    """
    from world import map_tiles

    _bounds, scale, token = _downscale_window(query)
    cache_dir = Path(world_dir) / ".map-tiles"
    if cache_dir.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    cache_dir.mkdir(exist_ok=True)
    from world.downscale import SCHEMA_VERSION
    return cache_dir / (f"hd-{map_tiles.window_revision(world_dir)}-v{SCHEMA_VERSION}-"
                        f"{token}_{scale}x{suffix}")


def _store(path: Path, body: bytes) -> None:
    import tempfile

    from world import map_tiles

    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp",
                                     delete=False) as output:
        temporary = Path(output.name)
        output.write(body)
    try:
        replace_file(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    map_tiles._trim(path.parent)


def get_downscale(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    import json

    from world.downscale import summarise

    try:
        cached = _downscale_cache(world_dir, query, ".json")
        if cached.is_file():
            return JsonResponse(json.loads(cached.read_text(encoding="utf-8")))
        summary = summarise(_downscale(world_dir, query))
        _store(cached, json.dumps(summary).encode("utf-8"))
        return JsonResponse(summary)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_downscale_image(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str], *, sharpen: bool = False) -> RouteResponse:
    import json
    import tempfile

    from world.downscale import (MAX_DRAWN_WIDTH, MAX_PARTED_WIDTH, WINDOW_STYLES, render_part,
                                 render_window, window_geography)

    try:
        style = query_value(query, "style", "relief") or "relief"
        if style not in WINDOW_STYLES:
            raise ValueError(
                f"style must be one of {', '.join(WINDOW_STYLES)}")
        geography = (query_value(query, "kind", "") or "") == "geography"
        # A plate drawn in parts (web/map-sharpen.js): ``px`` is a part's
        # width, and the whole plate the parts and lines lie on that many
        # times as wide; its lines are asked for with ``parts``.
        part = None if geography else _plate_part(query)
        parted = bool(part) or (geography and query_flag(query, "parts", False))
        # How wide the window is on the screen, in its own pixels: the plate
        # is drawn at least that wide, its coast and rivers as lines
        # (kind=geography). Rounded up to a power of two so a small zoom
        # finds the same drawing; a plate in parts is asked for at the width
        # it is shown at, its parts each a few hundred pixels at most wider.
        raw = query_value(query, "px", "") or ""
        pixels = None
        if raw:
            pixels = int(raw)
            if not 64 <= pixels <= 65536:
                raise ValueError("px must be 64 to 65536")
            if part is not None:
                pixels = min(MAX_PARTED_WIDTH, pixels * part[2])
            elif parted:
                pixels = min(MAX_PARTED_WIDTH, pixels)
            else:
                pixels = min(MAX_DRAWN_WIDTH, 2 ** math.ceil(math.log2(pixels)))
        drawn = "" if pixels is None else f"_{pixels}px" + ("p" if parted else "")
        if sharpen:
            drawn += "_sharp-v1"
        if geography:
            target = _downscale_cache(world_dir, query, f"{drawn}_geography.json")
            if not target.is_file():
                _store(target, json.dumps(window_geography(
                    _downscale(world_dir, query), pixels,
                    MAX_PARTED_WIDTH if parted else MAX_DRAWN_WIDTH,
                    sharpen=sharpen)).encode("utf-8"))
            body = json.loads(target.read_text(encoding="utf-8"))
            if style not in ("relief", "drainage", "biomes") or not query_flag(query, "rivers", True):
                # The World map's temperature and rainfall sheets draw no rivers.
                body["paths"] = [path for path in body["paths"] if path["kind"] != "rivers"]
            return JsonResponse(body)
        # The biome view's choices: the classes shown, its lakes, and the
        # map's look its plain ground is drawn in.
        include, lakes, look = None, True, ("natural", "glow")
        relief_config = None
        from world.presentation import load_presentation
        presented = load_presentation(world_dir)
        palette = presented.get("planet_palette", "earth")
        if sharpen and style == "relief":
            from world.config import load_saved_config
            from world.manifest import read_json
            look = (presented["map_style"], presented["shallows"])
            relief_config, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
            lakes = query_flag(query, "lakes", True)
        suffix = ("" if style == "relief" else f"_{style}") + drawn
        if style == "biomes":
            import hashlib

            raw_include = query_value(query, "include")
            include = None if raw_include is None else (
                [] if raw_include == "_none" else sorted(raw_include.split(",")))
            lakes = query_flag(query, "lakes", True)
            look = (presented["map_style"], presented["shallows"])
            choice = json.dumps([include, lakes, look])
            suffix += "_" + hashlib.sha256(choice.encode("utf-8")).hexdigest()[:10]
        if sharpen and style == "relief" and not lakes:
            suffix += "_no-lakes"
        if palette != "earth" and style in {"relief", "biomes"}:
            suffix += f"_{palette}"
        if part is not None:
            if pixels is None:
                raise ValueError("A part of a plate needs px")
            suffix += f"_part{part[0]}{part[1]}of{part[2]}"
        target = _downscale_cache(world_dir, query, f"{suffix}.png")
        if not target.is_file():
            with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
                image = os.path.join(scratch, target.name)
                if part is not None:
                    render_part(_downscale(world_dir, query), image, part, pixels, style=style,
                                include=include, lakes=lakes, look=look,
                                vector_water=sharpen, relief_config=relief_config, palette=palette)
                else:
                    render_window(_downscale(world_dir, query), image,
                                  max_width=2400, style=style, pixels=pixels,
                                  include=include, lakes=lakes, look=look,
                                  vector_water=sharpen, relief_config=relief_config, palette=palette)
                _store(target, Path(image).read_bytes())
        return FileResponse(str(target), content_type="image/png")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_downscale_sharpen(world_id: str, world_dir: str, query: Query,
                          params: Mapping[str, str]) -> RouteResponse:
    """The World map's ground over a window it is zoomed into
    (web/map-sharpen.js), as a plate (PNG) or, with ``kind=geography``, the
    lines drawn over it and where it lies.

    On a curved World map (``projection``, ``centre_lon``) the flat plate
    is warped as the map's own sheet is (world/sharpen_projection.py): the
    lines name the ``pieces`` of the sheet the window covers, at a sheet
    ``sheet`` pixels wide, each with its own lines, and ``piece`` asks for
    one piece's picture.
    """
    try:
        projection, _caption, centre_lon = _viewing(query, world_dir)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    from world.sharpen_projection import flat
    if flat(projection, centre_lon):
        return _flat_sharpen(world_id, world_dir, query, params)
    return _curved_sharpen(world_id, world_dir, query, params, projection, centre_lon)


def _curved_sharpen(world_id: str, world_dir: str, query: Query, params: Mapping[str, str],
                    projection: str, centre_lon: float) -> RouteResponse:
    """A window's plate and lines warped onto a curved World map's sheet."""
    import hashlib
    import json

    from world import sharpen_projection as sp

    plain = {name: value for name, value in query.items()
             if name not in ("projection", "centre_lon", "sheet", "piece", "kind")}
    try:
        sheet = _integer_query(query, "sheet", "4096")
        if not 256 <= sheet <= 1 << 20:
            raise ValueError("sheet must be 256 to 1048576")
        sheet = 2 ** math.ceil(math.log2(sheet))
        lines = _flat_sharpen(world_id, world_dir, {**plain, "kind": ["geography"]}, params)
        if not isinstance(lines, JsonResponse) or lines.status != 200:
            return lines
        flat_lines = lines.body
        extent = flat_lines.get("extent")
        if not extent or len(extent) != 4:
            raise ValueError("the window's plate does not say where it lies")
        boxes = sp.pieces(projection, centre_lon, extent)
        sizes = [sp.piece_size(projection, box, sheet) for box in boxes]
        if (query_value(query, "kind", "") or "") == "geography":
            flat_size = (float(flat_lines["width"]), float(flat_lines["height"]))
            return JsonResponse({
                **{key: value for key, value in flat_lines.items() if key != "paths"},
                "projection": projection, "centre_lon": centre_lon, "sheet": sheet,
                "pieces": [{"box": box, "width": size[0], "height": size[1],
                            "paths": sp.warp_paths(flat_lines["paths"], flat_size, extent,
                                                   projection, centre_lon, box, size)}
                           for box, size in zip(boxes, sizes)]})
        piece = _integer_query(query, "piece", "0")
        if not 0 <= piece < len(boxes):
            raise ValueError(f"piece must be 0 to {len(boxes) - 1}")
        picture = _flat_sharpen(world_id, world_dir, plain, params)
        if not isinstance(picture, FileResponse):
            return picture
        named = json.dumps([Path(picture.path).name, projection, round(centre_lon, 4), sheet,
                            piece])
        target = Path(picture.path).with_name(
            f"curved-{hashlib.sha256(named.encode('utf-8')).hexdigest()[:16]}.png")
        if not target.is_file():
            _store(target, sp.warp(Path(picture.path).read_bytes(), extent, projection,
                                   centre_lon, boxes[piece], sizes[piece]))
        return FileResponse(str(target), content_type="image/png")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


#: The widest feathered edge a plate is asked for, in saved cells.
MAX_FEATHER_CELLS = 8


def _flat_sharpen(world_id: str, world_dir: str, query: Query,
                  params: Mapping[str, str]) -> RouteResponse:
    """A window's plate or lines, its plate feathered along its west and
    north edges when ``feather`` (``west,north``, in saved cells) asks.

    The World map lays its windows out as tiles, each reaching a little
    under its west and north neighbours (web/map-sharpen.js): two windows
    are separate re-simulations, so their biomes and rainfall can differ
    where they meet, and a hard edge there drew the tile grid on the map.
    Fading the plate in across that reach blends one window into the next.
    """
    raw = query_value(query, "feather", "") or ""
    plain = {name: value for name, value in query.items() if name != "feather"}
    response = _flat_plate(world_id, world_dir, plain, params)
    if not raw or not isinstance(response, FileResponse):
        return response
    try:
        sides = [float(value) for value in raw.split(",")]
        if len(sides) != 2 or not all(0 <= side <= MAX_FEATHER_CELLS for side in sides):
            raise ValueError(f"feather must be two numbers of saved cells, 0 to {MAX_FEATHER_CELLS}")
        west, north = sides
        if not (west or north):
            return response
        return _feathered(world_dir, response, plain, west, north)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _feathered(world_dir: str, picture: FileResponse, query: Query,
               west: float, north: float) -> FileResponse:
    """The plate, its first ``west`` and ``north`` saved cells fading in
    from clear (a smoothstep), kept beside it in the tile cache."""
    import io

    import numpy as np
    from PIL import Image

    source = Path(picture.path)
    target = source.with_name(f"{source.stem}-f{west:g}_{north:g}.png")
    if not target.is_file():
        bounds, _scale, _token = _downscale_window(query)
        size = _sharpen_grid(world_dir)
        with Image.open(source) as image:
            rgba = np.asarray(image.convert("RGBA"), dtype=np.float32)
        height, width = rgba.shape[:2]
        # The plate covers the window grown to whole saved cells
        # (world/downscale.py ``extent``).
        top, bottom, left, right = bounds
        lat_step, lon_step = 180.0 / size[0], 360.0 / size[1]
        rows = math.ceil((90.0 - bottom) / lat_step - 1e-9) - math.floor((90.0 - top) / lat_step + 1e-9)
        columns = math.ceil((right + 180.0) / lon_step - 1e-9) - math.floor((left + 180.0) / lon_step + 1e-9)

        def ramp(count: int, cells: float, across: int) -> np.ndarray:
            if not cells:
                return np.ones(count, dtype=np.float32)
            t = np.clip((np.arange(count) + 0.5) / max(count * cells / across, 1.0), 0.0, 1.0)
            return (t * t * (3.0 - 2.0 * t)).astype(np.float32)

        part = _plate_part(query)
        if part is not None:
            # A part fades only along the whole plate's west and north edges.
            column, row, count = part
            west, north = (west if column == 0 else 0.0), (north if row == 0 else 0.0)
            rows, columns = rows / count, columns / count
        alpha = ramp(height, north, rows)[:, None] * ramp(width, west, columns)[None, :]
        rgba[..., 3] *= alpha
        buffer = io.BytesIO()
        Image.fromarray(np.clip(np.rint(rgba), 0, 255).astype(np.uint8), "RGBA").save(
            buffer, format="PNG", compress_level=4)
        _store(target, buffer.getvalue())
    return FileResponse(str(target), content_type="image/png")


def _cut_part(source: Path, part) -> Path:
    """Part ``(column, row, count)`` of a plate kept whole, kept beside it."""
    import io

    from PIL import Image
    from world.downscale import part_cells

    column, row, count = part
    target = source.with_name(f"{source.stem}-part{column}{row}of{count}.png")
    if not target.is_file():
        with Image.open(source) as image:
            x0, x1 = part_cells(image.width, column, count)
            y0, y1 = part_cells(image.height, row, count)
            buffer = io.BytesIO()
            image.crop((x0, y0, x1, y1)).save(buffer, format="PNG", compress_level=4)
        _store(target, buffer.getvalue())
    return target


def _sharpen_grid(world_dir: str):
    """The saved grid's rows and columns."""
    from world import sharpen_views

    return sharpen_views._world_shape(world_dir)


def _natural_coastline(paths):
    from world.natural_colour import COAST_INK, COAST_WIDTH
    return [dict(path, colour=COAST_INK, width=COAST_WIDTH)
            if path["kind"] == "coastline" else path for path in paths]


def _flat_plate(world_id: str, world_dir: str, query: Query,
                params: Mapping[str, str]) -> RouteResponse:
    """A window's plate or lines on the World map's latitude and longitude.

    ``view`` is the World map's view on screen: its relief, biomes,
    temperature or rainfall (world/downscale.py MAP_STYLES), or one of the
    land views world/sharpen_views.py reads on the window. A generated
    continent or region map that holds the window (all or nearly all of it)
    and draws that view draws it from its own ground, with its own coast and
    rivers as lines (world/sharpen_window.py); anywhere else the window is
    re-simulated as the HD region re-simulates it, and drawn as that view.
    Plates are kept in the world's tile cache, never beside its saved files.
    """
    from copy import copy
    from hashlib import sha256

    from world.continent_catalog import Choices
    from world.downscale import MAP_STYLES
    from world.map_tiles import window_revision as map_revision
    from world.sharpen_views import SETTLEMENT, VIEWS as LAND_VIEWS
    from world.sharpen_window import (built_cover, built_geography, built_plate, has_view,
                                      subject_token)

    try:
        view = query_value(query, "view", "relief") or "relief"
        if view.startswith("style_"):
            return _sharpened_style(world_dir, query, view.removeprefix("style_"))
        if view not in MAP_STYLES and view not in LAND_VIEWS and view != SETTLEMENT:
            raise ValueError(f"view must be one of "
                             f"{', '.join([*MAP_STYLES, *LAND_VIEWS, SETTLEMENT])}")
        # Every view's plate may be drawn in parts (world/downscale.py
        # ``render_part``, world/sharpen_views.py ``draw``).
        part = None if (query_value(query, "kind", "") or "") == "geography" else _plate_part(query)
        if view == SETTLEMENT:
            return _sharpened_settlement(world_id, world_dir, query, params)
        bounds, _scale, token = _downscale_window(query)
        subject = built_cover(world_dir, bounds)
        if (subject is None or not has_view(subject, view)) and view in LAND_VIEWS:
            return _sharpened_land_view(world_id, world_dir, query, params, view)
        if subject is None or not has_view(subject, view):
            return get_downscale_image(world_id, world_dir,
                                       {**query, "style": [MAP_STYLES[view]]}, params, sharpen=True)
        raw_include = query_value(query, "include")
        include = (None if raw_include is None else
                   tuple(sorted(key for key in set(raw_include.split(",")) if key and key != "_none")))
        parameters = tuple((key, value) for key in ("palette", "season")
                           if (value := query_value(query, key)) is not None)
        overlays = tuple((key, value) for key in ("lakes", "rivers")
                         if (value := _optional_flag(query, key)) is not None)
        # The opened subject is shared by requests. Choices belong to this
        # drawing and cannot affect a concurrent tile in another style.
        subject = copy(subject)
        subject.choose(query_value(query, "variant"), Choices(include, parameters, overlays))
        choice = sha256(repr((map_revision(world_dir), subject.variant, subject.choices,
                              subject.map_style)).encode()).hexdigest()[:10]
        asked = _integer_query(query, "px", "1024")
        if not 64 <= asked <= 65536:
            raise ValueError("px must be 64 to 65536")
        pixels = 2 ** math.ceil(math.log2(asked))
        if (query_value(query, "kind", "") or "") == "geography":
            geography = built_geography(subject, bounds, pixels, view)
            if view == "natural_colour":
                geography["paths"] = _natural_coastline(geography["paths"])
            return JsonResponse(geography)
        drawn = "" if view == "relief" else f"-{view}"
        # A part's whole plate is as wide as its lines' (asked for at the
        # whole width).
        whole = 2 ** math.ceil(math.log2(asked * part[2])) if part else pixels
        target = _downscale_cache(world_dir, query, "").with_name(
            f"sharpen-{subject_token(subject)}{drawn}-{token}_{whole}px-{choice}.png")
        if not target.is_file():
            _store(target, built_plate(subject, bounds, whole, view))
        if part is not None:
            # A built map's plate is drawn whole and cut, the cut by its
            # pixels as the map's own split puts it.
            target = _cut_part(target, part)
        return FileResponse(str(target), content_type="image/png")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _sharpened_style(world_dir: str, query: Query, style: str) -> RouteResponse:
    """A sheet drawn in a cartographer's style, drawn again over a window at
    the screen's pixels (world/styles.py ``draw_style_window``): the plate,
    or with ``kind=geography`` where it lies. It has no lines of its own:
    its coast and rivers are the style's, and its names the World map's."""
    import hashlib
    import io
    import json

    from world import styles

    if style not in styles.STYLE_RENDERERS:
        raise ValueError(f"style must be one of {', '.join(sorted(styles.STYLE_RENDERERS))}")
    pixels = _integer_query(query, "px", "1024")
    if not 64 <= pixels <= 65536:
        raise ValueError("px must be 64 to 65536")
    # The screen's own pixels, never fewer (world/styles.py ``style_window_pixels``).
    pixels = styles.style_window_pixels(pixels)
    bounds, scale, _token = _downscale_window(query)
    (row0, row1), (col0, col1), _cell_px, size = styles.style_window_size(
        _sharpen_grid(world_dir), bounds, pixels)
    grid = _sharpen_grid(world_dir)
    lat_step, lon_step = 180.0 / grid[0], 360.0 / grid[1]
    extent = [90.0 - row0 * lat_step, 90.0 - row1 * lat_step,
              col0 * lon_step - 180.0, col1 * lon_step - 180.0]
    if (query_value(query, "kind", "") or "") == "geography":
        return JsonResponse({"width": size[0], "height": size[1], "factor": 1, "paths": [],
                             "extent": extent, "scale": scale, "source": "style"})
    # The realm sheet follows the author's realm colours.
    named = [style, styles.DERIVED_STYLE_VERSIONS.get(style, 0), styles.STYLE_RIVERS,
             styles.STYLE_WINDOW_VERSION]
    from world.presentation import load_presentation
    planet_palette = load_presentation(world_dir).get("planet_palette")
    if planet_palette:
        named.append(planet_palette)
    if style == "realms":
        from world.colour_ramps import realm_palette_colours
        from world.nations import author_colours
        named.append(author_colours(world_dir))
        palette = realm_palette_colours(world_dir, None)
        if palette:
            named.append(palette)
    digest = hashlib.sha256(json.dumps(named, sort_keys=True, default=str)
                            .encode("utf-8")).hexdigest()[:10]
    target = _downscale_cache(world_dir, query, f"_style_{style}_{digest}_{pixels}px.png")
    if not target.is_file():
        plate, _extent = styles.draw_style_window(world_dir, style, bounds, pixels)
        buffer = io.BytesIO()
        plate.convert("RGB").save(buffer, format="PNG", compress_level=4)
        _store(target, buffer.getvalue())
    return FileResponse(str(target), content_type="image/png")


def _sharpened_settlement(world_id: str, world_dir: str, query: Query,
                          params: Mapping[str, str]) -> RouteResponse:
    """The World map's Settlement view over a re-simulated window
    (world/sharpen_views.py ``draw_settlement``): its suitability as a plate,
    or with ``kind=geography`` the window's coast and rivers with the
    sheet's roads, sea lanes and towns as lines (``settlement_lines``)."""
    from world import sharpen_views
    from world.downscale import resimulate_bounds

    if (query_value(query, "kind", "") or "") == "geography":
        response = get_downscale_image(world_id, world_dir, {**query, "style": ["relief"]},
                                       params, sharpen=True)
        if not isinstance(response, JsonResponse) or response.status != 200:
            return response
        body = dict(response.body)
        lines = sharpen_views.settlement_lines(world_dir, body)
        body["paths"] = [*body["paths"], *lines["paths"]]
        body["places"] = lines["places"]
        return JsonResponse(body)
    pixels, part, drawn = _view_pixels(query)
    target = _downscale_cache(
        world_dir, query, f"_settlement_v{sharpen_views.SETTLEMENT_VERSION}_{drawn}.png")
    if not target.is_file():
        bounds, scale, _token = _downscale_window(query)
        result = resimulate_bounds(world_dir, *bounds, scale)
        _store(target, sharpen_views.draw_settlement(result, world_dir, pixels, part))
    return FileResponse(str(target), content_type="image/png")


def _view_pixels(query: Query):
    """A land view's or the Settlement plate's width, the part asked for
    and the name its drawing is kept by. Drawn whole: the asked width to a
    power of two, up to MAX_DRAWN_WIDTH. In parts: the whole plate is the
    part's width times their count, up to MAX_PARTED_WIDTH, as the
    relief's is (``get_downscale_image``), so the lines asked for with
    ``parts`` lie on it."""
    from world.downscale import MAX_DRAWN_WIDTH, MAX_PARTED_WIDTH

    pixels = _integer_query(query, "px", "1024")
    if not 64 <= pixels <= 65536:
        raise ValueError("px must be 64 to 65536")
    part = _plate_part(query)
    if part is None:
        pixels = min(MAX_DRAWN_WIDTH, 2 ** math.ceil(math.log2(pixels)))
        return pixels, None, f"{pixels}px"
    pixels = min(MAX_PARTED_WIDTH, pixels * part[2])
    return pixels, part, f"{pixels}pxp_part{part[0]}{part[1]}of{part[2]}"


def _sharpened_land_view(world_id: str, world_dir: str, query: Query,
                         params: Mapping[str, str], view: str) -> RouteResponse:
    """One of the World map's land views over a re-simulated window
    (world/sharpen_views.py): the plate, drawn with the choices the World
    map's picture of the view carries in the query (its classes, property,
    season, gradient, rivers and lakes), or with ``kind=geography`` the
    window's coast, and its rivers where the view draws them."""
    import hashlib
    import json

    from world import sharpen_views
    from world.downscale import resimulate_bounds
    from world.dynamic_map_controls import dynamic_map_spec

    options = _dynamic_map_options(query, dynamic_map_spec(world_dir, view) or {})
    chosen = sharpen_views.choices(world_dir, view, options)
    if (query_value(query, "kind", "") or "") == "geography":
        response = get_downscale_image(world_id, world_dir, {**query, "style": ["relief"]},
                                       params, sharpen=True)
        if not isinstance(response, JsonResponse) or response.status != 200:
            return response
        if chosen["rivers"] and view != "natural_colour":
            return response
        body = dict(response.body)
        paths = [path for path in body["paths"] if chosen["rivers"] or path["kind"] != "rivers"]
        body["paths"] = _natural_coastline(paths) if view == "natural_colour" else paths
        return JsonResponse(body)
    named = [view, chosen["variant"], chosen["season"], chosen["palette"], chosen["lakes"],
             list(chosen["selected"]), list(chosen["look"]), sharpen_views.VERSION]
    if "planet_palette" in chosen["spec"]:
        named.append(chosen["spec"]["planet_palette"])
    digest = hashlib.sha256(json.dumps(named).encode("utf-8")).hexdigest()[:10]
    pixels, part, drawn = _view_pixels(query)
    target = _downscale_cache(world_dir, query, f"_{view}_{digest}_{drawn}.png")
    if not target.is_file():
        bounds, scale, _token = _downscale_window(query)
        result = resimulate_bounds(world_dir, *bounds, scale, biomes=True)
        _store(target, sharpen_views.draw(result, world_dir, view, chosen, pixels, part))
    return FileResponse(str(target), content_type="image/png")


def _keyed(response: RouteResponse, world_dir: str, view: str, control_spec: Mapping,
           options: Mapping, query: Query) -> RouteResponse:
    """With ``key=1``, the downloaded picture gains its key in a band beneath
    it (world/map_key.py); otherwise it is returned as it came."""
    if not query_flag(query, "key", False):
        return response
    if view in {"biome_key", "05_biome_key.png"}:
        from world.map_key import refreshed_biome_key
        body = refreshed_biome_key(world_dir)
        if body is not None:
            return BinaryResponse(body, "image/png", body_etag=True,
                                  cache_control="private, no-cache, must-revalidate")
        # An unreconstructible historical sheet keeps its own embedded key.
        return response
    if isinstance(response, FileResponse):
        if not response.path.lower().endswith(".png") or not os.path.isfile(response.path):
            return response
        with open(response.path, "rb") as source:
            body = source.read()
    elif isinstance(response, BinaryResponse) and response.content_type == "image/png":
        body = response.body
    else:
        return response
    from world.map_key import append_key, describe, catalog_key
    if control_spec:
        from world.dynamic_map_controls import drawn_spec
        from world.map_catalog import STATIC_MAP_VIEWS
        control_spec = drawn_spec(world_dir, view, dict(control_spec))
        title = next((row["title"] for row in STATIC_MAP_VIEWS if row["id"] == view), view)
        key = describe(control_spec, title, variant=options.get("variant"),
                       parameters={name: options.get(name) for name in
                                   ("origin", "season", "direction", "sea_level_delta", "species", "compare_species", "palette", "land_fill")
                                   if options.get(name) is not None},
                       selected=options.get("selected_keys"))
    else:
        key = catalog_key(world_dir, view, options)
    if key is None:
        return response
    return BinaryResponse(append_key(body, key), "image/png",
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
    from world.presentation import picture_look, parse_look_token
    from world.upsample import SCALED_VIEW_REGISTRY

    if view not in SCALED_VIEW_REGISTRY:
        return draw()
    try:
        projection, keep_caption, centre_lon = _viewing(query, world_dir)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    keyed = query_flag(query, "key", False)
    globe = query_flag(query, "globe", False)
    transformed = (projection != "equirectangular" or not keep_caption
                   or bool(centre_lon) or keyed or globe)
    saved = picture_look(world_dir)
    named = parse_look_token(query_value(query, "appearance_revision"))
    records = render_cache.view_records(world_dir, view)

    def key_for(chosen: tuple) -> str:
        return render_cache.picture_key(view, parts, chosen, records, projection,
                                        keep_caption, centre_lon, keyed, globe)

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
    if picture_look(world_dir) != saved or render_cache.view_records(world_dir, view) != records:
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
    from world.manifest import shared_reads

    view = query_value(query, "view", "") or ""
    # A view's controls, fields, sites and labels read the world summary
    # and its neighbours again and again (a volcano map parsed them
    # fourteen times); every reader only reads them, which drawing all 78
    # dynamic views of a Quick world under the shared reads showed.
    with shared_reads():
        return _dynamic_map(world_dir, view, query)


def _dynamic_map(world_dir: str, view: str, query: Query) -> RouteResponse:
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map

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
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _scaled_sheet(world_id: str, world_dir: str, query: Query,
                  view: str) -> RouteResponse:
    """A saved sheet drawn again at a multiple of its own size."""
    from world import sheet_density

    try:
        scale = sheet_density.validate_scale(
            query_value(query, "scale", "") or "")
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if query_flag(query, "label_boxes", False) and view.startswith("style_"):
        # The browser asks after this exact drawing has loaded. Reading
        # its metadata must not select or produce a fresh drawing.
        path = (sheet_density.original_path(world_dir, view) if scale == 1
                else sheet_density.output_path(world_dir, view, scale))
        return _style_label_boxes(path, world_dir, query)
    if view == "biome_key" and query_flag(query, "key", False):
        from world.map_key import refreshed_biome_key
        body = refreshed_biome_key(world_dir)
        if body is not None:
            return BinaryResponse(body, "image/png", body_etag=True,
                                  cache_control="private, no-cache, must-revalidate")
    try:
        target = sheet_density.render_sheet(world_dir, view, scale)
        etag = sheet_density.etag(world_dir, view, scale)
    except FileNotFoundError as exc:
        return JsonResponse({**error_body(exc), "world_id": world_id,
                             "view": view}, 409)
    except (EOFError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            **error_body(Text("The saved world cannot draw this sheet again.")),
            "detail": str(exc),
        }, 422)
    except OSError as exc:
        return JsonResponse({
            **error_body(Text("The denser sheet is temporarily unavailable.")),
            "detail": str(exc),
        }, 503)
    response = FileResponse(
        target, content_type="image/png",
        cache_control="private, no-cache, must-revalidate", etag=etag)
    # This page contains four distinct map panels and its own directions.
    # A whole-world projection would warp the page furniture as geography.
    if view == "sailing_chart":
        return response
    return _keyed(_projected(response, world_dir, query), world_dir, view, {}, {}, query)


def get_scaled_map(world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> RouteResponse:
    from world.upsample import (
        SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY, render_scaled_source,
        scaled_source_etag, validate_scale, validate_view_variant,
    )

    from world import sheet_density

    view = query_value(query, "view", "") or ""
    if view in sheet_density.SHEET_REGISTRY:
        # Tectonics can now be an interactive saved-field picture. Keep the
        # captioned-sheet fallback for older worlds without those fields.
        from world.dynamic_map_controls import dynamic_map_spec
        if not (SCALED_VIEW_REGISTRY.get(view, {}).get("dynamic_filter")
                and dynamic_map_spec(world_dir, view)):
            return _scaled_sheet(world_id, world_dir, query, view)
    if view not in SCALED_SOURCE_FILES:
        return JsonResponse({
            **error_body(Text("That view cannot be redrawn from saved numerical fields.")),
            "supported_views": [*SCALED_SOURCE_FILES,
                                *sheet_density.sheet_views()],
        }, 400)
    try:
        scale = validate_scale(query_value(query, "scale", "") or "")
        variant = validate_view_variant(
            view, query_value(query, "variant"))
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)

    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return JsonResponse({
            **error_body(Text("This legacy or import-only world has no saved numerical archive for a "
                              "high-density drawing.")),
            "world_id": world_id,
            "view": view,
        }, 409)

    try:
        if SCALED_VIEW_REGISTRY[view].get("dynamic_filter"):
            from world.dynamic_map_controls import dynamic_map_spec
            from world.dynamic_maps import render_dynamic_map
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
            return _keyed(_projected(FileResponse(
                target, content_type="image/png",
                cache_control="private, no-cache, must-revalidate", etag=etag),
                world_dir, query), world_dir, view, {}, {"variant": variant}, query)

        return _kept_picture(world_dir, query, view, ("scaled", scale, variant), draw_sheet)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (EOFError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile) as exc:
        return JsonResponse({
            **error_body(Text("The saved numerical archive cannot render this map.")),
            "detail": str(exc),
        }, 422)
    except OSError as exc:
        return JsonResponse({
            **error_body(Text("The high-density drawing is temporarily unavailable.")),
            "detail": str(exc),
        }, 503)


def get_satellite_clouds(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """The Satellite look's cloud layer for a saved season (world/satellite_clouds.py).

    A WebP with alpha, turned and projected as the map's own sheet is.
    """
    from world import satellite_clouds
    try:
        projection, _caption, centre_lon = _viewing(query, world_dir)
        body = satellite_clouds.cloud_layer(
            world_dir, query_value(query, "season", "midsummer"),
            query_value(query, "frame", "0"), projection=projection, centre_lon=centre_lon)
        return BinaryResponse(body, "image/webp", cache_control="private, no-cache",
                              body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except LookupError as exc:
        return JsonResponse(error_body(exc), 404)
    except (ValueError, TypeError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 409)


def get_satellite_night(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The Satellite look's night side and town lights for a season's date at
    an hour of the world's day (world/satellite_overlays.py).

    A WebP with alpha, turned and projected as the map's own sheet is.
    """
    from world import satellite_overlays
    try:
        projection, _caption, centre_lon = _viewing(query, world_dir)
        body = satellite_overlays.night_layer(
            world_dir, query_value(query, "season", "midsummer"),
            query_value(query, "hour", "0"), projection=projection, centre_lon=centre_lon)
        return BinaryResponse(body, "image/webp", cache_control="private, no-cache",
                              body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (LookupError, ValueError, TypeError, KeyError, EOFError,
            zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def get_satellite_snow(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """The Satellite look's snow for a season, beyond the snow that lies all
    year (world/satellite_overlays.py). A WebP with alpha, turned and
    projected as the map's own sheet is."""
    from world import satellite_overlays
    try:
        projection, _caption, centre_lon = _viewing(query, world_dir)
        body = satellite_overlays.snow_layer(
            world_dir, query_value(query, "season", "midsummer"),
            projection=projection, centre_lon=centre_lon)
        return BinaryResponse(body, "image/webp", cache_control="private, no-cache",
                              body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (LookupError, ValueError, TypeError, KeyError, EOFError,
            zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def get_satellite_edge(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """The Satellite look's edge: an atmosphere at the limb of a curved
    projection, a vignette on a rectangular one (world/satellite_overlays.py)."""
    from world import satellite_overlays
    try:
        projection, _caption, _centre_lon = _viewing(query, world_dir)
        from world.presentation import load_presentation
        palette = load_presentation(world_dir).get("planet_palette", "earth")
        return BinaryResponse(satellite_overlays.edge_layer(projection, palette=palette), "image/webp",
                              cache_control="private, no-cache", body_etag=True)
    except (ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def _with_satellite_layers(response: RouteResponse, world_dir: str, query: Query,
                           view: str) -> RouteResponse:
    """The relief sheet with the Satellite look's layers drawn into it.

    Asked for by a download while the author is looking at them: clouds
    (``clouds=<season>``), the night side (``night=<hour>`` on
    ``night_season``) and the edge glow (``edge=1``); anything else passes
    through untouched.
    """
    clouds = query_value(query, "clouds", "") or ""
    night = query_value(query, "night", "") or ""
    snow = query_value(query, "snow", "") or ""
    edge = (query_value(query, "edge", "") or "") == "1"
    if (not (clouds or night or edge or snow) or view != "relief"
            or getattr(response, "status", 200) != 200):
        return response
    from world.presentation import load_presentation
    if load_presentation(world_dir)["map_style"] != "satellite":
        return response
    if isinstance(response, FileResponse):
        body = Path(response.path).read_bytes()
    elif isinstance(response, BinaryResponse) and response.content_type == "image/png":
        body = response.body
    else:
        return response
    try:
        from world.satellite_overlays import composite_png
        projection, _caption, centre_lon = _viewing(query, world_dir)
        night_at = ((query_value(query, "night_season", "midsummer"), night) if night else None)
        return BinaryResponse(composite_png(world_dir, body, clouds=clouds or None, night=night_at,
                                            edge=edge, snow=snow or None, projection=projection,
                                            centre_lon=centre_lon),
                              "image/png", cache_control="private, no-cache", body_etag=True)
    except (LookupError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_satellite_clouds_info(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """What a season's clouds and night side are drawn from: its cover and
    storms, its date, the world's day and its lit towns."""
    from world import satellite_clouds, satellite_overlays
    try:
        season = query_value(query, "season", "midsummer")
        summary = satellite_clouds.season_summary(world_dir, season)
        try:
            night = satellite_overlays.night_summary(world_dir, season)
        except (LookupError, ValueError, TypeError, KeyError, OSError) as exc:
            night = {"available": False, "note": str(exc)}
        try:
            snow = satellite_overlays.snow_summary(world_dir, season)
        except (LookupError, ValueError, TypeError, KeyError, OSError) as exc:
            snow = {"available": False, "note": str(exc)}
        return JsonResponse({**summary, "night": night, "snow": snow})
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (LookupError, ValueError, TypeError, KeyError, EOFError,
            zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def _optional_flag(query: Query, name: str) -> bool | None:
    """A switch the query names, or None when it names none."""
    return None if query_value(query, name) is None else query_flag(query, name, True)


def _map_tile_redirect(query: Query, current: str, path: str = "") -> JsonResponse:
    from world.map_tiles import StaleTileRevision

    moved = {name: list(values) for name, values in query.items()}
    moved["rev"] = [current]
    return JsonResponse({**error_body(StaleTileRevision(current)), "revision": current}, 307,
                        headers={"Location": path + "?" + urllib.parse.urlencode(moved, doseq=True)})


def _retry_changed_map_tile(world_id: str, world_dir: str, query: Query,
                            failure: OSError, *, retry_same_revision: bool = False
                            ) -> JsonResponse | None:
    from studio_routes.request import resolve_world_directory
    from world.document_lock import document_lock
    from world.map_tiles import revision

    # A canon save can move the folder as well as the relief revision. Wait
    # for that save to publish both before naming the replacement tile.
    with document_lock(world_dir, timeout=None, shared=True):
        if not os.path.isdir(world_dir):
            root, prior_id = os.path.split(world_dir)
            resolved, error = resolve_world_directory(root, prior_id)
            if error or resolved is None:
                return JsonResponse(error_body(failure), 409)
            world_dir = resolved
        current = revision(world_dir, query_value(query, "view", "relief"))
        target_id = os.path.basename(world_dir)
    if target_id == world_id and current == query_value(query, "rev"):
        # The draw saw a transitional source, but the requested revision
        # is current again. A redirect to the same URL would loop.
        return None if retry_same_revision else JsonResponse(error_body(failure), 409)
    path = "" if target_id == world_id else f"/api/worlds/{urllib.parse.quote(target_id, safe='')}/map-tile"
    return _map_tile_redirect(query, current, path)


MAP_TILE_BUNDLE_MAX_BYTES = 8 * 1024 * 1024


def get_map_tile(world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> RouteResponse:
    from world.map_tiles import StaleTileRevision, TileChangedWhileDrawing, render_tile
    try:
        kind = query_value(query, "kind", "terrain")
        if kind not in {"terrain", "geography", "bundle", "fields", "ink", "streams"}:
            raise ValueError("unknown map tile kind")
        include = query_value(query, "include")
        selected = None if include is None else ([] if include == "_none" else include.split(","))
        def draw() -> Path | None:
            from functools import partial
            if kind in {"fields", "ink", "streams"}:
                from world import map_fields
                render = partial(map_fields.render, world_dir, kind)
            else:
                render = partial(render_tile, world_dir, geography=kind == "geography")
            return render(
                query_value(query, "view", "relief"),
                _integer_query(query, "level", "0"), _integer_query(query, "x", "0"),
                _integer_query(query, "y", "0"), expected_revision=query_value(query, "rev"),
                include=selected,
                projection=query_value(query, "projection", "equirectangular"),
                # Left out, the view's own defaults.
                rivers=_optional_flag(query, "rivers"), lakes=_optional_flag(query, "lakes"),
                graticule=_optional_flag(query, "graticule"),
                variant=query_value(query, "variant"), palette=query_value(query, "palette"),
                season=query_value(query, "season"))
        try:
            path = draw()
        except TileChangedWhileDrawing as exc:
            handoff = _retry_changed_map_tile(world_id, world_dir, query, exc,
                                              retry_same_revision=True)
            if handoff is not None:
                return handoff
            # Draw again outside the project lock. render_tile checks the
            # requested revision and declines to publish if it changes.
            path = draw()
        cache = ("private, max-age=31536000, immutable" if query_value(query, "rev")
                 else "private, no-cache, must-revalidate")
        if path is None:
            return BinaryResponse(b"", "application/octet-stream", status=204, cache_control="no-store")
        etag = f'"{path.stem}-{kind}"'
        if kind in {"fields", "ink", "streams"}:
            return FileResponse(str(path), content_type="application/octet-stream" if kind == "fields"
                                else "application/json", cache_control=cache, etag=etag)
        if kind == "bundle":
            # Four big-endian bytes give the length of the UTF-8 geography
            # JSON. The already-rendered picture (WebP, map_tiles.TILE_SUFFIX)
            # occupies the rest of the bundle.
            with path.with_suffix(".json").open("rb") as source:
                ink = source.read(MAP_TILE_BUNDLE_MAX_BYTES + 1)
            spare = MAP_TILE_BUNDLE_MAX_BYTES - len(ink) - 4
            if spare > 0:
                with path.open("rb") as source:
                    picture = source.read(spare + 1)
                if len(picture) <= spare:
                    return BinaryResponse(len(ink).to_bytes(4, "big") + ink + picture,
                                          "application/octet-stream", cache_control=cache, etag=etag)
            # Exceptional tiles still load through the two streaming reads.
            return BinaryResponse(b"", "application/octet-stream", status=204,
                                  cache_control=cache, etag=etag)
        from world.map_tiles import TILE_CONTENT_TYPE
        return FileResponse(str(path), content_type=("application/json" if kind == "geography" else TILE_CONTENT_TYPE),
                            cache_control=cache, etag=etag)
    except StaleTileRevision as exc:
        # The view moved on since the catalogue named this revision: the
        # same tile at the current one. Not an error the page reports; the
        # World map reads the revision it lands on and asks for the rest
        # of the view there (web/map-tiles.js).
        return _map_tile_redirect(query, exc.current)
    except TileChangedWhileDrawing as exc:
        return _retry_changed_map_tile(world_id, world_dir, query, exc)
    except FileNotFoundError as exc:
        # A canon rename can move the folder after the revision check but
        # before the tile loads its saved fields. Follow its normal alias
        # handoff. Missing fields in a world that still exists are errors.
        if not os.path.isdir(world_dir):
            return _retry_changed_map_tile(world_id, world_dir, query, exc)
        return JsonResponse(error_body(exc), 409)
    except (ValueError, TypeError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 409)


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
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _requested_projection(query: Query, world_dir: str = "") -> str:
    """The presentation projection a map request asks for, if any.

    ``projection=world`` means the world's own saved presentation, for a
    caller that does not carry the catalogue (a library thumbnail).
    """
    from world.presentation import normalise_projection, viewing_projection
    raw = (query_value(query, "projection", "") or "").strip().lower()
    if raw == "world" and world_dir:
        return viewing_projection(world_dir)
    return normalise_projection(raw) if raw and raw != "world" else "equirectangular"


def _viewing(query: Query, world_dir: str) -> tuple[str, bool, float]:
    """How a whole-world picture is looked at: projection, caption, meridian."""
    if query_flag(query, "globe", False):
        return "equirectangular", False, 0.0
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
        return JsonResponse(error_body(exc), 400)
    if projection == "equirectangular" and keep_caption and not centre_lon:
        return response
    from world.presentation import (project_png_bytes, project_png_file,
                                    project_png_turned)
    try:
        if query_flag(query, "globe", False):
            from world.globe_texture import texture_png
            source_path = None
            if isinstance(response, FileResponse):
                if not response.path.lower().endswith('.png') or not os.path.isfile(response.path):
                    return response
                source_path = project_png_file(world_dir, response.path, 'equirectangular',
                                               keep_caption=False)
                with open(source_path, 'rb') as handle:
                    body = handle.read()
            elif isinstance(response, BinaryResponse) and response.content_type == 'image/png':
                body = response.body
            else:
                return response
            return BinaryResponse(texture_png(world_dir, body, source_path=source_path),
                                  'image/png', cache_control=response.cache_control, body_etag=True)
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
        return JsonResponse(error_body(Text("The map could not be projected: {error}", error=str(exc))), 400)
    return response


def get_dymaxion(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.dymaxion import editor_data
    try:
        return JsonResponse(editor_data(world_dir, query_value(query, "mode", "editor"),
                                        query_value(query, "projection", "dymaxion")))
    except (OSError, ValueError, KeyError):
        return JsonResponse(error_body(Text("Could not read the Dymaxion net or terrain.")), 400)


def get_presentation(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    from world.colour_ramps import realm_palettes
    from world.presentation import (describe, load_presentation, projection_options,
                                    viewing_projection)
    from world.map_appearance import shallows_options, style_options
    from world.planet_palette import options as planet_palette_options
    current = load_presentation(world_dir)
    return JsonResponse({**current,
                         "projection_detail": describe(viewing_projection(world_dir, current)),
                         "options": projection_options(), "style_options": style_options(),
                         "shallows_options": shallows_options(),
                         "planet_palette_options": planet_palette_options(),
                         "realm_palette_options": realm_palettes(world_dir)})


def get_world_file(_world_id: str, world_dir: str, query: Query,
                   params: Mapping[str, str]) -> RouteResponse:
    # Browsers percent-encode the spaces and brackets that vault page names
    # carry (``lands/Mithiath (phys_0035).md``); decode before resolving so
    # the containment check sees the real path.
    relative = urllib.parse.unquote(params.get("path", ""))
    file_path = os.path.realpath(os.path.join(world_dir, relative))
    if not file_path.startswith(world_dir + os.sep):
        return JsonResponse(error_body(Text("Invalid path")), 400)
    if relative.lower().endswith(".png") and not os.path.isfile(file_path):
        # Plates and city plans are kept as WebP; a PNG address (a download,
        # or a figure an older manuscript names) gets the same pixels as PNG.
        from world.sheet_files import SHEET_FOLDERS, find_sheet, png_bytes
        stored = (find_sheet(file_path)
                  if relative.replace("\\", "/").split("/", 1)[0] in SHEET_FOLDERS else None)
        if stored:
            return BinaryResponse(png_bytes(stored), "image/png", body_etag=True,
                                  cache_control="private, no-cache")
    from world.data_sheets import ensure
    if relative == "05_biome_key.png":
        ensure(world_dir, relative)
    if relative == "05_biome_key.png" and query_flag(query, "key", False):
        return _keyed(FileResponse(file_path), world_dir, relative, {}, {}, query)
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
                    return _keyed(_projected(FileResponse(
                        render_scaled_source(world_dir, hero, 1),
                        cache_control="private, no-cache", sandboxed=True), world_dir, query),
                        world_dir, hero, {}, {}, query)

                # The same picture the scaled route serves at 1x, kept once.
                scaled_path = os.path.join(world_dir, "projection_sources",
                                           f"{os.path.splitext(relative)[0]}@1x.png")
                try:
                    picture = _kept_picture(world_dir, query, hero, ("scaled", 1, None), draw)
                except FileNotFoundError as exc:
                    if exc.filename != scaled_path:
                        raise
                    # A rebuild can invalidate the derived source after it
                    # was resolved. Draw again using the current saved inputs.
                    picture = _kept_picture(world_dir, query, hero, ("scaled", 1, None), draw)
                return _with_satellite_layers(picture, world_dir, query, hero)
        except (OSError, KeyError, ValueError) as exc:
            return JsonResponse(error_body(Text("The map could not be redrawn: {error}", error=write_refusal(exc) or str(exc))), 400)
    ensure(world_dir, relative)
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
    return _keyed(_projected(FileResponse(
        file_path, cache_control=control, sandboxed=True,
        download_name=os.path.basename(file_path) if page else None), world_dir, query),
        world_dir, relative, {}, {}, query)


PREVIEW_DIR = "previews"


PREVIEW_WIDTH = 360


PREVIEW_WIDTHS = (360, 720)


def get_plate_poster(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """A city plan or atlas plate printed across A4 or Letter pages
    (world/poster_print.py), as a PDF: ``path`` names the sheet as its
    listing does (``city_plans/<file>`` or ``plates/<file>``)."""
    from world import poster_print
    from world.sheet_files import SHEET_FOLDERS, find_sheet, sheet_stem, sheet_suffix
    relative = str(query_value(query, "path", "") or "").replace("\\", "/")
    parts = [part for part in relative.split("/") if part]
    if (len(parts) != 2 or parts[0] not in SHEET_FOLDERS or not sheet_suffix(parts[1])
            or ".." in parts[1] or _drawing(parts[1])):
        return JsonResponse(error_body(Text("Choose a city plan or plate to print")), 400)
    source = os.path.realpath(os.path.join(world_dir, parts[0], parts[1]))
    stored = find_sheet(source) if source.startswith(world_dir + os.sep) else None
    if not stored:
        return JsonResponse(error_body(Text("Plate not found")), 404)
    try:
        chosen = poster_print.options(lambda key, default: query_value(query, key, default))
        stem = sheet_stem(parts[1])
        data, shape = poster_print.tile(poster_print.open_picture(stored), title=stem, **chosen)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        target = os.path.join(directory, f"poster-{stem}.pdf")
        temporary = target + ".tmp"
        with open(temporary, "wb") as stream:
            stream.write(data)
        replace_file(temporary, target)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(target, download_name=f"{stem} poster {shape['across']}x{shape['down']}.pdf",
                        content_type="application/pdf")


def get_plate_preview(_world_id: str, world_dir: str, query: Query,
                      params: Mapping[str, str]) -> RouteResponse:
    """A small JPEG of a plate or city plan, built once and kept as cache.

    The Atlas thumbnails are 56 pixels wide; loading a 15 MB PNG for each of
    them decoded a quarter of a gigabyte to fill a sidebar. The original
    sheets are untouched -- the viewer and every download still take the
    full sheet -- and the preview lives under ``previews/`` so the storage manager
    treats it as rebuildable cache.
    """
    relative = urllib.parse.unquote(params.get("path", "")).replace("\\", "/")
    parts = [part for part in relative.split("/") if part]
    from world.sheet_files import find_sheet, sheet_stem, sheet_suffix
    if (len(parts) != 2 or parts[0] not in ("plates", "city_plans", "styles", "region-book")
            or not sheet_suffix(parts[1]) or ".." in parts[1]):
        return JsonResponse(error_body(Text("Invalid preview path")), 400)
    if parts[0] == "region-book":
        # A sheet of a region world's atlas (world/region_book.py), named by
        # its own list and drawn when it is first looked at.
        from world.region_book import sheet_path
        found = sheet_path(world_dir, parts[1])
        if found is None:
            return JsonResponse(error_body(Text("Plate not found")), 404)
        source = os.path.realpath(found)
    else:
        source = os.path.realpath(os.path.join(world_dir, parts[0], parts[1]))
    # A dot-name is a sheet still being written (".plan-*.png"), never a sheet.
    # Either suffix finds the stored sheet (world/sheet_files.py).
    if (_drawing(parts[1]) or not source.startswith(world_dir + os.sep)
            or not find_sheet(source)):
        return JsonResponse(error_body(Text("Plate not found")), 404)
    try:
        width = int((query.get("w") or [PREVIEW_WIDTH])[0])
    except (TypeError, ValueError):
        width = 0
    if width not in PREVIEW_WIDTHS:
        return JsonResponse({"error": "Preview width must be one of "
                             + ", ".join(str(w) for w in PREVIEW_WIDTHS)}, 400)
    preview_dir = os.path.join(world_dir, PREVIEW_DIR, parts[0])
    suffix = "" if width == PREVIEW_WIDTH else f"-{width}"
    source = find_sheet(source)
    preview = os.path.join(preview_dir, sheet_stem(parts[1]) + suffix + ".jpg")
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
                # A temporary file of its own: the Atlas asks for the same
                # preview from several thumbnails at once.
                import tempfile
                descriptor, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".jpg", dir=preview_dir)
                os.close(descriptor)
                try:
                    image.save(tmp, "JPEG", quality=82, optimize=True)
                    replace_file(tmp, preview)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(Text("Preview could not be built: {error}", error=write_refusal(exc) or str(exc))), 500)
    return FileResponse(preview)


def get_annotations(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """Every author's mark on this world in one vocabulary, measured."""
    from world.annotations import catalogue

    return JsonResponse(catalogue(world_dir), body_etag=True,
                        cache_control="private, no-cache, must-revalidate")


def get_plates(world_id: str, world_dir: str, _query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.kept_answers import kept
    from world.manifest import shared_reads

    def build() -> dict:
        # Freshness is reckoned for both letterings from the same saved sources:
        # parsed once inside shared_reads (0.53 -> 0.2 s at Quick).
        with shared_reads():
            return _plates(world_id, world_dir).body

    # Kept by the saved files it is drawn from (world/kept_answers.py).
    return JsonResponse(kept(world_dir, "plates", build, parts=(world_id, "sheet-costs-v1")), body_etag=True,
                        cache_control="private, no-cache, must-revalidate")


def get_atlas_labels(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """The author's lettering edits, and what one plate set, hid and could
    not set (world/atlas_label_edits.py), for the Atlas screen's editor."""
    from world import atlas_label_edits
    stem = atlas_label_edits.plate_stem(query_value(query, "plate", ""))
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    audit = {}
    for row in summary.get("atlas_plates") or []:
        if isinstance(row, dict) and str(row.get("file")) == stem and stem:
            audit = row.get("label_audit") if isinstance(row.get("label_audit"), dict) else {}
            break
    return JsonResponse({
        "edits": atlas_label_edits.load(world_dir),
        "categories": list(atlas_label_edits.CATEGORIES),
        "order": atlas_label_edits.pass_order(atlas_label_edits.load(world_dir)["categories"]),
        "plate": stem,
        "labels": audit.get("labels") or [],
        "hidden_labels": audit.get("hidden_labels") or [],
        "unplaced_labels": audit.get("unplaced_labels") or [],
        "key": audit.get("key") or [],
        "frame": audit.get("frame") or None,
    })


def get_atlas_plate_edits(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """The author's edits to the atlas plates, and what one plate drew
    (world/atlas_plate_edits.py), for the Atlas screen's plate editor."""
    from world import atlas_plate_edits
    return JsonResponse(atlas_plate_edits.editor_state(world_dir, query_value(query, "plate", "")))


def _plate_costs(world_dir: str) -> dict:
    """Reference work per sheet, with the same saved widths as deferred_atlas."""
    from world.build_estimate import PLATE_STAGE_SECONDS
    from world.config import CONFIG, apply_dict_overrides
    from world.generation_preflight import _reference_plate_work
    from world.generation_quality import apply_atlas_finish

    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        saved = apply_dict_overrides(CONFIG, config)
        costs = {"continents": saved.plate_max_continents, "regions": saved.plate_max_regions}
        for quality in ("draft", "publication"):
            cfg = apply_atlas_finish(saved, quality)
            unit = {}
            for kind in ("world", "continents", "regions"):
                counts = dict(world=0, continents=0, regions=0)
                counts[kind] = 1
                shape = {"atlas": True, "supersample": cfg.atlas_supersample,
                         "plate_count": {"by_type": counts}}
                unit[kind] = PLATE_STAGE_SECONDS * _reference_plate_work(cfg, shape)
            costs[quality] = unit
        return costs
    except (AttributeError, TypeError, ValueError):
        # A damaged or old setting must not make its existing plates unreadable.
        return {}


def _plates(world_id: str, world_dir: str) -> JsonResponse:
    from world.author_plates import author_regions
    records = world_plate_records(world_id, world_dir)
    if records["atlas_generation_available"]:
        records["atlas_sheet_costs"] = _plate_costs(world_dir)
    # How many regions of their own the author could frame plates on; the
    # Atlas tab offers "Plates follow my regions" only when there are some.
    records["author_regions"] = len(author_regions(world_dir))
    from world.atlas_freshness import freshness
    by_lettering = {}
    for variant in ("named", "unlabelled"):
        sheets = [dict(row, path=os.path.join(world_dir, "plates", row["file"]))
                  for row in records["plates"]
                  if row["kind"] != "city" and row["variant"] == variant]
        by_lettering[variant] = freshness(
            world_dir, sheets, labelled=variant == "named")
    records["atlas_freshness"] = by_lettering["named"]
    records["atlas_freshness_by_lettering"] = by_lettering
    by_file = {row["file"]: row for report in by_lettering.values()
               for row in report["plates"] if row["status"] != "not_drawn"}
    for plate in records["plates"]:
        if plate["kind"] != "city" and plate["file"] in by_file:
            plate["freshness"] = by_file[plate["file"]]
    return JsonResponse(records, body_etag=True,
                        cache_control="private, no-cache, must-revalidate")


def _drawing(filename: str) -> bool:
    """A sheet's temporary file while it is written (``.plan-*.png``,
    ``.tmp-*.png``): renamed into place when whole, so never listed."""
    return filename.startswith(".")


def world_plate_records(world_id: str, world_dir: str) -> dict:
    """Every drawn sheet of one world: plates, style renders, city plans.

    Shared by the Atlas tab (one world) and the gallery (every world), so a
    sheet is described the same way wherever it appears.
    """
    from world.render_cache import file_revision
    from world.sheet_files import is_sheet, sheet_stem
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
            if not is_sheet(filename) or _drawing(filename):
                continue
            stem = sheet_stem(filename)
            unlabelled = stem.endswith("-unlabelled")
            source_stem = stem[:-len("-unlabelled")] if unlabelled else stem
            kind = "world" if source_stem.startswith("00-") else (
                "region" if source_stem[:2].isdigit()
                and int(source_stem[:2]) >= 10 else "continent")
            if source_stem == "00-world":
                title = (
                    "Illustrated world — no labels" if unlabelled
                    else "Illustrated world — named")
            else:
                base_title = (
                    source_stem[3:].replace("-", " ").title()
                    if len(source_stem) > 3 else source_stem)
                record = plate_records.get(source_stem) or {}
                base_title = record.get("title") or base_title
                if source_stem == "00-world-rectangular":
                    base_title = f"{base_title} · Stretched rectangle"
                title = (
                    f"{base_title} — "
                    f"{'no labels' if unlabelled else 'labeled'}")
            variant = "unlabelled" if unlabelled else "named"
            revision = file_revision(os.path.join(plates_dir, filename))
            plates.append({
                "file": filename,
                "source_file": source_stem,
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
            if filename.endswith(".png") and not _drawing(filename):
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
            if not is_sheet(filename) or _drawing(filename):
                continue
            record = plan_records.get(filename) or {}
            name = str(record.get("name") or sheet_stem(filename).split("-", 1)[-1].replace("-", " ").title())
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
    # The author's plates list (world/atlas_plate_edits.py): deleted plates
    # left out, titles as they gave them, in their order.
    from world import atlas_plate_edits
    plate_edits = atlas_plate_edits.load(world_dir)
    if not atlas_plate_edits.is_empty(plate_edits):
        removed = set(plate_edits["removed"])
        plates = [row for row in plates if row["source_file"] not in removed]
        for row in plates:
            title = (atlas_plate_edits.title_for(plate_edits, row["source_file"])
                     if row["kind"] != "city" else None)
            if title:
                row["title"] = (f"{title} — "
                                f"{'no labels' if row['variant'] == 'unlabelled' else 'labeled'}")
        plates = atlas_plate_edits.ordered(plates, plate_edits, lambda row: row["source_file"])
    city_plan_count = sum(1 for row in plates if row.get("kind") == "city")
    return {
        "plates": plates,
        "styles": styles,
        "atlas_render": summary.get("atlas_render") or {},
        "atlas_generation_available": bool(
            os.path.isfile(os.path.join(world_dir, "atlas_source.json"))
            and os.path.isfile(os.path.join(world_dir, "world_data.npz"))),
        "city_plans": {
            "count": city_plan_count,
            "available": bool(
                (summary.get("cradles") or [])
                and os.path.isfile(os.path.join(world_dir, "world_data.npz"))),
        },
    }


STYLE_KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")


def _style_label_boxes(path: str, world_dir: str, query: Query) -> JsonResponse:
    from world.styles import style_label_boxes
    try:
        projection, _, centre_lon = _viewing(query, world_dir)
        return JsonResponse({"boxes": style_label_boxes(path, projection, centre_lon)})
    except FileNotFoundError:
        return JsonResponse({"boxes": []})
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_style(_world_id: str, world_dir: str, query: Query,
              params: Mapping[str, str]) -> RouteResponse:
    style_key = params.get("path", "tolkien")
    if not STYLE_KEY_RE.fullmatch(style_key):
        return JsonResponse(error_body(Text("Invalid style")), 400)
    style_path = os.path.join(world_dir, "styles", f"style_{style_key}.png")
    if query_flag(query, "label_boxes", False):
        return _style_label_boxes(style_path, world_dir, query)
    if style_key in {"tolkien", "nautical", "modern", "ink", "political", "realms", "grimdark", "imhof"}:
        try:
            from world.styles import (
                render_saved_derived_style,
                saved_derived_style_needs_refresh, can_draw_saved_style,
            )
            if can_draw_saved_style(world_dir) and saved_derived_style_needs_refresh(world_dir, style_key):
                style_path = render_saved_derived_style(world_dir, style_key)
        except (OSError, KeyError, ValueError) as exc:
            return JsonResponse(error_body(exc), 409)
    if os.path.exists(style_path):
        return _keyed(_projected(FileResponse(style_path), world_dir, query),
                      world_dir, f"style_{style_key}", {}, {}, query)
    return JsonResponse(error_body(Text("Style map not found")), 404)


def get_voxels(_world_id: str, world_dir: str, query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    from world.voxels import CONTENT_TYPE, encode, voxel_data

    try:
        sample = voxel_data(
            world_dir, detail=_integer_query(query, "detail", "160"),
            lat=_finite_query(query, "lat", "0"),
            lon=_finite_query(query, "lon", "0"),
            span=_finite_query(query, "span", "45") if "span" in query else None,
            face=str(query.get("face", ["front"])[0]),
        )
        # One packed body: two million cells are 40 MB here and were 149 MB
        # as JSON text, most of it digits the display never needed.
        return BinaryResponse(encode(sample), CONTENT_TYPE, body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except RuntimeError as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)


def get_sculpt_field(_world_id: str, world_dir: str, _query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """The saved elevation for the live Sculptor, packed (world.sculpt_preview)."""
    from world.sculpt_preview import FIELD_CONTENT_TYPE, field_payload

    try:
        return BinaryResponse(field_payload(world_dir), FIELD_CONTENT_TYPE,
                              body_etag=True,
                              cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 422)


def get_town_plans(_world_id: str, world_dir: str, _query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """The town plans the World map can draw when zoomed in (world.town_plans),
    and the settlements still without one."""
    from world.town_plans import plans_index

    try:
        return JsonResponse(plans_index(world_dir), body_etag=True,
                            cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_town_plan_drawing(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """One town plan in local metres about its settlement, by the index's ``plan``."""
    from world.town_plans import plan_drawing

    plan = str(query_value(query, "plan", "") or "")
    if not re.fullmatch(r"[A-Za-z0-9_:-]{1,120}", plan):
        return JsonResponse(error_body(Text("Choose a town plan")), 400)
    era = str(query_value(query, "era", "") or "") or None
    try:
        return JsonResponse(plan_drawing(world_dir, plan, era=era), body_etag=True,
                            cache_control="private, no-cache, must-revalidate")
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
