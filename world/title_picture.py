"""The title screen's picture of a world that is not a globe.

The title screen (web/title-screen.js) shows a disc, region or flat world as
its own sheet on a tilted disc or plate. The Library card it used to borrow
is at most 1200 pixels (world/region_worlds.py ``CARD_LONG_PX``, the flat
world's ``MAP_LONG_SIDE_PX``) and the planet's box is up to 76 % of the
screen's height, so on a large or high-density screen the sheet looked
soft. This draws the world's own map again at one of :data:`SIZES`, the
one the screen asks for:

* a region world: the region whole in relief, the card's view, its longer
  side the size asked for;
* a disc world: the same, cropped to the rim (its card is framed a little
  past it, world/disc_worlds.py ``FRAME_PAST_RIM``), the rim's diameter the
  size asked for;
* a flat world: its relief drawn again from its saved fields at the size
  asked for, ground and coasts interpolated rather than each cell enlarged;
* a globe: the texture the title planet wears, from the World map's own
  sharpened relief (world/map_tiles.py) rather than the saved relief sheet,
  which is the simulation grid's size (360 pixels across for a Sketch).
  Drawn at most :data:`GLOBE_MAX_PX` wide; its rivers, lakes and coasts are
  the tiles' own ink, and the rows at each pole are blended as the World
  map's globe blends them (world/globe_texture.py).

Pictures are kept in the world's display cache (world/render_cache.py),
keyed by the files they are drawn from, so a rebuilt world is drawn again
and an unchanged one is read back. WebP, as the title screen's other art:
a 2560-pixel relief is a few hundred kilobytes rather than several
megabytes of PNG.
"""

from __future__ import annotations

import io
import math
import os
from typing import Tuple

import numpy as np

#: The sizes the title screen may ask for, in pixels across the picture's
#: longer side (a disc's rim). Below the smallest, the card is sharp enough.
SIZES = (1600, 2048, 2560)
#: A globe's texture may also be asked for this wide: it wraps the whole
#: planet, so a planet about 1,300 device pixels across (a 2560 x 1440
#: screen at 2x, or a 4K one) shows a little over 4,000 texture pixels round
#: its equator. At 2,048 the coasts on the turning planet were soft steps.
GLOBE_SIZES = SIZES + (4096,)
#: Bumped when the drawing changes, so kept pictures are drawn again.
VERSION = 2
#: The widest globe texture: the World map's relief at tile level 2
#: (thirty-two tiles); up to 2,048 wide it is drawn from level 1 (eight).
GLOBE_MAX_PX = 4096
GLOBE_LEVEL = 1
CONTENT_TYPE = "image/webp"
WEBP_QUALITY = 88


class NotPictured(LookupError):
    """The world is a globe, or its region is not chosen yet."""


def shape(world_dir: str) -> str:
    """``disc``, ``region`` or ``flat``; :class:`NotPictured` for a globe."""
    from .flat_library import is_flat_world
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    if is_flat_world(world_dir):
        return "flat"
    record = (load_manifest(world_dir) or {}).get(MANIFEST_KEY)
    if isinstance(record, dict) and record.get("region"):
        return "disc" if isinstance(record.get("disc"), dict) else "region"
    raise NotPictured("The title screen shows a globe world on its planet")


def _kind(world_dir: str) -> str:
    """:func:`shape`, or ``globe`` for a world that is neither a region nor
    flat; a region world whose region is not chosen yet stays unpictured."""
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    try:
        return shape(world_dir)
    except NotPictured:
        if isinstance((load_manifest(world_dir) or {}).get(MANIFEST_KEY), dict):
            raise
        return "globe"


def _sources(world_dir: str, kind: str) -> Tuple[str, ...]:
    """The files a picture is drawn from: a new one is a new picture."""
    if kind == "flat":
        return ("world_data.npz", "flat_world.json", "world_config.json")
    from .manifest import MANIFEST_NAME
    from .region_worlds import card_paths, home
    from .region_generation import build_path
    record = home(world_dir)
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    picture, _facts = card_paths(world_dir, rid)
    return (MANIFEST_NAME, "presentation.json",
            os.path.relpath(build_path(world_dir, rid, level), world_dir),
            os.path.relpath(picture, world_dir))


