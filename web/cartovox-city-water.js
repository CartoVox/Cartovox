/* SPDX-License-Identifier: MIT
 * CartoVox city water (Delta V15, Workstream B): water as a site, not an obstacle.
 * docs/design/city-builder-v15.md §6B.4 is the written form.
 *
 * Everything here reads a TerrainField (web/cartovox-city-terrain.js) and answers in
 * the city's frame (metres, x east, y south). It decides nothing about streets: it
 * offers the planner (A) the places water lets a city use, and the painter (D) the
 * banks and shores to draw.
 *
 *  - landmasses(field): dry ground in connected pieces, with their areas;
 *  - bridgeSites(field, opts): short, low-cost crossings of rivers, canals and narrow
 *    channels, at most one within `spacing` of another, each naming the two pieces of
 *    land it joins;
 *  - shoreSegments(field): every standing shore cut into runs classed quay, beach,
 *    marsh, cliff or bank;
 *  - harbourSites(field, opts): sheltered water beside a quayable shore, bay heads
 *    and the lee of headlands first;
 *  - riverBanks(field, body): a river's two banks as polylines;
 *  - canalLocks(field, body): where a canal's level must step;
 *  - siteRecipe(recipe, field): the field's water as the filled polygons today's
 *    settlement planner takes, so a district fill keeps off the site's water.
 */
import {BUILDABLE_SLOPE} from './cartovox-city-terrain.js';
import * as Det from './cartovox-settlement-math.js';

/** A bridge metre costs this many metres of level road. */
export const BRIDGE_COST_PER_M=12;
/** The longest crossing offered by default, metres. */
export const MAX_BRIDGE_SPAN_M=320;
/** Shore classes, in the order a planner prefers to front them. */
export const SHORE_CLASSES=['quay','beach','marsh','bank','cliff'];
const STANDING=new Set(['sea','lake','pond']);

/**
 * Dry ground in four-connected pieces. Returns {labels: Int32Array (-1 on water),
 * pieces: [{id, cells, area_m2, buildable_m2, box: [x0, y0, x1, y1]}]}, biggest first
 * by id order of discovery (row-major from the north-west).
 */
export function landmasses(field){
 if(field._landmasses)return field._landmasses;
 const {cols,rows,cellM}=field,water=field.waterGrid(),build=field.buildableGrid(),labels=new Int32Array(cols*rows).fill(-1),pieces=[];
 const stack=new Int32Array(cols*rows);
 for(let start=0;start<labels.length;start++){
  if(water[start]>=0||labels[start]>=0)continue;
  const id=pieces.length;let top=0,cells=0,buildable=0,c0=cols,c1=0,r0=rows,r1=0;
  stack[top++]=start;labels[start]=id;
  while(top){
   const i=stack[--top],c=i%cols,r=(i-c)/cols;
   cells++;buildable+=build[i];
   if(c<c0)c0=c;if(c>c1)c1=c;if(r<r0)r0=r;if(r>r1)r1=r;
   if(c>0&&labels[i-1]<0&&water[i-1]<0){labels[i-1]=id;stack[top++]=i-1;}
   if(c<cols-1&&labels[i+1]<0&&water[i+1]<0){labels[i+1]=id;stack[top++]=i+1;}
   if(r>0&&labels[i-cols]<0&&water[i-cols]<0){labels[i-cols]=id;stack[top++]=i-cols;}
   if(r<rows-1&&labels[i+cols]<0&&water[i+cols]<0){labels[i+cols]=id;stack[top++]=i+cols;}
  }
  const [ox,oy]=field.origin;
  pieces.push({id,cells,area_m2:cells*cellM*cellM,buildable_m2:buildable*cellM*cellM,
   box:[ox+c0*cellM,oy+r0*cellM,ox+(c1+1)*cellM,oy+(r1+1)*cellM]});
 }
 return field._landmasses={labels,pieces};
}

const RAYS=16;
const DIRS=Array.from({length:RAYS},(_,k)=>[Det.cos(k*2*Math.PI/RAYS),Det.sin(k*2*Math.PI/RAYS)]);

/** Dry cells beside water, each with the index of the body it faces. */
function shoreCells(field){
 const {cols,rows}=field,water=field.waterGrid(),out=[];
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const i=r*cols+c;
  if(water[i]>=0)continue;
  let body=-1;
  if(c>0&&water[i-1]>=0)body=water[i-1];
  else if(c<cols-1&&water[i+1]>=0)body=water[i+1];
  else if(r>0&&water[i-cols]>=0)body=water[i-cols];
  else if(r<rows-1&&water[i+cols]>=0)body=water[i+cols];
  if(body>=0)out.push([i,body]);
 }
 return out;
}

