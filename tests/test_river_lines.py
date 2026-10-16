"""The River line tool's two reads (world/river_lines.py and its routes).

``/river-line-check`` reads a drawn line against the saved drainage basins
before it is staged: which basins it passes through, by the name of the
river that drains them, where it crosses a divide, and the plain warning the
tool shows; with Keep its valley, the terrain keep a kept river gets, on the
line's own cells. ``/river-lines`` hands back each line's row of the last
build's hydrology edit report with the one word the tool shows it by.
"""
from __future__ import annotations

import json
import math

import numpy as np
import pytest

from studio_routes.world_actions import dispatch_world_action_route
from studio_routes.world_read import dispatch_world_read_route
from world.manifest import ensure_manifest, load_manifest
from world.river_lines import MAX_POINTS, outcome
from world.terrain_footprint import decode_mask

WORLD_ID = "world_river_lines"
W, H = 36, 18


def _centre(row, col):
    return [-180.0 + (col + 0.5) * 360.0 / W, 90.0 - (row + 0.5) * 180.0 / H]


@pytest.fixture
def world(tmp_path):
    """Land in rows 4-13 and columns 4-31: basin 1 west of column 18, drained
    by the named R1; basin 2 east of it, drained by an unnamed river."""
    folder = tmp_path / WORLD_ID
    folder.mkdir()
    land = np.zeros((H, W), dtype=bool)
    land[4:14, 4:32] = True
    basin = np.zeros((H, W), dtype=np.int64)
    basin[4:14, 4:18] = 1
    basin[4:14, 18:32] = 2
    np.savez_compressed(folder / "world_data.npz", land=land, drainage_basin_id=basin,
                        elevation=np.where(land, 500.0, -2000.0))
    (folder / "hydrology_graph.json").write_text(json.dumps({
        "drainage_basins": [
            {"id": 1, "terminal_kind": "ocean", "terminal_cell": 13 * W + 4},
            {"id": 2, "terminal_kind": "closed_lake", "terminal_cell": 9 * W + 25}],
        "main_rivers": [{"head": 5 * W + 10, "mouth": 13 * W + 4},
                        {"head": 5 * W + 25, "mouth": 9 * W + 25}],
    }))
    (folder / "name_registry.json").write_text(json.dumps({"records": [
        {"id": "rivers:R1", "type": "rivers", "feature_id": "R1", "canonical": "The Ashwater"},
    ]}))
    (folder / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    ensure_manifest(str(folder), world_id=WORLD_ID, seed=1, name="River Lines")
    return folder


def _check(world, body):
    return dispatch_world_action_route(
        f"/api/worlds/{WORLD_ID}/river-line-check", body=body,
        worlds_root=str(world.parent))


def test_a_line_inside_one_basin_crosses_no_divide(world):
    response = _check(world, {"points": [_centre(6, 6), _centre(10, 12)]})
    assert response.status == 200, response.body
    body = response.body
    assert body["crosses_divide"] is False and body["message"] == ""
    assert body["crossings"] == []
    assert body["basins"] == [{"id": 1, "name": "The Ashwater", "label": "the Ashwater basin",
                               "drains_to": "the sea",
                               # The label's message, for the reader's language (world/ui_text.py).
                               "i18n": {"label": {"key": "the {name} basin", "values": {"name": "Ashwater"}}}}]
    assert body["land_cells"] == body["cells"] > 0
    assert "keep_operation" not in body


def test_a_line_across_a_divide_says_so_plainly(world):
    response = _check(world, {"points": [_centre(8, 14), _centre(8, 22)]})
    body = response.body
    assert response.status == 200 and body["crosses_divide"] is True
    assert body["message"] == (
        "This line crosses from the Ashwater basin into an unnamed basin draining to "
        "a lake with no outlet; water can't flow uphill over the divide, so part of it "
        "may stay dry.")
    assert [row["id"] for row in body["basins"]] == [1, 2]
    # The crossing is where the line first stands in the second basin.
    assert body["crossings"] == [{"from": 1, "to": 2, **dict(zip(("lon", "lat"), _centre(8, 18)))}]


def test_a_line_at_sea_is_told_no_river_can_run_there(world):
    body = _check(world, {"points": [_centre(1, 1), _centre(1, 8)]}).body
    assert body["land_cells"] == 0 and body["basins"] == []
    assert body["message"] == "This line does not cross land, so no river can run along it."


def test_keep_its_valley_is_the_kept_river_keep_on_the_line(world):
    body = _check(world, {"points": [_centre(6, 6), _centre(6, 12)],
                          "keep_valley": True}).body
    keep = body["keep_operation"]
    assert (keep["domain"], keep["action"], keep["mode"], keep["protection_scope"]) == (
        "hydrology", "keep", "protect", "terrain")
    assert "source_feature_id" not in keep
    mask = decode_mask(keep["footprint"], (H, W))
    # The line's cells and one cell either side, on land.
    expected = np.zeros((H, W), dtype=bool)
    expected[5:8, 5:14] = True
    np.testing.assert_array_equal(mask, expected)
    # Only an explicit true asks for it.
    assert "keep_operation" not in _check(world, {
        "points": [_centre(6, 6), _centre(6, 12)], "keep_valley": "yes"}).body


@pytest.mark.parametrize("points, words", [
    (None, "points as"),
    ("6,6", "points as"),
    ([[10.0, 10.0]], "at least two points"),
    ([[10.0, 10.0], [10.0]], "[longitude, latitude]"),
    ([[10.0, 10.0], ["east", 10.0]], "[longitude, latitude]"),
    ([[10.0, 10.0], [True, 10.0]], "[longitude, latitude]"),
    ([[10.0, 10.0], [math.nan, 10.0]], "finite"),
    ([[10.0, 10.0], [10.0, math.inf]], "finite"),
    ([[10.0, 10.0], [10.0, 95.0]], "on the map"),
    ([[10.0, 10.0], [190.0, 10.0]], "on the map"),
    ([[10.0, 10.0]] * (MAX_POINTS + 1), f"at most {MAX_POINTS} points"),
])
def test_points_are_validated_like_a_drawn_road(world, points, words):
    response = _check(world, {"points": points})
    assert response.status == 400
    assert words in response.body["error"]


def test_a_line_may_hold_as_many_points_as_a_road(world):
    points = [_centre(6, 6 + index % 8) for index in range(MAX_POINTS)]
    assert MAX_POINTS == 500
    assert _check(world, {"points": points}).status == 200


def test_an_unknown_world_or_a_stale_revision_is_refused(world):
    missing = dispatch_world_action_route(
        "/api/worlds/world_nowhere/river-line-check",
        body={"points": [_centre(6, 6), _centre(6, 12)]}, worlds_root=str(world.parent))
    assert missing.status == 404
    revision = load_manifest(str(world))["active_revision"] or "legacy"
    current = _check(world, {"points": [_centre(6, 6), _centre(6, 12)],
                             "active_revision": revision})
    assert current.status == 200 and current.body["active_revision"] == str(revision)
    stale = _check(world, {"points": [_centre(6, 6), _centre(6, 12)],
                           "active_revision": "r9999"})
    assert stale.status == 409 and "r9999" in stale.body["error"]


def test_a_world_without_saved_basins_asks_for_a_rebuild(world):
    with np.load(world / "world_data.npz") as saved:
        land = saved["land"].copy()
    np.savez_compressed(world / "world_data.npz", land=land)
    response = _check(world, {"points": [_centre(6, 6), _centre(6, 12)]})
    assert response.status == 409 and "rebuild" in response.body["error"]


def _outcomes(world):
    return dispatch_world_read_route(
        f"/api/worlds/{WORLD_ID}/river-lines", query={}, worlds_root=str(world.parent))


def test_outcomes_are_the_lines_rows_of_the_last_report(world):
    assert _outcomes(world).body["lines"] == []
    line = {"id": "edit_line_one", "feature_type": "river", "action": "draw",
            "status": "applied", "affected_cells": 10, "river_cells": 10,
            "routed_cells": 10, "under_water": 0, "dry_cells": 0,
            "mouth": {"discharge_mean_m3s": 412.5, "ends_in": "the sea"}}
    removal = {"id": "edit_removal", "feature_type": "river", "status": "applied",
               "affected_cells": 4}
    (world / "world_summary.json").write_text(json.dumps(
        {"feature_edits": {"hydrology": [removal, line]}}))
    response = _outcomes(world)
    assert response.status == 200
    assert response.body["lines"] == [{**line, "outcome": "river"}]
    missing = dispatch_world_read_route(
        "/api/worlds/world_nowhere/river-lines", query={}, worlds_root=str(world.parent))
    assert missing.status == 404


@pytest.mark.parametrize("row, word", [
    ({"status": "unmatched", "affected_cells": 0}, "sea"),
    ({"status": "partial", "affected_cells": 6, "river_cells": 0, "under_water": 0,
      "routed_cells": 3}, "dry"),
    ({"status": "partial", "affected_cells": 6, "river_cells": 4}, "partial"),
    ({"status": "applied", "affected_cells": 6, "river_cells": 6}, "river"),
    ({"status": "applied", "affected_cells": 6, "river_cells": 0, "under_water": 6}, "river"),
])
def test_each_report_row_reads_as_one_word(row, word):
    assert outcome(row) == word


def test_a_rebuild_review_bounds_a_line_by_the_cells_under_it(world):
    """The selective-rebuild boundary reads a river line as the cells it
    lies on, as it reads a drawn road, not as a disc round its middle."""
    from world.local_regeneration import _mask_for_operation
    from world.sphere import Grid
    operation = {"domain": "hydrology", "action": "draw", "feature_type": "river",
                 "points": [_centre(6, 6), _centre(6, 12)], "lat": 25.0, "lon": -85.0}
    mask, evidence, exact = _mask_for_operation(str(world), Grid(W, H, 6371.0), operation)
    expected = np.zeros((H, W), dtype=bool)
    expected[6, 6:13] = True
    np.testing.assert_array_equal(mask, expected)
    assert evidence == "drawn river" and exact is False
    # A line that replaces an old course reaches the course that goes dry.
    operation["replaces"] = {"points": [_centre(8, 6), _centre(8, 7), _centre(8, 8)]}
    mask, _evidence, _exact = _mask_for_operation(str(world), Grid(W, H, 6371.0), operation)
    expected[8, 6:9] = True
    np.testing.assert_array_equal(mask, expected)


def _with_a_river(world):
    """The Ashwater (R1) runs west along row 8 from column 16 to the sea at
    column 3, as two saved reaches joined at column 10."""
    graph = json.loads((world / "hydrology_graph.json").read_text())
    graph["river_reaches"] = [
        {"id": 0, "cells": [8 * W + col for col in range(16, 9, -1)], "downstream_reach": 1,
         "river_course": 1},
        {"id": 1, "cells": [8 * W + col for col in range(10, 2, -1)], "downstream_reach": -1,
         "river_course": 1},
    ]
    (world / "hydrology_graph.json").write_text(json.dumps(graph))


def test_a_line_that_leaves_a_river_and_rejoins_it_offers_the_old_course(world):
    _with_a_river(world)
    body = _check(world, {"points": [_centre(8, 14), _centre(11, 11), _centre(11, 9),
                                     _centre(8, 6)]}).body
    course = body["course"]
    assert course["ends"] == "rejoins" and course["river"] == "The Ashwater"
    assert course["points"] == [_centre(8, col) for col in range(13, 6, -1)]
    assert (course["leaves"], course["meets"]) == (
        dict(zip(("lon", "lat"), _centre(8, 14))), dict(zip(("lon", "lat"), _centre(8, 6))))
    assert course["message"] == "This line leaves the Ashwater and rejoins it 7 cells further down."
    # From the river to the sea by a new mouth: the old lower course.
    body = _check(world, {"points": [_centre(8, 12), _centre(12, 8), _centre(14, 8)]}).body
    assert body["course"]["ends"] == "sea"
    assert body["course"]["points"] == [_centre(8, col) for col in range(11, 3, -1)]
    assert body["course"]["message"] == (
        "This line leaves the Ashwater and takes it to the sea by a new mouth; "
        "its old lower course is 8 cells long.")
    # Along the river, across it inland, or down to it, nothing is replaced.
    for points in ([_centre(8, 14), _centre(8, 8)], [_centre(5, 12), _centre(11, 12)],
                   [_centre(5, 12), _centre(8, 12)]):
        assert "course" not in _check(world, {"points": points}).body
