"""A finer step's own coast (world/regional_coasts.py ``free_shore``): it
leaves the step above's cell edges where the ground moves it, keeps the step
above's land over each 3 x 3 of its cells, and joins its islands and straits
as the step above does, at every factor a continent or region step uses."""

import cv2
import numpy as np
import pytest

from world import regional_coasts as coasts


def _labels(mask):
    return cv2.connectedComponents(np.asarray(mask, dtype=np.uint8), connectivity=4)


def _joined_as_above(land, shore, factor):
    """Each of the step above's islands (and seas) is one on the finer step,
    and no two are one."""
    up = np.repeat(np.repeat(land, factor, 0), factor, 1)
    for kind in (True, False):
        count_above, above = _labels(land == kind)
        count_fine, fine = _labels(shore == kind)
        assert count_fine == count_above
        above_up = np.repeat(np.repeat(above, factor, 0), factor, 1)
        both = (up == kind) & (shore == kind)
        pairs = set(zip(above_up[both].tolist(), fine[both].tolist()))
        assert len({a for a, _ in pairs}) == count_above - 1
        assert len(pairs) == count_above - 1


@pytest.mark.parametrize("factor", [2, 4, 8])
def test_islands_and_straits_join_as_the_step_above(factor):
    rng = np.random.default_rng(factor)
    for _trial in range(4):
        # Noise: lone cells, one-cell straits and bridges, and saddles
        # (land corner to corner) everywhere.
        land = rng.random((24, 24)) < 0.5
        land[:3] = land[-3:] = land[:, :3] = land[:, -3:] = False
        wander = rng.uniform(-0.45, 0.45, (24 * factor, 24 * factor))
        shore = coasts.free_shore(land, factor, wander)
        _joined_as_above(land, shore, factor)


def test_a_coast_left_alone_is_the_step_above():
    land = np.zeros((12, 12), dtype=bool)
    land[:, :6] = True
    shore = coasts.free_shore(land, 4, np.zeros((48, 48)))
    assert np.array_equal(shore, np.repeat(np.repeat(land, 4, 0), 4, 1))


def test_the_ground_moves_the_coast_off_the_cells_and_keeps_their_land():
    factor = 4
    land = np.zeros((16, 16), dtype=bool)
    land[:, :8] = True
    rows = np.arange(16 * factor)
    # Headlands and bays three cells apart, most of a cell deep.
    wander = np.repeat((0.3 * np.sin(2.0 * np.pi * rows / (3.0 * factor)))[:, None],
                       16 * factor, axis=1)
    shore = coasts.free_shore(land, factor, wander)
    _joined_as_above(land, shore, factor)
    coast = np.argmax(~shore, axis=1)
    # The coast's column in each fine row: off the cells' edge in most.
    assert np.mean(coast % factor != 0) > 0.5
    assert coast.max() - coast.min() >= factor
    # The land over each 3 x 3 of the step above's cells is its own, near
    # enough, and the whole strip's to a few percent.
    share = shore.reshape(16, factor, 16, factor).mean(axis=(1, 3))
    near = cv2.boxFilter((share - land).astype(np.float32), -1, (3, 3),
                         borderType=cv2.BORDER_REPLICATE)
    assert np.abs(near).max() <= coasts.SHORE_AREA_TOLERANCE + 0.15
    assert abs(shore.sum() / (land.sum() * factor * factor) - 1.0) < 0.03
