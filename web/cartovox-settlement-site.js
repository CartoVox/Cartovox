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
import {riverChannel,lakeShore,coastShore,islandShore,channelWidth} from './cartovox-settlement-banks.js';
import {villagePlan,hamletPlan,FARMSTEAD_PEOPLE} from './cartovox-settlement-castle.js';
import {grownRing} from './cartovox-settlement-outline.js';
import {partitionPathByPolygons,pathLength} from './cartovox-settlement-paths.js';
import {pointInRing,dist,bbox} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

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
/* How far a village's lake or sea reaches in past its plan's outermost waterside street. */
export const VILLAGE_SHORE_BITE_M=12;
const SHORE_STRIP_M=8;

/** The first radius the town planner will try, from population alone (as planTown). */
export function firstRadius(recipe){
 const b=recipe.settlement,village=villagePlan(recipe);
 const target=Math.max(1,Math.ceil(b.population/(b.urbanDensity||(hamletPlan(recipe)?FARMSTEAD_PEOPLE:village?4:8))));
 const pinned=recipe.townPlan?.radius;
 return Number.isFinite(pinned)&&pinned>0?pinned:Math.max(70,Math.sqrt(target)*(village?10:9));
}

/** The width the sheet draws a river at: the recipe's own when authored, capped to the town's scale when it came from the world. */
export function drawnRiverWidth(plan,r0){
 const asked=Number(plan.riverWidthM)||8;
 if(plan.basis!=='world-evidence')return asked;
 return Math.max(MIN_RIVER_M,Math.min(asked,Math.max(10,r0*RIVER_SHARE_OF_TOWN)));
}

/* Which bank a point is on: the side of the nearest centreline point, found through a
   coarse bucket grid (the wall asks this of every cell of its raster). */
function bankSide(centre,w){
 const B=Math.max(40,w*2),buckets=new Map(),keyOf=(i,j)=>i*65536+j;
 centre.forEach((c,k)=>{const key=keyOf(Math.floor(c.p[0]/B),Math.floor(c.p[1]/B));if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push(k);});
 return p=>{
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
}

/* The part of a closed ring where keep(p) >= 0 (Sutherland-Hodgman against one line). */
function clipRing(ring,keep){
 const out=[];
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],ka=keep(a),kb=keep(b);
  if(ka>=0)out.push(a);
  if((ka>=0)!==(kb>=0)){const t=ka/(ka-kb);out.push([round(a[0]+(b[0]-a[0])*t),round(a[1]+(b[1]-a[1])*t)]);}
 }
 return out;
}

/**
 * A river course the world drew, as a frame for the channel (riverChannel's `axis`).
 * `points` are the course in the town's metres (x east, y south), downstream. Local x runs
 * down the course from the point nearest the town's centre, local y across it to the right
 * of the flow, so the bends riverChannel lays along a straight axis follow the course
 * instead. Near a vertex the direction turns smoothly over `blend` metres either side;
 * positions stay on the course. Beyond its ends the course runs on straight.
 * Returns {map(x,y), angle(x), offset, length}: `offset` is how far the town's centre
 * stands across the course (positive to the right of the flow, as the sheet is drawn with y south).
 */
export function courseFrame(points,{blend=150}={}){
 const pts=[];
 for(const p of points){const q=[Number(p[0]),Number(p[1])];if(!pts.length||Det.hypot(q[0]-pts.at(-1)[0],q[1]-pts.at(-1)[1])>1e-6)pts.push(q);}
 if(pts.length<2)return null;
 const s=[0],dir=[];
 for(let i=1;i<pts.length;i++){const dx=pts[i][0]-pts[i-1][0],dy=pts[i][1]-pts[i-1][1],d=Det.hypot(dx,dy);s.push(s[i-1]+d);dir.push([dx/d,dy/d]);}
 const L=s.at(-1);
 let s0=0,best=Infinity,offset=0;
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],u=dir[i-1],len=s[i]-s[i-1],t=Math.max(0,Math.min(len,-a[0]*u[0]-a[1]*u[1])),q=[a[0]+u[0]*t,a[1]+u[1]*t],d=Det.hypot(q[0],q[1]);
  if(d<best){best=d;s0=s[i-1]+t;offset=-q[0]*-u[1]+-q[1]*u[0];}
 }
 const segment=t=>{let k=0;while(k<dir.length-1&&t>s[k+1])k++;return k;};
 const mix=(u,v,f)=>{const x=u[0]*(1-f)+v[0]*f,y=u[1]*(1-f)+v[1]*f,d=Det.hypot(x,y)||1;return [x/d,y/d];};
 const direction=t=>{
  const k=segment(t);let u=dir[k];
  if(k>0&&t-s[k]<blend)u=mix(dir[k-1],dir[k],.5+.5*Math.max(0,t-s[k])/blend);
  else if(k<dir.length-1&&s[k+1]-t<blend)u=mix(dir[k],dir[k+1],.5-.5*Math.max(0,s[k+1]-t)/blend);
  return u;
 };
 const at=t=>{const k=segment(t),u=dir[k],d=t-s[k];return [pts[k][0]+u[0]*d,pts[k][1]+u[1]*d];};
 return {offset,length:L,s0,first:pts[0],firstDir:dir[0],last:pts.at(-1),lastDir:dir.at(-1),
  map:(x,y)=>{const t=s0+x,p=at(t),u=direction(t);return [p[0]-u[1]*y,p[1]+u[0]*y];},
  angle:x=>{const u=direction(s0+x);return Det.atan2(u[1],u[0]);}};
}

/**
 * The river a world draws, on its own course: laid along `plan.course` where it runs, not
 * moved to suit the plan. Only where the course would put the town's market in the water
 * is it set off sideways, just far enough to clear it (`course_shift_m` says how far).
 */
