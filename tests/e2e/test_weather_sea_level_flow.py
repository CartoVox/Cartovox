"""The solved tide in the Weather panel: the Sea level layer and its hour."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_sea_level_moves_with_the_hour_and_the_tides_layer_shows_amphidromes(atlas_page):
    from environment_atlas_helpers import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=sea_level]')")
    hour_row = page.locator('#weather-year-hour-row')
    expect(hour_row).to_be_hidden()

    page.locator('#weather-year-layer').select_option('sea_level')
    expect(hour_row).to_be_visible()
    expect(page.locator('#weather-year-hour-value')).to_have_text('00:00')

    def frame():
        page.wait_for_function("""() => {
          const canvas = document.querySelector('#weather-year-canvas');
          const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
          return pixels.some(value => value !== 0);
        }""")
        return page.evaluate("""() => {
          const canvas = document.querySelector('#weather-year-canvas');
          return Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
            .filter((_value, index) => index % 97 === 0));
        }""")

    early = frame()
    requested = []
    page.on('request', lambda request: requested.append(request.url) if 'hour=' in request.url else None)
    page.evaluate("""() => {
      const slider = document.querySelector('#weather-year-hour');
      slider.value = '6';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    expect(page.locator('#weather-year-hour-value')).to_have_text('06:00')
    page.wait_for_function("""(before) => {
      const canvas = document.querySelector('#weather-year-canvas');
      const now = Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
        .filter((_value, index) => index % 97 === 0));
      return now.some((value, index) => value !== before[index]);
    }""", arg=early)
    assert any('hour=6' in url for url in requested)

    # The hour row and its readout fit the panel at every layout.
    assert hour_row.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    box = hour_row.bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= page.viewport_size["width"] + 1

    page.locator('#weather-year-layer').select_option('tide')
    expect(hour_row).to_be_hidden()
    expect(page.locator('#weather-year-legend')).to_contain_text('amphidromes')
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
