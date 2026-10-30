"""Storage/spill reference cases with analytical volume and connected water."""
import numpy as np
import pytest

from world.depression_storage import fill_surface_water, StorageGeometry
from world.sphere import Grid


def bowls():
    grid = Grid(16, 8, 100.)
    grid.cell_area_km2[:] = 1e-6  # exactly one m2 per test cell
    z = np.full((8, 16), -10.)
    land = np.zeros(z.shape, bool); land[1:7, 3:13] = True
    z[land] = 9.; z[3:5, 5:7] = 1.; z[3:5, 9:11] = 2.; z[3:5, 7:9] = 5.
    return grid, z, land


@pytest.mark.parametrize('volume', [0., 4., 16., 20., 28., 30., 76., 100.])
def test_finite_pulse_fills_then_spills_then_merges_without_losing_water(volume):
    grid, z, land = bowls(); source = np.zeros(z.shape); source[3, 5] = volume
    result = fill_surface_water(grid, z, land, source)
    if volume <= 16:
        left, right, saddle = 1+volume/4, 2., 5.
    elif volume <= 28:
        left, right, saddle = 5., 2+(volume-16)/4, 5.
    else:
        left = right = saddle = min(9., 5+(volume-28)/12)
    np.testing.assert_allclose(result.depth_m[3:5, 5:7], left-1)
    np.testing.assert_allclose(result.depth_m[3:5, 9:11], right-2)
    np.testing.assert_allclose(result.depth_m[3:5, 7:9], saddle-5)
    assert result.ocean_m3 == pytest.approx(max(0, volume-76))
    assert result.retained_m3 == pytest.approx(min(volume, 76))
    assert result.depth_m.sum() == pytest.approx(result.retained_m3)
    assert result.source_m3 == pytest.approx(result.retained_m3+result.ocean_m3)
    assert not result.depth_m[~land].any()


def test_low_water_stays_where_it_arrived_not_in_the_globally_deepest_bowl():
    grid, z, land = bowls(); source = np.zeros(z.shape); source[3, 9] = 4.
    result = fill_surface_water(grid, z, land, source)
    assert not result.depth_m[3:5, 5:7].any()
    np.testing.assert_allclose(result.depth_m[3:5, 9:11], 1.)


@pytest.mark.parametrize('seed', range(20))
def test_random_nested_terrain_preserves_water_and_only_paints_level_pools(seed):
    grid = Grid(12, 6, 100.)
    rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (6, 12)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    volume = rng.random(z.shape) * grid.cell_area_km2 * 1e6
    result = fill_surface_water(grid, z, land, volume)
    actual = float((result.depth_m * grid.cell_area_km2 * 1e6).sum())
    assert actual == pytest.approx(result.retained_m3, rel=1e-12)
    assert actual+result.ocean_m3 == pytest.approx(result.source_m3, rel=1e-12)
    assert (result.depth_m >= 0).all() and np.isfinite(result.depth_m).all()
    water = result.depth_m > 1e-10
    surface = z+result.depth_m
    for neighbor_surface, neighbor_water in zip(grid.neighbors8(surface), grid.neighbors8(water)):
        touching = water & neighbor_water
        np.testing.assert_allclose(surface[touching], neighbor_surface[touching], atol=1e-10)


def test_all_land_planet_keeps_water_instead_of_exporting_to_a_fake_ocean():
    grid = Grid(12, 6, 100.); z = np.zeros((6, 12)); land = np.ones(z.shape, bool)
    source = grid.cell_area_km2*1e6*2
    result = fill_surface_water(grid, z, land, source)
    np.testing.assert_allclose(result.depth_m, 2.)
    assert result.ocean_m3 == 0
    assert result.retained_m3 == pytest.approx(source.sum())


