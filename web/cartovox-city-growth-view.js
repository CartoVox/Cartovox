/* SPDX-License-Identifier: MIT
 * CartoVox city growth (CB2): a city read stage by stage from the growth its plan keeps.
 *
 * A plan that grew (cartovox-city-growth-sim.js, cartovox-city-town-growth.js) keeps its
 * stages and the stage of every cell of its grid (plan.growth). This reads the finished
 * city back through them: each building stands from the stage of the cell its middle is
 * in, a block from its first building, a street from the earliest ground it runs over,
 * and a wall from the last stage of its era (a hamlet has no wall), or from the stage the
 * history dates its walls in, when that is later. Nothing is drawn
 * that the plan does not have, so an earlier stage shows less of the city, never another
 * city:
 *
 * - a hall (a guild's, the town's) on the hamlet's ground was raised when there was a
 *   town to have one, in the next stage;
 * - a sack or a fire the world's history dates in a stage (recipe.worldContext.chronicle)
 *   leaves a burnt quarter for that stage, rebuilt by the next: the buildings standing
 *   nearest one the event's own hash picks, a fifth of the town.
 *
 * Pure and deterministic; no DOM.
 */
import {decodeChunk} from './cartovox-city-doc.js';
import {decodeCells} from './cartovox-city-footprint.js';
import * as Det from './cartovox-settlement-math.js';

/* FNV-1a over a string's UTF-16 units: which building a dated event's quarter centres on. */
function hash32(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h>>>0;
}

/** Building kinds raised no earlier than the stage after the hamlet. */
export const TOWN_KINDS=new Set(['hall']);
/** The share of the standing town a sack or a fire burns. */
export const BURNT_SHARE=.2;
/* What says a dated event burnt the town: a Living History sack, or a title that says so. */
/* What says a dated event raised the town's walls. */
const WALLED=/\b(walls?|walled|fortified|fortifications)\b/i;
const BURNS=/\b(sack|sacked|sacking|burn|burns|burned|burnt|fire|razed|razing|plunder|plundered|pillage|pillaged)\b/i;

/** Whether the history's event burnt the town (a sack, a fire). */
export function burns(event){
 return event?.kind==='sacked'||BURNS.test(String(event?.title||''));
}

/** Whether a plan keeps a growth this can read. */
export function hasStages(plan){
 const g=plan?.growth;
 return !!g&&Array.isArray(g.stages)&&g.stages.length>0&&typeof g.cells==='string'&&!!g.grid&&Number.isInteger(g.grid.cols)&&Number.isInteger(g.grid.rows);
}

const wallLine=w=>w?.ring||w?.circuit||w?.points||w?.polygon||w?.line||null;
const centroid=(coords,offsets,i,[ox,oy])=>{
 let x=0,y=0,n=0;
 for(let v=offsets[i];v<offsets[i+1];v++){x+=coords[2*v];y+=coords[2*v+1];n++;}
 return n?[x/n+ox,y/n+oy]:[ox,oy];
};
const ringOf=(coords,offsets,i,[ox,oy])=>{
 const r=[];
 for(let v=offsets[i];v<offsets[i+1];v++)r.push([coords[2*v]+ox,coords[2*v+1]+oy]);
 return r;
};

/**
 * The city's stages. `doc` a city document whose plan hasStages; `cache` a Map of decoded
 * chunks by district id ({sha, chunk}). Returns {stages: [{id, name, era, people,
 * buildings, built, walls, burnt}], total, later(k) → {rings, lines}, burntAt(k) →
 * [ring]}, where `built` is how many buildings the stage raised and `burnt` the number a
 * dated sack or fire burnt in it (0 when none).
 */
