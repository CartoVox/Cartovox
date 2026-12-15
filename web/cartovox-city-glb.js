/* SPDX-License-Identifier: MIT
 * CartoVox city as a 3D model (Delta V16): the plan's buildings, walls, towers, water and
 * ground as one binary glTF (GLB) for game engines, 3D printing and VTTs that take models.
 *
 *  - Each building is its footprint extruded from the lowest ground under it to its eaves
 *    (cartovox-city-oblique.js buildingHeight, the tilted view's own heights), under a
 *    gabled or hipped roof by its roof kind when its footprint has four corners (the long
 *    side carries the ridge), a flat one otherwise.
 *  - Town walls are boxes along their runs; towers and gatehouses are twelve-sided prisms.
 *  - The ground is a grid of the plan's own heights; lakes and the sea lie flat at their
 *    level.
 *  - Districts and lots are named nodes: a lot's node holds its buildings, so a game can
 *    pick a house by its lot. A city with more lots than LOT_NODES keeps one node a
 *    district.
 *
 * Positions are metres: x east and z south of the area's middle, y up from sea level, so a
 * glTF viewer shows it the right way round and the right size. No normals are written: by
 * the glTF specification a viewer shades each face flat, which is how a city of blocks
 * should look, and every vertex can be shared.
 *
 * cityGlb(view, {box}) runs in a tile worker (city-tile-worker.js 'glb'); glbFromModel is
 * the writer alone, which the tests read back.
 */
import {query} from './cartovox-city-index.js';
import {featureId} from './cartovox-city-doc.js';
import {buildingHeight,buildingUse,resolveRoofForm,faceColours} from './cartovox-city-oblique.js';
import {paintWorks} from './cartovox-city-art-works.js';
import {styleFor,parseColour} from './cartovox-city-art-styles.js';
import {buildingHole} from './cartovox-city-art-roofs.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/**
 * The city's ground in `box` for Explore in 3D (city-flythrough.js), on the model's own
 * ground grid: {width, height, spacing: [x, y] metres, heights: Float32Array (metres a
 * node, row by row from the north-west), water: Uint8Array (a node's water: 0 dry
 * ground, 1 the sea, 2 a lake, pond or river drawn as an outline), rivers: {starts:
 * Uint32Array, points: Float32Array} | null}. A river drawn as a line with a width is a
 * ribbon, four numbers a point (x and y in nodes, its width in metres, 1: no narrowing),
 * as world/flythrough.py packs a world's rivers; the viewer gives each water its own
 * smooth shore from these. The sea's floor stands below sea level, so the sea shows
 * wherever the city has one, and a lake or pond with a level lies flat at it.
 */
export function cityGround(view,{box}){
 const field=view.field,w=box[2]-box[0],h=box[3]-box[1],step=Math.max(2,Math.max(w,h)/GROUND_CELLS);
 const cols=Math.max(1,Math.ceil(w/step)),rows=Math.max(1,Math.ceil(h/step));
 const width=cols+1,height=rows+1,sx=w/cols,sy=h/rows;
 const heights=new Float32Array(width*height),water=new Uint8Array(width*height);
 for(let j=0;j<height;j++)for(let i=0;i<width;i++){
  const p=[box[0]+i*sx,box[1]+j*sy],k=j*width+i,body=field.waterAt(p);
  heights[k]=field.heightAt(p);
  if(!body||body.centreline)continue;
  water[k]=body.kind==='sea'?1:2;
  if(water[k]===1)heights[k]=Math.min(heights[k],-SEA_FLOOR_M);
  // Standing water lies flat at its level (the model's own water does too): the
  // viewer lays a lake's surface on its nodes' heights.
  else if(body.kind!=='river'&&body.kind!=='canal'&&Number.isFinite(body.level_m))heights[k]=body.level_m;
 }
 const starts=[0],points=[];
 for(const body of field.water){
  if(!body.centreline||body.centreline.length<2)continue;
  const line=body.centreline;
  if(!line.some(q=>q[0]>=box[0]-body.width_m&&q[0]<=box[2]+body.width_m&&q[1]>=box[1]-body.width_m&&q[1]<=box[3]+body.width_m))continue;
  for(const q of line)points.push((q[0]-box[0])/sx,(q[1]-box[1])/sy,body.width_m,1);
  starts.push(points.length/4);
 }
 const rivers=starts.length>1?{starts:Uint32Array.from(starts),points:Float32Array.from(points)}:null;
 return {width,height,spacing:[sx,sy],heights,water,rivers};
}

