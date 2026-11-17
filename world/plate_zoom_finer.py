"""Finer ground under a World atlas plate's closer look (world/plate_zoom.py).

A World atlas plate is drawn from the world's saved cells, and so were its
closer looks: past about 64 pixels a cell their painted ground was the same
cells magnified. Where the world knows its ground better, a closer look is
drawn from that instead, at the closer level's own resolution:

* a built continent map, from its finest built level under the look (Fine
  or Finest) or its Standard frame;
* a built region map, from its finest step;
* anywhere else, the World map's sharpened ground: the look's window
  re-simulated as Sharpen as I zoom re-simulates it (world/downscale.py).

These are the sources the map screen's continent and region views and its
sharpened windows draw, chosen as they choose them (world/sharpen_window.py
``built_cover``). The ground is laid on a lattice of ``k`` fine cells to
each saved cell, over exactly the saved cells the look draws, so the atlas
renderer (world/atlas.py ``render_atlas`` ``ground``) paints its coast,
relief, biomes, forests, lakes and rivers from it in the plate's own look:
its stamps, inks and paper. What the world places by its saved cells is
carried onto the finer ground: the realms, magic and salt pans cell by
cell, each settlement onto the finer land when the finer coast leaves its
site at sea, each river's name onto the finer river it names, and roads,
borders and the other names where they stood. A lake the finer ground
holds is painted once it is large enough to read at the look's scale, or
where the plate itself paints a lake; a sharpened window's rivers carry the
saved world's own discharge where they run along its rivers.

Where none of them knows more than the saved cells (a look not yet past
them, a world too small for its window to be re-simulated), the look is
drawn from the saved cells as before. Nothing is written: ground is read
for one block and let go.
"""

from __future__ import annotations

import copy
import dataclasses
import math
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: The fewest delivered pixels a fine cell is drawn with: finer than this
#: the renderer's shore and forest smoothing has nothing left to draw.
FINE_CELL_PX = 6.0
#: The most fine cells to a saved cell along each side (world/downscale.py's
#: finest refinement).
MAX_FINE = 32
#: A built map is finer ground once its cells are at most this share of a
#: saved cell across.
FINER_SHARE = 0.75
#: How far a settlement may be moved onto the finer land, in saved cells.
PLACE_REACH = 1.0
#: Runoff a river is given per square kilometre it drains when the world's
#: own reaches say nothing (m³/s per km², about 300 mm a year).
DEFAULT_RUNOFF = 0.01
#: What the ground is read with from a built map's frame.
FRAME_FIELDS = ("elevation", "land", "biome_id", "canopy", "lake")
#: The smallest lake a closer look paints, in its delivered pixels (about
#: six across): smaller, it is a speck of blue the eye cannot read as a
#: lake. A lake over one the plate paints is painted however small.
LEGIBLE_LAKE_PX2 = 30.0
#: How far a river's name is moved onto the finer river, in saved cells.
SNAP_REACH = 1.5
#: A name keeps to the largest channel near it: a channel draining less than
#: this share of the largest within reach (a tributary at its confluence)
#: is passed over.
TRUNK_SHARE = 0.25
#: The spacing a finer river's course is read at, in saved cells.
COURSE_STEP = 0.25
#: A sharpened window's river is the saved river it runs along when that one
#: drains between a quarter and four times as much: the same river, met at
#: about the same size.
MATCH_SPAN = 4.0


# ---------------------------------------------------------------------------
# The lattice: pure arithmetic
# ---------------------------------------------------------------------------

def lattice_k(cell_px: float, source_k: Optional[float] = None) -> int:
    """Fine cells to a saved cell for a look drawing ``cell_px`` delivered
    pixels a saved cell: the largest power of two that leaves a fine cell
    at least :data:`FINE_CELL_PX` pixels, at most :data:`MAX_FINE`, and no
    finer than the first power of two that holds a source of ``source_k``
    cells to a saved cell (None: a source that refines as asked). 1 means
    the saved cells are as fine as the look can show."""
    k = 1
    while (k * 2 <= MAX_FINE and float(cell_px) / (k * 2) >= FINE_CELL_PX
           and (source_k is None or k < float(source_k))):
        k *= 2
    return k


def whole_bounds(whole: Sequence[int], height: int, width: int) -> Tuple[float, float, float, float]:
    """The saved cells ``whole`` (top, bottom, left, right) as degrees
    (north, south, west, east); east runs past 180 on a window across the
    date line, as world/downscale.py ``clamp_bounds`` takes it."""
    top, bottom, left, right = (int(v) for v in whole)
    lat_step, lon_step = 180.0 / height, 360.0 / width
    west = left * lon_step - 180.0
    if west >= 180.0:
        west -= 360.0
    return (90.0 - top * lat_step, 90.0 - bottom * lat_step, west,
            west + (right - left) * lon_step)


