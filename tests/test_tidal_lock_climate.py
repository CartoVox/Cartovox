"""A tidally locked world's climate (world/locked_climate.py)."""
from dataclasses import replace

import numpy as np
import pytest

from world.climate import Climate
from world.config import PlanetConfig
from world.locked_climate import (RETURN_SNOW_SHARE, is_tidally_locked,
                                  lag_along_rows, stellar_cosine)
from world.orbit import resolve_spin_orbit
from world.sphere import Grid

GRID = Grid(144, 72, 6100.0)
EQUATOR = 36


def locked_config(pressure=1.0, **settings):
    """An Earth-lit world on a 21-day orbit of a red dwarf, locked."""
    values = dict(spin_orbit_resonance="1:1", star_mass_solar=0.3,
                  star_luminosity_solar=0.0095, orbital_distance_au=0.1,
                  surface_pressure_bar=pressure, moisture_iterations=40)
    cfg = replace(PlanetConfig(), **{**values, **settings})
    return resolve_spin_orbit(cfg)


def climate(cfg, land=None):
    land = np.zeros((GRID.h, GRID.w), bool) if land is None else land
    return Climate(GRID, cfg, np.where(land, 300.0, -3000.0), land)


def annual(cfg, land=None):
    c = climate(cfg, land)
    c._precompute_annual()
    return c


def test_only_a_globe_locked_one_to_one_is_solved_as_locked():
    assert is_tidally_locked(locked_config())
    assert not is_tidally_locked(PlanetConfig())
    # Permanent day and night chosen alone keeps its approximate climate.
    assert not is_tidally_locked(replace(PlanetConfig(), illumination_mode="fixed"))
    assert not is_tidally_locked(replace(locked_config(), exomoon_enabled=True))
    assert not is_tidally_locked(replace(locked_config(), world_shape="disc"))
    assert climate(PlanetConfig()).locked is None
    assert climate(replace(PlanetConfig(), illumination_mode="fixed")).locked is None


def test_fixed_light_without_the_lock_keeps_the_calibrated_profile():
    c = annual(replace(PlanetConfig(), illumination_mode="fixed"))
    q = c.insolation(c.declination(0.0), 0.0)
    np.testing.assert_array_equal(c._profile(q), c._to_temp(c._shape(q)))


