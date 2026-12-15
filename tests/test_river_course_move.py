"""Moving a river's course: a line that replaces the old course
(world/river_inclusion.retire_courses, world/river_lines.old_course).

A 36x18 world of one valley draining west along row 9 to the sea. A line
leaves the river at column 25, runs four rows south of it and rejoins it at
column 8; ``replaces`` holds the old course between, as the River line tool
reads it off the saved world.

The valley lies at 5 S and has an equatorial rainforest's year
(:data:`RAIN_MM` at :data:`TEMPERATURE_C`).
"""
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.feature_edits import (apply_hydrology_feature_removals,
                                 configure_hydrology_feature_removals)
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.lake_validation import check_lake_routing
from world.river_inclusion import course_cells, inclusion_mask, line_cells
from world.river_lines import old_course
from world.sphere import Grid

W, H = 36, 18
CFG = replace(CONFIG, width=W, height=H, radius_km=400., erosion_passes=0)
GRID = Grid(W, H, CFG.radius_km)
#: The valley's year: Colombia's Choco lowlands, at 4 to 8 N, get 5,000 to
#: over 10,000 mm a year at about 26 C (Poveda and Mesa 2000, GRL 27:1675).
#: The soil's demand reads each latitude's sun (Priestley and Taylor's,
#: world/soil_water.py), and every row of this grid drains to the valley, so
#: the rain must outrun the demand on every row for the slopes to shed water
#: as evenly as the course moves below are read: here 4,300 mm a year on the
#: valley's own rows and 6,000 at the poles. 900 mm at 15 C, the climate
#: these tests were written on when the demand ignored the sun, runs off
#: nothing at 5 S and 900 mm at 75 N, and no river forms in the valley.
RAIN_MM, TEMPERATURE_C = 6000., 26.


@pytest.fixture(autouse=True)
def _rivers_stay_in_the_laid_valley(monkeypatch):
    """The valley's sides rise 8 m a cell against its 30 m fall, gentle enough
    that the relief the terrain does not carry (world/channel_wander.py)
    swings the river out of it on this 70 km grid. These tests read the
    course the valley lays, so the swing is switched off here."""
    from world import channel_wander
    monkeypatch.setattr(channel_wander, "MIN_CELLS_PER_WAVE", float("inf"))


def _lon(column):
    return (column + .5) / W * 360. - 180.


def _lat(row):
    return 90. - (row + .5) / H * 180.


LINE = {"id": "edit_course_line_0001", "domain": "hydrology", "action": "draw",
        "feature_type": "river",
        "points": [[_lon(25), _lat(9)], [_lon(21), _lat(13)], [_lon(12), _lat(13)],
                   [_lon(8), _lat(9)]]}
#: The old course between where the line leaves the river and rejoins it.
OLD = [9 * W + column for column in range(24, 8, -1)]
REPLACING = dict(LINE, replaces={"points": [[_lon(column), _lat(9)] for column in range(24, 8, -1)],
                                 "ends": "rejoins", "label": "the river"})
UPSTREAM = [9 * W + column for column in range(26, 31)]
DOWNSTREAM = [9 * W + column for column in range(1, 8)]


def _terrain(tributary=False, bump=False):
    rows, columns = np.mgrid[0:H, 0:W]
    z = columns * 30. + 8. * np.abs(rows - 9) + .01 * rows
    z[:, 0] = -50.
    if tributary:
        # A side valley from the north-east, joining the old course at
        # column 15.
        for row in range(1, 9):
            z[row, 25 - row] -= 20.
            z[row, 26 - row] -= 10.
            z[row - 1, 25 - row] -= 10.
    if bump:
        z[10, 24] += 400.       # the line's first step off the river climbs
    return z


def _run(z, operations):
    hyd = Hydrology(GRID, CFG, z, z > 0., np.full(z.shape, RAIN_MM),
                    np.full(z.shape, TEMPERATURE_C))
    configure_hydrology_feature_removals(GRID, hyd, operations)
    hyd.run()
    return hyd, apply_hydrology_feature_removals(GRID, hyd, operations)


def _river(hyd, cells):
    return hyd.is_river.reshape(-1)[cells]


