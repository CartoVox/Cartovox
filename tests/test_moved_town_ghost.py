"""A moved town leaves nothing on the map once its move is gone.

A V16.1 tester dragged a town in Sculpt, took the move back, and the map kept
a selection cross where the town stood, with the move's coral old cell and
green new cell (world/feature_civilization.py _preview) painted beside it.
The move's picture was a copy held beside the edit; it is now looked up by
the edit's id and drawn only while that edit waits and the Sculptor is out,
and a town the drag itself selected is let go with its move.
"""
from functools import partial
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from node_helpers import run_commonjs

ROOT = Path(__file__).resolve().parents[1]
LANDMARKS = (ROOT / "web" / "sculpt-landmarks.js").as_posix()
EDITOR_PATH = ROOT / "web" / "editor.js"
EDITOR = EDITOR_PATH.read_text(encoding="utf-8")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required")

run = partial(run_commonjs, LANDMARKS, binding="api")

MOVE = {"id": "op-move", "domain": "civilization", "action": "move",
        "feature_id": "civilization:settlement:t4", "feature_name": "Castelnelle",
        "lat": 10, "lon": 5, "target_lat": 8, "target_lon": 5}


def test_a_staged_picture_shows_only_while_its_edit_waits_and_the_sculptor_is_out():
    result = run(f"""
      const move = {json.dumps(MOVE)};
      const previews = new Map([['op-move', 'data:move'], ['op-gone', 'data:gone']]);
      const pending = edits => ({{feature_removals: edits, elevation_nudges: [], custom_pois: []}});
      return {{
        waiting: api.stagedPreview(pending([move]), previews, 'op-move'),
        removed: api.stagedPreview(pending([]), previews, 'op-move'),
        off: api.stagedPreview(pending([{{...move, enabled: false}}]), previews, 'op-move'),
        closed: api.stagedPreview(pending([move]), previews, 'op-move', {{open: false}}),
        none: api.stagedPreview(pending([move]), previews, null),
        unknown: api.stagedPreview(pending([{{...move, id: 'op-new'}}]), previews, 'op-new'),
        kept: api.stagedPreview({{elevation_nudges: [{{id: 'op-gone'}}]}}, previews, 'op-gone'),
      }};
    """)
    assert result == {"waiting": "data:move", "removed": None, "off": None,
                      "closed": None, "none": None, "unknown": None,
                      "kept": "data:gone"}


def test_a_drag_lets_go_of_its_town_only_when_its_move_is_gone():
    result = run(f"""
      const drag = {{featureId: 'civilization:settlement:t4', operationId: 'op-move'}};
      const move = {json.dumps(MOVE)};
      return [
        api.dragSelectionLapsed(drag, {{feature_removals: [move]}}, drag.featureId),
        api.dragSelectionLapsed(drag, {{feature_removals: []}}, drag.featureId),
        // Switched off, the move still waits in the list.
        api.dragSelectionLapsed(drag, {{feature_removals: [{{...move, enabled: false}}]}}, drag.featureId),
        // The author has since selected something else: theirs to keep.
        api.dragSelectionLapsed(drag, {{feature_removals: []}}, 'civilization:settlement:C1'),
        api.dragSelectionLapsed(null, {{feature_removals: []}}, drag.featureId),
      ];
    """)
    assert result == [False, True, False, False, False]


