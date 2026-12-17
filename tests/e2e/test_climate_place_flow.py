"""One Climate place: read the year, change the whole planet, try a setting,
place one region, write the rules and keep the bundle — in one panel.

UF21 merged the old Rain and warmth panel and the Climate Lab because a
tester could not see why Tools held both. This journey checks the merged
place: one tile, one panel, every old control home, a coherent order, the
world's own figures still in the sliders, and no clipped text.
"""

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

WEB = Path(__file__).resolve().parents[2] / "web"


def _catalog(language):
    path = WEB / "locales" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))["messages"]


_GERMAN = _catalog("de")
#: English messages whose German is a different message. A visible leaf that
#: still equals one of these is English left in the panel.
_ENGLISH_LEFT = sorted(key for key in _catalog("en")
                       if _GERMAN.get(key, key) != key)


def _english_left_in_panel(page):
    """Visible panel text that still says an English catalogue message."""
    return page.evaluate("""keys => {
      const panel = document.getElementById('climate-lab-panel');
      const wanted = new Set(keys);
      const bad = new Set();
      for (const select of panel.querySelectorAll('select')) {
        for (const option of select.options) {
          const text = option.textContent.replace(/\\s+/g, ' ').trim();
          if (text && wanted.has(text)) bad.add('option ' + select.id + ': ' + text);
        }
      }
      const visible = element => {
        if (!element) return false;
        const style = getComputedStyle(element);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        const box = element.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
      };
      const walker = document.createTreeWalker(panel, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const node = walker.currentNode;
        // The dock's recent-tool tabs live at the top of the panel; they are
        // chrome, not the place's own words ("Wetter" is the Weather tab).
        if (node.parentElement?.closest('option, .map-tool-tab')) continue;
        const text = node.nodeValue.replace(/\\s+/g, ' ').trim();
        if (text && wanted.has(text) && visible(node.parentElement)) bad.add(text + ' @ ' + (node.parentElement.id || node.parentElement.className || node.parentElement.tagName));
      }
      return [...bad];
    }""", _ENGLISH_LEFT)


def _assert_german_reading(page):
    """The open place says its reading, menus and heads in German."""
    left = _english_left_in_panel(page)
    assert not left, left
    expect(page.locator("#climate-season-summary")).to_contain_text("Jahreszeiten")
    assert "Jahreszeiten" in page.locator("#climate-lab-resolution-help").text_content()
    readout = page.locator("#climate-lab-season-readout").inner_text()
    assert "bis" in readout and "Mittel" in readout, readout
    expect(page.locator("#climate-lab-parameter option:checked")).to_have_text(
        _GERMAN["Global temperature change"])
    expect(page.locator("#climate-lab-layer option:checked")).to_have_text(
        _GERMAN["Temperature"])
    expect(page.locator("#climate-lab-panel .world-tool-scope")).to_have_text(
        _GERMAN["Edits the world"])
    assert page.evaluate(
        "getComputedStyle(document.querySelector('#climate-lab-panel .world-tool-scope'))"
        ".letterSpacing") in ("0px", "normal")
    line = page.locator("#climate-lab-current").inner_text()
    assert "Änderung" in line and not line.startswith("A change"), line
    pending = page.locator("#climate-pending-count").inner_text()
    assert "ausstehend" in pending or "Nichts" in pending, pending
    earth = page.locator("#world-rules-fields .world-rule-field .side-note").first
    if earth.count():
        assert earth.inner_text().startswith("Erde ")


