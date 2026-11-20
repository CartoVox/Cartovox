"""Ground at the datum stays water when an author changes Sculpt tools."""
import pytest

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def test_flatten_to_sea_level_stays_water_across_tool_switches(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('flatten')
    page.wait_for_function('window.mapEditor.live?.ready')
    page.locator('#editor-target-input').fill('0')
    page.locator('#editor-target-input').dispatch_event('change')
    page.locator('#editor-radius-slider').fill('1000')
    page.locator('#editor-hardness-slider').fill('1')
    page.locator('#btn-minimize-sculptor').click()
    point = page.evaluate("""() => window.AtlasMapGeometry.latLonToPoint(
      window.AtlasMapGeometry.geoRectForImage(document.getElementById('active-map-img'),
        window.AtlasEditorBridge.currentGeoFrame()), -3.75, 3.75)""")
    page.mouse.click(point['x'], point['y'])
    page.wait_for_function("""() => window.mapEditor.previewStatus === 'ready'
      && window.mapEditor.live.summary().land_to_sea_cells > 0""")
    initial = page.evaluate("""() => {
      const live = window.mapEditor.live;
      const i = 12 * live.grid.w + 24;
      return {height:live.current()[i], lost:live.summary().land_to_sea_cells,
        colour:Array.from(live.colour.slice(i*4,i*4+4)),
        count:window.mapEditor.pendingEdits.elevation_nudges.length};
    }""")
    assert initial['height'] == 0
    # Hillshade scales the natural palette's sea-level colour equally in RGB.
    from world.map_appearance import ramp_stops
    _, sea = ramp_stops('natural')
    elevation, shore = sea[-1]
    assert elevation == initial['height']
    red, green, blue, alpha = initial['colour']
    shade = green / shore[1]
    assert 0.7 <= shade <= 1.2 and alpha == 255
    assert [red, green, blue] == pytest.approx([channel * shade for channel in shore], abs=1)
    page.locator('#btn-minimize-sculptor').click()
    assert f"{initial['lost']} become sea" in page.locator('#sculpt-preview-summary').inner_text()

    for tool in ('settlement', 'flatten'):
        page.get_by_label('Sculpt tool', exact=True).select_option(tool)
        assert page.locator('#sculpt-live-canvas').is_visible()
        state = page.evaluate("""() => {
          const live = window.mapEditor.live;
          const i = 12 * live.grid.w + 24;
          return {height:live.current()[i], lost:live.summary().land_to_sea_cells,
            colour:Array.from(live.colour.slice(i*4,i*4+4)),
            count:window.mapEditor.pendingEdits.elevation_nudges.length};
        }""")
        assert state == initial
