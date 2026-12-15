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
function update(items, scale=1, floor=0) {
  tile.start({stage, height:1000, scale, floor, grid:index, holder, paint:new Map(), context:'same',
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
update([b,{id:'a'}]); // new ink requested but not decoded
update([b,a]);finish(); // undo reuses the bitmap still on screen
assert.equal(draws.length,count+1);
assert.equal(mounted.size,1);
update([b,a],2);finish();
update([b,a]);finish();
assert.equal(draws.length,count+2); // zoom back reuses a clean tile
update([a],1,1);finish();
assert.deepEqual([...tile.drawnIds()], ['a']);
update([b,a]);finish(); // ground, including its own ghost, is still cached
assert.equal(draws.length,count+3);
tile.park(); // visit a sparse vector-only floor in between
assert.equal(mounted.size,0);
update([a],1,1);finish();
assert.equal(draws.length,count+3);
update([b,a]);finish();
update([b,{id:'a'}]);
decoded.pop().onerror({type:'error'});
assert.equal(fallback,1);
assert.equal(mounted.size,0);
assert.equal(urls.size,0);
const [x,y,r,d] = cells({left:90,top:90,right:160,bottom:160},32,1000);
assert(x>0 && y>0 && r<20 && d<20);
"""], cwd=Path(__file__).resolve().parents[1], check=True)


def test_static_picks_follow_the_ink_and_stay_local():
    subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const spatial = require('./web/render-spatial.js');
const geometry = require('./web/render-transforms.js');
const square = [[-1,-1],[1,-1],[1,1],[-1,1]];
const shapes = o => [{points:o.points,closed:o.kind==='polygon'}];
const item = {kind:'polygon',size:8,angle:60,aspect:2,x:50,y:50,shear_x:25,shear_y:-5,
  points:[[-1,-1],[1,-1],[0,1]],width:1};
function hit(o,at,tolerance=1) {
  const {x,y}=geometry.toSheet(o,at,600);
  return spatial.hitInk(o,x,y,600,tolerance,shapes);
}
assert(hit(item,[.1,.1]));
assert(!hit(item,[.8,.8])); // inside the old pick rectangle
const ring = {...item,rings:[square,square.map(([x,y])=>[x*.5,y*.5])]};
assert(hit(ring,[.75,.75]));
assert(!hit(ring,[0,0]));
const line = {...item,kind:'path',points:[[-1,0],[1,0]]};
assert(hit(line,[.2,.02],2));
assert(!hit(line,[.2,.25],2));
assert(!hit(line,[1.1,0],2)); // beyond a cap
const index = spatial.grid({height:1000,cell:50}), picks = new Map();
for (let i=0;i<20000;i++) {
  const stamp={...item,id:'o'+i,x:(i%200+.5)/2,y:Math.floor(i/200)+.5,size:1};
  index.insert(stamp.id,spatial.reach(stamp,1000));
  picks.set(stamp.id,{item:stamp,order:i});
}
const times=[];
for (let k=0;k<2000;k++) {
  const i=(k*997)%20000, obj=picks.get('o'+i).item;
  const start=performance.now();
  const rows=spatial.inkAt(index,picks,obj.x*10,obj.y*10,3,shapes);
  times.push(performance.now()-start);
  assert(rows.includes(obj));
  for (let j=1;j<rows.length;j++)assert(picks.get(rows[j-1].id).order>picks.get(rows[j].id).order);
}
const p95=times.sort((a,b)=>a-b)[1899];
console.log('20k hover p95 (ms)',p95);
assert(p95<2);
"""], cwd=Path(__file__).resolve().parents[1], check=True)


def test_superseding_an_edit_repaints_from_the_visible_tile():
    subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const {create} = require('./web/render-tiles.js');
const {grid} = require('./web/render-spatial.js');
const frames = [], images = [], patches = [], batches = [];
const win = {
  performance: {now: () => 0},
  requestAnimationFrame(fn) { frames.push(fn); return 1; },
  Image: class { set src(path) { images.push(this); } removeAttribute() {} },
  XMLSerializer: class { serializeToString() { return '<svg/>'; } },
  URL: {createObjectURL(){return 'blob:1';},revokeObjectURL(){}}
};
const holder = {append(node) { node.parentNode = holder; }};
const ctx = {clearRect(...rect){patches.push(rect);},drawImage(){}};
const doc = {
  defaultView:win, createElementNS(){return {append(){},setAttribute(){}};},
  createElement(){return {style:{},getContext(){return ctx;},remove(){}};}
};
const cache = create(doc,assert.fail), stage = {dataset:{}}, index=grid({height:500});
const far = {id:'far',x:380}, neighbor={id:'close',x:45};
const reach = o => ({left:o.x,top:90,right:o.x+10,bottom:100});
function move(x) {
  const items=[{id:'a',x},far,neighbor];
  for(const o of items)index.insert(o.id,reach(o));
  cache.start({stage,height:500,scale:1,grid:index,reach,holder,paint:new Map(),context:'',
    fixed:new Map(items.map(o=>[o.id,o])),rank:new Map(items.map((o,i)=>[o.id,i])),
    build(svg,defs,rows){batches.push(rows.map(o=>o.id));}});
  cache.move({left:0,top:0,right:1000,bottom:500});
  frames.shift()();
}
move(30);
images.shift().onload({type:'load'});
move(190);
move(60);
images.shift().onload({type:'load'}); // superseded
images.shift().onload({type:'load'});
assert.deepEqual(patches,[[27,87,46,16]]);
assert.deepEqual(batches.at(-1),['a','close']);
assert.deepEqual([...cache.drawnIds()],['a','far','close']);
"""], cwd=Path(__file__).resolve().parents[1], check=True)
