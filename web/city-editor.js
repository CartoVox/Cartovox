/* SPDX-License-Identifier: MIT
 * CartoVox city editor (Delta V15): what an author can ask of a city, and the state of
 * one editing session.
 *
 * Every edit is a command (docs/design/city-builder-v15.md §5.5). The page speaks in the
 * author's terms (an item added to the plan, a value set, a feature named or locked) and
 * applyCommand turns that into the engine's own apply (web/cartovox-city-commands.js,
 * workstream A): the intent the edit leaves is handed to the engine, which plans the city
 * again and fills only the districts whose fill spec changed, so every other chunk stays
 * byte for byte. Its answer carries the exact inverse. What never reaches the ground (a
 * name, a lock on a street, the city's name) is changed here and undone here.
 *
 * A city with nothing planned yet is a sketch: a sheet of ground the author draws on
 * before the first Generate. Its edits change the plan and the ground's preview only.
 * This module draws nothing and touches no page, so Node tests drive it.
 */
import {distToSegment,segmentIntersect} from './cartovox-settlement-geom.js';
import {validateHeader,decodeChunk} from './cartovox-city-doc.js';
import {emptyIntent,cityReach} from './cartovox-city-plan.js';
import {apply as cityApply} from './cartovox-city-commands.js';
import {generateCity} from './cartovox-city.js';
import {flatField,fieldToDocument,fieldFromDocument,fieldFromSite} from './cartovox-city-terrain.js';
import {applyTerrainEdits,editBounds} from './cartovox-city-terrain-edit.js';
import {UNDERGROUND_FEATURES as UNDERGROUND_PARTS} from './cartovox-city-underground.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/* ---- what an author can choose ----------------------------------------- */

/**
 * District types. `colour` is map content (the paint overlay), not app chrome. Each id is
 * the engine's own district type (cartovox-city-districts.js DISTRICT_TYPES), so a district
 * painted as one is planned as one; tests/test_city_editor.py holds the two lists together.
 */
export const DISTRICT_TYPES=[
 {id:'old-town',label:'Old town',colour:'#b4694a',pattern:'organic',density:1.3},
 {id:'residential',label:'Residential',colour:'#c99a62',pattern:'auto',density:1},
 {id:'market',label:'Markets',colour:'#d9b23f',pattern:'organic',density:1.2},
 {id:'craft',label:'Craft quarter',colour:'#a57c52',pattern:'organic',density:1.1},
 {id:'docks',label:'Docks',colour:'#3f7f9a',pattern:'grid',density:1},
 {id:'warehouse',label:'Warehouses',colour:'#5f6f86',pattern:'grid',density:.7},
 {id:'industry',label:'Industry',colour:'#6b6460',pattern:'grid',density:.7},
 {id:'slums',label:'Slums',colour:'#8c5a3c',pattern:'organic',density:1.6},
 {id:'wealthy',label:'Wealthy quarter',colour:'#8e5aa0',pattern:'radial',density:.6},
 {id:'civic',label:'Temple and civic',colour:'#c25b7a',pattern:'radial',density:.8},
 {id:'university',label:'University',colour:'#4f6fb5',pattern:'insulae',density:.7},
 {id:'barracks',label:'Barracks',colour:'#7a4040',pattern:'grid',density:.6},
 {id:'park',label:'Park',colour:'#5f9a4f',pattern:'organic',density:.05},
 {id:'square',label:'Town square',colour:'#c9a86a',pattern:'organic',density:.05},
 {id:'green',label:'Town green',colour:'#7fae5f',pattern:'organic',density:.05},
 {id:'cemetery',label:'Cemetery',colour:'#6f7f63',pattern:'grid',density:.05},
 {id:'suburb',label:'Suburbs',colour:'#b7b46a',pattern:'suburb',density:.35},
 {id:'farm',label:'Farms',colour:'#9fae5a',pattern:'suburb',density:.08},
];
export const DISTRICT_TYPE=Object.fromEntries(DISTRICT_TYPES.map(t=>[t.id,t]));
/**
 * What a district is called by its type, in the district tool's words (untranslated), or
 * null: a churchyard between the roads is a cemetery that goes by its own word.
 */
export function districtTypeLabel(d){
 if(d?.place==='churchyard')return 'Churchyard';
 const type=String(d?.type||'');
 return DISTRICT_TYPE[type]?.label||null;
}

/** Street patterns a district can be filled with. `advanced` ones wait for the Everything depth. */
export const PATTERNS=[
 {id:'auto',label:'Let the city decide'},
 {id:'grid',label:'Grid'},
 {id:'organic',label:'Organic'},
 {id:'radial',label:'Radial'},
 {id:'mixed',label:'Patchwork'},
 {id:'avenues',label:'Avenues'},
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
 {id:'church',label:'Church',glyph:'✝'},
 {id:'mansion',label:'Mansion',glyph:'⌂'},
 {id:'barracks',label:'Barracks',glyph:'⚑'},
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
 {id:'tree',label:'Tree',glyph:'♠'},
 {id:'pond',label:'Pond',glyph:'≈'},
 {id:'well',label:'Well',glyph:'◉'},
];
export const LANDMARK_KIND=Object.fromEntries(LANDMARK_KINDS.map(k=>[k.id,k]));

/** Square sizes, metres across (the engine's `size`). */
export const PLAZA_SIZES=[
 {id:'small',label:'Small square',size:40},
 {id:'medium',label:'Square',size:70},
 {id:'large',label:'Large square',size:110},
 {id:'grand',label:'Grand plaza',size:160},
];

/**
 * Terrain operations: workstream B's terrain edits (cartovox-city-terrain-edit.js),
 * written in its own form, so the engine reads exactly what the tool drew. `shape` says
 * what the author draws: a polygon, a line or a point with a radius (a fill is a height,
 * and for a flood the point it rises from).
 */
export const TERRAIN_OPS=[
 {id:'land',label:'Add land',shape:'polygon'},
 {id:'water',label:'Cut water',shape:'polygon'},
 {id:'fill',label:'Fill water',shape:'fill'},
 {id:'river',label:'River',shape:'line',width:40},
 {id:'canal',label:'Canal',shape:'line',width:14},
 {id:'raise',label:'Hill',shape:'point',radius:400,height:40},
 {id:'valley',label:'Valley',shape:'line',radius:400,height:30},
 {id:'ridge',label:'Ridge',shape:'line',radius:400,height:40},
 {id:'lower',label:'Lower',shape:'point',radius:400,height:30},
 {id:'cliff',label:'Cliff',shape:'line',height:20},
 {id:'flatten',label:'Flatten',shape:'polygon'},
 {id:'contour',label:'Contour line',shape:'line',advanced:true},
 {id:'heightmap',label:'Heightmap import',shape:'file',advanced:true},
];
/** What drawn water is: the sea (a coast), a lake, a pond, or a salt flat (dry crust:
    walked over, never built on, cartovox-city-terrain.js SALT_KIND). */
