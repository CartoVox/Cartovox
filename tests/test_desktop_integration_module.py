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
def test_desktop_lifecycle_owns_each_support_listener_once():
    result = _run("""
      const changes = [];
      const control = id => ({id, dataset:{desktopOpen:'worlds'},
        classList:{add(){}, toggle(){}},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); (this.handlers ||= {})[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers[type] === handler]);
        }});
      const folders = [control('folder')];
      const document = {querySelectorAll(selector) {
        if (selector === '[data-desktop-open]') return folders;
        return [];
      }};
      const window = control('window');
      const controller = desktop.create({document, window, state:{},
        elements:{btnDesktopDiagnostics:control('diagnostics'),
          btnDesktopFeedback:control('feedback'),
          btnDesktopUpdatesDiscord:control('discord')}});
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
        ["add", "discord", "click"],
        ["add", "window", "atlas:settings-mounted"],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2], True]
        for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_updates_row_opens_discord_rather_than_polling_a_release_feed():
    """The retired GitHub portal left one job behind: telling the author where
    a newer build comes from. That is the Discord invite, and nothing else."""
    result = _run("""
      const calls = [];
      const control = () => ({textContent:'', disabled:false, handler:null,
        classList:{error:null, toggle(name, value){this.error = value;},
          add(){}, remove(){}},
        addEventListener(type, handler){this.handler = handler;}});
      const discord = control();
      const elements = {desktopUpdateSummary:control(),
        btnDesktopUpdatesDiscord:discord};
      const window = {pywebview:{api:{async open_feedback_page() {
        calls.push('feedback');
        return {ok:true, url:'https://discord.gg/Y5aRPkk8g2'};
      }}}};
      const controller = desktop.create({
        document:{querySelectorAll(){return [];}}, window, elements,
        state:{}, storage:{getItem(){return null;}}});
      controller.init();
      return Promise.resolve(discord.handler()).then(() => ({calls,
        summary:elements.desktopUpdateSummary.textContent,
        isError:elements.desktopUpdateSummary.classList.error}));
    """)
    assert result["calls"] == ["feedback"]
    assert "Discord opened" in result["summary"]
    assert result["isError"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_startup_reads_app_info_and_makes_no_further_bridge_call():
    result = _run("""
      const calls = [], events = [];
      class EventStub { constructor(type, init) {
        this.type = type; this.detail = init.detail;
      }}
      const window = {pywebview:{api:{
        async get_app_info(){calls.push('info'); return {ok:true,
          name:'CartoVox', version:'0.8.0', packaged:true};},
      }}, dispatchEvent(event){events.push([event.type, event.detail.version]);}};
      const offered = [], written = [], state = {};
      const controller = desktop.create({window, state, CustomEvent:EventStub,
        elements:{},
        storage:{getItem(){return null;}, setItem(key,value){written.push(value);}},
        offerTour(version){offered.push(version);},
      });
      return controller.initialize().then(() => ({calls, events, offered,
        written, version:state.desktopInfo.version}));
    """)
    assert result == {
        # Launching CartoVox asks the native shell who it is and stops there:
        # there is no update check to gate behind a preference any more.
        "calls": ["info"],
        "events": [["atlas:desktop-info", "0.8.0"]],
        # The welcome is the illustrated tour now, not the 1,587-word manual.
        "offered": ["0.8.0"],
        "written": ["0.8.0"],
        "version": "0.8.0",
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('shell', 'desktopIntegrationDomain', [
        ('setupDesktopIntegration', 'init', []),
        ('desktopBridge', 'bridge', []),
        ('renderDesktopInfo', 'render', ['sample-info']),
        ('setDesktopUpdateSummary', 'setUpdateSummary', ['sample-message', 'sample-isError']),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_late_settings_controls_rebind_once_and_replay_native_snapshot():
    result = _run("""
      const listeners={}, nodes={}, calls=[], registrations=[];
      const make = id => ({id,dataset:{desktopOpen:'worlds'},textContent:'',
        classList:{remove(){},toggle(){}},
        addEventListener(type,handler){registrations.push(id);this.handler=handler;},
        removeEventListener(){}});
      nodes['app-settings-host']=make('host');
      let folders=[];
      const win={addEventListener(type,handler){listeners[type]=handler;},removeEventListener(){},
        pywebview:{api:{async open_folder(kind){calls.push(kind);return {ok:true};}}}};
      const doc={getElementById:id=>nodes[id],querySelectorAll:()=>folders};
      const controller=desktop.create({window:win,document:doc,state:{}});
      controller.init();
      controller.render({version:'1.2.3',packaged:true,world_count:7,worlds_path:'/native/worlds'});
      const snapshot=nodes['app-settings-host'].settingsDesktopInfo;
      for(const id of ['desktop-support','desktop-build-summary','desktop-world-count',
        'desktop-worlds-path','desktop-support-status'])nodes[id]=make(id);
      folders=[make('worlds')];
      listeners['atlas:settings-mounted']();listeners['atlas:settings-mounted']();
      return folders[0].handler().then(()=>({snapshot,calls,registrations,
        summary:nodes['desktop-build-summary'].textContent,
        count:nodes['desktop-world-count'].textContent,
        path:nodes['desktop-worlds-path'].textContent,
        status:nodes['desktop-support-status'].textContent}));
    """)
    assert result['snapshot']['version'] == '1.2.3'
    assert result['registrations'] == ['worlds']
    assert result['calls'] == ['worlds']
    assert 'installed build' in result['summary']
    assert result['count'] == '7 worlds'
    assert result['path'] == '/native/worlds'
    assert result['status'] == 'Folder opened.'
