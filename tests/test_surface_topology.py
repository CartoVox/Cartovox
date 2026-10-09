"""Odd and even polar graphs must be reciprocal and longitude-equivariant."""
import numpy as np
import pytest

from world.sphere import Grid
from world.surface_topology import neighbours, step_lengths_m
from world.depression_hierarchy import build_hierarchy, native_drainage
from world.depression_storage import fill_surface_water


@pytest.mark.parametrize('width,height', [(1, 1), (3, 3), (12, 6), (13, 7), (65, 33)])
def test_graph_is_exact_reciprocal_completion_of_the_grid_stencil(width, height):
    grid = Grid(width, height, 100.)
    indices = np.arange(width * height).reshape(height, width)
    original = grid.neighbors8(indices).reshape(8, -1)
    graph = neighbours(grid)
    # Independent set construction, not the implementation's polar formula.
    expected = [set(original[:, cell]) | {cell} for cell in range(indices.size)]
    for cell in range(indices.size):
        for other in original[:, cell]:
            expected[other].add(cell)
    for cell in range(indices.size):
        assert set(graph[:, cell]) | {cell} == expected[cell]
    if width % 2 == 0:
        np.testing.assert_array_equal(graph, original)


@pytest.mark.parametrize('shift', [1, 4, 8])
def test_polar_edges_and_lengths_rotate_with_longitude(shift):
    grid = Grid(13, 7, 100.); graph = neighbours(grid)
    lengths = step_lengths_m(grid, graph)
    for cell in range(13):
        for index, other in enumerate(graph[:, cell]):
            reverse = np.flatnonzero(graph[:, other] == cell)
            if other // 13 == 0 and other != cell:
                assert len(reverse)
                assert lengths[index, cell] == pytest.approx(lengths[reverse[0], other], rel=1e-12)
        moved = (cell+shift) % 13
        assert {int(other)//13*13 + (int(other)%13+shift)%13 for other in graph[:, cell]} == set(graph[:, moved])


@pytest.mark.parametrize('seed', range(100))
def test_prior_odd_grid_failures_have_valid_edges_sinks_and_water_budgets(seed):
    grid = Grid(13, 7, 100.); rng = np.random.default_rng(seed)
    z = rng.integers(0, 8, (7, 13)).astype(float)
    land = rng.random(z.shape) > .12; z[~land] = -1.
    graph = neighbours(grid); flow = native_drainage(grid, z, land)
    receiver = flow.receiver.ravel()
    for cell in np.flatnonzero(receiver >= 0):
        assert receiver[cell] in graph[:, cell]
        assert z.ravel()[receiver[cell]] <= z.ravel()[cell]
    h = build_hierarchy(grid, z, land)
    sinks = np.flatnonzero(land.ravel() & (receiver < 0))
    assert set(sinks) == {n.pit for n in h.nodes if not n.children}
    result = fill_surface_water(grid, z, land, np.where(land, 1., 0.))
    assert result.retained_m3+result.ocean_m3 == pytest.approx(float(land.sum()), rel=1e-12)
    actual = (result.depth_m * grid.cell_area_km2 * 1e6).sum()
    # One m3 can be far below the vertical rounding at this large cell area.
    assert actual == pytest.approx(result.retained_m3, rel=1e-5, abs=1e-5)
