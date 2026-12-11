/* SPDX-License-Identifier: MIT
 * CartoVox city vegetation and fields (Delta V15): trees in clumps with their shadows,
 * parks with paths, orchard rows and cemeteries inside the town's green blocks, and the
 * countryside round it as strip fields, enclosures, allotments, pasture, orchards and
 * woods with hedgerows and furrows.
 *
 * All of it is laid out from hashes of fixed lattice positions and feature serials, so
 * a tile draws the same trees and the same furrows as its neighbour and as an export.
 * Nothing here is saved in the city document: the Dress stage may later lay real fields
 * and trees as props, and props win (a chunk's `props` of kind 'tree' draw as trees).
 */
import {hash32,seeded} from './cartovox-city-art-styles.js';
import {uplandPlace} from './cartovox-settlement-terrain.js';

export function pointInRing(x,y,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
export function distanceToRing(x,y,ring){
 let best=Infinity;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[j],b=ring[i],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
  best=Math.min(best,Math.hypot(x-a[0]-t*dx,y-a[1]-t*dy));
 }
 return best;
}
export function ringBox(ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0,y0,x1,y1];
}
export function ringArea(ring){
 let a=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)a+=(ring[j][0]-ring[i][0])*(ring[j][1]+ring[i][1]);
 return Math.abs(a)/2;
}

/* ---- trees in the yards ----------------------------------------------------------- */

/* The share of a ward's house plots with a tree in the yard behind the house: most of a
   manor's or a gentleman's garden, a few of the town's crowded rows, almost none of a
   rookery's courts. Wards not listed (the market, the docks, the trades) have none. */
const YARD_TREES={manor:.9,gentry:.8,suburb:.6,toft:.55,farm:.5,university:.45,temple:.35,residential:.35,civic:.25,craft:.2,townhouse:.12,slum:.04};

function ringOfClass(chunk,cls,i){
 const t=chunk[cls],ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v],t.coords[2*v+1]]);
 return ring;
}
const centroid=ring=>{let x=0,y=0;for(const p of ring){x+=p[0];y+=p[1];}return [x/ring.length,y/ring.length];};

/**
 * A tree in the yard of some of a chunk's house plots, behind the house: on the far side
 * of the plot from its building, clear of every building on it and of the plot's edge.
 * Which plots have one, and how big it is, is a hash of the plot's serial, so the same
 * trees stand on every tile and in every export. Chunk-relative [x, y, r, ...].
 */
export function yardTrees(chunk){
 const lots=chunk.lots,b=chunk.buildings,wards=chunk.enums['blocks.ward'],NONE=0xffffffff,out=[];
 if(!lots.count)return new Float32Array(0);
 const houses=new Map();
 for(let i=0;i<b.count;i++){const lot=b.lot[i];if(lot!==NONE)(houses.get(lot)||houses.set(lot,[]).get(lot)).push(ringOfClass(chunk,'buildings',i));}
 for(let l=0;l<lots.count;l++){
  const block=lots.block[l];
  if(block===NONE)continue;
  const share=YARD_TREES[wards[chunk.blocks.ward[block]]];
  const h=hash32(lots.serial[l],0x7a2d);
  if(!share||(h&0xffff)/65536>=share)continue;
  const ring=ringOfClass(chunk,'lots',l);
  if(ring.length<3||ringArea(ring)<45)continue;
  const own=houses.get(l)||[],c=centroid(ring);
  // The yard's far corner from the house: of the plot's corners and the middles of its
  // sides, each drawn a third of the way in, the one standing furthest from any building.
  let best=null;
  ring.forEach((p,k)=>{
   const q=ring[(k+1)%ring.length];
   for(const s of [p,[(p[0]+q[0])/2,(p[1]+q[1])/2]]){
    const x=s[0]+(c[0]-s[0])*.35,y=s[1]+(c[1]-s[1])*.35;
    if(!pointInRing(x,y,ring)||own.some(house=>pointInRing(x,y,house)))continue;
    const clear=own.length?Math.min(...own.map(house=>distanceToRing(x,y,house))):Infinity;
    if(!best||clear>best.clear)best={x,y,clear,edge:distanceToRing(x,y,ring)};
   }
  });
  if(!best)continue;
  // A crown overhangs the yard's fence a little, never the house; a small tree where it is tight.
  const r=Math.min(1.6+((h>>>16)&255)/255*1.8,best.clear*.95,best.edge*1.8);
  if(r>=1.1)out.push(best.x,best.y,r);
 }
 return Float32Array.from(out);
}

/* ---- trees along the avenues ---------------------------------------------------- */

/* How far apart an avenue's trees stand, and how far in from each end they start. */
const AVENUE_STEP_M=12,AVENUE_END_M=16;

/**
 * Trees in rows down both sides of a city's avenues (header.plan.arterials): its planned
 * avenues, the ring roads laid where a wall was taken down, and the high roads where they
 * run out beyond the standing walls into the newer town, as boulevards were planted. In
 * frame metres, [x, y, r, ...]: a row a step apart along each kerb, none where another
 * road crosses or joins, on a bridge or over water, one in about eight missing.
 * `field` (optional) is the ground, to keep them off the water.
 */
export function avenueTrees(header,field=null){
 const plan=header?.plan||{},edges=(plan.arterials?.edges||[]).filter(e=>Array.isArray(e.points)&&e.points.length>=2);
 const walls=plan.walls||[],standing=walls.filter(w=>!w.demolished&&Array.isArray(w.ring)&&w.ring.length>=3).map(w=>w.ring);
 const downed=new Set(walls.filter(w=>w.demolished).map(w=>w.arterial));
 // The old town, walled or not, keeps its narrow high streets bare.
 const old=(plan.districts||[]).filter(d=>['old-town','market'].includes(d.type)&&Array.isArray(d.boundary)&&d.boundary.length>=3).map(d=>d.boundary);
 const inside=p=>standing.some(ring=>pointInRing(p[0],p[1],ring))||old.some(ring=>pointInRing(p[0],p[1],ring));
 const planted=e=>e.kind==='avenue'||(e.kind==='ring'&&downed.has(e.id))||(e.kind==='radial'&&e.width>=9);
 // The other roads, bucketed by 40 m, to keep the rows off their junctions.
 const CELL=40,buckets=new Map(),key=(i,j)=>`${i},${j}`;
 edges.forEach((e,n)=>{
  for(let k=1;k<e.points.length;k++){
   const a=e.points[k-1],b=e.points[k];
   for(let i=Math.floor(Math.min(a[0],b[0])/CELL)-1;i<=Math.floor(Math.max(a[0],b[0])/CELL)+1;i++)
    for(let j=Math.floor(Math.min(a[1],b[1])/CELL)-1;j<=Math.floor(Math.max(a[1],b[1])/CELL)+1;j++)
     (buckets.get(key(i,j))||buckets.set(key(i,j),[]).get(key(i,j))).push([n,a,b]);
  }
 });
 const crossed=(p,own)=>(buckets.get(key(Math.floor(p[0]/CELL),Math.floor(p[1]/CELL)))||[]).some(([n,a,b])=>
  n!==own&&distanceToRing(p[0],p[1],[a,b])<(edges[n].width||6)/2+3);
 const out=[];
 edges.forEach((e,n)=>{
  if(!planted(e))return;
  const set=Math.max(2.5,(e.width||12)/2-1.3),r=Math.min(2.6,set*.55);
  let run=0,next=AVENUE_END_M;
  const total=e.points.reduce((s,p,k)=>k?s+Math.hypot(p[0]-e.points[k-1][0],p[1]-e.points[k-1][1]):0,0);
  for(let k=1;k<e.points.length;k++){
   const a=e.points[k-1],b=e.points[k],L=Math.hypot(b[0]-a[0],b[1]-a[1]);
   if(!L)continue;
   const u=[(b[0]-a[0])/L,(b[1]-a[1])/L],side=[-u[1],u[0]];
   for(;next<=run+L&&next<=total-AVENUE_END_M;next+=AVENUE_STEP_M){
    const t=next-run,p=[a[0]+u[0]*t,a[1]+u[1]*t];
    // A high road is planted only where it has left the old walls behind.
    if(e.kind==='radial'&&inside(p))continue;
    for(const s of [1,-1]){
     const q=[p[0]+side[0]*set*s,p[1]+side[1]*set*s];
     if(hash32(Math.round(q[0]*4),Math.round(q[1]*4),0xa7e)%8===0)continue;
     if(crossed(q,n)||field?.isWet?.(q)||field?.isSalt?.(q))continue;
     out.push(q[0],q[1],r);
    }
   }
   run+=L;
  }
 });
 return Float32Array.from(out);
}

