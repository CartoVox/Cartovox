"""Frames: the grid a map is sampled on, and where each of its cells lies.

The world is sampled on one equirectangular grid (``sphere.Grid``): rows of
latitude, columns of longitude that wrap at the date line. A continent is
not; it has its own equal-area grid centred on itself (docs/continent-maps.md).
A frame is what a reader, classifier or painter asks instead of assuming the
first:

* per-cell latitude and longitude, as 2-D arrays;
* each cell's width, height and area on the ground, in km;
* whether the grid wraps east-west;
* neighbour shifts that wrap where it wraps and clamp where it does not;
* where a latitude and longitude, or a cell of another frame, falls on it.

``GlobalFrame`` is today's ``Grid`` exactly: every number is the Grid's own,
bit for bit, so moving a reader onto a frame changes nothing it draws.
``LAEAFrame`` is a Lambert azimuthal equal-area grid of square cells of fixed
kilometres, centred on any latitude and longitude, through the projection in
``crs.py``. It has no seam and no pole row, and every cell has the same area.
"""

from __future__ import annotations

import math
from functools import cached_property

import numpy as np


class Frame:
    """A grid of ``h`` rows by ``w`` columns on a sphere of ``radius_km``.

    Subclasses provide the geometry (``lat``/``lon`` and the cell sizes) and
    the two position mappings, ``fractions`` and ``lonlat_at``; the shifts and
    placement below are written once on top of them.
    """

    w: int
    h: int
    radius_km: float
    wraps: bool = False

    @property
    def shape(self) -> tuple[int, int]:
        return self.h, self.w

    # -- geometry (subclasses) --------------------------------------------

    @cached_property
    def lat_deg(self) -> np.ndarray:
        """Latitude of every cell centre, degrees, shape (h, w)."""
        raise NotImplementedError

    @cached_property
    def lon_deg(self) -> np.ndarray:
        """Longitude of every cell centre in [-180, 180), degrees, (h, w)."""
        raise NotImplementedError

    @cached_property
    def lat(self) -> np.ndarray:
        return np.deg2rad(self.lat_deg)

    @cached_property
    def lon(self) -> np.ndarray:
        return np.deg2rad(self.lon_deg)

    @property
    def cell_width_km(self):
        """East-west ground width of each cell (an array or a scalar)."""
        raise NotImplementedError

    @property
    def cell_height_km(self):
        """North-south ground height of each cell (an array or a scalar)."""
        raise NotImplementedError

    @property
    def cell_area_km2(self) -> np.ndarray:
        raise NotImplementedError

    def fractions(self, lat, lon):
        """Where a latitude/longitude falls, as fractions of the frame's
        width and height: (0, 0) is the frame's north-west corner and (1, 1)
        its south-east. A point off the frame falls outside [0, 1]; one the
        projection cannot reach is NaN."""
        raise NotImplementedError

    def lonlat_at(self, fx, fy):
        """Latitude and longitude (degrees) at fractions of the frame; the
        inverse of ``fractions``. Returns ``(lat, lon)``."""
        raise NotImplementedError

    def same_grid(self, other) -> bool:
        """Whether ``other`` samples exactly the same cells."""
        return other is self

    def scaled(self, scale: int) -> "Frame":
        """The same extent sampled ``scale`` times more finely per side, the
        grid a density redraw is painted on."""
        raise NotImplementedError

    # -- placement --------------------------------------------------------

    def cell_xy(self, rows, cols, source: "Frame | None" = None):
        """Position of cells of ``source`` (this frame when None), in this
        frame's cell units: cell (r, c) of this frame is centred at
        (c + 0.5, r + 0.5). Multiply by pixels per cell to draw.

        A record saved against the world's grid (a town, a geosite, a focal
        zone) is placed through its latitude and longitude, so a map drawn on
        another frame puts it where it is on the ground. On its own grid the
        position is the cell arithmetic itself, unchanged.
        """
        if source is None or self.same_grid(source):
            return cols + 0.5, rows + 0.5
        return self.from_frame_xy(np.asarray(cols, dtype=float) + 0.5,
                                  np.asarray(rows, dtype=float) + 0.5, source)

    def from_frame_xy(self, x, y, source: "Frame | None"):
        """Positions in ``source``'s cell units (a line's points, a cell's
        centre) in this frame's cell units; unchanged on the same grid."""
        if source is None or self.same_grid(source):
            return x, y
        lat, lon = source.lonlat_at(np.asarray(x, dtype=float) / source.w,
                                    np.asarray(y, dtype=float) / source.h)
        fx, fy = self.fractions(lat, lon)
        return fx * self.w, fy * self.h

    def wrapped_dx(self, dx, width: int | None = None):
        """Horizontal distance in cells, the short way round where it wraps."""
        width = self.w if width is None else width
        return np.minimum(dx, width - dx) if self.wraps else dx

    def copies(self, width: int) -> tuple:
        """Horizontal offsets to draw a mark at on a picture ``width`` wide:
        once more each side where the frame wraps, so a mark on the date line
        shows on both edges; once where it does not."""
        return (-width, 0, width) if self.wraps else (0,)

    # -- neighbourhoods ---------------------------------------------------

    def shift_x(self, a, n: int):
        """``a`` moved ``n`` columns east (out[:, j] = a[:, j - n]): wrapping
        where the frame wraps, repeating the edge column where it does not."""
        if self.wraps:
            return np.roll(a, n, axis=1)
        return _clamped_shift(np.asarray(a), int(n), axis=1)

    def shift_y(self, a, n: int, *, edge: str = "clamp", fill=0.0):
        """``a`` moved ``n`` rows south (out[i] = a[i - n]).

        ``edge`` says what enters at the top or bottom: ``"clamp"`` repeats
        the edge row, ``"fill"`` puts ``fill`` there, and ``"reflect"`` on a
        global frame comes back over the pole, half the world round (the
        Grid's own pole rule); a frame without poles clamps for it.
        """
        a = np.asarray(a)
        n = int(n)
        if edge == "fill":
            out = np.roll(a, n, axis=0)
            if n > 0:
                out[:n] = fill
            elif n < 0:
                out[n:] = fill
            return out
        return _clamped_shift(a, n, axis=0)

    def shift(self, a, dy: int, dx: int, *, fill=0.0):
        """The neighbour ``dy`` rows down and ``dx`` columns right of each
        cell (out[i, j] = a[i + dy, j + dx]); rows beyond the top or bottom
        read ``fill``, columns wrap or clamp as the frame does."""
        a = np.asarray(a)
        if self.wraps:
            out = np.roll(a, shift=(-dy, -dx), axis=(0, 1))
        else:
            out = _clamped_shift(np.roll(a, -dy, axis=0), -dx, axis=1)
        if dy > 0:
            out[-dy:, :] = fill
        elif dy < 0:
            out[:-dy, :] = fill
        return out

    def pad_x(self, a, n: int):
        """``a`` with ``n`` columns added on each side: the far side's
        columns where the frame wraps, the edge column repeated where not."""
        if n < 1:
            return a
        if self.wraps:
            return np.concatenate([a[:, -n:], a, a[:, :n]], axis=1)
        return np.pad(a, ((0, 0), (n, n)), mode="edge")

    def neighbors8(self, a):
        """The 8 neighbours in fixed order (N, NE, E, SE, S, SW, W, NW)."""
        n = self.shift_y(a, 1, edge="reflect")
        s = self.shift_y(a, -1, edge="reflect")
        return np.stack([
            n, self.shift_x(n, -1), self.shift_x(a, -1), self.shift_x(s, -1),
            s, self.shift_x(s, 1), self.shift_x(a, 1), self.shift_x(n, 1),
        ])

    # -- windows ----------------------------------------------------------

    def window(self, rows: slice, cols: slice) -> "Frame":
        """The cells ``[rows, cols]`` as a frame of their own (no wrap)."""
        return WindowFrame(self, rows, cols)


