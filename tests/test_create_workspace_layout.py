"""Browser contracts for Create as a stepped flow.

One header -- the route segments, the step bar and the route's name -- over
one stage per step: Describe (the brief at full width with its reading and
the way to Candidates beneath), Candidates (search and its saved results),
Build. Only the current step's stage is shown; a step ahead of
the work is inert and says why. The route chooser is a card over the stage.
Every control is the original one, moved.
"""
from __future__ import annotations

from app_composition_probe import run_app_section


import json
import re
from pathlib import Path

import pytest

from world.variation_controls import catalog as variation_catalog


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
        'Generate a world · Writing and world building';
      // Stand-in for the chooser, which needs the server.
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
    # the same pair of cards, so they are one segment; a region has its own;
    # the worlds that are not a globe share World shapes, a menu.
    assert [b.inner_text() for b in page.locator(".create-route-segment").all()] == [
        "Generate", "Import/Draw", "Region world", "World shapes"]
    assert page.locator('.create-route-segment[data-create-segment="generate"]').get_attribute("aria-pressed") == "true"
    assert not page.locator("#create-route").is_visible()


def test_the_step_bar_names_three_steps_and_marks_the_current_one(page):
    steps = page.locator("#create-steps")
    assert steps.evaluate("el => el.closest('.create-strip-row')?.id") == "create-strip"
    assert page.locator('#create-steps [data-steps-for="search"]').is_visible()
    assert not page.locator('#create-steps [data-steps-for="own"]').is_visible()
    names = page.locator('#create-steps [data-steps-for="search"] .create-step-name').all_inner_texts()
    assert names == ["Describe", "Candidates", "Build"]
    numbers = page.locator('#create-steps [data-steps-for="search"] .create-step-num').all_inner_texts()
    assert numbers == ["1", "2", "3"]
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
    for step, reason in (("build", "Pick a candidate or enter a seed first"),):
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
    # The way on stands at the foot's end whether or not a world is chosen
    # yet (candidate-choice.js disables it, with the reason, until one is).
    onward = _rect(page, "#btn-create-to-choose")
    assert onward["x"] > _rect(page, "#btn-create-back-candidates")["x"] + 200
    back.click()
    assert _shown_stage(page) == ["describe"]
    assert page.locator("#brief-thesis").input_value() == "A warm inner sea."
    # Back moves focus to the stage's first meaningful control -- on
    # Describe, the story -- for anyone not using a mouse.
    assert page.evaluate("document.activeElement.id") == "brief-thesis"
    _publish(page, "describe candidates build", progress="build")
    for step in ("build",):
        page.locator(f"#create-step-{step}").click()
        assert _shown_stage(page) == [step]
        assert _current(page) == [step]
    assert page.locator("#btn-create-back-build").inner_text() == "← Candidates"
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
        _publish(page, "describe candidates build", progress="build")
        assert _shown_stage(page) == ["build"]
        page.locator("#create-step-build").click()
        saved = json.loads(page.evaluate("window.stepMemory.get('cartovox.createStep.v1')"))
        assert saved["search"] == "build"
        assert page.script_errors == []
    finally:
        page.close()


def test_the_searches_and_the_starts_open_their_steps(page):
    # The search opens its stage at once; the scan shows there.
    page.locator("#btn-create-to-candidates").click()
    assert _shown_stage(page) == ["candidates"]
    page.locator("#create-step-describe").click()
    # The Build step opens the existing seed field directly.
    _publish(page, "describe build", path="seed", progress="preview")
    page.locator('#create-step-build').click()
    assert _shown_stage(page) == ["build"]
    assert page.locator("#header-seed-input").is_visible()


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
    _publish(page, "map review placement guides details build", path="own", progress="review")
    assert page.locator('#create-steps [data-steps-for="own"]').is_visible()
    names = [" ".join(name.split()) for name in page.locator(
        '#create-steps [data-steps-for="own"] .create-step-name').all_inner_texts()]
    assert names == ["Import or draw", "Coastline", "On the planet",
                     "Guide layers optional", "Details optional", "Candidates optional", "Build"]
    page.locator("#create-step-own-build").click()
    assert _shown_stage(page) == ["build"]
    page.locator("#btn-create-edit-brief").click()
    assert _shown_stage(page) == ["describe"]
    assert _current(page) == [], "the brief is not one of this path's steps"
    # The map is the geography, so no seed search stands under the brief.
    assert not page.locator("#btn-roll-batch").is_visible()
    assert page.locator('.create-describe-foot').count() == 0
    assert page.locator('#btn-create-to-candidates').is_hidden()
    back = page.locator("#btn-create-back-describe")
    assert back.inner_text() == "← Build"
    back.click()
    assert _shown_stage(page) == ["build"]
    assert _current(page) == ["build"]


# --------------------------------------------------------------------------
# Step 1 · Describe
# --------------------------------------------------------------------------

def test_describe_is_an_index_a_section_and_your_world_so_far(page):
    """The brief seen whole: the section index on the left, the section
    being written in the main area, "Your world so far" in the side panel,
    on the shared frame. The sheet and the stage never scroll."""
    tab = _rect(page, "#tab-explorer")
    strip = _rect(page, "#create-contract")
    stage = _rect(page, "#create-stage-describe")
    index = _rect(page, "#brief-index")
    brief = _rect(page, "#tab-explorer .brief-panel")
    reading = _rect(page, "#brief-reading")
    assert stage["y"] >= strip["y"] + strip["height"] - 1
    assert stage["y"] + stage["height"] >= tab["y"] + tab["height"] - 1
    assert index["x"] + index["width"] <= brief["x"], "direct sections beside the editor"
    assert page.locator('#brief-index').get_attribute('aria-orientation') == 'vertical'
    assert page.locator('.brief-index-heading').all_text_contents() == ['Start here', 'Refine as needed']
    assert brief["width"] >= 560, "the section is the main area, not a drawer"
    assert reading["x"] >= brief["x"] + brief["width"], "the summary sits beside it"
    assert reading["width"] >= 300
    assert abs(brief["y"] - reading["y"]) < 2, "editor and reading share a top line"
    assert page.locator("#create-stage-describe").evaluate(
        "el => el.classList.contains('create-framed')")
    assert page.locator("#brief-reading #brief-thesis-reading").count() == 1
    assert page.locator("#brief-reading #header-preset-open").count() == 1
    assert page.locator("#brief-reading").get_attribute("aria-labelledby") == "brief-reading-title"
    assert page.locator("#brief-reading-title").inner_text().lower() == "your world so far"
    # An empty reading says so in one line.
    assert page.locator(".brief-reading-empty").is_visible()
    # No seed on this step: it first appears with the world it belongs to.
    assert page.locator("#create-stage-describe #header-seed-input").count() == 0
    # Neither the sheet nor the stage scrolls; a long section scrolls inside
    # its own pane.
    for selector in ("#tab-explorer", "#create-stage-describe"):
        assert page.locator(selector).evaluate(
            "el => el.scrollHeight <= el.clientHeight + 1"), selector
    assert page.locator("#tab-explorer .brief-panel").evaluate(
        "el => getComputedStyle(el).overflowY") == "auto"


@pytest.mark.parametrize('width,height,text_scale', [
    (1440, 900, '1'), (1280, 720, '1'),
    (1440, 900, '1.25'), (1280, 720, '1.25'),
    (768, 1024, '1'), (390, 844, '1'), (320, 768, '1'),
    (390, 844, '1.25'),
])
def test_describe_opens_candidates_where_search_depth_lives(page, width, height, text_scale):
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("scale => document.documentElement.dataset.textScale = scale", text_scale)
    assert page.locator('.create-describe-foot, #btn-create-seed-shortcut').count() == 0
    actions = page.locator('#create-stage-describe > header .create-describe-actions')
    for control in ('btn-reset-create-defaults', 'btn-create-to-candidates'):
        assert actions.locator(f'#{control}').is_visible()
        box = _rect(page, f'#{control}')
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
        if width <= 620:
            assert box['height'] >= 44
    reset = _rect(page, '#btn-reset-create-defaults')
    search = _rect(page, '#btn-create-to-candidates')
    assert 0 <= search['x'] - reset['x'] - reset['width'] <= 16
    assert abs(search['y'] - reset['y']) <= 1
    page.locator('#btn-create-to-candidates').click()
    assert _shown_stage(page) == ['candidates']
    if width <= 620 and not page.locator('#candidate-history-panel').evaluate('el=>el.open'):
        page.locator('#candidate-history-panel > summary').click()
    for control in ('candidate-search-depth', 'btn-roll-batch', 'candidate-search-history',
                    'btn-candidate-search-previous', 'btn-candidate-search-next'):
        assert page.locator(f'#{control}').is_visible()
        box = _rect(page, f'#{control}')
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
    # Each depth names its time on this machine (POST /api/search/pace), or
    # its seeds until that is known.
    labels = page.locator('#candidate-search-depth option').all_text_contents()
    assert [label.split(' · ')[0] for label in labels] == [
        'Quick', 'Thorough', 'Deep', 'Extended', 'Exhaustive', 'Maximum']
    assert all(re.search(r' · (about \d+ (s|min)|under 2 s|\d+ seeds)$', label) for label in labels)
    assert not page.locator('#brief-budget').is_visible()


