"""Eruptions of every size for the Cataclysm Lab (world/cataclysm.py).

A lava fountain of a hundredth of a cubic kilometre and a supervolcano of
thousands are one model at different sizes. Read from a saved world;
nothing here writes beside it.

* **Magma and style.** A volcano the world placed (world/geosites.py) says
  its magma by its kind and setting: shields, fissures and cinder cones are
  basalt, arc stratovolcanoes andesite, calderas rhyolite. A vent the
  author chose elsewhere reads the plate boundary under it. Basalt pours
  out (effusive); andesite and rhyolite blow apart (explosive) except the
  smallest andesite eruptions, which ooze a dome. The author may say
  otherwise.
* **Size.** The Volcanic Explosivity Index of the bulk volume (Newhall and
  Self 1982). An explosive eruption's main phase lasts 9 h x V^0.25 (Mount
  St Helens 1980, 1 km^3, about nine hours), its column rises
  2.00 x Q^0.241 km for a dense-rock flux Q in m^3/s (Mastin et al. 2009),
  topped at 45 km, and its umbrella cloud spreads 140 km x V^0.3. An
  effusive eruption runs a day for every 0.001 km^3^0.3 and its fountains
  throw a few per cent of the volume up as scoria.
* **Ash** is a cloud of seeded particles released over the main phase,
  carried by the season's saved wind (stronger aloft, veering with passing
  weather), spread by eddy diffusion and settling at speeds from 5 m/s
  (lapilli) to 5 cm/s (fine ash), so the fall time is the column height
  over that speed. The deposit is counted twice: on a fine square about
  the vent that the panel animates, and on the world's solve grid for the
  winter and the harvest.
* **Flows that follow the ground** run on a second, finer square about
  the vent (see "Flows" below): lava down the steepest ground along many
  roughened paths, pyroclastic flows as far as an energy line falling
  from the collapsing column lets them, channelled by the valleys, and
  lahars down the river channels in the first rains after.
* **Fates.** A town under a metre of ash or reached by lava, a
  pyroclastic flow or a lahar is buried; under 10 cm of ash its roofs fall and its roads close
  (cut off; Blong 1984 for roofs, Wilson et al. 2012 for roads); under a
  centimetre its harvest and wells are spoiled; under half a millimetre it
  is safe.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np


MAGMAS = ("basalt", "andesite", "rhyolite")
STYLES = ("effusive", "explosive")
#: Volcano kinds that can be woken (world/geosite_specs.py KINDS).
WAKE_KINDS = ("stratovolcano", "caldera", "shield", "fissure", "cinder", "maar",
              "crater_lake", "seamount", "guyot")
#: Cells across the fine square about the vent.
LOCAL_CELLS = 128
#: Eruptions this large (km^3) or larger play in days; smaller ones in hours.
DAYS_FROM_KM3 = 100.0
#: The ends a played eruption may have, hours: the first past the fall-out.
ENDS_H = (12.0, 24.0, 48.0, 72.0, 120.0, 168.0, 240.0)
PARTICLES = 12000
#: Bulk tephra to dense rock.
DRE_SHARE = 0.4
#: Settling speeds, m/s: lapilli and the finest ash that falls in days.
SETTLE_FAST_MS = 5.0
SETTLE_SLOW_MS = 0.05
#: How far the wind veers with passing weather, degrees, and its period, hours.
VEER_DEG = 25.0
VEER_PERIOD_H = 96.0
#: Ash depths (m) that bury a town, close its roads and roofs, spoil its
#: harvest, and the least that counts at all.
BURIED_M = 1.0
CUT_OFF_M = 0.1
SPOILED_M = 0.01
DUSTED_M = 0.0005


def vei(volume_km3: float) -> int:
    """The Volcanic Explosivity Index of a bulk volume (Newhall and Self
    1982): VEI 5 is a cubic kilometre and each step ten times as much."""
    if volume_km3 <= 0:
        return 0
    return int(min(8, max(0, 5 + math.floor(math.log10(volume_km3) + 1e-9))))


# ---------------------------------------------------------------------------
# Magma and style
# ---------------------------------------------------------------------------

def magma_for_site(site: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The magma a placed volcano erupts, by its kind and setting."""
    if not site:
        return None
    kind = str(site.get("kind") or "")
    setting = str(site.get("setting") or "")
    if kind in ("caldera", "crater_lake") or setting == "continental_plume":
        return "rhyolite"
    if kind == "stratovolcano" or setting in ("island_arc", "continental_arc", "relict_arc"):
        return "andesite"
    if kind in ("shield", "fissure", "cinder", "maar", "seamount", "guyot") or setting in (
            "hotspot", "ridge", "rift", "flood_basalt"):
        return "basalt"
    return None


def magma_from_ground(boundary: Optional[np.ndarray], lat: float, lon: float,
                      volume_km3: float) -> str:
    """A vent with no volcano placed on it: an arc's magma over a sinking
    plate (within a few cells of the seam), basalt at a rift or ridge, and
    elsewhere basalt for a small eruption and rhyolite for a great one."""
    if boundary is not None:
        h, w = boundary.shape
        row = int(min(h - 1, max(0, (90.0 - lat) / 180.0 * h)))
        col = int(((lon + 180.0) / 360.0 * w) % w)
        reach = max(2, int(round(w / 240)))
        rows = slice(max(0, row - reach), min(h, row + reach + 1))
        cols = [(col + d) % w for d in range(-reach, reach + 1)]
        near = np.asarray(boundary)[rows][:, cols]
        if np.isin(near, (2, 3)).any():
            return "andesite"
        if np.isin(near, (4, 5)).any():
            return "basalt"
    return "rhyolite" if volume_km3 >= 10.0 else "basalt"


def style_for(magma: str, volume_km3: float) -> str:
    """Basalt pours; andesite and rhyolite explode (andesite smaller than
    0.01 km^3 oozes a dome and short flows instead)."""
    if magma == "basalt":
        return "effusive"
    if magma == "andesite" and volume_km3 < 0.01:
        return "effusive"
    return "explosive"


