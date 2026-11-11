/* SPDX-License-Identifier: MIT. How the town grew (F-4h).

   The generator builds a town outward from where its roads meet, and a real
   town grows the same way: from a market at a crossing, along the great
   roads first, filling the lanes between them later, its poor quarters and
   smallholdings last and its walls when there was a town worth walling. This
   reads that order back out of the finished plan. Every building's age is
   the distance a traveller walks from the market to reach it, cheaper along
   the main roads than down a lane; the town's buildings are split into four
   phases by that distance, and every street, yard and cart follows the
   buildings it serves. It is an inference from the plan, not a simulated
   history, and the page says so. */
import * as Det from './cartovox-settlement-math.js';

export const PHASES=Object.freeze([
 {phase:1,title:'The first settlement',summary:'Where the roads meet: the market and the first houses around it.'},
 {phase:2,title:'The early town',summary:'Houses along the great roads and the streets nearest the market.'},
 {phase:3,title:'The growing town',summary:'The lanes between the roads filled in; the first poor quarters.'},
 {phase:4,title:'The town today',summary:'Everything in the plan, its outer quarters and its walls.'},
]);

/* Share of the town's buildings standing by the end of phases 1, 2 and 3. */
const SHARES=[.14,.38,.68];
/* How much cheaper a traveller finds each kind of road than walking across
   open ground, which costs 1.6 a metre. */
const ROAD_COST={royal:.45,main:.5,'farm-spine':.7,town:.75,local:1,lane:1.1,'farm-access':1.2};
const CROSS_COUNTRY=1.6;
/* Buildings, whose age sets everyone else's. */
const LANDMARK_FIRST=new Set(['market']);
const LATE_WARDS=new Set(['slum']);
const LATE_KINDS=new Set(['shanty']);
/* Built when the town was at its height. */
const PERIMETER=new Set(['wall','tower','gate','gatehouse','moat']);
/* The land the town stands on, there from the start. */
const LAND=new Set(['woodland','meadow','field','aquifer','water','bar','terrace','tree','shrub','spring','well','cistern']);
/* A yard, cart or garden this far from any building is the countryside's. */
const NEAR=90;
const CELL=40;

const ring=feature=>feature.geometry?.type==='Polygon'?feature.geometry.coordinates[0]:feature.geometry?.coordinates||[];
function centroid(feature){
 const points=ring(feature);let x=0,y=0,n=0;
 for(const p of points){if(Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])){x+=p[0];y+=p[1];n++;}}
 return n?[x/n,y/n]:null;
}
const isBuilding=feature=>Boolean(feature.properties?.roof)||Boolean(feature.properties?.ward)&&feature.geometry?.type==='Polygon';
const key=p=>`${Math.round(p[0]*10)},${Math.round(p[1]*10)}`;

/* A binary heap keyed on distance, for the walk out from the market. */
function heap(){
 const items=[];
 return {
  size:()=>items.length,
  push(item){items.push(item);let i=items.length-1;while(i){const up=(i-1)>>1;if(items[up][0]<=items[i][0])break;[items[up],items[i]]=[items[i],items[up]];i=up;}},
  pop(){const top=items[0],last=items.pop();if(items.length){items[0]=last;let i=0;for(;;){const l=2*i+1,r=l+1;let m=i;if(l<items.length&&items[l][0]<items[m][0])m=l;if(r<items.length&&items[r][0]<items[m][0])m=r;if(m===i)break;[items[m],items[i]]=[items[i],items[m]];i=m;}}return top;},
 };
}

/** Where the town began: its market if it has one, else the plan's centre. */
export function townHeart(scene){
 const market=(scene?.features||[]).find(f=>f.properties?.kind==='market'&&!f.properties.hidden);
 return (market&&centroid(market))||[0,0];
}

/**
 * The walk from the market to every road vertex: along roads at each road's
 * cost, across country at CROSS_COUNTRY, so a street cut off from the rest is
 * still reached, only later.
 */
function roadWalk(roads,heart){
 const nodes=new Map(),edges=new Map();
 const node=p=>{const k=key(p);if(!nodes.has(k))nodes.set(k,{p,d:Det.hypot(p[0]-heart[0],p[1]-heart[1])*CROSS_COUNTRY});return k;};
 for(const road of roads){
  const cost=ROAD_COST[road.properties.class]??1,c=road.geometry.coordinates;
  for(let i=1;i<c.length;i++){
   const a=node(c[i-1]),b=node(c[i]),w=Det.hypot(c[i][0]-c[i-1][0],c[i][1]-c[i-1][1])*cost;
   if(!edges.has(a))edges.set(a,[]);if(!edges.has(b))edges.set(b,[]);
   edges.get(a).push([b,w]);edges.get(b).push([a,w]);
  }
 }
 const queue=heap();
 for(const [k,value] of nodes)queue.push([value.d,k]);
 while(queue.size()){
  const [d,k]=queue.pop();
  if(d>nodes.get(k).d)continue;
  for(const [other,w] of edges.get(k)||[]){
   const next=d+w,target=nodes.get(other);
   if(next<target.d){target.d=next;queue.push([next,other]);}
  }
 }
 return [...nodes.values()];
}

