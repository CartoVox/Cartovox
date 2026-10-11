"""A drawn region can ask for a strait, a lowland, or a coast kept as it is."""

from __future__ import annotations

import numpy as np

from world.override import apply_elevation_nudges
from world.region_briefs import explain, read_description, region_mask, terrain_operations
from world.sphere import Grid


def _grid():
    return Grid(180, 90, 6371.0)


def _land(grid, height=600.0):
    """A continent between 30°S and 30°N, sea elsewhere."""
    elevation = np.where(np.abs(grid.lat2d_deg) < 30.0, height, -3000.0)
    return elevation.astype(np.float64)


def _apply(grid, elevation, brief):
    operations = terrain_operations([dict(brief, enabled=True)])
    assert operations, brief
    return apply_elevation_nudges(grid, elevation, operations), operations


def test_a_strait_drawn_as_a_rectangle_is_sea_along_its_whole_length():
    grid = _grid()
    elevation = _land(grid)
    # A long north-south box across the continent's full width and beyond.
    brief = {"id": "s", "shape": "rect", "lat": 0.0, "lon": 20.0,
             "lat_span_deg": 70.0, "lon_span_deg": 6.0, "text": "a strait"}
    after, operations = _apply(grid, elevation, brief)
    assert operations[0]["mode"] == "stroke" and operations[0]["tool"] == "sea"
    axis = (np.abs(grid.lon2d_deg - 20.0) <= 1.0) & (np.abs(grid.lat2d_deg) < 30.0)
    assert axis.any()
    assert (after[axis] < 0.0).all()
    # Nothing outside the drawn box moved, and the old sea is no deeper.
    inside = region_mask(grid, brief)
    assert np.array_equal(after[~inside], elevation[~inside])
    assert (after >= np.minimum(elevation, -200.0) - 1e-9).all()


def test_a_circle_strait_follows_the_direction_the_words_give():
    grid = _grid()
    elevation = _land(grid)
    brief = {"id": "s", "shape": "circle", "lat": 0.0, "lon": 60.0,
             "radius_km": 1500.0, "text": "a strait running east to west"}
    after, operations = _apply(grid, elevation, brief)
    path = operations[0]["path"]
    assert len(path) > 2 and all(abs(point["lat"]) < 0.5 for point in path)
    assert path[0]["lon"] < 60.0 < path[-1]["lon"]
    along = (np.abs(grid.lat2d_deg) <= 1.0) & (np.abs(grid.lon2d_deg - 60.0) <= 8.0)
    across = (np.abs(grid.lon2d_deg - 60.0) <= 1.0) & (np.abs(grid.lat2d_deg - 10.0) <= 1.0)
    assert (after[along] < 0.0).all()
    assert (after[across] > 0.0).all()


def test_a_strait_on_a_circle_without_a_direction_says_what_it_did():
    reading = read_description("a strait")
    brief = {"shape": "circle", "radius_km": 300.0}
    assert "round sound" in explain(reading, brief)
    assert "round sound" not in explain(reading, {"shape": "rect"})
    assert "round sound" not in explain(read_description("a strait north to south"), brief)


def test_a_lowland_comes_down_but_stays_land_and_leaves_the_sea_alone():
    grid = _grid()
    elevation = _land(grid, 1400.0)
    brief = {"id": "l", "shape": "circle", "lat": 28.0, "lon": -40.0,
             "radius_km": 900.0, "text": "reserve a lowland here"}
    after, operations = _apply(grid, elevation, brief)
    assert operations[0]["tool"] == "flatten"
    inside = region_mask(grid, brief)
    land = elevation > 0.0
    assert (after[inside & land] > 0.0).all()
    centre = inside & land & (np.abs(grid.lat2d_deg - 28.0) <= 1.5) \
        & (np.abs(grid.lon2d_deg + 40.0) <= 1.5)
    assert centre.any() and (after[centre] < 400.0).all()
    assert np.array_equal(after[~land], elevation[~land])


def test_kept_ground_survives_a_later_edit_over_it():
    grid = _grid()
    elevation = _land(grid)
    kept = {"id": "k", "shape": "rect", "lat": 29.0, "lon": 0.0,
            "lat_span_deg": 4.0, "lon_span_deg": 40.0,
            "text": "protect this coastline", "enabled": True}
    protections = terrain_operations([kept])
    assert len(protections) > 1
    assert all(op["mode"] == "protect" and op["protection_scope"] == "terrain"
               for op in protections)
    flood = {"id": "flood", "lat": 29.0, "lon": 0.0, "radius_km": 2500.0,
             "mode": "delta", "delta_m": -2000.0, "strength": 1.0}
    after = apply_elevation_nudges(grid, elevation, protections + [flood])
    covered = np.zeros(elevation.shape, dtype=bool)
    from world.terrain_protection import sculpt_protection_mask
    for op in protections:
        covered |= sculpt_protection_mask(grid, op)
    assert np.array_equal(after[covered], elevation[covered])
    assert (after[~covered] != elevation[~covered]).any()
    # The row of discs covers the middle of the drawn box.
    middle = (np.abs(grid.lat2d_deg - 29.0) <= 1.0) & (np.abs(grid.lon2d_deg) <= 15.0)
    assert covered[middle].all()


def test_a_fortress_that_protects_a_pass_keeps_no_ground():
    reading = read_description("a fortress to protect the pass")
    assert reading["terrain"] == ""
    assert "protect" in reading["unread"]
    assert terrain_operations([{"shape": "circle", "lat": 0, "lon": 0,
                                "radius_km": 100, "text": "a fortress to protect the pass"}]) == []


def test_directions_are_only_read_for_a_strait():
    desert = read_description("a desert running north to south")
    assert desert["bearing_deg"] is None
    assert "north" in desert["unread"]
    strait = read_description("sea channel, north-south")
    assert strait["terrain"] == "strait" and strait["bearing_deg"] == 0.0
    assert strait["unread"] == []


def test_a_second_phrase_for_the_same_instruction_is_not_reported_unread():
    reading = read_description("Don’t touch this, keep it as it is")
    assert reading["terrain"] == "protect"
    assert reading["unread"] == []