/* ---- trees in the town's green blocks --------------------------------------- */

const GREEN=new Set(['green','park','garden','cemetery']);

function blockRing(chunk,i){
 const t=chunk.blocks,ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v],t.coords[2*v+1]]);
 return ring;
}

/**
 * Trees, park paths and headstones for every green block of a chunk, in chunk-relative
 * metres: {offsets (per block, into trees), trees: Float32Array [x, y, r, ...],
 * paths: Map(block → [[a, b]]), stones: Map(block → Float32Array)}.
 */
export function blockGreenery(chunk){
 const t=chunk.blocks,n=t.count,wards=chunk.enums['blocks.ward'];
 const offsets=new Uint32Array(n+1),trees=[],paths=new Map(),stones=new Map();
 // A pond or a spring on a green (a chunk's props) keeps its trees back from its edge.
 const kinds=chunk.props?.count?chunk.enums['props.kind']:[],pk=kinds.indexOf('pond'),sk=kinds.indexOf('spring'),ponds=[];
 if(pk>=0||sk>=0)for(let i=0;i<chunk.props.count;i++)if(chunk.props.kind[i]===pk||chunk.props.kind[i]===sk)ponds.push([chunk.props.coords[2*i],chunk.props.coords[2*i+1],chunk.props.size[i]/2]);
 const wet=(x,y,r)=>ponds.some(([px,py,pr])=>Math.hypot(x-px,y-py)<pr+r+1.5);
 for(let i=0;i<n;i++){
  offsets[i]=trees.length/3;
  const ward=wards[t.ward[i]];
  if(!GREEN.has(ward))continue;
  const ring=blockRing(chunk,i),[x0,y0,x1,y1]=ringBox(ring),area=ringArea(ring);
  const rnd=seeded(hash32(t.serial[i],0x7ee5));
  // The longest edge sets the block's grain.
  let best=0,grain=0;
  for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length],l=Math.hypot(b[0]-a[0],b[1]-a[1]);if(l>best){best=l;grain=Math.atan2(b[1]-a[1],b[0]-a[0]);}}
  const inside=(x,y,margin)=>pointInRing(x,y,ring)&&distanceToRing(x,y,ring)>margin;
  if(ward==='garden'){
   // Orchard rows along the block's grain.
   const c=Math.cos(grain),s=Math.sin(grain),cx=(x0+x1)/2,cy=(y0+y1)/2,R=Math.hypot(x1-x0,y1-y0)/2;
   for(let a=-R;a<=R;a+=6)for(let b=-R;b<=R;b+=6){
    const x=cx+a*c-b*s,y=cy+a*s+b*c;
    if(inside(x,y,2.5))trees.push(x,y,1.7+rnd()*.5);
   }
   continue;
  }
  let lanes=[];
  if(ward==='green'){
   // A village green is open grass grazed and played on: a few old trees round its
   // edge, none across the middle, and no park's paths (a green with groves and two
   // crossing walks read as a town park).
   for(let y=y0+5;y<y1;y+=12)for(let x=x0+5;x<x1;x+=12){
    const px=x+(rnd()-.5)*8,py=y+(rnd()-.5)*8,r=3.4+rnd()*2.4;
    if(rnd()<.45&&inside(px,py,r*.7)&&distanceToRing(px,py,ring)<r+6&&!wet(px,py,r))trees.push(px,py,r);
   }
   continue;
  }
  if(ward==='park'&&area>2500&&ring.length>=4){
   // Two paths crossing the park, edge to edge through its middle.
   const mid=k=>{const a=ring[k%ring.length],b=ring[(k+1)%ring.length];return [(a[0]+b[0])/2,(a[1]+b[1])/2];};
   const half=Math.floor(ring.length/2);
   lanes=[[mid(0),mid(half)],[mid(Math.floor(half/2)),mid(half+Math.floor(half/2))]];
   paths.set(i,lanes);
  }
  const nearLane=(x,y)=>lanes.some(([a,b])=>{
   const dx=b[0]-a[0],dy=b[1]-a[1],u=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
   return Math.hypot(x-a[0]-u*dx,y-a[1]-u*dy)<5;
  });
  if(ward==='cemetery'){
   const list=[];
   for(let y=y0+3;y<y1;y+=3.2)for(let x=x0+2;x<x1;x+=2.2)if(inside(x,y,2)&&rnd()<.8)list.push(x,y,.45);
   stones.set(i,Float32Array.from(list));
  }
  // Trees in clumps: a jittered lattice thinned by a slow noise, so groves and glades.
  const step=ward==='cemetery'?14:9;
  for(let y=y0+step/2;y<y1;y+=step)for(let x=x0+step/2;x<x1;x+=step){
   const px=x+(rnd()-.5)*step*.8,py=y+(rnd()-.5)*step*.8,r=2.6+rnd()*2.2;
   const clump=Math.sin(px*.021+t.serial[i])*Math.cos(py*.017)+rnd()*.6;
   if(clump<.05)continue;
   if(inside(px,py,r*.6)&&!nearLane(px,py)&&!wet(px,py,r))trees.push(px,py,r);
  }
 }
 offsets[n]=trees.length/3;
 return {offsets,trees:Float32Array.from(trees),paths,stones};
}

/* ---- the countryside ---------------------------------------------------------- */

/* Smooth value noise from about -1 to 1 at lattice coordinates (u, v), the same anywhere
   it is asked for: smoothstep between hashed lattice values. */
