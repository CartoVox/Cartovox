/* SPDX-License-Identifier: MIT
 * An author's city drawn for the World map (Delta V15), in a worker.
 *
 * {action: 'load', payload: {key, header, terrain, chunks}} → {districts}
 * {action: 'draw', payload: {key, side, style, stage}}             → {bitmap, square, ms}
 *
 * The city's districts are painted through the city's own paint layer
 * (cartovox-city-paint.js), the art its tiles carry, onto a transparent canvas
 * that covers the city's tile square (cartovox-city-tiles.js tileSquare): the
 * world map's own ground and water show round the town, as they do round a
 * world-drawn plan.
 */
import {loadDocView,tileSquare} from './cartovox-city-tiles.js';
import {paint,drawOps,lodFor} from './cartovox-city-paint.js';
import {LAYERS,styleFor} from './cartovox-city-art-styles.js';
import {datedStages} from './cartovox-city-growth-view.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

const views=new Map();
const KEEP=3;

// Build this only on the first look back. Keep row numbers and dated
// overlays, not a second copy of every building ring or a second city.
function past(view,k){
 if(!view.history){
  const index=new Map(),read=datedStages(view,{index});
  const stages=read.stages.map((stage,i)=>({...stage,ruins:read.burntAt(i),markets:read.marketsAt(i)}));
  view.history={index,stages};
 }
 return {index:view.history.index,stage:view.history.stages[k]};
}

function overlays(ops,stage,style){
 const {ink,wards,lot}=styleFor(style);
 for(const {site,ring} of stage.markets){
  ops.push({layer:LAYERS.blockDetail,kind:'polygons',fill:ring===site?null:wards.market||lot,
   stroke:ink,width:.45,minPx:1,source:{rings:[ring]}});
 }
 if(stage.ruins.length)ops.push({layer:LAYERS.symbols,kind:'polygons',fill:ink,alpha:.55,source:{rings:stage.ruins}});
 for(const wall of stage.walls){
  const line=wall.ring||wall.circuit||wall.points||wall.polygon||wall.line;
  if(line)ops.push({layer:LAYERS.walls,kind:wall.line?'lines':'polygons',stroke:ink,width:3,minPx:1.5,source:{rings:[line]}});
 }
}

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
   const ops=[],style=payload.style||'plan';
   const k=payload.stage;
   const history=Number.isInteger(k)&&k<view.header.plan.growth.stages.length-1?past(view,k):null;
   for(const district of view.header.plan.districts){
    const chunk=view.chunks.get(district.id);
    if(!chunk)continue;
    if(!history)ops.push(...paint(chunk,style,lod,box));
    else{
     const rows=history.index.get(district.id);
     // Dated lamps and stairs must never enter the present's art cache.
     const visible=(cls,i)=>rows[cls][i]<=k;
     ops.push(...paint({...chunk,art:{}},style,lod,box,{visible}));
    }
   }
   if(history)overlays(ops,history.stage,style);
   const canvas=new OffscreenCanvas(side,side),ctx=canvas.getContext('2d');
   drawOps(ctx,ops,{box,scale:side/square});
   const bitmap=canvas.transferToImageBitmap();
   self.postMessage({id,result:{bitmap,square:[sx,sy,square],ms:performance.now()-started}},[bitmap]);
   return;
  }
  throw Error('Unknown city map operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
