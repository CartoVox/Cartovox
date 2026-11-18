"""Closer looks at an atlas plate, drawn as the reader zooms in
(web/atlas-plate-zoom.js).

A plate is a picture of a fixed size. Zoomed past the point where its own
pixels show, the Atlas viewer lays a *closer look* over the part on screen:
the same window of the world drawn again at two, four, eight or sixteen
times the plate's scale, from the world's own data, by the renderer that
drew the plate. Its stamps and names are laid out afresh for that scale,
so they stay the size they are on screen and the closer levels show the
forests, foothills, villages and small names the plate had no room for.

* A World atlas plate (world/atlas.py) is drawn again from the saved
  fields (world/deferred_atlas.py ``_saved_atlas_inputs``), its frame,
  key and cartouche left to the plate beneath. Once a level is past the
  saved cells, its ground is drawn from finer ground where the world has
  it (world/plate_zoom_finer.py): a built continent's finest level, a
  built region map, else the World map's sharpened ground, the sources the
  map screen draws as it is zoomed. A world that has none stops where a
  saved cell would be drawn with more than :data:`ATLAS_CELL_PX` pixels:
  past that the painted ground has nothing finer to show.
* A world sheet on a curved projection (Equal Earth, Mollweide, …) is not
  a grid of cells: each of its blocks is drawn from the saved cells (and
  finer ground) under it, then laid onto the sheet's own curve
  (:class:`CurvedBlock`), and its names are set at their places on the
  curve, as the sheet sets its own.
* The plate's own lettering edits (world/atlas_label_edits.py) letter its
  closer looks: its moved, turned, resized and hidden names as well as
  the atlas-wide ones (:func:`look_edits`), and each block keeps where it
  set its names, in the plate's pixels, for the label editor to work on
  while the reader is zoomed in (:func:`block_labels`).
* A region world's plate (world/region_atlas.py) is drawn again by the
  very-large-map renderer over that part of the region's finest frame,
  with the region's own finer cells, symbols and names, without the
  cartouche; it may go as deep as :data:`MAX_LEVEL`.

Levels and blocks
-----------------
Level ``k`` draws the plate's map field ``2**k`` times as wide. A closer
look is a *block* of it: a rectangle of level pixels whose sides are
multiples of :data:`TILE_PX` (or the level's whole side), at most
:data:`MAX_BLOCK_PX`, with its corner on the tile lattice (or against the
level's far edge). Blocks of one level and size are therefore the same
picture whenever they are asked for, which is what lets the browser and
this module keep them. The browser asks for the block about the size of
its view, centred on it.

Nothing here writes into the world: blocks are kept in memory, a few at a
time, by what they are drawn from.
"""

from __future__ import annotations

import dataclasses
import io
import math
import os
import tempfile
import threading
from collections import OrderedDict
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

#: Level pixels along a tile's side: a block's corner and sides keep to it.
TILE_PX = 512
#: The deepest closer level: sixteen times the plate's scale.
MAX_LEVEL = 4
#: The smallest and largest block side, level pixels.
MIN_BLOCK_PX = 1024
MAX_BLOCK_PX = 4096
#: The most pixels a saved world cell is drawn with in a World atlas plate's
#: closer look when the world has no finer ground; past it the painted
#: ground is the same cells magnified (world/plate_zoom_finer.py
#: ``finest_cell_px``).
ATLAS_CELL_PX = 64.0
#: Samples per pixel a World atlas block is drawn with (the plate's own
#: finish is three): its stamps are pasted sharp either way, and a block is
#: drawn while the reader waits. The memory guard may lower it.
BLOCK_SUPERSAMPLE = 2
#: Lossy WebP for a block: it is a view, not a sheet, and comes back fast.
BLOCK_QUALITY = 88
#: Blocks kept in memory.
KEPT_BLOCKS = 24
#: The longest side, in pixels, a curved sheet's block is painted with on
#: the saved cells before it is laid onto the curve.
CURVED_PX = 6144
#: Block pixels between the points a curved block's ground is found at;
#: the rest lie between them (the projections are smooth), and those on
#: the edge of the world are found one by one.
CURVED_STEP = 4
#: The paper round a curved sheet's world (world/presentation.py
#: ``project_band``'s background).
PAPER = (238, 228, 202)

_BLOCKS: "OrderedDict[tuple, tuple]" = OrderedDict()
_INPUTS: Dict[str, Any] = {}
#: One closer look is drawn at a time: each is a plate's worth of work.
_DRAWING = threading.Lock()
_GUARD = threading.Lock()


class NoCloserLook(ValueError):
    """The plate has no closer levels (a city plan, a sheet not in the atlas)."""


@dataclasses.dataclass(frozen=True)
class PlateField:
    """A plate's map field: its size in the plate's pixels, the window of
    source cells it shows ``(r0, r1, c0, c1)``, and its deepest level. A
    world sheet on a curved ``projection`` lays that window on its curve;
    ``grid`` is then the saved grid's rows and columns."""

    width: int
    height: int
    window: Tuple[float, float, float, float]
    levels: int
    projection: str = "equirectangular"
    grid: Tuple[int, int] = (0, 0)

    @property
    def curved(self) -> bool:
        return self.projection != "equirectangular"

    @property
    def cell_px(self) -> float:
        """Plate pixels a source cell is drawn with."""
        r0, r1, c0, c1 = self.window
        return self.width / max(c1 - c0, 1e-9)

    def as_dict(self) -> Dict[str, Any]:
        return {"width": self.width, "height": self.height, "levels": self.levels,
                "tile": TILE_PX, "min_block": MIN_BLOCK_PX, "max_block": MAX_BLOCK_PX,
                "projection": self.projection}


