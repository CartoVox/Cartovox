"""Names and descriptions is the one sheet Rename everything and Describe
everything used to be. Every old door opens it, and a row still renames
through the name batch and describes through lore."""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section, open_gazetteer_entry

pytestmark = pytest.mark.e2e


def _seed_registry(world):
    """The fixture's name file is two cities. A generated world records
    every realm too, which is what this sheet joins to the lore."""
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    summary["name_registry"] = write_name_registry(str(world), summary["names"], 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def _open(session):
    _seed_registry(session.server.world_dir)
    session.open_fixture_world()
    session.open_workspace("write", "dossier")
    return session.page


def test_every_old_door_opens_the_one_sheet(atlas_page):
    page = _open(atlas_page)
    nav = page.locator("#codex-category-list")
    expect(nav.locator('.codex-nav-link[data-view="renames"]')).to_have_text("Names and descriptions")
    expect(nav.locator('.codex-nav-link[data-view="descriptions"]')).to_have_count(0)

    open_compendium_section(page, "descriptions")
    sheet = page.locator("#dossier-content")
    expect(sheet.locator("h1")).to_have_text("Names and descriptions")
    expect(sheet.locator("[data-rename-apply]")).to_be_visible()
    expect(sheet.locator("[data-describe-apply]")).to_be_visible()

    page.keyboard.press("ControlOrMeta+k")
    palette = page.locator(".cmdk:not([hidden])").first
    palette.wait_for()
    page.locator(".cmdk-input").fill("Describe everything")
    expect(page.locator(".cmdk-row").filter(has_text="Names and descriptions").first).to_be_visible()
    page.keyboard.press("Escape")

    open_gazetteer_entry(page, "realms:C1", "Westreach")
    page.locator("#gazetteer-more-button").click()
    page.get_by_role("menuitem", name="Describe every realm", exact=True).click()
    expect(sheet.locator("[data-describe-filter]")).to_have_value("realms")
    realm = sheet.locator('[data-rename-row="realms:C1"]')
    expect(realm.get_by_label("History for Westreach", exact=True)).to_be_visible()
    expect(realm.locator("[data-rename-entity]")).to_be_visible()

    # The cultures page is the culture tree, which replaced the markdown
    # page that carried "Describe every culture". This fixture has no
    # faiths, and that page then offers "Add a faith" rather than
    # "Describe every faith". Both actions still call the same opener.

    open_compendium_section(page, "places_of_power")
    sheet.get_by_role("button", name="Describe every place of power", exact=True).click()
    expect(sheet.locator("[data-describe-filter]")).to_have_value("places_of_power")

    open_compendium_section(page, "trade")
    sheet.get_by_role("button", name="Edit currency lore", exact=True).click()
    expect(sheet.locator('[data-describe-field="trade|trade|currency_system"]')).to_be_visible()


def test_one_row_renames_and_describes_with_the_same_calls(atlas_page):
    page = _open(atlas_page)
    world = atlas_page.server.world_dir
    open_compendium_section(page, "renames")
    sheet = page.locator("#dossier-content")
    row = sheet.locator('[data-rename-row="realms:C1"]')
    expect(row.get_by_label("History for Westreach", exact=True)).to_be_visible()
    name = row.locator("[data-rename-entity]")
    name.fill("Saltreach")
    with page.expect_response(lambda reply: reply.url.endswith("/names/batch")
                              and reply.request.method == "PATCH") as named:
        sheet.locator("[data-rename-apply]").click()
    assert named.value.ok
    expect(sheet.locator(".bulk-rename-count")).to_have_text("No changes yet")
    kept = json.loads((world / "name_choices.json").read_text())["entities"]
    assert kept["realms:C1"]["selected"] == "Saltreach"
    # The lore name follows the rename, so the motto box is found by its
    # field, which does not change when the realm is called Saltreach.
    motto = sheet.locator('[data-describe-field="realms|realm_0|motto"]')
    motto.fill("Salt and iron")
    with page.expect_response(lambda reply: reply.url.endswith("/lore_overrides")
                              and reply.request.method == "PATCH") as described:
        motto.press("Tab")
    assert described.value.ok
    expect(sheet.get_by_role("button", name="Saved", exact=True)).to_be_disabled()
    realms = json.loads((world / "world_lore.json").read_text())["realms"]
    westreach = next(realm for realm in realms if realm.get("id") == "realm_0")
    assert westreach["motto"] == "Salt and iron"
    atlas_page.finish_label_refresh()
