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
                         fixed_orbital_state, kepler_year_earth_days, moon_node_period_years,
                         nutation_arcsec, obliquity_range_deg, physical_precession_period_years,
                         precessed_periapsis_phase_deg, simulated_obliquity_deg,
                         solar_day_hours, spin_orbit_fields)

EARTH = {"axial_tilt_deg": 23.44, "day_length_hours": 24.0, "radius_km": 6371.0,
         "gravity": 9.80665, "orbital_distance_au": 1.0, "orbital_eccentricity": 0.0167,
         "star_mass_solar": 1.0, "moon_mass_lunar": 1.0, "moon_distance_km": 384_400.0}


# ---------------------------------------------------------------- the audit

def _orbit_warning(summary):
    return next(text for text in summary["warnings"]
                if text.startswith("The closest approach brings"))


def test_the_eccentric_warning_names_the_seasons_the_near_pass_sharpens():
    # Phase 180 after northern midwinter is northern midsummer.
    summer = describe({"orbital_eccentricity": 0.3, "longitude_of_periapsis_deg": 270.0})
    assert "northern summers are far harsher than southern" in _orbit_warning(summer)
    winter = describe({"orbital_eccentricity": 0.3, "longitude_of_periapsis_deg": 90.0})
    assert "southern summers are far harsher than northern" in _orbit_warning(winter)
    # Phase 90 is the spring equinox: neither hemisphere's summer.
    equinox = describe({"orbital_eccentricity": 0.3, "longitude_of_periapsis_deg": 180.0})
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


def test_a_turned_over_planet_wobbles_the_other_way():
    # The bulge's torque goes as the cosine of the tilt: past 90 degrees
    # the axis turns forwards with the orbit, not back against it.
    upright = {"axial_tilt_deg": 82.0, "periapsis_phase_deg": 10.0,
               "precession_period_years": 20_000.0, "precession_year": 5_000.0}
    over = {**upright, "axial_tilt_deg": 98.0}
    assert axial_precession_deg(upright) == pytest.approx(90.0)
    assert axial_precession_deg(over) == pytest.approx(270.0)
    # The closest approach walks earlier through the seasons, not later...
    assert precessed_periapsis_phase_deg(upright) == pytest.approx(100.0)
    assert precessed_periapsis_phase_deg(over) == pytest.approx(280.0)
    # ... and the orbit's own turn, which goes forwards for both, takes the
    # wobble away rather than adding to it.
    turning = {"precession_period_years": 25_772.0, "apsidal_precession_period_years": 112_000.0}
    assert climatic_precession_period_years({**turning, "axial_tilt_deg": 23.44}) == pytest.approx(
        20_950, abs=10)
    assert climatic_precession_period_years({**turning, "axial_tilt_deg": 156.56}) == pytest.approx(
        1.0 / (1.0 / 25_772.0 - 1.0 / 112_000.0))
    assert climatic_precession_period_years({"precession_period_years": 5.0, "axial_tilt_deg": 120.0,
                                             "apsidal_precession_period_years": 5.0}) == 0.0


def test_a_turned_over_planets_calendar_and_panel_follow_its_wobble():
    over = {**EARTH, "axial_tilt_deg": 98.0, "orbital_eccentricity": 0.1,
            "precession_period_years": 20_000.0}
    cycle = cal.build_calendar(None, **over)["precession"]
    assert cycle["degrees_per_year"] == pytest.approx(-360.0 / 20_000.0)
    upright = cal.build_calendar(None, **{**over, "axial_tilt_deg": 82.0})["precession"]
    # From midwinter the closest approach walks back into autumn first, a
    # quarter of the cycle away; an upright planet's walks on into spring.
    after, upright_after = (cycle["turning_points"][1], upright["turning_points"][1])
    assert after["years_from_simulated_year"] == pytest.approx(5_000.0, abs=1.0)
    assert upright_after["years_from_simulated_year"] == pytest.approx(5_000.0, abs=1.0)
    assert (after["id"], upright_after["id"]) == ("autumn_equinox", "spring_equinox")
    axis = describe({**over, "precession_year": 5_000.0})["axis"]
    assert axis["sense"] == -1 and axis["phase_deg"] == pytest.approx(270.0)
    assert describe(EARTH)["axis"]["sense"] == 1