export function readStages(doc,{cache=new Map(),events=[],years=null,index=null}={}){
 const header=doc.header,plan=header.plan,g=plan.growth,G=g.grid,n=G.cols*G.rows;
 const cellStage=decodeCells(g.cells,n)||new Int8Array(n).fill(-1);
 const count=g.stages.length,last=count-1;
 // The last stage of each era: when its wall went up.
 const lastOfEra=new Map();
 g.stages.forEach((st,s)=>lastOfEra.set(st.era,s));
 const stageAt=p=>{
  const c=Math.floor((p[0]-G.origin[0])/G.cell_m),r=Math.floor((p[1]-G.origin[1])/G.cell_m);
  return c>=0&&r>=0&&c<G.cols&&r<G.rows?cellStage[r*G.cols+c]:-1;
 };
 const districts=plan.districts.filter(d=>d.type!=='network'&&!d.place);
 // A district's own fallback: the last stage of its era (a cell the grid does not cover).
 const fallback=d=>d.era&&lastOfEra.has(d.era)?lastOfEra.get(d.era):last;
 const decode=d=>{
  const bytes=doc.chunks.get(d.id);
  if(!bytes)return null;
  if(bytes.chunk)return bytes.chunk; // Already decoded by the world map's tile worker.
  let chunk=cache.get(d.id)?.sha===d.sha256?cache.get(d.id).chunk:null;
  if(!chunk){chunk=decodeChunk(bytes);cache.set(d.id,{sha:d.sha256,chunk});}
  return chunk;
 };
 const buildings=[],blocks=[],streets=[],markets=[];
 const perDistrict=new Map();
 for(const d of plan.districts){
  const chunk=decode(d);
  if(!chunk)continue;
  const own=d.type==='network'?last:fallback(d);
  const origin=chunk.origin,u=chunk.buildings,kinds=chunk.enums['buildings.kind']||[];
  // The map draws only the standing features, instead of masking a finished
  // town. Keep their first stage by chunk row, using exactly the same pass.
  const rows=index?Object.fromEntries(['buildings','blocks','streets','lots','props'].map(
   key=>[key,new Uint8Array(chunk[key].count)])):null;
  if(rows)index.set(d.id,rows);
  const firstOfBlock=new Map();
  const mine=[];
  for(let i=0;i<(u?.count||0);i++){
   const at=centroid(u.coords,u.offsets,i,origin);
   let s=stageAt(at);
   if(s<0)s=own;
   if(s===0&&count>1&&TOWN_KINDS.has(kinds[u.kind[i]]))s=1;
   if(rows)rows.buildings[i]=s;
   const b={district:d.id,stage:s,at,ring:rows?null:ringOf(u.coords,u.offsets,i,origin),i};
   buildings.push(b);mine.push(b);
   const lot=u.lot[i],block=lot<chunk.lots.count?chunk.lots.block[lot]:-1;
   if(block>=0)firstOfBlock.set(block,Math.min(firstOfBlock.get(block)??last,s));
  }
  if(d.type!=='network')perDistrict.set(d.id,mine);
  const bl=chunk.blocks,market=chunk.enums['blocks.ward']?.indexOf('market')??-1;
  for(let i=0;i<(bl?.count||0);i++){
   let s=firstOfBlock.get(i);
   if(s===undefined){s=stageAt(centroid(bl.coords,bl.offsets,i,origin));if(s<0)s=own;}
   // An open market starts as a small common around the future cross
   // or fountain. At the next expansion it takes the whole saved square.
   // Leave built-up wards and the final plan exactly as drawn.
   if(market>=0&&bl.ward[i]===market&&!firstOfBlock.has(i)&&s<last){
    const site=ringOf(bl.coords,bl.offsets,i,origin);
    const [x,y]=centroid(bl.coords,bl.offsets,i,origin);
    const common=site.map(([u,v])=>[(u+x)/2,(v+y)/2]);
    markets.push({stage:s,site,common});
    if(rows)rows.blocks[i]=s+1; // The map paints the common in its place until then.
   }else if(rows)rows.blocks[i]=s;
   if(!rows)blocks.push({stage:s,ring:ringOf(bl.coords,bl.offsets,i,origin)});
  }
  const st=chunk.streets;
  for(let i=0;i<(st?.count||0);i++){
   const line=ringOf(st.coords,st.offsets,i,origin);
   let s=Infinity;
   for(const p of line){const k=stageAt(p);if(k>=0)s=Math.min(s,k);}
   if(!Number.isFinite(s))s=own;
   if(rows)rows.streets[i]=s;
   else streets.push({stage:s,line});
  }
  if(rows){
   for(let i=0;i<rows.lots.length;i++)rows.lots[i]=rows.blocks[chunk.lots.block[i]]??own;
   for(let i=0;i<rows.props.length;i++){
    const s=stageAt([origin[0]+chunk.props.coords[2*i],origin[1]+chunk.props.coords[2*i+1]]);
    rows.props[i]=s<0?own:s;
   }
  }
 }
 const total=buildings.length;
 // The burnt quarters: each stage but the last with a dated sack or fire in it.
 const burntIn=new Map();
 if(years)for(let k=0;k<last;k++){
  const fire=(events[k]||[]).find(burns);
  if(!fire)continue;
  const standing=buildings.filter(b=>b.stage<=k);
  if(standing.length<5)continue;
  const seed=standing[hash32(`${fire.year}:${fire.title}`)%standing.length].at;
  const near=standing.map((b,i)=>({b,i,d:(b.at[0]-seed[0])**2+(b.at[1]-seed[1])**2})).sort((p,q)=>p.d-q.d||p.i-q.i);
  const burnt=near.slice(0,Math.ceil(standing.length*BURNT_SHARE)).map(x=>x.b);
  if(index)for(const b of burnt){
   const {buildings:u,origin}=doc.chunks.get(b.district).chunk;
   b.ring=ringOf(u.coords,u.offsets,b.i,origin);
  }
  burntIn.set(k,{event:fire,buildings:burnt});
 }
 const walls=(plan.walls||[]).filter(w=>!w.citadel);
 // A wall with no era (a town planned whole) went round the first era's town.
 const eraStage=w=>w.era&&lastOfEra.has(w.era)?lastOfEra.get(w.era):(lastOfEra.get(g.stages[0].era)??0);
 // No circuit stands before the stage in which the history first dates walls, when that
 // is later than its era (never earlier: a wall round ground not yet built is invented).
 const walledIn=years?events.findIndex(list=>(list||[]).some(e=>WALLED.test(String(e?.title||'')))):-1;
 const wallStage=w=>{const k=eraStage(w);return walledIn>=0?Math.max(k,walledIn):k;};
 // A saved district's people were rounded independently, while placed
 // is capped at the city's target. Apportion that exact total by rounding
 // cumulative shares, then each district's share over its own buildings.
 // The differences always add back to the district, even at a half tie.
 const placed=header.population?.placed??0;
 const weight=districts.reduce((n,d)=>n+(d.people||0),0);
 const people=new Array(count).fill(0),built=new Array(count).fill(0);
 for(const b of buildings)built[b.stage]++;
 function allocate(mine,quota,own){
  const added=new Array(count).fill(0);
  for(const b of mine)added[b.stage]++;
  let homes=0;
  for(let k=0;k<count;k++){
   homes+=added[k];
   people[k]+=mine.length?Math.round(quota*homes/mine.length):(k>=own?quota:0);
  }
 }
 if(!weight)allocate(buildings,placed,last);
 else{
  let through=0,assigned=0;
  for(const d of districts){
   through+=d.people||0;
   const next=Math.round(placed*through/weight);
   allocate(perDistrict.get(d.id)||[],next-assigned,fallback(d));
   assigned=next;
  }
 }
 let standing=0;
 const stages=g.stages.map((st,k)=>{
  const fire=burntIn.get(k);
  standing+=built[k];
  return {id:st.id,name:st.name,era:st.era,people:people[k],
   buildings:standing,built:built[k],
   walls:walls.filter(w=>wallStage(w)<=k),burnt:fire?fire.buildings.length:0,fire:fire?.event||null};
 });
 return {stages,total,
  later:k=>({rings:[...blocks.filter(b=>b.stage>k).map(b=>b.ring),...buildings.filter(b=>b.stage>k).map(b=>b.ring)],
   lines:[...streets.filter(s=>s.stage>k).map(s=>s.line),...walls.filter(w=>wallStage(w)>k).map(wallLine).filter(Boolean)]}),
  marketsAt:k=>markets.filter(m=>k>=m.stage).map(m=>({site:m.site,ring:k===m.stage?m.common:m.site})),
  burntAt:k=>(burntIn.get(k)?.buildings||[]).map(b=>b.ring),
  burntBuildings:k=>burntIn.get(k)?.buildings||[],
  buildings};
}

