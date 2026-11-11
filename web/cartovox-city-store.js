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
export async function loadCity(id,{worldId=null}={}){
 const query=where(worldId),city=encodeURIComponent(id);
 const read=await answer(await fetch(`/api/cities/${city}${query}`));
 const header=read.document;
 const bytes=async response=>{if(!response.ok)await answer(response);return new Uint8Array(await response.arrayBuffer());};
 const heightGz=await bytes(await fetch(`/api/cities/${city}/terrain${query}`));
 let stored=heightGz.length;
 const chunks=new Map();
 await Promise.all(header.plan.districts.map(async district=>{
  const gz=await bytes(await fetch(`/api/cities/${city}/chunks/${encodeURIComponent(district.id)}${query}`));
  stored+=gz.length;
  chunks.set(district.id,await gunzip(gz));
 }));
 const terrainFiles={height:await gunzip(heightGz),water:read.water};
 if(header.terrain.base){
  const layer=new URLSearchParams({layer:'base',...(worldId?{world_id:worldId}:{})});
  const baseGz=await bytes(await fetch(`/api/cities/${city}/terrain?${layer}`));
  stored+=baseGz.length;
  const {base,...water}=read.water;
  terrainFiles.water=water;
  terrainFiles.base={height:await gunzip(baseGz),water:base||{format:'cartovox-city-water',version:1,bodies:[],cliffs:[]}};
 }
 return {header,terrainFiles,chunks,names:read.names,storedBytes:stored};
}

/** Save a new city. A world's city is stored at <world>/cities/<placeId>/. Returns the saved header. */
export async function createCity(doc,{worldId=null,placeId=null}={}){
 const body={...await packForSave(doc),...(worldId?{world_id:worldId,place_id:placeId}:{})};
 const saved=await answer(await fetch('/api/cities',{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},body:JSON.stringify(body)}));
 return saved.document;
}

/**
 * Save a changed city: the header and the districts named (every district when omitted).
 * Rejects with status 409 when someone else saved since baseRevision.
 */
export async function saveCity(doc,{worldId=null,districts=null}={}){
 const body={...await packForSave(doc,{districts}),base_revision:doc.header.revision,...(worldId?{world_id:worldId}:{})};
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
