"""Search and saved layer shortcuts stay visible and use real map selection."""
import pytest
from e2e.browser_helpers import search_entry

pytestmark = pytest.mark.e2e


def assert_reachable(control):
    assert control.is_visible()
    assert control.evaluate('''el => {
      const r = el.getBoundingClientRect();
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight
        && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
    }'''), f'{control} is clipped or covered'


def test_layer_search_favourites_and_recent_survive_reload(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme('light')
    page.evaluate("atlasAppSettings.set({appearance:{density:'compact',textScale:1.25}})")
    atlas_page.open_map_library()
    favourite = page.locator('#btn-favourite-map')
    favourite.click()
    assert favourite.get_attribute('aria-pressed') == 'true'
    search = page.get_by_role('searchbox', name='Search map layers', exact=True)
    for control in [favourite, search, page.locator('#map-list-favourites'), page.locator('#map-list-recent')]:
        assert_reachable(control)
    before = page.evaluate('({id:state.activeLayer, count:state.mapCatalog.length, src:document.querySelector("#active-map-img").src})')
    search.fill('no-such-map-layer')
    assert page.locator('#layer-bar .layer-btn').count() == 0
    assert 'No matching layers' in page.locator('#map-discovery-status').inner_text()
    assert page.evaluate('({id:state.activeLayer, count:state.mapCatalog.length, src:document.querySelector("#active-map-img").src})') == before

    # Search crosses into another category, without a category click first.
    search.fill('biomes')
    search.press('Enter')
    page.wait_for_function("state.activeLayer === 'biomes' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    assert favourite.get_attribute('aria-pressed') == 'false'
    page.locator('#map-discovery-reset').click()
    page.locator('#map-list-favourites').click()
    assert page.locator('#layer-bar .layer-btn').count() == 1
    page.locator('#layer-bar [data-layer="relief"]').click()
    page.wait_for_function("state.activeLayer === 'relief' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    page.locator('#map-list-recent').click()
    assert page.locator('#layer-bar .layer-btn').first.get_attribute('data-layer') == 'relief'
    assert page.locator('#layer-bar [data-layer="biomes"]').count() == 1
    page.screenshot(path=str(tmp_path / 'map-discovery.png'))

    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    page.locator('#map-list-favourites').click()
    assert page.locator('#layer-bar [data-layer="relief"]').count() == 1
    page.locator('#btn-favourite-map').click()
    assert page.locator('#layer-bar .layer-btn').count() == 0
    assert 'No favourite layers' in page.locator('#map-discovery-status').inner_text()
    assert page.evaluate('state.activeLayer') == 'relief'
    # Escape resets the local filter before it closes the drawer.
    search.press('Escape')
    assert page.locator('#map-list-all').get_attribute('aria-pressed') == 'true'
    assert page.locator('#layer-bar [data-layer="relief"]').count() == 1