export const WATER_KINDS=[
 {id:'sea',label:'Sea'},
 {id:'lake',label:'Lake'},
 {id:'pond',label:'Pond'},
 {id:'salt',label:'Salt flat'},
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
 {label:'Hamlet',people:150},
 {label:'Village',people:800},
 // A fresh blank city's own size (city-builder.html): quick to plan, and showing a
 // market town's burgage plots, inns and market place.
 {label:'Market town',people:3000},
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
export function unusualDensity(people,areaKm2){
 return areaKm2>0&&(people/areaKm2<50||people/areaKm2>60000);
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

/* ---- the author's ground, picked on the map ------------------------------ */

/** Terrain edits that put water on the map. The Select tool picks them before a district
    over them; drawn land, hills and the rest only where no district is. */
export const WATER_OPS=new Set(['water','fill','river','canal']);

/* Whether a terrain edit covers p. A fill covers the bodies it made on `field` (by its
   id); a line covers `reach` metres either side, or its own half width when wider. A
   heightmap covers its whole sheet, so it is picked from the Inspector's list only. */
function editCovers(edit,p,field,reach){
 if(edit.op==='fill'){
  if(!field)return false;
  const own=b=>b.polygon&&(b.id===edit.id||String(b.id).startsWith(edit.id+'.'));
  return [...(field.water||[]),...(field.salt||[])].some(b=>own(b)&&insideRing(p,b.polygon));
 }
 if(Array.isArray(edit.polygon)&&edit.polygon.length>=3)return insideRing(p,edit.polygon);
 if(edit.op==='stroke'){
  const d=edit.line.length===1?Math.hypot(p[0]-edit.line[0][0],p[1]-edit.line[0][1]):nearestOnLine(p,edit.line).distance;
  return d<=Math.max(reach,edit.radius);
 }
 if(Array.isArray(edit.line)&&edit.line.length>=2){
  const half=edit.width_m?edit.width_m/2:(edit.op==='ridge'||edit.op==='valley')?edit.radius||0:0;
  return nearestOnLine(p,edit.line).distance<=Math.max(reach,half);
 }
 if(Array.isArray(edit.centre))return Math.hypot(p[0]-edit.centre[0],p[1]-edit.centre[1])<=(edit.radius||0);
 return false;
}

/**
 * The author's terrain edit under a frame point, or null: the latest drawn wins where
 * edits overlap, as it lies on top of the ground. Water the world gave the place or the
 * engine made is no edit and is never returned. field: the ground (a fill's water is
 * where its ground put it); reach: metres a line is picked within.
 */
export function terrainEditAt(p,intent,{field=null,reach=0}={}){
 const edits=fullIntent(intent).terrainEdits;
 for(let i=edits.length-1;i>=0;i--)if(editCovers(edits[i],p,field,reach))return edits[i];
 return null;
}

/** The changes that move a terrain edit by (dx, dy) metres, or null for one that does not
    move (a fill to a sea level, a heightmap). A flood fill moves the point it rises from. */
export function movedTerrainEdit(item,dx,dy){
 if(!item)return null;
 const shift=p=>round1([p[0]+dx,p[1]+dy]);
 if(Array.isArray(item.polygon))return {polygon:item.polygon.map(shift)};
 if(Array.isArray(item.line))return {line:item.line.map(shift)};
 if(Array.isArray(item.centre))return {centre:shift(item.centre)};
 if(item.op==='fill'&&item.mode==='flood'&&Array.isArray(item.point))return {point:shift(item.point)};
 return null;
}

/* ---- the intent and its commands ---------------------------------------- */

export const COLLECTIONS=['districts','arterials','walls','plazas','landmarks','eras','terrainEdits'];

const PREFIX={districts:'p',arterials:'a',walls:'w',plazas:'s',landmarks:'l',eras:'e',terrainEdits:'t'};

export function fullIntent(intent){
 return {eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[],...(intent||{})};
}
const clone=value=>value===undefined?undefined:structuredClone(value);

/**
 * Streets and buildings the author locked: the header's `author.locks`, a list of feature
 * ids kept out of the intent (the engine plans from the intent; a lock on one street is
 * the author's, not the plan's) and kept by every engine command.
 */
export function featureLocks(header){return Array.isArray(header?.author?.locks)?header.author.locks:[];}

/**
 * The intent as the engine reads it: what the author drew, without what only the page
 * keeps. Names live in names.json, so renaming never replans; a district that keeps a
 * planned district's place carries no outline.
 */
export function engineIntent(intent){
 const out={...emptyIntent()};
 for(const key of Object.keys(out)){
  out[key]=(intent?.[key]||[]).map(item=>{
   const copy={...item};
   delete copy.name;
   if(key==='districts'&&!Array.isArray(copy.polygon))delete copy.polygon;
   return copy;
  });
 }
 return out;
}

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
 if(collection==='plazas'&&item.point){const half=(item.size||70)/2;return [item.point[0]-half,item.point[1]-half,item.point[0]+half,item.point[1]+half];}
 if(collection==='landmarks'&&item.point)return boxOf([item.point],60);
 if(collection==='terrainEdits'){
  if(item.op==='fill'||item.op==='stroke')return editBounds(item);
  if(item.polygon?.length)return boxOf(item.polygon);
  if(item.line?.length)return boxOf(item.line,item.width_m||40);
  if(item.centre)return boxOf([item.centre],item.radius||400);
  if(item.extent){const [x,y,w,h]=item.extent;return [x,y,x+w,y+h];}
 }
 return null;
}

/** Collect whole brush strokes, outlines and point placements in one undo.
 * Only the editor's numbered IDs qualify. Never erase a generated ward,
 * site, heightmap or a hidden locked road when painting across it. */
export function eraseDrawings(intent,line,radius){
 const commands=[];
 function hit(item){
  const ring=item.polygon||(Array.isArray(item.circuit)?item.circuit:null);
  const path=ring?[...ring,ring[0]]:item.line||item.points||[item.point||item.centre];
  if(!path[0])return false;
  const reach=radius+(item.radius||0);
  for(let i=0;i<line.length;i++){
   const a=line[i-1]||line[i],b=line[i];
   for(let j=0;j<path.length;j++){
    const c=path[j-1]||path[j],d=path[j];
    if(Math.max(a[0],b[0])+reach<Math.min(c[0],d[0])||Math.max(c[0],d[0])+reach<Math.min(a[0],b[0])
     ||Math.max(a[1],b[1])+reach<Math.min(c[1],d[1])||Math.max(c[1],d[1])+reach<Math.min(a[1],b[1]))continue;
    if(distToSegment(c,a,b)<=reach||distToSegment(d,a,b)<=reach||distToSegment(a,c,d)<=reach
     ||distToSegment(b,c,d)<=reach||segmentIntersect(a,b,c,d).kind!=='none')return true;
   }
  }
  return false;
 }
 for(const collection of ['terrainEdits','landmarks','plazas','districts','arterials','walls']){
  for(const item of intent?.[collection]||[]){
   if(item.locked||!item.id?.startsWith(PREFIX[collection])||!/^\d+$/.test(item.id.slice(1)))continue;
   if(hit(item))commands.push({type:'intent.remove',collection,id:item.id});
  }
 }
 return {type:'batch',commands};
}

/** A planned district's outline: the engine's boundary, else its box. */
export function districtRing(d){
 if(Array.isArray(d.boundary)&&d.boundary.length>=3)return d.boundary;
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
/**
 * names.json as the editor keeps it: {version: 1, names: {featureId: name}, locked:
 * [featureId], tongue?}. `locked` names are the author's; `tongue` is a blank city's
 * chosen language family.
 */
export function namesTable(names){
 return {...(names||{}),version:1,names:{...(names?.names||{})},locked:[...(names?.locked||[])]};
}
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
 *  feature.lock  {ids: [featureId], locked}   → header.author.locks
 *  feature.name  {id, name}                    (names.json, carried on the header pass)
 *  label.edit    {id: anchor, edit|null}       header.author.labels
 *  key.places    {keyPlaces: {only?, omit?, add?}|null}  header.author.keyPlaces
 *  city.set      {changes: {name?, population?}}
 *  underground.show {parts: {sewers?, cisterns?, catacombs?, tunnels?: boolean}}
 *                                              header.author.underground.hidden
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
  if(!COLLECTIONS.includes(collection))throw Error(t('Unknown part of the plan: {part}',{part:collection}));
  const list=intent[collection].slice();
  if(type==='intent.add'){
   const item=clone(command.item);
   if(!item||typeof item.id!=='string'||!item.id)throw Error(t('A new part of the plan needs an id.'));
   if(find(list,item.id).item)throw Error(t('That id is already in the plan: {id}',{id:item.id}));
   const at=Number.isInteger(command.index)?Math.max(0,Math.min(list.length,command.index)):list.length;
   list.splice(at,0,item);
   return {header:withIntent(header,{...intent,[collection]:list}),patch:patchFor(header,collection,[item]),inverse:{type:'intent.remove',collection,id:item.id}};
  }
  const {index,item}=find(list,command.id);
  if(!item)throw Error(t('Nothing in the plan has the id {id}',{id:command.id}));
  if(type==='intent.remove'){
   list.splice(index,1);
   return {header:withIntent(header,{...intent,[collection]:list}),patch:patchFor(header,collection,[item]),inverse:{type:'intent.add',collection,item:clone(item),index}};
  }
  const changes=clone(command.changes||{}),unset=command.unset||[];
  if('id' in changes)throw Error(t('An id never changes.'));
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
  const held=new Set(featureLocks(header)),changed=ids.filter(id=>held.has(id)!==locked);
  for(const id of changed)locked?held.add(id):held.delete(id);
  // No locks left, no list: a city that never had one looks as it did.
  const author={...(header.author||{}),locks:[...held].sort()};
  if(!author.locks.length)delete author.locks;
  const next={...header,author};
  if(!Object.keys(author).length)delete next.author;
  return {header:next,patch:{districts:[],terrain:false,arterials:false},inverse:{type:'feature.lock',ids:changed,locked:!locked}};
 }
 if(type==='label.edit'){
  // One name's lettering on the map (cartovox-city-labels.js), by its anchor. Here, not
  // only in applyCommand, so a rename and its lettering are one batch and one undo.
  const id=String(command.id||'');
  if(!/^[0-9a-f]{8}$/.test(id))throw Error(t('A label edit needs its anchor.'));
  const author={...(header.author||{})},labels={...(author.labels||{})};
  const prev=labels[id]?clone(labels[id]):null;
  if(command.edit)labels[id]=command.edit;
  else delete labels[id];
  if(Object.keys(labels).length>200)throw Error(t('A city keeps at most 200 label edits.'));
  if(Object.keys(labels).length)author.labels=labels;else delete author.labels;
  const next={...header,...(Object.keys(author).length?{author}:{})};
  if(!Object.keys(author).length)delete next.author;
  return {header:next,patch:{districts:[],terrain:false,arterials:false},inverse:{type,id,edit:prev}};
 }
 if(type==='key.places'){
  // What the Places key lists (cartovox-city-places.js keyChoice). The town's sights
  // with nothing left out or added is no setting at all, so the key is as it was.
  const prev=header.author?.keyPlaces?clone(header.author.keyPlaces):null;
  const raw=command.keyPlaces||{},next={};
  if(raw.only==='mine')next.only='mine';
  for(const name of ['omit','add'])if(Array.isArray(raw[name])&&raw[name].length)next[name]=clone(raw[name]);
  const author={...(header.author||{})};
  if(Object.keys(next).length)author.keyPlaces=next;else delete author.keyPlaces;
  const out={...header,...(Object.keys(author).length?{author}:{})};
  if(!Object.keys(author).length)delete out.author;
  return {header:out,patch:{districts:[],terrain:false,arterials:false},inverse:{type,keyPlaces:prev}};
 }
 if(type==='feature.name'){
  // A name the author writes is kept: a refresh of the city's names never replaces it.
  // `locked` alone keeps (or frees) the name a feature already has.
  const table=namesTable(names),id=String(command.id);
  const before=table.names[id],wasLocked=table.locked.includes(id);
  const name='name' in command?String(command.name??'').trim().slice(0,80):before||'';
  const locked=command.locked??('name' in command?!!name:wasLocked);
  if(name)table.names[id]=name;else delete table.names[id];
  table.locked=table.locked.filter(x=>x!==id);
  if(locked&&name)table.locked=[...table.locked,id].sort();
  return {header,names:table,patch:{districts:[],terrain:false,arterials:false,names:true},inverse:{type:'feature.name',id,name:before??'',locked:wasLocked}};
 }
 if(type==='underground.show'){
  // The parts of the underground the author hides; nothing is planned again.
  const hidden=new Set(header.author?.underground?.hidden||[]),before={};
  for(const [part,shown] of Object.entries(command.parts||{})){
   if(!UNDERGROUND_PARTS.includes(part))throw Error(t('Unknown part of the underground: {part}',{part}));
   before[part]=!hidden.has(part);
   if(shown)hidden.delete(part);else hidden.add(part);
  }
  const author={...(header.author||{})},list=UNDERGROUND_PARTS.filter(part=>hidden.has(part));
  if(list.length)author.underground={...(author.underground||{}),hidden:list};else delete author.underground;
  const next={...header,author};
  if(!Object.keys(author).length)delete next.author;
  return {header:next,patch:{districts:[],terrain:false,arterials:false},inverse:{type:'underground.show',parts:before}};
 }
 if(type==='city.set'){
  const changes=command.changes||{},before={};
  let next={...header};
  if('name' in changes){
   const name=String(changes.name).trim().slice(0,80);
   if(!name)throw Error(t('A city needs a name.'));
   before.name=header.name;next.name=name;
  }
  if('about' in changes){
   // "About this city": a few lines kept with the author's settings, which every replan
   // carries; an empty description leaves no trace in the header.
   const about=String(changes.about??'').replace(/\r\n?/g,'\n').trim().slice(0,1000);
   before.about=header.author?.about??'';
   const author={...(header.author||{})};
   if(about)author.about=about;else delete author.about;
   next.author=author;
   if(!Object.keys(author).length)delete next.author;
  }
  let districts=[];
  if('population' in changes){
   const people=Math.round(Number(changes.population));
   if(!Number.isInteger(people)||people<1||people>POPULATION_MAX)throw Error(t('Choose a population from 1 to 2,000,000.'));
   before.population=header.population.target;
   next.population={...header.population,target:people};
   next.recipe={...header.recipe,settlement:{...header.recipe.settlement,population:people}};
   districts=(header.plan?.districts||[]).map(d=>d.id);
  }
  return {header:next,patch:{districts,terrain:false,arterials:false},inverse:{type:'city.set',changes:before}};
 }
 throw Error(t('Unknown city command: {command}',{command:type}));
}

