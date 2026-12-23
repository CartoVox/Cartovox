"""A plausible year of storms, drawn from the saved climate with its own seed.

Phase one of the weather year plays the solved seasons. This draws one
particular year from them: where cyclones are born, where they go, where they
come ashore, and where winter fronts sweep the mid-latitude seas. Nothing here
is simulated anew; every storm is sampled from a climatology the world already
has, so the year is *plausible*, never *predicted*.

What is sampled, and from what:

* **Tropical cyclones** are born over storm-prone sea (``weather_year``'s
  index: warm enough to feed one, far enough from the equator to spin). Each
  day they ride three quarters of the solved near-surface wind plus the
  classic beta drift — poleward and westward — so they recurve where the
  westerlies take over, exactly as on Earth. They strengthen over warm sea,
  weaken over cold sea and die quickly over land.
* **Frontal storms** are born over mid-latitude sea in the windy season and
  ride the westerlies for a few days. They are the weather most coasts
  actually get; cyclones are the weather they fear.
* **Landfalls** are recorded where a track crosses from sea to land, with the
  wind at the time, the typical tidal range of that coast, the surge the
  storm raises there (world/storm_surge.py) and, where the tide is solved,
  that day's high water and the storm tide the two make together, because
  surge arriving on a spring high tide is the thing a harbour master plans
  around.
* **A year's character** comes from a variability dial: a seeded sea-surface
  offset and a little wander in every track, so two years from the same world
  differ the way real years do.

The weather seed is separate from the world seed. Re-rolling weather never
touches the world, and the same seed always gives the same year.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .orbit import EARTH_RADIUS_KM
from .ui_text import Joined, Text, unavailable_note
from .weather_year import (
    DEFAULT_STEPS, YearData, blended_field, date_label,
    load_year, normalise_steps, season_blend, step_date, storm_index,
)

WEATHER_EVENTS_SCHEMA_VERSION = 1

#: Expected tropical cyclones a year on a world whose annual mean storm-prone
#: sea share equals CYCLONE_REFERENCE_POTENTIAL. Earth sees about eighty; the
#: reference is the share measured on an Earth-like CartoVox recipe.
CYCLONE_BASE_COUNT = 80.0
CYCLONE_REFERENCE_POTENTIAL = 0.14

#: Frontal storms a year at the reference frontal potential; several a week
#: somewhere in each hemisphere's storm track. The reference is the
#: potential measured on Earth-like CartoVox worlds, re-measured when the
#: westerlies took Earth's strength (0.075 with the old, weaker winds;
#: docs/scientific-evidence/surface-wind-speeds-2026-10-16).
FRONTAL_BASE_COUNT = 220.0
FRONTAL_REFERENCE_POTENTIAL = 0.13

#: The counts above are Earth's: its area, its year. A storm is about the same
#: size on any world, so a small globe holds fewer of them and a large one
#: more, and a year of a few days sees fewer than a year of hundreds
#: (:func:`storm_room`). Past this many Earths' worth the listed year stops
#: growing: thousands of tracks would be drawn on one map.
STORM_ROOM_MOST = 4.0
EARTH_AREA_KM2 = 4.0 * math.pi * EARTH_RADIUS_KM ** 2
EARTH_YEAR_HOURS = 365.25 * 24.0
#: How far a storm travels, for the ones that reach a flat world with edges
#: from beyond them.
STORM_REACH_KM = 3000.0

#: Track physics, in metres a second and days.
STEERING_SHARE = 0.75
BETA_POLEWARD_MS = 4.0
BETA_WESTWARD_MS = 2.0
FRONTAL_STEERING_SHARE = 0.9
MAX_DEGREES_PER_DAY = 9.0
#: The same limit on a flat world, whose frame degrees are no fixed length.
MAX_KM_PER_DAY_ON_A_SHEET = 1000.0

#: Intensity, as peak sustained wind in metres a second.
CYCLONE_BIRTH_WIND = 18.0
CYCLONE_DEATH_WIND = 15.0
CYCLONE_GAIN_PER_DAY = 7.0
CYCLONE_CAP_WIND = 75.0
CYCLONE_COLD_LOSS_PER_DAY = 5.0
CYCLONE_LAND_LOSS_PER_DAY = 14.0
CYCLONE_MAX_DAYS = 21
CYCLONE_POLE_LIMIT_DEG = 66.0

FRONTAL_MIN_LATITUDE_DEG = 35.0
FRONTAL_MAX_LATITUDE_DEG = 66.0
FRONTAL_WIND_RANGE = (20.0, 36.0)
FRONTAL_DAYS_RANGE = (3, 8)

#: Saffir-Simpson-shaped bands on peak wind, metres a second.
CATEGORIES = (
    (33.0, "tropical storm"),
    (43.0, "category 1"),
    (50.0, "category 2"),
    (58.0, "category 3"),
    (70.0, "category 4"),
    (float("inf"), "category 5"),
)

#: How many times a year the genesis climatology is re-evaluated. Storms are
#: born at a random day inside one of these windows.
GENESIS_WINDOWS = 24

OPTION_LIMITS = {
    "frequency": (0.0, 4.0, 1.0),
    "intensity": (0.25, 3.0, 1.0),
    "variability": (0.0, 1.0, 0.5),
}


# ---------------------------------------------------------------------------
# Options and calendar
# ---------------------------------------------------------------------------

def normalise_option(name: str, value: Any) -> float:
    low, high, default = OPTION_LIMITS[name]
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(number) or number < low or number > high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}")
    return number


def normalise_seed(value: Any, fallback: int) -> int:
    if value is None or value == "":
        return int(fallback)
    try:
        seed = int(float(value))
    except (TypeError, ValueError) as exc:
        raise ValueError("seed must be a whole number") from exc
    if seed < 0 or seed > 2**31 - 1:
        raise ValueError("seed must be between 0 and 2147483647")
    return seed


class DayClock:
    """Converts between the solver's phase and the world's calendar day."""

    def __init__(self, year: YearData, samples: int = 720):
        self.year_days = float(year.orbit["year_length_days"])
        phases = np.linspace(0.0, 1.0, samples, endpoint=False)
        days = np.array([year.day_for_phase(p) for p in phases])
        # Unwrap so days rise monotonically with phase.
        unwrapped = days.copy()
        for index in range(1, samples):
            while unwrapped[index] < unwrapped[index - 1]:
                unwrapped[index] += self.year_days
        self._phases = np.concatenate([phases, [1.0]])
        self._days = np.concatenate([unwrapped, [unwrapped[0] + self.year_days]])
        self._origin = float(unwrapped[0])

    def phase_for_day(self, day: float) -> float:
        span = self.year_days
        target = self._origin + ((float(day) - self._origin) % span)
        return float(np.interp(target, self._days, self._phases)) % 1.0

    def day_for_phase(self, phase: float) -> float:
        return float(np.interp(float(phase) % 1.0, self._phases, self._days)) % self.year_days


# ---------------------------------------------------------------------------
# Sampling helpers
# ---------------------------------------------------------------------------

def _cell_of(year: YearData, lat: float, lon: float) -> Tuple[int, int]:
    height, width = year.shape
    row = int(min(height - 1, max(0, math.floor((90.0 - lat) / 180.0 * height))))
    col = int(math.floor(((lon + 180.0) % 360.0) / 360.0 * width)) % width
    return row, col


def _latlon_of(year: YearData, row: int, col: int) -> Tuple[float, float]:
    height, width = year.shape
    lat = 90.0 - (row + 0.5) / height * 180.0
    lon = (col + 0.5) / width * 360.0 - 180.0
    return lat, lon


def spin_latitude_at(year: YearData, lat: float, row: int) -> float:
    """The latitude that says how a storm turns at a place: its own on a
    globe, its row's spin latitude on a flat world (world/flat_climate.py)."""
    return float(lat) if year.sheet is None else float(year.latitude_deg[row])


