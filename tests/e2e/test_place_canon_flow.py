"""Writing about a town from the map: the drawer the lore card opens, kept as canon and taken back."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_town_is_written_about_without_leaving_the_map(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-lore-overlay")
    marker = page.locator('.lore-marker[aria-label="Westhaven"]')
    marker.wait_for(state="attached")
    marker.dispatch_event("dblclick")
    card = page.locator("#lore-feature-card")
    # Write lore sits in the place-action row the card shares with the cell
    # inspector and the dossier.
    card.locator(".place-actions").get_by_role("button", name="Write lore", exact=True).click()
    drawer = page.locator("#place-canon-drawer")
    expect(drawer).to_be_visible()
    expect(drawer).to_contain_text("Write about this town")
    drawer.locator('[data-canon-field="summary"]').fill("A harbour that smells of tar and salt.")
    drawer.locator('[data-canon-field="trouble"]').fill("The quay is sinking.")
    drawer.screenshot(path=str(tmp_path / "place-canon.png"))
    drawer.locator("[data-canon-keep]").click()
    expect(page.locator("#place-canon-status")).to_contain_text("Kept.")
    world = atlas_page.server.world_dir
    overrides = json.loads((world / "lore_overrides.json").read_text())
    assert overrides["settlements"]["C1"] == {"summary": "A harbour that smells of tar and salt.",
                                              "trouble": "The quay is sinking."}
    dossier = page.evaluate("fetch('/api/worlds/world_professionalization/gazetteer/entry?id=cities:C1').then(r => r.json())")
    written = next(row for row in dossier["sections"] if row["id"] == "written")
    assert any(fact["value"] == "The quay is sinking." for fact in written["facts"])
    # Emptying every box takes the description back.
    drawer.locator('[data-canon-field="summary"]').fill("")
    drawer.locator('[data-canon-field="trouble"]').fill("")
    drawer.locator("[data-canon-keep]").click()
    expect(page.locator("#place-canon-status")).to_contain_text("Kept.")
    assert "C1" not in json.loads((world / "lore_overrides.json").read_text()).get("settlements", {})
    drawer.locator("[data-canon-close]").click()
    expect(drawer).to_be_hidden()


@pytest.mark.viewports('laptop', 'minimum', reason='the drawer beside the map at both desktop sizes')
def test_words_not_kept_yet_survive_escape_and_a_reload(atlas_page):
    page = atlas_page.page

    def write_lore():
        atlas_page.open_fixture_world()
        page.evaluate("""() => { switchTab('studio'); }""")
        atlas_page.open_world_tool("#btn-lore-overlay")
        marker = page.locator('.lore-marker[aria-label="Westhaven"]')
        marker.wait_for(state="attached")
        marker.dispatch_event("dblclick")
        page.locator("#lore-feature-card .place-actions").get_by_role(
            "button", name="Write lore", exact=True).click()

    write_lore()
    drawer, box = page.locator("#place-canon-drawer"), page.locator('[data-canon-field="summary"]')
    # The head is as tall as the place's name in it.
    assert drawer.locator('.explorer-panel-head').evaluate("el => el.scrollHeight <= el.clientHeight + 1")
    box.fill("A harbour that smells of tar.")
    expect(page.locator("#place-canon-status")).to_have_text("Not saved yet.")
    box.press("Escape")
    expect(drawer).to_be_hidden()
    page.reload()
    write_lore()
    expect(box).to_have_value("A harbour that smells of tar.")
    expect(page.locator("#place-canon-status")).to_have_text("Not saved yet.")
    drawer.locator("[data-canon-keep]").click()
    expect(page.locator("#place-canon-status")).to_contain_text("Kept.")
    assert page.evaluate("localStorage.getItem('cartovox:place-notes-unkept')") is None
