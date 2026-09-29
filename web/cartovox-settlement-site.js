/* SPDX-License-Identifier: MIT
 * CartoVox settlement site: the water a town is built beside, laid down BEFORE its
 * streets, and the way the street plan is made to respect it.
 *
 * The earlier sheet planned the town on dry ground and then drew the river through the
 * middle of it. Every house that ended up in the water was deleted, every street under
 * it was hidden beneath the paint, a bridge was whichever street happened to run
 * furthest across, and the wall was cut wherever it got wet. That is why towns came out
 * as two slivers either side of a river as wide as themselves, joined by one orange
 * line that met no street on either bank.
 *
 * Here the river (or lake, or sea) is part of the site. It is placed first, beside the
 * town rather than through its market; its banks become quays; streets stop at them;
 * and the town crosses at a few deliberate bridges, each square to the flow at a narrow
 * reach and landing on a street on both banks. The plan's calibration then grows the
 * town to carry its people on the ground that is actually dry.
 */
import {riverChannel,lakeShore,coastShore} from './cartovox-settlement-banks.js';
import {grownRing} from './cartovox-settlement-outline.js';
import {partitionPathByPolygons,pathLength} from './cartovox-settlement-paths.js';
import {pointInRing,dist,bbox} from './cartovox-settlement-geom.js';

const round=v=>Math.round(v*1000)/1000;
function random(seed){let a=(seed^0x51e5a7)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}

/* A waterside street runs this far (its centre line) from the water's edge. */
export const QUAY_M=7;
/* Hydraulic geometry (Leopold and Maddock): bankfull width about 4 Q^0.5 on mean flow. */
export const WIDTH_PER_ROOT_DISCHARGE=4;
/* The widest a river drawn from world evidence may be, as a share of the town's first
   radius estimate. A 26 km world cell records the biggest channel anywhere in it; the
   town beside it is drawn at the reach it actually stands on, never wider than this. */
export const RIVER_SHARE_OF_TOWN=.3;
export const MIN_RIVER_M=4;

/** The first radius the town planner will try, from population alone (as planTown). */
export function firstRadius(recipe){
 const b=recipe.settlement,village=recipe.engine==='village'||recipe.engine==='auto'&&b.population<=1000;
 const target=Math.max(1,Math.ceil(b.population/(b.urbanDensity||(village?4:8))));
 const pinned=recipe.townPlan?.radius;
 return Number.isFinite(pinned)&&pinned>0?pinned:Math.max(70,Math.sqrt(target)*(village?10:9));
}

/** The width the sheet draws a river at: the recipe's own when authored, capped to the town's scale when it came from the world. */
export function drawnRiverWidth(plan,r0){
 const asked=Number(plan.riverWidthM)||8;
 if(plan.basis!=='world-evidence')return asked;
 return Math.max(MIN_RIVER_M,Math.min(asked,Math.max(10,r0*RIVER_SHARE_OF_TOWN)));
}

/**
 * The site's surface water. Returns {kind, width, at(radius)}; `at` gives the bodies for
 * a plan radius: [{kind, ring, corridor, centre?, properties}], plus bars, a lake basin,
 * `side(p)` (+1 on the town's bank of a river, -1 across it) and `straddle` (the town is
 * built on both banks). The water's shape is fixed by the recipe; only its distance from
 * the town's middle follows the radius, so every calibration pass sees the same river.
 */
