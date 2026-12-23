"""Frames of a world while it is still being built.

A finished world is worth the wait; a blank progress bar for a minute and a
half is not, and it is the same wait either way. Nothing about the pipeline
changes here -- the simulation runs exactly as it did, in the same order, to
the same numbers. What changes is that some of its intermediate results are
also drawn, cheaply, and handed to whoever is watching.

The frames are deliberately few and deliberately early:

* **relief**, as soon as tectonics has settled the seam -- measured at about
  six seconds into a Quick build, which is the first moment there is a world
  to look at at all.
* **climate**, once the first climate solve has decided where it rains and
  where it freezes, drawn over the same relief.
* **biomes**, once the climate and the rivers have decided what grows where,
  with the rivers and lakes on it. It is the stage where a world stops
  looking like terrain and starts looking like somewhere.
* **map**, towns, roads and names, the moment the data maps are drawn.
  Nothing is drawn for it: the biomes picture stays up under its caption.
  The finished world's own first frame -- the World map as it opens -- is
  the browser's to draw (web/map-first-frame.js), so the last picture is
  the map the author lands on. A build with atlas plates spends most of its
  time after this one.

Every frame is provisional and says so: nothing is saved until the build
ends, and later stages still move what an earlier frame showed (ice cuts
fjords, rivers carve valleys and build deltas).

The first three are drawn as the World map draws its relief (``map_look``):
in the projection, style and shallows the world opens with, the coast a
smoothed fractal edge between cells, the map's one light, rain and snow or
the biomes tinting the land in the style's own colours, the rivers inked.
A raw raster of chart colours was the ugliest thing in a first run. Each
costs a few tenths of a second at FRAME_WIDTH, so they are drawn on a
thread beside the build from copies of its arrays (``emitter``), and the
build settles them before publication and when it ends. A frame that cannot be
drawn is skipped in silence: a decorative picture must never be able to
fail a build.

A rebuild shows the same pictures (``emitter(..., fields=False)``) but writes
no packed fields: there is no build workbench for a world that already
exists, which has the Sculptor.

**The ground to work on while it builds.** Beside each picture the emitter
also writes the numbers it was drawn from, packed (:func:`pack_fields`), so the
browser can let an author start work on what already exists: stage terrain
edits over the relief (the very field the rebuild applies sculpt edits to --
the relief frame is emitted at exactly that point in the pipeline), and read
heights, climate and biomes cell by cell. The fields are copies taken from
arrays the pipeline already holds; nothing is computed for them and nothing is
read back, so the build cannot tell whether anyone is working on them. They
are scaffolding for the length of one build: the job runner removes them when
the build ends (:func:`discard_fields`), whatever way it ends.
"""

from __future__ import annotations

import json
import math
import os
import struct
import threading
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

import numpy as np
from .windows_safe import atomic_write_bytes, replacing


#: Where frames are written inside the world folder. The directory is already
#: used for seed thumbnails, and is not part of the saved scientific record.
PREVIEW_DIRNAME = "previews"
# Separate URLs let the viewer cross-fade from the provisional stroke to
# the repaired relief even though both belong to the same progress stage.
BRUSH_PICTURE = "rebuild-brush.png"

#: Stage -> the file it writes and what to call it while it is on screen,
#: in the order a build reaches them. The map stage writes nothing: its file
#: is the world's own map, named by the pipeline when it emits it.
FRAMES: Dict[str, Dict[str, Optional[str]]] = {
    "relief": {
        "file": "live-relief.png",
        "label": "Land and relief",
        "note": "The plates have settled. Climate, rivers and life come next.",
    },
    "climate": {
        "file": "live-climate.png",
        "label": "Rain and warmth",
        "note": "The first climate on the raw land. Ice and rivers will still reshape it.",
    },
    "biomes": {
        "file": "live-biomes.png",
        "label": "Biomes and rivers",
        "note": "What grows where, and where the water runs. Towns, realms and names come next.",
    },
    "map": {
        "file": None,
        "label": "Towns, roads and names",
        # Said of what it shows: the Landmarks & routes sheet, drawn as a map
        # (world/render.py), not yet the styled map the world opens on.
        "note": "Where the towns, roads and landmarks fell. The other maps and the story are still being written.",
    },
}


#: Stage -> the packed field written beside its frame (see the module notes).
FIELD_FILES: Dict[str, str] = {
    "relief": "live-relief.cvlf",
    "biomes": "live-biomes.cvlf",
}

#: Magic for a packed live field. Distinct from the Sculptor's ``CVSF`` (one
#: saved elevation) because a stage carries several arrays.
FIELD_MAGIC = b"CVLF"
FIELD_SCHEMA_VERSION = 1


