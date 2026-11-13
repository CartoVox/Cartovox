"""A planet's real numbers, typed in from a reference book, build its weather.

A tester put their own planet's parameters in and "the weather got fucked
until I put it back to earth standard". After the tilt's temperature scale
was fixed, three traps were left for an author copying real figures: the
solar constant was on the app's own scale, where Earth's measured 1361 W/m2
built a world 1.8 °C colder with a third of the tropical cyclones; the
closest approach counted from northern midwinter, so Earth's was 13, not the
102.9° longitude of perihelion every table gives; and the "use the physical
wobble" button filled in Earth years beside a year of the wobble counted in
the world's own. These pin each to the scale the books use.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.celestial import describe
from world.climate import Climate
from world.config import (CONFIG, CONFIG_SCHEMA_VERSION, SCHEMA_VERSION_FIELD,
                          load_saved_config)
from world.orbit import (EARTH_SOLAR_CONSTANT_WM2, REFERENCE_SOLAR_CONSTANT_WM2,
                         annual_mean_stellar_flux, climate_irradiance_wm2,
                         fixed_orbital_state, periapsis_longitude_from_phase,
                         periapsis_phase_from_longitude, physical_precession_period_years,
                         precessed_periapsis_phase_deg)
from world.sphere import Grid


#: Earth, number by number, as a reference book gives it.
EARTH_REAL = {
    "stellar_irradiance_wm2": 1361.0, "year_length_days": 365.24,
    "day_length_hours": 24.0, "axial_tilt_deg": 23.44,
    "orbital_eccentricity": 0.0167, "longitude_of_periapsis_deg": 102.9,
}


# ------------------------------------------------------------- the star's light

def test_earths_measured_solar_constant_is_the_default_and_the_calibration():
    assert CONFIG.stellar_irradiance_wm2 == EARTH_SOLAR_CONSTANT_WM2 == 1361.0
    # Exactly the sunlight the climate was calibrated at, so a default world
    # is the very same build it was.
    assert climate_irradiance_wm2(1361.0) == REFERENCE_SOLAR_CONSTANT_WM2
    assert fixed_orbital_state(CONFIG).solar_constant_wm2 == REFERENCE_SOLAR_CONSTANT_WM2
    typed = dataclasses.replace(CONFIG, stellar_irradiance_wm2=1361.0,
                                star_luminosity_solar=1.0, orbital_distance_au=1.0)
    assert fixed_orbital_state(typed) == fixed_orbital_state(CONFIG)
    # Every other value in proportion.
    brighter = dataclasses.replace(CONFIG, stellar_irradiance_wm2=1361.0 * 1.1)
    assert annual_mean_stellar_flux(fixed_orbital_state(brighter)) == pytest.approx(
        1.1 * REFERENCE_SOLAR_CONSTANT_WM2)


def test_the_planet_panel_reads_earths_sunlight_as_one_earth():
    star = describe({**EARTH_REAL, "orbital_eccentricity": 0.0})["star"]
    assert star["annual_mean_flux_w_m2"] == pytest.approx(1361.0)
    assert star["flux_ratio_to_earth"] == 1.0
    assert star["flux_ratio_to_atlas_reference"] == 1.0
    assert star["temperature_offset_c"] == 0.0


# ---------------------------------------------------- the closest approach

@pytest.mark.parametrize("longitude, phase", [
    (90.0, 0.0),     # the default: northern midwinter
    (102.9, 12.9),   # Earth, early January
    (71.0, 341.0),   # Mars, from its own spring equinox (Ls 251 - 180)
    (270.0, 180.0),  # northern midsummer
    (0.0, 270.0),
])
def test_the_longitude_of_perihelion_is_read_on_the_astronomers_scale(longitude, phase):
    assert periapsis_phase_from_longitude(longitude) == pytest.approx(phase)
    assert periapsis_longitude_from_phase(phase) == pytest.approx(longitude % 360.0)
    cfg = dataclasses.replace(CONFIG, longitude_of_periapsis_deg=longitude)
    assert precessed_periapsis_phase_deg(cfg) == pytest.approx(phase)


def test_the_default_closest_approach_is_the_old_zero_exactly():
    assert CONFIG.longitude_of_periapsis_deg == 90.0
    assert precessed_periapsis_phase_deg(CONFIG) == 0.0
    assert fixed_orbital_state(CONFIG).precession_deg == 0.0
    # The panel says back the longitude the author typed.
    axis = describe({**EARTH_REAL})["axis"]
    assert axis["longitude_of_periapsis_deg"] == pytest.approx(102.9)
    assert axis["periapsis_phase_deg"] == pytest.approx(12.9)


def test_old_names_are_never_read_on_the_new_scales():
    """A saved 1395 or a phase of 13 would mean something else now: the old
    names load as unknown fields and the new ones take their defaults."""
    cfg, report = load_saved_config({
        SCHEMA_VERSION_FIELD: CONFIG_SCHEMA_VERSION - 1,
        "solar_constant": 1395.0, "periapsis_phase_deg": 13.0})
    assert {"solar_constant", "periapsis_phase_deg"} <= set(report["unknown_fields"])
    assert cfg.stellar_irradiance_wm2 == 1361.0
    assert cfg.longitude_of_periapsis_deg == 90.0


# ---------------------------------------------------------- the wobble's years

def test_the_physical_wobble_is_offered_in_the_worlds_own_years():
    """The estimate is worked in Earth years; the wobble's settings count
    the world's own, so a 402-day world of 26-hour days is offered fewer."""
    earth = describe({**EARTH_REAL, "moon_mass_lunar": 1.0,
                      "moon_distance_km": 384400.0, "radius_km": 6371.0,
                      "gravity": 9.80665})["axis"]
    long_year = describe({**EARTH_REAL, "year_length_days": 402.0,
                          "day_length_hours": 26.0, "moon_mass_lunar": 1.0,
                          "moon_distance_km": 384400.0, "radius_km": 6371.0,
                          "gravity": 9.80665})["axis"]
    earth_years = physical_precession_period_years({**EARTH_REAL, "moon_mass_lunar": 1.0,
                                                    "moon_distance_km": 384400.0,
                                                    "radius_km": 6371.0, "gravity": 9.80665})
    # Earth's own year: the Earth-year figure.
    assert earth["physical_period_years"] == pytest.approx(earth_years, abs=1.0)
    # The day changes the bulge, so compare at the same spin: the same
    # Earth-year wobble counted in years of 402 x 26 hours.
    same_spin = physical_precession_period_years({**EARTH_REAL, "day_length_hours": 26.0,
                                                  "moon_mass_lunar": 1.0,
                                                  "moon_distance_km": 384400.0,
                                                  "radius_km": 6371.0, "gravity": 9.80665})
    own_year = 402.0 * 26.0 / 24.0 / 365.2422
    assert long_year["physical_period_years"] == pytest.approx(same_spin / own_year, abs=1.0)


