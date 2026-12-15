// SPDX-License-Identifier: MIT
// The city shape suite through the real engine (docs/design/city-builder-v15.md §4, §8):
// each fixture's ground is handed to generateCity the way the city builder hands it a
// world's site (a field) plus the author's drawn edits (intent.terrainEdits), and the
// city that comes back is held to the fixture's `checks.engine` rules and to the
// invariants every city keeps (water discipline, the slope limit, no collapse).
//
//   const engine=await import('./tests/fixtures/city-shapes/engine.mjs');
//   const run=await engine.runShape('peninsula',300000);   // {metrics, failures, ms}
//
// The engine plans with the town centre at the frame's origin; a fixture's centre may
// stand elsewhere, so its ground and edits are moved to put the centre at [0, 0] and the
// city is read back in the fixture's own frame.
import {load,field as fixtureField,STAND_IN_DENSITY} from './shapes.mjs';
import {flatField,fieldToDocument,scanRing,BUILDABLE_SLOPE} from '../../../web/cartovox-city-terrain.js';
import {landmasses,shoreSegments} from '../../../web/cartovox-city-water.js';
import {generateCity} from '../../../web/cartovox-city.js';
import {decodeChunk} from '../../../web/cartovox-city-doc.js';
import {centroid} from '../../../web/cartovox-settlement-geom.js';

/* Every point of an edit moved by [dx, dy]. */
function moveEdit(edit,dx,dy){
 const out={...edit},move=p=>[p[0]+dx,p[1]+dy];
 if(edit.polygon)out.polygon=edit.polygon.map(move);
 if(edit.line)out.line=edit.line.map(move);
 if(edit.centre)out.centre=move(edit.centre);
 if(edit.extent)out.extent=[edit.extent[0]+dx,edit.extent[1]+dy,edit.extent[2],edit.extent[3]];
 return out;
}

/** The recipe a shape is planned with: a port on any sea or lake shore. */
export function shapeRecipe(fixture,population,seed=42){
 const port=fixture.edits.some(e=>e.op==='water');
 return {version:1,engine:'auto',seed,settlement:{name:fixture.name.replace(/(^|-)(\w)/g,(_,s,c)=>(s?' ':'')+c.toUpperCase()),population,temple:true,plaza:true,port}};
}

/**
 * The city input for a shape: its flat ground as the site's field and its edits as the
 * author's terrain edits, both moved so the town centre is the frame's origin.
 */
export function shapeInput(fixture,population,{seed=42}={}){
 const [cx,cy]=fixture.centre,[x,y,w,h]=fixture.extent;
 const base=flatField({extent:[x-cx,y-cy,w,h],cellM:fixture.cell_m,heightM:fixture.ground_m});
 const files=fieldToDocument(base);
 return {version:1,recipe:shapeRecipe(fixture,population,seed),terrain:{meta:files.meta,height:files.height,water:files.water},
  intent:{terrainEdits:fixture.edits.map(e=>moveEdit(e,-cx,-cy))}};
}

/* ---- reading a generated city back ------------------------------------------- */

function rings(chunk,cls,shift){
 const t=chunk[cls],[ox,oy]=chunk.origin,out=[];
 for(let i=0;i<t.count;i++){
  const ring=[];
  for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox+shift[0],t.coords[2*v+1]+oy+shift[1]]);
  out.push(ring);
 }
 return out;
}
/* A building's middle, as the fill judges it (the area centroid). */
const centroidOf=ring=>centroid(ring);
function inRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
/* The share of a ring's area in water, sampled on a 5 × 5 lattice over its box. */
function wetShare(f,ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 let n=0,wet=0;
 for(let j=0;j<5;j++)for(let i=0;i<5;i++){
  const p=[x0+(x1-x0)*(i+.5)/5,y0+(y1-y0)*(j+.5)/5];
  if(!inRing(p,ring))continue;
  n++;if(f.isWet(p))wet++;
 }
 return n?wet/n:(f.isWet(centroidOf(ring))?1:0);
}
const cellIndex=(f,p)=>{const c=f.cellOf(p);return c?c[1]*f.cols+c[0]:-1;};

