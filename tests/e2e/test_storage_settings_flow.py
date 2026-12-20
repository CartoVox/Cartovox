"""Settings, Data & privacy: storage is measured and managed after Settings mounts on first open."""
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_storage_report_preview_and_retention_work_in_lazy_settings(atlas_page):
    page = atlas_page.page
    calls = []
    page.on('request', lambda request: calls.append(request.url.split('/api/', 1)[1])
            if '/api/storage' in request.url else None)
    assert page.locator('#storage-disclosure').count() == 0
    page.locator('[data-app-settings-launcher]:visible').click()
    dialog = page.locator('#app-settings')
    dialog.wait_for(state='visible')
    dialog.locator('[data-settings-section="data"]').click()
    # A repeated mount announcement must not bind the same controls twice.
    page.evaluate("dispatchEvent(new CustomEvent('atlas:settings-mounted'))")

    dialog.locator('#storage-disclosure summary').click()
    expect(dialog.locator('#storage-library-total')).to_contain_text(re.compile(r'^Library: .+ free of '))
    expect(dialog.locator('#storage-measured')).to_contain_text('Measured ')
    expect(dialog.locator('#storage-breakdown .storage-row').first).to_be_visible()
    expect(dialog.locator('#storage-cache-note')).to_contain_text('rebuildable display cache')
    assert dialog.locator('#storage-cache-max-mb').input_value()
    expect(dialog.locator('#storage-status')).to_have_text('')
    assert calls == ['storage']

    dialog.locator('#btn-storage-preview').click()
    expect(dialog.locator('#storage-status')).to_have_text(
        re.compile(r'^(Nothing to remove\.|Review the list, then choose Remove display cache\.)$'))
    assert calls == ['storage', 'storage/cleanup/preview']

    dialog.locator('#storage-cache-max-age').fill('45')
    dialog.locator('#btn-storage-save-policy').click()
    expect(dialog.locator('#storage-status')).to_contain_text('Retention preference saved.')
    assert calls == ['storage', 'storage/cleanup/preview', 'storage/policy']
    dialog.locator('#btn-storage-refresh').click()
    expect(dialog.locator('#storage-cache-max-age')).to_have_value('45')
    assert calls[-1] == 'storage'
