/* SPDX-License-Identifier: MIT
 * CartoVox city underground (1.0.2): the level beneath a city's streets.
 *
 * A town of any age had a second plan under its first. Its main streets carried vaulted
 * sewers down to the river or the sea; its squares and temples stood over cisterns that
 * caught the rain off their roofs; its oldest churches and burial grounds had catacombs
 * dug under them; and somewhere a smugglers' tunnel ran from the harbour or the town wall
 * to the cellar of an inn or a warehouse. This module lays that level out from the city
 * document alone, so the same city always has the same underground:
 *
 *  - Sewers follow the city's high roads and main streets (and a small town's lanes) and
 *    only ever fall towards an outfall. Each run's invert (the floor of the vault) is kept
 *    at least SEWER_FALL a metre lower downstream, at least MIN_COVER_M under the street
 *    and at most MAX_DEPTH_M, as water mains are held to their grade line
 *    (cartovox-settlement-conduits.js). Outfalls are where a sewered street comes down to
 *    the sea, a river or a lake; a dry town drains to ditches beyond its lowest edge.
 *  - Cisterns stand under the squares, market places and the larger temples.
 *  - Catacombs are dug under the old town's churches, abbeys and the burial grounds.
 *  - Smugglers' tunnels run from the harbour, the quays or a town gate to an inn or a
 *    warehouse.
 *  - Links are where the two levels meet: manholes along the sewers, stairs down into
 *    the cisterns and catacombs, trapdoors at a tunnel's ends, and the outfalls.
 *
 * Everything is in frame metres, rounded to a decimetre. Randomness is a pure function
 * of the city's seed and each feature's own id (cartovox-settlement-rng.js), so a plan
 * whose streets did not move keeps its underground. Nothing here plans, draws or touches
 * a page; city-underground.js shows it and the export makes its scene.
 */
import {decodeChunk,featureId} from './cartovox-city-doc.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';
import {inferGates,wallLines} from './cartovox-city-art-works.js';
import {HEAD_LOSS} from './cartovox-settlement-conduits.js';
import {streams,fnv1a,hash32} from './cartovox-settlement-rng.js';
import * as Det from './cartovox-settlement-math.js';

export const UNDERGROUND_FORMAT='cartovox-city-underground';
export const UNDERGROUND_VERSION=1;
/** The parts of the underground an author can show or hide, in drawing order. */
export const UNDERGROUND_FEATURES=['sewers','cisterns','catacombs','tunnels'];

/** A sewer falls at least this much a metre towards its outfall: twice a water main's
    head loss, the least an old brick sewer was laid to. */
export const SEWER_FALL=2*HEAD_LOSS;
/** The least earth over a sewer's floor, metres. */
export const MIN_COVER_M=1.5;
/** The deepest a sewer is dug, metres below the street. */
export const MAX_DEPTH_M=8;
/** Vault widths: a main sewer a man walks upright in, a branch he stoops in. */
export const SEWER_WIDTH={main:2.4,branch:1.2};
/* Below this many people a place is a village: one drain down its main street. */
const VILLAGE_PEOPLE=1000;
/* A manhole at most this far apart along a sewer, metres. */
const MANHOLE_EVERY_M=110;
/* The most nodes a sewer graph is built from: past it only the high roads are sewered. */
const MAX_NODES=60000;

const round=v=>Math.round(v*10)/10;
const pt=p=>[round(p[0]),round(p[1])];
const hyp=(a,b)=>Det.hypot(b[0]-a[0],b[1]-a[1]);

/* ---- what the city holds ------------------------------------------------------ */

/* The decoded chunks of a document, in its own district order: [{district, type, chunk}]. */
function chunksOf(doc){
 const out=[];
 for(const d of doc.header.plan.districts){
  const bytes=doc.chunks.get(d.id);
  if(bytes)out.push({district:d.id,type:d.type,chunk:doc.decoded?.get?.(d.id)||decodeChunk(bytes)});
 }
 return out;
}
function ringAt(t,i,ox,oy){
 const ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 return ring;
}
function middle(ring){
 let x=0,y=0;
 for(const p of ring){x+=p[0];y+=p[1];}
 return [x/ring.length,y/ring.length];
}
function ringArea(ring){
 let a=0;
 for(let i=0;i<ring.length;i++){const p=ring[i],q=ring[(i+1)%ring.length];a+=p[0]*q[1]-q[0]*p[1];}
 return Math.abs(a)/2;
}

