"""Heatwaves, extreme gusts and the winter polar vortex, read from the saved climate.

The weather year plays four solved seasons and draws a seeded year of
storms. What it could not say is how hot a hot spell gets, how hard the wind
can gust, or when a winter turns bitter. This module derives those from the
same saved fields, without a new simulation pass and without writing
anything beside the world.

What is derived, and what is approximated (evidence and calibration targets:
docs/scientific-evidence/weather-extremes-2026-11-06/README.md):

* **Day-to-day temperature spread** is not saved. It is estimated from the
  pole-to-equator temperature gradient of each solved season (synoptic
  eddies mix across it), damped by the sea and boosted by dry ground.
* **Heatwaves** use the common relative definition: three or more days in a
  row with the day's high above the local 90th percentile for that time of
  year. Days are a red-noise (AR(1)) series; how often runs of three happen
  depends only on the persistence, which is higher under dry ground and
  high pressure and lower in the storm tracks.
* **Gusts** combine the seasonal wind with an estimated synoptic spread
  (Weibull winds), tropical cyclones from the storm-prone sea, and
  thunderstorm outflows over warm, wet land, with the usual gust factors
  (about 1.25 at sea, 1.5 over open land, more in rough country) and a
  speed-up on exposed summits.
* **The polar vortex** is a thermal-wind index: strength from the
  mid-latitude-to-pole temperature contrast of each hemisphere's winter,
  scaled by the planet's spin and size, present only while the pole is
  dark. It weakens a seeded number of times a winter, more often where the
  land and sea pattern stirs planetary waves; cold-air outbreaks follow.

None of this feeds the simulation or the saved world. Every number is a
plausible reading of the world's climate, never a forecast.
"""

from __future__ import annotations

import functools
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .ui_text import Text

EXTREMES_SCHEMA_VERSION = 1

#: The relative heatwave definition (Perkins & Alexander 2013, CTX90pct).
HEATWAVE_PERCENTILE_Z = 1.2816   # the 90th percentile of a normal
HEATWAVE_MIN_DAYS = 3

#: Day-to-day temperature spread: the eddy mixing length, in thousands of
#: kilometres, across the zonal-mean temperature gradient; the floor where
#: the gradient vanishes (tropics); how much the sea damps it.
MIXING_LENGTH_1000KM = 0.7
SPREAD_FLOOR_SEA_C = 0.5
SPREAD_FLOOR_LAND_C = 1.2
SEA_DAMPING = 0.45
INLAND_KM = 1100.0

#: Diurnal range over sea, humid land and desert, in degrees C.
DIURNAL_RANGE_SEA_C = 1.5
DIURNAL_RANGE_HUMID_C = 8.0
DIURNAL_RANGE_DRY_C = 16.0

#: Gust factors (3-second gust over the 10-minute mean).
GUST_FACTOR_SEA = 1.25
GUST_FACTOR_LAND = 1.5
GUST_FACTOR_RUGGED_EXTRA = 0.15
SUMMIT_SPEEDUP = 0.15

#: Independent wind samples a day, and the Weibull shape of the winds.
WIND_SAMPLES_PER_DAY = 2.0
WEIBULL_SHAPE = 2.0
#: Synoptic wind spread (per component, m/s) at Earth's winter mid-latitude
#: gradient, its floor, and the share of it left over land.
WIND_SPREAD_MS = 4.5
WIND_SPREAD_FLOOR_MS = 1.8
WIND_SPREAD_LAND = 0.6
#: Earth's winter mid-latitude zonal-mean gradient, K per 1000 km.
REFERENCE_GRADIENT = 9.0
#: Eddies carry air a mixing length across the gradient, but never far round a
#: small globe: under this radius they shrink with it, or a world with Earth's
#: warm middle and cold ends packed into a sixth of the way would have six
#: times Earth's swings from day to day, and heatwaves past boiling.
SMALLEST_FULL_EDDY_RADIUS_KM = 4200.0

#: Tropical cyclone swaths: track length and gale-swath width (km), the
#: exponential tail of winds at a passage above gale force, inland decay.
CYCLONE_TRACK_KM = 3000.0
CYCLONE_SWATH_KM = 400.0
CYCLONE_GALE_MS = 18.0
CYCLONE_TAIL_MS = 13.0
CYCLONE_INLAND_KM = 250.0
CYCLONE_LAND_WIND = 0.85

#: Thunderstorm outflow gusts: strong-outflow days a year on warm, wet
#: land, and their exponential tail above 18 m/s.
CONVECTIVE_DAYS = 4.0
CONVECTIVE_BASE_MS = 18.0
CONVECTIVE_TAIL_MS = 5.0

