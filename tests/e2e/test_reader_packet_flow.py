"""A reader's companion chosen in the Codex and downloaded."""

from compendium_helpers import open_compendium_section
import io
import zipfile

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_companion_is_chosen_and_downloaded(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, 'companion')
    view = page.locator(".reader-view")
    expect(view).to_be_visible()
    expect(page.locator('[data-reader-entry="realms:C1"]')).to_be_checked()
    page.locator('[data-reader-entry="realms:C2"]').uncheck()
    page.locator("#reader-title").fill("The Meridian Companion")
    view.screenshot(path=str(tmp_path / "reader-companion.png"))
    with page.expect_download() as download:
        page.locator("#reader-download").click()
    saved = tmp_path / "companion.zip"
    download.value.save_as(saved)
    names = zipfile.ZipFile(saved).namelist()
    assert "The Meridian Companion/Realms/Westreach.md" in names
    assert not any(name.endswith("Eastmark.md") for name in names)
    expect(page.locator("#reader-status")).to_contain_text("Companion downloaded")
