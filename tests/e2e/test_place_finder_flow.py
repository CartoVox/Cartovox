"""Visible combined search, portable lists and existing map/dossier handoffs."""
import json

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_find_keep_reload_update_and_delete_places(atlas_page, theme):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.set_theme(theme); atlas_page.open_fixture_world()
    show_tasks(page)
    for selector in ('#btn-place-finder', '#btn-map-views', '#untried-tools-toggle'):
        control = page.locator(selector)
        if control.is_visible():
            bounds = control.bounding_box()
            assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= atlas_page.viewport['width'] + 1
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search', timeout=30000)
    # Finding starts with typing: the name field holds the focus when shown,
    # and a map key typed in the dialog never opens a tool behind it.
    if page.locator('#finder-query').is_visible():
        expect(page.locator('#finder-query')).to_be_focused()
    page.locator('#finder-close').focus()
    page.keyboard.press('a')
    expect(page.locator('#planet-advisor-panel')).not_to_be_visible()
    expect(page.locator('#place-finder')).to_have_attribute('open', '')
    if page.locator('#finder-filter-toggle').is_visible():
        page.locator('#finder-filter-toggle').click()
    page.locator('#finder-kind').select_option('cities')
    page.locator('[data-criterion="elevation_min"]').fill('-100000')
    page.locator('[data-criterion="elevation_max"]').fill('100000')
    page.locator('#finder-search').click()
    expect(page.locator('#finder-results .finder-place').first).to_be_visible()
    assert page.locator('#finder-results .finder-place').count() > 0
    row = page.locator('#finder-results .finder-place').first
    identifier = row.get_attribute('data-place-id')
    row.locator('input[type="checkbox"]').check()
    expect(page.locator('#finder-shortlist-tab')).to_have_text('Shortlist · 1')
    assert page.locator('#finder-kinds [data-kind], #finder-results [data-place-action]').evaluate_all(
        "controls => controls.length > 0 && controls.every(c => c.dataset.tip || c.title)")
    page.locator('#finder-shortlist-tab').click()
    page.locator('#finder-name').fill('Opening chapter')
    page.locator('#finder-save-new').click()
    expect(page.locator('#finder-save-status')).to_contain_text('Shortlist saved')
    path = atlas_page.server.world_dir / 'place_shortlists.json'
    saved = json.loads(path.read_text())['shortlists'][0]
    assert saved['places'][0]['id'] == identifier
    assert saved['criteria']['kind'] == 'cities'
    page.locator('#finder-clear-selection').click()
    expect(page.locator('#finder-count')).to_have_text('0 kept places')
    assert len(json.loads(path.read_text())['shortlists'][0]['places']) == 1
    page.locator('#finder-saved').select_option('')
    page.locator('#finder-saved').select_option(saved['id'])
    assert page.locator('#place-finder').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape'); expect(page.locator('#btn-place-finder')).to_be_focused()
    page.reload(); atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search', timeout=30000)
    page.locator('#finder-shortlist-tab').click()
    page.locator('#finder-saved').select_option(saved['id'])
    expect(page.locator('#finder-name')).to_have_value('Opening chapter')
    expect(page.locator('#finder-count')).to_have_text('1 kept places')
    page.locator('#finder-name').fill('First chapter'); page.locator('#finder-update').click()
    expect(page.locator('#finder-save-status')).to_contain_text('Shortlist saved')

    assert json.loads(path.read_text())['shortlists'][0]['name'] == 'First chapter'
    page.locator('#finder-restore-criteria').click()
    expect(page.locator('#finder-kind')).to_have_value('cities')
    page.locator(f'[data-place-id="{identifier}"] [data-place-action="map"]').click()
    expect(page.locator('#place-finder')).not_to_be_visible()
    expect(page.locator('#tab-studio')).to_have_class('tab-view active')
    expect(page.locator('.map-focus-marker')).to_have_count(1)
    expect(page.locator('#map-focus-status')).to_be_visible()
    # The pin stands on the place: it covered the first letter of the name beside it.
    above = page.evaluate('''() => {
      const marker = document.querySelector('.map-focus-marker');
      const pin = marker.querySelector('.map-point-affordance').getBBox();
      return pin.y + pin.height;
    }''')
    assert -8 < above < 0
    source = page.locator('#active-map-img').get_attribute('src')
    # Clearing the marker also frees the inspector dock. Compare the
    # geographic centre and drawn scale, since zoom is relative to fit.
    camera = '''() => {
      const {x, y} = mapInteractionsDomain.captureCamera();
      const {width, height} = mapInteractionsDomain.currentGeoRect();
      return [x * width, y * height, width, height];
    }'''
    before = page.evaluate(camera)
    clear = page.locator('#btn-clear-map-focus')
    assert clear.evaluate('''el => {
      const r = el.getBoundingClientRect();
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight
        && el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    }'''), 'Place highlight clear button must remain reachable beside the inspector'
    clear.click()
    expect(page.locator('.map-focus-marker')).to_have_count(0)
    expect(page.locator('#map-focus-status')).not_to_be_visible()
    expect(page.locator('#cell-inspector')).not_to_be_visible()
    assert page.locator('#active-map-img').get_attribute('src') == source
    assert page.evaluate(camera) == pytest.approx(before, abs=1)
    assert len(json.loads(path.read_text())['shortlists'][0]['places']) == 1
    # The inspector's own close also removes its located-point marker.
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    page.locator('#finder-shortlist-tab').click()
    page.locator('[data-place-action="map"]').click()
    expect(page.locator('.map-focus-marker')).to_have_count(1)
    page.locator('#btn-close-cell-inspector').click()
    expect(page.locator('.map-focus-marker')).to_have_count(0)
    expect(page.locator('#map-focus-status')).not_to_be_visible()
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search')
    page.locator('#finder-shortlist-tab').click()
    page.locator('[data-place-action="dossier"]').click()
    expect(page.locator('#place-finder')).not_to_be_visible()
    expect(page.locator('#tab-dossier')).to_have_class('tab-view active')
    # Return to the existing World workspace and exercise explicit deletion.
    page.locator('.workspace-btn[data-workspace="world"]').click()
    if not page.locator('#tab-studio').is_visible():
        page.locator('.tab-btn[data-tab="studio"]').click()
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search')
    page.locator('#finder-shortlist-tab').click()
    page.locator('#finder-delete').click(); page.locator('#finder-cancel-delete').click()
    assert len(json.loads(path.read_text())['shortlists']) == 1
    page.locator('#finder-delete').click(); page.locator('#finder-confirm-delete-button').click()
    expect(page.locator('#finder-save-status')).to_contain_text('List deleted')
    assert json.loads(path.read_text())['shortlists'] == []


