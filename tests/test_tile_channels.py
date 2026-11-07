"""Continent and region tiles draw their rivers in valleys that run downhill,
with each parent cell's mean height kept, and the world's lakes take the
fine ground below their level that is joined to them, short of the valley
below their outlet, behind a sill at their level
(docs/scientific-evidence/tile-channels-2026-10-29/)."""

import types

import numpy as np

from world.continent_hydrology import (RIVER_FLOOR_M, carve_channels, outlet_sills,
                                       world_lakes)
from world.region_steps import LevelCrop

FACTOR = 4
BLOCKS = (4, 4)


def _window(blocks=BLOCKS, factor=FACTOR):
    """A tile window on a plane: ``blocks`` parent cells of ``factor`` fine
    cells each way, read through a ``LevelCrop`` as a region's finer step."""
    shape = (blocks[0] * factor, blocks[1] * factor)
    return types.SimpleNamespace(
        factor=factor, coarse_shape=blocks, shape=shape, cell_km=1.0,
        frame=types.SimpleNamespace(radius_km=6000.0),
        lat=np.zeros(shape), lon=np.zeros(shape),
        coarse_lat=np.zeros(blocks), coarse_lon=np.zeros(blocks),
        reached=np.ones(shape, dtype=bool))


def _block_means(values, factor=FACTOR):
    h, w = values.shape
    return values.reshape(h // factor, factor, w // factor, factor).mean(axis=(1, 3))


def _river_across_a_sill():
    """Ground falling east to the sea in the last column, with a 40 m ridge
    across it at column 8; a river along row 6 crosses the ridge."""
    window = _window()
    h, w = window.shape
    cols = np.indices((h, w))[1]
    z = 100.0 - 5.0 * cols + np.where(cols == 8, 40.0, 0.0)
    land = cols < w - 1
    rivers = np.zeros((h, w), dtype=bool)
    rivers[6, : w - 1] = True
    receiver = np.full((h, w), -1, dtype=np.int64)
    receiver[6, : w - 1] = 6 * w + np.arange(1, w)
    water = np.where(land, np.nan, 0.0)
    crop = LevelCrop(window, {})
    return window, crop, z, land, rivers, receiver, water


def test_a_river_is_cut_downhill_through_a_sill_and_its_cells_keep_their_means():
    window, crop, z, land, rivers, receiver, water = _river_across_a_sill()
    carved = carve_channels(z, rivers, receiver, np.where(rivers, 1.0, 0.0), water, window, crop,
                            land)
    bed = carved[6, :-1]
    assert np.all(np.diff(bed) <= 1e-9), "the river climbs on the carved ground"
    # The ridge (100 m) is cut through at the level of the reach above it
    # (65 m, less its 1 m channel).
    assert carved[6, 8] <= 64.0 + 1e-9
    # Ground off the river only ever rises; each parent cell's mean holds.
    off = ~rivers
    assert np.all(carved[off] >= z[off] - 1e-9)
    assert np.allclose(_block_means(carved), _block_means(z), atol=1e-6)
    # The sea is not touched.
    assert np.array_equal(carved[:, -1], z[:, -1])


def test_a_channel_is_never_cut_below_the_water_beside_it():
    window, crop, z, land, rivers, receiver, water = _river_across_a_sill()
    # A lake at 60 m beside the river's cells at columns 6 and 7, whose
    # ground (70 m, 65 m) a 30 m channel would put far below it.
    lake = np.zeros(z.shape, dtype=bool)
    lake[7, 5:8] = True
    z = np.where(lake, 50.0, z)
    water = np.where(lake, 60.0, water)
    carved = carve_channels(z, rivers, receiver, np.where(rivers, 30.0, 0.0), water, window,
                            crop, land & ~lake)
    assert np.all(carved[6, 4:9] >= 60.0 + RIVER_FLOOR_M - 1e-9)
    assert np.all(np.diff(carved[6, :-1]) <= 1e-9)
    assert np.array_equal(carved[lake], z[lake])
    assert np.allclose(_block_means(carved), _block_means(z), atol=1e-6)


def test_a_lake_floods_the_ground_joined_to_it_below_its_level_and_no_other():
    window = _window()
    h, w = window.shape
    level = np.full(BLOCKS, np.nan)
    level[1, 1] = 10.0
    ids = np.full(BLOCKS, -1)
    ids[1, 1] = 3
    # The parent cells east of the lake drain west into it; the lake lets
    # its water out south, down a valley to the sea.
    receiver = np.full(BLOCKS, -1)
    receiver[1, 2] = 1 * BLOCKS[1] + 1
    receiver[1, 3] = 1 * BLOCKS[1] + 2
    receiver[1, 1] = 2 * BLOCKS[1] + 1
    receiver[2, 1] = 3 * BLOCKS[1] + 1
    crop = LevelCrop(window, {"_lake_level_m": level, "lake_id": ids,
                              "channel_receiver": receiver})
    z = np.full((h, w), 20.0)
    z[4:8, 4:8] = 0.0             # under the world's lake
    z[5, 5] = 15.0                # an island above its level
    z[6, 8:14] = 5.0              # a valley below its level, joined to it
    z[8:12, 6] = 5.0              # the outlet's valley, below its level too
    z[13, 2] = 2.0                # a hollow below its level, apart from it
    land = np.ones((h, w), dtype=bool)
    lake, lake_level, lake_id = world_lakes(window, crop, z, land)
    assert lake[4:8, 4:8].sum() == 15 and not lake[5, 5]
    assert lake[6, 8:12].all(), "ground below the lake's level beside it stays dry"
    # The valley's far end lies in the second parent cell east of the
    # lake's: a lake reaches no further than the ring of world cells round
    # its own (410dea6c3, a mountain lake no longer floods the lowland).
    assert not lake[6, 12:14].any(), "the lake reaches past the ring round its world cells"
    assert not lake[8:12, 6].any(), "the lake drowns the valley below its outlet"
    assert not lake[13, 2], "a separate hollow is a basin of its own"
    assert lake.sum() == 15 + 4
    assert np.all(lake_level[lake] == 10.0) and np.all(lake_id[lake] == 3)
    assert np.all(lake_id[~lake] == -1)


def test_a_lake_stands_behind_a_sill_at_its_level_and_its_river_leaves_over_it():
    window = _window()
    h, w = window.shape
    level = np.full(BLOCKS, np.nan)
    level[1, 1] = 10.0
    ids = np.full(BLOCKS, -1)
    ids[1, 1] = 3
    # The lake lets its water out south, down a valley.
    receiver = np.full(BLOCKS, -1)
    receiver[1, 1] = 2 * BLOCKS[1] + 1
    receiver[2, 1] = 3 * BLOCKS[1] + 1
    crop = LevelCrop(window, {"_lake_level_m": level, "lake_id": ids,
                              "channel_receiver": receiver})
    z = np.full((h, w), 20.0)
    z[4:8, 4:8] = 0.0
    z[8:, 6] = np.linspace(5.0, 1.5, h - 8)     # the outlet's valley, below the level
    land = np.ones((h, w), dtype=bool)
    lake, lake_level, lake_id = world_lakes(window, crop, z, land)
    sill = outlet_sills(window, crop, z, land, lake, lake_level, lake_id)
    assert np.isfinite(sill).sum() == 1 and sill[8, 6] == 10.0
    rivers = np.zeros((h, w), dtype=bool)
    rivers[8:, 6] = True
    receivers = np.full((h, w), -1, dtype=np.int64)
    receivers[8:h - 1, 6] = np.arange(9, h) * w + 6
    water = np.where(lake, lake_level, np.nan)
    carved = carve_channels(z, rivers, receivers, np.where(rivers, 1.0, 0.0), water, window,
                            crop, land & ~lake, sill=sill)
    # The river leaves over the sill at the lake's level, then falls.
    assert carved[8, 6] >= 10.0
    assert np.all(np.diff(carved[8:, 6]) <= 1e-9)
    # The parent cells keep their means; the shore stands above the lake.
    assert np.allclose(_block_means(carved), _block_means(z), atol=1e-6)
    rows, cols = np.indices((h, w))
    shore = ~lake & (rows >= 3) & (rows <= 8) & (cols >= 3) & (cols <= 8)
    assert np.all(carved[shore] >= 10.0 - 1.0)
    assert np.array_equal(carved[lake], z[lake])
