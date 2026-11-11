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

The foot under the stage holds still too, and never lies over the drawing.
Above 1400 px its buttons share the notes' row, and at larger text they left
the hint no room: at 1440 x 800 and 125% it stood a letter to a line, so the
foot grew from 45 to 208 px with the tool in hand and lay over the south of
the drawing at most steps of the walk (Islands' hint did the same, less, at
1401 px and 110%, and at 1520 and 1521 px at 125%). There the buttons keep
their own row, as they do from 900 to 1400 px, so the foot keeps one height.

A phone walks at every text size, 360 x 740 and 390 x 844. Its foot stays on
the window: at 125% a relief brush's settings took six rows on the small
phone, the stage reached its 240 px floor and the foot went 30 px past the
window's bottom edge; at larger text the brush's sliders share each row
half and half. Nothing in either bar or the foot is cut short or past the
window's edge, and every choice of every select fits it (one is still cut,
see CUT_CHOICES_LEFT): three strip selects capped at 180-190 px lost their
ends at a phone's 16 px floor and at larger text, Detect coastline ran off
the window from 100%, and the save format lost "Heightmap PNG"'s end at 125%.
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
#: with the least to spare of any (12 px). From 1401 px the foot was the
#: one that moved: 1440 x 900 at 125% (to 234 px), 1520 and 1521 px at 125%
#: and 1401 px at 110% (Islands); its buttons keep their own row there now.
LARGER_TEXT_DESKS = {
    "desktop": (("1.1", 1100, 768), ("1.25", 1122, 800), ("1.25", 1440, 900),
                ("1.25", 1520, 800)),
    "laptop": (("1.25", 1280, 720), ("1.25", 1281, 800), ("1.1", 1201, 800),
               ("1.1", 1401, 800)),
    "compact": (("1.25", 761, 900), ("1.25", 1200, 800), ("1.25", 1521, 800)),
}

