/* SPDX-License-Identifier: MIT. Can every building still be reached?

   A generated settlement fronts every lot on a street. Hand edits can undo
   that without anyone noticing: a street deleted in the middle of a quarter
   leaves its houses facing nothing, and a lane dragged away from the rest
   leaves a cluster that no road from the gates reaches. This reads the edited
   scene the way a traveller would -- the visible roads as one network, the
   parts of it that reach a gate, an approach road or a main road as "the
   town's streets" -- and names every building that is either nowhere near a
   road or only near a road cut off from the town's streets. */
import {distToSegment,segmentIntersect} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

/** Buildings a traveller must be able to reach. Mills keep to rivers and fields. */
export const CHECKED_KINDS=new Set(['house','shanty','temple','hall','citadel','chapel','forge','granary']);
const ANCHOR_CLASSES=new Set(['royal','main','farm-spine']);
const ANCHOR_ROLES=new Set(['approach']);
const CELL=64;

const points=feature=>feature.geometry.type==='Polygon'?feature.geometry.coordinates[0]:feature.geometry.coordinates;

function inside([x,y],ring){let result=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])result=!result;}return result;}

function binSegments(segments,pad){
 const bins=new Map();
 for(const s of segments){
  const x0=Math.floor((Math.min(s.a[0],s.b[0])-pad)/CELL),x1=Math.floor((Math.max(s.a[0],s.b[0])+pad)/CELL);
  const y0=Math.floor((Math.min(s.a[1],s.b[1])-pad)/CELL),y1=Math.floor((Math.max(s.a[1],s.b[1])+pad)/CELL);
  for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++){const k=x+','+y;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(s);}
 }
 return bins;
}
const near=(bins,p)=>bins.get(`${Math.floor(p[0]/CELL)},${Math.floor(p[1]/CELL)}`)||[];

/** The visible road network: segments binned, road groups joined, the anchored ones marked. */
function network(scene,eps){
 const features=scene?.features||[];
 const roads=features.filter(f=>f.properties?.kind==='road'&&!f.properties.hidden&&f.geometry?.type==='LineString'&&f.geometry.coordinates.length>=2);
 const gates=features.filter(f=>f.properties?.kind==='gate'&&!f.properties.hidden&&f.geometry?.type==='Polygon');
 const segments=[];
 roads.forEach((road,index)=>{const c=road.geometry.coordinates;for(let i=1;i<c.length;i++)segments.push({a:c[i-1],b:c[i],road:index,half:(Number(road.properties.width)||4)/2});});
 const bins=binSegments(segments,eps);
 // Union-find over roads.
 const parent=roads.map((_,i)=>i),find=i=>{while(parent[i]!==i){parent[i]=parent[parent[i]];i=parent[i];}return i;};
 const join=(a,b)=>{a=find(a);b=find(b);if(a!==b)parent[Math.max(a,b)]=Math.min(a,b);};
 for(const s of segments){
  for(const end of [s.a,s.b])for(const t of near(bins,end))if(t.road!==s.road&&distToSegment(end,t.a,t.b)<=eps)join(s.road,t.road);
  // Crossings, over every cell the segment passes through.
  const seen=new Set();
  const x0=Math.floor(Math.min(s.a[0],s.b[0])/CELL),x1=Math.floor(Math.max(s.a[0],s.b[0])/CELL);
  const y0=Math.floor(Math.min(s.a[1],s.b[1])/CELL),y1=Math.floor(Math.max(s.a[1],s.b[1])/CELL);
  for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++)for(const t of bins.get(x+','+y)||[]){
   if(t.road===s.road||seen.has(t))continue;seen.add(t);
   if(find(t.road)!==find(s.road)&&segmentIntersect(s.a,s.b,t.a,t.b).kind!=='none')join(s.road,t.road);
  }
 }
 const anchored=new Set();
 roads.forEach((road,index)=>{
  const p=road.properties;
  if(ANCHOR_CLASSES.has(p.class)||ANCHOR_ROLES.has(p.role)
     ||gates.some(gate=>road.geometry.coordinates.some(q=>inside(q,points(gate)))))anchored.add(find(index));
 });
 // A settlement with no gate, approach or main road -- a hamlet on its own --
 // is anchored by its longest network.
 if(!anchored.size&&segments.length){const length=new Map();for(const s of segments){const r=find(s.road);length.set(r,(length.get(r)||0)+Det.hypot(s.b[0]-s.a[0],s.b[1]-s.a[1]));}
  anchored.add([...length].sort((x,y)=>y[1]-x[1])[0][0]);}
 return {features,roads,segments,bins,find,join,anchored};
}

