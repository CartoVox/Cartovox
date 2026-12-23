/* SPDX-License-Identifier: MIT
 * CartoVox city planning stage (Delta V15): a city input in, the districts to fill out.
 *
 * A small town is one district, the whole town. A city is planned by districts: the
 * footprint, arterial and district stages (cartovox-city-footprint.js, -arterials.js,
 * -districts.js). planCity's input and output shapes are the frozen v1 interface; what
 * the metropolis engine adds to them (layout, terrain, a spec's outline and people) is
 * additive.
 */
import {apportionServices} from './cartovox-city-purpose.js';
import {validateRecipe} from './cartovox-settlement.js';
import {validateWaterSystem} from './cartovox-settlement-water.js';
import {planSite,firstRadius} from './cartovox-settlement-site.js';
import {LIMITS} from './cartovox-city-doc.js';
import {TerrainField,flatField,fieldToDocument,fieldFromDocument,siteForm,scanRing,SALT_KIND,SALT_REGIME} from './cartovox-city-terrain.js';
import {flankShape} from './cartovox-settlement-terrain.js';
import {applyTerrainEdits,cleanTerrainEdit,editBounds} from './cartovox-city-terrain-edit.js';
import {siteRecipe,harbourSites,bridgeSites,shoreSegments,riverWidth} from './cartovox-city-water.js';
import {siteGrid,growFootprint,joinCentres,resolveEras,traceLoops,loopArea,simplifyRing,cellOf,causewayLinks,bridgeSpan,CAUSEWAY_MAX_M,encodeCells,decodeCells,pinFootprint} from './cartovox-city-footprint.js';
import {planArterials,MORE_BRIDGES_FROM,BRIDGE_SPACING_M} from './cartovox-city-arterials.js';
import {chooseNucleus,growEras,plannedTown} from './cartovox-city-growth-sim.js';
export {plannedTown};
import {offsetOutline} from './cartovox-city-bastions.js';
import {planDistricts,MEAN_TYPE_PEOPLE} from './cartovox-city-districts.js';
import {countryWay,siteName} from './cartovox-city-fill.js';
import {distToSegment,pointInRing} from './cartovox-settlement-geom.js';
import {goodsTrades} from './cartovox-settlement-blocks.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
/* A figure in the reader's groups and decimal mark (web/formatting.js); in English, and
   in a worker without the formatter, as toLocaleString('en') wrote it. */
const shownNumber=n=>globalThis.AtlasFormatting?.localeString?.(n,{},'en')??n.toLocaleString('en');
import {siteCitadel,citadelPlan} from './cartovox-city-citadel.js';
import {initialLayout,layoutOf} from './cartovox-city-layout.js';
import {applyCityStyle,cityStyleOf} from './cartovox-city-styles.js';
import {intentSquareRing,squareFurniture} from './cartovox-city-squares.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';
import {buildWealthModel} from './cartovox-city-wealth.js';

/* The recipe validator caps population at today's Settlement Studio limit; the city's own
   cap is checked here and the rest of the recipe is checked by that validator. */
const STUDIO_POPULATION=200000;


const isObject=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);

/* A polyline cut where it runs through any of the rings: the outside pieces only. */
export function clipPolylineOutside(points,rings){
 if(!rings.length)return [points];
 const inside=p=>rings.some(r=>pointInRing(p,r));
 const cross=(a,b,c,d)=>{const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];
  if(Math.abs(den)<1e-10)return null;
  const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
  return t>0&&t<1&&u>=0&&u<=1?t:null;};
 const out=[];let run=null;
 for(let i=1;i<points.length;i++){
  const a=points[i-1],b=points[i],ts=[0,1];
  for(const ring of rings)for(let j=0;j<ring.length;j++){
   const t=cross(a,b,ring[j],ring[(j+1)%ring.length]);if(t!==null)ts.push(t);
  }
  ts.sort((p,q)=>p-q);
  for(let k=1;k<ts.length;k++){
   const t0=ts[k-1],t1=ts[k];if(t1-t0<1e-9)continue;
   const p0=[a[0]+(b[0]-a[0])*t0,a[1]+(b[1]-a[1])*t0],p1=[a[0]+(b[0]-a[0])*t1,a[1]+(b[1]-a[1])*t1];
   const mid=[(p0[0]+p1[0])/2,(p0[1]+p1[1])/2];
   if(!inside(mid)){if(!run)run=[p0];run.push(p1);}
   else if(run){if(run.length>=2)out.push(run);run=null;}
  }
 }
 if(run&&run.length>=2)out.push(run);
 return out;
}

/* How wide a country road is, in metres: a cart and a cart passing. */
const COUNTRY_ROAD_M=5;

/**
 * The roads on from the town's gates over the fields to the sheet's edge. The arterials
 * stop where the built ground does, and a city drawn with its high roads ending at its
 * last houses read as an island with nowhere to go. Each high road that ends at a gate
 * or the edge of the footprint runs on as a country road, bending with the land (countryWay) and
 * stopping at water. Network lines of kind 'country'.
 */
function countryRoads(network,nodes,field,sheet,footprint=[],cell=0,wallGates=[],limit=Infinity){
 let exits=0;
 const step=8,gateNodes=nodes.filter(n=>n.kind==='gate'),gates=[...gateNodes.map(n=>n.point),...wallGates.map(g=>g.point)];
 const wallGate=end=>wallGates.find(g=>Det.hypot(g.point[0]-end[0],g.point[1]-end[1])<1)||null;
 // A high road may end at the edge of the built ground without a gate node there.
 const atEdge=p=>footprint.some(ring=>ring.some((a,i)=>distToSegment(p,a,ring[(i+1)%ring.length])<=2*cell));
 const onSheet=p=>p[0]>sheet[0]+step&&p[1]>sheet[1]+step&&p[0]<sheet[2]-step&&p[1]<sheet[3]-step;
 const key=p=>`${Math.round(p[0])},${Math.round(p[1])}`,used=new Set(),out=[];
 for(const line of network){
  if(exits>=limit&&line.kind!=='author')continue;
  if(!['radial','avenue','author'].includes(line.kind)||line.points.length<2)continue;
  for(const last of [true,false]){
   const pts=line.points,end=last?pts.at(-1):pts[0],start=last?pts[0]:pts.at(-1);
   // The road's outer end, at a gate, that no other road has already carried on from.
   if(Det.hypot(end[0],end[1])<=Det.hypot(start[0],start[1])||used.has(key(end)))continue;
   if(!gates.some(g=>Det.hypot(g[0]-end[0],g[1]-end[1])<1)&&!atEdge(end))continue;
   used.add(key(end));
   if(line.kind!=='author')exits++;
   // The road's way out: from a point a little back along it, so a last kink does not aim it.
   let back=null;
   for(let k=last?pts.length-2:1;last?k>=0:k<pts.length;k+=last?-1:1){back=pts[k];if(Det.hypot(end[0]-back[0],end[1]-back[1])>=60)break;}
   // A world road's gate carries the world's bearing: the road runs on that way, toward
   // the place it goes to, rather than wherever its last street happened to point.
   const world=gateNodes.find(n=>Number.isFinite(n.bearing)&&Det.hypot(n.point[0]-end[0],n.point[1]-end[1])<1);
   const aim=world?Det.atan2(-Det.cos(world.bearing*Math.PI/180),Det.sin(world.bearing*Math.PI/180)):null;
   const id=`${line.id}-country${last?'':'-0'}`,inTown=way=>way.some(p=>footprint.some(ring=>pointInRing(p,ring)));
   // A gate in a wet moat's curtain: the road crosses the ditch and its ravelin on a
   // causeway, then runs on over the fields from the counterscarp.
   const gate=wallGate(end);
   let cross=gate?Number(gate.span)||16:0;
   // The counterscarp is the edge of the water, but a canal's drawn bank can hold a
   // little past it where a bastion rounds the ditch: start on dry ground.
   if(gate)while(cross<120&&field.isWet([end[0]+gate.outward[0]*cross,end[1]+gate.outward[1]*cross]))cross+=4;
   const from=gate?[end[0]+gate.outward[0]*cross,end[1]+gate.outward[1]*cross]:end;
   if(gate)out.push({id:`${id}-bridge`,points:roundPoints([end,from]),class:'trail',width:COUNTRY_ROAD_M+2,kind:'bridge'});
   let way=countryWay(from,gate?Det.atan2(gate.outward[1],gate.outward[0]):Det.atan2(end[1]-back[1],end[0]-back[0]),field,onSheet,step,aim);
   // Out over the fields, never back across the town (an end on a river's bank inside it).
   if(inTown(way))continue;
   if(way.length>=2)out.push({id,points:roundPoints([from,...way]),class:'trail',width:COUNTRY_ROAD_M,kind:'country'});
   // A world road that meets a river or a lake on its way out crosses it, as the world's
   // road does: on a bridge straight over, then on over the fields beyond. A town hemmed
   // in by a river on that side had its world road stop dead at the bank.
   for(let n=1;world&&n<=2;n++){
    const tip=way.length?way.at(-1):end,far=crossing(tip,aim,field,onSheet,step);
    if(!far)break;
    way=countryWay(far.to,aim,field,onSheet,step,aim);
    if(inTown(way))break;
    out.push({id:`${id}-b${n}`,points:roundPoints([far.from,far.to]),class:'trail',width:COUNTRY_ROAD_M+1,kind:'bridge'});
    if(way.length<2)break;
    out.push({id:`${id}-${n+1}`,points:roundPoints([far.to,...way]),class:'trail',width:COUNTRY_ROAD_M,kind:'country'});
   }
  }
 }
 return out;
}

/** The longest water a country road bridges, in metres: a great medieval river bridge. */
const COUNTRY_BRIDGE_MAX_M=600;

/* Where a road going `dir` (frame radians) from `tip` crosses the water just ahead of it:
   {from, to}, its banks, or null when there is no water within a few steps, the far bank
   is past the longest bridge or off the sheet. */
function crossing(tip,dir,field,onSheet,step){
 const u=[Det.cos(dir),Det.sin(dir)],at=d=>[tip[0]+u[0]*d,tip[1]+u[1]*d];
 let from=null;
 for(let d=2;d<=3*step+COUNTRY_BRIDGE_MAX_M;d+=2){
  const q=at(d);
  if(!onSheet(q))return null;
  if(field.isWet(q)){if(!from)from=at(Math.max(0,d-2));continue;}
  if(from)return Det.hypot(q[0]-from[0],q[1]-from[1])<=COUNTRY_BRIDGE_MAX_M?{from,to:q}:null;
  if(d>3*step)return null;
 }
 return null;
}

/**
 * Where a city's trades keep their quarters, city-wide, as places the districts round
 * them fill (cartovox-settlement-blocks.js tradeQuarters): the guild halls by the market
 * square; smiths and wheelwrights by each gate and where each high road leaves the town;
 * tanners and dyers on the river's bank at its last reach through the town, downstream;
 * the butchers' shambles out from the market square, away from it. Each place reads only
 * the population, the seed and where the city stands, so an edit elsewhere does not move it.
 */
