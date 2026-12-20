"""Visible Library browsing and recovery across collection sizes."""
from copy import deepcopy

import pytest
from playwright.sync_api import expect

from conftest import FIXTURE_ID
from world.manifest import save_world_brief

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('count', [1, 3, 4, 12])
@pytest.mark.parametrize('appearance', [('cartovox-dark', 'comfortable', 1),
                                        ('parchment-light', 'compact', 1.25)])
def test_collection_tools_and_entry_routes_stay_direct(atlas_page, tmp_path, count, appearance):
    page = atlas_page.page
    base = page.request.get(f'{atlas_page.server.url}/api/worlds').json()['worlds'][0]
    worlds = []
    for index in range(count):
        world = deepcopy(base)
        world.update(id=f'shelf-{index}', name=f'World {index:02d}', seed=700 + index,
                     updated_at=100 + index, created_at=200 - index,
                     is_favorite=index % 2 == 0, brief={'thesis': 'Rival sea ports'},
                     stats={'total_land_mkm2': 148.3, 'land_fraction_pct': 29.4,
                            'continent_count': 3, 'island_count': 1, 'listed_island_count': 13,
                            'highest_peak_m': 6120})
        world.pop('version_update', None)
        world.pop('kept_version', None)
        worlds.append(world)
    worlds[0]['name'] = 'Élan Coast'
    if count > 1:
        worlds[-1].update(project_status='failed', ready=False,
                         last_failure={'error': 'Fixture interruption'})
        worlds[1]['version_update'] = {'available': True, 'made_with': 'Earlier build'}
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': worlds}))
    # Population, labels, seeds and statuses are synthetic; maps use the server fixture.
    def thumbnail(route):
        suffix = route.request.url.split('/api/worlds/', 1)[1].split('/', 1)[1]
        response = route.fetch(url=f'{atlas_page.server.url}/api/worlds/{base["id"]}/{suffix}')
        route.fulfill(response=response)
    page.route('**/api/worlds/shelf-*/file/**', thumbnail)
    page.route('**/api/worlds/shelf-*/cover?*', thumbnail)
    page.route('**/api/worlds/shelf-*/card-picture?*', thumbnail)
    page.route('**/api/worlds/shelf-*/maps?part=warm', thumbnail)
    page.evaluate("""([theme,density,textScale]) => {
      localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify({version:1,
        appearance:{theme,density,textScale,motion:'reduced'}}));
    }""", list(appearance))
    atlas_page.reload()
    cards = page.locator('#archive-grid .world-card')
    expect(cards).to_have_count(count)
    expect(page.locator('#tab-archive')).to_have_attribute('data-library-size', 'collection')
    expect(page.locator('.home-start-actions')).to_be_hidden()
    page.locator('#library-new-world').click()
    choices = page.locator('#library-chooser .home-start-card')
    expect(choices).to_have_count(6)
    assert choices.evaluate_all("""buttons => buttons.every(el =>
        getComputedStyle(el, '::before').backgroundImage !== 'none'
        && el.scrollWidth <= el.clientWidth + 1)""")
    page.keyboard.press('Escape')
    expect(page.locator('#library-new-world')).to_be_focused()
    resume = page.locator('#library-continue-name').inner_text()
    assert page.locator('.library-continue-media img').evaluate('el => getComputedStyle(el).objectFit') == 'cover'
    if count > 1:
        expect(page.locator('.world-card-progress')).to_be_visible()
    face = cards.filter(has=page.locator('.card-media-open')).first
    assert face.evaluate("""el => {
      const photo = el.querySelector('.card-media-open').getBoundingClientRect();
      const title = el.querySelector('.card-title').getBoundingClientRect();
      return Math.abs(photo.height - el.clientHeight) <= 1 && title.bottom < photo.bottom
        && title.top > photo.top && title.width <= photo.width;
    }""")
    page.locator('#library-continue [data-world-details]').click()
    drawer = page.locator('#library-details')
    expect(drawer.locator('.library-continue-figures')).to_contain_text('Continents')
    expect(drawer.locator('.library-continue-facts')).to_contain_text('Folder')
    expect(drawer).not_to_contain_text('Rival sea ports')
    expect(drawer.locator('img')).to_have_css('object-fit', 'contain')
    drawer.locator('[data-close-details]').click()
    page.screenshot(path=str(tmp_path / 'library-collection.png'), full_page=True)
    page.locator('#library-filter').select_option('favourites')
    expect(cards).to_have_count((count + 1) // 2)
    page.locator('#library-search').fill('rival sea')
    expect(cards).to_have_count((count + 1) // 2)
    page.locator('#library-search').fill('elan 700')
    expect(cards).to_have_count(1)
    expect(page.locator('#tab-archive')).to_have_attribute('data-library-size', 'collection')
    assert 'Élan Coast' in cards.first.inner_text()
    page.locator('#library-search').fill('no match here')
    expect(cards).to_have_count(0)
    expect(page.get_by_text('No worlds match this view.', exact=True)).to_be_visible()
    assert page.locator('#library-continue-name').inner_text() == resume
    reset = page.locator('#btn-library-reset-view')
    assert reset.evaluate('el => AtlasUiHints.instance.explanationFor(el).trim()')
    reset.click()
    expect(page.locator('#library-search')).to_be_focused()
    expect(cards).to_have_count(count)
    page.locator('#library-sort').select_option('created')
    assert 'Élan Coast' in cards.first.inner_text()
    page.locator('#library-filter').select_option('unfinished')
    expect(cards).to_have_count(1 if count > 1 else 0)
    page.locator('#library-filter').select_option('updates')
    expect(cards).to_have_count(1 if count > 1 else 0)
    if count > 1:
        cards.first.locator('[data-card-more]').click()
        expect(cards.first.get_by_role('menuitem', name='Review update…')).to_be_visible()
        page.keyboard.press('Escape')
    page.locator('#btn-open-project-trash').click()
    expect(page.locator('#trash-section')).to_have_attribute('open', '')
    expect(page.locator('#trash-summary')).to_be_focused()
    expect(page.locator('#btn-trash-refresh')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_saved_favourites_remain_openable_and_filter_tracks_changes(atlas_page):
    page = atlas_page.page
    worlds = page.request.get(f'{atlas_page.server.url}/api/worlds').json()['worlds']
    world = next(item for item in worlds if item['name'] == 'Meridian Test World')
    card = page.locator('#archive-grid .world-card').filter(has=page.locator(
        f'[data-ui-action="open-world"][data-world-id="{world["id"]}"]'))
    card.locator('[data-card-more]').click()
    items = card.get_by_role('menuitem')
    assert items.count() >= 7
    for item in items.all():
        assert item.evaluate('el => AtlasUiHints.instance.explanationFor(el).trim()')
    page.keyboard.press('Escape')
    assert page.locator('#btn-update-all-worlds').evaluate(
        'el => Boolean(el.dataset.tip || el.title)')
    if not world.get('is_favorite'):
        card.get_by_role('button', name='Add to favourites', exact=True).click()
    expect(card.get_by_role('button', name='Remove from favourites', exact=True)).to_be_visible()
    page.locator('#library-filter').select_option('favourites')
    card.locator('.card-media-open').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    page.locator('#active-world-badge').wait_for(state='hidden')
    atlas_page.open_workspace('home', 'archive')
    expect(page.locator('#library-filter')).to_have_value('favourites')
    card.get_by_role('button', name='Remove from favourites', exact=True).click()
    expect(card).to_have_count(0)
    atlas_page.reload()
    expect(card.get_by_role('button', name='Add to favourites', exact=True)).to_be_visible()
    page.locator('#library-filter').select_option('favourites')
    expect(card).to_have_count(0)
    if world.get('is_favorite'):
        page.locator('#library-filter').select_option('all')
        card.get_by_role('button', name='Add to favourites', exact=True).click()
        expect(card.get_by_role('button', name='Remove from favourites', exact=True)).to_be_visible()


def test_world_shapes_menu_holds_every_shape_start(atlas_page):
    """The World shapes card opens a menu of the four shapes, each named with
    its line; the keyboard reaches and leaves it, a press elsewhere puts it
    away, and the flat world follows the depth."""
    page = atlas_page.page
    page.locator('#library-new-world').click()
    card = page.locator('#home-start-shapes')
    menu = page.locator('#home-shapes-menu')
    expect(card).to_have_attribute('aria-haspopup', 'menu')
    expect(card).to_have_attribute('aria-expanded', 'false')
    expect(menu).to_be_hidden()
    card.focus()
    page.keyboard.press('Enter')
    expect(menu).to_be_visible()
    expect(card).to_have_attribute('aria-expanded', 'true')
    rows = menu.locator('[role="menuitem"]')
    expect(rows.first).to_be_focused()
    page.keyboard.press('ArrowDown')
    expect(rows.nth(1)).to_be_focused()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowUp')
    expect(rows.last).to_be_focused()
    # Each row shows its icon, name and line whole, on top of the page and
    # inside the window, and keeps the attribute that opens its start.
    assert menu.evaluate("""menu => [...menu.querySelectorAll('[role="menuitem"]')].every(row => {
      const box = row.getBoundingClientRect();
      const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      const words = [...row.querySelectorAll('strong, strong + span')];
      return row.contains(hit) && box.left >= 0 && box.right <= innerWidth
        && row.querySelector('.icon').getBoundingClientRect().width > 0
        && words.length === 2 && words.every(el => el.textContent.trim()
          && el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1);
    })""")
    for selector in ('[data-create-choice="disc"][data-open-tab="explorer"]', '[data-open-ringworld]',
                     '[data-open-planet-ring]', '[data-open-torus]',
                     '[data-open-flat-world][data-depth="advanced"]'):
        expect(menu.locator(selector)).to_have_count(1)
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(card).to_be_focused()
    expect(card).to_have_attribute('aria-expanded', 'false')
    page.keyboard.press(' ')
    expect(menu).to_be_visible()
    # On a short window the open menu overlaps the first row of worlds.
    page.locator('#home-start-title').click()
    expect(menu).to_be_hidden()
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    card.click()
    expect(rows.filter(visible=True)).to_have_count(4)
    expect(menu.locator('[data-open-flat-world]')).to_be_hidden()
    page.keyboard.press('ArrowUp')
    expect(menu.locator('[data-open-torus]')).to_be_focused()
    # A chosen row opens its start, as its own card did.
    page.keyboard.press('Enter')
    expect(menu).to_be_hidden()
    expect(page.locator('#torus-dialog')).to_be_visible()
