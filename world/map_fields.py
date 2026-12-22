"""Ground for the interactive globe. Native blocks never depend on zoom.

V4: big-endian JSON byte count, UTF-8 metadata, then zlib-compressed byte
planes. Planar storage keeps sparse masks cheap. All blocks are uploaded
into the same RGBA8 and RG8 textures before sampling, including across 180°.
Only the visible river ink changes with zoom. Exports use map_tiles as usual.
"""
import json
import math
import os
from pathlib import Path
import zlib

import numpy as np

from . import map_field_themes as themes
from . import map_tiles as tiles
from . import planet_palette
from .map_appearance import (FLAT_SEA_DEPTH_M, SHALLOWS, band_fill, band_ramp_stops,
                             below_sea_land_colour, coast_ripples, grade_colors, lake_colour,
                             ramp, ramp_stops, sea_relief_shading, tint_steps)
from .presentation import load_presentation

VERSION = 5
BLOCK = 512
MAX_COLUMNS = 4096
MAX_ROWS = 2048


def palette(style, shallows):
    land, sea = ramp_stops(style)
    floor = SHALLOWS[shallows]["floor_m"]
    extra = {}
    if style == "satellite":
        from .satellite import DEEP_SEA, WARM_SHALLOWS
        sea = DEEP_SEA
        extra["warm"] = [[*rgb, z] for z, rgb in WARM_SHALLOWS]
    return dict(style=style, **extra, land=[[*rgb, z] for z, rgb in land], sea=[[*rgb, z] for z, rgb in sea],
                hollow=list(map(float, below_sea_land_colour(land))),
                floor=floor if floor is not None else -FLAT_SEA_DEPTH_M,
                seaLight=sea_relief_shading(shallows))


def _metadata(source, style, shallows, ink):
    from . import relief_light as light
    from .biomes import BIOME_INDEX, BIOME_COLORS
    from .desert_ground import MATERIALS
    from .ice_sheets import ICE_SHEET_WHITE, ICE_SHEET_WASH
    from .presentation import _equal_earth_extent

    spec = palette("natural" if style == "biomes" else style, shallows)
    spec["style"] = style
    spec["bands"] = tint_steps(style)
    spec["ink"] = ink
    suns = []
    altitude = math.radians(light.ALTITUDE_DEG)
    for azimuth, share in light.LIGHTS:
        angle = math.radians(90 - azimuth)
        suns.extend([math.cos(altitude) * math.cos(angle), math.cos(altitude) * math.sin(angle),
                     math.sin(altitude), share])
    built = BIOME_INDEX["built_ground"]
    return dict(width=source.columns, height=source.rows, block=BLOCK, radius=source.radius_km,
                **spec, ice=[*ICE_SHEET_WHITE, ICE_SHEET_WASH],
                built=[*map(int, BIOME_COLORS[built]), built], sand=[m.colour for m in MATERIALS],
                suns=suns, extent=_equal_earth_extent(), exaggeration=light.EXAGGERATION)


