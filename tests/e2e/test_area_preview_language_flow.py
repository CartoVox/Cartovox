"""Area preview reads whole and in the reader's language.

The 1.1.5 bug hunt opened Area preview in German: its readings (Land,
Highest point, Ecology, Mean climate, Largest realm), the biome named under
Ecology and every Map view were English, the biome was cut to "Temperate
gras…", and "Auf der Karte wählen" was cut to "Auf der K" in a third of the
panel (web/world-exploration.js renderLensSummary, renderRegionCatalog).
"""
from pathlib import Path

import pytest

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e

UNTRANSLATED = (Path(__file__).with_name("untranslated_text.js")).read_text(encoding="utf-8")


def test_area_preview_reads_whole_in_german(atlas_page):
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-region-lens")
    box = page.locator("#map-viewport").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
    page.locator("#region-map-image").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelectorAll('#region-summary .region-stat').length === 6")

    english = page.evaluate(UNTRANSLATED, {"root": "#region-explorer", "language": "de",
                                           "suspects": False})
    assert not english, "English left in Area preview:\n" + "\n".join(
        f"  {row['where']} {row['selector']}: {row['text']!r}" for row in english)
    labels = page.locator("#region-summary .region-stat > span").all_inner_texts()
    assert [label.lower() for label in labels][:3] == ["land", "mittlere höhe", "höchster punkt"]
    assert page.locator("#region-view option").first.inner_text() == "Physisches Relief"
    # The narrative under the readings is the server's, said from its messages.
    narrative = page.locator("#region-summary .region-narrative").first.inner_text()
    assert narrative.startswith("Eine "), narrative
    assert "mapped" not in narrative and "region" not in narrative, narrative

    cut = [row for row in scan(page, "#region-explorer *")
           if row["selector"].startswith(("#region", "div.region", "#btn-move-region"))
           or "region" in row["selector"]]
    assert not cut, "Cut-off text in Area preview:\n" + format_rows(cut)
