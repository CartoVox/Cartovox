"""The title screen's picture of a world that is not a globe.

The title screen (web/title-screen.js) shows a disc, region or flat world as
its own sheet on a tilted disc or plate. The Library card it used to borrow
is at most 1200 pixels (world/region_worlds.py ``CARD_LONG_PX``, the flat
world's ``MAP_LONG_SIDE_PX``) and the planet's box is up to 76 % of the
screen's height, so on a large or high-density screen the sheet looked
soft. This draws the world's own map again at one of :data:`SIZES`, the
one the screen asks for:

* a region world: the region whole in natural colour, the card's view, its longer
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

The Library draws on the same pictures (web/library.js): its Continue band
shows a world's title picture, and :func:`cover` gives its card and band the
world's illustrated atlas plate when the atlas has drawn one.
"""

from __future__ import annotations

import io
import math
import os
from typing import Callable, Tuple

import numpy as np

#: The sizes the title screen may ask for, in pixels across the picture's
#: longer side (a disc's rim). 1024 serves compact previews and paired planet
#: textures alongside the desktop sizes.
SIZES = (1024, 1600, 2048, 2560)
#: A globe's texture may also be asked for this wide: it wraps the whole
#: planet, so a planet about 1,300 device pixels across (a 2560 x 1440
#: screen at 2x, or a 4K one) shows a little over 4,000 texture pixels round
#: its equator. At 2,048 the coasts on the turning planet were soft steps.
GLOBE_SIZES = SIZES + (4096,)
#: Bumped when the drawing changes, so kept pictures are drawn again.
#: 5: a disc or region in natural colour, as its card (region_worlds
#: CARD_VIEW), and a disc clear past its Edge.
VERSION = 5
#: The widest globe texture: the World map's relief at tile level 2
#: (thirty-two tiles); up to 2,048 wide it is drawn from level 1 (eight).
GLOBE_MAX_PX = 4096
GLOBE_LEVEL = 1
CONTENT_TYPE = "image/webp"
WEBP_QUALITY = 88
#: The Library's pictures of a world's art (:func:`cover`), in pixels
#: across: a card, the Continue band, and the band on a 4K screen.
COVER_SIZES = (720, 1600, 2560)
#: Bumped when a cover's drawing changes, so kept covers are drawn again
#: (and title pictures are not). 2: without the plate's frame.
COVER_VERSION = 2
#: The shape of the card and the band a cover fills (web/styles.css
#: ``.card-media``, library-workspace.css), width over height.
COVER_ASPECT = 2.0
#: The world's whole illustrated atlas plate, unlabelled first: on a card
#: or the Continue band names at a tenth of their size are noise, and the
#: art is the drawing (world/plates.py ``WORLD_PLATE_FILENAME``).
COVER_PLATES = ("00-world-unlabelled", "00-world")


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
        from .ring_system import SYSTEM_FILE, cross_ring_records, is_ring_system
        if is_ring_system(world_dir):
            found = [SYSTEM_FILE]
            for _ring, folder in cross_ring_records(world_dir):
                for name in ("world_data.npz", "flat_world.json", "world_config.json"):
                    found.append(os.path.relpath(os.path.join(folder, name), world_dir))
            return tuple(found)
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


class _UseSavedRelief(Exception):
    """A waiting writer interrupted the optional sharp render."""


def picture(world_dir: str, size: int) -> bytes:
    """The world's title picture at ``size`` pixels, from the display cache
    or drawn now. ``ValueError`` for a size not in :data:`SIZES`."""
    body, _exact = picture_with_quality(world_dir, size)
    return body


def picture_with_quality(world_dir: str, size: int) -> tuple[bytes, bool]:
    """Return the picture and whether it is the exact cacheable result."""
    from . import render_cache
    from .freshness import stat_stamp
    size = int(size)
    if size not in GLOBE_SIZES:
        raise ValueError(f"A title picture is {', '.join(str(s) for s in SIZES)} pixels")
    kind = _kind(world_dir)
    if kind != "globe" and size not in SIZES:
        raise ValueError(f"A title picture is {', '.join(str(s) for s in SIZES)} pixels")
    if kind == "globe":
        return _globe_picture(world_dir, size)
    stamps = [(name, stat_stamp(os.path.join(world_dir, name))) for name in _sources(world_dir, kind)]
    if kind == "flat":
        from .ring_system import is_ring_system
        if is_ring_system(world_dir):
            stamps.append(("ring-system-still", 1))
    key = render_cache.key("title-picture", VERSION, kind, size, stamps)
    return render_cache.cached(world_dir, key, lambda: _draw(world_dir, kind, size)), True


