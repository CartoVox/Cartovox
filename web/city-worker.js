/* SPDX-License-Identifier: MIT
 * CartoVox city engine worker (Delta V15), one of a pool (cartovox-city-pool.js).
 *
 * {id, action: 'plan', payload: city input}    → {id, result: plan}
 * {id, action: 'fill', payload: district spec}  → {id, result: fill}, chunk bytes transferred
 * {id, action: 'generate', payload: city input} → {id, result: document}, every buffer transferred
 * Progress arrives as {id, progress: {stage, done, total}}.
 */
import {planCity} from './cartovox-city-plan.js';
import {fillDistrictBytes} from './cartovox-city-fill.js';
import {generateCity} from './cartovox-city.js';

self.onmessage=async event=>{
 const {id,action,payload}=event.data||{};
 try{
  if(action==='plan'){
   const plan=planCity(payload);
   // A city planned by districts carries its ground; the heights travel, not a copy.
   self.postMessage({id,result:plan},plan.terrain?[plan.terrain.height.buffer]:[]);
   return;
  }
  if(action==='fill'){
   const result=await fillDistrictBytes(payload);
   self.postMessage({id,result},[result.bytes.buffer]);
   return;
  }
  if(action==='generate'){
   const doc=await generateCity(payload,{onProgress:progress=>self.postMessage({id,progress})});
   const transfer=[doc.terrainFiles.height.buffer,...[...doc.chunks.values()].map(bytes=>bytes.buffer)];
   // A TerrainField is rebuilt from its files on the other side; its class does not clone.
   const {terrain,...rest}=doc;
   self.postMessage({id,result:rest},transfer);
   return;
  }
  throw Error('Unknown city operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