function smoothNoise(salt,u,v){
 const i=Math.floor(u),j=Math.floor(v),a=u-i,b=v-j,su=a*a*(3-2*a),sv=b*b*(3-2*b);
 const at=(p,q)=>(hash32(salt,p,q)&0xffff)/32768-1;
 const top=at(i,j)+(at(i+1,j)-at(i,j))*su,bottom=at(i,j+1)+(at(i+1,j+1)-at(i,j+1))*su;
 return top+(bottom-top)*sv;
}

/* A parcel's side round a city; a village's are smaller, in step with its own size. */
const CELL_MAX=220,CELL_MIN=120;
/** The most parcels a sheet with no town on it yet (a sketch drawn before the first plan)
    is farmed in: its farmland runs to the sheet's edges, so past this its parcels grow
    with the sheet instead of growing in number. */
export const OPEN_SHEET_PARCELS=1500;
/** A field this far into its fade (0 to 1) has no hedge, wood or furrows of its own. */
export const FADED=.4;
/* How far out into the farmland (countryside()'s t, its fade rising from 0 at 0.5 to 1 at
   1) the hedges stop, and the fields have all but taken the country's colour. */
const HEDGED_T=.5+.5*FADED,TINTED_T=.85;

/** How far a field of this fade has taken the country's colour, in eighths: easing out
    and gone by three quarters of the way, so a tile has a few dozen fills, not one a field. */
export function fadeEase(fade){
 const f=Math.min(1,Math.max(0,fade)/.75);
 return Math.round(f*f*(3-2*f)*8)/8;
}
/* The fade whose ease is s (0 to 1), by halving: the ease is a smooth step, rising. */
function fadeFor(s){
 let lo=0,hi=1;
 for(let k=0;k<50;k++){const m=(lo+hi)/2;if(m*m*(3-2*m)<s)lo=m;else hi=m;}
 return .75*(lo+hi)/2;
}
/* The farmland's fraying edge in bands of one eighth of the country's colour each:
   countryside()'s t where each band ends (the last at the farmland's edge, t 1), and the
   fade each band is drawn at. */
const FRAY_BANDS=Array.from({length:9},(_,k)=>({
 end:k<8?.5+.5*fadeFor((k+.5)/8):1,fade:fadeFor(k/8),
}));

/* The part of a convex polygon whose values (one a corner, linear along its sides) lie in
   [lo, hi): clipped at each level where a side crosses it. */
function clipBand(points,values,lo,hi){
 let ring=points.map((p,i)=>[p[0],p[1],values[i]]);
 for(const [level,keep] of [[lo,v=>v>=lo],[hi,v=>v<hi]]){
  if(!Number.isFinite(level))continue;
  const out=[];
  for(let i=0;i<ring.length;i++){
   const a=ring[i],b=ring[(i+1)%ring.length],inA=keep(a[2]),inB=keep(b[2]);
   if(inA)out.push(a);
   if(inA!==inB){
    const s=(level-a[2])/(b[2]-a[2]);
    out.push([a[0]+(b[0]-a[0])*s,a[1]+(b[1]-a[1])*s,level]);
   }
  }
  ring=out;
  if(ring.length<3)return null;
 }
 return ring.map(p=>[p[0],p[1]]);
}

/* The side of the cells a fraying parcel is read in: about the smallest piece the
   farmland's edge split parcels down to before. */
const FRAY_CELL=30;

/* A parcel at the farmland's fraying edge, cut into the bands of FRAY_BANDS along the
   lines where its reach (`ts`: its four corners', then its centre's; `reachOf(point)`
   anywhere else) crosses each band's end, so the fields fade out along the farmland's
   own wandering edge rather than in a staircase of small squares. The parcel is read in
   cells about FRAY_CELL across, and each cell's band pieces lie between the lines where
   the reach crosses their two ends, so no two pieces share ground; a cell whose corners
   cross one of those levels more than once round it (a saddle, where the lines would
   cross) is cut as four triangles about its centre instead, in each of which the reach
   runs flat. A run of cells along a row wholly in one band is one piece. [{ring, fade}] */
function frayPieces(c,ts,reachOf){
 const bandOf=t=>FRAY_BANDS.findIndex(b=>t<b.end);
 const bands=ts.map(bandOf);
 if(bands.every(b=>b===bands[0])){
  return bands[0]<0?[]:[{ring:c,fade:FRAY_BANDS[bands[0]].fade}];
 }
 const pieces=[];
 const cut=(points,values)=>FRAY_BANDS.forEach((band,k)=>{
  const ring=clipBand(points,values,k?FRAY_BANDS[k-1].end:-Infinity,band.end);
  if(ring&&ringArea(ring)>.5)pieces.push({ring,fade:band.fade});
 });
 const side=Math.max(...c.map((p,i)=>Math.hypot(c[(i+1)%4][0]-p[0],c[(i+1)%4][1]-p[1])));
 const n=Math.max(1,Math.min(8,Math.ceil(side/FRAY_CELL)));
 const lerp=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 const at=(a,b)=>lerp(lerp(c[0],c[1],a/n),lerp(c[3],c[2],a/n),b/n);
 // The reach at every cell corner, the parcel's own corners as they were read.
 const v=[];
 for(let b=0;b<=n;b++)for(let a=0;a<=n;a++){
  const corner=a%n===0&&b%n===0?(a?b?2:1:b?3:0):-1;
  v.push(corner>=0?ts[corner]:reachOf(at(a,b)));
 }
 const value=(a,b)=>v[b*(n+1)+a];
 for(let b=0;b<n;b++){
  let run=-1,from=0;
  const flush=a=>{
   if(run>=0)pieces.push({ring:[at(from,b),at(a,b),at(a,b+1),at(from,b+1)],fade:FRAY_BANDS[run].fade});
   run=-1;
  };
  for(let a=0;a<n;a++){
   const corners=[value(a,b),value(a+1,b),value(a+1,b+1),value(a,b+1)],own=corners.map(bandOf);
   if(own.every(k=>k===own[0])){
    if(own[0]!==run){flush(a);if(own[0]>=0){run=own[0];from=a;}}
    continue;
   }
   flush(a);
   const cell=[at(a,b),at(a+1,b),at(a+1,b+1),at(a,b+1)];
   const saddle=FRAY_BANDS.some(({end})=>corners.filter((t,i)=>(t<end)!==(corners[(i+1)%4]<end)).length>2);
   if(!saddle){cut(cell,corners);continue;}
   const centre=lerp(lerp(cell[0],cell[1],.5),lerp(cell[3],cell[2],.5),.5),middle=reachOf(centre);
   for(let i=0;i<4;i++)cut([centre,cell[i],cell[(i+1)%4]],[middle,corners[i],corners[(i+1)%4]]);
  }
  flush(n);
 }
 return pieces;
}

/** The city's high roads as polylines, for the farmland to follow out along them. A
    village has none: its roads in are its districts' approach streets, read from
    `chunkOf(id)` (a decoded chunk, or null). */