def pack_fields(header: Mapping[str, Any],
                arrays: Sequence[Tuple[str, np.ndarray]]) -> bytes:
    """``CVLF`` + little-endian uint32 header length + UTF-8 JSON header +
    the arrays back to back, row-major, in the order the header lists them.

    The header names each array's dtype and byte offset (from the start of
    the body), so the reader never guesses; it is padded with spaces to a
    four-byte boundary so a typed-array view of the body can start on it.
    """
    listing = []
    bodies = []
    offset = 0
    for name, array in arrays:
        data = np.ascontiguousarray(array)
        listing.append({"name": name, "dtype": data.dtype.str,
                        "offset": offset, "bytes": int(data.nbytes)})
        bodies.append(data.tobytes())
        offset += int(data.nbytes)
        # Each array starts on a four-byte boundary too.
        pad = (-offset) % 4
        if pad:
            bodies.append(b"\0" * pad)
            offset += pad
    text = json.dumps({**dict(header), "arrays": listing},
                      separators=(",", ":")).encode("utf-8")
    text += b" " * ((-(len(FIELD_MAGIC) + 4 + len(text))) % 4)
    return FIELD_MAGIC + struct.pack("<I", len(text)) + text + b"".join(bodies)


def unpack_fields(data: bytes) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """The inverse of :func:`pack_fields` (the browser has its own reader)."""
    if data[:4] != FIELD_MAGIC:
        raise ValueError("not a packed live field")
    (length,) = struct.unpack("<I", data[4:8])
    header = json.loads(data[8:8 + length].decode("utf-8"))
    body = data[8 + length:]
    shape = (int(header["height"]), int(header["width"]))
    arrays = {}
    for row in header["arrays"]:
        start = int(row["offset"])
        chunk = body[start:start + int(row["bytes"])]
        arrays[row["name"]] = np.frombuffer(chunk, dtype=row["dtype"]).reshape(shape)
    return header, arrays


def _write_bytes(world_dir: str, name: str, payload: bytes) -> str:
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    # The same temporary-name rule as the pictures: a browser that asks
    # mid-write must get the last whole field or none.
    atomic_write_bytes(path, payload)
    return f"{PREVIEW_DIRNAME}/{name}"


def _field_header(stage: str, grid) -> Dict[str, Any]:
    return {"schema_version": FIELD_SCHEMA_VERSION, "stage": stage,
            "width": int(grid.w), "height": int(grid.h),
            "radius_km": float(grid.radius_km)}


def relief_field(world_dir: str, grid, elevation) -> str:
    """The relief as tectonics left it: the ground staged sculpt edits land on."""
    payload = pack_fields(
        {**_field_header("relief", grid),
         "note": "Height as the plates left it, before sculpt edits, erosion and ice."},
        [("elevation", np.asarray(elevation, dtype="<f4"))])
    return _write_bytes(world_dir, FIELD_FILES["relief"], payload)


def biome_field(world_dir: str, grid, biome_id, temperature, precipitation) -> str:
    """Biomes and the climate that chose them, compact enough to be cheap.

    Tenths of a degree and whole millimetres are finer than anything the
    inspector shows, and halve what float32 would cost at Full.
    """
    from .biomes import BIOME_COLORS, BIOME_NAMES, BIOMES

    temp = np.clip(np.rint(np.asarray(temperature, dtype=float) * 10.0),
                   -32768, 32767).astype("<i2")
    rain = np.clip(np.rint(np.asarray(precipitation, dtype=float)),
                   0, 65535).astype("<u2")
    ids = np.clip(np.asarray(biome_id), 0, 255).astype("u1")
    payload = pack_fields(
        {**_field_header("biomes", grid),
         "biome_names": list(BIOME_NAMES),
         "biome_keys": [row[0] for row in BIOMES],
         "biome_colors": np.asarray(BIOME_COLORS).astype(int).tolist(),
         "scales": {"temperature_c": 0.1, "precipitation_mm": 1.0}},
        [("temperature_c", temp), ("precipitation_mm", rain), ("biome_id", ids)])
    return _write_bytes(world_dir, FIELD_FILES["biomes"], payload)


def picture_name(stage: str, prefix: str = "live") -> Optional[str]:
    """The file a stage's picture is drawn to under ``prefix``."""
    name = FRAMES[stage]["file"]
    if not name:
        return None
    return f"{prefix}-{name.split('-', 1)[1]}"


def discard_pictures(world_dir: str, prefix: str = "rebuild") -> None:
    """Remove the pictures drawn under ``prefix`` (a rebuild's, by default)."""
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    try:
        present = os.listdir(directory)
    except OSError:
        return
    names = {picture_name(stage, prefix) for stage in FRAMES} - {None}
    if prefix == "rebuild":
        names.add(BRUSH_PICTURE)
    for name in names:
        # A write cut short leaves its temporary file (temporary_beside).
        for entry in present:
            if entry == name or entry.startswith(f".tmp-{name[:40]}-"):
                try:
                    os.remove(os.path.join(directory, entry))
                except OSError:
                    pass
    try:
        # A world that had no pictures before the rebuild had no folder for them.
        os.rmdir(directory)
    except OSError:
        pass


def discard_fields(world_dir: str) -> None:
    """Remove the packed fields once the build is over; the pictures stay.

    They exist so an author can work while a world builds. A saved world
    has its real archive, and a cancelled one is moved to the trash anyway.
    """
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    try:
        present = os.listdir(directory)
    except OSError:
        return
    for name in FIELD_FILES.values():
        # A write cut short leaves its temporary file (temporary_beside).
        for entry in present:
            if entry == name or entry.startswith(f".tmp-{name[:40]}-"):
                try:
                    os.remove(os.path.join(directory, entry))
                except OSError:
                    pass


