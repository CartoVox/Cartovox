"""The Weather year's dates in a culture's calendar, in German.

The date line reads the world's own calendar until a culture's calendar is
chosen; then that calendar's date leads (world/calendar_designer.py
solar_year_dates), in the year the reader picks, and the world's day
follows it.
"""
import json
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect

from environment_atlas_helpers import _environment_fields

pytestmark = pytest.mark.e2e


def test_the_weather_year_is_dated_in_a_cultures_calendar(atlas_page, tmp_path):
    app, page, world = atlas_page, atlas_page.page, atlas_page.server.world_dir
    _environment_fields(world)
    app.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    app.open_world_tool('#btn-weather-year')
    calendar = page.locator('#weather-year-calendar')
    expect(calendar.locator('option')).not_to_have_count(1)
    expect(calendar.locator('option').first).to_have_text('Weltkalender')
    expect(page.locator('#weather-year-calendar-year-field')).to_be_hidden()
    chosen = calendar.locator('option').nth(1).get_attribute('value')
    with page.expect_response(lambda response: '/calendars/dates?' in response.url) as answer:
        calendar.select_option(chosen)
    dated = answer.value.json()
    year = page.locator('#weather-year-calendar-year')
    expect(year).to_be_visible()
    expect(year).to_have_value(str(dated['first_year']))
    date = page.locator('#weather-year-date')
    step = int(page.locator('#weather-year-step').input_value())
    expect(date.locator('strong')).to_have_text(dated['dates'][step]['long'])
    # The world's own day still follows, in German.
    expect(date).to_contain_text('Tag ')

    # Another year of that calendar is asked for and written.
    later = dated['first_year'] + 2
    with page.expect_response(lambda response: '/calendars/dates?' in response.url) as answer:
        year.fill(str(later))
        year.press('Enter')
    again = answer.value.json()
    assert again['year'] == later
    step = int(page.locator('#weather-year-step').input_value())
    expect(date.locator('strong')).to_have_text(again['dates'][step]['long'])
    # The route answers the same date for the same day asked alone.
    query = urlencode({'calendar': chosen, 'year': later, 'days': again['dates'][step]['day_of_year']})
    endpoint = app.server.url.rstrip('/') + f'/api/worlds/{world.name}/calendars/dates?{query}'
    with urlopen(endpoint) as response:
        assert json.loads(response.read())['dates'][0]['long'] == again['dates'][step]['long']
    page.locator('#weather-year-panel').screenshot(path=str(tmp_path / 'weather-calendar-de.png'))

    # Back to the world calendar: its own date leads again.
    calendar.select_option('')
    expect(page.locator('#weather-year-calendar-year-field')).to_be_hidden()
    expect(date.locator('strong')).to_contain_text('Tag ')


def test_seasonal_wind_map_changes_with_the_date_and_downloads(atlas_page, tmp_path):
    from environment_atlas_helpers import _environment_fields

    world = atlas_page.server.world_dir
    _environment_fields(world)
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    layer = page.locator('#weather-year-layer')
    expect(layer.locator('option[value=wind_map]')).to_have_text('Seasonal wind map')
    layer.select_option('wind_map')
    legend = page.locator('#weather-year-legend')
    expect(legend).to_contain_text('Trade winds')
    expect(legend).to_contain_text('Monsoons')
    expect(legend).to_contain_text('High and low pressure')
    controls = page.locator('#weather-year-layer, #weather-year-layer option, #weather-year-step, '
                            '#btn-weather-year-play, [data-wind-export], [data-event-id]')
    assert not controls.evaluate_all(
        "nodes => nodes.filter(n => !AtlasUiHints.instance.explanationFor(n)).map(n => n.id || n.textContent)")
    step = page.locator('#weather-year-step')
    initial_date = page.locator('#weather-year-date').inner_text()
    step.press('End')
    expect(page.locator('#weather-year-date')).not_to_have_text(initial_date)
    with page.expect_download() as exported:
        legend.get_by_role('button', name='Export SVG').click()
    assert exported.value.suggested_filename == 'wind-map.svg'
    svg = tmp_path / 'season-wind-map.svg'
    exported.value.save_as(svg)
    assert 'Trade winds' in svg.read_text()
    assert '<image' not in svg.read_text()
    with page.expect_download() as exported:
        legend.get_by_role('button', name='Export PNG').click()
    assert exported.value.suggested_filename == 'wind-map.png'
    assert legend.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
