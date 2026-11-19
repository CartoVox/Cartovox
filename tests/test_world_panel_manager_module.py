"""Executable lifecycle and exclusivity contracts for World workspace panels."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "world-panel-manager.js").as_posix()
    source = textwrap.dedent(f"""
      const panels=require({json.dumps(module)});
      function control(id,details=false){{
        const listeners=new Map(),classes=new Set(['hidden']);
        return {{id,listeners,classes,open:false,textContent:'',title:'',
          classList:{{add:n=>classes.add(n),remove:n=>classes.delete(n),
            contains:n=>classes.has(n),toggle(n,on){{on?classes.add(n):classes.delete(n);}}}},
          matches:selector=>(details&&selector==='details')
            || (['btn-open-sculptor','btn-open-render'].includes(id)
              && selector==='.workbench-toggle'),
          setAttribute(name,value){{this[name]=value;}},
          addEventListener(name,handler){{
            if(!listeners.has(name))listeners.set(name,new Set());
            listeners.get(name).add(handler);}},
          removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
          click(){{for(const handler of listeners.get('click')||[])handler({{target:this}});}},
        }};
      }}
      const nodes=new Map();
      for(const id of [...panels.WORLD_PANEL_ZONES.left,
          ...panels.WORLD_PANEL_ZONES.right,...panels.WORLD_PANEL_ZONES.bottom,
          'btn-toggle-map-library','btn-focus-map','btn-toggle-planet','world-planet',
          'btn-open-sculptor','btn-open-render','btn-climate-lab',
          'btn-director-audit','btn-erosion-lab']){{
        nodes.set(id,control(id,['editor-toolbar','render-studio'].includes(id)));
      }}
      nodes.get(panels.MAP_LIBRARY_ID).classes.add('is-panel-collapsed');
      // The map surface and the shell's hidden fullscreen toggle Focus
      // clicks; the fallback class stands in for fullscreen here.
      const viewport=control('map-viewport');viewport.classes.delete('hidden');
      const fullscreenToggle=control('fullscreen-toggle');
      fullscreenToggle.addEventListener('click',()=>{{
        viewport.classList.toggle('map-surface-fallback',
          !viewport.classList.contains('map-surface-fallback'));}});
      viewport.querySelector=selector=>
        selector==='.map-fullscreen-toggle'?fullscreenToggle:null;
      nodes.set('map-viewport',viewport);
      const body=control('body');
      const document=control('document');document.body=body;
      document.getElementById=id=>nodes.get(id)||null;
      const arrangements=[];
      const windowTarget=control('window');
      windowTarget.matchMedia=()=>({{matches:true}});
      windowTarget.atlasLayout={{
        setCollapsedPanel(id,collapsed){{
          nodes.get(id).classList.toggle('is-panel-collapsed',collapsed);}},
        rememberPanelArrangement(workspace,value){{arrangements.push([workspace,value]);}},
        panelArrangement:()=>({{right:'render-studio'}}),
      }};
      const state={{activeWorldId:'world-a',worldPanelCollapsed:false}};
      const storage=new Map();storage.getItem=storage.get.bind(storage);
      storage.setItem=storage.set.bind(storage);
      const context={{document,window:windowTarget,state,storage,Event:class Event{{
        constructor(type){{this.type=type;}}}},setTimeout:fn=>{{fn();return 1;}},
        clearTimeout(){{}},setWorldPanelCollapsed:value=>{{state.worldPanelCollapsed=value;}}}};
      (async()=>{{{script}}})().catch(error=>{{console.error(error);process.exit(1);}});
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_setup_is_idempotent_and_dispose_removes_every_owned_listener():
    result = _run("""
      const controller=panels.create(context);
      for(let i=0;i<2;i++){
        controller.setupPlanetToggle();controller.setupWorkbenchToggles();
        controller.setupRightEdgeExclusion();controller.setupWorldPanelManager();
      }
      const owned=[document,nodes.get('btn-toggle-planet'),
        nodes.get('btn-open-sculptor'),nodes.get('btn-open-render'),
        nodes.get('btn-toggle-map-library'),nodes.get('btn-focus-map')];
      const before=owned.map(node=>[...node.listeners.values()]
        .reduce((sum,set)=>sum+set.size,0));
      controller.dispose();controller.dispose();
      const after=owned.map(node=>[...node.listeners.values()]
        .reduce((sum,set)=>sum+set.size,0));
      process.stdout.write(JSON.stringify({before,after}));
    """)
    # The document carries the panel claim, fullscreenchange and Esc.
    assert result["before"] == [3, 1, 1, 1, 1, 1]
    assert result["after"] == [0, 0, 0, 0, 0, 0]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_claiming_a_right_panel_closes_every_peer_and_persists_only_restorable_ones():
    result = _run("""
      const controller=panels.create(context);
      nodes.get('editor-toolbar').open=true;
      nodes.get('cell-inspector').classes.delete('hidden');
      controller.showWorldPanel('render-studio');
      const open=panels.WORLD_PANEL_ZONES.right.filter(id=>controller.worldPanelIsOpen(id));
      controller.showWorldPanel('cell-inspector');
      process.stdout.write(JSON.stringify({open,after:
        panels.WORLD_PANEL_ZONES.right.filter(id=>controller.worldPanelIsOpen(id)),
        arrangements}));
    """)
    assert result["open"] == ["render-studio"]
    assert result["after"] == ["cell-inspector"]
    assert result["arrangements"][-1] == ["world", {"right": None}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_viewing_a_finished_map_closes_both_workbenches_and_clears_the_pin():
    result = _run("""
      const controller=panels.create(context);
      controller.setWorkbenchOpen('editor-toolbar',true);
      controller.setPinnedPanel('editor-toolbar');
      controller.setWorkbenchOpen('render-studio',true);
      const states=()=>['editor-toolbar','render-studio'].map(id=>nodes.get(id).open);
      const both=states();
      controller.setWorkbenchOpen('render-studio',false);
      const justPinned=states();
      controller.setWorkbenchOpen('render-studio',true);
      controller.setWorkbenchOpen(null,false);
      process.stdout.write(JSON.stringify({both,justPinned,closed:states(),
        expanded:['btn-open-sculptor','btn-open-render'].map(id=>nodes.get(id)['aria-expanded']),
        pinned:controller.pinnedPanel()}));
    """)
    assert result == {"both": [True, True], "justPinned": [True, False],
                      "closed": [False, False], "expanded": ["false", "false"], "pinned": None}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_focus_map_restores_the_exact_panel_snapshot_without_touching_map_state():
    result = _run("""
      const controller=panels.create(context);
      nodes.get('lore-overlay-panel').classes.delete('hidden');
      nodes.get('render-studio').open=true;
      controller.focusWorldMap();
      const focused={collapsed:state.worldPanelCollapsed,
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        right:controller.worldPanelIsOpen('render-studio'),
        label:nodes.get('btn-focus-map').textContent,
        fullscreen:viewport.classes.has('map-surface-fallback'),
        stored:storage.size};
      controller.focusWorldMap();
      process.stdout.write(JSON.stringify({focused,restored:{
        collapsed:state.worldPanelCollapsed,
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        right:controller.worldPanelIsOpen('render-studio'),
        label:nodes.get('btn-focus-map').textContent,
        fullscreen:viewport.classes.has('map-surface-fallback'),
        stored:storage.size,
        expanded:nodes.get('btn-open-render')['aria-expanded'],
        hasPressed:Object.hasOwn(nodes.get('btn-open-render'),'aria-pressed')}}));
    """)
    # Focus is fullscreen too, and nothing about it is remembered.
    assert result == {
        "focused": {
            "collapsed": True, "left": False, "right": False,
            "label": "Exit fullscreen", "fullscreen": True, "stored": 0,
        },
        "restored": {
            "collapsed": False, "left": True, "right": True,
            "label": "Fullscreen", "fullscreen": False, "stored": 0,
            "expanded": "true", "hasPressed": False,
        },
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_leaving_fullscreen_or_pressing_escape_ends_focus():
    result = _run("""
      nodes.get('lore-overlay-panel').classes.delete('hidden');
      const controller=panels.create(context);controller.setupWorldPanelManager();
      const fire=(target,type,event={})=>{
        for(const handler of target.listeners.get(type)||[])handler(event);};
      controller.focusWorldMap();
      // The browser (or the shell's own Esc) leaves fullscreen.
      viewport.classes.delete('map-surface-fallback');
      fire(windowTarget,'resize');
      const afterExit={focused:body.classes.has('world-map-focused'),
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        label:nodes.get('btn-focus-map').textContent};
      controller.focusWorldMap();
      const handled={focused:true};
      fire(document,'keydown',{key:'Escape',defaultPrevented:true});
      handled.focused=body.classes.has('world-map-focused');
      fire(document,'keydown',{key:'Escape',defaultPrevented:false});
      process.stdout.write(JSON.stringify({afterExit,handled,escaped:{
        focused:body.classes.has('world-map-focused'),
        fullscreen:viewport.classes.has('map-surface-fallback')}}));
    """)
    assert result == {
        "afterExit": {"focused": False, "left": True, "label": "Fullscreen"},
        # A key a popover or dialog already handled is not also an exit.
        "handled": {"focused": True},
        "escaped": {"focused": False, "fullscreen": False},
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_planet_preference_stops_and_reveals_the_renderer_deliberately():
    result = _run("""
      const events=[];windowTarget.dispatchEvent=event=>events.push(event.type);
      storage.set(panels.PLANET_VISIBLE_KEY,'false');
      const controller=panels.create(context);controller.setupPlanetToggle();
      const hidden={putAway:nodes.get('world-planet').classes.has('is-put-away'),
        pressed:nodes.get('btn-toggle-planet')['aria-pressed']};
      nodes.get('btn-toggle-planet').click();
      process.stdout.write(JSON.stringify({hidden,stored:storage.get(
        panels.PLANET_VISIBLE_KEY),shown:
        !nodes.get('world-planet').classes.has('is-put-away'),events}));
    """)
    assert result == {
        "hidden": {"putAway": True, "pressed": "false"},
        "stored": "true", "shown": True, "events": ["resize"],
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-inspection', 'worldPanelDomain', [
        ('setupPlanetToggle', 'setupPlanetToggle', []),
        ('closeCompactWorldPanelsAfterNavigation', 'closeCompactWorldPanelsAfterNavigation', ['sample-nextTabId']),
        ('setupWorkbenchToggles', 'setupWorkbenchToggles', []),
    ])
    assert_app_commands('world-maps', 'worldPanelDomain', [
        ('planetIsVisible', 'planetIsVisible', []),
        ('applyPlanetVisibility', 'applyPlanetVisibility', ['sample-visible']),
        ('worldPanelZone', 'worldPanelZone', ['sample-panelId']),
        ('worldPanelIsOpen', 'worldPanelIsOpen', ['sample-panelId']),
        ('rememberWorldRightPanel', 'rememberWorldRightPanel', ['sample-panelId']),
        ('setMapLibraryOpen', 'setMapLibraryOpen', [True, {'force': True, 'persist': False}]),
        ('closeMapLibrary', 'closeMapLibrary', [{'force': True, 'persist': False}]),
        ('openMapLibrary', 'openMapLibrary', [{'force': True, 'persist': False}]),
        ('hideWorldPanel', 'hideWorldPanel', ['sample-panelId', {'force': True, 'persist': False}]),
        ('showWorldPanel', 'showWorldPanel', ['sample-panelId', {'force': True, 'persist': False}]),
        ('claimWorldPanel', 'claimWorldPanel', ['sample-panelId', {'force': True, 'persist': False}]),
        ('clearRightEdge', 'clearRightEdge', [{'force': True, 'persist': False}]),
        ('setWorkbenchOpen', 'setWorkbenchOpen', ['sample-panelId', True, {'force': True, 'persist': False}]),
        ('setupRightEdgeExclusion', 'setupRightEdgeExclusion', []),
        ('captureWorldWorkspacePanels', 'captureWorldWorkspacePanels', []),
        ('updateMapFocusAction', 'updateMapFocusAction', []),
        ('restoreFocusedWorldWorkspace', 'restoreFocusedWorldWorkspace', []),
        ('discardWorldMapFocus', 'discardWorldMapFocus', []),
        ('focusWorldMap', 'focusWorldMap', []),
        ('restoreWorldPanelArrangement', 'restoreWorldPanelArrangement', []),
        ('setupWorldPanelManager', 'setupWorldPanelManager', []),
    ])


def test_focus_map_hides_the_visible_classes_legend_without_losing_its_state():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    focus_button = index[index.index('id="btn-focus-map"'):][:900]
    assert "map-layer-legend" in focus_button.split(">", 1)[0]
    assert "body.world-map-focused #tab-studio #map-layer-legend" in styles
    assert "the map key" in (
        WEB / "world-panel-manager.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_pinned_panel_stays_open_beside_the_next_and_lets_go_when_closed():
    result = _run("""
      const controller=panels.create(context);
      controller.showWorldPanel('climate-lab-panel');
      const pinned=controller.setPinnedPanel('climate-lab-panel');
      controller.showWorldPanel('weather-year-panel');
      const both=panels.WORLD_PANEL_ZONES.right.filter(id=>controller.worldPanelIsOpen(id));
      // The workspace's own clear keeps the pin; Focus map's does not.
      controller.clearRightEdge({persist:false,keepPinned:true});
      const kept=panels.WORLD_PANEL_ZONES.right.filter(id=>controller.worldPanelIsOpen(id));
      // Opening a workbench beside it keeps it too.
      controller.setWorkbenchOpen('editor-toolbar',true);
      const workbench=panels.WORLD_PANEL_ZONES.right.filter(id=>controller.worldPanelIsOpen(id));
      const marked=nodes.get('climate-lab-panel').classes.has('is-world-pinned');
      const flagged=body.classes.has('world-has-pinned-panel');
      // Closing the pinned panel itself lets go of the pin.
      controller.hideWorldPanel('climate-lab-panel');
      const after={pinned:controller.pinnedPanel(),
        marked:nodes.get('climate-lab-panel').classes.has('is-world-pinned'),
        flagged:body.classes.has('world-has-pinned-panel')};
      // The Map layers drawer is a mode, not a tool, and a closed panel
      // cannot be pinned.
      controller.showWorldPanel(panels.MAP_LIBRARY_ID);
      const library=controller.setPinnedPanel(panels.MAP_LIBRARY_ID);
      const closed=controller.setPinnedPanel('erosion-lab-panel');
      process.stdout.write(JSON.stringify({pinned,both,kept,workbench,marked,
        flagged,after,library,closed}));
    """)
    assert result["pinned"] == "climate-lab-panel"
    assert result["both"] == ["climate-lab-panel", "weather-year-panel"]
    assert result["kept"] == ["climate-lab-panel"]
    assert result["workbench"] == ["editor-toolbar", "climate-lab-panel"]
    assert result["marked"] is True and result["flagged"] is True
    assert result["after"] == {"pinned": None, "marked": False, "flagged": False}
    assert result["library"] is None and result["closed"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_planet_starts_folded_at_every_width_and_remembers_the_author():
    """The map is the product: the planet card starts folded to its header
    on every screen (1.0 calm workspace), not only at laptop widths."""
    result = _run("""
      nodes.set('btn-fold-planet',control('btn-fold-planet'));
      const events=[];windowTarget.dispatchEvent=event=>events.push(event.type);
      windowTarget.matchMedia=()=>({matches:false});
      const first=panels.create(context);first.setupPlanetToggle();
      const start={folded:first.planetIsFolded(),
        expanded:nodes.get('btn-fold-planet')['aria-expanded']};
      nodes.get('btn-fold-planet').click();
      const opened={folded:first.planetIsFolded(),
        stored:storage.get(panels.PLANET_FOLDED_KEY),resized:events.includes('resize')};
      first.dispose();
      // The author's choice holds at the next start.
      nodes.get('world-planet').classes.add('is-folded');
      const second=panels.create(context);second.setupPlanetToggle();
      process.stdout.write(JSON.stringify({start,opened,
        remembered:second.planetIsFolded()}));
    """)
    assert result["start"] == {"folded": True, "expanded": "false"}
    assert result["opened"] == {"folded": False, "stored": "false", "resized": True}
    assert result["remembered"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_planet_and_a_tool_panel_share_the_right_edge_one_at_a_time():
    result = _run("""
      nodes.set('btn-fold-planet',control('btn-fold-planet'));
      windowTarget.dispatchEvent=()=>{};
      storage.set(panels.PLANET_FOLDED_KEY,'false');
      const controller=panels.create(context);controller.setupPlanetToggle();
      const start=controller.planetIsFolded();
      // A tool opening on the right folds the planet, and the author's own
      // fold choice is not overwritten by it.
      controller.showWorldPanel('climate-lab-panel',{persist:false});
      const afterTool={folded:controller.planetIsFolded(),
        stored:storage.get(panels.PLANET_FOLDED_KEY)};
      // Unfolding the planet puts the tool away.
      nodes.get('btn-fold-planet').click();
      const afterPlanet={folded:controller.planetIsFolded(),
        tool:controller.worldPanelIsOpen('climate-lab-panel')};
      // A left-edge panel leaves the planet alone.
      controller.showWorldPanel('lore-overlay-panel',{persist:false});
      process.stdout.write(JSON.stringify({start,afterTool,afterPlanet,
        left:controller.planetIsFolded()}));
    """)
    assert result["start"] is False
    assert result["afterTool"] == {"folded": True, "stored": "false"}
    assert result["afterPlanet"] == {"folded": False, "tool": False}
    assert result["left"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_planet_can_be_closed_and_reopened_when_storage_is_unavailable():
    result = _run("""
      nodes.set('btn-close-planet',control('btn-close-planet'));
      context.storage={getItem(){throw new Error('blocked');},setItem(){throw new Error('blocked');}};
      const controller=panels.create(context);controller.setupPlanetToggle();
      nodes.get('btn-close-planet').click();
      const closed=nodes.get('world-planet').classes.has('is-put-away');
      nodes.get('btn-toggle-planet').click();
      process.stdout.write(JSON.stringify({closed,
        reopened:!nodes.get('world-planet').classes.has('is-put-away'),
        pressed:nodes.get('btn-toggle-planet')['aria-pressed']}));
    """)
    assert result == {"closed": True, "reopened": True, "pressed": "true"}
