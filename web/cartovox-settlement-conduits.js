/* SPDX-License-Identifier: MIT. Public water inside the town (F-4i, water networks).

   A town of a few thousand did not send everyone to the river. It brought
   water to its squares: a spring on the hill above, a raised cistern, or a
   water wheel on the river bank lifting into a tank, fed pipes laid under the
   streets to public fountains; where no pipe could reach, the square had a
   well instead. The generator draws that network, and this module plans it
   and reports it back after any hand edit:

   - How many outlets: a spout running a litre a second gives 86.4 m³ a day,
     so the town's daily demand (people × litres a day) divided by that is
     the number of public outlets it needs, one to twenty-four.
   - Where: a fountain in every open square first, then at street corners
     spread across the town, so each quarter has one within reach.
   - From where: springs, raised cisterns, a reservoir's edge, a river intake
     upstream, or a water-wheel lift on the bank nearest the town.
   - Which way: water runs downhill. A pipe's hydraulic grade line falls a
     metre in every kilometre from its source's head, and no point of the
     route (source leg, streets, outlet) may rise above it. An outlet no
     source can reach that way gets a well if the ground holds water.

   Heights come from cartovox-settlement-terrain.js: an illustrative model of
   the ground, so this is a plan a reader can believe, not a hydraulic survey. */
import {villagePlan} from './cartovox-settlement-castle.js';
import {validateWaterSystem} from './cartovox-settlement-water.js';
import {siteTerrain} from './cartovox-settlement-terrain.js';
import {segmentIntersect} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';

/* A spout running a litre a second, all day. */
export const OUTLET_M3_DAY=86.4;
export const MAX_OUTLETS=24;
/* Towns below this draw their water from the wells the plan already has. */
export const NETWORK_FROM=1000;
/* The hydraulic grade line falls 1 m per km of pipe (friction in a lead or
   timber main), so a source must stand above everything it feeds. */
export const HEAD_LOSS=.001;
/* A raised cistern's water stands this far above the ground it is built on. */
export const CISTERN_HEAD_M=4;
/* A water wheel on the bank lifts river water this high into its tank. */
export const LIFT_M=10;

const CELL=64,round=v=>Math.round(v*1000)/1000,tenth=v=>Math.round(v*10)/10;
const BUILT=new Set(['house','shanty','temple','hall','citadel','granary','windmill','watermill','forge','chapel','gatehouse','keep','barracks','stable','kitchen','tower','dock','market']);
const GROUND=new Set(['aquifer','woodland','meadow','field','water','plaza','yard','terrace','road','wall','bridge','channel','shrub','fence','conduit']);
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
function edgeGap(p,ring){let best=Infinity;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));best=Math.min(best,Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy));}return best;}
const ringOf=f=>f.geometry.coordinates[0].slice(0,-1);
const centreOf=ring=>{const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]);return [(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2];};
const length=pts=>pts.slice(1).reduce((s,q,i)=>s+Det.hypot(q[0]-pts[i][0],q[1]-pts[i][1]),0);

/** Whether the ground holds water a well can reach. */
function groundwater(plan){return plan.wellCount>0||plan.showAquifer||plan.groundwaterDepthM!==null;}

/** What the generator sets out to draw for this recipe. */
export function waterNetworkPlan(recipe,{village=false}={}){
 const population=Number(recipe?.settlement?.population)||0,plan=validateWaterSystem(recipe?.waterSystem);
 const demand=population*plan.dailyLitresPerPerson/1000;
 const outlets=village||population<NETWORK_FROM?0:Math.max(1,Math.min(MAX_OUTLETS,Math.ceil(demand/OUTLET_M3_DAY)));
 return {population,demand_m3_day:demand,outlets,groundwater:groundwater(plan)};
}

/* A uniform grid over bounding boxes. */
function index(items,box){
 const bins=new Map();
 for(const item of items){const [x0,y0,x1,y1]=box(item);for(let x=Math.floor(x0/CELL);x<=Math.floor(x1/CELL);x++)for(let y=Math.floor(y0/CELL);y<=Math.floor(y1/CELL);y++){const k=x+','+y;if(!bins.has(k))bins.set(k,[]);bins.get(k).push(item);}}
 return (x0,y0,x1,y1)=>{const out=new Set();for(let x=Math.floor(x0/CELL);x<=Math.floor(x1/CELL);x++)for(let y=Math.floor(y0/CELL);y<=Math.floor(y1/CELL);y++)for(const item of bins.get(x+','+y)||[])out.add(item);return out;};
}
const boxOf=pts=>{const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);return [Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)];};
function polygonsMeet(a,b){if(a.some(p=>inside(p,b))||b.some(p=>inside(p,a)))return true;return a.some((p,i)=>b.some((q,j)=>segmentIntersect(p,a[(i+1)%a.length],q,b[(j+1)%b.length]).kind!=='none'));}

