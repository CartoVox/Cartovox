/* SPDX-License-Identifier: MIT
 * CartoVox settlement street graph: a planar embedding of the street network.
 *
 * This is the inversion at the centre of the rewrite. The old engine chose a
 * silhouette first and scattered buildings inside it, so every settlement was a blob
 * of confetti. Here the streets come first, the blocks are the faces of the street
 * graph, and the settlement's outline is whatever the built blocks add up to.
 *
 * A correct planar embedding is the whole contract. Two degeneracies will silently
 * corrupt the face walk downstream and are removed here rather than hoped away:
 * collinear overlapping edges (two half-edges at one node with identical angles),
 * and near-zero angles between edges (which produce sliver faces and unusable lots).
 */
import {pseudoAngle} from './cartovox-settlement-rng.js';
import {UniformGrid, bbox, dist, segmentIntersect, sub, unit, dot, pointInRing, EPS} from './cartovox-settlement-geom.js';
import {extractFaces} from './cartovox-settlement-faces.js';
import * as Det from './cartovox-settlement-math.js';

export const CLASS={ROYAL:6,MAIN:5,TOWN:4,LOCAL:3,ALLEY:2,QUAY:4,PATH:1};

/** The width between the house fronts a street of each rank keeps, in metres: a high
    road, a main street, a street, a lane, an alley and a footpath. Each rank is at least
    as wide as the one below it, so a plan's back lanes never come out wider than its
    streets nor its alleys as wide as its lanes, whatever line the planner drew them on. */
export const RANK_WIDTH={6:[9,16],5:[7,12],4:[5.5,7],3:[4,5],2:[2.5,3.5],1:[2,3]};
/** A street's width held to its rank's band. */
export function rankWidth(cls,width){
 const band=RANK_WIDTH[cls];
 return band?Math.min(band[1],Math.max(band[0],width)):width;
}

/** Union-find over node indices, for the snapping pass. */
class DisjointSet{
 constructor(n){this.parent=Array.from({length:n},(_,i)=>i);}
 find(i){let r=i;while(this.parent[r]!==r)r=this.parent[r];while(this.parent[i]!==r){const p=this.parent[i];this.parent[i]=r;i=p;}return r;}
 union(a,b){const ra=this.find(a),rb=this.find(b);if(ra!==rb)this.parent[Math.max(ra,rb)]=Math.min(ra,rb);}
}

export class PlanarGraph{
 constructor(){
  this.x=[];this.y=[];
  this.ea=[];this.eb=[];this.eclass=[];this.ewidth=[];this.emeta=[];
  this.csr=null;
 }
 get nodeCount(){return this.x.length;}
 get edgeCount(){return this.ea.length;}

 addNode(x,y){this.x.push(x);this.y.push(y);this.csr=null;return this.x.length-1;}
 addEdge(a,b,props={}){
  if(a===b)return -1;
  this.ea.push(a);this.eb.push(b);
  const cls=props.cls??CLASS.LOCAL,width=props.width??6;
  this.eclass.push(cls);
  // A street the author locked keeps its own width, and so do the plan's own outlines
  // (a district's frontage on its arterial, a shore); every other takes its rank's.
  this.ewidth.push(props.locked_id||props.boundary?width:rankWidth(cls,width));
  this.emeta.push(props);
  this.csr=null;
  return this.ea.length-1;
 }

 point(i){return [this.x[i],this.y[i]];}
 edgeOf(h){return h>>>1;}
 twin(h){return h^1;}
 fromNode(h){return (h&1)?this.eb[h>>>1]:this.ea[h>>>1];}
 toNode(h){return (h&1)?this.ea[h>>>1]:this.eb[h>>>1];}
 other(e,v){return this.ea[e]===v?this.eb[e]:this.ea[e];}

