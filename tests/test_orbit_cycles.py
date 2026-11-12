"""A world's orbit read the same way by every surface, and its slow cycles.

A tester asked for "a precessing gyroscopic orbit", more orbit options and
fixes. These pin the audit's fixes (the calendar on the orbit the climate
simulated, warnings that follow the closest approach), and the cycles
themselves against known cases.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from world import calendar as cal
from world import sky_observatory as sky
from world.celestial import describe
from world.config import CONFIG
from world.orbit import (axial_precession_deg, climatic_precession_period_years,
                         physical_precession_period_years, precessed_periapsis_phase_deg)

EARTH = {"axial_tilt_deg": 23.44, "day_length_hours": 24.0, "radius_km": 6371.0,
         "gravity": 9.80665, "orbital_distance_au": 1.0, "orbital_eccentricity": 0.0167,
         "star_mass_solar": 1.0, "moon_mass_lunar": 1.0, "moon_distance_km": 384_400.0}


# ---------------------------------------------------------------- the audit

def _orbit_warning(summary):
    return next(text for text in summary["warnings"]
                if text.startswith("The closest approach brings"))


def test_the_eccentric_warning_names_the_seasons_the_near_pass_sharpens():
    # Phase 180 after northern midwinter is northern midsummer.
    summer = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 180.0})
    assert "northern summers are far harsher than southern" in _orbit_warning(summer)
    winter = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 0.0})
    assert "southern summers are far harsher than northern" in _orbit_warning(winter)
    # Phase 90 is the spring equinox: neither hemisphere's summer.
    equinox = describe({"orbital_eccentricity": 0.3, "periapsis_phase_deg": 90.0})
    assert "springs and autumns" in _orbit_warning(equinox)


def test_precession_on_a_circular_orbit_says_it_moves_no_season():
    circular = describe({"orbital_eccentricity": 0.0,
                         "precession_period_years": 21000.0})
    assert any("circular orbit precession moves no season" in text
               for text in circular["warnings"])
    eccentric = describe({"orbital_eccentricity": 0.1,
                          "precession_period_years": 21000.0})
    assert not any("moves no season" in text for text in eccentric["warnings"])


def test_a_saved_worlds_calendar_follows_the_orbit_its_climate_ran(tmp_path):
    # A Deep Time era simulated its own eccentricity and closest approach,
    # which the config does not carry.
    (tmp_path / "orbital_forcing.json").write_text(json.dumps({
        "orbital_state": {"obliquity_deg": 21.5, "eccentricity": 0.2,
                          "precession_deg": 180.0}}))
    calendar = cal.world_calendar(str(tmp_path), CONFIG)
    assert calendar["orbital_eccentricity"] == 0.2
    assert calendar["axial_tilt_deg"] == 21.5
    assert calendar["periapsis"]["northern_season"] == "summer"
    shortest = min(calendar["seasons"], key=lambda row: row["length_days"])
    assert shortest["id"] in ("spring", "summer")
    # Without the record the config is all there is.
    assert cal.world_calendar(str(tmp_path / "missing"), CONFIG) == cal.build_calendar(CONFIG)


def test_an_ordinary_worlds_calendar_is_unchanged_by_its_record(tmp_path):
    from world.orbit import fixed_orbital_state
    state = fixed_orbital_state(CONFIG).to_dict()
    (tmp_path / "orbital_forcing.json").write_text(json.dumps({"orbital_state": state}))
    assert cal.world_calendar(str(tmp_path), CONFIG) == cal.build_calendar(CONFIG)


# ---------------------------------------------------------- the axis's wobble

def test_earths_wobble_and_orbit_turn_make_its_21000_year_climatic_cycle():
    earth = {"precession_period_years": 25_772.0,
             "apsidal_precession_period_years": 112_000.0}
    assert climatic_precession_period_years(earth) == pytest.approx(20_950, abs=10)
    # The wobble alone is its own climatic cycle, as before the orbit turned.
    assert climatic_precession_period_years({"precession_period_years": 21_000.0}) == 21_000.0
    assert climatic_precession_period_years({}) == 0.0


def test_the_closest_approach_walks_at_the_climatic_rate_and_the_axis_at_its_own():
    earth = {"periapsis_phase_deg": 10.0, "precession_period_years": 25_772.0,
             "apsidal_precession_period_years": 112_000.0, "precession_year": 5_000.0}
    climatic = climatic_precession_period_years(earth)
    assert precessed_periapsis_phase_deg(earth) == pytest.approx(
        10.0 + 360.0 * 5_000.0 / climatic)
    assert axial_precession_deg(earth) == pytest.approx(360.0 * 5_000.0 / 25_772.0)
    # Without the orbit's turn the phase is the wobble's, exactly as before.
    alone = {**earth, "apsidal_precession_period_years": 0.0}
    assert precessed_periapsis_phase_deg(alone) == (10.0 + 360.0 * 5_000.0 / 25_772.0) % 360.0
    assert axial_precession_deg({**earth, "precession_year": 0.0}) == 0.0


def test_a_planet_like_earth_would_wobble_once_every_25772_years():
    assert physical_precession_period_years(EARTH) == pytest.approx(25_772, rel=0.002)
    # A slower spin has a smaller bulge and wobbles slower; no moon, slower
    # still (the Sun alone does a third of Earth's turning).
    slow = physical_precession_period_years({**EARTH, "day_length_hours": 48.0})
    assert slow == pytest.approx(2 * 25_772, rel=0.01)
    moonless = physical_precession_period_years({**EARTH, "moon_mass_lunar": 0.0})
    assert moonless == pytest.approx(25_772 * 3.18, rel=0.02)
    # A planet on its side has no wobble to speak of.
    assert physical_precession_period_years({**EARTH, "axial_tilt_deg": 90.0}) is None


def test_the_planet_panel_reads_the_wobble():
    axis = describe({**EARTH, "precession_period_years": 25_772.0,
                     "apsidal_precession_period_years": 112_000.0,
                     "precession_year": 6_443.0})["axis"]
    assert axis["phase_deg"] == pytest.approx(90.0, abs=0.01)
    assert axis["cone_half_angle_deg"] == 23.44
    assert axis["climatic_period_years"] == pytest.approx(20_951, abs=1)
    assert axis["physical_period_years"] == pytest.approx(25_772, rel=0.002)
    assert describe({"axial_tilt_deg": 120.0})["axis"]["cone_half_angle_deg"] == 60.0


def _sky_axis(psi, tilt=23.44, period=25_772.0):
    return {"precession_deg": psi, "period_years": period,
            "epoch_tilt_deg": tilt, "tilt_deg": tilt}


def test_year_zero_keeps_the_catalogue_exactly_as_drawn():
    stars = sky.unit(np.array([10.0, 80.0, -40.0]), np.array([0.0, 120.0, -60.0]))
    assert sky.precessed_stars(stars, _sky_axis(0.0)) is stars
    assert sky.precessed_stars(stars, None) is stars


def test_the_pole_walks_a_circle_as_wide_as_the_tilt_through_the_stars():
    # A star at the year-0 north pole is the pole star then; half a wobble
    # later the pole stands twice the tilt away from it.
    stars = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0]])
    turned = sky.precessed_stars(stars, _sky_axis(180.0))
    declination = math.degrees(math.asin(turned[0, 2]))
    assert declination == pytest.approx(90.0 - 2 * 23.44, abs=1e-6)
    # Every star keeps its distance from the orbit's own pole.
    ecliptic_pole = sky.equatorial(np.array([0.0, 0.0, 1.0]), math.radians(23.44))
    for psi in (37.0, 180.0, 300.0):
        moved = sky.precessed_stars(stars, _sky_axis(psi))
        assert moved @ ecliptic_pole == pytest.approx(stars @ ecliptic_pole)


def test_the_next_pole_star_is_found_ahead_on_the_cone():
    # Plant a bright star where the pole will be a quarter-wobble on.
    axis = _sky_axis(0.0)
    future = sky._pole_at(90.0, 23.44)
    epoch = sky.equatorial(future, math.radians(23.44))
    stars = np.array([[0.0, 0.0, 1.0], epoch])
    pole = sky.celestial_pole(stars, np.array([2.0, 1.0]), axis,
                              lambda i: {"name": f"S{i}"})
    assert pole["north_star"]["name"] == "S0"
    assert pole["north_star"]["pole_distance_deg"] == 0.0
    assert pole["next_north_star"]["name"] == "S1"
    # Within the 4-degree rule it is reached a little before the quarter.
    assert 0.2 * 25_772 < pole["next_north_star"]["years_from_now"] <= 0.25 * 25_772
    # Without a wobble there is no next one.
    still = sky.celestial_pole(stars, np.array([2.0, 1.0]), _sky_axis(0.0, period=0.0),
                               lambda i: {})
    assert still["next_north_star"] is None
