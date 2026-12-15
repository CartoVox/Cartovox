/* SPDX-License-Identifier: MIT
 * The tilted city's camera (Delta V15), in its own worker: it holds the preview's sheet
 * (the plan and its heights, drawn by the tile workers) and tilts and turns it on demand,
 * so a drag on the picture costs a projection and never a redraw of the plan. A picture
 * being saved is drawn from a second, larger sheet held beside it.
 *
 * {action: 'sheet', payload: {key, slot, width, height, mpp, pixels, ground, lift, kind, faces}} → {key}
 * {action: 'project', payload: {key, pitch, turn, relief, raise, over}} → {bitmap, width, height, ms}
 * {action: 'png', payload: {key, pitch, turn, relief, raise, over}} → {bytes, width, height, ms}
 */
import {projectCity} from './cartovox-city-oblique.js';
import {encodePng} from './cartovox-city-art-png.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

// One sheet a slot: 'preview' and 'save'.
const sheets=new Map();

self.onmessage=async event=>{
 const {id,action,payload}=event.data||{};
 try{
  if(action==='sheet'){
   sheets.set(payload.slot||'preview',payload);
   self.postMessage({id,result:{key:payload.key}});
   return;
  }
  const sheet=[...sheets.values()].find(held=>held.key===payload.key);
  if(!sheet)throw Error(t('The tilted view has no picture to turn yet.'));
  const picture=projectCity(sheet,payload);
  if(action==='project'){
   const canvas=new OffscreenCanvas(picture.width,picture.height);
   canvas.getContext('2d').putImageData(new ImageData(picture.rgba,picture.width,picture.height),0,0);
   const bitmap=canvas.transferToImageBitmap();
   self.postMessage({id,result:{bitmap,width:picture.width,height:picture.height,ms:picture.ms,
    camera:picture.camera,pitch:picture.pitch,turn:picture.turn,corner:picture.corner}},[bitmap]);
   return;
  }
  if(action==='png'){
   const bytes=await encodePng(picture.width,picture.height,picture.rgba);
   // A saved picture's sheet is drawn for it alone.
   if(sheets.get('save')===sheet)sheets.delete('save');
   self.postMessage({id,result:{bytes,width:picture.width,height:picture.height,ms:picture.ms,
    camera:picture.camera,pitch:picture.pitch,turn:picture.turn,corner:picture.corner}},[bytes.buffer]);
   return;
  }
  throw Error('Unknown tilted view operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