def encode(source, x, y, *, style="natural", shallows="glow", ink=True, plan=None, made=None, planet="earth"):
    """Two signed heights (metres), coast and lake signs, light and ice washes."""
    from . import relief_light

    ys = slice(y * BLOCK, (y + 1) * BLOCK)
    xs = slice(x * BLOCK, (x + 1) * BLOCK)

    def read(field):
        return field[ys, xs] if field is not None else 0

    def byte(a):
        return np.clip(np.rint(a), 0, 255).astype(np.uint8)

    def height(a):
        z = np.clip(np.rint(read(a)) + 32768, 0, 65535).astype(np.uint16)
        return z >> 8, z & 255

    shade = .9 * (1 - read(source.light["ambient"])) + relief_light.VALLEY_STRENGTH * read(source.light["valley"])
    ice = np.where(read(source.coast_sign) > 0, read(source.ice_thickness) / 300, read(source.frozen_sea))
    # Material and salt pan share a byte. Ground lower than the datum gets
    # its own flag; sea is determined by land sign, never by height.
    cover = (np.asarray(read(source.ground_surface), dtype=np.uint8) & 63
             | read(source.displayed.salt_pan).astype(np.uint8) * 64
             | read(source.below_datum).astype(np.uint8) * 128)
    # The coast sign includes a height term (up to 1.16). Leave
    # headroom for that term so low shores keep their position.
    # Extra planes only for looks needing more than the shared height,
    # signs, washes and material. Keep numerical analysis on the native
    # grid: the GPU samples these fields at whatever scale is on screen.
    extra = []
    land_side, sea_side = source.land_side, source.sea_side
    ids = read(source.biome_id)
    view = plan.view if plan else "biomes" if style == "biomes" else "relief"
    spec = {} if not x and not y else None
    if view in themes.CLASSES:
        from .dynamic_map_types import _VIEW_ARRAY
        if view != "biomes":
            ids = read(made["fields"][_VIEW_ARRAY[view]])
        category = themes.classes(ids, made["spec"] if made else source.biome_spec,
                                  plan.options["include"] if plan else None)
        if category is None:
            return None
        indices, extra = category
        if view != "biomes":
            ids = indices
        if spec is not None:
            spec["domain"] = 1 if view in themes.LAND_CLASSES else -1 if view == "seafloor" else 0
    elif view == "natural_colour":
        from .natural_colour import DEEP_WATER_M
        rgb, frozen = made["rgb"]
        extra = [*byte(read(rgb)).transpose(2, 0, 1), byte(read(frozen) * 255)]
        if spec is not None:
            spec["water"] = np.asarray(themes.water(source, planet)).tolist()
            spec["deep"] = DEEP_WATER_M
    elif view != "relief":
        extra = themes.measure(source, view, made, plan.options, style, (ys, xs), spec)
        if extra is None:
            return None
    elif style == "shaded_atlas":
        pack = tiles._atlas_world(source)
        land_side = pack.land_side
        extra = [byte(read(pack.curv) * (255 / 60)), byte(128 + read(pack.deep) * 127),
                 *(byte(128 + read(slope) * 512) for slope in pack.slopes)]
    elif style == "satellite":
        from .satellite import native_inputs
        sat = native_inputs(source.world_dir)
        sea_side = sat["sea_floor"]
        ice = read(sat["sea_ice"])
        extra = [*byte(read(sat["albedo"])).transpose(2, 0, 1), byte(read(sat["warmth"]) * 255)]
    elif style == "graphical":
        from .biomes import BIOME_COLORS
        colours = grade_colors(np.asarray(BIOME_COLORS), style)
        extra = [*byte(colours[ids.clip(0, len(colours) - 1)]).transpose(2, 0, 1), byte(read(source.canopy) * 255)]
    lakes = source.saved_lake_sign if view != "relief" else source.lake_sign
    lake_plane = byte(128 + read(lakes) * 108)
    if plan and not plan.options["lakes"]:
        lake_plane.fill(0)
    planes = np.array([*height(land_side), *height(sea_side),
                       byte(128 + read(source.coast_sign) * 108), lake_plane,
                       byte(shade * 255), byte(ice * 255), ids, cover, *extra], dtype=np.uint8)
    info = dict(version=VERSION, planes=len(planes), x=x, y=y, w=planes.shape[2], h=planes.shape[1])
    if not x and not y:
        info.update(_metadata(source, style, shallows, ink))
        info.update(spec)
        if planet != planet_palette.EARTH:
            info["planet"] = [list(planet_palette._RGB[planet][name]) for name in planet_palette.MATERIALS[:4]]
            info["materials"] = planet_palette._biome_materials().tolist()
        if view != "relief":
            info["style"] = ("biomes" if view in themes.CLASSES else
                             "natural_colour" if view == "natural_colour" else "measure")
            info["edge"] = view
            info["bands"] = 0
        elif style == "shaded_atlas":
            info["exaggeration"] = pack.exaggeration
    return _block(info, planes)


def _block(info, planes):
    header = json.dumps(info, separators=(",", ":"), allow_nan=False).encode()
    return len(header).to_bytes(4, "big") + header + zlib.compress(planes, 2)


def _river_colour(style, planet):
    from PIL import ImageColor
    if style == "natural_colour":
        from .natural_colour import WATER_RGB
        colour = "#%02x%02x%02x" % tuple(map(int, WATER_RGB))
    elif style == "theme":
        return "#468fcc"
    else:
        colour = _earth_river(style)
    return "#%02x%02x%02x" % planet_palette.water_ink(ImageColor.getrgb(colour), planet)


def _earth_river(style):
    if style in ("classic", "biomes"):
        colour = "#468fcc"
    elif style == "satellite":
        from .satellite import RIVER
        colour = "#%02x%02x%02x" % RIVER[:3]
    else:
        water = ramp(np.array(-600 if style == "graphical" else -200), ramp_stops(style)[1])
        if tint_steps(style):
            water = band_fill(np.array([-1500.]), band_ramp_stops(style)[1])[0]
        colour = "#%02x%02x%02x" % tuple(map(int, water))
    return colour


