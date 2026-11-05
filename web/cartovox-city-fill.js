/* SPDX-License-Identifier: MIT
 * CartoVox city district filler (Delta V15): today's settlement engine, given a district
 * to fill, writing one district chunk (cartovox-city-doc.js).
 *
 * Phase 0 fills one district equal to the whole town: the same street graph, blocks,
 * lots and buildings planTown() lays for the recipe, set out the way generate() sets out
 * its site water, plan axis and street pieces before it dresses the sheet. Only the
 * container is new. The dressing generate() adds afterwards (castle, wall circuit,
 * fields, woods, landmarks, water sources) belongs to the city engine's Dress stage and
 * is not in a v1 chunk.
 */
import {planTown} from './cartovox-settlement-town.js';
import {planSite,firstRadius} from './cartovox-settlement-site.js';
import {validateWaterSystem} from './cartovox-settlement-water.js';
import {partitionPathByPolygons,pathLength} from './cartovox-settlement-paths.js';
import {convexHull} from './cartovox-settlement-geom.js';
import {emptyChunk,packRings,encodeChunk,sha256Hex,chunkCounts,NONE,STREET_FLAGS,LOT_FLAGS} from './cartovox-city-doc.js';

/* generate()'s seeded draw (cartovox-settlement.js), so the plan axis it takes from the
   seed is the same axis here. */
function random(seed){let a=(seed^0x6d2b79f5)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}

const SHAPE_ARCHETYPE={round:'radial',rectangular:'crossroads',elongated:'linear',twin:'twin',clustered:'organic',organic:'organic',waterside:'harbour',hillside:'hilltop'};

/**
 * The options generate() hands planTown for a recipe: its site water, plan axis,
 * stretch along the waterfront, author water as obstacles and the asked-for plan.
 * Exported so a test can call planTown with exactly what the fill used.
 */
export function townOptions(recipe){
 const b=recipe.settlement,rng=random(recipe.seed);
 const angle=rng()*.65-.325+(recipe.worldContext?.design?.orientation_rad||0);
 const waterPlan=validateWaterSystem(recipe.waterSystem);
 const surfaceKind=waterPlan.surface!=='none'?waterPlan.surface:(b.oceanBearing!==undefined&&!b.coastlineGeometry?.length&&!b.waterContext?'coast':'none');
 const requestedShape=recipe.shape&&recipe.shape!=='auto'?recipe.shape:null;
 const requestedPlan=recipe.layout&&recipe.layout!=='auto'?recipe.layout:null;
 const shapes={...SHAPE_ARCHETYPE};
 if(requestedShape==='waterside'&&surfaceKind!=='coast'&&!b.port)shapes.waterside='linear';
 const archetype=requestedPlan||(requestedShape?shapes[requestedShape]:null)||undefined;
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const r0=firstRadius(recipe),sheetGuess=r0*1.8*(1.25+Math.max(1,recipe.agriculture?.countrysideDepth??1))+80;
 const siteBearing=surfaceKind==='coast'&&waterPlan.surface!=='coast'?b.oceanBearing:waterPlan.bearingDeg;
 const site=surfaceKind!=='none'?planSite(recipe,{...waterPlan,surface:surfaceKind,bearingDeg:siteBearing},{seed:recipe.seed,relief,sheetHalf:sheetGuess}):null;
 const axis=site?.kind==='river'?(waterPlan.bearingDeg*Math.PI/180-Math.PI/2)+(site.facing||0)+(random(recipe.seed^0x4a11)()-.5)*.3
  :site?(siteBearing*Math.PI/180+Math.PI)+(random(recipe.seed^0x4a11)()-.5)*.3:angle;
 const stretch=site?kind=>['linear','harbour','hilltop'].includes(kind)?null:site.kind==='river'?(site.straddle?[1.15,.87]:[1.3,.78]):[1.25,.8]:null;
 const obstacles=(b.coastlineGeometry||[]).map(polygon=>polygon.map(p=>Array.isArray(p)?[p[0],p[1]]:[p.x,p.y]));
 return {axis,site:site?site.at:null,stretch,obstacles,lockedStreets:[],archetype};
}