function cityTrades({market,gates,field,grid,foot,flow,population,citySeed,goods=null,tradeGround=()=>true}){
 // What the city's market credits it with making sets how many of each: no tanyards where
 // no hides, furs or dyes come to market, more smithies where metal is worked
 // (cartovox-settlement-blocks.js goodsTrades).
 const more=goodsTrades(goods);
 const trades=[{trade:'guild',point:market,reach:240,most:(population<100000?2:3)+more.guild}];
 const built=p=>{const i=cellOf(grid,p);return i>=0&&foot.inside[i]===1&&!field.isWet(p);};
 // Smiths a little inside each gate, on the town's side of it.
 const seen=[];
 for(const g of gates){
  // A gate of the old town's first wall may stand at the market itself: the guilds' ground.
  if(Det.hypot(g[0]-market[0],g[1]-market[1])<180||seen.some(q=>Det.hypot(q[0]-g[0],q[1]-g[1])<120))continue;
  seen.push(g);
  const L=Det.hypot(g[0]-market[0],g[1]-market[1])||1,inward=[g[0]-(g[0]-market[0])/L*45,g[1]-(g[1]-market[1])/L*45];
  trades.push({trade:'smithy',point:roundPoints([inward])[0],reach:130,most:2+Math.min(1,more.smithy)});
  if(seen.length>=10)break;
 }
 // The river's bank furthest downstream that the town still stands on.
 if(flow&&more.tannery>-Infinity){
  let best=null,bestAlong=-Infinity;
  for(const body of field.water){
   if(body.kind!=='river')continue;
   for(const p of bodyRing(body)){
    const along=p[0]*flow[0]+p[1]*flow[1];
    if(along<=bestAlong)continue;
    // Built ground within a cell or two of the bank.
    if([[grid.cell,0],[-grid.cell,0],[0,grid.cell],[0,-grid.cell],[2*grid.cell,0],[-2*grid.cell,0],[0,2*grid.cell],[0,-2*grid.cell]].some(([dx,dy])=>built([p[0]+dx,p[1]+dy]))){bestAlong=along;best=p;}
   }
  }
  // A little back upstream, so the tanyards stand along the bank and not past the town.
  if(best)trades.push({trade:'tannery',point:roundPoints([[best[0]-flow[0]*80,best[1]-flow[1]*80]])[0],reach:320,most:3+more.tannery,wet:80});
 }else if(goods?.length&&more.tannery>-Infinity){
  // A city on a shore and no river, whose market sells hides or dyes: its tanners and
  // dyers at the built shore furthest from the market square.
  let best=null,far=-Infinity;
  for(const body of field.water){
   if(body.kind!=='sea'&&body.kind!=='lake')continue;
   for(const p of bodyRing(body)){
    const d=Det.hypot(p[0]-market[0],p[1]-market[1]);
    if(d<=far)continue;
    if([[grid.cell,0],[-grid.cell,0],[0,grid.cell],[0,-grid.cell],[2*grid.cell,0],[-2*grid.cell,0],[0,2*grid.cell],[0,-2*grid.cell]].some(([dx,dy])=>built([p[0]+dx,p[1]+dy])&&tradeGround([p[0]+dx*3,p[1]+dy*3]))){far=d;best=p;}
   }
  }
  if(best)trades.push({trade:'tannery',point:roundPoints([best])[0],reach:320,most:3+more.tannery,wet:80});
 }
 // The shambles stand off from the market square, about a quarter of an hour's walk in a
 // great city, a few streets in a town; one a side in a city of 100,000 or more.
 const out=Math.min(900,Math.max(220,2.2*Math.sqrt(population))),phase=hash32(`${citySeed}:shambles`)%360*Math.PI/180;
 for(const side of more.shambles===-Infinity?[]:population<100000?[0]:[0,Math.PI]){
  for(let k=0;k<12;k++){
   const a=phase+side+k*Math.PI/6,p=[market[0]+Det.cos(a)*out,market[1]+Det.sin(a)*out];
   if(!built(p))continue;
   trades.push({trade:'shambles',point:roundPoints([p])[0],reach:110,most:2});
   break;
  }
 }
 return trades;
}

/** A short, deterministic hash of a string, for district seeds. */
export function hash32(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h>>>0;
}
const points=(list,min,label)=>{
 if(!Array.isArray(list)||list.length<min||list.length>20000)throw Error(t('{label} needs {min} to 20,000 points.',{label,min}));
 for(const p of list)if(!Array.isArray(p)||p.length<2||!Number.isFinite(p[0])||!Number.isFinite(p[1])||Math.abs(p[0])>1e6||Math.abs(p[1])>1e6)throw Error(t('{label} points are two numbers in metres.',{label}));
};
const shortId=(v,label)=>{if(typeof v!=='string'||!/^[A-Za-z0-9_-]{1,40}$/.test(v))throw Error(t('{label} has an id of 1-40 letters, digits, - or _.',{label}));};
/** Check the author's intent: what they drew, painted and placed (§5.2 `intent`). */
export function validateIntent(intent){
 for(const key of Object.keys(intent))if(!['eras','arterials','districts','walls','plazas','landmarks','terrainEdits'].includes(key))throw Error(t('Unknown city intent: {key}',{key}));
 for(const key of Object.keys(intent))if(!Array.isArray(intent[key])||intent[key].length>4096)throw Error(t('City {key} are a list.',{key}));
 for(const era of intent.eras||[]){shortId(era.id,t('An era'));if(!(Number(era.share)>0))throw Error(t('An era holds a share of the people.'));}
 for(const a of intent.arterials||[]){shortId(a.id,t('An arterial'));points(a.points,2,t('An arterial'));}
 for(const d of intent.districts||[]){
  shortId(d.id,t('A district'));
  if(d.id==='arterials')throw Error(t('A district cannot be called arterials.'));
  if(d.polygon!==undefined)points(d.polygon,3,t('A district outline'));
 }
 for(const w of intent.walls||[]){shortId(w.id,t('A wall'));if(Array.isArray(w.circuit))points(w.circuit,3,t('A wall circuit'));}
 for(const p of intent.plazas||[]){shortId(p.id,t('A square'));points([p.point],1,t('A square'));}
 for(const m of intent.landmarks||[]){shortId(m.id,t('A landmark'));points([m.point],1,t('A landmark'));}
 for(const edit of intent.terrainEdits||[])cleanTerrainEdit(edit);
 return intent;
}

/** A district's seed: hash(city seed, district id), below 2^31 like every seed. */
export function districtSeed(citySeed,district){return hash32(`${citySeed>>>0}:${district}`)%2147483648;}

/**
 * Check a city input and return a clean copy.
 * {version: 1, recipe, id?, name?, site?, terrain?, intent?, style?}
 *  - recipe: today's settlement recipe v1, population 1 to 2,000,000;
 *  - site: the frame.site the city-site endpoint returns, or null for a blank city;
 *  - terrain: a field in document form ({meta, height, water}, cartovox-city-terrain.js), or null;
 *  - state: what a replan keeps from the city's first plan ({people_scale}), so that
 *    redrawing one district leaves the others' people alone.
 */
export function validateCityInput(input){
 if(!isObject(input)||input.version!==1)throw Error(t('Use city input version 1.'));
 for(const key of Object.keys(input))if(!['version','recipe','id','name','site','terrain','intent','style','state','author'].includes(key))throw Error(t('Unknown city option: {key}',{key}));
 if(!isObject(input.recipe)||!isObject(input.recipe.settlement))throw Error(t('A city input carries a settlement recipe.'));
 const population=input.recipe.settlement.population;
 if(!Number.isInteger(population)||population<1||population>LIMITS.population)throw Error(t('Population must be a whole number from 1 to {count}.',{count:shownNumber(LIMITS.population)}));
 const candidate={...input.recipe,settlement:{...input.recipe.settlement,population:Math.min(population,STUDIO_POPULATION)}};
 // Older standalone plans saved a style's orientation override as if it
 // were a world. Strip just that fragment. Real world evidence still goes
 // through the full settlement validator, including the version check.
 const context=candidate.worldContext;
 if(context?.design?.orientation_rad===0&&Object.keys(context).length===1&&Object.keys(context.design).length===1
    &&cityStyleOf(candidate)?.recipe.worldContext?.design?.orientation_rad===0)delete candidate.worldContext;
 const checked=validateRecipe(candidate);
 if(checked.engine==='castle')throw Error(t('A castle on its own is planned by the castle planner: choose Plan › Fort or castle.'));
 if((checked.planner??'blocks')!=='blocks')throw Error(t('Cities use the blocks street planner.'));
 const recipe={...checked,settlement:{...checked.settlement,population}};
 for(const polygon of recipe.settlement.coastlineGeometry||[]){
  if(!Array.isArray(polygon)||polygon.length<3||polygon.length>10000)throw Error(t('A water polygon needs 3-10,000 points.'));
  for(const p of polygon){const x=Array.isArray(p)?p[0]:p?.x,y=Array.isArray(p)?p[1]:p?.y;if(!Number.isFinite(x)||!Number.isFinite(y))throw Error(t('A water point is two numbers.'));}
 }
 const name=input.name??recipe.settlement.name;
 if(typeof name!=='string'||!name.trim()||name.length>LIMITS.name)throw Error(t('A city name is 1-80 characters.'));
 if(input.id!==undefined&&(typeof input.id!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(input.id)))throw Error(t('A city id is 1-80 letters, digits, ., - or _.'));
 if(input.site!==undefined&&input.site!==null&&!isObject(input.site))throw Error(t('A city site is an object.'));
 if(input.terrain!==undefined&&input.terrain!==null&&!(isObject(input.terrain)&&isObject(input.terrain.meta)))throw Error(t('City terrain is a field in document form.'));
 if(input.terrain?.base!==undefined&&input.terrain.base!==null&&!(isObject(input.terrain.base)&&input.terrain.base.height))throw Error(t('The ground under a city\'s edits is {height, water}.'));
 if(input.intent!==undefined&&!isObject(input.intent))throw Error(t('City intent is an object.'));
 if(input.style!==undefined&&!isObject(input.style))throw Error(t('City style is an object.'));
 if(input.state!==undefined&&input.state!==null&&!isObject(input.state))throw Error(t('City state is an object.'));
 if(input.author!==undefined&&input.author!==null&&!isObject(input.author))throw Error(t('City author settings are an object.'));
 if(input.intent)validateIntent(input.intent);
 return {version:1,recipe,id:input.id??'unsaved',name:name.trim(),site:input.site??null,terrain:input.terrain??null,
  intent:input.intent??null,style:input.style??{palette:'plan'},...(input.state?{state:{...input.state}}:{}),...(input.author?{author:structuredClone(input.author)}:{})};
}

/** The empty intent a city starts from (§5.2). */
export function emptyIntent(){
 return {eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[]};
}

/** A town this size, with nothing drawn, is planned whole as Settlement Studio plans it. */
export const WHOLE_TOWN_MAX=30000;
// A saved plan chooses its engine once. A new site with an explicit area
// or a drawn blueprint needs the footprint planner to honour that geometry.
export function usesDistricts(input){
 return input.recipe.settlement.population>WHOLE_TOWN_MAX||input.state?.districts>1;
}

/* ---- the ground a city is planned on ---------------------------------------- */

/** FNV-1a over bytes, as hex: the fingerprint a fill spec keeps of the ground it carries. */
export function bytesHash(bytes,h=0x811c9dc5){
 for(let i=0;i<bytes.length;i++){h^=bytes[i];h=Math.imul(h,0x01000193)>>>0;}
 return h.toString(16).padStart(8,'0');
}

/* How many of the author's terrain edits a field already carries: applyTerrainEdits
   adds one authored provenance row per edit. */
const bakedEdits=field=>field.provenance.filter(row=>row.source==='authored'&&row.op).length;

/* The flat ground of a blank city: `extent`, widened to hold every terrain edit. */
function blankGround(extent,edits,{cellM,heightM}){
 let [x0,y0,x1,y1]=[extent[0],extent[1],extent[0]+extent[2],extent[1]+extent[3]];
 for(const edit of edits){
  // A fill reaches as far as its ground: it widens nothing.
  if(edit.op==='fill')continue;
  const b=editBounds(edit,cellM);
  x0=Math.min(x0,b[0]-200);y0=Math.min(y0,b[1]-200);x1=Math.max(x1,b[2]+200);y1=Math.max(y1,b[3]+200);
 }
 return flatField({extent:[Math.floor(x0),Math.floor(y0),Math.ceil(x1-x0),Math.ceil(y1-y0)],cellM,heightM});
}

/**
 * The ground a city is planned on, and the ground under its author's terrain edits.
 *
 * The edits (`intent.terrainEdits`) are always applied to unedited ground, never to
 * ground that already carries them, so replanning a city twice gives the same ground.
 * A document's terrain files hold the edited field (what is drawn and planned on) and,
 * when there are edits, its base (`terrainFiles.base`, the site's ground or the flat
 * ground of a blank city), which the edits start from again at every replan. Ground
 * marked edited (`meta.base`) but sent without its base already carries its first edits
 * (one authored provenance row each), so only the rest are applied to it.
 *
 * `input.terrain` is {meta, height, water, base?: {height, water}} or null; `blank`
 * ({extent, cellM, heightM}) is the flat ground used when it is null.
 * Returns {field, base: TerrainField|null, notes}.
 */
export function cityGround(input,edits,blank){
 const t=input.terrain,notes=[];
 const clean=edits.map(cleanTerrainEdit);
 let start,skip=0,base=null;
 if(t?.base){
  const water=t.base.water||t.water?.base||{bodies:[],cliffs:[]};
  start=base=fieldFromDocument({...t.meta,provenance:(t.meta.provenance||[]).filter(row=>row.source!=='authored')},t.base.height,water);
 }else if(t){
  start=fieldFromDocument(t.meta,t.height,t.water);
  if(t.meta.base){
   skip=Math.min(clean.length,bakedEdits(start));
   if(bakedEdits(start)>clean.length)notes.push(note('The ground carries terrain edits the city no longer lists; open the city with its saved ground to remove them.'));
  }else base=start;
 }else start=base=blankGround(blank.extent,clean,blank);
 const todo=clean.slice(skip);
 if(!todo.length)return {field:start,base:clean.length&&base?base:null,notes};
 return {field:applyTerrainEdits(start,todo),base,notes};
}

