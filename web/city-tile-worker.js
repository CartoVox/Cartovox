/* SPDX-License-Identifier: MIT
 * CartoVox city tile worker (Delta V15), one of a pool (cartovox-city-pool.js).
 *
 * {action: 'load', payload: {header, terrain: {height, water}, chunks: {id: bytes}, names?, light?}} → {districts}
 * {action: 'update', payload: {districtId, bytes, sha256, header?}} → {district}: one district's chunk
 *   replaced after an edit, regeneration or undo (tiles touching it miss the view's cache by sha256)
 * {action: 'names', payload: {names}}          → {names}: names.json arrived or changed; labels re-placed
 * {action: 'light', payload: {light}}          → {light}: the sun's side and shadows ({sun, shadows}) every tile
 *   and export is drawn with from now on (null: the default sun from the north-west)
 * {action: 'tile', payload: {z, x, y, style, labels?}} → {bitmap, ms}, the bitmap transferred;
 *   with labels false the tile carries no names (the live view draws them over it)
 * {action: 'labels', payload: {z, style, box, avoid}} → {labels, mpp}: the names the live
 *   view draws over its tiles in `box`, kept from under its furniture (liveLabels)
 * {action: 'sheet-labels', payload: {area, mpp, avoid}} → [label]: the names of the illustrated
 *   sheet of `area` at `mpp`, kept off its furniture and its walls (placeLabels)
 * {action: 'pick', payload: {point, reach}}    → {id, district, cls, serial} or null
 * {action: 'legend', payload: {area, mpp, style}} → [legend key]
 * {action: 'building-boxes', payload: {area}} → [[x0, y0, x1, y1], ...] building boxes in frame metres
 * {action: 'places', payload: {area, marker}}   → {places: [{n, id, kind, x, y, name, mx?, my?, leader?}], inset}: the numbered places,
 *   each figure (`marker` metres in radius) moved off the walls and streets
 * {action: 'place-candidates', payload: {}} → [{id, kind, at, name}]: every place the key may list
 * {action: 'key', payload: {area}}              → {grid, places, districts, streets}: the printed key's lists
 * {action: 'gazetteer', payload: {}}            → {entries, grid, counts, addresses}: every named street and
 *   place with its address (cartovox-city-gazetteer.js cityGazetteer)
 * {action: 'render', payload: {area, width, height, style, part, furniture}} → {pixels, ms},
 *   the RGBA bytes of one part of an export page, transferred
 * {action: 'svg', payload: {area, width, height, style, furniture, title}} → {svg}
 * {action: 'pdf', payload: {area, sheet, margin, cols, rows, style, furniture, title, extraPages}} → {bytes}
 * {action: 'features', payload: {box, doors, classes}} → GeoJSON FeatureCollection
 * {action: 'oblique', payload: {area, width, height, style, part, labels}} → {pixels, ground, lift, eaves, kind, wet},
 *   one part of the tilted view's sheet (cartovox-city-oblique.js sheetPart), transferred
 * {action: 'glb', payload: {box}} → {bytes, buildings, lots, triangles}: the area as a 3D model
 *   (cartovox-city-glb.js cityGlb), its bytes transferred
 * {action: 'ground3d', payload: {box}} → {width, height, spacing, heights, water, rivers}: the
 *   area's ground and water for Explore in 3D (cartovox-city-glb.js cityGround), transferred
 */
import {placesWithInset,placeCandidates} from './cartovox-city-places.js';
import {cityKey} from './cartovox-city-key.js';
import {cityGazetteer} from './cartovox-city-gazetteer.js';
import {loadDocView,renderTile,liveLabels,setNames,setLight,updateDistrict,renderPagePart,legendFor,buildingBoxes,areaSvg,areaPdf,areaFeatures} from './cartovox-city-tiles.js';
import {pick} from './cartovox-city-index.js';
import {placeLabels,labelsIn} from './cartovox-city-labels.js';
import {featureId} from './cartovox-city-doc.js';
import {joinBytes} from './cartovox-city-art-png.js';
import {sheetPart} from './cartovox-city-oblique.js';
import {cityGlb,cityGround} from './cartovox-city-glb.js';
import {loadMapFaces,loadLabelFaces} from './cartovox-city-art-styles.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

let view=null;
// The light the page asked for, kept across documents: each one opened is drawn in it.
let light=null;

