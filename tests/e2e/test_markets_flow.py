"""Markets: a realm's market given a good, relieved of another and made famous in the lore editor, then read back."""
import json

import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, derive_saved_lore, open_and_divide, province_page  # noqa: F401 (the fixture)
from test_write_flow import _open_lore_editor

pytestmark = pytest.mark.e2e


def test_a_market_is_made_famous(province_page, tmp_path):
    page = province_page.page
    derive_saved_lore(province_page)
    open_and_divide(province_page)
    page.get_by_label("Jump to a Lore editor section", exact=True).select_option("le-markets")
    group = page.locator("#le-markets")
    expect(group).to_be_visible()
    market = group.locator('[data-market="market_C1"]')
    expect(market).to_be_visible()
    expect(market.locator("legend")).to_have_text("Potential goods")
    market.get_by_text("Evidence and assumptions", exact=True).click()
    expect(market.locator("details", has_text="Evidence and assumptions")).to_contain_text("shipments are not measured")
    first = market.locator("[data-good]").first
    struck = first.get_attribute("data-good")
    first.locator("[data-good-remove]").click()
    market.locator("[data-market-add]").select_option("spices")
    expect(market.locator('[data-good="spices"]')).to_be_visible()
    market.locator("[data-market-famous]").fill("The pepper fair")
    market.locator("[data-market-notes]").fill("Tariffs are paid at the quay.")
    group.screenshot(path=str(tmp_path / "markets-editor.png"))
    page.locator("#le-markets-keep").click()
    page.locator("#le-markets-status").filter(has_text="Kept as the markets of Westreach").wait_for()

    world = province_page.server.data_root / "worlds" / WORLD_ID
    lore = json.loads((world / "world_lore.json").read_text())
    row = next(item for item in lore["markets"] if item["id"] == "market_C1")
    assert "spices" in row["supply"] and struck not in row["supply"] and row["famous_for"] == "The pepper fair"
    dossier = page.evaluate("fetch('/api/worlds/" + WORLD_ID + "/gazetteer/entry?id=cities:C1').then(r => r.json())")
    facts = {item["label"]: item for item in next(part for part in dossier["sections"] if part["id"] == "market")["facts"]}
    assert facts["Famous for"]["value"] == "The pepper fair" and "spices" in facts["Potential goods"]["value"]
    assert facts["Potential goods"]["status"] == "modelled"
    assert facts["Famous for"]["status"] == "authored"
    assert facts["Author-added goods"]["status"] == "authored"

    province_page.open_workspace("world", "studio")
    province_page.open_world_tool("#btn-lore-overlay")
    choice = page.locator('input[data-lore-category="markets"]')
    choice.wait_for(state="visible")
    if not choice.is_checked():
        choice.check()
    page.locator('.lore-marker[aria-label="Market of Westhaven"]').wait_for(state="attached")

    province_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    page.get_by_label("Jump to a Lore editor section", exact=True).select_option("lore-section-le-realm-select")
    page.locator("#le-realm-select").select_option("realm_0")
    page.get_by_label("Jump to a Lore editor section", exact=True).select_option("le-markets")
    page.locator("#le-markets-world").click()
    page.locator("#le-markets-status").filter(has_text="has the world's markets again").wait_for()
    lore = json.loads((world / "world_lore.json").read_text())
    row = next(item for item in lore["markets"] if item["id"] == "market_C1")
    assert "spices" not in row["supply"] and struck in row["supply"]
