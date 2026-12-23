"""Sea ice that grows and retreats through the year, and icebergs that drift.

Read from a saved world's solved seasons, like the rest of the weather year
(world/weather_year.py); nothing here is written beside the world or fed back
to the climate. Research, sources and the approximations named below:
docs/scientific-evidence/ice-blooms-craters-2026-11-06/README.md.

* **Growth and melt.** The sea's ice is grown through the year from the
  saved seasonal temperatures, a step at a time, so it lags the cold the way
  real ice does: it is thickest at the end of winter and least at the end of
  summer, not at the solstices. Growth follows the freezing-degree-day law of
  Lebedev (1938; Bilello 1961), thickness in centimetres 1.33 times the
  accumulated degree-days to the power 0.58, taken step by step from the
  degree-days the ice already holds. Melt is a degree-day rate above the
  freezing onset (an approximation that folds surface and bottom melt into
  one number). Ice that outlives the summer is perennial and keeps growing,
  ever more slowly, to a ceiling. Open water freezes only once its mixed
  layer has given the air the heat it stored (``MIXED_LAYER_DAYS``), so the
  winter ice stops where the open ocean's warmth holds it off, near 60° on
  an Earth-like world, and not where the air first falls below freezing.
* **Cover.** Concentration rises with thickness (an approximation: real
  concentration is set by the ice's motion as much as by its growth). The
  ice-extent line is the 15% concentration contour, the convention of the
  satellite record (NSIDC).
* **Drift.** Nansen's rule (Nansen 1902; Ekman 1905): free-drifting ice
  moves at about 2% of the wind, turned about 30 degrees to the right of it
  in the north and to the left in the south (reversed on a retrograde
  world), plus the surface current. The saved current is a relative vector
  (world/field_schema.py), so it is scaled to metres a second by an assumed
  typical strength. Internal ice stress is not modelled.
* **Icebergs** calve where land ice reaches the sea and drift with the
  current and a share of the wind (Smith 1993; Wagner et al. 2017). They
  melt by wave erosion and by buoyant convection at their sides, each a
  function of the sea temperature (Bigg et al. 1997), until they are too
  small to matter or run aground.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

#: How many steps a year is grown in, and how many years it is grown for
#: before the last one is kept: enough for perennial ice to settle.
CYCLE_STEPS = 24
SPINUP_YEARS = 4

#: Lebedev's freezing-degree-day law: thickness (cm) = 1.33 * FDD ** 0.58.
LEBEDEV_CM = 1.33
LEBEDEV_POWER = 0.58
#: Degree-day melt above the freezing onset, metres per degree-day: surface
#: and bottom melt in one approximate rate.
MELT_M_PER_DEGREE_DAY = 0.012
#: Open water freezes only once its mixed layer has given the air its heat:
#: the e-folding time, days, of a 75 m layer exchanging 20 W m-2 K-1 with
#: the air, the climate's own (world/climate.py ``SST_MIXED_LAYER_M``).
#: Read from the air alone, the winter ice reached 50° in both hemispheres
#: on the Balanced worlds, where Earth's open oceans stay open to 55-60°
#: (packet docs/scientific-evidence/v16-climate-2026-11-10, round three).
MIXED_LAYER_DAYS = 75.0 * 1027.0 * 3990.0 / 20.0 / 86400.0
#: Perennial ice stops thickening here (multi-year Arctic ice is a few
#: metres thick).
MAX_THICKNESS_M = 4.0
#: Concentration 1 - exp(-thickness / COVER_SCALE_M): an approximation.
COVER_SCALE_M = 0.2
#: The ice-extent convention of the satellite record.
EXTENT_CONCENTRATION = 0.15

#: Nansen's free drift: a share of the wind, turned by an angle.
WIND_SHARE = 0.02
TURN_DEG = 30.0
#: The speed, m/s, assumed for one unit of the saved relative current.
CURRENT_MS_PER_UNIT = 0.4

#: Icebergs: how many a year at most, their starting length range (m),
#: the length at which they are let go, and the longest they are followed.
MAX_BERGS = 30
BERG_LENGTH_RANGE_M = (150.0, 1200.0)
BERG_GONE_M = 40.0
BERG_MAX_DAYS = 300
#: An iceberg drifts with the current and about 1.5% of the wind (small and
#: medium bergs, Wagner et al. 2017).
BERG_WIND_SHARE = 0.015
#: Land counts as calving ice where its annual ice cover reaches this share,
#: or where an ice sheet stands.
CALVING_ICE_FRACTION = 0.6


# ---------------------------------------------------------------------------
# The year's ice
# ---------------------------------------------------------------------------

def _step_days(year) -> np.ndarray:
    """Days in each of the cycle's steps, on the world's own orbit."""
    from .weather_events import DayClock
    clock = DayClock(year)
    starts = np.array([clock.day_for_phase(k / CYCLE_STEPS) for k in range(CYCLE_STEPS)])
    days = (np.roll(starts, -1) - starts) % clock.year_days
    days[days <= 0] = clock.year_days / CYCLE_STEPS
    return days


def grow(temperatures: np.ndarray, step_days: np.ndarray, freezing_c: float,
         sea: np.ndarray) -> np.ndarray:
    """Ice thickness (m) at the end of each step of a repeating year.

    ``temperatures`` holds one map per step. Open water first gives the air
    its mixed layer's heat (``MIXED_LAYER_DAYS``) and freezes only once it
    is down to the freezing onset; from then on each step's degrees below the
    onset are added to the degree-days the ice already holds (Lebedev's law
    read backwards). Each step's degrees above it melt the ice at the
    degree-day rate, and once the ice is gone they warm the open water again.
    """
    steps = temperatures.shape[0]
    thickness = np.zeros(temperatures.shape[1:], dtype=np.float64)
    # The open water's temperature starts at the year's mean air over it.
    water = np.maximum(temperatures.astype(np.float64).mean(axis=0), freezing_c)
    out = np.zeros(temperatures.shape, dtype=np.float32)
    for year_index in range(SPINUP_YEARS):
        for k in range(steps):
            air = temperatures[k].astype(np.float64)
            days = float(step_days[k])
            difference = freezing_c - air
            # Days the open water takes to cool to the onset under this air.
            above = np.maximum(water - air, 1e-9)
            to_onset = np.where(
                water <= freezing_c, 0.0,
                MIXED_LAYER_DAYS * np.log(above / np.maximum(freezing_c - air, 1e-9)))
            open_water = thickness <= 0.0
            frost_days = np.where(open_water, np.clip(days - to_onset, 0.0, days), days)
            frost = np.where(difference > 0.0, difference * frost_days, 0.0)
            thaw = np.maximum(-difference, 0.0) * days
            held = np.power(np.maximum(thickness, 0.0) * 100.0 / LEBEDEV_CM, 1.0 / LEBEDEV_POWER)
            grown = LEBEDEV_CM * np.power(held + frost, LEBEDEV_POWER) / 100.0
            thickness = np.where(frost > 0.0, grown, thickness)
            # The days of thaw the ice outlasted warm no water; the rest do.
            melt = MELT_M_PER_DEGREE_DAY * thaw
            melted_days = np.where(melt > 0.0,
                                   np.minimum(thickness / np.maximum(melt, 1e-12), 1.0) * days,
                                   0.0)
            warm_days = np.where(thickness > 0.0, days - melted_days, days)
            thickness = np.clip(thickness - melt, 0.0, MAX_THICKNESS_M)
            thickness = np.where(sea, thickness, 0.0)
            relaxed = air + (water - air) * np.exp(-warm_days / MIXED_LAYER_DAYS)
            water = np.where(thickness > 0.0, freezing_c,
                             np.where(difference > 0.0, np.maximum(relaxed, freezing_c), relaxed))
            if year_index == SPINUP_YEARS - 1:
                out[k] = thickness
    return out


def cycle(year) -> Dict[str, Any]:
    """The year's ice, grown once per saved world revision and kept on it."""
    if year.sea_ice is not None:
        return year.sea_ice
    from .weather_year import blended_field
    temperatures = np.stack([
        blended_field(year, "temperature", (k + 1) / CYCLE_STEPS)
        for k in range(CYCLE_STEPS)])
    sea = ~year.land & np.all(np.isfinite(temperatures), axis=0)
    temperatures = np.nan_to_num(temperatures, nan=20.0)
    days = _step_days(year)
    thickness = grow(temperatures, days, year.freezing_onset_c, sea)
    year.sea_ice = {"thickness": thickness.astype(np.float16), "step_days": days}
    return year.sea_ice


