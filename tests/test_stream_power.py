"""The river term of an erosion pass cuts valleys, and cannot run away.

``E = K A^0.45 S`` is solved implicitly down the steepest descent
(world/hydrology.stream_power_surface). At 0.026 it cut a fifth of a metre at
most; these pin that it now cuts metres, that it agrees with the explicit law
where the step is small, and that however large ``K`` is it opens no hollow.
"""

import dataclasses

import numpy as np

from world.config import CONFIG
from world.hydrology import (MAX_INCISION_PER_PASS_M, STREAM_POWER_K, STREAM_POWER_M,
                             erosion_increment, stream_power_surface)
from world.sphere import Grid
from world.terrain_metrics import maximum_descent


def _ground(seed=4, width=48, height=24):
    grid = Grid(width, height, 6100.0)
    rng = np.random.default_rng(seed)
    rows, cols = np.indices((height, width))
    land = (rows > 3) & (rows < height - 4) & (cols > 4) & (cols < width - 5)
    dome = 2500.0 * np.exp(-((rows - height / 2) ** 2 / 40.0 + (cols - width / 2) ** 2 / 160.0))
    z = np.where(land, 50.0 + dome + rng.normal(0.0, 60.0, land.shape), -2000.0)
    return grid, z, land


def _steepest(grid, z):
    """Each cell's steepest lower neighbour, by the stencil maximum_descent uses."""
    cells = np.arange(z.size).reshape(z.shape)
    index = grid.neighbors8(cells).reshape(8, -1)
    flat = z.ravel()
    best = np.zeros(flat.size)
    receiver = np.arange(flat.size)
    for k, (dx, dy) in enumerate(zip((0, 1, 1, 1, 0, -1, -1, -1), (-1, -1, 0, 1, 1, 1, 0, -1))):
        step = np.broadcast_to(np.hypot(dx * grid.dlon_km, dy * grid.dlat_km) * 1000., z.shape)
        slope = (flat - flat[index[k]]) / step.ravel()
        receiver = np.where(slope > best, index[k], receiver)
        best = np.maximum(best, slope)
    return receiver


def test_an_upland_river_cuts_metres_not_millimetres():
    grid, z, land = _ground()
    from world.erosion_flow import contributing_area
    area = contributing_area(grid, z, land)
    slope = maximum_descent(grid, z)
    step = erosion_increment(grid, z, land, area, slope, CONFIG)
    river = land & (area > 9000.0) & (slope > 0.003)
    assert river.any()
    assert np.median(step["incision"][river]) > 2.0
    assert step["incision"].max() <= MAX_INCISION_PER_PASS_M


def test_where_the_step_is_small_it_is_the_explicit_law():
    grid, z, land = _ground()
    area = np.full(z.shape, 50.0)
    slope = maximum_descent(grid, z)
    K = 0.5
    cut = z - stream_power_surface(grid, z, land, area, slope, K)
    explicit = np.where(land, K * area ** STREAM_POWER_M * slope, 0.0)
    # Land draining to the sea is cut toward the datum, not the sea floor the
    # slope is measured to; inland, F = K A^m / L is about 1e-5 here, so the
    # two agree to that order.
    inland = land.ravel()[_steepest(grid, z)].reshape(z.shape)
    moving = land & inland & (explicit > 1e-3)
    np.testing.assert_allclose(cut[moving], explicit[moving], rtol=1e-3)


def test_no_cut_opens_a_hollow_however_large_k_is():
    grid, z, land = _ground(seed=9)
    area = np.full(z.shape, 1.0e6)
    slope = maximum_descent(grid, z)
    receiver = _steepest(grid, z).reshape(z.shape)
    for K in (STREAM_POWER_K, 1.0e4, 1.0e8):
        out = stream_power_surface(grid, z, land, area, slope, K)
        assert (out <= z).all(), "the river term never raises the ground"
        flat_out = out.ravel()
        cut = land & (slope > 0) & (receiver != np.arange(z.size).reshape(z.shape))
        below = flat_out[receiver[cut]]
        # Land draining to the sea is cut toward the datum, not the sea floor.
        below = np.where(land.ravel()[receiver[cut]], below, 0.0)
        assert (out[cut] >= below).all(), "no cell is cut below the cell it drains to"
        assert (z - out).max() <= MAX_INCISION_PER_PASS_M + 1e-9


def test_without_a_descent_or_a_coefficient_nothing_is_cut():
    grid, z, land = _ground()
    area = np.full(z.shape, 1.0e5)
    flat = erosion_increment(grid, z, land, area, np.zeros(z.shape), CONFIG)
    assert not flat["incision"].any()
    quiet = erosion_increment(grid, z, land, area, maximum_descent(grid, z),
                              dataclasses.replace(CONFIG, fluvial_erosion_scale=0.0))
    assert not quiet["incision"].any()
