"""Where borrowed relief gathers inside a coastline mask.

A silhouette import has no heights; CartoVox rescales the tectonic seed's
relief inside it. The interview lets the author say whether that relief
should gather along the coasts, deep inland, or stay low. What these
tests defend: the default placement is a no-op byte for byte, the coast
distance is a plain flood that wraps east to west, and each placement
moves the relief where it says.
"""

import numpy as np

from world.terrain_import import (coast_distance_cells, place_relief,
                                  RELIEF_PLACEMENTS)


def _island(h=60, w=120, radius=22):
    yy, xx = np.mgrid[0:h, 0:w]
    return (xx - 60) ** 2 + (yy - 30) ** 2 < radius ** 2


def test_coast_distance_counts_cells_from_the_shore_and_wraps():
    land = _island()
    distance = coast_distance_cells(land, limit=50)
    assert distance[~land].max() == 0
    assert distance[land].min() == 1
    # The centre of a 22-cell island is about 22 cells from the shore.
    assert 19 <= distance[30, 60] <= 22
    # A belt of land the full height of the sheet with one gap of water:
    # the only coast is the gap, and the seam is no coast at all.
    belt = np.ones((10, 40), bool)
    belt[:, 30:35] = False
    wrapped = coast_distance_cells(belt, limit=50)
    assert wrapped[4, 35] == 1 and wrapped[4, 29] == 1
    assert wrapped[4, 39] == 5
    assert wrapped[4, 0] == 6          # reached across the seam, not 30 cells round
    assert wrapped[4, 12] == 18        # the far side of the belt, from either end
    assert wrapped[0, 12] == wrapped[9, 12] == 18   # the poles are no coast either


def test_tectonic_placement_returns_the_shape_untouched():
    land = _island()
    rng = np.random.default_rng(1)
    shape = rng.random(land.shape)
    out, report = place_relief(shape, land, "tectonic", km_per_cell=50.0)
    assert report == {"placement": "tectonic"}
    assert np.array_equal(out, shape)


def test_each_placement_moves_the_relief_where_it_says():
    land = _island()
    shape = np.full(land.shape, 0.5)
    distance = coast_distance_cells(land, limit=50) * 50.0
    near = land & (distance <= 300)
    deep = land & (distance >= 800)
    coastal, report = place_relief(shape, land, "coastal", km_per_cell=50.0)
    assert report["belt_peak_km"] == 250.0
    assert coastal[near].mean() > coastal[deep].mean()
    interior, report = place_relief(shape, land, "interior", km_per_cell=50.0)
    assert report["interior_reach_km"] == 1200.0
    assert interior[deep].mean() > interior[near].mean()
    lowland, report = place_relief(shape, land, "lowland", km_per_cell=50.0)
    assert report["scale"] < 0.5
    assert np.allclose(lowland[land], 0.5 * report["scale"])
    for out in (coastal, interior, lowland):
        assert np.array_equal(out[~land], shape[~land])
        assert out.min() >= 0.0 and out.max() <= 1.0


def test_unknown_placements_are_refused():
    land = _island()
    try:
        place_relief(np.zeros(land.shape), land, "sideways", km_per_cell=50.0)
    except ValueError as exc:
        assert "terrain_relief_placement" in str(exc)
    else:
        raise AssertionError("an unknown placement must not pass silently")
    assert "tectonic" in RELIEF_PLACEMENTS
