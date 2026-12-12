/* SPDX-License-Identifier: MIT
 * CartoVox city growth (CB2): a town grown era by era from where it began.
 *
 * The footprint grows in one sweep of travel cost from the plan's centres, and its eras
 * were that sweep's first fifteen per cent, the next thirty-five and so on: rings, whatever
 * the town's roads or ground did. The town it grows into stays as it was (its banks, its
 * bridges, its walls' circuit, the people each era houses); what changes is how it got
 * there. A town has a beginning, a nucleus the site gives it (a harbour on a navigable
 * shore, a ford where the road meets its river, a castle on the high ground by a seat, a
 * temple at a holy site, a crossroads where the high roads meet), and each era grows from
 * the town as the last one left it:
 *
 * - the founding era is a hamlet round the nucleus, compact; a planned town's founding is
 *   instead a rectangle squared on its main road, the grid it was laid out on;
 * - every later era spreads out from the edge, cheapest first by the same travel cost the
 *   footprint always used (slopes dear, water only at a bridge, cliffs only by a stair);
 *   once the walled eras are done it runs cheaper along the high roads and the desire
 *   lines to the town's other centres, so the faubourgs string out along the roads out of
 *   the gates before the ground between them fills (ribbon growth);
 * - a harbour quarter, a bridgehead or a swallowed village begins growing in the era after
 *   the founding (a ford town's far bridgehead in the founding itself: both ends of the
 *   crossing are as old as the ford).
 *
 * Every cell keeps the era that reached it, and the rest of the planner (arterials,
 * districts, fill) builds the finished town on it as before. Pure and deterministic: the
 * grid, the seed and the eras give the same town, ties broken by cell index.
 */
import {travel,bridgeSpan,roughness,growFootprint,nearestBuildable} from './cartovox-city-footprint.js';
import * as Det from './cartovox-settlement-math.js';

/** Nucleus kinds, as the lore names them. */
export const NUCLEUS_KINDS=['harbour','ford','castle','temple','crossroads'];
/** How much cheaper (as a share of the cost) growth runs along a road in era k = 1, 2, 3…
    (the founding has none: a hamlet is a cluster, not a ribbon). */
export const RIBBON=[0,.75,.55,.35];
/** Half-width of a road's corridor, metres: a frontage lot and its yard either side. */
export const CORRIDOR_M=70;

const deg=b=>b*Math.PI/180;
const unit=b=>[Det.sin(deg(b)),-Det.cos(deg(b))];

/** The recipe's high-road bearings, degrees clockwise from north (sea routes and railways left out). */
export function roadBearings(recipe){
 const out=[];
 for(const r of Array.isArray(recipe?.settlement?.roadBearings)?recipe.settlement.roadBearings:[]){
  const b=typeof r==='number'?r:Number(r?.bearing_deg);
  if(!Number.isFinite(b)||r?.kind==='sea'||r?.route_type==='railway')continue;
  out.push(((b%360)+360)%360);
 }
 return out;
}

/**
 * Where the town began, from its site: {kind, point, why}. `harbour` and `bridgeheads`
 * are the planner's own centres (harbourCentre, bridgeheadCentres); `field` the ground.
 * A port's harbour first; then a river at the centre or a road that crosses one (a ford
 * or bridge); then a seat's castle on the highest buildable ground near the centre, when
 * the ground rises enough to be worth holding; then a holy site's temple; else the
 * crossroads of its roads.
 */
export function chooseNucleus({recipe,field,grid,harbour=null,bridgeheads=[]}){
 const s=recipe?.settlement||{};
 if(harbour&&s.port)return {kind:'harbour',point:harbour.point,why:'a sheltered shore its boats could put in at'};
 const riverNear=(field?.water||[]).some(b=>(b.kind==='river'||b.kind==='canal')&&nearWater(field,b,300));
 if(bridgeheads.length||riverNear)return {kind:'ford',point:[0,0],why:'the place its road crossed the river'};
 if((s.capital||s.citadel)&&grid){
  const top=highGround(grid,[0,0],400);
  if(top)return {kind:'castle',point:top.point,why:'high ground worth holding'};
 }
 if(s.holySite||s.temple==='holy')return {kind:'temple',point:[0,0],why:'a holy place'};
 return {kind:'crossroads',point:[0,0],why:roadBearings(recipe).length>=2?'where its roads met':'its first well and market'};
}

function nearWater(field,body,reach){
 for(let r=0;r<=reach;r+=25)for(let k=0;k<16;k++){
  const a=k*Math.PI/8;
  if(field.waterAt?.([Det.cos(a)*r,Det.sin(a)*r])===body)return true;
 }
 return false;
}

/* The highest buildable cell within `reach` metres of `at`, when it stands at least 15 m
   over the cell at `at`; else null. */
