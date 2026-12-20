"""Browser journey for B15 Series hub (create series, add world, switch diagram style, export SVG)."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_series_hub_create_link_world_and_export_svg(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Return to the Library tab where the Series hub lives.
    page.evaluate("() => switchTab('archive')")
    page.locator('[popovertarget="library-saved"]').click()
    btn = page.locator("#btn-open-series")
    expect(btn).to_be_visible(timeout=15_000)
    btn.click()

    dialog = page.locator("#series-hub-dialog")
    expect(dialog).to_be_visible(timeout=15_000)

    # Create a new series and verify it appears in the selector.
    page.locator("#series-new-name").fill("Shattered Sector")
    page.locator("#series-create-btn").click()
    expect(page.locator("#series-hub-status")).to_contain_text("Series created", timeout=15_000)

    # Add the fixture world to the series and switch diagram style.
    page.locator("#series-add-world-btn").click()
    expect(page.locator("#series-world-cards")).not_to_be_empty(timeout=15_000)
    page.locator("#series-diagram-style").select_option("planar_transit")
    # With one world there is no route to chart: a short line stands in for
    # the diagram, so the route and calendar-anchor controls stay in view at
    # 1280 x 800 (owner, 27 Nov).
    expect(page.locator("#series-diagram-waiting")).to_be_visible(timeout=15_000)
    expect(page.locator("#series-diagram-svg")).to_be_hidden()
    assert page.locator("#series-diagram-waiting").bounding_box()["height"] < 120
    # The hub dims the page behind it, as App settings does.
    assert dialog.evaluate(
        "el => getComputedStyle(el, '::backdrop').backgroundColor") not in ("rgba(0, 0, 0, 0)", "transparent")

    # Export SVG diagram downloads cleanly.
    with page.expect_download(timeout=30_000) as dl_info:
        page.locator("#series-export-svg").click()
    assert dl_info.value.suggested_filename.endswith(".svg")

    page.locator("#series-hub-close").click()
    expect(dialog).not_to_be_visible()


def test_linked_page_shows_both_worlds_and_returns_to_the_source(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # A linked article and a peer response, without modifying either world.
    page.route("**/series/resolve?*", lambda route: route.fulfill(json={
        "resolved": True, "world_name": "Islands", "series_name": "Tides",
        "title": "Harbour", "markdown": "The harbour at dusk.",
    }))
    page.evaluate("""() => {
        const source = document.createElement("article");
        source.style.cssText = "position:fixed;top:80px;left:90px;z-index:20000;background:white";
        source.innerHTML = '<h2>Coastal roads</h2><button data-series-link="Islands::Harbour">Harbour</button>';
        document.body.append(source);
    }""")
    link = page.locator('[data-series-link="Islands::Harbour"]')
    link.click()
    sheet = page.locator("#series-crosslink-dialog")
    expect(sheet).to_contain_text("Coastal roads → Islands · Tides")
    expect(sheet).to_contain_text("The harbour at dusk.")
    page.keyboard.press("Escape")
    expect(link).to_be_focused()
