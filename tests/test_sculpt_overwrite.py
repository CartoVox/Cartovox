"""Overwrite: new land replaces the ground instead of building on it.

A tester: "right now im having to do shit in 2 steps to replace land. i have
to like, sculpt it away then draw more land on top." With ``overwrite: true``
Paint land and Paint sea set the ground to their target both ways
(world/sculpt_stroke.OVERWRITE_TOOLS), and an island is exactly its own
heights inside its outline with old land round it cleared to the sea
(world/crisp_coasts.py). The browser's engine is held to the same numbers in
tests/test_sculpt_engine_parity.py.
"""
from __future__ import annotations

import numpy as np

from world.crisp_coasts import (SHELF_M, island_mask, overwrite_fade, overwrite_margin_km,
                                surrounding_sea_m)
from world.override import apply_elevation_nudges
from world.sphere import Grid


def _continent(width=360, height=180):
    """A high continent east of 0° longitude in a deep sea, mountains on it."""
    grid = Grid(width, height, 6371.0)
    lon = grid.lon2d_deg
    lat = grid.lat2d_deg
    land = (lon > 0.0) & (lon < 60.0) & (np.abs(lat) < 40.0)
    elevation = np.where(land, 1800.0 + 400.0 * np.sin(np.radians(lon * 6.0)), -3600.0)
    return grid, elevation.astype(np.float64), land


def _apply(grid, elevation, operations):
    return apply_elevation_nudges(grid, elevation.copy(), operations)


PAINT = {"mode": "stroke", "radius_km": 600, "hardness": 1.0, "strength": 1.0,
         "path": [{"lat": 0, "lon": 20}, {"lat": 0, "lon": 40}]}


def _core(grid, nodes, radius_km):
    """Cells well inside a stroke's flat core."""
    xyz = grid.xyz
    best = np.full((grid.h, grid.w), np.inf)
    for lat, lon in nodes:
        la, lo = np.radians(lat), np.radians(lon)
        centre = np.array([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])
        best = np.minimum(best, np.arccos(np.clip(xyz @ centre, -1, 1)) * grid.radius_km)
    return best < radius_km * 0.5


def test_paint_land_over_mountains_sets_the_ground_to_the_target():
    grid, elevation, _land = _continent()
    stroke = dict(PAINT, tool="land", target_m=150.0)
    core = _core(grid, [(0, 20), (0, 30), (0, 40)], 600)
    blended = _apply(grid, elevation, [stroke])
    # Without it the mountains stand: Paint land only ever raises.
    assert np.array_equal(blended[core], elevation[core])
    replaced = _apply(grid, elevation, [dict(stroke, overwrite=True)])
    assert np.allclose(replaced[core], 150.0)


def test_paint_sea_overwriting_raises_the_abyss_to_its_depth_too():
    grid, elevation, _land = _continent()
    stroke = dict(PAINT, tool="sea", target_m=-250.0,
                  path=[{"lat": 0, "lon": -60}, {"lat": 0, "lon": -40}])
    core = _core(grid, [(0, -60), (0, -50), (0, -40)], 600)
    assert np.array_equal(_apply(grid, elevation, [stroke])[core], elevation[core])
    assert np.allclose(_apply(grid, elevation, [dict(stroke, overwrite=True)])[core], -250.0)


def test_overwrite_off_is_the_old_ground_byte_for_byte():
    grid, elevation, _land = _continent()
    for record in (dict(PAINT, tool="land", target_m=150.0),
                   {"mode": "island", "lat": 0, "lon": 5, "radius_km": 800, "delta_m": 900},
                   {"mode": "island", "shape": "polygon", "lat": 0, "lon": 5, "radius_km": 900,
                    "delta_m": 900, "polygon": [{"lat": 8, "lon": -5}, {"lat": 8, "lon": 12},
                                                {"lat": -8, "lon": 12}, {"lat": -8, "lon": -5}]}):
        assert np.array_equal(_apply(grid, elevation, [record]),
                              _apply(grid, elevation, [dict(record, overwrite=False)]))


ISLAND = {"mode": "island", "shape": "polygon", "lat": 0.0, "lon": -6.0, "radius_km": 1100.0,
          "delta_m": 900.0, "polygon": [{"lat": 8, "lon": -14}, {"lat": 8, "lon": 2},
                                        {"lat": -8, "lon": 2}, {"lat": -8, "lon": -14}]}


