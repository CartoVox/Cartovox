/* SPDX-License-Identifier: MIT
 * CartoVox city engine entry (Delta V15): generateCity(input) → a city document.
 *
 * The stages run through a runner: {plan(input), fill(spec)}. The default runner calls
 * them inline (tests, tools/city_bench.mjs); the city builder passes a worker pool
 * (cartovox-city-pool.js), so the plan runs in one worker and the districts fill in
 * parallel across the pool and come back as transferable chunk bytes. This module
 * imports no planner code itself, so a page can orchestrate without loading the engine.
 */
import {architecture} from './cartovox-city-styles.js';
import {chunkPeople} from './cartovox-city-plots.js';
import {CITY_FORMAT,CITY_VERSION,ENGINE,validateHeader,tileIndex,canonicalJSON,CLASS_ORDER,parseFeatureId,ringOf,chunkCounts,selectChunk,decodeChunk,encodeChunk,sha256Hex} from './cartovox-city-doc.js';
import {area,bbox,centroid,clipByLine,convexHull,dist,lerp,normal,pointInRing,sub,unit} from './cartovox-settlement-geom.js';
import {flatField,fieldToDocument,fieldFromDocument,townSheet} from './cartovox-city-terrain.js';
import {siteTerrain,uplandFlanks} from './cartovox-settlement-terrain.js';
import {datedPlace,townGrowth} from './cartovox-city-town-growth.js';
import {defaultEras} from './cartovox-city-footprint.js';
import {growthEntries} from './cartovox-city-growth-view.js';

/** Two minutes for the whole job, as Settlement Studio's worker deadline. */
export const DEADLINE_MS=120000;

/** A fingerprint of the recipe a city was planned from (`plan.planned_from`), so a replan
    knows whether it is planning the same city or one with a new recipe. */
export function recipeKey(recipe){
 let h=0x811c9dc5;
 const text=canonicalJSON(recipe);
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h.toString(16).padStart(8,'0');
}

/** The runner that plans and fills on the calling thread. */
export const inlineRunner={
 async plan(input){const {planCity}=await import('./cartovox-city-plan.js');return planCity(input);},
 async fill(spec){const {fillDistrictBytes}=await import('./cartovox-city-fill.js');return fillDistrictBytes(spec);},
};

function union(boxes){
 return boxes.reduce((u,b)=>[Math.min(u[0],b[0]),Math.min(u[1],b[1]),Math.max(u[2],b[2]),Math.max(u[3],b[3])],[Infinity,Infinity,-Infinity,-Infinity]);
}

/**
 * Plan and fill a city. Resolves to a CityDocument:
 * {header, terrain: TerrainField, terrainFiles: {height, water}, chunks: Map(id → raw
 *  chunk bytes), names, report}.
 * onProgress({stage: 'plan'|'fill'|'assemble', done, total}); once a city planned by
 * districts is planned, one 'plan' event also carries `preview` ({extent, footprint,
 * arterials, walls, districts: [{id, type, boundary, people}]}), the structure to show
 * while the districts fill.
 */
export async function generateCity(input,{onProgress=()=>{},runner=inlineRunner}={}){
 const started=performance.now();
 onProgress({stage:'plan',done:0,total:1});
 const plan=await runner.plan(input);
 const planned=performance.now();
 if(plan.layout)onProgress({stage:'plan',done:1,total:1,preview:{extent:plan.layout.extent,footprint:plan.layout.footprint,arterials:plan.layout.arterials.edges,
  walls:plan.layout.walls,districts:plan.districts.filter(d=>d.boundary).map(d=>({id:d.district,type:d.type,boundary:d.boundary,people:d.people}))}});
 const total=plan.districts.length;
 let done=0;
 onProgress({stage:'fill',done,total});
 const fills=await Promise.all(plan.districts.map(spec=>runner.fill(spec).then(result=>{onProgress({stage:'fill',done:++done,total});return result;})));
 // A first plan moves the people a district had no room for; a replan keeps the moves
 // its city made (state.people_extra).
 if(plan.layout&&!plan.input.state?.people_extra)await moveShortfall(plan.districts,fills,runner);
 const filled=performance.now();
 onProgress({stage:'assemble',done:0,total:1});
 const built=assembleCity(plan,fills);
 const doc=plan.layout?built:await divideTown(built);
 doc.report.timings_ms={plan:Math.round(planned-started),fill:Math.round(filled-planned),assemble:Math.round(performance.now()-filled),total:Math.round(performance.now()-started)};
 if(plan.layout)doc.report.timings_ms.plan_stage=plan.layout.plan_ms;
 onProgress({stage:'assemble',done:1,total:1});
 return doc;
}

