/* SPDX-License-Identifier: MIT. Storm water the town's drains cannot carry.

   A town on built ground the author described has drains sized for a design
   storm (world/built_ground.py). Where the world says they overflow (a river
   bigger than the drains runs under the town or through them), the water the
   pipes cannot take comes up at the gullies and runs along the streets: the
   streets are the major drainage system that carries what the minor system of
   pipes cannot (ASCE & WEF 1992, Design and Construction of Urban Stormwater
   Management Systems; the dual-drainage model of Djordjević et al. 1999). So
   it follows the street network downhill, not across the plots, to the river,
   the shore, the culvert or the low edge of the sheet.

   - The culvert: a river the world carries under the town in a culvert is
     drawn as one, a broken line of water along the world's own flow bearing
     through the town, with the buried river's valley sides rising from it.
   - The routes: priority-flood (Barnes, Lehman and Mulla 2014) over the street
     graph from its outlets, the street ends at a river bank or a shore, over
     the culvert or at the sheet's edge. Every street corner hands its water on
     along the street that leads to an outlet over the lowest ground; where a
     street dips, the water stands at the dip until it spills over the lowest
     way on.
   - How much: the town's share of the built area's overflow, by its built
     area, split between the corners of its streets.

   Heights come from cartovox-settlement-terrain.js: an illustrative model of
   the ground, so this is a plan a reader can believe, not a flood model.
   Appended after everything else, so no earlier feature moves; a town not on
   built ground is drawn exactly as before. */
import {VALLEY_SIDE,VALLEY_REACH_M} from './cartovox-settlement-terrain.js';
import {segmentIntersect} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';

/* A street corner this close to a river bank or the culvert hands its water
   to it; a street end this close to the sheet's edge lets it leave the sheet. */
export const OUTLET_M=30;
/* Water standing deeper than this at a dip is a pond on the plan. */
export const POND_M=.05;
const round=v=>Math.round(v*1000)/1000,tenth=v=>Math.round(v*10)/10;
const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const lineGap=(p,line)=>{let best=Infinity;for(let i=1;i<line.length;i++)best=Math.min(best,gap(p,line[i-1],line[i]));return best;};
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
const ringGap=(p,ring)=>{let best=Infinity;for(let i=0;i<ring.length;i++)best=Math.min(best,gap(p,ring[i],ring[(i+1)%ring.length]));return best;};

/** The world's drains record for this town, or null (world/settlement_context.py). */
export function townDrains(recipe){
 const drains=recipe?.worldContext?.evidence?.drains;
 return drains&&typeof drains==='object'&&!Array.isArray(drains)?drains:null;
}

/** The culvert's line across the sheet: through `centre` along the world's flow bearing. */
export function culvertLine(bearingDeg,centre,half){
 const b=Number(bearingDeg)*Math.PI/180;if(!Number.isFinite(b))return null;
 const d=[Det.sin(b),-Det.cos(b)],reach=t=>{const q=[centre[0]+d[0]*t,centre[1]+d[1]*t];return Math.abs(q[0])<=half&&Math.abs(q[1])<=half;};
 let back=0,on=0;while(reach(-(back+10)))back+=10;while(reach(on+10))on+=10;
 const pts=[];for(let t=-back;t<=on+1e-9;t+=20)pts.push([round(centre[0]+d[0]*t),round(centre[1]+d[1]*t)]);
 const end=[round(centre[0]+d[0]*on),round(centre[1]+d[1]*on)];if(pts.length&&Det.hypot(end[0]-pts.at(-1)[0],end[1]-pts.at(-1)[1])>1)pts.push(end);
 return pts.length>1?pts:null;
}

/**
 * Lay the culvert and the overflow routes. `objects` is the plan so far, `roads`
 * its streets ({points, width, class, id}), `terrain` the sheet's ground, `inTown(p)`
 * whether a point is inside the built edge, `townAreaM2` the built area, `emit`
 * {path(kind, points, props)} from the generator. Returns a report, or null where
 * the town is not on built ground.
 */
