"""Presentation saves own map drawing through the real metadata handover."""
import hashlib

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('control,value', [('map-projection-select', 'equirectangular'),
    ('map-style-select', 'dusk'), ('map-shallows-select', 'flat')])
def test_saved_presentation_keeps_old_tiles_paused_until_maps_open(atlas_page, control, value):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    page.wait_for_function("""() => !state.mapDetailPending && !state.mapDetailDebounceTimer
      && document.querySelector('.map-sharp-layer .map-sharp-tile')""", timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    held, tiles = [], []
    pattern = '**/api/worlds/*/presentation'

    def save_then_hold(route):
        if route.request.method == 'PATCH':
            response = route.fetch()
            assert response.ok
            held.append((route, response))
        else:
            route.continue_()

    page.route(pattern, save_then_hold)
    page.expose_function('__presentationResponseHeld', lambda: bool(held))
    def observe_tile_fetch(request):
        # The World renderer fetches its raster and geography together and
        # displays blob URLs. Browser image requests for other views can
        # repeat during the hold without scheduling a World-map tile batch.
        if request.resource_type in ('fetch', 'xhr') and '/map-tile?' in request.url:
            tiles.append(request.url)

    page.on('request', observe_tile_fetch)
    try:
        with page.expect_request(lambda request: request.method == 'PATCH'
                                 and request.url.endswith('/presentation')):
            page.locator('#' + control).select_option(value)
        # The dispatched request alone precedes the real fetched response.
        # Observe that retained route/response through a test-only read bridge.
        page.evaluate("""async () => {
          const deadline = performance.now() + 5000;
          while (!await window.__presentationResponseHeld()) {
            if (performance.now() >= deadline) throw Error('The fetched presentation response was not retained');
            await new Promise(resolve => requestAnimationFrame(resolve));
          }
        }""")
        assert len(held) == 1
        expect(page.locator('#' + control)).to_be_disabled()
        # The metadata has changed on disk, while the old sheet is still
        # displayed. Both zoom and pan would otherwise schedule stale tiles.
        page.evaluate('state.mapZoom = 6; updateMapTransform()')
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        # scheduleAuto sets its 180 ms debounce synchronously when unpaused.
        # No pending timer/request proves zoom did not queue an old-sheet draw.
        assert page.evaluate('!state.mapDetailPending && !state.mapDetailDebounceTimer')
        page.evaluate('state.mapPan.x += 100; updateMapTransform()')
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        assert page.evaluate('!state.mapDetailPending && !state.mapDetailDebounceTimer')
        observed = list(tiles)
    finally:
        for route, response in held:
            route.fulfill(response=response)
        page.unroute(pattern, save_then_hold)
        page.remove_listener('request', observe_tile_fetch)
    expect(page.locator('#' + control)).to_be_enabled(timeout=90_000)
    page.wait_for_function("""() => document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
      && document.querySelector('#active-map-img').complete
      && document.querySelector('#active-map-img').naturalWidth > 0
      && !state.mapDetailPending && !state.mapDetailDebounceTimer""", timeout=90_000)
    field = {'map-projection-select': 'projection', 'map-style-select': 'map_style',
             'map-shallows-select': 'shallows'}[control]
    assert page.evaluate('field => state.mapPresentation[field]', field) == value
    assert observed == [], observed
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before
