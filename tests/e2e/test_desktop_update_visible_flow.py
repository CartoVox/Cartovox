"""A newer CartoVox is seen on the title screen and at every way into
Settings (web/desktop-shell.js), through a stand-in native bridge whose
updater has a version on offer.

The title screen carries one line with the version, Update and restart and
its notes, in view without scrolling and nothing cut off at a laptop and a
smallest window; the title menu's Settings and the rail's Settings button wear a dot
and say so; Settings opened from the dot shows Updates & support with the
update's own button focused.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from clipped_text import scan

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop", reason="the desktop app's own window")]

SHOTS = Path(os.environ.get("CARTOVOX_E2E_SHOTS", "/tmp/cvx-uv"))
BRIDGE = """
  localStorage.setItem('cartovox.desktopWelcomeVersion', '1.0.1');
  window.updateCalls = [];
  const offer = {available: true, automatic: true, phase: 'offer', manual: false, running_version: '1.0.1',
    version: '1.0.2', received: 0, size: 100, can_restart: true, can_download: true, message: null,
    downloaded: false, skipped: null};
  window.pywebview = {api: {
    get_app_info: async () => ({ok: true, name: 'CartoVox', version: '1.0.1', packaged: true}),
    menu_labels: async () => ({ok: true, menu: false, labels: []}),
    sync_shell: async () => ({ok: true}),
    take_opened_files: async () => ({ok: true, files: []}),
    take_recovery: async () => ({ok: true, recovery: null}),
    update_status: async () => offer,
    update_action: async action => { updateCalls.push(action); return offer; },
  }};
"""


def _in_view(page, selector):
    """The element's box sits inside the window and its words all show."""
    return page.evaluate("""selector => {
      const box = document.querySelector(selector).getBoundingClientRect();
      const screen = document.getElementById('title-screen');
      const cut = [...document.querySelectorAll(selector + ', ' + selector + ' *')]
        .filter(node => node.getClientRects().length && node.scrollWidth > node.clientWidth + 1
          && getComputedStyle(node).overflow !== 'visible')
        .map(node => node.className);
      return {inside: box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight,
              scrolled: screen.scrollTop, cut};
    }""", selector)


def test_an_update_on_offer_shows_on_the_title_screen_and_dots_settings(atlas_page):
    page = atlas_page.page
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.add_init_script(BRIDGE)
    page.evaluate("() => sessionStorage.removeItem('cartovox.titleScreenSeen')")
    atlas_page.reload()
    page.locator("#title-screen").wait_for(state="visible")
    line = page.locator("#title-update")
    expect(line).to_be_visible(timeout=20_000)
    expect(line.locator('[role="status"]')).to_have_text("CartoVox 1.0.2 is available.")
    expect(line.get_by_role("button", name="Update and restart")).to_be_visible()
    expect(line.get_by_role("button", name="What’s new in 1.0.2")).to_be_visible()
    title_settings = page.locator('#title-screen [data-title-action="settings"]')
    expect(title_settings.locator(".update-dot")).to_be_visible()
    expect(title_settings).to_contain_text("Update available")
    # The line is the notice here: no toast on top of it.
    expect(page.locator(".interaction-notice", has_text="is available")).to_have_count(0)

    for name, (width, height) in {"laptop": (1180, 720), "minimum": (960, 640)}.items():
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_function("document.getElementById('title-update').getBoundingClientRect().width > 0")
        page.locator("#title-screen").evaluate("screen => screen.scrollTo(0, 0)")
        placed = _in_view(page, "#title-update")
        assert placed == {"inside": True, "scrolled": 0, "cut": []}, (name, placed)
        clipped = [row for row in scan(page) if "1.0.2" in row["text"] or "Update" in row["text"]]
        assert clipped == [], (name, clipped)
        page.screenshot(path=str(SHOTS / f"title-update-{name}.png"))

    # The keyboard reaches it, and its button runs the update.
    page.set_viewport_size({"width": 1180, "height": 720})
    line.get_by_role("button", name="Update and restart").focus()
    page.keyboard.press("Enter")
    page.wait_for_function("window.updateCalls.includes('download')")

    # The rail's Settings button wears the dot too, and opens on the update.
    page.keyboard.press("Escape")
    page.wait_for_function("document.documentElement.dataset.titleScreen === 'left'")
    launcher = page.locator("#app-settings-launcher")
    expect(launcher.locator(".update-dot")).to_be_visible()
    expect(launcher).to_have_attribute("aria-label", "App settings — update available")
    launcher.click()
    expect(page.locator("#desktop-updates")).to_be_visible()
    expect(page.locator('#app-settings [data-settings-section="updates"] .update-dot')).to_be_visible()
    page.wait_for_function("document.activeElement?.id === 'btn-desktop-update-download'")
    page.screenshot(path=str(SHOTS / "settings-update-dot.png"))
