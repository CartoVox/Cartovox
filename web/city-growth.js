/* SPDX-License-Identifier: MIT
 * CartoVox city builder: how the city grew (Delta V15).
 *
 * A city planned by districts grew through its eras (the eras strip, city-eras.js): each
 * district belongs to one, and each walled era built a circuit. The growth view steps or
 * plays through them: at each era only the districts of that era and the ones before it
 * stand, with the walls of those eras, and what came later is open country again.
 *
 * A city whose plan grew (CB2: cartovox-city-growth-sim.js, and a dated town planned
 * whole, cartovox-city-town-growth.js) is shown by its stages, finer than its eras: a
 * hamlet first, each building as of the stage its ground was built in, the burnt
 * quarter of a dated sack or fire (cartovox-city-growth-view.js).
 *
 * A town planned whole has no eras of its own, so its growth is read out of its plan as
 * the settlement maker read it (cartovox-settlement-growth.js): every building's age is
 * the walk from the market to it, cheaper along the great roads, split into four phases.
 * That is an inference from the plan, not a simulated history, and the view says so.
 *
 * The view is a mask over the tiles (a FrameLayer, city-layers.js), filled with the
 * countryside's colour where nothing stood yet. The city itself is never changed.
 */
import {decodeChunk} from './cartovox-city-doc.js';
import {styleFor} from './cartovox-city-art-styles.js';
import {growthPhases,PHASES} from './cartovox-settlement-growth.js';
import {hasStages,readStages,stageYears} from './cartovox-city-growth-view.js';
import {cityFeatures} from './city-sheet.js';
import {FrameLayer,pathOf,svgNode} from './city-layers.js';

const wallRing=w=>w?.ring||w?.circuit||w?.points||w?.polygon||w?.line||null;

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
 const along=(a,b,k,n)=>a+Math.round((b-a)*Math.pow(k/n,.7));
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

/**
 * The steps of a city's growth. Returns {kind: 'stages'|'eras'|'phases', steps: [{id, title,
 * summary?, people, buildings, walls: [wall], built?, burnt?, fire?, era?}], total (buildings), and, for drawing,
 * `later(k)` → {rings, lines}: what had not been built by step k}.
 */