@pytest.mark.parametrize('width,height,theme,scale', [
    (1440, 900, 'cartovox-dark', 1),
    (1280, 720, 'parchment-light', 1),
    (1280, 720, 'cartovox-dark', 1.25),
    (800, 900, 'parchment-light', 1),
])
def test_tectonic_settings_open_below_the_full_width_drawing(browser, tmp_path, width, height, theme, scale):
    from world.tectonic_director import catalog

    page = _open(browser, width=width, height=height)
    try:
        page.evaluate("([theme, scale]) => { document.documentElement.dataset.appTheme = theme; "
                      "document.documentElement.dataset.textScale = scale; "
                      "document.documentElement.style.setProperty('--text-scale', scale); }", [theme, scale])
        for script in ('shared-helpers.js', 'map-geometry.js', 'tectonic-director.js'):
            page.add_script_tag(path=str(WEB / script))
        page.evaluate("""catalog => {
          window.director = AtlasTectonicDirector.create({document, window,
            storage: window.localStorage, mapGeometry: AtlasMapGeometry,
            escapeHtml: text => String(text).replaceAll('<', '&lt;'),
            fetch: async url => ({ok:true, json:async()=> url.endsWith('/preflight')
              ? {empty:false, intent:{plates:[]}, problems:[{message:'Check this margin', severity:'impossible'}]}
              : catalog})});
          window.director.init();
        }""", catalog())
        page.locator('#brief-tab-tectonics').click()
        toggles = page.locator('[data-director-stage]')
        assert toggles.count() == 6
        assert page.locator('[data-director-stage-panel]:visible').count() == 0
        canvas = _rect(page, '#director-map')
        layout = _rect(page, '.director-layout')
        navigation = _rect(page, '.director-stage-nav')
        assert canvas['width'] >= layout['width'] - 2
        assert navigation['y'] >= canvas['y'] + canvas['height']
        page.screenshot(path=str(tmp_path / 'tectonics-collapsed.png'))
        # Every section is reachable with the keyboard; switching/collapsing
        # leaves the drawing's dimensions unchanged.
        for toggle in toggles.all():
            toggle.focus()
            toggle.press('Enter')
            assert toggle.get_attribute('aria-expanded') == 'true'
            assert page.locator('[data-director-stage-panel]:visible').count() == 1
            assert _rect(page, '#director-map')['width'] == canvas['width']
            assert page.evaluate('document.activeElement.dataset.directorStage') == toggle.get_attribute('data-director-stage')
            toggle.press('Enter')
            assert page.locator('[data-director-stage-panel]:visible').count() == 0
        # Drawing, draft checks, apply and undo still use the original state.
        page.locator('[data-director-map-tool="plate"]').click()
        page.locator('#director-map').click(position={'x':canvas['width'] / 2, 'y':canvas['height'] / 2})
        assert page.evaluate('director.state().plates.length') == 1
        page.locator('#btn-director-undo').click()
        assert page.evaluate('director.state().plates.length') == 0
        page.locator('[data-director-stage="hotspots"]').click()
        page.get_by_role('button', name='Add hotspot', exact=True).click()
        row = page.locator('#director-stage-hotspots .director-row')
        row.locator('input[type=number]').nth(0).fill('15')
        row.locator('input[type=number]').nth(0).press('Tab')
        row.locator('input[type=number]').nth(1).fill('30')
        row.locator('input[type=number]').nth(1).press('Tab')
        page.locator('#btn-director-apply').click()
        assert page.evaluate('director.payload().hotspots[0].lat') == 15
        assert page.locator('[data-director-stage="audit"]').get_attribute('aria-expanded') == 'true'
        assert page.locator('#director-conflict-count').inner_text() == '1'
        assert 'Check this margin' in page.locator('#director-problems').inner_text()
        page.locator('[data-director-stage="hotspots"]').click()
        assert page.locator('#director-problems').is_hidden()
        assert row.locator('input[type=number]').nth(0).input_value() == '15'
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert page.script_errors == []
        page.screenshot(path=str(tmp_path / 'tectonics-expanded.png'))
        # Editing invalidates both the report and its compact warning count.
        row.locator('input[type=number]').nth(0).fill('16')
        row.locator('input[type=number]').nth(0).press('Tab')
        page.locator('[data-director-stage="audit"]').click()
        assert page.locator('#director-conflict-count').is_hidden()
        assert page.locator('#director-problems').inner_text() == 'Not checked.'
    finally:
        page.close()


def test_the_ways_around_the_brief_are_one_quiet_line_at_its_head(page):
    """Reset all is a way around the sheet, not what it is
    for: one line, quieter than the search. It carries a tone, never brass
    (a tester could not tell bare words were clickable). Advanced settings
    is not among them: it is the brief's own section, under Limits."""
    reset = _rect(page, "#btn-reset-create-defaults")
    search = _rect(page, "#btn-create-to-candidates")
    assert abs(reset["y"] - search["y"]) <= 1
    assert reset['x'] + reset['width'] < search['x']
    assert reset["height"] <= 44, "Reset remains compact"
    brass = page.locator("#btn-roll-batch").evaluate("el => getComputedStyle(el).backgroundColor")
    for control in ("btn-reset-create-defaults",):
        fill = page.locator(f"#{control}").evaluate("el => getComputedStyle(el).backgroundColor")
        assert fill not in ("rgba(0, 0, 0, 0)", "transparent"), (control, "reads as a button")
        assert fill != brass, (control, "never brass")
    assert page.locator("#create-stage-describe .create-stage-head #brief-tab-advanced").count() == 0
    limits, advanced = _rect(page, "#brief-tab-limits"), _rect(page, "#brief-tab-advanced")
    assert advanced["y"] >= limits["y"] + limits["height"], "Advanced follows Limits in the direct section rail"
    assert abs(advanced["x"] - limits["x"]) < 2


# --------------------------------------------------------------------------
# Steps 3 and 4 until tracks 2 and 3 land
# --------------------------------------------------------------------------

def test_choose_holds_the_seed_beside_its_map_and_its_preview(page):
    """On the "I have a seed" path Choose is the same view a chosen
    candidate gets: the map large, and beside it the seed (here the field),
    the facts and Preview this seed."""
    _publish(page, "describe build", path="seed", progress="preview")
    page.locator("#create-step-build").click()
    seed, preview = _rect(page, "#header-seed-input"), _rect(page, "#btn-quick-preview")
    picture = _rect(page, ".create-choose-map")
    assert picture["width"] >= 600, "the world large"
    assert picture["x"] + picture["width"] <= seed["x"], "the seed beside it"
    # Preview this seed is the step's own way around it, in the head row.
    assert page.locator("#create-stage-build > .create-stage-head #btn-quick-preview").count() == 1
    assert preview["y"] + preview["height"] <= picture["y"]
    assert page.locator("#btn-generate-full").is_visible()
    assert page.locator("#create-make").is_visible()
    assert page.locator("#btn-create-to-build").count() == 0


def test_build_is_one_sheet_with_generate_at_its_foot(page):
    """What it builds from, the brief in a line, what to make with its
    cost, the options folded in place -- and Generate at the foot, where
    every step keeps its way on."""
    _publish(page, "describe candidates build", progress="build")
    page.locator("#create-step-build").click()
    sheet = page.locator("#create-build-details")
    assert sheet.is_visible()
    # The shared frame: the head, the main area beside the side panel, and
    # the action bar; the stage itself never scrolls.
    assert page.locator("#create-stage-build").get_attribute("class").split().count("create-framed") == 1
    main, side = _rect(page, ".create-build-preview"), _rect(page, ".create-build-side")
    assert side["x"] > main["x"] + main["width"]
    assert abs(side["y"] - main["y"]) < 1
    for selector in ("#create-world-seed", "#create-contract-inputs", "#create-build-time",
                     "#composer-options", "#create-cost-details"):
        assert page.locator(f".create-build-side {selector}").count() == 1, selector
    order = ["#create-build-lead", "#create-make", "#btn-generate-full"]
    tops = [_rect(page, selector)["y"] for selector in order]
    assert tops == sorted(tops), dict(zip(order, tops))
    assert page.locator("#create-stage-build").evaluate(
        "el => el.scrollHeight <= el.clientHeight + 1")
    assert page.locator("#btn-generate-full").evaluate(
        "el => el.parentElement.classList.contains('create-stage-foot')")
    # Four output choices stand vertically beside the preview.
    options = page.locator(".create-make-option")
    assert options.count() == 4
    rows = {round(_rect(page, f".create-make-option:nth-of-type({n})")["y"]) for n in range(1, 5)}
    assert len(rows) == 4
    for name in page.locator(".create-make-option > strong").all():
        assert name.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), name.inner_text()
    # The gear's options are a labelled disclosure here, not a popover.
    gear = page.locator("#composer-options")
    assert "Generation options" in gear.locator("> summary").inner_text()
    gear.locator("> summary").click()
    popover = _rect(page, "#composer-options > .popover")
    assert popover["y"] > _rect(page, "#composer-options > summary")["y"]
    assert page.locator("#header-lake-display-profile").is_visible()
    # The atlas switch is the saved state behind What to make, not a second
    # way to say it; the plates are pictures in the main area.
    assert not page.locator("#header-atlas").is_visible()
    assert page.locator(".create-build-main .create-plate img").count() == 4
    # An attached map is named where the seed would be.
    page.evaluate("() => { document.getElementById('create-foundation-map').hidden = false;"
                  " document.getElementById('create-world-seed').hidden = true; }")
    assert page.locator("#create-foundation-map").is_visible()
    assert not page.locator("#create-world-seed").is_visible()
    # A run heads the options pane without moving the world preview.
    before = _rect(page, ".create-choose-map")
    page.evaluate("() => { document.getElementById('create-build-run').hidden = false; }")
    run = _rect(page, "#create-build-run")
    assert run["x"] > before["x"] + before["width"]
    assert _rect(page, ".create-choose-map") == before


