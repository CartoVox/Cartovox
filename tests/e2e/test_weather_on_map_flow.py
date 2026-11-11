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

    # The sky scenario's auroral oval over the World map, in its own green.
    page.locator('#weather-year-aurora').check()
    page.wait_for_function("""() => {
      const canvas = document.querySelector('#map-weather-layer .map-weather-storms');
      const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      for (let i = 0; i < data.length; i += 16) {
        if (data[i + 3] > 0 && data[i + 1] > 150 && data[i] < 140) return true;
      }
      return false;
    }""")

    # Zoomed in deep, the canvases are redrawn at the screen's resolution
    # over the part of the sheet in view, not stretched.
    for _ in range(4):
        page.locator('#btn-zoom-in').click()
    page.wait_for_function("""() => {
      const canvas = document.querySelector('#map-weather-layer .map-weather-particles');
      const shown = parseFloat(canvas.style.width);
      const dense = Math.min(2, devicePixelRatio || 1);
      return state.mapZoom > 2 && shown > 0
        && Math.abs(canvas.width / shown - state.mapZoom * dense) < 0.05 * dense;
    }""")
    page.locator('#btn-zoom-reset').click()

    # One date: the Sky window opens on the year's step, and a day moved
    # there moves the step.
    page.evaluate("""() => {
      const slider = document.getElementById('weather-year-step');
      slider.value = '6';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    step_day = page.evaluate("AtlasHelpers.sharedWorldDate(state.activeWorldId)")
    assert abs(float(page.locator('#sky-day').input_value()) - step_day) <= 0.5
    # Half a year on from the step's day: another step.
    page.evaluate("""(from) => {
      const day = document.getElementById('sky-day');
      const year = Number(day.max) + 1;
      day.value = String(Math.round((from + year / 2) % year));
      day.dispatchEvent(new Event('input', { bubbles: true }));
    }""", step_day)
    page.wait_for_function("document.getElementById('weather-year-step').value !== '6'")
    page.get_by_role('button', name='Close sky & planet', exact=True).click()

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
