/* SPDX-License-Identifier: MIT
 * CartoVox city editor (Delta V15): what an author can ask of a city, and the state of
 * one editing session.
 *
 * Every edit is a command applied through apply(doc, command) → {doc, patch, inverse}
 * (docs/design/city-builder-v15.md §5.5, frozen in §5.6). The engine's own apply lives in
 * web/cartovox-city-commands.js (workstream A). Until it lands, `applyCommand` below is
 * the stand-in: it changes the city's intent (the author's plan) itself, and reports the
 * districts the engine would replan in `patch.districts`; it replans nothing. Two
 * commands do real work through interfaces the spine already froze:
 *
 *  - district.regenerate fills one district again with a new seed through the engine
 *    worker's `fill` (A's fillDistrictBytes), so only that district's chunk changes;
 *  - city.replan plans the whole city again from its recipe and intent (A's generateCity).
 *
 * When A's module lands, setEngineApply(apply) hands every command to it; nothing else
 * here changes. This module draws nothing and touches no page, so Node tests drive it.
 */
import {tileIndex,CLASS_ORDER} from './cartovox-city-doc.js';
import {districtSeed} from './cartovox-city-plan.js';

/* ---- what an author can choose ----------------------------------------- */

/** District types. `colour` is map content (the paint overlay), not app chrome. */
export const DISTRICT_TYPES=[
 {id:'old_town',label:'Old town',colour:'#b4694a',pattern:'organic',density:1.3},
 {id:'residential',label:'Residential',colour:'#c99a62',pattern:'auto',density:1},
 {id:'market',label:'Markets',colour:'#d9b23f',pattern:'organic',density:1.2},
 {id:'craft',label:'Craft quarter',colour:'#a57c52',pattern:'organic',density:1.1},
 {id:'docks',label:'Docks',colour:'#3f7f9a',pattern:'grid',density:1},
 {id:'warehouse',label:'Warehouses',colour:'#5f6f86',pattern:'grid',density:.7},
 {id:'industry',label:'Industry',colour:'#6b6460',pattern:'grid',density:.7},
 {id:'slum',label:'Slums',colour:'#8c5a3c',pattern:'organic',density:1.6},
 {id:'wealthy',label:'Wealthy quarter',colour:'#8e5aa0',pattern:'radial',density:.6},
 {id:'civic',label:'Temple and civic',colour:'#c25b7a',pattern:'radial',density:.8},
 {id:'university',label:'University',colour:'#4f6fb5',pattern:'insulae',density:.7},
 {id:'barracks',label:'Barracks',colour:'#7a4040',pattern:'grid',density:.6},
 {id:'park',label:'Park',colour:'#5f9a4f',pattern:'organic',density:.05},
 {id:'cemetery',label:'Cemetery',colour:'#6f7f63',pattern:'grid',density:.05},
 {id:'suburb',label:'Suburbs',colour:'#b7b46a',pattern:'suburb',density:.35},
 {id:'farm',label:'Farms',colour:'#9fae5a',pattern:'suburb',density:.08},
];
export const DISTRICT_TYPE=Object.fromEntries(DISTRICT_TYPES.map(t=>[t.id,t]));

/** Street patterns a district can be filled with. `advanced` ones wait for the Everything depth. */
export const PATTERNS=[
 {id:'auto',label:'Let the city decide'},
 {id:'grid',label:'Grid'},
 {id:'organic',label:'Organic'},
 {id:'radial',label:'Radial'},
 {id:'linear',label:'Along a high street'},
 {id:'insulae',label:'Courtyard blocks'},
 {id:'suburb',label:'Frontage plots'},
 {id:'contour',label:'Along the contours',advanced:true},
];

/** Road classes, widest first, with the width the overlay draws them at (metres). */
export const ROAD_CLASSES=[
 {id:'high',label:'High road',width:16},
 {id:'avenue',label:'Avenue',width:11},
 {id:'street',label:'Street',width:7},
 {id:'lane',label:'Lane',width:4},
];
export const ROAD_CLASS=Object.fromEntries(ROAD_CLASSES.map(c=>[c.id,c]));

export const CROSSINGS=[
 {id:'none',label:'On the ground'},
 {id:'bridge',label:'Bridge'},
 {id:'causeway',label:'Causeway'},
];