def _bracket(phase: float) -> Tuple[int, int, float]:
    """The cycle's two steps either side of a phase. Step ``k`` holds the
    ice at phase (k + 1) / CYCLE_STEPS."""
    position = (float(phase) % 1.0) * CYCLE_STEPS - 1.0
    low = int(math.floor(position)) % CYCLE_STEPS
    return low, (low + 1) % CYCLE_STEPS, position - math.floor(position)


def thickness(year, phase: float) -> np.ndarray:
    held = cycle(year)["thickness"]
    low, high, weight = _bracket(phase)
    return ((1.0 - weight) * held[low].astype(np.float32)
            + weight * held[high].astype(np.float32))


def cover(values: np.ndarray) -> np.ndarray:
    """Concentration, 0 to 1, from thickness in metres."""
    return (1.0 - np.exp(-np.maximum(values, 0.0) / COVER_SCALE_M)).astype(np.float32)


def concentration(year, phase: float) -> np.ndarray:
    return cover(thickness(year, phase))


def concentration_at(year, phase: float, row: int, col: int) -> float:
    held = cycle(year)["thickness"]
    low, high, weight = _bracket(phase)
    value = (1.0 - weight) * float(held[low, row, col]) + weight * float(held[high, row, col])
    return float(cover(np.asarray(value)))