def lattice_lat_lon(whole: Sequence[int], k: int, height: int, width: int
                    ) -> Tuple[np.ndarray, np.ndarray]:
    """The latitude of each lattice row and the longitude of each lattice
    column (cell centres), in degrees, longitude in [-180, 180)."""
    top, bottom, left, right = (int(v) for v in whole)
    rows = top + (np.arange((bottom - top) * k) + 0.5) / k
    cols = left + (np.arange((right - left) * k) + 0.5) / k
    lat = 90.0 - rows * 180.0 / height
    lon = (cols * 360.0 / width) % 360.0 - 180.0
    return lat, lon


def to_cells(lat, lon, whole: Sequence[int], height: int, width: int) -> np.ndarray:
    """Latitudes and longitudes as saved-cell positions ``(col, row)`` (a
    cell ``r`` spans rows ``r`` to ``r + 1``), each column counted on from
    the window's left edge the short way round, so a window across the date
    line holds its points past the grid's last column."""
    top, bottom, left, right = (int(v) for v in whole)
    row = (90.0 - np.asarray(lat, dtype=float)) * height / 180.0
    col = (np.asarray(lon, dtype=float) + 180.0) * width / 360.0
    span = right - left
    east_of = np.mod(col - left, width)
    east_of = np.where(east_of > (span + width) / 2.0, east_of - width, east_of)
    return np.stack([left + east_of, row], axis=-1)


def on_lattice(points: np.ndarray, whole: Sequence[int], k: int) -> np.ndarray:
    """Saved-cell positions ``(col, row)`` as lattice positions ``(x, y)``."""
    top, _bottom, left, _right = (int(v) for v in whole)
    points = np.asarray(points, dtype=float)
    return np.stack([(points[..., 0] - left) * k, (points[..., 1] - top) * k], axis=-1)


def expand(field: np.ndarray, k: int) -> np.ndarray:
    """A window of saved cells on the lattice, each cell its ``k`` by ``k``."""
    field = np.asarray(field)
    return np.repeat(np.repeat(field, k, axis=0), k, axis=1)


def smooth_on_lattice(field: np.ndarray, k: int) -> np.ndarray:
    """A window of a saved measure on the lattice, between cell centres
    (edges held): what a source that does not solve it is given."""
    from .continent_projections import _bilinear
    rows, cols = np.shape(field)
    y = (np.arange(rows * k) + 0.5) / k - 0.5
    x = (np.arange(cols * k) + 0.5) / k - 0.5
    gx, gy = np.meshgrid(x, y)
    return _bilinear(np.asarray(field, dtype=np.float32)[..., None], gx, gy)[..., 0]


def rasterise(lines: Sequence[np.ndarray], shape: Tuple[int, int]) -> np.ndarray:
    """Lattice cells lines ``(x, y)`` in lattice units run through."""
    out = np.zeros(shape, dtype=bool)
    height, width = shape
    for line in lines:
        line = np.asarray(line, dtype=float)
        if len(line) < 2:
            continue
        legs = np.diff(line, axis=0)
        steps = np.maximum(np.ceil(np.abs(legs).max(axis=1) * 2.0), 1).astype(int)
        for start, leg, count in zip(line[:-1], legs, steps):
            t = np.arange(count + 1)[:, None] / count
            at = np.floor(start + t * leg).astype(np.int64)
            keep = ((at[:, 0] >= 0) & (at[:, 0] < width) & (at[:, 1] >= 0)
                    & (at[:, 1] < height))
            out[at[keep, 1], at[keep, 0]] = True
    return out


def nearest_ground(free: np.ndarray, y: int, x: int, reach: int) -> Optional[Tuple[int, int]]:
    """The cell of ``free`` nearest lattice cell (``y``, ``x``) within
    ``reach`` cells, or None."""
    height, width = free.shape
    y0, y1 = max(0, y - reach), min(height, y + reach + 1)
    x0, x1 = max(0, x - reach), min(width, x + reach + 1)
    if y0 >= y1 or x0 >= x1:
        return None
    rows, cols = np.nonzero(free[y0:y1, x0:x1])
    if not rows.size:
        return None
    distance = (rows + y0 - y) ** 2 + (cols + x0 - x) ** 2
    best = int(np.argmin(distance))
    if distance[best] > reach * reach:
        return None
    return int(rows[best] + y0), int(cols[best] + x0)