/**
 * A key that changes whenever what the underground is laid from changes: the city's seed,
 * every district's chunk, its ground and its squares and landmarks. A saved underground
 * whose key no longer matches its city is laid again.
 */
export function undergroundKey(header){
 const parts=[String(header.seed>>>0),header.terrain?.cols,header.terrain?.rows,JSON.stringify(header.terrain?.origin||[]),
  ...(header.plan?.districts||[]).map(d=>`${d.id}:${d.sha256}`),
  JSON.stringify(header.intent?.plazas||[]),JSON.stringify(header.intent?.landmarks||[]),JSON.stringify(header.plan?.harbours||[]),
  JSON.stringify((header.plan?.walls||[]).map(w=>w.id))];
 const text=parts.join('|');
 // Two independent 32-bit digests: a key, not a security hash.
 return fnv1a(text).toString(16).padStart(8,'0')+hash32(fnv1a(text)^text.length).toString(16).padStart(8,'0');
}

/** Whether a header's saved underground still belongs to its plan. */
export function undergroundFresh(header){
 const u=header?.underground;
 return !!u&&u.version===UNDERGROUND_VERSION&&u.plan_key===undergroundKey(header);
}

/** The parts the author has hidden (header.author.underground.hidden). */
export function hiddenParts(header){
 const list=header?.author?.underground?.hidden;
 return new Set(Array.isArray(list)?list.filter(x=>UNDERGROUND_FEATURES.includes(x)):[]);
}

/* ---- sewers ------------------------------------------------------------------- */

/* The streets that carry sewers, as a graph: nodes (x, y, ground height) and edges. */
function streetGraph(views,field,population){
 const wanted=views.reduce((n,v)=>n+v.chunk.streets.count,0)>MAX_NODES/3?new Set(['royal','main']):new Set(['royal','main','town']);
 const collect=classes=>{
  const lines=[];
  for(const v of views){
   const t=v.chunk.streets,[ox,oy]=v.chunk.origin,cls=v.chunk.enums['streets.class'],roles=v.chunk.enums['streets.role'];
   for(let i=0;i<t.count;i++){
    const role=roles[t.role[i]];
    if(role==='bridge'||role==='approach'||!classes.has(cls[t.class[i]]))continue;
    lines.push({points:ringAt(t,i,ox,oy),cls:cls[t.class[i]],id:featureId(v.district,'streets',t.serial[i])});
   }
  }
  return lines;
 };
 let lines=collect(wanted);
 // A small town's lanes are its streets: it drains them too. A village has a drain down
 // its main street at most.
 const length=lines.reduce((s,l)=>s+l.points.slice(1).reduce((m,p,k)=>m+hyp(l.points[k],p),0),0);
 if(population<VILLAGE_PEOPLE)lines=collect(new Set(['royal','main']));
 else if(length<600||population<1500)lines=collect(new Set([...wanted,'local']));
 const key=(x,y)=>`${Math.round(x*2)}|${Math.round(y*2)}`;
 const index=new Map(),nodes=[],edges=[];
 const nodeAt=p=>{
  const k=key(p[0],p[1]);
  let n=index.get(k);
  if(n===undefined){
   n=nodes.length;index.set(k,n);
   nodes.push({x:p[0],y:p[1],z:field?field.heightAt(p):0,edges:[]});
  }
  return n;
 };
 for(const line of lines){
  const main=line.cls==='royal'||line.cls==='main';
  for(let k=1;k<line.points.length;k++){
   const a=nodeAt(line.points[k-1]),b=nodeAt(line.points[k]);
   if(a===b)continue;
   const e=edges.length;
   edges.push({a,b,len:hyp(line.points[k-1],line.points[k]),main,street:line.id});
   nodes[a].edges.push(e);nodes[b].edges.push(e);
  }
 }
 return {nodes,edges};
}

