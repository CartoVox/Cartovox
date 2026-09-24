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
 const features=scene?.features||[];
 const roads=features.filter(f=>f.properties?.kind==='road'&&!f.properties.hidden&&f.geometry?.type==='LineString'&&f.geometry.coordinates.length>=2);
 const gates=features.filter(f=>f.properties?.kind==='gate'&&!f.properties.hidden&&f.geometry?.type==='Polygon');
 const buildings=features.filter(f=>CHECKED_KINDS.has(f.properties?.kind)&&!f.properties.hidden&&f.geometry?.type==='Polygon');
 if(!roads.length)return {unreachable:buildings.map(f=>({id:f.id,kind:f.properties.kind,reason:'no-street'})),components:0,anchored:0,checked:buildings.length};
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
 const anchoredRoot=new Set();
 roads.forEach((road,index)=>{
  const p=road.properties;
  if(ANCHOR_CLASSES.has(p.class)||ANCHOR_ROLES.has(p.role)
     ||gates.some(gate=>road.geometry.coordinates.some(q=>inside(q,points(gate)))))anchoredRoot.add(find(index));
 });
 const roots=new Set(roads.map((_,i)=>find(i)));
 // A settlement with no gate, approach or main road -- a hamlet on its own --
 // is anchored by its longest network.
 if(!anchoredRoot.size){const length=new Map();for(const s of segments){const r=find(s.road);length.set(r,(length.get(r)||0)+Math.hypot(s.b[0]-s.a[0],s.b[1]-s.a[1]));}
  anchoredRoot.add([...length].sort((x,y)=>y[1]-x[1])[0][0]);}
 const unreachable=[];
 for(const building of buildings){
  let close=false,linked=false;
  for(const p of points(building)){
   for(let dx=-1;dx<=1&&!linked;dx++)for(let dy=-1;dy<=1&&!linked;dy++){
    for(const s of near(bins,[p[0]+dx*CELL,p[1]+dy*CELL])){
     if(distToSegment(p,s.a,s.b)<=s.half+reach){close=true;if(anchoredRoot.has(find(s.road))){linked=true;break;}}
    }
   }
   if(linked)break;
  }
  if(!linked)unreachable.push({id:building.id,kind:building.properties.kind,reason:close?'cut-off':'no-street'});
 }
 return {unreachable,components:roots.size,anchored:[...anchoredRoot].length,checked:buildings.length};
}
