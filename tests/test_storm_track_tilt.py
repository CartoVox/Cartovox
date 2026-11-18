"""The storm track tilts poleward toward the east across each ocean basin, and
the trailing fronts reach less far on a basin's eastern side
(``Climate._basin_tilt``; packet
docs/scientific-evidence/v1-b14-eastern-rain-2026-11-18)."""

from dataclasses import replace

import numpy as np

from world.climate import Climate, STORM_TRACK_TILT_MAX_KM
from world.config import CONFIG
from world.sphere import Grid, smoothstep


def _climate(**overrides):
    grid = Grid(144, 72, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    # Two continents from 60° S to 60° N, 45° W-5° W and 5° E-45° E, with a
    # narrow sea between them and a broad basin round the far side: rows
    # poleward of 60° run round the planet unbroken.
    land = (np.abs(lat) < 60.0) & ((np.abs(lon + 25.0) < 20.0) | (np.abs(lon - 25.0) < 20.0))
    cfg = replace(CONFIG, width=144, height=72, **overrides)
    return Climate(grid, cfg, np.where(land, 300.0, -3000.0), land)


def _storm(climate):
    # A zonal storm track rising poleward from the subtropics.
    return smoothstep(25.0, 45.0, np.abs(climate.g.lat2d_deg))


def _cells(climate, low, high, west, east):
    lat, lon = climate.g.lat2d_deg, climate.g.lon2d_deg
    return climate.ocean & (lat > low) & (lat < high) & (lon > west) & (lon < east)


def test_the_eastern_basin_reads_a_more_poleward_storm_track():
    climate = _climate()
    storm = _storm(climate)
    tilted = climate._tilted(storm, "track")
    # The wide basin runs from 45° E round to 45° W; its eastern side is
    # off the western continent's west coast.
    east = _cells(climate, 30.0, 35.0, -95.0, -50.0)
    west = _cells(climate, 35.0, 45.0, 50.0, 95.0)
    assert tilted[east].mean() < 0.6 * storm[east].mean()
    assert tilted[west].mean() > storm[west].mean() + 0.05
    # The southern hemisphere's tilts the same way about its own pole.
    assert np.allclose(tilted, tilted[::-1])


def test_the_track_is_not_carried_into_the_trades():
    climate = _climate()
    storm = _storm(climate) + 0.5 * smoothstep(20.0, 0.0, np.abs(climate.g.lat2d_deg))
    tilted = climate._tilted(storm, "track")
    trades = _cells(climate, 0.0, climate.cfg.hadley_edge_deg - 5.0, 50.0, 95.0)
    assert np.allclose(tilted[trades], storm[trades])
    # Neither hemisphere reads the other's rows.
    at = climate._basin_tilt()["track"]
    h = storm.shape[0]
    assert (at[: h // 2] <= h // 2 - 1).all() and (at[h // 2:] >= h // 2).all()


def test_unbroken_seas_and_narrow_gaps_are_untilted():
    climate = _climate()
    storm = _storm(climate)
    tilted = climate._tilted(storm, "track")
    polar = np.abs(climate.g.lat2d_deg) > 65.0
    assert np.array_equal(tilted[polar], storm[polar])
    # The narrow sea between the continents (10° wide) barely tilts against
    # the broad basin's ends.
    at = climate._basin_tilt()["track"]
    narrow = _cells(climate, 35.0, 45.0, -4.0, 4.0)
    far_east = _cells(climate, 35.0, 45.0, -70.0, -50.0)
    moved = np.abs(at - np.arange(storm.shape[0])[:, None])
    assert moved[narrow].max() < 0.5 * moved[far_east].min()
    assert moved.max() * climate.g.dlat_km <= STORM_TRACK_TILT_MAX_KM + 1e-6


def test_the_shift_comes_ashore_without_a_step():
    climate = _climate()
    at = climate._basin_tilt()["track"]
    shift = np.abs(at - np.arange(at.shape[0])[:, None])
    lat, lon = climate.g.lat2d_deg, climate.g.lon2d_deg
    band = (lat > 30.0) & (lat < 45.0)
    # The western continent's west coast, at 45° W, and the sea beside it.
    coast_land = band & climate.land & (lon > -45.0) & (lon < -40.0)
    coast_sea = band & climate.ocean & (lon > -50.0) & (lon < -45.0)
    inland = band & climate.land & (lon > -28.0) & (lon < -20.0)
    assert shift[coast_land].mean() > 0.6 * shift[coast_sea].mean()
    assert shift[inland].mean() < 0.5 * shift[coast_land].mean()


def test_storms_formed_over_the_currents_only_climb_downstream():
    climate = _climate()
    at = climate._basin_tilt()["formed"]
    rows = np.arange(at.shape[0])[:, None]
    lat = climate.g.lat2d_deg
    poleward = np.where(lat > 0.0, rows - at, at - rows)
    # A cell reads its storms from no further poleward than itself.
    assert (poleward[climate.ocean] <= 1e-9).all()
    upstream = _cells(climate, 30.0, 45.0, 45.0, 55.0)
    downstream = _cells(climate, 30.0, 45.0, -95.0, -50.0)
    assert np.abs(poleward[upstream]).mean() < 0.3 * np.abs(poleward[downstream]).mean()


def test_the_trailing_fronts_shorten_on_the_eastern_side():
    climate = _climate()
    eastern = climate._basin_tilt()["eastern"]
    west_third = _cells(climate, 25.0, 40.0, 45.0, 120.0)
    east_wall = _cells(climate, 25.0, 40.0, -55.0, -45.0)
    narrow = _cells(climate, 25.0, 40.0, -4.0, 4.0)
    assert eastern[west_third].max() < 0.05
    assert eastern[east_wall].min() > 0.9
    assert eastern[narrow].max() == 0.0
    assert ((eastern >= 0.0) & (eastern <= 1.0)).all()


def test_a_retrograde_world_tilts_the_mirror_way():
    prograde = _climate()
    retrograde = _climate(rotation_direction="retrograde")
    storm = _storm(prograde)
    ahead = prograde._tilted(storm, "track")
    mirrored = retrograde._tilted(storm[:, ::-1], "track")[:, ::-1]
    assert np.allclose(ahead, mirrored)
