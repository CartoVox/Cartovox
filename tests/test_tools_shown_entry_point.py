"""One way to simplify, named apart from the other two (design audit 2026-10-01).

"Simplification is split across several systems": Essentials lived in App
settings, the Layout presets in the Layout drawer, and Create's purpose
question set build defaults. The three are now named apart everywhere --
Tools shown (Essentials / Everything), Panel arrangement (the presets) and
Build output (Create's purpose) -- and Tools shown is the first thing in
Layout as well as in App settings: the same setting, not a copy. The welcome
offers it once. Wherever Essentials holds something back, the place ends in
a "More" entry that shows it there without promoting the author to
Everything.

The browser half loads the shipped index.html, surface-depth.js and the
stylesheet rules that do the hiding, with a stand-in preferences store, so
what is asserted is what a reader would see.
"""
from __future__ import annotations

from source_helpers import english_markup

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = english_markup((WEB / "index.html").read_text(encoding="utf-8"))
# App settings mounts its markup on first open (49e3d7bc).
SETTINGS_MARKUP = english_markup((WEB / "app-settings.html").read_text(encoding="utf-8"))
SHELL = english_markup((WEB / "dashboard-shell.js").read_text(encoding="utf-8"))
SHEET = (WEB / "survey-sheet.css").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def browser(playwright_browser):
    return playwright_browser


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(5000)
    markup = re.sub(r'<script\b[^>]*>.*?</script>', '', INDEX, flags=re.S)
    markup = re.sub(r'<link\b[^>]*>', '', markup)
    page.route("**/*", lambda route: route.abort())
    page.set_content(markup)
    block = SHEET[SHEET.index("/* Essentials: one rule per place"):]
    block = block[:block.index("#app .surface-more-item")]
    page.add_style_tag(content=block + "\n.hidden { display: none; }")
    page.evaluate("""() => {
      window.writes = [];
      let prefs = { workspace: { surface: 'essentials' } };
      window.atlasAppSettings = {
        get: () => prefs,
        set: change => { window.writes.push(change);
                          prefs = { workspace: Object.assign({}, prefs.workspace, change.workspace) };
                          return prefs; },
      };
    }""")
    page.add_script_tag(content=(WEB / "surface-depth.js").read_text(encoding="utf-8"))
    page.evaluate("""() => { window.depth = AtlasSurfaceDepth.create({
        document, window, preferences: () => window.atlasAppSettings }).init(); }""")
    yield page
    page.close()


def _visible(page, selector):
    return page.eval_on_selector(selector, "el => el.getClientRects().length > 0")


def test_every_place_essentials_holds_back_ends_in_a_more_entry(page):
    entries = page.evaluate("""() => Array.from(document.querySelectorAll('[data-depth-more]'))
      .map(button => {
        const holder = button.closest('.surface-more-item') || button;
        return [button.dataset.depthMore, button.textContent,
                holder.parentElement.lastElementChild === holder];
      })""")
    assert sorted(entries) == sorted([
        # Six, and the Coast Lab since db802710.
        ["tools", "More tools · 7", True],
        ["view", "More view controls · 1", True],
        ["codex", "More sections · 6", True],
    ])
    assert not _visible(page, "#btn-climate-lab")
    assert not _visible(page, ".codex-nav-link[data-view='raw_dossier']")
    assert _visible(page, "#btn-map-measure"), "reading the map is not held back"


def test_more_shows_them_there_and_never_changes_tools_shown(page):
    page.click("[data-depth-more='tools']")
    assert _visible(page, "#btn-climate-lab")
    assert page.text_content("[data-depth-more='tools']") == "Fewer tools"
    assert page.get_attribute("[data-depth-more='tools']", "aria-expanded") == "true"
    # Only that place: the Compendium still holds its sections back.
    assert not _visible(page, ".codex-nav-link[data-view='raw_dossier']")
    assert page.evaluate("() => depth.current()") == "essentials"
    assert page.evaluate("() => window.writes") == []
    # And the entry is still the last thing in its place.
    assert page.evaluate("""() => {
      const button = document.querySelector('[data-depth-more="tools"]');
      return button.parentElement.lastElementChild === button; }""")
    page.click("[data-depth-more='tools']")
    assert not _visible(page, "#btn-climate-lab")


