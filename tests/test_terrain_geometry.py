"""Continuous relief topology, sampling and geographic lookup without a GPU."""
from test_voxel_geometry import pytestmark, run as voxel_run


def run(body):
    voxel_run("""
const terrain = require('./web/terrain-geometry.js');
function globe(values, w, h) {
 const d = data(values,w,h);
 d.bounds={north:90,south:-90,west:-180,east:180};
 return d;
}
""" + body)


def test_landscape_is_indexed_continuous_and_source_is_immutable():
    run("""
const d=data([100,400,800,1600],2,2), before=JSON.stringify(d);
const r=terrain.build(d,{smoothness:0});
assert.equal(r.surface,'smooth');
assert.equal(r.terrain.position.length,27);
assert.equal(r.terrain.index.length,24);
assert.ok(Math.abs(r.nodeHeights[4] - 725*.0012)<1e-5);
assert.equal(JSON.stringify(d),before);
for(const n of r.terrain.normal) assert.ok(Number.isFinite(n));
for(let i=1;i<r.terrain.normal.length;i+=3) assert.ok(r.terrain.normal[i]>0);
assert.equal(r.skirt.position.length,8*18);
assert.ok(Math.abs(terrain.build(d,{relief:2,smoothness:0}).max-r.max*2)<1e-5);
assert.deepEqual(terrain.cellAt(d,r,{x:-40,z:-40}),{index:0,x:0,z:0,lat:45,lon:-90});
""")


def test_planet_seam_poles_triangle_winding_and_normals():
    run("""
const w=32,h=16,d=globe(Array.from({length:w*h},(_,i)=>Math.sin(i)*500),w,h);
d.fields.lake[0]=1;d.fields.lake[w]=1;d.fields.is_river[2*w-1]=1;
const r=terrain.build(d,{surface:'planet'}), p=r.terrain.position,n=r.terrain.normal,idx=r.terrain.index;
assert.equal(idx.length,w*(h-1)*6);
for(let z=0;z<=h;z++) {
 const a=z*(w+1)*3,b=(z*(w+1)+w)*3;
 assert.deepEqual(p.slice(a,a+3),p.slice(b,b+3));
 assert.deepEqual(n.slice(a,a+3),n.slice(b,b+3));
 assert.deepEqual(r.terrain.color.slice(a,a+3),r.terrain.color.slice(b,b+3));
}
for(const z of [0,h]) for(let x=0;x<=w;x++) {
 const i=(z*(w+1)+x)*3;
 assert.equal(p[i],0);assert.equal(p[i+2],0);
 assert.equal(n[i+1],z===0?1:-1);
}
for(let i=0;i<idx.length;i+=3) {
 const a=idx[i]*3,b=idx[i+1]*3,c=idx[i+2]*3;
 const u=[p[b]-p[a],p[b+1]-p[a+1],p[b+2]-p[a+2]],v=[p[c]-p[a],p[c+1]-p[a+1],p[c+2]-p[a+2]];
 const cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
 assert.ok(cross.reduce((s,v,k)=>s+v*p[a+k],0)>0,'nondegenerate outward triangle');
}
assert.equal(r.skirt,null);
assert.throws(()=>terrain.build(data([1],1,1),{surface:'planet'}),/whole-world/);
""")


def test_planet_coordinate_lookup_in_both_hemispheres_and_at_dateline():
    run("""
const d=globe(Array(32).fill(100),8,4),m=terrain.build(d,{surface:'planet'});
assert.equal(terrain.cellAt(d,m,{x:0,y:0,z:50}).x,4);
assert.equal(terrain.cellAt(d,m,{x:50,y:0,z:0}).x,6);
assert.equal(terrain.cellAt(d,m,{x:-50,y:0,z:0}).x,2);
assert.equal(terrain.cellAt(d,m,{x:0,y:0,z:-50}).x,0);
assert.equal(terrain.cellAt(d,m,{x:0,y:50,z:0}).z,0);
assert.equal(terrain.cellAt(d,m,{x:0,y:-50,z:0}).z,3);
assert.equal(terrain.cellAt(d,m,{x:0,y:0,z:0}),null);
""")


