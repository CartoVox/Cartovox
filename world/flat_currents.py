"""A flat world's ocean currents (docs/design/flat-worlds.md, P3).

Each sea of the sheet is a basin bounded by its coasts and, where the sheet
does not wrap, by its edge. The wind's stress on it drives a gyre, solved as
Stommel's (1948) steady barotropic vorticity balance for the depth-
integrated transport streamfunction ``psi`` (m3/s):

    r * laplacian(psi) + beta * d(psi)/dx = curl(tau) / rho_w

with ``psi = 0`` on every coast and at the sheet's edge, ``u = -dpsi/dy``,
``v = dpsi/dx`` the transport per metre of width, ``r`` the bottom friction
(s^-1), ``beta`` the gradient of the Coriolis parameter northward
(m^-1 s^-1) and ``tau = rho_air * C_D * |U| * U`` the stress of the surface
wind ``U``.

* On a world that does not spin (``flat_wind_turn_deg`` 0) there is no
  Coriolis force and no ``beta``: the balance is friction alone, and the
  gyre is symmetric, the wind's drift returning along the coasts.
* On a spinning world the author's turn sets the Coriolis parameter
  ``f0 = r_air * tan(turn)`` (world/flat_climate.py ``coriolis``). A plane
  that spins as one has the same ``f`` everywhere and so no ``beta``; this
  model gives the spin a gentle northward strengthening (:data:`BETA_SHARE`
  of ``|f0|`` across half the sheet's height), the plane's analogue of the
  globe's mid-latitude beta-plane. With it the return flow crowds against
  each basin's western shore within Stommel's width ``r / beta``: a
  western-boundary current. A torus has no beta (its north and south edges
  meet).

The surface current is the gyre's transport spread over a wind-driven layer
of :data:`LAYER_M` plus the wind's own Ekman drift (:data:`DRIFT_SHARE` of
the wind, turned up to 45 degrees with the spin). Each island takes its own
streamfunction by the island rule (:func:`solve`), so currents pass
between it and the mainland and circle it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .flat_solve import EAST, NORTH, SOUTH, WEST, bicgstab

RHO_AIR = 1.2
RHO_WATER = 1025.0
DRAG = 1.3e-3
#: Bottom friction of the gyre, s^-1 (a spin-down of about six days).
BOTTOM_FRICTION = 2.0e-6
#: The western boundary layer is held at least this many climate cells wide,
#: so the grid resolves it.
BOUNDARY_CELLS = 2.5
#: The spin's strengthening northward, as a share of ``|f0|`` across half the
#: sheet's height, unless the author sets ``flat_spin_gradient``.
BETA_SHARE = 0.5
#: The wind-driven layer the gyre's transport is carried in, m.
LAYER_M = 250.0
#: The surface drift, as a share of the wind.
DRIFT_SHARE = 0.025
#: A sea climate cell is one at least this much sea.
SEA_SHARE = 0.5
#: The most islands given their own circulation, the largest first.
ISLAND_LIMIT = 48


@dataclass
class Currents:
    u: np.ndarray                 # surface current east, m/s, on the climate grid
    v: np.ndarray                 # north
    psi: np.ndarray               # transport streamfunction, m3/s
    gyre_u: np.ndarray            # the gyre's part of the surface current, m/s
    gyre_v: np.ndarray
    basin: np.ndarray             # basin number per cell, 0 on land and in the void
    beta: float
    friction: float
    boundary_km: float            # Stommel's width r / beta (inf without beta)
    residual: float
    islands: int = 0              # islands with their own streamfunction
    island_psi: tuple = ()        # each island's streamfunction, m3/s


def basins(grid, sea):
    """The seas of the sheet, four-connected (wrapping on a torus), numbered
    from 1 by size; 0 on land and in the void."""
    from .flat_climate import label_four
    return label_four(sea, grid.wraps, grid.wraps_y)


def wind_stress(u_monthly, v_monthly):
    """The year's mean stress of the surface wind, N/m2, east and north."""
    speed = np.hypot(u_monthly, v_monthly)
    return ((RHO_AIR * DRAG * speed * u_monthly).mean(axis=0),
            (RHO_AIR * DRAG * speed * v_monthly).mean(axis=0))