export function planSite(recipe,plan,{seed,relief=null,sheetHalf}){
 const r0=firstRadius(recipe),rng=random(seed),b=recipe.settlement;
 const surface=plan.surface;
 if(surface==='river'){
  const width=drawnRiverWidth(plan,r0);
  // Long enough to run off any sheet the calibrated town can ask for.
  const reach=Math.max(sheetHalf*1.6,r0*12);
  const side=rng()<.5?1:-1;
  // A large town on a modest river is built across it; anything else stands on one bank,
  // with the river along one side of it and a bridge to the far bank.
  const straddle=b.population>=2500&&width<=r0*.22&&rng()<.6;
  // Through a town a river runs in a gentle reach (towns were built where it did, and
  // embanked it); beside one it may bend more, but not loop back across the town.
  const channel=riverChannel({half:sheetHalf,width,bearingDeg:plan.bearingDeg,form:plan.riverForm,floodplainM:plan.floodplainWidthM,seed,quay:QUAY_M,reach,beltMax:straddle?Math.max(width*1.2,r0*.1):Math.max(width*2,r0*.35)});
  if(!channel.ring||!channel.corridor)return null;
  // How far the water stands off the town's middle, as a share of the plan radius: a
  // street village runs along its bank, a ring town keeps its market back from it.
  const roll=rng(),gapFor=archetype=>straddle?.08+roll*.06:archetype==='linear'||archetype==='harbour'?.1+roll*.08:archetype==='twin'?.22+roll*.1:.3+roll*.14;
  const braided=plan.riverForm==='braided',w=width*(braided?2.2:1);
  const angle=plan.bearingDeg*Math.PI/180-Math.PI/2,n=[-Math.sin(angle),Math.cos(angle)];
  const properties={regime:plan.riverRegime,width_m:round(width),...(width<plan.riverWidthM-.01?{regional_width_m:round(plan.riverWidthM)}:{}),channel_form:plan.riverForm,showLabel:true,
   notes:width<plan.riverWidthM-.01
    ?`Banks traced from a water mask at this scale. The saved world records a channel up to ${Math.round(plan.riverWidthM)} m wide somewhere in this world cell; the reach beside the town is drawn ${Math.round(width)} m wide so the town keeps its own scale. Reshape it to match a site survey.`
    :'Banks traced from a water mask at this scale: bends from the channel form, wider and cut back on the outside of each bend. Reshape them to match a site survey.'};
  const name=`${plan.riverRegime==='none'||plan.riverRegime==='unknown'?'':plan.riverRegime+' '}river`.trim();
  const at=(radius,archetype=null)=>{
   const gap=straddle?Math.max(16,radius*gapFor(archetype)):radius*gapFor(archetype);
   const offset=side*(gap+channel.beltHalf+w/2);
   const move=p=>[round(p[0]+n[0]*offset),round(p[1]+n[1]*offset)];
   const centre=channel.centre.map(c=>({...c,p:move(c.p)}));
   const body={kind:'river',ring:channel.ring.map(move),corridor:channel.corridor.map(move),centre,name,properties};
   // Which bank a point is on: the side of the nearest centreline point, found through a
   // coarse bucket grid (the wall asks this of every cell of its raster).
   const B=Math.max(40,w*2),buckets=new Map(),keyOf=(i,j)=>i*65536+j;
   centre.forEach((c,k)=>{const key=keyOf(Math.floor(c.p[0]/B),Math.floor(c.p[1]/B));if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push(k);});
   const sideOf=p=>{
    const i0=Math.floor(p[0]/B),j0=Math.floor(p[1]/B);let best=Infinity,s=0;
    for(let r=0;r<64;r++){
     for(let i=i0-r;i<=i0+r;i++)for(let j=j0-r;j<=j0+r;j++){
      if(Math.max(Math.abs(i-i0),Math.abs(j-j0))!==r)continue;
      for(const k of buckets.get(keyOf(i,j))||[]){const c=centre[k],d=(p[0]-c.p[0])**2+(p[1]-c.p[1])**2;if(d<best){best=d;s=(p[0]-c.p[0])*-c.u[1]+(p[1]-c.p[1])*c.u[0];}}
     }
     // Anything in a ring further out is at least r*B away.
     if(best<Infinity&&Math.sqrt(best)<=r*B)break;
    }
    return s;
   };
   const home=Math.sign(sideOf([0,0]))||1;
   return {bodies:[body],bars:channel.bars.map(bar=>({...bar,points:bar.points.map(move)})),basin:null,straddle,
    side:p=>Math.sign(sideOf(p))===home?1:-1,width,offset};
  };
  return {kind:'river',width,straddle,at};
 }
 if(surface==='lake'||surface==='coast'){
  const u=[Math.sin(plan.bearingDeg*Math.PI/180),-Math.cos(plan.bearingDeg*Math.PI/180)];
  const lake=surface==='lake'?lakeShore({radius:r0,bearingDeg:plan.bearingDeg,relief,seed}):null;
  const ring=lake?lake.ring:coastShore({half:Math.max(sheetHalf*2,r0*8),radius:r0,shore:r0*.72,bearingDeg:plan.bearingDeg,relief,seed});
  if(!ring)return null;
  const corridor=grownRing(ring,{grow:QUAY_M,cell:2,window:Math.max(sheetHalf,r0*3)});
  const name=surface==='lake'?`${plan.lakeRegime==='none'||plan.lakeRegime==='unknown'?'':plan.lakeRegime+' '}lake`.trim():'Coast';
  const properties=surface==='lake'?{regime:plan.lakeRegime,showLabel:true,notes:'Shore traced where the ground of the lake basin meets the water: bays up the low ground, headlands on the spurs. Reshape it to match a site survey.'}
   :{showLabel:true,notes:'Shoreline traced at this scale, indented where the land has relief; reshape it to match a site survey.'};
  const at=radius=>{
   const k=(radius-r0)*(surface==='lake'?.82:.72),move=p=>[round(p[0]+u[0]*k),round(p[1]+u[1]*k)];
   const body={kind:surface,ring:ring.map(move),corridor:corridor?corridor.map(move):null,name,properties};
   const basin=lake?(p=>lake.basin([p[0]-u[0]*k,p[1]-u[1]*k])):null;
   return {bodies:[body],bars:lake?lake.islands.map(points=>({points:points.map(move),island:true,lake:true})):[],basin,straddle:false,side:()=>1};
  };
  return {kind:surface,at};
 }
 return null;
}