def test_overflow_enters_the_adjacent_bowl_before_a_deeper_remote_bowl():
    grid = Grid(24, 10, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((10, 24), -10.); land = np.zeros(z.shape, bool)
    land[1:9, 2:22] = True; z[land] = 9.
    for start, level in ((4, 1), (6, 5), (8, 2), (10, 5), (12, 3)):
        z[4:6, start:start+2] = level
    source = np.zeros(z.shape); source[4, 12] = 12.
    result = fill_surface_water(grid, z, land, source)
    np.testing.assert_array_equal(result.depth_m[4:6, 4:6], 0.)
    np.testing.assert_allclose(result.depth_m[4:6, 8:10], 1.)
    np.testing.assert_allclose(result.depth_m[4:6, 12:14], 2.)
    assert result.retained_m3 == 12. and result.ocean_m3 == 0.


def test_overflow_from_an_ocean_connected_root_still_fills_a_downstream_lake():
    grid = Grid(24, 10, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((10, 24), -10.); land = np.zeros(z.shape, bool)
    land[1:9, 2:22] = True; z[land] = 20.
    z[4, 6:22] = [4, 4, 8, 7, 6, 5, 1, 1, 5, 4, 3, 2, 1, 0, 0, 0]
    source = np.zeros(z.shape); source[4, 6] = 12.
    result = fill_surface_water(grid, z, land, source)
    np.testing.assert_allclose(result.depth_m[4, 6:8], 4.)
    np.testing.assert_allclose(result.depth_m[4, 12:14], 2.)
    assert result.retained_m3 == 12. and result.ocean_m3 == 0.


@pytest.mark.parametrize('seed', range(100))
@pytest.mark.parametrize('factor', [.1, 10., 100.])
def test_nested_and_serial_overflow_conserve_large_and_small_pulses(seed, factor):
    grid = Grid(13, 7, 100.)
    rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (7, 13)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    source = np.where(land, rng.random(z.shape)*grid.cell_area_km2*1e6*factor, 0.)
    result = fill_surface_water(grid, z, land, source)
    measured = float((result.depth_m*grid.cell_area_km2*1e6).sum())
    assert measured == pytest.approx(result.retained_m3, rel=1e-12, abs=1e-5)
    assert measured+result.ocean_m3 == pytest.approx(result.source_m3, rel=1e-12)


def test_prepared_geometry_keeps_water_runs_and_caller_mutations_separate():
    grid, z, land = bowls()
    geometry = StorageGeometry(grid, z, land)
    source = np.zeros(z.shape); source[3, 5] = 20.
    before = geometry.fill(source)
    geometry.fill(source*10)
    z[:] = -999; land[:] = False; grid.cell_area_km2[:] = 3.
    again = geometry.fill(source)
    np.testing.assert_array_equal(again.depth_m, before.depth_m)
    assert (again.retained_m3, again.ocean_m3) == (before.retained_m3, before.ocean_m3)
    assert not geometry.fill(np.zeros(source.shape)).depth_m.any()


@pytest.mark.parametrize('seed', range(100))
def test_relevelling_standing_water_cannot_move_or_drain_it_without_new_input(seed):
    grid = Grid(13, 7, 100.); rng = np.random.default_rng(seed)
    z = rng.integers(0, 12, (7, 13)).astype(float)
    land = rng.random(z.shape) > .08; z[~land] = -1.
    geometry = StorageGeometry(grid, z, land)
    area = grid.cell_area_km2*1e6
    first = geometry.fill(np.where(land, rng.random(z.shape)*area*10., 0.))
    # The time integrator relevels remaining water after losses. With no new
    # input or loss, every settled pool must persist, not just the global sum.
    again = geometry.fill(first.depth_m*area)
    np.testing.assert_allclose(again.depth_m, first.depth_m, rtol=1e-12, atol=1e-10)
    assert again.ocean_m3 <= max(1e-5, first.retained_m3*1e-12)


def test_a_lakes_overflow_course_on_the_shore_enters_the_sea(monkeypatch):
    """Nine in ten river cells still running along a shore were a lake's
    overflow course, which leaves along the native forest: that forest now
    takes the channels' shore rule too (settled_water._shore_mouths)."""
    from world import channel_wander
    width, height = 72, 36
    grid = Grid(width, height, 3000.0)
    land = np.zeros((height, width), bool)
    land[10:26, 20:52] = True
    elevation = np.where(land, 50.0 + 2.0 * (52 - np.arange(width))[None, :], -200.0)
    shore = land & ~np.all([np.roll(np.roll(land, dy, 0), dx, 1)
                            for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)

    def along_the_shore(grid, heads, land_, adjacent, seed, down, fixed=None, flat_distance=None):
        # The worst a swing could do: every shore cell sent on along the shore.
        down = np.asarray(down, dtype=np.int64).ravel().copy()
        flat = shore.ravel()
        for cell in np.flatnonzero(flat):
            for other in adjacent[:8, cell]:
                if flat[other] and heads.ravel()[other] < heads.ravel()[cell]:
                    down[cell] = other
                    break
        return down

    monkeypatch.setattr(channel_wander, "swing_channels", along_the_shore)
    geometry = StorageGeometry(grid, elevation, land, swing_seed=23)
    receiver = np.asarray(geometry.flow.receiver).ravel()
    cells = np.flatnonzero(shore.ravel() & (receiver >= 0))
    assert cells.size
    assert not (land.ravel()[receiver[cells]] & shore.ravel()[receiver[cells]]).any()
