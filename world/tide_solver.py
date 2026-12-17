"""Real tides: the linear shallow-water tide on a world's own sea floor.

``world/tides.py`` gives every coast a typical *range*: the equilibrium tide
scaled up by shelves and funnels. It cannot say when high water comes, where
the tide wheels round an amphidrome, or how high the sea stands at four in
the afternoon. This module solves the tide itself, as an ocean-tide model
does, and keeps the answer as a derived cache beside the world
(``.tides-cache/``); ``world_data.npz`` is never written.

The model, and why each part is there:

* **Equations.** Linear shallow water in the frequency domain on an
  Arakawa C grid, for each tidal frequency ``omega``::

      (i omega + r) u - f v = -g d/dx [(1 - beta) zeta - zeta_eq]
      (i omega + r) v + f u = -g d/dy [(1 - beta) zeta - zeta_eq]
      i omega zeta + div(H u) = 0

  ``zeta_eq`` is the equilibrium tide times ``1 + k2 - h2`` (the solid
  planet's own tide takes part of it; ``LOVE_FACTOR``), ``beta`` is the
  scalar self-attraction and loading of the water's own bulge
  (``SAL_SHARE``), ``f`` the world's own Coriolis parameter and ``r`` a
  linear drag: bottom friction that grows as the sea shoals
  (``BOTTOM_DRAG``) plus a small deep-ocean term for the energy the tide
  loses to internal waves over rough floors (``DEEP_DRAG``). The velocity is
  eliminated face by face, which leaves one complex equation for the sea
  level whose stencil reaches one row up and one down.
* **Solver.** That equation is a block-tridiagonal system (a row of cells
  per block), solved exactly by block elimination with numpy's dense LU,
  so the answer is the periodic steady state itself: no spin-up, no time
  step, no time step limit at the poles, and a slow-turning planet costs
  no more than a fast one. A sheet that wraps north to south is cyclic;
  its two corner blocks are taken in by the Woodbury identity.
* **Grid.** The sea floor is averaged onto at most ``MAX_SOLVE_COLUMNS``
  columns (1.5 degrees on a globe). That resolves ocean basins, shelves and
  the large bays the tide resonates in; it does not resolve a harbour.
* **Forcing.** From the world's own sky: each moon's and the star's mass
  and distance, the planet's radius, gravity and spin, and the tilt that
  sets how far the bodies swing north and south. The degree-2 potential
  splits into a semidiurnal part ``3/4 A cos^2(lat) cos^2(dec)`` and a
  diurnal part ``3/4 A sin(2 lat) sin(2 dec)``; with the declination
  swinging through +/- the tilt these give M2 and S2 (the mean of
  ``cos^2 dec``, ``(1 + J0(2 eps)) / 2``) and K1, O1 and P1 (``J1(2 eps)``
  each). On Earth's numbers that is M2 0.247 m, S2 0.113, K1 0.147 and
  O1 0.101 against the tables' 0.244, 0.114, 0.142 and 0.100; no table is
  read. M2 and K1 are solved; a constituent within ``RATIO_TOLERANCE`` of a
  solved frequency takes that response scaled by its equilibrium ratio
  (the ocean answers neighbouring frequencies alike), and one further off
  is solved for itself.
* **Boundary.** Coasts are walls. Where a flat world's sheet ends in open
  sea, the sea beyond is taken to stand at its equilibrium tide: the
  open-ocean boundary.
* **Flat worlds.** A sheet has no latitude: a body circling far above it
  raises the equilibrium surface ``3/4 (mu / g d^3) (x^2 - y^2)`` turning
  twice a day, and no diurnal tide (every point of the sheet lies in one
  plane through its centre of mass). A sheet that wraps takes the periodic
  form of that bowl. The Coriolis parameter is the world's own
  (world/flat_climate.py ``coriolis``).

What it gives: amplitude and phase of every constituent on every sea cell,
the sea level at any hour, co-tidal lines and amphidromes, and the tide that
a surge (world/weather_events.py) rides on.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import windows_safe

SOLVER_VERSION = 1
CACHE_DIR = ".tides-cache"
CACHE_FILE = "tides.npz"

#: 1 + k2 - h2 for an elastic rocky planet: the share of the equilibrium
#: tide the sea rises by against the ground, which rises too.
LOVE_FACTOR = 0.69
#: Scalar self-attraction and loading (Accad & Pekeris 1978): the water's
#: own bulge pulls on it and loads the floor.
SAL_SHARE = 0.10
#: Linearised quadratic bottom drag: r = C_d U / H.
BOTTOM_DRAG = 2.5e-3
TIDAL_CURRENT_MS = 1.0
#: Deep-ocean drag, s^-1: the conversion of the barotropic tide into
#: internal waves over rough floors, as a uniform rate (about a nine-day
#: e-folding). Without it a coarse model's open basins ring too freely.
DEEP_DRAG = 1.3e-6
MIN_DEPTH_M = 10.0
MAX_SOLVE_COLUMNS = 240
MAX_SOLVE_ROWS = 240
#: A constituent this close (relative frequency) to a solved one takes its
#: response scaled by the equilibrium ratio.
RATIO_TOLERANCE = 0.10

GRAVITATIONAL_CONSTANT = 6.674e-11
LUNAR_MASS_KG = 7.342e22
SOLAR_MASS_KG = 1.989e30
AU_M = 1.495978707e11


# ---------------------------------------------------------------------------
# The sea on the solve grid
# ---------------------------------------------------------------------------

@dataclass
class Basin:
    """The sea floor and its geometry on the solve grid."""

    kind: str                      # "sphere" or "plane"
    depth: np.ndarray              # m, 0 on land
    sea: np.ndarray                # bool
    open: np.ndarray               # bool: sea cells held at equilibrium
    dx: np.ndarray                 # m, cell width (h, w)
    dy: float                      # m
    dx_v: np.ndarray               # m, width of each cell's south face (h, w)
    f: np.ndarray                  # s^-1
    wrap_x: bool
    wrap_y: bool
    x: np.ndarray                  # lon (rad) or x (m), per column
    y: np.ndarray                  # lat (rad) or y (m), per row
    rows_of: np.ndarray            # world row -> solve row
    cols_of: np.ndarray            # world col -> solve col
    world_shape: Tuple[int, int]
    gravity: float

    @property
    def shape(self) -> Tuple[int, int]:
        return self.depth.shape

    @property
    def area(self) -> np.ndarray:
        return self.dx * self.dy


def _solve_size(count: int, most: int, wraps: bool) -> int:
    size = min(count, most)
    if wraps:
        size -= size % 3          # the stencil colouring needs whole triples
    return max(size, 3)


def _block_index(count: int, size: int) -> np.ndarray:
    return np.minimum((np.arange(count) * size) // count, size - 1)


def _block_mean(values: np.ndarray, weights: np.ndarray, rows_of, cols_of,
                shape) -> Tuple[np.ndarray, np.ndarray]:
    total = np.zeros(shape)
    weight = np.zeros(shape)
    rr = np.broadcast_to(rows_of[:, None], values.shape)
    cc = np.broadcast_to(cols_of[None, :], values.shape)
    np.add.at(total, (rr, cc), values * weights)
    np.add.at(weight, (rr, cc), weights)
    return total, weight


def build_basin(grid, cfg, elevation, land, *, columns: int = MAX_SOLVE_COLUMNS,
                rows: int = MAX_SOLVE_ROWS) -> Basin:
    """The sea of a world grid (``sphere.Grid`` or ``PlanarGrid``) averaged
    onto the solve grid."""
    from .config import rotation_sign
    elevation = np.asarray(elevation, dtype=np.float64)
    land = np.asarray(land, dtype=bool)
    height, width = land.shape
    planar = hasattr(grid, "cell_km") and hasattr(grid, "edge")
    gravity = max(float(getattr(cfg, "gravity", 9.81)), 1e-3)
    if planar:
        wrap_x, wrap_y = bool(grid.wraps), bool(grid.wraps_y)
        w = _solve_size(width, columns, wrap_x)
        h = _solve_size(height, rows, wrap_y)
    else:
        wrap_x, wrap_y = True, False
        w = _solve_size(width, columns, True)
        if w % 2:
            w -= 3
        h = max(w // 2, 3)
        h = min(h, height)
    rows_of = _block_index(height, h)
    cols_of = _block_index(width, w)
    ocean = (~land).astype(np.float64)
    depth_sum, sea_count = _block_mean(np.maximum(-elevation, 0.0), ocean, rows_of, cols_of, (h, w))
    _, cells = _block_mean(np.ones_like(ocean), np.ones_like(ocean), rows_of, cols_of, (h, w))
    inside = np.ones((h, w), dtype=bool)
    if planar and getattr(grid, "inside", None) is not None:
        inside_sum, _ = _block_mean(np.asarray(grid.inside, dtype=np.float64),
                                    np.ones_like(ocean), rows_of, cols_of, (h, w))
        inside = inside_sum / np.maximum(cells, 1.0) >= 0.5
    sea = (sea_count / np.maximum(cells, 1.0) >= 0.5) & inside
    depth = np.where(sea, np.maximum(depth_sum / np.maximum(sea_count, 1.0), MIN_DEPTH_M), 0.0)
    spin = rotation_sign(cfg)
    day_s = max(float(getattr(cfg, "day_length_hours", 24.0)), 1e-3) * 3600.0
    if planar:
        cell_x = grid.width_km * 1000.0 / w
        cell_y = grid.height_km * 1000.0 / h
        row_scale = np.ones(h)
        dlon = getattr(grid, "dlon_km", None)
        if dlon is not None and np.ndim(dlon) == 2 and not np.allclose(dlon, grid.cell_km):
            # A doughnut's rows are not all one width (world/torus_world.py).
            scale = np.asarray(dlon, dtype=np.float64)[:, 0] / float(grid.cell_km)
            row_scale = np.array([scale[rows_of == j].mean() for j in range(h)])
        dx = np.repeat((cell_x * row_scale)[:, None], w, axis=1)
        dx_v = np.repeat((cell_x * 0.5 * (row_scale + np.roll(row_scale, -1)))[:, None], w, axis=1)
        dy = cell_y
        from .flat_climate import coriolis
        _f0, _beta, f_world = coriolis(grid, cfg)
        f_world = np.broadcast_to(np.asarray(f_world, dtype=np.float64), land.shape)
        f_sum, f_count = _block_mean(f_world, np.ones_like(ocean), rows_of, cols_of, (h, w))
        f = f_sum / np.maximum(f_count, 1.0)
        x = (np.arange(w) + 0.5) * cell_x - cell_x * w / 2.0
        y = cell_y * h / 2.0 - (np.arange(h) + 0.5) * cell_y
        edge = str(getattr(grid, "edge", "sea"))
        open_ = np.zeros((h, w), dtype=bool)
        if edge == "sea" and (getattr(grid, "inside", None) is None or bool(np.all(grid.inside))):
            if not wrap_y:
                open_[0, :] = open_[-1, :] = True
            if not wrap_x:
                open_[:, 0] = open_[:, -1] = True
        open_ &= sea
        kind = "plane"
    else:
        radius_m = float(grid.radius_km) * 1000.0
        lat = np.deg2rad(90.0 - (np.arange(h) + 0.5) * 180.0 / h)
        lon = np.deg2rad(-180.0 + (np.arange(w) + 0.5) * 360.0 / w)
        dy = math.pi * radius_m / h
        dx = np.repeat((2.0 * math.pi * radius_m / w * np.cos(lat))[:, None], w, axis=1)
        # The south face of row j lies on the parallel between rows j and j+1.
        face_lat = np.deg2rad(90.0 - (np.arange(h) + 1.0) * 180.0 / h)
        dx_v = np.repeat((2.0 * math.pi * radius_m / w * np.cos(face_lat))[:, None], w, axis=1)
        omega = spin * 2.0 * math.pi / day_s
        f = np.repeat((2.0 * omega * np.sin(lat))[:, None], w, axis=1)
        x, y = lon, lat
        open_ = np.zeros((h, w), dtype=bool)
        kind = "sphere"
    return Basin(kind=kind, depth=depth, sea=sea, open=open_, dx=dx, dy=float(dy),
                 dx_v=dx_v, f=f, wrap_x=wrap_x, wrap_y=wrap_y, x=x, y=y,
                 rows_of=rows_of, cols_of=cols_of, world_shape=(height, width),
                 gravity=gravity)


# ---------------------------------------------------------------------------
# The operator
# ---------------------------------------------------------------------------

class _Faces:
    """Wet faces, their depths and drags, fixed for one basin."""

    def __init__(self, basin: Basin):
        sea = basin.sea
        east = np.roll(sea, -1, axis=1)
        south = np.roll(sea, -1, axis=0)
        self.wet_u = sea & east
        self.wet_v = sea & south
        if not basin.wrap_x:
            self.wet_u[:, -1] = False
        if not basin.wrap_y:
            self.wet_v[-1, :] = False
        depth = basin.depth
        self.h_u = np.where(self.wet_u, 0.5 * (depth + np.roll(depth, -1, axis=1)), 0.0)
        self.h_v = np.where(self.wet_v, 0.5 * (depth + np.roll(depth, -1, axis=0)), 0.0)
        self.r_u = DEEP_DRAG + BOTTOM_DRAG * TIDAL_CURRENT_MS / np.maximum(self.h_u, MIN_DEPTH_M)
        self.r_v = DEEP_DRAG + BOTTOM_DRAG * TIDAL_CURRENT_MS / np.maximum(self.h_v, MIN_DEPTH_M)
        self.f_u = basin.f
        self.f_v = 0.5 * (basin.f + np.roll(basin.f, -1, axis=0))
        # Face lengths: an east face is a cell high, a south face as wide as
        # the parallel it lies on.
        self.dx_u = 0.5 * (basin.dx + np.roll(basin.dx, -1, axis=1))
        self.basin = basin


def divergence(faces: _Faces, psi: np.ndarray, omega: float) -> np.ndarray:
    """div(H u) for the velocity the sea-level field ``psi`` drives."""
    b = faces.basin
    g = b.gravity
    gx = np.where(faces.wet_u, -g * (np.roll(psi, -1, axis=1) - psi) / faces.dx_u, 0.0)
    gy = np.where(faces.wet_v, -g * (psi - np.roll(psi, -1, axis=0)) / b.dy, 0.0)
    # Each gradient averaged onto the other's faces.
    gy_u = 0.25 * (np.roll(gy, 1, axis=0) + np.roll(np.roll(gy, 1, axis=0), -1, axis=1)
                   + gy + np.roll(gy, -1, axis=1))
    gx_v = 0.25 * (np.roll(gx, 1, axis=1) + gx
                   + np.roll(np.roll(gx, 1, axis=1), -1, axis=0) + np.roll(gx, -1, axis=0))
    a_u = 1j * omega + faces.r_u
    a_v = 1j * omega + faces.r_v
    u = np.where(faces.wet_u, (a_u * gx + faces.f_u * gy_u) / (a_u * a_u + faces.f_u ** 2), 0.0)
    v = np.where(faces.wet_v, (a_v * gy - faces.f_v * gx_v) / (a_v * a_v + faces.f_v ** 2), 0.0)
    flux_u = u * faces.h_u * b.dy
    flux_v = v * faces.h_v * b.dx_v
    out = (flux_u - np.roll(flux_u, 1, axis=1)
           + np.roll(flux_v, 1, axis=0) - flux_v) / b.area
    return np.where(b.sea, out, 0.0)


def operator(faces: _Faces, zeta: np.ndarray, omega: float) -> np.ndarray:
    """The left side of the system for ``zeta``: continuity on interior sea
    cells, the identity on land and on open-boundary cells."""
    b = faces.basin
    out = 1j * omega * zeta + divergence(faces, (1.0 - SAL_SHARE) * zeta, omega)
    fixed = ~b.sea | b.open
    return np.where(fixed, zeta, out)


def right_side(faces: _Faces, forcing: np.ndarray, omega: float) -> np.ndarray:
    b = faces.basin
    out = divergence(faces, forcing, omega)
    out = np.where(b.sea, out, 0.0)
    return np.where(b.open, forcing / (1.0 - SAL_SHARE), np.where(b.sea, out, 0.0))


def _blocks(faces: _Faces, omega: float):
    """The operator's blocks (lower, diagonal, upper, and the two corner
    blocks of a north-south wrap), read off by applying it to nine
    colourings of the grid: two cells of one colour never share a 3 x 3
    neighbourhood, so each answer holds one neighbour's coefficient."""
    b = faces.basin
    h, w = b.shape
    lower = np.zeros((h, w, w), dtype=np.complex128)
    diag = np.zeros((h, w, w), dtype=np.complex128)
    upper = np.zeros((h, w, w), dtype=np.complex128)
    rows = np.arange(h)[:, None]
    cols = np.arange(w)[None, :]
    rr, cc = np.broadcast_arrays(rows, cols)
    for colour_row in range(3):
        for colour_col in range(3):
            probe = ((rows % 3 == colour_row) & (cols % 3 == colour_col)).astype(np.complex128)
            answer = operator(faces, probe, omega)
            for dj in (-1, 0, 1):
                nj = rr + dj
                if b.wrap_y:
                    nj = nj % h
                for di in (-1, 0, 1):
                    ni = cc + di
                    if b.wrap_x:
                        ni = ni % w
                    hit = ((nj % 3 == colour_row) & (ni % 3 == colour_col)
                           & (nj >= 0) & (nj < h) & (ni >= 0) & (ni < w))
                    if not hit.any():
                        continue
                    j, i = rr[hit], cc[hit]
                    target = {-1: lower, 0: diag, 1: upper}[dj]
                    target[j, i, ni[hit]] += answer[hit]
    return lower, diag, upper