/** The sea's floor under the 3D view's sea, at least this far below sea level (metres). */
const SEA_FLOOR_M=1;

/** At most this many buildings in one model: past it, export the part on screen. */
export const MAX_BUILDINGS=250000;
/** Past this many lots in the area the lots are not nodes of their own. */
export const LOT_NODES=20000;
/** The ground grid's cells across the area's longer side, at most. */
const GROUND_CELLS=256;
/** Walls, towers and gatehouses, in metres (the tilted view's own). */
const WALL_M=8,TOWER_M=12,GATE_M=11;
/** A roof's rise over half its span: about 40 degrees. */
const PITCH=.84;
const STOREY_ROOF_M=1.8;
const PRISM_SIDES=12;
/** Materials, as linear-ish base colours. */
const MATERIALS=[
 ['Facade',[.82,.76,.66,1]],['Roof, tiled',[.55,.22,.15,1]],['Roof, flat',[.45,.45,.47,1]],
 ['Town wall',[.62,.6,.56,1]],['Ground',[.42,.5,.3,1]],['Water',[.22,.4,.58,1]],
 ['Square paving',[.78,.72,.58,1]],['Tree',[.2,.36,.18,1]],['Market stall',[.66,.36,.22,1]]];
const FACADE=0,ROOF=1,FLAT=2,STONE=3,GROUND=4,WATER=5,PAVING=6,TREE=7,STALL=8;

/* ---- geometry ---------------------------------------------------------------- */

/** A mesh being built: shared positions and, per material, triangle indices. */
class Mesh{
 constructor(){this.pos=[];this.tris=new Map();}
 vertex(x,y,z){this.pos.push(x,y,z);return this.pos.length/3-1;}
 /* A triangle facing `want` (a direction it should face, roughly): its winding is turned
    when it faces away, as glTF takes counter-clockwise faces as the front. */
 tri(material,a,b,c,want){
  const p=this.pos,ux=p[3*b]-p[3*a],uy=p[3*b+1]-p[3*a+1],uz=p[3*b+2]-p[3*a+2];
  const vx=p[3*c]-p[3*a],vy=p[3*c+1]-p[3*a+1],vz=p[3*c+2]-p[3*a+2];
  const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
  if(nx*nx+ny*ny+nz*nz<1e-12)return;
  let list=this.tris.get(material);
  if(!list)this.tris.set(material,list=[]);
  if(nx*want[0]+ny*want[1]+nz*want[2]<0)list.push(a,c,b);else list.push(a,b,c);
 }
 quad(material,a,b,c,d,want){this.tri(material,a,b,c,want);this.tri(material,a,c,d,want);}
 get empty(){return !this.tris.size;}
}

/** Twice the signed area of a ring of [x, z] points. */
function signedArea(ring){
 let s=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)s+=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];
 return s;
}

/** Triangles of a simple polygon (ear clipping): index triples into `ring`. */
export function triangulate(ring){
 const n=ring.length;
 if(n<3)return [];
 const ccw=signedArea(ring)>0,left=[...Array(n).keys()],out=[];
 const cross=(a,b,c)=>(ring[b][0]-ring[a][0])*(ring[c][1]-ring[a][1])-(ring[b][1]-ring[a][1])*(ring[c][0]-ring[a][0]);
 const inside=(p,a,b,c)=>{
  const d1=cross(a,b,p),d2=cross(b,c,p),d3=cross(c,a,p);
  return ccw?d1>0&&d2>0&&d3>0:d1<0&&d2<0&&d3<0;
 };
 let guard=n*n;
 while(left.length>3&&guard-->0){
  let clipped=false;
  for(let k=0;k<left.length;k++){
   const a=left[(k+left.length-1)%left.length],b=left[k],c=left[(k+1)%left.length];
   const turn=cross(a,b,c);
   if(ccw?turn<=0:turn>=0)continue;
   if(left.some(p=>p!==a&&p!==b&&p!==c&&inside(p,a,b,c)))continue;
   out.push([a,b,c]);left.splice(k,1);clipped=true;break;
  }
  if(!clipped)break;
 }
 if(left.length===3)out.push([left[0],left[1],left[2]]);
 return out;
}

