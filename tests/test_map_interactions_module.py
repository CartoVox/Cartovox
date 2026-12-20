"""Executable lifecycle and routing contracts for the flat-map viewport."""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "map-interactions.js").as_posix()
    source = textwrap.dedent(f"""
        const mapInteractions = require({json.dumps(module)});
        const MAP_GEOMETRY = {json.dumps((WEB / "map-geometry.js").as_posix())};
        function control(id) {{
          const listeners=new Map(),classes=new Set(),attrs=new Map();
          return {{id,listeners,classes,attrs,style:{{
              setProperty(name,value){{this[name]=value;}},
              removeProperty(name){{delete this[name];}}}},dataset:{{}},
            innerHTML:'',markers:[],
            naturalWidth:100,naturalHeight:50,complete:true,clientWidth:800,
            clientHeight:400,draggable:true,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}}}},
            addEventListener(name,handler){{
              if(!listeners.has(name)) listeners.set(name,new Set());
              listeners.get(name).add(handler);
            }},
            removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
            setAttribute(name,value){{attrs.set(name,String(value));}},
            querySelectorAll(selector){{
              return selector==='.map-point-marker'?this.markers:[];}},
            getBoundingClientRect(){{return {{left:10,top:20,width:800,height:400}};}},
          }};
        }}
        const image=control('active-map-img'),stage=control('map-container');
        const viewport=control('map-viewport'),coords=control('map-mouse-coords');
        const zoomIn=control('btn-zoom-in'),zoomOut=control('btn-zoom-out');
        const zoomReset=control('btn-zoom-reset'),close=control('close');
        const inspector=control('cell-inspector'),measure=control('measure');
        const lore=control('lore');
        const pointOverlay=control('map-point-overlay');
        const elements={{activeMapImg:image,mapContainer:stage,mapMouseCoords:coords,
          btnZoomIn:zoomIn,btnZoomOut:zoomOut,btnZoomReset:zoomReset,
          btnCloseCellInspector:close,cellInspector:inspector,
          measureMapOverlay:measure,loreMapOverlay:lore,
          mapPointOverlay:pointOverlay}};
        const document=control('document');
        document.getElementById=id=>id==='map-viewport'?viewport:
          id==='map-container'?stage:null;
        const windowTarget=control('window');
        windowTarget.matchMedia=()=>({{matches:false}});
        const state={{activeWorldId:'world-a',activeLayer:'relief',
          mapCatalog:[{{id:'relief',available:true,layout:'world-map'}}],
          mapZoom:1,mapPan:{{x:0,y:0}},isPanning:false,mapWasDragged:false,
          panPointerStart:{{x:0,y:0}},panStart:{{x:0,y:0}},
          mapMeasureEnabled:false,regionLensArmed:false,
          climateExplainArmed:false}};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_and_dispose_removes_every_listener_and_observer():
    result = _run("""
      const observers=[];
      class ResizeObserver {constructor(handler){this.handler=handler;observers.push(this);}
        observe(target){(this.targets ??= []).push(target.id);}disconnect(){this.disconnected=true;}}
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,ResizeObserver});
      controller.init();controller.init();
      const before={image:[...image.listeners].map(([name,set])=>[name,set.size]),
        viewport:[...viewport.listeners].map(([name,set])=>[name,set.size]),
        window:[...windowTarget.listeners].map(([name,set])=>[name,set.size]),
        document:[...document.listeners].map(([name,set])=>[name,set.size]),
        buttons:[zoomIn,zoomOut,zoomReset,close].map(node=>
          [...node.listeners.values()].reduce((n,set)=>n+set.size,0)),
        pointOverlay:[...pointOverlay.listeners].map(([name,set])=>[name,set.size]),
        observers:observers.length,observed:observers[0].targets,
        draggable:image.draggable};
      state.isPanning=true;viewport.classes.add('is-panning');
      controller.dispose();controller.dispose();
      const owned=[image,viewport,windowTarget,document,zoomIn,zoomOut,zoomReset,
        close,pointOverlay];
      process.stdout.write(JSON.stringify({before,after:owned.map(node=>
        [...node.listeners.values()].reduce((n,set)=>n+set.size,0)),
        disconnected:observers[0].disconnected,panning:state.isPanning,
        classStillThere:viewport.classes.has('is-panning'),
        initialized:controller.isInitialized()}));
    """)
    assert result["before"] == {
        # click selects, dblclick opens (owner, 19 Dec).
        "image": [["dragstart", 1], ["load", 3], ["mousemove", 1],
                  ["mouseleave", 1], ["click", 1], ["dblclick", 1]],
        # contextmenu: a right-drag that panned does not open the menu.
        # keydown/keyup/blur: Space held turns a press into a hand, and
        # Ctrl+Space into a zoom, with any tool (tester round 2026-09-23).
        # The second keydown: Enter opens the selected place.
        "viewport": [["keydown", 2], ["mousedown", 1], ["contextmenu", 1], ["wheel", 1]],
        "window": [["resize", 3], ["atlas:preferences-changed", 1], ["keydown", 1], ["keyup", 1], ["blur", 1],
                   ["mouseup", 1], ["mousemove", 1]],
        "document": [["visibilitychange", 1]],
        "buttons": [1, 1, 1, 1],
        "pointOverlay": [["pointerdown", 1], ["pointermove", 1], ["click", 1],
                         ["dblclick", 1], ["keydown", 1]],
        "observers": 1,
        "observed": ["active-map-img", "map-container"],
        "draggable": False,
    }
    assert set(result["after"]) == {0}
    assert result["disconnected"] is True
    assert result["panning"] is False
    assert result["classStillThere"] is False
    assert result["initialized"] is False


@pytest.mark.skipif(not NODE, reason="node is required")
def test_image_resize_refreshes_sharp_tiles_without_waiting_for_a_zoom():
    result = _run("""
      let resized, synced=0, scheduled=0;
      class ResizeObserver {constructor(handler){resized=handler;}
        observe(){} disconnect(){}}
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,ResizeObserver,syncMapOverlays:()=>synced++,
        scheduleAutoMapDetail:()=>scheduled++});
      controller.init(); resized();
      process.stdout.write(JSON.stringify({synced,scheduled,zoom:state.mapZoom,pan:state.mapPan}));
    """)
    assert result == {'synced': 1, 'scheduled': 1, 'zoom': 1, 'pan': {'x': 0, 'y': 0}}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_exact_ground_pick_survives_docking_before_the_first_resize_notification():
    result = _run("""
      let resize;
      class ResizeObserver {constructor(handler){resize=handler;} observe(){} disconnect(){}}
      const geometry=require(MAP_GEOMETRY);
      const workspace=require(MAP_GEOMETRY.replace('map-geometry','map-workspace'));
      image.offsetParent=stage;
      Object.assign(image,{offsetLeft:0,offsetTop:0,offsetWidth:1000,offsetHeight:600});
      Object.assign(stage,{clientWidth:1000,clientHeight:600});
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:geometry,mapWorkspace:workspace,ResizeObserver});
      controller.init();
      const spot={x:.012,y:.42};
      const plate=geometry.geoRectInLayout(image,null);
      state.mapZoom=3;
      state.mapPan={x:(500-plate.left-spot.x*plate.width)*3,y:(300-plate.top-spot.y*plate.height)*3};
      controller.updateTransform({exactCentre:true});
      stage.clientWidth=image.offsetWidth=700;
      resize();
      stage.clientHeight=image.offsetHeight=500;
      resize();
      process.stdout.write(JSON.stringify(controller.captureCamera()));
    """)
    assert result['x'] == pytest.approx(.012)
    assert result['y'] == pytest.approx(.42)
    assert result['zoom'] >= 3


@pytest.mark.skipif(not NODE, reason="node is required")
def test_saved_camera_keeps_sheet_position_at_a_different_window_size():
    result = _run("""
      let plate={left:0,top:0,width:800,height:400};
      state.mapZoom=2;state.mapPan={x:-160,y:80};
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:{geoRectInLayout:()=>plate}});
      const before=controller.captureCamera();
      stage.clientWidth=400;stage.clientHeight=200;
      plate={left:0,top:0,width:400,height:200};
      state.mapZoom=1;state.mapPan={x:0,y:0};
      const restored=controller.restoreCamera(before);
      process.stdout.write(JSON.stringify({before,after:controller.captureCamera(),restored,pan:state.mapPan}));
    """)
    assert result['restored'] is True
    assert result['before'] == result['after'] == {'x': .6, 'y': .4, 'zoom': 2}
    assert result['pan'] == {'x': -80, 'y': 40}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_numbered_map_points_align_to_the_plate_and_open_farming_details():
    result = _run("""
      const calls=[];
      const marker=control('cradle-marker');
      marker.dataset={mapPoint:'cradle_00',lat:'12.5',lon:'-24',
        inspectorSection:'cell-section-story',
        mapPointLabel:'Agricultural cradle #1',
        mapPointDetail:'Founder crops: wheat'};
      marker.closest=selector=>selector==='[data-map-point]'?marker:null;
      pointOverlay.markers=[marker];
      pointOverlay.querySelector=selector=>selector==='.map-selection-marker'?null:null;
      pointOverlay.insertAdjacentHTML=()=>{};
      marker.focus=()=>{};
      const {fitPlateOverlay}=require(MAP_GEOMETRY);
      const geometry={geoRectInLayout:()=>({left:20,top:30,width:720,height:360}),
        latLonToFraction:()=>({x:0.25,y:0.75}),fitPlateOverlay};
      state.mapZoom=4;
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapGeometry:geometry,inspectMapCell:(...args)=>calls.push(args)});
      controller.init();
      controller.renderMapInteractionPoints({id:'domestication',layout:'world-map',
        inspectable:true,interaction_points:[{id:'cradle_00',latitude:12.5,
          longitude:-24,number:1,label:'Agricultural cradle #1',detail:'Founder crops: wheat',
          inspector_section:'cell-section-story'}]});
      const click=[...pointOverlay.listeners.get('click')][0];
      const dbl=[...pointOverlay.listeners.get('dblclick')][0];
      const key=[...pointOverlay.listeners.get('keydown')][0];
      const at=type=>({type,target:marker,preventDefault(){},stopPropagation(){}});
      click(at('click'));
      const selected={active:marker.classes.has('is-active'),
        pressed:marker.attrs.get('aria-pressed'),calls:[...calls],
        hint:coords.textContent,selection:state.mapSelection};
      dbl(at('dblclick'));
      const opened=[...calls];
      calls.length=0;
      click(at('click'));
      key({key:'Enter',target:marker,preventDefault(){},stopPropagation(){}});
      process.stdout.write(JSON.stringify({hidden:pointOverlay.classes.has('hidden'),
        markup:pointOverlay.innerHTML,left:pointOverlay.style.left,
        top:pointOverlay.style.top,translate:pointOverlay.style.translate,width:pointOverlay.style.width,
        scale:pointOverlay.style.transform,unzoom:pointOverlay.style['--plate-unzoom'],
        viewBox:pointOverlay.attrs.get('viewBox'),
        transform:marker.attrs.get('transform'),selected,opened,entered:[...calls]}));
    """)
    assert result["hidden"] is False
    assert "Agricultural cradle #1" in result["markup"]
    assert 'class="map-point-hit" r="20"' in result["markup"]
    assert 'class="map-point-affordance" r="12"' in result["markup"]
    assert 'class="map-point-label" aria-hidden="true">1</text>' in result["markup"]
    # The disc is drawn at its size on screen at any zoom.
    assert '<g class="plate-mark">' in result["markup"]
    # Placed by a translation, so deep in the zoom no rounded layout offset
    # moves a pin off its place; laid out at its size on screen (4x here) and
    # scaled back, so the browser draws it as sharp as the map.
    assert result["left"] == "0px"
    assert result["top"] == "0px"
    assert result["translate"] == "20px 30px"
    assert result["width"] == "2880px"
    assert result["scale"] == "scale(0.25)"
    assert result["unzoom"] == "0.25"
    assert result["viewBox"] == "0 0 720.000 360.000"
    assert result["transform"] == "translate(180.000 270.000)"
    opened = [12.5, -24, {
        "focusSection": "cell-section-story",
        "selectionLabel": "Agricultural cradle #1",
        "selectionDetail": "Founder crops: wheat",
    }]
    assert result["selected"]["active"] is True
    assert result["selected"]["pressed"] == "true"
    assert result["selected"]["calls"] == []
    assert "Double-click to open" in result["selected"]["hint"]
    assert result["selected"]["selection"]["mapPoint"]["selectionLabel"] == "Agricultural cradle #1"
    assert result["opened"] == [opened]
    assert result["entered"] == [opened]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_wheel_ignores_interface_panels_then_zooms_about_the_pointer():
    result = _run("""
      const calls=[],workspace={
        zoomAround:options=>{calls.push(['zoom',options]);return {zoom:2,pan:{x:30,y:40}};},
        clampPan:options=>{calls.push(['clamp',options]);return {x:25,y:35};}};
      const geometry={geoRectInLayout:()=>({width:700,height:350})};
      let scheduled=0,prevented=0;
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,mapGeometry:geometry,
        scheduleAutoMapDetail:()=>scheduled++});
      controller.init();const wheel=[...viewport.listeners.get('wheel')][0];
      wheel({target:{closest:()=>({})},preventDefault(){prevented++;},
        clientX:410,clientY:220,deltaY:-1});
      const ignored={calls:calls.length,prevented};
      wheel({target:{closest:()=>null},preventDefault(){prevented++;},
        clientX:510,clientY:270,deltaY:-100});
      process.stdout.write(JSON.stringify({ignored,after:{calls,prevented,
        zoom:state.mapZoom,pan:state.mapPan,transform:stage.style.transform,
        scheduled}}));
    """)
    assert result["ignored"] == {"calls": 0, "prevented": 0}
    zoom = result["after"]["calls"][0]
    assert zoom[0] == "zoom"
    assert zoom[1]["point"] == {"x": 100, "y": 50}
    # One mouse notch is the 1.15x step it always was.
    assert zoom[1]["factor"] == pytest.approx(2 ** 0.2)
    assert result["after"]["calls"][1][0] == "clamp"
    assert result["after"]["prevented"] == 1
    assert result["after"]["zoom"] == 2
    assert result["after"]["pan"] == {"x": 25, "y": 35}
    assert result["after"]["transform"] == "translate(25px, 35px) scale(2)"
    assert result["after"]["scheduled"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("finish", ["mouseup", "blur"])
def test_drag_settles_after_release_or_window_blur(finish):
    result = _run("""
      const workspace={clampPan:()=>({x:7,y:9})};
      const geometry={geoRectInLayout:()=>({width:700,height:350})};
      let settled=0;
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,mapGeometry:geometry,
        scheduleAutoMapDetail:()=>{settled++;}});controller.init();
      const down=[...viewport.listeners.get('mousedown')][0];
      down({button:0,target:{closest:()=>({})},preventDefault(){}});
      const ignored=state.isPanning;
      let prevented=0;
      down({button:0,target:{closest:()=>null},clientX:100,clientY:100,
        preventDefault(){prevented++;}});
      [...windowTarget.listeners.get('mousemove')][0]({clientX:108,clientY:106});
      const moved={dragged:state.mapWasDragged,pan:state.mapPan,
        transform:stage.style.transform,classOn:viewport.classes.has('is-panning')};
      [...windowTarget.listeners.get(FINISH)][0]();
      [...windowTarget.listeners.get('mouseup')][0]();
      process.stdout.write(JSON.stringify({ignored,prevented,moved,settled,
        stopped:state.isPanning,classOff:!viewport.classes.has('is-panning')}));
    """.replace("FINISH", json.dumps(finish)))
    assert result == {
        "ignored": False,
        "prevented": 1,
        "moved": {
            "dragged": True,
            "pan": {"x": 7, "y": 9},
            "transform": "translate(7px, 9px) scale(1)",
            "classOn": True,
        },
        "stopped": False,
        "classOff": True,
        "settled": 1,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_native_release_supplies_the_movement_coalesced_by_webkit():
    result = _run("""
      const frames=[];
      let scheduled=0;
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapWorkspace:{clampPan:options=>options.pan},
        mapGeometry:{geoRectInLayout:()=>({width:700,height:350})},
        requestAnimationFrame:callback=>frames.push(callback),
        scheduleAutoMapDetail:()=>{scheduled++;}});
      controller.init();
      [...viewport.listeners.get('mousedown')][0]({button:0,target:{closest:()=>null},
        clientX:577,clientY:323,preventDefault(){}});
      [...windowTarget.listeners.get('mousemove')][0]({clientX:578,clientY:323});
      [...windowTarget.listeners.get('mouseup')][0]({clientX:586,clientY:323});
      for (const frame of frames) frame();
      process.stdout.write(JSON.stringify({pan:state.mapPan,dragged:state.mapWasDragged,
        panning:state.isPanning,scheduled}));
    """)
    assert result == {"pan": {"x": 9, "y": 0}, "dragged": True, "panning": False, "scheduled": 1}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_native_pinch_uses_map_camera_and_does_not_consume_the_next_wheel():
    result = _run("""
      const frames=[], zooms=[];
      windowTarget.GestureEvent = class {};
      const workspace={zoomAround({zoom,factor,point}) {
        zooms.push({factor,point});return {zoom:zoom*factor,pan:{x:0,y:0}};
      },clampPan:options=>options.pan};
      const geometry={geoRectInLayout:()=>({width:700,height:350})};
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,mapGeometry:geometry,
        requestAnimationFrame:callback=>frames.push(callback)});
      controller.init();
      let prevented=0;
      const event=(extra={})=>({target:{closest:()=>null},preventDefault(){prevented++;},
        clientX:510,clientY:270,...extra});
      const send=(name,extra)=>[...viewport.listeners.get(name)][0](event(extra));
      send('gesturestart');
      send('gesturechange',{scale:1.5});
      send('wheel',{ctrlKey:true,deltaY:-35});
      send('gesturechange',{scale:2});
      send('gestureend',{scale:2});
      frames.shift()();
      const afterPinch=state.mapZoom;
      send('wheel',{ctrlKey:true,deltaY:-50});
      frames.shift()();
      process.stdout.write(JSON.stringify({afterPinch,zoom:state.mapZoom,zooms,prevented}));
    """)
    assert result == {"afterPinch": 2, "zoom": 4, "prevented": 6, "zooms": [
        {"factor": 2, "point": {"x": 100, "y": 50}},
        {"factor": 2, "point": {"x": 100, "y": 50}},
    ]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_wheel_zoom_follows_the_distance_scrolled_and_coalesces_into_one_frame():
    result = _run("""
      const factors=[];let writes=0;
      const workspace={zoomAround:options=>{factors.push(options.factor);
          return {zoom:state.mapZoom*options.factor,pan:{x:0,y:0}};},
        clampPan:options=>options.pan};
      const geometry={geoRectInLayout:()=>({width:700,height:350})};
      const frames=[];
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,mapGeometry:geometry,
        requestAnimationFrame:callback=>frames.push(callback)});
      controller.init();
      Object.defineProperty(stage.style,'transform',{set(){writes++;},get(){return '';}});
      const wheel=[...viewport.listeners.get('wheel')][0];
      const event=extra=>({target:{closest:()=>null},preventDefault(){},
        clientX:410,clientY:220,deltaMode:0,deltaY:0,...extra});
      // A trackpad's two-finger scroll: many small deltas in one frame.
      for (let i=0;i<3;i++) wheel(event({deltaY:-6}));
      const queued={frames:frames.length,writes};
      frames.shift()();
      const trackpad=factors.pop();
      wheel(event({deltaY:-3,ctrlKey:true}));frames.shift()();
      const pinch=factors.pop();
      wheel(event({deltaY:3,deltaMode:1}));frames.shift()();
      const lines=factors.pop();
      wheel(event({deltaY:-5000}));frames.shift()();
      const flung=factors.pop();
      process.stdout.write(JSON.stringify({queued,writes,trackpad,pinch,lines,flung}));
    """)
    # Three events, one frame, no transform written until it runs.
    assert result["queued"] == {"frames": 1, "writes": 0}
    assert result["trackpad"] == pytest.approx(2 ** (3 * 6 * 0.002))
    # A pinch arrives as ctrl+wheel with small deltas and zooms ten times as fast.
    assert result["pinch"] == pytest.approx(2 ** (3 * 0.02))
    # Three lines are one notch of a line-mode mouse wheel.
    assert result["lines"] == pytest.approx(2 ** -0.15)
    # A flung wheel never more than doubles the zoom in one event.
    assert result["flung"] == 2
    assert result["writes"] == 4


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_drag_moves_the_map_once_a_frame_and_asks_for_detail_on_release():
    result = _run("""
      const workspace={clampPan:options=>options.pan};
      const geometry={geoRectInLayout:()=>({width:700,height:350})};
      const frames=[];let scheduled=0;
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapWorkspace:workspace,mapGeometry:geometry,
        requestAnimationFrame:callback=>frames.push(callback),
        scheduleAutoMapDetail:()=>scheduled++,
        currentMapCanMeasure:()=>true});
      controller.init();
      const down=[...viewport.listeners.get('mousedown')][0];
      const move=[...windowTarget.listeners.get('mousemove')][0];
      const up=[...windowTarget.listeners.get('mouseup')][0];
      const hover=[...image.listeners.get('mousemove')][0];
      down({button:0,target:{closest:()=>null},clientX:100,clientY:100,preventDefault(){}});
      coords.textContent='before';
      for (const x of [104,112,130]) { move({clientX:x,clientY:100}); hover({clientX:x,clientY:100}); }
      const during={frames:frames.length,dragged:state.mapWasDragged,
        transform:stage.style.transform||'',scheduled,readout:coords.textContent};
      frames.shift()();
      const framed={transform:stage.style.transform,scheduled};
      move({clientX:150,clientY:90});
      // Released before that move's frame came round: it still lands.
      up();
      process.stdout.write(JSON.stringify({during,framed,
        released:{transform:stage.style.transform,scheduled,panning:state.isPanning}}));
    """)
    assert result["during"] == {
        "frames": 1, "dragged": True, "transform": "", "scheduled": 0,
        "readout": "before",
    }
    assert result["framed"] == {"transform": "translate(30px, 0px) scale(1)", "scheduled": 0}
    assert result["released"] == {
        "transform": "translate(50px, -10px) scale(1)", "scheduled": 1, "panning": False,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_map_click_routes_measurement_before_inspection_and_preserves_tools():
    result = _run("""
      const calls=[];
      const geometry={geoRectForImage:()=>({}),
        pointToLatLon:()=>({lat:12,lon:-34})};
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapGeometry:geometry,currentMapCanMeasure:()=>true,
        addMapMeasurePoint:point=>calls.push(['measure',point]),
        setRegionLensArmed:value=>calls.push(['region-arm',value]),
        setClimateExplainArmed:value=>calls.push(['climate-arm',value]),
        loadRegionAt:(lat,lon)=>calls.push(['region',lat,lon]),
        inspectMapCell:(...args)=>calls.push(['inspect',...args]),
        mapEditor:()=>({activeTool:'view'})});controller.init();
      const click=[...image.listeners.get('click')][0];
      const dbl=[...image.listeners.get('dblclick')][0];
      const at=timeStamp=>({clientX:1,clientY:2,timeStamp});
      state.mapMeasureEnabled=true;click(at(1000));
      state.mapMeasureEnabled=false;state.regionLensArmed=true;click(at(1000));
      state.regionLensArmed=false;state.climateExplainArmed=true;click(at(1000));
      state.climateExplainArmed=false;state.activeLayer='natural_regions';
      state.mapCatalog.push({id:'natural_regions',available:true,layout:'world-map'});
      // A click only selects (owner, 19 Dec); a double-click opens.
      click(at(5000));calls.push(['selected',state.mapSelection]);dbl(at(5100));
      state.activeLayer='relief';click(at(9000));dbl(at(9100));
      // A press that panned opens nothing, nor does the double-click it ends.
      state.mapWasDragged=true;click(at(12000));dbl(at(12100));
      state.mapWasDragged=false;dbl(at(12300));
      // A tool that took the first click: the double-click opens nothing.
      state.climateExplainArmed=true;click(at(20000));state.climateExplainArmed=false;dbl(at(20100));
      process.stdout.write(JSON.stringify(calls));
    """)
    assert result == [
        ["measure", {"lat": 12, "lon": -34}],
        ["region-arm", False], ["region", 12, -34],
        ["climate-arm", False],
        ["inspect", 12, -34, {"explainClimate": True}],
        ["selected", {"lat": 12, "lon": -34, "mark": None}],
        ["inspect", 12, -34, {"openNaturalRegion": True}],
        ["inspect", 12, -34],
        ["climate-arm", False],
        ["inspect", 12, -34, {"explainClimate": True}],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_new_focus_request_cancels_the_old_image_callback():
    result = _run("""
      image.complete=false;image.naturalWidth=0;image.naturalHeight=0;
      const calls=[];
      const geometry={geoRectInLayout:()=>({width:800,height:400}),
        latLonToPoint:(_plate,lat,lon)=>({x:lon,y:lat})};
      const workspace={focusPoint:options=>{calls.push(['focus',options.point]);
        return {zoom:3,pan:{x:4,y:5}};},clampPan:()=>({x:4,y:5})};
      const controller=mapInteractions.create({document,window:windowTarget,state,
        elements,mapGeometry:geometry,mapWorkspace:workspace,
        switchTab:tab=>calls.push(['tab',tab]),
        selectMapView:layer=>{calls.push(['layer',layer]);state.activeLayer=layer;},
        inspectMapCell:(lat,lon)=>calls.push(['inspect',lat,lon])});
      controller.focusCoordinate(1,2,'relief');
      const stale=[...image.listeners.get('load')][0];
      controller.focusCoordinate(7,8,'relief');
      const current=[...image.listeners.get('load')][0];
      image.naturalWidth=100;image.naturalHeight=50;
      stale();current();
      process.stdout.write(JSON.stringify({calls,zoom:state.mapZoom,
        pan:state.mapPan,loadListeners:image.listeners.get('load').size}));
    """)
    assert ["focus", {"x": 2, "y": 1}] not in result["calls"]
    assert ["focus", {"x": 8, "y": 7}] in result["calls"]
    assert ["inspect", 7, 8] in result["calls"]
    assert result["zoom"] == 3
    assert result["pan"] == {"x": 4, "y": 5}
    assert result["loadListeners"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_requested_inspector_section_opens_only_after_the_map_focus_is_ready():
    result = _run("""
      image.complete=false;image.naturalWidth=0;image.naturalHeight=0;
      const calls=[];
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:{geoRectInLayout:()=>({width:800,height:400}),
          latLonToPoint:()=>({x:2,y:1})},
        mapWorkspace:{focusPoint:()=>{calls.push('focused');return {zoom:3,pan:{x:0,y:0}};}},
        inspectMapCell:(lat,lon,options)=>calls.push(['inspect',state.mapZoom,lat,lon,options])});
      controller.focusCoordinate(1,2,'relief',true,null,{focusSection:'cell-section-ground'});
      const before=calls.length;
      image.naturalWidth=100;image.naturalHeight=50;
      [...image.listeners.get('load')][0]();
      process.stdout.write(JSON.stringify({before,calls}));
    """)
    assert result == {"before": 0, "calls": ["focused", ["inspect", 3, 1, 2,
        {"focusSection": "cell-section-ground"}]]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dismissing_a_place_cancels_its_pending_focus_without_removing_map_labels():
    result = _run("""
      image.complete=false; image.naturalWidth=0;
      const calls=[],status=control('map-focus-status'),label=control('map-focus-label');
      document.getElementById=id=>id==='map-focus-status'?status:
        id==='map-focus-label'?label:null;
      let marker=null;
      const ordinary={};
      pointOverlay.querySelector=selector=>selector==='.map-focus-marker'?marker:ordinary;
      pointOverlay.insertAdjacentHTML=()=>{marker={remove:()=>{marker=null;}};};
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:{geoRectInLayout:()=>({width:800,height:400}),
          latLonToPoint:()=>({x:2,y:1})},
        mapWorkspace:{focusPoint:()=>{calls.push('focused');return {zoom:3,pan:{x:0,y:0}};}},
        inspectMapCell:()=>calls.push('inspected')});
      controller.focusCoordinate(1,2,'relief',true,{label:'Town'});
      const stale=[...image.listeners.get('load')][0];
      controller.showFocusMarker({latitude:1,longitude:2,label:'Town'});
      const before={hidden:status.hidden,label:label.textContent,marker:Boolean(marker)};
      controller.clearFocusMarker();
      image.naturalWidth=100; stale();
      process.stdout.write(JSON.stringify({before,calls,marker:Boolean(marker),
        hidden:status.hidden,ordinaryStillVisible:!pointOverlay.classes.has('hidden'),
        remainingLoads:image.listeners.get('load').size,zoom:state.mapZoom}));
    """)
    assert result == {
        "before": {"hidden": False, "label": "Town", "marker": True},
        "calls": [], "marker": False, "hidden": True,
        "ordinaryStillVisible": True, "remainingLoads": 0, "zoom": 1,
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-inspection', 'mapInteractionsDomain', [
        ('setupPanZoom', 'init', []),
        ('clampPan', 'clampPan', ['world-a', {'force': True}, 2]),
        ('updateMapTransform', 'updateTransform', ['world-a', {'force': True}, 2]),
        ('focusWorldMapCoordinate', 'focusCoordinate', ['world-a', {'force': True}, 2]),
        ('renderMapInteractionPoints', 'renderMapInteractionPoints', ['sample-view']),
    ])
    assert_app_commands('world-maps', 'mapInteractionsDomain', [
        ('currentMapView', 'currentMapView', ['world-a', {'force': True}, 2]),
        ('currentMapIsInspectable', 'currentMapIsInspectable', ['world-a', {'force': True}, 2]),
        ('currentGeoFrame', 'currentGeoFrame', ['world-a', {'force': True}, 2]),
        ('currentGeoRect', 'currentGeoRect', ['world-a', {'force': True}, 2]),
        ('mapEventTargetsInterface', 'mapEventTargetsInterface', ['world-a', {'force': True}, 2]),
    ])


@pytest.mark.skipif(not NODE, reason="node is required")
def test_zoom_before_first_loaded_image_resize_survives_opening_and_closing_dock():
    result = _run("""
      let resize;
      class ResizeObserver {constructor(handler){resize=handler;} observe(){} disconnect(){}}
      const geometry=require(MAP_GEOMETRY);
      const workspace=require(MAP_GEOMETRY.replace('map-geometry','map-workspace'));
      image.offsetParent=stage;
      Object.assign(image,{offsetLeft:0,offsetTop:0,offsetWidth:800,offsetHeight:400,naturalWidth:0});
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:geometry,mapWorkspace:workspace,ResizeObserver});
      controller.init();
      resize(); // The element has its final size before the image decodes.
      image.naturalWidth=100;
      for (const click of zoomIn.listeners.get('click')) click();
      stage.clientWidth=image.offsetWidth=500;
      resize();
      const docked=state.mapZoom;
      stage.clientWidth=image.offsetWidth=800;
      resize();
      process.stdout.write(JSON.stringify({docked,restored:state.mapZoom}));
    """)
    assert result == {"docked": 2, "restored": 1.25}


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize("initial_width", [0, 100], ids=["empty", "other-projection"])
def test_docking_uses_the_loaded_plate_even_when_the_image_box_did_not_resize(initial_width):
    result = _run("image.naturalWidth=" + str(initial_width) + ";" + """
      let resize;
      class ResizeObserver {constructor(handler){resize=handler;} observe(){} disconnect(){}}
      const geometry=require(MAP_GEOMETRY);
      image.offsetParent=stage;
      Object.assign(image,{offsetLeft:0,offsetTop:0,offsetWidth:800,offsetHeight:400});
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:geometry,mapWorkspace:require(MAP_GEOMETRY.replace("map-geometry","map-workspace")),ResizeObserver});
      controller.init();
      resize();
      // A different aspect ratio fits a narrower plate in the same CSS box.
      image.naturalWidth=75;
      for (const handler of image.listeners.get('load')) handler();
      state.mapZoom=3;
      state.mapPan={x:-180,y:60};
      controller.updateTransform();
      const before=controller.captureCamera();
      stage.clientWidth=image.offsetWidth=400;
      resize();
      process.stdout.write(JSON.stringify({before,after:controller.captureCamera()}));
    """)
    for axis in ('x', 'y'):
        assert result['after'][axis] == pytest.approx(result['before'][axis])
    assert result['after']['zoom'] == pytest.approx(4.5)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_first_dock_after_image_load_preserves_zoom_when_initial_resize_had_no_picture():
    result = _run("""
      let resize;
      class ResizeObserver {constructor(handler){resize=handler;} observe(){} disconnect(){}}
      const geometry=require(MAP_GEOMETRY);
      const workspace=require(MAP_GEOMETRY.replace('map-geometry','map-workspace'));
      Object.assign(image,{offsetParent:stage,offsetLeft:0,offsetTop:0,offsetWidth:1000,
        offsetHeight:600,naturalWidth:0,naturalHeight:0,complete:false});
      Object.assign(stage,{clientWidth:1000,clientHeight:600});
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,
        mapGeometry:geometry,mapWorkspace:workspace,ResizeObserver});
      controller.init();
      resize();
      Object.assign(image,{naturalWidth:100,naturalHeight:50,complete:true});
      for (const load of image.listeners.get('load')) load();
      state.mapZoom=1.5;
      controller.updateTransform();
      stage.clientWidth=image.offsetWidth=600;
      resize();
      const docked=controller.captureCamera();
      stage.clientWidth=image.offsetWidth=1000;
      resize();
      process.stdout.write(JSON.stringify([docked,controller.captureCamera()]));
    """)
    assert result == [{"zoom": 2.5, "x": .5, "y": .5}, {"zoom": 1.5, "x": .5, "y": .5}]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_measurement_survives_the_resize_that_docks_its_panel():
    result = _run("""
      let resize;
      class ResizeObserver {constructor(handler){resize=handler;} observe(){} disconnect(){}}
      const controller=mapInteractions.create({document,window:windowTarget,state,elements,ResizeObserver});
      controller.init();
      state.mapMeasureEnabled=true;
      coords.textContent='Start measuring';
      resize();
      const measuring=coords.textContent;
      state.mapMeasureEnabled=false;
      resize();
      process.stdout.write(JSON.stringify([measuring,coords.textContent]));
    """)
    assert result == ["Start measuring", "Hover for coordinates"]
