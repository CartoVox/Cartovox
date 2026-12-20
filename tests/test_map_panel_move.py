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


# The page's own MutationObserver, with a fuse: an observer called hundreds of
# times without the page reaching another task is a loop. The fuse disconnects
# it and counts the trip, so a regression fails this test instead of hanging
# the browser.
MUTATION_FUSE = """
(() => {
  const Native = window.MutationObserver;
  let calls = 0;
  window.__mutationStorms = 0;
  const reset = () => { calls = 0; setTimeout(reset, 0); };
  reset();
  window.MutationObserver = class extends Native {
    constructor(callback) {
      super((rows, observer) => {
        if (++calls > 500) { window.__mutationStorms += 1; observer.disconnect(); return; }
        callback(rows, observer);
      });
    }
  };
})();
"""


def test_a_closed_and_removed_sheet_does_not_reattach_itself_forever(playwright_browser):
    """The ringworld's folded belt hung the page after "Choose sector detail".

    The belt is a modal dialog that removes itself as it closes. A tooltip
    shown inside it (ui-hints.js puts tips in the top-layer dialog) is later
    moved back to the page, a childList change on the detached dialog. The
    sheet's watcher re-attached it; its grip could never be connected again,
    so each attach added another resize handle to the dialog, which woke the
    watcher again: an endless chain of microtasks on the page's main thread.
    """
    page = playwright_browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        page.route("**/*", lambda route: route.abort())
        page.set_content("""<main id="app"><section id="tab-studio" class="tab-view active">
          <div class="studio-layout" style="position:relative;width:1200px;height:800px">
            <div id="map-viewport" style="width:1200px;height:800px"></div>
          </div></section></main>""")
        page.add_script_tag(content=MUTATION_FUSE)
        page.add_script_tag(content=MODULE.read_text())
        result = page.evaluate("""async () => {
          const settle = () => new Promise(resolve => setTimeout(resolve, 50));
          const tip = document.createElement('div');
          tip.className = 'ui-tip';
          document.body.append(tip);
          const handles = [];
          for (let round = 0; round < 2; round++) {
            const dialog = document.createElement('dialog');
            dialog.id = 'folded-belt';
            const header = document.createElement('header');
            header.className = 'panel-title-row';
            const title = document.createElement('h2');
            title.textContent = 'Folded belt';
            header.append(title);
            dialog.append(header, document.createElement('p'));
            dialog.addEventListener('close', () => dialog.remove(), {once: true});
            document.body.append(dialog);
            dialog.showModal();
            await settle();
            dialog.append(tip);
            await settle();
            dialog.close();
            await settle();
            document.body.append(tip);
            await settle();
            handles.push(dialog.querySelectorAll(':scope > .map-panel-resize').length);
          }
          const live = document.createElement('dialog');
          live.id = 'folded-belt';
          live.innerHTML = '<header><h2>Folded belt</h2></header><p></p>';
          document.body.append(live);
          live.showModal();
          await settle();
          live.append(document.createElement('p'));
          await settle();
          return {storms: window.__mutationStorms, handles,
            live: live.querySelectorAll(':scope > .map-panel-resize').length,
            grips: live.querySelectorAll('.map-panel-grip').length};
        }""")
    finally:
        page.close()
    assert result["storms"] == 0
    assert result["handles"] == [1, 1]
    # A sheet that is still open keeps one handle and one grip as it grows.
    assert result["live"] == 1 and result["grips"] == 1