/* One roof range: flat, gable, hip, turf, tent, cone or dome over a rectangle, in local x/z. */
function addRoofRange(mesh,ring,base,eaves,form,material){
 const n=ring.length;
 if(n<3)return;
 if(form==='flat'||form==='ruin'){
  const hi=ring.map(([x,z])=>mesh.vertex(x,eaves,z));
  for(const [a,b,c] of triangulate(ring))mesh.tri(material??FLAT,hi[a],hi[b],hi[c],[0,1,0]);
  return;
 }
 if(n!==4){
  const hi=ring.map(([x,z])=>mesh.vertex(x,eaves+1.2,z));
  for(const [a,b,c] of triangulate(ring))mesh.tri(material??FLAT,hi[a],hi[b],hi[c],[0,1,0]);
  return;
 }
 const area=signedArea(ring)/2,sign=area>0?1:-1;
 const e0=Math.hypot(ring[1][0]-ring[0][0],ring[1][1]-ring[0][1]),e1=Math.hypot(ring[2][0]-ring[1][0],ring[2][1]-ring[1][1]);
 const span=Math.min(e0,e1);
 const pitch=form==='cone'?1.2:form==='turf'?.95:form==='tent'?.55:PITCH;
 const rise=Math.min(span/2*pitch,Math.max(1.2,eaves-base-1.5));
 const hi=ring.map(([x,z])=>mesh.vertex(x,eaves,z));
 const mat=material??ROOF;
 if(form==='cone'){
  const cx=(ring[0][0]+ring[1][0]+ring[2][0]+ring[3][0])/4,cz=(ring[0][1]+ring[1][1]+ring[2][1]+ring[3][1])/4;
  const apex=mesh.vertex(cx,eaves+rise*1.25,cz);
  for(let i=0;i<4;i++)mesh.tri(mat,hi[i],hi[(i+1)%4],apex,[0,1,0]);
  return;
 }
 const k=e0>=e1?0:1,p=[0,1,2,3].map(i=>ring[(i+k)%4]),h=[0,1,2,3].map(i=>hi[(i+k)%4]);
 const mid=(a,b)=>[(a[0]+b[0])/2,(a[1]+b[1])/2];
 let r0=mid(p[3],p[0]),r1=mid(p[1],p[2]);
 const hipped=form==='hip'||form==='courtyard';
 if(hipped){
  const len=Math.hypot(r1[0]-r0[0],r1[1]-r0[1]),cut=Math.min(span/2,len/2-.05);
  if(cut>0){const ux=(r1[0]-r0[0])/len,uz=(r1[1]-r0[1])/len;r0=[r0[0]+ux*cut,r0[1]+uz*cut];r1=[r1[0]-ux*cut,r1[1]-uz*cut];}
 }
 const top0=mesh.vertex(r0[0],eaves+rise,r0[1]),top1=mesh.vertex(r1[0],eaves+rise,r1[1]);
 mesh.tri(mat,h[0],h[1],top1,[0,1,0]);mesh.tri(mat,h[0],top1,top0,[0,1,0]);
 mesh.tri(mat,h[2],h[3],top0,[0,1,0]);mesh.tri(mat,h[2],top0,top1,[0,1,0]);
 const outside=(a,b)=>{const dx=b[0]-a[0],dz=b[1]-a[1];return [sign*dz,0,-sign*dx];};
 mesh.tri(hipped?mat:FACADE,h[3],h[0],top0,outside(p[3],p[0]));
 mesh.tri(hipped?mat:FACADE,h[1],h[2],top1,outside(p[1],p[2]));
 if(form==='dome'){
  // Crossing dome crowning a church, cathedral, abbey or bathhouse.
  const cx=(r0[0]+r1[0])/2,cz=(r0[1]+r1[1])/2,rad=span*.42,domeTop=eaves+rise*1.45;
  const ringPts=[];
  for(let s=0;s<8;s++){const a=2*Math.PI*s/8;ringPts.push(mesh.vertex(cx+rad*Math.cos(a),eaves+rise*.75,cz+rad*Math.sin(a)));}
  const apex=mesh.vertex(cx,domeTop,cz);
  for(let s=0;s<8;s++)mesh.tri(mat,ringPts[s],ringPts[(s+1)%8],apex,[0,1,0]);
 }
}

