"""Encounters from the bestiary: a creature placed as a pack, a line, a ring or door guards."""
import math

import pytest

from world import scene_projects as scenes, tabletop as table
from test_tabletop import act, library  # noqa: F401  (the fixture)

SPEC = {"canvas": "wide", "columns": 20, "grid": "square"}
WOLF = {"id": "wolf0001", "name": "Grey wolf", "danger": 2}
WORLD = {"id": "w1", "created_at": 1}


def test_a_pack_crowds_round_the_point_hidden_and_grouped():
    rows = table.encounter(WOLF, 5, "pack", 50, 50, SPEC, world=WORLD)
    assert [row["name"] for row in rows] == [f"Grey wolf {i}" for i in range(1, 6)]
    assert all(row["visible"] is False and row["kind"] == "npc" and row["group"] == "Grey wolf" for row in rows)
    assert all(row["source"] == "bestiary:wolf0001" and row["source_world"] == WORLD for row in rows)
    # Five wolves within one square (five percent across) of the middle, none on another.
    spots = {(row["x"], row["y"]) for row in rows}
    assert len(spots) == 5
    assert all(abs(x - 50) <= 5 + 1e-9 and abs(y - 50) <= 10 + 1e-9 for x, y in spots)


def test_a_line_stands_across_and_a_ring_stands_round():
    line = table.encounter(WOLF, 4, "line", 50, 50, SPEC)
    assert {row["y"] for row in line} == {50}
    assert sorted(row["x"] for row in line) == [42.5, 47.5, 52.5, 57.5]
    ring = table.encounter(WOLF, 6, "ring", 50, 50, SPEC)
    reach = [math.hypot((row["x"] - 50) / 5, (row["y"] - 50) / 10) for row in ring]
    assert max(reach) - min(reach) < 1e-4 and min(reach) >= 2 - 1e-4


def test_door_guards_stand_at_the_doors_and_big_creatures_are_big():
    doors = [{"x": 10, "y": 20}, {"x": 80, "y": 60}]
    guards = table.encounter({**WOLF, "danger": 4}, 3, "doors", 50, 50, SPEC, doors=doors)
    assert [(row["x"], row["y"]) for row in guards] == [(10, 20), (80, 60), (20, 20)]
    assert {row["size"] for row in guards} == {2}
    with pytest.raises(ValueError, match="no doors"):
        table.encounter(WOLF, 2, "doors", 50, 50, SPEC)
    for count, formation in ((0, "pack"), (21, "pack"), (2, "swarm")):
        with pytest.raises(ValueError):
            table.encounter(WOLF, count, formation, 50, 50, SPEC)


def test_the_table_places_an_encounter_from_the_linked_worlds_bestiary(library, monkeypatch):
    from world import bestiary, scene_links
    identifier = scenes.create("Den")["id"]
    with pytest.raises(ValueError, match="Link this scene"):
        act(identifier, "encounter", creature="wolf0001", count=3, formation="pack")
    folder = scenes.resolve(identifier)
    real = scenes.metadata
    monkeypatch.setattr(scenes, "metadata", lambda path: {**real(path), "link": {"world_id": "w1", "world_created_at": 1}}
                        if str(path) == str(folder) else real(path))
    monkeypatch.setattr(scene_links, "world", lambda _id: (library, {"created_at": 1}))
    monkeypatch.setattr(bestiary, "read", lambda _dir: {"creatures": [WOLF]})
    saved = act(identifier, "encounter", creature="wolf0001", count=3, formation="line", x=50, y=50)
    tokens = saved["state"]["tokens"]
    assert [row["name"] for row in tokens] == ["Grey wolf 1", "Grey wolf 2", "Grey wolf 3"]
    assert table.context(identifier)["creatures"] == [{"id": "wolf0001", "name": "Grey wolf", "danger": 2}]
    with pytest.raises(ValueError, match="no longer in the bestiary"):
        act(identifier, "encounter", creature="bear0001", count=1, formation="pack")