def _globe_picture(world_dir: str, size: int) -> tuple[bytes, bool]:
    from . import render_cache
    from .map_tiles import StaleTileRevision, TileChangedWhileDrawing, revision

    stamp = revision(world_dir, "relief")
    key = render_cache.key("title-picture", VERSION, "globe", size, [("relief-tiles", stamp)])

    def draw() -> bytes:
        body = _webp(_globe(world_dir, size, stamp))
        if revision(world_dir, "relief") != stamp:
            raise TileChangedWhileDrawing("The world changed while the title picture was drawing.")
        return body

    try:
        return render_cache.cached(world_dir, key, draw), True
    except _UseSavedRelief as fallback:
        return fallback.args[0], False
    except (StaleTileRevision, TileChangedWhileDrawing):
        # With no saved relief, keep the original transient failure visible.
        body = _saved_globe_picture(world_dir)
        if body is not None:
            return body, False
        raise


def _saved_globe_picture(world_dir: str) -> bytes | None:
    """The complete equirectangular relief saved with the world, if present."""
    from PIL import Image
    from .globe_texture import spherical_pixels
    path = os.path.join(world_dir, "projection_sources", "01_relief.png")
    try:
        with Image.open(path) as saved:
            return _webp(spherical_pixels(saved, None).convert("RGB"))
    except FileNotFoundError:
        return None


def _draw(world_dir: str, kind: str, size: int) -> bytes:
    if kind == "flat":
        from .ring_system import is_ring_system
        if is_ring_system(world_dir):
            from .ring_system_still import render_system_still
            image = render_system_still(world_dir, int(size), max(1, round(int(size) * 0.625)))
        else:
            image = _flat(world_dir, size)
    else:
        image = _region(world_dir, size, kind == "disc")
    return _webp(image)


