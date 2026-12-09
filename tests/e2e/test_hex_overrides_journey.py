"""Browser journey for hexcrawl per-hex POI stamps, terrain/colour overrides and undo."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect
from tests.e2e.map_shell import open_world_export_formats

pytestmark = pytest.mark.e2e


def test_click_hex_stamp_override_and_undo_in_hexcrawl_modal(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-hexcrawl").click()
    expect(page.locator("#hexcrawl-modal")).to_be_visible()

    page.locator("#hexcrawl-size").fill("500")
    page.locator("#hexcrawl-format").select_option("png")
    expect(page.locator("#hexcrawl-illustrated")).to_be_visible()

    # Wait for preview image to load with embedded cartovox:hexmap metadata.
    expect(page.locator("#hexcrawl-preview")).to_be_visible(timeout=30_000)
    page.wait_for_function("document.querySelector('#hexcrawl-preview')?.naturalWidth > 0")

    # Click the middle of the preview to select a hex (locator.click scrolls it into view on compact viewports).
    preview = page.locator("#hexcrawl-preview")
    preview.scroll_into_view_if_needed()
    preview.click()

    expect(page.locator("#hexcrawl-key")).to_have_attribute("open", "")
    hex_num = page.locator("#hexcrawl-key-hex").input_value()
    assert len(hex_num) >= 4

    # Stamp a POI icon, override terrain and colour, save.
    page.locator("#hexcrawl-key-poi").select_option("shrine")
    page.locator("#hexcrawl-key-terrain").select_option("mountains")
    page.locator("#hexcrawl-key-colour-on").check()
    page.locator("#hexcrawl-key-colour").fill("#c86442")
    page.locator("#hexcrawl-key-title").fill("Sun Altar")
    page.locator("#btn-hexcrawl-key-save").click()
    page.locator("#hexcrawl-key-status").get_by_text(f"Saved hex {hex_num}", exact=False).wait_for()

    # Undo restores the hex back to empty.
    expect(page.locator("#btn-hexcrawl-key-undo")).to_be_enabled()
    page.locator("#btn-hexcrawl-key-undo").click()
    page.locator("#hexcrawl-key-status").get_by_text(f"Undid last change to hex {hex_num}", exact=False).wait_for()
    assert page.locator("#hexcrawl-key-poi").input_value() == ""
    assert page.locator("#hexcrawl-key-terrain").input_value() == ""
    assert not page.locator("#hexcrawl-key-colour-on").is_checked()


@pytest.mark.viewports('compact', reason='The download list must fit the German format names at phone width')
def test_hexcrawl_download_choices_fit(atlas_page):
    from clipped_text import scan

    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    open_world_export_formats(page)
    page.locator('#btn-dl-hexcrawl').click()
    picker = page.locator('#hexcrawl-format')
    for value in picker.locator('option').evaluate_all('options => options.map(o => o.value)'):
        picker.select_option(value)
        assert not [row for row in scan(page) if row['selector'] == '#hexcrawl-format']
