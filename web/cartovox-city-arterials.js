/* SPDX-License-Identifier: MIT
 * CartoVox city arterials (Delta V15): the high roads, ring roads and bridges a city's
 * districts are cut from.
 *
 * Roads come in from the country along the bearings the world gives the place (and, for
 * a large city, from more directions besides), and each is routed to the centre along
 * the cheapest way over the footprint's ground: round a hill rather than over it, across
 * water only at a bridge. Where an earlier era was walled, its wall line carries a ring
 * road. The author's own arterials are kept exactly where they were drawn.
 */
import {layoutOf} from './cartovox-city-layout.js';
import {architecture,styleRoads} from './cartovox-city-styles.js';
import {travel,cellCentre,cellOf,nearestBuildable,traceLoops,loopArea,simplifyLine,smoothLoop,chaikin,lineLength} from './cartovox-city-footprint.js';
import * as Det from './cartovox-settlement-math.js';
import {bastionedTrace,frontsForCircuit,nearestCurtain,ravelinForGate} from './cartovox-city-bastions.js';
import {BRIDGE_COST_PER_M} from './cartovox-city-water.js';

/** Road classes, as the chunk's `streets.class` names them, and their widths in metres.
    A high road is twelve metres between the house fronts, a medieval high street's width:
    at sixteen the roads through an old town read as boulevards cut through it. A street
    and a lane are their ranks' widths in the districts' own fabric
    (cartovox-settlement-graph.js RANK_WIDTH), so the network's lanes are no wider than
    the streets they join. */
export const ARTERIAL_CLASS={high:{cls:'royal',width:12},avenue:{cls:'main',width:12},street:{cls:'town',width:7},lane:{cls:'local',width:5}};
/** A wall's thickness, added to the ring road that runs along it. */
export const WALL_M=5;
/** The way along a wall: a main street's nine metres beside it, the wall's ground with it. */
const RING_M=9;
/* The least mean width (twice the area over the length of its cell outline) of ground a
   wall is built round, metres. */
const WALL_MIN_WIDTH_M=60;

function hash32(text){
 let h=0x811c9dc5;
 for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,0x01000193)>>>0;}
 return h>>>0;
}
export {hash32};

/** A compass bearing (0 north, clockwise) as a unit vector in the frame (x east, y south). */
const bearingVector=deg=>[Det.sin(deg*Math.PI/180),-Det.cos(deg*Math.PI/180)];

/** How many high roads a city of this size has. */
export function roadCount(population){return Math.max(population<3000?3:4,Math.min(10,Math.round(4+2*Det.log2(Math.max(1,population/50000)))));}
/** A town under 30,000 people has narrower high roads, down to three quarters as wide
    at a few thousand: nine metres, as wide as its districts' main streets and no
    narrower (at half, a small town's high road was narrower than its own main street). */
export function roadScale(population){return Math.max(.75,Math.min(1,Math.sqrt(population/30000)));}

/* The footprint cell furthest out along a direction, staying near the line. */
function entryCell(grid,inside,cells,centre,u){
 let best=-1,score=-Infinity;
 for(const i of cells){
  const p=cellCentre(grid,i),dx=p[0]-centre[0],dy=p[1]-centre[1];
  const along=dx*u[0]+dy*u[1],across=Math.abs(dx*u[1]-dy*u[0]);
  if(along<=0)continue;
  const s=along-1.5*across;
  if(s>score){score=s;best=i;}
 }
 return best;
}

/* A path of cells from i back to the root of a travel tree. */
function pathToRoot(pred,i){
 const out=[i];
 for(let guard=0;pred[out.at(-1)]>=0&&guard<1e6;guard++)out.push(pred[out.at(-1)]);
 return out;
}

/** Two high-road bridges over one channel stand at least this far apart, side to side. */
export const BRIDGE_GAP_M=250;
/** A city on both banks of its river of this many people or more has a bridge for about
    every MORE_BRIDGES_FROM people, each at least BRIDGE_SPACING_M from another. */
export const MORE_BRIDGES_FROM=20000,BRIDGE_SPACING_M=450;

/*
 * Whether the crossing a→b is a near twin of one of `spans` (bridges already laid, each
 * {child, a, b}, a on the far side from the centre): about parallel, over the same stretch
 * of water and within BRIDGE_GAP_M of it side to side. Returns that span, or null.
 */
function twinSpan(spans,a,b){
 const L=Det.hypot(b[0]-a[0],b[1]-a[1])||1,u=[(b[0]-a[0])/L,(b[1]-a[1])/L],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
 for(const s of spans){
  const l=Det.hypot(s.b[0]-s.a[0],s.b[1]-s.a[1])||1,v=[(s.b[0]-s.a[0])/l,(s.b[1]-s.a[1])/l];
  // Same way over (the far bank to the near), not a bridge in line with it over the next
  // thread of a braided river.
  if(u[0]*v[0]+u[1]*v[1]<.85)continue;
  const o=[(s.a[0]+s.b[0])/2-m[0],(s.a[1]+s.b[1])/2-m[1]];
  const along=Math.abs(o[0]*u[0]+o[1]*u[1]),across=Math.abs(o[0]*u[1]-o[1]*u[0]);
  if(along<Math.max(L,l)/2&&across<BRIDGE_GAP_M)return s;
 }
 return null;
}

/* A way over dry footprint ground from cell `from` to cell `to`, no further than `reach`
   metres from `from`: a list of cells, or null. */
