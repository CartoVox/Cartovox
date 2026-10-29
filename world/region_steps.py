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
* **Water.** A finer step's water leaves its window at the window's rim and
  at the sea; the world's rivers are already cut into the step above. The
  rivers of the finer ground are phase C4's (:func:`routing_hook`).
* **Simulated steps** (down to about 1 km a cell) solve the climate on
  their ground, as a continent tile does; their geology is the step above's,
  read at each fine cell, with the slope measured afresh.
* **Procedural steps** keep their ground only: heights as 16-bit steps of
  the tile's own range (a few millimetres to a few centimetres), the land
  and the coast forms. Their climate is read from the finest simulated step
  when asked (world/region_generation.py ``level_fields``).

A tile is a pure function of the step above, the world and its seed, so
tiles build in any order on any number of workers to the same bytes.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, Mapping, Sequence

import numpy as np

from .continent_tiles import TileWindow, WorldCrop

#: The world's fields a finer step reads at each parent cell.
WORLD_NEAREST = ("biome_id", "lake", "salt_pan", "substrate_permeability")
WORLD_SMOOTH_PREFIXES = ("_season_", "wind_")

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
#: Heights are kept as this many steps of each tile's own range.
HEIGHT_STEPS = 65534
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


def world_names(kind: str) -> tuple:
    """The world's fields a finer step reads at each parent cell: the coast's
    character and the ground's, and for a simulated step the seasons' winds."""
    from .continent_climate import SEASONS
    from .regional_coasts import COAST_FIELDS
    names = [*WORLD_NEAREST, *COAST_FIELDS]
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
    (``window.coarse_shape``). Points are read on the plane: the window's
    fine cells and block centres exactly, any other latitude and longitude
    through the projection.
    """

    def __init__(self, window: TileWindow, fields: Mapping[str, np.ndarray]):
        self.window = window
        self.factor = int(window.factor)
        rows, cols = window.coarse_shape
        self.height, self.width = rows, cols
        self.radius_km = float(window.frame.radius_km)
        self.row0, self.row1 = 0, rows
        self.col0, self.ncols = 0, cols
        self.full = False
        self.fields = dict(fields)
        self.rows = np.arange(rows)
        self.cols = np.arange(cols)
        self.dlat = self.dlon = None
        self.cell_km = float(window.cell_km) * self.factor
        f = self.factor
        fine_rows, fine_cols = window.shape
        self._fine = (np.broadcast_to(((np.arange(fine_rows) + 0.5) / f - 0.5)[:, None],
                                      window.shape),
                      np.broadcast_to(((np.arange(fine_cols) + 0.5) / f - 0.5)[None, :],
                                      window.shape))
        self._blocks = (np.broadcast_to(np.arange(rows, dtype=float)[:, None], (rows, cols)),
                        np.broadcast_to(np.arange(cols, dtype=float)[None, :], (rows, cols)))

    def local(self, lat, lon):
        if lat is self.window.lat:
            return self._fine
        if lat is self.window.coarse_lat:
            return self._blocks
        frame = self.window.frame
        x, y = frame.forward_km(lat, lon)
        fy = (frame.y_max_km - y) / self.cell_km - 0.5 - self.window.row0 / self.factor
        fx = (x - frame.x_min_km) / self.cell_km - 0.5 - self.window.col0 / self.factor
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


def read_window(tiles: Sequence[Mapping[str, Any]], bounds: Sequence[int],
                names: Sequence[str]) -> tuple:
    """Fields ``names`` over the frame's rows and columns ``bounds``
    (``[r0, r1, c0, c1]``, which may reach past the frame), stitched from the
    stored cells of ``tiles`` (each with its ``path`` and its window's
    ``bounds``). Returns the arrays and which cells some tile stores."""
    r0, r1, c0, c1 = (int(v) for v in bounds)
    shape = (r1 - r0, c1 - c0)
    known = np.zeros(shape, dtype=bool)
    out: Dict[str, np.ndarray] = {}
    for tile in tiles:
        tr0, tr1, tc0, tc1 = (int(v) for v in tile["bounds"])
        ar0, ar1 = max(r0, tr0), min(r1, tr1)
        ac0, ac1 = max(c0, tc0), min(c1, tc1)
        if ar0 >= ar1 or ac0 >= ac1 or not os.path.isfile(tile["path"]):
            continue
        with np.load(tile["path"], allow_pickle=False) as data:
            files = set(data.files)
            raw = {name: np.asarray(data[name]) for name in
                   ("owned", "window", "elevation_q", "elevation_offset", "elevation_step",
                    *names) if name in files}
        arrays = decode(raw)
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
            target = out[name][dst]
            target[part] = value[src][part]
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

def routing_hook(window: TileWindow, crop: LevelCrop, ground: Mapping[str, np.ndarray],
                 cfg) -> Dict[str, np.ndarray]:
    """Where a simulated step's routing lands (phase C4: fine routing with the
    step above's water at its edges). Nothing is routed in R1; the fields it
    returns would be kept with the tile."""
    return {}


def _rim(shape) -> np.ndarray:
    rim = np.zeros(shape, dtype=bool)
    rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
    return rim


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


def _world_crop(task: Mapping[str, Any]) -> WorldCrop:
    c = task["crop"]
    return WorldCrop(c["height"], c["width"], c["radius_km"], c["row0"], c["row1"],
                     c["col0"], c["ncols"], c["fields"])


def _world_fields(crop: WorldCrop, window: TileWindow) -> Dict[str, np.ndarray]:
    """The world's own fields at the window's parent blocks."""
    row, col = crop.cell_of(window.coarse_lat, window.coarse_lon)
    fy, fx = crop.local(window.coarse_lat, window.coarse_lon)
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


#: Fields a finer simulated step keeps at full precision; the rest of its
#: real-valued fields fit half precision (temperatures to a hundredth of a
#: degree, rain and runoff to a millimetre or two, distances to a few km).
FULL_PRECISION = ("elevation",)


def nested_types() -> Dict[str, Any]:
    """What a finer simulated step keeps, and its types."""
    from .continent_generation import stored_fields
    return {name: (np.float16 if dtype == np.float32 and name not in FULL_PRECISION else dtype)
            for name, dtype in stored_fields().items()}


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
    """Survey or build one tile of a finer step (``task["mode"]``)."""
    from .config import load_saved_config
    from .continent_climate import tile_climate
    from .continent_generation import (SURVEY_BINS, _peak_rss_bytes, detail_bytes,
                                       write_archive)
    from .continent_terrain import survey_power, tile_ground
    from .frames import LAEAFrame
    started = time.perf_counter()
    f = task["frame"]
    frame = LAEAFrame(f["lat0"], f["lon0"], f["cell_km"], f["width"], f["height"],
                      f["radius_km"], x_min_km=f["x_min_km"], y_max_km=f["y_max_km"])
    window = TileWindow(frame, task["factor"], task["tile"], task["reach_km"])
    kind = task["kind"]
    world = _world_crop(task)
    fields = _world_fields(world, window)
    fields.update(_parent_window(task, window, task["parent"]["names"]))
    fields["land"] = np.asarray(fields["land"], dtype=bool)
    _seasonal_names(fields)
    crop = LevelCrop(window, fields)
    sq = window.core_slices()
    owned = np.zeros(window.shape, dtype=bool)
    owned[sq] = True
    owned &= window.inside
    cfg, _report = load_saved_config(task["config"])
    shape = window.shape
    boundary = {"segments": [], "exits": _rim(shape), "sinks": [],
                "inflow_area": np.zeros(shape), "inflow_discharge": np.zeros(shape)}
    timings: Dict[str, float] = {"window": round(time.perf_counter() - started, 4)}
    if task["mode"] == "survey":
        power = survey_power(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                             owned=owned, boundary=boundary)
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
    ground = tile_ground(window, crop, cfg, seed=task["seed"], scales=task["scales"],
                         timings=timings, boundary=boundary)
    arrays: Dict[str, np.ndarray] = {
        "owned": owned,
        "window": np.array([window.row0, window.row1, window.col0, window.col1,
                            window.factor], dtype=np.int64),
        "detail": detail_bytes(task["detail"])}
    if kind == "simulated":
        clock = time.perf_counter()
        geology = inherit_geology(window, crop, ground)
        timings["geology"] = round(time.perf_counter() - clock, 4)
        clock = time.perf_counter()
        climate = tile_climate(window, crop, ground, cfg, season_samples=task["season_samples"],
                               weights=task["season_weights"])
        timings["climate"] = round(time.perf_counter() - clock, 4)
        routed = routing_hook(window, crop, ground, cfg)
        merged = {**ground, **geology, **climate, **routed}
        for name, dtype in nested_types().items():
            value = np.asarray(merged[name])
            if dtype == np.float16:
                value = np.clip(value, -65000.0, 65000.0)
            value = value.astype(dtype)
            arrays[name] = np.where(owned, value, np.zeros((), dtype=dtype)).astype(dtype)
    else:
        arrays.update(pack_heights(ground["elevation"], owned))
        for name in ("land", "coast_kind"):
            dtype = PROCEDURAL_FIELDS[name]
            value = np.asarray(ground[name]).astype(dtype)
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
