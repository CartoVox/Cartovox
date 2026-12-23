/* SPDX-License-Identifier: MIT
 * CartoVox city commands (Delta V15): every edit to a city document, and its undo.
 *
 *   apply(doc, command, {runner, onProgress}) → Promise<{doc, patch, inverse}>
 *   patch = {districts: [ids whose chunk changed, appeared or went], terrain, arterials}
 *
 * Commands (`type`): paint-district {polygon, district_type?, pattern?, density?, id?},
 * set-district {district, district_type?, pattern?, density?, name?}, set-pattern {district,
 * pattern}, lock-district {district, locked}, regenerate-district {district, seed?},
 * regenerate-all, rebalance-town (the people a redrawn district lost moved to districts with
 * room: townShortfall), draw-arterial {points, class?, locked?, id?} (the same id moves it),
 * add-wall {era?, circuit?, demolished?, id?}, add-plaza {point, size?, id?}, add-landmark
 * {point, kind?, size?, id?}, set-eras {eras}, set-intent {intent} (the whole intent at
 * once, terrain edits included: the page's own editing), delete {id} (anything drawn, or
 * a feature id), delete-feature {id}, move-feature {id, dx, dy}, the plot edits
 * (cartovox-city-plots.js: split-lot, merge-lots, reshape-lot, delete-building,
 * stamp-building), and restore (an inverse).
 *
 * Terrain edits (`intent.terrainEdits`) are applied to the ground under them
 * (`terrainFiles.base`, cartovox-city-plan.js cityGround) at every replan, so the
 * document's terrain changes with them and a restore puts it back. A replan of a city
 * whose recipe changed (its population, say) is a whole new plan: every district is
 * filled again, and the people per unit of ground are set afresh.
 *
 * Structural commands change the author's intent (an arterial drawn, a district painted,
 * a wall set, a square placed, a district regenerated) and replan the city. A replan is
 * deterministic, so every district whose fill spec comes out the same keeps its chunk
 * byte for byte, and only the districts the edit reached are filled again. Feature
 * commands change one chunk's features without replanning. Each answer carries its
 * inverse, a `restore` of the header and the chunks it replaced, so undo puts the city
 * back exactly; applying that inverse answers with the redo.
 *
 * Every command that changes a district increments that district's `revision` and
 * records its new `sha256`, `bytes` and `counts`: the tile cache keys on the revision.
 */
import {divideTown,inlineRunner,moveShortfall,finishHeader,districtEntry,assembleCity,recipeKey} from './cartovox-city.js';
import {editUse,followPremises} from './cartovox-city-premises.js';
import {buildingPlace,selectChunk,featureId,ringOf,decodeChunk,encodeChunk,sha256Hex,specHash,chunkCounts,parseFeatureId,tileIndex,validateHeader,canonicalJSON,CLASS_ORDER,CLASSES,NONE} from './cartovox-city-doc.js';
import {convexHull,segmentIntersect,area,bbox,pointInRing,centroid,ringsOverlap,dist,distToSegment} from './cartovox-settlement-geom.js';
import {streetClearance} from './cartovox-settlement-locked-streets.js';
import * as Det from './cartovox-settlement-math.js';
import {isObjectMark} from './cartovox-city-layout.js';
import {intentSquareRing,squareFurniture} from './cartovox-city-squares.js';
import {fieldToDocument,fieldFromDocument} from './cartovox-city-terrain.js';
import {cleanTerrainEdit,editBounds} from './cartovox-city-terrain-edit.js';
import {PLOT_COMMANDS,editPlot,ensurePeople,chunkPeople} from './cartovox-city-plots.js';
import {compoundParts,fitCompound} from './cartovox-city-compounds.js';
import {drawnStanding,hasDocks,waterTest,keepStreetsOffWater,dropBuildings,wetFootprint,layDocks,removeDocks,docksStand} from './cartovox-city-shore.js';
const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** The commands apply() takes, by `type`. */
export const STRUCTURAL=['paint-district','set-district','set-pattern','lock-district','regenerate-district','regenerate-all','rebalance-town',
 'draw-arterial','add-wall','add-plaza','add-landmark','set-eras','set-intent','delete'];
export const FEATURE=['building-use','delete-feature','move-feature',...PLOT_COMMANDS];
export const COMMANDS=[...STRUCTURAL,...FEATURE,'restore'];
/** Undo keeps this many steps (Settlement Studio's own history length). */
export const HISTORY_LIMIT=60;

const clone=value=>structuredClone(value);
const short=/^[A-Za-z0-9_-]{1,40}$/;

/* A fresh id for a new intent item: `prefix-n`, the first n not already used. */
function freshId(list,prefix){
 const used=new Set(list.map(item=>String(item.id)));
 for(let n=1;;n++)if(!used.has(`${prefix}-${n}`))return `${prefix}-${n}`;
}
function upsert(list,item){
 const at=list.findIndex(other=>String(other.id)===String(item.id));
 if(at<0)list.push(item);else list[at]={...list[at],...item};
 return list;
}
/* The intent entry for one planned district (not a painted outline), created if missing. */
function districtSettings(intent,id){
 let entry=intent.districts.find(d=>String(d.id)===String(id)&&!Array.isArray(d.polygon));
 if(!entry){entry={id:String(id)};intent.districts.push(entry);}
 return entry;
}
const nextSeed=seed=>(Math.imul((seed>>>0)^0x5bd1e995,1103515245)+12345>>>0)%2147483648;

/* The intent a structural command leaves, and the districts it asks to fill again
   whatever their spec says. */
function editIntent(header,command){
 const intent={eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[],...clone(header.intent||{})};
 const force=new Set();
 const known=new Set(header.plan.districts.map(d=>d.id));
 const needDistrict=id=>{if(!known.has(String(id)))throw Error(uiText('There is no district {district} in this city.',{district:id}));return String(id);};
 const c=command;
 switch(c.type){
  case 'paint-district':{
   if(!Array.isArray(c.polygon))throw Error(uiText('Paint a district with an outline.'));
   const id=c.id??freshId(intent.districts,'paint');
   const entry={id,polygon:c.polygon};
   if(c.district_type)entry.type=c.district_type;
   if(c.pattern)entry.pattern=c.pattern;
   if(Number.isFinite(c.density))entry.density=c.density;
   upsert(intent.districts,entry);
   break;
  }
  case 'set-district':case 'set-pattern':{
   const entry=districtSettings(intent,needDistrict(c.district));
   for(const key of ['pattern','density','name'])if(c[key]!==undefined)entry[key]=c[key];
   if(c.district_type!==undefined)entry.type=c.district_type;
   break;
  }
  case 'lock-district':{
   const entry=districtSettings(intent,needDistrict(c.district));
   if(c.locked===false)delete entry.locked;else entry.locked=true;
   break;
  }
  case 'regenerate-district':{
   const id=needDistrict(c.district),entry=districtSettings(intent,id);
   const old=header.plan.districts.find(d=>d.id===id);
   entry.seed=Number.isInteger(c.seed)?c.seed>>>0:nextSeed(entry.seed??old.seed);
   force.add(id);
   break;
  }
  case 'regenerate-all':{
   for(const d of header.plan.districts){
    if(d.type==='network'||d.locked)continue;
    const entry=districtSettings(intent,d.id);
    entry.seed=nextSeed(entry.seed??d.seed);
    force.add(d.id);
   }
   break;
  }
  // The intent is unchanged: the people move in the plan's state (replan).
  case 'rebalance-town':break;
  case 'draw-arterial':{
   if(!Array.isArray(c.points)||c.points.length<2)throw Error(uiText('Draw an arterial with at least two points.'));
   upsert(intent.arterials,{id:c.id??freshId(intent.arterials,'road'),points:c.points,class:c.class||'avenue',locked:c.locked!==false});
   break;
  }
  case 'add-wall':{
   upsert(intent.walls,{id:c.id??freshId(intent.walls,'wall'),era:c.era??null,circuit:Array.isArray(c.circuit)?c.circuit:'auto',gates:'auto',...(c.demolished?{demolished:true}:{})});
   break;
  }
  case 'add-plaza':upsert(intent.plazas,{id:c.id??freshId(intent.plazas,'square'),point:c.point,size:c.size??60});break;
  case 'add-landmark':upsert(intent.landmarks,{id:c.id??freshId(intent.landmarks,'landmark'),point:c.point,kind:c.kind||'cathedral',...(c.size?{size:c.size}:{})});break;
  case 'set-eras':intent.eras=clone(c.eras||[]);break;
  case 'set-intent':{
   if(!c.intent||typeof c.intent!=='object'||Array.isArray(c.intent))throw Error(uiText('Set the intent with an object.'));
   const next={eras:intent.eras,arterials:[],districts:[],walls:intent.walls,plazas:[],landmarks:[],terrainEdits:[],...clone(c.intent)};
   for(const key of Object.keys(intent))intent[key]=next[key];
   for(const key of Object.keys(next))intent[key]=next[key];
   break;
  }
  case 'delete':{
   const id=String(c.id);
   let found=false;
   for(const key of ['arterials','districts','walls','plazas','landmarks','eras']){
    const before=intent[key].length;
    intent[key]=intent[key].filter(item=>String(item.id)!==id);
    found||=intent[key].length!==before;
   }
   if(!found)throw Error(uiText('Nothing called {name} was drawn in this city.',{name:id}));
   break;
  }
  default:throw Error(uiText('Unknown city command: {command}',{command:c.type}));
 }
 return {intent,force};
}

