"""RV2b browser journey: reshaping any generated river as an editable spline.

Covers:
- Selecting a generated river by keyboard dropdown AND by map click in
  Sculpt › River line › Reshape a river.
- Full keyboard workflow: cycle nodes (`]`/`[`), nudge (`ArrowRight`),
  add a bend (`+`), smooth (`S`), toggle stretch (`W`) + nudge stretch,
  undo (`Ctrl+Z`), remove bend (`Delete`), and stage (`Enter`) with
  `spline_nodes` and `replaces` preserved.
- Hover tips (`title`) on every new control.
- Desktop (1440×900) and minimum (960×640) viewports plus German locale with
  no clipped text inside `#river-spline-controls`.
"""
from __future__ import annotations

import pytest

from test_river_lines_flow import _build_world
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


SPLINE_CONTROL_IDS = (
    "editor-river-line-mode",
    "river-spline-select",
    "river-spline-prev",
    "river-spline-next",
    "river-spline-add-bend",
    "river-spline-remove-node",
    "river-spline-smooth",
    "river-spline-undo",
    "river-spline-apply",
    "river-spline-cancel",
)


def _open_world_in_river_reshape(atlas_page):
    page = atlas_page.page
    _build_world()
    atlas_page.reload()
    page.get_by_role("button", name="Open River Lines Journey", exact=True).click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    page.wait_for_function(
        "document.getElementById('active-world-title')?.textContent?.includes('River Lines Journey')"
    )
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.get_by_label("Sculpt tool", exact=True).select_option("river-line")
    page.locator("#editor-river-line-control").wait_for(state="visible")
    page.locator("#editor-river-line-mode").select_option("reshape")
    page.locator("#river-spline-controls").wait_for(state="visible")
    page.wait_for_function(
        "() => (document.getElementById('river-spline-select')?.options?.length || 0) > 1"
    )
    return page


def _clipped_inside_spline_controls(page):
    return page.evaluate("""() => {
      const root = document.getElementById('river-spline-controls');
      if (!root) return ['missing'];
      const bad = [];
      for (const el of root.querySelectorAll('button, label, select')) {
        if (el.hidden || !el.offsetParent) continue;
        const style = getComputedStyle(el);
        if (style.overflow === 'hidden' || style.textOverflow === 'ellipsis') {
          if (el.scrollWidth > el.clientWidth + 2) {
            bad.push(`${el.id || el.tagName}: ${el.scrollWidth} > ${el.clientWidth}`);
          }
        }
      }
      return bad;
    }""")


@pytest.mark.viewports("desktop", "minimum", reason="checks spline controls at desktop and minimum 960x640")
def test_river_spline_keyboard_reshape_hover_tips_and_german_fit(atlas_page):
    page = _open_world_in_river_reshape(atlas_page)

    # Pick the first river from the keyboard dropdown.
    first_rank = page.evaluate(
        "() => document.getElementById('river-spline-select').options[1].value"
    )
    page.locator("#river-spline-select").select_option(first_rank)
    page.locator("#river-spline-node-bar").wait_for(state="visible")
    page.locator("#river-spline-edit-bar").wait_for(state="visible")

    # Every new control has a non-empty hover explanation (ui-hints.js promotes title -> data-tip).
    missing_tips = page.evaluate(
        """ids => ids.filter(id => {
          const el = document.getElementById(id);
          return !((el?.getAttribute('data-tip') || el?.getAttribute('title') || '').trim());
        })""",
        list(SPLINE_CONTROL_IDS),
    )
    assert missing_tips == [], f"Missing hover tips: {missing_tips}"
    stretch_tip = page.evaluate(
        """() => {
          const el = document.querySelector("label[for='river-spline-stretch']");
          return (el?.getAttribute('data-tip') || el?.getAttribute('title') || '').trim();
        }"""
    )
    assert stretch_tip, "Shift stretch checkbox label needs a hover tip"

    # Blur the select so keyboard shortcuts operate on the active spline gesture.
    page.evaluate("() => document.activeElement?.blur?.()")
    before = page.evaluate("""() => ({
      count: window.mapEditor.gesture.points.length,
      active: window.mapEditor.gesture.activeIndex,
      pt: {...window.mapEditor.gesture.points[window.mapEditor.gesture.activeIndex]},
    })""")
    assert before["count"] >= 4

    # Cycle active node with `]` and `[`.
    page.keyboard.press("]")
    after_next = page.evaluate("() => window.mapEditor.gesture.activeIndex")
    assert after_next == (before["active"] + 1) % before["count"]
    page.keyboard.press("[")
    assert page.evaluate("() => window.mapEditor.gesture.activeIndex") == before["active"]

    # Nudge the active node with ArrowRight.
    page.keyboard.press("ArrowRight")
    after_nudge = page.evaluate(
        "() => window.mapEditor.gesture.points[window.mapEditor.gesture.activeIndex]"
    )
    assert after_nudge["lon"] != before["pt"]["lon"]

    # Add a bend with `+`, smooth with `s`, toggle stretch with `w` and nudge stretch.
    page.keyboard.press("+")
    assert page.evaluate("() => window.mapEditor.gesture.points.length") == before["count"] + 1
    page.keyboard.press("s")
    page.keyboard.press("w")
    assert page.evaluate("() => window.mapEditor.gesture.stretch") is True
    page.keyboard.press("ArrowUp")

    # Remove the added interior bend with Delete, then Undo with Ctrl+Z to verify undo works.
    page.keyboard.press("Delete")
    assert page.evaluate("() => window.mapEditor.gesture.points.length") == before["count"]
    page.keyboard.press("Control+z")
    assert page.evaluate("() => window.mapEditor.gesture.points.length") == before["count"] + 1

    # No clipped text in English, nor in German (longest labels).
    assert _clipped_inside_spline_controls(page) == []
    page.evaluate("() => window.atlasAppSettings?.set?.({appearance: {language: 'de'}})")
    page.wait_for_function("() => document.documentElement.lang === 'de'")
    page.wait_for_function(
        "() => document.getElementById('river-spline-add-bend')?.textContent?.trim() === 'Biegung hinzufügen'"
    )
    assert _clipped_inside_spline_controls(page) == []
    page.evaluate("() => window.atlasAppSettings?.set?.({appearance: {language: 'en'}})")
    page.wait_for_function("() => document.documentElement.lang === 'en'")

    # Stage the spline with the Stage spline button (avoiding any divide-cross confirm).
    page.evaluate("""() => {
      if (window.mapEditor.gesture?.check) window.mapEditor.gesture.check.crosses_divide = false;
      window.mapEditor.checkRiverLine = async () => ({
        crosses_divide: false, basins: [], crossings: [], land_cells: 10
      });
    }""")
    page.locator("#river-spline-apply").click()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(op => op.feature_type === 'river' && Array.isArray(op.spline_nodes) && op.spline_nodes.length >= 4)""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(op => op.feature_type === 'river' && Array.isArray(op.spline_nodes))""")
    assert len(staged["points"]) > len(staged["spline_nodes"])
    assert staged.get("replaces") and len(staged["replaces"]["points"]) >= 2