/**
 * People a district had no room for (one on a canyon's narrow floor builds too few houses
 * for its share) move to the nearest districts with room to spare (the fill's
 * report.people_room), which are filled again with them: their spec's `people` grows by
 * `people_extra`. `specs` and `fills` are the plan's, index for index, and are updated in
 * place; `eligible(i)` says whether district i may take people (a replan's kept districts
 * have no fill to read). Done when a city is first planned: a replan carries each
 * district's extra (state.people_extra, cityInput), so the people stay where they were
 * moved and a local edit refills no district for them. Returns the indices filled again.
 */
export async function moveShortfall(specs,fills,runner,eligible=()=>true){
 const short=[];
 specs.forEach((spec,i)=>{if(spec.boundary&&fills[i]&&(spec.people||0)-fills[i].people>=1)short.push(i);});
 if(!short.length)return [];
 const room=new Map();
 specs.forEach((spec,i)=>{
  const r=fills[i]?.report?.people_room||0;
  if(r>=1&&spec.boundary&&!spec.place&&(spec.people||0)>0&&eligible(i)&&!short.includes(i))room.set(i,r);
 });
 const extra=new Map();
 for(const i of short){
  let left=specs[i].people-fills[i].people;
  const [cx,cy]=specs[i].centre||[0,0];
  const far=j=>(specs[j].centre[0]-cx)**2+(specs[j].centre[1]-cy)**2;
  const near=[...room.keys()].sort((p,q)=>far(p)-far(q)||p-q);
  for(const j of near){
   if(left<1)break;
   const give=Math.min(left,room.get(j));
   room.set(j,room.get(j)-give);
   extra.set(j,(extra.get(j)||0)+give);
   left-=give;
  }
 }
 const moved=[...extra.keys()].sort((p,q)=>p-q);
 await Promise.all(moved.map(j=>{
  specs[j]={...specs[j],people:specs[j].people+extra.get(j),people_extra:extra.get(j)};
  return runner.fill(specs[j]).then(fill=>{fills[j]=fill;});
 }));
 return moved;
}

/* A blank town's ground given the height model its plan stood on (siteTerrain at the
   plan's own radius and archetype): its hill and the regional slope, laid on the flat
   field in place; and round a town high in the mountains, the mountain sides rising past
   its edge (cartovox-settlement-terrain.js uplandFlanks; not under a hilltop town's own hill).
   Level ground is left as it is. */
function shapeGround(field,recipe,report,footprint=[]){
 const radius=Number(report?.plan_radius_m);
 let ground=radius>0?siteTerrain(recipe,{radius,archetype:report.archetype,hillRadius:Math.max(60,radius*1.5)}):null;
 if(ground&&!ground.hill_m&&!ground.tilt)ground=null;
 const flanks=ground?.hill_m?null:uplandFlanks(recipe,footprint,field.water);
 if(!ground&&!flanks)return;
 const {cols,rows,cellM,origin:[ox,oy]}=field;
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const p=[ox+(c+.5)*cellM,oy+(r+.5)*cellM];
  const i=r*cols+c,h=field.height[i]+((ground?ground.height(p):0)+(flanks?flanks(p[0],p[1]):0))*10;
  field.height[i]=Math.max(-32768,Math.min(32767,Math.round(h)));
 }
 const basis=[...(ground?ground.basis:[]),...(flanks?['mountain sides rising round an upland town']:[])];
 field.provenance=[{layer:'height',source:'model',basis:basis.join('; ')}];
 field.invalidate?.();
}