function bankWay(grid,foot,from,to,reach){
 const {cols}=grid,start=cellCentre(grid,from),pred=new Map([[from,-1]]),queue=[from];
 for(let k=0;k<queue.length;k++){
  const i=queue[k];
  if(i===to){
   const way=[i];
   while(pred.get(way.at(-1))>=0)way.push(pred.get(way.at(-1)));
   return way.reverse();
  }
  const c=i%cols;
  for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]){
   const cc=c+dx,rr=(i-c)/cols+dy;
   if(cc<0||rr<0||cc>=cols||rr>=grid.rows)continue;
   const j=rr*cols+cc;
   if(pred.has(j)||grid.water[j]||!foot.inside[j])continue;
   const q=cellCentre(grid,j);
   if(Det.hypot(q[0]-start[0],q[1]-start[1])>reach)continue;
   pred.set(j,i);queue.push(j);
  }
 }
 return null;
}

/* The last dry point before water on the way from a to b, so a bridge lands on its banks. */
function shore(grid,a,b){
 const steps=Math.max(2,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/(grid.cell/4)));
 let last=a;
 for(let k=1;k<=steps;k++){
  const p=[a[0]+(b[0]-a[0])*k/steps,a[1]+(b[1]-a[1])*k/steps],i=cellOf(grid,p);
  if(i<0||grid.water[i])return last;
  last=p;
 }
 return last;
}

/**
 * The network of a city. Returns {lines, nodes, walls, bridges, harbour, centreCell}:
 *  - lines: [{id, points, class, width, kind: 'radial'|'ring'|'author'|'outline'|'bridge'|'avenue'}];
 *  - walls: [{id, era, ring, gates: [{point, arterial}], length_m, demolished}];
 *  - bridges: [{id, a, b, width, arterial}].
 */
