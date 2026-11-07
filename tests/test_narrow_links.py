"""What joins on the world joins on every finer map: a strait one or two
parent cells wide stays open water, and a land bridge that narrow stays
land (world/regional_coasts.py narrow_links; continent tiles, region steps,
child maps and the HD region keep them;
docs/scientific-evidence/narrow-links-2026-11-07)."""

from __future__ import annotations

import cv2
import numpy as np

from world import downscale as ds
from world import regional_coasts as coasts
from world.regional_refinement_geometry import _neighbourhood

FACTOR = 8


def _strait():
    """Two coasts with a one-cell strait between them (column 2, rows 1-3)
    joining an open sea north and south."""
    land = np.zeros((5, 5), dtype=bool)
    land[1:4, :2] = True
    land[1:4, 3:] = True
    return land


def _labels(mask):
    _n, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
    return labels


def _centre(row, col):
    return row * FACTOR + FACTOR // 2, col * FACTOR + FACTOR // 2


def test_narrow_pairs_are_the_one_and_two_cell_straits_and_bridges():
    land = _strait()
    east, south = coasts.narrow_pairs(land, reach=1)
    # The strait's cells pair north to south, and into the seas either end.
    assert south[1, 2] and south[2, 2] and south[0, 2] and south[3, 2]
    # An open coast has no narrow pair: the sea north of it is wide.
    assert not east[0, 0] and not south[0, 0]
    # A strait two cells wide is narrow within two cells, not one.
    wide = np.zeros((5, 7), dtype=bool)
    wide[1:4, :2] = wide[1:4, 4:] = True
    assert not coasts.narrow_pairs(wide, reach=1)[1][2, 2]
    assert coasts.narrow_pairs(wide, reach=2)[1][2, 2]
    # A one-cell bridge across a sea.
    bridge = np.zeros((5, 7), dtype=bool)
    bridge[:, :2] = bridge[:, 5:] = True
    bridge[2, 2:5] = True
    east, _south = coasts.narrow_pairs(bridge, reach=1)
    assert east[2, 1] and east[2, 2] and east[2, 3] and east[2, 4]
    # Columns wrap when asked: the pair across the seam is found.
    seam = np.roll(bridge, 3, axis=1)
    east, _south = coasts.narrow_pairs(seam, reach=1, wrap=True)
    assert east[2, 6]
    east, _south = coasts.narrow_pairs(seam, reach=1, wrap=False)
    assert not east[2, 6]


def test_a_link_is_a_band_between_centres_on_its_own_two_cells():
    land = _strait()
    sea, kept_land = coasts.block_links(land, FACTOR)
    rows, cols = np.indices(sea.shape)
    parent_land = land[rows // FACTOR, cols // FACTOR]
    # The sea band is on parent sea only, and at least three fine cells wide
    # (four where the fine cells' centres straddle the parent's).
    assert not (sea & parent_land).any() and not (kept_land & ~parent_land).any()
    strait = sea[FACTOR:4 * FACTOR, 2 * FACTOR:3 * FACTOR]
    assert set(strait.sum(axis=1).tolist()) == {4}
    # It runs from the northern sea cell's centre to the southern's.
    labels = _labels(sea)
    north, south = (FACTOR // 2, 2 * FACTOR + FACTOR // 2), (4 * FACTOR + FACTOR // 2 - 1,
                                                           2 * FACTOR + FACTOR // 2)
    assert labels[north] == labels[south] != 0


def _settled(z, target, land, links):
    keep_land = ds._expand(_neighbourhood(land, np.min), FACTOR).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(land, np.max), FACTOR).astype(bool)
    held = np.zeros(z.shape, dtype=bool)
    out, _report = coasts.settle(z, target, FACTOR, keep_land=keep_land, keep_sea=keep_sea,
                                 held=held, sea_level=0.0, shaped=None, coarse_land=land,
                                 links=links)
    return out


def test_a_strait_the_fine_coast_closed_is_opened_and_its_means_kept():
    land = _strait()
    target = np.where(land, 400.0, -300.0)
    rng = np.random.default_rng(5)
    z = ds._expand(target, FACTOR).astype(float) + rng.normal(0.0, 20.0, (40, 40))
    # A fine ridge of land across the middle of the strait: 8 of the cell's
    # 64 fine cells, under the sea cell's ceiling, with open sea both ends.
    wall = 2 * FACTOR + 4
    z[wall, 2 * FACTOR:3 * FACTOR] = 900.0
    closed = _settled(z, target, land, None)
    links = coasts.block_links(land, FACTOR)
    opened = _settled(z, target, land, links)
    north, south = _centre(1, 2), _centre(3, 2)
    shut = _labels(closed <= 0.0)
    assert shut[north] != shut[south], "the test's wall must close the strait unaided"
    joined = _labels(opened <= 0.0)
    assert joined[north] == joined[south] != 0
    # Every parent cell's mean is still the parent's, and its land the parent's.
    means = ds._block_mean(opened, FACTOR)
    assert np.abs(means - target).max() < 1e-6
    share = ds._block_mean((opened > 0.0).astype(float), FACTOR)
    assert np.array_equal(share > 0.5, land)
    # Land bridges: the land beside the strait stays one piece either side.
    ground = _labels(opened > 0.0)
    assert ground[_centre(1, 0)] == ground[_centre(3, 0)] != 0
    assert ground[_centre(1, 4)] == ground[_centre(3, 4)] != 0


def test_a_bridge_the_fine_coast_cut_is_kept_whole():
    land = np.zeros((5, 7), dtype=bool)
    land[:, :2] = land[:, 5:] = True
    land[2, 2:5] = True
    target = np.where(land, 300.0, -300.0)
    z = ds._expand(target, FACTOR).astype(float)
    # A fine channel across the bridge's middle cell, 8 of its 64 cells.
    z[2 * FACTOR:3 * FACTOR, 3 * FACTOR + 4] = -900.0
    west, east = _centre(2, 1), _centre(2, 5)
    cut = _labels(_settled(z, target, land, None) > 0.0)
    assert cut[west] != cut[east], "the test's channel must cut the bridge unaided"
    kept = _labels(_settled(z, target, land, coasts.block_links(land, FACTOR)) > 0.0)
    assert kept[west] == kept[east] != 0


def test_no_narrow_pair_no_links():
    land = np.zeros((9, 9), dtype=bool)
    land[2:7, 2:7] = True
    assert coasts.block_links(land, FACTOR) is None