/**
 * Lay the network. `objects` is the plan so far, `roads` its streets
 * ({points, width, class, id}); `fits(poly)` says a new structure stands clear
 * of everything already reserved; `inTown(p)` whether a point is inside the
 * built edge; `emit` has {area(kind, ring, props), path(kind, points, props),
 * reserve(ring), ring(cx, cy, w, h, angle)} from the generator, so features get
 * the plan's own ids, appended after everything else.
 */
export function layWaterNetwork({recipe,village=false,objects,roads,radius,half,archetype,terrain:given=null,fits,inTown,emit,centre=[0,0]}){
 const want=waterNetworkPlan(recipe,{village});
 const result={planned:want.outlets,fountains:0,wells:0,conduits:0,warnings:[]};
 if(!want.outlets)return result;
 const waterFeatures=objects.filter(f=>f.properties.kind==='water'&&f.geometry.type==='Polygon');
 const waters=waterFeatures.map(f=>({points:ringOf(f),water_kind:f.properties.water_kind,id:f.id}));
 // The sheet's own ground when the generator has it (the hill the street plan was laid
 // on, the lake's basin), else the same model rebuilt from the plan.
 const terrain=given||siteTerrain(recipe,{radius,archetype,waters});
 const h=terrain.height;
 const waterAt=index(waters,w=>boxOf(w.points));
 const wetSegment=(a,b)=>{const [x0,y0,x1,y1]=boxOf([a,b]);for(const w of waterAt(x0,y0,x1,y1)){const pts=w.points;if(inside([(a[0]+b[0])/2,(a[1]+b[1])/2],pts))return true;for(let i=0;i<pts.length;i++)if(segmentIntersect(a,b,pts[i],pts[(i+1)%pts.length]).kind!=='none')return true;}return false;};
 const builtList=objects.filter(f=>BUILT.has(f.properties.kind)&&f.geometry.type==='Polygon').map(f=>ringOf(f));
 const builtAt=index(builtList,boxOf);
 const clearOfBuildings=(a,b)=>{const [x0,y0,x1,y1]=boxOf([a,b]);for(const ring of builtAt(x0,y0,x1,y1)){if(inside([(a[0]+b[0])/2,(a[1]+b[1])/2],ring))return false;for(let i=0;i<ring.length;i++)if(segmentIntersect(a,b,ring[i],ring[(i+1)%ring.length]).kind!=='none')return false;}return true;};

 // The street graph: a pipe is laid under the streets. Segments through water
 // are left out unless a bridge carries the street, and the pipe with it, across;
 // a street ending on another street (an approach road joining a
 // town street partway along) is joined to that street's two ends.
 const nodes=[],byKey=new Map();
 const node=p=>{const k=p[0].toFixed(2)+','+p[1].toFixed(2);let n=byKey.get(k);if(n===undefined){n=nodes.length;byKey.set(k,n);nodes.push({p,adj:[]});}return n;};
 const link=(a,b,d)=>{if(a===b)return;nodes[a].adj.push([b,d]);nodes[b].adj.push([a,d]);};
 const bridges=objects.filter(f=>f.properties.kind==='bridge'&&f.geometry.type==='LineString').map(f=>f.geometry.coordinates);
 const gap=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
 const bridged=(a,b)=>bridges.some(line=>line.every(q=>gap(q,a,b)<=1.5));
 const segments=[];
 for(const road of roads){
  const pts=road.points;
  for(let i=1;i<pts.length;i++){const a=pts[i-1],b=pts[i],d=Det.hypot(b[0]-a[0],b[1]-a[1]);if(d<.01||wetSegment(a,b)&&!bridged(a,b))continue;const u=node(a),v=node(b);link(u,v,d);segments.push({u,v,a,b});}
 }
 const segmentAt=index(segments,s=>boxOf([s.a,s.b]));
 for(let n=0;n<nodes.length;n++){
  if(nodes[n].adj.length!==1)continue;const p=nodes[n].p;
  for(const s of segmentAt(p[0]-1.5,p[1]-1.5,p[0]+1.5,p[1]+1.5)){
   if(s.u===n||s.v===n)continue;
   const dx=s.b[0]-s.a[0],dy=s.b[1]-s.a[1],t=Math.max(0,Math.min(1,((p[0]-s.a[0])*dx+(p[1]-s.a[1])*dy)/(dx*dx+dy*dy||1)));
   if(Det.hypot(s.a[0]+dx*t-p[0],s.a[1]+dy*t-p[1])>1.5)continue;
   link(n,s.u,Det.hypot(p[0]-s.a[0],p[1]-s.a[1]));link(n,s.v,Det.hypot(p[0]-s.b[0],p[1]-s.b[1]));break;
  }
 }
 if(!nodes.length)return result;
 const heights=nodes.map(n=>h(n.p));
 const nearestNodes=(p,limit,count)=>nodes.map((n,i)=>[i,Det.hypot(n.p[0]-p[0],n.p[1]-p[1])]).filter(x=>x[1]<=limit).sort((a,b)=>a[1]-b[1]||a[0]-b[0]).slice(0,count);
 // A straight run over open ground stays below the grade line all along it.
 const underGrade=(a,b,head,start)=>{const d=Det.hypot(b[0]-a[0],b[1]-a[1]),steps=Math.max(1,Math.ceil(d/10));for(let i=1;i<=steps;i++){const q=[a[0]+(b[0]-a[0])*i/steps,a[1]+(b[1]-a[1])*i/steps];if(h(q)>head-HEAD_LOSS*(start+d*i/steps))return false;}return true;};

 // Sources and their heads.
 const sources=[];
 for(const f of objects){
  const kind=f.properties.kind;
  if(kind==='spring'&&f.geometry.type==='Polygon'){const at=centreOf(ringOf(f));sources.push({kind:'spring',at,head:h(at),id:f.id,name:f.properties.name||'Spring'});}
  if(kind==='cistern'&&f.geometry.type==='Polygon'){const at=centreOf(ringOf(f));sources.push({kind:'cistern',at,head:h(at)+CISTERN_HEAD_M,id:f.id,name:f.properties.name||'Cistern'});}
 }
 for(const w of waters)if(w.water_kind==='reservoir'){
  // The reservoir's edge nearest the town, where its outlet would be.
  const at=w.points.reduce((best,p)=>Det.hypot(...p)<Det.hypot(...best)?p:best);
  sources.push({kind:'reservoir',at,head:h(at),id:w.id,name:'Reservoir',onBank:true});
 }
 let lift=null;
 for(const w of waters)if(w.water_kind==='river'){
  const bank=w.points.filter(p=>Math.abs(p[0])<half-12&&Math.abs(p[1])<half-12);
  if(!bank.length)continue;
  // Upstream, the river itself stands high enough to feed a channel by gravity.
  const top=bank.reduce((best,p)=>h(p)>h(best)?p:best);
  sources.push({kind:'intake',at:top,head:h(top),id:w.id,name:'River intake',onBank:true});
  // Beside the town, a wheel on the bank lifts it into a tank.
  if(!lift){
   const centre=[w.points.reduce((s,p)=>s+p[0],0)/w.points.length,w.points.reduce((s,p)=>s+p[1],0)/w.points.length];
   for(const [i] of bank.map((p,i)=>[i,Det.hypot(...p)]).sort((a,b)=>a[1]-b[1]||a[0]-b[0]).slice(0,60)){
    const p=bank[i],k=w.points.indexOf(p),q=w.points[(k+1)%w.points.length],len=Det.hypot(q[0]-p[0],q[1]-p[1])||1;
    let nx=-(q[1]-p[1])/len,ny=(q[0]-p[0])/len;if((p[0]-centre[0])*nx+(p[1]-centre[1])*ny<0){nx=-nx;ny=-ny;}
    const at=[p[0]+nx*8,p[1]+ny*8],poly=emit.ring(at[0],at[1],9,9,Det.atan2(q[1]-p[1],q[0]-p[0]));
    if(inside(at,w.points)||!fits(poly))continue;
    lift={kind:'lift',at,head:h(p)+LIFT_M,poly,angle:Det.atan2(q[1]-p[1],q[0]-p[0]),name:'Water-wheel lift'};break;
   }
  }
 }
 if(lift)sources.push(lift);

 // Each source reaches the streets by a straight leg over open ground, then
 // follows them: a shortest-path search that never lets the pipe climb above
 // its grade line.
 const legLimit=Math.max(200,radius);
 for(const s of sources){
  s.dist=new Float64Array(nodes.length).fill(Infinity);s.prev=new Int32Array(nodes.length).fill(-1);s.legs=new Map();
  for(const [n,d] of nearestNodes(s.at,legLimit,16)){
   if(s.legs.size>=3)break;
   const to=nodes[n].p;
   // A leg from a bank starts a metre inland, so touching its own water is not crossing it.
   const d0=Det.hypot(to[0]-s.at[0],to[1]-s.at[1])||1,from=s.onBank?[s.at[0]+(to[0]-s.at[0])/d0,s.at[1]+(to[1]-s.at[1])/d0]:s.at;
   if(!clearOfBuildings(s.at,to)||wetSegment(from,to)||heights[n]>s.head-HEAD_LOSS*d||!underGrade(s.at,to,s.head,0))continue;
   s.legs.set(n,d);s.dist[n]=Math.min(s.dist[n],d);
  }
  const heap=[...s.legs.keys()].map(n=>[s.dist[n],n]);heap.sort((a,b)=>a[0]-b[0]);
  const push=item=>{heap.push(item);let i=heap.length-1;while(i){const up=(i-1)>>1;if(heap[up][0]<=heap[i][0])break;[heap[up],heap[i]]=[heap[i],heap[up]];i=up;}};
  const pop=()=>{const top=heap[0],last=heap.pop();if(heap.length){heap[0]=last;let i=0;for(;;){const l=2*i+1,r=l+1;let m=i;if(l<heap.length&&heap[l][0]<heap[m][0])m=l;if(r<heap.length&&heap[r][0]<heap[m][0])m=r;if(m===i)break;[heap[m],heap[i]]=[heap[i],heap[m]];i=m;}}return top;};
  while(heap.length){
   const [d,u]=pop();if(d>s.dist[u])continue;
   for(const [v,w] of nodes[u].adj){const nd=d+w;if(nd>=s.dist[v]||heights[v]>s.head-HEAD_LOSS*nd)continue;s.dist[v]=nd;s.prev[v]=u;push([nd,v]);}
  }
 }

 // Outlet sites: every open square first, the most central first.
 const spacing=Math.max(40,radius*.9/Math.sqrt(want.outlets));
 const others=objects.filter(f=>f.geometry.type==='Polygon'&&!GROUND.has(f.properties.kind)).map(f=>({ring:ringOf(f)}));
 const otherAt=index(others,o=>boxOf(o.ring));
 const clearSite=(poly,skip)=>{const [x0,y0,x1,y1]=boxOf(poly);for(const o of otherAt(x0,y0,x1,y1))if(o.ring!==skip&&polygonsMeet(poly,o.ring))return false;return true;};
 const sites=[];
 const squares=objects.filter(f=>f.geometry.type==='Polygon'&&['market-place','village-green'].includes(f.properties.role)).map(f=>({f,ring:ringOf(f)})).sort((a,b)=>Det.hypot(...centreOf(a.ring))-Det.hypot(...centreOf(b.ring)));
 for(const {f,ring} of squares){
  if(sites.length>=want.outlets)break;
  // The point of the square farthest from its edges.
  const [x0,y0,x1,y1]=boxOf(ring);let best=null;
  for(let i=0;i<=16;i++)for(let j=0;j<=16;j++){const p=[x0+(x1-x0)*i/16,y0+(y1-y0)*j/16];if(!inside(p,ring))continue;const g=edgeGap(p,ring);if(!best||g>best.g+1e-9)best={p,g};}
  if(!best||best.g<6)continue;
  const poly=emit.ring(best.p[0],best.p[1],7,7,0);
  if(!clearSite(poly,ring)||sites.some(s=>Det.hypot(s.at[0]-best.p[0],s.at[1]-best.p[1])<spacing*.5))continue;
  sites.push({at:best.p,poly,angle:0,square:f.id,name:f.properties.name||'the square'});
  // A large square has a second fountain at its far side, as a market place often did.
  const [bx0,by0,bx1,by1]=boxOf(ring);
  if(sites.length<want.outlets&&(bx1-bx0)*(by1-by0)>2400){
   let far=null;
   for(let i=0;i<=16;i++)for(let j=0;j<=16;j++){const p=[bx0+(bx1-bx0)*i/16,by0+(by1-by0)*j/16];if(!inside(p,ring)||edgeGap(p,ring)<6)continue;const d=Det.hypot(p[0]-best.p[0],p[1]-best.p[1]);if(d>=18&&(!far||d>far.d))far={p,d};}
   if(far){const second=emit.ring(far.p[0],far.p[1],7,7,0);if(clearSite(second,ring))sites.push({at:far.p,poly:second,angle:0,square:f.id,name:f.properties.name||'the square'});}
  }
 }
 // Then street corners, spread over the town: a sunflower of targets across
 // the built area, each taking the nearest free corner.
 if(sites.length<want.outlets){
  const corners=[];
  // The streets through a corner, found among the street points near it.
  const pointAt=index(roads.flatMap(r=>r.points.map(q=>[r,q])),([,q])=>[q[0],q[1],q[0],q[1]]);
  for(let n=0;n<nodes.length;n++){
   const here=nodes[n];if(here.adj.length<3||!inTown(here.p))continue;
   const dirs=here.adj.map(([v])=>Det.atan2(nodes[v].p[1]-here.p[1],nodes[v].p[0]-here.p[0])).sort((a,b)=>a-b);
   const through=[...pointAt(here.p[0]-.05,here.p[1]-.05,here.p[0]+.05,here.p[1]+.05)].filter(([,q])=>Det.hypot(q[0]-here.p[0],q[1]-here.p[1])<.02);
   const widest=Math.max(...through.map(([r])=>r.width),4);
   for(let i=0;i<dirs.length;i++){
    const a=dirs[i],b=i+1<dirs.length?dirs[i+1]:dirs[0]+Math.PI*2,gap=b-a;if(gap<.6||gap>Math.PI*1.4)continue;
    const mid=a+gap/2,reach=Math.min(24,(widest/2+5)/Det.sin(gap/2));
    corners.push({at:[here.p[0]+Det.cos(mid)*reach,here.p[1]+Det.sin(mid)*reach],angle:mid});
   }
   // A crossing of wide streets can hold its fountain in the middle of the way, where a
   // town built right up to its corners has no corner left free.
   if(here.adj.length>=3&&widest>=6)corners.push({at:here.p,angle:0,junction:true});
  }
  const count=want.outlets-sites.length,used=new Set();
  for(let i=0;i<count*3&&sites.length<want.outlets;i++){
   // About the town's own middle: a town on one bank of a river stands off the sheet's.
   const r=radius*.85*Math.sqrt((i%count+.5)/count),a=i*2.39996323,target=[centre[0]+Det.cos(a)*r,centre[1]+Det.sin(a)*r];
   const order=corners.map((c,k)=>[k,Det.hypot(c.at[0]-target[0],c.at[1]-target[1])]).filter(x=>x[1]<spacing*1.5).sort((x,y)=>x[1]-y[1]||x[0]-y[0]);
   for(const [k] of order){
    if(used.has(k))continue;const c=corners[k];
    if(sites.some(s=>Det.hypot(s.at[0]-c.at[0],s.at[1]-c.at[1])<spacing))continue;
    const poly=emit.ring(c.at[0],c.at[1],c.junction?5:6,c.junction?5:6,c.angle);used.add(k);
    if(!inTown(c.at)||!(c.junction?clearSite(poly):fits(poly)))continue;
    sites.push({at:c.at,poly,angle:c.angle,name:'a street corner'});break;
   }
  }
  // A town built up to most of its corners may leave none free near a target: the
  // rest go to the free corners nearest its middle, a little closer together.
  // (A river town of 4,000 whose deep blocks are built round their back streets sited
  // four of its five outlets.)
  const rest=corners.map((c,k)=>[k,Det.hypot(c.at[0]-centre[0],c.at[1]-centre[1])]).sort((x,y)=>x[1]-y[1]||x[0]-y[0]);
  for(const [k] of rest){
   if(sites.length>=want.outlets)break;
   if(used.has(k))continue;const c=corners[k];
   if(sites.some(s=>Det.hypot(s.at[0]-c.at[0],s.at[1]-c.at[1])<spacing*.6))continue;
   const poly=emit.ring(c.at[0],c.at[1],c.junction?5:6,c.junction?5:6,c.angle);used.add(k);
   if(!inTown(c.at)||!(c.junction?clearSite(poly):fits(poly)))continue;
   sites.push({at:c.at,poly,angle:c.angle,name:'a street corner'});
  }
 }

 // Serve each site from the source that reaches it by the shortest pipe.
 for(const site of sites){
  let best=null;
  for(const [n,d] of nearestNodes(site.at,80,6)){
   if(!clearOfBuildings(site.at,nodes[n].p)||wetSegment(site.at,nodes[n].p))continue;
   for(const s of sources){const total=s.dist[n]+d;if(!Number.isFinite(total)||h(site.at)>s.head-HEAD_LOSS*total)continue;if(!best||total<best.total-1e-9)best={s,n,d,total};}
  }
  site.best=best;
 }
 const served=sites.filter(s=>s.best),plan=validateWaterSystem(recipe.waterSystem);
 const liftUsed=served.some(s=>s.best.s===lift);
 let liftFeature=null;
 if(liftUsed){
  emit.reserve(lift.poly);
  liftFeature=emit.area('cistern',lift.poly,{asset:'cistern',angle:round(lift.angle),role:'conduit-head',lift:'water-wheel',water_source:'river',name:'Water-wheel lift',head_m:tenth(LIFT_M),notes:`A wheel turned by the river lifts its water about ${LIFT_M} m into a tank, which feeds the town’s conduits.`});
  lift.id=liftFeature.id;
 }
 // Fountains and wells, in site order.
 let fountainN=0,wellN=0;
 for(const site of sites){
  if(site.best){
   emit.reserve(site.poly);
   const fall=site.best.s.head-h(site.at);
   site.feature=emit.area('fountain',site.poly,{asset:'fountain',angle:round(site.angle),role:'public-fountain',source:site.best.s.id,name:`Public fountain ${++fountainN}`,fall_m:tenth(fall),pipe_m:Math.round(site.best.total),
    notes:`Fed from ${site.best.s.name.toLowerCase()} by ${Math.round(site.best.total).toLocaleString('en')} m of pipe, falling ${tenth(fall)} m on the way.`});
   result.fountains++;
  }else if(want.groundwater){
   const well=emit.ring(site.at[0],site.at[1],5,5,site.angle);emit.reserve(well);
   site.feature=emit.area('well',well,{asset:'well',angle:round(site.angle),role:'square-well',water_source:'well',name:`Public well ${++wellN}`,depth_m:plan.groundwaterDepthM,
    notes:'No source stands high enough to bring water here downhill, so this outlet draws from the ground.'});
   result.wells++;
  }
 }
 // The conduits: nearest outlet first, each branch drawn back only as far as
 // the pipe already laid, so shared mains are drawn once.
 const drawn=new Map(),legsDrawn=new Set();
 for(const site of served.slice().sort((a,b)=>a.best.total-b.best.total)){
  const {s,n,d}=site.best;if(!drawn.has(s))drawn.set(s,new Set());const done=drawn.get(s);
  const chain=[n];let cur=n;
  while(!done.has(cur)&&s.prev[cur]>=0){cur=s.prev[cur];chain.push(cur);}
  const reachesSource=!done.has(cur);
  for(const k of chain)done.add(k);
  const pts=[site.at,...chain.map(k=>nodes[k].p)].reverse().map(p=>p.map(round));
  const sourceId=s===lift?lift.id:s.id;
  if(reachesSource&&!legsDrawn.has(s.id+':'+cur)){
   legsDrawn.add(s.id+':'+cur);
   const leg=[s.at,nodes[cur].p].map(p=>p.map(round)),legLength=length(leg);
   if(legLength>.5){
    const open=legLength>=60;
    emit.path('conduit',leg,{width:open?3:1.6,role:open?'aqueduct':'conduit',source:sourceId,name:open?'Aqueduct':'Water conduit',length_m:Math.round(legLength),
     notes:open?`Carries water from ${s.name.toLowerCase()} across open ground to the town’s mains.`:`Joins ${s.name.toLowerCase()} to the mains under the street.`});
    result.conduits++;
   }
  }
  if(pts.length>=2&&length(pts)>.5){
   emit.path('conduit',pts,{width:1.6,role:'conduit',source:sourceId,outlet:site.feature.id,name:'Water conduit',length_m:Math.round(length(pts)),
    notes:`A pipe under the street, carrying water downhill to ${site.feature.properties.name.toLowerCase()}.`});
   result.conduits++;
  }
 }
 if(sites.length<want.outlets)result.warnings.push(note('Public water: {sited} of {wanted} fountains or wells could be sited in the squares and street corners.',{sited:sites.length,wanted:want.outlets}));
 const dry=sites.length-result.fountains-result.wells;
 if(dry)result.warnings.push(dry===1
  ?note('Public water: {count} outlet could not be fed downhill from any source and the ground holds no water for a well.',{count:dry})
  :note('Public water: {count} outlets could not be fed downhill from any source and the ground holds no water for a well.',{count:dry}));
 result.terrain=terrain.basis;
 return result;
}

