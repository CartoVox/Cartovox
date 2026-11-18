"""A flat world's atlas (docs/design/flat-worlds.md, section 13): plates
framed on the sheet in km, drawn flat with a km grid and scale bar, the
plate editor's frame in km, the bound atlas's key, and the route guard."""

import json
import os

import numpy as np
import pytest

from world import flat_atlas
from world.atlas import plate_window
from world.planar_grid import PlanarGrid
from world.plates import _bbox_window, _whole_window, _window_from_km


def _km(grid, region):
    box = flat_atlas.frame_km(grid, region)
    return box["east"] - box["west"], box["north"] - box["south"], box


def test_a_window_is_framed_in_km_and_kept_on_the_sheet():
    grid = PlanarGrid(120, 80, 50.0)            # 6,000 x 4,000 km
    region = _window_from_km(grid, 0.0, 0.0, 1000.0, aspect=1.5)
    width, height, _box = _km(grid, region)
    assert width == pytest.approx(1500.0, abs=0.2) and height == pytest.approx(1000.0, abs=0.2)
    # Asked for past the north-east corner, it is slid back inside whole.
    width, height, box = _km(grid, _window_from_km(grid, 89.0, 179.0, 1000.0, aspect=1.5))
    assert box["north"] == pytest.approx(2000.0, abs=0.2)
    assert box["east"] == pytest.approx(3000.0, abs=0.2)
    assert width == pytest.approx(1500.0, abs=0.2)
    # Never larger than the sheet.
    width, height, _box = _km(grid, _window_from_km(grid, 0.0, 0.0, 9000.0, aspect=2.0))
    assert width == pytest.approx(6000.0, abs=0.2) and height == pytest.approx(4000.0, abs=0.2)


def test_a_plates_cells_have_the_windows_km_proportions():
    grid = PlanarGrid(120, 80, 50.0)
    region = _window_from_km(grid, 10.0, -40.0, 1200.0, aspect=1.25)
    r0, r1, c0, c1 = plate_window(grid, region)
    # Square cells: the window's cells are its km, so the plate is not stretched.
    assert (c1 - c0) / (r1 - r0) == pytest.approx(1.25, abs=0.06)


def test_whole_and_padded_windows_hold_their_cells():
    grid = PlanarGrid(120, 80, 50.0)
    cells = np.array([[10, 30], [12, 60], [30, 45], [25, 31]])
    for region in (_whole_window(grid, cells, 300.0),
                   _bbox_window(grid, cells, margin=0.1, min_height_km=300.0)):
        r0, r1, c0, c1 = plate_window(grid, region)
        assert all(r0 <= r < r1 and c0 <= c < c1 for r, c in cells), region


def test_a_torus_carries_a_window_over_its_seam_and_a_sheet_does_not():
    cells = np.array([[40, 1], [42, 2], [41, 118], [43, 119]])
    torus = PlanarGrid(120, 80, 50.0, edge="wrap")
    south, north, west, east = _whole_window(torus, cells, 300.0)
    assert east > 180.0 and east - west < 90.0
    r0, r1, c0, c1 = plate_window(torus, (south, north, west, east))
    assert c1 > torus.w
    sheet = PlanarGrid(120, 80, 50.0)
    south, north, west, east = _whole_window(sheet, cells, 300.0)
    assert -180.0 <= west < east <= 180.0


def test_river_reaches_run_junction_to_junction_with_strahler_orders():
    # Two sources (0, 1) join at 2, which runs on to 3 and out to the sea (4).
    river = np.array([True, True, True, True, False])
    down = np.array([2, 2, 3, 4, -1])
    drainage = np.array([10.0, 20.0, 40.0, 50.0, 0.0])
    flow = np.array([1.0, 2.0, 4.0, 5.0, 0.0])
    reaches = flat_atlas.river_reaches(river, down, drainage, flow)
    paths = sorted(reach["path"] for reach in reaches)
    assert paths == [[0, 2], [1, 2], [2, 3, 4]]
    trunk = next(reach for reach in reaches if reach["path"][0] == 2)
    assert trunk["stream_order"] == 2 and trunk["mouth"]
    assert trunk["drainage_km2"] == 50.0 and trunk["mean_discharge_m3s"] == 5.0
    assert {reach["stream_order"] for reach in reaches if reach["path"][0] != 2} == {1}


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.config import PlanetConfig
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-one"
    cfg = PlanetConfig(width=120, height=60, world_shape="flat", seed=11, out_dir=str(out),
                       flat_width_km=6000.0, flat_height_km=3000.0)
    build(cfg)
    return str(out)


def _summary(world_dir):
    with open(os.path.join(world_dir, "world_summary.json"), encoding="utf-8") as handle:
        return json.load(handle)


def test_the_flat_build_frames_its_plates_for_later(flat_world):
    assert os.path.isfile(os.path.join(flat_world, "atlas_source.json"))
    with open(os.path.join(flat_world, "atlas_source.json"), encoding="utf-8") as handle:
        source = json.load(handle)
    assert source["hydrology"]["river_reaches"]
    assert source["civilization"]["cradles"] and source["settlement"]["roads"]
    render = _summary(flat_world)["atlas_render"]
    assert render["available_later"] and not render["complete"]
    plates = render["deferred"]
    assert plates[0]["kind"] == "world"
    assert tuple(plates[0]["region"]) == (-90.0, 90.0, -180.0, 180.0)
    assert "projection" not in plates[0]
    assert any(plate["kind"] == "region" and plate.get("subject") for plate in plates)
    # The record never reads the machine: the same world twice.
    assert "free" not in " ".join(render["memory"]["lines"])