function highGround(grid,at,reach){
 const c0=nearestBuildable(grid,at);
 if(c0<0)return null;
 const {cols,cell}=grid,steps=Math.ceil(reach/cell);
 const cc=c0%cols,rr=(c0-cc)/cols;
 let best=c0;
 for(let dy=-steps;dy<=steps;dy++)for(let dx=-steps;dx<=steps;dx++){
  const c=cc+dx,r=rr+dy;
  if(c<0||r<0||c>=cols||r>=grid.rows||dx*dx+dy*dy>steps*steps)continue;
  const i=r*cols+c;
  if(grid.buildable[i]===1&&grid.height[i]>grid.height[best])best=i;
 }
 if(grid.height[best]-grid.height[c0]<15)return null;
 const c=best%cols,r=(best-c)/cols;
 return {cell:best,point:[grid.origin[0]+(c+.5)*cell,grid.origin[1]+(r+.5)*cell]};
}

/* Distance from p to the segment a-b. */
function segmentDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy;
 const t=L?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L)):0;
 return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/**
 * The lines growth runs along: each high road out from the nucleus to the sheet's edge,
 * and a desire line from the nucleus to each other centre (the market, a harbour, a
 * bridgehead, a village). [[a, b]] in frame metres.
 */
export function growthLines(nucleus,bearings,centres,reach){
 const lines=bearings.map(b=>{const u=unit(b);return [nucleus,[nucleus[0]+u[0]*reach,nucleus[1]+u[1]*reach]];});
 for(const c of centres){
  if(Det.hypot(c[0]-nucleus[0],c[1]-nucleus[1])>1)lines.push([nucleus,c]);
 }
 return lines;
}

/* Per-cell multiplier on the travel cost for era k: the seed's roughness, cheaper along
   the growth lines by RIBBON[k]. */
function eraCost(grid,rough,lines,step){
 const ribbon=RIBBON[Math.min(step,RIBBON.length-1)];
 if(!ribbon||!lines.length)return rough;
 const out=new Float32Array(grid.n);
 for(let r=0;r<grid.rows;r++)for(let c=0;c<grid.cols;c++){
  const i=r*grid.cols+c,p=[grid.origin[0]+(c+.5)*grid.cell,grid.origin[1]+(r+.5)*grid.cell];
  let d=Infinity;
  for(const [a,b] of lines)d=Math.min(d,segmentDistance(p,a,b));
  const q=d/CORRIDOR_M,near=Det.exp(-q*q);
  out[i]=rough[i]*(1-ribbon*near);
 }
 return out;
}

/* The planned founding: buildable cells by their distance from the nucleus measured
   square to the main road (the larger of the two axis distances), so the founding is a
   rectangle on the road, laid out as a grid town is. */
function plannedOrder(grid,nucleus,bearing,reachable){
 const u=unit(bearing),v=[-u[1],u[0]],cells=[];
 for(let i=0;i<grid.n;i++){
  if(!reachable[i])continue;
  const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell-nucleus[0],y=grid.origin[1]+(r+.5)*grid.cell-nucleus[1];
  // Twice as long along the road as across it: the high street runs its length.
  cells.push([Math.max(Math.abs(x*u[0]+y*u[1])/2,Math.abs(x*v[0]+y*v[1])),i]);
 }
 cells.sort((p,q)=>p[0]-q[0]||p[1]-q[1]);
 return cells.map(p=>p[1]);
}

/* How much cheaper growth runs along a road in era k: none while the town is walled
   (it fills its circuit first), then RIBBON's steps for the eras outside the gates, the
   faubourgs strung along the roads out of them. */
function ribbonStep(eras,k){
 let walled=0;
 eras.forEach((era,i)=>{if(era.walled)walled=i;});
 return k<=walled?0:k-walled;
}

/**
 * Grow the town era by era. The town it grows into is the footprint the planner always
 * grew (growFootprint over `centres`, the market, a harbour, bridgeheads, villages): its
 * ground, its banks, its bridges and how many people each era houses are as they were.
 * What the eras now say is how the town got there: each era takes as many of those cells
 * as the sweep gave it, in the order a town grows (from `nucleus`, the edge outward, along
 * its roads outside the walls), so era 0 is the hamlet at its beginning, not a ring.
 * `planned` lays the founding out square on the main road. Returns growFootprint's answer
 * ({inside, era, capacity, placed, reached, need}) with `from` (the cell each was reached
 * from), `nucleus`, `lines` and, per era, the cells it added (`added`).
 */
