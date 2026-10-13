"""Deep Time starts with the author's work and keeps map controls off the map."""
import pytest
from playwright.sync_api import expect
from test_persistent_undo_flow import _kept, _crust_digest

pytestmark = pytest.mark.e2e


def test_new_history_starts_blank_and_restores_the_authors_drawing(atlas_page):
    page = atlas_page.page
    page.route('**/api/geologic-histories', lambda route: route.fulfill(json={'histories': []}))
    generated = []
    page.on('request', lambda request: generated.append(request.url)
            if '/initial-continent?' in request.url else None)
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    page.get_by_role('button', name='Draw starting continents', exact=True).wait_for(state='visible')
    assert page.locator('#history-start-preview').is_hidden()
    assert page.locator('#btn-run-history').is_disabled()
    page.get_by_role('button', name='Draw starting continents', exact=True).click()
    canvas = page.locator('#history-mask-canvas')
    assert page.locator('#history-land-share').inner_text() == '0%'
    assert generated == []
    page.locator('#history-brush-size').fill('120')
    canvas.scroll_into_view_if_needed()
    box = canvas.bounding_box()
    page.mouse.move(box['x'] + box['width'] * .2, box['y'] + box['height'] * .45)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * .8, box['y'] + box['height'] * .45, steps=12)
    page.mouse.up()
    assert page.locator('#btn-run-history').is_enabled()
    digest = _crust_digest(page)
    _kept(page, 'deep-time:', steps=1)
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    page.get_by_role('button', name='Continue drawing', exact=True).wait_for(state='visible')
    assert page.locator('#history-start-preview').is_visible()
    page.get_by_role('button', name='Continue drawing', exact=True).click()
    assert _crust_digest(page) == digest
    assert generated == []
    summary = page.locator('#history-start-summary')
    expect(summary).to_have_text('Custom drawing')

    # Clearing leaves bare ocean, which is not a custom drawing.
    page.locator('#history-clear').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for(state='visible')
    expect(page.locator('#text-input-submit')).to_have_text('Empty drawing')
    page.locator('#text-input-submit').click()
    expect(page.locator('#history-land-share')).to_have_text('0%')
    expect(summary).to_have_text('No drawing yet')

    # Nor is the ocean a failed generated outline paints.
    page.route('**/initial-continent?**', lambda route: route.fulfill(status=503))
    page.locator('#history-generated').click()
    expect(page.locator('#history-mask-state')).to_have_text(
        'Could not load generated outline')
    expect(summary).to_have_text('No drawing yet')
    expected = ('Failed to load resource: the server responded with a status '
                'of 503 (Service Unavailable)')
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_saved_history_fullscreen_keeps_caption_and_map_clear(atlas_page, tmp_path, theme):
    from studio_routes.geologic_history import dispatch_history_route
    response = dispatch_history_route('POST', '/api/geologic-history/run',
        worlds_root=str(atlas_page.server.data_root / 'worlds'),
        body={'seed': 17, 'height': 48, 'duration_myr': 100, 'step_myr': 10,
              'snapshot_interval_myr': 50, 'n_plates': 5})
    from tests.test_geologic_history_jobs import wait_for_history
    wait_for_history(atlas_page.server.data_root / 'worlds', response)
    page = atlas_page.page
    atlas_page.reload()
    atlas_page.set_theme(theme)
    atlas_page.open_workspace('create', 'history')
    page.locator('#history-result').wait_for(state='visible')
    page.wait_for_function("document.querySelector('#history-frame').complete && document.querySelector('#history-frame').naturalWidth > 0")
    surface = page.locator('.history-frame-shell')
    button = surface.locator('.map-fullscreen-toggle')

    def assert_clear():
        image = page.locator('#history-frame').bounding_box()
        controls = surface.locator('.map-view-controls').bounding_box()
        assert image['y'] + image['height'] <= controls['y'] + 1
        assert page.locator('#history-age').is_visible()
        assert button.is_visible()

    assert_clear()
    button.click()
    page.wait_for_function("document.querySelector('.history-frame-shell .map-fullscreen-toggle').getAttribute('aria-pressed') === 'true'")
    assert_clear()
    controls = surface.locator('.map-view-controls').bounding_box()
    assert controls['y'] + controls['height'] <= page.viewport_size['height'] + 1
    page.screenshot(path=str(tmp_path / 'deep-time-fullscreen.png'))
    button.click()
    page.wait_for_function("document.querySelector('.history-frame-shell .map-fullscreen-toggle').getAttribute('aria-pressed') === 'false'")
