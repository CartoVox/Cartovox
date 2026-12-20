"""Ground for the interactive globe. Native blocks never depend on zoom.

V3: big-endian JSON byte count, UTF-8 metadata, then zlib-compressed byte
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

from . import map_tiles as tiles
from .map_appearance import (FLAT_SEA_DEPTH_M, SHALLOWS, band_fill, band_ramp_stops,
                             below_sea_land_colour, coast_ripples, grade_colors, ramp,
                             ramp_stops, sea_relief_shading, tint_steps)
from .presentation import load_presentation

VERSION = 3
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


def encode(source, x, y, *, style="natural", shallows="glow", ink=True):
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
    if style == "shaded_atlas":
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
    elif style in ("graphical", "biomes"):
        from .biomes import BIOME_COLORS
        from PIL import ImageColor
        colours = np.asarray(BIOME_COLORS)
        if style == "graphical":
            colours = grade_colors(colours, style)
        else:
            colours = colours.copy()
            for row in source.biome_spec["categories"]:
                if 0 <= row["value"] < len(colours):
                    colours[row["value"]] = ImageColor.getrgb(row["color"])
        ids = read(source.biome_id).clip(0, len(colours) - 1)
        extra = [*byte(colours[ids]).transpose(2, 0, 1), byte(read(source.canopy) * 255)]
    lakes = source.saved_lake_sign if style == "biomes" else source.lake_sign
    planes = np.array([*height(land_side), *height(sea_side),
                       byte(128 + read(source.coast_sign) * 108), byte(128 + read(lakes) * 108),
                       byte(shade * 255), byte(ice * 255), read(source.biome_id), cover, *extra], dtype=np.uint8)
    info = dict(version=VERSION, planes=len(planes), x=x, y=y, w=planes.shape[2], h=planes.shape[1])
    if not x and not y:
        info.update(_metadata(source, style, shallows, ink))
        if style == "shaded_atlas":
            info["exaggeration"] = pack.exaggeration
    return _block(info, planes)


def _block(info, planes):
    header = json.dumps(info, separators=(",", ":"), allow_nan=False).encode()
    return len(header).to_bytes(4, "big") + header + zlib.compress(planes, 2)


def _river_colour(style):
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


def _streams(source, plan, style):
    """Bucket a projected course once for all adjacent tiles at this zoom.

    Large or dense sheets keep the ordinary visible-tile route. Bound both
    the expansion into neighbouring tiles and the number of SVG vertices.
    """
    width, height = plan.bounds["width"], plan.bounds["height"]
    colour = _river_colour(style)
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


def _ink(source, plan, style, shallows):
    paths = []
    projection = plan.options["projection"]
    lines = coast_ripples(shallows)
    if lines and style not in ("satellite", "biomes"):
        paths.extend(tiles._ripples(source, plan.bounds, 8, projection, lines, tiles.ripple_ink(style)))
    if plan.options["rivers"]:
        colour = _river_colour(style)
        tiles.river_paths(paths, source, plan.bounds, projection, colour)
    return json.dumps(dict(paths=paths, limb_clip=tiles._limb_clip(projection, plan.bounds) if paths else None),
                      separators=(",", ":")).encode()


def _draw(world_dir, plan, native, x, y, streams):
    """Only use ground the shader can reproduce. Keep expensive work bounded."""
    look = load_presentation(world_dir)
    if look.get("planet_palette", "earth") != "earth":
        return None
    source_key = (os.path.realpath(world_dir), plan.stamp)
    with tiles._LOCK:
        if source_key not in tiles._SOURCES:
            # Inspect headers only, once before opening a new world.
            from .field_source import WorldFieldSource
            from .grid_for import is_flat
            rows, cols = WorldFieldSource(world_dir).shapes()["elevation"]
            if cols > MAX_COLUMNS or rows > MAX_ROWS or is_flat(world_dir):
                return None
        source = tiles._source(world_dir, plan.stamp, plan.options["rivers"])
    if native and (x * BLOCK >= source.columns or y * BLOCK >= source.rows):
        raise ValueError("tile is outside the world")
    if (source.columns > MAX_COLUMNS or source.rows > MAX_ROWS
            or source.walls is not None or source.earth_coast is not None or source.drawn_shapes
            or source.observed_lake_bits is not None):
        return None
    style = "biomes" if plan.view == "biomes" else look["map_style"]
    shallows = look["shallows"]
    if native:
        ink = bool((plan.options["rivers"] and (source.runs or source.courses or source.extra_runs))
                   or (style not in ("biomes", "satellite") and coast_ripples(shallows)))
        if ink and source.columns <= 1440 and (style in ("biomes", "satellite") or not coast_ripples(shallows)):
            ink = "streams"
        data = encode(source, x, y, style=style, shallows=shallows, ink=ink)
    elif streams:
        if (source.columns > 1440 or not plan.options["rivers"]
                or (style not in ("biomes", "satellite") and coast_ripples(shallows))):
            return None
        data = _streams(source, plan, style)
    else:
        data = _ink(source, plan, style, shallows)
    if tiles.revision(world_dir, plan.view) != plan.stamp:
        with tiles._LOCK:
            if tiles._SOURCES.get(source_key) is source:
                del tiles._SOURCES[source_key]
        raise tiles.TileChangedWhileDrawing("The world changed while the tile was drawing.")
    return data


def render(world_dir: str, kind: str, view: str, level: int, x: int, y: int, *,
           expected_revision=None, projection="equirectangular") -> Path | None:
    """None asks the client to use the usual picture tiles for this world."""
    if view not in tiles.TERRAIN_VIEWS or projection not in ("equal-earth", "equirectangular"):
        return None
    streams = kind == "streams"
    if streams and (projection != "equal-earth" or x or y or not 0 <= level <= 4):
        return None
    native = kind == "fields"
    if native and (level or not 0 <= x < MAX_COLUMNS // BLOCK or not 0 <= y < MAX_ROWS // BLOCK):
        raise ValueError("tile is outside the world")
    plan = tiles.tile_plan(world_dir, view, level, 0 if native else x, 0 if native else y,
                           projection=projection, expected_revision=expected_revision)
    path = (plan.cache_dir / f"{plan.stamp}-{view}-fields{VERSION}-{x}-{y}.bin" if native
            else plan.png_path.with_suffix(f".{kind}{VERSION}"))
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


def sampled_block(values, land, outside, style, shallows, scale, x, y):
    """A projected tile, after the map's own Standard/Fine/Finest blending.

    Closer maps have a local frame and may replace part of it at any
    refinement. Keep the existing halo-aware geometry and light sampling.
    The shader only needs pointwise reads here, never a neighbouring pixel.
    """
    def unit(a):
        return np.clip(np.rint(a * 255), 0, 255).astype(np.uint8)

    flags = land.astype(np.uint8) | (outside.astype(np.uint8) << 1)
    z = values["elevation"]
    floor = values.get("_sea_floor", z) if style != "satellite" else z
    height = np.clip(np.rint(np.where(land, z, floor)) + 32768, 0, 65535).astype(np.uint16)
    shade = unit(values["_shade"])
    extra = []
    if style == "satellite":
        lake = values["_lake_sign"] if "_lake_sign" in values else values["lake"]
        flags |= ((lake > 0) & land).astype(np.uint8) << 2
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
    return _block(info, planes)
