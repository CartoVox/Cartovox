"""Opening the Sculptor on a zoomed-in map keeps the place you were looking at.

The Sculptor docks beside the map and narrows its stage. The pan used to stay
put while the sheet shrank under it, so the view jumped somewhere else, often
past a pole; now the middle of the map holds its place and its size on
screen, and closing the Sculptor brings the view back. A fitted map stays
fitted.
"""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

# Where the middle of the map's own stage lies, in degrees, and the zoom.
MIDDLE = """() => {
  const viewport = document.getElementById('map-viewport').getBoundingClientRect();
  const stage = document.getElementById('map-container');
  const holder = stage.offsetParent.getBoundingClientRect();
  const x = holder.left + stage.offsetLeft + stage.offsetWidth / 2;
  const y = viewport.top + viewport.height / 2;
  const image = document.getElementById('active-map-img');
  const point = AtlasMapGeometry.pointToLatLon(AtlasMapGeometry.geoRectForImage(image, null), x, y);
  return { lat: point.lat, lon: point.lon, zoom: state.mapZoom,
           sheet: AtlasMapGeometry.geoRectForImage(image, null).width };
}"""

AIM = """([fx, fy, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const plate = AtlasMapGeometry.geoRectInLayout(image, null);
  const x = plate.left + fx * plate.width, y = plate.top + fy * plate.height;
  state.mapZoom = zoom;
  state.mapPan = { x: -(x - stage.clientWidth / 2) * zoom, y: -(y - stage.clientHeight / 2) * zoom };
  updateMapTransform();
}"""


@pytest.mark.viewports('desktop', 'laptop', reason='the Sculptor docks beside the map on wide windows')
def test_the_sculptor_docks_without_moving_the_view(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.evaluate(AIM, [0.62, 0.42, 3.0])
    before = page.evaluate(MIDDLE)
    raise_sculptor(page)
    page.wait_for_function(
        "w => document.getElementById('map-container').offsetWidth < w",
        arg=page.evaluate("document.getElementById('map-viewport').clientWidth"))
    docked = page.evaluate(MIDDLE)
    assert docked['lat'] == pytest.approx(before['lat'], abs=0.5)
    assert docked['lon'] == pytest.approx(before['lon'], abs=0.5)
    # The same ground per screen pixel: the sheet is as wide on screen.
    assert docked['sheet'] == pytest.approx(before['sheet'], rel=0.02)

    page.locator('#btn-open-sculptor').click()
    page.wait_for_function("() => !document.getElementById('editor-toolbar').open")
    back = page.evaluate(MIDDLE)
    assert back['lat'] == pytest.approx(before['lat'], abs=0.5)
    assert back['lon'] == pytest.approx(before['lon'], abs=0.5)
    assert back['zoom'] == pytest.approx(before['zoom'], rel=0.02)


@pytest.mark.viewports('desktop', reason='one wide window shows the fitted case')
def test_a_fitted_map_stays_fitted_beside_the_sculptor(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    page.wait_for_function(
        "w => document.getElementById('map-container').offsetWidth < w",
        arg=page.evaluate("document.getElementById('map-viewport').clientWidth"))
    assert page.evaluate('state.mapZoom') == 1