# ---------------------------------------------------------------------------
# The ground
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class FinerGround:
    """Ground on a lattice of ``k`` fine cells to each saved cell over the
    saved cells ``whole`` (top, bottom, left, right): heights in metres
    (sea level 0), land, biome classes, canopy, lakes, and the rivers as
    reach records (``geometry_xy`` as saved-cell ``(col, row)``), chosen for
    the look's scale. ``reaches`` None keeps the saved rivers. ``source``
    says what it was read from (``continent``, ``region`` or ``sharpened``);
    ``grid_w`` is the saved grid's width, which a window across the date
    line counts its columns on past."""

    whole: Tuple[int, int, int, int]
    k: int
    source: str
    grid_w: int
    elevation: np.ndarray
    land: np.ndarray
    biome_id: np.ndarray
    canopy: np.ndarray
    lake: np.ndarray
    reaches: Optional[List[Dict[str, Any]]] = None
    rivers: Optional[np.ndarray] = None
    _course: Optional[Tuple[np.ndarray, np.ndarray]] = dataclasses.field(
        default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.whole = tuple(int(v) for v in self.whole)
        self.land = np.asarray(self.land, dtype=bool)
        self.lake = np.asarray(self.lake, dtype=bool) & self.land
        shape = self.land.shape
        top, bottom, left, right = self.whole
        if shape != ((bottom - top) * self.k, (right - left) * self.k):
            raise ValueError("Finer ground must lie over its saved cells")
        if self.rivers is None:
            self._lay_rivers()

    def _lay_rivers(self) -> None:
        lines = [on_lattice(reach["geometry_xy"], self.whole, self.k)
                 for reach in self.reaches or ()]
        self.rivers = rasterise(lines, self.land.shape) & self.land & ~self.lake

    def keep_legible_lakes(self, cell_px: float, shown: Optional[np.ndarray] = None) -> None:
        """Keep the lakes a look drawing ``cell_px`` delivered pixels a
        saved cell can show: each at least :data:`LEGIBLE_LAKE_PX2` of its
        pixels, and each over a lake of ``shown`` (the window's saved cells
        whose lakes the plate itself paints). The rest are land again."""
        if not self.lake.any():
            return
        from .coast_metrics import components
        fine_px = float(cell_px) / self.k
        least = LEGIBLE_LAKE_PX2 / max(fine_px * fine_px, 1e-9)
        # A column of dry ground on the east keeps the window from wrapping.
        labels = components(np.pad(self.lake, ((0, 0), (0, 1))))[:, :-1]
        sizes = np.bincount(labels[labels >= 0])
        keep = sizes >= least
        if shown is not None and np.shape(shown) == (self.land.shape[0] // self.k,
                                                     self.land.shape[1] // self.k):
            over = labels[self.expand(np.asarray(shown, dtype=bool)) & (labels >= 0)]
            keep[np.unique(over)] = True
        if keep.all():
            return
        self.lake = (labels >= 0) & keep[np.maximum(labels, 0)]
        if self.reaches is not None:
            self._lay_rivers()

    def course_points(self) -> Tuple[np.ndarray, np.ndarray]:
        """The rivers the ground draws as points ``(col, row)`` on the saved
        cells at most :data:`COURSE_STEP` apart, and the drainage of the
        river each lies on."""
        if self._course is None:
            points, drainage = [], []
            for reach in self.reaches or ():
                line = np.asarray(reach.get("geometry_xy"), dtype=float)
                if line.ndim != 2 or len(line) < 2:
                    continue
                legs = np.hypot(*np.diff(line, axis=0).T)
                along = np.concatenate([[0.0], np.cumsum(legs)])
                if along[-1] <= 0.0:
                    continue
                at = np.append(np.arange(0.0, along[-1], COURSE_STEP), along[-1])
                points.append(np.stack([np.interp(at, along, line[:, 0]),
                                        np.interp(at, along, line[:, 1])], axis=-1))
                drainage.append(np.full(len(at), float(reach.get("drainage_km2") or 0.0)))
            self._course = ((np.concatenate(points), np.concatenate(drainage)) if points
                            else (np.zeros((0, 2)), np.zeros(0)))
        return self._course

    def snap_course(self, run: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        """A river's run of saved cells ``(row, col)`` (as world/atlas.py
        letters it) moved onto the river this ground draws: each cell onto
        the nearest point of the largest channel within :data:`SNAP_REACH`
        saved cells. Returned as the same ``(row, col)`` positions, cell
        centres at whole numbers; the run as it was where fewer than half
        its cells lie near a finer river."""
        points, drainage = self.course_points()
        if not len(points) or not len(run):
            return list(run)
        left = self.whole[2]
        cells = np.array([[(col + self.grid_w if col < left else col) + 0.5, row + 0.5]
                          for row, col in run], dtype=float)
        near = np.all((points >= cells.min(axis=0) - SNAP_REACH)
                      & (points <= cells.max(axis=0) + SNAP_REACH), axis=1)
        points, drainage = points[near], drainage[near]
        if not len(points):
            return list(run)
        matched = []
        for start in range(0, len(cells), 64):
            part = cells[start:start + 64]
            d2 = ((part[:, None, :] - points[None, :, :]) ** 2).sum(axis=-1)
            within = d2 <= SNAP_REACH * SNAP_REACH
            largest = np.where(within, drainage[None, :], -1.0).max(axis=1)
            trunk = within & (drainage[None, :] >= TRUNK_SHARE * largest[:, None])
            best = np.where(trunk, d2, np.inf).argmin(axis=1)
            matched.extend(points[index] for index, ok in zip(best, trunk.any(axis=1)) if ok)
        if len(matched) * 2 < len(run):
            return list(run)
        kept = [matched[0]]
        for point in matched[1:]:
            if float(np.hypot(*(point - kept[-1]))) >= 0.05:
                kept.append(point)
        return [(float(point[1]) - 0.5, float(point[0]) - 0.5) for point in kept]

    def expand(self, field: np.ndarray) -> np.ndarray:
        """A saved field over the window, on the lattice."""
        return expand(field, self.k)

    def placed(self, civ: Any) -> Any:
        """``civ`` with each settlement in the window whose site the finer
        ground puts at sea or in a lake moved to the nearest finer land
        within :data:`PLACE_REACH` saved cells (its ``site_row`` and
        ``site_col``, which the symbols and names are set at). The records
        keep their order and saved cell; ``civ`` itself is not changed."""
        if civ is None:
            return None
        from .settlement_site import site_cell
        top, bottom, left, right = self.whole
        free = self.land & ~self.lake
        reach = max(1, int(round(PLACE_REACH * self.k)))

        def moved(record):
            row, col = int(record["row"]), int(record["col"])
            # The saved cell counted on from the window's left edge, past the
            # date line on a window across it.
            unwrapped = col + self.grid_w if col < left else col
            if not (top <= row < bottom and left <= unwrapped < right):
                return record
            site_row, site_col = site_cell(record)
            site_col += unwrapped - col
            y = int(math.floor((site_row + 0.5 - top) * self.k))
            x = int(math.floor((site_col + 0.5 - left) * self.k))
            y = min(max(y, 0), free.shape[0] - 1)
            x = min(max(x, 0), free.shape[1] - 1)
            if free[y, x]:
                return record
            found = nearest_ground(free, y, x, reach)
            if found is None:
                return record
            fy, fx = found
            out = dict(record)
            out["site_row"] = top + (fy + 0.5) / self.k - 0.5
            out["site_col"] = left + (fx + 0.5) / self.k - 0.5 - (unwrapped - col)
            return out

        out = copy.copy(civ)
        for name in ("cradles", "secondary", "towns"):
            rows = getattr(civ, name, None)
            if rows is not None:
                setattr(out, name, [moved(record) for record in rows])
        return out


def _runoff(hydro: Any) -> float:
    """The world's own runoff per square kilometre of drainage, the median
    over its rivers: what a re-simulated window's rivers carry."""
    ratios = []
    for reach in getattr(hydro, "river_reaches", None) or ():
        area = float(reach.get("drainage_km2") or 0.0)
        flow = float(reach.get("mean_discharge_m3s") or 0.0)
        if area > 0.0 and flow > 0.0:
            ratios.append(flow / area)
    return float(np.median(ratios)) if ratios else DEFAULT_RUNOFF


def saved_runoff(hydro: Any, shape: Tuple[int, int]) -> Optional[np.ndarray]:
    """The saved world's runoff per square kilometre of drainage on each
    cell of its rivers: each reach's discharge where it ends over the
    drainage there, laid along its cells; NaN off them. None for a world
    whose reaches say nothing."""
    drainage = getattr(hydro, "drainage_km2", None)
    if drainage is None or np.shape(drainage) != tuple(shape):
        return None
    drainage = np.asarray(drainage, dtype=float).reshape(-1)
    out = np.full(drainage.size, np.nan, dtype=np.float32)
    for reach in getattr(hydro, "river_reaches", None) or ():
        path = reach.get("path")
        flow = float(reach.get("end_mean_discharge_m3s")
                     or reach.get("mean_discharge_m3s") or 0.0)
        if path is None or flow <= 0.0:
            continue
        cells = np.asarray(path, dtype=np.int64).reshape(-1)
        cells = cells[(cells >= 0) & (cells < out.size)]
        if not cells.size or drainage[cells[-1]] <= 0.0:
            continue
        out[cells] = np.fmax(out[cells], flow / drainage[cells[-1]])
    if not np.isfinite(out).any():
        return None
    return out.reshape(shape)


def matched_runoff(cells: np.ndarray, flow_km2: float, runoff: np.ndarray,
                   drainage: np.ndarray) -> Optional[float]:
    """The saved world's runoff along a finer river's course (``cells``,
    ``(col, row)`` on the saved cells): the median over the points of it
    that lie within a cell of a saved river draining within
    :data:`MATCH_SPAN` of ``flow_km2``; None where it meets none."""
    height, width = runoff.shape
    cells = np.asarray(cells, dtype=float)
    cells = cells[np.isfinite(cells).all(axis=1)]
    if not len(cells) or flow_km2 <= 0.0:
        return None
    rows = np.floor(cells[:, 1]).astype(np.int64)
    cols = np.floor(cells[:, 0]).astype(np.int64)
    found = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            r = np.clip(rows + dy, 0, height - 1)
            c = (cols + dx) % width
            ratio, area = runoff[r, c], drainage[r, c]
            same = (np.isfinite(ratio) & (area >= flow_km2 / MATCH_SPAN)
                    & (area <= flow_km2 * MATCH_SPAN))
            found.append(np.where(same, ratio, np.nan))
    found = np.stack(found, axis=1)
    held = np.isfinite(found).any(axis=1)
    if not held.any():
        return None
    per_point = np.nanmean(found[held], axis=1)
    return float(np.median(per_point))


def _river_record(points: np.ndarray, discharge: float, drainage: float,
                  order: int = 1) -> Dict[str, Any]:
    return {"geometry_xy": np.asarray(points, dtype=float),
            "mean_discharge_m3s": float(max(discharge, 0.0)),
            "drainage_km2": float(max(drainage, 0.0)), "stream_order": int(order)}


def _kept(inputs: Mapping[str, Any], name: str, make):
    """A whole-world reading of the saved inputs, made once and kept with
    them (world/plate_zoom.py keeps the inputs while the world stays)."""
    if name not in inputs:
        value = make()
        if isinstance(inputs, dict):
            inputs[name] = value
        return value
    return inputs[name]


def _shown_lakes(inputs: Mapping[str, Any], whole: Sequence[int]) -> Optional[np.ndarray]:
    """The window's saved cells whose lakes the plate paints
    (world/lake_display.py), or None when the inputs cannot say."""
    if "cfg" not in inputs or "names" not in inputs:
        return None

    def make():
        from .lake_display import select_lakes_for_display
        chosen = select_lakes_for_display(
            inputs["grid"], inputs["hydrology"], names=inputs["names"],
            profile=getattr(inputs["cfg"], "lake_display_profile", "balanced"))
        return np.asarray(chosen.lake, dtype=bool)

    from .atlas_stages import PlateWindow
    shown = _kept(inputs, "shown_lakes", make)
    return PlateWindow(*(int(v) for v in whole), int(inputs["grid"].w)).crop(shown)


def _world_fill(inputs: Mapping[str, Any], whole: Sequence[int], k: int) -> Dict[str, np.ndarray]:
    """The saved ground over the window on the lattice: where a built map's
    frame does not reach, and what a source does not solve."""
    from .atlas_stages import PlateWindow
    grid = inputs["grid"]
    window = PlateWindow(*(int(v) for v in whole), int(grid.w))
    crop = window.crop
    return {"elevation": smooth_on_lattice(crop(inputs["elevation"]), k),
            "land": expand(crop(inputs["land"]), k),
            "biome_id": expand(crop(inputs["biome_id"]), k),
            "canopy": np.clip(smooth_on_lattice(crop(inputs["canopy"]), k), 0.0, 1.0),
            "lake": expand(crop(inputs["hydrology"].lake), k)}


# ---------------------------------------------------------------------------
# A built continent or region map
# ---------------------------------------------------------------------------

def _frame_reader(world_dir: str, subject, lattice_km: float):
    """The frame a built map's ground is read from for a lattice of
    ``lattice_km`` cells, a reader of its fields over a window of it, and
    its cell: a continent's finest built level no finer than the lattice
    (continent_detail ``level_for``), else its Standard frame; a region's
    finest step."""
    frame = subject.frame
    if subject.kind == "continent":
        from . import continent_views as cv
        from .continent_detail import level_for
        detail = cv._detail(subject.world_dir, subject.number)
        row = level_for(detail, frame.cell_km / max(lattice_km, 1e-9))
        if row is not None:
            from .field_source import ContinentDetailFieldSource, WorldFieldSource

            def read_detail(names, window, row=row):
                source = ContinentDetailFieldSource(WorldFieldSource(subject.world_dir),
                                                    subject.number, row, window)
                fields = source.fields(names)
                return {name: np.asarray(fields[name]) for name in names if name in fields}

            return row["step"].frame, read_detail, row
    if subject.kind == "region":
        def read_region(names, window):
            return subject.cells([name for name in names if name in subject.available], window)

        return frame, read_region, None
    return frame, subject.cells, None


def _detail_covers(row, frame, standard, lat2, lon2) -> bool:
    """Whether a continent's finer level has built tiles under the points."""
    if row is None:
        return True
    from .continent_detail import covers
    fx, fy = standard.fractions(lat2, lon2)
    fx, fy = np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)
    ok = np.isfinite(fx) & np.isfinite(fy)
    if not ok.any():
        return False
    rows, cols = fy[ok] * standard.h - 0.5, fx[ok] * standard.w - 0.5
    return covers(row, float(rows.min()) - 0.5, float(rows.max()) + 0.5,
                  float(cols.min()) - 0.5, float(cols.max()) + 0.5)


def sample_frame(read, frame, lat2: np.ndarray, lon2: np.ndarray, names: Sequence[str]):
    """Fields ``names`` of a frame at points (latitudes and longitudes of
    the same shape), read over the window of the frame they fall in:
    measures between cell centres, ``land`` from the signed height between
    them, classes the nearest cell's. Returns the samples and where the
    frame holds the points (None when it holds none)."""
    from .continent_projections import _bilinear
    from .continent_views import _CLASS_FIELDS, signed_height

    fx, fy = frame.fractions(lat2, lon2)
    fx, fy = np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)
    held = np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)
    if not held.any():
        return None, None
    cx, cy = np.nan_to_num(fx) * frame.w - 0.5, np.nan_to_num(fy) * frame.h - 0.5
    r0 = max(0, int(math.floor(float(cy[held].min()))) - 1)
    r1 = min(frame.h, int(math.ceil(float(cy[held].max()))) + 2)
    c0 = max(0, int(math.floor(float(cx[held].min()))) - 1)
    c1 = min(frame.w, int(math.ceil(float(cx[held].max()))) + 2)
    if r1 - r0 < 2 or c1 - c0 < 2:
        return None, None
    fields = read(list(names), (r0, r1, c0, c1))
    x, y = cx - c0, cy - r0
    out: Dict[str, np.ndarray] = {}
    if "elevation" in fields and "land" in fields:
        signed = signed_height(fields["elevation"], fields["land"])
        out["elevation"] = _bilinear(signed[..., None], x, y)[..., 0]
        out["land"] = out["elevation"] > 0.0
    for name in names:
        if name in out or name not in fields:
            continue
        value = np.asarray(fields[name])
        if name in _CLASS_FIELDS or not np.issubdtype(value.dtype, np.floating):
            ry = np.clip(np.floor(y + 0.5).astype(np.int64), 0, value.shape[0] - 1)
            rx = np.clip(np.floor(x + 0.5).astype(np.int64), 0, value.shape[1] - 1)
            out[name] = value[ry, rx]
        else:
            out[name] = _bilinear(np.nan_to_num(value.astype(np.float32))[..., None],
                                  x, y)[..., 0]
    return out, held