def extent_mask(year, phase: float) -> np.ndarray:
    return concentration(year, phase) >= EXTENT_CONCENTRATION


def _disc_extent_km2(year, mask: np.ndarray, disc) -> Dict[str, float]:
    """Ice on the disc, and ice on the hidden globe past the rim.

    Cell size is the plane distance to the next cell, the same measure
    ``surface_km`` uses between two places of the disc.
    """
    from .disc_worlds import outside, plane_km
    height, width = year.shape
    lon = np.linspace(-180.0, 180.0, width, endpoint=False) + 180.0 / width
    lat = np.asarray(year.latitude_deg, dtype=float)[:, None]
    x, y = plane_km(disc, lat, lon[None, :])
    # Plane distance to the next cell: the same measure surface_km uses
    # between two places of the disc.
    dx = np.hypot(np.roll(x, -1, axis=1) - x, np.roll(y, -1, axis=1) - y)
    south_x = np.empty_like(x)
    south_y = np.empty_like(y)
    if height > 1:
        south_x[:-1], south_y[:-1] = x[1:], y[1:]
        south_x[-1], south_y[-1] = x[-2], y[-2]
    else:
        south_x[:], south_y[:] = x, y
    dy = np.hypot(south_x - x, south_y - y)
    area = dx * dy
    past = outside(x, y, disc)
    on_disc = float(((mask & ~past) * area).sum())
    past_rim = float(((mask & past) * area).sum())
    return {"north_km2": round(on_disc, -2), "south_km2": round(past_rim, -2)}


def extent_km2(year, phase: float) -> Dict[str, float]:
    """The northern and southern ice extent, square kilometres.

    On a disc the first figure is ice on the disc and the second is ice
    on the hidden globe past the rim.
    """
    mask = extent_mask(year, phase)
    if year.source_world:
        from .disc_worlds import disc_of
        disc = disc_of(year.source_world)
        if disc is not None:
            return _disc_extent_km2(year, mask, disc)
    height, width = year.shape
    band = math.pi / height
    rows = np.deg2rad(year.latitude_deg)
    area = (year.radius_km ** 2) * (2 * math.pi / width) * band * np.cos(rows)
    per_row = mask.sum(axis=1) * area
    north = float(per_row[year.latitude_deg >= 0].sum())
    south = float(per_row[year.latitude_deg < 0].sum())
    return {"north_km2": round(north, -2), "south_km2": round(south, -2)}