export function planArterials(grid,foot,{centre,satellites=[],population,eras,recipe,intent,planned=false,harbour:harbourAt=null,links=[],keep=null,crossings=[]}){
 const cells=[],scale=roadScale(population);
 for(let i=0;i<grid.n;i++)if(foot.inside[i])cells.push(i);
 const root=nearestBuildable(grid,centre);
 const tree=travel(grid,[{cell:root}],{maxSpan:Infinity,allowed:i=>foot.inside[i]===1,links});
 // The longest span the growth crossed is the longest a road may cross.
 const lines=[],bridges=[],nodes=[{id:'centre',point:cellCentre(grid,root),kind:'centre'}];

 // Where the roads come in: the world's bearings first, then evenly between them. Two
 // world roads arriving on one bearing (a trunk road and a spur) are one road here; a
 // railway or a sea lane is no street.
 const asked=[];
 for(const r of Array.isArray(recipe.settlement.roadBearings)?recipe.settlement.roadBearings:[]){
  const b=typeof r==='number'?r:Number(r?.bearing_deg);
  if(!Number.isFinite(b)||r?.kind==='sea'||r?.route_type==='railway')continue;
  if(asked.some(o=>Math.abs(((o-b)%360+540)%360-180)<8))continue;
  asked.push(b);
 }
 const count=layoutOf(recipe).roads;
 if(count!==undefined)asked.splice(Number(count));
 const bearings=[...asked];
 const askedCount=Number(recipe.settlement.roadCount);
 const want=count!==undefined?Number(count):Math.max(Number.isInteger(askedCount)&&askedCount>0?Math.min(24,askedCount):roadCount(population),asked.length);
 const phase=(hash32(`${recipe.seed>>>0}:roads`)%360);
 for(let k=0;bearings.length<want&&k<want*4;k++){
  const b=(phase+k*360/want+(k>=want?180/want:0))%360;
  if(bearings.every(o=>Math.abs(((o-b)%360+540)%360-180)>=360/want*.6))bearings.push(b);
 }
 const centrePoint=cellCentre(grid,root);
 let reach=0;
 for(const i of cells){const p=cellCentre(grid,i);reach=Math.max(reach,Det.hypot(p[0]-centrePoint[0],p[1]-centrePoint[1]));}
 const targets=[];
 bearings.forEach((b,k)=>{
  const i=entryCell(grid,foot.inside,cells,centrePoint,bearingVector(b));
  if(i<0)return;
  const p=cellCentre(grid,i),r=Det.hypot(p[0]-centrePoint[0],p[1]-centrePoint[1]);
  // A road the world brings in keeps its way into the town even where the town reaches
  // only a little way that side (a river or a hill hems it in): a capital whose world
  // roads came in from the north grew south and left them with no road at all. Its
  // gate carries the world's bearing, so the road runs on the way the world's goes.
  const world=k<asked.length;
  if(r<(world?Math.max(2*grid.cell,reach*.08):reach*.3))return;
  if(targets.some(t=>Det.hypot(t.point[0]-p[0],t.point[1]-p[1])<(world?Math.max(4*grid.cell,reach*.06):reach*.22)))return;
  targets.push({cell:i,point:p,kind:'gate',...(world?{bearing:b}:{})});
 });
 for(const s of satellites){const i=nearestBuildable(grid,s);if(i>=0&&foot.inside[i])targets.push({cell:i,point:cellCentre(grid,i),kind:'centre'});}
 // A harbour: the shore of the city's best harbour site (cartovox-city-water.js
 // harbourSites) when it has one, otherwise the navigable shore nearest the centre.
 let harbour=null;
 if(harbourAt){
  const i=nearestBuildable(grid,harbourAt,6);
  if(i>=0&&foot.inside[i]&&Number.isFinite(tree.cost[i]))harbour=i;
 }
 if(harbour===null){
  let best=Infinity;
  for(const i of cells){
   const c=i%grid.cols,r=(i-c)/grid.cols;
   const wet=[[1,0],[-1,0],[0,1],[0,-1]].some(([dx,dy])=>{const cc=c+dx,rr=r+dy;if(cc<0||rr<0||cc>=grid.cols||rr>=grid.rows)return false;const b=grid.water[rr*grid.cols+cc];return b&&['sea','lake'].includes(grid.bodies[b-1].kind);});
   if(!wet)continue;
   const d=tree.cost[i];
   if(d<best){best=d;harbour=i;}
  }
  if(harbour!==null)targets.push({cell:harbour,point:cellCentre(grid,harbour),kind:'harbour'});
 }

 // Every piece of ground the city crossed water to (an island, the far bank) has a road
 // to it, over the bridge the growth found: from its cell nearest the centre.
 {
  const seen=new Uint8Array(grid.n),{cols}=grid;
  for(const s of cells){
   if(seen[s])continue;
   let best=s;
   const queue=[s];seen[s]=1;
   for(let k=0;k<queue.length;k++){
    const i=queue[k],c=i%cols;
    if(tree.cost[i]<tree.cost[best])best=i;
    for(const j of [c>0?i-1:-1,c<cols-1?i+1:-1,i-cols,i+cols])if(j>=0&&j<grid.n&&!seen[j]&&foot.inside[j]){seen[j]=1;queue.push(j);}
   }
   if(best!==root&&queue.length*grid.cell*grid.cell>=20000&&Number.isFinite(tree.cost[best])&&!queue.includes(root))targets.push({cell:best,point:cellCentre(grid,best),kind:'landing'});
  }
 }
 // Every road back to the centre over the cost tree; shared stretches are one road.
 const used=new Map();// child cell → parent cell
 const ends=new Set([root]);
 // The bridges the roads cross so far. Two roads the cost tree took over one channel a
 // few dozen metres apart (a delta city had two high-road bridges 63 m apart, side by
 // side) are one: the later road runs along its bank to the first bridge instead.
 const spans=[];
 for(const t of targets){
  if(!Number.isFinite(tree.cost[t.cell]))continue;
  const path=pathToRoot(tree.pred,t.cell);
  ends.add(t.cell);
  for(let k=0;k+1<path.length;k++){
   const child=path[k],parent=path[k+1];
   // On from here the road is one already laid.
   if(used.has(child))break;
   if(tree.bridge.get(child)?.from===parent){
    const a=cellCentre(grid,child),b=cellCentre(grid,parent),twin=twinSpan(spans,a,b);
    const way=twin&&bankWay(grid,foot,child,twin.child,2*BRIDGE_GAP_M+Det.hypot(twin.a[0]-a[0],twin.a[1]-a[1]));
    if(way){
     for(let j=0;j+1<way.length&&!used.has(way[j]);j++)used.set(way[j],way[j+1]);
     break;
    }
    if(!twin)spans.push({child,a,b});
   }
   used.set(child,parent);
  }
  nodes.push({id:`${t.kind}-${t.cell.toString(36)}`,point:t.point,kind:t.kind,...(Number.isFinite(t.bearing)?{bearing:t.bearing}:{})});
 }
 const children=new Map();
 for(const [child,parent] of used){const list=children.get(parent);if(list)list.push(child);else children.set(parent,[child]);}
 // A step is a bridge when the cost tree crossed water to make it, a stair when it
 // climbed ground too steep to build on.
 const isBridge=child=>used.has(child)&&tree.bridge.get(child)?.from===used.get(child);
 const isStair=child=>used.has(child)&&tree.stair?.get(child)?.from===used.get(child);
 const bridgeParents=new Set([...used.keys()].filter(c=>isBridge(c)||isStair(c)).map(c=>used.get(c)));
 // Roads break at the centre, their ends, junctions, bridge landings and stair feet.
 const stop=i=>i===root||ends.has(i)||(children.get(i)?.length||0)!==1||isBridge(i)||isStair(i)||bridgeParents.has(i);
 const landings=new Map();
 for(const start of [...used.keys()].sort((p,q)=>p-q)){
  if(!stop(start))continue;
  if(isStair(start)){
   // A stair (or a ramp in turns) straight up the steep ground, drawn stepped.
   const from=used.get(start),a=cellCentre(grid,start),b=cellCentre(grid,from);
   const id=`s${Math.min(start,from).toString(36)}-${Math.max(start,from).toString(36)}`;
   lines.push({id,points:[a,b],class:ARTERIAL_CLASS.lane.cls,width:ARTERIAL_CLASS.lane.width,kind:'stair',stepped:true});
   continue;
  }
  if(isBridge(start)){
   const from=used.get(start),a=cellCentre(grid,start),b=cellCentre(grid,from);
   const id=`b${Math.min(start,from).toString(36)}-${Math.max(start,from).toString(36)}`;
   const pa=shore(grid,a,b),pb=shore(grid,b,a);
   lines.push({id,points:[pa,pb],class:'royal',width:Math.round(ARTERIAL_CLASS.high.width*scale),kind:'bridge',bridge:true});
   bridges.push({id:`arterials:bridge:${bridges.length}`,a:pa,b:pb,width:Math.round(ARTERIAL_CLASS.high.width*scale),arterial:id});
   landings.set(start,pa);landings.set(from,pb);
   continue;
  }
  const chain=[start];
  let at=start;
  while(used.has(at)){
   const next=used.get(at);
   chain.push(next);at=next;
   if(stop(next))break;
  }
  const points=chain.map(i=>cellCentre(grid,i));
  const smooth=smoothLoop(points,grid.cell,{closed:false});
  const id=`r${Math.min(chain[0],chain.at(-1)).toString(36)}-${Math.max(chain[0],chain.at(-1)).toString(36)}`;
  lines.push({id,points:smooth,class:'royal',width:Math.round(ARTERIAL_CLASS.high.width*scale),kind:'radial'});
 }
 // A river city has more than the one bridge its roads all came back over: the high
 // roads ran from the whole far bank to the bridge the growth first found, and a city of
 // 40,000 astride a river had one bridge. One more for about every 20,000 people (up to
 // six), over its main river (`crossings`, cartovox-city-water.js bridgeSites) where the
 // city stands on both banks, the crossings nearest the centre first, each at least
 // BRIDGE_SPACING_M from another bridge, with a road on from either landing to the high
 // roads on its own bank.
 if(!keep&&crossings.length){
  const network=new Set([root,...used.keys(),...used.values()]);
  // From a cell to the network over its own bank: its way back to the centre, cut where it
  // meets a high road; null where that way would cross water first.
  const toNetwork=i=>{
   const chain=[i];let at=i;
   while(!network.has(at)){
    const next=tree.pred[at];
    if(next<0||tree.bridge.get(at)?.from===next||chain.length>600)return toBank(i);
    chain.push(next);at=next;
   }
   return chain;
  };
  // Failing that (the way back crosses the river at the first bridge), the shortest way
  // over its own bank to a high road on that bank, within 1.5 km.
  const toBank=from=>{
   const {cols}=grid,start=cellCentre(grid,from),pred=new Map([[from,-1]]),queue=[from];
   for(let k=0;k<queue.length;k++){
    const i=queue[k];
    if(network.has(i)){
     const way=[i];
     while(pred.get(way.at(-1))>=0)way.push(pred.get(way.at(-1)));
     return way.reverse();
    }
    const c=i%cols;
    for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]){
     const cc=c+dx,rr=(i-c)/cols+dy;
     if(cc<0||rr<0||cc>=cols||rr>=grid.rows)continue;
     const j=rr*cols+cc;
     if(pred.has(j)||grid.water[j]||!foot.inside[j])continue;
     const q=cellCentre(grid,j);
     if(Det.hypot(q[0]-start[0],q[1]-start[1])>1500)continue;
     pred.set(j,i);queue.push(j);
    }
   }
   return null;
  };
  const far=(p,q)=>Det.hypot(p[0]-q[0],p[1]-q[1])>=BRIDGE_SPACING_M;
  let more=Math.min(6,Math.floor(population/MORE_BRIDGES_FROM));
  // Nearest the centre first, a span 20 m longer than another's (or a climb onto a
  // higher bank) counting as 80 m further out.
  const score=site=>Det.hypot((site.a[0]+site.b[0])/2-centre[0],(site.a[1]+site.b[1])/2-centre[1])+4*site.cost/BRIDGE_COST_PER_M;
  const order=crossings.map(site=>({site,d:score(site)})).sort((p,q)=>p.d-q.d).map(x=>x.site);
  for(const site of order){
   if(more<=0)break;
   const ia=cellOf(grid,site.a),ib=cellOf(grid,site.b);
   if(ia<0||ib<0||!foot.inside[ia]||!foot.inside[ib])continue;
   if(!bridges.every(b=>far(b.a,site.a)&&far(b.b,site.a)&&far(b.a,site.b)&&far(b.b,site.b)))continue;
   const ways=[toNetwork(ia),toNetwork(ib)];
   if(ways.some(way=>!way))continue;
   const a=cellCentre(grid,ia),b=cellCentre(grid,ib),pa=shore(grid,a,b),pb=shore(grid,b,a);
   const id=`b${Math.min(ia,ib).toString(36)}-${Math.max(ia,ib).toString(36)}`,width=Math.round(ARTERIAL_CLASS.high.width*scale);
   lines.push({id,points:[pa,pb],class:'royal',width,kind:'bridge',bridge:true});
   bridges.push({id:`arterials:bridge:${bridges.length}`,a:pa,b:pb,width,arterial:id});
   for(const [way,landing] of [[ways[0],pa],[ways[1],pb]]){
    if(way.length<2)continue;
    const points=smoothLoop(way.map(i=>cellCentre(grid,i)),grid.cell,{closed:false});
    points[0]=landing;
    lines.push({id:`r${Math.min(way[0],way.at(-1)).toString(36)}-${Math.max(way[0],way.at(-1)).toString(36)}`,points,class:'royal',width,kind:'radial'});
    for(const i of way)network.add(i);
   }
   more--;
  }
 }
 // A road that ends at a bridge stops on the bank, where the bridge lands.
 for(const line of lines){
  if(line.kind!=='radial')continue;
  for(const end of [0,line.points.length-1]){
   const landing=landings.get(cellOf(grid,line.points[end]));
   if(landing)line.points[end]=landing;
  }
 }
 styleRoads(lines,recipe,centrePoint,reach,points=>points.every((b,k)=>{
  if(!k)return true;
  const a=points[k-1],n=Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/grid.cell*2);
  for(let j=1;j<n;j++){
   const i=cellOf(grid,[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n]);
   if(i<0||!foot.inside[i]||grid.water[i])return false;
  }
  return true;
 }));
 // To the centimetre, as the plan stores them, so a replan that keeps them (below) lays
 // exactly the roads the first plan laid.
 for(const line of lines)line.points=line.points.map(p=>[Math.round(p[0]*100)/100,Math.round(p[1]*100)/100]);
 if(keep)keepRoads(grid,foot,keep,lines,bridges,nodes,links);

 // Walls and the ring roads on their lines.
 const walls=[],shores=(grid.bodies||[]).filter(b=>Array.isArray(b.polygon)&&b.polygon.length>=3&&b.kind!=='river'&&b.kind!=='canal').map(b=>b.polygon);
 const wallIntent=planned||intent.walls?.length?intent.walls||[]
  :eras.slice(0,-1).filter(era=>era.walled).map(era=>({id:`w-${era.id}`,era:era.id,circuit:'auto',gates:'auto'}));
 // A narrow canyon can have a ring road without ever having a wall.
 const roadsOnly=planned?(intent.eras||[]).filter(e=>!e.walled&&e.ringRoad&&
  !wallIntent.some(w=>w.era===e.id)).map(e=>({id:'w-'+e.id,era:e.id,roadOnly:true})):[];
 for(const wall of [...wallIntent,...roadsOnly]){
  // An open stroke (a Town & Terrain wall) stays a polyline. Closing it would
  // invent a second wall across the gap between its ends.
  if(wall.open&&Array.isArray(wall.circuit)&&wall.circuit.length>=2){
   const ring=wall.circuit.map(p=>[p[0],p[1]]);
   const id=String(wall.id);
   const roadId=`ring-${id}`;
   let length=0;
   for(let i=1;i<ring.length;i++)length+=Det.hypot(ring[i][0]-ring[i-1][0],ring[i][1]-ring[i-1][1]);
   lines.push({id:roadId,points:ring,class:'main',width:Math.round(RING_M*scale)+WALL_M,kind:'ring',wall:id});
   walls.push({id,era:wall.era??null,ring,gates:[],length_m:Math.round(length),demolished:!!wall.demolished,arterial:roadId,open:true,
    authoredGates:Array.isArray(wall.gates)?wall.gates:null});
   continue;
  }
  const k=eras.findIndex(era=>era.id===wall.era);
  let rings=[],thin=[],works=null,kasbahGate=null;
  if(Array.isArray(wall.circuit)&&wall.circuit.length>=3)rings=[wall.circuit.map(p=>[p[0],p[1]])];
  else if(k>=0&&recipe.settlement.wallTrace==='bastioned'){
   // A bastioned enceinte: the footprint's own circuit, its salient fronts and
   // bastions worked out by cartovox-city-bastions.js. The gates are snapped to
   // the curtains and given their ravelins after the roads are laid.
   const member=i=>foot.inside[i]===1&&foot.era[i]<=k;
   const union=cells.filter(member);
   let radius=0;
   for(const i of union){const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;radius=Math.max(radius,Det.hypot(x,y));}
   works=bastionedTrace({radius:radius+Math.max(3*grid.cell,30),
    fronts:frontsForCircuit(2*Math.PI*(radius+Math.max(3*grid.cell,30)))});
   rings=[works.trace];
  }else if(k>=0&&wall.circuit==='kasbah'){
   // A quarter at the town's north-west edge: its outer side is the town wall itself,
   // its inner side is its own wall. Take a short run of the town wall round its
   // north-west corner and close it with the inner chord; no square can overlap it.
   const main=walls.find(w=>!w.kasbah&&Array.isArray(w.ring)&&w.ring.length>=3);
   if(main){
    const ring=main.ring,n=ring.length;
    let start=0,best=Infinity;
    for(let i=0;i<n;i++){const score=ring[i][0]+ring[i][1];if(score<best){best=score;start=i;}}
    let end=start,total=0;
    for(let step=1;step<Math.min(10,n);step++){
     const next=(start+step)%n;
     total+=Det.hypot(ring[next][0]-ring[end][0],ring[next][1]-ring[end][1]);
     end=next;
     if(total>=55&&step>=2)break;
    }
    const arc=[];let i=start;
    for(let guard=0;guard<n;guard++){
     arc.push(ring[i]);
     if(i===end)break;
     i=(i+1)%n;
    }
    if(arc.length>=3){
     // The town wall is the outer side; an inner arc and two end walls close the
     // precinct round a real ward, deep enough to hold its landmark.
     const depth=48;
     const inner=arc.map(p=>{const L=Det.hypot(p[0],p[1])||1;return [p[0]*(1-depth/L),p[1]*(1-depth/L)];});
     rings=[[...arc,...inner.slice().reverse()]];
     kasbahGate=inner[Math.floor(inner.length/2)];
    }
   }
  }else if(k>=0&&wall.circuit==='rect'){
   // A planned rectangular circuit round the built grid: the era's own bounding box,
   // stood off the houses. A style asks for it; the planner's auto circuit is the
   // built outline.
   const member=i=>foot.inside[i]===1&&foot.era[i]<=k;
   const union=cells.filter(member);
   let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
   for(const i of union){const c=i%grid.cols,r=(i-c)/grid.cols,x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y);}
   const pad=Math.max(10,Math.min(16,1.5*grid.cell));
   rings=[[[x0-pad,y0-pad],[x1+pad,y0-pad],[x1+pad,y1+pad],[x0-pad,y1+pad]]];
  }else if(k>=0){
   const member=i=>foot.inside[i]===1&&foot.era[i]<=k;
   const union=cells.filter(member);
   const loops=traceLoops(grid,member,union).filter(loop=>loopArea(loop)>=40000);
   rings=loops.map(loop=>smoothLoop(loop,grid.cell));
   // A walled town is a town, not a strip: round ground whose mean width is under
   // WALL_MIN_WIDTH_M (an old town strung along a canyon's floor) the way round it is a
   // street, and no wall stands on it. A canyon town's wall ran up one side of its high
   // road and back down the other 30 m off, enclosing the road and none of the houses.
   thin=loops.map(loop=>2*loopArea(loop)/Math.max(1,lineLength([...loop,loop[0]]))<WALL_MIN_WIDTH_M);
  }
  rings.forEach((ring,n)=>{
   const id=rings.length>1?`${wall.id}-${n+1}`:String(wall.id);
   const roadId=`ring-${id}`;
   if(thin[n]||wall.roadOnly){
    // As wide as the way along the wall would have been, so the town round it is planned
    // the same.
    lines.push({id:roadId,points:[...ring,ring[0]],class:'main',width:Math.round(RING_M*scale)+WALL_M,kind:'ring'});
    return;
   }
   // Where an older wall already stands along this circuit (both follow the same cliff
   // or shore), the newer wall joins it there rather than running beside it; along a
   // sea or lake shore the water is the defence, and the quays stand there instead.
   const runs=wall.circuit==='kasbah'?null:freeRuns(ring,[...walls.map(w=>w.ring),...shores],Math.max(30,3*grid.cell));
   if(runs&&!runs.length)return;
   const paths=runs||[[...ring,ring[0]]];
   // The way along a wall is a main street's width beside it, not an avenue's.
   paths.forEach((points,k)=>lines.push({id:k?`${roadId}-${k+1}`:roadId,points,class:'main',width:Math.round(RING_M*scale)+WALL_M,kind:'ring',wall:id}));
   walls.push({id,era:wall.era,ring,...(runs?{runs}:{}),gates:[],length_m:Math.round(paths.reduce((sum,p)=>sum+lineLength(p),0)),demolished:!!wall.demolished,arterial:roadId,
    authoredGates:Array.isArray(wall.gates)?wall.gates:null,
    ...(works?{trace:'bastioned',bastions:works.bastions,curtains:works.curtains,ditch:works.ditch,glacis:works.glacis}:{}),
    ...(wall.circuit==='kasbah'?{kasbah:true,closed:true,...(kasbahGate?{kasbahGate}:{})}:{})});
  });
 }

 // The author's arterials, fixed where they were drawn.
 for(const a of intent.arterials||[]){
  if(!Array.isArray(a.points)||a.points.length<2)continue;
  lines.push(authorRoad(a,bridges));
 }
 // A district the author painted is set apart by a street along its outline.
 for(const d of intent.districts||[]){
  if(!Array.isArray(d.polygon)||d.polygon.length<3)continue;
  const ring=d.polygon.map(p=>[p[0],p[1]]);
  lines.push({id:`p-${d.id}`,points:[...ring,ring[0]],class:ARTERIAL_CLASS.lane.cls,width:ARTERIAL_CLASS.lane.width,kind:'outline',district:String(d.id)});
 }

 // Gates: where a road crosses a wall's line.
 for(const wall of walls){
  if(wall.kasbah)continue;
  for(const ring of wall.runs||[wall.open?wall.ring:[...wall.ring,wall.ring[0]]])for(const line of lines){
   if(line.kind==='ring'||line.kind==='outline')continue;
   for(let i=1;i<line.points.length;i++)for(let j=1;j<ring.length;j++){
    const hit=crossing(line.points[i-1],line.points[i],ring[j-1],ring[j]);
    if(hit&&!wall.gates.some(g=>Det.hypot(g.point[0]-hit[0],g.point[1]-hit[1])<30))wall.gates.push({point:hit,arterial:line.id});
   }
  }
 }
 // A gate the author placed (a Town & Terrain wallGates point) sits on the
 // nearest stretch of its wall, as well as any gate a road already crosses.
 for(const wall of walls){
  if(!Array.isArray(wall.authoredGates))continue;
  for(const raw of wall.authoredGates){
   if(!Array.isArray(raw)||raw.length<2||!Number.isFinite(raw[0])||!Number.isFinite(raw[1]))continue;
   const hit=wall.open?nearestOpen(wall.ring,raw):nearestOn([...wall.ring,wall.ring[0]],raw);
   const q=[Math.round(hit.q[0]*100)/100,Math.round(hit.q[1]*100)/100];
   if(wall.gates.some(g=>Det.hypot(g.point[0]-q[0],g.point[1]-q[1])<30))continue;
   wall.gates.push({point:q,arterial:null});
  }
  delete wall.authoredGates;
 }
 // A style's wall stands round the whole built town, so the high roads stop just inside
 // it and the crossing above finds no gate. Carry each high road out to the wall and put
 // its gate there; a town wall with no gate had no way in or out.
 if(recipe.cityStyle||architecture(recipe)){
  for(const wall of walls){
   if(wall.kasbah)continue;
   const ring=[...wall.ring,wall.ring[0]];
   for(const line of lines){
    if(line.kind!=='radial'||line.points.length<2)continue;
    const first=line.points[0],last=line.points.at(-1);
    const outer=Det.hypot(last[0],last[1])>=Det.hypot(first[0],first[1])?['last',last]:['first',first];
    if(wall.gates.some(g=>Det.hypot(g.point[0]-outer[1][0],g.point[1]-outer[1][1])<30))continue;
    let best=null,bestD=Infinity;
    for(let i=1;i<ring.length;i++){
     const a=ring[i-1],b=ring[i],dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy||1;
     const t=Math.max(0,Math.min(1,((outer[1][0]-a[0])*dx+(outer[1][1]-a[1])*dy)/L2));
     const q=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(q[0]-outer[1][0],q[1]-outer[1][1]);
     if(d<bestD){best=q;bestD=d;}
    }
    if(!best||bestD>400)continue;
    if(outer[0]==='last')line.points[line.points.length-1]=best;else line.points[0]=best;
    wall.gates.push({point:best,arterial:line.id});
   }
  }
 }
 // A walled kasbah is a precinct: it needs a way in even if no high road crosses it.
 for(const wall of walls){
  if(!wall.kasbah||wall.gates.length)continue;
  const ring=wall.ring, at=wall.kasbahGate||[Math.round((ring[0][0]+ring[ring.length-1][0])/2*100)/100,Math.round((ring[0][1]+ring[ring.length-1][1])/2*100)/100];
  wall.gates.push({point:[Math.round(at[0]*100)/100,Math.round(at[1]*100)/100],arterial:null});
 }
 // A bastioned wall's gates sit in its curtains, never in a bastion's face, and a
 // gate stood at a curtain's end reads as a gate in the flank: centre it between the
 // two bastions. If two gates share a curtain they take places either side of its
 // middle. The high road's end moves with its gate.
 for(const wall of walls){
  if(wall.trace!=='bastioned')continue;
  const groups=new Map();
  for(const gate of wall.gates){
   const near=nearestCurtain(wall,gate.point);
   if(!near)continue;
   const list=groups.get(near.curtain.id);
   if(list)list.push(gate);else groups.set(near.curtain.id,[gate]);
  }
  const ravelins=[];
  for(const [id,gates] of groups){
   const curtain=wall.curtains.find(row=>row.id===id);
   if(!curtain)continue;
   gates.forEach((gate,k)=>{
    const t=gates.length===1?.5:.35+.3*(k/(gates.length-1));
    const at=[curtain.a[0]+(curtain.b[0]-curtain.a[0])*t,
      curtain.a[1]+(curtain.b[1]-curtain.a[1])*t];
    const point=[Math.round(at[0]*100)/100,Math.round(at[1]*100)/100];
    const line=lines.find(row=>row.id===gate.arterial);
    if(line&&line.points.length){
     let end=-1,best=Infinity;
     for(const i of [0,line.points.length-1]){
      const d=Det.hypot(line.points[i][0]-gate.point[0],line.points[i][1]-gate.point[1]);
      if(d<best){best=d;end=i;}
     }
     if(end>=0&&best<20)line.points[end]=point;
    }
    const placed={...gate,point,curtain:curtain.id};
    const ravelin=ravelinForGate(point,curtain,{ditchM:wall.ditch?.width_m||16});
    if(gates.length>1)ravelin.id=`${ravelin.id}-${k+1}`;
    ravelins.push(ravelin);
    wall.gates[wall.gates.indexOf(gate)]=placed;
   });
  }
  wall.ravelins=ravelins;
 }
 return {lines,nodes,walls,bridges,harbour:harbour===null?null:cellCentre(grid,harbour),centreCell:root,tree};
}