/** The street segments of a city, bucketed for "is a street within d of p". */
function streetIndex(segments,bucket=50){
 const cells=new Map();
 segments.forEach((s,k)=>{
  for(let y=Math.floor(Math.min(s.a[1],s.b[1])/bucket);y<=Math.floor(Math.max(s.a[1],s.b[1])/bucket);y++)
   for(let x=Math.floor(Math.min(s.a[0],s.b[0])/bucket);x<=Math.floor(Math.max(s.a[0],s.b[0])/bucket);x++){
    const key=x*1e6+y;(cells.get(key)||cells.set(key,[]).get(key)).push(k);
   }
 });
 return {within(p,d){
  for(let y=Math.floor((p[1]-d)/bucket);y<=Math.floor((p[1]+d)/bucket);y++)for(let x=Math.floor((p[0]-d)/bucket);x<=Math.floor((p[0]+d)/bucket);x++)
   for(const k of cells.get(x*1e6+y)||[]){
    const {a,b}=segments[k],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
    if(Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)<=d)return true;
   }
  return false;
 }};
}
function segmentsCross(p,q,a,b){
 const d=(u,v,w)=>(v[0]-u[0])*(w[1]-u[1])-(v[1]-u[1])*(w[0]-u[0]);
 const d1=d(a,b,p),d2=d(a,b,q),d3=d(p,q,a),d4=d(p,q,b);
 return (d1>0)!==(d2>0)&&(d3>0)!==(d4>0);
}

// Mean absolute cosine to the contour. Each eligible segment contributes
// once. A flat street has no preferred direction and is excluded.
export function contourAlignment(field,segments){
 const r=field.cellM;
 let sum=0,n=0;
 for(const {a,b} of segments){
  const x=(a[0]+b[0])/2,y=(a[1]+b[1])/2,dx=b[0]-a[0],dy=b[1]-a[1];
  const gx=field.heightAt([x+r,y])-field.heightAt([x-r,y]);
  const gy=field.heightAt([x,y+r])-field.heightAt([x,y-r]);
  const length=Math.hypot(dx,dy),rise=Math.hypot(gx,gy);
  if(length===0||rise<=.05*2*r)continue;
  sum+=Math.abs(dx*gy-dy*gx)/(length*rise);
  n++;
 }
 return {contour_alignment:n?sum/n:null,sloping_segments:n};
}

/** A generated city read back in the fixture's frame. */
export function readCity(fixture,doc){
 const shift=fixture.centre,buildings=[],blocks=[],segments=[];
 const enumOf=(chunk,key,code)=>chunk.enums[key][code];
 for(const d of doc.header.plan.districts){
  const chunk=decodeChunk(doc.chunks.get(d.id));
  const people=chunk.extra.find(([name])=>name==='buildings.people')?.[2];
  rings(chunk,'buildings',shift).forEach((ring,i)=>buildings.push({ring,centre:centroidOf(ring),district:d.id,people:people?.[i]??0}));
  rings(chunk,'blocks',shift).forEach(ring=>blocks.push({ring,district:d.id}));
  rings(chunk,'streets',shift).forEach((line,i)=>{
   const role=enumOf(chunk,'streets.role',chunk.streets.role[i]),stepped=!!(chunk.streets.flags[i]&1);
   for(let k=1;k<line.length;k++)segments.push({a:line[k-1],b:line[k],role,stepped,district:d.id});
  });
 }
 const move=p=>[p[0]+shift[0],p[1]+shift[1]];
 const plan=doc.header.plan;
 return {buildings,blocks,segments,
  footprint:(plan.footprint||[]).map(r=>r.map(move)),
  bridges:(plan.bridges||[]).map(b=>({...b,a:move(b.a),b:move(b.b)})),
  harbours:(plan.harbours||[]).map(h=>({...h,point:move(h.point),shore:h.shore?move(h.shore):null})),
  stairs:(plan.arterials?.edges||[]).filter(e=>e.kind==='stair').map(e=>e.points.map(move)),
  districts:plan.districts.filter(d=>d.type!=='network'),
  centres:(plan.centres||[[0,0]]).map(move)};
}

/* ---- the rules ------------------------------------------------------------------- */

/** The footprint as a mask over the field's cells. */
function footprintMask(f,city){
 const mask=new Uint8Array(f.cols*f.rows);
 for(const ring of city.footprint){
  const inside=scanRing(ring,f.cols,f.rows,f.origin[0],f.origin[1],f.cellM);
  for(let i=0;i<mask.length;i++)if(inside[i])mask[i]=1;
 }
 return mask;
}
function regionMask(f,ring){return scanRing(ring,f.cols,f.rows,f.origin[0],f.origin[1],f.cellM);}