export function fieldRoads(header,chunkOf=()=>null){
 const high=(header?.plan?.arterials?.edges||[]).filter(e=>Array.isArray(e.points)&&e.points.length>=2&&e.kind!=='bridge').map(e=>e.points);
 if(high.length)return high;
 const lines=[];
 for(const d of header?.plan?.districts||[]){
  const chunk=chunkOf(d.id),t=chunk?.streets,approach=chunk?.enums?.['streets.role']?.indexOf('approach')??-1;
  if(!t||approach<0)continue;
  const [ox,oy]=chunk.origin||[0,0];
  for(let i=0;i<t.count;i++){
   if(t.role[i]!==approach||t.offsets[i+1]-t.offsets[i]<2)continue;
   const line=[];
   for(let v=t.offsets[i];v<t.offsets[i+1];v++)line.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
   lines.push(line);
  }
 }
 return lines;
}

/**
 * Distance from any point of `extent` to the nearest segment of some polylines (rings
 * closed when `closed`), read from a raster of `cell` metres: each node holds the
 * nearest segment, found by marking the nodes beside every segment and sweeping that
 * nearest segment on to its neighbours, there and back (an 8-neighbour distance
 * transform carrying segment ids), and the distance is to that segment, exactly.
 * Within a cell or two of a line the answer is exact; further off it is within a few
 * per cent. Returns (x, y) → metres, or null with no segments.
 */
function distanceField(lines,closed,extent,cell){
 const segs=[];
 for(const pts of lines){
  const n=pts.length,m=closed?n:n-1;
  for(let k=0;k<m;k++){const a=pts[k],b=pts[(k+1)%n];segs.push(a[0],a[1],b[0],b[1]);}
 }
 if(!segs.length)return null;
 const [ex,ey,ew,eh]=extent,cols=Math.ceil(ew/cell)+2,rows=Math.ceil(eh/cell)+2,ox=ex-cell,oy=ey-cell;
 const dist=(s,x,y)=>{
  const ax=segs[4*s],ay=segs[4*s+1],dx=segs[4*s+2]-ax,dy=segs[4*s+3]-ay;
  const u=Math.max(0,Math.min(1,((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy||1)));
  return Math.hypot(x-ax-u*dx,y-ay-u*dy);
 };
 const near=new Int32Array(cols*rows).fill(-1),best=new Float32Array(cols*rows).fill(Infinity);
 const offer=(i,s)=>{const c=i%cols,r=(i-c)/cols,d=dist(s,ox+c*cell,oy+r*cell);if(d<best[i]){best[i]=d;near[i]=s;}};
 // The nodes round every segment, along its length.
 for(let s=0;s<segs.length/4;s++){
  const ax=segs[4*s],ay=segs[4*s+1],bx=segs[4*s+2],by=segs[4*s+3],steps=Math.max(1,Math.ceil(Math.hypot(bx-ax,by-ay)/cell));
  for(let k=0;k<=steps;k++){
   const c=Math.round((ax+(bx-ax)*k/steps-ox)/cell),r=Math.round((ay+(by-ay)*k/steps-oy)/cell);
   for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++){const cc=c+dc,rr=r+dr;if(cc>=0&&rr>=0&&cc<cols&&rr<rows)offer(rr*cols+cc,s);}
  }
 }
 const sweep=(r0,r1,dr,c0,c1,dc)=>{
  for(let r=r0;r!==r1;r+=dr)for(let c=c0;c!==c1;c+=dc){
   const i=r*cols+c;
   for(const [pr,pc] of [[-dr,0],[0,-dc],[-dr,-dc],[-dr,dc]]){
    const rr=r+pr,cc=c+pc;
    if(rr<0||cc<0||rr>=rows||cc>=cols)continue;
    const s=near[rr*cols+cc];
    if(s>=0&&s!==near[i])offer(i,s);
   }
  }
 };
 sweep(0,rows,1,0,cols,1);
 sweep(rows-1,-1,-1,cols-1,-1,-1);
 sweep(0,rows,1,cols-1,-1,-1);
 sweep(rows-1,-1,-1,0,cols,1);
 return (x,y)=>{
  const c=Math.max(0,Math.min(cols-1,Math.round((x-ox)/cell))),r=Math.max(0,Math.min(rows-1,Math.round((y-oy)/cell)));
  // The nearest segments of this node and its neighbours, measured from the point itself.
  let d=Infinity;
  for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++){
   const rr=r+dr,cc=c+dc;
   if(rr<0||cc<0||rr>=rows||cc>=cols)continue;
   const s=near[rr*cols+cc];
   if(s>=0)d=Math.min(d,dist(s,x,y));
  }
  return d;
 };
}

/**
 * Fields round the town: parcels on a lattice turned and bent by a slow warp, so their
 * hedges run in long curves rather than a grid, kept off the built footprint and the
 * water. They follow the town, not the sheet: market gardens and strips against its
 * edge, then enclosures and pasture, out to about half the town's width, further along
 * the high roads (`roads`, polylines in frame metres), less far up steep ground, and
 * on a sheet with room round the town, ending well inside it. Where the farmland ends,
 * and where its hedges and colour give out, the parcels those limits cross are split
 * down to small ones so the edge is ragged, not a staircase of whole parcels; the last fields
 * fade into the open country (`fade`, 0 where the farmland is whole to 1 at its edge,
 * where a field is the country's own colour). Ground too steep to plough is wood or
 * rough grazing, and furrows run along a slope. Returns {parcels (hedged): [{ring, box, fade,
 * kind}], plots: [{ring, box, colour, angle, kind, fade}], trees: [{box, points:
 * Float32Array [x, y, r, ...]}]}, frame metres.
 */
/**
 * How the land round a city is farmed, from its climate (the world gives a city its
 * landscape and its temperature; a blank city has neither and is farmed as a temperate
 * one): 'temperate' open strips, enclosures and pasture; 'mediterranean' vineyards and
 * olive groves among the strips; 'tropical' rice paddies in their bunds and plantations;
 * 'desert' irrigated gardens and palm groves; 'steppe' open strips and grazing, little
 * wood; 'cold' rough grazing round a few small fields, terraced where the ground slopes,
 * as in the high mountains (uplandPlace); 'tundra', too cold for any crop (a year's mean
 * of -2 degrees or under), a few paddocks for the herds by the houses and their kitchen
 * gardens, and the open tundra beyond, no hedge, field or wood.
 */
export function farmingFor(header){
 const s=header?.recipe?.settlement||{},biome=String(s.biome||''),t=Number(s.temperature);
 if(Number.isFinite(t)&&t<=TUNDRA_MEAN_C)return 'tundra';
 if(biome==='tropical')return 'tropical';
 if(biome==='desert')return 'desert';
 if(biome==='tundra')return 'cold';
 if(biome==='steppe')return 'steppe';
 if(coldPlace(s)||uplandPlace(s))return 'cold';
 if(Number.isFinite(t)&&t>=15)return 'mediterranean';
 return 'temperate';
}

/* A year's mean temperature (degrees) at or under which no crop ripens: a trading post of
   350 at -6 degrees had a lowland's hedged fields and a wood round it. */
const TUNDRA_MEAN_C=-2;
/* A year's mean temperature (degrees) at or under which a place is cold country, and the
   height (metres) above which it is unless it is warm (12 degrees or more). */
