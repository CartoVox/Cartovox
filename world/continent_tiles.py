"""Continent tiles: the fine cells one tile solves, where each lies on the
world, and the noise every tile agrees on (docs/continent-maps.md, phase C2).

A continent map is built tile by tile on its Lambert azimuthal equal-area
frame (world/continents.py). One tile solves its 512-cell core and a 32-cell
halo, grown outward to whole *parent blocks*: squares of ``factor`` by
``factor`` fine cells, each as wide as a world cell is tall, counted from the
frame's corner. The parent blocks are the coarse grid the child-map code
(world/regional_refinement_simulation.py, regional_coasts.py,
regional_deposits.py) refines; their values are the world's, read at each
block's centre. The world's own cells are the units the finished ground
keeps the means of (rule 1 of the plan).

**Who stores a cell.** Every world cell is stored by one tile, the one whose
core holds the cell's centre, so the cell's mean is put back by one solve.
A fine cell is stored by the tile that stores its world cell. A world cell
whose centre falls on a tile that is not built (open sea far from land) is
stored cell by cell by the tile whose core holds each fine cell.

**Noise.** Generated detail is hashed from continent-wide fine coordinates,
so two tiles draw the same numbers in the cells they share, whatever order
they are built in.
"""

from __future__ import annotations

from functools import cached_property
import math
from typing import Any, Iterable, Mapping, Optional, Tuple

import numpy as np

from .continents import TILE_CELLS

#: World cells read round a tile's footprint: the parent blocks' 3 x 3
#: neighbourhoods and the world's water entering the tile need two.
WORLD_MARGIN = 3

#: Parent blocks a tile solves beyond its halo on every side. Smoothing
#: spreads a window's edge into it a block at a time and routing reads the
#: water entering it; past these blocks two tiles' ground agrees where
#: either stores it (docs/scientific-evidence/continent-c2-2026-10-29).
MARGIN_BLOCKS = 2

#: Fine coordinates of the antipode's circle and beyond carry no point of
#: the sphere; a solve still needs a number there (never stored).
_UNREACHED_LAT = 0.0

_M64 = np.uint64(0xFFFFFFFFFFFFFFFF)


def tile_distance_km(source: np.ndarray, cell_km: float) -> np.ndarray:
    """Euclidean distance to a source cell on a continent tile's square grid."""
    import cv2
    if not source.any():
        return np.full(source.shape, np.inf)
    distance = cv2.distanceTransform((~source).astype(np.uint8), cv2.DIST_L2,
                                     cv2.DIST_MASK_PRECISE).astype(np.float64)
    # On x86 the SIMD and scalar square roots can disagree by one float32
    # ULP. Squared pixel distances are integers, and tile windows are small
    # enough to recover that integer exactly. Round once to the grid's usual
    # float32 precision before converting pixels to km.
    np.square(distance, out=distance)
    np.rint(distance, out=distance)
    np.sqrt(distance, out=distance)
    return np.multiply(distance.astype(np.float32), cell_km, dtype=np.float64)


# ---------------------------------------------------------------------------
# Continent-wide noise
# ---------------------------------------------------------------------------

def _mix(values: np.ndarray) -> np.ndarray:
    """SplitMix64's finaliser on uint64 values (wrapping arithmetic)."""
    z = values.astype(np.uint64, copy=True)
    z ^= z >> np.uint64(30)
    z *= np.uint64(0xBF58476D1CE4E5B9)
    z ^= z >> np.uint64(27)
    z *= np.uint64(0x94D049BB133111EB)
    z ^= z >> np.uint64(31)
    return z