 /**
  * Compressed adjacency with each node's outgoing half-edges sorted by angle.
  * Ties break on edge length then edge id so the order is a total order: relying on
  * sort stability where a tiebreak would do is fragile.
  */
 buildCSR(){
  const n=this.nodeCount,m=this.edgeCount;
  const deg=new Int32Array(n+1);
  for(let e=0;e<m;e++){deg[this.ea[e]]++;deg[this.eb[e]]++;}
  const start=new Int32Array(n+1);
  for(let i=0;i<n;i++)start[i+1]=start[i]+deg[i];
  const cursor=Int32Array.from(start.subarray(0,n));
  const half=new Int32Array(2*m);
  for(let e=0;e<m;e++){half[cursor[this.ea[e]]++]=2*e;half[cursor[this.eb[e]]++]=2*e+1;}
  for(let v=0;v<n;v++){
   const lo=start[v],hi=start[v+1];
   if(hi-lo<2)continue;
   const slice=Array.from(half.subarray(lo,hi));
   slice.sort((p,q)=>{
    const pt=this.toNode(p),qt=this.toNode(q);
    const ka=pseudoAngle(this.x[pt]-this.x[v],this.y[pt]-this.y[v]);
    const kb=pseudoAngle(this.x[qt]-this.x[v],this.y[qt]-this.y[v]);
    if(ka!==kb)return ka-kb;
    const la=dist(this.point(v),this.point(pt)),lb=dist(this.point(v),this.point(qt));
    return la-lb||(p>>>1)-(q>>>1);
   });
   for(let k=0;k<slice.length;k++)half[lo+k]=slice[k];
  }
  const pos=new Int32Array(2*m);
  for(let i=0;i<half.length;i++)pos[half[i]]=i;
  this.csr={start,half,pos};
  return this.csr;
 }
 ensureCSR(){return this.csr||this.buildCSR();}

 degree(v){const {start}=this.ensureCSR();return start[v+1]-start[v];}

 /**
  * The face permutation: given half-edge h arriving at v, return the next half-edge
  * of the face lying to the LEFT of h.
  *
  * Arriving along h, the way back is twin(h). Taking the predecessor of twin(h) in
  * the counter-clockwise order at v is the sharpest available right turn, which is
  * what keeps the face on the left and traces bounded faces counter-clockwise.
  */
 next(h){
  const {start,half,pos}=this.ensureCSR();
  const t=h^1,v=this.fromNode(t);
  const lo=start[v],d=start[v+1]-lo;
  const p=pos[t]-lo;
  return half[lo+(p-1+d)%d];
 }

 /** Connected components by node, as an Int32Array label per node. */
 components(){
  const n=this.nodeCount,label=new Int32Array(n).fill(-1),{start,half}=this.ensureCSR();
  let count=0;
  for(let s=0;s<n;s++){
   if(label[s]>=0||start[s+1]===start[s])continue;
   const queue=[s];label[s]=count;
   while(queue.length){
    const v=queue.pop();
    for(let i=start[v];i<start[v+1];i++){
     const u=this.toNode(half[i]);
     if(label[u]<0){label[u]=count;queue.push(u);}
    }
   }
   count++;
  }
  return {label,count};
 }
}

/**
 * Split every segment at every crossing, so no two segments meet except at endpoints.
 * Grid-bucketed: a pair is tested only in the lowest cell both occupy, which avoids
 * duplicate work without allocating a seen-set.
 */
