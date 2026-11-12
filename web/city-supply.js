/* SPDX-License-Identifier: MIT
 * CartoVox city builder: bread and water for a city (Delta V15).
 *
 * The settlement maker reported how a town fed itself and where its public water came
 * from; the city builder reports the same, from the same modules, for a city of any size:
 *
 *  - foodAndFields(doc): the land budget (cartovox-settlement-land.js agricultureReport):
 *    the hectares of fields the city's people need, the hectares its map draws round it
 *    (the countryside cartovox-city-art-vegetation.js lays), how many people those feed
 *    and how many the wider region must; and its grain (cartovox-settlement-food.js):
 *    the reserve a city kept, its stores, and the mills that ground it.
 *  - waterNetwork(doc): springs, wells and cisterns from the city's water system
 *    (cartovox-settlement-water.js waterGeometry), then the public fountains, square
 *    wells, conduits and aqueducts the settlement maker's network lays under the city's
 *    own streets on its own ground (cartovox-settlement-conduits.js layWaterNetwork).
 *
 * Both are readings of the city, planning assumptions and not a simulation, and are made
 * again from the document whenever it changes; nothing here is saved in it.
 */
import {decodeChunk} from './cartovox-city-doc.js';
import {agricultureReport,landPlan} from './cartovox-settlement-land.js';
import {foodPlan,foodReport,GRANARY_T,PEOPLE_PER_MILL} from './cartovox-settlement-food.js';
import {layWaterNetwork,waterNetworkReport,waterNetworkPlan} from './cartovox-settlement-conduits.js';
import {waterGeometry,validateWaterSystem} from './cartovox-settlement-water.js';
import {siteTerrain} from './cartovox-settlement-terrain.js';
import {cityFields,waterRing} from './city-sheet.js';
import * as Det from './cartovox-settlement-math.js';

const CELL=64;
const round=v=>Math.round(v*1000)/1000;

/* The recipe with the people the city holds, as the settlement modules read it. */
function peopleRecipe(header){
 const people=Math.max(1,header.population.placed||header.population.target||1);
 return {...header.recipe,settlement:{...header.recipe.settlement,population:people}};
}

/* Every district's decoded chunk, once each. */
function eachChunk(doc,visit,cache=new Map()){
 for(const d of doc.header.plan.districts){
  let chunk=cache.get(d.id)?.sha===d.sha256?cache.get(d.id).chunk:null;
  if(!chunk){
   const bytes=doc.chunks.get(d.id);
   if(!bytes)continue;
   chunk=decodeChunk(bytes);
   cache.set(d.id,{sha:d.sha256,chunk});
  }
  visit(chunk,d);
 }
}
function ringAt(chunk,t,i){
 const [ox,oy]=chunk.origin,r=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)r.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 return r;
}
const polygon=(id,kind,ring,properties={})=>({type:'Feature',id,geometry:{type:'Polygon',coordinates:[[...ring,ring[0]]]},properties:{kind,...properties}});

/* ---- food and fields ------------------------------------------------------- */

/** The kinds of countryside parcel that are farmed (a wood is not). */
const FARMED=new Set(['strips','enclosure','allotments','orchard','pasture','vineyard','olive','paddy','palm','terrace']);

/**
 * The city's land budget and grain. Returns {land, food, fields, stores} where `land` is
 * agricultureReport's answer, `food` foodReport's for the granaries the reserve needs
 * (granaries_needed, of the city's `warehouses`), with the mills a city that size kept,
 * `fields` the farmed parcels the map draws ([{ring, box, kind}]) and `stores` the
 * granaries the city has of those it needs.
 */
export function foodAndFields(doc,{field=doc.terrain,cache}={}){
 const recipe=peopleRecipe(doc.header);
 const land=cityFields(doc,field);
 const fields=land.plots.filter(plot=>FARMED.has(plot.kind));
 const fieldFeatures=fields.map((plot,i)=>polygon(`field:${i}`,'field',plot.ring));
 const budget=agricultureReport(recipe,fieldFeatures);
 // A city kept half a year's grain. Its granaries are the warehouses that hold it: as
 // many as the reserve needs, of the great size above GREAT_GRANARY_FROM people, and
 // no more than the city has.
 let warehouses=0;
 eachChunk(doc,chunk=>{
  const kinds=chunk.enums['buildings.kind'],t=chunk.buildings;
  for(let i=0;i<t.count;i++){const k=kinds[t.kind[i]];if(k==='warehouse'||k==='granary')warehouses++;}
 },cache);
 const plan=foodPlan(recipe),size=plan.granarySize||'small';
 const needed=plan.reserveTonnes?Math.max(1,Math.ceil(plan.reserveTonnes/GRANARY_T[size])):0;
 const stores=Math.min(warehouses,needed);
 const report=foodReport(recipe,Array.from({length:stores},()=>({properties:{kind:'granary',store_size:size}})));
 return {land:budget,food:{...report,granaries_needed:needed,store_tonnes:GRANARY_T[size],warehouses,
  mills_needed:Math.ceil(recipe.settlement.population/PEOPLE_PER_MILL)},fields,stores,plan:landPlan(recipe)};
}