def _nansen_turn(year) -> np.ndarray:
    """Radians the ice turns from the wind: right of it (clockwise) in the
    north on a prograde world, left in the south."""
    return np.deg2rad(-TURN_DEG * np.sign(year.latitude_deg)[:, None] * year.rotation_sign)


def drift(year, phase: float) -> Tuple[np.ndarray, np.ndarray]:
    """Free-drift ice velocity, m/s: Nansen's share of the turned wind plus
    the surface current."""
    from .weather_year import blended_field
    u = blended_field(year, "wind_u", phase)
    v = blended_field(year, "wind_v", phase)
    turn = _nansen_turn(year)
    east = WIND_SHARE * (u * np.cos(turn) - v * np.sin(turn))
    north = WIND_SHARE * (u * np.sin(turn) + v * np.cos(turn))
    if year.current_u is not None:
        east = east + CURRENT_MS_PER_UNIT * np.nan_to_num(year.current_u)
        north = north + CURRENT_MS_PER_UNIT * np.nan_to_num(year.current_v)
    return east.astype(np.float32), north.astype(np.float32)


def compression_rate(year, phase: float) -> np.ndarray:
    """Convergent free drift inside the ice pack, percent area per day.

    Use spherical divergence of the existing velocity. Only neighbours
    within the pack contribute, so filling land or open water with zero
    velocity cannot create an artificial stress band at their boundary.
    """
    east, north = drift(year, phase)
    active = (extent_mask(year, phase) & ~year.land
              & np.isfinite(east) & np.isfinite(north))
    h, w = year.shape
    if min(h, w) < 2:
        return np.full(year.shape, np.nan, dtype=np.float32)
    across, down = year.cells_km()
    cos_lat = (across / across.max())[:, None]

    def derivative(values, axis, spacing):
        before = np.roll(active, 1, axis=axis)
        after = np.roll(active, -1, axis=axis)
        if axis == 0:
            before[0] = False
            after[-1] = False
        toward = np.where(after, np.roll(values, -1, axis=axis), values)
        from_ = np.where(before, np.roll(values, 1, axis=axis), values)
        steps = before.astype(np.float32) + after
        return (toward - from_) / (spacing * np.maximum(steps, 1)), steps > 0

    dx = across.max() * 1000.0 * np.maximum(cos_lat, .02)
    dy = down * 1000.0
    du, east_known = derivative(east, 1, dx)
    # Rows run south. The meridional flux includes the length of a latitude
    # circle, which shrinks at the poles. A polar row never reads its opposite.
    dv, north_known = derivative(north * cos_lat, 0, dy)
    divergence = du - dv / np.maximum(cos_lat, .02)
    rate = np.maximum(-divergence * (86_400.0 * 100.0), 0.0)
    return np.where(active & (east_known | north_known), rate, np.nan).astype(np.float32)


# ---------------------------------------------------------------------------
# Icebergs
# ---------------------------------------------------------------------------

def calving_coast(year) -> np.ndarray:
    """Sea cells beside land ice: where icebergs are born."""
    ice = np.zeros(year.shape, dtype=bool)
    if "ice_thickness_m" in year.diagnostics:
        ice |= np.nan_to_num(year.diagnostics["ice_thickness_m"]) > 0.0
    if "ice_fraction" in year.diagnostics:
        ice |= np.nan_to_num(year.diagnostics["ice_fraction"]) >= CALVING_ICE_FRACTION
    ice &= year.land
    near = np.roll(ice, 1, axis=1) | np.roll(ice, -1, axis=1)
    near[1:] |= ice[:-1]
    near[:-1] |= ice[1:]
    return near & ~year.land


