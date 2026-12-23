"""A flat world's climate, water and biomes (docs/design/flat-worlds.md, P3).

The globe's climate (world/climate.py) is written in latitude bands and the
Coriolis force of a sphere; a flat world has neither. This is the flat
world's own climate, read from its sun's insolation field month by month
(world/flat_sun.py). The large-scale parts are solved on a *climate grid*,
the sheet in blocks of a few cells (:class:`ClimateGrid`, about
:data:`CLIMATE_CELLS` along the long side); what the ground's detail decides
(height, coasts, slopes) is put back at the sheet's own cells.

1. **Energy balance.** Budyko-North's balance on the plane, month by month:
   ``C dT/dt = S (1 - albedo) - (A + B T) + div(K grad T) - c_p rho H u.grad T``
   with ``S`` the sun's flux, snow and ice brightening the albedo, ``A + B T``
   the heat the air loses to space (``A`` lowered by the planet's
   greenhouse), ``K`` the air's heat transport (a diffusion over
   :data:`HEAT_REACH_KM`, stronger where warm air carries more vapour: the
   diffusion of moist static energy), ``C`` the heat capacity (a shallow
   land, a :data:`SEA_LAYER_M` sea mixed layer, by each climate cell's land
   share) and the last term the heat the currents carry in the sea. The
   year is periodic, so it is solved exactly harmonic by harmonic: the sea's
   lag and damped swing come out of ``i omega C``, not a spin-up. A land and
   a sea surface in each climate cell then answer the same forcing with their
   own capacities, coupled to the cell's air (:data:`TILE_COUPLING`), and
   the ground is cooled :data:`LAPSE_C_PER_KM` with height.
2. **Pressure and winds.** Warm air holds low pressure and cold air high
   (:data:`PRESSURE_HPA_PER_K` about a smoothed field). The surface wind is
   the balance of that gradient, friction (:data:`AIR_FRICTION`) and the
   Coriolis force of the author's spin, ``f0 = r tan(turn)`` from
   ``flat_wind_turn_deg`` (none on a still world), strengthening gently
   northward (world/flat_currents.py). Ranges block the wind that would
   climb them (:data:`BLOCK_HEIGHT_M`) and turn it along them; by day the
   land draws a sea breeze (:data:`BREEZE_MS`).
3. **Currents** in each basin: world/flat_currents.py.
4. **Moisture and rain.** Each month's column vapour ``W`` is the steady
   state of ``div(U W) + lambda W = E``: carried by the wind in the
   conservative donor-cell flux form the globe's transport uses, evaporated
   from open sea by its warmth, wind and the air's dryness, and from land as
   part of its last rain, rained out at ``lambda``: steadily, faster where
   air converges or nears saturation, much faster where the wind climbs a
   slope, slower under sinking air. Rain on the sheet's cells is the climate
   cell's rain shared out by the cells' own rain-out rates, so the windward
   slope of a range gets more than its lee.
5. **Months to classes.** Monthly temperature and rain give snow, the
   growing season, sea ice, the Köppen-Geiger class (Kottek et al. 2006,
   from twelve real months) and the biome.
6. **Rivers and lakes** (world/flat_hydrology.py): the hollows the rivers
   would have filled with sediment are plains before the climate reads the
   ground; afterwards the months' snow, runoff and baseflow are gathered
   down the drainage tree, the surviving hollows hold lakes as far as their
   water balance allows, and the rivers take the globe's regimes.

Nothing here reads a latitude, and nothing here is read by a globe or a disc.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, Optional

import numpy as np

from .flat_solve import EAST, NORTH, SOUTH, WEST, bicgstab, stencil

MONTHS = 12
#: The climate grid's long side, in cells, at most; and the energy
#: balance's, whose heat transport reaches thousands of km.
CLIMATE_CELLS = 120
ENERGY_CELLS = 80
#: Planetary albedo with clouds, and of snow and sea ice; the freezing ramp, °C.
ALBEDO = 0.30
ICE_ALBEDO = 0.55
FREEZE_RAMP_C = (0.0, -15.0)
#: Outgoing longwave A + B T, W/m2 and W/m2/K (Budyko 1969; North 1975).
OLR_A = 203.3
OLR_B = 2.09
#: Heat capacities, J/m2/K: the land's (its air and top soil) and the sea's
#: mixed layer.
LAND_CAPACITY = 1.0e7
SEA_LAYER_M = 50.0
WATER_HEAT = 4.18e6          # J/m3/K
#: The air's heat transport, as a diffusion over this reach (dry air).
HEAT_REACH_KM = 1000.0
#: Latent heat over the air's heat capacity, K, and the air's humidity.
LATENT_OVER_CP = 2490.0
RELATIVE_HUMIDITY = 0.8
#: A surface's coupling to its climate cell's air, W/m2/K.
TILE_COUPLING = 8.0
#: The layer the currents carry heat in, m.
CURRENT_HEAT_LAYER_M = 50.0
LAPSE_C_PER_KM = 6.5
#: Sea water freezes, °C.
SEA_FREEZE_C = -1.8
#: Passes of the energy balance, each with the albedo of the one before.
ALBEDO_PASSES = 3
#: A ring's belt (world/ringworld.py) is a few heat reaches wide and has no
#: seasons under a still lamp, so it is nearly one temperature rim to rim and
#: its ice is all or nothing: across the freezing ramp the ice's brightening
#: outweighs the heat lost to space (S dalbedo/dT > OLR_B), the bistable belt
#: of Budyko's model. The passes then decide which state the belt is in, so a
#: ring starts ice-free with its heat already carried (not from each cell's
#: own equilibrium, which ices the dim rims and walked a belt with a warm
#: state into a snowball) and passes until its albedo settles, at most this
#: many times.
RING_ALBEDO_PASSES = 40
RING_ALBEDO_SETTLED = 1e-3

#: Thermal pressure: hPa per °C of warmth about the field smoothed over
#: :data:`PRESSURE_SMOOTH_KM`.
PRESSURE_HPA_PER_K = 2.0
PRESSURE_SMOOTH_KM = 300.0
RHO_AIR = 1.2
#: Boundary-layer friction, s^-1: winds cross the isobars at
#: ``atan(f / r)`` from the gradient.
AIR_FRICTION = 1.2e-4
#: The steepest turn a spin is held to, degrees.
MAX_TURN_DEG = 85.0
#: The strongest strengthening of the spin across half the sheet an author
#: may set (``flat_spin_gradient``). Past 1 the spin changes sign before the
#: foot of the sheet and turns the other way below it, as a globe's does
#: across its equator.
MAX_SPIN_GRADIENT = 2.0
MAX_WIND_MS = 25.0
#: Inside the world's edge, the wind across it fades out over this, km.
EDGE_LAYER_KM = 300.0
#: A range this high blocks almost all the wind that would climb it (the
#: share :data:`BLOCK_MAX`).
BLOCK_HEIGHT_M = 3000.0
BLOCK_MAX = 0.85
#: The sea breeze at the coast at full sun, m/s, its reach inland, km, and the
#: share of the day's onshore wind the night's offshore one does not undo.
BREEZE_MS = 3.0
BREEZE_REACH_KM = 40.0
BREEZE_NET_SHARE = 0.5
#: A ring's rim walls (world/ringworld.py): the air cools with height only up
#: to the tropopause, m, then holds its temperature; the cold layer draining
#: down a wall's face is this share of its height deep, at most the second
#: number, m, and its flow fades this far out across the floor, km (at most a
#: quarter of the belt's width).
TROPOPAUSE_M = 11000.0
KATABATIC_DEPTH_SHARE = 0.01
KATABATIC_DEPTH_MAX_M = 250.0
KATABATIC_REACH_KM = 150.0

#: Column vapour the air holds at 15 °C, kg/m2.
COLUMN_CAPACITY_15 = 30.0
#: The steady rain-out time, days, and how sinking or rising air moves it
#: (divergence per s that halves or doubles it).
RAIN_DAYS = 9.0
DIVERGENCE_REF = 5.0e-6
#: The vapour's scale height, m: air lifted this far has lifted its vapour
#: past condensing, and the share of what condenses on a slope that falls
#: there (the rest is carried on or evaporates again).
VAPOUR_HEIGHT_M = 2500.0
OROGRAPHIC_EFFICIENCY = 0.4
#: Air past this share of its capacity rains the excess out within a day.
RAIN_HUMIDITY = 0.8
SATURATED_DAYS = 1.0
#: Evaporation from a 20 °C sea under a 6 m/s wind and 60 % humid air, mm a
#: year.
SEA_EVAPORATION_MM = 1000.0
#: The share of the land's rain that evaporates again into the air.
RECYCLED_SHARE = 0.3
#: The eddies' mixing of the vapour, m2/s: it spreads what the mean wind
#: piles up over a few hundred km.
VAPOUR_DIFFUSIVITY = 8.0e5
MOISTURE_PASSES = 2
#: The most (and, inverted, the least) of its climate cell's rain a sheet
#: cell takes for its own slope and breeze.
FINE_SHARE = 3.0
#: The share of the surface wind's convergence the column's vapour follows.
CONVERGING_VAPOUR = 0.3
#: Water the warmth takes back, mm a year per °C (Holdridge's 58.93).
PET_MM_PER_C = 58.93
SECONDS_PER_DAY = 86400.0
SECONDS_PER_YEAR = 365.25 * SECONDS_PER_DAY
#: Snow: all of a month's precipitation below the first, none above the second.
SNOW_C = (-2.0, 2.0)
#: A month of growth is one at or above this mean temperature, °C.
GROWING_C = 5.0
ABYSS_M = -200.0


@dataclass
class FlatClimate:
    temperature_c: np.ndarray       # the year's mean near the ground, °C
    monthly_c: np.ndarray           # (12, h, w)
    wind_e: np.ndarray              # the year's mean surface wind, m/s
    wind_n: np.ndarray
    pressure_hpa: np.ndarray        # the year's mean anomaly about the world's mean
    precipitation_mm: np.ndarray    # the year's
    discharge_m3s: np.ndarray
    river: np.ndarray
    lake: np.ndarray
    downstream: np.ndarray          # flat index of the cell each drains to, -1 at an outlet
    biome: np.ndarray               # generated biome table index, -1 in the void
    wind_monthly_e: Optional[np.ndarray] = None      # (12, h, w)
    wind_monthly_n: Optional[np.ndarray] = None
    pressure_monthly_hpa: Optional[np.ndarray] = None
    rain_monthly_mm: Optional[np.ndarray] = None     # (12, h, w): each month's
    snow_share: Optional[np.ndarray] = None          # of the year's precipitation
    growing_months: Optional[np.ndarray] = None
    sea_ice_months: Optional[np.ndarray] = None
    current_e: Optional[np.ndarray] = None           # surface current, m/s
    current_n: Optional[np.ndarray] = None
    koppen: Optional[np.ndarray] = None              # world/koppen.py classes, -1 off land
    aridity: Optional[np.ndarray] = None             # rain over Köppen's dry line
    ground_m: Optional[np.ndarray] = None            # the ground with its filled hollows
    water: Any = None                                # world/flat_hydrology.py FlatWater
    measures: Dict[str, Any] = field(default_factory=dict)


def saturation(t_c):
    """Saturation vapour pressure, hPa (Magnus)."""
    t = np.asarray(t_c, dtype=float)
    return 6.112 * np.exp(17.67 * t / (t + 243.5))


def planet_wetness(cfg) -> float:
    """The planet's water budget against the default one
    (``global_mean_precip_mm``, the Climate panel's rainfall): it scales the
    sea's evaporation, so the closed budget's rain follows it."""
    from .config import PlanetConfig
    default = float(PlanetConfig.global_mean_precip_mm)
    value = float(getattr(cfg, "global_mean_precip_mm", default) or default)
    return max(value, 0.0) / default


def year_seconds(cfg) -> float:
    """The world's year, s: its days of its own length."""
    days = float(getattr(cfg, "year_length_days", 365.25) or 365.25)
    hours = float(getattr(cfg, "day_length_hours", 24.0) or 24.0)
    return max(days * hours * 3600.0, 1.0)


# ---------------------------------------------------------------------------
# The climate grid
# ---------------------------------------------------------------------------

@dataclass
class ClimateGrid:
    """The sheet in ``k x k`` blocks: where the large-scale climate is solved."""

    fine: Any
    k: int
    grid: Any
    stencil: Any

    def _padding(self, lead):
        h, w = self.fine.h, self.fine.w
        return [(0, 0)] * lead + [(0, self.grid.h * self.k - h), (0, self.grid.w * self.k - w)]

    def down(self, values, weight=None):
        """Block means of a sheet field (``(..., h, w)``), weighted by
        ``weight`` where a block has any."""
        values = np.asarray(values, dtype=float)
        lead = values.ndim - 2
        mode = "wrap" if self.fine.wraps else "edge"
        padding = self._padding(lead)
        if self.fine.edge == "ring":
            values = np.pad(values, [(0, 0)] * lead + [padding[-2], (0, 0)], mode="edge")
            padding = [(0, 0)] * (lead + 1) + [padding[-1]]
        padded = np.pad(values, padding, mode=mode)
        shape = values.shape[:lead] + (self.grid.h, self.k, self.grid.w, self.k)
        blocks = padded.reshape(shape)
        plain = blocks.mean(axis=(-3, -1))
        if weight is None:
            return plain
        weights = np.pad(np.asarray(weight, dtype=float), self._padding(0), mode=mode)
        weights = weights.reshape(self.grid.h, self.k, self.grid.w, self.k)
        total = weights.sum(axis=(1, 3))
        weighted = (blocks * weights).sum(axis=(-3, -1)) / np.maximum(total, 1e-12)
        return np.where(total > 0.0, weighted, plain)

    def up(self, values):
        """A climate-grid field read at the sheet's cells, bilinearly."""
        values = np.asarray(values, dtype=float)
        if self.k == 1:
            return values.copy()
        hc, wc = self.grid.h, self.grid.w
        y = (np.arange(self.fine.h) + 0.5) / self.k - 0.5
        x = (np.arange(self.fine.w) + 0.5) / self.k - 0.5
        if not self.fine.wraps_y:
            y = np.clip(y, 0.0, hc - 1.0)
        if self.fine.wraps:
            r0 = np.floor(y).astype(np.int64)
            c0 = np.floor(x).astype(np.int64)
            fy, fx = y - r0, x - c0
            r0, c0 = r0 % hc, c0 % wc
            r1, c1 = (r0 + 1) % hc, (c0 + 1) % wc
        else:
            y = np.clip(y, 0.0, hc - 1.0)
            x = np.clip(x, 0.0, wc - 1.0)
            r0 = np.floor(y).astype(np.int64)
            c0 = np.floor(x).astype(np.int64)
            fy, fx = y - r0, x - c0
            r1, c1 = np.minimum(r0 + 1, hc - 1), np.minimum(c0 + 1, wc - 1)
        fy = fy[:, None]
        fx = fx[None, :]
        top = values[..., r0, :]
        bottom = values[..., r1, :]
        top = top[..., c0] * (1.0 - fx) + top[..., c1] * fx
        bottom = bottom[..., c0] * (1.0 - fx) + bottom[..., c1] * fx
        return top * (1.0 - fy) + bottom * fy


#: The fewest cells the short side of a climate grid keeps. A long narrow
#: sheet (40,000 x 500 km) brought its long side to the cell budget by
#: blocks so large its short side fell to one row, which is no grid at all;
#: at two rows the seasonal winds and rain had no room to differ, and the
#: build failed on cells with yearly rain but no seasonal pattern.
MIN_SHORT_SIDE = 6


def climate_grid(grid, cells: Optional[int] = None) -> ClimateGrid:
    """The climate grid of a sheet: blocks of ``k`` cells, ``k`` the least
    that brings the long side to ``cells`` (:data:`CLIMATE_CELLS`) or fewer,
    but never so large that the short side keeps fewer than
    :data:`MIN_SHORT_SIDE` cells (a long narrow sheet then has a longer
    climate grid, not a flattened one)."""
    from .planar_grid import PlanarGrid
    cells = int(cells or CLIMATE_CELLS)
    k = max(1, int(math.ceil(max(grid.w, grid.h) / cells)))
    k = max(1, min(k, min(grid.w, grid.h) // MIN_SHORT_SIDE))
    hc, wc = -(-grid.h // k), -(-grid.w // k)
    probe = ClimateGrid(fine=grid, k=k, grid=None, stencil=None)
    probe.grid = type("Size", (), {"h": hc, "w": wc})()
    inside = probe.down(grid.inside.astype(float)) > 0.0
    if grid.torus is not None:
        from .planar_grid import TorusGrid
        coarse = TorusGrid(wc, hc, *grid.torus, tube=grid.tube)
    else:
        coarse = PlanarGrid(wc, hc, grid.cell_km * k, edge=grid.edge, inside=inside)
    return ClimateGrid(fine=grid, k=k, grid=coarse, stencil=stencil(hc, wc, grid.wraps, grid.wraps_y))


def metric(grid):
    """A doughnut's face factors for the five-point solves (None on a sheet
    of equal square cells): with each row's east-west scale ``sx`` and the
    north-south scale ``sy`` against the chart cell (world/planar_grid.py
    ``TorusGrid``), a cell is ``sx sy`` chart cells in area, its east and
    west faces ``sy`` long and its north and south faces the mean ``sx`` of
    the two rows. ``diffusion`` turns a chart diffusion coefficient into
    the finite-volume one through each face (E, W: ``1 / sx^2``; N, S:
    ``sx_face / (sx sy^2)``), ``length`` scales a velocity on a face to its
    flux and ``area`` divides a face flux by the cell's area; each is
    (4, n) or (n,), cells flattened row by row."""
    if getattr(grid, "torus", None) is None:
        return None
    w = grid.w
    sx = np.asarray(grid.row_scale, dtype=float)
    sy = grid.dy_km / grid.cell_km
    north = 0.5 * (sx + np.roll(sx, 1))
    south = 0.5 * (sx + np.roll(sx, -1))

    def spread(values):
        return np.repeat(values, w)

    across = spread(1.0 / sx ** 2)
    return SimpleNamespace(
        diffusion=np.stack([across, across, spread(north / (sx * sy * sy)),
                            spread(south / (sx * sy * sy))]),
        length=np.stack([np.full(grid.h * w, sy), np.full(grid.h * w, sy), spread(north), spread(south)]),
        area=spread(sx * sy))


def label_four(mask, wraps: bool, wraps_y: bool | None = None) -> np.ndarray:
    """Four-connected parts of ``mask`` numbered from 1 by size (largest
    first), 0 outside it; joined across the edges on a torus."""
    mask = np.asarray(mask, dtype=bool)
    h, w = mask.shape
    st = stencil(h, w, wraps, wraps_y)
    n = h * w
    flat = mask.reshape(-1)
    labels = np.where(flat, np.arange(n), n)
    while True:
        padded = np.append(labels, n)
        lowest = labels.copy()
        for d in range(4):
            other = padded[st.neighbour[d]]
            lowest = np.where(flat & (other < lowest), other, lowest)
        # Pointer jumping: a label points at the label of the cell it names.
        lowest = np.where(flat, np.append(lowest, n)[np.minimum(lowest, n)], n)
        if np.array_equal(lowest, labels):
            break
        labels = lowest
    out = np.zeros(n, dtype=np.int32)
    roots, counts = np.unique(labels[flat], return_counts=True)
    order = roots[np.argsort(-counts, kind="stable")]
    number = np.zeros(n + 1, dtype=np.int32)
    number[order] = np.arange(1, len(order) + 1, dtype=np.int32)
    out[flat] = number[labels[flat]]
    return out.reshape(h, w)


# ---------------------------------------------------------------------------
# Energy balance
# ---------------------------------------------------------------------------

def _albedo(t_c):
    warm, cold = FREEZE_RAMP_C
    frozen = np.clip((warm - np.asarray(t_c, dtype=float)) / (warm - cold), 0.0, 1.0)
    return ALBEDO + (ICE_ALBEDO - ALBEDO) * frozen


def moist_factor(t_c):
    """How much more heat warm, moist air carries than dry air for the same
    temperature difference: ``1 + (L/c_p) RH dq_s/dT``."""
    t = np.clip(np.asarray(t_c, dtype=float), -60.0, 60.0)
    qs = 0.622 * saturation(t) / 1000.0
    return 1.0 + LATENT_OVER_CP * RELATIVE_HUMIDITY * qs * 17.67 * 243.5 / (t + 243.5) ** 2


def _at(values, st, d):
    """Each cell's neighbour's value in direction ``d``; 0 past the edge."""
    padded = np.concatenate([values, np.zeros(values.shape[:-1] + (1,))], axis=-1)
    return padded[..., st.neighbour[d]]


@dataclass
class EnergyBalance:
    air: np.ndarray        # (12, n) the climate cells' air, °C at sea level
    land: np.ndarray       # (12, n) a land surface in each cell
    sea: np.ndarray        # (12, n) a sea surface in each cell
    residual: float
    iterations: int


def _carried_heat(grid, psi, land_share):
    """The heat the gyres carry, as each cell's face coefficients (4, n),
    W/m2/K: positive where the sea's water leaves the cell through the face,
    negative where it comes in (from that neighbour).

    The transport through a face is the difference of the streamfunction
    ``psi`` (m3/s) at its two corners, so whatever leaves one cell enters the
    next and the sum round every cell is exactly zero: the currents move heat
    and never make or lose it. A corner touching land takes that coast's
    streamfunction (an island's own constant, 0 on the mainland and the
    void), so no water crosses a coast. Only the top :data:`CURRENT_HEAT_LAYER_M`
    of the gyre's wind-driven layer carries the surface's warmth.
    """
    from .flat_currents import LAYER_M, SEA_SHARE
    h, w = grid.h, grid.w
    psi = np.asarray(psi, dtype=float).reshape(h, w)
    sea = (np.asarray(land_share).reshape(h, w) <= 1.0 - SEA_SHARE) & grid.inside
    psi = np.where(grid.inside, psi, 0.0)

    def padded(values):
        if grid.edge == "ring":
            return np.pad(np.pad(values, ((0, 0), (1, 1)), mode="wrap"), ((1, 1), (0, 0)))
        if grid.wraps:
            out = np.pad(values, ((1, 0), (1, 0)), mode="wrap")
            out = np.concatenate([out, out[:1]], axis=0)
            return np.concatenate([out, out[:, :1]], axis=1)
        return np.pad(values, 1)

    cells = padded(psi)
    wet = padded(sea)
    dry_psi = padded(np.where(sea, 0.0, psi))
    dry = padded((~sea).astype(float))

    def corners(values):
        return values[:-1, :-1] + values[:-1, 1:] + values[1:, :-1] + values[1:, 1:]

    # Corner (i, j) is the north-west corner of cell (i, j). A corner on a
    # coast takes the coast's own streamfunction (an island's constant,
    # world/flat_currents.py; 0 on the mainland and past the edge), so no
    # water crosses a coast and a current passes between two coasts.
    corner = 0.25 * corners(cells)
    open_water = wet[:-1, :-1] & wet[:-1, 1:] & wet[1:, :-1] & wet[1:, 1:]
    coast = corners(dry_psi) / np.maximum(corners(dry), 1.0)
    corner = np.where(open_water, corner, coast)
    nw, ne = corner[:-1, :-1], corner[:-1, 1:]
    sw, se = corner[1:, :-1], corner[1:, 1:]
    outward = np.empty((4, h, w))
    outward[EAST] = se - ne
    outward[WEST] = nw - sw
    outward[NORTH] = ne - nw
    outward[SOUTH] = sw - se
    dx = grid.cell_km * 1000.0
    scale = WATER_HEAT * (CURRENT_HEAT_LAYER_M / LAYER_M) / (dx * dx)
    carried = (scale * outward).reshape(4, h * w)
    faces = metric(grid)
    if faces is not None:
        # A face's transport is the streamfunction's difference whatever
        # the metric; a doughnut's cell holds sx sy chart cells of water.
        carried = carried / faces.area
    return carried


def energy_balance(cg, cfg, sun_c, land_share, currents=None) -> EnergyBalance:
    """The periodic year of the energy balance on the climate grid
    ``cg``; ``currents`` is the gyres' streamfunction on it (m3/s), whose
    heat the sea carries."""
    grid, st = cg.grid, cg.stencil
    n = st.n
    inside = grid.inside.reshape(-1)
    inside_pad = np.append(inside, False)
    share = np.asarray(land_share, dtype=float).reshape(-1)
    sea_capacity = WATER_HEAT * SEA_LAYER_M
    capacity = share * LAND_CAPACITY + (1.0 - share) * sea_capacity
    flux = np.asarray(sun_c, dtype=float).reshape(MONTHS, n)
    greenhouse = float(getattr(cfg, "atmospheric_greenhouse_c", 0.0) or 0.0)
    a = OLR_A - OLR_B * greenhouse
    omega = 2.0 * math.pi * np.arange(MONTHS // 2 + 1) / year_seconds(cfg)
    dx = grid.cell_km * 1000.0
    face = np.stack([(st.neighbour[d] < n) & inside & inside_pad[st.neighbour[d]]
                     for d in range(4)])
    faces_metric = metric(grid)
    advection = np.zeros((4, n))
    if currents is not None:
        advection = _carried_heat(grid, currents, share)
    months = np.clip((flux * (1.0 - ALBEDO) - a) / OLR_B, -80.0, 60.0)
    ring = grid.edge == "ring"
    # A ring's belt starts ice-free and passes until its ice settles
    # (RING_ALBEDO_PASSES); every other sheet as before.
    albedo = np.full_like(flux, ALBEDO) if ring else _albedo(months)
    solution = None
    residual = 0.0
    iterations = 0
    spectrum = None
    for _pass in range(RING_ALBEDO_PASSES if ring else ALBEDO_PASSES):
        moist = moist_factor(months.mean(axis=0))
        moist_pad = np.append(moist, 1.0)
        reach = (HEAT_REACH_KM * 1000.0) ** 2 / (dx * dx)
        coefficient = np.stack([
            np.where(face[d], OLR_B * reach * 0.5 * (moist + moist_pad[st.neighbour[d]]), 0.0)
            for d in range(4)])
        if faces_metric is not None:
            coefficient = coefficient * faces_metric.diffusion
        base = OLR_B + coefficient.sum(axis=0) + np.maximum(advection, 0.0).sum(axis=0)
        off = (np.minimum(advection, 0.0) - coefficient)[:, None, :]
        forcing = flux * (1.0 - albedo) - a
        spectrum = np.fft.rfft(forcing, axis=0)
        diag = base[None, :] + 1j * omega[:, None] * capacity[None, :]
        diag = np.where(inside[None, :], diag, 1.0)
        rhs = np.where(inside[None, :], spectrum, 0.0)
        solution, rows, iterations = bicgstab(st, diag, off.astype(complex), rhs,
                                              x0=solution, tol=2e-6, maxiter=2000)
        residual = float(rows.max())
        months = np.fft.irfft(solution, n=MONTHS, axis=0)
        settled = _albedo(months)
        if ring and float(np.abs(settled - albedo)[:, inside].max(initial=0.0)) < RING_ALBEDO_SETTLED:
            break
        albedo = settled
    # Each cell's land and sea surfaces: the year's mean is the air's, the
    # swing each one's own for its capacity, coupled to the air.
    land_hat = solution.copy()
    sea_hat = solution.copy()
    for k in range(1, solution.shape[0]):
        drive = spectrum[k] + TILE_COUPLING * solution[k]
        land_hat[k] = drive / (1j * omega[k] * LAND_CAPACITY + OLR_B + TILE_COUPLING)
        sea_hat[k] = drive / (1j * omega[k] * sea_capacity + OLR_B + TILE_COUPLING)
    land_months = np.fft.irfft(land_hat, n=MONTHS, axis=0)
    sea_months = np.fft.irfft(sea_hat, n=MONTHS, axis=0)
    fill = float(months[:, inside].mean()) if inside.any() else 0.0
    out = [np.where(inside[None, :], values, fill) for values in (months, land_months, sea_months)]
    return EnergyBalance(air=out[0], land=out[1], sea=out[2], residual=residual,
                         iterations=iterations)


# ---------------------------------------------------------------------------
# Pressure and winds
# ---------------------------------------------------------------------------

def coriolis(grid, cfg):
    """The author's spin: the Coriolis parameter at the middle (s^-1), its
    strengthening northward (s^-1 per m) and the field ``f`` on ``grid``."""
    from .flat_currents import BETA_SHARE
    turn = float(np.clip(float(getattr(cfg, "flat_wind_turn_deg", 0.0) or 0.0),
                         -MAX_TURN_DEG, MAX_TURN_DEG))
    f0 = AIR_FRICTION * math.tan(math.radians(turn))
    # How much the spin strengthens toward the top of the sheet, as a share
    # of |f0| across half its height: the author's (``flat_spin_gradient``).
    gradient = getattr(cfg, "flat_spin_gradient", None)
    share = BETA_SHARE if gradient is None else float(np.clip(float(gradient), 0.0, MAX_SPIN_GRADIENT))
    if getattr(grid, "torus", None) is not None:
        # A doughnut spins as a planet: f = 2 Omega n_z round the tube
        # (world/torus_world.py), held to the steepest turn this balance takes.
        from .torus_world import coriolis_rows
        rows, _beta_rows = coriolis_rows(grid, cfg)
        most = AIR_FRICTION * math.tan(math.radians(MAX_TURN_DEG))
        f = np.repeat(np.clip(rows, -most, most)[:, None], grid.w, axis=1)
        return float(np.abs(f).max()), float(np.abs(_beta_rows).max()), f
    beta = 0.0
    if f0 and not grid.wraps:
        beta = abs(f0) * share / (grid.height_km * 500.0)
    return f0, beta, f0 + beta * grid.y2d_km * 1000.0


#: Twice Earth's spin, s^-1: the Coriolis parameter at its poles.
EARTH_SPIN = 1.458e-4


def spin_latitude(config, rows: int):
    """Each of ``rows`` rows' *spin latitude* on a saved flat world
    (``world_config.json``'s mapping), degrees, and the km a degree of the
    sheet's height spans times 180 / pi: the latitude on a globe spinning as
    Earth does whose Coriolis parameter is the row's (``asin(f / 2 Omega)``).
    Readers built for a globe's latitude (where a cyclone can spin, which way
    a storm turns, where fronts run) read it on a flat world; a still world
    is all 0."""
    from .planar_grid import _sheet_settings
    width_km, height_km, _outline, edge = _sheet_settings(
        lambda name, default: config.get(name, default) if config.get(name) is not None
        else default)
    rows = max(int(rows), 1)
    if edge == "torus":
        from .config import load_saved_config
        from .torus_world import spin_hours, tube_of
        cfg, _report = load_saved_config(dict(config))
        v = 2.0 * math.pi * (0.5 - (np.arange(rows) + 0.5) / rows)
        omega = 2.0 * math.pi / (spin_hours(cfg) * 3600.0)
        # The spin along the ground's normal (2 Omega sin v on a round tube).
        f = 2.0 * omega * tube_of(cfg).normal(v)[1]
        latitude = np.degrees(np.arcsin(np.clip(f / EARTH_SPIN, -1.0, 1.0)))
        # The way round the tube, the sheet's height, over pi.
        return latitude, height_km / math.pi
    y_km = height_km / 2.0 - (np.arange(rows) + 0.5) * height_km / rows
    sheet = SimpleNamespace(wraps=edge == "wrap", height_km=height_km,
                            y2d_km=y_km[:, None])
    gradient = config.get("flat_spin_gradient")
    spin = SimpleNamespace(flat_wind_turn_deg=float(config.get("flat_wind_turn_deg") or 0.0),
                           flat_spin_gradient=None if gradient is None else float(gradient))
    _f0, _beta, f = coriolis(sheet, spin)
    latitude = np.degrees(np.arcsin(np.clip(f[:, 0] / EARTH_SPIN, -1.0, 1.0)))
    return latitude, height_km / math.pi


def blocked(grid, u, v, elevation):
    """Winds with the part that would climb a range taken away by the range's
    height (:data:`BLOCK_HEIGHT_M`): the air is turned along the range and
    the lee lies in its shelter."""
    ground = np.maximum(np.asarray(elevation, dtype=float), 0.0)
    de, dn = grid.gradient(_felt_ground(grid, grid.smooth(ground, 1)))
    slope = np.hypot(de, dn)
    steep = slope > 1.0                                  # 1 m per km
    ne = np.where(steep, de / np.maximum(slope, 1e-9), 0.0)
    nn = np.where(steep, dn / np.maximum(slope, 1e-9), 0.0)
    share = BLOCK_MAX * np.clip(ground / BLOCK_HEIGHT_M, 0.0, 1.0) * steep
    across = u * ne + v * nn
    return u - share * across * ne, v - share * across * nn


def edge_held(grid, u, v):
    """Winds that do not cross the world's edge: the part running across
    it fades out over :data:`EDGE_LAYER_KM` inside the sheet's edge (or the
    void's), so the air the edge stops turns along it instead of piling
    into its last row of cells. A torus has no edge."""
    from .flat_tectonics import edge_distance_km
    if grid.wraps_y:
        return u, v
    if grid.inside.all():
        # A rectangle: the wind into each side fades toward it, so the
        # corners, where two sides meet, take no wind into them either.
        across_e = np.clip((grid.width_km / 2.0 - np.abs(grid.x2d_km)) / EDGE_LAYER_KM, 0.0, 1.0)
        across_n = np.clip((grid.height_km / 2.0 - np.abs(grid.y2d_km)) / EDGE_LAYER_KM, 0.0, 1.0)
        return (u if grid.wraps else u * across_e), v * across_n
    distance = edge_distance_km(grid)
    de, dn = grid.gradient(distance)
    length = np.maximum(np.hypot(de, dn), 1e-9)
    ne, nn = de / length, dn / length
    fade = 1.0 - np.clip(distance / EDGE_LAYER_KM, 0.0, 1.0)
    across = u * ne + v * nn
    return u - fade * across * ne, v - fade * across * nn


def _held(grid, u, v):
    """Winds held under :data:`MAX_WIND_MS`, with none through a wall."""
    speed = np.hypot(u, v)
    scale = np.where(speed > MAX_WIND_MS, MAX_WIND_MS / np.maximum(speed, 1e-9), 1.0)
    u, v = u * scale, v * scale
    if grid.edge == "walled":
        u[..., :, 0] = np.maximum(u[..., :, 0], 0.0)
        u[..., :, -1] = np.minimum(u[..., :, -1], 0.0)
    if grid.edge in {"ring", "walled"}:
        v[..., 0, :] = np.minimum(v[..., 0, :], 0.0)
        v[..., -1, :] = np.maximum(v[..., -1, :], 0.0)
    return u, v


def pressure_winds(grid, air, f, elevation):
    """Each month's thermal pressure (hPa about the world's mean) and the
    surface wind that balances its gradient against friction and the
    Coriolis force ``f``: ``f k x U + r U = -grad(p) / rho``."""
    inside = grid.inside
    pressure = np.empty(air.shape)
    for month in range(air.shape[0]):
        filled = np.where(inside, air[month], float(air[month][inside].mean()))
        warmth = grid.smooth_km(filled, PRESSURE_SMOOTH_KM)
        pressure[month] = -PRESSURE_HPA_PER_K * (warmth - float(warmth[inside].mean()))
    de, dn = grid.gradient(pressure)
    # hPa per km to m/s2.
    gx = -de * 100.0 / 1000.0 / RHO_AIR
    gy = -dn * 100.0 / 1000.0 / RHO_AIR
    r = AIR_FRICTION
    denominator = r * r + f * f
    u = (r * gx + f * gy) / denominator
    v = (r * gy - f * gx) / denominator
    u, v = blocked(grid, u, v, elevation)
    u, v = edge_held(grid, u, v)
    u, v = _held(grid, u, v)
    return pressure, u, v


def rim_wind_speed(rim_m, gravity, belt_c):
    """The katabatic wind at a rim wall's foot, m/s, for a belt whose air is
    ``belt_c`` (°C): :func:`rim_winds` explains it."""
    cooling = LAPSE_C_PER_KM * min(rim_m, TROPOPAUSE_M) / 1000.0
    depth = min(KATABATIC_DEPTH_SHARE * rim_m, KATABATIC_DEPTH_MAX_M)
    return np.minimum(np.sqrt(gravity * depth * cooling / np.maximum(np.asarray(belt_c) + 273.15, 150.0)),
                      MAX_WIND_MS)


def rim_winds(grid, cfg, belt_c):
    """Each month's cold air draining off a ring's rim walls, m/s north.

    The air against a wall's upper face is colder than the belt's by the
    lapse rate over the wall's height (to the tropopause); denser, it runs
    down the face and out across the floor as a katabatic wind. Its speed is
    the cold layer's buoyant one, U = sqrt(g' D) with g' = g dT / T (``belt_c``
    the belt's mean air each month, °C) and D the layer's depth
    (:data:`KATABATIC_DEPTH_SHARE` of the wall, at most
    :data:`KATABATIC_DEPTH_MAX_M`), full on the wall and fading over
    :data:`KATABATIC_REACH_KM` beyond its foot. It runs across the belt,
    parallel to the spin axis, where the spin's Coriolis force is nil. Zero
    off a ring or without walls."""
    from .ringworld import rim_height, wall_profile, wall_width_share
    out = np.zeros((MONTHS, grid.h, grid.w))
    rim = rim_height(cfg) if grid.edge == "ring" else 0.0
    if rim <= 0:
        return out
    speed = rim_wind_speed(rim, float(cfg.gravity), np.asarray(belt_c, dtype=float))
    foot = (grid.height_km - grid.cell_km) / 2 - np.abs(grid.y2d_km) - wall_width_share(cfg.ring_air_holder) * grid.height_km
    reach = min(KATABATIC_REACH_KM, grid.height_km / 4)
    fade = np.where(wall_profile(grid, cfg.ring_air_holder) > 0, 1.0, np.exp(-np.maximum(foot, 0.0) / reach))
    toward_middle = -np.sign(grid.y2d_km) * fade
    return speed[:, None, None] * toward_middle[None]


def sea_breeze(grid, land, sun_monthly):
    """Each month's net onshore sea breeze, m/s: by day the land draws air
    in from the sea, the more the brighter the sun, and the night's land
    breeze undoes part of it (:data:`BREEZE_NET_SHARE` is left)."""
    share = grid.smooth_km(np.asarray(land, dtype=float), BREEZE_REACH_KM)
    de, dn = grid.gradient(share)
    toward_e = np.clip(de * BREEZE_REACH_KM, -1.0, 1.0)
    toward_n = np.clip(dn * BREEZE_REACH_KM, -1.0, 1.0)
    inside = grid.inside
    mean = max(float(np.asarray(sun_monthly).mean(axis=0)[inside].mean()), 1.0)
    strength = BREEZE_MS * BREEZE_NET_SHARE * np.clip(np.asarray(sun_monthly) / mean, 0.0, 2.0)
    return strength * toward_e, strength * toward_n


# ---------------------------------------------------------------------------
# Moisture and rain
# ---------------------------------------------------------------------------

def column_capacity(t_c):
    """The column vapour the air holds at ``t_c``, kg/m2."""
    return COLUMN_CAPACITY_15 * saturation(t_c) / saturation(15.0)


#: The narrowest relief that lifts the moist air as a whole, km, and the
#: narrowest front a sea breeze gathers it on. Air flows round or over a
#: hill much narrower than this in lee waves, and the column's rain-out does
#: not feel it. Every cell of a sheet of usual size
#: is wider; it matters on a sheet a few kilometres across, such as a habitat
#: cylinder's floor, where a steady rim wind otherwise climbed every 70 m
#: bump at many metres a second and striped the rain row by row.
LIFTING_RELIEF_KM = 1.0


def _felt_ground(grid, ground):
    """``ground`` (or a breeze's convergence) as the moist air feels it:
    unchanged on cells at least :data:`LIFTING_RELIEF_KM` wide, smoothed to
    that width on finer ones."""
    if grid.cell_km >= LIFTING_RELIEF_KM:
        return ground
    return grid.smooth_km(ground, LIFTING_RELIEF_KM)


def _rain_rates(grid, u, v, elevation):
    """The steady rain-out rate (s^-1) and the orographic one from the wind
    climbing the ground, per month."""
    divergence = grid.divergence(u, v) / 1000.0
    stability = np.clip(1.0 - divergence / DIVERGENCE_REF, 0.25, 4.0)
    base = stability / (RAIN_DAYS * SECONDS_PER_DAY)
    de, dn = grid.gradient(_felt_ground(grid, np.maximum(np.asarray(elevation, dtype=float), 0.0)))
    climb = np.maximum(u * de + v * dn, 0.0) / 1000.0     # m/s
    return base, OROGRAPHIC_EFFICIENCY * climb / VAPOUR_HEIGHT_M


def carrier_flow(st, inside, U, V, lengths=None):
    """The months' winds as the flows that carry the column's vapour through
    the climate cells' faces (m/s, outward from each cell), in the
    conservative donor-cell form the globe's transport uses
    (world/moisture_transport.py): what leaves one cell through a face
    enters the next.

    A column's air hardly converges as a whole: what the surface wind brings
    together low down leaves aloft. The vapour sits low (its scale height is
    :data:`VAPOUR_HEIGHT_M`), so the column's vapour converges with the
    boundary layer by a share of the surface wind's convergence. The face
    flow is the mean of the two cells' winds split as the globe's carrier
    splits it (``_project_face_flow``), into its non-divergent part, a
    Poisson solve per month, and the rest; the vapour rides all of the first
    and :data:`CONVERGING_VAPOUR` of the second. No vapour crosses the sheet's
    edge or into the void, so the world's rain is its evaporation; on a torus
    nothing is lost. Returns the open faces (4, n), the flows (4, months, n)
    and the share of the wind's face flow that was divergent (root mean
    square)."""
    inside_pad = np.append(inside, False)
    faces = np.stack([(~st.missing[d]) & inside & inside_pad[st.neighbour[d]]
                      for d in range(4)])
    raw = []
    for d, (own, sign) in enumerate(((U, 1.0), (U, -1.0), (V, 1.0), (V, -1.0))):
        raw.append(np.where(faces[d][None, :], sign * 0.5 * (own + _at(own, st, d)), 0.0))
        if lengths is not None:
            # A doughnut's faces differ in length: the flow is carried as
            # each face's flux, so what leaves one cell enters the next.
            raw[-1] = raw[-1] * lengths[d][None, :]
    divergence = sum(raw)
    count = faces.sum(axis=0).astype(float)
    open_cell = inside & (count > 0)
    # sum over open faces of (phi_neighbour - phi) = divergence, closed at
    # every other face; a touch of damping fixes the free constant.
    diag = np.where(open_cell, count + 1e-6, 1.0)[None, :]
    off = np.stack([np.where(faces[d], -1.0, 0.0) for d in range(4)])[:, None, :]
    rhs = np.where(open_cell[None, :], -divergence, 0.0)
    phi, _rows, _iterations = bicgstab(st, diag, off, rhs, tol=1e-8, maxiter=3000)
    flows = []
    norm = removed = 0.0
    for d in range(4):
        gradient = np.where(faces[d][None, :], _at(phi, st, d) - phi, 0.0)
        flows.append(raw[d] - (1.0 - CONVERGING_VAPOUR) * gradient)
        norm += float((raw[d] * raw[d]).sum())
        removed += float((gradient * gradient).sum())
    return faces, flows, round(math.sqrt(removed / max(norm, 1e-30)), 4)


@dataclass
class Moisture:
    rain: np.ndarray            # (12, h, w) mm/s on the climate grid
    base_rate: np.ndarray       # (12, h, w) s^-1
    vapour: np.ndarray          # (12, h, w) kg/m2
    evaporation: np.ndarray     # (12, h, w) mm/s
    residual: float
    budget: Dict[str, float]


def moisture(cg, air, u, v, land_share, elevation, sea_ice, wetness=1.0) -> Moisture:
    """Each month's steady column vapour and rain on the climate grid."""
    grid, st = cg.grid, cg.stencil
    n = st.n
    months = air.shape[0]
    inside = grid.inside.reshape(-1)
    dx = grid.cell_km * 1000.0

    def flat(values):
        return np.asarray(values, dtype=float).reshape(months, n)

    U, V = flat(u), flat(v)
    faces_metric = metric(grid)
    faces, flows, divergent = carrier_flow(st, inside, U, V,
                                           None if faces_metric is None else faces_metric.length)
    outflow = sum(np.maximum(flow, 0.0) for flow in flows) / dx
    off = np.stack([-np.maximum(-flows[d], 0.0) / dx for d in range(4)])
    # The eddies' mixing between neighbours inside the world.
    mixed = np.where(faces, VAPOUR_DIFFUSIVITY / (dx * dx), 0.0)
    if faces_metric is not None:
        outflow = outflow / faces_metric.area
        off = off / faces_metric.area
        mixed = mixed * faces_metric.diffusion
    outflow = outflow + mixed.sum(axis=0)[None, :]
    off = off - mixed[:, None, :]
    capacity = column_capacity(flat(air))
    base, orographic = _rain_rates(grid, u, v, elevation)
    base, orographic = flat(base), flat(orographic)
    share = np.asarray(land_share, dtype=float).reshape(1, n)
    speed = np.hypot(U, V)
    ice = flat(sea_ice)
    sea_warmth = saturation(np.clip(flat(air), -2.0, 32.0)) / saturation(20.0)
    pet = PET_MM_PER_C * np.maximum(flat(air), 0.0) / SECONDS_PER_YEAR
    off = np.where(inside[None, None, :], off, 0.0)
    vapour = 0.6 * capacity
    rain = (base + orographic) * vapour
    residual = 0.0
    evaporation = np.zeros_like(vapour)
    for _pass in range(MOISTURE_PASSES):
        humidity = np.clip(vapour / capacity, 0.0, 1.5)
        saturated = np.maximum(humidity - RAIN_HUMIDITY, 0.0) / (
            (1.0 - RAIN_HUMIDITY) * SATURATED_DAYS * SECONDS_PER_DAY)
        rate = base + orographic + saturated
        from_sea = (wetness * SEA_EVAPORATION_MM / SECONDS_PER_YEAR * sea_warmth
                    * (0.4 + 0.1 * np.minimum(speed, 10.0)) * np.clip((1.0 - humidity) / 0.4, 0.1, 1.5)
                    * (1.0 - ice) * (1.0 - share))
        from_land = np.minimum(RECYCLED_SHARE * rain, pet) * share
        evaporation = from_sea + from_land
        diag = np.where(inside[None, :], outflow + rate, 1.0)
        rhs = np.where(inside[None, :], evaporation, 0.0)
        vapour, rows, _iterations = bicgstab(st, diag, off, rhs, x0=vapour, tol=1e-5,
                                            maxiter=2500)
        vapour = np.maximum(vapour, 0.0)
        residual = float(rows.max())
        rain = rate * vapour
    area = np.where(inside, 1.0, 0.0)[None, :]
    # Means over the world's cells and months, as mm in a 365-day year.
    budget = {
        "divergent_share": divergent,
        "evaporation_mm_year": round(float((evaporation * area).sum() / area.sum() / months)
                                     * SECONDS_PER_YEAR, 1),
        "rain_mm_year": round(float((rain * area).sum() / area.sum() / months)
                              * SECONDS_PER_YEAR, 1),
    }
    shape = (months, grid.h, grid.w)
    return Moisture(rain=rain.reshape(shape), base_rate=(base + 0.0).reshape(shape),
                    vapour=vapour.reshape(shape), evaporation=evaporation.reshape(shape),
                    residual=residual, budget=budget)


def fine_rain(cg, moist: Moisture, u, v, breeze, elevation):
    """Each month's rain at the sheet's cells (mm/s): the climate cell's rain
    shared out by the cells' own rain-out rates, so a range's windward slope
    and a sea breeze's coast take more of it and the lee less."""
    grid = cg.fine
    base = cg.up(moist.base_rate)
    # The ground as the air feels it: a cell's own bumps lift no rain.
    ground = _felt_ground(grid, grid.smooth(np.maximum(np.asarray(elevation, dtype=float), 0.0), 2))
    de, dn = grid.gradient(ground)
    climb = np.maximum(u * de + v * dn, 0.0) / 1000.0
    converging = _felt_ground(grid, np.maximum(-grid.divergence(breeze[0], breeze[1]) / 1000.0, 0.0))
    rate = base + OROGRAPHIC_EFFICIENCY * climb / VAPOUR_HEIGHT_M + converging
    # A slope takes at most :data:`FINE_SHARE` times its block's rain: the
    # block's air cannot all rain on one cell of it.
    share = np.clip(rate / np.maximum(cg.up(cg.down(rate)), 1e-15), 1.0 / FINE_SHARE, FINE_SHARE)
    return np.maximum(cg.up(moist.rain), 0.0) * share


# ---------------------------------------------------------------------------
# Rivers and lakes
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Months to classes
# ---------------------------------------------------------------------------

def koppen(monthly_c, monthly_mm, land, cfg=None):
    """Köppen-Geiger classes from twelve months (Kottek et al. 2006), in
    world/koppen.py's numbering; -1 off land. Also Köppen's dryness: the
    year's precipitation over its dry line (under 1 is dry, under 0.5 a
    desert). Summer is each place's warmer six months; temperate and
    continental part at 0 °C, as the globe's classes do."""
    from .koppen import KOPPEN_INDEX as K
    t = np.asarray(monthly_c, dtype=float)
    p = np.maximum(np.asarray(monthly_mm, dtype=float), 0.0)
    land = np.asarray(land, dtype=bool)
    t_ann = t.mean(axis=0)
    t_hot = t.max(axis=0)
    t_cold = t.min(axis=0)
    p_ann = p.sum(axis=0)
    order = np.argsort(t, axis=0, kind="stable")
    by_warmth = np.take_along_axis(p, order, axis=0)
    winter, summer = by_warmth[:6], by_warmth[6:]
    p_min = p.min(axis=0)
    ps_min, ps_max = summer.min(axis=0), summer.max(axis=0)
    pw_min, pw_max = winter.min(axis=0), winter.max(axis=0)
    winter_share = winter.sum(axis=0) / np.maximum(p_ann, 1e-9)
    offset = np.where(winter_share >= 2.0 / 3.0, 0.0,
                      np.where(winter_share <= 1.0 / 3.0, 28.0, 14.0))
    scale = float(getattr(cfg, "dry_line_scale", 1.0) or 1.0) if cfg is not None else 1.0
    dry_line = np.maximum(10.0 * (2.0 * t_ann + offset), 60.0) * scale
    aridity = p_ann / dry_line
    out = np.full(t_ann.shape, -1, dtype=np.int16)
    polar = land & (t_hot < 10.0)
    out[polar & (t_hot < 0.0)] = K["EF"]
    out[polar & (t_hot >= 0.0)] = K["ET"]
    rest = land & ~polar
    dry = rest & (aridity < 1.0)
    desert = dry & (aridity < 0.5)
    hot = t_ann >= 18.0
    out[desert & hot] = K["BWh"]
    out[desert & ~hot] = K["BWk"]
    out[dry & ~desert & hot] = K["BSh"]
    out[dry & ~desert & ~hot] = K["BSk"]
    humid = rest & ~dry
    tropical = humid & (t_cold >= 18.0)
    out[tropical & (p_min >= 60.0)] = K["Af"]
    monsoon = tropical & (p_min < 60.0) & (p_ann >= 25.0 * (100.0 - p_min))
    out[monsoon] = K["Am"]
    savanna = tropical & (p_min < 60.0) & ~monsoon
    out[savanna & (ps_min < 60.0) & (ps_min <= pw_min)] = K["As"]
    out[savanna & ~((ps_min < 60.0) & (ps_min <= pw_min))] = K["Aw"]
    temperate = humid & ~tropical & (t_cold > 0.0)
    continental = humid & ~tropical & ~temperate
    summer_dry = (ps_min < pw_min) & (pw_max > 3.0 * ps_min) & (ps_min < 40.0)
    winter_dry = (pw_min < ps_min) & (ps_max > 10.0 * pw_min)
    moisture_letter = np.where(summer_dry, "s", np.where(winter_dry, "w", "f"))
    months_10 = (t >= 10.0).sum(axis=0)
    thermal = np.where(t_hot >= 22.0, "a", np.where(months_10 >= 4, "b", "c"))
    thermal = np.where(continental & (thermal == "c") & (t_cold <= -38.0), "d", thermal)
    for prefix, mask in (("C", temperate), ("D", continental)):
        for m in "swf":
            for letter in "abcd":
                code = prefix + m + letter
                if code in K:
                    out[mask & (moisture_letter == m) & (thermal == letter)] = K[code]
    return out, aridity


def classify(cfg, temp_c, monthly_c, rain_mm, koppen_class, elevation, land, lake, inside):
    """Biomes in the generated table's classes from the Köppen class and the
    months, at the author's biome lines (Advanced, Rules of the world);
    -1 in the void."""
    from .biomes import BIOME_INDEX as B, biome_lines
    from .koppen import KOPPEN_CLASSES
    lines = biome_lines(cfg)
    codes = np.array([row[0] for row in KOPPEN_CLASSES] + [""])
    code = codes[np.where(koppen_class >= 0, koppen_class, len(KOPPEN_CLASSES))]
    group = np.array([value[:1] for value in code.ravel()]).reshape(code.shape)
    warm = monthly_c.max(axis=0)
    cold = monthly_c.min(axis=0)
    out = np.full(temp_c.shape, B["ocean"], dtype=np.int16)
    shelf = elevation > -float(getattr(cfg, "shelf_sea_depth_m", -ABYSS_M))
    out[shelf] = B["shelf"]
    reef = shelf & (elevation > -float(getattr(cfg, "reef_max_depth_m", 70.0))) & (
        temp_c > float(getattr(cfg, "reef_min_temp_c", 21.0)))
    out[reef] = B["reef"]
    biome = np.full(temp_c.shape, B["temperate_forest"], dtype=np.int16)
    wet = rain_mm > float(getattr(cfg, "temperate_rain_mm", 1700.0))
    biome[(group == "C") & wet & (temp_c < 16.0)] = B["temperate_rain"]
    biome[np.char.startswith(code, "Cs") & (warm > lines["mediterranean"])] = B["mediterranean"]
    boreal = cold < lines["boreal"]
    biome[(group == "D") & boreal] = B["taiga"]
    biome[code == "Af"] = B["tropical_rain"]
    biome[code == "Am"] = B["monsoon_forest"]
    savanna = (code == "Aw") | (code == "As")
    biome[savanna] = np.where(rain_mm[savanna] > 1500.0, B["monsoon_forest"], B["savanna"])
    biome[code == "BWh"] = B["hot_desert"]
    biome[code == "BWk"] = B["cold_desert"]
    biome[code == "BSh"] = B["semi_arid"]
    biome[code == "BSk"] = np.where(cold[code == "BSk"] < lines["boreal"], B["cold_steppe"],
                                    B["temperate_grass"])
    biome[code == "ET"] = np.where(rain_mm[code == "ET"] < 150.0, B["polar_desert"], B["tundra"])
    # Cold for its height, not for where it lies: a mountain's tundra is alpine.
    biome[(code == "ET") & (elevation > 1500.0)] = B["alpine"]
    biome[code == "EF"] = B["ice_cap"]
    biome[warm < lines["ice"]] = B["ice_cap"]
    coast = land & ~(np.roll(land, 1, 0) & np.roll(land, -1, 0) & np.roll(land, 1, 1)
                     & np.roll(land, -1, 1))
    biome[coast & (elevation < 12.0) & (cold > 16.0) & (rain_mm > 900.0)] = B["mangrove"]
    out = np.where(land, biome, out)
    out[lake] = B["lake"]
    out[~inside] = -1
    return out


def inherit_land_biomes(grid, cfg, biome, source, land, lake):
    """Apply the globe's valid land classes after the ring has found its lakes."""
    from .biomes import BIOME_INDEX
    from .ringworld import rim_height, wall_profile
    floor = grid.inside & land & ~lake
    if rim_height(cfg) > 0:
        floor &= wall_profile(grid, cfg.ring_air_holder) == 0
    take = floor & (source >= BIOME_INDEX["salt_pan"]) & (source < len(BIOME_INDEX))
    biome[take] = source[take]


def snow_share(monthly_c, monthly_mm):
    """The share of the year's precipitation that falls as snow."""
    cold, warm = SNOW_C
    snowy = np.clip((warm - monthly_c) / (warm - cold), 0.0, 1.0)
    total = monthly_mm.sum(axis=0)
    return (snowy * monthly_mm).sum(axis=0) / np.maximum(total, 1e-9)


# ---------------------------------------------------------------------------
# The whole climate
# ---------------------------------------------------------------------------

def _torus_spin(grid, cfg):
    """A doughnut's Coriolis parameter and its northward gradient on the
    climate grid, row by row (s^-1, m^-1 s^-1); None on any other sheet."""
    if getattr(grid, "torus", None) is None:
        return None
    from .torus_world import coriolis_rows
    return coriolis_rows(grid, cfg)


def _vacuum_strip(cfg, sun, land, space, monthly):
    """The months' temperature with the strip's ground airless, °C: its
    regolith and its sea's ice under the same sun, radiating straight to
    space (world/ringworld.py ``vacuum_months``)."""
    from .ringworld import vacuum_months
    hours = float(getattr(cfg, "day_length_hours", 24.0) or 24.0)
    out = np.array(monthly, dtype=float, copy=True)
    for ground, cells in (("regolith", space & land), ("ice", space & ~land)):
        if cells.any():
            out[:, cells] = vacuum_months(sun.monthly[:, cells], sun.daylight[:, cells],
                                          hours, ground)[0]
    return out


def _belt_air(grid, air):
    """The months' mean air over the world, °C."""
    return np.asarray(air).reshape(MONTHS, -1)[:, grid.inside.reshape(-1)].mean(axis=1)


def simulate(grid, cfg, sun, elevation, land, timings=None, *, globe_biomes=None,
             authored_ground=False) -> FlatClimate:
    """The flat world's climate, water and biomes."""
    import time
    from . import flat_currents, flat_hydrology, held_lakes

    clock = time.time()

    def lap(name):
        nonlocal clock
        if timings is not None:
            now = time.time()
            timings[name] = round(now - clock, 3)
            clock = now

    inside = grid.inside
    land = np.asarray(land, dtype=bool) & inside
    # The hollows the rivers would have filled are plains before the
    # climate reads the ground (world/flat_hydrology.py).
    held = held_lakes.for_build(cfg, grid)
    hollows = flat_hydrology.settle_hollows(grid, np.asarray(elevation, dtype=float), land,
                                            preserve_ground=authored_ground, held=held)
    elevation = hollows.filled_ground
    # A field set in from the belt's edges leaves its outer strips exposed to
    # space (world/ringworld.py ``airless``). The field is the air's wall:
    # the energy, winds, currents and moisture are solved over the air alone,
    # as a disc's are over its own ground, and the strips get the vacuum's.
    from .ringworld import airless
    space = airless(grid, cfg)
    air_grid = grid
    if space.any():
        import copy
        air_grid = copy.copy(grid)
        air_grid.inside = inside & ~space
    air_inside = air_grid.inside
    cg = climate_grid(air_grid)
    eg = climate_grid(air_grid, ENERGY_CELLS)
    coarse = cg.grid
    shape_c = (MONTHS, coarse.h, coarse.w)
    shape_e = (MONTHS, eg.grid.h, eg.grid.w)
    land_share = cg.down(land.astype(float), weight=air_inside)
    ground_c = cg.down(np.where(land, np.maximum(elevation, 0.0), 0.0), weight=air_inside)
    f0, beta, f_c = coriolis(coarse, cfg)
    energy_land = eg.down(land.astype(float), weight=air_inside)
    sun_e = eg.down(sun.monthly, weight=air_inside)

    def air_on_climate_grid(balance):
        return cg.down(eg.up(balance.air.reshape(shape_e)))

    # The energy balance without the currents, the winds and currents it
    # makes, then the balance again with the heat those currents carry.
    balance = energy_balance(eg, cfg, sun_e, energy_land)
    first_air = air_on_climate_grid(balance)
    _p, u_c, v_c = pressure_winds(coarse, first_air, f_c, ground_c)
    if grid.edge == "ring":
        u_c, v_c = _held(coarse, u_c, v_c + rim_winds(coarse, cfg, _belt_air(coarse, first_air)))
    spin = _torus_spin(coarse, cfg)
    currents = flat_currents.solve(cg, 1.0 - land_share, u_c, v_c, f0, beta, spin=spin)
    carried = eg.down(cg.up(currents.psi))
    balance = energy_balance(eg, cfg, sun_e, energy_land, currents=carried)
    air = air_on_climate_grid(balance)
    pressure_c, u_c, v_c = pressure_winds(coarse, air, f_c, ground_c)
    belt_c = _belt_air(coarse, air)
    if grid.edge == "ring":
        u_c, v_c = _held(coarse, u_c, v_c + rim_winds(coarse, cfg, belt_c))
    currents = flat_currents.solve(cg, 1.0 - land_share, u_c, v_c, f0, beta, spin=spin)
    lap("energy_winds_currents")

    land_t = eg.up(balance.land.reshape(shape_e))
    sea_t = eg.up(balance.sea.reshape(shape_e))
    from . import author_seasons
    if author_seasons.changed(cfg):
        # The author's own seasons: the air, the ground and the sea are held
        # alike, before the ice, the rain and the snow read them.
        land_t, sea_t, air = (author_seasons.held_months(t, cfg) for t in (land_t, sea_t, air))
    sea_ice_c = cg.down((sea_t < SEA_FREEZE_C).astype(float))
    moist = moisture(cg, air, u_c, v_c, land_share, ground_c, sea_ice_c,
                     wetness=planet_wetness(cfg))
    lap("moisture")

    # Back on the sheet's own cells.
    ground = np.where(land, np.maximum(elevation, 0.0), 0.0)
    if grid.edge == "ring":
        # A rim wall's top stands above the tropopause, where the air stops cooling.
        ground = np.minimum(ground, TROPOPAUSE_M)
    height = ground / 1000.0 * LAPSE_C_PER_KM
    monthly = np.where(land[None], land_t, sea_t) - height[None]
    if space.any():
        monthly = _vacuum_strip(cfg, sun, land, space, monthly)
    annual = monthly.mean(axis=0)
    u = cg.up(u_c)
    v = cg.up(v_c)
    u, v = blocked(grid, u, v, elevation)
    breeze = sea_breeze(grid, land, sun.monthly)
    if grid.edge == "ring":
        v = v + rim_winds(grid, cfg, belt_c)
    u, v = _held(grid, u + breeze[0], v + breeze[1])
    pressure = cg.up(pressure_c)
    month_s = year_seconds(cfg) / MONTHS
    rain_monthly = fine_rain(cg, moist, u, v, breeze, elevation) * month_s
    rain_monthly = np.where(inside[None], rain_monthly, 0.0)
    if space.any():
        u, v = np.where(space[None], 0.0, u), np.where(space[None], 0.0, v)
        pressure = np.where(space[None], 0.0, pressure)
        rain_monthly = np.where(space[None], 0.0, rain_monthly)
    rain = rain_monthly.sum(axis=0)
    sea = inside & ~land
    current_e = np.where(sea, cg.up(currents.u), 0.0)
    current_n = np.where(sea, cg.up(currents.v), 0.0)
    sea_ice_months = np.where(sea, (sea_t < SEA_FREEZE_C).sum(axis=0), 0).astype(np.int8)
    if space.any():
        current_e = np.where(space, 0.0, current_e)
        current_n = np.where(space, 0.0, current_n)
        sea_ice_months = np.where(sea & space, MONTHS, sea_ice_months).astype(np.int8)
    growing = np.where(land, (monthly >= GROWING_C).sum(axis=0), 0).astype(np.int8)
    snow = np.where(land, snow_share(monthly, rain_monthly), 0.0)
    koppen_class, aridity = koppen(monthly, rain_monthly, land, cfg)
    lap("sheet")

    # The months' water: snow, runoff, baseflow, lakes and rivers.
    pet_month = PET_MM_PER_C * np.maximum(monthly, 0.0) / MONTHS
    # Rivers end where the air does: the strip is no water's way to the sea.
    flow = flat_hydrology.water(grid, cfg, elevation, land & ~space if space.any() else land,
                                hollows.kept, monthly, rain_monthly, pet_month, month_s,
                                fill_depth=hollows.fill_depth, held=held,
                                fresh=held_lakes.fresh_for_build(cfg, grid) if held is not None else None)
    flow.measures["hollows"] = hollows.measures
    lake = flow.lake
    biome = classify(cfg, annual, monthly, rain, koppen_class, elevation, land, lake, inside)
    if globe_biomes is not None:
        inherit_land_biomes(grid, cfg, biome, globe_biomes, land, lake)
    if space.any():
        # Bare regolith: nothing grows without air. (The biome table is append-
        # only with the author's slots last, so the class is the barest one;
        # the readouts name it as exposed to space from the same mask.)
        from .biomes import BIOME_INDEX
        biome[space & land] = BIOME_INDEX["polar_desert"]
    lap("water_biomes")
    clim = FlatClimate(
        temperature_c=annual, monthly_c=monthly, wind_e=u.mean(axis=0), wind_n=v.mean(axis=0),
        pressure_hpa=pressure.mean(axis=0), precipitation_mm=rain,
        discharge_m3s=flow.discharge_mean_m3s, river=flow.river, lake=lake,
        downstream=flow.downstream, biome=biome,
        wind_monthly_e=u, wind_monthly_n=v, pressure_monthly_hpa=pressure,
        rain_monthly_mm=rain_monthly, snow_share=snow, growing_months=growing,
        sea_ice_months=sea_ice_months, current_e=current_e, current_n=current_n,
        koppen=koppen_class, aridity=aridity, ground_m=elevation, water=flow)
    # The strips beyond a ring's field, for the maps that draw them.
    clim.airless = space if space.any() else None
    clim.measures = measures(grid, cfg, clim, elevation, land, sun, currents, cg, eg,
                             balance, moist, f0, beta)
    return clim


def rain_shadow(grid, wind_e, wind_n, elevation, land, rain):
    """Rain on the windward slopes of high ground over rain on its lee:
    land above 500 m whose ground rises (or falls) into the year's mean wind
    by at least 2 m per km."""
    ground = grid.smooth(np.maximum(elevation, 0.0), 1)
    de, dn = grid.gradient(ground)
    speed = np.maximum(np.hypot(wind_e, wind_n), 1e-9)
    into = (wind_e * de + wind_n * dn) / speed            # m per km along the wind
    high = land & (elevation > 500.0)
    windward = high & (into > 2.0)
    lee = high & (into < -2.0)
    if windward.sum() < 10 or lee.sum() < 10:
        return None
    return {"windward_mm": round(float(rain[windward].mean()), 1),
            "lee_mm": round(float(rain[lee].mean()), 1),
            "ratio": round(float(rain[windward].mean() / max(rain[lee].mean(), 1e-9)), 3),
            "cells": [int(windward.sum()), int(lee.sum())]}


def measures(grid, cfg, clim, elevation, land, sun, currents, cg, eg, balance, moist,
             f0, beta) -> Dict[str, Any]:
    """What the flat climate made, measured: kept in flat_world.json and
    read by the evidence write-up."""
    from . import flat_currents
    from .koppen import KOPPEN_CLASSES
    inside = grid.inside
    sea = inside & ~land

    def stat(values, digits=1):
        values = np.asarray(values, dtype=float)
        if not values.size:
            return None
        return {"min": round(float(values.min()), digits),
                "p10": round(float(np.percentile(values, 10)), digits),
                "mean": round(float(values.mean()), digits),
                "p90": round(float(np.percentile(values, 90)), digits),
                "max": round(float(values.max()), digits)}

    swing = clim.monthly_c.max(axis=0) - clim.monthly_c.min(axis=0)
    rain = clim.precipitation_mm
    groups = {}
    count = max(int(land.sum()), 1)
    for letter in "ABCDE":
        codes = [index for index, row in enumerate(KOPPEN_CLASSES) if row[0].startswith(letter)]
        groups[letter] = round(float(np.isin(clim.koppen[land], codes).sum()) / count, 4)
    speed = np.hypot(clim.current_e, clim.current_n)[sea]
    wind = np.hypot(clim.wind_e, clim.wind_n)[inside]
    hours = float(getattr(cfg, "day_length_hours", 24.0) or 24.0)
    day = sun.daylight[:, inside] * hours
    return {
        "climate_grid": {"width": cg.grid.w, "height": cg.grid.h, "block": cg.k,
                         "cell_km": round(cg.grid.cell_km, 2)},
        "energy_grid": {"width": eg.grid.w, "height": eg.grid.h, "block": eg.k,
                        "cell_km": round(eg.grid.cell_km, 2)},
        "spin": {"f0_per_s": f0, "beta_per_m_s": beta,
                 "stommel_width_km": None if not math.isfinite(currents.boundary_km)
                 else round(currents.boundary_km, 1)},
        "solver": {"energy_residual": balance.residual, "energy_iterations": balance.iterations,
                   "moisture_residual": moist.residual, "gyre_residual": currents.residual},
        "temperature_land_c": stat(clim.temperature_c[land]),
        "temperature_sea_c": stat(clim.temperature_c[sea]),
        "seasonal_range_land_c": stat(swing[land]),
        "seasonal_range_sea_c": stat(swing[sea]),
        "rain_land_mm": stat(rain[land], 0),
        "rain_sea_mm": stat(rain[sea], 0),
        "dry_land_share": round(float((rain[land] < 250.0).mean()) if land.any() else 0.0, 4),
        "wet_land_share": round(float((rain[land] > 2000.0).mean()) if land.any() else 0.0, 4),
        "koppen_groups": groups,
        "rain_shadow": rain_shadow(grid, clim.wind_e, clim.wind_n, elevation, land, rain),
        "wind_ms": stat(wind, 2),
        "current_ms": stat(speed, 3) if speed.size else None,
        "boundary_currents": flat_currents.boundary_speeds(currents, cg.grid),
        "islands": {"count": currents.islands,
                    "largest_transport_sv": round(max((abs(v) for v in currents.island_psi),
                                                      default=0.0) / 1.0e6, 2)},
        "sea_ice_share": round(float((clim.sea_ice_months[sea] > 0).mean()) if sea.any() else 0.0, 4),
        "growing_months_land": stat(clim.growing_months[land]) if land.any() else None,
        "snow_share_land": round(float(clim.snow_share[land].mean()) if land.any() else 0.0, 4),
        "day_length_h": {"min": round(float(day.min()), 2), "max": round(float(day.max()), 2)},
        "moisture_budget": moist.budget,
        "water": clim.water.measures if clim.water is not None else None,
    }