/* A whole town's ground (cityGround). A blank town whose lake is a salt flat (saltRecipe)
   stands on drawn ground with its salt flat laid where the recipe puts its lake, so the
   town plans round dry crust it does not build on rather than a lake's shore. */
function townGround(input,edits,blank){
 const ground=cityGround(input,edits,blank);
 if(input.terrain||ground.field.water.length||ground.field.salt.length||!saltRecipe(input.recipe))return ground;
 // Laid at the town's built reach, as a city planned by districts lays its water.
 const radius=cityReach(input.recipe.settlement.population).radius;
 const half=blank.extent[2]/2,flat=siteWater(input.recipe,half,radius*.9).filter(body=>body.kind===SALT_KIND);
 // The ground under any terrain edits holds it too, so a replan from there keeps it.
 return {...ground,field:withWater(ground.field,flat),base:ground.base?withWater(ground.base,flat):null};
}

/* Squared distance (in cells) from each cell to the nearest marked one: Felzenszwalb and
   Huttenlocher's transform, a column pass then a row pass. Float64Array, Infinity with
   none marked. */
function distanceCells2(mark,cols,rows){
 const INF=1e20,out=new Float64Array(cols*rows),n=Math.max(cols,rows);
 const f=new Float64Array(n),d=new Float64Array(n),v=new Int32Array(n),z=new Float64Array(n+1);
 const pass=(len,get,set)=>{
  for(let q=0;q<len;q++)f[q]=get(q);
  let k=0;v[0]=0;z[0]=-INF;z[1]=INF;
  for(let q=1;q<len;q++){
   let sx=((f[q]+q*q)-(f[v[k]]+v[k]*v[k]))/(2*q-2*v[k]);
   while(sx<=z[k]){k--;sx=((f[q]+q*q)-(f[v[k]]+v[k]*v[k]))/(2*q-2*v[k]);}
   k++;v[k]=q;z[k]=sx;z[k+1]=INF;
  }
  k=0;
  for(let q=0;q<len;q++){while(z[k+1]<q)k++;d[q]=(q-v[k])*(q-v[k])+f[v[k]];}
  for(let q=0;q<len;q++)set(q,d[q]);
 };
 for(let c=0;c<cols;c++)pass(rows,r=>mark[r*cols+c]?0:INF,(r,value)=>{out[r*cols+c]=value;});
 for(let r=0;r<rows;r++)pass(cols,c=>out[r*cols+c],(c,value)=>{out[r*cols+c]=value;});
 for(let i=0;i<out.length;i++)if(out[i]>=INF/2)out[i]=Infinity;
 return out;
}

/* A city's field with the mountain sides of an upland place risen round its footprint
   (cartovox-settlement-terrain.js flankShape), or null for a place that is not upland:
   the distances past its edge and from its water read from grids of the field's cells, so
   a city of a million is shaped in one pass. A new field; the given one is unchanged. */
function flankField(field,recipe,footprint){
 const shape=flankShape(recipe,footprint);
 if(!shape)return null;
 const {cols,rows,cellM,origin:[ox,oy]}=field,inside=new Uint8Array(cols*rows);
 for(const ring of shape.rings){const cells=scanRing(ring,cols,rows,ox,oy,cellM);for(let i=0;i<cells.length;i++)if(cells[i])inside[i]=1;}
 const town=distanceCells2(inside,cols,rows),wet=field.waterGrid(),hasWater=field.water.length>0;
 const water=hasWater?distanceCells2(Uint8Array.from(wet,k=>k>=0?1:0),cols,rows):null;
 const height=Int16Array.from(field.height);
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const i=r*cols+c;
  // Cell centres to the nearest cell of the town or the water, less half a cell: about
  // the distance to their edge.
  const d=inside[i]?0:Math.max(0,Math.sqrt(town[i])*cellM-cellM/2);
  const rise=shape.rise(ox+(c+.5)*cellM,oy+(r+.5)*cellM,d,water?(wet[i]>=0?0:Math.max(0,Math.sqrt(water[i])*cellM-cellM/2)):null);
  if(rise)height[i]=Math.max(-32768,Math.min(32767,Math.round(height[i]+rise*10)));
 }
 return new TerrainField({cellM,cols,rows,origin:field.origin,height,water:field.water,salt:field.salt,cliffs:field.cliffs,
  keepClear:field.keepClear,townEdge:field.townEdge,
  provenance:[...field.provenance,{layer:'height',source:'model',basis:'mountain sides rising round an upland town'}]});
}

/* How far p stands from a water body's edge: 0 inside it. */
function waterReach(body,p){
 if(body.polygon){
  if(pointInRing(p,body.polygon))return 0;
  let best=Infinity;
  for(let i=0;i<body.polygon.length;i++)best=Math.min(best,distToSegment(p,body.polygon[i],body.polygon[(i+1)%body.polygon.length]));
  return best;
 }
 let best=Infinity;
 for(let i=1;i<body.centreline.length;i++)best=Math.min(best,distToSegment(p,body.centreline[i-1],body.centreline[i]));
 return Math.max(0,best-body.width_m/2);
}

/* A field with more water bodies standing on it. */
function withWater(field,extra){
 if(!extra.length)return field;
 return new TerrainField({cellM:field.cellM,cols:field.cols,rows:field.rows,origin:field.origin,height:field.height,
  water:[...field.water,...extra],salt:field.salt,cliffs:field.cliffs,provenance:field.provenance,
  keepClear:field.keepClear,townEdge:field.townEdge});
}

/* The ground in the document: the edited field's files, marked with the base when there is one. */
function groundFiles(field,base){
 const files=fieldToDocument(field);
 if(!base)return {terrain:files,terrainBase:null};
 files.meta.base='terrain/base.i16.gz';
 const under=fieldToDocument(base);
 return {terrain:files,terrainBase:{height:under.height,water:under.water}};
}

const round2=v=>Math.round(v*100)/100;
const roundPoints=points=>points.map(p=>[round2(p[0]),round2(p[1])]);

/* The water the recipe lays at its site (river, lake or coast), drawn once at the scale
   of the whole city, as frame water bodies. */
/* Whether a recipe's lake is a salt flat: its lake regime a world's seasonal salt pan
   (world/settlement_context.py), as the city builder's Water menu asks for one. */
export function saltRecipe(recipe){
 const plan=validateWaterSystem(recipe.waterSystem);
 return plan.surface==='lake'&&plan.lakeRegime===SALT_REGIME;
}

function siteWater(recipe,half,radius){
 const b=recipe.settlement,waterPlan=validateWaterSystem(recipe.waterSystem);
 const salt=saltRecipe(recipe);
 const surface=waterPlan.surface!=='none'?waterPlan.surface:(b.oceanBearing!==undefined&&!b.coastlineGeometry?.length&&!b.waterContext?'coast':'none');
 if(surface==='none')return [];
 const bearing=surface==='coast'&&waterPlan.surface!=='coast'?b.oceanBearing:waterPlan.bearingDeg;
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const site=planSite(recipe,{...waterPlan,surface,bearingDeg:bearing},{seed:recipe.seed,relief:Number.isFinite(relief)?relief:null,sheetHalf:half});
 // An island holds the city: laid at its built reach (planSite puts the shore at 0.9 of
 // the radius it is given) and a margin for its quays and streets. Laid as a coast's water
 // is, an island capital of 60,000 had ground for 49,686 and strung the rest along its
 // causeway for nine kilometres.
 const at=site?.at(site.island?radius*ISLAND_CITY_REACH:radius,'organic');
 // A braided river keeps its bars and islands (its channel is split round them).
 const bars=(at?.bars||[]).filter(bar=>!bar.lake&&bar.points?.length>=3);
 const rings=list=>list.map(bar=>bar.points.map(p=>[p[0],p[1]]));
 return (at?.bodies||[]).filter(body=>body.ring?.length>=3).map((body,i)=>{
  // A salt pan's lake is its salt flat: dry crust, not water (cartovox-city-terrain.js).
  const kind=body.kind==='coast'?'sea':body.kind==='lake'?(salt?SALT_KIND:'lake'):'river';
  const braided=kind==='river'&&bars.length?{bars:rings(bars.filter(bar=>!bar.island)),islands:rings(bars.filter(bar=>bar.island))}:{};
  for(const key of Object.keys(braided))if(!braided[key].length)delete braided[key];
  const polygon=kind===SALT_KIND?widerFlat(body.ring):body.ring.map(p=>[p[0],p[1]]);
  return {id:`site-${i+1}`,kind,polygon,source:'site',...braided,...(siteName(body)?{name:siteName(body)}:{})};
 });
}

/* How much wider than a lake's basin its salt flat lies: a pan the size of a pond read as a
   puddle of salt beside a town. */
const SALT_FLAT_SCALE=3;
/* A lake's basin widened into its salt flat, about the shore point nearest the town's
   centre, so the flat comes as near the town as the lake did and spreads away from it. */
function widerFlat(ring){
 let near=ring[0],best=Infinity;
 for(const p of ring){const d=Det.hypot(p[0],p[1]);if(d<best){best=d;near=p;}}
 return ring.map(p=>[Math.round((near[0]+(p[0]-near[0])*SALT_FLAT_SCALE)*100)/100,Math.round((near[1]+(p[1]-near[1])*SALT_FLAT_SCALE)*100)/100]);
}

/* Water narrower than this on average, and no smaller than a short reach of river, is a
   stream: its quays are set back on the bank. */
const STREAM_WIDTH_M=40,STREAM_MIN_AREA_M2=20000;
/* How much wider than the city's built reach its island is laid (siteWater). */
const ISLAND_CITY_REACH=1.45;

/* A water body as a polygon (a river line becomes its two banks). */
/* Fill the built rectangle: every buildable cell inside the footprint's bounding
   box joins it at `era`'s density, so the castrum and capital blocks reach the wall's
   corners rather than leaving four fields inside the circuit. Returns cells added. */
function fillRectFootprint(grid,foot,{eras,era}){
 const last=Math.max(0,Math.min(eras.length-1,era));
 const density=eras[last].density*grid.cell*grid.cell/10000;
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(let i=0;i<grid.n;i++){
  if(!foot.inside[i])continue;
  const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;
  x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y);
 }
 if(!(x1>=x0&&y1>=y0))return 0;
 let added=0;
 const r0=Math.max(0,Math.floor((y0-grid.origin[1])/grid.cell-.5)),r1=Math.min(grid.rows-1,Math.ceil((y1-grid.origin[1])/grid.cell-.5));
 const c0=Math.max(0,Math.floor((x0-grid.origin[0])/grid.cell-.5)),c1=Math.min(grid.cols-1,Math.ceil((x1-grid.origin[0])/grid.cell-.5));
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
  const x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;
  if(x<x0||x>x1||y<y0||y>y1)continue;
  const i=r*grid.cols+c;
  if(foot.inside[i]||!grid.buildable[i])continue;
  foot.inside[i]=1;foot.era[i]=last;foot.capacity[i]=density;added++;
 }
 if(added){
  foot.placed+=added*density;
  foot.reached=foot.placed>=foot.need*.995;
 }
 return added;
}

/* Fill a bastioned enceinte's interior: every buildable cell inside the gorges and the
   curtain lines joins the footprint at the walled era's density, so the blocks fill the
   fort up to the wall's ring street rather than leaving the corners empty. Returns cells
   added. */
function fillTraceFootprint(grid,foot,{eras,era,wall}){
 const last=Math.max(0,Math.min(eras.length-1,era));
 const density=eras[last].density*grid.cell*grid.cell/10000;
 const ring=[];
 for(const b of wall.bastions||[])if(b.inner)ring.push(b.inner[0],b.inner[1]);
 if(ring.length<3)return 0;
 let added=0;
 for(let i=0;i<grid.n;i++){
  if(foot.inside[i]||!grid.buildable[i]||grid.water[i])continue;
  const c=i%grid.cols,r=(i-c)/grid.cols;
  const x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;
  if(!pointInRing([x,y],ring))continue;
  foot.inside[i]=1;foot.era[i]=last;foot.capacity[i]=density;added++;
 }
 if(added){
  foot.placed+=added*density;
  foot.reached=foot.placed>=foot.need*.995;
 }
 return added;
}

/* An irregular cluster of poor plots beside a gate road, beyond the ditch and glacis:
   the houses that grow up outside a wall. Deterministic from the city seed; the number
   and the people in them grow with the town. */