// Split the largest remaining group of blocks along a through street. Prefer
// a main road to a lane, then the most even cut. Never cut a block's records:
// a lot and every one of its buildings travel with the parent block.
function divideWard(ward,roads){
 const {boundary,blocks}=ward;
 if(blocks.length<2)return null;
 let best=null;
 const test=(p,n,priority)=>{
  if(best&&priority<best.priority)return;
  let left=0;
  for(const b of blocks)if((b[0]-p[0])*n[0]+(b[1]-p[1])*n[1]>0)left++;
  const balance=Math.min(left,blocks.length-left);
  if(!balance||balance<blocks.length/6)return;
  if(!best||priority>best.priority||balance>best.balance)best={p,n,balance,priority};
 };
 for(const road of roads){
  if(best&&road.priority<best.priority)continue;
  if(pointInRing(road.mid,boundary))test(road.mid,road.n,road.priority);
 }
 // An isolated group with no through road can still have a lane between blocks.
 if(!best)for(const axis of [0,1]){
  const sorted=blocks.map(b=>b[axis]).sort((a,b)=>a-b),m=sorted.length>>1;
  const p=[0,0];p[axis]=(sorted[m-1]+sorted[m])/2;
  test(p,axis?[0,1]:[1,0],0);
 }
 if(!best)return null;
 const [a,b]=clipByLine(boundary,best);
 if(!a||!b)return null;
 const parts=[a,b].map(boundary=>({boundary,blocks:[]}));
 const {p,n}=best;
 for(const q of blocks)parts[(q[0]-p[0])*n[0]+(q[1]-p[1])*n[1]>0?0:1].blocks.push(q);
 return parts;
}

function rowCentre(c,cls,i){
 const t=c[cls],a=t.offsets[i],b=t.offsets[i+1];
 let x=0,y=0;
 for(let k=a;k<b;k++){x+=t.coords[k*2];y+=t.coords[k*2+1];}
 return [c.origin[0]+x/(b-a),c.origin[1]+y/(b-a)];
}

function boundsOf(chunk,boundary){
 const {x0,y0,x1,y1}=bbox(boundary),[ox,oy]=chunk.origin;
 let l=x0-ox,r=x1-ox,t=y0-oy,b=y1-oy;
 for(const cls of CLASS_ORDER){
  const a=chunk[cls].coords;
  for(let i=0;i<a.length;i+=2){l=Math.min(l,a[i]);r=Math.max(r,a[i]);t=Math.min(t,a[i+1]);b=Math.max(b,a[i+1]);}
 }
 return [l+ox,t+oy,r+ox,b+oy];
}

// Both ends must lie on the same side of the ward outline. Count a
// through road once, never a lane that merely crosses the boundary.
function alongEdge(road,ring){
 const {mid:[x,y],n}=road;
 for(let j=ring.length-1,i=0;i<ring.length;j=i++){
  const a=ring[j],b=ring[i],dx=b[0]-a[0],dy=b[1]-a[1];
  if(x<Math.min(a[0],b[0])-.15||x>Math.max(a[0],b[0])+.15||
     y<Math.min(a[1],b[1])-.15||y>Math.max(a[1],b[1])+.15)continue;
  const cross=(x-a[0])*dy-(y-a[1])*dx;
  if(Math.abs(dx*n[0]+dy*n[1])<.15&&cross*cross<.0225*(dx*dx+dy*dy))return true;
 }
 return false;
}