# ------------------------------------------------- the weather of the real numbers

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
    temp = np.asarray(climate.temp_annual, dtype=float)
    precip = np.asarray(climate.precip_annual, dtype=float)
    tropics = (np.abs(grid.lat2d_deg) <= 20.0) & ~land
    return {
        "mean_c": float(np.average(temp, weights=area)),
        "tropical_sea_c": float(np.average(temp[tropics], weights=area[tropics])),
        "ice": float(climate.realized_ice_fraction),
        "land_rain_mm": float(np.average(precip[land], weights=area[land])),
    }


def test_earths_real_parameters_typed_in_give_an_earth_standard_climate():
    """Earth's solar constant, year, day, tilt, eccentricity and longitude of
    perihelion, typed in, build the default (Earth-standard) world's climate
    within tolerance. Before, the solar constant alone cooled it 1.8 °C and
    its tropical seas 1.7 °C, past the cyclones' 26 °C threshold."""
    standard = _summary()
    earth = _summary(**EARTH_REAL)
    assert earth["mean_c"] == pytest.approx(standard["mean_c"], abs=0.75)
    assert earth["tropical_sea_c"] == pytest.approx(standard["tropical_sea_c"], abs=0.5)
    assert earth["ice"] == pytest.approx(standard["ice"], abs=0.02)
    assert earth["land_rain_mm"] == pytest.approx(standard["land_rain_mm"], rel=0.08)