def built_reaches(subject, whole: Sequence[int], height: int, width: int,
                  km_per_px: float) -> Optional[List[Dict[str, Any]]]:
    """A built map's own rivers over the window, those a picture of
    ``km_per_px`` draws (world/river_display.py ``drawn_lines``), as reach
    records on the saved cells; None when the map traced none."""
    from .large_maps import _chaikin
    from .river_display import drawn_lines
    from .sharpen_window import _reaches

    reaches = _reaches(subject)
    if reaches is None:
        return None
    frame = subject.frame
    north, south, west, east = whole_bounds(whole, height, width)
    edge = np.linspace(0.0, 1.0, 17)
    lat = np.concatenate([np.full(17, north), np.full(17, south),
                          north - edge * (north - south), north - edge * (north - south)])
    lon = np.concatenate([west + edge * (east - west), west + edge * (east - west),
                          np.full(17, west), np.full(17, east)])
    x, y = frame.forward_km(lat, (lon + 180.0) % 360.0 - 180.0)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    if not ok.any():
        return []
    grow = 0.05 * max(float(np.ptp(x[ok])), float(np.ptp(y[ok])))
    low = np.array([x[ok].min() - grow, y[ok].min() - grow])
    high = np.array([x[ok].max() + grow, y[ok].max() + grow])
    drawn = drawn_lines(reaches, float(km_per_px))
    near = (drawn & (reaches["reach_count"] >= 2)
            & np.all(reaches["high"] >= low, axis=1) & np.all(reaches["low"] <= high, axis=1))
    points = reaches["points_km"]
    out = []
    for index in np.flatnonzero(near):
        start, count = int(reaches["reach_start"][index]), int(reaches["reach_count"][index])
        plane = points[start:start + count].astype(float)
        lat_r, lon_r = frame.inverse_km(plane[:, 0], plane[:, 1])
        line = to_cells(lat_r, lon_r, whole, height, width)
        line = line[np.isfinite(line).all(axis=1)]
        if len(line) < 2:
            continue
        out.append(_river_record(_chaikin(line), float(reaches["reach_discharge_m3s"][index]),
                                 float(reaches["reach_drainage_km2"][index]),
                                 int(reaches["reach_order"][index])))
    return out