export const LANDMARK_KINDS=[
 {id:'cathedral',label:'Cathedral',glyph:'✝'},
 {id:'temple',label:'Temple',glyph:'⛩'},
 {id:'palace',label:'Palace',glyph:'♛'},
 {id:'castle',label:'Castle',glyph:'♜'},
 {id:'university',label:'University',glyph:'❦'},
 {id:'arena',label:'Arena',glyph:'◎'},
 {id:'harbour_fort',label:'Harbour fort',glyph:'⚓'},
 {id:'aqueduct',label:'Aqueduct',glyph:'⌇'},
 {id:'market_hall',label:'Market hall',glyph:'⚖'},
 {id:'guildhall',label:'Guildhall',glyph:'⚒'},
 {id:'lighthouse',label:'Lighthouse',glyph:'☼'},
 {id:'monument',label:'Monument',glyph:'▲'},
 {id:'cemetery',label:'Cemetery',glyph:'✚'},
 {id:'park',label:'Park',glyph:'♣'},
];
export const LANDMARK_KIND=Object.fromEntries(LANDMARK_KINDS.map(k=>[k.id,k]));

/** Square sizes, side in metres. */
export const PLAZA_SIZES=[
 {id:'small',label:'Small square',side:40},
 {id:'medium',label:'Square',side:70},
 {id:'large',label:'Large square',side:110},
 {id:'grand',label:'Grand plaza',side:160},
];

/**
 * Terrain operations (workstream B's terrain-edit commands). `shape` says what the
 * author draws: a polygon, a line or a point with a radius.
 */
export const TERRAIN_OPS=[
 {id:'land_add',label:'Add land',shape:'polygon'},
 {id:'land_cut',label:'Cut water',shape:'polygon'},
 {id:'river',label:'River',shape:'line',width:40},
 {id:'canal',label:'Canal',shape:'line',width:14},
 {id:'hill',label:'Hill',shape:'point',radius:400,height:40},
 {id:'valley',label:'Valley',shape:'point',radius:400,height:-30},
 {id:'cliff',label:'Cliff',shape:'line',height:20},
 {id:'flatten',label:'Flatten',shape:'polygon'},
 {id:'contour',label:'Contour line',shape:'line',advanced:true},
 {id:'heightmap',label:'Heightmap import',shape:'file',advanced:true},
];
export const TERRAIN_OP=Object.fromEntries(TERRAIN_OPS.map(op=>[op.id,op]));

/** The eras a city starts with when the author first opens the strip. */
export function defaultEras(){
 return [
  {id:'e1',name:'Founding',share:.15,walled:true,ringRoad:true},
  {id:'e2',name:'Medieval',share:.35,walled:true,ringRoad:true},
  {id:'e3',name:'Early modern',share:.5,walled:false,ringRoad:false},
 ];
}

/** Population presets for the new-city form; the cap is the document's (decision D2). */
export const POPULATION_PRESETS=[
 {label:'Village',people:800},
 {label:'Town',people:8000},
 {label:'City',people:60000},
 {label:'Great city',people:250000},
 {label:'Metropolis',people:1000000},
 {label:'Two million',people:2000000},
];
export const POPULATION_MIN=100;
export const POPULATION_MAX=2000000;
/** The slider runs on a log scale: 0..1000 maps to POPULATION_MIN..POPULATION_MAX. */
export function populationFromSlider(value){
 const t=Math.max(0,Math.min(1000,Number(value)))/1000;
 const raw=Math.exp(Math.log(POPULATION_MIN)+t*(Math.log(POPULATION_MAX)-Math.log(POPULATION_MIN)));
 // Round to two significant figures, so the slider lands on numbers people write.
 const step=10**Math.max(0,Math.floor(Math.log10(raw))-1);
 return Math.max(POPULATION_MIN,Math.min(POPULATION_MAX,Math.round(raw/step)*step));
}
export function sliderFromPopulation(people){
 const p=Math.max(POPULATION_MIN,Math.min(POPULATION_MAX,Number(people)||POPULATION_MIN));
 return Math.round(1000*(Math.log(p)-Math.log(POPULATION_MIN))/(Math.log(POPULATION_MAX)-Math.log(POPULATION_MIN)));
}

/* ---- geometry ----------------------------------------------------------- */

export function boxOf(points,pad=0){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0-pad,y0-pad,x1+pad,y1+pad];
}
const meets=(a,b)=>a[0]<=b[2]&&a[2]>=b[0]&&a[1]<=b[3]&&a[3]>=b[1];
export function ringArea(ring){
 let sum=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)sum+=(ring[j][0]+ring[i][0])*(ring[j][1]-ring[i][1]);
 return Math.abs(sum)/2;
}
export function lineLength(points,closed=false){
 let sum=0;
 for(let i=1;i<points.length;i++)sum+=Math.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]);
 if(closed&&points.length>2)sum+=Math.hypot(points[0][0]-points.at(-1)[0],points[0][1]-points.at(-1)[1]);
 return sum;
}
export function insideRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
/** The nearest point to p on a polyline: {point, distance, segment, t}. */
export function nearestOnLine(p,points,closed=false){
 let best={point:points[0],distance:Infinity,segment:0,t:0};
 const n=closed?points.length:points.length-1;
 for(let i=0;i<n;i++){
  const a=points[i],b=points[(i+1)%points.length],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
  const q=[a[0]+t*dx,a[1]+t*dy],d=Math.hypot(p[0]-q[0],p[1]-q[1]);
  if(d<best.distance)best={point:q,distance:d,segment:i,t};
 }
 if(points.length===1)best={point:points[0],distance:Math.hypot(p[0]-points[0][0],p[1]-points[0][1]),segment:0,t:0};
 return best;
}
/** Simplify a freehand outline: keep a point only once it is `step` metres from the last kept. */
export function thinLine(points,step){
 const out=[];
 for(const p of points)if(!out.length||Math.hypot(p[0]-out.at(-1)[0],p[1]-out.at(-1)[1])>=step)out.push(p);
 return out;
}
const round1=p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10];