def _streams(source, plan, style, planet):
    """Bucket a projected course once for all adjacent tiles at this zoom.

    Large or dense sheets keep the ordinary visible-tile route. Bound both
    the expansion into neighbouring tiles and the number of SVG vertices.
    """
    width, height = plan.bounds["width"], plan.bounds["height"]
    colour = _river_colour(style, planet)
    size = tiles.TILE_SIZE
    result = {}
    remaining = 120_000
    for points, weight, minimum, maximum in tiles._projected_runs(source, "equal-earth", width):
        left, top = np.maximum(0, np.ceil((minimum * (width, height) - 8) / size).astype(int) - 1)
        right, bottom = np.minimum((width // size - 1, height // size - 1),
                                   np.floor((maximum * (width, height) + 8) / size).astype(int))
        xy = points * (width, height)
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                remaining -= len(points)
                if remaining < 0:
                    return None
                key = f"{x},{y}"
                origin = (x * size, y * size)
                if key not in result:
                    bounds = dict(plan.bounds, x=origin[0], y=origin[1])
                    result[key] = dict(paths=[], limb_clip=tiles._limb_clip("equal-earth", bounds))
                result[key]["paths"].append(dict(d=tiles._path(xy - origin), colour=colour,
                                                 width=weight, kind="rivers"))
    return json.dumps(result, separators=(",", ":")).encode()


def _ink(source, plan, style, shallows, planet):
    paths = []
    projection = plan.options["projection"]
    lines = coast_ripples(shallows)
    if lines and plan.view == "relief" and style != "satellite":
        paths.extend(tiles._ripples(source, plan.bounds, 8, projection, lines, tiles.ripple_ink(style)))
    if plan.options["rivers"]:
        colour = _river_colour(style, planet)
        tiles.river_paths(paths, source, plan.bounds, projection, colour)
    if plan.options["graticule"]:
        tiles.graticule_paths(paths, source, plan.bounds, projection)
    return json.dumps(dict(paths=paths, limb_clip=tiles._limb_clip(projection, plan.bounds) if paths else None),
                      separators=(",", ":")).encode()


def _draw(world_dir, plan, native, x, y, streams):
    """Only use ground the shader can reproduce. Keep expensive work bounded."""
    look = load_presentation(world_dir)
    planet = look.get("planet_palette", "earth")
    # Painted views have their own revision, but the signed ground is
    # shared with Relief and the CPU tile renderer.
    stamp = plan.stamp if plan.view in tiles.TERRAIN_VIEWS else tiles.revision(world_dir)
    source_key = (os.path.realpath(world_dir), stamp)
    with tiles._LOCK:
        if source_key not in tiles._SOURCES:
            # Inspect headers only, once before opening a new world.
            from .field_source import WorldFieldSource
            from .grid_for import is_flat
            rows, cols = WorldFieldSource(world_dir).shapes()["elevation"]
            if cols > MAX_COLUMNS or rows > MAX_ROWS or is_flat(world_dir):
                return None
        # The zoomed-in river tracer samples the CPU relief envelope.
        trace = not native and plan.options["rivers"] and plan.options["projection"] == "equirectangular"
        source = tiles._source(world_dir, stamp, plan.options["rivers"], picture=trace)
    if native and (x * BLOCK >= source.columns or y * BLOCK >= source.rows):
        raise ValueError("tile is outside the world")
    if (source.columns > MAX_COLUMNS or source.rows > MAX_ROWS
            or source.walls is not None or source.earth_coast is not None or source.drawn_shapes
            or source.observed_lake_bits is not None):
        return None
    style, shallows = look["map_style"], look["shallows"]
    river_style = (style if plan.view == "relief" else plan.view
                   if plan.view in ("natural_colour", "biomes") else "theme")
    ripples = plan.view == "relief" and style != "satellite" and coast_ripples(shallows)
    if native:
        made = None
        if plan.view != "relief":
            with tiles._LOCK:
                made = themes.theme(source, plan)
        ink = bool((plan.options["rivers"] and (source.runs or source.courses or source.extra_runs))
                   or ripples or plan.options["graticule"])
        if ink and source.columns <= 1440 and not ripples and not plan.options["graticule"]:
            ink = "streams"
        data = encode(source, x, y, style=style, shallows=shallows, ink=ink,
                      plan=plan, made=made, planet=planet)
    elif streams:
        if source.columns > 1440 or not plan.options["rivers"] or ripples or plan.options["graticule"]:
            return None
        data = _streams(source, plan, river_style, planet)
    else:
        data = _ink(source, plan, river_style, shallows, planet)
    if tiles.revision(world_dir, plan.view) != plan.stamp:
        with tiles._LOCK:
            if tiles._SOURCES.get(source_key) is source:
                del tiles._SOURCES[source_key]
        raise tiles.TileChangedWhileDrawing("The world changed while the tile was drawing.")
    return data


def render(world_dir: str, kind: str, view: str, level: int, x: int, y: int, *,
           expected_revision=None, projection="equirectangular", **choices) -> Path | None:
    """None asks the client to use the usual picture tiles for this world."""
    if view not in (themes.VIEWS | {"relief"}) or projection not in ("equal-earth", "equirectangular"):
        return None
    streams = kind == "streams"
    if streams and (projection != "equal-earth" or x or y or not 0 <= level <= 4):
        return None
    native = kind == "fields"
    if native and (level or not 0 <= x < MAX_COLUMNS // BLOCK or not 0 <= y < MAX_ROWS // BLOCK):
        raise ValueError("tile is outside the world")
    plan = tiles.tile_plan(world_dir, view, level, 0 if native else x, 0 if native else y,
                           projection="equirectangular" if native else projection,
                           expected_revision=expected_revision, **choices)
    # Options (including class filters and season) are in the plan digest.
    path = plan.png_path.with_suffix(f".fields{VERSION}-{x}-{y}.bin" if native else f".{kind}{VERSION}")
    if path.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    plan.png_path = path
    drawing = tiles.hold_tile(plan)
    try:
        with drawing:
            if not path.is_file():
                with tiles._WORKERS:
                    data = _draw(world_dir, plan, native, x, y, streams)
                if data is None:
                    return None
                tiles._publish_tile_file(plan.cache_dir, path, data)
                tiles._trim_now_and_then(plan.cache_dir)
    finally:
        tiles.let_go_tile(plan, drawing)
    tiles.touch_tile(path)
    return path


def sampled_block(values, land, outside, style, shallows, scale, x, y, *, rim=None):
    """A projected tile, after the map's own Standard/Fine/Finest blending.

    Closer maps have a local frame and may replace part of it at any
    refinement. Keep the existing halo-aware geometry and light sampling.
    The shader only needs pointwise reads here, never a neighbouring pixel.
    """
    def unit(a):
        return np.clip(np.rint(a * 255), 0, 255).astype(np.uint8)

    flags = land.astype(np.uint8) | (outside.astype(np.uint8) << 1)
    if "_airless" in values and style not in ("satellite", "shaded_atlas"):
        flags |= np.asarray(values["_airless"], dtype=np.uint8) << 3
    if style != "satellite" and "_lake_sign" in values:
        flags |= ((values["_lake_sign"] > 0) & land).astype(np.uint8) << 2
    z = values["elevation"]
    floor = values.get("_sea_floor", z) if style != "satellite" else z
    height = np.clip(np.rint(np.where(land, z, floor)) + 32768, 0, 65535).astype(np.uint16)
    shade = unit(values["_shade"])
    lake = values.get("_lake_sign", values.get("lake"))
    if lake is not None:
        flags |= ((lake > 0) & land).astype(np.uint8) << 2
    extra = []
    if style == "satellite":
        rgb = np.clip(np.rint(values["_satellite"]), 0, 255).astype(np.uint8)
        extra = [*rgb.transpose(2, 0, 1), unit((values["temp_annual"] - 12) / 14)]
    elif style == "shaded_atlas":
        from .shaded_atlas import AUX
        parts = dict(zip(AUX, np.moveaxis(values["_atlas_aux"], -1, 0)))
        shade = unit(.5 + .5 * values["_atlas_light"])
        per_px = np.maximum(parts["gpx"] / max(scale, 1e-6), 1e-3)
        rim = np.clip(1 - values["_signed"] / per_px, 0, 1) * np.clip(parts["shore"] * 2, 0, 1)
        extra = [unit(parts["curv"] / 60), unit(.5 + .5 * parts["deep"]),
                 unit(parts["rock"]), unit(parts["cliff"]), unit(parts["halo"]), unit(rim)]
    planes = np.array([height >> 8, height & 255, shade, flags, *extra], dtype=np.uint8)
    info = dict(version=VERSION, x=x, y=y, w=land.shape[1], h=land.shape[0],
                sampled=True, planes=len(planes), **palette(style, shallows))
    if style != "satellite" and np.any(flags & 4):
        info["lake"] = lake_colour(style).tolist()
    if np.any(flags & 8):
        from .biomes import BIOME_COLORS, BIOME_INDEX
        info["strip"] = [list(map(int, BIOME_COLORS[BIOME_INDEX[key]]))
                         for key in ("polar_desert", "ice_cap")]
    if rim is not None:
        info["rim"] = rim
    return _block(info, planes)


def disc_rim(disc, frame, rows, cols, scale):
    """First pixel centre and step in band widths, matching disc_worlds.edge_paint."""
    from . import disc_worlds as d

    radius = float(disc["rim_km"])
    step = frame.cell_km / scale
    band = max(radius * d.EDGE_BAND_SHARE, step * d.EDGE_BAND_MIN_PX)
    x = frame.x_min_km + (cols[0] + .5) * frame.cell_km
    y = frame.y_max_km - (rows[0] + .5) * frame.cell_km
    return dict(geometry=[x / band, y / band, step / band, radius / band],
                ice=disc.get("edge") == "ice",
                colours=[rgb.tolist() for rgb in (d.VOID_RGB, d.FOAM_RGB, d.MIST_RGB,
                                                  d.ICE_RGB, d.ICE_SHADOW_RGB)])
