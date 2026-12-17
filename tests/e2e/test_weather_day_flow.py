"""Weather by the day in the Weather panel: the day layers, their hour and Play."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


SAMPLE = """() => {
  const canvas = document.querySelector('#weather-year-canvas');
  return Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
    .filter((_value, index) => index % 97 === 0));
}"""


def test_day_layers_sit_under_their_heading_and_move_with_the_hour(atlas_page):
    from environment_atlas_helpers import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=day_radar]')")

    # The seasons' layers and the day's each sit under their own heading.
    groups = page.evaluate("""() => Array.from(document.querySelectorAll('#weather-year-layer optgroup'))
      .map(group => [group.label, Array.from(group.querySelectorAll('option')).map(option => option.value)])""")
    assert [label for label, _ in groups] == ['Through the year', 'By the day']
    assert set(groups[1][1]) == {'day_radar', 'day_cloud', 'day_temperature', 'day_pressure', 'day_wind'}
    assert 'rain' in groups[0][1] and not any(value.startswith('day_') for value in groups[0][1])

    hour_row = page.locator('#weather-year-hour-row')
    expect(hour_row).to_be_hidden()
    page.locator('#weather-year-layer').select_option('day_temperature')
    expect(hour_row).to_be_visible()
    expect(page.locator('#weather-year-legend')).to_contain_text('chosen hour')

    page.wait_for_function("""() => {
      const canvas = document.querySelector('#weather-year-canvas');
      return canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.some(value => value !== 0);
    }""")
    night = page.evaluate(SAMPLE)
    requested = []
    page.on('request', lambda request: requested.append(request.url) if 'layer=day_' in request.url else None)
    page.evaluate("""() => {
      const slider = document.querySelector('#weather-year-hour');
      slider.value = '15';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    expect(page.locator('#weather-year-hour-value')).to_have_text('15:00')
    page.wait_for_function("""(before) => {
      const canvas = document.querySelector('#weather-year-canvas');
      const now = Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
        .filter((_value, index) => index % 97 === 0));
      return now.some((value, index) => value !== before[index]);
    }""", arg=night, timeout=30000)
    assert any('hour=15' in url for url in requested)

    # Radar draws the rain and the fronts; its legend says how.
    page.locator('#weather-year-layer').select_option('day_radar')
    expect(hour_row).to_be_visible()
    expect(page.locator('#weather-year-legend')).to_contain_text('cold fronts')

    # Play walks the hours of the day, half an hour a frame.
    step_before = page.locator('#weather-year-step').input_value()
    page.locator('#weather-year-speed').select_option('400')
    page.locator('#btn-weather-year-play').click()
    page.wait_for_function("document.querySelector('#weather-year-hour-value').textContent === '16:00'",
                           timeout=30000)
    page.locator('#btn-weather-year-play').click()
    assert page.locator('#weather-year-step').input_value() == step_before

    # The hour row and its readout fit the panel at every layout.
    assert hour_row.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    box = hour_row.bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= page.viewport_size["width"] + 1
    select_box = page.locator('#weather-year-layer').bounding_box()
    assert select_box and select_box["x"] + select_box["width"] <= page.viewport_size["width"] + 1

    page.locator('#weather-year-layer').select_option('rain')
    expect(hour_row).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