/* A style sets its square and its landmark by the middle of the site, before the ground
   is read. Where a river runs through the middle they stood in the water, off the town:
   they move together to the nearest dry ground inside it. What the author placed stays. */
function styleMarksAshore(intent,field,inside,radius){
 const ours=row=>String(row.id||'').startsWith('style-')&&Array.isArray(row.point);
 const marks=[...(intent.plazas||[]).filter(ours).map(p=>[p.point,Math.max(p.width||0,p.height||0,20)/2]),
  ...(intent.landmarks||[]).filter(ours).map(m=>[m.point,15])];
 const around=[[0,0],[1,0],[-1,0],[0,1],[0,-1],[.7,.7],[-.7,.7],[.7,-.7],[-.7,-.7]];
 const spots=(dx,dy)=>marks.flatMap(([p,r])=>around.map(u=>[p[0]+dx+u[0]*r,p[1]+dy+u[1]*r]));
 if(!spots(0,0).some(p=>field.isWet(p)))return intent;
 for(let d=10;d<=radius*2;d+=10)for(let k=0;k<24;k++){
  const dx=Math.round(d*Det.cos(k*Math.PI/12)),dy=Math.round(d*Det.sin(k*Math.PI/12));
  if(!spots(dx,dy).every(p=>inside(p)&&!field.isWet(p)))continue;
  const move=row=>ours(row)?{...row,point:[row.point[0]+dx,row.point[1]+dy]}:row;
  return {...intent,plazas:(intent.plazas||[]).map(move),landmarks:(intent.landmarks||[]).map(move)};
 }
 return intent;
}

function planShantyClusters({field,net,specs,eras,population,citySeed,recipe}){
 if(!recipe.settlement.shantyClusters||!net.walls?.length)return [];
 const wall=[...net.walls].sort((a,b)=>{
  const span=r=>{const xs=r.map(p=>p[0]),ys=r.map(p=>p[1]);return Math.max(...xs)-Math.min(...xs)+Math.max(...ys)-Math.min(...ys);};
  return span(b.ring)-span(a.ring);
 })[0];
 if(!wall?.gates?.length)return [];
 const glacis=wall.glacis?.outer||null,moat=wall.ditch?.outer||null;
 const inside=(p,ring)=>ring?.length>=3&&pointInRing(p,ring);
 const dry=p=>!field.isWet(p);
 const clear=p=>!inside(p,wall.ring)&&!(glacis&&inside(p,glacis))&&!(moat&&inside(p,moat))&&dry(p);
 const count=Math.max(3,Math.min(6,1+Math.floor(population/8000)));
 const total=Math.max(24,Math.round(population*.03));
 const out=[];
 const gates=wall.gates;
 for(let g=0;g<Math.min(gates.length,count);g++){
  const gate=gates[g],curtain=(wall.curtains||[]).find(c=>c.id===gate.curtain);
  const outward=curtain?.outward||(()=>{const L=Det.hypot(gate.point[0],gate.point[1])||1;return [gate.point[0]/L,gate.point[1]/L];})();
  const side=[-outward[1],outward[0]];
  const seed=districtSeed(citySeed,`shanty-${g}`);
  let h=seed>>>0;const rnd=()=>{h=(Math.imul(h,1664525)+1013904223)>>>0;return h/4294967296;};
  const radius=30+rnd()*16,n=5+Math.floor(rnd()*3),turn=rnd()*Math.PI*2;
  const clearCircle=at=>clear(at)&&[0,Math.PI/2,Math.PI,Math.PI*1.5].every(a=>clear([
   at[0]+Det.cos(a)*(radius+8),at[1]+Det.sin(a)*(radius+8)]));
  let centre=null;
  for(const latSign of [1,-1]){
   for(let d=30;d<=320&&!centre;d+=6){
    for(const lat of [16,26,38,52]){
     const p=[gate.point[0]+outward[0]*d+side[0]*lat*latSign,gate.point[1]+outward[1]*d+side[1]*lat*latSign];
     if(clearCircle(p)){centre=p;break;}
    }
   }
   if(centre)break;
  }
  if(!centre)continue;
  const boundary=[];
  for(let k=0;k<n;k++){
   const a=turn+k*Math.PI*2/n+(rnd()-.5)*.14,r=radius*(.8+rnd()*.35);
   boundary.push([Math.round((centre[0]+Det.cos(a)*r)*100)/100,Math.round((centre[1]+Det.sin(a)*r)*100)/100]);
  }
  if(!boundary.every(clear))continue;
  const id=`shanty-${wall.id||'wall'}-${g+1}`;
  const people=Math.max(4,Math.round(total/count));
  specs.push({district:id,type:'slums',seed:districtSeed(citySeed,id),recipe,boundary,
   edges:boundary.map(()=>0),pattern:'organic',density:1.7,people,era:Math.max(0,eras.length-1),
   centre:[Math.round(centre[0]*100)/100,Math.round(centre[1]*100)/100],water:[],steep:[],
   plazas:[],landmarks:[],ports:[],shanty:true});
  out.push({id,boundary,centre,people});
 }
 return out;
}

/* A closed line round `ring`, pushed `offset` metres out from `centre`: a wall's moat. */
function moatRing(ring,offset,centre){
 const points=ring.length>1&&ring[0][0]===ring.at(-1)[0]&&ring[0][1]===ring.at(-1)[1]?ring.slice(0,-1):ring;
 const out=[];
 for(let i=0;i<points.length;i++){
  const a=points[(i-1+points.length)%points.length],p=points[i],b=points[(i+1)%points.length];
  const dx=b[0]-a[0],dy=b[1]-a[1],L=Det.hypot(dx,dy)||1;
  let nx=-dy/L,ny=dx/L;
  if((p[0]-centre[0])*nx+(p[1]-centre[1])*ny<0){nx=-nx;ny=-ny;}
  out.push([p[0]+nx*offset,p[1]+ny*offset]);
 }
 if(out.length)out.push([...out[0]]);
 return out;
}

function bodyRing(body){
 if(body.polygon)return body.polygon;
 const line=body.centreline,h=body.width_m/2,left=[],right=[];
 for(let i=0;i<line.length;i++){
  const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],L=Det.hypot(b[0]-a[0],b[1]-a[1])||1,n=[-(b[1]-a[1])/L,(b[0]-a[0])/L];
  left.push([line[i][0]+n[0]*h,line[i][1]+n[1]*h]);right.push([line[i][0]-n[0]*h,line[i][1]-n[1]*h]);
 }
 return [...left,...right.reverse()];
}

function segmentsCross(p,q,a,b){
 const d=(x,y,z)=>(z[0]-x[0])*(y[1]-x[1])-(z[1]-x[1])*(y[0]-x[0]);
 return d(p,q,a)*d(p,q,b)<0&&d(a,b,p)*d(a,b,q)<0;
}

/* A ring cut to a box (Sutherland-Hodgman): a district needs only the water near it. */
function clipRing(ring,[x0,y0,x1,y1]){
 let out=ring;
 for(const [axis,limit,keepAbove] of [[0,x0,true],[0,x1,false],[1,y0,true],[1,y1,false]]){
  const input=out;out=[];
  if(!input.length)break;
  const inside=p=>keepAbove?p[axis]>=limit:p[axis]<=limit;
  for(let i=0;i<input.length;i++){
   const a=input[i],b=input[(i+1)%input.length],ia=inside(a),ib=inside(b);
   if(ia)out.push(a);
   if(ia!==ib){const t=(limit-a[axis])/(b[axis]-a[axis]);out.push([a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]);}
  }
 }
 return out;
}

/**
 * The ground inside `box` a house cannot stand on unterraced: dry cells of the field
 * steeper than its slope limit, or on a cliff line (the field's buildableGrid, at the
 * field's own cells, so a slope the footprint grid smoothed over is still seen). As cell
 * outlines in frame metres, outer rings and their holes; a district's fill builds no
 * house whose middle is inside an odd number of them.
 */
export function steepRings(field,box){
 const build=field.buildableGrid(),water=field.waterGrid(),{cols,rows,cellM}=field,[ox,oy]=field.origin;
 const c0=Math.max(0,Math.floor((box[0]-ox)/cellM)),c1=Math.min(cols-1,Math.floor((box[2]-ox)/cellM));
 const r0=Math.max(0,Math.floor((box[1]-oy)/cellM)),r1=Math.min(rows-1,Math.floor((box[3]-oy)/cellM));
 if(c1<c0||r1<r0)return [];
 const member=i=>{const c=i%cols,r=(i-c)/cols;return c>=c0&&c<=c1&&r>=r0&&r<=r1&&!build[i]&&water[i]<0;};
 const cells=[];
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)if(member(r*cols+c))cells.push(r*cols+c);
 if(!cells.length)return [];
 // Holes too (level ground the steep ground rings round, a valley floor walled at both
 // ends): without them such a floor read as steep, and a canyon town's floor district
 // of 1,752 people built nothing.
 return traceLoops({cols,rows,cell:cellM,origin:field.origin},member,cells).filter(loop=>loopArea(loop)!==0).map(roundPoints);
}

/* Springs stand at least this far apart, as a town's (cartovox-city-fill.js). */
const SPRING_APART_M=140;

/* Where a city's `count` springs rise, read from its ground as a town's are: at the foot
   of a slope (the ground climbs behind, level here), else at the water's edge, else in a
   hollow; a couple of hundred points sampled in each district, the best first, kept
   SPRING_APART_M apart (then half that). On level, dry ground they rise nearest the
   city's middle. Returns frame points inside the districts. */
function citySprings(field,districts,count){
 if(!(count>0))return [];
 const dirs=Array.from({length:8},(_,k)=>[Det.cos(k*Math.PI/4),Det.sin(k*Math.PI/4)]);
 const scored=[];
 for(const spec of districts){
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of spec.boundary){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
  const step=Math.max(10,Math.sqrt((x1-x0)*(y1-y0)/200));
  for(let x=x0+step/2;x<x1;x+=step)for(let y=y0+step/2;y<y1;y+=step){
   const p=[x,y];
   if(!pointInRing(p,spec.boundary)||field.isWet(p))continue;
   const h=field.heightAt(p);
   let climb=0,local=0,water=false,lower=0;
   for(const d of dirs){
    climb=Math.max(climb,(field.heightAt([x+d[0]*25,y+d[1]*25])-h)/25);
    local=Math.max(local,Math.abs(field.heightAt([x+d[0]*5,y+d[1]*5])-h)/5);
    if(field.isWet([x+d[0]*10,y+d[1]*10]))water=true;
    lower+=field.heightAt([x+d[0]*40,y+d[1]*40])-h;
   }
   const foot=climb>=.08&&local<=climb*.5;
   const score=foot?1+climb:water?1:lower>0?.01+Math.min(.5,lower/400):.001/(1+Det.hypot(x,y)/200);
   scored.push({at:[round2(x),round2(y)],score});
  }
 }
 scored.sort((a,b)=>b.score-a.score||a.at[0]-b.at[0]||a.at[1]-b.at[1]);
 const out=[];
 for(const gap of [SPRING_APART_M,SPRING_APART_M/2])for(const c of scored){
  if(out.length>=count)break;
  if(!out.some(q=>Det.hypot(q[0]-c.at[0],q[1]-c.at[1])<gap))out.push(c.at);
 }
 return out;
}

/* The districts of a port whose waterfront is quays: the docks and the warehouses, and
   the old town, the markets, the works and the civic quarter where they meet the water. */
const QUAYED=new Set(['docks','warehouse','old-town','market','industry','civic']);

/* The sides of a district's outline (indices into `boundary`) that front water a boat can
   come to: dry where the side runs, the water within a quay's width beyond it, and beside
   a shore of B's quay or beach runs (`quayable`, quayCells). The district's fill lays its
   quay street along them (cartovox-city-fill.js), as along the water inside it. */
function quayFront(field,grid,quayable,boundary){
 const out=[];
 for(let k=0;k<boundary.length;k++){
  const a=boundary[k],b=boundary[(k+1)%boundary.length],l=Det.hypot(b[0]-a[0],b[1]-a[1]);
  if(l<2)continue;
  const m=[(a[0]+b[0])/2,(a[1]+b[1])/2],i=cellOf(grid,m);
  if(i<0||!quayable[i]||field.isWet(m))continue;
  // Outward: the side of the outline the district is not on.
  let n=[(b[1]-a[1])/l,-(b[0]-a[0])/l];
  if(pointInRing([m[0]+n[0],m[1]+n[1]],boundary))n=[-n[0],-n[1]];
  if([4,8].some(d=>field.isWet([m[0]+n[0]*d,m[1]+n[1]*d])))out.push(k);
 }
 return out;
}

