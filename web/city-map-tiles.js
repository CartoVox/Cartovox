/* SPDX-License-Identifier: MIT
 * An author's city on the World map (Delta V15): the page half of
 * city-map-worker.js. map-town-plans.js imports this module the first time
 * a city document comes close enough to draw, so nothing of it loads with
 * the Library.
 *
 * drawCity({worldId, placeId, revision, side}) → {bitmap, extent}
 *   reads the city once per revision (cartovox-city-store.js loadCity),
 *   hands it to one worker and draws its districts `side` pixels across the
 *   square the city's tiles cover; `extent` is that square in the city's
 *   frame metres (x east, y south of the town), as a town plan drawing's is.
 */
import {WorkerPool} from './cartovox-city-pool.js';
import {loadCity} from './cartovox-city-store.js';

let pool=null;
const loaded=new Map();
const KEEP=3;

function workers(){
 pool=pool||new WorkerPool(new URL('./city-map-worker.js',import.meta.url),{size:1,name:'city-map'});
 return pool;
}

async function ensure(worldId,placeId,revision){
 const key=`${worldId}|${placeId}|${revision}`;
 if(!loaded.has(key)){
  const reading=(async()=>{
   const city=await loadCity(placeId,{worldId});
   const chunks={};
   for(const [id,bytes] of city.chunks)chunks[id]=bytes;
   await workers().run('load',{key,header:city.header,terrain:{height:city.terrainFiles.height,water:city.terrainFiles.water},chunks});
   return city.header;
  })();
  loaded.set(key,reading);
  reading.catch(()=>loaded.delete(key));
  while(loaded.size>KEEP)loaded.delete(loaded.keys().next().value);
 }
 return {key,header:await loaded.get(key)};
}

export async function drawCity({worldId,placeId,revision,side,style='plan',stage=null}){
 const {key}=await ensure(worldId,placeId,revision);
 const {bitmap,square}=await workers().run('draw',{key,side,style,stage});
 return {bitmap,extent:{x:square[0],y:square[1],width:square[2],height:square[2]}};
}

/** Stop the worker (the world closed). */
export function closeCityMaps(){
 pool?.terminate();
 pool=null;
 loaded.clear();
}
