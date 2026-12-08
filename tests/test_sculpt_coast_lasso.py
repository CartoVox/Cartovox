"""Coast lasso is a filled stroke evaluated on each map's own ground."""
import numpy as np
import pytest

from world.continent_sculpt import stroke_ground, stroke_params
from world.coast_lasso import changed_loops
from world.override import apply_elevation_nudges, get_world_overrides, save_world_overrides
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


def test_staged_lasso_replays_after_save_and_can_be_removed(tmp_path, coast):
    grid, base, _inside = coast
    record = lasso(id="edit_test_lasso", roughness_km=80, bays_km=155,
                   islands_km=65, shelf_depth_m=245)
    pending = {"elevation_nudges": [record]}
    preview = apply_elevation_nudges(grid, base, pending["elevation_nudges"])
    save_world_overrides(str(tmp_path), pending)
    saved = get_world_overrides(str(tmp_path))
    assert all(saved["elevation_nudges"][0][key] == value for key, value in record.items())
    assert apply_elevation_nudges(grid, base, saved["elevation_nudges"]).tobytes() == preview.tobytes()
    undone = {"elevation_nudges": []}
    save_world_overrides(str(tmp_path), undone)
    assert apply_elevation_nudges(grid, base, get_world_overrides(str(tmp_path))[
        "elevation_nudges"]).tobytes() == base.tobytes()


def test_preview_engine_uses_the_same_coast_and_shelf():
    from tests.test_sculpt_engine_parity import _browser

    grid = Grid(360, 180, 6371.0)
    base = np.broadcast_to(np.radians(grid.lon_deg) * 4500, (grid.h, grid.w)).copy()
    record = lasso(roughness_km=150, bays_km=265, islands_km=200, shelf_depth_m=220)
    expected = apply_elevation_nudges(grid, base, [record])
    actual = _browser(grid, base, [record])
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-9)


def test_scope_only_includes_loops_actually_edited(coast):
    grid, _base, inside = coast
    fixed = lasso(id="edit_saved", path=[{**p, "lon": p["lon"] + 20.0} for p in LOOP])
    edit = lasso(id="edit_append", bays_km=100)
    before = {"elevation_nudges": [fixed]}
    after = {"elevation_nudges": [fixed, edit]}
    assert np.array_equal(changed_loops(grid, before, after), inside)
    assert np.array_equal(changed_loops(grid, after, before), inside)
    assert changed_loops(grid, before, before) is None


def test_no_coast_lasso_keeps_unrelated_terrain_bytes(coast):
    grid, base, _inside = coast
    ordinary = {"id": "edit_old", "mode": "delta", "lat": 0.0, "lon": 0.0,
                "radius_km": 120, "delta_m": 100, "strength": 1.0}
    before = apply_elevation_nudges(grid, base, [ordinary])
    for ops in [[], [lasso(id="edit_disabled", enabled=False)]]:
        assert apply_elevation_nudges(grid, base, [ordinary, *ops]).tobytes() == before.tobytes()


def test_whole_rebuild_keeps_saved_ground_outside_the_loop(tmp_path, monkeypatch):
    import dataclasses

    from generate import build_world
    from world.config import CONFIG
    from world.override import resimulate_with_overrides

    world = tmp_path / "coast"
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "app"))
    cfg = dataclasses.replace(CONFIG, seed=7, width=192, height=96, out_dir=str(world),
                              moisture_iterations=25, current_iterations=40, erosion_passes=1,
                              n_cradles=3, n_secondary=5, n_towns=25)
    build_world(cfg, atlas_enabled=False)
    archive = world / "world_data.npz"
    with np.load(archive) as data:
        base = data["elevation"].copy()
        land = data["land"].copy()
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    coast = (base > 0.0) & (base < 180.0) & (np.roll(base, 1, axis=1) < 0.0)
    row, col = np.argwhere(coast & (abs(grid.lat_deg[:, None]) < 35)
                          & (abs(grid.lon_deg[None, :]) < 160))[0]
    lat, lon = grid.lat_deg[row], grid.lon_deg[col]
    path = [{"lat": lat + dy, "lon": lon + dx}
            for dy, dx in [(8, -8), (8, 8), (-8, 8), (-8, -8)]]
    record = lasso(path=path, bays_km=250, shelf_depth_m=210, id="edit_test_lasso")
    inside = polygon_mask(grid, protection_polygon({"polygon": path}))
    resimulate_with_overrides("coast", cfg.seed, "balanced", {"elevation_nudges": [record]},
                              output_dir=str(world), register=False, local=False)
    with np.load(archive) as data:
        assert data["elevation"][~inside].tobytes() == base[~inside].tobytes()
        assert data["land"][~inside].tobytes() == land[~inside].tobytes()
        assert np.any(data["land"][inside] != land[inside])
    saved = get_world_overrides(str(world))["elevation_nudges"]
    assert len(saved) == 1 and saved[0]["id"] == record["id"] and saved[0]["path"] == path
    resimulate_with_overrides("coast", cfg.seed, "balanced", {"elevation_nudges": []},
                              output_dir=str(world), register=False, local=False, merge_existing=False)
    with np.load(archive) as data:
        assert data["elevation"].tobytes() == base.tobytes()
        assert data["land"].tobytes() == land.tobytes()
