"""Browser contracts for the sheet-first Create workspace.

One strip, one drawer, one stage. The strip holds the route segments, the
seed row, the setup guide and the actions; the brief keeps the whole height;
the stage holds the candidates or the doors. The route chooser and the guide
are cards over the stage. Every control is the original one, moved.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    script_errors = []
    page.on("pageerror", lambda error: script_errors.append(str(error)))
    page.set_default_timeout(5000)
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', markup)
    markup = re.sub(r"<script\b[^>]*>.*?</script>", "", markup, flags=re.S)
    markup = re.sub(r"<link\b[^>]*>", "", markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    for path in styles:
        page.add_style_tag(content=(WEB / path.lstrip("/")).read_text())
    page.add_style_tag(content="""
      *, *::before, *::after { animation: none !important; transition: none !important; }
    """)
    page.evaluate("""() => {
      document.body.dataset.activeWorkspace = 'create';
      document.querySelectorAll('.tab-view').forEach(view =>
        view.classList.toggle('active', view.id === 'tab-explorer'));
      const tab = document.getElementById('tab-explorer');
      // A resolved Generate route, the way create-routing.js leaves it.
      tab.dataset.createRouteState = 'resolved';
      tab.dataset.createPath = 'generate';
      tab.dataset.createShowToolbar = 'true';
      tab.dataset.createShowFoundry = 'true';
      tab.dataset.createShowChecklist = 'true';
      document.getElementById('create-start').classList.add('hidden');
      document.getElementById('create-route').classList.remove('hidden');
      document.getElementById('create-route-title').textContent =
        'Generate a new world · Writing and world building';
      // Stand-ins for the chooser and the guide, which need the server.
      window.switchTab = id => { window.switchedTo = id; };
      // The chooser asks two questions, the way create-routing.js does: the
      // path, then the purpose; only the second resolves the route.
      const PATHS = ['generate','import','draw','deep_time'];
      const PURPOSES = ['campaign','climate','atlas','texture_base','writing'];
      let pendingPath = null;
      const renderChoices = ids => {
        document.getElementById('create-start-choices').innerHTML = ids
          .map(id => `<button type="button" class="create-choice" data-route-choice="${id}"><strong>${id}</strong></button>`).join('');
      };
      document.getElementById('create-route-change').addEventListener('click', () => {
        tab.dataset.createRouteState = 'asking';
        tab.dataset.createPath = '';
        tab.dataset.createPurpose = '';
        pendingPath = null;
        document.getElementById('create-start').classList.remove('hidden');
        renderChoices(PATHS);
      });
      document.getElementById('create-start-back').addEventListener('click', () => {
        pendingPath = null;
        renderChoices(PATHS);
      });
      document.getElementById('create-start-choices').addEventListener('click', event => {
        const choice = event.target.closest('[data-route-choice]');
        if (!choice) return;
        if (!pendingPath) {
          pendingPath = choice.dataset.routeChoice;
          renderChoices(PURPOSES);
          return;
        }
        tab.dataset.createRouteState = 'resolved';
        tab.dataset.createPath = pendingPath;
        tab.dataset.createPurpose = choice.dataset.routeChoice;
        tab.dataset.createShowFoundry = String(pendingPath === 'generate');
        pendingPath = null;
        document.getElementById('create-start').classList.add('hidden');
      });
      document.getElementById('btn-open-checklist').addEventListener('click', () => {
        const host = document.getElementById('creation-checklist');
        const open = host.hidden || host.classList.contains('hidden');
        host.hidden = !open;
        host.classList.toggle('hidden', !open);
      });
    }""")
    page.add_script_tag(path=str(WEB / "create-workspace.js"))
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.locator("#create-strip").count() == 1, {
        "errors": script_errors,
        "module": page.evaluate("typeof AtlasCreateWorkspace"),
    }
    yield page
    page.close()


def _rect(page, selector):
    return page.locator(selector).first.evaluate(
        "el => { const r=el.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }")


def test_the_strip_holds_the_route_on_two_lines(page):
    strip = _rect(page, "#create-contract")
    assert strip["height"] <= 150
    row = _rect(page, "#create-strip")
    assert row["height"] <= 64
    for control in ("create-route-title", "create-route-change"):
        box = _rect(page, f"#{control}")
        assert box["y"] >= row["y"] and box["y"] + box["height"] <= row["y"] + row["height"] + 1, control
    seed = _rect(page, "#create-contract .composer")
    assert seed["y"] >= row["y"] + row["height"] - 1
    assert seed["y"] + seed["height"] <= strip["y"] + strip["height"] + 1
    # Deep Time is a section tab of its own, so it is not a segment as well;
    # Import and Draw open the same pair of cards, so they are one segment.
    assert [b.inner_text() for b in page.locator(".create-route-segment").all()] == [
        "Generate", "Import/Draw"]
    assert page.locator('.create-route-segment[data-create-segment="generate"]').get_attribute("aria-pressed") == "true"
    assert not page.locator("#create-route").is_visible()


def test_the_sheet_actions_follow_the_five_steps_and_stay_on_screen(page):
    """Setup, Advanced settings, Preview and Create sit under step 5.

    Delta V1 feedback: above the previews they read as a second set of
    steps unrelated to the five in the brief. They are the brief's own
    action row now -- after the last step, outside every fold, and pinned
    to the foot of the brief so Generate never scrolls out of reach.
    """
    panel = page.locator("#tab-explorer .brief-panel")
    dock = page.locator("#tab-explorer .brief-panel > .brief-actions.create-brief-dock")
    assert dock.count() == 1
    last_fold = page.locator('.brief-fold[data-brief-fold="step-5"]')
    assert last_fold.evaluate(
        "(fold) => !!(fold.compareDocumentPosition(document.querySelector('.create-brief-dock'))"
        " & Node.DOCUMENT_POSITION_FOLLOWING)")
    for control in ("btn-open-checklist", "btn-advanced-settings",
                    "btn-quick-preview", "btn-generate-full"):
        assert dock.locator(f"#{control}").count() == 1, control
        assert page.locator(f"#{control}").evaluate("el => !el.closest('.brief-fold')"), control
    assert page.locator("#create-strip .create-strip-actions").count() == 0
    # Pinned: scrolled to the top or the bottom, all four stay inside the brief.
    for position in ("0", "1e6"):
        panel.evaluate(f"el => {{ el.scrollTop = {position}; }}")
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
        frame = _rect(page, "#tab-explorer .brief-panel")
        for control in ("btn-open-checklist", "btn-advanced-settings",
                        "btn-quick-preview", "btn-generate-full"):
            box = _rect(page, f"#{control}")
            assert box["y"] >= frame["y"] and box["y"] + box["height"] <= frame["y"] + frame["height"] + 1, (position, control)
    # Folding every step keeps them too.
    page.evaluate("() => document.querySelectorAll('.brief-fold').forEach(f => { f.open = false; })")
    for control in ("btn-advanced-settings", "btn-generate-full"):
        assert page.locator(f"#{control}").is_visible(), control


def test_the_strip_folds_its_readouts_and_keeps_every_control(page):
    """The second line is readouts; the first is the whole of what can be done.

    With a map attached the strip runs to 227px of an 824px sheet, and an
    author works beneath it for an hour after reading it once. So it folds --
    but folding the controls away would leave a sheet that cannot be acted
    on, so only the ledger line goes.
    """
    strip = page.locator("#create-contract")
    toggle = page.locator("#create-strip-toggle")
    before = _rect(page, "#create-contract")["height"]
    assert toggle.get_attribute("aria-expanded") == "true"
    assert toggle.get_attribute("aria-controls") == "create-contract"
    toggle.click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    after = _rect(page, "#create-contract")["height"]
    assert after < before - 40, "folding must actually give the sheet its height back"
    assert toggle.get_attribute("aria-expanded") == "false"
    assert "Show" in (toggle.get_attribute("aria-label") or "")
    # Every control stays; only the readouts go.
    for control in ("btn-generate-full", "btn-quick-preview",
                    "btn-advanced-settings", "btn-open-checklist",
                    "create-route-change", "create-strip-toggle"):
        assert page.locator(f"#{control}").is_visible(), control
    assert not page.locator("#header-seed-input").is_visible()
    assert not page.locator("#create-contract-inputs").is_visible()
    # The measured height the sheet lays itself out against follows.
    assert page.locator("#tab-explorer").evaluate(
        "el => parseInt(getComputedStyle(el).getPropertyValue('--create-strip-h'), 10)") < before
    toggle.click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert _rect(page, "#create-contract")["height"] == before
    assert page.locator("#header-seed-input").is_visible()
    assert strip.is_visible()


def test_a_folded_strip_still_says_why_generate_would_refuse(page):
    """A foundation map that has not been confirmed blocks the run.

    Folded away with the rest of the ledger, an author would press a primary
    that does nothing with no line on the sheet explaining it. `needs-review`
    is the class the generation controls already set for exactly that state.
    """
    page.evaluate("""() => {
      const card = document.getElementById('create-foundation-map');
      card.hidden = false;
      card.classList.add('needs-review');
      document.getElementById('create-strip-toggle').click();
    }""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#create-foundation-map").is_visible(), (
        "a blocking map must survive the fold")
    # Confirmed, it is a readout like the rest and folds with them.
    page.evaluate("""() => document.getElementById('create-foundation-map')
      .classList.remove('needs-review')""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert not page.locator("#create-foundation-map").is_visible()
    page.evaluate("""() => {
      document.getElementById('create-foundation-map').hidden = true;
      document.getElementById('create-strip-toggle').click();
    }""")


def test_the_brief_keeps_the_whole_height_and_scrolls_alone(page):
    tab = _rect(page, "#tab-explorer")
    strip = _rect(page, "#create-contract")
    brief = _rect(page, "#tab-explorer .brief-panel")
    stage = _rect(page, "#tab-explorer .candidate-stage")
    assert brief["y"] <= strip["y"] + strip["height"] + 1
    assert brief["y"] + brief["height"] >= tab["y"] + tab["height"] - 1
    assert brief["width"] >= 400
    assert abs(stage["y"] - brief["y"]) <= 1
    assert page.locator("#tab-explorer .brief-panel").evaluate(
        "el => getComputedStyle(el).overflowY === 'auto' && el.scrollHeight > el.clientHeight")
    assert page.locator("#tab-explorer").evaluate("el => el.scrollHeight <= el.clientHeight + 1")


def test_the_brief_steps_fold_and_keep_their_controls(page):
    folds = page.locator("#tab-explorer .brief-fold")
    assert folds.count() == 5
    assert page.locator(".brief-fold[data-brief-fold='step-1'] #brief-thesis").count() == 1
    assert page.locator(".brief-fold[data-brief-fold='step-5'] #director-panel").count() == 1
    assert page.locator(".brief-fold[data-brief-fold='step-4'] #brief-group-land").count() == 1
    # The sheet's generic summary chevron must not sit on the step's number;
    # the fold's own mark is the one after the head.
    assert page.locator(".brief-fold-summary").first.evaluate(
        "el => getComputedStyle(el, '::before').content") == "none"
    assert page.locator(".brief-fold-summary").first.evaluate(
        "el => getComputedStyle(el, '::after').display") != "none"
    second = page.locator(".brief-fold[data-brief-fold='step-2']")
    body = second.locator("> .brief-fold-body")
    assert second.evaluate("el => el.open")
    assert body.is_visible()
    second.locator("> summary").click()
    assert not second.evaluate("el => el.open")
    assert not body.is_visible()
    second.locator("> summary").click()
    assert body.is_visible()


def test_the_chooser_is_a_card_over_the_stage_and_the_brief_stays_live(page):
    page.locator("#create-route-change").click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    start = _rect(page, "#create-start")
    brief = _rect(page, "#tab-explorer .brief-panel")
    strip = _rect(page, "#create-contract")
    assert page.locator("#create-start").is_visible()
    assert start["x"] >= brief["x"] + brief["width"]
    assert start["y"] >= strip["y"] + strip["height"]
    assert page.locator("#brief-thesis").is_visible()
    page.locator("#brief-thesis").fill("A warm inner sea.")
    assert page.locator("#brief-thesis").input_value() == "A warm inner sea."
    # A segment for one route is the whole answer: no purpose card, the
    # route resolves.
    page.locator('.create-route-segment[data-create-segment="generate"]').click()
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "generate"
    assert page.locator("#tab-explorer").get_attribute("data-create-purpose") == "campaign"
    assert not page.locator("#create-start").is_visible()


def test_a_segment_switch_never_flashes_the_chooser(page):
    # Between the segment click and the server's answer the route is
    # "asking"; the tab wears a switching class for that moment and the
    # chooser stays hidden and the stage stays lit.
    page.locator("#create-route-change").click()
    page.evaluate("document.getElementById('tab-explorer').classList.add('create-route-switching')")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#tab-explorer").get_attribute("data-create-route-state") == "asking"
    assert not page.locator("#create-start").is_visible()
    assert page.locator("#tab-explorer .candidate-stage").evaluate(
        "el => getComputedStyle(el).opacity") == "1"
    page.evaluate("document.getElementById('tab-explorer').classList.remove('create-route-switching')")
    assert page.locator("#create-start").is_visible()
    page.locator('.create-route-segment[data-create-segment="generate"]').click()
    assert not page.locator("#tab-explorer").evaluate("el => el.classList.contains('create-route-switching')")
    # The seed row's options gear is centred in its cell.
    gaps = page.locator("#composer-options > summary").evaluate("""el => {
      const a = el.getBoundingClientRect(), c = el.querySelector('.icon').getBoundingClientRect();
      return [c.x - a.x, a.right - c.right]; }""")
    assert abs(gaps[0] - gaps[1]) <= 2


def test_a_pending_route_governs_the_stage_so_nothing_flashes(page):
    # While the route is being answered the chooser's own state reports a
    # seed search as live; the empty candidates box used to paint for those
    # frames. The pending path decides the stage until the answer lands.
    page.evaluate("""() => {
      const tab = document.getElementById('tab-explorer');
      tab.dataset.createShowFoundry = 'true';
      tab.dataset.createPendingPath = 'import';
      document.getElementById('create-doors').hidden = false;
    }""")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert not page.locator("#tab-explorer .candidate-stage h2").first.is_visible()
    assert page.locator("#create-doors").is_visible()
    assert page.locator("#tab-explorer > .create-workspace").is_visible()
    page.evaluate("delete document.getElementById('tab-explorer').dataset.createPendingPath")


def test_the_merged_segment_opens_both_doors_and_claims_neither(page):
    # One segment for Import and Draw, because they were always one surface.
    # It opens the pair without answering for the author: no card is marked,
    # both are live, and no route has changed yet.
    own = page.locator('.create-route-segment[data-create-segment="own"]')
    own.click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#create-doors").is_visible()
    assert page.locator("#heightfield-drop").is_visible()
    assert page.locator("#btn-draw-world").is_visible()
    assert own.get_attribute("aria-pressed") == "true"
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "generate"
    assert page.locator(".create-door.is-route").count() == 0
    # The doors were asked for, so the seed search steps aside for them.
    assert not page.locator("#tab-explorer .candidate-stage h2").first.is_visible()
    for card in (".create-door.blank-canvas-entry",
                 ".create-door:not(.blank-canvas-entry)"):
        assert page.locator(card).evaluate(
            "el => getComputedStyle(el).cursor") == "pointer", card
    # Clicking a card anywhere but its own controls is the answer.
    page.locator(".create-door.blank-canvas-entry .eyebrow").click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "draw"
    assert own.get_attribute("aria-pressed") == "true"


def test_a_segment_keeps_the_purpose_the_author_gave(page):
    page.locator("#create-route-change").click()
    page.locator('#create-start-choices [data-route-choice="generate"]').click()
    assert page.locator("#create-start-question").is_visible()
    page.locator('#create-start-choices [data-route-choice="writing"]').click()
    assert page.locator("#tab-explorer").get_attribute("data-create-purpose") == "writing"
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    page.locator(".create-door.blank-canvas-entry .eyebrow").click()
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "draw"
    assert page.locator("#tab-explorer").get_attribute("data-create-purpose") == "writing"
    # Change still asks both questions.
    page.locator("#create-route-change").click()
    page.locator('#create-start-choices [data-route-choice="generate"]').click()
    assert page.locator('#create-start-choices [data-route-choice="atlas"]').count() == 1


def test_import_and_draw_keep_their_doors_on_this_sheet(page):
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    doors = page.locator("#create-doors")
    assert doors.is_visible()
    assert page.locator("#tab-explorer #heightfield-drop").count() == 1
    assert page.locator("#tab-explorer #btn-draw-world").count() == 1
    assert page.locator("#tab-explorer #import-workshop").count() == 1
    assert page.locator("#tab-settings #heightfield-drop").count() == 0
    assert page.locator("#heightfield-drop").is_visible()
    assert page.locator("#btn-draw-world").is_visible()
    assert not page.locator("#tab-explorer .candidate-stage h2").first.is_visible()
    # The Generate segment takes the stage back from doors summoned over it.
    page.locator('.create-route-segment[data-create-segment="generate"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert not doors.is_visible()
    assert page.locator("#tab-explorer .candidate-stage h2").first.is_visible()


def test_the_doors_take_real_clicks_on_an_inert_route(page):
    # create-routing.js marks the candidate area inert on Import and Draw;
    # the doors live there now and must still answer the pointer.
    page.evaluate("document.getElementById('create-foundry').inert = true")
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert not page.evaluate("document.getElementById('create-foundry').inert")
    page.evaluate("window.drawClicked = 0; document.getElementById('btn-draw-world').addEventListener('click', () => { window.drawClicked += 1; })")
    page.locator("#btn-draw-world").click()
    assert page.evaluate("window.drawClicked") == 1
    # Reaching for a card's own control answers the route as well, so the
    # author never opens the canvas on somebody else's route.
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "draw"
    assert page.locator("#tab-explorer .capability-crosslink").count() == 0


def test_the_guide_is_a_card_that_overlays_rather_than_pushes(page):
    before = _rect(page, "#tab-explorer .brief-panel")
    page.locator("#btn-open-checklist").click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    guide = _rect(page, "#creation-checklist")
    strip = _rect(page, "#create-contract")
    assert page.locator("#creation-checklist").is_visible()
    assert guide["y"] >= strip["y"] + strip["height"]
    assert guide["x"] >= before["x"] + before["width"]
    after = _rect(page, "#tab-explorer .brief-panel")
    assert abs(after["y"] - before["y"]) <= 1 and abs(after["height"] - before["height"]) <= 1
    assert page.locator("#creation-checklist #create-route-steps").count() == 1
    page.locator("#btn-open-checklist").click()
    assert not page.locator("#creation-checklist").is_visible()


def test_deep_time_puts_its_one_action_under_the_title(page):
    page.evaluate("""() => document.querySelectorAll('.tab-view').forEach(view =>
      view.classList.toggle('active', view.id === 'tab-history'))""")
    run = _rect(page, "#btn-run-history")
    fields = _rect(page, "#tab-history .history-fields")
    head = _rect(page, "#tab-history .history-controls > .side-head")
    assert run["y"] >= head["y"] + head["height"] - 1
    assert run["y"] + run["height"] <= fields["y"]
    # The status line is empty until a run says something (2026-10-02
    # explanation cut), so its place beside the action is what is checked.
    assert page.locator(".history-run-block #history-run-status").count() == 1


def test_compact_create_stacks_the_strip_and_keeps_the_page_scrolling(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    routes = _rect(page, ".create-strip-routes")
    assert routes["x"] >= 0 and routes["x"] + routes["width"] <= 390
    seed = _rect(page, "#create-contract .composer")
    actions = _rect(page, ".create-primary-actions")
    assert seed["y"] + seed["height"] <= actions["y"] + 1
    for control in ("btn-open-checklist", "btn-advanced-settings",
                    "btn-quick-preview", "btn-generate-full"):
        box = _rect(page, f"#{control}")
        assert box["x"] >= 0 and box["x"] + box["width"] <= 390, control
    assert page.locator("#tab-explorer").evaluate("el => getComputedStyle(el).overflowY === 'auto'")
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_workspace_assets_load_after_the_controllers_they_rehome():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    for script in ("create-routing.js", "creation-checklist.js", "candidate-results.js",
                   "import-workshop.js", "world-brief.js", "dashboard-shell.js", "app.js"):
        assert index.index(f'src="{script}"') < index.index('src="create-workspace.js"'), script
    assert index.index('href="/world-workspace.css"') < index.index('href="/create-workspace.css"')
    routing = (WEB / "create-routing.js").read_text(encoding="utf-8")
    assert "context.claimCreateNextAction?.(next, resolved) === true" in routing
    # A segment answers the route in one step rather than driving the
    # chooser's buttons, which re-rendered its cards mid-switch. The shell
    # reaches that step through app.js's one published bridge -- a global of
    # its own would widen the surface test_browser_compatibility_surface pins.
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "function answerCreateRoute(path, purpose) {" in app
    assert "window.atlasSetCreateRoute" not in app
    shell = (WEB / "create-workspace.js").read_text(encoding="utf-8")
    assert "win.AtlasEditorBridge?.answerCreateRoute" in shell


def test_the_secondary_actions_are_one_quiet_line_above_the_two_that_commit(page):
    """Four equal buttons gave the brief no primary (DESIGN-REVIEW.md
    finding 5). The guide and Advanced settings are ways around the sheet:
    one line, no fill. Preview and Create are the sheet's purpose, beneath."""
    guide = _rect(page, "#btn-open-checklist")
    advanced = _rect(page, "#btn-advanced-settings")
    preview = _rect(page, "#btn-quick-preview")
    assert abs(guide["y"] - advanced["y"]) < 2, "one line"
    assert advanced["x"] > guide["x"] + guide["width"], "side by side"
    assert preview["y"] >= guide["y"] + guide["height"], "the commit row is beneath"
    assert advanced["height"] < preview["height"], "quieter than what commits"
    fill = page.locator("#btn-advanced-settings").evaluate(
        "el => getComputedStyle(el).backgroundColor")
    assert fill in ("rgba(0, 0, 0, 0)", "transparent"), fill


def test_a_folded_step_says_what_it_holds(page):
    """Folding a finished step must not hide its decisions: its summary
    carries them, read from the step's own controls."""
    digest = page.locator('.brief-fold[data-brief-fold="step-4"] .brief-fold-digest')
    assert digest.count() == 1
    assert not digest.is_visible(), "an open step shows its controls, not a digest"
    page.locator("#brief-must-have").fill("a long inland sea")
    page.evaluate("""() => { const fold = document.querySelector(
      '.brief-fold[data-brief-fold="step-4"]'); fold.open = false; }""")
    page.wait_for_function("""() => document.querySelector(
      '.brief-fold[data-brief-fold="step-4"] .brief-fold-digest')
      .textContent.includes('a long inland sea')""")
    assert digest.is_visible()
    assert digest.inner_text().startswith("Must have a long inland sea")
    # Every step has one, so any of them can fold without losing its state.
    assert page.locator(".brief-fold .brief-fold-digest").count() == \
        page.locator(".brief-fold").count()


def test_the_step_line_rides_the_strip_on_its_first_line(page):
    """Where the author is on the way to a saved world, on the one thing
    that is on screen in every state of the sheet: quiet text, no frame."""
    steps = page.locator("#create-steps")
    assert steps.evaluate("el => el.closest('.create-strip-row')?.id") == "create-strip"
    # It ends the line with the fold toggle, so neither wraps alone.
    assert steps.evaluate(
        "el => el.nextElementSibling?.id") == "create-strip-toggle"
    row = _rect(page, "#create-strip")
    box = _rect(page, "#create-steps")
    assert box["y"] >= row["y"] and box["y"] + box["height"] <= row["y"] + row["height"] + 1
    # Only the path being walked is shown; the markup carries all three.
    assert page.locator('#create-steps [data-steps-for="search"]').is_visible()
    for path in ("seed", "own"):
        assert not page.locator(f'#create-steps [data-steps-for="{path}"]').is_visible(), path
    labels = page.locator('#create-steps [data-steps-for="search"] li').all_inner_texts()
    assert labels == ["Describe", "Preview candidates", "Choose", "Build"]
    style = steps.evaluate("""el => { const s = getComputedStyle(el);
      return { border: s.borderTopWidth, background: s.backgroundColor }; }""")
    assert style["border"] == "0px", "a line of text, not a frame"
    assert style["background"] in ("rgba(0, 0, 0, 0)", "transparent")


def test_build_details_stand_directly_above_the_button_that_builds(page):
    details = page.locator("#create-build-details")
    assert details.evaluate(
        "el => el.nextElementSibling?.classList.contains('create-primary-actions')")
    assert details.evaluate("el => !!el.closest('.create-brief-dock')")
    assert not details.is_visible(), "only at the build step"
    page.evaluate("() => { document.getElementById('create-build-details').hidden = false; }")
    assert details.is_visible()
    assert _rect(page, "#create-build-details")["y"] < _rect(page, "#btn-generate-full")["y"]


def test_the_purpose_question_is_a_balanced_list_not_four_and_an_orphan(page):
    """Five purposes on a four-column grid left the fifth alone on a row
    (design audit, 2026-10-02). As a list each row has the same width."""
    page.locator("#create-route-change").click()
    page.locator('#create-start-choices [data-route-choice="generate"]').click()
    page.evaluate("""() => { document.getElementById('create-start')
      .dataset.createQuestion = 'purpose'; }""")
    boxes = [page.locator(f'#create-start-choices [data-route-choice="{choice}"]')
             .evaluate("el => { const r = el.getBoundingClientRect();"
                       " return {x: r.x, width: r.width, y: r.y}; }")
             for choice in ("campaign", "climate", "atlas", "texture_base", "writing")]
    assert len({round(box["x"]) for box in boxes}) == 1, boxes
    assert len({round(box["width"]) for box in boxes}) == 1, boxes
    assert [box["y"] for box in boxes] == sorted(box["y"] for box in boxes)


def test_every_land_shape_choice_has_its_own_picture():
    """The pictures are the simulation's own previews of each geography,
    built by tools/build_shape_thumbnails.py. A geography added without one
    would be the only text-only stamp in an even grid of pictures."""
    from world.planet_classes import catalog
    css = (WEB / "create-workspace.css").read_text(encoding="utf-8")
    for row in catalog()["geographies"]:
        image = WEB / "shapes" / f"{row['id']}.jpg"
        assert image.is_file(), f"run python3 -m tools.build_shape_thumbnails ({row['id']})"
        assert f'.pill-btn[data-preset="{row["id"]}"]::before {{ background-image: url("shapes/{row["id"]}.jpg"); }}' in css, row["id"]
