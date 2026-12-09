"""Choosing many pages for a reader's companion at once."""

from compendium_helpers import open_compendium_section
from clipped_text import format_rows, scan
import re
import zipfile

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _chosen(page):
    text = page.locator("#reader-count").inner_text()
    match = re.match(r"(\d+) of (\d+)", text)
    assert match, text
    return int(match.group(1)), int(match.group(2))


def test_many_pages_are_chosen_at_once(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "companion")
    view = page.locator(".reader-view")
    expect(view).to_be_visible()
    first = page.locator('[data-reader-entry="realms:C1"]')
    second = page.locator('[data-reader-entry="realms:C2"]')
    expect(first).to_be_checked()
    expect(second).to_be_checked()
    chosen, total = _chosen(page)
    assert total > 2 and chosen >= 2

    # Clear takes the whole selection away; the count says so.
    page.locator("#reader-clear").click()
    expect(first).not_to_be_checked()
    expect(second).not_to_be_checked()
    assert _chosen(page)[0] == 0

    # Shift-click chooses the range from the page clicked last.
    first.click()
    expect(first).to_be_checked()
    second.click(modifiers=["Shift"])
    expect(first).to_be_checked()
    expect(second).to_be_checked()
    assert _chosen(page)[0] == 2

    # Ctrl-click (Cmd-click on a Mac, where Ctrl-click is a right-click) toggles only the page clicked.
    second.click(modifiers=["ControlOrMeta"])
    expect(second).not_to_be_checked()
    expect(first).to_be_checked()
    assert _chosen(page)[0] == 1

    # The keyboard does the same: Space toggles, Shift-Space ranges.
    page.locator("#reader-clear").click()
    first.focus()
    page.keyboard.press("Space")
    expect(first).to_be_checked()
    second.focus()
    page.keyboard.press("Shift+Space")
    expect(second).to_be_checked()
    expect(second).to_be_focused()
    assert _chosen(page)[0] == 2

    # Select all chooses every page shown; the count names them.
    page.locator("#reader-select-all").click()
    expect(page.locator("[data-reader-entry]:checked")).to_have_count(total)
    assert _chosen(page) == (total, total)

    # The one download writes every chosen page into the companion.
    page.locator("#reader-title").fill("The Meridian Companion")
    with page.expect_download() as download:
        page.locator("#reader-download").click()
    saved = tmp_path / "companion.zip"
    download.value.save_as(saved)
    names = zipfile.ZipFile(saved).namelist()
    assert "The Meridian Companion/Realms/Westreach.md" in names
    assert "The Meridian Companion/Realms/Eastmark.md" in names
    expect(page.locator("#reader-status")).to_contain_text("Companion downloaded")

    # No control in the companion is cut off, at every layout this runs at.
    page.wait_for_function("() => !document.fonts || document.fonts.status === 'loaded'")
    clipped = [row for row in scan(page) if "reader" in row["selector"].lower()]
    assert not clipped, format_rows(clipped)