def test_a_turned_over_pole_reaches_its_next_star_the_other_way_round():
    future = sky._pole_at(-90.0, 23.44)
    epoch = sky.equatorial(future, math.radians(23.44))
    stars = np.array([[0.0, 0.0, 1.0], epoch])
    over = sky.celestial_pole(stars, np.array([2.0, 1.0]), {**_sky_axis(0.0), "sense": -1.0},
                              lambda i: {"name": f"S{i}"})
    assert over["next_north_star"]["name"] == "S1"
    assert over["next_north_star"]["years_from_now"] <= 0.25 * 25_772
    upright = sky.celestial_pole(stars, np.array([2.0, 1.0]), _sky_axis(0.0),
                                 lambda i: {"name": f"S{i}"})
    assert upright["next_north_star"]["years_from_now"] > 0.7 * 25_772


def test_the_seasons_over_the_cycle_follow_the_closest_approach():
    earth = {**EARTH, "longitude_of_periapsis_deg": 103.0, "precession_period_years": 25_772.0,
             "apsidal_precession_period_years": 112_000.0}
    cycle = describe(earth)["axis"]["seasons_cycle"]
    samples = cycle["samples"]
    assert len(samples) == 49 and samples[24]["years_from_built"] == 0.0
    assert samples[0]["years_from_built"] == pytest.approx(-cycle["period_years"] / 2, abs=0.1)
    # The closest approach in January: northern summers about 3% weaker
    # than a round orbit's, southern about 3% stronger, as Earth's are.
    assert cycle["now"] == {"north_pct": pytest.approx(-3.17, abs=0.02),
                            "south_pct": pytest.approx(3.34, abs=0.02)}
    assert samples[24]["north_pct"] == cycle["now"]["north_pct"]
    # The strongest northern summer is (1+e)^2/(1-e^2)^2 of a round orbit's.
    e = 0.0167
    peak = 100.0 * ((1 + e) / (1 - e * e)) ** 2 - 100.0
    assert max(row["north_pct"] for row in samples) == pytest.approx(peak, abs=0.05)
    # Half a cycle on, the hemispheres have swapped.
    assert samples[0]["north_pct"] == pytest.approx(cycle["now"]["south_pct"], abs=0.02)
    # It reaches northern midsummer in about half a cycle less 13 degrees.
    assert cycle["north_strongest_in_years"] == pytest.approx(
        (180.0 - 13.0) / 360.0 * cycle["period_years"], abs=1.0)
    # A turned-over planet walks the other way, so its next southern peak is near.
    over = describe({**earth, "axial_tilt_deg": 156.56})["axis"]["seasons_cycle"]
    assert over["south_strongest_in_years"] == pytest.approx(13.0 / 360.0 * over["period_years"], abs=1.0)
    # No cycle without one: a round orbit, no wobble, a still star, no tilt.
    for still in ({"orbital_eccentricity": 0.0}, {"precession_period_years": 0.0,
                  "apsidal_precession_period_years": 0.0},
                  {"illumination_mode": "fixed"}, {"axial_tilt_deg": 0.0}):
        assert describe({**earth, **still})["axis"]["seasons_cycle"] is None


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
    # Earth's own year: the physical wobble is offered in the world's years.
    axis = describe({**EARTH, "year_length_days": 365.2422,
                     "precession_period_years": 25_772.0,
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


# ------------------------------------------------------ more orbit options

def test_earths_tilt_swings_between_22_1_and_24_5_degrees():
    earth = {"axial_tilt_deg": 23.3, "obliquity_cycle_amplitude_deg": 1.2,
             "obliquity_cycle_period_years": 41_000.0}
    assert obliquity_range_deg(earth) == pytest.approx((22.1, 24.5))
    assert simulated_obliquity_deg({**earth, "precession_year": 10_250.0}) == pytest.approx(24.5)
    assert simulated_obliquity_deg({**earth, "precession_year": 30_750.0}) == pytest.approx(22.1)
    # Year 0 is the tilt as set, and the climate simulates the year's tilt.
    assert simulated_obliquity_deg(earth) == 23.3
    import dataclasses
    cfg = dataclasses.replace(CONFIG, axial_tilt_deg=23.3, obliquity_cycle_amplitude_deg=1.2,
                              obliquity_cycle_period_years=41_000.0, precession_year=10_250.0)
    assert fixed_orbital_state(cfg).obliquity_deg == pytest.approx(24.5)
    assert fixed_orbital_state(CONFIG).obliquity_deg == CONFIG.axial_tilt_deg


def test_a_swing_never_turns_the_planet_over():
    near = {"axial_tilt_deg": 85.0, "obliquity_cycle_amplitude_deg": 20.0,
            "obliquity_cycle_period_years": 1000.0, "precession_year": 250.0}
    assert simulated_obliquity_deg(near) == 90.0
    over = {**near, "axial_tilt_deg": 100.0, "precession_year": 750.0}
    assert simulated_obliquity_deg(over) == 90.0
    assert obliquity_range_deg(over) == (90.0, 120.0)
    # A moon's host sets its tilt.
    assert simulated_obliquity_deg({**near, "exomoon_enabled": True}) == 85.0


def test_the_moons_node_turns_in_18_6_years_and_eclipse_seasons_drift():
    node = moon_node_period_years(365.2569, 27.321661, 5.145)
    assert node == pytest.approx(18.61, abs=0.01)
    axis = describe({**EARTH, "year_length_days": 365.2569,
                     "moon_orbital_period_days": 27.321661,
                     "moon_inclination_deg": 5.145,
                     "precession_period_years": 25_772.0})["axis"]
    assert axis["moon_node"]["eclipse_year_earth_days"] == pytest.approx(346.62, abs=0.05)
    assert axis["moon_node"]["earlier_each_year_local_days"] == pytest.approx(18.6, abs=0.1)
    # The Moon nods Earth's axis by about 9.2 arcseconds.
    assert axis["nutation"]["amplitude_arcsec"] == pytest.approx(9.2, abs=0.1)
    assert axis["nutation"]["matters"] is False
    assert nutation_arcsec(0.0, 0.7, 5.0, 18.6) == 0.0
    assert describe({**EARTH, "moon_mass_lunar": 0.0})["axis"]["moon_node"] is None


def test_the_sky_turns_the_moons_node_back_through_the_year():
    import dataclasses
    cfg = dataclasses.replace(CONFIG, moon_inclination_deg=5.0)
    setup = sky.clean({})

    def plane(day):
        # Two positions a quarter-month apart span the moon's orbital plane.
        first = sky.bodies(cfg, setup, day)[2][0]["position"]
        second = sky.bodies(cfg, setup, day + cfg.moon_orbital_period_days / 4)[2][0]["position"]
        normal = np.cross(first, second)
        return normal / np.linalg.norm(normal)

    turned = math.degrees(math.acos(float(np.clip(plane(0.0) @ plane(200.0), -1, 1))))
    # The plane's pole circles the orbit's pole 5 degrees out: 200 days turn
    # the node about 360 * 200 / node days, which moves the pole by a chord.
    year_days = cfg.year_length_days * cfg.day_length_hours / 24.0
    month = cfg.moon_orbital_period_days * cfg.day_length_hours / 24.0
    node_days = moon_node_period_years(year_days, month, 5.0) * 365.2422
    swing = math.radians(360.0 * 200.0 * cfg.day_length_hours / 24.0 / node_days)
    expected = math.degrees(2.0 * math.asin(math.sin(math.radians(5.0)) * math.sin(swing / 2.0)))
    assert turned == pytest.approx(expected, abs=0.6)


def test_mercurys_3_2_lock_gives_a_176_day_solar_day():
    mercury = {"orbital_distance_au": 0.387098, "star_mass_solar": 1.0,
               "spin_orbit_resonance": "3:2"}
    orbit_days = kepler_year_earth_days(0.387098, 1.0)
    assert orbit_days == pytest.approx(87.97, abs=0.02)
    assert solar_day_hours(mercury) / 24.0 == pytest.approx(175.9, abs=0.1)
    fields = spin_orbit_fields(mercury)
    # The spin the winds feel: 58.6 Earth days, a year of one and a half.
    assert fields["day_length_hours"] / 24.0 == pytest.approx(58.65, abs=0.02)
    assert fields["year_length_days"] == 1.5
    assert "illumination_mode" not in fields
    # Applying it twice changes nothing.
    assert spin_orbit_fields({**mercury, **fields}) == fields
    summary = describe(mercury)
    assert summary["resonance"]["solar_day_earth_days"] == pytest.approx(175.9, abs=0.1)
    assert summary["rotation"]["day_length_hours"] == fields["day_length_hours"]


def test_a_tidal_lock_is_permanent_day_and_night_turning_once_an_orbit():
    locked = {"orbital_distance_au": 0.05, "star_mass_solar": 0.3,
              "spin_orbit_resonance": "1:1"}
    fields = spin_orbit_fields(locked)
    assert fields["illumination_mode"] == "fixed"
    assert fields["day_length_hours"] == pytest.approx(
        24.0 * kepler_year_earth_days(0.05, 0.3), abs=1e-4)
    assert fields["year_length_days"] == 1.0
    assert solar_day_hours(locked) is None
    assert describe(locked)["illumination"]["mode"] == "fixed"
    # A slow orbit's spin stays within the day's range.
    slow = spin_orbit_fields({**locked, "orbital_distance_au": 1.0, "star_mass_solar": 1.0})
    assert slow["day_length_hours"] == 2000.0
    # A free spin and a moon are left alone.
    assert spin_orbit_fields({}) == {}
    assert spin_orbit_fields({**locked, "exomoon_enabled": True}) == {}


def test_the_build_applies_the_lock_and_the_calendar_names_the_solar_day():
    import dataclasses
    from world.terrain_datum import generation_config
    cfg = generation_config(dataclasses.replace(
        CONFIG, spin_orbit_resonance="3:2", orbital_distance_au=0.387098))
    assert cfg.year_length_days == 1.5
    calendar = cal.build_calendar(cfg)
    assert calendar["day"]["solar_day_hours"] / 24.0 == pytest.approx(175.9, abs=0.1)
    assert "two whole years" in cal.describe(calendar)[0]
    assert generation_config(CONFIG) == dataclasses.replace(
        CONFIG, sea_level_m=0.0, terrain_source_sea_level_m=0.0)


# ------------------------------------------------- Deep Time follows its orbit

def _cycle(**terms):
    import dataclasses
    from world.geologic_history import CycleConfig
    from world.orbit import deep_time_orbit_terms
    return dataclasses.replace(CycleConfig(), **deep_time_orbit_terms(terms))


def test_mars_chaotic_tilt_wanders_between_0_and_60_degrees():
    from world.orbit import chaotic_tilt_deg, chaotic_tilt_range_deg
    assert chaotic_tilt_range_deg(25.2) == pytest.approx((0.2, 60.2))
    tilts = [chaotic_tilt_deg(60613, 25.2, age) for age in np.arange(0.0, 800.0, 1.0)]
    assert 0.2 <= min(tilts) and max(tilts) <= 60.2
    # It wanders over most of its span, smoothly, and the same seed and era
    # give the same tilt.
    assert max(tilts) - min(tilts) > 40.0
    # Smooth: no faster than one and a half spans per 4-million-year turn.
    assert max(abs(b - a) for a, b in zip(tilts, tilts[1:])) <= 1.5 * 60.0 / 4.0
    assert chaotic_tilt_deg(60613, 25.2, 123.4) == chaotic_tilt_deg(60613, 25.2, 123.4)
    assert chaotic_tilt_deg(1, 25.2, 123.4) != chaotic_tilt_deg(60613, 25.2, 123.4)


def test_deep_time_takes_the_worlds_own_tilt_eccentricity_and_wobble():
    from world.orbit import milankovitch_state
    cfg = _cycle(axial_tilt_deg=60.0, orbital_eccentricity=0.3,
                 precession_period_years=25_772.0, apsidal_precession_period_years=112_000.0,
                 obliquity_cycle_amplitude_deg=5.0, obliquity_cycle_period_years=41_000.0)
    assert cfg.obliquity_mean_deg == 60.0
    assert cfg.obliquity_amplitude_deg == 5.0
    assert cfg.obliquity_period_myr == pytest.approx(0.041)
    assert cfg.eccentricity_mean == 0.3
    assert cfg.precession_period_myr == pytest.approx(0.020951, abs=1e-6)
    tilts = [milankovitch_state(cfg, age).obliquity_deg for age in np.arange(0.0, 400.0, 5.0)]
    assert 55.0 <= min(tilts) and max(tilts) <= 65.0
    # An eccentric world stays eccentric through its history.
    eccentricities = [milankovitch_state(cfg, age).eccentricity for age in np.arange(0.0, 400.0, 5.0)]
    assert min(eccentricities) > 0.25
    # A cycle the world does not set keeps Earth's.
    plain = _cycle(axial_tilt_deg=24.5)
    assert plain.obliquity_amplitude_deg == 2.4 and plain.eccentricity_mean == 0.028


def test_a_turned_over_world_stays_turned_over_through_deep_time():
    from world.orbit import milankovitch_state
    cfg = _cycle(axial_tilt_deg=97.8, chaotic_obliquity=True)
    tilts = [milankovitch_state(cfg, age).obliquity_deg for age in np.arange(0.0, 400.0, 5.0)]
    assert min(tilts) >= 90.0 and max(tilts) <= 135.0


def test_deep_times_chaotic_tilt_drives_its_climate_cycles():
    from world.orbit import milankovitch_state
    cfg = _cycle(axial_tilt_deg=25.2, chaotic_obliquity=True)
    assert cfg.chaotic_obliquity is True
    tilts = [milankovitch_state(cfg, age).obliquity_deg for age in np.arange(0.0, 420.0, 5.0)]
    assert max(tilts) - min(tilts) > 30.0
    # A moon's tilt is its host's to set: the planet's terms leave it alone.
    moon = _cycle(axial_tilt_deg=60.0, exomoon_enabled=True, chaotic_obliquity=True)
    assert moon.obliquity_mean_deg == 23.44 and moon.chaotic_obliquity is False


def test_the_run_route_holds_the_orbit_to_its_ranges():
    from studio_routes.geologic_history import _planet_orbit
    orbit = _planet_orbit({"axial_tilt_deg": 500.0, "orbital_eccentricity": 0.5,
                           "chaotic_obliquity": "yes", "unknown": 1})
    assert orbit == {"axial_tilt_deg": 180.0, "orbital_eccentricity": 0.5,
                     "chaotic_obliquity": False, "exomoon_enabled": False}
    with pytest.raises(ValueError):
        _planet_orbit({"axial_tilt_deg": float("nan")})


def test_a_history_says_the_orbit_it_ran_on_as_the_planet_panel_reads_the_worlds():
    import dataclasses
    from world.geologic_history import _config_dict
    from world.orbit import deep_time_orbit_reading
    from studio_routes.geologic_history import history_response
    orbit = {"axial_tilt_deg": 25.2, "orbital_eccentricity": 0.0934,
             "precession_period_years": 170_000.0, "apsidal_precession_period_years": 72_800.0,
             "obliquity_cycle_amplitude_deg": 10.0, "obliquity_cycle_period_years": 124_000.0,
             "chaotic_obliquity": True}
    cfg = _cycle(**orbit)
    ran = history_response("history_abc", {"config": _config_dict(cfg)})["orbit_run"]
    assert ran == deep_time_orbit_reading(cfg)
    # The chaotic span with the swing on top, on the tilt's own side of 90.
    assert ran["tilt_low_deg"] == 0.0 and ran["tilt_high_deg"] == pytest.approx(70.2)
    assert ran["chaotic"] is True and ran["tilt_swing_years"] == pytest.approx(124_000.0)
    assert ran["seasons_cycle_years"] == pytest.approx(1.0 / (1 / 170_000 + 1 / 72_800), abs=0.5)
    # The world's summary reads the same orbit the same way, so the panel
    # can tell when a history ran on another.
    assert describe({**EARTH, **orbit})["deep_time_orbit"] == ran
    assert describe({**EARTH, **orbit, "axial_tilt_deg": 40.0})["deep_time_orbit"] != ran
    # Earth's own cycles where a world sets none; held still with them off.
    plain = deep_time_orbit_reading(_cycle(axial_tilt_deg=24.5))
    assert plain["eccentricity"] == 0.028 and plain["tilt_swing_deg"] == 2.4
    still = deep_time_orbit_reading(dataclasses.replace(cfg, milankovitch_enabled=False))
    assert still["tilt_low_deg"] == still["tilt_high_deg"] == 25.2 and still["cycles"] is False
    # A history from before the orbit was saved says nothing.
    assert "orbit_run" not in history_response("history_abc", {"config": {}})