/* A uniform grid of boxes, for "which rings are near this segment". */
function boxGrid(rings,cell){
 const boxes=rings.map(ring=>{
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
  return [x0,y0,x1,y1];
 });
 const cells=new Map();
 boxes.forEach((b,i)=>{
  for(let y=Math.floor(b[1]/cell);y<=Math.floor(b[3]/cell);y++)for(let x=Math.floor(b[0]/cell);x<=Math.floor(b[2]/cell);x++){
   const key=x+','+y;
   (cells.get(key)||cells.set(key,[]).get(key)).push(i);
  }
 });
 return {near(lo,hi){
  const found=new Set();
  for(let y=Math.floor(lo[1]/cell);y<=Math.floor(hi[1]/cell);y++)for(let x=Math.floor(lo[0]/cell);x<=Math.floor(hi[0]/cell);x++)for(const i of cells.get(x+','+y)||[]){
   const b=boxes[i];
   if(b[0]<=hi[0]&&b[2]>=lo[0]&&b[1]<=hi[1]&&b[3]>=lo[1])found.add(i);
  }
  return [...found].sort((p,q)=>p-q).map(i=>rings[i]);
 }};
}

/* The street pieces generate() draws from a planned town: every graph edge but bridges
   and locked streets, every pruned spur cut where it runs into a block or a house, then
   the bridges. */
function streetPieces(town,village){
 const out=[],g=town.graph;
 for(let e=0;e<g.edgeCount;e++){
  const meta=g.emeta[e]||{};
  if(meta.role==='bridge'||meta.locked_id)continue;
  const cls=meta.kind||(g.eclass[e]>=6?'royal':g.eclass[e]>=5?'main':g.eclass[e]>=4?'town':g.eclass[e]>=2?'local':'trail');
  out.push({points:[g.point(g.ea[e]),g.point(g.eb[e])],cls,role:meta.role||'street',width:g.ewidth[e],
   flags:(meta.stepped?STREET_FLAGS.stepped:0)|(meta.follows_contour?STREET_FLAGS.followsContour:0)});
 }
 const grid=boxGrid([...town.blocks.map(x=>x.ring),...town.buildings.map(x=>x.ring)],64);
 for(const spur of town.spurs){
  const role=spur.props?.role;
  if(spur.props?.locked_id||role==='bridge')continue;
  const lo=[Math.min(spur.a[0],spur.b[0]),Math.min(spur.a[1],spur.b[1])],hi=[Math.max(spur.a[0],spur.b[0]),Math.max(spur.a[1],spur.b[1])];
  const near=grid.near(lo,hi);
  // A piece cut at a block's edge stops half a metre short of it.
  const cutEnd=(end,next)=>{
   if(Math.hypot(end[0]-spur.a[0],end[1]-spur.a[1])<1e-9||Math.hypot(end[0]-spur.b[0],end[1]-spur.b[1])<1e-9)return end;
   const d=Math.hypot(next[0]-end[0],next[1]-end[1])||1;
   return [end[0]+(next[0]-end[0])/d*.5,end[1]+(next[1]-end[1])/d*.5];
  };
  const parts=near.length?partitionPathByPolygons([spur.a,spur.b],near):null;
  const pieces=parts&&parts.wet.length?parts.dry.filter(piece=>pathLength(piece)>=3).map(piece=>[cutEnd(piece[0],piece.at(-1)),...piece.slice(1,-1),cutEnd(piece.at(-1),piece[0])]):[[spur.a,spur.b]];
  const approach=role==='approach';
  if(role==='quay'&&Math.hypot((spur.a[0]+spur.b[0])/2,(spur.a[1]+spur.b[1])/2)>town.builtRadius*1.05&&Math.min(Math.hypot(...spur.a),Math.hypot(...spur.b))>town.builtRadius)continue;
  for(const piece of pieces)out.push({points:piece,cls:role==='quay'?'town':approach?'main':'local',role:role==='quay'?'quay':approach?'approach':'lane',
   width:approach?Math.min(spur.props.width||6,village?4:5):3.5,flags:approach?STREET_FLAGS.approachSpur:0});
 }
 for(const bridge of town.bridges||[])out.push({points:[bridge.a,bridge.b],cls:bridge.cls>=6?'royal':bridge.cls>=5?'main':'town',role:'bridge',width:bridge.width,flags:0});
 return out;
}

