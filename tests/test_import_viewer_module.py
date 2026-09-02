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