def _dangling(hyd):
    """River cells whose channel runs on into excluded ground."""
    river = hyd.is_river.reshape(-1)
    excluded = np.asarray(getattr(hyd, "channel_exclusion_mask", np.zeros((H, W), bool))).reshape(-1)
    down = np.asarray(hyd.channel_downstream).reshape(-1)
    cells = np.flatnonzero(river & (down >= 0))
    return cells[excluded[down[cells]]]


def _audit(hyd):
    fields = hyd.export_fields() | dict(land=hyd.land, elevation=hyd.elev)
    return check_lake_routing(fields, build_hydrology_graph(hyd), radius_km=CFG.radius_km)


def test_old_course_points_are_their_own_cells_with_gaps_filled():
    diagonal = [[_lon(10 + step), _lat(4 + step)] for step in range(5)]
    assert [divmod(int(cell), W) for cell in course_cells(diagonal, W, H)] == [
        (4 + step, 10 + step) for step in range(5)]
    # Read on a coarser grid: the cells between two points far apart.
    coarse = course_cells([[_lon(10), _lat(4)], [_lon(16), _lat(4)]], W, H)
    assert [divmod(int(cell), W) for cell in coarse] == [(4, column) for column in range(10, 17)]
    assert course_cells([], W, H).size == 0


def test_replacing_the_old_course_dries_that_stretch_and_nothing_else():
    base, _ = _run(_terrain(), [])
    moved, (plain,) = _run(_terrain(), [LINE])
    hyd, (row,) = _run(_terrain(), [REPLACING])
    line = line_cells(LINE, W, H)
    assert _river(base, OLD).all() and _river(base, UPSTREAM).all()
    # The line takes the river's water either way; its old course goes dry
    # only when the line replaces it.
    assert _river(moved, line).all() and _river(hyd, line).all()
    assert not _river(hyd, OLD).any()
    assert _river(hyd, UPSTREAM).all() and _river(hyd, DOWNSTREAM).all()
    assert plain["status"] == row["status"] == "applied"
    assert "replaced" not in plain
    assert row["replaced"] == {
        "status": "dry", "cells": len(OLD), "dry_cells": len(OLD), "river_cells": 0,
        "fed_by": {"line": 0, "lake": 0, "river": 0}, "side_cells": 1,
        "dry_discharge_max_m3s": row["replaced"]["dry_discharge_max_m3s"], "lakes": [],
        "points": row["replaced"]["points"], "moved_cells": 0}
    assert course_cells(row["replaced"]["points"], W, H).tolist() == OLD
    # Discharge is counted once: the dry bed keeps only its valley's own
    # water, and replacing changes no water anywhere, only where channels are.
    q = hyd.discharge_mean_m3s.reshape(-1)
    np.testing.assert_array_equal(q, moved.discharge_mean_m3s.reshape(-1))
    assert q[OLD[0]] < base.discharge_mean_m3s.reshape(-1)[OLD[0]] / 3
    assert row["replaced"]["dry_discharge_max_m3s"] == pytest.approx(float(q[OLD].max()), abs=1e-3)
    assert row["mouth"]["discharge_mean_m3s"] == pytest.approx(float(q[line[-1]]), rel=1e-6)
    # Only the old course (where the valley's own water still made a channel
    # after the line took the river) and one channel that water started
    # right beside it changed.
    changed = np.flatnonzero(moved.is_river.reshape(-1) != hyd.is_river.reshape(-1))
    still = {cell for cell in OLD if moved.is_river.reshape(-1)[cell]}
    assert still and still <= set(changed.tolist())
    assert len(changed) == len(still) + row["replaced"]["side_cells"]
    assert not _dangling(hyd).size
    assert _audit(hyd).status == "pass"


def test_a_tributary_keeps_the_old_course_below_where_it_joins():
    hyd, (row,) = _run(_terrain(tributary=True), [REPLACING])
    # The old course runs through the tributary's mouth at (8, 16), as the
    # tool reads it off this ground, not along the straight row stored.
    course = [9 * W + column for column in range(24, 16, -1)] + [8 * W + 16] + OLD[OLD.index(9 * W + 15):]
    assert course_cells(row["replaced"]["points"], W, H).tolist() == course
    assert row["replaced"]["moved_cells"] == 1
    river = _river(hyd, course)
    joins = course.index(8 * W + 16)
    assert not river[:joins].any() and river[joins:].all()
    assert row["replaced"]["status"] == "partial"
    assert row["replaced"]["fed_by"]["river"] >= 1
    assert row["replaced"]["dry_cells"] == joins
    assert not _dangling(hyd).size