# ---------------------------------------------------------------------------
# Levels and blocks: pure arithmetic, shared with web/atlas-plate-zoom.js
# ---------------------------------------------------------------------------

def deepest_level(cell_px: float, finest_cell_px: Optional[float]) -> int:
    """How many closer levels a plate drawn with ``cell_px`` pixels a cell
    has: each doubles it, while it stays within ``finest_cell_px`` (None:
    no limit but :data:`MAX_LEVEL`). Every plate has at least one, which
    lays its stamps and names out again at the reader's screen."""
    if finest_cell_px is None:
        return MAX_LEVEL
    level = 1
    while level < MAX_LEVEL and cell_px * 2 ** (level + 1) <= finest_cell_px * 1.0001:
        level += 1
    return level


def level_size(field: PlateField, level: int) -> Tuple[int, int]:
    """The plate's map field at ``level``, pixels across and down."""
    scale = 2 ** int(level)
    return int(round(field.width * scale)), int(round(field.height * scale))


def block_size(field: PlateField, level: int, want_w: float, want_h: float) -> Tuple[int, int]:
    """The block for a view ``want_w`` by ``want_h`` level pixels: each side
    rounded up to whole tiles, at least :data:`MIN_BLOCK_PX`, at most
    :data:`MAX_BLOCK_PX` and never more than the level's own side."""
    width, height = level_size(field, level)

    def side(want: float, limit: int) -> int:
        tiles = math.ceil(max(float(want), MIN_BLOCK_PX) / TILE_PX - 1e-9)
        return int(min(tiles * TILE_PX, MAX_BLOCK_PX, limit))

    return side(want_w, width), side(want_h, height)


def block_origin(field: PlateField, level: int, size: Tuple[int, int],
                 centre_x: float, centre_y: float) -> Tuple[int, int]:
    """The corner of the block of ``size`` nearest to centred on the level
    pixel (``centre_x``, ``centre_y``): on the tile lattice, inside the
    level."""
    width, height = level_size(field, level)

    def axis(centre: float, side: int, limit: int) -> int:
        corner = math.floor((float(centre) - side / 2.0) / TILE_PX + 0.5) * TILE_PX
        return int(min(max(corner, 0), max(0, limit - side)))

    return axis(centre_x, size[0], width), axis(centre_y, size[1], height)


def check_block(field: PlateField, level: int, x: int, y: int, w: int, h: int) -> None:
    """Raise ValueError unless (``x``, ``y``, ``w``, ``h``) is a block of
    ``level`` that :func:`block_size` and :func:`block_origin` could give."""
    if not 1 <= int(level) <= field.levels:
        raise ValueError(f"This plate's closer levels are 1 to {field.levels}")
    width, height = level_size(field, level)
    for corner, side, limit in ((x, w, width), (y, h, height)):
        whole = side == min(limit, MAX_BLOCK_PX)
        if not (whole or (side % TILE_PX == 0 and MIN_BLOCK_PX <= side <= MAX_BLOCK_PX)):
            raise ValueError("A block's side is whole tiles")
        if side > limit or corner < 0 or corner + side > limit:
            raise ValueError("A block lies inside its level")
        if corner % TILE_PX and corner != limit - side:
            raise ValueError("A block's corner is on the tile lattice")


def block_cells(field: PlateField, level: int, x: int, y: int, w: int, h: int
                ) -> Tuple[float, float, float, float]:
    """The source cells a block shows, ``(r0, r1, c0, c1)``, fractional."""
    width, height = level_size(field, level)
    r0, r1, c0, c1 = field.window
    across = (c1 - c0) / float(width)
    down = (r1 - r0) / float(height)
    return (r0 + y * down, r0 + (y + h) * down, c0 + x * across, c0 + (x + w) * across)


def enclosing(cells: Tuple[float, float, float, float], rows: int,
              columns: Optional[int] = None) -> Tuple[int, int, int, int]:
    """The whole cells round a fractional window, at least two each way,
    within ``rows``; within ``columns`` too unless the world runs on round
    (``columns`` None), when they may count past its last column."""
    r0, r1, c0, c1 = cells
    top, bottom = int(math.floor(r0 + 1e-9)), int(math.ceil(r1 - 1e-9))
    left, right = int(math.floor(c0 + 1e-9)), int(math.ceil(c1 - 1e-9))
    if bottom - top < 2:
        bottom = top + 2
    if right - left < 2:
        right = left + 2
    top, bottom = max(0, min(top, rows - 2)), min(rows, max(bottom, 2))
    if columns is not None:
        left, right = max(0, min(left, columns - 2)), min(columns, max(right, 2))
    return top, bottom, left, right


