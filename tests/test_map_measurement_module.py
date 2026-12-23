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
    geometry_module = (WEB / "map-geometry.js").as_posix()
    source = textwrap.dedent(f"""
        const mapMeasurement = require({json.dumps(module)});
        const mapGeometry = require({json.dumps(geometry_module)});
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
      const state={...baseState,mapMeasureEnabled:true,mapZoom:4,
        mapMeasurePoints:[{lat:1,lon:2},{lat:3,lon:4}],
        mapMeasureHover:{lat:5,lon:6}};
      elements.measureMapOverlay.style.setProperty=(name,value)=>{
        elements.measureMapOverlay.style[name]=value;};
      const geometry={geoRectInLayout:()=>({left:10,top:20,width:200,height:100}),
        fitPlateOverlay:mapGeometry.fitPlateOverlay,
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
    # Laid out at its size on screen at 4x and scaled back down, so the
    # browser draws it at the screen's pixels, not magnified from the stage's.
    assert result["bounds"] == {
        "left": "0px", "top": "0px", "translate": "10px 20px",
        "width": "800px", "height": "400px",
        "transformOrigin": "0 0", "transform": "scale(0.25)", "--plate-unzoom": "0.25",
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


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-maps', 'mapMeasurementDomain', [
        ('currentMapCanMeasure', 'currentMapCanMeasure', ['world-a', {'force': True}, 2]),
        ('activePlanetRadiusKm', 'activePlanetRadiusKm', ['world-a', {'force': True}, 2]),
        ('formatMapDistance', 'formatMapDistance', ['world-a', {'force': True}, 2]),
        ('defaultMapMouseHint', 'defaultMapMouseHint', ['world-a', {'force': True}, 2]),
        ('measurementPointMarkup', 'measurementPointMarkup', ['world-a', {'force': True}, 2]),
        ('measurementSegmentsMarkup', 'measurementSegmentsMarkup', ['world-a', {'force': True}, 2]),
        ('renderMapMeasurementOverlay', 'renderOverlay', ['world-a', {'force': True}, 2]),
        ('syncMapMeasurementOverlay', 'syncOverlay', ['world-a', {'force': True}, 2]),
        ('updateMapMeasurementUI', 'updateUI', ['world-a', {'force': True}, 2]),
        ('refreshMapMeasurementVisibility', 'refreshVisibility', ['world-a', {'force': True}, 2]),
        ('setMapMeasureEnabled', 'setEnabled', ['world-a', {'force': True}, 2]),
        ('setMapMeasureHover', 'setHover', ['world-a', {'force': True}, 2]),
        ('addMapMeasurePoint', 'addPoint', ['world-a', {'force': True}, 2]),
        ('setupMapMeasurement', 'init', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_closed_shape_labels_every_edge_including_the_closing_one():
    result = _run("""
      const state={...baseState,mapMeasureEnabled:true,
        mapMeasurePoints:[{lat:0,lon:0},{lat:0,lon:10},{lat:10,lon:10}]};
      const geometry={geoRectInLayout:()=>({left:0,top:0,width:360,height:180}),
        latLonToPoint:(_plate,lat,lon)=>({x:lon+180,y:90-lat}),
        greatCircleSegments:points=>points.length>1?[points]:[],
        sampleGreatCircle:(from,to)=>[from,
          {lat:(from.lat+to.lat)/2,lon:(from.lon+to.lon)/2},to],
        pathDistanceKm:points=>(points.length-1)*100,
        sphericalPolygonAreaKm2:()=>5000,
        greatCircleDistanceKm:(from,to)=>Math.hypot(to.lon-from.lon,to.lat-from.lat)*10};
      const controller=mapMeasurement.create({document,state,elements,
        mapGeometry:geometry,currentMapView:()=>({layout:'world-map'}),
        currentGeoFrame:()=>null,
        displayUnit:(_kind,value,digits)=>`${Number(value).toFixed(digits)} km`});
      controller.syncOverlay();
      const open=[...elements.measureMapOverlay.innerHTML.matchAll(
        /measure-leg-label[^>]*>([^<]*)</g)].map(m=>m[1]);
      controller.closeShape();
      const closed=[...elements.measureMapOverlay.innerHTML.matchAll(
        /measure-leg-label[^>]*>([^<]*)</g)].map(m=>m[1]);
      process.stdout.write(JSON.stringify({open,closed,
        total:elements.mapMeasureTotal.textContent}));
    """)
    assert result["open"] == ["100 km", "100 km"]
    assert result["closed"] == ["100 km", "100 km", "141 km"]
    assert result["total"] == "5000 km inside the shape"


GEOMETRY = """
      const geometry={geoRectInLayout:()=>({left:0,top:0,width:360,height:180}),
        latLonToPoint:(_plate,lat,lon)=>({x:lon+180,y:90-lat}),
        greatCircleSegments:points=>points.length>1?[points]:[],
        sampleGreatCircle:(from,to)=>[from,
          {lat:(from.lat+to.lat)/2,lon:(from.lon+to.lon)/2},to],
        pathDistanceKm:points=>points.slice(1).reduce((sum,to,index)=>
          sum+Math.abs(to.lon-points[index].lon)*10,0),
        sphericalPolygonAreaKm2:()=>5000,
        greatCircleDistanceKm:(from,to)=>Math.abs(to.lon-from.lon)*10};
      function memoryStorage(seed={}){
        const data=new Map(Object.entries(seed));
        return {data,getItem:key=>data.has(key)?data.get(key):null,
          setItem:(key,value)=>data.set(key,String(value)),
          removeItem:key=>data.delete(key)};
      }
      const list=control('map-measure-list');
      const saved=control('map-measure-saved');
      const clearAll=control('btn-measure-clear-all');
      const finish=control('btn-measure-finish');
      document.getElementById=id=>({'map-measure-list':list,'map-measure-saved':saved,
        'btn-measure-clear-all':clearAll,'btn-measure-finish':finish,
        'map-viewport':viewport})[id]||null;
      function make(state,extra={}){
        const controller=mapMeasurement.create({document,state,elements,
          mapGeometry:geometry,currentMapView:()=>({layout:'world-map'}),
          currentGeoFrame:()=>null,
          displayUnit:(_kind,value,digits)=>`${Number(value).toFixed(digits)} km`,
          ...extra});
        controller.init();
        return controller;
      }
      const click=(id,dataset={},row=null)=>[...document.listeners.get('click')][0](
        {target:{closest:()=>({id,dataset,closest:()=>row})}});
      const key=(name,target={closest:()=>null})=>
        [...document.listeners.get('keydown')][0]({key:name,target,preventDefault(){}});
      function path(controller,...lons){
        lons.forEach(lon=>controller.addPoint({lat:0,lon}));
        controller.finishPath();
      }
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_finish_keeps_the_route_on_the_map_and_starts_a_new_one():
    result = _run(GEOMETRY + """
      const state={...baseState,mapMeasureEnabled:true};
      const controller=make(state,{storage:memoryStorage()});
      controller.addPoint({lat:0,lon:0});
      const early=finish.disabled;
      controller.addPoint({lat:0,lon:10});
      controller.setHover({lat:0,lon:20});
      const open={disabled:finish.disabled,
        preview:elements.measureMapOverlay.innerHTML.includes('measure-route-preview')};
      click('btn-measure-finish');
      const html=elements.measureMapOverlay.innerHTML;
      const finished={draft:state.mapMeasurePoints.length,hover:state.mapMeasureHover,
        saved:controller.measurements().map(m=>[m.id,m.name,m.colour,m.points.length]),
        selected:state.mapMeasureSelectedId,
        total:elements.mapMeasureTotal.textContent,
        detail:elements.mapMeasureDetail.textContent,
        finishDisabled:finish.disabled,
        legLabel:html.includes('class="measure-leg-label"'),
        tag:/class="measure-tag is-selected" data-measure-id="m1"/.test(html),
        preview:html.includes('measure-route-preview'),
        listShown:!saved.hidden,rows:(list.innerHTML.match(/<li /g)||[]).length};
      click('btn-measure-undo');
      const reopened={saved:controller.measurements().length,
        draft:state.mapMeasurePoints.length,finishDisabled:finish.disabled};
      key('Enter');
      const again=controller.measurements().map(m=>[m.id,m.colour]);
      path(controller,40,60,90);
      const two={saved:controller.measurements().map(m=>[m.id,m.name,m.colour]),
        selected:state.mapMeasureSelectedId,
        tags:(elements.measureMapOverlay.innerHTML.match(/class="measure-tag[ "]/g)||[]).length,
        routes:(elements.measureMapOverlay.innerHTML.match(/class="measure-saved[ "]/g)||[]).length,
        legs:[...elements.measureMapOverlay.innerHTML.matchAll(
          /translate\\(([\\d.]+) [\\d.]+\\)"><g class="plate-mark"><text class="measure-leg-label"[^>]*>([^<]*)</g)]
          .map(m=>[m[1],m[2]])};
      key('Escape');
      process.stdout.write(JSON.stringify({early,open,finished,reopened,again,two,
        exited:{enabled:state.mapMeasureEnabled,draft:state.mapMeasurePoints.length,
          kept:controller.measurements().length}}));
    """)
    assert result["early"] is True
    assert result["open"] == {"disabled": False, "preview": True}
    finished = result["finished"]
    assert finished["draft"] == 0 and finished["hover"] is None
    assert finished["saved"] == [["m1", "Route 1", "#f2c86d", 2]]
    assert finished["selected"] == "m1"
    assert finished["total"] == "100 km total"
    assert finished["detail"].startswith("Route 1 · 2 points · 1 leg · Undo reopens")
    assert finished["finishDisabled"] is True
    # A one-leg route's only leg is its total, already on its tag.
    assert finished["legLabel"] is False and finished["tag"]
    assert finished["preview"] is False
    assert finished["listShown"] is True and finished["rows"] == 1
    assert result["reopened"] == {"saved": 0, "draft": 2, "finishDisabled": False}
    # Finishing a reopened route gives it back its own id and colour.
    assert result["again"] == [["m1", "#f2c86d"]]
    two = result["two"]
    assert two["saved"] == [["m1", "Route 1", "#f2c86d"],
                            ["m2", "Route 2", "#6cc4ff"]]
    assert two["selected"] == "m2"
    assert two["tags"] == 2 and two["routes"] == 2
    # The selected route reads each of its legs at the leg's midpoint.
    assert two["legs"] == [["230.000", "200 km"], ["255.000", "300 km"]]
    assert result["exited"] == {"enabled": False, "draft": 0, "kept": 2}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_paused_points_are_for_this_world_only_and_discard_leaves_saved_routes_alone():
    result = _run(GEOMETRY + """
      const storage=memoryStorage();
      const state={...baseState,mapMeasureEnabled:true};
      const controller=make(state,{storage});
      const point=lon=>controller.addPoint({lat:0,lon});
      point(1); point(3); controller.finishPath();
      point(10); point(20);
      controller.setEnabled(false,{pause:true});
      point(30);
      const disabled=state.mapMeasurePoints.length;
      controller.setEnabled(true);
      const resumed=state.mapMeasurePoints.map(p=>p.lon);
      controller.setEnabled(false,{pause:true});
      click('',{measureDraft:'discard'});
      controller.setEnabled(true);
      const discarded=state.mapMeasurePoints.length;
      const savedCount=controller.measurements().length;
      point(50);
      controller.setEnabled(false,{pause:true});
      state.activeWorldId='world-b';
      controller.setEnabled(true);
      process.stdout.write(JSON.stringify({disabled,resumed,discarded,saved:savedCount,
        otherWorld:state.mapMeasurePoints.length}));
    """)
    assert result == {"disabled": 0, "resumed": [10, 20], "discarded": 0,
                      "saved": 1, "otherWorld": 0}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_unfinished_route_is_never_saved():
    result = _run(GEOMETRY + """
      const storage=memoryStorage();
      const state={...baseState,mapMeasureEnabled:true};
      const controller=make(state,{storage});
      controller.addPoint({lat:0,lon:0});
      controller.addPoint({lat:0,lon:10});
      const live=elements.mapMeasureTotal.textContent;
      key('Escape');
      process.stdout.write(JSON.stringify({live,saved:controller.measurements().length,
        stored:[...storage.data.keys()],listHidden:saved.hidden}));
    """)
    assert result == {"live": "100 km total", "saved": 0, "stored": [],
                      "listHidden": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_select_by_label_or_row_hide_rename_and_delete():
    result = _run(GEOMETRY + """
      const state={...baseState,mapMeasureEnabled:true};
      const controller=make(state,{storage:memoryStorage()});
      path(controller,0,10);
      controller.addPoint({lat:10,lon:0});controller.addPoint({lat:10,lon:20});
      controller.addPoint({lat:20,lon:20});controller.closeShape();
      const shape=controller.measurements()[1];
      // A press on a label must not reach the map (no pan), a click selects.
      const overlay=elements.measureMapOverlay;
      const tag={dataset:{measureId:'m1'},getAttribute:()=>'m1'};
      let stopped=0;
      const event={target:{closest:()=>tag},stopPropagation(){stopped+=1;}};
      [...overlay.listeners.get('mousedown')][0](event);
      [...overlay.listeners.get('click')][0](event);
      const byLabel={selected:state.mapMeasureSelectedId,stopped,
        total:elements.mapMeasureTotal.textContent};
      click('',{measureAction:'select'},{dataset:{measureId:'m2'}});
      const byRow={selected:state.mapMeasureSelectedId,
        total:elements.mapMeasureTotal.textContent,
        detail:elements.mapMeasureDetail.textContent};
      click('',{measureAction:'toggle'},{dataset:{measureId:'m1'}});
      const hidden={flag:controller.measurements()[0].hidden,
        drawn:overlay.innerHTML.includes('data-measure-id="m1"'),
        row:list.innerHTML.includes('is-hidden')};
      controller.renameMeasurement('m2','Lake <shore>');
      const renamed={name:controller.measurements()[1].name,
        escaped:overlay.innerHTML.includes('Lake &lt;shore> · 5000 km')};
      key('Delete',{closest:selector=>selector.includes('input')?{}:null});
      const whileTyping=controller.measurements().length;
      key('Delete');
      const deleted={left:controller.measurements().map(m=>m.id),
        selected:state.mapMeasureSelectedId};
      click('',{measureAction:'delete'},{dataset:{measureId:'m1'}});
      process.stdout.write(JSON.stringify({shape:[shape.id,shape.name,shape.colour],
        byLabel,byRow,hidden,renamed,whileTyping,deleted,
        empty:controller.measurements().length,listHidden:saved.hidden}));
    """)
    assert result["shape"] == ["m2", "Shape 2", "#6cc4ff"]
    assert result["byLabel"] == {"selected": "m1", "stopped": 2,
                                 "total": "100 km total"}
    assert result["byRow"]["selected"] == "m2"
    assert result["byRow"]["total"] == "5000 km inside the shape"
    assert result["byRow"]["detail"].startswith("Shape 2 · 400 km around · 3 corners")
    assert result["hidden"] == {"flag": True, "drawn": False, "row": True}
    assert result["renamed"] == {"name": "Lake <shore>", "escaped": True}
    assert result["whileTyping"] == 2
    assert result["deleted"] == {"left": ["m1"], "selected": None}
    assert result["empty"] == 0 and result["listHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_measurements_round_trip_per_world():
    result = _run(GEOMETRY + """
      const storage=memoryStorage();
      const state={...baseState,mapMeasureEnabled:true};
      const first=make(state,{storage});
      path(first,0,10);path(first,20,30,50);
      first.renameMeasurement('m2','Coast road');
      first.setMeasurementHidden('m1',true);
      const stored=JSON.parse(storage.data.get('cartovox.mapMeasurements.v1.world-a'));
      // Another world keeps its own list.
      state.activeWorldId='world-b';
      first.refreshVisibility();
      const otherBefore=first.measurements().length;
      path(first,100,120);
      state.activeWorldId='world-a';
      first.refreshVisibility();
      const backOnA=first.measurements().map(m=>m.id);
      // A reload: fresh state, fresh controller, the same storage.
      const reloaded={...baseState};
      const second=make(reloaded,{storage});
      second.setEnabled(true);
      const restored=second.measurements().map(m=>({id:m.id,name:m.name,
        hidden:m.hidden,points:m.points.length,colour:m.colour}));
      path(second,70,80);
      process.stdout.write(JSON.stringify({keys:[...storage.data.keys()].sort(),
        stored:{sequence:stored.sequence,ids:stored.items.map(m=>m.id)},
        otherBefore,backOnA,restored,
        next:second.measurements().at(-1).id}));
    """)
    assert result["keys"] == ["cartovox.mapMeasurements.v1.world-a",
                              "cartovox.mapMeasurements.v1.world-b"]
    assert result["stored"] == {"sequence": 2, "ids": ["m1", "m2"]}
    assert result["otherBefore"] == 0
    assert result["backOnA"] == ["m1", "m2"]
    assert result["restored"] == [
        {"id": "m1", "name": "Route 1", "hidden": True, "points": 2,
         "colour": "#f2c86d"},
        {"id": "m2", "name": "Coast road", "hidden": False, "points": 3,
         "colour": "#6cc4ff"},
    ]
    # Numbering carries on after a reload rather than reusing an id.
    assert result["next"] == "m3"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_list_is_bounded_and_malformed_records_are_dropped():
    result = _run(GEOMETRY + """
      const items=Array.from({length:50},(_,index)=>({id:`m${index+1}`,number:index+1,
        colour:index%6,points:[{lat:0,lon:0},{lat:0,lon:1}]}));
      items.push({id:'bad one',points:[{lat:0,lon:0},{lat:0,lon:1}]},
        {id:'m99',points:[{lat:0,lon:0}]},{id:'m98',points:[{lat:200,lon:0},{lat:0,lon:0}]},
        null,'text');
      const storage=memoryStorage({'cartovox.mapMeasurements.v1.world-a':
        JSON.stringify({sequence:50,items})});
      const state={...baseState,mapMeasureEnabled:true};
      const controller=make(state,{storage});
      const loaded=controller.measurements().length;
      path(controller,0,10);
      const after=controller.measurements().map(m=>m.id);
      const stored=JSON.parse(storage.data.get('cartovox.mapMeasurements.v1.world-a'));
      const corrupt=memoryStorage({'cartovox.mapMeasurements.v1.world-a':'{not json'});
      const fresh=make({...baseState,mapMeasureEnabled:true},{storage:corrupt});
      process.stdout.write(JSON.stringify({loaded,count:after.length,first:after[0],
        last:after.at(-1),stored:stored.items.length,
        corrupt:fresh.measurements().length,
        limit:mapMeasurement.MAX_MEASUREMENTS}));
    """)
    assert result["loaded"] == 50
    assert result["limit"] == 50
    assert result["count"] == 50 and result["stored"] == 50
    assert result["first"] == "m2" and result["last"] == "m51"
    assert result["corrupt"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_clear_all_asks_first_and_only_a_yes_clears():
    result = _run(GEOMETRY + """
      (async()=>{
        const storage=memoryStorage();
        const answers=[false,true];const asked=[];
        const state={...baseState,mapMeasureEnabled:true};
        const controller=make(state,{storage,requestConfirmation:options=>{
          asked.push(options.title);return Promise.resolve(answers.shift());}});
        path(controller,0,10);path(controller,20,30);
        const enabled=!clearAll.disabled;
        click('btn-measure-clear-all');
        await new Promise(resolve=>setTimeout(resolve,0));
        const kept=controller.measurements().length;
        click('btn-measure-clear-all');
        await new Promise(resolve=>setTimeout(resolve,0));
        process.stdout.write(JSON.stringify({enabled,asked,kept,
          left:controller.measurements().length,stored:[...storage.data.keys()],
          disabled:clearAll.disabled}));
      })();
    """)
    assert result == {
        "enabled": True,
        "asked": ["Clear all 2 measurements on this map?"] * 2,
        "kept": 2, "left": 0, "stored": [], "disabled": True,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_measure_titles_follow_the_world_shape():
    """A globe measures a great circle; a disc and a flat sheet do not."""
    result = _run("""
      const geometry={geoRectInLayout:()=>({left:10,top:20,width:200,height:100}),
        fitPlateOverlay:()=>{},
        latLonToPoint:(_plate,lat,lon)=>({x:lon+100,y:50-lat}),
        greatCircleSegments:points=>points.length>1?[points]:[],
        pathDistanceKm:()=>10,greatCircleDistanceKm:()=>10};
      function titles(world, sheet) {
        globalThis.AtlasFlatSheet = sheet || null;
        const state={...baseState, activeWorldData: world, mapMeasureEnabled:true};
        const controller=mapMeasurement.create({document,state,elements,
          mapGeometry:geometry,currentMapView:()=>({layout:'world-map'}),
          currentGeoFrame:()=>({left:0.1}),
          displayUnit:(_kind,value)=>`${value} km`});
        controller.refreshVisibility();
        controller.syncOverlay();
        return {title: elements.btnMapMeasure.getAttribute('title'),
                label: elements.measureMapOverlay.getAttribute('aria-label')};
      }
      process.stdout.write(JSON.stringify({
        globe: titles({planet_radius_km:6000}),
        flat: titles({planet_radius_km:6000}, {width_km:6000,height_km:3000}),
        disc: titles({planet_radius_km:872, region_world:{disc:{globe_radius_km:871.723}}}),
      }));
    """)
    assert "great-circle" in (result["globe"]["title"] or "").lower()
    assert "great-circle" in (result["globe"]["label"] or "").lower()
    for shape in ("flat", "disc"):
        said = f"{result[shape]['title']} {result[shape]['label']}".lower()
        assert "great-circle" not in said
        assert "great circle" not in said
    assert "straight" in (result["flat"]["title"] or "").lower() or "sheet" in (result["flat"]["title"] or "").lower()
    assert "disc" in (result["disc"]["title"] or "").lower() or "hub" in (result["disc"]["title"] or "").lower()


def test_measurement_storage_prefix_is_classified_for_settings_reset():
    settings = (ROOT / "tests" / "test_app_settings.py").read_text(encoding="utf-8")
    assert '"cartovox.mapMeasurements.v1.": (' in settings
