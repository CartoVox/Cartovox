"""A flat world's first climate, water and biomes (docs/design/flat-worlds.md, P1).

The globe's climate (world/climate.py) is written in latitude bands and the
Coriolis force; a flat world has neither. This is P1's deliberately simple
climate on the plane, read from the sun's insolation field alone:

* **Temperature**: the radiative balance of the sunlight
  (:data:`ALBEDO`, :data:`EMISSIVITY`), part of it carried
  away by heat transport (a smoothing over :data:`HEAT_REACH_KM`, more over
  the sea), the months' swing damped over the sea, cooled by
  :data:`LAPSE_C_PER_KM` with height.
* **Winds**: warm ground holds low pressure and cold ground high; the wind
  blows down the pressure gradient, turned by the author's rotation
  (``flat_wind_turn_deg``; 0 is a world that does not spin).
* **Rain**: vapour is evaporated from the sea by its warmth, carried along
  the wind step by step, and rained out steadily, faster where the wind
  climbs a slope and where cold air cannot hold it. Part of the rain on land
  is evaporated again and carried on. The total is scaled so the world's
  rain equals its evaporation.
* **Rivers and lakes**: the ground is filled from the sea inward (a
  priority flood), each cell drains to the cell it was reached from, and
  runoff (rain less what the warmth takes back) is gathered downstream.
  Filled hollows on land are lakes.
* **Biomes**: from the year's mean, warmest and coldest months, the rain
  and the dryness, in the generated biome table's own classes.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

ALBEDO = 0.30
#: The effective emissivity: 342 W/m2 is 18 °C before the loss of warmth
#: to the uneven sunlight (a world's mean of its temperatures sits below
#: the temperature of its mean sunlight), about 15 °C after.
EMISSIVITY = 0.585
STEFAN_BOLTZMANN = 5.670e-8
HEAT_REACH_KM = 1200.0
#: The share of the radiative temperature a cell keeps against heat transport,
#: on land and at sea.
KEEP_LAND, KEEP_SEA = 0.4, 0.25
#: The share of a month's radiative swing the ground and the sea feel.
SWING_LAND, SWING_SEA = 0.75, 0.3
LAPSE_C_PER_KM = 6.5
#: The world's mean wind, m/s, and the fastest.
MEAN_WIND_MS = 6.0
MAX_WIND_MS = 16.0
#: Evaporation from a 20 °C sea, mm a year.
SEA_EVAPORATION_MM = 1500.0
#: The share of the land's rain evaporated again and carried on, and how
#: many times it is.
RECYCLED_SHARE = 0.45
RECYCLE_ROUNDS = 2
#: Moisture steps, how far each carries the air at the fastest wind
#: (cells), and the share rained out each step: steadily, more where the
#: wind climbs a slope, more where the air is cold.
RAIN_STEPS = 140
STEP_CELLS = 3.0
BASE_RAIN = 0.03
OROGRAPHIC_RAIN = 0.16
COLD_RAIN = 0.03
#: The last steps, averaged, are the steady year's rain.
SETTLED_STEPS = 12
#: Water the warmth takes back, mm a year per °C (Holdridge's 58.93).
PET_MM_PER_C = 58.93
SECONDS_PER_YEAR = 365.25 * 86400.0
#: A cell carries a river when this much water passes it, m3/s.
RIVER_M3S = 30.0
#: A filled hollow this deep or deeper holds a lake, m, if what flows
#: into it outweighs what its surface loses to the air.
LAKE_DEPTH_M = 3.0
ABYSS_M = -200.0


@dataclass
class FlatClimate:
    temperature_c: np.ndarray       # the year's mean
    monthly_c: np.ndarray           # (12, h, w)
    wind_e: np.ndarray              # m/s
    wind_n: np.ndarray
    pressure_hpa: np.ndarray        # anomaly about the world's mean
    precipitation_mm: np.ndarray
    discharge_m3s: np.ndarray
    river: np.ndarray
    lake: np.ndarray
    downstream: np.ndarray          # flat index of the cell each drains to, -1 at an outlet
    biome: np.ndarray               # generated biome table index, -1 in the void


def radiative_c(insolation):
    kelvin = (np.maximum(insolation, 0.0) * (1.0 - ALBEDO)
              / (EMISSIVITY * STEFAN_BOLTZMANN)) ** 0.25
    return kelvin - 273.15


def saturation(t_c):
    """Saturation vapour pressure, hPa (Magnus)."""
    t = np.asarray(t_c, dtype=float)
    return 6.112 * np.exp(17.67 * t / (t + 243.5))


def temperature(grid, cfg, sun, elevation, land):
    """The year's mean and each month's temperature, °C."""
    greenhouse = float(getattr(cfg, "atmospheric_greenhouse_c", 0.0))
    annual_rad = radiative_c(sun.annual) + greenhouse
    carried = grid.smooth_km(annual_rad, HEAT_REACH_KM)
    keep = np.where(land, KEEP_LAND, KEEP_SEA)
    annual = keep * annual_rad + (1.0 - keep) * carried
    # How far from the sea a place is decides how much of the swing it feels.
    inland = grid.smooth_km(land.astype(float), 400.0)
    swing = SWING_SEA + (SWING_LAND - SWING_SEA) * np.clip(inland, 0.0, 1.0)
    height = np.maximum(elevation, 0.0) / 1000.0 * LAPSE_C_PER_KM
    monthly = np.empty(sun.monthly.shape)
    for month in range(sun.monthly.shape[0]):
        anomaly = radiative_c(sun.monthly[month]) + greenhouse - annual_rad
        monthly[month] = annual + swing * anomaly - height
    return annual - height, monthly


def winds(grid, cfg, sea_level_c):
    """Surface winds down the thermal pressure gradient, turned by the
    author's rotation; and the pressure, hPa about the world's mean."""
    inside = grid.inside
    warmth = grid.smooth_km(sea_level_c, 600.0)
    pressure = -0.9 * (warmth - float(warmth[inside].mean()))
    de, dn = grid.gradient(pressure)
    u, v = -de, -dn
    turn = math.radians(float(getattr(cfg, "flat_wind_turn_deg", 0.0)))
    if turn:
        # Clockwise by the turn: east toward south for a positive one.
        u, v = (u * math.cos(turn) + v * math.sin(turn),
                -u * math.sin(turn) + v * math.cos(turn))
    speed = np.hypot(u, v)
    mean = float(speed[inside].mean())
    scale = MEAN_WIND_MS / mean if mean > 0.0 else 0.0
    u, v = u * scale, v * scale
    speed = np.hypot(u, v)
    over = speed > MAX_WIND_MS
    if over.any():
        u = np.where(over, u * MAX_WIND_MS / np.maximum(speed, 1e-9), u)
        v = np.where(over, v * MAX_WIND_MS / np.maximum(speed, 1e-9), v)
    if grid.edge == "walled":
        # No air crosses the wall.
        u[:, 0] = np.maximum(u[:, 0], 0.0)
        u[:, -1] = np.minimum(u[:, -1], 0.0)
        v[0] = np.minimum(v[0], 0.0)
        v[-1] = np.maximum(v[-1], 0.0)
    return u, v, pressure


def _sampler(grid, u, v):
    """Back-traced bilinear reading of a field one moisture step upwind."""
    h, w = grid.h, grid.w
    peak = max(float(np.hypot(u, v).max()), 1e-9)
    step = STEP_CELLS / peak
    rows = np.arange(h)[:, None] + v * step     # north is up the rows
    cols = np.arange(w)[None, :] - u * step
    if grid.wraps:
        rows = np.mod(rows, h)
        cols = np.mod(cols, w)
    else:
        rows = np.clip(rows, 0.0, h - 1.0)
        cols = np.clip(cols, 0.0, w - 1.0)
    r0 = np.floor(rows).astype(np.int64)
    c0 = np.floor(cols).astype(np.int64)
    fr = rows - r0
    fc = cols - c0
    r1 = (r0 + 1) % h if grid.wraps else np.minimum(r0 + 1, h - 1)
    c1 = (c0 + 1) % w if grid.wraps else np.minimum(c0 + 1, w - 1)

    def sample(field):
        top = field[r0, c0] * (1 - fc) + field[r0, c1] * fc
        bottom = field[r1, c0] * (1 - fc) + field[r1, c1] * fc
        return top * (1 - fr) + bottom * fr

    return sample


def _carry(grid, source, rain_share, sample):
    """Steady transport: each step the air arrives from upwind, takes on
    the source (mm a year) and rains out its share. Once the air has
    settled, what falls in a step is the year's rain: over open sea it is
    the sea's own evaporation."""
    q = np.zeros(source.shape)
    rain = np.zeros(source.shape)
    for step in range(RAIN_STEPS):
        arriving = sample(q) + source
        fall = arriving * rain_share
        if step >= RAIN_STEPS - SETTLED_STEPS:
            rain += fall
        q = arriving - fall
    return rain / SETTLED_STEPS