/** Cut a whole-town fill into stable, independently editable chunks. */
export function wardsFromTown(chunk,outline){
 const blocks=[],roads=[],streets=chunk.streets;
 for(let i=0;i<chunk.blocks.count;i++)blocks.push([...centroid(ringOf(chunk,'blocks',i)),i]);
 if(blocks.length<3)return [];
 for(let i=0;i<streets.count;i++){
  const path=ringOf(chunk,'streets',i),a=path[0],b=path.at(-1);
  const kind=chunk.enums['streets.class'][streets.class[i]];
  roads.push({mid:lerp(a,b,.5),n:normal(unit(sub(b,a))),priority:kind==='royal'?3:kind==='main'?2:1});
 }
 const boundary=convexHull(outline.flat().concat(blocks.map(([x,y])=>[x,y])));
 if(boundary.length<3)return [];
 const wards=[{blocks,boundary}],target=Math.max(3,Math.min(12,Math.ceil(blocks.length/18)));
 while(wards.length<target){
  wards.sort((a,b)=>b.blocks.length-a.blocks.length);
  const parts=divideWard(wards[0],roads);
  if(!parts)break;
  wards.splice(0,1,...parts);
 }
 if(wards.length<2)return [];
 const blockWard=[],lotWard=[],owners=roads.map(()=>[]);
 for(const w of wards){
  const at=centroid(w.boundary),serials=[];
  w.at=at;
  w.rows=Object.fromEntries(CLASS_ORDER.map(k=>[k,[]]));
  for(const [,,i] of w.blocks)blockWard[i]=w;
  for(let i=0;i<roads.length;i++){
   if(alongEdge(roads[i],w.boundary)){
    owners[i].push(w);serials.push(streets.serial[i]);
   }
  }
  w.id='w'+recipeKey([serials,...at.map(x=>Math.round(x/10))]);
 }
 // List wards in map order (north to south, then west to east). A
 // hash is an identity, not a spatial tie-break for downstream plans
 // such as drainage. Shared streets still belong to the lower id.
 wards.sort((a,b)=>a.at[1]-b.at[1]||a.at[0]-b.at[0]);
 const at=p=>wards.find(w=>pointInRing(p,w.boundary))||wards.reduce((a,b)=>dist(p,a.at)<dist(p,b.at)?a:b);
 for(let i=0;i<roads.length;i++){
  const owner=owners[i].length?owners[i].reduce((a,b)=>a.id<b.id?a:b):at(roads[i].mid);
  owner.rows.streets.push(i);
 }
 blockWard.forEach((w,i)=>w.rows.blocks.push(i));
 for(let i=0;i<chunk.lots.count;i++){
  const w=blockWard[chunk.lots.block[i]]||at(rowCentre(chunk,'lots',i));
  lotWard[i]=w;w.rows.lots.push(i);
 }
 for(let i=0;i<chunk.buildings.count;i++){
  const w=lotWard[chunk.buildings.lot[i]]||at(rowCentre(chunk,'buildings',i));
  w.rows.buildings.push(i);
 }
 for(let i=0;i<chunk.props.count;i++)at([chunk.props.coords[2*i]+chunk.origin[0],chunk.props.coords[2*i+1]+chunk.origin[1]]).rows.props.push(i);
 for(const w of wards){
  const c=selectChunk(chunk,w.id,w.rows);
  // Zero means ordinary. Serial zero is a valid locked street.
  c.extra.push(['streets.locked_id','u32',Uint32Array.from(w.rows.streets,i=>owners[i].length>1?streets.serial[i]+1:0)]);
  w.chunk=c;
 }
 return wards;
}

const eraName=name=>globalThis.AtlasInterfaceLanguage?.t?.(name)??name;

export async function divideTown(doc){
 const {header:h}=doc,prior=h.plan.districts[0];
 if(h.plan.town_wards||prior?.id!=='d1'||prior.type!=='town'||h.plan.districts.length!==1)return doc;
 const chunk=decodeChunk(doc.chunks.get('d1'));
 const wards=wardsFromTown(chunk,h.plan.footprint);
 // A hamlet with too few blocks to split still edits its own plots.
 if(!wards.length){
  const boundary=convexHull(h.plan.footprint.flat());
  if(boundary.length<3)return doc;
  wards.push({id:'d1',boundary,chunk});
 }
 const chunks=new Map();
 let count=0,assigned=0;
 const districts=await Promise.all(wards.map(async w=>{
  const bytes=encodeChunk(w.chunk),counts=chunkCounts(w.chunk);
  chunks.set(w.id,bytes);
  count+=counts.buildings;
  const total=Math.round(h.population.placed*count/Math.max(1,h.stats.buildings));
  // Old saves only have a town total. CB1 carries an exact count for every ward.
  const people=chunkPeople(w.chunk)??(total-assigned);
  assigned=total;
  return {...prior,id:w.id,chunk:'districts/'+w.id+'.cvd.gz',counts,people,people_asked:people,
   boundary:w.boundary,bbox:boundsOf(w.chunk,w.boundary),area_m2:Math.round(area(w.boundary)),
   bytes:bytes.length,sha256:await sha256Hex(bytes)};
 }));
 const circuits=h.plan.walls.filter(w=>w.ring&&!w.citadel);
 const eras=defaultEras(h.population.target).map((e,i)=>({...e,name:eraName(e.name),walled:i===0&&circuits.length>0}));
 const intent={...h.intent,eras,walls:circuits.map((w,i)=>({id:'circuit-'+i,source:w.id,
  era:eras[0].id,circuit:w.ring,gates:'auto'}))};
 const plan={...h.plan,districts,eras,town_wards:true};
 if(plan.citadel)plan.citadel={...plan.citadel,district:wards.find(w=>pointInRing(plan.citadel.at||[0,0],w.boundary))?.id||wards[0].id};
 const header={...h,intent,plan,index:tileIndex(districts),stats:{...h.stats,districts:districts.length}};
 if(header.author?.locks?.length)header.author={...header.author,locks:header.author.locks.map(id=>wardFeature(wards,id))};
 if(plan.growth)plan.growth={...plan.growth,entries:growthEntries({header,chunks})};
 validateHeader(header);
 return {...doc,header,chunks};
}

