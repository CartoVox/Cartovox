/* SPDX-License-Identifier: MIT. Atlas native worker protocol, September 2026. */
import {generate,renderScene,CATALOG,VERSION} from './atlas-settlement.js';
import {agricultureReport} from './atlas-settlement-land.js';
import {readRecipeUrl,recipeUrl,tile,pyramid} from './atlas-settlement-io.js';
import {validateEditableScene} from './atlas-settlement-edit.js';
let completed;
self.onmessage=async event=>{
 const request=event.data;
 try{
  let response;
  switch(request.action){
   case 'generate':{const candidate=generate(request.recipe);completed=candidate;response=candidate;break;}
   case 'edit-scene':{
    const scene=validateEditableScene(request.scene),svg=renderScene(scene),prior=request.metadata||{};
    const diagnostics=(prior.diagnostics||[]).filter(note=>!String(note).startsWith('Local farmland covers'));
    const metadata={...prior,diagnostics,agriculture:agricultureReport(scene.recipe,scene.features),schema_version:1,generator:{id:'atlas-native',version:VERSION},coordinate_system:'local_metres_y_down',coordinate_units:'metres',atlas_generator:{version:1,engine_id:'atlas-native',engine_version:VERSION,recipe:scene.recipe},authoring:{version:1,revision:(prior.authoring?.revision||0)+1,feature_count:scene.features.length,ordinary_buildings:scene.features.filter(f=>['house','shanty'].includes(f.properties.kind)).length,updated_at:new Date().toISOString()}};
    const candidate={source:{format:'atlas-settlement-source',version:1,svg,geojson:{type:'FeatureCollection',metadata,features:scene.features}},semantic:scene,diagnostics:{kind:scene.recipe.engine==='village'||scene.recipe.engine==='auto'&&scene.recipe.settlement.population<=1000?'village':'settlement'}};
    if(new TextEncoder().encode(JSON.stringify(candidate.source)).length>48*1024*1024)throw Error('Edited source exceeds 48 MiB. Reduce artwork detail or map size.');
    completed=candidate;response=candidate;break;
   }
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
