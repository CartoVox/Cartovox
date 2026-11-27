"""Browser journey for B16: Token and medallion composer."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_token_composer_compose_save_preview_and_close(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")

    trigger = page.locator("#btn-open-token-composer")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    expect(trigger).to_be_visible(timeout=15_000)
    trigger.click()

    dialog = page.locator("#token-composer-dialog")
    expect(dialog).to_be_visible(timeout=15_000)

    page.locator("#tok-name").fill("Captain Veyra")
    page.locator("#tok-content").select_option("monogram")
    page.locator("#tok-monogram").fill("CV")
    page.locator("#tok-ring").select_option("gold")
    page.locator("#tok-banner").fill("Veyra")
    page.locator("#tok-facing-on").check()
    page.locator("#tok-facing-deg").fill("45")
    page.locator("#tok-save").click()

    expect(page.locator("#tok-status")).to_contain_text("Token saved.", timeout=15_000)
    expect(page.locator("#tok-saved-list .tok-chip")).to_have_count(1, timeout=15_000)
    expect(page.locator("#tok-preview")).to_have_attribute("src", re.compile(r"/api/worlds/.+/export/token-png\?.+"))

    page.locator("#tok-close").click()
    expect(dialog).not_to_be_visible()