def lattice_normal(seed: int, octave: int, iy: np.ndarray, ix: np.ndarray) -> np.ndarray:
    """A standard normal number for every lattice point (iy, ix), the same
    for the same seed, octave and point wherever it is asked for."""
    key = np.uint64((int(seed) * 0x9E3779B97F4A7C15 + int(octave) * 0x2545F4914F6CDD1D)
                    % (1 << 64))
    with np.errstate(over="ignore"):
        k = (key + iy.astype(np.int64).astype(np.uint64) * np.uint64(0xD6E8FEB86659FD93)
             + ix.astype(np.int64).astype(np.uint64) * np.uint64(0xA0761D6478BD642F))
        h1 = _mix(k)
        h2 = _mix(h1 ^ np.uint64(0x5EED_C2C2))
    u1 = ((h1 >> np.uint64(11)).astype(np.float64) + 1.0) / float(1 << 53)
    u2 = (h2 >> np.uint64(11)).astype(np.float64) / float(1 << 53)
    return np.sqrt(-2.0 * np.log(u1)) * np.cos(2.0 * math.pi * u2)


def coordinate_fbm(seed: int, y_km: np.ndarray, x_km: np.ndarray, start_km: float,
                   octaves: int, hurst: float) -> np.ndarray:
    """Fractional Brownian noise on the continent's plane.

    ``y_km`` and ``x_km`` are the plane coordinates of the window's rows and
    columns (1-D: the window is a rectangle of them). The first octave's
    lattice is ``start_km`` apart and each octave halves it; values are
    standard normal at the lattice points, bilinear between them, and the
    octaves are summed with amplitudes falling by ``0.5 ** hurst`` and
    normalised by their total, as ``downscale._fbm`` does. Unlike it, the
    lattice is the continent's, not the window's, so any two windows agree
    where they overlap, and a finer level reads the same lattice.
    """
    from . import tile_kernel
    rows = -np.asarray(y_km, dtype=np.float64)
    cols = np.asarray(x_km, dtype=np.float64)
    total = np.zeros((rows.size, cols.size))
    amplitude, norm = 1.0, 0.0
    spacing = float(start_km)
    for octave in range(int(octaves)):
        v = rows / spacing
        u = cols / spacing
        iy0 = np.floor(v).astype(np.int64)
        ix0 = np.floor(u).astype(np.int64)
        fy = (v - iy0)[:, None]
        fx = (u - ix0)[None, :]
        ys = np.arange(iy0.min(), iy0.max() + 2)
        xs = np.arange(ix0.min(), ix0.max() + 2)
        layer = lattice_normal(seed, octave, ys[:, None], xs[None, :])
        a = iy0 - ys[0]
        b = ix0 - xs[0]
        # The compiled octave (world/tile_kernel.py) is the blend below, cell
        # for cell; the lattice's normal numbers stay NumPy's.
        if not tile_kernel.fbm_octave(layer, a, fy[:, 0], b, fx[0, :], amplitude, total):
            top = layer[np.ix_(a, b)] * (1 - fx) + layer[np.ix_(a, b + 1)] * fx
            bottom = layer[np.ix_(a + 1, b)] * (1 - fx) + layer[np.ix_(a + 1, b + 1)] * fx
            total += (top * (1 - fy) + bottom * fy) * amplitude
        norm += amplitude
        amplitude *= 0.5 ** hurst
        spacing /= 2.0
    return total / max(norm, 1e-9)


# ---------------------------------------------------------------------------
# The world round a tile
# ---------------------------------------------------------------------------