#: Both phones at every text size, spread over the suite's three sizes; the
#: compact run's own walk is the sixth, 390 x 844 at the default size.
PHONES = {"desktop": (("1.25", 390, 844), ("1", 360, 740)),
          "laptop": (("1.1", 390, 844), ("1.1", 360, 740)),
          "compact": (("1.25", 360, 740),)}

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
  const foot = document.querySelector('#world-canvas .world-canvas-foot').getBoundingClientRect();
  const [x0, y0] = AtlasWorldCanvas.canvasToScreen(s.view, 0, 0);
  const [x1, y1] = AtlasWorldCanvas.canvasToScreen(s.view, s.width, s.height);
  return {
    tool: s.tool, group: s.group, window: innerHeight,
    stage: {top: box.top, bottom: box.bottom, left: box.left, right: box.right},
    drawing: {top: box.top + y0, bottom: box.top + y1,
              left: box.left + x0, right: box.left + x1},
    foot: {top: foot.top, bottom: foot.bottom},
    bars: {
      strip: document.querySelector('#world-canvas .wc-strip').getBoundingClientRect().height,
      options: document.getElementById('world-canvas-options').getBoundingClientRect().height,
      foot: foot.height,
    },
  };
}"""

#: What the clipped-text scan leaves to this journey. It skips a control
#: wholly past the window's edge as scrolled away, but the strip never
#: scrolls, so Magnetic outlines past a phone's edge was simply out of reach.
#: And it reads a select's chosen words only; every choice has to fit, or
#: picking "Let CartoVox put them" cuts it. A select named in `skip` has its
#: choices left unread (CUT_CHOICES_LEFT).
CONTROLS_IN_REACH = """(skip) => {
  const rows = [];
  const W = innerWidth;
  const measure = document.createElement('canvas').getContext('2d');
  const words = el => (el.tagName === 'SELECT' ? el.selectedOptions[0]?.textContent
    : el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
  for (const el of document.querySelectorAll(
      '#world-canvas :is(button, select, label, input:not([type="hidden"]), .wc-strip-label)')) {
    if (!el.checkVisibility()) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 3 || box.height < 3) continue;
    const problems = [];
    if (box.left < -0.5 || box.right > W + 0.5) {
      problems.push(`spans ${Math.round(box.left)}-${Math.round(box.right)} px of a ${W} px window`);
    }
    if (el.tagName === 'SELECT' && !skip.includes(el.id)) {
      const cs = getComputedStyle(el);
      measure.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
      const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)
        - (cs.appearance !== 'none' ? 18 : 0);
      for (const option of el.options) {
        const text = option.textContent.replace(/\\s+/g, ' ').trim();
        const width = measure.measureText(text).width;
        if (width > room + 1) problems.push(`"${text}" needs ${Math.round(width)} px of ${Math.round(room)}`);
      }
    }
    if (problems.length) {
      rows.push({selector: '#' + (el.id || el.closest('[id]').id) + (el.id ? '' : ' ' + el.tagName.toLowerCase()),
                 text: words(el), problems, width: Math.round(box.width), height: Math.round(box.height)});
    }
  }
  return rows;
}"""

#: On a phone at the default text size the save format keeps its 180 px cap:
#: lifting it put the foot's buttons a row deeper than its scroll shows on a
#: 390 px phone. Its longest choice was "Land outlines GeoJSON", cut at the
#: 16 px floor; it is "Outlines GeoJSON" now and fits, so no choice is left
#: unread. Its chosen words are scanned as everything is.
CUT_CHOICES_LEFT: dict = {}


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
    control along the way whose words do not all show, or that lies past
    the window's edge."""
    rows, clipped = [], []
    phone = page.evaluate("innerWidth") <= 620
    scale = page.evaluate("document.documentElement.dataset.textScale")
    skip = list(CUT_CHOICES_LEFT.get(scale, ())) if phone else []
    for step in _walk(page):
        rows.append((step, page.evaluate(PLACEMENT)))
        for row in (page.evaluate(SCAN, {"candidates": CANVAS_CANDIDATES, "userText": []})
                    + page.evaluate(CONTROLS_IN_REACH, skip)):
            row.update(viewport=atlas_page.viewport["name"], surface=step)
            clipped.append(row)
    walked = {step for step, _where in rows}
    assert {"tool raise", "tool realm", "tool forest", "tool pan"} <= walked
    return rows, clipped


def _assert_foot_holds(rows, context):
    """The foot keeps one height whatever the tool, and never lies over the
    drawing: the stage's bottom edge is its top edge."""
    heights = sorted({round(where["bars"]["foot"], 1) for _step, where in rows})
    assert len(heights) == 1, f"the foot changed height with the tool at {context}: {heights}"
    under = [(step, round(where["drawing"]["bottom"] - where["foot"]["top"], 1))
             for step, where in rows if where["drawing"]["bottom"] > where["foot"]["top"] + 1]
    assert not under, f"the foot lay over the drawing at {context}: {under}"


def _assert_foot_on_screen(rows, context):
    """However tall the bars grow, the foot -- Save drawing, Use this
    drawing -- is never pushed past the window's bottom edge."""
    off = [(step, round(where["foot"]["bottom"] - where["window"], 1))
           for step, where in rows if where["foot"]["bottom"] > where["window"] + 0.5]
    assert not off, f"the foot went past the window's edge at {context}: {off}"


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
        _assert_foot_on_screen(rows, atlas_page.viewport["name"])
    else:
        moved = _moves(first, rows)
        assert not moved, f"the drawing moved when the tool changed: {moved}"
        _assert_foot_holds(rows, atlas_page.viewport["name"])
    assert not clipped, "clipped canvas controls:\n" + format_rows(clipped)


def _resize(atlas_page, sizes):
    width, height = sizes[atlas_page.viewport["name"]]
    _set_size(atlas_page, width, height)
    return width, height


def _set_size(atlas_page, width, height, label=None):
    atlas_page.page.set_viewport_size({"width": width, "height": height})
    atlas_page.viewport = {**atlas_page.viewport, "name": label or f"{width}x{height}",
                           "width": width, "height": height}