function riverOnCourse(recipe,plan,{seed,sheetHalf,r0,width,name,properties}){
 const b=recipe.settlement,frame=courseFrame(plan.course);
 if(!frame)return null;
 const reach=Math.max(sheetHalf*1.6,r0*12),w=channelWidth(width,plan.riverForm);
 // A large town on a modest river that runs through it is built on both banks.
 const straddle=b.population>=2500&&width<=r0*.22&&Math.abs(frame.offset)<=r0*.6;
 // The world has drawn where the river runs; at this scale it only bends about that line, within
 // a belt of a couple of channel widths, along the whole sheet (no wider meanders beyond the town).
 const beltMax=straddle?Math.max(width*1.5,r0*.1):Math.max(width*2,r0*.15);
 const lay=shift=>riverChannel({half:sheetHalf,width,bearingDeg:plan.bearingDeg,form:plan.riverForm,floodplainM:plan.floodplainWidthM,seed,quay:QUAY_M,reach,beltMax,calmHalf:null,
  axis:{map:(x,y)=>frame.map(x,y+shift),angle:frame.angle}});
 let channel=lay(0);
 if(!channel.ring||!channel.corridor)return null;
 const clear=channel.beltHalf+w/2+QUAY_M+Math.max(16,r0*.08),home=frame.offset>=0?1:-1;
 const shift=Math.abs(frame.offset)<clear?home*(Math.abs(frame.offset)-clear):0;
 if(shift){channel=lay(shift);if(!channel.ring||!channel.corridor)return null;}
 const body={kind:'river',ring:channel.ring,corridor:channel.corridor,centre:channel.centre,name,
  properties:{...properties,source_basis:'world course',distance_m:round(Math.abs(frame.offset)),...(shift?{course_shift_m:round(Math.abs(shift))}:{})}};
 // Where the world's river rises or ends on the sheet (a town at its source, or where it
 // flows into the sea or a lake) the channel stops there, cut square across its course,
 // instead of running on past the end the world gives it.
 let bars=channel.bars;
 const inSheet=p=>Math.max(Math.abs(p[0]),Math.abs(p[1]))<sheetHalf;
 const ends=[...(inSheet(frame.first)?[{at:frame.map(-frame.s0,shift),u:frame.firstDir}]:[]),...(inSheet(frame.last)?[{at:frame.map(frame.length-frame.s0,shift),u:[-frame.lastDir[0],-frame.lastDir[1]]}]:[])];
 for(const end of ends){
  const keep=q=>(q[0]-end.at[0])*end.u[0]+(q[1]-end.at[1])*end.u[1];
  body.ring=clipRing(body.ring,keep);body.corridor=clipRing(body.corridor,keep);
  body.centre=body.centre.filter(c=>keep(c.p)>=0);
  bars=bars.map(bar=>({...bar,points:clipRing(bar.points,keep)})).filter(bar=>bar.points.length>=3);
  if(body.ring.length<3||body.corridor.length<3||body.centre.length<2)return null;
 }
 if(ends.length)body.properties.course_ends=ends.length;
 const sideOf=bankSide(body.centre,w),bank=Math.sign(sideOf([0,0]))||1;
 const site={bodies:[body],bars,basin:null,straddle,side:p=>Math.sign(sideOf(p))===bank?1:-1,width,offset:frame.offset-shift};
 // The plan's +y side faces the water, as on any river site: its axis runs with the flow
 // when the river lies to the town's right, against it when to its left.
 return {kind:'river',width,straddle,course:true,facing:frame.offset>=0?Math.PI:0,at:()=>site};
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
  if(Array.isArray(plan.course)&&plan.course.length>=2){
   const properties={regime:plan.riverRegime,width_m:round(width),...(width<plan.riverWidthM-.01?{regional_width_m:round(plan.riverWidthM)}:{}),channel_form:plan.riverForm,showLabel:!!plan.waterName,
    notes:'Laid along the course the saved world draws past this town; bends at this scale from the channel form.'};
   const name=plan.waterName||`${plan.riverRegime==='none'||plan.riverRegime==='unknown'?'':plan.riverRegime+' '}river`.trim();
   return riverOnCourse(recipe,plan,{seed,sheetHalf,r0,width,name,properties});
  }
  // Long enough to run off any sheet the calibrated town can ask for.
  const reach=Math.max(sheetHalf*1.6,r0*12);
  const side=rng()<.5?1:-1;
  // A large town on a modest river is built across it; anything else stands on one bank,
  // with the river along one side of it and a bridge to the far bank.
  const straddle=b.population>=2500&&width<=r0*.22&&rng()<.6;
  // Through a town a river runs in a gentle reach (towns were built where it did, and
  // embanked it); beside one it may bend more, but not loop back across the town.
  const channel=riverChannel({half:sheetHalf,width,bearingDeg:plan.bearingDeg,form:plan.riverForm,floodplainM:plan.floodplainWidthM,seed,quay:QUAY_M,reach,beltMax:straddle?Math.max(width*2.5,r0*.22):Math.max(width*3,r0*.35),calmHalf:r0*1.8});
  if(!channel.ring||!channel.corridor)return null;
  // How far the water stands off the town's middle, as a share of the plan radius: a
  // street village runs along its bank, a ring town keeps its market back from it.
  // A river town grows at its crossing: the market stands by the bridgehead, a waterfront
  // street along the quay, the main street running from the bridge. So the near bank lies
  // just off the plan's middle (its market) and the town spreads along it; a ring town
  // with its market a third of its radius back from the water was a disc beside a river
  // with a bridge off to one side. A hill town keeps its hill; a harbour plan puts its
  // quay street on the water.
  const roll=rng(),gapFor=archetype=>straddle?.08+roll*.06:archetype==='hilltop'?.3+roll*.14:archetype==='harbour'?.62+roll*.08:archetype==='linear'?.1+roll*.08:.05+roll*.06;
  const w=channelWidth(width,plan.riverForm);
  const angle=plan.bearingDeg*Math.PI/180-Math.PI/2,n=[-Det.sin(angle),Det.cos(angle)];
  // Labelled with the world's own name for the river and nothing else: "perennial river"
  // is how it flows, not what it is called.
  const properties={regime:plan.riverRegime,width_m:round(width),...(width<plan.riverWidthM-.01?{regional_width_m:round(plan.riverWidthM)}:{}),channel_form:plan.riverForm,showLabel:!!plan.waterName,
   notes:width<plan.riverWidthM-.01
    ?`Banks traced from a water mask at this scale. The saved world records a channel up to ${Math.round(plan.riverWidthM)} m wide somewhere in this world cell; the reach beside the town is drawn ${Math.round(width)} m wide so the town keeps its own scale. Reshape it to match a site survey.`
    :'Banks traced from a water mask at this scale: bends from the channel form, wider and cut back on the outside of each bend. Reshape them to match a site survey.'};
  const name=plan.waterName||`${plan.riverRegime==='none'||plan.riverRegime==='unknown'?'':plan.riverRegime+' '}river`.trim();
  // The bend that swings nearest the town's bank is brought opposite its market: slid
  // down the valley, the reach is the same river, and the bank the plan was told stands
  // a few metres from the market does. Before, a bend could as well put the water a
  // hundred metres off, and the bridge went to wherever a street did meet it.
  const u=[Det.cos(angle),Det.sin(angle)],calm=r0*1.8;
  const slide=s=>{let best=null;for(const c of channel.centre){const x=c.p[0]*u[0]+c.p[1]*u[1];if(Math.abs(x)>calm)continue;const y=(c.p[0]*n[0]+c.p[1]*n[1])*s;if(!best||y<best.y)best={x,y};}return best?best.x:0;};
  const slides={1:slide(1),[-1]:slide(-1)};
  const at=(radius,archetype=null)=>{
   const gap=straddle?Math.max(16,radius*gapFor(archetype)):radius*gapFor(archetype);
   // A harbour plan's quay street is on its +y side (cartovox-settlement-plan.js), which
   // the plan's axis along the valley turns to face +n.
   const bank=archetype==='harbour'&&!straddle?1:side,offset=bank*(gap+channel.beltHalf+w/2),along=-slides[bank];
   const move=p=>[round(p[0]+n[0]*offset+u[0]*along),round(p[1]+n[1]*offset+u[1]*along)];
   const centre=channel.centre.map(c=>({...c,p:move(c.p)}));
   const body={kind:'river',ring:channel.ring.map(move),corridor:channel.corridor.map(move),centre,name,properties};
   const sideOf=bankSide(centre,w);
   const home=Math.sign(sideOf([0,0]))||1;
   return {bodies:[body],bars:channel.bars.map(bar=>({...bar,points:bar.points.map(move)})),basin:null,straddle,
    side:p=>Math.sign(sideOf(p))===home?1:-1,width,offset};
  };
  return {kind:'river',width,straddle,at};
 }
 if(surface==='coast'&&plan.shoreForm==='island'){
  // An island town: the sea all round it but for a causeway to the mainland on the far
  // side from the sea's bearing, its shore just beyond the plan's outer streets so the
  // town is built down to the water all round, its quays and strand on it. (A village's
  // shore comes in to the street that reaches furthest out, less a bite, as on a coast.)
  // Laid again for each radius the calibration tries, so the town always meets it. The
  // causeway stays wider than the quays either side of it, or their setback closed it
  // and the sea's edge became a ring round the whole town.
  const name=plan.waterName||'Sea';
  const properties={showLabel:!!plan.waterName,island:true,notes:'Shoreline of the island traced at this scale; reshape it to match a site survey.'};
  const village=villagePlan(recipe);
  const at=(radius,archetype=null,lines=null)=>{
   let shore=radius*(archetype==='harbour'?.98:.9);
   if(village&&lines?.length)shore=Math.max(...lines.flatMap(line=>line.pts).map(p=>Det.hypot(p[0],p[1])))-VILLAGE_SHORE_BITE_M;
   const ring=islandShore({half:Math.max(sheetHalf*2,radius*8),radius,shore,bearingDeg:plan.bearingDeg,relief,seed,neck:Math.max(QUAY_M*2+16,Math.min(48,radius*.12))});
   if(!ring)return null;
   const corridor=grownRing(ring,{grow:QUAY_M,cell:2,window:Math.max(sheetHalf,radius*3)});
   // The causeway's line (islandShore's landward axis): the town's road comes in down it.
   const angle=plan.bearingDeg*Math.PI/180-Math.PI/2,causeway={u:[-Det.cos(angle),-Det.sin(angle)],shore};
   return {bodies:[{kind:'coast',ring,corridor,name,properties,causeway}],bars:[],basin:null,straddle:false,side:()=>1};
  };
  return {kind:'coast',island:true,at};
 }
 if(surface==='lake'||surface==='coast'){
  const u=[Det.sin(plan.bearingDeg*Math.PI/180),-Det.cos(plan.bearingDeg*Math.PI/180)];
  // A lake in the saved world fills at least a whole world cell (hundreds of square
  // kilometres): from a town on its shore it is a shoreline with the far side out of
  // sight, drawn as a coast is, not a pond-sized bowl a few hundred metres across standing
  // in the fields. A lake an author asks for keeps its basin.
  const bowl=surface==='lake'&&plan.basis!=='world-evidence';
  const lake=bowl?lakeShore({radius:r0,bearingDeg:plan.bearingDeg,relief,seed}):null;
  // A shore the world draws stands where it does: `shoreDistanceM` from the town's centre
  // toward its bearing, kept far enough off for the market to stay dry.
  const placed=!bowl&&Number.isFinite(plan.shoreDistanceM)?Math.max(plan.shoreDistanceM,r0*.3):null;
  const ring=lake?lake.ring:coastShore({half:Math.max(sheetHalf*2,r0*8,(placed??0)*2),radius:r0,shore:placed??r0*.72,bearingDeg:plan.bearingDeg,relief:surface==='lake'?Math.min(relief,150):relief,seed,bay:r0*(b.port?.4:.22)});
  if(!ring)return null;
  const corridor=grownRing(ring,{grow:QUAY_M,cell:2,window:Math.max(sheetHalf,r0*3)});
  const name=plan.waterName||(surface==='lake'?`${plan.lakeRegime==='none'||plan.lakeRegime==='unknown'?'':plan.lakeRegime+' '}lake`.trim():'Coast');
  const properties=surface==='lake'?{regime:plan.lakeRegime,showLabel:!!plan.waterName,notes:'Shore traced where the ground of the lake basin meets the water: bays up the low ground, headlands on the spurs. Reshape it to match a site survey.'}
   :{showLabel:!!plan.waterName,notes:'Shoreline traced at this scale, indented where the land has relief; reshape it to match a site survey.'};
  if(placed!==null){properties.source_basis='world shore';properties.distance_m=round(plan.shoreDistanceM);if(placed>plan.shoreDistanceM+.01)properties.shore_shift_m=round(placed-plan.shoreDistanceM);}
  // A shore town, like a river town, grows along its waterfront: the sea stands about a
  // third of the plan's radius from its market (a harbour plan's quay row and a hill town
  // keep their own distance).
  const shoreShare=archetype=>archetype==='harbour'||archetype==='hilltop'?.72:.34;
  // A village is built down to its water: the lake or the sea is brought in until its
  // shore meets the village's streets (`lines`, the plan's dry street segments), not to
  // a share of a radius the calibration may stretch far past a narrow street village.
  // Measured that way a lake village stood 30 to 110 m back from its lake across a
  // field. Strip by strip across the water's bearing, the shore comes no nearer than the
  // street that reaches furthest toward it, less a bite, so the waterside lane meets the
  // water where it bulges nearest and the strand runs along it from there.
  const village=villagePlan(recipe),v=[-u[1],u[0]];
  const strips=(segments,keep)=>{
   const out=new Map();
   for(const [a,b] of segments){
    const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/SHORE_STRIP_M));
    for(let i=0;i<=n;i++){
     const p=[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n],key=Math.floor((p[0]*v[0]+p[1]*v[1])/SHORE_STRIP_M),x=p[0]*u[0]+p[1]*u[1];
     out.set(key,out.has(key)?keep(out.get(key),x):x);
    }
   }
   return out;
  };
  const shoreStrips=strips(ring.map((p,i)=>[p,ring[(i+1)%ring.length]]),Math.min);
  const shift=(radius,archetype,lines)=>{
   if(placed!==null)return 0;
   if(village&&lines?.length){
    let k=-Infinity;
    for(const [key,x] of strips(lines.map(line=>line.pts),Math.max))if(shoreStrips.has(key))k=Math.max(k,x-shoreStrips.get(key));
    if(Number.isFinite(k))return k-VILLAGE_SHORE_BITE_M;
   }
   return bowl?(radius-r0)*.82:radius*shoreShare(archetype)-r0*.72;
  };
  const at=(radius,archetype=null,lines=null)=>{
   const k=shift(radius,archetype,lines),move=p=>[round(p[0]+u[0]*k),round(p[1]+u[1]*k)];
   const body={kind:surface,ring:ring.map(move),corridor:corridor?corridor.map(move):null,name,properties};
   const basin=lake?(p=>lake.basin([p[0]-u[0]*k,p[1]-u[1]*k])):null;
   return {bodies:[body],bars:lake?lake.islands.map(points=>({points:points.map(move),island:true,lake:true})):[],basin,straddle:false,side:()=>1};
  };
  return {kind:surface,at};
 }
 return null;
}

