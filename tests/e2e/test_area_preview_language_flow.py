"""Area preview reads whole and in the reader's language.

The 1.1.5 bug hunt opened Area preview in German: its readings (Land,
Highest point, Ecology, Mean climate, Largest realm), the biome named under
Ecology and every Map view were English, the biome was cut to "Temperate
gras…", and "Auf der Karte wählen" was cut to "Auf der K" in a third of the
panel (web/world-exploration.js renderLensSummary, renderRegionCatalog).
"""
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

UNTRANSLATED = (Path(__file__).with_name("untranslated_text.js")).read_text(encoding="utf-8")


def test_area_preview_reads_whole_in_german(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.open_fixture_world()
    region_reads = []

    def use_close_up_fallback(route):
        response = route.fetch()
        region = response.json()
        region_reads.append(route.request.url)
        region["title"] = "Close-up"
        region["i18n"]["title"] = {"key": "Close-up", "values": {}}
        route.fulfill(response=response, json=region)

    page.route("**/region?*", use_close_up_fallback)
    atlas_page.open_world_tool("#btn-region-lens")
    box = page.locator("#map-viewport").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
    page.locator("#region-map-image").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelectorAll('#region-summary .region-stat').length === 8")

    english = page.evaluate(UNTRANSLATED, {"root": "#region-explorer", "language": "de",
                                           "suspects": False})
    assert not english, "English left in Area preview:\n" + "\n".join(
        f"  {row['where']} {row['selector']}: {row['text']!r}" for row in english)
    labels = page.locator("#region-summary .region-stat > span").all_inner_texts()
    assert [label.lower() for label in labels][:5] == ["ausdehnung", "arbeitsauflösung", "land", "mittlere höhe", "höchster punkt"]
    assert page.locator("#region-view option").first.inner_text() == "Physisches Relief"
    # The narrative under the readings is the server's, said from its messages.
    narrative = page.locator("#region-summary .region-narrative").first.inner_text()
    assert narrative.startswith("Eine "), narrative
    assert "mapped" not in narrative and "region" not in narrative, narrative

    cut = [row for row in scan(page, "#region-explorer *")
           if row["selector"].startswith(("#region", "div.region", "#btn-move-region"))
           or "region" in row["selector"]]
    assert not cut, "Cut-off text in Area preview:\n" + format_rows(cut)

    title = page.locator("#region-title")
    close = page.locator("#btn-close-region")
    expect(title).to_have_text("Nahansicht")
    expect(close).to_have_attribute("aria-label", "Gebietsvorschau schließen")
    expect(page.locator("#region-summary")).to_contain_text("gespeicherte Rasterzellen")
    expect(page.locator("#region-summary")).to_contain_text("simulierte Zellen breit")

    view = page.locator("#region-view")
    view.select_option(index=1)
    selected = view.input_value()
    image = page.locator("#region-map-image").get_attribute("src")
    page.evaluate("atlasAppSettings.set({appearance: {language: 'fr'}})")
    expect(title).to_have_text("Vue rapprochée")
    expect(close).to_have_attribute("aria-label", "Fermer l’aperçu de la zone")
    expect(page.locator("#region-summary")).to_contain_text("les cellules enregistrées")
    expect(page.locator("#region-summary")).to_contain_text("cellules simulées en largeur")
    expect(page.locator("#region-summary .region-stat > span").nth(4)).to_have_text("Point culminant")
    expect(view).to_have_value(selected)
    expect(page.locator("#region-map-image")).to_have_attribute("src", image)
    assert len(region_reads) == 1