/**
 * Bridge candidates: from every shore cell, the shortest straight run across one
 * body of water to dry, buildable ground within `maxSpan`; then the cheapest kept, at
 * most one within `spacing` metres of another on either bank. A crossing counts when
 * it joins two pieces of land, or crosses a river or canal (a river bend is worth a
 * bridge though the land meets upstream).
 *
 * cost = span × BRIDGE_COST_PER_M plus the climb onto each bank. Returns
 * [{id, a, b, span, cost, body, kind, landmasses: [la, lb]}], cheapest first.
 */
export function bridgeSites(field,{maxSpan=MAX_BRIDGE_SPAN_M,spacing=120,kinds=null,bodies=null}={}){
 const {cols,rows,cellM}=field,water=field.waterGrid(),{labels}=landmasses(field);
 const widths=field.water.map(riverWidth);
 // A bridge lands on any dry ground off a cliff: a bank too steep to build on still
 // takes an abutment.
 const cost=field.costGrid(),build=Uint8Array.from(cost,v=>Number.isFinite(v)?1:0);
 const found=[],steps=Math.ceil(maxSpan/cellM)+1;
 for(const [i,body] of shoreCells(field)){
  const kind=field.water[body].kind;
  if(kinds&&!kinds.includes(kind))continue;
  if(bodies&&!bodies.includes(field.water[body].id))continue;
  if(!build[i])continue;
  const c=i%cols,r=(i-c)/cols;
  let best=null;
  for(const [dx,dy] of DIRS){
   // The first step must enter this body's water, and the run must stay in it.
   let k=1,j=-1,wet=false;
   for(;k<=steps;k++){
    const nc=Math.round(c+dx*k),nr=Math.round(r+dy*k);
    if(nc<0||nr<0||nc>=cols||nr>=rows){j=-1;break;}
    const n=nr*cols+nc;
    if(water[n]>=0){if(water[n]!==body){j=-1;break;}wet=true;continue;}
    j=wet?n:-1;break;
   }
   if(j<0||!build[j])continue;
   const span=k*cellM;
   if(!best||span<best.span)best={j,span};
  }
  // A river is crossed at least its own width: shorter runs clip the round end of a
  // line where two rivers meet, or hop a notch in one bank of a river drawn as a
  // polygon (a 40,000 city's river offered only 11 m hops, and they filled every slot).
  if(!best||widths[body]&&best.span<.8*widths[body])continue;
  const la=labels[i],lb=labels[best.j];
  if(la===lb&&kind!=='river'&&kind!=='canal')continue;
  const a=field.centre(c,r),b=field.centre(best.j%cols,Math.floor(best.j/cols));
  const climb=Math.abs(field.heightAt(a)-field.heightAt(b));
  found.push({a,b,span:Math.round(Det.hypot(b[0]-a[0],b[1]-a[1])*10)/10,cost:best.span*BRIDGE_COST_PER_M+climb*20,
   body:field.water[body].id,kind,landmasses:[la,lb]});
 }
 found.sort((p,q)=>p.cost-q.cost||p.a[0]-q.a[0]||p.a[1]-q.a[1]);
 const kept=[],near=(p,q)=>Det.hypot(p[0]-q[0],p[1]-q[1])<spacing;
 for(const site of found){
  if(kept.some(k=>(near(k.a,site.a)||near(k.a,site.b)||near(k.b,site.a)||near(k.b,site.b))))continue;
  kept.push({id:`bridge-${kept.length+1}`,...site});
 }
 return kept;
}

/**
 * A river's or canal's width in metres: its own, or for one drawn as a polygon its mean
 * width (twice its area over its outline). 0 for standing water and short scraps.
 */
export function riverWidth(body){
 if(body.kind!=='river'&&body.kind!=='canal')return 0;
 if(Number.isFinite(body.width_m))return body.width_m;
 const ring=body.polygon;
 if(!ring||ring.length<3)return 0;
 let twice=0,length=0;
 for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length];twice+=a[0]*b[1]-b[0]*a[1];length+=Det.hypot(b[0]-a[0],b[1]-a[1]);}
 return length>0?Math.abs(twice)/length:0;
}

/** The level of a standing body: its own, the sea's datum, or its lowest shore. */
function waterLevel(field,body){
 if(Number.isFinite(body.level_m))return body.level_m;
 if(body.kind==='sea')return 0;
 return null;
}

/**
 * Every standing shore (sea, lake, pond polygons) as classed runs. A shore point is
 * read on the land two cells in from the water:
 *  - cliff: steeper than 60% within 30 m of the water, or on a cliff line;
 *  - marsh: under a metre above the water 40 m inland, on ground under 2%;
 *  - beach: an open shore (more than 1.5 km of water out from it) on ground under 12%;
 *  - quay: any other shore a boat can come to, on ground under 25%;
 *  - bank: the rest (steep, but not a cliff).
 * Returns [{body, cls, points: [[x, y], ...], length_m}].
 */
