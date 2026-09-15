"""Behavior contracts for the installed-desktop frontend domain."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "desktop-integration.js").as_posix()
    source = textwrap.dedent(f"""
        const desktop = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_browser_mode_returns_an_explanation_instead_of_throwing():
    result = _run("""
      const controller = desktop.create({window:{}});
      return controller.call('open_folder', 'worlds');
    """)
    assert result == {
        "ok": False,
        "error": "This action is available in the installed desktop app.",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_desktop_lifecycle_owns_each_support_and_update_listener_once():
    result = _run("""
      const changes = [];
      const control = id => ({id, dataset:{desktopOpen:'worlds'},
        classList:{add(){}, toggle(){}},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handler = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handler === handler]);
        }});
      const folders = [control('folder')], actions = [control('action')];
      const releases = [control('release')], dismisses = [control('dismiss')];
      const document = {querySelectorAll(selector) {
        if (selector === '[data-desktop-open]') return folders;
        if (selector === '[data-update-action]') return actions;
        if (selector === '[data-update-release]') return releases;
        if (selector === '[data-update-dismiss]') return dismisses;
        return [];
      }};
      const window = control('window');
      const controller = desktop.create({document, window, state:{},
        elements:{btnDesktopDiagnostics:control('diagnostics'),
          btnDesktopFeedback:control('feedback'),
          btnDesktopCheckUpdate:control('check')}});
      const first = controller.init(), second = controller.init();
      const added = changes.slice();
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        initialized:controller.isInitialized(), added,
        removed:changes.slice(added.length)};
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert [row[:3] for row in result["added"]] == [
        ["add", "window", "pywebviewready"],
        ["add", "folder", "click"],
        ["add", "diagnostics", "click"],
        ["add", "feedback", "click"],
        ["add", "check", "click"],
        ["add", "action", "click"],
        ["add", "release", "click"],
        ["add", "dismiss", "click"],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2], True]
        for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_update_check_preserves_verified_installer_presentation():
    result = _run("""
      const calls = [];
      const control = () => ({textContent:'', disabled:false,
        classList:{hidden:null, toggle(name, value){this.hidden = value;},
          add(){}, remove(){}}});
      const action = control(), release = control();
      const document = {querySelectorAll(selector) {
        if (selector === '[data-update-action]') return [action];
        if (selector === '[data-update-release]') return [release];
        if (selector === '[data-update-action], [data-update-release]') {
          return [action, release];
        }
        return [];
      }};
      const elements = {desktopUpdateSummary:control(),
        desktopUpdateNotice:control(), desktopUpdateNoticeTitle:control(),
        desktopUpdateNoticeText:control(), btnDesktopCheckUpdate:control()};
      const state = {};
      const window = {pywebview:{api:{async check_for_updates(force) {
        calls.push(['check', force]);
        return {ok:true, supported:true, update_available:true,
          current_version:'0.7.0', latest_version:'0.8.0',
          download_ready:true};
      }}}};
      const controller = desktop.create({document, window, elements, state,
        storage:{getItem(){return null;}}});
      return controller.checkUpdate(true, false).then(() => ({calls,
        summary:elements.desktopUpdateSummary.textContent,
        title:elements.desktopUpdateNoticeTitle.textContent,
        notice:elements.desktopUpdateNoticeText.textContent,
        action:{text:action.textContent, hidden:action.classList.hidden,
          disabled:action.disabled}, releaseHidden:release.classList.hidden,
        busy:state.desktopUpdateBusy}));
    """)
    assert result["calls"] == [["check", True]]
    assert "SHA-256 verified" in result["summary"]
    assert result["title"] == "CartoVox 0.8.0 is available"
    assert "without exposing your worlds" in result["notice"]
    assert result["action"] == {
        "text": "Download & verify", "hidden": False, "disabled": False,
    }
    assert result["releaseHidden"] is False
    assert result["busy"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_first_run_help_respects_the_automatic_update_preference():
    result = _run("""
      const calls = [], events = [];
      class EventStub { constructor(type, init) {
        this.type = type; this.detail = init.detail;
      }}
      const window = {pywebview:{api:{
        async get_app_info(){calls.push('info'); return {ok:true,
          name:'CartoVox', version:'0.8.0', packaged:true};},
        async check_for_updates(){calls.push('check'); return {ok:true};},
      }}, dispatchEvent(event){events.push([event.type, event.detail.version]);}};
      const offered = [], written = [], state = {};
      const controller = desktop.create({window, state, CustomEvent:EventStub,
        elements:{},
        storage:{getItem(){return null;}, setItem(key,value){written.push(value);}},
        offerTour(version){offered.push(version);},
        appSettings(){return {get(){return {updates:{automaticChecks:false}};}};},
      });
      return controller.initialize().then(() => ({calls, events, offered,
        written, version:state.desktopInfo.version}));
    """)
    assert result == {
        "calls": ["info"],
        "events": [["atlas:desktop-info", "0.8.0"]],
        # The welcome is the illustrated tour now, not the 1,587-word manual.
        "offered": ["0.8.0"],
        "written": ["0.8.0"],
        "version": "0.8.0",
    }


def test_desktop_module_loads_before_app_and_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "desktop-integration.js").read_text(encoding="utf-8")
    assert index.index('src="desktop-integration.js"') < index.index(
        'src="app.js"')
    assert "const desktopIntegrationDomain = window.AtlasDesktopIntegration.create({" in app
    for name, owner in (
        ("setupDesktopIntegration", "init"),
        ("desktopBridge", "bridge"),
        ("renderDesktopInfo", "render"),
        ("checkDesktopUpdate", "checkUpdate"),
        ("runDesktopUpdateAction", "runUpdateAction"),
    ):
        assert f"function {name}" in app
        assert f"desktopIntegrationDomain.{owner}" in app
    assert source.count("target.addEventListener(") == 1
    assert "listener.target.removeEventListener?.(" in source
