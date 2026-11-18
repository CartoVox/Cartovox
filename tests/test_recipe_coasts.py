"""Exact coasts from the Draw canvas become the world's crisp islands
(world/recipe_coasts.py).

The canvas's Outline tool has Exact shape; the built world used to read only
its heightmap, so the line came back a stair of cells and every finer map
grew natural detail over it. These pin the hand-over: the drawing's corners
in, Sculpt's crisp island records out, adopted once, made only at the edge,
and a finer map laying the coast on the drawn line.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from world import crisp_coasts as cc
from world import recipe_coasts as rc
from world.override import apply_elevation_nudges
from world.sphere import Grid


def _traced_square(per_side=60):
    """A square from 17 to 23 degrees east and 7 to 13 north, traced as the
    canvas records a dragged outline: many points along each side."""
    corners = [(17.0, 13.0), (23.0, 13.0), (23.0, 7.0), (17.0, 7.0)]
    points = []
    for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]):
        for step in range(per_side):
            t = step / per_side
            points.append([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t])
    return points


def _drawing(**extra):
    return {"canvas_width": 2048,
            "exact_coasts": [{"points": _traced_square(), "overwrite": False, "open_sea": True}],
            **extra}


def _canvas_world(grid, lake=True):
    """The world as the importer reads a canvas with the square filled in
    open sea: lowland inside, deep sea outside, a lake and a range the
    author painted inside it, and the coast as the import's resampling
    leaves it -- the land a cell wider than drawn all round (measured on a
    built 720 x 360 canvas world: every cell beside the line at 16-22 m),
    and a few cells along the inside of the line come out sea."""
    lat = grid.lat_deg[:, None] * np.ones((1, grid.w))
    lon = np.ones((grid.h, 1)) * grid.lon_deg[None, :]
    inside = (lat > 7.0) & (lat < 13.0) & (lon > 17.0) & (lon < 23.0)
    z = np.where(inside, 180.0, -3000.0)
    z[cc._grown(inside) & ~inside] = 18.0
    # The resampling: a few cells along the inside of the line came out sea.
    z[inside & (np.abs(lat - 7.0) < 0.5) & (lon < 19.0)] = -20.0
    if lake:
        z[(lat > 9.5) & (lat < 10.5) & (lon > 19.0) & (lon < 20.0)] = -60.0
    z[(lat > 11.0) & (lat < 12.0) & (lon > 20.0) & (lon < 22.5)] = 1800.0
    return z


def test_a_traced_square_keeps_its_four_corners():
    (coast,) = rc.normalise_coasts([{"points": _traced_square(), "overwrite": True}], 2048)
    assert coast == {"points": [[17.0, 13.0], [23.0, 13.0], [23.0, 7.0], [17.0, 7.0]],
                     "overwrite": True}
    assert rc.normalise_coasts([{"points": _traced_square(), "open_sea": True}])[0]["open_sea"] is True
    # A wobbly freehand line is loosened only until it fits a drawn island.
    rng = np.random.default_rng(4)
    angle = np.linspace(0.0, 2.0 * np.pi, 600, endpoint=False)
    ragged = np.c_[20 + 5 * np.cos(angle) + rng.normal(0, 0.05, 600),
                   10 + 4 * np.sin(angle) + rng.normal(0, 0.05, 600)].tolist()
    (loose,) = rc.normalise_coasts([{"points": ragged}], 2048)
    assert 3 <= len(loose["points"]) <= 200 and loose["overwrite"] is False
    assert rc.normalise_coasts([{"points": [[0, 0], [1, 1]]}, "x", None], 2048) == []


def test_the_coasts_become_sculpts_crisp_islands():
    (operation,) = rc.coast_operations(_drawing(), 6371.0)
    assert operation["id"] == "edit_canvas_coast_001"
    assert cc.is_crisp(operation) and cc.ground_drawn(operation)
    assert not cc.overwrites(operation)
    assert operation["polygon"][0] == {"lat": 13.0, "lon": 17.0}
    assert cc.validate(operation)["corners"] == [(13.0, 17.0), (13.0, 23.0), (7.0, 23.0), (7.0, 17.0)]
    assert rc.is_recipe_coast(operation)
    overwriting = rc.coast_operations(_drawing(exact_coasts=[
        {"points": _traced_square(), "overwrite": True}]))[0]
    assert cc.overwrites(overwriting) and cc.overwrite_group(overwriting) == rc.GROUP
    # Only a drawing brings them; an imported map's geometry has none.
    assert rc.coast_operations(_drawing(source="geojson")) == []


def test_the_first_build_adopts_them_once(tmp_path):
    recipe = tmp_path / rc.RECIPE
    recipe.write_text(json.dumps({"drawn_canvas": _drawing()}))
    earlier = {"id": "edit_later_stroke", "mode": "raise", "lat": 0, "lon": 0}
    edits, added = rc.adopt(str(tmp_path), {"elevation_nudges": [earlier]})
    assert [op["id"] for op in added] == ["edit_canvas_coast_001"]
    # The drawing's ground comes first: later Sculpt edits are made on it.
    assert [op["id"] for op in edits["elevation_nudges"]] == ["edit_canvas_coast_001",
                                                               "edit_later_stroke"]
    assert edits["elevation_nudges"][0]["domain"] == "terrain"
    rc.mark_adopted(str(tmp_path))
    assert json.loads(recipe.read_text())["drawn_canvas"][rc.ADOPTED] is True
    # Removed in the Edits list, it is not handed over again.
    assert rc.pending(str(tmp_path)) == []
    assert rc.adopt(str(tmp_path), {"elevation_nudges": []})[1] == []


def test_a_drawing_without_exact_coasts_changes_no_edit(tmp_path):
    (tmp_path / rc.RECIPE).write_text(json.dumps({"drawn_canvas": {"canvas_width": 2048}}))
    edits = {"elevation_nudges": [{"id": "edit_painted_ridge", "mode": "raise", "lat": 0, "lon": 0}]}
    out, added = rc.adopt(str(tmp_path), edits)
    assert added == [] and [op["id"] for op in out["elevation_nudges"]] == ["edit_painted_ridge"]
    assert rc.pending(str(tmp_path / "missing")) == []


def test_the_coast_is_the_drawn_line_at_the_worlds_cells():
    """The proof the lead asked for, at the world's cells: every cell whose
    centre the square holds is land and every cell touching it outside is
    sea, so the coast is within one cell of the line; the relief and the
    lake painted inside are the author's, untouched."""
    grid = Grid(720, 360, 6371.0)
    before = _canvas_world(grid)
    (operation,) = rc.coast_operations(_drawing(), grid.radius_km)
    out = apply_elevation_nudges(grid, before.copy(), [operation])
    inside = cc.island_mask(grid, operation)
    rim = inside & cc._grown(~inside)
    beside = cc._grown(inside) & ~inside
    assert np.all(out[rim] > 0.0) and np.all(out[beside] <= 0.0)
    # Within one cell of the line: land is the outline's cells, the lake apart.
    lake = inside & (before < 0.0) & ~rim
    assert np.array_equal(out > 0.0, inside & ~lake)
    interior = inside & ~rim
    assert np.array_equal(out[interior], before[interior])
    assert out.max() == pytest.approx(1800.0)
    assert np.all(out[beside] == cc.SHELF_M), "the import's extra cell of land is sea again"
    # The rebuild's passes hold the edge where it now agrees.
    held = cc.hold(grid, [operation], out, None)
    assert held is not None and held.mask[rim].all() and held.mask[beside].all()
    # A coast drawn against other land (no open sea round it) leaves the
    # land beside it: the drawn line is not the coast there.
    (against,) = rc.coast_operations(_drawing(exact_coasts=[{"points": _traced_square()}]),
                                     grid.radius_km)
    assert "open_sea" not in against
    kept = apply_elevation_nudges(grid, before.copy(), [against])
    assert np.array_equal(kept[beside], before[beside])


