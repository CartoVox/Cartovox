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
 * The stages are finer than the eras (growthStages): a hamlet, then the market town, the
 * eras between, and for a larger town its faubourgs out of the gates before its suburbs.
 *
 * Every cell keeps the era that reached it, and the rest of the planner (arterials,
 * districts, fill) builds the finished town on it as before. Pure and deterministic: the
 * grid, the seed and the eras give the same town, ties broken by cell index.
 */
import {travel,bridgeSpan,roughness,growFootprint,nearestBuildable} from './cartovox-city-footprint.js';
import * as Det from './cartovox-settlement-math.js';

/* A Chronicle founding whose title says the town was laid out, not grown. */
const LAID_OUT=/\b(laid out|planned|plantation|colony|colonia|chartered|bastide)\b/i;

/** Whether a town was laid out at its founding (a grid on its main road) rather than grown:
    the recipe's grid layout, or what the world's history says of its founding
    (recipe.worldContext.chronicle, world/city_chronicle.py): a town a Living History
    realm founded, or a Chronicle founding whose title says it was laid out. */
export function plannedTown(recipe){
 if(recipe?.layout==='grid')return true;
 const events=recipe?.worldContext?.chronicle?.events;
 return Array.isArray(events)&&events.some(e=>e?.founding&&(e.source==='living_history'&&e.kind==='founded'||LAID_OUT.test(String(e.title||''))));
}

/** Nucleus kinds, as the lore names them. */
export const NUCLEUS_KINDS=['harbour','ford','castle','temple','crossroads'];
/** How much cheaper (as a share of the cost) growth runs along a road in era k = 1, 2, 3…
    (the founding has none: a hamlet is a cluster, not a ribbon). */
export const RIBBON=[0,.9,.55,.35];
/** Half-width of a road's corridor, metres: a frontage lot and its yard either side. */
export const CORRIDOR_M=70;
/* A cell on a road's corridor (within CORRIDOR_M of its line): exp(-1). */
const GATE_NEAR=Det.exp(-1);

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
 * the ground rises enough to be worth holding; then a faith's seat (worldContext.faith_seat)
 * round its temple; else the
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
 if(recipe?.worldContext?.faith_seat)return {kind:'temple',point:[0,0],why:'a holy place'};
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

/* Each cell's nearness to the growth lines, exp(-(d/CORRIDOR_M)^2) (1 on a line, 0 far
   from every one), for the cells `ok` says may grow; computed once a town. */
function lineNearness(grid,lines,ok){
 const near=new Float32Array(grid.n);
 if(!lines.length)return near;
 for(let i=0;i<grid.n;i++){
  if(!ok(i))continue;
  const c=i%grid.cols,r=(i-c)/grid.cols,p=[grid.origin[0]+(c+.5)*grid.cell,grid.origin[1]+(r+.5)*grid.cell];
  let d=Infinity;
  for(const [a,b] of lines)d=Math.min(d,segmentDistance(p,a,b));
  const q=d/CORRIDOR_M;
  near[i]=q<4?Det.exp(-q*q):0;
 }
 return near;
}

/* Per-cell multiplier on the travel cost for a stage: the seed's roughness, cheaper
   along the growth lines by RIBBON[step]. */
