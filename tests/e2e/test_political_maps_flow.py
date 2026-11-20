"""Authors find automatically generated political divisions in the map library."""
import json
import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import open_map_classes

from test_divisions_flow import open_political_hierarchy, open_view_menu
from test_provinces_flow import WORLD_ID, open_and_divide, province_page  # noqa: F401

pytestmark = pytest.mark.e2e


def show_layer(province_page, view_id):
    page = province_page.page
    province_page.open_map_library()
    province_page.select_map_group("life_society")
    page.locator(f'[data-layer="{view_id}"]').click()
    page.wait_for_function("""view => {
      const image = document.getElementById('active-map-img');
      return state.activeLayer === view && image.src.includes('view=' + view)
        && image.complete && image.naturalWidth > 0 && !state.mapDetailPending;
    }""", arg=view_id)
    open_map_classes(page.locator('#map-layer-legend'))


def test_states_and_counties_are_discoverable_distinct_maps(province_page, tmp_path):
    page = province_page.page
    open_and_divide(province_page)
    province_page.open_workspace("world", "studio")
    province_page.open_map_library()
    province_page.select_map_group("life_society")
    expect(page.locator('[data-layer="states"]')).to_be_enabled()
    expect(page.locator('[data-layer="counties"]')).to_be_disabled()
    counties = page.locator('[data-layer="counties"]')
    assert "provinces only" in (counties.get_attribute('data-tip') or counties.get_attribute('title'))
    listed = page.locator('#layer-bar [data-layer]').evaluate_all("nodes => nodes.map(node => node.dataset.layer)")
    index = listed.index('realms')
    assert listed[index:index + 3] == ['realms', 'states', 'counties']
    show_layer(province_page, "states")
    page.locator('.lore-route.is-provinces').first.wait_for(state='attached')
    expect(page.locator('.lore-route.is-divisions_2')).to_have_count(0)
    open_political_hierarchy(page)
    page.locator('#le-hierarchy-preset').select_option('modern')
    page.locator('#le-provinces-keep').click()
    page.locator('#le-provinces-status').filter(has_text='2 levels deep').wait_for()
    page.locator('#le-hierarchy-map').click()

    show_layer(province_page, "states")
    page.locator('.lore-marker.is-province[aria-label="State of Westhaven"]').wait_for(state='attached')
    expect(page.locator('.lore-label.is-division')).to_have_count(0)
    assert 'State of Westhaven' in page.locator('#map-layer-legend').inner_text()
    open_view_menu(page)
    page.locator('[data-political-layer="capitals"]').uncheck()
    page.keyboard.press('Escape')
    page.locator('#map-container').screenshot(path=str(tmp_path / 'states-map.png'))

    show_layer(province_page, "counties")
    page.locator('.lore-route.is-divisions_2').first.wait_for(state='attached')
    page.locator('.lore-label.is-division[aria-label="County of Westhaven"]').wait_for(state='attached')
    assert 'County of Westhaven' in page.locator('#map-layer-legend').inner_text()
    open_view_menu(page)
    expect(page.locator('[data-political-layer="capitals"]')).to_be_checked()
    expect(page.locator('[data-political-layer="divisions_2"]')).to_be_checked()
    page.keyboard.press('Escape')
    page.locator('#map-container').screenshot(path=str(tmp_path / 'counties-map.png'))
    show_layer(province_page, "states")
    open_view_menu(page)
    expect(page.locator('[data-political-layer="capitals"]')).not_to_be_checked()
    expect(page.locator('[data-political-layer="divisions_2"]')).not_to_be_checked()


def test_opening_a_world_fills_missing_states_and_counties_without_an_editor_save(province_page):
    page = province_page.page
    world = province_page.server.data_root / "worlds" / WORLD_ID
    overrides = json.loads((world / "lore_overrides.json").read_text())
    overrides.pop("provinces", None)
    (world / "lore_overrides.json").write_text(json.dumps(overrides))
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.wait_for_function("() => state.activeWorldId === 'world_provinces_fixture'")
    show_layer(province_page, "states")
    page.locator('.lore-route.is-provinces').first.wait_for(state='attached')
    expect(page.locator('.lore-route.is-divisions_2')).to_have_count(0)
    show_layer(province_page, "counties")
    page.locator('.lore-route.is-divisions_2').first.wait_for(state='attached')
    assert "County" in page.locator('#map-layer-legend').inner_text()
    saved = {name: (world / name).read_bytes() for name in
             ("provinces.json", "provinces.npz", "divisions.json", "divisions.npz")}
    # Repeat the actual world-open API call, then switch maps again. Ownership
    # remains byte-for-byte the same, rather than being regenerated on reads.
    response = page.evaluate(f"fetch('/api/worlds/{WORLD_ID}').then(r => r.json())")
    assert response["id"] == WORLD_ID
    show_layer(province_page, "states")
    show_layer(province_page, "counties")
    assert all((world / name).read_bytes() == data for name, data in saved.items())


def test_a_realm_name_steps_off_a_town_symbol(province_page):
    """A realm's name printed over a town's symbol moves to a clear line
    beside its land (world-exploration.js declutterProvinceNames)."""
    page = province_page.page
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("() => state.activeWorldId === 'world_provinces_fixture'")
    province_page.wait_for_map_ready()
    show_layer(province_page, "realms")
    page.locator(".lore-label.is-realm:not(.is-crowded)").first.wait_for(state="attached")
    # A town set down exactly where the first realm's name stands.
    town = page.evaluate("""() => {
      const label = document.querySelector('.lore-label.is-realm:not(.is-crowded)');
      const town = state.loreMapData.features.find(row => ['settlements', 'capitals'].includes(row.category));
      town.lat = Number(label.dataset.lat);
      town.lon = Number(label.dataset.lon);
      renderLoreOverlay();
      return { town: town.id, realm: label.dataset.loreFeature };
    }""")
    page.wait_for_function("""({ town, realm }) => {
      const label = document.querySelector(`.lore-label[data-lore-feature="${realm}"]`);
      const ring = document.querySelector(`.lore-marker[data-lore-feature="${town}"] .lore-marker-ring`);
      if (!label?.dataset.nameStep || !ring) return false;
      const a = label.getBoundingClientRect();
      const b = ring.getBoundingClientRect();
      return !(a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top);
    }""", arg=town)