def _block_thomas(lower, diag, upper, rhs):
    """Solve a block-tridiagonal system (blocks indexed by row; ``lower[0]``
    and ``upper[-1]`` ignored) for ``rhs`` of shape (h, w, k)."""
    h = diag.shape[0]
    c = np.empty_like(upper)
    d = np.empty_like(rhs)
    m = diag[0]
    sol = np.linalg.solve(m, np.concatenate([upper[0], rhs[0]], axis=1))
    w = diag.shape[1]
    c[0], d[0] = sol[:, :w], sol[:, w:]
    for j in range(1, h):
        m = diag[j] - lower[j] @ c[j - 1]
        rest = rhs[j] - lower[j] @ d[j - 1]
        sol = np.linalg.solve(m, np.concatenate([upper[j], rest], axis=1))
        c[j], d[j] = sol[:, :w], sol[:, w:]
    x = np.empty_like(rhs)
    x[-1] = d[-1]
    for j in range(h - 2, -1, -1):
        x[j] = d[j] - c[j] @ x[j + 1]
    return x


def solve_frequency(basin: Basin, forcing: np.ndarray, omega: float,
                    faces: Optional[_Faces] = None) -> np.ndarray:
    """The complex sea level the complex equilibrium ``forcing`` drives at
    angular frequency ``omega`` (s^-1)."""
    faces = faces or _Faces(basin)
    h, w = basin.shape
    lower, diag, upper = _blocks(faces, omega)
    rhs = right_side(faces, forcing.astype(np.complex128), omega)[:, :, None]
    if not basin.wrap_y:
        return _block_thomas(lower, diag, upper, rhs)[:, :, 0]
    # Cyclic: A = T + U V^T with the corner blocks A[0, h-1] = lower[0] and
    # A[h-1, 0] = upper[h-1]; T is A without them.
    corner_low, corner_up = lower[0].copy(), upper[-1].copy()
    t_lower, t_upper = lower.copy(), upper.copy()
    t_lower[0] = 0.0
    t_upper[-1] = 0.0
    u_mat = np.zeros((h, w, 2 * w), dtype=np.complex128)
    u_mat[0, :, :w] = corner_low          # row 0 picks x[h-1] through V[:, :w]
    u_mat[-1, :, w:] = corner_up          # row h-1 picks x[0] through V[:, w:]
    both = _block_thomas(t_lower, diag, t_upper, np.concatenate([rhs, u_mat], axis=2))
    y, z = both[:, :, :1], both[:, :, 1:]
    # V^T x = [x[h-1]; x[0]]
    vty = np.concatenate([y[-1], y[0]], axis=0)
    vtz = np.concatenate([z[-1], z[0]], axis=0)
    small = np.eye(2 * w) + vtz
    correction = np.linalg.solve(small, vty)
    x = y - np.einsum("hwk,kl->hwl", z, correction)
    return x[:, :, 0]