def _value_at(year: YearData, field: str, phase: float, row: int, col: int
              ) -> float:
    low, high, weight = season_blend(len(year.seasons), phase)
    a = float(year.frames[year.seasons[low]][field][row, col])
    if weight <= 1e-9:
        return a
    b = float(year.frames[year.seasons[high]][field][row, col])
    return (1.0 - weight) * a + weight * b


def _area_weights(year: YearData) -> np.ndarray:
    across, _down = year.cells_km()
    return np.repeat((across / across.max())[:, None], year.shape[1], axis=1)


def frontal_potential(year: YearData, phase: float, sea_offset: float = 0.0
                      ) -> np.ndarray:
    """Windy mid-latitude sea, where fronts are born."""
    del sea_offset
    speed = np.hypot(blended_field(year, "wind_u", phase),
                     blended_field(year, "wind_v", phase))
    pressure = blended_field(year, "pressure", phase)
    latitude = np.abs(year.latitude_deg)[:, None]
    band = np.clip((latitude - FRONTAL_MIN_LATITUDE_DEG) / 8.0, 0.0, 1.0) * \
        np.clip((FRONTAL_MAX_LATITUDE_DEG - latitude) / 8.0, 0.0, 1.0)
    windy = np.clip(speed / 12.0, 0.0, 1.5)
    lows = np.clip(1.0 - pressure / 12.0, 0.5, 1.6)
    potential = band * windy * lows
    return np.where(year.land, 0.0, potential).astype(np.float32)


def cyclone_potential(year: YearData, phase: float, sea_offset: float = 0.0
                      ) -> np.ndarray:
    temperature = blended_field(year, "temperature", phase) + sea_offset
    return storm_index(year, temperature)


