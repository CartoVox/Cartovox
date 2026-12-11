"""History and Chronicle edit the same saved events without a reload."""
import json

import pytest
from playwright.sync_api import expect

from compendium_helpers import open_compendium_section

pytestmark = pytest.mark.e2e


def test_shared_history_round_trip(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    # An existing world with a mapped route, and an era and event recorded
    # only in the old Compendium. The original lore remains recoverable.
    lore_file = world / "world_lore.json"
    lore = json.loads(lore_file.read_text())
    long_title = "Frost" * 30
    lore["timeline"].append({"era": "Winter ledger", "events": [
        {"id": "ice", "year": "First frost", "event": long_title, "canon_status": "author_canon"}]})
    lore_file.write_text(json.dumps(lore))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "timeline")
    history = page.locator(".compendium-history")
    history.get_by_role("button", name="Winter ledger").click()
    expect(history.get_by_role("heading", name=long_title)).to_be_visible()
    assert history.locator("h2, h3, button").evaluate_all(
        "items => items.every(el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1)")
    atlas_page.open_tab("chronicle")
    expect(page.locator("#chronicle-events")).to_contain_text(long_title)
    atlas_page.open_tab("dossier")
    history.get_by_role("button", name="Founding Era").click()
    expect(history.get_by_role("heading", name="Meridian Road opened")).to_have_count(1)

    founding = history.locator("section").filter(has=page.get_by_role("heading", name="Founding Era"))
    founding.get_by_role("button", name="Add an event").click()
    dialog = page.locator("#text-input-modal")
    dialog.get_by_label("Title", exact=True).fill("The ice bridge")
    dialog.get_by_label("Year", exact=True).fill("8")
    dialog.get_by_role("button", name="Save event").click()
    expect(founding).to_contain_text("The ice bridge")

    atlas_page.open_tab("chronicle")
    page.locator("#chronicle-events [data-chronicle-edit-event]").filter(has_text="The ice bridge").click()
    page.locator("#chronicle-connections [data-connection-edit]").click()
    expect(page.locator("#chronicle-event-year")).to_have_value("8")
    page.locator("#chronicle-event-title").fill("The ice bridge fell")
    page.locator("#chronicle-save-event").click()
    expect(page.locator("#chronicle-events")).to_contain_text("The ice bridge fell")

    atlas_page.open_tab("dossier")
    event = history.locator("article").filter(has_text="The ice bridge fell")
    expect(event).to_be_visible()
    event.get_by_role("button", name="Delete event").click()
    dialog.get_by_role("button", name="Delete event").click()
    expect(event).to_have_count(0)
    history.get_by_role("button", name="Undo", exact=True).click()
    expect(event).to_be_visible()

    founding.get_by_role("button", name="Edit this era").click()
    dialog.get_by_label("Era title").fill("Harbour years")
    dialog.get_by_role("button", name="Save era").click()
    expect(history.get_by_role("heading", name="Harbour years")).to_be_visible()
    atlas_page.open_tab("chronicle")
    atlas_page.open_chronicle_era_editor()
    expect(page.locator("#chronicle-era-title")).to_have_value("Harbour years")
    saved = json.loads((world / "historical_map.json").read_text())
    assert [era["title"] for era in saved["eras"]] == ["Harbour years", "Winter ledger"]
    road, bridge = saved["eras"][0]["events"]
    assert road["geometry"]["coordinates"] and bridge["title"] == "The ice bridge fell"

    atlas_page.open_tab("dossier")
    history.get_by_role("button", name="Add era", exact=True).click()
    dialog.get_by_label("Era title").fill("Spring thaw")
    dialog.get_by_role("button", name="Save era").click()
    expect(history.get_by_role("heading", name="Spring thaw")).to_be_visible()
    atlas_page.open_tab("chronicle")
    atlas_page.open_chronicle_era_editor()
    page.locator("#chronicle-era-title").fill("First spring")
    page.locator("#chronicle-save-era").click()
    expect(page.locator("#chronicle-status")).to_contain_text("Historical era saved")
    atlas_page.open_tab("dossier")
    spring = history.locator("section").filter(has=page.get_by_role("heading", name="First spring"))
    spring.get_by_role("button", name="Delete era").click()
    dialog.get_by_role("button", name="Delete era").click()
    expect(history.get_by_role("button", name="First spring")).to_have_count(0)
