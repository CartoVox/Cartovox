"""Exercise the World renderer's real upload, sampling and retry decisions in Node."""
from pathlib import Path
import shutil
import subprocess

import pytest

from tests.test_map_tiles import world  # noqa: F401
from world import map_fields, map_tiles


NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node is needed to exercise the map renderer")


def _run(world, scenario):
    source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    # Only readPixels advances the clock. Use a real encoded native block
    # and the public renderer API, including the tile layer's reject path.
    script = """
    const assert = require('node:assert/strict');
    const block = require('node:fs').readFileSync(0);
    const noop = () => {};
    globalThis.addEventListener = globalThis.removeEventListener = noop;
    let now = 0, samples = [], renderer = 'Apple GPU', mode = 'auto';
    globalThis.performance = {now: () => now};
    globalThis.atlasAppSettings = {get: () => ({workspace:{gpuMap:mode}})};
    require('./web/map-gpu.js');
    const gl = new Proxy({
      RENDERER: 1, NO_ERROR: 0, getError: () => 0,
      getParameter: key => key === 1 ? renderer : 16384,
      getProgramParameter: () => true, isContextLost: () => false,
      viewport(x,y,w,h) { this.drawingBufferWidth=w; this.drawingBufferHeight=h; },
      readPixels(x,y,w,h,format,type,pixel) {
        assert.ok(samples.length, 'unexpected GPU readback');
        now += samples.shift();
        pixel[3] = 255;
      }
    }, {get: (obj,key) => obj[key] ?? noop});
    const document = {addEventListener:noop, removeEventListener:noop,
      createElement: () => ({dataset:{}, style:{}, getContext:()=>gl,
        addEventListener:noop, removeEventListener:noop})};
    const gpu = AtlasMapGpu.create({document, state:{}, fetch:async () => ({
      url:'http://localhost/tile', ok:true, blob:async () => new Blob([block])
    })}, noop);
    const view = {id:'relief',resolution:{tiles:{bundle:true}}};
    const key = 'tile:relief:v1';
    const enabled = () => gpu.enabled(view,'equal-earth',key,new URLSearchParams());
    async function draw(times, width=2880, height=1800) {
      assert.ok(enabled());
      samples = times.slice();
      try {
        const grid = await gpu.prepare('tile','v1','relief');
        assert.equal(grid.classEdges, false);
        return gpu.draw({width,height,offset:0,tiles:[{left:0,top:0,width:1,height:1}]},
                        'equal-earth',grid.width,{width},1);
      } catch (error) {
        if (error.code === 'ERR_ASSERTION') throw error;
        gpu.reject(key,error);
        return null;
      } finally {
        assert.equal(samples.length, 0);
      }
    }
    """
    script += "\n(async () => {\n" + scenario + "\n})().catch(e => {console.error(e);process.exitCode=1});"
    subprocess.run([NODE, "-e", script], input=map_fields.encode(source, 0, 0),
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=20)


def test_borderline_tile_keeps_fast_warm_full_view(world):
    _run(world, """
      const canvas = await draw([24,6,6,150,20]);
      assert.equal(canvas.dataset.sampleMs, '6.00');
      assert.equal(canvas.dataset.viewMsPerMegapixel, '3.86');
      assert.ok(enabled());
      assert.equal(await draw([]), canvas); // No steady-state fences.
    """)


def test_full_view_budget_scales_and_one_delayed_retry_can_recover(world):
    _run(world, """
      // 90 ms exceeds the old flat cap but fits an eight-megapixel view.
      assert.equal(await draw([12,6,6,140,90]), null);
      assert.equal(gpu.outcome(key), 'retry-view');
      now += 59999;
      assert.ok(!enabled());
      now++;
      assert.ok(await draw([12,6,6,140,90],4000,2000));
      assert.ok(enabled());
    """)


def test_slow_retry_and_known_software_stay_on_pictures(world):
    _run(world, """
      for (let attempt=0; attempt<2; ++attempt) {
        assert.equal(await draw([10,6,6,180,120]), null);
        assert.ok(!enabled());
        now += 120000;
      }
      assert.equal(gpu.outcome(key), 'slow-view');
      assert.ok(!enabled());
      for (renderer of ['ANGLE (SwiftShader)', 'llvmpipe']) {
        const soft = AtlasMapGpu.create({document,state:{}},noop);
        assert.throws(() => soft.prepare('tile','v1','relief'), /Software renderer/);
        assert.ok(!soft.enabled(view,'equal-earth',key,new URLSearchParams()));
      }
    """)
