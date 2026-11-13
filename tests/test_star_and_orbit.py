"""An author's own star system, typed in as numbers.

A tester: "the simulation wouldn't really take actual numbers for my solar
system. plus I've got a precessing gyroscopic orbit, which isn't really an
option." These pin the derivations the Star & orbit panel shows (Kepler's
year, the flux, the star's type), the ranges a real system needs, the one
convention every reader of the closest approach now shares, precession, and
the year length reaching the seasons.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from world import calendar as cal
from world.celestial import describe
from world.config import CONFIG, LIMITS, clamp_field, load_saved_config
from world.orbit import (REFERENCE_YEAR_HOURS, fixed_orbital_state,
                         kepler_year_earth_days, main_sequence_luminosity,
                         orbital_distance_au, periapsis_solar_longitude_deg,
                         precessed_periapsis_phase_deg, seasonal_response,
                         spectral_class, star_temperature_k, stellar_flux_wm2)


# ---------------------------------------------------------------- derivations

def test_keplers_year_for_the_sun_and_a_red_dwarf():
    assert kepler_year_earth_days(1.0, 1.0) == pytest.approx(365.2569, abs=1e-3)
    # A 0.3-Sun red dwarf's world at 0.1 AU goes round in about 21 days.
    assert kepler_year_earth_days(0.1, 0.3) == pytest.approx(
        365.2568983 * math.sqrt(0.001 / 0.3), rel=1e-9)


def test_the_panel_derives_the_year_flux_and_star_from_the_numbers():
    summary = describe({
        "star_mass_solar": 0.8, "star_luminosity_solar": 0.35,
        "orbital_distance_au": 0.6, "orbital_eccentricity": 0.3,
        "stellar_irradiance_wm2": 1361.0, "day_length_hours": 24.0,
        "year_length_days": 600.0})
    star, orbit = summary["star"], summary["orbit"]
    # Inverse square, and the time mean of a Kepler ellipse, on Earth's
    # scale as the irradiance was entered.
    assert star["annual_mean_flux_w_m2"] == pytest.approx(
        1361.0 * 0.35 / (0.36 * math.sqrt(1 - 0.09)), abs=0.01)
    assert star["flux_ratio_to_earth"] == pytest.approx(
        0.35 / (0.36 * math.sqrt(0.91)), abs=1e-4)
    assert star["periapsis_flux_w_m2"] == pytest.approx(
        1361.0 * 0.35 / (0.6 * 0.7) ** 2, abs=0.01)
    assert star["apoapsis_flux_w_m2"] == pytest.approx(
        1361.0 * 0.35 / (0.6 * 1.3) ** 2, abs=0.01)
    assert orbit["kepler_year_earth_days"] == pytest.approx(
        365.2568983 * math.sqrt(0.216 / 0.8), abs=1e-3)
    assert star["spectral_class"] == "K"
    assert 4500 < star["temperature_k"] < 5200
    # 600 days against Kepler's 190 is kept, and the physical year offered.
    assert orbit["consistency"] == "review"


def test_the_main_sequence_relation_is_the_sun_at_one_and_continuous():
    assert main_sequence_luminosity(1.0) == 1.0
    assert star_temperature_k(1.0, 1.0) == pytest.approx(5772.0)
    assert spectral_class(5772.0) == "G"
    assert spectral_class(star_temperature_k(0.3, main_sequence_luminosity(0.3))) == "M"
    for edge in (0.43, 2.0, 55.0):
        below = main_sequence_luminosity(edge * (1 - 1e-9))
        above = main_sequence_luminosity(edge)
        assert above == pytest.approx(below, rel=0.06)


def test_a_luminosity_far_from_the_mass_is_noted_not_changed():
    summary = describe({"star_mass_solar": 0.5, "star_luminosity_solar": 1.0})
    assert summary["star"]["luminosity_solar"] == 1.0
    assert summary["star"]["main_sequence_luminosity_solar"] == pytest.approx(0.0625)
    assert "brighter" in summary["star"]["luminosity_note"]


def test_very_hot_and_very_cold_systems_warn_but_are_kept():
    hot = describe({"star_luminosity_solar": 3.0, "orbital_distance_au": 1.0})
    cold = describe({"star_luminosity_solar": 0.1, "orbital_distance_au": 1.0})
    earthlike = describe({})
    assert any(text.startswith("Very hot") for text in hot["warnings"])
    assert any(text.startswith("Very cold") for text in cold["warnings"])
    assert hot["star"]["luminosity_solar"] == 3.0
    assert not any(text.startswith("Very") for text in earthlike["warnings"])


# --------------------------------------------------------------------- ranges

@pytest.mark.parametrize("name, value", [
    ("orbital_distance_au", 0.03),       # TRAPPIST-1e
    ("orbital_distance_au", 5.2),
    ("star_mass_solar", 0.09),
    ("star_luminosity_solar", 0.0005),
    ("star_luminosity_solar", 40.0),
    ("orbital_eccentricity", 0.3),
    ("year_length_days", 600.0),
    ("year_length_days", 6.1),
    ("day_length_hours", 5.0),
    ("axial_tilt_deg", 97.8),
    ("longitude_of_periapsis_deg", 102.9),
    ("precession_period_years", 21000.0),
    ("precession_period_years", 40.0),
    ("precession_year", -12000.0),
])
def test_a_real_systems_numbers_are_not_clamped(name, value):
    assert clamp_field(name, value) == (value, False)


def test_precession_settings_save_and_load():
    cfg = dataclasses.replace(CONFIG, precession_period_years=26000.0,
                              precession_year=6500.0, longitude_of_periapsis_deg=103.0)
    record = {item.name: getattr(cfg, item.name)
              for item in dataclasses.fields(cfg)}
    loaded, _ = load_saved_config(record)
    assert loaded.precession_period_years == 26000.0
    assert loaded.precession_year == 6500.0
    assert LIMITS["precession_period_years"][0] == 0.0


# ----------------------------------------------------------------- precession

def test_no_precession_leaves_the_closest_approach_as_set():
    cfg = dataclasses.replace(CONFIG, longitude_of_periapsis_deg=127.0)
    assert precessed_periapsis_phase_deg(cfg) == 37.0
    assert fixed_orbital_state(cfg).precession_deg == 37.0
    # A cycle with year 0 is the closest approach as set, too.
    cycled = dataclasses.replace(cfg, precession_period_years=500.0)
    assert fixed_orbital_state(cycled).precession_deg == 37.0


def test_precession_moves_the_closest_approach_the_climate_simulates():
    cfg = dataclasses.replace(CONFIG, longitude_of_periapsis_deg=90.0,
                              precession_period_years=1000.0,
                              precession_year=500.0)
    assert fixed_orbital_state(cfg).precession_deg == 180.0
    assert precessed_periapsis_phase_deg(
        {"periapsis_phase_deg": 300.0, "precession_period_years": 400.0,
         "precession_year": 100.0}) == 30.0


def test_the_calendar_says_when_the_closest_approach_reaches_each_season():
    calendar = cal.build_calendar(
        None, year_length_days=365.25, orbital_eccentricity=0.0167,
        longitude_of_periapsis_deg=103.0, precession_period_years=21000.0,
        moon_orbital_period_days=27.3)
    cycle = calendar["precession"]
    by_id = {row["id"]: row["years_from_simulated_year"]
             for row in cycle["turning_points"]}
    # From 13 degrees past midwinter, midsummer is 167 degrees away.
    assert by_id["northern_midsummer"] == pytest.approx(167 / 360 * 21000, abs=0.1)
    assert by_id["northern_midwinter"] == pytest.approx(347 / 360 * 21000, abs=0.1)
    assert calendar["periapsis"]["northern_season"] == "winter"
    assert any("precess once every 21,000 years" in line
               for line in cal.describe(calendar))
    assert "precession" not in cal.build_calendar(None, year_length_days=365.25)


# ---------------------------------------- one convention for the closest approach

@pytest.mark.parametrize("phase", [0.0, 13.0, 90.0, 180.0, 250.0])
def test_the_calendars_shortest_season_holds_the_climates_closest_approach(phase):
    """The climate puts the closest approach ``phase`` degrees after northern
    midwinter; the calendar's seasons used to read it from the spring
    equinox instead, 90 degrees away."""
    state = fixed_orbital_state(dataclasses.replace(
        CONFIG, orbital_eccentricity=0.3, longitude_of_periapsis_deg=(phase + 90.0) % 360.0))
    phases = np.linspace(0.0, 1.0, 3600, endpoint=False)
    nearest = phases[int(np.argmin(orbital_distance_au(state, phases)))]
    longitude = (270.0 + 360.0 * nearest) % 360.0
    assert longitude == pytest.approx(periapsis_solar_longitude_deg(phase), abs=0.2)

    marks = cal.season_boundaries(400.0, 0.3, phase)
    seasons = cal.season_lengths(marks, 400.0)
    quarter = int(periapsis_solar_longitude_deg(phase) // 90.0) % 4
    holding = ("spring", "summer", "autumn", "winter")[quarter]
    lengths = {row["id"]: row["length_days"] for row in seasons}
    others = [length for name, length in lengths.items()
              if name != holding]
    # The season the near point falls in is not the longest of the four.
    assert lengths[holding] < max(others)


def test_the_eccentric_preset_has_the_short_summer_it_promises():
    from world.presets import get_preset_config
    calendar = cal.build_calendar(get_preset_config("eccentric_orbit"))
    lengths = {row["id"]: row["length_days"] for row in calendar["seasons"]}
    assert lengths["summer"] < lengths["winter"]
    assert calendar["periapsis"]["northern_season"] == "summer"


def test_perihelion_in_northern_summer_brightens_northern_summer():
    summer = fixed_orbital_state(dataclasses.replace(
        CONFIG, orbital_eccentricity=0.3, longitude_of_periapsis_deg=270.0))
    winter = fixed_orbital_state(dataclasses.replace(
        CONFIG, orbital_eccentricity=0.3, longitude_of_periapsis_deg=90.0))
    # Phase 0.5 is northern midsummer.
    ratio = float(stellar_flux_wm2(summer, 0.5) / stellar_flux_wm2(winter, 0.5))
    assert ratio == pytest.approx((1.3 / 0.7) ** 2, rel=1e-9)


# ------------------------------------------------------ the year and the seasons

def test_the_default_year_keeps_the_calibrated_swing_exactly():
    share = np.array([0.26, 0.30, 0.555])
    assert seasonal_response(share, REFERENCE_YEAR_HOURS) is share
    assert CONFIG.year_length_days * CONFIG.day_length_hours == REFERENCE_YEAR_HOURS


def test_a_longer_year_swings_wider_and_a_short_year_averages_away():
    share = np.array([0.26, 0.555])
    longer = seasonal_response(share, REFERENCE_YEAR_HOURS * 1.5)
    shorter = seasonal_response(share, REFERENCE_YEAR_HOURS / 3.0)
    assert np.all(longer > share) and np.all(longer < 1.0)
    assert np.all(shorter < share)
    # The slab's own law: 1/sqrt(1 + (w tau)^2), w tau scaled by the year.
    lag = math.sqrt(1 / 0.26 ** 2 - 1) / 1.5
    assert longer[0] == pytest.approx(1 / math.sqrt(1 + lag ** 2))