/* Fraction of a ring's interior that lies in any of `rings`, on a coarse sample grid. */
export function wetShare(ring,rings){
 const box=bbox(ring);let inside=0,wet=0;
 for(let i=0;i<7;i++)for(let j=0;j<7;j++){
  const p=[box.x0+(i+.5)/7*box.w,box.y0+(j+.5)/7*box.h];
  if(!pointInRing(p,ring))continue;inside++;
  if(rings.some(r=>pointInRing(p,r)))wet++;
 }
 return inside?wet/inside:0;
}

/* The stretches of a closed ring inside the disc of radius `r` about the origin, each an
   open polyline cut exactly where the ring crosses the circle. */
export function clipRingToDisc(ring,r){
 const n=ring.length,inside=p=>Math.hypot(p[0],p[1])<r;
 const cross=(a,b)=>{// the parameters t in (0,1) where a->b meets the circle, sorted
  const d=[b[0]-a[0],b[1]-a[1]],A=d[0]*d[0]+d[1]*d[1],B=2*(a[0]*d[0]+a[1]*d[1]),C=a[0]*a[0]+a[1]*a[1]-r*r,disc=B*B-4*A*C;
  if(A<1e-12||disc<0)return [];const q=Math.sqrt(disc);return [(-B-q)/(2*A),(-B+q)/(2*A)].filter(t=>t>0&&t<1);};
 const at=(a,b,t)=>[round(a[0]+(b[0]-a[0])*t),round(a[1]+(b[1]-a[1])*t)];
 const runs=[];let run=null;
 // Start from a vertex outside the disc so no stretch wraps round the ring's start.
 const start=ring.findIndex(p=>!inside(p));
 if(start<0)return [];
 for(let k=0;k<n;k++){
  const a=ring[(start+k)%n],b=ring[(start+k+1)%n];
  if(run)run.push(a);
  for(const t of cross(a,b)){const p=at(a,b,t);if(run){run.push(p);runs.push(run);run=null;}else run=[p];}
 }
 if(run)runs.push(run);
 return runs.filter(r=>r.length>=2);
}

/* A polyline with every contact point lying on it made one of its corners. */
function withContacts(run,contacts){
 const out=[run[0]];
 for(let i=1;i<run.length;i++){
  const a=run[i-1],b=run[i],dx=b[0]-a[0],dy=b[1]-a[1],l2=dx*dx+dy*dy||1e-12,on=[];
  for(const c of contacts){
   const t=((c[0]-a[0])*dx+(c[1]-a[1])*dy)/l2;if(t<-1e-9||t>1+1e-9)continue;
   if(Math.hypot(a[0]+dx*t-c[0],a[1]+dy*t-c[1])>.02)continue;
   on.push({t,c});
  }
  on.sort((p,q)=>p.t-q.t);
  for(const {t,c} of on){
   if(t<1e-6){out[out.length-1]=c;continue;}
   if(Math.hypot(out.at(-1)[0]-c[0],out.at(-1)[1]-c[1])<.02){out[out.length-1]=c;continue;}
   out.push(c);
  }
  if(Math.hypot(out.at(-1)[0]-b[0],out.at(-1)[1]-b[1])>=.02)out.push(b);
 }
 return out;
}

