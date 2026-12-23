"""A flat world's grid: square cells on a plane (docs/design/flat-worlds.md).

``sphere.Grid`` samples a sphere; this samples a flat sheet that is the whole
world. It answers the surface the pipeline reads from a grid -- cells and
their sizes, stencils (``roll_x``/``roll_y``, ``neighbors8``, ``gradient``,
``divergence``, ``smooth``, ``smooth_km``), distances and noise coordinates
-- so a stage written against that surface runs on either.

What lies past the sheet's edge is the world's **edge mode**:

* ``sea``: open sea. Stencils repeat the edge cell (no flux across it);
  the ground is sunk toward the edge so a ring of sea runs round the world
  (world/flat_tectonics.py);
* ``walled``: the world ends at a wall. Stencils repeat the edge cell; land
  may reach the wall;
* ``wrap``: a torus. East joins west and north joins south: stencils wrap,
  distances take the nearest image, and noise tiles;
* ``ring``: a ringworld's floor (world/ringworld.py): east joins west, the
  north and south edges are its rims;
* ``torus``: a doughnut planet's whole surface (world/torus_world.py,
  docs/design/torus-worlds.md). It wraps both ways as ``wrap`` does, but
  its cells are not all one size: :class:`TorusGrid` carries the surface's
  own metric, so a row on the outer equator is wider than one on the inner.

The world's **outline** (``inside``) says which cells are the world: all of
them for a rectangle, the inscribed ellipse for an ellipse, an author's
picture for a mask. Outside the outline is the void.

There is no latitude here. ``lat*``/``lon*`` are **frame degrees**: the
sheet laid over the globe's equirectangular frame, the top row at 90 and
the bottom at -90, the west column at -180 and the east at 180, so every
reader and every page that finds a cell by latitude and longitude (the
World map's pointer, the cell inspector, pins and Find places) lands on the
right cell of the sheet (docs/design/flat-worlds.md, P2). They are a
position, never a climate: nothing on a flat world reads its sunlight or
its winds from them, and a frame degree is a different number of km across
and down. :meth:`PlanarGrid.frame_point` and :meth:`PlanarGrid.frame_degrees`
turn them into km on the sheet and back. ``radius_km`` is set so the globe
grid's habit of reading ``pi * radius_km / h`` as the cell size gives this
grid's cell size; it is not the radius of anything.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import math
from collections.abc import Mapping
from functools import cached_property

import numpy as np

EDGES = ("sea", "walled", "wrap", "ring", "torus")
#: The edges whose east and west meet, and those whose north and south do too.
WRAPPING = {"wrap", "ring", "torus"}
WRAPPING_Y = {"wrap", "torus"}
OUTLINES = ("rectangle", "ellipse", "mask")
#: A flat world's sheet, km on a side.
SIDE_KM_RANGE = (5.0, 40000.0)
#: The world's middle sits on a fraction of a noise lattice cell off the
#: lattice plane, so a sample is never taken on the plane where every
#: gradient's height component is wasted.
NOISE_PLANE_Z = 0.318


def clean_edge(edge, outline: str = "rectangle") -> str:
    """A known edge mode; a torus only joins a rectangle's edges."""
    value = str(edge or "sea")
    if value not in EDGES:
        value = "sea"
    if value in WRAPPING and outline != "rectangle":
        return "sea"
    return value


def clean_outline(outline) -> str:
    value = str(outline or "rectangle")
    return value if value in OUTLINES else "rectangle"


