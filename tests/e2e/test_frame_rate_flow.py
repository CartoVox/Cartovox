"""The frame-rate meter: F8 anywhere and Settings › Performance agree (11 Dec 2026)."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_f8_and_the_setting_show_and_hide_one_frame_rate_meter(atlas_page):
    page = atlas_page.page
    meter = page.locator('#frame-rate-meter')
    expect(meter).to_have_count(0)
    page.keyboard.press('F8')
    expect(meter).to_be_visible()
    # A second has passed: frames counted and the slowest frame named.
    expect(meter).to_contain_text('slowest', timeout=5000)
    assert page.evaluate("atlasAppSettings.get().workspace.frameRate") is True
    # It never takes a click meant for the app beneath it.
    assert page.evaluate("getComputedStyle(document.getElementById('frame-rate-meter')).pointerEvents") == 'none'
    page.evaluate("window.atlasAppSettingsSurface.open('performance')")
    on = page.locator('#settings-frame-rate input[value="on"]')
    expect(on).to_be_checked()
    page.locator('#settings-frame-rate input[value="off"]').check()
    expect(meter).to_have_count(0)
    page.keyboard.press('Escape')
    page.keyboard.press('F8')
    expect(meter).to_be_visible()
    page.reload(wait_until='load')
    # The choice is remembered, like every Performance setting.
    expect(page.locator('#frame-rate-meter')).to_be_visible(timeout=15000)
    page.keyboard.press('F8')
    expect(page.locator('#frame-rate-meter')).to_have_count(0)
