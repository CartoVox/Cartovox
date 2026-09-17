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
    assert result["before"] == [1, 1, 1, 1, 1, 1]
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
        stored:storage.get(panels.MAP_FOCUS_KEY)};
      controller.focusWorldMap();
      process.stdout.write(JSON.stringify({focused,restored:{
        collapsed:state.worldPanelCollapsed,
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        right:controller.worldPanelIsOpen('render-studio'),
        label:nodes.get('btn-focus-map').textContent,
        stored:storage.get(panels.MAP_FOCUS_KEY),
        expanded:nodes.get('btn-open-render')['aria-expanded'],
        hasPressed:Object.hasOwn(nodes.get('btn-open-render'),'aria-pressed')}}));
    """)
    assert result == {
        "focused": {
            "collapsed": True, "left": False, "right": False,
            "label": "Restore workspace", "stored": "true",
        },
        "restored": {
            "collapsed": False, "left": True, "right": True,
            "label": "Focus map", "stored": "false",
            "expanded": "true", "hasPressed": False,
        },
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_focus_returns_over_the_remembered_workspace_and_remains_reversible():
    result = _run("""
      storage.set(panels.MAP_FOCUS_KEY,'true');
      nodes.get('lore-overlay-panel').classes.delete('hidden');
      const controller=panels.create(context);
      controller.restoreWorldPanelArrangement();
      const focused={
        collapsed:state.worldPanelCollapsed,
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        right:controller.worldPanelIsOpen('render-studio'),
        label:nodes.get('btn-focus-map').textContent,
        stored:storage.get(panels.MAP_FOCUS_KEY)};
      controller.focusWorldMap();
      process.stdout.write(JSON.stringify({focused,restored:{
        collapsed:state.worldPanelCollapsed,
        left:controller.worldPanelIsOpen('lore-overlay-panel'),
        right:controller.worldPanelIsOpen('render-studio'),
        label:nodes.get('btn-focus-map').textContent,
        stored:storage.get(panels.MAP_FOCUS_KEY)}}));
    """)
    assert result == {
        "focused": {
            "collapsed": True, "left": False, "right": False,
            "label": "Restore workspace", "stored": "true",
        },
        "restored": {
            "collapsed": False, "left": True, "right": True,
            "label": "Focus map", "stored": "false",
        },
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


def test_module_loads_before_app_and_keeps_private_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "world-panel-manager.js").read_text(encoding="utf-8")
    assert index.index('src="world-panel-manager.js"') < index.index(
        'src="app.js"')
    assert "const worldPanelDomain = window.AtlasWorldPanelManager.create({" in app
    for name in (
        "planetIsVisible", "applyPlanetVisibility", "setupPlanetToggle",
        "worldPanelZone", "worldPanelIsOpen", "rememberWorldRightPanel",
        "setMapLibraryOpen", "closeMapLibrary", "openMapLibrary",
        "hideWorldPanel", "showWorldPanel", "claimWorldPanel",
        "clearRightEdge", "setWorkbenchOpen", "setupRightEdgeExclusion",
        "captureWorldWorkspacePanels", "updateMapFocusAction",
        "restoreFocusedWorldWorkspace", "discardWorldMapFocus",
        "focusWorldMap", "restoreWorldPanelArrangement",
        "setupWorldPanelManager", "closeCompactWorldPanelsAfterNavigation",
        "setupWorkbenchToggles",
    ):
        assert f"function {name}" in app
        assert "worldPanelDomain." in app[app.index(f"function {name}"):][:180]
    assert "removeEventListener?.(" in source


def test_focus_map_hides_the_visible_classes_legend_without_losing_its_state():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    focus_button = index[index.index('id="btn-focus-map"'):][:900]
    assert "map-layer-legend" in focus_button.split(">", 1)[0]
    assert "body.world-map-focused #tab-studio #map-layer-legend" in styles
    assert "visible-classes key" in (
        WEB / "world-panel-manager.js").read_text(encoding="utf-8")
