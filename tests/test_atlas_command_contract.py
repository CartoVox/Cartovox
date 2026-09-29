"""The command palette: what it lists, how it groups, what it calls things."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PALETTE = (ROOT / "web" / "atlas-command.js").read_text(encoding="utf-8")
SURVEY = (ROOT / "web" / "survey-sheet.css").read_text(encoding="utf-8")


def test_a_controls_name_never_carries_the_hint_mark():
    """The hint layer appends an "i" button to labels; the palette once read
    it as part of the name ("Remains visible in later erasi")."""
    assert "function plainCaption" in PALETTE
    assert ".hint-mark, .ui-tip" in PALETTE
    assert PALETTE.count("plainCaption(") >= 3


def test_results_are_grouped_once_each_in_order_of_best_match():
    body = PALETTE[PALETTE.index("function render()"):PALETTE.index("function paintCursor()")]
    assert "order.indexOf(groupOf(a)) - order.indexOf(groupOf(b))" in body
    assert "rank || b.value - a.value" in body


def test_the_compendium_still_answers_to_its_old_name():
    """The Write workspace's Compendium was the Codex; "codex" still finds it."""
    assert "dossier: 'Compendium'" in PALETTE
    keywords = re.search(r"const TAB_KEYWORDS = Object\.freeze\(\{([^}]*)\}", PALETTE).group(1)
    assert re.search(r"dossier: '[^']*\bcodex\b", keywords)
    assert "keywords: TAB_KEYWORDS[tab]" in PALETTE
    body = PALETTE[PALETTE.index("function render()"):PALETTE.index("function paintCursor()")]
    assert "score(query, cmd.keywords || '')" in body


def test_the_name_keeps_its_share_of_the_row_and_the_hint_is_the_one_shortened():
    row = re.search(r"\.cmdk-row \{([^}]*)\}", SURVEY).group(1)
    assert "grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr)" in row
    hint = re.search(r"\.cmdk-hint \{([^}]*)\}", SURVEY).group(1)
    assert "text-overflow: ellipsis" in hint and "max-width" not in hint
    assert ".cmdk-hint { max-width" not in SURVEY


def test_map_measurement_has_one_persistent_owner():
    """Resolution belongs to the map dock, including in fullscreen.

    The context row used to copy the same long sentence above the map, so the
    author saw an identical measurement at both the top and bottom edge.
    """
    body = PALETTE[PALETTE.index("function syncMeta()"):
                   PALETTE.index("function tick()")]
    assert "map-resolution-summary" not in body
    assert "tab-studio" not in body
    assert "tab-archive" in body


def test_world_chip_names_the_world_without_repeating_its_revision():
    body = PALETTE[PALETTE.index("function syncChip()"):
                   PALETTE.index("/* --- the ambient desk")]
    assert "active_revision" not in body
    assert "world-chip-rev" not in PALETTE
