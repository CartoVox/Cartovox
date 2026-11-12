/* SPDX-License-Identifier: MIT
 * CartoVox settlement geometry primitives.
 *
 * Everything the block-and-lot pipeline needs, written here rather than pulled in:
 * signed areas, hulls, oriented bounding boxes, half-plane clipping, variable-distance
 * inset, and a uniform grid. No third-party geometry or clipping library.
 *
 * Conventions: points are [x, y] in local metres, y down. Rings are open (the closing
 * point is implied). Positive shoelace area means counter-clockwise in the numeric
 * plane, which is what the face walk in cartovox-settlement-faces.js relies on.
 */
import * as Det from './cartovox-settlement-math.js';

export const EPS=1e-9;

export const sub=(a,b)=>[a[0]-b[0],a[1]-b[1]];
export const add=(a,b)=>[a[0]+b[0],a[1]+b[1]];
export const scale=(a,k)=>[a[0]*k,a[1]*k];
export const dot=(a,b)=>a[0]*b[0]+a[1]*b[1];
export const cross=(a,b)=>a[0]*b[1]-a[1]*b[0];
export const len=a=>Det.hypot(a[0],a[1]);
export const dist=(a,b)=>Det.hypot(a[0]-b[0],a[1]-b[1]);
export const lerp=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
export const normal=a=>[-a[1],a[0]];
export function unit(a){const l=Det.hypot(a[0],a[1]);return l<EPS?[0,0]:[a[0]/l,a[1]/l];}

/** Signed area. Positive is counter-clockwise. Summed in ring order so the
 *  result is reproducible: float addition is not associative. */
export function shoelace(ring){
 let a=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)a+=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];
 return a/2;
}
export const area=ring=>Math.abs(shoelace(ring));

export function centroid(ring){
 let a=0,x=0,y=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const f=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];
  a+=f;x+=(ring[j][0]+ring[i][0])*f;y+=(ring[j][1]+ring[i][1])*f;
 }
 if(Math.abs(a)<EPS){// degenerate: fall back to the vertex mean
  return [ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
 }
 return [x/(3*a),y/(3*a)];
}

export function bbox(points){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return {x0,y0,x1,y1,w:x1-x0,h:y1-y0};
}

export function pointInRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

export function distToSegment(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],d=dx*dx+dy*dy;
 const t=d<EPS?0:Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/d));
 return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/** Segment intersection. Reports the collinear-overlap case explicitly: it is the
 *  degeneracy that silently corrupts a planar embedding, because it puts two
 *  half-edges at identical angles on one node. */
export function segmentIntersect(a,b,c,d){
 const r=sub(b,a),s=sub(d,c),denom=cross(r,s),qp=sub(c,a);
 if(Math.abs(denom)<EPS){
  if(Math.abs(cross(qp,r))>EPS)return {kind:'none'};
  const rr=dot(r,r);
  if(rr<EPS)return {kind:'none'};
  let t0=dot(qp,r)/rr,t1=t0+dot(s,r)/rr;
  if(t0>t1){const t=t0;t0=t1;t1=t;}
  const lo=Math.max(0,t0),hi=Math.min(1,t1);
  return hi<lo-EPS?{kind:'none'}:{kind:'overlap',span:[lo,hi]};
 }
 const t=cross(qp,s)/denom,u=cross(qp,r)/denom;
 if(t<-EPS||t>1+EPS||u<-EPS||u>1+EPS)return {kind:'none'};
 return {kind:'point',t,u,point:[a[0]+r[0]*t,a[1]+r[1]*t]};
}

export function convexHull(points){
 if(points.length<3)return points.slice();
 const pts=points.slice().sort((p,q)=>p[0]-q[0]||p[1]-q[1]);
 const half=src=>{
  const out=[];
  for(const p of src){
   while(out.length>=2&&cross(sub(out[out.length-1],out[out.length-2]),sub(p,out[out.length-2]))<=0)out.pop();
   out.push(p);
  }
  out.pop();return out;
 };
 return half(pts).concat(half(pts.reverse()));
}

