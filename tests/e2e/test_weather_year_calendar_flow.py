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

from test_environment_atlas_flow import _environment_fields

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