def storm_fuel(temperature_c: float, latitude_deg: float, shift_c: float = 0.0) -> float:
    """The storm-prone-sea index for one sea cell, as ``storm_index`` scores
    it; ``shift_c`` is the year's ``storm_shift_c``."""
    from .weather_year import (
        STORM_FADE_LATITUDE_DEG, STORM_FULL_LATITUDE_DEG, STORM_MAX_LATITUDE_DEG,
        STORM_MIN_LATITUDE_DEG, STORM_SEA_TEMPERATURE_C,
        STORM_SEA_TEMPERATURE_FULL_C,
    )
    warmth = min(1.0, max(0.0, (temperature_c - shift_c - STORM_SEA_TEMPERATURE_C)
                          / (STORM_SEA_TEMPERATURE_FULL_C - STORM_SEA_TEMPERATURE_C)))
    latitude = abs(latitude_deg)
    spin = min(1.0, max(0.0, (latitude - STORM_MIN_LATITUDE_DEG)
                        / (STORM_FULL_LATITUDE_DEG - STORM_MIN_LATITUDE_DEG)))
    reach = min(1.0, max(0.0, (STORM_MAX_LATITUDE_DEG - latitude)
                         / (STORM_MAX_LATITUDE_DEG - STORM_FADE_LATITUDE_DEG)))
    return warmth * spin * reach


def category_for(wind: float) -> str:
    for ceiling, label in CATEGORIES:
        if wind < ceiling:
            return label
    return CATEGORIES[-1][1]


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def _storm_families(world_dir: str, specs) -> List[str]:
    """The tongues the world names in, never one its brief forbade: every
    family in the catalogue used to name its storms. Read with the world's
    tongues installed."""
    from .lexicon import _names, spoken_families
    from .names import family_order
    known = set(family_order())
    return ([key for key in spoken_families(_names(world_dir)) if key in known]
            or list(specs) or list(family_order()))


def storm_families(world_dir: str) -> Optional[List[str]]:
    """The tongue families this world's storms are named in, or None when
    they cannot be read (the namer then reads them itself)."""
    try:
        from .names import installed_tongues
        from .tongues import specs_from_world_dir
        specs = specs_from_world_dir(world_dir)
        with installed_tongues(specs):
            return _storm_families(world_dir, specs)
    except Exception:  # noqa: BLE001 - names are flavour, never a failure
        return None


class StormNamer:
    """Storm names in the world's own tongues, falling back to plain counts."""

    def __init__(self, world_dir: str, seed: int, families: Optional[List[str]] = None):
        """``families`` are this world's ``storm_families``, when the caller
        read them first (reading them parses the whole world summary)."""
        self.seed = int(seed)
        self.rng = np.random.default_rng(self.seed * 7919 + 13)
        self._languages: List[Any] = []
        self._token = None
        self._seen: set = set()
        try:
            from .names import Language, install_tongues
            from .tongues import specs_from_world_dir
            specs = specs_from_world_dir(world_dir)
            self._token = install_tongues(specs)
            keys = families if families is not None else _storm_families(world_dir, specs)
            self._languages = [Language(key, self.seed + index * 101)
                               for index, key in enumerate(keys[:6])]
        except Exception:  # noqa: BLE001 - names are flavour, never a failure
            self._languages = []

    def close(self) -> None:
        if self._token is not None:
            try:
                from .names import uninstall_tongues
                uninstall_tongues(self._token)
            except Exception:  # noqa: BLE001
                pass
            self._token = None

    def name(self, index: int) -> str:
        return self.compose_name(index, "sea") or f"Storm {index + 1}"

    def compose_name(self, index: int, kind: str) -> Optional[str]:
        """A new name of ``kind`` in the world's tongues, taking them in
        turn; None when the world has none to name in."""
        if self._languages:
            language = self._languages[index % len(self._languages)]
            for _attempt in range(6):
                try:
                    made = language.compose(self.rng, kind)
                    stem = str(made.get("stem") or "").strip()
                except Exception:  # noqa: BLE001
                    break
                if stem and stem.lower() not in self._seen:
                    self._seen.add(stem.lower())
                    return stem[:1].upper() + stem[1:]
        return None


# ---------------------------------------------------------------------------
# The year
# ---------------------------------------------------------------------------

def _sample_cell(rng: np.random.Generator, potential: np.ndarray,
                 weights: np.ndarray) -> Optional[Tuple[int, int]]:
    mass = (potential * weights).ravel()
    total = float(mass.sum())
    if total <= 0.0:
        return None
    index = int(rng.choice(mass.size, p=mass / total))
    return divmod(index, potential.shape[1])