/* ---- apply: through the engine's commands ------------------------------- */

let engineApply=cityApply;
/** The engine's apply (workstream A's, by default); a test may hand in another. */
export function setEngineApply(apply){engineApply=typeof apply==='function'?apply:cityApply;}
/* After a replan, keep each label edit on its anchor. The editor does this, not the
   planner, so planning never imports the label drawing. */
async function applyEngine(doc,command,options){
 let result=await engineApply(doc,command,options);
 if(command?.type!=='restore'&&result?.patch?.districts?.length&&result.doc?.header?.author?.labels){
  const {rebindLabelEdits}=await import('./cartovox-city-labels.js');
  result={...result,doc:rebindLabelEdits(result.doc)};
 }
 // The key's chosen places follow theirs when a replan gives them new ids.
 if(command?.type!=='restore'&&result?.patch?.districts?.length&&result.doc?.header?.author?.keyPlaces){
  const {rebindKeyPlaces}=await import('./cartovox-city-places.js');
  const header=result.doc.header,chunks=new Map();
  try{
   for(const [id,value] of result.doc.chunks||[])chunks.set(id,value?.chunk?value:{chunk:decodeChunk(value)});
   const next=rebindKeyPlaces({header,chunks,names:result.doc.names?.names||{}});
   if(next)result={...result,doc:{...result.doc,header:{...header,author:{...header.author,keyPlaces:next}}}};
  }catch{/* the choices stand as they were */}
 }
 return result;
}