/* Where a sewered street comes down to open water: [{node, into, body}], spread apart. */
function waterOutfalls(graph,field,reserve){
 if(!field?.water?.length)return [];
 const found=[];
 const reach=[0,8,16,28];
 graph.nodes.forEach((n,i)=>{
  if(field.isWet([n.x,n.y]))return;
  for(const r of reach.slice(1)){
   let hit=null;
   for(let k=0;k<8&&!hit;k++){
    const a=k*Math.PI/4,q=[n.x+r*Det.cos(a),n.y+r*Det.sin(a)];
    const body=field.waterAt(q);
    if(body&&body.kind!=='salt')hit=body;
   }
   if(hit){found.push({node:i,into:hit.kind==='canal'||hit.kind==='pond'?'river':hit.kind,body:hit.id??null,dist:r});return;}
  }
 });
 // The lowest first, then the nearest the water; each at least 160 m from the last.
 found.sort((p,q)=>graph.nodes[p.node].z-graph.nodes[q.node].z||p.dist-q.dist
  ||graph.nodes[p.node].x-graph.nodes[q.node].x||graph.nodes[p.node].y-graph.nodes[q.node].y);
 const kept=[];
 for(const f of found){
  const n=graph.nodes[f.node];
  if(kept.some(k=>Det.hypot(graph.nodes[k.node].x-n.x,graph.nodes[k.node].y-n.y)<160)){reserve.push(f);continue;}
  kept.push(f);
  if(kept.length>=24)break;
 }
 return kept;
}

/**
 * The sewers' flow over the street graph from its outfalls: every node a sewer reaches
 * has a parent one step nearer its outfall and an invert (floor height) that only falls
 * from it towards the outfall. A multi-source shortest-path over street length, an edge
 * taken only where the water can run down it.
 */
function flow(graph,outfalls){
 const n=graph.nodes.length;
 const dist=new Float64Array(n).fill(Infinity),invert=new Float64Array(n).fill(NaN),parent=new Int32Array(n).fill(-1),via=new Int32Array(n).fill(-1),root=new Int32Array(n).fill(-1);
 // A binary heap of [distance, node].
 const heap=[];
 const push=(d,i)=>{heap.push([d,i]);let k=heap.length-1;while(k>0){const p=(k-1)>>1;if(heap[p][0]<=heap[k][0])break;[heap[p],heap[k]]=[heap[k],heap[p]];k=p;}};
 const pop=()=>{const top=heap[0],last=heap.pop();if(heap.length){heap[0]=last;let k=0;for(;;){const l=2*k+1,r=l+1;let m=k;if(l<heap.length&&heap[l][0]<heap[m][0])m=l;if(r<heap.length&&heap[r][0]<heap[m][0])m=r;if(m===k)break;[heap[m],heap[k]]=[heap[k],heap[m]];k=m;}}return top;};
 outfalls.forEach((o,k)=>{
  const node=graph.nodes[o.node];
  dist[o.node]=0;invert[o.node]=node.z-MAX_DEPTH_M;root[o.node]=k;
  push(0,o.node);
 });
 while(heap.length){
  const [d,i]=pop();
  if(d>dist[i])continue;
  for(const e of graph.nodes[i].edges){
   const edge=graph.edges[e],j=edge.a===i?edge.b:edge.a,nj=graph.nodes[j];
   // Upstream of i, the floor stands higher by the fall, and no deeper than the deepest dig.
   const floor=Math.max(invert[i]+SEWER_FALL*edge.len,nj.z-MAX_DEPTH_M);
   if(floor>nj.z-MIN_COVER_M)continue;
   const next=d+edge.len;
   if(next<dist[j]-1e-9){
    dist[j]=next;invert[j]=floor;parent[j]=i;via[j]=e;root[j]=root[i];
    push(next,j);
   }
  }
 }
 return {dist,invert,parent,via,root};
}

