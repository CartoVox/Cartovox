"""A stalled continental rift is a chain of half-grabens, not one trough.

East Africa's rift basins are 100-650 km long and 40-80 km wide, each a
block dropped on one side by its border fault, the side alternating across
the transfer zones between them (Rosendahl 1987; Ebinger 1989). What is
pinned (world/tectonics.py, ``rift_segments`` and ``Tectonics.stalled_grabens``):
segments of that length along every rift, a transfer zone's crest across
the whole rift between two of them, the deep side changing from one segment
to the next, a graben no wider than the block on any grid, and a cut that
never moves a coast or a rift sea.
"""
from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

from world import tectonics
from world.presets import get_preset_config
from world.sea_basins import land_mask
from world.sphere import Grid
from world.tectonics import RIFT, Tectonics, rift_segments

H, W = 360, 720
MEAN_KM = tectonics.RIFT_SEGMENT_KM / 44.0
SHARE = 0.45


def meridian_rift():
    """Two plates meeting on a meridian, rifting along 7,000 km of it."""
    grid = Grid(W, H, 6371.0)
    plate = np.where(np.arange(W)[None, :] < W // 2, 0, 1) * np.ones((H, 1), dtype=np.int32)
    rift = np.zeros((H, W), dtype=bool)
    rift[60:186, W // 2 - 1:W // 2 + 1] = True
    return grid, plate, rift


def test_a_rift_is_cut_into_earth_length_segments_whose_deep_side_alternates():
    grid, plate, rift = meridian_rift()
    along, number, deep = rift_segments(grid, rift, plate, MEAN_KM, SHARE, seed=7)
    rows = np.arange(60, 186)
    column = rows * W + W // 2
    segments = number[column]
    assert (number[~rift.ravel()] == -1).all()
    # Numbered in order from one tip to the other.
    steps = np.diff(segments)
    assert (steps >= 0).all() or (steps <= 0).all()
    ids = np.unique(segments)
    assert len(ids) >= 15
    lengths = np.array([(segments == k).sum() for k in ids]) * grid.dlat_km
    low, high = tectonics.RIFT_SEGMENT_SPREAD
    # At least a landform's four cells at 55 km; within a row of the drawn
    # length; the last takes the remainder.
    shortest = max(low * MEAN_KM, tectonics.CELLS_PER_LANDFORM * grid.dlat_km)
    assert (lengths[:-1] >= shortest - grid.dlat_km).all()
    assert (lengths[:-1] <= high * MEAN_KM + grid.dlat_km).all()
    assert lengths[-1] <= high * MEAN_KM + shortest + grid.dlat_km
    # East Africa's basins: 100 to 650 km.
    assert 100.0 <= lengths.min() and lengths[:-1].max() <= 650.0
    # Both rows of the boundary carry the same segments, cut within a row of
    # each other, and each segment one deep side.
    other = number[column - 1]
    np.testing.assert_array_equal(np.unique(other), ids)
    assert (np.abs(other - segments) <= 1).all()
    for k in ids:
        assert len(np.unique(deep[column][segments == k])) == 1
        assert np.unique(deep[column - 1][other == k]).tolist() == [deep[column][segments == k][0]]
    sides = [int(deep[column][segments == k][0]) for k in ids]
    assert set(sides) == {0, 1}
    assert all(a != b for a, b in zip(sides, sides[1:]))


def test_a_transfer_zone_crest_crosses_the_rift_between_two_grabens():
    grid, plate, rift = meridian_rift()
    along, number, _deep = rift_segments(grid, rift, plate, MEAN_KM, SHARE, seed=7)
    rows = np.arange(60, 186)
    for offset in (-1, 0):
        column = rows * W + W // 2 + offset
        segments = number[column]
        cuts = np.flatnonzero(np.diff(segments)) + 1
        for cut in cuts:
            # The crest: no graben at the cut, on both rows.
            assert along[column[cut - 1:cut + 1]].min() == 0.0
    # Every segment holds a graben, and most of them reach full depth: a
    # 55 km cell draws a crest and the floor's rise to it over two cells.
    both = np.concatenate([rows * W + W // 2 - 1, rows * W + W // 2])
    deepest = [along[both][number[both] == k].max() for k in np.unique(number[both])]
    assert min(deepest) > 0.5
    assert np.mean(np.isclose(deepest, 1.0)) > 0.5
    # The rift's own tips are not transfer zones.
    assert along[60 * W + W // 2] == pytest.approx(1.0)


def test_the_cut_never_moves_a_coast():
    grid = Grid(40, 20, 600.0)
    elevation = np.full((20, 40), 300.0)
    elevation[:, :5] = -500.0
    change = np.zeros((20, 40))
    # A graben floor dropped below the waterline beside the sea, one inland
    # that the sea cannot reach, and one inland so large it would read as
    # an inland sea.
    change[8:12, 5:9] = -900.0
    change[10, 20:23] = -900.0
    change[2:8, 26:38] = -900.0
    model = SimpleNamespace(grid=grid, graben_m=change)
    cut = Tectonics.cut_grabens(model, elevation, 0.0)
    assert model.graben_m is None
    np.testing.assert_array_equal(land_mask(grid, cut), land_mask(grid, elevation))
    np.testing.assert_array_equal(cut[8:12, 5:9], elevation[8:12, 5:9])
    assert (cut[10, 20:23] == -600.0).all()
    np.testing.assert_array_equal(cut[2:8, 26:38], elevation[2:8, 26:38])
    np.testing.assert_array_equal(cut[:, :5], elevation[:, :5])


@pytest.fixture(scope="module")
def rifted():
    cfg = dataclasses.replace(get_preset_config("rifted"), seed=3, width=W, height=H)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    opened = {}
    cut_grabens = tec.cut_grabens

    def record(elev, level):
        opened["land"] = land_mask(grid, elev - level)
        return cut_grabens(elev, level)
    tec.cut_grabens = record
    tec.run()
    return grid, tec, opened["land"]


def test_a_rifted_world_cuts_its_grabens_on_land_and_leaves_the_coasts(rifted):
    grid, tec, opened_land = rifted
    np.testing.assert_array_equal(tec.land, opened_land)
    graben = tec.rift_graben
    assert graben.shape == tec.land.shape and (graben >= 0).sum() > 100
    # One block on one side: at 55 km a cell, the graben is one cell from
    # the boundary, on the segment's deep side only.
    near = tectonics.jump_flood_distance(grid, tec.btype == RIFT)[0]
    assert float(near[graben >= 0].max()) < tectonics.RIFT_GRABEN_WIDTH_KM
    # Each half-graben lies on one plate, but where a third plate meets the rift.
    segments = np.unique(graben[graben >= 0])
    one_side = [len(np.unique(tec.plate_id[graben == k])) == 1 for k in segments]
    assert np.mean(one_side) > 0.9
    # A chain: the land's rifts hold many separate grabens.
    assert len(np.unique(graben[(graben >= 0) & tec.land])) >= 20