def built_ground(world_dir: str, inputs: Mapping[str, Any], whole: Sequence[int],
                 cell_px: float, km_per_px: float) -> Optional[FinerGround]:
    """Ground from the finest built continent or region map whose frame
    holds the window (world/sharpen_window.py ``built_cover``), or None:
    none does, or its cells are no finer than the saved ones."""
    from .sharpen_window import built_cover

    grid = inputs["grid"]
    subject = built_cover(world_dir, whole_bounds(whole, grid.h, grid.w))
    if subject is None:
        return None
    saved_km = float(grid.dlat_km)
    # The lattice the look could show, then the frame read for it.
    k = lattice_k(cell_px)
    if k < 2:
        return None
    frame, read, row = _frame_reader(world_dir, subject, saved_km / k)
    lat, lon = lattice_lat_lon(whole, k, grid.h, grid.w)
    lon2, lat2 = np.meshgrid(lon, lat)
    if not _detail_covers(row, frame, subject.frame, lat2, lon2):
        frame, read = subject.frame, subject.cells
    if frame.cell_km > saved_km * FINER_SHARE:
        return None
    # No finer a lattice than the frame read holds.
    finer = lattice_k(cell_px, saved_km / frame.cell_km)
    if finer < k:
        k = finer
        lat, lon = lattice_lat_lon(whole, k, grid.h, grid.w)
        lon2, lat2 = np.meshgrid(lon, lat)
    sampled, held = sample_frame(read, frame, lat2, lon2, FRAME_FIELDS)
    if sampled is None or "land" not in sampled:
        return None
    fill = _world_fill(inputs, whole, k)
    for name, value in fill.items():
        fill[name] = np.where(held, sampled[name], value) if name in sampled else value
    ground = FinerGround(whole, k, subject.kind, int(grid.w),
                         fill["elevation"].astype(np.float32),
                         fill["land"], fill["biome_id"],
                         np.clip(fill["canopy"], 0.0, 1.0).astype(np.float32), fill["lake"],
                         built_reaches(subject, whole, grid.h, grid.w, km_per_px))
    ground.keep_legible_lakes(cell_px, _shown_lakes(inputs, whole))
    return ground


