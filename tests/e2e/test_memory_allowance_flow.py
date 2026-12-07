"""Settings, Performance: the atlas memory allowance is chosen and kept by the computer."""
import json
import pytest
from playwright.sync_api import expect
pytestmark = pytest.mark.e2e


def test_the_memory_allowance_is_chosen_saved_and_put_back(atlas_page, tmp_path):
    page = atlas_page.page
    page.locator("[data-app-settings-launcher]:visible").click()
    page.locator('[data-settings-section="performance"]').click()
    select = page.locator('#settings-memory-allowance')
    expect(select).to_be_visible()
    note = page.locator('#settings-memory-note')
    note.get_by_text('Automatic: one plate at a time', exact=False).wait_for()
    assert select.evaluate("node=>[...node.options].map(o=>o.value)")[:2] == ['', '8']
    stored = atlas_page.server.data_root / 'performance.json'
    expected=json.loads(stored.read_text()) if stored.exists() else {}
    # Saving writes the whole machine record: the build cores and priority
    # (Settings › Performance, M2) come along at their defaults.
    expected.setdefault('build_cores', None)
    expected.setdefault('build_priority', 'normal')
    select.select_option('8')
    note.get_by_text('Saved; it applies from the next atlas drawn.', exact=False).wait_for()
    stored = atlas_page.server.data_root / 'performance.json'
    expected['memory_allowance_gb']=8
    assert json.loads(stored.read_text()) == expected
    assert 'fits in 8 GB together' in note.inner_text()
    page.locator('#settings-memory').screenshot(path=str(tmp_path / 'memory-allowance.png'))
    select.select_option('')
    note.get_by_text('Automatic: one plate at a time', exact=False).wait_for()
    expected['memory_allowance_gb']=None
    assert json.loads(stored.read_text()) == expected