def shift_x(values, n: int, frame: Frame | None = None):
    """``values`` moved ``n`` columns east on ``frame``. None is the saved
    world's own grid, which wraps: the painters' default."""
    return np.roll(values, n, axis=1) if frame is None else frame.shift_x(values, n)


def _clamped_shift(a: np.ndarray, n: int, axis: int) -> np.ndarray:
    """out[..., j] = a[..., clip(j - n)] along ``axis``."""
    size = a.shape[axis]
    if n == 0 or size == 0:
        return a.copy()
    index = np.clip(np.arange(size) - n, 0, size - 1)
    return np.take(a, index, axis=axis)


class GlobalFrame(Frame):
    """The world's equirectangular grid: ``sphere.Grid``, as a frame.

    Every array is the Grid's own (same arithmetic, same bits), and the
    shifts are the Grid's: longitude wraps, ``edge="reflect"`` crosses the
    pole as ``Grid.roll_y`` does.
    """

    wraps = True

    def __init__(self, width: int, height: int, radius_km: float, *, grid=None):
        self.w = int(width)
        self.h = int(height)
        self.radius_km = float(radius_km)
        if grid is not None:
            if (grid.w, grid.h) != (self.w, self.h) or float(grid.radius_km) != self.radius_km:
                raise ValueError("the grid does not match the frame")
            self.__dict__["grid"] = grid

    @classmethod
    def of(cls, grid) -> "GlobalFrame":
        """The frame of an existing Grid, sharing its arrays."""
        return cls(grid.w, grid.h, grid.radius_km, grid=grid)

    @cached_property
    def grid(self):
        from .sphere import Grid
        return Grid(self.w, self.h, self.radius_km)

    def __repr__(self) -> str:
        return f"GlobalFrame({self.w}x{self.h}, radius {self.radius_km:g} km)"

    def same_grid(self, other) -> bool:
        return (isinstance(other, GlobalFrame) and other.w == self.w
                and other.h == self.h and other.radius_km == self.radius_km)

    def scaled(self, scale: int) -> "GlobalFrame":
        return GlobalFrame(self.w * int(scale), self.h * int(scale), self.radius_km)

    @property
    def row_lat_deg(self) -> np.ndarray:
        """Latitude of each row, (h,): the Grid's 1-D ``lat_deg``."""
        return self.grid.lat_deg

    @property
    def col_lon_deg(self) -> np.ndarray:
        """Longitude of each column, (w,): the Grid's 1-D ``lon_deg``."""
        return self.grid.lon_deg

    @cached_property
    def lat_deg(self):
        return self.grid.lat2d_deg

    @cached_property
    def lon_deg(self):
        return self.grid.lon2d_deg

    @cached_property
    def lat(self):
        return self.grid.lat2d

    @cached_property
    def lon(self):
        return self.grid.lon2d

    @property
    def cell_width_km(self):
        return self.grid.dlon_km

    @property
    def cell_height_km(self):
        return self.grid.dlat_km

    @property
    def cell_area_km2(self):
        return self.grid.cell_area_km2

    def fractions(self, lat, lon):
        # The arithmetic the world painters have always used, so a mark
        # placed through the frame lands on the same pixel.
        return (lon + 180.0) / 360.0, (90.0 - lat) / 180.0

    def lonlat_at(self, fx, fy):
        return 90.0 - np.asarray(fy) * 180.0, np.asarray(fx) * 360.0 - 180.0

    def shift_y(self, a, n: int, *, edge: str = "clamp", fill=0.0):
        if edge == "reflect":
            return self.grid.roll_y(a, n)
        return super().shift_y(a, n, edge=edge, fill=fill)

    def neighbors8(self, a):
        return self.grid.neighbors8(a)


