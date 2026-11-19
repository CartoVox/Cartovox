"""A pending Atlas refresh keeps the displayed controls usable and their choices."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _pending_refresh(app):
    page, world = app.page, app.server.world_dir
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['atlas_render'] = {'deferred': [{'kind': 'region', 'title': 'Waiting realm'}],
                               'selection': {'region_plates': 'realms'}, 'available_later': True}
    path.write_text(json.dumps(summary))
    app.open_fixture_world()
    app.open_workspace('world', 'atlas')
    expect(page.locator('#deferred-atlas-region-outline')).to_be_visible()
    app.open_tab('studio')
    held = []
    pattern = '**/api/worlds/*/plates'
    page.route(pattern, lambda route: held.append(route))
    app.open_tab('atlas')
    page.wait_for_function("document.getElementById('atlas-plate-list').getAttribute('aria-busy') === 'true'")
    # Pump browser events until the actual request has reached its route.
    page.wait_for_function('true')
    assert held
    return page, held, pattern


def test_refresh_preserves_choices_made_while_reading(atlas_page):
    page, held, pattern = _pending_refresh(atlas_page)
    try:
        page.locator('#deferred-atlas-region-outline').select_option('none')
        page.locator('#deferred-atlas-label-output').select_option('unlabelled')
    finally:
        for route in held:
            route.continue_()
        page.unroute(pattern)
    page.wait_for_function("document.getElementById('atlas-plate-list').getAttribute('aria-busy') !== 'true'")
    expect(page.locator('#deferred-atlas-region-outline')).to_have_value('none')
    expect(page.locator('#deferred-atlas-label-output')).to_have_value('unlabelled')


def test_visible_resume_still_works_during_refresh(atlas_page):
    page, held, pattern = _pending_refresh(atlas_page)
    page.route('**/atlas/render-deferred', lambda route: route.fulfill(
        status=400, json={'error': 'Intentional resume check; saved world kept.'}))
    try:
        page.locator('#deferred-atlas-region-outline').select_option('none')
        with page.expect_response('**/atlas/render-deferred', timeout=5000) as result:
            page.locator('#btn-render-deferred-atlas-draft').click()
        assert result.value.request.post_data_json['region_outline'] is False
        expect(page.locator('#generation-step-text')).to_contain_text('Intentional resume check')
        message = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
        assert atlas_page.failures.console_errors.count(message) == 1
        atlas_page.failures.console_errors.remove(message)
    finally:
        for route in held:
            route.continue_()
        page.unroute(pattern)


def test_previous_world_controls_cannot_target_a_changed_identity(recovery_page):
    page, held, pattern = _pending_refresh(recovery_page)
    original = page.evaluate('state.activeWorldId')
    attempts = []
    page.route('**/atlas/render-deferred', lambda route: (
        attempts.append(route.request.url), route.fulfill(status=400, json={'error': 'Wrong world'})))
    try:
        # Isolate the interval between switching the active identity and the
        # replacement list arriving. The old visible DOM must be inert then.
        page.evaluate("""() => {
          state.activeWorldId = 'world_recovery_fixture';
          document.getElementById('btn-render-deferred-atlas-draft').click();
        }""")
        page.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        assert attempts == []
        assert not page.evaluate('state.isGenerating')
    finally:
        page.evaluate('id=>state.activeWorldId=id', original)
        for route in held:
            route.continue_()
        page.unroute(pattern)
