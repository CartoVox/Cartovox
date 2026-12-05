"""Opt-in device setting persists independently of authored source worlds."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from playwright.sync_api import expect
from axe_probe import audit
pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_gpu_choice_and_cpu_fallback_remain_accessible(atlas_page, theme, monkeypatch):
    page=atlas_page.page;atlas_page.set_theme(theme)
    source=atlas_page.server.world_dir/'world_data.npz';before=hashlib.sha256(source.read_bytes()).hexdigest()
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('[data-settings-section="performance"]').click()
    selector=page.locator('#settings-gpu-backend');note=page.locator('#settings-gpu-note')
    from world import gpu_acceleration

    if gpu_acceleration.sys.platform == 'darwin':
        expect(selector).to_be_visible()
        expect(selector).to_be_enabled()
        _check_mac_gpu_choice(atlas_page, selector, note)
        monkeypatch.setattr(gpu_acceleration, 'sys', SimpleNamespace(platform='win32'))
        atlas_page.reload()
        page.locator('[data-app-settings-launcher]:visible').click()
        page.locator('[data-settings-section="performance"]').click()

    expect(note).to_have_text(
        'GPU acceleration is available only on Macs. Your CPU builds the same worlds.')
    expect(selector).to_be_hidden()
    expect(page.locator('#settings-gpu-precision')).to_be_hidden()
    assert hashlib.sha256(source.read_bytes()).hexdigest()==before
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    reports=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e17-browser'))/(theme+'-'+atlas_page.viewport['name'])
    reports.mkdir(parents=True,exist_ok=True)
    audit(page,reports/'axe.json');page.screenshot(path=str(reports/'gpu-settings.png'))


def _check_mac_gpu_choice(atlas_page, selector, note):
    page = atlas_page.page
    available=selector.locator('[value="metal"]').is_enabled()
    if available:
        selector.select_option('metal')
        expect(note).to_contain_text('Saved; new generation and rendering')
        stored=atlas_page.server.data_root/'performance.json'
        assert json.loads(stored.read_text())['gpu_backend']=='metal'
        atlas_page.reload()
        page.locator('[data-app-settings-launcher]:visible').click()
        page.locator('[data-settings-section="performance"]').click()
        expect(selector).to_have_value('metal')
        selector.select_option('cpu');expect(note).to_contain_text('Saved; new generation and rendering')
        assert json.loads(stored.read_text())['gpu_backend']=='cpu'
    else:
        expect(selector).to_have_value('cpu');expect(note).to_contain_text('CPU remains available')
        assert selector.locator('[value="metal"]').is_disabled()
