"""Atlas shows category filters only when they change the visible sheets."""
import pytest

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', 'laptop', reason='Desktop Atlas composition')
def test_atlas_single_category_mixed_categories_and_inline_heading(atlas_page):
    page = atlas_page.page
    world_id = atlas_page.server.world_dir.name
    image = f'/api/worlds/{world_id}/file/plates/00-world.png'
    cities = [dict(kind='city', file=f'city-{n}.png', title=f'City {n}',
                   url=image, variant='named') for n in range(21)]
    world = dict(kind='world', file='world.png', source_file='world.png',
                 title='The world', url=image, variant='named')
    plates = cities[:]

    def respond(route):
        route.fulfill(json={'plates': plates, 'styles': []})

    page.route('**/api/worlds/*/plates', respond)
    atlas_page.open_fixture_world()
    page.get_by_role('button', name='Atlas', exact=True).click()
    sidebar = page.locator('#tab-atlas .side-panel')
    kinds = page.locator('#atlas-sheet-kinds')
    search = page.locator('#atlas-sheet-search')
    cards = page.locator('#atlas-plate-list .atlas-sheet-card:visible')
    cards.nth(20).wait_for()
    assert kinds.is_hidden()
    assert kinds.locator('button').count() == 0
    assert search.is_visible()
    search.fill('City 12')
    assert cards.count() == 1
    search.fill('')
    assert cards.count() == 21
    heading = sidebar.locator('.side-head').first.bounding_box()
    toggle = sidebar.locator('.panel-collapse-toggle')
    box = toggle.bounding_box()
    assert heading['y'] <= box['y'] <= heading['y'] + 2
    assert box['y'] + box['height'] <= heading['y'] + heading['height'] + 2
    assert toggle.get_attribute('aria-label') == 'Hide Atlas plates'
    toggle.click()
    assert sidebar.locator('.side-head').first.is_hidden()
    assert toggle.get_attribute('aria-label') == 'Show Atlas plates'
    toggle.click()

    def refresh():
        page.get_by_role('button', name='Map', exact=True).click()
        with page.expect_response(lambda response: response.url.endswith('/plates')):
            page.get_by_role('button', name='Atlas', exact=True).click()

    # Named/no-label variants count as one sheet, so All and Cities differ.
    plates = cities + [world, dict(world, file='world-unlabelled.png', variant='unlabelled')]
    refresh()
    kinds.wait_for(state='visible')
    assert kinds.locator('[data-atlas-sheet-kind="all"]').inner_text().split() == ['All', '22']
    assert kinds.locator('[data-atlas-sheet-kind="world"]').inner_text().split() == ['World', '1']
    city_filter = kinds.locator('[data-atlas-sheet-kind="city"]')
    assert city_filter.inner_text().split() == ['Cities', '21']
    city_filter.click()
    assert cards.count() == 21
    kinds.locator('[data-atlas-sheet-kind="world"]').click()
    assert cards.count() == 1

    # A stale category cannot hide the only category after a refresh.
    city_filter.click()
    plates = [world]
    refresh()
    kinds.wait_for(state='hidden')
    assert search.is_hidden()
    assert cards.count() == 1
    assert 'The world' in cards.first.inner_text()


@pytest.mark.viewports('desktop', reason='Keyboard editing on the illustrated atlas sheet')
def test_escape_deselects_a_stamp_then_closes_edit_plate(atlas_page, monkeypatch):
    from playwright.sync_api import expect
    from world import atlas_plate_edits

    monkeypatch.setattr(atlas_plate_edits, 'read_stamps', lambda *_: {
        'rows': [['mount:1', 'mountain', 'mountain', 90, 46, 16, 16, '']]})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    page = atlas_page.page
    toggle = page.get_by_role('button', name='Edit plate', exact=True)
    toggle.click()
    stamp = page.locator('[data-stamp="mount:1"]')
    stamp.focus()
    stamp.press('Enter')
    expect(stamp).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('Escape')
    expect(stamp).to_have_attribute('aria-pressed', 'false')
    page.keyboard.press('Escape')
    expect(toggle).to_have_attribute('aria-pressed', 'false')
    expect(toggle).to_be_focused()
    toggle.press('Enter')
    page.keyboard.press('Escape')
    expect(toggle).to_be_focused()
