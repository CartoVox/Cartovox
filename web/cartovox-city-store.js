/* SPDX-License-Identifier: MIT
 * CartoVox city documents on the server (Delta V15): the browser side of /api/cities
 * (studio_routes/cities.py). A world's city is addressed by its place id and the world;
 * a blank city by the id the server gave it.
 */
import {gunzip,packForSave} from './cartovox-city-doc.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

function token(){return document.querySelector('meta[name="atlas-session-token"]')?.content||'';}

async function answer(response){
 const body=await response.json().catch(()=>({}));
 if(!response.ok)throw Object.assign(Error(body.error||t('The server answered {status}.',{status:response.status})),{status:response.status});
 return body;
}
const where=worldId=>worldId?`?world_id=${encodeURIComponent(worldId)}`:'';

export async function buildingOccupants(id,anchor,{district,worldId,format='card'}={}){
 const query=new URLSearchParams(where(worldId));
 if(district)query.set('district',district);
 query.set('lang',document.documentElement.lang||'en');
 query.set('format',format);
 const response=await fetch(`/api/cities/${encodeURIComponent(id)}/buildings/${encodeURIComponent(anchor)}/occupants?${query}`);
 const card=await answer(response);
 if(format==='card'){
  const url=new URL(response.url);
  url.searchParams.set('format','pdf');
  card.pdf=url.href;
 }
 return card;
}

/** Saved cities: a world's when worldId is given, otherwise the blank cities. */
export async function listCities({worldId=null}={}){
 const query=where(worldId);
 return (await answer(await fetch(`/api/cities${query}`))).cities;
}

/**
 * Fetch a whole document: {header, terrainFiles: {height, water, base?}, chunks: Map,
 * names, storedBytes}. A city with terrain edits brings the ground under them as
 * terrainFiles.base ({height, water}), which every replan applies the edits to.
 */
export async function loadCity(id,{worldId=null,missingOk=false}={}){
 const query=where(worldId),city=encodeURIComponent(id);
 const documentQuery=new URLSearchParams(query);
 if(missingOk&&worldId)documentQuery.set('missing','empty');
 const read=await answer(await fetch(`/api/cities/${city}?${documentQuery}`));
 const header=read.document;
 if(missingOk&&!header)return null;
 const layer=new URLSearchParams({layer:'base',...(worldId?{world_id:worldId}:{})});
 const compressed=async response=>{
  const part=await response;
  if(!part.ok)await answer(part);
  const bytes=new Uint8Array(await part.arrayBuffer());
  return {data:await gunzip(bytes),size:bytes.length};
 };
 const [height,baseHeight,districts]=await Promise.all([
  compressed(fetch(`/api/cities/${city}/terrain${query}`)),
  header.terrain.base?compressed(fetch(`/api/cities/${city}/terrain?${layer}`)):null,
  Promise.all(header.plan.districts.map(async district=>[
   district.id,await compressed(fetch(`/api/cities/${city}/chunks/${encodeURIComponent(district.id)}${query}`)),
  ])),
 ]);
 const terrainFiles={height:height.data,water:read.water};
 if(baseHeight){
  const {base,...water}=read.water;
  terrainFiles.water=water;
  terrainFiles.base={height:baseHeight.data,water:base||{format:'cartovox-city-water',version:1,bodies:[],cliffs:[]}};
 }
 const storedBytes=districts.reduce((sum,[,part])=>sum+part.size,height.size+(baseHeight?.size||0));
 const chunks=new Map(districts.map(([id,part])=>[id,part.data]));
 return {header,terrainFiles,chunks,names:read.names,storedBytes};
}

/** Save a new city. A world's city is stored at <world>/cities/<placeId>/. Returns the saved header.
    `gazetteer` (Markdown) is kept beside it as gazetteer.md. */
export async function createCity(doc,{worldId=null,placeId=null,gazetteer=null}={}){
 const body={...await packForSave(doc),...(worldId?{world_id:worldId,place_id:placeId}:{}),...(typeof gazetteer==='string'?{gazetteer}:{})};
 const saved=await answer(await fetch('/api/cities',{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(body)}));
 return saved.document;
}

/**
 * Save a changed city: the header and the districts named (every district when omitted).
 * Rejects with status 409 when someone else saved since baseRevision.
 */
export async function saveCity(doc,{worldId=null,districts=null,gazetteer=null}={}){
 const body={...await packForSave(doc,{districts}),base_revision:doc.header.revision,...(worldId?{world_id:worldId}:{}),...(typeof gazetteer==='string'?{gazetteer}:{})};
 const saved=await answer(await fetch(`/api/cities/${encodeURIComponent(doc.header.id)}`,{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(body)}));
 return saved.document;
}

/** Move a city to its library's Trash. */
export async function trashCity(id,{worldId=null}={}){
 await answer(await fetch(`/api/cities/${encodeURIComponent(id)}/trash`,{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(worldId?{world_id:worldId}:{})}));
}

/** The site a world's place offers a city (GET /api/worlds/{id}/places/{pid}/city-site). */
export async function citySite(worldId,placeId,{extentM=null,cellM=null,region=null}={}){
 const params=new URLSearchParams();
 if(extentM)params.set('extent_m',String(extentM));
 if(cellM)params.set('cell_m',String(cellM));
 if(region)params.set('region',region);
 const query=params.size?`?${params}`:'';
 return answer(await fetch(`/api/worlds/${encodeURIComponent(worldId)}/places/${encodeURIComponent(placeId)}/city-site${query}`));
}