def residual(basin: Basin, forcing: np.ndarray, omega: float, zeta: np.ndarray) -> float:
    """The relative residual of a solution, for checks."""
    faces = _Faces(basin)
    lhs = operator(faces, zeta, omega)
    rhs = right_side(faces, forcing.astype(np.complex128), omega)
    return float(np.linalg.norm(lhs - rhs) / max(np.linalg.norm(rhs), 1e-30))


# ---------------------------------------------------------------------------
# The sky's forcing
# ---------------------------------------------------------------------------

def _bessel_j(order: int, x: float) -> float:
    """J0 or J1 by their series (x is at most about 2 here)."""
    total, term, k = 0.0, 1.0, 0
    half = 0.5 * x
    term = half ** order / math.factorial(order)
    while k < 40:
        total += term
        k += 1
        term *= -(half * half) / (k * (k + order))
        if abs(term) < 1e-16:
            break
    return total


@dataclass
class Body:
    name: str
    mu: float                  # G M, m^3 s^-2
    distance_m: float
    declination_deg: float     # swing of its declination either side
    #: The body's motion: hour-angle rate against the star's day
    #: (rad/s, 0 for the star itself) and its longitude rate along the
    #: ecliptic (rad/s), with phases at the calendar's epoch.
    elongation_rate: float
    elongation0: float
    longitude_rate: float


