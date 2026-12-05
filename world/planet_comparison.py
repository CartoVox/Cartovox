"""A saved world beside Earth, figure by figure.

Read-only over the world's saved config and fields: its size, gravity,
day, year, tilt and orbit as the author set them, and its mean
temperature, rain, land, ice, heights and moon as the simulation left
them. Each row carries the world's value, Earth's and how many times
Earth's the world's is, so the Sky & planet window can draw both planets to
scale and say plainly which way the world differs.

Earth's figures are NASA's Earth Fact Sheet (radius, gravity, day, year,
tilt, eccentricity, solar constant, surface pressure, the Moon), the
NOAA global mean surface temperature of the 20th century (13.9 °C), and
commonly cited means for the rest (29.2 % land, about 1,000 mm of
rain a year over the whole globe, 840 m mean land height, 15.7 million km²
of ice sheets, Everest 8,849 m, the Challenger Deep -10,935 m, the Nile
6,650 km).
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

#: Earth's figure for each row, in the row's unit.
EARTH: Dict[str, float] = {
    "radius_km": 6371.0,
    "surface_area_mkm2": 510.1,
    "gravity_ms2": 9.81,
    "day_hours": 24.0,
    "year_earth_days": 365.25,
    "year_local_days": 365.25,
    "axial_tilt_deg": 23.44,
    "eccentricity": 0.0167,
    "starlight_wm2": 1361.0,
    "surface_pressure_bar": 1.013,
    "mean_temperature_c": 13.9,
    "mean_rain_mm": 1000.0,
    "land_pct": 29.2,
    "ice_sheet_mkm2": 15.7,
    "mean_land_height_m": 840.0,
    "highest_m": 8849.0,
    "deepest_m": -10935.0,
    "moon_mass": 1.0,
    "moon_distance_km": 384400.0,
    "month_local_days": 29.53,
    "longest_river_km": 6650.0,
}

#: Rows whose change is a difference, not a ratio: degrees of temperature
#: or tilt, and an eccentricity, where Earth's own is near nought.
DIFFERENCE_ROWS = frozenset({"mean_temperature_c", "axial_tilt_deg", "eccentricity"})


def _read_json(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            body = json.load(handle)
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _area_weights(rows: int) -> np.ndarray:
    """Each grid row's share of the sphere (equal-angle rows)."""
    centres = (90.0 - (np.arange(rows) + 0.5) * 180.0 / rows) * math.pi / 180.0
    return np.cos(centres)[:, None]


def _weighted_mean(values: np.ndarray, weights: np.ndarray,
                   mask: Optional[np.ndarray] = None) -> Optional[float]:
    weight = np.broadcast_to(weights, values.shape).astype(np.float64)
    finite = np.isfinite(values)
    if mask is not None:
        finite &= mask
    total = float(weight[finite].sum())
    if total <= 0:
        return None
    return float((values[finite] * weight[finite]).sum() / total)


def _measured(world_dir: str) -> Dict[str, Optional[float]]:
    """The simulation's figures, area-weighted over the sphere."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.exists(path):
        raise FileNotFoundError("This world has no saved fields to compare yet")
    out: Dict[str, Optional[float]] = {}
    with np.load(path, allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool) if "land" in data.files else None
        elevation = np.asarray(data["elevation"], dtype=np.float64) if "elevation" in data.files else None
        shape = (land if land is not None else elevation).shape
        weights = _area_weights(shape[0])
        if "temp_annual" in data.files:
            out["mean_temperature_c"] = _weighted_mean(
                np.asarray(data["temp_annual"], dtype=np.float64), weights)
        if "precip_annual" in data.files:
            out["mean_rain_mm"] = _weighted_mean(
                np.asarray(data["precip_annual"], dtype=np.float64), weights)
        if elevation is not None:
            out["highest_m"] = float(np.nanmax(elevation))
            out["deepest_m"] = float(np.nanmin(elevation))
            if land is not None and land.any():
                out["mean_land_height_m"] = _weighted_mean(elevation, weights, land)
    return out


def _starlight_wm2(planet: Mapping[str, Any], config: Mapping[str, Any]) -> Optional[float]:
    """The year's sunlight the climate ran on, on Earth's scale: the saved
    orbit holds it in the app's own units (world/orbit.py
    ``climate_irradiance_wm2``), where Earth's 1361 W/m2 is 1395."""
    from .orbit import author_irradiance_wm2
    state = planet.get("orbital_state")
    saved = _number(state.get("annual_mean_stellar_flux_wm2")) if isinstance(state, dict) else None
    if saved is not None:
        return float(author_irradiance_wm2(saved))
    return _number(config.get("stellar_irradiance_wm2"))


