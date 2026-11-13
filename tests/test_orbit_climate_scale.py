"""An orbit typed in from a real planet gives that planet's kind of climate.

A tester entered their own planet's numbers for "a precessing gyroscopic
orbit" and found the weather wrecked until they went back to Earth's. The
audit found the wobble itself sound (a cycle of thousands of years reaches
one year's weather only through where the closest approach falls), but the
temperature scale stretched every tilt's own sunlight onto the calibrated
equator and pole temperatures: a 45-degree tilt kept Earth's whole
equator-to-pole fall on a sixth of its sunlight contrast, and past 54 degrees
the wide equator took the polar temperature and the planet froze. These pin
a tilt beyond the calibrated one to the calibrated tilt's scale, leave every
tilt up to it as it was, and hold Earth's own orbit, entered number by
number, to the default world's climate.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.climate import CALIBRATED_TILT_DEG, Climate
from world.config import CONFIG
from world.orbit import (fixed_orbital_state, periapsis_longitude_from_phase,
                         precessed_periapsis_phase_deg)
from world.sphere import Grid

#: Earth's orbit as an author would type it from a reference book: the tilt,
#: the eccentricity, the closest approach in early January, the 25,772-year
#: wobble, the orbit's 112,000-year turn and the 22.1-24.5 degree tilt swing
#: over 41,000 years, built in a year away from the cycle's start.
EARTH_ORBIT = {
    "axial_tilt_deg": 23.44, "orbital_eccentricity": 0.0167,
    "longitude_of_periapsis_deg": 103.0, "precession_period_years": 25_772.0,
    "precession_year": 2026.0, "apsidal_precession_period_years": 112_000.0,
    "obliquity_cycle_amplitude_deg": 1.2, "obliquity_cycle_period_years": 41_000.0,
}


def _ocean_climate(**changes):
    grid = Grid(144, 72, CONFIG.radius_km)
    elevation = np.full(grid.lat2d.shape, -3000.0)
    cfg = dataclasses.replace(CONFIG, width=144, height=72, **changes)
    climate = Climate(grid, cfg, elevation, elevation > 0.0)
    climate._precompute_annual()
    return grid, climate


def _band(grid, field, low, high):
    lat = np.abs(grid.lat2d_deg)
    mask = (lat >= low) & (lat <= high)
    return float(np.average(field[mask], weights=grid.cell_area_km2[mask]))


def test_the_calibrated_tilt_reads_its_own_sunlight_unchanged():
    grid, climate = _ocean_climate()
    assert CONFIG.axial_tilt_deg == CALIBRATED_TILT_DEG
    # The very same array, so the default world's numbers cannot move.
    assert climate._calibrated_annual_sunlight(
        np.linspace(0.0, 1.0, 12, endpoint=False), np.full(12, 1 / 12),
        climate.q_annual) is climate.q_annual
    assert climate._shape_sun == climate._insol_ref
    # A planet turned over to the same seasons keeps them too.
    _grid, turned = _ocean_climate(axial_tilt_deg=180.0 - CALIBRATED_TILT_DEG)
    assert turned._shape_sun == turned._insol_ref


@pytest.mark.parametrize("tilt", [30.0, 35.0, 45.0, 54.0, 60.0, 68.44, 97.77])
def test_the_planets_warmth_holds_whatever_its_tilt(tilt):
    """The year's sunlight over the whole planet does not depend on the tilt,
    so neither should its mean warmth: 60 degrees used to come out 18 °C
    colder than the default, a third of it under ice."""
    grid, reference = _ocean_climate()
    _grid, tilted = _ocean_climate(axial_tilt_deg=tilt)
    area = grid.cell_area_km2
    level = float(np.average(reference._annual_base, weights=area))
    assert float(np.average(tilted._annual_base, weights=area)) == pytest.approx(level, abs=2.0)
    assert tilted.realized_ice_fraction < 0.15


def test_the_fall_from_equator_to_pole_follows_the_sunlights():
    grid, _earth = _ocean_climate()
    falls = {}
    for tilt in (CALIBRATED_TILT_DEG, 35.0, 45.0, 82.0):
        _grid, climate = _ocean_climate(axial_tilt_deg=tilt)
        falls[tilt] = (_band(grid, climate._annual_base, 0.0, 10.0)
                       - _band(grid, climate._annual_base, 80.0, 90.0))
    # A higher tilt shares the year's sun out between equator and pole.
    assert falls[CALIBRATED_TILT_DEG] > falls[35.0] > falls[45.0] > 0.0
    assert falls[45.0] < 0.5 * falls[CALIBRATED_TILT_DEG]
    # Past 54 degrees the poles take more of the year's sun and are warmer,
    # by about as much as their sunlight is stronger, not by Earth's whole fall.
    assert -0.75 * falls[CALIBRATED_TILT_DEG] < falls[82.0] < 0.0


@pytest.mark.parametrize("changes", [
    {"axial_tilt_deg": 23.44}, {"axial_tilt_deg": 14.0}, {"axial_tilt_deg": 0.03},
    {"axial_tilt_deg": 60.0, "illumination_mode": "fixed"}])
def test_a_tilt_up_to_the_calibrated_one_keeps_its_own_ends(changes):
    """Up to the calibrated tilt the world's equator and pole temperatures
    stay its ends, as they always were (the planet presets tuned at 14, 18
    and 22 degrees are untouched), and a star that stands still has no tilt
    to read."""
    grid, climate = _ocean_climate(**changes)
    assert climate._shape_sun == climate._insol_ref
    assert float(climate._annual_base.max()) == pytest.approx(CONFIG.equator_sst_c)
    assert float(climate._annual_base.min()) == pytest.approx(CONFIG.polar_sst_c)


def test_a_wobble_reaches_the_year_only_through_its_closest_approach():
    """A wobble of thousands of years changes one simulated year only by
    where in it the closest approach falls: the same year built with that
    closest approach typed in directly is the same orbit."""
    cfg = dataclasses.replace(CONFIG, **{**EARTH_ORBIT, "obliquity_cycle_amplitude_deg": 0.0})
    direct = dataclasses.replace(
        cfg, longitude_of_periapsis_deg=periapsis_longitude_from_phase(
            precessed_periapsis_phase_deg(cfg)),
        precession_period_years=0.0, apsidal_precession_period_years=0.0,
        precession_year=0.0)
    assert fixed_orbital_state(cfg) == fixed_orbital_state(direct)


def _continents(grid):
    lat, lon = grid.lat2d, grid.lon2d
    shape = (np.cos(lat) * np.cos(lon - 0.6) + 0.55 * np.sin(2.0 * lat) * np.sin(lon + 1.1)
             + 0.35 * np.cos(3.0 * lon) * np.cos(lat) ** 2)
    return np.where(shape > 0.45, 200.0 + 1500.0 * (shape - 0.45), -3500.0)


def _summary(**changes):
    grid = Grid(96, 48, CONFIG.radius_km)
    elevation = _continents(grid)
    land = elevation > 0.0
    cfg = dataclasses.replace(CONFIG, width=96, height=48, seed=60613,
                              moisture_iterations=10, current_iterations=30, **changes)
    climate = Climate(grid, cfg, elevation, land).run()
    area = grid.cell_area_km2
    precip = np.asarray(climate.precip_annual, dtype=float)
    lat = np.abs(grid.lat2d_deg)
    bands = [float(np.average(precip[(lat >= lo) & (lat < hi)],
                              weights=area[(lat >= lo) & (lat < hi)]))
             for lo, hi in ((0, 30), (30, 60), (60, 91))]
    swing = np.asarray(climate.temp_warmest) - np.asarray(climate.temp_coldest)
    return {
        "mean_c": float(np.average(climate.temp_annual, weights=area)),
        "land_swing_c": float(np.average(swing[land], weights=area[land])),
        "ice": float(climate.realized_ice_fraction),
        "land_rain_mm": float(np.average(precip[land], weights=area[land])),
        "bands": bands,
        "finite": all(np.isfinite(np.asarray(getattr(climate, name))).all()
                      for name in ("temp_annual", "precip_annual", "temp_warmest",
                                   "temp_coldest")),
    }


def test_earths_own_orbit_typed_in_gives_the_default_worlds_climate():
    standard = _summary()
    earth = _summary(**EARTH_ORBIT)
    assert earth["finite"]
    assert earth["mean_c"] == pytest.approx(standard["mean_c"], abs=0.75)
    assert earth["land_swing_c"] == pytest.approx(standard["land_swing_c"], rel=0.15)
    assert earth["ice"] == pytest.approx(standard["ice"], abs=0.02)
    assert earth["land_rain_mm"] == pytest.approx(standard["land_rain_mm"], rel=0.05)
    for mine, theirs in zip(earth["bands"], standard["bands"]):
        assert mine == pytest.approx(theirs, rel=0.08)
