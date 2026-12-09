"""Despiking removes one-cell height art, and only one-cell height art."""
import numpy as np

from world.dem_despike import despike


def test_a_lone_cell_spike_is_replaced_by_its_neighbourhood():
    z = np.full((40, 80), -3000.0)
    z[20, 40] = -200.0
    fixed = despike(z)
    assert fixed[20, 40] == -3000.0
    assert np.array_equal(np.delete(fixed.ravel(), 20 * 80 + 40),
                          np.delete(z.ravel(), 20 * 80 + 40))


def test_a_land_spike_is_removed_too():
    z = np.full((30, 60), 600.0)
    z[10, 30] = 3600.0
    assert despike(z)[10, 30] == 600.0


def test_a_ridge_is_not_a_spike():
    z = np.full((40, 80), -2500.0)
    z[20, 20:60] = 1500.0
    fixed = despike(z)
    assert np.all(fixed[20, 20:60] == 1500.0)


def test_a_broad_mountain_keeps_its_summit():
    rows, cols = np.mgrid[0:60, 0:120]
    dome = 4000.0 * np.exp(-(((rows - 30) ** 2 + (cols - 60) ** 2) / (2 * 8.0 ** 2)))
    z = -3000.0 + dome
    fixed = despike(z)
    assert fixed[30, 60] == z[30, 60]
    assert np.count_nonzero(fixed != z) == 0