@dataclass
class Constituent:
    name: str
    species: int               # 1 diurnal, 2 semidiurnal
    omega: float               # rad/s
    amplitude: float           # m on a sphere; m per m^2 on a sheet
    #: Phase of the argument at t = 0 and its rate: arg(t) = phase0 + omega t.
    phase0: float
    body: str
    solved: bool = False
    response: str = ""         # which solved response it uses
    ratio: complex = 1.0


def _synodic(orbit_days: float, year_days: float) -> float:
    """A moon's month against its star, from its orbit, both in local days."""
    rate = 1.0 / max(orbit_days, 1e-6) - 1.0 / max(year_days, 1e-6)
    return 1.0 / rate if rate > 1e-12 else orbit_days


def sky(cfg, world_dir: Optional[str] = None) -> Tuple[List[Body], Dict[str, Any]]:
    """The tide-raising bodies of a world: its moon, its star, the moons its
    sky adds, each with its mass, distance and motion."""
    from .calendar import is_moonless
    from .orbit import fixed_orbital_state
    from .tides import added_moon_month_local_days, added_moons
    orbit = fixed_orbital_state(cfg, None)
    day_s = max(float(cfg.day_length_hours), 1e-3) * 3600.0
    year_days = float(getattr(cfg, "year_length_days", 365.25) or 365.25)
    year_s = year_days * day_s
    tilt = float(getattr(cfg, "axial_tilt_deg", 23.4))
    swing = min(tilt % 180.0, 180.0 - tilt % 180.0)
    from .config import rotation_sign
    spin = rotation_sign(cfg)
    fixed = getattr(cfg, "illumination_mode", "rotating") == "fixed"
    bodies: List[Body] = []
    notes: Dict[str, Any] = {"fixed_star": fixed}
    star_mu = GRAVITATIONAL_CONSTANT * SOLAR_MASS_KG * float(orbit.star_mass_solar)
    star_distance = float(orbit.semi_major_axis_au) * AU_M
    if not fixed:
        bodies.append(Body("star", star_mu, star_distance, swing, 0.0, 0.0,
                           2.0 * math.pi / year_s))
    moon_mass = max(float(getattr(cfg, "moon_mass_lunar", 0.0)), 0.0)
    # The setting is the moon's orbit (sidereal, in local days); the tide
    # follows it against the star, once a synodic month.
    month_days = _synodic(float(getattr(cfg, "moon_orbital_period_days", 27.3217) or 27.3217),
                          year_days)
    phase0 = 0.0
    calendar = None
    if world_dir:
        from .calendar import build_calendar, date_for_day
        try:
            from .weather_year import load_year
            calendar = load_year(world_dir).calendar
        except Exception:     # a world without a year still has tides
            calendar = None
        if calendar:
            try:
                phase = date_for_day(calendar, 0.0).get("moon_phase")
                phase0 = float(phase) if phase is not None else 0.0
                synodic = (calendar.get("month") or {}).get("synodic_days")
                if synodic:
                    month_days = float(synodic)
            except (KeyError, TypeError, ValueError):
                pass
    if not is_moonless(moon_mass):
        mu = GRAVITATIONAL_CONSTANT * LUNAR_MASS_KG * moon_mass
        distance = max(float(getattr(cfg, "moon_distance_km", 384400.0)) * 1000.0,
                       float(cfg.radius_km) * 1010.0)
        month_s = month_days * day_s
        bodies.append(Body("moon", mu, distance, swing,
                           spin * 2.0 * math.pi / month_s, 2.0 * math.pi * phase0,
                           2.0 * math.pi / year_s + spin * 2.0 * math.pi / month_s))
    for moon in added_moons(cfg):
        mu = GRAVITATIONAL_CONSTANT * LUNAR_MASS_KG * float(moon["mass_lunar"])
        month_s = _synodic(added_moon_month_local_days(cfg, moon), year_days) * day_s
        bodies.append(Body(str(moon["name"]), mu, float(moon["distance_km"]) * 1000.0,
                           swing, spin * 2.0 * math.pi / month_s, 0.0,
                           2.0 * math.pi / year_s + spin * 2.0 * math.pi / month_s))
    notes.update(day_s=day_s, year_s=year_s, spin=spin, swing_deg=swing)
    return bodies, notes