def test_panels_open_over_the_map_and_never_move_it(playwright_browser):
    """Owner, 17 Dec: the place inspector and Sculpt terrain pushed the map aside.

    The map lost 416 px and its top and bottom bands, and every open and close
    re-fetched the visible tiles at the new size. Docked or floating, a panel
    now lies over the map; Sculpt opens floating in the map's top-left corner.
    """
    page = playwright_browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        page.route("**/*", lambda route: route.abort())
        page.set_content("""<style>.hidden{display:none}</style>
          <main id="app"><section id="tab-studio" class="tab-view active">
          <div class="studio-layout" style="position:relative;width:1200px;height:800px">
            <div id="map-viewport" style="width:1200px;height:800px">
              <aside id="cell-inspector" class="cell-inspector hidden world-tool-drawer">
                <div class="cell-inspector-head"><strong>Inspecting</strong></div><p>Here</p></aside>
              <aside id="climate-lab-panel" class="climate-lab-panel hidden world-tool-drawer">
                <div class="explorer-panel-head"><strong>Climate</strong></div><p>Lab</p></aside>
            </div>
            <details id="editor-toolbar" class="hidden"><summary>Sculpt terrain</summary><p>Tools</p></details>
          </div></section></main>""")
        page.add_script_tag(content=MODULE.read_text())
        result = page.evaluate("""async () => {
          const settle = () => new Promise(resolve => setTimeout(resolve, 50));
          const layout = document.querySelector('.studio-layout');
          const move = window.AtlasMapPanelMove.controller();
          const viewport = document.getElementById('map-viewport');
          const state = id => {
            move.sync();
            const panel = document.getElementById(id), box = viewport.getBoundingClientRect();
            return {dock: panel.dataset.panelDock || null, docks: layout.classList.contains('has-panel-docks'),
              map: [box.x, box.y, box.width, box.height],
              x: parseFloat(panel.style.getPropertyValue('--panel-x')),
              y: parseFloat(panel.style.getPropertyValue('--panel-y')),
              w: parseFloat(panel.style.getPropertyValue('--panel-w'))};
          };
          const open = async id => {
            const panel = document.getElementById(id);
            panel.classList.remove('hidden'); if (panel.tagName === 'DETAILS') panel.open = true;
            await settle(); return state(id);
          };
          const shut = async id => { document.getElementById(id).classList.add('hidden'); await settle(); };
          const closed = state('cell-inspector');
          const inspector = await open('cell-inspector'); await shut('cell-inspector');
          const lab = await open('climate-lab-panel'); await shut('climate-lab-panel');
          const sculpt = await open('editor-toolbar');
          document.getElementById('editor-toolbar').classList.add('is-minimized');
          await settle();
          const folded = state('editor-toolbar');
          document.getElementById('editor-toolbar').classList.remove('is-minimized');
          await settle();
          const unfolded = state('editor-toolbar');
          return {closed, inspector, lab, sculpt, folded, unfolded};
        }""")
    finally:
        page.close()
    for name in ("inspector", "lab", "sculpt"):
        assert result[name]["docks"] is False, (name, result[name])
        assert result[name]["map"] == result["closed"]["map"], (name, result[name])
    assert result["inspector"]["dock"] == "left" and result["lab"]["dock"] == "left"
    assert result["sculpt"]["dock"] == "floating", result["sculpt"]
    # Floating Sculpt starts near the map's top-left, not centred on it.
    assert result["sculpt"]["x"] < 100 and result["sculpt"]["y"] < 150, result["sculpt"]
    # Hide controls folds the floating sheet to the icon rail, so the map
    # beside it stays free for the brush. Unfolding restores the workbench.
    assert result["folded"]["w"] == 64, result["folded"]
    assert result["folded"]["map"] == result["closed"]["map"], result["folded"]
    assert result["unfolded"]["w"] == result["sculpt"]["w"], result["unfolded"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_placed_panel_drops_the_offsets_its_controller_left_inline():
    """A continent card took an inline top under the task rail while it stood
    at home; docked, that top beat the dock's inset and the rail covered the
    card's close button (1.3.1). Placing a panel clears those offsets and
    keeps everything else the controller wrote."""
    result = _run("""
      const props = new Map([['top', '56px'], ['max-height', '739px'], ['left', '8px'], ['color', 'red']]);
      const node = {id: 'continent-dossier', style: {
        getPropertyValue: name => props.get(name) || '',
        setProperty: (name, value) => props.set(name, value),
        removeProperty: name => props.delete(name),
      }};
      move.position(node, {left: 94, top: 118, width: 400, height: 739});
      process.stdout.write(JSON.stringify(Object.fromEntries(props)));
    """)
    assert "top" not in result and "max-height" not in result and "left" not in result
    assert result["color"] == "red"
    assert result["--panel-x"] == "94px" and result["--panel-y"] == "118px"