def _write(world_dir: str, name: str, image) -> Optional[str]:
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    # Written through a temporary name so a poller that arrives mid-write
    # never reads a half-drawn PNG and decides the build produced a broken
    # image.
    with replacing(path) as temporary:
        image.save(temporary, format="PNG", optimize=False, compress_level=1)
    return f"{PREVIEW_DIRNAME}/{name}"


def numbered_picture(world_dir: str, stem: str, image) -> str:
    """Write ``image`` as ``previews/<stem>-<n>.png``, ``n`` one past the
    last of that stem, and remove all of them but the two before it.

    For a build that redraws its picture as it goes (a region's tiles
    landing): the page loads a picture again only when its name changes,
    and the one before stays on screen under it until it has loaded
    (web/generation-runner.js asks for it again to lay it there). The one
    before that is kept too: a poll that reports ``n`` can be answered just
    before ``n + 1`` lands, and ``n - 1`` must still be there when the
    page asks for it a moment later."""
    import re
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    pattern = re.compile(rf"^{re.escape(stem)}-(\d+)\.png$")
    numbers = [int(found.group(1)) for found in map(pattern.match, os.listdir(directory))
               if found]
    number = max(numbers, default=0) + 1
    path = _write(world_dir, f"{stem}-{number}.png", image)
    for old in numbers:
        if old < number - 2:
            try:
                os.remove(os.path.join(directory, f"{stem}-{old}.png"))
            except OSError:
                pass
    return path


def discard_numbered(world_dir: str, stem: str) -> None:
    """Remove every ``previews/<stem>-<n>.png`` (:func:`numbered_picture`)."""
    import re
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    try:
        present = os.listdir(directory)
    except OSError:
        return
    # A write cut short leaves its temporary file (temporary_beside).
    pattern = re.compile(rf"^(?:\.tmp-)?{re.escape(stem)}-\d+(?:\.png$|-)")
    for name in present:
        if pattern.match(name):
            try:
                os.remove(os.path.join(directory, name))
            except OSError:
                pass


def relief_frame(world_dir: str, grid, elevation, land,
                 name: Optional[str] = None) -> Optional[str]:
    """Draw the world as tectonics left it, as the World map draws relief."""
    return _write(world_dir, name or FRAMES["relief"]["file"],
                  map_look(world_dir, grid, elevation, land))


#: The width the stage pictures are drawn at: the World map's own sheet at
#: the level a laptop shows the whole world with (web/map-tiles.js
#: ``visibleTiles``), so the reveal's pictures and the map it lands on are
#: drawn to the same size.
FRAME_WIDTH = 2048
MIN_FRAME_WIDTH = 1440

#: How far the climate and the biomes colour the land over its relief, at
#: most: enough to read where it rains and what grows, little enough that
#: the land still reads as the World map's relief.
RAIN_TINT = 0.55
BIOME_TINT = 0.32
#: A river is drawn in once this many river cells drain through it.
RIVER_MIN_CELLS = 4
#: The casing under a river's core: the World map's (web/map-tiles.js).
RIVER_CASING = (36, 67, 84, 166)
#: Ground this cold on average (degrees C) is drawn fully as snow.
FROZEN_C = -12.0

#: Sheets already worked out for a projection, a width and a grid: every
#: frame of one build reads the same pixels' places on the world.
_SHEETS: Dict[Tuple[str, int, int, int], Any] = {}
_SHEETS_LOCK = threading.Lock()


def _look(world_dir: str) -> Dict[str, Any]:
    """The projection, style and shallows the World map opens this world
    with (world/presentation.py): a new world's defaults, a rebuilt
    world's own choices."""
    from .presentation import load_presentation
    try:
        return load_presentation(world_dir)
    except Exception:
        # An unreadable choice is the defaults' picture, never no picture.
        from .map_appearance import normalise_map_style, normalise_shallows
        from .presentation import normalise_projection
        return {"projection": normalise_projection(None),
                "map_style": normalise_map_style(None),
                "shallows": normalise_shallows(None)}


