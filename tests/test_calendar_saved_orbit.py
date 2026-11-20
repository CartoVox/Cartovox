import dataclasses
import json
import math

import numpy as np
import pytest

from test_weather_route import build_world
from world import calendar, orbit, sky_observatory, weather_year
from world.config import CONFIG, load_saved_config


@pytest.mark.parametrize("year, tilt, phase", [
    (250.0, 23.44, 115.0), (-250.0, 23.44, 295.0),
    (250.0, 156.56, 295.0), (-250.0, 156.56, 115.0),
])
def test_signed_climate_epoch_places_the_closest_approach_on_the_same_day(year, tilt, phase):
    cfg = dataclasses.replace(CONFIG, axial_tilt_deg=tilt, longitude_of_periapsis_deg=115.0,
                              orbital_eccentricity=0.3, precession_period_years=1000.0,
                              precession_year=year)
    actual = orbit.fixed_orbital_state(cfg)
    assert actual.precession_deg == phase
    flux = orbit.stellar_flux_wm2(actual, np.arange(360) / 360)
    assert np.argmax(flux) == phase
    cal = calendar.build_calendar(cfg)
    assert cal["marks"][0]["day_of_year"] == 0.0
    assert cal["precession"]["simulated_year"] == year
    assert cal["precession"]["periapsis_phase_deg"] == phase
    longitude = cal["periapsis"]["solar_longitude_deg"]
    day = calendar.day_for_solar_longitude(longitude, cfg.year_length_days, 0.3, phase)
    assert math.degrees(sky_observatory.solar_longitude(day, cfg.year_length_days, 0.3, phase)) == pytest.approx(longitude)
    for mark in cal["marks"]:
        expected_day = calendar.day_for_solar_longitude(mark["solar_longitude_deg"], cfg.year_length_days, 0.3, phase)
        assert mark["day_of_year"] == round(expected_day, 3)
    assert sum(row["length_days"] for row in cal["seasons"]) == pytest.approx(cfg.year_length_days, abs=.004)
    before = calendar.build_calendar(dataclasses.replace(cfg, precession_year=0.0))
    before_date = calendar.date_for_day(before, 154.25)
    after_date = calendar.date_for_day(cal, 154.25)
    before_date.pop("season")
    after_date.pop("season")
    assert before_date == after_date


def test_saved_climate_phase_precedes_new_solver_for_older_worlds(tmp_path):
    world = str(tmp_path)
    build_world(world)
    cfg_path = tmp_path / "world_config.json"
    raw = json.loads(cfg_path.read_text())
    raw.update(precession_period_years=1000.0, precession_year=-250.0,
               orbital_eccentricity=0.3)
    cfg_path.write_text(json.dumps(raw))
    cfg, _ = load_saved_config(raw)
    archive_path = tmp_path / "world_data.npz"
    with np.load(archive_path) as archive:
        rows = dict(archive)
    np.savez(archive_path, **rows, orbital_eccentricity=[0.25], orbital_obliquity_deg=[20.0],
             orbital_precession_deg=[90.0], orbital_distance_au=[1.15])
    forcing = tmp_path / "orbital_forcing.json"
    forcing.write_text(json.dumps({"orbital_state": ["damaged"]}))
    # The old world actually simulated this phase. Keep its dates even
    # though rebuilding the negative epoch now resolves a different orbit.
    first = weather_year.load_year(world)
    assert first.orbit["periapsis_phase_deg"] == 90.0
    assert first.calendar == calendar.world_calendar(world, cfg)
    assert first.calendar["precession"]["simulated_year"] == -250.0
    sky, _ = sky_observatory._saved_sky(world)
    assert orbit.precessed_periapsis_phase_deg(sky) == 90.0
    assert orbit.fixed_orbital_state(cfg).precession_deg == 270.0

    forcing.write_text(json.dumps({"orbital_state": {
        "precession_deg": 183.125, "eccentricity": 0.21, "obliquity_deg": None}}))
    next_year = weather_year.load_year(world)
    assert next_year.orbit["periapsis_phase_deg"] == 183.125
    assert next_year.calendar == calendar.world_calendar(world, cfg)
    assert next_year.calendar["axial_tilt_deg"] == 20.0
    sky, _ = sky_observatory._saved_sky(world)
    assert orbit.precessed_periapsis_phase_deg(sky) == 183.125
    assert next_year.source_stamp != first.source_stamp
