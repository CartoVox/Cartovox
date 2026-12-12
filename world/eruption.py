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
* **Near the vent** (until flows that follow the ground replace it) the
  share of an explosive eruption that never rose -- the ignimbrite -- and
  the lava of an effusive one bury a disc about the vent: 9 km x V^(1/3)
  for an ignimbrite (Toba's reached about 100 km), and a 5 m sheet of
  lava's area for a flow field.
* **Fates.** A town under a metre of ash or inside what buried the vent's
  ground is buried; under 10 cm of ash its roofs fall and its roads close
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
LAVA_SHEET_M = 5.0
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


def local_ground(world: Any, local: Local) -> np.ndarray:
    """The ground under the fine square: the world's own height read
    between its cells, and a closer map's finer height where it has one."""
    height = sample_bilinear(world.elevation_full, local.lat_grid, local.lon_grid)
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
    # What never rose buries the ground about the vent: the ignimbrite of
    # an explosive eruption, the lava of an effusive one.
    near_volume = numbers["near_share"] * volume
    if style == "explosive":
        near_km = 9.0 * volume ** (1.0 / 3.0)
        near_kind = "ignimbrite"
    else:
        near_km = math.sqrt(near_volume * 1e9 / LAVA_SHEET_M / math.pi) / 1000.0
        near_kind = "lava"
    near_km = max(near_km, local.cell_km * 0.75)
    near_mask = local.distance_km <= near_km
    # It spreads at a few tens of km/h for a flow of rock and ash, a few
    # hundred metres an hour for lava, and stops when the eruption does.
    spread_kmh = 60.0 if style == "explosive" else max(near_km / max(duration_h, 1.0), 0.05)
    near_arrival = np.where(near_mask, np.minimum(local.distance_km / spread_kmh, duration_h), np.inf)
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
    if near_kind == "ignimbrite":
        # The ignimbrite's own thickness over the disc it buried.
        final_local = final_local + np.where(near_mask, near_volume * 1000.0 / max(
            float(near_mask.sum()) * local.area_km2, 1e-9), 0.0)
    return {
        "magma": magma, "style": style, "plan": numbers, "local": local, "ground": ground,
        "end_h": end_h, "days": days, "near_kind": near_kind, "near_km": near_km,
        "near_arrival_h": near_arrival, "local_air": local_air, "local_deposit": local_dep,
        "local_final_m": final_local, "solve_air": solve_air, "solve_deposit": solve_dep,
        "solve_final_m": solve_deposit / g.area_km2 * 1000.0,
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
    arrival = played["near_arrival_h"]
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
            buried_h = float(arrival[r, c])
        else:
            sr, sc = g.cell(plat, plon)
            ash = float(solve_final[sr, sc])
            series = played["solve_deposit"][:, sr, sc]
            buried_h = math.inf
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
            entry["buried_by"] = played["near_kind"]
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