def compare(world_dir: str) -> Dict[str, Any]:
    """The world's rows beside Earth's."""
    config = _read_json(os.path.join(world_dir, "world_config.json"))
    summary = _read_json(os.path.join(world_dir, "world_summary.json"))
    planet = summary.get("planet") if isinstance(summary.get("planet"), dict) else {}
    measured = _measured(world_dir)
    runaway = planet.get("runaway_greenhouse") if isinstance(
        planet.get("runaway_greenhouse"), dict) else {}

    radius = _number(config.get("radius_km")) or EARTH["radius_km"]
    day_hours = _number(config.get("day_length_hours")) or 24.0
    year_days = _number(config.get("year_length_days")) or 365.25
    world: Dict[str, Optional[float]] = {
        "radius_km": radius,
        "surface_area_mkm2": 4 * math.pi * radius ** 2 / 1e6,
        "gravity_ms2": _number(config.get("gravity")),
        "day_hours": day_hours,
        "year_local_days": year_days,
        "year_earth_days": year_days * day_hours / 24.0,
        "axial_tilt_deg": _number(config.get("axial_tilt_deg")),
        "eccentricity": _number(config.get("orbital_eccentricity")),
        "starlight_wm2": _starlight_wm2(planet, config),
        # The air the climate was solved under: a runaway greenhouse's, if
        # it boiled the seas away (world/runaway_greenhouse.py).
        "surface_pressure_bar": (_number(runaway.get("surface_pressure_bar"))
                                 if runaway.get("applied")
                                 else _number(config.get("surface_pressure_bar"))),
        "land_pct": (_number(planet.get("land_fraction")) or 0.0) * 100.0
        if planet.get("land_fraction") is not None else None,
        "ice_sheet_mkm2": (_number(planet.get("ice_sheet_area_km2")) / 1e6)
        if _number(planet.get("ice_sheet_area_km2")) is not None else None,
        "longest_river_km": _number(
            (summary.get("river_diagnostics") or {}).get("longest_channel_km")),
        **measured,
    }
    # The moon: none for a moonless world; its month is the synodic one in
    # the world's own days (world/calendar.py).
    moon_mass = _number(config.get("moon_mass_lunar"))
    moonless = moon_mass is None or moon_mass <= 0
    if not moonless:
        from .calendar import synodic_period_days
        orbit = _number(config.get("moon_orbital_period_days")) or 0.0
        month = synodic_period_days(orbit, year_days) if orbit > 0 else None
        world["moon_mass"] = moon_mass
        world["moon_distance_km"] = _number(config.get("moon_distance_km"))
        world["month_local_days"] = month if month is not None and math.isfinite(month) else None
    rows: List[Dict[str, Any]] = []
    for key, earth in EARTH.items():
        value = world.get(key)
        if value is None:
            if key.startswith("moon") or key == "month_local_days":
                rows.append({"id": key, "world": None, "earth": earth, "ratio": None,
                             "difference": None, "moonless": moonless})
            continue
        row: Dict[str, Any] = {"id": key, "world": round(float(value), 4),
                               "earth": earth, "difference": round(float(value) - earth, 4)}
        row["ratio"] = (round(float(value) / earth, 4)
                        if key not in DIFFERENCE_ROWS and earth else None)
        rows.append(row)
    shape = str(config.get("world_shape") or "globe")
    return {
        "schema_version": 1,
        "world_shape": shape,
        "rotation": str(config.get("rotation_direction") or "prograde"),
        "exomoon": bool(config.get("exomoon_enabled")),
        "rows": rows,
        # What "Let the seas boil away" did, in plain words; absent with it off.
        **({"runaway_greenhouse": {key: runaway.get(key) for key in (
            "applied", "stage", "note", "outcome", "peoples", "i18n")}} if runaway else {}),
        "source": ("Earth: NASA Earth Fact Sheet; NOAA 20th-century mean "
                   "surface temperature; commonly cited means for land, rain, "
                   "heights, ice sheets and the Nile."),
    }
