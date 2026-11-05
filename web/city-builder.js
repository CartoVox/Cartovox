/* SPDX-License-Identifier: MIT
 * CartoVox city builder page (Delta V15, Phase 0): open or generate a city document,
 * pan and zoom it through tiles, and read its statistics.
 *
 * The engine runs on a pool of city-worker.js workers and the tiles on a pool of
 * city-tile-worker.js workers; this page only orchestrates (cartovox-city.js) and
 * composites (city-view.js).
 */
import {WorkerPool,poolRunner,defaultPoolSize} from './cartovox-city-pool.js';
import {generateCity,DEADLINE_MS} from './cartovox-city.js';
import {fieldToDocument,fieldFromSite} from './cartovox-city-terrain.js';
import {listCities,loadCity,createCity,saveCity,citySite} from './cartovox-city-store.js';
import {CityView} from './city-view.js';

const node=id=>document.getElementById(id);
const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 return live?live.t(key,values):key.replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=value=>Number(value).toLocaleString(document.documentElement.lang||undefined);
const status=text=>{node('city-status').textContent=text;};

const params=new URLSearchParams(location.search);
const state={doc:null,worldId:params.get('world_id')||null,placeId:params.get('place')||null,site:null,busy:false,saved:true,timings:null,storedBytes:null};
let engine=new WorkerPool(new URL('./city-worker.js',import.meta.url),{name:'city-engine'});
const tiles=new WorkerPool(new URL('./city-tile-worker.js',import.meta.url),{name:'city-tiles',size:Math.max(1,Math.min(defaultPoolSize(),4))});
const view=new CityView(node('city-view'),{pool:tiles});

const LOD_NAMES={overview:()=>t('Overview'),blocks:()=>t('Blocks'),buildings:()=>t('Buildings'),full:()=>t('Full detail')};

function controls(){
 const busy=state.busy;
 for(const id of ['city-generate','city-name','city-population','city-seed','city-water'])node(id).disabled=busy;
 node('city-cancel').disabled=!busy;
 node('city-save').disabled=busy||!state.doc;
 node('city-open').disabled=busy||!node('city-saved').value;
 node('city-fit').disabled=!state.doc;
 node('city-generate').setAttribute('aria-busy',String(busy));
}

function showStats(){
 const list=node('city-stats');
 list.replaceChildren();
 const doc=state.doc;
 if(!doc)return;
 const s=doc.header.stats,[,,w,h]=doc.header.frame.extent;
 const rows=[
  [t('People'),number(doc.header.population.placed)],
  [t('Districts'),number(s.districts)],
  [t('Buildings'),number(s.buildings)],
  [t('Plots'),number(s.lots)],
  [t('Blocks'),number(s.blocks)],
  [t('Streets'),number(s.streets)],
  [t('Map size'),t('{width} × {height} km',{width:(w/1000).toFixed(1),height:(h/1000).toFixed(1)})],
 ];
 if(state.timings)rows.push([t('Generated in'),t('{seconds} s',{seconds:(state.timings.total/1000).toFixed(2)})]);
 if(state.storedBytes)rows.push([t('Stored size'),t('{size} MB',{size:(state.storedBytes/1e6).toFixed(1)})]);
 for(const [label,value] of rows){
  const dt=document.createElement('dt'),dd=document.createElement('dd');
  dt.textContent=label;dd.textContent=value;
  list.append(dt,dd);
 }
}

function showScale(){
 if(!state.doc){node('city-scale').textContent='';return;}
 const {mpp,lod}=view.viewport;
 node('city-scale').textContent=t('{metres} m a pixel · {detail}',{metres:mpp<1?mpp.toFixed(2):mpp.toFixed(1),detail:LOD_NAMES[lod]()});
}
view.addEventListener('viewport',showScale);

/** Hand a document to the tile workers and show it. */
async function show(doc){
 state.doc=doc;
 const chunks={};
 for(const [id,bytes] of doc.chunks)chunks[id]=bytes;
 await tiles.broadcast('load',{header:doc.header,terrain:{height:doc.terrainFiles.height,water:doc.terrainFiles.water},chunks});
 node('city-empty').hidden=true;
 view.open(doc.header);
 showStats();
 showScale();
 controls();
}

async function work(task){
 state.busy=true;controls();
 try{await task();}
 catch(error){if(!error.cancelled)status(t('Something went wrong: {error}',{error:error.message||String(error)}));}
 finally{state.busy=false;controls();}
}

function recipeFromForm(){
 const water=node('city-water').value;
 const population=Math.round(Number(node('city-population').value));
 const seed=Math.round(Number(node('city-seed').value));
 const name=node('city-name').value.trim()||'City';
 const recipe={version:1,engine:'auto',seed,settlement:{name,population,temple:true,plaza:true}};
 if(water!=='none')recipe.waterSystem={version:1,basis:'authored',surface:water,bearingDeg:30};
 return recipe;
}