def constituents(cfg, world_dir: Optional[str] = None, *, planar: bool = False) -> List[Constituent]:
    """The tidal constituents of a world, with equilibrium amplitudes."""
    bodies, notes = sky(cfg, world_dir)
    day_s = notes["day_s"]
    gravity = max(float(cfg.gravity), 1e-3)
    radius_m = float(cfg.radius_km) * 1000.0
    star_day_rate = 2.0 * math.pi / day_s          # the star's hour angle
    sidereal_rate = star_day_rate + 2.0 * math.pi / notes["year_s"]
    out: List[Constituent] = []
    for body in bodies:
        scale = body.mu / (gravity * body.distance_m ** 3)
        if not planar:
            scale *= radius_m ** 2                 # A = R (m / M) (R / d)^3
        eps = 2.0 * math.radians(body.declination_deg)
        semi = 0.75 * scale * 0.5 * (1.0 + _bessel_j(0, eps))
        diurnal = 0.75 * scale * _bessel_j(1, eps)
        hour_rate = star_day_rate - body.elongation_rate
        label = {"moon": "M", "star": "S"}.get(body.name, body.name)
        out.append(Constituent(f"{label}2" if body.name in ("moon", "star") else f"{body.name} 2",
                               2, 2.0 * hour_rate, semi, -2.0 * body.elongation0, body.name))
        if planar:
            continue                               # a sheet has no diurnal tide
        # K1 is every body's share at the sidereal rate, phase -pi/2.
        out.append(Constituent(f"K1:{body.name}", 1, sidereal_rate, diurnal, -0.5 * math.pi, body.name))
        # O1 (moon) or P1 (star): the sidereal angle less twice the
        # body's longitude, phase +pi/2.
        lower = sidereal_rate - 2.0 * body.longitude_rate
        tag = {"moon": "O1", "star": "P1"}.get(body.name, f"{body.name} 1")
        out.append(Constituent(tag, 1, lower, diurnal,
                               0.5 * math.pi - 2.0 * body.elongation0, body.name))
    # The K1 shares are one line.
    k1 = [c for c in out if c.name.startswith("K1:")]
    if k1:
        total = sum(c.amplitude for c in k1)
        out = [c for c in out if not c.name.startswith("K1:")]
        out.append(Constituent("K1", 1, sidereal_rate, total, -0.5 * math.pi, "all"))
    host = _host_tide(cfg, radius_m)
    if host is not None:
        out.append(host)
    out = [c for c in out if c.amplitude > 0.0 and c.omega > 0.0]
    for c in out:
        c.amplitude *= LOVE_FACTOR
    return out


def _host_tide(cfg, radius_m: float) -> Optional[Constituent]:
    """A host-locked moon's eccentricity tide, once an orbit, taken on the
    degree-2 order-2 pattern (an approximation; world/exomoon.py)."""
    from .exomoon import enabled, tide_terms
    if not enabled(cfg):
        return None
    terms = tide_terms(cfg)
    period = float(terms.get("period_hours") or 0.0)
    amplitude = 0.5 * float(terms.get("periodic_range_m") or 0.0)
    if period <= 0.0 or amplitude <= 0.0:
        return None
    return Constituent("host", 2, 2.0 * math.pi / (period * 3600.0), amplitude, 0.0, "host")


