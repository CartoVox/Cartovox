"""Batch plate authoring stays a reversible draft before checked application."""

import json

import pytest


pytestmark = pytest.mark.e2e


def test_batch_plate_edits_and_modifier_selection(atlas_page, tmp_path):
    page = atlas_page.page
    source = {'name': 'Batch test', 'plates': [
        {'id': 'p1', 'name': 'West', 'lat': 10, 'lon': -60, 'continental': True, 'speed_scale': 1},
        {'id': 'p2', 'name': 'East', 'lat': 0, 'lon': 60, 'continental': False, 'speed_scale': 2},
        {'id': 'p3', 'name': 'South', 'lat': -45, 'lon': 0, 'speed_scale': 3},
    ], 'cratons': [], 'margins': [], 'hotspots': []}
    page.evaluate("""value => {
      localStorage.setItem('cartovox.tectonicIntent', value);
      localStorage.setItem('cartovox.tectonicIntentDraft', value);
    }""", json.dumps(source))
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    page.locator('#brief-tab-tectonics').click()
    page.locator('[data-director-stage="plates"]').click()
    stage = page.locator('#director-stage-plates')
    stage.get_by_role('checkbox', name='Select West for batch editing').check()
    # Values typed before the selection is finished survive the redraw that
    # ticking another plate causes.
    stage.locator('[data-director-batch-field="continental"]').select_option('false')
    stage.locator('[data-director-batch-field="speed_scale"]').fill('0.6')
    stage.locator('[data-director-batch-field="drift_bearing_deg"]').fill('220')
    page.locator('#director-map [data-director-id="p2"] .director-seed-shape').click(modifiers=['Shift'])
    assert stage.locator('legend').inner_text() == 'Batch edit · 2 plates selected'
    assert stage.get_by_role('checkbox', name='Select East for batch editing').is_checked()
    assert stage.locator('[data-director-batch-field="continental"]').input_value() == 'false'
    assert stage.locator('[data-director-batch-field="speed_scale"]').input_value() == '0.6'
    assert stage.locator('[data-director-batch-field="drift_bearing_deg"]').input_value() == '220'
    stage.get_by_role('button', name='Change selected plates').click()
    assert '2 plates edited' in page.locator('#director-pending-changes').inner_text()
    draft = page.evaluate("JSON.parse(localStorage.getItem('cartovox.tectonicIntentDraft'))")
    applied = page.evaluate("JSON.parse(localStorage.getItem('cartovox.tectonicIntent'))")
    assert applied == source
    assert [plate['speed_scale'] for plate in draft['plates']] == [0.6, 0.6, 3]
    assert [plate.get('drift_bearing_deg') for plate in draft['plates']] == [220, 220, None]
    page.screenshot(path=str(tmp_path / 'batch-plate-draft.png'), full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.locator('#btn-director-undo').click()
    assert 'No pending' in page.locator('#director-pending-changes').inner_text()
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.tectonicIntentDraft'))") == source
    stage.locator('[data-director-batch-field="speed_scale"]').fill('0.8')
    stage.get_by_role('button', name='Change selected plates').click()
    with page.expect_response('**/api/tectonic-director/preflight'):
        page.locator('#btn-director-apply').click()
    page.wait_for_function("JSON.parse(localStorage.getItem('cartovox.tectonicIntent')).plates[0].speed_scale === 0.8")
    assert 'No pending' in page.locator('#director-pending-changes').inner_text()
    # Keyboard multiselect works without starting the map's drag workflow.
    marker = page.locator('#director-map [data-director-id="p3"]')
    marker.focus()
    marker.press('Shift+Enter')
    page.locator('[data-director-stage="plates"]').click()
    assert stage.get_by_role('checkbox', name='Select South for batch editing').is_checked()
