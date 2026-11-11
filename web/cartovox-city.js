/* SPDX-License-Identifier: MIT
 * CartoVox city engine entry (Delta V15): generateCity(input) → a city document.
 *
 * The stages run through a runner: {plan(input), fill(spec)}. The default runner calls
 * them inline (tests, tools/city_bench.mjs); the city builder passes a worker pool
 * (cartovox-city-pool.js), so the plan runs in one worker and the districts fill in
 * parallel across the pool and come back as transferable chunk bytes. This module
 * imports no planner code itself, so a page can orchestrate without loading the engine.
 */
import {CITY_FORMAT,CITY_VERSION,ENGINE,validateHeader,tileIndex,canonicalJSON} from './cartovox-city-doc.js';
import {flatField,fieldToDocument,fieldFromDocument} from './cartovox-city-terrain.js';
import {siteTerrain} from './cartovox-settlement-terrain.js';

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
 const filled=performance.now();
 onProgress({stage:'assemble',done:0,total:1});
 const doc=assembleCity(plan,fills);
 doc.report.timings_ms={plan:Math.round(planned-started),fill:Math.round(filled-planned),assemble:Math.round(performance.now()-filled),total:Math.round(performance.now()-started)};
 if(plan.layout)doc.report.timings_ms.plan_stage=plan.layout.plan_ms;
 onProgress({stage:'assemble',done:1,total:1});
 return doc;
}

/* A blank town's ground given the height model its plan stood on (siteTerrain at the
   plan's own radius and archetype): its hill and the regional slope, laid on the flat
   field in place. Level ground is left as it is. */
function shapeGround(field,recipe,report){
 const radius=Number(report?.plan_radius_m);
 if(!(radius>0))return;
 const ground=siteTerrain(recipe,{radius,archetype:report.archetype,hillRadius:Math.max(60,radius*1.5)});
 if(!ground.hill_m&&!ground.tilt)return;
 const {cols,rows,cellM,origin:[ox,oy]}=field;
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const i=r*cols+c,h=field.height[i]+ground.height([ox+(c+.5)*cellM,oy+(r+.5)*cellM])*10;
  field.height[i]=Math.max(-32768,Math.min(32767,Math.round(h)));
 }
 field.provenance=[{layer:'height',source:'model',basis:ground.basis.join('; ')}];
 field.invalidate?.();
}

/** Put the planned districts' fills together into one document. */
export function assembleCity(plan,fills){
 if(plan.layout)return assembleDistricts(plan,fills);
 const {input,intent}=plan,recipe=input.recipe,population=recipe.settlement.population;
 // The sheet: the built fabric with a margin of countryside round it (the town itself,
 // not the roads that run out over the fields to the sheet's edge).
 const fabric=union(fills.map(f=>f.core||f.bbox));
 const pad=Math.max(200,.15*Math.max(fabric[2]-fabric[0],fabric[3]-fabric[1]));
 let extent=[Math.floor(fabric[0]-pad),Math.floor(fabric[1]-pad),Math.ceil(fabric[2]-fabric[0]+2*pad),Math.ceil(fabric[3]-fabric[1]+2*pad)];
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
   water:[...given.water,...siteWater.filter(w=>!known.has(w.id))],cliffs:given.cliffs,provenance:given.provenance});
 }else{
  // Owner decision D4: 10 m cells, 5 m for a city under 50,000 people.
  terrain=flatField({extent,cellM:population<50000?5:10,heightM:recipe.settlement.elevation??0,water:siteWater});
  // The hill a hilltop town was planned on, and the slope of its country, are the
  // sheet's ground too: before, a mountain town's streets wound up a hill the sheet drew
  // as a level plain.
  shapeGround(terrain,recipe,fills[0]?.report);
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
   walls:fills.flatMap(f=>[...(f.walls||[]),...(f.citadel?.walls||[])]),bridges:fills.flatMap(f=>f.bridges),harbours:[],planned_from:recipeKey(recipe),
   ...(fills.find(f=>f.citadel)?{citadel:fills.find(f=>f.citadel).citadel.plan}:{})},
  index:tileIndex(districts),
  stats:{districts:districts.length,...counts,people:Math.min(population,people)},
  diagnostics:[...(plan.notes||[]),...fills.flatMap(f=>f.report.notes||[])],
  revision:0,
 };
 if(input.author)header.author=input.author;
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
  Object.assign(entry,{era:extra.era??null,density:spec.density,area_m2:extra.area_m2??null,people_asked:spec.people,boundary:spec.boundary,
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
 const people=recipe.settlement.culture??world.people;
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
  intent,
  plan:{footprint:layout.footprint,arterials:layout.arterials,districts,walls:layout.walls,bridges:layout.bridges,harbours:layout.harbours,
   eras:layout.eras,centres:layout.centres,people_scale:layout.people_scale,planned_from:recipeKey(recipe),
   ...(layout.citadel?{citadel:layout.citadel}:{}),
   ...(layout.footprint_cells?{footprint_cells:layout.footprint_cells}:{})},
  index:tileIndex(districts),
  // The squares, greens and churchyards between the roads are counted apart from districts.
  stats:{districts:districts.filter(d=>d.type!=='network'&&!d.place).length,places:districts.filter(d=>d.place).length,...counts,people:placed},
  diagnostics:[...layout.diagnostics,...(report?.districts||[]).flatMap(r=>r.notes||[])],
  revision,
 };
 // The author's settings the page keeps beside the intent (feature locks), kept as given.
 if(author??input.author)header.author=author??input.author;
 validateHeader(header);
 return {header,terrain,terrainFiles,chunks,names:names||{version:1,names:{}},report};
}
