"""Actual route weather stays intact through campaign save and Markdown download."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_campaign_keeps_route_weather_settings_and_exports_recorded_plan(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    from test_travel_result_flow import _solve
    from world.weather_sheet import save_weather_sheet
    directory = atlas_page.server.world_dir
    _environment_fields(directory)
    save_weather_sheet(str(directory), {'seed': 123, 'frequency': 1.5,
        'intensity': 0.5, 'variability': 0.75})
    page = atlas_page.page
    with page.expect_response(lambda response: '/weather-year/route' in response.url) as reading:
        _solve(atlas_page, mode='ship')
    result = reading.value.json()
    assert result['available']
    expect(page.locator('#travel-weather-summary')).to_contain_text('Verdict')
    page.locator('#travel-save-campaign').click()
    expect(page.locator('#text-input-title')).to_have_text('Save journey to campaign')
    page.locator('#text-input-value').fill('Weather evidence voyage')
    with page.expect_response(lambda response: response.request.method == 'PATCH'
            and '/campaigns' in response.url):
        page.locator('#text-input-submit').click()
    download = page.locator('[data-campaign-download-weather]').last
    page.locator('.campaign-track-weather > summary').last.click()
    expect(page.locator('.campaign-track-weather').last).to_contain_text('Recorded plan')
    expect(download).to_be_visible()
    saved = json.loads((directory / 'campaigns.json').read_text())
    campaign = next(row for row in saved['campaigns'] if row['id'] == saved['active_id'])
    record = next(row for row in campaign['tracks'] if row['title'] == 'Weather evidence voyage')['weather']
    for key in ('climate_revision', 'reading_version', 'radius_km', 'steps', 'options'):
        assert record[key] == result[key]
    assert record['options'] == {'frequency': 1.5, 'intensity': 0.5, 'variability': 0.75}
    with page.expect_download() as downloaded:
        download.click()
    text = Path(downloaded.value.path()).read_text()
    assert 'frequency 1.5, intensity 0.5, variability 0.75' in text
    assert 'not recalculated when the world changes' in text
