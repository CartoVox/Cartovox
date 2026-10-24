"""A retrograde spin flips the sign of every Coriolis term, and nothing else.

The one thing a retrograde rotator changes is which way the planet's spin
bends a moving parcel. Measured on the same terrain with the same day
length, the trade winds must come from the west instead of the east, the
mid-latitude belt must blow east to west, the wind-driven gyres must
mirror, cyclones must drift east, the lunar day must shorten, and every
piece of prose that names a belt must name the mirrored one.
"""
from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest

from world import brief as B
from world import hover_reading as hr
from world import weather_events as we
from world import weather_year as wy
from world.celestial import describe
from world.climate import Climate
from world.config import (CONFIG, CONFIG_SCHEMA_VERSION, SCHEMA_VERSION_FIELD,
                          SETTING_CHOICES, apply_dict_overrides,
                          load_saved_config, rotation_sign)
from world.sphere import Grid
from world.tides import semidiurnal_period_hours

BANDS = ((0, 20), (20, 35), (35, 55), (55, 75), (75, 90))


def _small_world():
    """A strip continent with a north-south range across an ocean world,
    symmetric east to west about the range's middle column (31), so the
    retrograde world is the prograde one's mirror image. The winds read the
    range ahead of them, so a strip half a cell off its range does not
    mirror exactly."""
    grid = Grid(64, 32, CONFIG.radius_km)
    xx = np.indices((grid.h, grid.w))[1]
    land = (xx >= 19) & (xx < 44)
    elevation = np.where(land, 300.0, -3200.0)
    elevation[:, 30:33] = np.where(land[:, 30:33], 1800.0, elevation[:, 30:33])
    return grid, elevation, land


def _climate(direction):
    grid, elevation, land = _small_world()
    cfg = replace(CONFIG, width=grid.w, height=grid.h,
                  rotation_direction=direction,
                  moisture_iterations=5, current_iterations=3,
                  climate_samples_per_year=4, storm_wander_ms=0.0,
                  heat_transport_passes=2)
    return grid, land, Climate(grid, cfg, elevation, land).run()


def _zonal_means(grid, field):
    lat = np.abs(grid.lat2d_deg)
    return {(lo, hi): float(np.nanmean(field[(lat >= lo) & (lat < hi)]))
            for lo, hi in BANDS}


@pytest.fixture(scope="module")
def both():
    return {direction: _climate(direction)
            for direction in ("prograde", "retrograde")}


def test_the_sign_is_the_whole_setting():
    assert rotation_sign("prograde") == 1.0
    assert rotation_sign("retrograde") == -1.0
    assert rotation_sign(" Retrograde ") == -1.0
    assert rotation_sign(None) == 1.0
    assert [choice for choice, _label in SETTING_CHOICES["rotation_direction"]] \
        == ["prograde", "retrograde"]


def test_trades_and_westerlies_blow_the_other_way(both):
    grid, _land, prograde = both["prograde"]
    _grid, _land, retrograde = both["retrograde"]
    forward = _zonal_means(grid, prograde.wind_u_annual)
    backward = _zonal_means(grid, retrograde.wind_u_annual)
    # Earth's belts: easterly trades inside 20 degrees, westerlies at 35-55.
    assert forward[(0, 20)] < -1.0
    assert forward[(35, 55)] > 1.0
    # The same belts, run the other way.
    assert backward[(0, 20)] > 1.0
    assert backward[(35, 55)] < -1.0
    # On a symmetric strip continent the mirror is exact: same speeds, opposite sign.
    for band in BANDS:
        assert backward[band] == pytest.approx(-forward[band], abs=1e-6), band


def test_the_gyres_mirror_with_the_wind(both):
    grid, land, prograde = both["prograde"]
    _grid, _land, retrograde = both["retrograde"]
    sea = ~land
    forward = _zonal_means(grid, np.where(sea, prograde.current_u, np.nan))
    backward = _zonal_means(grid, np.where(sea, retrograde.current_u, np.nan))
    assert forward[(0, 20)] < 0.0 < backward[(0, 20)]
    assert forward[(35, 55)] > 0.0 > backward[(35, 55)]


def test_the_thermal_climate_is_untouched_by_the_flip(both):
    """The sign changes where the wind goes, not how much sun arrives."""
    _grid, _land, prograde = both["prograde"]
    _grid, _land, retrograde = both["retrograde"]
    assert float(np.mean(prograde.temp_annual)) == pytest.approx(
        float(np.mean(retrograde.temp_annual)), abs=0.5)
    assert float(np.mean(prograde.precip_annual)) == pytest.approx(
        float(np.mean(retrograde.precip_annual)), rel=0.15)


