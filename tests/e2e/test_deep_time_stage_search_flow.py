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


def test_timeline_marks_filter_and_replay_the_saved_event_captions(atlas_page):
    from world.manifest import atomic_write_json
    import shutil

    root = atlas_page.server.data_root / 'worlds/.geologic-history/history_events'
    root.mkdir(parents=True)
    picture = io.BytesIO()
    Image.new('RGB', (240, 120), '#23333f').save(picture, format='PNG')
    frame = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode('ascii')

    def era(age, share, ice, **events):
        return {'age_myr': age, 'frame_url': frame, 'metrics': {
            'largest_land_component_share': share, 'glacial_epoch': {'state': ice},
        }, 'events_since_previous_snapshot': events}

    atomic_write_json(str(root / 'history.json'), {
        'kind': 'geologic-cycle-history', 'config': {'seed': 17, 'duration_myr': 60},
        'selected_foundation': {'selected_age_myr': 0}, 'snapshots': [
            era(0, .9, 'greenhouse'),
            era(20, .7, 'icehouse', opened_rift=1, continental_collision=3),
            era(40, .5, 'icehouse', continental_collision=4, terrane_suture=2),
            era(60, .8, 'greenhouse'),
        ],
    })
    try:
        atlas_page.reload()
        atlas_page.open_workspace('create', 'history')
        page = atlas_page.page
        panel = page.locator('#history-timeline-events')
        markers = panel.locator('.history-event-marker')
        expect(markers).to_have_count(4)
        caption = page.locator('#history-event-caption')
        markers.nth(2).click()
        expect(page.locator('#history-timeline')).to_have_value('2')
        expect(caption).to_have_text('Mountain building lifts newly joined crust.')

        panel.locator('summary').click()
        filters = panel.get_by_role('group', name='Filter timeline events')
        filters.get_by_role('button', name='Ice ages').click()
        expect(markers).to_have_count(2)
        event_list = panel.locator('#history-event-list')
        expect(event_list.get_by_role('button')).to_have_count(2)
        expect(event_list).not_to_contain_text('Mountain building')
        event_list.get_by_role('button', name='20 million years An ice age begins.').press('Enter')
        expect(page.locator('#history-timeline')).to_have_value('1')
        expect(caption).to_contain_text('An ice age begins.')
        page.locator('#history-play-speed').select_option('240')
        page.locator('#history-play-toggle').click()
        expect(caption).to_contain_text('The ice age ends.')
        expect(page.locator('#history-timeline')).to_have_value('3')
        assert page.evaluate('state.activeGeologicHistory.selected_foundation.selected_age_myr') == 0
    finally:
        shutil.rmtree(root)