export function riverTownLayout(site,requested){
 return requested||(site?.kind==='river'&&site.straddle?'twin':undefined);
}
export function bankAxis(axis,site,layout){
 return site?.straddle&&layout==='twin'?axis+Math.PI/2:axis;
}

/* A drawn shore counts as the town's waterfront when its water is at least this wide on
   the whole (twice its area over its outline): a sea or a lake, not a river drawn as a
   ribbon, which the plan crosses by its bridges. */
const DRAWN_SHORE_WIDTH_M=120,DRAWN_SHORE_MIN_M2=20000;

/**
 * The shore an author drew (or a world's field gives) as a town's site: the town is
 * built down to it, its streets meeting the water at its quays and strand, as a village
 * is to the water it lays (planSite). The shore cannot move, so the plan does: at each
 * radius the calibration tries, the town moves toward the water, strip by strip across
 * its bearing, until the street that reaches furthest toward it meets the shore less a
 * bite (`shift`), never by more than 1.4 times the radius. A town (not a village,
 * `village` false) comes further, as a laid shore's does: its shore a third of its radius
 * from its middle (harbour and hill plans 0.72), so its waterfront runs the width of the
 * town rather than touching the water at its nearest stretch. A town with houses enough
 * to line the shore of the small drawn island it stands on (water every way,
 * DRAWN_ISLAND_FRONT_M) stands in the island's middle, planned out to its shore all round
 * (`ringRadius`, the least radius planTown tries), its middle gardened rather than its
 * waterfront. A shore further than the town could reach (more than about twice its first
 * radius past its edge) is not its waterfront, and none is laid. Returns {kind, drawn,
 * at} or null.
 */
