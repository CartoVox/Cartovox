"""Named specialties: a vineyard capital's wine read in the market editor and in its dossier."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture, _remove_fixture_tree
from test_provinces_flow import derive_saved_lore, open_and_divide

pytestmark = pytest.mark.e2e

WORLD_ID = "world_provinces_fixture"


@pytest.fixture
def vineyard_page(atlas_page):
    """The province fixture, its capital on warm, dry Mediterranean slopes."""
    from world.manager import rebuild_index
    path = atlas_page.server.data_root / "worlds" / WORLD_ID

    def remove():
        if path.exists():
            _remove_fixture_tree(path)
        rebuild_index()

    remove()
    try:
        _build_saved_fixture(WORLD_ID, "Province Test World", "Province fixture baseline")
        summary = json.loads((path / "world_summary.json").read_text())

        def town(row, col, score):
            return {"row": row, "col": col, "lat": 90.0 - (row + 0.5) * 7.5, "lon": -180.0 + (col + 0.5) * 7.5,
                    "suitability": score, "kind": "market town"}

        summary["towns"] = [town(7, 6, 0.6), town(17, 6, 0.5), town(7, 16, 0.9), town(17, 16, 0.4), town(12, 14, 0.3)]
        summary["names"]["cities"].update({"t1": "Northwick", "t2": "Southwick", "t3": "Highcross",
                                           "t4": "Lowcross", "t5": "Midden"})
        summary["cradles"][0].update({"biome": "Mediterranean woodland", "temp_annual_c": 17.0,
                                      "temp_warmest_c": 27.0, "precip_mm": 450.0})
        (path / "world_summary.json").write_text(json.dumps(summary))
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def test_a_vineyard_capital_is_known_for_its_named_wine(vineyard_page, tmp_path):
    page = vineyard_page.page
    derive_saved_lore(vineyard_page)
    open_and_divide(vineyard_page)
    world = vineyard_page.server.data_root / "worlds" / WORLD_ID
    lore = json.loads((world / "world_lore.json").read_text())
    market = next(row for row in lore["markets"] if row["id"] == "market_C1")
    wine = next(item for item in market["specialties"] if item["settlement"] == "C1")
    assert wine["good"] == "wine" and wine["name"] == "Westhaven red"
    assert market["famous_for"] == "Westhaven red"

    # The market editor lists what its towns are known for, and its picker
    # offers the goods under their groups.
    page.get_by_label("Jump to a Lore editor section", exact=True).select_option("le-markets")
    editor = page.locator('#le-markets [data-market="market_C1"]')
    expect(editor).to_be_visible()
    known = editor.locator(".le-market-known")
    expect(known).to_contain_text("Westhaven red")
    expect(known).to_contain_text("sun-sweet red from hot, dry hillsides")
    expect(editor.locator("[data-market-famous]")).to_have_value("Westhaven red")
    drinks = editor.locator('[data-market-add] optgroup[label="Drinks"]')
    expect(drinks.locator('option[value="mead"]')).to_have_count(1)
    expect(drinks.locator('option[value="wine"]')).to_have_count(0)   # already sold here
    page.locator("#le-markets").screenshot(path=str(tmp_path / "market-specialties.png"))

    # Westhaven's dossier says what it is known for.
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Westhaven")
    page.locator("#gazetteer-results [data-gazetteer-id='cities:C1']").click()
    article = page.locator(".gazetteer-article")
    expect(article.locator("header h3")).to_have_text("Westhaven")
    expect(article).to_contain_text("Suggested specialty")
    expect(article).to_contain_text("Westhaven red — a heavy, sun-sweet red from hot, dry hillsides")
    article.screenshot(path=str(tmp_path / "dossier-known-for.png"))
