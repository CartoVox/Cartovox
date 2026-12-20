/* SPDX-License-Identifier: MIT
 * CartoVox city in 3D: the city builder's Explore in 3D (web/flythrough.js) on the whole
 * city. Its buildings, walls and towers are the city's own 3D model (the tile workers'
 * 'glb', cartovox-city-glb.js), merged by material into a few meshes; its ground is that
 * model's ground grid (the workers' 'ground3d'), wearing the plan as the map draws it
 * (city-oblique.js drawSheet), and its sea, lakes and rivers are the viewer's own water
 * on it, each with a smooth shore, as on a flat world; its districts are the pins. Opened from the city view's More menu
 * (city-view.js); nothing of it, three.js included, loads before.
 */
import {exportArea} from './city-export.js';
import {drawSheet} from './city-oblique.js';

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage||globalThis.AtlasInterfaceLanguage;
 return live?live.t(key,values):key.replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};

/** The classic scripts the viewer needs, loaded once, in order. */
const SCRIPTS=[['THREE','vendor/three.min.js'],['AtlasFlythroughCore','flythrough-core.js'],
 // The shores' distances the water's edges are drawn from (shoreDistance).
 ['AtlasFlythroughRing','flythrough-ring.js'],['AtlasFlythrough','flythrough.js']];

function script(src){
 return new Promise((resolve,reject)=>{
  const node=document.createElement('script');
  node.src=src;node.onload=resolve;
  node.onerror=()=>reject(Error(t('The 3D view could not be loaded. Reload the page to try again.')));
  document.head.append(node);
 });
}

async function ready(){
 if(!document.querySelector('link[href="flythrough.css"]')){
  const link=document.createElement('link');
  link.rel='stylesheet';link.href='flythrough.css';
  document.head.append(link);
 }
 for(const [name,src] of SCRIPTS)if(!globalThis[name])await script(src);
}

/** Open the whole city of a city view in 3D. */
export async function openCityFlythrough(view,{opener=null}={}){
 if(!view.header)return null;
 await ready();
 const core=globalThis.AtlasFlythroughCore;
 const area=exportArea(view,'all');
 let meshes=null;
 const model=async()=>{
  if(!meshes)meshes=core.readGlb((await view.pool.run('glb',{box:area,style:view.style||'plan'},{priority:5})).bytes);
  return meshes;
 };
 let ground=null;
 return globalThis.AtlasFlythrough.open({
  kind:'city',title:view.header.name||t('City'),worldId:null,views:[],season:'midsummer',
  async loadGround(){
   const land=await view.pool.run('ground3d',{box:area},{priority:5});
   if(!land?.heights?.length)throw Error(t('This city has no ground to stand on.'));
   ground=core.makeGround({width:land.width,height:land.height,spacing:land.spacing,
    heights:land.heights,water:land.water,name:view.header.name||''});
   ground.rivers=land.rivers;
   return ground;
  },
  async loadPicture({maxSide,onProgress}){
   const aw=area[2]-area[0],ah=area[3]-area[1];
   // drawSheet sizes a sheet by its diagonal; this gives its longer side maxSide pixels.
   const side=Math.round(maxSide*Math.hypot(aw,ah)/Math.max(aw,ah));
   onProgress?.(0.1);
   const sheet=await drawSheet(view,{area,side,style:view.style||'plan',planShadows:true});
   const canvas=document.createElement('canvas');
   canvas.width=sheet.width;canvas.height=sheet.height;
   canvas.getContext('2d').putImageData(new ImageData(sheet.pixels,sheet.width,sheet.height),0,0);
   return canvas;
  },
  // The model's ground and standing water are the viewer's own here (loadGround).
  models:async()=>core.mergeModels(await model(),{skip:['Ground','Water']}),
  pins:async()=>core.districtPins(await model(),ground?.header.extent_m||[area[2]-area[0],area[3]-area[1]]),
  onClose:()=>opener?.focus?.(),
 });
}
