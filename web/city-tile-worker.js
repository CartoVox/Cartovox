/* SPDX-License-Identifier: MIT
 * CartoVox city tile worker (Delta V15), one of a pool (cartovox-city-pool.js).
 *
 * {action: 'load', payload: {header, terrain: {height, water}, chunks: {id: bytes}}} → {districts}
 * {action: 'tile', payload: {z, x, y, style}} → {bitmap, ms}, the bitmap transferred
 * {action: 'pick', payload: {point, reach}}    → {id, district, cls, serial} or null
 */
import {loadDocView,renderTile} from './cartovox-city-tiles.js';
import {pick} from './cartovox-city-index.js';
import {featureId} from './cartovox-city-doc.js';

let view=null;

self.onmessage=event=>{
 const {id,action,payload}=event.data||{};
 try{
  if(action==='load'){
   view=loadDocView(payload.header,payload);
   self.postMessage({id,result:{districts:view.chunks.size}});
   return;
  }
  if(!view)throw Error('Open a city first.');
  if(action==='tile'){
   const started=performance.now();
   const bitmap=renderTile(view,payload.z,payload.x,payload.y,payload.style);
   self.postMessage({id,result:{bitmap,ms:performance.now()-started}},[bitmap]);
   return;
  }
  if(action==='pick'){
   let found=null;
   for(const [district,chunk] of view.chunks){
    const hit=pick(chunk,payload.point,payload.reach??2);
    if(hit){found={id:featureId(district,hit.cls,hit.serial),district,cls:hit.cls,serial:hit.serial};break;}
   }
   self.postMessage({id,result:found});
   return;
  }
  throw Error('Unknown tile operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