def _sheet(projection: str, width: int, columns: int, rows: int):
    """Where each pixel of a ``width``-wide sheet in ``projection`` falls on
    a ``columns`` x ``rows`` grid (cell units, a centre at a whole number),
    its latitude, and how much of it is on the world (the sheet's outline
    anti-aliased over a pixel, two by two samples a pixel)."""
    from types import SimpleNamespace
    from .presentation import inverse_fraction, sheet_aspect

    key = (projection, int(width), int(columns), int(rows))
    with _SHEETS_LOCK:
        if key in _SHEETS:
            return _SHEETS[key]
    height = max(1, int(round(width / sheet_aspect(projection))))
    fx = (np.arange(width) + 0.5) / width
    fy = (np.arange(height) + 0.5) / height
    longitude, latitude, valid = inverse_fraction(projection, fx[None, :], fy[:, None])
    longitude, latitude = np.broadcast_arrays(longitude, latitude)
    cover = np.zeros((height, width), dtype=np.float32)
    for dx in (-0.25, 0.25):
        for dy in (-0.25, 0.25):
            _lon, _lat, inside = inverse_fraction(
                projection, (fx[None, :] + dx / width), (fy[:, None] + dy / height))
            cover += np.broadcast_to(inside, cover.shape).astype(np.float32) * 0.25
    longitude = np.nan_to_num(np.asarray(longitude, dtype=np.float64))
    latitude = np.clip(np.nan_to_num(np.asarray(latitude, dtype=np.float64)), -90.0, 90.0)
    sheet = SimpleNamespace(
        width=int(width), height=height,
        sx=((longitude + 180.0) / 360.0 * columns - 0.5).astype(np.float32),
        sy=((90.0 - latitude) / 180.0 * rows - 0.5).astype(np.float32),
        latitude=latitude.astype(np.float32),
        valid=np.broadcast_to(valid, cover.shape) | (cover > 0), alpha=cover)
    # The four cells round each pixel and their bilinear weights, worked
    # out once: every field of every frame is read at the same places
    # (map_tiles._sample_points reads them the same way, afresh each time).
    x, y = np.floor(sheet.sx).astype(np.int64), np.floor(sheet.sy).astype(np.int64)
    wx, wy = sheet.sx - x, sheet.sy - y
    x0, x1 = x % columns, (x + 1) % columns
    y0, y1 = np.clip(y, 0, rows - 1), np.clip(y + 1, 0, rows - 1)
    sheet.corners = (y0 * columns + x0, y0 * columns + x1, y1 * columns + x0, y1 * columns + x1)
    sheet.weights = ((1 - wx) * (1 - wy), wx * (1 - wy), (1 - wx) * wy, wx * wy)
    with _SHEETS_LOCK:
        if len(_SHEETS) >= 4:
            _SHEETS.pop(next(iter(_SHEETS)))
        _SHEETS[key] = sheet
    return sheet


def _read(sheet, field) -> np.ndarray:
    """``field`` (on the grid's cells) read bilinearly at the sheet's pixels."""
    flat = np.asarray(field, dtype=np.float32).ravel()
    out = np.zeros(sheet.corners[0].shape, dtype=np.float32)
    for index, weight in zip(sheet.corners, sheet.weights):
        out += flat[index] * weight
    return out


def frame_width(columns: int) -> int:
    """The width a grid ``columns`` wide is drawn at: four pixels a cell,
    never below 1,440 (a Sketch grid full-screen) nor above FRAME_WIDTH."""
    return int(min(FRAME_WIDTH, max(MIN_FRAME_WIDTH, 4 * int(columns))))


def _style_colour(style: str, height_m: float) -> np.ndarray:
    """The style's land colour at ``height_m`` (world/map_appearance.py)."""
    from .map_appearance import ramp, ramp_stops
    return np.asarray(ramp(np.array([float(height_m)]), ramp_stops(style)[0])[0],
                      dtype=np.float32)


def _rain_tint(style: str, temperature, precipitation):
    """Where it rains and freezes, in the style's own land colours: wet
    ground its lowland green, dry ground its sandstone, frozen ground its
    snow. Returns the colour and how strongly it is laid, per cell."""
    wetness = np.log(np.maximum(np.asarray(precipitation, dtype=np.float32), 1.0) / 150.0)
    rain = np.clip(wetness / np.log(10.0), 0.0, 1.0)[..., None]
    wet, dry, snow = (_style_colour(style, metres) for metres in (0.0, 900.0, 5200.0))
    rgb = dry + (wet - dry) * rain
    cold = np.clip(-np.asarray(temperature, dtype=np.float32) / -FROZEN_C, 0.0, 1.0)[..., None]
    rgb = rgb + (snow - rgb) * cold
    weight = RAIN_TINT * (0.55 + 0.45 * np.maximum(np.abs(rain - 0.5) * 2.0, cold))
    return rgb, weight[..., 0]


def _biome_tint(style: str, biome_id):
    """What grows where, in the style's graded biome colours (the Graphical
    relief's land cover, world/render.py), laid lightly."""
    from .biomes import BIOME_COLORS
    from .map_appearance import grade_colors
    ids = np.clip(np.asarray(biome_id, dtype=np.int64), 0, len(BIOME_COLORS) - 1)
    rgb = np.asarray(grade_colors(BIOME_COLORS, style), dtype=np.float32)[ids]
    return rgb, np.full(ids.shape, BIOME_TINT, dtype=np.float32)