def test_import_or_draw_then_its_map_pages_then_build(page):
    """Import/Draw's seven steps. A map arriving opens its coastline; step 1
    shows the doors again with the map kept; confirming the coastline opens
    the next page, every page names the one after it -- the last names the
    Candidates -- and Build opens from any page once the coastline is
    confirmed -- and only then."""
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    _frames(page)
    page.evaluate("""() => {
      const tab = document.getElementById('tab-explorer');
      tab.dataset.createPath = 'import';
      const workshop = document.getElementById('import-workshop');
      workshop.innerHTML = ['review', 'placement', 'guides', 'details'].map(name =>
          `<div class="import-review-layout import-page" data-import-page="${name}">
             <div class="import-visuals"><p>${name} page</p></div></div>`).join('')
        + '<div class="import-generation-actions">'
        + '<button type="button" class="text-btn create-stage-back" data-create-back>back</button>'
        + '<div class="import-generation-buttons">'
        + '<button type="button" data-confirm-import data-import-page="review">Use this coastline</button>'
        + '<button type="button" class="text-btn" data-import-continue hidden disabled>Continue to Build →</button>'
        + '<button type="button" class="btn btn-primary" data-import-next data-create-go="placement" hidden>Next</button>'
        + '</div></div>';
      workshop.classList.remove('hidden');
    }""")
    unconfirmed = "map review placement guides details"
    _publish(page, unconfirmed, path="own", progress="review")
    _frames(page)
    assert _current(page) == ["review"]
    names = [" ".join(name.split()) for name in page.locator(
        '#create-steps [data-steps-for="own"] .create-step-name').all_inner_texts()]
    assert names == ["Import or draw", "Coastline", "On the planet",
                     "Guide layers optional", "Details optional", "Candidates optional", "Build"]
    build = page.locator("#create-step-own-build")
    assert build.get_attribute("aria-disabled") == "true"
    assert build.get_attribute("data-tip") == "Confirm the coastline first"
    # The later pages open as soon as there is a map; Build waits.
    assert page.locator("#create-step-guides").get_attribute("aria-disabled") == "false"
    visible = lambda: page.evaluate("""() => [...document.querySelectorAll(
      '#import-workshop .import-page')].filter(el => el.checkVisibility()).map(el => el.dataset.importPage)""")
    assert visible() == ["review"]
    assert page.locator("[data-confirm-import]").is_visible()
    assert not page.locator("[data-import-next]").is_visible(), "the coastline's answer is confirming it"
    assert not page.locator("#heightfield-drop").is_visible()
    # Back to step 1: the doors, with the review and its answers kept. The
    # choice has no steps yet, so the bar goes and its heading has the focus;
    # the way on is the doors' own Continue.
    page.locator("#create-step-map").click()
    _frames(page)
    assert _current(page) == ["map"]
    assert page.locator("#heightfield-drop").is_visible()
    assert not page.locator("[data-confirm-import]").is_visible()
    assert page.locator("#create-steps").is_hidden()
    assert page.evaluate("document.activeElement.id") == "create-doors-title"
    page.locator("#btn-create-doors-next").click()
    _frames(page)
    assert page.locator("#create-steps").is_visible()
    # Confirming opens the next page, not Build.
    _publish(page, unconfirmed + " choices build", path="own", progress="build")
    page.evaluate("AtlasCreateWorkspaceController.coastlineConfirmed()")
    _frames(page)
    assert _current(page) == ["placement"]
    assert visible() == ["placement"]
    assert not page.locator("[data-confirm-import]").is_visible()
    assert page.locator("#import-workshop [data-create-back]").inner_text() == "← Coastline"
    following = page.locator("[data-import-next]")
    assert following.inner_text() == "Next: Guide layers →"
    page.evaluate("""() => { const next = document.querySelector('[data-import-continue]');
      next.hidden = false; next.disabled = false; }""")
    following.click()
    _frames(page)
    assert _current(page) == ["guides"] and visible() == ["guides"]
    assert following.inner_text() == "Next: Your map's details →"
    following.click()
    _frames(page)
    assert _current(page) == ["details"]
    # The last page's way on is the Candidates; Build stays the quiet way past.
    assert following.inner_text() == "Next: Candidates →"
    assert "btn-primary" not in (page.locator("[data-import-continue]").get_attribute("class") or "")
    following.click()
    _frames(page)
    assert _current(page) == ["choices"]
    assert _shown_stage(page) == ["choices"]
    page.locator("#create-step-details").click()
    _frames(page)
    page.locator("[data-import-continue]").click()
    _frames(page)
    assert _current(page) == ["build"]
    assert _shown_stage(page) == ["build"]
    assert page.locator("#btn-create-back-build").inner_text() == "← Candidates"
    # A confirmed coastline read again (a placement or a guide changed)
    # leaves the author where they are.
    page.locator("#create-step-placement").click()
    _frames(page)
    _publish(page, unconfirmed, path="own", progress="review")
    _publish(page, unconfirmed + " choices build", path="own", progress="build")
    assert _current(page) == ["placement"]
    # The review asks for its own page; a new map asks for the coastline.
    page.evaluate("AtlasCreateWorkspaceController.revealStageOf(document.getElementById('import-workshop'))")
    _frames(page)
    assert _current(page) == ["placement"]
    page.evaluate("""AtlasCreateWorkspaceController.revealStageOf(
      document.getElementById('import-workshop'), { page: 'review' })""")
    _frames(page)
    assert _current(page) == ["review"]
    # Removing the map returns to step 1.
    page.evaluate("document.getElementById('import-workshop').classList.add('hidden')")
    _publish(page, "map", path="own", progress="map")
    _frames(page)
    assert _current(page) == ["map"]
    assert page.locator("#heightfield-drop").is_visible()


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
    assert page.locator("#tab-explorer .create-describe-actions #btn-create-to-candidates").evaluate(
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
    assert not page.locator("#create-candidates-title").is_visible()
    assert page.locator("#create-doors").is_visible()
    assert page.locator("#tab-explorer > .create-workspace").is_visible()
    page.evaluate("delete document.getElementById('tab-explorer').dataset.createPendingPath")


def test_describe_has_no_setup_window_or_duplicate_deep_time_door(page):
    assert page.locator('#creation-checklist').count() == 0
    assert page.locator('#btn-open-checklist').count() == 0
    assert page.locator('#btn-create-deep-time').count() == 0
    assert page.locator('#btn-reset-create-defaults').is_visible()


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
        assert shown == [True, False, False]
        for control in ("btn-reset-create-defaults",
                        "btn-create-to-candidates"):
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

SECTIONS = ("story", "planet", "land", "peoples", "tongues", "tectonics", "limits",
            "advanced")


def _section(page):
    return page.evaluate("""() => [...document.querySelectorAll('#tab-explorer .brief-section')]
      .filter(section => !section.hidden).map(section => section.dataset.briefSection)""")


def test_the_brief_is_eight_sections_one_on_screen(page):
    """Every control of the brief lives in one section, by id; the index
    opens one at a time, by click or by arrow key, and remembers it. The
    eighth is Advanced settings, the whole sheet."""
    tabs = page.locator("#brief-index [role='tab']")
    assert tabs.count() == 8
    assert [t.get_attribute("data-brief-section") for t in tabs.all()] == list(SECTIONS)
    assert _section(page) == ["story"]
    homes = {
        "story": ("brief-thesis", "btn-brief-example", "btn-brief-vocabulary",
                  "brief-vocabulary", "brief-story-frame", "quickstart-card"),
        "planet": ("planet-pills", "create-tuning", "planet-class-card",
                   "celestial-designer", "brief-group-climate", "brief-temperature",
                   "brief-climate-zones"),
        "land": ("preset-pills", "header-preset-select", "brief-group-land",
                 "brief-coasts", "brief-mountains"),
        "peoples": ("nation-brief-panel", "brief-density", "btn-add-realm",
                    "brief-group-peoples", "brief-magic", "domestication-intent"),
        "tongues": ("brief-group-languages", "brief-family-relation",
                    "brief-family-rules", "brief-tongues", "btn-add-tongue"),
        "tectonics": ("director-panel", "director-map", "btn-director-apply",
                      "director-stages"),
        "limits": ("brief-must-have", "brief-prefer", "brief-avoid"),
        "advanced": ("settings-search", "settings-group-nav", "settings-group-select",
                     "settings-body", "btn-settings-undo", "btn-settings-redo",
                     "btn-settings-reset", "settings-recipes", "btn-settings-save-recipe",
                     "btn-settings-import-recipe", "btn-settings-export-recipe",
                     "btn-settings-delete-recipe", "settings-recipe-list",
                     "settings-override-count", "settings-resolved",
                     "settings-link-year", "settings-draft-status"),
    }
    for name, ids in homes.items():
        for control in ids:
            assert page.locator(f"#brief-section-{name} #{control}").count() == 1, (name, control)
    page.locator("#brief-tab-land").click()
    assert _section(page) == ["land"]
    assert page.locator("#brief-tab-land").get_attribute("aria-selected") == "true"
    assert page.locator("#brief-tab-story").get_attribute("aria-selected") == "false"
    assert page.locator("#brief-coasts").is_visible()
    assert not page.locator("#brief-thesis").is_visible()
    page.locator("#brief-tab-land").press("ArrowDown")
    assert _section(page) == ["peoples"]
    assert page.evaluate("document.activeElement.id") == "brief-tab-peoples"
    page.locator("#brief-tab-peoples").press("End")
    assert _section(page) == ["advanced"]
    page.locator("#brief-tab-advanced").press("Home")
    assert _section(page) == ["story"]
    page.locator("#brief-tab-tongues").click()
    assert page.evaluate("window.localStorage.getItem('cartovox.createBriefSection.v1')") == "tongues"
    # Inside a section a group is a headed column, not a fold.
    group = page.locator("#brief-group-languages")
    assert group.evaluate("el => el.open")
    group.locator("> summary").click()
    assert group.evaluate("el => el.open")
    # The summary's pictures open their sections.
    page.locator("#btn-brief-go-planet").click()
    assert _section(page) == ["planet"]


def test_advanced_turns_the_summary_into_what_the_settings_do(browser):
    """Advanced opens in Describe's own frame: the sheet in the main area,
    and "Your world so far" becomes its consequence -- a map with the
    preset's settings or yours, what changed, and what a build costs. The
    sheet never scrolls; the list and the group scroll in their own panes."""
    for width, height in ((1440, 900), (1280, 720)):
        page = _open(browser, width=width, height=height)
        try:
            events = page.evaluate("""() => { window.advancedEvents = [];
              document.getElementById('tab-explorer').addEventListener('cartovox:advanced',
                event => window.advancedEvents.push(event.detail.open)); }""")
            assert page.locator("#advanced-consequence").is_hidden()
            page.locator("#brief-tab-advanced").click()
            assert _section(page) == ["advanced"]
            assert page.locator("#tab-explorer").get_attribute("data-advanced-open") == "true"
            assert page.locator("#advanced-consequence").is_visible()
            for hidden in ("#brief-reading-title", ".brief-reading-pictures"):
                assert page.locator(f"#brief-reading {hidden}").is_hidden(), hidden
            assert page.locator('.create-describe-foot').count() == 0
            assert page.locator('#btn-create-to-candidates').is_visible()
            preview = _rect(page, ".advanced-preview-map")
            assert abs(preview["width"] / preview["height"] - 2) < 0.05, "a reserved 2:1 box"
            side, main = _rect(page, "#brief-reading"), _rect(page, "#brief-section-advanced")
            assert main["x"] + main["width"] <= side["x"], "the sheet beside, not under"
            sheet = _rect(page, "#settings-layout")
            assert sheet["y"] + sheet["height"] <= side["y"] + side["height"] + 1
            assert page.evaluate("""() => {
              const se = document.scrollingElement;
              const stage = document.getElementById('create-stage-describe');
              return se.scrollHeight <= se.clientHeight + 1
                && stage.scrollHeight <= stage.clientHeight + 1; }""")
            # Leaving the section, or the step, gives the summary back.
            page.locator("#brief-tab-story").click()
            assert page.locator("#advanced-consequence").is_hidden()
            assert page.locator("#tab-explorer").get_attribute("data-advanced-open") is None
            assert page.evaluate("window.advancedEvents") == [True, False]
            # Every way in lands here, from any step.
            _publish(page, "describe candidates", progress="choose")
            page.locator("#create-step-candidates").click()
            page.evaluate("window.AtlasCreateWorkspaceController.openAdvanced()")
            assert _shown_stage(page) == ["describe"]
            assert _section(page) == ["advanced"]
            assert page.evaluate("document.activeElement.id") == "brief-tab-advanced"
            assert page.script_errors == []
        finally:
            page.close()


@pytest.mark.parametrize('width,height', [(1440, 1000), (1280, 720)])
def test_advanced_preview_can_expand_editor_without_losing_settings(browser, width, height):
    page = _open(browser, width=width, height=height)
    try:
        page.locator('#brief-tab-advanced').click()
        original = _rect(page, '#brief-section-advanced')
        page.locator('#btn-advanced-preview').click()
        assert page.locator('#brief-reading').is_hidden()
        assert _rect(page, '#brief-section-advanced')['width'] > original['width'] + 200
        assert page.locator('#btn-advanced-preview').get_attribute('aria-expanded') == 'false'
        assert page.locator('#settings-search').is_visible()
        page.locator('#brief-tab-story').click()
        assert page.locator('#brief-reading').is_visible()
        page.locator('#brief-tab-advanced').click()
        assert page.locator('#brief-reading').is_hidden()
        page.locator('#btn-advanced-preview').click()
        assert page.locator('#brief-reading').is_visible()
        assert abs(_rect(page, '#brief-section-advanced')['width'] - original['width']) < 1
    finally:
        page.close()


def test_advanced_on_a_phone_puts_what_it_does_above_the_sheet(browser):
    page = _open(browser, width=390, height=844)
    try:
        page.locator("#brief-tab-advanced").scroll_into_view_if_needed()
        page.locator("#brief-tab-advanced").click()
        assert page.locator("#settings-group-select").is_visible()
        assert page.locator("#settings-group-nav").is_hidden()
        consequence, sheet = _rect(page, "#advanced-consequence"), _rect(page, "#settings-layout")
        assert consequence["y"] + consequence["height"] <= sheet["y"]
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    finally:
        page.close()


def test_revealing_a_brief_control_opens_its_section(page):
    """The guide, the tour and the route's next action reveal controls by
    id; a control in a hidden section brings its section with it."""
    reveal = "id => window.AtlasCreateWorkspaceController.revealStageOf(document.getElementById(id))"
    page.evaluate(reveal, "director-map")
    assert _section(page) == ["tectonics"]
    page.evaluate(reveal, "nation-brief-panel")
    assert _section(page) == ["peoples"]
    _publish(page, "describe candidates", progress="choose")
    page.locator("#create-step-candidates").click()
    page.evaluate(reveal, "brief-must-have")
    assert _shown_stage(page) == ["describe"]
    assert _section(page) == ["limits"]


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
    assert not page.locator("#create-candidates-title").is_visible()
    for card in (".create-door.blank-canvas-entry",
                 ".create-door:not(.blank-canvas-entry):not(.flat-world-entry)"):
        assert page.locator(card).evaluate(
            "el => getComputedStyle(el).cursor") == "pointer", card
    # Clicking a card anywhere but its own controls is the answer.
    page.locator(".create-door.blank-canvas-entry .eyebrow").click()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(resolve))")
    assert page.locator("#tab-explorer").get_attribute("data-create-path") == "draw"
    assert own.get_attribute("aria-pressed") == "true"


