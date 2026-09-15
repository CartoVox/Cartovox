"""Land leaves CartoVox as a coastline, not as a staircase.

The export used to be one axis-aligned rectangle per run of wet cells: 8,899 of
them for a single saved world, every one accurate and the set of them useless.
These hold the properties that make the replacement a polygon a GIS can style:
it closes, it agrees with the mask it came from, lakes are holes, and islands
inside lakes are not.
"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.path import Path as PolygonPath

from world.coastline import land_feature, land_polygons
from world.terrain_interchange import land_features


def _rasterise(polygons, shape):
    """Fill the exported rings back onto a grid, to compare with the mask."""
    height, width = shape
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    grid_x, grid_y = np.meshgrid(lon, lat)
    points = np.column_stack([grid_x.ravel(), grid_y.ravel()])
    filled = np.zeros(height * width, dtype=bool)
    for rings in polygons:
        inside = PolygonPath(np.asarray(rings[0])).contains_points(points)
        for hole in rings[1:]:
            inside &= ~PolygonPath(np.asarray(hole)).contains_points(points)
        filled |= inside
    return filled.reshape(height, width)


def _continent_with_a_lake():
    land = np.zeros((40, 60), dtype=bool)
    land[5:35, 5:55] = True
    land[15:25, 20:40] = False
    return land


# --- shape ------------------------------------------------------------------

def test_a_lake_is_a_hole_rather_than_a_second_landmass():
    polygons = land_polygons(_continent_with_a_lake())
    assert len(polygons) == 1
    assert len(polygons[0]) == 2, "an exterior ring and one hole"


def test_an_island_in_a_lake_is_its_own_landmass_not_a_hole():
    """The case that breaks a naive interior sample: asked from its middle, a
    lake with an island in it answers "land"."""
    land = _continent_with_a_lake()
    land[19:21, 28:32] = True

    polygons = land_polygons(land)
    holes = [len(rings) - 1 for rings in polygons]
    assert len(polygons) == 2
    # The continent keeps the lake; the island carries no hole of its own.
    assert sorted(holes) == [0, 1]


def test_separate_landmasses_stay_separate():
    land = np.zeros((30, 40), dtype=bool)
    land[4:12, 4:12] = True
    land[18:26, 24:34] = True
    assert len(land_polygons(land)) == 2


def test_an_ocean_world_exports_no_land_at_all():
    assert land_polygons(np.zeros((20, 20), dtype=bool)) == []


def test_a_mask_that_is_not_a_grid_is_refused():
    with pytest.raises(ValueError):
        land_polygons(np.ones(10, dtype=bool))


# --- fidelity ---------------------------------------------------------------

def test_land_that_runs_off_the_grid_edge_is_not_cut_in_half():
    """The bug this pins cost 213,402 land cells on a Full world: a coast that
    reaches the edge leaves an open contour, and joining its ends with a
    straight line slices the continent."""
    land = np.zeros((30, 40), dtype=bool)
    land[0:15, 0:20] = True          # against the north and west edges
    land[20:30, 30:40] = True        # against the south and east edges

    filled = _rasterise(land_polygons(land), land.shape)
    agreement = float((filled == land).mean())
    assert agreement > 0.95, f"only {agreement:.1%} of cells survived the trip"


def test_the_exported_coast_agrees_with_the_mask_it_came_from():
    rng = np.random.default_rng(4471)
    land = rng.random((60, 90)) > 0.55
    # Blur into landmasses rather than noise, which is what a world looks like.
    for _ in range(3):
        land = (land.astype(int)
                + np.roll(land, 1, 0) + np.roll(land, -1, 0)
                + np.roll(land, 1, 1) + np.roll(land, -1, 1)) >= 3

    filled = _rasterise(land_polygons(land), land.shape)
    agreement = float((filled == land).mean())
    # Marching squares puts the line between cell centres, so the only cells
    # that may differ are on the coast itself.
    assert agreement > 0.97, f"{agreement:.2%}"


# --- the format itself ------------------------------------------------------

def test_rings_are_closed_and_wound_the_way_rfc_7946_asks():
    polygons = land_polygons(_continent_with_a_lake())

    def area(ring):
        points = np.asarray(ring, dtype=float)
        return float(np.sum(points[:-1, 0] * points[1:, 1]
                            - points[1:, 0] * points[:-1, 1]))

    for rings in polygons:
        for ring in rings:
            assert ring[0] == ring[-1], "every ring closes"
            assert len(ring) >= 4
        assert area(rings[0]) > 0, "exterior rings run counter-clockwise"
        for hole in rings[1:]:
            assert area(hole) < 0, "holes run clockwise"


def test_coordinates_stay_inside_the_world():
    for rings in land_polygons(_continent_with_a_lake()):
        for ring in rings:
            points = np.asarray(ring, dtype=float)
            assert np.all(np.abs(points[:, 0]) <= 180.0)
            assert np.all(np.abs(points[:, 1]) <= 90.0)


def test_the_feature_says_what_it_contains():
    feature = land_feature(_continent_with_a_lake())
    assert feature["geometry"]["type"] == "MultiPolygon"
    assert feature["properties"]["type"] == "Land"
    assert feature["properties"]["landmass_count"] == 1
    assert feature["properties"]["hole_count"] == 1


def test_the_interchange_export_uses_the_same_coastline():
    """`land_features` is what the drawn-canvas export calls; it must not go
    back to emitting rectangles."""
    feature = land_features(_continent_with_a_lake())
    assert feature["geometry"]["type"] == "MultiPolygon"
    assert feature["properties"]["landmass_count"] == 1
    coordinates = feature["geometry"]["coordinates"]
    # A staircase would be thousands of five-point boxes.
    assert len(coordinates) == 1
    assert len(coordinates[0][0]) > 8


def test_a_traced_coast_is_smaller_than_the_staircase_it_replaced():
    """Fewer bytes *and* more meaning: the rectangles cost 830 KB on a Full
    world where the coastline costs 396 KB."""
    import json

    land = _continent_with_a_lake()
    height, width = land.shape
    staircase = []
    for row in range(height):
        edges = np.diff(np.r_[False, land[row], False].astype(int))
        for left, right in zip(np.flatnonzero(edges == 1),
                               np.flatnonzero(edges == -1)):
            west, east = -180 + left / width * 360, -180 + right / width * 360
            north = 90 - row / height * 180
            south = 90 - (row + 1) / height * 180
            staircase.append([[[west, south], [east, south], [east, north],
                               [west, north], [west, south]]])

    traced = land_polygons(land)
    assert len(traced) < len(staircase)
    assert len(json.dumps(traced)) < len(json.dumps(staircase))
