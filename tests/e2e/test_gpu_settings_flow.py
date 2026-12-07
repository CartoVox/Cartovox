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

    desktop = """() => {
        window.fakeDrawing = {renderer: 'NVIDIA GeForce RTX 4070', safe: false};
        window.pywebview = {api: {
            system_profile: async () => ({
                ok: true, profile: {gpus: [], webgl: {renderer: window.fakeDrawing.renderer}},
                recommendations: window.fakeDrawing.safe ? [{rule: 'x3-software-webgl'}] : [],
            }),
            graphics_settings: async () => ({ok: true, supported: true, safe: window.fakeDrawing.safe}),
        }};
    }"""
    if gpu_acceleration.sys.platform == 'darwin':
        expect(selector).to_be_visible()
        expect(selector).to_be_enabled()
        _check_mac_gpu_choice(atlas_page, selector, note)
        monkeypatch.setattr(gpu_acceleration, 'sys', SimpleNamespace(platform='win32'))
        atlas_page.reload()

    page.evaluate(desktop)
    page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
    if not page.locator('[data-settings-section="performance"]').is_visible():
        page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('[data-settings-section="performance"]').click()
    expect(note).to_have_text(
        'World builds use the processor on Windows and Linux. GPU acceleration for builds is an experiment on Macs.')
    gpu = page.locator('#settings-gpu')
    expect(gpu).to_contain_text('The map window and 3D views can still use your graphics card.')
    expect(gpu.locator('[data-webgl-renderer]')).to_have_text('NVIDIA GeForce RTX 4070')
    expect(gpu.locator('[data-safe-graphics-state]')).to_have_text('Off for this launch')
    page.evaluate("Object.assign(window.fakeDrawing, {renderer: 'SwiftShader', safe: true})")
    page.locator('[data-settings-section="appearance"]').click()
    page.locator('[data-settings-section="performance"]').click()
    expect(gpu.locator('[data-webgl-renderer]')).to_have_text('SwiftShader (software rendering)')
    expect(gpu.locator('[data-safe-graphics-state]')).to_have_text('On for this launch')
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
