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
