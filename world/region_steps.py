"""A region's finer steps: one tile refined from the step above it
(docs/region-worlds.md, phase R1).

The first step of a region reads the world, as a continent's tiles do
(world/continent_generation.py ``run_tile``). Every later step reads the
step above it instead, on the same plane: its parent blocks are the step
above's own cells, so a block's mean is that cell's value exactly.

* :class:`LevelCrop` gives the step above to the continent tiles' engine in
  the shape the world is given (``continent_tiles.WorldCrop``): the same
  fields, read at the same points, so the child-map terrain
  (world/continent_terrain.py) and the climate on fine ground
  (world/continent_climate.py) run unchanged on it, and keep their means
  per parent cell where they kept them per world cell.
* **What stays the world's.** Winds, the coast's character (wear, tidal
  range, fjords, deposits), built islands, lakes and salt pans, and the
  ground's permeability are the world's, read at each parent cell.
* **Water.** The step above's water is the boundary of every finer tile,
  as the world's is a continent tile's (:func:`level_boundary`): its rivers
  are laid in as corridors, its water leaves the window where its flow
  leaves it, and water entering the window brings its catchment. The step
  above is read :data:`WATER_MARGIN_BLOCKS` cells round the window for it
  (:func:`water_crop`).
* **Simulated steps** (down to about 1 km a cell) solve the climate on
  their ground, as a continent tile does; their geology is the step above's,
  read at each fine cell, with the slope measured afresh. Once every tile
  of the step is built, its water is routed by the continent tiles' water
  pass (world/continent_hydrology.py) on the ground every tile stored, with
  the step above at every tile edge, and kept in ``water/<tile>.npz``.
* **Procedural steps** keep their ground: heights as 16-bit steps of the
  tile's own range (a few millimetres to a few centimetres), the land and
  the coast forms. Their rivers and lakes are carried down from the step
  above (:func:`carry_water`): its rivers follow the drainage the fine
  ground's valleys were cut on, their channels cut into the heights kept,
  its lakes keep their level. Their climate
  is read from the finest simulated step when asked
  (world/region_generation.py ``level_fields``).

A tile is a pure function of the step above, the world and its seed, so
tiles build in any order on any number of workers to the same bytes.
"""

from __future__ import annotations

from collections import OrderedDict
import math
import os
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

import numpy as np

from .continent_tiles import TileWindow, WorldCrop

#: The world's fields a finer step reads at each parent cell.
WORLD_NEAREST = ("biome_id", "sealed_runoff_mask", "lake", "salt_pan", "substrate_permeability")
#: Read between the world's cells: the winds, and the deepest the sea
#: floor may go (``continent_terrain.SEA_FLOOR_BOUND_FIELD``), so every
#: step keeps the world's bound, not the step above's.
WORLD_SMOOTH_PREFIXES = ("_season_", "wind_", "_sea_floor_bound_m")

#: The geology a simulated finer step takes from the step above.
GEOLOGY_NEAREST = ("plate_id", "boundary_type", "continental_crust")
#: Rock and landform fields of the land: a fine cell the sea gave up, or one
#: the sea took, takes the nearest cell of its own kind above.
GEOLOGY_BY_GROUND = ("bedrock_id", "lithology_id", "rock_family_id", "surface_cover_id",
                     "ridge_skeleton_id", "landform", "physiographic_region")
GEOLOGY_SMOOTH = ("plate_boundary_distance_km", "boundary_intensity", "surface_crust_age_myr",
                  "ridge_evidence")

#: What a procedural step keeps, and its types.
PROCEDURAL_FIELDS = {"elevation": np.float32, "land": np.bool_, "coast_kind": np.int8}
#: The water a procedural step carries down from the step above, kept in
#: its tiles: zero (or -1) off its rivers and lakes, so it packs to almost
#: nothing.
CARRIED_FIELDS = {"is_river": np.bool_, "lake": np.bool_, "lake_id": np.int32,
                  "lake_depth_m": np.float32, "flow_direction": np.int8,
                  "drainage_km2": np.float32, "discharge_mean_m3s": np.float32}
#: Cells of the step above read round a window for its water: a river
#: entering the window starts in the ring.
WATER_MARGIN_BLOCKS = 2
#: Heights are kept as this many steps of each tile's own range.
HEIGHT_STEPS = 65534
#: What ``read_window`` names, when asked for it, the height step of the
#: procedural tile storing each cell (one of its :data:`HEIGHT_STEPS`).
HEIGHT_STEP_FIELD = "_height_step_m"

#: The finest height step kept, metres.
HEIGHT_STEP_MIN_M = 0.001


def _climate_fields():
    from .continent_climate import TILE_FIELDS
    return TILE_FIELDS


def parent_names(kind_above: str, kind: str) -> tuple:
    """The fields a step reads from the step above."""
    names = ["elevation", "land"]
    if kind == "simulated" and kind_above == "simulated":
        names += [name for name in _climate_fields()]
        names += [*GEOLOGY_NEAREST, *GEOLOGY_BY_GROUND, *GEOLOGY_SMOOTH]
    return tuple(dict.fromkeys(names))


#: Of a simulated step's water, what a procedural step under it reads: its
#: rivers, lakes and closed basins and their flows. Its groundwater, basin
#: numbers, floodplains, deltas, wetlands and regimes are the simulated
#: step's own and are not carried down.
PROCEDURAL_WATER_READS = frozenset({
    "elevation", "flow_direction", "drainage_km2", "discharge_mean_m3s",
    "discharge_midwinter_m3s", "discharge_spring_m3s", "discharge_midsummer_m3s",
    "discharge_autumn_m3s", "discharge_peak_m3s", "discharge_min_m3s", "is_river",
    "endorheic", "lake", "lake_id", "lake_depth_m"})


def parent_water_names(kind_above: str, kind: str = "simulated") -> tuple:
    """The step above's water a step reads: all a simulated step routed (a
    procedural step, :data:`PROCEDURAL_WATER_READS` of it), or what a
    procedural step carried."""
    if kind_above == "simulated":
        from .continent_hydrology import TILE_FIELDS
        if kind == "procedural":
            return tuple(name for name in TILE_FIELDS if name in PROCEDURAL_WATER_READS)
        return tuple(TILE_FIELDS)
    return tuple(CARRIED_FIELDS)


def world_names(kind: str) -> tuple:
    """The world's fields a finer step reads at each parent cell: the coast's
    character and the ground's, the sea floor's bound, and for a simulated
    step the seasons' winds."""
    from .continent_climate import SEASONS
    from .regional_coasts import COAST_FIELDS
    from .continent_terrain import SEA_FLOOR_BOUND_FIELD
    # A ring's strip beyond its field (world/ringworld.py), where it has one.
    names = [*WORLD_NEAREST, *COAST_FIELDS, SEA_FLOOR_BOUND_FIELD, "_airless"]
    if kind == "simulated":
        names += ["wind_u", "wind_v"]
        names += [f"_season_{s}_{q}" for s in SEASONS for q in ("wind_u", "wind_v")]
    return tuple(names)


# ---------------------------------------------------------------------------
# The step above, read as the world
# ---------------------------------------------------------------------------

class LevelCrop(WorldCrop):
    """The step above under one tile's window, in a world crop's shape.

    ``fields`` are the step above's cells under the window's parent blocks
    (``window.coarse_shape``) and ``margin`` cells more all round. Points
    are read on the plane: the window's fine cells and block centres
    exactly, any other latitude and longitude through the projection. A
    cell's index (in ``rows`` and ``cols``, or a receiver's flat index) is
    its place in ``fields``.
    """

    #: A finer step of a region: its water keeps the step above's divides
    #: (``continent_hydrology.basin_walls``) as well as its courses.
    nested = True

    def __init__(self, window: TileWindow, fields: Mapping[str, np.ndarray], margin: int = 0):
        self.window = window
        self.factor = int(window.factor)
        self.margin = m = int(margin)
        rows, cols = window.coarse_shape
        self.height, self.width = rows + 2 * m, cols + 2 * m
        self.radius_km = float(window.frame.radius_km)
        self.row0, self.row1 = 0, self.height
        self.col0, self.ncols = 0, self.width
        self.full = False
        self.fields = dict(fields)
        self.valley_parent = None
        self.rows = np.arange(self.height)
        self.cols = np.arange(self.width)
        self.dlat = self.dlon = None
        self.cell_km = float(window.cell_km) * self.factor
        f = self.factor
        fine_rows, fine_cols = window.shape
        self._fine = (np.broadcast_to(((np.arange(fine_rows) + 0.5) / f - 0.5 + m)[:, None],
                                      window.shape),
                      np.broadcast_to(((np.arange(fine_cols) + 0.5) / f - 0.5 + m)[None, :],
                                      window.shape))
        self._blocks = (np.broadcast_to(np.arange(m, rows + m, dtype=float)[:, None],
                                        (rows, cols)),
                        np.broadcast_to(np.arange(m, cols + m, dtype=float)[None, :],
                                        (rows, cols)))

    def with_fields(self, fields: Mapping[str, np.ndarray]) -> "LevelCrop":
        return LevelCrop(self.window, fields, self.margin)

    def place(self, window: TileWindow, rows, cols):
        """Where cells' centres lie on the window's fine cells, as
        ``WorldCrop.place`` gives them: each cell is ``factor`` fine cells."""
        f = self.factor
        return ((np.asarray(rows, dtype=float) - self.margin + 0.5) * f,
                (np.asarray(cols, dtype=float) - self.margin + 0.5) * f)

    def local(self, lat, lon):
        if lat is self.window.lat:
            return self._fine
        if lat is self.window.coarse_lat:
            return self._blocks
        frame = self.window.frame
        x, y = frame.forward_km(lat, lon)
        fy = (frame.y_max_km - y) / self.cell_km - 0.5 - self.window.row0 / self.factor \
            + self.margin
        fx = (x - frame.x_min_km) / self.cell_km - 0.5 - self.window.col0 / self.factor \
            + self.margin
        return fy, fx

    def cell_of(self, lat, lon):
        fy, fx = self.local(lat, lon)
        row = np.clip(np.floor(np.asarray(fy) + 0.5).astype(np.int64), 0, self.height - 1)
        col = np.clip(np.floor(np.asarray(fx) + 0.5).astype(np.int64), 0, self.width - 1)
        return row, col

    def cell_area_km2(self) -> np.ndarray:
        return np.full(self.height, self.cell_km * self.cell_km)