export function drawnShoreSite(polygons,{r0,sheetHalf,village=true,population=0}){
 const wide=polygons.filter(ring=>{
  if(!Array.isArray(ring)||ring.length<3||pointInRing([0,0],ring))return false;
  let twice=0,length=0;
  for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length];twice+=a[0]*b[1]-b[0]*a[1];length+=Det.hypot(b[0]-a[0],b[1]-a[1]);}
  const a=Math.abs(twice)/2;
  return a>=DRAWN_SHORE_MIN_M2&&length>0&&2*a/length>=DRAWN_SHORE_WIDTH_M;
 });
 // The nearest point of any wide water to the town's middle.
 let near=null;
 for(const ring of wide)for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length],dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy||1;
  const t=Math.max(0,Math.min(1,-(a[0]*dx+a[1]*dy)/L2)),p=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(p[0],p[1]);
  if(!near||d<near.d)near={d,p,ring};
 }
 if(!near||near.d<1||near.d>r0*2.2+150)return null;
 const u=[near.p[0]/near.d,near.p[1]/near.d],v=[-u[1],u[0]];
 // The shore's nearest reach, strip by strip across the bearing: only the water ahead of
 // the town (a shore behind it is not the one it moves toward).
 const shoreStrips=new Map();
 for(const ring of wide)for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/SHORE_STRIP_M));
  for(let i=0;i<=n;i++){
   const p=[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n],x=p[0]*u[0]+p[1]*u[1];
   if(x<=0)continue;
   const key=Math.floor((p[0]*v[0]+p[1]*v[1])/SHORE_STRIP_M);
   shoreStrips.set(key,Math.min(shoreStrips.get(key)??Infinity,x));
  }
 }
 // How far the water behind the town is, straight back from its nearest shore.
 let behind=Infinity;
 for(const ring of wide)for(let i=0;i<ring.length;i++){
  const p=ring[i],q=ring[(i+1)%ring.length],e=[q[0]-p[0],q[1]-p[1]],den=-u[0]*e[1]+u[1]*e[0];
  if(Math.abs(den)<1e-9)continue;
  const d=(p[0]*e[1]-p[1]*e[0])/den,s=(-p[0]*u[1]+p[1]*u[0])/den;
  if(d>0&&s>=0&&s<=1)behind=Math.min(behind,d);
 }
 const bodies=wide.map((ring,i)=>({kind:'coast',ring,corridor:grownRing(ring,{grow:QUAY_M,cell:2,window:Math.max(sheetHalf,r0*3)}),name:'Coast',
  properties:{showLabel:false,drawn:true,notes:'The shore as drawn.'},index:i}));
 // A town with houses enough to line its small island's shore rings it.
 const island=village?null:drawnIsland(wide,r0);
 const ringed=!!island&&population/8*DRAWN_ISLAND_FRONT_M>=2*Math.PI*island.radius;
 const at=(radius,archetype=null,lines=null)=>{
  let k=Infinity;
  for(const {pts:[a,b]} of lines||[]){
   const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/SHORE_STRIP_M));
   for(let i=0;i<=n;i++){
    const p=[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n],key=Math.floor((p[0]*v[0]+p[1]*v[1])/SHORE_STRIP_M);
    if(shoreStrips.has(key))k=Math.min(k,shoreStrips.get(key)-(p[0]*u[0]+p[1]*u[1]));
   }
  }
  if(ringed)return {bodies,bars:[],basin:null,straddle:false,side:()=>1,shift:island.middle};
  let t=Number.isFinite(k)?k+VILLAGE_SHORE_BITE_M:0;
  // A town whose middle stands nearer the shore than that steps back inland to it:
  // before, a town on a drawn coast 90 m from its middle planned half of every wider
  // plan into the sea and stopped at half its people.
  // It steps back only on ground wider than the plan: an island narrower than that is
  // built across from shore to shore wherever its middle stands.
  // (A village steps back until its streets end at the shore less a bite.)
  const want=village?t:near.d-radius*(archetype==='harbour'||archetype==='hilltop'?.72:.34);
  if(want<0&&behind>2*radius)t=Math.max(-radius*1.4,want);
  else t=Math.max(0,Math.min(radius*1.4,Math.max(t,want)));
  return {bodies,bars:[],basin:null,straddle:false,side:()=>1,shift:[round(u[0]*t),round(u[1]*t)]};
 };
 return {kind:'coast',drawn:true,toward:u,at,ringRadius:ringed?round(island.radius*1.15):0};
}