/** Whether a document is a sketch: ground and a plan drawn on it, nothing planned yet. */
export function isSketch(doc){return !!doc?.sketch;}

/** Whether a document is a castle on its own (city-castle.js), planned by the castle planner. */
export function isCastleDoc(doc){
 const recipe=doc?.header?.recipe;
 return recipe?.engine==='castle'&&recipe.castle?.town===false;
}

/**
 * What changed between two documents, as the page needs it: `replaced` districts have
 * new chunk bytes, `gone` ones left the plan, `terrain` is new ground, and `whole` says
 * the tile workers must take the city again (new ground, a new sheet, a district gone).
 */
export function changeOf(before,after){
 const a=new Map(before.header.plan.districts.map(d=>[d.id,d.sha256]));
 const b=new Map(after.header.plan.districts.map(d=>[d.id,d.sha256]));
 const replaced=[...b.keys()].filter(id=>a.get(id)!==b.get(id)).sort();
 const gone=[...a.keys()].filter(id=>!b.has(id)).sort();
 const terrain=before.terrainFiles!==after.terrainFiles;
 const sheet=JSON.stringify(before.header.frame.extent)!==JSON.stringify(after.header.frame.extent);
 return {districts:[...replaced,...gone].sort(),replaced,gone,terrain,arterials:replaced.includes('arterials'),
  whole:terrain||sheet||gone.length>0,names:before.names!==after.names};
}
const unchanged=names=>({districts:[],replaced:[],gone:[],terrain:false,arterials:false,whole:false,names});

/**
 * A structural change: the engine plans the city again from `header` (the intent, the
 * recipe and the population the edit leaves) and fills only the districts whose spec
 * changed. `command` is an engine command of its own (a regeneration); otherwise the
 * engine's set-intent hands it the new intent. The engine compares the new intent with
 * the document's, so the document it is given keeps the intent it had.
 */