def precipitation(grid, temp_c, elevation, land, u, v):
    """The year's rain, mm."""
    inside = grid.inside
    sea = inside & ~land
    sea_temp = np.clip(temp_c, -2.0, 32.0)
    evaporation = np.where(sea, SEA_EVAPORATION_MM * saturation(sea_temp) / saturation(20.0), 0.0)
    de, dn = grid.gradient(np.maximum(elevation, 0.0))
    climb = np.maximum(u * de + v * dn, 0.0)      # m/km x m/s
    climb = climb / max(float(np.percentile(climb[land], 95)) if land.any() else 1.0, 1e-9)
    cold = np.clip((5.0 - temp_c) / 25.0, 0.0, 1.0)
    share = np.clip(BASE_RAIN + OROGRAPHIC_RAIN * np.clip(climb, 0.0, 1.5)
                    + COLD_RAIN * cold, 0.0, 0.9)
    share = np.where(inside, share, 1.0)           # the void takes what reaches it
    sample = _sampler(grid, u, v)
    from_sea = _carry(grid, evaporation, share, sample)
    rain = from_sea
    for _ in range(RECYCLE_ROUNDS):
        recycled = np.where(land, RECYCLED_SHARE * rain, 0.0)
        rain = from_sea + _carry(grid, recycled, share, sample)
    return np.where(inside, rain, 0.0)


