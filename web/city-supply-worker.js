/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the food and water readings off the page's thread (Delta V15).
 *
 * A million-person city's countryside and water network take seconds to read
 * (city-supply.js); this worker reads them so the map keeps moving meanwhile.
 *
 * {id, what: 'food'|'water', doc: {header, chunks: Map(id → raw chunk), height, water}}
 *   → {id, result} (foodAndFields' or waterNetwork's answer) | {id, error}
 */
import {foodAndFields,waterNetwork} from './city-supply.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';

self.onmessage=({data})=>{
 const {id,what,doc}=data||{};
 try{
  const terrain=fieldFromDocument(doc.header.terrain,doc.height,doc.water);
  const city={header:doc.header,chunks:doc.chunks,terrain};
  const result=what==='food'?foodAndFields(city):waterNetwork(city);
  self.postMessage({id,result});
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
