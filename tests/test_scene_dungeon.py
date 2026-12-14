"""A dungeon laid from a sentence: its rooms, their uses, corridors and doors."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCENES = Path(__file__).resolve().parents[1] / "web" / "render-scenes.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _run(expression):
    script = f"const s=require(process.argv[1]);process.stdout.write(JSON.stringify({expression}))"
    result = subprocess.run([NODE, "-e", script, str(SCENES)], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def _plan(text, seed=7, columns=30):
    return _run(f"""(()=>{{const p=s.dungeon({json.dumps(text)},{{columns:{columns},canvas:'wide',unit:'ft',cell_size:5}},500,{seed});
      return {{brief:p.brief,cells:[...p.cells],doors:p.doors,rooms:p.rooms,flooded:p.flooded}};}})()""")


@pytest.mark.parametrize("text, rooms, theme", [
    ("a flooded crypt of six rooms", 6, "crypt"),
    ("A three-room shrine", 3, "shrine"),
    ("the king's keep with 10 chambers", 10, "throne"),
    ("a small smugglers' cellar", 3, "storeroom"),
    ("", 5, "dungeon"),
])
def test_the_sentence_says_how_many_rooms_and_what_they_are(text, rooms, theme):
    brief = _run(f"s.readDungeon({json.dumps(text)})")
    assert brief["rooms"] == rooms and brief["theme"] == theme
    assert len(brief["uses"]) == rooms and brief["uses"][0] == (theme if theme != "dungeon" else "guardroom")


def test_named_rooms_come_first_and_flooded_and_ruined_are_heard():
    brief = _run('s.readDungeon("a ruined wizard library of five rooms with a kitchen and a crypt, half flooded")')
    assert brief["uses"][:3] == ["library", "kitchen", "crypt"]
    assert brief["flooded"] and brief["ruined"]


def test_rooms_stand_apart_on_the_grid_and_every_one_has_a_door_to_the_halls():
    plan = _plan("a flooded crypt of six rooms")
    assert len(plan["rooms"]) == 6 and len(plan["flooded"]) == 3
    cells = dict(plan["cells"])
    cell = 1000 / 30
    for room in plan["rooms"]:
        box = room["box"]
        assert 0 < box["left"] < box["right"] <= 1000 and 0 < box["top"] < box["bottom"] <= 500
        mine = {key for key, owner in cells.items() if owner == room["id"]}
        assert len(mine) == round((box["right"] - box["left"]) / cell) * round((box["bottom"] - box["top"]) / cell)
        # A door on one of the room's own sides.
        sides = [door for door in plan["doors"]
                 if box["left"] - 1e-6 <= min(door[0], door[2]) and max(door[0], door[2]) <= box["right"] + 1e-6
                 and box["top"] - 1e-6 <= min(door[1], door[3]) and max(door[1], door[3]) <= box["bottom"] + 1e-6
                 and (door[0] in (box["left"], box["right"]) and door[2] == door[0]
                      or door[1] in (box["top"], box["bottom"]) and door[3] == door[1])]
        assert sides, room["id"]
    # Rooms never touch: there is at least one cell between any two.
    boxes = [room["box"] for room in plan["rooms"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert (a["right"] + cell <= b["left"] + 1e-6 or b["right"] + cell <= a["left"] + 1e-6
                    or a["bottom"] + cell <= b["top"] + 1e-6 or b["bottom"] + cell <= a["top"] + 1e-6)


def test_the_same_seed_lays_the_same_dungeon_and_another_seed_another():
    assert _plan("a crypt", seed=3) == _plan("a crypt", seed=3)
    assert _plan("a crypt", seed=3)["rooms"] != _plan("a crypt", seed=4)["rooms"]


def test_a_tiny_grid_lays_what_fits():
    plan = _plan("twelve rooms", columns=8)
    assert 0 < len(plan["rooms"]) < 12


@pytest.mark.parametrize("text, rooms, uses", [
    ("three bedrooms, two cells, a kitchen and a pantry", 7, ["bedroom"] * 5 + ["kitchen"] * 2),
    ("a couple of tombs and an armoury", 3, ["crypt", "crypt", "guardroom"]),
    ("a keep with a throne room and two damp cells", 3, ["throne", "bedroom", "bedroom"]),
])
def test_rooms_the_sentence_counts_are_its_rooms(text, rooms, uses):
    brief = _run(f"s.readDungeon({json.dumps(text)})")
    assert brief["rooms"] == rooms and brief["uses"] == uses


def test_one_place_named_with_a_is_the_dungeon_not_its_only_room():
    # "a crypt" names the place; a stated total still wins over a short count.
    assert _run('s.readDungeon("a crypt")')["rooms"] == 5
    brief = _run('s.readDungeon("a crypt of six rooms with two tombs and a shrine")')
    assert brief["rooms"] == 6 and brief["uses"][:4] == ["crypt", "crypt", "crypt", "shrine"]


def test_saved_site_context_yields_repeatable_rooms_and_a_vector_grid():
    result = _run("""(() => {
      const ground = {realm_id: 3, wetland: true, culture_environment: "highland basin"};
      const site = s.sitePlan('world-1', 'powers:P1', 'ruin', ground);
      const spec = {columns: 30, canvas: 'square', unit: 'ft', cell_size: 5};
      const plan = s.dungeon(site.brief, spec, 1000, site.seed);
      const rooms = s.rooms.roomObjects(plan.cells, spec, 1000, {});
      return {site, repeated: s.sitePlan('world-1', 'powers:P1', 'ruin', ground),
        next: s.sitePlan('world-1', 'powers:P2', 'ruin', ground),
        cave: s.sitePlan('world-1', 'caves:karst1', 'cave').cave,
        rooms: plan.rooms.length, flooded: plan.flooded.length,
        svg: s.siteSvg([...rooms.floors, ...rooms.walls], spec, 1000)};
    })()""")
    assert result["site"] == result["repeated"]
    assert result["site"]["floor"] == "#a9a59b"
    assert result["site"]["seed"] != result["next"]["seed"]
    assert result["cave"]
    assert 4 <= result["rooms"] <= 6 and result["flooded"]
    assert "<polyline " in result["svg"] and 'fill="url(#grid)"' in result["svg"]


def test_a_listed_room_is_laid_and_what_is_not_used_is_said():
    # The audit's sentence laid two rooms and said nothing of the rest.
    brief = _run('s.readDungeon("a ruined dwarven mine with a forge, barracks and a throne room")')
    assert brief["rooms"] == 4 and brief["theme"] == "mine"
    assert brief["uses"] == ["mine", "forge", "guardroom", "throne"]
    assert brief["unread"] == ["dwarven"] and brief["left"] == [] and brief["ruined"]
    # A sentence it reads whole has nothing to report.
    assert _run('s.readDungeon("a flooded crypt of six rooms")')["unread"] == []
    assert _run('s.readDungeon("a small smugglers\' cellar")')["unread"] == []
    assert _run('s.readDungeon("the king\'s keep with 10 chambers")')["unread"] == []
    # More rooms than a dungeon holds: the ones left over are named.
    brief = _run('s.readDungeon("eight bedrooms, three kitchens and two crypts")')
    assert brief["rooms"] == 12 and brief["left"] == ["crypt"]
    # And rooms the grid has no space for are said too.
    plan = _plan("eight bedrooms, three kitchens and a crypt", columns=10)
    assert len(plan["rooms"]) < 12
    unlaid = _run("""(()=>{const p=s.dungeon("eight bedrooms, three kitchens and a crypt",
      {columns:10,canvas:'wide',unit:'ft',cell_size:5},500,7);return p.unlaid;})()""")
    assert len(unlaid) == 12 - len(plan["rooms"])


@pytest.mark.parametrize("use, kinds", [("forge", {"fireplace", "brazier", "table_long", "barrel"}),
                                        ("mine", {"pillar", "wagon", "rubble", "crate"})])
def test_a_forge_and_a_mine_are_furnished_for_what_they_are(use, kinds):
    pieces = _run(f"s.furnish({json.dumps(use)},{{left:100,top:100,right:300,bottom:250}},25,3)")
    assert kinds <= {piece["kind"] for piece in pieces}
    assert all(100 < p["x"] < 300 and 100 < p["y"] < 250 for p in pieces)
