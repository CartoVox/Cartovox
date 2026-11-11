"""Create › A region's Surprise me: it rolls the menus on Any and keeps the
author's own (web/region-create.js rollChoices)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _roll(menus, rolled, draws):
    script = f"""
      const api = require({json.dumps(str(ROOT / 'web' / 'region-create.js'))});
      const draws = {json.dumps(draws)};
      let at = 0;
      const random = () => draws[at++ % draws.length];
      process.stdout.write(JSON.stringify(api.rollChoices({json.dumps(menus)}, {json.dumps(rolled)}, random)));
    """
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


MENUS = [
    {"name": "climate", "value": "any", "options": ["any", "polar", "cold", "arid"]},
    {"name": "coast", "value": "inland", "options": ["any", "inland", "coastal"]},
    {"name": "terrain", "value": "hills", "options": ["any", "flat", "hills"]},
]


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_surprise_rolls_menus_on_any_and_keeps_the_authors_own():
    roll = _roll(MENUS, [], [0.99])
    assert roll == {"values": {"climate": "arid"}, "rolled": ["climate"]}


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_menu_the_last_roll_set_is_rolled_again_and_any_is_never_picked():
    roll = _roll(MENUS, ["terrain"], [0.0])
    assert roll["rolled"] == ["climate", "terrain"]
    assert roll["values"] == {"climate": "polar", "terrain": "flat"}


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_nothing_to_roll_when_every_menu_is_the_authors():
    menus = [dict(menu, value="coastal" if menu["name"] == "coast" else menu["options"][1])
             for menu in MENUS]
    assert _roll(menus, [], [0.5]) == {"values": {}, "rolled": []}