/**
 * Where a point drawn near something it should join lands (§6 C, "arterials snap to
 * gates, bridges and each other"). Ends and gates win over the middle of a line.
 * Returns {point, kind: 'gate'|'bridge'|'end'|'vertex'|'line'|null}.
 */
export function snapPoint(p,header,reachM,{skip=null}={}){
 const intent=header?.intent||{};
 const points=[];
 for(const wall of intent.walls||[])for(const gate of Array.isArray(wall.gates)?wall.gates:[])points.push({point:gate,kind:'gate',rank:0});
 for(const bridge of header?.plan?.bridges||[])for(const end of [bridge.a,bridge.b])points.push({point:end,kind:'bridge',rank:0});
 for(const road of intent.arterials||[]){
  if(road.id===skip)continue;
  road.points.forEach((q,i)=>points.push({point:q,kind:i===0||i===road.points.length-1?'end':'vertex',rank:1}));
 }
 let best=null;
 for(const c of points){
  const d=Math.hypot(c.point[0]-p[0],c.point[1]-p[1]);
  if(d>reachM)continue;
  if(!best||c.rank<best.rank||(c.rank===best.rank&&d<best.d))best={...c,d};
 }
 if(best)return {point:[...best.point],kind:best.kind};
 for(const road of intent.arterials||[]){
  if(road.id===skip||road.points.length<2)continue;
  const near=nearestOnLine(p,road.points);
  if(near.distance<=reachM)return {point:round1(near.point),kind:'line'};
 }
 return {point:p,kind:null};
}

/* ---- the intent and its commands ---------------------------------------- */

export const COLLECTIONS=['districts','arterials','walls','plazas','landmarks','eras','terrainEdits'];
const PREFIX={districts:'p',arterials:'a',walls:'w',plazas:'s',landmarks:'l',eras:'e',terrainEdits:'t'};

export function fullIntent(intent){
 const out={eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[],...(intent||{})};
 out.locks={features:[],...(intent?.locks||{})};
 return out;
}
const clone=value=>value===undefined?undefined:structuredClone(value);

/** A fresh id for a new item: the prefix and the next number nobody has used. */
export function nextId(header,collection){
 const prefix=PREFIX[collection],taken=new Set((header.intent?.[collection]||[]).map(item=>item.id));
 // Planned districts own ids too (d1, d2, …); an authored district never takes one.
 if(collection==='districts')for(const d of header.plan?.districts||[])taken.add(d.id);
 let n=1;
 while(taken.has(prefix+n))n++;
 return prefix+n;
}

/** The ground an intent item covers, for "which districts does this touch". */
export function itemBox(collection,item){
 if(!item)return null;
 if(collection==='districts'&&Array.isArray(item.polygon)&&item.polygon.length)return boxOf(item.polygon);
 if(collection==='arterials'&&item.points?.length)return boxOf(item.points,ROAD_CLASS[item.class]?.width||10);
 if(collection==='walls'&&Array.isArray(item.circuit))return boxOf(item.circuit,20);
 if(collection==='plazas'&&item.point){const half=(item.side||70)/2;return [item.point[0]-half,item.point[1]-half,item.point[0]+half,item.point[1]+half];}
 if(collection==='landmarks'&&item.point)return boxOf([item.point],60);
 if(collection==='terrainEdits'){
  if(item.polygon?.length)return boxOf(item.polygon);
  if(item.points?.length)return boxOf(item.points,item.width||40);
  if(item.point)return boxOf([item.point],item.radius||400);
 }
 return null;
}

/** A planned district's outline: its polygon once the engine gives one, its box until then. */
export function districtRing(d){
 if(Array.isArray(d.polygon)&&d.polygon.length>=3)return d.polygon;
 const [x0,y0,x1,y1]=d.bbox;
 return [[x0,y0],[x1,y0],[x1,y1],[x0,y1]];
}