async function viaEngine(doc,header,names,command,options){
 const intent=engineIntent(header.intent);
 const passed={...doc,names,header:{...header,intent:engineIntent(doc.header.intent)}};
 const result=await applyEngine(passed,command||{type:'set-intent',intent},{runner:options.runner||undefined,onProgress:options.onProgress||null});
 const next={...doc,...result.doc};
 // The planner needs no display names, but the edited eras still do.
 if(next.header.intent.eras)next.header.intent.eras=next.header.intent.eras.map(e=>{
  const name=header.intent.eras?.find(old=>old.id===e.id)?.name;
  return name?{...e,name}:e;
 });
 // The engine's restore puts back the chunks and the ground it replaced; the header is
 // the one before this edit, the document's own, not the one handed to the engine.
 const inverse={type:'engine.restore',restore:{...result.inverse,header:clone(doc.header)},...(names!==doc.names?{names:doc.names}:{})};
 return {doc:next,patch:changeOf(doc,next),inverse};
}

async function restoreVia(doc,command,{runner}){
 const result=await engineApply(doc,command.restore,{runner:runner||undefined});
 const next={...doc,...result.doc,names:command.names??result.doc.names};
 return {doc:next,patch:changeOf(doc,next),inverse:{type:'engine.restore',restore:result.inverse,...(next.names!==doc.names?{names:doc.names}:{})}};
}

/* ---- a world city grown past its site -------------------------------------- */

/** The widest site a world city is read at, metres. */
export const SITE_MAX_M=40000;
/** The site extent a world city of `people` is first read at: as wide as the sheet the
    engine would first grow it on, in whole hundreds of metres. */
export function siteExtentFor(people,intent=null,targetAreaKm2=null){
 return Math.min(SITE_MAX_M,Math.ceil(2*cityReach(people,intent,targetAreaKm2).half/100)*100);
}

/**
 * The wider ground a world city needs for `people`, in document form ({meta, height,
 * water}), or null when the ground it stands on is already as wide as a sheet for them.
 * `readSite(extentM, cellM)` answers the city-site endpoint for the city's place; the
 * sheet widens (to SITE_MAX_M at most) until a trial plan's footprint holds everyone or
 * no more land is within reach, so the city spreads over the real ground round it,
 * kept off its sea, lakes and steep slopes. `runner` is generateCity's ({plan}).
 */
export async function widerGround(doc,people,{readSite,runner}){
 const h=doc.header,meta=h.terrain,have=Math.min(meta.cols,meta.rows)*meta.cell_m;
 const intent=engineIntent(h.intent),cell=people<50000?5:10;
 let extent=siteExtentFor(people,intent,h.recipe.settlement.targetAreaKm2),ground=null;
 if(extent<=have)return null;
 for(let attempt=0;attempt<3;attempt++){
  const files=fieldToDocument(await fieldFromSite(await readSite(extent,cell)));
  ground={meta:files.meta,height:files.height,water:files.water};
  // A plan alone (no fill) says whether the land within reach holds everyone.
  const trial=await runner.plan({version:1,recipe:{...h.recipe,settlement:{...h.recipe.settlement,population:people}},id:h.id,name:h.name,
   site:h.frame.site??null,terrain:{...ground},intent,style:h.style||{palette:'plan'}});
  if(trial.layout?.reached!==false||extent>=SITE_MAX_M)break;
  extent=Math.min(SITE_MAX_M,Math.ceil(extent*1.6/100)*100);
 }
 return ground;
}

/* ---- what a plan asks of the page ----------------------------------------- */

/** The memory the window's page needs to plan and show a city of `people`, GB: measured
    in Chromium, about 1.7 GB for a million and 2.7 GB for two million. */
export function pageMemoryGB(people){
 return .6+1.05*Math.max(0,Number(people)||0)/1e6;
}
/** Asked of the author before a plan of this many people or more on a small machine. */
export const ASK_FROM_PEOPLE=200000;
/** Memory the rest of the machine keeps free beyond what the page needs, GB. */
export const MEMORY_MARGIN_GB=1;
/** Whether to ask before planning `people`, from what the machine says of its memory:
    `availableGB`, the server's reading of free memory, is measured and used first (a
    32 GB machine is read as itself, a busy one by what it has left); without it
    `deviceGB`, the browser's navigator.deviceMemory, a rounded total browsers cap at
    8 GB, asks when the page would need more than half of it. A machine that says
    nothing is never asked. */
export function askBeforePlanning(people,{availableGB,deviceGB}={}){
 if(!(people>=ASK_FROM_PEOPLE))return false;
 const free=Number(availableGB);
 if(free>0)return pageMemoryGB(people)+MEMORY_MARGIN_GB>free;
 const gb=Number(deviceGB);
 return gb>0&&pageMemoryGB(people)>gb/2;
}

/* ---- the sketch: ground to draw on before the first plan ----------------- */

/**
 * The sheet a blank city is drawn on: half its side, metres. A city on given ground does
 * not widen its sheet, so this is the room the engine's own blank sheet grows to, with
 * headroom for a shore or a spit that hems the city in.
 */
export function sketchHalf(population,targetAreaKm2=null){
 if(targetAreaKm2)return siteExtentFor(population,null,targetAreaKm2)/2;
 const people=Math.max(1,Math.min(POPULATION_MAX,Math.round(Number(population)||1)));
 const extent=Math.max(2000,Math.min(40000,4.5*9*Math.sqrt(people/8)));
 return Math.ceil(extent*.75/100)*100;
}
/** The flat ground of a blank sheet, in document form (cartovox-city-terrain.js). */
export function blankGround(population,elevation=0,targetAreaKm2=null){
 const half=sketchHalf(population,targetAreaKm2);
 return fieldToDocument(flatField({extent:[-half,-half,2*half,2*half],cellM:Math.max(population<50000?5:10,targetAreaKm2?Math.ceil(2*half/2048):0),heightM:elevation,water:[]}));
}
/* The sketch's ground: its flat sheet with the author's terrain edits on it. */
function sketchGround(doc){
 const base=doc.sketch.base,field=fieldFromDocument(base.meta,base.height,base.water);
 const edits=fullIntent(doc.header.intent).terrainEdits;
 // Nothing drawn yet: the flat sheet itself, not three more copies of a grid that is
 // millions of cells on a metropolis's sheet.
 if(!edits.length)return {...doc,terrain:field,terrainFiles:{height:base.height,water:base.water},header:{...doc.header,terrain:base.meta}};
 const edited=applyTerrainEdits(field,edits);
 const files=fieldToDocument(edited);
 return {...doc,terrain:edited,terrainFiles:{height:files.height,water:files.water},header:{...doc.header,terrain:files.meta}};
}

/**
 * A blank city's sheet before its first plan: {header, chunks (none), terrainFiles,
 * names, sketch: {base}}. The header has the document's shape with no districts, so the
 * view shows the ground and the tools draw on it; Generate plans the city on it.
 */