#: Polar vortex: m/s of vortex wind per kelvin of 45-degree-to-cap
#: contrast on an Earth-sized, Earth-spinning planet; the reference
#: planetary-wave stirring (zonal temperature spread at 40-70 degrees, K);
#: weakenings a winter at the reference stirring and strength.
VORTEX_MS_PER_K = 1.4
VORTEX_REFERENCE_MS = 40.0
VORTEX_REFERENCE_STIRRING_C = 10.0
VORTEX_WEAKENINGS_PER_WINTER = 1.5
VORTEX_FORMED_MS = 10.0
EARTH_RADIUS_KM = 6371.0
EARTH_DAY_HOURS = 24.0

#: Event footprints, kilometres, and the durations and anomalies drawn.
HEATWAVE_RADIUS_KM = (500.0, 1100.0)
COLD_SNAP_RADIUS_KM = (700.0, 1500.0)
COLD_SNAP_DAYS = (4, 10)
COLD_SNAP_Z = (1.5, 3.0)
COLD_SNAP_LAG_DAYS = (5.0, 30.0)
VORTEX_RECOVERY_DAYS = 30.0
WEAKENING_DEPTH = (0.4, 1.3)

EVENT_WINDOWS = 24
GRID_COLUMNS = 72


# ---------------------------------------------------------------------------
# Small field helpers
# ---------------------------------------------------------------------------

def _row_spacing_km(year) -> float:
    return year.cells_km()[1]


def _distance_to_sea_km(year) -> np.ndarray:
    """Approximate distance inland, by relaxing 4-neighbour steps in km."""
    land = year.land
    across, dy = year.cells_km()
    dx = np.maximum(across, 0.05 * across.max())[:, None]
    distance = np.where(land, np.inf, 0.0)
    for _ in range(int(min(80, math.ceil(INLAND_KM * 1.2 / (dy * 0.3))))):
        north = np.vstack((distance[:1], distance[:-1])) + dy
        south = np.vstack((distance[1:], distance[-1:])) + dy
        west = np.roll(distance, 1, 1) + dx
        east = np.roll(distance, -1, 1) + dx
        nearer = np.minimum(np.minimum(north, south), np.minimum(west, east))
        updated = np.where(land, np.minimum(distance, nearer), 0.0)
        if np.array_equal(updated, distance):
            break
        distance = updated
    return np.minimum(distance, 10.0 * INLAND_KM)