/* The dry graph's ditch outfall: the lowest node at the edge of what no sewer reaches. */
function ditchFor(graph,reached){
 let best=-1;
 graph.nodes.forEach((node,i)=>{
  if(reached[i]||!node.edges.length)return;
  const edgeNode=node.edges.length===1;
  if(best<0)best=i;
  const b=graph.nodes[best],bEdge=b.edges.length===1;
  if(edgeNode!==bEdge?edgeNode:node.z<b.z-1e-9||(Math.abs(node.z-b.z)<=1e-9&&i<best))best=i;
 });
 return best;
}

/* Sewer runs: the tree's edges joined into lines from each junction or head down to the
   next junction or outfall, by rank. */
function sewerRuns(graph,f){
 const n=graph.nodes.length,children=Array.from({length:n},()=>[]);
 for(let j=0;j<n;j++)if(f.parent[j]>=0)children[f.parent[j]].push(j);
 // How much street drains through each node: a run carrying a kilometre of streets is a main.
 const order=[...Array(n).keys()].filter(j=>Number.isFinite(f.dist[j])).sort((a,b)=>f.dist[b]-f.dist[a]||a-b);
 const carried=new Float64Array(n);
 for(const j of order)if(f.parent[j]>=0)carried[f.parent[j]]+=carried[j]+graph.edges[f.via[j]].len;
 const rank=j=>graph.edges[f.via[j]].main||carried[j]>=900?'main':'branch';
 const runs=[];
 const starts=order.filter(j=>f.parent[j]>=0&&(children[j].length!==1||rank(children[j][0])!==rank(j)));
 for(const start of starts){
  const kind=rank(start),points=[start];
  let j=start;
  while(f.parent[j]>=0){
   const p=f.parent[j];
   points.push(p);
   if(f.parent[p]<0||children[p].length!==1||rank(p)!==kind)break;
   j=p;
  }
  runs.push({kind,nodes:points});
 }
 return {runs,carried};
}

function laySewers(views,field,header){
 const graph=streetGraph(views,field,header.population?.placed||0);
 if(!graph.edges.length)return {sewers:[],outfalls:[],manholes:[],graph,flow:null};
 const reserve=[],outfalls=waterOutfalls(graph,field,reserve);
 let f=flow(graph,outfalls);
 // What water no outfall reaches drains to a ditch at its lowest edge, a few at most.
 for(let k=0;k<12;k++){
  const reached=f.dist.map(Number.isFinite);
  const unreached=graph.edges.filter(e=>!reached[e.a]&&!reached[e.b]).reduce((s,e)=>s+e.len,0);
  if(unreached<150)break;
  // Two banks can be less than 160 m apart but disconnected underground.
  // Before digging a ditch, relax the spacing for a real outlet on the
  // unserved bank. Keep the same cap on outlets and the same fall limits.
  const wet=outfalls.length<24&&reserve.find(o=>!reached[o.node]);
  if(wet){
   outfalls.push(wet);
   f=flow(graph,outfalls);
   continue;
  }
  const ditch=ditchFor(graph,reached);
  if(ditch<0)break;
  outfalls.push({node:ditch,into:'ditch',body:null,dist:0});
  f=flow(graph,outfalls);
 }
 const {runs}=sewerRuns(graph,f);
 const sewers=runs.map((run,i)=>({id:`sewer-${i+1}`,kind:run.kind,width:SEWER_WIDTH[run.kind],
  points:run.nodes.map(j=>pt([graph.nodes[j].x,graph.nodes[j].y])),inverts:run.nodes.map(j=>round(f.invert[j])),
  outfall:`outfall-${f.root[run.nodes.at(-1)]+1}`}));
 // Runs in a stable order: mains first, then by their first point.
 const order=sewers.map((s,i)=>i).sort((a,b)=>(sewers[a].kind===sewers[b].kind?0:sewers[a].kind==='main'?-1:1)||sewers[a].points[0][0]-sewers[b].points[0][0]||sewers[a].points[0][1]-sewers[b].points[0][1]||a-b);
 const sorted=order.map((i,k)=>({...sewers[i],id:`sewer-${k+1}`}));
 const used=new Set(f.root.filter(r=>r>=0));
 const outs=outfalls.map((o,k)=>({id:`outfall-${k+1}`,point:pt([graph.nodes[o.node].x,graph.nodes[o.node].y]),into:o.into,...(o.body?{body:String(o.body)}:{}),
  invert:round(f.invert[o.node])})).filter((_o,k)=>used.has(k));
 // Manholes: at every junction of mains and branches, and along a run at most MANHOLE_EVERY_M apart.
 const manholes=[],placed=[];
 const near=p=>placed.some(q=>Det.hypot(q[0]-p[0],q[1]-p[1])<25);
 for(const s of sorted){
  let since=0;
  for(let k=0;k<s.points.length;k++){
   if(k)since+=hyp(s.points[k-1],s.points[k]);
   const head=k===0,ends=k===s.points.length-1;
   if((head||since>=MANHOLE_EVERY_M)&&!ends&&!near(s.points[k])){manholes.push({point:s.points[k],sewer:s.id});placed.push(s.points[k]);since=0;}
  }
 }
 return {sewers:sorted,outfalls:outs,manholes,graph,flow:f};
}