/** Planned districts an item lies across, in plan order. */
export function districtsTouched(header,collection,item){
 const planned=header.plan?.districts||[];
 if(collection==='eras')return planned.map(d=>d.id);
 if(collection==='districts'&&planned.some(d=>d.id===item?.id))return [item.id];
 const box=itemBox(collection,item);
 if(!box)return collection==='walls'?planned.map(d=>d.id):[];
 return planned.filter(d=>meets(box,d.bbox)).map(d=>d.id);
}

function patchFor(header,collection,items){
 const districts=new Set();
 for(const item of items)for(const id of districtsTouched(header,collection,item))districts.add(id);
 return {districts:[...districts],terrain:collection==='terrainEdits',arterials:collection==='arterials'};
}
function withIntent(header,intent){return {...header,intent};}
function find(list,id){const index=list.findIndex(item=>item.id===id);return {index,item:index<0?null:list[index]};}
function mergePatches(patches){
 const districts=new Set();
 for(const p of patches)for(const d of p.districts||[])districts.add(d);
 return {districts:[...districts],terrain:patches.some(p=>p.terrain),arterials:patches.some(p=>p.arterials),...(patches.some(p=>p.replaced)?{replaced:[...new Set(patches.flatMap(p=>p.replaced||[]))]}:{})};
}

/**
 * The intent half of apply: a command that changes only what the author asked for.
 * Pure and synchronous. Returns {header, patch, inverse}. Throws on a bad command.
 *
 *  intent.add    {collection, item, index?}   → inverse intent.remove
 *  intent.remove {collection, id}             → inverse intent.add (at its old place)
 *  intent.set    {collection, id, changes, unset?: [key]} → inverse intent.set
 *  feature.lock  {ids: [featureId], locked}   → intent.locks.features
 *  feature.name  {id, name}                    (names.json, carried on the header pass)
 *  city.set      {changes: {name?, population?}}
 *  batch         {commands: [command]}
 */
export function applyIntent(header,command,names=null){
 const intent=fullIntent(header.intent);
 const type=command?.type;
 if(type==='batch'){
  let current=header,currentNames=names;
  const inverses=[],patches=[];
  for(const part of command.commands||[]){
   const done=applyIntent(current,part,currentNames);
   current=done.header;currentNames=done.names??currentNames;
   inverses.unshift(done.inverse);patches.push(done.patch);
  }
  return {header:current,names:currentNames,patch:mergePatches(patches),inverse:{type:'batch',commands:inverses}};
 }
 if(type==='intent.add'||type==='intent.remove'||type==='intent.set'){
  const collection=command.collection;
  if(!COLLECTIONS.includes(collection))throw Error('Unknown part of the plan: '+collection);
  const list=intent[collection].slice();
  if(type==='intent.add'){
   const item=clone(command.item);
   if(!item||typeof item.id!=='string'||!item.id)throw Error('A new part of the plan needs an id.');
   if(find(list,item.id).item)throw Error('That id is already in the plan: '+item.id);
   const at=Number.isInteger(command.index)?Math.max(0,Math.min(list.length,command.index)):list.length;
   list.splice(at,0,item);
   return {header:withIntent(header,{...intent,[collection]:list}),patch:patchFor(header,collection,[item]),inverse:{type:'intent.remove',collection,id:item.id}};
  }
  const {index,item}=find(list,command.id);
  if(!item)throw Error('Nothing in the plan has the id '+command.id);
  if(type==='intent.remove'){
   list.splice(index,1);
   return {header:withIntent(header,{...intent,[collection]:list}),patch:patchFor(header,collection,[item]),inverse:{type:'intent.add',collection,item:clone(item),index}};
  }
  const changes=clone(command.changes||{}),unset=command.unset||[];
  if('id' in changes)throw Error('An id never changes.');
  const before={},missing=[];
  for(const key of [...Object.keys(changes),...unset]){
   if(key in item)before[key]=clone(item[key]);else missing.push(key);
  }
  const next={...item,...changes};
  for(const key of unset)delete next[key];
  list[index]=next;
  const inverse={type:'intent.set',collection,id:item.id,changes:before,unset:missing};
  return {header:withIntent(header,{...intent,[collection]:list}),patch:patchFor(header,collection,[item,next]),inverse};
 }
 if(type==='feature.lock'){
  const ids=[...new Set(command.ids||[])],locked=command.locked!==false;
  const held=new Set(intent.locks.features),changed=ids.filter(id=>held.has(id)!==locked);
  for(const id of changed)locked?held.add(id):held.delete(id);
  const touched=[...new Set(changed.map(id=>String(id).split(':')[0]))];
  return {header:withIntent(header,{...intent,locks:{...intent.locks,features:[...held].sort()}}),
   patch:{districts:touched,terrain:false,arterials:false},inverse:{type:'feature.lock',ids:changed,locked:!locked}};
 }
 if(type==='feature.name'){
  const table={version:1,names:{...(names?.names||{})}},before=table.names[command.id];
  const name=String(command.name??'').trim().slice(0,80);
  if(name)table.names[command.id]=name;else delete table.names[command.id];
  return {header,names:table,patch:{districts:[],terrain:false,arterials:false,names:true},inverse:{type:'feature.name',id:command.id,name:before??''}};
 }
 if(type==='city.set'){
  const changes=command.changes||{},before={};
  let next={...header};
  if('name' in changes){
   const name=String(changes.name).trim().slice(0,80);
   if(!name)throw Error('A city needs a name.');
   before.name=header.name;next.name=name;
  }
  let districts=[];
  if('population' in changes){
   const people=Math.round(Number(changes.population));
   if(!Number.isInteger(people)||people<1||people>POPULATION_MAX)throw Error('Choose a population from 1 to 2,000,000.');
   before.population=header.population.target;
   next.population={...header.population,target:people};
   next.recipe={...header.recipe,settlement:{...header.recipe.settlement,population:people}};
   districts=(header.plan?.districts||[]).map(d=>d.id);
  }
  return {header:next,patch:{districts,terrain:false,arterials:false},inverse:{type:'city.set',changes:before}};
 }
 throw Error('Unknown city command: '+type);
}

