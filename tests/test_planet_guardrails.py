"""Planet and orbit values that broke the climate (Discord, 13 Nov: Universe
Sandbox values "wrecked the weather"): no temperature below absolute zero,
no saturation overflow, and no full water cycle on a world too cold or too
hot for liquid seas. Worlds with liquid seas are unchanged."""
from dataclasses import replace

import numpy as np
import pytest

from world.climate import (Climate, boiling_point_c, magnus_qsat, physical_temperature_c,
                           water_cycle_share)
from world.config import CONFIG
from world.create_setup_checks import review
from world.soil_water import equilibrium_share, saturation_vapour_pressure
from world.sphere import Grid

W, H = 72, 36


def _climate(**changes):
    rng = np.random.default_rng(5)
    lat = np.linspace(90, -90, H)[:, None]
    lon = np.linspace(-180, 180, W)[None, :]
    elevation = (np.sin(np.radians(lon) * 2 + 0.5) * np.cos(np.radians(lat) * 1.3) * 3000 - 600
                 + rng.normal(0, 300, (H, W)))
    cfg = replace(CONFIG, width=W, height=H, seed=7, moisture_iterations=40,
                  current_iterations=20, **changes)
    return Climate(Grid(W, H, cfg.radius_km), cfg, elevation, elevation > 0).run()


def test_saturation_and_temperature_helpers_stay_finite_and_neutral():
    assert np.isfinite(magnus_qsat(np.array([-260.0, -243.12, -244.0]))).all()
    assert np.isfinite(saturation_vapour_pressure(np.array([-260.0, -237.3]))).all()
    assert np.isfinite(equilibrium_share(np.array([-250.0]))).all()
    warm = np.array([-150.0, 0.0, 40.0])
    assert physical_temperature_c(warm) is warm
    cold = physical_temperature_c(np.array([-400.0, -260.0, -204.0]))
    assert (cold > -273.15).all() and np.all(np.diff(cold) > 0)
    assert boiling_point_c(1.01325) == pytest.approx(100.0, abs=0.01)
    assert 200 < boiling_point_c(20.0) < 220
    assert water_cycle_share(14.0, 1.0) == 1.0 and water_cycle_share(-25.0, 1.0) == 1.0
    assert water_cycle_share(-120.0, 1.0) < 0.05 and water_cycle_share(300.0, 1.0) < 0.05


def test_a_dim_star_freezes_the_world_without_passing_absolute_zero_or_raining():
    earth, dim = _climate(), _climate(star_luminosity_solar=0.0001)
    assert earth.water_cycle_share == 1.0
    assert float(np.min(dim.temp_coldest)) > -273.15
    assert np.isfinite(dim.precip_annual).all()
    assert float(np.mean(dim.precip_annual)) < 0.05 * float(np.mean(earth.precip_annual))


def test_a_world_past_boiling_loses_its_rain():
    hot = _climate(orbital_distance_au=0.5, stellar_irradiance_wm2=5444.0)
    assert float(np.mean(hot.temp_annual)) > 200
    assert float(np.mean(hot.precip_annual)) < 50


@pytest.mark.parametrize('changes,code,level', [
    ({'orbital_distance_au': 0.5, 'stellar_irradiance_wm2': 5444.0}, 'starlight_counted_twice', 'warning'),
    ({'orbital_distance_au': 0.5, 'stellar_irradiance_wm2': 5444.0}, 'seas_boil', 'warning'),
    ({'star_luminosity_solar': 0.0001}, 'frozen_world', 'warning'),
    ({'orbital_eccentricity': 0.9}, 'eccentric_seasons', 'info'),
    ({'orbital_distance_au': 5.0}, 'year_off_orbit', 'info'),
])
def test_implausible_planets_are_named_before_the_build(changes, code, level):
    rows = review(replace(CONFIG, **changes), changes.keys())
    row = next(row for row in rows if row['code'] == code)
    assert row['level'] == level and row['fields'] and row['message'].key
    assert code not in {row['code'] for row in review(CONFIG)}


def test_earthlike_and_honestly_hot_worlds_raise_no_planet_warning():
    for changes in ({}, {'star_luminosity_solar': 0.62, 'orbital_distance_au': 0.78},
                    {'surface_pressure_bar': 20.0, 'atmospheric_greenhouse_c': 120.0},
                    {'year_length_days': 900.0}, {'spin_orbit_resonance': '1:1'}):
        codes = {row['code'] for row in review(replace(CONFIG, **changes), changes.keys())}
        assert not codes & {'starlight_counted_twice', 'seas_boil', 'frozen_world', 'year_off_orbit'}, changes
