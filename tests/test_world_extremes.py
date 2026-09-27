"""Where a world's highest and deepest points are (a Delta V1 tester: "Is
there an easy way to locate the highest peak and deepest depth?")."""
from __future__ import annotations

import numpy as np

from professionalization_world import build_professionalization_world
from world.extremes import find_extremes
from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer


def _grid(h=36, w=72, sea=-3000.0):
    elevation = np.full((h, w), sea, dtype=np.float32)
    land = np.zeros((h, w), dtype=bool)
    land[6:30, 10:40] = True
    elevation[land] = 200.0
    return elevation, land


def test_a_single_summit_and_a_single_trench_are_found_where_they_are():
    elevation, land = _grid()
    elevation[12, 20] = 4100.0
    elevation[30, 60] = -9100.0
    found = find_extremes(elevation, land)
    high, deep = found["highest"], found["deepest"]
    assert (high["row"], high["col"], high["elevation_m"]) == (12, 20, 4100.0)
    assert (deep["row"], deep["col"], deep["elevation_m"]) == (30, 60, -9100.0)
    assert high["tied_cells"] == 1 and deep["tied_patches"] == 1
    # Cell centres: row 12 of 36 is 27.5°N, column 20 of 72 is 77.5°W.
    assert (high["lat"], high["lon"]) == (27.5, -77.5)


def test_a_flat_extreme_is_marked_at_the_heart_of_its_largest_patch():
    """An imported heightmap clamps its summits; a floored sea is one depth.
    The mark goes in the middle of the biggest patch, not its first cell."""
    elevation, land = _grid()
    elevation[8:9, 12:14] = 5000.0          # a small patch, first in row order
    elevation[18:25, 26:37] = 5000.0        # the big plateau
    found = find_extremes(elevation, land)["highest"]
    assert found["tied_cells"] == 2 + 7 * 11 and found["tied_patches"] == 2
    assert 18 < found["row"] < 24 and 27 < found["col"] < 36
    # The whole sea is one depth: one patch (longitude wraps), marked well
    # away from any coast.
    deep = find_extremes(elevation, land)["deepest"]
    assert deep["tied_patches"] == 1
    assert not land[deep["row"], deep["col"]]


def test_land_below_the_sea_is_not_the_deepest_point_and_sea_is_not_the_highest():
    elevation, land = _grid()
    elevation[20, 20] = -12000.0            # a dry depression, still land
    found = find_extremes(elevation, land)
    assert found["deepest"]["elevation_m"] == -3000.0
    only_sea = find_extremes(np.full((4, 8), -10.0), np.zeros((4, 8), bool))
    assert only_sea["highest"] is None and only_sea["deepest"]["elevation_m"] == -10.0


def test_the_gazetteer_finds_and_describes_both(tmp_path):
    world = build_professionalization_world(tmp_path)
    index = build_gazetteer_index(str(world))
    for query, expected in (("highest peak", "extremes:highest"), ("tallest mountain", "extremes:highest"),
                            ("deepest trench", "extremes:deepest"), ("abyss", "extremes:deepest")):
        found = search_gazetteer(index, query)["entries"]
        assert found and found[0]["id"] == expected, query

    peak = build_gazetteer_entry(str(world), "extremes:highest")
    facts = {row["label"]: row["value"] for row in peak["sections"][0]["facts"]}
    assert peak["name"] == "Highest point" and facts["Height"] == "1,750 m above the sea"
    assert peak["location"] and facts["Shared by"].startswith("14 cells")
    trench = build_gazetteer_entry(str(world), "extremes:deepest")
    assert trench["subtitle"] == "2,800 m below the sea"
    assert any(row["id"] == "extremes:highest" for row in trench["related"])
    planet = build_gazetteer_entry(str(world), "world:world")
    assert {row["id"] for row in planet["related"]} >= {"extremes:highest", "extremes:deepest"}
