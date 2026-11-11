/* SPDX-License-Identifier: MIT
 * An author's city drawn for the World map (Delta V15), in a worker.
 *
 * {action: 'load', payload: {key, header, terrain, chunks}} → {districts}
 * {action: 'draw', payload: {key, side, style}}             → {bitmap, square, ms}
 *
 * The city's districts are painted through the city's own paint layer
 * (cartovox-city-paint.js), the art its tiles carry, onto a transparent canvas
 * that covers the city's tile square (cartovox-city-tiles.js tileSquare): the
 * world map's own ground and water show round the town, as they do round a
 * world-drawn plan.
 */
import {loadDocView,tileSquare} from './cartovox-city-tiles.js';
import {paint,drawOps,lodFor} from './cartovox-city-paint.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

const views=new Map();
const KEEP=3;

self.onmessage=event=>{
 const {id,action,payload}=event.data||{};
 try{
  if(action==='load'){
   views.delete(payload.key);
   views.set(payload.key,loadDocView(payload.header,payload));
   while(views.size>KEEP)views.delete(views.keys().next().value);
   self.postMessage({id,result:{districts:payload.header.plan.districts.length}});
   return;
  }
  if(action==='draw'){
   const view=views.get(payload.key);
   if(!view)throw Error(t('Open the city first.'));
   const started=performance.now();
   const [sx,sy,square]=tileSquare(view.header);
   const side=Math.max(64,Math.min(8192,Math.round(payload.side)));
   const box=[sx,sy,sx+square,sy+square],lod=lodFor(square/side);
   const ops=[];
   for(const district of view.header.plan.districts){
    const chunk=view.chunks.get(district.id);
    if(chunk)ops.push(...paint(chunk,payload.style||'plan',lod,box));
   }
   const canvas=new OffscreenCanvas(side,side),ctx=canvas.getContext('2d');
   drawOps(ctx,ops,{box,scale:side/square});
   const bitmap=canvas.transferToImageBitmap();
   self.postMessage({id,result:{bitmap,square:[sx,sy,square],ms:performance.now()-started}},[bitmap]);
   return;
  }
  throw Error('Unknown city map operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