def forcing_pattern(basin: Basin, species: int, spin: float) -> np.ndarray:
    """The complex equilibrium pattern of one species, per metre of
    amplitude: ``cos^2(lat) e^{2 i lon}`` or ``sin(2 lat) e^{i lon}`` on a
    globe, the turning bowl ``(x - i y)^2`` (per m^2) on a sheet."""
    if basin.kind == "sphere":
        lat = basin.y[:, None]
        lon = basin.x[None, :]
        if species == 2:
            return np.cos(lat) ** 2 * np.exp(2j * spin * lon)
        return np.sin(2.0 * lat) * np.exp(1j * spin * lon)
    x = basin.x[None, :].astype(np.complex128)
    y = basin.y[:, None].astype(np.complex128)
    h, w = basin.shape
    width = basin.dx[0, 0] * w
    height = basin.dy * h
    if basin.wrap_x:
        x = width / (2.0 * math.pi) * np.sin(2.0 * math.pi * basin.x[None, :] / width)
        x = x.astype(np.complex128)
    if basin.wrap_y:
        y = height / (2.0 * math.pi) * np.sin(2.0 * math.pi * basin.y[:, None] / height)
        y = y.astype(np.complex128)
    return (x - 1j * spin * y) ** 2 + 0.0 * x * y


# ---------------------------------------------------------------------------
# Solving a world
# ---------------------------------------------------------------------------

@dataclass
class TideSolution:
    """Every constituent's complex sea level on the solve grid."""

    basin: Basin
    constituents: List[Constituent]
    responses: Dict[str, np.ndarray]           # name -> complex (h, w), per metre of forcing
    stats: Dict[str, Any] = field(default_factory=dict)

    def field(self, name: str) -> np.ndarray:
        """A constituent's complex sea level (m) on the solve grid."""
        c = next(c for c in self.constituents if c.name == name)
        return self.responses[c.response] * c.amplitude * c.ratio


#: BLAS threads a solve uses. Its row blocks are a few hundred wide: more
#: threads than this only wait on each other, and on a busy machine
#: OpenBLAS's full count made one solve thirty times slower (measured,
#: docs/design/tp3-tides.md).
BLAS_THREADS = 4


class _BlasThreads:
    """Hold numpy's bundled OpenBLAS to ``BLAS_THREADS`` for a block, where
    it can be reached; elsewhere (Accelerate on a Mac) nothing changes."""

    _lib = None
    _looked = False

    @classmethod
    def _library(cls):
        if not cls._looked:
            cls._looked = True
            import ctypes
            import glob
            base = os.path.dirname(np.__file__)
            for path in (glob.glob(os.path.join(base, os.pardir, "numpy.libs", "*openblas*"))
                         + glob.glob(os.path.join(base, ".dylibs", "*openblas*"))):
                try:
                    lib = ctypes.CDLL(path)
                except OSError:
                    continue
                for prefix in ("scipy_openblas", "openblas"):
                    for suffix in ("64_", ""):
                        setter = getattr(lib, f"{prefix}_set_num_threads{suffix}", None)
                        getter = getattr(lib, f"{prefix}_get_num_threads{suffix}", None)
                        if setter is not None and getter is not None:
                            getter.restype = ctypes.c_int
                            cls._lib = (setter, getter)
                            return cls._lib
        return cls._lib

    def __enter__(self):
        self.before = None
        lib = self._library()
        if lib is not None:
            import ctypes
            self.before = int(lib[1]())
            if self.before > BLAS_THREADS:
                lib[0](ctypes.c_int(BLAS_THREADS))
        return self

    def __exit__(self, *exc):
        lib = self._library()
        if lib is not None and self.before and self.before > BLAS_THREADS:
            import ctypes
            lib[0](ctypes.c_int(self.before))
        return False


def solve_world(grid, cfg, elevation, land, world_dir: Optional[str] = None,
                **basin_options) -> TideSolution:
    """Solve the tide of a world: its dominant semidiurnal and diurnal
    constituents, and any other that lies too far from both to share their
    response."""
    import time
    from .config import rotation_sign
    started = time.perf_counter()
    basin = build_basin(grid, cfg, elevation, land, **basin_options)
    spin = float(rotation_sign(cfg))
    listing = constituents(cfg, world_dir, planar=basin.kind == "plane")
    responses: Dict[str, np.ndarray] = {}
    solved: List[Constituent] = []
    faces = _Faces(basin)
    timings = {}
    for species in (2, 1):
        group = sorted((c for c in listing if c.species == species),
                       key=lambda c: -c.amplitude)
        for c in group:
            near = next((s for s in solved if s.species == species
                         and abs(s.omega - c.omega) <= RATIO_TOLERANCE * s.omega), None)
            if near is not None:
                c.response, c.ratio = near.response, 1.0
                continue
            tick = time.perf_counter()
            pattern = forcing_pattern(basin, species, spin)
            with _BlasThreads():
                responses[c.name] = solve_frequency(basin, pattern, c.omega, faces)
            timings[c.name] = round(time.perf_counter() - tick, 2)
            c.solved, c.response = True, c.name
            solved.append(c)
    sea = basin.sea
    stats = {
        "solver_version": SOLVER_VERSION,
        "model": "linear shallow-water tide, frequency domain, C grid",
        "solve_grid": list(basin.shape),
        "sea_cells": int(sea.sum()),
        "solved": [c.name for c in solved],
        "by_ratio": {c.name: c.response for c in listing if not c.solved},
        "seconds": round(time.perf_counter() - started, 2),
        "solve_seconds": timings,
        "love_factor": LOVE_FACTOR,
        "self_attraction_share": SAL_SHARE,
        "open_boundary_cells": int(basin.open.sum()),
    }
    return TideSolution(basin, listing, responses, stats)


# ---------------------------------------------------------------------------
# The cache beside a world, and reading it on any grid
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()


def _key(world_dir: str, elevation: np.ndarray, land: np.ndarray, cfg) -> str:
    digest = hashlib.sha256()
    digest.update(f"tide-solver-{SOLVER_VERSION}".encode())
    digest.update(np.ascontiguousarray(elevation, dtype=np.float32).tobytes())
    digest.update(np.ascontiguousarray(land, dtype=bool).tobytes())
    import dataclasses
    settings = dataclasses.asdict(cfg) if dataclasses.is_dataclass(cfg) else dict(vars(cfg))
    # The tide reads no wind: a region's what-if wind keeps its tides.
    settings.pop("region_wind", None)
    digest.update(json.dumps(settings, sort_keys=True, default=str).encode())
    sky = os.path.join(world_dir, "sky_scenario.json")
    if os.path.isfile(sky):
        with open(sky, "rb") as handle:
            digest.update(handle.read())
    return digest.hexdigest()[:32]