/* One building: walls from `base` to the eaves and its roof. ring: [[x, z], ...] without
   the closing point. options: ranges (roof ranges in the same frame), hole (an open
   courtyard), material (roof material index), angle. */
function addBuilding(mesh,ring,base,height,roof,options={}){
 const n=ring.length,area=signedArea(ring)/2;
 if(n<3||Math.abs(area)<.5)return;
 const walls=Math.max(2.4,height-STOREY_ROOF_M),eaves=base+walls;
 const sign=area>0?1:-1;
 const lo=ring.map(([x,z])=>mesh.vertex(x,base,z)),hi=ring.map(([x,z])=>mesh.vertex(x,eaves,z));
 for(let i=0;i<n;i++){
  const j=(i+1)%n,dx=ring[j][0]-ring[i][0],dz=ring[j][1]-ring[i][1];
  mesh.quad(FACADE,lo[i],lo[j],hi[j],hi[i],[sign*dz,0,-sign*dx]);
 }
 if(options.hole?.length>=3){
  const h=options.hole,cx=h.reduce((s,p)=>s+p[0],0)/h.length,cz=h.reduce((s,p)=>s+p[1],0)/h.length;
  const l=h.map(([x,z])=>mesh.vertex(x,base,z)),u=h.map(([x,z])=>mesh.vertex(x,eaves,z));
  for(let i=0;i<h.length;i++){
   const j=(i+1)%h.length,mx=(h[i][0]+h[j][0])/2-cx,mz=(h[i][1]+h[j][1])/2-cz;
   mesh.quad(FACADE,l[i],l[j],u[j],u[i],[mx,0,mz]);
  }
 }
 const ranges=options.ranges||[];
 if(ranges.length){
  const angle=Number(options.angle)||0,u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
  for(const r of ranges){
   const pts=[[-r.w/2,-r.d/2],[r.w/2,-r.d/2],[r.w/2,r.d/2],[-r.w/2,r.d/2]].map(([a,b])=>[r.cx+u[0]*a+v[0]*b,r.cy+u[1]*a+v[1]*b]);
   addRoofRange(mesh,pts,base,eaves,roof==='courtyard'?'hip':roof,options.material);
  }
  return;
 }
 if(roof==='flat'||n!==4){
  const hi=ring.map(([x,z])=>mesh.vertex(x,eaves,z));
  for(const [a,b,c] of triangulate(ring))mesh.tri(options.material??(roof==='flat'?FLAT:ROOF),hi[a],hi[b],hi[c],[0,1,0]);
  return;
 }
 addRoofRange(mesh,ring,base,eaves,roof,options.material);
}

/** One building alone, for checking: {pos (x, y, z flat), tris: {material: indices}}. */
export function buildingMesh(ring,base,height,roof,options={}){
 const mesh=new Mesh();
 addBuilding(mesh,ring,base,height,roof,options);
 return {pos:mesh.pos,tris:Object.fromEntries(mesh.tris)};
}

/* A box along a wall's run from a to b ([x, z]), `width` thick, from each end's foot to
   `height` above the higher. */
function addWallRun(mesh,a,b,width,footA,footB,height){
 const len=Math.hypot(b[0]-a[0],b[1]-a[1]);
 if(len<.2)return;
 const nx=-(b[1]-a[1])/len*width/2,nz=(b[0]-a[0])/len*width/2,top=Math.max(footA,footB)+height;
 const corners=[[a[0]+nx,a[1]+nz,footA],[b[0]+nx,b[1]+nz,footB],[b[0]-nx,b[1]-nz,footB],[a[0]-nx,a[1]-nz,footA]];
 const lo=corners.map(([x,z,f])=>mesh.vertex(x,f-.5,z)),hi=corners.map(([x,z])=>mesh.vertex(x,top,z));
 const side=[nx,0,nz],back=[-nx,0,-nz],fore=[b[0]-a[0],0,b[1]-a[1]],aft=[a[0]-b[0],0,a[1]-b[1]];
 mesh.quad(STONE,lo[0],lo[1],hi[1],hi[0],side);
 mesh.quad(STONE,lo[2],lo[3],hi[3],hi[2],back);
 mesh.quad(STONE,lo[1],lo[2],hi[2],hi[1],fore);
 mesh.quad(STONE,lo[3],lo[0],hi[0],hi[3],aft);
 mesh.quad(STONE,hi[0],hi[1],hi[2],hi[3],[0,1,0]);
}

