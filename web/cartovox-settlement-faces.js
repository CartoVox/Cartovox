/* SPDX-License-Identifier: MIT
 * CartoVox settlement face extraction: the minimal cycles of the street graph.
 *
 * These faces are the city blocks. Everything downstream (lots, buildings, wards, the
 * settlement outline) derives from them, so a subtly wrong walk here produces output
 * that looks plausible and fails only on particular topologies. The unit tests in
 * tests/test_settlement_faces.py were written before this file for that reason.
 *
 * Orientation contract: with the winding convention in cartovox-settlement-geom.js, a
 * bounded face has positive shoelace area and a component's outer face is negative.
 * The signed areas of one component's faces sum to zero.
 */
import {shoelace, area} from './cartovox-settlement-geom.js';

/**
 * Walk every half-edge exactly once, collecting the cycles.
 *
 * The outer face is removed per connected component, not globally. Water can split a
 * settlement into two banks or an island, and each component has its own outer face;
 * a global "discard the most negative face" is a latent bug that only shows up on
 * exactly those maps. It is also wrong to discard "the largest" face, because a ring
 * road can enclose a bounded face that rivals the outer one.
 */
export function extractFaces(graph){
 const m=graph.edgeCount;
 if(!m)return {faces:[],outer:[],diagnostics:[]};
 graph.ensureCSR();
 const visited=new Uint8Array(2*m);
 const cycles=[],diagnostics=[];
 for(let h0=0;h0<2*m;h0++){
  if(visited[h0])continue;
  const half=[];
  let h=h0,guard=0;
  do{
   visited[h]=1;half.push(h);
   h=graph.next(h);
   if(++guard>2*m+8){diagnostics.push('Face walk failed to close; the graph is not a valid planar embedding.');return {faces:[],outer:[],diagnostics};}
  }while(h!==h0);
  const nodes=half.map(x=>graph.fromNode(x));
  const ring=nodes.map(v=>graph.point(v));
  cycles.push({half,nodes,ring,signed:shoelace(ring)});
 }

 const {label,count}=graph.components();
 const faces=[],outer=[];
 const byComponent=Array.from({length:Math.max(1,count)},()=>[]);
 for(const cycle of cycles){
  const comp=label[cycle.nodes[0]];
  byComponent[Math.max(0,comp)].push(cycle);
 }
 const tol=1e-9;
 for(const group of byComponent){
  if(!group.length)continue;
  const negatives=group.filter(f=>f.signed<-tol),positives=group.filter(f=>f.signed>tol);
  if(!negatives.length&&!positives.length){
   // An acyclic component: a lone street or a spur chain. Its single face has zero
   // area, so it encloses nothing. That is normal, not a malformed embedding.
   outer.push(...group);continue;
  }
  if(negatives.length!==1){
   diagnostics.push(`A component produced ${negatives.length} outer faces; expected exactly one.`);
  }
  // Remove the most negative: on a malformed component this is still the best guess,
  // and the diagnostic above records that the embedding was not trusted.
  let worst=null;
  for(const f of group)if(!worst||f.signed<worst.signed)worst=f;
  for(const f of group){
   if(f===worst){outer.push(f);continue;}
   if(f.signed<=tol)continue;
   faces.push(f);
  }
 }
 for(const face of faces)face.bridges=bridgeEdges(graph,face);
 return {faces,outer,diagnostics};
}

/**
 * Edges appearing twice in one cycle are bridges: the face self-touches along them.
 * After pruneToCore there should be none, so this is defence in depth. A self-touching
 * ring must never reach the lot subdivider.
 */
function bridgeEdges(graph,face){
 const seen=new Set(),twice=new Set();
 for(const h of face.half){
  const e=h>>>1;
  if(seen.has(e))twice.add(e);else seen.add(e);
 }
 return [...twice];
}

/**
 * Euler's formula per component: bounded faces = edges - nodes + 1.
 * Asserted on generated graphs as a cheap structural check that the embedding held.
 */
export function eulerCheck(graph,faces){
 const {label,count}=graph.components();
 const nodes=new Int32Array(Math.max(1,count)),edges=new Int32Array(Math.max(1,count));
 for(let v=0;v<graph.nodeCount;v++)if(label[v]>=0)nodes[label[v]]++;
 for(let e=0;e<graph.edgeCount;e++)edges[label[graph.ea[e]]]++;
 const bounded=new Int32Array(Math.max(1,count));
 for(const f of faces)bounded[label[f.nodes[0]]]++;
 const problems=[];
 for(let c=0;c<count;c++){
  const expected=edges[c]-nodes[c]+1;
  if(bounded[c]!==expected)problems.push(`component ${c}: ${bounded[c]} bounded faces, Euler expects ${expected}`);
 }
 return problems;
}

/** Total bounded area, used by callers to sanity-check a plan before building on it. */
export const facesArea=faces=>faces.reduce((n,f)=>n+area(f.ring),0);
