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

A narrow desk, between a phone and 1100 px, fits neither bar on one row for
every tool: Relief's tools beside history and Close wrap, and so do a relief
brush's settings. Where some tools wrapped and others did not, a change of
tool moved the stage by up to 51 px and the drawing followed it half way
(25.5 px at 1024 x 768). Both bars keep two rows there whatever is in hand,
so the drawing holds still at 1024 x 768, 900 x 700 and 820 x 1000 too.

From 1100 px both bars are one row again, and every group's tools fit it but
Relief's: up to 1122 px its tools beside history and Close wrapped Weather to
a second row, so fronting Relief moved the drawing 14.5 px. The strip's
buttons are a little narrower up to 1200 px, so Relief fits one row there and
the drawing holds still at 1100, 1110 and 1122 px too.

Larger text (Settings, 110% and 125%) widens both bars, and each of those
widths moved up with it: at 110% Relief's tools and a relief brush's settings
wrapped from 1100 to about 1137 px (the drawing moved 25.5 px), and at 125%
Relief, Cover and World took a third row at 761 px (15.5 px), both bars
wrapped from 1100 to 1204 px (26.3 px), and Relief wrapped again at 1281-1289
and 1401-1443 px (14.5 px). The two-row layout runs to 1200 px at 110% and to
1280 px at 125%, the strip keeps three rows from 761 to 820 px at 125%, and
above 1280 px at 125% its buttons are narrower and its title stays off to
1520 px. On a phone at larger text the bars wrap further; the drawing stays
on the stage and follows its top edge half way, so it is centred in it
whenever the stage's bottom edge is where it was.
"""

import pytest

from clipped_text import CANDIDATES, SCAN, format_rows

pytestmark = pytest.mark.e2e

#: One narrow desk per run of the suite's three sizes, so each is walked
#: once: widths a desktop window is commonly dragged down to, and a tablet
#: held upright (the phone layout starts at 760 px).
NARROW_DESKS = {"desktop": (1024, 768), "laptop": (900, 700),
                "compact": (820, 1000)}

#: Just wide enough for one row of each bar: the first width of it, and two
#: inside the band where Relief's tools used to wrap (1100-1122 px).
ONE_ROW_DESKS = {"desktop": (1100, 768), "laptop": (1110, 720),
                 "compact": (1122, 800)}

#: Larger text, (text size, width, height), spread over the suite's three
#: sizes. Each case but the last on the laptop moved the drawing before:
#: 1100 px at 110% and 1122 and 1200 px at 125% now keep two rows where they
#: wrapped, and so does 1280 x 720 at 125% (the suite's laptop); 1281 px at
#: 125% is one row with narrower buttons, 1440 px one row without the title;
#: 761 px at 125% keeps three rows. 1201 px at 110% is one row as it was,
#: with the least to spare of any (12 px).
LARGER_TEXT_DESKS = {
    "desktop": (("1.1", 1100, 768), ("1.25", 1122, 800), ("1.25", 1440, 900)),
    "laptop": (("1.25", 1280, 720), ("1.25", 1281, 800), ("1.1", 1201, 800)),
    "compact": (("1.25", 761, 900), ("1.25", 1200, 800)),
}

#: A phone at each larger text size, and a small one at the largest.
LARGER_TEXT_PHONES = {"desktop": ("1.25", 390, 844), "laptop": ("1.1", 390, 844),
                      "compact": ("1.25", 360, 740)}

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
    bars: {
      strip: document.querySelector('#world-canvas .wc-strip').getBoundingClientRect().height,
      options: document.getElementById('world-canvas-options').getBoundingClientRect().height,
    },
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


def _walk_and_read(atlas_page, page):
    """Where the drawing is after every step of the walk, and every canvas
    control along the way whose words do not all show."""
    rows, clipped = [], []
    for step in _walk(page):
        rows.append((step, page.evaluate(PLACEMENT)))
        for row in page.evaluate(SCAN, {"candidates": CANVAS_CANDIDATES, "userText": []}):
            row.update(viewport=atlas_page.viewport["name"], surface=step)
            clipped.append(row)
    walked = {step for step, _where in rows}
    assert {"tool raise", "tool realm", "tool forest", "tool pan"} <= walked
    return rows, clipped


def _moves(first, rows):
    """Every step at which the stage's top edge, or the drawing, moved."""
    return [(step, {edge: round(where["drawing"][edge] - first["drawing"][edge], 1)
                    for edge in first["drawing"]})
            for step, where in rows
            if any(abs(where["drawing"][edge] - first["drawing"][edge]) > 0.5
                   for edge in first["drawing"])
            or abs(where["stage"]["top"] - first["stage"]["top"]) > 0.5]


