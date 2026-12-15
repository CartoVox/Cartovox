/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the city's names (Delta V15). Every street, district, gate,
 * landmark, bridge, square, quay and unnamed water a document has, and the signs and
 * keepers of its inns and shops (cartovox-city-gazetteer.js), is named by the world's names
 * endpoint in the place's tongue (POST /api/worlds/{id}/city-names), or for a blank city
 * in the language family its author chose (POST /api/city-names); world/city_names.py.
 * The names are kept in names.json, keyed by feature id, where the map's labels
 * (cartovox-city-labels.js) and the world's gazetteer read them.
 *
 * A name is a pure function of the place and the feature's id, so asking again after an
 * edit names only what is new: features with no name yet. A name the author wrote, or
 * chose to keep, is never replaced; "draw the names again" (a blank city's new tongue)
 * replaces every other one.
 */
import {decodeChunk,featureId} from './cartovox-city-doc.js';
import {wallLines,inferGates} from './cartovox-city-art-works.js';
import {quarters,waterClass} from './cartovox-city-labels.js';
import {namesTable,fullIntent} from './city-editor.js';
import {tradeNameRows,TRADES_MAX} from './cartovox-city-gazetteer.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** The most features one request names (world/city_names.py MAX_FEATURES). */
export const NAMES_PER_REQUEST=20000;

/* The chunk's street classes in the names endpoint's words (its STREET_WORDS). A main
   street is an avenue only on the city's own network of high roads: in a town or a
   quarter it is the street its market stands on (a market town of 3,000 had its high
   street named an Avenue). */
const STREET_CLASS={royal:'high',main:'main',town:'street',local:'lane',alley:'alley'};
const NETWORK_CLASS={...STREET_CLASS,main:'avenue'};
const words=type=>String(type||'').replace(/_/g,' ');

/**
 * Every feature of a document that carries a name, as the names endpoint takes them:
 * [{id, kind, class?, type?, stepped?}]. Ids are the ones the labels look names up by.
 * `districts` limits the chunks read to those (the ones an edit replaced).
 */
/**
 * The one district a city's names call its old town ("Old X"): of its old-town districts,
 * the one nearest the city's middle. The rest of a city's old town is named as quarters:
 * a star fort had every district "Old" something.
 */
export function oldTownCore(header){
 let best=null,far=Infinity;
 for(const d of header.plan.districts){
  if(d.type!=='old-town'||!Array.isArray(d.bbox))continue;
  const x=(d.bbox[0]+d.bbox[2])/2,y=(d.bbox[1]+d.bbox[3])/2,r=Math.hypot(x,y);
  if(r<far||r===far&&best&&d.id<best.id){far=r;best=d;}
 }
 return best?.id??null;
}

export function namedFeatures(doc,{districts=null}={}){
 const header=doc.header,out=[],views=[],only=districts?new Set(districts):null;
 // A town planned whole is labelled by its quarters (cartovox-city-labels.js), which are
 // named in its tongue like districts.
 const byQuarter=!header.plan.districts.some(d=>d.type&&d.type!=='town'&&d.type!=='network');
 const core=oldTownCore(header);
 // A village's one street holds no market (a hamlet of sixty had its Market Street).
 const village=Number(header.population?.target)<=1000;
 // A medina's houses of prayer are mosques, its Friday mosque the one at its souk.
 const medina=header.recipe?.cityStyle==='walled-medina';
 let trades=0;
 for(const d of header.plan.districts){
  if(only&&!only.has(d.id))continue;
  const bytes=doc.chunks.get(d.id);
  if(!bytes)continue;
  const chunk=decodeChunk(bytes);
  views.push({chunk});
  // A castle on its own goes by the castle's name (cartovox-city-labels.js).
  // A churchyard is named as one, not as a city's burial ground.
  const type=d.place==='churchyard'?'churchyard':d.type==='old-town'&&d.id!==core?'quarter':d.type;
  if(d.type!=='network'&&d.type!=='castle')out.push({id:d.id,kind:'district',type:words(type)});
  if(byQuarter)for(const q of quarters({chunk}))out.push({id:q.id,kind:'district',type:words(q.ward)});
  const streets=chunk.streets,classes=chunk.enums['streets.class']||[],roles=chunk.enums['streets.role']||[],ranks=d.type==='network'?NETWORK_CLASS:STREET_CLASS;
  for(let i=0;i<streets.count;i++){
   const role=roles[streets.role[i]];
   // A castle's ways run from its gate through its baileys (its gate passage was named
   // an Alley); its bridge is its drawbridge, and its road in a road.
   let cls=d.type==='castle'?(role==='approach'?'road':role==='bridge'?'drawbridge':'castle'):ranks[classes[streets.class[i]]]||'street';
   if(village&&cls==='main'&&d.type!=='network')cls='village';
   const row={id:featureId(d.id,'streets',streets.serial[i]),kind:'street',class:cls};
   if(streets.flags[i]&1)row.stepped=true;
   out.push(row);
  }
  // Churches are the landmarks a district's own fabric holds.
  const kinds=chunk.enums['buildings.kind']||[],church=kinds.indexOf('church'),abbey=kinds.indexOf('abbey'),b=chunk.buildings;
  if(church>=0||abbey>=0)for(let i=0;i<b.count;i++)if(b.kind[i]===church||b.kind[i]===abbey)out.push({id:featureId(d.id,'buildings',b.serial[i]),kind:'landmark',type:medina&&b.kind[i]===church?'mosque':'temple'});
  // The gazetteer's inns and shops: an inn's sign, and every keeper's name.
  if(d.type!=='network'&&d.type!=='castle'&&trades<TRADES_MAX){
   const rows=tradeNameRows(chunk).slice(0,2*(TRADES_MAX-trades));
   trades+=rows.filter(row=>row.kind==='keeper').length;
   out.push(...rows);
  }
 }
 for(const wall of wallLines(header)){
  inferGates(wall,views).forEach((_gate,k)=>out.push({id:`${wall.id}:gate:${k}`,kind:'gate'}));
 }
 for(const bridge of header.plan.bridges||[])out.push({id:String(bridge.id),kind:'bridge'});
 for(const harbour of header.plan.harbours||[])out.push({id:String(harbour.id),kind:'quay'});
 const intent=fullIntent(header.intent);
 for(const plaza of intent.plazas){
  const id=String(plaza.id);
  if(['stadium','market'].includes(plaza.kind)&&!id.startsWith('style-'))
   out.push({id,kind:'landmark',type:plaza.kind});
  else out.push({id,kind:'square'});
 }
 for(const mark of intent.landmarks){
  // Don't put a generated building name on each garden object.
  if(['tree','pond'].includes(mark.kind))continue;
  // The medina style's central temple is its Friday mosque.
  const type=medina&&mark.kind==='temple'&&String(mark.id).startsWith('style-walled-medina-')?'great mosque':words(mark.kind);
  out.push({id:String(mark.id),kind:'landmark',type});
 }
 // A painted district the engine split keeps its painted id for its name as well.
 const planned=new Set(header.plan.districts.map(d=>d.id));
 for(const d of intent.districts)if(Array.isArray(d.polygon)&&!planned.has(d.id))out.push({id:String(d.id),kind:'district',type:words(d.type)});
 // The sea, lakes and rivers on the sheet that neither the world nor the author named
 // (a coast read wider, a bay the site drew): the labels look them up by the body's id.
 // A small lake is named as a pond.
 for(const body of doc.terrainFiles?.water?.bodies||[])if(!body.name)out.push({id:String(body.id),kind:'water',class:waterClass(body)});
 return out;
}

/** Place saved signs and residents on the finished plan, before its unnamed
 * features go to the name forge. Each premises and keeper is assigned once. */
export function rosterNames(features,roster){
 const shops=features.filter(row=>row.kind==='keeper').map(row=>({
  id:row.id.slice(0,-':keeper'.length),trade:row.type,
 }));
 const names={};
 const signed=new Set();
 const businesses=[
  ...(roster.inns||[]).map(row=>({name:row.name,trades:['inn']})),
  ...(roster.smithies||[]).map(name=>({name,trades:['smith','farrier','cutler']})),
  ...(roster.guilds||[]).map(row=>({name:row.name,trades:['guild']})),
 ];
 // Match trades first, then use a free shopfront for any remaining sign.
 const pending=[];
 const sign=(shop,name)=>{
  names[shop.trade==='inn'?`${shop.id}:sign`:shop.id]=name;
  signed.add(shop.id);
 };
 for(const business of businesses){
  if(!business.name)continue;
  const shop=shops.find(row=>!signed.has(row.id)&&business.trades.includes(row.trade));
  if(shop)sign(shop,business.name);else pending.push(business.name);
 }
 const free=shops.filter(row=>!signed.has(row.id));
 pending.slice(0,free.length).forEach((name,index)=>sign(free[index],name));
 const unplaced=[];
 const occupied=new Set();
 for(const person of [...roster.notables||[],...roster.townsfolk||[]]){
  if(!person.name)continue;
  const trade=person.trade==='innkeeper'?'inn':person.trade;
  const shop=shops.find(row=>!occupied.has(row.id)&&row.trade===trade);
  if(shop){names[`${shop.id}:keeper`]=person.name;occupied.add(shop.id);}
  else unplaced.push(person.name);
 }
 const vacant=shops.filter(row=>!occupied.has(row.id));
 unplaced.slice(0,vacant.length).forEach((name,index)=>{names[`${vacant[index].id}:keeper`]=name;});
 return names;
}

/** The features `names` gives no name yet (all of them with `everything`, but the locked). */
export function toName(features,names,{everything=false}={}){
 const table=namesTable(names),locked=new Set(table.locked);
 return features.filter(row=>everything?!locked.has(row.id):!table.names[row.id]);
}

/**
 * names.json with `answer` (the endpoint's names) merged in: a locked name stays, every
 * other named feature takes the answer's. `tongue` records a blank city's choice.
 */
export function mergeNames(names,answer,{tongue}={}){
 const table=namesTable(names),locked=new Set(table.locked);
 for(const [id,name] of Object.entries(answer||{}))if(!locked.has(id)&&typeof name==='string'&&name)table.names[id]=name;
 if(tongue!==undefined){if(tongue)table.tongue=tongue;else delete table.tongue;}
 return table;
}

function token(){return document.querySelector('meta[name="atlas-session-token"]')?.content||'';}

/**
 * Ask for names, in batches the endpoint takes. `where` is {worldId, placeId, region} for
 * a world's city, or {seed, tongue, fits} for a blank one. Resolves to {names: {id: name},
 * tongue: {id, label, source}, families?}.
 */
export async function requestNames(features,where,{signal}={}){
 const names={};
 let tongue=null,families=null;
 for(let at=0;at===0||at<features.length;at+=NAMES_PER_REQUEST){
  const batch=features.slice(at,at+NAMES_PER_REQUEST);
  const world=!!where.worldId;
  const url=world?`/api/worlds/${encodeURIComponent(where.worldId)}/city-names`:'/api/city-names';
  // A blank city with no tongue yet is named in the one its style and climate fit
  // (world/city_names.py default_tongue): `fits` is {style, biome, temperature}.
  const body=world?{place_id:where.placeId,features:batch,...(where.region?{region:where.region}:{})}
   :{features:batch,seed:where.seed>>>0,...(where.tongue?{tongue_id:where.tongue}:{...(where.fits||{})})};
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(body),signal});
  const answer=await response.json().catch(()=>({}));
  if(!response.ok)throw Error(answer.error||t('The server answered {status}.',{status:response.status}));
  Object.assign(names,answer.names||{});
  tongue=answer.tongue||tongue;
  families=answer.families||families;
 }
 return {names,tongue,families};
}

/** What a blank city's recipe says of the tongue that fits it, for the names endpoint:
    its style, and the climate it is farmed in (city-builder.js FARMING_CLIMATE). */
export function tongueFits(recipe){
 const settlement=recipe?.settlement||{},out={};
 if(recipe?.cityStyle&&recipe.cityStyle!=='as-grown')out.style=String(recipe.cityStyle);
 if(typeof settlement.biome==='string'&&settlement.biome)out.biome=settlement.biome;
 if(Number.isFinite(settlement.temperature))out.temperature=settlement.temperature;
 return out;
}

/** The features named first, so a great city's map shows its quarters, squares and
    landmarks in its tongue while its thousands of streets are still being named: they
    stood in English placeholders ("Fox Village") beside the streets named before them. */
export function headlineFeatures(features){
 return features.filter(row=>row.kind!=='street'&&row.kind!=='keeper'&&row.kind!=='inn');
}
