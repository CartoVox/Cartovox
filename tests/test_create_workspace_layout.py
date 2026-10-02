"""Browser contracts for Create as a stepped flow.

One header -- the route segments, the step bar and the route's name -- over
one stage per step: Describe (the brief at full width with its reading and
the search beneath), Candidates (with the Import/Draw doors at its head),
Choose and Build. Only the current step's stage is shown; a step ahead of
the work is inert and says why. The route chooser and the guide are cards
over the stage. Every control is the original one, moved.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


def _open(browser, *, width=1440, height=900, saved_steps=None,
          reachable="describe", path="search"):
    """The Create markup and styles with the shell, and the step model the
    generation controls would publish standing in for them."""
    page = browser.new_page(viewport={"width": width, "height": height})
    script_errors = []
    page.on("pageerror", lambda error: script_errors.append(str(error)))
    page.set_default_timeout(5000)
    markup = (WEB / "index.html").read_text(encoding="utf-8")
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', markup)
    markup = re.sub(r"<script\b[^>]*>.*?</script>", "", markup, flags=re.S)
    markup = re.sub(r"<link\b[^>]*>", "", markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    for path_ in styles:
        page.add_style_tag(content=(WEB / path_.lstrip("/")).read_text())
    page.add_style_tag(content="""
      *, *::before, *::after { animation: none !important; transition: none !important; }
    """)
    page.evaluate("""([saved, reachable, path]) => {
      // about:blank has no storage of its own; the shell gets an in-memory
      // one, seeded with what a previous visit would have left.
      const memory = new Map();
      if (saved) memory.set('cartovox.createStep.v1', saved);
      const store = { getItem: key => memory.has(key) ? memory.get(key) : null,
        setItem: (key, value) => memory.set(key, String(value)),
        removeItem: key => memory.delete(key) };
      Object.defineProperty(window, 'localStorage', { configurable: true, get: () => store });
      window.stepMemory = memory;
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
      // What create-generation-controls.js publishes for the step bar.
      window.publishSteps = (reach, stepPath = 'search', progress = 'describe') => {
        const steps = document.getElementById('create-steps');
        steps.dataset.createPath = stepPath;
        steps.dataset.createStep = progress;
        steps.dataset.createReachable = reach;
      };
      window.publishSteps(reachable, path);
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
    }""", [saved_steps, reachable, path])
    page.add_script_tag(path=str(WEB / "create-workspace.js"))
    _frames(page, 2)
    assert page.locator("#create-strip").count() == 1, {
        "errors": script_errors,
        "module": page.evaluate("typeof AtlasCreateWorkspace"),
    }
    page.script_errors = script_errors
    return page


@pytest.fixture
def page(browser):
    page = _open(browser)
    yield page
    assert page.script_errors == []
    page.close()


def _frames(page, count=1):
    page.evaluate("""count => new Promise(resolve => {
      const step = n => n ? requestAnimationFrame(() => step(n - 1)) : resolve();
      step(count); })""", count)


def _rect(page, selector):
    return page.locator(selector).first.evaluate(
        "el => { const r=el.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }")


def _publish(page, reachable, path="search", progress="describe"):
    page.evaluate("([r, p, s]) => window.publishSteps(r, p, s)", [reachable, path, progress])
    _frames(page)


def _shown_stage(page):
    return page.evaluate("""() => [...document.querySelectorAll('#create-foundry .create-stage')]
      .filter(stage => !stage.hidden).map(stage => stage.dataset.createStage)""")


def _current(page):
    return page.evaluate("""() => [...document.querySelectorAll('#create-steps [aria-current="step"]')]
      .map(button => button.dataset.createGo)""")


# --------------------------------------------------------------------------
# The header and the step bar
# --------------------------------------------------------------------------

def test_the_header_is_the_route_and_the_step_bar_on_one_line(page):
    """The only header. World shape, seed, the options gear, Reset all, the
    inputs ledger and the output and cost lines left it for the steps they
    decide; none of them is in it any more."""
    strip = _rect(page, "#create-contract")
    row = _rect(page, "#create-strip")
    assert row["height"] <= 60
    assert strip["height"] <= row["height"] + 2
    for control in ("create-steps", "create-route-title", "create-route-change"):
        box = _rect(page, f"#{control}")
        assert box["y"] >= row["y"] and box["y"] + box["height"] <= row["y"] + row["height"] + 1, control
    for moved in ("header-seed-input", "header-preset-open", "composer-options",
                  "btn-reset-create-defaults", "create-contract-inputs",
                  "create-output-details", "create-cost-details",
                  "btn-generate-full", "btn-quick-preview"):
        assert page.locator(f"#create-contract #{moved}").count() == 0, moved
    # Deep Time is a start of its own, not a segment; Import and Draw open
    # the same pair of cards, so they are one segment.
    assert [b.inner_text() for b in page.locator(".create-route-segment").all()] == [
        "Generate", "Import/Draw"]
    assert page.locator('.create-route-segment[data-create-segment="generate"]').get_attribute("aria-pressed") == "true"
    assert not page.locator("#create-route").is_visible()


def test_the_step_bar_names_four_steps_and_marks_the_current_one(page):
    steps = page.locator("#create-steps")
    assert steps.evaluate("el => el.closest('.create-strip-row')?.id") == "create-strip"
    assert page.locator('#create-steps [data-steps-for="search"]').is_visible()
    assert not page.locator('#create-steps [data-steps-for="own"]').is_visible()
    names = page.locator('#create-steps [data-steps-for="search"] .create-step-name').all_inner_texts()
    assert names == ["Describe", "Candidates", "Choose", "Build"]
    numbers = page.locator('#create-steps [data-steps-for="search"] .create-step-num').all_inner_texts()
    assert numbers == ["1", "2", "3", "4"]
    assert _current(page) == ["describe"]
    style = steps.evaluate("""el => { const s = getComputedStyle(el);
      return { border: s.borderTopWidth, background: s.backgroundColor }; }""")
    assert style["border"] == "0px", "a line of text, not a frame"
    assert style["background"] in ("rgba(0, 0, 0, 0)", "transparent")
    # Brass marks the current step and nothing else on the bar.
    brass = page.evaluate("""() => [...document.querySelectorAll('#create-steps .create-step-num')]
      .map(num => getComputedStyle(num).color)""")
    assert len(set(brass)) >= 2
    assert brass.count(brass[0]) == 1


def test_a_step_ahead_of_the_work_is_inert_and_says_why(page):
    for step, reason in (("candidates", "Find matches first"),
                         ("choose", "Pick a candidate or enter a seed first"),
                         ("build", "Choose a world with a valid seed first")):
        button = page.locator(f"#create-step-{step}")
        assert button.get_attribute("aria-disabled") == "true", step
        assert button.get_attribute("data-tip") == reason, step
        # A real click: aria-disabled keeps the button focusable and its
        # reason hoverable, so the shell itself must refuse the click.
        button.click(force=True)
        assert _shown_stage(page) == ["describe"], step
    assert page.locator("#create-step-describe").get_attribute("aria-disabled") == "false"
    assert page.locator("#create-step-describe").get_attribute("data-tip") is None


def test_each_step_opens_its_own_stage_and_going_back_keeps_everything(page):
    assert _shown_stage(page) == ["describe"]
    page.locator("#brief-thesis").fill("A warm inner sea.")
    _publish(page, "describe candidates", progress="choose")
    assert page.locator("#create-step-candidates").get_attribute("aria-disabled") == "false"
    # Describe's way forward appears once the shortlist exists.
    assert page.locator("#btn-create-to-candidates").is_visible()
    page.locator("#create-step-candidates").click()
    assert _shown_stage(page) == ["candidates"]
    assert _current(page) == ["candidates"]
    assert page.locator("#create-candidates-title").is_visible()
    back = page.locator("#btn-create-back-candidates")
    assert back.inner_text() == "← Describe"
    assert not page.locator("#btn-create-to-choose").is_visible(), "nothing chosen yet"
    back.click()
    assert _shown_stage(page) == ["describe"]
    assert page.locator("#brief-thesis").input_value() == "A warm inner sea."
    # Back moves focus to the stage it opens, for anyone not using a mouse.
    assert page.evaluate("document.activeElement.id") == "create-describe-title"
    _publish(page, "describe candidates choose build", progress="build")
    for step in ("choose", "build"):
        page.locator(f"#create-step-{step}").click()
        assert _shown_stage(page) == [step]
        assert _current(page) == [step]
    assert page.locator("#btn-create-back-build").inner_text() == "← Choose"
    # A step that stops being reachable gives way to the nearest one before.
    _publish(page, "describe candidates", progress="choose")
    assert _shown_stage(page) == ["candidates"]


def test_the_steps_are_reachable_by_keyboard(page):
    _publish(page, "describe candidates", progress="choose")
    page.locator("#create-step-describe").focus()
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.id") == "create-step-candidates"
    page.keyboard.press("Enter")
    assert _shown_stage(page) == ["candidates"]
    page.keyboard.press("End")
    assert page.evaluate("document.activeElement.id") == "create-step-build"
    page.keyboard.press("Enter")
    assert _shown_stage(page) == ["candidates"], "an unreachable step stays shut"
    page.keyboard.press("Home")
    page.keyboard.press("Space")
    assert _shown_stage(page) == ["describe"]
    tag = page.evaluate("""() => [...document.querySelectorAll('#create-steps .create-step')]
      .map(button => button.tagName + ':' + button.tabIndex)""")
    assert all(item == "BUTTON:0" for item in tag), tag


def test_the_step_survives_a_reload(browser):
    """The step on screen is stored per path, and a reload opens it as soon
    as the restored work reaches it -- and as near to it as it can before."""
    page = _open(browser, saved_steps=json.dumps({"search": "choose", "own": "map"}),
                 reachable="describe candidates", path="search")
    try:
        assert _shown_stage(page) == ["candidates"], "nearest step the work reaches"
        _publish(page, "describe candidates choose build", progress="build")
        assert _shown_stage(page) == ["choose"]
        page.locator("#create-step-build").click()
        saved = json.loads(page.evaluate("window.stepMemory.get('cartovox.createStep.v1')"))
        assert saved["search"] == "build"
        assert page.script_errors == []
    finally:
        page.close()


def test_the_searches_and_the_starts_open_their_steps(page):
    # The search opens its stage at once; the scan shows there.
    page.locator("#btn-roll-batch").click()
    assert _shown_stage(page) == ["candidates"]
    page.locator("#create-step-describe").click()
    # "I have a seed" opens Choose as soon as the controls take the seed path.
    page.locator("#btn-create-seed-shortcut").click()
    assert _shown_stage(page) == ["describe"]
    _publish(page, "describe choose build", path="seed", progress="preview")
    assert _shown_stage(page) == ["choose"]
    assert page.locator("#header-seed-input").is_visible()
    # Deep Time stays exactly as it is: the start opens its own section.
    page.locator("#create-step-describe").click()
    page.locator("#btn-create-deep-time").click()
    assert page.evaluate("window.switchedTo") == "history"


def test_revealing_a_control_opens_the_stage_that_holds_it(page):
    """The guide, the tour and the route's signposts reveal controls by id;
    a control on a hidden stage has to bring its stage with it."""
    _publish(page, "describe candidates", progress="choose")
    reveal = "id => window.AtlasCreateWorkspaceController.revealStageOf(document.getElementById(id))"
    page.evaluate(reveal, "seed-grid")
    assert _shown_stage(page) == ["candidates"]
    page.evaluate(reveal, "create-tuning")
    assert _shown_stage(page) == ["describe"]
    # A stage ahead of the work opens the furthest one that can be.
    page.evaluate(reveal, "btn-generate-full")
    assert _shown_stage(page) == ["candidates"]


def test_the_brief_opened_off_import_returns_to_it(page):
    _publish(page, "map review build", path="own", progress="review")
    assert page.locator('#create-steps [data-steps-for="own"]').is_visible()
    names = page.locator('#create-steps [data-steps-for="own"] .create-step-name').all_inner_texts()
    assert names == ["Import or draw", "Confirm coastline", "Build"]
    page.locator("#create-step-own-build").click()
    assert _shown_stage(page) == ["build"]
    page.locator("#btn-create-edit-brief").click()
    assert _shown_stage(page) == ["describe"]
    assert _current(page) == [], "the brief is not one of this path's steps"
    # The map is the geography, so no seed search stands under the brief.
    assert not page.locator("#btn-roll-batch").is_visible()
    back = page.locator("#btn-create-back-describe")
    assert back.inner_text() == "← Build"
    back.click()
    assert _shown_stage(page) == ["build"]
    assert _current(page) == ["build"]


# --------------------------------------------------------------------------
# Step 1 · Describe
# --------------------------------------------------------------------------

def test_describe_is_the_brief_at_full_width_with_its_reading_beside_it(page):
    tab = _rect(page, "#tab-explorer")
    strip = _rect(page, "#create-contract")
    stage = _rect(page, "#create-stage-describe")
    brief = _rect(page, "#tab-explorer .brief-panel")
    reading = _rect(page, "#brief-reading")
    assert stage["y"] >= strip["y"] + strip["height"] - 1
    assert stage["y"] + stage["height"] >= tab["y"] + tab["height"] - 1
    assert brief["width"] >= 640, "the brief is the stage, not a drawer"
    assert reading["x"] >= brief["x"] + brief["width"], "the reading sits beside it"
    assert reading["width"] >= 260
    assert page.locator("#brief-reading #brief-thesis-reading").count() == 1
    assert page.locator("#brief-reading #header-preset-open").count() == 1
    assert page.locator("#brief-reading").get_attribute("aria-labelledby") == "brief-reading-title"
    # An empty reading says so in one line.
    assert page.locator(".brief-reading-empty").is_visible()
    # No seed on this step: it first appears with the world it belongs to.
    assert page.locator("#create-stage-describe #header-seed-input").count() == 0
    # The stage scrolls; the sheet does not.
    assert page.locator("#create-stage-describe").evaluate(
        "el => getComputedStyle(el).overflowY === 'auto' && el.scrollHeight > el.clientHeight")
    assert page.locator("#tab-explorer").evaluate("el => el.scrollHeight <= el.clientHeight + 1")


def test_the_search_ends_the_brief_and_stays_on_screen(page):
    """Find, its depth and its cost, then the two other ways in, pinned to
    the foot of the stage so the search never scrolls away."""
    foot = page.locator("#create-stage-describe > .create-stage-foot")
    for control in ("brief-budget", "btn-roll-batch", "btn-create-seed-shortcut",
                    "btn-create-deep-time"):
        assert foot.locator(f"#{control}").count() == 1, control
    stage = page.locator("#create-stage-describe")
    for position in ("0", "1e6"):
        stage.evaluate(f"el => {{ el.scrollTop = {position}; }}")
        _frames(page)
        frame = _rect(page, "#create-stage-describe")
        for control in ("btn-roll-batch", "btn-create-seed-shortcut", "btn-create-deep-time"):
            box = _rect(page, f"#{control}")
            assert box["y"] >= frame["y"] and box["y"] + box["height"] <= frame["y"] + frame["height"] + 1, (position, control)
    # Depth beside the search, and the cost on the same line.
    search, depth = _rect(page, "#btn-roll-batch"), _rect(page, "#brief-budget")
    assert abs((search["y"] + search["height"] / 2) - (depth["y"] + depth["height"] / 2)) < 4
    page.evaluate("() => document.querySelectorAll('.brief-fold').forEach(f => { f.open = false; })")
    assert page.locator("#btn-roll-batch").is_visible()


def test_the_ways_around_the_brief_are_one_quiet_line_at_its_head(page):
    """The guide, Reset all and Advanced settings are ways around the sheet,
    not what it is for: one line, no fill, quieter than the search."""
    guide = _rect(page, "#btn-open-checklist")
    reset = _rect(page, "#btn-reset-create-defaults")
    advanced = _rect(page, "#btn-advanced-settings")
    search = _rect(page, "#btn-roll-batch")
    assert abs(guide["y"] - advanced["y"]) < 2 and abs(reset["y"] - advanced["y"]) < 2, "one line"
    assert guide["x"] < reset["x"] < advanced["x"]
    assert advanced["y"] < search["y"]
    assert advanced["height"] < search["height"], "quieter than what commits"
    for control in ("btn-open-checklist", "btn-reset-create-defaults", "btn-advanced-settings"):
        fill = page.locator(f"#{control}").evaluate("el => getComputedStyle(el).backgroundColor")
        assert fill in ("rgba(0, 0, 0, 0)", "transparent"), (control, fill)


# --------------------------------------------------------------------------
# Steps 3 and 4 until tracks 2 and 3 land
# --------------------------------------------------------------------------

def test_choose_holds_the_seed_and_its_preview(page):
    _publish(page, "describe choose build", path="seed", progress="preview")
    page.locator("#create-step-choose").click()
    seed, preview = _rect(page, "#header-seed-input"), _rect(page, "#btn-quick-preview")
    assert abs((seed["y"] + seed["height"]) - (preview["y"] + preview["height"])) < 3, "level"
    assert page.locator("#btn-create-to-build").is_visible()


def test_build_states_what_it_makes_above_the_button_that_builds(page):
    _publish(page, "describe candidates choose build", progress="build")
    page.locator("#create-step-build").click()
    details = page.locator("#create-build-details")
    sheet = page.locator("#create-stage-build > .create-toolbar")
    assert details.evaluate("el => el.parentElement.firstElementChild === el")
    page.evaluate("() => { document.getElementById('create-build-details').hidden = false; }")
    assert details.is_visible()
    assert _rect(page, "#create-build-details")["y"] < _rect(page, "#btn-generate-full")["y"]
    assert sheet.get_attribute("aria-label") == "Generation contract"
    # The gear's options are a labelled disclosure here, not a popover.
    options = page.locator("#composer-options")
    assert "Generation options" in options.locator("> summary").inner_text()
    options.locator("> summary").click()
    assert page.locator("#header-tier-full").is_visible()
    popover = _rect(page, "#composer-options > .popover")
    assert popover["y"] > _rect(page, "#composer-options > summary")["y"]
    for control in ("create-contract-inputs", "create-output-details", "create-cost-details"):
        assert sheet.locator(f"#{control}").count() == 1, control
    # An attached map is named here, where Generate is pressed.
    page.evaluate("() => { const card = document.getElementById('create-foundation-map');"
                  " card.hidden = false; card.classList.add('needs-review'); }")
    assert page.locator("#create-foundation-map").is_visible()


# --------------------------------------------------------------------------
# The route chooser, the doors and the guide
# --------------------------------------------------------------------------

def test_the_chooser_is_a_card_over_the_stage_and_the_brief_stays_live(page):
    page.locator("#create-route-change").click()
    _frames(page)
    start = _rect(page, "#create-start")
    thesis = _rect(page, "#brief-thesis")
    strip = _rect(page, "#create-contract")
    assert page.locator("#create-start").is_visible()
    assert start["x"] >= thesis["x"] + thesis["width"] / 2, "the story stays in view"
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
    _frames(page)
    assert page.locator("#tab-explorer").get_attribute("data-create-route-state") == "asking"
    assert not page.locator("#create-start").is_visible()
    assert page.locator("#tab-explorer .create-describe-foot .candidate-search-actions").evaluate(
        "el => getComputedStyle(el).opacity") == "1"
    page.evaluate("document.getElementById('tab-explorer').classList.remove('create-route-switching')")
    assert page.locator("#create-start").is_visible()
    page.locator('.create-route-segment[data-create-segment="generate"]').click()
    assert not page.locator("#tab-explorer").evaluate("el => el.classList.contains('create-route-switching')")


def test_a_pending_route_governs_the_stage_so_nothing_flashes(page):
    # While the route is being answered the chooser's own state reports a
    # seed search as live; the empty candidates box used to paint for those
    # frames. The pending path decides the stage until the answer lands.
    page.evaluate("""() => {
      const tab = document.getElementById('tab-explorer');
      tab.dataset.createShowFoundry = 'true';
      tab.dataset.createPendingPath = 'import';
      document.getElementById('create-doors').hidden = false;
      // The controls publish again while the route is answered.
      window.publishSteps('map', 'own', 'map');
    }""")
    _frames(page)
    assert not page.locator("#tab-explorer .candidate-stage h2").first.is_visible()
    assert page.locator("#create-doors").is_visible()
    assert page.locator("#tab-explorer > .create-workspace").is_visible()
    page.evaluate("delete document.getElementById('tab-explorer').dataset.createPendingPath")


def test_the_guide_is_a_card_that_overlays_rather_than_pushes(page):
    before = _rect(page, "#create-stage-describe")
    page.locator("#btn-open-checklist").click()
    _frames(page)
    guide = _rect(page, "#creation-checklist")
    strip = _rect(page, "#create-contract")
    assert page.locator("#creation-checklist").is_visible()
    assert guide["y"] >= strip["y"] + strip["height"]
    after = _rect(page, "#create-stage-describe")
    assert abs(after["y"] - before["y"]) <= 1 and abs(after["height"] - before["height"]) <= 1
    assert page.locator("#creation-checklist #create-route-steps").count() == 1
    page.locator("#btn-open-checklist").click()
    assert not page.locator("#creation-checklist").is_visible()


def test_compact_create_stacks_the_header_and_keeps_the_page_scrolling(browser):
    page = _open(browser, width=390, height=844, reachable="describe candidates")
    try:
        routes = _rect(page, ".create-strip-routes")
        assert routes["x"] >= 0 and routes["x"] + routes["width"] <= 390
        bar = _rect(page, "#create-steps")
        assert bar["x"] >= 0 and bar["x"] + bar["width"] <= 390
        # Numbers for every step, a name only for the current one.
        shown = page.evaluate("""() => [...document.querySelectorAll(
          '#create-steps [data-steps-for="search"] .create-step-name')]
          .map(name => name.getBoundingClientRect().width > 2)""")
        assert shown == [True, False, False, False]
        for control in ("btn-open-checklist", "btn-advanced-settings",
                        "btn-roll-batch", "btn-create-seed-shortcut"):
            box = _rect(page, f"#{control}")
            assert box["x"] >= 0 and box["x"] + box["width"] <= 390, control
        stage = _rect(page, "#create-stage-describe")
        assert stage["width"] >= 380, "the stage runs the full width"
        assert page.locator("#tab-explorer").evaluate("el => getComputedStyle(el).overflowY === 'auto'")
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        page.locator("#create-step-candidates").click()
        assert _shown_stage(page) == ["candidates"]
        assert page.locator('#create-steps [data-step-state="current"] .create-step-name').inner_text() == "Candidates"
        assert page.script_errors == []
    finally:
        page.close()


# --------------------------------------------------------------------------
# The brief, the doors, Deep Time and the assets
# --------------------------------------------------------------------------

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
    # The Import/Draw bar shows while the doors are up.
    assert page.locator('#create-steps [data-steps-for="own"]').is_visible()
    assert _current(page) == ["map"]
    # The Generate segment takes the stage back from doors summoned over it:
    # the search path's own step, the brief.
    page.locator('.create-route-segment[data-create-segment="generate"]').click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert not doors.is_visible()
    assert _shown_stage(page) == ["describe"]
    assert page.locator('#create-steps [data-steps-for="search"]').is_visible()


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
