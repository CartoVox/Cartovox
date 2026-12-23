"""Weather by the day: a two-level synoptic model stepped every half hour.

The weather year (world/weather_year.py) plays the solved seasons: a mean
state that changes with the time of year. This module plays the weather
*within* it, hour by hour, from two things the world already has and nothing
else:

* **The mean state** at each date: the seasonal blend of the saved
  temperature, pressure, wind and rain (``weather_year.blended_field``).
* **The year's storms**: the cyclones and frontal lows the weather seed drew
  from that same climate (world/weather_events.py), each on its own daily
  track with its own peak wind.

The model has two levels, after Phillips's (1956) two-level model but far
simpler: only the lower level is stepped, the upper one is diagnosed.

* **The upper level** carries the steering flow: the surface wind plus
  the thermal wind, ``(u, v) = (g H / f T0) (-dT/dy, dT/dx)`` over the depth
  ``THERMAL_DEPTH_M`` of the lower troposphere, from the saved temperature's
  own gradients and the world's own gravity and Coriolis parameter. Showers
  drift with it at ``STEERING_SHARE`` of the way up (about 700 hPa), so they
  run east with the westerlies where a surface wind alone would not carry
  them. The storms' tracks were traced by weather_events in the same climate.
* **The lower level** (the boundary layer) carries the weather. Its wind is
  the saved surface wind plus each storm's circulation, cyclonic for the
  world's spin and turned ``INFLOW_DEG`` in toward the low by friction.
  Its temperature is the saved mean plus an anomaly the storms make: the
  anomaly is carried by the lower wind (semi-Lagrangian, every
  ``STEP_MINUTES``), fed where the storms' wind blows across the mean
  temperature gradient (``-v' . grad T``, warm air pushed poleward ahead of
  a low and cold air behind it) and relaxed back toward the mean over
  ``RELAX_DAYS``. That is where fronts come from: the anomaly gathers into
  narrow zones of strong gradient along the storms' convergence lines. A
  **warm front** is such a zone where warm air is advancing, a **cold
  front** one where cold air is.

The storms' lows are transients about the saved mean, not additions to it:
the saved pressure already holds the storm tracks' average. So the storms'
own mean footprint over the surrounding ``FOOTPRINT_DAYS`` is taken off the
pressure and the storm rain is shared out against it, which keeps the means
over a month close to the saved fields (measured in
docs/design/tp1-synoptic.md).

**Diagnosed from the state:**

* **Rain**: the saved rain rate shared between the storms and the rest. The
  storms' share (larger where storms pass often) falls under their rain
  shields and doubly along their fronts; the rest falls as showers: a
  seeded, unit-variance field steered by the upper level and renewed over
  ``SHOWER_LIFE_HOURS``, raining only where it stands above
  ``SHOWER_THRESHOLD`` (about a quarter of the ground at any hour) and
  following the sun, peaking in the afternoon over land. Each row of showers
  is scaled to mean one, so over days the mean is the saved rate.
* **Snow** where the air at the surface, with the day's warmth and the
  storms' anomaly, is below ``SNOW_BELOW_C``.
* **Cloud**: the season's humidity and low cloud (world/satellite_clouds.py)
  drawn as it stands, combined with the storms' shields and with shower
  cloud spreading past the showers, its edge set cell by cell so that over
  time it averages to the season's own rain cloud.

The showers' places are seeded (the weather seed, the day, the step); how
much rain they carry is not. Nothing is written beside the world: a day is
computed on request and kept in memory.
"""

from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

