"""One Climate place: read the year, change the whole planet, try a setting,
place one region, write the rules and keep the bundle — in one panel.

UF21 merged the old Rain and warmth panel and the Climate Lab because a
tester could not see why Tools held both. This journey checks the merged
place: one tile, one panel, every old control home, a coherent order, the
world's own figures still in the sliders, and no clipped text.
"""

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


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

    # The place reads in one order: read, change, try, one region, rules, bundle.
    # (A heading may carry the hint marker button after its words.)
    assert panel.locator("h5").evaluate_all(
        "(els) => els.map(el => (el.childNodes[0]?.textContent || '').trim())") == [
        "The year", "Change the climate", "Try a setting first",
        "One region only", "Rules of the world", "Review bundle"]
    expect(panel).to_contain_text("Read it, then change it")
    expect(panel).to_contain_text(
        "Read a season, change the planet’s rain and warmth, or compare one setting")

    # The year still loads, and the sliders still read the world's own figures.
    expect(page.locator("#climate-lab-season-readout")).to_contain_text("Midwinter")
    page.wait_for_function(
        "document.getElementById('climate-adjust-rain-note').textContent.includes('mm')")
    page.locator("#climate-adjust-rain").fill("25")
    expect(page.locator("#climate-adjust-rain-value")).to_have_text("+25%")
    assert page.locator("#btn-climate-adjust-apply").is_enabled()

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
        clipped = [row for row in scan(page) if "climate" in str(row).lower()]
        assert not clipped, (language, format_rows(clipped))
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.evaluate("() => atlasAppSettings.set({appearance: {language: 'en'}})")
    expect(page.locator("html")).to_have_attribute("lang", "en")

    page.locator("#btn-close-climate-lab").click()
    expect(panel).to_be_hidden()
