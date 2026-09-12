/* SPDX-License-Identifier: MIT. Atlas native worker protocol, September 2026. */
import {generate,renderScene,CATALOG} from './atlas-settlement.js';
import {readRecipeUrl,recipeUrl,tile,pyramid} from './atlas-settlement-io.js';
let completed;
self.onmessage=async event=>{
 const request=event.data;
 try{
  let response;
  switch(request.action){
   case 'generate':{const candidate=generate(request.recipe);completed=candidate;response=candidate;break;}
   case 'catalog':response={catalog:CATALOG};break;
   case 'url':response={recipe:await readRecipeUrl(request.url)};break;
   case 'url-export':response={url:await recipeUrl(request.recipe,request.base)};break;
   case 'render-scene':response={svg:renderScene(request.scene,{palette:request.palette,skin:request.skin})};break;
   case 'tile':if(!completed)throw Error('Generate a settlement first.');response=tile(completed.source,request.z,request.x,request.y);break;
   case 'tile-pack':if(!completed)throw Error('Generate a settlement first.');response=await pyramid(completed.source,request.z);break;
   default:throw Error('Unknown settlement operation.');
  }
  self.postMessage({id:request.id,action:request.action,...response},response.archive?[response.archive]:[]);
 }catch(error){self.postMessage({id:request.id,error:String(error.message||error)});}
};