def _neighbour_table(grid):
    """Each cell's eight neighbours' flat indices, -1 off a sheet that
    does not wrap."""
    h, w = grid.h, grid.w
    n = h * w
    rows, cols = np.divmod(np.arange(n), w)
    table = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        r, c = rows + dr, cols + dc
        if grid.wraps:
            table.append((r % h) * w + (c % w))
        else:
            ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
            table.append(np.where(ok, np.clip(r, 0, h - 1) * w + np.clip(c, 0, w - 1), -1))
    return np.stack(table, axis=1)


def drainage(grid, elevation, land, runoff_mm):
    """Priority-flood drainage from the sea inward: each land cell drains
    to the cell it was reached from. Returns the downstream index, the
    discharge (m3/s) and the filled depth (m)."""
    h, w = grid.h, grid.w
    table = _neighbour_table(grid)
    land_flat = land.reshape(-1)
    z = elevation.reshape(-1).astype(float)
    filled = z.copy()
    downstream = np.full(h * w, -1, dtype=np.int64)
    # Every land cell beside open water starts the flood, draining into it.
    water = np.append(~land_flat, False)          # index -1 reads as no water
    beside = water[table]
    starts = np.flatnonzero(land_flat & beside.any(axis=1))
    first_water = table[starts, np.argmax(beside[starts], axis=1)]
    heap = [(float(z[c]), int(c), int(o)) for c, o in zip(starts, first_water)]
    heapq.heapify(heap)
    neighbours = table.tolist()
    heights = z.tolist()
    seen = (~land_flat).tolist()
    order = []

    def flood(heap):
        while heap:
            level, cell, came_from = heapq.heappop(heap)
            if seen[cell]:
                continue
            seen[cell] = True
            filled[cell] = level
            downstream[cell] = came_from
            order.append(cell)
            for other in neighbours[cell]:
                if other >= 0 and not seen[other]:
                    lift = heights[other] if heights[other] > level else level + 1e-3
                    heapq.heappush(heap, (lift, other, cell))

    flood(heap)
    # Land a wall shuts off from the sea drains to its own lowest cell.
    stranded = np.flatnonzero(land_flat & ~np.asarray(seen))
    for cell in stranded[np.argsort(z[stranded])].tolist():
        if not seen[cell]:
            flood([(heights[cell], cell, -1)])
    area_m2 = grid.cell_km ** 2 * 1.0e6
    flow = np.maximum(runoff_mm.reshape(-1), 0.0) / 1000.0 * area_m2 / SECONDS_PER_YEAR
    flow = np.where(land_flat, flow, 0.0)
    for cell in reversed(order):
        target = downstream[cell]
        if target >= 0 and land_flat[target]:
            flow[target] += flow[cell]
    depth = np.where(land_flat, filled - z, 0.0)
    return downstream.reshape(h, w), flow.reshape(h, w), depth.reshape(h, w)