/* ---- the water network ------------------------------------------------------ */

/* A uniform grid over rings, for "what stands near this box". */
function ringGrid(){
 const bins=new Map(),boxes=[];
 return {
  add(ring){
   let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
   for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
   const k=boxes.length;boxes.push([x0,y0,x1,y1,ring]);
   for(let x=Math.floor(x0/CELL);x<=Math.floor(x1/CELL);x++)for(let y=Math.floor(y0/CELL);y<=Math.floor(y1/CELL);y++){const key=x+','+y;if(!bins.has(key))bins.set(key,[]);bins.get(key).push(k);}
  },
  near(x0,y0,x1,y1){
   const out=new Set();
   for(let x=Math.floor(x0/CELL);x<=Math.floor(x1/CELL);x++)for(let y=Math.floor(y0/CELL);y<=Math.floor(y1/CELL);y++)for(const k of bins.get(x+','+y)||[])out.add(k);
   return [...out].map(k=>boxes[k]);
  },
 };
}
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
function cross(a,b,c,d){
 const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];
 if(Math.abs(den)<1e-12)return false;
 const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
 return t>=0&&t<=1&&u>=0&&u<=1;
}
function ringsMeet(a,b){
 if(a.some(p=>inside(p,b))||b.some(p=>inside(p,a)))return true;
 for(let i=0;i<a.length;i++)for(let j=0;j<b.length;j++)if(cross(a[i],a[(i+1)%a.length],b[j],b[(j+1)%b.length]))return true;
 return false;
}
function rect(cx,cy,w,h,angle=0){
 const c=Det.cos(angle),s=Det.sin(angle);
 return [[-w/2,-h/2],[w/2,-h/2],[w/2,h/2],[-w/2,h/2]].map(([x,y])=>[round(cx+x*c-y*s),round(cy+x*s+y*c)]);
}

/** The kinds of water source, and of public outlet, the panel lists. */
export const WATER_SOURCES=['spring','well','cistern','intake','lift','reservoir'];

/**
 * The city's public water. Returns {features, report, sources, warnings}:
 *  - features: springs, wells and cisterns of the city's water system, and the fountains,
 *    square wells, water-wheel lift, conduits and aqueducts of its network, as the
 *    settlement maker's features, in frame metres;
 *  - report: waterNetworkReport's answer, with the counts of springs, wells and cisterns
 *    and the demand;
 *  - warnings: what the network could not do (outlets it could not feed).
 */