# ---------------------------------------------------------------------------
# The World map's sharpened ground
# ---------------------------------------------------------------------------

def window_origin(extent: Sequence[float], height: int, width: int) -> Tuple[int, int]:
    """The saved row and column a re-simulated window's raster starts at,
    from its ``extent`` (north, south, west, east)."""
    north, _south, west, _east = (float(v) for v in extent)
    return (int(round((90.0 - north) * height / 180.0)),
            int(round((west + 180.0) * width / 360.0)))


def window_cut(whole: Sequence[int], origin: Tuple[int, int], scale: int,
               shape: Tuple[int, int], width: int) -> Optional[Tuple[slice, slice]]:
    """Where the saved cells ``whole`` lie in a re-simulated window's raster
    of ``shape`` starting at saved cell ``origin`` with ``scale`` fine cells
    to one; None where the raster does not hold them all."""
    top, bottom, left, right = (int(v) for v in whole)
    row0, col0 = origin
    dy = (top - row0) * scale
    dx = int((left - col0) % width) * scale
    rows, cols = (bottom - top) * scale, (right - left) * scale
    if dy < 0 or dy + rows > shape[0] or dx + cols > shape[1]:
        return None
    return slice(dy, dy + rows), slice(dx, dx + cols)


def sharpened_ground(world_dir: str, inputs: Mapping[str, Any], whole: Sequence[int],
                     cell_px: float, km_per_px: float) -> Optional[FinerGround]:
    """Ground from the window re-simulated as the World map's Sharpen as I
    zoom re-simulates it (world/downscale.py), or None: the look is not yet
    past the saved cells, or its window is too wide to re-simulate."""
    from . import downscale as ds

    grid = inputs["grid"]
    k = lattice_k(cell_px)
    if k < 2:
        return None
    north, south, west, east = whole_bounds(whole, grid.h, grid.w)
    if north - south > ds.MAX_SPAN_DEG or east - west > ds.MAX_SPAN_DEG:
        return None
    try:
        result = ds.resimulate_bounds(world_dir, north, south, west, east,
                                      scale=k, biomes=True)
    except (FileNotFoundError, KeyError, ValueError, OSError):
        return None
    scale = int(result.get("scale") or 1)
    if scale < 2:
        return None
    cut = window_cut(whole, window_origin(result["extent"], grid.h, grid.w), scale,
                     np.shape(result["elevation"]), grid.w)
    if cut is None:
        return None
    fill = _world_fill(inputs, whole, scale)
    biome = result.get("biome_id")
    lake = result.get("lake")
    ground = FinerGround(
        whole, scale, "sharpened", int(grid.w),
        np.asarray(result["elevation"], dtype=np.float32)[cut],
        np.asarray(result["land"], dtype=bool)[cut],
        fill["biome_id"] if biome is None else np.asarray(biome)[cut],
        # A window does not solve the canopy: the world's, between its cells.
        fill["canopy"].astype(np.float32),
        fill["lake"] if lake is None else np.asarray(lake, dtype=bool)[cut],
        sharpened_reaches(result, whole, grid.h, grid.w, km_per_px,
                          _kept(inputs, "median_runoff", lambda: _runoff(inputs["hydrology"])),
                          _saved_discharge(inputs)))
    ground.keep_legible_lakes(cell_px, _shown_lakes(inputs, whole))
    return ground


