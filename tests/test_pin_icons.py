"""The pin icons: one set on the server and the map, kept on story pins and
child-map pins when chosen, and refused when not one of the set."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from world import pin_icons
from world.override import add_story_pin, get_world_overrides, set_story_pin_style
from world.regional_projects import _normalise_pin

ROOT = Path(__file__).resolve().parents[1]


def test_the_map_draws_the_same_icons_as_the_server():
    script = ("const p=require(process.argv[1]);"
              "process.stdout.write(JSON.stringify(p.ICONS))")
    out = subprocess.run(["node", "-e", script, str(ROOT / "web" / "pin-icons.js")],
                         capture_output=True, text=True, check=True).stdout
    assert [tuple(row) for row in json.loads(out)] == [tuple(row) for row in pin_icons.ICONS]


def test_the_set_is_about_forty_distinct_drawings():
    ids = [row[0] for row in pin_icons.ICONS]
    paths = [row[2] for row in pin_icons.ICONS]
    assert len(ids) >= 40 and len(set(ids)) == len(ids) and len(set(paths)) == len(paths)
    for path in paths:
        # Each is a plain path: moves, lines, curves and arcs, no markup.
        assert path.startswith("M") and re.fullmatch(r"[MmLlHhVvCcSsAaZz0-9.\- ]+", path), path


def test_clean_icon_and_colour():
    assert pin_icons.clean_icon("Castle") == "castle"
    assert pin_icons.clean_icon("dragon") is None
    assert pin_icons.clean_colour("#A0B1C2") == "#a0b1c2"
    assert pin_icons.clean_colour("red") is None
    mark = pin_icons.svg_mark("tower", "#e57b6f", 10, 20)
    assert 'fill="#e57b6f"' in mark and pin_icons.path("tower") in mark


def _pin(**extra):
    return {"id": "edit_pinicons01", "name": "The Old Keep", "lat": 10, "lon": 20, **extra}


def test_a_story_pin_keeps_its_chosen_symbol(tmp_path):
    saved = add_story_pin(str(tmp_path), _pin(icon="castle", colour="#74C69D"))
    assert saved["icon"] == "castle" and saved["colour"] == "#74c69d"
    plain = add_story_pin(str(tmp_path), {**_pin(), "id": "edit_pinicons02"})
    assert "icon" not in plain and "colour" not in plain
    with pytest.raises(ValueError):
        add_story_pin(str(tmp_path), {**_pin(icon="dragon"), "id": "edit_pinicons03"})


def test_a_story_pin_is_restyled_in_place(tmp_path):
    world = str(tmp_path)
    add_story_pin(world, _pin())
    assert set_story_pin_style(world, "edit_pinicons01", "skull", "#ff8a96") == {
        "id": "edit_pinicons01", "icon": "skull", "colour": "#ff8a96"}
    pin = get_world_overrides(world)["custom_pois"][0]
    assert pin["icon"] == "skull" and pin["colour"] == "#ff8a96" and pin["name"] == "The Old Keep"
    # Empty goes back to the Author landmarks symbol.
    set_story_pin_style(world, "edit_pinicons01", "", "")
    pin = get_world_overrides(world)["custom_pois"][0]
    assert "icon" not in pin and "colour" not in pin
    with pytest.raises(KeyError):
        set_story_pin_style(world, "edit_missing0001", "skull", "")
    with pytest.raises(ValueError):
        set_story_pin_style(world, "edit_pinicons01", "skull", "pink")


def test_a_child_map_pin_keeps_a_known_icon_only():
    assert _normalise_pin({"title": "Ford", "lat": 1, "lon": 2, "icon": "ford"})["icon"] == "ford"
    assert _normalise_pin({"title": "Ford", "lat": 1, "lon": 2, "icon": "<script>"})["icon"] == ""
