"""Tile membership, invalidation and asynchronous lifecycle without a browser."""
from pathlib import Path
import subprocess


def test_scene_tile_cache():
    subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const {create, cells} = require('./web/render-tiles.js');
const {grid} = require('./web/render-spatial.js');
const next = [], decoded = [], draws = [], urls = new Set(), mounted = new Set();
let serial = 0, fallback = 0;
const win = {
  performance: {now: () => 0},
  requestAnimationFrame(fn) { next.push(fn); return next.length; },
  cancelAnimationFrame() {},
  Image: class { set src(path) { decoded.push(this); } removeAttribute() {} },
  XMLSerializer: class { serializeToString() { return '<svg/>'; } },
  URL: {
    createObjectURL() { const url = 'blob:' + serial++; urls.add(url); return url; },
    revokeObjectURL(url) { assert(urls.delete(url)); }
  }
};
const holder = {append(node) { mounted.add(node); node.parentNode = holder; }};
const doc = {
  defaultView: win, createElementNS() { return {append(){},setAttribute(){}}; },
  createElement() { return {style:{},getContext(){return {drawImage(){}};},
    remove(){mounted.delete(this);this.parentNode=null;}}; }
};
const tile = create(doc, () => fallback++), stage = {dataset:{}};
const index = grid({height:1000}), whole = {left:0,top:0,right:1000,bottom:1000};
const a = {id:'a'}, b = {id:'b'};
function update(items, scale=1) {
  tile.start({stage, height:1000, scale, grid:index, holder, paint:new Map(), context:'same',
    fixed:new Map(items.map(o => [o.id,o])), rank:new Map(items.map((o,i) => [o.id,i])),
    build(svg,defs,rows){ draws.push(rows.map(o=>o.id).join('')); }});
  tile.move(whole);
  while (next.length) next.shift()();
}
function finish() {
  for(const img of decoded.splice(0))img.onload({type:'load'});
  assert.equal(stage.dataset.tileState,'ready');
  assert.equal(urls.size,0);
}
index.insert('a',{left:10,right:12,top:10,bottom:12});
index.insert('b',{left:720,right:725,top:12,bottom:20});
update([a,b]);finish();
assert.deepEqual(draws.sort(),['a','b']);
update([b]);finish(); // a is now live in the selection
assert.equal(mounted.size,1);
assert.equal(draws.length,2);
update([a,b]); // a returns, but moves before its image loads
index.insert('a',{left:730,right:735,top:12,bottom:20});
update([a,b]);finish();
assert.equal(mounted.size,1);
assert.equal(draws.at(-1),'ab');
update([b,a]);finish();
assert.equal(draws.at(-1),'ba');
const count = draws.length;
update([b,a],2);finish();
update([b,a]);finish();
assert.equal(draws.length,count+1); // zoom back reuses a clean tile
update([b,{id:'a'}]);
decoded.pop().onerror({type:'error'});
assert.equal(fallback,1);
assert.equal(mounted.size,0);
assert.equal(urls.size,0);
const [x,y,r,d] = cells({left:90,top:90,right:160,bottom:160},32,1000);
assert(x>0 && y>0 && r<20 && d<20);
"""], cwd=Path(__file__).resolve().parents[1], check=True)