@pytest.mark.viewports("desktop", reason="the merged Climate panel at its real panel width")
def test_one_climate_place_holds_both_old_surfaces_without_clipping(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-climate-lab")
    panel = page.locator("#climate-lab-panel")
    expect(panel).to_be_visible()
    expect(panel).to_have_attribute("aria-label", "Climate")

    # One tool and one panel: the old separate tile and body are gone.
    assert page.locator("#btn-climate-adjust").count() == 0
    assert page.locator("#climate-adjust-panel").count() == 0
    expect(page.locator("#btn-climate-lab")).to_contain_text("Climate")

    # Every control either surface exposed is still in this one place.
    for control in (
            "climate-lab-layer", "climate-lab-season", "climate-lab-parameter",
            "climate-lab-value", "btn-climate-compare", "btn-climate-apply",
            "climate-adjust-rain", "climate-adjust-temperature",
            "btn-climate-adjust-apply", "btn-climate-adjust-reset",
            "btn-climate-adjust-region", "btn-world-rules-load",
            "btn-world-rules-apply", "btn-world-rules-share", "world-rules-code",
            "btn-world-rules-code", "btn-climate-review"):
        expect(page.locator(f"#{control}")).to_have_count(1)

    # The place reads in one order: read, change, change the planet (PW-1),
    # try, one region, rules, share, bundle. Every section has the same
    # anatomy: a heading, the "i" that holds its explanation, and one short
    # line.
    assert panel.locator("h5").evaluate_all(
        "(els) => els.map(el => (el.childNodes[0]?.textContent || '').trim())") == [
        "Read the climate", "Change rain and warmth", "Change the planet", "Try a setting",
        "One region only", "Rules of the world", "Share these rules",
        "Review bundle"]
    sections = panel.locator(".climate-section")
    expect(sections).to_have_count(8)
    expect(panel.locator(".climate-section .hint-mark")).to_have_count(8)
    expect(panel.locator(".climate-section > .climate-line")).to_have_count(8)
    expect(panel).to_contain_text("Read it, then change it")
    expect(panel).to_contain_text(
        "Read a season, change the planet’s rain and warmth, or compare one setting")

    # The year still loads, and the sliders still read the world's own figures.
    expect(page.locator("#climate-lab-season-readout")).to_contain_text("Midwinter")
    page.wait_for_function(
        "document.getElementById('climate-adjust-rain-note').textContent.includes('mm')")

    # The footer says what is pending, and the head's scope line says the
    # same. One primary action waits there; the code field waits behind its
    # own button, never focused as the place opens.
    pending = page.locator("#climate-pending-count")
    expect(pending).to_have_text("Nothing to apply")
    assert page.locator("#btn-climate-adjust-apply").is_disabled()
    expect(panel.locator(".world-tool-state")).to_have_text("nothing pending")
    expect(page.locator("#world-rules-code")).to_be_hidden()
    assert page.evaluate("document.activeElement?.id || ''") != "world-rules-code"
    page.locator("#climate-adjust-rain").fill("25")
    expect(page.locator("#climate-adjust-rain-value")).to_have_text("+25%")
    expect(pending).to_have_text("1 change pending")
    expect(panel.locator(".world-tool-state")).to_have_text("1 change pending")
    assert page.locator("#btn-climate-adjust-apply").is_enabled()
    page.locator("#climate-adjust-temperature").fill("2")
    expect(pending).to_have_text("2 changes pending")
    expect(panel.locator(".world-tool-state")).to_have_text("2 changes pending")
    page.locator("#btn-climate-adjust-reset").click()
    expect(pending).to_have_text("Nothing to apply")
    expect(panel.locator(".world-tool-state")).to_have_text("nothing pending")
    assert page.locator("#btn-climate-adjust-apply").is_disabled()

    # The code field appears only when asked for.
    page.locator("#btn-world-rules-use-code").click()
    expect(page.locator("#world-rules-code-row")).to_be_visible()
    expect(page.locator("#world-rules-code")).to_be_visible()
    expect(page.locator("#btn-world-rules-use-code")).to_have_attribute(
        "aria-expanded", "true")

    # Rules are the second kind of pending change: the footer counts them,
    # offers their own rebuild when climate changes wait too, and applies
    # them from the one primary action when they are alone.
    page.locator("#btn-world-rules-load").click()
    rule = page.locator("#world-rules-fields [data-world-rule]").first
    rule.wait_for(state="visible")
    bounds = rule.evaluate("el => ({min: el.min, max: el.max, value: el.value})")
    low, high, value = float(bounds["min"]), float(bounds["max"]), float(bounds["value"])
    step = (high - low) / 10 if high > low else 1
    rule.fill(str(value + step if value + step <= high else value - step))
    expect(pending).to_have_text("1 change pending")
    expect(panel.locator(".world-tool-state")).to_have_text("1 change pending")
    page.locator("#climate-adjust-rain").fill("10")
    expect(pending).to_have_text("2 changes pending")
    expect(page.locator("#btn-world-rules-apply")).to_be_visible()
    page.locator("#btn-climate-adjust-reset").click()
    expect(pending).to_have_text("1 change pending")
    expect(page.locator("#btn-world-rules-apply")).to_be_hidden()
    page.locator("#btn-climate-adjust-apply").click()
    dialog = page.locator("#text-input-modal:not(.hidden)")
    dialog.wait_for(state="visible", timeout=60_000)
    assert "rules" in page.locator("#text-input-title").inner_text().lower()
    dialog.locator("button.btn[data-cancel-text-input]").click()
    dialog.wait_for(state="hidden")

    # Pinned beside another tool, the same head, scrolling body and footer
    # hold: the action bar stays visible and nothing scrolls sideways.
    panel.locator(".world-tool-pin").click()
    atlas_page.open_world_tool("#btn-weather-year")
    expect(panel).to_be_visible()
    expect(page.locator("#climate-pending-count")).to_be_visible()
    expect(page.locator("#btn-climate-adjust-apply")).to_be_visible()
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.locator("#btn-close-weather-year").click()
    panel.locator(".world-tool-pin").click()

    # The merged place edits the world, so its scope line says so.
    expect(panel.locator(".world-tool-scope")).to_have_text("Edits the world")

    # No clipped text in the one place and no sideways scroll, in every
    # interface language (the longest German and Polish labels are the test).
    for language in ("de", "fr", "es", "pt", "pl"):
        page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", language)
        expect(page.locator("html")).to_have_attribute("lang", language)
        heading = page.evaluate(
            "() => AtlasInterfaceLanguage.t('Read it, then change it')")
        expect(panel.locator(".explorer-panel-head strong")).to_have_text(heading)
        if language == "de":
            _assert_german_reading(page)
        clipped = [row for row in scan(page) if "climate" in str(row).lower()]
        assert not clipped, (language, format_rows(clipped))
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.evaluate("() => atlasAppSettings.set({appearance: {language: 'en'}})")
    expect(page.locator("html")).to_have_attribute("lang", "en")

    # The place is an instrument: it keeps its dark surface and its footer
    # in the light interface theme too.
    atlas_page.set_theme("light")
    expect(page.locator("#climate-pending-count")).to_be_visible()
    expect(page.locator("#btn-climate-adjust-apply")).to_be_visible()
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    atlas_page.set_theme("dark")

    page.locator("#btn-close-climate-lab").click()
    expect(panel).to_be_hidden()


@pytest.mark.viewports("compact", reason="the place is a bottom sheet on a phone")
def test_the_climate_place_keeps_its_action_bar_at_compact_width(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-climate-lab")
    panel = page.locator("#climate-lab-panel")
    panel.wait_for(state="visible")
    page.wait_for_function(
        "document.getElementById('climate-adjust-rain-note').textContent.includes('mm')")
    # The rules' own fields are the widest content the sheet holds.
    page.locator("#btn-world-rules-load").click()
    page.locator("#world-rules-fields [data-world-rule]").first.wait_for(state="visible")
    body = panel.locator(".climate-lab-body")
    for language in ("de", "fr", "es", "pt", "pl", "en"):
        page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", language)
        page.wait_for_function("lang => document.documentElement.lang === lang", arg=language)
        expect(page.locator("#climate-pending-count")).to_be_visible()
        expect(page.locator("#btn-climate-adjust-apply")).to_be_visible()
        if language == "de":
            _assert_german_reading(page)
        for top in (0, 1):
            body.evaluate("(el, last) => { el.scrollTop = last ? el.scrollHeight : 0; }", top)
            page.wait_for_timeout(100)
            clipped = [row for row in scan(page) if "climate" in str(row).lower()]
            assert not clipped, (language, format_rows(clipped))
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.evaluate("() => atlasAppSettings.set({appearance: {language: 'en'}})")
    page.locator("#btn-close-climate-lab").click()
    expect(panel).to_be_hidden()