class LAEAFrame(Frame):
    """A Lambert azimuthal equal-area grid of square ``cell_km`` cells.

    The projection is ``crs.py``'s LAEA on a sphere of the planet's radius,
    centred on ``lat0``/``lon0`` (degrees). Plane x runs east and y north in
    km from the centre; cell (r, c) is centred at
    ``x = x_min_km + (c + 0.5) * cell_km``, ``y = y_max_km - (r + 0.5) * cell_km``.
    By default the grid is centred on the projection centre; a tile of a
    larger frame passes its own corner.

    Equal-area means every cell covers exactly ``cell_km**2`` of the sphere.
    The frame never wraps: a centre on the pole or the date line is an
    ordinary point of the plane.

    **On a flat world's sheet** (docs/design/flat-worlds.md section 14) a
    frame made while :func:`world.planar_grid.measuring` holds the sheet,
    or given ``sheet``, is a window of the sheet itself: no projection, x
    and y are straight km from the centre (its frame degrees), the cells
    are the sheet's own size everywhere, and a point past a sheet that is
    not a torus reads the sheet's edge (the edge cells repeat, as the
    sheet's own stencils do). On a torus the window wraps east-west and
    north-south.
    """

    wraps = False

    def __init__(self, lat0: float, lon0: float, cell_km: float, width: int, height: int,
                 radius_km: float, *, x_min_km: float | None = None,
                 y_max_km: float | None = None, sheet=None):
        if not (math.isfinite(lat0) and abs(lat0) <= 90.0 and math.isfinite(lon0)):
            raise ValueError("an LAEA frame needs a finite centre on the sphere")
        if not (cell_km > 0 and radius_km > 0 and int(width) > 0 and int(height) > 0):
            raise ValueError("an LAEA frame needs positive cells, size and radius")
        self.lat0 = float(lat0)
        self.lon0 = float((lon0 + 180.0) % 360.0 - 180.0)
        self.cell_km = float(cell_km)
        self.w = int(width)
        self.h = int(height)
        self.radius_km = float(radius_km)
        self.x_min_km = float(-self.w * self.cell_km / 2.0 if x_min_km is None else x_min_km)
        self.y_max_km = float(self.h * self.cell_km / 2.0 if y_max_km is None else y_max_km)
        from .crs import CRS, LAMBERT_AZIMUTHAL_EQUAL_AREA
        self.crs = CRS(name="Continent frame", kind=LAMBERT_AZIMUTHAL_EQUAL_AREA,
                       datum="sphere", a=self.radius_km * 1000.0, f=0.0,
                       lat0=self.lat0, lon0=self.lon0)
        if sheet is None:
            from .planar_grid import current_sheet
            sheet = current_sheet()
        #: A flat world's sheet (world/planar_grid.py ``Sheet``), or None on
        #: a globe or a disc.
        self.sheet = sheet

    def __repr__(self) -> str:
        return (f"LAEAFrame({self.w}x{self.h} of {self.cell_km:g} km at "
                f"{self.lat0:g}, {self.lon0:g})")

    def same_grid(self, other) -> bool:
        return (isinstance(other, LAEAFrame)
                and (other.lat0, other.lon0, other.cell_km, other.w, other.h,
                     other.radius_km, other.x_min_km, other.y_max_km)
                == (self.lat0, self.lon0, self.cell_km, self.w, self.h,
                    self.radius_km, self.x_min_km, self.y_max_km)
                and other.sheet == self.sheet)

    def scaled(self, scale: int) -> "LAEAFrame":
        scale = int(scale)
        return LAEAFrame(self.lat0, self.lon0, self.cell_km / scale, self.w * scale,
                         self.h * scale, self.radius_km, x_min_km=self.x_min_km,
                         y_max_km=self.y_max_km, sheet=self.sheet)

    # -- the plane --------------------------------------------------------

    def forward_km(self, lat, lon):
        """Plane (x, y) in km of latitude/longitude in degrees; NaN at the
        antipode, which the projection spreads into a circle."""
        if self.sheet is not None:
            return self.sheet.offsets(self.lat0, self.lon0, lat, lon)
        east, north = self.crs.from_lonlat(np.asarray(lon, dtype=float),
                                           np.asarray(lat, dtype=float), datum=False)
        return east / 1000.0, north / 1000.0

    def inverse_km(self, x, y):
        """Latitude and longitude (degrees) of plane km; NaN beyond the
        projection's reach (2 radii from the centre). Returns (lat, lon)."""
        if self.sheet is not None:
            return sheet_degrees(self.sheet, self.lat0, self.lon0, x, y)
        lon, lat = self.crs.to_lonlat(np.asarray(x, dtype=float) * 1000.0,
                                      np.asarray(y, dtype=float) * 1000.0, datum=False)
        return lat, lon

    @cached_property
    def x_km(self) -> np.ndarray:
        """Plane x of each column's centre, (w,)."""
        return self.x_min_km + (np.arange(self.w) + 0.5) * self.cell_km

    @cached_property
    def y_km(self) -> np.ndarray:
        """Plane y of each row's centre, (h,)."""
        return self.y_max_km - (np.arange(self.h) + 0.5) * self.cell_km

    @cached_property
    def _centres(self):
        x, y = np.meshgrid(self.x_km, self.y_km)
        return self.inverse_km(x, y)

    @cached_property
    def lat_deg(self):
        return self._centres[0]

    @cached_property
    def lon_deg(self):
        return self._centres[1]

    def _ground_km(self, x0, y0, x1, y1):
        if self.sheet is not None:
            return np.hypot(np.asarray(x1) - np.asarray(x0), np.asarray(y1) - np.asarray(y0))
        lat0, lon0 = self.inverse_km(x0, y0)
        lat1, lon1 = self.inverse_km(x1, y1)
        return _great_circle_km(lat0, lon0, lat1, lon1, self.radius_km)

    @cached_property
    def cell_width_km(self):
        """Ground distance across each cell between its west and east edge
        midpoints. Equal-area cells are not equal-shape: away from the
        centre a cell is stretched along its circle round the centre and
        squeezed towards it, so this differs from ``cell_km``."""
        x, y = np.meshgrid(self.x_km, self.y_km)
        half = self.cell_km / 2.0
        return self._ground_km(x - half, y, x + half, y)

    @cached_property
    def cell_height_km(self):
        """Ground distance across each cell between its south and north
        edge midpoints."""
        x, y = np.meshgrid(self.x_km, self.y_km)
        half = self.cell_km / 2.0
        return self._ground_km(x, y - half, x, y + half)

    @cached_property
    def cell_area_km2(self):
        """Every cell's area on the sphere: exactly ``cell_km**2``, which is
        what equal-area means (NaN for a cell the projection cannot reach)."""
        area = np.full(self.shape, self.cell_km * self.cell_km)
        return np.where(np.isfinite(self.lat_deg), area, np.nan)

    def fractions(self, lat, lon):
        x, y = self.forward_km(lat, lon)
        return ((x - self.x_min_km) / (self.w * self.cell_km),
                (self.y_max_km - y) / (self.h * self.cell_km))

    def lonlat_at(self, fx, fy):
        x = self.x_min_km + np.asarray(fx, dtype=float) * self.w * self.cell_km
        y = self.y_max_km - np.asarray(fy, dtype=float) * self.h * self.cell_km
        return self.inverse_km(x, y)