/** The town's public water as it stands, after any edits. */
export function waterNetworkReport(recipe,features,{village}={}){
 const population=Number(recipe?.settlement?.population)||0;
 const isVillage=village??villagePlan(recipe);
 const want=waterNetworkPlan(recipe,{village:isVillage});
 const shown=(features||[]).filter(f=>f?.properties&&!f.properties.hidden);
 const fountains=shown.filter(f=>f.properties.kind==='fountain').length;
 const wells=shown.filter(f=>f.properties.kind==='well'&&f.properties.role==='square-well').length;
 const lines=shown.filter(f=>f.properties.kind==='conduit'&&f.geometry?.type==='LineString');
 const metres=role=>Math.round(lines.filter(f=>(f.properties.role==='aqueduct')===(role==='aqueduct')).reduce((s,f)=>s+length(f.geometry.coordinates),0));
 const outlets=fountains+wells;
 return {
  model:'illustrative-water-network-v1',population,demand_m3_day:Math.round(want.demand_m3_day*10)/10,
  outlets_needed:want.outlets,fountains,square_wells:wells,
  lifts:shown.filter(f=>f.properties.role==='conduit-head').length,
  conduits:lines.length,pipe_m:metres('conduit'),aqueduct_m:metres('aqueduct'),
  people_per_outlet:outlets?Math.round(population/outlets):null,
 };
}

