"""What a local rebuild leaves out because the edit cannot reach it (board
item 38): the ice age where no ice could stand, and the measurements of
hollows the drainage repair never reads."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world.config import CONFIG
from world.sphere import Grid


def _ice_world(warm_c: float, *, glaciated: bool = False, lift_m: float = 400.0):
    from world.local_rebuild import _ice_could_answer
    grid = Grid(72, 36, 6371.0)
    land = np.zeros((36, 72), dtype=bool)
    land[14:24, 20:40] = True
    pre = np.where(land, 300.0, -3000.0)
    delta = np.zeros(land.shape)
    delta[18:20, 28:31] = lift_m
    lift = (np.maximum(pre + delta, 0.0) - np.maximum(pre, 0.0)) / 1000.0 * 6.5
    climate = SimpleNamespace(temp_annual=np.full(land.shape, warm_c),
                              temp_warmest=np.full(land.shape, warm_c + 6.0),
                              ice_fraction=np.zeros(land.shape))
    intensity = np.zeros(land.shape)
    if glaciated:
        intensity[19, 32] = 0.05
    glacial = SimpleNamespace(intensity=intensity)
    return _ice_could_answer(grid, CONFIG, glacial, pre, delta, lift, climate, land)


def test_a_warm_lowland_edit_far_from_any_ice_skips_the_ice_age():
    assert _ice_world(24.0) is False


def test_ice_standing_beside_the_edit_runs_the_ice_age_again():
    assert _ice_world(24.0, glaciated=True) is True


def test_an_edit_raised_into_alpine_cold_runs_the_ice_age_again():
    # 5 °C summers at 300 m, raised 1.5 km: alpine ground in the cold phase.
    assert _ice_world(-1.0, lift_m=1500.0) is True


def test_hollows_measured_without_their_shape_come_in_the_same_order():
    from world.analysis import label_components
    grid = Grid(48, 24, 6371.0)
    rng = np.random.default_rng(3)
    mask = rng.random((24, 48)) > 0.55
    labels, described = label_components(grid, mask)
    bare_labels, bare = label_components(grid, mask, describe=False)
    np.testing.assert_array_equal(labels, bare_labels)
    assert [(row["id"], row["area_km2"], row["n_cells"]) for row in described] == \
        [(row["id"], row["area_km2"], row["n_cells"]) for row in bare]
    for row, plain in zip(described, bare):
        np.testing.assert_array_equal(row["cells"], plain["cells"])
        assert "extent_km" in row and "extent_km" not in plain


def test_valley_reach_starts_at_the_neighbour_whose_receiver_can_turn():
    from world.local_rebuild import drowned_reach
    grid = Grid(72, 36, 6371.0)
    moved = np.zeros((36, 72), bool)
    moved[12, 0] = True
    formed = np.zeros_like(moved)
    # One diagonal neighbour across the seam, then two valley steps.
    formed[13, -3] = True
    formed[13, -6] = True
    basin = np.zeros_like(moved)
    basin[13, -6:] = True
    _, taken = drowned_reach(grid, formed, moved, basin, 2)
    assert taken.sum() == 1 and taken[13, -3]
