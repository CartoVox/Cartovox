"""Executable lifecycle and geometry contracts for transient map measurement."""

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
    module = (WEB / "map-measurement.js").as_posix()
    source = textwrap.dedent(f"""
        const mapMeasurement = require({json.dumps(module)});
        function control(id) {{
          const listeners=new Map(),classes=new Set(),attrs=new Map();
          return {{id,listeners,classes,attrs,style:{{}},dataset:{{}},
            textContent:'',innerHTML:'',disabled:false,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}}}},
            addEventListener(name,handler){{
              if(!listeners.has(name)) listeners.set(name,new Set());
              listeners.get(name).add(handler);
            }},
            removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
            setAttribute(name,value){{attrs.set(name,String(value));}},
            getAttribute(name){{return attrs.get(name)||null;}},click(){{this.clicked=true;}},
          }};
        }}
        const ids=['btnMapMeasure','btnMeasureUndo','btnMeasureClear',
          'measureMapOverlay','activeMapImg','mapMeasurePanel','mapMeasureTotal',
          'mapMeasureDetail','mapMouseCoords','cellInspector'];
        const elements=Object.fromEntries(ids.map(id=>[id,control(id)]));
        const viewport=control('map-viewport');
        const editorButton=control('editor-view');
        const document=control('document');
        document.getElementById=id=>id==='map-viewport'?viewport:null;
        document.querySelector=selector=>selector.includes('modal-overlay')
          ? null : selector.includes('editor-tool-btn') ? editorButton : null;
        const baseState={{activeWorldId:'world-a',activeWorldData:{{planet_radius_km:6000}},
          mapMeasureEnabled:false,mapMeasurePoints:[],mapMeasureHover:null,
          regionLensArmed:false,climateExplainArmed:false}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_escape_exits_and_dispose_removes_listeners():
    result = _run("""
      const state={...baseState,mapMeasureEnabled:true,
        mapMeasurePoints:[{lat:1,lon:2}]};
      const controller=mapMeasurement.create({document,state,elements,
        currentMapView:()=>({layout:'world-map'}),
        displayUnit:(_kind,value)=>`${value} km`});
      controller.init();controller.init();
      const before={click:document.listeners.get('click').size,
        key:document.listeners.get('keydown').size};
      [...document.listeners.get('keydown')][0]({key:'Escape'});
      const escaped={enabled:state.mapMeasureEnabled,
        points:state.mapMeasurePoints.length};
      controller.dispose();
      const after=[document].map(node=>
          [...node.listeners.values()].reduce((sum,set)=>sum+set.size,0));
      process.stdout.write(JSON.stringify({before,escaped,after,
        initialized:controller.isInitialized()}));
    """)
    assert set(result["before"].values()) == {1}
    assert result["escaped"] == {"enabled": False, "points": 0}
    assert result["after"] == [0]
    assert result["initialized"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_enable_resolves_conflicting_tools_and_moves_to_a_world_map():
    result = _run("""
      const state={...baseState,regionLensArmed:true,climateExplainArmed:true};
      const calls=[];
      let activeView={layout:'composite'};
      const controller=mapMeasurement.create({document,state,elements,
        currentMapView:()=>activeView,
        displayUnit:(_kind,value)=>`${value} km`,
        setRegionLensArmed:value=>calls.push(['region',value]),
        setClimateExplainArmed:value=>calls.push(['climate',value]),
        selectMapView:view=>{calls.push(['view',view]);activeView={layout:'world-map'};},
        mapEditor:()=>({activeTool:'raise'})});
      controller.setEnabled(true);
      process.stdout.write(JSON.stringify({enabled:state.mapMeasureEnabled,
        points:state.mapMeasurePoints,calls,editorClicked:editorButton.clicked,
        hint:elements.mapMouseCoords.textContent,
        pressed:elements.btnMapMeasure.getAttribute('aria-pressed')}));
    """)
    assert result == {
        "enabled": True,
        "points": [],
        "calls": [["region", False], ["climate", False], ["view", "relief"]],
        "editorClicked": True,
        "hint": "Click the map to set the measurement start",
        "pressed": "true",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_overlay_uses_saved_radius_and_labels_the_measured_route():
    result = _run("""
      const state={...baseState,mapMeasureEnabled:true,
        mapMeasurePoints:[{lat:1,lon:2},{lat:3,lon:4}],
        mapMeasureHover:{lat:5,lon:6}};
      const geometry={geoRectInLayout:()=>({left:10,top:20,width:200,height:100}),
        latLonToPoint:(_plate,lat,lon)=>({x:lon+100,y:50-lat}),
        greatCircleSegments:points=>points.length>1?[points]:[],
        pathDistanceKm:()=>123.4,greatCircleDistanceKm:()=>10};
      const controller=mapMeasurement.create({document,state,elements,
        mapGeometry:geometry,currentMapView:()=>({layout:'world-map'}),
        currentGeoFrame:()=>({left:0.1}),
        displayUnit:(_kind,value,digits)=>`${Number(value).toFixed(digits)} km`});
      controller.syncOverlay();controller.updateUI();
      process.stdout.write(JSON.stringify({html:elements.measureMapOverlay.innerHTML,
        viewBox:elements.measureMapOverlay.getAttribute('viewBox'),
        label:elements.measureMapOverlay.getAttribute('aria-label'),
        total:elements.mapMeasureTotal.textContent,
        detail:elements.mapMeasureDetail.textContent,
        bounds:elements.measureMapOverlay.style}));
    """)
    assert 'class="measure-route-shadow"' in result["html"]
    assert 'class="measure-route-line"' in result["html"]
    assert 'class="measure-route-preview"' in result["html"]
    assert 'class="measure-point is-start"' in result["html"]
    assert result["viewBox"] == "0 0 200.000 100.000"
    assert result["label"] == "Measured route, 123 km across 2 points"
    assert result["total"] == "133 km to pointer"
    assert "+10 km live" in result["detail"]
    assert result["bounds"] == {
        "left": "10px", "top": "20px", "width": "200px", "height": "100px",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_points_are_transient_rounded_and_clearable():
    result = _run("""
      const state={...baseState,mapMeasureEnabled:true};
      const controller=mapMeasurement.create({document,state,elements,
        currentMapView:()=>({layout:'world-map'}),
        displayUnit:(_kind,value)=>`${value} km`});
      controller.init();
      controller.addPoint({lat:12.3456789,lon:-98.7654321});
      const added={points:state.mapMeasurePoints,hidden:
        elements.cellInspector.classes.has('hidden')};
      [...document.listeners.get('click')][0]({target:{
        closest:()=>({id:'btn-measure-clear'})}});
      process.stdout.write(JSON.stringify({added,cleared:state.mapMeasurePoints,
        hover:state.mapMeasureHover,hint:elements.mapMouseCoords.textContent}));
    """)
    assert result["added"] == {
        "points": [{"lat": 12.34568, "lon": -98.76543}], "hidden": True,
    }
    assert result["cleared"] == []
    assert result["hover"] is None
    assert result["hint"] == "Click the map to set the measurement start"


def test_module_loads_before_app_and_keeps_private_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "map-measurement.js").read_text(encoding="utf-8")
    assert index.index('src="map-measurement.js"') < index.index('src="app.js"')
    assert "const mapMeasurementDomain = window.AtlasMapMeasurement.create({" in app
    for name, owner in (
        ("currentMapCanMeasure", "currentMapCanMeasure"),
        ("activePlanetRadiusKm", "activePlanetRadiusKm"),
        ("formatMapDistance", "formatMapDistance"),
        ("defaultMapMouseHint", "defaultMapMouseHint"),
        ("measurementPointMarkup", "measurementPointMarkup"),
        ("measurementSegmentsMarkup", "measurementSegmentsMarkup"),
        ("renderMapMeasurementOverlay", "renderOverlay"),
        ("syncMapMeasurementOverlay", "syncOverlay"),
        ("updateMapMeasurementUI", "updateUI"),
        ("refreshMapMeasurementVisibility", "refreshVisibility"),
        ("setMapMeasureEnabled", "setEnabled"),
        ("setMapMeasureHover", "setHover"),
        ("addMapMeasurePoint", "addPoint"),
        ("setupMapMeasurement", "init"),
    ):
        assert f"function {name}" in app
        assert f"mapMeasurementDomain.{owner}" in app
    shims = app[app.index("function currentMapCanMeasure"):]
    shims = shims[:shims.index("// Controls floating over the map")]
    assert "addEventListener" not in shims
    assert "localStorage" not in source
    assert "fetch(" not in source
    assert "removeEventListener?." in source