def _river_lines(image, grid, elevation, land, rivers, sheet, projection, colour):
    """The rivers drawn in, as ink from each river cell to the river or sea
    cell below it, at twice the sheet's pixels and read down so the lines
    are smooth."""
    from PIL import Image, ImageDraw
    from .presentation import crosses_cut, forward_fraction

    rivers = np.asarray(rivers, dtype=bool) & np.asarray(land, dtype=bool)
    rows, columns = rivers.shape
    if not rivers.any():
        return image
    z = np.asarray(elevation, dtype=np.float32)
    best = np.full(rivers.shape, np.inf, dtype=np.float32)
    target = np.zeros(rivers.shape + (2,), dtype=np.int32)
    ys, xs = np.mgrid[0:rows, 0:columns]
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            ny = np.clip(ys + dy, 0, rows - 1)
            nx = (xs + dx) % columns
            open_water = ~np.asarray(land, dtype=bool)[ny, nx]
            reach = rivers[ny, nx] | open_water
            height = np.where(open_water, -np.inf, z[ny, nx])
            height = np.where(reach & (height < z), height, np.inf)
            better = height < best
            best = np.where(better, height, best)
            target[..., 0] = np.where(better, ny, target[..., 0])
            target[..., 1] = np.where(better, nx, target[..., 1])
    flowing = rivers & np.isfinite(best)
    sy, sx = np.nonzero(flowing)
    ty, tx = target[sy, sx, 0], target[sy, sx, 1]
    # How many river cells drain through each, high ground first: the World
    # map draws a basin's trunk, not every headwater, at the whole world's
    # fit, and a trunk wider than its tributaries.
    reach = np.zeros(rivers.shape, dtype=np.float32)
    reach[sy, sx] = 1.0
    for index in np.argsort(-z[sy, sx], kind="stable"):
        if flowing[ty[index], tx[index]]:
            reach[ty[index], tx[index]] += reach[sy[index], sx[index]]
    size = reach[sy, sx]
    kept = size >= RIVER_MIN_CELLS
    sy, sx, ty, tx, size = sy[kept], sx[kept], ty[kept], tx[kept], size[kept]

    def degrees(row, column):
        return (column + 0.5) / columns * 360.0 - 180.0, 90.0 - (row + 0.5) / rows * 180.0

    def place(row, column):
        fx, fy = forward_fraction(projection, *degrees(row, column))
        return np.asarray(fx) * sheet.width * 2.0, np.asarray(fy) * sheet.height * 2.0

    # A step from one face of a butterfly or the icosahedron to a face the
    # sheet has parted would be drawn over the sky between them.
    joined = ~crosses_cut(projection, *degrees(sy, sx), *degrees(ty, tx))
    sy, sx, ty, tx, size = sy[joined], sx[joined], ty[joined], tx[joined], size[joined]
    x0, y0 = place(sy, sx)
    x1, y1 = place(ty, tx)
    ink = Image.new("RGBA", (sheet.width * 2, sheet.height * 2), (0, 0, 0, 0))
    pen = ImageDraw.Draw(ink)
    # About one sheet pixel for a small river, two for a trunk.
    widths = np.clip(np.round(2.0 + np.log2(size / RIVER_MIN_CELLS)), 2, 4).astype(int)
    segments = [row for row in zip(x0.tolist(), y0.tolist(), x1.tolist(), y1.tolist(),
                                   widths.tolist())
                # A step across the sheet's seam is the river going round
                # the back.
                if abs(row[2] - row[0]) <= sheet.width]
    # A dark casing under every core, as the World map inks its rivers
    # (web/map-tiles.js), so a pale river reads on pale ground.
    for (a, b, c, d, line) in segments:
        pen.line((a, b, c, d), fill=RIVER_CASING, width=line + 2)
    fill = tuple(int(v) for v in colour) + (255,)
    for (a, b, c, d, line) in segments:
        pen.line((a, b, c, d), fill=fill, width=line)
    ink = ink.resize((sheet.width, sheet.height), Image.Resampling.LANCZOS)
    return Image.alpha_composite(image, ink)