def test_choosing_everything_removes_the_entries_and_essentials_brings_them_back(page):
    page.evaluate("() => depth.set('everything')")
    assert page.evaluate("() => document.querySelectorAll('[data-depth-more]').length") == 0
    assert _visible(page, "#btn-climate-lab")
    page.evaluate("() => depth.set('essentials')")
    assert page.evaluate("() => document.querySelectorAll('[data-depth-more]').length") == 3
    # A reveal does not outlive a change of depth.
    assert page.evaluate("() => depth.isRevealed('tools')") is False


# --- the three names, everywhere they appear --------------------------------

def test_layout_leads_with_tools_shown_then_panel_arrangement():
    drawer = SHELL[SHELL.index("drawer.innerHTML = `"):]
    drawer = drawer[:drawer.index("</footer>`;")]
    tools = drawer.index('<span class="eyebrow">Tools shown</span>')
    arrangement = drawer.index('<span class="eyebrow">Panel arrangement</span>')
    hide_list = drawer.index('id="layout-groups"')
    assert tools < arrangement < hide_list, "fixed order: Tools shown, Panel arrangement, list"
    # One home (Delta V16): Layout says which is on and opens the App
    # settings section that chooses it; it does not choose it itself.
    section = drawer[tools:arrangement]
    assert 'data-open-app-settings-section="workspace"' in section
    assert "data-tools-shown" not in section and 'role="radio"' not in section
    assert "window.atlasAppSettings.set" not in SHELL
    assert "window.addEventListener('atlas:preferences-changed', renderToolsShown)" in SHELL
    order = re.findall(r"id: '(essentials|everything)', label:", SHELL)
    assert order == ["essentials", "everything"]


def test_app_settings_and_the_welcome_name_it_tools_shown_in_the_same_order():
    fieldset = SETTINGS_MARKUP[SETTINGS_MARKUP.index("<legend>Tools shown</legend>"):]
    fieldset = fieldset[:fieldset.index("</fieldset>")]
    assert fieldset.index('value="essentials"') < fieldset.index('value="everything"')
    assert "Every map is still made." in fieldset
    tour = INDEX[INDEX.index('id="tour-tools-shown"'):]
    tour = tour[:tour.index("</fieldset>")]
    assert "<legend>Tools shown</legend>" in tour
    assert tour.index('value="essentials"') < tour.index('value="everything"')
    assert "Panel arrangement" in SETTINGS_MARKUP
    for markup in (INDEX, SETTINGS_MARKUP):
        assert "Hidden panels and controls" not in markup
        assert "How much to show at once" not in markup


def test_build_output_names_creates_purpose_question():
    workflow = (WEB / "create-workflow.js").read_text(encoding="utf-8")
    assert "eyebrow: askingPurpose ? t('Build output') : t('Start a world')" in workflow
    assert 'class="create-route-context">Build output &amp; path</span>' in INDEX


def test_show_all_panels_is_not_confused_with_everything():
    """"Show everything" reset hidden panels while "Everything" was a tools
    depth. The panel reset says what it does now."""
    assert "data-layout-reset>Show all panels" in SHELL
    assert 'data-settings-layout="show-everything">Show all panels' in SETTINGS_MARKUP


def test_the_welcome_offers_tools_shown_once_and_never_traps():
    tour = (WEB / "first-run-tour.js").read_text(encoding="utf-8")
    assert "const TOOLS_OFFERED_KEY = 'cartovox.toolsShownOffered.v1';" in tour
    assert "offering = typeof chooseToolsShown === 'function' && !hasOffered();" in tour
    # A choice, not a step: the last panel's two ways forward and the close
    # never wait on it.
    final = INDEX[INDEX.index('id="tour-own"') - 400:INDEX.index('id="tour-example"') + 200]
    assert "tour-tools-shown" not in final
    assert "storage.setItem(TOOLS_OFFERED_KEY, 'true')" in tour