/* A drawn island is ringed by its town when its houses (a town's eight people to one)
   would line the island's shore at one to every so many metres. */
const DRAWN_ISLAND_FRONT_M=10;

/* The island the town's middle stands on, if the drawn water closes round it within
   about four first radii every way: {middle, radius} (its shore's mean distance from the
   middle of its shore), else null. Rays every 22.5 degrees. */
function drawnIsland(rings,r0){
 const reach=Math.max(600,r0*4),hits=[];
 for(let k=0;k<16;k++){
  const a=k*Math.PI/8,d=[Det.cos(a),Det.sin(a)];
  let best=Infinity;
  for(const ring of rings)for(let i=0;i<ring.length;i++){
   const p=ring[i],q=ring[(i+1)%ring.length],e=[q[0]-p[0],q[1]-p[1]],den=d[0]*e[1]-d[1]*e[0];
   if(Math.abs(den)<1e-9)continue;
   const t=(p[0]*e[1]-p[1]*e[0])/den,s=(p[0]*d[1]-p[1]*d[0])/den;
   if(t>0&&s>=0&&s<=1)best=Math.min(best,t);
  }
  if(best>reach)return null;
  hits.push([d[0]*best,d[1]*best]);
 }
 const middle=[hits.reduce((s,p)=>s+p[0],0)/16,hits.reduce((s,p)=>s+p[1],0)/16];
 const radius=hits.reduce((s,p)=>s+Det.hypot(p[0]-middle[0],p[1]-middle[1]),0)/16;
 return {middle:[round(middle[0]),round(middle[1])],radius};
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
 const n=ring.length,inside=p=>Det.hypot(p[0],p[1])<r;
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
   if(Det.hypot(a[0]+dx*t-c[0],a[1]+dy*t-c[1])>.02)continue;
   on.push({t,c});
  }
  on.sort((p,q)=>p.t-q.t);
  for(const {t,c} of on){
   if(t<1e-6){out[out.length-1]=c;continue;}
   if(Det.hypot(out.at(-1)[0]-c[0],out.at(-1)[1]-c[1])<.02){out[out.length-1]=c;continue;}
   out.push(c);
  }
  if(Det.hypot(out.at(-1)[0]-b[0],out.at(-1)[1]-b[1])>=.02)out.push(b);
 }
 return out;
}