def standing_water(grid, hollow, discharge, loss_mm):
    """The filled hollows that hold a lake: each hollow (eight-connected)
    is kept where the most water flowing through it, its outlet's, is more
    than its surface would lose to the air in a year."""
    table = _neighbour_table(grid).tolist()
    flat = hollow.reshape(-1)
    seen = np.zeros(flat.size, dtype=bool)
    keep = np.zeros(flat.size, dtype=bool)
    q = discharge.reshape(-1)
    loss = loss_mm.reshape(-1) / 1000.0 * grid.cell_km ** 2 * 1.0e6 / SECONDS_PER_YEAR
    for start in np.flatnonzero(flat).tolist():
        if seen[start]:
            continue
        seen[start] = True
        cells, todo = [start], [start]
        while todo:
            here = todo.pop()
            for other in table[here]:
                if other >= 0 and flat[other] and not seen[other]:
                    seen[other] = True
                    cells.append(other)
                    todo.append(other)
        if float(q[cells].max()) > float(loss[cells].sum()):
            keep[cells] = True
    return keep.reshape(hollow.shape)


def classify(temp_c, monthly_c, rain_mm, elevation, land, lake, inside):
    """Biomes in the generated table's classes, -1 in the void."""
    from .biomes import BIOME_INDEX as B
    warm = monthly_c.max(axis=0)
    cold = monthly_c.min(axis=0)
    pet = PET_MM_PER_C * np.maximum(temp_c, 0.0) + 1.0
    dryness = rain_mm / pet
    out = np.full(temp_c.shape, B["ocean"], dtype=np.int16)
    out[elevation > ABYSS_M] = B["shelf"]
    tropical = cold >= 18.0
    land_biome = np.full(temp_c.shape, B["temperate_forest"], dtype=np.int16)
    land_biome[(rain_mm > 1800.0) & (temp_c < 16.0)] = B["temperate_rain"]
    land_biome[rain_mm < 750.0] = B["temperate_grass"]
    land_biome[cold < -8.0] = B["taiga"]
    land_biome[tropical & (rain_mm > 2000.0)] = B["tropical_rain"]
    land_biome[tropical & (rain_mm <= 2000.0) & (rain_mm > 1200.0)] = B["monsoon_forest"]
    land_biome[tropical & (rain_mm <= 1200.0)] = B["savanna"]
    hot = temp_c >= 12.0
    land_biome[(dryness < 0.5) & hot] = B["semi_arid"]
    land_biome[(dryness < 0.5) & ~hot] = B["cold_steppe"]
    land_biome[(dryness < 0.25) & hot] = B["hot_desert"]
    land_biome[(dryness < 0.25) & ~hot] = B["cold_desert"]
    land_biome[warm < 10.0] = B["tundra"]
    land_biome[(warm < 10.0) & (rain_mm < 200.0)] = B["polar_desert"]
    land_biome[(elevation > 2800.0) & (warm < 14.0) & (warm >= 0.0)] = B["alpine"]
    land_biome[warm < 0.0] = B["ice_cap"]
    out = np.where(land, land_biome, out)
    out[lake] = B["lake"]
    out[~inside] = -1
    return out


def simulate(grid, cfg, sun, elevation, land) -> FlatClimate:
    """The flat world's climate, water and biomes."""
    annual, monthly = temperature(grid, cfg, sun, elevation, land)
    sea_level_c = annual + np.maximum(elevation, 0.0) / 1000.0 * LAPSE_C_PER_KM
    u, v, pressure = winds(grid, cfg, sea_level_c)
    rain = precipitation(grid, annual, elevation, land, u, v)
    runoff = np.maximum(rain - PET_MM_PER_C * np.maximum(annual, 0.0), 0.05 * rain)
    downstream, discharge, depth = drainage(grid, elevation, land, runoff)
    loss = np.maximum(PET_MM_PER_C * np.maximum(annual, 0.0) - rain, 0.0)
    lake = standing_water(grid, depth >= LAKE_DEPTH_M, discharge, loss)
    river = land & ~lake & (discharge >= RIVER_M3S)
    biome = classify(annual, monthly, rain, elevation, land, lake, grid.inside)
    return FlatClimate(temperature_c=annual, monthly_c=monthly, wind_e=u, wind_n=v,
                       pressure_hpa=pressure, precipitation_mm=rain,
                       discharge_m3s=discharge, river=river, lake=lake,
                       downstream=downstream, biome=biome)
