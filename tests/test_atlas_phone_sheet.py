"""The Atlas plate's bottom sheet on a phone (web/atlas-phone-sheet.js), and
the quiet answer a flat world gives for a read it has no reader for yet
(web/shared-helpers.js notOnFlatWorld)."""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node runs the web modules")


def _node(module, script):
    path = (ROOT / "web" / module).as_posix()
    source = textwrap.dedent(f"""
        const mod = require({json.dumps(path)});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_the_sheet_folds_to_its_handle_opens_to_half_and_drags_to_the_whole_viewport():
    heights = _node("atlas-phone-sheet.js", """
      return ['collapsed', 'half', 'full'].map(stage => mod.bodyHeight(stage, 600, 60));
    """)
    # Half the viewport is handle and panel together; full is all of it.
    assert heights == [0, 240, 540]
    settled = _node("atlas-phone-sheet.js", """
      return [0, 100, 130, 239, 400, 539].map(height => mod.settle(height, 600, 60));
    """)
    assert settled == ["collapsed", "collapsed", "half", "half", "full", "full"]


def test_a_selection_under_the_sheet_scrolls_into_the_open_plate():
    moves = _node("atlas-phone-sheet.js", """
      const open = { top: 100, bottom: 400 };
      return [
        mod.scrollToClear({ top: 200, bottom: 220 }, open),
        mod.scrollToClear({ top: 450, bottom: 470 }, open),
        mod.scrollToClear({ top: 40, bottom: 60 }, open),
      ];
    """)
    # Already clear: no move. Under the sheet: up to the open part's middle.
    assert moves == [0, 210, -200]


def test_the_phone_layout_shows_one_tab_and_leaves_the_desktop_alone():
    css = (ROOT / "web" / "atlas-workspace.css").read_text(encoding="utf-8")
    phone = css[css.index("/* A phone (atlas-phone-sheet.js)"):]
    assert "@media (max-width: 760px)" in phone
    for rule in ('[data-sheet="collapsed"] > .atlas-label-panel',
                 '[data-sheet-tab="key"] > .atlas-label-panel > :not(.atlas-key-section)',
                 '[data-sheet-tab="labels"] > .atlas-label-panel .atlas-key-section',
                 ':not([data-sheet-tab="plate"]) > .atlas-plate-panel'):
        assert rule in phone, rule
    # Every sheet rule waits for the script's data-sheet, so a desktop
    # width keeps the corner panels exactly as they were.
    assert "#app .atlas-phone-sheet[hidden] { display: none; }" in phone
    editor = (ROOT / "web" / "atlas-label-editor.js").read_text(encoding="utf-8")
    assert "'atlas-label-section atlas-key-section'" in editor


def test_a_flat_worlds_refusal_is_recognised_and_said_quietly():
    said = _node("shared-helpers.js", """
      return [
        mod.notOnFlatWorld({ available: false, flat_world: true, reason: 'Not on flat worlds yet',
                             i18n: { reason: { key: 'Not on flat worlds yet', values: {} } } }),
        mod.notOnFlatWorld({ available: false, reason: 'Something else' }),
        mod.notOnFlatWorld({ realms: [] }),
        mod.notOnFlatWorld(null),
      ];
    """)
    assert said == ["Not on flat worlds yet", "", "", ""]