function planarise(segments,eps){
 if(!segments.length)return [];
 const boxes=segments.map(s=>bbox([s.a,s.b]));
 const all=bbox(segments.flatMap(s=>[s.a,s.b]));
 const mean=segments.reduce((n,s)=>n+dist(s.a,s.b),0)/segments.length;
 const grid=new UniformGrid(Math.max(2*mean,eps*4),{x0:all.x0-1,y0:all.y0-1,x1:all.x1+1,y1:all.y1+1});
 segments.forEach((_,i)=>grid.insert(i,boxes[i]));
 const cuts=segments.map(()=>[]);
 const overlaps=[];
 for(const list of grid.buckets.values()){
  for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){
   const a=list[i],b=list[j];
   if(a===b)continue;
   const sa=segments[a],sb=segments[b];
   const hit=segmentIntersect(sa.a,sa.b,sb.a,sb.b);
   if(hit.kind==='point'){
    const fixed=sa.props.locked_id||sb.props.locked_id,margin=fixed?1e-7:eps;
    if(hit.t>margin/dist(sa.a,sa.b)&&hit.t<1-margin/dist(sa.a,sa.b))cuts[a].push(hit.t);
    if(hit.u>margin/dist(sb.a,sb.b)&&hit.u<1-margin/dist(sb.a,sb.b))cuts[b].push(hit.u);
   }else if(hit.kind==='overlap'&&(hit.span[1]-hit.span[0])*dist(sa.a,sa.b)>1e-6){
    // Collinear overlap: record it so the shorter run can be dropped. Left alone it
    // puts two half-edges at identical angles on one node and the face walk breaks.
    // Two collinear pieces that only touch end to end (one straight street drawn in two
    // steps, a quay traced along a grid line) share a point, not a run: dropping one of
    // them broke every straight run of a traced quay in two.
    overlaps.push([a,b,hit.span]);
   }
  }
 }
 const dropped=new Set();
 for(const [a,b] of overlaps){
  if(dropped.has(a)||dropped.has(b))continue;
  const la=dist(segments[a].a,segments[a].b),lb=dist(segments[b].a,segments[b].b);
  if(segments[a].props.locked_id&&segments[b].props.locked_id)continue;
  dropped.add(segments[a].props.locked_id?b:segments[b].props.locked_id?a:la<lb?a:b)
 }
 const out=[];
 segments.forEach((s,i)=>{
  if(dropped.has(i))return;
  const ts=[0,...cuts[i].filter(t=>t>0&&t<1).sort((p,q)=>p-q),1];
  for(let k=0;k+1<ts.length;k++){
   const t0=ts[k],t1=ts[k+1];
   if(t1-t0<1e-9)continue;
   const a=[s.a[0]+(s.b[0]-s.a[0])*t0,s.a[1]+(s.b[1]-s.a[1])*t0];
   const b=[s.a[0]+(s.b[0]-s.a[0])*t1,s.a[1]+(s.b[1]-s.a[1])*t1];
   // A short piece is dropped where it is a stub past a street's last crossing, or a
   // sliver between two crossings; one that runs from a bend in its street to a crossing
   // is kept. Dropped, it cut its street there: a lane trimmed at a river ended in a
   // short last leg across the street beside it, lost that leg, and stopped 3 m short,
   // a dead end pruned with every block it closed.
   const free=(k===0&&s.first)||(k+2===ts.length&&s.last),between=k>0&&k+2<ts.length;
   if(dist(a,b)<(s.props.locked_id?1e-7:3*eps)&&(free||between))continue;
   out.push({a,b,props:s.props});
  }
 });
 return out;
}

/**
 * Merge endpoints closer than eps into one node. The 3x3 cell neighbourhood is
 * required, not an optimisation: two points 0.1 m apart either side of a cell
 * boundary would otherwise stay separate and leave the graph non-planar.
 */
function snapNodes(points,eps,fixed=[]){
 const set=new DisjointSet(points.length),buckets=new Map();
 const key=(ix,iy)=>ix+','+iy;
 points.forEach((p,i)=>{
  const ix=Math.floor(p[0]/eps),iy=Math.floor(p[1]/eps);
  for(let dx=-1;dx<=1;dx++)for(let dy=-1;dy<=1;dy++){
   for(const j of buckets.get(key(ix+dx,iy+dy))||[]){
    if(dist(points[i],points[j])<eps){
     // A fixed centreline can acquire junctions, but two distinct points on it
     // never collapse merely because the town's usual snap radius is larger.
     const ri=set.find(i),rj=set.find(j),fi=fixed[ri],fj=fixed[rj];
     if(fi&&fj&&dist(fi,fj)>1e-7)continue;
     set.union(i,j);if(fi||fj)fixed[set.find(i)]=fi||fj;
    }
   }
  }
  const k=key(ix,iy);
  if(buckets.has(k))buckets.get(k).push(i);else buckets.set(k,[i]);
 });
 const groups=new Map();
 points.forEach((p,i)=>{
  const r=set.find(i);
  if(groups.has(r))groups.get(r).push(i);else groups.set(r,[i]);
 });
 const nodeOf=new Int32Array(points.length),centres=[];
 for(const members of groups.values()){
  let sx=0,sy=0;
  for(const i of members){sx+=points[i][0];sy+=points[i][1];}
  const id=centres.length;
  centres.push(fixed[set.find(members[0])]||[sx/members.length,sy/members.length]);
  for(const i of members)nodeOf[i]=id;
 }
 return {nodeOf,centres};
}

/**
 * Build a planar graph from polylines.
 * `polylines` is [{pts, cls, width, ...}]. Everything else is derived.
 */