export function sketchCity(recipe){
 const population=recipe.settlement.population;
 const base=blankGround(population,recipe.settlement.elevation??0,recipe.settlement.targetAreaKm2);
 const [ox,oy]=base.meta.origin,w=base.meta.cols*base.meta.cell_m,h=base.meta.rows*base.meta.cell_m;
 const header={format:'cartovox-city',version:1,id:'unsaved',name:recipe.settlement.name,seed:recipe.seed>>>0,
  engine:{id:'cartovox-city',version:'sketch'},population:{target:population,placed:0},
  frame:{units:'m',axes:'x-east-y-south',extent:[ox,oy,w,h],site:null},culture:null,style:{palette:'plan'},
  terrain:base.meta,recipe,intent:fullIntent(null),
  plan:{footprint:[],arterials:{nodes:[],edges:[],ports:[]},districts:[],walls:[],bridges:[],harbours:[]},
  index:{tile_m:512,tiles:{}},stats:{districts:0,streets:0,blocks:0,lots:0,buildings:0,props:0,people:0},diagnostics:[],revision:0};
 return sketchGround({header,chunks:new Map(),terrainFiles:{height:base.height,water:base.water},names:namesTable(null),sketch:{base}});
}

/**
 * The city input that plans a sketch: its flat sheet (widened if the city outgrew it)
 * and everything drawn on it. The engine lays the terrain edits on that ground.
 */
export function sketchInput(doc,recipe){
 let base=doc.sketch.base;
 if(sketchHalf(recipe.settlement.population,recipe.settlement.targetAreaKm2)>-base.meta.origin[0])base=blankGround(recipe.settlement.population,recipe.settlement.elevation??0,recipe.settlement.targetAreaKm2);
 return {version:1,recipe,name:recipe.settlement.name,site:null,terrain:{meta:base.meta,height:base.height,water:base.water},
  intent:engineIntent(doc.header.intent),style:doc.header.style||{palette:'plan'}};
}

/**
 * The terrain edits the author drew on a planned city (not a sketch, not a castle on its
 * own), in the engine's form, or null when there are none.
 */
export function drawnEdits(doc){
 if(!doc?.header||isSketch(doc)||isCastleDoc(doc))return null;
 const edits=engineIntent(doc.header.intent).terrainEdits;
 return edits.length?edits:null;
}

/* A blank sheet for `recipe`'s city, in the input's ground form. */
function blankSheet(recipe){
 const sheet=blankGround(recipe.settlement.population,recipe.settlement.elevation??0,recipe.settlement.targetAreaKm2);
 return {meta:sheet.meta,height:sheet.height,water:sheet.water};
}

/**
 * The input Generate city plans from the form's `recipe`, keeping the ground the author
 * drew on the open document `doc`. A sketch is planned with everything drawn on it; a
 * planned city's terrain edits are laid again on the new city's ground: the ground read
 * for a world place (`site`, `terrain`), else a blank sheet sized for the new city.
 * Before, a city whose ground was drawn with the Terrain tool went back to plain ground
 * when Generate city was pressed again.
 */
export function planInput(doc,recipe,{site=null,terrain=null,siteEdits=null}={}){
 if(isSketch(doc)&&!terrain)return sketchInput(doc,recipe);
 const input={version:1,recipe,name:recipe.settlement.name,site,terrain};
 // A town site (city-tools-sites.js) replaces the earlier site's edits and keeps the rest.
 const drawn=drawnEdits(doc)||[];
 const edits=siteEdits?[...siteEdits,...drawn.filter(e=>!String(e.id).startsWith('site.'))]:drawn;
 if(!edits.length)return input;
 return {...input,terrain:terrain||blankSheet(recipe),intent:engineIntent({terrainEdits:edits})};
}

/**
 * The ground a castle on its own is planned on, keeping what the author drew: a sketch's
 * drawn sheet, or a planned city's terrain edits laid on `terrain` (a world place's
 * ground) or a blank sheet. The castle planner keeps no terrain edits of its own, so
 * they are laid into the ground. Returns `terrain` itself when nothing was drawn.
 */
export function castleGround(doc,recipe,terrain=null){
 const sketch=isSketch(doc)&&!terrain;
 const edits=sketch?engineIntent(doc.header.intent).terrainEdits:drawnEdits(doc)||[];
 if(!edits.length)return terrain;
 const base=sketch?doc.sketch.base:terrain||blankSheet(recipe);
 const files=fieldToDocument(applyTerrainEdits(fieldFromDocument(base.meta,base.height,base.water),edits));
 return {meta:files.meta,height:files.height,water:files.water};
}

/** Whether `doc` holds drawing a world place's plan would set aside: a blank sheet drawn
    on, or a city on blank ground with terrain edits. */
export function drawnOnBlank(doc){
 if(!doc?.header||doc.header.frame?.site)return false;
 if(isSketch(doc))return COLLECTIONS.some(key=>(doc.header.intent?.[key]||[]).length>0);
 return !!drawnEdits(doc);
}

/* ---- apply ---------------------------------------------------------------- */

/**
 * apply(doc, command) → {doc, patch: {districts, replaced, gone, terrain, arterials,
 * whole, names}, inverse}. doc is {header, chunks: Map, terrainFiles, names, …}; it is
 * never changed in place. Besides applyIntent's commands:
 *  district.regenerate     {id, seed?}  one district again with a new seed
 *  city.regenerate_unlocked             every unlocked district again
 *  city.rebalance                       the people districts lost moved to ones with room
 *  castle.set {changes: {style?, moat?, seed?, population?}}  a castle on its own planned
 *                                       again; a castle's regeneration and population
 *                                       change go the same way (city-castle.js)
 *  engine.restore / city.restore        the inverses these hand back
 * Options: {runner: generateCity's ({plan, fill}), generate: generateCity, onProgress}.
 */