def _shapes_menu(page):
    return page.evaluate("""() => [...document.querySelectorAll('#create-shapes-menu [data-create-shape]')]
      .filter(item => item.getClientRects().length > 0)
      .map(item => [item.dataset.createShape, item.querySelector('strong').textContent,
                    item.querySelector('.create-shape-note').textContent])""")


def test_world_shapes_is_one_menu_and_each_shape_opens_its_own_start(page):
    """Disc, ring, doughnut and flat worlds share one segment, so another
    shape is a row in its menu and never a wider header. Each row does what
    its own segment did."""
    page.evaluate("""() => {
      window.opened = [];
      window.AtlasRingworldCreate = { open: () => window.opened.push('ringworld') };
      window.AtlasTorusCreate = { open: () => window.opened.push('torus') };
      document.getElementById('btn-flat-world').addEventListener('click', event => {
        event.stopImmediatePropagation();
        window.opened.push('flat');
      }, true);
      window.AtlasEditorBridge = { answerCreateRoute: path => window.opened.push(`route:${path}`) };
    }""")
    shapes = page.locator('.create-route-segment[data-create-segment="shapes"]')
    menu = page.locator("#create-shapes-menu")
    assert shapes.get_attribute("aria-haspopup") == "menu"
    assert shapes.get_attribute("aria-expanded") == "false"
    assert not menu.is_visible()
    shapes.click()
    assert shapes.get_attribute("aria-expanded") == "true"
    assert menu.is_visible()
    assert _shapes_menu(page) == [
        ["disc", "Disc world", "One flat, round world with an Edge"],
        ["ringworld", "Ringworld", "The inside of a spinning band"],
        ["torus", "Doughnut planet", "A torus that wraps both ways"],
        ["flat", "Flat world", "A whole world on a flat sheet"]]
    # The card opens under its segment and inside the window.
    button, card = _rect(page, '[data-create-segment="shapes"]'), _rect(page, "#create-shapes-menu")
    assert card["y"] >= button["y"] + button["height"]
    assert card["x"] >= 0 and card["x"] + card["width"] <= 1440
    for shape, opened in (("ringworld", "ringworld"), ("torus", "torus"),
                          ("flat", "flat"), ("disc", "route:disc")):
        if not menu.is_visible():
            shapes.click()
        page.locator(f'#create-shapes-menu [data-create-shape="{shape}"]').click()
        assert not menu.is_visible(), shape
        assert page.evaluate("window.opened.at(-1)") == opened, shape
    # A press outside puts it away.
    shapes.click()
    page.mouse.click(700, 600)
    assert not menu.is_visible()
    assert shapes.get_attribute("aria-expanded") == "false"


def test_world_shapes_menu_by_keyboard_and_depth(page):
    shapes = page.locator('.create-route-segment[data-create-segment="shapes"]')
    shapes.focus()
    page.keyboard.press("ArrowDown")
    focused = "document.activeElement.dataset.createShape || ''"
    assert page.evaluate(focused) == "disc"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(focused) == "ringworld"
    page.keyboard.press("End")
    assert page.evaluate(focused) == "flat"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(focused) == "disc", "the arrows wrap round"
    page.keyboard.press("Escape")
    assert not page.locator("#create-shapes-menu").is_visible()
    assert page.evaluate("document.activeElement.dataset.createSegment") == "shapes"
    # Space and Enter open it from the segment too.
    page.keyboard.press("Space")
    assert page.evaluate(focused) == "disc"
    page.keyboard.press("Escape")
    # The flat world is experimental: at Essentials its row is held back,
    # as its card is, and the arrows skip it.
    page.evaluate("document.getElementById('app').dataset.surface = 'essentials'")
    page.keyboard.press("ArrowUp")
    assert page.evaluate(focused) == "torus"
    assert [row[0] for row in _shapes_menu(page)] == ["disc", "ringworld", "torus"]
    page.keyboard.press("Escape")


def test_world_shapes_names_the_shape_on_screen(page):
    """A disc route lights World shapes and names the disc there; the menu
    marks it. The header still fits one line at the laptop size."""
    page.set_viewport_size({"width": 1280, "height": 720})
    page.evaluate("""() => {
      const tab = document.getElementById('tab-explorer');
      tab.dataset.createPath = 'disc';
      tab.dataset.createRouteState = 'resolved';
    }""")
    shapes = page.locator('.create-route-segment[data-create-segment="shapes"]')
    page.wait_for_function("""() => document.querySelector('[data-create-segment="shapes"]')
      .getAttribute('aria-pressed') === 'true'""")
    assert shapes.inner_text() == "Disc world"
    assert "is-active" in shapes.get_attribute("class")
    assert _rect(page, "#create-strip")["height"] <= 60
    shapes.click()
    assert page.locator('#create-shapes-menu [data-create-shape="disc"]').get_attribute("aria-current") == "true"
    assert page.locator('#create-shapes-menu [aria-current]').count() == 1
    page.keyboard.press("Escape")
    page.evaluate("document.getElementById('tab-explorer').dataset.createPath = 'generate'")
    page.wait_for_function("""() => document.querySelector('[data-create-segment="shapes"]')
      .getAttribute('aria-pressed') === 'false'""")
    assert shapes.inner_text() == "World shapes"


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 720), (1100, 800), (2560, 1440)])
def test_the_header_keeps_one_line_at_desktop_sizes(browser, width, height):
    page = _open(browser, width=width, height=height)
    try:
        row = _rect(page, "#create-strip")
        assert row["height"] <= 60, (width, row)
        for control in ("create-route-title", "create-route-change"):
            box = _rect(page, f"#{control}")
            assert box["width"] > 0 and box["y"] + box["height"] <= row["y"] + row["height"] + 1, control
        assert page.script_errors == []
    finally:
        page.close()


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
    # The holder they stand in until the shell composes the path is gone.
    assert page.locator("#create-doors-source").count() == 0
    assert page.locator("#create-doors #heightfield-drop").count() == 1
    assert page.locator("#heightfield-drop").is_visible()
    assert page.locator("#btn-draw-world").is_visible()
    assert not page.locator("#create-candidates-title").is_visible()
    # The doors are the choice between Import and Draw: no flow is open
    # yet, so no step bar either.
    assert page.locator("#create-steps").is_hidden()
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
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    for script in ('create-routing.js', 'creation-checklist.js', 'candidate-results.js',
                   'import-workshop.js', 'brief-review-tools.js', 'world-brief.js', 'dashboard-shell.js', 'app.js'):
        assert index.index(f'src="{script}"') < index.index('src="create-workspace.js"'), script
    assert index.index('href="/world-workspace.css"') < index.index('href="/create-workspace.css"')
    result = run_app_section('create-routing', """
      const calls=[];services.createRoute={path:null,purpose:null,stage:'closed'};
      services.createRoutingDomain={ensure:async()=>{},applyCreateRoute:()=>{calls.push({...services.createRoute});return 'applied';}};
      // Answering loads the routing module first (d303bee87), so it is awaited.
      const empty=await section.answerCreateRoute(null,'story');
      const answer=await section.answerCreateRoute('draw','campaign');
      return {calls,empty,answer};
    """)
    assert result == {'calls': [{'path': 'draw', 'purpose': 'campaign', 'stage': 'path'}],
                      'empty': None, 'answer': 'applied'}
    shell = (WEB / 'create-workspace.js').read_text(encoding='utf-8')
    assert 'win.AtlasEditorBridge?.answerCreateRoute' in shell


def test_each_section_says_in_a_word_what_it_holds(page):
    """The index reads the brief back, so a section never has to be opened
    to know whether anything in it is set."""
    def state(name):
        return page.locator(f'#brief-index [data-brief-state="{name}"]').inner_text()
    page.wait_for_function("""() => document.querySelector(
      '#brief-index [data-brief-state="story"]').textContent === 'empty'""")
    assert state("limits") == "none"
    assert state("land") == "default"
    page.locator("#brief-thesis").fill("A warm inner sea binds rival shores.")
    page.locator("#brief-tab-limits").click()
    page.locator("#brief-must-have").fill("a long inland sea, two capes")
    page.locator("#brief-tab-land").click()
    page.locator("#brief-coasts").select_option("fjorded")
    page.wait_for_function("""() => document.querySelector(
      '#brief-index [data-brief-state="land"]').textContent === '1 set'""")
    assert state("limits") == "2 search rules"
    assert state("story") == "7 words"
    assert "2 search rules you set" in page.locator("#brief-reading-counts").inner_text()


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