def _with_text_size(atlas_page, scale, width, height):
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
    """Walk every tool; neither bar nor the foot changes height, the drawing
    stays put and the foot never lies over it."""
    first = page.evaluate(PLACEMENT)
    rows, clipped = _walk_and_read(atlas_page, page)
    heights = {bar: sorted({round(where["bars"][bar], 1) for _step, where in rows})
               for bar in ("strip", "options")}
    assert all(len(seen) == 1 for seen in heights.values()), \
        f"the bars changed height with the tool at {width}x{height}: {heights}"
    moved = _moves(first, rows)
    assert not moved, f"the drawing moved when the tool changed at {width}x{height}: {moved}"
    _assert_foot_holds(rows, atlas_page.viewport["name"])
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
        page = _with_text_size(atlas_page, scale, width, height)
        _assert_held_still(atlas_page, page, width, height)


def test_a_phone_keeps_the_drawing_centred_and_every_control_whole(atlas_page):
    for scale, width, height in PHONES[atlas_page.viewport["name"]]:
        page = _with_text_size(atlas_page, scale, width, height)
        first = page.evaluate(PLACEMENT)
        rows, clipped = _walk_and_read(atlas_page, page)

        def off_centre(where):
            stage, drawing = where["stage"], where["drawing"]
            return (drawing["top"] + drawing["bottom"] - stage["top"] - stage["bottom"]) / 2

        assert abs(off_centre(first)) < 1, f"the drawing opened off the stage's centre: {first}"
        for step, where in rows:
            stage, drawing = where["stage"], where["drawing"]
            context = f"{step} at {width}x{height}, text {scale}"
            assert drawing["top"] >= stage["top"] - 1 and drawing["bottom"] <= stage["bottom"] + 1, \
                f"{context}: the drawing ({drawing}) left the stage ({stage})"
            # The drawing follows the stage's top edge half way, which keeps
            # it at the stage's centre; a move of the bottom edge alone (the
            # foot) leaves it where it was.
            followed = (drawing["top"] - first["drawing"]["top"]) - (stage["top"] - first["stage"]["top"]) / 2
            assert abs(followed) < 1, f"{context}: the drawing strayed {followed:.1f} px from half the bars' move"
            if abs(stage["bottom"] - first["stage"]["bottom"]) < 0.5:
                assert abs(off_centre(where)) < 1, \
                    f"{context}: the drawing is {off_centre(where):.1f} px off the stage's centre"
        _assert_foot_on_screen(rows, f"{width}x{height}, text {scale}")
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
    level = page.locator("#world-canvas-flatten-level")
    assert not level.is_visible()
    # Flatten, like the Sculptor's, levels to a height the author chooses,
    # and its Level takes the rough edge's place.
    page.locator("#world-canvas-tool-flatten").click()
    _settled(page)
    assert level.is_visible() and affect.is_visible() and not rough.is_visible()
    assert level.input_value() == "0.58"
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


FOOT_ACTIONS = """() => {
  const foot = document.querySelector('#world-canvas .world-canvas-foot').getBoundingClientRect();
  return ['world-canvas-download', 'world-canvas-apply'].map(id => {
    const box = document.getElementById(id).getBoundingClientRect();
    return {id, past: Math.round(box.bottom - foot.bottom)};
  }).filter(row => row.past > 0);
}"""


def test_save_and_use_this_drawing_show_without_scrolling_the_foot(atlas_page):
    """The draft's save note kept an empty two-line row in a phone's wrapping
    foot, which put Save drawing and Use this drawing 17 px past the edge of
    the foot's 26dvh scroll. It takes room only when it has something to say,
    and "Draft saved" sits beside the status, so neither moves them."""
    page = _open_canvas(atlas_page)
    assert page.evaluate(FOOT_ACTIONS) == []
    page.evaluate("document.getElementById('world-canvas-save-status').textContent = 'Draft saved'")
    _settled(page)
    assert page.evaluate(FOOT_ACTIONS) == []