def _webp(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


def cover_art(world_dir: str) -> str | None:
    """The world's best drawn art, relative to its folder, or None.

    The Library leads with it (1.0 polish audit: the hero was the
    natural-colour map with a white polar band while the world's illustrated
    plate sat unseen in the Atlas). That is the whole-world atlas plate when
    the atlas has drawn one and the author has not taken it off the plate
    list. A region or disc world's whole plate is its hidden host planet's,
    never its own, so such a world has none and keeps its region's picture.
    """
    from . import atlas_plate_edits
    from .manifest import load_manifest
    from .region_worlds import MANIFEST_KEY
    from .sheet_files import find_sheet
    if isinstance((load_manifest(world_dir) or {}).get(MANIFEST_KEY), dict):
        return None
    removed = set(atlas_plate_edits.load(world_dir).get("removed") or ())
    for stem in COVER_PLATES:
        source = stem[:-len("-unlabelled")] if stem.endswith("-unlabelled") else stem
        found = find_sheet(os.path.join(world_dir, "plates", stem))
        if found and source not in removed:
            return os.path.relpath(found, world_dir).replace(os.sep, "/")
    return None


def cover(world_dir: str, size: int) -> bytes:
    """:func:`cover_art` at ``size`` pixels across (never enlarged), WebP,
    from the display cache or drawn now. :class:`NotPictured` when the
    world has no art yet; ``ValueError`` for a size not in
    :data:`COVER_SIZES`."""
    from . import render_cache
    from .freshness import stat_stamp
    size = int(size)
    if size not in COVER_SIZES:
        raise ValueError(f"A cover is {', '.join(str(s) for s in COVER_SIZES)} pixels")
    art = cover_art(world_dir)
    if art is None:
        raise NotPictured("This world has no drawn art yet")
    path = os.path.join(world_dir, art)
    key = render_cache.key("library-cover", COVER_VERSION, art, size, stat_stamp(path))
    return render_cache.cached(world_dir, key, lambda: _cover(world_dir, path, size))


def _map_share(world_dir: str, image_width: int) -> float | None:
    """How much of the whole plate's height its map takes, above the title
    and key band along its foot: the plate's own record of the room its
    labels had (world/atlas.py ``usable_map``) plus the frame round it.
    None when the record does not say."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    for row in summary.get("atlas_plates") or ():
        if not isinstance(row, dict) or row.get("file") != "00-world":
            continue
        usable = ((row.get("label_audit") or {}).get("budget") or {}).get("usable_map") or {}
        try:
            width, map_w, map_h = (float(row["width_px"]), float(usable["width_px"]),
                                   float(usable["height_px"]))
        except (KeyError, TypeError, ValueError):
            return None
        if not (0 < map_w <= width and map_h > 0) or image_width <= 0:
            return None
        return (map_h + (width - map_w)) / width
    return None


def _cover(world_dir: str, path: str, size: int) -> bytes:
    """The plate without its title and key band (a card names its world
    already) or its frame, at ``size`` across.

    The frame goes on every side: cut at the band, a plate kept its frame
    on the top and sides only, a gold line round three edges of the
    Library's picture that read as the picture's foot cut off (1.0.1
    owner report)."""
    from PIL import Image
    from .atlas import frame_widths
    with Image.open(path) as opened:
        image = opened.convert("RGB")
    inner = frame_widths(image.width, image.height)[1]
    bottom = image.height - inner
    share = _map_share(world_dir, image.width)
    if share:
        height = round(image.width * share)
        if 0 < height < image.height:
            # The map ends at the band's rule; the frame is not under it.
            bottom = height
    if image.width > 2 * inner and bottom > 2 * inner:
        image = image.crop((inner, inner, image.width - inner, bottom))
    image = _card_shape(image)
    if image.width > size:
        image = image.resize((size, max(1, round(image.height * size / image.width))),
                             Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buffer.getvalue()


def _card_shape(image):
    """``image`` widened or heightened to COVER_ASPECT with its own edge
    colour, centred: the card fills its frame with the picture, and a plate
    whose map is a little taller than the card cut the top and bottom of the
    world off (1.0 re-audit 2)."""
    import numpy as np
    from PIL import Image
    width, height = image.size
    wide = max(width, round(height * COVER_ASPECT))
    high = max(height, round(width / COVER_ASPECT))
    if (wide, high) == (width, height):
        return image
    # The plate's paper: its four corners a little inside the neatline,
    # outside a whole-world map's oval.
    pixels = np.asarray(image)
    x0, x1 = int(width * 0.02), max(int(width * 0.06), int(width * 0.02) + 1)
    y0, y1 = int(height * 0.02), max(int(height * 0.06), int(height * 0.02) + 1)
    corners = np.concatenate([pixels[a:b, c:d].reshape(-1, 3)
                              for a, b in ((y0, y1), (height - y1, height - y0))
                              for c, d in ((x0, x1), (width - x1, width - x0))])
    edge = tuple(int(v) for v in np.median(corners, axis=0))
    framed = Image.new("RGB", (wide, high), edge)
    framed.paste(image, ((wide - width) // 2, (high - height) // 2))
    return framed


def rim_share(disc) -> float:
    """How much of a disc's frame its rim spans, across (just under 1)."""
    from .disc_worlds import frame_arc_deg
    rim = math.sin(math.radians(float(disc["rim_deg"])) / 2.0)
    frame = math.sin(math.radians(frame_arc_deg(disc)) / 2.0)
    return min(1.0, rim / frame) if frame > 0 else 1.0


def _region(world_dir: str, size: int, disc: bool):
    """The region whole in the card's view; a disc cropped to its rim, and
    clear past its Edge (region_views.render_picture)."""
    from PIL import Image
    from . import region_maps as rm
    from .region_generation import shown_record
    from .region_views import picture_size, render_picture
    from .region_worlds import CARD_VIEW, card_paths, home
    record = home(world_dir)
    rid, level = str(record["region"]), str(record.get("level") or "standard")
    side = int(math.ceil(size / rim_share(record["disc"]))) if disc else size
    card, _ = card_paths(world_dir, rid)
    mode = "RGBA" if disc else "RGB"
    if os.path.isfile(card) and shown_record(world_dir, rid, level) is None:
        # Backups carry this map with them while their region tiles rebuild.
        with Image.open(card) as saved:
            dimensions = picture_size(*saved.size, side, side)
            whole = saved.convert(mode).resize(dimensions, Image.Resampling.LANCZOS)
    else:
        frame = rm.plan_level(world_dir, rm.read_spec(world_dir, rid), level)["steps"][-1].frame
        dimensions = picture_size(frame.w, frame.h, side, side)
        body = render_picture(world_dir, rid, level, *dimensions, view=CARD_VIEW)
        with Image.open(io.BytesIO(body)) as rendered:
            whole = rendered.convert(mode)
    if not disc:
        return whole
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


def relief_sheet(world_dir: str, size: int, projection: str, *, display_width: int | None = None,
                 expected_revision: str | None = None,
                 checkpoint: Callable[[], None] | None = None):
    """The whole World map from its relief tiles and vector coast and river ink."""
    import json
    from PIL import Image, ImageColor, ImageDraw
    from .presentation import sheet_aspect
    from .map_tiles import TILE_SIZE, render_tile
    if checkpoint is not None:
        checkpoint()
    level = _globe_level(size)
    columns, rows = 2 ** (level + 1), 2 ** level
    width, height = columns * TILE_SIZE, rows * TILE_SIZE
    ground = Image.new("RGBA", (width, height))
    for y in range(rows):
        for x in range(columns):
            if checkpoint is not None:
                checkpoint()
            with Image.open(render_tile(world_dir, "relief", level, x, y, projection=projection,
                                        expected_revision=expected_revision)) as tile:
                bleed = (tile.width - TILE_SIZE) // 2
                ground.paste(tile.convert("RGBA").crop((bleed, bleed, bleed + TILE_SIZE, bleed + TILE_SIZE)),
                             (x * TILE_SIZE, y * TILE_SIZE))
            if checkpoint is not None:
                checkpoint()
            with open(render_tile(world_dir, "relief", level, x, y, geography=True,
                                  projection=projection, expected_revision=expected_revision),
                      encoding="utf-8") as handle:
                drawn = json.load(handle)
            # Clip the ink at tile seams. The interactive map gives rivers
            # a bank line of fixed screen width, underneath all confluences.
            ink = Image.new("RGBA", (TILE_SIZE * 2, TILE_SIZE * 2))
            pen = ImageDraw.Draw(ink)
            paths = drawn.get("paths") or []
            if display_width:
                rivers = [row for row in paths if row["kind"] == "rivers"]
                passes = [([row for row in paths if row["kind"] != "rivers"], False),
                          (rivers, True), (rivers, False)]
            else:
                passes = [(paths, False)]
            for rows_to_draw, bank in passes:
                for row in rows_to_draw:
                    line_width = float(row.get("width") or 1)
                    colour = row.get("colour") or "#476f88"
                    opacity = 1.0
                    if display_width:
                        line_width = min(4, max(.35, line_width) + (.65 if bank else 0))
                        line_width *= width / display_width
                        colour = "#244354" if bank else colour
                        opacity = .65 if bank else row.get("opacity", 1)
                    stroke = max(1, round(line_width * 2))
                    fill = (*ImageColor.getrgb(colour), round(opacity * 255))
                    for line in _ink_lines(row["d"]):
                        pen.line([(px * 2, py * 2) for px, py in line],
                                 fill=fill, width=stroke, joint="curve")
            ground.alpha_composite(ink.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS),
                                   (x * TILE_SIZE, y * TILE_SIZE))
    if checkpoint is not None:
        checkpoint()
    across = min(int(size), GLOBE_MAX_PX)
    dimensions = (across, round(across / sheet_aspect(projection)))
    if ground.size != dimensions:
        ground = ground.resize(dimensions, Image.Resampling.LANCZOS)
    return ground


def _globe(world_dir: str, size: int, stamp: str):
    """Wrap the equirectangular relief sheet onto the title planet."""
    from .folder_access import writer_waiting
    from .globe_texture import spherical_pixels

    fallback_unavailable = False

    def checkpoint():
        nonlocal fallback_unavailable
        if fallback_unavailable or not writer_waiting(world_dir):
            return
        # The reader still owns the folder. A missing or unreadable fallback
        # leaves the ordinary sharp renderer and its error handling in charge.
        try:
            fallback = _saved_globe_picture(world_dir)
        except OSError:
            fallback = None
        if fallback is not None:
            raise _UseSavedRelief(fallback)
        fallback_unavailable = True

    relief = relief_sheet(world_dir, size, "equirectangular",
                         expected_revision=stamp, checkpoint=checkpoint)
    checkpoint()
    texture = spherical_pixels(relief, None).convert("RGB")
    checkpoint()
    return texture