def test_changing_tools_leaves_the_drawing_where_it_was(atlas_page):
    page = _open_canvas(atlas_page)
    compact = atlas_page.viewport["name"] == "compact"
    first = page.evaluate(PLACEMENT)
    rows, clipped = _walk_and_read(atlas_page, page)

    if compact:
        # The bars wrap and the stage moves; the drawing stays on the stage.
        for step, where in rows:
            stage, drawing = where["stage"], where["drawing"]
            assert drawing["top"] >= stage["top"] - 1 and drawing["bottom"] <= stage["bottom"] + 1, \
                f"{step}: the drawing ({drawing}) left the stage ({stage})"
    else:
        moved = _moves(first, rows)
        assert not moved, f"the drawing moved when the tool changed: {moved}"
    assert not clipped, "clipped canvas controls:\n" + format_rows(clipped)


def _resize(atlas_page, sizes):
    width, height = sizes[atlas_page.viewport["name"]]
    _set_size(atlas_page, width, height)
    return width, height


def _set_size(atlas_page, width, height, label=None):
    atlas_page.page.set_viewport_size({"width": width, "height": height})
    atlas_page.viewport = {**atlas_page.viewport, "name": label or f"{width}x{height}",
                           "width": width, "height": height}


def _with_larger_text(atlas_page, scale, width, height):
    """Close the canvas if it is open, size the window, set the text size
    the author chose in Settings, and open the canvas afresh."""
    page = atlas_page.page
    if page.locator("#world-canvas").is_visible():
        page.locator("#world-canvas-close").click()
        page.locator("#world-canvas").wait_for(state="hidden")
    _set_size(atlas_page, width, height, f"{width}x{height}@{scale}")
    page.evaluate("scale => atlasAppSettings.set({appearance: {textScale: Number(scale)}})", scale)
    assert page.evaluate("document.documentElement.dataset.textScale") == scale
    return _open_canvas(atlas_page)


def _assert_held_still(atlas_page, page, width, height):
    """Walk every tool; neither bar changes height and the drawing stays put."""
    first = page.evaluate(PLACEMENT)
    rows, clipped = _walk_and_read(atlas_page, page)
    heights = {bar: sorted({round(where["bars"][bar], 1) for _step, where in rows})
               for bar in ("strip", "options")}
    assert all(len(seen) == 1 for seen in heights.values()), \
        f"the bars changed height with the tool at {width}x{height}: {heights}"
    moved = _moves(first, rows)
    assert not moved, f"the drawing moved when the tool changed at {width}x{height}: {moved}"
    assert not clipped, "clipped canvas controls:\n" + format_rows(clipped)


