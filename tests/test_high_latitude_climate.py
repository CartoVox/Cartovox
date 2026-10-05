"""High latitudes: land ice follows the summer, and continents are not
squeezed out of the mid and high latitudes (A-29).

Evidence packet: docs/scientific-evidence/high-latitudes-2026-09-28/.
"""

import numpy as np
import pytest

from world.climate import Climate, LAND_ICE_WARM_SEASON_C
from world.config import PlanetConfig
from world.reference_worlds import BUILDERS
from world.sphere import Grid
from world.tectonics import LATITUDE_EASE_DEG, ease_latitude


@pytest.fixture(scope="module")
def polar():
    world = BUILDERS["polar-lowland"](144, 72)
    cfg = PlanetConfig()
    grid = Grid(144, 72, cfg.radius_km)
    fields = world.fields
    climate = Climate(grid, cfg, fields["elevation"], fields["land"])
    climate._precompute_annual()
    # The twelve-sample warmest season, as `run` saves it, before currents.
    temps = np.stack([climate.base_temperature(climate.declination(p), p)
                      for p in np.linspace(0.0, 1.0, 12, endpoint=False)])
    return world, climate, temps.max(axis=0)


def test_an_arctic_lowland_has_a_thawing_summer_and_no_ice_sheet(polar):
    world, climate, warmest = polar
    lowland = world.fields["lowland"]
    tolerance = world.tolerances
    # Earth's Arctic lowlands reach +5 to +15 °C in July; the coast of a
    # frozen ocean stays cooler, so the whole band is held to a lower floor.
    assert np.median(warmest[lowland]) >= tolerance["lowland_warmest_minimum_c"]
    assert np.mean(climate.ice_fraction[lowland]) <= tolerance["lowland_ice_maximum"]
    # ... although its year averages well below freezing: permafrost, not ice.
    assert np.median(climate._annual_mean_raw[lowland]) < -2.0


def test_a_plateau_at_the_same_latitudes_is_glaciated(polar):
    world, climate, warmest = polar
    plateau = world.fields["plateau"]
    assert np.mean(climate.ice_fraction[plateau]) >= world.tolerances["plateau_ice_minimum"]
    assert np.median(warmest[plateau]) < LAND_ICE_WARM_SEASON_C[1] + 4.0


def test_sea_ice_still_follows_the_annual_mean(polar):
    _world, climate, _warmest = polar
    lat = np.abs(climate.g.lat2d_deg)
    ocean = climate.ocean
    assert np.mean(climate.ice_fraction[ocean & (lat > 85)]) > 0.3
    assert np.max(climate.ice_fraction[ocean & (lat < 40)]) == 0.0


def test_land_ice_reads_the_warm_season_not_the_year():
    cfg = PlanetConfig()
    grid = Grid(144, 72, cfg.radius_km)
    lat = grid.lat2d_deg
    # One continental interior at 60-72° N: a cold year, a warm summer.
    land = (lat > 60) & (lat < 72) & (np.abs(grid.lon2d_deg) < 60)
    elevation = np.where(land, 150.0, -3000.0)
    climate = Climate(grid, cfg, elevation, land)
    climate._precompute_annual()
    interior = land & (climate.continentality > 0.5)
    assert interior.any()
    assert np.median(climate._annual_mean_raw[interior]) < 0.0
    assert np.max(climate.ice_fraction[interior]) == 0.0


def test_ease_latitude_leaves_everything_below_the_ease_alone():
    lim = np.deg2rad(58.0)
    lat = np.deg2rad(np.linspace(-90.0, 90.0, 721))
    eased = ease_latitude(lat, lim)
    knee = lim - np.deg2rad(LATITUDE_EASE_DEG)
    untouched = np.abs(lat) <= knee
    np.testing.assert_array_equal(eased[untouched], lat[untouched])
    assert np.all(np.abs(eased) < lim)
    assert np.all(np.diff(eased) >= 0.0)                       # monotone
    np.testing.assert_allclose(eased, -ease_latitude(-lat, lim))  # symmetric
    # The ease is continuous at the knee: no seam of piled-up nuclei.
    just_above = knee + 1e-6
    assert abs(float(ease_latitude(np.array([just_above]), lim)[0]) - just_above) < 1e-6


def test_climate_declination_uses_exact_geometry_at_high_tilt():
    cfg = PlanetConfig(axial_tilt_deg=60)
    grid = Grid(48, 24, cfg.radius_km)
    elevation = np.zeros((24, 48))
    climate = Climate(grid, cfg, elevation, elevation > 0)
    assert np.rad2deg(climate.declination(.125)) == pytest.approx(-37.761243907)
    assert np.rad2deg(climate.declination(0)) == pytest.approx(-60)
    assert np.rad2deg(climate.declination(.25)) == pytest.approx(0)


def test_a_narrow_limit_still_fits_its_ease():
    # The equatorial belt asks for 22°: the ease is half of that.
    lim = np.deg2rad(22.0)
    lat = np.deg2rad(np.linspace(0.0, 90.0, 181))
    eased = ease_latitude(lat, lim)
    assert np.all(eased < lim)
    np.testing.assert_array_equal(eased[lat <= lim / 2], lat[lat <= lim / 2])


def test_even_draws_keep_the_mid_latitudes_they_were_drawn_with():
    rng = np.random.default_rng(29)
    v = rng.normal(size=(20000, 3))
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    lat = np.arcsin(v[:, 2])
    eased = np.rad2deg(np.abs(ease_latitude(lat, np.deg2rad(58.0))))
    # An even sphere has 29.3% of its area poleward of 45°; the old
    # ``lim * tanh(lat / lim)`` kept only 13% of nuclei there.
    assert 0.27 < np.mean(eased >= 45.0) < 0.32
    assert np.mean(eased < 30.0) == pytest.approx(0.5, abs=0.02)
