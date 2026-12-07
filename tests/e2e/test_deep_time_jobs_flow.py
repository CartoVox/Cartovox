"""Actual background cycle, reload/reconnect, cancel and completed retention."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _editor(atlas_page):
    atlas_page.open_workspace('create', 'history')
    page = atlas_page.page
    door = page.locator('#btn-open-history-editor-stage')
    (door if door.is_visible() else page.locator('#btn-open-history-editor')).click()
    page.locator('#history-generated').click()
    expect(page.locator('#history-mask-state')).to_have_text('Generated outline')
    return page


def test_actual_cycle_runs_as_job_reconnects_and_cancel_keeps_completed_history(atlas_page, tmp_path):
    page = _editor(atlas_page)
    page.locator('#history-resolution').select_option('120')
    page.locator('#history-duration').select_option('300')
    page.locator('#history-plate-settings').evaluate('(el)=>el.open=true')
    page.locator('#history-plates').fill('5')
    with page.expect_response('**/api/geologic-history/run') as response:
        page.locator('#btn-run-history').click()
    assert response.value.status == 202
    first = response.value.json()
    assert first['job_url'].endswith('/job')
    expect(page.locator('#history-run-status')).to_contain_text('Recorded', timeout=90000)
    completed = first['history_id']
    folder = atlas_page.server.data_root / 'worlds/.geologic-history' / completed
    before = (folder / 'history_data.npz').read_bytes()
    assert page.evaluate('state.activeGeologicHistory.id') == completed
    assert page.locator('#btn-select-era').is_enabled()
    page.screenshot(path=str(tmp_path / 'deep-time-completed.png'))

    # The larger real run leaves enough time to reload and request a stop.
    page = _editor(atlas_page)
    page.locator('#history-seed').fill('12345')
    page.locator('#history-seed').dispatch_event('change')
    page.locator('#history-resolution').select_option('180')
    page.locator('#history-duration').select_option('600')
    page.locator('#history-plates').fill('24')
    with page.expect_response('**/api/geologic-history/run') as response:
        page.locator('#btn-run-history').click()
    second = response.value.json()
    assert response.value.status == 202 and second['history_id'] != completed
    expect(page.locator('#btn-cancel-history')).to_be_visible()
    assert page.evaluate("localStorage.getItem('cartovox.deepTimeJob.v1')") == second['history_id']
    atlas_page.reload()
    atlas_page.open_workspace('create', 'history')
    expect(page.locator('#btn-cancel-history')).to_be_visible(timeout=15000)
    expect(page.locator('#btn-run-history')).to_be_disabled()
    expect(page.locator('#history-job-progress')).to_be_visible()
    expect(page.locator('#history-seed')).to_have_value('12345')
    expect(page.locator('#history-duration')).to_have_value('600')
    expect(page.locator('#history-resolution')).to_have_value('180')
    expect(page.locator('#history-plates')).to_have_value('24')
    expect(page.locator('#history-duration')).to_be_disabled()
    expect(page.locator('#history-generated')).to_be_disabled()
    expect(page.locator('#history-paint-plates')).to_be_disabled()
    expect(page.locator('#history-mask-canvas')).to_have_attribute('aria-disabled', 'true')
    page.locator('#btn-cancel-history').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'deep-time-running.png'))
    with page.expect_response('**/api/geologic-history/*/cancel') as response:
        page.locator('#btn-cancel-history').click()
    assert response.value.status == 200
    expect(page.locator('#history-run-status')).to_contain_text('Cycle cancelled', timeout=90000)
    # A stopped cycle leaves no progress bar behind.
    expect(page.locator('#history-job-progress')).to_be_hidden()
    assert page.evaluate("localStorage.getItem('cartovox.deepTimeJob.v1')") is None
    assert not (atlas_page.server.data_root / 'worlds/.geologic-history' / second['history_id']).exists()
    assert (folder / 'history_data.npz').read_bytes() == before
    assert page.evaluate('state.activeGeologicHistory.id') == completed
    assert page.locator('#btn-select-era').is_enabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


@pytest.mark.viewports('desktop', reason='a real 71-era history at standard detail')
def test_a_long_run_estimates_time_and_keeps_a_scrubbable_timeline(atlas_page):
    page = _editor(atlas_page)
    estimate = page.locator('#history-run-estimate')
    expect(estimate).to_contain_text('including saving the eras')
    initial = estimate.inner_text()
    page.locator('#history-duration').select_option('1000')
    page.locator('#history-lookahead-400').click()
    expect(estimate).to_contain_text('about two supercontinent cycles')
    expect(estimate).to_contain_text('choose Standard detail')
    assert estimate.inner_text() != initial
    page.locator('#history-resolution').select_option('120')
    expect(estimate).not_to_contain_text('choose Standard detail')
    with page.expect_response('**/api/geologic-history/run') as started:
        page.locator('#btn-run-history').click()
    assert started.value.status == 202
    expect(page.locator('#history-run-status')).to_contain_text('Recorded 71 eras', timeout=180_000)
    assert page.evaluate('state.activeGeologicHistory.config.duration_myr') == 1400
    assert page.evaluate('state.activeGeologicHistory.config.lookahead_myr') == 400
    kept = page.evaluate('state.activeGeologicHistory.selected_foundation.selected_age_myr')
    assert 0 < kept <= 1000

    timeline = page.locator('#history-timeline')
    expect(timeline).to_have_value('70')
    expect(timeline).to_have_attribute('aria-valuetext', 'Era 71 of 71, 1400 million years')
    timeline.press('Home')
    expect(timeline).to_have_attribute('aria-valuetext', 'Era 1 of 71, 0 million years')
    timeline.press('End')
    expect(timeline).to_have_value('70')
    expect(page.locator('#btn-continue-history-400')).to_be_disabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