def nearest_fill(values: np.ndarray, known: np.ndarray) -> np.ndarray:
    """``values`` with every cell not ``known`` given its nearest known
    cell's value."""
    known = np.asarray(known, dtype=bool)
    if known.all() or not known.any():
        return values
    import cv2
    _distance, labels = cv2.distanceTransformWithLabels(
        (~known).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    # Labels number the known cells in reading order, from one.
    source = np.flatnonzero(known.ravel())
    return np.asarray(values).ravel()[source[labels.ravel() - 1]].reshape(np.shape(values))


def decode(arrays: Mapping[str, np.ndarray]) -> Dict[str, np.ndarray]:
    """A tile archive's arrays with a procedural tile's heights unpacked."""
    out = dict(arrays)
    if "elevation_q" in out:
        offset = float(np.asarray(out.pop("elevation_offset")).ravel()[0])
        step = float(np.asarray(out.pop("elevation_step")).ravel()[0])
        q = out.pop("elevation_q")
        out["elevation"] = np.where(out["owned"], offset + q.astype(np.float64) * step,
                                    0.0).astype(np.float32)
    return out


def read_tile_fields(path, names):
    with np.load(path, allow_pickle=False) as data:
        return {name: data[name] for name in names if name in data.files}


_FIELD_LOCK = threading.Lock()
_FIELDS: "OrderedDict[tuple, tuple]" = OrderedDict()
_FIELD_BYTES = 0


def clear_field_cache() -> None:
    """Drop the shared finer-detail arrays. Tests use it between cases."""
    global _FIELD_BYTES
    with _FIELD_LOCK:
        _FIELDS.clear()
        _FIELD_BYTES = 0


def _caller_arrays(fields):
    """A caller's own arrays, so a write cannot change the cached ones."""
    return {name: np.array(value, copy=True) for name, value in fields.items()}


def cached_tile_fields(path, names):
    """``read_tile_fields``, reusing arrays already decoded in this process.

    The cache key is the file's path, size and modification time plus the
    names asked for, so a rebuilt tile is read again. The cached arrays are
    write-protected; the caller receives copies. A set of arrays larger than
    the pace's memory budget is not kept.
    """
    global _FIELD_BYTES
    names = tuple(names)
    stamp = os.stat(path)
    key = (os.path.realpath(path), stamp.st_mtime_ns, stamp.st_size, names)
    with _FIELD_LOCK:
        hit = _FIELDS.get(key)
        if hit is not None:
            _FIELDS.move_to_end(key)
            return _caller_arrays(hit[0])
    loaded = read_tile_fields(path, names)
    held = {}
    size = 0
    for name, value in loaded.items():
        copy = np.array(value, copy=True)
        copy.setflags(write=False)
        held[name] = copy
        size += int(copy.nbytes)
    from .performance import tile_ram_budget
    budget = int(tile_ram_budget())
    with _FIELD_LOCK:
        current = _FIELDS.get(key)
        if current is not None:
            _FIELDS.move_to_end(key)
            return _caller_arrays(current[0])
        if 0 < size <= budget:
            while _FIELDS and _FIELD_BYTES + size > budget:
                _old, (_dropped, removed) = _FIELDS.popitem(last=False)
                _FIELD_BYTES -= removed
            if _FIELD_BYTES + size <= budget:
                _FIELDS[key] = (held, size)
                _FIELD_BYTES += size
    return _caller_arrays(held)


class ParentTileReader:
    """Reuse decoded parent fields across adjacent tiles during planning of one step."""

    def __init__(self, max_bytes=96 * 1024 ** 2):
        self.max_bytes = max_bytes
        self.bytes = 0
        self.entries = OrderedDict()

    def __call__(self, path, names):
        stamp = os.stat(path)
        key = (path, stamp.st_dev, stamp.st_ino, stamp.st_mtime_ns, stamp.st_size, names)
        if key in self.entries:
            self.entries.move_to_end(key)
            return self.entries[key][0]
        fields = read_tile_fields(path, names)
        size = sum(field.nbytes for field in fields.values())
        if 0 < size <= self.max_bytes:
            while self.bytes + size > self.max_bytes:
                _, (_, removed) = self.entries.popitem(last=False)
                self.bytes -= removed
            self.entries[key] = (fields, size)
            self.bytes += size
        return fields


def read_window(tiles: Sequence[Mapping[str, Any]], bounds: Sequence[int],
                names: Sequence[str], *, reader=None) -> tuple:
    """Fields ``names`` over the frame's rows and columns ``bounds``
    (``[r0, r1, c0, c1]``, which may reach past the frame), stitched from the
    stored cells of ``tiles`` (each with its ``path``, its water archive's
    if it has one (``water``), and its window's ``bounds``). Returns the
    arrays and which cells some tile stores."""
    if reader is None:
        reader = cached_tile_fields
    r0, r1, c0, c1 = (int(v) for v in bounds)
    shape = (r1 - r0, c1 - c0)
    known = np.zeros(shape, dtype=bool)
    wanted = tuple(dict.fromkeys(("owned", "window", "elevation_q", "elevation_offset",
                                  "elevation_step", *names)))
    out: Dict[str, np.ndarray] = {}
    for tile in tiles:
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["bounds"])
        ar0, ar1 = max(r0, tr0), min(r1, tr1)
        ac0, ac1 = max(c0, tc0), min(c1, tc1)
        if ar0 >= ar1 or ac0 >= ac1 or not os.path.isfile(tile["path"]):
            continue
        raw: Dict[str, np.ndarray] = {}
        # A simulated step's water and surface archives hold the same window
        # and cells as its ground's. The water archive is read first: its
        # heights are the ground with the rivers' channels cut in.
        for path in (tile.get("water"), tile["path"], tile.get("surface")):
            if not path or not os.path.isfile(path):
                continue
            raw.update(reader(path, tuple(name for name in wanted if name not in raw)))
        arrays = decode(raw)
        if HEIGHT_STEP_FIELD in names and "elevation_step" in raw:
            # The height step a procedural tile stores its heights to, at
            # each of its cells (region_generation.reads_hold reads it).
            arrays[HEIGHT_STEP_FIELD] = np.full(
                np.shape(arrays["owned"]), float(np.asarray(raw["elevation_step"]).ravel()[0]),
                dtype=np.float32)
        wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
        src = (slice(ar0 - wr0, ar1 - wr0), slice(ac0 - wc0, ac1 - wc0))
        dst = (slice(ar0 - r0, ar1 - r0), slice(ac0 - c0, ac1 - c0))
        part = arrays["owned"][src]
        for name in names:
            if name not in arrays:
                continue
            value = arrays[name]
            if name not in out:
                out[name] = np.zeros(shape, dtype=value.dtype)
            np.copyto(out[name][dst], value[src], where=part, casting="unsafe")
        known[dst] |= part
    return out, known