def test_overwriting_clears_only_a_few_cells_round_it():
    grid = Grid(720, 360, 6371.0)
    lat = grid.lat_deg[:, None] * np.ones((1, grid.w))
    lon = np.ones((grid.h, 1)) * grid.lon_deg[None, :]
    # Old land the canvas fill was drawn over, reaching past the line, and
    # land far from it that the canvas left alone.
    before = np.where((lat > 6.0) & (lat < 14.0) & (lon > 16.0) & (lon < 30.0), 200.0, -3000.0)
    (operation,) = rc.coast_operations(_drawing(exact_coasts=[
        {"points": _traced_square(), "overwrite": True}]), grid.radius_km)
    out = apply_elevation_nudges(grid, before.copy(), [operation])
    inside = cc.island_mask(grid, operation)
    beside = cc._grown(inside) & ~inside
    assert np.all(out[beside] <= 0.0)
    assert np.array_equal(out[inside], before[inside]), "the drawing's ground is its own"
    far = (lon > 25.0) & (lat > 8.0) & (lat < 12.0)
    assert np.array_equal(out[far], before[far]), "only cells near the line are cleared"


@pytest.mark.parametrize("water", [False, True])
def test_a_finer_map_lays_the_coast_on_the_drawn_line(water):
    """Exact on a region map: the region and HD maps draw a crisp edge as
    the outline itself (world/downscale.py), within metres of the line."""
    from world import downscale as ds
    from test_crisp_coasts import _trace_deviation
    grid = Grid(720, 360, 6371.0)
    drawing = _drawing()
    ground = _canvas_world(grid, lake=False)
    if water:
        drawing["exact_coasts"][0].update(water=True, surrounding_land=True)
        ground = -ground
    (operation,) = rc.coast_operations(drawing, grid.radius_km)
    out = apply_elevation_nudges(grid, ground, [operation])
    fields = {"elevation": out, "land": (out > 0.0).astype(float)}
    edges = cc.edge_shapes([operation], 6371.0)
    assert np.allclose(edges[0]["corners"], [[13, 17], [13, 23], [7, 23], [7, 17]])
    result = ds.downscale_window(fields, bounds=(16.0, 4.0, 14.0, 26.0), scale=8, seed=5,
                                 planet_radius_km=6371.0, edges=edges)
    worst, mean = _trace_deviation(result, edges, 4)
    assert worst < 0.05 and mean < 0.01