/* A quay's corners are at least this far apart, except where a street meets it. */
export const QUAY_STEP=8;
/* A polyline thinned so consecutive corners are at least `step` apart, keeping both ends
   and every point in `fixed`. */
export function coarsen(run,fixed,step){
 const pinned=p=>fixed.some(c=>Det.hypot(c[0]-p[0],c[1]-p[1])<.02);
 const out=[run[0]];
 for(let i=1;i<run.length-1;i++){
  const p=run[i];
  if(pinned(p)){
   // A fixed corner too close to the last free one takes its place.
   if(out.length>1&&!pinned(out.at(-1))&&Det.hypot(out.at(-1)[0]-p[0],out.at(-1)[1]-p[1])<step)out.pop();
   out.push(p);continue;
  }
  if(Det.hypot(out.at(-1)[0]-p[0],out.at(-1)[1]-p[1])>=step&&Det.hypot(run.at(-1)[0]-p[0],run.at(-1)[1]-p[1])>=step*.5)out.push(p);
 }
 out.push(run.at(-1));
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
/* How far out from an island town's middle (in plan radii) its all-round quay is laid: past
   its shore (about 0.9 of a radius), short of the causeway's far end. */
const ISLAND_QUAY_REACH=1.25;
/* Ends of an island's quay this near (metres) are the two sides of its causeway. */
const ISLAND_NECK_JOIN_M=120;

export function fitPlanToWater(lines,site,{radius,population=1000,obstacles=[],toward=[0,0],centre=[0,0]}){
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
 // Laid well past the plan's radius (a plan drawn out along its bank reaches further), and
 // cut back below to the streets that meet it.
 const shore=[],reach=radius*1.1+across,quayReach=radius*1.8+across,whole=new Set();
 for(const body of bodies){
  const ring=body.corridor;if(!ring)continue;
  // An island town's shore is its waterfront all round: its quay follows the coast the
  // whole way to the causeway (cut where the causeway runs out past the island), not only
  // between the streets that happen to reach it. Laid from the plan's ends to the shore,
  // a harbour plan at 244 m lined 51% of its island's shore, the far side open fields.
  if(body.properties?.island){
   for(let run of clipRingToDisc(ring,radius*ISLAND_QUAY_REACH)){
    if(pathLength(run)<8)continue;
    // Its two ends face each other across the causeway: joined over it, the quay is a
    // ring the causeway's road crosses, not a lane run out to a dead end on either side.
    if(run.length>2&&dist(run[0],run.at(-1))<=ISLAND_NECK_JOIN_M)run=[...run,run[0]];
    shore.push(run);whole.add(run);
   }
   continue;
  }
  // A lake small enough to lie wholly within the reach has its whole shore to lay a quay
  // on, from its far side round: cut to the disc it had none, so the streets the water
  // cut were left hanging and a lake village lost every block on its lakeside.
  // (About the plan's middle: a town moved down to a drawn shore has its quays there.)
  const [cx,cy]=centre,moved=cx||cy;
  let runs=moved?clipRingToDisc(ring.map(p=>[p[0]-cx,p[1]-cy]),quayReach).map(run=>run.map(p=>[round(p[0]+cx),round(p[1]+cy)])):clipRingToDisc(ring,quayReach);
  if(!runs.length&&ring.every(p=>Det.hypot(p[0]-cx,p[1]-cy)<quayReach)){
   const far=ring.reduce((best,p,i)=>dist(p,toward)>dist(ring[best],toward)?i:best,0);
   runs=[[...ring.slice(far),...ring.slice(0,far+1)]];
  }
  for(const run of runs){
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
  // The first bridge is the town's own crossing, by its market: a main street a hundred
  // and fifty metres down the bank used to win it on class alone.
  for(const crossing of crossings){
   const mid=crossing.points[Math.floor(crossing.points.length/2)];
   if(!river.corridor||!pointInRing(mid,river.corridor))continue;
   candidates.push({i:nearestAt(mid),cls:crossing.line.cls??3,width:crossing.line.width??6,score:-(crossing.line.cls??3)*60+dist(mid,toward)/radius*250});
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
    return a&&z&&Det.hypot(...a.point)<reach*.98&&Det.hypot(...z.point)<reach*.98?{a,z}:null;};
   let best=null,bestOpen=Infinity;
   // Where the street meets the river on a bend, a crossing square to the flow may find no
   // bank to land on within two channel widths; it looks a little further along before
   // the town's own crossing is given up for another street's.
   // Each step away from where the street met the water costs a little span, so the
   // crossing stays by the market unless the river is clearly narrower a little way off.
   const reachWidth=Math.max(...centre.map(c=>c.left+c.right));
   for(const spread of [1,2,3]){
    const w=along*spread*(bars.length?2:1);
    for(let j=Math.max(1,candidate.i-w);j<=Math.min(centre.length-2,candidate.i+w);j++){
     const o=open(j)+Math.abs(j-candidate.i)/Math.max(1,along)*reachWidth*.25;
     if(!(o<bestOpen-.5||Math.abs(o-bestOpen)<=.5&&best!==null&&Math.abs(j-candidate.i)<Math.abs(best-candidate.i)))continue;
     if(!ends(j))continue;
     best=j;bestOpen=o;
    }
    if(best!==null)break;
   }
   if(best===null)continue;
   const {a,z}=ends(best);
   const mid=[(a.point[0]+z.point[0])/2,(a.point[1]+z.point[1])/2];
   if(bridges.some(b=>dist(b.mid,mid)<minGap))continue;
   const width=Math.max(5,Math.min(9,candidate.width));
   // An abutment a few metres from where a street meets the quay lands on that street's
   // end instead: the quay between the two would be a stub the street graph drops as too
   // short to keep, and the bridge was left joined to nothing.
   const land=p=>{const c=contacts.filter(q=>dist(q,p)<QUAY_STEP+1).sort((u,v)=>dist(u,p)-dist(v,p))[0];return c?c:p;};
   bridges.push({a:land(a.point).map(round),b:land(z.point).map(round),mid,width,cls:Math.max(4,candidate.cls),forced:!!candidate.forced});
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
 // The street graph drops any piece shorter than a few metres (cartovox-settlement-graph.js
 // planarise), and a bank traced round a bend is a chain of two- and three-metre steps:
 // the quay fell to pieces between the streets that met it, and every one of those streets
 // was pruned as a spur. So the quay keeps a corner at every street and otherwise only
 // every QUAY_STEP metres.
 // A quay runs from the first street that meets it to the last: past them it was a
 // waterside lane running on beyond the last house to end in the fields.
 const quays=[];
 for(const run of shore){
  const pts=coarsen(withContacts(run,contacts),contacts,QUAY_STEP);
  const on=pts.map((p,i)=>contacts.some(c=>Det.hypot(c[0]-p[0],c[1]-p[1])<.02)?i:-1).filter(i=>i>=0);
  if(on.length<(whole.has(run)?1:2))continue;
  const kept=whole.has(run)?pts:pts.slice(on[0],on.at(-1)+1);
  if(pathLength(kept)<8)continue;
  quays.push(kept);out.push({pts:kept,cls:4,width:6,role:'quay',kind:'town'});
 }
 return {lines:out,bridges,shore:quays};
}

function quayFrame(quays,wet,toward){
 // The waterfront point nearest the market, and the run it lies on.
 let best=null;
 for(const run of quays)for(let i=1;i<run.length;i++){
  const a=run[i-1],b=run[i],dx=b[0]-a[0],dy=b[1]-a[1],l2=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((toward[0]-a[0])*dx+(toward[1]-a[1])*dy)/l2));
  const q=[a[0]+dx*t,a[1]+dy*t],d=dist(q,toward);
  if(!best||d<best.d)best={d,run,i,t};
 }
 const run=best.run,lengths=[0];
 for(let i=1;i<run.length;i++)lengths.push(lengths[i-1]+dist(run[i-1],run[i]));
 const total=lengths.at(-1),s0=lengths[best.i-1]+(lengths[best.i]-lengths[best.i-1])*best.t;
 // Position, tangent and the seaward normal at a distance along the run.
 const frame=s=>{
  s=Math.max(0,Math.min(total,s));let i=1;while(i<run.length-1&&lengths[i]<s)i++;
  const a=run[i-1],b=run[i],l=lengths[i]-lengths[i-1]||1,t=(s-lengths[i-1])/l,u=[(b[0]-a[0])/l,(b[1]-a[1])/l];
  const p=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];let n=[-u[1],u[0]];
  if(!wet([p[0]+n[0]*QUAY_M*2.2,p[1]+n[1]*QUAY_M*2.2]))n=[-n[0],-n[1]];
  return {p,u,n,ok:wet([p[0]+n[0]*QUAY_M*2.2,p[1]+n[1]*QUAY_M*2.2])};
 };
 return {frame,total,s0};
}

