"""Saved map views are visible, portable across reloads, and restore real owners."""
import json

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_save_return_rename_replace_and_delete_view(atlas_page, theme):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True  # This journey deliberately reloads the app.
    atlas_page.set_theme(theme)
    atlas_page.open_fixture_world()
    show_tasks(page)
    # The new entry must leave the existing discovery control on screen.
    for selector in ('#btn-map-views', '#untried-tools-toggle', '#untried-tools-dismiss'):
        control = page.locator(selector)
        if control.is_visible():
            bounds = control.bounding_box()
            assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= atlas_page.viewport['width'] + 1
    page.locator('#btn-zoom-in').click(click_count=3)
    # Real pan gesture on the middle of the map, away from its controls.
    box = page.locator('#active-map-img').bounding_box()
    page.mouse.move(box['x'] + box['width'] * .55, box['y'] + box['height'] * .45)
    page.mouse.down(); page.mouse.move(box['x'] + box['width'] * .55 + 45, box['y'] + box['height'] * .45 + 20, steps=5); page.mouse.up()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-grid').click()
    page.locator('#map-view-menu > summary').click()
    camera = page.evaluate('mapInteractionsDomain.captureCamera()')
    page.locator('#btn-map-views').click()
    expect(page.locator('#saved-map-save')).to_be_enabled()
    assert page.locator('#saved-map-save, #saved-map-reload').evaluate_all(
        "buttons => buttons.every(b => b.dataset.tip || b.title)")
    page.locator('#saved-map-name').fill('Northern kingdoms')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    path = atlas_page.server.world_dir / 'map_views.json'
    saved = json.loads(path.read_text())['views'][0]
    assert saved['camera'] == pytest.approx(camera)
    assert saved['grid']['mode'] == 'square'
    assert page.locator('#saved-map-views').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.keyboard.press('Escape')
    expect(page.locator('#btn-map-views')).to_be_focused()
    page.reload(); atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-zoom-reset').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
    restored = page.evaluate('mapInteractionsDomain.captureCamera()')
    assert restored == pytest.approx(camera, abs=.001)
    assert page.evaluate('AtlasMapExtras.instance.captureGrid().mode') == 'square'
    # A view travels between window sizes without storing screen pixels.
    page.set_viewport_size({'width': 900, 'height': 760})
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
    assert page.evaluate('mapInteractionsDomain.captureCamera()') == pytest.approx(camera, abs=.001)
    page.set_viewport_size({key: atlas_page.viewport[key] for key in ('width', 'height')})
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="rename"]').click()
    page.locator('#saved-map-name').fill('North coast')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-list')).to_contain_text('North coast')
    page.keyboard.press('Escape')
    page.locator('#btn-zoom-reset').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="replace"]').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    assert json.loads(path.read_text())['views'][0]['camera']['zoom'] == 1
    page.locator('[data-view-action="delete"]').click()
    page.locator('[data-view-action="confirm-delete"]').click()
    expect(page.locator('#saved-map-status')).to_contain_text('View deleted')
    assert json.loads(path.read_text())['views'] == []


def test_view_restores_projection_dynamic_filters_and_borders(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    atlas_page.open_map_library()
    page.locator('#map-layer-search').fill('biomes')
    page.locator('#map-layer-search').press('Enter')
    page.wait_for_function("state.activeLayer === 'biomes' && document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    toggle = page.locator('[data-map-filter-action="collapse"]')
    if toggle.get_attribute('aria-expanded') != 'true':
        toggle.click()
    page.locator('[data-map-filter-action="none"]').click()
    page.locator('#world-task-rail [data-world-task="maps"]').click()
    page.locator('#map-view-menu > summary').click()
    page.locator('.map-political-fold > summary').click()
    page.locator('[data-political-layer="realm_borders"]').check()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function("document.querySelector('#active-map-img').complete && !state.mapDetailPending")
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Bare biomes with borders')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    path = atlas_page.server.world_dir / 'map_views.json'
    saved = json.loads(path.read_text())['views'][0]
    assert saved['filters']['selected'] == []
    assert saved['landmarks']['enabled'] and 'realm_borders' in saved['landmarks']['categories']
    page.keyboard.press('Escape')
    atlas_page.open_map_library()
    page.locator('#map-layer-search').fill('physical relief')
    page.locator('#map-layer-search').press('Enter')
    page.locator('#world-task-rail [data-world-task="maps"]').click()
    page.locator('#map-view-menu > summary').click()
    next_projection = 'robinson' if saved['presentation']['projection'] == 'equirectangular' else 'equirectangular'
    page.locator('#map-projection-select').select_option(next_projection)
    expect(page.locator('#map-projection-select')).to_be_enabled(timeout=90000)
    page.locator('[data-political-layer="realm_borders"]').uncheck()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=90000)
    assert page.evaluate('state.activeLayer') == 'biomes'
    assert page.evaluate('state.mapPresentation.projection') == saved['presentation']['projection']
    assert page.evaluate("Array.from(dynamicMapFilter(currentMapView()).selected)") == []
    assert page.evaluate("state.loreOverlayEnabled && state.loreOverlayCategories.has('realm_borders')")
    assert page.locator('#active-map-img').get_attribute('src').find('include=_none') >= 0
    assert json.loads(path.read_text())['views'][0] == saved

    # A layer removed by another build remains reviewable; no fallback map is opened.
    document = json.loads(path.read_text()); document['views'][0]['layer'] = 'gone'
    path.write_text(json.dumps(document))
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-status')).to_contain_text('no longer available')
    expect(page.locator('[data-view-action="open"]')).to_be_enabled()
    assert json.loads(path.read_text()) == document


def test_timeline_does_not_reappear_over_reopened_main_map(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    show_tasks(page)
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Present-day map')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    page.keyboard.press('Escape')
    held = []
    pattern = '**/api/worlds/*/historical-map'
    page.route(pattern, lambda route: held.append((route, route.fetch())))
    try:
        page.locator('#map-view-menu > summary').click()
        page.locator('#btn-map-timeline').click()
        page.locator('#map-view-menu > summary').click()
        expect(page.locator('.map-timeline')).to_be_visible()
        page.locator('#btn-map-views').click()
        page.locator('#saved-map-name').fill('Unfinished timeline')
        page.locator('#saved-map-save').click()
        expect(page.locator('#saved-map-status')).to_contain_text('Close Time strip')
        page.locator('[data-view-action="open"]').click()
        expect(page.locator('#saved-map-views')).not_to_be_visible(timeout=45000)
        assert held
    finally:
        for route, response in held:
            route.fulfill(response=response)
        page.unroute(pattern)
    # Give the fulfilled read and its rendering microtasks a chance to run;
    # checking immediately could miss a late overlay appearing next frame.
    page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
    expect(page.locator('.map-timeline')).not_to_be_visible()
    expect(page.locator('.map-timeline-frame')).not_to_be_visible()
    expect(page.locator('.map-timeline-overlay')).not_to_be_visible()
