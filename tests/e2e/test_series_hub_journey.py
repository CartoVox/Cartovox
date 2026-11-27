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
    expect(page.locator("#series-diagram-svg .series-svg-node")).to_have_count(1, timeout=15_000)

    # Export SVG diagram downloads cleanly.
    with page.expect_download(timeout=30_000) as dl_info:
        page.locator("#series-export-svg").click()
    assert dl_info.value.suggested_filename.endswith(".svg")

    page.locator("#series-hub-close").click()
    expect(dialog).not_to_be_visible()
