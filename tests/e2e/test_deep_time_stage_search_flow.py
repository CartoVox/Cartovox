"""Stage discovery previews a measured saved era without keeping or generating it."""

import base64
import io

from PIL import Image
import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def test_stage_search_previews_matching_era_and_reports_a_missing_stage(atlas_page, tmp_path):
    page = atlas_page.page
    picture = io.BytesIO()
    Image.new('RGB', (240, 120), '#23333f').save(picture, format='PNG')
    frame = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode('ascii')
    history = {
        'id': 'history_stages', 'config': {'seed': 17, 'duration_myr': 40},
        'selected_foundation': {'selected_age_myr': 0},
        'snapshots': [
            {'age_myr': 0, 'phase': 'assembled supercontinent', 'frame_url': frame,
             'metrics': {'land_components': 1, 'largest_land_component_share': 1}},
            {'age_myr': 40, 'phase': 'reassembly', 'frame_url': frame,
             'metrics': {'land_components': 4, 'largest_land_component_share': .45}},
        ],
    }
    page.route('**/api/geologic-histories', lambda route: route.fulfill(json={
        'histories': [{'id': history['id'], 'seed': 17, 'duration_myr': 40, 'snapshot_count': 2}],
    }))
    page.route('**/api/geologic-history/history_stages',
               lambda route: route.fulfill(json=history))
    writes = []
    page.on('request', lambda request: writes.append(request.url)
            if request.method == 'POST' and '/api/geologic-history/' in request.url else None)
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    expect(page.locator('#history-result')).to_be_visible()
    expect(page.locator('#history-age')).to_have_text('0 million years')
    page.locator('#history-stage-target').select_option('dispersed')
    page.locator('#btn-find-history-stage').click()
    expect(page.locator('#history-age')).to_have_text('40 million years')
    expect(page.locator('#history-timeline')).to_have_value('1')
    expect(page.locator('#history-stage-result')).to_contain_text('4 landmasses; 45%')
    expect(page.locator('#history-stage-result')).to_contain_text('Preview only')
    expect(page.locator('#btn-promote-era')).to_be_disabled()
    assert page.evaluate('state.activeGeologicHistory.selected_foundation.selected_age_myr') == 0

    page.locator('#history-stage-target').select_option('breakup')
    page.locator('#btn-find-history-stage').click()
    expect(page.locator('#history-stage-result')).to_contain_text('No saved era matches')
    expect(page.locator('#history-age')).to_have_text('40 million years')
    page.screenshot(path=str(tmp_path / 'deep-time-stage-search.png'))

    # Reopening a saved history restores its foundation and clears the old
    # search explanation; another history must not inherit a match message.
    page.locator('#history-saved').select_option('history_stages')
    expect(page.locator('#history-age')).to_have_text('0 million years')
    expect(page.locator('#history-stage-result')).to_have_text('')
    assert writes == []
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