# --------------------------------------------------------------------------
# Step 2 · Candidates and step 3 · Choose, with the real cards
# --------------------------------------------------------------------------

PIXEL = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
         "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def _cards(page, count=12, selected=None, compare=()):
    """Render `count` candidates with candidate-results.js and wire
    candidate-choice.js and candidate-view.js to them, the way app.js does.
    The quick preview answers from `window.previewDelay` ms later (and not
    before `window.previewHold` settles, when a test sets one), every request
    it got is kept in `window.previewCalls`, and `window.previewPending`
    counts the ones not yet answered."""
    _publish(page, "describe candidates", progress="choose")
    page.locator("#create-step-candidates").click()
    page.add_script_tag(path=str(WEB / "candidate-seeds.js"))
    page.add_script_tag(path=str(WEB / "candidate-variations.js"))
    page.add_script_tag(path=str(WEB / "candidate-results.js"))
    page.add_script_tag(path=str(WEB / "candidate-choice.js"))
    page.add_script_tag(path=str(WEB / "candidate-view.js"))
    page.evaluate("""([count, selected, compare, pixel, variationCatalog]) => {
      const worlds = Array.from({ length: count }, (_, i) => ({
        seed: 1000 + i, preset: 'balanced', thumbnail: pixel,
        stats: { continent_count: 3, land_fraction_pct: 31 },
        metrics: { island_count: 12 + i, largest_land_share: .3 + (i % 5) * .05,
          major_continent_count: 3 + (i % 3), coast_complexity: 40 },
        contract: { score: 100, passed: true,
          checks: [{ scored: true, passed: true, label: 'Major continent variety' }] },
        story_affordances: ['An enclosed sea binds rival shores'],
        quality_score: 100 - i,
        label: `World ${String.fromCharCode(65 + i)}` }));
      const state = { candidateWorlds: worlds, candidateVariations: [],
        candidateCuration: {}, compareSeeds: new Set(compare),
        candidateFilter: 'all', candidateSort: 'score',
        candidateSelected: selected, searchResult: { budget: 36, pass_count: 30, results: worlds } };
      document.getElementById('tab-explorer').dataset.createResults = 'true';
      const elements = { seedGrid: document.getElementById('seed-grid'),
        compareCount: document.getElementById('compare-count'),
        headerSeedInput: document.getElementById('header-seed-input') };
      const results = AtlasCandidateResults.create({ document, state, elements,
        escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;')
          .replaceAll('"', '&quot;'),
        value: (number, suffix = '') => `${number ?? '—'}${suffix}`,
        rounded: number => String(number), displayUnit: () => '1.5 M km²',
        // The variation panel's list, as the studio serves it.
        fetch: async url => ({ ok: url === '/api/variation-controls',
          json: async () => variationCatalog }),
        openVariationControls: () => window.choice.openVariations(),
        onChange: () => window.choice?.sync() });
      results.init();
      window.previewCalls = [];
      window.previewDelay = 0;
      window.previewPending = 0;
      window.view = AtlasCandidateView.create({ document, window, state, elements, results,
        Image: window.Image,
        escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;')
          .replaceAll('"', '&quot;'),
        select: seed => window.choice.select(seed),
        briefSignature: () => window.briefNow || '',
        seedValue: () => Number(elements.headerSeedInput.value),
        onSharp: () => window.choice.renderChoose(),
        onChooseShown: () => window.choice.sync(),
        fetch: async (url, options) => {
          const body = JSON.parse(options.body);
          window.previewCalls.push({ url, seed: body.seed, width: body.width });
          window.previewPending += 1;
          try {
            await new Promise(resolve => setTimeout(resolve, window.previewDelay));
            await window.previewHold;
          } finally {
            window.previewPending -= 1;
          }
          return { ok: true, json: async () => ({ seed: body.seed, thumbnail: pixel,
            stats: { continent_count: 4, land_fraction_pct: 30 },
            metrics: { island_count: 9, largest_land_share: .5, major_continent_count: 4 },
            contract: { checks: [{ scored: true, passed: true, label: 'Major continent variety' }] },
            story_affordances: ['Four rival shores'], ...(window.previewReply?.(body) || {}) }) };
        } });
      window.view.init();
      window.choice = AtlasCandidateChoice.create({ document, window, state, elements,
        results, view: window.view, chosenSeed: () => state.candidateSelected ?? null,
        briefSignature: () => window.briefNow || '',
        seedValue: () => Number(elements.headerSeedInput.value),
        // The disabled control keeps its reason where a test can read it.
        interactionState: { setDisabled(control, disabled, reason) {
          control.disabled = Boolean(disabled);
          if (disabled) control.dataset.reason = reason; else delete control.dataset.reason;
        } },
        searchSummary: result => `${result.pass_count} of ${result.budget} passed`,
        setStepStatus: (step, text) => AtlasCreateWorkspaceController.setStepStatus(step, text) });
      window.choice.init();
      results.render();
      window.candidateState = state;
      window.results = results;
    }""", [count, selected, list(compare), PIXEL, variation_catalog()])
    _frames(page)


def _rows(page, selector="#seed-grid .candidate-card"):
    """How many cards stand in each row, top to bottom."""
    return page.evaluate("""selector => {
      const rows = new Map();
      for (const card of document.querySelectorAll(selector)) {
        const top = Math.round(card.getBoundingClientRect().top);
        rows.set(top, (rows.get(top) || 0) + 1);
      }
      return [...rows.values()];
    }""", selector)


@pytest.mark.parametrize("width,height,across", [
    (1920, 1080, 4), (1440, 900, 3), (1280, 720, 3),
    (1000, 800, 3), (820, 1000, 3), (390, 844, 2)])