def plan(volume_km3: float, style: str) -> Dict[str, float]:
    """The eruption's clock, column and shares of its volume."""
    if style == "explosive":
        duration_h = float(np.clip(9.0 * volume_km3 ** 0.25, 1.0, 48.0))
        flux = volume_km3 * DRE_SHARE * 1e9 / (duration_h * 3600.0)
        plume_km = float(min(45.0, 2.0 * flux ** 0.241))
        umbrella_km = 140.0 * volume_km3 ** 0.3
        near_share = 0.5 if volume_km3 >= DAYS_FROM_KM3 else 0.25 if volume_km3 >= 1.0 else 0.1
        diffusivity = float(np.clip(3e4 * volume_km3 ** 0.25, 3e3, 1e5))
        speedup = 1.5
    else:
        duration_h = float(np.clip(24.0 * (volume_km3 / 0.001) ** 0.3, 12.0, 240.0))
        plume_km = float(np.clip(2.0 + 1.5 * math.log10(max(volume_km3, 1e-4) / 0.001), 1.5, 8.0))
        umbrella_km = 3.0 + 3.0 * plume_km
        near_share = 0.96
        diffusivity = 2e3
        speedup = 1.0
    return {"duration_h": duration_h, "plume_km": plume_km, "umbrella_km": umbrella_km,
            "near_share": near_share, "fall_share": 1.0 - near_share,
            "diffusivity": diffusivity, "speedup": speedup}


def half_width_km(volume_km3: float, style: str, cell_km: float) -> float:
    """Half the side of the fine square about the vent: as far as the ash
    of an eruption that size settles (or its lava runs), and never less
    than three of the world's own cells."""
    if style == "explosive":
        reach = 400.0 * volume_km3 ** 0.3
    else:
        reach = 60.0 * max(volume_km3 / 0.001, 1.0) ** 0.25
    return float(np.clip(max(reach, 3.0 * cell_km), 25.0, 5000.0))


# ---------------------------------------------------------------------------
# The fine square about the vent
# ---------------------------------------------------------------------------

class Local:
    """A square ``2 half_km`` across centred on the vent, ``n`` cells a
    side, on a sinusoidal projection about the vent: rows are parallels,
    and east-west distances are true along each of them."""

    def __init__(self, lat0: float, lon0: float, half_km: float, n: int, radius_km: float):
        self.lat0, self.lon0 = float(lat0), float(lon0)
        self.half_km, self.n = float(half_km), int(n)
        self.radius_km = float(radius_km)
        self.km_deg = math.pi * self.radius_km / 180.0
        self.cell_km = 2.0 * self.half_km / self.n
        centres = (np.arange(self.n) + 0.5) * self.cell_km
        self.north = self.half_km - centres                 # row r, top first
        self.east = centres - self.half_km                  # col c, west first
        self.lat = np.clip(self.lat0 + self.north / self.km_deg, -89.9, 89.9)
        cos_lat = np.maximum(np.cos(np.radians(self.lat)), 0.02)
        lon = self.lon0 + self.east[None, :] / (self.km_deg * cos_lat[:, None])
        self.lon_grid = (lon + 180.0) % 360.0 - 180.0
        self.lat_grid = np.repeat(self.lat[:, None], self.n, axis=1)
        self.area_km2 = self.cell_km ** 2
        self.distance_km = np.hypot(self.east[None, :], self.north[:, None])

    def index(self, lat: np.ndarray, lon: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Row, column and whether inside, for points in degrees."""
        lat = np.asarray(lat, dtype=float)
        dlon = (np.asarray(lon, dtype=float) - self.lon0 + 180.0) % 360.0 - 180.0
        north = (lat - self.lat0) * self.km_deg
        east = dlon * self.km_deg * np.maximum(np.cos(np.radians(lat)), 0.02)
        col = np.floor((east + self.half_km) / self.cell_km).astype(int)
        row = np.floor((self.half_km - north) / self.cell_km).astype(int)
        inside = (row >= 0) & (row < self.n) & (col >= 0) & (col < self.n)
        return np.clip(row, 0, self.n - 1), np.clip(col, 0, self.n - 1), inside

    def offsets(self, lat: float, lon: float) -> Tuple[float, float]:
        """East and north km of a point from the vent."""
        dlon = (lon - self.lon0 + 180.0) % 360.0 - 180.0
        return (dlon * self.km_deg * max(math.cos(math.radians(lat)), 0.02),
                (lat - self.lat0) * self.km_deg)

    def describe(self) -> Dict[str, Any]:
        return {"lat": round(self.lat0, 4), "lon": round(self.lon0, 4),
                "half_km": round(self.half_km, 3), "cells": self.n,
                "km_per_degree": round(self.km_deg, 4)}


def sample_bilinear(field: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """A whole-world equirectangular field read between its cell centres;
    longitude wraps."""
    h, w = field.shape
    y = np.clip((90.0 - lat) / 180.0 * h - 0.5, 0.0, h - 1.0)
    x = ((lon + 180.0) / 360.0 * w - 0.5) % w
    r0 = np.floor(y).astype(int)
    c0 = np.floor(x).astype(int)
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = (c0 + 1) % w
    fy = y - r0
    fx = x - c0
    top = field[r0, c0] * (1 - fx) + field[r0, c1] * fx
    bottom = field[r1, c0] * (1 - fx) + field[r1, c1] * fx
    return top * (1 - fy) + bottom * fy


def sample_cubic(field: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """A whole-world field read between its cell centres along Catmull-Rom
    curves: smooth across the cells' edges, where a linear read leaves a
    crease a flow would follow."""
    h, w = field.shape
    y = np.clip((90.0 - lat) / 180.0 * h - 0.5, 0.0, h - 1.0)
    x = ((lon + 180.0) / 360.0 * w - 0.5) % w
    r0 = np.floor(y).astype(int)
    c0 = np.floor(x).astype(int)
    fy = y - r0
    fx = x - c0

    def weights(t):
        return ((-0.5 * t + t * t - 0.5 * t ** 3), (1.0 - 2.5 * t * t + 1.5 * t ** 3),
                (0.5 * t + 2.0 * t * t - 1.5 * t ** 3), (-0.5 * t * t + 0.5 * t ** 3))

    wy = weights(fy)
    wx = weights(fx)
    out = np.zeros(np.shape(lat), dtype=float)
    for i, a in enumerate(wy):
        rows = np.clip(r0 + i - 1, 0, h - 1)
        line = np.zeros(np.shape(lat), dtype=float)
        for j, b in enumerate(wx):
            line += b * field[rows, (c0 + j - 1) % w]
        out += a * line
    return out


def local_ground(world: Any, local: Local, smooth: bool = False) -> np.ndarray:
    """The ground under the fine square: the world's own height read
    between its cells, and a closer map's finer height where it has one."""
    read = sample_cubic if smooth else sample_bilinear
    height = read(world.elevation_full, local.lat_grid, local.lon_grid)
    closer = getattr(world, "closer", None)
    if closer is not None:
        finer = closer.sample_many(local.lat_grid, local.lon_grid)
        if finer is not None:
            height = np.where(np.isfinite(finer), finer, height)
    return height


def blur(values: np.ndarray, passes: int = 2) -> np.ndarray:
    """A five-point smoothing that keeps the total (edges reflect)."""
    out = np.asarray(values, dtype=float)
    for _ in range(passes):
        padded = np.pad(out, 1, mode="edge")
        out = (padded[1:-1, 1:-1] * 2.0 + padded[:-2, 1:-1] + padded[2:, 1:-1]
               + padded[1:-1, :-2] + padded[1:-1, 2:]) / 6.0
    return out


# ---------------------------------------------------------------------------
# Flows
# ---------------------------------------------------------------------------
#
# Lava runs downhill the way DOWNFLOW draws it (Favalli et al. 2005,
# Geophys. Res. Lett. 32, doi:10.1029/2004GL021718): many steepest-descent
# walks from the vent over the ground, roughened afresh for each walk by
# +-dh, so a flow fans over flats, fills small hollows and splits round
# knolls. How far it runs grows with its volume (Malin 1980, J. Geophys.
# Res. 85: about 1.3 km for each square root of a million cubic metres of
# Hawaiian lava), with the slope it runs down, and shrinks with stickier
# magma.
#
# A pyroclastic flow reaches as far as an energy line falling from the
# collapsing column (Sheridan 1979; Malin and Sheridan 1982) still stands
# above the ground along some path from the vent: ridges higher than the
# line stop it, and valleys lead it on. Bigger flows run further for each
# metre they fall (Hayashi and Self 1992).
#
# Lahars are the loose ash washed off the slopes by the first rains: they
# start in the channels under the ashfall and the flows and run down them.

NEAR_CELLS = 128
LAVA_PATHS = 96
LAVA_VISCOSITY = {"basalt": 1.0, "andesite": 0.12, "rhyolite": 0.04}
PDC_KMH = 150.0                   # a pyroclastic flow's front
PDC_PULSES = 7                    # collapses of the column
LAHAR_KMH = 25.0                  # a lahar down its channel
_D8 = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
       (-1, -1, math.sqrt(2.0)), (-1, 1, math.sqrt(2.0)), (1, -1, math.sqrt(2.0)), (1, 1, math.sqrt(2.0)))