// A whole town already knows its developed waterfront. Work along that
// frontage, away from the fairway in the middle. Narrow runs take a pair of
// piers, longer ones two groups. A bend obstructing either mole rules out
// the site, rather than carrying the breakwater over dry land.
export function townBasin(quays,sea,streets,field){
 if(!sea||!quays?.length)return null;
 const wet=p=>pointInRing(p,sea.polygon);
 for(const run of quays.slice().sort((a,b)=>pathLength(b)-pathLength(a))){
  const length=pathLength(run);
  if(length<72)break;
  const full=Math.min(95,length*.44);
  const {frame}=quayFrame([run],wet,[0,0]);
  // A short sheltered cove may fit a smaller basin.
  for(const span of full>50?[full,full*.65]:[full])for(const s of [length*.5,span,length-span]){
   const reach=span*1.25;
   const {p,u,n,ok}=frame(s);
   if(!ok)continue;
   const at=(x,y)=>[round(p[0]+x*u[0]+y*n[0]),round(p[1]+x*u[1]+y*n[1])];
   // Measure the actual waterline at each root, including curved beaches.
   const root=x=>{
    for(let d=0;d<=reach*.45;d+=.5)if(wet(at(x,d)))return at(x,d);
    return null;
   };
   const clear=line=>line[0]&&line.every((b,i)=>{
    if(!i)return true;
    const a=line[i-1],steps=Math.ceil(dist(a,b)/2);
    for(let k=1;k<=steps;k++)if(!wet([a[0]+(b[0]-a[0])*k/steps,a[1]+(b[1]-a[1])*k/steps]))return false;
    return true;
   });
   const shore=root(0),point=at(0,reach*.65);
   if(!shore||!wet(point))continue;
   const body=field?.waterAt(point);
   if(body?.sea)continue; // Ice and lava are not navigable.
   const moles=[],piers=[];
   for(const side of [-1,1]){
    const x=side*span;
    moles.push([root(x),at(x,reach*.74),at(.32*x,reach)]);
    for(const f of span>=52?[.35,.65]:[.5]){
     const a=root(x*f);
     if(a){
      const len=span*(f>.5?.44:.34);
      piers.push([a,[round(a[0]+len*n[0]),round(a[1]+len*n[1])]]);
     }
    }
   }
   if(!moles.every(clear)||piers.length<2||!piers.every(clear))continue;
   // Retain every waterfront street, but work it in sections. At a
   // developed port leave the entrance open, and alternate groups of
   // wooden landings with stretches of plain shore beyond the moles.
   const frontage=Math.min(110,length/5);
   for(const street of streets){
    if(street.role!=='quay')continue;
    const a=street.points[0],b=street.points.at(-1);
    const d=dist(shore,[(a[0]+b[0])/2,(a[1]+b[1])/2]);
    if(d<span*.29||d>span&&(d-span)%(frontage+45)<45)street.role='street';
   }
   const quay=[];
   for(let k=-12;k<=12;k++){
    const q=root(span*k/12);
    if(!q)break;
    quay.push(q);
   }
   return {id:'harbour-1',quays:quay.length===25?[quay]:[],point,shore,heading_rad:round(Det.atan2(n[1],n[0])),body:body?.id??sea.id,
    span:round(span),mole_m:6,moles,piers,light:moles[0].at(-1)};
  }
 }
 return null;
}