function binned(items,at){
 const bins=new Map();
 for(const item of items){const p=at(item),k=`${Math.floor(p[0]/CELL)},${Math.floor(p[1]/CELL)}`;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(item);}
 return bins;
}
function nearby(bins,p,reach=1){
 const x=Math.floor(p[0]/CELL),y=Math.floor(p[1]/CELL),out=[];
 for(let dx=-reach;dx<=reach;dx++)for(let dy=-reach;dy<=reach;dy++)out.push(...(bins.get(`${x+dx},${y+dy}`)||[]));
 return out;
}

/**
 * Every feature's growth phase (1 to 4), by feature id.
 *
 * Returns {phases: Map, thresholds: [three walk distances], heart, counts:
 * buildings standing in each phase (cumulative), total buildings}.
 */
export function growthPhases(scene){
 const features=(scene?.features||[]).filter(f=>f&&f.geometry&&f.properties);
 const heart=townHeart(scene);
 const roads=features.filter(f=>f.properties.kind==='road'&&f.geometry.type==='LineString'&&f.geometry.coordinates.length>=2);
 const vertices=roadWalk(roads,heart),vertexBins=binned(vertices,v=>v.p);
 const walk=p=>{
  let best=Det.hypot(p[0]-heart[0],p[1]-heart[1])*CROSS_COUNTRY;
  for(const v of nearby(vertexBins,p,2)){const d=v.d+Det.hypot(p[0]-v.p[0],p[1]-v.p[1])*CROSS_COUNTRY;if(d<best)best=d;}
  return best;
 };
 const buildings=features.filter(isBuilding).map(f=>({feature:f,at:centroid(f)})).filter(row=>row.at);
 for(const row of buildings)row.walk=walk(row.at);
 const sorted=buildings.map(row=>row.walk).sort((a,b)=>a-b);
 const quantile=share=>sorted.length?sorted[Math.min(sorted.length-1,Math.max(0,Math.ceil(share*sorted.length)-1))]:0;
 const thresholds=SHARES.map(quantile);
 const phaseOf=d=>d<=thresholds[0]?1:d<=thresholds[1]?2:d<=thresholds[2]?3:4;
 const phases=new Map();
 // The first shrine: the one nearest the market stood from the start.
 const temples=buildings.filter(row=>row.feature.properties.kind==='temple').sort((a,b)=>a.walk-b.walk);
 for(const row of buildings){
  const props=row.feature.properties;
  let phase=phaseOf(row.walk);
  if(LATE_WARDS.has(props.ward)||LATE_KINDS.has(props.kind))phase=Math.max(phase,3);
  if(row===temples[0])phase=1;
  row.phase=phase;
  phases.set(row.feature.id,phase);
 }
 const buildingBins=binned(buildings,row=>row.at);
 for(const feature of features){
  if(phases.has(feature.id))continue;
  const kind=feature.properties.kind;
  let phase;
  if(LANDMARK_FIRST.has(kind))phase=1;
  else if(PERIMETER.has(kind))phase=4;
  else if(kind==='road'){
   // The roads the town grew along were there before it; a street is laid
   // when the town reaches its nearer end.
   const cls=feature.properties.class,role=feature.properties.role;
   if(cls==='main'||cls==='royal'||role==='approach'||cls==='farm-access'||cls==='farm-spine')phase=1;
   else phase=phaseOf(Math.min(...feature.geometry.coordinates.map(walk)));
  }else if(LAND.has(kind))phase=1;
  else{
   // Yards, carts and gardens belong to the nearest building; out in the
   // fields they belong to the countryside, there from the start.
   const at=centroid(feature);
   let best=null,bestD=NEAR;
   if(at)for(const row of nearby(buildingBins,at,Math.ceil(NEAR/CELL))){const d=Det.hypot(at[0]-row.at[0],at[1]-row.at[1]);if(d<bestD){bestD=d;best=row;}}
   phase=best?best.phase:1;
  }
  phases.set(feature.id,phase);
 }
 const counts=[1,2,3,4].map(p=>buildings.filter(row=>row.phase<=p).length);
 return {phases,thresholds,heart,counts,total:buildings.length};
}

/** The scene as it stood at the end of a phase: later features left out. */
export function sceneAtPhase(scene,phase,phases){
 if(phase>=4)return scene;
 return {...scene,features:scene.features.filter(f=>(phases.get(f.id)??1)<=phase)};
}
