"""The alpine zone stands where a summer is cool enough to keep trees out,
not wherever the ground clears a height that falls with latitude: a desert
planet's high plains at 70° (21 °C summers) were drawn as a polar belt of
bare alpine rock (world sweep, 2026-12-11)."""
import numpy as np
import pytest

from world.biomes import ALPINE_SUMMER_MARGIN_C, BIOME_INDEX, POLAR_WARMEST_C, treeline_height_m
from world.config import CONFIG
from tests.test_wetlands import _classify, _world


def _high_plain(t_hot, precip):
    grid, elev, land, climate, hydro = _world(
        t_ann=t_hot - 25.0, t_hot=t_hot, t_cold=t_hot - 45.0, precip=precip,
        slope=0.002, latitudes=(64.0, 74.0))
    return grid, np.where(land, 1100.0, elev), land, climate, hydro


@pytest.mark.parametrize("t_hot,alpine", [
    (21.0, False),
    (POLAR_WARMEST_C + ALPINE_SUMMER_MARGIN_C, False),
    (POLAR_WARMEST_C + ALPINE_SUMMER_MARGIN_C - 0.01, True),
    (12.0, True),
])
def test_a_warm_summer_keeps_high_plains_out_of_the_alpine_zone(t_hot, alpine):
    world = _high_plain(t_hot, precip=10.0)
    land = world[2]
    result = _classify(world)[0][land]
    if alpine:
        assert (result == BIOME_INDEX["alpine"]).all()
    else:
        # The class its climate draws on the lowland: here a cold desert.
        assert (result == BIOME_INDEX["cold_desert"]).all()


def test_the_height_line_is_unchanged_where_summers_are_cool():
    grid = _world(t_ann=0, t_hot=5, t_cold=-20, precip=500, slope=0.01)[0]
    raw = treeline_height_m(grid, CONFIG)
    cool = treeline_height_m(grid, CONFIG, np.full(raw.shape, 9.0))
    warm = treeline_height_m(grid, CONFIG, np.full(raw.shape, 30.0))
    np.testing.assert_array_equal(np.broadcast_to(raw, cool.shape), cool)
    assert np.isinf(warm).all()
