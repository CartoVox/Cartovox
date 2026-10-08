"""Browser journey: see, apply and audit the checks a shortlist actually uses."""
import pytest

pytestmark = pytest.mark.e2e


def open_brief(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    page.get_by_role('button', name='Generate a new world').click()
    page.get_by_role('button', name='Writing and world building').click()
    return page


def test_search_review_is_directly_reachable_from_advanced_and_reports_unapplied_prose(atlas_page, tmp_path):
    page = open_brief(atlas_page)
    page.locator('#brief-thesis').fill('Three continents surround a contested sea.')
    review = page.locator('#btn-brief-review-checks')
    page.wait_for_function("document.getElementById('btn-brief-review-checks').textContent.includes('unapplied')")
    assert 'Review 2 active checks' in review.inner_text()
    assert page.locator('#brief-must-have').input_value() == ''
    page.locator('#brief-tab-advanced').click()
    review.click()
    page.locator('#brief-section-story').wait_for(state='visible')
    checks = page.locator('.thesis-search-contract')
    assert checks.get_attribute('open') is not None
    assert '≥ 3 and ≤ 7' in checks.inner_text()
    assert checks.locator('summary').evaluate('el => el === document.activeElement')
    page.locator('[data-thesis-apply="must_have.continent_count"]').click()
    page.wait_for_function("document.getElementById('brief-must-have').value === 'exactly 3 major continents'")
    page.locator('.thesis-checklist').filter(has_text='exactly 3 major continents').wait_for()
    assert 'Major continent variety' not in checks.inner_text()
    assert 'Author decisions:' in checks.inner_text()
    review.click()
    page.wait_for_function("document.activeElement.matches('.thesis-search-contract > summary')")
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
    page.locator('#brief-budget').select_option('24')
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed', timeout=90_000) as pending:
        page.locator('#btn-roll-batch').click()
    data = pending.value.json()
    page.locator('#seed-grid .candidate-card').first.wait_for()
    assert data['brief']['must_have'][0]['rule'] == 'exactly 3 major continents'
    assert data['budget'] == 24 and len(data['results']) == 12
    passed = []
    for candidate in data['results']:
        check = next(row for row in candidate['contract']['checks'] if 'expected_count' in row)
        assert check['expected_count'] == 3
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
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.json().get('status') == 'completed') as pending:
        page.locator('#btn-roll-batch').click()
    assert pending.value.json()['budget'] == 0
    page.locator('#seed-grid').filter(has_text='Two of your checks disagree').wait_for(
        state='attached')
    # Back on the brief, where the checks are fixed.
    page.locator('#create-stage-describe').wait_for(state='visible')
    assert control.evaluate('el => document.activeElement === el')
