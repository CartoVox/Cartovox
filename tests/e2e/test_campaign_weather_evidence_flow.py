"""Actual route weather stays intact through campaign save and Markdown download."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import decline_campaign_clock

pytestmark = pytest.mark.e2e


def test_campaign_keeps_route_weather_settings_and_exports_recorded_plan(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    from test_travel_result_flow import _calculate_route, _prepare_route
    from world.weather_sheet import save_weather_sheet
    directory = atlas_page.server.world_dir
    _environment_fields(directory)
    save_weather_sheet(str(directory), {'seed': 123, 'frequency': 1.5,
        'intensity': 0.5, 'variability': 0.75})
    page = atlas_page.page
    _prepare_route(atlas_page, 'ship')
    with page.expect_request(lambda req: '/weather-year/route' in req.url) as reading:
        _calculate_route(page)
    result = reading.value.response().json()
    assert result['available']
    expect(page.locator('#travel-weather-summary')).to_contain_text('Verdict')
    page.locator('#travel-save-campaign').click()
    expect(page.locator('#text-input-title')).to_have_text('Save journey to campaign')
    page.locator('#text-input-value').fill('Weather evidence voyage')
    with page.expect_response(lambda response: response.request.method == 'PATCH'
            and '/campaigns' in response.url):
        page.locator('#text-input-submit').click()
    decline_campaign_clock(page)
    download = page.locator('[data-campaign-download-weather]').last
    page.locator('.campaign-track-weather > summary').last.click()
    expect(page.locator('.campaign-track-weather').last).to_contain_text('Recorded plan')
    expect(download).to_be_visible()
    saved = json.loads((directory / 'campaigns.json').read_text())
    campaign = next(row for row in saved['campaigns'] if row['id'] == saved['active_id'])
    record = next(row for row in campaign['tracks'] if row['title'] == 'Weather evidence voyage')['weather']
    for key in ('climate_revision', 'reading_version', 'radius_km', 'steps', 'options'):
        assert record[key] == result[key]
    assert record['original_route'] == result['original_route']
    expect(page.locator('[data-campaign-weather-route]').last).to_have_attribute('data-campaign-weather-route', 'same')
    expect(page.locator('[data-campaign-weather-route]').last).to_be_visible()
    assert record['options'] == {'frequency': 1.5, 'intensity': 0.5, 'variability': 0.75}
    with page.expect_download() as downloaded:
        download.click()
    text = Path(downloaded.value.path()).read_text()
    assert 'frequency 1.5, intensity 0.5, variability 0.75' in text
    assert 'not recalculated when the world changes' in text


def test_campaign_keeps_actual_ground_readings_and_marks_an_edited_path(atlas_page, tmp_path):
    import numpy as np
    from test_environment_atlas_flow import _environment_fields
    from test_travel_result_flow import _calculate_route, _prepare_route
    from world.biomes import BIOME_INDEX
    directory = atlas_page.server.world_dir
    _environment_fields(directory)
    # Keep the real walking journey within the planner's 400-day scope.
    config_path = directory / 'world_config.json'
    config = json.loads(config_path.read_text())
    config['radius_km'] = 800
    config_path.write_text(json.dumps(config))
    path = directory / 'world_data.npz'
    before = path.read_bytes()
    with np.load(path) as archive:
        fields = {key: archive[key] for key in archive.files}
    fields['biome_id'][:] = BIOME_INDEX['hot_desert']
    fields['aridity'] = np.full(fields['land'].shape, .1)
    for name, value in {'orbital_obliquity_deg': 60, 'orbital_eccentricity': .2,
            'orbital_precession_deg': 30, 'orbital_distance_au': 1.5,
            'annual_mean_stellar_flux_wm2': 900}.items():
        fields[name] = np.array([value], dtype=float)
    np.savez_compressed(path, **fields)
    saved_climate = path.read_bytes()
    page = atlas_page.page
    _prepare_route(atlas_page, 'foot')
    with page.expect_request(lambda req: '/weather-year/route' in req.url) as reading:
        _calculate_route(page)
    result = reading.value.response().json()
    assert result['available'], result.get('note')
    assert result['chosen']['summary']['ground_days'] > 0
    page.locator('#travel-save-campaign').click()
    page.locator('#text-input-value').fill('Ground evidence journey')
    with page.expect_response(lambda response: response.request.method == 'PATCH' and '/campaigns' in response.url):
        page.locator('#text-input-submit').click()
    decline_campaign_clock(page)
    page.locator('.campaign-track-weather > summary').last.click()
    details = page.locator('.campaign-track-weather').last
    expect(details).to_contain_text('midday ground')

    def saved_track():
        data = json.loads((directory / 'campaigns.json').read_text())
        campaign = next(row for row in data['campaigns'] if row['id'] == data['active_id'])
        return next(row for row in campaign['tracks'] if row['title'] == 'Ground evidence journey')

    track = saved_track()
    weather = track['weather']
    for key in ('ground_reading_version', 'ground_forcing', 'ground_days',
            'scorching_ground_days', 'hottest_ground_c', 'hottest_ground', 'underfoot'):
        assert weather[key] == result['chosen']['summary'][key]
    for actual, recorded in zip(result['chosen']['timeline'], weather['timeline'], strict=True):
        for key in ('ground_midday_c', 'ground_predawn_c', 'ground',
                'ground_stellar_flux_wm2', 'ground_declination_deg', 'ground_pressure_bar',
                'ground_energy_residual_wm2', 'ground_cycle_change_c', 'ground_spinup_days', 'lat', 'lon', 'day_of_year'):
            if key in actual:
                assert recorded[key] == actual[key]
            else:
                assert key not in recorded
    expect(details.locator('[data-campaign-weather-route]')).to_have_attribute('data-campaign-weather-route', 'same')
    handle = page.locator(f'[data-campaign-track="{track["id"]}"][data-track-index="0"]')
    handle.scroll_into_view_if_needed()
    box = handle.bounding_box()
    assert page.evaluate('''([x,y]) => Boolean(document.elementFromPoint(x,y)
      ?.closest('[data-campaign-track]'))''', [box['x'] + box['width']/2, box['y'] + box['height']/2])
    page.mouse.move(box['x'] + box['width']/2, box['y'] + box['height']/2)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width']/2 + 20, box['y'] + box['height']/2 + 20, steps=5)
    with page.expect_response(lambda response: response.request.method == 'PATCH' and '/campaigns' in response.url):
        page.mouse.up()
    assert saved_track()['coordinates'] != track['coordinates']
    assert saved_track()['weather'] == weather
    page.locator('.campaign-track-weather > summary').last.click()
    expect(details.locator('[data-campaign-weather-route]')).to_have_attribute('data-campaign-weather-route', 'changed')
    expect(details.locator('[data-campaign-weather-route]')).to_be_visible()
    with page.expect_download() as downloaded:
        details.locator('[data-campaign-download-weather]').click()
    text = Path(downloaded.value.path()).read_text()
    assert 'Journey path changed' in text and 'Original planned route' in text
    assert 'midday ground' in text and 'predawn ground' in text
    assert 'saved climate annual mean' in text and 'sunlight' in text
    assert path.read_bytes() == saved_climate and saved_climate != before
    page.screenshot(path=str(tmp_path / 'campaign-ground-plan.png'), full_page=True)
    # Durable on reload; opening the saved campaign must not resimulate weather.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    assert saved_track()['weather'] == weather
    page.locator('.campaign-track-weather > summary').last.click()
    expect(page.locator('[data-campaign-weather-route]').last).to_have_attribute('data-campaign-weather-route', 'changed')