// An old single-chunk id identifies exactly one row, even after repartition.
function wardFeature(wards,id){
 const ref=parseFeatureId(id);
 if(ref?.district!=='d1')return id;
 const owner=wards.find(w=>w.chunk[ref.cls].serial.includes(ref.serial));
 return owner?owner.id+id.slice(2):id;
}

/** Put the planned districts' fills together into one document. */
export function assembleCity(plan,fills){
 if(plan.layout)return assembleDistricts(plan,fills);
 const {input,intent}=plan,recipe=input.recipe,population=recipe.settlement.population;
 // The sheet: the built fabric with a margin of countryside round it (the town itself,
 // not the roads that run out over the fields to the sheet's edge).
 const fabric=union(fills.map(f=>f.core||f.bbox));
 let extent=townSheet(fabric);
 const ground=plan.terrain||input.terrain;
 if(ground){
  // On given ground the sheet stays on it: past its edge there are no heights to draw.
  const {origin:[gx,gy],cols,rows,cell_m:cell}=ground.meta;
  const x0=Math.max(extent[0],gx),y0=Math.max(extent[1],gy);
  const x1=Math.min(extent[0]+extent[2],gx+cols*cell),y1=Math.min(extent[1]+extent[3],gy+rows*cell);
  if(x1>x0&&y1>y0)extent=[Math.floor(x0),Math.floor(y0),Math.floor(x1-Math.floor(x0)),Math.floor(y1-Math.floor(y0))];
 }
 const siteWater=fills.flatMap(f=>f.water);
 let terrain;
 if(plan.terrain){
  // Real or drawn ground: its water is the town's (the fill kept off it), not laid again.
  terrain=fieldFromDocument(plan.terrain.meta,plan.terrain.height,plan.terrain.water);
 }else if(input.terrain){
  const given=fieldFromDocument(input.terrain.meta,input.terrain.height,input.terrain.water);
  const known=new Set(given.water.map(w=>w.id));
  terrain=new given.constructor({cellM:given.cellM,cols:given.cols,rows:given.rows,origin:given.origin,height:given.height,
   water:[...given.water,...siteWater.filter(w=>!known.has(w.id))],salt:given.salt,cliffs:given.cliffs,provenance:given.provenance});
 }else{
  // Owner decision D4: 10 m cells, 5 m for a city under 50,000 people.
  terrain=flatField({extent,cellM:population<50000?5:10,heightM:recipe.settlement.elevation??0,water:siteWater});
  // The hill a hilltop town was planned on, and the slope of its country, are the
  // sheet's ground too: before, a mountain town's streets wound up a hill the sheet drew
  // as a level plain.
  shapeGround(terrain,recipe,fills[0]?.report,fills.flatMap(f=>f.outline||[f.footprint]).filter(r=>r?.length>=3));
 }
 const files=fieldToDocument(terrain);
 if(plan.terrainBase)files.meta.base='terrain/base.i16.gz';
 const chunks=new Map(),districts=[];
 let people=0;
 plan.districts.forEach((spec,i)=>{
  const fill=fills[i];
  chunks.set(spec.district,fill.bytes instanceof Uint8Array?fill.bytes:new Uint8Array(fill.bytes));
  people+=fill.people;
  districts.push({id:spec.district,type:spec.type||'town',pattern:fill.report.archetype,seed:spec.seed,input_hash:fill.input_hash,
   chunk:`districts/${spec.district}.cvd.gz`,sha256:fill.sha256,bytes:fill.bytes.byteLength,revision:0,bbox:fill.bbox,counts:fill.counts});
 });
 // A town the world's history dates grows stage by stage over its own built ground
 // (cartovox-city-town-growth.js); an undated one's growth is read from its plan.
 const growth=datedPlace(recipe)&&chunks.has('d1')?townGrowth(terrain,chunks.get('d1'),recipe,intent):null;
 const counts=districts.reduce((sum,d)=>{for(const [k,v] of Object.entries(d.counts))sum[k]=(sum[k]||0)+v;return sum;},{});
 const header={
  format:CITY_FORMAT,version:CITY_VERSION,id:input.id,name:input.name,seed:recipe.seed>>>0,engine:{...ENGINE},
  population:{target:population,placed:Math.min(population,people)},
  frame:{units:'m',axes:'x-east-y-south',extent,site:input.site},
  culture:cultureOf(recipe),
  style:input.style,
  terrain:files.meta,
  recipe,
  intent,
  // A realm's seat planned whole keeps its castle as a city planned by districts does:
  // its record, and its curtain walls as the plan's walls (cartovox-city-citadel.js).
  plan:{footprint:fills.flatMap(f=>f.outline||[f.footprint]).filter(r=>r.length>=3),arterials:{nodes:[],edges:[],ports:[]},districts,
   walls:fills.flatMap(f=>[...(f.walls||[]),...(f.citadel?.walls||[])]),bridges:fills.flatMap(f=>f.bridges),harbours:fills.flatMap(f=>f.harbours||[]),planned_from:recipeKey(recipe),
   ...(fills.find(f=>f.citadel)?{citadel:fills.find(f=>f.citadel).citadel.plan}:{}),
   ...(growth?{growth}:{})},
  index:tileIndex(districts),
  stats:{districts:districts.length,...counts,people:Math.min(population,people)},
  diagnostics:[...(plan.notes||[]),...fills.flatMap(f=>f.report.notes||[])],
  revision:0,
 };
 if(input.author)header.author=input.author;
 if(header.plan.growth)header.plan.growth={...header.plan.growth,entries:growthEntries({header,chunks})};
 validateHeader(header);
 return {header,terrain,terrainFiles:{height:files.height,water:files.water,...(plan.terrainBase?{base:plan.terrainBase}:{})},chunks,names:{version:1,names:{}},
  report:{districts:fills.map(f=>({district:f.district,...f.report}))}};
}

