"""AZ-1: an imported map's routes are mended onto the grid, never fail the build.

A user's Azgaar map (FMG 1.162.0, 498 routes) stopped building with
``road_12: missing, repeated or nonadjacent path cells``: its routes close on
themselves, double back, and cross their own line, and the cell listing that
laid a drawn route skipped every cell it met a second time, so the saved path
jumped. Each case here is one the map held, in a small synthetic FMG export
(no user's map ships with CartoVox).
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import azgaar_geometry as ag
from world import recipe_roads, route_repair
from world.config import CONFIG
from world.drawn_rivers import river_cells
from world.route_repair import is_path, mend

# ---------------------------------------------------------------------------
# Mending a walked line
# ---------------------------------------------------------------------------


def test_a_line_already_a_path_is_left_as_it_is():
    cells = [(2, 2), (2, 3), (3, 4), (4, 4)]
    path, mends = mend(cells, 10, 10)
    assert path == cells and not any(mends.values())


def test_steps_that_stay_in_their_cell_are_dropped():
    path, mends = mend([(2, 2), (2, 2), (2, 3), (2, 3), (2, 4)], 10, 10)
    assert path == [(2, 2), (2, 3), (2, 4)] and mends["repeats"] == 2


def test_a_doubled_back_stretch_is_folded_away():
    # Out east three cells, back two the same way, then south: a trail to a
    # burg and back. The way out and back is laid once.
    walk = [(5, 1), (5, 2), (5, 3), (5, 4), (5, 3), (5, 2), (6, 2), (7, 2)]
    path, mends = mend(walk, 10, 10)
    assert path == [(5, 1), (5, 2), (6, 2), (7, 2)]
    assert mends["backtracks"] == 2 and is_path(path, 10, 10, True, False)


def test_a_closed_loop_is_opened():
    ring = [(2, 2), (2, 3), (2, 4), (3, 4), (4, 4), (4, 3), (4, 2), (3, 2), (2, 2)]
    path, mends = mend(ring, 10, 10)
    assert path == ring[:-1] and mends["loops"] == 1
    assert path[0] == (2, 2) and path[-1] == (3, 2)        # its ends touch


def test_a_route_crossing_its_own_line_keeps_the_crossing():
    # A figure of eight meets itself at (3, 3); every step still touches.
    eight = [(1, 1), (2, 2), (3, 3), (4, 4), (4, 3), (3, 3), (2, 4), (1, 4)]
    path, mends = mend(eight, 10, 10)
    assert path == eight and not any(mends.values())


def test_an_out_and_back_trail_with_nothing_left_is_left_out():
    path, mends = mend([(4, 4), (4, 5), (4, 6), (4, 5), (4, 4)], 10, 10)
    assert path is None and mends["backtracks"] == 2
    assert mend([(4, 4), (4, 4)], 10, 10)[0] is None


def test_a_gap_is_bridged_along_the_land_not_across_the_water():
    land = np.ones((9, 9), dtype=bool)
    land[3:6, 4] = False                                   # a creek across the straight way
    path, mends = mend([(4, 2), (4, 3), (4, 6), (4, 7)], 9, 9, passable=land)
    assert mends["gaps"] == 1 and is_path(path, 9, 9, True, False)
    assert path[0] == (4, 2) and path[-1] == (4, 7)
    assert all(land[cell] for cell in path)
    # No land way round (on a sheet whose edges do not join): the straight
    # run, as the author drew it.
    land[:, 4] = False
    path, _mends = mend([(4, 2), (4, 3), (4, 6), (4, 7)], 9, 9, wrap_x=False, passable=land)
    assert path == [(4, 2), (4, 3), (4, 4), (4, 5), (4, 6), (4, 7)]


def test_steps_across_an_edge_follow_the_grids_own_adjacency():
    # A globe joins east to west: a step across the seam touches.
    assert mend([(3, 9), (3, 0), (3, 1)], 10, 10, wrap_x=True)[1]["gaps"] == 0
    # A sheet that does not wrap: the same two cells are a gap, bridged the long way.
    path, mends = mend([(3, 9), (3, 0)], 10, 10, wrap_x=False)
    assert mends["gaps"] == 1 and is_path(path, 10, 10, False, False) and len(path) == 10
    assert route_repair.wraps(SimpleNamespace()) == (True, False)
    assert route_repair.wraps(SimpleNamespace(plane=True, wraps=False, wraps_y=False)) == (False, False)
    assert route_repair.wraps(SimpleNamespace(plane=True, wraps=True, wraps_y=True)) == (True, True)
    assert route_repair.wraps(SimpleNamespace(plane=True, wraps=True, wraps_y=False)) == (True, False)


def test_the_walk_lists_a_cell_met_again_and_the_old_listing_is_unchanged():
    line = [[-170.0, 10.0], [-100.0, 10.0], [-170.0, 10.0]]   # out and back
    once = river_cells(line, 36, 18)
    walk = river_cells(line, 36, 18, walk=True)
    assert len(set(once)) == len(once)                        # rivers, walls: as before
    assert len(walk) == 2 * len(once) - 1 and walk[0] == walk[-1]
    assert all(max(abs(a - c), abs(b - d)) == 1 for (a, b), (c, d) in zip(walk, walk[1:]))


# ---------------------------------------------------------------------------
# A synthetic Azgaar map, built end to end through the settlements
# ---------------------------------------------------------------------------

# FMG canvas pixels (400 x 240, test_azgaar_geometry's sheet). On a 48 x 24
# grid one cell is 8.33 px across and 10 px down.
ROUTES = [
    # A closed loop round a town square: first point == last.
    {"group": "roads", "name": "Ring Road",
     "points": [[100, 100], [160, 100], [160, 160], [100, 160], [100, 100]]},
    # A trail out to a burg and back the same way, then on south.
    {"group": "trails", "name": "Doubling Trail",
     "points": [[40, 40], [140, 40], [90, 40], [90, 110]]},
    # A route crossing its own line.
    {"group": "roads", "name": "Crossing Way",
     "points": [[200, 50], [260, 110], [260, 50], [200, 110]]},
    # A three-point trail out and back: nothing left once folded.
    {"group": "trails", "name": "Spur Trail", "points": [[300, 200], [320, 200], [300, 200]]},
    # An ordinary road, laid as it was.
    {"group": "roads", "name": "Straight Road", "points": [[20, 220], [180, 220]]},
    # A sea route that doubles back on itself.
    {"group": "searoutes", "name": "Back Channel",
     "points": [[330, 20], [390, 20], [350, 20], [350, 60]]},
]


def _fmg_routes():
    from test_azgaar_geometry import fmg_document
    document = fmg_document()
    document["pack"]["routes"] = [{"i": 0}] + [
        {**row, "i": index, "points": [[x, y, 0] for x, y in row["points"]]}
        for index, row in enumerate(ROUTES, 1)]
    return document


def _settlement(shape=(24, 48)):
    from world.settlement import Settlements
    from world.sphere import Grid
    grid = Grid(shape[1], shape[0], 6371.0)
    config = dataclasses.replace(CONFIG, road_coarsen=1, build_roads=False, build_sea_lanes=False)
    civilization = SimpleNamespace(cradles=[{"row": 23, "col": 47, "coast_distance_km": 9999.0}],
                                   secondary=[], towns=[])
    hydrology = SimpleNamespace(max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool),
                                lake=np.zeros(shape, dtype=bool))
    land = np.ones(shape, dtype=bool)
    land[:12, 38:] = False                                   # the sea the lane sails
    return grid, Settlements(grid, config, np.where(land, 300.0, -500.0), land, hydrology,
                             np.zeros(shape, dtype=np.int16), civilization)


def test_an_azgaar_maps_looped_doubled_and_crossing_routes_build(tmp_path):
    from world.feature_edits import configure_author_roads, report_author_roads
    from world.transport_facts import write_transport_source
    from world.transport_integrity import native_route_issues
    geometry = ag.read(_fmg_routes())
    operations = recipe_roads.road_operations({"source": "azgaar", **geometry})
    assert len(operations) == 6
    grid, settlement = _settlement()
    height, width = settlement.land.shape
    # The old listing would have saved paths that jump: the build stopped.
    jumps = [op["feature_name"] for op in operations
             if not is_path(river_cells(op["points"], width, height), width, height, True, False)]
    assert jumps == ["Crossing Way", "Doubling Trail", "Back Channel"]

    configure_author_roads(settlement, operations)
    settlement.build_routes()
    settlement.build_sea_lanes()
    # Every route laid is a path of touching cells; the saved contract holds.
    for path in settlement.roads + settlement.sea_lanes:
        assert is_path(np.asarray(path).tolist(), width, height, True, False)
    write_transport_source(tmp_path, settlement, grid, {"cities": {"C1": "Harbour"}})
    source = json.loads((tmp_path / "transport_source.json").read_text())
    assert native_route_issues(source)[0] == []

    rows = {row["feature_name"]: row for row in report_author_roads(settlement, operations)
            if "feature_name" in row}
    assert rows["Ring Road"]["mended"] == {"loops": 1}
    assert rows["Doubling Trail"]["mended"]["backtracks"] >= 5
    assert rows["Back Channel"]["mended"]["backtracks"] >= 4
    assert rows["Spur Trail"]["status"] == "invalid" and rows["Spur Trail"]["reason"] == "no_path"
    assert "Crossing Way" not in rows and "Straight Road" not in rows   # laid as they came
    # Roads before trails (azgaar_geometry.read), the one left out missing.
    assert settlement.road_names == ["Ring Road", "Crossing Way", "Straight Road", "Doubling Trail"]
    assert settlement.sea_lane_names == ["Back Channel"]

    report = report_author_roads(settlement, operations)
    lines = route_repair.log_lines(report)
    assert lines[0].startswith("  2 roads and 1 sea lane of yours mended to run cell to cell (")
    assert "1 closed loop opened" in lines[0]
    assert lines[1].startswith("  1 road of yours left out") and "Spur Trail" in lines[1]


def test_the_import_report_lists_what_was_mended_and_left_out(tmp_path):
    rows = [
        {"id": "edit_azgaar_road_001", "action": "draw", "feature_type": "road", "status": "applied",
         "mended": {"loops": 1}, "feature_name": "Ring Road"},
        {"id": "edit_azgaar_road_004", "action": "draw", "feature_type": "road", "status": "invalid",
         "reason": "no_path", "mended": {"backtracks": 2}, "feature_name": "Spur Trail"},
        # The Road tool's own road is the build log's business, not the import's.
        {"id": "edit_road_1", "action": "draw", "feature_type": "road", "status": "applied",
         "mended": {"backtracks": 1}, "feature_name": "My Lane"}]
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(
        {"import_report": {"markdown": "# CartoVox import report\n\n## Preserved\n\n- Nothing.\n"}}))
    # A world without a kept report is not given one.
    assert route_repair.write_import_report(str(tmp_path), rows) is None
    (tmp_path / "import_report.md").write_text("old")
    route_repair.write_import_report(str(tmp_path), rows)
    page = (tmp_path / "import_report.md").read_text()
    assert page.startswith("# CartoVox import report")
    assert "- **Mended.** 1 road: 1 closed loop opened (Ring Road)." in page
    assert "- **Left out.** 1 road:" in page and "(Spur Trail)." in page
    assert "My Lane" not in page
    # A rebuild that mends nothing takes the section away again.
    route_repair.write_import_report(str(tmp_path), rows[2:])
    assert route_repair.REPORT_HEADING not in (tmp_path / "import_report.md").read_text()


@pytest.mark.parametrize("width,height", [(48, 24), (96, 48), (180, 90)])
def test_every_route_of_the_synthetic_map_mends_at_any_grid(width, height):
    geometry = ag.read(_fmg_routes())
    for row in geometry["roads"] + geometry["sea_lanes"]:
        path, _mends = mend(river_cells(row["points"], width, height, walk=True), width, height)
        assert path is None or is_path(path, width, height, True, False)
