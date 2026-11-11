/* SPDX-License-Identifier: MIT. Re-routing streets after hand edits (F-4b).

   Reconnect cut-off streets adds a new lane. That is right for a house set
   down in a field, and wrong for the two cases an author meets most:

   - a building placed or dragged across a street. The street should step
     round it, not run through its walls with a lane added somewhere else;
   - a street deleted in the middle of a quarter. The pieces left hanging
     should carry on to the town's streets round the edge of the block, not
     sprout a straight lane across somebody's garden.

   This finds both, and re-routes the street itself: the blocked stretch is
   replaced by a way round the obstacle, and a broken street is extended from
   its loose end to the nearest street that reaches the town. The way round is
   a shortest path on a fine grid over the ground near the street, kept a
   carriageway's half-width clear of every building, wall and stretch of
   water, then pulled taut, so it runs close along the building fronts --
   along the block's edge -- rather than wandering. Every change is returned
   together so the editor applies it as one undo step. */
import {navigabilityReport,roadNetwork} from './cartovox-settlement-navigability.js';
import {segmentIntersect} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

/** What a street may not pass through. Fountains and wells stand in the way too. */
export const OBSTACLE_AREAS=new Set(['house','shanty','temple','hall','citadel','chapel','forge','granary','windmill','watermill','tower','gatehouse','keep','barracks','stable','kitchen','dock','water','fountain','well','cistern']);
const OBSTACLE_LINES=new Set(['wall']);
/** A way round longer than this, or than two and a half times what it replaces, is no way round. */
export const MAX_DETOUR_M=400;
export const MAX_REJOIN_M=250;
const BIN=64,round=v=>Math.round(v*1000)/1000;

const ringOf=f=>f.geometry.coordinates[0].slice(0,-1);
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
function gap(p,a,b){const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}
function closest(p,a,b){const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return [a[0]+dx*t,a[1]+dy*t];}
const length=pts=>pts.slice(1).reduce((s,q,i)=>s+Det.hypot(q[0]-pts[i][0],q[1]-pts[i][1]),0);
const boxOf=pts=>{let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;for(const [x,y] of pts){if(x<x0)x0=x;if(y<y0)y0=y;if(x>x1)x1=x;if(y>y1)y1=y;}return [x0,y0,x1,y1];};

/* Obstacles binned by bounding box. Each is {id, pts, area, box}. */
function obstaclesOf(scene){
 const list=[],bins=new Map();
 for(const f of scene.features||[]){
  const kind=f.properties?.kind;if(f.properties?.hidden)continue;
  const area=OBSTACLE_AREAS.has(kind)&&f.geometry?.type==='Polygon',line=OBSTACLE_LINES.has(kind)&&f.geometry?.type==='LineString';
  if(!area&&!line)continue;
  const pts=area?ringOf(f):f.geometry.coordinates,o={id:f.id,kind,pts,area,box:boxOf(pts)};list.push(o);
  for(let x=Math.floor(o.box[0]/BIN);x<=Math.floor(o.box[2]/BIN);x++)for(let y=Math.floor(o.box[1]/BIN);y<=Math.floor(o.box[3]/BIN);y++){const k=x+','+y;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(o);}
 }
 const near=(x0,y0,x1,y1)=>{const out=new Set();for(let x=Math.floor(x0/BIN);x<=Math.floor(x1/BIN);x++)for(let y=Math.floor(y0/BIN);y<=Math.floor(y1/BIN);y++)for(const o of bins.get(x+','+y)||[])out.add(o);return out;};
 return {list,near};
}
/* Distance from a point to an obstacle's outline, zero inside an area. */
function clearance(p,o){if(o.area&&inside(p,o.pts))return 0;let best=Infinity;const n=o.pts.length,edges=o.area?n:n-1;for(let i=0;i<edges;i++)best=Math.min(best,gap(p,o.pts[i],o.pts[(i+1)%n]));return best;}
/* Whether a straight run a-b passes through an obstacle (touching is allowed). */
function crosses(a,b,o){
 if(o.area&&(inside([(a[0]+b[0])/2,(a[1]+b[1])/2],o.pts)))return true;
 const n=o.pts.length,edges=o.area?n:n-1;
 for(let i=0;i<edges;i++){const s=segmentIntersect(a,b,o.pts[i],o.pts[(i+1)%n]);if(s.kind==='point'&&s.t>1e-6&&s.t<1-1e-6&&s.u>1e-6&&s.u<1-1e-6)return true;}
 return false;
}
/* Water carries a street on a bridge; only land obstacles and walls block the
   street's own course when finding what is in its way. */
