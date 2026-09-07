"""Executable geometry checks, independent of the renderer and GPU."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required for voxel geometry')


def run(body):
    script = '''
const assert = require('node:assert/strict');
const geometry = require('./web/voxel-geometry.js');
function data(elevation, width, height) {
 const count = width * height;
 return {schema_version: 1, width, height, source_width: width, source_height: height,
  source_rows: Array.from({length:height}, (_,i)=>i), source_columns: Array.from({length:width}, (_,i)=>i),
  fields: {elevation, biome_id: Array(count).fill(0), lake: Array(count).fill(0),
   is_river: Array(count).fill(0), realm: Array(count).fill(-1),
   temp_annual: Array(count).fill(20), precip_annual: Array(count).fill(900)},
  biomes: [{name:'Grassland',color:[120,160,80]}]};
}
''' + body
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_only_exposed_faces_are_emitted_and_winding_matches_normals():
    run('''
const r = geometry.build(data([250,250,250,250],2,2));
assert.equal(r.faces, 12); // four tops plus eight boundary walls, no interior walls
assert.equal(r.terrain.position.length, 12*18);
for (let i=0; i<r.terrain.position.length; i+=9) {
 const p=r.terrain.position, n=r.terrain.normal;
 const a=[p[i+3]-p[i],p[i+4]-p[i+1],p[i+5]-p[i+2]];
 const b=[p[i+6]-p[i],p[i+7]-p[i+1],p[i+8]-p[i+2]];
 const cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
 assert.ok(cross.reduce((sum,v,j)=>sum+v*n[i+j],0)>0);
}
assert.equal(geometry.build(data([250,500],2,1)).faces,9);
''')


def test_sub_step_coasts_and_water_layers_keep_saved_values():
    run('''
const d=data([.1,-.1,750,1000],2,2); d.fields.lake[2]=1; d.fields.is_river[3]=1;
const r=geometry.build(d,{step:250});
assert.ok(r.levels[0]>0); assert.ok(r.levels[1]<0);
assert.equal(r.waterCount,3);
assert.equal(geometry.build(d,{inland:false}).waterCount,1);
assert.ok(Math.abs(geometry.build(d,{seafloor:false}).levels[1]+.6)<1e-6);
assert.equal(d.fields.elevation[0],.1);
assert.equal(geometry.build(d,{relief:2}).levels[3],r.levels[3]*2);
''')


def test_mesh_bounds_cell_lookup_and_color_modes():
    run('''
const d=data([250,500,750,1000],2,2), r=geometry.build(d);
assert.deepEqual(geometry.cellAt(d,r.cell,{x:-40,z:-40}),{index:0,x:0,z:0,lat:45,lon:-90});
assert.equal(geometry.cellAt(d,r.cell,{x:81,z:0}),null);
for (const mode of ['natural','biomes','elevation','realms','temperature','rainfall']) {
 const m=geometry.build(d,{mode});
 assert.ok(m.terrain.color.every(v=>Number.isFinite(v)&&v>=0&&v<=1));
}
assert.ok(Math.abs(Math.min(...r.terrain.position.filter((_,i)=>i%3===1))-r.base)<1e-6);
''')


def test_large_mesh_has_bounded_memory_and_rejects_bad_payloads():
    run('''
const r=geometry.build(data(Array(256*256).fill(250),256,256));
assert.equal(r.columns,65536); assert.equal(r.faces,65536+256*4);
let bytes=0; for (const b of [r.terrain,r.water]) for (const v of Object.values(b)) bytes+=v.byteLength;
assert.ok(bytes < 16000000);
assert.throws(()=>geometry.build(data(Array(513).fill(1),513,1)),/Voxel detail/);
assert.throws(()=>geometry.build(data([1],2049,1)),/Invalid voxel grid/);
const d=data([1],1,1);d.fields.elevation[0]=NaN;
assert.throws(()=>geometry.build(d),/Invalid voxel field/);
''')


def test_voxel_relief_smoothing_softens_steps_without_editing_source():
    run('''
const d=data([100,1500,100,-100],2,2),before=JSON.stringify(d);
const raw=geometry.build(d,{step:100}),soft=geometry.build(d,{step:100,smoothness:1});
assert.ok(soft.levels[1]<raw.levels[1]);
assert.ok(soft.levels[3]<0);
assert.equal(JSON.stringify(d),before);
''')


def test_high_end_voxel_mesh_remains_bounded():
    run('''
const w=512,h=512;
const d=data(Array.from({length:w*h},(_,i)=>((i%w)+Math.floor(i/w))%2?1000:-1000),w,h);
const r=geometry.build(d,{step:100});
let bytes=0;for(const mesh of [r.terrain,r.water])for(const v of Object.values(mesh))bytes+=v.byteLength;
assert.ok(bytes<210*1024*1024,'bounded even for alternating high/low terrain');
assert.equal(r.columns,w*h);
assert.ok(r.terrain.position.every(Number.isFinite));
''')


def test_compact_worker_fields_preserve_saved_precision_and_categories():
    run('''
const d=data([1.23456789123456,-1234.567891234567],2,1);
d.fields.realm=[2147483647,-1];d.fields.lake=[1,0];
const packed=geometry.compactFields(d);
geometry.validate(packed);
assert.ok(packed.fields.elevation instanceof Float64Array);
assert.ok(packed.fields.realm instanceof Int32Array);
assert.ok(packed.fields.lake instanceof Uint8Array);
for(const key of Object.keys(d.fields))assert.deepEqual(Array.from(packed.fields[key]),d.fields[key]);
assert.notEqual(packed.fields,d.fields);
''')
