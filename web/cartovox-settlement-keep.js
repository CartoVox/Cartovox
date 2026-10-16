/* SPDX-License-Identifier: MIT. Locked features kept through a new plan (F-4f). */
import {ringsOverlap,segmentIntersect,pointInRing} from './cartovox-settlement-geom.js';
import {reconnectLanes} from './cartovox-settlement-navigability.js';

/* Ground cover a kept feature may sit on: a new field or wood is not
   thrown away because a locked house stands in a corner of it. */
const COVER=new Set(['aquifer','woodland','meadow','field','water','bar','plaza','yard','terrace']);
/* Lines that belong to the whole town and are never dropped for one
   feature: a wall is not re-routed round a house. */
const STANDING_LINES=new Set(['wall']);

const ring=f=>f.geometry.type==='Polygon'?f.geometry.coordinates[0]:null;
const line=f=>f.geometry.type==='LineString'?f.geometry.coordinates:null;

function lineMeetsRing(pts,r){
 if(pts.some(p=>pointInRing(p,r)))return true;
 for(let i=0;i+1<pts.length;i++)for(let j=0;j+1<r.length;j++)if(segmentIntersect(pts[i],pts[i+1],r[j],r[j+1]).kind!=='none')return true;
 return false;
}

/* Does a new feature stand where a kept one is? */
function clashes(next,kept){
 const a=ring(next),b=ring(kept),la=line(next),lb=line(kept);
 if(a&&b)return ringsOverlap(a,b);
 if(la&&b)return lineMeetsRing(la,b);
 if(a&&lb)return lineMeetsRing(lb,a);
 return false;
}

/**
 * A new plan with the author's locked features put back where they were.
 *
 * Every locked feature of the previous scene is kept exactly (its id too).
 * A new building, prop or street that would stand on a kept feature gives
 * way; ground cover and town walls stay. Streets are then joined up again
 * the way Reconnect cut-off streets does, so a kept house is not left with
 * no way in. Returns the scene and a count of each.
 */
export function keepLocked(previous,next,options={}){
 const locked=(previous?.features||[]).filter(f=>f.properties?.locked).map(f=>structuredClone(f));
 if(!locked.length)return {scene:next,kept:0,gaveWay:0,lanes:0,unjoined:0};
 const ids=new Set(locked.map(f=>f.id));
 const reserved=new Set([...ids,...next.features.map(f=>f.id)]);
 let gaveWay=0;
 const features=[];
 for(const f of next.features){
  // Planner-constrained streets were emitted exactly once by generation.
  if(locked.some(k=>k.id===f.id&&JSON.stringify(k)===JSON.stringify(f)))continue;
  const kind=f.properties?.kind;
  const yields=!COVER.has(kind)&&!(STANDING_LINES.has(kind)&&f.geometry.type==='LineString');
  if(yields&&locked.some(k=>clashes(f,k))){gaveWay++;continue;}
  // A new feature that happens to share a kept one's name keeps its own.
  if(ids.has(f.id)){
   let id,suffix=0;do{const tail='~new'+(++suffix===1?'':suffix);id=f.id.slice(0,160-tail.length)+tail;}while(reserved.has(id));
   reserved.add(id);features.push({...f,id});
  }else features.push(f);
 }
 const scene={...next,features:[...features,...locked]};
 const lanes=options.reconnect===false?{features:[],unjoined:[]}:reconnectLanes(scene,{idPrefix:'author:kept'});
 scene.features.push(...lanes.features);
 return {scene,kept:locked.length,gaveWay,lanes:lanes.features.length,unjoined:lanes.unjoined.length};
}