/* ---- apply: the stand-in for A's cartovox-city-commands.js -------------- */

/** Commands the stand-in does without the engine, and the ones it does through it. */
export const STAND_IN={
 intent:['intent.add','intent.remove','intent.set','feature.lock','feature.name','city.set','batch'],
 engine:['district.regenerate','district.restore','city.replan','city.restore','city.regenerate_unlocked'],
};

let engineApply=null;
/** Hand every command to the engine's apply once it exists (A, Phase 1). */
export function setEngineApply(apply){engineApply=typeof apply==='function'?apply:null;}
export function usingEngineApply(){return engineApply!==null;}

/* Until districts carry their own patterns, the whole-town district takes the nearest
   archetype the planner has (cartovox-settlement-plan.js ARCHETYPES). */
const STAND_IN_ARCHETYPE={grid:'crossroads',organic:'organic',radial:'radial',linear:'linear',insulae:'crossroads',suburb:'linear',contour:'organic'};

function intentDistrictFor(header,id){return fullIntent(header.intent).districts.find(d=>d.id===id)||null;}
function lockedDistrict(header,id){return !!intentDistrictFor(header,id)?.locked;}

/** Header totals after the plan's districts changed. */
function restate(header,districts,people){
 const counts={};
 for(const d of districts)for(const cls of CLASS_ORDER)counts[cls]=(counts[cls]||0)+(d.counts[cls]||0);
 const placed=Math.min(header.population.target,people);
 let extent=header.frame.extent;
 const reach=districts.reduce((u,d)=>[Math.min(u[0],d.bbox[0]),Math.min(u[1],d.bbox[1]),Math.max(u[2],d.bbox[2]),Math.max(u[3],d.bbox[3])],[Infinity,Infinity,-Infinity,-Infinity]);
 if(reach[0]<extent[0]||reach[1]<extent[1]||reach[2]>extent[0]+extent[2]||reach[3]>extent[1]+extent[3]){
  // The new fabric runs off the sheet: widen it (every tile redraws, which a sheet change needs).
  const x0=Math.floor(Math.min(extent[0],reach[0]-100)),y0=Math.floor(Math.min(extent[1],reach[1]-100));
  extent=[x0,y0,Math.ceil(Math.max(extent[0]+extent[2],reach[2]+100)-x0),Math.ceil(Math.max(extent[1]+extent[3],reach[3]+100)-y0)];
 }
 return {...header,frame:{...header.frame,extent},population:{...header.population,placed},
  plan:{...header.plan,districts},index:tileIndex(districts,header.index?.tile_m||512),
  stats:{...header.stats,districts:districts.length,...counts,people:placed}};
}

/** People a planned district holds: its own count once the engine gives one, else its share of buildings. */
export function districtPeople(header,d){
 if(Number.isFinite(d.people))return d.people;
 const all=header.plan.districts.reduce((n,x)=>n+(x.counts.buildings||0),0)||1;
 return Math.round((header.stats?.people||0)*(d.counts.buildings||0)/all);
}