function eraCost(grid,rough,near,step){
 const ribbon=RIBBON[Math.min(step,RIBBON.length-1)];
 if(!ribbon)return rough;
 const out=new Float32Array(grid.n);
 for(let i=0;i<grid.n;i++)out[i]=rough[i]*(1-ribbon*near[i]);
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

/** About how many people the hamlet a town began as held. */
export const HAMLET_PEOPLE=300;
/** The most people a first era holds and is still called a market town. */
export const MARKET_TOWN_PEOPLE=30000;

/**
 * The stages a town grew through: finer than its eras, each a part of one. The first era
 * begins as a hamlet (about HAMLET_PEOPLE people, never more than half the era) and the
 * rest of it is the market town; a town of more than 20,000 whose last era stands outside
 * any wall has its faubourgs strung along the roads out of the gates before its suburbs
 * fill the ground between them. Every other era is one stage. [{id, name, era (index),
 * part (of the era's ground)}]. The eras themselves (walls, densities, districts) are
 * untouched: a stage only says when a cell was built.
 */
export function growthStages(eras,population){
 const out=[];
 const lastWalled=eras.reduce((k,era,i)=>era.walled?i:k,-1);
 eras.forEach((era,k)=>{
  if(k===0){
   const people=Math.max(1,era.share*population);
   const part=Math.max(.05,Math.min(.5,HAMLET_PEOPLE/people));
   out.push({id:`${era.id}-hamlet`,name:'Hamlet',era:0,part});
   // An old town of more than a town's people was never a market town all its time: a city
   // of one era is a city, and a large first era of several keeps its own name.
   const name=era.name!=='Old town'?era.name:people<=MARKET_TOWN_PEOPLE?'Market town':eras.length>1?era.name:'City';
   if(eras.length>1||part<.5)out.push({id:era.id,name,era:0,part:1-part});
   return;
  }
  if(k===eras.length-1&&k>lastWalled&&population>20000){
   out.push({id:`${era.id}-faubourgs`,name:'Faubourgs',era:k,part:.25},{id:era.id,name:era.name,era:k,part:.75});
   return;
  }
  out.push({id:era.id,name:era.name,era:k,part:1});
 });
 return out;
}

/* How much cheaper growth runs along a road in stage s: none while the town is walled
   (it fills its circuit first) and none for the hamlet, then RIBBON's steps for the
   stages outside the gates, the faubourgs strung along the roads out of them. */
function ribbonStep(eras,stages,s){
 const lastWalled=eras.reduce((k,era,i)=>era.walled?i:k,-1);
 if(s===0||stages[s].era<=lastWalled)return 0;
 let step=0;
 for(let j=1;j<=s;j++)if(stages[j].era>lastWalled)step++;
 return step;
}

/**
 * Grow the town stage by stage. The town it grows into is the footprint the planner
 * always grew (growFootprint over `centres`, the market, a harbour, bridgeheads,
 * villages), or `footprint` ({inside, era}) when the caller has one: its ground, its
 * banks, its bridges and how many cells each era holds are as they were. What the stages
 * say is how the town got there: each takes its part of its era's cells in the order a
 * town grows (from `nucleus`, the edge outward, along its roads outside the walls), so the
 * first is the hamlet the town began as, not a ring. `stages` from growthStages unless
 * given; `planned` lays the founding out square on the main road. Returns {inside, era,
 * capacity, placed, reached, need} as growFootprint does, with `stage` (per cell, -1
 * outside), `stages`, `from` (the cell each was reached from), `nucleus`, `lines` and the
 * cells each stage added (`added`). `weight` (per cell) counts a stage's share in what
 * the cells hold rather than in cells: a town planned whole counts its buildings.
 */
export function growEras(grid,{nucleus,centres=[],population,eras,gross=1,links=[],seed=0,recipe=null,planned=false,stages=null,footprint=null,weight=null}){
 const cellHa=grid.cell*grid.cell/10000;
 if(!centres.length)centres=[{point:nucleus.point,start:0}];
 const whole=footprint||growFootprint(grid,{centres,population,eras,gross,links,seed});
 stages=stages||growthStages(eras,population);
 // How many cells each era holds: the footprint's own eras, or the counts given with a
 // footprint that has none (a town planned whole, cartovox-city-town-growth.js).
 const counts=Array.isArray(whole.counts)?[...whole.counts]:eras.map(()=>0);
 if(!Array.isArray(whole.counts))for(let i=0;i<grid.n;i++)if(whole.inside[i])counts[whole.era[i]]++;
 // Each stage's share of its era's cells, the era's last stage taking what is left.
 const want=stages.map(()=>0);
 eras.forEach((era,k)=>{
  const mine=stages.map((st,s)=>st.era===k?s:-1).filter(s=>s>=0);
  let left=counts[k];
  mine.forEach((s,j)=>{want[s]=j===mine.length-1?left:Math.min(left,Math.round(counts[k]*stages[s].part));left-=want[s];});
 });
 const era=new Int8Array(grid.n).fill(-1),stage=new Int8Array(grid.n).fill(-1),capacity=new Float32Array(grid.n),inside=new Uint8Array(grid.n);
 // The cell each was reached from (-1 for where a centre began): the way the town grew.
 const from=new Int32Array(grid.n).fill(-1);
 const rough=roughness(grid,seed),maxSpan=bridgeSpan(population);
 const bearings=roadBearings(recipe);
 const reach=Det.hypot(grid.cols*grid.cell,grid.rows*grid.cell);
 const others=centres.map(c=>c.point).filter(p=>Det.hypot(p[0]-nucleus.point[0],p[1]-nucleus.point[1])>grid.cell);
 const lines=growthLines(nucleus.point,bearings,others,reach);
 const added=stages.map(()=>0),got=stages.map(()=>0);
 const ok=i=>whole.inside[i]===1;
 let near=null;
 const nearness=()=>near||(near=lineNearness(grid,lines,ok));
 // What a stage's count is of: cells, or (`weight`, per cell) the buildings standing in them.
 const take=(i,s)=>{const k=stages[s].era;inside[i]=1;era[i]=k;stage[i]=s;capacity[i]=eras[k].density*cellHa;added[s]++;got[s]+=weight?weight[i]:1;};
 const start=nearestCell(grid,nucleus.point,ok);
 const done=(placed,reached)=>({inside,era,stage,stages,capacity,from,placed,reached,need:whole.need,nucleus,lines,added});
 if(start<0){
  // No ground at all: the footprint as it grew, each era one stage.
  return {...whole,stage:whole.era||new Int8Array(grid.n).fill(-1),stages:eras.map((e,k)=>({id:e.id,name:e.name,era:k,part:1})),from,nucleus,lines,added:counts};
 }
 for(let s=0;s<stages.length;s++){
  if(!want[s])continue;
  if(s===0&&planned){
   // The founding grid: as far as travel reaches from the nucleus (so it never jumps a
   // river or a cliff), in rectangle order.
   const near=travel(grid,[{cell:start,start:0}],{maxSpan,links,rough,allowed:ok});
   for(const i of plannedOrder(grid,nucleus.point,bearings[0]??0,near.done)){
    if(got[0]>=want[0])break;
    take(i,0);from[i]=near.pred[i];
   }
   continue;
  }
  const sources=[];
  if(!added.some(Boolean)){
   sources.push({cell:start,start:0});
   // A ford town begins at both ends of its crossing: the far bank's bridgehead is as old
   // as the market.
   if(nucleus.kind==='ford')for(const c of centres)if(c.kind==='bridgehead'){
    const cell=nearestCell(grid,c.point,ok);
    if(cell>=0)sources.push({cell,start:0});
   }
  }
  else{
   // The first stage outside the walls grows out of the gates: from where the town meets
   // its roads, not from its whole edge (else the faubourgs are a ring, not ribbons).
   const gates=ribbonStep(eras,stages,s)===1&&lines.length;
   for(let i=0;i<grid.n;i++)if(inside[i]&&(!gates||nearness()[i]>=GATE_NEAR))sources.push({cell:i,start:0});
   if(gates&&!sources.length)for(let i=0;i<grid.n;i++)if(inside[i])sources.push({cell:i,start:0});
   // The town's other centres begin growing after the founding: a harbour quarter, a
   // bridgehead over the river, a village the town will swallow (its head start kept).
   const first=stages.findIndex((st,j)=>j>0&&want[j]>0)===s;
   for(const c of centres){
    const cell=nearestCell(grid,c.point,ok);
    // (A ford's far bridgehead is the founding's other end: no later than the market.)
    const late=nucleus.kind==='ford'&&c.kind==='bridgehead'&&stages[s].era===0?0:(c.start||0)*(first?1:.5);
    if(cell>=0&&!inside[cell])sources.push({cell,start:late});
   }
  }
  const step=ribbonStep(eras,stages,s),cost=step?eraCost(grid,rough,nearness(),step):rough,taken=[];
  const run=travel(grid,sources,{maxSpan,links,rough:cost,allowed:ok,limit:i=>{
   if(!inside[i]){take(i,s);taken.push(i);}
   return got[s]>=want[s];
  }});
  for(const i of taken)from[i]=run.pred[i];
 }
 // Ground no stage's travel reached (cut off from every centre): its era's last stage,
 // each cell its own beginning.
 for(let i=0;i<grid.n;i++)if(ok(i)&&!inside[i]){
  const k=whole.era?whole.era[i]:eras.length-1;
  let s=stages.length-1;
  for(let j=0;j<stages.length;j++)if(stages[j].era===k)s=j;
  take(i,s);
 }
 let placed=0;
 for(let i=0;i<grid.n;i++)placed+=capacity[i];
 return done(placed,!(whole.need>0)||placed>=whole.need*.995);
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
    cell of stage k leads, through cells of stage k, to a cell of an earlier stage or to a
    centre the town grew from, never out of the footprint. The invariant that a town grows
    from its edge (over a bridge or a stair where the travel crossed one). */
export function erasGrowFromEdge(foot){
 for(let i=0;i<foot.inside.length;i++){
  if(!foot.inside[i])continue;
  const when=foot.stage||foot.era,k=when[i];
  let u=i,steps=0;
  while(foot.from[u]>=0&&steps++<foot.inside.length){
   const v=foot.from[u];
   if(!foot.inside[v]||when[v]>k)return false;
   if(when[v]<k)break;
   u=v;
  }
 }
 return true;
}
