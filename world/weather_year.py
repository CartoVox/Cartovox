"""A year of weather, read from the saved climate rather than re-simulated.

The climate solver already keeps the year: four solved seasons of temperature,
pressure anomaly, wind and rainfall at half resolution, an annual ocean
circulation, and a typical tidal range for every coast. What an author could
not do was watch them move. This module turns those saved fields into the
frames of a world-wide weather map — a radar loop for a planet — without
touching ``world_data.npz`` or solving anything new.

What is derived, and how honestly:

* **Steps through the year** interpolate between the solved seasons in solar
  longitude, then land on a calendar day through the world's own orbit. A
  step between two seasons is a blend of two real solved moments, not a
  fifth solved one, and the index says so.
* **Wind and currents** are the saved vector fields, thinned for drawing.
* **The ice edge** is the 15% cover line of sea ice grown and melted through
  the year from the saved temperatures (world/sea_ice_year.py), so it lags the
  cold; the ice drifts with the wind and the currents, and icebergs calve
  from land ice in the seeded year (world/weather_events.py).
* **Storm-prone sea** is a climatology, not a storm: sea warm enough to feed
  a cyclone, far enough from the equator for one to spin, scored 0 to 1.
  Where such storms would go is phase two's job.
* **Tidal range** does not change through the year here, because the saved
  field is a typical range, not a tide table.
* **Humidity** is the saved column moisture over the solver's own saturation
  at that step's temperature. A world that did not keep its moisture has no
  humidity layer.
* **Snowpack** is the saved end-of-year snow-water store. It does not move
  with the step.
* **Sea temperature** is the saved seasonal temperature over the sea. The
  pointer also reads the saved circulation anomaly; that anomaly is already
  inside the temperature, so it is not added again.
* **Cloud cover** is a diagnostic: Sundqvist's cover from that humidity when
  the moisture was saved, otherwise the cover that belongs to the rain rate.
  It is not a cloud-kind forecast.
* **The overturning limb** is the climate model's latitude profile, in
  Sverdrups, from the saved westerlies. It is not a measured deep current.

Everything here is a read-only view of a saved world, like ``dynamic_maps``.
"""

from __future__ import annotations

import functools
import io
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .ui_text import Joined, Text, messages, unavailable_note
# PHASE_ZERO_SOLAR_LONGITUDE_DEG: the climate solver counts the year from
# northern midwinter; the calendar counts it from the northern spring equinox.
from .orbit import PHASE_ZERO_SOLAR_LONGITUDE_DEG, fixed_orbital_state

WEATHER_YEAR_SCHEMA_VERSION = 1
WEATHER_READING_VERSION = 7

DEFAULT_STEPS = 12
MAX_STEPS = 48
MIN_STEPS = 4

DEFAULT_VECTOR_COLUMNS = 144
MAX_VECTOR_COLUMNS = 360

#: Sea surface warm enough to sustain a tropical cyclone, and the latitudes
#: between which one can both spin up and stay over warm water.
STORM_SEA_TEMPERATURE_C = 26.0
STORM_SEA_TEMPERATURE_FULL_C = 29.0
#: Those sea temperatures are Earth's. The warmth deep convection needs
#: rises and falls with the tropics' mean under a forced change of climate
#: (Johnson & Xie 2010), so a cyclone keys on sea warm for its own climate
#: (relative SST; Vecchi & Soden 2007), not on Earth's 26 °C: a world whose
#: star, air, greenhouse or ice target warms or cools every place by some
#: degrees moves the threshold by as many (``storm_warmth_shift_c``). Earth's
#: settings shift it by exactly 0. Typed in from a fainter star, 4.5 °C
#: cooler tropics used to give no cyclones at all.
STORM_SHIFT_TERMS = ("radiative_temperature_offset_c", "pressure_temperature_offset_c",
                     "greenhouse_temperature_offset_c", "ice_target_temperature_offset_c")
STORM_MIN_LATITUDE_DEG = 5.0
STORM_FULL_LATITUDE_DEG = 12.0
STORM_FADE_LATITUDE_DEG = 30.0
STORM_MAX_LATITUDE_DEG = 40.0

SEASON_FIELDS = ("temperature", "pressure", "wind_u", "wind_v", "precip_raw")

#: The scalar layers a frame can show. ``covers`` says where the colour is
#: painted: everywhere, over sea only, or over the shelf seas where the tide
#: model found a range.
LAYERS: Dict[str, Dict[str, Any]] = {
    "rain": {"label": Text("Rainfall"), "unit": "rel", "covers": "all",
             "moves": True,
             "note": Text("Season-relative rainfall, brightest where the most "
                          "falls in that part of the year.")},
    "temperature": {"label": Text("Temperature"), "unit": "C", "covers": "all",
                    "moves": True,
                    "note": Text("Surface air temperature for that step of the "
                                 "year.")},
    "pressure": {"label": Text("Pressure anomaly"), "unit": "hPa", "covers": "all",
                 "moves": True,
                 "note": Text("Modeled sea-level pressure departures in hPa, with isobars "
                              "every few hPa and H and L over the highs and lows; these "
                              "are not absolute surface-pressure readings.")},
    "wind": {"label": Text("Wind speed"), "unit": "m/s", "covers": "all",
             "moves": True,
             "note": Text("Near-surface wind speed. Turn on the wind particles to "
                          "see direction.")},
    "storm": {"label": Text("Storm-prone sea"), "unit": "index", "covers": "sea",
              "moves": True,
              "note": Text("Sea warm enough to feed a cyclone and far enough "
                           "from the equator for one to spin. A climatology, "
                           "not a storm.")},
    "tide": {"label": Text("Tidal range"), "unit": "m", "covers": "shelf",
             "moves": False,
             "note": Text("Typical range between low and high tide along each "
                          "coast. It does not change with the step.")},
    "sea_level": {"label": Text("Sea level (tide)"), "unit": "m", "covers": "sea",
                  "moves": True, "hourly": True,
                  "note": Text("The tide's height above mean sea level at the chosen "
                               "hour, solved on this world's sea floor from its own "
                               "moons and star. Storm surge is not included.")},
    # Weather by the day (world/weather_synoptic.py): the half hour nearest
    # the chosen hour of the step's day.
    "day_radar": {"label": Text("Radar by the hour"), "unit": "mm/h", "covers": "wet",
                  "moves": True, "hourly": True, "group": "day",
                  "note": Text("Rain and snow falling at the chosen hour, from the day's "
                               "weather run every half hour around this world's saved "
                               "climate and its seeded storms. Snow is drawn pale; blue "
                               "lines are cold fronts, red lines warm fronts. Showers drift "
                               "with the wind and peak in the afternoon over land; their "
                               "places are seeded, their rain is the climate's.")},
    "day_cloud": {"label": Text("Cloud by the hour"), "unit": "%", "covers": "all",
                  "moves": True, "hourly": True, "group": "day",
                  "note": Text("Cloud cover at the chosen hour: the season's humid "
                               "cloud, shower cloud drifting with the wind and the "
                               "storms' cloud shields. Over a month it averages to "
                               "the season's own cloud.")},
    "day_temperature": {"label": Text("Temperature by the hour"), "unit": "C", "covers": "all",
                        "moves": True, "hourly": True, "group": "day",
                        "note": Text("Air at the surface at the chosen hour: the season's "
                                     "mean, the day's warmth and night's cool, and the "
                                     "warm and cold air the storms carry.")},
    "day_pressure": {"label": Text("Pressure by the hour"), "unit": "hPa", "covers": "all",
                     "moves": True, "hourly": True, "group": "day",
                     "note": Text("Sea-level pressure departures at the chosen hour, with "
                                  "the storms' lows and their fronts: blue cold, red warm.")},
    "day_wind": {"label": Text("Wind by the hour"), "unit": "m/s", "covers": "all",
                 "moves": True, "hourly": True, "group": "day",
                 "note": Text("Near-surface wind speed at the chosen hour, the storms' "
                              "own winds included.")},
    "itcz": {"label": Text("ITCZ (modelled belt)"), "unit": "index", "covers": "all",
             "moves": True,
             "note": Text("The climate model's tropical convergence belt follows the sun and shifts farther over land. A seasonal model guide, not observed storm tracks.")},
    "humidity": {"label": Text("Humidity"), "unit": "%", "covers": "all",
                 "moves": True,
                 "note": Text("Column relative humidity from the saved moisture and that "
                              "step's temperature. A diagnostic of the solved season, not a forecast.")},
    "snowpack": {"label": Text("Snowpack"), "unit": "mm", "covers": "land",
                 "moves": False,
                 "note": Text("End-of-year snow-water storage, in millimetres. It does not "
                              "change with the step.")},
    "sea_temperature": {"label": Text("Sea temperature"), "unit": "C", "covers": "sea",
                        "moves": True,
                        "note": Text("Sea surface temperature for that step, from the saved "
                                     "seasonal temperature over the sea. The reading also gives "
                                     "the circulation anomaly, the saved departure from that "
                                     "latitude's own sea.")},
    "cloud_cover": {"label": Text("Cloud cover"), "unit": "%", "covers": "all",
                    "moves": True,
                    "note": Text("Diagnostic cloud cover. From the saved humidity where the "
                                 "season kept its moisture, otherwise from the rain rate. "
                                 "Not a cloud-kind forecast.")},
    "overturning": {"label": Text("Deep overturning"), "unit": "Sv", "covers": "sea",
                    "moves": False,
                    "note": Text("The model's overturning limb, in Sverdrups, from the saved "
                                 "westerlies between 40 and 60 degrees. A latitude profile of "
                                 "the upper limb over the sea, not a measured deep current.")},
}

OVERLAYS: Dict[str, Dict[str, Any]] = {
    'ice_drift': {'label':'Sea-ice drift', 'kind':'vectors',
                  'note':'Free drift after Nansen: about 2% of the wind, turned 30° to the right of it in the north and to the left in the south, plus the surface current. Where the year\'s grown ice covers at least 15% of the sea; no internal ice stress.'},
    'cloud': {'label':'Cloud illustration', 'kind':'vectors',
              'note':'Rain-linked cloud puffs follow surface wind for illustration. Cloud formation, cloud height and individual cloud forecasts are not simulated.'},
    "wind": {"label": "Wind", "kind": "vectors",
             "note": "Particles ride the solved near-surface wind."},
    "current": {"label": "Ocean currents", "kind": "vectors",
                "note": "Particles ride the annual surface circulation."},
    "ice": {"label": "Sea ice edge", "kind": "mask",
            "note": "Pale line where the sea ice grown through the year "
                    "thins below 15% cover in that step."},
}