def _advance(year: YearData, clock: DayClock, lat: float, lon: float,
             day: float, steering_share: float, beta: bool,
             wander: float, rng: np.random.Generator, spin: float = 1.0
             ) -> Optional[Tuple[float, float]]:
    """Where a storm stands a day later, or None once it has left a flat
    world by an edge that does not join another."""
    row, col = _cell_of(year, lat, lon)
    phase = clock.phase_for_day(day)
    u = steering_share * _value_at(year, "wind_u", phase, row, col)
    v = steering_share * _value_at(year, "wind_v", phase, row, col)
    if beta:
        v += BETA_POLEWARD_MS * (1.0 if spin_latitude_at(year, lat, row) >= 0 else -1.0)
        # Beta drift is westward because the planetary vorticity gradient
        # points the way it does on a prograde rotator; a retrograde world
        # carries the opposite sign and its cyclones drift east.
        u -= spin * BETA_WESTWARD_MS
    if wander > 0:
        u += float(rng.normal(0.0, wander))
        v += float(rng.normal(0.0, wander))
    # This world's day and degree, not Earth's: a 26-hour day and a 6,100 km
    # radius move a storm 11.5% further a day than Earth's numbers allow.
    seconds_per_day = float(year.orbit.get("day_length_hours") or 24.0) * 3600.0
    if year.sheet is not None:
        # Straight across a flat world's sheet, in its own km.
        reach = MAX_KM_PER_DAY_ON_A_SHEET
        return year.sheet.step(lat, lon, *(max(-reach, min(reach, speed * seconds_per_day / 1000.0))
                                           for speed in (u, v)))
    metres_per_degree = math.pi * float(year.radius_km or 6371.0) * 1000.0 / 180.0
    degrees = seconds_per_day / metres_per_degree
    dlat = max(-MAX_DEGREES_PER_DAY, min(MAX_DEGREES_PER_DAY, v * degrees))
    cos_lat = max(0.2, math.cos(math.radians(lat)))
    dlon = max(-MAX_DEGREES_PER_DAY, min(MAX_DEGREES_PER_DAY, u * degrees / cos_lat))
    new_lat = max(-89.5, min(89.5, lat + dlat))
    new_lon = ((lon + dlon + 180.0) % 360.0) - 180.0
    return new_lat, new_lon


def _tide_near(year: YearData, row: int, col: int, radius: int = 2) -> float:
    if year.coastal_tide_m is None:
        return 0.0
    height, width = year.shape
    rows = slice(max(0, row - radius), min(height, row + radius + 1))
    cols = [(col + d) % width for d in range(-radius, radius + 1)]
    patch = year.coastal_tide_m[rows][:, cols]
    return float(patch.max()) if patch.size else 0.0


def _trace_cyclone(year: YearData, clock: DayClock, rng: np.random.Generator,
                   start_lat: float, start_lon: float, start_day: float,
                   intensity: float, sea_offset: float, wander: float,
                   spin: float = 1.0) -> Dict[str, Any]:
    lat, lon, day = start_lat, start_lon, start_day
    wind = CYCLONE_BIRTH_WIND
    cap = CYCLONE_CAP_WIND * math.sqrt(intensity)
    track: List[Dict[str, Any]] = []
    landfalls: List[Dict[str, Any]] = []
    was_land = False
    peak = wind
    for _step in range(CYCLONE_MAX_DAYS):
        row, col = _cell_of(year, lat, lon)
        on_land = bool(year.land[row, col])
        track.append({"day": round(day % clock.year_days, 2),
                      "lat": round(lat, 2), "lon": round(lon, 2),
                      "wind": round(wind, 1), "land": on_land})
        if on_land and not was_land and wind >= CYCLONE_BIRTH_WIND:
            landfalls.append({
                "day": round(day % clock.year_days, 2),
                "lat": round(lat, 2), "lon": round(lon, 2),
                "wind": round(wind, 1), "category": category_for(wind),
                "tide_range_m": round(_tide_near(year, row, col), 1),
                "surge_scale": round(max(0.0, (wind - CYCLONE_BIRTH_WIND) / 10.0), 2),
            })
        was_land = on_land
        phase = clock.phase_for_day(day)
        if on_land:
            wind -= CYCLONE_LAND_LOSS_PER_DAY
        else:
            temperature = _value_at(year, "temperature", phase, row, col) + sea_offset
            fuel = storm_fuel(temperature, spin_latitude_at(year, lat, row), year.storm_shift_c)
            if fuel > 0:
                wind = min(cap, wind + CYCLONE_GAIN_PER_DAY * fuel * intensity)
            else:
                wind -= CYCLONE_COLD_LOSS_PER_DAY
        peak = max(peak, wind)
        if wind < CYCLONE_DEATH_WIND or abs(spin_latitude_at(year, lat, row)) > CYCLONE_POLE_LIMIT_DEG:
            break
        moved = _advance(year, clock, lat, lon, day, STEERING_SHARE, True,
                         wander, rng, spin)
        if moved is None:
            break
        lat, lon = moved
        day += 1.0
    return {"track": track, "landfalls": landfalls, "peak_wind": round(peak, 1)}