/* Footprint grid cells beside a shore a boat can come to (B's quay and beach runs), so
   docks follow the quays and not the cliffs or the marsh. */
function quayCells(field,grid){
 const out=new Uint8Array(grid.n);
 for(const seg of shoreSegments(field)){
  if(seg.cls!=='quay'&&seg.cls!=='beach')continue;
  for(const p of seg.points){
   const i=cellOf(grid,p);
   if(i<0)continue;
   const c=i%grid.cols,r=(i-c)/grid.cols;
   for(let dy=-2;dy<=2;dy++)for(let dx=-2;dx<=2;dx++){
    const cc=c+dx,rr=r+dy;
    if(cc>=0&&rr>=0&&cc<grid.cols&&rr<grid.rows)out[rr*grid.cols+cc]=1;
   }
  }
 }
 return out;
}

/* How deep behind a harbour's quays its warehouses stand, in metres. */
const WAREHOUSE_ROW_M=110;

/* A harbour's basin, half as wide along its shore as `span` metres: a few hundred metres
   for a great port, about a hundred for a small one. A port or a capital builds a larger
   one than a town that merely has the sea beside it. */
function harbourSpan(population,port){
 const span=40+.5*Math.sqrt(Math.max(0,population));
 return Math.round(Math.max(70,Math.min(360,port?span:span*.7)));
}

/* The water's edge across `n` from `p`: the last dry point before the water, looked for
   from `back` metres inland to `out` metres out; null where the line meets no shore. */
function waterline(field,p,n,back,out){
 let dry=null;
 for(let e=-back;e<=out;e+=2){
  const q=[p[0]+n[0]*e,p[1]+n[1]*e];
  if(field.isWet(q))return dry;
  dry=q;
 }
 return null;
}

/* The share of `steps` points along a polyline that stand in the water. */
function wetShare(field,pts,steps=10){
 let wet=0,total=0;
 for(let k=1;k<pts.length;k++)for(let j=1;j<=steps;j++){
  const a=pts[k-1],b=pts[k],f=j/steps;
  total++;
  if(field.isWet([a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f]))wet++;
 }
 return total?wet/total:0;
}

/*
 * A harbour's works: two moles from the shore either side of its basin, out into the
 * water and in towards each other, kept only where they stand in the water; a quay
 * along the basin's shore between them; stone piers out from that quay into the basin,
 * one for about every 12,000 people (two at least, eight at most); and a lighthouse on
 * the head of the longer mole. Before, a capital of 80,000 had two moles 90 m out from
 * its shore, no quay along its basin and nothing to light its mouth.
 */
function harbourWorks(field,site,population,port){
 const n=[Det.cos(site.heading_rad),Det.sin(site.heading_rad)],t=[-n[1],n[0]];
 const span=harbourSpan(population,port),reach=span*1.3,width=Math.round(Math.max(6,Math.min(14,span/14)));
 const at=(u,v)=>[round2(site.shore[0]+t[0]*u+n[0]*v),round2(site.shore[1]+t[1]*u+n[1]*v)];
 const moles=[];
 for(const side of [1,-1]){
  // From the water's edge, not across the street along the shore behind it.
  const edge=waterline(field,at(span*side,0),n,40,reach*.5),root=edge?[round2(edge[0]),round2(edge[1])]:at(span*side,0);
  const pts=[root,at(span*side,reach*.65),at(span*.3*side,reach)];
  if(wetShare(field,pts)>=.65)moles.push(pts);
 }
 // The quay: the water's edge between the moles' roots, every 8 m along the shore,
 // eased over its neighbours so a wall built straight does not step with the grid.
 const edges=[];
 for(let u=-span;u<=span;u+=8){
  const edge=waterline(field,at(u,0),n,40,reach*.6);
  if(edge)edges.push(edge);
 }
 // It breaks where the shore does: across a river's mouth (its middle in the water, or
 // the edge stepping up the river), so no quay runs over the river it lets out.
 const runs=[[]];
 edges.forEach((p,k)=>{
  const q=edges[k-1];
  if(q&&(Det.hypot(p[0]-q[0],p[1]-q[1])>14||field.isWet([(p[0]+q[0])/2,(p[1]+q[1])/2])))runs.push([]);
  runs.at(-1).push(p);
 });
 const quays=runs.filter(run=>run.length>=2).map(run=>run.map((p,k)=>{
  const a=run[Math.max(0,k-1)],b=run[Math.min(run.length-1,k+1)];
  return [round2((a[0]+2*p[0]+b[0])/4),round2((a[1]+2*p[1]+b[1])/4)];
 }));
 // Piers out from the quay into the basin, evenly along its middle three quarters, as
 // far out as a third of the basin's depth and clear of the moles.
 const piers=[],want=Math.max(2,Math.min(8,Math.round(population/12000)));
 for(let k=0;k<want;k++){
  const u=span*.75*(want>1?-1+2*k/(want-1):0),edge=waterline(field,at(u,0),n,40,reach*.6);
  if(!edge)continue;
  const tip=[edge[0]+n[0]*reach*.32,edge[1]+n[1]*reach*.32],pts=[[round2(edge[0]),round2(edge[1])],[round2(tip[0]),round2(tip[1])]];
  if(wetShare(field,[[edge[0]+n[0]*4,edge[1]+n[1]*4],tip])<.9)continue;
  if(moles.some(m=>m.some((q,j)=>j>0&&(segmentsCross(pts[0],pts[1],m[j-1],q)||distToSegment(tip,m[j-1],q)<width*2))))continue;
  piers.push(pts);
 }
 // The lighthouse on the head of the longer mole, where a ship coming in sees it first.
 const lengthOf=m=>m.reduce((sum,q,j)=>j?sum+Det.hypot(q[0]-m[j-1][0],q[1]-m[j-1][1]):0,0);
 const longest=moles.reduce((best,m)=>!best||lengthOf(m)>lengthOf(best)?m:best,null);
 return {span,mole_m:width,moles,...(quays.length?{quays}:{}),piers,...(longest?{light:longest.at(-1)}:{})};
}

/**
 * The city's harbours: B's sheltered harbour sites (bay heads, the lee of headlands)
 * whose shore the footprint reaches, best first, one for every 400,000 people and at
 * least one, each with its works (harbourWorks). [{id, point (the basin), shore,
 * heading_rad, shelter, body, span, mole_m, moles, quays, piers, light}], the shape the
 * painter reads; moles, quays and piers are lists of polylines.
 */
/* How often harbour sites are read along the shore again (metres), how much more
   sheltered (0 to 1) a site so found must be, and how far apart harbours stand. */
const HARBOUR_STEP_M=120,HARBOUR_SPACING_M=600,HARBOUR_BETTER=.025;

function planHarbours(field,grid,foot,population,port=false){
 if(!field.water.some(b=>b.kind==='sea'||b.kind==='lake'))return [];
 // Within a few cells of the built ground, and at least 60 m: a river's mouth, where a
 // port's harbour lies, is the river's width from either bank.
 const k=Math.max(3,Math.ceil(60/grid.cell));
 const near=p=>{
  const i=cellOf(grid,p);
  if(i<0)return false;
  const c=i%grid.cols,r=(i-c)/grid.cols;
  for(let dy=-k;dy<=k;dy++)for(let dx=-k;dx<=k;dx++){
   const cc=c+dx,rr=r+dy;
   if(cc>=0&&rr>=0&&cc<grid.cols&&rr<grid.rows&&foot.inside[rr*grid.cols+cc])return true;
  }
  return false;
 };
 const want=Math.min(3,1+Math.floor(population/400000));
 // Every site along the shore, the most sheltered first, then those by the town: on a
 // long coast the forty most sheltered were all kilometres off, and a port of 9,000 at a
 // river's mouth had no harbour.
 // The shore read again every HARBOUR_STEP_M, not only 600 m apart: along a fjord's head
 // the one site read there stood at the corner where the drawn shore turned, at the town's
 // far edge, and the head's own middle, clearly the more sheltered, was never weighed. A
 // site found so is taken only when it is clearly better (HARBOUR_BETTER); on an open
 // coast every reading ties and the harbour stays where it was. Harbours stand
 // HARBOUR_SPACING_M apart.
 const coarse=harbourSites(field,{count:400}).filter(site=>near(site.shore));
 const fine=harbourSites(field,{count:400,spacing:HARBOUR_STEP_M}).filter(site=>near(site.shore));
 const better=fine.length>0&&(!coarse.length||fine[0].shelter>=coarse[0].shelter+HARBOUR_BETTER);
 const sites=[];
 for(const site of better?[fine[0],...coarse]:coarse){
  if(sites.length>=want)break;
  if(!sites.some(s=>Det.hypot(s.water[0]-site.water[0],s.water[1]-site.water[1])<HARBOUR_SPACING_M))sites.push(site);
 }
 return sites.map((site,k)=>({id:`harbour-${k+1}`,point:[round2(site.water[0]),round2(site.water[1])],shore:[round2(site.shore[0]),round2(site.shore[1])],
  heading_rad:Math.round(site.heading_rad*1000)/1000,shelter:site.shelter,body:site.body,...harbourWorks(field,site,population,port)}));
}

/* A port's harbour quarter: B's most sheltered harbour site within reach of the town,
   a centre the city grows from as well as its market, starting a little later. */
function harbourCentre(field,recipe,radius){
 if(!recipe.settlement.port||!field.water.some(b=>b.kind==='sea'||b.kind==='lake'))return null;
 const reach=radius*1.6+600;
 const sites=harbourSites(field,{count:8}).map(site=>({site,d:Det.hypot(site.shore[0],site.shore[1])})).filter(s=>s.d<=reach);
 if(!sites.length)return null;
 sites.sort((p,q)=>p.d/(.5+p.site.shelter)-q.d/(.5+q.site.shelter)||p.d-q.d);
 const {site,d}=sites[0];
 return {point:site.shore,start:d*.4,kind:'harbour'};
}

/**
 * A town whose high road comes in over its river from the far bank has a bridgehead
 * there: a centre on that bank (`start`, its head start, as a satellite's) where the
 * road lands, so the town grows on both banks with a bridge between them. One for each
 * of the recipe's road bearings that crosses a river or canal no wider than a bridge
 * spans within the town's reach. A twin town of 9,000 whose road from the south crossed
 * a 90 m river stood wholly on the north bank: no bridge, the south road dropped.
 */
function bridgeheadCentres(field,recipe,radius,population){
 const span=bridgeSpan(population),out=[];
 for(const r of Array.isArray(recipe.settlement.roadBearings)?recipe.settlement.roadBearings:[]){
  const b=typeof r==='number'?r:Number(r?.bearing_deg);
  if(!Number.isFinite(b)||r?.kind==='sea'||r?.route_type==='railway')continue;
  const u=[Det.sin(b*Math.PI/180),-Det.cos(b*Math.PI/180)];
  if(field.waterAt([0,0]))break;
  let wetFrom=null;
  for(let d=10;d<=radius+span;d+=5){
   const body=field.waterAt([u[0]*d,u[1]*d]);
   if(body&&(body.kind==='river'||body.kind==='canal')){wetFrom??=d;continue;}
   if(body)break;
   if(wetFrom!==null){
    if(d-wetFrom<=span&&wetFrom<=radius*.8){
     const at=d+40;
     if(!out.some(c=>Det.hypot(c.point[0]-u[0]*at,c.point[1]-u[1]*at)<radius*.5))out.push({point:[u[0]*at,u[1]*at],start:at*.6,kind:'bridgehead'});
    }
    break;
   }
  }
 }
 return out;
}

/** The height of blank ground, in metres above the sea. */
const BLANK_GROUND_M=4;

/* Satellite villages a large city grew round: bearing and distance from its seed. */
function satellitesFor(population,seed,radius){
 if(population<200000)return [];
 const count=Math.min(4,1+Math.floor(population/400000)),out=[];
 for(let k=0;k<count;k++){
  const bearing=(hash32(`${seed}:satellite:${k}`)%360+k*360/count)%360,d=radius*(.55+(hash32(`${seed}:satellite-d:${k}`)%200)/1000);
  out.push([Det.sin(bearing*Math.PI/180)*d,-Det.cos(bearing*Math.PI/180)*d]);
 }
 return out;
}

/* How the town grew (cartovox-city-growth-sim.js), as the plan keeps it: its nucleus,
   its stages ({id, name, era id, cells}) and, on the footprint's grid, the stage of every
   cell. A cell the footprint gained or kept after the growth (a replan's pinned ground,
   a walled rectangle's corners) is its era's last stage. */