/** The road network as the report sees it: `roads`, `segments`, `find(roadIndex)`
 *  for its group and the `anchored` group roots. Used to re-route broken streets. */
export function roadNetwork(scene,{eps=1.5}={}){return network(scene,eps);}

/**
 * The report for a scene: `unreachable` lists `{id, kind, reason}` with
 * reason `'no-street'` (no road within reach) or `'cut-off'` (only roads cut
 * off from the town's streets); `components` and `anchored` count the road
 * network's separate parts and how many of them reach the town.
 *
 * Two roads are joined where they cross or where one ends on the other
 * (within `eps` metres) -- a farm track starts partway along its lane.
 */
export function navigabilityReport(scene,{reach=12,eps=1.5}={}){
 const net=network(scene,eps),{roads,bins,find,anchored}=net;
 // A building inside a castle's ward is reached across its courtyard from the castle's
 // gate, not from a street of its own.
 const buildings=net.features.filter(f=>CHECKED_KINDS.has(f.properties?.kind)&&!f.properties.hidden&&!f.properties.castle_ward&&f.geometry?.type==='Polygon');
 if(!roads.length)return {unreachable:buildings.map(f=>({id:f.id,kind:f.properties.kind,reason:'no-street'})),components:0,anchored:0,checked:buildings.length};
 // A market town's market place is open ground on its high street: the houses that
 // front it across the place are reached over it, as a green's are.
 const places=net.features.filter(f=>f.properties?.kind==='market'&&f.properties.role==='market-place'&&f.geometry?.type==='Polygon').map(points)
  .filter(ring=>ring.some(p=>near(bins,p).some(s=>anchored.has(find(s.road))&&distToSegment(p,s.a,s.b)<=s.half+reach)));
 const onPlace=p=>places.some(ring=>ring.some((q,k)=>k&&distToSegment(p,ring[k-1],q)<=reach));
 const unreachable=[];
 for(const building of buildings){
  let close=false,linked=places.length>0&&points(building).some(onPlace),group=null;
  for(const p of points(building)){
   for(let dx=-1;dx<=1&&!linked;dx++)for(let dy=-1;dy<=1&&!linked;dy++){
    for(const s of near(bins,[p[0]+dx*CELL,p[1]+dy*CELL])){
     if(distToSegment(p,s.a,s.b)<=s.half+reach){close=true;group=find(s.road);if(anchored.has(group)){linked=true;break;}}
    }
   }
   if(linked)break;
  }
  if(!linked)unreachable.push({id:building.id,kind:building.properties.kind,reason:close?'cut-off':'no-street',...(close?{group:roads[group].id}:{})});
 }
 return {unreachable,components:new Set(roads.map((_,i)=>find(i))).size,anchored:anchored.size,checked:buildings.length,crossings:streetCrossings(scene)};
}

/** What a street's centreline may never pass through: a building's footprint or a tower. */
export const FOOTPRINT_KINDS=new Set([...CHECKED_KINDS,'tower','gatehouse','keep','barracks','stable','kitchen','windmill','watermill']);

/**
 * Streets whose centreline passes through a building or a tower, as
 * `{road, building, kind}`. A generated plan has none: its lanes stop at the
 * block's edge, its approaches enter the town along the plan's own streets and
 * its towers stand beside the roads that pass the wall. Touching an outline is
 * not crossing it.
 */