export function buildStreetGraph(polylines,options={}){
 const segments=[];
 for(const line of polylines){
  const pts=line.pts;
  for(let i=0;i+1<pts.length;i++){
   if(dist(pts[i],pts[i+1])<1e-6)continue;
   segments.push({a:pts[i],b:pts[i+1],props:line,first:i===0,last:i+2===pts.length});
  }
 }
 if(!segments.length)return new PlanarGraph();
 const mean=segments.reduce((n,s)=>n+dist(s.a,s.b),0)/segments.length;
 const eps=options.eps??Math.max(2,.02*mean);
 // A street's end is free unless another street ends there too (a quay that carries on
 // from where a lane was trimmed at the shore), or its own other end (a closed ring).
 const ends=new Map(),cell=p=>Math.floor(p[0]/eps)+','+Math.floor(p[1]/eps);
 for(const line of polylines)for(const [p,head] of [[line.pts[0],true],[line.pts.at(-1),false]])if(p){const k=cell(p);if(ends.has(k))ends.get(k).push([p,line,head]);else ends.set(k,[[p,line,head]]);}
 const shared=(p,line,head)=>{
  const ix=Math.floor(p[0]/eps),iy=Math.floor(p[1]/eps);
  for(let dx=-1;dx<=1;dx++)for(let dy=-1;dy<=1;dy++)for(const [q,other,end] of ends.get((ix+dx)+','+(iy+dy))||[])if((other!==line||end!==head)&&dist(p,q)<eps)return true;
  return false;
 };
 for(const s of segments){
  if(s.first&&shared(s.a,s.props,true))s.first=false;
  if(s.last&&shared(s.b,s.props,false))s.last=false;
 }

 // planarise and snap can each reintroduce work for the other: a snapped node may
 // migrate across an edge. Iterate until the crossing count stops falling.
 let pieces=segments,graph=null;
 for(let pass=0;pass<3;pass++){
  pieces=planarise(pieces,eps)
  const ends=[],fixed=[];
  for(const p of pieces){ends.push(p.a,p.b);fixed.push(p.props.locked_id?p.a:null,p.props.locked_id?p.b:null);}
  const {nodeOf,centres}=snapNodes(ends,eps,fixed);
  graph=new PlanarGraph();
  for(const c of centres)graph.addNode(c[0],c[1]);
  const seen=new Set();
  pieces.forEach((p,i)=>{
   const a=nodeOf[2*i],b=nodeOf[2*i+1];
   if(a===b)return;
   const key=Math.min(a,b)*centres.length+Math.max(a,b);
   if(seen.has(key))return;// parallel duplicate: keep the first, which is the wider class
   seen.add(key);
   graph.addEdge(a,b,p.props);
  });
  const remaining=countCrossings(graph,eps);
  if(remaining===0)break;
  pieces=graph.ea.map((a,e)=>({a:graph.point(a),b:graph.point(graph.eb[e]),props:graph.emeta[e]}));
 }
 mergeShallowAngles(graph,options.minAngle??18);
 return graph;
}

/** How many edge pairs still cross away from a shared node. Used as a convergence check. */
export function countCrossings(graph,eps=1e-6){
 const m=graph.edgeCount;
 if(!m)return 0;
 const boxes=[],all=bbox(graph.x.map((x,i)=>[x,graph.y[i]]));
 for(let e=0;e<m;e++)boxes.push(bbox([graph.point(graph.ea[e]),graph.point(graph.eb[e])]));
 const mean=boxes.reduce((n,b)=>n+Det.hypot(b.w,b.h),0)/m;
 const grid=new UniformGrid(Math.max(2*mean,1),{x0:all.x0-1,y0:all.y0-1,x1:all.x1+1,y1:all.y1+1});
 boxes.forEach((b,i)=>grid.insert(i,b));
 let count=0;
 for(const list of grid.buckets.values()){
  for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){
   const a=list[i],b=list[j];
   if(a>=b)continue;
   const shared=graph.ea[a]===graph.ea[b]||graph.ea[a]===graph.eb[b]||graph.eb[a]===graph.ea[b]||graph.eb[a]===graph.eb[b];
   if(shared)continue;
   const hit=segmentIntersect(graph.point(graph.ea[a]),graph.point(graph.eb[a]),graph.point(graph.ea[b]),graph.point(graph.eb[b]));
   if(hit.kind!=='none')count++;
  }
 }
 return count;
}

/**
 * Collapse edge pairs meeting at less than `degrees` at a node. Near-zero angles are
 * what produce sliver faces, and a sliver face becomes an unusable lot.
 */
