"""Terrace passes on stepped imports and in the ordinary sculpt history."""
import shutil

import numpy as np
import pytest

from world.override import apply_elevation_nudges, get_world_overrides, save_world_overrides
from world.sculpt_stroke import stroke_mask
from world.sphere import Grid


def _staircase():
    # Four cells per tread, a two-tread-wide summit and a shore on both sides.
    profile = np.repeat([-800., -1., 0., 200., 400., 600., 800., 1000., 1000.,
                         800., 600., 400., 200., 0., -1., -800.], 4)
    grid = Grid(profile.size, profile.size // 2, 6371)
    return grid, np.broadcast_to(profile, (grid.h, grid.w)).copy()


def _pass(tool, **options):
    return {"mode": "stroke", "tool": tool, "fill": "whole", **options}


def test_deterrace_reconstructs_ramps_and_keeps_the_peaks_and_coast():
    grid, before = _staircase()
    after = apply_elevation_nudges(grid, before, [_pass("deterrace")])
    row = grid.h // 2
    np.testing.assert_allclose(np.diff(after[row, 16:28]), 50)
    np.testing.assert_allclose(np.diff(after[row, 36:48]), -50)
    coast_and_peaks = (before <= 200) | (before == before.max())
    np.testing.assert_array_equal(before[coast_and_peaks], after[coast_and_peaks])
    np.testing.assert_array_equal(before > 0, after > 0)


@pytest.mark.parametrize("tool", ["deterrace", "reterrace"])
def test_terrace_brush_changes_only_its_footprint(tool):
    grid, before = _staircase()
    if tool == "reterrace":
        before += 83.0
    brush = {"mode": "stroke", "tool": tool, "radius_km": 1400, "step_m": 250,
             "path": [{"lat": -12, "lon": -60}, {"lat": 12, "lon": -60}]}
    after = apply_elevation_nudges(grid, before, [brush])
    inside = stroke_mask(grid, brush)
    assert np.any(after[inside] != before[inside])
    assert after[~inside].tobytes() == before[~inside].tobytes()


def test_reterrace_step_height_and_softness():
    grid = Grid(360, 180, 6371)
    before = np.broadcast_to(np.arange(-180, 180), (grid.h, grid.w)).astype(float)
    hard, soft, ramps = (apply_elevation_nudges(
        grid, before, [_pass("reterrace", step_m=40, softness=setting)])
        for setting in [0, 0.5, 1])
    np.testing.assert_array_equal(np.diff(np.unique(hard)), 40)
    np.testing.assert_array_equal(hard[0, 196:200], [0, 0, 0, 0])
    assert np.all(np.diff(soft[0, 196:200]) > 0)
    assert np.count_nonzero(np.diff(soft[0]) == 0) < np.count_nonzero(np.diff(hard[0]) == 0)
    assert ramps.tobytes() == before.tobytes()


def test_terrace_history_round_trips_and_can_be_removed(tmp_path):
    grid, before = _staircase()
    rows = [_pass("reterrace", id="edit_reterrace", step_m=175, softness=0.1),
            _pass("deterrace", id="edit_deterrace")]
    save_world_overrides(str(tmp_path), {"elevation_nudges": rows})
    reopened = get_world_overrides(str(tmp_path))["elevation_nudges"]
    assert len(reopened) == 2
    for expected, record in zip(rows, reopened):
        assert {key: record[key] for key in expected} == expected
    expected = apply_elevation_nudges(grid, before, rows)
    after_save = apply_elevation_nudges(grid, before, reopened)
    after_undo = apply_elevation_nudges(grid, before, reopened[:1])
    assert after_save.tobytes() == expected.tobytes()
    assert after_undo.tobytes() == apply_elevation_nudges(grid, before, rows[:1]).tobytes()
    assert after_undo.tobytes() != after_save.tobytes()
    save_world_overrides(str(tmp_path), {"elevation_nudges": []})
    assert apply_elevation_nudges(
        grid, before, get_world_overrides(str(tmp_path))["elevation_nudges"]
    ).tobytes() == before.tobytes()


def test_unused_tools_leave_the_saved_terrace_brush_byte_identical():
    grid, before = _staircase()
    legacy = dict(mode="stroke", tool="terrace", strength=1, hardness=1, step_m=170,
                  path=[{"lat": 0, "lon": -60}], radius_km=1500)
    # The published Terrace curve defined from the old arithmetic.
    level = before / 170
    floor = np.floor(level)
    riser = np.clip(((level - floor) - 0.8) / 0.2, 0, 1)
    target = (floor + riser * riser * (3 - 2 * riser)) * 170
    from world.sculpt_stroke import stroke_weights, validate_stroke
    weights, first, last = stroke_weights(grid, validate_stroke(legacy))
    expected = before.copy()
    expected[first:last + 1] += (target[first:last + 1] - before[first:last + 1]) * weights
    assert apply_elevation_nudges(grid, before, [legacy]).tobytes() == expected.tobytes()


@pytest.mark.skipif(not shutil.which("node"), reason="requires the browser engine")
@pytest.mark.parametrize("whole", [False, True])
def test_terrace_operations_match_the_browser_across_the_longitude_seam(whole):
    from tests.test_sculpt_engine_parity import _browser

    grid, before = _staircase()
    before = np.roll(before + 23.0, grid.w // 2 - 21, axis=1)
    scope = {"fill": "whole"} if whole else {
        "radius_km": 1400, "path": [{"lat": -18, "lon": 179}, {"lat": 18, "lon": -179}]}
    rows = [{"mode": "stroke", "tool": tool, **scope, **settings}
            for tool, settings in [("reterrace", {"step_m": 130, "softness": 0.35}),
                                   ("deterrace", {})]]
    for count in (1, 2):
        expected = apply_elevation_nudges(grid, before, rows[:count])
        assert not np.array_equal(expected, before)
        np.testing.assert_allclose(_browser(grid, before, rows[:count]), expected, atol=1e-8)