/* The nearest point of a closed ring to p, and how far it is. */
function nearestOpen(points,p){
 let best={d:Infinity,q:p};
 for(let i=1;i<points.length;i++){
  const a=points[i-1],b=points[i],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
  const q=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(p[0]-q[0],p[1]-q[1]);
  if(d<best.d)best={d,q};
 }
 return best;
}
function nearestOn(ring,p){
 let best={d:Infinity,q:p};
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1))),q=[a[0]+dx*t,a[1]+dy*t];
  const d=Det.hypot(p[0]-q[0],p[1]-q[1]);
  if(d<best.d)best={d,q};
 }
 return best;
}

/**
 * The stretches of a wall circuit that no older wall (or shore) already stands on. A
 * stretch of the circuit's own points within `tol` metres of one for at least three
 * times `tol` is shared; the rest are the runs this wall builds, each carried on to meet
 * the older line at its ends. The runs keep the circuit's own points, so a wall that
 * comes to share one stretch is unchanged everywhere else. Returns null when nothing is
 * shared (the whole circuit is built), [] when all of it is.
 */
export function freeRuns(ring,older,tol){
 if(!older.length)return null;
 const n=ring.length,near=ring.map(p=>{
  let best={d:Infinity,q:p};
  for(const other of older){const hit=nearestOn(other,p);if(hit.d<best.d)best=hit;}
  return best;
 });
 const shared=near.map(h=>h.d<tol);
 const step=k=>Det.hypot(ring[(k+1)%n][0]-ring[k][0],ring[(k+1)%n][1]-ring[k][1]);
 // Runs shorter than three tolerances, shared or not, take their neighbours' side: a
 // wall does not touch another for a few metres, nor leave it for a few.
 for(const flip of [true,false]){
  const starts=[];
  for(let i=0;i<n;i++)if(shared[i]!==shared[(i-1+n)%n])starts.push(i);
  for(let r=0;r<starts.length;r++){
   const from=starts[r],len=(starts[(r+1)%starts.length]-from+n)%n||n;
   let metres=0;for(let k=0;k<len;k++)metres+=step((from+k)%n);
   if(shared[from]===flip&&metres<3*tol)for(let k=0;k<len;k++)shared[(from+k)%n]=!flip;
  }
 }
 if(!shared.some(Boolean))return null;
 if(shared.every(Boolean))return [];
 const out=[],start=shared.findIndex((v,i)=>!v&&shared[(i-1+n)%n]);
 let run=null;
 for(let k=0;k<=n;k++){
  const i=(start+k)%n;
  if(k<n&&!shared[i]){if(!run)run=[near[(i-1+n)%n].q];run.push(ring[i]);continue;}
  if(run){run.push(near[i].q);out.push(run);run=null;}
 }
 return out.filter(points=>lineLength(points)>=tol);
}