/* A solid bastion or ravelin: its plan ring extruded from the ground to its height. */
function addMass(mesh,ring,base,height,material=STONE){
 const n=ring.length;
 if(n<3)return;
 const lo=ring.map(([x,z])=>mesh.vertex(x,base-.5,z)),hi=ring.map(([x,z])=>mesh.vertex(x,base+height,z));
 for(let i=0;i<n;i++){
  const j=(i+1)%n,dx=ring[j][0]-ring[i][0],dz=ring[j][1]-ring[i][1];
  mesh.quad(material,lo[i],lo[j],hi[j],hi[i],[dz,0,-dx]);
 }
 for(const [a,b,c] of triangulate(ring))mesh.tri(material,hi[a],hi[b],hi[c],[0,1,0]);
}

/* A round tower or gatehouse: a twelve-sided prism standing on `foot`. */
function addPrism(mesh,[x,z],radius,foot,height,material=STONE){
 const lo=[],hi=[],ring=[];
 for(let k=0;k<PRISM_SIDES;k++){
  const a=2*Math.PI*k/PRISM_SIDES,p=[x+radius*Math.cos(a),z+radius*Math.sin(a)];
  ring.push(p);lo.push(mesh.vertex(p[0],foot-.5,p[1]));hi.push(mesh.vertex(p[0],foot+height,p[1]));
 }
 for(let k=0;k<PRISM_SIDES;k++){
  const j=(k+1)%PRISM_SIDES,m=[(ring[k][0]+ring[j][0])/2-x,0,(ring[k][1]+ring[j][1])/2-z];
  mesh.quad(material,lo[k],lo[j],hi[j],hi[k],m);
 }
 for(const [a,b,c] of triangulate(ring))mesh.tri(material,hi[a],hi[b],hi[c],[0,1,0]);
}

/** Base GLB material palette derived from a city look (lane F), keeping slot order 0..8. */
export function lookMaterials(styleId='plan'){
 const s=styleFor(styleId),faces=faceColours(styleId);
 const rgbaOf=colour=>{const p=parseColour(colour);return [p[0]/255,p[1]/255,p[2]/255,1];};
 const rgbOf=rgb=>[rgb[0]/255,rgb[1]/255,rgb[2]/255,1];
 return [
  ['Facade',rgbOf(faces.facade)],
  ['Roof, tiled',rgbaOf(s.materials?.tile?.base||s.roof)],
  ['Roof, flat',rgbaOf(s.materials?.lead?.base||s.stone)],
  ['Town wall',rgbOf(faces.wall)],
  ['Ground',rgbaOf(s.land)],
  ['Water',rgbaOf(s.water)],
  ['Square paving',rgbaOf(s.road)],
  ['Tree',rgbaOf(s.tree)],
  ['Market stall',rgbaOf(s.materials?.canvas?.base||s.roof)],
 ];
}

/* ---- the writer -------------------------------------------------------------- */

/**
 * A GLB from a model: {name, nodes: [{name, extras?, mesh?: Mesh, children?: [...]}]},
 * the root node first. Returns a Uint8Array.
 */
