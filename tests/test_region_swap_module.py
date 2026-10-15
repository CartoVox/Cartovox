"""Swap regions of a coastline reading between land and sea in the review.

A drawn outline map is read region by region; when one is read the wrong way
the author clicks it rather than tracing the coast by hand.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _run(script):
    viewer = (ROOT / "web" / "import-viewer.js").as_posix()
    source = textwrap.dedent(f"""
      const viewerModule=require({json.dumps(viewer)});
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_region_swaps_whole_and_undo_restores_it():
    result = _run("""
      // 4x2: region 1 is land (with one nibbled pixel), region 2 sea, 0 outside.
      const ids=Int32Array.from([1,1,2,2, 1,1,2,0]);
      const mask=Uint8Array.from([1,1,0,0, 1,0,0,0]);
      const fix=viewerModule.createRegionFix(ids,mask);
      const outside=fix.toggleAt(7);
      const first=fix.toggleAt(0);
      const afterFirst=Array.from(fix.mask);
      const second=fix.toggleAt(2);
      const afterSecond=Array.from(fix.mask);
      const swapped=fix.swapped, steps=fix.steps;
      const undone=fix.undo();
      const afterUndo=Array.from(fix.mask);
      fix.undo();
      const restored=Array.from(fix.mask);
      const decoded=Array.from(viewerModule.regionIdsFromPixels(
        Uint8Array.from([1,0,0,255, 4,1,0,255, 0,0,1,255]),3));
      process.stdout.write(JSON.stringify({outside,first,afterFirst,second,afterSecond,
        swapped,steps,undone,afterUndo,restored,decoded,nothing:fix.undo()}));
    """)
    assert result["outside"] is None
    # Region 1 was mostly land, so all of it (the nibbled pixel too) becomes sea.
    assert result["first"] == {"id": 1, "land": False, "pixels": 4}
    assert result["afterFirst"] == [0, 0, 0, 0, 0, 0, 0, 0]
    assert result["second"] == {"id": 2, "land": True, "pixels": 3}
    assert result["afterSecond"] == [0, 0, 1, 1, 0, 0, 1, 0]
    assert result["swapped"] == 2 and result["steps"] == 2
    assert result["undone"] == {"id": 2, "land": False, "pixels": 3}
    assert result["afterUndo"] == [0, 0, 0, 0, 0, 0, 0, 0]
    # The original reading comes back exactly, nibble included.
    assert result["restored"] == [1, 1, 0, 0, 1, 0, 0, 0]
    assert result["decoded"] == [1, 260, 65536]
    assert result["nothing"] is None


