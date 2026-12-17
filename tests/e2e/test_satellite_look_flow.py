"""The Satellite map look: switch to it, zoom, clouds on and off, the night
side and its hour, export, and back to the default look, with the saved
world untouched."""
import hashlib
import io
from urllib.parse import parse_qs, urlencode, urlsplit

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
    # The season's kinds of cloud are named after the cover (TP-2).
    expect(page.locator('#map-satellite-status')).to_contain_text('Kinds:')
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

    # Clouds off and on again, then another season. The season's snow still
    # reads the season; with it off too, the season has nothing to choose.
    page.locator('#map-satellite-clouds').uncheck()
    expect(layer).to_be_hidden()
    expect(page.locator('#map-satellite-season')).to_be_enabled()
    snow = page.locator('#map-snow-layer')
    expect(snow).to_have_attribute('data-state', 'ready', timeout=90_000)
    assert 'satellite-snow' in snow.locator('img.is-shown').get_attribute('src')
    page.locator('#map-satellite-snow').uncheck()
    expect(snow).to_be_hidden()
    expect(page.locator('#map-satellite-season')).to_be_disabled()
    page.locator('#map-satellite-snow').check()
    page.locator('#map-satellite-clouds').check()
    expect(layer).to_be_visible()
    page.locator('#map-satellite-season').select_option('spring')
    page.wait_for_function("""() => {
      const shown = document.querySelector('#map-cloud-layer img.is-shown');
      return shown && shown.getAttribute('src').includes('season=spring')
        && document.getElementById('map-cloud-layer').dataset.state === 'ready';
    }""", timeout=90_000)

    # The edge glow lies just beyond the sheet's box.
    edge = page.locator('#map-edge-layer')
    expect(edge).to_have_attribute('data-state', 'ready', timeout=90_000)
    assert float(edge.evaluate('el => parseFloat(el.style.width)')) > box[0]

    # Night: the far side darkens for the season's date at the author's hour,
    # with its towns lit; it moves only when the hour does.
    night = page.locator('#map-satellite-night')
    hour = page.locator('#map-satellite-hour')
    expect(hour).to_be_disabled()
    night_layer = page.locator('#map-night-layer')
    expect(night_layer).to_be_hidden()
    night.check()
    expect(night_layer).to_have_attribute('data-state', 'ready', timeout=90_000)
    expect(night_layer).to_be_visible()
    expect(hour).to_be_enabled()
    expect(page.locator('#map-satellite-status')).to_contain_text('towns lit', timeout=30_000)
    first = page.locator('#map-night-layer img.is-shown').get_attribute('src')
    assert 'satellite-night' in first and 'season=spring' in first and 'hour=' in first
    label = page.locator('#map-satellite-hour-label').text_content()
    # Nothing in the controls is cut off, and they pass axe, with Night on.
    from axe_probe import audit
    from clipped_text import format_rows, scan
    clipped = scan(page)
    assert not clipped, format_rows(clipped)
    audit(page, tmp_path / 'axe.json')
    hour.fill('12')
    page.wait_for_function("""first => {
      const shown = document.querySelector('#map-night-layer img.is-shown');
      return shown && shown.getAttribute('src') !== first
        && document.getElementById('map-night-layer').dataset.state === 'ready';
    }""", arg=first, timeout=90_000)
    assert page.locator('#map-satellite-hour-label').text_content() != label
    assert page.evaluate('AtlasMapSatellite.instance.settings().hourStep') == 12
    # Reduced motion: the night is swapped, never faded.
    page.emulate_media(reduced_motion='reduce')
    assert page.evaluate("""parseFloat(getComputedStyle(document.querySelector('#map-night-layer img'))
      .transitionDuration) || 0""") < 0.01
    page.emulate_media(reduced_motion='no-preference')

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
    # The night came with it: the same sheet asked for without it is brighter.
    href = link.get_attribute('href')
    assert 'night=' in href and 'night_season=spring' in href and 'edge=1' in href
    query = parse_qs(urlsplit(href).query, keep_blank_values=True)
    query.pop('night')
    daylit = page.request.get(atlas_page.server.url.rstrip('/') + urlsplit(href).path + '?'
                              + urlencode(query, doseq=True))
    assert daylit.ok
    day = Image.open(io.BytesIO(daylit.body())).convert('L')
    assert sum(day.getdata()) > sum(clouded.convert('L').getdata())
    page.locator('#map-download-menu > summary').click()

    # Night off again: the layer goes, the hour rests.
    page.locator('#map-view-menu > summary').click()
    night.uncheck()
    expect(night_layer).to_be_hidden()
    expect(hour).to_be_disabled()

    # Back to the default look: no clouds, no satellite controls.
    _choose_look(page, 'natural')
    expect(controls).to_be_hidden()
    expect(layer).to_be_hidden()
    expect(edge).to_be_hidden()
    expect(page.locator('#map-viewport')).to_have_attribute('data-map-look', '')
    expect(page.locator('#map-shallows-select')).to_be_enabled()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


def test_satellite_controls_are_whole_and_pass_axe_in_german_and_the_light_theme(atlas_page, tmp_path):
    """German labels run longest, and the light theme recolours the page
    but not the dark dock the controls sit in: both are checked with the
    clouds alone and with the night side on."""
    from axe_probe import audit
    from clipped_text import format_rows, scan
    page = atlas_page.page
    page.evaluate("""() => {
      const key = 'cartovox.appPreferences.v1';
      const prefs = JSON.parse(localStorage.getItem(key) || '{}');
      prefs.appearance = { ...(prefs.appearance || {}), language: 'de' };
      localStorage.setItem(key, JSON.stringify(prefs));
    }""")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.set_theme('light')
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    _choose_look(page, 'satellite')
    expect(page.locator('#map-cloud-layer')).to_have_attribute('data-state', 'ready', timeout=90_000)
    rows = scan(page)
    page.locator('#map-satellite-night').check()
    expect(page.locator('#map-night-layer')).to_have_attribute('data-state', 'ready', timeout=90_000)
    expect(page.locator('#map-satellite-status')).not_to_be_empty(timeout=30_000)
    rows += scan(page)
    audit(page, tmp_path / 'axe.json')
    page.locator('#map-satellite-night').uncheck()
    _choose_look(page, 'natural')
    assert not rows, format_rows(rows)