export function growEras(grid,{nucleus,centres=[],population,eras,gross=1,links=[],seed=0,recipe=null,planned=false}){
 const cellHa=grid.cell*grid.cell/10000;
 if(!centres.length)centres=[{point:nucleus.point,start:0}];
 const whole=growFootprint(grid,{centres,population,eras,gross,links,seed});
 const counts=eras.map(()=>0);
 for(let i=0;i<grid.n;i++)if(whole.inside[i])counts[whole.era[i]]++;
 const era=new Int8Array(grid.n).fill(-1),capacity=new Float32Array(grid.n),inside=new Uint8Array(grid.n);
 // The cell each was reached from (-1 for where a centre began): the way the town grew.
 const from=new Int32Array(grid.n).fill(-1);
 const rough=roughness(grid,seed),maxSpan=bridgeSpan(population);
 const bearings=roadBearings(recipe);
 const reach=Det.hypot(grid.cols*grid.cell,grid.rows*grid.cell);
 const others=centres.map(c=>c.point).filter(p=>Det.hypot(p[0]-nucleus.point[0],p[1]-nucleus.point[1])>grid.cell);
 const lines=growthLines(nucleus.point,bearings,others,reach);
 const added=eras.map(()=>0);
 const ok=i=>whole.inside[i]===1;
 const take=(i,k)=>{inside[i]=1;era[i]=k;capacity[i]=eras[k].density*cellHa;added[k]++;};
 const done={inside,era,capacity,from,need:whole.need,nucleus,lines,added};
 const start=nearestCell(grid,nucleus.point,ok);
 if(start<0)return {...whole,...done,inside:whole.inside,era:whole.era,capacity:whole.capacity,placed:whole.placed,reached:whole.reached};
 for(let k=0;k<eras.length;k++){
  if(!counts[k])continue;
  if(k===0&&planned){
   // The founding grid: as far as travel reaches from the nucleus (so it never jumps a
   // river or a cliff), in rectangle order.
   const near=travel(grid,[{cell:start,start:0}],{maxSpan,links,rough,allowed:ok});
   for(const i of plannedOrder(grid,nucleus.point,bearings[0]??0,near.done)){
    if(added[0]>=counts[0])break;
    take(i,0);from[i]=near.pred[i];
   }
   continue;
  }
  const sources=[];
  if(!added.some(Boolean)){
   sources.push({cell:start,start:0});
   // A ford town begins at both ends of its crossing: the far bank's bridgehead is as old
   // as the market (with the head start the sweep always gave it).
   if(nucleus.kind==='ford')for(const c of centres)if(c.kind==='bridgehead'){
    const cell=nearestCell(grid,c.point,ok);
    if(cell>=0)sources.push({cell,start:c.start||0});
   }
  }
  else{
   for(let i=0;i<grid.n;i++)if(inside[i])sources.push({cell:i,start:0});
   // The town's other centres begin growing after the founding: a harbour quarter, a
   // bridgehead over the river, a village the town will swallow (its head start kept).
   for(const c of centres){
    const cell=nearestCell(grid,c.point,ok);
    if(cell>=0&&!inside[cell])sources.push({cell,start:(c.start||0)*(k===1?1:.5)});
   }
  }
  const cost=eraCost(grid,rough,lines,ribbonStep(eras,k)),taken=[];
  const run=travel(grid,sources,{maxSpan,links,rough:cost,allowed:ok,limit:i=>{
   if(!inside[i]){take(i,k);taken.push(i);}
   return added[k]>=counts[k];
  }});
  for(const i of taken)from[i]=run.pred[i];
 }
 // Ground no era's travel reached (cut off from every centre): the last era's, each cell
 // its own beginning.
 for(let i=0;i<grid.n;i++)if(ok(i)&&!inside[i])take(i,eras.length-1);
 let placed=0;
 for(let i=0;i<grid.n;i++)placed+=capacity[i];
 return {...done,placed,reached:placed>=whole.need*.995};
}

/* The cell of `ok` nearest `point` (ties by index), or -1. */
function nearestCell(grid,point,ok){
 const c0=Math.floor((point[0]-grid.origin[0])/grid.cell),r0=Math.floor((point[1]-grid.origin[1])/grid.cell);
 for(let ring=0;ring<Math.max(grid.cols,grid.rows);ring++){
  let best=-1,bestD=Infinity;
  for(let r=r0-ring;r<=r0+ring;r++)for(let c=c0-ring;c<=c0+ring;c++){
   if(Math.max(Math.abs(r-r0),Math.abs(c-c0))!==ring||c<0||r<0||c>=grid.cols||r>=grid.rows)continue;
   const i=r*grid.cols+c;
   if(!ok(i))continue;
   const d=(c-c0)*(c-c0)+(r-r0)*(r-r0);
   if(d<bestD){bestD=d;best=i;}
  }
  if(best>=0)return best;
 }
 return -1;
}

/** Whether every cell was reached from the town as it stood: following `from` from a
    cell of era k leads, through cells of era k, to a cell of an earlier era or to a
    centre the town grew from, never out of the footprint. The invariant that a town grows
    from its edge (over a bridge or a stair where the travel crossed one). */
export function erasGrowFromEdge(foot){
 for(let i=0;i<foot.inside.length;i++){
  if(!foot.inside[i])continue;
  const k=foot.era[i];
  let u=i,steps=0;
  while(foot.from[u]>=0&&steps++<foot.inside.length){
   const v=foot.from[u];
   if(!foot.inside[v]||foot.era[v]>k)return false;
   if(foot.era[v]<k)break;
   u=v;
  }
 }
 return true;
}
