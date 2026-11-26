/* SPDX-License-Identifier: MIT. Atlas feature editing and bounded command history. */
import {CATALOG,validateRecipe} from './cartovox-settlement.js';
import * as Det from './cartovox-settlement-math.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
const clone=value=>structuredClone(value);
const finite=(value,min,max,label)=>{if(!Number.isFinite(value)||value<min||value>max)throw Error(t('{label} must be between {min} and {max}.',{label,min,max}));return value;};
export function validateFeature(f){
 if(!f||f.type!=='Feature'||typeof f.id!=='string'||!f.id||f.id.length>160)throw Error(t('Each feature needs a unique, short identity.'));
 const p=f.properties,g=f.geometry;if(!p||!CATALOG.slots.includes(p.kind))throw Error(t('Choose a supported feature type.'));
 if(!g||!['Polygon','LineString'].includes(g.type))throw Error(t('Use a polygon or a line.'));
 if(g.type==='Polygon'&&(!Array.isArray(g.coordinates)||g.coordinates.length!==1))throw Error(t('Use one polygon outline without holes.'));
 const pts=g.type==='Polygon'?g.coordinates[0]:g.coordinates;
 if(!Array.isArray(pts)||pts.length<(g.type==='Polygon'?4:2)||pts.length>10000)throw Error(t('A shape needs 3 corners or a line 2 points, with at most 10,000 points.'));
 for(const pt of pts){if(!Array.isArray(pt)||pt.length!==2)throw Error(t('Each point needs x and y.'));pt.forEach(n=>finite(n,-1e6,1e6,t('Coordinate')));}
 if(g.type==='Polygon'&&(pts[0][0]!==pts.at(-1)[0]||pts[0][1]!==pts.at(-1)[1]))throw Error(t('Close the polygon by repeating its first point.'));
 if(g.type==='Polygon'&&Math.abs(pts.slice(0,-1).reduce((sum,a,i)=>{const b=pts[i+1];return sum+a[0]*b[1]-b[0]*a[1];},0))<.02)throw Error(t('The polygon must enclose some area.'));
 if(p.name!==undefined&&(typeof p.name!=='string'||p.name.length>120))throw Error(t('Names support up to 120 characters.'));
 if(p.notes!==undefined&&(typeof p.notes!=='string'||p.notes.length>4000))throw Error(t('Notes support up to 4,000 characters.'));
 for(const key of ['hidden','locked','showLabel','freeform'])if(p[key]!==undefined&&typeof p[key]!=='boolean')throw Error(t('{key} must be a checkbox.',{key}));
 if(p.artworkStyle!==undefined&&!CATALOG.artwork.includes(p.artworkStyle))throw Error(t('Choose a supported artwork style.'));
 if(p.opacity!==undefined)finite(p.opacity,0,1,t('Opacity'));if(p.width!==undefined)finite(p.width,.1,100,t('Line width'));
 if(p.angle!==undefined)finite(p.angle,-1e6,1e6,t('Rotation'));
 if(p.asset!==undefined&&!CATALOG.assets.some(a=>a.id===p.asset))throw Error(t('Choose an artwork item from the catalogue.'));
 for(const [key,value] of Object.entries(p.colors||{}))if(!CATALOG.tokens.includes(key)||typeof value!=='string'||!/^#[\da-f]{6}$/i.test(value))throw Error(t('Use a six-digit hex colour for a supported colour token.'));
 return f;
}
export function validateEditableScene(scene){
 if(scene?.format!=='cartovox-settlement-scene'||scene.version!==1)throw Error(t('Use native CartoVox scene geometry.'));
 validateRecipe(scene.recipe);if(!Array.isArray(scene.features)||scene.features.length>50000)throw Error(t('A map supports up to 50,000 features.'));
 const ids=new Set();for(const f of scene.features){validateFeature(f);if(ids.has(f.id))throw Error(t('Feature identities must be unique.'));ids.add(f.id);}
 if(new TextEncoder().encode(JSON.stringify(scene)).length>48*1024*1024)throw Error(t('Scene geometry exceeds 48 MiB.'));
 return scene;
}
export function featurePoints(f){return f.geometry.type==='Polygon'?f.geometry.coordinates[0].slice(0,-1):f.geometry.coordinates;}
export function featureCentre(f){const pts=featurePoints(f),xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);return [(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2];}
function withPoints(f,pts){f.geometry.coordinates=f.geometry.type==='Polygon'?[[...pts,[...pts[0]]]]:pts;return f;}
function transformRoof(feature,transform,scale=1){
 const ranges=feature.properties.roof?.ranges;if(!Array.isArray(ranges))return;
 for(const range of ranges){const [x,y]=transform([range.cx,range.cy]);range.cx=x;range.cy=y;range.w*=scale;range.d*=scale;}
}
export class SettlementEdits{
 constructor(scene){this.scene=clone(validateEditableScene(scene));this.past=[];this.future=[];}
 propose(command){
  if(command.action==='theme'){const recipe=clone(this.scene.recipe);recipe.skin={format:'cartovox-settlement-skin',version:1,...recipe.skin,colors:clone(command.colors)};if(command.artDirection)recipe.skin.art_direction=command.artDirection;validateRecipe(recipe);return this.prepare({recipeBefore:this.scene.recipe,recipeAfter:recipe},'edit');}
  if(['transform-many','delete-many','properties-many'].includes(command.action))return this.proposeMany(command);
  if(command.action==='reroute')return this.proposeReroute(command);
  const index=this.scene.features.findIndex(f=>f.id===command.id),before=index<0?null:this.scene.features[index];let after=before?clone(before):null;
  if(command.action!=='add'&&command.action!=='add-many'&&!before)throw Error(t('Select a feature first.'));
  if(before?.properties.locked&&command.action!=='properties')throw Error(t('Unlock this feature before changing it.'));
  if(command.action==='add-many'){
   // Scattering a copse is one author action, so it is one undo step. Without this the
   // user would have to press Undo once per tree.
   if(!Array.isArray(command.features)||!command.features.length)throw Error(t('Add at least one feature.'));
   if(command.features.length>200)throw Error(t('Place at most 200 features at a time.'));
   const adds=command.features.map(f=>clone(f)),seen=new Set(this.scene.features.map(f=>f.id));
   for(const f of adds){
    if(seen.has(f.id))throw Error(t('This identity is already in use.'));
    seen.add(f.id);validateFeature(f);
   }
   return this.prepare({index:this.scene.features.length,adds},'edit');
  }
  if(command.action==='add'){after=clone(command.feature);if(this.scene.features.some(f=>f.id===after.id))throw Error(t('This identity is already in use.'));}
  else if(command.action==='delete')after=null;
  else if(command.action==='properties'){
   if(before.properties.locked&&Object.keys(command.properties).some(k=>k!=='locked'))throw Error(t('Unlock this feature before changing it.'));
   Object.assign(after.properties,clone(command.properties));
  }else if(command.action==='transform'){
   const [cx,cy]=featureCentre(after),dx=finite(command.dx??0,-1e6,1e6,t('Horizontal movement')),dy=finite(command.dy??0,-1e6,1e6,t('Vertical movement')),scale=finite(command.scale??1,.02,50,t('Scale')),angle=finite(command.angle??0,-3600,3600,t('Rotation'))*Math.PI/180,c=Det.cos(angle),s=Det.sin(angle);
   const transform=([x,y])=>[cx+(x-cx)*scale*c-(y-cy)*scale*s+dx,cy+(x-cx)*scale*s+(y-cy)*scale*c+dy];
   withPoints(after,featurePoints(after).map(transform));transformRoof(after,transform,scale);after.properties.angle=(after.properties.angle||0)+angle;
  }else if(command.action==='points'){
   withPoints(after,clone(command.points));after.properties.freeform=true;
  }else throw Error(t('Unknown edit.'));
  if(after)validateFeature(after);
  const patch={index:index<0?this.scene.features.length:index,before,after};return this.prepare(patch,'edit');
 }
 /* Several features changed as one author action, so one Undo takes it back.
    Each entry names a feature's index in the list the patch applies to:
    replaced (before and after), removed (no after) or restored (no before). */
 proposeMany(command){
  const ids=[...new Set(Array.isArray(command.ids)?command.ids:[])];
  if(!ids.length)throw Error(t('Select at least one feature.'));
  if(ids.length>5000)throw Error(t('Change at most 5,000 features at a time.'));
  const at=new Map(this.scene.features.map((f,i)=>[f.id,i])),entries=[];
  for(const id of ids){
   const index=at.get(id);if(index===undefined)throw Error(t('A selected feature is no longer on the map.'));
   const before=this.scene.features[index];
   if(before.properties.locked&&!(command.action==='properties-many'&&Object.keys(command.properties||{}).every(k=>k==='locked')))
    throw Error(t('Unlock {name} before changing it.',{name:before.properties.name||before.properties.kind}));
   let after=null;
   if(command.action==='transform-many'){
    after=clone(before);
    const dx=finite(command.dx??0,-1e6,1e6,t('Horizontal movement')),dy=finite(command.dy??0,-1e6,1e6,t('Vertical movement'));
    const transform=([x,y])=>[x+dx,y+dy];withPoints(after,featurePoints(after).map(transform));transformRoof(after,transform);
   }else if(command.action==='properties-many'){
    after=clone(before);Object.assign(after.properties,clone(command.properties||{}));
   }
   if(after)validateFeature(after);
   entries.push({index,before,after});
  }
  entries.sort((a,b)=>a.index-b.index);
  return this.prepare({many:entries},'edit');
 }
 /* Several streets given a new course at once (cartovox-settlement-reroute.js):
    one author action, so one Undo puts every street back where it ran. */
 proposeReroute(command){
  const changes=Array.isArray(command.changes)?command.changes:[],adds=Array.isArray(command.adds)?command.adds:[];
  if(!changes.length&&!adds.length)throw Error(t('No street needs a new course.'));
  if(adds.length>200)throw Error(t('Bring back at most 200 streets at a time.'));
  if(changes.length>5000)throw Error(t('Re-route at most 5,000 streets at a time.'));
  const at=new Map(this.scene.features.map((f,i)=>[f.id,i])),seen=new Set(),entries=[];
  for(const change of changes){
   const index=at.get(change?.id);if(index===undefined||seen.has(change.id))throw Error(t('A street to re-route is no longer on the map.'));seen.add(change.id);
   const before=this.scene.features[index];
   if(before.geometry.type!=='LineString')throw Error(t('Only a route can be re-routed.'));
   if(before.properties.locked)throw Error(t('Unlock {name} before re-routing it.',{name:before.properties.name||t('the street')}));
   const after=withPoints(clone(before),clone(change.points));after.properties.freeform=true;
   validateFeature(after);entries.push({index,before,after});
  }
  entries.sort((a,b)=>a.index-b.index);
  // A street an edit deleted comes back at the end of the list, under its own identity.
  adds.forEach((f,k)=>{const after=clone(f);if(seen.has(after.id)||at.has(after.id))throw Error(t('This identity is already in use.'));seen.add(after.id);if(after.properties?.kind!=='road')throw Error(t('Only a street can be brought back.'));validateFeature(after);entries.push({index:this.scene.features.length+k,before:null,after});});
  return this.prepare({many:entries},'edit');
 }
 prepare(patch,mode){
  let features=this.scene.features.slice();
  if(patch.many){
   const entries=patch.many;
   for(const e of entries)if(e.before&&e.after)features[e.index]=e.after;
   for(const e of [...entries].reverse())if(e.before&&!e.after)features.splice(e.index,1);
   for(const e of entries)if(!e.before&&e.after)features.splice(e.index,0,e.after);
  }
  else if(patch.adds)features.splice(patch.index,0,...patch.adds);
  else if(patch.removes)features.splice(patch.index,patch.removes);
  else if(!patch.recipeAfter)features.splice(patch.index,patch.before?1:0,...(patch.after?[patch.after]:[]));
  if(features.length>50000)throw Error(t('A map supports up to 50,000 features.'));
  const scene={...this.scene,features,recipe:patch.recipeAfter||this.scene.recipe};return {scene,commit:()=>{
   this.scene=scene;
   if(mode==='edit'){this.past.push(patch);this.future=[];while(this.past.length>60||JSON.stringify(this.past).length>8*1024*1024)this.past.shift();}
   if(mode==='undo'){this.future.push(this.past.pop());}if(mode==='redo'){this.past.push(this.future.pop());}
  }};
 }
 undo(){
  const p=this.past.at(-1);if(!p)throw Error(t('Nothing to undo.'));
  const inverse=p.recipeAfter?{recipeBefore:p.recipeAfter,recipeAfter:p.recipeBefore}
   :p.many?{many:p.many.map(e=>({index:e.index,before:e.after,after:e.before}))}
   :p.adds?{index:p.index,removes:p.adds.length}
   :p.removes!==undefined?{index:p.index,adds:p.restore||[]}
   :{index:p.index,before:p.after,after:p.before};
  return this.prepare(inverse,'undo');
 }
 redo(){const p=this.future.at(-1);if(!p)throw Error(t('Nothing to redo.'));return this.prepare(p,'redo');}
}