const COLD_MEAN_C=5,COLD_HEIGHT_M=1600,WARM_MEAN_C=12;
/**
 * Whether a settlement (recipe.settlement) stands in cold country: as cold as a tundra's
 * edge, or high in the mountains above the plough's line. One reading for its farming
 * (rough grazing round a few small fields) and its roofs (slate and shingle): a fortress
 * at 1,800 m and 4 degrees was farmed in a lowland's strips and orchards to the sheet's
 * edge, and then, farmed as a cold place, still roofed in tile (the roofs went cold only
 * at 3 degrees).
 */
export function coldPlace(s){
 const t=Number(s?.temperature);
 return s?.biome==='tundra'||Number.isFinite(t)&&t<=COLD_MEAN_C||Number(s?.elevation)>=COLD_HEIGHT_M&&!(t>=WARM_MEAN_C);
}

export {uplandPlace};
/* Grades (rise over run) between which the cold country's fields are terraced. */
const TERRACE_SLOPE=.06,TERRACE_MAX=.3;

/* A field's use under a farming other than the temperate one, from a draw `u` of its own. */
function farmedAs(kind,u,farming,slope){
 switch(farming){
  case 'mediterranean':
   if(kind==='strips'&&u<.35)return 'vineyard';
   if(kind==='enclosure'||kind==='orchard'&&u<.6)return 'olive';
   if(kind==='wood'&&u>.75)return 'olive';
   return kind;
  case 'tropical':
   if((kind==='strips'||kind==='enclosure'||kind==='allotments')&&slope<.08)return 'paddy';
   if(kind==='pasture'&&u<.75)return 'orchard';
   return kind;
  case 'desert':
   // Date palms over the watered ground; the dry outer land is grazed, not wooded.
   if(kind==='enclosure'||kind==='orchard')return 'palm';
   if(kind==='wood')return u<.5?'palm':'pasture';
   if(kind==='strips'&&u<.5)return 'allotments';
   return kind;
  case 'steppe':
   // Herds on the open grass, few trees: grazing among the open strips.
   if(kind==='enclosure'||kind==='wood'||kind==='orchard')return u<.7?'pasture':'strips';
   if(kind==='strips'&&u<.4)return 'pasture';
   return kind;
  case 'tundra':
   // The herds' paddocks and the kitchen gardens by the houses; nothing grows to a wood.
   return kind==='allotments'||kind==='enclosure'&&u<.3?'allotments':'pasture';
  case 'cold':
   // On a hillside the plough's fields are terraces, stepped along the slope.
   if((kind==='strips'||kind==='enclosure'||kind==='allotments')&&slope>TERRACE_SLOPE&&slope<=TERRACE_MAX)return 'terrace';
   if(kind==='strips'&&u<.6)return 'pasture';
   if(kind==='orchard')return 'allotments';
   if(kind==='enclosure'&&u<.6)return 'pasture';
   return kind;
  default:return kind;
 }
}

/** How wooded a city's country is, 0 to 1: the world's canopy at its place (its design's
    forest_fraction), or a village the author set in the forest (biome 'forest'). */
export function forestFor(header){
 const recipe=header?.recipe||{},own=Number(recipe.worldContext?.design?.forest_fraction);
 if(Number.isFinite(own))return Math.max(0,Math.min(1,own));
 // A tropical town the author sets down with no world to say otherwise stands in the
 // jungle, as a forest village does in its woods: before, a jungle river town of 5,000
 // stood in open fields and plantations to its sheet's edge.
 const biome=recipe.settlement?.biome;
 return biome==='forest'?.85:biome==='tropical'?TROPICAL_FOREST:0;
}
/* How wooded a tropical town's country is, with no world canopy to read. */
const TROPICAL_FOREST=.8;

/** Is a city a village, by its people (1,000 or fewer, planned whole)? null when the
    header does not say. */
export function villageFor(header){
 const people=Number(header?.population?.target);
 return Number.isFinite(people)?people<=1000:null;
}

/* A village or town whose country is wooded at least this much stands in a clearing in
   the woods. */
const CLEARING_FOREST=.55;
/* Towns up to about this built radius stand in their clearing; a city has cleared its country. */
const CLEARING_TOWN_R=600;