def test_unknown_evidence_and_shortlist_conflict_preserve_selection(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-status')).to_contain_text('named places to search', timeout=30000)
    if page.locator('#finder-filter-toggle').is_visible():
        page.locator('#finder-filter-toggle').click()
    page.locator('#finder-kind').select_option('cities'); page.locator('#finder-search').click()
    page.locator('#finder-results input[type="checkbox"]').first.check()
    page.locator('#finder-shortlist-tab').click(); page.locator('#finder-name').fill('Keep my draft')
    # A different writer saved after the shelf was read.
    path = atlas_page.server.world_dir / 'place_shortlists.json'
    path.write_text(json.dumps({'version': 1, 'revision': 1, 'shortlists': []}))
    page.locator('#finder-save-new').click()
    expect(page.locator('#finder-save-status')).to_contain_text('another window')
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
    expect(page.locator('#finder-name')).to_have_value('Keep my draft')
    expect(page.locator('#finder-shortlist-tab')).to_have_text('Shortlist · 1')
    page.locator('#finder-reload-lists').click()
    expect(page.locator('#finder-save-status')).to_contain_text('reloaded')
    page.locator('#finder-save-new').click()
    expect(page.locator('#finder-save-status')).to_contain_text('Shortlist saved')


def test_pagination_starts_at_top_and_missing_saved_places_stay_reviewable(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Use the real catalog as a basis for a longer UI page, without writing it.
    def many(route):
        value = route.fetch().json()
        place = value['entries'][0]
        value['entries'] = [{**place, 'id': f'cities:example{i}', 'name': f'Example {i:02d}'} for i in range(35)]
        route.fulfill(json=value)
    page.route('**/place-finder', many)
    show_tasks(page)
    page.locator('#btn-place-finder').click()
    expect(page.locator('#finder-count')).to_have_text('35 matches')
    page.locator('#finder-results .finder-place').last.locator('input').check()
    page.locator('#finder-next').click()
    expect(page.locator('#finder-results .finder-place').first).to_contain_text('Example 30')
    assert page.locator('#finder-results').evaluate('el=>el.scrollTop') == 0
    page.locator('#finder-previous').click()
    expect(page.locator('#finder-results .finder-place').first).to_contain_text('Example 00')
    page.locator('#finder-close').click(); page.unroute('**/place-finder', many)
    path = atlas_page.server.world_dir / 'place_shortlists.json'
    path.write_text(json.dumps({'version': 1, 'revision': 1, 'shortlists': [
        {'id': 'older', 'name': 'Older places', 'criteria': {}, 'places': [{'id': 'cities:gone', 'name': '<Old town>'}]}]}))
    show_tasks(page)
    page.locator('#btn-place-finder').click(); page.locator('#finder-shortlist-tab').click()
    page.locator('#finder-saved').select_option('older')
    expect(page.locator('#finder-results')).to_contain_text('<Old town>')
    expect(page.locator('#finder-results')).to_contain_text('no current map pin')
    assert page.locator('#finder-results [data-place-action]').count() == 0
    assert page.locator('#finder-results h3').inner_text() == '<Old town>'


def test_dock_highlights_follow_panel_state_and_differ_from_focus(atlas_page):
    """Find places, Saved views, World overview and Map layers drop active highlight on ×, Esc and toggle."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()

    show_tasks(page)
    finder_btn = page.locator('#btn-place-finder')
    expect(finder_btn).to_have_attribute('aria-expanded', 'false')
    assert not finder_btn.evaluate("el => el.classList.contains('is-active')")

    # Open Find places -> active; close by × -> inactive.
    finder_btn.click()
    expect(page.locator('#place-finder')).to_have_attribute('open', '')
    expect(finder_btn).to_have_attribute('aria-expanded', 'true')
    assert finder_btn.evaluate("el => el.classList.contains('is-active')")
    active_accent = finder_btn.evaluate("el => getComputedStyle(el).borderBottomColor")
    active_bg = finder_btn.evaluate("el => getComputedStyle(el).backgroundColor")
    page.locator('#finder-close').click()
    expect(page.locator('#place-finder')).not_to_be_visible()
    expect(finder_btn).to_have_attribute('aria-expanded', 'false')
    assert not finder_btn.evaluate("el => el.classList.contains('is-active')")
    assert finder_btn.evaluate("el => getComputedStyle(el).backgroundColor") != active_bg

    # Open Find places -> close by Esc -> inactive; focus ring is distinct from active brass.
    finder_btn.click()
    expect(page.locator('#place-finder')).to_have_attribute('open', '')
    page.keyboard.press('Escape')
    expect(page.locator('#place-finder')).not_to_be_visible()
    expect(finder_btn).to_be_focused()
    expect(finder_btn).to_have_attribute('aria-expanded', 'false')
    assert not finder_btn.evaluate("el => el.classList.contains('is-active')")
    focus_outline = finder_btn.evaluate("el => getComputedStyle(el).outlineColor")
    assert focus_outline != active_accent, (focus_outline, active_accent)

    # Open Find places -> close by toggle -> inactive.
    finder_btn.click()
    expect(page.locator('#place-finder')).to_have_attribute('open', '')
    page.evaluate("document.getElementById('btn-place-finder').click()")
    expect(page.locator('#place-finder')).not_to_be_visible()
    expect(finder_btn).to_have_attribute('aria-expanded', 'false')
    assert not finder_btn.evaluate("el => el.classList.contains('is-active')")

    # Saved views follows the same open/close contract.
    views_btn = page.locator('#btn-map-views')
    views_btn.click()
    expect(page.locator('#saved-map-views')).to_have_attribute('open', '')
    expect(views_btn).to_have_attribute('aria-expanded', 'true')
    assert views_btn.evaluate("el => el.classList.contains('is-active')")
    page.locator('#saved-map-close').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible()
    expect(views_btn).to_have_attribute('aria-expanded', 'false')
    assert not views_btn.evaluate("el => el.classList.contains('is-active')")
    views_btn.click()
    expect(page.locator('#saved-map-views')).to_have_attribute('open', '')
    page.keyboard.press('Escape')
    expect(page.locator('#saved-map-views')).not_to_be_visible()
    expect(views_btn).to_have_attribute('aria-expanded', 'false')
    assert not views_btn.evaluate("el => el.classList.contains('is-active')")

    # World overview and Map layers drop active highlight on ×, Esc and toggle.
    for task, close_sel in (('world', '#btn-close-world-overview'), ('maps', '#btn-close-map-library')):
        btn = page.locator(f'.world-task-button[data-world-task="{task}"]')
        btn.click()
        expect(btn).to_have_attribute('aria-pressed', 'true')
        page.locator(close_sel).click()
        expect(btn).to_have_attribute('aria-pressed', 'false')
        assert not btn.evaluate("el => el.classList.contains('is-active')")

        btn.click()
        expect(btn).to_have_attribute('aria-pressed', 'true')
        page.keyboard.press('Escape')
        expect(btn).to_have_attribute('aria-pressed', 'false')
        assert not btn.evaluate("el => el.classList.contains('is-active')")

        btn.click()
        expect(btn).to_have_attribute('aria-pressed', 'true')
        btn.click()
        expect(btn).to_have_attribute('aria-pressed', 'false')
        assert not btn.evaluate("el => el.classList.contains('is-active')")
