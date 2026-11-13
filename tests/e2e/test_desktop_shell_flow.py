"""The desktop shell's page side, driven through a stand-in native bridge.

desktop-shell.js loads only when the bridge answers, so the Library's first
paint never carries it. Once there it tells the shell the menu bar's words
and the open world, offers to reopen a world after CartoVox closed without
being quit, runs what the menu bar asks for, and takes a map dropped on
the window into the Import door instead of WebKit showing the picture in
place of the app.
"""
from __future__ import annotations

from pathlib import Path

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


def test_a_double_clicked_project_is_imported_and_opened(atlas_page, tmp_path, monkeypatch):
    """The system or a second launch hands the shell a .cartovox file; the
    page imports it by the shell's token, as a chosen backup would be."""
    from desktop.shell import OPENED_FILES_DIR_ENV, OpenedFiles
    from world.project_backup import export_project_backup

    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    archive = Path(export_project_backup(str(atlas_page.server.world_dir),
                                         output_path=str(tmp_path / "Fixture.cartovox")))
    entry = OpenedFiles(tmp_path / "state").add(archive)
    monkeypatch.setenv(OPENED_FILES_DIR_ENV, str(tmp_path / "state" / "opened"))
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith("/api/project-backup/import-opened"),
                              timeout=60_000) as imported:
        page.evaluate("""entry => {
          localStorage.setItem('cartovox.desktopWelcomeVersion', '9.9.9');
          window.pywebview = {api: {
            get_app_info: async () => ({ok: true, name: 'CartoVox', version: '9.9.9', packaged: true}),
            menu_labels: async () => ({ok: true, menu: false, labels: []}),
            sync_shell: async () => ({ok: true}),
            take_opened_files: async () => {
              const files = window.openedOnce ? [] : [entry];
              window.openedOnce = true;
              return {ok: true, files};
            },
            take_recovery: async () => ({ok: true, recovery: null}),
          }};
          dispatchEvent(new Event('pywebviewready'));
        }""", entry)
    assert imported.value.status == 201
    world_id = imported.value.json()["world_id"]
    page.wait_for_function("id => globalThis.AtlasHelpers?.appState?.()?.activeWorldId === id",
                           arg=world_id, timeout=60_000)
    # The token is spent: the same file is not imported twice.
    assert not (tmp_path / "state" / "opened" / f"{entry['token']}.json").exists()


def test_usage_and_crash_reports_stay_off_until_ticked(atlas_page):
    """Settings › Data & privacy: the report is off, nothing is asked at
    launch, ticking shows the random id it goes under, Reset id makes a new
    one and unticking hides it again."""
    page = atlas_page.page
    page.wait_for_function("performance.getEntriesByName('cartovox.library.paint').length === 1")
    page.evaluate("""() => {
      localStorage.setItem('cartovox.desktopWelcomeVersion', '9.9.9');
      window.reportCalls = [];
      let state = {ok: true, available: true, enabled: false, install_id: '', last_sent_utc: ''};
      let next = 1;
      const id = () => String(next++).repeat(32).slice(0, 32);
      window.pywebview = {api: {
        get_app_info: async () => ({ok: true, name: 'CartoVox', version: '9.9.9', packaged: true}),
        menu_labels: async () => ({ok: true, menu: false, labels: []}),
        sync_shell: async () => ({ok: true}),
        take_opened_files: async () => ({ok: true, files: []}),
        take_recovery: async () => ({ok: true, recovery: null}),
        usage_report_settings: async () => { reportCalls.push('read'); return state; },
        set_usage_report: async on => {
          reportCalls.push(on ? 'on' : 'off');
          state = {...state, enabled: on, install_id: on ? id() : ''};
          return state;
        },
        reset_usage_report_id: async () => {
          reportCalls.push('reset');
          state = {...state, install_id: id()};
          return state;
        },
      }};
      dispatchEvent(new Event('pywebviewready'));
    }""")
    page.wait_for_function("typeof window.CartoVoxDesktopShell === 'object'")
    page.evaluate("window.atlasAppSettingsSurface.open('data')")
    box = page.locator("#settings-usage-report")
    expect(box).to_be_visible()
    tick = page.locator("#settings-usage-report-on")
    expect(tick).not_to_be_checked()
    expect(page.locator("#settings-usage-report-id-row")).to_be_hidden()
    expect(page.locator("#btn-settings-usage-report-reset")).to_be_hidden()
    expect(box).to_contain_text("nothing is sent until you do")
    assert page.evaluate("window.reportCalls") == ["read"], "nothing changes until ticked"

    tick.check()
    expect(page.locator("#settings-usage-report-id")).to_have_text("1" * 32)
    expect(page.locator("#settings-usage-report-status")).to_contain_text("are on")
    page.locator("#btn-settings-usage-report-reset").click()
    expect(page.locator("#settings-usage-report-id")).to_have_text("2" * 32)
    tick.uncheck()
    expect(page.locator("#settings-usage-report-id-row")).to_be_hidden()
    expect(page.locator("#settings-usage-report-status")).to_contain_text("deleted")
    assert page.evaluate("window.reportCalls") == ["read", "on", "reset", "off"]
