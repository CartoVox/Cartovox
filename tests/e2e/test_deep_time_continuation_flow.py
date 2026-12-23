"""Real terminal checkpoint resumes through the UI, retaining the kept era."""
from dataclasses import replace
import shutil
import uuid

import numpy as np
import pytest
from playwright.sync_api import expect

from world.geologic_checkpoint import save_checkpoint
from world.geologic_history import CycleConfig, GeologicCycle, save_history
from world.manifest import atomic_write_json

pytestmark = pytest.mark.e2e


def test_continue_history_publishes_new_timeline_and_keeps_original(atlas_page):
    root = atlas_page.server.data_root / 'worlds/.geologic-history'
    history_id = f'history_{uuid.uuid4().hex[:12]}'
    source = root / history_id
    source.mkdir(parents=True)
    cfg = replace(CycleConfig(), seed=7, width=48, height=24, n_plates=5,
        duration_myr=40, step_myr=5, snapshot_interval_myr=20,
        breakup_end_myr=12, convergence_start_myr=20)
    cycle = GeologicCycle(cfg)
    history = cycle.run()
    manifest = save_history(history, str(source), selected_age_myr=20, render_frames=True)
    manifest['continuation'] = save_checkpoint(cycle, history, str(source))
    atomic_write_json(str(source / 'history.json'), manifest)
    original = {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()}
    continuation_id = None
    page = atlas_page.page
    requests = []
    def record(request):
        if request.method == 'POST':
            requests.append(request.url)
    page.on('request', record)
    try:
        atlas_page.reload()
        atlas_page.open_workspace('create', 'history')
        page.wait_for_function('(id) => state.activeGeologicHistory?.id === id', arg=history_id)
        button = page.locator('#btn-continue-history-200')
        expect(page.locator('#btn-continue-history-400')).to_be_enabled()
        expect(button).to_be_enabled()
        expect(page.locator('#history-continuation-note')).to_contain_text('original stays saved')
        # Scrubbing to an earlier era changes only the inspected frame;
        # continuation must always begin at the terminal live checkpoint.
        page.locator('#history-timeline').evaluate("el => {el.value='0'; el.dispatchEvent(new Event('input'));}")
        with page.expect_response(f'**/api/geologic-history/{history_id}/continue') as pending:
            button.click()
        assert pending.value.request.post_data_json == {'extra_myr': 200}
        assert pending.value.status == 202
        continuation_id = pending.value.json()['history_id']
        assert continuation_id != history_id
        page.wait_for_function('(id) => state.activeGeologicHistory?.id === id', arg=continuation_id, timeout=30000)
        expect(page.locator('#history-run-status')).to_contain_text('Recorded', timeout=30000)
        result = page.evaluate('state.activeGeologicHistory')
        assert result['config']['duration_myr'] == 240
        assert result['selected_foundation']['selected_age_myr'] == 20
        assert result['continued_from']['terminal_age_myr'] == 40
        timeline = page.locator('#history-timeline')
        expect(timeline).to_have_value(str(len(result['snapshots']) - 1))
        expect(page.locator('#history-age')).to_have_text('240 million years')
        expect(page.locator('#history-run-status')).to_contain_text('Showing the newest era')
        expect(page.locator('#history-grid-scale')).to_contain_text('798 km')
        expect(page.locator('.history-frame-shell #history-hotspot-label')).to_have_text('Volcanic hotspots')
        expect(page.locator('#history-hotspot-label')).to_be_visible()
        # The era is kept under its picture (af7b564d1).
        keep = page.locator('.history-era-actions #btn-select-era')
        expect(keep).to_be_visible()
        assert timeline.bounding_box()['y'] < page.locator('#history-frame').bounding_box()['y'] < keep.bounding_box()['y']

        expect(page.locator('#history-play-loop')).not_to_be_checked()
        page.locator('#history-step-earlier').click()
        page.locator('#history-play-speed').select_option('240')
        play = page.locator('#history-play-toggle')
        play.click()
        expect(play).to_have_text('Replay from the first era')
        expect(timeline).to_have_value(str(len(result['snapshots']) - 1))
        page.locator('#history-step-kept').click()
        expect(page.locator('#history-age')).to_have_text('20 million years')
        assert not any(address.endswith('/select') for address in requests)
        assert original == {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()}
        with np.load(source / 'history_data.npz') as prior, np.load(root / continuation_id / 'history_data.npz') as later:
            for key in prior.files:
                np.testing.assert_array_equal(prior[key], later[key])
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        expect(button).to_be_enabled()
    finally:
        page.remove_listener('request', record)
        shutil.rmtree(source, ignore_errors=True)
        if continuation_id:
            shutil.rmtree(root / continuation_id, ignore_errors=True)
