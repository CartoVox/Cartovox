"""Sculpt opens over the map, which keeps its size and its camera."""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e

# The stage itself is transformed by the camera. Use its untransformed layout
# for the full-stage check and the actual image on screen for the camera.
MIDDLE = """() => {
  const viewport = document.getElementById('map-viewport');
  const bounds = viewport.getBoundingClientRect();
  const stage = document.getElementById('map-container');
  const image = document.getElementById('active-map-img');
  const frame = AtlasEditorBridge.currentGeoFrame();
  const plate = AtlasMapGeometry.geoRectForImage(image, frame);
  const point = AtlasMapGeometry.pointToLatLon(
    plate, bounds.left + bounds.width / 2, bounds.top + bounds.height / 2);
  return {
    point, sheet: plate.width, zoom: state.mapZoom, pan: {...state.mapPan},
    world: state.activeWorldId, view: state.activeLayer,
    projection: AtlasMapProjection.activeId(),
    centre: AtlasMapProjection.centreLongitude(),
    stage: [stage.offsetLeft, stage.offsetTop, stage.offsetWidth, stage.offsetHeight],
    viewport: [0, 0, viewport.clientWidth, viewport.clientHeight],
  };
}"""

AIM = """([lat, lon, zoom]) => {
  const image = document.getElementById('active-map-img');
  const stage = document.getElementById('map-container');
  const frame = AtlasEditorBridge.currentGeoFrame();
  const plate = AtlasMapGeometry.geoRectInLayout(image, frame);
  const point = AtlasMapGeometry.latLonToPoint(plate, lat, lon);
  state.mapZoom = zoom;
  state.mapPan = {
    x: (stage.clientWidth / 2 - point.x) * zoom,
    y: (stage.clientHeight / 2 - point.y) * zoom,
  };
  updateMapTransform();
}"""


def assert_view_anchored(now, before):
    assert now['stage'] == pytest.approx(now['viewport'], abs=1), now
    for field in ('world', 'view', 'projection', 'centre'):
        assert now[field] == before[field], now
    assert now['point'] == pytest.approx(before['point'], abs=0.5), now
    if before['zoom'] > 1:
        assert now['sheet'] == pytest.approx(before['sheet'], abs=2), now
    else:
        assert now['zoom'] == 1 and now['pan'] == {'x': 0, 'y': 0}, now


@pytest.mark.viewports('desktop', 'laptop', reason='the wide layout opens Sculpt over the map')
def test_the_sculptor_opens_without_moving_the_view(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('equal-earth')
    page.wait_for_function("""() => AtlasMapProjection.activeId() === 'equal-earth'
        && document.getElementById('active-map-img').src.includes('projection=equal-earth')""")
    atlas_page.wait_for_map_ready()
    if page.locator('#map-view-menu[open]').count():
        page.locator('#map-view-menu > summary').click()

    lat, lon, zoom = 12, 40, 3
    page.evaluate(AIM, [lat, lon, zoom])
    atlas_page.wait_for_map_ready()
    before = page.evaluate(MIDDLE)
    assert before['point'] == pytest.approx({'lat': lat, 'lon': lon}, abs=0.5)
    assert before['zoom'] == zoom

    raise_sculptor(page)
    atlas_page.wait_for_map_ready()
    opened = page.evaluate(MIDDLE)
    assert opened['stage'] == pytest.approx(before['stage'], abs=1), 'the map gives up no room'
    assert_view_anchored(opened, before)

    page.locator('#btn-close-sculptor').click()
    page.wait_for_function("() => !document.getElementById('editor-toolbar').open")
    atlas_page.wait_for_map_ready()
    restored = page.evaluate(MIDDLE)
    assert restored['stage'] == pytest.approx(before['stage'], abs=1)
    assert_view_anchored(restored, before)


@pytest.mark.viewports('desktop', reason='one wide window shows the fitted case')
def test_a_fitted_map_stays_fitted_beside_the_sculptor(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    before = page.evaluate(MIDDLE)
    assert before['zoom'] == 1
    assert before['pan'] == {'x': 0, 'y': 0}

    raise_sculptor(page)
    atlas_page.wait_for_map_ready()
    assert_view_anchored(page.evaluate(MIDDLE), before)