export async function applyCommand(doc,command,{runner=null,generate=generateCity,onProgress=null}={}){
 const type=command?.type,options={runner,generate,onProgress};
 if(type==='building.scene'||type==='building.person'){
  // Store only the author's links and kept people. The premises can still
  // change on a replan without freezing a generated purpose or trade.
  const {slot,place:{anchor,at}}=command;
  const scene=type==='building.scene',field=scene?'scenes':'occupants',key=scene?'scene':'person';
  if(scene?!['plans','street'].includes(slot):!/^[a-z]+(?:-[0-9]+)?$/.test(slot))throw TypeError(slot);
  const header={...doc.header},author={...header.author},buildings={...author.buildings};
  const row={at,...buildings[anchor]},entries={...row[field]},prev=entries[slot]??null;
  if(command[key]==null)delete entries[slot];else entries[slot]=command[key];
  if(Object.keys(entries).length)row[field]=entries;else delete row[field];
  globalThis.CartoVoxCityUses.validateBuildings({[anchor]:row});
  if(Object.keys(row).length>1)buildings[anchor]=row;else delete buildings[anchor];
  if(Object.keys(buildings).length)author.buildings=buildings;else delete author.buildings;
  if(Object.keys(author).length)header.author=author;else delete header.author;
  return {doc:{...doc,header},patch:unchanged(false),inverse:{...command,[key]:prev}};
 }
 if(type==='city.look'){
  const header={...doc.header,style:{...doc.header.style,palette:command.palette}};
  return {doc:{...doc,header},patch:unchanged(false),inverse:{type, palette:doc.header.style?.palette||'plan'}};
 }
 if(type==='lettering.set'||type==='label.edit'){
  const author={...(doc.header.author||{})};
  if(type==='lettering.set'){
   const prev=author.lettering?structuredClone(author.lettering):null;
   if(command.lettering&&Object.keys(command.lettering).length)author.lettering=command.lettering;
   else delete author.lettering;
   const header={...doc.header,...(Object.keys(author).length?{author}:{})};
   if(!Object.keys(author).length)delete header.author;
   return {doc:{...doc,header},patch:unchanged(false),inverse:{type,lettering:prev}};
  }
  const done=applyIntent(doc.header,command);
  return {doc:{...doc,header:done.header},patch:unchanged(false),inverse:done.inverse};
 }
 if(type==='engine.restore')return restoreVia(doc,command,options);
 if(type==='city.restore'){
  // The saved id and revision are the server's, whatever the city looked like then.
  // An exact restore (a Generate's previous city) keeps its own header too.
  const exact=!!command.exact;
  const back=exact?command.doc:{...command.doc,header:{...command.doc.header,id:doc.header.id,revision:doc.header.revision}};
  return {doc:back,patch:{...changeOf(doc,back),...(exact?{whole:true}:{})},
   inverse:{type:'city.restore',doc,...(exact?{exact:true}:{})}};
 }
 if(isCastleDoc(doc)){
  // A castle on its own is planned by the castle planner (city-castle.js), not the
  // city engine: new choices, a new seed or a new household plan it again whole.
  const changes=type==='castle.set'?command.changes||{}
   :type==='district.regenerate'||type==='city.regenerate_unlocked'?{seed:Number.isInteger(command.seed)?command.seed:(doc.header.seed+7919)%2147483647}
   :type==='city.set'&&'population' in (command.changes||{})?{population:command.changes.population}:null;
  if(changes){
   const {replanCastle}=await import('./city-castle.js');
   let next=await replanCastle(doc,changes);
   if(type==='city.set'&&'name' in command.changes)next={...next,header:applyIntent(next.header,{type:'city.set',changes:{name:command.changes.name}}).header};
   return {doc:next,patch:changeOf(doc,next),inverse:{type:'city.restore',doc}};
  }
 }
 if(type==='castle.set')throw Error(t('Only a castle on its own has castle choices.'));
 if(type==='plot.edit'){
  // One plot or building changed by hand (cartovox-city-plots.js): one chunk is edited,
  // nothing is planned again. A stamped landmark takes the name the author gave it.
  if(isSketch(doc)||isCastleDoc(doc))throw Error(t('Generate the city first.'));
  const result=await applyEngine(doc,command.edit,{runner:runner||undefined});
  let names=result.doc.names;
  const made=result.created||[];
  if(command.name&&made.length)names=applyIntent(doc.header,{type:'feature.name',id:made.at(-1),name:command.name},names).names;
  const next={...doc,...result.doc,names};
  const inverse={type:'engine.restore',restore:{...result.inverse,header:clone(doc.header)},...(names!==doc.names?{names:doc.names}:{})};
  return {doc:next,patch:changeOf(doc,next),inverse,created:made};
 }
 if(type==='city.rebalance'){
  // The people a redrawn district lost, moved to districts with room (only when asked).
  if(isSketch(doc)||isCastleDoc(doc))throw Error(t('Generate the city first.'));
  return viaEngine(doc,doc.header,doc.names,{type:'rebalance-town'},options);
 }
 if(type==='district.regenerate'||type==='city.regenerate_unlocked'){
  if(isSketch(doc))throw Error(t('Generate the city first.'));
  const engine=type==='city.regenerate_unlocked'?{type:'regenerate-all'}
   :{type:'regenerate-district',district:String(command.id),...(Number.isInteger(command.seed)?{seed:command.seed>>>0}:{})};
  return viaEngine(doc,doc.header,doc.names,engine,options);
 }
 if(type==='city.set'&&command.changes?.ground){
  // A world city grown past its site: its people on the wider ground read at its place
  // (city-builder.js). The ground is centred on the place as before, so what the author
  // drew, painted, placed and locked stays where it stands; the terrain edits are laid
  // on the new ground again. Undo puts the whole city back, ground and all.
  if(isSketch(doc)||isCastleDoc(doc))throw Error(t('Only a planned city stands on wider ground.'));
  const {ground,...changes}=command.changes;
  const grown={...doc,header:{...doc.header,terrain:ground.meta},terrainFiles:{height:ground.height,water:ground.water}};
  const done=applyIntent(grown.header,{type:'city.set',changes},doc.names);
  const result=await viaEngine(grown,done.header,done.names??doc.names,null,options);
  return {doc:result.doc,patch:changeOf(doc,result.doc),inverse:{type:'city.restore',doc}};
 }
 const done=applyIntent(doc.header,command,doc.names);
 const names=done.names??doc.names;
 if(isSketch(doc)){
  let next={...doc,header:done.header,names};
  const ground=JSON.stringify(fullIntent(doc.header.intent).terrainEdits)!==JSON.stringify(fullIntent(done.header.intent).terrainEdits);
  if(ground)next=sketchGround(next);
  return {doc:next,patch:{...unchanged(names!==doc.names),terrain:ground,whole:ground},inverse:done.inverse};
 }
 const structural=JSON.stringify(engineIntent(doc.header.intent))!==JSON.stringify(engineIntent(done.header.intent))
  ||done.header.population.target!==doc.header.population.target;
 if(!structural){
  const next={...doc,header:done.header,names};
  if(done.header.name!==doc.header.name)validateHeader(next.header);
  return {doc:next,patch:unchanged(names!==doc.names),inverse:done.inverse};
 }
 if(isCastleDoc(doc))throw Error(t('A castle on its own is planned from its walls inward. To build a town round it, plan a town and place a Castle landmark in it.'));
 return viaEngine(doc,done.header,names,null,options);
}