const blocks=o=>o.kind!=='water';

/* What a route's centreline passes through, as obstacle ids. */
function crossings(c,obstacles){
 const hit=new Set();
 for(let i=1;i<c.length;i++){const [x0,y0,x1,y1]=boxOf([c[i-1],c[i]]);for(const o of obstacles.near(x0,y0,x1,y1))if(o.area&&blocks(o)&&crosses(c[i-1],c[i],o))hit.add(o.id);}
 return [...hit];
}
/** The pairs a scene starts with, so an editor offers to re-route only what an edit did. */
export const blockedPairs=scene=>new Set(blockedStreets(scene).flatMap(row=>row.obstacles.map(o=>row.id+'|'+o)));

/**
 * Streets whose centreline runs through a building (or a fountain, well or
 * cistern): `{id, obstacles}` for each, in scene order. `except` holds
 * `road|obstacle` pairs to overlook: those a plan was loaded with (an older plan,
 * or an imported one) are not the author's doing.
 */
export function blockedStreets(scene,{except=null}={}){
 const obstacles=obstaclesOf(scene),out=[];
 for(const f of scene?.features||[]){
  if(f.properties?.kind!=='road'||f.properties.hidden||f.geometry?.type!=='LineString')continue;
  const hit=crossings(f.geometry.coordinates,obstacles).filter(o=>!except?.has(f.id+'|'+o));
  if(hit.length)out.push({id:f.id,obstacles:hit});
 }
 return out;
}
/**
 * Streets an edit deleted where something now stands on the line they ran:
 * `deleted` is the list of road features the scene started with and no longer has.
 */
export function builtOverStreets(scene,deleted=[]){
 const obstacles=obstaclesOf(scene),present=new Set((scene?.features||[]).map(f=>f.id));
 return deleted.filter(f=>f?.properties?.kind==='road'&&f.geometry?.type==='LineString'&&!present.has(f.id)&&crossings(f.geometry.coordinates,obstacles).length);
}

/* The course of a street with its blocked stretch replaced by a way round
   what stands on it: {points}, or {pieces} -- the street on either side of
   the building, each still joined to the town at its far end -- when there is
   no short way round, or null when nothing of it is left. */
function detour(pts,width,hitIds,obstacles,maxDetour){
 const pad=(Number(width)||4)/2+.75,total=length(pts);
 const hit=hitIds.map(h=>obstacles.list.find(o=>o.id===h));
 // The blocked stretch, in arc length, sampled every half metre.
 let s0=Infinity,s1=-Infinity;
 for(let s=0;s<=total;s+=.5){const p=cut(pts,s).at;if(hit.some(o=>clearance(p,o)<pad)){s0=Math.min(s0,s);s1=Math.max(s1,s);}}
 if(!(s1>=s0))return null;
 const clear=p=>![...obstacles.near(p[0]-pad,p[1]-pad,p[0]+pad,p[1]+pad)].some(o=>blocks(o)&&clearance(p,o)<pad);
 let a=Math.max(0,s0-1),z=Math.min(total,s1+1);
 while(a>0&&!clear(cut(pts,a).at))a=Math.max(0,a-1);
 while(z<total&&!clear(cut(pts,z).at))z=Math.min(total,z+1);
 const from=cut(pts,a),to=cut(pts,z),way=findWay(from.at,to.at,obstacles,{pad});
 const tidy=list=>list.map(p=>p.map(round)).filter((p,i,all)=>!i||Det.hypot(p[0]-all[i-1][0],p[1]-all[i-1][1])>.01);
 // A way round that loops behind the next house as well is no longer the same street.
 if(way&&length(way)<=Math.min(maxDetour,Math.max(40,(z-a)*2.5)))return {points:tidy([...from.before,...way,...to.after])};
 // No short way round: in a close-built quarter the way round is the next street
 // along the block's edge, which is already there. The street stops at the
 // building on either side, as a street closed by a building does.
 const pieces=[tidy([...from.before,from.at]),tidy([to.at,...to.after])].filter(piece=>piece.length>=2&&length(piece)>=2);
 return pieces.length?{pieces}:null;
}