export function growthSteps(doc,{cache=new Map()}={}){
 const header=doc.header,plan=header.plan,eras=plan.eras||[];
 // The years of each step, and the history's events in them, where the world's history
 // dates the place (stepYears).
 const chronicle=header.recipe?.worldContext?.chronicle||null;
 const dated=steps=>{
  const years=stepYears(chronicle,steps.length);
  if(!years)return steps;
  return steps.map((s,k)=>({...s,years:years[k],events:stepEvents(chronicle,years,k)}));
 };
 // A city that grew (CB2): its stages, read from the growth its plan keeps
 // (cartovox-city-growth-view.js), dated where the history dates the place.
 if(hasStages(plan)){
  // Each stage begins at the next growth the history dates, where it dates any.
  const count=plan.growth.stages.length,years=stageYears(chronicle,count)||stepYears(chronicle,count);
  const events=years?plan.growth.stages.map((_,k)=>stepEvents(chronicle,years,k)):[];
  const read=readStages(doc,{cache,events,years});
  const eraIndex=new Map(eras.map((e,i)=>[e.id,i]));
  const steps=read.stages.map((st,k)=>({id:st.id,title:st.name,era:eraIndex.get(st.era)??null,people:st.people,buildings:st.buildings,
   built:st.built,walls:st.walls,burnt:st.burnt,fire:st.fire,...(years?{years:years[k],events:events[k]}:{})}));
  return {kind:'stages',steps,total:read.total,later:read.later,burntAt:read.burntAt,chronicle,nucleus:plan.growth.nucleus,planned:!!plan.growth.planned};
 }
 const districts=plan.districts.filter(d=>d.type!=='network');
 const total=districts.reduce((n,d)=>n+(d.counts?.buildings||0),0);
 // A citadel's curtain is its castle's, not one of the city's circuits.
 const walls=(plan.walls||[]).filter(w=>wallRing(w)&&!w.citadel);
 if(eras.length&&districts.some(d=>d.era)){
  const index=new Map(eras.map((e,i)=>[e.id,i]));
  const eraOf=d=>index.get(d.era)??eras.length-1;
  const steps=eras.map((era,k)=>{
   const standing=districts.filter(d=>eraOf(d)<=k);
   return {id:era.id,title:era.name,people:standing.reduce((n,d)=>n+(d.people||0),0),
    buildings:standing.reduce((n,d)=>n+(d.counts?.buildings||0),0),
    walls:walls.filter(w=>(index.get(w.era)??0)<=k)};
  });
  const later=k=>({rings:districts.filter(d=>eraOf(d)>k&&Array.isArray(d.boundary)).map(d=>d.boundary),
   lines:walls.filter(w=>(index.get(w.era)??0)>k).map(wallRing)});
  return {kind:'eras',steps:dated(steps),total,later,chronicle};
 }
 // A town planned whole: its plan read as it grew, phase by phase.
 const [x,y,w,h]=header.frame.extent;
 const features=cityFeatures(doc,[x,y,x+w,y+h],{cache,limit:Infinity});
 const scene={features:features.filter(f=>f.properties.kind!=='wall'&&f.properties.kind!=='gatehouse')};
 const read=growthPhases(scene);
 // A block was laid out when its first house went up; the street plan reads it so.
 const blockPhase=new Map();
 for(const d of districts){
  const bytes=doc.chunks.get(d.id);
  if(!bytes)continue;
  let chunk=cache.get(d.id)?.sha===d.sha256?cache.get(d.id).chunk:null;
  if(!chunk){chunk=decodeChunk(bytes);cache.set(d.id,{sha:d.sha256,chunk});}
  const u=chunk.buildings,lots=chunk.lots;
  for(let i=0;i<u.count;i++){
   const lot=u.lot[i],block=lot<lots.count?lots.block[lot]:0xffffffff;
   if(block===0xffffffff)continue;
   const key=`${d.id}:block:${chunk.blocks.serial[block]}`,phase=read.phases.get(`${d.id}:building:${u.serial[i]}`)??4;
   blockPhase.set(key,Math.min(blockPhase.get(key)??4,phase));
  }
 }
 const rings=new Map(),lines=new Map();
 for(const f of features){
  const kind=f.properties.kind;
  if(f.geometry.type==='Polygon'&&f.properties.roof)rings.set(f.id,f.geometry.coordinates[0]);
  else if(kind==='road')lines.set(f.id,f.geometry.coordinates);
 }
 const blockRings=new Map();
 for(const d of districts){
  const chunk=cache.get(d.id)?.chunk;
  if(!chunk)continue;
  const b=chunk.blocks,[ox,oy]=chunk.origin;
  for(let i=0;i<b.count;i++){
   const r=[];for(let v=b.offsets[i];v<b.offsets[i+1];v++)r.push([b.coords[2*v]+ox,b.coords[2*v+1]+oy]);
   blockRings.set(`${d.id}:block:${b.serial[i]}`,r);
  }
 }
 const steps=PHASES.map((phase,k)=>({id:`phase-${phase.phase}`,title:phase.title,summary:phase.summary,
  buildings:read.counts[k],people:Math.round((header.population.placed||0)*read.counts[k]/Math.max(1,read.total)),
  // A town's walls went up when there was a town worth walling: in its last phase.
  walls:k===PHASES.length-1?walls:[]}));
 const later=k=>{
  const phase=k+1,out={rings:[],lines:[]};
  for(const [id,ring] of blockRings)if((blockPhase.get(id)??4)>phase)out.rings.push(ring);
  for(const [id,ring] of rings)if((read.phases.get(id)??1)>phase)out.rings.push(ring);
  for(const [id,line] of lines)if((read.phases.get(id)??1)>phase)out.lines.push(line);
  if(phase<4)for(const w of walls)out.lines.push(wallRing(w));
  return out;
 };
 return {kind:'phases',steps:dated(steps),total:read.total,later,inferred:true,chronicle};
}

/**
 * The growth mask over a CityView: `show(growth, k)` covers what was built after step k
 * in the countryside's colour and outlines the walls standing then; `show(null)` clears it.
 */
export class GrowthMask extends FrameLayer{
 constructor(view){
  super(view,'city-growth-mask');
  this.shown=null;
  view.addEventListener('style',()=>{if(this.shown)this.show(...this.shown);});
 }
 show(growth,k=null){
  this.clear();
  this.shown=growth&&k!==null&&k<growth.steps.length-1?[growth,k]:null;
  if(!this.shown)return;
  this.svg.hidden=false;
  const style=styleFor(this.view.style),{rings,lines}=growth.later(k);
  // Later ground first, its edge widened a little so no street or wall line peeks out.
  if(rings.length)svgNode('path',{d:pathOf(rings),fill:style.countryside,stroke:style.countryside,'stroke-width':6,'stroke-linejoin':'round','data-growth':'later'},this.world);
  if(lines.length)svgNode('path',{d:pathOf(lines,false),fill:'none',stroke:style.countryside,'stroke-width':14,'stroke-linecap':'round','stroke-linejoin':'round','data-growth':'later-lines'},this.world);
  // A quarter a sack or a fire burnt in this stage: its buildings as ruins.
  const burnt=growth.burntAt?.(k)||[];
  if(burnt.length)svgNode('path',{d:pathOf(burnt),fill:style.ink||'#3b2f2a','fill-opacity':.55,stroke:style.ink||'#3b2f2a','stroke-width':1,'vector-effect':'non-scaling-stroke','data-growth':'burnt'},this.world);
  for(const wall of growth.steps[k].walls){
   const ring=wallRing(wall);
   if(ring)svgNode('path',{d:pathOf([ring],!wall.line),fill:'none',stroke:style.ink||'#3b2f2a','stroke-width':3,'vector-effect':'non-scaling-stroke','stroke-linejoin':'round','data-growth':'walls'},this.world);
  }
  this.place();
 }
}