function mergeShallowAngles(graph,degrees){
 const limit=Det.cos(degrees*Math.PI/180);
 const {start,half}=graph.ensureCSR();
 const drop=new Set();
 for(let v=0;v<graph.nodeCount;v++){
  const lo=start[v],hi=start[v+1];
  for(let i=lo;i<hi;i++)for(let j=i+1;j<hi;j++){
   const ha=half[i],hb=half[j];
   if(drop.has(ha>>>1)||drop.has(hb>>>1))continue;
   const pa=graph.point(graph.toNode(ha)),pb=graph.point(graph.toNode(hb)),p=graph.point(v);
   const ua=unit(sub(pa,p)),ub=unit(sub(pb,p));
   if(dot(ua,ub)<=limit)continue;
   const la=dist(p,pa),lb=dist(p,pb);
   // Where a street meets a quay or a bridge at a shallow angle both are kept: dropping
   // the quay opens every block along the water, and dropping the street cuts the town
   // off from its waterside (and from its bridge).
   const fixed=h=>graph.emeta[h>>>1]?.locked_id||['quay','bridge'].includes(graph.emeta[h>>>1]?.role);
   if(fixed(ha)||fixed(hb))continue;
   drop.add(la<lb?ha>>>1:hb>>>1);
  }
 }
 if(!drop.size)return graph;
 const keep=[...Array(graph.edgeCount).keys()].filter(e=>!drop.has(e));
 const ea=keep.map(e=>graph.ea[e]),eb=keep.map(e=>graph.eb[e]);
 const meta=keep.map(e=>graph.emeta[e]),cls=keep.map(e=>graph.eclass[e]),w=keep.map(e=>graph.ewidth[e]);
 graph.ea=ea;graph.eb=eb;graph.emeta=meta;graph.eclass=cls;graph.ewidth=w;graph.csr=null;
 return graph;
}

/**
 * Remove a street fragment that lies inside a face of another part of the network.
 *
 * A plan can come apart on an unlucky seed, and a loop left floating inside the rest of
 * the town is not a hole in the face around it: the face's ring runs outside the loop,
 * so that face's block covered the fragment's own blocks and both were built on. A block
 * is one ring with no holes, so of the enclosing part and the enclosed one the smaller
 * is dropped, with its dead-end spurs, and densification plans the face as a whole.
 * Parts side by side, such as two banks of a river, each keep their own outer face.
 */
export function dropEnclosed(graph,spurs=[]){
 const {label,count}=graph.components();
 if(count<2)return {graph,spurs};
 const {faces}=extractFaces(graph);
 const size=new Int32Array(count);
 for(let e=0;e<graph.edgeCount;e++)size[label[graph.ea[e]]]++;
 const drop=new Set();
 for(let c=0;c<count;c++){
  const v=label.indexOf(c),at=graph.point(v);
  for(const face of faces){
   const host=label[face.nodes[0]];
   if(host===c||!pointInRing(at,face.ring))continue;
   drop.add(size[c]<=size[host]?c:host);
   break;
  }
 }
 if(!drop.size)return {graph,spurs};
 const kept=new PlanarGraph(),remap=new Int32Array(graph.nodeCount).fill(-1),gone=new Set();
 for(let v=0;v<graph.nodeCount;v++)if(drop.has(label[v]))gone.add(graph.x[v]+','+graph.y[v]);
 for(let e=0;e<graph.edgeCount;e++){
  if(drop.has(label[graph.ea[e]]))continue;
  for(const v of [graph.ea[e],graph.eb[e]])if(remap[v]<0)remap[v]=kept.addNode(graph.x[v],graph.y[v]);
  const k=kept.addEdge(remap[graph.ea[e]],remap[graph.eb[e]],graph.emeta[e]);
  kept.eclass[k]=graph.eclass[e];kept.ewidth[k]=graph.ewidth[e];
 }
 // A spur chain hangs off the part it was pruned from; follow each chain to its tip.
 const key=p=>p[0]+','+p[1];
 let left=spurs;
 for(let changed=true;changed;){
  changed=false;
  left=left.filter(s=>{
   if(!gone.has(key(s.a))&&!gone.has(key(s.b)))return true;
   gone.add(key(s.a));gone.add(key(s.b));changed=true;return false;
  });
 }
 return {graph:kept,spurs:left};
}

/**
 * Keep only the town's own network: the connected part with the most street in it (the
 * one nearest `point`, the town's middle, where two are alike). Where water cuts a plan,
 * the streets stranded on a bank no bridge reaches are not part of the town: left in,
 * they became a fragment of houses with no way in. Choosing by nearness alone once kept
 * a stray length of quay and dropped the whole town.
 */
