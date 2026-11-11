"""Create › Describe › Surprise me (web/create-surprise.js): what it rolls,
and what it keeps."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _node(expression):
    script = f"""
      const api = require({json.dumps(str(ROOT / 'web' / 'create-surprise.js'))});
      process.stdout.write(JSON.stringify({expression}));
    """
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


CONTROLS = [
    {"name": "shape", "value": "balanced", "options": ["balanced", "pangaea", "archipelago"], "own": False},
    {"name": "planet", "value": "glaciated", "options": ["earthlike", "glaciated"], "own": True},
    {"name": "brief-temperature", "value": "auto", "options": ["cold", "auto", "warm"], "own": False},
    {"name": "brief-coasts", "value": "fjorded", "options": ["auto", "fjorded"], "own": True},
]


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_roll_changes_what_the_author_left_and_keeps_what_they_set():
    roll = _node(f"api.plan({json.dumps(CONTROLS)}, [], () => 0)")
    assert roll == {"values": {"shape": "pangaea", "brief-temperature": "cold"},
                    "rolled": ["shape", "brief-temperature"]}


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_what_the_last_roll_set_is_rolled_again_though_the_sheet_counts_it_set():
    rolled = [dict(control, own=True) for control in CONTROLS]
    roll = _node(f"api.plan({json.dumps(rolled)}, ['brief-temperature'], () => 0.99)")
    assert roll == {"values": {"brief-temperature": "warm"}, "rolled": ["brief-temperature"]}


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_roll_never_lands_on_from_the_planet():
    controls = [{"name": "brief-wetness", "value": "arid", "options": ["arid", "auto", "lush"], "own": False}]
    assert _node(f"api.plan({json.dumps(controls)}, [], () => 0)")["values"] == {"brief-wetness": "arid"}
    assert _node(f"api.plan({json.dumps(controls)}, [], () => 0.99)")["values"] == {"brief-wetness": "lush"}


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_surprise_leaves_story_peoples_and_flat_worlds_alone():
    menus, never = _node("[api.MENUS, api.NEVER]")
    assert not any(name in menus for name in ("brief-story-frame", "brief-density", "brief-magic"))
    assert "brief-rivers" not in menus and "brief-forests" not in menus
    assert never["brief-mountains"] == ["flat"]
