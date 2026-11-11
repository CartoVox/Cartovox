"""The Weather year over the World map, the year's storms and eclipses, and
the planet beside Earth, through the real UI."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_weather_on_the_map_season_tracks_eclipses_and_earth(atlas_page):
    # The fixture world with saved seasons, as the other weather journeys give it.
    from test_environment_atlas_flow import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page = atlas_page.page
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=pressure]')")

    # On the map: the layer's colours over the World map's own sheet.
    page.locator('#weather-year-on-map').check()
    layer = page.locator('#map-weather-layer')
    expect(layer).to_be_visible()
    page.wait_for_function(
        "document.querySelector('#map-weather-layer img').naturalWidth > 0")
    assert 'overlay=1' in layer.locator('img').get_attribute('src')
    page.locator('#weather-year-layer').select_option('pressure')
    page.wait_for_function(
        "document.querySelector('#map-weather-layer img').src.includes('layer=pressure')")

    # The whole year's storms keep the storm toggle on.
    page.locator('#weather-year-storms-toggle').uncheck()
    page.locator('#weather-year-season-tracks').check()
    expect(page.locator('#weather-year-storms-toggle')).to_be_checked()

    # Off the map again when unticked or when the panel closes.
    page.locator('#weather-year-on-map').uncheck()
    expect(layer).to_be_hidden()

    # The year's eclipses beside the eclipse picture.
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-layer').select_option('eclipse')
    eclipses = page.locator('#sky-eclipses')
    expect(eclipses).to_be_visible()
    page.wait_for_function(
        "!/Loading/.test(document.querySelector('#sky-eclipse-list').textContent)")
    show = page.locator('[data-sky-eclipse]').first
    if show.count():
        show.click()
        expect(page.locator('#sky-status')).to_have_text('')

    # The world beside Earth.
    page.locator('#sky-earth > summary').click()
    expect(page.locator('[data-earth-row="radius_km"]')).to_be_visible()
    expect(page.locator('.sky-earth-discs')).to_be_visible()
    page.get_by_role('button', name='Close sky & planet', exact=True).click()
    page.locator('#btn-close-weather-year').click()
    expect(layer).to_be_hidden()