def _trace_frontal(year: YearData, clock: DayClock, rng: np.random.Generator,
                   start_lat: float, start_lon: float, start_day: float,
                   intensity: float, wander: float) -> Dict[str, Any]:
    lat, lon, day = start_lat, start_lon, start_day
    days = int(rng.integers(FRONTAL_DAYS_RANGE[0], FRONTAL_DAYS_RANGE[1] + 1))
    peak = float(rng.uniform(*FRONTAL_WIND_RANGE)) * math.sqrt(intensity)
    track: List[Dict[str, Any]] = []
    landfalls: List[Dict[str, Any]] = []
    was_land = False
    for index in range(days):
        row, col = _cell_of(year, lat, lon)
        on_land = bool(year.land[row, col])
        # A front builds for its first half and fades through its second.
        shape = math.sin(math.pi * (index + 0.5) / days)
        wind = max(12.0, peak * (0.55 + 0.45 * shape))
        track.append({"day": round(day % clock.year_days, 2),
                      "lat": round(lat, 2), "lon": round(lon, 2),
                      "wind": round(wind, 1), "land": on_land})
        if on_land and not was_land:
            landfalls.append({
                "day": round(day % clock.year_days, 2),
                "lat": round(lat, 2), "lon": round(lon, 2),
                "wind": round(wind, 1), "category": "gale",
                "tide_range_m": round(_tide_near(year, row, col), 1),
                "surge_scale": round(max(0.0, (wind - 20.0) / 15.0), 2),
            })
        was_land = on_land
        moved = _advance(year, clock, lat, lon, day, FRONTAL_STEERING_SHARE,
                         False, wander, rng)
        if moved is None:
            break
        lat, lon = moved
        day += 1.0
    return {"track": track, "landfalls": landfalls, "peak_wind": round(peak, 1)}


def _genesis_potential(year: YearData, kind: str, phase: float, sea_offset: float
                       ) -> np.ndarray:
    potential = cyclone_potential if kind == "cyclone" else frontal_potential
    return potential(year, phase, sea_offset)


def _genesis_windows(year: YearData, clock: DayClock, sea_offset: float,
                     weights: np.ndarray) -> List[Dict[str, Any]]:
    """The year's genesis windows and their shares of storm potential.

    The potential maps themselves are not kept: a whole year of them is
    tens of megabytes, and a birth redraws only its own window's map
    (``_genesis_potential``), the same numbers.
    """
    windows = []
    total_weight = float(weights.sum())
    for index in range(GENESIS_WINDOWS):
        phase = index / GENESIS_WINDOWS
        cyclone = cyclone_potential(year, phase, sea_offset)
        frontal = frontal_potential(year, phase, sea_offset)
        windows.append({
            "phase": phase,
            "day_start": clock.day_for_phase(phase),
            "day_end": clock.day_for_phase((index + 1) / GENESIS_WINDOWS),
            "cyclone_share": float((cyclone * weights).sum() / total_weight),
            "frontal_share": float((frontal * weights).sum() / total_weight),
        })
    return windows


def _window_days(window: Dict[str, Any], year_days: float) -> float:
    return (window["day_end"] - window["day_start"]) % year_days or year_days


def storm_room(year: YearData) -> float:
    """How many of Earth's years of storms this world's year has room for.

    Its area against Earth's, times its year's length in hours against
    Earth's. A flat world with edges also meets the storms born beyond them:
    a track of length L crosses a sheet of area A and rim P as often as one
    born on A + P * L / pi."""
    across, down = year.cells_km()
    area = float(across.sum()) * year.shape[1] * float(down)
    if year.sheet is not None:
        rim = 2.0 * ((0.0 if year.sheet.wraps else year.sheet.height_km)
                     + (0.0 if year.sheet.wraps_y else year.sheet.width_km))
        area += rim * STORM_REACH_KM / math.pi
    hours = float(year.orbit["year_length_days"]) * float(year.orbit["day_length_hours"])
    return area / EARTH_AREA_KM2 * hours / EARTH_YEAR_HOURS