/**
 * The city input a replan of this document starts from: its recipe, its ground (and the
 * ground under its terrain edits, when it has any) and `intent` (the document's own when
 * omitted). The people per unit of ground the first plan set are kept while the recipe
 * is the one the city was planned from. A page that replans through generateCity should
 * start from this, so drawn ground is never edited twice.
 */
export function cityInput(doc,intent=doc.header.intent){
 const h=doc.header,files=doc.terrainFiles;
 const same=!h.plan.planned_from||h.plan.planned_from===recipeKey(h.recipe);
 const terrain={meta:h.terrain,height:files.height,water:files.water};
 if(files.base)terrain.base={height:files.base.height,water:files.base.water};
 const state=same?{districts:h.plan.districts.length}:{};
 if(same&&Number.isFinite(h.plan.people_scale))state.people_scale=h.plan.people_scale;
 // The people the first plan moved out of districts with no room for them stay moved.
 if(same&&h.plan.districts.some(d=>Number.isFinite(d.people_asked)))
  state.people_extra=Object.fromEntries(h.plan.districts.filter(d=>d.people_extra>0).map(d=>[d.id,d.people_extra]));
 // The same city on the same eras stands on its footprint; only the ground the changed
 // terrain edits reach (with a margin of a few footprint cells) is planned again.
 if(same&&h.plan.footprint_cells&&canonicalJSON(h.intent?.eras||[])===canonicalJSON(intent?.eras||[])){
  const margin=2*(h.plan.footprint_cells.grid?.cell_m||10);
  state.footprint_cells=h.plan.footprint_cells;
  state.reground=editedBoxes(h.intent?.terrainEdits,intent?.terrainEdits).map(b=>[b[0]-margin,b[1]-margin,b[2]+margin,b[3]+margin]);
  state.extent=h.frame.extent;
  state.people=h.plan.districts.reduce((sum,d)=>sum+(Number.isFinite(d.people_asked)?d.people_asked:0),0);
  // The wells each district drew, kept where the changed ground does not reach.
  const wells=h.plan.districts.filter(d=>Number.isInteger(d.wells));
  if(wells.length)state.wells=Object.fromEntries(wells.map(d=>[d.id,d.wells]));
  const lines=(h.plan.arterials?.edges||[]).filter(e=>['radial','bridge','stair'].includes(e.kind)||e.id?.startsWith('style-road-'));
  if(lines.length)state.roads={lines,nodes:h.plan.arterials.nodes||[]};
 }
 return {version:1,recipe:h.recipe,id:h.id,name:h.name,site:h.frame.site??null,terrain,intent,style:h.style||{palette:'plan'},
  ...(h.author?{author:h.author}:{}),...(Object.keys(state).length?{state}:{})};
}
const inputOf=cityInput;

/* The frame boxes the terrain edits that differ between two intents can reach. */
function editedBoxes(before=[],after=[]){
 const key=edit=>canonicalJSON(edit),count=new Map();
 for(const e of before)count.set(key(e),(count.get(key(e))||0)+1);
 const changed=[];
 for(const e of after){const k=key(e);if(count.get(k))count.set(k,count.get(k)-1);else changed.push(e);}
 for(const e of before){const k=key(e);if(count.get(k)){count.set(k,count.get(k)-1);changed.push(e);}}
 return changed.map(e=>editBounds(cleanTerrainEdit(e)));
}
const meets=(a,b)=>a[0]<=b[2]&&a[2]>=b[0]&&a[1]<=b[3]&&a[3]>=b[1];

/* Stats, population, tile index after district entries changed in place. */
function refreshTotals(header){
 const counts={};
 let people=0;
 for(const d of header.plan.districts){for(const [k,v] of Object.entries(d.counts))counts[k]=(counts[k]||0)+v;people+=d.people||0;}
 if(header.plan.districts.some(d=>Number.isFinite(d.people))){
  header.population.placed=Math.min(header.population.target,people);
  header.stats={...header.stats,...counts,people:header.population.placed};
 }else header.stats={...header.stats,...counts};
 header.index=tileIndex(header.plan.districts);
 return validateHeader(header);
}

/**
 * The features of one district the author locked (`header.author.locks`), read from the
 * chunk a replan is about to replace, in the shape the fill puts back
 * (cartovox-city-fill.js keepLocked): {streets, buildings} in frame metres with their
 * serials, or null when the district has none.
 */
export function lockedFeatures(doc,district){
 const pinned=new Set([...(doc.header.author?.locks||[]),...Object.values(doc.header.plan.placements||{}).flatMap(placedIds)]);
 const locks=[...pinned].map(parseFeatureId).filter(ref=>ref&&ref.district===district&&(ref.cls==='streets'||ref.cls==='buildings'));
 const bytes=doc.chunks.get(district);
 if(!locks.length||!bytes)return null;
 const chunk=decodeChunk(bytes),[ox,oy]=chunk.origin,out={streets:[],buildings:[]};
 const ring=(t,k)=>{const pts=[];for(let v=t.offsets[k];v<t.offsets[k+1];v++)pts.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);return pts;};
 for(const {cls,serial} of locks){
  const t=chunk[cls],k=t.serial.indexOf(serial);
  if(k<0)continue;
  if(cls==='streets')out.streets.push({serial,points:ring(t,k),cls:chunk.enums['streets.class'][t.class[k]],role:chunk.enums['streets.role'][t.role[k]],width:t.width[k],flags:t.flags[k]});
  else{
   const ranges=[];
   for(let r=t.range_offsets[k];r<t.range_offsets[k+1];r++)ranges.push({cx:t.ranges[4*r]+ox,cy:t.ranges[4*r+1]+oy,w:t.ranges[4*r+2],d:t.ranges[4*r+3]});
   const extra=chunk.extra.filter(([key,,a])=>key.startsWith('buildings.')&&!key.startsWith('buildings.hole_')&&a.length===t.count)
    .map(([key,type,a])=>[key,type,a.slice(k,k+1),chunk.enums[key]]);
   out.buildings.push({serial,ring:ring(t,k),ranges,extra,kind:chunk.enums['buildings.kind'][t.kind[k]],storeys:t.storeys[k],roof:chunk.enums['buildings.roof'][t.roof[k]],
    material:chunk.enums['buildings.material'][t.material[k]],angle:t.angle[k]});
  }
 }
 out.streets.sort((a,b)=>a.serial-b.serial);out.buildings.sort((a,b)=>a.serial-b.serial);
 return out.streets.length||out.buildings.length?out:null;
}

/* Fill a district again, putting back what the author locked in it (`locked`, else the
   features locked in the chunk it replaces). The district's input_hash stays the plan's
   own, so a lock alone never makes a district stale. */
async function refill(runner,spec,doc,locked=lockedFeatures(doc,spec.district)){
 const fill=await runner.fill(locked?{...spec,locked}:spec);
 if(locked)fill.input_hash=await specHash(spec);
 if(locked?.buildings.some(b=>b.extra?.length)){
  const c=decodeChunk(fill.bytes),t=c.buildings;
  for(const b of locked.buildings){
   const i=t.serial.indexOf(b.serial);
   if(i<0)continue;
   for(const [key,type,a,labels] of b.extra||[]){
    let row=c.extra.find(([name])=>name===key);
    if(!row){row=[key,type,new a.constructor(t.count)];c.extra.push(row);}
    let value=a[0];
    if(labels){
     const dest=c.enums[key]??=labels.slice(),name=labels[value];
     value=dest.includes(name)?dest.indexOf(name):dest.push(name)-1;
    }
    row[2][i]=value;
   }
  }
  fill.bytes=encodeChunk(c);
  fill.sha256=await sha256Hex(fill.bytes);
 }
 return fill;
}

