"""Canyon and mesa brushes must make landforms without opening new seas."""
import numpy as np
import pytest

from world.sculpt_stroke import apply_stroke
from world.sphere import Grid


@pytest.mark.parametrize("tool", ["canyon", "mesa"])
def test_landform_brush_preserves_sea_and_coast_and_has_a_flat_inner_footprint(tool):
    grid = Grid(360, 180, 6371)
    before = np.full((grid.h, grid.w), 500.)
    before[:, :180] = -1000
    after = before.copy()
    operation = dict(mode="stroke", tool=tool, radius_km=1000, delta_m=2000,
                     target_m=1600, strength=1, hardness=.4,
                     path=[{"lat": 0, "lon": 3}])
    apply_stroke(grid, after, operation)
    np.testing.assert_array_equal(after[before < 0], before[before < 0])
    assert np.all(after[before > 0] > 0)
    assert np.any(after != before)
    if tool == "canyon":
        assert after.min() == before.min()
        assert np.any(after == 1) and np.all(after[before > 0] <= 500)
    else:
        assert np.any(after == 1600)
        assert np.all(after[before > 0] >= 500)


@pytest.mark.parametrize("tool", ["canyon", "mesa"])
def test_light_pen_pressure_still_changes_ground(tool):
    grid = Grid(180, 90, 6371)
    before = np.full((grid.h, grid.w), 500.)
    def painted(pressure):
        out = before.copy()
        apply_stroke(grid, out, dict(tool=tool, radius_km=1000, hardness=.5,
                                    delta_m=200, target_m=1200, pressure="strength",
                                    path=[{"lat": 0, "lon": 0, "p": pressure}]))
        return out
    light = np.max(np.abs(painted(.35) - before))
    full = np.max(np.abs(painted(1) - before))
    assert 0 < light < full


def test_weather_wears_crests_more_than_it_fills_hollows():
    """Weather is Smooth that takes off the heights faster than it settles in
    the low ground: a ridge loses more than its trench gains, so the ground
    beneath it is lowered on balance, where Smooth keeps its mean."""
    grid = Grid(360, 180, 6371)
    _rows, cols = np.indices((grid.h, grid.w))
    before = np.where(cols % 6 < 3, 1400.0, 600.0)
    path = [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 6}]

    def painted(tool):
        out = before.copy()
        apply_stroke(grid, out, dict(mode="stroke", tool=tool, radius_km=500, hardness=.6,
                                    strength=1, path=path))
        return out - before

    weather, smooth = painted("weather"), painted("smooth")
    ridge, trench = before > 1000, before < 1000
    assert weather[ridge].min() < -100 and weather[trench].max() > 10
    assert abs(weather[ridge].sum()) > 2 * weather[trench].sum()
    assert weather.sum() < 0.5 * smooth.sum() - 1000


def _mountain_world():
    """A continent with a range down its middle and the sea round it."""
    grid = Grid(180, 90, 6371)
    lat, lon = grid.lat2d, grid.lon2d
    land = (np.abs(lat) < 0.7) & (np.abs(lon) < 1.2)
    ridge = 2600.0 * np.exp(-((lon / 0.25) ** 2)) * np.cos(lat * 4) ** 2
    before = np.where(land, 300.0 + ridge + 200.0 * np.cos(lat * 9), -3000.0)
    return grid, before


def test_erode_wears_the_ground_under_the_brush_with_the_worlds_erosion():
    """Erode is the build's own erosion (hydrology.erosion_increment) kept
    under the brush: valleys cut into the range it is painted over, nothing
    beyond the brush or in the sea moves, and land stays land."""
    from world.sculpt_stroke import eroded_ground, stroke_mask
    grid, before = _mountain_world()
    operation = dict(mode="stroke", tool="erode", radius_km=600, hardness=.5, strength=1,
                     path=[{"lat": -10, "lon": 0}, {"lat": 10, "lon": 0}])
    after = before.copy()
    apply_stroke(grid, after, operation)
    change = after - before
    reach = stroke_mask(grid, operation)
    assert np.all(change[~reach] == 0)
    assert np.all(change[before <= 0] == 0)
    assert np.all(after[before > 0] > 0)
    # The water took more off the range than it laid down.
    assert change[reach].min() < -10 and change[reach].sum() < 0
    # Under the brush's flat middle it is exactly the world's erosion.
    worn = eroded_ground(grid, before)
    centre = (np.abs(grid.lat2d) < np.radians(2)) & (np.abs(grid.lon2d) < np.radians(2))
    np.testing.assert_allclose(after[centre], worn[centre])


def test_smooth_coast_smooths_the_shore_and_leaves_hills_and_sea_floor():
    """Smooth coast is Smooth only near sea level: a ragged coast's land and
    sea cells move toward the smoothed ground, while ground more than
    SHORE_BAND_M above or below the sea does not move at all."""
    from world.sculpt_stroke import SHORE_BAND_M
    grid = Grid(360, 180, 6371)
    _rows, cols = np.indices((grid.h, grid.w))
    # A coast of teeth: land and sea alternate every two columns near the
    # shore, with hills inland and deep sea offshore.
    before = np.where(cols < 176, 1500.0, np.where(cols > 184, -3000.0,
                      np.where(cols % 4 < 2, 120.0, -120.0)))
    after = before.copy()
    apply_stroke(grid, after, dict(mode="stroke", tool="shore", radius_km=900, hardness=.6,
                                  strength=1, path=[{"lat": -5, "lon": 0}, {"lat": 5, "lon": 0}]))
    far = np.abs(before) >= SHORE_BAND_M
    np.testing.assert_array_equal(after[far], before[far])
    # The coast is crossed fewer times along each row under the brush.
    middle = np.abs(grid.lat2d[:, 0]) < np.radians(3)
    band = slice(170, 191)

    def crossings(field):
        land = field[middle][:, band] > 0
        return int(np.count_nonzero(land[:, 1:] != land[:, :-1]))

    assert crossings(after) < 0.7 * crossings(before)
