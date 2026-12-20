"""Saved places in a collection and the way back from a map."""
from copy import deepcopy
from pathlib import Path

import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'minimum', 'desktop', reason='Minimum desktop and a wide Library')]


@pytest.fixture(params=['light', 'dark'])
def shelf(atlas_page, request):
    if atlas_page.viewport['name'] == 'desktop':
        atlas_page.page.set_viewport_size({'width': 1440, 'height': 900})
    atlas_page.set_theme(request.param)
    return atlas_page


def test_one_back_recovers_a_deep_row_and_its_details(shelf):
    page = shelf.page
    base = next(row for row in page.request.get(shelf.server.url + '/api/worlds').json()['worlds']
                if row['id'] == FIXTURE_ID)
    worlds = []
    for index in range(100):
        row = deepcopy(base)
        row.update(name=f'Islands {index:02d}', id=f'journey-{index}')
        worlds.append(row)
    worlds[0]['name'] += ' — The hundred harbours of the northern and southern archipelagos'
    worlds[35].update(id=FIXTURE_ID, version_update={
        'available': False, 'reason': 'The original map is missing.', 'made_with': 'Delta V4'})
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': worlds}))
    picture = Path(__file__).resolve().parents[2] / 'web/assets/create/plate-world.webp'
    page.route('**/api/worlds/journey-*/**', lambda route: route.fulfill(path=picture))
    shelf.reload()
    page.locator('#library-sort').select_option('name')
    cards = page.locator('#archive-grid article')
    first = cards.first
    first.locator('.card-media-open').press('End')
    expect(cards).to_have_count(100)
    cards.last.locator('.card-media-open').press('Home')
    title = first.locator('.card-title')
    assert title.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1')
    before = first.bounding_box()
    first.hover()
    assert first.bounding_box() == before
    first.locator('[data-card-more]').click()
    expect(first.locator('.card-more-menu hr + [data-ui-action="delete-world"]')).to_be_visible()
    first.locator('.card-more-menu [data-world-details]').click()
    panel = page.locator('#library-details')
    expect(panel.locator('h2')).to_have_text(worlds[0]['name'])
    panel.locator('[data-close-details]').click()
    page.locator('[data-library-layout=list]').click()
    search = page.locator('#library-search')
    search.fill('Islands')
    cards.first.locator('.card-media-open').press('End')
    card = cards.nth(35)
    card.scroll_into_view_if_needed()
    expect(card.locator('[data-ui-action=update-world-version]')).to_be_disabled()
    expect(card.locator('.card-details')).to_contain_text('The original map is missing.')
    card.locator('.card-record').click()
    for term in ['Created', 'Created with', 'Last saved', 'Last built with', 'Seed', 'Folder']:
        expect(panel.locator(f'dt:text-is("{term}") + dd')).not_to_be_empty()
    expect(panel).to_contain_text('The original map is missing.')
    panel.locator('summary').click()
    scroll = page.locator('#tab-archive > .page')
    top = scroll.evaluate('el => el.scrollTop')
    assert top > 500
    panel.locator('[data-ui-action=open-world]').click()
    page.locator('#tab-studio.active').wait_for()
    page.wait_for_function('state.activeWorldId && !state.openingWorldId')
    with page.expect_response('**/api/trash'):
        page.locator('#app-back').click()
    expect(search).to_have_value('Islands')
    expect(page.locator('#library-sort')).to_have_value('name')
    expect(page.locator('#archive-grid.is-list')).to_be_visible()
    expect(panel.locator('details[open]')).to_be_visible()
    expect(card.locator('.card-media-open')).to_be_focused()
    assert abs(top - scroll.evaluate('el => el.scrollTop')) <= 1


def test_tools_and_place_results_leave_the_world_in_view(shelf):
    page = shelf.page
    assert page.locator('.workspace-nav [data-workspace=home]').evaluate(
        'el => parseFloat(getComputedStyle(el).borderTopWidth) > 0')
    expect(page.locator('#focus-switch option:checked')).to_have_text('Focus · All')
    if page.locator('#focus-switch').is_visible():
        page.locator('#focus-switch').select_option('novelist')
        expect(page.locator('#focus-switch option:checked')).to_have_text('Novelist')
        page.locator('#focus-switch').select_option('everything')
    shelf.open_fixture_world()
    expect(page.locator('#review-open')).to_contain_text('Review world')
    page.locator('#btn-place-finder').click()
    query = page.locator('#finder-query')
    query.fill('Eastmere')
    expect(page.locator('#finder-status')).to_contain_text('named places to search', timeout=30000)
    expect(page.locator('#finder-results')).not_to_contain_text('Westhaven')
    hit = page.locator('#finder-results .finder-place').filter(has_text='Eastmere').first.locator('[data-place-action=map]')
    hit.click()
    page.locator('#finder-return').click()
    expect(query).to_have_value('Eastmere')
    expect(page.locator('#finder-results [aria-current] [data-place-action=map]')).to_be_focused()
    page.keyboard.press('Escape')
    page.evaluate('atlasAppSettings.set({appearance:{textScale:1.25}})')
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    expect(page.locator('.world-chip-name')).to_be_visible()
    expect(page.locator('.ask-bar')).to_be_visible()
    if page.viewport_size['width'] == 960:
        expect(page.locator('.ask-bar-text')).to_be_hidden()
    for rail in [False, True]:
        page.locator('#map-tools-menu > summary').click()
        menu = page.locator('.map-dock-tool-list')
        expect(menu).to_be_visible()
        expect(menu.locator('#btn-map-measure')).to_contain_text('Messen')
        assert menu.evaluate("""el => el.style.width && el.scrollWidth <= el.clientWidth + 1
          && (el.clientHeight + 2 >= el.scrollHeight || el.classList.contains('can-scroll-down'))
          && [...el.querySelectorAll('.world-task-action')].every(btn =>
            !btn.offsetWidth || btn.scrollWidth <= btn.clientWidth + 1)""")
        if rail:
            page.locator('#app-back').click()
        else:
            page.keyboard.press('Alt+ArrowLeft')
        expect(menu).to_be_hidden()
        page.locator('#tab-studio.active').wait_for()
