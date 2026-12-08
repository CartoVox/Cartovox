"""Coast lasso is a filled stroke evaluated on each map's own ground."""
import numpy as np
import pytest

from world.continent_sculpt import stroke_ground, stroke_params
from world.override import apply_elevation_nudges
from world.sculpt_stroke import validate_stroke
from world.sphere import Grid
from world.terrain_protection import polygon_mask, protection_polygon


LOOP = [{"lat": 7, "lon": -5}, {"lat": 7, "lon": 5},
        {"lat": -7, "lon": 5}, {"lat": -7, "lon": -5}]


def lasso(**settings):
    return {"mode": "stroke", "tool": "coast_lasso", "fill": "polygon", "path": LOOP,
            "roughness_km": 0, "bays_km": 0, "islands_km": 0, "shelf_depth_m": 0,
            "detail_seed": 11, **settings}


@pytest.fixture(scope="module")
def coast():
    grid = Grid(1440, 720, 6371.0)
    base = np.broadcast_to(np.radians(grid.lon_deg) * 4500, (grid.h, grid.w)).copy()
    return grid, base, polygon_mask(grid, protection_polygon({"polygon": LOOP}))


def test_redraw_keeps_the_rest_of_the_grid_bit_for_bit(coast):
    grid, base, inside = coast
    out = apply_elevation_nudges(grid, base, [
        lasso(roughness_km=95, bays_km=180, islands_km=85, shelf_depth_m=150)])
    assert out[~inside].tobytes() == base[~inside].tobytes()
    assert np.any((out[inside] > 0) != (base[inside] > 0))


def test_roughness_crosses_sea_level_in_both_directions(coast):
    grid, base, inside = coast
    out = apply_elevation_nudges(grid, base, [lasso(roughness_km=90)])
    assert np.any(inside & (base > 0) & (out <= 0))
    assert np.any(inside & (base < 0) & (out > 0))


def test_bays_cut_inlets_and_islands_rise_offshore(coast):
    grid, base, inside = coast
    bays = apply_elevation_nudges(grid, base, [lasso(bays_km=155)])
    assert np.all(bays <= base)
    assert np.any(inside & (base > 50) & (bays < 0))
    islands = apply_elevation_nudges(grid, base, [lasso(islands_km=65)])
    assert np.any(inside & (base < -80) & (islands > 0))
    assert np.array_equal(islands[base >= -25], base[base >= -25])


def test_shelf_depth_targets_shallow_sea_without_shifting_the_coast(coast):
    grid, base, inside = coast
    shelf = apply_elevation_nudges(grid, base, [lasso(shelf_depth_m=220)])
    shallow = inside & (base < -60) & (base > -300)
    assert np.allclose(shelf[shallow], -220)
    assert np.array_equal(shelf > 0, base > 0)
    assert np.array_equal(shelf[~inside], base[~inside])


def test_fine_grid_uses_the_same_kernel_and_keeps_the_loop_boundary(coast):
    grid, base, inside = coast
    record = lasso(roughness_km=90, bays_km=150, islands_km=65, shelf_depth_m=160)
    params = stroke_params(record, grid.radius_km)
    rows = slice(320, 400)
    cols = slice(690, 750)
    lon, lat = np.meshgrid(grid.lon_deg[cols], grid.lat_deg[rows])
    local = stroke_ground(params, base[rows, cols], lat, lon, 0.5)
    world = apply_elevation_nudges(grid, base, [record])
    np.testing.assert_allclose(local, world[rows, cols], rtol=0, atol=1e-9)
    assert local[~inside[rows, cols]].tobytes() == base[rows, cols][~inside[rows, cols]].tobytes()


def test_lasso_across_the_date_line_stays_on_that_side_of_the_world():
    grid = Grid(720, 360, 6371.0)
    path = [{"lat": lat, "lon": lon} for lat, lon in [(5, 177), (5, -177), (-5, -177), (-5, 177)]]
    base = np.full((grid.h, grid.w), -100.0)
    out = apply_elevation_nudges(grid, base, [lasso(path=path, shelf_depth_m=250)])
    assert np.any(out[:, 0] == -250) and np.any(out[:, -1] == -250)
    assert np.array_equal(out[:, 6:-6], base[:, 6:-6])


def test_lasso_requires_a_loop_and_finite_controls():
    with pytest.raises(ValueError, match="needs a closed loop"):
        validate_stroke(lasso(fill="line"))
    with pytest.raises(ValueError, match="non-finite shelf depth"):
        validate_stroke(lasso(shelf_depth_m=float("nan")))
