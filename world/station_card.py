"""One place as a weather station would post it.

Wind, temperature and the year's rain are the saved fields. Humidity and
cloud use the column the cloud picture already uses, when that season's
moisture was saved; otherwise cloud is only the rain-linked cover. Pressure
is reported only when the saved value is a sea-level pressure, never an
anomaly presented as the reading. Tide height is the saved coastal range.
The hour of the next high water is not modelled, so the card gives the
tide's period instead. Sunrise is the almanac's clock for the middle day
of the year, unless a day is asked for. Nothing here writes the world.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

import numpy as np

from .hover_reading import SEASONS, read_point

SCHEMA_VERSION = 1
#: A saved pressure inside this band is sea-level pressure in hPa. Outside
#: it, a value in pascals is converted; anything else is left unsaid.
PRESSURE_HPA = (400.0, 1100.0)
PRESSURE_PA = (40_000.0, 110_000.0)


def _cell(field, latitude: float, longitude: float) -> Optional[float]:
    if field is None:
        return None
    grid = np.asarray(field)
    if grid.ndim < 2:
        return None
    height, width = grid.shape[:2]
    if height < 1 or width < 1:
        return None
    lat = max(-90.0, min(90.0, float(latitude)))
    lon = ((float(longitude) + 180.0) % 360.0) - 180.0
    row = min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))
    col = min(width - 1, max(0, int((lon + 180.0) / 360.0 * width)))
    value = float(grid[row, col])
    return value if math.isfinite(value) else None


def _pressure_hpa(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    if PRESSURE_HPA[0] <= value <= PRESSURE_HPA[1]:
        return round(value, 1)
    if PRESSURE_PA[0] <= value <= PRESSURE_PA[1]:
        return round(value / 100.0, 1)
    return None


#: The saved fields a station reads, per world, kept between clicks (as
#: hover_reading keeps its own): opening world_data.npz on every click
#: decompressed whole-world grids to read one cell.
_STATION_FIELDS: Dict[Any, Dict[str, Any]] = {}
_STATION_FIELDS_LIMIT = 2


def _station_fields(world_dir: str) -> Dict[str, Any]:
    from .freshness import input_stamp
    real = os.path.realpath(world_dir)
    key = (real, input_stamp(real, ("world_data.npz",)))
    cached = _STATION_FIELDS.get(key)
    if cached is not None:
        return cached
    path = os.path.join(real, "world_data.npz")
    fields: Dict[str, Any] = {}
    if os.path.isfile(path):
        wanted = ["pressure", "mslp_hpa", "coastal_tidal_range_m"]
        for season in SEASONS:
            wanted += [f"season_{season}_temperature", f"season_{season}_pressure"]
        with np.load(path, allow_pickle=False) as data:
            names = set(data.files)
            for name in wanted:
                if name in names:
                    fields[name] = np.asarray(data[name])
            for season in SEASONS:
                moist = [f"season_{season}_moisture_{part}" for part in ("ocean", "recycled")]
                if set(moist).issubset(names):
                    fields[f"season_{season}_moisture"] = sum(
                        np.asarray(data[name], dtype=np.float32) for name in moist)
    for stale in [k for k in _STATION_FIELDS if k[0] == real]:
        _STATION_FIELDS.pop(stale, None)
    if len(_STATION_FIELDS) >= _STATION_FIELDS_LIMIT:
        _STATION_FIELDS.pop(next(iter(_STATION_FIELDS)))
    _STATION_FIELDS[key] = fields
    return fields


def _optional_fields(world_dir: str, latitude: float, longitude: float,
                     season: Optional[str]) -> Dict[str, Optional[float]]:
    found: Dict[str, Optional[float]] = {
        "season_temperature_c": None,
        "moisture": None,
        "pressure_hpa": None,
        "tide_range_m": None,
    }
    if not os.path.isfile(os.path.join(world_dir, "world_data.npz")):
        return found
    fields = _station_fields(world_dir)
    if season in SEASONS:
        found["season_temperature_c"] = _cell(
            fields.get(f"season_{season}_temperature"), latitude, longitude)
        found["moisture"] = _cell(fields.get(f"season_{season}_moisture"), latitude, longitude)
        pressure_name = f"season_{season}_pressure"
    else:
        pressure_name = "pressure"
    for name in (pressure_name, "pressure", "mslp_hpa"):
        if name in fields:
            found["pressure_hpa"] = _pressure_hpa(_cell(fields[name], latitude, longitude))
            if found["pressure_hpa"] is not None:
                break
    coast = fields.get("coastal_tidal_range_m")
    if coast is not None:
        from .place_almanac import _coast_tide
        found["tide_range_m"] = _coast_tide(
            world_dir, latitude, longitude, field=np.asarray(coast, dtype=np.float32))
    return found


def _sky(world_dir: str, latitude: float, day_number: Optional[float]) -> Dict[str, Any]:
    """Sunrise on one day, and the hours from one high water to the next."""
    out: Dict[str, Any] = {"sunrise": None, "sunrise_day": None, "high_water_every_hours": None}
    try:
        from .calendar import world_calendar
        from .config import load_saved_config
        from .gazetteer import season_tilt
        from .manifest import read_json
        from .place_almanac import sun_on
        from .tides import semidiurnal_period_hours
        raw = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        cfg, _report = load_saved_config(raw)
        calendar = world_calendar(world_dir, cfg)
        year_days = float(calendar["year"]["days"])
        day_hours = float(calendar["day"]["hours"])
        if not (math.isfinite(year_days) and year_days > 1 and math.isfinite(day_hours) and day_hours > 0):
            return out
        day = float(day_number) if day_number is not None else year_days / 2.0
        day = min(max(day, 1.0), year_days)
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        tilt = season_tilt((summary.get("planet") or {}), raw if isinstance(raw, dict) else {})
        sun = sun_on(calendar, year_days, float(tilt), day_hours, latitude, day)
        # On a slow world the sun is up for days on end: no hour of a day is
        # its rising.
        if not calendar["day"].get("per_turn"):
            out["sunrise"] = sun.get("sunrise")
            out["sunrise_day"] = round(day, 1)
        out["year_days"] = year_days
        period = semidiurnal_period_hours(
            float(cfg.day_length_hours), float(cfg.moon_orbital_period_days),
            float(cfg.moon_mass_lunar), cfg)
        if math.isfinite(period) and period > 0:
            out["high_water_every_hours"] = round(float(period), 2)
    except (OSError, KeyError, TypeError, ValueError):
        return out
    return out


def _solved_high(world_dir: str, latitude: float, longitude: float,
                 day: Optional[float]) -> Optional[Dict[str, Any]]:
    """The next high water from a tide that is already solved.

    A click does not start a solve: without the derived cache there is no
    harbour hour to name.
    """
    from .tide_solver import CACHE_DIR, CACHE_FILE
    if not os.path.isfile(os.path.join(world_dir, CACHE_DIR, CACHE_FILE)):
        return None
    try:
        from .place_almanac import clock
        from .tide_year import harbour_day
        from .weather_year import load_year
        year = load_year(world_dir)
        when = 1.0 if day is None else float(day)
        table = harbour_day(
            year, (90.0 - latitude) / 180.0, (longitude + 180.0) / 360.0, when)
    except (OSError, KeyError, TypeError, ValueError):
        return None
    highs = (table or {}).get("high_waters") or []
    if not highs:
        return None
    first = highs[0]
    return {
        "next_high_water": clock(first.get("hour")),
        "next_high_water_m": first.get("height_m"),
        "tide_range_m": table.get("range_today_m"),
    }


def read(world_dir: str, latitude: float, longitude: float,
         season: Optional[str] = None, day: Optional[float] = None) -> Dict[str, Any]:
    """The station's numbers for one place. Reads saved fields and writes nothing."""
    lat = max(-90.0, min(90.0, float(latitude)))
    lon = ((float(longitude) + 180.0) % 360.0) - 180.0
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise ValueError("A station needs a finite latitude and longitude")
    place = read_point(world_dir, lat, lon, season if season in SEASONS else None)
    extra = _optional_fields(world_dir, lat, lon, season if season in SEASONS else None)
    sky = _sky(world_dir, lat, day)
    wind = place.get("wind")
    temperature = extra["season_temperature_c"]
    basis = "season" if temperature is not None else "annual"
    if temperature is None:
        temperature = place.get("temperature_c")
    annual_rain = place.get("precipitation_mm")
    year_days = sky.get("year_days") or 365.25
    rain = None if annual_rain is None else round(float(annual_rain) / float(year_days), 2)
    humidity = None
    cloud = None
    cloud_basis = None
    if extra["moisture"] is not None and temperature is not None:
        from .climate import STORM_TRACK_SATURATION, magnus_qsat
        from .satellite_clouds import layer_cover
        capacity = float(np.asarray(magnus_qsat(np.array([temperature], dtype=np.float64))).reshape(-1)[0])
        capacity *= float(STORM_TRACK_SATURATION)
        humidity = round(max(0.0, min(1.5, extra["moisture"] / max(capacity, 1e-6))), 3)
        cloud = round(float(np.asarray(layer_cover(np.array([min(humidity, 1.0)]))).reshape(-1)[0]), 3)
        cloud_basis = "column"
    elif rain is not None:
        from .satellite_clouds import raining_cover
        cloud = round(float(np.asarray(raining_cover(np.array([max(rain, 0.0)]))).reshape(-1)[0]), 3)
        cloud_basis = "rain"
    solved = _solved_high(world_dir, lat, lon, sky.get("sunrise_day"))
    if solved and solved.get("tide_range_m") is not None:
        extra["tide_range_m"] = solved["tide_range_m"]
    limits = []
    if humidity is None:
        limits.append("no-humidity")
    if extra["pressure_hpa"] is None:
        limits.append("no-pressure")
    if solved and solved.get("next_high_water"):
        pass
    elif sky.get("high_water_every_hours") is not None:
        limits.append("tide-hour")
    if sky.get("sunrise") is None:
        limits.append("no-sunrise")
    posted = {
        "schema_version": SCHEMA_VERSION,
        "cell": place.get("cell"),
        "wind": None if not wind else {
            "from": wind.get("from"),
            "speed_m_s": wind.get("speed"),
        },
        "temperature_c": None if temperature is None else round(float(temperature), 1),
        "temperature_basis": basis if temperature is not None else None,
        "humidity": humidity,
        "cloud": cloud,
        "cloud_basis": cloud_basis,
        "rain_mm_day": rain,
        "rain_basis": None if rain is None else "year-mean",
        "pressure_hpa": extra["pressure_hpa"],
        "tide_range_m": None if extra["tide_range_m"] is None else round(float(extra["tide_range_m"]), 2),
        "next_high_water": None if not solved else solved.get("next_high_water"),
        "next_high_water_m": None if not solved else solved.get("next_high_water_m"),
        "high_water_every_hours": sky.get("high_water_every_hours"),
        "sunrise": sky.get("sunrise"),
        "sunrise_day": sky.get("sunrise_day"),
        "limits": limits,
    }
    return posted