class WorldCrop:
    """World cells round a tile: rows ``row0:row1`` and the columns
    ``col0 + k`` (wrapping), or every column (``full``).

    ``fields`` holds the world's arrays cut to the crop; ``rows`` and
    ``cols`` are the world's row and column of each crop row and column.
    ``courses``, where given (a region's first step), are the World map's
    drawn river courses round the crop (``world_courses``): its rivers are
    held along them rather than along the links between cell centres.
    """

    def __init__(self, height: int, width: int, radius_km: float, row0: int, row1: int,
                 col0: int, ncols: int, fields: Mapping[str, np.ndarray],
                 courses: Optional[Mapping[str, Any]] = None):
        self.height = int(height)
        self.width = int(width)
        self.radius_km = float(radius_km)
        self.row0, self.row1 = int(row0), int(row1)
        self.col0 = int(col0)
        self.ncols = int(ncols)
        self.full = self.ncols >= self.width
        if self.full:
            self.col0, self.ncols = 0, self.width
        self.fields = dict(fields)
        self.rows = np.arange(self.row0, self.row1)
        self.cols = (self.col0 + np.arange(self.ncols)) % self.width
        self.dlat = 180.0 / self.height
        self.dlon = 360.0 / self.width
        self.courses = courses

    @property
    def shape(self) -> Tuple[int, int]:
        return self.row1 - self.row0, self.ncols

    def with_fields(self, fields: Mapping[str, np.ndarray]) -> "WorldCrop":
        """The same cells holding ``fields`` instead."""
        return WorldCrop(self.height, self.width, self.radius_km, self.row0, self.row1,
                         self.col0, self.ncols, fields, self.courses)

    def place(self, window: "TileWindow", rows, cols):
        """Where the centres of the cells at rows and columns ``rows``,
        ``cols`` (the world's, as ``self.rows`` and ``self.cols`` hold them)
        lie on ``window``'s fine cells: fractional (row, column), cell k
        spanning [k, k + 1)."""
        lat = 90.0 - (np.asarray(rows) + 0.5) * self.dlat
        lon = -180.0 + (np.asarray(cols) + 0.5) * self.dlon
        frame = window.frame
        x, y = frame.forward_km(lat, lon)
        return ((frame.y_max_km - y) / window.cell_km - window.row0,
                (x - frame.x_min_km) / window.cell_km - window.col0)

    @staticmethod
    def cut(field: np.ndarray, row0: int, row1: int, col0: int, ncols: int) -> np.ndarray:
        field = np.asarray(field)
        width = field.shape[1]
        if ncols >= width:
            return field[row0:row1]
        return np.take(field[row0:row1], (col0 + np.arange(ncols)) % width, axis=1)

    def local(self, lat, lon):
        """Fractional crop coordinates (row, column) of latitude/longitude,
        cell centres at whole numbers."""
        fy = (90.0 - np.asarray(lat, dtype=float)) / self.dlat - 0.5 - self.row0
        fx = (np.asarray(lon, dtype=float) + 180.0) / self.dlon - 0.5 - self.col0
        fx = np.mod(fx, self.width)
        if not self.full:
            # The arc runs east from col0; a point just west of it reads as
            # its own edge rather than a world away.
            fx = np.where(fx > self.ncols - 0.5 + (self.width - self.ncols) / 2.0,
                          fx - self.width, fx)
        return fy, fx

    def cell_of(self, lat, lon):
        """The crop row and column of the world cell holding each point."""
        row = np.clip(np.floor((90.0 - np.asarray(lat, dtype=float)) / self.dlat).astype(np.int64),
                      0, self.height - 1) - self.row0
        col = np.floor((np.asarray(lon, dtype=float) + 180.0) / self.dlon).astype(np.int64)
        col = np.mod(col - self.col0, self.width)
        return np.clip(row, 0, self.shape[0] - 1), np.clip(col, 0, self.shape[1] - 1)

    def bilinear(self, field: np.ndarray, fy: np.ndarray, fx: np.ndarray) -> np.ndarray:
        """``field`` (crop-shaped) bilinear at crop coordinates: edge rows
        repeat (as ``downscale._bilinear`` does at a window's edge), columns
        wrap on a full crop."""
        field = np.asarray(field, dtype=float)
        height, width = field.shape
        fy, fx = np.asarray(fy), np.asarray(fx)
        apart = (fy.ndim == 2 and fx.shape == fy.shape and fy.strides[1] == 0
                 and fx.strides[0] == 0)
        if apart:
            # Rows that hold one coordinate a row and columns one a column
            # (a finer step's cells, region_steps.LevelCrop): the same
            # corners and weights, worked out once a row and once a column.
            fy, fx = fy[:, 0], fx[0, :]
        from . import tile_kernel
        # The compiled read (world/tile_kernel.py) is the NumPy below, cell
        # for cell; it refuses what it does not read the same way.
        compiled = tile_kernel.bilinear(field, fy, fx, self.full, apart)
        if compiled is not None:
            return compiled
        y0 = np.floor(fy).astype(np.int64)
        x0 = np.floor(fx).astype(np.int64)
        ty = np.clip(fy - y0, 0.0, 1.0)
        tx = np.clip(fx - x0, 0.0, 1.0)
        y1 = np.clip(y0 + 1, 0, height - 1)
        y0 = np.clip(y0, 0, height - 1)
        ty = np.where(y0 == y1, 0.0, ty)
        if self.full:
            x1 = np.mod(x0 + 1, width)
            x0 = np.mod(x0, width)
        else:
            x1 = np.clip(x0 + 1, 0, width - 1)
            x0 = np.clip(x0, 0, width - 1)
            tx = np.where(x0 == x1, 0.0, tx)
        if apart:
            top = (field[np.ix_(y0, x0)] * (1 - tx)[None, :]
                   + field[np.ix_(y0, x1)] * tx[None, :])
            bottom = (field[np.ix_(y1, x0)] * (1 - tx)[None, :]
                      + field[np.ix_(y1, x1)] * tx[None, :])
            return top * (1 - ty)[:, None] + bottom * ty[:, None]
        top = field[y0, x0] * (1 - tx) + field[y0, x1] * tx
        bottom = field[y1, x0] * (1 - tx) + field[y1, x1] * tx
        return top * (1 - ty) + bottom * ty

    def neighbourhood(self, field: np.ndarray, reducer) -> np.ndarray:
        """3 x 3 reduction over the crop: columns wrap on a full crop, edges
        repeat elsewhere (the crop's margin keeps them off the tile)."""
        field = np.asarray(field)
        padded = np.pad(field, ((1, 1), (0, 0)), mode="edge")
        if self.full:
            padded = np.concatenate([padded[:, -1:], padded, padded[:, :1]], axis=1)
        else:
            padded = np.pad(padded, ((0, 0), (1, 1)), mode="edge")
        height, width = field.shape
        return reducer(np.stack([padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
                                 for dy in (-1, 0, 1) for dx in (-1, 0, 1)]), axis=0)

    def cell_area_km2(self) -> np.ndarray:
        """Each crop row's world cell area, km² (as ``sphere.Grid``; a flat
        world's sheet has cells of one size)."""
        from .planar_grid import current_sheet
        sheet = current_sheet()
        if sheet is not None:
            return np.full(self.rows.shape, sheet.cell_km2(self.height, self.width))
        lat = np.deg2rad(90.0 - (self.rows + 0.5) * self.dlat)
        dlat = math.pi / self.height
        dlon = 2.0 * math.pi / self.width
        r = self.radius_km
        return (r * r * dlon * (np.sin(lat + dlat / 2) - np.sin(lat - dlat / 2)))


