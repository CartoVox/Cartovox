"""D-1: an Azgaar world's faiths and peoples filled on the map, its markers as
landmarks with their notes, and its faith and people as dossiers.

The Meridian fixture stands in for a world built from an FMG export: its
recipe carries what `world.azgaar_geometry` reads from one (placed rings,
markers, religions and cultures), and its lore what the build makes of them
(`world.imported_structure`).
"""
import json

import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture, _remove_fixture_tree
from test_divisions_flow import open_view_menu

pytestmark = pytest.mark.e2e

WORLD_ID = "world_azgaar_fixture"

DRAWN = {
    "source": "azgaar", "world_name": "Ardenne",
    "cultures": [{"name": "Angshire", "type": "Naval", "language": "English",
                  "realms": ["Westreach", "Eastmark"], "lon": -100.0, "lat": 5.0}],
    "religions": [{"name": "Church of the Tide", "type": "Organized", "form": "Monotheism",
                   "deity": "Maren", "culture": "Angshire", "realms": ["Westreach"],
                   "held": {"Westreach": 0.9}, "lon": -120.0, "lat": 5.0}],
    "religion_areas": [{"name": "Church of the Tide", "colour": "#7a6ad8",
                        "points": [[-150, -30], [-90, -30], [-90, 30], [-150, 30]]}],
    "culture_areas": [{"name": "Angshire", "colour": "#c49a55",
                       "points": [[-160, -40], [-40, -40], [-40, 40], [-160, 40]]}],
    "markers": [{"name": "Mount Ember", "type": "volcanoes", "icon": "🌋",
                 "note": "Smokes every spring.", "lon": -110.0, "lat": 12.0}],
}


@pytest.fixture
def azgaar_page(atlas_page):
    from world import imported_structure
    from world.manager import rebuild_index
    path = atlas_page.server.data_root / "worlds" / WORLD_ID

    def remove():
        if path.exists():
            _remove_fixture_tree(path)
        rebuild_index()

    remove()
    try:
        _build_saved_fixture(WORLD_ID, "Azgaar Test World", "Azgaar fixture baseline")
        (path / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": DRAWN}))
        lore = json.loads((path / "world_lore.json").read_text())
        imported_structure.apply_religions(lore, str(path))
        imported_structure.apply_cultures(lore, str(path))
        (path / "world_lore.json").write_text(json.dumps(lore))
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def test_faiths_and_peoples_are_filled_and_markers_are_landmarks(azgaar_page, tmp_path):
    page = azgaar_page.page
    page.get_by_role("button", name="Open Azgaar Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Azgaar Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    azgaar_page.open_workspace("world", "studio")
    page.evaluate("selectMapView('relief')")
    open_view_menu(page)

    # Religions and cultures are offered with the borders, as filled layers.
    religions = page.locator('[data-political-layer="religions"]')
    expect(religions.locator("xpath=..")).to_contain_text("Religions")
    expect(religions.locator("xpath=..").locator("i.is-area")).to_have_count(1)
    religions.check()
    page.locator('[data-political-layer="cultures"]').check()
    # Drawn through the sheet's projection once the sheet has its size.
    page.wait_for_function("""() => [...document.querySelectorAll('.lore-area')]
      .filter(path => (path.getAttribute('d') || '').length > 0).length === 2""", timeout=15000)
    drawn = page.evaluate("""() => [...document.querySelectorAll('.lore-area')].map(path => ({
        category: path.classList.contains('is-religions') ? 'religions' : 'cultures',
        tint: path.style.getPropertyValue('--tint'),
        points: ((path.getAttribute('d') || '').match(/[ML]/g) || []).length,
        area: (() => { const box = path.getBBox(); return box.width * box.height; })()}))""")
    assert {row["category"] for row in drawn} == {"religions", "cultures"}
    tide = next(row for row in drawn if row["category"] == "religions")
    people = next(row for row in drawn if row["category"] == "cultures")
    assert tide["tint"] == "#7a6ad8" and tide["points"] == 4 and tide["area"] > 0
    # The people's ground is larger than the faith's, as drawn.
    assert people["area"] > tide["area"]
    expect(page.locator(".lore-label.is-religion")).to_contain_text("Church of the Tide")
    page.locator("#map-container").screenshot(path=str(tmp_path / "azgaar-faiths-and-peoples.png"))

    # The marker is an author landmark carrying the note written for it.
    marker = page.locator('.lore-marker[data-lore-feature="imported_marker_1"]')
    marker.wait_for(state="attached")
    marker.dispatch_event("dblclick")
    card = page.locator("#lore-feature-card")
    expect(card).to_contain_text("Mount Ember")
    expect(card).to_contain_text("Smokes every spring.")

    # The faith and the people open as dossiers.
    dossiers = page.evaluate("""async id => {
      const read = async entry => (await fetch(`/api/worlds/${id}/gazetteer/entry?id=${entry}`)).json();
      return {faith: await read('religions:religion_imported_1'),
              people: await read('cultures:culture_imported_1')};
    }""", WORLD_ID)
    assert dossiers["faith"]["name"] == "Church of the Tide"
    assert dossiers["people"]["name"] == "Angshire"
    assert {row["name"] for row in dossiers["people"]["related"]} >= {"Westreach", "Eastmark"}
