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


def test_pan_capture_stops_on_focus_loss_and_destroy_removes_listeners():
    subprocess.run(['node', '-e', r"""
      const assert = require('node:assert/strict');
      const {attach} = require('./web/cartovox-canvas.js');
      const win = new EventTarget(), moves = [];
      const host = Object.assign(new EventTarget(), {
        ownerDocument:{defaultView:win}, style:{}, getClientRects:()=>[1], contains:()=>true,
        setPointerCapture(id){this.captured=id}, hasPointerCapture(id){return this.captured===id},
        releasePointerCapture(){this.captured=null}
      });
      const shell = attach(host, {view(){}, toWorld(){}, toScreen(){}, zoomAt(){},
        panBy(dx,dy){moves.push([dx,dy])}, fit(){}, fitBox(){}, units(){}});
      const send = (target, type, fields) =>
        target.dispatchEvent(Object.assign(new Event(type,{cancelable:true}),fields));
      const press = {button:0,pointerId:2,clientX:30,clientY:20};
      send(win,'keydown',{key:' '});
      assert.equal(send(host,'pointerdown',press),false);
      send(host,'pointermove',{...press,clientX:40});
      send(win,'blur',{});
      assert.equal(host.captured,null);
      assert.ok(send(host,'pointerdown',press));
      send(host,'pointermove',{...press,clientX:50});
      assert.deepEqual(moves,[[10,0]]);
      assert.equal(send(host,'pointerdown',{...press,button:1}),false);
      shell.destroy();
      assert.equal(host.captured,null);
      assert.ok(send(host,'pointerdown',{...press,button:1}));
    """], cwd=Path(__file__).resolve().parents[1], check=True)


def test_hover_coalesces_motion_and_drops_worker_replies_after_leaving():
    subprocess.run(['node', '-e', r"""
      const assert = require('node:assert/strict');
      const {attach, hitShape} = require('./web/cartovox-canvas.js');
      const ring = [[3,4],[-3,1],[6,7]];
      assert.deepEqual(hitShape('r','room','Hall',ring).box, [-3,1,6,7]);
      const win = new EventTarget(), frames = [], picks = [], resolvers = [];
      win.requestAnimationFrame = fn => frames.push(fn);
      const host = Object.assign(new EventTarget(), {
        ownerDocument: {defaultView:win}, getBoundingClientRect:()=>({left:5,top:0})
      });
      const shell = attach(host, {view(){}, toWorld:(x,y)=>[x,y], toScreen(){},
        zoomAt(){}, panBy(){}, fit(){}, fitBox(){}, units(){},
        hit(x) {
          picks.push(x);
          return new Promise(resolve=>resolvers.push(resolve));
        }});
      const move = clientX => host.dispatchEvent(Object.assign(new Event('pointermove'),{pointerId:1,clientX,clientY:8}));
      (async()=>{
        move(6); move(7);
        assert.equal(frames.length,1);
        const first = frames.shift()();
        move(9); move(10);
        assert.equal(frames.length,0);
        // No DOM exists in this fake document. Painting a stale chip would throw.
        resolvers.shift()(hitShape('r','room','Hall',ring));
        await first;
        const second = frames.shift()();
        host.dispatchEvent(new Event('pointerleave'));
        resolvers.shift()(hitShape('s','room','Study',ring));
        await second;
        assert.deepEqual(picks,[2,5]);
        assert.equal(frames.length,0);
        shell.destroy();
      })().catch(error=>{console.error(error);process.exitCode=1});
    """], cwd=Path(__file__).resolve().parents[1], check=True)