def test_an_island_drawn_over_a_coast_replaces_the_old_coast():
    """The island straddles the continent's west coast at 0°. Blended, the
    continent's land runs on beside the new outline; overwriting, old land in
    the margin is sea and the island inside is its own dome, mountains gone."""
    grid, elevation, land = _continent()
    inside = island_mask(grid, ISLAND)
    margin = overwrite_margin_km(grid, ISLAND["radius_km"])
    # Old land just east of the outline, inside the margin's flat part.
    near = land & ~inside & (np.abs(grid.lat2d_deg) < 6.0) & (grid.lon2d_deg > 2.0) & (
        grid.lon2d_deg < 2.0 + 0.5 * margin / 111.2)
    assert near.any()
    blended = _apply(grid, elevation, [ISLAND])
    replaced = _apply(grid, elevation, [dict(ISLAND, overwrite=True)])
    assert (blended[near] > 0.0).all(), "blended, the old coast pokes out"
    assert (replaced[near] <= 0.0).all(), "overwriting, the old coast is sea"
    # Inside, the island's own heights: lower than the mountains it replaced.
    assert replaced[inside & land].max() < elevation[inside & land].min()
    assert (replaced[inside] > 0.0).all()
    # Beyond the margin nothing moved.
    far = land & (grid.lon2d_deg > 2.0 + 1.2 * margin / 111.2)
    assert np.array_equal(replaced[far], elevation[far])


def test_the_cleared_margin_fades_into_the_old_ground_without_a_cliff():
    grid, elevation, land = _continent(720, 360)
    replaced = _apply(grid, elevation, [dict(ISLAND, overwrite=True)])
    row = grid.h // 2
    margin_deg = overwrite_margin_km(grid, ISLAND["radius_km"]) / 111.19
    cols = np.nonzero(land[row] & (grid.lon_deg > 2.0) & (grid.lon_deg < 2.0 + margin_deg))[0]
    profile = replaced[row, cols]
    # No trench: the old land comes down to the shelf, never below it.
    assert profile.min() >= SHELF_M - 1e-6
    # Eastward from the outline it climbs back to the old land over cells
    # part way between, not in one step at the margin's edge.
    assert np.all(np.diff(profile) >= -1e-6)
    between = (profile > SHELF_M + 1.0) & (profile < elevation[row, cols] - 1.0)
    assert between.sum() >= 2


def test_islands_from_one_drawing_spare_each_other():
    grid, elevation, _land = _continent()
    first = dict(ISLAND, overwrite=True, overwrite_group="svg_a",
                 lon=-30.0, polygon=[{"lat": 6, "lon": -36}, {"lat": 6, "lon": -26},
                                     {"lat": -6, "lon": -26}, {"lat": -6, "lon": -36}])
    second = dict(first, lon=-20.0, polygon=[{"lat": 6, "lon": -25}, {"lat": 6, "lon": -15},
                                             {"lat": -6, "lon": -15}, {"lat": -6, "lon": -25}])
    together = _apply(grid, elevation, [first, second])
    assert (together[island_mask(grid, first)] > 0.0).all()
    apart = _apply(grid, elevation, [first, dict(second, overwrite_group="svg_b")])
    assert (apart[island_mask(grid, first)] <= 0.0).any(), "ungrouped, the second clears the first"


def test_a_round_island_overwriting_is_its_dome_exactly():
    grid, elevation, land = _continent()
    dome = {"mode": "island", "lat": 0.0, "lon": 2.0, "radius_km": 700.0, "delta_m": 900.0}
    replaced = _apply(grid, elevation, [dict(dome, overwrite=True)])
    xyz = grid.xyz
    centre = np.array([np.cos(0.0) * np.cos(np.radians(2.0)),
                       np.cos(0.0) * np.sin(np.radians(2.0)), 0.0])
    distance = np.arccos(np.clip(xyz @ centre, -1, 1)) * grid.radius_km
    falloff = np.exp(-0.5 * (distance / 350.0) ** 2)
    target = SHELF_M + (900.0 - SHELF_M) * falloff
    island = (distance < 1400.0) & (target > 0.0)
    assert np.allclose(replaced[island], target[island])
    # Old mountains in the inner footprint below the dome's coast are sea.
    cleared = land & (distance < 1050.0) & (target <= 0.0)
    assert cleared.any() and (replaced[cleared] <= 0.0).all()


def test_the_margin_helpers():
    assert surrounding_sea_m(np.array([500.0, 300.0])) == SHELF_M
    assert surrounding_sea_m(np.array([-100.0, -3000.0, -2000.0, 80.0])) == -2000.0
    fade = overwrite_fade(np.array([0.0, 0.6, 0.8, 1.0, 1.5]), 0.6)
    assert np.allclose(fade, [1.0, 1.0, 0.5, 0.0, 0.0])
