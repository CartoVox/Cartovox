"""Biome-family sliders change only a Biomes picture that asks for them."""

from __future__ import annotations

import numpy as np

from world.biome_tints import GROUPS, LAND, apply, parse
from world.biomes import BIOME_COLORS, BIOME_INDEX
from world.continent_views import colour


def test_parse_accepts_six_strengths_and_rejects_a_plain_picture():
    assert parse(None) is None
    assert parse("") is None
    assert parse("100,100,100,100,100,100") is None
    assert parse("100,100,100,100,100") is None
    assert parse("100,100,100,100,100,101") is None
    assert parse("no,100,100,100,100,100") is None
    assert parse("0,100,100,100,100,100") == (0, 100, 100, 100, 100, 100)


def test_a_zero_strength_moves_that_family_onto_untinted_land():
    table = np.array(BIOME_COLORS, dtype=np.float32)
    same = apply(table, (100, 100, 100, 100, 100, 100))
    assert np.array_equal(same, table)
    deserts = apply(table, (0, 100, 100, 100, 100, 100))
    assert np.allclose(deserts[BIOME_INDEX["hot_desert"]], LAND)
    for key in GROUPS[1][1]:
        assert np.array_equal(deserts[BIOME_INDEX[key]], table[BIOME_INDEX[key]])
    assert np.array_equal(table[BIOME_INDEX["hot_desert"]], BIOME_COLORS[BIOME_INDEX["hot_desert"]])


def test_colour_without_a_tint_is_the_same_picture():
    land = np.array([True, False])
    shade = np.array([0.4, 0.4])
    values = {"biome_id": np.array([BIOME_INDEX["hot_desert"], BIOME_INDEX["temperate_forest"]])}
    plain = colour("biomes", values, land, shade)
    untouched = colour("biomes", values, land, shade, biome_tint=None)
    assert np.array_equal(plain, untouched)
    tinted = colour("biomes", values, land, shade, biome_tint=(0, 100, 100, 100, 100, 100))
    assert not np.array_equal(plain, tinted)
