"""Changing tools on the blank canvas never moves the drawing under the hand.

The strip above *Draw your world* used to carry the brush's settings at its
tail, so holding a brush wrapped it to a second row: at 1440 x 1000 it was
93 px tall with Raise in hand and 45 px with Realm border. Every change of
tool moved the stage, and the drawing on it, by up to 48 px: a pointer aimed
at a coast was suddenly over the sea, and a click made as the tool changed
landed off target (a realm in test_author_regions_flow never closed). The
settings now sit in an options bar of their own under the strip, one row
tall on a desk whatever the tool, and a tool without settings says there how
it is used.

This walks every rail group and every tool the way an author does -- the
rail button, then the tool's own button -- and reads where the drawing is
after each. On a desk (1440 x 1000 and 1280 x 720) it does not move at all.
On a phone (390 x 844) the bars still wrap to as many rows as their controls
need, because nothing may be cut short or scrolled out of sight, so the stage
does move there; the drawing has to stay on it. No control in either bar may
be clipped at any of the three sizes.
"""

import pytest

from clipped_text import CANDIDATES, SCAN, format_rows

pytestmark = pytest.mark.e2e

GROUPS = ("navigate", "land", "relief", "cover", "water", "territory",
          "annotate", "world", "reference")

#: Everything the clipped-text rule covers, inside the canvas only, plus the
#: options bar's own line (a paragraph, which the rule does not otherwise read).
CANVAS_CANDIDATES = ", ".join(
    [f"#world-canvas {selector}" for selector in CANDIDATES.split(", ")]
    + ["#world-canvas .wc-options-note"])

PLACEMENT = """() => {
  const s = worldCanvasDomain.state;
  const box = document.getElementById('world-canvas-stage').getBoundingClientRect();
  const [x0, y0] = AtlasWorldCanvas.canvasToScreen(s.view, 0, 0);
  const [x1, y1] = AtlasWorldCanvas.canvasToScreen(s.view, s.width, s.height);
  return {
    tool: s.tool, group: s.group,
    stage: {top: box.top, bottom: box.bottom, left: box.left, right: box.right},
    drawing: {top: box.top + y0, bottom: box.top + y1,
              left: box.left + x0, right: box.left + x1},
  };
}"""


def _settled(page):
    # A tool change lays the bars out on the next frame; read after it.
    page.evaluate(
        "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _open_canvas(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    if page.locator("#create-start").is_visible():
        page.get_by_role("button", name="Generate a new world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator("#btn-draw-world").click()
    page.locator("#world-canvas").wait_for(state="visible")
    _settled(page)
    return page


def _walk(page):
    """Front every group and pick up every tool in it, as an author would;
    yield after each step once the bars have laid out."""
    tool_groups = page.evaluate("({...AtlasWorldCanvasSettings.TOOL_GROUPS})")
    for group in GROUPS:
        page.locator(f"#world-canvas-rail-{group}").click()
        _settled(page)
        yield f"group {group}"
        for tool in [name for name, home in tool_groups.items() if home == group]:
            page.locator(f"#world-canvas-tool-{tool}").click()
            _settled(page)
            yield f"tool {tool}"


def test_changing_tools_leaves_the_drawing_where_it_was(atlas_page):
    page = _open_canvas(atlas_page)
    compact = atlas_page.viewport["name"] == "compact"
    first = page.evaluate(PLACEMENT)
    rows, clipped = [], []
    for step in _walk(page):
        where = page.evaluate(PLACEMENT)
        rows.append((step, where))
        for row in page.evaluate(SCAN, {"candidates": CANVAS_CANDIDATES, "userText": []}):
            row.update(viewport=atlas_page.viewport["name"], surface=step)
            clipped.append(row)
    walked = {step for step, _where in rows}
    assert {"tool raise", "tool realm", "tool forest", "tool pan"} <= walked

    if compact:
        # The bars wrap and the stage moves; the drawing stays on the stage.
        for step, where in rows:
            stage, drawing = where["stage"], where["drawing"]
            assert drawing["top"] >= stage["top"] - 1 and drawing["bottom"] <= stage["bottom"] + 1, \
                f"{step}: the drawing ({drawing}) left the stage ({stage})"
    else:
        moved = [(step, {edge: round(where["drawing"][edge] - first["drawing"][edge], 1)
                         for edge in first["drawing"]})
                 for step, where in rows
                 if any(abs(where["drawing"][edge] - first["drawing"][edge]) > 0.5
                        for edge in first["drawing"])
                 or abs(where["stage"]["top"] - first["stage"]["top"]) > 0.5]
        assert not moved, f"the drawing moved when the tool changed: {moved}"
    assert not clipped, "clipped canvas controls:\n" + format_rows(clipped)


def test_the_options_bar_offers_what_the_tool_in_hand_needs(atlas_page):
    page = _open_canvas(atlas_page)
    compact = atlas_page.viewport["name"] == "compact"
    affect = page.locator("label:has(#world-canvas-affect)")
    keep_coast = page.locator("label:has(#world-canvas-keep-coast)")
    rough = page.locator("label:has(#world-canvas-rough)")
    strength = page.locator("#world-canvas-strength")
    note = page.locator("#world-canvas-options-note")

    # A relief brush: its own settings, and the rough edge every painting brush has.
    page.locator("#world-canvas-rail-relief").click()
    page.locator("#world-canvas-tool-raise").click()
    _settled(page)
    assert strength.is_visible() and affect.is_visible() and keep_coast.is_visible()
    assert rough.is_visible() and not note.is_visible()
    # The land brush crosses the coast by definition, so it has no coast filter.
    page.locator("#world-canvas-rail-land").click()
    page.locator("#world-canvas-tool-land").click()
    _settled(page)
    assert strength.is_visible() and rough.is_visible()
    assert not affect.is_visible() and not keep_coast.is_visible()
    # A cover brush leans the simulation; it has no edge to fray.
    page.locator("#world-canvas-rail-cover").click()
    page.locator("#world-canvas-tool-forest").click()
    _settled(page)
    assert strength.is_visible() and not rough.is_visible() and not affect.is_visible()

    # A pen, not a brush: no brush settings, and on a desk the bar says how
    # the tool is used. A phone keeps that height for the drawing instead.
    page.locator("#world-canvas-rail-territory").click()
    page.locator("#world-canvas-tool-realm").click()
    _settled(page)
    assert not strength.is_visible()
    if compact:
        assert not page.locator("#world-canvas-options").is_visible()
    else:
        assert note.is_visible()
        assert "kingdom's border" in note.inner_text()
        # Brush or pen, the bar is the same height.
        bar = page.locator("#world-canvas-options")
        pen_height = bar.bounding_box()["height"]
        page.locator("#world-canvas-rail-relief").click()
        page.locator("#world-canvas-tool-raise").click()
        _settled(page)
        assert abs(bar.bounding_box()["height"] - pen_height) < 0.5