@pytest.mark.parametrize("extras", [{}, {"water": True, "coast_id": 8, "surrounding_land": True}])
def test_the_upload_keeps_the_coasts_in_the_recipe(tmp_path, extras):
    import base64
    import io

    from PIL import Image

    from studio_routes.jobs import _terrain_upload
    grey = np.full((64, 128), 77, dtype=np.uint8)
    grey[12:52, 20:100] = 148
    buffer = io.BytesIO()
    Image.fromarray(grey, mode="L").save(buffer, "PNG")
    upload = {
        "name": "drawn-world.png",
        "data_url": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
        "drawn": {"width": 128, "height": 64, "strokes": 2, "tools": ["outline"], "land_share": 0.4,
                  "exact_coasts": [{"points": _traced_square(), "overwrite": True, **extras}]},
        "interpretation": {"confirmed": True, "kind": "heightfield", "operations": [],
                           "sea_level": 0.5},
    }
    report = _terrain_upload(upload, str(tmp_path))["preparation"]["report"]
    assert report["drawn_canvas"]["exact_coasts"] == [
        {"points": [[17.0, 13.0], [23.0, 13.0], [23.0, 7.0], [17.0, 7.0]], "overwrite": True, **extras}]
    assert len(rc.coast_operations(report["drawn_canvas"])) == 1


def test_cut_water_follows_the_drawn_line_in_grid_and_finer_views():
    grid = Grid(720, 360, 6371.0)
    coast = {"points": _traced_square(), "water": True, "surrounding_land": True}
    op, = rc.coast_operations(_drawing(exact_coasts=[coast]))
    assert op["mode"] == "cut_water" and rc.is_recipe_coast(op)
    inside = cc.island_mask(grid, op)
    inner, outer = inside & cc._grown(~inside), ~inside & cc._grown(inside)
    ground = np.where(inside, -1500., 900.)
    ground[inner], ground[outer] = 15., -50.
    result = apply_elevation_nudges(grid, ground.copy(), [op])
    assert np.all(result[inner] == cc.SHELF_M) and np.all(result[outer] == cc.SHORE_M)
    assert np.array_equal(result[~(inner | outer)], ground[~(inner | outer)])
    hold = cc.hold(grid, [op], result)
    assert np.array_equal(hold.mask, inner | outer)
    shape, = cc.edge_shapes([op], grid.radius_km)
    assert not shape["land"]
    sample = cc.signed_distance_km(np.array([10., 10.]), np.array([17.1, 16.9]),
                                   shape, grid.radius_km, 100.)
    assert sample[0] < 0 < sample[1]
    # A cut opening into an existing ocean never raises the sea outside it.
    op.pop("surrounding_land")
    sea = np.full_like(ground, -4000.)
    assert np.array_equal(apply_elevation_nudges(grid, sea.copy(), [op]), sea)


def test_changed_drawing_reconciles_its_coasts_and_keeps_sculpt_decisions(tmp_path):
    a = {"points": _traced_square(), "coast_id": 9}
    b = {"points": [[90, 10], [95, 10], [94, 15]], "coast_id": 10}
    c = {"points": [[30, 10], [35, 10], [34, 15]], "coast_id": 11}
    recipe = tmp_path / rc.RECIPE
    def draw(rows):
        recipe.write_text(json.dumps({"drawn_canvas": _drawing(exact_coasts=rows)}))
    draw([a, b, c])
    unrelated = {"id": "edit_sculpt_001", "mode": "raise"}
    edits, first = rc.adopt(tmp_path, {"elevation_nudges": [unrelated]})
    rc.mark_adopted(tmp_path, edits[rc.SOURCES])
    first_id, removed_id, deleted_id = (op["id"] for op in first)
    edits["elevation_nudges"][0]["enabled"] = False
    del edits["elevation_nudges"][1]
    draw([b, dict(a, water=True)])
    revised, changes = rc.adopt(tmp_path, edits)
    by_id = {op["id"]: op for op in revised["elevation_nudges"]}
    assert list(by_id) == [first_id, unrelated["id"]]
    assert by_id[first_id]["mode"] == "cut_water" and not by_id[first_id]["enabled"]
    assert {op["id"] for op in changes} == {first_id, deleted_id}
    assert removed_id not in by_id
    assert rc.adopt(tmp_path, revised) == (revised, [])
    draw([])
    cleared, changes = rc.adopt(tmp_path, revised)
    assert [op["id"] for op in cleared["elevation_nudges"]] == [unrelated["id"]]
    assert changes == [{"id": first_id, "removed": True}]