def test_where_the_water_cannot_leave_along_the_line_the_old_course_stays():
    moved, _ = _run(_terrain(bump=True), [LINE])
    hyd, (row,) = _run(_terrain(bump=True), [REPLACING])
    assert row["blocked"]["climbs"] == 1
    # The river runs on by the ground's own route, which leaves the old bed
    # for two cells and comes back: every channel stays as it was.
    np.testing.assert_array_equal(hyd.is_river, moved.is_river)
    # Read again on this ground, the old course is that route, all river.
    assert row["replaced"]["moved_cells"] == 2
    assert row["replaced"]["status"] == "kept" and row["replaced"]["side_cells"] == 0
    assert row["replaced"]["fed_by"]["line"] == 1
    assert row["replaced"]["dry_cells"] == 0
    assert not _dangling(hyd).size


def test_without_replaces_the_old_course_is_back():
    # Editing the line without the choice, or deleting it, is the record
    # without ``replaces``: nothing of the old course is excluded.
    hyd, (row,) = _run(_terrain(), [REPLACING])
    restored, (plain,) = _run(_terrain(), [LINE])
    excluded = np.asarray(getattr(restored, "channel_exclusion_mask", np.zeros((H, W), bool)))
    assert not excluded.reshape(-1)[OLD].any()
    assert _river(restored, OLD).sum() > _river(hyd, OLD).sum() == 0
    base, _ = _run(_terrain(), [])
    unchanged, _ = _run(_terrain(), [dict(REPLACING, enabled=False)])
    for key, value in base.export_fields().items():
        np.testing.assert_array_equal(value, unchanged.export_fields()[key], err_msg=key)


def test_another_line_on_the_old_course_loses_its_routing_there():
    along = {"id": "edit_course_line_0002", "domain": "hydrology", "action": "draw",
             "feature_type": "river",
             "points": [[_lon(30), _lat(9)], [_lon(16), _lat(9)], [_lon(2), _lat(9)]]}
    plain = inclusion_mask([along, LINE], W, H).reshape(-1)
    mask = inclusion_mask([along, REPLACING], W, H).reshape(-1)
    assert plain[OLD].all() and not mask[OLD].any()
    assert mask[line_cells(LINE, W, H)].all()
    assert mask[UPSTREAM].all() and mask[DOWNSTREAM[1:]].all()


def test_the_tool_reads_the_old_course_off_the_saved_reaches(tmp_path):
    hyd, _ = _run(_terrain(), [])
    graph = build_hydrology_graph(hyd)
    land = np.asarray(hyd.land, dtype=bool)
    flow = np.asarray(hyd.discharge_mean_m3s, dtype=float)
    course = old_course(str(tmp_path), graph, line_cells(LINE, W, H), land, flow)
    assert course["ends"] == "rejoins" and course["cells"] == len(OLD)
    assert course_cells(course["points"], W, H).tolist() == OLD
    assert (course["leaves"], course["meets"]) == (
        {"lon": _lon(25), "lat": _lat(9)}, {"lon": _lon(8), "lat": _lat(9)})
    assert course["message"] == "This line leaves the river and rejoins it 16 cells further down."
    # A line from the river to the sea is a new mouth: the old lower course
    # to the sea is the stretch.
    mouth = dict(LINE, points=[[_lon(25), _lat(9)], [_lon(21), _lat(13)], [_lon(0), _lat(13)]])
    course = old_course(str(tmp_path), graph, line_cells(mouth, W, H), land, flow)
    assert course["ends"] == "sea"
    assert course_cells(course["points"], W, H).tolist() == [9 * W + c for c in range(24, 0, -1)]
    # A tributary that ends on the river replaces nothing.
    tributary = dict(LINE, points=[[_lon(20), _lat(3)], [_lon(16), _lat(9)]])
    assert old_course(str(tmp_path), graph, line_cells(tributary, W, H), land, flow) is None