class WindowFrame(Frame):
    """The cells ``[rows, cols]`` of a parent frame, which never wrap."""

    wraps = False

    def __init__(self, parent: Frame, rows: slice, cols: slice):
        r0, r1, rstep = rows.indices(parent.h)
        c0, c1, cstep = cols.indices(parent.w)
        if rstep != 1 or cstep != 1 or r1 <= r0 or c1 <= c0:
            raise ValueError("a window is a nonempty block of whole rows and columns")
        self.parent = parent
        self.row0, self.col0 = r0, c0
        self.h, self.w = r1 - r0, c1 - c0
        self.radius_km = parent.radius_km
        self._rows, self._cols = slice(r0, r1), slice(c0, c1)

    def __repr__(self) -> str:
        return f"WindowFrame({self._rows.start}:{self._rows.stop}, {self._cols.start}:{self._cols.stop} of {self.parent!r})"

    def same_grid(self, other) -> bool:
        return (isinstance(other, WindowFrame) and other.parent.same_grid(self.parent)
                and (other.row0, other.col0, other.h, other.w)
                == (self.row0, self.col0, self.h, self.w))

    def scaled(self, scale: int) -> "WindowFrame":
        scale = int(scale)
        return WindowFrame(self.parent.scaled(scale),
                           slice(self.row0 * scale, (self.row0 + self.h) * scale),
                           slice(self.col0 * scale, (self.col0 + self.w) * scale))

    def _cut(self, values):
        values = np.asarray(values)
        if values.ndim == 0:
            return values
        if values.shape == self.parent.shape:
            return values[self._rows, self._cols]
        if values.shape == (1, self.parent.w):
            return values[:, self._cols]
        if values.shape == (self.parent.h, 1):
            return values[self._rows]
        raise ValueError("a window cuts only fields on its parent's grid")

    @cached_property
    def lat_deg(self):
        return self._cut(self.parent.lat_deg)

    @cached_property
    def lon_deg(self):
        return self._cut(self.parent.lon_deg)

    @property
    def cell_width_km(self):
        return self._cut(np.broadcast_to(self.parent.cell_width_km, self.parent.shape))

    @property
    def cell_height_km(self):
        return self._cut(np.broadcast_to(self.parent.cell_height_km, self.parent.shape))

    @property
    def cell_area_km2(self):
        return self._cut(self.parent.cell_area_km2)

    def fractions(self, lat, lon):
        fx, fy = self.parent.fractions(lat, lon)
        return ((fx * self.parent.w - self.col0) / self.w,
                (fy * self.parent.h - self.row0) / self.h)

    def lonlat_at(self, fx, fy):
        return self.parent.lonlat_at(
            (np.asarray(fx, dtype=float) * self.w + self.col0) / self.parent.w,
            (np.asarray(fy, dtype=float) * self.h + self.row0) / self.parent.h)

    def cell_xy(self, rows, cols, source: Frame | None = None):
        if source is not None and source.same_grid(self.parent):
            return cols + 0.5 - self.col0, rows + 0.5 - self.row0
        return super().cell_xy(rows, cols, source)


