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
export function readStages(doc,{cache=new Map(),events=[],years=null}={}){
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
  let chunk=cache.get(d.id)?.sha===d.sha256?cache.get(d.id).chunk:null;
  if(!chunk){chunk=decodeChunk(bytes);cache.set(d.id,{sha:d.sha256,chunk});}
  return chunk;
 };
 const buildings=[],blocks=[],streets=[];
 const perDistrict=new Map();
 for(const d of plan.districts){
  const chunk=decode(d);
  if(!chunk)continue;
  const own=d.type==='network'?last:fallback(d);
  const origin=chunk.origin,u=chunk.buildings,kinds=chunk.enums['buildings.kind']||[];
  const firstOfBlock=new Map();
  const mine=[];
  for(let i=0;i<(u?.count||0);i++){
   const at=centroid(u.coords,u.offsets,i,origin);
   let s=stageAt(at);
   if(s<0)s=own;
   if(s===0&&count>1&&TOWN_KINDS.has(kinds[u.kind[i]]))s=1;
   const b={district:d.id,stage:s,at,ring:ringOf(u.coords,u.offsets,i,origin)};
   buildings.push(b);mine.push(b);
   const lot=u.lot[i],block=lot<chunk.lots.count?chunk.lots.block[lot]:-1;
   if(block>=0)firstOfBlock.set(block,Math.min(firstOfBlock.get(block)??last,s));
  }
  if(d.type!=='network')perDistrict.set(d.id,mine);
  const bl=chunk.blocks;
  for(let i=0;i<(bl?.count||0);i++){
   let s=firstOfBlock.get(i);
   if(s===undefined){s=stageAt(centroid(bl.coords,bl.offsets,i,origin));if(s<0)s=own;}
   blocks.push({stage:s,ring:ringOf(bl.coords,bl.offsets,i,origin)});
  }
  const st=chunk.streets;
  for(let i=0;i<(st?.count||0);i++){
   const line=ringOf(st.coords,st.offsets,i,origin);
   let s=Infinity;
   for(const p of line){const k=stageAt(p);if(k>=0)s=Math.min(s,k);}
   streets.push({stage:Number.isFinite(s)?s:own,line});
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
  burntIn.set(k,{event:fire,buildings:near.slice(0,Math.ceil(standing.length*BURNT_SHARE)).map(x=>x.b)});
 }
 const walls=(plan.walls||[]).filter(w=>!w.citadel);
 // A wall with no era (a town planned whole) went round the first era's town.
 const eraStage=w=>w.era&&lastOfEra.has(w.era)?lastOfEra.get(w.era):(lastOfEra.get(g.stages[0].era)??0);
 // No circuit stands before the stage in which the history first dates walls, when that
 // is later than its era (never earlier: a wall round ground not yet built is invented).
 const walledIn=years?events.findIndex(list=>(list||[]).some(e=>WALLED.test(String(e?.title||'')))):-1;
 const wallStage=w=>{const k=eraStage(w);return walledIn>=0?Math.max(k,walledIn):k;};
 const stages=g.stages.map((st,k)=>{
  let people=0;
  for(const d of districts){
   const mine=perDistrict.get(d.id)||[];
   if(!mine.length)continue;
   people+=(d.people||0)*mine.filter(b=>b.stage<=k).length/mine.length;
  }
  if(!districts.length||districts.length===1&&!districts[0].people)people=(header.population?.placed||0)*buildings.filter(b=>b.stage<=k).length/Math.max(1,total);
  const fire=burntIn.get(k);
  return {id:st.id,name:st.name,era:st.era,people:Math.round(people),
   buildings:buildings.filter(b=>b.stage<=k).length,built:buildings.filter(b=>b.stage===k).length,
   walls:walls.filter(w=>wallStage(w)<=k),burnt:fire?fire.buildings.length:0,fire:fire?.event||null};
 });
 return {stages,total,
  later:k=>({rings:[...blocks.filter(b=>b.stage>k).map(b=>b.ring),...buildings.filter(b=>b.stage>k).map(b=>b.ring)],
   lines:[...streets.filter(s=>s.stage>k).map(s=>s.line),...walls.filter(w=>wallStage(w)>k).map(wallLine).filter(Boolean)]}),
  burntAt:k=>(burntIn.get(k)?.buildings||[]).map(b=>b.ring),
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
  const left=count-k+1,at=prev+Math.round((present-prev)*Math.pow(1/left,.7));
  from.push(at>prev&&at<present?at:null);
  if(from[k]!==null)prev=from[k];
 }
 return from.map((year,k)=>({from:year,to:k+1<count?(from[k+1]??(k===0&&founded===null?standing:null)):present}));
}