export function streetCrossings(scene){
 const features=scene?.features||[],out=[],bins=new Map();
 for(const f of features){
  if(!FOOTPRINT_KINDS.has(f.properties?.kind)||f.properties.hidden||f.geometry?.type!=='Polygon')continue;
  const ring=f.geometry.coordinates[0].slice(0,-1),xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]),o={f,ring};
  for(let x=Math.floor(Math.min(...xs)/CELL);x<=Math.floor(Math.max(...xs)/CELL);x++)for(let y=Math.floor(Math.min(...ys)/CELL);y<=Math.floor(Math.max(...ys)/CELL);y++){const k=x+','+y;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(o);}
 }
 for(const road of features){
  if(road.properties?.kind!=='road'||road.properties.hidden||road.geometry?.type!=='LineString')continue;
  const c=road.geometry.coordinates,hit=new Set();
  for(let i=1;i<c.length;i++){
   const a=c[i-1],b=c[i],seen=new Set();
   for(let x=Math.floor(Math.min(a[0],b[0])/CELL);x<=Math.floor(Math.max(a[0],b[0])/CELL);x++)for(let y=Math.floor(Math.min(a[1],b[1])/CELL);y<=Math.floor(Math.max(a[1],b[1])/CELL);y++)for(const o of bins.get(x+','+y)||[]){
    if(seen.has(o)||hit.has(o))continue;seen.add(o);
    const crossing=inside([(a[0]+b[0])/2,(a[1]+b[1])/2],o.ring)||o.ring.some((p,k)=>{const s=segmentIntersect(a,b,p,o.ring[(k+1)%o.ring.length]);return s.kind==='point'&&s.t>1e-6&&s.t<1-1e-6&&s.u>1e-6&&s.u<1-1e-6;});
    if(crossing){hit.add(o);out.push({road:road.id,building:o.f.id,kind:o.f.properties.kind});}
   }
  }
 }
 return out;
}

/** What a new lane may not pass through. */
const BLOCKING_AREAS=new Set([...CHECKED_KINDS,'windmill','watermill','tower','gatehouse','keep','barracks','stable','kitchen','water','dock']);
const BLOCKING_LINES=new Set(['wall']);
export const MAX_LINK_M=400;
export const MAX_LINKS=200;

function closestOn(p,a,b){const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return [a[0]+dx*t,a[1]+dy*t];}

/**
 * Lanes that would join what an edit cut off back to the town's streets:
 * one for each road group that cut-off buildings stand beside, and one for
 * each building with no road beside it. Each is the shortest link, at most
 * `maxLink` metres, that passes through no building, wall or water; a group
 * joined early is part of the network for the next. Returns the new road
 * features, ready to add in one step, and what could not be joined.
 */
