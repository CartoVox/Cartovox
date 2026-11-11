"""Zoom that keeps going: the World map sharpens the ground on screen by
itself (View, Sharpen as I zoom), with no rectangle to draw.

Zoomed in past the saved cells on the flat map, the view is laid over with
finer ground as soon as the map is still; a small pan keeps the plate it has
and asks for nothing, a pan back finds the plate kept, and the saved world
is unchanged. The plate lies under every overlay, its lines drawn at the
screen's pixels. On a curved map it is warped onto the sheet as the map is.
The land views (soils, Köppen climates and the rest) are sharpened too.
Turned off, the map is the saved cells, magnified, as before.
"""
import hashlib

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

READY = """() => state.mapViewportDrawing?.view === state.activeLayer
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""

# Put the plate fraction (fx, fy) at the middle of the map at a zoom.
CENTRE = """([fx, fy, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const x = plate.left + fx * plate.width, y = plate.top + fy * plate.height;
  state.mapZoom = zoom;
  state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
  updateMapTransform();
}"""

# The map is still and has what this view will show (one of `wanted`).
SETTLED = """(wanted) => {
  const sharpen = window.AtlasMapSharpen?.instance;
  return Boolean(sharpen && sharpen.settled() && wanted.includes(sharpen.status().state)
    && !state.mapDetailPending && !state.mapDetailDebounceTimer);
}"""

# The plate on screen covers the whole map viewport.
COVERS = """() => {
  const plate = document.querySelector('.map-sharpen-layer .map-sharpen-plate');
  if (!plate) return false;
  const view = document.getElementById('map-viewport').getBoundingClientRect();
  const box = plate.getBoundingClientRect();
  return box.left <= view.left + 1 && box.right >= view.right - 1
    && box.top <= view.top + 1 && box.bottom >= view.bottom - 1;
}"""

STATS = "() => AtlasMapSharpen.instance.stats()"


def _saved(world_dir):
    """Every saved file's hash, less the caches the map draws into and the
    open window's edit-session lease (world/edit_session.py)."""
    from world.edit_session import FILENAME
    from world.storage import classify_path
    return {str(path.relative_to(world_dir)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(world_dir.rglob('*')) if path.is_file()
            and path.name != FILENAME
            and classify_path(str(path.relative_to(world_dir))) != 'derived_cache'}


def _aim(page, fx, fy, zoom, wanted='sharp'):
    page.evaluate(CENTRE, [fx, fy, zoom])
    page.wait_for_function(SETTLED, arg=[wanted], timeout=120_000)


def _sharpened(page, fx, fy, zoom):
    """Zoom in from `zoom` until the view is sharpened: a tall phone view
    is narrow enough for one window only at a deeper zoom than a desk's."""
    while zoom <= 16:
        page.evaluate(CENTRE, [fx, fy, zoom])
        page.wait_for_function(SETTLED, arg=['sharp', 'unavailable'], timeout=120_000)
        if page.evaluate('AtlasMapSharpen.instance.status().state') == 'sharp':
            return zoom
        zoom *= 1.5
    raise AssertionError('the view was never sharpened')


def _view_menu(page, open_=True):
    menu = page.locator('#map-view-menu')
    if (menu.get_attribute('open') is not None) != open_:
        menu.locator('> summary').click()


def test_zooming_in_sharpens_the_view_by_itself_and_keeps_the_world(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world_dir = atlas_page.server.world_dir
    atlas_page.open_fixture_world()
    page.wait_for_function(READY, timeout=90_000)
    # The fixture opens in Equal Earth: zoomed in, the view is sharpened on
    # the curved map too, the window warped onto the sheet in its pieces.
    page.wait_for_function("() => window.AtlasMapSharpen?.instance", timeout=60_000)
    # A view a little too wide for one window asks for a little more zoom;
    # it does not offer to switch the projection.
    offer = page.locator('.map-real-detail')
    for zoom in (2, 2.5, 3, 4, 5):
        page.evaluate(CENTRE, [0.42, 0.45, zoom])
        page.wait_for_function(SETTLED, arg=['sharp', 'unavailable'], timeout=120_000)
        if page.evaluate('AtlasMapSharpen.instance.reason()') == 'wide' and offer.is_visible():
            expect(offer).to_contain_text('Zoom in a little more to sharpen it')
            expect(offer.get_by_role('button', name='Stretch and show real detail')).to_be_hidden()
    _sharpened(page, 0.42, 0.45, 6)
    assert page.evaluate(COVERS), 'the warped plate covers the whole view'
    assert page.evaluate("document.querySelectorAll('.map-sharpen-plate .map-sharpen-piece').length") >= 1
    expect(offer).to_be_hidden()
    # On the flat map the switch is in View, on.
    _view_menu(page)
    toggle = page.locator('#map-sharpen-zoom')
    expect(toggle).to_be_checked()
    expect(toggle).to_be_enabled()
    page.locator('#map-projection-select').select_option('equirectangular')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equirectangular'
      && !document.querySelector('#map-projection-select').disabled""", timeout=90_000)
    _view_menu(page, False)
    page.wait_for_function(READY, timeout=90_000)
    before = _saved(world_dir)

    # The whole world on screen is not a close look.
    _aim(page, 0.42, 0.45, 1, wanted='unavailable')
    # While a plate is being made, the resolution line says it is coming.
    held, released = [], []

    def hold(route):
        if released:
            route.continue_()
        else:
            held.append(route)

    page.route('**/downscale/sharpen?*', hold)
    page.evaluate(CENTRE, [0.42, 0.45, 6])
    page.wait_for_function("() => ['loading', 'unavailable'].includes(AtlasMapSharpen.instance.status().state)"
                           " && AtlasMapSharpen.instance.status().reason !== 'coarse'", timeout=60_000)
    if page.evaluate('AtlasMapSharpen.instance.status().state') == 'loading':
        expect(page.locator('#map-resolution-summary')).to_contain_text('sharpening')
    released.append(True)
    for route in held:
        route.continue_()
    page.unroute('**/downscale/sharpen?*', hold)
    # Zoomed in, the view is sharpened without anything to click, and the
    # card has nothing to offer.
    zoom = _sharpened(page, 0.42, 0.45, 6)
    assert page.evaluate(COVERS), 'the sharpened plate covers the whole view'
    expect(offer).to_be_hidden()
    expect(page.locator('#map-resolution-summary')).to_contain_text('sharpened')
    # The plate is ground: first in the stage after the map's picture, under
    # every overlay, and laid out at its size on screen so its lines are
    # drawn at the screen's pixels at any zoom.
    layout = page.evaluate("""() => {
      const layer = document.querySelector('.map-sharpen-layer');
      const plate = layer.querySelector('.map-sharpen-plate');
      return { after: layer.previousElementSibling?.id, z: getComputedStyle(layer).zIndex,
               scale: new DOMMatrix(getComputedStyle(plate).transform).a, zoom: state.mapZoom,
               lines: plate.querySelectorAll('path[vector-effect="non-scaling-stroke"]').length };
    }""")
    assert layout['after'] == 'active-map-img' and layout['z'] == '1', layout
    assert abs(layout['scale'] * layout['zoom'] - 1) < 1e-4, layout

    # Deeper, finer: a new window, coarse first if nothing covers the view.
    first = page.evaluate(STATS)
    zoom *= 2
    _aim(page, 0.42, 0.45, zoom)
    deeper = page.evaluate(STATS)
    assert page.evaluate('AtlasMapSharpen.instance.status().scale') >= 4
    assert 2 <= deeper['requests'] - first['requests'] <= 3
    assert page.evaluate(COVERS)
    # A small pan stays inside the window: nothing is asked for.
    page.evaluate('state.mapPan.x += 25; state.mapPan.y -= 15; updateMapTransform()')
    page.wait_for_function(SETTLED, arg=['sharp'], timeout=60_000)
    assert page.evaluate(STATS)['requests'] == deeper['requests']
    assert page.evaluate(COVERS)
    # A pan to other ground asks for its window; a pan back finds the first
    # one kept.
    _aim(page, 0.52, 0.45, zoom)
    moved = page.evaluate(STATS)
    assert moved['requests'] > deeper['requests']
    _aim(page, 0.42, 0.45, zoom)
    back = page.evaluate(STATS)
    assert back['requests'] == moved['requests'] and back['reused'] > moved['reused']
    assert back['cachedBytes'] <= page.evaluate('AtlasMapSharpen.CACHE_BYTES')

    # Turned off from View, the map is its saved cells again, magnified.
    _view_menu(page)
    toggle.uncheck()
    _view_menu(page, False)
    page.wait_for_function(SETTLED, arg=['off'], timeout=60_000)
    assert page.evaluate("document.querySelector('.map-sharpen-layer .map-sharpen-plate')") is None
    expect(page.locator('#map-resolution-summary')).to_contain_text('magnified')
    assert page.evaluate("localStorage.getItem('cartovox.mapSharpen')") == 'off'
    # Back on, the view's plate is found kept.
    _view_menu(page)
    toggle.check()
    _view_menu(page, False)
    page.wait_for_function(SETTLED, arg=['sharp'], timeout=60_000)
    assert page.evaluate(STATS)['requests'] == back['requests']

    # The biomes are sharpened too: the relief's plate goes at once, and the
    # window's own biomes, drawn as the biome map draws them, come in its
    # place, with its coast and rivers as lines.
    page.evaluate("selectMapView('biomes')")
    page.wait_for_function("() => state.activeLayer === 'biomes'", timeout=60_000)
    page.wait_for_function(SETTLED, arg=['sharp'], timeout=120_000)
    biomes = page.evaluate("""() => {
      const plate = document.querySelector('.map-sharpen-layer .map-sharpen-plate');
      return { view: plate?.dataset.view, count: document.querySelectorAll('.map-sharpen-plate').length,
               coast: plate?.querySelectorAll('path[data-geography="coastline"]').length || 0 };
    }""")
    assert biomes['view'] == 'biomes' and biomes['count'] == 1, biomes
    assert page.evaluate(COVERS)
    # Back on the relief, its plate is found kept.
    asked = page.evaluate(STATS)['requests']
    page.evaluate("selectMapView('relief')")
    page.wait_for_function("() => state.activeLayer === 'relief'", timeout=60_000)
    page.wait_for_function(SETTLED, arg=['sharp'], timeout=60_000)
    assert page.evaluate(STATS)['requests'] == asked
    assert page.evaluate("document.querySelector('.map-sharpen-plate')?.dataset.view") == 'relief'
    # So is the temperature map wherever its view fits one window (on the
    # phone the view it opens at is wider).
    page.evaluate("selectMapView('temperature')")
    page.wait_for_function("() => state.activeLayer === 'temperature'", timeout=60_000)
    page.wait_for_function(SETTLED, arg=['sharp', 'unavailable'], timeout=120_000)
    shown = page.evaluate("document.querySelector('.map-sharpen-plate')?.dataset.view || ''")
    if page.evaluate('AtlasMapSharpen.instance.status().state') == 'sharp':
        assert shown == 'temperature' and page.evaluate(COVERS)
    else:
        assert shown == ''
    # A land view read off the same finer ground: the first of them this
    # world draws (the terrain's roughness needs only its heights).
    land = page.evaluate("""() => ['koppen', 'soils', 'vegetation_types', 'rugosity']
      .find(id => state.mapCatalog.some(view => view.id === id && view.available))""")
    assert land
    page.evaluate(f"selectMapView('{land}')")
    page.wait_for_function(f"() => state.activeLayer === '{land}'", timeout=60_000)
    page.wait_for_function(SETTLED, arg=['sharp', 'unavailable'], timeout=120_000)
    if page.evaluate('AtlasMapSharpen.instance.status().state') == 'sharp':
        assert page.evaluate("document.querySelector('.map-sharpen-plate')?.dataset.view") == land
        assert page.evaluate(COVERS)
    else:
        assert page.evaluate('AtlasMapSharpen.instance.status().reason') != 'failed'
    # Nothing was saved: the ground and every saved file are as they were.
    assert _saved(world_dir) == before