/* The landmass a point stands on, or the one nearest it within three cells. */
function landmassAt(f,labels,p){
 const c=f.cellOf(p);
 if(!c)return -1;
 for(let k=0;k<=3;k++)for(let dy=-k;dy<=k;dy++)for(let dx=-k;dx<=k;dx++){
  const cc=c[0]+dx,rr=c[1]+dy;
  if(cc<0||rr<0||cc>=f.cols||rr>=f.rows)continue;
  const l=labels[rr*f.cols+cc];if(l>=0)return l;
 }
 return -1;
}

/**
 * The checks on one generated city: the invariants of §4 and the fixture's own
 * `checks.engine` rules. Returns {metrics, failures}.
 */
export function checkCity(fixture,f,doc,{population}){
 const city=readCity(fixture,doc),metrics=contourAlignment(f,city.segments),failures=[];
 const build=f.buildableGrid(),water=f.waterGrid();
 const n=city.buildings.length;
 metrics.buildings=n;
 metrics.placed_share=+(doc.header.population.placed/population).toFixed(4);
 // No trial collapses: the city stands, and no district asked to house people is empty.
 if(!n)failures.push('no buildings');
 const empty=city.districts.filter(d=>(d.people_asked||0)>=2000&&!d.counts.buildings);
 metrics.empty_districts=empty.length;
 if(empty.length)failures.push(`${empty.length} districts asked for people hold no buildings`);
 // Water discipline: no house or block more than 5% in water.
 metrics.wet_buildings=city.buildings.filter(b=>wetShare(f,b.ring)>.05).length;
 metrics.wet_blocks=city.blocks.filter(b=>wetShare(f,b.ring)>.05).length;
 if(metrics.wet_buildings)failures.push(`${metrics.wet_buildings} buildings stand in water`);
 if(metrics.wet_blocks)failures.push(`${metrics.wet_blocks} blocks stand in water`);
 // The slope limit: no house unterraced on ground past it (dry, not buildable).
 metrics.steep_buildings=city.buildings.filter(b=>{const i=cellIndex(f,b.centre);return i>=0&&water[i]<0&&!build[i];}).length;
 if(metrics.steep_buildings)failures.push(`${metrics.steep_buildings} buildings above the slope limit (${BUILDABLE_SLOPE})`);
 metrics.patterns=[...new Set(city.districts.map(d=>d.pattern))].sort();
 const {labels,pieces}=landmasses(f),mask=footprintMask(f,city);
 const rules=fixture.checks.field;

 // Landmasses the city stands on with at least 20 ha of buildable ground in its footprint.
 const reach=new Map();
 for(let i=0;i<mask.length;i++)if(mask[i]&&build[i]&&labels[i]>=0)reach.set(labels[i],(reach.get(labels[i])||0)+1);
 const cellHa=f.cellM*f.cellM/1e4;
 const big=[...reach].filter(([,cells])=>cells*cellHa>=20).map(([id])=>id);
 const built=new Map();
 for(const b of city.buildings){const l=landmassAt(f,labels,b.centre);if(l>=0)built.set(l,(built.get(l)||0)+1);}
 // Which landmasses the bridges join, from the one the centre stands on.
 const joined=()=>{
  const home=landmassAt(f,labels,city.centres[0]),adj=new Map();
  for(const b of city.bridges){
   const la=landmassAt(f,labels,b.a),lb=landmassAt(f,labels,b.b);
   if(la<0||lb<0||la===lb)continue;
   (adj.get(la)||adj.set(la,new Set()).get(la)).add(lb);(adj.get(lb)||adj.set(lb,new Set()).get(lb)).add(la);
  }
  const seen=new Set([home]),queue=[home];
  while(queue.length)for(const m of adj.get(queue.pop())||[])if(!seen.has(m)){seen.add(m);queue.push(m);}
  return seen;
 };

 if(fixture.name==='peninsula'){
  const spit=regionMask(f,fixture.regions.spit);
  let capacity=0;for(let i=0;i<spit.length;i++)if(spit[i]&&build[i])capacity++;
  const capacityHa=capacity*cellHa,needHa=population/STAND_IN_DENSITY*100;
  metrics.spit_capacity_ha=Math.round(capacityHa);metrics.need_ha=Math.round(needHa);
  if(capacityHa>=needHa){
   metrics.on_spit_share=+(city.buildings.filter(b=>{const i=cellIndex(f,b.centre);return i>=0&&spit[i];}).length/Math.max(1,n)).toFixed(4);
   if(metrics.on_spit_share<.9)failures.push(`on the spit ${metrics.on_spit_share}`);
  }else{
   let filled=0;for(let i=0;i<spit.length;i++)if(spit[i]&&build[i]&&mask[i])filled++;
   metrics.spit_filled_share=+(filled/Math.max(1,capacity)).toFixed(4);
   if(metrics.spit_filled_share<.9)failures.push(`spit filled ${metrics.spit_filled_share}`);
  }
 }
 if(fixture.name==='delta'||fixture.name==='confluence'){
  // Every island (or bank) with 20 ha buildable in the footprint is built and bridged.
  const seen=joined();
  metrics.landmasses_in_footprint=big.length;
  metrics.landmasses_built=big.filter(id=>(built.get(id)||0)>0).length;
  metrics.landmasses_bridged=big.filter(id=>seen.has(id)).length;
  metrics.bridges=city.bridges.length;
  if(metrics.landmasses_built<big.length)failures.push(`${big.length-metrics.landmasses_built} islands in the footprint unbuilt`);
  if(metrics.landmasses_bridged<big.length)failures.push(`${big.length-metrics.landmasses_bridged} islands in the footprint not bridged`);
  if(rules.stand_in_crosses_channels&&population>=rules.stand_in_crosses_channels.from_people&&big.length<2)failures.push('the city stays on one island');
  if(rules.stand_in_landmasses_min&&population>=rules.stand_in_landmasses_min.from_people&&big.length<rules.stand_in_landmasses_min.min)failures.push(`the city on ${big.length} banks`);
 }
 if(fixture.name==='crescent-bay'){
  // ≥ 60% of the bay shore inside the footprint fronted by quays or streets.
  const bay=regionMask(f,fixture.regions.bay),streets=streetIndex(city.segments);
  let inside=0,front=0;
  const near=(p,cells)=>{for(let dy=-cells;dy<=cells;dy++)for(let dx=-cells;dx<=cells;dx++){const i=cellIndex(f,[p[0]+dx*f.cellM,p[1]+dy*f.cellM]);if(i>=0&&mask[i])return true;}return false;};
  for(const seg of shoreSegments(f))for(let i=1;i<seg.points.length;i++){
   const p=seg.points[i],k=cellIndex(f,p);
   if(k<0||!bay[k]||p[1]>1990||!near(p,3))continue;
   const len=Math.hypot(p[0]-seg.points[i-1][0],p[1]-seg.points[i-1][1]);
   inside+=len;if(streets.within(p,30))front+=len;
  }
  metrics.bay_shore_in_footprint_m=Math.round(inside);metrics.bay_shore_fronted_share=+(inside?front/inside:0).toFixed(4);
  metrics.harbours=city.harbours.length;
  if(metrics.bay_shore_fronted_share<.6)failures.push(`bay shore fronted ${metrics.bay_shore_fronted_share}`);
  if(!city.harbours.length)failures.push('no harbour');
 }
 if(fixture.name==='valley'){
  // Never a hilltop plan on a valley floor.
  if(city.districts.some(d=>d.pattern==='hilltop'))failures.push('a hilltop plan on the valley floor');
 }
 if(fixture.name==='island'){
  const island=regionMask(f,fixture.regions.island);
  metrics.on_island_share=+(city.buildings.filter(b=>{const i=cellIndex(f,b.centre);return i>=0&&island[i];}).length/Math.max(1,n)).toFixed(4);
  metrics.harbours=city.harbours.length;
  metrics.quay_m=Math.round(city.segments.filter(s=>s.role==='quay').reduce((sum,s)=>sum+Math.hypot(s.b[0]-s.a[0],s.b[1]-s.a[1]),0));
  if(metrics.on_island_share<.99)failures.push(`on the island ${metrics.on_island_share}`);
  if(!city.harbours.length)failures.push('no harbour');
  if(!metrics.quay_m)failures.push('no quays');
 }
 if(fixture.name==='lake-causeway'){
  const island=regionMask(f,fixture.regions.island);
  const onIsland=city.buildings.filter(b=>{const i=cellIndex(f,b.centre);return i>=0&&island[i];}).length;
  metrics.on_island=onIsland;metrics.off_island=n-onIsland;
  const ids=new Set();for(let i=0;i<island.length;i++)if(island[i]&&labels[i]>=0)ids.add(labels[i]);
  const causeways=city.bridges.filter(b=>{const la=landmassAt(f,labels,b.a),lb=landmassAt(f,labels,b.b);return la!==lb&&(ids.has(la)||ids.has(lb));});
  metrics.causeways=causeways.length;
  metrics.causeway_span_m=causeways.length?Math.round(Math.max(...causeways.map(b=>Math.hypot(b.b[0]-b.a[0],b.b[1]-b.a[1])))):null;
  // The island is built first: the town's centre stands on it, and the shore is built
  // only once the island is (nine tenths of its buildable ground in the footprint).
  const c=cellIndex(f,city.centres[0]);
  metrics.centre_on_island=c>=0&&!!island[c];
  let ground=0,covered=0;
  for(let i=0;i<island.length;i++)if(island[i]&&build[i]){ground++;if(mask[i])covered++;}
  metrics.island_filled_share=+(covered/Math.max(1,ground)).toFixed(4);
  if(!onIsland)failures.push('nothing built on the island');
  if(!metrics.centre_on_island)failures.push('the town centre is not on the island');
  if(metrics.off_island>n*.02&&metrics.island_filled_share<.9)failures.push(`the shore is built before the island (${metrics.island_filled_share})`);
  if(metrics.off_island>n*.02&&!causeways.length)failures.push('the shore is built without a causeway');
 }
 if(fixture.name==='cliff-harbour'){
  // Below the cliff only by a stair or a graded road; never a plain street up it.
  const cliffs=f.cliffs;
  const up=city.segments.filter(s=>!s.stepped&&s.role!=='bridge'&&cliffs.some(line=>line.some((p,k)=>k>0&&segmentsCross(s.a,s.b,line[k-1],p))));
  metrics.streets_up_the_cliff=up.length;
  metrics.stairs=city.stairs.length;
  metrics.below_cliff=city.buildings.filter(b=>b.centre[1]>340).length;
  metrics.harbours=city.harbours.length;
  if(up.length)failures.push(`${up.length} street segments climb the cliff unstepped`);
  if(metrics.below_cliff>0&&!metrics.stairs)failures.push('the shelf is built with no stair to it');
 }
 metrics.pieces=pieces.length;
 return {metrics,failures};
}