def _world_inputs(world_dir: str):
    from .config import load_saved_config
    from .grid_for import grid_for
    from .manifest import read_json
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}))
    cfg.out_dir = world_dir
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"], dtype=np.float32)
        land = np.asarray(data["land"], dtype=bool)
    height, width = land.shape
    grid = grid_for(world_dir, width, height, float(cfg.radius_km))
    return grid, cfg, elevation, land


def _save(path: str, key: str, solution: TideSolution) -> None:
    b = solution.basin
    arrays = {
        "key": np.array(key),
        "stats": np.array(json.dumps(solution.stats)),
        "constituents": np.array(json.dumps([
            {"name": c.name, "species": c.species, "omega": c.omega, "amplitude": c.amplitude,
             "phase0": c.phase0, "body": c.body, "solved": c.solved, "response": c.response,
             "ratio": [float(np.real(c.ratio)), float(np.imag(c.ratio))]}
            for c in solution.constituents])),
        "basin": np.array(json.dumps({
            "kind": b.kind, "dy": b.dy, "wrap_x": b.wrap_x, "wrap_y": b.wrap_y,
            "world_shape": list(b.world_shape), "gravity": b.gravity})),
        "depth": b.depth, "sea": b.sea, "open": b.open, "dx": b.dx, "dx_v": b.dx_v,
        "f": b.f, "x": b.x, "y": b.y, "rows_of": b.rows_of, "cols_of": b.cols_of,
    }
    for name, value in solution.responses.items():
        arrays[f"response:{name}"] = value
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.part.{os.getpid()}.{threading.get_ident()}"
    with open(temporary, "wb") as handle:
        np.savez_compressed(handle, **arrays)
    windows_safe.replace_file(temporary, path)


def _load(path: str, key: str) -> Optional[TideSolution]:
    try:
        with np.load(path, allow_pickle=False) as data:
            if str(data["key"]) != key:
                return None
            info = json.loads(str(data["basin"]))
            basin = Basin(kind=info["kind"], depth=data["depth"], sea=data["sea"], open=data["open"],
                          dx=data["dx"], dy=float(info["dy"]), dx_v=data["dx_v"], f=data["f"],
                          wrap_x=bool(info["wrap_x"]), wrap_y=bool(info["wrap_y"]),
                          x=data["x"], y=data["y"], rows_of=data["rows_of"], cols_of=data["cols_of"],
                          world_shape=tuple(info["world_shape"]), gravity=float(info["gravity"]))
            listing = []
            for row in json.loads(str(data["constituents"])):
                listing.append(Constituent(row["name"], int(row["species"]), float(row["omega"]),
                                           float(row["amplitude"]), float(row["phase0"]), row["body"],
                                           bool(row["solved"]), row["response"],
                                           complex(*row["ratio"])))
            responses = {name.split(":", 1)[1]: np.asarray(data[name])
                         for name in data.files if name.startswith("response:")}
            return TideSolution(basin, listing, responses, json.loads(str(data["stats"])))
    except (OSError, KeyError, ValueError):
        return None


_MEMORY: Dict[Tuple[str, str], TideSolution] = {}


def world_tides(world_dir: str, store: bool = True) -> Optional[TideSolution]:
    """The solved tide of a saved world, from its cache or solved now (and
    cached unless ``store`` is false: a reader that promises to write
    nothing beside the world solves in memory); None for a world whose
    tides are switched off or that has no sea."""
    grid, cfg, elevation, land = _world_inputs(world_dir)
    if not bool(getattr(cfg, "tides_enabled", True)) or bool(land.all()):
        return None
    key = _key(world_dir, elevation, land, cfg)
    memo = (os.path.realpath(world_dir), key)
    with _LOCK:
        if memo in _MEMORY:
            return _MEMORY[memo]
        path = os.path.join(world_dir, CACHE_DIR, CACHE_FILE)
        solution = _load(path, key)
        if solution is None:
            solution = solve_world(grid, cfg, elevation, land, world_dir)
            if not solution.basin.sea.any():
                return None
            if store:
                _save(path, key, solution)
        if len(_MEMORY) > 4:
            _MEMORY.pop(next(iter(_MEMORY)))
        _MEMORY[memo] = solution
        return solution


def _fill_nearest(values: np.ndarray, known: np.ndarray, wrap_x: bool) -> np.ndarray:
    """Every unknown cell takes the value of a known neighbour, spreading
    outward a ring at a time."""
    out = values.copy()
    have = known.copy()
    for _ in range(max(values.shape)):
        if have.all():
            break
        total = np.zeros_like(out)
        count = np.zeros(out.shape)
        for dj, di in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            shifted = np.roll(np.where(have, out, 0), (dj, di), axis=(0, 1))
            had = np.roll(have, (dj, di), axis=(0, 1))
            if dj == 1:
                shifted[0], had[0] = 0, False
            if dj == -1:
                shifted[-1], had[-1] = 0, False
            if not wrap_x and di == 1:
                shifted[:, 0], had[:, 0] = 0, False
            if not wrap_x and di == -1:
                shifted[:, -1], had[:, -1] = 0, False
            total += shifted
            count += had
        grow = ~have & (count > 0)
        if not grow.any():
            break
        out[grow] = total[grow] / count[grow]
        have |= grow
    return out