export function layOverflow({recipe,objects,roads,terrain,half,inTown,townAreaM2,centre=[0,0],emit}){
 const drains=townDrains(recipe);
 if(!drains)return null;
 const report={model:'street-overflow-v1',overflow_m3s:0,town_share_m3s:0,outlet:null,routes:0,route_m:0,ponds:0,deepest_pond_m:0,culvert:false,basis:[...(terrain.basis||[])]};
 const waterOf=kinds=>objects.filter(f=>f.properties.kind==='water'&&kinds.includes(f.properties.water_kind)&&f.geometry.type==='Polygon').map(f=>f.geometry.coordinates[0].slice(0,-1));
 const rivers=waterOf(['river']),shores=waterOf(['lake','coast']);
 // The river under the town, where the world says one runs there in a culvert.
 let culvert=null;
 if(drains.culvert&&!rivers.length){
  culvert=culvertLine(drains.culvert_bearing_deg,centre,half);
  if(culvert){
   const name=drains.river_name?`${drains.river_name} in its culvert`:'Culvert';
   emit.path('culvert',culvert,{width:3,role:'culvert',name,notes:'The river runs on under the streets in a culvert; the world carries it here (built ground you described).'});
   report.culvert=true;
  }
 }
 const overflow=Math.max(0,Number(drains.overflow_m3s)||0);
 report.overflow_m3s=tenth(overflow);
 if(!overflow)return report;
 // The buried river's valley: its sides rise from the culvert as a river's do.
 const height=culvert?p=>terrain.height(p)+VALLEY_SIDE.river*Math.min(lineGap(p,culvert),VALLEY_REACH_M):terrain.height;
 if(culvert)report.basis.push(note('valley sides rising from the culvert'));

 // The street graph, as the conduits lay theirs (cartovox-settlement-conduits.js):
 // a node at every vertex, a street ending on another joined to its two ends,
 // and no stretch through water.
 const nodes=[],byKey=new Map();
 const node=p=>{const k=p[0].toFixed(2)+','+p[1].toFixed(2);let n=byKey.get(k);if(n===undefined){n=nodes.length;byKey.set(k,n);nodes.push({p,adj:[]});}return n;};
 const link=(a,b,d)=>{if(a===b||nodes[a].adj.some(([v])=>v===b))return;nodes[a].adj.push([b,d]);nodes[b].adj.push([a,d]);};
 const wet=(a,b)=>[...rivers,...shores].some(ring=>inside([(a[0]+b[0])/2,(a[1]+b[1])/2],ring)||ring.some((q,i)=>segmentIntersect(a,b,q,ring[(i+1)%ring.length]).kind!=='none'));
 const segments=[];
 for(const road of roads){const pts=road.points;
  for(let i=1;i<pts.length;i++){const a=pts[i-1],b=pts[i],d=Det.hypot(b[0]-a[0],b[1]-a[1]);if(d<.01||wet(a,b))continue;const u=node(a),v=node(b);link(u,v,d);segments.push({u,v,a,b});}}
 for(let n=0;n<nodes.length;n++){if(nodes[n].adj.length!==1)continue;const p=nodes[n].p;
  for(const s of segments){if(s.u===n||s.v===n||gap(p,s.a,s.b)>1.5)continue;
   link(n,s.u,Det.hypot(p[0]-s.a[0],p[1]-s.a[1]));link(n,s.v,Det.hypot(p[0]-s.b[0],p[1]-s.b[1]));break;}}
 if(!nodes.length)return report;
 const z=nodes.map(n=>height(n.p));
 // Outlets: the bank, the culvert, the sheet's edge.
 const kind=nodes.map(n=>rivers.some(ring=>ringGap(n.p,ring)<=OUTLET_M)?'river':shores.some(ring=>ringGap(n.p,ring)<=OUTLET_M)?'shore':culvert&&lineGap(n.p,culvert)<=OUTLET_M?'culvert':Math.max(Math.abs(n.p[0]),Math.abs(n.p[1]))>=half-OUTLET_M?'edge':null);
 // Priority-flood from every outlet: each node's water goes to the neighbour it was
 // reached from, at the lowest spill level any way to an outlet has.
 const level=new Float64Array(nodes.length).fill(Infinity),down=new Int32Array(nodes.length).fill(-1),order=[];
 const heap=[];const push=item=>{heap.push(item);let i=heap.length-1;while(i){const up=(i-1)>>1;if(heap[up][0]<heap[i][0]||heap[up][0]===heap[i][0]&&heap[up][1]<=heap[i][1])break;[heap[up],heap[i]]=[heap[i],heap[up]];i=up;}};
 const pop=()=>{const top=heap[0],last=heap.pop();if(heap.length){heap[0]=last;let i=0;for(;;){const l=2*i+1,r=l+1;let m=i;const less=(a,b)=>heap[a][0]<heap[b][0]||heap[a][0]===heap[b][0]&&heap[a][1]<heap[b][1];if(l<heap.length&&less(l,m))m=l;if(r<heap.length&&less(r,m))m=r;if(m===i)break;[heap[m],heap[i]]=[heap[i],heap[m]];i=m;}}return top;};
 let count=0;
 for(let n=0;n<nodes.length;n++)if(kind[n]){level[n]=z[n];push([z[n],count++,n]);}
 const done=new Uint8Array(nodes.length);
 while(heap.length){const [l,,u]=pop();if(done[u])continue;done[u]=1;order.push(u);
  for(const [v] of nodes[u].adj){if(done[v]||kind[v])continue;const lv=Math.max(z[v],l);if(lv<level[v]){level[v]=lv;down[v]=u;push([lv,count++,v]);}}}
 // The gullies: every street corner inside the built edge that reaches an outlet.
 const sources=nodes.map((n,i)=>inTown(n.p)&&done[i]===1);
 const total=sources.reduce((s,v)=>s+(v?1:0),0);
 if(!total)return report;
 const share=Math.min(overflow,overflow*Math.max(0,Number(townAreaM2)||0)/1e6/Math.max(Number(drains.area_km2)||0,1e-9));
 report.town_share_m3s=round(share);
 // What reaches each node, upstream first (the reverse of the flood order).
 const carried=new Float64Array(nodes.length);
 for(let i=0;i<nodes.length;i++)if(sources[i])carried[i]=share/total;
 for(let k=order.length-1;k>=0;k--){const u=order[k];if(down[u]>=0)carried[down[u]]+=carried[u];}
 const outlets=new Map();
 for(const u of order)if(kind[u]&&carried[u]>0)outlets.set(kind[u],(outlets.get(kind[u])||0)+carried[u]);
 report.outlet=[...outlets.entries()].sort((a,b)=>b[1]-a[1])[0]?.[0]||null;
 report.outlets=Object.fromEntries([...outlets.entries()].map(([k,v])=>[k,round(v)]));
 for(let i=0;i<nodes.length;i++)if(carried[i]>0&&level[i]-z[i]>POND_M){report.ponds++;report.deepest_pond_m=Math.max(report.deepest_pond_m,tenth(level[i]-z[i]));}
 // Each route runs from a corner no wet street runs into, or where two wet streets
 // meet, down to an outlet or the next such meeting: wider where more of the
 // town's water runs.
 const into=new Int32Array(nodes.length);
 for(let i=0;i<nodes.length;i++)if(carried[i]>0&&down[i]>=0)into[down[i]]++;
 for(let start=0;start<nodes.length;start++){
  if(carried[start]<=0||down[start]<0||into[start]===1)continue;
  const pts=[nodes[start].p];let u=start,last=start;
  do{last=u;u=down[u];pts.push(nodes[u].p);}while(down[u]>=0&&into[u]===1);
  let mouth=u;while(down[mouth]>=0)mouth=down[mouth];
  const flow=carried[last],width=tenth(Math.min(6,1.5+4.5*Math.sqrt(flow/Math.max(share,1e-12))));
  emit.path('flood-route',pts.map(q=>q.map(round)),{width,role:'overflow',flow_m3s:round(flow),name:'Flood route',notes:'Storm water the drains cannot carry runs along the streets, not across the plots, to the '+({river:'river',shore:'shore',culvert:'culvert'}[kind[mouth]]||'low edge of the town')+'.'});
  report.routes++;report.route_m+=pts.slice(1).reduce((s,q,i)=>s+Det.hypot(q[0]-pts[i][0],q[1]-pts[i][1]),0);
 }
 report.route_m=Math.round(report.route_m);
 return report;
}
