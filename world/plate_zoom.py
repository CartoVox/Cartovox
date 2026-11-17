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
  past that the painted ground has nothing finer to show. A world sheet
  on a curved projection has none (the plate is not a grid of cells).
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

_BLOCKS: "OrderedDict[tuple, bytes]" = OrderedDict()
_INPUTS: Dict[str, Any] = {}
#: One closer look is drawn at a time: each is a plate's worth of work.
_DRAWING = threading.Lock()
_GUARD = threading.Lock()


class NoCloserLook(ValueError):
    """The plate has no closer levels (a city plan, a curved world sheet)."""


@dataclasses.dataclass(frozen=True)
class PlateField:
    """A plate's map field: its size in the plate's pixels, the window of
    source cells it shows ``(r0, r1, c0, c1)``, and its deepest level."""

    width: int
    height: int
    window: Tuple[float, float, float, float]
    levels: int

    @property
    def cell_px(self) -> float:
        """Plate pixels a source cell is drawn with."""
        r0, r1, c0, c1 = self.window
        return self.width / max(c1 - c0, 1e-9)

    def as_dict(self) -> Dict[str, Any]:
        return {"width": self.width, "height": self.height, "levels": self.levels,
                "tile": TILE_PX, "min_block": MIN_BLOCK_PX, "max_block": MAX_BLOCK_PX}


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


def _world_stamp(world_dir: str) -> tuple:
    return _stamp(*(os.path.join(world_dir, name) for name in (
        "world_data.npz", "world_summary.json", "atlas_source.json",
        "world_config.json", "presentation.json", "walls.json",
        # The author's atlas-wide lettering choices (world/atlas_label_edits.py)
        # letter the closer looks too; one plate's own placements stay its own.
        "atlas_label_edits.json")))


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
    sheet = find_sheet(os.path.join(world_dir, str(record.get("path") or "")))
    if not sheet:
        raise FileNotFoundError("This plate's sheet is missing; draw the atlas again")
    if str(record.get("kind")) == "world" and _projection(world_dir, record) != "equirectangular":
        raise NoCloserLook("A world sheet on a curved projection has no closer look")
    height, width = _grid_shape(world_dir)
    grid = Grid(width, height, 1.0)
    region = record.get("region")
    r0, r1, c0, c1 = plate_window(grid, tuple(region) if region else None)
    with Image.open(sheet) as image:
        plate_w = int(image.width)
    plate_h = plate_height(plate_w, r1 - r0, c1 - c0)
    cell_px = plate_w / float(c1 - c0)
    return PlateField(plate_w, plate_h, (float(r0), float(r1), float(c0), float(c1)),
                      deepest_level(cell_px, finest_cell_px(world_dir)))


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
    key = (os.path.realpath(world_dir), _world_stamp(world_dir))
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


def draw_atlas_block(world_dir: str, record: Mapping[str, Any], field: PlateField,
                     level: int, x: int, y: int, w: int, h: int):
    """A World atlas plate's block, as a PIL image of ``w`` by ``h``: its
    ground from finer ground where the world has it under the block
    (world/plate_zoom_finer.py ``ground_for``), else from the saved cells."""
    from . import atlas
    from .plate_zoom_finer import ground_for
    from .plates import subject_mask

    inputs = _saved_inputs(world_dir)
    grid = inputs["grid"]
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
    target = f"plate-zoom:{slot}:{level}:{x}:{y}"
    try:
        picture = atlas.render_atlas(
            grid, cfg, inputs["elevation"], inputs["land"], inputs["hydrology"],
            inputs["biome_id"], inputs["canopy"], target,
            civ=inputs["civilization"], fantasy=inputs["fantasy"],
            settle=inputs["settlement"], tec=inputs["tectonics"], names=inputs["names"],
            region=_cells_region(grid, whole), width_px=width_px,
            seed=inputs["cfg"].seed,
            label_mode="none" if str(record.get("label_mode")) == "none" else "full",
            source_grid_limit=False, subject=subjects[slot], furniture=False,
            ground=ground)
    finally:
        atlas.PLATE_AUDITS.pop(target, None)
    # The memory guard may have drawn it narrower than asked: the cells are
    # measured on what came back.
    return _fit(picture, crop_box(cells, whole, picture.size), (w, h))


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
        else:
            picture = draw_atlas_block(world_dir, source["plate"], field, level, x, y, w, h)
        buffer = io.BytesIO()
        picture.convert("RGB").save(buffer, format="WEBP", quality=BLOCK_QUALITY, method=3)
        body = buffer.getvalue()
    with _GUARD:
        _BLOCKS[key] = body
        while len(_BLOCKS) > KEPT_BLOCKS:
            _BLOCKS.popitem(last=False)
    return body