/* ---- the places above ------------------------------------------------------------ */

/* Squares, market places, temples, churches, abbeys, inns, warehouses and burial ground,
   read from the chunks and the author's plan. */
function placesAbove(views,header){
 const out={squares:[],temples:[],burial:[],inns:[],stores:[],quays:[]};
 for(const p of header.intent?.plazas||[]){
  const at=p.point||p.at;
  if(Array.isArray(at))out.squares.push({id:String(p.id),at:[at[0],at[1]],size:Number(p.size)||60});
 }
 for(const l of header.intent?.landmarks||[]){
  const at=l.point||l.at;
  if(!Array.isArray(at))continue;
  if(['cathedral','temple','cemetery','abbey'].includes(l.kind))(l.kind==='cemetery'?out.burial:out.temples).push({id:String(l.id),at:[at[0],at[1]],size:l.kind==='cathedral'?80:40,old:true});
 }
 const oldDistricts=new Set((header.plan?.districts||[]).filter(d=>d.type==='old-town'||d.type==='town'||d.type==='civic'||d.era===0).map(d=>d.id));
 for(const v of views){
  const c=v.chunk,[ox,oy]=c.origin,wards=c.enums['blocks.ward']||[],kinds=c.enums['buildings.kind']||[],roles=c.enums['streets.role']||[];
  const bl=c.blocks;
  for(let i=0;i<bl.count;i++){
   const ward=wards[bl.ward[i]];
   if(ward!=='market'&&ward!=='cemetery'&&ward!=='temple')continue;
   const ring=ringAt(bl,i,ox,oy),area=ringArea(ring);
   const item={id:featureId(v.district,'blocks',bl.serial[i]),at:middle(ring),size:Math.sqrt(area),old:oldDistricts.has(v.district)};
   if(ward==='market'&&area>=400)out.squares.push(item);
   else if(ward==='cemetery')out.burial.push(item);
  }
  if(v.type==='cemetery'&&bl.count){
   const ring=ringAt(bl,0,ox,oy);
   out.burial.push({id:featureId(v.district,'blocks',bl.serial[0]),at:middle(ring),size:Math.sqrt(ringArea(ring)),old:false});
  }
  const b=c.buildings;
  for(let i=0;i<b.count;i++){
   const kind=kinds[b.kind[i]];
   if(kind!=='church'&&kind!=='abbey'&&kind!=='inn'&&kind!=='warehouse'&&kind!=='works')continue;
   const ring=ringAt(b,i,ox,oy),item={id:featureId(v.district,'buildings',b.serial[i]),at:middle(ring),size:Math.sqrt(ringArea(ring)),old:oldDistricts.has(v.district)||kind==='abbey'};
   if(kind==='church'||kind==='abbey')out.temples.push(item);
   else if(kind==='inn')out.inns.push(item);
   else out.stores.push(item);
  }
  const s=c.streets;
  for(let i=0;i<s.count;i++)if(roles[s.role[i]]==='quay'){
   const line=ringAt(s,i,ox,oy);
   out.quays.push({id:featureId(v.district,'streets',s.serial[i]),at:middle(line)});
  }
 }
 // Larger first, then by id: the order every later choice is made in.
 for(const list of Object.values(out))list.sort((p,q)=>(q.size||0)-(p.size||0)||(p.id<q.id?-1:p.id>q.id?1:0));
 return out;
}

