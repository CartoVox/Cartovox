"""Contracts usable in either a classic script or a module worker."""
from pathlib import Path
import subprocess


def test_canvas_and_wheel_contract():
    subprocess.run(['node', '-e', r"""
      const assert = require('node:assert/strict');
      const api = require('./web/cartovox-canvas.js');
      const menu = require('./web/canvas-menu.js');
      for (const [deltaMode,deltaX,deltaY,ctrlKey,cadence,mode,want] of require('./tests/fixtures/cs/wheels.json'))
        assert.equal(api.classifyWheel({deltaMode,deltaX,deltaY,ctrlKey,cadence},mode),want);
      assert.equal(api,globalThis.CartoVoxCanvas);
      const camera = {view(){}, toWorld(){}, toScreen(){}, panBy(){}, zoomAt(){}, fit(){}, fitBox(){}, units(){}};
      assert.equal(api.validate(camera).snap.angleDeg,15);
      assert.throws(()=>api.validate({...camera,panBy:null}));
      assert.throws(()=>api.validate(camera,{wheel:'drift'}));
      assert.deepEqual(menu.items(camera,null),[]);
      assert.throws(()=>menu.items({commands:{contextItems:()=>[{id:'copy',label:'Copy',disabled:true,run(){}}]}}));
      for(const file of ['city-canvas-adapter','scene-canvas-input'])
        assert.equal(typeof require('./web/'+file+'.js').attach,'function');
    """], cwd=Path(__file__).resolve().parents[1], check=True)