/** One line for the water summary, or '' when the town has no network to describe. */
/* A figure in the reader's groups and decimal mark (web/formatting.js); in English, and
   in a worker without the formatter, as toLocaleString('en') wrote it. */
const shownNumber=n=>globalThis.AtlasFormatting?.localeString?.(n,{},'en')??n.toLocaleString('en');
// Its report in the reader's language (web/interface-language.js), English in a worker.
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)??key.replace(/\{(\w+)\}/g,(match,name)=>name in values?String(values[name]):match);
export function waterNetworkSummary(report){
 if(!report||(!report.outlets_needed&&!report.fountains&&!report.conduits))return '';
 const parts=[];
 const pipe={count:report.fountains,metres:shownNumber(report.pipe_m+report.aqueduct_m),
  aqueduct:report.aqueduct_m?' '+t('({metres} m of it aqueduct)',{metres:shownNumber(report.aqueduct_m)}):''};
 if(report.fountains)parts.push(report.fountains===1?t('1 public fountain fed by {metres} m of conduit{aqueduct}',pipe)
  :t('{count} public fountains fed by {metres} m of conduit{aqueduct}',pipe));
 if(report.square_wells)parts.push(report.square_wells===1?t('1 public well where no source stands high enough')
  :t('{count} public wells where no source stands high enough',{count:report.square_wells}));
 if(report.lifts)parts.push(t('a water wheel lifts river water into the mains'));
 if(!parts.length)parts.push(t('no public fountain or well'));
 const demand={parts:parts.join('; '),count:report.outlets_needed,demand:shownNumber(report.demand_m3_day)};
 return report.outlets_needed===1?t('{parts}. About 1 outlet running a litre a second would meet {demand} m³ a day.',demand)
  :t('{parts}. About {count} outlets running a litre a second would meet {demand} m³ a day.',demand);
}
