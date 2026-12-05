"""A doughnut planet's sheet (world/planar_grid.py ``TorusGrid``): its cells'
true areas sum to the torus's, it wraps both ways, and its distances are
measured on the doughnut, across either seam (docs/design/torus-worlds.md)."""

import math

import numpy as np
import pytest

from world.planar_grid import TorusGrid, planar_grid_for, sheet_grid, sheet_of


R, r = 6000.0, 2000.0


@pytest.fixture(scope="module")
def grid():
    return TorusGrid(180, 60, R, r)


def test_cells_sum_to_the_torus_area_with_the_area_element(grid):
    assert grid.total_area_km2 == pytest.approx(4 * math.pi ** 2 * R * r, rel=1e-12)
    # dA = (R + r cos v) r du dv: each row's cells are as wide as its circle.
    expected = (R + r * np.cos(grid.v)) * (2 * math.pi / grid.w) * r * (2 * math.pi / grid.h)
    assert np.allclose(grid.cell_area_km2[:, 0], expected, rtol=1e-12)
    outer, inner = grid.h // 2, 0
    assert grid.cell_area_km2[outer, 0] / grid.cell_area_km2[inner, 0] == pytest.approx(
        (R + r * math.cos(grid.v[outer])) / (R + r * math.cos(grid.v[inner])), rel=1e-12)


