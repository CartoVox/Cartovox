"""Upwelling: the sea is cold where the wind drives surface water apart.

Equatorial upwelling under the trades (the Pacific and Atlantic cold tongues)
and coastal upwelling on eastern boundaries (Humboldt, Benguela, California,
Canary) cool the sea surface by Ekman divergence, read from the winds and the
coasts. Packet: docs/scientific-evidence/equatorial-upwelling-2026-10-15.
"""
from dataclasses import replace

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid


def _climate(land=None, *, width=288, height=144, **overrides):
    grid = Grid(width, height, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    if land is None:
        # One continent from 20° W to 20° E; the rest is one ocean whose
        # eastern shore is the continent's west coast.
        land = (np.abs(lon) < 20) & (np.abs(lat) < 60)
    cfg = replace(CONFIG, width=width, height=height, **overrides)
    climate = Climate(grid, cfg, np.where(land, 500.0, -4000.0), land)
    reference = 28.0 - 0.4 * np.abs(lat)
    return climate, grid, reference


def _at(grid, field, lat, lon):
    row = int(np.argmin(np.abs(grid.lat_deg - lat)))
    column = int(np.argmin(np.abs(grid.lon_deg - lon)))
    return float(field[row, column])


def test_trades_open_a_cold_tongue_on_the_eastern_side_of_the_basin():
    climate, grid, reference = _climate()
    easterly = np.full(reference.shape, -6.0)
    cooling = climate.upwelling_sst_cooling(easterly, np.zeros_like(easterly), reference)
    assert (cooling <= 0).all() and not cooling[climate.land].any()
    east = _at(grid, cooling, 0.5, -24)      # just off the basin's eastern shore
    west = _at(grid, cooling, 0.5, 60)       # the far western side of the basin
    assert -6.0 < east < -1.5, "a cold tongue of a few degrees at the eastern shore"
    assert east < 5 * west, "the warm water piles up on the western side"
    # Off the equator and away from the coasts, the trades pump the
    # thermocline but the open sea stays warm.
    assert _at(grid, cooling, 20.0, -90) > -0.2
    assert _at(grid, cooling, -20.0, -90) > -0.2


def test_equatorward_coastal_wind_chills_a_west_coast_and_poleward_wind_does_not():
    climate, grid, reference = _climate()
    southward = np.full(reference.shape, -6.0)   # equatorward in the north
    still = np.zeros_like(southward)
    cooling = climate.upwelling_sst_cooling(still, southward, reference)
    # Northern hemisphere: Ekman transport runs to the right of the wind,
    # offshore from the west coast, so cold water rises along it.
    coast = _at(grid, cooling, 27.0, -21)
    assert coast < -0.8
    assert coast < _at(grid, cooling, 27.0, -22) < 0, "coldest at the shore"
    # The east coast gets that same transport onshore: no upwelling.
    assert _at(grid, cooling, 27.0, 21) > -0.05
    # South of the equator the same wind is poleward, and turns to the left:
    # onshore at the west coast, no upwelling there.
    assert _at(grid, cooling, -27.0, -21) > -0.05
    # A poleward wind in the north is the same case.
    northward = climate.upwelling_sst_cooling(still, -southward, reference)
    assert _at(grid, northward, 27.0, -21) > -0.05
    # Far from any coast or the equator, nothing.
    assert _at(grid, cooling, 27.0, -100) > -0.1


def test_a_retrograde_world_puts_its_cold_tongue_on_the_other_side():
    climate, grid, reference = _climate(rotation_direction="retrograde")
    # A retrograde world's trades blow from the west.
    westerly = np.full(reference.shape, 6.0)
    cooling = climate.upwelling_sst_cooling(westerly, np.zeros_like(westerly), reference)
    assert _at(grid, cooling, 0.5, 24) < -1.5
    assert _at(grid, cooling, 0.5, -24) > _at(grid, cooling, 0.5, 24) + 1.0


def test_small_islands_do_not_stop_the_warm_water_piling_up():
    grid = Grid(288, 144, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    continent = (np.abs(lon) < 20) & (np.abs(lat) < 60)
    island = (np.abs(lon + 90) < 2) & (np.abs(lat) < 2)
    plain, _, reference = _climate(continent)
    dotted, _, _ = _climate(continent | island)
    easterly = np.full(reference.shape, -6.0)
    still = np.zeros_like(easterly)
    a = plain.upwelling_sst_cooling(easterly, still, reference)
    b = dotted.upwelling_sst_cooling(easterly, still, reference)
    # West of the island the basin's eastern shore is still the continent.
    assert _at(grid, b, 0.5, -100) == pytest.approx(_at(grid, a, 0.5, -100), abs=0.15)


def test_a_world_without_sea_has_no_upwelling():
    climate, _, reference = _climate(np.ones((144, 288), bool))
    wind = np.full(reference.shape, -6.0)
    assert not climate.upwelling_sst_cooling(wind, wind, reference).any()


def test_a_world_without_sea_runs_with_a_zero_sea_surface_anomaly():
    grid = Grid(72, 36, CONFIG.radius_km)
    land = np.ones((36, 72), bool)
    cfg = replace(CONFIG, width=72, height=36, moisture_iterations=8,
                  current_iterations=10, climate_samples_per_year=4)
    climate = Climate(grid, cfg, np.full(land.shape, 500.0), land).run()
    assert not climate.upwelling_cooling.any()
    assert not climate.sst_anomaly.any()


def test_cold_sea_stabilises_the_air_and_rains_less():
    climate, grid, _ = _climate(np.zeros((144, 288), bool))
    lat = grid.lat2d_deg
    u = np.full(lat.shape, -4.0)
    v = -2.0 * np.sin(np.deg2rad(lat)) * np.exp(-(lat / 12.0) ** 2) * 5.0  # converging trades
    temp = 28.0 - 0.4 * np.abs(lat)
    sst = temp.copy()
    plain = climate.precipitation(u, v, temp, sst)
    cold = np.where(np.abs(lat) < 6, -3.0, 0.0)
    chilled = climate.precipitation(u, v, temp + cold, sst + cold, sst_anomaly=cold)
    band = np.abs(lat) < 6
    assert chilled[band].mean() < 0.8 * plain[band].mean()
    # The same cooling of the surface without the stable air above it rains
    # more than with it.
    cooled_only = climate.precipitation(u, v, temp + cold, sst + cold)
    assert chilled[band].mean() < cooled_only[band].mean()
