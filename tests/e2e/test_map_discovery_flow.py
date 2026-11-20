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


def test_search_is_labelled_and_restores_focus(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    search = search_entry(page)
    label = search.locator('.ask-bar-text, span[data-i18n="Search"]').first
    assert label.is_visible()
    assert label.text_content() in ('Search', 'Ask or do anything')
    assert label.evaluate('el => el.scrollWidth <= el.clientWidth')
    assert_reachable(search)
    search.click()
    page.locator('.cmdk-input').fill('Compendium')
    assert page.locator('.cmdk-row').filter(has_text='Compendium').count() > 0
    page.locator('.cmdk-input').press('Escape')
    assert page.locator('.cmdk').is_hidden()
    assert search.evaluate('el => el === document.activeElement')
    atlas_page.open_map_library()
    field = page.locator('#map-layer-search')
    star = page.locator('#btn-favourite-map')
    assert star.inner_text() in ('☆', '★')
    assert star.bounding_box()['y'] >= page.locator('#active-map-view-title').bounding_box()['y']
    assert_reachable(star)
    field.fill('biomes')
    field.press('ControlOrMeta+k')
    page.locator('.cmdk-input').press('Escape')
    assert field.evaluate('el => el === document.activeElement')
    assert field.input_value() == 'biomes'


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


def test_search_reaches_advanced_and_atlas_choices_in_essentials(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    atlas_page.open_map_library()
    assert page.locator('#layer-bar [data-layer="style_tolkien"]').count() == 0
    search = page.locator('#map-layer-search')
    before = page.evaluate('state.activeLayer')
    search.fill('Tolkien')
    choice = page.locator('#layer-bar [data-layer="style_tolkien"]')
    assert choice.is_enabled()
    assert choice.get_attribute('tabindex') == '0'
    assert page.locator('#map-category-bar').is_hidden()
    assert page.evaluate('state.activeLayer') == before
    assert page.evaluate('atlasAppSettings.get().workspace.surface') == 'essentials'
    search.fill('Atlas plates')
    assert page.locator('#layer-bar [data-map-atlas-variant]').count() > 0
    for view in page.evaluate("state.mapCatalog.filter(v => v.group === 'atlas').map(v => ({id:v.id,available:v.available,create:!!v.create_action?.endpoint}))"):
        button = page.locator(f'#layer-bar [data-layer="{view["id"]}"]').first
        assert button.count() == 1
        assert button.is_enabled() == (view['available'] or view['create'])
    search.fill('Tolkien')
    search.press('Enter')
    page.wait_for_function("""state.activeLayer === 'style_tolkien'
      && document.querySelector('#active-map-img').complete
      && document.querySelector('#active-map-img').naturalWidth > 0
      && !state.mapDetailPending""", timeout=120000)
    page.locator('#map-discovery-reset').click()
    # Reset the search without hiding the chosen advanced map or leaving Essentials.
    assert page.locator('#layer-bar [data-layer="style_tolkien"]').get_attribute('aria-pressed') == 'true'
    assert page.evaluate('atlasAppSettings.get().workspace.surface') == 'essentials'
    # The app's reset owns these preferences too, without closing the world.
    page.locator('#btn-favourite-map').click()
    assert page.locator('#btn-favourite-map').get_attribute('aria-pressed') == 'true'
    page.evaluate('atlasAppSettings.resetAll()')
    assert page.locator('#btn-favourite-map').get_attribute('aria-pressed') == 'false'
    assert page.evaluate('state.activeLayer') == 'style_tolkien'


def test_more_tools_stays_in_sight_in_a_short_tools_menu(atlas_page):
    """A Tools menu the map has shortened (a background job's strip takes
    room from it) scrolls; its "More tools" entry stays at the foot of
    what shows rather than below it."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    page.wait_for_function("document.getElementById('app').dataset.surface === 'essentials'")
    menu = page.locator('#map-tools-menu')
    menu.locator('> summary').click()
    listing = menu.locator('> .map-dock-popover')
    listing.wait_for(state='visible')
    listing.evaluate("el => { el.style.maxHeight = '180px'; }")
    more = page.locator('[data-depth-more="tools"]')
    assert listing.evaluate('el => el.scrollHeight > el.clientHeight + 1')
    assert_reachable(more)
    assert more.evaluate('''el => {
      const shown = el.closest('.map-dock-popover').getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return box.top >= shown.top && box.bottom <= shown.bottom + 1;
    }''')
    more.click()
    page.wait_for_function("document.getElementById('app').dataset.depthOpen?.includes('tools')")
