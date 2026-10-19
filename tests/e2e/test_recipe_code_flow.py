"""A real local codec round trip restores Create without generating a world."""
import pytest
from playwright.sync_api import expect

from e2e.test_create_flow import _open_advanced

pytestmark = pytest.mark.e2e


def _recipes(page):
    page.locator('#brief-tab-advanced').click()
    desktop = page.locator('#settings-group-nav [data-settings-group-link="recipes"]')
    if desktop.is_visible():
        desktop.click()
    else:
        page.locator('#settings-group-select').select_option('recipes')
    expect(page.locator('#btn-settings-copy-code')).to_be_visible()


def test_local_sharing_code_restores_sheet_after_confirmation(atlas_page, tmp_path):
    page = _open_advanced(atlas_page)
    launches = []
    page.on('request', lambda request: launches.append(request.url)
            if request.method == 'POST' and request.url.endswith('/api/generate') else None)
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('4471')
    page.locator('#header-memory-profile').select_option('low_memory')
    page.locator('#create-step-describe').click()
    page.locator('#brief-tab-story').click()
    thesis = 'A warm inner sea binds rival shores.'
    page.locator('#brief-thesis').fill(thesis)
    page.evaluate("openAdvancedSettings({setting:'relief_scale'})")
    relief = page.locator('#settings-body [data-setting="relief_scale"][type="number"]')
    relief.fill('1.7')
    relief.dispatch_event('change')
    _recipes(page)
    page.locator('#btn-settings-copy-code').click()
    page.wait_for_function("document.getElementById('settings-recipe-code').value.startsWith('CVX1.')")
    code = page.locator('#settings-recipe-code').input_value()
    assert len(code) < 16384
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.screenshot(path=str(tmp_path / 'sharing-code.png'))

    page.locator('#brief-tab-story').click()
    page.locator('#brief-thesis').fill('A different world.')
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('999')
    page.locator('#header-memory-profile').select_option('standard')
    page.locator('#create-step-describe').click()
    page.evaluate("openAdvancedSettings({setting:'relief_scale'})")
    relief.fill('1.1')
    relief.dispatch_event('change')
    _recipes(page)
    page.locator('#settings-recipe-code').fill(code)
    page.locator('#btn-settings-load-code').click()
    expect(page.locator('#text-input-modal')).to_be_visible()
    # Decoding is a preview: the live sheet changes only after confirmation.
    assert page.locator('#header-seed-input').input_value() == '999'
    page.locator('#text-input-submit').click()
    expect(page.locator('#text-input-modal')).to_be_hidden()
    expect(page.locator('#header-seed-input')).to_have_value('4471')
    expect(page.locator('#brief-thesis')).to_have_value(thesis)
    expect(page.locator('#header-memory-profile')).to_have_value('low_memory')
    page.wait_for_function("state.settingsValues.relief_scale === 1.7")
    expect(page.locator('#settings-recipe-status')).to_contain_text('Loaded this sharing code')
    _recipes(page)
    damaged = code[:-1] + ('0' if code[-1] != '0' else '1')
    page.locator('#settings-recipe-code').fill(damaged)
    with page.expect_response(lambda response: response.url.endswith('/api/recipe/code/decode')) as rejected:
        page.locator('#btn-settings-load-code').click()
    assert rejected.value.status == 422
    expect(page.locator('#settings-recipe-status')).to_contain_text('damaged or incomplete')
    expect(page.locator('#text-input-modal')).to_be_hidden()
    expect(page.locator('#header-seed-input')).to_have_value('4471')
    assert page.evaluate('state.settingsValues.relief_scale') == 1.7
    # This deliberate malformed request must return 422; excuse only its
    # browser resource diagnostic, leaving every unexpected error collected.
    expected = [message for message in atlas_page.failures.console_errors if message in (
        'Failed to load resource: the server responded with a status of 422 (Unprocessable Entity)',
        'Failed to load resource: the server responded with a status of 422 (Unprocessable Content)')]
    assert len(expected) == 1
    atlas_page.failures.console_errors.remove(expected[0])
    assert launches == []