/* A dated event that says the town grew: Living History's own growth and refoundings, or
   a Chronicle event about its walls, its charter or its market. */
const GREW=/\b(wall|walls|walled|fortified|fortifications|charter|chartered|market|markets|grew|grown|expanded|enlarged)\b/i;
export function grows(event){
 return event?.kind==='grown'||event?.kind==='refounded'||(!event?.founding&&GREW.test(String(event?.title||'')));
}

/**
 * The years of a city's `count` stages from what the world's history says grew it:
 * stage 0 from the founding (or, for a place the history found already standing, from
 * before it), each later stage from the next dated growth (grows) the history records,
 * the stages past the last of those spread over the years left, as the first stages of a
 * town last longest. [{from, to}] (a year or null each), or null when the history dates
 * no growth: the caller spreads the stages as before (city-growth.js stepYears).
 */
export function stageYears(chronicle,count){
 const c=chronicle||{},num=v=>Number.isFinite(v)?v:null;
 const founded=num(c.founded),standing=num(c.standing_by),present=num(c.present);
 const first=founded??standing;
 if(count<2||first===null)return null;
 let anchors=[...new Set((c.events||[]).filter(e=>Number.isFinite(e.year)&&e.year>first&&(present===null||e.year<present)&&grows(e)).map(e=>e.year))].sort((a,b)=>a-b);
 if(!anchors.length)return null;
 // More growths than stages: as many as there are stages to begin, evenly through them.
 if(anchors.length>count-1)anchors=Array.from({length:count-1},(_,j)=>anchors[Math.floor(j*anchors.length/(count-1))]);
 const from=[founded];
 let prev=first;
 for(let k=1;k<count;k++){
  if(k-1<anchors.length&&anchors[k-1]>prev){from.push(anchors[k-1]);prev=anchors[k-1];continue;}
  if(present===null){from.push(null);continue;}
  // The stages left after the last growth the history dates, spread to the present.
  const left=count-k+1,at=prev+Math.round((present-prev)*Det.pow(1/left,.7));
  from.push(at>prev&&at<present?at:null);
  if(from[k]!==null)prev=from[k];
 }
 return from.map((year,k)=>({from:year,to:k+1<count?(from[k+1]??(k===0&&founded===null?standing:null)):present}));
}