def test_the_review_swaps_a_clicked_region_and_applies_it_as_a_coastline():
    result = _run("""
      const W=8,H=4;
      // Regions: left half 1 (read as land), right half 2 (read as sea).
      const rgba=(fn)=>{const d=new Uint8ClampedArray(W*H*4);
        for(let i=0;i<W*H;i++){const v=fn(i%W,Math.floor(i/W));d.set(v,i*4);} return d;};
      const images={
        'regions':rgba((x)=>[x<4?1:2,0,0,255]),
        'mask':rgba((x)=>x<4?[255,255,255,255]:[0,0,0,255]),
      };
      const nodes={};
      const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,style:{},
        listeners:{},hidden:false,classes:new Set(),
        classList:{add(c){this.o.classes.add(c);},remove(c){this.o.classes.delete(c);},
          toggle(c,on){on?this.o.classes.add(c):this.o.classes.delete(c);},contains(c){return this.o.classes.has(c);}},
        attrs:{},setAttribute(k,v){this.attrs[k]=v;},
        getBoundingClientRect(){return {left:0,top:0,width:800,height:400};},
        addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
        getContext(){return new Proxy({},{get:()=>()=>{}});}});
      Object.values(nodes).forEach(n=>n.classList.o=n);
      const origNode=node;
      const withList=id=>{const n=origNode(id); n.classList.o=n; return n;};
      const document={getElementById:withList,addEventListener(){},removeEventListener(){}};
      class Image{set src(value){this._src=value;const [w,h]=value==='source'?[80,40]:[W,H];
        this.width=this.naturalWidth=w;this.height=this.naturalHeight=h;setTimeout(()=>this.onload?.(),0);}
        get src(){return this._src;}}
      let urls=0;
      const createCanvas=()=>{const canvas={width:0,height:0,drawn:null,
        getContext(){return {drawImage(img){canvas.drawn=img;},imageSmoothingEnabled:true,
          getImageData(){return {data:images[canvas.drawn._src]};},
          createImageData(w,h){return {data:new Uint8ClampedArray(w*h*4)};},
          putImageData(image){canvas.put=image;}};},
        toDataURL(){urls++;return 'data:image/png;base64,SWAPPED';}};return canvas;};
      const applied=[];
      const viewer=viewerModule.create({document,Image,createCanvas,
        requestAnimationFrame:cb=>{cb();return 0;},window:{devicePixelRatio:1}});
      const opened=await viewer.open({mode:'inspect',sourceDataUrl:'source',previewDataUrl:'',
        regionsDataUrl:'regions',readingMaskDataUrl:'mask',readingLabel:'Read as a drawn outline map',
        startSwapping:true,onTrace:r=>{applied.push(r);return true;},name:'map.jpg'});
      const tools=withList('import-viewer-region-tools');
      const shown=!tools.classes.has('hidden');
      const reading=withList('import-viewer-reading').textContent;
      const applyHidden=withList('import-viewer-region-apply').classes.has('hidden');
      // Click (no drag) on the right half of the picture: region 2 becomes land.
      const view=viewer.state.view;
      const at=(ix,iy)=>[view.x+ix*view.zoom, view.y+iy*view.zoom];
      const stage=withList('import-viewer-stage');
      const [sx,sy]=at(60,20);
      stage.listeners.pointerdown({clientX:sx,clientY:sy,button:0,preventDefault(){}});
      stage.listeners.pointerup({});
      const afterClick=Array.from(viewer.state.regionFix.mask);
      // A drag pans and swaps nothing.
      stage.listeners.pointerdown({clientX:sx,clientY:sy,button:0,preventDefault(){}});
      stage.listeners.pointermove({clientX:sx+40,clientY:sy});
      stage.listeners.pointerup({});
      const afterDrag=viewer.state.regionFix.steps;
      const applyShown=!withList('import-viewer-region-apply').classes.has('hidden');
      const applyText=withList('import-viewer-region-apply').textContent;
      // Applying waits for the workshop to take the coastline before it says so.
      const appliedOk=await withList('import-viewer-region-apply').listeners.click();
      const result=applied[0];
      const appliedStatus=withList('import-viewer-status').textContent;
      // Undo through the keyboard, then the button is gone again.
      withList('doc');
      withList('import-viewer-region-undo').listeners.click();
      process.stdout.write(JSON.stringify({opened,shown,reading,applyHidden,afterClick,afterDrag,
        applyShown,applyText,appliedOk,status:appliedStatus,
        result:{counts:result.counts,swapped:result.swapped,source:result.source,
          land_share:result.land_share,data_url:result.data_url,width:result.width,
          polygons:result.polygons.length,far:Math.max(...result.polygons.flatMap(p=>p.points.flat()))},
        undone:Array.from(viewer.state.regionFix.mask)}));
    """)
    assert result["opened"] is True
    assert result["shown"] and result["reading"] == "Read as a drawn outline map"
    assert result["applyHidden"] is True
    assert result["afterClick"] == [1] * 32
    assert result["afterDrag"] == 1
    assert result["applyShown"] and result["applyText"] == "Use this coastline (1 region swapped)"
    assert result["appliedOk"] is True
    assert result["result"]["source"] == "regions"
    assert result["result"]["swapped"] == 1
    assert result["result"]["counts"]["land"] == 1
    assert result["result"]["land_share"] == 1
    assert result["result"]["data_url"] == "data:image/png;base64,SWAPPED"
    assert result["result"]["width"] == 8
    # Outlines come back in the picture's pixels (80x40), not the mask's (8x4).
    assert result["result"]["far"] > 70
    assert "1 region swapped" in result["status"]
    assert result["undone"] == [1] * 4 + [0] * 4 + [1] * 4 + [0] * 4 + [1] * 4 + [0] * 4 + [1] * 4 + [0] * 4
