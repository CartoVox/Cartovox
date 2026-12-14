"""World map panels move by their headers and fold to them (web/map-panel-move.js).

A tester: "when you have an HD region up the ui element blocks the
information box. the ability to resize and/or move either of these ui
elements would resolve the issue." The browser half (the two never cover
each other, a real drag) is tests/e2e/test_map_tool_audit_flow.py; this is
the arithmetic and the remembered state, on a small stand-in DOM.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "map-panel-move.js"
NODE = shutil.which("node")

# Positioning is pure geometry. Header input, focus, storage and panel lifetimes
# are exercised with real controls in e2e/test_world_panel_docking_flow.py.
FAKE_DOM = r"""
const move = require(%(module)s);
const store = {};
const storage = {
  getItem: key => store[key] || null,
  setItem: (key, value) => { store[key] = value; },
  removeItem: key => { delete store[key]; },
};
"""


def _run(script):
    source = FAKE_DOM % {"module": json.dumps(MODULE.as_posix())} + script
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_panel_is_kept_inside_the_map_and_a_long_one_keeps_its_top_in_view():
    result = _run("""
      const bounds = { left: 108, top: 58, right: 1092, bottom: 642 };
      const short = { left: 120, top: 100, right: 520, bottom: 300 };
      const tall = { left: 120, top: 100, right: 520, bottom: 900 };
      process.stdout.write(JSON.stringify({
        inside: move.clampOffset({ x: 50, y: 40 }, short, bounds),
        far: move.clampOffset({ x: 5000, y: 5000 }, short, bounds),
        back: move.clampOffset({ x: -5000, y: -5000 }, short, bounds),
        tall: move.clampOffset({ x: 0, y: 300 }, tall, bounds),
        junk: move.clampOffset({ x: 'a', y: null }, short, bounds),
      }));
    """)
    assert result["inside"] == {"x": 50, "y": 40}
    # Right and bottom edges stop 8px inside the map: 1092 - 520, 642 - 300.
    assert result["far"] == {"x": 572, "y": 342}
    assert result["back"] == {"x": -12, "y": -42}
    # Taller than the map: its top edge stays where it can be read and grabbed.
    assert result["tall"] == {"x": 0, "y": -42}
    assert result["junk"] == {"x": 0, "y": 0}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_only_well_formed_places_are_read_and_an_empty_record_is_removed():
    result = _run("""
      storage.setItem(move.STORE, JSON.stringify({
        'cell-inspector': { x: 40.4, y: -12, folded: true },
        'map-hd-card': { x: 'left', y: 3 },
        'nations-panel': { folded: 'yes' },
        'region-explorer': [1, 2],
      }));
      const read = move.readPlaces(storage);
      storage.setItem(move.STORE, '{not json');
      const broken = move.readPlaces(storage);
      move.writePlaces(storage, { a: {}, b: { x: 0, y: 0 } });
      process.stdout.write(JSON.stringify({ read, broken, left: storage.getItem(move.STORE) }));
    """)
    assert result["read"] == {"cell-inspector": {"x": 40, "y": -12, "folded": True}}
    assert result["broken"] == {}
    assert result["left"] is None


@pytest.mark.skipif(not NODE, reason="node is required")
def test_edges_inside_and_outside_the_map_snap_and_its_middle_floats():
    result = _run("""
      const box = {left:90, top:100, right:870, bottom:620, width:780, height:520};
      console.log(JSON.stringify([[89,250],[860,160],[450,648],[450,300],[-240,200],[90,-180]].map(
        ([x,y]) => move.dropZone(x,y,box))));
    """)
    assert result == ["left", "right", "bottom", "floating", "floating", "floating"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_phone_height_and_desktop_dock_are_remembered_independently():
    result = _run("""
      move.writePlaces(storage, {sculpt:{dock:'right',sheet:'peek',folded:true},
        bad:{dock:'elsewhere',sheet:'enormous'}, legacy:{x:30,y:0}});
      console.log(JSON.stringify([move.readPlaces(storage),move.sheetHeights(400,64),
        move.sheetHeights(40,64)]));
    """)
    assert result == [{"sculpt": {"dock": "right", "sheet": "peek", "folded": True},
                       "legacy": {"x": 30, "y": 0}},
                      {"peek": 64, "half": 200, "full": 360}, {"peek": 40, "half": 40, "full": 40}]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_top_and_bottom_slots_and_panel_options_are_remembered_per_workspace():
    result = _run("""
      const box = {left:100, top:100, right:1000, bottom:600, width:900, height:500};
      move.writePlaces(storage, {
        'cell-inspector': {dock:'top', slot:'right', size:{w:420,h:440},
          padding:'compact', text:'scroll', locked:true, opacity:0.6, keepOpen:true},
      }, 'world');
      move.writePlaces(storage, {'cell-inspector': {dock:'left'}}, 'create');
      const world = move.readPlaces(storage, 'world');
      const create = move.readPlaces(storage, 'create');
      const other = move.readPlaces(storage, 'home');
      console.log(JSON.stringify({
        targets: [move.dropTarget(110, 102, box, 3), move.dropTarget(930, 102, box, 3),
          move.dropTarget(110, 598, box, 3), move.dropTarget(930, 598, box, 2),
          move.dropTarget(550, 350, box, 3)],
        world, create, other,
        sizes: move.SIZE_PRESETS,
      }));
    """)
    assert result["targets"] == [
        {"dock": "top", "slot": "left"},
        {"dock": "top", "slot": "right"},
        {"dock": "bottom", "slot": "left"},
        {"dock": "bottom", "slot": "right"},
        {"dock": "floating", "slot": None},
    ]
    assert result["world"] == {"cell-inspector": {
        "dock": "top", "slot": "right", "size": {"w": 420, "h": 440},
        "padding": "compact", "text": "scroll", "locked": True,
        "opacity": 0.6, "keepOpen": True}}
    assert result["create"] == {"cell-inspector": {"dock": "left"}}
    assert result["other"] == {}
    assert result["sizes"]["small"]["w"] < result["sizes"]["large"]["w"]