function growthLayout(foot,grid,eras,nucleus,planned){
 const stages=foot.stages,stage=new Int8Array(grid.n).fill(-1);
 const lastOf=eras.map((e,k)=>stages.reduce((s,st,j)=>st.era===k?j:s,-1));
 const cells=stages.map(()=>0);
 for(let i=0;i<grid.n;i++){
  if(!foot.inside[i])continue;
  const k=foot.era[i],s=foot.stage[i]>=0&&stages[foot.stage[i]].era===k?foot.stage[i]:lastOf[k];
  stage[i]=s;if(s>=0)cells[s]++;
 }
 return {nucleus:{kind:nucleus.kind,point:roundPoints([nucleus.point])[0],why:nucleus.why},planned,
  grid:{cell_m:grid.cell,cols:grid.cols,rows:grid.rows,origin:[...grid.origin]},
  stages:stages.map((st,s)=>({id:st.id,name:st.name,era:eras[st.era].id,cells:cells[s]})),
  cells:encodeCells({inside:foot.inside,era:stage},grid.n)};
}

/* The footprint a replan keeps (`state.footprint_cells`, the plan's own), when it was
   laid on this grid with these eras; null otherwise. */
function keptCells(state,grid,eras){
 const kept=state?.footprint_cells,g=kept?.grid;
 if(!g||g.cell_m!==grid.cell||g.cols!==grid.cols||g.rows!==grid.rows||g.origin?.[0]!==grid.origin[0]||g.origin?.[1]!==grid.origin[1])return null;
 if(!Array.isArray(kept.eras)||kept.eras.join('|')!==eras.map(e=>e.id).join('|'))return null;
 const era=decodeCells(kept.cells,grid.n);
 return era?{era,relief:Array.isArray(kept.relief)?kept.relief:null}:null;
}

/**
 * How far a city of `population` reaches on its eras (`intent.eras`): the radius its
 * built ground would have on open land, and half the side of the sheet it first grows
 * on. A world city asked to grow has its site read at least this wide (city-builder.js).
 */
export function cityReach(population,intent=null,targetAreaKm2=null){
 if(targetAreaKm2>0){
  const radius=Math.min(20000,1000*Math.sqrt(targetAreaKm2/Math.PI));
  return {radius,half:Math.min(20000,Math.max(1500,radius*1.9))};
 }
 const eras=resolveEras(intent?.eras,population);
 const builtHa=eras.reduce((sum,era)=>sum+era.share*population/era.density,0)/MEAN_TYPE_PEOPLE;
 const radius=Math.sqrt(builtHa*10000/Math.PI);
 return {radius,half:Math.max(1500,radius*1.9)};
}

/**
 * Plan a city: which districts to fill and with what.
 *
 * A town of up to WHOLE_TOWN_MAX people with nothing drawn is one district, `d1`, the
 * whole town, filled with the city seed so it is the town Settlement Studio plans.
 * Anything larger, or any city the author has drawn structure on, is planned by
 * districts: the footprint grows from the centre over the ground
 * (cartovox-city-footprint.js), the arterials and walls are laid on it
 * (cartovox-city-arterials.js), and their faces are the districts
 * (cartovox-city-districts.js), each a fill spec with its own outline, pattern, density,
 * ports and people. One more spec, `arterials`, carries the network itself.
 * Returns {input, intent, districts: [fill spec], terrain?, layout?}: `terrain` is the
 * field in document form (with the site's water) and `layout` the city-wide plan.
 */
