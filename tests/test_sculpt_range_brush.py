"""A drawn range is one landform: peaks where clicked, saddles between them."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.range_brush import (
    RANGE_MAX_NODES, crest_fields, range_delta, range_length_km, range_mask,
    validate_range_path)
from world.sculpt_preview import calculate_delta, preview_world
from world.sculpt_review import review_world
from world.sphere import Grid
from tests.test_sculpt_preview import _world


PLANET_KM = 6371.0


def grid(width: int = 720, height: int = 360) -> Grid:
    return Grid(width, height, PLANET_KM)


def crest(**overrides):
    operation = {
        "id": "edit_range_test", "mode": "range", "radius_km": 180,
        "delta_m": 2400, "roughness": 0.45, "lat": 10.0, "lon": -20.0,
        "path": [{"lat": 10.0, "lon": -20.0}, {"lat": 18.0, "lon": -8.0},
                 {"lat": 26.0, "lon": 2.0}],
    }
    operation.update(overrides)
    return operation


def sample(field: np.ndarray, lat: float, lon: float) -> float:
    height, width = field.shape
    row = int(round((90.0 - lat) / 180.0 * height - 0.5))
    column = int(round((lon + 180.0) / 360.0 * width - 0.5))
    return float(field[row % height, column % width])


def test_summits_land_on_the_clicked_points_and_saddles_fall_between():
    world = grid()
    changed = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest()])
    peaks = [sample(changed, 10.0, -20.0), sample(changed, 18.0, -8.0),
             sample(changed, 26.0, 2.0)]
    saddles = [sample(changed, 14.0, -14.0), sample(changed, 22.0, -3.0)]
    assert min(peaks) > max(saddles), "a clicked peak must stand above its saddles"
    # The crest varies, but every clicked peak still reads as a summit of the
    # height that was asked for rather than a fraction of it.
    assert all(1600 < peak < 3200 for peak in peaks)
    assert all(saddle > 600 for saddle in saddles), "a saddle is not a gap"


def test_a_peak_given_its_own_height_stands_above_the_rest():
    world = grid()
    plain = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest()])
    raised = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest(
        path=[{"lat": 10.0, "lon": -20.0}, {"lat": 18.0, "lon": -8.0},
              {"lat": 26.0, "lon": 2.0, "height_m": 3800}])])
    assert sample(raised, 26.0, 2.0) > sample(plain, 26.0, 2.0) + 800
    # ...and the peaks it was not asked about are untouched.
    assert sample(raised, 10.0, -20.0) == pytest.approx(
        sample(plain, 10.0, -20.0), abs=1e-9)


def test_the_flank_falls_away_across_the_crest():
    world = grid()
    operation = crest(path=[{"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 20.0}])
    changed = apply_elevation_nudges(
        world, np.zeros((world.h, world.w)), [operation])
    on_crest = sample(changed, 0.0, 10.0)
    degrees = 180.0 / math.pi / PLANET_KM
    near = sample(changed, 100.0 * degrees, 10.0)
    far = sample(changed, 400.0 * degrees, 10.0)
    assert on_crest > near > far
    assert far < on_crest * 0.05, "the outer falloff must actually run out"


def test_a_carved_course_lowers_the_same_shape():
    world = grid()
    changed = apply_elevation_nudges(world, np.zeros((world.h, world.w)),
                                     [crest(delta_m=-900)])
    assert sample(changed, 10.0, -20.0) < -500
    assert changed.max() <= 0.0


def test_the_crest_crosses_the_seam_and_the_pole_without_a_break():
    world = grid()
    seam = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest(
        lat=-5.0, lon=172.0,
        path=[{"lat": -5.0, "lon": 172.0}, {"lat": 2.0, "lon": 179.0},
              {"lat": 9.0, "lon": -173.0}])])
    assert sample(seam, 2.0, 179.0) > 1500
    assert sample(seam, 9.0, -173.0) > 1500
    polar = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest(
        lat=80.0, lon=0.0,
        path=[{"lat": 80.0, "lon": 0.0}, {"lat": 86.0, "lon": 90.0},
              {"lat": 80.0, "lon": 180.0}])])
    assert sample(polar, 86.0, 90.0) > 1500


def test_the_same_record_always_draws_the_same_range():
    world = grid()
    first = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest()])
    second = apply_elevation_nudges(world, np.zeros((world.h, world.w)), [crest()])
    assert np.array_equal(first, second)
    # Reversing the clicks is a different landform, not a rounding difference.
    reversed_path = apply_elevation_nudges(
        world, np.zeros((world.h, world.w)),
        [crest(path=list(reversed(crest()["path"])), lat=26.0, lon=2.0)])
    assert not np.array_equal(first, reversed_path)


def test_a_range_cannot_be_drawn_from_an_unusable_record():
    world = grid()
    for bad, message in [
        ({"path": [{"lat": 0, "lon": 0}]}, "at least two peaks"),
        ({"path": [{"lat": 0, "lon": 0}, {"lat": 0, "lon": 0}]},
         "different places"),
        ({"path": "north to south"}, "list of peaks"),
        ({"path": [{"lat": 0, "lon": 0}, {"lat": 95, "lon": 0}]},
         "not a point on the planet"),
        ({"path": [{"lat": 0, "lon": 0}, {"lon": 4}]}, "latitude and longitude"),
        ({"radius_km": 4}, "half-width of 10–800 km"),
        ({"path": [{"lat": 0, "lon": 0}] * (RANGE_MAX_NODES + 1)},
         f"limited to {RANGE_MAX_NODES} peaks"),
    ]:
        with pytest.raises(ValueError, match=message):
            apply_elevation_nudges(
                world, np.zeros((world.h, world.w)), [crest(**bad)])


def test_a_protected_area_holds_its_ground_against_a_drawn_range():
    world = grid()
    protect = {"mode": "protect", "lat": 18.0, "lon": -8.0, "radius_km": 300}
    changed = apply_elevation_nudges(
        world, np.zeros((world.h, world.w)), [protect, crest()])
    assert sample(changed, 18.0, -8.0) == pytest.approx(0.0, abs=1e-9)
    assert sample(changed, 10.0, -20.0) > 1500


def test_the_measured_corridor_follows_the_whole_run():
    world = grid()
    operation = crest()
    corridor = range_mask(world, operation)
    assert corridor[np.unravel_index(0, corridor.shape)] == False  # noqa: E712
    for lat, lon in [(10.0, -20.0), (18.0, -8.0), (26.0, 2.0), (14.0, -14.0)]:
        assert sample(corridor.astype(float), lat, lon) == 1.0
    assert sample(corridor.astype(float), -40.0, 100.0) == 0.0
    distance, amplitude, width = crest_fields(world, operation)
    assert width.min() >= 180 * 0.7 and width.max() <= 180 * 1.3
    assert amplitude[corridor].max() > 0
    assert range_length_km(operation, PLANET_KM) == pytest.approx(2930, abs=40)


def test_a_range_is_previewed_and_reported_like_any_other_edit(tmp_path):
    world = _world(tmp_path)
    operation = crest(radius_km=600, delta_m=1500, lat=8.0, lon=176.0,
                      path=[{"lat": 8.0, "lon": 176.0},
                            {"lat": 2.0, "lon": -174.0}])
    result = preview_world(str(world), world.name, [operation])
    assert result["summary"]["affected_cells"] > 0
    assert result["summary"]["raised_cells"] > 0
    assert result["overlay"] and result["terrain_preview"]
    _, _, delta = calculate_delta(str(world), [operation])
    assert float(np.abs(delta).max()) > 500

    review = review_world(str(world), world.name,
                          {"elevation_nudges": [operation]}, "append", "r0003")
    boundary = review["local_regeneration"]
    assert boundary["requested_footprint"]["cells"] > 0
    assert "drawn range corridor" in json.dumps(boundary)
    assert review["terrain"]["summary"]["affected_cells"] > 0


def test_an_unusable_range_is_refused_before_the_terrain_pass(tmp_path):
    world = _world(tmp_path)
    with pytest.raises(ValueError, match="Terrain edit 1"):
        calculate_delta(str(world), [crest(path=[{"lat": 1.0, "lon": 2.0}])])


def test_validation_accepts_the_record_the_browser_sends():
    nodes = validate_range_path(crest(
        path=[{"lat": 1.0, "lon": 2.0}, {"lat": 3.0, "lon": 4.0,
                                         "height_m": 2100}]))
    assert nodes == [(1.0, 2.0, None), (3.0, 4.0, 2100.0)]
    mask, change = range_delta(grid(180, 90), crest())
    assert mask.sum() == change.size > 0
