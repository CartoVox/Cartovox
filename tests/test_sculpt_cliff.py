"""The Cliff brush: one side of a drawn line rises, with a scarp at the line.

A tester asked for cliffs in the Sculptor. Terrace was the only tool that
made a step, and it steps whatever slope is already there. A cliff is
authored: the author draws where the edge runs, and the ground on one side
of that line rises by the cliff's height -- sharp at the line, easing back to
nothing at the brush radius -- while the other side is left exactly as it was.
"""
from __future__ import annotations

import numpy as np
import pytest

from world.sculpt_stroke import (
    apply_stroke, cliff_face_km, describe_stroke, stroke_mask, validate_stroke,
)
from world.sphere import Grid


def _grid():
    return Grid(360, 180, 6371.0)


def _cliff(**extra):
    """An eastward line along the equator: its left-hand side is north."""
    op = {"mode": "stroke", "tool": "cliff", "radius_km": 600, "delta_m": 300,
          "hardness": 0.35,
          "path": [{"lat": 0, "lon": -20}, {"lat": 0, "lon": 20}]}
    op.update(extra)
    return op


def _column(field, lon=0.5):
    """Heights down one meridian, north to south, with the row latitudes."""
    grid = _grid()
    col = int((lon + 180.0) / 360.0 * grid.w)
    lats = 90.0 - (np.arange(grid.h) + 0.5) * 180.0 / grid.h
    return lats, field[:, col]


def test_the_left_side_rises_by_the_height_and_the_right_side_is_untouched():
    grid = _grid()
    base = np.full((grid.h, grid.w), 50.0)
    out = base.copy()
    apply_stroke(grid, out, _cliff())
    lats, column = _column(out)
    north = column[(lats > 0.0) & (lats < 2.0)]
    south = column[lats < 0.0]
    assert np.allclose(north, 350.0), "the top of the cliff is the full height"
    assert np.array_equal(south, np.full_like(south, 50.0)), "the low side is untouched"
    # Behind the edge the tableland eases back to the old ground by the
    # brush radius, so it reads as a plateau that ends in a cliff.
    tableland = column[(lats > 0.0) & (lats < 6.0)]
    assert np.all(np.diff(tableland[::-1]) <= 1e-9)
    assert column[lats > 6.0].max() == pytest.approx(50.0)


def test_the_face_is_a_scarp_not_a_slope():
    """The whole height is gained across the line within about two cells."""
    grid = _grid()
    out = np.zeros((grid.h, grid.w))
    apply_stroke(grid, out, _cliff())
    lats, column = _column(out)
    below = column[np.argmax(lats < 0.0)]        # first cell south of the line
    above = column[np.argmax(lats < 0.0) - 1]    # first cell north of it
    assert above - below >= 0.98 * 300.0
    assert cliff_face_km(grid, 600.0) == pytest.approx(np.pi * 6371.0 / grid.h)


def test_flip_raises_the_right_hand_side_instead():
    grid = _grid()
    left = np.zeros((grid.h, grid.w))
    right = np.zeros((grid.h, grid.w))
    apply_stroke(grid, left, _cliff())
    apply_stroke(grid, right, _cliff(side="right"))
    # The right-hand cliff is the left-hand one mirrored over the line.
    assert np.allclose(right, left[::-1, :], atol=1e-9)
    assert right[_column(right)[0] < 0.0].max() == pytest.approx(300.0)
    assert left[_column(left)[0] < 0.0].max() == 0.0


def test_the_side_follows_the_drawing_direction_not_the_compass():
    grid = _grid()
    westward = np.zeros((grid.h, grid.w))
    apply_stroke(grid, westward, _cliff(
        path=[{"lat": 0, "lon": 20}, {"lat": 0, "lon": -20}]))
    lats, column = _column(westward)
    assert column[lats < 0.0].max() == pytest.approx(300.0), "left of westward is south"
    assert column[lats > 0.0].max() == 0.0


def test_a_slow_hand_and_a_quick_one_raise_the_same_cliff():
    """Weights combine by maximum within a stroke: the segments a slow hand
    reports over the same line overlap at every node without doubling."""
    grid = _grid()
    quick = np.zeros((grid.h, grid.w))
    slow = np.zeros((grid.h, grid.w))
    apply_stroke(grid, quick, _cliff())
    apply_stroke(grid, slow, _cliff(path=[
        {"lat": 0, "lon": lon} for lon in range(-20, 21, 2)]))
    # The capsule locates a cell's foot on a segment through its 3-D chord,
    # so a 40-degree leg and twenty 2-degree legs disagree by a few metres
    # in the easing zone (Raise does the same); the face and the top agree.
    assert np.allclose(slow, quick, atol=5.0)
    lats, column = _column(slow)
    assert np.allclose(column[(lats > 0.0) & (lats < 2.0)], 300.0)
    assert slow.max() == pytest.approx(300.0)


