"""Safe graphics from Settings: the bridge, the saved choice, Restart now,
and the page's switch and display notice (desktop/startup_watch.py,
desktop/api.py, web/desktop-shell.js)."""

import json
import logging

import pytest

from desktop import startup_watch
from desktop.api import DesktopApi
from desktop.startup_watch import (
    GRAPHICS_FILENAME, NORMAL_GRAPHICS_FLAG, QTWEBENGINE_FLAGS_ENV, SAFE_GRAPHICS_ENV,
    SAFE_GRAPHICS_FLAG, WEBVIEW2_ARGUMENTS_ENV, StartupTrail, choose_graphics,
)
from tests.test_desktop_api import make_session
from tests.test_desktop_launcher import CocoaLikeWindow, FakeSession
from tests.test_desktop_shell import NODE, _node


def _api(tmp_path, monkeypatch, platform="win32", argv=(), environ=None, place="one"):
    monkeypatch.setattr(startup_watch.sys, "platform", platform)
    monkeypatch.setattr("desktop.api.sys.argv", ["cartovox", *argv])
    for key in (SAFE_GRAPHICS_ENV,):
        monkeypatch.delenv(key, raising=False)
    for key, value in (environ or {}).items():
        monkeypatch.setenv(key, value)
    return DesktopApi(make_session(tmp_path / place), path_opener=lambda _path: None)