def crop_extent(height: int, width: int, lat: np.ndarray, lon: np.ndarray,
                margin: int = WORLD_MARGIN) -> Tuple[int, int, int, int]:
    """The world rows and the column arc (start, count) that hold every
    point ``lat, lon`` with ``margin`` cells to spare; every column when the
    points ring a pole or the arc would close."""
    from .continents import lon_span
    dlat = 180.0 / height
    dlon = 360.0 / width
    lat = np.asarray(lat, dtype=float).ravel()
    lon = np.asarray(lon, dtype=float).ravel()
    rows = np.clip(np.floor((90.0 - lat) / dlat).astype(np.int64), 0, height - 1)
    row0 = max(int(rows.min()) - margin, 0)
    row1 = min(int(rows.max()) + margin + 1, height)
    occupied = np.zeros(width, dtype=bool)
    occupied[np.mod(np.floor((lon + 180.0) / dlon).astype(np.int64), width)] = True
    span = lon_span(occupied)
    columns = int(round(span["lon_span_deg"] / dlon))
    if span["encircles"] or columns + 2 * margin >= width:
        return row0, row1, 0, width
    west = int(round((span["west"] + 180.0) / dlon))
    return row0, row1, (west - margin) % width, columns + 2 * margin


# ---------------------------------------------------------------------------
# One tile's window
# ---------------------------------------------------------------------------