def test_flat_plates_are_drawn_flat_and_keep_through_a_rebuild(flat_world):
    from world.deferred_atlas import render_deferred_atlas
    from world.flat_atlas import plan
    summary_path = os.path.join(flat_world, "world_summary.json")
    summary = _summary(flat_world)
    # Only the world sheet and the first regional plate, quickly.
    render = summary["atlas_render"]
    kept = [plate for plate in render["deferred"] if plate["kind"] == "world"][:1] + \
        [plate for plate in render["deferred"] if plate["kind"] == "region"][:1]
    render["deferred"] = [dict(plate, width_px=640) for plate in kept]
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle)
    from unittest.mock import patch
    from studio_routes.world_mutations import patch_atlas_plate_edits
    from world import atlas
    answer = patch_atlas_plate_edits("w", flat_world,
                                     {"plate": kept[1]["file"], "compass_scale": True}, {})
    assert answer.status == 200
    with patch.object(atlas, "_navigation", wraps=atlas._navigation) as navigation:
        result = render_deferred_atlas(flat_world, quality="draft")
    assert navigation.called
    assert all(call.args[4].plane for call in navigation.call_args_list)
    assert not result["deferred"] and result["completed"]
    named = [row for row in result["completed"] if row["variant"] == "named"]
    world = next(row for row in named if row["kind"] == "world")
    frame = world["label_audit"]["frame"]
    assert frame["projection"] == "equirectangular"
    assert frame["sheet_km"][0] == pytest.approx(6000.0)
    assert frame["km"]["west"] == pytest.approx(-3000.0, abs=1.0)
    region = next(row for row in named if row["kind"] == "region")
    km = region["label_audit"]["frame"]["km"]
    r0, r1, c0, c1 = plate_window(PlanarGrid(120, 60, 50.0), tuple(region["region"]))
    assert (km["east"] - km["west"]) == pytest.approx((c1 - c0) * 50.0, abs=1.0)
    # A rebuild keeps the drawn plates' records and frames the rest again.
    again = plan(flat_world, _summary(flat_world))
    assert {row["file"] for row in again["atlas_plates"]} >= {world["file"], region["file"]}
    waiting = {plate["file"] for plate in again["atlas_render"]["deferred"]}
    assert world["file"] not in waiting and region["file"] not in waiting


def test_the_bound_atlas_key_says_the_plates_are_a_flat_sheet(flat_world):
    from world.atlas_legend import measure
    plates = [{"file": "00-world", "number": 1, "title": "World", "mode": "world"},
              {"file": "11-region", "number": 2, "title": "Region", "mode": "region"}]
    regions = {"00-world": (-90.0, 90.0, -180.0, 180.0), "11-region": (0.0, 45.0, -90.0, 0.0)}
    measured = measure(flat_world, plates, regions, {"00-world": 8.0, "11-region": 8.0})
    assert [row["id"] for row in measured["projections"]] == ["flat-sheet"]
    world, region = measured["scales"]
    assert world["basis"] == "everywhere"
    # 6,000 km across eight printed inches.
    assert world["km_per_cm"] == pytest.approx(6000.0 / (8.0 * 2.54), rel=0.01)
    assert region["km_per_cm"] == pytest.approx(1500.0 / (8.0 * 2.54), rel=0.03)


def test_the_plate_editor_frames_a_flat_worlds_plates_in_km(flat_world):
    from world.atlas_plate_edits import editor_state
    state = editor_state(flat_world)
    assert state["sheet_km"] == [6000.0, 3000.0]


def test_the_route_guard_lets_the_atlas_through_on_a_flat_world(flat_world):
    from studio_routes.flat_worlds import intercept
    from studio_routes.jobs import WORLD_JOB_ROUTES
    from studio_routes.world_exports import WORLD_EXPORT_ROUTES
    from studio_routes.world_mutations import WORLD_MUTATION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    root = os.path.dirname(flat_world)
    for tail in ("plates", "atlas-labels", "atlas-plate-edits", "plate-zoom", "plate-poster"):
        assert intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/flat-one/{tail}",
                         None, root) is None, tail
    for tail in ("atlas-labels", "atlas-plate-edits"):
        assert intercept("world_mutations", WORLD_MUTATION_ROUTES,
                         f"/api/worlds/flat-one/{tail}", "PATCH", root, body={}) is None, tail
    assert intercept("world_exports", WORLD_EXPORT_ROUTES,
                     "/api/worlds/flat-one/export/atlas_pdf/plan", None, root) is None
    for tail in ("atlas/render-deferred", "atlas/render-variants", "atlas/render-unlabelled",
                 "export/atlas_pdf"):
        assert intercept("jobs", WORLD_JOB_ROUTES, f"/api/worlds/flat-one/{tail}", None, root,
                         body={}) is None, tail
    # The campaign's player atlas runs measured on the sheet (section 15).
    from studio_routes.flat_worlds import Measured
    measured = intercept("jobs", WORLD_JOB_ROUTES, "/api/worlds/flat-one/player-atlas/render",
                         None, root, body={})
    assert isinstance(measured, Measured)
