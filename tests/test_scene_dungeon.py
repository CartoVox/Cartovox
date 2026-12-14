"""A dungeon laid from a sentence: its rooms, their uses, corridors and doors."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.floorplan.brief import read
from world.floorplan.workshop import dungeon, propose, room_objects
from world.floorplan.layout import cells
from world.map_objects import clean_objects

SCENES = Path(__file__).resolve().parents[1] / "web" / "render-scenes.js"
NODE = shutil.which("node")



def _run(expression):
    script = f"const s=require(process.argv[1]);process.stdout.write(JSON.stringify({expression}))"
    result = subprocess.run([NODE, "-e", script, str(SCENES)], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def _plan(text, seed=7, columns=30):
    result, brief = dungeon(text, seed, columns, columns/2)
    level = result['levels'][0]
    rooms, flooded, doors = [], [], []
    for room in level['rooms']:
        if room['purpose'] == 'passage':
            continue
        xs, ys = zip(*room['shape']['points'])
        box = dict(left=min(xs), right=max(xs), top=min(ys), bottom=max(ys))
        rooms.append(dict(id=room['id'], box=box))
        if 'shallow' in room['tags']:
            flooded.append(box)
    for edge in level['edges']:
        x, y = edge['at']
        half = edge['width_sq']/2
        if abs(edge['angle']) == 90:
            doors.append((x, y-half, x, y+half))
        else:
            doors.append((x-half, y, x+half, y))
    return dict(brief=brief, cells=cells(level), doors=doors, rooms=rooms, flooded=flooded)


@pytest.mark.parametrize("text, rooms, theme", [
    ("a flooded crypt of six rooms", 6, "crypt"),
    ("A three-room shrine", 3, "shrine"),
    ("the king's keep with 10 chambers", 10, "throne"),
    ("a small smugglers' cellar", 3, "storeroom"),
    ("", 5, "dungeon"),
])
def test_the_sentence_says_how_many_rooms_and_what_they_are(text, rooms, theme):
    brief = read(text)
    assert brief["rooms"] == rooms and brief["theme"] == theme
    assert len(brief["uses"]) == rooms and brief["uses"][0] == (theme if theme != "dungeon" else "guardroom")


def test_named_rooms_come_first_and_flooded_and_ruined_are_heard():
    brief = read("a ruined wizard library of five rooms with a kitchen and a crypt, half flooded")
    assert brief["uses"][:3] == ["library", "kitchen", "crypt"]
    assert brief["flooded"] and brief["ruined"]


def test_rooms_stand_apart_on_the_grid_and_every_one_has_a_door_to_the_halls():
    plan = _plan("a flooded crypt of six rooms")
    assert len(plan["rooms"]) == 6 and len(plan["flooded"]) == 3
    cells = dict(plan["cells"])
    cell = 1
    for room in plan["rooms"]:
        box = room["box"]
        assert 0 < box["left"] < box["right"] <= 30 and 0 < box["top"] < box["bottom"] <= 15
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
    brief = read(text)
    assert brief["rooms"] == rooms and brief["uses"] == uses


def test_one_place_named_with_a_is_the_dungeon_not_its_only_room():
    # "a crypt" names the place; a stated total still wins over a short count.
    assert read("a crypt")["rooms"] == 5
    brief = read("a crypt of six rooms with two tombs and a shrine")
    assert brief["rooms"] == 6 and brief["uses"][:4] == ["crypt", "crypt", "crypt", "shrine"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_saved_site_context_yields_repeatable_rooms_and_a_vector_grid():
    result = _run("""(() => {
      const ground = {realm_id: 3, wetland: true, culture_environment: "highland basin"};
      const site = s.sitePlan('world-1', 'powers:P1', 'ruin', ground);
      return {site, repeated: s.sitePlan('world-1', 'powers:P1', 'ruin', ground),
        next: s.sitePlan('world-1', 'powers:P2', 'ruin', ground),
        cave: s.sitePlan('world-1', 'caves:karst1', 'cave').cave,
      };
    })()""")
    data = propose(dict(action='dungeon', text=result['site']['brief'], seed=result['site']['seed'],
                        columns=30, canvas='square'))
    result['rooms'] = len(data['rooms'])
    result['flooded'] = [o for o in data['objects'] if o['id'].startswith('water-')]
    clean_objects(data["objects"])
    result['svg'] = _run(f"s.siteSvg({json.dumps(data['objects'])},{{columns:30}},1000)")
    assert result["site"] == result["repeated"]
    assert result["site"]["floor"] == "#a9a59b"
    assert result["site"]["seed"] != result["next"]["seed"]
    assert result["cave"]
    assert 4 <= result["rooms"] <= 6 and result["flooded"]
    assert "NaN" not in result["svg"]
    assert "<polyline " in result["svg"] and 'fill="url(#grid)"' in result["svg"]


def test_a_listed_room_is_laid_and_what_is_not_used_is_said():
    # The audit's sentence laid two rooms and said nothing of the rest.
    brief = read("a ruined dwarven mine with a forge, barracks and a throne room")
    assert brief["rooms"] == 4 and brief["theme"] == "mine"
    assert brief["uses"] == ["mine", "forge", "guardroom", "throne"]
    assert brief["unread"] == ["dwarven"] and brief["left"] == [] and brief["ruined"]
    # A sentence it reads whole has nothing to report.
    assert read("a flooded crypt of six rooms")["unread"] == []
    assert read("a small smugglers' cellar")["unread"] == []
    assert read("the king's keep with 10 chambers")["unread"] == []
    # More rooms than a dungeon holds: the ones left over are named.
    brief = read("eight bedrooms, three kitchens and two crypts")
    assert brief["rooms"] == 12 and brief["left"] == ["crypt"]
    # And rooms the grid has no space for are said too.
    plan = _plan("eight bedrooms, three kitchens and a crypt", columns=10)
    assert len(plan["rooms"]) < 12
    unlaid = propose(dict(action='dungeon', text='eight bedrooms, three kitchens and a crypt',
                          columns=10, canvas='wide', seed=7))['unlaid']
    assert len(unlaid) == 12 - len(plan["rooms"])


@pytest.mark.parametrize("use, kinds", [("forge", {"fireplace", "brazier", "table_long", "barrel"}),
                                        ("mine", {"pillar", "wagon", "rubble", "crate"})])
def test_a_forge_and_a_mine_are_furnished_for_what_they_are(use, kinds):
    pieces = room_objects(use, [(x,y) for x in range(4,12) for y in range(4,10)], 40, 20, 3)
    assert kinds <= {piece["kind"] for piece in pieces}
    assert all(100 < p["x"]*10 < 300 and 100 < p["y"]*5 < 250 for p in pieces)


def test_the_second_route_between_rooms_is_a_passage_not_a_numbered_room():
    plan, _ = dungeon("a flooded crypt of six rooms", seed=4, columns=40, rows=40)
    level = plan['levels'][0]
    assert len(level['edges']) == len(level['rooms'])  # connected graph plus one loop
    assert sum(room['purpose'] == 'passage' for room in level['rooms']) == 2
    scene = propose(dict(action='dungeon', text='a flooded crypt of six rooms',
                         columns=40, canvas='square', seed=4))
    assert len(scene['rooms']) == 6
    assert sum(item['id'].startswith('roomfloor-hall_') for item in scene['objects']) == 2
