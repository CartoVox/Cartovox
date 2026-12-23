"""Executable contracts for the import viewer: zoom geometry and hand tracing."""

from app_composition_probe import run_app_section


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
    viewer = (WEB / "import-viewer.js").as_posix()
    workshop = (WEB / "import-workshop.js").as_posix()
    source = textwrap.dedent(f"""
      const viewerModule=require({json.dumps(viewer)});
      const workshopModule=require({json.dumps(workshop)});
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def test_fit_and_zoom_keep_the_point_under_the_cursor_fixed():
    result = _run("""
      const fit=viewerModule.fitView(800,500,2000,1000);
      const zoomed=viewerModule.zoomAt(fit,2,300,200);
      const before=viewerModule.screenToImage(fit,300,200);
      const after=viewerModule.screenToImage(zoomed,300,200);
      const capped=viewerModule.zoomAt({zoom:39,x:0,y:0},10,0,0);
      const floor=viewerModule.zoomAt({zoom:0.06,x:0,y:0},0.01,0,0);
      const round=viewerModule.imageToScreen(fit,...viewerModule.screenToImage(fit,123,45));
      process.stdout.write(JSON.stringify({fit,zoomed,before,after,capped:capped.zoom,
        floor:floor.zoom,round}));
    """)
    assert result["fit"]["zoom"] == 0.4
    assert result["fit"]["y"] == 50 and result["fit"]["x"] == 0
    assert result["zoomed"]["zoom"] == 0.8
    assert result["before"] == pytest.approx(result["after"])
    assert result["capped"] == 40 and result["floor"] == 0.05
    assert result["round"] == pytest.approx([123, 45])


def test_land_outlines_paint_land_and_water_outlines_cut_holes():
    result = _run("""
      const polygons=[
        {kind:'water',points:[[4,4],[8,4],[8,8],[4,8]]},   // drawn first on purpose
        {kind:'land',points:[[2,2],[12,2],[12,12],[2,12]]},
        {kind:'land',points:[[14,1],[19,1],[19,3],[14,3]]}];
      const mask=viewerModule.rasterizeLandMask(polygons,20,14);
      const at=(x,y)=>mask[y*20+x];
      const size=viewerModule.maskSize(9000,4500);
      const half=viewerModule.rasterizeLandMask(polygons,10,7,0.5);
      process.stdout.write(JSON.stringify({
        inside:at(3,3),hole:at(5,5),outside:at(0,0),island:at(16,2),
        summary:viewerModule.maskSummary(mask),counts:viewerModule.polygonCounts(polygons),
        size,halfInside:half[1*10+1],halfHole:half[2*10+2],length:mask.length}));
    """)
    assert result["inside"] == 255 and result["island"] == 255
    assert result["hole"] == 0 and result["outside"] == 0
    assert result["counts"] == {"land": 2, "water": 1}
    assert result["length"] == 280
    # 10x10 square minus a 4x4 hole plus a 5x2 island = 94 land cells of 280.
    assert result["summary"]["land_share"] == pytest.approx(94 / 280)
    assert result["size"] == {"width": 4096, "height": 2048,
                              "scale": pytest.approx(4096 / 9000)}
    assert result["halfInside"] == 255 and result["halfHole"] == 0


def test_a_trace_replaces_the_upload_with_a_land_water_mask_and_can_be_discarded():
    result = _run("""
      const calls=[];const opened=[];
      const nodes={};const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',
        disabled:false,title:'',classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        querySelector:()=>null,addEventListener(){},removeEventListener(){}});
      const document={getElementById:node};
      const state={terrainImportUpload:{name:'coast.jpg',size:3,data_url:'data:image/jpeg;base64,AAA',
        interpretation:{confirmed:true}},settingsValues:{}};
      const viewer={open(options){opened.push({mode:options.mode,source:options.sourceDataUrl,
        polygons:options.polygons,preview:options.previewDataUrl});return true;}};
      const controller=workshopModule.create({document,state,viewer,
        fetch:async(url,options)=>{calls.push(JSON.parse(options.body));
          return {ok:true,json:async()=>({using_kind:'land-water',preview_data_url:'data:preview',
            detected:{kind:'land-water',confidence:1},after:{land_share:.3,landmasses:1}})};}});
      controller.openViewer('inspect');
      const applied=await controller.applyTrace({data_url:'data:image/png;base64,MASK',width:64,height:32,
        counts:{land:2,water:1},land_share:.31,
        polygons:[{kind:'land',points:[[1,1],[5,1],[5,5]]}]});
      await new Promise(resolve=>setTimeout(resolve,0));
      const traced=JSON.parse(JSON.stringify(state.terrainImportUpload));
      controller.openViewer('trace');
      const html=nodes['import-workshop'].innerHTML;
      const discarded=controller.discardTrace();
      await new Promise(resolve=>setTimeout(resolve,0));
      process.stdout.write(JSON.stringify({applied,traced,original:state.terrainImportOriginal,
        trace:state.terrainImportTrace,discarded,restored:state.terrainImportUpload,calls,opened,
        html:html.includes('Hand-traced coastline in use')&&html.includes('Edit the trace')}));
    """)
    assert result["applied"] is True
    assert result["traced"]["name"] == "coast-traced.png"
    assert result["traced"]["data_url"] == "data:image/png;base64,MASK"
    assert result["traced"]["traced"] == {
        "land_outlines": 2, "water_outlines": 1, "width": 64, "height": 32,
        "source": "coast.jpg"}
    assert result["traced"]["interpretation"]["kind"] == "land-water"
    assert result["traced"]["interpretation"]["confirmed"] is False
    assert result["html"] is True
    # The traced mask is read as a plain land/water mask without despeckling.
    assert result["calls"][0]["kind"] == "land-water"
    assert result["calls"][0]["operations"] == []
    assert result["calls"][0]["data_url"] == "data:image/png;base64,MASK"
    assert result["opened"][0] == {
        "mode": "inspect", "source": "data:image/jpeg;base64,AAA",
        "polygons": [], "preview": ""}
    assert result["opened"][1]["mode"] == "trace"
    assert result["opened"][1]["source"] == "data:image/jpeg;base64,AAA"
    assert result["opened"][1]["polygons"][0]["kind"] == "land"
    assert result["discarded"] is True
    assert result["restored"]["name"] == "coast.jpg"
    assert result["restored"]["data_url"] == "data:image/jpeg;base64,AAA"
    assert "traced" not in result["restored"]
    assert result["calls"][1]["kind"] == ""
    assert result["calls"][1]["operations"] == [{"op": "despeckle", "min_cells": 8}]


def test_pan_pauses_the_outline_being_traced_instead_of_closing_it():
    # Testers chose Land, traced a stretch of coast, chose Pan to reach a
    # hidden section, and found the outline closed behind them with a
    # straight edge back to its start. Pan now pauses the outline; choosing
    # Land again continues it, and only a change of kind closes it.
    result = _run("""
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this.width=400;this.height=200;setTimeout(()=>this.onload?.(),0);}}
      const viewer=viewerModule.create({document,Image,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1}});
      await viewer.open({mode:'trace',sourceDataUrl:'data:image/png;base64,AAA',name:'coast.png'});
      const stage=node('import-viewer-stage');
      const click=(id)=>node(id).listeners.click();
      const down=(x,y,button=0)=>stage.listeners.pointerdown({clientX:x,clientY:y,button,preventDefault(){}});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      const status=()=>node('import-viewer-status').textContent;
      // Three corners of a land outline, then Pan to move the map.
      down(100,100);up();down(200,100);up();down(200,200);up();
      const before=viewer.state.active.points.length;
      click('import-viewer-tool-pan');
      const pausedStatus=status();
      const viewBefore={...viewer.state.view};
      down(300,300);move(340,320);up();
      const panned=[viewer.state.view.x-viewBefore.x,viewer.state.view.y-viewBefore.y];
      const stillActive=viewer.state.active?.points.length;
      // Land again: the same outline continues, and closes on its first point.
      click('import-viewer-tool-land');
      down(100,200);up();
      const continued=viewer.state.active?.points.length;
      // The first point now sits 40x20 further along the screen with the map.
      down(140,120);up();
      const polygons=viewer.state.polygons.map(p=>({kind:p.kind,points:p.points.length}));
      // A change of kind still closes the outline in progress.
      down(50,50);up();down(60,50);up();down(60,60);up();
      click('import-viewer-tool-water');
      const afterWater={polygons:viewer.state.polygons.length,active:viewer.state.active,
        tool:viewer.state.tool};
      process.stdout.write(JSON.stringify({before,pausedStatus,panned,stillActive,continued,
        polygons,afterWater}));
    """)
    assert result["before"] == 3
    assert "choose Land to continue" in result["pausedStatus"]
    assert result["panned"] == [40, 20]
    assert result["stillActive"] == 3
    assert result["continued"] == 4
    assert result["polygons"] == [{"kind": "land", "points": 4}]
    assert result["afterWater"] == {"polygons": 2, "active": None, "tool": "water"}


def test_outlines_close_where_they_started_and_can_be_selected_deleted_and_redone():
    # The blank canvas's outline tool has a Close button, a first-point
    # target, selection and Delete, and Redo; the trace viewer now has the
    # same, so several lands can be drawn and corrected one at a time.
    result = _run("""
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        hidden:false,listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this.width=400;this.height=200;setTimeout(()=>this.onload?.(),0);}}
      const viewer=viewerModule.create({document,Image,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1}});
      await viewer.open({mode:'trace',sourceDataUrl:'data:image/png;base64,AAA',name:'coast.png'});
      const stage=node('import-viewer-stage');
      const click=(id)=>node(id).listeners.click();
      const key=(k,extra={})=>node('doc').listeners.keydown({key:k,target:{tagName:'DIV'},preventDefault(){},...extra});
      const down=(x,y,button=0)=>stage.listeners.pointerdown({clientX:x,clientY:y,button,preventDefault(){}});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      const status=()=>node('import-viewer-status').textContent;
      // 1. A freehand stroke that returns to its start closes on release.
      down(100,100);move(160,100);move(220,140);move(160,190);move(100,150);move(103,102);up();
      const freehand={polygons:viewer.state.polygons.length,active:viewer.state.active,
        points:viewer.state.polygons[0]?.points.length};
      // A short wiggle around the start does not.
      down(300,300);move(304,300);move(306,303);move(301,301);up();
      const wiggle={polygons:viewer.state.polygons.length,active:viewer.state.active?.points.length};
      key('Escape');
      // 2. The Close outline button closes a clicked outline; the first
      //    point lights up when the pointer can close it.
      const closeButton=node('import-viewer-close-outline');
      down(400,100);up();down(460,100);up();
      const closeDisabledEarly=closeButton.disabled;
      down(460,160);up();
      move(600,300);const farHover=viewer.state.hover&&status();
      move(402,101);const nearHover=Boolean(viewer.state.hover);
      const closeEnabled=!closeButton.disabled;
      click('import-viewer-close-outline');
      const closed={polygons:viewer.state.polygons.length,badge:node('import-viewer-outline-count').textContent};
      // 3. Pan: a plain click selects the outline under it; Delete removes it; Redo brings it back.
      key('p');
      const tool=viewer.state.tool;
      down(430,120);up();
      const selected={index:viewer.state.selected,status:status(),
        deleteEnabled:!node('import-viewer-delete').disabled};
      down(700,400);move(720,420);up();
      const dragKeepsSelection=viewer.state.selected;
      key('Delete');
      const afterDelete={polygons:viewer.state.polygons.length,selected:viewer.state.selected,
        redoEnabled:!node('import-viewer-redo').disabled};
      key('z',{ctrlKey:true});
      const afterUndo={polygons:viewer.state.polygons.length,redoEnabled:!node('import-viewer-redo').disabled};
      key('z',{ctrlKey:true,shiftKey:true});
      const afterRedo=viewer.state.polygons.length;
      down(700,400);up();
      const clickedOpenMap=viewer.state.selected;
      key('l');
      process.stdout.write(JSON.stringify({freehand,wiggle,closeDisabledEarly,farHover,nearHover,
        closeEnabled,closed,tool,selected,dragKeepsSelection,afterDelete,afterUndo,afterRedo,clickedOpenMap,
        landAgain:viewer.state.tool}));
    """)
    assert result["freehand"]["polygons"] == 1 and result["freehand"]["active"] is None
    assert result["freehand"]["points"] >= 5
    assert result["wiggle"] == {"polygons": 1, "active": 4}
    assert result["closeDisabledEarly"] is True
    assert result["closeEnabled"] is True and result["nearHover"] is True
    assert "Close outline" in result["farHover"]
    assert result["closed"] == {"polygons": 2, "badge": "2"}
    assert result["tool"] == "pan"
    assert result["selected"]["index"] == 1 and result["selected"]["deleteEnabled"] is True
    assert "Land outline 2 selected" in result["selected"]["status"]
    assert result["dragKeepsSelection"] == 1
    assert result["afterDelete"] == {"polygons": 1, "selected": -1, "redoEnabled": False}
    assert result["afterUndo"] == {"polygons": 2, "redoEnabled": True}
    assert result["afterRedo"] == 1
    assert result["clickedOpenMap"] == -1
    assert result["landAgain"] == "land"


def test_auto_trace_turns_the_coastline_mask_into_land_and_water_outlines():
    # A continent with a lake and an island in the lake: three rings, with
    # kinds read from their turning direction, and a raster round trip that
    # lands within a pixel of the mask it came from.
    result = _run("""
      const w=120,h=80;const mask=new Uint8Array(w*h);
      const inside=(x,y,cx,cy,rx,ry)=>((x-cx)/rx)**2+((y-cy)/ry)**2<=1;
      for(let y=0;y<h;y++)for(let x=0;x<w;x++){
        const land=inside(x+.5,y+.5,60,40,48,30)&&!inside(x+.5,y+.5,60,40,18,12)||inside(x+.5,y+.5,60,40,5,4);
        mask[y*w+x]=land?1:0;}
      const polygons=viewerModule.traceMask(mask,w,h,{tolerance:0.8,minArea:4});
      const back=viewerModule.rasterizeLandMask(polygons,w,h,1);
      let agree=0,landCells=0;for(let i=0;i<mask.length;i++){if(mask[i])landCells++;if((back[i]>0)===(mask[i]>0))agree++;}
      // A single-pixel speck is dropped as noise.
      const speck=new Uint8Array(w*h);speck[40*w+60]=1;
      process.stdout.write(JSON.stringify({kinds:polygons.map(p=>p.kind),
        points:polygons.map(p=>p.points.length),agreement:agree/mask.length,landCells,
        speck:viewerModule.traceMask(speck,w,h).length,
        empty:viewerModule.traceMask(new Uint8Array(w*h),w,h).length}));
    """)
    assert result["kinds"] == ["land", "water", "land"]
    assert all(6 <= count <= 200 for count in result["points"]), result["points"]
    assert result["agreement"] > 0.985
    assert result["speck"] == 0 and result["empty"] == 0


def test_the_edit_tool_reshapes_moves_and_auto_traces_outlines():
    result = _run("""
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        hidden:false,listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this.width=value.includes('mask')?40:400;this.height=value.includes('mask')?20:200;
        setTimeout(()=>this.onload?.(),0);}}
      // The scratch canvas hands back a mask: a 20x10 block of land in a 40x20 mask.
      const createCanvas=()=>({width:0,height:0,getContext:()=>({imageSmoothingEnabled:true,drawImage(){},
        getImageData(x,y,w,h){const data=new Uint8ClampedArray(w*h*4);
          for(let j=0;j<h;j++)for(let i=0;i<w;i++){const land=i>=10&&i<30&&j>=5&&j<15;data[(j*w+i)*4]=land?255:0;data[(j*w+i)*4+3]=255;}
          return {data};}})});
      const viewer=viewerModule.create({document,Image,createCanvas,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1}});
      await viewer.open({mode:'trace',sourceDataUrl:'data:image/png;base64,AAA',name:'coast.png',
        landMaskDataUrl:'data:image/png;base64,mask'});
      const autoEnabled=!node('import-viewer-auto-trace').disabled;
      await viewer.autoTrace();
      const traced={polygons:viewer.state.polygons.map(p=>({kind:p.kind,points:p.points.length})),
        tool:viewer.state.tool,status:node('import-viewer-status').textContent,
        bounds:(()=>{const pts=viewer.state.polygons[0].points;const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
          return [Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)];})()};
      viewer.undo();
      const undone=viewer.state.polygons.length;
      // A square outline to edit: image (100,40)-(200,40)-(200,120)-(100,120).
      const stage=node('import-viewer-stage');
      const key=(k,extra={})=>node('doc').listeners.keydown({key:k,target:{tagName:'DIV'},preventDefault(){},...extra});
      const down=(x,y,button=0)=>stage.listeners.pointerdown({clientX:x,clientY:y,button,preventDefault(){}});
      const move=(x,y)=>stage.listeners.pointermove({clientX:x,clientY:y});
      const up=()=>stage.listeners.pointerup({});
      const toScreen=(x,y)=>viewerModule.imageToScreen(viewer.state.view,x,y);
      key('l');
      for(const [x,y] of [[100,40],[200,40],[200,120],[100,120]]){const [sx,sy]=toScreen(x,y);down(sx,sy);up();}
      key('Enter');
      key('e');
      const [cx,cy]=toScreen(150,80);
      down(cx,cy);up();
      const selected={index:viewer.state.selected,status:node('import-viewer-status').textContent};
      // Drag the top-right corner 20 image px right and 10 up.
      let [sx,sy]=toScreen(200,40);down(sx,sy);move(sx+10,sy);
      const [tx,ty]=toScreen(220,30);move(tx,ty);up();
      const corner=viewer.state.polygons[0].points[1];
      // Pull a new point from the midpoint of the bottom edge.
      [sx,sy]=toScreen(150,120);down(sx,sy);const [mx,my]=toScreen(150,140);move(mx,my);up();
      const inserted={count:viewer.state.polygons[0].points.length,point:viewer.state.polygons[0].points[3]};
      // Double-click that point to remove it again.
      stage.listeners.dblclick({clientX:mx,clientY:my,preventDefault(){}});
      const removed=viewer.state.polygons[0].points.length;
      // Drag inside to move the whole outline 30 image px right.
      const [ix,iy]=toScreen(150,80);down(ix,iy);move(ix+5,iy);const [jx,jy]=toScreen(180,80);move(jx,jy);up();
      const moved=viewer.state.polygons[0].points[0];
      // Undo steps back through the move, the removal, the insertion and the corner drag.
      key('z',{ctrlKey:true});key('z',{ctrlKey:true});key('z',{ctrlKey:true});key('z',{ctrlKey:true});
      const restored=viewer.state.polygons[0].points;
      // Clicking open map deselects and pans.
      const [ox,oy]=toScreen(20,20);down(ox,oy);move(ox+30,oy+10);up();
      process.stdout.write(JSON.stringify({autoEnabled,traced,undone,selected,corner,inserted,removed,moved,restored,
        deselected:viewer.state.selected}));
    """)
    assert result["autoEnabled"] is True
    assert result["traced"]["polygons"] == [{"kind": "land", "points": 4}]
    assert result["traced"]["tool"] == "edit"
    assert "Auto-traced 1 land and 0 water outline" in result["traced"]["status"]
    # The 20x10 block at mask (10..30, 5..15) lands at source (100..300, 50..150).
    assert result["traced"]["bounds"] == pytest.approx([100, 50, 300, 150], abs=6)
    assert result["undone"] == 0
    assert result["selected"]["index"] == 0 and "drag a point" in result["selected"]["status"]
    assert result["corner"] == pytest.approx([220, 30], abs=0.5)
    assert result["inserted"]["count"] == 5 and result["inserted"]["point"] == pytest.approx([150, 140], abs=0.5)
    assert result["removed"] == 4
    assert result["moved"] == pytest.approx([130, 40], abs=0.5)
    assert result["restored"] == [[100, 40], [200, 40], [200, 120], [100, 120]]
    assert result["deselected"] == -1


def test_clear_and_delete_outline_buttons_ask_first():
    result = _run("""
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        hidden:false,listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this.width=400;this.height=200;setTimeout(()=>this.onload?.(),0);}}
      const asked=[];let answer=false;
      const viewer=viewerModule.create({document,Image,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1},requestConfirmation:async options=>{asked.push(options.title);return answer;}});
      await viewer.open({mode:'trace',sourceDataUrl:'data:image/png;base64,AAA',name:'coast.png'});
      const stage=node('import-viewer-stage');
      const down=(x,y)=>stage.listeners.pointerdown({clientX:x,clientY:y,button:0,preventDefault(){}});
      const up=()=>stage.listeners.pointerup({});
      down(100,100);up();down(200,100);up();down(200,200);up();viewer.closeActive();
      viewer.setTool('pan');down(150,130);up();
      node('import-viewer-delete').listeners.click();await new Promise(r=>setImmediate(r));
      node('import-viewer-clear').listeners.click();await new Promise(r=>setImmediate(r));
      const refused=viewer.state.polygons.length;
      answer=true;
      node('import-viewer-delete').listeners.click();await new Promise(r=>setImmediate(r));
      const deleted=viewer.state.polygons.length;
      process.stdout.write(JSON.stringify({asked,refused,deleted}));
    """)
    assert result["asked"] == ["Delete this land outline?", "Discard every outline?", "Delete this land outline?"]
    assert result["refused"] == 1 and result["deleted"] == 0


def test_viewer_loads_before_the_workshop_and_the_modal_exists():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="import-viewer.js"') < index.index('src="import-workshop.js"')
    for identifier in ("import-viewer", "import-viewer-stage", "import-viewer-canvas",
                       "import-viewer-tool-land", "import-viewer-tool-water",
                       "import-viewer-apply", "import-viewer-opacity"):
        assert f'id="{identifier}"' in index
    assert index.index('src="import-globe.js"') < index.index('src="import-workshop.js"')
    result = run_app_section('create-drawing', """
      let viewer,workshop;const calls=[];
      window.AtlasImportGlobe={create:()=>({})};
      window.AtlasImportViewer={create:options=>{viewer=options;return {draft:images=>{calls.push(images);return 'draft';}};}};
      window.AtlasImportWorkshop={create:options=>{workshop=options;return {};}};
      services.importViewerDomain=section.composeImportViewerDomain();section.composeImportWorkshopDomain();
      const value=workshop.viewer.draft(['height.png','water.png']);
      return {same:workshop.viewer===services.importViewerDomain,calls,value,shared:workshop.state===state && viewer.document===document};
    """)
    assert result == {'same': True, 'calls': [['height.png', 'water.png']], 'value': 'draft', 'shared': True}


def test_magnetic_tracing_follows_a_bent_edge_and_falls_back_on_blank_paper():
    result = _run("""
      const w=100,h=80,cost=new Float32Array(w*h).fill(16);
      // A bent coastline: the direct diagonal cuts across featureless land.
      for(let x=20;x<=70;x++)cost[20*w+x]=1;
      for(let y=20;y<=60;y++)cost[y*w+70]=1;
      const path=viewerModule.magneticPath({cost,width:w,height:h},[20,20],[70,60],w,h);
      const blank=viewerModule.magneticPath({cost:new Float32Array(w*h).fill(16),width:w,height:h},[20,20],[70,60],w,h);
      process.stdout.write(JSON.stringify({path,blank}));
    """)
    assert any(abs(x - 70) <= 2 and abs(y - 20) <= 2 for x, y in result["path"])
    assert result["path"][0] == [20, 20] and result["path"][-1] == [70, 60]
    assert result["blank"] == [[20, 20], [70, 60]]


def test_trace_keeps_archipelagos_above_the_old_limit_and_reports_removed_features():
    result = _run("""
      const w=240,h=120,mask=new Uint8Array(w*h);
      for(let y=4;y<116;y+=7)for(let x=4;x<236;x+=7)
        for(let dy=0;dy<3;dy++)for(let dx=0;dx<3;dx++)mask[(y+dy)*w+x+dx]=1;
      let fineReport,coarseReport,limitedReport;
      const fine=viewerModule.traceMask(mask,w,h,{tolerance:.25,minArea:1,onSummary:s=>fineReport=s});
      const coarse=viewerModule.traceMask(mask,w,h,{minArea:20,onSummary:s=>coarseReport=s});
      viewerModule.traceMask(mask,w,h,{minArea:1,maxPolygons:10,onSummary:s=>limitedReport=s});
      process.stdout.write(JSON.stringify({fine:fine.length,coarse:coarse.length,fineReport,coarseReport,limitedReport}));
    """)
    assert result["fine"] > 240
    assert result["fineReport"]["removed"] == 0
    assert result["coarse"] == 0 and result["coarseReport"]["removed"] == result["fine"]
    assert result["limitedReport"]["limited"] is True


def test_delayed_mosaic_trace_ignores_reset_and_older_results_and_allows_retry():
    result = _run("""
      const nodes={}; const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',
        classList:{add(){},remove(){},toggle(){},contains(){return false;}},querySelector:()=>null,
        addEventListener(){},removeEventListener(){}});
      const upload=()=>({name:'combined.png',data_url:'data:source',mosaic:{gaps:'unknown'}});
      const state={terrainImportUpload:upload()}; const pending=[];
      const controller=workshopModule.create({document:{getElementById:node},state,
        fetch:async(url,options)=>url.endsWith('/mosaic')
          ? await new Promise(resolve=>pending.push(resolve))
          : {ok:false,json:async()=>({error:'offline'})}});
      const trace={data_url:'data:mask',counts:{land:1},polygons:[],width:20,height:10};
      const response=(value,ok=true)=>({ok,json:async()=>({data_url:value,error:'failed'})});
      const reset=controller.applyTrace(trace);state.terrainImportUpload=null;
      pending.shift()(response('stale'));const resetResult=await reset;
      const resetClean=!state.terrainImportOriginal&&!state.terrainImportTrace;
      state.terrainImportUpload=upload();
      const older=controller.applyTrace(trace),latest=controller.applyTrace(trace);
      const old=pending.shift(),fresh=pending.shift();fresh(response('latest'));
      const latestResult=await latest;old(response('older'));const olderResult=await older;
      const latestData=state.terrainImportUpload.data_url;
      state.terrainImportUpload=upload();state.terrainImportOriginal=null;state.terrainImportTrace=null;
      const failure=controller.applyTrace(trace);pending.shift()(response('',false));
      let failed=false;try{await failure;}catch(_){failed=true;}
      const cleanAfterFailure=!state.terrainImportOriginal&&!state.terrainImportTrace;
      let active=true;const edited=controller.applyTrace(trace,{isCurrent:()=>active});active=false;
      pending.shift()(response('edited'));const editedResult=await edited;
      const retry=controller.applyTrace(trace);pending.shift()(response('retry'));const retried=await retry;
      process.stdout.write(JSON.stringify({resetResult,resetClean,latestResult,olderResult,latestData,
        failed,cleanAfterFailure,editedResult,retried,final:state.terrainImportUpload.data_url}));
    """)
    assert result == {'resetResult': False, 'resetClean': True, 'latestResult': True,
                      'olderResult': False, 'latestData': 'latest', 'failed': True,
                      'cleanAfterFailure': True, 'editedResult': False,
                      'retried': True, 'final': 'retry'}


def test_viewer_apply_waits_rejects_duplicates_and_discards_edited_or_reopened_results():
    result = _run("""
      const nodes={};const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,
        style:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},setAttribute(){},
        getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(){},removeEventListener(){},getContext(){return new Proxy({},{get:()=>()=>{}});}});
      class Image{set src(value){this.width=40;this.height=20;queueMicrotask(()=>this.onload?.());}}
      const createCanvas=()=>({getContext:()=>({createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),
        drawImage(){},getImageData:(x,y,w,h)=>({data:new Uint8ClampedArray(w*h*4)}),
        putImageData(){}}),toDataURL:()=> 'data:mask'});
      const pending=[];
      const callback=(_result,lifecycle)=>new Promise((resolve,reject)=>pending.push({resolve,reject,lifecycle}));
      const viewer=viewerModule.create({document:{getElementById:node},Image,createCanvas,
        requestAnimationFrame:cb=>{cb();return 0;},window:{devicePixelRatio:1}});
      const open=()=>viewer.open({mode:'trace',sourceDataUrl:'data:source',name:'map',onTrace:callback});
      const polygon=()=>({kind:'land',points:[[1,1],[20,1],[20,10]]});
      await open();viewer.state.polygons=[polygon()];
      const first=viewer.applyTrace();const duplicate=await viewer.applyTrace();
      viewer.state.polygons[0].points[0]=[2,2];const old=pending.shift();
      const editedCurrent=old.lifecycle.isCurrent();old.resolve(true);const edited=await first;
      const second=viewer.applyTrace();const stale=pending.shift();await open();
      const reopenedCurrent=stale.lifecycle.isCurrent();stale.resolve(true);const reopened=await second;
      viewer.state.polygons=[polygon()];const failure=viewer.applyTrace();pending.shift().reject(new Error('retry me'));
      const failed=await failure;const failureStatus=node('import-viewer-status').textContent;
      const retry=viewer.applyTrace();pending.shift().resolve(true);const retried=await retry;
      viewer.state.mode='inspect';viewer.state.regionSize={width:20,height:10};
      const mask=new Uint8Array(200);for(let y=2;y<8;y++)for(let x=3;x<16;x++)mask[y*20+x]=1;
      viewer.state.regionFix={steps:1,swapped:1,mask};
      const regions=viewer.applyRegions();const regionPending=pending.shift();
      mask[4*20+5]=0;const regionCurrent=regionPending.lifecycle.isCurrent();
      regionPending.resolve(true);const changedRegions=await regions;
      process.stdout.write(JSON.stringify({duplicate,editedCurrent,edited,reopenedCurrent,reopened,
        failed,failureStatus,retried,regionCurrent,changedRegions,pending:pending.length}));
    """)
    assert result['duplicate'] is False
    assert result['editedCurrent'] is False and result['edited'] is False
    assert result['reopenedCurrent'] is False and result['reopened'] is False
    assert result['failed'] is False and result['retried'] is True
    assert 'retry me' in result['failureStatus']
    assert result['regionCurrent'] is False and result['changedRegions'] is False
    assert result['pending'] == 0


def test_closing_a_trace_whose_draft_cannot_be_saved_asks_and_still_closes():
    # A tester's local service stopped answering mid-trace: every draft save
    # failed with "Failed to fetch", and the window's X waited on that save,
    # so the trace window would not close and the map could not be built.
    # Closing now asks once -- save a draft file, close without one, or stay
    # -- and a draft file already saved for this trace closes straight away.
    result = _run("""
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        hidden:false,listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this.width=400;this.height=200;setTimeout(()=>this.onload?.(),0);}}
      const asked=[];let answer=false;let kept=false;const downloads=[];
      const viewer=viewerModule.create({document,Image,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1},
        requestConfirmation:async options=>{asked.push(options);return answer;}});
      viewer.setDraftStore({start(){},changed(){},identity:()=>({id:null,revision:0}),
        flush:async()=>kept,problem:()=>'CartoVox’s local service did not answer',
        download:()=>{downloads.push(1);kept=true;return true;}});
      const open=async()=>{await viewer.open({mode:'trace',sourceDataUrl:'data:image/png;base64,AAA',name:'coast.png'});
        return node('import-viewer').classList;};
      await open();
      const stayed=await viewer.close();const openAfterStay=viewer.state.open;
      answer='alternative';
      const closedWithout=await viewer.close();const openAfterAlt=viewer.state.open;
      await open();answer=true;
      const closedSaving=await viewer.close();const openAfterSave=viewer.state.open;
      // The trace is in a draft file now: closing does not ask again.
      await open();const before=asked.length;
      const closedKept=await viewer.close();
      process.stdout.write(JSON.stringify({stayed,openAfterStay,closedWithout,openAfterAlt,
        closedSaving,openAfterSave,downloads:downloads.length,closedKept,askedAgain:asked.length-before,
        question:asked[0]}));
    """)
    assert result["stayed"] is False and result["openAfterStay"] is True
    assert result["closedWithout"] is True and result["openAfterAlt"] is False
    assert result["closedSaving"] is True and result["openAfterSave"] is False
    assert result["downloads"] == 1
    assert result["closedKept"] is True and result["askedAgain"] == 0
    question = result["question"]
    assert question["confirmLabel"] == "Save draft file and close"
    assert question["alternativeLabel"] == "Close without a draft"
    assert "local service did not answer" in question["description"]
    assert "Load draft file" in question["description"]


def test_a_big_upload_is_drawn_from_its_working_image_and_the_tiles_on_screen():
    # IM-1 part B: a 16384x8192 upload is never loaded whole. The view draws
    # the 4096-pixel working image; zoomed in, it fetches only the tiles on
    # screen, at the level the zoom needs, and draws each where it belongs.
    result = _run("""
      const nodes={};const draws=[];const loads=[];
      const ctx=new Proxy({drawImage(image,x,y,w,h){draws.push({src:image.src,x,y,w,h});}},
        {get:(target,key)=>key in target?target[key]:()=>{}, set:()=>true});
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return ctx;}});
      const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
        removeEventListener(){}};
      class Image{set src(value){this._src=value;loads.push(value);
        if(value.includes('/working')){this.width=4096;this.height=2048;}
        else{this.width=512;this.height=512;}
        setTimeout(()=>this.onload?.(),0);} get src(){return this._src;}}
      const levels=[0,1,2,3,4,5].map(level=>({level,width:16384>>level,height:8192>>level,
        columns:Math.ceil((16384>>level)/512),rows:Math.ceil((8192>>level)/512)}));
      const record={tiled:true,key:'ab'.repeat(32),width:16384,height:8192,tile:512,base_level:0,
        levels,format:'jpg',working:{width:4096,height:2048,level:2,file:'working.jpg'}};
      const asked=[];
      const fetch=async(url)=>{asked.push(url);return {ok:true,json:async()=>record};};
      const viewer=viewerModule.create({document,Image,fetch,requestAnimationFrame:cb=>{cb();return 0;},
        window:{devicePixelRatio:1}});
      const opened=await viewer.open({mode:'inspect',name:'big.png',sourceUploadId:'c'.repeat(32),
        sourceDataUrl:'/api/uploads/'+'c'.repeat(32)+'/file'});
      const size=[viewer.state.sourceWidth,viewer.state.sourceHeight];
      const fitTiles=draws.filter(d=>d.src.includes('/tile')).length;
      // Zoom in on the centre until one screen pixel is one source pixel.
      const stage=node('import-viewer-stage');
      while(viewer.state.view.zoom<0.9)stage.listeners.wheel({deltaY:-1,clientX:400,clientY:250,preventDefault(){}});
      await new Promise(resolve=>setTimeout(resolve,20));
      stage.listeners.wheel({deltaY:-1,clientX:400,clientY:250,preventDefault(){}});
      const view={...viewer.state.view};
      const tiles=draws.filter(d=>d.src.includes('/tile'));
      const last=tiles.slice(-1)[0];
      process.stdout.write(JSON.stringify({opened,size,fitTiles,asked,
        wholeLoaded:loads.some(u=>u.endsWith('/file')),
        workingLoaded:loads.filter(u=>u.includes('/working')).length,
        tileLoads:loads.filter(u=>u.includes('/tile')),view,last}));
    """)
    assert result["opened"] is True
    assert result["asked"] == ["/api/import-workshop/picture?upload=" + "c" * 32]
    assert result["size"] == [16384, 8192]
    assert result["wholeLoaded"] is False and result["workingLoaded"] == 1
    assert result["fitTiles"] == 0
    loads = result["tileLoads"]
    zoom = result["view"]["zoom"]
    assert 0.9 <= zoom < 2
    # On the way in the coarser level 1 served; at about 1:1 the 800x500
    # screen needs a handful of level 0 tiles, and nothing else is fetched.
    assert {url.split("level=")[1].split("&")[0] for url in loads} <= {"0", "1"}
    finest = [url for url in loads if "level=0&" in url]
    assert 1 <= len(finest) <= 9 and len(loads) <= 24
    last, view = result["last"], result["view"]
    assert "level=0&" in last["src"]
    column = int(last["src"].split("column=")[1].split("&")[0])
    row = int(last["src"].split("row=")[1])
    assert last["x"] == pytest.approx(view["x"] + column * 512 * zoom)
    assert last["y"] == pytest.approx(view["y"] + row * 512 * zoom)
    assert last["w"] == pytest.approx(512 * zoom)


def test_a_framed_picture_is_traced_over_its_crop_not_the_whole_upload():
    # Since 956c1dcf5 a picture upload was traced over its stored file and
    # tiles even when the review had applied a crop frame, so the trace window
    # showed the uncropped map. The crop the review read (source_data_url) is
    # the picture to trace, as before; the whole upload is never asked for.
    upload_id = "d" * 32
    result = _run("""
      const UPLOAD=UPLOAD_ID;const CROP='data:image/png;base64,CROP';
      const opened=[];
      const nodes={};const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',
        disabled:false,title:'',classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        querySelector:()=>null,addEventListener(){},removeEventListener(){}});
      const framed=()=>({name:'framed.png',size:9,upload_id:UPLOAD,
        url:'/api/uploads/'+UPLOAD+'/file',source_data_url:CROP,
        preview_data_url:'data:preview',interpretation:{confirmed:true}});
      const state={terrainImportUpload:framed(),settingsValues:{}};
      const viewer={open(options){opened.push({mode:options.mode,upload:options.sourceUploadId,
        source:options.sourceDataUrl});return true;}};
      const labels=[];
      const controller=workshopModule.create({document:{getElementById:node},state,viewer,
        fetch:async(url,options)=>{const body=JSON.parse(options.body);
          if(url.endsWith('/labels'))labels.push(body);
          return {ok:true,json:async()=>({using_kind:'land-water',preview_data_url:'data:preview',
            available:true,labels:[],detected:{kind:'land-water',confidence:1},
            after:{land_share:.3,landmasses:1}})};}});
      controller.openViewer('trace');
      await controller.applyTrace({data_url:'data:image/png;base64,MASK',width:64,height:32,
        counts:{land:1,water:0},land_share:.3,polygons:[{kind:'land',points:[[1,1],[5,1],[5,5]]}]});
      await new Promise(resolve=>setTimeout(resolve,0));
      controller.openViewer('trace');
      await controller.readMapNames(null);

      // The viewer itself: given a crop read from an upload, it draws the
      // crop and asks for none of the upload's tiles.
      const asked=[];const loads=[];
      const ctx=new Proxy({},{get:()=>()=>{},set:()=>true});
      const vnodes={};const vnode=id=>vnodes[id]||(vnodes[id]={id,textContent:'',innerHTML:'',
        disabled:false,style:{},listeners:{},classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:800,height:500};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return ctx;}});
      class Image{set src(value){this._src=value;loads.push(value);
        if(value===CROP){this.width=300;this.height=200;}else{this.width=4096;this.height=2048;}
        setTimeout(()=>this.onload?.(),0);} get src(){return this._src;}}
      const real=viewerModule.create({document:{getElementById:vnode,addEventListener(){},removeEventListener(){}},
        Image,requestAnimationFrame:cb=>{cb();return 0;},window:{devicePixelRatio:1},
        fetch:async(url)=>{asked.push(url);return {ok:true,json:async()=>({tiled:true,key:'ab'.repeat(32),
          width:16384,height:8192,working:{width:4096,height:2048,level:2}})};}});
      const shown=await real.open({mode:'inspect',name:'framed.png',sourceUploadId:UPLOAD,sourceDataUrl:CROP});
      process.stdout.write(JSON.stringify({opened,labels,shown,asked,loads,
        size:[real.state.sourceWidth,real.state.sourceHeight],
        named:real.state.sourceUploadId,tiles:Boolean(real.state.tiles)}));
    """.replace("UPLOAD_ID", json.dumps(upload_id)))
    crop = "data:image/png;base64,CROP"
    # Traced before and after a trace, and the names read and reviewed on it.
    assert [entry["mode"] for entry in result["opened"]] == ["trace", "trace", "labels"]
    for entry in result["opened"]:
        assert entry["source"] == crop
        assert not entry.get("upload")
    assert len(result["labels"]) == 1
    assert result["labels"][0]["data_url"] == crop
    assert "upload_id" not in result["labels"][0]
    assert result["shown"] is True
    assert result["asked"] == []
    assert result["loads"][0] == crop
    assert not any(url.startswith("/api/") for url in result["loads"])
    assert result["size"] == [300, 200]
    assert result["named"] == "" and result["tiles"] is False
