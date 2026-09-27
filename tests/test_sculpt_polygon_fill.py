"""Straight lines and filled polygons in the Sculptor (a tester's floating
city needed straight walls and platforms with corners).

A filled polygon is a painted stroke whose points are a shape's corners
(``fill: "polygon"``): the brush acts, at full weight and with a hard edge,
on exactly the cells a drawn kept area keeps. A straight line needs nothing
new from the engines: it is a stroke whose points run along the line.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.sculpt_stroke import describe_stroke, stroke_mask, validate_stroke
from world.sphere import Grid
from world.terrain_protection import polygon_mask, protection_polygon

ROOT = Path(__file__).resolve().parents[1]
SQUARE = [{"lat": 10, "lon": 10}, {"lat": 10, "lon": 30},
          {"lat": -10, "lon": 30}, {"lat": -10, "lon": 10}]


def _flat(height=0.0):
    grid = Grid(180, 90, 6371.0)
    return grid, np.full((grid.h, grid.w), height)


def _fill(tool, **extra):
    return {"mode": "stroke", "tool": tool, "fill": "polygon", "path": SQUARE,
            "radius_km": 200, "strength": 1.0, "delta_m": 500, **extra}


def test_a_raised_polygon_is_a_flat_topped_block_with_a_hard_edge():
    grid, flat = _flat(100.0)
    out = apply_elevation_nudges(grid, flat.copy(), [_fill("raise")])
    inside = polygon_mask(grid, protection_polygon({"polygon": SQUARE}))
    assert inside.sum() > 50
    assert np.allclose(out[inside], 600.0)          # every inside cell, the full height
    assert np.allclose(out[~inside], 100.0)         # nothing outside moves


def test_flatten_levels_the_polygon_to_its_target_and_stops_at_the_edge():
    grid = Grid(180, 90, 6371.0)
    rough = 800.0 + 300.0 * np.sin(grid.lon2d * 7) * np.cos(grid.lat2d * 5)
    out = apply_elevation_nudges(grid, rough.copy(), [_fill("flatten", target_m=1500)])
    inside = stroke_mask(grid, _fill("flatten", target_m=1500))
    assert np.allclose(out[inside], 1500.0)
    assert np.array_equal(out[~inside], rough[~inside])


def test_affect_land_keeps_the_sea_inside_the_polygon():
    grid, field = _flat(200.0)
    field[:, :] = np.where(grid.lon2d > np.radians(20), -300.0, 200.0)
    out = apply_elevation_nudges(grid, field.copy(), [_fill("raise", affect="land")])
    assert (out == -300.0).sum() == (field == -300.0).sum()


def test_a_cliff_is_refused_as_a_polygon_and_bad_shapes_are_named():
    with pytest.raises(ValueError, match="cliff rises along a line"):
        validate_stroke(_fill("cliff"))
    with pytest.raises(ValueError, match="A filled polygon needs 3"):
        validate_stroke(_fill("raise", path=SQUARE[:2]))
    with pytest.raises(ValueError, match="line or a filled polygon"):
        validate_stroke(_fill("raise", fill="ring"))
    around = [{"lat": 60, "lon": lon} for lon in (-170, -50, 70, 170)]
    with pytest.raises(ValueError, match="A filled polygon cannot go all the way round a pole"):
        validate_stroke(_fill("raise", path=around))


def test_a_polygon_reads_as_a_polygon_in_lists():
    assert describe_stroke(_fill("raise"), 6371.0) == "raise · polygon, 4 corners · 200 km brush"


def test_woodland_fills_the_polygon_and_moves_no_ground():
    from world.sculpt_stroke import woodland_from_strokes
    grid, flat = _flat(300.0)
    field = woodland_from_strokes(grid, [_fill("forest")])
    inside = polygon_mask(grid, protection_polygon({"polygon": SQUARE}))
    assert np.allclose(field[inside], 2.0) and np.allclose(field[~inside], 1.0)
    assert np.array_equal(apply_elevation_nudges(grid, flat.copy(), [_fill("forest")]), flat)


def test_the_local_rebuild_footprint_of_a_polygon_is_the_polygon():
    from world.local_regeneration import _mask_for_operation
    grid = Grid(180, 90, 6371.0)
    mask, evidence, exact = _mask_for_operation("", grid, _fill("raise"))
    assert exact and np.array_equal(mask, polygon_mask(grid, protection_polygon({"polygon": SQUARE})))


def test_the_sculptor_offers_straight_lines_and_polygons():
    html = (ROOT / "web" / "index.html").read_text()
    editor = (ROOT / "web" / "editor.js").read_text()
    assert 'data-sculpt-control="stroke-shape" hidden' in html
    for value in ("freehand", "line", "polygon"):
        assert f'<option value="{value}">' in html
    for piece in ("beginStraightLine(", "finishStraightLine()", "fillPolygon(gesture)",
                  "fill: 'polygon'", "snapAngle("):
        assert piece in editor