self.onmessage=async event=>{
 const {id,action,payload}=event.data||{};
 try{
  // The bundled faces the job's style letters in: a worker has no stylesheet to find
  // them in. Each is fetched once, the first time a style needs it.
  if(typeof payload?.style==='string')await loadMapFaces(payload.style);
  if(view?.header)await loadLabelFaces(view.header);
  if(action==='upgrade-uses'){
   const {upgradeUses}=await import('./cartovox-city-legacy-uses.js');
   const result=await upgradeUses(payload);
   self.postMessage({id,result},result.map(d=>d.bytes.buffer));
   return;
  }
  if(action==='light'){
   light=payload.light||null;
   if(view)setLight(view,light);
   self.postMessage({id,result:{light}});
   return;
  }
  if(action==='load'){
   // The city this replaces is let go first, so the two are never held at once.
   view=null;
   view=loadDocView(payload.header,payload);
   // Replacements replay this load on a new worker with no previous light.
   if(Object.hasOwn(payload,'light'))light=payload.light;
   setLight(view,light);
   await loadLabelFaces(view.header);
   self.postMessage({id,result:{districts:view.chunks.size,buildingCounts:view.buildingCounts}});
   return;
  }
  if(!view)throw Error(t('Open a city first.'));
  if(action==='update'){
   updateDistrict(view,payload);
   self.postMessage({id,result:{district:payload.districtId,count:view.buildingCounts[payload.districtId]}});
   return;
  }
  if(action==='names'){
   setNames(view,payload.names);
   self.postMessage({id,result:{names:Object.keys(view.names).length}});
   return;
  }
  if(action==='author'){
   view.header={...view.header,author:payload.author||undefined};
   if(!payload.author)delete view.header.author;
   view.cache.labels=new Map();
   view.labelCache={};
   await loadLabelFaces(view.header);
   self.postMessage({id,result:{author:true}});
   return;
  }
  const drawing=payload?.purpose?{...view,purpose:payload.purpose}:view;
  if(action==='tile'){
   const started=performance.now();
   const bitmap=renderTile(drawing,payload.z,payload.x,payload.y,payload.style,{labels:payload.labels!==false,lod:payload.lod});
   self.postMessage({id,result:{bitmap,ms:performance.now()-started}},[bitmap]);
   return;
  }
  if(action==='labels'){
   self.postMessage({id,result:liveLabels(view,payload)});
   return;
  }
  if(action==='sheet-labels'){
   self.postMessage({id,result:labelsIn(placeLabels(view,payload.mpp,'plan',{avoid:payload.avoid||[],offWalls:true}),payload.area)});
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
  if(action==='place-candidates'){
   // Every place the key may list, for the Inspector's "Leave out of the key".
   self.postMessage({id,result:placeCandidates(view).map(p=>({id:p.id,kind:p.kind,at:[Math.round(p.x*10)/10,Math.round(p.y*10)/10],name:p.name}))});
   return;
  }
  if(action==='places'){
   self.postMessage({id,result:placesWithInset(view,{area:payload.area||null,marker:Number(payload.marker)||0})});
   return;
  }
  if(action==='key'){
   self.postMessage({id,result:cityKey(view,payload.area||null)});
   return;
  }
  if(action==='gazetteer'){
   self.postMessage({id,result:cityGazetteer(view)});
   return;
  }
  if(action==='legend'){
   self.postMessage({id,result:legendFor(view,payload.area,payload.mpp,payload.style)});
   return;
  }
  if(action==='building-boxes'){
   self.postMessage({id,result:buildingBoxes(view,payload.area)});
   return;
  }
  if(action==='render'){
   const started=performance.now();
   const pixels=renderPagePart(drawing,payload);
   self.postMessage({id,result:{pixels,ms:performance.now()-started}},[pixels.buffer]);
   return;
  }
  if(action==='svg'){
   self.postMessage({id,result:{svg:await areaSvg(drawing,payload)}});
   return;
  }
  if(action==='pdf'){
   const bytes=joinBytes(await areaPdf(drawing,payload));
   self.postMessage({id,result:{bytes}},[bytes.buffer]);
   return;
  }
  if(action==='features'){
   self.postMessage({id,result:areaFeatures(view,payload.box,payload)});
   return;
  }
  if(action==='oblique'){
   const part=sheetPart(view,payload);
   self.postMessage({id,result:part},[part.pixels.buffer,part.ground.buffer,part.lift.buffer,part.eaves.buffer,part.kind.buffer,part.wet.buffer]);
   return;
  }
  if(action==='ground3d'){
   const ground=cityGround(view,payload);
   self.postMessage({id,result:ground},[ground.heights.buffer,ground.water.buffer,
    ...(ground.rivers?[ground.rivers.starts.buffer,ground.rivers.points.buffer]:[])]);
   return;
  }
  if(action==='glb'){
   const model=cityGlb(view,payload);
   self.postMessage({id,result:model},[model.bytes.buffer]);
   return;
  }
  throw Error('Unknown tile operation.');
 }catch(error){self.postMessage({id,error:String(error?.message||error)});}
};