/**
 * A way from `from` to the nearest goal, on a grid over the ground between
 * them, clear by `pad` metres of every obstacle. `goal` is a point, or a list
 * of segments [[a, b], ...] any point within `pad` of which will do. Returns
 * the taut path as points, or null.
 */
function findWay(from,goal,obstacles,{pad,reach}){
 const segs=Array.isArray(goal[0])?goal:null,to=segs?null:goal;
 const pts=segs?[from,...segs.flat()]:[from,to];
 let [x0,y0,x1,y1]=boxOf(pts);
 const margin=segs?0:Math.max(30,Det.hypot(to[0]-from[0],to[1]-from[1])*.75);
 if(segs){x0=from[0]-reach;y0=from[1]-reach;x1=from[0]+reach;y1=from[1]+reach;}
 else{x0-=margin;y0-=margin;x1+=margin;y1+=margin;}
 const span=Math.max(x1-x0,y1-y0),cell=Math.max(.75,Math.min(3,span/320));
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,N=W*H;
 const at=(i,j)=>[x0+i*cell,y0+j*cell];
 const blocked=new Uint8Array(N),goalCell=new Uint8Array(N);
 const local=[...obstacles.near(x0-pad,y0-pad,x1+pad,y1+pad)];
 for(const o of local){
  const [bx0,by0,bx1,by1]=o.box;
  for(let i=Math.max(0,Math.floor((bx0-pad-x0)/cell));i<=Math.min(W-1,Math.ceil((bx1+pad-x0)/cell));i++)
   for(let j=Math.max(0,Math.floor((by0-pad-y0)/cell));j<=Math.min(H-1,Math.ceil((by1+pad-y0)/cell));j++){const k=j*W+i;if(!blocked[k]&&clearance(at(i,j),o)<pad)blocked[k]=1;}
 }
 const cellOf=p=>[Math.max(0,Math.min(W-1,Math.round((p[0]-x0)/cell))),Math.max(0,Math.min(H-1,Math.round((p[1]-y0)/cell)))];
 // The street's own end is where it is; the cells right round it are always open.
 const [si,sj]=cellOf(from);
 for(let i=si-1;i<=si+1;i++)for(let j=sj-1;j<=sj+1;j++)if(i>=0&&j>=0&&i<W&&j<H)blocked[j*W+i]=0;
 if(segs){for(let i=0;i<W;i++)for(let j=0;j<H;j++){const k=j*W+i;if(blocked[k])continue;const p=at(i,j);if(segs.some(([a,b])=>gap(p,a,b)<=Math.max(cell,1.5)))goalCell[k]=1;}}
 else{const [gi,gj]=cellOf(to);for(let i=gi-1;i<=gi+1;i++)for(let j=gj-1;j<=gj+1;j++)if(i>=0&&j>=0&&i<W&&j<H){blocked[j*W+i]=0;}goalCell[gj*W+gi]=1;}
 // A* (Dijkstra towards a set of goals): eight neighbours.
 const dist=new Float64Array(N).fill(Infinity),prev=new Int32Array(N).fill(-1),heap=[];
 const hEst=k=>to?Det.hypot((k%W)*cell+x0-to[0],Math.floor(k/W)*cell+y0-to[1]):0;
 const push=(f,k)=>{heap.push([f,k]);let i=heap.length-1;while(i){const u=(i-1)>>1;if(heap[u][0]<=heap[i][0])break;[heap[u],heap[i]]=[heap[i],heap[u]];i=u;}};
 const pop=()=>{const top=heap[0],last=heap.pop();if(heap.length){heap[0]=last;let i=0;for(;;){const l=2*i+1,r=l+1;let m=i;if(l<heap.length&&heap[l][0]<heap[m][0])m=l;if(r<heap.length&&heap[r][0]<heap[m][0])m=r;if(m===i)break;[heap[m],heap[i]]=[heap[i],heap[m]];i=m;}}return top;};
 const start=sj*W+si;dist[start]=0;push(hEst(start),start);let found=-1;
 const steps=[[1,0,1],[-1,0,1],[0,1,1],[0,-1,1],[1,1,Math.SQRT2],[1,-1,Math.SQRT2],[-1,1,Math.SQRT2],[-1,-1,Math.SQRT2]];
 while(heap.length){
  const [f,k]=pop();if(f-hEst(k)>dist[k]+1e-9)continue;
  if(goalCell[k]){found=k;break;}
  const i=k%W,j=(k-i)/W;
  for(const [di,dj,w] of steps){const a=i+di,b=j+dj;if(a<0||b<0||a>=W||b>=H)continue;const n=b*W+a;if(blocked[n])continue;
   if(di&&dj&&(blocked[j*W+a]||blocked[b*W+i]))continue;
   const nd=dist[k]+w*cell;if(nd<dist[n]-1e-9){dist[n]=nd;prev[n]=k;push(nd+hEst(n),n);}}
 }
 if(found<0)return null;
 const cells=[];for(let k=found;k>=0;k=prev[k])cells.push(k);cells.reverse();
 const path=cells.map(k=>at(k%W,Math.floor(k/W)));
 path[0]=from;
 if(to)path[path.length-1]=to;
 else{const end=path.at(-1);let best=null;for(const [a,b] of segs){const q=closest(end,a,b),d=Det.hypot(q[0]-end[0],q[1]-end[1]);if(!best||d<best.d)best={q,d};}path.push(best.q);}
 // Pulled taut: from each point, the farthest later point in plain sight.
 const sight=(a,b)=>{const [ax0,ay0,ax1,ay1]=boxOf([a,b]);for(const o of obstacles.near(ax0-pad,ay0-pad,ax1+pad,ay1+pad)){if(crosses(a,b,o))return false;const d=Det.hypot(b[0]-a[0],b[1]-a[1]),n=Math.max(1,Math.ceil(d/(cell*.5)));for(let s=1;s<n;s++){if(clearance([a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n],o)<pad*.8)return false;}}return true;};
 const taut=[path[0]];let i=0;
 while(i<path.length-1){let j=path.length-1;while(j>i+1&&!sight(path[i],path[j]))j--;taut.push(path[j]);i=j;}
 return taut.map(p=>p.map(round));
}