async function regenerate(doc,command,runner){
 const header=doc.header,districts=header.plan.districts,index=districts.findIndex(d=>d.id===command.id);
 if(index<0)throw Error('No district has the id '+command.id);
 const entry=districts[index],authored=intentDistrictFor(header,entry.id);
 const seed=Number.isInteger(command.seed)?command.seed>>>0:districtSeed(header.seed,`${entry.id}:${entry.revision+1}`);
 const pattern=authored?.pattern&&authored.pattern!=='auto'?STAND_IN_ARCHETYPE[authored.pattern]||'auto':(header.recipe.layout||'auto');
 const spec={district:entry.id,type:authored?.type||entry.type||'town',seed,recipe:header.recipe,boundary:entry.polygon||null,pattern,density:authored?.density??1,ports:[]};
 const fill=await runner.fill(spec);
 const bytes=fill.bytes instanceof Uint8Array?fill.bytes:new Uint8Array(fill.bytes);
 const next=districts.slice();
 next[index]={...entry,type:spec.type,pattern:fill.report?.archetype||entry.pattern,seed,input_hash:fill.input_hash,sha256:fill.sha256,
  bytes:bytes.byteLength,revision:entry.revision+1,bbox:fill.bbox,counts:fill.counts};
 const people=districts.reduce((n,d,i)=>n+(i===index?fill.people:districtPeople(header,d)),0);
 let nextHeader=restate(header,next,people);
 const footprint=header.plan.footprint||[];
 if(footprint.length===districts.length&&fill.footprint?.length>=3){
  const rings=footprint.slice();rings[index]=fill.footprint;
  nextHeader={...nextHeader,plan:{...nextHeader.plan,footprint:rings}};
 }
 nextHeader={...nextHeader,plan:{...nextHeader.plan,bridges:[...(header.plan.bridges||[]).filter(b=>!b.id.startsWith(entry.id+':')),...(fill.bridges||[])]}};
 const chunks=new Map(doc.chunks);
 chunks.set(entry.id,bytes);
 return {doc:{...doc,header:nextHeader,chunks},patch:{districts:[entry.id],terrain:false,arterials:false,replaced:[entry.id]},
  inverse:{type:'district.restore',id:entry.id,entry,bytes:doc.chunks.get(entry.id),header:{frame:header.frame,population:header.population,stats:header.stats,index:header.index,plan:header.plan}}};
}

function restoreDistrict(doc,command){
 const header=doc.header,index=header.plan.districts.findIndex(d=>d.id===command.id);
 if(index<0)throw Error('No district has the id '+command.id);
 const was=header.plan.districts[index],chunks=new Map(doc.chunks);
 chunks.set(command.id,command.bytes);
 const nextHeader={...header,...command.header};
 return {doc:{...doc,header:nextHeader,chunks},patch:{districts:[command.id],terrain:false,arterials:false,replaced:[command.id]},
  inverse:{type:'district.restore',id:command.id,entry:was,bytes:doc.chunks.get(command.id),header:{frame:header.frame,population:header.population,stats:header.stats,index:header.index,plan:header.plan}}};
}

async function replan(doc,command,runner,generate){
 const header=doc.header;
 const input={version:1,recipe:header.recipe,id:header.id,name:header.name,site:header.frame.site??null,
  terrain:doc.terrainFiles?{meta:header.terrain,height:doc.terrainFiles.height,water:doc.terrainFiles.water}:null,
  intent:header.intent,style:header.style||{palette:'plan'}};
 if(Number.isInteger(command.seed))input.recipe={...header.recipe,seed:command.seed>>>0};
 const fresh=await generate(input,{runner,onProgress:command.onProgress});
 // The saved revision is the server's; a replan is a change to the same saved city.
 fresh.header={...fresh.header,id:header.id,revision:header.revision};
 return {doc:{...doc,...fresh},patch:{districts:fresh.header.plan.districts.map(d=>d.id),terrain:true,arterials:true,replaced:fresh.header.plan.districts.map(d=>d.id),whole:true},
  inverse:{type:'city.restore',doc}};
}

/**
 * apply(doc, command) → {doc, patch: {districts, terrain, arterials, replaced?}, inverse, stubbed}
 * doc is {header, chunks: Map, terrainFiles, names, …}; it is never changed in place.
 * `patch.replaced` names the districts whose chunk bytes changed (the tile workers need
 * them); `patch.districts` without `replaced` are districts the engine would replan.
 * `stubbed` is true when the result stands in for a replan the engine has not done.
 * Options: {runner: {fill(spec)}, generate: generateCity} for the engine commands.
 */