/**
 * A port's harbour works on its own waterfront: piers run out square to the quay from the
 * stretch nearest the market, boats lie alongside them, and a breakwater (a mole) runs out
 * from the shore beyond the last pier and turns across the harbour mouth, leaving an
 * entrance. The old sheet stood three to six dock rectangles on the first edges of any
 * water polygon within reach, wherever its ring happened to start: sticks on an open
 * beach, often away from the town.
 *
 * `quays` are the town's quay runs (street centre lines 7 m back from the water), `wet(p)`
 * says whether a point is in the water, `clear(poly)` whether a shape is free to build.
 * Returns {piers:[ring], breakwater:[points]|null, head:[x,y]|null, boats:[{ring, angle}]}.
 */
export function harbourWorks(quays,{wet,clear=()=>true,toward=[0,0],size='small',seed=0}){
 const out={piers:[],breakwater:null,head:null,boats:[]};
 if(!quays?.length)return out;
 const rng=random(seed^0x4a7b0e);
 const {frame,total,s0}=quayFrame(quays,wet,toward);
 // A village's landing (size 'landing') is one short stage with its boats, no mole.
 const large=size==='large',landing=size==='landing',count=large?6:landing?1:3,spacing=large?40:32,length=large?46:landing?12:30,width=large?8:landing?3:6;
 const rect=(p,u,n,from,to,w)=>[[p[0]+n[0]*from-u[0]*w/2,p[1]+n[1]*from-u[1]*w/2],[p[0]+n[0]*to-u[0]*w/2,p[1]+n[1]*to-u[1]*w/2],[p[0]+n[0]*to+u[0]*w/2,p[1]+n[1]*to+u[1]*w/2],[p[0]+n[0]*from+u[0]*w/2,p[1]+n[1]*from+u[1]*w/2]].map(q=>q.map(round));
 // Piers from the water's edge (just clear of the quay street) out into the harbour; all
 // of a pier beyond the bank stands in water, and none crowds another.
 const offsets=[];for(let k=0;k<count*3&&offsets.length<count*2;k++)offsets.push((k%2?1:-1)*Math.ceil(k/2)*spacing);
 const placed=[];
 for(const off of offsets){
  if(out.piers.length>=count)break;
  const s=s0+off;if(s<spacing*.4||s>total-spacing*.4)continue;
  const f=frame(s);if(!f.ok)continue;
  const from=QUAY_M-2,to=QUAY_M+length*(.85+rng()*.3);
  const pier=rect(f.p,f.u,f.n,from,to,width);
  const outer=rect(f.p,f.u,f.n,QUAY_M+5,to,width);
  if(!outer.every(wet)||!clear(pier))continue;
  out.piers.push(pier);placed.push({s,f,to});
  // A boat or two moored alongside.
  for(const side of [-1,1]){
   if(!landing&&rng()<.35)continue;
   const along=QUAY_M+length*(.35+rng()*.4),c=[f.p[0]+f.n[0]*along+f.u[0]*side*(width/2+3),f.p[1]+f.n[1]*along+f.u[1]*side*(width/2+3)];
   const boat=rect(c,f.u,f.n,-4.5,4.5,3.2);
   if(boat.every(wet)&&clear(boat))out.boats.push({ring:boat,angle:Det.atan2(f.n[1],f.n[0])});
  }
 }
 if(!placed.length||landing)return out;
 // The breakwater: out from the shore beyond the outermost pier on the side with more
 // room, then across the harbour mouth toward the other end, stopping short of it.
 const ss=placed.map(p=>p.s),lo=Math.min(...ss),hi=Math.max(...ss),reachOut=Math.max(...placed.map(p=>p.to))+length*.55;
 const sides=[{root:hi+spacing*1.1,dir:-1},{root:lo-spacing*1.1,dir:1}].filter(o=>o.root>0&&o.root<total).sort((a,b)=>Math.abs(b.root-s0)-Math.abs(a.root-s0));
 for(const {root,dir} of sides){
  const f=frame(root);if(!f.ok)continue;
  const elbow=[f.p[0]+f.n[0]*reachOut,f.p[1]+f.n[1]*reachOut];
  const span=(Math.abs(root-(dir<0?lo:hi))+spacing*.2)*.75;
  const end=[elbow[0]+f.u[0]*dir*span,elbow[1]+f.u[1]*dir*span];
  const start=[f.p[0]+f.n[0]*(QUAY_M-2),f.p[1]+f.n[1]*(QUAY_M-2)];
  // Every stretch of it beyond the shore in water.
  const samples=[];for(let k=1;k<=12;k++){const t=k/12;samples.push([start[0]+(elbow[0]-start[0])*t,start[1]+(elbow[1]-start[1])*t],[elbow[0]+(end[0]-elbow[0])*t,elbow[1]+(end[1]-elbow[1])*t]);}
  if(!samples.filter(q=>dist(q,start)>QUAY_M+4).every(wet))continue;
  out.breakwater=[start,elbow,end].map(q=>q.map(round));out.head=end.map(round);
  break;
 }
 return out;
}

/** Faces mostly in water are the water itself, not ground to build on. */
export function isWetFace(ring,waterRings){return waterRings.length>0&&wetShare(ring,waterRings)>=.3;}