def test_a_corner_does_not_spill_the_cliff_onto_the_low_side():
    """Each segment's end reaches half a disc past it; at a corner that disc
    lies on the other segment's low side, and the nearest segment must win."""
    grid = _grid()
    out = np.zeros((grid.h, grid.w))
    # East along the equator, then north: a left turn. Left of the path is
    # the inside of the L (north of the first leg, west of the second).
    apply_stroke(grid, out, _cliff(path=[
        {"lat": 0, "lon": -30}, {"lat": 0, "lon": 0}, {"lat": 30, "lon": 0}]))
    lats = 90.0 - (np.arange(grid.h) + 0.5) * 180.0 / grid.h
    lons = -180.0 + (np.arange(grid.w) + 0.5) * 360.0 / grid.w
    lat2d, lon2d = np.meshgrid(lats, lons, indexing="ij")
    # Within the flat third of the brush (hardness 0.35 of 600 km).
    inside = (lat2d > 0.4) & (lat2d < 1.6) & (lon2d < -0.4) & (lon2d > -1.6)
    east_of_second_leg = (lat2d > 2.0) & (lat2d < 20.0) & (lon2d > 0.5) & (lon2d < 4.0)
    south_of_first_leg = (lat2d < -0.5) & (lat2d > -4.0) & (lon2d < -2.0) & (lon2d > -20.0)
    assert out[inside].min() > 290.0
    assert out[east_of_second_leg].max() == 0.0
    assert out[south_of_first_leg].max() == 0.0


def test_the_filters_and_the_kept_coastline_hold():
    grid = _grid()
    lats = 90.0 - (np.arange(grid.h) + 0.5) * 180.0 / grid.h
    # Sea north of 3 degrees, land below it: the cliff's raised side crosses
    # the shore.
    base = np.where(lats[:, None] > 3.0, -200.0, 100.0) * np.ones((1, grid.w))
    land_only = base.copy()
    apply_stroke(grid, land_only, _cliff(affect="land"))
    assert np.array_equal(land_only[lats > 3.0], base[lats > 3.0]), "sea untouched"
    assert land_only[(lats > 0.0) & (lats < 3.0)].max() == pytest.approx(400.0)

    crossing = base.copy()
    apply_stroke(grid, crossing, _cliff(delta_m=800))
    assert (crossing[lats > 3.0] > 0.0).any(), "an 800 m cliff lifts the shelf above the sea"
    kept = base.copy()
    apply_stroke(grid, kept, _cliff(delta_m=800, keep_coast=True))
    assert np.array_equal(kept > 0.0, base > 0.0), "keep the coastline: no cell changes side"
    assert kept[lats > 3.0].max() == pytest.approx(-1.0)


def test_the_mask_and_the_description_name_the_side():
    grid = _grid()
    left = stroke_mask(grid, _cliff())
    right = stroke_mask(grid, _cliff(side="right"))
    lats = 90.0 - (np.arange(grid.h) + 0.5) * 180.0 / grid.h
    assert left[lats < -1.0].sum() == 0 and right[lats > 1.0].sum() == 0
    assert left.sum() == right.sum() > 0
    assert describe_stroke(_cliff(), 6371.0).endswith("300 m, left side rises")
    assert describe_stroke(_cliff(side="right"), 6371.0).endswith("right side rises")
    assert validate_stroke(_cliff())["side"] == "left"
    with pytest.raises(ValueError, match="left or the right"):
        validate_stroke(_cliff(side="north"))


def test_a_single_dab_is_a_small_mesa_either_way():
    grid = _grid()
    dab = np.zeros((grid.h, grid.w))
    flipped = np.zeros((grid.h, grid.w))
    apply_stroke(grid, dab, _cliff(path=[{"lat": 20, "lon": 40}]))
    apply_stroke(grid, flipped, _cliff(path=[{"lat": 20, "lon": 40}], side="right"))
    assert dab.max() == pytest.approx(300.0) and np.array_equal(dab, flipped)
