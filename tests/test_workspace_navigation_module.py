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
            ["store", "cartovox.worldPanelCollapsed", "true"],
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
    assert ["store", "cartovox.desktopWelcomeVersion", "0.8.0"] \
        in result["calls"]
    assert "focus-close" in result["calls"]
    assert "focus-return" in result["calls"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_advanced_settings_shows_one_panel_and_arrives_on_the_sheet():
    """The map review and the settings sheet take turns, never share a column.

    Stacked, the review's own height left the sheet with none: an author who
    imported a map could not reach Advanced settings at all, because the
    button opened a workspace whose settings were zero pixels tall.
    """
    result = _run("""
      const attrs = {}, classes = {};
      const button = (id, view) => ({id, dataset:{settingsView:view}, attrs:{},
        classList:{toggle(name, on){classes[id] = on;}},
        setAttribute(name, value){this.attrs[name] = value;}});
      const review = button('btn-settings-view-import', 'import');
      const sheet = button('btn-settings-view-settings', 'settings');
      const tab = {id:'tab-settings',
        setAttribute(name, value){attrs[name] = value;},
        classList:{add(){}, remove(){}}};
      const bar = {hidden:null};
      bar.classList = {toggle(name, on){bar.hidden = on;}};
      const document = {
        querySelector(){return null;},
        querySelectorAll(selector){
          return selector === '#settings-view-switch [data-settings-view]'
            ? [review, sheet] : [];
        },
        getElementById(id){
          return id === 'tab-settings' ? tab
            : id === 'settings-view-switch' ? bar : null;
        },
      };
      const seen = [];
      const controller = navigation.create({document, state:{},
        setTimeout(callback){callback();},
        loadSettingsSchema(){seen.push('schema');},
        elements:{tabs:[], tabViews:[]}});
      const steps = [];
      const snapshot = note => steps.push({note, view:attrs['data-settings-view'],
        switchHidden:bar.hidden, review:classes[review.id],
        sheet:classes[sheet.id], selected:[review.attrs['aria-selected'],
          sheet.attrs['aria-selected']]});
      controller.setSettingsViewsAvailable(true);
      controller.setSettingsView('import');
      snapshot('map arrives');
      controller.switchTab('settings');
      snapshot('advanced settings opened');
      controller.setSettingsViewsAvailable(false);
      snapshot('map removed');
      return {steps, settingsView:controller.settingsView(), seen};
    """)
    arrival, opened, removed = result["steps"]
    # A map arriving puts its review in front, with the switch to leave it.
    assert arrival == {"note": "map arrives", "view": "import",
                       "switchHidden": False, "review": True, "sheet": False,
                       "selected": ["true", "false"]}
    # The button named "Advanced settings" opens the settings.
    assert opened["view"] == "settings"
    assert opened["selected"] == ["false", "true"]
    assert opened["switchHidden"] is False
    assert result["seen"] == ["schema"]
    # With no map to review there is nothing to switch between.
    assert removed["view"] == "settings"
    assert removed["switchHidden"] is True
    assert result["settingsView"] == "settings"


def test_advanced_settings_panels_never_share_the_workspace_column():
    """The stacking that hid the settings sheet must stay undone."""
    index = (WEB / "index.html").read_text(encoding="utf-8")
    styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    workshop = (WEB / "import-workshop.js").read_text(encoding="utf-8")
    assert 'id="settings-view-switch"' in index
    assert 'data-settings-view="import"' in index
    assert 'data-settings-view="settings"' in index
    assert 'class="settings-layout" id="settings-layout"' in index
    for rule in (
        '#tab-settings[data-settings-view="settings"] > .import-workshop'
        ' { display: none; }',
        '#tab-settings[data-settings-view="import"] > .settings-layout'
        ' { display: none; }',
    ):
        assert rule in styles
    # The review scrolls inside the column rather than overflowing past it.
    assert "flex: 1 1 auto; min-height: 0; overflow-y: auto;" in styles
    # And each of its two columns ends inside the panel. A column sized from
    # the viewport while the panel scrolled behind it finished below the
    # window, so the last question could only be reached by scrolling the
    # panel as well -- which took the previews it explains off the screen.
    bounded = styles[styles.index(
        "#tab-settings > .import-workshop { display: flex;"):]
    bounded = bounded[:bounded.index("@media (max-width: 600px) {")]
    assert "flex: 1 1 auto; min-height: 18rem; align-items: stretch;" in bounded
    assert "100dvh" not in bounded
    # The stacked fallback gives the height back to the panel, and says so at
    # the same depth: a bare `.import-controls` could not outrank the scoped
    # rule that made the column a scroller.
    stacked = bounded[bounded.index("@media (max-width: 1000px) {"):]
    assert "#tab-settings > .import-workshop { display: block; }" in stacked
    assert stacked.count("#tab-settings > .import-workshop .import-visuals") == 1
    # A map arriving shows its review; losing the map gives the sheet the
    # whole workspace back.
    assert "context.showMapReview?.();" in workshop
    assert workshop.count("context.hideMapReview?.();") == 2
    assert "showMapReview: () => {" in app
    assert "hideMapReview: () => setSettingsViewsAvailable(false)," in app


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
