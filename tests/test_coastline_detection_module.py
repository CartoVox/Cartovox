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