def test_smoothing_preserves_sampled_coast_sign_and_periodic_neighbors():
    run("""
const d=globe([100,100,-1000,900,100,100,-1000,900],4,2);
const s=terrain.sampling(d,1);
for(let i=0;i<8;i++) assert.equal(s.heights[i]>0,d.fields.elevation[i]>0);
assert.ok(s.heights[0]>100,'wraps smoothing across longitude seam');
assert.equal(s.bilinear(s.heights,-.5,.5),s.bilinear(s.heights,3.5,.5));
""")


def test_ultra_mesh_memory_indices_and_display_range():
    run("""
const d=globe(Array(512*256).fill(100),512,256),r=terrain.build(d,{surface:'planet'});
let bytes=0;
for(const b of [r.terrain,r.water]) for(const v of Object.values(b)) bytes+=v.byteLength;
assert.ok(bytes<20000000);
assert.ok(r.terrain.index.some(v=>v>65535),'uses full-width indices');
assert.ok(r.terrain.index.every(v=>v<513*257));
for(const mode of ['natural','biomes','elevation','realms','temperature','rainfall']) {
 const m=terrain.build(globe([100,-100,300,500],2,2),{mode});
 assert.ok(m.terrain.color.every(v=>Number.isFinite(v)&&v>=0&&v<=1));
}
assert.throws(()=>terrain.build(data([1e8],1,1)),/display range/);
""")


def test_maximum_planet_has_shared_indices_closed_seam_and_bounded_buffers():
    run("""
const w=2048,h=1024,d=globe(Array.from({length:w*h},(_,i)=>400*Math.sin(i/w)),w,h);
const r=terrain.build(d,{surface:'planet'}), buffers=new Set();
for(const mesh of [r.terrain,r.water])for(const v of Object.values(mesh))buffers.add(v.buffer);
const bytes=Array.from(buffers).reduce((sum,b)=>sum+b.byteLength,0);
assert.ok(bytes<200*1024*1024);
assert.ok(bytes+r.surfaceColour.pixels.byteLength<212*1024*1024,'bounded colour plate without an extra UV buffer');
assert.equal(r.terrain.index,r.water.index,'share identical topology');
assert.equal(r.faces,w*(h-1)*2);
for(const z of [0,1,512,1023,1024]) {
 const a=z*(w+1)*3,b=(z*(w+1)+w)*3;
 assert.deepEqual(r.terrain.position.slice(a,a+3),r.terrain.position.slice(b,b+3));
 assert.deepEqual(r.terrain.normal.slice(a,a+3),r.terrain.normal.slice(b,b+3));
}
assert.throws(()=>terrain.build({schema_version:1,width:2048,height:2048}),/Invalid voxel grid/);
""")


def test_surface_colours_preserve_cell_classes_water_cues_and_wrapped_edges():
    run("""
const d=globe(Array(48).fill(100),8,6);
d.biomes=[{color:[120,160,80]},{color:[255,0,0]}];
d.fields.biome_id[18]=1;d.fields.lake[19]=1;
const before=JSON.stringify(d), r=terrain.build(d,{surface:'planet',mode:'biomes'}), t=r.surfaceColour;
const pixel=(x,z)=>Array.from(t.pixels.slice((z*t.width+x)*4,(z*t.width+x)*4+4));
assert.equal(t.categorical,true);
assert.deepEqual(pixel(3,3),[255,0,0,255],'a one-cell biome is not averaged away');
assert.deepEqual(pixel(4,3),[82,136,116,255],'a saved lake retains its cell-sized cue');
assert.deepEqual(pixel(0,3),pixel(8,3));assert.deepEqual(pixel(9,3),pixel(1,3));
for(const z of [0,1,6,7])for(let x=1;x<t.width;x++)assert.deepEqual(pixel(x,z),pixel(0,z));
assert.equal(JSON.stringify(d),before);
assert.equal(terrain.build(d,{surface:'planet',mode:'elevation'}).surfaceColour.categorical,false);
""")


