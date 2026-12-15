/* SPDX-License-Identifier: MIT. Authored street constraints in the local metre frame. */
import {pointInRing,segmentIntersect,dist} from './cartovox-settlement-geom.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export const isLockedStreet=f=>f?.properties?.locked&&f.properties.kind==='road'&&f.geometry?.type==='LineString';
const fail=reason=>{throw Error(t('Cannot re-plan with locked streets: {reason} Unlock or edit the affected street first.',{reason}));};
export function lockedStreetsFor(previous,recipe){
 const streets=(previous?.features||[]).filter(isLockedStreet).map(f=>structuredClone(f));
 if(!streets.length)return streets;
 if(previous.format!=='cartovox-settlement-scene'||previous.version!==1)fail(t('the saved scene has an unsupported coordinate frame.'));
 if((recipe.planner??'blocks')!=='blocks')fail(t('locked streets need the blocks planner.'));
 // Reading timestamps, names and seasons can change without moving the local
 // origin. Compare frame identity, not the provenance of a refreshed reading.
 const frame=r=>{const source=r?.worldContext?.source;if(!source)return null;return Object.fromEntries(['world_id','world_created_at','settlement_id','row','col','lat','lon'].filter(key=>source[key]!==undefined).map(key=>[key,source[key]]));};
 if(JSON.stringify(frame(previous.recipe))!==JSON.stringify(frame(recipe)))fail(t('the selected world place or local survey has changed.'));
 const ids=new Set();
 for(const f of streets){
  const p=f.geometry.coordinates,w=f.properties.width??6;
  if(typeof f.id!=='string'||ids.has(f.id))fail(t('street identities are invalid.'));ids.add(f.id);
  if(!Array.isArray(p)||p.length<2||p.length>10000||p.some(q=>!Array.isArray(q)||q.length!==2||q.some(n=>!Number.isFinite(n)||Math.abs(n)>1e6)))fail(t('a street has invalid local metre coordinates.'));
  if(!Number.isFinite(w)||w<.1||w>100||!p.some((q,i)=>i&&dist(p[i-1],q)>1e-6))fail(t('a street has an invalid width or no length.'));
 }
 return streets;
}
const project=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return [a[0]+dx*t,a[1]+dy*t];};
const gap=(p,a,b)=>dist(p,project(p,a,b));
function segmentsGap(a,b,c,d){return segmentIntersect(a,b,c,d).kind!=='none'?0:Math.min(gap(a,c,d),gap(b,c,d),gap(c,a,b),gap(d,a,b));}
/** Exact centreline distance, including segment interiors and rounded street ends. */
export function streetClearance(ring,street){
 const pts=street.geometry.coordinates;
 if(pts.some(p=>pointInRing(p,ring)))return -streetWidth(street)/2;
 let nearest=Infinity;
 for(let i=1;i<pts.length;i++)for(let j=0;j<ring.length;j++)nearest=Math.min(nearest,segmentsGap(pts[i-1],pts[i],ring[j],ring[(j+1)%ring.length]));
 return nearest-streetWidth(street)/2;
}
export const streetWidth=f=>f.properties.width??6;
export function avoidsLockedStreets(ring,streets){return streets.every(f=>streetClearance(ring,f)>=-.01);}

/** Add the fixed centreline before planarisation, with access from each end if needed. */
export function constrainStreetPlan(lines,streets,wetRings,radius,{seam=false}={}){
 if(!streets.length)return lines;
 for(const f of streets)if(!avoidsLockedStreetsInWater(f,wetRings))fail(t('{street} meets water in this plan.',{street:f.properties.name||f.id}));
 const fixed=streets.map(f=>({pts:f.geometry.coordinates,cls:({royal:6,main:5,town:4,local:3,trail:1}[f.properties.class]??3),width:streetWidth(f),role:'locked-street',locked_id:f.id}));
 const out=[...fixed,...lines];
 for(const f of streets){
  const pts=f.geometry.coordinates;
  for(const p of [pts[0],pts.at(-1)]){
   let best=null;
   for(const line of lines)for(let i=1;i<line.pts.length;i++){
    const q=project(p,line.pts[i-1],line.pts[i]),d=dist(p,q);
    if(!best||d<best.d)best={q,d};
   }
   // A ward's through street may end in the next ward. Only attach
   // nearby lanes here, leaving cross-ward endpoints where they were.
   if(seam&&(!best||best.d>radius))continue;
   if(!best||best.d>radius)fail(t('{street} is outside the new town\'s street network.',{street:f.properties.name||f.id}));
   if(best.d<1e-6)continue;
   const connector={type:'Feature',properties:{width:4},geometry:{coordinates:[p,best.q]}};
   if(avoidsLockedStreetsInWater(connector,wetRings))out.push({pts:[p,best.q],cls:3,width:4,role:'locked-access'});
  }
 }
 return out;
}
function avoidsLockedStreetsInWater(street,wetRings){return wetRings.every(r=>streetClearance(r,street)>=-.01);}

/** A fixed line may be a dead end, but it must survive as a graph edge or a spur. */
export function verifyLockedGraph(graph,spurs,streets){
 if(!streets.length)return;
 const edges=graph.ea.map((v,e)=>({a:graph.point(v),b:graph.point(graph.eb[e]),id:graph.emeta[e]?.locked_id})).concat(spurs.map(s=>({a:s.a,b:s.b,id:s.props?.locked_id})));
 for(const f of streets){
  const pts=f.geometry.coordinates;
  for(let i=1;i<pts.length;i++){
   const a=pts[i-1],b=pts[i],dx=b[0]-a[0],dy=b[1]-a[1],length=dist(a,b),squared=length*length;
   if(length<1e-6)continue;
   const intervals=edges.filter(e=>e.id===f.id&&gap(e.a,a,b)<1e-5&&gap(e.b,a,b)<1e-5).map(e=>[e.a,e.b].map(p=>((p[0]-a[0])*dx+(p[1]-a[1])*dy)/squared).sort((u,v)=>u-v)).sort((u,v)=>u[0]-v[0]);
   let end=0;for(const [lo,hi] of intervals){if(lo>end+1e-5)break;end=Math.max(end,hi);}
   if(end<1-1e-5)fail(t('{street} cannot retain its exact centreline in the new street graph.',{street:f.properties.name||f.id}));
  }
 }
}

/** Check the emitted streets as well: clipped spurs must not strand a fixed line. */
export function verifyLockedConnections(features,streets){
 if(!streets.length)return;
 const fixedIds=new Set(streets.map(f=>f.id)),roads=features.filter(f=>f.properties.kind==='road'&&f.geometry.type==='LineString'),joined=new Set(),neighbours=new Map();
 const meets=(a,b)=>{const A=a.geometry.coordinates,B=b.geometry.coordinates;for(let i=1;i<A.length;i++)for(let j=1;j<B.length;j++){
  // Generated endpoints are rounded to millimetres when exported.
  if(segmentsGap(A[i-1],A[i],B[j-1],B[j])<=.001)return true;
 }return false;};
 for(const f of streets){
  const links=[];
  for(const other of roads){if(other.id===f.id||!meets(f,other))continue;if(fixedIds.has(other.id))links.push(other.id);else joined.add(f.id);}
  neighbours.set(f.id,links);
 }
 const queue=[...joined];while(queue.length){for(const id of neighbours.get(queue.pop())||[]){if(!joined.has(id)){joined.add(id);queue.push(id);}}}
 for(const f of streets)if(!joined.has(f.id))fail(t('{street} cannot connect to the new town\'s emitted streets.',{street:f.properties.name||f.id}));
}
