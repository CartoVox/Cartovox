"""Asynchronous previews cannot apply an old image or old canvas size."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest


NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def test_old_requests_and_changed_options_cannot_apply_stale_masks():
    source = r"""
      const module = require(MODULE);
      const elements = {};
      const node = id => elements[id] ||= {value:'', checked:true, disabled:false,
        hidden:false, textContent:'', listeners:{}, classList:{toggle(){}},
        setAttribute(){}, addEventListener(name,fn){this.listeners[name]=fn;},
        removeEventListener(){}};
      node('coast-detect-mode').value='auto';
      node('coast-detect-sensitivity').value='0';
      node('coast-detect-gaps').value='0';
      node('coast-detect-minimum').value='1';
      let calls=[], applies=0, size={width:1024,height:512};
      const controller=module.create({document:{getElementById:node},
        Image:class {set src(value){this.onload();}}, redraw(){},
        fetch(url,init){return new Promise(resolve=>calls.push({resolve,init}));},
        getSize:()=>size,applyMask(){applies++;return true;}});
      const response=version=>({ok:true,json:async()=>({width:1024,height:512,
        mask_data_url:version,overlay_data_url:version,land_regions:2,lakes:0,land_share:.4})});
      const tick=()=>new Promise(resolve=>setImmediate(resolve));
      (async()=>{
        controller.setReference('first');controller.setReference('second');
        calls[0].resolve(response('old')); await tick();
        if(controller.state.result!==null)throw Error('old preview accepted');
        calls[1].resolve(response('new'));await tick();
        if(controller.state.result.mask_data_url!=='new')throw Error('new preview missing');
        size={width:2048,height:1024};
        if(controller.apply() || applies)throw Error('wrong size applied');
        size={width:1024,height:512};
        controller.detect(); calls[2].resolve(response('fresh'));await tick();
        node('coast-detect-mode').listeners.change();
        if(controller.apply())throw Error('changed options accepted');
        controller.detect();controller.setReference(null);
        calls[3].resolve(response('cleared'));await tick();
        if(controller.state.result || controller.state.pending)throw Error('cleared reference resurrected');
        const sent=JSON.parse(calls[0].init.body);
        process.stdout.write(JSON.stringify({applies,zero:sent.options.sensitivity,gap:sent.options.close_gaps}));
      })();
    """.replace("MODULE", json.dumps(str(ROOT / "web/coastline-detection.js")))
    run = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=20)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"applies": 0, "zero": 0, "gap": 0}


def test_paint_and_protection_survive_a_different_detection():
    source = r"""
      const {paintOverride, protectRegion, composeMask}=require(MODULE);
      const w=40,h=20,base=new Uint8Array(w*h), edits=new Int16Array(w*h).fill(-1),locks=new Uint8Array(w*h);
      for(let y=5;y<15;y++)for(let x=10;x<25;x++)base[y*w+x]=255;
      paintOverride(edits,locks,w,h,12,8,2,0);
      let corrected=composeMask(base,edits);
      if(corrected[8*w+12]!==0 || corrected[12*w+20]!==255)throw Error('brush failed');
      protectRegion(corrected,edits,locks,w,h,20,12);
      const savedEdits=edits.slice(),savedLocks=locks.slice();
      paintOverride(edits,locks,w,h,20,12,3,0);
      const changed=new Uint8Array(w*h);
      corrected=composeMask(changed,edits);
      if(corrected[12*w+20]!==255 || corrected[8*w+12]!==0 || corrected[0]!==0)throw Error('lock did not preserve coast');
      if(corrected[12*w+25]!==0)throw Error('outside shore changed');
      edits.fill(-1);locks.fill(0);
      paintOverride(edits,locks,w,h,20,12,3,0);
      if(composeMask(base,edits)[12*w+20]!==0)throw Error('reset did not release lock');
      process.stdout.write(JSON.stringify({protected:savedLocks.some(v=>v===1),painted:savedEdits.some(v=>v===0)}));
    """.replace("MODULE", json.dumps(str(ROOT / "web/coastline-detection.js")))
    run = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=20)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"protected": True, "painted": True}


def test_snapshot_restores_settings_marks_and_painted_corrections():
    """A tracing draft carries the panel's work, and an unreadable copy says so.

    Painting corrects only the detection preview; the draft used to keep
    outlines alone, so every correction was lost when the window closed.
    """
    source = r"""
      const module = require(MODULE);
      const elements = {};
      const node = id => elements[id] ||= {value:'', checked:true, disabled:false,
        hidden:false, textContent:'', listeners:{}, classList:{toggle(){}},
        setAttribute(){}, addEventListener(name,fn){this.listeners[name]=fn;},
        removeEventListener(){}};
      Object.assign(node('coast-detect-mode'), {value:'auto'});
      Object.assign(node('coast-detect-sensitivity'), {value:'35'});
      Object.assign(node('coast-detect-gaps'), {value:'1'});
      Object.assign(node('coast-detect-minimum'), {value:'4'});
      Object.assign(node('coast-detect-invert'), {checked:false});
      Object.assign(node('coast-detect-brush-size'), {value:'2'});
      // A tiny canvas: its "PNG" data URLs index a store of pixel copies.
      const store = new Map();
      class Canvas { constructor(){this.width=0;this.height=0;this.pixels=null;}
        getContext(){ const c=this; return {
          createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),
          putImageData(img,x0,y0){
            if(!c.pixels||c.pixels.length!==c.width*c.height*4)c.pixels=new Uint8ClampedArray(c.width*c.height*4);
            if(img.data.length===c.pixels.length)c.pixels.set(img.data); },
          getImageData:()=>({data:c.pixels.slice()}),
          drawImage(image){ c.pixels=image.pixels.slice(); } }; }
        toDataURL(){ const key='data:image/png;base64,'+store.size;
          store.set(key,{w:this.width,h:this.height,p:this.pixels.slice()}); return key; } }
      class FakeImage { set src(value){ const hit=store.get(value);
        setImmediate(()=>{ if(!hit){this.onerror?.();return;}
          Object.assign(this,{width:hit.w,height:hit.h,naturalWidth:hit.w,naturalHeight:hit.h,pixels:hit.p});
          this.onload(); }); } }
      const W=8,H=4, mask=new Canvas(); mask.width=W; mask.height=H; mask.pixels=new Uint8ClampedArray(W*H*4);
      for(let i=0;i<W*H;i++){ const v=(i%W)<4?255:0; mask.pixels.set([v,v,v,255],i*4); }
      const maskUrl=mask.toDataURL();
      const bodies=[];
      const controller=module.create({document:{getElementById:node}, Image:FakeImage,
        createCanvas:()=>new Canvas(), redraw(){}, getSize:()=>({width:W,height:H}), applyMask:()=>true,
        fetch:async(url,init)=>{bodies.push(JSON.parse(init.body));
          return {ok:true,json:async()=>({width:W,height:H,mask_data_url:maskUrl,overlay_data_url:maskUrl,
            land_regions:1,lakes:0,land_share:.5})};}});
      const settle=()=>new Promise(r=>setTimeout(r,20));
      (async()=>{
        controller.setReference('reference'); await settle();
        node('coast-detect-mode').value='dark-land';
        node('coast-detect-paint-water').listeners.click();
        controller.sample(1,1); controller.endStroke();
        const saved=JSON.parse(JSON.stringify(controller.snapshot()));
        if(!saved.corrections_data_url)throw Error('corrections not in the snapshot');
        // Closing releases the reference and its corrections; the settings
        // drift while the window is shut.
        controller.setReference(null);
        node('coast-detect-mode').value='auto';
        await controller.setReference('reference', saved); await settle();
        const again=JSON.parse(JSON.stringify(controller.snapshot()));
        const sent=bodies.at(-1).options;
        const restored=controller.state.hasEdits;
        // A copy that cannot be decoded is said, not silently dropped.
        await controller.setReference('reference', {...saved, corrections_data_url:'data:image/png;base64,gone'});
        await settle();
        process.stdout.write(JSON.stringify({
          // The fake encoder names every copy afresh; compare what they hold.
          same: JSON.stringify({...again, corrections_data_url:0})===JSON.stringify({...saved, corrections_data_url:0})
            && String(store.get(again.corrections_data_url).p)===String(store.get(saved.corrections_data_url).p),
          mode: again.mode, sentMode: sent.mode,
          restored, lost: controller.state.hasEdits,
          said: node('coast-detect-status').textContent.includes('could not be read')}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """.replace("MODULE", json.dumps(str(ROOT / "web/coastline-detection.js")))
    run = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=20)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"same": True, "mode": "dark-land", "sentMode": "dark-land",
                                      "restored": True, "lost": False, "said": True}