def test_twelve_and_twenty_four_fill_every_row(browser, width, height, across):
    page = _open(browser, width=width, height=height)
    try:
        _cards(page, 12)
        assert _rows(page) == [across] * (12 // across)
        page.evaluate("() => { const s = window.candidateState;"
                      " s.candidateVariations = Array.from({ length: 24 }, (_, i) =>"
                      " ({ ...s.candidateWorlds[i % 12], seed: 5000 + i, label: `World A·${i + 1}` }));"
                      " s.candidateVariationParent = 1000; s.candidateView = 'variations'; }")
        page.evaluate("() => AtlasCandidateResults")  # loaded
        page.evaluate("() => window.choice.sync()")
        page.evaluate("() => document.getElementById('seed-grid').innerHTML = ''")
        page.evaluate("""() => { const s = window.candidateState;
          const results = AtlasCandidateResults.create({ document, state: s,
            elements: { seedGrid: document.getElementById('seed-grid') },
            escapeHtml: String, value: (n, x = '') => `${n}${x}`, rounded: String,
            displayUnit: String });
          results.init(); results.render(); }""")
        assert _rows(page) == [across] * (24 // across)
        assert page.script_errors == []
    finally:
        page.close()


def _scrolls(page):
    """Whether the sheet or the stage scrolls, and which panes do."""
    return page.evaluate("""() => {
      const stage = [...document.querySelectorAll('#create-foundry .create-stage')]
        .find(item => !item.hidden);
      const panes = [...stage.querySelectorAll('*')].filter(el => {
        const style = getComputedStyle(el);
        return /(auto|scroll)/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 1;
      }).map(el => el.id || el.className);
      const sheet = document.scrollingElement;
      return { sheet: sheet.scrollHeight > sheet.clientHeight + 1,
        stage: stage.scrollHeight > stage.clientHeight + 1, panes };
    }""")


def test_the_step_is_one_frame_head_main_side_and_bar(browser):
    """Step 2 on the shared frame (Delta V5, the whole-screen round): the
    head holds the search and how the grid is shown, the main area the
    twelve in four rows, scrolling within the main area when needed, the
    side panel the spread, the chosen world and the ways to more worlds,
    and the bar the way on. Type and space, no frames."""
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        head = page.locator(".candidate-stage > .create-stage-head")
        for control in ("candidate-search-summary", "candidate-filter", "candidate-sort",
                        "candidate-taste-influence", "candidate-search-depth",
                        "btn-roll-batch", "candidate-search-history"):
            assert head.locator(f"#{control}").count() == 1, control
        rail = page.locator(".candidate-rail")
        for control in ("candidate-spread", "candidate-detail", "btn-roll-similar",
                        "btn-open-compare", "compare-count", "btn-clear-curation",
                        "candidate-taste-summary"):
            assert rail.locator(f"#{control}").count() == 1, control
        assert page.locator("#candidate-search-summary").inner_text() == "30 of 36 passed"
        main, side = _rect(page, ".candidate-main"), _rect(page, ".candidate-rail")
        assert side["x"] >= main["x"] + main["width"], "beside"
        # One gutter between them, the frame's.
        assert abs(side["x"] - (main["x"] + main["width"]) - 24) <= 1
        # Full-size previews keep their 2:1 shape; the fourth row scrolls
        # into view without moving the frame's head or action bar.
        media = _rect(page, "#seed-grid .candidate-card:first-child .card-media")
        assert abs(media["width"] / media["height"] - 2) < .02
        last_card = page.locator("#seed-grid .candidate-card:last-child")
        last_card.scroll_into_view_if_needed()
        last = last_card.bounding_box()
        assert last["y"] + last["height"] <= main["y"] + main["height"] + 1
        assert page.locator('#seed-grid .candidate-name').evaluate_all(
            'items => items.every(el => el.clientWidth >= 60 && el.clientHeight > 0)')
        scrolling = _scrolls(page)
        assert not scrolling["sheet"] and not scrolling["stage"]
        assert all("candidate-main" in pane for pane in scrolling["panes"])
        style = rail.evaluate(
            "el => { const s = getComputedStyle(el); return [s.borderTopWidth, s.backgroundColor]; }")
        assert style[0] == "0px" and style[1] in ("rgba(0, 0, 0, 0)", "transparent")
        # The bar: Back, the line saying what the way on waits for, the way on.
        assert page.locator('.create-actionbar-status[data-create-status="candidates"]').inner_text() == (
            "Choose a world to continue")
        page.locator("#seed-grid .candidate-pick").first.click()
        assert page.locator('.create-actionbar-status[data-create-status="candidates"]').inner_text() == ""
        page.set_viewport_size({"width": 820, "height": 1000})
        _frames(page)
        grid, side = _rect(page, "#seed-grid"), _rect(page, ".candidate-rail")
        assert side["y"] >= grid["y"] + grid["height"], "under the grid"
        foot = _rect(page, "#btn-create-to-choose")
        assert foot["y"] + foot["height"] <= 1000
    finally:
        page.close()


def test_the_spread_places_the_set_by_what_differs_and_a_dot_chooses(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        spread = page.locator("#candidate-spread")
        assert spread.is_visible()
        dots = page.locator("#candidate-spread-plot .candidate-spread-dot")
        assert dots.count() == 12
        # Islands (12 to 23) and continents (3 to 5) spread widest around
        # their middles; the largest landmass (30 to 50%) less, land not at all.
        assert {spread.get_attribute("data-x"), spread.get_attribute("data-y")} == {
            "islands", "continents"}
        axes = page.locator(".candidate-spread-axes").inner_text()
        assert "Islands 12–23" in axes and "Continents 3–5" in axes
        # Every dot inside the plot.
        plot = _rect(page, "#candidate-spread-plot")
        for box in dots.evaluate_all(
                "els => els.map(el => { const r = el.getBoundingClientRect();"
                " return [r.x + r.width / 2, r.y + r.height / 2]; })"):
            assert plot["x"] <= box[0] <= plot["x"] + plot["width"]
            assert plot["y"] <= box[1] <= plot["y"] + plot["height"]
        dot = page.locator('#candidate-spread-plot .candidate-spread-dot[data-seed="1004"]')
        assert "World E" in dot.get_attribute("aria-label")
        dot.click()
        assert page.locator('#seed-grid .candidate-pick[data-seed="1004"]').get_attribute(
            "aria-checked") == "true"
        assert page.locator("#btn-create-to-choose").inner_text() == "Continue with World E →"
        chosen = page.locator('#candidate-spread-plot .candidate-spread-dot[aria-checked="true"]')
        assert chosen.get_attribute("data-seed") == "1004"
        # Hovering a card lights its dot.
        page.locator('#seed-grid .candidate-card[data-seed="1007"]').hover()
        assert "is-spotlit" in (page.locator(
            '#candidate-spread-plot .candidate-spread-dot[data-seed="1007"]').get_attribute(
            "class") or "")
        # Fewer than three worlds, or none that differ, is no spread at all.
        page.evaluate("() => { window.candidateState.candidateFilter = 'favorites';"
                      " window.candidateState.candidateCuration = { '1001': { favorite: true } };"
                      " window.results.render(); }")
        assert not spread.is_visible()
        assert page.script_errors == []
    finally:
        page.close()


def test_worlds_a_whisker_apart_on_the_spread_can_each_be_clicked(browser):
    """Two worlds nearly alike landed on one another when they fell either
    side of a grid cell's edge (the V11 gate's World A under World E): the
    dot drawn first could not be clicked. Every dot's centre is its own."""
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        page.evaluate("""() => {
          const worlds = window.candidateState.candidateWorlds;
          // Islands run 12 to 120; the first and fourth (both three
          // continents) have 59 and 60, either side of an old cell edge.
          worlds[11].metrics.island_count = 120;
          worlds[0].metrics.island_count = 59;
          worlds[3].metrics.island_count = 60;
          window.results.render();
        }""")
        dots = page.locator("#candidate-spread-plot .candidate-spread-dot")
        assert dots.count() == 12
        assert page.evaluate("""() => [...document.querySelectorAll(
            '#candidate-spread-plot .candidate-spread-dot')].every(dot => {
          const box = dot.getBoundingClientRect();
          const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
          return hit === dot;
        })""")
        dots.first.click()
        assert dots.first.get_attribute("aria-checked") == "true"
        assert page.script_errors == []
    finally:
        page.close()


def test_the_side_panel_is_the_chosen_world_or_what_the_set_spans(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        detail = page.locator("#candidate-detail")
        assert detail.get_attribute("data-detail") == "set"
        assert page.locator("#candidate-detail-name").inner_text() == "Across the 12"
        figures = dict(zip(page.locator("#candidate-detail-figures dt").all_inner_texts(),
                           page.locator("#candidate-detail-figures dd").all_inner_texts()))
        assert figures["Islands"] == "12–23" and figures["Land"] == "31%"
        assert not page.locator("#candidate-detail-image").is_visible()
        before = _rect(page, "#seed-grid .candidate-card:nth-child(3)")
        page.locator("#seed-grid .candidate-pick").nth(2).click()
        assert detail.get_attribute("data-detail") == "chosen"
        assert page.locator("#candidate-detail-name").inner_text() == "World C"
        assert page.locator("#candidate-detail-image").is_visible()
        # The chosen card's meter, its checks listed whole below it.
        assert page.locator("#candidate-detail-fit").inner_text() == "Matches your brief"
        assert page.locator("#candidate-detail-figures dt").count() == 6
        assert page.locator("#candidate-detail-checks li").count() == 1
        assert page.locator("#candidate-detail-stories li").count() == 1
        # The grid does not move when the side panel fills.
        assert _rect(page, "#seed-grid .candidate-card:nth-child(3)") == before
        # A note is a mark on the card and whole in the side panel.
        page.evaluate("() => { window.candidateState.candidateCuration = { '1002': { note: 'Harbour city here' } };"
                      " window.results.render(); }")
        card = page.locator('#seed-grid .candidate-card[data-seed="1002"]')
        assert card.locator(".candidate-note").text_content() == "Note"
        assert card.locator(".candidate-note").get_attribute("data-tip") == "Harbour city here"
        assert page.locator("#candidate-detail-note").inner_text() == "Harbour city here"
        heights = page.evaluate("""() => [...document.querySelectorAll('#seed-grid .candidate-card')]
          .slice(0, 4).map(card => Math.round(card.getBoundingClientRect().height))""")
        assert len(set(heights)) == 1, "a note does not make its card taller than its row"
        assert page.script_errors == []
    finally:
        page.close()


def test_a_redraw_keeps_every_card_it_does_not_change(browser):
    """A search in progress redraws the grid every half second. A card that
    reads the same is the same element afterwards, so a press on it is not
    lost to the redraw and a More menu opened on it stays open; a card whose
    words changed is the only one rebuilt."""
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        page.evaluate("""() => {
          window.before = [...document.querySelectorAll('#seed-grid .candidate-card')];
          document.querySelector('#seed-grid .candidate-card[data-seed="1003"] .candidate-more').open = true;
          window.results.render(); }""")
        kept = page.evaluate("""() => window.before.map(card => card.isConnected
          && card === document.querySelector(`#seed-grid .candidate-card[data-seed="${card.dataset.seed}"]`))""")
        assert all(kept) and len(kept) == 12, kept
        assert page.evaluate("""() => document.querySelector(
          '#seed-grid .candidate-card[data-seed="1003"] .candidate-more').open""")
        page.evaluate("""() => { const s = window.candidateState;
          s.candidateWorlds = s.candidateWorlds.map(world => world.seed === 1005
            ? { ...world, label: 'World Q' } : world);
          window.results.render(); }""")
        rebuilt = page.evaluate("""() => window.before.filter(card => !card.isConnected)
          .map(card => card.dataset.seed)""")
        assert rebuilt == ["1005"], rebuilt
        assert "World Q" in page.locator('#seed-grid .candidate-card[data-seed="1005"]').inner_text()
        # Choosing a card edits it in place; the next redraw keeps it chosen.
        page.locator('#seed-grid .candidate-card[data-seed="1002"] .candidate-pick').click()
        page.evaluate("() => window.results.render()")
        assert page.locator('#seed-grid .candidate-card[data-seed="1002"] .candidate-pick').get_attribute(
            "aria-checked") == "true"
        assert page.script_errors == []
    finally:
        page.close()


def test_a_card_under_the_pointer_shows_a_larger_look_beside_it(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        card = page.locator('#seed-grid .candidate-card[data-seed="1001"]')
        card.hover()
        peek = page.locator("#candidate-peek")
        peek.wait_for(state="visible")
        box, look = _rect(page, '#seed-grid .candidate-card[data-seed="1001"]'), _rect(
            page, "#candidate-peek")
        assert look["width"] >= box["width"] * 1.5, "larger than the card"
        overlap = not (look["x"] >= box["x"] + box["width"] or look["x"] + look["width"] <= box["x"]
                       or look["y"] >= box["y"] + box["height"]
                       or look["y"] + look["height"] <= box["y"])
        assert not overlap, "beside the card, never over it"
        main = _rect(page, ".candidate-main")
        assert look["x"] + look["width"] <= main["x"] + main["width"] + 1
        assert "World B" in peek.inner_text()
        assert peek.evaluate("el => getComputedStyle(el).pointerEvents") == "none"
        # The last column opens to the left.
        page.locator('#seed-grid .candidate-card[data-seed="1002"]').hover()
        right = _rect(page, '#seed-grid .candidate-card[data-seed="1002"]')
        look = _rect(page, "#candidate-peek")
        assert look["x"] + look["width"] <= right["x"]
        page.mouse.move(5, 5)
        peek.wait_for(state="hidden")
        assert page.script_errors == []
    finally:
        page.close()


def test_a_card_is_one_radio_of_the_choice_and_the_way_on_names_it(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page)
        onward = page.locator("#btn-create-to-choose")
        assert onward.inner_text() == "Continue →"
        assert onward.is_disabled()
        assert page.locator("#seed-grid").get_attribute("role") == "radiogroup"
        picks = page.locator("#seed-grid .candidate-pick")
        assert picks.count() == 12
        # One tab stop in the group until a card is chosen.
        assert page.evaluate("""() => [...document.querySelectorAll('#seed-grid .candidate-pick')]
          .filter(pick => pick.tabIndex === 0).length""") == 1
        # Map, a short name, three numbers and a geographic signature; no seed, and
        # nothing that builds.
        card = page.locator("#seed-grid .candidate-card").nth(2)
        assert card.locator(".candidate-name").inner_text() == "World C"
        assert card.locator(".candidate-numbers > span").count() == 3
        assert card.locator(".candidate-signature").is_visible()
        assert card.locator(".candidate-fit").count() == 0
        assert "1002" not in card.inner_text()
        assert page.locator("#seed-grid .candidate-generate").count() == 0
        for kept in (".compare-choice", ".card-fav", ".candidate-more"):
            assert card.locator(kept).count() == 1, kept
        picks.nth(2).click()
        assert picks.nth(2).get_attribute("aria-checked") == "true"
        assert onward.inner_text() == "Continue with World C →"
        assert not onward.is_disabled()
        assert page.locator("#header-seed-input").input_value() == "1002"
        outline = card.evaluate("el => getComputedStyle(el).outlineStyle")
        assert outline == "solid", "the chosen card wears the outline"
        # Arrows move the choice along the grid as it is laid out.
        picks.nth(2).focus()
        page.keyboard.press("ArrowRight")
        assert picks.nth(3).get_attribute("aria-checked") == "true"
        assert page.evaluate("document.activeElement.dataset.seed") == "1003"
        page.keyboard.press("ArrowDown")
        assert picks.nth(6).get_attribute("aria-checked") == "true"
        assert picks.nth(3).get_attribute("aria-checked") == "false"
        # The second search names no card: its worlds are not variations.
        assert page.locator("#candidate-variations-label").inner_text() == (
            "Find 24 variations")
        # Nothing moved: choosing marks the card, it does not redraw the grid.
        before = _rect(page, "#seed-grid .candidate-card:nth-child(7)")
        picks.nth(6).click()
        assert _rect(page, "#seed-grid .candidate-card:nth-child(7)") == before
        assert page.script_errors == []
    finally:
        page.close()


def test_compare_opens_over_the_grid_and_returns_to_it(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page, selected=1001, compare=(1000, 1001, 1004))
        assert page.locator("#btn-open-compare").inner_text().replace("\n", " ").startswith("Compare")
        assert page.locator("#compare-count").inner_text() == "3"
        page.locator("#btn-open-compare").click()
        _frames(page)
        assert not page.locator("#seed-grid").is_visible()
        assert page.locator("#candidate-compare").is_visible()
        assert page.locator("#create-candidates-title").inner_text() == "Compare 3"
        table = page.locator("#compare-grid .compare-table")
        assert table.locator("thead th[scope=col]").count() == 3
        rows = table.locator("tbody th[scope=row]").all_inner_texts()
        assert rows[:7] == ["Fit", "Major continents", "Largest landmass", "Land",
                            "Islands", "Inner seas", "Coast complexity"]
        # Agreeing rows step back; differing rows stand.
        assert "is-same" in (table.locator("tbody tr").nth(3).get_attribute("class") or "")
        assert "is-same" not in (table.locator("tbody tr").nth(1).get_attribute("class") or "")
        # The chosen world is marked in its column too, and a column header
        # chooses.
        assert table.locator(".compare-pick.is-selected").count() == 1
        table.locator(".compare-pick").nth(2).click()
        assert page.locator("#btn-create-to-choose").inner_text() == "Continue with World E →"
        back = page.locator("#btn-candidates-back")
        assert back.inner_text() == "← Back to the grid"
        back.click()
        _frames(page)
        assert page.locator("#seed-grid").is_visible()
        assert not page.locator("#candidate-compare").is_visible()
        assert page.locator("#create-candidates-title").inner_text() == "12 matches"
        assert page.script_errors == []
    finally:
        page.close()


def test_choose_shows_the_chosen_world_and_its_seed_first_here(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page, selected=1002)
        page.evaluate("() => window.choice.renderChoose()")
        _publish(page, "describe candidates build", progress="build")
        page.locator("#create-step-build").click()
        assert page.locator("#create-choose-title").inner_text() == "World C"
        assert page.locator("#create-chosen-seed").inner_text() == "1002"
        assert page.locator("#btn-copy-chosen-seed").is_visible()
        assert not page.locator("#header-seed-input").is_visible()
        assert page.locator("#create-choose-checks li").count() == 1
        assert page.locator("#create-choose-figures dt").count() == 6
        assert page.locator("#btn-choose-preview").is_visible()
        assert page.locator("#btn-choose-preview").get_attribute("data-seed") == "1002"
        assert not page.locator("#btn-quick-preview").is_visible()
        family = page.locator("#create-chosen-seed").evaluate(
            "el => getComputedStyle(el).fontFamily")
        assert "Mono" in family
        assert page.script_errors == []
    finally:
        page.close()


def test_the_24_more_fill_the_same_grid_with_a_way_back_to_the_twelve(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page, selected=1001)
        assert page.locator("#candidate-variations-label").inner_text() == (
            "Find 24 variations")
        # Named on from the twelve, as candidate-results.js names them: a
        # second search's worlds, not World B's variations.
        page.evaluate("""() => { const s = window.candidateState;
          s.candidateVariations = Array.from({ length: 24 }, (_, i) =>
            ({ ...s.candidateWorlds[i % 12], seed: 5000 + i,
               label: i < 14 ? `World ${String.fromCharCode(77 + i)}` : `World ${13 + i}` }));
          s.candidateVariationParent = 1001; s.candidateView = 'variations';
          window.results.render(); }""")
        _frames(page)
        assert page.locator("#seed-grid .candidate-card").count() == 24
        assert page.locator("#create-candidates-title").inner_text() == "24 variations"
        back = page.locator("#btn-candidates-back")
        assert back.inner_text() == "← Back to the 12"
        # The chosen world is still the one on the way on, though it is not
        # one of the 24.
        assert page.locator("#btn-create-to-choose").inner_text() == "Continue with World B →"
        page.locator("#seed-grid .candidate-pick", has_text="World Q").click()
        assert page.locator("#btn-create-to-choose").inner_text() == "Continue with World Q →"
        back.click()
        _frames(page)
        assert page.locator("#seed-grid .candidate-card").count() == 12
        assert page.locator("#create-candidates-title").inner_text() == "12 matches"
        assert not back.is_visible()
        # The one chosen from the 24 stays chosen behind the twelve.
        assert page.locator("#btn-create-to-choose").inner_text() == "Continue with World Q →"
        assert page.script_errors == []
    finally:
        page.close()


def test_a_stale_shortlist_says_why_it_cannot_go_on(browser):
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page, selected=1003)
        onward = page.locator("#btn-create-to-choose")
        assert not onward.is_disabled()
        page.evaluate("() => { window.candidateState.createCandidateBrief = 'the brief searched';"
                      " window.briefNow = 'a different brief'; window.choice.sync(); }")
        assert onward.is_disabled()
        assert onward.get_attribute("data-reason") == (
            "The brief or its settings changed since this search")
        page.evaluate("() => { window.candidateState.candidateSelected = null;"
                      " window.briefNow = 'the brief searched'; window.choice.sync(); }")
        assert onward.get_attribute("data-reason") == "Pick a candidate first"
        assert page.locator("#btn-roll-similar").get_attribute("data-reason") == (
            "Pick a candidate first")
        assert page.locator("#btn-open-compare").get_attribute("data-reason") == (
            "Pick two to six with Compare")
    finally:
        page.close()


def test_a_typed_seed_gets_the_same_view_once_previewed(browser):
    """"I have a seed": Choose shows the seed field where a chosen world
    shows its seed, previews the seed by itself, and shows the same map,
    numbers and fit a candidate gets -- or the World map's own preview of
    that seed when there is one."""
    page = _open(browser, width=1440, height=900)
    try:
        page.locator('#header-tier-quick').evaluate('(radio) => { radio.checked = true; }')
        _cards(page)
        page.evaluate("() => { window.previewDelay = 400; }")
        _publish(page, "describe candidates build", path="seed", progress="build")
        page.locator("#create-step-build").click()
        page.evaluate("() => window.choice.renderChoose()")
        assert page.locator("#header-seed-input").input_value() == "60613"
        assert page.locator("#create-choose-title").inner_text() == "Your seed"
        assert page.locator("#header-seed-input").is_visible()
        assert not page.locator("#create-chosen-seed-row").is_visible()
        assert page.locator("#btn-quick-preview").is_visible()
        assert not page.locator("#btn-choose-preview").is_visible()
        # No neighbours: a typed seed has no set.
        assert not page.locator("#create-choose-neighbours").is_visible()
        page.wait_for_function(
            "document.getElementById('create-choose').dataset.preview === 'sharp'")
        calls = page.evaluate("window.previewCalls")
        assert calls[0]["seed"] == 60613 and calls[0]["width"] == 480
        assert page.locator("#create-choose-sharp").is_visible()
        assert not page.locator("#create-choose-empty").is_visible()
        page.wait_for_function("window.view.sharpFor(60613) !== null")
        assert page.locator("#create-choose-figures dt").count() == 6
        assert page.locator("#create-choose-stories li").inner_text() == "Four rival shores"
        # An older World preview must not override the current detailed
        # preview's figures and checks merely because its seed matches.
        page.evaluate("""pixel => { window.candidateState.lastPreview = { seed: 60613,
          data: { thumbnail: pixel, stats: { continent_count: 4, land_fraction_pct: 30 },
            metrics: { island_count: 9, largest_land_share: .5, major_continent_count: 4 },
            contract: { checks: [{ scored: true, passed: false, label: 'Three continents',
              actual: '4 major continents', target: 'exactly 3' }] },
            story_affordances: ['Four rival shores'] } };
          window.choice.renderChoose(); }""", PIXEL)
        assert page.locator("#create-choose-checks li.miss").count() == 0
        # A different seed in the field is not the one previewed: its own
        # preview follows once the typing pauses.
        before = len(page.evaluate("window.previewCalls"))
        page.locator("#header-seed-input").fill("60614")
        page.evaluate("() => window.choice.renderChoose()")
        assert not page.locator("#create-choose-sharp").is_visible()
        assert page.locator("#create-choose-checks li").count() == 0
        page.wait_for_function(
            "document.getElementById('create-choose').dataset.preview === 'sharp'")
        calls = page.evaluate("window.previewCalls")[before:]
        assert [call["seed"] for call in calls][:1] == [60614]
        assert page.script_errors == []
    finally:
        page.close()


def test_choose_draws_the_world_sharp_in_the_soft_ones_place(browser):
    """Entering Choose asks for the quick preview by itself: the card's soft
    image stands in, the sharp map lands in the same box (nothing moves), a
    second, larger pass follows where the box is wide enough, and the globe
    and the neighbours come with it."""
    page = _open(browser, width=1440, height=900)
    try:
        page.locator('#header-tier-quick').evaluate('(radio) => { radio.checked = true; }')
        _cards(page, selected=1002)
        page.evaluate("() => { window.previewDelay = 300; }")
        _publish(page, "describe candidates build", progress="build")
        page.locator("#create-step-build").click()
        _frames(page, 2)
        host = page.locator("#create-choose")
        assert host.get_attribute("data-preview") == "loading"
        assert page.locator("#create-choose-image").is_visible(), "the soft image stands in"
        assert page.locator("#create-choose-preview-state").inner_text() == "Sharpening…"
        box = _rect(page, ".create-choose-map")
        page.wait_for_function("document.getElementById('create-choose').dataset.preview === 'sharp'")
        assert page.locator("#create-choose-sharp").is_visible()
        assert _rect(page, ".create-choose-map") == box, "the sharp map lands in the same box"
        assert page.locator("#create-choose-preview-state").inner_text() == ""
        page.wait_for_function("window.previewCalls.length === 2")
        calls = page.evaluate("window.previewCalls")
        assert [(call["seed"], call["width"]) for call in calls] == [(1002, 480), (1002, 720)]
        # Each pane can scroll while the stage and its action bar stay put.
        scroll = _scrolls(page)
        assert not scroll["sheet"] and not scroll["stage"]
        # The neighbours: the twelve, this one marked; one click swaps.
        strip = page.locator("#create-choose-strip .create-choose-neighbour")
        assert strip.count() == 12
        assert page.locator("#create-choose-neighbours-title").inner_text() == "The 12 matches"
        assert page.locator('#create-choose-strip [aria-checked="true"]').get_attribute(
            "data-seed") == "1002"
        page.wait_for_function("window.previewCalls.length === 2")
        strip.nth(5).click()
        assert page.locator("#create-choose-title").inner_text() == "World F"
        assert page.locator("#create-chosen-seed").inner_text() == "1005"
        assert host.get_attribute("data-preview") in ("soft", "loading")
        assert _rect(page, ".create-choose-map") == box
        # Back to the first: its sharp map was kept, so it is there at once.
        page.locator('#create-choose-strip [data-seed="1002"]').click()
        assert host.get_attribute("data-preview") == "sharp"
        # Swapping quickly asks for one map at a time, the last one asked.
        # World F's map may still be on its way (a loaded machine is slow to
        # answer even an instant preview); let it land, then hold the next
        # request open until every swap is clicked, however long clicks take.
        page.wait_for_function("window.previewPending === 0")
        page.evaluate("""() => { window.previewCalls.length = 0;
          window.previewHold = new Promise(resolve => { window.releasePreview = resolve; }); }""")
        for seed in ("1007", "1008", "1009", "1010"):
            page.locator(f'#create-choose-strip [data-seed="{seed}"]').click()
        page.evaluate("() => { window.previewHold = null; window.releasePreview(); }")
        page.wait_for_function("document.getElementById('create-choose').dataset.preview === 'sharp'"
                               " && window.choice && document.getElementById('create-chosen-seed')"
                               ".textContent === '1010'")
        seeds = [call["seed"] for call in page.evaluate("window.previewCalls")]
        assert 1010 in seeds
        assert 1008 not in seeds and 1009 not in seeds, "the ones passed over are not drawn"
        assert len(seeds) <= 4, "one at a time: the first in flight, then the last"
        # The preview offers one view (relief), so there are no view tabs.
        assert page.locator("#create-choose [role=tablist]").count() == 0
        assert page.script_errors == []
    finally:
        page.close()


def test_choose_shows_the_checks_at_the_size_a_quick_build_simulates(browser):
    """The card measured its world at 240 x 120; Choose draws it again at
    720 x 360, the grid a Quick build simulates, and shows that map's own
    checks, with a plain line for each one that changed since the card."""
    page = _open(browser, width=390, height=844)
    try:
        page.locator('#header-tier-quick').evaluate('(radio) => { radio.checked = true; }')
        _cards(page, selected=1002)
        page.evaluate("""() => {
          const card = window.candidateState.candidateWorlds.find(world => world.seed === 1002);
          card.contract = { score: 100, passed: true, checks: [
            { id: 'variety', scored: true, passed: true, label: 'Major continent variety',
              metric: 'major_continent_count', value: 3, target: '≥ 3 and ≤ 7' },
            { id: 'landmass', scored: true, passed: true, label: 'No overwhelming landmass',
              metric: 'largest_land_share', value: 48, unit: '%', target: '≤ 82%' }] };
          window.previewReply = body => body.width === 720 ? { contract: { score: 50,
            passed: true, checks: [
              { id: 'variety', scored: true, passed: false, label: 'Major continent variety',
                metric: 'major_continent_count', value: 2, target: '≥ 3 and ≤ 7' },
              { id: 'landmass', scored: true, passed: true, label: 'No overwhelming landmass',
                metric: 'largest_land_share', value: 51, unit: '%', target: '≤ 82%' }] },
            metrics: { island_count: 7, largest_land_share: .51, major_continent_count: 2 },
            stats: { continent_count: 2, land_fraction_pct: 29 } } : {};
        }""")
        _publish(page, "describe candidates build", progress="build")
        page.locator("#create-step-build").click()
        host = page.locator("#create-choose")
        # A narrow box still asks for the second pass: its checks are the build's.
        page.wait_for_function("document.getElementById('create-choose').dataset.checks === 'detail'")
        widths = [call["width"] for call in page.evaluate("window.previewCalls")]
        # Then the other sizes, smallest first, for their own pictures under
        # "What to make".
        assert widths[:2] == [480, 720] and sorted(widths[2:]) in ([], [360], [360, 1440])
        assert host.get_attribute("data-checks") == "detail"
        assert page.locator("#create-choose-checks li.miss").count() == 1
        changed = page.locator("#create-choose-checks li.changed")
        assert changed.count() == 1, "a share that moved but still passes is no change"
        assert changed.text_content() == (
            "≠Major continent variety: 3 on the card, 2 at this size")
        # The share moved too: said, in its own row, as a number that moved.
        moved = page.locator("#create-choose-checks li.moved")
        assert moved.text_content() == ("→No overwhelming landmass: 48% on the card, "
                                        "51% at this size (still what you asked for)")
        assert "2" in page.locator("#create-choose-figures").inner_text()
        assert page.script_errors == []
    finally:
        page.close()


@pytest.mark.parametrize("width,height", [(1280, 720), (390, 844)])
def test_merged_build_shows_the_imported_map_instead_of_a_previous_candidate(browser, width, height):
    page = _open(browser, width=width, height=height)
    try:
        _cards(page, selected=1002)
        _publish(page, "describe candidates build", progress="build")
        page.locator("#btn-create-to-choose").click()
        page.wait_for_function("document.getElementById('create-choose').dataset.preview === 'sharp'")
        _frames(page, 4)
        before = len(page.evaluate("window.previewCalls"))
        page.evaluate("""picture => {
          window.candidateState.terrainImportUpload = { name: 'My coastline',
            placement_data_url: picture, interpretation: { confirmed: true } };
          window.choice.renderChoose();
        }""", PIXEL)
        _frames(page, 4)
        assert page.locator('#create-choose').get_attribute('data-choose-kind') == 'map'
        assert page.locator('#create-choose-image').get_attribute('src') == PIXEL
        assert page.locator('#create-choose-image').is_visible()
        for selector in ('#create-choose-sharp', '#create-choose-globe',
                         '#create-choose-neighbours', '#create-world-seed',
                         '#btn-quick-preview', '#btn-choose-preview'):
            assert not page.locator(selector).is_visible(), selector
        assert page.locator('#create-choose-figures dt').count() == 0
        assert len(page.evaluate('window.previewCalls')) == before
        assert page.locator('#btn-generate-full').is_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.evaluate("() => { window.candidateState.terrainImportUpload = null; window.choice.renderChoose(); }")
        assert page.locator('#create-chosen-seed').inner_text() == '1002'
        assert page.locator('#create-world-seed').is_visible()
    finally:
        page.close()


def test_choose_fits_the_laptop_without_the_sheet_scrolling(browser):
    page = _open(browser, width=1280, height=720)
    try:
        _cards(page, selected=1002)
        _publish(page, "describe candidates build", progress="build")
        page.locator("#create-step-build").click()
        page.wait_for_function("document.getElementById('create-choose').dataset.preview === 'sharp'")
        scroll = _scrolls(page)
        assert not scroll["sheet"] and not scroll["stage"]
        picture = _rect(page, ".create-choose-map")
        column = _rect(page, ".create-build-preview")
        assert _rect(page, "#create-strip")["height"] <= 60
        assert picture["width"] >= column["width"] - 18
        strip = _rect(page, "#create-choose-neighbours")
        foot = _rect(page, "#create-stage-build > .create-stage-foot")
        assert strip["y"] + strip["height"] <= min(foot["y"], column["y"] + column["height"]), (
            "the whole candidate row is visible without scrolling the preview pane"
        )
        assert picture["width"] == pytest.approx(picture["height"] * 2, abs=2)
        assert page.script_errors == []
    finally:
        page.close()


def test_arriving_on_candidates_focuses_the_chosen_card(browser):
    """The step's first meaningful control is the choice itself: the chosen
    card, or the first before one is chosen, so the arrows work at once.
    (The step bar keeps focus on itself; Back and the way on move it.)"""
    page = _open(browser, width=1440, height=900)
    try:
        _cards(page, selected=1002)
        _publish(page, "describe candidates build", progress="build")
        page.locator("#create-step-build").click()
        page.locator("#btn-create-back-build").click()
        assert page.evaluate("document.activeElement.dataset.seed") == "1002"
        page.locator("#seed-grid .candidate-pick").nth(4).click()
        page.locator("#btn-create-to-choose").click()
        page.locator("#btn-create-back-build").click()
        assert page.evaluate("document.activeElement.dataset.seed") == "1004"
        assert page.script_errors == []
    finally:
        page.close()


def test_route_chooser_removes_unavailable_actions_from_keyboard_focus(page):
    foot = page.locator('#tab-explorer .create-describe-actions')
    action = page.locator('#btn-create-to-candidates')
    assert not foot.evaluate('el=>el.inert')
    page.locator('#create-route-change').click()
    _frames(page, 2)
    assert foot.evaluate('el=>el.inert')
    assert foot.get_attribute('aria-hidden') == 'true'
    action.evaluate('el=>el.focus()')
    assert not action.evaluate('el=>document.activeElement === el')
    page.locator('[data-route-choice="generate"]').click()
    page.locator('[data-route-choice="writing"]').click()
    _frames(page, 2)
    assert not foot.evaluate('el=>el.inert')
    assert foot.get_attribute('aria-hidden') == 'false'
    action.focus()
    assert action.evaluate('el=>document.activeElement === el')


@pytest.mark.parametrize('width,height',[(1440,1000),(1280,720),(1024,768),(390,844)])
def test_dimension_tuning_stays_reachable_without_overflow(browser,width,height,tmp_path):
    """Variation controls open over the grid, so the chosen world's preview
    keeps its place in the rail; at laptop size it is still on screen."""
    page=_open(browser,width=width,height=height)
    try:
        _cards(page,selected=1000)
        page.locator('#btn-variation-controls').click()
        page.wait_for_function("document.querySelectorAll('[data-variation-axis]').length===16")
        assert page.locator('#seed-grid').is_hidden() and page.locator('#candidate-variation-panel').is_visible()
        assert page.locator('#btn-variation-controls').get_attribute('aria-expanded')=='true'
        page.locator('#candidate-variation-mountains').check()
        strength=page.locator('#candidate-dimension-mountains-strength')
        direction=page.locator('#candidate-dimension-mountains-direction')
        strength.select_option('2');direction.select_option('decrease')
        assert page.evaluate('candidateState.candidateVariationOptions.dimensions.mountains')=={
            'strength':2,'direction':'decrease'}
        assert page.locator('#candidate-dimension-waterline-strength').is_hidden()
        if width>=900:
            preview=page.locator('#candidate-detail-image').bounding_box()
            assert preview and preview['y']+preview['height']<=height, 'the chosen world stays in view'
        for control in [strength,direction]:
            control.scroll_into_view_if_needed()
            box=control.bounding_box()
            assert box['x']>=0 and box['x']+box['width']<=width+1
        assert page.evaluate('document.scrollingElement.scrollWidth<=innerWidth+1')
        page.screenshot(path=str(tmp_path/'dimension-tuning.png'),full_page=True)
        assert page.script_errors==[]
    finally:
        page.close()