STEP_MINUTES = 30.0
#: Days run before the day asked for, so its weather has a history.
SPIN_UP_DAYS = 2
#: The storms' anomalies fade back to the mean over this time (e-folding).
RELAX_DAYS = 3.0
#: Widest model grid: about a degree on a globe.
MAX_COLUMNS = 360
#: The storms' circulation: radius of its strongest wind (km) and of its
#: rain shield, by kind. Gaussian lows; a cyclone's eye is far below the
#: model's degree.
STORM_RADIUS_KM = {"cyclone": 250.0, "frontal": 550.0}
RAIN_RADIUS_KM = {"cyclone": 300.0, "frontal": 650.0}
#: Friction turns the boundary-layer wind in toward the low.
INFLOW_DEG = 20.0
#: Deepest frontal low (hPa).
MAX_FRONTAL_FALL_HPA = 40.0
#: The window the storms' own mean footprint is measured over.
FOOTPRINT_DAYS = 90.0
#: Depth of the lower troposphere for the thermal wind (m), the reference
#: temperature, and the latitude below which the Coriolis parameter is held.
THERMAL_DEPTH_M = 5500.0
THERMAL_REFERENCE_K = 265.0
MIN_CORIOLIS_LAT_DEG = 12.0
#: Showers are steered by the wind about this far up the thermal-wind
#: column (0 the surface, 1 the top of THERMAL_DEPTH_M): ~700 hPa.
STEERING_SHARE = 0.5
#: The thermal wind is read on temperature smoothed over this many cells
#: (a layer mean, not the surface's coasts and ridges), and capped.
THERMAL_SMOOTH_CELLS = 2.0
MAX_THERMAL_WIND_MS = 40.0
#: Lapse rate for the sea-level-equivalent temperature fronts are read on.
LAPSE_K_PER_M = 0.0065
#: A front: |grad theta| at least this (K per 100 km), with a storm's wind
#: at least FRONT_WIND_MS blowing across it.
FRONT_GRADIENT_K_100KM = 2.0
FRONT_WIND_MS = 6.0
#: Precipitation falls as snow below this air temperature (C).
SNOW_BELOW_C = 1.0
#: The rest's daily cycle: amplitude over land and sea (share of the mean),
#: peaking at this local hour of a 24-hour day.
DIURNAL_RAIN_LAND = 0.8
DIURNAL_RAIN_SEA = 0.15
DIURNAL_RAIN_PEAK = 15.5 / 24.0
#: Convective cells: size (cells of the model grid) and how strongly the
#: land's afternoon rain gathers into them.
CELL_SCALE = 1.6
#: Rain falls where the shower field (unit normal) exceeds this: about a
#: quarter of the ground is wet at any hour outside the storms' shields.
SHOWER_THRESHOLD = 0.7
#: Shower cells live a few hours: the field is refreshed with this e-folding.
SHOWER_LIFE_HOURS = 4.0
#: Fronts carry this many times the storm share's rain.
FRONT_RAIN = 2.0
#: The storm share of the rain where storms pass at this mean footprint.
STORM_SHARE_HALF = 0.25
AIR_DENSITY = 1.2


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

@dataclass
class Grid:
    """The model grid: the year's frame grid block-averaged to at most
    ``MAX_COLUMNS`` across."""

    factor: int
    shape: Tuple[int, int]
    lat_deg: np.ndarray          # per row (a flat world's spin latitude)
    lon_deg: np.ndarray          # per column
    dy_m: float
    dx_m: np.ndarray             # per row
    f: np.ndarray                # (h, w), s^-1, held away from 0 near the equator
    wraps: bool
    land: np.ndarray
    elevation: np.ndarray
    spin: float
    flat: bool
    gravity: float = 9.81


def _blocks(values: np.ndarray, factor: int) -> np.ndarray:
    if factor == 1:
        return np.asarray(values, dtype=np.float64)
    h, w = values.shape
    h2, w2 = h // factor, w // factor
    cut = np.asarray(values[:h2 * factor, :w2 * factor], dtype=np.float64)
    return cut.reshape(h2, factor, w2, factor).mean(axis=(1, 3))


def model_grid(year) -> Grid:
    from .weather_year import _load_config
    cfg = _load_config(year.source_world)
    h0, w0 = year.shape
    factor = max(1, int(math.ceil(w0 / MAX_COLUMNS)))
    land = _blocks(year.land.astype(np.float64), factor) > 0.5
    h, w = land.shape
    elevation = _blocks(np.maximum(year.diagnostics.get("elevation", np.zeros(year.shape)), 0.0), factor)
    lat = np.asarray(year.latitude_deg, dtype=np.float64)[:h * factor].reshape(h, factor).mean(axis=1)
    lon = -180.0 + (np.arange(w) + 0.5) * 360.0 / w
    radius_m = float(getattr(cfg, "radius_km", 6371.0)) * 1000.0
    spin = float(year.rotation_sign or 1.0)
    floor = 2.0 * 2.0 * math.pi / (max(float(cfg.day_length_hours), 1e-3) * 3600.0) \
        * math.sin(math.radians(MIN_CORIOLIS_LAT_DEG))
    if year.flat_world:
        from .grid_for import grid_for
        from .flat_climate import coriolis
        import os
        with np.load(os.path.join(year.source_world, "world_data.npz"), allow_pickle=False) as data:
            full = data["land"].shape
        grid = grid_for(year.source_world, full[1], full[0], float(cfg.radius_km))
        dy = float(grid.height_km) * 1000.0 / h
        dx = np.full(h, float(grid.width_km) * 1000.0 / w)
        _f0, _beta, f_full = coriolis(grid, cfg)
        f_full = np.broadcast_to(np.asarray(f_full, dtype=np.float64), full)
        from .grid_sampling import box_grid
        f = box_grid(f_full.astype(np.float32), (h, w)).astype(np.float64)
        wraps = bool(getattr(grid, "wraps", False))
        floor = max(float(np.abs(f).max()) * 0.2, 1e-6)
    else:
        dy = math.pi * radius_m / h
        dx = 2.0 * math.pi * radius_m / w * np.maximum(np.cos(np.radians(lat)), 0.02)
        omega = spin * 2.0 * math.pi / (max(float(cfg.day_length_hours), 1e-3) * 3600.0)
        f = np.repeat((2.0 * omega * np.sin(np.radians(lat)))[:, None], w, axis=1)
        wraps = True
    sign = np.where(f >= 0.0, 1.0, -1.0)
    f = sign * np.maximum(np.abs(f), floor)
    return Grid(factor=factor, shape=(h, w), lat_deg=lat, lon_deg=lon, dy_m=dy, dx_m=dx,
                f=f, wraps=wraps, land=land, elevation=elevation, spin=spin,
                flat=bool(year.flat_world), gravity=float(getattr(cfg, "gravity", 9.81) or 9.81))