export async function applyCommand(doc,command,{runner=null,generate=null}={}){
 if(engineApply){
  const result=await engineApply(doc,command,{runner});
  return {...result,stubbed:false};
 }
 const type=command?.type;
 if(type==='district.regenerate'){
  if(!runner)throw Error('Regenerating a district needs the engine.');
  return {...await regenerate(doc,command,runner),stubbed:false};
 }
 if(type==='district.restore')return {...restoreDistrict(doc,command),stubbed:false};
 if(type==='city.regenerate_unlocked'){
  if(!runner)throw Error('Regenerating needs the engine.');
  let current=doc;
  const inverses=[],patches=[];
  for(const d of doc.header.plan.districts){
   if(lockedDistrict(doc.header,d.id))continue;
   const seed=Number.isInteger(command.seed)?districtSeed(command.seed,d.id):undefined;
   const done=await regenerate(current,{type:'district.regenerate',id:d.id,seed},runner);
   current=done.doc;inverses.unshift(done.inverse);patches.push(done.patch);
  }
  return {doc:current,patch:mergePatches(patches),inverse:{type:'batch',commands:inverses},stubbed:false};
 }
 if(type==='city.replan'){
  if(!runner||!generate)throw Error('Replanning needs the engine.');
  return {...await replan(doc,command,runner,generate),stubbed:false};
 }
 if(type==='city.restore'){
  // The saved id and revision are the server's, whatever the city looked like then.
  const back={...command.doc,header:{...command.doc.header,id:doc.header.id,revision:doc.header.revision}};
  return {doc:back,patch:{districts:command.doc.header.plan.districts.map(d=>d.id),terrain:true,arterials:true,replaced:command.doc.header.plan.districts.map(d=>d.id),whole:true},inverse:{type:'city.restore',doc},stubbed:false};
 }
 if(type==='batch'&&(command.commands||[]).some(c=>STAND_IN.engine.includes(c.type))){
  let current=doc;
  const inverses=[],patches=[];
  let stubbed=false;
  for(const part of command.commands){
   const done=await applyCommand(current,part,{runner,generate});
   current=done.doc;inverses.unshift(done.inverse);patches.push(done.patch);stubbed=stubbed||done.stubbed;
  }
  return {doc:current,patch:mergePatches(patches),inverse:{type:'batch',commands:inverses},stubbed};
 }
 const done=applyIntent(doc.header,command,doc.names);
 const next={...doc,header:done.header};
 if(done.names)next.names=done.names;
 return {doc:next,patch:done.patch,inverse:done.inverse,stubbed:done.patch.districts.length>0||done.patch.terrain};
}

/* ---- one editing session ------------------------------------------------ */

/**
 * The editor: the open document, the selection, the tool and the history. Events:
 *  'change'    {patch, stubbed, label}  after every applied command, undo or redo;
 *  'select'    {selection}
 *  'tool'      {tool}
 *  'pending'   {districts}              the districts waiting for a replan (stubbed edits)
 * A selection is {kind: 'district'|'planned'|'arterials'|'walls'|'plazas'|'landmarks'|
 * 'terrainEdits'|'eras'|'feature', id, …}, or null.
 */
export class CityEditor extends EventTarget{
 constructor({history,runner=null,generate=null}){
  super();
  this.history=history;this.runner=runner;this.generate=generate;
  this.doc=null;this.selection=null;this.tool='select';this.busy=false;
  this.pending=new Set();
  this.eraView=null;
 }
 open(doc){
  this.doc=doc;this.selection=null;this.pending.clear();this.eraView=null;
  this.history.clear();
  this._emit('select',{selection:null});
  this._emit('pending',{districts:[]});
 }
 setTool(tool){
  if(tool===this.tool)return;
  this.tool=tool;
  this._emit('tool',{tool});
 }
 select(selection){
  this.selection=selection||null;
  this._emit('select',{selection:this.selection});
 }
 /** Run a command and remember it. Resolves to the apply result, or null when nothing is open. */
 async run(command,label){
  if(!this.doc)return null;
  const result=await this._apply(command);
  this.history.push({label,command,inverse:result.inverse});
  this._after(result,label);
  return result;
 }
 async undo(){
  const entry=this.history.takeUndo();
  if(!entry)return null;
  let result;
  try{result=await this._apply(entry.inverse);}catch(error){this.history.restore(entry,'undo');throw error;}
  this.history.undid(entry,result.inverse);
  this._after(result,entry.label);
  return result;
 }
 async redo(){
  const entry=this.history.takeRedo();
  if(!entry)return null;
  let result;
  try{result=await this._apply(entry.command);}catch(error){this.history.restore(entry,'redo');throw error;}
  this.history.redid(entry,result.inverse);
  this._after(result,entry.label);
  return result;
 }
 async _apply(command){
  this.busy=true;
  try{return await applyCommand(this.doc,command,{runner:this.runner,generate:this.generate});}
  finally{this.busy=false;}
 }
 _after(result,label){
  this.doc=result.doc;
  const {patch}=result;
  if(patch.whole)this.pending.clear();
  for(const id of patch.replaced||[])this.pending.delete(id);
  if(result.stubbed)for(const id of patch.districts||[])if(!(patch.replaced||[]).includes(id))this.pending.add(id);
  // A selection whose item is gone is dropped.
  if(this.selection&&!this.selected())this.select(null);
  this._emit('change',{patch,stubbed:result.stubbed,label});
  this._emit('pending',{districts:[...this.pending]});
 }
 /** The selected item itself, looked up fresh in the document. */
 selected(){
  const s=this.selection,header=this.doc?.header;
  if(!s||!header)return null;
  if(s.kind==='planned')return header.plan.districts.find(d=>d.id===s.id)||null;
  if(s.kind==='feature')return s;
  const list=fullIntent(header.intent)[s.kind];
  return list?list.find(item=>item.id===s.id)||null:null;
 }
 /** The intent as it stands, with every collection present. */
 get intent(){return fullIntent(this.doc?.header?.intent);}
 _emit(name,detail){this.dispatchEvent(new CustomEvent(name,{detail}));}
}

