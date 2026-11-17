"""The flat world's grid (world/planar_grid.py, docs/design/flat-worlds.md)."""

import math

import numpy as np
import pytest

from world.config import PlanetConfig
from world.planar_grid import (PlanarGrid, clean_edge, outline_mask, planar_grid_for,
                               sheet_cells)
from world.sphere import Grid, Noise3D


def _grid(edge="sea", w=40, h=30, cell=10.0, inside=None):
    return PlanarGrid(w, h, cell, edge=edge, inside=inside)


def test_cells_are_square_and_the_areas_add_up():
    g = _grid(w=40, h=30, cell=25.0)
    assert g.width_km == 1000.0 and g.height_km == 750.0
    assert np.all(g.cell_area_km2 == 625.0)
    assert g.total_area_km2 == pytest.approx(1000.0 * 750.0)
    assert g.world_area_km2 == g.total_area_km2
    # The globe grid's readers take pi * radius / h as the cell size.
    assert math.pi * g.radius_km / g.h == pytest.approx(g.cell_km)
    assert np.all(g.dlon_km == g.dlat_km)


def test_cell_centres_run_east_and_north_from_the_middle():
    g = _grid(w=4, h=2, cell=10.0)
    assert list(g.x_km) == [-15.0, -5.0, 5.0, 15.0]
    assert list(g.y_km) == [5.0, -5.0]
    assert g.cell_at(-19.0, 9.0) == (0, 0)
    assert g.cell_at(19.0, -9.0) == (1, 3)


def test_an_ellipse_outline_keeps_the_area_of_an_ellipse():
    w, h = 200, 100
    inside = outline_mask("ellipse", w, h)
    g = _grid(w=w, h=h, cell=1.0, inside=inside)
    assert g.world_area_km2 == pytest.approx(math.pi * 100 * 50, rel=0.01)
    assert inside[50, 100] and not inside[0, 0]


def test_neighbours_come_in_the_globe_grids_order():
    g = _grid(edge="wrap", w=5, h=5)
    a = np.arange(25).reshape(5, 5)
    nb = g.neighbors8(a)
    # Cell (2, 2) = 12: N 7, NE 8, E 13, SE 18, S 17, SW 16, W 11, NW 6.
    assert list(nb[:, 2, 2]) == [7, 8, 13, 18, 17, 16, 11, 6]


def test_a_torus_joins_its_edges_and_a_walled_sheet_repeats_them():
    a = np.arange(12).reshape(3, 4)
    wrap = _grid(edge="wrap", w=4, h=3)
    walled = _grid(edge="walled", w=4, h=3)
    sea = _grid(edge="sea", w=4, h=3)
    # The western neighbour of column 0.
    assert list(wrap.roll_x(a, 1)[:, 0]) == [3, 7, 11]
    assert list(walled.roll_x(a, 1)[:, 0]) == [0, 4, 8]
    assert list(sea.roll_x(a, 1)[:, 0]) == [0, 4, 8]
    # The northern neighbour of row 0.
    assert list(wrap.roll_y(a, 1)[0]) == [8, 9, 10, 11]
    assert list(walled.roll_y(a, 1)[0]) == [0, 1, 2, 3]
    out = np.empty_like(a)
    assert np.array_equal(wrap.roll_x_into(a, -1, out), wrap.roll_x(a, -1))


def test_smoothing_keeps_the_mean_and_a_constant():
    rng = np.random.default_rng(1)
    field = rng.normal(size=(30, 40))
    wrap = _grid(edge="wrap")
    smoothed = wrap.smooth(field, passes=4)
    assert smoothed.mean() == pytest.approx(field.mean(), abs=1e-12)
    assert smoothed.std() < field.std()
    walled = _grid(edge="walled")
    assert np.allclose(walled.smooth(np.full((30, 40), 3.0), passes=3), 3.0)
    assert np.allclose(walled.smooth_km(np.full((30, 40), 3.0), 80.0), 3.0)


def test_gradient_and_divergence_are_cartesian():
    g = _grid(edge="walled", w=40, h=30, cell=10.0)
    field = 2.0 * g.x2d_km - 3.0 * g.y2d_km
    de, dn = g.gradient(field)
    assert np.allclose(de[:, 1:-1], 2.0) and np.allclose(dn[1:-1], -3.0)
    div = g.divergence(g.x2d_km, g.y2d_km)
    assert np.allclose(div[1:-1, 1:-1], 2.0)


