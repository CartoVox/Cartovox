/* SPDX-License-Identifier: MIT
 * CartoVox city wealth (CB1 Phase C): a deterministic field over a city plan.
 *
 * Wealth is high at the middle and at the palace, citadel and squares, along the high
 * roads, and on high or riverside ground; it is low by the wall and its noisy trades,
 * below a tannery on the river, and outside a gate. The field is a pure function of the
 * plan's own geometry and seed, so the same city and the same point always agree. The
 * city fill reads it for its blocks and lots; the Inspector shows it.
 *
 * The frame is the city's: metres, x east, y south.
 */
import * as Det from './cartovox-settlement-math.js';

const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const point=(p)=>Array.isArray(p)?[Number(p[0]),Number(p[1])]:null;

/** How far a point lies from a segment, metres. */
function segmentDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy||1;
 const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L2));
 return Det.hypot(p[0]-a[0]-dx*t,p[1]-a[1]-dy*t);
}

function ringDistance(p,ring){
 let best=Infinity;
 for(let i=0;i<ring.length;i++)best=Math.min(best,segmentDistance(p,ring[i],ring[(i+1)%ring.length]));
 return best;
}

function inside(p,ring){
 let odd=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;
 }
 return odd;
}

/**
 * The model a plan keeps: anchors worth more, roads, walls and gates worth less, and
 * the trades and water that colour the edge. All arrays are plain, so the model is
 * saved with the plan and sent to a district fill.
 */
export function buildWealthModel({radius=500,plazas=[],landmarks=[],arterials=[],walls=[],gates=[],trades=[],flow=null,water=[],seed=0}){
 const anchors=[];
 for(const p of plazas){const at=point(p.point||p);if(at)anchors.push({point:at,weight:.12,scale:140});}
 for(const l of landmarks){const at=point(l.point||l.at);if(!at)continue;
  const kind=String(l.kind||'landmark');
  const weight=kind==='palace'?.22:kind==='citadel'||kind==='castle'?.2:kind==='temple'?.08:kind==='civic'?.08:0;
  if(weight)anchors.push({point:at,weight,scale:kind==='palace'||kind==='citadel'||kind==='castle'?220:160});
 }
 const roads=[];
 for(const line of arterials||[]){
  if(!Array.isArray(line.points)||line.points.length<2)continue;
  if(!['royal','main','avenue','high'].includes(String(line.class)))continue;
  const width=Number(line.width)||9;
  roads.push({points:line.points.map(point).filter(Boolean),width,weight:width>=11?.13:.08});
 }
 const wallRings=(walls||[]).map(w=>Array.isArray(w)?w:w.ring||w.circuit||[]).filter(r=>r.length>=3);
 const gateRows=(gates||[]).map(g=>{
  const at=point(g.point||g.at||g);if(!at)return null;
  const out=point(g.outward);
  return {point:at,outward:out||(Det.hypot(at[0],at[1])>1?[at[0]/Det.hypot(at[0],at[1]),at[1]/Det.hypot(at[0],at[1])]:[0,1])};
 }).filter(Boolean);
 const tradeRows=(trades||[]).map(t=>{
  const at=point(t.point||t);if(!at)return null;
  const kind=String(t.trade||t.kind||'');
  const weight=kind==='tannery'?.26:kind==='smithy'?.12:kind==='shambles'?.1:kind==='guild'?.04:0;
  return weight?{point:at,weight,reach:Number(t.reach)||160,kind}:null;
 }).filter(Boolean);
 const waterRings=(water||[]).map(b=>b.polygon||b.centreline||[]).filter(r=>r.length>=2);
 return {version:1,radius:Math.max(100,Number(radius)||500),anchors,roads,wallRings,gateRows,tradeRows,
  flow:point(flow),waterRings,seed:seed>>>0};
}

/** The field at a point, 0 poor to 1 rich. traits may carry a district's upslope and shore. */
export function wealthAt(model,at,traits={}){
 const p=point(at);
 if(!p||!model)return .5;
 const R=Math.max(100,Number(model.radius)||500);
 let v=.30;
 const d=Det.hypot(p[0],p[1]);
 // The middle is the richest ground; the fall is monotone near it.
 v+=.58*Math.max(0,1-d/(R*.92));
 for(const a of model.anchors||[]){
  const x=Det.hypot(p[0]-a.point[0],p[1]-a.point[1]);
  v=Math.max(v,v+a.weight*Det.exp(-x/(a.scale||160))*.65);
 }
 let roadBonus=0;
 for(const road of model.roads||[]){
  let best=Infinity;
  for(let i=1;i<road.points.length;i++)best=Math.min(best,segmentDistance(p,road.points[i-1],road.points[i]));
  if(best<road.width+90)roadBonus=Math.max(roadBonus,road.weight*(1-best/(road.width+90)));
 }
 v+=roadBonus;
 // High ground and a riverside frontage are worth more; a district's own traits.
 v+=.10*clamp(Number(traits.upslope)||0,0,1);
 v+=.06*clamp(Number(traits.shoreShare)||0,0,1);
 let river=Infinity;
 for(const ring of model.waterRings||[])river=Math.min(river,ringDistance(p,ring));
 if(Number.isFinite(river))v+=.06*Det.exp(-river/110);
 // The wall's noise and its trades are worth less.
 for(const ring of model.wallRings||[]){
  const gap=ringDistance(p,ring);
  v-=.22*Det.exp(-gap/130);
  if(!inside(p,ring))for(const g of model.gateRows||[]){
   const out=Det.hypot(p[0]-g.point[0],p[1]-g.point[1]);
   if(out<170&&(p[0]-g.point[0])*g.outward[0]+(p[1]-g.point[1])*g.outward[1]>0)v-=.2*Det.exp(-out/90);
  }
 }
 for(const t of model.tradeRows||[]){
  const x=Det.hypot(p[0]-t.point[0],p[1]-t.point[1]);
  if(x<t.reach*2.5)v-=t.weight*Det.exp(-x/(t.reach||160));
 }
 return clamp(v);
}