def window_bounds(tile: Mapping[str, Any], factor: int) -> list:
    """The rows and columns a tile's window covers (as ``TileWindow``)."""
    from .continent_tiles import MARGIN_BLOCKS
    f = int(factor)
    r0, r1, c0, c1 = (int(v) for v in tile["halo"])
    grow = MARGIN_BLOCKS * f
    return [(r0 // f) * f - grow, -(-r1 // f) * f + grow,
            (c0 // f) * f - grow, -(-c1 // f) * f + grow]


# ---------------------------------------------------------------------------
# One finer tile (run in a worker process)
# ---------------------------------------------------------------------------

def inherit_geology(window: TileWindow, crop: LevelCrop,
                    ground: Mapping[str, np.ndarray]) -> Dict[str, np.ndarray]:
    """The step above's geology on the fine cells, the slope measured on
    the fine ground."""
    from .continent_geology import max_descent
    fields = crop.fields
    row, col = crop.cell_of(window.lat, window.lon)
    fy, fx = crop.local(window.lat, window.lon)
    land = np.asarray(ground["land"], dtype=bool)
    above_land = np.asarray(fields["land"], dtype=bool)
    out: Dict[str, np.ndarray] = {}
    for name in GEOLOGY_NEAREST:
        if name in fields:
            out[name] = np.asarray(fields[name])[row, col]
    for name in GEOLOGY_BY_GROUND:
        if name not in fields:
            continue
        value = np.asarray(fields[name])
        on_land = nearest_fill(value, above_land)
        at_sea = nearest_fill(value, ~above_land)
        out[name] = np.where(land, on_land[row, col], at_sea[row, col])
    for name in GEOLOGY_SMOOTH:
        if name in fields:
            out[name] = crop.bilinear(np.asarray(fields[name], dtype=float), fy, fx)
    out["terrain_slope_m_m"] = max_descent(np.asarray(ground["elevation"], dtype=float),
                                           window.cell_km).astype(np.float32)
    return out


def _parent_window(task: Mapping[str, Any], window: TileWindow,
                   names: Sequence[str]) -> Dict[str, np.ndarray]:
    """The step above under the window's parent blocks, every cell filled
    (a cell no tile above stores takes its nearest stored cell's value)."""
    f = window.factor
    off_r, off_c = (int(v) for v in task["parent"]["offset"])
    bounds = [off_r + window.row0 // f, off_r + window.row1 // f,
              off_c + window.col0 // f, off_c + window.col1 // f]
    fields, known = read_window(task["parent"]["tiles"], bounds, names)
    if not known.any():
        raise RuntimeError(f"no tile of the step above lies under tile {task['tile']['id']}")
    return {name: nearest_fill(value, known) for name, value in fields.items()}


def footprint_above(window: TileWindow, fields: Mapping[str, np.ndarray],
                    edits: Sequence[Mapping[str, Any]], sea_level: float = 0.0,
                    gravity_ms2: Optional[float] = None) -> tuple:
    """The step above under a window (``fields``, its parent blocks) with
    the mean of the strokes that keep their footprint taken out of its
    heights, the edits to lay, and that mean over each parent block (None
    when there is none).

    The step above holds each stroke's mean over its cells; the window lays
    the stroke whole, so its ground is built from what it would be without
    it, and each parent block is then kept to its height. Measured on the
    step above's ground spread over the window. Where taking it out would
    carry a block across the sea's level (an islet the step above holds),
    the window's strokes are laid as before, less their mean."""
    from .continent_sculpt import footprint_change, keeps_footprint
    from . import downscale as ds
    if not any(keeps_footprint(op) for op in edits):
        return fields, list(edits), None
    above = np.asarray(fields["elevation"], dtype=np.float64)
    f = window.factor
    change = footprint_change(ds._bilinear(above, f), window, edits,
                              float(window.frame.radius_km), gravity_ms2)
    held = ds._block_mean(change, f)
    if not np.any(held):
        return fields, list(edits), None
    if np.any((above > sea_level) != (above - held > sea_level)):
        return fields, [{k: v for k, v in op.items() if k != "lay"} for op in edits], None
    out = dict(fields)
    out["elevation"] = above - held
    return out, list(edits), held


def _world_crop(task: Mapping[str, Any]) -> WorldCrop:
    c = task["crop"]
    return WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], c["fields"])


def _world_fields(crop: WorldCrop, lat: np.ndarray, lon: np.ndarray) -> Dict[str, np.ndarray]:
    """The world's own fields at points ``lat``, ``lon`` (a window's parent
    blocks)."""
    row, col = crop.cell_of(lat, lon)
    fy, fx = crop.local(lat, lon)
    out = {}
    for name, value in crop.fields.items():
        if name.startswith(WORLD_SMOOTH_PREFIXES):
            out[name] = crop.bilinear(np.asarray(value, dtype=float), fy, fx)
        else:
            out[name] = np.asarray(value)[row, col]
    return out


def _seasonal_names(fields: Dict[str, np.ndarray]) -> None:
    """The step above's seasons under the names the climate reads the
    world's by (world/continent_climate.py ``AID_FIELDS``)."""
    from .continent_climate import SEASONS
    for season in SEASONS:
        if f"season_{season}_temperature" in fields:
            fields[f"_season_{season}_temperature"] = fields[f"season_{season}_temperature"]
        if f"season_{season}_precip_mm" in fields:
            fields[f"_season_{season}_precip"] = fields[f"season_{season}_precip_mm"]
        for q in ("wind_u", "wind_v"):
            # A world without seasonal frames: its year's wind for each season.
            if f"_season_{season}_{q}" not in fields:
                fields[f"_season_{season}_{q}"] = np.asarray(
                    fields.get(q, np.zeros(np.shape(fields["elevation"]))), dtype=float)


# ---------------------------------------------------------------------------
# The step above's water
# ---------------------------------------------------------------------------

def _ring_points(window: TileWindow, margin: int):
    """Latitude and longitude of the window's parent blocks' centres and of
    ``margin`` blocks more all round."""
    from .continent_tiles import _UNREACHED_LAT
    f = window.factor
    frame = window.frame
    rows = np.arange(window.row0 // f - margin, window.row1 // f + margin)
    cols = np.arange(window.col0 // f - margin, window.col1 // f + margin)
    x = frame.x_min_km + (cols + 0.5) * f * window.cell_km
    y = frame.y_max_km - (rows + 0.5) * f * window.cell_km
    lat, lon = frame.inverse_km(*np.meshgrid(x, y))
    reached = np.isfinite(lat) & np.isfinite(lon)
    return np.where(reached, lat, _UNREACHED_LAT), np.where(reached, lon, 0.0)


def _held_outlets(land: np.ndarray, held: np.ndarray, receiver: np.ndarray,
                  drainage: np.ndarray, cell_km2: float) -> np.ndarray:
    """Where each lake the step above holds at a level lets its water out:
    the cells whose catchment holds more than their own ground and what
    reaches them from upstream. The continent tiles' water lets a lake's
    catchment out at the first cell along its outflow whose water does not
    run back in (``continent_hydrology._lake_releases``), which may lie a
    few cells off the shore; no other stored cell gains water so (inflow at
    a window's edge is injected outside the tile's own cells)."""
    flat = receiver.ravel()
    area = drainage.ravel()
    sending = land.ravel() & ~held.ravel() & (flat >= 0)
    arriving = np.bincount(flat[sending], weights=area[sending], minlength=area.size)
    release = (area - arriving - cell_km2).reshape(land.shape)
    return land & ~held & (release > np.maximum(2.0 * cell_km2, 0.01 * drainage))


def _straight_back(receiver: np.ndarray, inside: np.ndarray, fields: Dict[str, np.ndarray],
                   steps: int) -> np.ndarray:
    """``receiver`` with every cell inside the window whose water leaves it
    into the ring and comes straight back (within ``steps`` cells of the
    ring) sent to the cell it comes back to.

    Otherwise its leaving would be an exit beside the river it joins, and
    the fine routing, which holds that river's course deeper than the
    ground round it, would let the river out there. What it carries is
    taken off the ring cells it passed (their water enters the window again
    as inflow), so nothing is counted twice."""
    flat = receiver.ravel().copy()
    ring = ~inside.ravel()
    measures = [name for name in ("drainage_km2", "discharge_mean_m3s", "discharge_peak_m3s",
                                  "discharge_min_m3s", "discharge_midwinter_m3s",
                                  "discharge_spring_m3s", "discharge_midsummer_m3s",
                                  "discharge_autumn_m3s") if name in fields]
    values = {name: np.asarray(fields[name], dtype=np.float64).ravel().copy()
              for name in measures}
    leaving = np.flatnonzero(inside.ravel() & (flat >= 0) & ring[np.maximum(flat, 0)])
    for cell in leaving.tolist():
        path = []
        cursor = int(flat[cell])
        while cursor >= 0 and ring[cursor] and len(path) < steps:
            path.append(cursor)
            cursor = int(flat[cursor])
        if cursor < 0 or ring[cursor] or cursor == cell:
            continue
        for name in measures:
            for passed in path:
                values[name][passed] = max(0.0, values[name][passed] - values[name][cell])
        flat[cell] = cursor
    for name in measures:
        fields[name] = values[name].reshape(receiver.shape).astype(np.asarray(fields[name]).dtype)
    return flat.reshape(receiver.shape)


def water_crop(task: Mapping[str, Any], window: TileWindow) -> LevelCrop:
    """The step above round a tile's window and :data:`WATER_MARGIN_BLOCKS`
    cells beyond it, holding its ground and its water in the shape the
    continent tiles' water reads the world's (world/continent_hydrology.py):

    * each cell's ``channel_receiver`` from its ``flow_direction``;
    * the lakes it holds at a level (``lake``; where its water ends) with
      their levels and outlets; a hollow it let its water cross is ground;
    * ``_routed``: the cells whose water it routed (every land cell of a
      simulated step, a procedural step's rivers).

    The world's own fields (winds, salt pans) are read at each cell.
    """
    from .continent_hydrology import _frame_receivers, lake_levels
    m = WATER_MARGIN_BLOCKS
    f = window.factor
    parent = task["parent"]
    off_r, off_c = (int(v) for v in parent["offset"])
    bounds = [off_r + window.row0 // f - m, off_r + window.row1 // f + m,
              off_c + window.col0 // f - m, off_c + window.col1 // f + m]
    water_names = tuple(parent["water_names"])
    read, known = read_window(parent["tiles"], bounds, ("elevation", "land", *water_names))
    if not known.any():
        raise RuntimeError(f"no tile of the step above lies under tile {task['tile']['id']}")
    shape = known.shape
    fields = _world_fields(_world_crop(task), *_ring_points(window, m))
    fields["elevation"] = nearest_fill(read["elevation"], known)
    land = np.asarray(nearest_fill(read["land"], known), dtype=bool)
    fields["land"] = land
    # A cell no tile above stores (past the step above's own frame) carries
    # no water.
    none = {"flow_direction": -1, "lake_id": -1, "aquifer_id": -1}
    for name in water_names:
        if name in read:
            fields[name] = np.where(known, read[name], none.get(name, 0)).astype(read[name].dtype)
    code = np.asarray(fields.get("flow_direction", np.full(shape, -1)), dtype=np.int64)
    lake = np.asarray(fields.get("lake", np.zeros(shape, dtype=bool)), dtype=bool)
    held = lake & land & (code < 0)
    fields["lake"] = held
    for name, off in (("lake_id", -1), ("lake_depth_m", 0)):
        if name in fields:
            fields[name] = np.where(held, fields[name], off).astype(fields[name].dtype)
    receiver = _frame_receivers(code)[0].reshape(shape)
    inside = np.zeros(shape, dtype=bool)
    inside[m:shape[0] - m, m:shape[1] - m] = True
    parent_discharge = fields.get("discharge_mean_m3s")
    routed_receiver = _straight_back(receiver, inside, fields, 2 * m)
    fields["channel_receiver"] = routed_receiver
    fields["_lake_level_m"] = lake_levels(fields)
    fields["_endorheic"] = land & np.asarray(fields.get("endorheic", np.zeros(shape, bool)),
                                             dtype=bool)
    drainage = np.asarray(fields.get("drainage_km2", np.zeros(shape)), dtype=float)
    fields["lake_outlet"] = _held_outlets(land, held, receiver, drainage,
                                          (window.cell_km * f) ** 2)
    routed = np.ones(shape, dtype=bool) if parent["kind"] == "simulated" \
        else np.asarray(fields.get("is_river", np.zeros(shape, bool)), dtype=bool)
    fields["_routed"] = land & known & routed
    crop = LevelCrop(window, fields, margin=m)
    if not np.array_equal(receiver, routed_receiver):
        # The shortcut accounts for flow that leaves and re-enters this
        # window. The terrain still follows the same parent river as its neighbours.
        crop.valley_parent = crop.with_fields({
            **fields, "channel_receiver": receiver,
            "discharge_mean_m3s": parent_discharge if parent_discharge is not None else np.zeros(shape),
        })
    return crop


def level_boundary(window: TileWindow, crop: LevelCrop, seed: Optional[int] = None,
                   *, sea_level: float = 0.0) -> Dict[str, Any]:
    """The step above's water on a tile's fine cells, as
    ``continent_terrain.tile_boundary`` gives the world's: its rivers' and
    flow paths' links, where its water leaves the window and what enters it.
    Its sinks are the cells it routed whose water ends there (its held lakes
    and closed basins), numbered as the window's own parent blocks are.
    Given the step's ``seed``, its rivers are laid along the bends the water
    holds them by (``continent_terrain.bent_links``)."""
    from .continent_terrain import tile_boundary
    boundary = tile_boundary(window, crop, seed=seed, sea_level=sea_level,
                             valley_parent=crop.valley_parent)
    keep = (crop.fields["lake"] | crop.fields["_routed"]).ravel()
    rows, cols = window.coarse_shape
    sinks = []
    for sink in boundary["sinks"]:
        if not keep[int(sink)]:
            continue
        r, c = divmod(int(sink), crop.width)
        r, c = r - crop.margin, c - crop.margin
        if 0 <= r < rows and 0 <= c < cols:
            sinks.append(r * cols + c)
    boundary["sinks"] = sinks
    return boundary


def own_stream_km2(cfg, above_factor: Optional[int], window: TileWindow) -> Optional[float]:
    """The catchment a procedural step's own streams start at: the step
    above's channel threshold (``continent_hydrology.tile_water``: the
    world's ``river_threshold_km2`` over its factor squared, never under
    ``MIN_CHANNEL_CELLS`` of its cells) scaled to this step's cell, so a
    stream begins on as many of its cells as a river does on the step
    above's; None when the step above's factor is not known."""
    from .regional_refinement_settings import MIN_CHANNEL_CELLS
    if not above_factor:
        return None
    above_km = float(window.cell_km) * int(window.factor)
    above = max(float(getattr(cfg, "river_threshold_km2", 9000.0)) / int(above_factor) ** 2,
                MIN_CHANNEL_CELLS * above_km * above_km)
    return max(above / int(window.factor) ** 2,
               MIN_CHANNEL_CELLS * float(window.cell_km) ** 2)


#: A closed hollow an own stream crosses holds a pond at its spill level when
#: it covers at least this share of a cell of the step above and is
#: ``continent_hydrology.MIN_LAKE_DEPTH_M`` deep; a smaller one is filled
#: (:func:`stream_ponds`).
POND_MIN_SHARE = 0.25
#: On Real Earth, a pond stands where at least this share of its hollow is a
#: surveyed lake: the hollow is the invented ground's, never the lake's shape.
POND_SURVEYED_SHARE = 0.3


def uncrossed(receiver: np.ndarray, rivers: np.ndarray, kept: np.ndarray,
              drainage: np.ndarray) -> np.ndarray:
    """``receiver`` with no two river edges crossing.

    Two diagonal steps across one square of four cells cross without
    meeting: on the map two streams pass through each other in an X. Where
    a river cell's diagonal step crosses another river's, the smaller of the
    two (by ``drainage``; never one of the ``kept`` cells, the rivers the
    step above holds) drains instead into the cell the other steps to, a
    neighbour of its own square on: the streams join there, as two
    streams meeting do. A step that would send water back up its own course
    is left as it was."""
    shape = receiver.shape
    height, width = shape
    target = np.asarray(receiver, dtype=np.int64).ravel().copy()
    river = np.asarray(rivers, dtype=bool).ravel()
    keep = np.asarray(kept, dtype=bool).ravel()
    flow = np.asarray(drainage, dtype=float).ravel()
    cells = np.flatnonzero(river & ~keep & (target >= 0))
    rows, cols = np.divmod(cells, width)
    dy = target[cells] // width - rows
    dx = target[cells] % width - cols
    diagonal = (np.abs(dy) == 1) & (np.abs(dx) == 1)
    cells, rows, cols, dy, dx = (a[diagonal] for a in (cells, rows, cols, dy, dx))
    for cell, r, c, sy, sx in zip(cells.tolist(), rows.tolist(), cols.tolist(),
                                  dy.tolist(), dx.tolist()):
        if not (0 <= r + sy < height and 0 <= c + sx < width):
            continue
        down = int(target[cell])
        if down != (r + sy) * width + (c + sx):
            continue
        # The square's other two cells, each a neighbour of this one.
        side = r * width + (c + sx)
        below = (r + sy) * width + c
        if river[side] and target[side] == below:
            other, onto = side, below
        elif river[below] and target[below] == side:
            other, onto = below, side
        else:
            continue
        if not keep[other] and (flow[cell], cell) > (flow[other], other):
            continue
        # Never onto a cell whose water comes back here.
        cursor, steps = onto, 0
        while cursor >= 0 and cursor != cell and steps <= target.size:
            cursor = int(target[cursor])
            steps += 1
        if cursor == cell:
            continue
        target[cell] = onto
    return target.reshape(shape)


def stream_ponds(window: TileWindow, z: np.ndarray, flowing: np.ndarray, streams: np.ndarray,
                 filled: np.ndarray, ponds: bool = True,
                 surveyed: Optional[np.ndarray] = None):
    """The closed hollows a tile's own streams cross, as ponds or filled.

    The fine ground is pitted, and a stream routed through a hollow leaves
    it over its spill point: cut downhill from its floor (``continent_hydrology
    .carve_channels`` only lowers a bed), its channel became a straight
    trench as deep as the hollow, 25-45 m on a region's finest step. Here a
    hollow a stream crosses (the ground ``filled`` raised more than
    ``continent_hydrology.HOLLOW_DEPTH_M``, one per joined area and spill
    level) holds water to its spill level, as a hollow on a stream fills and
    spills: a pond, its stream leaving at the spill point, where it covers
    :data:`POND_MIN_SHARE` of a cell of the step above and is
    ``MIN_LAKE_DEPTH_M`` deep; a smaller one is filled to that level, as its
    stream's sediment fills it (the world fills such small hollows too).
    Without ``ponds`` (a carried river, whose lakes are the step above's) a
    hollow smaller than a cell of the step above is filled and a larger one
    left to its river's channel. ``surveyed`` (a region of Real Earth,
    ``earth_region_ground.pond_ground``) is where a pond may stand: a hollow
    with less than :data:`POND_SURVEYED_SHARE` of itself there is not a lake
    on Earth, and is filled.

    Returns the pond mask, each pond cell's level, its lake id (as a
    simulated step numbers the lakes of its own hollows, by its deepest
    cell on the frame) and the level each filled cell is raised to (NaN
    elsewhere)."""
    import cv2
    from .continent_hydrology import FINE_ID_BASE, HOLLOW_DEPTH_M, MIN_LAKE_DEPTH_M
    shape = z.shape
    pond = np.zeros(shape, dtype=bool)
    level = np.full(shape, np.nan)
    ids = np.full(shape, -1, dtype=np.int64)
    fill = np.full(shape, np.nan)
    depth = np.where(flowing, filled - z, 0.0)
    hollow = flowing & (depth > HOLLOW_DEPTH_M)
    if not (hollow & streams).any():
        return pond, level, ids, fill
    _count, labels = cv2.connectedComponents(hollow.astype(np.uint8), connectivity=8)
    flat = np.flatnonzero(hollow.ravel())
    spill = filled.ravel()[flat]
    keys = np.stack([labels.ravel()[flat].astype(np.float64), np.round(spill, 3)], axis=1)
    _unique, group = np.unique(keys, axis=0, return_inverse=True)
    group = group.ravel()
    crossed = np.zeros(int(group.max()) + 1, dtype=bool)
    crossed[group[streams.ravel()[flat]]] = True
    size = np.bincount(group)
    deepest = np.zeros(size.size)
    np.maximum.at(deepest, group, depth.ravel()[flat])
    # A pond is open water, not a groove: counted by its cells more than a
    # cell from its shore, so a corridor's narrow trench is filled instead.
    core = cv2.erode(hollow.astype(np.uint8), np.ones((3, 3), np.uint8),
                     borderValue=0).astype(bool).ravel()[flat]
    open_cells = np.bincount(group[core], minlength=size.size)
    large = (open_cells >= POND_MIN_SHARE * int(window.factor) ** 2) \
        & (deepest >= MIN_LAKE_DEPTH_M)
    if surveyed is not None:
        on_lake = np.bincount(group, weights=surveyed.ravel()[flat].astype(float),
                              minlength=size.size)
        large &= on_lake >= POND_SURVEYED_SHARE * size
    # Each pond's deepest cell names it.
    order = np.lexsort((z.ravel()[flat], group))
    pit = np.zeros(size.size, dtype=np.int64)
    first = np.r_[True, group[order][1:] != group[order][:-1]]
    pit[group[order][first]] = flat[order][first]
    pit_row, pit_col = np.divmod(pit, shape[1])
    pit_id = FINE_ID_BASE + (window.row0 + pit_row) * window.frame.w + (window.col0 + pit_col)
    if not ponds:
        large = np.zeros(size.size, dtype=bool)
        crossed &= size < int(window.factor) ** 2
    ponded = crossed[group] & large[group]
    filling = crossed[group] & ~large[group]
    pond.ravel()[flat[ponded]] = True
    level.ravel()[flat[ponded]] = spill[ponded]
    ids.ravel()[flat[ponded]] = pit_id[group[ponded]]
    fill.ravel()[flat[filling]] = spill[filling]
    return pond, level, ids, fill


def own_streams(window: TileWindow, crop: LevelCrop, z: np.ndarray, flowing: np.ndarray,
                rivers: np.ndarray, exits: np.ndarray, drainable: np.ndarray,
                surface: np.ndarray, threshold_km2: float, seed: int,
                waters: Optional[np.ndarray] = None, sea_level: Optional[float] = None,
                carried: Optional[np.ndarray] = None):
    """A procedural tile's own streams, on its fine ground: its water routed
    (every flowing cell, into the sea, a lake it may enter, the window's
    edge or one of the carried ``rivers``), its even slopes swung and
    scattered (``continent_hydrology.swing_on_plane``), its filled hollows,
    level ground and low coasts crossed down their own floors
    (``continent_hydrology.hollow_courses``), and a stream wherever a cell gathers
    ``threshold_km2`` of its own ground, on down to the river, lake or sea
    it joins; no stream crosses another or a carried river
    (:func:`uncrossed`; ``carried`` is the carried rivers' receiver).
    Returns ``(streams, receiver, drainage_km2,
    filled)``, ``filled`` the ground with its hollows filled to where the
    water leaves them (:func:`stream_ponds`)."""
    from .channel_wander import upstream_first
    from .continent_hydrology import (OFFSETS, _breach, _continue_downstream, _receivers,
                                      accumulate_many, even_scatter, hollow_courses,
                                      swing_on_plane, wander_fields)
    from .regional_refinement_hydrology import _downstream_order, priority_flood, prune_stubs
    from .regional_refinement_settings import MIN_HEAD_CELLS
    shape = window.shape
    cell_km = float(window.cell_km)
    edge = np.zeros(shape, dtype=bool)
    edge[[0, -1], :] = True
    edge[:, [0, -1]] = True
    ends = (exits | rivers | edge) & flowing
    seeds = (np.any(drainable, axis=0) | ends) & flowing
    filled, flood_parent, flood_order = priority_flood(z, flowing, seeds)
    routing = _breach(z, flowing, filled, flood_parent, seeds)
    steps = [np.full(shape, math.hypot(dy * cell_km, dx * cell_km)) for dy, dx in OFFSETS]
    receiver = _receivers(routing, flowing, flood_parent, ends, steps, surface, drainable)
    receiver = np.where(rivers, -1, receiver)
    wander = wander_fields(window, float(crop.radius_km), seed)
    # Even slopes wander and gather as a simulated step's do; water still
    # enters the sea or a lake only where steepest descent sent it.
    swung = swing_on_plane(np.where(flowing, routing, np.minimum(routing, surface)), receiver,
                           flowing, ends | ~flowing, wander, cell_km,
                           scatter=even_scatter(window, float(crop.radius_km), seed))
    receiver = np.where((swung >= 0) & ~flowing.ravel()[np.maximum(swung, 0)].reshape(shape),
                        receiver, swung)
    receiver, order = hollow_courses(window, float(crop.radius_km), seed, receiver, flowing,
                                     filled - z, routing, ends, wander, waters=waters,
                                     sea_level=sea_level)
    if order is None:
        order = _downstream_order(routing, flood_order)
    (drainage,) = accumulate_many([np.where(flowing, cell_km * cell_km, 0.0)], receiver, order,
                                  clamp=[False])
    drainage = np.where(flowing, drainage, 0.0)
    # Streams that crossed now join, and the water gathers again.
    for attempt in range(4):
        heads = flowing & ~rivers & (drainage >= threshold_km2)
        streams = prune_stubs(heads, receiver, drainage, MIN_HEAD_CELLS)
        streams = _continue_downstream(streams, receiver, flowing & ~rivers)
        if attempt == 3:
            break
        both = receiver if carried is None else np.where(rivers, carried, receiver)
        joined = np.where(rivers, -1, uncrossed(both, streams | rivers, rivers, drainage))
        if np.array_equal(joined, receiver):
            break
        receiver = joined
        (drainage,) = accumulate_many([np.where(flowing, cell_km * cell_km, 0.0)], receiver,
                                      upstream_first(receiver)[::-1], clamp=[False])
        drainage = np.where(flowing, drainage, 0.0)
    return streams, receiver, drainage, filled


#: Fine cells either side of a carried river's held course its routing
#: holds as deep as the course itself (:func:`carry_water`): the river
#: keeps its course, and the fine ground picks its line across the floor.
CARRIED_ROOM_CELLS = 1


def course_exits(valleys: Sequence[Any], shape) -> np.ndarray:
    """Where each carried river's held course leaves the window: the last
    of its fine cells inside it before the course runs off
    (``continent_terrain.tile_boundary`` ``valleys``).

    The boundary lets the step above's water out where the straight line
    between its cells' centres crosses the window's edge, up to half a cell
    above off the bent course and its valley's floor, on the valley's side.
    Flooded from there, the floor below it filled to that cell's level and
    took its water from the window's other outlet, so the river ran back up
    its own valley, cut through every rise on the way: 60 km of trench up
    to 17 m deep on the lake region."""
    height, width = shape
    out = np.zeros(shape, dtype=bool)
    for points, *_ends in valleys:
        inside = [0 <= int(math.floor(y)) < height and 0 <= int(math.floor(x)) < width
                  for y, x in points]
        for j in range(1, len(points)):
            if inside[j - 1] and not inside[j]:
                y, x = points[j - 1]
                out[int(math.floor(y)), int(math.floor(x))] = True
    return out


def floor_flood(z: np.ndarray, mask: np.ndarray, seeds: np.ndarray):
    """``regional_refinement_hydrology.priority_flood`` for the carried
    rivers' corridors, but a hollow is crossed along its floor: cells raised
    to one spill level are taken lowest ground first (then in the order they
    were reached), so each one's flood parent is a neighbour on the floor
    where it has one.

    The plain flood takes a filled hollow's cells in the order it reached
    them, a breadth-first spread from the spill point; the breach then cut
    the river down along that spread, a cell or two up the valley's side
    and 10-20 m into it for kilometres, where the corridor's floor beside it
    lay lower. Returns the filled levels, the flood parents (flat, -1 for a
    seed) and the order the cells were taken in, as ``priority_flood``."""
    import heapq
    height, width = z.shape
    flat = np.asarray(z, dtype=float).ravel()
    level = flat.tolist()
    closed = bytearray((~np.asarray(mask, dtype=bool)).ravel().astype(np.uint8).tobytes())
    filled = list(level)
    parent = [-1] * flat.size
    order = []
    counter = 0
    heap: list = []
    for cell in np.flatnonzero(np.asarray(seeds, dtype=bool).ravel() & ~np.frombuffer(
            bytes(closed), dtype=np.uint8).astype(bool)).tolist():
        closed[cell] = 1
        heap.append((level[cell], level[cell], counter, cell))
        counter += 1
    heapq.heapify(heap)
    push, pop = heapq.heappush, heapq.heappop
    moves = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    while True:
        while heap:
            here, _ground, _count, cell = pop(heap)
            order.append(cell)
            row, col = divmod(cell, width)
            for dy, dx in moves:
                r, c = row + dy, col + dx
                if r < 0 or r >= height or c < 0 or c >= width:
                    continue
                other = r * width + c
                if closed[other]:
                    continue
                closed[other] = 1
                value = level[other]
                filled[other] = value if value > here else here
                parent[other] = cell
                counter += 1
                push(heap, (filled[other], value, counter, other))
        # Ground no seed reached drains to its own lowest cell.
        remaining = np.frombuffer(bytes(closed), dtype=np.uint8) == 0
        if not remaining.any():
            break
        candidates = np.flatnonzero(remaining)
        cell = int(candidates[np.argmin(flat[candidates])])
        closed[cell] = 1
        heap.append((level[cell], level[cell], counter, cell))
        counter += 1
    return (np.where(mask, np.asarray(filled).reshape(z.shape), z),
            np.asarray(parent, dtype=np.int64).reshape(z.shape), np.asarray(order, dtype=np.int64))


def carry_water(window: TileWindow, crop: LevelCrop, ground: Mapping[str, Any],
                boundary: Mapping[str, Any], cfg, seed: int,
                stream_km2: Optional[float] = None,
                earth: Optional[Mapping[str, Any]] = None) -> Dict[str, np.ndarray]:
    """A procedural tile's water, carried down from the step above
    (:data:`CARRIED_FIELDS`) rather than simulated:

    * its held lakes at their level and area on the fine ground
      (``continent_hydrology.world_lakes``);
    * its rivers in the corridors its rivers cut in the fine ground (the
      ground's own, ``seed``): only those cells are routed, as the continent
      tiles' water routes (``tile_water``: into the sea or the lake the cell
      above drains into, another lake beside it a wall), on a surface that
      holds the courses deeper than all the window's relief, so a river
      keeps to its course where the fine ground would lead it off (the step
      above may hold a river along a slope, past a lake);
    * their catchment the step above's, conserved: each river cell above
      adds what it gathers beyond its upstream rivers, shared over its own
      corridor cells, and a river entering the window brings its catchment;
    * a fine cell is river where it carries at least half the catchment of
      the river above it (the rule a continent tile keeps the world's rivers
      by), or where it gathers the most water of a river cell above, and on
      down to the sea, a lake or the edge; their discharge is the step
      above's per km² of catchment;
    * their channels cut into the ground (``elevation``,
      ``continent_hydrology.carve_channels``), each cell above keeping its
      mean height.

    Its own streams (:func:`own_streams`) start where a cell gathers
    ``stream_km2`` of the fine ground (:func:`own_stream_km2`) and run down
    to the rivers carried, so the finer valleys the ground draws have their
    water; their flow is the nearest river above's per km² of catchment,
    as no climate is solved here. The closed hollows they cross hold ponds
    at their spill level or are filled, and the carried rivers' small
    hollows are filled (:func:`stream_ponds`), so no channel is cut through
    a hollow's rim as a trench. ``earth`` (None off Real Earth) holds the
    lakes to their surveyed shores (world/earth_region_ground.py).
    """
    from .continent_hydrology import (OFFSETS, _breach, _continue_downstream, _course_hold,
                                      _direction_codes, _drainable, _lake_entry, _move_to_land,
                                      _receivers, accumulate_many, carve_channels, open_waters,
                                      outlet_sills, world_lakes)
    from .regional_refinement_hydrology import _downstream_order, priority_flood
    shape = window.shape
    cell_km = window.cell_km
    f = window.factor
    m = crop.margin
    fields = crop.fields
    z = np.asarray(ground["elevation"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool) & window.reached
    row, col = crop.cell_of(window.lat, window.lon)
    footprint = fields.get("sealed_runoff_mask")
    paved = (np.zeros_like(land) if footprint is None else
             np.asarray(footprint, dtype=bool)[row, col] & land)
    may = surveyed = None
    if earth:
        from .earth_region_ground import lake_ground, pond_ground
        surveyed = pond_ground(window, earth)
        z, may = lake_ground(z, land, window, crop, earth, float(getattr(cfg, "sea_level_m", 0.0)))
    lake, level, lake_id = world_lakes(window, crop, z, land & ~paved, may)
    flowing = land & ~lake & ~paved
    # The step above's rivers, cell by cell (its own grid, with the ring).
    above_land = np.asarray(fields["land"], dtype=bool)
    rivers_above = np.asarray(fields["is_river"], dtype=bool) & above_land
    area_above = np.where(rivers_above, np.asarray(fields["drainage_km2"], dtype=float), 0.0)
    down = np.asarray(fields["channel_receiver"], dtype=np.int64).ravel()
    flat_rivers = rivers_above.ravel()
    feeding = flat_rivers & (down >= 0) & flat_rivers[np.maximum(down, 0)]
    upstream = np.bincount(down[feeding], weights=area_above.ravel()[feeding],
                           minlength=down.size)
    gain = np.maximum(area_above.ravel() - upstream, 0.0)
    # The corridors: the courses held deeper than all the window's relief.
    span = float(np.ptp(z[flowing])) if flowing.any() else 0.0
    courses = crop.with_fields({**fields, "drainage_km2": area_above})
    hold = _course_hold(window, courses, z, seed, relief=np.full(shape, span))
    corridor = flowing & (hold > 0.0)
    # Held alike across the valley's floor (CARRIED_ROOM_CELLS either side
    # of the course): there the fine ground chooses the river's line, round
    # a rise standing on the course rather than through it.
    import cv2
    room = 2 * CARRIED_ROOM_CELLS + 1
    floor_hold = cv2.dilate(hold.astype(np.float32), np.ones((room, room), np.uint8))
    hold = np.where(hold > 0.0, np.maximum(hold, floor_hold.astype(float)), 0.0)
    routing_z = np.where(corridor, z - hold, z)
    steps = [np.full(shape, math.hypot(dy * cell_km, dx * cell_km)) for dy, dx in OFFSETS]
    block = (row * crop.width + col).ravel()
    above_river = rivers_above.ravel()[block].reshape(shape)
    # Each river cell above adds its gain over its corridor cells.
    sharing = (corridor & above_river).ravel()
    count = np.bincount(block[sharing], minlength=down.size)
    local = np.where(sharing, gain[block] / np.maximum(count[block], 1), 0.0).reshape(shape)
    # A river entering the window brings its catchment, at the centre of the
    # cell it enters (on its corridor).
    inside = np.zeros(above_land.shape, dtype=bool)
    inside[m:inside.shape[0] - m, m:inside.shape[1] - m] = True
    entering = flat_rivers & ~inside.ravel() & (down >= 0) & inside.ravel()[np.maximum(down, 0)]
    inflow = np.zeros(shape)
    for source in np.flatnonzero(entering).tolist():
        r, c = divmod(int(down[source]), crop.width)
        y = min(max(int((r - m + 0.5) * f), 0), shape[0] - 1)
        x = min(max(int((c - m + 0.5) * f), 0), shape[1] - 1)
        inflow[y, x] += float(area_above.ravel()[source])
    inflow = _move_to_land(inflow, corridor, f)
    exits = (boundary["exits"] | course_exits(boundary.get("valleys") or (), shape)) & corridor
    may_enter = _lake_entry(crop, row, col)
    drainable = _drainable(lake_id, ~land | ~window.reached, may_enter)
    seeds = (np.any(drainable, axis=0) | exits) & corridor
    # A hollow on the held course is crossed along the corridor's floor
    # (floor_flood), and left by the one cut through its rim the course
    # holds: where the step above's river crosses a ridge the fine ground
    # stood across it, a narrow gorge falling as the river does.
    filled, flood_parent, flood_order = floor_flood(routing_z, corridor, seeds)
    routing = _breach(routing_z, corridor, filled, flood_parent, seeds)
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    surface = np.where(lake, level, sea_level)
    receiver = _receivers(routing, corridor, flood_parent, exits, steps, surface, drainable)
    (drainage,) = accumulate_many([np.where(corridor, local + inflow, 0.0)], receiver,
                                  _downstream_order(routing, flood_order), clamp=[False])
    receiver = np.where(corridor, receiver, -1)
    need = np.where(above_river, 0.5 * area_above.ravel()[block].reshape(shape), np.inf)
    # Every river cell above holds a river: at least the fine cell of its
    # own that gathers the most water (where its channel leaves it).
    gathered = np.where(corridor & above_river, drainage, -1.0).ravel()
    most = np.full(crop.height * crop.width, -1.0)
    np.maximum.at(most, block, gathered)
    outflow = corridor & above_river & (drainage > 0.0) \
        & (gathered.reshape(shape) >= most[block].reshape(shape))
    rivers = _continue_downstream(corridor & ((drainage >= need) | outflow), receiver, corridor)
    sill = outlet_sills(window, crop, z, land, lake, level, lake_id)
    # The small hollows in the carried rivers' corridors are filled, not cut
    # through (stream_ponds).
    rim = np.zeros(shape, dtype=bool)
    rim[[0, -1], :] = True
    rim[:, [0, -1]] = True
    leaving = (np.any(drainable, axis=0) | boundary["exits"] | rim) & flowing
    _pond, _level, _ids, fill = stream_ponds(window, z, flowing, rivers,
                                             priority_flood(z, flowing, leaving)[0], ponds=False)
    sill = np.fmax(sill, fill)
    if stream_km2 is not None:
        streams, stream_receiver, stream_drainage, stream_filled = own_streams(
            window, crop, z, flowing, rivers, boundary["exits"] & flowing, drainable,
            surface, stream_km2, seed, waters=open_waters(land, lake_id), sea_level=sea_level,
            carried=receiver)
        # A stream is never larger than the river it joins: that river's
        # catchment, the step above's, already holds the stream's ground.
        # Each stream cell's way down, jumped in doublings to the first cell
        # off the streams.
        flat_streams = streams.ravel()
        down = stream_receiver.ravel()
        cells = np.arange(flat_streams.size)
        jump = np.where(flat_streams & (down >= 0), down, cells)
        while True:
            further = jump[jump]
            if np.array_equal(further, jump):
                break
            jump = further
        join = jump
        joins_river = flat_streams & (join != cells) & rivers.ravel()[join]
        cap = np.where(joins_river, drainage.ravel()[join], np.inf).reshape(shape)
        receiver = np.where(streams, stream_receiver, receiver)
        drainage = np.where(streams, np.minimum(stream_drainage, cap), drainage)
        # The hollows they cross hold ponds or are filled, never cut through.
        pond, pond_level, pond_id, fill = stream_ponds(window, z, flowing, streams,
                                                       stream_filled, surveyed=surveyed)
        lake = lake | pond
        level = np.where(pond, pond_level, level)
        lake_id = np.where(pond, pond_id, lake_id)
        sill = np.where(pond, np.nan, np.fmax(sill, fill))
        rivers = (rivers | streams) & ~pond
    per_km2 = river_flow_per_km2(fields, rivers_above)[row, col]
    discharge = np.where(rivers, per_km2 * drainage, 0.0)
    # The channels cut into the ground as a simulated step's are, each cell
    # above keeping its mean (its depth by the mean flow: no peak is kept).
    water_level = np.where(land, np.where(lake, level, np.nan), sea_level)
    depth = np.where(rivers, np.clip(0.42 * np.maximum(discharge, 0.01) ** 0.30, 0.18, 45.0), 0.0)
    carved = carve_channels(z, rivers, receiver, depth, water_level, window, crop, land & ~lake,
                            sill=sill)
    return {"elevation": carved, "sealed_runoff_mask": paved,
            "is_river": rivers, "lake": lake, "lake_id": np.where(lake, lake_id, -1),
            "lake_depth_m": np.where(lake, level - z, 0.0),
            "flow_direction": np.where(rivers, _direction_codes(receiver, shape), -1),
            "drainage_km2": np.where(rivers, drainage, 0.0),
            "discharge_mean_m3s": discharge}


def river_flow_per_km2(fields: Mapping[str, np.ndarray], rivers: np.ndarray) -> np.ndarray:
    """The step above's flow per km² of catchment on its own ``rivers``,
    and off them the nearest river's: a fine river crossing a cell beside
    the river above (a bend cut across a corner) carries that river's water,
    not the cell's own (none on a procedural step, the local runoff of its
    slope on a simulated one)."""
    discharge = np.asarray(fields["discharge_mean_m3s"], dtype=float)
    catchment = np.asarray(fields["drainage_km2"], dtype=float)
    gauged = np.asarray(rivers, dtype=bool) & (catchment > 0.0)
    per_km2 = np.where(gauged, discharge / np.maximum(catchment, 1e-9), 0.0)
    return nearest_fill(per_km2, gauged)


def fjords_drawn_above(window: TileWindow) -> bool:
    """Whether the step above a tile drew the world's fjords already: its
    cells are no wider than the widest fjord
    (``regional_coasts.FJORD_WIDTH_KM``). A finer step then refines those
    fjords as ground and does not carve them again: carved afresh at every
    step, at fixed trough depths up valleys the step above holds as land,
    they drowned its rivers, left trough lines across its shallow sea and
    forced the land between them into spikes to keep its means."""
    from .regional_coasts import FJORD_WIDTH_KM
    return window.cell_km * window.factor <= FJORD_WIDTH_KM[1]


def _owned(window: TileWindow) -> np.ndarray:
    """The cells a finer tile stores: its square core, on the frame."""
    owned = np.zeros(window.shape, dtype=bool)
    owned[window.core_slices()] = True
    return owned & window.inside


def _water_tile(task: Mapping[str, Any], window: TileWindow, started: float) -> Dict[str, Any]:
    """Route one simulated tile's water on the ground every tile of its step
    stored, with the step above at the window's edge: the continent tiles'
    water pass (world/continent_generation.py ``_run_water``)."""
    from .config import load_saved_config
    from .continent_generation import _run_water
    crop = water_crop(task, window)
    cfg, _report = load_saved_config(task["config"])
    timings = {"window": round(time.perf_counter() - started, 4)}
    return _run_water(task, window, crop, _owned(window), cfg, started, timings)


#: Fields a finer simulated step keeps at full precision; the rest of its
#: real-valued fields fit half precision (temperatures to a hundredth of a
#: degree, rain and runoff to a millimetre or two, distances to a few km).
FULL_PRECISION = ("elevation",)


def nested_types() -> Dict[str, Any]:
    """What a finer simulated step's ground archive keeps, and its types
    (its water archive keeps the continent tiles' water types)."""
    from .continent_generation import ground_fields
    return {name: (np.float16 if dtype == np.float32 and name not in FULL_PRECISION else dtype)
            for name, dtype in ground_fields().items()}


def pack_heights(z: np.ndarray, owned: np.ndarray) -> Dict[str, np.ndarray]:
    """Heights as 16-bit steps of the stored cells' own range."""
    stored = np.asarray(z, dtype=np.float64)[owned]
    low = float(stored.min()) if stored.size else 0.0
    high = float(stored.max()) if stored.size else 0.0
    step = max((high - low) / HEIGHT_STEPS, HEIGHT_STEP_MIN_M)
    q = np.where(owned, np.rint((np.asarray(z, dtype=np.float64) - low) / step), 0.0)
    return {"elevation_q": np.clip(q, 0, HEIGHT_STEPS).astype(np.uint16),
            "elevation_offset": np.array([low], dtype=np.float64),
            "elevation_step": np.array([step], dtype=np.float64)}


def run_nested_tile(task: Mapping[str, Any]) -> Dict[str, Any]:
    """Survey, build or route the water of one tile of a finer step
    (``task["mode"]``)."""
    from .allocator import release_freed_blocks
    from .config import load_saved_config
    from .continent_climate import tile_climate
    from .continent_generation import (SURVEY_BINS, _peak_rss_bytes, detail_bytes, owned_fields,
                                       write_archive)
    from .continent_terrain import survey_power, tile_ground
    from .frames import LAEAFrame
    # The tile this worker built before is freed: its blocks are handed back
    # (world/allocator.py), or a worker's peak climbs with every tile it builds.
    release_freed_blocks()
    started = time.perf_counter()
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    if task["mode"] == "water":
        return _water_tile(task, window, started)
    kind = task["kind"]
    world = _world_crop(task)
    fields = _world_fields(world, window.coarse_lat, window.coarse_lon)
    fields.update(_parent_window(task, window, task["parent"]["names"]))
    fields["land"] = np.asarray(fields["land"], dtype=bool)
    if fjords_drawn_above(window):
        fields.pop("fjord_density", None)
    _seasonal_names(fields)
    cfg, _report = load_saved_config(task["config"])
    # The strokes that keep their footprint are laid whole on ground built
    # from the step above with their mean over its cells taken out.
    fields, edits, held = footprint_above(window, fields, task.get("edits") or [],
                                          float(getattr(cfg, "sea_level_m", 0.0)),
                                          cfg.gravity)
    crop = LevelCrop(window, fields)
    sq = window.core_slices()
    owned = _owned(window)
    shape = window.shape
    # The step above's water: its rivers as corridors, its exits and inflows.
    above_water = water_crop(task, window)
    boundary = level_boundary(window, above_water, seed=task["seed"],
                              sea_level=float(getattr(cfg, "sea_level_m", 0.0)))
    timings: Dict[str, float] = {"window": round(time.perf_counter() - started, 4)}
    if task["mode"] == "survey":
        power = survey_power(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                             owned=owned, boundary=boundary, edits=edits)
        counts, _edges = np.histogram(power, bins=SURVEY_BINS)
        # The tile's relief, the erosion's yardstick at this step: the spread
        # of the land heights above under its core.
        f_ = window.factor
        core = (slice(sq[0].start // f_, sq[0].stop // f_), slice(sq[1].start // f_,
                                                                   sq[1].stop // f_))
        above = np.asarray(fields["elevation"], dtype=float)[core]
        on_land = above[np.asarray(fields["land"], dtype=bool)[core]]
        relief = (float(np.percentile(on_land, 97) - np.percentile(on_land, 3))
                  if on_land.size >= 4 else None)
        return {"id": task["tile"]["id"], "counts": counts.astype(np.int64),
                "below": int((power < SURVEY_BINS[0]).sum()), "relief_m": relief,
                "seconds": round(time.perf_counter() - started, 3)}
    # The strokes painted on the region reaching the tile are laid on its
    # ground before the erosion: whole where they keep their footprint, each
    # cell of the step above kept to its mean (``held`` put back); the others
    # less their mean over each cell of the step above, which already holds
    # it (world/continent_sculpt.py lay_on).
    ground = tile_ground(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                         timings=timings, boundary=boundary, fjords_in_band=True,
                         drawing=task.get("drawing"), edits=edits, held_means=held,
                         crisp_edges=task.get("crisp_edges"), landforms=task.get("landforms"))
    arrays: Dict[str, np.ndarray] = {
        "owned": owned,
        "window": np.array([window.row0, window.row1, window.col0, window.col1,
                            window.factor], dtype=np.int64),
        "detail": detail_bytes(task["detail"])}
    if kind == "simulated":
        clock = time.perf_counter()
        geology = inherit_geology(window, crop, ground)
        if task.get("edits"):
            # A moved island keeps its own rocks (world/region_island_moves.py).
            from .region_island_moves import lay_rocks
            lay_rocks(task["edits"], window.lat, window.lon, ground["land"], geology)
        release_freed_blocks()
        timings["geology"] = round(time.perf_counter() - clock, 4)
        clock = time.perf_counter()
        climate = tile_climate(window, crop, ground, cfg, season_samples=task["season_samples"],
                               weights=task["season_weights"])
        release_freed_blocks()
        timings["climate"] = round(time.perf_counter() - clock, 4)
        # Its water is routed once every tile of the step is built (mode
        # "water"), on the ground they all stored.
        merged = {**ground, **geology, **climate}
        arrays.update(owned_fields(merged, nested_types(), owned))
    else:
        clock = time.perf_counter()
        water_ground, space = ground, None
        if "_airless" in world.fields:
            # A ring's strip beyond its field holds no water: the air's
            # rivers end at the field (world/continent_hydrology.py).
            space = np.asarray(world.fields["_airless"], dtype=bool)[
                world.cell_of(window.lat, window.lon)]
            water_ground = {**ground, "land": np.asarray(ground["land"], dtype=bool) & ~space}
        carried = carry_water(window, above_water, water_ground, boundary, cfg, task["seed"],
                              stream_km2=own_stream_km2(cfg, task["parent"].get("factor"),
                                                        window),
                              earth=task.get("drawing"))
        if space is not None and space.any():
            # Nor a corridor carried down from a cell above astride the field.
            for name in ("is_river", "lake", "discharge_mean_m3s", "drainage_km2",
                         "lake_depth_m"):
                carried[name] = np.where(space, np.zeros((), np.asarray(carried[name]).dtype),
                                         carried[name])
            carried["lake_id"] = np.where(space, -1, carried["lake_id"])
        if task.get("drawing"):
            # A region's drawn rivers and lakes are where the author drew them.
            from .region_drawing import hold_water
            hold_water(carried, task["drawing"], window, ground["land"],
                       float(getattr(cfg, "sea_level_m", 0.0)))
        timings["water"] = round(time.perf_counter() - clock, 4)
        # The heights with the carried rivers' channels cut in.
        arrays.update(pack_heights(carried["elevation"], owned))
        merged = {**ground, **carried}
        for name, dtype in {**PROCEDURAL_FIELDS, **CARRIED_FIELDS}.items():
            if name == "elevation":
                continue
            value = np.asarray(merged[name]).astype(dtype)
            arrays[name] = np.where(owned, value, np.zeros((), dtype=dtype)).astype(dtype)
    clock = time.perf_counter()
    digest = write_archive(task["path"], arrays)
    timings["write"] = round(time.perf_counter() - clock, 4)
    land = owned & ground["land"]
    return {"id": task["tile"]["id"], "digest": digest,
            "bytes": os.path.getsize(task["path"]), "cells": int(owned.sum()),
            "land_cells": int(land.sum()), "solved_cells": int(shape[0] * shape[1]),
            "seconds": round(time.perf_counter() - started, 3), "timings": timings,
            "peak_rss_bytes": _peak_rss_bytes()}


def tile_relief(results: Sequence[Mapping[str, Any]]) -> float:
    """A step's erosion relief: the median of its surveyed tiles' own."""
    values = sorted(float(r["relief_m"]) for r in results if r.get("relief_m") is not None)
    if not values:
        return 0.0
    middle = len(values) // 2
    value = values[middle] if len(values) % 2 else 0.5 * (values[middle - 1] + values[middle])
    return round(max(value, 0.0), 6)


def survey_sample(tiles: Sequence[Mapping[str, Any]], count: int) -> list:
    """At most ``count`` tiles, evenly through the listing (always the same)."""
    tiles = list(tiles)
    if len(tiles) <= count:
        return tiles
    picks = sorted({int(math.floor((k + 0.5) * len(tiles) / count)) for k in range(count)})
    return [tiles[k] for k in picks]


# ---------------------------------------------------------------------------
# A procedural step's rivers across its tiles' seams
# ---------------------------------------------------------------------------

#: A river ending on dry land this many cells or fewer from a seam between
#: two tiles is carried on to water.
SEAM_REACH_CELLS = 3
#: How far, in cells, a river carried across a seam may look for water.
SEAM_SEARCH_CELLS = 48
#: A river of the next tile starting with no river above it and at least
#: this share of a seam end's catchment (and at most its inverse) is taken
#: for that tile's copy of the same river.
SEAM_COPY_SHARE = 0.5
#: The water a seam's rivers are read in (with the ground), and rewritten.
SEAM_FIELDS = ("is_river", "flow_direction", "drainage_km2", "discharge_mean_m3s")


def seam_lines(tiles: Sequence[Mapping[str, Any]]) -> tuple:
    """The rows and the columns where one tile's core meets the next's."""
    rows = sorted({int(t["core"][0]) for t in tiles if int(t["core"][0]) > 0})
    cols = sorted({int(t["core"][2]) for t in tiles if int(t["core"][2]) > 0})
    return rows, cols


def _way_to_water(start: int, water: np.ndarray, passable: np.ndarray, z: np.ndarray,
                  width: int, limit: int) -> list:
    """The cells from ``start`` to the first ``water`` cell, the way water
    spilling from ``start`` would take (lowest pass first, as a priority
    flood fills), over ``passable`` cells within ``limit`` cells of it; the
    water cell last. Empty when none is in reach."""
    import heapq
    from .continent_hydrology import OFFSETS
    height = z.size // width
    r0, c0 = divmod(start, width)
    parent = {start: -1}
    heap = [(float(z[start]), 0, start)]
    count = 0
    while heap:
        level, _n, cell = heapq.heappop(heap)
        if water[cell]:
            path = [cell]
            while parent[path[-1]] >= 0:
                path.append(parent[path[-1]])
            return path[::-1]
        r, c = divmod(cell, width)
        for dy, dx in OFFSETS:
            rr, cc = r + dy, c + dx
            if not (0 <= rr < height and 0 <= cc < width):
                continue
            if max(abs(rr - r0), abs(cc - c0)) > limit:
                continue
            nb = rr * width + cc
            if nb in parent or not (passable[nb] or water[nb]):
                continue
            parent[nb] = cell
            count += 1
            heapq.heappush(heap, (max(level, float(z[nb])), count, nb))
    return []


def _upstream(cell: int, receiver: np.ndarray, river: np.ndarray) -> set:
    """The river cells whose water reaches ``cell``, and it."""
    feeders: Dict[int, list] = {}
    for source in np.flatnonzero(river & (receiver >= 0)).tolist():
        feeders.setdefault(int(receiver[source]), []).append(source)
    seen = {cell}
    todo = [cell]
    while todo:
        for source in feeders.get(todo.pop(), ()):
            if source not in seen:
                seen.add(source)
                todo.append(source)
    return seen


def _close_strip(fields: Dict[str, np.ndarray], known: np.ndarray, near: np.ndarray) -> dict:
    """Carry on every river of a strip across a seam that ends on dry land
    by its cells ``near`` the seam: to the sea, a lake or another river (not
    its own), the way water would spill. Changes ``fields`` in place and
    marks the cells it made river in ``fields["_changed"]``."""
    from .continent_hydrology import OFFSETS, _frame_receivers
    shape = known.shape
    width = shape[1]
    river = (np.asarray(fields["is_river"], dtype=bool) & known).ravel()
    land = (np.asarray(fields["land"], dtype=bool) & known).ravel()
    lake = (np.asarray(fields["lake"], dtype=bool) & known).ravel()
    sea = (known & ~np.asarray(fields["land"], dtype=bool)).ravel()
    code = np.where(river.reshape(shape), fields["flow_direction"], -1)
    receiver, _off = _frame_receivers(code)
    z = np.asarray(fields["elevation"], dtype=float).ravel()
    target = np.maximum(receiver, 0)
    dry = river & (receiver >= 0) & land[target] & ~lake[target] & ~river[target]
    ends = np.flatnonzero(dry & near.ravel())
    offsets = {o: k for k, o in enumerate(OFFSETS)}
    flat = {name: np.asarray(fields[name]).ravel().copy() for name in SEAM_FIELDS}
    report = {"ends": int(ends.size), "closed": 0, "cells": 0}
    changed = np.zeros(river.size, dtype=bool)
    for end in ends.tolist():
        start = int(receiver[end])
        if river[start]:
            continue                 # an earlier river was carried through it
        own = np.zeros(river.size, dtype=bool)
        own[list(_upstream(end, receiver, river))] = True
        area = float(flat["drainage_km2"][end])
        flow = float(flat["discharge_mean_m3s"][end])
        # The next tile routed the same river from its own window's edge: a
        # river there that starts with no river above it but with about this
        # catchment is its copy, and is joined at its head, so the next step
        # does not count the catchment twice. Else any water will do.
        fed = np.bincount(receiver[river & (receiver >= 0)], minlength=river.size) > 0
        drainage = np.asarray(flat["drainage_km2"], dtype=float)
        copy = river & ~own & ~fed & (drainage >= SEAM_COPY_SHARE * area) \
            & (drainage <= area / SEAM_COPY_SHARE)
        passable = land & ~lake & ~river
        path = _way_to_water(start, copy, passable, z, width, SEAM_SEARCH_CELLS) \
            if copy.any() else []
        if not path:
            water = sea | lake | (river & ~own)
            path = _way_to_water(start, water, passable, z, width, SEAM_SEARCH_CELLS)
        if not path:
            continue
        for here, there in zip(path[:-1], path[1:]):
            r, c = divmod(here, width)
            rr, cc = divmod(there, width)
            flat["is_river"][here] = True
            flat["flow_direction"][here] = offsets[(rr - r, cc - c)]
            flat["drainage_km2"][here] = max(float(flat["drainage_km2"][here]), area)
            flat["discharge_mean_m3s"][here] = max(float(flat["discharge_mean_m3s"][here]), flow)
            river[here] = True
            receiver[here] = there
            changed[here] = True
        report["closed"] += 1
        report["cells"] += len(path) - 1
    for name in SEAM_FIELDS:
        fields[name] = flat[name].reshape(shape)
    fields["_changed"] = changed.reshape(shape)
    return report


def _write_cells(tiles: Sequence[Mapping[str, Any]], bounds: Sequence[int],
                 fields: Mapping[str, np.ndarray], changed: np.ndarray) -> Dict[str, str]:
    """Write the ``changed`` cells of a strip (frame rows and columns
    ``bounds``) back into the tiles storing them; returns their new
    digests."""
    from .continent_generation import read_tile, write_archive
    r0, _r1, c0, _c1 = (int(v) for v in bounds)
    rows, cols = np.nonzero(changed)
    rows, cols = rows + r0, cols + c0
    out = {}
    for tile in tiles:
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["core"])
        mine = (rows >= tr0) & (rows < tr1) & (cols >= tc0) & (cols < tc1)
        if not mine.any():
            continue
        arrays = read_tile(tile["path"])
        wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
        local = (rows[mine] - wr0, cols[mine] - wc0)
        strip = (rows[mine] - r0, cols[mine] - c0)
        for name in SEAM_FIELDS:
            arrays[name][local] = np.asarray(fields[name])[strip].astype(arrays[name].dtype)
        out[tile["id"]] = write_archive(tile["path"], arrays)
    return out


def close_river_seams(tiles: Sequence[Mapping[str, Any]], frame_shape: Sequence[int],
                      airless: Optional[Callable[[Sequence[int]], Optional[np.ndarray]]] = None
                      ) -> dict:
    """Join a procedural step's rivers across its tiles' seams, once every
    tile is built.

    Each procedural tile routes its rivers in its own window, so where a
    river crosses from one tile's core into the next, the two may have
    taken it across a cell apart, and the first tile's river then ends on
    the next tile's dry land. A strip :data:`SEAM_SEARCH_CELLS` cells either
    side of every seam is read from the stored tiles; each such end is
    carried on the way water would spill from it, to the sea, a lake or
    another river, and the tiles storing the new river cells are written
    again. ``tiles`` are as ``read_window`` reads them, with each one's
    ``core``. ``airless(bounds)`` gives a ring's strip beyond its field
    over a window (world/ringworld.py ``frame_airless``): a river ends at
    the field as at the sea. Returns what was done and the rewritten tiles'
    digests."""
    height, width = (int(v) for v in frame_shape)
    rows, cols = seam_lines(tiles)
    names = ("elevation", "land", "lake", *SEAM_FIELDS)
    span = SEAM_SEARCH_CELLS
    report = {"ends": 0, "closed": 0, "cells": 0}
    rewritten: Dict[str, str] = {}
    strips = [((max(r - span, 0), min(r + span, height), 0, width), r - max(r - span, 0), 0)
              for r in rows]
    strips += [((0, height, max(c - span, 0), min(c + span, width)), c - max(c - span, 0), 1)
               for c in cols]
    for bounds, line, axis in strips:
        fields, known = read_window(tiles, bounds, names)
        if not known.any() or "is_river" not in fields:
            continue
        space = airless(bounds) if airless is not None else None
        if space is not None:
            fields["land"] = np.asarray(fields["land"], dtype=bool) & ~space
        near = np.zeros(known.shape, dtype=bool)
        band = slice(max(line - SEAM_REACH_CELLS - 1, 0), line + SEAM_REACH_CELLS)
        if axis == 0:
            near[band, :] = True
        else:
            near[:, band] = True
        done = _close_strip(fields, known, near)
        for key in report:
            report[key] += done[key]
        if fields["_changed"].any():
            rewritten.update(_write_cells(tiles, bounds, fields, fields["_changed"]))
    return {**report, "rewritten": rewritten}


# ---------------------------------------------------------------------------
# A step's reach graph
# ---------------------------------------------------------------------------

def _tile_arrays(tile: Mapping[str, Any], names: Sequence[str]) -> Dict[str, np.ndarray]:
    """``names`` from a tile's archive and its water archive's (a simulated
    step keeps its rivers there), with its ``window`` and ``owned``."""
    from .continent_generation import read_tile
    out: Dict[str, np.ndarray] = {}
    for path in (tile["path"], tile.get("water")):
        if path and os.path.isfile(path):
            for name, value in read_tile(path, names).items():
                out.setdefault(name, value)
    return out


def _receiver_kinds(tiles, rows, cols) -> np.ndarray:
    """What each frame cell (``rows``, ``cols``) is, by the tile storing it:
    0 dry land, 1 lake, 2 sea, -1 stored by none."""
    kind = np.full(rows.size, -1)
    for tile in tiles:
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["core"])
        mine = (rows >= tr0) & (rows < tr1) & (cols >= tc0) & (cols < tc1)
        if not mine.any():
            continue
        arrays = _tile_arrays(tile, ("land", "lake"))
        if "land" not in arrays:
            continue
        wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
        lr, lc = rows[mine] - wr0, cols[mine] - wc0
        land = arrays["land"][lr, lc]
        lake = arrays["lake"][lr, lc] if "lake" in arrays else np.zeros(lr.size, dtype=bool)
        kind[np.flatnonzero(mine)] = np.where(~arrays["owned"][lr, lc], -1,
                                              np.where(~land, 2, np.where(lake, 1, 0)))
    return kind


def _lake_sources(tiles, rows, cols, height: int, width: int) -> np.ndarray:
    """For each frame cell (``rows``, ``cols``), the lake cell beside it
    whose water runs straight into it (frame index, -1 none), one across an
    edge before one across a corner (``continent_hydrology.lake_sources``)."""
    from .continent_hydrology import OFFSETS
    found = np.full(rows.size, -1, dtype=np.int64)
    ranked = sorted(range(len(OFFSETS)), key=lambda k: (bool(OFFSETS[k][0] and OFFSETS[k][1]), k))
    for tile in tiles:
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["core"])
        arrays = None
        for k in ranked:
            dy, dx = OFFSETS[k]
            nr, nc = rows + dy, cols + dx
            mine = ((found < 0) & (nr >= max(tr0, 0)) & (nr < min(tr1, height))
                    & (nc >= max(tc0, 0)) & (nc < min(tc1, width)))
            if not mine.any():
                continue
            if arrays is None:
                arrays = _tile_arrays(tile, ("lake", "flow_direction"))
            if "lake" not in arrays or "flow_direction" not in arrays:
                break
            wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
            at = np.flatnonzero(mine)
            lr, lc = nr[at] - wr0, nc[at] - wc0
            back = OFFSETS.index((-dy, -dx))
            into = (arrays["owned"][lr, lc] & arrays["lake"][lr, lc]
                    & (arrays["flow_direction"][lr, lc] == back))
            found[at[into]] = nr[at[into]] * width + nc[at[into]]
    return found


def _strahler(downstream: Sequence[int]) -> list:
    """Each reach's Strahler order, from its heads down."""
    feeding: Dict[int, list] = {}
    for k, d in enumerate(downstream):
        if d >= 0:
            feeding.setdefault(d, []).append(k)
    order = [0] * len(downstream)
    waiting = [len(feeding.get(k, ())) for k in range(len(downstream))]
    todo = [k for k, n in enumerate(waiting) if n == 0]
    while todo:
        k = todo.pop()
        incoming = [order[j] for j in feeding.get(k, ())]
        top = max(incoming, default=0)
        order[k] = max(1, top + 1 if incoming.count(top) >= 2 else top)
        d = downstream[k]
        if d >= 0:
            waiting[d] -= 1
            if waiting[d] == 0:
                todo.append(d)
    return order


def trace_reaches(tiles: Sequence[Mapping[str, Any]], frame) -> tuple:
    """A step's rivers as reaches, in the continent's reach graph's shape
    (``continent_hydrology.reach_graph``), read tile by tile from the river
    cells alone, since a region's finest step can be far too large to hold
    whole: each reach a polyline of its cells' centres on the plane (km)
    from a head or junction to the next junction, or to where its water
    leaves the rivers (the sea, a lake, dry land, a sink or the frame's
    edge), with its downstream reach, Strahler order, discharge and
    catchment. ``tiles`` are as ``read_window`` reads them, with each one's
    ``core``. Returns the arrays and a summary of counts, which says how
    many rivers end on dry land at a seam between tiles."""
    from .continent_hydrology import OFFSETS, REACH_ENDS
    height, width = int(frame.h), int(frame.w)
    dy = np.array([o[0] for o in OFFSETS] + [0])
    dx = np.array([o[1] for o in OFFSETS] + [0])
    cells, codes, areas, flows, owners = [], [], [], [], []
    for k, tile in enumerate(tiles):
        arrays = _tile_arrays(tile, ("is_river", "flow_direction", "drainage_km2",
                                     "discharge_mean_m3s"))
        if "is_river" not in arrays:
            continue
        wr0, _wr1, wc0, _wc1, _f = (int(v) for v in arrays["window"])
        rows, cols = np.nonzero(arrays["owned"] & arrays["is_river"])
        cells.append((rows + wr0).astype(np.int64) * width + cols + wc0)
        codes.append(arrays["flow_direction"][rows, cols].astype(np.int64))
        areas.append(arrays["drainage_km2"][rows, cols].astype(float))
        flows.append(arrays["discharge_mean_m3s"][rows, cols].astype(float))
        owners.append(np.full(rows.size, k))
    flat = np.concatenate(cells) if cells else np.zeros(0, dtype=np.int64)
    order = np.argsort(flat, kind="stable")
    flat = flat[order]
    code = (np.concatenate(codes) if cells else np.zeros(0, dtype=np.int64))[order]
    area = (np.concatenate(areas) if cells else np.zeros(0))[order]
    flow = (np.concatenate(flows) if cells else np.zeros(0))[order]
    owner = (np.concatenate(owners) if cells else np.zeros(0, dtype=np.int64))[order]
    count = flat.size
    rows, cols = np.divmod(flat, width)
    tr, tc = rows + dy[code], cols + dx[code]
    on_frame = (code >= 0) & (tr >= 0) & (tr < height) & (tc >= 0) & (tc < width)
    target = np.where(on_frame, tr * width + tc, -1)
    at = np.minimum(np.searchsorted(flat, np.maximum(target, 0)), max(count - 1, 0))
    to_river = on_frame & (flat[at] == target) if count else on_frame
    down = np.where(to_river, at, -1)
    kind = np.full(count, -1)
    outside = np.flatnonzero(on_frame & ~to_river)
    kind[outside] = _receiver_kinds(tiles, tr[outside], tc[outside])
    landing = np.full(count, -1)
    for k, tile in enumerate(tiles):
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["core"])
        landing[outside[(tr[outside] >= tr0) & (tr[outside] < tr1)
                        & (tc[outside] >= tc0) & (tc[outside] < tc1)]] = k
    upstream = np.bincount(down[down >= 0], minlength=count)
    starts = np.flatnonzero(upstream != 1)
    # A river leaving a lake begins on it, as one entering a lake ends on
    # it; a lake draining into a junction, or into a river part-way along,
    # drains by a reach of its own.
    sources = dict(zip(starts.tolist(), _lake_sources(tiles, rows[starts], cols[starts],
                                                      height, width).tolist()))
    x_km = frame.x_min_km + (cols + 0.5) * frame.cell_km
    y_km = frame.y_max_km - (rows + 0.5) * frame.cell_km
    tx_km = frame.x_min_km + (tc + 0.5) * frame.cell_km
    ty_km = frame.y_max_km - (tr + 0.5) * frame.cell_km
    points: list = []
    reach_start, reach_count, reach_end, reach_q, reach_a = [], [], [], [], []
    first, last = [], []
    ends = {name: 0 for name in REACH_ENDS}
    at_seam = 0
    cycles = 0
    visited = np.zeros(count, dtype=bool)
    # The reach each cell below a reach's first lies on.
    along = np.full(count, -1, dtype=np.int64)
    for start in starts.tolist():
        path = [start]
        cursor = start
        while True:
            visited[cursor] = True
            nxt = int(down[cursor])
            if nxt < 0:
                if code[cursor] < 0:
                    end = "sink"
                elif not on_frame[cursor]:
                    end = "edge"
                else:
                    end = ("edge", "land", "lake", "sea")[int(kind[cursor]) + 1]
                if end == "land" and landing[cursor] != owner[cursor]:
                    at_seam += 1
                break
            if upstream[nxt] != 1:
                path.append(nxt)           # the junction closes this reach
                end = "junction"
                break
            if visited[nxt]:
                cycles += 1
                end = "sink"
                break
            path.append(nxt)
            cursor = nxt
        ends[end] += 1
        reach_start.append(len(points))
        if not upstream[start] and sources.get(start, -1) >= 0:
            sr, sc = divmod(sources[start], width)
            points.append((frame.x_min_km + (sc + 0.5) * frame.cell_km,
                           frame.y_max_km - (sr + 0.5) * frame.cell_km))
        points.extend(zip(x_km[path].tolist(), y_km[path].tolist()))
        if end in ("sea", "lake"):
            points.append((float(tx_km[path[-1]]), float(ty_km[path[-1]])))
        own = path[:-1] if end == "junction" and len(path) > 1 else path
        reach_count.append(len(points) - reach_start[-1])
        reach_end.append(REACH_ENDS[end])
        reach_q.append(float(flow[own[-1]]))
        reach_a.append(float(area[own[-1]]))
        first.append(path[0])
        last.append(path[-1])
        tail = np.asarray(path[1:], dtype=np.int64)
        along[tail[along[tail] < 0]] = len(first) - 1
    by_first = {cell: k for k, cell in enumerate(first)}
    downstream = [by_first.get(tail, -1) if end == REACH_ENDS["junction"] else -1
                  for tail, end in zip(last, reach_end)]
    # A lake whose water runs straight into a junction other rivers feed
    # drains by a reach of its own from the lake to the junction, after the
    # rest so none of them changes (``continent_hydrology.reach_graph``).
    # Its water is what the junction gathers beyond its feeders.
    joined = [start for start in starts.tolist() if upstream[start] and sources.get(start, -1) >= 0]
    feeders: Dict[int, list] = {}
    for k, below in enumerate(downstream):
        feeders.setdefault(below, []).append(k)
    for start in joined:
        trunk = by_first[start]
        sr, sc = divmod(sources[start], width)
        reach_start.append(len(points))
        points.append((frame.x_min_km + (sc + 0.5) * frame.cell_km,
                       frame.y_max_km - (sr + 0.5) * frame.cell_km))
        points.append((float(x_km[start]), float(y_km[start])))
        reach_count.append(2)
        reach_end.append(REACH_ENDS["junction"])
        fed = feeders.get(trunk, [])
        reach_q.append(max(float(flow[start]) - sum(reach_q[k] for k in fed), 0.0))
        reach_a.append(max(float(area[start]) - sum(reach_a[k] for k in fed), 0.0))
        downstream.append(trunk)
        ends["junction"] += 1
    # A lake whose water runs into a river part-way along a reach drains by
    # a reach of its own on to that river's cell, after the rest again; its
    # water is what the river gathers there beyond the cell above.
    middle = np.flatnonzero((upstream == 1) & (along >= 0))
    lakes = _lake_sources(tiles, rows[middle], cols[middle], height, width)
    above = np.full(count, -1, dtype=np.int64)
    fed = np.flatnonzero(down >= 0)
    above[down[fed]] = fed
    for cell, lake_cell in zip(middle[lakes >= 0].tolist(), lakes[lakes >= 0].tolist()):
        sr, sc = divmod(lake_cell, width)
        reach_start.append(len(points))
        points.append((frame.x_min_km + (sc + 0.5) * frame.cell_km,
                       frame.y_max_km - (sr + 0.5) * frame.cell_km))
        points.append((float(x_km[cell]), float(y_km[cell])))
        reach_count.append(2)
        reach_end.append(REACH_ENDS["junction"])
        upper = int(above[cell])
        reach_q.append(max(float(flow[cell]) - (float(flow[upper]) if upper >= 0 else 0.0), 0.0))
        reach_a.append(max(float(area[cell]) - (float(area[upper]) if upper >= 0 else 0.0), 0.0))
        downstream.append(int(along[cell]))
        ends["junction"] += 1
    arrays = {
        "points_km": np.asarray(points, dtype=np.float32).reshape(-1, 2),
        "reach_start": np.asarray(reach_start, dtype=np.int64),
        "reach_count": np.asarray(reach_count, dtype=np.int32),
        "reach_downstream": np.asarray(downstream, dtype=np.int32),
        "reach_order": np.asarray(_strahler(downstream), dtype=np.int8),
        "reach_discharge_m3s": np.asarray(reach_q, dtype=np.float32),
        "reach_drainage_km2": np.asarray(reach_a, dtype=np.float32),
        "reach_end": np.asarray(reach_end, dtype=np.int8),
    }
    summary = {"reaches": len(reach_start), "river_cells": int(count), "ends": ends,
               "ends_on_land_at_tile_edge": int(at_seam),
               "river_cells_off_the_graph": int((~visited).sum()), "cycles": int(cycles)}
    return arrays, summary
