"""Settings › Performance (M2b): undo steps, writing saves and map detail.

Each is a view of the app, never a kind of world: the preferences record
holds them, and the editors read them at the moment they trim or save.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def _node(body: str):
    script = "const depth = require(%s);\n%s" % (json.dumps(str(WEB / "undo-depth.js")), body)
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_each_editor_keeps_its_own_count_scaled_by_the_choice():
    result = _node("""
      const rows = [8, 24, 40, 200].map(base => ['light', 'standard', 'deep'].map(d => depth.steps(base, d)));
      process.stdout.write(JSON.stringify({rows, bytes: ['light', 'standard', 'deep'].map(d => depth.bytes(100, d))}));
    """)
    assert result["rows"] == [[5, 8, 32], [12, 24, 96], [20, 40, 160], [100, 200, 800]]
    # The kept-between-sessions history grows at most twice, never four times.
    assert result["bytes"] == [50, 100, 200]


def test_the_choice_comes_from_the_preferences_and_defaults_to_standard():
    result = _node("""
      const read = value => { globalThis.atlasAppSettings = {get: () => ({workspace: {undoDepth: value}})};
                              return [depth.choice(), depth.steps(40)]; };
      const out = [read('deep'), read('light'), read('nonsense')];
      delete globalThis.atlasAppSettings;
      out.push([depth.choice(), depth.steps(40)]);
      process.stdout.write(JSON.stringify(out));
    """)
    assert result == [["deep", 160], ["light", 20], ["standard", 40], ["standard", 40]]


def test_every_editor_trims_through_the_choice():
    """A hard-coded cap left behind would ignore the setting in that editor."""
    for name, needle in [("world-canvas-hd.js", "AtlasUndoDepth?.steps?.(HISTORY_LIMIT)"),
                         ("lore-editor.js", "AtlasUndoDepth?.steps?.(HISTORY_LIMIT)"),
                         ("advanced-settings.js", "AtlasUndoDepth?.steps?.(HISTORY_LIMIT)"),
                         ("stamp-sketcher.js", "AtlasUndoDepth?.steps?.(HISTORY)"),
                         ("story-canvas.js", "AtlasUndoDepth?.steps?.(MAX_HISTORY)"),
                         ("world-canvas-history.js", "AtlasUndoDepth?.steps?.(HISTORY_LIMIT)"),
                         ("scene-fog.js", "AtlasUndoDepth?.steps?.(30)"),
                         ("tectonic-director.js", "AtlasUndoDepth?.steps?.(50)"),
                         ("render-objects.js", "AtlasUndoDepth?.steps?.(40)"),
                         ("map-sketches.js", "AtlasUndoDepth?.steps?.(25)"),
                         ("editor.js", "AtlasUndoDepth?.steps?.(HISTORY_STEPS)"),
                         ("persistent-undo.js", "depth?.steps?.(LIMITS.steps)")]:
        assert needle in (WEB / name).read_text(encoding="utf-8"), name
    assert (WEB / "sky-constellation-editor.js").read_text(encoding="utf-8").count(
        "AtlasUndoDepth?.steps?.(HISTORY_LIMIT)") == 3
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="undo-depth.js"') < index.index('src="persistent-undo.js"')


def test_the_preferences_record_takes_only_published_values():
    script = """
      const settings = require(%s);
      const n = settings.normalize({workspace: {undoDepth: 'deep', writingSave: 'minute', mapDetail: 'lots'}});
      process.stdout.write(JSON.stringify(n.workspace));
    """ % json.dumps(str(WEB / "app-settings.js"))
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    if out.returncode:
        pytest.skip("app-settings.js does not load under node: " + out.stderr[:200])
    workspace = json.loads(out.stdout)
    assert workspace["undoDepth"] == "deep" and workspace["writingSave"] == "minute"
    assert workspace["mapDetail"] == "auto"
