"""Armies: a realm's suggested regiments renamed, strengthened, disbanded and raised in the lore editor, then read back."""
import json

import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, derive_saved_lore, open_and_divide, province_page  # noqa: F401 (the fixture)
from test_write_flow import _open_lore_editor

pytestmark = pytest.mark.e2e


def test_a_realm_musters_its_own_armies(province_page, tmp_path):
    page = province_page.page
    # A build derives the armies; the fixture's lore is written without them.
    derive_saved_lore(province_page)
    open_and_divide(province_page)
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('le-regiments')
    group = page.locator("#le-regiments")
    expect(group).to_be_visible()
    rows = group.locator(".le-regiment")
    expect(rows).to_have_count(3)             # the capital's guard and fleet, and the other seat's regiment
    expect(group.locator('#le-regiments-budget')).to_contain_text('including crews')
    expect(group.locator('#le-regiments-budget')).to_be_visible()
    group.get_by_text('How this suggestion is sized', exact=True).click()
    expect(group.locator('#le-regiments-evidence')).to_contain_text('Shared agrarian reference')
    expect(group.locator('#le-regiments-evidence')).to_contain_text('technology')
    expect(group.locator('#le-regiments-evidence')).to_be_visible()
    group.locator('#le-regiments-evidence').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'regiments-evidence.png'))
    fleet = group.locator('[data-regiment="fleet_realm_0_C1"]')
    expect(fleet.locator('[data-unit="crew"]')).to_have_attribute('step', '1')
    fleet.locator('[data-unit="crew"]').fill('1234')
    fleet.locator('[data-regiment-notes]').click()
    page.screenshot(path=str(tmp_path / 'regiments-fleet.png'))
    guard = group.locator('[data-regiment="regiment_realm_0_C1"]')
    guard.locator("[data-regiment-name]").fill("The Harbour Watch")
    guard.locator('[data-unit="cavalry"]').fill("450")
    guard.locator("[data-regiment-notes]").fill("Sworn on the charter.")
    group.locator('[data-regiment="regiment_realm_0_t3"] [data-regiment-remove]').click()
    page.locator("#le-regiments-raise").click()
    expect(rows).to_have_count(4)
    raised = rows.last
    raised.locator("[data-regiment-name]").fill("The Salt Company")
    raised.locator("[data-regiment-station]").select_option("t1")
    group.screenshot(path=str(tmp_path / "regiments-editor.png"))
    page.locator("#le-regiments-keep").click()
    page.locator("#le-regiments-status").filter(has_text="Kept as the armies of Westreach").wait_for()

    world = province_page.server.data_root / "worlds" / WORLD_ID
    lore = json.loads((world / "world_lore.json").read_text())
    west = {row["name"]: row for row in lore["regiments"] if row["realm_id"] == "realm_0"}
    assert set(west) == {"The Harbour Watch", "Westhaven Fleet", "The Salt Company"}
    assert west["The Harbour Watch"]["units"]["cavalry"] == 450 and west["The Harbour Watch"]["authored"]
    assert west["The Salt Company"]["station_name"] == "Northwick"
    assert west['Westhaven Fleet']['units']['crew'] == 1234
    assert west['Westhaven Fleet']['total'] == 1234 + west['Westhaven Fleet']['units']['marines']
    expect(rows).to_have_count(3)
    dossier = page.evaluate("fetch('/api/worlds/" + WORLD_ID + "/gazetteer/entry?id=realms:C1').then(r => r.json())")
    armies = next(row for row in dossier["sections"] if row["id"] == "armies")
    watch = next(row for row in armies["facts"] if row["label"] == "The Harbour Watch")
    assert watch["status"] == "authored" and watch["note"] == "Sworn on the charter."

    province_page.open_workspace("world", "studio")
    province_page.open_world_tool("#btn-lore-overlay")
    choice = page.locator('input[data-lore-category="regiments"]')
    choice.wait_for(state="visible")
    if not choice.is_checked():
        choice.check()
    page.locator('.lore-marker[aria-label="The Harbour Watch"]').wait_for(state="attached")
    page.locator('.lore-marker[aria-label="The Salt Company"]').wait_for(state="attached")

    province_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('lore-section-le-realm-select')
    page.locator("#le-realm-select").select_option("realm_0")
    page.get_by_label('Jump to a Lore editor section', exact=True).select_option('le-regiments')
    page.locator("#le-regiments-world").click()
    page.locator("#le-regiments-status").filter(has_text="has the world's armies again").wait_for()
    lore = json.loads((world / "world_lore.json").read_text())
    assert sorted(row["name"] for row in lore["regiments"] if row["realm_id"] == "realm_0") == [
        "Highcross Foot", "Westhaven Fleet", "Westhaven Guard"]
    reset_fleet = next(row for row in lore['regiments'] if row['id'] == 'fleet_realm_0_C1')
    assert reset_fleet['units']['crew'] == 100*reset_fleet['units']['warships'] + 30*reset_fleet['units']['transports']