def _saved_discharge(inputs: Mapping[str, Any]) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """The saved world's runoff on its river cells and its drainage, for
    a sharpened window's rivers to take their flow from; None without."""
    hydro = inputs["hydrology"]
    shape = (int(inputs["grid"].h), int(inputs["grid"].w))
    runoff = _kept(inputs, "saved_runoff", lambda: saved_runoff(hydro, shape))
    if runoff is None:
        return None
    return runoff, np.asarray(hydro.drainage_km2, dtype=float)


def sharpened_reaches(result: Mapping[str, Any], whole: Sequence[int], height: int,
                      width: int, km_per_px: float, runoff: float,
                      saved: Optional[Tuple[np.ndarray, np.ndarray]] = None
                      ) -> List[Dict[str, Any]]:
    """A re-simulated window's rivers (world/downscale.py ``river_lines``),
    those its own drawing at ``km_per_px`` draws, as reach records on the
    saved cells. Each carries the saved world's runoff along the saved
    river it runs with (``saved``: the runoff on the saved river cells and
    the saved drainage, :func:`matched_runoff`) per square kilometre it
    drains, or ``runoff`` where it runs with none."""
    from . import downscale as ds
    from .river_display import WINDOW_SPACING_PX, drawn_threshold_km2

    scale = int(result["scale"])
    row0, col0 = window_origin(result["extent"], height, width)
    top, bottom, left, right = (int(v) for v in whole)
    out = []
    for line in ds.river_lines(result, drawn_threshold_km2(km_per_px, WINDOW_SPACING_PX)):
        points = np.asarray(line["points"], dtype=float)
        col = col0 + points[:, 0] / scale
        row = row0 + points[:, 1] / scale
        east_of = np.mod(col - left, width)
        span = right - left
        east_of = np.where(east_of > (span + width) / 2.0, east_of - width, east_of)
        cells = np.stack([left + east_of, row], axis=-1)
        if not ((cells[:, 1] >= top - 1) & (cells[:, 1] <= bottom + 1)
                & (cells[:, 0] >= left - 1) & (cells[:, 0] <= right + 1)).any():
            continue
        flow = float(line["flow_km2"])
        ratio = matched_runoff(cells, flow, *saved) if saved is not None else None
        out.append(_river_record(cells, flow * (runoff if ratio is None else ratio), flow))
    return out