export function glbFromModel(model){
 const baseMats=model.baseMaterials||MATERIALS;
 const json={asset:{version:'2.0',generator:'CartoVox city'},scene:0,scenes:[{name:model.name,nodes:[0]}],
  nodes:[],meshes:[],accessors:[],bufferViews:[],buffers:[],
  materials:[...baseMats,...(model.extraMaterials||[])].map(([name,colour])=>({name,pbrMetallicRoughness:{baseColorFactor:colour,metallicFactor:0,roughnessFactor:.9},doubleSided:false}))};
 const chunks=[];
 let length=0;
 const view=(bytes,target)=>{
  const offset=length;
  chunks.push(bytes);
  length+=bytes.byteLength;
  const pad=(4-length%4)%4;
  if(pad){chunks.push(new Uint8Array(pad));length+=pad;}
  json.bufferViews.push({buffer:0,byteOffset:offset,byteLength:bytes.byteLength,target});
  return json.bufferViews.length-1;
 };
 const addNode=node=>{
  const index=json.nodes.length,out={name:node.name};
  json.nodes.push(out);
  if(node.extras)out.extras=node.extras;
  if(node.mesh&&!node.mesh.empty){
   const pos=Float32Array.from(node.mesh.pos),min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
   for(let i=0;i<pos.length;i++){const a=i%3;if(pos[i]<min[a])min[a]=pos[i];if(pos[i]>max[a])max[a]=pos[i];}
   json.accessors.push({bufferView:view(new Uint8Array(pos.buffer),34962),componentType:5126,count:pos.length/3,type:'VEC3',min,max});
   const position=json.accessors.length-1,primitives=[];
   for(const [material,list] of [...node.mesh.tris].sort((a,b)=>a[0]-b[0])){
    const indices=Uint32Array.from(list);
    json.accessors.push({bufferView:view(new Uint8Array(indices.buffer),34963),componentType:5125,count:indices.length,type:'SCALAR'});
    primitives.push({attributes:{POSITION:position},indices:json.accessors.length-1,material,mode:4});
   }
   json.meshes.push({name:node.name,primitives});
   out.mesh=json.meshes.length-1;
  }
  const children=(node.children||[]).map(addNode);
  if(children.length)out.children=children;
  return index;
 };
 addNode({name:model.name,extras:model.extras,children:model.nodes});
 json.buffers.push({byteLength:length});
 let text=new TextEncoder().encode(JSON.stringify(json));
 const jsonPad=(4-text.length%4)%4;
 if(jsonPad){const padded=new Uint8Array(text.length+jsonPad).fill(0x20);padded.set(text);text=padded;}
 const total=12+8+text.length+(length?8+length:0),out=new Uint8Array(total),data=new DataView(out.buffer);
 data.setUint32(0,0x46546c67,true);data.setUint32(4,2,true);data.setUint32(8,total,true);
 data.setUint32(12,text.length,true);data.setUint32(16,0x4e4f534a,true);out.set(text,20);
 if(length){
  let at=20+text.length;
  data.setUint32(at,length,true);data.setUint32(at+4,0x004e4942,true);at+=8;
  for(const bytes of chunks){out.set(bytes,at);at+=bytes.byteLength;}
 }
 return out;
}

/* ---- the city ---------------------------------------------------------------- */

function ringAt(t,i,ox,oy){
 const ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 // A ring may repeat its first point at its end.
 const a=ring[0],b=ring[ring.length-1];
 if(ring.length>1&&a[0]===b[0]&&a[1]===b[1])ring.pop();
 return ring;
}

/**
 * The city in `box` ([x0, y0, x1, y1], frame metres) as GLB bytes, with what it holds:
 * {bytes, buildings, lots, triangles}. Throws when the area holds more than
 * MAX_BUILDINGS buildings.
 */