class PlanarGrid:
    """``w`` x ``h`` square cells of ``cell_km`` on a flat sheet.

    Row 0 is the sheet's north edge (the top of the map) and column 0 its
    west edge. ``x_km``/``y_km`` are cell centres measured from the sheet's
    middle, east and north positive.
    """

    plane = True
    #: Read by the frame-plane measures (world/measurements.py
    #: ``span_neighbours``): a world cell is one cell of the sheet.
    span = 1
    #: A doughnut planet's (major, minor) radii, its tube's section and
    #: each row's east-west scale against ``cell_km`` (:class:`TorusGrid`);
    #: None on a sheet whose cells are all one size.
    torus = None
    tube = None
    row_scale = None

    def __init__(self, width: int, height: int, cell_km: float, *, edge: str = "sea",
                 inside: np.ndarray | None = None):
        self.w = int(width)
        self.h = int(height)
        if self.w < 2 or self.h < 2:
            raise ValueError("a flat world needs at least 2 x 2 cells")
        self.cell_km = float(cell_km)
        if not self.cell_km > 0.0:
            raise ValueError("a flat world's cells need a size")
        self.edge = clean_edge(edge)
        self.width_km = self.w * self.cell_km
        self.height_km = self.h * self.cell_km
        self.wraps = self.edge in WRAPPING
        self.wraps_y = self.edge in WRAPPING_Y
        self.gpu_backend = None
        # Read by the globe grid's readers as the cell size, pi * r / h.
        self.radius_km = self.cell_km * self.h / math.pi
        self.dlat_km = self.cell_km
        x = (np.arange(self.w) + 0.5) * self.cell_km - self.width_km / 2.0
        y = self.height_km / 2.0 - (np.arange(self.h) + 0.5) * self.cell_km
        self.x_km = x
        self.y_km = y
        # Frame degrees, not latitude (see the module's note).
        self.lat_deg = 90.0 - (np.arange(self.h) + 0.5) * 180.0 / self.h
        self.lon_deg = -180.0 + (np.arange(self.w) + 0.5) * 360.0 / self.w
        self.lat = np.deg2rad(self.lat_deg)
        self.lon = np.deg2rad(self.lon_deg)
        if inside is None:
            inside = np.ones((self.h, self.w), dtype=bool)
        inside = np.asarray(inside, dtype=bool)
        if inside.shape != (self.h, self.w):
            raise ValueError("the outline must have one value per cell")
        if not inside.any():
            raise ValueError("the outline holds no cells")
        self.inside = inside
        #: The radius of a globe with this sheet's area: noise read at
        #: ``xyz`` makes features as many km across as on that globe.
        self.noise_scale_km = math.sqrt(self.width_km * self.height_km / (4.0 * math.pi))

    # -- cells -----------------------------------------------------------

    @cached_property
    def x2d_km(self):
        return np.repeat(self.x_km[None, :], self.h, axis=0)

    @cached_property
    def y2d_km(self):
        return np.repeat(self.y_km[:, None], self.w, axis=1)

    @cached_property
    def lat2d(self):
        return np.repeat(self.lat[:, None], self.w, axis=1)

    @cached_property
    def lon2d(self):
        return np.repeat(self.lon[None, :], self.h, axis=0)

    @cached_property
    def lat2d_deg(self):
        return np.rad2deg(self.lat2d)

    @cached_property
    def lon2d_deg(self):
        return np.rad2deg(self.lon2d)

    @cached_property
    def xyz(self):
        """Noise coordinates: the plane at a fixed height, in units of
        :attr:`noise_scale_km`. Not unit vectors."""
        return self.points(self.x2d_km, self.y2d_km)

    def points(self, x_km, y_km):
        """Noise coordinates of sheet points, ``(..., 3)``."""
        x = np.asarray(x_km, dtype=np.float64) / self.noise_scale_km
        y = np.asarray(y_km, dtype=np.float64) / self.noise_scale_km
        return np.stack([x, y, np.full(np.shape(x), NOISE_PLANE_Z)], axis=-1)

    @cached_property
    def dlon_km(self):
        return np.full((self.h, self.w), self.cell_km)

    @cached_property
    def cell_area_km2(self):
        return np.full((self.h, self.w), self.cell_km ** 2)

    @cached_property
    def total_area_km2(self):
        """The whole sheet's area."""
        return float(self.w * self.h * self.cell_km ** 2)

    @cached_property
    def world_area_km2(self):
        """The area inside the world's outline."""
        return float(self.inside.sum() * self.cell_km ** 2)

    # -- neighbourhood helpers -------------------------------------------

    def _shift(self, a, n, axis):
        """out[j] = a[j - n] along ``axis``: wrapped on a torus, else the
        edge cell repeated."""
        a = np.asarray(a)
        n = int(n)
        if self.wraps_y or (axis == -1 and self.wraps):
            return np.roll(a, n, axis=axis)
        size = a.shape[axis]
        if n == 0 or size == 0:
            return a.copy()
        index = np.clip(np.arange(size) - n, 0, size - 1)
        return np.take(a, index, axis=axis)

    def roll_x(self, a, n):
        """Shift east/west (``n`` > 0 brings the western neighbour). The
        sheet is the last two axes, so a stack of fields (months) shifts
        as one."""
        return self._shift(a, n, -1)

    def roll_y(self, a, n):
        """Shift north/south (``n`` > 0 brings the northern neighbour)."""
        return self._shift(a, n, -2)

    def roll_x_into(self, a, n, out):
        np.copyto(out, self.roll_x(a, n))
        return out

    def roll_y_into(self, a, n, out):
        np.copyto(out, self.roll_y(a, n))
        return out

    def neighbors8(self, a):
        """Stack of the 8 neighbours in ``Grid``'s order (N,NE,E,SE,S,SW,W,NW)."""
        n = self.roll_y(a, 1)
        s = self.roll_y(a, -1)
        return np.stack(
            [
                n,
                self.roll_x(n, -1),
                self.roll_x(a, -1),
                self.roll_x(s, -1),
                s,
                self.roll_x(s, 1),
                self.roll_x(a, 1),
                self.roll_x(n, 1),
            ]
        )

    def gradient(self, field):
        """Spatial gradient in units-per-km. Returns (d/deast, d/dnorth)."""
        step = 2.0 * self.cell_km
        de = (self.roll_x(field, -1) - self.roll_x(field, 1)) / step
        dn = (self.roll_y(field, 1) - self.roll_y(field, -1)) / step
        return de, dn

    def divergence(self, ue, un):
        """Divergence of a vector field on the plane, per km."""
        step = 2.0 * self.cell_km
        return ((self.roll_x(ue, -1) - self.roll_x(ue, 1))
                + (self.roll_y(un, 1) - self.roll_y(un, -1))) / step

    def smooth(self, field, passes=1, weight=0.5, isotropic=True):
        """``Grid.smooth``'s diffusion with the same weights, on the sheet.
        A sheet's cells are square, so it is isotropic either way."""
        out = np.asarray(field, dtype=np.float64).copy()
        for _ in range(int(passes)):
            north, south = self.roll_y(out, 1), self.roll_y(out, -1)
            card = (north + self.roll_x(out, -1) + south + self.roll_x(out, 1)) * 0.175
            diag = (self.roll_x(north, -1) + self.roll_x(south, -1)
                    + self.roll_x(south, 1) + self.roll_x(north, 1)) * 0.075
            out = out * (1.0 - weight) + (card + diag) * weight
        return out

    def smooth_km(self, field, length_km, isotropic=True):
        """``Grid.smooth_km``'s cascade of halving offsets, in the sheet's cells."""
        o = max(1, int(round(float(length_km) / self.cell_km)))
        out = np.asarray(field, dtype=np.float64)
        while o >= 1:
            out = (out + self.roll_x(out, o) + self.roll_x(out, -o)
                   + self.roll_y(out, o) + self.roll_y(out, -o)) / 5.0
            o //= 2
        return out

    # -- distance ----------------------------------------------------------

    def _nearest(self, d, period, *, north=False):
        """A coordinate difference brought to its nearest image on a torus."""
        if not (self.wraps_y if north else self.wraps):
            return d
        return d - period * np.round(d / period)

    def offsets_km(self, x_km: float, y_km: float):
        """Every cell's (east, north) offset in km from a sheet point (the
        planar ``sphere.ground_offsets_km``)."""
        east = self._nearest(self.x2d_km - float(x_km), self.width_km)
        north = self._nearest(self.y2d_km - float(y_km), self.height_km, north=True)
        return east, north

    def distance_km(self, xa, ya, xb, yb):
        """Distance between sheet points, the nearest way round on a torus."""
        dx = self._nearest(np.asarray(xb, dtype=float) - np.asarray(xa, dtype=float),
                           self.width_km)
        dy = self._nearest(np.asarray(yb, dtype=float) - np.asarray(ya, dtype=float),
                           self.height_km, north=True)
        return np.hypot(dx, dy)

    def great_circle_km(self, xyz_a, xyz_b):
        """``Grid.great_circle_km`` on the plane: the distance between two
        noise coordinates (:meth:`points`)."""
        a = np.asarray(xyz_a, dtype=float) * self.noise_scale_km
        b = np.asarray(xyz_b, dtype=float) * self.noise_scale_km
        return self.distance_km(a[..., 0], a[..., 1], b[..., 0], b[..., 1])

    def chord_points(self, cells):
        """Points of ``cells`` ((row, col) pairs) and a radius for the
        readers that measure by chords between unit vectors
        (world/road_network.py ``candidate_pairs``): the sheet's km over a
        radius a million sheets across, so ``2 R asin(chord / 2)`` is the
        straight distance to a part in 10^12. On a torus, candidate_pairs
        also takes the two periods in these same chord units."""
        radius = max(self.width_km, self.height_km) * 1.0e6
        cells = np.asarray(cells, dtype=int).reshape(-1, 2)
        points = np.stack([self.x_km[cells[:, 1]], self.y_km[cells[:, 0]],
                           np.zeros(len(cells))], axis=-1) / radius
        return points, radius

    def frame_point(self, lat, lon):
        """A point given in frame degrees, as (east, north) km on the sheet."""
        x = (np.asarray(lon, dtype=float) + 180.0) / 360.0 * self.width_km - self.width_km / 2.0
        y = np.asarray(lat, dtype=float) / 90.0 * (self.height_km / 2.0)
        return x, y

    def frame_degrees(self, x_km, y_km):
        """A sheet point (east, north km) in frame degrees, (lat, lon)."""
        lon = (np.asarray(x_km, dtype=float) + self.width_km / 2.0) / self.width_km * 360.0 - 180.0
        lat = np.asarray(y_km, dtype=float) / (self.height_km / 2.0) * 90.0
        return lat, lon

    def cell_at(self, x_km: float, y_km: float):
        """The (row, col) of the cell holding a sheet point, clamped."""
        col = int(math.floor((float(x_km) + self.width_km / 2.0) / self.cell_km))
        row = int(math.floor((self.height_km / 2.0 - float(y_km)) / self.cell_km))
        if self.wraps:
            return (row % self.h if self.wraps_y else min(max(row, 0), self.h - 1)), col % self.w
        return min(max(row, 0), self.h - 1), min(max(col, 0), self.w - 1)

    def distance_to(self, mask, labels=None):
        """Distance (km) from every cell to the nearest True cell of
        ``mask``, and that cell's flat index (or its label): the planar
        ``sphere.jump_flood_distance``.

        A jump flood with a final one-cell pass: each pass offers every cell
        the nearest seeds of the cells ``step`` away in eight directions.
        Distances are measured exactly to the seed found, between cell
        centres, the nearest way round on a torus; the seed found is the
        true nearest but for rare cells near a line where two seeds are
        almost equally far, where it is off by a fraction of a cell.
        """
        mask = np.asarray(mask, dtype=bool)
        h, w = self.h, self.w
        if not mask.any():
            far = np.full((h, w), math.hypot(self.width_km, self.height_km))
            return far, np.full((h, w), -1, dtype=np.int64)
        rows = np.arange(h)[:, None].repeat(w, axis=1)
        cols = np.arange(w)[None, :].repeat(h, axis=0)
        seed_r = np.where(mask, rows, -1)
        seed_c = np.where(mask, cols, -1)

        def gap(sr, sc):
            dr = self._nearest((sr - rows).astype(float), float(h), north=True)
            dc = self._nearest((sc - cols).astype(float), float(w))
            far = (sr < 0)
            d2 = self._cells_squared(dr, dc, sr, rows)
            return np.where(far, np.inf, d2)

        best = gap(seed_r, seed_c)
        step = 1 << max(0, int(math.ceil(math.log2(max(h, w)))) - 1)
        steps = []
        while step >= 1:
            steps.append(step)
            step //= 2
        steps.append(1)
        for step in steps:
            for dy in (-step, 0, step):
                for dx in (-step, 0, step):
                    if not (dy or dx):
                        continue
                    cand_r = self.roll_x(self.roll_y(seed_r, dy), dx) if self.wraps \
                        else _shift_fill(seed_r, dy, dx)
                    cand_c = self.roll_x(self.roll_y(seed_c, dy), dx) if self.wraps \
                        else _shift_fill(seed_c, dy, dx)
                    d2 = gap(cand_r, cand_c)
                    better = d2 < best
                    if better.any():
                        best = np.where(better, d2, best)
                        seed_r = np.where(better, cand_r, seed_r)
                        seed_c = np.where(better, cand_c, seed_c)
        seed = (seed_r * w + seed_c).astype(np.int64)
        dist = self._squared_to_km(best)
        if labels is None:
            return dist, seed
        return dist, np.asarray(labels).reshape(-1)[seed]

    def _cells_squared(self, dr, dc, _seed_rows, _rows):
        """The squared gap between two cells ``dr`` rows and ``dc`` columns
        apart, in this grid's own units (:meth:`_squared_to_km`)."""
        return dr * dr + dc * dc

    def _squared_to_km(self, d2):
        return np.sqrt(d2) * self.cell_km

    # -- noise ---------------------------------------------------------------

    def _tiled(self, sample):
        """``sample(points)`` made to tile on a torus: four samples shifted by
        a sheet's width and height, blended by position, so east meets west
        and north meets south with the same value."""
        if not self.wraps:
            return sample(self.xyz)
        x = self.x2d_km + self.width_km / 2.0
        y = self.height_km / 2.0 - self.y2d_km
        wx = x / self.width_km
        wy = y / self.height_km
        here = sample(self.xyz)
        east = sample(self.points(self.x2d_km - self.width_km, self.y2d_km))
        if not self.wraps_y:
            return (here * (1 - wx) + east * wx) / np.hypot(1 - wx, wx)
        south = sample(self.points(self.x2d_km, self.y2d_km + self.height_km))
        both = sample(self.points(self.x2d_km - self.width_km, self.y2d_km + self.height_km))
        blended = (here * (1 - wx) * (1 - wy) + east * wx * (1 - wy)
                   + south * (1 - wx) * wy + both * wx * wy)
        # Blending four samples narrows their spread toward the middle;
        # restore it so a torus is as rough as a walled sheet.
        spread = np.sqrt((1 - wx) ** 2 * (1 - wy) ** 2 + wx ** 2 * (1 - wy) ** 2
                         + (1 - wx) ** 2 * wy ** 2 + wx ** 2 * wy ** 2)
        return blended / np.maximum(spread, 1e-6)

    def fbm(self, noise, octaves=6, freq=2.0, lacunarity=2.0, gain=0.5, offset=0.0):
        """``noise.fbm`` over the sheet, tiling on a torus."""
        return self._tiled(lambda p: noise.fbm(p, octaves, freq, lacunarity, gain, offset))

    def ridged(self, noise, octaves=6, freq=2.0, lacunarity=2.0, gain=0.5, offset=0.0):
        """``noise.ridged`` over the sheet, tiling on a torus."""
        return self._tiled(lambda p: noise.ridged(p, octaves, freq, lacunarity, gain, offset))


