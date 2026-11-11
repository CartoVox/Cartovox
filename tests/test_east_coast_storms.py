"""Cool-season storms that form over warm western boundary currents and rain
on the coasts upwind of them (``Climate._east_coast_storms``; packet
docs/scientific-evidence/v16-climate-2026-11-10, round three)."""

from dataclasses import replace

import numpy as np

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid


def _climate(warm_lon=(20.0, 35.0), **overrides):
    grid = Grid(144, 72, CONFIG.radius_km)
    lon = grid.lon2d_deg
    # One continent from 60° W to 20° E, with a warm current beside it.
    land = (lon > -60.0) & (lon < 20.0)
    cfg = replace(CONFIG, width=144, height=72, **overrides)
    climate = Climate(grid, cfg, np.where(land, 300.0, -3000.0), land)
    warm = np.where(~land & (lon > warm_lon[0]) & (lon < warm_lon[1]), 2.5, 0.0)
    return climate, warm


def _band(climate, low, high):
    lat, lon = climate.g.lat2d_deg, climate.g.lon2d_deg
    return lambda west, east: (lat > low) & (lat < high) & (lon > west) & (lon < east)


def test_the_coast_upwind_of_a_warm_current_gets_its_storms_out_of_summer():
    climate, warm = _climate()
    tilt = np.deg2rad(climate.orbit.obliquity_deg)
    coast = _band(climate, 30.0, 35.0)(15.0, 20.0)
    inland = _band(climate, 30.0, 35.0)(-40.0, -20.0)
    far_coast = _band(climate, 30.0, 35.0)(-60.0, -50.0)
    winter = climate._east_coast_storms(warm, -tilt)
    equinox = climate._east_coast_storms(warm, 0.0)
    summer = climate._east_coast_storms(warm, tilt)
    assert winter[coast].min() > 0.5 and equinox[coast].min() > 0.5
    assert summer[coast].max() == 0.0
    # They fade inland, and the western coast, upwind of nothing warm, has
    # none; nor has the sea, whose storms are the storm track's.
    assert winter[inland].max() < 0.5 * winter[coast].min()
    assert winter[far_coast].max() < 0.1
    assert not winter[~climate.land].any()
    # The tropics keep their trades.
    assert winter[_band(climate, 10.0, 20.0)(10.0, 20.0)].max() == 0.0
    # A sea that is not warm raises no storms.
    assert not climate._east_coast_storms(-warm, -tilt).any()


def test_a_retrograde_world_raises_them_on_its_western_coasts():
    # Its storms run east to west and its boundary currents on the eastern
    # shores of its oceans: the coast upwind of a warm sea is the west coast.
    climate, warm = _climate(warm_lon=(-75.0, -60.0), rotation_direction="retrograde")
    band = _band(climate, 30.0, 35.0)
    tilt = np.deg2rad(climate.orbit.obliquity_deg)
    winter = climate._east_coast_storms(warm, -tilt)
    assert winter[band(-60.0, -55.0)].min() > 0.5
    assert winter[band(15.0, 20.0)].max() < 0.1


def test_without_a_sea_anomaly_or_a_season_there_are_none():
    climate, warm = _climate()
    assert climate._east_coast_storms(None, 0.0) == 0.0
    assert climate._east_coast_storms(warm, None) == 0.0