def test_a_river_one_cell_off_its_line_is_no_course_to_replace(tmp_path):
    """A line stepping diagonally around one river cell leaves the river for
    that one cell only: grid rounding, not a course. Two cells off is one."""
    hyd, _ = _run(_terrain(), [])
    graph = build_hydrology_graph(hyd)
    land = np.asarray(hyd.land, dtype=bool)
    flow = np.asarray(hyd.discharge_mean_m3s, dtype=float)
    # Off the river at column 24 only.
    corner = dict(LINE, points=[[_lon(28), _lat(9)], [_lon(24.6), _lat(9)], [_lon(24), _lat(10)],
                                [_lon(23.4), _lat(9)], [_lon(18), _lat(9)]])
    assert [cell for cell in line_cells(corner, W, H) if cell // W != 9] == [10 * W + 24]
    assert old_course(str(tmp_path), graph, line_cells(corner, W, H), land, flow) is None
    # Off it at columns 25 and 24.
    bend = dict(LINE, points=[[_lon(28), _lat(9)], [_lon(25), _lat(9)], [_lon(24), _lat(10)],
                              [_lon(23), _lat(9)], [_lon(18), _lat(9)]])
    course = old_course(str(tmp_path), graph, line_cells(bend, W, H), land, flow)
    assert course["ends"] == "rejoins" and course["cells"] == 2


def test_a_lake_on_the_old_course_is_reported_and_its_overflow_kept():
    z = _terrain()
    z[9, 16] -= 60.             # a hollow on the old course, full to overflowing
    moved, _ = _run(z, [LINE])
    hyd, (row,) = _run(z, [REPLACING])
    old = row["replaced"]
    # The lake stays, filled by its own valley now; it still overflows, and
    # the channel from its outlet stays a river.
    assert hyd.water[9, 16] and hyd.is_river[9, 15]
    (lake,) = old["lakes"]
    assert (lake["lon"], lake["lat"], lake["overflows"]) == (_lon(16), _lat(9), True)
    assert lake["outflow_m3s"] > 0.
    # Without the river the lake now lets out along the next row to the sea:
    # that is the old course on this ground, kept a river by the lake.
    course = course_cells(old["points"], W, H).tolist()
    assert course[:9] == OLD[:9] and course[-1] == 8 * W + 1
    assert old["fed_by"]["lake"] == 1 and old["cells"] == len(course) - 1
    assert old["dry_cells"] == OLD.index(9 * W + 16)
    assert not _river(hyd, OLD[:OLD.index(9 * W + 16)]).any()
    assert _river(hyd, course[OLD.index(9 * W + 16) + 1:]).all()
    np.testing.assert_array_equal(hyd.discharge_mean_m3s, moved.discharge_mean_m3s)
    assert not _dangling(hyd).size
    assert _audit(hyd).status == "pass"


def test_a_course_a_sculpt_moved_is_read_again_not_reused():
    """The stored course is where the river ran when the line was drawn; a
    sculpt since that sends the old valley's water another way moves it."""
    z = _terrain()
    z[8:10, 17:21] += 150.      # a rise over the old bed: its water goes round
    hyd, (row,) = _run(z, [REPLACING])
    old = row["replaced"]
    course = course_cells(old["points"], W, H)
    stale = [cell for cell in OLD if cell not in set(course.tolist())]
    assert old["moved_cells"] > 0 and stale
    # The stretch the water takes now goes dry. The stored cells it left are
    # not part of it: at most a channel the valley's own water started
    # beside the new course is dried with it, so none ends in a dry bed.
    excluded = np.asarray(getattr(hyd, "channel_exclusion_mask", np.zeros((H, W), bool))).reshape(-1)
    assert excluded[stale].sum() <= old["side_cells"] < len(stale)
    moved = [cell for cell in course.tolist() if cell not in set(OLD)]
    assert moved and not _river(hyd, moved).any()
    assert old["dry_cells"] >= len(moved)


def test_carving_the_new_line_does_not_leave_the_old_course_unmatched():
    """When valley erosion lowers the drawn line below the old bed right at
    the departure cell, ground routing along the line follows the carved line;
    the old valley beside it must still be traced and retired, never unmatched."""
    z = _terrain()
    # Carve a deep valley along the drawn line so every departure candidate on
    # the line drains straight down the line on the rebuilt ground.
    for cell in line_cells(LINE, W, H):
        r, c = divmod(int(cell), W)
        z[r, c] -= 120.0
    hyd, (row,) = _run(z, [REPLACING])
    old = row["replaced"]
    assert old["status"] in {"dry", "partial", "kept"}
    assert old["cells"] > 0
    assert not _river(hyd, course_cells(old["points"], W, H)).any()
    assert not _dangling(hyd).size

    assert not _dangling(hyd).size
    assert _audit(hyd).status == "pass"
