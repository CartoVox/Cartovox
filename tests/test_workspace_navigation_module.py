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
      const toggle = control('panel-toggle');
      const modal = control('manual');
      const document = control('document');
      document.querySelectorAll = () => [];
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
      const studio = item('studio'), scenes = item('scenes');
      const settlement = item('tab-settlement'), regional = item('tab-region-project');
      const document = {
        querySelector(selector) {
          if (selector === '.tab-btn[data-tab="settlement"]') return null;
          if (selector === '.tab-btn[data-tab="region-project"]') return null;
          if (selector === '.tab-btn[data-tab="scenes"]') return scenes;
          if (selector === '.tab-btn[data-tab="studio"]') return studio;
          return null;
        },
        getElementById(id) {
          return id === 'tab-settlement' ? settlement
            : id === 'tab-region-project' ? regional : null;
        },
      };
      const controller = navigation.create({document, state:{},
        setTimeout(callback, delay){calls.push(['timer', delay]); callback();},
        closeCompactWorldPanelsAfterNavigation(tab){calls.push(['close', tab]);},
        renderCapabilityTour(){calls.push('tour');},
        loadRegionalProjects(){calls.push('regional');},
        elements:{tabs:[studio, scenes], tabViews:[settlement, regional]}});
      controller.switchTab('settlement');
      controller.switchTab('region-project');
      return calls;
    """)
    # Advanced settings is a section of Describe now, not a child workspace;
    # the two that remain keep their parent's tab lit.
    assert "regional" in result
    assert ["add", "scenes", "active"] in result
    assert ["add", "studio", "active"] in result
    assert ["close", "settlement"] in result
    assert ["close", "region-project"] in result


def test_returning_to_create_restores_the_draft_after_the_workspace_is_shown():
    result = _run("""
      const calls=[];
      const tab=id=>({dataset:{tab:id},classList:{add(){},remove(){}},
        addEventListener(type,handler){if(type==='click')this.click=handler;}});
      const create=tab('explorer'),world=tab('studio');
      const document={addEventListener(){},querySelectorAll:()=>[],getElementById:()=>null,
        querySelector:selector=>selector.includes('"explorer"')?create:world};
      const controller=navigation.create({document,state:{},elements:{tabs:[create,world],tabViews:[]},
        storage:{getItem:()=>null},onTabShown:id=>calls.push(['shown',id]),
        restoreSettingsDraft:()=>calls.push(['restore'])});
      controller.init();controller.switchTab('studio');controller.switchTab('explorer');
      return calls;
    """)
    assert result == [['shown', 'studio'], ['shown', 'explorer'], ['restore']]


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


def test_advanced_settings_live_in_describe_not_a_workspace_of_their_own():
    """The settings used to be a workspace of their own, where the author could
    not see what they did; the map review shared it and had to take turns.
    Now the sheet is Describe's Advanced section and the review is the
    Import/Draw path's Confirm coastline step, so neither needs a switch."""
    index = (WEB / "index.html").read_text(encoding="utf-8")
    navigation_source = (WEB / "workspace-navigation.js").read_text(encoding="utf-8")
    assert 'id="tab-settings"' not in index
    assert 'id="settings-view-switch"' not in index
    describe = index[index.index('id="create-stage-describe"'):
                     index.index('data-create-stage="candidates"')]
    for control in ('id="brief-section-advanced"', 'id="settings-body"',
                    'id="settings-search"', 'id="settings-group-nav"',
                    'id="btn-settings-undo"', 'id="btn-settings-save-recipe"',
                    'id="advanced-consequence"'):
        assert control in describe, control
    # The map review is in the Import/Draw path's own holder.
    doors = index[index.index('id="create-doors-source"'):]
    assert doors.index('id="import-workshop"') < doors.index('</div>\n            <header')
    assert "setSettingsView" not in navigation_source
    assert "tabId === 'settings'" not in navigation_source
    from app_composition_probe import run_app_section
    result=run_app_section('create-settings', """
      const calls=[];state.settingsSchema=['loaded'];
      actions.switchTab=async tab=>{
        calls.push(['tab',tab]);
        await Promise.resolve();
        services.createRoute={surfaceMode:'asking'};
        services.createRoutingDomain={resumeDraft:()=>false,skipCreateRoute:()=>calls.push(['manual'])};
        window.AtlasCreateWorkspaceController={openAdvanced:options=>calls.push(['advanced',options])};
      };
      services.advancedSettingsDomain={revealSetting:(name,options)=>calls.push(['setting',name,options])};
      const opened=await section.openAdvancedSettings({setting:'sea_level_offset'});
      return {opened,calls};
    """)
    assert result == {'opened':True,'calls':[['tab','explorer'],['manual'],['advanced',{'focus':False}],
                                            ['setting','sea_level_offset',{'clearSearch':True}]]}


