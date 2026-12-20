"""The frame-rate meter: F8 anywhere and Settings › Performance agree (11 Dec 2026)."""
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_f8_and_the_setting_show_and_hide_one_frame_rate_meter(atlas_page):
    page = atlas_page.page
    meter = page.locator('#frame-rate-meter')
    expect(meter).to_have_count(0)
    page.keyboard.press('F8')
    expect(meter).to_be_visible()
    # A second has passed: frames counted and the work per frame named, to
    # one decimal (1.3.1; it named the slowest frame interval).
    expect(meter).to_contain_text('worst', timeout=5000)
    assert re.search(r'^\d+ fps · work \d+\.\d{1,2} ms avg · \d+\.\d{1,2} ms worst$', meter.inner_text()), meter.inner_text()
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
    atlas_page.failures.ignore_navigation_aborts = True
    page.reload(wait_until='load')
    atlas_page.failures.ignore_navigation_aborts = False
    # The choice is remembered, like every Performance setting.
    expect(page.locator('#frame-rate-meter')).to_be_visible(timeout=15000)
    page.keyboard.press('F8')
    expect(page.locator('#frame-rate-meter')).to_have_count(0)


@pytest.mark.parametrize('size', [(1440, 900), (960, 640)])
def test_the_frame_rate_meter_sits_below_the_header_not_on_it(atlas_page, size):
    """It covered the world chip and the search box in the header (QA116S)."""
    page = atlas_page.page
    page.set_viewport_size({'width': size[0], 'height': size[1]})
    page.locator('button.workspace-btn[data-workspace="create"]').first.click()
    expect(page.locator('.context-nav-row')).to_be_visible()
    page.keyboard.press('F8')
    meter = page.locator('#frame-rate-meter')
    expect(meter).to_contain_text('worst', timeout=5000)
    # Nothing in it is cut off.
    assert page.evaluate("(m => m.scrollWidth <= m.clientWidth + 1)(document.getElementById('frame-rate-meter'))")
    overlap = page.evaluate("""() => {
      const m = document.getElementById('frame-rate-meter').getBoundingClientRect();
      return [...document.querySelectorAll('.app-header, .context-nav-row')]
        .map(row => row.getBoundingClientRect())
        .filter(r => r.width > 0 && r.height > 0)
        .filter(r => m.left < r.right && r.left < m.right && m.top < r.bottom && r.top < m.bottom)
        .map(r => [r.top, r.bottom]);
    }""")
    assert overlap == [], overlap
    box = meter.bounding_box()
    assert box['x'] + box['width'] <= size[0] and box['y'] + box['height'] <= size[1]