# ---------------------------------------------------------------------------
# Which ground
# ---------------------------------------------------------------------------

def ground_for(world_dir: str, inputs: Mapping[str, Any], whole: Sequence[int],
               cell_px: float, km_per_px: float) -> Optional[FinerGround]:
    """The finer ground a World atlas plate's closer look over the saved
    cells ``whole`` is drawn from, at ``cell_px`` delivered pixels a saved
    cell and ``km_per_px``: a built continent or region map's, else the
    World map's sharpened ground; None where the saved cells are as fine as
    the look shows or neither has ground there."""
    if lattice_k(cell_px) < 2:
        return None
    for source in (built_ground, sharpened_ground):
        try:
            ground = source(world_dir, inputs, whole, cell_px, km_per_px)
        except (OSError, EOFError, LookupError, ValueError):
            # A map whose tiles cannot be read leaves the look to the next
            # source, and at last to the saved cells.
            ground = None
        if ground is not None:
            return ground
    return None


def finest_cell_px(world_dir: str) -> float:
    """The most delivered pixels a saved cell is drawn with in a World atlas
    plate's closer look: as many as the finest lattice shows where the world
    can be re-simulated (its saved heights), else the saved cells' own
    limit (world/plate_zoom.py ``ATLAS_CELL_PX``)."""
    from .plate_zoom import ATLAS_CELL_PX
    path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as saved:
            sharpened = "elevation" in saved.files
    except (OSError, ValueError):
        sharpened = False
    return ATLAS_CELL_PX * MAX_FINE if sharpened else ATLAS_CELL_PX


def revision(world_dir: str) -> tuple:
    """What changes when a built continent or region map a closer look may
    be drawn from is built again."""
    from .sharpen_window import generated_maps
    try:
        return tuple((kind, str(key), str(level), stamp)
                     for kind, key, level, stamp in generated_maps(world_dir))
    except (OSError, ValueError, KeyError):
        return ()
