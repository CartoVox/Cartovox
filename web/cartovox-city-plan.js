/* SPDX-License-Identifier: MIT
 * CartoVox city planning stage (Delta V15): a city input in, the districts to fill out.
 *
 * Phase 0 has one district equal to the whole town. The footprint, arterial and district
 * stages (cartovox-city-footprint.js, -arterials.js, -districts.js) replace the body of
 * planCity; its input and output shapes are the frozen v1 interface.
 */
import {validateRecipe} from './cartovox-settlement.js';
import {LIMITS} from './cartovox-city-doc.js';

/* The recipe validator caps population at today's Settlement Studio limit; the city's own
   cap is checked here and the rest of the recipe is checked by that validator. */
const STUDIO_POPULATION=200000;

const isObject=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);

/** A short, deterministic hash of a string, for district seeds. */
function hash32(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h>>>0;
}
/** A district's seed: hash(city seed, district id), below 2^31 like every seed. */
export function districtSeed(citySeed,district){return hash32(`${citySeed>>>0}:${district}`)%2147483648;}

/**
 * Check a city input and return a clean copy.
 * {version: 1, recipe, id?, name?, site?, terrain?, intent?, style?}
 *  - recipe: today's settlement recipe v1, population 1 to 2,000,000;
 *  - site: the frame.site the city-site endpoint returns, or null for a blank city;
 *  - terrain: a field in document form ({meta, height, water}, cartovox-city-terrain.js), or null.
 */
export function validateCityInput(input){
 if(!isObject(input)||input.version!==1)throw Error('Use city input version 1.');
 for(const key of Object.keys(input))if(!['version','recipe','id','name','site','terrain','intent','style'].includes(key))throw Error('Unknown city option: '+key);
 if(!isObject(input.recipe)||!isObject(input.recipe.settlement))throw Error('A city input carries a settlement recipe.');
 const population=input.recipe.settlement.population;
 if(!Number.isInteger(population)||population<1||population>LIMITS.population)throw Error(`Population must be a whole number from 1 to ${LIMITS.population.toLocaleString('en')}.`);
 const checked=validateRecipe({...input.recipe,settlement:{...input.recipe.settlement,population:Math.min(population,STUDIO_POPULATION)}});
 if(checked.engine==='castle')throw Error('A castle on its own is planned in Settlement Studio.');
 if((checked.planner??'blocks')!=='blocks')throw Error('Cities use the blocks street planner.');
 const recipe={...checked,settlement:{...checked.settlement,population}};
 for(const polygon of recipe.settlement.coastlineGeometry||[]){
  if(!Array.isArray(polygon)||polygon.length<3||polygon.length>10000)throw Error('A water polygon needs 3-10,000 points.');
  for(const p of polygon){const x=Array.isArray(p)?p[0]:p?.x,y=Array.isArray(p)?p[1]:p?.y;if(!Number.isFinite(x)||!Number.isFinite(y))throw Error('A water point is two numbers.');}
 }
 const name=input.name??recipe.settlement.name;
 if(typeof name!=='string'||!name.trim()||name.length>LIMITS.name)throw Error('A city name is 1-80 characters.');
 if(input.id!==undefined&&(typeof input.id!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(input.id)))throw Error('A city id is 1-80 letters, digits, ., - or _.');
 if(input.site!==undefined&&input.site!==null&&!isObject(input.site))throw Error('A city site is an object.');
 if(input.terrain!==undefined&&input.terrain!==null&&!(isObject(input.terrain)&&isObject(input.terrain.meta)))throw Error('City terrain is a field in document form.');
 if(input.intent!==undefined&&!isObject(input.intent))throw Error('City intent is an object.');
 if(input.style!==undefined&&!isObject(input.style))throw Error('City style is an object.');
 return {version:1,recipe,id:input.id??'unsaved',name:name.trim(),site:input.site??null,terrain:input.terrain??null,
  intent:input.intent??null,style:input.style??{palette:'plan'}};
}

/** The empty intent a city starts from (§5.2). */
export function emptyIntent(){
 return {eras:[],arterials:[],districts:[],walls:[],plazas:[],landmarks:[],terrainEdits:[]};
}

/**
 * Plan a city: which districts to fill and with what. Phase 0: one district, `d1`, the
 * whole town, filled with the city seed so it is the town today's engine plans.
 * Returns {input, intent, districts: [fill spec]}.
 */
export function planCity(raw){
 const input=validateCityInput(raw);
 const intent=input.intent?{...emptyIntent(),...input.intent}:emptyIntent();
 const districts=[{district:'d1',type:'town',seed:input.recipe.seed>>>0,recipe:input.recipe,boundary:null,pattern:input.recipe.layout||'auto',density:1,ports:[]}];
 return {input,intent,districts};
}