function insideRing(x,y,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

/**
 * Where the author's locked features go when a replan redraws the districts (a new
 * population, wider ground): a feature stays in its district while the new plan has
 * it, and one whose district is gone moves, in place, into the new district that
 * stands over it, keeping its serial. Districts
 * kept byte for byte keep theirs. `refilled(id)` says whether a district of the new
 * plan is filled again; `fixed(id)` a district the author locked, which takes in none.
 * Returns {byDistrict: Map(id → {streets, buildings}), locks
 * (the header's new lock ids), receive (kept districts that must be filled again to
 * take a feature)}.
 */
function relocateLocks(doc,specs,refilled,fixed=()=>false){
 const explicit=new Set(doc.header.author?.locks||[]);
 const sites=Object.entries(doc.header.plan.placements||{}),placements={};
 const locks=new Set([...explicit,...sites.flatMap(([,feature])=>placedIds(feature))]),out=new Map(),ids=[],receive=new Set();
 const bind=(from,to)=>{
  if(explicit.has(from))ids.push(to);
  for(const [site,id] of sites){
   if(!placedIds(id).includes(from))continue;
   // A compound keeps its list: each of its buildings follows to its new id.
   if(Array.isArray(id))placements[site]=(placements[site]||id).map(x=>x===from?to:x);
   else placements[site]=to;
  }
 };
 // A district the author locked is kept as it is: it takes in no features.
 const bounded=specs.filter(s=>Array.isArray(s.boundary)&&s.boundary.length>=3&&!fixed(s.district));
 const whole=specs.length===1&&!specs[0].boundary?specs[0].district:null;
 const has=new Set(specs.map(s=>s.district));
 const home=(point,own)=>{
  if(whole)return whole;
  // A district the new plan still has keeps its features, wherever its outline went.
  if(has.has(own)&&!fixed(own))return own;
  return bounded.find(s=>insideRing(point[0],point[1],s.boundary))?.district||null;
 };
 const byOld=new Map();
 for(const lock of locks){
  const ref=parseFeatureId(lock);
  if(!ref||(ref.cls!=='streets'&&ref.cls!=='buildings')){ids.push(lock);continue;}
  // A district kept as it is keeps its features.
  if(has.has(ref.district)&&!refilled(ref.district)){bind(lock,lock);continue;}
  byOld.set(ref.district,true);
 }
 for(const old of byOld.keys()){
  const found=lockedFeatures(doc,old);
  if(!found)continue;
  for(const [cls,word,list] of [['streets','street',found.streets],['buildings','building',found.buildings]])for(const f of list){
   const pts=f.points||f.ring,mid=pts.reduce((m,p)=>[m[0]+p[0]/pts.length,m[1]+p[1]/pts.length],[0,0]);
   const to=home(mid,old);
   if(!to)continue;
   const into=out.get(to)||out.set(to,{streets:[],buildings:[]}).get(to);
   const from=featureId(old,cls,f.serial);
   // Wards have independent serials. Keep both locks when two wards merge.
   while(into[cls].some(other=>other.serial===f.serial))f.serial++;
   into[cls].push(f);
   bind(from,`${to}:${word}:${f.serial}`);
   if(!refilled(to))receive.add(to);
  }
 }
 for(const v of out.values()){v.streets.sort((a,b)=>a.serial-b.serial);v.buildings.sort((a,b)=>a.serial-b.serial);}
 return {byDistrict:out,placements,locks:[...new Set(ids)].sort(),receive};
}
const authorWith=(author,locks)=>{
 if(!author&&!locks.length)return null;
 const next={...(author||{})};
 if(locks.length)next.locks=locks;else delete next.locks;
 return Object.keys(next).length?next:null;
};

/* The fewest people short (and that many per cent of a town) worth offering to move. */
const SHORT_MIN=10;

/**
 * The people a city of districts is short (its target less those it houses) where a
 * district houses fewer than it asks for (a district regenerated by hand with a new seed
 * can lose hundreds: one canyon district dropped 786), and where they could go: the
 * nearest districts with room to spare (each entry's people_room), as the first plan
 * moves them (cartovox-city.js moveShortfall). Nothing moves until the author asks
 * (rebalance-town). {short, districts (the short ones' ids), moves: {id: people}, moved}.
 */
export function townShortfall(header){
 const list=header.plan.districts.filter(d=>Array.isArray(d.boundary)&&Number.isFinite(d.people_asked)&&!d.place);
 const owed=new Map(list.filter(d=>d.people_asked-(d.people||0)>=1).map(d=>[d.id,d.people_asked-(d.people||0)]));
 let short=Math.min([...owed.values()].reduce((a,b)=>a+b,0),header.population.target-header.population.placed);
 const out={short:Math.max(0,short),districts:[...owed.keys()],moves:{},moved:0};
 if(short<SHORT_MIN)return out;
 const centre=d=>Array.isArray(d.bbox)?[(d.bbox[0]+d.bbox[2])/2,(d.bbox[1]+d.bbox[3])/2]:[0,0];
 const room=new Map(list.filter(d=>!owed.has(d.id)&&!d.locked&&(d.people||0)>0&&d.people_room>=1).map(d=>[d.id,d.people_room]));
 const byId=new Map(list.map(d=>[d.id,d]));
 // The largest shortfall moves first, each to the districts nearest it.
 for(const [id,owe] of [...owed].sort((p,q)=>q[1]-p[1]||(p[0]<q[0]?-1:1))){
  let left=Math.min(owe,short);
  const [cx,cy]=centre(byId.get(id));
  const far=j=>{const [x,y]=centre(byId.get(j));return (x-cx)**2+(y-cy)**2;};
  for(const j of [...room.keys()].sort((p,q)=>far(p)-far(q)||(p<q?-1:1))){
   if(left<1)break;
   const give=Math.min(left,room.get(j));
   room.set(j,room.get(j)-give);
   out.moves[j]=(out.moves[j]||0)+give;
   left-=give;short-=give;out.moved+=give;
  }
 }
 return out;
}

/* Replan the city on a new intent; fill only what changed. */
// Compare intent, not the UI command: a drag and undo reach both the old
// and new sites. The page sends the complete intent in one message.
function changes(before,after){
 const changed={};
 for(const key of ['landmarks','plazas','districts','arterials','walls','eras']){
  const left=new Map((before[key]||[]).map(row=>[row.id,row]));
  const right=new Map((after[key]||[]).map(row=>[row.id,row]));
  changed[key]=[];
  for(const id of new Set([...left.keys(),...right.keys()])){
   const old=left.get(id),now=right.get(id);
   if(canonicalJSON(old)!==canonicalJSON(now))changed[key].push({id,old,now});
  }
 }
 changed.ground=editedBoxes(before.terrainEdits,after.terrainEdits);
 return changed;
}

/* The buildings a placed landmark stands as: its one footprint, or the parts of the
   layout the author chose for a great house or a temple (cartovox-city-compounds.js). */
function markShape(mark,streets=[]){
 const size=mark.size||({mansion:36,barracks:44}[mark.kind]||24);
 // Fitted to the streets round it: no part of a great house or a temple stands on one.
 const reach=size*1.6+20,box=[mark.point[0]-reach,mark.point[1]-reach,mark.point[0]+reach,mark.point[1]+reach];
 const round=streets.filter(s=>meets(s.box,box));
 if(!round.length){const parts=compoundParts(mark,size);return {parts,rings:parts.map(p=>p.ring)};}
 let near=null,best=Infinity;
 for(const s of round)for(let k=1;k<s.points.length;k++){
  const a=s.points[k-1],b=s.points[k],d=distToSegment(mark.point,a,b);
  if(d<best){
   best=d;
   const dx=b[0]-a[0],dy=b[1]-a[1],l=Det.hypot(dx,dy)||1,t=Math.max(0,Math.min(1,((mark.point[0]-a[0])*dx+(mark.point[1]-a[1])*dy)/(l*l)));
   const q=[a[0]+dx*t,a[1]+dy*t],ax=mark.point[0]-q[0],ay=mark.point[1]-q[1],al=Det.hypot(ax,ay);
   near={angle:Det.atan2(dy,dx),away:al>1e-6?[ax/al,ay/al]:[-dy/l,dx/l]};
  }
 }
 const clear=ring=>{
  const {x0,y0,x1,y1}=bbox(ring);
  return round.every(s=>!meets(s.box,[x0-s.width,y0-s.width,x1+s.width,y1+s.width])||streetClearance(ring,{properties:{width:s.width},geometry:{coordinates:s.points}})>=.5);
 };
 const {parts}=fitCompound(mark,size,clear,near);
 return {parts,rings:parts.map(p=>p.ring)};
}
/* Every street of a city's chunks within `box` (frame metres): {points, width, box}. */
function streetsIn(plan,chunks,box){
 const out=[];
 for(const d of plan.districts){
  if(!meets(d.bbox,box)||!chunks.get(d.id))continue;
  const c=decodeChunk(chunks.get(d.id));
  for(let i=0;i<c.streets.count;i++){
   const points=ringOf(c,'streets',i),{x0,y0,x1,y1}=bbox(points),width=c.streets.width[i]||5;
   if(meets([x0-width,y0-width,x1+width,y1+width],box))out.push({points,width,box:[x0-width,y0-width,x1+width,y1+width]});
  }
 }
 return out;
}
/* The water a district is filled round: standing water as drawn, and a river or canal
   drawn as a line as the strip of its own width, so a district planned again keeps its
   blocks and squares off it. */
export function waterRings(water){
 const out=[];
 for(const b of water||[]){
  if(b.polygon){out.push(b.polygon);continue;}
  const line=b.centreline;
  if(!Array.isArray(line)||line.length<2||!(b.width_m>0))continue;
  const half=b.width_m/2,left=[],right=[];
  for(let i=0;i<line.length;i++){
   const a=line[Math.max(0,i-1)],c=line[Math.min(line.length-1,i+1)],dx=c[0]-a[0],dy=c[1]-a[1],l=Det.hypot(dx,dy)||1;
   left.push([line[i][0]-dy/l*half,line[i][1]+dx/l*half]);
   right.push([line[i][0]+dy/l*half,line[i][1]-dx/l*half]);
  }
  out.push([...left,...right.reverse()]);
 }
 return out;
}
/* A site's placed buildings: one feature id, or a compound's list of them. */
const placedIds=value=>Array.isArray(value)?value:value?[value]:[];
function touches(box,ring,pad=0){
 const {x0,y0,x1,y1}=bbox(ring);
 return meets(box,[x0-pad,y0-pad,x1+pad,y1+pad]);
}

function heldPlan(doc,entry,chunk,features=lockedFeatures(doc,entry.id)){
 const keep=features||{streets:[],buildings:[]};
 const t=chunk.streets,seam=chunk.extra.find(([key])=>key==='streets.locked_id')?.[2];
 const used=new Set(keep.streets.map(s=>s.serial));
 for(let i=0;i<t.count;i++){
  const cls=chunk.enums['streets.class'][t.class[i]],serial=t.serial[i];
  if(used.has(serial)||(!seam?.[i]&&cls!=='main'&&cls!=='royal'))continue;
  keep.streets.push({serial,points:ringOf(chunk,'streets',i),cls,role:chunk.enums['streets.role'][t.role[i]],
   width:t.width[i],flags:t.flags[i],locked_id:seam?.[i]||0});
 }
 const anchorSerials=new Map();
 for(let i=0;i<chunk.buildings.count;i++){
  const {anchor,at}=buildingPlace(chunk,i);
  if(!anchorSerials.has(anchor))anchorSerials.set(anchor,[]);
  anchorSerials.get(anchor).push({at,serial:chunk.buildings.serial[i]});
 }
 return {...keep,skeleton:keep.streets,registration:{first:chunk.next_serial.buildings,anchorSerials}};
}

// A pattern, density or seed change replaces the fabric of a ward. The
// planner has a fixed outline and old primary streets, even at a ward seam.
async function fillWard(doc,d,chunk,settings,runner){
 const boundary=d.boundary;
 const spec={district:d.id,boundary,seed:settings.seed??d.seed,recipe:doc.header.recipe,
  edges:boundary.map(()=>1),ports:[],centre:centroid(boundary),density:settings.density??d.density??1,
  type:settings.type||d.type,pattern:settings.pattern||d.pattern,people:d.people_asked??d.people,
  water:waterRings(doc.terrain.water),plazas:doc.header.intent.plazas.filter(p=>pointInRing(p.point,boundary)),
  landmarks:doc.header.intent.landmarks.filter(m=>!isObjectMark(m)&&pointInRing(m.point,boundary))};
 const held=heldPlan(doc,d,chunk);
 const fill=await refill(runner,spec,doc,held);
 Object.assign(d,{seed:spec.seed,type:spec.type,density:spec.density,pattern:spec.pattern,input_hash:fill.input_hash,
  people:fill.people,people_room:fill.report.people_room});
 const next=decodeChunk(fill.bytes);
 const seam=new Map(held.streets.map(s=>[s.serial,s.locked_id]));
 next.extra.push(['streets.locked_id','u32',Uint32Array.from(next.streets.serial,s=>seam.get(s)||0)]);
 return next;
}

function intersected(a,b){
 return pointInRing(centroid(a),b)||pointInRing(centroid(b),a)||ringsOverlap(a,b);
}

// A plot-sized edit leaves the graph and the lot references on either side
// intact. Only remove rows whose actual footprint meets the new work.
function clearSite(c,locks,people,remove){
 const rows=Object.fromEntries(CLASS_ORDER.map(cls=>[cls,Array.from({length:c[cls].count},(_,i)=>i)]));
 rows.buildings=rows.buildings.filter(i=>!remove(i,ringOf(c,'buildings',i))||
  locks.has(featureId(c.district,'buildings',c.buildings.serial[i])));
 if(rows.buildings.length===c.buildings.count)return c;
 ensurePeople(c,people);
 return selectChunk(c,c.district,rows);
}

// A town already has its streets and a built outline. Use those same
// coordinates for a requested enclosure and its gates, without growing
// a fresh street network merely to obtain the wall.
function townCircuit(plan,chunks,wall){
 const ring=Array.isArray(wall.circuit)?wall.circuit:convexHull(plan.footprint.flat());
 const gates=Array.isArray(wall.gates)?wall.gates.map(point=>({point})):[];
 let length=0;
 const edges=ring.map((p,i)=>{
  const q=ring[(i+1)%ring.length];
  length+=dist(p,q);
  return [p,q];
 });
 if(!Array.isArray(wall.gates))for(const [id,bytes] of chunks){
  const c=decodeChunk(bytes);
  for(let i=0;i<c.streets.count;i++){
   const line=ringOf(c,'streets',i);
   for(let j=1;j<line.length;j++)for(const [a,b] of edges){
    const hit=segmentIntersect(a,b,line[j-1],line[j]);
    if(hit.kind==='point'&&!gates.some(g=>dist(g.point,hit.point)<30))
     gates.push({point:hit.point,arterial:featureId(id,'streets',c.streets.serial[i])});
   }
  }
 }
 return {id:wall.id,era:wall.era,ring,gates,length_m:Math.round(length),demolished:!!wall.demolished};
}

// A wall with gates of its own finding opens one where the author's road now crosses it,
// and closes the one a road was taken away from. Gates placed by hand stay as they are.
function roadGates(plan,intent,roads){
 for(const wall of plan.walls){
  if(wall.citadel||wall.demolished||Array.isArray(intent.walls.find(w=>w.id===wall.id||w.source===wall.id)?.gates))continue;
  const gates=(wall.gates||[]).filter(g=>!roads.some(r=>r.id===g.arterial));
  for(const {id,now} of roads)for(let j=1;j<(now?.points.length||0);j++)for(const [i,a] of wall.ring.entries()){
   const hit=segmentIntersect(a,wall.ring[(i+1)%wall.ring.length],now.points[j-1],now.points[j]);
   if(hit.kind==='point'&&!gates.some(g=>dist(g.point,hit.point)<30))
    gates.push({point:hit.point.map(v=>Math.round(v*100)/100),arterial:id});
  }
  wall.gates=gates;
 }
}

async function localPlan(doc,intent,delta,force,runner,onProgress){
 const {validateIntent,cityGround}=await import('./cartovox-city-plan.js');
 validateIntent(intent);
 const header=clone(doc.header),{plan}=header,chunks=new Map(doc.chunks);
 // A city opened from its file has its ground as files until something is planned on it.
 const files=doc.terrainFiles;
 const next={...doc,header,chunks,terrain:doc.terrain||fieldFromDocument(header.terrain,files.height,files.water)};
 header.intent=intent;
 if(delta.eras.length)plan.eras=clone(intent.eras);
 for(const {old,now,id} of delta.walls){
  plan.walls=plan.walls.filter(w=>w.id!==id&&w.id!==old?.source);
  if(now)plan.walls.push(townCircuit(plan,chunks,now));
 }
 if(delta.ground.length){
  const {field,base}=cityGround(cityInput(doc,intent),intent.terrainEdits);
  const files=fieldToDocument(field);
  next.terrain=field;header.terrain=files.meta;
  next.terrainFiles={height:files.height,water:files.water};
  if(base){
   files.meta.base='terrain/base.i16.gz';
   const original=fieldToDocument(base);
   next.terrainFiles.base={height:original.height,water:original.water};
  }
 }
 // A painted outline is its own bounded fill. Extending its zoning to
 // every ward it touches would empty entire streets for a pocket park.
 const plots=delta.districts.filter(({old,now})=>(old?.polygon||now?.polygon)&&
  ['polygon','type','pattern','density','seed'].some(k=>canonicalJSON(old?.[k])!==canonicalJSON(now?.[k])));
 for(const {id,old} of plots)if(old?.polygon){
  plan.districts=plan.districts.filter(d=>d.id!==id);
  chunks.delete(id);
 }
 const wards=plan.districts.filter(d=>d.type!=='network');
 const locks=new Set(header.author?.locks||[]);
 const owner=point=>wards.find(d=>d.boundary&&pointInRing(point,d.boundary))||
  wards.reduce((a,b)=>dist(point,centroid(a.boundary))<=dist(point,centroid(b.boundary))?a:b);
 const placements=plan.placements||{};
 const sites=delta.landmarks.map(({id,now})=>{
  const gone=placedIds(placements[id]).map(parseFeatureId).filter(Boolean);
  delete placements[id];
  const streets=now&&!isObjectMark(now)?streetsIn(plan,chunks,[now.point[0]-200,now.point[1]-200,now.point[0]+200,now.point[1]+200]):[];
  return {id,gone,...(now&&!isObjectMark(now)?{...markShape(now,streets),owner:owner(now.point).id}:{rings:[]})};
 });
 for(const id of Object.values(placements).flatMap(placedIds))locks.add(id);
 const squares=intent.plazas.map(p=>({...p,ring:intentSquareRing(p)}));
 if(delta.plazas.length||squares.length&&sites.length)plan.squares=squares.map(p=>({...p,
  furniture:squareFurniture(p,{landmarks:intent.landmarks,population:header.population.target})}));
 const patches=plots.map(p=>p.now).filter(p=>p?.polygon);
 const changedSquares=squares.filter(s=>delta.plazas.some(p=>p.id===s.id));
 const streets=delta.arterials.flatMap(({now})=>now?[now]:[]);
 if(delta.arterials.length||delta.plazas.length)await townRoads(next,runner);
 if(delta.arterials.length)roadGates(plan,intent,delta.arterials);
 const changed=wards.filter(d=>force.has(d.id)||delta.districts.some(q=>q.id===d.id)||
  delta.ground.some(box=>meets(box,d.bbox))||patches.some(p=>touches(d.bbox,p.polygon))||
  sites.some(m=>m.owner===d.id||m.gone.some(g=>g.district===d.id)||m.rings.some(ring=>touches(d.bbox,ring)))||
  changedSquares.some(s=>touches(d.bbox,s.ring))||
  streets.some(r=>touches(d.bbox,r.points,8)));
 // A drawn river's grid cells are coarser than its banks: a building is measured
 // against its line, so none keeps a corner in the water.
 const drawnRivers=next.terrain.water.filter(w=>w.source==='authored'&&w.centreline?.length>=2&&w.width_m>0);
 const inDrawnRiver=p=>drawnRivers.some(w=>{for(let k=1;k<w.centreline.length;k++)if(distToSegment(p,w.centreline[k-1],w.centreline[k])<w.width_m/2)return true;return false;});
 // The districts planned afresh here are planned round the drawn water; the rest keep
 // what stood there before it was drawn (shoreWorks).
 const fresh=new Set(patches.map(p=>p.id));
 if(delta.arterials.length||delta.plazas.length)fresh.add('arterials');
 let done=0;
 for(const d of changed){
  const settings=intent.districts.find(x=>x.id===d.id)||{};
  if(settings.locked){d.locked=true;continue;}
  delete d.locked;
  const b=chunks.get(d.id);
  let c=decodeChunk(b);
  if(delta.moves?.[d.id]){
   d.people_extra=(d.people_extra||0)+delta.moves[d.id];
   d.people_asked+=delta.moves[d.id];
  }
  const redraw=force.has(d.id)||delta.districts.some(q=>q.id===d.id&&
    ['type','pattern','density','seed'].some(k=>q.now?.[k]!==q.old?.[k]));
  if(redraw){
   c=await fillWard(next,d,c,settings,runner);
   fresh.add(d.id);
  }
  // When a whole ward changes, keep all prior rights of way and
  // painted sites open. A small edit need only clear its own site.
  const roads=redraw?intent.arterials:streets;
  const outlines=redraw?intent.districts.filter(p=>p.polygon&&p.id!==d.id):patches;
  c=clearSite(c,locks,d.people,(i,ring)=>sites.some(m=>m.gone.some(g=>g.district===d.id&&g.serial===c.buildings.serial[i])||
    m.rings.some(r=>intersected(ring,r)))||(redraw?squares:changedSquares).some(s=>intersected(ring,s.ring))||
   outlines.some(p=>intersected(ring,p.polygon))||
   roads.some(r=>streetClearance(ring,{properties:{width:r.width||12},geometry:{coordinates:r.points}})<0)||
   delta.ground.length&&(next.terrain.isWet(centroid(ring))||ring.some(inDrawnRiver)));
  for(const m of sites)if(m.owner===d.id){
   ensurePeople(c,d.people);
   const ids=[];
   for(const part of m.parts)ids.push(...editPlot(c,{type:'stamp-building',...part},{locks}).created);
   placements[m.id]=ids.length===1?ids[0]:ids;
  }
  const bytes=encodeChunk(c);
  if(!sameBytes(b,bytes)){
   const {x0,y0,x1,y1}=bbox(d.boundary);
   const box=[x0,y0,x1,y1];
   for(const cls of CLASS_ORDER){
    const a=c[cls].coords;
    for(let k=0;k<a.length;k+=2){
     const x=a[k]+c.origin[0],y=a[k+1]+c.origin[1];
     box[0]=Math.min(box[0],x);box[1]=Math.min(box[1],y);box[2]=Math.max(box[2],x);box[3]=Math.max(box[3],y);
    }
   }
   Object.assign(d,{counts:chunkCounts(c),bbox:box,sha256:await sha256Hex(bytes),bytes:bytes.length,
    revision:d.revision+1,people:chunkPeople(c)??d.people});
   chunks.set(d.id,bytes);
  }
  onProgress?.({stage:'fill',done:++done,total:changed.length});
 }
 for(const p of patches){
  const boundary=p.polygon,centre=centroid(boundary);
  const spec={district:p.id,boundary,centre,edges:boundary.map(()=>1),ports:[],
   seed:p.seed??header.seed,recipe:header.recipe,type:p.type||'residential',density:p.density??1,
   pattern:p.pattern||'grid',people:Math.round(area(boundary)*header.population.target/
    Math.max(1,wards.reduce((n,d)=>n+area(d.boundary),0))),
   water:waterRings(next.terrain.water)};
  const fill=await runner.fill(spec);
  const prior=doc.header.plan.districts.find(d=>d.id===p.id);
  plan.districts.push(districtEntry(spec,fill,{revision:(prior?.revision??-1)+1}));
  chunks.set(p.id,fill.bytes);
 }
 if(sites.length)plan.placements=placements;
 if(plan.growth){
  const {growthEntries}=await import('./cartovox-city-growth-view.js');
  plan.growth.entries=growthEntries(next);
 }
 header.stats.districts=plan.districts.length;
 refreshTotals(header);
 return shoreWorks(doc,next,{route:true,fresh});
}

async function townRoads(doc,runner){
 const {authorRoad}=await import('./cartovox-city-arterials.js');
 const {header:{plan,intent},chunks}=doc;
 const {clipPolylineOutside}=await import('./cartovox-city-plan.js');
 const squares=(plan.squares||[]).map(s=>s.ring);
 const spans=(plan.bridges||[]).filter(b=>!b.id?.startsWith('span:'));
 const lines=intent.arterials.flatMap(r=>clipPolylineOutside(r.points,squares).map((points,i)=>
  authorRoad({...r,id:i?r.id+'-'+i:r.id,points},spans)));
 if(spans.length||plan.bridges)plan.bridges=spans;
 for(const p of plan.squares||[])lines.push({id:'square-'+p.id,points:[...p.ring,p.ring[0]],class:'town',width:5,kind:'outline'});
 // A city an earlier version planned keeps the main roads, rings and bridges of its own
 // plan; a town divided by this one has none here but the author's.
 if(!plan.town_wards)lines.unshift(...(plan.arterials.edges||[]).filter(e=>
  e.kind!=='author'&&!(e.kind==='outline'&&String(e.id).startsWith('square-'))));
 const prior=plan.districts.find(d=>d.id==='arterials');
 plan.districts=plan.districts.filter(d=>d.id!=='arterials');
 plan.arterials.edges=lines;
 if(!lines.length){chunks.delete('arterials');return;}
 const spec={district:'arterials',network:lines,type:'network',seed:doc.header.seed};
 const fill=await runner.fill(spec);
 plan.districts.push(districtEntry(spec,fill,{revision:(prior?.revision??-1)+1}));
 chunks.set(spec.district,fill.bytes);
}

/* Whether this version would lay the city out in other districts with nothing changed at
   all, as it does many an earlier version planned. Asked only when an edit keeps less
   than half of the city, as it costs a plan of its own. */
async function plannedOtherwise(doc,runner){
 const plan=await runner.plan(inputOf(doc));
 if(!plan.layout)return true;
 const old=new Map(doc.header.plan.districts.map(d=>[d.id,d]));
 for(const spec of plan.districts)if(old.get(spec.district)?.input_hash!==await specHash(spec))return true;
 return false;
}

async function replan(doc,command,{runner,onProgress}){
 const {intent,force}=editIntent(doc.header,command);
 const h=doc.header,same=!h.plan.planned_from||h.plan.planned_from===recipeKey(h.recipe);
 if(same&&h.plan.districts.length&&command.type!=='rebalance-town'){
  const delta=changes(h.intent,intent);
  const markOnly=delta.landmarks.length&&Object.entries(delta).every(([k,v])=>k==='landmarks'||!v.length);
  if(h.plan.town_wards||markOnly&&h.plan.districts.every(d=>d.type==='network'||d.boundary))
   return localPlan(doc,intent,delta,force,runner,onProgress);
 }
 const input=inputOf(doc,intent);
 if(command.type==='rebalance-town'){
  // The districts with room take the people the short ones lost: each one's extra grows,
  // so it alone is filled again; the short districts keep their chunks.
  const {moves}=townShortfall(doc.header);
  if(!Object.keys(moves).length)throw Error(uiText('No district has room for the people this town is short.'));
  if(h.plan.town_wards){
   const delta=changes(h.intent,intent);
   delta.moves=moves;
   return localPlan(doc,intent,delta,new Set(Object.keys(moves)),runner,onProgress);
  }
  const extra={...(input.state?.people_extra||{})};
  for(const [id,n] of Object.entries(moves))extra[id]=(extra[id]||0)+n;
  input.state={...(input.state||{}),people_extra:extra};
 }
 const plan=await runner.plan(input);
 // One road drawn on a city of an earlier version laid the whole of it out anew: its
 // walls, its castle and its quarters were other ones. Such a city is edited where the
 // author worked, as a divided town is. Regenerating it is still a new city.
 const own=h.plan.districts.filter(d=>d.type!=='network');
 const local=same&&own.length>1&&own.every(d=>d.boundary)&&!['regenerate-all','rebalance-town'].includes(command.type);
 const keepOld=()=>localPlan(doc,intent,changes(h.intent,intent),force,runner,onProgress);
 if(local&&!plan.layout)return keepOld();
 const terrain=fieldFromDocument(plan.terrain?.meta??doc.header.terrain,plan.terrain?.height??doc.terrainFiles.height,plan.terrain?.water??doc.terrainFiles.water);
 const terrainFiles=plan.terrain?{height:plan.terrain.height,water:plan.terrain.water,...(plan.terrainBase?{base:plan.terrainBase}:{})}:doc.terrainFiles;
 if(plan.terrain&&plan.terrainBase)plan.terrain.meta.base='terrain/base.i16.gz';
 const old=new Map(doc.header.plan.districts.map(d=>[d.id,d]));
 // A district a changed terrain edit reaches is filled again whatever its spec says.
 for(const box of editedBoxes(doc.header.intent?.terrainEdits,intent.terrainEdits))
  for(const spec of plan.districts)if(spec.boundary&&old.has(spec.district)&&meets(old.get(spec.district).bbox,box))force.add(spec.district);
 if(!plan.layout){
  // A changed recipe (including shrinking a metropolis) starts a new
  // settlement. Edits to an existing town use its saved boundaries above.
  const spec=plan.districts[0],moved=relocateLocks(doc,plan.districts,()=>true);
  const fill=await refill(runner,spec,doc,moved.byDistrict.get(spec.district)||null);
  const built=assembleCity(plan,[fill]);
  built.header.revision=doc.header.revision;
  const author=authorWith(doc.header.author,moved.locks);
  if(author)built.header.author=author;
  built.names=doc.names;
  return shoreWorks(doc,await divideTown(built));
 }
 const locked=id=>!!(plan.layout.districts?.[id]?.locked);
 const jobs=[],entries=new Array(plan.districts.length),fills=new Array(plan.districts.length),chunks=new Map();
 let done=0;
 const kept=new Map();
 for(const spec of plan.districts){
  const before=old.get(spec.district);
  kept.set(spec.district,!!before&&!force.has(spec.district)&&(locked(spec.district)||before.input_hash===await specHash(spec)));
 }
 if(local&&[...kept.values()].filter(Boolean).length*2<kept.size&&await plannedOtherwise(doc,runner))return keepOld();
 // The author's locked features follow the ground they stand on into the new districts.
 const moved=relocateLocks(doc,plan.districts,id=>!kept.get(id),locked);
 for(const id of moved.receive)kept.set(id,false);
 for(const [i,spec] of plan.districts.entries()){
  const before=old.get(spec.district);
  if(kept.get(spec.district)){
   // Kept byte for byte; only the lock it carries may change.
   entries[i]={...before};
   if(locked(spec.district))entries[i].locked=true;else delete entries[i].locked;
   chunks.set(spec.district,doc.chunks.get(spec.district));
   continue;
  }
  let pins=moved.byDistrict.get(spec.district)||null;
  // A larger city already had bounded districts. A direct change to
  // one of them gets the same through streets and serial registration.
  if(same&&spec.boundary&&before&&intent.districts.some(d=>
    d.id===spec.district&&!d.polygon&&canonicalJSON(d)!==canonicalJSON(h.intent.districts.find(old=>old.id===d.id)))
   &&canonicalJSON(spec.boundary)===canonicalJSON(before.boundary))
   pins=heldPlan(doc,before,decodeChunk(doc.chunks.get(spec.district)),pins);
  jobs.push(refill(runner,spec,doc,pins).then(fill=>{
   fills[i]=fill;
   onProgress?.({stage:'fill',done:++done,total:jobs.length});
  }));
 }
 await Promise.all(jobs);
 // A plan that kept none of the city's moves (a new recipe) moves its own, among the
 // districts it filled again.
 if(!plan.input.state?.people_extra)await moveShortfall(plan.districts,fills,{fill:spec=>refill(runner,spec,doc,moved.byDistrict.get(spec.district)||null)},i=>!!fills[i]);
 fills.forEach((fill,i)=>{
  if(!fill)return;
  const spec=plan.districts[i],before=old.get(spec.district);
  entries[i]=districtEntry(spec,fill,{revision:before?before.revision+1:0,layout:plan.layout});
  chunks.set(spec.district,fill.bytes instanceof Uint8Array?fill.bytes:new Uint8Array(fill.bytes));
 });
 const people=entries.reduce((sum,d)=>sum+(d.people||0),0);
 const built=finishHeader({input:{...plan.input,id:doc.header.id},intent,layout:plan.layout,districts:entries,people,
  population:plan.input.recipe.settlement.population,terrainMeta:plan.terrain?.meta??doc.header.terrain,chunks,terrain,terrainFiles,
  report:{districts:[]},names:doc.names,revision:doc.header.revision,author:authorWith(doc.header.author,moved.locks)});
 if(Object.keys(moved.placements).length)built.header.plan.placements=moved.placements;
 built.header.plan.planned_from=recipeKey(plan.input.recipe);
 return shoreWorks(doc,built);
}

/**
 * What the water the author drew does to the town already there (cartovox-city-shore.js).
 * With `route` (a local replan, which keeps what stood where the water now is): the
 * streets and country roads of the districts not planned afresh (`fresh`) kept off drawn
 * lakes and painted seas (bridged, led round or stopped at the shore), and the houses in
 * the water taken down; a district planned afresh was planned round it already. After any
 * replan: a docks quarter laid where a lake with docks allowed, or a painted coast, meets
 * the town. Only the chunks the new ground or the replan reached are read, and a docks
 * quarter is laid again only when its water changed or its quay is gone, so an edit
 * elsewhere leaves every chunk as it was. `plan.lakeDocks` records each quarter: [{id
 * (the water body), sig, district, streets, buildings}].
 */
async function shoreWorks(before,next,{route=false,fresh=new Set()}={}){
 const field=next.terrain,plan=next.header?.plan;
 if(!field||!plan?.districts?.length)return next;
 // A whole new plan starts a new header: the docks it had are still in the chunks it kept.
 const standing=drawnStanding(field.water),records=plan.lakeDocks||before.header.plan.lakeDocks||[];
 if(!standing.length&&!records.length)return next;
 const groundMoved=next.terrainFiles!==before.terrainFiles;
 const oldSha=new Map(before.header.plan.districts.map(d=>[d.id,d.sha256]));
 const refilled=d=>oldSha.get(d.id)!==d.sha256;
 if(!groundMoved&&!plan.districts.some(refilled))return next;
 const header=next.header=clone(next.header),chunks=next.chunks=new Map(next.chunks),districts=header.plan.districts;
 const rings=standing.map(b=>b.polygon),wetAt=waterTest(rings);
 const boxes=standing.map(b=>{const {x0,y0,x1,y1}=bbox(b.polygon);return [x0,y0,x1,y1];});
 const locks=new Set([...(header.author?.locks||[]),...Object.values(header.plan.placements||{}).flatMap(placedIds)]);
 const decoded=new Map(),dirty=new Set();
 const open=id=>{
  if(!decoded.has(id)){
   const bytes=chunks.get(id),d=districts.find(x=>x.id===id);
   if(!bytes||!d)return null;
   const c=decodeChunk(bytes);
   if(d.type!=='network')ensurePeople(c,d.people);
   decoded.set(id,c);
  }
  return decoded.get(id);
 };
 const lockedIn=(c,serial)=>locks.has(featureId(c.district,'buildings',serial));
 // Streets kept off the water, and the houses in it or on a way led round it taken down.
 const reached=route?districts.filter(d=>!fresh.has(d.id)&&(groundMoved||refilled(d))&&boxes.some(b=>meets(d.bbox,[b[0]-20,b[1]-20,b[2]+20,b[3]+20]))):[];
 const detours=[];
 for(const d of reached){
  const c=open(d.id);
  if(!c)continue;
  const kept=keepStreetsOffWater(c,rings);
  if(kept.changed){dirty.add(d.id);detours.push(...kept.detours);}
 }
 for(const d of reached){
  const c=open(d.id);
  if(!c||!c.buildings.count)continue;
  const gone=dropBuildings(c,ring=>wetFootprint(ring,wetAt)||
   detours.some(w=>streetClearance(ring,{properties:{width:w.width},geometry:{coordinates:w.points}})<.5),serial=>lockedIn(c,serial));
  if(gone)dirty.add(d.id);
 }
 // Docks: kept where their water and their quay still stand, else laid again.
 const sigOf=b=>canonicalJSON([b.kind,b.polygon]);
 const next_records=[];
 const docked=new Map(standing.filter(hasDocks).map(b=>[b.id,b]));
 for(const entry of records){
  const body=docked.get(entry.id),c=open(entry.district);
  if(body&&c&&entry.sig===sigOf(body)&&docksStand(c,entry)){
   next_records.push(entry);docked.delete(entry.id);continue;
  }
  if(c&&removeDocks(c,entry))dirty.add(entry.district);
 }
 const everyWet=p=>wetAt(p)>=0||field.isWet(p);
 for(const body of docked.values()){
  const {x0,y0,x1,y1}=bbox(body.polygon),box=[x0-320,y0-320,x1+320,y1+320];
  const near=districts.filter(d=>meets(d.bbox,box)).map(d=>({id:d.id,chunk:open(d.id),ward:d.type==='network'?null:d})).filter(x=>x.chunk);
  const laid=layDocks(body,near,{wetAt:everyWet,locked:lockedIn});
  if(!laid)continue;
  for(const id of laid.touched)dirty.add(id);
  next_records.push({id:body.id,sig:sigOf(body),district:laid.district,streets:laid.streets,buildings:laid.buildings});
 }
 if(next_records.length)header.plan.lakeDocks=next_records;else delete header.plan.lakeDocks;
 // The chunks that changed, stored with their new counts, digest and box.
 const prior=new Map(before.header.plan.districts.map(d=>[d.id,d]));
 for(const id of dirty){
  const c=decoded.get(id),d=districts.find(x=>x.id===id),bytes=encodeChunk(c);
  if(sameBytes(chunks.get(id),bytes))continue;
  const box=d.bbox.slice();
  for(const cls of CLASS_ORDER){
   const a=c[cls].coords;
   for(let k=0;k<a.length;k+=2){const x=a[k]+c.origin[0],y=a[k+1]+c.origin[1];box[0]=Math.min(box[0],x);box[1]=Math.min(box[1],y);box[2]=Math.max(box[2],x);box[3]=Math.max(box[3],y);}
  }
  const was=prior.get(id);
  Object.assign(d,{counts:chunkCounts(c),bbox:box,sha256:await sha256Hex(bytes),bytes:bytes.length,
   revision:Math.max(d.revision,(was?.revision??-1)+1),...(d.type==='network'?{}:{people:chunkPeople(c)??d.people})});
  chunks.set(id,bytes);
 }
 refreshTotals(header);
 return next;
}

/* What changed between two documents: districts by chunk, and the network. */
function sameBytes(a,b){
 if(a===b)return true;
 if(!a||!b||a.length!==b.length)return false;
 for(let i=0;i<a.length;i++)if(a[i]!==b[i])return false;
 return true;
}
function diff(before,after){
 const a=new Map(before.header.plan.districts.map(d=>[d.id,d.sha256])),b=new Map(after.header.plan.districts.map(d=>[d.id,d.sha256]));
 const districts=[...new Set([...a.keys(),...b.keys()])].filter(id=>a.get(id)!==b.get(id)).sort();
 const arterials=JSON.stringify(before.header.plan.arterials?.edges||[])!==JSON.stringify(after.header.plan.arterials?.edges||[])||districts.includes('arterials');
 const terrain=before.terrainFiles!==after.terrainFiles&&(!sameBytes(before.terrainFiles?.height,after.terrainFiles?.height)
  ||JSON.stringify(before.terrainFiles?.water)!==JSON.stringify(after.terrainFiles?.water));
 return {districts,terrain,arterials};
}

/* The restore that puts `doc` back for the districts in `ids` (and its ground, when that changed). */
function restoreOf(doc,ids,{terrain=false}={}){
 const chunks={};
 for(const id of ids)chunks[id]=doc.chunks.has(id)?doc.chunks.get(id):null;
 return {type:'restore',header:clone(doc.header),chunks,...(terrain?{terrainFiles:doc.terrainFiles}:{})};
}

/* ---- feature commands ------------------------------------------------------ */

/* Remove feature row k of a class from a decoded chunk; references to later rows shift. */
function dropRow(chunk,cls,k){
 const t=chunk[cls],n=t.count;
 for(const [name] of CLASSES[cls].columns){
  if(name==='offsets'||name==='coords'||name==='range_offsets'||name==='ranges')continue;
  const a=t[name],out=new a.constructor(n-1);
  out.set(a.subarray(0,k));out.set(a.subarray(k+1),k);t[name]=out;
 }
 const cut=(offsetsName,valuesName,per)=>{
  const off=t[offsetsName],vals=t[valuesName],lo=off[k],hi=off[k+1],w=hi-lo;
  const o=new Uint32Array(n);
  for(let i=0;i<k;i++)o[i]=off[i];
  for(let i=k+1;i<=n;i++)o[i-1]=off[i]-w;
  const v=new vals.constructor(vals.length-w*per);
  v.set(vals.subarray(0,lo*per));v.set(vals.subarray(hi*per),lo*per);
  t[offsetsName]=o;t[valuesName]=v;
 };
 if(t.offsets)cut('offsets','coords',2);
 else{const c=new Float32Array(2*(n-1));c.set(t.coords.subarray(0,2*k));c.set(t.coords.subarray(2*k+2),2*k);t.coords=c;}
 if(t.range_offsets)cut('range_offsets','ranges',4);
 // Columns a later writer added for this class lose the same row.
 chunk.extra=chunk.extra.map(([name,type,values])=>{
  if(!name.startsWith(cls+'.')||values.length!==n)return [name,type,values];
  const out=new values.constructor(n-1);out.set(values.subarray(0,k));out.set(values.subarray(k+1),k);return [name,type,out];
 });
 t.count=n-1;
 const shift=(refs,gone)=>{for(let i=0;i<refs.length;i++){if(refs[i]===NONE)continue;if(refs[i]===gone)refs[i]=NONE;else if(refs[i]>gone)refs[i]--;}};
 if(cls==='blocks')shift(chunk.lots.block,k);
 if(cls==='lots')shift(chunk.buildings.lot,k);
}

async function featureEdit(doc,command){
 const ref=parseFeatureId(command.id??command.lot);
 if(!ref)throw Error(uiText('That is not a city feature.'));
 const bytes=doc.chunks.get(ref.district);
 if(!bytes)throw Error(uiText('There is no district {district} in this city.',{district:ref.district}));
 const chunk=decodeChunk(bytes),t=chunk[ref.cls];
 const k=t.serial.indexOf(ref.serial);
 if(k<0)throw Error(uiText('That feature is no longer in the city.'));
 let plot=null;
 const header=clone(doc.header);
 if(command.type==='building-use'){
  if(ref.cls!=='buildings')throw Error(uiText('That is not a city feature.'));
  await editUse(header,chunk,k,command);
 }else if(PLOT_COMMANDS.includes(command.type)){
  // A town planned whole counts its people for the whole town: they are shared among its
  // homes first, so what an edit pulls down takes its own people with it.
  const entry=doc.header.plan.districts.find(d=>d.id===ref.district);
  ensurePeople(chunk,Number.isFinite(entry.people)?entry.people:doc.header.plan.districts.length===1?doc.header.population.placed:0);
  plot=editPlot(chunk,command,{locks:new Set(doc.header.author?.locks||[])});
 }else if(command.type==='delete-feature')dropRow(chunk,ref.cls,k);
 else{
  const dx=Number(command.dx)||0,dy=Number(command.dy)||0;
  const lo=t.offsets?t.offsets[k]:k,hi=t.offsets?t.offsets[k+1]:k+1;
  // The arrays are views on the decoded copy, so they can be written in place.
  for(let v=lo;v<hi;v++){t.coords[2*v]+=dx;t.coords[2*v+1]+=dy;}
  if(t.range_offsets)for(let r=t.range_offsets[k];r<t.range_offsets[k+1];r++){t.ranges[4*r]+=dx;t.ranges[4*r+1]+=dy;}
 }
 const raw=encodeChunk(chunk);
 const entry=header.plan.districts.find(d=>d.id===ref.district);
 entry.sha256=await sha256Hex(raw);entry.bytes=raw.byteLength;entry.counts=chunkCounts(chunk);entry.revision+=1;
 const people=chunkPeople(chunk);
 if(people!==null&&(Number.isFinite(entry.people)||plot))entry.people=people;
 // A stamped landmark is locked, so a replan of its district builds round it.
 if(plot?.locks.length)header.author={...(header.author||{}),locks:[...new Set([...(header.author?.locks||[]),...plot.locks])].sort()};
 // A lock on a building an edit pulled down goes with it.
 if(plot?.removed.length&&header.author?.locks){
  const gone=new Set(plot.removed);
  header.author.locks=header.author.locks.filter(id=>!gone.has(id));
  if(!header.author.locks.length)delete header.author.locks;
 }
 const chunks=new Map(doc.chunks);chunks.set(ref.district,raw);
 const next={...doc,header:refreshTotals(header),chunks};
 if(plot)Object.defineProperty(next,'created',{value:plot.created,enumerable:false});
 return next;
}

/* ---- apply ----------------------------------------------------------------- */

/**
 * Apply one command to a city document (generateCity's answer, or one loaded and
 * decoded by the page). Resolves to {doc, patch, inverse}; `doc` is a new document and
 * the old one is left as it was. `runner` is generateCity's ({plan, fill}), so a page
 * fills on its worker pool.
 */
export async function apply(doc,command,{runner=inlineRunner,onProgress=null}={}){
 if(!command||typeof command!=='object'||!COMMANDS.includes(command.type))throw Error(uiText('Unknown city command.'));
 if(command.district!==undefined&&!short.test(String(command.district)))throw Error(uiText('A district id is 1-40 letters, digits, - or _.'));
 let next;
 const original=doc;
 if(command.type!=='restore'&&doc.header.plan.districts.length===1&&doc.header.plan.districts[0].id==='d1'){
  doc=await divideTown(doc);
  if(doc!==original){
   const remap=id=>{
    const ref=parseFeatureId(id);
    if(!ref)return id;
    for(const [key,bytes] of doc.chunks)if(decodeChunk(bytes)[ref.cls].serial.includes(ref.serial))return key+id.slice(2);
    return id;
   };
   command={...command,id:remap(command.id),lot:remap(command.lot),
    district:command.district==='d1'?doc.header.plan.districts[0].id:command.district};
  }
 }
 if(command.type==='restore'){
  const header=validateHeader(clone(command.header));
  const chunks=new Map(doc.chunks);
  for(const [id,bytes] of Object.entries(command.chunks||{}))if(bytes)chunks.set(id,bytes instanceof Uint8Array?bytes:new Uint8Array(bytes));else chunks.delete(id);
  for(const id of [...chunks.keys()])if(!header.plan.districts.some(d=>d.id===id))chunks.delete(id);
  next={...doc,header,chunks,...('names' in command?{names:command.names}:{})};
  if(command.terrainFiles){
   const files=command.terrainFiles;
   next.terrainFiles=files;
   next.terrain=fieldFromDocument(header.terrain,files.height,files.water);
  }
 }else if(FEATURE.includes(command.type)||command.type==='delete'&&parseFeatureId(command.id)){
  next=await featureEdit(doc,command.type==='delete'?{...command,type:'delete-feature'}:command);
 }else next=await replan(doc,command,{runner,onProgress});
 const patch=diff(original,next);
 if(command.type!=='restore'&&patch.districts.length&&(original!==doc||STRUCTURAL.includes(command.type)||command.type==='delete'))
  await followPremises(original,next,patch.districts);
 // Label edits are rebound by the editor after this returns. Doing it here would pull
 // the drawing code, and its own trigonometry, into the planner.
 // Every district the command reached, plus any that came or went.
 const inverse=restoreOf(original,patch.districts,{terrain:patch.terrain});
 if(next.names!==original.names)inverse.names=original.names;
 // A plot edit says what it made (a stamped landmark's id, a split plot's new half).
 return {doc:next,patch,inverse,...(next.created?{created:next.created}:{})};
}

/**
 * An undo history over apply(): the last HISTORY_LIMIT commands, or as many as fit in
 * `maxBytes` of replaced chunks. A page keeps one per open city.
 */
export class CityHistory{
 constructor({limit=globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT)??HISTORY_LIMIT,maxBytes=256*1024*1024}={}){this.limit=limit;this.maxBytes=maxBytes;this.done=[];this.undone=[];}
 static size(inverse){return Object.values(inverse.chunks||{}).reduce((n,b)=>n+(b?.byteLength||0),0);}
 _trim(){
  let bytes=this.done.reduce((n,step)=>n+CityHistory.size(step.inverse),0);
  while(this.done.length>this.limit||(bytes>this.maxBytes&&this.done.length>1)){bytes-=CityHistory.size(this.done[0].inverse);this.done.shift();}
 }
 get canUndo(){return this.done.length>0;}
 get canRedo(){return this.undone.length>0;}
 async apply(doc,command,options){
  const result=await apply(doc,command,options);
  this.done.push({command,inverse:result.inverse});this.undone=[];this._trim();
  return result;
 }
 async undo(doc,options){
  const step=this.done.pop();
  if(!step)return null;
  const result=await apply(doc,step.inverse,options);
  this.undone.push({command:step.command,inverse:result.inverse});
  return result;
 }
 async redo(doc,options){
  const step=this.undone.pop();
  if(!step)return null;
  const result=await apply(doc,step.inverse,options);
  this.done.push({command:step.command,inverse:result.inverse});
  return result;
 }
}