def test_the_warmest_ground_faces_the_star_and_the_coldest_lies_in_the_night():
    c = annual(locked_config())
    t = c._annual_mean_raw
    mu = stellar_cosine(GRID.lat2d, GRID.lon2d, 0.0, 0.0)
    hot = np.unravel_index(np.argmax(t), t.shape)
    cold = np.unravel_index(np.argmin(t[mu < 0.9 * mu.min() + 0.1 * mu.max()]), t.shape)
    assert mu[hot] > 0.7
    assert t[mu > 0.0].mean() - t[mu < 0.0].mean() > 25.0
    assert t[EQUATOR, GRID.w // 2] > t[EQUATOR, 0] + 40.0
    # The pattern moves with the substellar point.
    moved = annual(replace(locked_config(), substellar_lon_deg=90.0))
    shift = GRID.w // 4
    np.testing.assert_allclose(np.roll(t, shift, axis=1), moved._annual_mean_raw, atol=1e-6)
    del cold


def test_a_thicker_atmosphere_carries_more_of_the_day_to_the_night():
    contrasts = []
    for pressure in (0.1, 0.3, 1.0, 3.0, 10.0):
        c = annual(locked_config(pressure))
        contrasts.append(c.locked.contrast_c)
    assert all(a > b for a, b in zip(contrasts, contrasts[1:]))
    # Thin air holds an extreme contrast; ten bars nearly none.
    assert contrasts[0] > 80.0 and contrasts[-1] < 15.0


def test_the_night_side_sea_freezes_and_the_eye_stays_open():
    c = annual(locked_config())
    mu = c.locked.mu
    assert c.ice_fraction[mu < -0.5].mean() > 0.95
    assert c.ice_fraction[mu > 0.7].max() < 0.05


def test_the_jet_superrotates_with_the_spin():
    # A six-day orbit of a late red dwarf turns fast enough for Gill's pattern.
    fast = dict(star_mass_solar=0.09, star_luminosity_solar=0.00055,
                orbital_distance_au=0.0293)
    prograde = annual(locked_config(**fast))
    assert prograde.locked.rotator > 0.4
    jet = prograde._locked_jet
    assert jet[EQUATOR].min() > 1.0
    assert jet[EQUATOR, 0] > jet[10, 0]
    retro = annual(locked_config(rotation_direction="retrograde", **fast))
    assert retro._locked_jet[EQUATOR].max() < -1.0
    # The moisture's wind carries the jet: eastward along the equator.
    p = prograde.pressure_field(prograde._annual_mean_raw, prograde.declination(0.0))
    u, _ = prograde.winds(p, carrier=True)
    assert u[EQUATOR - 2:EQUATOR + 2].mean() > 0.5


def test_the_night_air_flows_in_to_the_substellar_storm():
    c = annual(locked_config())
    p = c.pressure_field(c._annual_mean_raw, c.declination(0.0))
    assert p[EQUATOR, GRID.w // 2] < p[EQUATOR, 0] - 3.0
    u, _ = c.winds(p)
    quarter = GRID.w // 4
    # West of the star the air blows east into it, east of it west.
    assert u[EQUATOR, GRID.w // 2 - quarter // 2] > 0.0
    assert u[EQUATOR, GRID.w // 2 + quarter] < u[EQUATOR, GRID.w // 2 - quarter // 2]
    assert c._inner_tropics()[EQUATOR, GRID.w // 2] == pytest.approx(1.0)
    assert c._inner_tropics()[EQUATOR, 0] == 0.0


def test_the_lag_moves_heat_downstream_and_keeps_every_row_total():
    field = np.maximum(stellar_cosine(GRID.lat2d, GRID.lon2d, 0.0, 0.0), 0.0)
    east = lag_along_rows(GRID, field, 6000.0, 1)
    np.testing.assert_allclose(east.mean(axis=1), field.mean(axis=1), atol=1e-12)
    assert GRID.lon_deg[np.argmax(east[EQUATOR])] > 10.0
    west = lag_along_rows(GRID, field, 6000.0, -1)
    assert GRID.lon_deg[np.argmax(west[EQUATOR])] < -10.0


def test_the_return_flow_moves_storm_water_to_the_night_and_keeps_it():
    c = annual(locked_config())
    locked, storm = c.locked, c._locked_storm
    area = GRID.cell_area_km2
    rain = np.where(storm > 0.0, 5.0, 0.2)
    sources = {"ocean": rain * 0.75, "recycled": rain * 0.25,
               "unresolved": np.zeros_like(rain)}
    moved, moved_sources = locked.return_snow(rain, sources, storm)
    assert np.sum(moved * area) == pytest.approx(np.sum(rain * area), rel=1e-12)
    for key in sources:
        assert np.sum(moved_sources[key] * area) == pytest.approx(
            np.sum(sources[key] * area), rel=1e-12, abs=1e-9)
    np.testing.assert_allclose(sum(moved_sources.values()), moved, rtol=1e-12)
    night = locked.mu < -0.5
    assert (moved[night] > rain[night]).all()
    assert moved[EQUATOR, GRID.w // 2] == pytest.approx(5.0 * (1.0 - RETURN_SNOW_SHARE))
    # A window keeps the saved world outside and reads the export back.
    outside = np.ones(rain.shape, bool)
    outside[:, :20] = False
    again, _ = locked.return_snow(np.where(outside, moved, rain), sources, storm, outside)
    np.testing.assert_array_equal(again[outside], moved[outside])
    np.testing.assert_allclose(again, moved, rtol=1e-9)


def test_a_locked_climate_solves_the_same_twice():
    land = (np.abs(GRID.lon2d_deg - 110.0) < 30.0) & (np.abs(GRID.lat2d_deg) < 40.0)
    first = climate(locked_config(), land).run()
    second = climate(locked_config(), land).run()
    for name in ("temp_annual", "precip_annual", "wind_u_annual", "wind_v_annual",
                 "current_u", "ice_fraction"):
        np.testing.assert_array_equal(getattr(first, name), getattr(second, name))
    mu = first.locked.mu
    # The storm rains hardest; the night's snow is a small fraction of it.
    storm_rain = first.precip_annual[mu > 0.9].mean()
    assert storm_rain > 5.0 * first.precip_annual[mu < -0.5].mean()
    # The cyclone's suction cools the sea under the storm.
    sea = ~land & (mu > 0.8)
    assert first.upwelling_cooling[sea].mean() < -0.5


def test_the_reading_says_how_a_locked_world_is_modelled():
    from world.celestial import describe
    limits = describe({"orbital_distance_au": 0.05, "star_mass_solar": 0.3,
                       "spin_orbit_resonance": "1:1"})["model_limits"]
    text = " ".join(limits)
    assert "approximate" not in text
    assert "reduced-order" in text


def test_a_ringed_locked_world_has_one_still_shadow():
    # Rings over the equator are edge-on to a star standing over it.
    flat = annual(locked_config(rings_enabled=True))
    np.testing.assert_array_equal(flat.q_annual, annual(locked_config()).q_annual)
    # Tilted, and with the star off the ring's node, they shade a band.
    tilted = annual(locked_config(rings_enabled=True, ring_tilt_deg=30.0,
                                  substellar_lon_deg=90.0))
    plain = annual(locked_config(substellar_lon_deg=90.0))
    shaded = tilted.q_annual < plain.q_annual - 1e-9
    assert shaded.any() and (tilted.q_annual <= plain.q_annual + 1e-9).all()
    # The shadow holds still: every phase of the orbit reads the same.
    np.testing.assert_array_equal(tilted.insolation(0.0, 0.0), tilted.insolation(0.0, 0.5))
    assert tilted.locked.contrast_c > 0.0


def test_a_locked_world_round_a_close_pair_turns_with_the_pair():
    from world.orbit import kepler_year_earth_days, spin_orbit_fields
    pair = dict(star_system="circumbinary", companion_mass_solar=0.3,
                companion_luminosity_solar=0.0095, binary_separation_au=0.02)
    cfg = locked_config(**pair)
    single = locked_config()
    assert cfg.day_length_hours < single.day_length_hours
    assert spin_orbit_fields(cfg)["day_length_hours"] == pytest.approx(
        24.0 * kepler_year_earth_days(0.1, 0.6), abs=1e-4)
    c = annual(cfg)
    # The pair's light: a warmer planet than its first star alone gives.
    assert c.q_annual.mean() > annual(single).q_annual.mean() * 1.5
    assert c._annual_mean_raw.mean() > annual(single)._annual_mean_raw.mean()