def _run_editor(body):
    """Run `body` against a bare MapEditor whose DOM is a few stub elements."""
    script = r'''
const fs = require('fs'), vm = require('vm');
const element = id => ({ id, attrs: {}, innerHTML: '', src: '',
  classList: { set: new Set(['hidden']),
    add(name) { this.set.add(name); }, remove(name) { this.set.delete(name); },
    toggle(name, on) { if (on) this.set.add(name); else this.set.delete(name); },
    contains(name) { return this.set.has(name); } },
  setAttribute(name, value) { this.attrs[name] = value; if (name === 'src') this.src = value; },
  getAttribute(name) { return name === 'src' ? (this.src || null) : this.attrs[name]; },
  removeAttribute(name) { delete this.attrs[name]; if (name === 'src') this.src = ''; } });
const nodes = {};
for (const id of ['sculpt-map-overlay', 'sculpt-delta-overlay', 'sculpt-result-overlay',
  'feature-selection-overlay', 'settlement-fit-overlay', 'active-map-img', 'editor-toolbar']) {
  nodes[id] = element(id);
}
nodes['editor-toolbar'].open = true;
const document = { getElementById: id => nodes[id] || null,
  querySelectorAll: () => [], querySelector: () => null };
const window = {
  AtlasMapGeometry: {
    geoRectInLayout: () => ({ left: 0, top: 0, width: 720, height: 360 }),
    latLonToPoint: (rect, lat, lon) => ({ x: lon, y: lat }),
    plateMarkMarkup: (point, inner) => `<g class="mark">${inner}</g>`,
  },
};
const sandbox = { window, document, console, structuredClone, globalThis: {} };
vm.createContext(sandbox);
sandbox.globalThis = sandbox;
vm.runInContext(fs.readFileSync(LANDMARKS, 'utf8'), sandbox);
window.AtlasSculptLandmarks = sandbox.AtlasSculptLandmarks;
const Editor = vm.runInContext(fs.readFileSync(EDITOR, 'utf8') + ';MapEditor', sandbox);
const editor = Object.create(Editor.prototype);
Object.assign(editor, {
  currentWorldId: 'w', previewVisible: true, appliedEdits: [], drawnRealms: [],
  pendingEdits: { elevation_nudges: [], feature_removals: [], custom_pois: [], region_briefs: [] },
  history: [], redoStack: [], regionTerrain: new Map(), featurePreviewOverlays: new Map(),
  featureActionId: null, selectedFeatureOverlay: null, dragSelection: null,
  selectedFeature: null, featureCandidates: [], _featureSelectionSequence: 0,
  _featureCivilizationSequence: 0,
});
for (const name of ['fitOverlay', 'fitGestureReadout', 'syncLandmarkOverlay', 'layoutLive',
  'scheduleBrushCursor', 'updateEditsBadge', 'renderFeatureSelection', 'updateToolControls',
  'flashFeedback', 'renderPendingList', 'renderPreviewSummary', 'updateWorkflow',
  'scheduleStampDraft']) editor[name] = () => {};
editor.prospectiveOperation = () => null;
editor.roadsMarkup = () => '';
editor.plateMotionMarkup = () => '';
editor.mountainGuideMarkup = () => '';
editor.settlementFitShown = () => false;
editor.riverLineApi = () => null;
editor.historyFeedback = () => '';
const town = { id: 'civilization:settlement:t4', domain: 'civilization', type: 'settlement',
  name: 'Castelnelle', anchor: { latitude: 10, longitude: 5 } };
const move = MOVE;
// Staging a move as the panel and the drag both do (stageSettlementFeatureAction).
const stage = ({ byDrag }) => {
  editor.selectedFeature = { ...town };
  editor.selectedFeatureOverlay = 'data:selection';
  const operation = editor.recordOperation('feature_removals', { ...move });
  editor.featurePreviewOverlays.set(operation.id, 'data:move');
  editor.featureActionId = operation.id;
  editor.dragSelection = byDrag ? { featureId: town.id, operationId: operation.id } : null;
  editor.syncPreviewOverlay();
};
const picture = () => {
  editor.syncPreviewOverlay();
  const raster = nodes['feature-selection-overlay'];
  return { raster: raster.classList.contains('hidden') ? null : raster.src,
    cross: nodes['sculpt-map-overlay'].innerHTML.includes('feature-selection-marker'),
    selected: editor.selectedFeature?.id || null };
};
const out = {};
BODY
process.stdout.write(JSON.stringify(out));
'''.replace('LANDMARKS', json.dumps(LANDMARKS)).replace(
        'EDITOR', json.dumps(str(EDITOR_PATH))).replace(
        'MOVE', json.dumps(MOVE)).replace('BODY', body)
    done = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_undoing_a_dragged_move_restores_the_map_from_before_the_drag():
    result = _run_editor('''
      stage({ byDrag: true });
      out.staged = picture();
      editor.undo();
      out.undone = picture();
    ''')
    assert result["staged"] == {"raster": "data:move", "cross": True,
                                "selected": "civilization:settlement:t4"}
    assert result["undone"] == {"raster": None, "cross": False, "selected": None}


def test_removing_a_move_from_the_edits_list_takes_its_picture_with_it():
    result = _run_editor('''
      stage({ byDrag: false });
      editor.removePendingOperation('feature_removals', 0);
      out.removed = picture();
      editor.undo();
      out.back = picture();
    ''')
    # The author selected the town themselves: it stays selected, its own
    # highlight in place of the move's coral and green cells.
    assert result["removed"] == {"raster": "data:selection", "cross": True,
                                 "selected": "civilization:settlement:t4"}
    assert result["back"]["raster"] == "data:move"


def test_switching_a_move_off_or_closing_the_sculptor_hides_its_picture():
    result = _run_editor('''
      stage({ byDrag: true });
      editor.pendingEdits.feature_removals[0].enabled = false;
      out.off = picture();
      editor.pendingEdits.feature_removals[0].enabled = true;
      nodes['editor-toolbar'].open = false;
      out.closed = picture();
      nodes['editor-toolbar'].open = true;
      out.reopened = picture();
    ''')
    assert result["off"]["raster"] == "data:selection"
    assert result["closed"] == {"raster": None, "cross": False,
                                "selected": "civilization:settlement:t4"}
    assert result["reopened"]["raster"] == "data:move"


def test_discard_lets_go_of_the_selection_and_redraws_the_map():
    start = EDITOR.index("const btnClear = document.getElementById('btn-clear-edits');")
    handler = EDITOR[start:EDITOR.index("this.listen(document.getElementById('btn-undo-edit')", start)]
    assert "this.featurePreviewOverlays.clear();" in handler
    assert "this.markerDrag = null;" in handler
    assert "this.clearFeatureSelection();" in handler
    assert "this.refreshLandmarks();" in handler
    # The picture is never held apart from its edit again.
    assert "featureActionOverlay" not in EDITOR


def test_moving_the_map_only_measures_the_plate_for_visible_sculpt_pictures():
    result = _run_editor('''
      let reads = 0;
      const fitted = [];
      editor.plateRect = () => { reads++; return {width: 720, height: 360}; };
      editor.fitOverlay = node => { if (node) fitted.push(node.id); };
      editor.fitOverlays();
      out.idle = reads;
      nodes['feature-selection-overlay'].classList.remove('hidden');
      nodes['sculpt-map-overlay'].classList.remove('hidden');
      editor.fitOverlays();
      out.shown = reads;
      out.fitted = fitted;
    ''')
    assert result == {"idle": 0, "shown": 1,
                      "fitted": ["sculpt-map-overlay", "feature-selection-overlay"]}