/**
 * A replan's roads (`keep`: {lines, nodes, boxes}, the high roads, bridges and stairs the
 * city was planned with, in their order): every road kept as it was, except where a high
 * road runs through one of the boxes (a changed terrain edit's). That stretch, from the
 * last point before the box to the first after it, is routed again over the new ground
 * within the box, so the road bends round a new hill and is the same road everywhere
 * else. Replaces `lines`, `bridges` and `nodes` in place.
 */
function keepRoads(grid,foot,keep,lines,bridges,nodes,links){
 const pad=grid.cell,boxes=keep.boxes.map(b=>[b[0]-pad,b[1]-pad,b[2]+pad,b[3]+pad]);
 const within=(p,b)=>p[0]>=b[0]&&p[0]<=b[2]&&p[1]>=b[1]&&p[1]<=b[3];
 const round=p=>[Math.round(p[0]*100)/100,Math.round(p[1]*100)/100];
 const width=lines.find(l=>l.kind==='radial')?.width;
 lines.length=0;bridges.length=0;
 for(const old of keep.lines){
  let points=old.points.map(p=>[p[0],p[1]]);
  if(old.kind==='radial')for(const box of boxes){
   const first=points.findIndex(p=>within(p,box)),last=points.length-1-[...points].reverse().findIndex(p=>within(p,box));
   if(first<0)continue;
   const i0=Math.max(0,first-1),i1=Math.min(points.length-1,last+1);
   const a=nearestBuildable(grid,points[i0],2),b=nearestBuildable(grid,points[i1],2);
   if(a<0||b<0||a===b)continue;
   const inside=i=>{if(foot.inside[i]!==1)return false;const c=i%grid.cols,r=(i-c)/grid.cols;return within([grid.origin[0]+(c+.5)*grid.cell,grid.origin[1]+(r+.5)*grid.cell],box)||i===a||i===b;};
   const way=travel(grid,[{cell:a}],{maxSpan:Infinity,allowed:inside,links,limit:i=>i===b});
   if(!Number.isFinite(way.cost[b]))continue;
   const route=[points[i0],...pathToRoot(way.pred,b).reverse().slice(1,-1).map(i=>cellCentre(grid,i)),points[i1]];
   points=[...points.slice(0,i0),...smoothLoop(route,grid.cell,{closed:false}).map(round),...points.slice(i1+1)];
  }
  const line={...old,points};
  if(width&&line.kind!=='stair'&&!line.id.startsWith('style-road-'))line.width=width;
  lines.push(line);
  if(line.kind==='bridge')bridges.push({id:`arterials:bridge:${bridges.length}`,a:line.points[0],b:line.points.at(-1),width:line.width,arterial:line.id});
 }
 if(Array.isArray(keep.nodes)){nodes.length=0;nodes.push(...keep.nodes);}
}