def test_settings_saves_safe_graphics_for_the_next_launch_in_graphics_json(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    state = tmp_path / "one" / "state"
    assert api.graphics_settings() == {"ok": True, "supported": True, "safe": False, "saved": False, "choice": None,
                                       "next": False, "automatic": None, "forced_by": None,
                                       "can_restart": False}
    turned_on = api.set_safe_graphics(True)
    assert turned_on["ok"] is True and turned_on["saved"] is True and turned_on["next"] is True
    # In effect only from the next launch.
    assert turned_on["safe"] is False
    record = json.loads((state / GRAPHICS_FILENAME).read_text(encoding="utf-8"))
    assert record["safe"] is True and record["chosen_in"] == "settings"

    # The launch reads the same file, and says where the choice came from.
    environ = {}
    log = logging.getLogger("test.graphics")
    assert choose_graphics(StartupTrail(tmp_path / "logs"), state, log, argv=[],
                           environ=environ, platform="win32") is True
    assert WEBVIEW2_ARGUMENTS_ENV in environ
    assert startup_watch.safe_graphics_choice([], {}, record) == (True, "chosen in Settings")

    api._safe_graphics = True
    turned_off = api.set_safe_graphics(False)
    assert turned_off["ok"] is True and turned_off["next"] is False and turned_off["safe"] is True
    # Off is kept as a choice, so a system that starts safe automatically stays off.
    assert json.loads((state / GRAPHICS_FILENAME).read_text(encoding="utf-8"))["safe"] is False
    # Anything but a real true is off.
    assert api.set_safe_graphics("yes")["next"] is False


def test_recommendation_cannot_overwrite_newer_safe_graphics_choice(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    review = api.graphics_settings()
    assert api.set_safe_graphics(False)["ok"]
    refused = api.set_safe_graphics(True, review)
    assert not refused["ok"]
    assert "changed after review" in refused["error"]
    assert not api.graphics_settings()["next"]
    assert api.set_safe_graphics(True, api.graphics_settings())["next"]


def test_a_launch_flag_or_the_variable_decides_and_settings_cannot_change_it(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch, argv=[SAFE_GRAPHICS_FLAG])
    api._safe_graphics = True
    settings = api.graphics_settings()
    assert settings["forced_by"] == "flag" and settings["next"] is True and settings["saved"] is False
    refused = api.set_safe_graphics(False)
    assert refused["ok"] is False and refused["error"] == "How CartoVox was started decides Safe graphics."
    assert not (tmp_path / "one" / "state" / GRAPHICS_FILENAME).exists()

    api = _api(tmp_path, monkeypatch, argv=[NORMAL_GRAPHICS_FLAG], place="two")
    assert api.graphics_settings()["forced_by"] == "flag"
    assert api.graphics_settings()["next"] is False

    api = _api(tmp_path, monkeypatch, platform="linux", environ={SAFE_GRAPHICS_ENV: "1"},
               place="three")
    settings = api.graphics_settings()
    assert settings["forced_by"] == "env" and settings["next"] is True
    assert api.set_safe_graphics(True)["ok"] is False


def test_a_mac_has_no_safe_graphics_switch(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch, platform="darwin")
    assert api.graphics_settings() == {"ok": True, "supported": False}
    refused = api.set_safe_graphics(True)
    assert refused["ok"] is False and refused["supported"] is False
    assert not (tmp_path / "one" / "state" / GRAPHICS_FILENAME).exists()


def test_a_choice_that_could_not_be_written_says_so(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    monkeypatch.setattr(startup_watch, "write_graphics", lambda *_args: None)
    refused = api.set_safe_graphics(True)
    assert refused["ok"] is False
    assert refused["error"] == "CartoVox could not save this choice on this computer."


def test_restart_now_takes_the_close_road_and_relaunches_only_after_a_close(tmp_path, monkeypatch):
    import desktop.launcher as launcher
    api = _api(tmp_path, monkeypatch)
    assert api.restart_app()["ok"] is False
    restarted = []
    api._restart_window = lambda: restarted.append(True)
    assert api.restart_app() == {"ok": True} and restarted == [True]
    assert api.graphics_settings()["can_restart"] is True

    # A close the author cancels leaves no relaunch behind for the next one.
    session = FakeSession([{"world_id": "w", "kind": "generation", "progress": 10,
                            "current_step": "Raising mountains"}])
    window = CocoaLikeWindow(answers=[False])
    assert window.close(lambda w, s: launcher._close_with_saved_tracing(w, s, relaunch=True),
                        session) is False
    while getattr(window, "_atlas_close_pending", False):
        window.destroyed.wait(0.01)
    assert not window.destroyed.is_set()
    assert not getattr(window, "_cartovox_relaunch", False)
    # Once it closes, main hands back the relaunch code.
    window = CocoaLikeWindow()
    assert window.close(lambda w, s: launcher._close_with_saved_tracing(w, s, relaunch=True),
                        FakeSession([])) is False
    assert window.destroyed.wait(3.0)
    assert window._cartovox_relaunch is True


def test_the_relaunch_starts_from_the_browser_switches_before_safe_graphics(monkeypatch):
    import desktop.launcher as launcher
    started = []
    monkeypatch.setattr(launcher.subprocess, "Popen",
                        lambda command, **kwargs: started.append(kwargs["env"]))
    monkeypatch.setenv(WEBVIEW2_ARGUMENTS_ENV, "--lang=de --disable-gpu --disable-gpu-sandbox")
    monkeypatch.setenv(QTWEBENGINE_FLAGS_ENV, "--disable-gpu --disable-gpu-compositing")
    monkeypatch.setattr(launcher, "_BROWSER_ENV_AT_START",
                        {WEBVIEW2_ARGUMENTS_ENV: "--lang=de", QTWEBENGINE_FLAGS_ENV: None})
    launcher._relaunch()
    assert started[0][WEBVIEW2_ARGUMENTS_ENV] == "--lang=de"
    assert QTWEBENGINE_FLAGS_ENV not in started[0]
    assert startup_watch.browser_environment_before({WEBVIEW2_ARGUMENTS_ENV: "x"}) == {
        WEBVIEW2_ARGUMENTS_ENV: "x", QTWEBENGINE_FLAGS_ENV: None}


_PAGE = """
  const listeners = {}, boxListeners = {}, notices = [], calls = [];
  const node = () => ({ hidden: true, textContent: '', checked: false, disabled: false });
  const box = { hidden: true, dataset: {},
    addEventListener: (type, fn) => { boxListeners[type] = fn; } };
  const nodes = { 'settings-safe-graphics': box, 'settings-safe-graphics-on': node(),
    'btn-settings-safe-graphics-restart': node(), 'settings-safe-graphics-status': node() };
  nodes['settings-safe-graphics-on'].id = 'settings-safe-graphics-on';
  const appended = [];
  const win = { setInterval: () => 0, clearInterval() {}, setTimeout: fn => fn(), clearTimeout() {},
    addEventListener: (type, fn) => { listeners[type] = fn; }, removeEventListener() {},
    AtlasInteractionState: { notify: (doc, notice) => (notices.push(notice),
      { remove() {}, append: button => appended.push(button) }) } };
  const doc = { getElementById: id => nodes[id] || null, body: null, addEventListener() {},
    createElement: () => ({ dataset: {}, addEventListener(type, fn) { this.click = fn; },
      append() {} }) };
  let state = STATE;
  const answers = {
    graphics_settings: () => ({ ok: true, ...state }),
    set_safe_graphics: on => (state = { ...state, saved: on, next: on }, { ok: true, ...state }),
    take_display_notice: () => ({ ok: true, notice: NOTICE }),
    restart_app: () => ({ ok: true }),
  };
  const call = (name, arg) => { calls.push(name); return Promise.resolve(answers[name]?.(arg) || {}); };
  const instance = shell.create({ document: doc, window: win, call });
  const tick = () => new Promise(resolve => setImmediate(resolve));
"""


def _page(script, state, notice=None):
    return _node(_PAGE.replace("STATE", json.dumps(state)).replace("NOTICE", json.dumps(notice))
                 + script)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_settings_switch_saves_for_the_next_start_and_offers_restart():
    result = _page("""
      instance.start();
      return tick().then(async () => {
        const toggle = nodes['settings-safe-graphics-on'];
        const before = { hidden: box.hidden, checked: toggle.checked,
          restart: nodes['btn-settings-safe-graphics-restart'].hidden,
          palette: instance.commands().map(cmd => cmd.id) };
        toggle.checked = true;
        await boxListeners.change({ target: toggle });
        const after = { checked: toggle.checked,
          restart: nodes['btn-settings-safe-graphics-restart'].hidden,
          status: nodes['settings-safe-graphics-status'].textContent };
        await boxListeners.click({ target: { closest: id => (id.includes('restart') ? {} : null) } });
        return { before, after, calls: calls.filter(name => /graphics|restart/.test(name)) };
      });
    """, {"supported": True, "safe": False, "saved": False, "choice": None, "next": False,
          "forced_by": None, "can_restart": True})
    assert result["before"]["hidden"] is False and result["before"]["checked"] is False
    assert result["before"]["restart"] is True
    assert "set:safe-graphics" in result["before"]["palette"]
    assert result["after"] == {"checked": True, "restart": False,
                               "status": "Turns on the next time CartoVox starts."}
    assert result["calls"] == ["graphics_settings", "set_safe_graphics", "restart_app"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_forced_choice_shows_as_it_is_and_a_mac_shows_nothing():
    forced = _page("""
      instance.start();
      return tick().then(() => ({ checked: nodes['settings-safe-graphics-on'].checked,
        disabled: nodes['settings-safe-graphics-on'].disabled,
        status: nodes['settings-safe-graphics-status'].textContent }));
    """, {"supported": True, "safe": True, "saved": False, "next": True,
          "forced_by": "flag", "can_restart": True})
    assert forced == {"checked": True, "disabled": True,
                      "status": "On because CartoVox was started with --safe-graphics."}
    mac = _page("""
      instance.start();
      return tick().then(() => ({ hidden: box.hidden,
        palette: instance.commands().map(cmd => cmd.id) }));
    """, {"supported": False})
    assert mac["hidden"] is True and "set:safe-graphics" not in mac["palette"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_second_display_stop_offers_to_turn_on_safe_graphics():
    result = _page("""
      instance.start();
      return tick().then(tick).then(async () => {
        const offered = notices.map(notice => notice.recovery);
        await appended[0].click();
        await tick();
        return { offered, label: appended[0].textContent, notices: notices.map(n => n.title),
          restart: appended.length, calls: calls.filter(name => /graphics/.test(name)) };
      });
    """, {"supported": True, "safe": False, "saved": False, "choice": None, "next": False,
          "forced_by": None, "can_restart": True},
        {"reason": "crashed", "repeated": True, "safe_graphics": False})
    assert result["offered"] == [
        "It stopped twice in a few minutes. If it keeps happening, turn on Safe graphics, "
        "which draws without the graphics processor."]
    assert result["label"] == "Turn on Safe graphics"
    assert result["notices"][-1] == "Safe graphics is on from the next time CartoVox starts."
    assert result["restart"] == 2
    assert result["calls"] == ["graphics_settings", "set_safe_graphics"]


def test_xwayland_on_nvidia_starts_safe_until_the_author_turns_it_off(tmp_path, monkeypatch):
    """A hybrid RTX + Radeon tester on KDE Wayland: through XWayland the window
    stayed dark and empty ("Compositor returned null texture") until the GPU
    was taken out of it."""
    api = _api(tmp_path, monkeypatch, platform="linux")
    state = tmp_path / "one" / "state"
    log = logging.getLogger("test.graphics")
    environ = {}
    assert choose_graphics(StartupTrail(tmp_path / "logs"), state, log, argv=[], environ=environ,
                           platform="linux", automatic="xwayland-nvidia") is True
    assert environ[QTWEBENGINE_FLAGS_ENV] == " ".join(startup_watch.LINUX_SAFE_GRAPHICS_ARGUMENTS)
    api._safe_graphics, api._safe_automatic = True, "xwayland-nvidia"
    shown = api.graphics_settings()
    assert shown["safe"] is True and shown["next"] is True and shown["saved"] is False
    assert shown["automatic"] == "xwayland-nvidia"

    # Turned off in Settings: the next launch keeps the GPU, and says why.
    assert api.set_safe_graphics(False)["next"] is False
    assert api.graphics_settings()["automatic"] is None
    environ = {}
    assert choose_graphics(StartupTrail(tmp_path / "logs"), state, log, argv=[], environ=environ,
                           platform="linux", automatic="xwayland-nvidia") is False
    assert environ == {}
    assert startup_watch.safe_graphics_choice([], {}, {"safe": False}) == (
        False, startup_watch.SETTINGS_OFF_REASON)
    # --normal-graphics wins for that launch; an unknown key does nothing.
    assert choose_graphics(StartupTrail(tmp_path / "logs"), tmp_path / "other", log,
                           argv=[NORMAL_GRAPHICS_FLAG], environ={}, platform="linux",
                           automatic="xwayland-nvidia") is False
    assert choose_graphics(StartupTrail(tmp_path / "logs"), tmp_path / "other", log, argv=[],
                           environ={}, platform="linux", automatic="elsewhere") is False


def test_windows_asks_again_after_a_failed_launch_even_when_turned_off(tmp_path):
    from tests.test_desktop_startup_watch import _launch
    startup_watch.save_safe_graphics(tmp_path, False)
    _launch(tmp_path / "logs", "window", "gui")
    asked = []
    assert choose_graphics(StartupTrail(tmp_path / "logs"), tmp_path,
                           logging.getLogger("test.graphics"), argv=[], environ={},
                           platform="win32", ask=lambda *a: asked.append(a) or True) is True
    assert len(asked) == 1


def test_the_linux_launcher_entry_offers_both_graphics_starts():
    """A blank window has no Settings to reach: the menu entry's right-click
    starts CartoVox with or without the graphics card."""
    from pathlib import Path
    entry = (Path(__file__).resolve().parents[1] / "desktop" / "installer" / "linux"
             / "cartovox.desktop").read_text(encoding="utf-8")
    assert "Actions=safe-graphics;normal-graphics;" in entry
    assert f"Exec=cartovox {SAFE_GRAPHICS_FLAG}\n" in entry
    assert f"Exec=cartovox {NORMAL_GRAPHICS_FLAG}\n" in entry