/**
 * The years of a city's `count` steps of growth, from what the world's history says of
 * the place (recipe.worldContext.chronicle, world/city_chronicle.py): [{from, to}], a
 * year or null each, or null when the history gives the city no year at all. A city
 * founded in year X grows from X to the latest year its history reaches; the first step
 * lasts longest, as a town's first centuries do (its eras hold ever more people), so
 * step k begins (k / count)^0.7 of the way along. A place a Living History run found
 * already standing has an old town older than the run's first year.
 */
export function stepYears(chronicle,count){
 const c=chronicle||{},num=v=>Number.isFinite(v)?v:null;
 const founded=num(c.founded),standing=num(c.standing_by),present=num(c.present);
 if(count<1||(founded===null&&standing===null))return null;
 const along=(a,b,k,n)=>a+Math.round((b-a)*Det.pow(k/n,.7));
 const from=[];
 if(founded!==null)for(let k=0;k<count;k++)from.push(present===null?(k?null:founded):along(founded,present,k,count));
 else{
  from.push(null);
  for(let k=1;k<count;k++)from.push(present===null?(k===1?standing:null):along(standing,present,k-1,count-1));
 }
 return from.map((year,k)=>({from:year,to:k+1<count?from[k+1]??(k===0&&founded===null?standing:null):present}));
}

/** The history's events within one step's years (the last step takes the rest). */
export function stepEvents(chronicle,years,k){
 const events=chronicle?.events||[];
 if(!years)return [];
 const {from,to}=years[k],last=k===years.length-1;
 return events.filter(e=>Number.isFinite(e.year)&&(from===null||e.year>=from)&&(last||to===null||e.year<to));
}

/** Date the builder, map and lore from the same history, including fires and walls. */
export function datedStages(doc,options={}){
 const g=doc.header.plan.growth,count=g.stages.length;
 const chronicle=doc.header.recipe?.worldContext?.chronicle||null;
 const years=stageYears(chronicle,count)||stepYears(chronicle,count);
 const events=years?g.stages.map((_,k)=>stepEvents(chronicle,years,k)):[];
 return {...readStages(doc,{...options,events,years}),events,years};
}

/* The district most of `list`'s buildings stand in (ties by id), or null. */
function mostIn(list){
 const count=new Map();
 for(const b of list)count.set(b.district,(count.get(b.district)||0)+1);
 let best=null,most=0;
 for(const [id,n] of [...count].sort((p,q)=>String(p[0]).localeCompare(String(q[0]))))if(n>most){best=id;most=n;}
 return best;
}

/**
 * The city's growth as lore (plan.growth.entries): what the growth did, dated where the
 * world's history dates the place, and nothing it did not do. [{kind, stage, year,
 * ...}], earliest first:
 * - began: the hamlet (`nucleus` kind, `planned` when laid out), in `district`;
 * - stage: stage `stage` (`name`) began, its ground mostly in `district`;
 * - walls: the town's first walls stood;
 * - burnt: a sack or a fire (`title`, the history's) burnt `district`'s quarter.
 * `district` is a plan district id: the reader names it in the town's own language from
 * the city's names (city_world.py, the growth panel). `doc` is {header, chunks}.
 */
export function growthEntries(doc,{cache=new Map()}={}){
 const plan=doc.header.plan;
 if(!hasStages(plan))return [];
 const g=plan.growth,read=datedStages(doc,{cache}),{years}=read;
 const yearOf=k=>years?.[k]?.from??null;
 const builtIn=k=>read.buildings.filter(b=>b.stage===k);
 const out=[{kind:'began',stage:0,year:yearOf(0),nucleus:g.nucleus?.kind||'crossroads',planned:!!g.planned,district:mostIn(builtIn(0))}];
 let walls=0;
 read.stages.forEach((st,k)=>{
  if(k>0)out.push({kind:'stage',stage:k,year:yearOf(k),name:st.name,district:mostIn(builtIn(k))});
  if(st.walls.length>walls&&!walls)out.push({kind:'walls',stage:k,year:yearOf(k)});
  walls=Math.max(walls,st.walls.length);
  if(st.fire)out.push({kind:'burnt',stage:k,year:Number.isFinite(st.fire.year)?st.fire.year:yearOf(k),title:String(st.fire.title||'').slice(0,180),
   district:mostIn(read.burntBuildings(k))});
 });
 return out;
}