def test_the_setting_round_trips_and_migrates():
    saved = {f: getattr(CONFIG, f) for f in vars(CONFIG)}
    saved["rotation_direction"] = "retrograde"
    saved[SCHEMA_VERSION_FIELD] = CONFIG_SCHEMA_VERSION
    cfg, report = load_saved_config(json.loads(json.dumps(saved)))
    assert cfg.rotation_direction == "retrograde"
    assert report["is_current"]
    # A world saved before the setting existed is prograde, and says so.
    saved.pop("rotation_direction")
    saved[SCHEMA_VERSION_FIELD] = 20
    cfg, report = load_saved_config(saved)
    assert cfg.rotation_direction == "prograde"
    assert report["filled_defaults"] == {"rotation_direction": "prograde"}
    assert CONFIG_SCHEMA_VERSION >= 21
    assert apply_dict_overrides(
        CONFIG, {"rotation_direction": "retrograde"}).rotation_direction == "retrograde"


def test_cyclones_drift_east_on_a_retrograde_world(tmp_path):
    from tests.test_weather_events import build_world
    world = build_world(str(tmp_path))
    year = wy.load_year(world)
    clock = we.DayClock(year)
    rng = np.random.default_rng(0)
    _lat, forward = we._advance(year, clock, 15.0, 0.0, 10.0, 0.0, True,
                                0.0, rng, spin=1.0)
    _lat, backward = we._advance(year, clock, 15.0, 0.0, 10.0, 0.0, True,
                                 0.0, rng, spin=-1.0)
    assert forward < 0.0 < backward
    assert backward == pytest.approx(-forward)


def test_the_lunar_day_shortens_against_a_retrograde_spin():
    forward = semidiurnal_period_hours(24.0, 27.3217, 1.0)
    backward = semidiurnal_period_hours(24.0, 27.3217, 1.0, "retrograde")
    assert forward == pytest.approx(12.42, abs=0.05)
    assert backward == pytest.approx(11.58, abs=0.05)
    # No moon, no lunar day to shorten.
    assert semidiurnal_period_hours(24.0, 27.3217, 0.0, "retrograde") == 12.0


def test_the_celestial_summary_says_the_sun_rises_in_the_west():
    forward = describe({"day_length_hours": 24.0})
    backward = describe({"day_length_hours": 24.0,
                         "rotation_direction": "retrograde"})
    assert forward["rotation"]["direction"] == "prograde"
    assert "west" not in forward["rotation"]["effect"]
    assert backward["rotation"]["direction"] == "retrograde"
    assert "sun rises in the west" in backward["rotation"]["effect"]
    assert backward["rotation"]["regime"] == forward["rotation"]["regime"]
    assert backward["satellite"]["semidiurnal_period_hours"] \
        < forward["satellite"]["semidiurnal_period_hours"]


def test_the_hover_reading_names_the_mirrored_belts(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    assert hr.wind_belt(-20.0, -1.0)[0] == "trade westerlies"
    assert hr.wind_belt(48.0, -1.0)[0] == "easterlies"
    assert hr.wind_belt(75.0, -1.0)[0] == "polar westerlies"
    assert hr.wind_belt(3.0, -1.0)[0] == "doldrums"
    assert "easterly storm track" in hr.koppen_why("Cf", -1.0)
    assert "westerly storm track" in hr.koppen_why("Cf")
    world = build_professionalization_world(tmp_path)
    config_path = world / "world_config.json"
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    saved["rotation_direction"] = "retrograde"
    config_path.write_text(json.dumps(saved), encoding="utf-8")
    hr._FIELDS.clear()
    reading = hr.read_point(str(world), 10.0, -20.0)
    assert reading["wind"]["belt"] == "trade westerlies"


def test_the_thesis_reads_a_backwards_spin():
    cue = [row for row in B.THESIS_SETTING_CUES
           if row[1] == {"rotation_direction": "retrograde"}]
    assert len(cue) == 1
    pattern = cue[0][0]
    import re
    for phrase in ("a retrograde world", "the planet spins backwards",
                   "the sun rises in the west", "it turns the wrong way"):
        assert re.search(pattern, phrase), phrase
    assert not re.search(pattern, "the sun rises in the east")