def lava_length_km(lava_km3: float, slope: float, magma: str = "basalt") -> float:
    """How far lava runs: Malin's volume law, longer down steep ground and
    shorter for sticky magma."""
    base = 1.3 * math.sqrt(max(lava_km3, 1e-7) * 1000.0) * LAVA_VISCOSITY.get(magma, 1.0) ** 0.5
    return float(np.clip(base * np.clip((max(slope, 1e-4) / 0.04) ** 0.3, 0.6, 1.8), 0.3, 400.0))


def pdc_flat_km(volume_km3: float) -> float:
    """How far a pyroclastic flow runs over flat ground: about 10 km for a
    cubic kilometre (Mount St Helens 1980, 8 km), 80 km for a thousand
    (Taupo 232 CE)."""
    return float(np.clip(10.0 * volume_km3 ** 0.3, 0.5, 250.0))


def pdc_line(volume_km3: float) -> Tuple[float, float]:
    """The energy line: the collapsing column's height above the vent in
    metres, and the line's fall per metre run (H/L)."""
    mu = float(np.clip(0.12 * volume_km3 ** -0.07, 0.05, 0.25))
    return pdc_flat_km(volume_km3) * 1000.0 * mu, mu


def lahar_length_km(volume_km3: float) -> float:
    """How far the first rains carry the loose ash down the rivers."""
    return float(np.clip(20.0 * volume_km3 ** 0.25, 3.0, 150.0))


def near_half_km(volume_km3: float, style: str, magma: str, slope: float, near_share: float) -> float:
    """Half the side of the near square: room for the longest flow."""
    if style == "effusive":
        reach = lava_length_km(near_share * volume_km3, slope, magma)
    else:
        # Lahars start where the flows and the thick ash stop.
        reach = pdc_flat_km(volume_km3) + 0.6 * lahar_length_km(volume_km3)
    return float(np.clip(1.15 * reach, 2.0, 600.0))


