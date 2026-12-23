"""Executable geometry checks, independent of the renderer and GPU."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which('node')
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required for voxel geometry')


def run(body, timeout=30):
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
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    assert result.returncode == 0, result.stderr


def test_only_exposed_faces_are_emitted_and_winding_matches_normals():
    run('''
const r = geometry.build(data([250,250,250,250],2,2));
assert.equal(r.faces, 12); // four tops plus eight boundary walls, no interior walls
assert.equal(r.terrain.position.length, 12*12);
for (let i=0; i<r.terrain.index.length; i+=3) {
 const p=r.terrain.position, n=r.terrain.normal, idx=r.terrain.index;
 const [u,v,w]=[idx[i]*3,idx[i+1]*3,idx[i+2]*3];
 const a=[p[v]-p[u],p[v+1]-p[u+1],p[v+2]-p[u+2]];
 const b=[p[w]-p[u],p[w+1]-p[u+1],p[w+2]-p[u+2]];
 const cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
 assert.ok(cross.reduce((sum,v,j)=>sum+v*n[u+j],0)>0);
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
 const expected=geometry.color(d,0,mode).map(v=>geometry.linear(v/255));
 for(let c=0;c<3;c++)assert.ok(Math.abs(m.terrain.color[c]/65535-expected[c])<=.5/65535);
}
assert.ok(Math.abs(Math.min(...r.terrain.position.filter((_,i)=>i%3===1))-r.base)<1e-6);
''')


def test_large_mesh_has_bounded_memory_and_rejects_bad_payloads():
    run('''
const r=geometry.build(data(Array(256*256).fill(250),256,256));
assert.equal(r.columns,65536); assert.equal(r.faces,65536+256*4);
let bytes=0; for (const b of [r.terrain,r.water]) for (const v of Object.values(b)) bytes+=v.byteLength;
assert.ok(bytes < 16000000);
assert.throws(()=>geometry.build(data([1],2049,1)),/Invalid voxel grid/);
assert.throws(()=>geometry.build({schema_version:1,width:2048,height:1025}),/Invalid voxel grid/);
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


@pytest.mark.parametrize('width', [768, 1024, 1536, 2048])
def test_all_high_end_voxel_presets_build_at_requested_resolution(width):
    run('const w=' + str(width) + ''';
const r=geometry.build(data(Array(w).fill(250),w,1));
assert.equal(r.columns,w);
assert.equal(r.faces,3*w+2);
''')


def test_maximum_voxel_mesh_remains_bounded_with_every_wall_and_water_cell():
    run('''
const w=2048,h=1024;
// Alternating submerged heights maximize exposed walls AND water surfaces.
const d=geometry.compactFields(data(Array.from({length:w*h},(_,i)=>((i%w)+Math.floor(i/w))%2?-1000:-2000),w,h));
const r=geometry.build(d,{step:100});
let bytes=0;for(const mesh of [r.terrain,r.water])for(const v of Object.values(mesh))bytes+=v.byteLength;
assert.ok(bytes<865*1024*1024,'half the previous allocation at maximum detail');
assert.equal(r.columns,w*h);
assert.equal(r.faces,3*w*h+w+h);
assert.equal(r.waterCount,w*h);
assert.ok(r.terrain.index instanceof Uint32Array);
assert.equal(r.terrain.index.at(-1),r.terrain.position.length/3-1);
assert.ok(r.terrain.position.every(Number.isFinite));
''', timeout=90)


def test_packed_attributes_keep_exact_normals_on_shared_quad_corners():
    run('''
const d=data([250,-500,750,1000],2,2);
const built=geometry.build(d);
for(const name of ['terrain','water']) {
 const mesh=built[name];
 assert.ok(mesh.normal instanceof Int8Array);
 assert.ok(mesh.color instanceof Uint16Array);
 assert.ok(mesh.normal.every(v=>[-127,0,127].includes(v)));
 // Four corners per quad, two triangles over them, every corner used.
 assert.equal(mesh.index.length,mesh.position.length/3*6/4);
 assert.equal(new Set(mesh.index).size,mesh.position.length/3);
}
''')


def test_index_width_keeps_the_last_vertex_at_the_16_bit_boundary():
    run('''
const d=data(Array(64*246).fill(250),64,246);
for(let i=0;i<5;i++)d.fields.elevation[128+5+i*3]=500;
const r=geometry.build(d);
assert.equal(r.faces,16384);
assert.equal(r.terrain.position.length/3,65536);
// Keep index 65535 from becoming a fixed primitive-restart marker in WebGL2.
assert.ok(r.terrain.index instanceof Uint32Array);
assert.equal(r.terrain.index.at(-1),65535);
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


def test_browser_decoder_reads_the_python_encoding_and_plain_json(tmp_path):
    import numpy as np
    from world.voxels import encode
    w, h = 6, 3
    count = w * h
    sample = {
        'schema_version': 1, 'world_id': 'w', 'active_revision': 'r1', 'width': w, 'height': h,
        'source_width': w, 'source_height': h, 'window_width': w, 'window_height': h,
        'requested_detail': 32, 'sample_limit': 2097152, 'source_rows': list(range(h)),
        'source_columns': list(range(w)), 'bounds': {'north': 90, 'south': -90, 'west': -180, 'east': 180},
        'biomes': [{'id': 0, 'name': 'Grassland', 'color': [120, 160, 80]}],
        'fields': {'elevation': np.linspace(-3000, 4000, count), 'biome_id': [0] * count,
                   'is_river': [1] + [0] * (count - 1), 'lake': [0] * count, 'realm': [-1, 3] * (count // 2),
                   'temp_annual': [17.25] * count, 'precip_annual': [1100.5] * count},
    }
    body = tmp_path / 'sample.bin'
    body.write_bytes(encode(sample))
    (tmp_path / 'sample.json').write_text('{"schema_version": 1, "world_id": "w"}')
    run(f'''
const fs=require('node:fs');
const raw=fs.readFileSync({str(body)!r});
const buffer=raw.buffer.slice(raw.byteOffset,raw.byteOffset+raw.byteLength);
const d=geometry.decode(buffer);
geometry.validate(d);
assert.equal(d.width,{w}); assert.equal(d.active_revision,'r1'); assert.equal(d.encoding,undefined);
assert.ok(d.fields.elevation instanceof Float32Array); assert.ok(d.fields.realm instanceof Int32Array);
assert.ok(d.fields.biome_id instanceof Uint8Array);
assert.equal(d.fields.elevation.length,{count}); assert.equal(d.fields.realm[1],3); assert.equal(d.fields.is_river[0],1);
assert.ok(Math.abs(d.fields.elevation[0]+3000)<.01 && Math.abs(d.fields.elevation[{count-1}]-4000)<.01);
assert.ok(Math.abs(d.fields.temp_annual[2]-17.25)<1e-6);
// Compacting a decoded sample keeps its typed arrays instead of copying them.
assert.equal(geometry.compactFields(d).fields.elevation,d.fields.elevation);
// The mesh builds straight from the decoded sample.
assert.ok(geometry.build(d).faces>0);
// A plain JSON body still reaches validate() with the ordinary message.
const json=fs.readFileSync({str(tmp_path / 'sample.json')!r});
const plain=geometry.decode(json.buffer.slice(json.byteOffset,json.byteOffset+json.byteLength));
assert.throws(()=>geometry.validate(plain),/Invalid voxel grid/);
// Truncated or misaligned bodies are refused, never read out of bounds.
assert.throws(()=>geometry.decode(buffer.slice(0,buffer.byteLength-8)),/Invalid voxel sample/);
assert.throws(()=>geometry.decode(new TextEncoder().encode('garbage').buffer),/Invalid voxel sample/);
''')


DISC = '''
const continuous = require('./web/terrain-geometry.js');
function disc(n, edge='falls') {
 // A square of cells round the hub: land right of it, sea left.
 const cell=2000/(n-2), d=data(Array(n*n).fill(0),n,n), outside=Array(n*n).fill(0);
 for(let z=0;z<n;z++)for(let x=0;x<n;x++){
  const east=-1000+(x-.5)*cell, north=1000-(z-.5)*cell;
  outside[z*n+x]=Number(Math.hypot(east,north)>1000);
  d.fields.elevation[z*n+x]=east>0?800:-3000;
 }
 d.fields.outside=outside;
 return Object.assign(d,{shape:'disc',edge,rim_km:1000,cell_km:cell,x0_km:-1000-cell,y0_km:1000+cell});
}
const R=80*(n=>(n-2)/n)(40);
const reach=(p,i,r)=>Math.hypot(p[i*3],p[i*3+2])/R;
'''


def test_a_discs_smooth_ground_ends_on_its_rim():
    run(DISC + '''
const d=disc(40), r=continuous.build(d,{}), p=r.terrain.position;
const used=new Set(r.terrain.index), drawn=d.fields.outside.filter(v=>!v).length;
assert.equal(r.terrain.index.length,drawn*6);
let far=0; for(const i of used) far=Math.max(far,reach(p,i));
assert.ok(Math.abs(far-1)<1e-5,far);
// Every triangle still faces up: moving the last corners folds none over.
for(let i=0;i<r.terrain.index.length;i+=3){
 const [a,b,c]=[0,1,2].map(k=>r.terrain.index[i+k]*3);
 const up=(p[b+2]-p[a+2])*(p[c]-p[a])-(p[b]-p[a])*(p[c+2]-p[a+2]);
 assert.ok(up>-1e-2,up);
}
// Its sides stand on the rim all the way round, with no box under it.
const s=r.skirt.position; let around=0;
for(let i=0;i<s.length;i+=18){
 assert.ok(Math.abs(Math.hypot(s[i],s[i+2])/R-1)<1e-5);
 around+=Math.hypot(s[i+3]-s[i],s[i+5]-s[i+2]);
}
assert.ok(Math.abs(around-2*Math.PI*R)<1,around);
assert.equal(r.stand,false);
assert.equal(continuous.build(data([1,2,3,4],2,2),{}).stand,true);
''')


def test_the_sea_falls_over_a_discs_edge_and_an_ice_wall_is_ice():
    run(DISC + '''
const colours=edge=>{const r=continuous.build(disc(40,edge),{}),p=r.skirt.position,c=r.skirt.color,out={};
 for(let i=0;i<p.length;i+=18) out[p[i]>10?'land':p[i]<-10?'sea':'']=c[i];return out;};
const falls=colours('falls'), ice=colours('ice');
assert.ok(falls.sea>.7); assert.ok(Math.abs(falls.land-.095)<1e-6);
assert.ok(ice.sea>.5&&ice.land>.5);
''')


def test_a_disc_in_blocks_and_its_cells_stop_at_the_rim():
    run(DISC + '''
const d=disc(20), r=geometry.build(d,{step:500}), drawn=d.fields.outside.filter(v=>!v).length;
assert.equal(r.columns,drawn); assert.equal(r.stand,false);
const p=r.terrain.position; for(let i=0;i<p.length;i+=3) assert.ok(Math.hypot(p[i],p[i+2])<=80+r.cell);
assert.equal(geometry.cellAt(d,r.cell,{x:-79,z:-79}),null);
const hub=geometry.cellAt(d,r.cell,{x:.1,z:.1});
assert.deepEqual([hub.x_km,hub.y_km].map(Math.round),[56,-56]); assert.equal(hub.lat,undefined);
assert.throws(()=>geometry.validate({...d,fields:{...d.fields,outside:undefined}}));
''')
