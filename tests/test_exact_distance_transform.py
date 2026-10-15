"""The nearest-seed distance transform is exact on the sphere.

``sphere.jump_flood_distance`` keeps its name but is now an exact two-pass
transform. It is checked here against brute force: every cell against every
seed, with a well-conditioned great-circle formula.
"""
import numpy as np
import pytest

from world.sphere import Grid, jump_flood_distance


def _arc_km(grid, a, b):
    xyz = grid.xyz.reshape(-1, 3)
    p, q = xyz[a], xyz[b]
    return np.arctan2(np.linalg.norm(np.cross(p, q), axis=-1),
                      np.sum(p * q, axis=-1)) * grid.radius_km


def _brute_km(grid, mask):
    cells = np.arange(grid.h * grid.w)
    seeds = np.flatnonzero(mask)
    every = _arc_km(grid, np.repeat(cells, len(seeds)), np.tile(seeds, len(cells)))
    return every.reshape(len(cells), len(seeds)).min(axis=1).reshape(grid.h, grid.w)


def _check(grid, mask):
    distance, seed = jump_flood_distance(grid, mask)
    assert seed.dtype == np.int64 and seed.shape == mask.shape
    assert mask.reshape(-1)[seed.reshape(-1)].all(), 'every answer is a seed'
    truth = _brute_km(grid, mask)
    # The chosen seed is a nearest one, to rounding.
    chosen = _arc_km(grid, np.arange(grid.h * grid.w), seed.reshape(-1)).reshape(truth.shape)
    np.testing.assert_allclose(chosen, truth, rtol=0, atol=1e-7)
    # The returned distance is the arc to that seed (arccos of the dot product,
    # which is coarser near zero than the formula used here).
    np.testing.assert_allclose(distance, truth, rtol=0, atol=1e-3)
    assert (distance[mask] < 1e-3).all()


@pytest.mark.parametrize('trial', range(40))
def test_random_masks_match_brute_force(trial):
    rng = np.random.default_rng(trial)
    w, h = int(rng.integers(2, 48)), int(rng.integers(2, 30))
    grid = Grid(w, h, 6371.0)
    density = [0.002, 0.02, 0.1, 0.5, 0.95][trial % 5]
    mask = rng.random((h, w)) < density
    if not mask.any():
        mask[rng.integers(h), rng.integers(w)] = True
    _check(grid, mask)


def test_nearest_seed_across_the_date_line():
    grid = Grid(36, 18, 6371.0)
    mask = np.zeros((18, 36), bool)
    mask[9, 0] = True     # just east of 180 W
    mask[9, 20] = True
    distance, seed = jump_flood_distance(grid, mask)
    # The far-east column is one cell from the seed in column 0, not 35.
    assert seed[9, 35] == 9 * 36 + 0
    assert distance[9, 35] == pytest.approx(distance[9, 1])
    _check(grid, mask)


def test_nearest_seed_over_the_pole():
    grid = Grid(40, 20, 6371.0)
    mask = np.zeros((20, 40), bool)
    mask[0, 0] = True      # top row, beside the north pole
    mask[10, 20] = True
    distance, seed = jump_flood_distance(grid, mask)
    # The opposite meridian's top row reaches it across the pole.
    assert seed[0, 20] == 0
    assert distance[0, 20] < 2.5 * grid.dlat_km
    _check(grid, mask)


def test_single_row_and_single_column_grids():
    rng = np.random.default_rng(7)
    for w, h in ((1, 9), (9, 1), (1, 1), (2, 2)):
        grid = Grid(w, h, 6371.0)
        mask = rng.random((h, w)) < 0.4
        mask.flat[0] = True
        _check(grid, mask)


def test_empty_mask_has_no_seed():
    grid = Grid(24, 12, 6371.0)
    mask = np.zeros((12, 24), bool)
    distance, seed = jump_flood_distance(grid, mask)
    assert (seed == -1).all()
    assert np.all(distance == grid.radius_km * np.pi)
    _distance, label = jump_flood_distance(grid, mask, np.arange(12 * 24).reshape(12, 24))
    assert (label == -1).all()


def test_all_seed_mask_is_zero_everywhere():
    grid = Grid(24, 12, 6371.0)
    mask = np.ones((12, 24), bool)
    distance, seed = jump_flood_distance(grid, mask)
    assert np.array_equal(seed, np.arange(12 * 24).reshape(12, 24))
    assert np.all(distance < 1e-3)


def test_labels_are_carried_from_the_nearest_seed():
    rng = np.random.default_rng(3)
    grid = Grid(30, 16, 6371.0)
    mask = rng.random((16, 30)) < 0.05
    mask[3, 4] = True
    labels = rng.integers(0, 9, size=(16, 30)).astype(np.int32)
    _distance, seed = jump_flood_distance(grid, mask)
    _distance, label = jump_flood_distance(grid, mask, labels)
    assert np.array_equal(label, labels.reshape(-1)[seed])
    assert label.dtype == labels.dtype