/* The header entry for one filled district. */
export function districtEntry(spec,fill,{revision=0,layout=null}={}){
 const entry={id:spec.district,type:spec.type||'town',pattern:spec.type==='network'?'network':fill.report.archetype,seed:spec.seed,input_hash:fill.input_hash,
  chunk:`districts/${spec.district}.cvd.gz`,sha256:fill.sha256,bytes:fill.bytes.byteLength,revision,bbox:fill.bbox,counts:fill.counts,people:fill.people};
 if(spec.boundary){
  const extra=layout?.districts?.[spec.district]||{};
  // The room it has for more people (the fill's people_room), so a district redrawn
  // with less room can have its shortfall moved there (cartovox-city-commands.js
  // townShortfall) without filling every district again to ask.
  const room=fill.report?.people_room;
  Object.assign(entry,{era:extra.era??null,density:spec.density,area_m2:extra.area_m2??null,people_asked:spec.people,
   ...(spec.people_extra?{people_extra:spec.people_extra}:{}),...(room>=1?{people_room:room}:{}),...(Number.isInteger(spec.wells)?{wells:spec.wells}:{}),boundary:spec.boundary,
   ...(spec.place?{place:spec.place}:{}),...(spec.name?{name:spec.name}:{}),...(extra.locked?{locked:true}:{})});
 }
 return entry;
}

/* A city planned by districts: the plan's own sheet, network, walls and footprint, and
   one chunk per district plus the network's. */
function assembleDistricts(plan,fills){
 const {input,intent,layout}=plan,recipe=input.recipe,population=recipe.settlement.population;
 const terrain=fieldFromDocument(plan.terrain.meta,plan.terrain.height,plan.terrain.water);
 const files=fieldToDocument(terrain);
 if(plan.terrainBase)files.meta.base='terrain/base.i16.gz';
 const chunks=new Map(),districts=[];
 let people=0;
 plan.districts.forEach((spec,i)=>{
  const fill=fills[i];
  chunks.set(spec.district,fill.bytes instanceof Uint8Array?fill.bytes:new Uint8Array(fill.bytes));
  people+=fill.people;
  districts.push(districtEntry(spec,fill,{layout}));
 });
 return finishHeader({input,intent,layout,districts,people,population,terrainMeta:files.meta,chunks,
  terrain,terrainFiles:{height:files.height,water:files.water,...(plan.terrainBase?{base:plan.terrainBase}:{})},
  report:{districts:fills.map(f=>({district:f.district,...f.report}))}});
}

