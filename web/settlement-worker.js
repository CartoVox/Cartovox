/* SPDX-License-Identifier: MIT. CartoVox native worker protocol, September 2026. */
import {generate,renderScene,CATALOG,VERSION,waterReport} from './cartovox-settlement.js';
import {agricultureReport} from './cartovox-settlement-land.js';
import {foodReport} from './cartovox-settlement-food.js';
import {waterNetworkReport} from './cartovox-settlement-conduits.js';
import {terraceReport} from './cartovox-settlement-terraces.js';
import {readRecipeUrl,recipeUrl,tile,pyramid} from './cartovox-settlement-io.js';
import {validateEditableScene} from './cartovox-settlement-edit.js';
import {plannerKind} from './cartovox-settlement-castle.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
let completed;
self.onmessage=async event=>{
 const request=event.data;
 try{
  let response;
  switch(request.action){
   case 'generate':{if(request.previousScene)validateEditableScene(request.previousScene);const candidate=generate(request.recipe,{previousScene:request.previousScene});completed=candidate;response=candidate;break;}
   case 'edit-scene':{
    const scene=validateEditableScene(request.scene),svg=renderScene(scene),prior=request.metadata||{};
    const water=waterReport(scene.recipe,scene.features),diagnostics=(prior.diagnostics||[]).filter(note=>!String(note).startsWith('Local farmland covers')&&!String(note).startsWith('No visible water source')&&!String(note).startsWith('Estimated groundwater capacity'));
    if(water.status==='no-visible-source')diagnostics.push('No visible water source supports this settlement. Add a river, lake, pond, spring, well or cistern.');
    if(water.status==='groundwater-capacity-gap')diagnostics.push('Estimated groundwater capacity is below the settlement water-demand assumption.');
    const metadata={...prior,diagnostics,agriculture:agricultureReport(scene.recipe,scene.features),food:foodReport(scene.recipe,scene.features),water,water_network:waterNetworkReport(scene.recipe,scene.features),schema_version:1,generator:{id:'cartovox-native',version:VERSION},coordinate_system:'local_metres_y_down',coordinate_units:'metres',cartovox_generator:{version:1,engine_id:'cartovox-native',engine_version:VERSION,recipe:scene.recipe},authoring:{version:1,revision:(prior.authoring?.revision||0)+1,feature_count:scene.features.length,ordinary_buildings:scene.features.filter(f=>['house','shanty'].includes(f.properties.kind)).length,updated_at:new Date().toISOString()}};
    const terraces=terraceReport(scene.features);if(terraces)metadata.terraces=terraces;else delete metadata.terraces;
    const candidate={source:{format:'cartovox-settlement-source',version:1,svg,geojson:{type:'FeatureCollection',metadata,features:scene.features}},semantic:scene,diagnostics:{kind:{village:'village',castle:'castle'}[plannerKind(scene.recipe)]||'settlement',water:metadata.water}};
    // Size-check from the SVG length plus a single JSON pass over the GeoJSON. The old
    // check stringified the whole source a second time purely to measure it, which on a
    // large city meant building and discarding a thirty-megabyte string.
    const sourceBytes=svg.length+JSON.stringify(candidate.source.geojson).length+64;
    if(sourceBytes>48*1024*1024)throw Error(t('Edited source exceeds 48 MiB. Reduce artwork detail or map size.'));
    completed=candidate;response=candidate;break;
   }
   case 'catalog':response={catalog:CATALOG};break;
   case 'url':response={recipe:await readRecipeUrl(request.url)};break;
   case 'url-export':response={url:await recipeUrl(request.recipe,request.base)};break;
   case 'render-scene':response={svg:renderScene(request.scene,{palette:request.palette,skin:request.skin,detailViewport:request.detailViewport})};break;
   case 'tile':if(!completed)throw Error(t('Generate a settlement first.'));response=tile(completed.source,request.z,request.x,request.y,completed.semantic);break;
   case 'tile-pack':if(!completed)throw Error(t('Generate a settlement first.'));response=await pyramid(completed.source,request.z,completed.semantic);break;
   default:throw Error('Unknown settlement operation.');
  }
  self.postMessage({id:request.id,action:request.action,...response},response.archive?[response.archive]:[]);
 }catch(error){self.postMessage({id:request.id,error:String(error.message||error)});}
};