/* ---- statistics --------------------------------------------------------- */

/** Litres a person a day a pre-modern city draws for drinking, cooking and washing. */
export const WATER_L_PER_PERSON=20;

/** Area (m²), people and density (people/km²) of an authored district, from its polygon and density. */
export function authoredDistrictStats(header,district){
 const area=district.polygon?.length>=3?ringArea(district.polygon):0;
 // The city's mean density sets what density 1 means for this city.
 const planned=header.plan.districts.reduce((n,d)=>n+(d.bbox[2]-d.bbox[0])*(d.bbox[3]-d.bbox[1]),0)||1;
 const mean=(header.stats?.people||0)/planned;
 const people=Math.round(area*mean*(district.density??DISTRICT_TYPE[district.type]?.density??1));
 return {area,people,density:area?people/(area/1e6):0};
}

export function plannedDistrictStats(header,d){
 const ring=districtRing(d),area=ringArea(ring),people=districtPeople(header,d);
 return {area,people,density:area?people/(area/1e6):0,buildings:d.counts.buildings||0,streets:d.counts.streets||0,blocks:d.counts.blocks||0};
}

export function wallStats(wall){
 const ring=Array.isArray(wall.circuit)?wall.circuit:null;
 const length=ring?lineLength(ring,true):0;
 const gates=Array.isArray(wall.gates)?wall.gates.length:null;
 const towers=ring&&wall.towers_m?Math.floor(length/wall.towers_m):null;
 return {length,gates,towers};
}

/** City-wide figures for the statistics panel. */
export function cityStats(header){
 const intent=fullIntent(header.intent),people=header.population.placed;
 const walls=intent.walls.filter(w=>!w.demolished).map(wallStats);
 return {
  people,
  districts:header.plan.districts.length,
  painted:intent.districts.filter(d=>Array.isArray(d.polygon)).length,
  arterials:intent.arterials.length,
  arterialLength:intent.arterials.reduce((n,a)=>n+lineLength(a.points),0),
  walls:walls.length,
  wallLength:walls.reduce((n,w)=>n+w.length,0),
  gates:walls.reduce((n,w)=>n+(w.gates||0),0),
  bridges:(header.plan.bridges||[]).length+intent.arterials.filter(a=>a.crossing==='bridge').length,
  waterM3:people*WATER_L_PER_PERSON/1000,
 };
}

/** Population and area per era: what the strip shows beside each era. */
export function eraStats(header){
 const intent=fullIntent(header.intent),total=intent.eras.reduce((n,e)=>n+(e.share||0),0)||1;
 return intent.eras.map(era=>({id:era.id,share:(era.share||0)/total,people:Math.round(header.population.target*(era.share||0)/total),
  districts:intent.districts.filter(d=>d.era===era.id).length,walls:intent.walls.filter(w=>w.era===era.id).length}));
}

/* ---- keyboard ----------------------------------------------------------- */

/** Tool shortcuts. Single letters, never with a modifier, never while typing in a field. */
export const TOOL_KEYS={v:'select',d:'district',f:'fill',a:'arterial',w:'walls',p:'plaza',l:'landmark',t:'terrain'};

/**
 * What a key press asks the builder for, or null. {kind: 'tool', tool} | {kind: 'undo'} |
 * {kind: 'redo'} | {kind: 'delete'} | {kind: 'cancel'} | {kind: 'finish'} | {kind: 'help'} |
 * {kind: 'back'} (remove the last point drawn).
 */
export function shortcutFor(event){
 const key=String(event.key||'');
 const mod=event.metaKey||event.ctrlKey;
 if(mod&&!event.altKey&&key.toLowerCase()==='z')return {kind:event.shiftKey?'redo':'undo'};
 if(mod&&!event.altKey&&key.toLowerCase()==='y')return {kind:'redo'};
 if(mod||event.altKey)return null;
 if(key==='Escape')return {kind:'cancel'};
 if(key==='Enter')return {kind:'finish'};
 if(key==='Delete')return {kind:'delete'};
 if(key==='Backspace')return {kind:'back'};
 if(key==='?')return {kind:'help'};
 const tool=TOOL_KEYS[key.toLowerCase()];
 if(tool&&!event.shiftKey)return {kind:'tool',tool};
 return null;
}