def test_distance_takes_the_nearest_way_round_a_torus():
    wrap = _grid(edge="wrap", w=100, h=50, cell=10.0)
    sea = _grid(edge="sea", w=100, h=50, cell=10.0)
    assert wrap.distance_km(-490.0, 0.0, 490.0, 0.0) == pytest.approx(20.0)
    assert sea.distance_km(-490.0, 0.0, 490.0, 0.0) == pytest.approx(980.0)
    east, north = wrap.offsets_km(0.0, 0.0)
    assert np.abs(east).max() <= 500.0 and np.abs(north).max() <= 250.0
    a = wrap.points(np.array([-490.0]), np.array([0.0]))
    b = wrap.points(np.array([490.0]), np.array([0.0]))
    assert wrap.great_circle_km(a, b)[0] == pytest.approx(20.0)


@pytest.mark.parametrize("edge", ["sea", "wrap"])
def test_the_distance_transform_finds_the_nearest_seed(edge):
    g = _grid(edge=edge, w=60, h=40, cell=5.0)
    rng = np.random.default_rng(3)
    mask = np.zeros((40, 60), dtype=bool)
    mask[rng.integers(0, 40, 12), rng.integers(0, 60, 12)] = True
    dist, seed = g.distance_to(mask)
    rows, cols = np.nonzero(mask)
    sx, sy = g.x_km[cols], g.y_km[rows]
    every = g.distance_km(g.x2d_km[..., None], g.y2d_km[..., None], sx, sy)
    exact = every.min(axis=-1)
    assert np.all(dist[mask] == 0.0)
    # The jump flood's seed is the nearest, or within a fraction of a cell.
    assert np.max(dist - exact) <= 0.5 * g.cell_km
    assert np.all(mask.reshape(-1)[seed.reshape(-1)])


def test_noise_tiles_on_a_torus():
    g = _grid(edge="wrap", w=80, h=60, cell=50.0)
    field = g.fbm(Noise3D(7), 4, 2.0)
    # East meets west and north meets south: the step across the seam is a
    # step between neighbours, not a jump.
    seam = np.abs(field[:, 0] - field[:, -1]).mean()
    inner = np.abs(np.diff(field, axis=1)).mean()
    assert seam < 2.5 * inner
    seam_y = np.abs(field[0] - field[-1]).mean()
    assert seam_y < 2.5 * np.abs(np.diff(field, axis=0)).mean()
    assert field.std() > 0.05


def test_a_torus_only_joins_a_rectangle():
    assert clean_edge("wrap", "rectangle") == "wrap"
    assert clean_edge("wrap", "ellipse") == "sea"
    assert clean_edge("nonsense") == "sea"


def test_the_config_grid_keeps_the_cell_budget_and_the_sheet():
    cfg = PlanetConfig(width=360, height=180, world_shape="flat",
                       flat_width_km=6000.0, flat_height_km=4000.0)
    g = planar_grid_for(cfg)
    assert abs(g.w * g.h - 360 * 180) < 0.02 * 360 * 180
    assert g.width_km == pytest.approx(6000.0)
    assert g.height_km == pytest.approx(4000.0, rel=0.01)
    assert sheet_cells(1000.0, 1000.0, 10000) == (100, 100)


def test_the_planar_grid_answers_what_the_globe_grid_answers():
    """Every public member of the globe grid a stage reads is answered."""
    plane = _grid()
    globe = Grid(8, 4, 1000.0)
    for name in ("w", "h", "radius_km", "lat", "lon", "lat_deg", "lon_deg", "lat2d",
                 "lon2d", "lat2d_deg", "lon2d_deg", "xyz", "dlat_km", "dlon_km",
                 "cell_area_km2", "total_area_km2", "roll_x", "roll_y", "roll_x_into",
                 "roll_y_into", "neighbors8", "gradient", "divergence", "smooth",
                 "smooth_km", "great_circle_km", "gpu_backend"):
        assert hasattr(globe, name)
        assert hasattr(plane, name), name
    assert plane.xyz.shape == (plane.h, plane.w, 3)