#: Colour ramps as (position, hex) stops. Hand-written on purpose: these are
#: weather-map conventions (radar rainfall, blue-to-red heat), not the
#: publication colormaps the plates use.
RAMPS: Dict[str, Tuple[Tuple[float, str], ...]] = {
    "rain": ((0.0, "#1b2432"), (0.12, "#1d4e89"), (0.32, "#2a9d8f"),
             (0.52, "#8ac926"), (0.72, "#ffca3a"), (0.88, "#ff595e"),
             (1.0, "#b5179e")),
    "temperature": ((0.0, "#2c1e6b"), (0.2, "#3b6fd8"), (0.4, "#8fd3f4"),
                    (0.5, "#f2f2e6"), (0.62, "#7fc48a"), (0.74, "#ffd23f"),
                    (0.86, "#ff7f11"), (1.0, "#9d0208")),
    "pressure": ((0.0, "#5e3c99"), (0.5, "#e6e6e6"), (1.0, "#e66101")),
    "wind": ((0.0, "#1b2432"), (0.3, "#3a86ff"), (0.6, "#8338ec"),
             (0.85, "#ff006e"), (1.0, "#ffbe0b")),
    "storm": ((0.0, "#1b2432"), (0.4, "#ff9e00"), (0.7, "#ff5400"),
              (1.0, "#9d0208")),
    "tide": ((0.0, "#1b2432"), (0.5, "#2a9d8f"), (1.0, "#e9f5db")),
    "sea_level": ((0.0, "#2c1e6b"), (0.3, "#3b6fd8"), (0.5, "#e6eef2"),
                  (0.7, "#4fb39c"), (1.0, "#0b5d4b")),
    # Radar convention: light green showers to red and magenta downpours.
    "day_radar": ((0.0, "#3a9b5c"), (0.15, "#7ccf4a"), (0.35, "#f2e33a"),
                  (0.6, "#f28b22"), (0.8, "#e0302a"), (1.0, "#b5179e")),
    "day_snow": ((0.0, "#c8dcf0"), (0.5, "#eef6ff"), (1.0, "#ffffff")),
    "day_cloud": ((0.0, "#1b2432"), (0.5, "#7d8a99"), (1.0, "#f4f6f8")),
    "day_temperature": ((0.0, "#2c1e6b"), (0.2, "#3b6fd8"), (0.4, "#8fd3f4"),
                        (0.5, "#f2f2e6"), (0.62, "#7fc48a"), (0.74, "#ffd23f"),
                        (0.86, "#ff7f11"), (1.0, "#9d0208")),
    "day_pressure": ((0.0, "#5e3c99"), (0.5, "#e6e6e6"), (1.0, "#e66101")),
    "day_wind": ((0.0, "#1b2432"), (0.3, "#3a86ff"), (0.6, "#8338ec"),
                 (0.85, "#ff006e"), (1.0, "#ffbe0b")),
    "itcz": ((0.0, "#1b2432"), (0.3, "#245d85"), (0.7, "#49a89a"), (1.0, "#ffe5a0")),
    "humidity": ((0.0, "#c4a574"), (0.35, "#e6e6e6"), (0.7, "#4f7ea8"), (1.0, "#1b3a4b")),
    "snowpack": ((0.0, "#1b2432"), (0.4, "#4f7ea8"), (0.75, "#b9d7ec"), (1.0, "#f6fbff")),
    "sea_temperature": ((0.0, "#2c1e6b"), (0.2, "#3b6fd8"), (0.4, "#8fd3f4"),
                        (0.5, "#f2f2e6"), (0.62, "#7fc48a"), (0.74, "#ffd23f"),
                        (0.86, "#ff7f11"), (1.0, "#9d0208")),
    "cloud_cover": ((0.0, "#1b2432"), (0.35, "#6d7a86"), (0.7, "#c5ced6"), (1.0, "#f4f7f8")),
    "overturning": ((0.0, "#5e3c99"), (0.5, "#e6e6e6"), (1.0, "#e66101")),
    "ice": ((0.0, "#1b2432"), (0.4, "#4f7ea8"), (0.75, "#b9d7ec"), (1.0, "#f6fbff")),
    # Typical convergence is below one percent/day. Preserve those small
    # differences without saturating the occasional faster polar features.
    "compression": ((0.0, "#1b2432"), (.005, "#3e778b"), (.025, "#68b5c6"),
                    (.15, "#b8dfd7"), (1.0, "#fff3b6")),
    "bloom": ((0.0, "#1b2432"), (0.35, "#1f6f6b"), (0.7, "#5fb84a"), (1.0, "#e3f26b")),
}

from .year_diagnostics import SPECS as DIAGNOSTICS, STILL as STILL_DIAGNOSTICS
for _key, (_label, _unit, _covers, _bounds, _ramp, _required, _note) in DIAGNOSTICS.items():
    LAYERS[_key] = dict(label=_label, unit=_unit, covers=_covers,
                        moves=_key not in STILL_DIAGNOSTICS, note=_note)
    RAMPS[_key] = RAMPS[_ramp]

SEA_BASE_RGB = (24, 32, 44)
LAND_LOW_RGB = (64, 68, 66)
LAND_HIGH_RGB = (150, 146, 136)
COAST_RGB = (8, 10, 14)
ICE_RGB = (232, 240, 248)
ICE_ALPHA = 0.82
LAYER_ALPHA = 0.86
RAIN_GAMMA = 0.6


# ---------------------------------------------------------------------------
# Saved fields, thinned once per world revision
# ---------------------------------------------------------------------------

def _block_mean(values: np.ndarray, divisor: int = 2) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    height, width = values.shape
    rows, columns = height // divisor, width // divisor
    if rows < 2 or columns < 2:
        return values
    return values[:rows * divisor, :columns * divisor].reshape(
        rows, divisor, columns, divisor).mean(axis=(1, 3))


def _block_max(values: np.ndarray, divisor: int = 2) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    height, width = values.shape
    rows, columns = height // divisor, width // divisor
    if rows < 2 or columns < 2:
        return values
    return values[:rows * divisor, :columns * divisor].reshape(
        rows, divisor, columns, divisor).max(axis=(1, 3))