export function waterNetwork(doc,{field=doc.terrain,cache}={}){
 const header=doc.header,recipe=peopleRecipe(header),people=recipe.settlement.population;
 const footprint=(header.plan.footprint||[]).filter(r=>r.length>=3);
 const [ex,ey,ew,eh]=header.frame.extent;
 const half=Math.max(ew,eh)/2;
 let reach=0;
 for(const ring of footprint)for(const p of ring)reach=Math.max(reach,Det.hypot(p[0],p[1]));
 const radius=Math.max(60,reach||half*.6);
 const objects=[],roads=[],occupied=ringGrid();
 // The city's water, as the network's sources and obstacles.
 for(const body of field?.water||[]){
  const ring=waterRing(body);
  if(!ring)continue;
  objects.push(polygon(`water:${body.id}`,'water',ring,{water_kind:body.kind==='sea'?'coast':body.kind==='canal'?'river':body.kind}));
 }
 // Streets to lay pipes under; buildings to keep pipes and fountains off; squares for fountains.
 let wells=0;
 eachChunk(doc,(chunk,d)=>{
  const e=chunk.enums,s=chunk.streets,b=chunk.blocks,u=chunk.buildings,p=chunk.props;
  for(let i=0;i<s.count;i++){
   const pts=ringAt(chunk,s,i);
   if(pts.length<2)continue;
   const cls=e['streets.class'][s.class[i]],role=e['streets.role'][s.role[i]];
   roads.push({points:pts,width:s.width[i],class:cls==='trail'||cls==='alley'?'lane':cls,id:`${d.id}:street:${s.serial[i]}`,...(role==='bridge'||role==='quay'?{role}:{})});
   if(role==='bridge')objects.push({type:'Feature',id:`${d.id}:bridge:${s.serial[i]}`,geometry:{type:'LineString',coordinates:pts},properties:{kind:'bridge'}});
  }
  for(let i=0;i<b.count;i++){
   const ward=e['blocks.ward'][b.ward[i]];
   if(ward!=='market'&&ward!=='green')continue;
   objects.push(polygon(`${d.id}:block:${b.serial[i]}`,ward==='market'?'market':'meadow',ringAt(chunk,b,i),{role:ward==='market'?'market-place':'village-green'}));
  }
  for(let i=0;i<u.count;i++){
   const ring=ringAt(chunk,u,i);
   if(ring.length<3)continue;
   occupied.add(ring);
   objects.push(polygon(`${d.id}:building:${u.serial[i]}`,'house',ring));
  }
  for(let i=0;i<p.count;i++)if(e['props.kind'][p.kind[i]]==='well')wells++;
 },cache);
 for(const bridge of header.plan.bridges||[])if(Array.isArray(bridge.a)&&Array.isArray(bridge.b))
  objects.push({type:'Feature',id:`bridge:${bridge.id}`,geometry:{type:'LineString',coordinates:[bridge.a,bridge.b]},properties:{kind:'bridge'}});
 // The water system's own springs, wells and cisterns, round the city as the settlement
 // maker set them round a town, and off the city's water and buildings.
 const plan=validateWaterSystem(recipe.waterSystem);
 const placed=waterGeometry(recipe.waterSystem,{half,radius,seed:header.seed>>>0,surface:false});
 const features=[];
 let n=0;
 const wet=p=>field?.isWet?.(p);
 const clear=ring=>{
  const xs=ring.map(q=>q[0]),ys=ring.map(q=>q[1]);
  return !occupied.near(Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)).some(o=>ringsMeet(ring,o[4]));
 };
 for(const utility of placed.utilities){
  // A spring or cistern that would stand in water or in a house moves out along its bearing.
  let [x,y]=utility.point,ring=null;
  for(let k=0;k<12;k++){
   const candidate=rect(x,y,utility.size,utility.size);
   if(!wet([x,y])&&clear(candidate)){ring=candidate;break;}
   const d=Det.hypot(x,y)||1;x+=x/d*utility.size*2;y+=y/d*utility.size*2;
  }
  if(!ring)continue;
  occupied.add(ring);
  const feature=polygon(`water:${utility.kind}:${++n}`,utility.kind,ring,{...utility.properties});
  objects.push(feature);features.push(feature);
 }
 const inTown=footprint.length?p=>footprint.some(ring=>inside(p,ring)):p=>Det.hypot(p[0],p[1])<=radius;
 const emit={
  area(kind,ring,props){const f=polygon(`water:${kind}:${++n}`,kind,ring,props);features.push(f);objects.push(f);return f;},
  path(kind,points,props){const f={type:'Feature',id:`water:${kind}:${++n}`,geometry:{type:'LineString',coordinates:points},properties:{kind,...props}};features.push(f);return f;},
  reserve(ring){occupied.add(ring);},
  ring:rect,
 };
 const terrain=field?siteTerrain(recipe,{radius,field}):null;
 const result=layWaterNetwork({recipe,village:false,objects,roads,radius,half,archetype:null,terrain,fits:clear,inTown,emit,centre:[0,0]});
 const report=waterNetworkReport(recipe,features,{village:false});
 const count=kind=>features.filter(f=>f.properties.kind===kind&&f.properties.role!=='square-well'&&f.properties.role!=='conduit-head').length;
 return {features,warnings:result.warnings||[],
  report:{...report,springs:count('spring'),wells:count('well')+wells,cisterns:count('cistern'),
   demand_litres_per_person:plan.dailyLitresPerPerson,planned_outlets:waterNetworkPlan(recipe).outlets}};
}