def map_look(world_dir: str, grid, elevation, land, *, tint=None, rivers=None,
             lakes=None, width: Optional[int] = None):
    """A stage of the build drawn as the World map draws its relief
    (world/map_tiles.py ``_draw``): in the projection, style and shallows
    the world opens with, the coast a smoothed fractal edge between cells
    (world/coastline.py), the sea's shelf one tone to a crisp edge, and the
    map's one light (world/relief_light.py). ``tint`` (colour and weight a
    cell) lays the climate or the biomes over the land; ``rivers`` and
    ``lakes`` are drawn in. An RGBA picture, clear off the sheet's outline.

    Only a picture: nothing it reads is changed or kept.
    """
    from dataclasses import replace
    from types import SimpleNamespace
    from PIL import Image
    from . import map_tiles as tiles
    from . import relief_light
    from .config import CONFIG
    from .map_appearance import ramp, ramp_stops, sea_relief_shading
    from .render import render_relief
    from .sphere import Grid

    look = _look(world_dir)
    projection, style, shallows = look["projection"], look["map_style"], look["shallows"]
    # Satellite and the stepped tints draw their own way; a picture of the
    # world taking shape keeps to the plain relief of the same palette.
    if style == "satellite":
        style = "natural"
    z_cells = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    rows, columns = land.shape
    sheet = _sheet(projection, int(width or frame_width(columns)), columns, rows)
    sx, sy = sheet.sx, sheet.sy
    scale = sheet.width / columns
    continuous = lambda field: _read(sheet, field)

    shore = tiles._edge_reader(sx, sy, columns, scale, continuous)(tiles._sign_field(land))
    shown = (shore > 0) & sheet.valid
    lake_cells = np.zeros(land.shape, dtype=bool) if lakes is None else (
        np.asarray(lakes, dtype=bool) & land)
    lake = np.zeros(shown.shape, dtype=bool)
    if lake_cells.any():
        lake = (tiles._edge_reader(sx, sy, columns, scale, continuous, salt=1)(
            tiles._sign_field(lake_cells)) > 0) & shown
    land_side = tiles._extend(z_cells, land)
    sea_side = tiles._smooth(tiles._extend(z_cells, ~land), tiles.SEA_SOFTENING_CELLS)
    z_land = tiles._within_cells(continuous(land_side), land_side, sx, sy)
    z_sea = tiles._within_cells(continuous(sea_side), sea_side, sx, sy)
    sea_tone = tiles._sea_tone(z_sea, z_sea, shallows)
    z = np.where(shown, z_land, z_sea if sea_tone is None else sea_tone)

    # The sheet's own pixels as a grid: their latitude and size on the
    # ground, and the world's slopes read at them, as a tile's are.
    pixels = Grid(sheet.width, sheet.height, grid.radius_km)
    pixels.lat2d = np.deg2rad(sheet.latitude)
    pixels.dlat_km = math.pi * grid.radius_km / sheet.height
    pixels.dlon_km = np.maximum(2 * pixels.dlat_km * np.cos(pixels.lat2d), 1e-6)
    pixels.cell_area_km2 = pixels.dlat_km * pixels.dlon_km
    ground_cells = np.where(land, land_side, sea_side)
    dlat_km = math.pi * grid.radius_km / rows
    km_x = np.maximum(2 * dlat_km * np.cos(np.deg2rad(90.0 - (np.arange(rows) + 0.5)
                                                     * 180.0 / rows)), 1e-3)
    east, south = relief_light.slopes(ground_cells, km_x, dlat_km)
    pixels.terrain_slopes = (continuous(east), continuous(south))
    nothing = np.zeros(shown.shape, dtype=bool)
    hydro = SimpleNamespace(
        lake=lake, salt_pan=nothing, land=shown, rivers=[], river_reaches=[],
        displayed_lakes=SimpleNamespace(lake=lake, salt_pan=nothing),
        displayed_delta_fan=np.zeros(shown.shape, dtype=np.float32))
    cfg = replace(CONFIG, hillshade_exaggeration=0.0, draw_graticule=False,
                  draw_titles=False)
    image = render_relief(pixels, cfg, z, shown, hydro, None, map_style=style,
                          shallows=shallows, draw_geography=False)
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32).copy()
    ground = shown & ~lake
    if tint is not None:
        colour, weight = tint
        laid = np.clip(continuous(np.asarray(weight, dtype=np.float32)), 0.0, 1.0)
        laid = np.where(ground, laid, 0.0)[..., None]
        painted = np.stack([continuous(np.asarray(colour[..., c], dtype=np.float32))
                            for c in range(3)], axis=-1)
        rgb = rgb * (1.0 - laid) + painted * laid

    # The map's one light: the four suns, the sky each point sees and the
    # valleys, on the ground and, lightly, on the sea floor.
    terms = relief_light.cell_terms(ground_cells, land, km_x, dlat_km)
    value = relief_light.relief(relief_light.hillshade(*pixels.terrain_slopes),
                                continuous(terms["ambient"]),
                                np.where(ground, continuous(terms["valley"]), 0.0))
    sea = np.where(lake, 0.0, sea_relief_shading(shallows))
    rgb = relief_light.apply(rgb, value, ground, sea=sea)

    alpha = (np.clip(sheet.alpha, 0.0, 1.0) * 255.0).astype(np.uint8)
    picture = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    if rivers is not None:
        water = ramp(np.array(-600.0 if style == "graphical" else -200.0), ramp_stops(style)[1])
        picture = _river_lines(picture, grid, z_cells, land, rivers, sheet, projection,
                               np.clip(water, 0, 255))
    return picture


def climate_frame(world_dir: str, grid, elevation, land, temperature,
                  precipitation, name: Optional[str] = None) -> Optional[str]:
    """Draw where it rains and where it freezes, over the World map's
    relief: the land takes the style's own wet, dry and snow colours, on a
    log scale of rainfall so a desert and a rainforest both read."""
    style = _look(world_dir)["map_style"]
    image = map_look(world_dir, grid, elevation, land,
                     tint=_rain_tint(style, temperature, precipitation))
    return _write(world_dir, name or FRAMES["climate"]["file"], image)


def biome_frame(world_dir: str, grid, elevation, biome_id, land, rivers=None,
                lakes=None, name: Optional[str] = None) -> Optional[str]:
    """Draw the classified world over the World map's relief, its biomes
    in the style's graded colours, with the rivers and lakes the
    hydrology found on it."""
    style = _look(world_dir)["map_style"]
    image = map_look(world_dir, grid, elevation, land, tint=_biome_tint(style, biome_id),
                     rivers=rivers, lakes=lakes)
    return _write(world_dir, name or FRAMES["biomes"]["file"], image)