def islands(grid, sea):
    """The land the gyres flow round: every four-connected piece of land
    (wrapping on a torus) that touches neither the sheet's edge nor the
    void, numbered from 1 by size, 0 elsewhere. On a torus, which has no
    edge, the largest land is the coast every streamfunction is measured
    from and the rest are islands. At most :data:`ISLAND_LIMIT`, the
    largest; smaller ones stay at the coast's ``psi = 0``."""
    from .flat_climate import label_four
    land = ~sea & grid.inside
    labels = label_four(land, grid.wraps, grid.wraps_y)
    if not labels.max():
        return labels
    fixed = np.zeros(int(labels.max()) + 1, dtype=bool)
    if grid.edge == "ring":
        fixed[np.unique(labels[[0, -1], :])] = True
    elif grid.wraps:
        fixed[1] = True
    else:
        rim = np.zeros(land.shape, dtype=bool)
        rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
        void = ~grid.inside
        near_void = void | np.roll(void, 1, 0) | np.roll(void, -1, 0) | np.roll(void, 1, 1) \
            | np.roll(void, -1, 1)
        fixed[np.unique(labels[(rim | near_void) & land])] = True
    fixed[0] = True
    numbers = np.flatnonzero(~fixed)[:ISLAND_LIMIT]
    out = np.zeros(labels.shape, dtype=np.int32)
    for index, number in enumerate(numbers, 1):
        out[labels == number] = index
    return out


def solve(cgrid, sea_share, u_monthly, v_monthly, f0, beta, spin=None):
    """The gyres and surface currents on the climate grid ``cgrid``
    (world/flat_climate.py ``ClimateGrid``) from the months' winds, for the
    spin's Coriolis parameter ``f0`` and its northward strengthening
    ``beta`` (world/flat_climate.py ``coriolis``).

    Each island takes its own constant streamfunction, set by the island
    rule of a frictional ocean (Godfrey 1989; Pedlosky et al. 1997): the
    vorticity equation summed over the island, ``r`` times the flow's
    circulation round its coast equals the wind stress's, so a sea's
    current passes between an island and the mainland by as much as the
    wind round the island drives. It is solved by superposition: the gyre
    with every coast at ``psi = 0``, one more field per island at
    ``psi = 1`` on it, and the small system of each island's sum.

    ``spin`` is a doughnut's Coriolis parameter and its northward gradient
    row by row (world/flat_climate.py ``_torus_spin``): there ``beta``
    changes sign between the outer and inner equators, the Laplacian takes
    the surface's metric (world/flat_climate.py ``metric``) and the wind's
    drift turns with the local ``f``."""
    grid = cgrid.grid
    st = cgrid.stencil
    sea = (sea_share >= SEA_SHARE) & grid.inside
    basin = basins(grid, sea)
    dx = grid.cell_km * 1000.0
    friction = max(BOTTOM_FRICTION, beta * BOUNDARY_CELLS * dx)
    if spin is not None:
        from .flat_climate import metric
        faces = metric(grid)
        beta_cells = np.repeat(np.asarray(spin[1], dtype=float), grid.w)
        # The narrowest western layer on the doughnut is resolved.
        friction = max(BOTTOM_FRICTION, float(np.abs(beta_cells).max()) * BOUNDARY_CELLS * dx)
    tx, ty = wind_stress(u_monthly, v_monthly)
    de_y, dn_x = grid.gradient(ty)[0], grid.gradient(tx)[1]
    curl = (de_y - dn_x) / 1000.0                      # N/m3 (gradients are per km)
    forcing = np.where(grid.inside, curl / RHO_WATER, 0.0).reshape(-1)
    n = st.n
    active = sea.reshape(-1)
    lap = friction / (dx * dx)
    coefficients = []
    for d in (EAST, WEST, NORTH, SOUTH):
        coefficient = lap
        if d == EAST:
            coefficient = lap + beta / (2.0 * dx)
        elif d == WEST:
            coefficient = lap - beta / (2.0 * dx)
        coefficients.append(coefficient)
    if spin is not None:
        sx = faces.area / (grid.dy_km / grid.cell_km)
        coefficients = [lap * faces.diffusion[EAST] + beta_cells / (2.0 * dx * sx),
                        lap * faces.diffusion[WEST] - beta_cells / (2.0 * dx * sx),
                        lap * faces.diffusion[NORTH], lap * faces.diffusion[SOUTH]]
    island = islands(grid, sea).reshape(-1)
    count = int(island.max())
    # Row 0: every coast at 0. Row k: island k held at 1, no wind.
    rhs = np.zeros((1 + count, n))
    rhs[0] = np.where(active, forcing, 0.0)
    padded = np.append(island, 0)
    for d in range(4):
        neighbour_island = padded[st.neighbour[d]]
        for k in range(1, count + 1):
            rhs[k] -= np.where(active & (neighbour_island == k), coefficients[d], 0.0)
    centre = -4.0 * lap if spin is None else -lap * faces.diffusion.sum(axis=0)
    diag = np.where(active, centre, 1.0).reshape(1, -1)
    # A whisper of damping keeps a sea with no coast at all (a torus of
    # water) from having a free constant.
    diag = diag - np.where(active, 1e-4 * lap, 0.0).reshape(1, -1)
    off = np.zeros((4, 1, n))
    for d in range(4):
        # A coast or the void is held: its coefficient multiplies an inactive
        # cell, which solves to 0 (an island's own value is on the right).
        off[d, 0] = np.where(active, coefficients[d], 0.0)
    fields, residual, _iterations = bicgstab(st, diag, off, rhs, tol=1e-7, maxiter=2000)
    fields = np.where(active[None], fields, 0.0)
    for k in range(1, count + 1):
        fields[k, island == k] = 1.0
    psi = fields[0]
    if count:
        # The island rule: on each island the operator, summed over its cells,
        # equals the wind's curl summed over them (its circulation round it).
        full = np.zeros((4, 1, n))
        for d in range(4):
            full[d, 0] = np.where(st.neighbour[d] < n, coefficients[d], 0.0)
        full_diag = np.broadcast_to(np.asarray(centre, dtype=float), (n,)).reshape(1, n)
        applied = st.matvec(full_diag, full, fields)
        matrix = np.zeros((count, count))
        target = np.zeros(count)
        for k in range(1, count + 1):
            cells = island == k
            matrix[k - 1] = applied[1:, cells].sum(axis=1)
            target[k - 1] = forcing[cells].sum() - applied[0, cells].sum()
        try:
            weights = np.linalg.solve(matrix, target)
        except np.linalg.LinAlgError:
            weights = np.linalg.lstsq(matrix, target, rcond=None)[0]
        psi = psi + weights @ fields[1:]
    else:
        weights = np.zeros(0)
    psi = psi.reshape(grid.h, grid.w)
    dpsi_e, dpsi_n = grid.gradient(psi)
    # Gradients are per km: transport per metre of width, then the layer.
    gyre_u = np.where(sea, -dpsi_n / 1000.0 / LAYER_M, 0.0)
    gyre_v = np.where(sea, dpsi_e / 1000.0 / LAYER_M, 0.0)
    wind_u = u_monthly.mean(axis=0)
    wind_v = v_monthly.mean(axis=0)
    turn = math.copysign(min(math.radians(45.0), math.atan(abs(f0) / _air_friction())), f0) if f0 else 0.0
    cos, sin = math.cos, math.sin
    if spin is not None:
        local = np.asarray(spin[0], dtype=float)[:, None]
        turn = np.sign(local) * np.minimum(math.radians(45.0), np.arctan(np.abs(local) / _air_friction()))
        cos, sin = np.cos, np.sin
    # The drift is turned with the spin, to the right for a positive turn.
    drift_u = DRIFT_SHARE * (wind_u * cos(turn) + wind_v * sin(turn))
    drift_v = DRIFT_SHARE * (-wind_u * sin(turn) + wind_v * cos(turn))
    u = np.where(sea, gyre_u + drift_u, 0.0)
    v = np.where(sea, gyre_v + drift_v, 0.0)
    return Currents(u=u, v=v, psi=psi, gyre_u=gyre_u, gyre_v=gyre_v, basin=basin, beta=beta, friction=friction,
                    boundary_km=(friction / beta / 1000.0) if beta > 0.0 else math.inf,
                    residual=float(residual.max()), islands=count,
                    island_psi=tuple(float(value) for value in weights))