def _expected_counts(windows: List[Dict[str, Any]], year_days: float,
                     frequency: float, room: float = 1.0) -> Tuple[float, float, float, float]:
    """Expected storms this year, and the annual mean potentials behind them.

    ``room`` is :func:`storm_room`'s, held to what a reader will draw."""
    frequency = frequency * room
    cyclone_mean = sum(w["cyclone_share"] * _window_days(w, year_days)
                       for w in windows) / year_days
    frontal_mean = sum(w["frontal_share"] * _window_days(w, year_days)
                       for w in windows) / year_days
    cyclones = frequency * CYCLONE_BASE_COUNT * cyclone_mean / CYCLONE_REFERENCE_POTENTIAL
    fronts = frequency * FRONTAL_BASE_COUNT * frontal_mean / FRONTAL_REFERENCE_POTENTIAL
    return cyclones, fronts, cyclone_mean, frontal_mean


def weather_events(world_dir: str, seed: Any = None, steps: Any = DEFAULT_STEPS,
                   frequency: Any = None, intensity: Any = None,
                   variability: Any = None, *, revision: str | None = None,
                   storms_only: bool = False) -> Dict[str, Any]:
    """One seeded year of storms for a saved world.

    Anything left blank is taken from the world's saved weather sheet, when
    one exists; anything stated wins. ``storms_only`` reads the storms and
    their gusts alone, for readers that meet nothing else (the Satellite
    look's clouds, battles, scenes): the year's heatwaves, cold snaps,
    vortex, ice and blooms are neither drawn nor returned.
    """
    count = normalise_steps(steps)
    from .weather_year import _source_stamp, assert_year_current
    initial_stamp = _source_stamp(world_dir)
    from .weather_sheet import resolve_weather_options
    resolved = resolve_weather_options(
        world_dir, seed=seed, frequency=frequency, intensity=intensity,
        variability=variability)
    seed, frequency, intensity, variability = (
        resolved["seed"], resolved["frequency"], resolved["intensity"],
        resolved["variability"])
    frequency_value = normalise_option("frequency", frequency)
    intensity_value = normalise_option("intensity", intensity)
    variability_value = normalise_option("variability", variability)
    # The storms' tongues are read before the year: reading them parses the
    # whole world summary, and the year's frames need not be held meanwhile.
    families = storm_families(world_dir)
    try:
        year = load_year(world_dir, revision=revision)
    except LookupError as exc:
        return {"schema_version": WEATHER_EVENTS_SCHEMA_VERSION,
                "available": False, **unavailable_note(exc)}

    if initial_stamp != year.source_stamp:
        raise ValueError("Saved weather inputs changed while reading; reopen Weather Year to refresh")
    world_seed = year.world_seed
    spin = year.rotation_sign
    seed_value = normalise_seed(seed, world_seed)

    rng = np.random.default_rng(seed_value)
    clock = DayClock(year)
    year_days = clock.year_days
    weights = _area_weights(year)

    # The year's character: a seeded sea-surface offset and track wander.
    sea_offset = float(variability_value * rng.normal(0.0, 1.5))
    wander = float(variability_value * 1.2)

    windows = _genesis_windows(year, clock, sea_offset, weights)
    room = storm_room(year)
    expected_cyclones, expected_fronts, cyclone_mean, frontal_mean = \
        _expected_counts(windows, year_days, frequency_value,
                         min(room, STORM_ROOM_MOST))
    cyclone_count = int(rng.poisson(expected_cyclones)) if expected_cyclones > 0 else 0
    frontal_count = int(rng.poisson(expected_fronts)) if expected_fronts > 0 else 0

    def births(kind: str, total: int) -> List[Tuple[float, Tuple[int, int]]]:
        shares = np.array([w[f"{kind}_share"] * _window_days(w, year_days)
                           for w in windows], dtype=float)
        if total <= 0 or shares.sum() <= 0:
            return []
        picks = rng.choice(len(windows), size=total, p=shares / shares.sum())
        out = []
        drawn = None
        for index in sorted(int(p) for p in picks):
            window = windows[index]
            # The picks are sorted, so each window's map is drawn once.
            if drawn is None or drawn[0] != index:
                drawn = (index, _genesis_potential(year, kind, window["phase"], sea_offset))
            # Squared, so births favour the well-fuelled heart of the band
            # over its edges.
            cell = _sample_cell(rng, drawn[1] ** 2, weights)
            if cell is None:
                continue
            day = (window["day_start"] + rng.uniform(0.0, _window_days(window, year_days))) % year_days
            out.append((float(day), cell))
        return sorted(out, key=lambda item: item[0])

    namer = StormNamer(world_dir, seed_value, families)
    events: List[Dict[str, Any]] = []
    try:
        for day, (row, col) in births("cyclone", cyclone_count):
            lat, lon = _latlon_of(year, row, col)
            traced = _trace_cyclone(year, clock, rng, lat, lon, day,
                                    intensity_value, sea_offset, wander, spin)
            events.append({"kind": "cyclone", "name": namer.name(len(events)),
                           "start_day": round(day, 2), **traced})
        for day, (row, col) in births("frontal", frontal_count):
            lat, lon = _latlon_of(year, row, col)
            traced = _trace_frontal(year, clock, rng, lat, lon, day,
                                    intensity_value, wander)
            events.append({"kind": "frontal", "name": None,
                           "start_day": round(day, 2), **traced})
    finally:
        namer.close()

    dates = [step_date(year, step, count) for step in range(count)]
    step_days = [row["day_of_year"] for row in dates]
    _add_gusts(year, events)
    from .storm_surge import add_surges
    add_surges(world_dir, year, events)
    for index, event in enumerate(events):
        event["id"] = f"{event['kind']}-{index + 1}"
        event["end_day"] = event["track"][-1]["day"] if event["track"] else event["start_day"]
        event["days"] = len(event["track"])
        event["category"] = (category_for(event["peak_wind"])
                             if event["kind"] == "cyclone" else "gale")
        event["genesis"] = {"lat": event["track"][0]["lat"],
                            "lon": event["track"][0]["lon"]} if event["track"] else None
        event["steps"] = _active_steps(event, step_days, year_days)
        event["date"] = _date_label(year, clock, event["start_day"])
        event["i18n"] = {"date": event["date"].message()}

    events.sort(key=lambda row: row["start_day"])
    cyclones = [e for e in events if e["kind"] == "cyclone"]
    fronts = [e for e in events if e["kind"] == "frontal"]
    landfalls = [lf for e in events for lf in e["landfalls"]]
    strongest = max(cyclones, key=lambda e: e["peak_wind"], default=None)

    extras = {}
    if not storms_only:
        extras["extremes"] = _extremes(year, clock, seed_value, variability_value, dates,
                                       step_days, year_days)
        sea = _sea_events(year, clock, seed_value, dates, step_days, year_days)
        extras.update(ice=sea["ice"], blooms=sea["blooms"])
    assert_year_current(year)
    note = Text("A plausible year from weather seed {seed}; not a forecast.", seed=seed_value)
    if room > STORM_ROOM_MOST:
        note = Joined([note, Text(
            "So large a world has more storms than a year can list: about one in {count} is drawn.",
            count=max(2, round(room / STORM_ROOM_MOST)))])
    return {
        "schema_version": WEATHER_EVENTS_SCHEMA_VERSION,
        "available": True,
        "climate_revision": year.source_revision,
        "seed": seed_value,
        "world_seed": world_seed,
        "sheet_saved": resolved["sheet_saved"],
        "steps": count,
        "options": {"frequency": frequency_value, "intensity": intensity_value,
                    "variability": variability_value},
        "limits": {name: {"min": low, "max": high, "default": default}
                   for name, (low, high, default) in OPTION_LIMITS.items()},
        "character": {
            "sea_offset_c": round(sea_offset, 2),
            "track_wander_ms": round(wander, 2),
            "cyclone_potential": round(cyclone_mean, 4),
            "frontal_potential": round(frontal_mean, 4),
            "expected_cyclones": round(expected_cyclones, 1),
            "expected_frontal": round(expected_fronts, 1),
        },
        "summary": {
            "cyclones": len(cyclones),
            "frontal": len(fronts),
            "landfalls": len(landfalls),
            "cyclone_landfalls": sum(len(e["landfalls"]) for e in cyclones),
            "strongest": ({"id": strongest["id"], "name": strongest["name"],
                           "peak_wind": strongest["peak_wind"],
                           "category": strongest["category"]}
                          if strongest else None),
        },
        "events": events,
        **extras,
        "note": note,
        "i18n": {"note": note.message()},
    }