def frame_beside(name: str, world_dir: str, grid: Any, args: tuple, kwargs: Dict[str, Any]) -> Optional[str]:
    """One of the frames above, in a process of its own."""
    from .ground_products import unpacked_grid
    return {"relief_frame": relief_frame, "climate_frame": climate_frame,
            "biome_frame": biome_frame}[name](world_dir, unpacked_grid(grid), *args, **kwargs)


#: Emitters drawing beside a build, by world folder: the build settles its
#: own (:func:`settle`) before anything clears or reads its pictures.
_ACTIVE: Dict[str, "_Emitter"] = {}
_ACTIVE_LOCK = threading.Lock()


def _key(world_dir: str) -> str:
    return os.path.realpath(world_dir)


class _Emitter:
    """``emit(stage, **values)``: see :func:`emitter`."""

    def __init__(self, world_dir: str, callback: Callable[[Dict[str, Any]], None],
                 fields: bool, prefix: str, background: bool,
                 draw: Optional[Callable[..., Optional[str]]] = None):
        self.world_dir = world_dir
        self.callback = callback
        self.fields = fields
        self.prefix = prefix
        self.draw = draw
        self.written: Dict[str, str] = {}
        # The last picture drawn, and the heights it stood on: a stage that
        # does not hand its heights on is drawn over the last ones seen.
        self.drawn: Dict[str, Any] = {}
        self.order = list(FRAMES)
        self.lock = threading.Lock()
        self.pending: list = []
        self.closed = False
        #: A local rebuild's processes (world/publication_readers.py), when
        #: one may draw: the thread here then waits without the interpreter.
        self.readers = None
        self.executor = None
        if background:
            from .generation_performance import SidePool
            # One thread, so the stages are drawn and reported in the
            # order the build reached them.
            self.executor = SidePool(
                max_workers=1, thread_name_prefix="cartovox-build-pictures")

    def __call__(self, stage: str, **values: Any) -> None:
        if FRAMES.get(stage) is None:
            return
        if self.executor is None:
            self._emit(stage, values)
            return
        # The arrays as they are now: the build goes on changing its own
        # (sculpt edits, ice, erosion) while the picture is drawn.
        try:
            held = {name: np.array(value, copy=True) if isinstance(value, np.ndarray) else value
                    for name, value in values.items()}
        except Exception:
            # Including MemoryError: a picture is never worth the build.
            return
        with self.lock:
            if self.closed:
                return
            try:
                self.pending.append(self.executor.submit(self._emit, stage, held))
            except RuntimeError:
                return

    def idle(self) -> bool:
        """Whether every stage handed over so far is drawn: a build that
        offers pictures as often as it likes offers the next only then."""
        with self.lock:
            return all(future.done() for future in self.pending)

    def flush(self) -> None:
        """Wait until every stage handed over so far is drawn and reported."""
        from concurrent.futures import wait
        with self.lock:
            pending, self.pending = list(self.pending), []
        if pending:
            wait(pending)

    def finish(self, cancel: bool = False) -> None:
        """Draw nothing more. ``cancel`` drops the stages not yet begun (a
        build that stopped); the one being drawn is waited for, so nothing
        writes into the folder after this returns."""
        with self.lock:
            self.closed = True
            pending, self.pending = list(self.pending), []
        if cancel:
            for future in pending:
                future.cancel()
        if self.executor is not None:
            self.executor.shutdown(wait=True)

    def _draw(self, stage: str, values: Mapping[str, Any]) -> Optional[str]:
        name = picture_name(stage, self.prefix)
        world_dir, drawn = self.world_dir, self.drawn
        if self.draw is not None and FRAMES[stage]["file"]:
            # A world not drawn on the globe's sheet (a region's or a disc's
            # tiles, a flat world's plane) draws its own picture.
            return self.draw(stage, values)
        if self.prefix == "rebuild" and stage == "relief" and "brush" in values:
            from .sculpt_preview import brush_picture
            image = brush_picture(world_dir, values["brush"], values["append"],
                                  _look(world_dir)["projection"])
            return _write(world_dir, BRUSH_PICTURE, image) if image is not None else None
        if values.get("elevation") is not None:
            drawn["elevation"] = np.array(values["elevation"], dtype=np.float32)
        if stage == "relief":
            return self._frame(relief_frame, values["grid"],
                               values["elevation"], values["land"], name=name)
        if stage == "climate":
            return self._frame(climate_frame, values["grid"], values["elevation"],
                               values["land"], values["temperature"],
                               values["precipitation"], name=name)
        if stage == "biomes":
            if drawn.get("elevation") is None or values.get("grid") is None:
                return None
            return self._frame(biome_frame, values["grid"], drawn["elevation"],
                               values["biome_id"], values["land"],
                               rivers=values.get("rivers"), lakes=values.get("lakes"),
                               name=name)
        # Towns, roads and names: the last picture stays up under their
        # caption. The finished world's own first frame is the browser's to
        # show (web/generation-runner.js landReveal): the Landmarks sheet
        # this used to point at was not the map the world opens on.
        return drawn.get("picture")

    def _frame(self, function: Callable[..., Optional[str]], grid: Any, *args: Any,
               **kwargs: Any) -> Optional[str]:
        """``function(world_dir, grid, ...)``, in one of the build's readers
        when it has enough of them to lend one to a picture."""
        here = lambda: function(self.world_dir, grid, *args, **kwargs)
        if self.readers is None or self.readers.count < 3:
            return here()
        from .ground_products import packed_grid
        from .publication_readers import result_or
        return result_or(self.readers.submit(
            "pictures", "live_preview", "frame_beside", None, function.__name__, self.world_dir,
            packed_grid(grid), args, kwargs), here)

    def _emit(self, stage: str, values: Mapping[str, Any]) -> None:
        frame = FRAMES[stage]
        world_dir, written = self.world_dir, self.written
        try:
            path = self._draw(stage, values)
            if not path:
                return
            self.drawn["picture"] = path
        except Exception:
            # Including MemoryError: a machine too tight to draw a thumbnail
            # still has a world to finish.
            return
        try:
            if not self.fields:
                pass
            elif stage == "relief":
                written[stage] = relief_field(
                    world_dir, values["grid"], values["elevation"])
            elif (stage == "biomes" and values.get("grid") is not None
                  and values.get("temperature") is not None):
                written[stage] = biome_field(
                    world_dir, values["grid"], values["biome_id"],
                    values["temperature"], values["precipitation"])
        except Exception:
            # The picture still goes out; the stage is simply not workable.
            pass
        try:
            self.callback({"stage": stage, "file": path,
                           "label": frame["label"], "note": frame["note"],
                           "provisional": True,
                           "index": self.order.index(stage) + 1, "count": len(self.order),
                           "field": written.get(stage), "fields": dict(written)})
        except Exception:
            return