def _air_friction():
    from .flat_climate import AIR_FRICTION
    return AIR_FRICTION


def boundary_speeds(currents, grid):
    """The gyre's fastest flow (its 90th percentile) within three cells of
    each basin's western and eastern shores, m/s, over the basins of at
    least a hundred cells and the rows ten cells wide: what says whether the
    return flow crowds west. The wind's drift is left out."""
    west = []
    east = []
    speed = np.hypot(currents.gyre_u, currents.gyre_v)
    for number in range(1, int(currents.basin.max()) + 1):
        cells = currents.basin == number
        rows = np.flatnonzero(cells.any(axis=1))
        if cells.sum() < 100:
            continue
        reach = 3
        west_mask = np.zeros_like(cells)
        east_mask = np.zeros_like(cells)
        for row in rows:
            columns = np.flatnonzero(cells[row])
            if columns.size < 10:
                continue
            west_mask[row, columns[:reach]] = True
            east_mask[row, columns[-reach:]] = True
        if west_mask.any() and east_mask.any():
            west.append(float(np.percentile(speed[west_mask], 90)))
            east.append(float(np.percentile(speed[east_mask], 90)))
    if not west:
        return None
    return {"west_ms": round(float(np.mean(west)), 3), "east_ms": round(float(np.mean(east)), 3)}
