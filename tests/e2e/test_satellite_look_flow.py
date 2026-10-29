"""The Satellite map look: switch to it, zoom, clouds on and off, export,
and back to the default look, with the saved world untouched."""
import hashlib
import io

import pytest
from PIL import Image
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _choose_look(page, look):
    with page.expect_request(lambda request: request.method == 'PATCH'
                             and request.url.endswith('/presentation')):
        page.locator('#map-style-select').select_option(look)
    page.wait_for_function("""look => state.mapPresentation?.map_style === look
      && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'
      && document.querySelector('#active-map-img').complete
      && document.querySelector('#active-map-img').naturalWidth > 0""", arg=look, timeout=90_000)


def test_satellite_look_with_clouds_zoom_export_and_back(atlas_page, tmp_path):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    controls = page.locator('#map-satellite-controls')
    expect(controls).to_be_hidden()

    _choose_look(page, 'satellite')
    expect(controls).to_be_visible()
    # The Satellite look colours its own water: no shallows to choose.
    expect(page.locator('#map-shallows-select')).to_be_disabled()
    expect(page.locator('#map-viewport')).to_have_attribute('data-map-look', 'satellite')
    layer = page.locator('#map-cloud-layer')
    expect(layer).to_have_attribute('data-state', 'ready', timeout=90_000)
    expect(layer).to_be_visible()
    expect(page.locator('#map-satellite-status')).to_contain_text('% cloud', timeout=30_000)
    shown = page.locator('#map-cloud-layer img.is-shown')
    assert 'season=midsummer' in shown.get_attribute('src')
    # Laid on the sheet's own box.
    box = page.evaluate("""() => {
      const plate = AtlasMapGeometry.geoRectInLayout(document.getElementById('active-map-img'), null);
      const layer = document.getElementById('map-cloud-layer');
      return [plate.width, parseFloat(layer.style.width), plate.height, parseFloat(layer.style.height)];
    }""")
    assert abs(box[0] - box[1]) < 1 and abs(box[2] - box[3]) < 1

    # Zoom in: the clouds give way to the ground, which sharpens in tiles
    # drawn as water and land with no coastline ink.
    page.evaluate('state.mapZoom = 6; updateMapTransform()')
    page.wait_for_function("""() => Number(document.getElementById('map-cloud-layer').style.opacity) < 0.5
      && document.querySelector('.map-sharp-layer .map-sharp-tile')
      && !state.mapDetailPending""", timeout=90_000)
    assert page.locator('.map-sharp-layer path[data-geography="coastline"]').count() == 0
    page.evaluate('state.mapZoom = 1; updateMapTransform()')
    page.wait_for_function("Number(document.getElementById('map-cloud-layer').style.opacity) === 1")

    # Clouds off and on again, then another season.
    page.locator('#map-satellite-clouds').uncheck()
    expect(layer).to_be_hidden()
    expect(page.locator('#map-satellite-season')).to_be_disabled()
    page.locator('#map-satellite-clouds').check()
    expect(layer).to_be_visible()
    page.locator('#map-satellite-season').select_option('spring')
    page.wait_for_function("""() => {
      const shown = document.querySelector('#map-cloud-layer img.is-shown');
      return shown && shown.getAttribute('src').includes('season=spring')
        && document.getElementById('map-cloud-layer').dataset.state === 'ready';
    }""", timeout=90_000)

    # Export what the author sees: the satellite sheet with the clouds in it.
    page.locator('#map-view-menu > summary').click()
    atlas_page.open_map_library()
    page.locator('#map-download-menu > summary').click()
    link = page.locator('#btn-download-current-map')
    page.wait_for_function("""() => document.getElementById('btn-download-current-map')
      .getAttribute('href').includes('clouds=spring')""")
    with page.expect_download(timeout=90_000) as download:
        link.click()
    path = tmp_path / 'satellite.png'
    download.value.save_as(path)
    clouded = Image.open(io.BytesIO(path.read_bytes())).convert('RGB')
    plain = page.request.get(atlas_page.server.url.rstrip('/')
                             + link.get_attribute('href').replace('clouds=spring', 'clouds='))
    assert plain.ok
    bare = Image.open(io.BytesIO(plain.body())).convert('RGB')
    assert clouded.size == bare.size
    # Clouds are white: the clouded sheet is brighter than the bare one.
    assert sum(clouded.convert('L').getdata()) > sum(bare.convert('L').getdata())
    page.locator('#map-download-menu > summary').click()

    # Back to the default look: no clouds, no satellite controls.
    page.locator('#map-view-menu > summary').click()
    _choose_look(page, 'natural')
    expect(controls).to_be_hidden()
    expect(layer).to_be_hidden()
    expect(page.locator('#map-viewport')).to_have_attribute('data-map-look', '')
    expect(page.locator('#map-shallows-select')).to_be_enabled()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before