def _gradient(grid: Grid, values: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """d/dx (east) and d/dy (north) per metre; rows run north to south."""
    if grid.wraps:
        east = (np.roll(values, -1, axis=1) - np.roll(values, 1, axis=1)) / (2.0 * grid.dx_m[:, None])
    else:
        east = np.gradient(values, axis=1) / grid.dx_m[:, None]
    north = -np.gradient(values, axis=0) / grid.dy_m
    return east, north


def _divergence(grid: Grid, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    du, _ = _gradient(grid, u)
    _, dv = _gradient(grid, v)
    return du + dv


def _advect(grid: Grid, values: np.ndarray, u: np.ndarray, v: np.ndarray, seconds: float
            ) -> np.ndarray:
    """Semi-Lagrangian: each cell takes the value found upwind, bilinearly.
    ``values`` may stack several fields on leading axes."""
    h, w = values.shape[-2:]
    rows = np.arange(h, dtype=np.float64)[:, None] + v * seconds / grid.dy_m
    cols = np.arange(w, dtype=np.float64)[None, :] - u * seconds / grid.dx_m[:, None]
    rows = np.clip(rows, 0.0, h - 1.0)
    if grid.wraps:
        cols = np.mod(cols, w)
    else:
        cols = np.clip(cols, 0.0, w - 1.0)
    r0 = np.floor(rows).astype(int)
    c0 = np.floor(cols).astype(int)
    tr, tc = rows - r0, cols - c0
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = (c0 + 1) % w if grid.wraps else np.minimum(c0 + 1, w - 1)
    c0 = c0 % w
    flat = values.reshape(-1, h * w)
    i00, i01, i10, i11 = r0 * w + c0, r0 * w + c1, r1 * w + c0, r1 * w + c1
    out = ((1 - tr) * ((1 - tc) * flat[:, i00] + tc * flat[:, i01])
           + tr * ((1 - tc) * flat[:, i10] + tc * flat[:, i11]))
    return out.reshape(values.shape)


def thermal_wind(grid: Grid, theta: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The wind's change over the lower troposphere, from the temperature's
    own gradient: ``(u, v) = (g H / f T0) (-dT/dy, dT/dx)`` with the world's
    own gravity and Coriolis parameter, fading out within
    MIN_CORIOLIS_LAT_DEG of the equator."""
    from .satellite import blur
    smooth = blur(theta.astype(np.float32), THERMAL_SMOOTH_CELLS).astype(np.float64)
    gx, gy = _gradient(grid, smooth)
    scale = grid.gravity * THERMAL_DEPTH_M / (grid.f * THERMAL_REFERENCE_K)
    # Geostrophy fails toward the equator: the thermal wind fades out there.
    taper = np.clip(np.abs(grid.lat_deg) / MIN_CORIOLIS_LAT_DEG, 0.0, 1.0)[:, None] ** 2
    u, v = -scale * gy * taper, scale * gx * taper
    speed = np.maximum(np.hypot(u, v), 1e-9)
    cap = np.minimum(1.0, MAX_THERMAL_WIND_MS / speed)
    return u * cap, v * cap


# ---------------------------------------------------------------------------
# Storms
# ---------------------------------------------------------------------------

@dataclass
class Storm:
    kind: str
    start: float
    track: List[Dict[str, float]]

    def at(self, day: float, year_days: float) -> Optional[Tuple[float, float, float]]:
        """Latitude, longitude and peak wind at ``day``, or None."""
        since = (day - self.start) % year_days
        last = len(self.track) - 1
        if last < 0 or since > last:
            return None
        i = min(int(math.floor(since)), max(last - 1, 0))
        t = since - i if last > 0 else 0.0
        a, b = self.track[i], self.track[min(i + 1, last)]
        dlon = ((b["lon"] - a["lon"] + 540.0) % 360.0) - 180.0
        lon = ((a["lon"] + t * dlon + 540.0) % 360.0) - 180.0
        return (a["lat"] + t * (b["lat"] - a["lat"]), lon, a["wind"] + t * (b["wind"] - a["wind"]))


def pressure_fall_hpa(kind: str, wind: float, f: float) -> float:
    """The central fall a storm's peak wind implies: Holland's (1980)
    gradient-wind balance for a cyclone; for a frontal low, geostrophic
    balance on the Gaussian low the model draws (peak wind at its radius)."""
    if kind == "cyclone":
        from .storm_surge import HOLLAND_B
        return AIR_DENSITY * math.e * wind ** 2 / HOLLAND_B / 100.0
    sigma = STORM_RADIUS_KM["frontal"] * 1000.0
    return min(AIR_DENSITY * abs(f) * sigma * math.sqrt(math.e) * wind / 100.0,
               MAX_FRONTAL_FALL_HPA)


def storms_for(world_dir: str, seed: Optional[int] = None) -> Tuple[List[Storm], int]:
    """The weather seed's storm tracks (weather_events), held per saved world."""
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    return _storms_for(os.path.realpath(world_dir), stat_stamp(path), seed)


@lru_cache(maxsize=4)
def _storms_for(world_dir: str, stamp, seed: Optional[int]) -> Tuple[List[Storm], int]:
    del stamp
    from .weather_events import weather_events
    year = weather_events(world_dir, seed=seed, storms_only=True)
    storms = [Storm(e["kind"], float(e["start_day"]),
                    [{k: float(p[k]) for k in ("lat", "lon", "wind")} for p in e.get("track") or []])
              for e in year.get("events") or [] if e.get("track")]
    return storms, int(year.get("seed", 0))


def _window(grid: Grid, lat: float, lon: float, reach_m: float):
    """Row and column indices within ``reach_m`` of a point (a box), and
    the east/north offsets (m) of those cells."""
    h, w = grid.shape
    row = (90.0 - lat) / 180.0 * h - 0.5
    col = (lon + 180.0) / 360.0 * w - 0.5
    top = max(0, int(math.floor(row - reach_m / grid.dy_m)))
    bottom = min(h, int(math.ceil(row + reach_m / grid.dy_m)) + 1)
    rows = np.arange(top, bottom)
    if rows.size == 0:
        return None
    narrowest = float(grid.dx_m[rows].min())
    half = int(math.ceil(reach_m / max(narrowest, 1.0)))
    if grid.wraps and 2 * half + 1 >= w:
        cols = np.arange(w)
    else:
        cols = np.arange(int(math.floor(col)) - half, int(math.floor(col)) + half + 2)
        cols = cols % w if grid.wraps else cols[(cols >= 0) & (cols < w)]
    dcol = cols[None, :] - col
    if grid.wraps:
        dcol = (dcol + w / 2.0) % w - w / 2.0
    x = dcol * grid.dx_m[rows][:, None]
    y = -(rows[:, None] - row) * grid.dy_m + 0.0 * x
    return rows, cols, x, y


def _storm_fields(grid: Grid, storms: List[Storm], day: float, year_days: float,
                  winds: bool = True):
    """Pressure anomaly (hPa), lower-level wind (m/s) and rain-shield weight
    of the storms standing at ``day``."""
    h, w = grid.shape
    p = np.zeros((h, w))
    u = np.zeros((h, w))
    v = np.zeros((h, w))
    shield = np.zeros((h, w))
    inflow = math.radians(INFLOW_DEG)
    for storm in storms:
        here = storm.at(day, year_days)
        if here is None:
            continue
        lat, lon, wind = here
        if wind <= 0.0:
            continue
        sigma = STORM_RADIUS_KM.get(storm.kind, STORM_RADIUS_KM["frontal"]) * 1000.0
        rain_sigma = RAIN_RADIUS_KM.get(storm.kind, RAIN_RADIUS_KM["frontal"]) * 1000.0
        box = _window(grid, lat, lon, 4.0 * max(sigma, rain_sigma))
        if box is None:
            continue
        rows, cols, x, y = box
        at = np.ix_(rows, cols)
        r2 = (x * x + y * y) / (sigma * sigma)
        row = int(np.clip((90.0 - lat) / 180.0 * h, 0, h - 1))
        f = float(grid.f[row, int(np.clip((lon + 180.0) / 360.0 * w, 0, w - 1))])
        p[at] -= pressure_fall_hpa(storm.kind, wind, f) * np.exp(-0.5 * r2)
        strength = min(wind / 30.0, 2.0)
        shield[at] += strength * np.exp(-0.5 * (x * x + y * y) / rain_sigma ** 2)
        if not winds:
            continue
        # Tangential speed peaking at the storm's wind at one radius; turning
        # with the spin (anticlockwise where f > 0), in toward the centre.
        speed = wind * np.sqrt(r2) * np.exp(0.5 * (1.0 - r2))
        norm = np.maximum(np.sqrt(x * x + y * y), 1.0)
        turn = 1.0 if f >= 0.0 else -1.0
        tx, ty = -turn * y / norm, turn * x / norm          # tangential
        rx, ry = -x / norm, -y / norm                        # inward
        u[at] += speed * (math.cos(inflow) * tx + math.sin(inflow) * rx)
        v[at] += speed * (math.cos(inflow) * ty + math.sin(inflow) * ry)
    return p, u, v, shield


def footprint(grid: Grid, storms: List[Storm], day: float, year_days: float) -> Tuple[np.ndarray, np.ndarray]:
    """The storms' mean pressure anomaly and rain shield over the
    ``FOOTPRINT_DAYS`` centred on ``day``, sampled twice a day."""
    samples = np.arange(-FOOTPRINT_DAYS / 2.0, FOOTPRINT_DAYS / 2.0, 0.5) + day
    p = np.zeros(grid.shape)
    shield = np.zeros(grid.shape)
    for when in samples:
        sp, _u, _v, ss = _storm_fields(grid, storms, when % year_days, year_days, winds=False)
        p += sp
        shield += ss
    return p / len(samples), shield / len(samples)


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

@dataclass
class Moment:
    """The weather at one half hour, on the model grid."""

    hour: float
    temperature: np.ndarray      # C at the surface
    pressure: np.ndarray         # hPa anomaly, as the year's pressure layer
    wind_u: np.ndarray
    wind_v: np.ndarray
    rain: np.ndarray             # mm/h (or the year's relative rate per hour)
    snow: np.ndarray             # bool: falling as snow
    cloud: np.ndarray            # 0-1
    front: np.ndarray            # 0 none, 1 cold, 2 warm


@dataclass
class Day:
    day: int
    moments: List[Moment]
    grid: Grid
    units: str
    stats: Dict[str, Any] = field(default_factory=dict)


class Climate:
    """The saved mean state at a date, read once a day of the run."""

    def __init__(self, year, grid: Grid):
        from .weather_events import DayClock
        self.year = year
        self.grid = grid
        self.clock = DayClock(year)
        self._held: Dict[int, Dict[str, np.ndarray]] = {}

    def at(self, day: float) -> Dict[str, np.ndarray]:
        key = int(math.floor(day))
        if key not in self._held:
            from .weather_year import blended_field
            phase = self.clock.phase_for_day((key + 0.5) % self.clock.year_days)
            out = {name: _blocks(np.asarray(blended_field(self.year, name, phase), dtype=np.float64),
                                 self.grid.factor)
                   for name in ("temperature", "pressure", "wind_u", "wind_v", "precip_raw")}
            out["precip_raw"] = np.maximum(out["precip_raw"], 0.0)
            out["thermal_u"], out["thermal_v"] = thermal_wind(
                self.grid, out["temperature"] + LAPSE_K_PER_M * self.grid.elevation)
            out["humid_cloud"], out["rain_cloud"] = _humid_cloud(self.year, phase, self.grid)
            if len(self._held) > 4:
                self._held.pop(next(iter(self._held)))
            self._held[key] = out
        return self._held[key]


def _humid_cloud(year, phase: float, grid: Grid) -> Tuple[np.ndarray, np.ndarray]:
    """The season's cloud as the satellite diagnoses it, blended to the date:
    ``(humid + cold-sea low cloud, rain + convective cloud)``. The first is
    drawn as it stands; the second is the time-mean the moving shower cloud
    must reach."""
    from . import satellite_clouds as sc
    from .weather_year import season_blend
    from .grid_sampling import box_grid
    low, high, weight = season_blend(len(year.seasons), phase)
    planes = []
    for index in (low, high):
        cover = sc.season_cover(year.source_world, year.seasons[index])
        if cover is None:
            return np.zeros(grid.shape), np.zeros(grid.shape)
        pair = (sc.combine(cover["humid"], cover["low"]),
                sc.combine(cover["raining"], cover["convective"]))
        planes.append([box_grid(np.asarray(p, dtype=np.float32), grid.shape).astype(np.float64)
                       for p in pair])
    return tuple((1.0 - weight) * planes[0][i] + weight * planes[1][i] for i in range(2))


#: Shower cloud fades in over this much of the shower field.
CLOUD_EDGE_WIDTH = 1.4


def _edge(field: np.ndarray, base) -> np.ndarray:
    """0-1 shower cloud: clear below ``base``, full CLOUD_EDGE_WIDTH above."""
    edge = np.clip((field - base) / CLOUD_EDGE_WIDTH, 0.0, 1.0)
    return edge * edge * (3.0 - 2.0 * edge)


def _cloud_base_table() -> Tuple[np.ndarray, np.ndarray]:
    """``(expected cover, base)``: the share of a unit-normal shower field a
    cloud base covers. Inverting it sets, cell by cell, how deep below the
    rain the cloud reaches so its time-mean is the season's rain cloud."""
    z = np.linspace(-7.0, 7.0, 2801)
    pdf = np.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi) * (z[1] - z[0])
    bases = np.linspace(-6.0, 6.0, 961)
    cover = np.array([float(np.sum(_edge(z, b) * pdf)) for b in bases])
    return cover[::-1].copy(), bases[::-1].copy()


def _diurnal_range(year, grid: Grid) -> np.ndarray:
    if year.orbit.get("illumination_mode") == "fixed":
        return np.zeros(grid.shape)
    from .weather_extremes import climatology
    from .grid_sampling import box_grid
    return box_grid(np.asarray(climatology(year)["diurnal"], dtype=np.float32), grid.shape).astype(np.float64)


def _local_day_share(grid: Grid, hour: float, day_hours: float) -> np.ndarray:
    """Share of the local solar day (0 = midnight) at each column."""
    if grid.flat:
        return np.full(grid.shape[1], (hour / day_hours) % 1.0)
    return (hour / day_hours + grid.spin * grid.lon_deg / 360.0) % 1.0


def _shower_noise(grid: Grid, seed: int, day: int, step: int) -> np.ndarray:
    """Smooth seeded unit-variance noise for one step's fresh showers."""
    rng = np.random.default_rng([seed & 0x7FFFFFFF, day & 0x7FFFFFFF, step + 1, 0x5EA])
    from .satellite import blur
    smooth = blur(rng.normal(size=grid.shape).astype(np.float32), CELL_SCALE).astype(np.float64)
    return smooth / max(float(smooth.std()), 1e-9)


def _showers(field: np.ndarray) -> np.ndarray:
    """Mean-one rain from the shower field: it rains only where the field
    stands above SHOWER_THRESHOLD, so most of the map is dry at any hour and
    the climate's rain falls in patches (wet share ~ 1 - Phi(threshold))."""
    wet = np.clip(field - SHOWER_THRESHOLD, 0.0, None)
    return wet / np.maximum(wet.mean(axis=-1, keepdims=True), 1e-9)


#: Fronts are read on theta smoothed over this many model cells, as
#: objective front analysis smooths its analysed field (Hewson 1998).
FRONT_SMOOTH_CELLS = 1.5
#: Pieces of front shorter than this many cells are noise.
FRONT_MIN_CELLS = 4


def front_mask(grid: Grid, theta: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Fronts, after Hewson (1998): on smoothed sea-level-equivalent
    temperature, the zero line of the thermal front parameter
    ``TFP = -grad|grad theta| . grad theta / |grad theta|`` where the
    gradient is at least ``FRONT_GRADIENT_K_100KM`` and a storm's wind of at
    least ``FRONT_WIND_MS`` blows across it. 1 cold front (cold air
    advancing), 2 warm front."""
    from .satellite import blur
    smooth = blur(theta.astype(np.float32), FRONT_SMOOTH_CELLS).astype(np.float64)
    gx, gy = _gradient(grid, smooth)
    size = np.hypot(gx, gy)
    nx = gx / np.maximum(size, 1e-12)
    ny = gy / np.maximum(size, 1e-12)
    sx, sy = _gradient(grid, size)
    tfp = -(sx * nx + sy * ny)
    strong = size * 1e5 >= FRONT_GRADIENT_K_100KM
    # The zero line: TFP changes sign between a cell and its neighbour east
    # or south; the cell nearer zero carries the line.
    line = np.zeros(size.shape, dtype=bool)
    for axis in (0, 1):
        ahead = np.roll(tfp, -1, axis=axis)
        cross = np.sign(tfp) != np.sign(ahead)
        if axis == 0:
            cross[-1] = False
        elif not grid.wraps:
            cross[:, -1] = False
        nearer = np.abs(tfp) <= np.abs(ahead)
        line |= cross & nearer
        # (The last row, and a sheet's last column, never cross, so the
        # roll carries nothing round.)
        line |= np.roll(cross & ~nearer, 1, axis=axis)
    line &= strong
    speed = np.hypot(u, v)
    crossing = -(u * gx + v * gy)
    keep = line & (speed >= FRONT_WIND_MS) & (np.abs(crossing) * 3600.0 > 0.05)
    out = np.zeros(size.shape, dtype=np.uint8)
    out[keep & (crossing < 0)] = 1
    out[keep & (crossing > 0)] = 2
    return _drop_small(out, grid.wraps, FRONT_MIN_CELLS)


def _labels(mask: np.ndarray, wraps: bool) -> Tuple[np.ndarray, int]:
    """8-connected groups of a mask."""
    h, w = mask.shape
    label = np.zeros((h, w), dtype=np.int32)
    count = 0
    for r, c in zip(*np.nonzero(mask)):
        if label[r, c]:
            continue
        count += 1
        stack = [(r, c)]
        label[r, c] = count
        while stack:
            y, x = stack.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if not 0 <= ny < h:
                        continue
                    if wraps:
                        nx %= w
                    elif not 0 <= nx < w:
                        continue
                    if mask[ny, nx] and not label[ny, nx]:
                        label[ny, nx] = count
                        stack.append((ny, nx))
    return label, count


def _drop_small(front: np.ndarray, wraps: bool, smallest: int) -> np.ndarray:
    label, count = _labels(front > 0, wraps)
    if not count:
        return front
    sizes = np.bincount(label.ravel(), minlength=count + 1)
    small = sizes < smallest
    small[0] = False
    out = front.copy()
    out[small[label]] = 0
    return out


def count_fronts(front: np.ndarray, wraps: bool = True) -> int:
    """Separate fronts, cold and warm counted apart (a frontal low carries
    one of each): groups of one kind's cells, pieces within a cell of each
    other counted as one."""
    total = 0
    for kind in (1, 2):
        near = _spread((front == kind).astype(np.float64), wraps) > 0
        label, count = _labels(near, wraps)
        sizes = np.bincount(label.ravel(), minlength=count + 1)[1:]
        total += int((sizes >= FRONT_MIN_CELLS).sum())
    return total


def run(year, storms: List[Storm], seed: int, first_day: int, days: int,
        spin_up: int = SPIN_UP_DAYS, keep=None):
    """Run from ``first_day - spin_up`` and yield ``(day, Moment)`` for each
    half hour of ``days`` days from ``first_day``. ``keep(day, hour)``
    limits which moments are diagnosed in full (the rest only advance)."""
    grid = model_grid(year)
    climate = Climate(year, grid)
    year_days = climate.clock.year_days
    day_hours = float((year.calendar.get("day") or {}).get("hours") or 24.0)
    # The sun goes round once a turn of the planet, which a slow world's
    # calendar does not call a day (world/calendar.py ``counted_calendar``).
    turn_hours = float((year.calendar.get("day") or {}).get("turn_hours") or day_hours)
    steps_per_day = max(1, int(round(day_hours * 60.0 / STEP_MINUTES)))
    seconds = day_hours * 3600.0 / steps_per_day
    relax = math.exp(-seconds / (RELAX_DAYS * day_hours * 3600.0))
    diurnal = _diurnal_range(year, grid)
    scale = float(year.rain_mm_day or 1.0) / day_hours            # per hour
    anomaly = np.zeros(grid.shape)
    renew = math.exp(-seconds / (SHOWER_LIFE_HOURS * 3600.0))
    shower = _shower_noise(grid, seed, first_day - spin_up, -1)
    cover_table, base_table = _cloud_base_table()
    marks: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
    for index in range((spin_up + days) * steps_per_day):
        whole = first_day - spin_up + index // steps_per_day
        hour = (index % steps_per_day) * seconds / 3600.0
        when = (whole + hour / day_hours) % year_days
        mean = climate.at(whole % year_days)
        p, su, sv, shield = _storm_fields(grid, storms, when, year_days)
        u = mean["wind_u"] + su
        v = mean["wind_v"] + sv
        theta_mean = mean["temperature"] + LAPSE_K_PER_M * grid.elevation
        gx, gy = _gradient(grid, theta_mean)
        # The anomaly rides the lower wind; the showers the steering wind
        # (the upper level: the lower wind plus part of the thermal wind).
        anomaly = _advect(grid, anomaly, u, v, seconds)
        shower = _advect(grid, shower, u + STEERING_SHARE * mean["thermal_u"],
                         v + STEERING_SHARE * mean["thermal_v"], seconds)
        anomaly += -(su * gx + sv * gy) * seconds
        anomaly *= relax
        np.clip(anomaly, -25.0, 25.0, out=anomaly)
        # Showers are renewed every few hours. Advection smooths the field
        # most where the wind is fastest, so it is re-standardised row by
        # row: the wet share, and so the rain, stays the climate's.
        shower -= shower.mean(axis=1, keepdims=True)
        shower /= np.maximum(shower.std(axis=1, keepdims=True), 1e-9)
        shower = renew * shower + math.sqrt(1.0 - renew * renew) * _shower_noise(
            grid, seed, int(whole), index % steps_per_day)
        if whole < first_day or (keep is not None and not keep(whole, hour)):
            continue
        key = int(whole) // 10
        if key not in marks:
            # The storms' own mean, ten days at a time.
            marks[key] = footprint(grid, storms, (key * 10 + 5) % year_days, year_days)
        mean_p, mean_shield = marks[key]
        share = _local_day_share(
            grid, hour if turn_hours == day_hours else whole * day_hours + hour, turn_hours)[None, :]
        warmth = diurnal / 2.0 * np.cos(2.0 * math.pi * (share - DIURNAL_RAIN_PEAK + 0.04))
        temperature = mean["temperature"] + anomaly + warmth
        theta = theta_mean + anomaly
        front = front_mask(grid, theta, su, sv)
        storm_part = mean_shield / (mean_shield + STORM_SHARE_HALF)
        along = (front > 0).astype(np.float64)
        along = np.maximum(along, 0.5 * _spread(along, grid.wraps))
        storm_rain = np.where(mean_shield > 1e-6,
                              shield * (1.0 + FRONT_RAIN * along) / np.maximum(mean_shield, 1e-6), 0.0)
        cycle = np.where(grid.land, DIURNAL_RAIN_LAND, DIURNAL_RAIN_SEA) \
            * np.cos(2.0 * math.pi * (share - DIURNAL_RAIN_PEAK))
        showers = _showers(shower)
        background = np.maximum(1.0 + cycle, 0.0) * showers
        storm_rain = storm_rain * (0.5 + 0.5 * showers)
        rate = mean["precip_raw"] * scale * (storm_part * storm_rain + (1.0 - storm_part) * background)
        from .satellite_clouds import combine
        # Shower cloud whose time-mean is the season's rain cloud: the
        # moving cells carry it, the clear gaps between them pay for it.
        # The storms' shields carry their own mean share of it.
        shield_cloud = np.clip(0.8 * mean_shield, 0.0, 0.9)
        rest = np.clip((mean["rain_cloud"] - shield_cloud) / (1.0 - shield_cloud), 0.0, 1.0)
        base = np.interp(rest, cover_table, base_table)
        cloud = combine(mean["humid_cloud"], _edge(shower, base),
                        np.clip(0.8 * shield, 0.0, 0.9))
        yield int(whole), Moment(
            hour=round(hour, 4), temperature=temperature,
            pressure=mean["pressure"] + p - mean_p, wind_u=u, wind_v=v,
            rain=rate, snow=(temperature < SNOW_BELOW_C) & (rate > 0),
            cloud=cloud, front=front)


def _spread(mask: np.ndarray, wraps: bool) -> np.ndarray:
    out = mask.copy()
    for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
        moved = np.roll(mask, shift, axis=axis)
        if axis == 0:
            if shift == 1:
                moved[0] = 0
            else:
                moved[-1] = 0
        elif not wraps:
            if shift == 1:
                moved[:, 0] = 0
            else:
                moved[:, -1] = 0
        out = np.maximum(out, moved)
    return out


# ---------------------------------------------------------------------------
# A day, on request
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_DAYS: "OrderedDict[tuple, Day]" = OrderedDict()
KEEP_DAYS = 3


def weather_day(year, day: int, seed: Optional[int] = None) -> Day:
    """Every half hour of one calendar day of the weather seed's year, run
    from ``SPIN_UP_DAYS`` before it; kept in memory for a few days."""
    storms, used = storms_for(year.source_world, seed)
    key = (year.source_world, year.source_stamp, used, int(day))
    with _LOCK:
        held = _DAYS.get(key)
        if held is not None:
            _DAYS.move_to_end(key)
            return held
    import time
    started = time.perf_counter()
    moments = [m for _d, m in run(year, storms, used, int(day), 1)]
    grid = model_grid(year)
    out = Day(day=int(day), moments=moments, grid=grid,
              units="mm/h" if year.rain_mm_day else "rel",
              stats={"seconds": round(time.perf_counter() - started, 2),
                     "steps": len(moments) * (1 + SPIN_UP_DAYS), "seed": used,
                     "grid": list(grid.shape)})
    with _LOCK:
        _DAYS[key] = out
        while len(_DAYS) > KEEP_DAYS:
            _DAYS.popitem(last=False)
    return out


def moment_at(year, step: int, steps: int, hour: float) -> Tuple[Day, Moment]:
    """The half hour nearest ``hour`` of the step's day."""
    from .weather_year import step_date
    day = int(math.floor(float(step_date(year, step, steps)["day_of_year"])))
    weather = weather_day(year, day)
    times = np.array([m.hour for m in weather.moments])
    return weather, weather.moments[int(np.argmin(np.abs(times - float(hour))))]


def on_year_grid(year, values: np.ndarray, nearest: bool = False) -> np.ndarray:
    """A model-grid field at the year's frame grid."""
    if values.shape == year.shape:
        return values
    if nearest:
        rows = np.minimum((np.arange(year.shape[0]) * values.shape[0]) // year.shape[0], values.shape[0] - 1)
        cols = np.minimum((np.arange(year.shape[1]) * values.shape[1]) // year.shape[1], values.shape[1] - 1)
        return values[rows][:, cols]
    from .weather_year import _bilinear
    return _bilinear(np.asarray(values, dtype=np.float32), year.shape)
