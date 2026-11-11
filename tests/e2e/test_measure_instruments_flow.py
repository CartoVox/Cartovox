"""A finished measurement's instruments: its profile, a tower's viewshed and a
beacon chain along it."""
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
    expect(instruments).to_be_hidden()
    page.locator('#map-measure-list [data-measure-action="select"]').first.click()
    expect(instruments).to_be_visible()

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