class TileWindow:
    """The fine cells one tile solves, on its continent's frame.

    ``frame`` is the continent's ``LAEAFrame`` at the level; ``tile`` one of
    its tiles (``core``, ``halo``); ``factor`` the fine cells per parent
    block side. The window is the halo grown to whole parent blocks, so it
    may reach past the frame's edge (the plane goes on).
    """

    def __init__(self, frame, factor: int, tile: Mapping[str, Any], reach_km: float,
                 margin_blocks: int = MARGIN_BLOCKS):
        self.frame = frame
        self.factor = int(factor)
        self.tile = dict(tile)
        self.reach_km = float(reach_km)
        f = self.factor
        r0, r1, c0, c1 = (int(v) for v in tile["halo"])
        grow = int(margin_blocks) * f
        self.row0 = (r0 // f) * f - grow
        self.row1 = -(-r1 // f) * f + grow
        self.col0 = (c0 // f) * f - grow
        self.col1 = -(-c1 // f) * f + grow
        self.cell_km = float(frame.cell_km)
        self.rows = np.arange(self.row0, self.row1)
        self.cols = np.arange(self.col0, self.col1)
        self.x_km = frame.x_min_km + (self.cols + 0.5) * self.cell_km
        self.y_km = frame.y_max_km - (self.rows + 0.5) * self.cell_km
        # The parent blocks' centres.
        crows = np.arange(self.row0 // f, self.row1 // f)
        ccols = np.arange(self.col0 // f, self.col1 // f)
        cx = frame.x_min_km + (ccols + 0.5) * f * self.cell_km
        cy = frame.y_max_km - (crows + 0.5) * f * self.cell_km
        cx, cy = np.meshgrid(cx, cy)
        clat, clon = frame.inverse_km(cx, cy)
        creached = np.isfinite(clat) & np.isfinite(clon)
        self.coarse_reached = creached
        self.coarse_lat = np.where(creached, clat, _UNREACHED_LAT)
        self.coarse_lon = np.where(creached, clon, 0.0)

    def _project(self, x_axis, y_axis):
        x, y = np.meshgrid(x_axis, y_axis)
        lat, lon = self.frame.inverse_km(x, y)
        reached = np.isfinite(lat) & np.isfinite(lon)
        return np.where(reached, lat, _UNREACHED_LAT), np.where(reached, lon, 0.0), reached

    @cached_property
    def _fine_grid(self):
        # Workers solve the full window. The task planner needs only a sparse footprint.
        return self._project(self.x_km, self.y_km)

    @property
    def lat(self):
        return self._fine_grid[0]

    @property
    def lon(self):
        return self._fine_grid[1]

    @property
    def reached(self):
        return self._fine_grid[2]

    @cached_property
    def inside(self):
        return self.reached & (np.hypot(self.x_km[None, :], self.y_km[:, None]) <= self.reach_km)

    @property
    def shape(self) -> Tuple[int, int]:
        return self.row1 - self.row0, self.col1 - self.col0

    @property
    def coarse_shape(self) -> Tuple[int, int]:
        return self.shape[0] // self.factor, self.shape[1] // self.factor

    def sample_points(self, step: int = 8) -> Tuple[np.ndarray, np.ndarray]:
        """Latitude and longitude of every ``step``-th cell and the border."""
        rows = np.unique(np.r_[np.arange(0, self.shape[0], step), self.shape[0] - 1])
        cols = np.unique(np.r_[np.arange(0, self.shape[1], step), self.shape[1] - 1])
        if "_fine_grid" in self.__dict__:
            return self.lat[np.ix_(rows, cols)], self.lon[np.ix_(rows, cols)]
        lat, lon, _ = self._project(self.x_km[cols], self.y_km[rows])
        return lat, lon

    def ownership(self, crop: WorldCrop, listed: Iterable[str],
                  tile_cells: int = TILE_CELLS) -> np.ndarray:
        """Which fine cells this tile stores (see the module's docstring);
        ``listed`` are the ids of the tiles that are built, ``tile_cells``
        their size (or their rows and columns, a region's,
        ``region_maps.tile_sides``)."""
        listed = set(listed)
        if np.ndim(tile_cells):
            size_r, size_c = (int(v) for v in tile_cells)
        else:
            size_r = size_c = int(tile_cells)
        frame = self.frame
        row, col = crop.cell_of(self.lat, self.lon)
        flat = row * crop.shape[1] + col
        cells, inverse = np.unique(flat.ravel(), return_inverse=True)
        cell_row, cell_col = np.divmod(cells, crop.shape[1])
        centre_lat = 90.0 - (crop.rows[cell_row] + 0.5) * crop.dlat
        centre_lon = -180.0 + (crop.cols[cell_col] + 0.5) * crop.dlon
        x, y = frame.forward_km(centre_lat, centre_lon)
        with np.errstate(invalid="ignore"):
            frow = np.floor((frame.y_max_km - y) / self.cell_km)
            fcol = np.floor((x - frame.x_min_km) / self.cell_km)
            reached = np.isfinite(frow) & np.isfinite(fcol) & (np.hypot(x, y) <= self.reach_km)
        anchor = np.full(cells.size, "", dtype=object)
        trow = np.where(reached, np.floor_divide(np.nan_to_num(frow), size_r),
                        -1).astype(np.int64)
        tcol = np.where(reached, np.floor_divide(np.nan_to_num(fcol), size_c),
                        -1).astype(np.int64)
        for k in range(cells.size):
            if reached[k]:
                name = f"{trow[k]}-{tcol[k]}"
                if name in listed:
                    anchor[k] = name
        own_anchor = anchor[inverse].reshape(self.shape)
        own_square = (np.floor_divide(self.rows, size_r)[:, None] == int(self.tile["row"])) \
            & (np.floor_divide(self.cols, size_c)[None, :] == int(self.tile["col"]))
        mine = np.where(own_anchor == "", own_square, own_anchor == self.tile["id"])
        return mine & self.inside

    def core_slices(self) -> Tuple[slice, slice]:
        """The window's rows and columns of the tile's square core."""
        r0, r1, c0, c1 = (int(v) for v in self.tile["core"])
        return (slice(r0 - self.row0, r1 - self.row0), slice(c0 - self.col0, c1 - self.col0))


def world_crop_for(window: TileWindow, height: int, width: int, radius_km: float,
                   fields: Mapping[str, np.ndarray]) -> WorldCrop:
    """The world round ``window``: its cells' rows and columns, the parent
    blocks' and the margin, with ``fields`` cut to it."""
    lat, lon = window.sample_points()
    lat = np.r_[lat.ravel(), window.coarse_lat.ravel()]
    lon = np.r_[lon.ravel(), window.coarse_lon.ravel()]
    # Sampling every eighth cell can step past a world row or column at
    # the finest levels; one more cell of margin covers it.
    row0, row1, col0, ncols = crop_extent(height, width, lat, lon, WORLD_MARGIN + 1)
    cut = {name: WorldCrop.cut(value, row0, row1, col0, ncols) for name, value in fields.items()
           if np.ndim(value) == 2 and np.shape(value) == (height, width)}
    return WorldCrop(height, width, radius_km, row0, row1, col0, ncols, cut)
