"""Executable contracts for the import viewer: zoom geometry and hand tracing."""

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
      const applied=controller.applyTrace({data_url:'data:image/png;base64,MASK',width:64,height:32,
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


def test_viewer_loads_before_the_workshop_and_the_modal_exists():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="import-viewer.js"') < index.index('src="import-workshop.js"')
    for identifier in ("import-viewer", "import-viewer-stage", "import-viewer-canvas",
                       "import-viewer-tool-land", "import-viewer-tool-water",
                       "import-viewer-apply", "import-viewer-opacity"):
        assert f'id="{identifier}"' in index
    assert "window.AtlasImportViewer.create({" in app
    assert "viewer: importViewerDomain," in app