def picture(world_dir: str, size: int) -> bytes:
    """The world's title picture at ``size`` pixels, from the display cache
    or drawn now. ``ValueError`` for a size not in :data:`SIZES`."""
    from . import render_cache
    from .freshness import stat_stamp
    size = int(size)
    if size not in GLOBE_SIZES:
        raise ValueError(f"A title picture is {', '.join(str(s) for s in SIZES)} pixels")
    kind = _kind(world_dir)
    if kind != "globe" and size not in SIZES:
        raise ValueError(f"A title picture is {', '.join(str(s) for s in SIZES)} pixels")
    if kind == "globe":
        from .map_tiles import revision
        stamps = [("relief-tiles", revision(world_dir, "relief"))]
    else:
        stamps = [(name, stat_stamp(os.path.join(world_dir, name))) for name in _sources(world_dir, kind)]
    key = render_cache.key("title-picture", VERSION, kind, size, stamps)
    return render_cache.cached(world_dir, key, lambda: _draw(world_dir, kind, size))


def _draw(world_dir: str, kind: str, size: int) -> bytes:
    if kind == "globe":
        image = _globe(world_dir, size)
    elif kind == "flat":
        image = _flat(world_dir, size)
    else:
        image = _region(world_dir, size, kind == "disc")
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


def rim_share(disc) -> float:
    """How much of a disc's frame its rim spans, across (just under 1)."""
    from .disc_worlds import frame_arc_deg
    rim = math.sin(math.radians(float(disc["rim_deg"])) / 2.0)
    frame = math.sin(math.radians(frame_arc_deg(disc)) / 2.0)
    return min(1.0, rim / frame) if frame > 0 else 1.0


def _region(world_dir: str, size: int, disc: bool):
    """The region whole in the card's view; a disc cropped to its rim."""
    from PIL import Image
    from . import region_maps as rm
    from .region_views import picture_size, render_picture
    from .region_worlds import CARD_VIEW, home
    record = home(world_dir)
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    frame = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)["steps"][-1].frame
    if not disc:
        width, height = picture_size(frame.w, frame.h, size, size)
        return Image.open(io.BytesIO(render_picture(world_dir, rid, level, width, height,
                                                    view=CARD_VIEW))).convert("RGB")
    # Drawn wide enough that the rim, once the frame past it is cut away,
    # is the size asked for.
    side = int(math.ceil(size / rim_share(record["disc"])))
    whole = Image.open(io.BytesIO(render_picture(world_dir, rid, level, side, side,
                                                 view=CARD_VIEW))).convert("RGB")
    left = (whole.width - size) // 2
    top = (whole.height - size) // 2
    return whole.crop((left, top, left + size, top + size))