export function shoreSegments(field,{step=null}={}){
 const out=[],cliffs=field.cliffGrid(),spacing=step??field.cellM*2;
 field.water.forEach(body=>{
  if(!STANDING.has(body.kind)||!body.polygon)return;
  const ring=body.polygon;let run=null;
  const level=waterLevel(field,body);
  for(let i=0;i<ring.length;i++){
   const a=ring[i],b=ring[(i+1)%ring.length],len=Det.hypot(b[0]-a[0],b[1]-a[1]);
   if(len<1e-6)continue;
   const n=Math.max(1,Math.round(len/spacing)),tx=(b[0]-a[0])/len,ty=(b[1]-a[1])/len;
   for(let k=0;k<n;k++){
    const p=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];
    // Land is to whichever side of the shore is dry.
    let nx=-ty,ny=tx;
    const probe=[p[0]+nx*field.cellM*2,p[1]+ny*field.cellM*2];
    if(field.isWet(probe)){nx=-nx;ny=-ny;}
    const land=[p[0]+nx*field.cellM*2,p[1]+ny*field.cellM*2];
    if(field.isWet(land)||!inside(field,land)){run=flush(out,run,body,null,p);continue;}
    const cls=classify(field,body,level,land,[nx,ny],cliffs);
    run=extend(out,run,body,cls,p);
   }
  }
  flush(out,run,body,null,null);
 });
 for(const seg of out)seg.length_m=Math.round(pathLength(seg.points)*10)/10;
 return out.filter(seg=>seg.points.length>=2);
}

function inside(field,p){const [x,y,w,h]=field.extent;return p[0]>=x&&p[1]>=y&&p[0]<=x+w&&p[1]<=y+h;}
function pathLength(points){let s=0;for(let i=1;i<points.length;i++)s+=Det.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]);return s;}
function extend(out,run,body,cls,p){
 if(run&&run.cls===cls){run.points.push(p);return run;}
 if(run){run.points.push(p);out.push(run);}
 return {body:body.id,cls,points:[p]};
}
function flush(out,run,body,_cls,p){
 if(run){if(p)run.points.push(p);out.push(run);}
 return null;
}

function classify(field,body,level,land,normal,cliffs){
 const cell=field.cellOf(land);
 if(cell&&cliffs[cell[1]*field.cols+cell[0]])return 'cliff';
 const h0=field.heightAt(land),h30=field.heightAt([land[0]+normal[0]*30,land[1]+normal[1]*30]);
 const near=Math.abs(h30-h0)/30;
 if(near>.6)return 'cliff';
 const water=level??h0-1;
 const h40=field.heightAt([land[0]+normal[0]*40,land[1]+normal[1]*40]);
 if(h40-water<1&&near<.02)return 'marsh';
 if(near<=.12&&fetch(field,land,[-normal[0],-normal[1]],1500)>=1500)return 'beach';
 if(near<=.25)return 'quay';
 return 'bank';
}

/** Metres of water out from p along d before land (up to `limit`). */
export function fetch(field,p,d,limit=3000){
 const step=Math.max(field.cellM,limit/150);
 let s=field.cellM*3;
 for(;s<limit;s+=step){
  const q=[p[0]+d[0]*s,p[1]+d[1]*s];
  if(!inside(field,q))return limit;
  if(!field.isWet(q))return s;
 }
 return limit;
}

/**
 * Sheltered water for a harbour. Candidates are water points a little off every quay
 * or beach run; each is scored by shelter (the share of 24 rays of `reach` metres that
 * meet land) and kept apart by `spacing`. Returns [{id, water, shore, shelter, fetch_m,
 * heading_rad, body}], most sheltered first: bay heads and the lee of headlands.
 */
