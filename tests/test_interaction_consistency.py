"""One look and one vocabulary per meaning across the working screens.

The hands-on review of 24 October 2026 (Session 5) found the same meaning
drawn several ways from one workspace to the next: a selected tab as a gold
underline, a filled tile or a green card edge; an enabled secondary button in
the same grey as a disabled one; Move to trash the widest outlined button
beside Open and Play; headings swinging between a 30px serif and a 14px
sans; four different save lines. These hold the shared answer in place:
tokens in styles.css, the components that read them, and the surfaces the
review named.
"""
import re
from pathlib import Path

import pytest

from node_helpers import run_commonjs
from test_theme_tokens import (SURFACE_TOKENS, THEME_SELECTORS, _contrast, _rgb,
                               _tokens, _without_comments)

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def source(name):
    return (WEB / name).read_text(encoding="utf-8")


def css(name):
    return _without_comments(source(name))


def rule(sheet, selector):
    """The body of the first rule whose selector list contains `selector`."""
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css(sheet)):
        if selector in " ".join(match.group(1).split()):
            return match.group(2)
    raise AssertionError(f"{selector} not found in {sheet}")


# --- state language (U10) ------------------------------------------------

STATE_TOKENS = ("--state-selected-ink", "--state-selected-edge", "--state-selected-tint",
                "--state-selected-line", "--state-edge-width", "--state-available-ink",
                "--state-disabled-ink", "--state-disabled-fill", "--state-expand-mark")


# --- action priority (U09) -----------------------------------------------


# --- heading scale (U11) -------------------------------------------------

HEADING_TOKENS = ("--heading-page", "--heading-panel", "--heading-section",
                  "--heading-item", "--heading-work")


# --- save-state vocabulary (U08) -----------------------------------------


# --- Campaign overview names (U12) ---------------------------------------

def test_overview_names_never_collide_and_the_journey_is_named_first():
    result = run_commonjs(WEB / "campaign-labels.js", """
      // Forty places in a tight archipelago, as the review's overview had.
      const items = [];
      for (let i = 0; i < 40; i += 1) {
        items.push({id: 'p' + i, x: 300 + (i % 8) * 14, y: 200 + Math.floor(i / 8) * 9,
          label: 'Harbour of ' + i, radius: 4.8, priority: i === 37 ? 5 : i % 3 === 0 ? 2 : 0});
      }
      const unit = 1000 / 900;
      const everything = new Set(items.map(item => item.id));
      const before = api.collisions(items, everything, {unit});
      const {shown, clusters} = api.thin(items, {unit});
      const folded = clusters.flatMap(cluster => cluster.members);
      return {before, after: api.collisions(items, shown, {unit}), shown: [...shown],
        folded, journey: shown.has('p37'),
        everyPlaceAccounted: shown.size + folded.length === items.length,
        wider: api.thin(items, {unit: 1000 / 1800}).shown.size};
    """)
    assert result["before"] > 100
    assert result["after"] == 0
    assert result["journey"] is True
    assert result["everyPlaceAccounted"] is True
    # A larger map (Fullscreen) has room for more names at the same size.
    assert result["wider"] > len(result["shown"])


def test_priority_orders_journey_party_quest_then_kind():
    result = run_commonjs(WEB / "campaign-labels.js", """
      const context = {journey: new Set(['a']), party: new Set(['b']), quest: new Set(['c'])};
      return ['a', 'b', 'c', 'd', 'e'].map(id => api.priority(
        {id, category: id === 'd' ? 'capitals' : 'story_pins'}, context));
    """)
    assert result == sorted(result, reverse=True) and len(set(result)) == 5


# --- Continuity summary (U14) --------------------------------------------

def test_a_missing_dated_map_state_names_the_year_to_establish():
    from world.manuscript.check_coverage import Coverage, aggregate_coverage
    coverage = Coverage()
    coverage.add("historical_state", "unavailable", 2, "No established state for 412",
                 context={"year": 412, "branch": "canon"})
    coverage.add("text", "checked", 1)
    rows = aggregate_coverage([{"file": "one.md", "complete": False, "coverage": coverage.rows}])["checks"]
    history = next(row for row in rows if row["id"] == "historical_state")
    assert history["context"] == {"year": 412, "branch": "canon"}
    assert "context" not in next(row for row in rows if row["id"] == "text")


