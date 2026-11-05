/* SPDX-License-Identifier: MIT
 * CartoVox city engine entry (Delta V15): generateCity(input) → a city document.
 *
 * The stages run through a runner: {plan(input), fill(spec)}. The default runner calls
 * them inline (tests, tools/city_bench.mjs); the city builder passes a worker pool
 * (cartovox-city-pool.js), so the plan runs in one worker and the districts fill in
 * parallel across the pool and come back as transferable chunk bytes. This module
 * imports no planner code itself, so a page can orchestrate without loading the engine.
 */
import {CITY_FORMAT,CITY_VERSION,ENGINE,validateHeader,tileIndex} from './cartovox-city-doc.js';
import {flatField,fieldToDocument,fieldFromDocument} from './cartovox-city-terrain.js';

/** Two minutes for the whole job, as Settlement Studio's worker deadline. */
export const DEADLINE_MS=120000;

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
 * onProgress({stage: 'plan'|'fill'|'assemble', done, total}).
 */
export async function generateCity(input,{onProgress=()=>{},runner=inlineRunner}={}){
 const started=performance.now();
 onProgress({stage:'plan',done:0,total:1});
 const plan=await runner.plan(input);
 const planned=performance.now();
 const total=plan.districts.length;
 let done=0;
 onProgress({stage:'fill',done,total});
 const fills=await Promise.all(plan.districts.map(spec=>runner.fill(spec).then(result=>{onProgress({stage:'fill',done:++done,total});return result;})));
 const filled=performance.now();
 onProgress({stage:'assemble',done:0,total:1});
 const doc=assembleCity(plan,fills);
 doc.report.timings_ms={plan:Math.round(planned-started),fill:Math.round(filled-planned),assemble:Math.round(performance.now()-filled),total:Math.round(performance.now()-started)};
 onProgress({stage:'assemble',done:1,total:1});
 return doc;
}

/** Put the planned districts' fills together into one document. */
export function assembleCity(plan,fills){
 const {input,intent}=plan,recipe=input.recipe,population=recipe.settlement.population;
 const fabric=union(fills.map(f=>f.bbox));
 // The sheet: the built fabric with a margin of countryside round it.
 const pad=Math.max(200,.15*Math.max(fabric[2]-fabric[0],fabric[3]-fabric[1]));
 const extent=[Math.floor(fabric[0]-pad),Math.floor(fabric[1]-pad),Math.ceil(fabric[2]-fabric[0]+2*pad),Math.ceil(fabric[3]-fabric[1]+2*pad)];
 const siteWater=fills.flatMap(f=>f.water);
 let terrain;
 if(input.terrain){
  const given=fieldFromDocument(input.terrain.meta,input.terrain.height,input.terrain.water);
  const known=new Set(given.water.map(w=>w.id));
  terrain=new given.constructor({cellM:given.cellM,cols:given.cols,rows:given.rows,origin:given.origin,height:given.height,
   water:[...given.water,...siteWater.filter(w=>!known.has(w.id))],cliffs:given.cliffs,provenance:given.provenance});
 }else{
  // Owner decision D4: 10 m cells, 5 m for a city under 50,000 people.
  terrain=flatField({extent,cellM:population<50000?5:10,heightM:recipe.settlement.elevation??0,water:siteWater});
 }
 const files=fieldToDocument(terrain);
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
  culture:recipe.settlement.culture?{people:String(recipe.settlement.culture).slice(0,80)}:null,
  style:input.style,
  terrain:files.meta,
  recipe,
  intent,
  plan:{footprint:fills.map(f=>f.footprint).filter(r=>r.length>=3),arterials:{nodes:[],edges:[],ports:[]},districts,walls:[],
   bridges:fills.flatMap(f=>f.bridges),harbours:[]},
  index:tileIndex(districts),
  stats:{districts:districts.length,...counts,people:Math.min(population,people)},
  diagnostics:fills.flatMap(f=>f.report.notes||[]),
  revision:0,
 };
 validateHeader(header);
 return {header,terrain,terrainFiles:{height:files.height,water:files.water},chunks,names:{version:1,names:{}},
  report:{districts:fills.map(f=>({district:f.district,...f.report}))}};
}