def test_workspace_navigation_composition_prepares_assets_and_forwards_commands():
    from app_composition_probe import run_app_section
    result=run_app_section('shell', """
      const calls=[];let config;
      Object.defineProperty(globalThis, 'localStorage', {value: {getItem: () => null}});
      services.workspaceAssets={prepareTab:tab=>{calls.push(['prepare',tab]);return Promise.resolve();}};
      window.AtlasWorkspaceNavigation={create:context=>{config=context;return {
        init:()=>calls.push(['init']),switchTab:(tab,options)=>calls.push(['tab',tab,options]),
        openManual:open=>calls.push(['manual',open]),
        setWorldPanelCollapsed:(closed,options)=>calls.push(['panel',closed,options])
      };}};
      services.workspaceNavigationDomain=section.composeWorkspaceNavigationDomain();
      await config.prepareTab('studio');section.setupWorkspaceNavigation();
      section.switchTab('gallery',{restoreTab:false});section.setManualOpen(true);
      section.setWorldPanelCollapsed(false,{persist:false});
      return calls;
    """)
    assert result == [['prepare','studio'],['init'],['tab','gallery',{'restoreTab':False}],
                      ['manual',True],['panel',False,{'persist':False}]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_programmatic_primary_navigation_returns_its_asset_handoff():
    result = _run("""
      const calls=[],handlers={};let release;
      const tab={dataset:{tab:'manuscript'},classList:{add(){},remove(){}},
        addEventListener:(name,fn)=>handlers[name]=fn,removeEventListener(){},
        click(){calls.push('click');handlers.click();}};
      const controller=navigation.create({state:{},elements:{tabs:[tab],tabViews:[]},
        document:{querySelector:()=>tab,querySelectorAll:()=>[],getElementById:()=>null},
        storage:{getItem:()=>null},requestAnimationFrame:()=>{},setTimeout:()=>{},
        prepareTab:()=>new Promise(resolve=>release=resolve),
        loadManuscript:()=>calls.push('load'),onTabShown:()=>calls.push('shown')});
      controller.init();
      return (async()=>{
        const pending=controller.switchTab('manuscript');
        const awaitable=Boolean(pending?.then),before=calls.slice();
        release();await pending;controller.dispose();return {awaitable,before,after:calls};
      })();
    """)
    assert result == {'awaitable': True, 'before': ['click'],
                      'after': ['click', 'shown', 'load']}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_searching_the_manual_folds_away_sections_that_do_not_mention_every_word():
    result = _run("""
      const classList = () => { const set = new Set(); return {
        toggle(name, on) { if (on) set.add(name); else set.delete(name); },
        contains(name) { return set.has(name); }, add(n) { set.add(n); }, remove(n) { set.delete(n); } }; };
      const block = text => ({ textContent: text, classList: classList() });
      const rivers = block('Rivers carve valleys; lakes settle.');
      const coasts = block('Coasts and Rivers of the Élan');
      const support = block('Support is on Discord.');
      const grid = { children: [rivers, coasts], classList: classList() };
      const input = { value: '' }, count = { textContent: '' };
      const modal = { classList: classList(), setAttribute() {},
        querySelector: sel => ({ '#manual-search': input, '#manual-search-count': count })[sel] || null,
        querySelectorAll: sel => (sel.includes('.manual-grid') ? [grid] : [rivers, coasts, support]) };
      const controller = navigation.create({ document: {}, state: {}, elements: { manualModal: modal } });
      const hidden = () => [rivers, coasts, support, grid].map(b => b.classList.contains('is-find-miss'));
      const one = controller.findInManual('rivers elan');
      const oneSaid = count.textContent, oneHidden = hidden();
      const none = controller.findInManual('volcano');
      const noneSaid = count.textContent, noneHidden = hidden();
      const all = controller.findInManual('');
      return { one, oneSaid, oneHidden, none, noneSaid, noneHidden, all, cleared: count.textContent,
        allHidden: hidden(), input: input.value };
    """)
    assert result["one"] == 1 and result["oneSaid"] == "1 section found"
    assert result["oneHidden"] == [True, False, True, False]
    assert result["none"] == 0 and result["noneSaid"] == "Nothing in the manual mentions that."
    assert result["noneHidden"] == [True, True, True, True]
    assert result["all"] == 3 and result["cleared"] == "" and result["allHidden"] == [False] * 4
    assert result["input"] == ""
