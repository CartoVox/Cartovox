"""Browser journey for B10 Dynasty & succession studio canvas, heir calculation, and poster export."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_dynasty_studio_add_members_calculate_heir_and_export_svg(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")

    trigger = page.locator("#btn-open-dynasty")
    group = trigger.locator("xpath=ancestor::details[1]")
    if group.count() and group.get_attribute("open") is None:
        group.locator(":scope > summary").click()
    trigger.click()

    dialog = page.locator("#dynasty-dialog")
    expect(dialog).to_be_visible()
    expect(page.locator("#dynasty-member-select option").first).to_have_text("Select member")

    # Add ruler Aldric III and two children: Elara (elder daughter) and Corvin (younger son).
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Aldric")
    page.locator("#dynasty-member-house").fill("Vane")
    page.locator("#dynasty-member-sex").select_option("M")
    page.locator("#dynasty-member-born").fill("400")
    page.locator("#dynasty-member-regnal").fill("III")
    page.locator("#dynasty-member-reign-start").fill("420")
    page.locator("#dynasty-apply-member").click()

    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Elara")
    page.locator("#dynasty-member-house").fill("Vane")
    page.locator("#dynasty-member-sex").select_option("F")
    page.locator("#dynasty-member-born").fill("422")
    page.locator("#dynasty-apply-member").click()

    # Select Aldric as ruler and save under absolute cognatic primogeniture.
    page.locator("#dynasty-throne-name").fill("Crown of Valoria")
    page.locator("#dynasty-throne-law").select_option("absolute")
    aldric_val = page.locator("#dynasty-throne-ruler option", has_text="Aldric").first.get_attribute("value")
    page.locator("#dynasty-throne-ruler").select_option(aldric_val)
    page.locator("#dynasty-save").click()

    expect(page.locator("#dynasty-heir-result")).to_contain_text("Elara", timeout=15_000)
    expect(page.locator("#dynasty-canvas")).to_contain_text("Aldric III")
    expect(page.locator("#dynasty-canvas")).to_contain_text("Elara")

    # Export SVG poster downloads cleanly.
    with page.expect_download(timeout=30_000) as dl_info:
        page.locator("#dynasty-export-svg").click()
    assert dl_info.value.suggested_filename.endswith(".svg")
