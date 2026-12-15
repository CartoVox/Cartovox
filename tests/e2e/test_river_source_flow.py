"""RV3 browser journey: River source in BOTH Sculpt terrain and Draw canvas.

Covers:
- Sculpt › River line › River source: hover tips, live trace over current
  elevation, live consequences read-out, keyboard placement + arrow nudging +
  strength `[ / ]`, kind/regime toggles (spring / rain_area / glacier_melt,
  perennial / seasonal), German locale with no clipped text at desktop and
  minimum 960×640, staging the source as a catchment edit with traced_points.
- Create › Draw canvas: Source button beside River, hover tips, live trace
  over the canvas's own heights, live consequences read-out in options note,
  count badge, kind/regime toggles.
"""
from __future__ import annotations

import pytest

from test_river_lines_flow import _build_world
from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


SCULPT_SOURCE_IDS = (
    "river-source-kind",
    "river-source-regime",
    "river-source-strength",
    "river-source-place-center",
    "river-source-commit",
    "river-source-cancel",
)


def _clipped_inside(page, root_id: str):
    return page.evaluate("""rootId => {
      const root = document.getElementById(rootId);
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
    }""", root_id)


@pytest.mark.viewports("desktop", "minimum", reason="checks River source controls at desktop and minimum 960x640")
def test_sculpt_river_source_live_trace_keyboard_and_german_fit(atlas_page):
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
    page.locator("#editor-river-line-mode").select_option("source")
    page.locator("#river-source-controls").wait_for(state="visible")

    # Every new control has a hover tip (promoted to data-tip by ui-hints.js).
    missing = page.evaluate(
        """ids => ids.filter(id => {
          const el = document.getElementById(id);
          return !((el?.getAttribute('data-tip') || el?.getAttribute('title') || '').trim());
        })""",
        list(SCULPT_SOURCE_IDS),
    )
    assert missing == [], f"Missing hover tips: {missing}"

    # Keyboard placement: place on map centre -> loads field + traces live!
    page.locator("#river-source-place-center").click()
    page.wait_for_function(
        "() => Boolean(window.mapEditor.gesture?.riverSource && window.mapEditor.gesture?.trace?.on_land)"
    )
    readout = page.locator("#river-source-consequences").inner_text().strip()
    assert readout and ("m³/s" in readout or "km" in readout), readout
    page.locator("#sculpt-map-overlay .sculpt-river-source-pin").first.wait_for(state="attached")

    # Blur focus and test keyboard nudging + strength `[ / ]`.
    page.evaluate("() => document.activeElement?.blur?.()")
    before = page.evaluate("""() => ({
      lon: window.mapEditor.gesture.lon,
      strength: Number(document.getElementById('river-source-strength').value),
    })""")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("]")
    after = page.evaluate("""() => ({
      lon: window.mapEditor.gesture.lon,
      strength: Number(document.getElementById('river-source-strength').value),
    })""")
    assert after["lon"] != before["lon"]
    assert after["strength"] > before["strength"]

    # Switch to rain_area + seasonal -> radius control appears.
    page.locator("#river-source-kind").select_option("rain_area")
    page.locator("#river-source-regime").select_option("seasonal")
    page.locator("#river-source-radius-wrap").wait_for(state="visible")

    # English & German layout check at desktop and 960x640.
    assert _clipped_inside(page, "river-source-controls") == []
    page.evaluate("() => window.atlasAppSettings?.set?.({appearance: {language: 'de'}})")
    page.wait_for_function("() => document.documentElement.lang === 'de'")
    page.wait_for_function(
        "() => document.getElementById('river-source-commit')?.textContent?.trim() === 'Quelle vormerken'"
    )
    assert _clipped_inside(page, "river-source-controls") == []
    page.evaluate("() => window.atlasAppSettings?.set?.({appearance: {language: 'en'}})")
    page.wait_for_function("() => document.documentElement.lang === 'en'")

    # Stage the source -> adds a river_source catchment edit with traced_points.
    page.locator("#river-source-commit").click()
    page.wait_for_function("""() => window.mapEditor.pendingEdits.feature_removals
      .some(op => op.feature_type === 'river_source' && op.action === 'source')""")
    staged = page.evaluate("""() => window.mapEditor.pendingEdits.feature_removals
      .find(op => op.feature_type === 'river_source')""")
    assert staged["kind"] == "rain_area"
    assert staged["regime"] == "seasonal"
    assert len(staged.get("traced_points") or []) >= 2


@pytest.mark.viewports("desktop", "minimum", reason="checks Draw canvas Source tool at desktop and minimum 960x640")
def test_draw_canvas_source_tool_traces_live_over_canvas_heights(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas-rail-water").wait_for(state="visible", timeout=30_000)

    # Open the Water rail group to expose River and Source side by side.
    page.locator("#world-canvas-rail-water").click()
    source_btn = page.locator("#world-canvas-tool-source")
    source_btn.wait_for(state="visible")
    tip = page.evaluate("""() => {
      const el = document.getElementById('world-canvas-tool-source');
      return (el?.getAttribute('data-tip') || el?.getAttribute('title') || '').trim();
    }""")
    assert tip, "Draw canvas Source tool needs a hover tip"

    # Generate a deterministic seeded Pangaea terrain so the canvas always has
    # hills and ocean around the centre, then switch to Source.
    page.locator("#world-canvas-rail-world").click()
    page.locator("#world-canvas-template").select_option("pangaea")
    page.locator("#world-canvas-seed").fill("42")
    page.locator("#world-canvas-starter").click()
    page.locator("#world-canvas-rail-water").click()
    source_btn.click()
    page.locator("#world-canvas-source-kind").wait_for(state="visible")
    page.locator("#world-canvas-source-regime").wait_for(state="visible")

    # Click directly on a land pixel of the canvas to place and trace a source live!
    canvas_box = page.locator("#world-canvas-surface, #world-canvas-canvas, #world-canvas-stage canvas").first.bounding_box()
    assert canvas_box and canvas_box["width"] > 100
    placed = False
    for fx, fy in ((0.5, 0.5), (0.35, 0.45), (0.65, 0.5), (0.45, 0.35), (0.55, 0.65), (0.28, 0.55), (0.72, 0.45)):
        page.mouse.click(canvas_box["x"] + canvas_box["width"] * fx, canvas_box["y"] + canvas_box["height"] * fy)
        count = page.locator("#world-canvas-source-count").inner_text().strip()
        if count and int(count) >= 1:
            placed = True
            break
    assert placed, "Clicking land on the Draw canvas with Source tool should place a live-traced river source"
    note = page.locator("#world-canvas-options-note").inner_text().strip()
    assert note and ("km" in note or "m³/s" in note), note