/* Where a ray from `p` along `d` first crosses `ring`, or null. */
function rayHit(p,d,ring,limit){
 let best=null;
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],e=[b[0]-a[0],b[1]-a[1]],den=d[0]*e[1]-d[1]*e[0];
  if(Math.abs(den)<1e-12)continue;
  const t=((a[0]-p[0])*e[1]-(a[1]-p[1])*e[0])/den,s=((a[0]-p[0])*d[1]-(a[1]-p[1])*d[0])/den;
  if(t>1e-6&&t<=limit&&s>=0&&s<=1&&(!best||t<best.t))best={t,point:[p[0]+d[0]*t,p[1]+d[1]*t]};
 }
 return best;
}

/**
 * Fit the street plan to the site's water. `lines` are the plan's polylines
 * ({pts, cls, width, role}). Returns {lines, bridges, shore}: the plan with every street
 * stopped at the water's edge, quays along each bank within the town, and bridges.
 *
 * A bridge is set where a main street met the river, moved to the narrowest reach
 * within two channel widths of it and turned square to the flow; it runs from the quay
 * on one bank to the quay on the other, so it lands on a street at both ends.
 */
export function fitPlanToWater(lines,site,{radius,population=1000,obstacles=[],toward=[0,0]}){
 const bodies=site?.bodies||[];
 const corridors=bodies.map(b=>b.corridor||b.ring).filter(Boolean);
 const blocking=[...corridors,...obstacles];
 if(!blocking.length)return {lines,bridges:[],shore:[]};
 const out=[],crossings=[],contacts=[];
 for(const line of lines){
  const parts=partitionPathByPolygons(line.pts,blocking);
  parts.sections.forEach((section,i)=>{
   if(!section.wet){
    if(pathLength(section.points)<=1)return;
    // A street cut at the quay line ends exactly on it, and that point is put into the
    // quay as a corner too (below): the two meet at a shared node, which the graph joins
    // without having to find, or miss, a crossing a hair's breadth from a street's end.
    const pts=section.points.slice();
    if(parts.sections[i-1]?.wet)contacts.push(pts[0]);
    if(parts.sections[i+1]?.wet)contacts.push(pts.at(-1));
    out.push({...line,pts});return;
   }
   const before=parts.sections[i-1],after=parts.sections[i+1];
   if(before&&!before.wet&&after&&!after.wet)crossings.push({line,points:section.points});
  });
 }
 // Quays: the corridor's edge wherever the town reaches it.
 // Across a wide river the far quay lies further out: it is laid as far again as the
 // river is wide, so a bridge from the town's bank has a street to land on.
 const across=Math.max(0,...bodies.filter(b=>b.centre?.length).flatMap(b=>b.centre.map(c=>c.left+c.right)));
 const shore=[],reach=radius*1.1+across;
 for(const body of bodies){
  const ring=body.corridor;if(!ring)continue;
  for(const run of clipRingToDisc(ring,reach)){
   if(pathLength(run)<8)continue;
   shore.push(run);
  }
 }
 // Bridges over rivers with a traced centreline.
 const bridges=[];
 const rivers=bodies.filter(b=>b.kind==='river'&&b.centre?.length&&b.corridor);
 if(rivers.length){
  const river=rivers[0],centre=river.centre;
  const limit=population>=10000?(site.straddle?3:2):population>=3000&&site.straddle?2:1;
  const nearestAt=p=>{let best=0,bd=Infinity;centre.forEach((c,i)=>{const d=dist(c.p,p);if(d<bd){bd=d;best=i;}});return best;};
  const along=Math.max(2,Math.round(2*Math.max(...centre.map(c=>c.left+c.right))/Math.max(1,dist(centre[0].p,centre[1]?.p||centre[0].p))));
  const candidates=[];
  for(const crossing of crossings){
   const mid=crossing.points[Math.floor(crossing.points.length/2)];
   if(!river.corridor||!pointInRing(mid,river.corridor))continue;
   candidates.push({i:nearestAt(mid),cls:crossing.line.cls??3,width:crossing.line.width??6,score:-(crossing.line.cls??3)*100+Math.hypot(...mid)/radius*40});
  }
  // A river beside the town is always bridged, even where no street happened to meet it.
  if(!candidates.length){const i=nearestAt(toward);if(dist(centre[i].p,toward)<radius*1.25)candidates.push({i,cls:5,width:8,score:0,forced:true});}
  candidates.sort((a,b)=>a.score-b.score||a.i-b.i);
  const minGap=Math.max(60,radius*.35);
  for(const candidate of candidates){
   if(bridges.length>=limit)break;
   // The narrowest reach nearby: less to span, and banks that hold. In a braided river
   // the open water is what counts: a crossing resting on a gravel bar or an island
   // spans only the threads between them.
   const bars=site.bars||[];
   const open=j=>{const c=centre[j],w=c.left+c.right;if(!bars.length)return w;
    const nrm=[-c.u[1],c.u[0]],a=[c.p[0]+nrm[0]*w,c.p[1]+nrm[1]*w],z=[c.p[0]-nrm[0]*w,c.p[1]-nrm[1]*w];
    return w-partitionPathByPolygons([a,z],bars.map(b=>b.points)).wet.reduce((n,piece)=>n+pathLength(piece),0)*.75;};
   // Both abutments must land on the town's quays (inside the reach they are laid in).
   const ends=j=>{const c=centre[j],nrm=[-c.u[1],c.u[0]],span=(c.left+c.right)/2+QUAY_M*4;
    const a=rayHit(c.p,nrm,river.corridor,span*2),z=rayHit(c.p,[-nrm[0],-nrm[1]],river.corridor,span*2);
    return a&&z&&Math.hypot(...a.point)<reach*.98&&Math.hypot(...z.point)<reach*.98?{a,z}:null;};
   let best=null,bestOpen=Infinity;
   for(let j=Math.max(1,candidate.i-along*(bars.length?2:1));j<=Math.min(centre.length-2,candidate.i+along*(bars.length?2:1));j++){
    const o=open(j);
    if(!(o<bestOpen-.5||Math.abs(o-bestOpen)<=.5&&best!==null&&Math.abs(j-candidate.i)<Math.abs(best-candidate.i)))continue;
    if(!ends(j))continue;
    best=j;bestOpen=o;
   }
   if(best===null)continue;
   const {a,z}=ends(best);
   const mid=[(a.point[0]+z.point[0])/2,(a.point[1]+z.point[1])/2];
   if(bridges.some(b=>dist(b.mid,mid)<minGap))continue;
   const width=Math.max(5,Math.min(9,candidate.width));
   bridges.push({a:a.point.map(round),b:z.point.map(round),mid,width,cls:Math.max(4,candidate.cls),forced:!!candidate.forced});
  }
  // A bridge no street led to gets its street: from the town's end of it to the middle
  // of the town, crossing whatever lanes lie between, so it lands on the plan.
  for(const bridge of bridges){
   if(!bridge.forced)continue;
   const near=dist(bridge.a,toward)<dist(bridge.b,toward)?bridge.a:bridge.b;
   out.push({pts:[near,toward],cls:5,width:8,role:'bridge-street',kind:'main'});
  }
  for(const bridge of bridges){out.push({pts:[bridge.a,bridge.b],cls:bridge.cls,width:bridge.width,role:'bridge',kind:'bridge'});contacts.push(bridge.a,bridge.b);}
 }
 for(const run of shore)out.push({pts:withContacts(run,contacts),cls:4,width:6,role:'quay',kind:'town'});
 return {lines:out,bridges,shore};
}

/** Faces mostly in water are the water itself, not ground to build on. */
export function isWetFace(ring,waterRings){return waterRings.length>0&&wetShare(ring,waterRings)>=.3;}