export function planCity(raw){
 const validated=validateCityInput(raw);
 const drawnIntent=validated.intent?{...emptyIntent(),...validated.intent}:emptyIntent();
 const styled=initialLayout(applyCityStyle(validated,drawnIntent));
 const input=styled.input;
 let intent=styled.intent;
 const chosenStyle=cityStyleOf(input.recipe);
 const edits=intent.terrainEdits||[];
 const population=input.recipe.settlement.population;
 // Owner decision D4: 10 m cells, 5 m for a city under 50,000 people.
 // Blank ground stands a few metres above the sea: level with it, every shore of a blank
 // coastal city read as marsh, so a port had no quay, no harbour and no docks.
 const blankCell=population<50000?5:10,blankHeight=input.recipe.settlement.elevation??BLANK_GROUND_M;
 const blueprint=!input.state?.districts&&(input.recipe.settlement.layoutOptions||input.recipe.settlement.targetAreaKm2>0||
  intent.eras.length||intent.plazas.length||intent.landmarks.length||intent.arterials.length||
  intent.walls.length||intent.districts.some(d=>d.polygon));
 let whole=!usesDistricts(input)&&!blueprint;
 // The whole town is filled with the city seed, or the seed it was last regenerated with.
 const townSeed=Number.isInteger(intent.districts.find(d=>d.id==='d1')?.seed)?intent.districts.find(d=>d.id==='d1').seed>>>0:input.recipe.seed>>>0;
 if(whole){
  const spec={district:'d1',type:'town',seed:townSeed,recipe:input.recipe,boundary:null,pattern:input.recipe.layout||'auto',density:1,ports:[]};
  if(!input.terrain&&!edits.length&&!saltRecipe(input.recipe))return {input,intent,districts:[spec]};
  // A town on real or drawn ground: the town planner reads the field's heights, keeps
  // off the field's water rather than laying its own river or shore, and builds a
  // hilltop plan only on a summit (§6B.3).
  const r0=firstRadius(input.recipe),half=Math.max(1500,r0*4);
  const {field,base,notes}=townGround(input,edits,{extent:[-half,-half,2*half,2*half],cellM:blankCell,heightM:blankHeight});
  // The town planner grows from its centre; where the site's water runs over the
  // centre itself (a world river through the town's own cell), the town is planned by
  // districts instead, which grow from the nearest dry ground and bridge the water. So
  // is a town a river or canal runs past near its market: the town planner
  // reads that water as a lake it cannot bridge, kept the scrap of plan on the market's
  // side and fell to a few hundred people (a river drawn 60 m from the market planned
  // 1,176 to 2,480 of 5,000 people on three seeds in seventeen).
  whole=![[0,0],[25,0],[-25,0],[0,25],[0,-25]].some(p=>field.isWet(p))&&
   !field.water.some(body=>(body.kind==='river'||body.kind==='canal')&&waterReach(body,[0,0])<.75*r0);
 }
 if(whole){
  const spec={district:'d1',type:'town',seed:townSeed,recipe:input.recipe,boundary:null,pattern:input.recipe.layout||'auto',density:1,ports:[]};
  const r0=firstRadius(input.recipe),half=Math.max(1500,r0*4);
  const {field,base,notes}=townGround(input,edits,{extent:[-half,-half,2*half,2*half],cellM:blankCell,heightM:blankHeight});
  const files=groundFiles(field,base);
  if(field.water.length||field.salt.length)spec.recipe=siteRecipe(input.recipe,field);
  spec.ground=files.terrain;
  spec.ground_hash=bytesHash(files.terrain.height,Number.parseInt(bytesHash(new TextEncoder().encode(JSON.stringify(files.terrain.water))),16));
  spec.site_form=siteForm(field,[0,0],{radius:Math.max(150,r0)}).form;
  return {input,intent,districts:[spec],terrain:files.terrain,terrainBase:files.terrainBase,notes};
 }
 const started=Date.now();
 const recipe=input.recipe,citySeed=recipe.seed>>>0;
 const eras=resolveEras(intent.eras,population);
 const targetArea=recipe.settlement.targetAreaKm2;
 const reach=cityReach(population,intent,targetArea);
 const {radius}=reach;
 // Preserve the difference between each era's core and outskirts. Scaling all
 // capacities together makes growth spend the requested ground across them.
 let groundPerLot=1;
 if(targetArea){
  const usualHa=eras.reduce((sum,era)=>sum+era.share*population/era.density,0)/MEAN_TYPE_PEOPLE;
  // The site itself is at most 40 km across. A sub-cell target can take one cell.
  groundPerLot=Math.max(.0001,Math.min(1600,targetArea))*100/usualHa;
  for(const era of eras)era.density/=groundPerLot;
 }
 const given=input.terrain?cityGround(input,edits,null):null;
 const authored=(recipe.settlement.coastlineGeometry||[]).map((polygon,i)=>({id:`authored-${i+1}`,kind:'lake',source:'authored',
  polygon:polygon.map(p=>Array.isArray(p)?[p[0],p[1]]:[p.x,p.y])}));
 let ground=given;
 const fieldFor=half=>{
  if(!given)ground=cityGround(input,edits,{extent:[-half,-half,2*half,2*half],cellM:targetArea?Math.max(blankCell,Math.ceil(2*half/2048)):blankCell,heightM:blankHeight});
  const known=new Set(ground.field.water.map(w=>w.id));
  // The recipe lays its own river, lake or shore only on ground that has no water: on a
  // world's site or drawn ground the water is the field's (B's siteRecipe rule).
  const extra=[...(ground.field.water.length||ground.field.salt.length?[]:siteWater(recipe,half,radius*.9)),...authored].filter(w=>!known.has(w.id));
  return withWater(ground.field,extra);
 };
 const satellites=satellitesFor(population,citySeed,radius);
 const baseCentres=[{point:[0,0],start:0},...satellites.map(p=>({point:p,start:Det.hypot(p[0],p[1])*.55}))];
 let centres=baseCentres;
 let half=reach.half,field,grid,foot,links=[],nucleus=null;
 // A city the ground hems in (a spit, a delta) grows further than a round one; a
 // blank city's sheet widens until the footprint fits.
 for(let attempt=0;attempt<4;attempt++){
  field=fieldFor(half);
  grid=siteGrid(field);
  // Causeways across a lake too wide for a bridge: B's crossings, offered to the growth.
  links=field.water.some(b=>b.kind==='lake')?causewayLinks(grid,bridgeSites(field,{maxSpan:CAUSEWAY_MAX_M,kinds:['lake'],spacing:300}),bridgeSpan(population)):[];
  const port=harbourCentre(field,recipe,radius),heads=bridgeheadCentres(field,recipe,radius,population);
  centres=[...baseCentres,...(port?[port]:[]),...heads];
  // The town grows era by era from where it began (cartovox-city-growth-sim.js).
  nucleus=chooseNucleus({recipe,field,grid,harbour:port,bridgeheads:heads});
  foot=growEras(grid,{nucleus,centres,
   population,eras,gross:1/MEAN_TYPE_PEOPLE,links,seed:citySeed,recipe,planned:plannedTown(recipe)});
  if(foot.reached||given||half>=20000)break;
  half=Math.min(20000,half*1.6);
 }
 joinCentres(grid,foot,centres,{population,links,eras});
 const diagnostics=[];
 if(chosenStyle?.note)diagnostics.push(note(chosenStyle.note));
 if(!foot.reached)diagnostics.push(note('The ground ran out: the land within reach holds about {placed} of {people} people.',{placed:Math.round(foot.placed*MEAN_TYPE_PEOPLE).toLocaleString('en'),people:population.toLocaleString('en')}));
 // A replan stands where the city already stands. Only inside the boxes of the terrain
 // edits that changed (state.reground) does the footprint give up ground the edit made
 // unbuildable and take as much again next to it; everywhere else it is the footprint
 // the city was first planned on, so an edit in one place leaves the rest of the city
 // byte for byte as it was.
 const kept=keptCells(input.state,grid,eras);
 const reground=(Array.isArray(input.state?.reground)?input.state.reground:[]).filter(b=>Array.isArray(b)&&b.length===4);
 if(kept)pinFootprint(grid,foot,kept.era,{boxes:reground,eras});
 // A rectangular style's town is its walled rectangle: square off the grown
 // footprint to the built rectangle's bounding box, filling every buildable
 // cell (the corners included) at the walled era's density. The wall planner
 // then traces the same rectangle round it.
 const rectWall=intent.walls?.find(wall=>wall.circuit==='rect');
 if(rectWall)fillRectFootprint(grid,foot,{eras,era:Math.max(0,eras.findIndex(row=>row.id===rectWall.era))});
 if(!kept)intent=styleMarksAshore(intent,field,p=>{const i=cellOf(grid,p);return i>=0&&foot.inside[i]===1;},radius);
 const harbours=planHarbours(field,grid,foot,population,!!(recipe.settlement.port||recipe.settlement.capital));
 // A replan keeps the high roads the city has, re-routing only those the changed edits reach.
 const roads=kept&&Array.isArray(input.state?.roads?.lines)?{lines:input.state.roads.lines,nodes:input.state.roads.nodes,boxes:reground}:null;
 // The crossings a river city may bridge again past its first bridge (planArterials):
 // over its main river, the widest river or canal within the city's reach, so a stream
 // or a notch in a bank never takes a bridge a city on both banks of its river needs.
 const mainRiver=population>=MORE_BRIDGES_FROM?field.water.filter(b=>riverWidth(b)>0&&waterReach(b,[0,0])<=radius)
  .sort((p,q)=>riverWidth(q)-riverWidth(p))[0]:null;
 const crossings=mainRiver?bridgeSites(field,{maxSpan:bridgeSpan(population),kinds:['river','canal'],bodies:[mainRiver.id],spacing:60}):[];
 const net=planArterials(grid,foot,{centre:[0,0],satellites,population,eras,recipe,intent,planned:!!input.state?.districts,harbour:harbours[0]?.shore??null,links,keep:roads,crossings});
 // A bastioned enceinte's interior is the ground up to its gorges and curtains: fill
 // the corners inside them so the fort is a town, not a walled field.
 const traceWall=(net.walls||[]).find(w=>w.trace==='bastioned');
 if(traceWall){
  const era=Math.max(0,eras.findIndex(row=>row.id===traceWall.era));
  fillTraceFootprint(grid,foot,{eras,era,wall:traceWall});
 }
 // The wall's ditch. A wet one is water the city's field holds (so the sheet, quays
 // and country roads read it), a dry one is the ditch the walls' art ticks; the plan
 // carries the line and kind either way. The style asks for it; a city without a
 // style has no moat key at all.
 let moat=null;
 const moatKind=recipe.settlement.wallMoat;
 if((moatKind==='wet'||moatKind==='dry')&&net.walls.length){
  const star=net.walls.find(w=>w.trace==='bastioned');
  const width=star?Math.round(Number(star.ditch?.width_m)||0)||16:moatKind==='wet'?16:10;
  const line=roundPoints(star?offsetOutline(star.ring,width/2):moatRing(net.walls[0].ring,width/2+3,[0,0]));
  moat={kind:moatKind,width_m:width,line,...(star?{scarp:net.walls[0].ring,counterscarp:star.ditch?.outer||[]}:{})};
  if(moatKind==='wet')field=withWater(field,[{id:'moat',kind:'canal',source:'style',centreline:line,width_m:width}]);
 }
 const quayable=quayCells(field,grid);
 const parts=planDistricts(grid,foot,net,{eras,population,intent,centre:[0,0],satellites,field,recipe,quay:quayable,relief:kept?.relief,groundPerLot});
 const rawPeople=parts.districts.reduce((sum,d)=>sum+d.raw,0)||1;
 // People per unit of capacity: set when the city is first planned, then kept, so a
 // district redrawn later neither takes people from the others nor gives them any.
 const scale=Number.isFinite(input.state?.people_scale)&&input.state.people_scale>0?input.state.people_scale:population/rawPeople;
 // The people the first plan moved into a district from one with no room for them
 // (cartovox-city.js moveShortfall), kept by a replan.
 const extras=isObject(input.state?.people_extra)?input.state.people_extra:{};
 const extraOf=id=>Number.isInteger(extras[id])&&extras[id]>0?extras[id]:0;
 if(kept&&reground.length&&Number.isFinite(input.state?.people)){
  // The people an edit's ground no longer holds (it took homes, or redrew a district as
  // one that houses fewer) move into the districts the edit reached, up to as many
  // again as each holds; any left over are reported. The rest of the city is untouched.
  // state.people sums the districts' rounded people, so the plan's are rounded too: one
  // person of rounding is not a home the edit took.
  let short=input.state.people-parts.districts.reduce((sum,d)=>sum+Math.round(d.raw*scale)+extraOf(d.id),0);
  if(short>=1){
   const inBoxes=i=>{const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;return reground.some(b=>x>=b[0]&&x<=b[2]&&y>=b[1]&&y<=b[3]);};
   const reached=parts.districts.filter(d=>d.raw>0&&d.cells.some(inBoxes));
   const room=reached.reduce((sum,d)=>sum+d.raw*scale,0),share=room>0?Math.min(1,short/room):0;
   for(const d of reached)d.raw*=1+share;
   short-=room*share;
   if(short>=1)diagnostics.push(note('The ground you changed took homes for about {people} people that the districts round it had no room for.',{people:Math.round(short).toLocaleString('en')}));
  }
 }
 const waterRings=field.water.map(bodyRing);
 // Streams and narrow rivers, judged whole before a district's box cuts them: their
 // quays stand on the bank (cartovox-city-fill.js), not over the water.
 const narrow=waterRings.map(ring=>{
  let twice=0,length=0;
  for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length];twice+=a[0]*b[1]-b[0]*a[1];length+=Det.hypot(b[0]-a[0],b[1]-a[1]);}
  const area=Math.abs(twice)/2;
  return area>=STREAM_MIN_AREA_M2&&length>0&&2*area/length<STREAM_WIDTH_M;
 });
 const waterBoxes=waterRings.map(ring=>{let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}return [x0,y0,x1,y1];});
 const specs=parts.districts.map(d=>{
  const boundary=roundPoints(d.boundary),quays=QUAYED.has(d.type)?quayFront(field,grid,quayable,boundary):[];
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of d.boundary){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
  const near=[];
  waterRings.forEach((ring,i)=>{
   const b=waterBoxes[i];
   if(!(b[0]<=x1+50&&b[2]>=x0-50&&b[1]<=y1+50&&b[3]>=y0-50))return;
   const clipped=clipRing(ring,[x0-60,y0-60,x1+60,y1+60]);
   if(clipped.length>=3)near.push({ring:roundPoints(clipped),stream:narrow[i]});
  });
  const water=near.map(w=>w.ring),streams=near.flatMap((w,k)=>w.stream?[k]:[]);
  // The harbour whose quays the district reaches: its blocks behind them are warehouses.
  const harbour=harbours.find(h=>h.shore[0]>=x0-h.span-WAREHOUSE_ROW_M&&h.shore[0]<=x1+h.span+WAREHOUSE_ROW_M&&h.shore[1]>=y0-h.span-WAREHOUSE_ROW_M&&h.shore[1]<=y1+h.span+WAREHOUSE_ROW_M);
  const g=[field.heightAt([d.centroid[0]+20,d.centroid[1]])-field.heightAt([d.centroid[0]-20,d.centroid[1]]),field.heightAt([d.centroid[0],d.centroid[1]+20])-field.heightAt([d.centroid[0],d.centroid[1]-20])];
  return {district:d.id,type:d.type,seed:d.seed??districtSeed(citySeed,d.id),recipe,boundary,edges:d.edges,...(targetArea?{groundPerLot}:{}),
   pattern:d.pattern,density:d.density,ports:d.ports.map(p=>({id:p.id,point:[round2(p.point[0]),round2(p.point[1])],dir:[round2(p.dir[0]*1000)/1000,round2(p.dir[1]*1000)/1000]})),
   people:Math.round(d.raw*scale)+extraOf(d.id),...(extraOf(d.id)?{people_extra:extraOf(d.id)}:{}),era:d.era,centre:[round2(d.centroid[0]),round2(d.centroid[1])],
   uphill:Det.hypot(g[0],g[1])>.4?round2(Det.atan2(g[1],g[0])):null,water,...(streams.length?{streams}:{}),...(quays.length?{quays}:{}),
   ...(harbour?{harbour:{shore:harbour.shore,heading_rad:harbour.heading_rad,span:harbour.span,depth_m:WAREHOUSE_ROW_M}}:{}),
   steep:steepRings(field,[x0-20,y0-20,x1+20,y1+20]),
   plazas:d.plazas,landmarks:d.landmarks,...(d.place?{place:d.place}:{}),...(d.name?{name:d.name}:{})};
 });
 // The city's wells (waterSystem.wellCount) shared by people, largest remainder first, so
 // the districts draw as many as the recipe asks (each rounding its own share lost some).
 // A replan's districts the changed ground does not reach keep the wells they had
 // (state.wells), so an edit in one place moves no well across the town; the districts it
 // reaches share the rest.
 const wellCount=validateWaterSystem(recipe.waterSystem).wellCount;
 if(wellCount>0){
  const before=kept&&reground.length&&isObject(input.state?.wells)?input.state.wells:null;
  const touches=d=>d.cells.some(i=>{const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;return reground.some(b=>x>=b[0]&&x<=b[2]&&y>=b[1]&&y<=b[3]);});
  const fixed=specs.map((x,k)=>before&&Number.isInteger(before[x.district])&&!touches(parts.districts[k])?before[x.district]:null);
  const free=specs.map((x,k)=>k).filter(k=>fixed[k]===null);
  const share=Math.max(0,wellCount-fixed.reduce((sum,w)=>sum+(w||0),0)),people=free.reduce((sum,k)=>sum+(specs[k].people||0),0);
  const exact=free.map(k=>people>0?share*(specs[k].people||0)/people:0),given=exact.map(Math.floor);
  let left=people>0?share-given.reduce((a,b)=>a+b,0):0;
  for(const j of exact.map((v,j)=>j).sort((a,b)=>(exact[b]-given[b])-(exact[a]-given[a])||a-b)){if(left<=0)break;given[j]++;left--;}
  specs.forEach((x,k)=>{x.wells=fixed[k]??0;});
  free.forEach((k,j)=>{specs[k].wells=given[j];});
 }
 // A road over ground steeper than a street may climb (a wall's ring road down a cliff,
 // say) is stepped there: `steps`, the indices of its stepped segments.
 const steppedSegments=points=>{
  const out=[];
  for(let k=1;k<points.length;k++){
   const a=points[k-1],b=points[k],L=Det.hypot(b[0]-a[0],b[1]-a[1]);
   if(!L)continue;
   const n=Math.max(1,Math.ceil(L/(field.cellM*2)));
   let steep=Math.abs(field.heightAt(b)-field.heightAt(a))/L>.15;
   for(let j=1;j<=n&&!steep;j++){const p=[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n],q=[a[0]+(b[0]-a[0])*(j-1)/n,a[1]+(b[1]-a[1])*(j-1)/n];steep=Math.abs(field.heightAt(p)-field.heightAt(q))/(L/n)>.15;}
   if(!steep)steep=field.cliffs.some(line=>line.some((p,j)=>j>0&&segmentsCross(a,b,line[j-1],p)));
   if(steep)out.push(k-1);
  }
  return out;
 };
 const starGates=(net.walls||[]).filter(w=>w.trace==='bastioned').flatMap(w=>(w.gates||[]).map(g=>{
  const curtain=(w.curtains||[]).find(c=>c.id===g.curtain);
  return curtain?{point:g.point,outward:curtain.outward,span:w.ditch?.width_m||16}:null;
 }).filter(Boolean));
 const network=net.lines.map(line=>{
  const points=roundPoints(line.points),steps=line.crossing||layoutOf(recipe).steps==='off'||line.kind==='stair'||line.kind==='bridge'?[]:steppedSegments(points);
  return {id:line.id,points,class:line.class,width:line.width,kind:line.kind,...(line.crossing?{crossing:line.crossing}:{}),...(line.locked?{locked:true}:{}),...(steps.length?{steps}:{})};
 });
 specs.unshift({district:'arterials',type:'network',seed:districtSeed(citySeed,'arterials'),recipe,boundary:null,pattern:'network',density:1,ports:[],people:0,network});
 const shanties=planShantyClusters({field,net,specs,eras,population,citySeed,recipe});
 // The footprint's outline and the sheet round it, from the plan alone, so a district
 // redrawn later never moves the sheet.
 const cells=[];for(let i=0;i<grid.n;i++)if(foot.inside[i])cells.push(i);
 const footprint=traceLoops(grid,i=>foot.inside[i]===1,cells).filter(loop=>loopArea(loop)>=(targetArea?1:10000)).map(loop=>roundPoints(simplifyRing(loop,grid.cell*.5)));
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const ring of [...footprint,...network.map(l=>l.points),...shanties.map(s=>s.boundary)])for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 const pad=Math.max(300,.08*Math.max(x1-x0,y1-y0)),[fx,fy,fw,fh]=field.extent;
 let ex0=Math.max(fx,Math.floor(x0-pad)),ey0=Math.max(fy,Math.floor(y0-pad)),ex1=Math.min(fx+fw,Math.ceil(x1+pad)),ey1=Math.min(fy+fh,Math.ceil(y1+pad));
 // A replan never shrinks the sheet, so the tiles of the city round an edit stay put.
 const was=kept&&Array.isArray(input.state?.extent)?input.state.extent:null;
 if(was){ex0=Math.min(ex0,was[0]);ey0=Math.min(ey0,was[1]);ex1=Math.max(ex1,was[0]+was[2]);ey1=Math.max(ey1,was[1]+was[3]);}
 let country=countryRoads(network,net.nodes,field,[ex0,ey0,ex1,ey1],footprint,grid.cell,starGates,layoutOf(recipe).roads);
 // A world road's bridge that lands at the sheet's edge: the sheet takes in its far bank
 // and a field's width beyond, so the road is seen to go on (as far as the ground does).
 {
  const lands=country.filter(l=>l.kind==='bridge').map(l=>l.points.at(-1)),near=200;
  if(lands.some(p=>p[0]<ex0+near||p[1]<ey0+near||p[0]>ex1-near||p[1]>ey1-near)){
   for(const p of lands){ex0=Math.max(fx,Math.min(ex0,Math.floor(p[0]-near)));ey0=Math.max(fy,Math.min(ey0,Math.floor(p[1]-near)));ex1=Math.min(fx+fw,Math.max(ex1,Math.ceil(p[0]+near)));ey1=Math.min(fy+fh,Math.max(ey1,Math.ceil(p[1]+near)));}
   country=countryRoads(network,net.nodes,field,[ex0,ey0,ex1,ey1],footprint,grid.cell,starGates,layoutOf(recipe).roads);
  }
 }
 network.push(...country);
 // A planned square is paved and bounded by frontage: high roads stop at its edge
 // rather than crossing it. The square's own boundary street is added by the fill.
 const plazaSquares=(intent.plazas||[]).map(p=>{
  const ring=intentSquareRing(p);
  return {...p,ring,furniture:squareFurniture({...p,ring},{landmarks:intent.landmarks||[],population})};
 });
 if(plazaSquares.length){
  const rings=plazaSquares.map(p=>p.ring),clipped=[];
  for(const line of network){
   for(const [k,points] of clipPolylineOutside(line.points,rings).entries()){
    if(points.length>=2)clipped.push({...line,id:k?`${line.id}-${k+1}`:line.id,points});
   }
  }
  network.length=0;network.push(...clipped);
 }
 // A planned square spans district boundaries at the plan's heart: each district it
 // touches gets the same exclusion, so no neighbour builds into it.
 const squareTouches=(square,boundary)=>pointInRing(square.point,boundary)
  ||square.ring.some(p=>pointInRing(p,boundary))||boundary.some(p=>pointInRing(p,square.ring));
 if(plazaSquares.length)for(const spec of specs)if(spec.boundary){
  const own=plazaSquares.filter(square=>squareTouches(square,spec.boundary));
  if(own.length)spec.squares=own;
 }
 // The trades' quarters, given to the districts they reach.
 const oldTown=parts.districts.find(d=>d.hasCentre);
 const market=oldTown?.plazas[0]?.point||oldTown?.centroid||[0,0];
 const gates=[...net.walls.flatMap(w=>w.gates.map(g=>g.point)),...network.filter(l=>l.kind==='country').map(l=>l.points[0])];
 const river=field.water.find(b=>b.kind==='river'&&b.centreline?.length>=2)?.centreline;
 const bearing=recipe.waterSystem?.surface==='river'&&Number.isFinite(recipe.waterSystem.bearingDeg)?recipe.waterSystem.bearingDeg*Math.PI/180:null;
 let flow=river?[river.at(-1)[0]-river[0][0],river.at(-1)[1]-river[0][1]]:bearing!==null?[Det.sin(bearing),-Det.cos(bearing)]:null;
 if(flow){const L=Det.hypot(flow[0],flow[1]);flow=L>1e-6?[flow[0]/L,flow[1]/L]:null;}
 // The districts whose ordinary blocks a trade's quarter may take (not the works, the
 // parks, the precincts or the market): where a shore's tanners may stand.
 const TRADE_DISTRICTS=new Set(['old-town','residential','craft','docks','warehouse','suburb','slums','town','farm']);
 const tradeGround=p=>specs.some(spec=>spec.boundary&&TRADE_DISTRICTS.has(spec.type)&&pointInRing(p,spec.boundary));
 const trades=cityTrades({market:roundPoints([market])[0],gates,field,grid,foot,flow,population,citySeed,goods:recipe.settlement.goods,tradeGround});
 // Each place is one district's, the one it stands in (else the nearest), so a trade's
 // quarter is a few blocks, not a few in every district it reaches.
 // An open place between the roads houses no trade and raises no castle.
 const bounded=specs.filter(spec=>spec.boundary&&!spec.place);
 for(const t of trades){
  const owner=bounded.find(spec=>pointInRing(t.point,spec.boundary))
   ||bounded.reduce((best,spec)=>!best||Det.hypot(spec.centre[0]-t.point[0],spec.centre[1]-t.point[1])<Det.hypot(best.centre[0]-t.point[0],best.centre[1]-t.point[1])?spec:best,null);
  if(owner)(owner.trades||(owner.trades=[])).push(t);
 }
 apportionServices(bounded,{recipe,market,gates,flow});
 if(input.style?.forms)for(const d of bounded)d.forms=input.style.forms;
 // The recipe's springs, each in the district whose ground suits one best; the district
 // sets it by the nearest open ground (cartovox-city-fill.js). Before, a city drew none.
 // Not on a working waterfront, whose quays and stores leave no open ground for one.
 for(const at of citySprings(field,bounded.filter(spec=>!['docks','warehouse','industry'].includes(spec.type)),validateWaterSystem(recipe.waterSystem).springCount)){
  const owner=bounded.find(spec=>pointInRing(at,spec.boundary));
  if(owner)(owner.springs||(owner.springs=[])).push(at);
 }
 // The citadel of a realm's seat (or of a city that asks for one), on the most
 // defensible ground near the old town: each district it reaches clears its ground,
 // and the one it stands in raises it (cartovox-city-citadel.js).
 const citadel=siteCitadel({recipe,field,grid,owner:parts.owner,market,cityRadius:radius,
  walls:net.walls.map(w=>w.ring),avoid:[...(intent.landmarks||[]).map(m=>m.point).filter(Array.isArray),...trades.map(t=>t.point)],
  oldTown:parts.districts.indexOf(oldTown),seed:districtSeed(citySeed,'citadel')});
 let citadelLayout=null;
 if(citadel){
  const {plan:kept,walls:curtain}=citadelPlan(citadel);
  const home=bounded.find(spec=>pointInRing(citadel.at,spec.boundary))
   ||bounded.reduce((best,spec)=>!best||Det.hypot(spec.centre[0]-citadel.at[0],spec.centre[1]-citadel.at[1])<Det.hypot(best.centre[0]-citadel.at[0],best.centre[1]-citadel.at[1])?spec:best,null);
  const fx0=Math.min(...kept.footprint.map(p=>p[0]))-20,fx1=Math.max(...kept.footprint.map(p=>p[0]))+20;
  const fy0=Math.min(...kept.footprint.map(p=>p[1]))-20,fy1=Math.max(...kept.footprint.map(p=>p[1]))+20;
  for(const spec of specs){
   if(!spec.boundary)continue;
   const xs=spec.boundary.map(p=>p[0]),ys=spec.boundary.map(p=>p[1]);
   if(Math.max(...xs)<fx0||Math.min(...xs)>fx1||Math.max(...ys)<fy0||Math.min(...ys)>fy1)continue;
   spec.citadel={...citadel,owner:spec===home};
  }
  citadelLayout={plan:{...kept,district:home?.district??null},walls:curtain};
 }
 // The wealth field: a pure function of the plan's own places, roads, walls and water.
 // A style opts in; As grown without the knob plans exactly as it did.
 let wealth=null;
 if(recipe.settlement.wealthField){
  const allGates=[...net.walls.flatMap(w=>w.gates||[]),...(citadelLayout?.walls||[]).flatMap(w=>w.gates||[])];
  const landmarks=[...(intent.landmarks||[]),...(citadelLayout?.plan?.at?[{point:citadelLayout.plan.at,kind:'citadel'}]:[])];
  const wallReach=Math.max(0,...net.walls.flatMap(w=>(w.ring||[]).map(p=>Det.hypot(p[0],p[1]))));
  wealth=buildWealthModel({radius:Math.max(150,wallReach||radius),plazas:[...(intent.plazas||[]),{point:market}],landmarks,
   arterials:network,walls:[...net.walls.map(w=>w.ring),...(citadelLayout?.walls||[])],
   gates:allGates,trades,flow,water:field.water,seed:citySeed});
  for(const spec of specs)if(spec.boundary)spec.wealth=wealth;
 }
 const layout={
  eras,people_scale:scale,extent:[ex0,ey0,ex1-ex0,ey1-ey0],footprint,
  // How the town began and grew (cartovox-city-growth-sim.js).
  ...(nucleus&&foot.stages?{growth:growthLayout(foot,grid,eras,nucleus,plannedTown(recipe))}:{}),
  ...(plazaSquares.length?{squares:plazaSquares}:{}),
  ...(wealth?{wealth}:{}),
  ...(shanties.length?{shanties}:{}),
  // Drawn outlines are simplified and can enclose lakes. Only occupied
  // growth cells count toward the author's urban area.
  ...(targetArea?{area_km2:cells.length*grid.cell*grid.cell/1e6}:{}),
  arterials:{nodes:net.nodes.map(n=>({...n,point:[round2(n.point[0]),round2(n.point[1])]})),edges:network,
   ports:parts.ports.map(p=>({id:p.id,arterial:p.arterial,s:p.s,point:[round2(p.point[0]),round2(p.point[1])],districts:p.districts}))},
  walls:[...net.walls.map(w=>({id:w.id,era:w.era,ring:roundPoints(w.ring),...(w.runs?{runs:w.runs.map(roundPoints)}:{}),gates:w.gates.map(g=>({point:[round2(g.point[0]),round2(g.point[1])],arterial:g.arterial,...(g.curtain?{curtain:g.curtain}:{})})),length_m:w.length_m,demolished:w.demolished,arterial:w.arterial,
    ...(w.trace==='bastioned'?{trace:'bastioned',bastions:w.bastions,curtains:w.curtains,ravelins:w.ravelins,ditch:w.ditch,glacis:w.glacis}:{}),...(w.kasbah?{kasbah:true,closed:true}:{}),...(w.open?{closed:false}:{})})),
   ...(citadelLayout?.walls||[])],
  ...(citadelLayout?{citadel:citadelLayout.plan}:{}),
  // The high roads' bridges, and those a world road crosses on its way out of the town.
  bridges:[...net.bridges,...country.filter(l=>l.kind==='bridge').map((l,k)=>({id:`arterials:bridge:${net.bridges.length+k}`,a:l.points[0],b:l.points.at(-1),width:l.width,arterial:l.id}))]
   .map(b=>({id:b.id,a:[round2(b.a[0]),round2(b.a[1])],b:[round2(b.b[0]),round2(b.b[1])],width:b.width,arterial:b.arterial})),
  harbours,
  centres:[[0,0],...satellites.map(p=>[round2(p[0]),round2(p[1])])],
  grid:{cell_m:grid.cell,cols:grid.cols,rows:grid.rows},
  // The footprint cell by cell (and the heights its quarters were judged against), for
  // a replan to stand on: keptCells above.
  footprint_cells:{grid:{cell_m:grid.cell,cols:grid.cols,rows:grid.rows,origin:[...grid.origin]},eras:eras.map(e=>e.id),cells:encodeCells(foot,grid.n),relief:parts.relief},
  // Kept out of the fill specs: locking a district must not change what it is filled with.
  districts:Object.fromEntries(parts.districts.map(d=>[d.id,{area_m2:Math.round(d.area_m2),era:eras[d.era]?.id??null,...(d.locked?{locked:true}:{})}])),
  // Whether the footprint holds everyone (a world city asked to grow reads wider ground until it does).
  ...(moat?{moat}:{}),
  reached:!!foot.reached,diagnostics:[...ground.notes,...diagnostics],plan_ms:Date.now()-started,
 };
 // A city high in the mountains stands among them as a town planned whole does
 // (cartovox-city.js shapeGround): the mountain sides rise past its footprint. Laid once
 // the plan is made, so the plan is the one its level ground gave; on its first plan only,
 // since a replan stands on the ground it saved (and the ground under its edits holds them).
 if(!given){
  const flanked=flankField(field,recipe,footprint);
  if(flanked){
   field=flanked;
   if(ground.base)ground={...ground,base:flankField(ground.base,recipe,footprint)};
  }
 }
 const files=groundFiles(field,ground.base);
 return {input,intent,districts:specs,terrain:files.terrain,terrainBase:files.terrainBase,layout};
}
