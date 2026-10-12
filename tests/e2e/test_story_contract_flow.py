"""Browser journey: see, apply and audit the checks a shortlist actually uses."""
import pytest

pytestmark = pytest.mark.e2e


def open_brief(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    return page


def whole_search(atlas_page, answer, endpoint='/api/search'):
    """A finished search as a whole: a poll carries only what changed since
    the browser's last one, and asking without a revision returns it all."""
    page = atlas_page.page
    token = page.locator('meta[name="atlas-session-token"]').get_attribute('content')
    return page.request.post(
        atlas_page.server.url.rstrip('/') + endpoint,
        headers={'X-Atlas-Session': token},
        data={'job_id': answer['job_id']}).json()


def test_search_checks_use_the_world_panel_and_failed_readings_can_retry(atlas_page, tmp_path):
    page = open_brief(atlas_page)
    page.locator('#brief-thesis').fill('Three continents surround a contested sea.')
    page.locator('.thesis-pending-note').filter(has_text='suggestion').wait_for()
    assert page.locator('#btn-brief-review-checks').count() == 0
    assert page.locator('#brief-must-have').input_value() == ''
    checks = page.locator('.thesis-search-contract')
    assert checks.get_attribute('open') is not None
    assert '2 active checks' in checks.inner_text()
    assert '≥ 3 and ≤ 7' in checks.inner_text()
    checks.locator('summary').click()
    assert checks.get_attribute('open') is None
    checks.locator('summary').press('Enter')
    assert checks.get_attribute('open') is not None
    assert checks.locator('summary').evaluate('el => el === document.activeElement')
    page.locator('[data-thesis-apply="must_have.continent_count"]').click()
    page.wait_for_function("document.getElementById('brief-must-have').value === 'exactly 3 major continents'")
    page.locator('.thesis-checklist').filter(has_text='exactly 3 major continents').wait_for()
    assert 'Major continent variety' not in checks.inner_text()
    assert 'Author decisions:' in checks.inner_text()
    # An unreadable reply clears the previous guidance and offers retry in
    # the same panel, rather than requiring a footer shortcut.
    page.route('**/api/brief/reading', lambda route: route.fulfill(
        status=200, content_type='application/json', body='unavailable'), times=1)
    page.locator('#brief-thesis').fill('Three continents surround a contested sea and a sheltered coast.')
    retry = page.get_by_role('button', name='Retry search checks', exact=True)
    retry.wait_for()
    assert page.locator('.thesis-search-contract').count() == 0
    retry.click()
    page.locator('.thesis-checklist').filter(has_text='exactly 3 major continents').wait_for()
    assert retry.count() == 0
    page.screenshot(path=str(tmp_path / 'brief-search-checks.png'))


def test_thesis_check_survives_reload_and_is_measured_in_the_real_shortlist(atlas_page):
    page = open_brief(atlas_page)
    page.locator('#brief-thesis').fill('Three continents surround a contested sea.')
    apply = page.locator('[data-thesis-apply="must_have.continent_count"]')
    apply.wait_for()
    assert 'exactly 3' not in page.locator('#brief-must-have').input_value()
    apply.click()
    page.locator('.thesis-search-contract').filter(has_text='2 active checks').wait_for()
    assert page.locator('#brief-must-have').input_value() == 'exactly 3 major continents'
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    assert page.locator('#brief-must-have').input_value() == 'exactly 3 major continents'
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed', timeout=90_000) as pending:
        page.locator('#btn-roll-batch').click()
        # "Contested" is still a suggestion; this searches as written.
        atlas_page.answer_suggestions('without')
    data = whole_search(atlas_page, pending.value.json())
    page.locator('#seed-grid .candidate-card').first.wait_for()
    assert data['brief']['must_have'][0]['rule'] == 'exactly 3 major continents'
    assert data['budget'] == 24 and len(data['results']) == 12
    passed = []
    for candidate in data['results']:
        check = next(row for row in candidate['contract']['checks'] if row['kind'] == 'count')
        assert (check['low'], check['high'], check['aim']) == (3, 3, 3)
        assert check['value'] == candidate['metrics']['major_continent_count']
        assert check['passed'] == (candidate['metrics']['major_continent_count'] == 3)
        passed.append(candidate['contract']['passed'])
    assert passed == sorted(passed, reverse=True)
    # A card's fit line says it missed; its tip says what was wanted.
    assert page.locator('#seed-grid .candidate-fit.failed').count() == passed.count(False)
    tips = page.locator('#seed-grid .candidate-fit.failed').evaluate_all(
        "rows => rows.map(row => row.dataset.tip || '')")
    assert all('Must-have missed:' in tip for tip in tips)


def test_conflicting_checks_stop_search_and_return_focus_to_the_brief(atlas_page):
    page = open_brief(atlas_page)
    # The requirements are the brief's Limits section.
    page.locator('#brief-tab-limits').click()
    control = page.locator('#brief-must-have')
    control.fill('three continents, four continents')
    page.locator('.thesis-search-contract [role="alert"]').wait_for()
    page.locator('#create-step-candidates').click()
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed') as pending:
        page.locator('#btn-roll-batch').click()
        atlas_page.answer_suggestions('without')
    assert pending.value.json()['budget'] == 0
    page.locator('#seed-grid').filter(has_text='Two of your checks disagree').wait_for(
        state='attached')
    # Back on the brief, where the checks are fixed.
    page.locator('#create-stage-describe').wait_for(state='visible')
    assert control.evaluate('el => document.activeElement === el')