def test_camera_range_contains_the_scene_with_precision_for_shallow_land():
    run("""
const mesh=terrain.build(globe(Array(32).fill(1),8,4),{surface:'planet'});
for(const z of [52,150,800]){
 const clip=terrain.clipRange(mesh,{x:0,y:0,z},{x:0,y:0,z:-1});
 assert.ok(clip.near>0&&clip.far>z+51);
 assert.ok(clip.near<z-51||clip.near===.05);
 // At close zoom only the front cap is visible; evaluate the deepest visible
 // surface (the tangent), rather than the occluded centre of the planet.
 const visibleDepth=z-mesh.radius*mesh.radius/z;
 const error=visibleDepth*visibleDepth*(clip.far-clip.near)/(clip.far*clip.near)/(2**24-1);
 assert.ok(error<.002,'depth resolution distinguishes land above water');
}
const landscape=terrain.build(data([100,-1000,1000,200],2,2));
const range=terrain.clipRange(landscape,{x:200,y:80,z:220},{x:0,y:0,z:-1});
assert.ok(range.far>220&&range.near>0);
""")


def test_colour_material_filters_shader_variants_and_texture_limit():
    run("""
const T=require('./web/vendor/three.min.js');require('./web/terrain-materials.js');
const d=globe(Array(48).fill(100),8,6), globeMesh=terrain.build(d,{surface:'planet',mode:'biomes'});
const settings={maxTextureSize:4096,anisotropy:8,texture:.5};
const a=AtlasTerrainMaterials.terrain(T,globeMesh,settings), plate=a.userData.colourPlate.value;
assert.equal(a.vertexColors,false);assert.equal(plate.magFilter,T.NearestFilter);
assert.equal(plate.minFilter,T.LinearMipmapLinearFilter);assert.equal(plate.anisotropy,8);
assert.equal(plate.colorSpace,T.SRGBColorSpace,'the sampler decodes the plate to linear');
assert.equal(plate.image.data,globeMesh.surfaceColour.pixels);
// Not material.map: three.js would copy it onto the shared shadow material.
assert.equal(a.map,null);
const b=AtlasTerrainMaterials.terrain(T,terrain.build(d),settings);
assert.notEqual(a.customProgramCacheKey(),b.customProgramCacheKey(),'flat and spherical UV programs must not alias');
// The chunks it patches must still exist in the bundled three.js.
const bundle=require('fs').readFileSync('./web/vendor/three.min.js','utf8');
for(const chunk of ['begin_vertex','map_fragment','color_fragment','dithering_fragment'])
 assert.ok(bundle.includes(`#include <${chunk}>`),chunk);
const shader={uniforms:{},vertexShader:'#include <begin_vertex>',fragmentShader:'#include <map_fragment>\\n#include <color_fragment>\\n#include <dithering_fragment>'};
a.onBeforeCompile(shader);
assert.equal(shader.uniforms.terrainColour.value,plate);
assert.ok(shader.fragmentShader.includes('textureGrad(terrainColour'));
assert.ok(!shader.fragmentShader.includes('mapTexelToLinear'),'removed in three.js r152');
assert.ok(!shader.fragmentShader.includes('#include <map_fragment>'));
assert.ok(shader.fragmentShader.includes('fwidth('));
const low=AtlasTerrainMaterials.terrain(T,globeMesh,{...settings,maxTextureSize:8});
assert.equal(low.userData.colourPlate.value,null);assert.equal(low.vertexColors,true);
""")


def test_ring_walls_use_the_same_horizontal_and_vertical_distance_at_one_times():
    run("""
const w=64,h=4;
const elevations=Array.from({length:w*h},(_,i)=>i<w || i>=w*(h-1) ? 50000 : 250);
const ring={...data(elevations,w,h),shape:'flat',edge:'ring',horizontal_span_km:16000};
for(const mesh of [terrain,geometry]) {
  const build=relief=>mesh.build(ring,{relief,smoothness:0});
  const r=build(1);
  assert.ok(Math.abs(r.max/r.depth - 50/1000) < .00001);
  assert.ok(Math.abs(build(2).max-2*r.max)<.00001);
  assert.ok(r.levels[w]>0);
}
""")
