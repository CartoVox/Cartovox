"""Layout zones are named by what they are for, never by what they say.

The design audit of 2026-10-01 found the Layout drawer offering "More",
"Lenses" and "No historical eras yet" -- the last on a Chronicle that had
eras. The drawer read each zone's heading once, when the page loaded, and
kept it; and a page heading without an id used its text as its key, so the
zone changed identity as soon as the heading did.

These tests hold the fix: a fixed name per zone key (layout-presets.js
`ZONE_LABELS`, plus the shell's own catalogue), headings keyed by their tab,
and nothing in the naming path that reads a zone's text.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
SHELL = (WEB / "dashboard-shell.js").read_text(encoding="utf-8")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def _node(script):
    source = textwrap.dedent(f"""
        const presets = require({json.dumps((WEB / 'layout-presets.js').as_posix())});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


class _Zones(HTMLParser):
    """The static zones the shell discovers in the shipped page: every
    `details[id]` and every `.page-head` inside a `.tab-view`."""

    def __init__(self):
        super().__init__()
        self.stack = []          # (tag, tab id or None)
        self.details = []        # (id, attrs)
        self.heads = set()       # tab ids that carry a page heading

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        tab = self.stack[-1][1] if self.stack else None
        if "tab-view" in classes and attrs.get("id", "").startswith("tab-"):
            tab = attrs["id"][4:]
        if tab and tag == "details" and attrs.get("id"):
            self.details.append((attrs["id"], attrs))
        if tab and "page-head" in classes and not attrs.get("id"):
            self.heads.add(tab)
        if tag not in {"br", "img", "input", "hr", "meta", "link", "source",
                       "wbr", "col", "area", "base", "embed", "param",
                       "track", "use", "path", "circle", "rect", "line",
                       "polyline", "polygon", "stop", "ellipse"}:
            self.stack.append((tag, tab))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return


def _static_zones():
    parser = _Zones()
    parser.feed(INDEX)
    return parser


def _catalog_keys():
    block = SHELL[SHELL.index("const LAYOUT_REGION_CATALOG"):]
    block = block[:block.index("]);")]
    return set(re.findall(r"key: '([^']+)'", block))


@pytest.mark.skipif(not NODE, reason="node is required")
def test_every_static_zone_in_the_shipped_page_has_a_fixed_name():
    """A new `<details id>` in a workspace becomes a Layout zone. It must be
    named on purpose -- in ZONE_LABELS, or by `data-layout-label` -- rather
    than fall through to its id."""
    labels = _node("return presets.ZONE_LABELS;")
    zones = _static_zones()
    unnamed = sorted(
        f"region:{identifier}" for identifier, attrs in zones.details
        if f"region:{identifier}" not in labels
        and not attrs.get("data-layout-label")
        and not attrs.get("data-collapse-label"))
    assert unnamed == [], (
        "name these Layout zones in layout-presets.js ZONE_LABELS: "
        f"{unnamed}")
    headings = sorted(f"region:{tab}-heading" for tab in zones.heads)
    # The Library heading is in the shell's catalogue under its own key.
    missing = [key for key in headings
               if key not in labels and key != "region:archive-heading"]
    assert missing == [], f"page headings without a fixed name: {missing}"
    assert zones.heads, "the parser found no page headings at all"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_name_never_comes_from_a_zones_content():
    """The fixed table wins over every attribute, and a zone missing from it
    is named from what the markup says it is for, never its text."""
    result = _node("""
      return {
        fixed: presets.zoneLabel('region:chronicle-heading',
                                 {ariaLabel: 'No historical eras yet'}),
        menu: presets.zoneLabel('region:write-more', {}),
        attribute: presets.zoneLabel('region:new-panel',
                                     {layoutLabel: 'New panel', id: 'x'}),
        id: presets.zoneLabel('region:render-new-thing', {id: 'render-new-thing'}),
        none: presets.zoneLabel('region:x', {}),
      };
    """)
    assert result == {
        "fixed": "Chronicle heading",
        "menu": "Manuscript: More menu",
        "attribute": "New panel",
        "id": "Render new thing",
        "none": "Workspace area",
    }


def test_the_shell_reads_no_heading_or_summary_text_to_name_a_zone():
    block = SHELL[SHELL.index("function regionLabel("):]
    block = block[:block.index("\n  }\n")]
    for forbidden in ("readableText", "textContent", "summary", "h1", "h2",
                      ".eyebrow"):
        assert forbidden not in block, (
            f"regionLabel reads {forbidden}: a zone would be named by what it "
            "currently says")
    assert "LayoutPresets.zoneLabel(key" in block


def test_a_page_heading_is_keyed_by_its_tab_not_its_text():
    """The key is the identity a hidden choice is saved under. A key made of
    the heading's text was a different zone once the Chronicle had eras."""
    assert "derivedLayoutKey('region', [tab, 'heading'], seen)" in SHELL


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_fixed_names_are_unique_and_never_collide_with_the_catalogue():
    labels = _node("return presets.ZONE_LABELS;")
    names = list(labels.values())
    assert len(names) == len(set(names)), "two zones share a name"
    assert not set(labels) & _catalog_keys()
    for name in names:
        assert name == name.strip() and name[0].isupper(), name
        assert not re.search(r"\b(yet|none|loading|working)\b", name, re.I), (
            f"{name!r} reads like a state, not a purpose")


def test_advanced_setting_groups_carry_their_schema_title_as_their_name():
    source = (WEB / "advanced-settings.js").read_text(encoding="utf-8")
    assert 'data-layout-label="${escapeHtml(groupTitle(group.name))}"' in source
