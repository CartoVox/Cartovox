"""The Map layers window leads with its categories and maps; search waits
behind a button in its header and Favourites are a category of their own
(owner, 20 Dec). Choosing never changes the map until a map is picked."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def assert_reachable(control):
    assert control.is_visible()
    assert control.evaluate('''el => {
      const r = el.getBoundingClientRect();
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight
        && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
    }'''), f'{control} is clipped or covered'


def follows(page, first, second):
    """Whether `second` comes after `first` in the window's reading order."""
    return page.evaluate('''([a, b]) => Boolean(document.querySelector(a)
      .compareDocumentPosition(document.querySelector(b)) & Node.DOCUMENT_POSITION_FOLLOWING)''',
                         [first, second])


def test_layers_lead_search_opens_from_its_button_and_favourites_are_a_category(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme('light')
    page.evaluate("atlasAppSettings.set({appearance:{density:'compact',textScale:1.25}})")
    atlas_page.open_map_library()
    search = page.locator('#map-layer-search')
    opener = page.get_by_role('button', name='Search map layers', exact=True)
    # Nothing stands between the header and the categories: no search
    # field, no All/Favourites/Recent row, no All layers/Help me choose.
    expect(search).to_be_hidden()
    for gone in ('#map-list-all', '#map-list-favourites', '#map-list-recent', '#map-all-layers'):
        assert page.locator(gone).count() == 0
    assert_reachable(page.locator('#map-category-bar .map-category-btn').first)
    # The maps follow straight on (a short window scrolls to them).
    first = page.locator('#layer-bar .layer-btn').first
    first.scroll_into_view_if_needed()
    assert_reachable(first)
    page.locator('#generated-map-library').evaluate("el => el.scrollTo({top: 0, behavior: 'instant'})")
    # Related maps, Compare with and Help me choose come after the list.
    for later in ('#active-map-related', '#map-compare-row', '#map-tasks', '.map-evidence-toolbar'):
        assert follows(page, '#generated-map-library .layer-strip', later), later
    assert page.locator('#map-tasks').evaluate('el => el.open') is False

    favourite = page.locator('#btn-favourite-map')
    for control in (favourite, opener):
        assert_reachable(control)
    favourite.click()
    assert favourite.get_attribute('aria-pressed') == 'true'

    before = page.evaluate('({id:state.activeLayer, count:state.mapCatalog.length, src:document.querySelector("#active-map-img").src})')
    opener.click()
    expect(opener).to_have_attribute('aria-expanded', 'true')
    expect(search).to_be_focused()
    assert_reachable(search)
    search.fill('no-such-map-layer')
    assert page.locator('#layer-bar .layer-btn').count() == 0
    expect(page.locator('#map-category-bar')).to_be_hidden()
    assert 'No matching layers' in page.locator('#map-discovery-status').inner_text()
    assert page.evaluate('({id:state.activeLayer, count:state.mapCatalog.length, src:document.querySelector("#active-map-img").src})') == before

    # Search crosses into another category, without a category click first.
    search.fill('biomes')
    search.press('Enter')
    page.wait_for_function("state.activeLayer === 'biomes' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    assert favourite.get_attribute('aria-pressed') == 'false'
    # Escape empties the field, then folds it back to its button.
    search.press('Escape')
    expect(search).to_have_value('')
    expect(search).to_be_visible()
    search.press('Escape')
    expect(search).to_be_hidden()
    expect(opener).to_be_focused()
    expect(page.locator('#generated-map-library')).to_be_visible()

    # Favourites are a category of their own, beside the others.
    tab = page.locator('#map-category-bar [data-map-list="favourites"]')
    expect(tab).to_have_attribute('aria-selected', 'false')
    tab.click()
    expect(tab).to_have_attribute('aria-selected', 'true')
    expect(page.locator('#layer-bar .layer-btn')).to_have_count(1)
    page.locator('#layer-bar [data-layer="relief"]').click()
    page.wait_for_function("state.activeLayer === 'relief' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    page.screenshot(path=str(tmp_path / 'map-discovery.png'))

    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    tab.click()
    assert page.locator('#layer-bar [data-layer="relief"]').count() == 1
    page.locator('#btn-favourite-map').click()
    assert page.locator('#layer-bar .layer-btn').count() == 0
    assert 'No favourite layers' in page.locator('#map-discovery-status').inner_text()
    assert page.evaluate('state.activeLayer') == 'relief'
    # Another category leaves the emptied Favourites, which then goes.
    page.locator('#map-category-bar [data-map-group]').first.click()
    expect(tab).to_have_count(0)
    expect(page.locator('#map-discovery-status')).to_be_hidden()
    assert page.locator('#layer-bar .layer-btn').count() > 1

    # From the keyboard: Ctrl+F (Cmd+F on a Mac) or / inside the window.
    page.locator('#map-category-bar [aria-selected="true"]').focus()
    page.keyboard.press('Control+f')
    expect(search).to_be_focused()
    page.keyboard.press('Escape')
    expect(search).to_be_hidden()
    page.keyboard.press('/')
    expect(search).to_be_focused()