/* Storeys by ward until the city engine accounts for people per building (Phase 1). */
const STOREYS={townhouse:3,craft:2,docks:2,gentry:2,manor:2,residential:2,slum:1,toft:1,temple:1,market:1};

function codeFor(chunk,key,value){
 const table=chunk.enums[key];
 let code=table.indexOf(value);
 if(code<0){table.push(value);code=table.length-1;}
 if(code>255)throw Error(`Too many kinds of ${key}.`);
 return code;
}

function boxOf(rings){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const ring of rings)for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return Number.isFinite(x0)?[x0,y0,x1,y1]:[-50,-50,50,50];
}

/**
 * Fill one district.
 * spec: {district, seed, recipe, boundary, pattern, density, ports}
 *  - recipe: today's settlement recipe v1 (population up to the city cap);
 *  - seed: the district seed; the whole-town district uses the city seed, so Phase 0
 *    plans exactly the town today's engine plans;
 *  - boundary: null for the whole town (Phase 0); a polygon once districts split;
 *  - pattern: 'auto' or a planSeed archetype;
 *  - density, ports: reserved for bounded districts.
 * Returns {chunk, water, bridges, footprint, bbox, people, report}.
 */
export function fillDistrict(spec){
 if(spec.boundary)throw Error('Filling a bounded district arrives with the district planner.');
 const recipe={...spec.recipe,seed:spec.seed>>>0};
 if(spec.pattern&&spec.pattern!=='auto')recipe.layout=spec.pattern;
 // spec.density and spec.ports are read once districts carry their own density and
 // share ports along arterials (Phase 1); the whole-town district has neither.
 const options=townOptions(recipe);
 const town=planTown(recipe,options);
 const village=town.village;
 const streets=streetPieces(town,village);
 const fabric=[...town.blocks.map(b=>b.ring),...town.buildings.map(b=>b.ring),...streets.map(s=>s.points)];
 const bbox=boxOf(fabric);
 const origin=[Math.round((bbox[0]+bbox[2])/2),Math.round((bbox[1]+bbox[3])/2)];
 const chunk=emptyChunk(spec.district,origin);
 const serials=n=>Uint32Array.from({length:n},(_,i)=>i);

 // Streets.
 {
  const packed=packRings(streets.map(s=>s.points),origin),n=streets.length;
  const t=chunk.streets;
  Object.assign(t,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(n),
   class:Uint8Array.from(streets,s=>codeFor(chunk,'streets.class',s.cls)),
   role:Uint8Array.from(streets,s=>codeFor(chunk,'streets.role',s.role)),
   flags:Uint8Array.from(streets,s=>s.flags),width:Float32Array.from(streets,s=>s.width)});
 }
 // Blocks, and the index each lot refers to.
 const blockIndex=new Map(town.blocks.map((b,i)=>[b.id,i]));
 {
  const packed=packRings(town.blocks.map(b=>b.ring),origin),n=town.blocks.length;
  Object.assign(chunk.blocks,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(n),
   ward:Uint8Array.from(town.blocks,b=>codeFor(chunk,'blocks.ward',b.ward))});
 }
 const lotIndex=new Map(town.lots.map((l,i)=>[l.id,i]));
 {
  const packed=packRings(town.lots.map(l=>l.ring),origin),n=town.lots.length;
  Object.assign(chunk.lots,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(n),
   block:Uint32Array.from(town.lots,l=>blockIndex.get(l.block)??NONE),
   flags:Uint8Array.from(town.lots,l=>l.frontage?LOT_FLAGS.frontage:0)});
 }
 {
  const list=town.buildings,n=list.length,packed=packRings(list.map(b=>b.ring),origin);
  const rangeOffsets=new Uint32Array(n+1);
  let total=0;
  list.forEach((b,i)=>{total+=(b.ranges||[]).length;rangeOffsets[i+1]=total;});
  const ranges=new Float32Array(total*4);
  let k=0;
  for(const b of list)for(const r of b.ranges||[]){ranges[k++]=r.cx-origin[0];ranges[k++]=r.cy-origin[1];ranges[k++]=r.w;ranges[k++]=r.d;}
  Object.assign(chunk.buildings,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(n),
   lot:Uint32Array.from(list,b=>lotIndex.get(b.lot)??NONE),
   kind:Uint8Array.from(list,b=>codeFor(chunk,'buildings.kind',b.church?'church':b.ward==='market'?'stall':'house')),
   storeys:Uint8Array.from(list,b=>b.church?1:STOREYS[b.ward]||1),
   roof:Uint8Array.from(list,b=>codeFor(chunk,'buildings.roof',b.roof||'gable')),
   material:new Uint8Array(n),angle:Float32Array.from(list,b=>b.angle||0),range_offsets:rangeOffsets,ranges});
 }
 for(const cls of ['streets','blocks','lots','buildings','props'])chunk.next_serial[cls]=chunk[cls].count;

 // The site water the plan stood beside, and water the author drew.
 const water=[];
 for(const [i,body] of (town.site?.bodies||[]).entries()){
  const ring=body.ring;
  if(!ring||ring.length<3)continue;
  water.push({id:`site-${i+1}`,kind:body.kind==='coast'?'sea':body.kind==='lake'?'lake':'river',polygon:ring.map(p=>[p[0],p[1]]),source:'site',...(body.name?{name:String(body.name).slice(0,80)}:{})});
 }
 options.obstacles.forEach((ring,i)=>water.push({id:`authored-${i+1}`,kind:'lake',polygon:ring,source:'authored'}));
 const bridges=(town.bridges||[]).map((bridge,i)=>({id:`${spec.district}:bridge:${i}`,a:[bridge.a[0],bridge.a[1]],b:[bridge.b[0],bridge.b[1]],width:bridge.width}));
 const footprint=town.blocks.length?convexHull(town.blocks.flatMap(b=>b.ring)):[];
 const density=recipe.settlement.urbanDensity||(village?4:8);
 return {
  chunk,water,bridges,footprint,bbox,
  people:Math.min(recipe.settlement.population,Math.round(town.buildings.length*density)),
  report:{archetype:town.archetype,detail_band:town.band,plan_radius_m:town.radius,built_radius_m:Math.round(town.builtRadius),
   calibration:town.calibration,notes:town.notes||[],gardened_blocks:town.gardened||0},
 };
}

/* JSON with its keys sorted, so the same spec always hashes the same. */
function canonical(value){
 if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
 if(value&&typeof value==='object')return '{'+Object.keys(value).sort().filter(k=>value[k]!==undefined).map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';
 return JSON.stringify(value);
}

/**
 * Fill one district and encode its chunk: what a worker hands back. `bytes` is the raw
 * chunk (transferable), `sha256` its digest, `input_hash` the digest of the spec, so a
 * district whose inputs did not change need not be filled again.
 */
export async function fillDistrictBytes(spec){
 const result=fillDistrict(spec);
 const bytes=encodeChunk(result.chunk);
 const {chunk,...rest}=result;
 return {...rest,district:spec.district,bytes,sha256:await sha256Hex(bytes),
  input_hash:await sha256Hex(new TextEncoder().encode(canonical(spec))),counts:chunkCounts(chunk)};
}
