"""An actual optional solver failure remains understandable and recoverable."""
import json
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import decline_campaign_clock

pytestmark = pytest.mark.e2e


def test_failed_ground_cycle_preserves_weather_and_saved_reason(atlas_page, tmp_path, monkeypatch):
    from test_environment_atlas_flow import _environment_fields
    from world import desert_ground as dg
    from world.biomes import BIOME_INDEX
    directory=atlas_page.server.world_dir
    _environment_fields(directory)
    config_path=directory/'world_config.json'
    config=json.loads(config_path.read_text())
    config['radius_km']=800
    config_path.write_text(json.dumps(config))
    with np.load(directory/'world_data.npz') as archive:
        fields={key:archive[key] for key in archive.files}
    fields['biome_id'][:]=BIOME_INDEX['hot_desert']
    fields['aridity']=np.full(fields['land'].shape,.1)
    np.savez_compressed(directory/'world_data.npz',**fields)
    page=atlas_page.page
    lat,lon=90-10.5*180/fields['land'].shape[0],-180+10.5*360/fields['land'].shape[1]
    # Fault injection uses the real integration and rejection path, rather than
    # replacing a route API response with fabricated failure text.
    with monkeypatch.context() as patch:
        patch.setattr(dg,'MAX_SPIN_UP_DAYS',1)
        atlas_page.open_fixture_world()
        page.evaluate('([lat,lon])=>inspectMapCell(lat,lon)',[lat,lon])
        section=page.locator('#cell-section-climate')
        expect(section).to_contain_text('daily heat cycle did not settle')
        section.get_by_text('Ground underfoot',exact=True).scroll_into_view_if_needed()
        expect(section.get_by_text('Ground underfoot',exact=True)).to_be_visible()
        page.screenshot(path=str(tmp_path/'ground-unavailable-inspector.png'),full_page=True)
        page.locator('#btn-close-cell-inspector').click()
        atlas_page.open_tab('travel')
        expect(page.locator('#travel-start')).to_be_enabled()
        page.locator('#travel-start').select_option('C1')
        page.locator('#travel-end').select_option('s1')
        page.locator('#travel-mode').select_option('foot')
        with page.expect_response(lambda response:'/weather-year/route' in response.url) as reading:
            page.locator('#travel-solve').click()
        result=reading.value.json()
        assert result['available'] and result['chosen']['summary']['ground_status']['reason']=='nonconverged'
        expect(page.locator('#travel-weather-summary')).to_contain_text('Estimate unavailable')
        expect(page.locator('#travel-weather-summary')).to_contain_text('Verdict')
        page.locator('[data-travel-ground-unavailable]').scroll_into_view_if_needed()
        page.screenshot(path=str(tmp_path/'ground-unavailable-travel.png'),full_page=True)
        page.locator('#travel-save-campaign').click()
        page.locator('#text-input-value').fill('Unsettled ground journey')
        with page.expect_response(lambda response:response.request.method=='PATCH' and '/campaigns' in response.url):
            page.locator('#text-input-submit').click()
        decline_campaign_clock(page)
        page.locator('.campaign-track-weather > summary').last.click()
        note=page.locator('[data-campaign-ground-unavailable]').last
        expect(note).to_contain_text('daily heat cycle did not settle')
        expect(note).to_be_visible()
        with page.expect_download() as downloaded:
            page.locator('[data-campaign-download-weather]').last.click()
        text=Path(downloaded.value.path()).read_text()
        assert 'daily heat cycle did not settle' in text
        assert 'Hottest ground:' not in text
    # Fresh readings recover, while the saved campaign retains its historical
    # unavailable estimate after a browser reload.
    atlas_page.reload()
    atlas_page.open_fixture_world()
    page.evaluate('([lat,lon])=>inspectMapCell(lat,lon)',[lat,lon])
    expect(page.locator('#cell-section-climate')).to_contain_text('Ground at midday in summer')
    expect(page.locator('#cell-section-climate')).not_to_contain_text('daily heat cycle did not settle')
    saved=json.loads((directory/'campaigns.json').read_text())
    record=next(track['weather'] for campaign in saved['campaigns'] for track in campaign['tracks']
                if track['title']=='Unsettled ground journey')
    assert record['ground_status']['reason']=='nonconverged'
    assert 'scorching_ground_days' not in record
    page.locator('#btn-close-cell-inspector').click()
    atlas_page.open_tab('campaign')
    page.locator('.campaign-track-weather > summary').last.click()
    expect(page.locator('[data-campaign-ground-unavailable]').last).to_contain_text('daily heat cycle did not settle')


def test_fixed_light_inspector_reads_one_steady_ground_and_its_band(atlas_page, tmp_path):
    from test_environment_atlas_flow import _environment_fields
    from world.biomes import BIOME_INDEX
    directory=atlas_page.server.world_dir
    _environment_fields(directory)
    with np.load(directory/'world_data.npz') as archive:
        fields={key:archive[key] for key in archive.files}
    fields['biome_id'][:]=BIOME_INDEX['hot_desert']
    fields['aridity']=np.full(fields['land'].shape,.1)
    fields.update(illumination_model_version=np.array([1],dtype=np.int16),
                  illumination_fixed=np.array([1],dtype=np.uint8),
                  substellar_lat_deg=np.array([0.],dtype=np.float32),
                  substellar_lon_deg=np.array([0.],dtype=np.float32))
    np.savez_compressed(directory/'world_data.npz',**fields)
    page=atlas_page.page
    lat,lon=90-10.5*180/fields['land'].shape[0],-180+10.5*360/fields['land'].shape[1]
    atlas_page.open_fixture_world()
    page.evaluate('([lat,lon])=>inspectMapCell(lat,lon)',[lat,lon])
    section=page.locator('#cell-section-climate')
    expect(section).to_contain_text('From the terminator')
    expect(section).to_contain_text('Frost and dew')
    expect(section).to_contain_text('no day or night here')
    expect(section).not_to_contain_text('at midday in summer')
    expect(section).not_to_contain_text('unavailable under permanent illumination')
    section.get_by_text('Frost and dew',exact=True).scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'fixed-light-inspector.png'),full_page=True)
