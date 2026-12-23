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
    for path in ('card-picture?*', 'cover?*', 'file/**'):
        page.route('**/api/worlds/journey-*/' + path, lambda route: route.fulfill(path=picture))
    warm = f'{shelf.server.url}/api/worlds/{FIXTURE_ID}/maps?part=warm'
    page.route('**/api/worlds/journey-*/maps?part=warm',
               lambda route: route.fulfill(response=route.fetch(url=warm)))
    shelf.reload()
    page.locator('#library-sort').select_option('name')
    cards = page.locator('#archive-grid article')
    first = cards.first
    first.locator('.card-media-open').press('End')
    expect(cards).to_have_count(100)
    cards.last.locator('.card-media-open').press('Home')
    title = first.locator('.card-title')
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    expect(page.locator(".sheet-meta")).to_have_text("100 Welten")
    page.evaluate("window.__atlasInterfaceLanguage.set('en')")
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
        if rail:
            # Exercise a wider set of font metrics on Linux too.
            page.add_style_tag(content='#map-tools-menu .world-task-action { letter-spacing: .075em }')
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


@pytest.mark.viewports('minimum', 'desktop', reason='Cancel remains reachable above the fold')
def test_library_review_previews_the_update_and_enter_cancels(atlas_page):
    page = atlas_page.page
    preview = page.locator('#archive-grid article').first
    preview.locator('[data-card-more]').click()
    review = preview.get_by_role('menuitem', name='Review update', exact=True)
    with page.expect_response('**/version-update') as planned:
        review.click()
    assert planned.value.request.post_data_json == {'preview': True}
    modal = page.locator('#text-input-modal')
    expect(modal.locator('.modal-foot').get_by_role('button', name='Cancel')).to_be_focused()
    expect(modal.locator('details')).not_to_have_attribute('open', '')
    expect(modal.locator('summary')).to_have_text('Technical changes')
    expect(modal.locator('.modal-foot .btn-primary')).to_be_in_viewport(ratio=1)
    page.keyboard.press('Enter')
    expect(modal).to_be_hidden()
    expect(page.locator('#library-version-updates')).to_be_hidden()


def test_imported_world_name_and_switcher_actions_wrap_at_large_type(atlas_page):
    page = atlas_page.page
    page.set_viewport_size(dict(width=960, height=640) if atlas_page.viewport["name"] == "minimum"
                           else dict(width=1440, height=900))
    data = page.request.get(atlas_page.server.url + '/api/worlds').json()
    name = "The Drowned Principalities of the Long Southern Reach (Imported)"
    next(w for w in data['worlds'] if w['id'] == FIXTURE_ID)['name'] = name
    page.route('**/api/worlds', lambda route: route.fulfill(json=data))
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
    title = page.locator(".world-chip-name")
    expect(title).to_have_text(name)
    page.evaluate("document.fonts.ready")
    assert title.evaluate("""e => {
        const rect = el => el.getBoundingClientRect();
        const row = e.closest('.context-nav-row');
        return e.scrollWidth <= e.clientWidth + 1 && rect(e).bottom <= rect(row).bottom
          && rect(row).bottom <= rect(document.querySelector('#main-content')).top + 1
          && rect(row.querySelector('.nav-tabs')).right <= rect(row.querySelector('.ask-bar')).left + 1;
    }""")
    page.locator(".world-chip-button").click()
    menu = page.locator(".world-chip-menu")
    expect(menu).to_contain_text(name)
    assert menu.evaluate("""e => e.scrollWidth <= e.clientWidth + 1 &&
        [...e.querySelectorAll('strong, small, .btn')].every(el =>
          el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1)""")
    page.keyboard.press("Escape")
    expect(page.locator(".world-chip-button")).to_be_focused()


def test_a_world_with_a_damaged_file_is_named_and_keeps_its_undo_history(shelf):
    # Its card was gone without a word, and the shelf dropped its undo
    # history as it does a deleted world's.
    page = shelf.page
    folder = shelf.server.data_root / 'worlds' / 'damaged-0001'
    folder.mkdir(parents=True)
    (folder / 'world.json').write_text('{"id": "damaged-0001", "na', encoding='utf-8')
    try:
        page.evaluate("""async () => {
          for (const world of ['damaged-0001', 'gone-0002'])
            await AtlasPersistentUndo.store().keep(world, {scope: 'world', world, base: '1'}, {undo: [1], redo: []});
        }""")
        page.evaluate("loadArchive()")
        page.evaluate("switchTab('archive')")
        note = page.locator('#library-unreadable')
        expect(note).to_contain_text('Nothing has been deleted')
        expect(note).to_contain_text(str(Path('worlds') / 'damaged-0001'))
        kept = "AtlasPersistentUndo.store().list().then(rows => rows.map(row => row.key).filter(key => /-000[12]$/.test(key)))"
        page.wait_for_function(f"{kept}.then(keys => !keys.includes('gone-0002'))")
        assert page.evaluate(kept) == ['damaged-0001']
        page.evaluate("atlasAppSettings.set({appearance:{language:'de', textScale:1.25}})")
        expect(note).to_contain_text('Es wurde nichts gelöscht')
        assert note.evaluate('e => e.scrollWidth <= e.clientWidth')
    finally:
        (folder / 'world.json').unlink()
        folder.rmdir()
    page.evaluate("loadArchive()")
    expect(note).to_be_hidden()
