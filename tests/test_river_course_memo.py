"""River courses an earlier build drew are taken back only where they would be drawn again.

A local rebuild changes the ground near its edit; every reach whose ground
did not change keeps the course the last build drew, to the bit, and every
other is drawn (world/river_course.py ``CourseMemo``).
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from world import river_course as rc
from world.config import CONFIG
from world.hydrology import Hydrology
from world.reference_worlds import cone
from world.sphere import Grid

CFG = replace(CONFIG, width=65, height=33, erosion_passes=0, river_threshold_km2=1.0,
              river_convergence_min=0.0, channel_meander_scale=0.7)


def _routed(elevation, land, memo=None):
    model = Hydrology(Grid(65, 33, CFG.radius_km), CFG, elevation, land,
                      np.full(elevation.shape, 1000.0), np.full(elevation.shape, 15.0))
    model.course_memo = memo
    return model.run()


def _courses(model):
    return [(np.asarray(reach["path"]).tolist(), reach["geometry_xy"],
             reach.get("geometry_terrain_fallback_legs")) for reach in model.river_reaches]


def _same(first, second):
    assert len(first) == len(second)
    for (path_a, course_a, legs_a), (path_b, course_b, legs_b) in zip(first, second):
        assert path_a == path_b
        assert legs_a == legs_b
        assert course_a.dtype == course_b.dtype and np.array_equal(course_a, course_b)


def test_unchanged_ground_takes_back_every_course_and_an_edit_draws_only_its_own(tmp_path):
    fields = cone(65, 33).fields
    elevation, land = fields["elevation"], fields["land"]
    drawn = _courses(_routed(elevation, land))
    first = rc.CourseMemo()
    _same(_courses(_routed(elevation, land, first)), drawn)
    assert first.recalled == 0 and first.found
    path = tmp_path / rc.COURSE_MEMO
    first.save(str(path))

    again = rc.CourseMemo(rc.CourseMemo.read(str(path)))
    _same(_courses(_routed(elevation, land, again)), drawn)
    assert again.recalled + again.lines_recalled == len(first.found)
    assert again.recalled == len(drawn) and again.lines_recalled

    # A hill on one flank: the reaches beside it are drawn on the new
    # ground, the rest are taken back, and all of them are what drawing
    # every reach on that ground gives.
    edited = np.asarray(elevation, dtype=np.float64).copy()
    edited[20:24, 44:48] += 400.0
    fresh = _courses(_routed(edited, land))
    partly = rc.CourseMemo(rc.CourseMemo.read(str(path)))
    _same(_courses(_routed(edited, land, partly)), fresh)
    assert 0 < partly.recalled < len(fresh)
    assert 0 < partly.lines_recalled < again.lines_recalled


def test_another_drawing_setting_or_a_damaged_memo_draws_every_course(tmp_path):
    fields = cone(65, 33).fields
    elevation, land = fields["elevation"], fields["land"]
    first = rc.CourseMemo()
    _routed(elevation, land, first)
    path = tmp_path / rc.COURSE_MEMO
    first.save(str(path))
    saved = rc.CourseMemo.read(str(path))
    saved["identity"] = saved["identity"].replace("0.7", "0.8")
    other = rc.CourseMemo(saved)
    _routed(elevation, land, other)
    assert other.recalled == other.lines_recalled == 0
    path.write_bytes(b"not a memo")
    assert rc.CourseMemo.read(str(path)) is None


def test_a_course_reads_no_ground_beyond_its_box():
    """The box the memo checks bounds every point a course is drawn at."""
    fields = cone(65, 33).fields
    model = _routed(fields["elevation"], fields["land"])
    margin = rc.course_reach_cells(CFG.channel_meander_scale) - 2
    width = 65
    for reach in model.river_reaches:
        course = np.asarray(reach["geometry_xy"])
        rows, columns = np.divmod(np.asarray(reach["path"], dtype=np.int64), width)
        assert course[:, 1].min() >= rows.min() - margin
        assert course[:, 1].max() <= rows.max() + 1 + margin
        x = rc._unwrap(columns, width)
        across = np.mod(course[:, 0] - (np.floor(x.min()) - margin), width)
        assert across.max() <= np.ceil(x.max()) - np.floor(x.min()) + 2 * margin + 1