async function generate(recipe,{site=null,terrain=null}={}){
 await work(async()=>{
  const population=recipe.settlement.population;
  if(!Number.isInteger(population)||population<1||population>2000000){status(t('Choose a population from 1 to 2,000,000.'));return;}
  status(t('Planning the city…'));
  const timer=setTimeout(()=>cancel(t('Planning took longer than two minutes, so it was stopped.')),DEADLINE_MS);
  try{
   const doc=await generateCity({version:1,recipe,name:recipe.settlement.name,site,terrain},{runner:poolRunner(engine),
    onProgress:({stage,done,total})=>{if(stage==='fill')status(t('Filling districts: {done} of {total}',{done,total}));}});
   state.timings=doc.report.timings_ms;state.storedBytes=null;state.saved=false;
   status(t('Drawing the city…'));
   await show(doc);
   status(t('Planned {people} people in {seconds} s. Save the city to keep it.',{people:number(doc.header.population.placed),seconds:(doc.report.timings_ms.total/1000).toFixed(2)}));
  }finally{clearTimeout(timer);}
 });
}

function cancel(message){
 engine.terminate();
 engine=new WorkerPool(new URL('./city-worker.js',import.meta.url),{name:'city-engine'});
 status(message||t('Stopped.'));
}

async function refreshSaved(select=null){
 const list=node('city-saved');
 let cities=[];
 try{cities=await listCities({worldId:state.worldId});}catch(error){status(t('Could not list saved cities: {error}',{error:error.message}));}
 list.replaceChildren();
 if(!cities.length){
  const empty=document.createElement('option');
  empty.value='';empty.textContent=t('No saved cities yet');empty.dataset.i18n='No saved cities yet';
  list.append(empty);
 }
 for(const city of cities){
  const option=document.createElement('option');
  option.value=city.id;
  option.textContent=t('{name} · {people} people',{name:city.name,people:number(city.population)});
  list.append(option);
 }
 if(select)list.value=select;
 controls();
}

async function open(id){
 await work(async()=>{
  status(t('Opening the city…'));
  const loaded=await loadCity(id,{worldId:state.worldId});
  state.timings=null;state.storedBytes=loaded.storedBytes;state.saved=true;
  await show(loaded);
  status(t('Opened {name}.',{name:loaded.header.name}));
 });
}

async function save(){
 await work(async()=>{
  const doc=state.doc;
  status(t('Saving the city…'));
  try{
   doc.header=doc.header.id==='unsaved'||!doc.header.revision
    ?await createCity(doc,{worldId:state.worldId,placeId:state.placeId})
    :await saveCity(doc,{worldId:state.worldId});
  }catch(error){
   if(error.status===409){status(t('This city was saved from another window. Open it again to see that version.'));return;}
   throw error;
  }
  state.saved=true;
  view.refresh(doc.header);
  await refreshSaved(doc.header.id);
  status(t('Saved {name}.',{name:doc.header.name}));
 });
}

/* A place in a world: its site, its recipe, then the plan. */
async function planFromWorld(){
 await work(async()=>{
  status(t('Reading the ground at this place…'));
  state.site=await citySite(state.worldId,state.placeId);
 });
 if(!state.site)return;
 const recipe=state.site.recipe;
 node('city-name').value=recipe.settlement.name;
 node('city-population').value=String(recipe.settlement.population);
 node('city-seed').value=String(recipe.seed);
 const field=await fieldFromSite(state.site);
 const files=fieldToDocument(field);
 await generate(recipe,{site:state.site.site,terrain:{meta:files.meta,height:files.height,water:files.water}});
}

node('city-new').addEventListener('submit',event=>{event.preventDefault();generate(recipeFromForm());});
node('city-cancel').addEventListener('click',()=>cancel());
node('city-save').addEventListener('click',save);
node('city-open').addEventListener('click',()=>{if(node('city-saved').value)open(node('city-saved').value);});
node('city-saved').addEventListener('change',controls);
node('city-zoom-in').addEventListener('click',()=>view.zoomBy(1.5));
node('city-zoom-out').addEventListener('click',()=>view.zoomBy(1/1.5));
node('city-fit').addEventListener('click',()=>view.fit());
node('city-view').addEventListener('keydown',event=>{if(view.handleKey(event))event.preventDefault();});
addEventListener('beforeunload',event=>{if(state.doc&&!state.saved){event.preventDefault();event.returnValue='';}});

// For journeys and the frame-time probe: the view and the open document.
globalThis.CartoVoxCityBuilder={view,state,tiles,get engine(){return engine;}};

controls();
await refreshSaved(params.get('city'));
if(params.get('city'))await open(params.get('city'));
else if(state.worldId&&state.placeId)await planFromWorld();