def resample(solution: TideSolution, values: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """A solve-grid field (complex) on a grid of ``shape`` over the same
    world: bilinear between sea cells only, and the nearest sea value on
    the cells (a coast) the solve grid had as land."""
    b = solution.basin
    h, w = b.shape
    rows, cols = shape
    sy = (np.arange(rows) + 0.5) * h / rows - 0.5
    sx = (np.arange(cols) + 0.5) * w / cols - 0.5
    j0 = np.floor(sy).astype(int)
    i0 = np.floor(sx).astype(int)
    ty = (sy - j0)[:, None]
    tx = (sx - i0)[None, :]
    sea = b.sea.astype(np.float64)
    filled = _fill_nearest(np.where(b.sea, values, 0), b.sea, b.wrap_x)
    weighted = np.where(b.sea, values, 0)
    total = np.zeros(shape, dtype=np.complex128)
    weight = np.zeros(shape)
    for dj, wy in ((0, 1.0 - ty), (1, ty)):
        jj = np.clip(j0 + dj, 0, h - 1) if not b.wrap_y else (j0 + dj) % h
        for di, wx in ((0, 1.0 - tx), (1, tx)):
            ii = (i0 + di) % w if b.wrap_x else np.clip(i0 + di, 0, w - 1)
            k = wy * wx
            total += k * weighted[jj][:, ii]
            weight += k * sea[jj][:, ii]
    near = filled[np.clip(np.round(sy).astype(int), 0, h - 1)][:, np.clip(np.round(sx).astype(int), 0, w - 1) % w]
    return np.where(weight > 1e-9, total / np.maximum(weight, 1e-9), near)


# ---------------------------------------------------------------------------
# Reading the tide
# ---------------------------------------------------------------------------

def argument(c: Constituent, hours: float) -> float:
    """A constituent's astronomical argument ``hours`` after the calendar's
    epoch (day 0, hour 0 on the calendar's day; the star crosses the
    prime meridian at noon)."""
    seconds = float(hours) * 3600.0
    # The star's hour angle at the prime meridian is -pi at the epoch.
    return c.phase0 + c.omega * seconds - c.species * math.pi * (1.0 if c.body != "host" else 0.0)


def height(solution: TideSolution, hours: float, fields: Optional[Dict[str, np.ndarray]] = None
           ) -> np.ndarray:
    """Sea level (m above mean) at ``hours`` after the epoch, on the solve
    grid or on the ``fields`` given (name -> complex), which must share a
    shape."""
    total = None
    for c in solution.constituents:
        value = fields[c.name] if fields is not None else solution.field(c.name)
        term = np.real(value * np.exp(1j * argument(c, hours)))
        total = term if total is None else total + term
    if total is None:
        return np.zeros(solution.basin.shape)
    return total


def fields_on(solution: TideSolution, shape: Tuple[int, int]) -> Dict[str, np.ndarray]:
    """Every constituent's complex sea level on a grid of ``shape``."""
    cache: Dict[str, np.ndarray] = {}
    out = {}
    for c in solution.constituents:
        if c.response not in cache:
            cache[c.response] = resample(solution, solution.responses[c.response], shape)
        out[c.name] = cache[c.response] * c.amplitude * c.ratio
    return out


def spring_range(solution: TideSolution, fields: Optional[Dict[str, np.ndarray]] = None) -> np.ndarray:
    """The range at springs: every constituent's amplitude in step, doubled."""
    total = None
    for c in solution.constituents:
        value = fields[c.name] if fields is not None else solution.field(c.name)
        total = np.abs(value) if total is None else total + np.abs(value)
    return 2.0 * total if total is not None else np.zeros(solution.basin.shape)


def dominant(solution: TideSolution, species: int = 2) -> Optional[Constituent]:
    group = [c for c in solution.constituents if c.species == species]
    return max(group, key=lambda c: c.amplitude) if group else None


def amphidromes(solution: TideSolution, name: Optional[str] = None) -> List[Dict[str, Any]]:
    """Points the tide's crest wheels round: where the phase of the
    constituent turns through a whole cycle round a corner of four sea
    cells. ``sense`` is +1 anticlockwise, -1 clockwise (seen from above,
    north up)."""
    c = dominant(solution) if name is None else next(x for x in solution.constituents if x.name == name)
    if c is None:
        return []
    b = solution.basin
    z = solution.field(c.name)
    phase = np.angle(z)
    h, w = b.shape
    out = []

    def wrap(a):
        return (a + math.pi) % (2.0 * math.pi) - math.pi

    cols = w if b.wrap_x else w - 1
    rows = h if b.wrap_y else h - 1
    for j in range(rows):
        j1 = (j + 1) % h
        for i in range(cols):
            i1 = (i + 1) % w
            if not (b.sea[j, i] and b.sea[j, i1] and b.sea[j1, i1] and b.sea[j1, i]):
                continue
            # Round the corner anticlockwise on the map: (j,i) -> (j1,i)
            # [south] -> (j1,i1) [east] -> (j,i1) [north] -> back.
            loop = [phase[j, i], phase[j1, i], phase[j1, i1], phase[j, i1], phase[j, i]]
            turn = sum(wrap(loop[k + 1] - loop[k]) for k in range(4))
            if abs(turn) > math.pi:
                # Phase is the argument at which high water comes; it grows
                # with the time of high water. The crest moves toward later
                # phase, so a winding of +2 pi anticlockwise means the
                # crest wheels clockwise... and the sign is flipped below.
                y0 = 0.5 * (b.y[j] + b.y[j1])
                x0 = 0.5 * (b.x[i] + b.x[i1]) if (i1 > i) else b.x[i] + 0.5 * (b.x[1] - b.x[0])
                out.append({"row": j + 0.5, "col": i + 0.5, "sense": -1 if turn > 0 else 1,
                            "y": float(y0), "x": float(x0)})
    return out


def describe(solution: TideSolution) -> Dict[str, Any]:
    """The tide in a few numbers, for a reading or a report."""
    b = solution.basin
    sea = b.sea & ~b.open
    rng = spring_range(solution)
    m2 = dominant(solution, 2)
    k1 = dominant(solution, 1)
    out = dict(solution.stats)
    out.update({
        "constituents": [{"name": c.name, "period_hours": round(2 * math.pi / c.omega / 3600.0, 3),
                          "equilibrium_amplitude_m": round(c.amplitude, 4),
                          "solved": c.solved, "response": c.response}
                         for c in solution.constituents],
        "median_spring_range_m": round(float(np.median(rng[sea])), 3) if sea.any() else 0.0,
        "amphidromes": len(amphidromes(solution)),
    })
    if m2 is not None:
        out["dominant_semidiurnal"] = m2.name
    if k1 is not None:
        out["dominant_diurnal"] = k1.name
    return out
