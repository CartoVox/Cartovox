"""Present player view fills the window: the players' map is the screen.

The shell's section bar sits in its second grid column. Left showing while
presenting, it took that column and squeezed the whole player view into a
strip at the left edge with the map a thumbnail, at every desktop size.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_player_view_fills_the_window(atlas_page, viewport):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='attached')
    # At the minimum window the desk is a drawer over the stage: close it first.
    close = page.locator('#campaign-desk-close')
    if close.is_visible():
        close.click()
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('.context-nav-row')).to_be_hidden()
    expect(page.locator('#campaign-exit-present')).to_be_visible()
    width = viewport['width']
    stage = page.locator('#tab-campaign').bounding_box()
    board = page.locator('#campaign-map').bounding_box()
    assert stage['width'] >= width * .9, stage
    assert board['width'] >= width * .85, board
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    expect(page.locator('.context-nav-row')).to_be_visible()


def _overlap(a, b):
    return (a['x'] < b['x'] + b['width'] and b['x'] < a['x'] + a['width']
            and a['y'] < b['y'] + b['height'] and b['y'] < a['y'] + a['height'])


def _hit(page, selector, within=None):
    """Whether a click at the element's centre lands in it (or in `within`), not on something over it."""
    return page.locator(selector).evaluate("""(node, within) => {
      const box = node.getBoundingClientRect();
      const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      const host = within ? document.querySelector(within) : node;
      return Boolean(top && host.contains(top));
    }""", within)


def test_the_open_desk_leaves_the_map_and_present_usable(atlas_page):
    """The desk open beside the map, never over it, at every desktop size.

    Below 1100 px it lay over the atlas's left side as a drawer, so at the
    960 x 640 minimum a GM had to close it to place or drag a token or to
    press Present player view. Presenting, the app's carried Back sat over
    the title's first letter.
    """
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    desk = page.locator('#campaign-workspace > .campaign-author-tools')
    expect(desk).to_be_visible()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    assert not _overlap(desk.bounding_box(), layer.bounding_box())
    assert _hit(page, '#campaign-table-layer', '#campaign-map')
    present = page.locator('#campaign-present')
    present.scroll_into_view_if_needed()
    assert not _overlap(desk.bounding_box(), present.bounding_box())
    assert _hit(page, '#campaign-present')
    assert page.locator('#campaign-map').bounding_box()['width'] >= 400

    present.click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    back = page.locator('#app-back')
    if back.is_visible():
        assert not _overlap(back.bounding_box(), page.locator('#campaign-title').bounding_box())
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")


def test_the_play_and_share_switch_stays_under_the_pointer(atlas_page):
    """Each choice brings its own rows of buttons. With the group centred
    against the title, choosing Play moved Share up from where it was seen."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    share = page.locator('#campaign-share-tab')
    tops = []
    for name in ('prepare', 'play', 'share', 'prepare'):
        page.locator(f'#campaign-{name}-tab').click()
        expect(page.locator(f'#campaign-{name}-tab')).to_have_attribute('aria-selected', 'true')
        tops.append(round(share.bounding_box()['y']))
    assert len(set(tops)) == 1, tops


@pytest.mark.viewports("desktop", reason="one count, the same at every size")
def test_the_count_of_unknown_places_is_grouped(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    page.evaluate("""() => {
      const place = state.loreMapData.features.find(feature => feature.name);
      state.loreMapData.features = Array.from({length: 2500}, (_row, index) => ({...place, id: 'many-' + index}));
      document.getElementById('campaign-player-map').dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    expect(page.locator('#campaign-map-unknown')).to_contain_text('2,500 of 2,500')