/** Minimum-area oriented bounding box by rotating calipers over the hull. */
export function orientedBox(points){
 const hull=convexHull(points);
 if(hull.length<3){
  const b=bbox(points);
  return {centre:[(b.x0+b.x1)/2,(b.y0+b.y1)/2],axis:[1,0],long:Math.max(b.w,b.h),short:Math.min(b.w,b.h),angle:0};
 }
 let best=null;
 for(let i=0;i<hull.length;i++){
  const e=unit(sub(hull[(i+1)%hull.length],hull[i]));
  if(len(e)<EPS)continue;
  const n=normal(e);
  let u0=Infinity,u1=-Infinity,v0=Infinity,v1=-Infinity;
  for(const p of hull){
   const u=dot(p,e),v=dot(p,n);
   if(u<u0)u0=u;if(u>u1)u1=u;if(v<v0)v0=v;if(v>v1)v1=v;
  }
  const w=u1-u0,h=v1-v0,a=w*h;
  if(!best||a<best.a-EPS){
   const cu=(u0+u1)/2,cv=(v0+v1)/2;
   best={a,centre:[e[0]*cu+n[0]*cv,e[1]*cu+n[1]*cv],e,n,w,h};
  }
 }
 const longAxis=best.w>=best.h?best.e:best.n;
 return {centre:best.centre,axis:longAxis,long:Math.max(best.w,best.h),short:Math.min(best.w,best.h),
         angle:Det.atan2(longAxis[1],longAxis[0])};
}

/**
 * Clip a ring by a directed line, returning both sides.
 * `line` is {p, n}: the half-plane dot(x - p, n) >= 0 is the "positive" side.
 * Concave blocks do reach here. Where the line cuts such a ring more than twice, a side
 * comes back as its pieces joined by zero-width runs along the line: the area is right,
 * but a footprint must be held to its own piece (buildings.js roomFor).
 */
export function clipByLine(ring,line){
 const {p,n}=line,pos=[],neg=[];
 const side=q=>dot(sub(q,p),n);
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],da=side(a),db=side(b);
  if(da>=-EPS)pos.push(a);
  if(da<=EPS)neg.push(a);
  if((da>EPS&&db<-EPS)||(da<-EPS&&db>EPS)){
   const t=da/(da-db),x=lerp(a,b,t);
   pos.push(x);neg.push(x);
  }
 }
 return [pos.length>=3?pos:null,neg.length>=3?neg:null];
}

/**
 * Inset a ring by a per-edge distance. Street widths differ per edge, so a single
 * offset is wrong. Offset each edge line, re-intersect neighbours, then repair any
 * edge whose direction reversed (that edge collapsed) and re-intersect around it.
 * Returns {ring, source}, where source[k] is the index of the ring edge that inset
 * edge k is offset from; collapsed edges, and untangling, mean k and source[k] differ.
 * Returns null when the whole ring collapses, which the caller treats as a paved
 * yard or a widened junction rather than a block.
 *
 * Repairing collapsed edges only looks at neighbours. Where a concave ring is thinner
 * than its two verges, non-adjacent offsets cross and the ring folds over itself; at a
 * hairpin reflex corner the two offset lines are nearly parallel and meet far beyond
 * the ring. Either way the result spills over the ring's own streets onto the next
 * block. An offset that comes out simple and inside the ring is returned untouched;
 * one that does not is untangled. If it still leaves the ring the face is reported
 * collapsed: holding a corner back would pull its edges off their offset lines, and a
 * block edge that follows no street cannot be told which street it fronts.
 */
export function insetVariable(ring,distances,minArea=1){
 if(ring.length<3)return null;
 const ccw=shoelace(ring)>0;
 const offset=offsetRing(ring,distances,ccw);
 const loop=offset&&untangle(offset,ccw);
 return loop&&ringWithin(loop.ring,ring)&&area(loop.ring)>=minArea?loop:null;
}