def _add_gusts(year: YearData, events: List[Dict[str, Any]]) -> None:
    """Each storm day's gust where it stands, and each storm's and
    landfall's strongest: sustained wind times the place's gust factor."""
    from .weather_extremes import gust_at
    for event in events:
        peak = 0.0
        for point in event["track"]:
            row, col = _cell_of(year, point["lat"], point["lon"])
            point["gust"] = round(gust_at(year, row, col, point["wind"]), 1)
            peak = max(peak, point["gust"])
        for landfall in event["landfalls"]:
            row, col = _cell_of(year, landfall["lat"], landfall["lon"])
            landfall["gust"] = round(gust_at(year, row, col, landfall["wind"]), 1)
        event["peak_gust"] = round(peak, 1)


def _extremes(year: YearData, clock: DayClock, seed: int, variability: float,
              dates: List[Dict[str, Any]], step_days: List[float], year_days: float
              ) -> Dict[str, Any]:
    """This year's heatwaves, cold snaps and polar-vortex weakenings, on
    their dates, with the vortex through the year (world/weather_extremes.py)."""
    from .weather_extremes import (
        EXTREMES_SCHEMA_VERSION, note_for, reading_grid, sample_extremes, vortex_steps,
    )
    drawn = sample_extremes(year, clock, seed, variability)
    note = note_for(year)
    for event in drawn["events"] + drawn["weakenings"]:
        event["steps"] = steps_alive(event["start_day"], event["days"], step_days, year_days)
        event["date"] = _date_label(year, clock, event["start_day"])
        event["i18n"] = {"date": event["date"].message()}
    heat = [e for e in drawn["events"] if e["kind"] == "heatwave"]
    cold = [e for e in drawn["events"] if e["kind"] == "cold_snap"]
    hottest = max(heat, key=lambda e: e["peak_c"], default=None)
    coldest = min(cold, key=lambda e: e["low_c"], default=None)
    return {
        "schema_version": EXTREMES_SCHEMA_VERSION,
        "events": drawn["events"],
        "weakenings": drawn["weakenings"],
        "vortex": vortex_steps(year, clock, dates, drawn["weakenings"]),
        "summary": {
            "heatwaves": len(heat), "cold_snaps": len(cold),
            "weakenings": len(drawn["weakenings"]),
            "major_warmings": sum(1 for e in drawn["weakenings"] if e["major"]),
            "hottest": ({"id": hottest["id"], "peak_c": hottest["peak_c"], "days": hottest["days"]}
                        if hottest else None),
            "coldest": ({"id": coldest["id"], "low_c": coldest["low_c"], "days": coldest["days"]}
                        if coldest else None),
            "warmth": drawn["character"],
        },
        "grid": reading_grid(year),
        "note": note,
        "i18n": {"note": note.message()},
    }