function crossing(a,b,c,d){
 const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];
 if(Math.abs(den)<1e-12)return null;
 const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
 return t>=0&&t<=1&&u>=0&&u<=1?[a[0]+r[0]*t,a[1]+r[1]*t]:null;
}

/** Ports stand where a road crosses the lines of this lattice (metres), across its run. */
export const PORT_LATTICE_M=95;

/**
 * Ports along an arterial: the places where local streets meet it, where the road
 * crosses a fixed lattice of lines in the frame (north-south lines where it runs more
 * east-west, and east-west lines where it runs more north-south), so they fall 95 to
 * 135 m apart, and at least 60 m. A port depends only on the road near it: a road that
 * bends round a new hill moves the ports on that bend and no others, and both districts
 * beside a road join it at the same points. Returns [{id, s, point, tangent}].
 */
export function portsAlong(line){
 if(line.kind==='bridge')return [];
 const pts=line.points,G=PORT_LATTICE_M,L=lineLength(pts),out=[],seen=new Map();
 let walked=0,last=-Infinity;
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i],dx=b[0]-a[0],dy=b[1]-a[1],l=Det.hypot(dx,dy);
  if(!l)continue;
  const axis=Math.abs(dx)>=Math.abs(dy)?0:1,from=a[axis],to=b[axis],step=Math.sign(to-from);
  const k0=step>0?Math.floor(from/G)+1:Math.ceil(from/G)-1;
  for(let k=k0;step>0?k*G<=to:k*G>=to;k+=step){
   const t=(k*G-from)/(to-from),s=walked+t*l;
   if(s<30||s>L-30||s-last<60)continue;
   const key=`${axis?'y':'x'}${k}`,n=seen.get(key)||0;
   seen.set(key,n+1);last=s;
   out.push({id:`${line.id}:${key}${n?'.'+n:''}`,s:Math.round(s*10)/10,point:[a[0]+dx*t,a[1]+dy*t],tangent:[dx/l,dy/l]});
  }
  walked+=l;
 }
 return out;
}

// Shared by a fresh plan and the local editor on a divided town.
export function authorRoad(a,bridges){
 const spec=ARTERIAL_CLASS[a.class]||ARTERIAL_CLASS.avenue;
 const id=String(a.id),points=a.points.map(p=>[p[0],p[1]]);
 const crossing=['bridge','causeway'].includes(a.crossing)?a.crossing:null;
 const width=Number(a.width)||(crossing==='causeway'?spec.width+4:spec.width);
 // Keep the author identity so a later replan never copies a deleted span
 // into the fixed skeleton. Each leg of a bent crossing has its own deck.
 const line={id,points,class:spec.cls,width,kind:'author',locked:a.locked!==false,...(crossing?{crossing}:{})};
 if(crossing==='bridge')for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k];
  if(a[0]!==b[0]||a[1]!==b[1])bridges.push({id:'span:'+id+':'+k,a,b,width,arterial:id});
 }
 return line;
}