export function harbourSites(field,{count=4,reach=1500,spacing=600,offset=null}={}){
 const segs=shoreSegments(field).filter(s=>s.cls==='quay'||s.cls==='beach');
 const off=offset??Math.max(30,field.cellM*4),found=[];
 for(const seg of segs){
  const stride=Math.max(1,Math.floor(seg.points.length/Math.max(1,seg.length_m/(spacing/3))));
  for(let i=0;i<seg.points.length;i+=stride){
   const p=seg.points[i],q=seg.points[Math.min(seg.points.length-1,i+1)],o=seg.points[Math.max(0,i-1)];
   const tx=q[0]-o[0],ty=q[1]-o[1],len=Det.hypot(tx,ty)||1;
   let nx=-ty/len,ny=tx/len;
   if(!field.isWet([p[0]+nx*off,p[1]+ny*off])){nx=-nx;ny=-ny;}
   const w=[p[0]+nx*off,p[1]+ny*off];
   if(!field.isWet(w))continue;
   let hits=0,open=0;
   for(let k=0;k<24;k++){
    const a=k*Math.PI/12,d=[Det.cos(a),Det.sin(a)],f=fetch(field,w,d,reach);
    if(f<reach)hits++;else open+=1;
   }
   found.push({water:w,shore:p,shelter:hits/24,fetch_m:fetch(field,w,[nx,ny],reach*2),heading_rad:Det.atan2(ny,nx),body:seg.body,open});
  }
 }
 found.sort((a,b)=>b.shelter-a.shelter||a.fetch_m-b.fetch_m||a.water[0]-b.water[0]);
 const kept=[];
 for(const site of found){
  if(kept.length>=count)break;
  if(kept.some(k=>Det.hypot(k.water[0]-site.water[0],k.water[1]-site.water[1])<spacing))continue;
  const {open,...rest}=site;
  kept.push({id:`harbour-${kept.length+1}`,...rest,shelter:Math.round(rest.shelter*1000)/1000});
 }
 return kept;
}

/** A river or canal's two banks, `bank` metres back from the water's edge. */
export function riverBanks(field,body,{bank=4}={}){
 if(!body.centreline)return null;
 const line=body.centreline,half=body.width_m/2+bank,left=[],right=[];
 for(let i=0;i<line.length;i++){
  const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],len=Det.hypot(b[0]-a[0],b[1]-a[1])||1;
  const nx=-(b[1]-a[1])/len,ny=(b[0]-a[0])/len;
  left.push([line[i][0]+nx*half,line[i][1]+ny*half]);
  right.push([line[i][0]-nx*half,line[i][1]-ny*half]);
 }
 return {left,right};
}

/**
 * Where a canal's water must step: walking its centreline, the level holds while the
 * ground stays within `step` metres of it and steps (a lock) where it does not.
 * Returns [{at: [x, y], from_m, to_m, rise_m}].
 */
export function canalLocks(field,body,{step=2,spacing=null}={}){
 if(!body.centreline)return [];
 const every=spacing??Math.max(field.cellM,10),locks=[],line=body.centreline;
 let level=null;
 for(let i=1;i<line.length;i++){
  const a=line[i-1],b=line[i],len=Det.hypot(b[0]-a[0],b[1]-a[1]),n=Math.max(1,Math.ceil(len/every));
  for(let k=i===1?0:1;k<=n;k++){
   const p=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];
   // The ground beside the cut, not the cut itself.
   const ground=field.heightAt(p);
   if(level===null){level=ground-1;continue;}
   if(Math.abs(ground-1-level)>step){
    const to=Math.round((ground-1)*10)/10;
    locks.push({at:p,from_m:Math.round(level*10)/10,to_m:to,rise_m:Math.round((to-level)*10)/10});
    level=ground-1;
   }
  }
 }
 return locks;
}

/** A centreline buffered to a filled ring `width` wide (square ends). */
export function bufferLine(line,width){
 const half=width/2,left=[],right=[];
 for(let i=0;i<line.length;i++){
  const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],len=Det.hypot(b[0]-a[0],b[1]-a[1])||1;
  const nx=-(b[1]-a[1])/len,ny=(b[0]-a[0])/len;
  left.push([line[i][0]+nx*half,line[i][1]+ny*half]);
  right.push([line[i][0]-nx*half,line[i][1]-ny*half]);
 }
 return [...left,...right.reverse()];
}

/**
 * The settlement recipe with the field's water as its author water: every standing
 * body and every river or canal (buffered to its width) as `coastlineGeometry`
 * polygons, and the recipe's own laid water turned off (`waterSystem.surface` none,
 * `oceanBearing` dropped), so the planner neither lays a second river nor builds on
 * the site's. The port flag and harbour size stay. Pure: the recipe is copied.
 */
export function siteRecipe(recipe,field){
 const out=structuredClone(recipe),polygons=[];
 for(const body of field.water){
  if(body.polygon)polygons.push(body.polygon.map(p=>[p[0],p[1]]));
  else if(body.centreline)polygons.push(bufferLine(body.centreline,body.width_m));
 }
 out.settlement={...out.settlement,coastlineGeometry:[...(out.settlement.coastlineGeometry||[]),...polygons]};
 delete out.settlement.oceanBearing;
 if(out.waterSystem)out.waterSystem={...out.waterSystem,surface:'none'};
 return out;
}

/** The slope limit the shore classes and bridge ends share with buildable(). */
export const SITE_SLOPE=BUILDABLE_SLOPE;