def crop_box(cells: Tuple[float, float, float, float], whole: Tuple[int, int, int, int],
             picture: Tuple[int, int]) -> Tuple[float, float, float, float]:
    """Where a block's ``cells`` lie on a ``picture`` (width, height) of the
    ``whole`` cells: (left, top, right, bottom), inside it. Each axis is
    measured on its own: a renderer rounds the two sides separately."""
    r0, r1, c0, c1 = cells
    top, bottom, left, right = whole
    across = picture[0] / float(right - left)
    down = picture[1] / float(bottom - top)
    clamp = lambda value, limit: min(max(value, 0.0), float(limit))
    return (clamp((c0 - left) * across, picture[0]), clamp((r0 - top) * down, picture[1]),
            clamp((c1 - left) * across, picture[0]), clamp((r1 - top) * down, picture[1]))


# ---------------------------------------------------------------------------
# Which plate
# ---------------------------------------------------------------------------

def _stamp(*paths: str) -> tuple:
    out = []
    for path in paths:
        try:
            out.append(os.stat(path).st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


#: What the renderer's inputs are read from.
_INPUT_FILES = ("world_data.npz", "world_summary.json", "atlas_source.json",
                "world_config.json", "presentation.json", "walls.json")


def _inputs_stamp(world_dir: str) -> tuple:
    return _stamp(*(os.path.join(world_dir, name) for name in _INPUT_FILES))


def _world_stamp(world_dir: str) -> tuple:
    # The author's lettering edits (world/atlas_label_edits.py) letter the
    # closer looks too, and the layers a plate shows (world/atlas_plate_edits.py)
    # are the closer looks' own, so an edit draws them again; it does not
    # read the world's fields again.
    return _stamp(*(os.path.join(world_dir, name)
                    for name in _INPUT_FILES + ("atlas_label_edits.json", "atlas_plate_edits.json")))


def atlas_record(world_dir: str, path: str) -> Dict[str, Any]:
    """The World atlas plate whose sheet is ``path`` (``plates/<file>``,
    either suffix), from the world's summary."""
    from .manifest import read_json
    from .sheet_files import sheet_stem
    wanted = os.path.basename(sheet_stem(str(path or "")))
    if not wanted or str(path).replace("\\", "/").split("/")[0] != "plates":
        raise NoCloserLook("Only an atlas plate has closer looks")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    for row in summary.get("atlas_plates") or []:
        stored = os.path.basename(sheet_stem(str(row.get("path") or row.get("file") or "")))
        if stored == wanted:
            return dict(row)
    raise NoCloserLook("This sheet is not one of the world's atlas plates")


def _grid_shape(world_dir: str) -> Tuple[int, int]:
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
        return tuple(int(v) for v in saved["land"].shape)


def _projection(world_dir: str, record: Mapping[str, Any]) -> str:
    from .presentation import load_presentation, normalise_projection
    from .grid_for import is_flat
    if is_flat(world_dir):
        # A flat world's sheet is drawn flat, its world sheet too
        # (world/atlas.py ``render_atlas``): its closer looks are its cells.
        return "equirectangular"
    return normalise_projection(record.get("projection")
                                or load_presentation(world_dir)["projection"])


def atlas_field(world_dir: str, record: Mapping[str, Any]) -> PlateField:
    """A World atlas plate's map field and levels."""
    from PIL import Image

    from .atlas import plate_window
    from .plate_memory import plate_height
    from .plate_zoom_finer import finest_cell_px
    from .sheet_files import find_sheet
    from .sphere import Grid
    if record.get("rotation"):
        # Turned in its frame (world/atlas_plate_edits.py): its pixels are
        # not the window's rows and columns.
        raise NoCloserLook("A plate turned in its frame has no closer looks")
    sheet = find_sheet(os.path.join(world_dir, str(record.get("path") or "")))
    if not sheet:
        raise FileNotFoundError("This plate's sheet is missing; draw the atlas again")
    # Only a world sheet is drawn on the presentation's projection
    # (world/atlas.py ``render_atlas``, world mode).
    projection = (_projection(world_dir, record) if str(record.get("kind")) == "world"
                  else "equirectangular")
    height, width = _grid_shape(world_dir)
    grid = Grid(width, height, 1.0)
    region = record.get("region")
    r0, r1, c0, c1 = plate_window(grid, tuple(region) if region else None)
    with Image.open(sheet) as image:
        plate_w = int(image.width)
    plate_h = plate_height(plate_w, r1 - r0, c1 - c0)
    cell_px = plate_w / float(c1 - c0)
    return PlateField(plate_w, plate_h, (float(r0), float(r1), float(c0), float(c1)),
                      deepest_level(cell_px, finest_cell_px(world_dir)),
                      projection, (int(height), int(width)))


def region_plate(world_dir: str, rid: str, level: str, plate_id: str):
    """A region's atlas plate row (world/region_atlas.py ``series``) and its
    peoples record."""
    from . import region_atlas
    from . import region_peoples as rp
    record = rp.read(world_dir, rid, level)
    name = region_atlas.region_name(world_dir, rid)
    plate = next((row for row in region_atlas.series(record, name)
                  if row["id"] == str(plate_id)), None)
    if plate is None:
        raise region_atlas.PlateNotFound(f"This region's atlas has no plate {plate_id}")
    return plate, record


def region_field(plate: Mapping[str, Any]) -> PlateField:
    """A region plate's map field: the whole picture, drawn PLATE_PX on its
    long side over its window of the finest frame."""
    from .region_atlas import PLATE_PX
    r0, r1, c0, c1 = (int(v) for v in plate["window"])
    rows, cols = r1 - r0, c1 - c0
    scale = PLATE_PX / float(max(rows, cols))
    return PlateField(max(1, int(round(cols * scale))), max(1, int(round(rows * scale))),
                      (float(r0), float(r1), float(c0), float(c1)), MAX_LEVEL)


def describe(world_dir: str, query: Mapping[str, Any]) -> Dict[str, Any]:
    """A plate's field and levels for the viewer, and the source it names."""
    source = plate_source(world_dir, query)
    return {**source["field"].as_dict(), "kind": source["kind"], "revision": source["revision"]}


def plate_source(world_dir: str, query: Mapping[str, Any]) -> Dict[str, Any]:
    """What a closer look is drawn from: ``path`` names a World atlas
    plate; ``region``, ``level`` and ``id`` a region world's plate."""
    if query.get("region"):
        rid, level = str(query["region"]), str(query.get("level") or "standard")
        plate, record = region_plate(world_dir, rid, level, str(query.get("id") or ""))
        from . import region_atlas
        from .ui_text import language
        code = language(str(query.get("lang") or "en"))
        return {"kind": "region", "field": region_field(plate), "plate": plate,
                "record": record, "rid": rid, "level": level, "code": code,
                "revision": region_atlas._key(world_dir, rid, level, record, plate, code)}
    from .plate_zoom_finer import revision as finer_revision
    record = atlas_record(world_dir, str(query.get("path") or ""))
    field = atlas_field(world_dir, record)
    # A continent or region map built again redraws the looks drawn from it.
    finer = "".join(str(stamp) for *_name, stamp in finer_revision(world_dir))
    revision = "-".join(str(v) for v in _world_stamp(world_dir) + _stamp(
        os.path.join(world_dir, str(record.get("path") or ""))) + ((finer,) if finer else ()))
    return {"kind": "atlas", "field": field, "plate": record, "revision": revision}


# ---------------------------------------------------------------------------
# Drawing a block
# ---------------------------------------------------------------------------

def _saved_inputs(world_dir: str) -> Dict[str, Any]:
    """The renderer's inputs, read once while the world stays as it is."""
    from .deferred_atlas import _saved_atlas_inputs
    key = (os.path.realpath(world_dir), _inputs_stamp(world_dir))
    with _GUARD:
        if _INPUTS.get("key") == key:
            return _INPUTS["inputs"]
    inputs = _saved_atlas_inputs(world_dir)
    inputs["subjects"] = {}
    with _GUARD:
        _INPUTS.clear()
        _INPUTS.update(key=key, inputs=inputs)
    return inputs


def _cells_region(grid, whole: Tuple[int, int, int, int]) -> Tuple[float, float, float, float]:
    """``(lat_min, lat_max, lon_min, lon_max)`` that world/atlas.py
    ``plate_window`` turns back into exactly the cells ``whole``: each edge
    a quarter cell inside its row or column, so rounding cannot move it."""
    top, bottom, left, right = whole
    lat = lambda row: 90.0 - (row + 0.25) * 180.0 / grid.h
    lon = lambda col: (col + 0.25) * 360.0 / grid.w - 180.0
    return lat(bottom), lat(top), lon(left), lon(right)


def _fit(picture, box: Tuple[float, float, float, float], size: Tuple[int, int]):
    """``box`` of ``picture``, as exactly ``size`` pixels."""
    from PIL import Image
    left, top, right, bottom = box
    return picture.resize(size, Image.LANCZOS, box=(left, top, right, bottom))


class CurvedSheet:
    """A curved world sheet's map field: where its plate pixels lie on the
    saved cells, and back, as world/atlas.py ``projected_sheet`` lays the
    world on it. Positions are continuous: plate pixel ``x`` spans ``x`` to
    ``x + 1``, saved cell ``r`` rows ``r`` to ``r + 1``."""

    def __init__(self, field: PlateField):
        from .atlas import projected_sheet
        self.field = field
        self.rows, self.cols = (int(v) for v in field.grid)
        r0, r1, _c0, _c1 = field.window
        self.top, self.bottom = float(r0), float(r1)
        self.to_sheet, self.from_sheet = projected_sheet(
            field.projection, field.width, field.height,
            90.0 - r1 * 180.0 / self.rows, 90.0 - r0 * 180.0 / self.rows)

    def ground_at(self, x, y):
        """The saved-cell positions ``(row, col)`` of plate pixels (``x``,
        ``y``), and whether each shows the sheet's world."""
        from .presentation import inverse_fraction
        x, y = np.broadcast_arrays(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
        fx, fy = self.from_sheet(x, y)
        lon, lat, valid = np.broadcast_arrays(*inverse_fraction(self.field.projection, fx, fy))
        row = (90.0 - np.asarray(lat, dtype=float)) * self.rows / 180.0
        col = (np.asarray(lon, dtype=float) + 180.0) * self.cols / 360.0
        valid = (np.asarray(valid, dtype=bool) & np.isfinite(row) & np.isfinite(col)
                 & (row >= self.top) & (row <= self.bottom))
        return row, col, valid

    def plate_at(self, row, col):
        """Plate pixels of saved-cell positions ``(row, col)``."""
        from .presentation import forward_fraction
        lat = 90.0 - np.asarray(row, dtype=float) * 180.0 / self.rows
        lon = np.asarray(col, dtype=float) * 360.0 / self.cols - 180.0
        return self.to_sheet(*forward_fraction(self.field.projection, lon, lat))

    def at(self, x: float, y: float) -> Optional[Tuple[float, float]]:
        """The latitude and longitude a plate pixel shows, or None off the world."""
        row, col, valid = self.ground_at(x, y)
        if not bool(valid):
            return None
        return (90.0 - float(row) * 180.0 / self.rows,
                ((float(col) * 360.0 / self.cols) % 360.0) - 180.0)


def _sample_rgb(picture: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """``picture`` (h, w, 3, uint8) between its pixel centres at ``u``,
    ``v`` (pixel indices, edges held), as uint8."""
    height, width = picture.shape[:2]
    u = np.clip(u, 0.0, width - 1.0)
    v = np.clip(v, 0.0, height - 1.0)
    x0 = np.minimum(np.floor(u).astype(np.int64), max(width - 2, 0))
    y0 = np.minimum(np.floor(v).astype(np.int64), max(height - 2, 0))
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    fx = (u - x0).astype(np.float32)[..., None]
    fy = (v - y0).astype(np.float32)[..., None]
    upper = picture[y0, x0] * (1.0 - fx) + picture[y0, x1] * fx
    lower = picture[y1, x0] * (1.0 - fx) + picture[y1, x1] * fx
    return np.clip(upper * (1.0 - fy) + lower * fy + 0.5, 0, 255).astype(np.uint8)


def _between(field: np.ndarray, gx: np.ndarray, gy: np.ndarray) -> np.ndarray:
    """A small ``field`` at fractional indices, between its points."""
    from .continent_projections import _bilinear
    return _bilinear(np.asarray(field, dtype=np.float32)[..., None], gx, gy)[..., 0]


class CurvedBlock:
    """A block of a curved world sheet's closer level: the saved cells it
    shows (:meth:`plan`), and the hand-over world/atlas.py ``render_atlas``
    takes as ``warp`` -- the block painted on those cells laid onto the
    curve (:meth:`image`) and where a cell lies on it (:meth:`label_frame`)."""

    def __init__(self, sheet: CurvedSheet, level: int, x: int, y: int, w: int, h: int):
        self.sheet = sheet
        self.scale = float(2 ** int(level))
        self.x, self.y, self.w, self.h = int(x), int(y), int(w), int(h)
        self.whole: Optional[Tuple[int, int, int, int]] = None

    def ground_at(self, bx, by):
        """Saved-cell positions of block pixels (continuous), and whether
        each shows the world."""
        return self.sheet.ground_at((self.x + np.asarray(bx, dtype=float)) / self.scale,
                                    (self.y + np.asarray(by, dtype=float)) / self.scale)

    def block_at(self, row, col):
        """Block pixels of saved-cell positions."""
        px, py = self.sheet.plate_at(row, col)
        return (np.asarray(px) * self.scale - self.x, np.asarray(py) * self.scale - self.y)

    def plan(self) -> Optional[Tuple[Tuple[int, int, int, int], float]]:
        """The whole saved cells under the block and the pixels a cell is
        painted with so the curve loses nothing of it (no fewer than the
        block's own pixels across a cell, whichever way it is turned);
        None where the block shows no world. Within :data:`CURVED_PX`."""
        step = 16.0
        bx = np.append(np.arange(0.0, self.w, step), float(self.w))
        by = np.append(np.arange(0.0, self.h, step), float(self.h))
        row, col, valid = self.ground_at(bx[None, :], by[:, None])
        if not valid.any():
            return None
        rows, cols = self.sheet.rows, self.sheet.cols
        r0, r1, _c0, _c1 = (int(v) for v in self.sheet.field.window)
        cells = (float(row[valid].min()) - 1.0, float(row[valid].max()) + 1.0,
                 max(0.0, float(col[valid].min()) - 1.0), min(float(cols), float(col[valid].max()) + 1.0))
        top, bottom, left, right = enclosing(cells, rows, cols)
        top, bottom = max(top, r0), min(bottom, r1)
        if bottom - top < 2:
            top = max(r0, bottom - 2)
            bottom = top + 2
        whole = (top, bottom, left, right)
        # Cells a block pixel crosses each way, from neighbouring points.
        both = valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, :-1]
        across = np.hypot(np.diff(row, axis=1)[:-1], np.diff(col, axis=1)[:-1]) / np.diff(bx)[None, :]
        down = np.hypot(np.diff(row, axis=0)[:, :-1], np.diff(col, axis=0)[:, :-1]) / np.diff(by)[:, None]
        least = np.minimum(across, down)[both]
        least = least[np.isfinite(least) & (least > 0)]
        cell_px = float(np.percentile(1.0 / least, 90)) if least.size else self.scale
        cell_px = max(1.0, cell_px)
        long_side = max(bottom - top, right - left) * cell_px
        if long_side > CURVED_PX:
            cell_px *= CURVED_PX / long_side
        return whole, cell_px

    def _source(self, row, col, picture_size):
        top, bottom, left, right = self.whole
        width, height = picture_size
        return ((col - left) * width / float(right - left) - 0.5,
                (row - top) * height / float(bottom - top) - 0.5)

    def image(self, picture):
        """The block: ``picture`` (the saved cells :attr:`whole`, painted)
        laid onto the curve, paper where the block shows no world."""
        from PIL import Image
        source = np.asarray(picture.convert("RGB"))
        gx = np.arange(0.0, self.w, CURVED_STEP) + 0.5
        gy = np.arange(0.0, self.h, CURVED_STEP) + 0.5
        if gx[-1] < self.w - 0.5:
            gx = np.append(gx, self.w - 0.5)
        if gy[-1] < self.h - 0.5:
            gy = np.append(gy, self.h - 0.5)
        row, col, valid = self.ground_at(gx[None, :], gy[:, None])
        row, col = np.nan_to_num(row), np.nan_to_num(col)
        held = valid.astype(np.float32)
        ix = np.interp(np.arange(self.w) + 0.5, gx, np.arange(gx.size))
        out = np.empty((self.h, self.w, 3), dtype=np.uint8)
        for y0 in range(0, self.h, 256):
            y1 = min(self.h, y0 + 256)
            iy = np.interp(np.arange(y0, y1) + 0.5, gy, np.arange(gy.size))
            fx, fy = np.meshgrid(ix, iy)
            rows, cols = _between(row, fx, fy), _between(col, fx, fy)
            share = _between(held, fx, fy)
            on = share > 0.5
            # On the world's edge the points between disagree: found one by one.
            edge = (share > 0.0) & (share < 1.0)
            if edge.any():
                ey, ex = np.nonzero(edge)
                er, ec, ev = self.ground_at(ex + 0.5, ey + y0 + 0.5)
                rows[ey, ex], cols[ey, ex] = np.nan_to_num(er), np.nan_to_num(ec)
                on[ey, ex] = ev
            u, v = self._source(rows, cols, picture.size)
            band = _sample_rgb(source, u, v)
            band[~on] = PAPER
            out[y0:y1] = band
        return Image.fromarray(out, "RGB")

    def label_frame(self, r0: int, r1: int, c0: int, c1: int):
        """Where a cell (row, col, as world/atlas.py letters them) lies on
        the block, and which cell each point of a lattice over the block
        shows, as ``_projected_label_frame`` gives a curved world sheet."""
        def xy(row, col):
            x, y = self.block_at(np.asarray(row, dtype=float) + 0.5,
                                 np.asarray(col, dtype=float) + 0.5)
            return float(x), float(y)

        mw = min(self.w, max(720, c1 - c0))
        mh = max(1, int(math.ceil(self.h * mw / float(self.w))))
        ppc = self.w / float(mw)
        yy, xx = np.mgrid[:mh, :mw]
        row, col, valid = self.ground_at((xx + 0.5) * ppc, (yy + 0.5) * ppc)
        rows = np.floor(np.nan_to_num(row)).astype(int) - r0
        cols = np.floor(np.nan_to_num(col)).astype(int) - c0
        valid = valid & (rows >= 0) & (rows < r1 - r0) & (cols >= 0) & (cols < c1 - c0)
        return xy, (np.clip(rows, 0, r1 - r0 - 1), np.clip(cols, 0, c1 - c0 - 1), valid), ppc


def look_edits(world_dir: str, record: Mapping[str, Any], field: PlateField):
    """The plate's lettering edits (world/atlas_label_edits.py) as its
    closer looks set them: the atlas-wide categories and the plate's own
    names, a moved name kept where it stands on the ground -- on a curved
    sheet, the share of the plate it was put at as the latitude and
    longitude that share shows."""
    from .atlas_label_edits import PlateEdits, load, plate_stem
    doc = load(world_dir)
    stem = plate_stem(record.get("path") or record.get("file"))
    labels = dict(doc["plates"].get(stem, {}).get("labels", {}))
    if field.curved:
        sheet = CurvedSheet(field)
        for ref, edit in list(labels.items()):
            if not edit.get("xy"):
                continue
            where = sheet.at(edit["xy"][0] * field.width, edit["xy"][1] * field.height)
            moved = {name: value for name, value in edit.items() if name != "xy"}
            if where is not None:
                moved["at"] = [where[0], where[1]]
            labels[ref] = moved
    return PlateEdits({"categories": doc["categories"],
                       "plates": {stem: {"labels": labels}} if labels else {}}, stem)


def layers_look(world_dir: str, record: Mapping[str, Any]):
    """The layers the plate shows, for its closer looks; its stamp edits are
    the plate's own, not a closer look's, which stamps its ground afresh."""
    from .atlas_plate_edits import PlateLook
    look = PlateLook.for_plate(world_dir, record.get("source_file") or record.get("file") or "")
    layers = look.row.get("layers")
    return PlateLook({"plates": {look.stem: {"layers": layers}}} if layers else {}, look.stem)


def look_labels(audit: Optional[Mapping[str, Any]], to_plate, block_box) -> Dict[str, Any]:
    """What a closer look set, hid and found no room for (world/atlas.py
    ``_draw_labels``'s audit), each name's box and point turned into the
    plate's pixels by ``to_plate(x, y)``: the names set on the block
    (``block_box``, left, top, right, bottom in plate pixels) for the label
    editor."""
    audit = audit or {}
    left, top, right, bottom = block_box

    def point(at):
        if not at:
            return None
        x, y = to_plate(float(at[0]), float(at[1]))
        return [round(float(x), 2), round(float(y), 2)]

    labels = []
    for row in audit.get("labels") or []:
        box = row.get("box")
        if not box:
            continue
        x0, y0 = to_plate(float(box[0]), float(box[1]))
        x1, y1 = to_plate(float(box[2]), float(box[3]))
        if x1 <= left or x0 >= right or y1 <= top or y0 >= bottom:
            continue
        labels.append({**row, "box": [round(float(v), 2) for v in (x0, y0, x1, y1)]})
    return {"labels": labels,
            "hidden_labels": [{**row, "at": point(row.get("at"))}
                              for row in audit.get("hidden_labels") or []],
            "unplaced_labels": [{**row, "at": point(row.get("at"))}
                                for row in audit.get("unplaced_labels") or []]}


def _render_block(world_dir: str, record: Mapping[str, Any], field: PlateField,
                  inputs: Mapping[str, Any], whole: Tuple[int, int, int, int],
                  cell_px: float, target: str, warp=None):
    """The renderer's picture of the saved cells ``whole`` at ``cell_px``
    pixels a cell, its ground finer where the world has finer ground, and
    its label audit."""
    from . import atlas
    from .plate_zoom_finer import ground_for
    from .plates import subject_mask

    grid = inputs["grid"]
    width_px = max(64, int(round((whole[3] - whole[2]) * cell_px)))
    slot = str(record.get("path") or record.get("file"))
    subjects = inputs["subjects"]
    if slot not in subjects:
        subjects[slot] = subject_mask(record, grid, inputs["land"], inputs["settlement"],
                                      world_dir)
    cfg = dataclasses.replace(inputs["cfg"], atlas_supersample=BLOCK_SUPERSAMPLE,
                              atlas_margin=False)
    ground = ground_for(world_dir, inputs, whole, cell_px,
                        float(grid.dlat_km) / max(cell_px, 1e-9))
    labelled = str(record.get("label_mode")) != "none"
    try:
        picture = atlas.render_atlas(
            grid, cfg, inputs["elevation"], inputs["land"], inputs["hydrology"],
            inputs["biome_id"], inputs["canopy"], target,
            civ=inputs["civilization"], fantasy=inputs["fantasy"],
            settle=inputs["settlement"], tec=inputs["tectonics"], names=inputs["names"],
            region=_cells_region(grid, whole), width_px=width_px,
            seed=inputs["cfg"].seed, label_mode="full" if labelled else "none",
            source_grid_limit=False, subject=subjects[slot], furniture=False,
            # A block is drawn flat on its cells; a curved sheet's is laid
            # onto its curve by ``warp``, never by the world sheet's own pass.
            projection="equirectangular",
            label_edits=look_edits(world_dir, record, field) if labelled else None,
            plate_edits=layers_look(world_dir, record),
            ground=ground, warp=warp)
    finally:
        audit = atlas.PLATE_AUDITS.pop(target, None)
    return picture, audit


def draw_atlas_block(world_dir: str, record: Mapping[str, Any], field: PlateField,
                     level: int, x: int, y: int, w: int, h: int):
    """A World atlas plate's block, as a PIL image of ``w`` by ``h``, and
    where it set its names (:func:`look_labels`): its ground from finer
    ground where the world has it under the block (world/plate_zoom_finer.py
    ``ground_for``), else from the saved cells; laid onto the curve of a
    curved world sheet (:class:`CurvedBlock`)."""
    from PIL import Image

    inputs = _saved_inputs(world_dir)
    grid = inputs["grid"]
    slot = str(record.get("path") or record.get("file"))
    target = f"plate-zoom:{slot}:{level}:{x}:{y}"
    scale = float(2 ** int(level))
    block_box = (x / scale, y / scale, (x + w) / scale, (y + h) / scale)
    if field.curved:
        look = CurvedBlock(CurvedSheet(field), level, x, y, w, h)
        planned = look.plan()
        if planned is None:
            return Image.new("RGB", (w, h), PAPER), look_labels(None, None, block_box)
        look.whole, cell_px = planned
        picture, audit = _render_block(world_dir, record, field, inputs, look.whole,
                                       cell_px, target, warp=look)
        return picture, look_labels(audit, lambda px, py: ((x + px) / scale, (y + py) / scale),
                                    block_box)
    cells = block_cells(field, level, x, y, w, h)
    # A plate across the date line counts its columns on past the grid's
    # last; its block's whole cells may then start round the far side.
    whole = enclosing(cells, grid.h, None)
    if whole[2] >= grid.w:
        shift = grid.w * (whole[2] // grid.w)
        whole = (whole[0], whole[1], whole[2] - shift, whole[3] - shift)
        cells = (cells[0], cells[1], cells[2] - shift, cells[3] - shift)
    if whole[3] - whole[2] > grid.w:
        whole = (whole[0], whole[1], whole[2], whole[2] + grid.w)
    level_w, _level_h = level_size(field, level)
    cell_px = level_w / float(field.window[3] - field.window[2])
    picture, audit = _render_block(world_dir, record, field, inputs, whole, cell_px, target)
    # The memory guard may have drawn it narrower than asked: the cells are
    # measured on what came back.
    box = crop_box(cells, whole, picture.size)
    across, down = w / max(box[2] - box[0], 1e-9), h / max(box[3] - box[1], 1e-9)
    return _fit(picture, box, (w, h)), look_labels(
        audit, lambda px, py: ((x + (px - box[0]) * across) / scale,
                               (y + (py - box[1]) * down) / scale), block_box)


def _region_text_scale(ratio: float) -> float:
    """Names on a region block at their size on the reader's screen: the
    lettering scale nearest the screen's device pixel ratio."""
    from .large_maps import TEXT_SCALES
    ratio = min(max(float(ratio or 1.0), 1.0), 3.0)
    return min(TEXT_SCALES, key=lambda scale: abs(scale - ratio))


def draw_region_block(world_dir: str, source: Mapping[str, Any], level: int,
                      x: int, y: int, w: int, h: int, ratio: float = 1.0):
    """A region world's plate's block, drawn by the very-large-map renderer
    over that part of the region's finest frame, without its cartouche."""
    from PIL import Image

    from . import large_maps as lm
    from . import region_atlas
    from .ui_text import say

    plate, field = source["plate"], source["field"]
    rid, level_name = source["rid"], source["level"]
    probe = region_atlas.RegionWindow(world_dir, rid, level_name, plate["window"])
    base = probe.finest.frame
    cells = block_cells(field, level, x, y, w, h)
    whole = enclosing(cells, base.h, base.w)
    subject = region_atlas.RegionWindow(world_dir, rid, level_name, whole, name=plate["title"])
    level_w, _level_h = level_size(field, level)
    cell_px = level_w / float(field.window[3] - field.window[2])
    rows, cols = whole[1] - whole[0], whole[3] - whole[2]
    long_px = int(min(max(round(max(rows, cols) * cell_px), lm.MIN_LONG_PX), lm.MAX_LONG_PX))
    layers = [name for name in lm.DEFAULT_LAYERS if name != "furniture"]
    request = lm.clean_request({"subject": {"kind": "region", "id": rid, "level": level_name},
                                "size": long_px, "format": "png", "layers": layers,
                                "view": region_atlas._view(subject), "title": plate["title"],
                                "text_scale": _region_text_scale(ratio)})
    request["subtitle"] = say(plate["subtitle"], source["code"])
    request["language"] = source["code"]
    decorate = (region_atlas._outline_layer(source["record"], plate["feature"], subject)
                if plate["kind"] == "division" else None)
    with tempfile.TemporaryDirectory(prefix="cartovox-plate-zoom-") as folder:
        target = os.path.join(folder, "block.png")
        lm.export(world_dir, request, target, subject=subject, decorate=decorate)
        with Image.open(target) as image:
            picture = image.convert("RGB")
    return _fit(picture, crop_box(cells, whole, picture.size), (w, h))


def block_bytes(world_dir: str, query: Mapping[str, Any]) -> bytes:
    """One block as WebP: its closer level ``zoom``, its corner ``x``, ``y``
    and size ``w``, ``h`` in level pixels, and the screen's ``ratio``
    (device pixels per CSS pixel), of the plate :func:`plate_source` names."""
    return _block(world_dir, query)[0]


def block_labels(world_dir: str, query: Mapping[str, Any]) -> Dict[str, Any]:
    """Where the block :func:`block_bytes` draws for ``query`` set its names,
    in the plate's pixels (:func:`look_labels`), with its level and place:
    what the label editor offers while the reader is zoomed in. A region
    world's plate offers none."""
    labels = _block(world_dir, query)[1]
    return {**labels, "zoom": int(query.get("zoom")),
            **{name: int(query.get(name)) for name in ("x", "y", "w", "h")}}


def _block(world_dir: str, query: Mapping[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
    source = plate_source(world_dir, query)
    field = source["field"]
    try:
        level, x, y, w, h = (int(query.get(name)) for name in ("zoom", "x", "y", "w", "h"))
    except (TypeError, ValueError):
        raise ValueError("Say which block: zoom, x, y, w and h") from None
    check_block(field, level, x, y, w, h)
    ratio = float(query.get("ratio") or 1.0)
    text = _region_text_scale(ratio) if source["kind"] == "region" else 0
    key = (os.path.realpath(world_dir), source["kind"], str(query.get("path") or query.get("id")),
           source["revision"], level, x, y, w, h, text)
    with _GUARD:
        if key in _BLOCKS:
            _BLOCKS.move_to_end(key)
            return _BLOCKS[key]
    with _DRAWING:
        with _GUARD:
            if key in _BLOCKS:
                return _BLOCKS[key]
        if source["kind"] == "region":
            picture = draw_region_block(world_dir, source, level, x, y, w, h, ratio)
            labels = look_labels(None, None, (0.0, 0.0, 0.0, 0.0))
        else:
            picture, labels = draw_atlas_block(world_dir, source["plate"], field,
                                               level, x, y, w, h)
        buffer = io.BytesIO()
        picture.convert("RGB").save(buffer, format="WEBP", quality=BLOCK_QUALITY, method=3)
        kept = (buffer.getvalue(), labels)
    with _GUARD:
        _BLOCKS[key] = kept
        while len(_BLOCKS) > KEPT_BLOCKS:
            _BLOCKS.popitem(last=False)
    return kept