/** The graph with only the edges `keep(a, b, meta)` accepts (nodes renumbered). */
export function keepEdges(graph,keep){
 const kept=new PlanarGraph(),remap=new Int32Array(graph.nodeCount).fill(-1);
 for(let e=0;e<graph.edgeCount;e++){
  if(!keep(graph.point(graph.ea[e]),graph.point(graph.eb[e]),graph.emeta[e]||{}))continue;
  for(const v of [graph.ea[e],graph.eb[e]])if(remap[v]<0)remap[v]=kept.addNode(graph.x[v],graph.y[v]);
  const k=kept.addEdge(remap[graph.ea[e]],remap[graph.eb[e]],graph.emeta[e]);
  kept.eclass[k]=graph.eclass[e];kept.ewidth[k]=graph.ewidth[e];
 }
 return kept;
}

export function keepComponentNear(graph,point){
 const {label,count}=graph.components();
 if(count<2)return graph;
 const length=new Float64Array(count),near=new Float64Array(count).fill(Infinity);
 for(let e=0;e<graph.edgeCount;e++)length[label[graph.ea[e]]]+=Det.hypot(graph.x[graph.ea[e]]-graph.x[graph.eb[e]],graph.y[graph.ea[e]]-graph.y[graph.eb[e]]);
 for(let v=0;v<graph.nodeCount;v++)if(label[v]>=0)near[label[v]]=Math.min(near[label[v]],Det.hypot(graph.x[v]-point[0],graph.y[v]-point[1]));
 let keep=0;
 for(let c=1;c<count;c++)if(length[c]>length[keep]*1.05||length[c]>=length[keep]*.95&&near[c]<near[keep])keep=c;
 const kept=new PlanarGraph(),remap=new Int32Array(graph.nodeCount).fill(-1);
 for(let e=0;e<graph.edgeCount;e++){
  if(label[graph.ea[e]]!==keep)continue;
  for(const v of [graph.ea[e],graph.eb[e]])if(remap[v]<0)remap[v]=kept.addNode(graph.x[v],graph.y[v]);
  const k=kept.addEdge(remap[graph.ea[e]],remap[graph.eb[e]],graph.emeta[e]);
  kept.eclass[k]=graph.eclass[e];kept.ewidth[k]=graph.ewidth[e];
 }
 return kept;
}

/**
 * Strip the graph to its 2-core, returning the dead-end chains separately.
 *
 * Dead-end lanes are visually essential but they ruin face polygons: a face walk
 * traverses a pendant edge out and back, producing a zero-width slit in the ring.
 * They are removed here and re-attached to their owning block later as extra frontage,
 * which is how real back-alley plots get their access.
 */
export function pruneToCore(graph){
 const alive=new Uint8Array(graph.edgeCount).fill(1);
 const deg=new Int32Array(graph.nodeCount);
 for(let e=0;e<graph.edgeCount;e++){deg[graph.ea[e]]++;deg[graph.eb[e]]++;}
 const incident=Array.from({length:graph.nodeCount},()=>[]);
 for(let e=0;e<graph.edgeCount;e++){incident[graph.ea[e]].push(e);incident[graph.eb[e]].push(e);}
 const queue=[];
 for(let v=0;v<graph.nodeCount;v++)if(deg[v]===1)queue.push(v);
 const spurs=[];
 while(queue.length){
  const v=queue.pop();
  if(deg[v]!==1)continue;
  const e=incident[v].find(id=>alive[id]);
  if(e===undefined)continue;
  const u=graph.other(e,v);
  alive[e]=0;deg[v]--;deg[u]--;
  spurs.push({edge:e,tip:v,attach:u,a:graph.point(graph.ea[e]),b:graph.point(graph.eb[e]),props:graph.emeta[e]});
  if(deg[u]===1)queue.push(u);
 }
 if(!spurs.length)return {graph,spurs};
 const core=new PlanarGraph();
 const remap=new Int32Array(graph.nodeCount).fill(-1);
 for(let e=0;e<graph.edgeCount;e++){
  if(!alive[e])continue;
  for(const v of [graph.ea[e],graph.eb[e]]){
   if(remap[v]<0)remap[v]=core.addNode(graph.x[v],graph.y[v]);
  }
  core.addEdge(remap[graph.ea[e]],remap[graph.eb[e]],graph.emeta[e]);
 }
 return {graph:core,spurs};
}