def test_rows_run_from_the_inner_equator_through_the_pole_to_the_outer(grid):
    v = np.degrees(grid.v)
    assert v[grid.h // 2 - 1] < 0 < v[grid.h // 2] or abs(v[grid.h // 2]) < 360 / grid.h
    assert abs(abs(v[0]) - 180) < 360 / grid.h and abs(abs(v[-1]) - 180) < 360 / grid.h
    assert grid.row_scale.max() == pytest.approx((R + r) / R, rel=1e-3)
    assert grid.row_scale.min() == pytest.approx((R - r) / R, rel=1e-3)


def test_the_sheet_wraps_both_ways(grid):
    assert grid.edge == "torus" and grid.wraps and grid.wraps_y
    assert grid.width_km == pytest.approx(2 * math.pi * R)
    # Chart km: square cells of 2 pi R / w; the ground's own height is 2 pi r.
    assert grid.height_km == pytest.approx(grid.h * grid.cell_km)
    assert grid.dy_km * grid.h == pytest.approx(2 * math.pi * r)


def test_one_step_across_each_seam_is_one_cell_on_the_ground(grid):
    x, y = grid.x_km, grid.y_km
    outer = grid.h // 2
    across_u = grid.distance_km(x[0], y[outer], x[-1], y[outer])
    assert across_u == pytest.approx(grid.dlon_km[outer, 0], rel=1e-9)
    across_v = grid.distance_km(x[10], y[0], x[10], y[-1])
    assert across_v == pytest.approx(grid.dy_km, rel=1e-9)
    corner = grid.distance_km(x[0], y[0], x[-1], y[-1])
    assert corner == pytest.approx(math.hypot(grid.dy_km, grid.dlon_km[0, 0]), rel=0.02)


def test_east_west_steps_are_shorter_round_the_inner_equator(grid):
    x, y = grid.x_km, grid.y_km
    step = 10
    outer = grid.distance_km(x[0], y[grid.h // 2], x[step], y[grid.h // 2])
    inner = grid.distance_km(x[0], y[0], x[step], y[0])
    assert outer / inner == pytest.approx(grid.row_scale[grid.h // 2] / grid.row_scale[0], rel=1e-9)


def _path_km(grid, xa, ya, dx, dy, steps=4000):
    """The ground length of a straight chart path by quadrature."""
    t = (np.arange(steps) + 0.5) / steps
    v = 2 * math.pi * (ya + t * dy) / grid.height_km
    east = dx / steps * (R + r * np.cos(v)) / R
    north = np.full(steps, dy / steps * grid.dy_km / grid.cell_km)
    return float(np.hypot(east, north).sum())


@pytest.mark.parametrize("cells", [(3, 2), (20, 0), (0, 9), (25, 12), (-30, -14)])
def test_distances_agree_with_the_chart_path_on_the_ground(grid, cells):
    dc, dr = cells
    xa, ya = grid.x_km[40], grid.y_km[7]
    dx, dy = dc * grid.cell_km, dr * grid.cell_km
    measured = float(grid.distance_km(xa, ya, xa + dx, ya + dy))
    assert measured == pytest.approx(_path_km(grid, xa, ya, dx, dy), rel=0.02)


def test_distance_to_takes_the_short_way_across_both_seams(grid):
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    mask[0, 0] = True
    km, nearest = grid.distance_to(mask)
    assert km[0, 0] == 0.0 and (nearest == 0).all()
    # The far corner is one diagonal step away, across both seams.
    assert km[-1, -1] == pytest.approx(float(grid.distance_km(grid.x_km[0], grid.y_km[0],
                                                              grid.x_km[-1], grid.y_km[-1])), rel=1e-6)
    rows, cols = np.indices(km.shape)
    exact = grid.distance_km(grid.x_km[0], grid.y_km[0], grid.x_km[cols], grid.y_km[rows])
    assert np.allclose(km, exact, rtol=1e-6)


def test_the_gradient_measures_on_the_ground(grid):
    u = 2 * math.pi * grid.x2d_km / grid.width_km
    v = grid.v2d
    east, north = grid.gradient(np.sin(u) + np.cos(v))
    # d/ds_east = (1 / (R + r cos v)) d/du ; d/ds_north = (1 / r) d/dv.
    want_east = np.cos(u) / (R + r * np.cos(v))
    want_north = -np.sin(v) / r
    assert np.allclose(east, want_east, atol=2e-3 * np.abs(want_east).max())
    assert np.allclose(north, want_north, atol=2e-3 * np.abs(want_north).max())


def test_noise_is_seamless_because_it_is_sampled_on_the_doughnut(grid):
    xyz = grid.xyz
    # Opposite edges sit one cell apart in space, both ways round.
    gap_u = np.linalg.norm(xyz[:, 0] - xyz[:, -1], axis=-1) * grid.noise_scale_km
    gap_v = np.linalg.norm(xyz[0] - xyz[-1], axis=-1) * grid.noise_scale_km
    assert np.allclose(gap_u, grid.dlon_km[:, 0], rtol=1e-3)
    assert np.allclose(gap_v, grid.dy_km, rtol=1e-3)


def test_a_doughnut_config_and_its_sheet_give_the_same_grid():
    from world import torus_world
    from world.config import PlanetConfig
    raw = torus_world.settings({"torus_major_km": 5000.0, "torus_aspect": 2.5})
    cfg = PlanetConfig(**{k: v for k, v in raw.items() if k in PlanetConfig.__dataclass_fields__})
    grid = planar_grid_for(cfg)
    assert isinstance(grid, TorusGrid) and grid.torus == pytest.approx((5000.0, 2000.0))
    sheet = sheet_of(grid)
    again = sheet_grid(sheet, grid.h, grid.w)
    assert isinstance(again, TorusGrid) and np.allclose(again.cell_area_km2, grid.cell_area_km2)


def test_a_landmass_across_the_inner_equator_is_one(grid):
    """analysis.label_components joins the tube's seam (top and bottom rows)
    as it joins the hole's; a ring's sheet (wraps_y False) never does."""
    from world.analysis import label_components
    land = np.zeros((grid.h, grid.w), dtype=bool)
    land[:4, 40:50] = True
    land[-4:, 44:56] = True
    land[:3, 178:] = land[:3, :3] = True
    labels, comps = label_components(grid, land)
    assert len(comps) == 2
    assert labels[0, 45] == labels[-1, 45] and labels[0, 179] == labels[0, 0]
    assert sorted(len(c["cells"]) for c in comps) == sorted([5 * 3, 40 + 48])


# -- the level, egg-shaped tube (world/torus_shape.py) ----------------------

@pytest.fixture(scope="module")
def egg():
    from world.torus_world import tube_shape
    # An odd row count: no cell lies exactly half way round the tube.
    return TorusGrid(180, 67, R, r, tube=tube_shape(R, r, 5.5))


def test_an_egg_tubes_cells_sum_to_its_surface(egg):
    tube = egg.tube
    assert not tube.circle
    # The true surface, oint 2 pi (R + r x) ds, by quadrature on the curve.
    theta = np.linspace(-math.pi, math.pi, 200001)
    from world.torus_shape import _polar
    s, ds = _polar(tube.coefficients, theta)
    reach = R + r * s * np.cos(theta)
    length = r * np.hypot(s, ds)
    true = float(np.trapezoid(2 * math.pi * reach * length, theta))
    assert egg.total_area_km2 == pytest.approx(true, rel=1e-6)
    # dA = (R + r x(v)) du ds: each row's cells as wide as its circle.
    expected = (R + r * tube.x(egg.v)) * (2 * math.pi / egg.w) * egg.dy_km
    assert np.allclose(egg.cell_area_km2[:, 0], expected, rtol=1e-12)
    assert egg.dy_km * egg.h == pytest.approx(tube.perimeter * r, rel=1e-12)
    assert egg.row_radius_km.max() == pytest.approx(R + r * tube.measures["outer"], rel=2e-3)
    assert egg.row_radius_km.min() == pytest.approx(R - r * tube.measures["inner"], rel=2e-3)


def test_an_egg_tube_still_wraps_exactly_both_ways(egg):
    x, y = egg.x_km, egg.y_km
    outer = egg.h // 2
    assert egg.distance_km(x[0], y[outer], x[-1], y[outer]) == pytest.approx(egg.dlon_km[outer, 0], rel=1e-9)
    assert egg.distance_km(x[10], y[0], x[10], y[-1]) == pytest.approx(egg.dy_km, rel=1e-9)
    mask = np.zeros((egg.h, egg.w), dtype=bool)
    mask[0, 0] = True
    km, _nearest = egg.distance_to(mask)
    rows, cols = np.indices(km.shape)
    exact = egg.distance_km(egg.x_km[0], egg.y_km[0], egg.x_km[cols], egg.y_km[rows])
    assert np.allclose(km, exact, rtol=1e-6)
    xyz = egg.xyz
    gap_u = np.linalg.norm(xyz[:, 0] - xyz[:, -1], axis=-1) * egg.noise_scale_km
    gap_v = np.linalg.norm(xyz[0] - xyz[-1], axis=-1) * egg.noise_scale_km
    assert np.allclose(gap_u, egg.dlon_km[:, 0], rtol=1e-3)
    assert np.allclose(gap_v, egg.dy_km, rtol=2e-3)


def _egg_path_km(grid, xa, ya, dx, dy, steps=4000):
    t = (np.arange(steps) + 0.5) / steps
    v = 2 * math.pi * (ya + t * dy) / grid.height_km
    east = dx / steps * (R + r * grid.tube.x(v)) / R
    north = np.full(steps, dy / steps * grid.dy_km / grid.cell_km)
    return float(np.hypot(east, north).sum())


@pytest.mark.parametrize("cells", [(3, 2), (20, 0), (0, 9), (25, 12), (-30, -14)])
def test_an_egg_tubes_distances_follow_its_metric(egg, cells):
    dc, dr = cells
    xa, ya = egg.x_km[40], egg.y_km[7]
    dx, dy = dc * egg.cell_km, dr * egg.cell_km
    measured = float(egg.distance_km(xa, ya, xa + dx, ya + dy))
    assert measured == pytest.approx(_egg_path_km(egg, xa, ya, dx, dy), rel=0.02)
    # The frame-degree reader measures the same.
    sheet = sheet_of(egg)
    lat, lon = egg.frame_degrees(np.array([xa, xa + dx]), np.array([ya, ya + dy]))
    assert sheet.km(lat[0], lon[0], lat[1], lon[1]) == pytest.approx(measured, rel=1e-6)


def test_an_egg_tubes_gradient_reads_the_ground(egg):
    v = egg.v2d
    _east, north = egg.gradient(np.cos(v))
    # d/ds_north = (2 pi / (L r)) d/dv.
    want = -np.sin(v) * 2 * math.pi / (egg.tube.perimeter * r)
    assert np.allclose(north, want, atol=2e-3 * np.abs(want).max())


def test_a_doughnut_config_carries_its_tube_to_every_reader():
    from world import torus_world
    from world.config import PlanetConfig
    from world.planar_grid import saved_planar_grid
    raw = torus_world.settings({"torus_major_km": 5000.0, "torus_aspect": 2.5})
    cfg = PlanetConfig(**{k: v for k, v in raw.items() if k in PlanetConfig.__dataclass_fields__})
    grid = planar_grid_for(cfg)
    assert grid.tube == torus_world.tube_of(cfg) and not grid.tube.circle
    assert grid.height_km == pytest.approx(raw["flat_height_km"], rel=0.02)
    again = saved_planar_grid(raw, grid.w, grid.h)
    assert again.tube == grid.tube and np.allclose(again.cell_area_km2, grid.cell_area_km2)
    sheet = sheet_of(raw)
    assert sheet.tube == grid.tube
    assert sheet.cell_km2(grid.h, grid.w) * grid.h * grid.w == pytest.approx(grid.total_area_km2, rel=1e-6)
    round_cfg = PlanetConfig(**{**{k: v for k, v in raw.items() if k in PlanetConfig.__dataclass_fields__},
                                "torus_tube_scale": 0.0})
    assert planar_grid_for(round_cfg).tube.circle