/**
 * Mitred offset of every edge. A collapsed edge is removed and its neighbours are
 * re-intersected on their own offset lines. Building a neighbour's line to the next
 * surviving corner instead ran it along a chord of the ring, parallel to no street,
 * and cut the block short.
 */
function offsetRing(ring,distances,ccw){
 const n=ring.length;
 let live=ring.map((_,i)=>i);
 for(let pass=0;pass<6;pass++){
  const lines=live.map((idx,k)=>{
   const a=ring[idx],b=ring[(idx+1)%n];
   const e=unit(sub(b,a));
   if(len(e)<EPS)return null;
   // inward normal: left of the edge for a CCW ring
   const nrm=ccw?[-e[1],e[0]]:[e[1],-e[0]];
   const d=distances[idx]??0;
   return {p:[a[0]+nrm[0]*d,a[1]+nrm[1]*d],e};
  });
  const out=[],drop=[];
  for(let k=0;k<lines.length;k++){
   const prev=lines[(k-1+lines.length)%lines.length],cur=lines[k];
   if(!prev||!cur){out.push(null);continue;}
   const den=cross(prev.e,cur.e);
   if(Math.abs(den)<1e-7){
    // Two sides of one street meet at their midpoint. Two opposite sides (the edges
    // between them collapsed: a strip narrower than its streets) never meet, and the
    // midpoint put a corner off both offset lines, so a block's side was tagged with a
    // street it did not run along: the earlier of the two goes, and the next pass
    // meets the later one with the side before it.
    if(dot(prev.e,cur.e)<0)drop.push((k-1+lines.length)%lines.length);
    out.push([(prev.p[0]+cur.p[0])/2,(prev.p[1]+cur.p[1])/2]);
    continue;
   }
   const t=cross(sub(cur.p,prev.p),cur.e)/den;
   out.push([prev.p[0]+prev.e[0]*t,prev.p[1]+prev.e[1]*t]);
  }
  for(let k=0;k<out.length;k++){
   const a=out[k],b=out[(k+1)%out.length];
   if(!a||!b){drop.push(k);continue;}
   const orig=unit(sub(ring[(live[k]+1)%n],ring[live[k]]));
   if(dot(unit(sub(b,a)),orig)<0)drop.push(k);
  }
  if(!drop.length)return out.length<3?null:{ring:out,source:live};
  live=live.filter((_,k)=>!drop.includes(k));
  if(live.length<3)return null;
 }
 return null;
}

/** Do segments ab and cd cross at a point interior to both, by more than `tol` metres? */
export function crossesProperly(a,b,c,d,tol=1e-6){
 const side=(p,q,r)=>cross(sub(q,p),sub(r,p))/(dist(p,q)||1);
 const apart=(u,v)=>u>tol&&v<-tol||u<-tol&&v>tol;
 return apart(side(a,b,c),side(a,b,d))&&apart(side(c,d,a),side(c,d,b));
}

/**
 * Split a ring at its self-crossings and keep the largest simple loop wound the same
 * way as the ring it was offset from. Loops wound the other way are where the offset
 * folded over itself, and hold no land. Returns the input itself when it is simple.
 * Each piece of a split edge keeps the source of the edge it was cut from.
 */
function untangle(offset,ccw){
 const pending=[offset],loops=[];
 for(let guard=0;pending.length&&guard<64;guard++){
  const {ring,source}=pending.pop(),n=ring.length;
  let hit=null;
  for(let i=0;i<n&&!hit;i++)for(let j=i+2;j<n&&!hit;j++){
   if(i===0&&j===n-1)continue;
   const a=ring[i],b=ring[(i+1)%n],c=ring[j],d=ring[(j+1)%n];
   if(crossesProperly(a,b,c,d))hit={i,j,point:segmentIntersect(a,b,c,d).point};
  }
  if(!hit){loops.push({ring,source});continue;}
  const {i,j,point}=hit;
  pending.push(
   {ring:[point,...ring.slice(i+1,j+1)],source:[source[i],...source.slice(i+1,j),source[j]]},
   {ring:[point,...ring.slice(j+1),...ring.slice(0,i+1)],source:[source[j],...source.slice(j+1),...source.slice(0,i),source[i]]},
  );
 }
 let best=null;
 for(const loop of loops)if(loop.ring.length>=3&&(shoelace(loop.ring)>0)===ccw&&(!best||area(loop.ring)>area(best.ring)))best=loop;
 return best;
}