def flat_size(width: int, height: int, size: int) -> Tuple[int, int]:
    """A flat sheet's pixels: its longer side ``size``, keeping its shape."""
    scale = size / max(1, width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _flat(world_dir: str, size: int):
    """The flat world's relief map (world/flat_world.py ``draw_maps``),
    drawn at ``size``: the ground's height and every mask are interpolated
    to the picture's pixels before they are coloured, so coasts, lakes and
    the sheet's own edge are drawn at its resolution, not a cell's."""
    from PIL import Image, ImageDraw
    from . import flat_world as fw
    from .flat_library import _fields, saved_grid
    fields = _fields(world_dir, ("elevation", "land", "lake", "is_river", "flat_inside"))
    if "elevation" not in fields or "land" not in fields:
        raise FileNotFoundError("This flat world has no saved ground")
    grid = saved_grid(world_dir, fields)
    elevation = fields["elevation"].astype(np.float32)
    land = fields["land"].astype(bool)
    rows, cols = elevation.shape
    width, height = flat_size(cols, rows, size)
    shade = np.where(land, fw.hillshade(grid, elevation), 0.36).astype(np.float32)

    def up(values, resample=Image.Resampling.BILINEAR):
        return np.asarray(Image.fromarray(np.asarray(values, dtype=np.float32), "F")
                          .resize((width, height), resample))

    def mask(name, threshold=0.5):
        found = fields.get(name)
        if found is None:
            return np.zeros((height, width), dtype=bool)
        return up(found.astype(np.float32)) >= threshold

    ground = up(elevation, Image.Resampling.BICUBIC)
    on_land = up(land.astype(np.float32)) >= 0.5
    rgb = np.where(on_land[..., None], fw._ramp(ground, fw.LAND_RAMP), fw._ramp(ground, fw.SEA_RAMP))
    rgb = rgb * (0.55 + 0.75 * up(shade)[..., None])
    # A river is a line of single cells: kept where it covers a third of a
    # pixel, so it stays a line as it is enlarged.
    rgb[mask("lake") | (mask("is_river", 1.0 / 3.0) & on_land)] = fw.RIVER_RGB
    inside = fields.get("flat_inside")
    if inside is not None:
        rgb[up(inside.astype(np.float32)) < 0.5] = fw.VOID_RGB
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    if grid.edge == "walled":
        scale = width / max(1, cols)
        ImageDraw.Draw(image).rectangle([0, 0, width - 1, height - 1], outline=fw.WALL_RGB,
                                        width=max(3, int(round(scale * 2))))
    return image


def _ink_lines(path: str):
    """The polylines of an SVG path of M and L commands, as point lists."""
    lines, current = [], []
    for token in path.replace(",", " ").split():
        if token in ("M", "L") or token[0] in "ML":
            command, token = token[0], token[1:]
            if command == "M" and current:
                lines.append(current)
                current = []
            if not token:
                continue
        current.append(float(token))
    if current:
        lines.append(current)
    return [list(zip(line[0::2], line[1::2])) for line in lines if len(line) >= 4]


def _globe_level(size: int) -> int:
    """The relief tiles' level a texture ``size`` wide is drawn from: the
    first whose whole world is at least that wide."""
    from .map_tiles import TILE_SIZE
    level = GLOBE_LEVEL
    while 2 ** (level + 1) * TILE_SIZE < min(int(size), GLOBE_MAX_PX):
        level += 1
    return level


def _globe(world_dir: str, size: int):
    """The title planet's texture: the World map's relief tiles at the
    level :func:`_globe_level` picks, their ink drawn on at twice the size
    and reduced, then sized to ``size`` across (at most
    :data:`GLOBE_MAX_PX`)."""
    import json
    from PIL import Image, ImageDraw
    from .globe_texture import spherical_pixels
    from .map_tiles import TILE_SIZE, render_tile
    level = _globe_level(size)
    columns, rows = 2 ** (level + 1), 2 ** level
    width, height = columns * TILE_SIZE, rows * TILE_SIZE
    ground = Image.new("RGB", (width, height))
    ink = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    pen = ImageDraw.Draw(ink)
    for y in range(rows):
        for x in range(columns):
            with Image.open(render_tile(world_dir, "relief", level, x, y)) as tile:
                bleed = (tile.width - TILE_SIZE) // 2
                ground.paste(tile.convert("RGB").crop((bleed, bleed, bleed + TILE_SIZE, bleed + TILE_SIZE)),
                             (x * TILE_SIZE, y * TILE_SIZE))
            with open(render_tile(world_dir, "relief", level, x, y, geography=True),
                      encoding="utf-8") as handle:
                drawn = json.load(handle)
            for row in drawn.get("paths") or []:
                stroke = max(1, int(round(float(row.get("width") or 1) * 2)))
                for line in _ink_lines(str(row.get("d") or "")):
                    points = [((x * TILE_SIZE + px) * 2, (y * TILE_SIZE + py) * 2) for px, py in line]
                    pen.line(points, fill=str(row.get("colour") or "#476f88"), width=stroke, joint="curve")
    ground = ground.convert("RGBA")
    ground.alpha_composite(ink.resize((width, height), Image.Resampling.LANCZOS))
    across = min(int(size), GLOBE_MAX_PX)
    if across < width:
        ground = ground.resize((across, across // 2), Image.Resampling.LANCZOS)
    return spherical_pixels(ground, None).convert("RGB")