/* The header an edit leaves, before the engine plans it: an undo's is the header it
   puts back; null for a command only the engine can answer (a regeneration). */
function previewHeader(doc,command){
 if(command?.type==='engine.restore')return command.restore.header;
 if(!['intent.add','intent.remove','intent.set','batch'].includes(command?.type))return null;
 try{return applyIntent(doc.header,command,doc.names).header;}catch{return null;}
}

/* ---- one editing session ------------------------------------------------ */

/**
 * The editor: the open document, the selection, the tool and the history. Events:
 *  'change'    {patch, label}  after every applied command, undo or redo;
 *  'select'    {selection}
 *  'tool'      {tool}
 *  'preview'   {}              the edit being planned is shown (`showing`), or no longer is
 *  'idle'      {}              the engine has finished with a command, made or not
 * A selection is {kind: 'district'|'planned'|'arterials'|'walls'|'plazas'|'landmarks'|
 * 'terrainEdits'|'eras'|'feature', id, …}, or null.
 */
export class CityEditor extends EventTarget{
 constructor({history,runner=null,generate=generateCity}){
  super();
  this.history=history;this.runner=runner;this.generate=generate;
  this.doc=null;this.selection=null;this.tool='select';this.busy=false;
  this.eraView=null;
  this.onProgress=null;
  // The header an edit leaves while the engine plans it, so what was drawn shows at once.
  this.draft=null;
 }
 /** The header to draw the plan from: the edit being planned, else the document's. */
 get showing(){return this.draft||this.doc?.header||null;}
 open(doc,{keepHistory=false}={}){
  this.doc=doc;this.selection=null;this.eraView=null;
  if(!keepHistory)this.history.clear();
  this._emit('select',{selection:null});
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
  const result=await this._shown(command);
  this.history.push({label,command,inverse:result.inverse});
  this._after(result,label);
  return result;
 }
 async undo(){
  const entry=this.history.takeUndo();
  if(!entry)return null;
  let result;
  try{result=await this._shown(entry.inverse);}catch(error){this.history.restore(entry,'undo');throw error;}
  this.history.undid(entry,result.inverse);
  this._after(result,entry.label);
  return result;
 }
 async redo(){
  const entry=this.history.takeRedo();
  if(!entry)return null;
  let result;
  try{result=await this._shown(entry.redo||entry.command);}catch(error){this.history.restore(entry,'redo');throw error;}
  this.history.redid(entry,result.inverse);
  this._after(result,entry.label);
  return result;
 }
 /* Apply a command, showing the plan it leaves while the engine works on the city. */
 async _shown(command){
  this.draft=previewHeader(this.doc,command);
  if(this.draft){
   this._emit('preview',{});
   // Let the page draw the plan (one frame) before the engine's work holds the main thread.
   await new Promise(resolve=>globalThis.requestAnimationFrame
    ?requestAnimationFrame(()=>setTimeout(resolve,0)):setTimeout(resolve,0));
  }
  try{return await this._apply(command);}
  finally{if(this.draft){this.draft=null;this._emit('preview',{});}}
 }
 async _apply(command){
  this.busy=true;
  try{return await applyCommand(this.doc,command,{runner:this.runner,generate:this.generate,onProgress:this.onProgress});}
  finally{this.busy=false;this._emit('idle',{});}
 }
 _after(result,label){
  this.doc=result.doc;
  // A selection whose item is gone is dropped.
  if(this.selection&&!this.selected())this.select(null);
  this._emit('change',{patch:result.patch,label});
 }
 /** The selected item itself, looked up fresh in the document. */
 selected(){
  const s=this.selection,header=this.doc?.header;
  if(!s||!header)return null;
  if(s.kind==='planned')return header.plan.districts.find(d=>d.id===s.id)||null;
  if(s.kind==='feature'||s.kind==='label')return s;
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

/** People a planned district holds: its own count once the engine gives one, else its share of buildings. */
export function districtPeople(header,d){
 if(Number.isFinite(d.people))return d.people;
 const all=header.plan.districts.reduce((n,x)=>n+(x.counts.buildings||0),0)||1;
 return Math.round((header.stats?.people||0)*(d.counts.buildings||0)/all);
}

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

/** A wall's figures. One the planner laid out (circuit 'auto' or 'rect') holds
 *  no line of its own: its length and gates are those of the planned wall. */
export function wallStats(wall,planned=null){
 const ring=Array.isArray(wall.circuit)?wall.circuit:null;
 const length=ring?lineLength(ring,true):planned?.length_m||0;
 const gates=Array.isArray(wall.gates)?wall.gates.length:Array.isArray(planned?.gates)?planned.gates.length:null;
 const towers=length&&wall.towers_m?Math.floor(length/wall.towers_m):null;
 return {length,gates,towers};
}

/** City-wide figures for the statistics panel. */
export function cityStats(header){
 const intent=fullIntent(header.intent),people=header.population.placed;
 const walls=intent.walls.filter(w=>!w.demolished)
  .map(wall=>wallStats(wall,header.plan.walls?.find(row=>row.id===wall.id)));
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
export const TOOL_KEYS={v:'select',d:'district',f:'fill',a:'arterial',w:'walls',p:'plaza',l:'landmark',t:'terrain',k:'lake',r:'river',m:'measure'};

/**
 * What a key press asks the builder for, or null. {kind: 'tool', tool} | {kind: 'undo'} |
 * {kind: 'redo'} | {kind: 'delete'} | {kind: 'cancel'} | {kind: 'finish'} | {kind: 'help'} |
 * {kind: 'inspector'} | {kind: 'back'} (remove the last point drawn).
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
 if(key.toLowerCase()==='i'&&!event.shiftKey)return {kind:'inspector'};
 const tool=TOOL_KEYS[key.toLowerCase()];
 if(tool&&!event.shiftKey)return {kind:'tool',tool};
 return null;
}