def _sea_events(year: YearData, clock: DayClock, seed: int, dates: List[Dict[str, Any]],
                step_days: List[float], year_days: float) -> Dict[str, Any]:
    """This year's icebergs and plankton blooms, with the sea ice's extent
    at each step (world/sea_ice_year.py, world/ocean_blooms.py). Drawn from a
    generator of their own, so the storms of a seed stay as they were."""
    from .ocean_blooms import sample_blooms
    from .sea_ice_year import extent_km2, sample_icebergs
    rng = np.random.default_rng([seed, 7151])
    bergs = sample_icebergs(year, clock, rng)
    for index, berg in enumerate(bergs):
        berg["id"] = f"iceberg-{index + 1}"
        berg["days"] = len(berg["track"])
        berg["end_day"] = berg["track"][-1]["day"]
        berg["steps"] = steps_alive(berg["start_day"], berg["days"], step_days, year_days)
        berg["date"] = _date_label(year, clock, berg["start_day"])
        berg["i18n"] = {"date": berg["date"].message()}
    blooms = sample_blooms(year, clock, rng)
    for index, bloom in enumerate(blooms):
        bloom["id"] = f"bloom-{index + 1}"
        bloom["steps"] = steps_alive(bloom["start_day"], bloom["days"], step_days, year_days)
        bloom["date"] = _date_label(year, clock, bloom["start_day"])
        bloom["i18n"] = {"date": bloom["date"].message()}
    extent = [{"step": row["index"], **extent_km2(year, row["phase"])} for row in dates]
    return {
        "ice": {
            "icebergs": bergs,
            "extent": extent,
            "summary": {
                "icebergs": len(bergs),
                "longest_drift_days": max((b["days"] for b in bergs), default=0),
                "north_max_km2": max((row["north_km2"] for row in extent), default=0.0),
                "north_min_km2": min((row["north_km2"] for row in extent), default=0.0),
                "south_max_km2": max((row["south_km2"] for row in extent), default=0.0),
                "south_min_km2": min((row["south_km2"] for row in extent), default=0.0),
            },
        },
        "blooms": {
            "events": blooms,
            "summary": {"blooms": len(blooms),
                        "toxic": sum(1 for b in blooms if b["toxic"])},
        },
    }


def _active_steps(event: Dict[str, Any], step_days: List[float],
                  year_days: float) -> List[int]:
    """Which scrubber steps this storm is alive in."""
    if not event["track"]:
        return []
    return steps_alive(event["start_day"], len(event["track"]), step_days, year_days)


def steps_alive(start: float, days: float, step_days: List[float],
                year_days: float) -> List[int]:
    """Which scrubber steps an event of ``days`` from ``start`` is alive in."""
    length = max(1.0, float(days))
    count = len(step_days)
    active = []
    for index, day_start in enumerate(step_days):
        day_end = step_days[(index + 1) % count]
        window = (day_end - day_start) % year_days or year_days
        # Shift so the window starts at day zero; the storm covers
        # [offset, offset + length) on the circle of the year.
        offset = (start - day_start) % year_days
        if offset < window or offset + length > year_days:
            active.append(index)
    return active


def _date_label(year: YearData, clock: DayClock, day: float) -> str:
    from .calendar import date_for_day
    return date_label(day, date_for_day(year.calendar, round(day, 3)))
