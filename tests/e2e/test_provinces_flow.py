"""Provinces: a world divided in the lore editor, a province named as canon, and its name read back from the dossier and the map."""
import json

import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture, _remove_fixture_tree
from test_write_flow import _open_lore_editor

pytestmark = pytest.mark.e2e

WORLD_ID = "world_provinces_fixture"


@pytest.fixture
def province_page(atlas_page):
    """The Meridian fixture with five more towns in Westreach, as its own world."""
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
        (path / "world_summary.json").write_text(json.dumps(summary))
        # These editor journeys exercise an author's deliberate states-only
        # choice before changing depth. Automatic defaults have their own flow.
        overrides = json.loads((path / "lore_overrides.json").read_text())
        overrides["provinces"] = {"depth": 1}
        (path / "lore_overrides.json").write_text(json.dumps(overrides))
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def derive_saved_lore(atlas_page):
    """Give the fixture world the markets and armies a built world carries.

    The fixture writes its lore directly, without them. Opening the world
    divides it but derives nothing else, so run the derivation a build and
    every lore save end with, before the journey opens the world."""
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    from world.document_lock import document_lock
    from world.lore_override import reapply_to_world
    with document_lock(str(world)):
        # The library entry takes the lore's world name; keep the fixture's.
        generated_path = world / "world_lore.generated.json"
        generated = json.loads(generated_path.read_text())
        generated["world_name"] = "Province Test World"
        generated_path.write_text(json.dumps(generated))
        reapply_to_world(str(world))
    return world


def open_and_divide(province_page):
    """Open the automatically divided province world in the lore editor."""
    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow[data-active-revision='r0001']").wait_for(state="attached")
    province_page.wait_for_map_ready()
    province_page.open_workspace("write", "dossier")
    _open_lore_editor(page)
    sections = page.get_by_label("Jump to a Lore editor section", exact=True)
    sections.select_option("lore-section-le-realm-select")
    # The lore editor fills its realms once the world's lore is in.
    page.locator("#le-realm-select").select_option("realm_0")
    sections.select_option("le-provinces")
    expect(page.locator("#le-provinces")).to_be_visible()
    keep = page.locator("#le-provinces-keep")
    expect(page.locator("#le-provinces .le-province")).to_have_count(2)
    expect(keep).to_have_text("Keep these provinces")


def test_a_world_is_divided_and_a_province_named(province_page, tmp_path):
    page = province_page.page
    open_and_divide(province_page)
    group = page.locator("#le-provinces")
    keep = page.locator("#le-provinces-keep")
    expect(page.locator("#le-provinces .le-province")).to_have_count(2)
    page.locator('[data-province-name="province_C1"]').fill("The Harbour Shire")
    page.locator('[data-province-description="province_C1"]').fill("Where the charter was signed.")
    expect(keep).to_be_enabled()
    group.screenshot(path=str(tmp_path / "provinces-editor.png"))
    keep.click()
    page.locator("#le-provinces-status").filter(has_text="Kept as the provinces of Westreach").wait_for()
    expect(group).to_contain_text("yours")

    world = province_page.server.data_root / "worlds" / WORLD_ID
    lore = json.loads((world / "world_lore.json").read_text())
    harbour = next(row for row in lore["provinces"] if row["id"] == "province_C1")
    assert harbour["name"] == "The Harbour Shire" and harbour["authored"] is True
    dossier = page.evaluate(f"fetch('/api/worlds/{WORLD_ID}/gazetteer/entry?id=realms:C1').then(r => r.json())")
    section = next(row for row in dossier["sections"] if row["id"] == "provinces")
    assert section["facts"][0]["label"] == "The Harbour Shire" and section["facts"][0]["status"] == "authored"

    province_page.open_workspace("world", "studio")
    province_page.open_world_tool("#btn-lore-overlay")
    choice = page.locator('input[data-lore-category="provinces"]')
    choice.wait_for(state="visible")
    if not choice.is_checked():
        choice.check()
    page.locator('.lore-marker.is-province[aria-label="The Harbour Shire"]').wait_for(state="attached")
    assert page.locator(".lore-route.is-provinces").count() >= 1


def test_unkept_provinces_armies_and_markets_survive_another_realm_and_a_reload(province_page):
    """Rows are redrawn whole for another realm: what was typed in them, a
    raised regiment and a struck good were lost without a word."""
    page = province_page.page
    province_page.failures.ignore_navigation_aborts = True
    derive_saved_lore(province_page)
    open_and_divide(province_page)
    sections = page.get_by_label("Jump to a Lore editor section", exact=True)

    def realm(value):
        page.evaluate("""value => { const select = document.getElementById('le-realm-select');
          select.value = value; select.dispatchEvent(new Event('change', {bubbles: true})); }""", value)

    name = page.locator('[data-province-name="province_C1"]')
    name.fill("The Harbour Shire")
    page.locator('#le-hierarchy-name-1').fill("Shire")
    sections.select_option("le-regiments")
    before = page.locator('.le-regiment').count()
    page.locator('#le-regiments-raise').click()
    raised = page.locator('.le-regiment').last
    raised.locator('[data-regiment-name]').fill("The Lantern Watch")
    sections.select_option("le-markets")
    market = page.locator('#le-markets-rows [data-market]').first
    goods = market.locator('[data-good]').count()
    market.locator('[data-market-famous]').fill("Lantern oil")
    if goods:
        market.locator('[data-good-remove]').first.click()

    def kept():
        expect(name).to_have_value("The Harbour Shire")
        expect(page.locator('#le-hierarchy-name-1')).to_have_value("Shire")
        expect(page.locator('#le-provinces-keep')).to_be_enabled()
        expect(page.locator('.le-regiment')).to_have_count(before + 1)
        expect(raised.locator('[data-regiment-name]')).to_have_value("The Lantern Watch")
        expect(page.locator('#le-regiments-keep')).to_be_enabled()
        expect(market.locator('[data-market-famous]')).to_have_value("Lantern oil")
        expect(market.locator('[data-good]')).to_have_count(max(0, goods - 1))
        expect(page.locator('#le-markets-keep')).to_be_enabled()

    realm("realm_1")
    expect(name).to_have_count(0)
    realm("realm_0")
    kept()

    province_page.reload()
    open_and_divide(province_page)
    kept()

    sections.select_option("le-regiments")
    page.locator('#le-regiments-keep').click()
    page.locator('#le-regiments-status').filter(has_text="Kept as the armies of Westreach").wait_for()
    # A save in one list redraws the others and leaves their drafts.
    expect(name).to_have_value("The Harbour Shire")
    sections.select_option("le-provinces")
    page.locator('#le-provinces-keep').click()
    page.locator('#le-provinces-status').filter(has_text="Kept as the provinces of Westreach").wait_for()
    realm("realm_1")
    realm("realm_0")
    expect(name).to_have_value("The Harbour Shire")
    expect(page.locator('#le-provinces-keep')).to_be_disabled()
    expect(page.locator('#le-regiments-keep')).to_be_disabled()
    expect(page.locator('.le-regiment')).to_have_count(before + 1)
    expect(page.locator('#le-markets-keep')).to_be_enabled()
