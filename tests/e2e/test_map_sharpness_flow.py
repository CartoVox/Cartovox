"""Default sharp maps at opening, Retina zoom, reuse and explicit refinement."""
import pytest

pytestmark = pytest.mark.e2e

READY = """() => state.mapViewportDrawing?.view === state.activeLayer
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""


def _projection(page, projection, sharp=False):
    page.locator('#map-projection-select').select_option(projection)
    page.wait_for_function("""wanted => {
      const control = document.querySelector('#map-projection-select');
      const image = document.querySelector('#active-map-img');
      return AtlasMapProjection.activeId() === wanted.projection
        && !control.disabled && control.getAttribute('aria-busy') !== 'true'
        && image.complete && image.naturalWidth > 0
        && (!wanted.sharp || (""" + READY + """)());
    }""", arg={'projection': projection, 'sharp': sharp}, timeout=90_000)


def _plain(atlas_page):
    # This fixture deliberately saves Equal Earth. Keep that coverage, then
    # choose the projection whose tiles are being tested through the live UI.
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.locator('#map-view-menu > summary').click()
    _projection(page, 'equirectangular')
    page.locator('#map-view-menu > summary').click()


@pytest.mark.parametrize("pixel_ratio", [1, 2])
def test_open_zoom_pan_turn_and_reopen_are_sharp(atlas_page, tmp_path, pixel_ratio):
    page = atlas_page.page
    requested = []
    page.on('request', lambda request: requested.append(request.url)
            if '/map-tile?' in request.url else None)
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    assert page.evaluate('AtlasMapProjection.activeId()') == 'equal-earth'
    page.wait_for_function('document.getElementById("active-map-img").complete && !state.mapDetailDebounceTimer')
    page.wait_for_function(READY, timeout=90_000)
    alignment = page.evaluate("""() => {
      const image=document.getElementById('active-map-img');
      const view=state.mapCatalog.find(v=>v.id===state.activeLayer);
      const expected=AtlasMapGeometry.geoRectForImage(image, view.geo_frame);
      const actual=document.querySelector('.map-sharp-layer').getBoundingClientRect();
      return Math.max(...['left','top','width','height'].map(k=>Math.abs(actual[k]-expected[k])));
    }""")
    assert alignment < 1.5
    original = page.locator('#active-map-img').get_attribute('src')
    assert page.evaluate('devicePixelRatio') == pixel_ratio
    # The GPU draws the shore itself. Rivers on both paths, and
    # coasts on picture tiles, retain their screen-width SVG strokes.
    if not page.locator('.map-gpu-ground').count():
        assert page.locator('.map-sharp-layer svg path').count() > 0
    assert page.evaluate('''Array.from(document.querySelectorAll('.map-sharp-layer svg path'))
      .every(p=>p.getAttribute('vector-effect') === 'non-scaling-stroke')''')
    page.locator('#map-viewport').screenshot(path=str(tmp_path / f'opening-dpr{pixel_ratio}.png'))
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    result = page.evaluate("""() => ({drawing:state.mapViewportDrawing,
      width:document.getElementById('active-map-img').getBoundingClientRect().width,
      simulation:state.mapCatalog.find(v=>v.id===state.activeLayer).resolution.simulation_dimensions,
      zoom:state.mapZoom})""")
    assert result['drawing']['width'] >= result['width'] * pixel_ratio
    assert result['drawing']['tiles'] <= 160
    assert result['zoom'] == 6
    # The ink's width on screen is its own whatever the zoom; its group is
    # laid out at its scale on screen (map-tiles.js fit), so the zoom since
    # is all its stroke undoes.
    assert page.evaluate("""() => Array.from(document.querySelectorAll('.map-sharp-layer path'))
      .every(p=>Math.abs(Number(p.getAttribute('stroke-width')) * state.mapZoom
        / Number(p.closest('.map-sharp-group').dataset.scale) - Number(p.dataset.inkWidth)) < .001)""")
    # Zoom redraws the region without replacing the coordinate-reference sheet.
    assert page.locator('#active-map-img').get_attribute('src') == original
    page.locator('#map-viewport').screenshot(path=str(tmp_path / f'zoom6-dpr{pixel_ratio}.png'))
    page.evaluate('state.mapPan.x += 180; updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    _plain(atlas_page)
    page.wait_for_function(READY, timeout=90_000)
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    page.evaluate('AtlasMapProjection.setCentre(175); document.dispatchEvent(new CustomEvent("cartovox:map-turned")); updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    assert page.evaluate('state.mapZoom') == 6
    # A second visit to the same fit view uses held tile objects.
    page.evaluate('AtlasMapProjection.setCentre(0); state.mapZoom = 1; state.mapPan = {x:0,y:0}; updateMapTransform()')
    page.wait_for_function(READY, timeout=90_000)
    page.evaluate('selectMapView("biomes")')
    page.wait_for_function(READY, timeout=90_000)
    requested.clear()
    page.evaluate('selectMapView("relief")')
    page.wait_for_function(READY, timeout=90_000)
    assert not requested, requested
    assert 'simulation' in page.locator('#map-resolution-summary').inner_text()


def test_manual_detail_filters_projection_fallback_and_refinement(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    _plain(atlas_page)
    page.wait_for_function(READY, timeout=90_000)
    page.locator('#map-view-menu > summary').click()
    detail = page.locator('#map-detail-select')
    assert detail.input_value() == 'auto'
    detail.select_option('original')
    page.wait_for_function('!document.querySelector(".map-sharp-layer")')
    detail.select_option('2')
    page.wait_for_function("""() => document.querySelector('#active-map-img').src.includes('scale=2')
      && !state.mapDetailPending""", timeout=90_000)
    assert page.locator('.map-sharp-layer').count() == 0
    detail.select_option('auto')
    page.wait_for_function(READY, timeout=90_000)
    _projection(page, 'equal-earth', sharp=True)
    assert page.evaluate('AtlasMapProjection.activeId()') == 'equal-earth'
    detail.select_option('original')
    page.wait_for_function('!document.querySelector(".map-sharp-layer") && !state.mapDetailPending')
    detail.select_option('auto')
    page.wait_for_function(READY, timeout=90_000)
    _projection(page, 'equirectangular', sharp=True)
    page.evaluate('selectMapView("biomes")')
    page.wait_for_function(READY, timeout=90_000)
    # The existing filter controls are respected by every terrain/vector tile.
    page.evaluate("""() => {
      const v=state.mapCatalog.find(v=>v.id==='biomes');
      const f=dynamicMapFilter(v); f.selected.clear(); f.overlays.rivers=false;
      refreshActiveDynamicMap();
    }""")
    page.wait_for_function(READY, timeout=90_000)
    assert page.locator('.map-sharp-layer [data-geography="rivers"]').count() == 0
    page.evaluate('selectMapView("relief")')
    page.wait_for_function(READY, timeout=90_000)
    # Detail preview is the Map aids cell; the second link to it under
    # Sharpen as I zoom went (UI audit 1.1). Map appearance is still open
    # from the Detail select above.
    assert page.locator('#map-view-menu').evaluate('(el)=>el.open')
    page.locator('#btn-map-hd').click()
    assert not page.locator('#map-view-menu').evaluate('(el)=>el.open')
    # Asking for richer terrain starts the existing selection flow; it does
    # not immediately generate or change the world's saved fields.
    assert page.locator('.map-hd-select').is_visible()


def test_failed_tiles_keep_a_usable_saved_map(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    rejected = []
    def reject(route):
        rejected.append(route.request.url)
        route.fulfill(status=409, content_type='application/json', body='{"error":"world changed"}')
    # Only the deliberately injected HTTP conflicts are expected errors.
    page.on('console', lambda _message: atlas_page.failures.console_errors.__setitem__(
        slice(None), [e for e in atlas_page.failures.console_errors if 'status of 409' not in e]))
    page.route('**/map-tile?**', reject)
    atlas_page.open_fixture_world()
    _plain(atlas_page)
    page.wait_for_function("""() => state.mapTilesLost && !state.mapDetailPending
      && document.querySelector('#active-map-img').complete
      && document.querySelector('#active-map-img').naturalWidth > 0
      && document.querySelector('#map-detail-status').textContent.includes('showing the saved map')
      && !document.querySelector('.map-sharp-layer')""",
      timeout=90_000)
    assert rejected
    assert page.locator('.map-sharp-layer').count() == 0