/**
 * The header's `culture`: the people a city's recipe names, and the tongue and realm
 * the world gives the place (recipe.worldContext.culture, world/city_names.py), so names
 * and labels can be drawn in the city's own tongue.
 */
export function cultureOf(recipe){
 const world=recipe.worldContext?.culture||{},out={};
 const tradition=architecture(recipe);
 const people=tradition?world.people:recipe.settlement.culture??world.people;
 if(tradition){
  out.architecture=tradition.id;
  if(!recipe.worldContext)out.tongue_id=tradition.tongue_hint;
 }
 if(people)out.people=String(people).slice(0,80);
 for(const key of ['tongue_id','tongue','realm_id','realm'])if(typeof world[key]==='string'&&world[key])out[key]=world[key].slice(0,80);
 return Object.keys(out).length?out:null;
}

/**
 * The header of a city planned by districts, from its district entries. Used by the
 * first plan and by every edit (cartovox-city-commands.js), so both write the same.
 */
export function finishHeader({input,intent,layout,districts,people,population,terrainMeta,chunks,terrain,terrainFiles,report,names=null,revision=0,author=null}){
 const recipe=input.recipe;
 const counts=districts.reduce((sum,d)=>{for(const [k,v] of Object.entries(d.counts))sum[k]=(sum[k]||0)+v;return sum;},{});
 const placed=Math.min(population,people);
 const header={
  format:CITY_FORMAT,version:CITY_VERSION,id:input.id,name:input.name,seed:recipe.seed>>>0,engine:{...ENGINE},
  population:{target:population,placed},
  frame:{units:'m',axes:'x-east-y-south',extent:layout.extent,site:input.site},
  culture:cultureOf(recipe),
  style:input.style,
  terrain:terrainMeta,
  recipe,
  intent:{...intent,eras:intent.eras.length?intent.eras:layout.eras.map(e=>{
   if(!e.walled||layout.walls.some(w=>w.era===e.id))return {...e,name:eraName(e.name)};
   const road=layout.arterials.edges.some(r=>r.kind==='ring'&&r.id==='ring-w-'+e.id);
   return {...e,name:eraName(e.name),walled:false,...(road?{ringRoad:true}:{})};
  }),
   // Several runs may belong to one circuit. Record its source just once.
   walls:intent.walls.length?intent.walls:layout.eras.filter(e=>layout.walls.some(w=>
    w.id==='w-'+e.id||w.id.startsWith('w-'+e.id+'-'))).map(e=>({id:'w-'+e.id,era:e.id,circuit:'auto',gates:'auto'}))},
  plan:{footprint:layout.footprint,arterials:layout.arterials,districts,walls:layout.walls,bridges:layout.bridges,harbours:layout.harbours,
   eras:layout.eras,centres:layout.centres,people_scale:layout.people_scale,planned_from:recipeKey(recipe),
   ...(layout.squares?{squares:layout.squares}:{}),
   ...(layout.wealth?{wealth:layout.wealth}:{}),
   ...(layout.shanties?{shanties:layout.shanties}:{}),
   ...(layout.moat?{moat:layout.moat}:{}),
   ...(layout.area_km2!==undefined?{area_km2:layout.area_km2}:{}),
   ...(layout.citadel?{citadel:layout.citadel}:{}),
   ...(layout.footprint_cells?{footprint_cells:layout.footprint_cells}:{}),
   ...(layout.growth?{growth:layout.growth}:{})},
  index:tileIndex(districts),
  // The squares, greens and churchyards between the roads are counted apart from districts.
  stats:{districts:districts.filter(d=>d.type!=='network'&&!d.place).length,places:districts.filter(d=>d.place).length,...counts,people:placed},
  diagnostics:[...layout.diagnostics,...(report?.districts||[]).flatMap(r=>r.notes||[])],
  revision,
 };
 // The author's settings the page keeps beside the intent (feature locks), kept as given.
 if(author??input.author)header.author=author??input.author;
 // How the city grew, as lore the Compendium and the Chronicle read (CB2).
 if(header.plan.growth)header.plan.growth={...header.plan.growth,entries:growthEntries({header,chunks})};
 validateHeader(header);
 return {header,terrain,terrainFiles,chunks,names:names||{version:1,names:{}},report};
}
