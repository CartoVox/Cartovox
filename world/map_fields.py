"""Natural relief for the interactive globe. Native blocks never depend on zoom.

V2: big-endian JSON byte count, UTF-8 metadata, then zlib-compressed byte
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
from .map_appearance import ramp_stops, below_sea_land_colour, ramp
from .presentation import load_presentation

VERSION = 2
BLOCK = 512
MAX_COLUMNS = 4096
MAX_ROWS = 2048


def _metadata(source):
    from . import relief_light as light
    from .biomes import BIOME_INDEX, BIOME_COLORS
    from .desert_ground import MATERIALS
    from .ice_sheets import ICE_SHEET_WHITE, ICE_SHEET_WASH
    from .presentation import _equal_earth_extent

    land, sea = ramp_stops("natural")
    suns = []
    altitude = math.radians(light.ALTITUDE_DEG)
    for azimuth, share in light.LIGHTS:
        angle = math.radians(90 - azimuth)
        suns.extend([math.cos(altitude) * math.cos(angle), math.cos(altitude) * math.sin(angle),
                     math.sin(altitude), share])
    built = BIOME_INDEX["built_ground"]
    return dict(width=source.columns, height=source.rows, block=BLOCK, radius=source.radius_km,
                land=[[*rgb, z] for z, rgb in land], sea=[[*rgb, z] for z, rgb in sea],
                hollow=list(map(float, below_sea_land_colour(land))), ice=[*ICE_SHEET_WHITE, ICE_SHEET_WASH],
                built=[*map(int, BIOME_COLORS[built]), built], sand=[m.colour for m in MATERIALS],
                suns=suns, extent=_equal_earth_extent(), exaggeration=light.EXAGGERATION)


def encode(source, x, y):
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
    planes = np.array([*height(source.land_side), *height(source.sea_side),
                       byte(128 + read(source.coast_sign) * 108), byte(128 + read(source.lake_sign) * 108),
                       byte(shade * 255), byte(ice * 255), read(source.biome_id), cover], dtype=np.uint8)
    info = dict(version=VERSION, x=x, y=y, w=planes.shape[2], h=planes.shape[1])
    if not x and not y:
        info.update(_metadata(source))
    header = json.dumps(info, separators=(",", ":"), allow_nan=False).encode()
    return len(header).to_bytes(4, "big") + header + zlib.compress(planes, 2)


def _ink(source, plan):
    paths = []
    projection = plan.options["projection"]
    if plan.options["rivers"]:
        water = ramp(np.array(-200), ramp_stops("natural")[1])
        colour = "#%02x%02x%02x" % tuple(map(int, water))
        tiles.river_paths(paths, source, plan.bounds, projection, colour)
    return json.dumps(dict(paths=paths, limb_clip=tiles._limb_clip(projection, plan.bounds) if paths else None),
                      separators=(",", ":")).encode()


def _draw(world_dir, plan, native, x, y):
    """Only use ground the shader can reproduce. Keep expensive work bounded."""
    look = load_presentation(world_dir)
    if (look["map_style"] != "natural" or look["shallows"] != "glow"
            or look.get("planet_palette", "earth") != "earth"):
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
    data = encode(source, x, y) if native else _ink(source, plan)
    if tiles.revision(world_dir, plan.view) != plan.stamp:
        with tiles._LOCK:
            if tiles._SOURCES.get(source_key) is source:
                del tiles._SOURCES[source_key]
        raise tiles.TileChangedWhileDrawing("The world changed while the tile was drawing.")
    return data


def render(world_dir: str, kind: str, view: str, level: int, x: int, y: int, *,
           expected_revision=None, projection="equirectangular") -> Path | None:
    """None asks the client to use the usual picture tiles for this world."""
    if view != "relief" or projection not in ("equal-earth", "equirectangular"):
        return None
    native = kind == "fields"
    if native and (level or not 0 <= x < MAX_COLUMNS // BLOCK or not 0 <= y < MAX_ROWS // BLOCK):
        raise ValueError("tile is outside the world")
    plan = tiles.tile_plan(world_dir, view, level, 0 if native else x, 0 if native else y,
                           projection=projection, expected_revision=expected_revision)
    path = (plan.cache_dir / f"{plan.stamp}-fields{VERSION}-{x}-{y}.bin" if native
            else plan.png_path.with_suffix(f".ink{VERSION}"))
    if path.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    plan.png_path = path
    drawing = tiles.hold_tile(plan)
    try:
        with drawing:
            if not path.is_file():
                with tiles._WORKERS:
                    data = _draw(world_dir, plan, native, x, y)
                if data is None:
                    return None
                tiles._publish_tile_file(plan.cache_dir, path, data)
                tiles._trim_now_and_then(plan.cache_dir)
    finally:
        tiles.let_go_tile(plan, drawing)
    tiles.touch_tile(path)
    return path