def test_a_narrow_desk_holds_the_drawing_still_too(atlas_page):
    width, height = _resize(atlas_page, NARROW_DESKS)
    page = _open_canvas(atlas_page)
    # Relief's tools need two rows here and Land's one; a relief brush's
    # settings need two and a pen's line one. Each bar keeps the taller.
    _assert_held_still(atlas_page, page, width, height)

    # Every brush lays its settings out the same way: sliders on the first
    # row, switches on the second, so a brush with fewer of them leaves the
    # rest where they were.
    page.locator("#world-canvas-rail-relief").click()
    page.locator("#world-canvas-tool-raise").click()
    _settled(page)
    size = page.locator("label:has(#world-canvas-radius)").bounding_box()
    rough = page.locator("label:has(#world-canvas-rough)").bounding_box()
    affect = page.locator("label:has(#world-canvas-affect)").bounding_box()
    wrap = page.locator("label:has(#world-canvas-wrap)").bounding_box()
    assert abs(rough["y"] - size["y"]) < 0.5, "a relief brush's sliders share the first row"
    assert affect["y"] >= size["y"] + size["height"], "its switches take the second"
    assert abs(wrap["y"] - affect["y"]) < 0.5
    page.locator("#world-canvas-rail-cover").click()
    page.locator("#world-canvas-tool-forest").click()
    _settled(page)
    assert abs(page.locator("label:has(#world-canvas-radius)").bounding_box()["y"] - size["y"]) < 0.5
    assert abs(page.locator("label:has(#world-canvas-wrap)").bounding_box()["y"] - wrap["y"]) < 0.5


def test_a_desk_just_wide_enough_for_one_row_holds_the_drawing_still_too(atlas_page):
    width, height = _resize(atlas_page, ONE_ROW_DESKS)
    page = _open_canvas(atlas_page)
    _assert_held_still(atlas_page, page, width, height)

    # Relief's row is the longest; its last button shares the first's line.
    page.locator("#world-canvas-rail-relief").click()
    _settled(page)
    first = page.locator("#world-canvas-tool-raise").bounding_box()
    last = page.locator("#world-canvas-weather").bounding_box()
    assert abs(last["y"] - first["y"]) < 0.5, \
        f"Relief's tools wrapped at {width}x{height}: Raise at {first}, Weather at {last}"


def test_larger_text_holds_the_drawing_still_too(atlas_page):
    for scale, width, height in LARGER_TEXT_DESKS[atlas_page.viewport["name"]]:
        page = _with_larger_text(atlas_page, scale, width, height)
        _assert_held_still(atlas_page, page, width, height)


def test_larger_text_on_a_phone_keeps_the_drawing_centred(atlas_page):
    scale, width, height = LARGER_TEXT_PHONES[atlas_page.viewport["name"]]
    page = _with_larger_text(atlas_page, scale, width, height)
    first = page.evaluate(PLACEMENT)
    rows = [(step, page.evaluate(PLACEMENT)) for step in _walk(page)]
    assert {"tool raise", "tool realm", "tool forest", "tool pan"} <= {step for step, _ in rows}

    def off_centre(where):
        stage, drawing = where["stage"], where["drawing"]
        return (drawing["top"] + drawing["bottom"] - stage["top"] - stage["bottom"]) / 2

    assert abs(off_centre(first)) < 1, f"the drawing opened off the stage's centre: {first}"
    for step, where in rows:
        stage, drawing = where["stage"], where["drawing"]
        context = f"{step} at {width}x{height}, text {scale}"
        assert drawing["top"] >= stage["top"] - 1 and drawing["bottom"] <= stage["bottom"] + 1, \
            f"{context}: the drawing ({drawing}) left the stage ({stage})"
        # The drawing follows the stage's top edge half way, which keeps it
        # at the stage's centre; a move of the bottom edge alone (the foot)
        # leaves it where it was.
        followed = (drawing["top"] - first["drawing"]["top"]) - (stage["top"] - first["stage"]["top"]) / 2
        assert abs(followed) < 1, f"{context}: the drawing strayed {followed:.1f} px from half the bars' move"
        if abs(stage["bottom"] - first["stage"]["bottom"]) < 0.5:
            assert abs(off_centre(where)) < 1, \
                f"{context}: the drawing is {off_centre(where):.1f} px off the stage's centre"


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