/** Generate one shape at one population and check it. */
export async function runShape(name,population,{seed=42,runner}={}){
 const fixture=load(name),f=fixtureField(fixture);
 const started=performance.now();
 const doc=await generateCity(shapeInput(fixture,population,{seed}),runner?{runner}:{});
 const ms=Math.round(performance.now()-started);
 const {metrics,failures}=checkCity(fixture,f,doc,{population});
 return {shape:name,population,ms,metrics,failures,diagnostics:doc.header.diagnostics};
}

/** Measure actual quick sites on the same editable sheet as the terrain tool.
 * Shore counts wet/dry cell edges, excluding the frame edge and the slit
 * which joins an island to the outer ring for storage. */
export async function runSite(id,population,seed=42){
 const {site}=await import('../../../web/cartovox-city-sites.js');
 const {blankGround}=await import('../../../web/city-editor.js');
 const {generateCity}=await import('../../../web/cartovox-city.js');
 const {fieldFromDocument}=await import('../../../web/cartovox-city-terrain.js');
 const {applyTerrainEdits}=await import('../../../web/cartovox-city-terrain-edit.js');
 const terrain=blankGround(population);
 const sheet=fieldFromDocument(terrain.meta,terrain.height,terrain.water);
 const cellM=terrain.meta.cell_m,extentM=terrain.meta.cols*cellM;
 const recipe={version:1,engine:'auto',seed,settlement:{name:id,population,temple:true,plaza:true}};
 const start=performance.now();
 const {terrainEdits}=site(id,{seed,extentM,cellM});
 const recipeMs=performance.now()-start;
 applyTerrainEdits(sheet,terrainEdits);
 const ms=performance.now()-start;
 const doc=await generateCity({version:1,recipe,intent:{terrainEdits},terrain});
 const {buildings,segments}=readCity({centre:[0,0]},doc),field=doc.terrain;
 const wet=field.waterGrid();
 let shore=0;
 for(let i=0;i<wet.length;i++){
  if(i%field.cols&&(wet[i]<0)!==(wet[i-1]<0))shore++;
  if(i>=field.cols&&(wet[i]<0)!==(wet[i-field.cols]<0))shore++;
 }
 const dry=buildings.filter(b=>!field.isWet(b.centre)).length;
 const patterns={};
 for(const d of doc.header.plan.districts)patterns[d.pattern]=(patterns[d.pattern]||0)+1;
 return {id,population,ms:+ms.toFixed(3),recipe_ms:+recipeMs.toFixed(3),patterns,...contourAlignment(field,segments),
  shore_m:shore*cellM,buildings:buildings.length,on_land:dry,placed:doc.header.population.placed};
}