#: How far inside a sheet's edge a point past it is read, in frame degrees:
#: the edge cell itself, never the cell across the sheet.
_EDGE_DEG = 1e-9


def sheet_degrees(sheet, lat0: float, lon0: float, x, y):
    """Frame degrees (lat, lon) of a point ``x``, ``y`` km east and north of
    the frame point ``lat0``, ``lon0`` on a flat world's sheet. Past the
    edge of a sheet that is not a torus a point reads the edge; on a torus
    it comes round the other side."""
    lat = lat0 + np.asarray(y, dtype=float) / sheet.height_km * 180.0
    lon = lon0 + np.asarray(x, dtype=float) / sheet.width_km * 360.0
    if sheet.wraps:
        lat = (lat + 90.0) % 180.0 - 90.0 if sheet.wraps_y else np.clip(lat, -90.0, 90.0)
        lon = (lon + 180.0) % 360.0 - 180.0
    else:
        lat = np.clip(lat, -90.0 + _EDGE_DEG, 90.0 - _EDGE_DEG)
        lon = np.clip(lon, -180.0 + _EDGE_DEG, 180.0 - _EDGE_DEG)
    return lat, lon


def _great_circle_km(lat0, lon0, lat1, lon1, radius_km):
    """Haversine distance, which keeps its digits for short arcs."""
    p0, p1 = np.radians(lat0), np.radians(lat1)
    dp = p1 - p0
    dl = np.radians(lon1) - np.radians(lon0)
    s = np.sin(dp / 2.0) ** 2 + np.cos(p0) * np.cos(p1) * np.sin(dl / 2.0) ** 2
    return 2.0 * radius_km * np.arcsin(np.sqrt(np.clip(s, 0.0, 1.0)))