/* Keep places at least `gap` metres from each other and from `taken`, up to `count`. */
function spread(list,gap,count,taken=[]){
 const kept=[];
 for(const p of list){
  if(kept.length>=count)break;
  if([...taken,...kept].some(q=>Det.hypot(q.at[0]-p.at[0],q.at[1]-p.at[1])<gap))continue;
  kept.push(p);
 }
 return kept;
}

/* A rectangle of half sides hw, hd round c, turned by angle a. */
function box(c,hw,hd,a){
 const ca=Det.cos(a),sa=Det.sin(a);
 return [[-hw,-hd],[hw,-hd],[hw,hd],[-hw,hd]].map(([u,v])=>pt([c[0]+u*ca-v*sa,c[1]+u*sa+v*ca]));
}

/* ---- cisterns ------------------------------------------------------------------ */

function layCisterns(places,s,population){
 const count=Math.max(1,Math.min(16,1+Math.floor(population/9000)));
 const candidates=[...places.squares.map(p=>({...p,over:'square'})),...places.temples.filter(p=>p.size>=14).map(p=>({...p,over:'temple'}))];
 return spread(candidates,140,count).map((p,i)=>{
  const rng=s.streamFor('cistern',fnv1a(p.id));
  const w=Math.max(8,Math.min(34,(p.size||30)*.45))*(0.85+.3*rng()),d=w*(0.6+.35*rng()),angle=rng()*Math.PI;
  // Pillars on a 4 m grid holding up the vault.
  const pillars=[],ca=Det.cos(angle),sa=Det.sin(angle),cols=Math.max(1,Math.floor(w/4)-1),rows=Math.max(1,Math.floor(d/4)-1);
  for(let r=0;r<rows;r++)for(let k=0;k<cols;k++){
   const u=(k-(cols-1)/2)*4,v=(r-(rows-1)/2)*4;
   pillars.push(pt([p.at[0]+u*ca-v*sa,p.at[1]+u*sa+v*ca]));
  }
  const stair=pt([p.at[0]+(w/2-1.5)*ca,p.at[1]+(w/2-1.5)*sa]);
  return {id:`cistern-${i+1}`,over:p.over,of:p.id,centre:pt(p.at),ring:box(p.at,w/2,d/2,angle),pillars,stair,depth_m:round(4+3*rng())};
 });
}

/* ---- catacombs ------------------------------------------------------------------ */

/* Galleries on a jittered lattice round an anchor, joined as a seeded spanning tree with a
   few loops, and burial chambers at some of its ends. */
function catacombAt(anchor,radius,rng){
 const step=7,cells=Math.max(2,Math.floor(radius/step));
 const nodes=[],at=new Map();
 for(let j=-cells;j<=cells;j++)for(let i=-cells;i<=cells;i++){
  if(i*i+j*j>cells*cells)continue;
  const jitter=()=>(rng()-.5)*step*.35;
  at.set(`${i}|${j}`,nodes.length);
  nodes.push({i,j,p:pt([anchor[0]+i*step+jitter(),anchor[1]+j*step+jitter()])});
 }
 const start=at.get('0|0');
 const inTree=new Set([start]),frontier=[],galleries=[];
 const offer=k=>{for(const [di,dj] of [[1,0],[-1,0],[0,1],[0,-1]]){const n=at.get(`${nodes[k].i+di}|${nodes[k].j+dj}`);if(n!==undefined&&!inTree.has(n))frontier.push([k,n]);}};
 offer(start);
 // Not every cell is dug: the tree stops at about two thirds of the ground.
 const target=Math.max(4,Math.round(nodes.length*.66));
 while(frontier.length&&inTree.size<target){
  const pick=Math.floor(rng()*frontier.length),[from,to]=frontier.splice(pick,1)[0];
  if(inTree.has(to))continue;
  inTree.add(to);galleries.push([nodes[from].p,nodes[to].p]);offer(to);
 }
 // A few loops, so a party can be cut off and come round again.
 const tree=[...inTree];
 for(let k=0;k<Math.max(1,Math.round(tree.length/12));k++){
  const a=tree[Math.floor(rng()*tree.length)],nb=at.get(`${nodes[a].i+1}|${nodes[a].j}`);
  if(nb!==undefined&&inTree.has(nb)&&!galleries.some(([p,q])=>(p===nodes[a].p&&q===nodes[nb].p)||(q===nodes[a].p&&p===nodes[nb].p)))galleries.push([nodes[a].p,nodes[nb].p]);
 }
 const degree=new Map();
 for(const [p,q] of galleries){degree.set(p,(degree.get(p)||0)+1);degree.set(q,(degree.get(q)||0)+1);}
 const ends=tree.filter(k=>degree.get(nodes[k].p)===1&&k!==start);
 const chambers=ends.filter(()=>rng()<.45).slice(0,8).map(k=>box(nodes[k].p,2.2+rng()*1.3,1.8+rng(),rng()*Math.PI));
 return {galleries,chambers,stair:nodes[start].p};
}