export function cityGlb(view,{box,style='plan'}){
 const look=styleFor(style);
 const baseMaterials=lookMaterials(style);
 const field=view.field,cx=(box[0]+box[2])/2,cz=(box[1]+box[3])/2;
 const inBox=p=>p[0]>=box[0]&&p[0]<=box[2]&&p[1]>=box[1]&&p[1]<=box[3];
 const local=([x,y])=>[x-cx,y-cz];
 let buildings=0,lotCount=0;
 const found=[];
 for(const d of view.header.plan.districts){
  const indexed=view.chunks.get(d.id);
  if(!indexed)continue;
  const hits=query(indexed,'buildings',box[0],box[1],box[2],box[3]);
  buildings+=hits.length;
  found.push({d,indexed,hits});
  lotCount+=new Set(Array.from(hits,i=>indexed.chunk.buildings.lot[i])).size;
 }
 if(buildings>MAX_BUILDINGS)throw Error(t('{count} buildings are more than one model holds ({limit}): export the part on screen.',{count:buildings,limit:MAX_BUILDINGS}));
 const lotNodes=lotCount<=LOT_NODES,nodes=[];
 let triangles=0;
 const count=mesh=>{for(const list of mesh.tris.values())triangles+=list.length/3;return mesh;};

 // The ground: a grid of the plan's heights over the area.
 const w=box[2]-box[0],h=box[3]-box[1],step=Math.max(2,Math.max(w,h)/GROUND_CELLS);
 const cols=Math.max(1,Math.ceil(w/step)),rows=Math.max(1,Math.ceil(h/step)),ground=new Mesh(),grid=[];
 for(let r=0;r<=rows;r++)for(let c=0;c<=cols;c++){
  const x=Math.min(box[2],box[0]+c*step),y=Math.min(box[3],box[1]+r*step);
  grid.push(ground.vertex(x-cx,field.heightAt([x,y]),y-cz));
 }
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const a=r*(cols+1)+c;
  ground.quad(GROUND,grid[a],grid[a+1],grid[a+cols+2],grid[a+cols+1],[0,1,0]);
 }
 nodes.push({name:'Ground',mesh:count(ground)});

 // Standing water at its level: a lake, the sea.
 const water=new Mesh();
 for(const body of field.water){
  const level=Number.isFinite(body.level_m)?body.level_m:body.kind==='sea'?0:null;
  if(level===null||!body.polygon?.length||body.polygon.length>20000)continue;
  if(!body.polygon.some(inBox))continue;
  const ring=body.polygon.map(local),ids=ring.map(([x,z])=>water.vertex(x,level+.05,z));
  for(const [a,b,c] of triangulate(ring))water.tri(WATER,ids[a],ids[b],ids[c],[0,1,0]);
 }
 if(!water.empty)nodes.push({name:'Water',mesh:count(water)});

 // The town walls with their towers and gatehouses, as the plan draws them.
 if(!view.cache.walls)paintWorks({header:view.header,chunks:view.chunks,field,mpp:1},look,'full',box,view.cache);
 const works=new Mesh(),foot=p=>field.heightAt(p);
 for(const wall of view.cache.walls||[]){
  const pts=wall.closed?[...wall.points,wall.points[0]]:wall.points;
  for(let k=1;k<pts.length;k++){
   if(!inBox(pts[k-1])&&!inBox(pts[k]))continue;
   addWallRun(works,local(pts[k-1]),local(pts[k]),Math.max(1.5,wall.width),foot(pts[k-1]),foot(pts[k]),WALL_M);
  }
  for(const p of wall.towers||[])if(inBox(p))addPrism(works,local(p),Math.max(3,wall.width*1.05),foot(p),TOWER_M);
  for(const p of wall.gateAt||[])if(inBox(p))addPrism(works,local(p),Math.max(4,wall.width*1.5),foot(p),GATE_M);
 }
 for(const mass of view.cache.masses||[]){
  if(!mass.ring?.some(inBox))continue;
  const ring=mass.ring.map(local),base=Math.min(...mass.ring.map(foot));
  addMass(works,ring,base,Number(mass.height_m)||WALL_M);
 }
 if(!works.empty)nodes.push({name:'Town walls',mesh:count(works)});

 // The planned squares: a paved plate, a fountain basin, trees and, on market day, the
 // stalls, as the same simple forms the plan carries. They are one node, so a game can
 // find the life of the square without reading a district.
 {
  const squares=(view.header.plan?.squares||[]).filter(q=>q.furniture&&Array.isArray(q.ring)
   &&q.ring.length>=3&&q.ring.some(inBox));
  if(squares.length){
   const furniture=new Mesh(),baseOf=ring=>Math.min(...ring.map(foot));
   for(const square of squares){
    const ring=square.ring,f=square.furniture;
    addMass(furniture,ring.map(local),baseOf(square.ring),.12,PAVING);
    if(f.fountain?.point){
     const [x,y]=f.fountain.point,r=Math.max(1.4,Number(f.fountain.radius)||2.2),base=foot(f.fountain.point);
     addPrism(furniture,local([x,y]),r,base,.75,PAVING);
     addPrism(furniture,local([x,y]),r*.52,base+.55,.12,WATER);
    }
    for(const tree of f.trees||[])if(inBox(tree.point))
     addPrism(furniture,local(tree.point),Math.max(1.1,Number(tree.radius)||1.6),foot(tree.point),4.5,TREE);
    for(const stall of f.stalls||[]){
     if(!inBox(stall.point))continue;
     const a=Number(stall.angle)||0,u=[Math.cos(a),Math.sin(a)],v=[-u[1],u[0]],w=Number(stall.width)||4,d=Number(stall.depth)||2;
     const [x,y]=stall.point,corners=[[-w/2,-d/2],[w/2,-d/2],[w/2,d/2],[-w/2,d/2]]
      .map(([p,q])=>[x+u[0]*p+v[0]*q,y+u[1]*p+v[1]*q]);
     addMass(furniture,corners.map(local),foot(stall.point),2.1,STALL);
    }
   }
   nodes.push({name:'Square furniture',mesh:count(furniture)});
  }
 }

 // The buildings, a node a lot in a node a district, following the city's look.
 const districts=[],modelExtra={materials:[]};
 const matIndex=new Map();
 const ensureMaterial=name=>{
  if(!name||name==='default')return null;
  if(!matIndex.has(name)){
   const col=look.materials?.[name]?.base||look.roof||'#b07a5a',p=parseColour(col);
   matIndex.set(name,baseMaterials.length+modelExtra.materials.length);
   modelExtra.materials.push([name,[p[0]/255,p[1]/255,p[2]/255,1]]);
  }
  return matIndex.get(name);
 };
 for(const {d,indexed,hits} of found){
  if(!hits.length)continue;
  const c=indexed.chunk,t=c.buildings,[ox,oy]=c.origin,kinds=c.enums['buildings.kind']||[];
  const mats=c.enums['buildings.material']||['default'];
  const materialOf=(i,form)=>{
   if(form==='turf'&&look.materials?.turf)return ensureMaterial('turf');
   return ensureMaterial(mats[t.material[i]]||'default');
  };
  const byLot=new Map();
  for(const i of hits)(byLot.get(t.lot[i])||byLot.set(t.lot[i],[]).get(t.lot[i])).push(i);
  const meshOf=list=>{
   const mesh=new Mesh();
   for(const i of list){
    const ring=ringAt(t,i,ox,oy);
    if(ring.length<3)continue;
    const base=Math.min(...ring.map(p=>field.heightAt(p)));
    const area=Math.abs(signedArea(ring))/2;
    const ranges=[];
    for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++)ranges.push({cx:t.ranges[4*r]+ox-cx,cy:t.ranges[4*r+1]+oy-cz,w:t.ranges[4*r+2],d:t.ranges[4*r+3]});
    const hole=buildingHole(c,i)?.map(([x,z])=>[x-cx,z-cz]);
    const use=buildingUse(c,i);
    const form=resolveRoofForm(c,i,style,use);
    const material=materialOf(i,form),optIn=material!==null||!!hole||form==='courtyard'||form==='turf'||form==='dome'||form==='cone';
    addBuilding(mesh,ring.map(local),base,buildingHeight(kinds[t.kind[i]],t.storeys[i],area,use),form,
     optIn?{ranges,angle:t.angle[i],material,...(hole?{hole}:{})}:{});
   }
   return count(mesh);
  };
  const name=String(d.name||view.names?.[d.id]||d.id);
  if(!lotNodes){
   districts.push({name,extras:{cartovox_id:d.id},mesh:meshOf(hits)});
   continue;
  }
  const children=[];
  for(const [lot,list] of byLot){
   const serial=lot<c.lots.count?c.lots.serial[lot]:null;
   children.push(serial===null
    ?{name:`${name}: buildings in no lot`,mesh:meshOf(list)}
    :{name:`${name}: lot ${serial}`,extras:{cartovox_id:featureId(c.district||d.id,'lots',serial)},mesh:meshOf(list)});
  }
  districts.push({name,extras:{cartovox_id:d.id},children});
 }
 nodes.push({name:'Districts',children:districts});
 const bytes=glbFromModel({name:String(view.header.name||'City'),baseMaterials,extraMaterials:modelExtra.materials,
  extras:{units:'metres',axes:'x east, y up from sea level, z south of the middle of the area',area:box,style},nodes});
 return {bytes,buildings,lots:lotCount,triangles};
}