def _smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _zonal_gradient(year, temperature: np.ndarray) -> np.ndarray:
    """|d(zonal-mean T)/dy| per row, K per 1000 km, smoothed over latitude,
    as the weather feels it (:data:`SMALLEST_FULL_EDDY_RADIUS_KM`)."""
    zonal = np.nanmean(temperature, axis=1)
    dy = _row_spacing_km(year) / 1000.0
    gradient = np.abs(np.gradient(zonal, dy))
    if year.sheet is None:
        gradient = gradient * min(1.0, float(year.radius_km) / SMALLEST_FULL_EDDY_RADIUS_KM)
    kernel = np.ones(max(1, year.shape[0] // 18))
    kernel /= kernel.sum()
    padded = np.concatenate((gradient[:1].repeat(kernel.size), gradient, gradient[-1:].repeat(kernel.size)))
    return np.convolve(padded, kernel, mode="same")[kernel.size:-kernel.size]


def _cell_area(year) -> np.ndarray:
    across, dy = year.cells_km()
    return (across * dy)[:, None] * np.ones((1, year.shape[1]))


def _upsample(values: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    rows = np.minimum((np.arange(shape[0]) * values.shape[0]) // shape[0], values.shape[0] - 1)
    cols = np.minimum((np.arange(shape[1]) * values.shape[1]) // shape[1], values.shape[1] - 1)
    return values[rows][:, cols]


def blend(per_season: List[np.ndarray], phase: float) -> np.ndarray:
    from .weather_year import season_blend
    low, high, weight = season_blend(len(per_season), phase)
    return (1.0 - weight) * per_season[low] + weight * per_season[high]


# ---------------------------------------------------------------------------
# Red-noise heatwave statistics (depend only on the persistence)
# ---------------------------------------------------------------------------

PERSISTENCE_GRID = np.round(np.arange(0.45, 0.901, 0.05), 2)


def _red_noise(rng, phi: np.ndarray, days: int, block: int = 64) -> np.ndarray:
    """Unit-variance AR(1) series, one column per persistence. Built a block
    at a time: within a block the recursion is a fixed lower-triangular
    filter, so only the carry between blocks runs in a loop."""
    blocks = -(-days // block)
    noise = rng.normal(size=(blocks, block, phi.size)) * np.sqrt(1.0 - phi ** 2)
    lag = np.arange(block)[:, None] - np.arange(block)[None, :]
    filters = np.where(lag[None] >= 0, phi[:, None, None] ** np.maximum(lag, 0)[None], 0.0)
    within = np.einsum("pij,njp->nip", filters, noise)
    lead = phi[None, :] ** (np.arange(block)[:, None] + 1)
    carry = rng.normal(size=phi.size)
    for n in range(blocks):
        within[n] += lead * carry
        carry = within[n, -1]
    return within.reshape(-1, phi.size)[:days]


@functools.lru_cache(maxsize=1)
def red_noise_table(days: int = 91 * 800) -> Dict[str, Any]:
    """Runs of three or more days above the 90th percentile of an AR(1)
    series with unit variance, for each persistence on the grid. Seeded,
    so the table is the same numbers every time."""
    rng = np.random.default_rng(90210)
    phi = PERSISTENCE_GRID
    series = _red_noise(rng, phi, days)
    table: Dict[str, Any] = {"phi": phi, "share": [], "mean_z": [], "max_z": [],
                             "lengths": [], "peaks": [], "mean_length": []}
    hot = series > HEATWAVE_PERCENTILE_Z
    for k in range(phi.size):
        column, above = series[:, k], hot[:, k]
        edges = np.flatnonzero(np.diff(np.concatenate(([0], above.astype(np.int8), [0]))))
        starts, ends = edges[::2], edges[1::2]
        lengths = ends - starts
        keep = lengths >= HEATWAVE_MIN_DAYS
        in_wave = np.zeros(days, dtype=bool)
        peaks = []
        for s, e in zip(starts[keep], ends[keep]):
            in_wave[s:e] = True
            peaks.append(float(column[s:e].max()))
        table["share"].append(float(in_wave.mean()))
        table["mean_z"].append(float(column[in_wave].mean()) if in_wave.any() else HEATWAVE_PERCENTILE_Z)
        # The hottest day of a 91-day peak season, as a typical year has it.
        blocks = column[:days // 91 * 91].reshape(-1, 91).max(axis=1)
        table["max_z"].append(float(np.median(blocks)))
        table["lengths"].append(lengths[keep][:400].astype(int))
        table["peaks"].append(np.asarray(peaks[:400], dtype=float))
        table["mean_length"].append(float(lengths[keep].mean()) if keep.any() else 3.0)
    for key in ("share", "mean_z", "max_z", "mean_length"):
        table[key] = np.asarray(table[key])
    return table


def _by_persistence(key: str, phi: np.ndarray) -> np.ndarray:
    table = red_noise_table()
    return np.interp(phi, table["phi"], table[key])


# ---------------------------------------------------------------------------
# The climatology
# ---------------------------------------------------------------------------

def climatology(year) -> Dict[str, Any]:
    """Every per-place extreme of the world's own climate, held with the
    year it was read from (a few seconds' work at most, done once)."""
    if year.extremes is None or "vortex" not in year.extremes:
        year.extremes = _climatology(year)
    return year.extremes


def gust_scale(year) -> np.ndarray:
    """Each place's gust factor with its summit speed-up: all a storm's
    gusts read (:func:`gust_at`), so a reader of the storms alone does not
    build the rest of the climatology. Held with the year."""
    if year.extremes is None:
        year.extremes = {}
    if "gust_scale" not in year.extremes:
        year.extremes["gust_scale"] = _gust_scale(year)
    return year.extremes["gust_scale"]


def _gust_scale(year) -> np.ndarray:
    from .year_diagnostics import blur
    land = year.land
    # Gust factor and summit speed-up.
    elevation = np.where(land, np.maximum(year.diagnostics["elevation"], 0.0), 0.0)
    local = blur(elevation, 1)
    rugged = np.clip(np.sqrt(np.maximum(blur(elevation ** 2, 1) - local ** 2, 0.0)) / 600.0, 0.0, 1.0)
    summit = np.clip((elevation - blur(elevation, 4)) / 800.0, 0.0, 1.0)
    gust_factor = np.where(land, GUST_FACTOR_LAND + GUST_FACTOR_RUGGED_EXTRA * rugged, GUST_FACTOR_SEA)
    return gust_factor * np.where(land, 1.0 + SUMMIT_SPEEDUP * summit, 1.0)


def _climatology(year) -> Dict[str, Any]:
    from .year_diagnostics import blur
    land = year.land
    seasons = [year.frames[name] for name in year.seasons]
    temperature = [np.asarray(s["temperature"], dtype=np.float64) for s in seasons]
    rain = [np.maximum(np.asarray(s["precip_raw"], dtype=np.float64), 0.0) for s in seasons]
    pressure = [np.asarray(s["pressure"], dtype=np.float64) for s in seasons]
    wind = [np.hypot(np.asarray(s["wind_u"], dtype=np.float64),
                     np.asarray(s["wind_v"], dtype=np.float64)) for s in seasons]

    inland = _distance_to_sea_km(year)
    continental = np.where(land, _smoothstep(0.0, INLAND_KM, inland), 0.0)
    landness = np.where(land, 0.5 + 0.5 * continental, 0.0)
    mean_rain = np.mean(rain, axis=0)
    reference_rain = float(np.median(mean_rain[land])) if land.any() else float(np.median(mean_rain))
    dryness = np.where(land, np.clip(-np.log(np.maximum(mean_rain, 1e-9) / max(reference_rain, 1e-9))
                                     / math.log(5.0), 0.0, 1.0), 0.0)

    # Day-to-day spread of the daily mean temperature, per season.
    damping = SEA_DAMPING + (1.0 - SEA_DAMPING) * landness
    floor = SPREAD_FLOOR_SEA_C + (SPREAD_FLOOR_LAND_C - SPREAD_FLOOR_SEA_C) * landness
    gradients = [_zonal_gradient(year, t)[:, None] for t in temperature]
    spread = [np.sqrt(floor ** 2 + (MIXING_LENGTH_1000KM * g * damping * (1.0 + 0.2 * dryness)) ** 2)
              for g in gradients]
    diurnal = np.where(land, DIURNAL_RANGE_HUMID_C + (DIURNAL_RANGE_DRY_C - DIURNAL_RANGE_HUMID_C) * dryness,
                       DIURNAL_RANGE_SEA_C)
    diurnal = np.where(land, diurnal * (0.75 + 0.25 * continental), diurnal)
    highs = [t + diurnal / 2.0 for t in temperature]

    # The warm season of each place and its persistence.
    warm = np.argmax(np.stack(temperature), axis=0)
    pick = lambda stack: np.take_along_axis(np.stack(stack), warm[None], 0)[0]
    warm_high, warm_spread = pick(highs), pick(spread)
    warm_pressure, warm_gradient = pick(pressure), pick([np.broadcast_to(g, year.shape) for g in gradients])
    # Persistence: storm tracks break hot spells up; the quiet tropics, dry
    # ground (soil-moisture feedback) and blocking highs hold them.
    calm = 1.0 - np.clip(warm_gradient / REFERENCE_GRADIENT, 0.0, 1.0)
    persistence = np.clip(0.55 + 0.12 * calm + 0.12 * dryness
                          + 0.06 * np.clip(warm_pressure / 8.0, 0.0, 1.0), 0.5, 0.85)
    year_days = float(year.orbit["year_length_days"])
    has_heat = land & (warm_high >= 0.0)
    heat_days = np.where(has_heat, 0.5 * year_days * _by_persistence("share", persistence), np.nan)
    heat_typical = np.where(has_heat, warm_high + warm_spread * _by_persistence("mean_z", persistence), np.nan)
    heat_peak = np.where(has_heat, warm_high + warm_spread * _by_persistence("max_z", persistence), np.nan)

    scale = gust_scale(year)

    # Background winds: Weibull about the seasonal wind plus synoptic spread.
    samples = WIND_SAMPLES_PER_DAY * year_days / len(seasons)
    wind_share = np.where(land, WIND_SPREAD_LAND, 1.0)
    weibull = []
    for speed, gradient in zip(wind, gradients):
        eddy = np.clip(gradient / REFERENCE_GRADIENT, 0.0, 1.2)
        sigma = (WIND_SPREAD_FLOOR_MS + WIND_SPREAD_MS * eddy) * wind_share
        scalar = np.sqrt(speed ** 2 + (1.25 * sigma) ** 2)
        weibull.append(scalar / math.gamma(1.0 + 1.0 / WEIBULL_SHAPE))

    cyclone_rate = _cyclone_passages(year, inland)
    warmest = np.max(np.stack(temperature), axis=0)
    warm_rain = pick(rain)
    storms = (CONVECTIVE_DAYS * np.clip((warmest - 16.0) / 10.0, 0.0, 1.0)
              * np.clip(warm_rain / max(reference_rain, 1e-9), 0.0, 1.5) / 1.5
              * np.where(land, 1.0, 0.4))

    def rate(gust):
        sustained = gust / scale
        total = sum(samples * np.exp(-(sustained / c) ** WEIBULL_SHAPE) for c in weibull)
        at_sea = sustained / np.where(land, CYCLONE_LAND_WIND, 1.0)
        total = total + cyclone_rate * np.minimum(1.0, np.exp(-(at_sea - CYCLONE_GALE_MS) / CYCLONE_TAIL_MS))
        return total + storms * np.exp(-(gust - CONVECTIVE_BASE_MS) / CONVECTIVE_TAIL_MS)

    def return_gust(years):
        low = np.zeros(year.shape)
        high = np.full(year.shape, 150.0)
        for _ in range(24):
            middle = 0.5 * (low + high)
            above = rate(middle) > 1.0 / years
            low = np.where(above, middle, low)
            high = np.where(above, high, middle)
        return 0.5 * (low + high)

    out = {
        "spread": spread, "highs": highs, "diurnal": diurnal, "temperature": temperature,
        "persistence": persistence, "has_heat": has_heat, "continental": continental,
        "heatwave_days": heat_days, "heatwave_typical_c": heat_typical, "heatwave_peak_c": heat_peak,
        "gust_scale": scale, "gust_1yr": return_gust(1.0), "gust_10yr": return_gust(10.0),
        "cyclone_passages": cyclone_rate, "storm_days": storms,
        "vortex": polar_vortex(year, temperature),
    }
    return out


def _cyclone_passages(year, inland: np.ndarray) -> np.ndarray:
    """Tropical-cyclone passages a year at each place: the year's expected
    cyclones spread over a track density blurred from the storm-prone sea."""
    from .weather_events import (CYCLONE_BASE_COUNT, CYCLONE_REFERENCE_POTENTIAL, cyclone_potential,
                                 storm_room)
    from .weather_year import _thin_to
    from .year_diagnostics import blur
    weights = _cell_area(year)
    potential = np.mean([cyclone_potential(year, index / EVENT_WINDOWS)
                         for index in range(EVENT_WINDOWS)], axis=0)
    share = float((potential * weights).sum() / weights.sum())
    if share <= 0.0:
        return np.zeros(year.shape)
    expected = CYCLONE_BASE_COUNT * share / CYCLONE_REFERENCE_POTENTIAL * storm_room(year)
    coarse = _thin_to(potential, 45, 90)
    density = _upsample(blur(coarse, 4), year.shape)
    area = _cell_area(year)
    swept = expected * CYCLONE_TRACK_KM * CYCLONE_SWATH_KM
    rate = swept * density / max(float((density * area).sum()), 1e-12)
    return rate * np.where(year.land, np.exp(-inland / CYCLONE_INLAND_KM), 1.0)


# ---------------------------------------------------------------------------
# The polar vortex
# ---------------------------------------------------------------------------

def _band_mean(year, values: np.ndarray, low: float, high: float) -> float:
    lat = year.latitude_deg
    rows = (lat >= low) & (lat <= high)
    if not rows.any():
        return float("nan")
    w = np.cos(np.deg2rad(lat[rows]))
    return float((values[rows].mean(axis=1) * w).sum() / w.sum())


def _band_stirring(year, values: np.ndarray, low: float, high: float) -> float:
    lat = year.latitude_deg
    rows = (lat >= low) & (lat <= high)
    if not rows.any():
        return 0.0
    return float(np.std(values[rows], axis=1).mean())


def spin_factor(year) -> float:
    """Thermal wind goes as 1/(f a): a slower or smaller planet's vortex is
    stronger for the same contrast, until the spin is too slow to hold a
    vortex at all (a day of many Earth days), when it fades."""
    day = float(year.orbit.get("turn_hours") or year.orbit.get("day_length_hours") or EARTH_DAY_HOURS)
    thermal = (day / EARTH_DAY_HOURS) * (EARTH_RADIUS_KM / max(float(year.radius_km), 1.0))
    held = (1.0 + (EARTH_DAY_HOURS / 120.0) ** 2) / (1.0 + (day / 120.0) ** 2)
    return float(np.clip(thermal, 0.5, 2.0) * held)


def polar_vortex(year, temperature: List[np.ndarray]) -> Dict[str, Any]:
    """Each hemisphere's vortex strength through the year (EVENT_WINDOWS
    phases), its planetary-wave stirring and its weakenings a winter."""
    from .orbit import solar_declination
    # A fixed star leaves no winter night, and a flat world has no pole.
    if year.orbit.get("illumination_mode") == "fixed" or year.flat_world:
        return {"available": False}
    spin = spin_factor(year)
    phases = np.arange(EVENT_WINDOWS) / EVENT_WINDOWS
    out: Dict[str, Any] = {"available": True, "phases": phases.tolist(), "spin_factor": round(spin, 3)}
    for name, sign in (("north", 1.0), ("south", -1.0)):
        strength, darkness, contrast = [], [], []
        for phase in phases:
            t = blend(temperature, phase)
            mid = _band_mean(year, t, 40.0, 50.0) if sign > 0 else _band_mean(year, t, -50.0, -40.0)
            cap = _band_mean(year, t, 75.0, 90.0) if sign > 0 else _band_mean(year, t, -90.0, -75.0)
            declination = float(np.rad2deg(solar_declination(year.obliquity_deg, phase))) * sign
            dark = float(np.clip(-declination / 15.0, 0.0, 1.0))
            delta = max(0.0, mid - cap) if math.isfinite(mid - cap) else 0.0
            contrast.append(delta)
            darkness.append(dark)
            strength.append(VORTEX_MS_PER_K * delta * spin * dark)
        winter = [index for index, value in enumerate(darkness) if value >= 0.5]
        cold = temperature[int(np.argmin([_band_mean(year, t, 60.0, 90.0) if sign > 0
                                          else _band_mean(year, t, -90.0, -60.0) for t in temperature]))]
        stirring = (_band_stirring(year, cold, 40.0, 70.0) if sign > 0
                    else _band_stirring(year, cold, -70.0, -40.0))
        peak = max(strength) if strength else 0.0
        rate = 0.0
        if winter and peak >= VORTEX_FORMED_MS:
            rate = (VORTEX_WEAKENINGS_PER_WINTER * (stirring / VORTEX_REFERENCE_STIRRING_C) ** 2
                    * math.exp(-(peak - VORTEX_REFERENCE_MS) / 25.0) * min(1.0, spin))
        out[name] = {"strength_ms": [round(v, 1) for v in strength],
                     "darkness": [round(v, 3) for v in darkness],
                     "contrast_c": [round(v, 1) for v in contrast],
                     "winter_windows": winter, "stirring_c": round(stirring, 2),
                     "peak_ms": round(peak, 1), "weakenings_per_winter": round(min(rate, 4.0), 3)}
    return out


# ---------------------------------------------------------------------------
# A seeded year of extremes
# ---------------------------------------------------------------------------

def _latlon(year, row: int, col: int) -> Tuple[float, float]:
    height, width = year.shape
    return 90.0 - (row + 0.5) / height * 180.0, (col + 0.5) / width * 360.0 - 180.0


def _choose_cell(rng, mass: np.ndarray) -> Optional[Tuple[int, int]]:
    flat = np.nan_to_num(mass).ravel()
    total = float(flat.sum())
    if total <= 0.0:
        return None
    return divmod(int(rng.choice(flat.size, p=flat / total)), mass.shape[1])


def _window_day(rng, clock, window: int) -> float:
    start = clock.day_for_phase(window / EVENT_WINDOWS)
    end = clock.day_for_phase((window + 1) / EVENT_WINDOWS)
    span = (end - start) % clock.year_days or clock.year_days / EVENT_WINDOWS
    return (start + rng.uniform(0.0, span)) % clock.year_days


def gust_at(year, row: int, col: int, wind: float) -> float:
    """A storm's sustained wind (an over-water figure) as the gust a place
    feels: slowed by rough ground ashore, then times its gust factor."""
    ashore = CYCLONE_LAND_WIND if year.land[row, col] else 1.0
    return float(wind) * ashore * float(gust_scale(year)[row, col])


def sample_extremes(year, clock, seed: int, variability: float) -> Dict[str, Any]:
    """Heatwaves, vortex weakenings and cold-air outbreaks for one seeded
    year. Its own random stream: the storms' year is untouched."""
    clim = climatology(year)
    rng = np.random.default_rng([int(seed), 0xE7E7])
    table = red_noise_table()
    area = _cell_area(year)
    events: List[Dict[str, Any]] = []
    character = float(variability) * float(rng.normal(0.0, 1.0))

    # Heatwaves: places weighted by their heatwave events a year.
    per_place = np.where(clim["has_heat"], np.nan_to_num(clim["heatwave_days"])
                         / _by_persistence("mean_length", clim["persistence"]), 0.0)
    footprint = math.pi * (np.mean(HEATWAVE_RADIUS_KM) ** 2)
    expected = float((per_place * area).sum()) / footprint * max(0.3, 1.0 + 0.25 * character)
    windows_t = [blend(clim["temperature"], index / EVENT_WINDOWS) for index in range(EVENT_WINDOWS)]
    for _ in range(int(rng.poisson(expected)) if expected > 0 else 0):
        cell = _choose_cell(rng, per_place * area)
        if cell is None:
            break
        row, col = cell
        local = np.array([w[row, col] for w in windows_t])
        amplitude = float(local.max() - local.min())
        weights = np.exp((local - local.max()) / max(1.0, 0.25 * amplitude))
        window = int(rng.choice(EVENT_WINDOWS, p=weights / weights.sum()))
        phase = window / EVENT_WINDOWS
        k = int(np.argmin(np.abs(table["phi"] - clim["persistence"][row, col])))
        draw = int(rng.integers(len(table["lengths"][k]))) if len(table["lengths"][k]) else None
        days = int(table["lengths"][k][draw]) if draw is not None else 3
        z = float(table["peaks"][k][draw]) if draw is not None else 2.0
        high = float(blend(clim["highs"], phase)[row, col])
        spread = float(blend(clim["spread"], phase)[row, col])
        lat, lon = _latlon(year, row, col)
        events.append({"kind": "heatwave", "start_day": round(_window_day(rng, clock, window), 2),
                       "days": max(HEATWAVE_MIN_DAYS, days), "lat": round(lat, 2), "lon": round(lon, 2),
                       "radius_km": round(float(rng.uniform(*HEATWAVE_RADIUS_KM))),
                       "peak_c": round(high + z * spread, 1),
                       "threshold_c": round(high + HEATWAVE_PERCENTILE_Z * spread, 1),
                       "anomaly_c": round(z * spread, 1)})

    # The vortex's winters, weakenings and the cold-air outbreaks after them.
    vortex = clim["vortex"]
    weakenings: List[Dict[str, Any]] = []
    if vortex.get("available"):
        for name, sign in (("north", 1.0), ("south", -1.0)):
            record = vortex[name]
            winter = record["winter_windows"]
            rate = record["weakenings_per_winter"]
            if not winter or rate <= 0.0:
                continue
            lat = year.latitude_deg[:, None] * np.ones((1, year.shape[1]))
            band = year.land & (lat * sign >= 35.0) & (lat * sign <= 70.0)
            darkness = np.array([record["darkness"][w] for w in winter])
            for _ in range(int(rng.poisson(rate * max(0.3, 1.0 - 0.2 * character)))):
                window = int(rng.choice(winter, p=darkness / darkness.sum()))
                day = _window_day(rng, clock, window)
                depth = float(rng.uniform(*WEAKENING_DEPTH))
                strength = record["strength_ms"][window]
                weakenings.append({"kind": "vortex_weakening", "hemisphere": name,
                                   "start_day": round(day, 2), "days": int(VORTEX_RECOVERY_DAYS),
                                   "depth": round(depth, 2), "major": depth >= 1.0,
                                   "strength_before_ms": strength,
                                   "strength_after_ms": round(strength * (1.0 - depth), 1)})
                if not band.any():
                    continue
                for _ in range(int(rng.poisson(1.2 + depth))):
                    start = (day + float(rng.uniform(*COLD_SNAP_LAG_DAYS))) % clock.year_days
                    phase = clock.phase_for_day(start)
                    spread = blend(clim["spread"], phase)
                    cell = _choose_cell(rng, np.where(band, spread ** 2 * area, 0.0))
                    if cell is None:
                        break
                    row, col = cell
                    z = float(rng.uniform(*COLD_SNAP_Z))
                    mean = float(blend(clim["temperature"], phase)[row, col])
                    low = mean - float(clim["diurnal"][row, col]) / 2.0
                    c_lat, c_lon = _latlon(year, row, col)
                    events.append({"kind": "cold_snap", "hemisphere": name,
                                   "start_day": round(start, 2),
                                   "days": int(rng.integers(COLD_SNAP_DAYS[0], COLD_SNAP_DAYS[1] + 1)),
                                   "lat": round(c_lat, 2), "lon": round(c_lon, 2),
                                   "radius_km": round(float(rng.uniform(*COLD_SNAP_RADIUS_KM))),
                                   "low_c": round(low - z * float(spread[row, col]), 1),
                                   "anomaly_c": round(-z * float(spread[row, col]), 1),
                                   "after": len(weakenings) - 1})
    events.sort(key=lambda row: row["start_day"])
    weakenings.sort(key=lambda row: row["start_day"])
    for index, event in enumerate(weakenings):
        event["id"] = f"vortex-{index + 1}"
    degree_km = math.pi * float(year.radius_km) / 180.0
    for index, event in enumerate(events):
        event["id"] = f"{event['kind'].replace('_', '-')}-{index + 1}"
        # The footprint in degrees of latitude, for drawing on a map.
        event["radius_deg"] = round(event["radius_km"] / degree_km, 2)
    return {"events": events, "weakenings": weakenings, "character": round(character, 2)}


def vortex_steps(year, clock, dates: List[Dict[str, Any]], weakenings: List[Dict[str, Any]]
                 ) -> List[Dict[str, Any]]:
    """Each scrubber step's vortex strength in each hemisphere, weakened
    while a weakening of this year recovers."""
    vortex = climatology(year)["vortex"]
    if not vortex.get("available"):
        return []
    rows = []
    for date in dates:
        phase = float(date["phase"])
        day = float(date["day_of_year"])
        row = {"index": date["index"]}
        for name in ("north", "south"):
            record = vortex[name]
            values = record["strength_ms"]
            position = phase * EVENT_WINDOWS
            low = int(math.floor(position)) % EVENT_WINDOWS
            weight = position - math.floor(position)
            strength = (1.0 - weight) * values[low] + weight * values[(low + 1) % EVENT_WINDOWS]
            dark = record["darkness"][low]
            for event in weakenings:
                if event["hemisphere"] != name:
                    continue
                since = (day - event["start_day"]) % clock.year_days
                if since < VORTEX_RECOVERY_DAYS:
                    strength *= 1.0 - event["depth"] * (1.0 - since / VORTEX_RECOVERY_DAYS)
            state = ("none" if dark < 0.05 or record["peak_ms"] < VORTEX_FORMED_MS
                     else "reversed" if strength < 0.0
                     else "weak" if strength < 0.6 * record["peak_ms"]
                     else "strong")
            row[name] = {"strength_ms": round(strength, 1), "state": state}
        rows.append(row)
    return rows


def reading_grid(year) -> Dict[str, Any]:
    """The per-place extremes, thinned for the panel's pointer reading."""
    from .weather_year import _thin_to
    clim = climatology(year)
    columns = min(GRID_COLUMNS, year.shape[1])
    rows = max(2, columns * year.shape[0] // year.shape[1])

    def thin(key, digits=0):
        # NaN-aware: a coastal block reads its land cells, not nothing.
        known = np.isfinite(clim[key])
        total = _thin_to(np.where(known, clim[key], 0.0), rows, columns)
        share = _thin_to(known.astype(np.float32), rows, columns)
        values = np.where(share > 0.25, total / np.maximum(share, 1e-6), np.nan)
        return [[None if not math.isfinite(v) else round(float(v), digits) for v in line]
                for line in values]
    grid = {"heatwave_days": thin("heatwave_days"), "heatwave_peak_c": thin("heatwave_peak_c"),
            "gust_1yr_ms": thin("gust_1yr"), "gust_10yr_ms": thin("gust_10yr")}
    shape = np.asarray(grid["gust_1yr_ms"], dtype=object).shape
    return {"rows": int(shape[0]), "cols": int(shape[1]), **grid}


def point_reading(year, lat: float, lon: float) -> Dict[str, Any]:
    """The per-place extremes at one point, from its world cell."""
    clim = climatology(year)
    height, width = year.shape
    row = int(min(height - 1, max(0, math.floor((90.0 - lat) / 180.0 * height))))
    col = int(math.floor(((lon + 180.0) % 360.0) / 360.0 * width)) % width

    def value(key, digits=1):
        number = float(clim[key][row, col])
        return round(number, digits) if math.isfinite(number) else None
    return {"heatwave_days": value("heatwave_days", 0),
            "heatwave_peak_c": value("heatwave_peak_c"),
            "gust_1yr_ms": value("gust_1yr", 0), "gust_10yr_ms": value("gust_10yr", 0)}


NOTE = Text("Heatwaves are three or more days above the local 90th percentile for "
            "the time of year; gusts combine the seasonal winds, storms and "
            "thunderstorms with standard gust factors; the polar vortex is a "
            "thermal-wind index of each winter pole. Day-to-day spread is "
            "estimated, not simulated: plausible, never a forecast.")
DISC_NOTE = Text("Heatwaves are three or more days above the local 90th percentile for "
                 "the time of year; gusts combine the seasonal winds, storms and "
                 "thunderstorms with standard gust factors; the hub vortex is a "
                 "thermal-wind index of the winter hub. Day-to-day spread is "
                 "estimated, not simulated: plausible, never a forecast.")
FLAT_NOTE = Text("Heatwaves are three or more days above the local 90th percentile for "
                 "the time of year; gusts combine the seasonal winds, storms and "
                 "thunderstorms with standard gust factors; the winter vortex is a "
                 "thermal-wind index of the cold season on the sheet. Day-to-day spread is "
                 "estimated, not simulated: plausible, never a forecast.")


def note_for(year) -> Text:
    """The extremes note, in the words of this world's shape."""
    if getattr(year, "flat_world", False):
        return FLAT_NOTE
    from .disc_worlds import disc_of
    world_dir = getattr(year, "source_world", None)
    if world_dir and disc_of(world_dir) is not None:
        return DISC_NOTE
    return NOTE
