"""Dirty numerical reads against whole-grid references, without a build."""
from types import SimpleNamespace

import numpy as np
import pytest

from world import relief_light, terrain_metrics, terrain_updates
from world.local_routing import ForestReadings
from world.settled_water import forest_drainage
from world.sphere import Grid


@pytest.mark.parametrize("row,col", [(38, 44), (27, 0), (0, 7), (94, 191)])
def test_descent_reuses_the_saved_slope_and_reads_a_second_ring(monkeypatch, row, col):
    grid = Grid(192, 96, 6371.)
    ground = np.random.default_rng(14).normal(0, 900, (96, 192))
    full = terrain_metrics.maximum_descent
    slope = full(grid, ground)
    raised = ground.copy()
    raised[row, col] += 1500
    calls = []

    def measure(g, z):
        calls.append(z.shape)
        return full(g, z)

    monkeypatch.setattr(terrain_metrics, "maximum_descent", measure)
    np.testing.assert_array_equal(terrain_updates.descent(grid, ground, ground, slope), slope)
    assert not calls
    actual = terrain_updates.descent(grid, raised, ground, slope)
    if 2 <= row < grid.h - 2:
        assert calls == [(5, 6)]
    else:
        assert calls == [ground.shape]
    np.testing.assert_array_equal(actual, full(grid, raised))
    np.testing.assert_array_equal(slope, full(grid, ground))


@pytest.mark.parametrize("row,col", [(0, 10), (48, 0), (48, 110), (95, 191)])
def test_map_light_reuses_clean_cells_and_preserves_the_prior_tile(monkeypatch, row, col):
    z = np.random.default_rng(7).normal(0, 2000, (96, 192)).astype(np.float32)
    km_x = np.linspace(3., 40., len(z))
    full = relief_light.cell_terms
    original = full(z, z > 0, km_x, 30.)
    prior = z, z > 0, original
    sizes = []

    def measure(z, *args):
        sizes.append(z.size)
        return full(z, *args)

    monkeypatch.setattr(relief_light, "cell_terms", measure)
    assert relief_light.map_terms(z, z > 0, km_x, 30., prior) is original
    changed = z.copy()
    changed[row, col] = 12000.
    patched = relief_light.map_terms(changed, changed > 0, km_x, 30., prior)
    assert len(sizes) == 1 and sizes[0] < z.size / 10
    for key, expected in full(changed, changed > 0, km_x, 30.).items():
        np.testing.assert_array_equal(patched[key], expected)
        np.testing.assert_array_equal(original[key], full(z, z > 0, km_x, 30.)[key])
    # A distant second change can make a single crop more expensive.
    changed[::5, ::5] += 8
    relief_light.map_terms(changed, changed > 0, km_x, 30., prior)
    assert sizes[-1] == z.size


def test_turned_channels_restore_old_and_new_totals_and_do_not_double_count_lakes():
    rng = np.random.default_rng(23)
    shape = (40, 80)
    size = np.prod(shape)
    grid = Grid(80, 40, 6371.)
    area = grid.cell_area_km2.ravel()
    land = rng.random(size) > .3
    down = np.where(land, np.minimum(np.arange(size) + rng.integers(1, 9, size), size - 1), -1)
    down[-1] = -1
    pools = np.zeros(size, dtype=int)
    pools[10:14], pools[200:206] = 1, 2
    down[10:14] = -1
    total = forest_drainage(down, land, area, pools)
    saved = SimpleNamespace(hyd=SimpleNamespace(channel_downstream=down, lake_id=pools - 1),
                            land=land.reshape(shape), water_readings=(None, total))
    fallback = ForestReadings(1024 * 1024)
    readings = terrain_updates.SavedDrainage(grid, saved, fallback)
    for count in (0, 3, 30, 600):
        turned = down.copy()
        cells = rng.choice(size - 2, count, replace=False)
        turned[cells] = cells + 1
        lakes = pools.copy()
        lakes[10:12] = 0
        lakes[80:82] = 3
        np.testing.assert_array_equal(
            forest_drainage(turned, land, area, lakes, readings=readings),
            forest_drainage(turned, land, area, lakes))
        if count <= 3:
            assert fallback.cache.peek("forest") is None
    np.testing.assert_array_equal(
        forest_drainage(down, ~land, area, pools, readings=readings),
        forest_drainage(down, ~land, area, pools))
    np.testing.assert_array_equal(total, forest_drainage(down, land, area, pools))


def test_working_precision_survives_the_archive_rounding_without_aliasing():
    from world.stage_checkpoint import _round_to_archive

    z = np.zeros((20, 40))
    area = np.full_like(z, 1. / 3)
    slope = np.full_like(z, 1. / 11)
    terrain = SimpleNamespace(elev=z, hyd=SimpleNamespace(max_slope=slope, drainage_km2=area))
    saved = terrain_updates.retain(terrain)
    for a in (area, slope, *saved):
        _round_to_archive(a)
    assert saved[0][0, 0] == 1. / 11 != slope[0, 0]
    assert saved[1][0, 0] == 1. / 3 != area[0, 0]
    z[0, 0] = 1. / 3
    assert terrain_updates.retain(terrain) is None
