"""A finished measurement's instruments: its profile, a tower's viewshed and a
beacon chain along it; and a viewshed at any clicked point."""
import pytest
from playwright.sync_api import expect

from world import map_measurements

pytestmark = pytest.mark.e2e


def test_profile_viewshed_and_beacons_of_a_measurement(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.world_dir
    current = map_measurements.read(str(world))
    map_measurements.save(str(world), {**{k: v for k, v in current.items() if k != 'exists'}, 'sequence': 1, 'items': [
        {'id': 'm1', 'number': 1, 'name': 'Old road', 'colour': 0, 'closed': False, 'hidden': False,
         'points': [{'lat': 10.0, 'lon': 10.0}, {'lat': 12.0, 'lon': 14.0}, {'lat': 11.0, 'lon': 18.0}]}]})
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-map-measure')
    instruments = page.locator('#map-measure-instruments')
    fold = page.locator('#btn-measure-instruments')
    if page.viewport_size['width'] < 900:
        # On a phone the instruments fold beside Done, so the map stays free.
        expect(instruments).to_be_hidden()
        fold.click()
        expect(fold).to_have_attribute('aria-expanded', 'true')
    else:
        expect(fold).to_be_hidden()
    # Without a selection only the viewshed at a click is offered: what reads
    # a measurement, the tower's height and Hide sight lines wait.
    expect(instruments).to_be_visible()
    expect(instruments.locator('[data-measure-instrument="profile"]')).to_be_hidden()
    expect(instruments.locator('[data-measure-instrument="profile"]')).to_be_disabled()
    expect(instruments.locator('[data-measure-instrument="hide"]')).to_be_hidden()
    expect(instruments.locator('.map-measure-instrument-options')).to_be_hidden()
    here = instruments.locator('[data-measure-instrument="sight-here"]')
    here.click()
    expect(here).to_have_attribute('aria-pressed', 'true')
    # Armed, the tower's height shapes the next reading, so it shows.
    expect(instruments.locator('.map-measure-instrument-options')).to_be_visible()
    page.wait_for_function("() => document.getElementById('active-map-img')?.naturalWidth > 0")
    spot = page.evaluate("""() => {
      const box = window.AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), window.AtlasEditorBridge.currentGeoFrame());
      for (let fy = 0.1; fy < 1; fy += 0.05) for (let fx = 0.1; fx < 1; fx += 0.05) {
        const x = box.left + box.width * fx, y = box.top + box.height * fy;
        if (document.elementFromPoint(x, y)?.closest('#map-container')
            && AtlasMapGeometry.pointToLatLon(box, x, y)) return [x, y];
      }
      return null;
    }""")
    assert spot, 'no free spot on the map'
    page.mouse.click(*spot)
    expect(page.locator('#map-measure-instrument-status')).to_contain_text('tower here sees')
    expect(page.locator('#measure-map-overlay .instrument-tower')).to_have_count(1)
    expect(here).to_have_attribute('aria-pressed', 'false')
    expect(instruments.locator('[data-measure-instrument="hide"]')).to_be_visible()
    # The click read a viewshed; it started no measurement.
    expect(page.locator('#map-measure-list .map-measure-item')).to_have_count(1)
    page.locator('#map-measure-list [data-measure-action="select"]').first.click()
    expect(instruments.locator('[data-measure-instrument="profile"]')).to_be_enabled()

    instruments.locator('[data-measure-instrument="profile"]').click()
    dialog = page.locator('#terrain-profile')
    expect(dialog).to_be_visible()
    expect(dialog.locator('#terrain-profile-facts dt')).not_to_have_count(0)
    expect(dialog.locator('#terrain-profile-image')).to_have_attribute('src', __import__('re').compile('format=svg'))
    page.wait_for_function("() => document.getElementById('terrain-profile-image').naturalWidth > 0")
    dialog.locator('[data-panel-close]').click()
    expect(dialog).to_be_hidden()

    instruments.locator('[data-measure-instrument="sight"]').click()
    expect(page.locator('#map-measure-instrument-status')).to_contain_text('tower on the first point')
    expect(page.locator('#measure-map-overlay .instrument-tower')).to_have_count(1)

    instruments.locator('[data-measure-instrument="beacons"]').click()
    expect(page.locator('#measure-map-overlay .instrument-link')).to_have_count(2)
    instruments.locator('[data-measure-instrument="hide"]').click()
    expect(page.locator('#measure-map-overlay .instrument-link')).to_have_count(0)