def melt_m_per_day(sea_c: float, freezing_c: float, wind_ms: float,
                   ice_cover: float) -> float:
    """How fast an iceberg's length shrinks, metres a day (Bigg et al.
    1997): wave erosion on both sides, damped by sea ice round it, and
    buoyant convection at its walls."""
    sea_state = 1.5 * math.sqrt(max(wind_ms, 0.0)) + 0.1 * max(wind_ms, 0.0)
    damping = 0.5 * (1.0 + math.cos(math.pi * min(max(ice_cover, 0.0), 1.0) ** 3))
    erosion = max(0.0, sea_state / 6.0 * (sea_c + 2.0) * damping)
    excess = max(0.0, sea_c - freezing_c)
    convection = 7.62e-3 * excess + 1.29e-3 * excess ** 2
    return 2.0 * (erosion + convection)


def sample_icebergs(year, clock, rng: np.random.Generator) -> List[Dict[str, Any]]:
    """One seeded year of icebergs: born on the calving coast through the
    melt season, carried by the current and the wind, melting as they go."""
    from .weather_events import _area_weights, _cell_of, _latlon_of, _value_at
    coast = calving_coast(year)
    if not coast.any():
        return []
    # Calving follows the warm season: weight each step by how mild the
    # calving coast is then.
    warmth = []
    from .weather_year import blended_field
    for k in range(CYCLE_STEPS):
        t = blended_field(year, "temperature", k / CYCLE_STEPS)
        warmth.append(float(np.nanmean(np.where(coast, t, np.nan))))
    weights = np.exp((np.array(warmth) - max(warmth)) / 4.0)
    count = int(min(MAX_BERGS, rng.poisson(min(MAX_BERGS, 4.0 + coast.sum() / 6.0))))
    if count <= 0:
        return []
    area = _area_weights(year)
    mass = (coast * area).ravel()
    cells = rng.choice(mass.size, size=count, p=mass / mass.sum())
    windows = rng.choice(CYCLE_STEPS, size=count, p=weights / weights.sum())
    seconds = float(year.orbit.get("day_length_hours") or 24.0) * 3600.0
    metres_per_degree = math.pi * float(year.radius_km or 6371.0) * 1000.0 / 180.0
    bergs = []
    for index in range(count):
        row, col = divmod(int(cells[index]), year.shape[1])
        lat, lon = _latlon_of(year, row, col)
        day = (clock.day_for_phase(windows[index] / CYCLE_STEPS)
               + rng.uniform(0.0, clock.year_days / CYCLE_STEPS)) % clock.year_days
        start = day
        length = float(np.exp(rng.uniform(*np.log(BERG_LENGTH_RANGE_M))))
        first = length
        track = []
        for _ in range(BERG_MAX_DAYS):
            row, col = _cell_of(year, lat, lon)
            if year.land[row, col] and track:
                break
            phase = clock.phase_for_day(day)
            track.append({"day": round(day % clock.year_days, 2), "lat": round(lat, 2),
                          "lon": round(lon, 2), "length_m": round(length)})
            u = _value_at(year, "wind_u", phase, row, col)
            v = _value_at(year, "wind_v", phase, row, col)
            east = BERG_WIND_SHARE * u
            north = BERG_WIND_SHARE * v
            if year.current_u is not None:
                east += CURRENT_MS_PER_UNIT * float(np.nan_to_num(year.current_u[row, col]))
                north += CURRENT_MS_PER_UNIT * float(np.nan_to_num(year.current_v[row, col]))
            sea_c = _value_at(year, "temperature", phase, row, col)
            length -= melt_m_per_day(sea_c, year.freezing_onset_c, math.hypot(u, v),
                                     concentration_at(year, phase, row, col))
            if length < BERG_GONE_M:
                break
            if year.sheet is not None:
                # Straight across a flat world's sheet, until it leaves it.
                moved = year.sheet.step(lat, lon, east * seconds / 1000.0, north * seconds / 1000.0)
                if moved is None:
                    break
                lat, lon = moved
                day += 1.0
                continue
            degrees = seconds / metres_per_degree
            lat = max(-89.5, min(89.5, lat + north * degrees))
            lon = ((lon + east * degrees / max(0.2, math.cos(math.radians(lat))) + 180.0)
                   % 360.0) - 180.0
            day += 1.0
        if len(track) < 2:
            continue
        bergs.append({"kind": "iceberg", "start_day": round(start % clock.year_days, 2),
                      "length_m": round(first), "track": track})
    return bergs
