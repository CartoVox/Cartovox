"""The planar distance transform behind label depth is exact.

``labels.depth_inside`` (where an area name sits, and the signed shore
distance styles and atlas plates draw coasts with) used to be a jump flood,
which missed the nearest outside cell on a few cells. It is now an exact
two-pass transform (``labels.squared_distance_to``), checked here against
brute force: every cell against every outside cell.
"""
import numpy as np
import pytest

from world.labels import depth_inside, interior_points, squared_distance_to


def _brute_squared(seeds):
    h, w = seeds.shape
    yy, xx = np.mgrid[0:h, 0:w]
    best = np.full((h, w), np.inf)
    for y, x in np.argwhere(seeds):
        best = np.minimum(best, (yy - y) ** 2 + (xx - x) ** 2)
    return best


def _brute_depth(mask, border_is_outside=True):
    out = ~mask
    if border_is_outside:
        out = out.copy()
        out[0, :] = out[-1, :] = True
        out[:, 0] = out[:, -1] = True
    return (np.sqrt(np.minimum(_brute_squared(out), 1e12)) * mask).astype(np.float32)


@pytest.mark.parametrize("seed", range(6))
def test_squared_distances_match_brute_force(seed):
    rng = np.random.default_rng(seed)
    for _ in range(40):
        h, w = (int(v) for v in rng.integers(1, 30, 2))
        seeds = rng.random((h, w)) < rng.choice([0.01, 0.05, 0.3, 0.8])
        np.testing.assert_array_equal(squared_distance_to(seeds), _brute_squared(seeds))


@pytest.mark.parametrize("border_is_outside", [True, False])
def test_depth_inside_matches_brute_force(border_is_outside):
    rng = np.random.default_rng(20261015)
    for _ in range(60):
        h, w = (int(v) for v in rng.integers(1, 36, 2))
        mask = rng.random((h, w)) < rng.uniform(0.4, 0.99)
        np.testing.assert_allclose(depth_inside(mask, border_is_outside),
                                   _brute_depth(mask, border_is_outside), rtol=0, atol=1e-4)


def test_the_cells_a_jump_flood_misses():
    """Scattered seeds, many nearly equally far from a cell: on this layout
    the old jump flood gave 4 cells a farther seed's distance."""
    rng = np.random.default_rng(8)
    seeds = np.zeros((96, 160), bool)
    seeds[rng.integers(0, 96, 70), rng.integers(0, 160, 70)] = True
    np.testing.assert_array_equal(squared_distance_to(seeds), _brute_squared(seeds))


def test_edges_and_empty_inputs():
    assert np.isinf(squared_distance_to(np.zeros((3, 4), bool))).all()
    assert (squared_distance_to(np.ones((3, 4), bool)) == 0).all()
    # Nothing outside and no frame: every cell is "very far", as before.
    assert (depth_inside(np.ones((5, 5), bool), border_is_outside=False) == 1e6).all()
    assert not depth_inside(np.zeros((5, 5), bool)).any()
    one_row = np.array([[False, True, True, True, False]])
    np.testing.assert_array_equal(depth_inside(one_row, border_is_outside=False), [[0, 1, 2, 1, 0]])


def test_a_label_still_goes_to_the_widest_part_of_a_crescent():
    yy, xx = np.mgrid[0:60, 0:80]
    crescent = ((yy - 30) ** 2 + (xx - 40) ** 2 < 26 ** 2) & ((yy - 30) ** 2 + (xx - 55) ** 2 > 20 ** 2)
    (y, x, depth), = interior_points(crescent, n=1)
    assert crescent[y, x] and x < 30 and depth == pytest.approx(depth_inside(crescent).max())