export function reconnectLanes(scene,{reach=12,eps=1.5,maxLink=MAX_LINK_M,limit=MAX_LINKS,idPrefix='author:reconnect'}={}){
 const report=navigabilityReport(scene,{reach,eps});
 if(!report.unreachable.length)return {features:[],unjoined:[]};
 const net=network(scene,eps),{roads,segments,bins,find,anchored}=net;
 const byId=new Map(net.features.map(f=>[f.id,f]));
 // Obstacles, binned by their bounding boxes.
 const obstacles=[],obstacleBins=new Map();
 for(const f of net.features){
  const kind=f.properties?.kind;if(f.properties?.hidden)continue;
  const area=BLOCKING_AREAS.has(kind)&&f.geometry?.type==='Polygon',line=BLOCKING_LINES.has(kind)&&f.geometry?.type==='LineString';
  if(!area&&!line)continue;
  const pts=points(f),o={id:f.id,pts,area};obstacles.push(o);
  const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
  for(let x=Math.floor(Math.min(...xs)/CELL);x<=Math.floor(Math.max(...xs)/CELL);x++)for(let y=Math.floor(Math.min(...ys)/CELL);y<=Math.floor(Math.max(...ys)/CELL);y++){const k=x+','+y;if(!obstacleBins.has(k))obstacleBins.set(k,[]);obstacleBins.get(k).push(o);}
 }
 const clear=(a,b,own)=>{
  const seen=new Set();
  const x0=Math.floor(Math.min(a[0],b[0])/CELL),x1=Math.floor(Math.max(a[0],b[0])/CELL),y0=Math.floor(Math.min(a[1],b[1])/CELL),y1=Math.floor(Math.max(a[1],b[1])/CELL);
  for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++)for(const o of obstacleBins.get(x+','+y)||[]){
   if(seen.has(o)||o.id===own)continue;seen.add(o);
   const n=o.pts.length,edges=o.area?n:n-1;
   for(let i=0;i<edges;i++)if(segmentIntersect(a,b,o.pts[i],o.pts[(i+1)%n]).kind!=='none')return false;
   if(o.area&&(inside([(a[0]+b[0])/2,(a[1]+b[1])/2],o.pts)))return false;
  }
  return true;
 };
 // Nearest points on the anchored network, nearest first, out to `maxLink`.
 const targets=p=>{
  const out=[],seen=new Set(),rings=Math.ceil(maxLink/CELL)+1,cx=Math.floor(p[0]/CELL),cy=Math.floor(p[1]/CELL);
  for(let r=0;r<=rings;r++)for(let x=cx-r;x<=cx+r;x++)for(let y=cy-r;y<=cy+r;y++){
   if(Math.max(Math.abs(x-cx),Math.abs(y-cy))!==r)continue;
   for(const s of bins.get(x+','+y)||[]){if(seen.has(s)||!anchored.has(find(s.road)))continue;seen.add(s);
    const q=closestOn(p,s.a,s.b),d=Det.hypot(q[0]-p[0],q[1]-p[1]);if(d<=maxLink)out.push({q,d,s});}
  }
  return out.sort((u,v)=>u.d-v.d);
 };
 const features=[],unjoined=[];let serial=0;
 const round=v=>Math.round(v*1000)/1000;
 const lay=(from,to,s)=>{
  features.push({type:'Feature',id:`${idPrefix}:${Date.now().toString(36)}:${serial++}`,
   properties:{kind:'road',class:'local',role:'lane',width:3.5,name:'Reconnecting lane'},
   geometry:{type:'LineString',coordinates:[from.map(round),to.map(round)]}});
 };
 // Cut-off road groups, nearest to the network first.
 const groups=[...new Set(report.unreachable.filter(row=>row.reason==='cut-off').map(row=>find(roads.findIndex(r=>r.id===row.group))))];
 const options=groups.map(root=>{
  const ends=segments.filter(s=>find(s.road)===root).flatMap(s=>[s.a,s.b]);
  const tries=[];for(const p of ends)for(const t of targets(p).slice(0,6))tries.push({p,...t});
  tries.sort((u,v)=>u.d-v.d);return {root,tries};
 }).sort((u,v)=>(u.tries[0]?.d??Infinity)-(v.tries[0]?.d??Infinity));
 for(const {root,tries} of options){
  if(features.length>=limit)break;
  const pick=tries.find(t=>clear(t.p,t.q,null));
  if(!pick){unjoined.push({group:roads[root].id});continue;}
  lay(pick.p,pick.q,pick.s);anchored.add(root);
 }
 // Buildings with no road beside them: a lane from their nearest corner.
 for(const row of report.unreachable){
  if(row.reason!=='no-street')continue;
  if(features.length>=limit){unjoined.push({building:row.id});continue;}
  const building=byId.get(row.id),tries=[];
  for(const p of points(building))for(const t of targets(p).slice(0,4))tries.push({p,...t});
  tries.sort((u,v)=>u.d-v.d);
  const pick=tries.find(t=>clear(t.p,t.q,building.id));
  if(pick)lay(pick.p,pick.q,pick.s);else unjoined.push({building:row.id});
 }
 return {features,unjoined};
}
