"""A painted biome is the author's, and an unpainted world is untouched.

The climate still classifies every cell. Where the author paints, that class
replaces the decision afterwards. Sea, lakes and salt pans stay water. A
rename lives in overrides.json and is omitted once it is cleared.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pytest

from world.biome_author import (
    apply_author_biomes, author_field, change_name, names_for,
)
from world.biomes import BIOME_INDEX
from world.map_intent import NO_READING, load_sidecar, write_sidecar
from world.override import get_world_overrides
from world.own_regions import VERSION
from world.sculpt_stroke import apply_stroke, validate_stroke
from world.sphere import Grid


def _stroke(biome, lon=0.0, **extra):
    op = {
        "id": f"edit_{biome}_{lon}", "mode": "stroke", "tool": "biome",
        "biome": biome, "radius_km": 900, "hardness": 1.0, "strength": 1.0,
        "enabled": True, "affect": "land",
        "path": [{"lat": -8, "lon": lon}, {"lat": 8, "lon": lon}],
    }
    op.update(extra)
    return op


def test_a_biome_stroke_needs_a_paintable_kind_and_moves_no_ground():
    grid = Grid(36, 18, 6371.0)
    with pytest.raises(ValueError, match="biome kind"):
        validate_stroke(_stroke(""))
    with pytest.raises(ValueError, match="biome kind"):
        validate_stroke(_stroke("ocean"))
    params = validate_stroke(_stroke("hot_desert"))
    assert params["biome"] == "hot_desert"
    elevation = np.full((18, 36), 240.0)
    out = elevation.copy()
    apply_stroke(grid, out, _stroke("hot_desert"))
    assert np.array_equal(out, elevation)


def test_nothing_painted_returns_the_same_arrays():
    biome = np.arange(12, dtype=np.int16).reshape(3, 4)
    canopy = np.ones((3, 4))
    land = np.ones((3, 4), dtype=bool)
    out, cover, mask = apply_author_biomes(biome, canopy, None, land=land)
    assert out is biome and cover is canopy and mask is None
    blank = np.full((3, 4), -1, np.int16)
    out, cover, mask = apply_author_biomes(biome, canopy, blank, land=land)
    assert out is biome and cover is canopy and mask is None


def test_later_paint_wins_and_water_is_left_alone():
    grid = Grid(36, 18, 6371.0)
    desert = BIOME_INDEX["hot_desert"]
    rain = BIOME_INDEX["tropical_rain"]
    first = author_field(grid, [_stroke("hot_desert")])
    both = author_field(grid, [_stroke("hot_desert"), _stroke("tropical_rain")])
    assert first is not None and (first == desert).any()
    reached = both == rain
    assert reached.any()
    assert not (both[reached] == desert).any()

    canvas = np.full((18, 36), 255, np.uint8)
    assert author_field(grid, (), canvas=canvas) is None
    canvas[9, 18] = rain
    painted = author_field(grid, (), canvas=canvas)
    assert painted[9, 18] == rain

    biome = np.full((18, 36), BIOME_INDEX["temperate_grass"], np.int16)
    biome[9, 4] = BIOME_INDEX["ocean"]
    canopy = np.zeros((18, 36))
    land = np.ones((18, 36), dtype=bool)
    land[:, 0] = False
    lake = np.zeros((18, 36), dtype=bool)
    lake[9, 6] = True
    salt = np.zeros((18, 36), dtype=bool)
    salt[9, 8] = True
    field = np.full((18, 36), -1, np.int16)
    field[9, :] = desert
    out, _canopy, mask = apply_author_biomes(
        biome, canopy, field, land=land, lake=lake, salt_pan=salt)
    assert out[9, 0] == biome[9, 0]
    assert out[9, 4] == BIOME_INDEX["ocean"]
    assert out[9, 6] == biome[9, 6]
    assert out[9, 8] == biome[9, 8]
    assert out[9, 12] == desert
    assert mask[9, 12] == 1 and mask[9, 0] == 0 and mask[9, 6] == 0


def test_a_biome_region_paints_its_cells(tmp_path):
    grid = Grid(36, 18, 6371.0)
    west, east = -180.0 + 8 * 360.0 / 36, -180.0 + 14 * 360.0 / 36
    north, south = 90.0 - 6 * 180.0 / 18, 90.0 - 10 * 180.0 / 18
    ring = [[west, north], [east, north], [east, south], [west, south]]
    document = {
        "version": VERSION, "revision": 1, "next": 2, "natural": [],
        "regions": [{
            "id": "own_0001", "name": "The green", "kind": "biome",
            "biome": "tropical_rain", "parts": [{"rings": [ring]}],
        }],
    }
    with open(os.path.join(tmp_path, "own_regions.json"), "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    field = author_field(grid, (), world_dir=str(tmp_path))
    assert field is not None
    assert (field == BIOME_INDEX["tropical_rain"]).any()


def test_a_rename_is_kept_only_while_it_is_set(tmp_path):
    world = str(tmp_path)
    with open(os.path.join(world, "overrides.json"), "w", encoding="utf-8") as handle:
        json.dump({"elevation_nudges": [], "kept": "yes"}, handle)
    change_name(world, "hot_desert", "  The Amber Waste  ")
    stored = json.loads(open(os.path.join(world, "overrides.json"), encoding="utf-8").read())
    assert stored["biome_names"]["hot_desert"] == "The Amber Waste"
    assert stored["kept"] == "yes"
    assert names_for(world)["hot_desert"] == "The Amber Waste"
    change_name(world, "hot_desert", "   ")
    stored = json.loads(open(os.path.join(world, "overrides.json"), encoding="utf-8").read())
    assert "biome_names" not in stored
    assert stored["kept"] == "yes"
    assert names_for(world) == {}
    with pytest.raises(ValueError, match="not a biome"):
        change_name(world, "not_a_biome", "Somewhere")
    assert get_world_overrides(world)["kept"] == "yes"


def test_an_unpainted_sidecar_omits_the_biome_raster(tmp_path):
    blank = np.full((4, 6), NO_READING, np.uint8)
    plain = tmp_path / "plain.npz"
    painted = tmp_path / "painted.npz"
    write_sidecar(str(plain), blank)
    write_sidecar(str(painted), blank, biome_author=blank.copy())
    left = load_sidecar(str(plain))
    right = load_sidecar(str(painted))
    assert "biome_author" not in left and "biome_author" not in right
    assert np.array_equal(left["class_index"], right["class_index"])
    marked = blank.copy()
    marked[1, 2] = BIOME_INDEX["marsh"]
    write_sidecar(str(painted), blank, biome_author=marked)
    loaded = load_sidecar(str(painted))
    assert loaded["biome_author"][1, 2] == BIOME_INDEX["marsh"]