/** Is a simple ring inside another: no proper edge crossing and every corner inside. */
function ringWithin(inner,outer){
 for(let i=0;i<inner.length;i++)for(let j=0;j<outer.length;j++){
  if(crossesProperly(inner[i],inner[(i+1)%inner.length],outer[j],outer[(j+1)%outer.length]))return false;
 }
 return inner.every(p=>pointInRing(p,outer));
}

/** Douglas-Peucker. Used on the emergent outline and on wall runs. */
export function simplify(points,epsilon){
 if(points.length<3)return points.slice();
 const keep=new Uint8Array(points.length);keep[0]=keep[points.length-1]=1;
 const stack=[[0,points.length-1]];
 while(stack.length){
  const [lo,hi]=stack.pop();
  let far=-1,best=epsilon;
  for(let i=lo+1;i<hi;i++){
   const d=distToSegment(points[i],points[lo],points[hi]);
   if(d>best){best=d;far=i;}
  }
  if(far>=0){keep[far]=1;stack.push([lo,far],[far,hi]);}
 }
 return points.filter((_,i)=>keep[i]);
}

/**
 * Uniform grid over size-homogeneous items, built by counting sort.
 * Integer cell keys: the previous engine built "x,y" strings per query, which cost
 * about a million string allocations on a city.
 */
export class UniformGrid{
 constructor(cell,bounds){
  this.cell=Math.max(1e-3,cell);
  this.x0=bounds.x0;this.y0=bounds.y0;
  this.cols=Math.max(1,Math.ceil((bounds.x1-bounds.x0)/this.cell)+1);
  this.rows=Math.max(1,Math.ceil((bounds.y1-bounds.y0)/this.cell)+1);
  this.buckets=new Map();
 }
 key(ix,iy){return iy*this.cols+ix;}
 cellsOf(box){
  const ix0=Math.max(0,Math.floor((box.x0-this.x0)/this.cell)),iy0=Math.max(0,Math.floor((box.y0-this.y0)/this.cell));
  const ix1=Math.min(this.cols-1,Math.floor((box.x1-this.x0)/this.cell)),iy1=Math.min(this.rows-1,Math.floor((box.y1-this.y0)/this.cell));
  return {ix0,iy0,ix1,iy1};
 }
 insert(id,box){
  const {ix0,iy0,ix1,iy1}=this.cellsOf(box);
  for(let iy=iy0;iy<=iy1;iy++)for(let ix=ix0;ix<=ix1;ix++){
   const k=this.key(ix,iy),list=this.buckets.get(k);
   if(list)list.push(id);else this.buckets.set(k,[id]);
  }
 }
 query(box){
  const {ix0,iy0,ix1,iy1}=this.cellsOf(box),seen=new Set();
  for(let iy=iy0;iy<=iy1;iy++)for(let ix=ix0;ix<=ix1;ix++){
   const list=this.buckets.get(this.key(ix,iy));
   if(list)for(const id of list)seen.add(id);
  }
  return seen;
 }
}

export const boxesOverlap=(a,b)=>a.x0<=b.x1&&b.x0<=a.x1&&a.y0<=b.y1&&b.y0<=a.y1;

/** Do two rings overlap? Edge crossing, or either fully containing the other. */
export function ringsOverlap(a,b){
 for(let i=0;i<a.length;i++){
  const p=a[i],q=a[(i+1)%a.length];
  for(let j=0;j<b.length;j++){
   if(segmentIntersect(p,q,b[j],b[(j+1)%b.length]).kind!=='none')return true;
  }
 }
 return pointInRing(a[0],b)||pointInRing(b[0],a);
}
