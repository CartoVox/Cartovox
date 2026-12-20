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
    page.add_script_tag(content=(WEB / "surface-registry.js").read_text(encoding="utf-8"))
    page.add_script_tag(content=(WEB / "surface-customise.js").read_text(encoding="utf-8"))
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
        # Tools: six from the audit, plus the Coast Lab (db802710) and the
        # Cataclysm Lab (1.0.2), less the Climate Lab, merged into the one
        # Climate place in Essentials (UF21), plus Ruined home and the Slope Detail Curve. Compendium: five from the audit;
        # UF20 merged World charts, World facts and the Physical dossier into
        # one essential World reference page, so the two held-back reference
        # sections left this list and the page itself is not held back.
        ["tools", "More tools · 9", True],
        ["view", "More view controls · 1", True],
        ["codex", "More sections · 5", True],
    ])
    assert _visible(page, "#btn-climate-lab")
    assert not _visible(page, "#btn-erosion-lab")
    assert _visible(page, ".codex-nav-link[data-view='world']")
    assert page.locator(".codex-nav-link").evaluate_all(
        "(links) => links.filter(link => ['charts', 'world_facts', 'raw_dossier']"
        ".includes(link.dataset.view)).length") == 0
    assert _visible(page, "#btn-map-measure"), "reading the map is not held back"


def test_more_shows_them_there_and_never_changes_tools_shown(page):
    page.click("[data-depth-more='tools']")
    assert _visible(page, "#btn-erosion-lab")
    assert page.text_content("[data-depth-more='tools']") == "Fewer tools"
    assert page.get_attribute("[data-depth-more='tools']", "aria-expanded") == "true"
    # Only that place: the Compendium still holds its other sections back.
    assert not _visible(page, ".codex-nav-link[data-view='trade']")
    assert page.evaluate("() => depth.current()") == "essentials"
    assert page.evaluate("() => window.writes") == []
    # And the entry is still the last thing in its place.
    assert page.evaluate("""() => {
      const button = document.querySelector('[data-depth-more="tools"]');
      return button.parentElement.lastElementChild === button; }""")
    page.click("[data-depth-more='tools']")
    assert not _visible(page, "#btn-erosion-lab")


def test_choosing_everything_removes_the_entries_and_essentials_brings_them_back(page):
    page.evaluate("() => depth.set('everything')")
    assert page.evaluate("() => document.querySelectorAll('[data-depth-more]').length") == 0
    assert _visible(page, "#btn-erosion-lab")
    page.evaluate("() => depth.set('essentials')")
    assert page.evaluate("() => document.querySelectorAll('[data-depth-more]').length") == 3
    # A reveal does not outlive a change of depth.
    assert page.evaluate("() => depth.isRevealed('tools')") is False


# --- the three names, everywhere they appear --------------------------------