export function countryside(field,footprint,extent,seed,roads=[],farming='temperate',forest=0,small=null,avoid=[]){
 const [ex,ey,ew,eh]=extent,salt=seed>>>0;
 // How far the farmland reaches: about half the town's width, at least 1.2 km.
 const area=footprint.reduce((sum,ring)=>sum+ringArea(ring),0);
 const R=Math.sqrt(area/Math.PI)||500,full=Math.max(1200,Math.min(3000,.45*R+800));
 // A village (`small`, from its people; else its built ground a disc of 250 m or less
 // across): its cottages in their gardens spread a large village past that.
 const village=small??R<250;
 // A village in the forest stands in its clearing: its fields end at the woods' edge, a
 // ragged edge of woods closing in on them, and past it the woods run to the sheet's edge
 // with its assarts, fields cut out of the woods, among them.
 // So does a town, its clearing wider: a forest town of 1,800 was farmed to its sheet's
 // edges with one copse on it, as a town in open country is.
 const clearing=(village||R<CLEARING_TOWN_R)&&forest>=CLEARING_FOREST;
 // A town small on its sheet (a village on its 2 km sheet) has its farmland end well
 // inside the sheet, so the farmland's edge is its own; with less than that room it was
 // the sheet's, cut to a square. A city that fills its sheet keeps its band of fields,
 // giving out towards the sheet's edge and running on to it where it meets it.
 const room=Math.min(ew,eh)/2-R,roomy=Math.max(0,Math.min(1,room/R-1));
 // A clearing reaches a few fields past the village, about 150 to 300 m, or a town,
 // about 180 to 450 m.
 // In the desert the watered ground is a garden belt round the town, a few hundred metres,
 // and the open desert beyond: a desert town of 2,500 was farmed to its sheet's edges
 // like a town in the shires, palms in place of orchards.
 // In the tundra the herds' paddocks lie by the houses, a field or two deep.
 const reach=clearing?(village?Math.max(150,Math.min(300,.55*R+80)):Math.max(180,Math.min(450,.45*R+90))):farming==='desert'?Math.max(200,Math.min(450,.5*R+150))
  :farming==='tundra'?Math.max(120,Math.min(260,.3*R+90))
  :full+(Math.min(full,Math.max(250,.6*room))-full)*roomy;
 const edgeOf=(x,y)=>Math.max(0,Math.min(x-ex,ex+ew-x,y-ey,ey+eh-y));
 // Farms string out along a high road: narrowly round a village, broadly round a city.
 const band=600-200*roomy;
 // A narrow band of farmland is a few parcels deep, not one parcel a side.
 const parcel=Math.round(Math.max(CELL_MIN,Math.min(CELL_MAX,80+R*.4,reach/3)));
 // On a sheet with no town yet the farmland runs to every edge, fading in and out on the
 // noise alone. A metropolis's sheet, over 20 km across, was half a million fields and
 // faded pieces in each tile worker, enough to run the page out of memory: past
 // OPEN_SHEET_PARCELS parcels they widen to keep their number a town's, and are farmed
 // whole, with no fading edge to fray towards.
 const open=!(area>0)&&ew*eh>OPEN_SHEET_PARCELS*parcel*parcel;
 const CELL=open?Math.ceil(Math.sqrt(ew*eh/OPEN_SHEET_PARCELS)):parcel;
 // The farmland's edge wanders in and out by up to about a half: lobes the size of a
 // farm, bays and a ragged fringe, on smooth noise turned off the sheet's axes.
 const lobe=Math.max(150,.7*reach),bay=Math.max(60,.25*reach),frill=Math.max(30,.1*reach);
 const fray=(x,y)=>{
  const u=x*.8+y*.6,v=y*.8-x*.6;
  return .8+.28*smoothNoise(salt^0x5bd1,u/lobe,v/lobe)+.16*smoothNoise(salt^0x2c9f,v/bay,u/bay)
   +.1*smoothNoise(salt^0x7e43,u/frill,-v/frill);
 };
 // The lattice is turned for this town and bent by a slow warp.
 const turn=((salt%1000)/1000-.5)*.7,cs=Math.cos(turn),sn=Math.sin(turn);
 // The warp's wavelength is about a dozen parcels, whatever their size.
 const warp=CELL*.45,wf=220/CELL,p1=salt%11,p2=salt%13;
 const node=(i,j)=>{
  const u=i*CELL,v=j*CELL,h=hash32(salt,i,j);
  const wu=u+warp*Math.sin(v*.0021*wf+p1)+((h&1023)/1023-.5)*CELL*.3;
  const wv=v+warp*Math.sin(u*.0017*wf+p2)+(((h>>10)&1023)/1023-.5)*CELL*.3;
  return [wu*cs-wv*sn,wu*sn+wv*cs];
 };
 // The lattice indices that cover the sheet once turned.
 let i0=Infinity,i1=-Infinity,j0=Infinity,j1=-Infinity;
 for(const [x,y] of [[ex,ey],[ex+ew,ey],[ex,ey+eh],[ex+ew,ey+eh]]){
  const u=(x*cs+y*sn)/CELL,v=(-x*sn+y*cs)/CELL;
  i0=Math.min(i0,u);i1=Math.max(i1,u);j0=Math.min(j0,v);j1=Math.max(j1,v);
 }
 i0=Math.floor(i0)-2;i1=Math.ceil(i1)+2;j0=Math.floor(j0)-2;j1=Math.ceil(j1)+2;
 const rings=footprint.filter(r=>r.length>=3);
 const keepOff=avoid.filter(r=>Array.isArray(r)&&r.length>=3);
 const outside=(x,y)=>!rings.some(r=>pointInRing(x,y,r))&&!keepOff.some(r=>pointInRing(x,y,r));
 // Distances to the town's edge and to the high roads, from rasters a fifth of a parcel
 // fine: the farmland's edge is judged at thousands of points.
 const pad=[ex-CELL*2,ey-CELL*2,ew+CELL*4,eh+CELL*4];
 const gap=distanceField([...rings,...keepOff],true,pad,CELL/5)||(()=>1e9);
 const roadGap=distanceField(roads.filter(l=>l.length>=2),false,pad,CELL/5);
 const fx=field.extent;
 const onGrid=(x,y)=>x>=fx[0]&&y>=fx[1]&&x<=fx[0]+fx[2]&&y<=fx[1]+fx[3];
 // How far out into the farmland a point is: under 1 is farmed. Along a high road the
 // fields reach further, as farms string out along it; up a hillside they give out
 // sooner, the plough leaving the steep ground to wood and grazing.
 // The assarts: a few clearings out in the woods, a field or two each, past the
 // farmland's edge and short of the sheet's, where the woods have room for them.
 const assarts=[];
 if(clearing){
  const box=ringBox(footprint.flat()),mid=[(box[0]+box[2])/2,(box[1]+box[3])/2],rnd=seeded(hash32(salt,0xa55a));
  const n=3+Math.floor(rnd()*3),turn0=rnd()*Math.PI*2;
  for(let k=0;k<n;k++){
   const a=turn0+k/n*Math.PI*2+(rnd()-.5)*.9,r=45+rnd()*50,u=[Math.cos(a),Math.sin(a)];
   // As far out as the sheet allows along this way, up to twice the farmland's reach.
   const edge=Math.min(...[[u[0],mid[0],ex,ex+ew],[u[1],mid[1],ey,ey+eh]].filter(([d])=>Math.abs(d)>1e-9).map(([d,m,lo,hi])=>((d>0?hi:lo)-m)/d));
   const out=Math.min(R+reach*(1.5+rnd()*.5),edge-r-40);
   if(out<R+reach*1.05+r*.4)continue;
   assarts.push({at:[mid[0]+u[0]*out,mid[1]+u[1]*out],r});
  }
 }
 const memo=new Map();
 const reachAt=(x,y)=>{
  const k=`${Math.round(x)},${Math.round(y)}`;
  let found=memo.get(k);
  if(found)return found;
  const d=rings.length||keepOff.length?gap(x,y):reach*.5;
  const road=roadGap?Math.min(band,roadGap(x,y)):band;
  const along=1+.6*Math.max(0,1-road/band)**(1+roomy);
  const steep=field.slopeAt&&onGrid(x,y)?Math.max(0,field.slopeAt([x,y])-.1)*2.5:0;
  // A city that fills its sheet: towards the sheet's edge its farmland gives out too, by
  // how far a point is from the town against how far from the sheet's edge.
  const sheet=roomy<1&&d>=300?(1-roomy)*d/(d+edgeOf(x,y)+1)/(.82*fray(y,x)):0;
  // A town with room round it has its farmland end short of the sheet, even out along a
  // high road: a street village lies along its road, and its fields strung out along it
  // ran off both ends of the sheet.
  const short=roomy>=1&&edgeOf(x,y)<80&&!clearing?1:0;
  let t=open?steep:Math.max(d/(reach*along*fray(x,y)),sheet,short)+steep;
  // An assart's fields are farmed ground out in the woods.
  for(const a of assarts){const g=Math.hypot(x-a.at[0],y-a.at[1])/(a.r*fray(y,x));if(g<1)t=Math.min(t,.55+.4*g+steep);}
  found={d,t};
  memo.set(k,found);
  return found;
 };
 const parcels=[],plots=[],trees=[];
 const lerp=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 const fits=c=>{
  const centre=[(c[0][0]+c[2][0])/2,(c[0][1]+c[2][1])/2];
  return [...c,centre,lerp(c[0],c[1],.5),lerp(c[1],c[2],.5),lerp(c[2],c[3],.5),lerp(c[3],c[0],.5)].every(p=>onGrid(p[0],p[1])&&outside(p[0],p[1])&&!field.isWet(p)&&!field.isSalt?.(p));
 };
 const quads=[],woods=[];
 // A parcel the town's edge or the farmland's edge cuts is split in four, and a quarter
 // still cut in four again, down to a parcel about 30 m across: the fields run up to the
 // houses, and fray out at their far edge, rather than stopping a whole parcel short.
 const split=(c,key,depth)=>{
  const centre=[(c[0][0]+c[2][0])/2,(c[0][1]+c[2][1])/2];
  const ts=[...c,centre].map(p=>reachAt(p[0],p[1]).t);
  if(ts.every(t=>t>=1)){
   // Past a clearing's edge, the woods: on dry ground, where the town is not.
   if(!clearing)return;
   if(fits(c)){woods.push({ring:c,t:ts[4]});return;}
   if(depth>=3)return;
  }
  const farmed=ts.every(t=>t<1);
  // The farmland reads as far as its hedges and its colour go, both well short of its
  // last field: a parcel those limits cross is split too, so they follow the farmland's
  // own wandering edge rather than the lattice's straight runs of whole parcels.
  const crosses=level=>Math.min(...ts)<level&&Math.max(...ts)>=level;
  const fraying=depth<2&&!clearing&&(crosses(HEDGED_T)||crosses(TINTED_T))||clearing&&depth<2&&crosses(1);
  if(fits(c)&&(farmed&&!fraying||depth>=2)){
   if(farmed||ts[4]<1||clearing)quads.push({c,key,small:depth>=2,ts});
   return;
  }
  if(depth>=3)return;
  const m=(s,t)=>lerp(lerp(c[0],c[1],s),lerp(c[3],c[2],s),t);
  for(const [a,b] of [[0,0],[1,0],[0,1],[1,1]]){
   const q=[m(a/2,b/2),m((a+1)/2,b/2),m((a+1)/2,(b+1)/2),m(a/2,(b+1)/2)];
   // A quarter wholly under the town has nothing left to farm.
   if(depth>=1&&q.every(p=>!outside(p[0],p[1])))continue;
   split(q,depth?[...key,a+2*b]:[key[0],key[1],78+a+2*b],depth+1);
  }
 };
 for(let j=j0;j<j1;j++)for(let i=i0;i<i1;i++){
  const c=[node(i,j),node(i+1,j),node(i+1,j+1),node(i,j+1)],b=ringBox(c);
  if(b[2]<ex||b[0]>ex+ew||b[3]<ey||b[1]>ey+eh)continue;
  split(c,[i,j,77],0);
 }
 for(const {c,key,small,ts} of quads){
  const centre=[(c[0][0]+c[2][0])/2,(c[0][1]+c[2][1])/2];
  const {d,t}=reachAt(centre[0],centre[1]);
  if(d<4)continue;
  // A small piece takes the use and colour of the quarter it was split from, so a field
  // frayed at the farmland's edge reads as one field worn away, not a mosaic of squares.
  const h=hash32(salt,...(small?key.slice(0,3):key)),u=(h&0xffff)/65536,rnd=seeded(h);
  // A village's closes are a field or two deep behind its crofts; its open fields lie beyond.
  const near=d<(village?120:Math.min(420,reach*.3)),far=t>.65;
  const slope=field.slopeAt?field.slopeAt(centre):0;
  // A village farms its open fields in strips, furlong after furlong, up to the backs of
  // its crofts, with a few closes and paddocks among them; a town has market gardens and
  // orchards at its edge.
  let kind=village?(near?(u<.25?'enclosure':u<.4?'pasture':u<.46?'orchard':'strips')
   :far?(u<.45?'strips':u<.75?'pasture':'wood')
   :(u<.78?'strips':u<.9?'pasture':u<.96?'enclosure':'wood'))
   :near?(u<.4?'allotments':u<.62?'orchard':'strips')
   :far?(u<.3?'enclosure':u<.58?'pasture':u<.85?'wood':'strips')
   :(u<.55?'strips':u<.78?'enclosure':u<.9?'pasture':'wood');
  if(slope>.3)continue;
  // The cold country terraces its slopes (farmedAs) rather than leaving them to grazing.
  const terraced=farming==='cold'&&(kind==='strips'||kind==='enclosure'||kind==='allotments')&&slope<=TERRACE_MAX&&u<.55;
  if(slope>.16&&kind!=='wood'&&!terraced)kind=u<.5?'wood':'pasture';
  // The last fields before open country fade into it, all the way: a field still a
  // fifth its own colour at the farmland's edge drew that edge, a square on a village's
  // small sheet, as a tint over the country. A wood there would stand out as a block of
  // trees at the farmland's edge, so it is rough grazing instead; so is a small piece
  // of a parcel split at that edge, which as a wood is a lone square of trees.
  // A clearing's fields run full-coloured to the woods' edge, which cuts them: no fading
  // out into open country.
  const fade=clearing?0:Math.max(0,Math.min(1,(t-.5)/.5));
  if((fade>=FADED||small)&&kind==='wood'&&slope<=.16&&!clearing)kind='pasture';
  if(clearing){
   // The woods take back what lies past the edge; the field is the part short of it.
   // The fields by their edge are the woods' fringes as often as fields.
   if(t>.8&&kind!=='wood'&&u>.72)kind='wood';
   if(ts.some(x=>x>=1)&&kind==='wood'){woods.push({ring:c,t:1});continue;}
   if(ts.some(x=>x>=1)){
    const wood=clipBand(c,ts.slice(0,4),1,Infinity),field=clipBand(c,ts.slice(0,4),-Infinity,1);
    if(wood&&ringArea(wood)>4)woods.push({ring:wood,t:1});
    if(!field||ringArea(field)<40)continue;
    const fb=ringBox(field);
    plots.push({ring:field,box:fb,colour:kind==='pasture'||kind==='orchard'?4:Math.floor(rnd()*4),angle:0,kind,fade:0,frayed:true});
    if(!small)parcels.push({ring:field,box:fb,kind,fade:0});
    continue;
   }
  }
  if(farming!=='temperate')kind=farmedAs(kind,((h>>>24)&0xff)/256,farming,slope);
  const box=ringBox(c);
  // A small corner by the town has no hedge of its own: hedged, the corners read as a
  // staircase of little squares along the town's edge.
  if(!small)parcels.push({ring:c,box,kind,fade});
  // A faded field, a small piece split where the hedges give out, or one the farmland's
  // edge cuts, fades out in bands along that edge: one colour, no furrows or strips of
  // its own (`frayed`), and nothing past it.
  const frayed=!clearing&&(fade>=FADED||small&&Math.max(...ts)>=HEDGED_T||ts.some(t=>t>=1))?frayPieces(c,ts,p=>reachAt(p[0],p[1]).t):null;
  const axis=(h>>17)&1,[a0,a1,a2,a3]=axis?[c[1],c[2],c[3],c[0]]:c;
  let furrow=Math.atan2(a3[1]-a0[1],a3[0]-a0[0]);
  // On a slope the plough runs along the hill, not up and down it.
  if(slope>.04&&field.heightAt){
   const e=12,gx=field.heightAt([centre[0]+e,centre[1]])-field.heightAt([centre[0]-e,centre[1]]),gy=field.heightAt([centre[0],centre[1]+e])-field.heightAt([centre[0],centre[1]-e]);
   furrow=Math.atan2(gx,-gy);
  }
  if(frayed){
   const colour=kind==='strips'||kind==='enclosure'||kind==='allotments'||kind==='paddy'||kind==='terrace'?Math.floor(rnd()*4)
    :kind==='pasture'||kind==='orchard'||kind==='olive'||kind==='palm'?4:2;
   for(const piece of frayed)plots.push({ring:piece.ring,box:ringBox(piece.ring),colour,angle:furrow,kind,fade:piece.fade,frayed:true});
  }else if(kind==='terrace'){
   // Terraces run along the hill, each a step below the last: the parcel cut across its
   // side that lies nearer the fall line, so its pieces run along the contours.
   const n=small?1:4+Math.floor(rnd()*4),e=12;
   const g=[field.heightAt([centre[0]+e,centre[1]])-field.heightAt([centre[0]-e,centre[1]]),field.heightAt([centre[0],centre[1]+e])-field.heightAt([centre[0],centre[1]-e])];
   const across=(p,q)=>Math.abs((q[0]-p[0])*g[0]+(q[1]-p[1])*g[1])/(Math.hypot(q[0]-p[0],q[1]-p[1])||1);
   const [b0,b1,b2,b3]=across(c[0],c[1])>=across(c[0],c[3])?c:[c[1],c[2],c[3],c[0]];
   for(let k=0;k<n;k++){
    const s0=k/n,s1=(k+1)/n,P=(s,t)=>lerp(lerp(b0,b1,s),lerp(b3,b2,s),t);
    const ring=[P(s0,0),P(s1,0),P(s1,1),P(s0,1)];
    plots.push({ring,box:ringBox(ring),colour:Math.floor(rnd()*4),angle:furrow,kind,fade});
   }
  }else if(kind==='strips'||kind==='enclosure'||kind==='allotments'||kind==='paddy'){
   // A small corner by the town is one strip or one garden plot, not a dozen slivers.
   // Paddies are a grid of level basins, each in its bund.
   const n=small?1:kind==='strips'?(village?10:5)+Math.floor(rnd()*5):kind==='enclosure'?2:kind==='paddy'?4:6,m=small?1:kind==='allotments'?4:kind==='paddy'?3:1;
   for(let k=0;k<n;k++)for(let q=0;q<m;q++){
    const s0=k/n,s1=(k+1)/n,t0=q/m,t1=(q+1)/m;
    const P=(s,t)=>lerp(lerp(a0,a1,s),lerp(a3,a2,s),t);
    const ring=[P(s0,t0),P(s1,t0),P(s1,t1),P(s0,t1)];
    plots.push({ring,box:ringBox(ring),colour:Math.floor(rnd()*4),angle:kind==='allotments'?furrow+Math.PI/2:furrow,kind,fade});
    if(kind==='paddy'&&!small)parcels.push({ring,box:ringBox(ring),kind,fade});
   }
  }else plots.push({ring:c,box,colour:kind==='pasture'||kind==='orchard'||kind==='olive'||kind==='palm'?4:2,angle:furrow,kind,fade});
  if(kind==='wood'||kind==='orchard'||kind==='olive'||kind==='palm'){
   // Olive trees stand wide apart in rows; an orchard's closer; date palms in staggered
   // rows, each crown small and dark over the watered ground.
   const points=[],step=kind==='wood'?7:kind==='olive'?11:kind==='palm'?9:8;
   for(let y=box[1],row=0;y<box[3];y+=step,row++)for(let x=box[0]+(kind==='palm'&&row%2?step/2:0);x<box[2];x+=step){
    const px=kind==='wood'?x+(rnd()-.5)*step:x,py=kind==='wood'?y+(rnd()-.5)*step:y;
    if(pointInRing(px,py,c)&&distanceToRing(px,py,c)>3&&(kind!=='wood'||rnd()<.85))points.push(px,py,kind==='wood'?3+rnd()*2.4:kind==='olive'?2.6:kind==='palm'?2.3:2);
   }
   if(points.length)trees.push({box,points:Float32Array.from(points),...(kind==='wood'?{}:{kind})});
  }
 }
 // The woods: their floor in the woods' green, and their trees, thick by the clearing's
 // edge and the assarts and thinner deep in.
 for(const {ring,t} of woods){
  const box=ringBox(ring),rnd=seeded(hash32(salt,Math.round(box[0]),Math.round(box[1]),0x3d));
  plots.push({ring,box,colour:2,angle:0,kind:'wood',fade:0});
  const points=[],step=9.5,dense=t<1.4?.9:.5;
  for(let y=box[1];y<box[3];y+=step)for(let x=box[0];x<box[2];x+=step){
   const px=x+(rnd()-.5)*step,py=y+(rnd()-.5)*step;
   if(rnd()<dense&&pointInRing(px,py,ring))points.push(px,py,3.2+rnd()*2.6);
  }
  if(points.length)trees.push({box,points:Float32Array.from(points)});
 }
 // Nothing is farmed on the glacis: a parcel whose middle lies inside the band is
 // dropped, so no field runs under the pale walk even at its ragged edge.
 if(keepOff.length){
  const boxOf=p=>{let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;for(const q of p){a=Math.min(a,q[0]);b=Math.min(b,q[1]);c=Math.max(c,q[0]);d=Math.max(d,q[1]);}return[a,b,c,d];};
  const clipOutside=(ring,avoid)=>{
   let out=ring;
   const box=boxOf(ring);
   for(let j=0;j<avoid.length;j++){
    const a=avoid[j],b=avoid[(j+1)%avoid.length],ab=boxOf([a,b]);
    if(ab[2]<box[0]-8||ab[0]>box[2]+8||ab[3]<box[1]-8||ab[1]>box[3]+8)continue;
    let nx=-(b[1]-a[1]),ny=b[0]-a[0];const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
    if(mid[0]*nx+mid[1]*ny<0){nx=-nx;ny=-ny;}
    const side=p=>(p[0]-a[0])*nx+(p[1]-a[1])*ny;
    const any=out.some(p=>side(p)<0);if(!any)continue;
    const clipped=[];
    for(let k=0;k<out.length;k++){
     const p=out[k],q=out[(k+1)%out.length],sp=side(p),sq=side(q);
     if(sp>=0)clipped.push(p);
     if((sp>=0)!==(sq>=0)){const t=sp/(sp-sq);clipped.push([p[0]+(q[0]-p[0])*t,p[1]+(q[1]-p[1])*t]);}
    }
    if(clipped.length<3)return null;
    out=clipped;
   }
   return out;
  };
  const keep=p=>{
   if(!keepOff.some(r=>pointInRing(p[0],p[1],r))){
    // A plot wholly outside is kept; one that crosses a boundary is trimmed along it.
    let ring=p;
    for(const r of keepOff){const q=clipOutside(ring,r);if(!q)return null;ring=q;}
    return ring;
   }
   return null;
  };
  const plotsOut=[],parcelsOut=[];
  for(const p of plots){const ring=keep(p.ring);if(ring)plotsOut.push({...p,ring,box:boxOf(ring)});}
  for(const p of parcels){const ring=keep(p.ring);if(ring)parcelsOut.push({...p,ring,box:boxOf(ring)});}
  return {parcels:parcelsOut,plots:plotsOut,trees,assarts};
 }
 return {parcels,plots,trees,assarts};
}