def emitter(world_dir: str,
            callback: Optional[Callable[[Dict[str, Any]], None]],
            fields: bool = True,
            prefix: str = "live",
            background: bool = True,
            draw: Optional[Callable[..., Optional[str]]] = None,
            ) -> Callable[..., None]:
    """Return ``emit(stage, **values)``, or a no-op when nobody is watching.

    The command line passes no callback, so a scripted build pays nothing at
    all. Every failure here is swallowed on purpose: a world must not be lost
    because a preview could not be drawn.

    The pictures are drawn beside the build (``background``, the default),
    on one thread of their own: ``emit`` takes copies of the arrays it is
    handed and returns, so the build never waits on a picture (each costs a
    few tenths of a second). The build settles them (:func:`flush`,
    :func:`settle`) before publication and before anything clears them; the
    pictures are the same as drawn in place, from the same copies.

    Each report carries ``fields``: every packed field written so far in this
    build, by stage. The job keeps only the latest frame, and a browser that
    arrives late (a reload mid-build) must still find the relief under the
    biomes. ``fields=False`` (a rebuild) writes the pictures alone.

    ``prefix`` names the pictures: a rebuild draws ``rebuild-*.png`` so the
    pictures its world was created with stay as they were, and removes its
    own when it ends (:func:`discard_pictures`), however it ends -- a
    rebuild that stops leaves the world exactly as it found it.

    Each report also says it is ``provisional`` and where it falls in the
    run (``index`` of ``count``), so the page can say how far the picture
    has come without knowing the pipeline.

    ``draw(stage, values)`` draws a world that is not on the globe's sheet:
    it writes the stage's picture under the world folder and returns its
    path there (or None for no picture), on the same thread and with the
    same reports and the same silence on failure. A region's or a disc's
    tiled build (world/region_generation.py) and a flat world's plane
    (world/flat_world.py) draw theirs this way; the map stage keeps the
    last picture up, as a globe's does.
    """
    if callback is None:
        def quiet(*_args, **_kwargs) -> None:
            return None
        quiet.flush = quiet.finish = quiet
        quiet.idle = lambda: True
        return quiet
    emit = _Emitter(world_dir, callback, fields, prefix, background, draw)
    if background:
        with _ACTIVE_LOCK:
            earlier = _ACTIVE.pop(_key(world_dir), None)
            _ACTIVE[_key(world_dir)] = emit
        if earlier is not None:
            earlier.finish(cancel=True)
    return emit


def flush(world_dir: str) -> None:
    """Wait for the pictures a build of ``world_dir`` has handed over so far
    (publication begins only once every stage's picture is on disk)."""
    with _ACTIVE_LOCK:
        emit = _ACTIVE.get(_key(world_dir))
    if emit is not None:
        emit.flush()


def settle(world_dir: str, cancel: bool = False) -> None:
    """End the pictures of a build of ``world_dir``: drawn to the last
    (``cancel`` drops those not yet begun), and none after this returns.
    Called as the build ends, however it ends."""
    with _ACTIVE_LOCK:
        emit = _ACTIVE.pop(_key(world_dir), None)
    if emit is not None:
        emit.finish(cancel=cancel)
