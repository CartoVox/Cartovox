"""Browser journey for B9 Export -> World website static HTML dialog, estimate and download."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.map_shell import open_world_export_formats

pytestmark = pytest.mark.e2e


def test_world_website_export_dialog_shows_estimate_and_downloads(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)

    page.locator("#btn-dl-world-website").click()
    dialog = page.locator("#world-website-dialog")
    expect(dialog).to_be_visible()

    # Estimate populates with size, tiles and pages before exporting.
    estimate = page.locator("#world-website-estimate")
    expect(estimate).to_contain_text("MB", timeout=15_000)

    # Choose theme and standard zoom depth so export completes swiftly in E2E.
    page.locator("#world-website-theme").select_option("atlas-dark")
    page.locator("#world-website-zoom").select_option("2")
    expect(estimate).to_contain_text("map tiles", timeout=15_000)

    # Made in the background, behind whatever else the machine is drawing.
    with page.expect_download(timeout=180_000) as download_info:
        page.locator("#world-website-download").click()
    download = download_info.value
    assert download.suggested_filename.endswith("_world-website.zip")
    expect(page.locator("#world-website-status")).to_contain_text("World website downloaded")
