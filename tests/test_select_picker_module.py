"""The searchable picker for long selects: its filter, keyboard and placement.

The browser journeys (tests/e2e/test_select_picker_flow.py) drive the real
picker; these hold the pure rules it is built from, in Node.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "select-picker.js").as_posix()
    source = textwrap.dedent(f"""
        const picker = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        process.stdout.write(JSON.stringify(result));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


ROWS = """
    const rows = [
      { index: 0, value: '', label: 'None', group: '', disabled: false },
      { index: 1, value: 'a', label: 'Ærindale', group: 'North', disabled: false },
      { index: 2, value: 'b', label: 'Old Port of Éa', group: 'North', disabled: true },
      { index: 3, value: 'c', label: 'Port   Sable', group: 'South', disabled: false },
      { index: 4, value: 'd', label: 'Sable Keep', group: 'South', disabled: false },
      { index: 5, value: 'e', label: 'Ferry', group: 'South', disabled: true },
    ];
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_filter_folds_accents_and_needs_every_word_in_any_order():
    result = _run(ROWS + """
        const labels = query => picker.filterOptions(rows, query).map(row => row.label);
        return {
          all: labels('').length, blank: labels('   ').length,
          accent: labels('aer'), upper: labels('ÉA'), words: labels('sable port'),
          spaces: labels('port  sable'), none: labels('zz'),
          order: labels('a'), fold: picker.fold('  Straße  ŒUVRE Ån '),
        };
    """)
    assert result["all"] == 6 and result["blank"] == 6
    assert result["accent"] == ["Ærindale"]
    assert result["upper"] == ["Old Port of Éa"]
    assert result["words"] == ["Port   Sable"]
    assert result["spaces"] == ["Port   Sable"]
    assert result["none"] == []
    # The select's own order is kept, so its groups stay together.
    assert result["order"] == ["Ærindale", "Old Port of Éa", "Port   Sable", "Sable Keep"]
    assert result["fold"] == "strasse oeuvre an"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_keyboard_skips_disabled_rows_and_stops_at_the_ends():
    result = _run(ROWS + """
        return {
          down: picker.step(rows, 1, 1), up: picker.step(rows, 3, -1),
          last: picker.step(rows, 4, 1), first: picker.step(rows, 0, -1),
          page: picker.step(rows, 0, 10), pageUp: picker.step(rows, 4, -10),
          fromNothing: picker.step(rows, -1, 1), fromNothingUp: picker.step(rows, -1, -1),
          empty: picker.step([], -1, 1), allOff: picker.step([rows[2], rows[5]], -1, 1),
          startCurrent: picker.startIndex(rows, 3), startDisabled: picker.startIndex(rows, 2),
          startMissing: picker.startIndex(rows, 9),
        };
    """)
    assert result["down"] == 3          # past the disabled "Old Port of Éa"
    assert result["up"] == 1
    assert result["last"] == 4          # "Ferry" is disabled, so the end is "Sable Keep"
    assert result["first"] == 0
    assert result["page"] == 4 and result["pageUp"] == 0
    assert result["fromNothing"] == 0 and result["fromNothingUp"] == 4
    assert result["empty"] == -1 and result["allOff"] == -1
    assert result["startCurrent"] == 3
    assert result["startDisabled"] == 0 and result["startMissing"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_placement_keeps_the_list_inside_the_window():
    result = _run("""
        const viewport = { width: 1280, height: 720 };
        const at = (top, left = 700, width = 260) => ({ top, bottom: top + 30, left, width });
        return {
          below: picker.placement({ anchor: at(100), viewport, contentHeight: 2000 }),
          above: picker.placement({ anchor: at(640), viewport, contentHeight: 2000 }),
          short: picker.placement({ anchor: at(600), viewport, contentHeight: 60 }),
          right: picker.placement({ anchor: at(100, 1200, 200), viewport, contentHeight: 300 }),
          narrow: picker.placement({ anchor: at(300, 20, 350), viewport: { width: 390, height: 844 }, contentHeight: 900 }),
          squeezed: picker.placement({ anchor: at(2), viewport: { width: 800, height: 120 }, contentHeight: 900 }),
        };
    """)
    below, above, short = result["below"], result["above"], result["short"]
    assert below == {"left": 700, "top": 134, "width": 260, "maxHeight": 360, "above": False}
    # Near the bottom there is more room above: it opens upwards, bounded.
    assert above["above"] is True and above["top"] + above["maxHeight"] <= 640 and above["top"] >= 8
    # A short list that fits below stays below even near the edge.
    assert short["above"] is False and short["top"] + short["maxHeight"] <= 720 - 8
    # Pushed in from the right edge, and never wider than the window.
    assert result["right"]["left"] + result["right"]["width"] <= 1280 - 8
    assert result["narrow"]["width"] == 350 and result["narrow"]["left"] + 350 <= 390 - 8
    squeezed = result["squeezed"]
    assert squeezed["top"] >= 8 and squeezed["top"] + squeezed["maxHeight"] <= 120 - 8


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_only_long_single_selects_want_the_picker():
    result = _run("""
        const select = (count, extra = {}) => ({
          tagName: 'SELECT', multiple: false, size: 0, disabled: false,
          options: { length: count }, attrs: {}, ...extra,
          hasAttribute(name) { return name in this.attrs; },
          getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; },
          matches() { return Boolean(this.fieldsetOff); },
        });
        return {
          short: picker.wants(select(40)), long: picker.wants(select(41)),
          multiple: picker.wants(select(300, { multiple: true })),
          listbox: picker.wants(select(300, { size: 6 })),
          disabled: picker.wants(select(300, { disabled: true })),
          fieldset: picker.wants(select(300, { fieldsetOff: true })),
          native: picker.wants(select(300, { attrs: { 'data-native-menu': '' } })),
          ownThreshold: picker.wants(select(12, { attrs: { 'data-picker-threshold': '10' } })),
          notSelect: picker.wants({ tagName: 'INPUT' }),
          threshold: picker.THRESHOLD,
        };
    """)
    assert result["threshold"] == 40
    assert result["short"] is False and result["long"] is True
    assert not any(result[key] for key in ("multiple", "listbox", "disabled", "fieldset", "native", "notSelect"))
    assert result["ownThreshold"] is True


@pytest.mark.parametrize("page", ["index.html", "scene-studio.html", "settlement-import.html"])
def test_every_page_with_long_selects_loads_the_picker(page):
    html = (WEB / page).read_text(encoding="utf-8")
    assert 'select-picker.js"' in html
    assert 'select-picker.css"' in html