function layCatacombs(places,s,population){
 const count=population<600?0:Math.max(1,Math.min(5,Math.round(Math.log10(Math.max(10,population))-2)));
 const candidates=[...places.burial.map(p=>({...p,under:'burial ground',w:3})),...places.temples.filter(p=>p.old).map(p=>({...p,under:'temple',w:2})),
  ...places.temples.filter(p=>!p.old).map(p=>({...p,under:'temple',w:1}))].sort((p,q)=>q.w-p.w||(q.size||0)-(p.size||0)||(p.id<q.id?-1:1));
 return spread(candidates,320,count).map((p,i)=>{
  const rng=s.streamFor('catacomb',fnv1a(p.id));
  const radius=Math.max(22,Math.min(70,(p.size||30)*1.1));
  const made=catacombAt(p.at,radius,rng);
  return {id:`catacomb-${i+1}`,under:p.under,of:p.id,centre:pt(p.at),...made};
 });
}

/* ---- smugglers' tunnels ------------------------------------------------------------ */

function layTunnels(places,s,header,views,population,field){
 const starts=[];
 for(const h of header.plan?.harbours||[]){
  const at=h.point||h.at;
  if(Array.isArray(at))starts.push({id:String(h.id),from:'harbour',at:[at[0],at[1]]});
 }
 for(const q of places.quays.slice(0,4))starts.push({id:q.id,from:'quay',at:q.at});
 for(const wall of wallLines(header))inferGates(wall,views).forEach((g,k)=>starts.push({id:`${wall.id}:gate:${k}`,from:'gate',at:g}));
 // An inn's cellar first, then a warehouse or a workshop's yard.
 const targets=[...places.inns.map(p=>({...p,to:'inn'})),...places.stores.map(p=>({...p,to:'warehouse'}))];
 if(!starts.length||!targets.length)return [];
 const count=Math.max(1,Math.min(4,Math.round(population/15000)+1));
 const out=[],used=new Set();
 const ordered=spread(starts,200,starts.length);
 for(const start of ordered){
  if(out.length>=count)break;
  // Dug through dry ground: a tunnel does not run under a river or the harbour's water.
  const dry=b=>{
   if(!field?.water?.length)return true;
   const d=Det.hypot(b[0]-start.at[0],b[1]-start.at[1]),n=Math.max(1,Math.ceil(d/6));
   // A quay's tunnel starts at the water's edge: its first few metres are not counted.
   for(let k=1;k<n;k++)if(k*d/n>14&&field.isWet([start.at[0]+(b[0]-start.at[0])*k/n,start.at[1]+(b[1]-start.at[1])*k/n]))return false;
   return true;
  };
  const target=targets.filter(t=>!used.has(t.id)).map(t=>({t,d:Det.hypot(t.at[0]-start.at[0],t.at[1]-start.at[1])}))
   .filter(x=>x.d>=60&&x.d<=900).sort((a,b)=>a.d-b.d||(a.t.id<b.t.id?-1:1)).find(x=>dry(x.t.at));
  if(!target)continue;
  used.add(target.t.id);
  const rng=s.streamFor('tunnel',fnv1a(start.id));
  const a=start.at,b=target.t.at,len=target.d,bends=Math.max(2,Math.min(6,Math.round(len/70)));
  const nx=-(b[1]-a[1])/len,ny=(b[0]-a[0])/len,points=[pt(a)];
  for(let k=1;k<bends;k++){
   const f=k/bends,off=(rng()-.5)*Math.min(40,len*.18);
   points.push(pt([a[0]+(b[0]-a[0])*f+nx*off,a[1]+(b[1]-a[1])*f+ny*off]));
  }
  points.push(pt(b));
  out.push({id:`tunnel-${out.length+1}`,from:start.from,of:start.id,to:target.t.to,into:target.t.id,width:1.2,points});
 }
 return out;
}