def _thin_to(values: np.ndarray, rows: int, columns: int) -> np.ndarray:
    """Block-average a field down to at most ``rows`` x ``columns``."""
    values = np.asarray(values, dtype=np.float32)
    height, width = values.shape
    row_step = max(1, -(-height // max(1, rows)))
    column_step = max(1, -(-width // max(1, columns)))
    if row_step == 1 and column_step == 1:
        return values
    out_rows, out_columns = height // row_step, width // column_step
    from .grid_sampling import box_grid
    return box_grid(values, (out_rows, out_columns))


@dataclass
class YearData:
    """Everything a year of frames needs, thinned to half resolution."""

    seasons: List[str]
    frames: Dict[str, Dict[str, np.ndarray]]
    land: np.ndarray
    coast: np.ndarray
    elevation_shade: np.ndarray
    latitude_deg: np.ndarray
    current_u: Optional[np.ndarray]
    current_v: Optional[np.ndarray]
    coastal_tide_m: Optional[np.ndarray]
    freezing_onset_c: float
    calendar: Dict[str, Any]
    orbit: Dict[str, float]
    bounds: Dict[str, Tuple[float, float]]
    speed_reference: Dict[str, float]
    #: The smoothed land share the ITCZ layer leans on, or a callable that
    #: draws it: smoothing it takes a native-resolution grid (most of a
    #: year's reading memory), and only that one layer reads it.
    land_pull_source: Any = field(default=None, repr=False)
    itcz_shift_deg: float = 10.0
    itcz_land_boost: float = 0.4
    obliquity_deg: float = 23.4
    seasonal_frame_version: int = 1
    legacy_cropped_extent: bool = False
    native_shape: Optional[Tuple[int, int]] = None
    source_world: str = ""
    source_stamp: tuple = ()
    source_revision: str = ""
    world_seed: int = 0
    rotation_sign: float = 1.
    radius_km: float = 6100.
    diagnostics: dict = field(default_factory=dict)
    #: The saved land at the simulation's own grid: the coast a display
    #: frame inks, finer than the seasonal frames' (paint_frame ``factor``).
    land_native: Optional[np.ndarray] = None
    #: Millimetres of rain a day (the world's own day) per unit of the
    #: solver's raw rain, the world's typical calibration (_rain_calibration).
    rain_mm_day: Optional[float] = None
    #: Degrees the planet's forced warming or cooling moves the cyclones'
    #: sea warmth (``STORM_SHIFT_TERMS``): 0 for Earth's settings.
    storm_shift_c: float = 0.0
    #: A flat world's sheet (world/planar_grid.py), which its storms cross
    #: and its journeys are measured on; None on a globe.
    sheet: Any = None
    #: Heatwave, gust and polar-vortex climatology, read once on first use
    #: (world/weather_extremes.py).
    extremes: Optional[dict] = field(default=None, repr=False)
    #: A flat world (world/flat_climate.py): ``latitude_deg`` is each
    #: row's spin latitude, and the globe's belts are not drawn.
    flat_world: bool = False
    #: The year's sea ice and ocean blooms, grown once on first use
    #: (world/sea_ice_year.py, world/ocean_blooms.py).
    sea_ice: Optional[dict] = field(default=None, repr=False)
    blooms: Optional[dict] = field(default=None, repr=False)
    #: The solved tide on this grid (world/tide_year.py), on first use.
    tides: Optional[dict] = field(default=None, repr=False)
    observed_months: dict = field(default_factory=dict, repr=False)
    #: End-of-year snow-water, on the frame grid, or None when it was not saved.
    snowpack_mm: Optional[np.ndarray] = None
    #: Upper overturning limb in Sv, one value per cell, nan on land.
    overturning_limb: Optional[np.ndarray] = None
    overturning_sv: float = 0.0

    @property
    def shape(self) -> Tuple[int, int]:
        return self.land.shape

    def cells_km(self) -> Tuple[np.ndarray, float]:
        """Each row's cell across (east to west), and every cell's height, km.

        On a globe a row narrows with its latitude. On a flat world
        ``latitude_deg`` is where a globe spins as hard as the row does, no
        place on a sphere, so the sheet gives its own cells: all one size on
        a plane or a ring, wider round a doughnut's outside than its hole."""
        rows, columns = self.shape
        if self.sheet is not None:
            from .planar_grid import sheet_grid
            grid = sheet_grid(self.sheet, rows, columns)
            return grid.dlon_km[:, 0], float(self.sheet.height_km / rows if grid.torus is None else grid.dy_km)
        width = 2.0 * np.pi * float(self.radius_km) / columns
        return (width * np.maximum(np.cos(np.deg2rad(self.latitude_deg)), 0.0),
                np.pi * float(self.radius_km) / rows)

    def day_for_phase(self, phase: float) -> float:
        """The day of the year a phase of the solved year falls on. A flat
        world's year is counted from its sun's turn, as its almanac counts it
        (world/flat_almanac.py); a globe's from its spring equinox."""
        length = float(self.orbit["year_length_days"])
        if self.flat_world:
            return (float(phase) % 1.0) * length
        from .calendar import day_for_solar_longitude
        return day_for_solar_longitude(
            (PHASE_ZERO_SOLAR_LONGITUDE_DEG + 360.0 * float(phase)) % 360.0, length,
            self.orbit["orbital_eccentricity"], self.orbit["periapsis_phase_deg"])

    @property
    def itcz_land_pull(self) -> Optional[np.ndarray]:
        if callable(self.land_pull_source):
            self.land_pull_source = self.land_pull_source()
        return self.land_pull_source


def _load_config(world_dir: str):
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}))
    return cfg


def _percentile_bounds(stack: np.ndarray, low: float, high: float
                       ) -> Tuple[float, float]:
    finite = stack[np.isfinite(stack)]
    if finite.size == 0:
        return (0.0, 1.0)
    lo = float(np.percentile(finite, low))
    hi = float(np.percentile(finite, high))
    if hi <= lo:
        hi = lo + 1.0
    return (lo, hi)


def _layer_bounds(frames: Dict[str, Dict[str, np.ndarray]],
                  coastal_tide: Optional[np.ndarray]
                  ) -> Tuple[Dict[str, Tuple[float, float]], Dict[str, float]]:
    seasons = list(frames.values())
    bounds: Dict[str, Tuple[float, float]] = {}

    rain = np.stack([s["precip_raw"] for s in seasons])
    bounds["rain"] = (0.0, _percentile_bounds(rain, 0.0, 99.0)[1])

    # Symmetric about freezing, so the pale midpoint of the ramp means 0 C
    # everywhere and the ice edge sits where the colour turns.
    temperature = np.stack([s["temperature"] for s in seasons])
    lo, hi = _percentile_bounds(temperature, 1.0, 99.0)
    span = max(abs(lo), abs(hi), 10.0)
    bounds["temperature"] = (-span, span)

    pressure = np.stack([s["pressure"] for s in seasons])
    lo, hi = _percentile_bounds(pressure, 1.0, 99.0)
    span = max(abs(lo), abs(hi), 1.0)
    bounds["pressure"] = (-span, span)

    speed = np.hypot(np.stack([s["wind_u"] for s in seasons]),
                     np.stack([s["wind_v"] for s in seasons]))
    wind_p99 = _percentile_bounds(speed, 0.0, 99.0)[1]
    bounds["wind"] = (0.0, wind_p99)

    bounds["storm"] = (0.0, 1.0)
    bounds["itcz"] = (0.0, 1.0)
    bounds["humidity"] = (0.0, 150.0)
    bounds["snowpack"] = (0.0, 1.0)
    bounds["sea_temperature"] = bounds["temperature"]
    bounds["cloud_cover"] = (0.0, 100.0)
    bounds["overturning"] = (-1.0, 1.0)
    bounds.update({key: row[3] for key, row in DIAGNOSTICS.items()})

    if coastal_tide is not None and np.any(coastal_tide > 0):
        tide_hi = float(np.percentile(coastal_tide[coastal_tide > 0], 99.0))
        bounds["tide"] = (0.0, max(4.0, tide_hi))
    else:
        bounds["tide"] = (0.0, 4.0)
    # Set from the solved tide on first use (world/tide_year.py).
    bounds["sea_level"] = (-1.0, 1.0)

    reference = {"wind": max(1.0, wind_p99)}
    return bounds, reference


def _spring_to_neap(world_dir: str) -> Optional[float]:
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    tides = summary.get("tides") or (summary.get("planet") or {}).get("tides") or {}
    try:
        ratio = float(tides.get("spring_to_neap_range_ratio"))
    except (TypeError, ValueError):
        return None
    return ratio if ratio >= 1.0 else None


@functools.lru_cache(maxsize=4)
def _year_data(path: str, source_stamp: tuple) -> YearData:
    world_dir = os.path.dirname(path)
    _assert_stamp(world_dir, source_stamp)
    cfg = _load_config(world_dir)
    # Read before the frames: the ratio sits in the whole world summary,
    # whose parse would otherwise be held alongside them.
    spring_to_neap = _spring_to_neap(world_dir)
    season_names = list(getattr(cfg, "seasons", ()) or
                        ("midwinter", "spring", "midsummer", "autumn"))

    from .calendar import build_calendar, counted_calendar, saved_climate_orbit
    from .climate import ocean_freezing_onset_c

    frames: Dict[str, Dict[str, np.ndarray]] = {}
    snowpack = None
    with np.load(path, allow_pickle=False) as data:
        available = set(data.files)
        from .environment_maps import saved_orbit
        climate_orbit = saved_orbit(data)
        from .orbit import saved_illumination
        illumination = saved_illumination(data)
        for name in season_names:
            keys = {field: f"season_{name}_{field}" for field in SEASON_FIELDS}
            if not all(key in available for key in keys.values()):
                continue
            frames[name] = {
                field: np.asarray(data[key], dtype=np.float32)
                for field, key in keys.items()
            }
        if len(frames) != len(season_names):
            raise LookupError(Text(
                "This world lacks a complete set of saved seasonal frames. "
                "Re-simulate it to watch its year; the annual maps are "
                "unaffected."))
        from .seasonal_inputs import validate_seasonal_fields
        validate_seasonal_fields(data, [f"season_{name}_{field}" for name in season_names
                                       for field in SEASON_FIELDS])
        shape = next(iter(frames.values()))["temperature"].shape
        for name in frames:
            ocean_name = f"season_{name}_moisture_ocean"
            recycled_name = f"season_{name}_moisture_recycled"
            if ocean_name not in available or recycled_name not in available:
                continue
            moisture = (np.asarray(data[ocean_name], dtype=np.float32)
                        + np.asarray(data[recycled_name], dtype=np.float32))
            if moisture.shape == shape:
                frames[name]["moisture"] = moisture
        from .seasonal_inputs import frame_version
        from .grid_sampling import box_grid, compact_shape
        storage_version = frame_version(data)
        land_full = np.asarray(data["land"], dtype=bool)
        legacy_extent = (storage_version == 1 and shape != land_full.shape
                         and shape == compact_shape(land_full.shape)
                         and any(n % 2 for n in land_full.shape))
        def context(values, *, maximum=False):
            if legacy_extent:
                return (_block_max if maximum else _block_mean)(values)
            return box_grid(values, shape, maximum=maximum)
        land = context(land_full.astype(np.float32)) > 0.5
        observed_months = {}
        for key, field_name in (("observed_temp_monthly", "temperature"), ("observed_precip_monthly", "precip_raw")):
            if key in available:
                from .observed_earth import DAYS, month_field
                planes = [month_field(month, shape, -9999., 1., 0.) for month in data[key]]
                observed_months[field_name] = np.stack(planes)
                if field_name == "precip_raw":
                    observed_months[field_name] /= DAYS[:, None, None]
        elevation = context(data["elevation"])
        current_u = current_v = None
        if "current_u" in available and "current_v" in available:
            current_u = context(data["current_u"])
            current_v = context(data["current_v"])
        coastal_tide = None
        if "coastal_tidal_range_m" in available:
            coastal_tide = context(data["coastal_tidal_range_m"], maximum=True)
        annual_rain = context(data["precip_annual"]) if "precip_annual" in available else None
        diagnostic_inputs = {'elevation': elevation,
                             'hadley_edge_deg': float(cfg.hadley_edge_deg),
                             'ferrel_edge_deg': float(cfg.ferrel_edge_deg),
                             'ice_albedo_cooling_c': float(cfg.ice_albedo_cooling_c)}
        for key in ('ice_fraction', 'ice_thickness_m', 'sst_anomaly', 'discharge_mean_m3s',
                    'is_river', 'lake'):
            if key in available:
                diagnostic_inputs[key] = context(data[key], maximum=key in {'is_river', 'lake'})
        if "snowpack_mm" in available:
            snowpack = np.maximum(
                context(np.asarray(data["snowpack_mm"], dtype=np.float32)), 0.0
            ).astype(np.float32)

    seasons_in_order = [name for name in season_names if name in frames]

    height, width = shape
    latitude = np.linspace(90.0, -90.0, height, endpoint=False)
    latitude = latitude - 90.0 / height  # cell centres
    radius_km = float(cfg.radius_km)
    from .flat_library import FLAT_FILE
    flat_world = os.path.isfile(os.path.join(world_dir, FLAT_FILE))
    sheet = None
    if flat_world:
        # A flat world has no latitude: where a storm can spin is where the
        # world spins hard enough, so each row reads the latitude whose
        # Coriolis force on a globe like Earth's matches its own
        # (world/flat_climate.py ``spin_latitude``), and a degree is the
        # sheet's own km.
        from .flat_climate import spin_latitude
        from .manifest import read_json
        from .planar_grid import sheet_of
        saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        latitude, radius_km = spin_latitude(saved, height)
        sheet = sheet_of(saved)

    coast = _coast_mask(land)
    land_elevation = np.where(land, np.maximum(elevation, 0.0), 0.0)
    top = float(np.percentile(land_elevation[land], 98.0)) if land.any() else 1.0
    shade = np.clip(land_elevation / max(top, 1.0), 0.0, 1.0)

    # Use the same solved orbit as Calendar, including a selected Deep Time era.
    orbital_state = fixed_orbital_state(
        cfg, saved_climate_orbit(world_dir, archive_orbit=climate_orbit))
    # Every day the year tells (a date, a storm's length, a hot spell) is the
    # calendar's: 24 hours where the planet's turn is too slow to be one.
    calendar = counted_calendar(build_calendar(cfg, orbital_state=orbital_state, world_dir=world_dir))
    spin_hours = float(getattr(cfg, "day_length_hours", 24.0) or 24.0)
    per_turn = float(calendar["day"].get("per_turn") or 1.0)
    year_days = float(getattr(cfg, "year_length_days", 365.25)) * per_turn
    orbit = {
        **illumination,
        "year_length_days": year_days,
        "orbital_eccentricity": orbital_state.eccentricity,
        "periapsis_phase_deg": orbital_state.precession_deg,
        # Storm tracks move a day's wind on this planet's day and size.
        "day_length_hours": spin_hours / per_turn,
        # The planet's own turn, which its winds and tides feel.
        "turn_hours": spin_hours,
        # How much bigger the spring tides are than the neaps here (the tide
        # model's own ratio; the saved coastal range is the spring range).
        "spring_to_neap": spring_to_neap,
    }
    from .exomoon import eclipse_geometry, enabled as is_exomoon
    if is_exomoon(cfg):
        # A moon's host eclipses the sun once an orbit in its eclipse
        # seasons; the dates say which steps fall in one (world/exomoon.py).
        orbit["exomoon_eclipses"] = eclipse_geometry(cfg)
    bounds, reference = _layer_bounds(frames, coastal_tide)
    bounds['ice_albedo'] = (0., max(1., diagnostic_inputs['ice_albedo_cooling_c']))
    # Heatwave days count the calendar's days: a long year has more.
    year_scale = year_days / 365.25
    bounds['heatwave_days'] = (0., round(bounds['heatwave_days'][1] * max(year_scale, .05), 1))
    from .climate import RHO_AIR
    from .loop_layers import overturning_limb
    from .orbit import orbital_time_weights
    season_phases = np.arange(len(seasons_in_order), dtype=np.float64) / len(seasons_in_order)
    limb, overturning_sv = overturning_limb(
        [frames[name]["wind_u"] for name in seasons_in_order],
        [frames[name]["wind_v"] for name in seasons_in_order],
        latitude, land, RHO_AIR * float(cfg.surface_pressure_bar),
        orbital_time_weights(orbital_state, season_phases))
    if snowpack is not None:
        finite = snowpack[land] if land.any() else snowpack.ravel()
        finite = finite[np.isfinite(finite)]
        snow_hi = float(np.percentile(finite, 99.0)) if finite.size else 1.0
        bounds["snowpack"] = (0.0, max(snow_hi, 1.0))
    overturning_span = max(abs(overturning_sv), 1.0)
    bounds["overturning"] = (-overturning_span, overturning_span)

    def land_pull():
        from .sphere import Grid
        native_grid = Grid(land_full.shape[1], land_full.shape[0], cfg.radius_km)
        return context(native_grid.smooth(land_full.astype(float), passes=10, weight=.6))
    if current_u is not None:
        current_speed = np.hypot(current_u, current_v)
        sea_speed = current_speed[~land]
        p99 = float(np.percentile(sea_speed, 99.0)) if sea_speed.size else 1.0
        reference["current"] = max(0.05, p99)

    _assert_stamp(world_dir, source_stamp)
    from .config import rotation_sign
    year = YearData(
        seasons=seasons_in_order,
        frames=frames,
        land=land,
        coast=coast,
        elevation_shade=shade.astype(np.float32),
        latitude_deg=latitude.astype(np.float32),
        current_u=current_u,
        current_v=current_v,
        coastal_tide_m=coastal_tide,
        freezing_onset_c=float(ocean_freezing_onset_c(
            getattr(cfg, "ocean_salinity_ppt", 35.0))),
        calendar=calendar,
        orbit=orbit,
        bounds=bounds,
        speed_reference=reference,
        land_pull_source=land_pull,
        itcz_shift_deg=cfg.itcz_shift_deg,
        itcz_land_boost=cfg.itcz_land_boost,
        obliquity_deg=orbital_state.obliquity_deg,
        seasonal_frame_version=storage_version,
        legacy_cropped_extent=legacy_extent,
        native_shape=land_full.shape,
        source_world=world_dir, source_stamp=source_stamp,
        source_revision=_revision(source_stamp),
        world_seed=int(cfg.seed or 0), rotation_sign=rotation_sign(cfg),
        radius_km=radius_km, flat_world=flat_world, sheet=sheet,
        diagnostics=diagnostic_inputs, observed_months=observed_months,
        land_native=land_full,
        rain_mm_day=_rain_calibration(frames, annual_rain, year_days),
        storm_shift_c=storm_warmth_shift_c(world_dir),
        snowpack_mm=snowpack,
        overturning_limb=limb,
        overturning_sv=overturning_sv,
    )
    # The By the day layers' keys, read from the year's own (synoptic_year).
    from .synoptic_year import bounds as day_bounds
    year.bounds.update(day_bounds(year))
    return year


def storm_warmth_shift_c(world_dir: str) -> float:
    """The degrees the planet's forced warming or cooling moves the
    cyclones' sea warmth (``STORM_SHIFT_TERMS``), from the climate response
    the build saved; 0 for Earth's settings, or where none was saved."""
    import json
    try:
        with open(os.path.join(world_dir, "orbital_forcing.json"), encoding="utf-8") as handle:
            response = (json.load(handle) or {}).get("climate_response") or {}
    except (OSError, ValueError, AttributeError):
        return 0.0
    shift = 0.0
    for name in STORM_SHIFT_TERMS:
        value = response.get(name)
        if isinstance(value, (int, float)) and np.isfinite(value):
            shift += float(value)
    return shift


def _rain_calibration(frames: Dict[str, Dict[str, np.ndarray]],
                      annual_mm: Optional[np.ndarray], year_days: float
                      ) -> Optional[float]:
    """Millimetres a day per unit of raw seasonal rain.

    The solver's raw rain has arbitrary units; the saved annual rain is in
    millimetres. Their ratio is nearly the same everywhere (within a few per
    cent over most of a world), so its median over the cells that get rain
    turns the radar's scale into millimetres a day without touching any
    reading made from the raw field.
    """
    if annual_mm is None or year_days <= 0:
        return None
    raw = np.mean([season["precip_raw"] for season in frames.values()], axis=0)
    wet = (raw >= float(np.percentile(raw, 10.0))) & (raw > 1e-9)
    if not wet.any():
        return None
    ratio = np.asarray(annual_mm, dtype=np.float64)[wet] / raw[wet]
    ratio = ratio[np.isfinite(ratio) & (ratio > 0)]
    if not ratio.size:
        return None
    return float(np.median(ratio)) / year_days


def _coast_mask(land: np.ndarray) -> np.ndarray:
    """Sea cells that touch land, wrapping east to west."""
    west = np.roll(land, 1, axis=1)
    east = np.roll(land, -1, axis=1)
    north = np.vstack([land[:1], land[:-1]])
    south = np.vstack([land[1:], land[-1:]])
    touches = west | east | north | south
    return (~land) & touches


def _source_stamp(world_dir):
    from .freshness import input_stamp
    from .calendar import ORBITAL_FORCING_FILE

    return input_stamp(world_dir, ("world_data.npz", "world_config.json", ORBITAL_FORCING_FILE))


def _revision(stamp):
    from .freshness import digest
    return digest({"weather_reading": WEATHER_READING_VERSION, "inputs": stamp})


def _assert_stamp(world_dir, stamp):
    if _source_stamp(world_dir) != stamp:
        raise ValueError(Text("Saved weather inputs changed while reading; reopen Weather Year to refresh"))


def assert_year_current(year):
    if year.source_world:
        _assert_stamp(year.source_world, year.source_stamp)


def load_year(world_dir: str, *, revision: str | None = None) -> YearData:
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    if not os.path.isfile(path):
        raise FileNotFoundError(Text("This world has no saved cell data"))
    stamp = _source_stamp(os.path.dirname(path))
    if revision and revision != _revision(stamp):
        raise ValueError(Text("Saved weather inputs changed; reopen Weather Year to refresh"))
    year = _year_data(path, stamp)
    assert_year_current(year)
    return year


# ---------------------------------------------------------------------------
# Steps through the year
# ---------------------------------------------------------------------------

def normalise_steps(steps: Any) -> int:
    try:
        count = int(steps)
    except (TypeError, ValueError) as exc:
        raise ValueError("steps must be a whole number") from exc
    if count < MIN_STEPS or count > MAX_STEPS:
        raise ValueError(f"steps must be between {MIN_STEPS} and {MAX_STEPS}")
    return count


#: Layers that read the solved tide rather than the seasons' air.
TIDE_LAYERS = frozenset({"tide", "sea_level"})
from .synoptic_year import DAY_LAYERS  # noqa: E402  (the By the day layers)
#: Layers the sea-ice edge is not drawn over.
NO_ICE_LAYERS = TIDE_LAYERS | {"day_radar"}
#: An hourly layer's hour is kept to this many parts of an hour, so the
#: frame caches hold a slider's stops, not every float it can send.
HOUR_PARTS = 4


def normalise_hour(hour: Any, layer: str, year: "YearData") -> float:
    """The hour of the step's day an hourly layer is read at: 0 for a
    layer that does not change by the hour."""
    if not LAYERS.get(layer, {}).get("hourly"):
        return 0.0
    try:
        value = float(hour)
    except (TypeError, ValueError):
        raise ValueError("hour must be a number") from None
    if not math.isfinite(value):
        raise ValueError("hour must be a number")
    day = float((year.calendar.get("day") or {}).get("hours") or 24.0)
    return round(round((value % day) * HOUR_PARTS) / HOUR_PARTS, 4)


def normalise_step(step: Any, steps: int) -> int:
    try:
        index = int(step)
    except (TypeError, ValueError) as exc:
        raise ValueError("step must be a whole number") from exc
    if index < 0 or index >= steps:
        raise ValueError(f"step must be between 0 and {steps - 1}")
    return index


def season_blend(season_count: int, phase: float
                 ) -> Tuple[int, int, float]:
    """Which two solved seasons a phase lies between, and how far along.

    Season ``i`` is centred at phase ``i / season_count``; the climate
    solver centres each season's samples on its own phase.
    """
    position = (float(phase) % 1.0) * season_count
    low = int(math.floor(position)) % season_count
    high = (low + 1) % season_count
    weight = position - math.floor(position)
    return low, high, weight


def blended_field(year: YearData, field: str, phase: float, *, cell=None):
    low, high, weight = season_blend(len(year.seasons), phase)
    a = year.frames[year.seasons[low]][field]
    b = year.frames[year.seasons[high]][field]
    if cell is not None:
        a, b = float(a[cell]), float(b[cell])
        seasonal = a if weight <= 1e-9 else (1.0 - weight) * a + weight * b
    else:
        seasonal = a.copy() if weight <= 1e-9 else (1.0 - weight) * a + weight * b
    monthly = year.observed_months.get(field)
    if monthly is None:
        return seasonal
    from .observed_earth import month_blend
    left, right, fraction = month_blend(phase, year.orbit["orbital_eccentricity"], year.orbit["periapsis_phase_deg"])
    if cell is not None:
        monthly = monthly[:, cell[0], cell[1]]
    values = (1.0 - fraction) * monthly[left] + fraction * monthly[right]
    if field == "precip_raw":
        if not year.rain_mm_day:
            return seasonal
        values /= year.rain_mm_day
    if cell is not None:
        return float(values) if year.land[cell] and np.isfinite(values) else seasonal
    return np.where(year.land & np.isfinite(values), values, seasonal).astype(seasonal.dtype)


def step_phase(step: int, steps: int) -> float:
    return float(step) / float(steps)


#: The season a date ends with, as each hemisphere's people name it.
SEASON_WORDS = {
    ("northern", "spring"): Text("northern spring"), ("northern", "summer"): Text("northern summer"),
    ("northern", "autumn"): Text("northern autumn"), ("northern", "winter"): Text("northern winter"),
    ("southern", "spring"): Text("southern spring"), ("southern", "summer"): Text("southern summer"),
    ("southern", "autumn"): Text("southern autumn"), ("southern", "winter"): Text("southern winter"),
}


#: The same quarters where the author's year keeps one warmth and only its
#: light turns (world/author_seasons.py by_light).
LIGHT_SEASON_WORDS = {
    ("northern", "spring"): Text("northern lengthening days"), ("northern", "summer"): Text("northern light season"),
    ("northern", "autumn"): Text("northern shortening days"), ("northern", "winter"): Text("northern dark season"),
    ("southern", "spring"): Text("southern lengthening days"), ("southern", "summer"): Text("southern light season"),
    ("southern", "autumn"): Text("southern shortening days"), ("southern", "winter"): Text("southern dark season"),
}


#: Where a disc's seasons are told (world/calendar.py ``seasons_at``).
DISC_SEASON_WORDS = {"hub": "{season} at the hub", "front": "{season} on the front", "back": "{season} on the back"}
LIGHT_SEASON_NAMES = {"spring": "lengthening days", "summer": "light season",
                      "autumn": "shortening days", "winter": "dark season"}


def season_words(hemisphere: str, season: str, by_light: bool = False) -> Any:
    """"northern spring" as a message; a season the calendar names some
    other way stays as it is. On a disc (``hemisphere`` as its calendar's
    ``seasons_at``) it is the hub's season, or the front's or the back's."""
    if hemisphere in DISC_SEASON_WORDS:
        name = LIGHT_SEASON_NAMES.get(season, season) if by_light else season
        return Text(DISC_SEASON_WORDS[hemisphere], season=Text(name))
    if by_light and (hemisphere, season) in LIGHT_SEASON_WORDS:
        return LIGHT_SEASON_WORDS[hemisphere, season]
    return SEASON_WORDS.get((hemisphere, season)) or f"{hemisphere} {season}"


def date_label(day: float, date: Dict[str, Any], eclipse_season: bool = False) -> Joined:
    """"Day 302 · month 11, day 9 · northern winter": a day of the year as
    the weather year, its storms and a journey's weather write it, each
    piece a message (world/ui_text.py) the reader's language says. A moon's
    day in one of its host's eclipse seasons says so."""
    parts: List[Any] = [Text("Day {day}", day=int(math.floor(day)) + 1)]
    if "month_index" in date:
        parts.append(Text("month {month}, day {day}", month=int(date["month_index"]) + 1,
                          day=int(math.floor(date["day_of_month"])) + 1))
    if date.get("season"):
        parts.append(season_words(date.get("at") or "northern", date["season"], bool(date.get("by_light"))))
    if eclipse_season:
        parts.append(Text("eclipse season"))
    return Joined(parts, " · ")


def step_date(year: YearData, step: int, steps: int) -> Dict[str, Any]:
    """Where a step lands in the world's own calendar."""
    from .calendar import date_for_day

    phase = step_phase(step, steps)
    longitude = (PHASE_ZERO_SOLAR_LONGITUDE_DEG + 360.0 * phase) % 360.0
    day = round(year.day_for_phase(phase), 3)
    date = date_for_day(year.calendar, day)
    low, high, weight = season_blend(len(year.seasons), phase)
    northern = date.get("season")
    southern = {"spring": "autumn", "summer": "winter",
                "autumn": "spring", "winter": "summer"}.get(northern)
    month = year.calendar.get("month") or {}
    eclipses = year.orbit.get("exomoon_eclipses")
    share = 0.0
    if eclipses:
        from .exomoon import eclipse_share
        share = eclipse_share(eclipses, longitude)
    label = date_label(day, date, eclipse_season=share > 0.0)
    extra = {"eclipse_share_of_orbit": round(share, 5)} if eclipses else {}
    return {
        "index": step,
        "phase": round(phase, 4),
        "solar_longitude_deg": round(longitude, 2),
        "day_of_year": round(day, 2),
        "label": label,
        "northern_season": northern,
        "southern_season": southern,
        **({"by_light": True} if date.get("by_light") else {}),
        **({"seasons_at": date["at"]} if date.get("at") else {}),
        "month_index": date.get("month_index"),
        "day_of_month": date.get("day_of_month"),
        "moon_phase": date.get("moon_phase"),
        "month_length_days": month.get("synodic_days"),
        # The four saved moments are one weather where the sun never moves.
        "solved_seasons": ([] if year.calendar.get("seasonless")
                           else [year.seasons[low], year.seasons[high]]),
        "blend": round(weight, 3),
        "solved": weight <= 1e-9,
        **extra,
        "i18n": {"label": label.message()},
    }


# ---------------------------------------------------------------------------
# Derived fields
# ---------------------------------------------------------------------------

def storm_index(year: YearData, temperature: np.ndarray) -> np.ndarray:
    """Sea warm enough for its climate (``storm_shift_c``) and far enough
    from the equator to feed a cyclone."""
    warmth = np.clip(
        (temperature - year.storm_shift_c - STORM_SEA_TEMPERATURE_C)
        / (STORM_SEA_TEMPERATURE_FULL_C - STORM_SEA_TEMPERATURE_C),
        0.0, 1.0)
    latitude = np.abs(year.latitude_deg)[:, None]
    spin = np.clip((latitude - STORM_MIN_LATITUDE_DEG)
                   / (STORM_FULL_LATITUDE_DEG - STORM_MIN_LATITUDE_DEG),
                   0.0, 1.0)
    reach = np.clip((STORM_MAX_LATITUDE_DEG - latitude)
                    / (STORM_MAX_LATITUDE_DEG - STORM_FADE_LATITUDE_DEG),
                    0.0, 1.0)
    index = warmth * spin * reach
    return np.where(year.land, 0.0, index).astype(np.float32)


def ice_mask(year: YearData, temperature: np.ndarray) -> np.ndarray:
    return (~year.land) & (temperature < year.freezing_onset_c)


def ice_edge_mask(year: YearData, temperature: np.ndarray,
                  frozen: Optional[np.ndarray] = None) -> np.ndarray:
    """Frozen sea bordering open sea, without filling the polar ice caps.

    ``frozen`` is the sea counted as ice, the sea below its freezing point
    when not given. Longitude wraps; latitude ends at the poles. Land and
    the edge of the sheet are not an ice front, even when the entire ocean
    is frozen.
    """
    if frozen is None:
        frozen = ice_mask(year, temperature)
    frozen = frozen & ~year.land
    open_sea = (~year.land) & np.isfinite(temperature) & ~frozen
    adjacent = np.roll(open_sea, 1, axis=1) | np.roll(open_sea, -1, axis=1)
    adjacent[1:] |= open_sea[:-1]
    adjacent[:-1] |= open_sea[1:]
    return frozen & adjacent


def scalar_field(year: YearData, layer: str, step: int, steps: int,
                 hour: float = 0.0) -> np.ndarray:
    if layer not in LAYERS:
        raise ValueError(f"Unknown weather layer {layer!r}")
    phase = step_phase(step, steps)
    if layer in DIAGNOSTICS:
        from .year_diagnostics import field
        return field(year, layer, phase)
    if layer == "rain":
        return blended_field(year, "precip_raw", phase)
    if layer == "temperature":
        return blended_field(year, "temperature", phase)
    if layer == "pressure":
        return blended_field(year, "pressure", phase)
    if layer == "wind":
        return np.hypot(blended_field(year, "wind_u", phase),
                        blended_field(year, "wind_v", phase))
    if layer == "storm":
        return storm_index(year, blended_field(year, "temperature", phase))
    if layer == "itcz":
        if year.orbit.get("illumination_mode") == "fixed":
            # A stationary heating footprint, not a migrating terrestrial ITCZ.
            from .orbit import fixed_stellar_insolation
            longitude = np.linspace(-180., 180., year.shape[1], endpoint=False) + 180. / year.shape[1]
            return fixed_stellar_insolation(
                np.deg2rad(year.latitude_deg[:, None]), np.deg2rad(longitude[None, :]),
                year.orbit.get("substellar_lat_deg", 0.),
                year.orbit.get("substellar_lon_deg", 0.), 1.).astype(np.float32)
        from .orbit import effective_obliquity, solar_declination
        declination = np.rad2deg(solar_declination(year.obliquity_deg, phase))
        # The climate's own swing (climate.py): against the tilt the seasons
        # see, so a 97-degree world's ITCZ reaches as far as an 83-degree one's.
        shift = (declination / max(effective_obliquity(year.obliquity_deg), 1e-6)
                 * year.itcz_shift_deg)
        pull = year.itcz_land_pull if year.itcz_land_pull is not None else np.zeros(year.shape)
        centre = shift * (1 + year.itcz_land_boost * pull)
        latitude = year.latitude_deg[:, None]
        return np.exp(-((latitude - centre) / 5.) ** 2).astype(np.float32)
    if layer == "sea_level":
        from .tide_year import sea_level
        return sea_level(year, step, steps, hour)
    if layer in DAY_LAYERS:
        from .synoptic_year import scalar
        return scalar(year, layer, step, steps, hour)
    if layer == "tide":
        from .tide_year import spring_range
        solved = spring_range(year)
        if solved is not None:
            # The solved tide's range at springs, over the whole sea.
            return solved
        if year.coastal_tide_m is None:
            return np.zeros(year.shape, dtype=np.float32)
        # The saved range already reaches across shelf seas, so it is
        # painted as saved: over sea, wherever a range was found.
        return np.where(year.land, 0.0, year.coastal_tide_m).astype(np.float32)
    if layer in ("humidity", "snowpack", "sea_temperature", "cloud_cover", "overturning"):
        from .loop_layers import scalar as loop_scalar
        return loop_scalar(year, layer, phase)
    raise ValueError(f"Unknown weather layer {layer!r}")


# ---------------------------------------------------------------------------
# Painting
# ---------------------------------------------------------------------------

def _hex_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def ramp_rgb(name: str, unit: np.ndarray) -> np.ndarray:
    """Colour a 0..1 field with a named ramp; returns float RGB 0..255."""
    stops = RAMPS[name]
    positions = np.array([p for p, _ in stops], dtype=np.float32)
    colours = np.array([_hex_rgb(c) for _, c in stops], dtype=np.float32)
    flat = np.clip(np.asarray(unit, dtype=np.float32), 0.0, 1.0).ravel()
    out = np.empty((flat.size, 3), dtype=np.float32)
    for channel in range(3):
        out[:, channel] = np.interp(flat, positions, colours[:, channel])
    return out.reshape(unit.shape + (3,))


def ramp_stops(name: str) -> List[str]:
    return [colour for _, colour in RAMPS[name]]


def _base_image(year: YearData) -> np.ndarray:
    height, width = year.shape
    rgb = np.empty((height, width, 3), dtype=np.float32)
    rgb[:] = SEA_BASE_RGB
    low = np.array(LAND_LOW_RGB, dtype=np.float32)
    high = np.array(LAND_HIGH_RGB, dtype=np.float32)
    shade = year.elevation_shade[..., None]
    land_rgb = low + (high - low) * shade
    rgb[year.land] = land_rgb[year.land]
    return rgb


#: The width a display frame aims at: the radar's canvas. A frame grid
#: narrower than this is drawn at a whole multiple of its size, the colours
#: blended between cells and the coast inked from the finest saved land, so
#: the loop shows a coastline rather than stair-stepped cells.
DISPLAY_WIDTH = 720
MAX_DISPLAY_FACTOR = 4


def display_factor(shape: Tuple[int, int]) -> int:
    """How many display pixels a frame cell becomes along each side."""
    return int(max(1, min(MAX_DISPLAY_FACTOR, DISPLAY_WIDTH // max(int(shape[1]), 1))))


def _bilinear(values: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """Cell-centred bilinear resampling to a larger grid, wrapping east to
    west; works on a (rows, columns) or a (rows, columns, channels) array."""
    height, width = values.shape[:2]
    rows = np.clip((np.arange(shape[0]) + 0.5) * height / shape[0] - 0.5, 0.0, height - 1.0)
    top = np.floor(rows).astype(int)
    bottom = np.minimum(top + 1, height - 1)
    down = (rows - top).astype(np.float32)
    columns = (np.arange(shape[1]) + 0.5) * width / shape[1] - 0.5
    left = np.floor(columns).astype(int)
    across = (columns - left).astype(np.float32)
    right = (left + 1) % width
    left = left % width
    extra = (None,) * (values.ndim - 2)
    upper = values[top][:, left] * (1 - across)[(None, slice(None)) + extra] \
        + values[top][:, right] * across[(None, slice(None)) + extra]
    lower = values[bottom][:, left] * (1 - across)[(None, slice(None)) + extra] \
        + values[bottom][:, right] * across[(None, slice(None)) + extra]
    weight = down[(slice(None), None) + extra]
    return upper * (1 - weight) + lower * weight


def _display_land(year: YearData, shape: Tuple[int, int]) -> np.ndarray:
    """Land at a display grid, from the finest land the world saved."""
    source = year.land_native if year.land_native is not None else year.land
    source = np.asarray(source, dtype=np.float32)
    if source.shape == tuple(shape):
        return source > 0.5
    if source.shape[0] > shape[0]:
        from .grid_sampling import box_grid
        return box_grid(source, shape) > 0.5
    return _bilinear(source, shape) > 0.5


#: The lightest rain a radar layer paints (its unit a hour).
WET_MINIMUM = 0.02


def cover_mask(covers: str, land: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Where a layer's colour is painted: everywhere, sea, land, the shelf
    seas with a value, or (``wet``) wherever something is falling."""
    values = np.asarray(values)
    if covers == "all":
        mask = np.ones(land.shape, dtype=bool)
    elif covers == "sea":
        mask = ~land
    elif covers == "land":
        mask = land.copy()
    elif covers == "wet":
        mask = np.nan_to_num(values) >= WET_MINIMUM
    else:
        mask = (~land) & (np.nan_to_num(values) > 0)
    return mask & np.isfinite(values)


def paint_frame(year: YearData, layer: str, step: int, steps: int,
                ice: bool = True, factor: int = 1, display: bool = False,
                hour: float = 0.0) -> np.ndarray:
    """RGB bytes for one frame of one layer.

    ``factor`` above 1 paints a display frame that many times larger along
    each side: the frame's colours blended between cells and the coast
    inked from the world's finest land. The readings are the frame's own.
    ``display`` (implied by a factor above 1) draws the frame as the radar
    shows it, with the pressure layer's isobars and highs and lows.
    """
    if layer == 'wind_map':
        from .wind_map import paint
        return paint(year, step, steps, tuple(int(factor) * side for side in year.shape), ice=ice)
    spec = LAYERS[layer]
    values = scalar_field(year, layer, step, steps, hour)
    lo, hi = year.bounds[layer]
    unit = np.clip((values - lo) / max(hi - lo, 1e-9), 0.0, 1.0)
    if layer == "rain":
        # Radar convention: the light rain most of a map gets should read,
        # not only the band where the most falls.
        unit = np.power(unit, RAIN_GAMMA)
    colour = ramp_rgb(layer, unit)
    if layer == "day_radar":
        from .synoptic_year import radar_colour
        colour = radar_colour(year, step, steps, hour, unit, colour)
    rgb = _base_image(year)

    covers = spec["covers"]
    mask = cover_mask(covers, year.land, values)
    colour = np.nan_to_num(colour)
    alpha = np.where(mask, LAYER_ALPHA, 0.0)[..., None].astype(np.float32)
    rgb = rgb * (1.0 - alpha) + colour * alpha

    if ice and layer not in NO_ICE_LAYERS:
        from .sea_ice_year import extent_mask
        phase = step_phase(step, steps)
        edge = ice_edge_mask(year, blended_field(year, "temperature", phase),
                             extent_mask(year, phase))
        ice_alpha = np.where(edge, ICE_ALPHA, 0.0)[..., None]
        rgb = rgb * (1.0 - ice_alpha) + np.array(ICE_RGB, dtype=np.float32) * ice_alpha

    if factor > 1 or display:
        return _display_frame(year, layer, step, steps, rgb, mask, covers, int(factor), hour)
    # The coastline is inked last so it reads through every layer, except
    # where a coast-only layer has just painted those very cells.
    ink = year.coast & ~mask if covers == "shelf" else year.coast
    rgb[ink] = COAST_RGB
    if layer == 'hydrography':
        rgb[:] = (229, 231, 232)
        rgb[values == 3] = (108, 165, 202)
        rgb[values == 2] = (52, 130, 192)
        rgb[values == 1] = (19, 101, 180)
    if layer == 'circulation' and year.orbit.get('illumination_mode') != 'fixed':
        from .year_diagnostics import draw_belts
        rgb = draw_belts(np.clip(rgb, 0, 255).astype(np.uint8), year, step_phase(step, steps))
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def _display_frame(year: YearData, layer: str, step: int, steps: int,
                   rgb: np.ndarray, mask: np.ndarray, covers: str,
                   factor: int, hour: float = 0.0) -> np.ndarray:
    """The painted frame blended up ``factor`` times, with a fine coast."""
    values = None
    if layer == 'hydrography':
        values = scalar_field(year, layer, step, steps)
        rgb = np.empty(rgb.shape, dtype=np.float32)
        rgb[:] = (229, 231, 232)
        rgb[values == 3] = (108, 165, 202)
        rgb[values == 2] = (52, 130, 192)
        rgb[values == 1] = (19, 101, 180)
    if layer == 'circulation' and year.orbit.get('illumination_mode') != 'fixed':
        from .year_diagnostics import draw_belts
        rgb = draw_belts(np.clip(rgb, 0, 255).astype(np.uint8), year,
                         step_phase(step, steps)).astype(np.float32)
    height, width = year.shape
    shape = (height * factor, width * factor)
    fine = _bilinear(np.asarray(rgb, dtype=np.float32), shape)
    if layer == "pressure":
        lines = isobar_mask(year, step, steps, shape)
        fine[lines] = fine[lines] * (1 - ISOBAR_ALPHA) + np.array(ISOBAR_RGB) * ISOBAR_ALPHA
    if layer != 'hydrography':
        land = _display_land(year, shape)
        # Both sides of the shore once the frame is drawn up, so the line
        # keeps the weight the cell-sized coast had at the radar's size.
        coast = _coast_mask(land) | (_coast_mask(~land) if factor > 1 else False)
        if covers == "shelf":
            # A coast-only layer keeps the coast cells it painted.
            painted = _bilinear(mask.astype(np.float32), shape) > 0.5
            coast &= ~painted
        fine[coast] = COAST_RGB
    out = np.clip(fine + 0.5, 0, 255).astype(np.uint8)
    if layer == "pressure":
        out = _mark_centres(out, year, step, steps)
    if layer == "tide":
        from .tide_year import ink
        sea = ~_display_land(year, shape)
        out = np.clip(ink(year, out.astype(np.float32), sea) + 0.5, 0, 255).astype(np.uint8)
    if layer in DAY_LAYERS:
        from .synoptic_year import ink_fronts
        out = ink_fronts(year, layer, step, steps, hour, out)
    return out


# ---------------------------------------------------------------------------
# Isobars, highs and lows
# ---------------------------------------------------------------------------

#: The isobars' ink and how strongly it is laid on the colours.
ISOBAR_RGB = (16, 20, 28)
ISOBAR_ALPHA = 0.55
#: Highs and lows are named where the anomaly is at least this many
#: isobar intervals from nought, and the strongest within this many cells.
CENTRE_MIN_INTERVALS = 1.0
CENTRE_WINDOW_DEG = 18.0
#: How far apart two named centres stand, how near a pole none is named,
#: and the most a frame names.
CENTRE_SPACING_DEG = 35.0
CENTRE_POLE_MARGIN_DEG = 8.0
MAX_CENTRES = 16


def isobar_interval(year: YearData) -> float:
    """Hectopascals between isobars: 4, the weather map's convention, or
    2 where the year's departures are small."""
    span = float(year.bounds["pressure"][1])
    return 4.0 if span >= 12.0 else 2.0


def isobar_mask(year: YearData, step: int, steps: int,
                shape: Tuple[int, int]) -> np.ndarray:
    """Pixels where the pressure departure crosses an isobar."""
    values = scalar_field(year, "pressure", step, steps)
    fine = _bilinear(np.asarray(values, dtype=np.float32), shape)
    band = np.floor(fine / isobar_interval(year))
    across = band != np.roll(band, 1, axis=1)
    down = np.zeros_like(across)
    down[1:] = band[1:] != band[:-1]
    return across | down


def _smoothed(values: np.ndarray, passes: int = 3) -> np.ndarray:
    out = np.asarray(values, dtype=np.float64)
    for _ in range(passes):
        padded = np.vstack([out[:1], out, out[-1:]])
        out = (padded[:-2] + padded[1:-1] + padded[2:]) / 3.0
        out = (np.roll(out, 1, axis=1) + out + np.roll(out, -1, axis=1)) / 3.0
    return out


def pressure_centres(year: YearData, step: int, steps: int,
                     *, values=None) -> List[Dict[str, Any]]:
    """The step's highs and lows: the strongest departure within a window,
    at least an isobar interval from nought, in latitude and longitude."""
    values = _smoothed(scalar_field(year, "pressure", step, steps) if values is None else values)
    height, width = values.shape
    reach_rows = max(1, int(round(CENTRE_WINDOW_DEG / (180.0 / height) / 2)))
    reach_cols = max(1, int(round(CENTRE_WINDOW_DEG / (360.0 / width) / 2)))
    highest = values.copy()
    lowest = values.copy()
    for dr in range(-reach_rows, reach_rows + 1):
        rows = np.clip(np.arange(height) + dr, 0, height - 1)
        shifted = values[rows]
        for dc in range(-reach_cols, reach_cols + 1):
            moved = np.roll(shifted, dc, axis=1)
            highest = np.maximum(highest, moved)
            lowest = np.minimum(lowest, moved)
    floor = CENTRE_MIN_INTERVALS * isobar_interval(year)
    latitude = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    # A belt of equal pressure ties all along itself, and the pole row is a
    # seam: take the strongest first and keep the centres apart.
    inside = (np.abs(latitude) < 90.0 - CENTRE_POLE_MARGIN_DEG)[:, None]
    candidates = []
    for kind, picks in (("H", (values >= highest) & (values >= floor)),
                        ("L", (values <= lowest) & (values <= -floor))):
        for row, col in zip(*np.nonzero(picks & inside)):
            candidates.append((abs(float(values[row, col])), kind, int(row), int(col)))
    candidates.sort(reverse=True)
    centres: List[Dict[str, Any]] = []
    for _strength, kind, row, col in candidates:
        lat = float(latitude[row])
        lon = (col + 0.5) * 360.0 / width - 180.0
        near = False
        for kept in centres:
            dlon = abs((lon - kept["lon"] + 180.0) % 360.0 - 180.0) * math.cos(math.radians(lat))
            if math.hypot(dlon, lat - kept["lat"]) < CENTRE_SPACING_DEG:
                near = True
                break
        if near:
            continue
        centres.append({"kind": kind, "hpa": round(float(values[row, col]), 1),
                        "lat": round(lat, 2), "lon": round(lon, 2)})
        if len(centres) >= MAX_CENTRES:
            break
    return centres


def _mark_centres(rgb: np.ndarray, year: YearData, step: int, steps: int) -> np.ndarray:
    """An H over each high and an L over each low, as a weather map marks
    them, on a frame of any size."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.fromarray(rgb, mode=("RGBA" if rgb.shape[2] == 4 else "RGB"))
    draw = ImageDraw.Draw(image)
    height, width = rgb.shape[:2]
    size = max(9, int(round(width / 48)))
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:
        font = ImageFont.load_default()
    for centre in pressure_centres(year, step, steps):
        x = (centre["lon"] + 180.0) / 360.0 * width
        y = (90.0 - centre["lat"]) / 180.0 * height
        ink = (40, 60, 160, 255) if centre["kind"] == "H" else (170, 30, 40, 255)
        draw.text((x, y), centre["kind"], fill=ink[:len(image.mode)], font=font, anchor="mm",
                  stroke_width=max(1, size // 6), stroke_fill=(245, 245, 240, 255)[:len(image.mode)])
    return np.asarray(image)


@functools.lru_cache(maxsize=192)
def _frame_png_cached(path: str, source_stamp: tuple, layer: str, step: int,
                      steps: int, ice: bool, hour: float = 0.0) -> bytes:
    year = _year_data(path, source_stamp)
    from PIL import Image
    rgb = paint_frame(year, layer, step, steps, ice=ice,
                      factor=display_factor(year.shape), display=True, hour=hour)
    buffer = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buffer, format="PNG",
                                          optimize=False, compress_level=6)
    assert_year_current(year)
    return buffer.getvalue()


def frame_png(world_dir: str, layer: str, step: Any = 0,
              steps: Any = DEFAULT_STEPS, ice: bool = True, *, revision: str | None = None,
              hour: Any = 0.0) -> bytes:
    """One frame of the year as PNG bytes at the saved seasonal resolution."""
    if layer not in LAYERS:
        raise ValueError(f"Unknown weather layer {layer!r}")
    count = normalise_steps(steps)
    index = normalise_step(step, count)
    year = load_year(world_dir, revision=revision)
    result = _frame_png_cached(os.path.join(year.source_world, "world_data.npz"),
                              year.source_stamp, layer, index, count, bool(ice),
                              normalise_hour(hour, layer, year))
    assert_year_current(year)
    return result


#: How strongly a layer laid over the World map covers it: the relief and
#: names have to read through the weather, as they do on Windy's map.
OVERLAY_ALPHA = 0.62


def paint_overlay(year: YearData, layer: str, step: int, steps: int,
                  ice: bool = True, factor: int = 1, hour: float = 0.0) -> np.ndarray:
    """RGBA bytes of one frame's colours alone, for laying over the map.

    No sea or land base and no coast: the map under it has its own. Where a
    layer covers only the sea or the shelf, the rest is clear.
    """
    if layer == 'wind_map':
        from .wind_map import paint
        return paint(year, step, steps, tuple(int(factor) * side for side in year.shape),
                     overlay=True, ice=ice)
    spec = LAYERS[layer]
    values = scalar_field(year, layer, step, steps, hour)
    lo, hi = year.bounds[layer]
    unit = np.clip((values - lo) / max(hi - lo, 1e-9), 0.0, 1.0)
    if layer == "rain":
        unit = np.power(unit, RAIN_GAMMA)
    colour = np.nan_to_num(ramp_rgb(layer, unit))
    if layer == "day_radar":
        from .synoptic_year import radar_colour
        colour = radar_colour(year, step, steps, hour, unit, colour)
    covers = spec["covers"]
    mask = cover_mask(covers, year.land, values)
    alpha = np.where(mask, OVERLAY_ALPHA, 0.0).astype(np.float32)
    if ice and layer not in NO_ICE_LAYERS:
        from .sea_ice_year import extent_mask
        phase = step_phase(step, steps)
        edge = ice_edge_mask(year, blended_field(year, "temperature", phase),
                             extent_mask(year, phase))
        colour[edge] = ICE_RGB
        alpha[edge] = ICE_ALPHA
    rgba = np.concatenate([colour, alpha[..., None] * 255.0], axis=2)
    height, width = year.shape
    shape = (height * factor, width * factor)
    if factor > 1:
        rgba = _bilinear(rgba.astype(np.float32), shape)
    if layer == "pressure":
        lines = isobar_mask(year, step, steps, shape)
        rgba[lines, :3] = ISOBAR_RGB
        rgba[lines, 3] = 230.0
    if layer == "tide":
        from .tide_year import ink
        sea = ~_display_land(year, shape)
        rgba = ink(year, rgba, sea, alpha=True)
    if layer in DAY_LAYERS:
        from .synoptic_year import ink_fronts
        rgba = ink_fronts(year, layer, step, steps, hour, rgba, alpha=True)
    out = np.clip(rgba + 0.5, 0, 255).astype(np.uint8)
    if layer == "pressure":
        out = _mark_centres(out, year, step, steps)
    return out


@functools.lru_cache(maxsize=96)
def _overlay_cached(path: str, source_stamp: tuple, layer: str, step: int,
                    steps: int, ice: bool, projection: str, centre: float,
                    hour: float = 0.0) -> bytes:
    year = _year_data(path, source_stamp)
    from PIL import Image
    from .presentation import project_image, turn_source
    rgba = paint_overlay(year, layer, step, steps, ice=ice,
                         factor=display_factor(year.shape), hour=hour)
    image = Image.fromarray(rgba, mode="RGBA")
    if projection != "equirectangular" or centre:
        image = project_image(turn_source(image, centre), projection)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=82, method=4)
    assert_year_current(year)
    return buffer.getvalue()


def overlay_webp(world_dir: str, layer: str, step: Any = 0,
                 steps: Any = DEFAULT_STEPS, ice: bool = True, *,
                 projection: str = "equirectangular", centre_lon: float = 0.0,
                 revision: str | None = None, hour: Any = 0.0) -> bytes:
    """One frame's colours as a WebP with alpha, turned and projected as
    the World map's own sheet is, to lay over it."""
    if layer not in LAYERS:
        raise ValueError(f"Unknown weather layer {layer!r}")
    from .presentation import normalise_projection
    count = normalise_steps(steps)
    index = normalise_step(step, count)
    centre = ((float(centre_lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0
    year = load_year(world_dir, revision=revision)
    result = _overlay_cached(os.path.join(year.source_world, "world_data.npz"),
                             year.source_stamp, layer, index, count, bool(ice),
                             normalise_projection(projection), round(centre, 3),
                             normalise_hour(hour, layer, year))
    assert_year_current(year)
    return result


#: The widest grid a layer's numbers are sent at (layer_values).
VALUE_COLUMNS = 180


def layer_values(world_dir: str, layer: str, step: Any = 0,
                 steps: Any = DEFAULT_STEPS, *, revision: str | None = None,
                 hour: Any = 0.0) -> Dict[str, Any]:
    """One step of a layer as numbers, for reading at the pointer: the
    frame grid, row by row from the north, in the unit the key shows
    (rain in millimetres a day where the world's rain is calibrated)."""
    if layer not in LAYERS:
        raise ValueError(f"Unknown weather layer {layer!r}")
    count = normalise_steps(steps)
    index = normalise_step(step, count)
    year = load_year(world_dir, revision=revision)
    values = np.asarray(scalar_field(year, layer, index, count,
                                     normalise_hour(hour, layer, year)), dtype=np.float64)
    unit = LAYERS[layer]["unit"]
    if layer == "rain" and year.rain_mm_day:
        values = values * year.rain_mm_day
        unit = "mm/d"
    covers = LAYERS[layer]["covers"]
    shown = cover_mask(covers, year.land, values) if covers != "all" else np.isfinite(values)
    # A Full world's frame grid would be megabytes a step; a reading at the
    # pointer is read from at most VALUE_COLUMNS across (two degrees).
    filled = np.where(shown, values, 0.0)
    values = _thin_to(filled, VALUE_COLUMNS // 2, VALUE_COLUMNS)
    shown = _thin_to(shown.astype(np.float32), VALUE_COLUMNS // 2, VALUE_COLUMNS) > 0.5
    rounded = np.where(shown, np.round(values, 2), np.nan)
    assert_year_current(year)
    payload = {
        "layer": layer, "step": index, "steps": count, "unit": unit,
        "rows": int(values.shape[0]), "cols": int(values.shape[1]),
        "values": [None if not np.isfinite(v) else float(v) for v in rounded.ravel()],
    }
    if layer == "sea_temperature":
        from .loop_layers import sea_anomaly
        anomaly = sea_anomaly(year)
        if anomaly is not None:
            finite = np.isfinite(anomaly)
            thin = _thin_to(np.where(finite, anomaly, 0.0), VALUE_COLUMNS // 2, VALUE_COLUMNS)
            mask = _thin_to(finite.astype(np.float32), VALUE_COLUMNS // 2, VALUE_COLUMNS) > 0.5
            payload["anomaly"] = [
                None if not bit else float(value)
                for bit, value in zip(mask.ravel(), np.round(thin, 2).ravel())]
            payload["anomaly_unit"] = "C"
    return payload


# ---------------------------------------------------------------------------
# Vectors for particles
# ---------------------------------------------------------------------------

def vectors(world_dir: str, kind: str = "wind", step: Any = 0,
            steps: Any = DEFAULT_STEPS,
            columns: Any = DEFAULT_VECTOR_COLUMNS, *, revision: str | None = None) -> Dict[str, Any]:
    """A thinned vector field for drawing particles."""
    if kind not in ("wind", "current", 'ice_drift'):
        raise ValueError("kind must be wind, current or ice_drift")
    count = normalise_steps(steps)
    index = normalise_step(step, count)
    try:
        width = int(columns)
    except (TypeError, ValueError) as exc:
        raise ValueError("columns must be a whole number") from exc
    if width < 36 or width > MAX_VECTOR_COLUMNS:
        raise ValueError(f"columns must be between 36 and {MAX_VECTOR_COLUMNS}")
    year = load_year(world_dir, revision=revision)
    phase = step_phase(index, count)
    if kind in ("wind", 'ice_drift'):
        u = blended_field(year, "wind_u", phase)
        v = blended_field(year, "wind_v", phase)
        sea_only = False
        if kind == 'ice_drift':
            from .sea_ice_year import drift
            u, v = drift(year, phase)
            sea_only = True
    else:
        if year.current_u is None:
            raise LookupError(Text("This world has no saved ocean currents"))
        u, v = year.current_u, year.current_v
        sea_only = True
    from .field_schema import CURRENT_UNITS, CURRENT_BASIS
    rows = width // 2
    # Winds are in m/s; currents are normalized relative vectors.
    decimals = 3 if kind == 'ice_drift' else 1 if kind == 'wind' else 2
    u_thin = _thin_to(u, rows, width)
    v_thin = _thin_to(v, rows, width)
    payload = {
        "schema_version": WEATHER_YEAR_SCHEMA_VERSION,
        "kind": kind,
        "source_revision": year.source_revision,
        "step": index,
        "steps": count,
        "rows": int(u_thin.shape[0]),
        "cols": int(u_thin.shape[1]),
        "speed_reference": round(float(_ice_speed_reference(year) if kind == 'ice_drift'
                                       else year.speed_reference.get(kind, 1.0)), 3),
        "units": CURRENT_UNITS if kind == 'current' else 'm/s',
        "basis": OVERLAYS['ice_drift']['note'] if kind=='ice_drift' else "Saved seasonal near-surface wind" if kind == "wind" else CURRENT_BASIS,
        "u": np.round(u_thin, decimals).tolist(),
        "v": np.round(v_thin, decimals).tolist(),
    }
    if sea_only:
        if kind == 'ice_drift':
            from .sea_ice_year import extent_mask
            domain = extent_mask(year, phase) & ~year.land & ~year.coast
        else:
            domain = ~year.land
        sea = _thin_to(domain.astype(np.float32), rows, width) > (0.75 if kind=='ice_drift' else 0.5)
        payload["sea"] = sea.astype(int).tolist()
    if kind=='wind':
        rain=blended_field(year,'precip_raw',phase)
        payload['cloud']=np.round(np.clip(_thin_to(rain,rows,width)/max(year.bounds['rain'][1],1e-6),0,1),2).tolist()
    assert_year_current(year)
    return payload


def _ice_speed_reference(year: YearData) -> float:
    """A typical fast ice drift, m/s: Nansen's share of a strong wind plus a
    strong current."""
    from .sea_ice_year import CURRENT_MS_PER_UNIT, WIND_SHARE
    current = year.speed_reference.get("current", 0.0) if year.current_u is not None else 0.0
    return year.speed_reference.get("wind", 1.0) * WIND_SHARE + CURRENT_MS_PER_UNIT * current


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

def _frame_divisor() -> int:
    from .climate import SEASONAL_FRAME_DIVISOR
    return int(SEASONAL_FRAME_DIVISOR)


def _aurora(world_dir: str) -> Optional[Dict[str, Any]]:
    """The saved sky scenario's auroral oval, or None when its setup cannot
    be read (the year plays without it)."""
    from .sky_observatory import aurora_oval
    try:
        return aurora_oval(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def year_index(world_dir: str, steps: Any = DEFAULT_STEPS) -> Dict[str, Any]:
    """Everything the player needs to scrub and play the year."""
    from .loop_layers import ready as loop_ready
    from .year_diagnostics import available as diagnostic_available
    count = normalise_steps(steps)
    try:
        year = load_year(world_dir)
    except LookupError as exc:
        return {
            "schema_version": WEATHER_YEAR_SCHEMA_VERSION,
            "available": False,
            **unavailable_note(exc),
        }
    calendar = year.calendar
    from .disc_worlds import disc_of
    disc = None if year.flat_world else disc_of(world_dir)
    layers = []
    for key, spec in LAYERS.items():
        if key == 'circulation' and year.orbit.get('illumination_mode') == 'fixed':
            continue  # terrestrial zonal belts are inapplicable to fixed-star illumination
        if key in ('circulation', 'itcz') and year.flat_world:
            continue  # a flat world's sun makes no latitude belts
        if key == "storm" and year.flat_world:
            spec = {**spec, "note": Text(
                "Sea warm enough to feed a cyclone where the sheet spins "
                "hard enough for one to form. A climatology, not a storm.")}
        elif key == "storm" and disc is not None:
            spec = {**spec, "note": Text(
                "Sea warm enough to feed a cyclone where the disc spins "
                "hard enough for one to form, nearer the rim than the hub. "
                "A climatology, not a storm.")}
        if key == "sea_temperature" and year.flat_world:
            spec = {**spec, "note": Text(
                "Sea surface temperature for that step, from the saved "
                "seasonal temperature over the sea. The reading also gives "
                "the circulation anomaly, the saved departure from that "
                "band of the sheet's own sea.")}
        elif key == "sea_temperature" and disc is not None:
            spec = {**spec, "note": Text(
                "Sea surface temperature for that step, from the saved "
                "seasonal temperature over the sea. The reading also gives "
                "the circulation anomaly, the saved departure from that "
                "ring's own sea.")}
        if key == "overturning" and year.flat_world:
            spec = {**spec, "note": Text(
                "The model's overturning limb, in Sverdrups, from the saved "
                "westerlies of the mid-sheet. A profile across the sheet of "
                "the upper limb over the sea, not a measured deep current.")}
        elif key == "overturning" and disc is not None:
            spec = {**spec, "note": Text(
                "The model's overturning limb, in Sverdrups, from the saved "
                "westerlies of the mid-disc. A profile from hub to rim of "
                "the upper limb over the sea, not a measured deep current.")}
        if key == "circulation" and disc is not None:
            spec = {**spec, "note": Text(
                "Saved surface-pressure anomaly with the warm-rim low, "
                "mid-disc highs, hubward fronts and hub highs located along "
                "each spoke from the hub. The model's cells are a "
                "surface-belt schematic; the hub vortex is a separate "
                "thermal-wind index read with the storms of the year.")}
        if key == "itcz" and year.orbit.get("illumination_mode") == "fixed":
            spec = {**spec, "label": Text("Stationary heating footprint"), "moves": False,
                    "note": Text("Projected stellar illumination proxy; stationary in longitude, "
                                 "not a simulated ITCZ or convergence diagnosis.")}
        solved_tide = None
        if key in TIDE_LAYERS:
            from .tide_year import state as tide_state
            solved_tide = tide_state(year)
            if key == "sea_level" and solved_tide is None:
                continue
            if key == "tide" and solved_tide is not None:
                spec = {**spec, "note": Text(
                    "Range between low and high water at springs, from the tide "
                    "solved on this world's sea floor. Pale lines join the places "
                    "high water reaches together, twelve to a cycle of the main "
                    "tide; gold rings are amphidromes, where the tide wheels round "
                    "a point that hardly rises at all.")}
        lo, hi = year.bounds[key]
        unit = spec["unit"]
        if key == "rain" and year.rain_mm_day:
            # The scale in millimetres a day; the colours are the same.
            spec = {**spec, "note": Text("Rain in millimetres a day of this world, "
                                         "brightest where the most falls in that "
                                         "part of the year.")}
            lo, hi, unit = lo * year.rain_mm_day, hi * year.rain_mm_day, "mm/d"
        if key == "day_radar" and not year.rain_mm_day:
            unit = "rel"
        layers.append({
            "id": key,
            "label": spec["label"],
            "unit": unit,
            "covers": spec["covers"],
            "moves": spec["moves"],
            "hourly": bool(spec.get("hourly")),
            "group": spec.get("group", "year"),
            "note": spec["note"],
            "min": round(lo, 2),
            "max": round(hi, 2),
            "stops": ramp_stops(key),
            "available": ((key != "tide" or year.coastal_tide_m is not None
                           or solved_tide is not None)
                and (key not in DIAGNOSTICS or diagnostic_available(year, key))
                and loop_ready(year, key)),
        })
        # The label and note in the reader's language (world/ui_text.py).
        said = messages(spec, ("label", "note"))
        if said:
            layers[-1]["i18n"] = said
        if key == 'wind_map':
            from .ui_text import sidecars
            from .wind_map import key as wind_key
            layers[-1]['key'] = sidecars(wind_key(year))
    overlays = []
    for key, spec in OVERLAYS.items():
        overlays.append({
            "id": key, "label": spec["label"], "kind": spec["kind"],
            "note": spec["note"],
            "available": key != "current" or year.current_u is not None,
        })
    height, width = year.shape
    payload = {
        "schema_version": WEATHER_YEAR_SCHEMA_VERSION,
        "available": True,
        "source_revision": year.source_revision,
        "reading_version": WEATHER_READING_VERSION,
        "steps": count,
        "shape": [int(height), int(width)],
        # A flat world's own proportions, which its picture is drawn in.
        **({"sheet_km": [round(year.sheet.width_km, 1), round(year.sheet.height_km, 1)]}
           if year.sheet is not None else {}),
        "solved_seasons": list(year.seasons),
        "seasonal_frame_version": year.seasonal_frame_version,
        "legacy_cropped_extent": year.legacy_cropped_extent,
        "simulation_grid_shape": list(year.native_shape) if year.native_shape else None,
        "dates": [step_date(year, step, count) for step in range(count)],
        "layers": layers,
        "overlays": overlays,
        "speed_reference": {k: round(float(v), 3)
                            for k, v in year.speed_reference.items()},
        "freezing_onset_c": round(year.freezing_onset_c, 2),
        # The Sky window's auroral oval, drawn over the year's map.
        "aurora": _aurora(world_dir),
        "calendar": {
            "year_days": calendar.get("year", {}).get("days"),
            "day_hours": calendar.get("day", {}).get("hours"),
            "month_days": (calendar.get("month") or {}).get("synodic_days"),
            "seasons": calendar.get("seasons"),
        },
    }
    note = [Text("A year read from this world's solved climate. Steps "
                 "between the solved seasons blend two real moments; "
                 "nothing here was simulated anew, and nothing here is "
                 "a forecast. Frames are {width} × {height} cells, "
                 "finer display does not add climate detail.", width=int(width), height=int(height)),
            Text("These legacy frames use a cropped extent. Re-simulate for full coverage.")
            if year.legacy_cropped_extent else Text("The cell inspector reads the full grid.")]
    from .calendar import counted_day_note
    counted = counted_day_note(calendar)
    if counted:
        payload["calendar"]["turn_hours"] = calendar["day"]["turn_hours"]
        note.append(counted)
    if year.orbit.get("illumination_mode") == "fixed":
        # The steps are moments of the year, never hours of a day: under a
        # star that never moves there is no day and night to step through.
        payload["diurnal_cycle"] = False
        note.append(Text("The star never moves over this world, so no step "
                         "has a day or a night: the lit side, the twilight "
                         "band and the dark side stay where they are all year."))
    if year.orbit.get("exomoon_eclipses"):
        note.append(Text("The giant host eclipses the near side's noon once an orbit "
                         "on the dates marked eclipse season. The frames are seasonal "
                         "means: they hold its eclipses and its light as averages, not "
                         "as hours."))
    payload["note"] = Joined(note, " ")
    payload["i18n"] = {"note": payload["note"].message()}
    assert_year_current(year)
    return payload
