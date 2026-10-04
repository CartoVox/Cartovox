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