class TorusGrid(PlanarGrid):
    """A doughnut planet's whole surface as a doubly periodic sheet
    (world/torus_world.py, docs/design/torus-worlds.md).

    Columns run the long way round (``u``, about the planet's spin axis on
    a circle of the major radius ``major_km``, R), rows round the tube
    (``v``), whose section ``tube`` (world/torus_shape.py
    :class:`TubeShape`) is a curve of mean radius ``minor_km``, r: a circle
    by default, the level egg-shaped section of world/torus_world.py
    ``tube_shape`` on a built doughnut. ``v`` is the share of the way round
    the tube by arc length, times 2 pi, so evenly spaced rows are evenly
    spaced ground. The middle row is the outer equator (``v = 0``); the
    top and bottom edges are the inner equator (``v = +-pi``), where the
    sheet's north and south meet; the tube's poles, its top and bottom
    lines, lie at ``v = +-tube.pole_v`` (the quarter rows on a circle). A
    point is at ``((R + r x(v)) cos u, (R + r x(v)) sin u, r z(v))`` and
    the surface's area element is ``(R + r x(v)) du ds`` with ``ds = L r
    dv / 2 pi``, L the section's perimeter in units of r (``x = cos v``,
    ``z = sin v`` and ``L = 2 pi`` on a circle).

    The sheet's own x/y km (``x_km``, ``y_km``, ``cell_km``) are a chart:
    exact east-west where ``R + r x(v)`` is R. The ground is measured by
    the metric: a cell's east-west width is ``cell_km`` times
    ``row_scale`` (``(R + r x(v)) / R``), its north-south height ``dy_km``
    (``L r / h``), so the cells on the outer equator are as many times
    wider than those on the inner as the outer equator is longer, and the
    cells' areas add up to the doughnut's surface (``4 pi^2 R r`` with a
    round tube). Gradients, divergence, smoothing by km, distances and the
    noise all read it:

    * a distance is the straight chart line's, with the east-west run
      measured at the mean of ``R + r x(v)`` over the rows it crosses
      (exact along a row and along the tube; a small overestimate of a
      true geodesic elsewhere, tested in tests/test_torus_geometry.py);
    * the noise is read at the surface's own 3D points, so it is periodic
      both ways with no blending and a feature is as many km across on the
      inner equator as on the outer.
    """

    def __init__(self, width: int, height: int, major_km: float, minor_km: float, *,
                 tube=None, inside: np.ndarray | None = None):
        from .torus_shape import CIRCLE
        major_km = float(major_km)
        minor_km = float(minor_km)
        if not major_km > minor_km > 0.0:
            raise ValueError("a doughnut planet's major radius must be larger than its minor radius")
        super().__init__(width, height, 2.0 * math.pi * major_km / int(width), edge="torus",
                         inside=inside)
        self.major_km = major_km
        self.minor_km = minor_km
        self.torus = (major_km, minor_km)
        self.tube = CIRCLE if tube is None else tube
        #: Each row's true north-south spacing, km, and its angle round the
        #: tube (0 on the outer equator, +-pi on the inner).
        self.dy_km = self.tube.perimeter * minor_km / self.h
        self.dlat_km = self.dy_km
        self.radius_km = self.dy_km * self.h / math.pi
        self.v = 2.0 * math.pi * self.y_km / self.height_km
        #: Each row's distance from the spin axis, and its east-west scale
        #: against the chart.
        self.row_radius_km = major_km + minor_km * self.tube.x(self.v)
        self.row_scale = self.row_radius_km / major_km
        # A globe's radius of the same area (sqrt(pi R r) with a round tube).
        self.noise_scale_km = (math.sqrt(math.pi * major_km * minor_km) if self.tube.circle else
                               minor_km * math.sqrt(self.tube.surface_area(major_km / minor_km) / (4.0 * math.pi)))

    # -- cells -----------------------------------------------------------

    @cached_property
    def v2d(self):
        return np.repeat(self.v[:, None], self.w, axis=1)

    @cached_property
    def dlon_km(self):
        return np.repeat((self.cell_km * self.row_scale)[:, None], self.w, axis=1)

    @cached_property
    def cell_area_km2(self):
        return self.dlon_km * self.dy_km

    @cached_property
    def total_area_km2(self):
        return float(self.cell_area_km2.sum())

    @cached_property
    def world_area_km2(self):
        return float(self.cell_area_km2[self.inside].sum())

    @cached_property
    def xyz(self):
        return self.points(self.x2d_km, self.y2d_km)

    def points(self, x_km, y_km):
        """Noise coordinates of sheet points: the torus's own 3D points, in
        units of :attr:`noise_scale_km`, lifted off the equatorial plane."""
        u = 2.0 * math.pi * np.asarray(x_km, dtype=np.float64) / self.width_km
        v = 2.0 * math.pi * np.asarray(y_km, dtype=np.float64) / self.height_km
        reach = self.major_km + self.minor_km * self.tube.x(v)
        scale = self.noise_scale_km
        return np.stack([reach * np.cos(u) / scale, reach * np.sin(u) / scale,
                         self.minor_km * self.tube.z(v) / scale + NOISE_PLANE_Z], axis=-1)

    def _from_points(self, xyz):
        """Sheet km (east, north) of noise coordinates (:meth:`points`)."""
        p = np.asarray(xyz, dtype=float) * self.noise_scale_km
        z = p[..., 2] - NOISE_PLANE_Z * self.noise_scale_km
        u = np.arctan2(p[..., 1], p[..., 0])
        v = self.tube.v_of_theta(np.arctan2(z, np.hypot(p[..., 0], p[..., 1]) - self.major_km))
        return u / (2.0 * math.pi) * self.width_km, v / (2.0 * math.pi) * self.height_km

    # -- stencils ----------------------------------------------------------

    def gradient(self, field):
        de = (self.roll_x(field, -1) - self.roll_x(field, 1)) / (
            2.0 * self.cell_km * self.row_scale[:, None])
        dn = (self.roll_y(field, 1) - self.roll_y(field, -1)) / (2.0 * self.dy_km)
        return de, dn

    def divergence(self, ue, un):
        """The divergence on the curved surface: ``(1/rho) dF_u/du +
        (1/rho) d(rho F_v)/ds`` with ``rho = R + r x(v)``."""
        reach = self.row_radius_km[:, None]
        due = (self.roll_x(ue, -1) - self.roll_x(ue, 1)) / (
            2.0 * self.cell_km * self.row_scale[:, None])
        carried = np.asarray(un) * reach
        dvn = (self.roll_y(carried, 1) - self.roll_y(carried, -1)) / (2.0 * self.dy_km)
        return due + dvn / reach

    def smooth_km(self, field, length_km, isotropic=True):
        """The halving cascade of :meth:`PlanarGrid.smooth_km`, each row's
        east-west offsets as many km as its north-south ones."""
        o = max(1, int(round(float(length_km) / self.dy_km)))
        out = np.asarray(field, dtype=np.float64)
        columns = np.arange(self.w)
        width = self.cell_km * self.row_scale
        while o >= 1:
            step = np.rint(o * self.dy_km / width).astype(np.int64)[:, None]
            west = np.broadcast_to((columns[None, :] - step) % self.w, (self.h, self.w))
            east = np.broadcast_to((columns[None, :] + step) % self.w, (self.h, self.w))
            out = (out + np.take_along_axis(out, np.broadcast_to(west, out.shape), axis=-1)
                   + np.take_along_axis(out, np.broadcast_to(east, out.shape), axis=-1)
                   + self.roll_y(out, o) + self.roll_y(out, -o)) / 5.0
            o //= 2
        return out

    # -- distance ----------------------------------------------------------

    def mean_radius_km(self, va, vb):
        """The mean of ``R + r x(v)`` between two angles round the tube."""
        return self.major_km + self.minor_km * self.tube.mean_x_between(va, vb)

    def _true(self, x_from, y_from, dx, dy):
        """True (east, north) km of chart steps ``dx``, ``dy`` (nearest
        images) taken from chart points at ``y_from``."""
        va = 2.0 * math.pi * np.asarray(y_from, dtype=float) / self.height_km
        vb = va + 2.0 * math.pi * dy / self.height_km
        east = dx * self.mean_radius_km(va, vb) / self.major_km
        north = dy * self.dy_km / self.cell_km
        return east, north

    def offsets_km(self, x_km: float, y_km: float):
        east = self._nearest(self.x2d_km - float(x_km), self.width_km)
        north = self._nearest(self.y2d_km - float(y_km), self.height_km, north=True)
        return self._true(x_km, y_km, east, north)

    def distance_km(self, xa, ya, xb, yb):
        dx = self._nearest(np.asarray(xb, dtype=float) - np.asarray(xa, dtype=float), self.width_km)
        dy = self._nearest(np.asarray(yb, dtype=float) - np.asarray(ya, dtype=float),
                           self.height_km, north=True)
        east, north = self._true(xa, ya, dx, dy)
        return np.hypot(east, north)

    def great_circle_km(self, xyz_a, xyz_b):
        xa, ya = self._from_points(xyz_a)
        xb, yb = self._from_points(xyz_b)
        return self.distance_km(xa, ya, xb, yb)

    def _cells_squared(self, dr, dc, _seed_rows, rows):
        if self.tube.circle:
            va = self.v[rows]
            vb = va - dr * (2.0 * math.pi / self.h)
            radius = self.mean_radius_km(va, vb)
        else:
            radius = self._rows_mean_radius(rows, dr)
        east = dc * (2.0 * math.pi / self.w) * radius
        north = dr * self.dy_km
        return east * east + north * north

    @functools.cached_property
    def _row_integrals(self):
        return self.tube.x_integral(self.v), self.tube.x(self.v)

    def _rows_mean_radius(self, rows, dr):
        """:meth:`mean_radius_km` from row ``rows`` to row ``rows + dr``
        (whole rows), read from each row's running integral of x rather
        than the tube's table: the jump flood asks it for every cell many
        times."""
        integral, x = self._row_integrals
        steps = np.rint(dr).astype(np.intp)
        target = rows + steps
        wrapped = target % self.h
        # A row past the sheet's bottom edge is a turn further round the tube.
        far = integral[wrapped] - ((target - wrapped) // self.h) * (2.0 * math.pi * self.tube.mean_x)
        span = -steps * (2.0 * math.pi / self.h)
        safe = np.where(steps == 0, 1.0, span)
        mean = np.where(steps == 0, x[rows], (far - integral[rows]) / safe)
        return self.major_km + self.minor_km * mean

    def _squared_to_km(self, d2):
        return np.sqrt(d2)

    # -- noise ---------------------------------------------------------------

    def _tiled(self, sample):
        """The surface's own points are periodic both ways: no blending."""
        return sample(self.xyz)


def torus_size(get):
    """A doughnut planet's (major, minor) radii, km, from a setting reader,
    held to world/torus_world.py's ranges."""
    from .torus_world import MAJOR_KM, clean_radii
    return clean_radii(get("torus_major_km", MAJOR_KM[2]), get("torus_minor_km", None))


def torus_tube(get):
    """A doughnut planet's tube section from a setting reader
    (world/torus_world.py ``tube_from``)."""
    from .torus_world import tube_from
    return tube_from(get)


def _shift_fill(a, dy, dx):
    """``a`` shifted so out[i, j] = a[i - dy, j - dx], -1 where that falls
    off the sheet."""
    h, w = a.shape
    out = np.full_like(a, -1)
    if abs(dy) >= h or abs(dx) >= w:
        return out
    src_r = slice(max(0, -dy), h - max(0, dy))
    dst_r = slice(max(0, dy), h - max(0, -dy))
    src_c = slice(max(0, -dx), w - max(0, dx))
    dst_c = slice(max(0, dx), w - max(0, -dx))
    out[dst_r, dst_c] = a[src_r, src_c]
    return out


def sheet_cells(width_km: float, height_km: float, cells: int):
    """A sheet's columns and rows for about ``cells`` square cells."""
    width_km = float(width_km)
    height_km = float(height_km)
    aspect = width_km / height_km
    w = max(2, int(round(math.sqrt(cells * aspect))))
    h = max(2, int(round(w / aspect)))
    return w, h


def outline_mask(outline: str, w: int, h: int, mask_path: str = "") -> np.ndarray:
    """Which cells are the world for an outline."""
    outline = clean_outline(outline)
    if outline == "ellipse":
        x = ((np.arange(w) + 0.5) / w - 0.5) * 2.0
        y = ((np.arange(h) + 0.5) / h - 0.5) * 2.0
        return (x[None, :] ** 2 + y[:, None] ** 2) <= 1.0
    if outline == "mask":
        return _mask_from_picture(mask_path, w, h)
    return np.ones((h, w), dtype=bool)


def _mask_from_picture(path: str, w: int, h: int) -> np.ndarray:
    """An author's outline picture: light (and opaque) is the world."""
    from PIL import Image
    if not path:
        raise ValueError("a custom outline needs a picture")
    with Image.open(path) as image:
        image = image.convert("LA").resize((w, h), Image.Resampling.BILINEAR)
        values = np.asarray(image, dtype=np.float64)
    inside = (values[..., 0] >= 128.0) & (values[..., 1] >= 128.0)
    if not inside.any():
        raise ValueError("the outline picture holds no light cells")
    return inside


def _sheet_settings(get):
    """A flat world's sheet, outline and edge from a setting reader."""
    lo, hi = SIDE_KM_RANGE
    outline = clean_outline(get("flat_outline", "rectangle"))
    edge = clean_edge(get("flat_edge", "sea"), outline)
    if edge == "torus":
        # A doughnut's sheet: the circle of radius R and the way round the tube.
        major, minor = torus_size(get)
        return 2.0 * math.pi * major, torus_tube(get).perimeter * minor, outline, edge
    width_km = float(np.clip(float(get("flat_width_km", 6000.0)), lo, hi))
    height_km = float(np.clip(float(get("flat_height_km", 4000.0)), lo, hi))
    return width_km, height_km, outline, edge


def planar_grid_for(cfg) -> PlanarGrid:
    """The flat world's grid for a config: about as many cells as the
    config's globe grid would have (``width x height``), square, on the
    sheet the flat settings ask for."""
    width_km, height_km, outline, edge = _sheet_settings(
        lambda name, default: getattr(cfg, name, default))
    w, h = sheet_cells(width_km, height_km, int(cfg.width) * int(cfg.height))
    if edge == "torus":
        get = lambda name, default: getattr(cfg, name, default)  # noqa: E731
        return TorusGrid(w, h, *torus_size(get), tube=torus_tube(get))
    inside = outline_mask(outline, w, h, str(getattr(cfg, "flat_mask_path", "") or ""))
    return PlanarGrid(w, h, width_km / w, edge=edge, inside=inside)


def saved_planar_grid(config, width: int | None = None, height: int | None = None,
                      inside: np.ndarray | None = None) -> PlanarGrid:
    """A saved flat world's grid from its ``world_config.json`` mapping.

    Without ``width``/``height`` it is the grid the build made. With them it
    is the same sheet sampled ``width`` x ``height`` (a reader of a finer or
    coarser picture of the world): the cells keep the sheet's km, so a
    distance means the same at any sampling. ``inside`` is the saved outline
    when the caller has it; otherwise it is drawn again from the settings
    (a custom outline whose picture is gone is the whole sheet).
    """
    config = config or {}

    def get(name, default):
        return config.get(name, default) if config.get(name) is not None else default

    width_km, height_km, outline, edge = _sheet_settings(get)
    if width is None or height is None:
        cells = int(config.get("width") or 360) * int(config.get("height") or 180)
        width, height = sheet_cells(width_km, height_km, cells)
    width, height = int(width), int(height)
    if edge == "torus":
        return TorusGrid(width, height, *torus_size(get), tube=torus_tube(get))
    if inside is None or np.shape(inside) != (height, width):
        try:
            inside = outline_mask(outline, width, height,
                                  str(config.get("flat_mask_path") or ""))
        except (OSError, ValueError):
            inside = None
    return PlanarGrid(width, height, width_km / width, edge=edge, inside=inside)


# ---------------------------------------------------------------------------
# A sheet's measure, for the readers that measure in frame degrees
# ---------------------------------------------------------------------------

class Sheet:
    """A flat world's sheet as the readers of saved places measure it.

    Places are saved in frame degrees on a flat world (see the module's
    note); a reader that measures between them with a great circle, or
    sizes a cell by ``cos(latitude)``, reads a sphere the world is not.
    These are the sheet's own measures: straight km between two frame
    points (the nearest way round on a torus), and every cell the same
    size at any row. ``Sheet`` is only ever made for a flat world
    (:func:`sheet_of`); a globe's reader that is handed None measures as
    it always did.
    """

    __slots__ = ("width_km", "height_km", "wraps", "wraps_y", "torus", "tube")

    def __init__(self, width_km: float, height_km: float, wraps: bool = False, wraps_y: bool | None = None,
                 torus: tuple | None = None, tube=None):
        self.width_km = float(width_km)
        self.height_km = float(height_km)
        self.wraps = bool(wraps)
        self.wraps_y = self.wraps if wraps_y is None else bool(wraps_y)
        #: A doughnut planet's (major, minor) radii, km: its sheet is the
        #: chart of :class:`TorusGrid` and measures by that grid's metric.
        self.torus = None if torus is None else (float(torus[0]), float(torus[1]))
        self.tube = None
        if self.torus:
            from .torus_shape import CIRCLE
            self.wraps = self.wraps_y = True
            self.tube = CIRCLE if tube is None else tube

    def __repr__(self) -> str:
        axes = ", wraps_y=False" if self.wraps != self.wraps_y else ""
        if self.torus:
            axes += f", torus=({self.torus[0]:g}, {self.torus[1]:g})"
        return f"Sheet({self.width_km:g}, {self.height_km:g}, wraps={self.wraps}{axes})"

    def __eq__(self, other) -> bool:
        return isinstance(other, Sheet) and self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def key(self) -> tuple:
        """What a memo keys a sheet's reading by."""
        key = ("sheet", self.width_km, self.height_km, self.wraps)
        if self.torus:
            return (*key, "torus", *self.torus, *self.tube.coefficients)
        return (*key, "ring") if self.wraps != self.wraps_y else key

    def offsets(self, lat1, lon1, lat2, lon2):
        """(east, north) km from the first frame point to the second."""
        east = (np.asarray(lon2, dtype=float) - np.asarray(lon1, dtype=float)) / 360.0 * self.width_km
        north = (np.asarray(lat2, dtype=float) - np.asarray(lat1, dtype=float)) / 180.0 * self.height_km
        if self.wraps:
            east = east - self.width_km * np.round(east / self.width_km)
        if self.wraps_y:
            north = north - self.height_km * np.round(north / self.height_km)
        if self.torus:
            # The doughnut's metric (TorusGrid): the east-west run at the
            # mean distance from the spin axis over the rows crossed.
            major, minor = self.torus
            va = np.asarray(lat1, dtype=float) * math.pi / 90.0
            vb = va + 2.0 * math.pi * north / self.height_km
            east = east * (major + minor * self.tube.mean_x_between(va, vb)) / major
            north = north * (self.tube.perimeter * minor) / self.height_km
        return east, north

    def km(self, lat1, lon1, lat2, lon2):
        """Straight km between frame points; arrays broadcast, scalars give a float."""
        east, north = self.offsets(lat1, lon1, lat2, lon2)
        out = np.hypot(east, north)
        return float(out) if np.ndim(out) == 0 else out

    def area_km2(self, points) -> float:
        """The ground inside an outline of [lon, lat] frame points, its corners
        unrolled step by step the nearest way round (web/map-geometry.js
        ``groundAreaKm2``); on a doughnut, at the scale of its middle."""
        rows = [(float(point[0]), float(point[1])) for point in points if len(point) >= 2]
        if len(rows) < 3:
            return 0.0
        chart = Sheet(self.width_km, self.height_km, self.wraps, self.wraps_y)
        x, y, twice, chain = 0.0, 0.0, 0.0, [(0.0, 0.0)]
        for (lon0, lat0), (lon1, lat1) in zip(rows, rows[1:]):
            east, north = chart.offsets(lat0, lon0, lat1, lon1)
            x, y = x + float(east), y + float(north)
            chain.append((x, y))
        for (ax, ay), (bx, by) in zip(chain, chain[1:] + chain[:1]):
            twice += ax * by - bx * ay
        area = abs(twice) / 2.0
        if self.torus:
            middle = rows[0][1] + (min(y for _, y in chain) + max(y for _, y in chain)) / 2.0 * 180.0 / self.height_km
            east, _ = self.offsets(middle, 0.0, middle, 1.0)
            _, north = self.offsets(middle - 0.5, 0.0, middle + 0.5, 0.0)
            area *= abs(float(east) * float(north)) / (self.width_km / 360.0 * self.height_km / 180.0)
        return area

    def step(self, lat: float, lon: float, east_km: float, north_km: float):
        """The frame point (lat, lon) a move of ``east_km`` and ``north_km``
        from another comes to, or None where it leaves by an edge that does
        not join another."""
        across, _ = self.offsets(lat, lon, lat, float(lon) + 1.0)
        _, up = self.offsets(lat, lon, float(lat) + 1.0, lon)
        lat, lon = float(lat) + north_km / float(up), float(lon) + east_km / float(across)
        if (abs(lat) > 90.0 and not self.wraps_y) or (abs(lon) > 180.0 and not self.wraps):
            return None
        if abs(lat) > 90.0:
            lat = (lat + 90.0) % 180.0 - 90.0
        if abs(lon) > 180.0:
            lon = (lon + 180.0) % 360.0 - 180.0
        return lat, lon

    def forward_km(self, lat, lon):
        """Frame degrees as (east, north) km from the sheet's middle: the
        plane a city or a closer map of a flat world is framed on (the
        ``forward_km`` of the globe's equal-area frames)."""
        return (np.asarray(lon, dtype=float) / 360.0 * self.width_km,
                np.asarray(lat, dtype=float) / 180.0 * self.height_km)

    def inverse_km(self, x_km, y_km):
        """(east, north) km from the sheet's middle as frame degrees (lat, lon)."""
        return (np.asarray(y_km, dtype=float) / self.height_km * 180.0,
                np.asarray(x_km, dtype=float) / self.width_km * 360.0)

    @property
    def radius_km(self) -> float:
        """The equivalent radius the globe's readers size a cell by: its
        ``pi * r / h`` is the sheet's cell at any sampling."""
        return self.height_km / math.pi

    def dx_km(self, width: int) -> float:
        """A cell's east-west km when the sheet is ``width`` cells across."""
        return self.width_km / max(int(width), 1)

    def dy_km(self, height: int) -> float:
        """A cell's north-south km when the sheet is ``height`` cells down."""
        return self.height_km / max(int(height), 1)

    def cell_km2(self, height: int, width: int) -> float:
        """Every cell's area, km², at that sampling: on a doughnut the
        mean cell's (its cells differ; :class:`TorusGrid` has each one)."""
        if self.torus:
            major, minor = self.torus
            area = (4.0 * math.pi ** 2 * major * minor if self.tube.circle
                    else self.tube.surface_area(major / minor) * minor * minor)
            return area / max(int(height) * int(width), 1)
        return self.dx_km(width) * self.dy_km(height)


def torus_components(mask, wrap_rows=True):
    """Yield each connected patch's native cells and a continuous drawing frame.

    Use the smallest interval containing its rows and columns. Where a patch
    occupies a complete axis there is no empty cut and the native seam stays.
    """
    from .contact import label_landmasses
    mask = np.asarray(mask, dtype=bool)
    labels = label_landmasses(mask, wrap_rows=wrap_rows)
    indices = np.flatnonzero(mask)
    if not indices.size:
        return
    ids = labels.ravel()[indices]
    order = np.argsort(ids, kind="stable")
    cells = np.column_stack(np.unravel_index(indices[order], mask.shape))
    for native in np.split(cells, np.flatnonzero(np.diff(ids[order])) + 1):
        drawing = native.copy()
        for axis, length in enumerate(mask.shape):
            if axis == 0 and not wrap_rows:
                continue
            values = np.unique(native[:, axis])
            gaps = np.diff(values, append=values[0] + length)
            if gaps[-1] == gaps.max():
                continue
            start = values[(np.argmax(gaps) + 1) % len(values)]
            drawing[:, axis] = (native[:, axis] - start) % length + start
            if drawing[:, axis].mean() >= length:
                drawing[:, axis] -= length
        yield native, drawing


def torus_parts(grid, mask, min_area_km2=0.0):
    """Components measured in the same frame in which a seam-crossing patch is drawn."""
    parts = []
    for cells, drawing in torus_components(mask, grid.wraps_y):
        area = (float(grid.cell_area_km2[cells[:, 0], cells[:, 1]].sum())
                if getattr(grid, "torus", None) else len(cells) * grid.cell_km ** 2)
        if area < min_area_km2:
            continue
        mean = drawing.mean(axis=0)
        row, col = (mean + 0.5) % (grid.h, grid.w)
        middle = cells[int(np.argmin(((drawing - mean) ** 2).sum(axis=1)))]
        parts.append({"cells": cells, "middle": middle, "area_km2": area,
                      "centroid_lat": 90.0 - row * 180.0 / grid.h,
                      "centroid_lon": col * 360.0 / grid.w - 180.0,
                      "lat_min": float(grid.lat_deg[cells[:, 0]].min()),
                      "lat_max": float(grid.lat_deg[cells[:, 0]].max()),
                      "span_cells": np.ptp(drawing, axis=0)})
    return sorted(parts, key=lambda part: -part["area_km2"])


def sheet_line_runs(points, periods, bounds, wraps, wraps_y=True):
    """A sheet polyline in a rectangular viewport, including each visible torus copy.

    Points and periods use the same x/y units. Bounds are xmin, ymin, xmax, ymax.
    The two axes can cross their seams in the same segment.
    """
    from .vector_map import clip_line
    line = np.asarray(points, dtype=float)
    if line.size == 0:
        return
    periods = np.asarray(periods, dtype=float)
    low, high = np.asarray(bounds[:2]), np.asarray(bounds[2:])
    if wraps:
        line = line.copy()
        axes = slice(None) if wraps_y else slice(0, 1)
        line[:, axes] = np.unwrap(line[:, axes] / periods[axes], axis=0, period=1.0) * periods[axes]
        first = np.ceil((low - line.max(axis=0)) / periods).astype(int)
        last = np.floor((high - line.min(axis=0)) / periods).astype(int)
        if not wraps_y:
            first[1] = last[1] = 0
    else:
        first = last = (0, 0)
    for x in range(first[0], last[0] + 1):
        for y in range(first[1], last[1] + 1):
            pieces = [line + periods * (x, y)]
            for axis in (0, 1):
                for edge, greater in ((low[axis], True), (high[axis], False)):
                    pieces = [run for piece in pieces for run in clip_line(piece, axis, edge, greater)]
            yield from pieces


def sheet_grid(sheet: "Sheet", height: int, width: int) -> PlanarGrid:
    """The sheet as a grid of ``height`` x ``width`` square cells, for the
    readers that take a plane (world/decision_maps.py ``plane``,
    world/species_ranges.py ``Habitat``) handed only the sheet: its cells,
    and its east and west edges joined only on a torus."""
    if sheet.torus:
        return TorusGrid(int(width), int(height), *sheet.torus, tube=sheet.tube)
    return PlanarGrid(int(width), int(height), sheet.dx_km(width),
                      edge="wrap" if sheet.wraps_y else "ring" if sheet.wraps else "sea")


def sheet_of(source) -> "Sheet | None":
    """The sheet of a flat world, or None for a globe or a disc.

    ``source`` is a grid (a :class:`PlanarGrid`), a world's folder, its
    saved config as a mapping or a config object."""
    if source is None:
        return None
    if getattr(source, "plane", False) and hasattr(source, "width_km"):
        return Sheet(source.width_km, source.height_km, getattr(source, "wraps", False), getattr(source, "wraps_y", None),
                     torus=getattr(source, "torus", None), tube=getattr(source, "tube", None))
    from .grid_for import is_flat, world_config
    if not is_flat(source):
        return None
    if hasattr(source, "world_shape") and not isinstance(source, Mapping):
        get = lambda name, default: getattr(source, name, default)  # noqa: E731
    else:
        config = world_config(source) or {}
        get = lambda name, default: (config.get(name, default)  # noqa: E731
                                     if config.get(name) is not None else default)
    width_km, height_km, _outline, edge = _sheet_settings(get)
    torus = torus_size(get) if edge == "torus" else None
    return Sheet(width_km, height_km, edge in WRAPPING, edge in WRAPPING_Y, torus=torus,
                 tube=torus_tube(get) if torus else None)


_MEASURING: contextvars.ContextVar = contextvars.ContextVar("planar_sheet", default=None)


def current_sheet() -> "Sheet | None":
    """The sheet the readers inside :func:`measuring` measure on, or None."""
    return _MEASURING.get()


@contextlib.contextmanager
def measuring(sheet: "Sheet | None"):
    """Measure on ``sheet`` while inside, for readers whose distances are
    deep in a call chain that takes only a radius (world/markets.py). With
    None (a globe) nothing changes."""
    if sheet is None:
        yield
        return
    token = _MEASURING.set(sheet)
    try:
        yield
    finally:
        _MEASURING.reset(token)
