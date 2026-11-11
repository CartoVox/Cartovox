"""The desktop shell's page side, driven through a stand-in native bridge.

desktop-shell.js loads only when the bridge answers, so the Library's first
paint never carries it. Once there it tells the shell the menu bar's words
and the open world, offers to reopen a world after CartoVox closed without
being quit, runs what the menu bar asks for, and takes a map dropped on
the window into the Import door instead of WebKit showing the picture in
place of the app.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop", reason="the desktop app's own window")]

def test_the_desktop_shell_menu_recovery_and_drop(atlas_page):
    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    assert page.evaluate("typeof window.CartoVoxDesktopShell") == "undefined"
    page.evaluate("""() => {
      localStorage.setItem('cartovox.desktopWelcomeVersion', '9.9.9');
      window.shellCalls = [];
      window.pywebview = {api: {
        get_app_info: async () => ({ok: true, name: 'CartoVox', version: '9.9.9', packaged: true}),
        menu_labels: async () => ({ok: true, menu: true, labels: ['File', 'View', 'New World']}),
        sync_shell: async state => { shellCalls.push(state); return {ok: true}; },
        take_opened_files: async () => ({ok: true, files: []}),
        take_recovery: async () => ({ok: true, recovery: {
          world: {id: 'world_gone', name: 'Aldermere'}, work: 'Building a world (62% · Rivers)'}}),
        open_feedback_page: async () => { shellCalls.push('discord'); return {ok: true}; },
      }};
      dispatchEvent(new Event('pywebviewready'));
    }""")
    page.wait_for_function("window.shellCalls.some(row => row.labels)")
    sent = page.evaluate("window.shellCalls.find(row => row.labels)")
    assert sent["labels"] == {"File": "File", "View": "View", "New World": "New World"}
    assert sent["world"] is None and isinstance(sent["recent"], list)

    # The run before this one never closed: say so, and what was running.
    recovery = page.locator("#desktop-recovery")
    expect(recovery).to_be_visible()
    expect(recovery).to_contain_text("“Aldermere” was open.")
    expect(recovery).to_contain_text("62% · Rivers")
    # That world is not in this Library, so there is nothing to reopen.
    expect(recovery.get_by_role("button", name="Reopen Aldermere")).to_have_count(0)
    recovery.get_by_role("button", name="Report on Discord").click()
    page.wait_for_function("window.shellCalls.includes('discord')")
    recovery.get_by_role("button", name="Not now").click()
    expect(recovery).to_have_count(0)

    # A menu choice runs the palette's own command.
    page.evaluate("CartoVoxDesktopShell.run('menu:palette')")
    expect(page.locator(".cmdk").first).to_be_visible()
    page.keyboard.press("Escape")

    # A map dropped anywhere on the window starts an import.
    with page.expect_response("**/api/import-workshop/inspect", timeout=30_000) as inspected:
        page.evaluate("""async () => {
          const canvas = document.createElement('canvas');
          canvas.width = canvas.height = 64;
          const pen = canvas.getContext('2d');
          pen.fillStyle = '#204060'; pen.fillRect(0, 0, 64, 64);
          pen.fillStyle = '#c0a060'; pen.beginPath(); pen.arc(32, 32, 18, 0, 7); pen.fill();
          const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
          const transfer = new DataTransfer();
          transfer.items.add(new File([blob], 'coast.png', {type: 'image/png'}));
          const target = document.getElementById('archive-grid') || document.body;
          const over = new DragEvent('dragover', {bubbles: true, cancelable: true, dataTransfer: transfer});
          target.dispatchEvent(over);
          window.dragAccepted = over.defaultPrevented;
          window.veilShown = !!document.querySelector('.desktop-drop-veil.is-shown');
          target.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: transfer}));
        }""")
    assert page.evaluate("window.dragAccepted") is True
    assert page.evaluate("window.veilShown") is True
    expect(page.locator(".desktop-drop-veil.is-shown")).to_have_count(0)
    # Create opens on the import route with the picture attached, as its own
    # chooser would have attached it.
    page.locator("#tab-explorer.active").wait_for(state="visible")
    assert inspected.value.ok
