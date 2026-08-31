"""Behavior contracts for workspace, panel, and Help navigation."""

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
    module = (WEB / "workspace-navigation.js").as_posix()
    source = textwrap.dedent(f"""
        const navigation = require({json.dumps(module)});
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
def test_navigation_lifecycle_registers_tabs_panel_and_help_once():
    result = _run("""
      const changes = [];
      const control = (id, tab = null) => ({id, dataset:{tab}, title:'',
        classList:{add(){}, remove(){}, toggle(){}, contains(){return true;}},
        setAttribute(){}, querySelector(){return null;},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        }});
      const tabs = [control('world', 'studio'), control('write', 'dossier')];
      const returns = [control('return')], toggle = control('panel-toggle');
      const modal = control('manual');
      const document = control('document');
      document.querySelectorAll = selector =>
        selector === '[data-return-create]' ? returns : [];
      document.getElementById = () => null;
      const controller = navigation.create({document, state:{},
        storage:{getItem(){return null;}, setItem(){}},
        requestAnimationFrame(callback){callback();},
        elements:{tabs, tabViews:[], btnToggleWorldPanel:toggle,
          studioLayout:control('layout'), manualModal:modal}});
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
        ["add", "panel-toggle", "click"],
        ["add", "world", "click"],
        ["add", "write", "click"],
        ["add", "return", "click"],
        ["add", "document", "click"],
        ["add", "manual", "click"],
        ["add", "document", "keydown"],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2], True]
        for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_panel_state_persists_and_resynchronizes_map_surfaces():
    result = _run("""
      const calls = [], labels = {textContent:''};
      const toggle = {title:'', attrs:{},
        setAttribute(name, value){this.attrs[name] = value;},
        querySelector(){return labels;}};
      const controller = navigation.create({state:{},
        storage:{setItem(key, value){calls.push(['store', key, value]);}},
        requestAnimationFrame(callback){calls.push('frame'); callback();},
        onPlanetResize(){calls.push('globe');},
        syncLoreOverlay(){calls.push('lore');},
        elements:{studioLayout:{classList:{toggle(name, value) {
          calls.push(['class', name, value]);}}}, btnToggleWorldPanel:toggle}});
      controller.setWorldPanelCollapsed(true);
      return {calls, title:toggle.title, attrs:toggle.attrs,
        label:labels.textContent};
    """)
    assert result == {
        "calls": [
            ["class", "world-panel-collapsed", True],
            ["store", "atlasStudio.worldPanelCollapsed", "true"],
            "frame", "globe", "lore",
        ],
        "title": "Show panel: world details and globe",
        "attrs": {
            "aria-expanded": "false",
            "aria-label": "Show panel: world details and globe",
        },
        "label": "Show panel",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_primary_and_child_workspace_navigation_preserves_handoffs():
    result = _run("""
      const calls = [];
      const item = id => ({id, classList:{add(name){calls.push(['add', id, name]);},
        remove(name){calls.push(['remove', id, name]);}}});
      const studio = item('studio'), settingsParent = item('explorer');
      const settings = item('tab-settings'), regional = item('tab-region-project');
      const document = {
        querySelector(selector) {
          if (selector === '.tab-btn[data-tab="settings"]') return null;
          if (selector === '.tab-btn[data-tab="region-project"]') return null;
          if (selector === '.tab-btn[data-tab="explorer"]') return settingsParent;
          if (selector === '.tab-btn[data-tab="studio"]') return studio;
          return null;
        },
        getElementById(id) {
          return id === 'tab-settings' ? settings
            : id === 'tab-region-project' ? regional : null;
        },
      };
      const controller = navigation.create({document, state:{},
        setTimeout(callback, delay){calls.push(['timer', delay]); callback();},
        closeCompactWorldPanelsAfterNavigation(tab){calls.push(['close', tab]);},
        renderCapabilityTour(){calls.push('tour');},
        loadSettingsSchema(options){calls.push(['settings', options]);},
        loadRegionalProjects(){calls.push('regional');},
        elements:{tabs:[studio, settingsParent], tabViews:[settings, regional]}});
      controller.switchTab('settings', {settings:{focus:'climate'}});
      controller.switchTab('region-project');
      return calls;
    """)
    assert ["settings", {"focus": "climate"}] in result
    assert "regional" in result
    assert ["add", "explorer", "active"] in result
    assert ["add", "studio", "active"] in result
    assert ["close", "settings"] in result
    assert ["close", "region-project"] in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_closing_first_run_help_records_version_and_restores_focus():
    result = _run("""
      const calls = [];
      class HTMLElementStub {}
      const prior = new HTMLElementStub();
      prior.focus = () => calls.push('focus-return');
      const close = {focus(){calls.push('focus-close');}};
      const modal = {classList:{add(name){calls.push(['add', name]);},
        remove(name){calls.push(['remove', name]);}},
        setAttribute(name, value){calls.push(['attr', name, value]);},
        querySelector(){return close;}};
      const state = {desktopWelcomePending:true,
        desktopInfo:{version:'0.8.0'}};
      const controller = navigation.create({document:{activeElement:prior},
        state, HTMLElement:HTMLElementStub,
        storage:{setItem(key, value){calls.push(['store', key, value]);}},
        elements:{manualModal:modal}});
      controller.openManual(true); controller.openManual(false);
      return {calls, pending:state.desktopWelcomePending};
    """)
    assert result["pending"] is False
    assert ["store", "atlasStudio.desktopWelcomeVersion", "0.8.0"] \
        in result["calls"]
    assert "focus-close" in result["calls"]
    assert "focus-return" in result["calls"]


def test_workspace_navigation_loads_before_app_and_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "workspace-navigation.js").read_text(encoding="utf-8")
    assert index.index('src="workspace-navigation.js"') < index.index(
        'src="app.js"')
    assert "const workspaceNavigationDomain = window.AtlasWorkspaceNavigation.create({" in app
    assert "setupWorkspaceNavigation();" in app
    for name, owner in (
        ("setWorldPanelCollapsed", "setWorldPanelCollapsed"),
        ("switchTab", "switchTab"),
        ("setManualOpen", "openManual"),
    ):
        assert f"function {name}" in app
        assert f"workspaceNavigationDomain.{owner}" in app
    assert source.count("target.addEventListener(") == 1
    assert "listener.target.removeEventListener?.(" in source