def vent_slope(ground: np.ndarray, cell_km: float) -> float:
    """How steeply the ground falls away from the vent: the mean of the
    lowest fifth of the ground a tenth of the square out, over that run."""
    n = ground.shape[0]
    c = n // 2
    r = max(2, n // 10)
    ring = ground[c - r:c + r + 1, c - r:c + r + 1]
    drop = float(ground[c, c] - np.percentile(ring, 20))
    return max(drop, 0.0) / (r * cell_km * 1000.0)


def roughen(ground: np.ndarray, seed: int) -> np.ndarray:
    """The world's cells are kilometres apart, so between them its height
    is a smooth sheet a flow could not choose a way across. Seeded fractal
    relief stands in for the gullies and spurs the world does not carry:
    a tenth of the relief about the vent, between 15 and 300 m, most of it
    a few kilometres across."""
    n = ground.shape[0]
    rng = np.random.default_rng(seed ^ 0x5EED)
    relief = float(ground.max() - np.percentile(ground, 10))
    amplitude = float(np.clip(0.1 * relief, 15.0, 300.0))
    noise = np.zeros(ground.shape)
    for cells, weight in ((4, 1.0), (8, 0.9), (16, 0.7), (32, 0.45), (64, 0.25)):
        coarse = rng.uniform(-1.0, 1.0, (cells + 1, cells + 1))
        pos = np.linspace(0.0, cells, n)
        i0 = np.minimum(pos.astype(int), cells - 1)
        f = pos - i0
        rows = coarse[i0] * (1 - f)[:, None] + coarse[i0 + 1] * f[:, None]
        noise += weight * (rows[:, i0] * (1 - f)[None, :] + rows[:, i0 + 1] * f[None, :])
    noise /= max(float(np.abs(noise).max()), 1e-9)
    out = ground + amplitude * noise * (ground > 0.0)
    c = n // 2
    out[c, c] = ground[c, c]
    return out


def lava_walks(ground: np.ndarray, cell_km: float, length_km: float, seed: int,
               paths: int = LAVA_PATHS) -> List[List[Tuple[int, int, float]]]:
    """DOWNFLOW: ``paths`` steepest-descent walks from the vent cell, each
    over the ground roughened afresh. A walk stops at its own reach (between
    55 and 100 per cent of the flow's), at the sea, or in a hollow deeper
    than the roughening. Each walk is its cells with the km run to each."""
    n = ground.shape[0]
    rng = np.random.default_rng(seed)
    relief = float(np.percentile(ground, 95) - np.percentile(ground, 5))
    dh = max(2.0, 0.03 * relief)
    climb = 3.0 * dh + 10.0
    walks: List[List[Tuple[int, int, float]]] = []
    steps = int(length_km / cell_km * 2.0) + 4
    for _ in range(paths):
        rough = ground + rng.uniform(-dh, dh, ground.shape)
        r = c = n // 2
        run_km = 0.0
        reach = length_km * float(rng.uniform(0.55, 1.0))
        walk = [(r, c, 0.0)]
        seen = {(r, c)}
        for _ in range(steps):
            best = None
            for dr, dc, step in _D8:
                rr, cc = r + dr, c + dc
                if not (0 <= rr < n and 0 <= cc < n) or (rr, cc) in seen:
                    continue
                drop = (rough[r, c] - rough[rr, cc]) / (step * cell_km * 1000.0)
                if best is None or drop > best[0]:
                    best = (drop, rr, cc, step)
            # Lava ponds in a hollow and spills on once it has filled it
            # to its own thickness; a deeper one holds it.
            if best is None or best[0] * best[3] * cell_km * 1000.0 < -climb:
                break
            _, r, c, step = best
            run_km += step * cell_km
            seen.add((r, c))
            walk.append((r, c, run_km))
            if run_km >= reach or ground[r, c] < 0.0:
                break
        walks.append(walk)
    return walks


def energy_cone(ground: np.ndarray, cell_km: float, top_m: float, mu: float) -> np.ndarray:
    """The km a pyroclastic flow ran to each cell along the way that keeps
    under its energy line (``top_m`` at the vent, falling ``mu`` per metre
    run), inf where the line passes under the ground first. Climbing costs
    it run as well as height -- a current pours down valleys and spills
    over ridges only when it must. The sea is level ground for it."""
    import heapq
    n = ground.shape[0]
    floor = np.maximum(ground, 0.0)
    run = np.full(ground.shape, np.inf)
    c = n // 2
    run[c, c] = 0.0
    queue = [(0.0, c, c)]
    while queue:
        km, r, cc = heapq.heappop(queue)
        if km > run[r, cc]:
            continue
        for dr, dc, step in _D8:
            rr, c2 = r + dr, cc + dc
            if not (0 <= rr < n and 0 <= c2 < n):
                continue
            rise = max(0.0, floor[rr, c2] - floor[r, cc])
            far = km + step * cell_km + 0.03 * rise
            if far >= run[rr, c2] or top_m - mu * far * 1000.0 <= floor[rr, c2]:
                continue
            run[rr, c2] = far
            heapq.heappush(queue, (far, rr, c2))
    return run


def downhill(ground: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Each cell's steepest-descent neighbour (row, col; -1 where none)."""
    n = ground.shape[0]
    padded = np.pad(ground, 1, mode="constant", constant_values=np.inf)
    best = np.zeros(ground.shape)
    to_r = np.full(ground.shape, -1)
    to_c = np.full(ground.shape, -1)
    rows, cols = np.mgrid[0:n, 0:n]
    for dr, dc, step in _D8:
        other = padded[1 + dr:1 + dr + n, 1 + dc:1 + dc + n]
        drop = (ground - other) / step
        better = drop > best
        best = np.where(better, drop, best)
        to_r = np.where(better, rows + dr, to_r)
        to_c = np.where(better, cols + dc, to_c)
    return to_r, to_c


def lahar_runs(ground: np.ndarray, cell_km: float, loose: np.ndarray, river: Optional[np.ndarray],
               length_km: float, limit: int = 60) -> np.ndarray:
    """The km a lahar ran to each cell (inf where none did): from the
    channels under loose ash -- the world's rivers, and where the ground
    gathers the water of many cells -- down the steepest way until its
    reach, the sea or a hollow."""
    n = ground.shape[0]
    to_r, to_c = downhill(ground)
    # How many cells drain through each: the channels.
    gathered = np.ones(ground.shape)
    for flat in np.argsort(-ground, axis=None):
        r, c = divmod(int(flat), n)
        if to_r[r, c] >= 0:
            gathered[to_r[r, c], to_c[r, c]] += gathered[r, c]
    # The channels the loose ash drains into: the world's rivers, and the
    # cells under it that gather the most water.
    candidates = loose & (ground > 0.0) & (gathered >= 4.0)
    if river is not None:
        candidates |= loose & river & (ground > 0.0)
    # A hollow holds its mud; only a channel that runs on starts a lahar.
    candidates &= to_r >= 0
    sources = np.argwhere(candidates)
    run = np.full(ground.shape, np.inf)
    if not len(sources):
        return run
    weight = gathered[sources[:, 0], sources[:, 1]]
    if river is not None:
        weight = weight * (1.0 + 2.0 * river[sources[:, 0], sources[:, 1]])
    order = np.argsort(-weight, kind="stable")
    shortest = max(2.0 * cell_km, 0.15 * length_km)
    for r, c in sources[order[:limit]]:
        km = 0.0
        path = []
        joined = False
        while True:
            if km >= run[r, c]:
                joined = True            # met a lahar that came earlier
                break
            path.append((r, c, km))
            nr, nc = int(to_r[r, c]), int(to_c[r, c])
            if nr < 0 or ground[r, c] <= 0.0:
                break
            km += cell_km * (math.sqrt(2.0) if nr != r and nc != c else 1.0)
            if km > length_km:
                break
            r, c = nr, nc
        # A trickle that stops at once is no lahar.
        if joined or km >= shortest:
            for r, c, at in path:
                run[r, c] = min(run[r, c], at)
    return run


def flows(world: Any, lat: float, lon: float, volume: float, style: str, magma: str,
          numbers: Mapping[str, float], seed: int, site: Optional[Mapping[str, Any]],
          local: "Local", local_final_m: np.ndarray, end_h: float) -> Dict[str, Any]:
    """Lava, pyroclastic flows and lahars on the near square: the hour each
    reached every cell (inf where none did), how thick they lie and how far
    they ran."""
    duration_h = numbers["duration_h"]
    near_km3 = numbers["near_share"] * volume
    rough = Local(lat, lon, 8.0, 32, world.radius_km)
    slope = vent_slope(local_ground(world, rough), rough.cell_km)
    near = Local(lat, lon, near_half_km(volume, style, magma, slope, numbers["near_share"]),
                 NEAR_CELLS, world.radius_km)
    ground = local_ground(world, near, smooth=True)
    if site and site.get("elevation_m") is not None:
        # The summit the world's cells smooth away.
        c = near.n // 2
        ground[c, c] = max(float(ground[c, c]), float(site["elevation_m"]))
    ground = roughen(ground, seed)
    shape = (near.n, near.n)
    lava_h = np.full(shape, np.inf)
    pdc_h = np.full(shape, np.inf)
    lahar_h = np.full(shape, np.inf)
    lava_m = np.zeros(shape)
    pdc_m = np.zeros(shape)
    out: Dict[str, Any] = {"near": near, "ground": ground, "slope": slope}
    walks: List[List[Tuple[int, int, float]]] = []
    if style == "effusive":
        length = lava_length_km(near_km3, slope, magma)
        walks = lava_walks(ground, near.cell_km, length, seed)
        longest = max((walk[-1][2] for walk in walks), default=0.0)
        # The front reaches its furthest as the eruption ends.
        speed = max(longest, near.cell_km) / max(0.85 * duration_h, 0.5)
        for walk in walks:
            for r, c, km in walk:
                lava_h[r, c] = min(lava_h[r, c], km / speed)
        # A flow is wider than one walk: its edges spill a cell aside.
        lava = np.isfinite(lava_h)
        for dr, dc, _ in _D8[:4]:
            moved = np.roll(np.roll(lava_h, dr, 0), dc, 1)
            spill = ~lava & np.isfinite(moved) & (ground > 0.0)
            lava_h = np.where(spill, np.minimum(lava_h, moved), lava_h)
        lava = np.isfinite(lava_h)
        area_m2 = float(lava.sum()) * near.area_km2 * 1e6
        lava_m[lava] = float(np.clip(near_km3 * 1e9 / max(area_m2, 1.0), 1.0, 300.0))
        out.update(lava_km=round(longest, 2), lava_km2=round(float(lava.sum()) * near.area_km2, 2))
    else:
        top_m, mu = pdc_line(volume)
        vent_m = float(ground[near.n // 2, near.n // 2])
        run_km = energy_cone(ground, near.cell_km, vent_m + top_m, mu)
        # The column does not fall evenly: it collapses in pulses, each
        # leaning its own way and from its own height, and each runs out
        # along the valleys as far as its own energy line allows -- so the
        # flows reach out in tongues, not a ring.
        rng = np.random.default_rng(seed ^ 0xF10)
        onset = (0.05 if volume >= 10.0 else 0.3) * duration_h
        bearing = np.arctan2(near.east[None, :], near.north[:, None])
        floor = np.maximum(ground, 0.0)
        pdc_h = np.full(shape, np.inf)
        for pulse in range(PDC_PULSES):
            heading = rng.uniform(-math.pi, math.pi)
            lean = 1.0 + 1.6 * (1.0 - np.cos(bearing - heading)) / 2.0
            top = vent_m + top_m * rng.uniform(0.45, 1.0)
            runs = run_km * lean
            reaches = np.isfinite(runs) & (top - mu * runs * 1000.0 > floor)
            start = onset + (duration_h - onset) * pulse / PDC_PULSES
            pdc_h = np.where(reaches, np.minimum(pdc_h, start + run_km / PDC_KMH), pdc_h)
        # Close the pinholes the roughened ground leaves between tongues.
        for dr, dc, _ in _D8[:4]:
            pdc_h = np.minimum(pdc_h, np.where(np.isfinite(run_km), np.roll(np.roll(pdc_h, dr, 0), dc, 1), np.inf))
        reached = np.isfinite(pdc_h)
        run_km = np.where(reached, run_km, np.inf)
        area_m2 = float(reached.sum()) * near.area_km2 * 1e6
        pdc_m[reached] = float(np.clip(near_km3 * 1e9 / max(area_m2, 1.0), 0.5, 500.0))
        out.update(pdc_km=round(float(run_km[reached].max()) if reached.any() else 0.0, 2),
                   pdc_km2=round(float(reached.sum()) * near.area_km2, 2), pdc_top_m=round(top_m))
    # Lahars: in the rains after, from where loose ash lies thick enough
    # to be washed off (or the flows left it), down the channels.
    rows, cols, inside = local.index(near.lat_grid.ravel(), near.lon_grid.ravel())
    ash = np.where(inside, local_final_m[rows, cols], 0.0).reshape(shape)
    loose = (ash >= 0.05) | np.isfinite(pdc_h)
    river = None
    if "is_river" in world.fields and world.closer is None:
        flags = np.asarray(world.fields["is_river"], dtype=bool)
        h, w = flags.shape
        rr = np.clip(((90.0 - near.lat_grid) / 180.0 * h).astype(int), 0, h - 1)
        cc = (((near.lon_grid + 180.0) / 360.0 * w).astype(int)) % w
        river = flags[rr, cc]
    if loose.any() and style == "explosive":
        lahar_km = lahar_runs(ground, near.cell_km, loose, river, lahar_length_km(volume))
        # A lahar spreads over its channel's floor, about a kilometre
        # across.
        spread = max(1, int(round(0.5 / near.cell_km)))
        for _ in range(spread):
            wider = lahar_km.copy()
            for dr, dc, step in _D8[:4]:
                wider = np.minimum(wider, np.roll(np.roll(lahar_km, dr, 0), dc, 1) + step * near.cell_km)
            lahar_km = np.where(ground > 0.0, wider, lahar_km)
        ran = np.isfinite(lahar_km)
        start = duration_h + 0.2 * max(end_h - duration_h, 0.0)
        lahar_h = np.where(ran, np.minimum(start + lahar_km / LAHAR_KMH, 0.98 * end_h), np.inf)
        out.update(lahar_km=round(float(lahar_km[ran].max()) if ran.any() else 0.0, 2))
    out.update(lava_h=lava_h, pdc_h=pdc_h, lahar_h=lahar_h, lava_m=lava_m, pdc_m=pdc_m,
               walks=walks, near_km3=near_km3)
    return out


def flow_edits(world: Any, played: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """What the eruption leaves on the World map as ordinary Sculpt nudges
    (the quake's and the rising sea's path): the new lava field along its
    main flow, and an ignimbrite plateau over the ground the pyroclastic
    flows filled. Each holds the volume it stands for; nudges are at least
    10 km across, so one under a metre high is left out rather than
    smeared thin."""
    if world.closer is not None:
        return []
    near: Local = played["near"]
    edits: List[Dict[str, Any]] = []
    radius = 10.0
    walks = played.get("walks") or []
    lava_km3 = played["near_km3"] if played["style"] == "effusive" else 0.0
    if walks and lava_km3 > 0:
        main = sorted(walks, key=lambda walk: walk[-1][2])[len(walks) // 2]
        length = main[-1][2]
        count = int(np.clip(math.ceil(length / (2.0 * radius)), 1, 6))
        # Each nudge covers its share of the field, at least 10 km across.
        area_km2 = float(np.isfinite(played["lava_h"]).sum()) * near.area_km2
        across = max(radius, 1.2 * math.sqrt(area_km2 / count / math.pi))
        share = lava_km3 * 1e9 / count
        height = min(share / (0.5 * math.pi * (across * 1000.0) ** 2), 400.0)
        if height >= 1.0:
            for k in range(count):
                target = length * (k + 0.5) / count
                r, c, _ = min(main, key=lambda step: abs(step[2] - target))
                edits.append({"mode": "delta", "delta_m": round(height, 2), "radius_km": round(across, 2),
                              "strength": 1.0, "lat": round(float(near.lat_grid[r, c]), 4),
                              "lon": round(float(near.lon_grid[r, c]), 4), "label": "lava field"})
    pdc = np.isfinite(played["pdc_h"])
    if pdc.any():
        area_km2 = float(pdc.sum()) * near.area_km2
        spread = max(radius, math.sqrt(area_km2 / math.pi))
        # Welded and compacted, the deposit is about 60 per cent of its bulk.
        height = 0.6 * played["near_km3"] * 1e9 / (0.5 * math.pi * (spread * 1000.0) ** 2)
        rows, cols = np.nonzero(pdc)
        if height >= 1.0:
            edits.append({"mode": "delta", "delta_m": round(float(min(height, 300.0)), 2),
                          "radius_km": round(spread, 2), "strength": 1.0,
                          "lat": round(float(near.lat_grid[rows, cols].mean()), 4),
                          "lon": round(float(near.lon_grid[rows, cols].mean()), 4), "label": "ignimbrite"})
    return edits


# ---------------------------------------------------------------------------
# The volcano named for the vent
# ---------------------------------------------------------------------------

def find_site(world_dir: str, site_id: str) -> Optional[Dict[str, Any]]:
    """The placed volcano of that id, if the world has one."""
    if not site_id:
        return None
    try:
        from .geosites import world_geosites
        sites = world_geosites(world_dir, write_cache=False).get("sites") or []
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for site in sites:
        if str(site.get("id")) == site_id and site.get("family") == "volcano":
            return site
    return None


# ---------------------------------------------------------------------------
# The eruption
# ---------------------------------------------------------------------------

def run(world: Any, event: Mapping[str, Any], seed: int,
        site: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Play an eruption: its magma and style, its ash on the fine square
    and the solve grid, what buried the ground by the vent, and its clock.

    Returns ``magma``, ``style``, ``plan``, ``local`` (the Local square),
    ``end_h``, ``days`` and the per-frame fields the caller draws and
    measures: ``local_air``, ``local_deposit`` (FRAMES x n x n, m of ash
    and a column load), ``solve_air``, ``solve_deposit`` and ``near``
    (the buried ground, with the hour it was buried)."""
    from .cataclysm import FRAMES
    g = world.grid
    lat, lon = float(event["lat"]), float(event["lon"])
    volume = float(event["volume_km3"])
    boundary = world.fields.get("boundary_type")
    magma = event.get("magma") if event.get("magma") in MAGMAS else None
    magma = magma or magma_for_site(site) or magma_from_ground(boundary, lat, lon, volume)
    style = event.get("style") if event.get("style") in STYLES else style_for(magma, volume)
    numbers = plan(volume, style)
    days = style == "explosive" and volume >= DAYS_FROM_KM3
    h_full, w_full = world.full_shape
    cell_km = 2.0 * math.pi * world.radius_km / w_full
    half = half_width_km(volume, style, cell_km)
    local = Local(lat, lon, half, LOCAL_CELLS, world.radius_km)
    ground = local_ground(world, local)

    duration_h = numbers["duration_h"]
    release_h = duration_h if style == "explosive" else min(duration_h, 24.0)
    # What never rose (the pyroclastic flows' load, or the lava) stays by
    # the vent on the solve grid, for the world-wide layers and the winter;
    # the near square below says where it went.
    near_volume = numbers["near_share"] * volume
    if style == "explosive":
        near_km = pdc_flat_km(volume)
    else:
        near_km = lava_length_km(near_volume, 0.04, magma) / 2.0
    distance = g.distance_km(lat, lon)
    solve_near = distance <= max(near_km, g.dlat_km * 0.5)
    near_solve = np.zeros((g.h, g.w))
    near_solve[solve_near] = near_volume * g.area_km2[solve_near] / max(
        float(g.area_km2[solve_near].sum()), 1e-9)

    # The clock runs until the ash has come down or drifted off the square
    # (a quick look with fewer grains), ten days for a super-eruption.
    at_least = duration_h if style == "effusive" else release_h
    if days:
        end_h = ENDS_H[-1]
    else:
        look = _transport(world, local, numbers, event, seed, 1500, ENDS_H[-1], release_h, FRAMES,
                          near_solve, snapshots=False)
        times = np.linspace(0.0, ENDS_H[-1], FRAMES)
        end_h = ENDS_H[-1]
        for end in ENDS_H:
            if end >= at_least and float(np.interp(end, times, look["aloft_inside"])) < 0.03:
                end_h = end
                break
    played = _transport(world, local, numbers, event, seed, PARTICLES, end_h, release_h, FRAMES,
                        near_solve, snapshots=True)
    local_deposit = played["local_deposit_total"]
    solve_deposit = played["solve_deposit_total"]
    local_air, local_dep = played["local_air"], played["local_dep"]
    solve_air, solve_dep = played["solve_air"], played["solve_dep"]
    final_local = blur(local_deposit, 2) / local.area_km2 * 1000.0
    ground_flows = flows(world, lat, lon, volume, style, magma, numbers, seed, site,
                         local, final_local, end_h)
    return {
        "magma": magma, "style": style, "plan": numbers, "local": local, "ground": ground,
        "end_h": end_h, "days": days, "local_air": local_air, "local_deposit": local_dep,
        "local_final_m": final_local, "solve_air": solve_air, "solve_deposit": solve_dep,
        "solve_final_m": solve_deposit / g.area_km2 * 1000.0, **ground_flows,
    }


def splat(n: int, rows: np.ndarray, cols: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Weights spread over the four cells round each point (fractional
    row and column, cell centres at whole numbers + 0.5)."""
    out = np.zeros((n + 1, n + 1))
    y = np.clip(rows - 0.5, 0.0, n - 1.0)
    x = np.clip(cols - 0.5, 0.0, n - 1.0)
    r0 = np.floor(y).astype(int)
    c0 = np.floor(x).astype(int)
    fy = y - r0
    fx = x - c0
    np.add.at(out, (r0, c0), weights * (1 - fy) * (1 - fx))
    np.add.at(out, (r0 + 1, c0), weights * fy * (1 - fx))
    np.add.at(out, (r0, c0 + 1), weights * (1 - fy) * fx)
    np.add.at(out, (r0 + 1, c0 + 1), weights * fy * fx)
    out[n - 1, :] += out[n, :]
    out[:, n - 1] += out[:, n]
    return out[:n, :n]


def _transport(world: Any, local: Local, numbers: Mapping[str, float], event: Mapping[str, Any],
               seed: int, count: int, end_h: float, release_h: float, frames: int,
               near_solve: np.ndarray, snapshots: bool) -> Dict[str, Any]:
    """The ash grains from release to ``end_h``: carried by the season's
    wind (veering), spread by eddy diffusion and settling. With
    ``snapshots``, the ash aloft and down at each of ``frames`` times on
    the fine square and the solve grid; always, the share of the ash still
    aloft over the square at each of those times."""
    g = world.grid
    lat, lon = float(event["lat"]), float(event["lon"])
    volume = float(event["volume_km3"])
    rng = np.random.default_rng(seed)
    born = rng.uniform(0.0, release_h, count)
    plume = numbers["plume_km"]
    fast_h = plume / (SETTLE_FAST_MS * 3.6)
    slow_h = plume / (SETTLE_SLOW_MS * 3.6)
    fall_h = np.exp(rng.uniform(math.log(fast_h), math.log(slow_h), count))
    # Released into the umbrella: fine ash spreads with it, lapilli fall
    # from the column near the vent.
    spread = 1.0 - np.exp(-fall_h / 2.0)
    reach = numbers["umbrella_km"] * np.sqrt(rng.uniform(0.0, 1.0, count)) * np.maximum(spread, 0.1)
    heading = rng.uniform(0.0, 2 * math.pi, count)
    km_deg = math.pi * g.radius_km / 180.0
    plat = lat + reach * np.cos(heading) / km_deg
    plon = lon + reach * np.sin(heading) / km_deg / max(math.cos(math.radians(lat)), 0.05)
    total = numbers["fall_share"] * volume
    mass = np.full(count, total / count)     # km^3 each
    u, v = world.wind(event["season"])
    speedup = numbers["speedup"]
    veer_phase = rng.uniform(0.0, 2 * math.pi)

    frame_h = end_h / (frames - 1)
    wind_kmh = max(float(np.hypot(u, v).max()) * 3.6 * speedup, 20.0)
    dt_cap = float(np.clip(3.0 * local.cell_km / wind_kmh, 0.1, 3.0))
    sub = max(1, int(math.ceil(frame_h / dt_cap)))
    dt_h = frame_h / sub
    dt = dt_h * 3600.0
    sigma_km = math.sqrt(2.0 * numbers["diffusivity"] * dt) / 1000.0

    solve_deposit = near_solve.copy()
    local_deposit = np.zeros((local.n, local.n))
    shape = (frames, g.h, g.w) if snapshots else (0, 1, 1)
    solve_air = np.zeros(shape, dtype=np.float32)
    solve_dep = np.zeros(shape, dtype=np.float32)
    lshape = (frames, local.n, local.n) if snapshots else (0, 1, 1)
    local_air = np.zeros(lshape, dtype=np.float32)
    local_dep = np.zeros(lshape, dtype=np.float32)
    aloft_inside = np.zeros(frames)

    def solve_index(la, lo):
        return (np.clip(((90.0 - la) / 180.0 * g.h).astype(int), 0, g.h - 1),
                (((lo + 180.0) / 360.0 * g.w).astype(int)) % g.w)

    def local_float(la, lo):
        dlon = (lo - local.lon0 + 180.0) % 360.0 - 180.0
        north = (la - local.lat0) * local.km_deg
        east = dlon * local.km_deg * np.maximum(np.cos(np.radians(la)), 0.02)
        return (local.half_km - north) / local.cell_km, (east + local.half_km) / local.cell_km

    def snapshot(frame: int, clock_h: float) -> None:
        aloft = (born <= clock_h) & (mass > 0)
        rows_f, cols_f = local_float(plat[aloft], plon[aloft])
        inside = (rows_f >= 0) & (rows_f < local.n) & (cols_f >= 0) & (cols_f < local.n)
        aloft_inside[frame] = float(mass[aloft][inside].sum()) / max(total, 1e-12)
        if not snapshots:
            return
        rows, cols = solve_index(plat[aloft], plon[aloft])
        load = np.zeros((g.h, g.w))
        np.add.at(load, (rows, cols), mass[aloft])
        for _ in range(2):
            load = (load + np.roll(load, 1, 1) + np.roll(load, -1, 1)
                    + np.vstack([load[:1], load[:-1]]) + np.vstack([load[1:], load[-1:]])) / 5.0
        solve_air[frame] = (load / g.area_km2 * 1000.0).astype(np.float32)
        solve_dep[frame] = (solve_deposit / g.area_km2 * 1000.0).astype(np.float32)
        here = splat(local.n, rows_f[inside], cols_f[inside], mass[aloft][inside])
        local_air[frame] = (blur(here, 6) / local.area_km2 * 1000.0).astype(np.float32)
        local_dep[frame] = (blur(local_deposit, 2) / local.area_km2 * 1000.0).astype(np.float32)

    steps = sub * (frames - 1)
    for step in range(steps + 1):
        clock_h = step * dt_h
        if step % sub == 0:
            snapshot(step // sub, clock_h)
        if step == steps:
            break
        aloft = born <= clock_h
        rows, cols = solve_index(plat, plon)
        turn = math.radians(VEER_DEG) * math.sin(2 * math.pi * clock_h / VEER_PERIOD_H + veer_phase)
        cu, cv = u[rows, cols] * speedup, v[rows, cols] * speedup
        east = cu * math.cos(turn) - cv * math.sin(turn)
        north = cu * math.sin(turn) + cv * math.cos(turn)
        plat_new = plat + np.where(aloft, (north * dt / 1000.0
                                           + rng.normal(0.0, sigma_km, count)) / km_deg, 0.0)
        cos_lat = np.maximum(np.cos(np.radians(plat)), 0.05)
        plon = plon + np.where(aloft, (east * dt / 1000.0
                                       + rng.normal(0.0, sigma_km, count)) / (km_deg * cos_lat), 0.0)
        plat = np.clip(plat_new, -89.5, 89.5)
        plon = (plon + 180.0) % 360.0 - 180.0
        settling = np.where(aloft, 1.0 - np.exp(-dt_h / fall_h), 0.0)
        fallen = mass * settling
        mass = mass - fallen
        if snapshots:
            rows, cols = solve_index(plat, plon)
            np.add.at(solve_deposit, (rows, cols), fallen)
            rows, cols, inside = local.index(plat, plon)
            np.add.at(local_deposit, (rows[inside], cols[inside]), fallen[inside])
    return {"local_air": local_air, "local_dep": local_dep, "solve_air": solve_air,
            "solve_dep": solve_dep, "local_deposit_total": local_deposit,
            "solve_deposit_total": solve_deposit, "aloft_inside": aloft_inside}


# ---------------------------------------------------------------------------
# What befalls the towns
# ---------------------------------------------------------------------------

FATE_ORDER = {"buried": 0, "cut_off": 1, "spoiled": 2, "dusted": 3, "safe": 4}
_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def fates(world: Any, played: Mapping[str, Any], places: Sequence[Mapping[str, Any]],
          times_h: Sequence[float], limit: int = 12) -> List[Dict[str, Any]]:
    """Every town the eruption could reach, worst first: its fate, its ash,
    the hour the ash began to fall and how far it lies from the vent."""
    local: Local = played["local"]
    g = world.grid
    deposits = played["local_deposit"]
    solve_final = played["solve_final_m"]
    near: Local = played["near"]
    by_flow = (("lava", played["lava_h"]), ("ignimbrite", played["pdc_h"]), ("lahar", played["lahar_h"]))
    rows_out = []
    for place in places:
        plat, plon = float(place["lat"]), float(place["lon"])
        if world.closer is not None and not world.closer.contains(plat, plon):
            continue
        east, north = local.offsets(plat, plon)
        km = math.hypot(east, north)
        r, c, inside = local.index(np.array([plat]), np.array([plon]))
        inside = bool(inside[0])
        r, c = int(r[0]), int(c[0])
        if inside:
            ash = float(played["local_final_m"][r, c])
            series = deposits[:, r, c]
        else:
            sr, sc = g.cell(plat, plon)
            ash = float(solve_final[sr, sc])
            series = played["solve_deposit"][:, sr, sc]
        # The first flow to reach the town's cell on the near square.
        buried_h, buried_by = math.inf, None
        nr, nc, near_inside = near.index(np.array([plat]), np.array([plon]))
        if bool(near_inside[0]):
            for kind, hours in by_flow:
                when = float(hours[int(nr[0]), int(nc[0])])
                if when < buried_h:
                    buried_h, buried_by = when, kind
        if not inside and ash < DUSTED_M:
            continue
        reached = np.nonzero(series >= DUSTED_M)[0]
        entry: Dict[str, Any] = {"name": place["label"], "lat": round(plat, 3), "lon": round(plon, 3),
                                 "distance_km": round(km, 1),
                                 "bearing": _COMPASS[int(((math.degrees(math.atan2(east, north)) + 22.5)
                                                          % 360.0) // 45.0)],
                                 "ash_m": round(ash, 4)}
        if place.get("kind"):
            entry["kind"] = str(place["kind"])
        if reached.size:
            entry["ash_from_h"] = round(float(times_h[int(reached[0])]), 1)
        if math.isfinite(buried_h):
            fate = "buried"
            entry["buried_by"] = buried_by
            entry["buried_at_h"] = round(buried_h, 1)
        elif ash >= BURIED_M:
            fate = "buried"
            entry["buried_by"] = "ash"
        elif ash >= CUT_OFF_M:
            fate = "cut_off"
        elif ash >= SPOILED_M:
            fate = "spoiled"
        elif ash >= DUSTED_M:
            fate = "dusted"
        else:
            fate = "safe"
        entry["fate"] = fate
        rows_out.append(entry)
    rows_out.sort(key=lambda row: (FATE_ORDER[row["fate"]], -row["ash_m"], row["distance_km"]))
    struck = [row for row in rows_out if row["fate"] != "safe"]
    spared = sorted((row for row in rows_out if row["fate"] == "safe"),
                    key=lambda row: row["distance_km"])
    # The towns it spared nearest the vent are part of the story too.
    keep_spared = max(3, limit - len(struck))
    return (struck[:limit - min(3, len(spared))] + spared[:keep_spared])[:limit]