/* The point at arc length s along a polyline, and the vertices before it. */
function cut(points,s){
 let run=0;
 for(let i=1;i<points.length;i++){const a=points[i-1],b=points[i],d=Det.hypot(b[0]-a[0],b[1]-a[1]);if(run+d>=s){const t=d?(s-run)/d:0;return {at:[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t],before:points.slice(0,i),after:points.slice(i)};}run+=d;}
 return {at:points.at(-1),before:points.slice(0,-1),after:[points.at(-1)]};
}

/**
 * The changes that take blocked streets round what blocks them, give a street
 * an edit deleted and then built over a new course round it, and carry broken
 * streets on to the town: `{changes: [{id, points, reason}], adds: [feature],
 * unresolved: [{id, reason}]}`, reason 'blocked' (taken round), 'stopped'
 * (cut back to the building on either side; the far piece is among `adds`) or
 * 'rejoined'. `except` is
 * from `blockedPairs` on the scene as it was loaded; `deleted` the streets it
 * had that are gone. Nothing in `scene` changes; locked streets are listed.
 */
export function rerouteStreets(scene,{except=null,deleted=[],maxDetour=MAX_DETOUR_M,maxRejoin=MAX_REJOIN_M,eps=1.5}={}){
 const obstacles=obstaclesOf(scene),changes=[],adds=[],unresolved=[];
 const byId=new Map((scene?.features||[]).map(f=>[f.id,f]));
 const edited=new Map();
 const pointsOf=f=>edited.get(f.id)||f.geometry.coordinates;
 // 1. Streets through a building: replace the blocked stretch with a way round.
 for(const {id,obstacles:hits} of blockedStreets(scene,{except})){
  const road=byId.get(id);if(road.properties.locked){unresolved.push({id,reason:'locked'});continue;}
  const next=detour(road.geometry.coordinates,road.properties.width,hits,obstacles,maxDetour);
  if(!next){unresolved.push({id,reason:'no-way-round'});continue;}
  if(next.points){edited.set(id,next.points);changes.push({id,points:next.points,reason:'blocked'});continue;}
  // Stopped short: the first piece keeps the street's identity, the far piece is a new street.
  const [first,second]=next.pieces;edited.set(id,first);changes.push({id,points:first,reason:'stopped'});
  if(second){let n=2;while(byId.has(`${id}~${n}`)||adds.some(f=>f.id===`${id}~${n}`))n++;
   const beyond=structuredClone(road);beyond.id=`${id}~${n}`;beyond.geometry.coordinates=second;beyond.properties.freeform=true;adds.push(beyond);}
 }
 // 1b. A street deleted and built over comes back on a course round the building.
 for(const road of builtOverStreets(scene,deleted)){
  const next=detour(road.geometry.coordinates,road.properties.width,crossings(road.geometry.coordinates,obstacles),obstacles,maxDetour);
  // A deleted street with no way round stays deleted: the block's edge carries its traffic.
  if(!next?.points){unresolved.push({id:road.id,reason:'no-way-round'});continue;}
  const back=structuredClone(road);back.geometry.coordinates=next.points;back.properties.freeform=true;delete back.properties.locked;adds.push(back);
 }
 const withAdds=adds.length?{...scene,features:[...scene.features,...adds]}:scene;
 // 2. Broken streets: from the loose end of each cut-off stretch, on to the
 //    nearest street that reaches the town. The report is taken with the
 //    detours above already in place.
 const current={...withAdds,features:(withAdds?.features||[]).map(f=>edited.has(f.id)?{...f,geometry:{...f.geometry,coordinates:edited.get(f.id)}}:f)};
 const report=navigabilityReport(current,{eps});
 const net=roadNetwork(current,{eps}),{roads,segments,find,anchored}=net;
 const joined=new Set(),at=new Map(roads.map((r,i)=>[r.id,i]));
 const withHouses=new Set(report.unreachable.filter(u=>u.reason==='cut-off'&&at.has(u.group)).map(u=>find(at.get(u.group))));
 // A loose end: a street end that no other street touches.
 const loose=index=>{const c=roads[index].geometry.coordinates;return [0,c.length-1].filter(i=>!segments.some(t=>t.road!==index&&gap(c[i],t.a,t.b)<=eps));};
 const cutRoots=[...new Set(roads.map((_,i)=>find(i)).filter(root=>!anchored.has(root)))].filter(root=>withHouses.has(root));
 // Nearest to the town's streets first, so a stretch joined early carries the next.
 const byDistance=cutRoots.map(root=>{const ends=roads.flatMap((r,i)=>find(i)===root&&!r.properties.locked?loose(i).map(k=>({road:r,index:k,at:r.geometry.coordinates[k]})):[]);
  let d=Infinity;for(const e of ends)for(const t of segments)if(anchored.has(find(t.road)))d=Math.min(d,gap(e.at,t.a,t.b));return {root,ends,d};}).sort((u,v)=>u.d-v.d);
 for(const {root,ends} of byDistance){
  // Only stretches that houses stand beside are worth carrying on.
  if(!withHouses.has(root))continue;
  const targets=segments.filter(t=>anchored.has(find(t.road))||joined.has(find(t.road))).map(t=>[t.a,t.b]);
  let best=null;
  for(const end of ends){
   const pad=(Number(end.road.properties.width)||4)/2+.75;
   const nearTargets=targets.filter(([a,b])=>gap(end.at,a,b)<=maxRejoin);if(!nearTargets.length)continue;
   const way=findWay(end.at,nearTargets,obstacles,{pad,reach:maxRejoin});
   if(way&&length(way)<=maxRejoin&&(!best||length(way)<length(best.way)))best={...end,way};
  }
  if(!best){unresolved.push({id:roads.find((_,i)=>find(i)===root).id,reason:'no-way-round'});continue;}
  const c=pointsOf(best.road);
  const next=(best.index===0?[...best.way.slice().reverse(),...c.slice(1)]:[...c.slice(0,-1),...best.way]).map(p=>p.map(round)).filter((p,i,list)=>!i||Det.hypot(p[0]-list[i-1][0],p[1]-list[i-1][1])>.01);
  edited.set(best.road.id,next);
  const restored=adds.find(f=>f.id===best.road.id),prior=changes.find(x=>x.id===best.road.id);
  if(restored)restored.geometry.coordinates=next;
  else if(prior){prior.points=next;prior.reason='rejoined';}else changes.push({id:best.road.id,points:next,reason:'rejoined'});
  joined.add(root);
 }
 return {changes,adds,unresolved};
}