/* ---- the whole level --------------------------------------------------------------- */

/**
 * The underground of a city document ({header, chunks: Map, terrainFiles, terrain?}).
 * Returns {format, version, plan_key, sewers, outfalls, cisterns, catacombs, tunnels,
 * links, stats}. A sketch, or a castle on its own, has none.
 */
export function planUnderground(doc){
 const header=doc.header,population=header.population?.placed||header.population?.target||0;
 const field=doc.terrain||(doc.terrainFiles?.height?fieldFromDocument(header.terrain,doc.terrainFiles.height,doc.terrainFiles.water):null);
 const views=chunksOf(doc);
 const s=streams(header.seed>>>0);
 const {sewers,outfalls,manholes}=laySewers(views,field,header);
 const places=placesAbove(views,header);
 const cisterns=layCisterns(places,s,population);
 const catacombs=layCatacombs(places,s,population);
 const tunnels=layTunnels(places,s,header,views,population,field);
 const links=[
  ...manholes.map((m,i)=>({id:`manhole-${i+1}`,kind:'manhole',point:m.point,part:'sewers',of:m.sewer})),
  ...outfalls.map(o=>({id:`${o.id}-mouth`,kind:'outfall',point:o.point,part:'sewers',of:o.id})),
  ...cisterns.map(c=>({id:`${c.id}-stair`,kind:'stair',point:c.stair,part:'cisterns',of:c.id})),
  ...catacombs.map(c=>({id:`${c.id}-stair`,kind:'stair',point:c.stair,part:'catacombs',of:c.id})),
  ...tunnels.flatMap(t=>[{id:`${t.id}-in`,kind:'trapdoor',point:t.points[0],part:'tunnels',of:t.id},{id:`${t.id}-out`,kind:'trapdoor',point:t.points.at(-1),part:'tunnels',of:t.id}]),
 ];
 const length=list=>Math.round(list.reduce((sum,l)=>sum+l.points.slice(1).reduce((m,p,k)=>m+hyp(l.points[k],p),0),0));
 return {format:UNDERGROUND_FORMAT,version:UNDERGROUND_VERSION,plan_key:undergroundKey(header),
  sewers,outfalls,cisterns,catacombs,tunnels,links,
  stats:{sewer_m:length(sewers),main_m:length(sewers.filter(x=>x.kind==='main')),outfalls:outfalls.length,cisterns:cisterns.length,
   catacombs:catacombs.length,galleries_m:Math.round(catacombs.reduce((sum,c)=>sum+c.galleries.reduce((m,[p,q])=>m+hyp(p,q),0),0)),
   tunnels:tunnels.length,tunnel_m:length(tunnels),manholes:manholes.length}};
}

/** The underground with the author's hidden parts left out, and the links that lead to them. */
export function shownUnderground(underground,hidden){
 if(!underground)return null;
 const out={...underground};
 for(const part of hidden){out[part]=[];if(part==='sewers')out.outfalls=[];}
 out.links=underground.links.filter(l=>!hidden.has(l.part));
 return out;
}

/** Every sewer run's floor falls towards its outfall: true when none rises downstream. */
export function sewersFall(underground){
 return underground.sewers.every(s=>s.inverts.every((z,k)=>k===0||z<=s.inverts[k-1]+1e-6));
}
