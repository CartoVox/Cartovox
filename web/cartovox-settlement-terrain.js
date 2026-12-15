/* SPDX-License-Identifier: MIT. The lie of the land under a settlement sheet.

   A saved world knows its ground only cell by cell, and a cell is tens of
   kilometres across, so a whole town sits inside one. What the cell and its
   neighbours do say is which way the land rises and by how much over the
   neighbourhood. This turns that, and what the plan itself says about its
   ground, into a height in metres at any point on the sheet:

   - the regional tilt: the saved uphill direction at the slope the saved
     relief implies across the neighbouring cells (flat when the world is
     silent, rather than an invented slope);
   - a hill under a hilltop town, highest at its centre;
   - valley sides rising from a river, lake or coast, so standing water is
     the low ground, and a river's own fall downstream.

   It is an illustrative model for planning, not a survey: the page says so.
   Heights are relative (the lowest water near zero), not above sea level. */
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';

const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));

/* Valley sides: 3% up from a river bank, 2% from a lake shore or the sea, for
   the first 250 m. Beyond that the regional tilt carries on alone. */
export const VALLEY_SIDE={river:.03,shore:.02};
export const VALLEY_REACH_M=250;
/* A river falls about 2 m in a kilometre at a town's reach. */
export const RIVER_FALL=.002;
/* The steepest regional tilt accepted: 8%, a steep hillside town. */
export const MAX_TILT=.08;

/**
 * The height model for one sheet. `waters` lists {points, water_kind} as the
 * generator drew them; `archetype` is the town's plan; `radius` its built radius.
 * `castle` says the hill is a castle's spur under a town, not the town's own hill.
 * Returns {height(p), tilt, uphill, hill_m, rivers, basis}.
 */
export function siteTerrain(recipe,{radius=200,archetype=null,waters=[],hillRadius=null,basin=null,field=null,castle=false}={}){
 // A city's real ground (web/cartovox-city-terrain.js) replaces the model below.
 if(field)return fieldTerrain(field,{radius,hillRadius});
 const evidence=recipe?.worldContext?.evidence||{},basis=[];
 const relief=Number(evidence.regional_relief_m),angle=Number(evidence.uphill_angle_rad);
 const cell=evidence.grid_cell_km||{},cellKm=[Number(cell.north_south),Number(cell.east_west)].filter(v=>Number.isFinite(v)&&v>0);
 // Relief is the spread over a 3×3 patch, so it is reached across two cells.
 const span=(cellKm.length?cellKm.reduce((a,b)=>a+b,0)/cellKm.length:20)*2000;
 let tilt=0,uphill=null;
 if(Number.isFinite(relief)&&relief>0&&Number.isFinite(angle)){
  tilt=clamp(relief/span,0,MAX_TILT);uphill=[Det.cos(angle),Det.sin(angle)];
  basis.push(note('regional slope {percent}% from the saved relief and uphill direction',{percent:(tilt*100).toFixed(2)}));
 }
 // The street plan and the sheet share one hill: the plan passes its own radius's.
 hillRadius=hillRadius??Math.max(60,radius*1.5);
 // Never a crag steeper than a town can stand on: at most about 1 in 3 on its flanks
 // (a small, dense town has a small hill, and sixty metres over it was a cliff).
 let hill_m=archetype==='hilltop'?Math.min(clamp(Number.isFinite(relief)&&relief>0?relief*.25:20,12,60),hillRadius*.22):0;
 // A town of many thousands spreads over a broad hill, not a crag: its flanks are no
 // steeper than its main streets can wind up at 1 in 12 (HILL_CLIMB_DEG).
 // (A bell's steepest slope is its height times pi over twice its radius.) Before, a
 // town of 6,000 stood on a hill as steep as 1 in 4 and its road in climbed at 1 in 6.
 if(hill_m&&!castle&&Number(recipe?.settlement?.population)>HILL_STREET_MAX)hill_m=Math.min(hill_m,RING_TOWN_FLANK*2*hillRadius/Math.PI);
 if(hill_m)basis.push(note('a hill about {height} m high under the town',{height:Math.round(hill_m)}));
 const rivers=waters.filter(w=>w.water_kind==='river').map(w=>w.points);
 // A lake traced from its basin (cartovox-settlement-banks.js) brings that basin: its
 // ground is the basin's own, so the shore and the ground above it agree.
 const shores=waters.filter(w=>w.water_kind==='coast'||w.water_kind==='lake'&&!basin).map(w=>w.points);
 // The flow direction of the plan's own river (a compass bearing, as the water
 // system records it); an authored river says nothing about which way it runs.
 const flowBearing=recipe?.waterSystem?.surface==='river'?Number(recipe.waterSystem.bearingDeg):NaN;
 const flow=rivers.length&&Number.isFinite(flowBearing)?[Det.sin(flowBearing*Math.PI/180),-Det.cos(flowBearing*Math.PI/180)]:null;
 if(rivers.length)basis.push(note('valley sides rising from the river'));
 if(shores.length)basis.push(note('ground rising from the shore'));
 if(basin)basis.push(note('the lake basin the shore was traced from'));
 // Each ring's sides binned on a coarse grid, so a height looks only at the sides
 // within the valley's reach of it rather than along the whole bank of the river.
 // Each ring's sides binned on a coarse grid (and by row, for the inside test), so a
 // height looks only at the sides within the valley's reach of it rather than along
 // the whole bank of the river. The answers are exactly the unbinned ones.
 const BIN=50,R=Math.ceil(VALLEY_REACH_M/BIN),key=(x,y)=>(x+5e4)*1e5+y+5e4;
 const boxes=list=>list.map(ring=>{const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]),bins=new Map(),rows=new Map();
  for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],y0=Math.floor(Math.min(a[1],b[1])/BIN),y1=Math.floor(Math.max(a[1],b[1])/BIN);
   for(let y=y0;y<=y1;y++){if(!rows.has(y))rows.set(y,[]);rows.get(y).push(i);}
   for(let x=Math.floor(Math.min(a[0],b[0])/BIN);x<=Math.floor(Math.max(a[0],b[0])/BIN);x++)for(let y=y0;y<=y1;y++){const k=key(x,y);if(!bins.has(k))bins.set(k,[]);bins.get(k).push(i);}}
  // The bins with any side within the reach of them.
  const reached=new Set();for(const k of bins.keys()){const x=Math.floor(k/1e5)-5e4,y=k%1e5-5e4;for(let dx=-R-1;dx<=R+1;dx++)for(let dy=-R-1;dy<=R+1;dy++)reached.add(key(x+dx,y+dy));}
  return {ring,bins,rows,reached,stamp:new Int32Array(ring.length),calls:0,x0:Math.min(...xs),x1:Math.max(...xs),y0:Math.min(...ys),y1:Math.max(...ys)};});
 const riverBoxes=boxes(rivers),shoreBoxes=boxes(shores);
 const within=(p,b)=>{const ring=b.ring;let r=false;for(const i of b.rows.get(Math.floor(p[1]/BIN))||[]){const a=ring[(i+1)%ring.length],c=ring[i];if((a[1]>p[1])!==(c[1]>p[1])&&p[0]<(c[0]-a[0])*(p[1]-a[1])/(c[1]-a[1])+a[0])r=!r;}return r;};
 // The distance to the nearest side within the reach (the reach itself when none is),
 // searched outward ring by ring of bins until no nearer side can remain.
 const sideDistance=(p,b)=>{const cx=Math.floor(p[0]/BIN),cy=Math.floor(p[1]/BIN);if(!b.reached.has(key(cx,cy)))return VALLEY_REACH_M;
  let best=VALLEY_REACH_M;const ring=b.ring,stamp=b.stamp,call=++b.calls;
  for(let k=0;k<=R;k++){if((k-1)*BIN>=best)break;
   for(let x=cx-k;x<=cx+k;x++)for(let y=cy-k;y<=cy+k;y++){if(Math.max(Math.abs(x-cx),Math.abs(y-cy))!==k)continue;
    const list=b.bins.get(key(x,y));if(!list)continue;
    for(const i of list){if(stamp[i]===call)continue;stamp[i]=call;
     const a=ring[i],c=ring[(i+1)%ring.length],dx=c[0]-a[0],dy=c[1]-a[1],t=clamp(((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1),0,1);best=Math.min(best,Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy));}}}
  return best;};
 const near=(p,list)=>{let best=Infinity;for(const b of list){
  // Past the valley's reach the exact distance no longer matters.
  const gap=Det.hypot(Math.max(b.x0-p[0],0,p[0]-b.x1),Math.max(b.y0-p[1],0,p[1]-b.y1));if(gap>=Math.min(best,VALLEY_REACH_M))continue;
  best=Math.min(best,within(p,b)?0:sideDistance(p,b));}return Math.min(best,VALLEY_REACH_M);};
 const height=p=>{
  let h=0;
  if(uphill)h+=tilt*(p[0]*uphill[0]+p[1]*uphill[1]);
  // A bell: flat on top, steepest halfway down, easing out at its foot.
  if(hill_m){const r=Math.min(1,Det.hypot(p[0],p[1])/hillRadius);h+=hill_m*(1+Det.cos(Math.PI*r))/2;}
  if(riverBoxes.length)h+=VALLEY_SIDE.river*near(p,riverBoxes);
  if(shoreBoxes.length)h+=VALLEY_SIDE.shore*near(p,shoreBoxes);
  if(basin)h+=clamp(basin(p),0,VALLEY_SIDE.shore*VALLEY_REACH_M);
  if(flow)h-=RIVER_FALL*(p[0]*flow[0]+p[1]*flow[1]);
  return h;
 };
 if(!basis.length)basis.push(note('level ground: the world records no slope here'));
 // The steepest the ground can be anywhere on the sheet, from its parts: a bound, not a
 // survey, used only to leave level and gently sloping plans exactly as they were.
 const maxSlope=tilt+(hill_m?hill_m*Math.PI/(2*hillRadius):0)+(rivers.length?VALLEY_SIDE.river+(flow?RIVER_FALL:0):0)+(shores.length?VALLEY_SIDE.shore:0)+(basin?basin.maxSlope??VALLEY_SIDE.shore*2:0);
 return {height,tilt,uphill,hill_m,hillRadius,flow,rivers:rivers.length,basis,maxSlope};
}

/**
 * The same height model read from a city's TerrainField (Delta V15): heights relative
 * to the town's centre, the field's own slopes and no drawn hill or valley sides (the
 * field has its own). `maxSlope` is the steepest cell within three plan radii, so a
 * level site still takes the level-ground shortcuts. Same shape as siteTerrain's answer.
 */
export function fieldTerrain(field,{radius=200,hillRadius=null}={}){
 const centre=field.heightAt([0,0]),reach=Math.max(300,radius*3,hillRadius??0);
 const slope=field.slopeGrid(),{cols,rows,cellM}=field,[ox,oy]=field.origin;
 hillRadius??=Math.max(60,radius*1.5);
 let peak=centre,summit=[0,0],peakDistance=0;
 let maxSlope=0;
 const c0=Math.max(0,Math.floor((-reach-ox)/cellM)),c1=Math.min(cols-1,Math.floor((reach-ox)/cellM));
 const r0=Math.max(0,Math.floor((-reach-oy)/cellM)),r1=Math.min(rows-1,Math.floor((reach-oy)/cellM));
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
  const i=r*cols+c;
  if(slope[i]>maxSlope)maxSlope=slope[i];
  const h=field.height[i]/10;
  if(h<peak||h===peak&&!peakDistance)continue;
  const x=ox+(c+.5)*cellM,y=oy+(r+.5)*cellM,d=x*x+y*y;
  if(d>hillRadius*hillRadius||h===peak&&d>=peakDistance)continue;
  peak=h;peakDistance=d;summit=[x,y];
 }
 // A crest has a fall on all sides. A planar slope's highest cell is
 // at the search edge. A summit directly under the market has zero
 // rise above the centre, but still has prominence above its flanks.
 const span=Math.max(150,Math.min(hillRadius,400));
 let saddle=-Infinity;
 for(let k=0;k<16;k++){
  const a=k*Math.PI/8;
  saddle=Math.max(saddle,field.heightAt([summit[0]+span*Det.cos(a),summit[1]+span*Det.sin(a)]));
 }
 const prominence=peak-saddle;
 // The mean tilt across the plan: a plane fitted through four points a radius out.
 const e=field.heightAt([radius,0])-field.heightAt([-radius,0]),s=field.heightAt([0,radius])-field.heightAt([0,-radius]);
 const tilt=Det.hypot(e,s)/(2*radius),uphill=tilt>1e-6?[e/(2*radius)/tilt,s/(2*radius)/tilt]:null;
 const rivers=field.water.filter(b=>b.kind==='river'||b.kind==='canal').length;
 return {height:p=>field.heightAt(p)-centre,tilt,uphill,hill_m:peak-centre,summit,prominence,hillRadius,flow:null,
  rivers,basis:[note("the ground of the city's site, read from its terrain field")],maxSlope};
}

/* A cart road: about 1 in 12 is as steep as a laden cart was driven up. */
export const MAX_ROAD_GRADE=.08;
/* A hill town of up to this many people winds up its hill in one street
   (cartovox-settlement-plan.js hillStreetPlan); a larger one has ring streets round it. */
export const HILL_STREET_MAX=5000;

/**
 * A road from `from` to `to` that never climbs or falls more steeply than
 * `maxGrade`, walked in `step`-metre legs: straight at the goal where the grade
 * allows, otherwise turned across the slope by the smallest angle that keeps
 * to the grade, always to the same side while that side serves, so a road
 * down a steep hill goes round it in a long traverse at an even grade, as a
 * cart road does, and turns in a hairpin only when it must. Returns the
 * points, or null when it cannot get there within `maxSteps` legs.
 */
export function gradedWay(height,from,to,{maxGrade=MAX_ROAD_GRADE,step=10,maxSteps=600}={}){
 const gradeOf=(a,b)=>Math.abs(height(b)-height(a))/(Det.hypot(b[0]-a[0],b[1]-a[1])||1e-9);
 const out=[from];let p=from,side=0;
 for(let n=0;n<maxSteps;n++){
  const dx=to[0]-p[0],dy=to[1]-p[1],left=Det.hypot(dx,dy);
  if(left<=step){if(gradeOf(p,to)<=maxGrade*1.05){out.push(to);return taut(out);}}
  const aim=Det.atan2(dy,dx),leg=Math.min(step,Math.max(left,step*.5));
  // Each leg is judged over both its halves, so it cannot hop a crease in the ground.
  const at=(sign,k)=>{const turn=aim+sign*k*Math.PI/36,m=[p[0]+Det.cos(turn)*leg/2,p[1]+Det.sin(turn)*leg/2],q=[p[0]+Det.cos(turn)*leg,p[1]+Det.sin(turn)*leg];return {q,sign,grade:Math.max(gradeOf(p,m),gradeOf(m,q))};};
  let next=at(0,0);
  if(next.grade>maxGrade){
   let found=null;
   // Up to a right angle on the side already taken, then the other side, then
   // back past the right angle: a hairpin.
   for(const [sign,from2,to2] of side?[[side,1,18],[-side,1,18],[side,19,34],[-side,19,34]]:[[1,1,18],[-1,1,18],[1,19,34],[-1,19,34]]){
    for(let k=from2;k<=to2;k++){const c=at(sign,k);if(c.grade<=maxGrade){found=c;break;}}if(found)break;
   }
   if(!found)return null;
   next=found;side=found.sign;
  }
  p=next.q;out.push(p);
 }
 return null;
 // Pulled taut wherever the chord still keeps to the grade.
 function taut(points){
  const keeps=(a,b)=>{const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/2));for(let s=1;s<=n;s++){const u=[a[0]+(b[0]-a[0])*(s-1)/n,a[1]+(b[1]-a[1])*(s-1)/n],v=[a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n];if(gradeOf(u,v)>maxGrade*1.05)return false;}return true;};
  const out=[points[0]];let i=0;
  while(i<points.length-1){let j=Math.min(points.length-1,i+40);while(j>i+1&&!keeps(points[i],points[j]))j--;out.push(points[j]);i=j;}
  return out;
 }
}
/* Streets inside a town on sloping ground (F-4d).

   Below 1 in 20 a plan is left exactly as it was drawn. On a regional slope the
   plan's main axis is laid along the contour (cartovox-settlement-town.js), so
   its main street and the lanes parallel to it run across the slope and the
   short cross lanes take the fall line; the tilt itself is never steeper than a
   cart road (MAX_TILT), so nothing there needs re-laying. What can be steeper is
   the hill under a hilltop town, and there the plan's rings already follow its
   contours. So on a hill:

   - the rings are the main streets, level along the hill;
   - a spoke too steep for a cart becomes a cross lane taking the fall line,
     drawn stepped where it is steeper than 1 in 6; a stretch of it longer than
     70 m between two rings keeps to 1 in 6 instead, in a ramp;
   - an approach climbs to a cart's 1 in 12 in switchbacks: from each ring to the
     next it ramps round the hill, turning back the other way just past the ring
     street, and it ends on the innermost ring, which takes it round to the top;
   - where the hill is too steep for that, a ramp at 1 in 12 would run almost
     along the ring streets and cut slivers between them, so it climbs instead at
     the steepest grade that still crosses the contours at 25 degrees or more and
     each ring's straight sides at 22 or more: on Hillburg's 22% flanks, 12.7%.
     (A ring town plans its own cart roads up its hill now: its main streets wind up
     it, and its road in ends at its outer ring. See HILL_CLIMB_DEG.)

   A re-laid street is kept only if the street graph can still be built cleanly
   from it (see cutsCleanly); otherwise it is tried the other way round, turned a
   little further, and failing all of those it keeps its line. This runs on the
   plan's own lines, before the street graph is built, so the blocks, plots and
   houses are cut from the streets as they finally run. */
export const STEEP_GROUND=.05;
export const LANE_GRADE=1/6;
export const SHORT_LANE_M=70;
export const MIN_CROSSING_DEG=25;
/* The least angle to the contours at which a ring town's main streets wind up its hill
   (cartovox-settlement-plan.js). Meeting its ring streets, which follow the contours, at
   a finer angle, the street graph can merge the two where a ring's side turns at a corner. */
export const HILL_CLIMB_DEG=28;
/* The steepest flank under a ring town on its hill: as steep as a street climbing at
   that angle to the contours keeps within a cart road's grade, about 1 in 6.5. */
const RING_TOWN_FLANK=MAX_ROAD_GRADE*.9/Det.sin(HILL_CLIMB_DEG*Math.PI/180);

/** The slope's steepness at a point, from a metre either side. */
export function slopeAt(height,p){
 return Det.hypot(height([p[0]+1,p[1]])-height([p[0]-1,p[1]]),height([p[0],p[1]+1])-height([p[0],p[1]-1]))/2;
}
/** The steepest grade along a straight stretch, judged over legs of about `step` metres. */
export function stretchGrade(height,a,b,step=5){
 const length=Det.hypot(b[0]-a[0],b[1]-a[1]),n=Math.max(1,Math.ceil(length/step));let worst=0,prior=height(a);
 for(let i=1;i<=n;i++){const q=[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n],h=height(q);worst=Math.max(worst,Math.abs(h-prior)/(length/n||1));prior=h;}
 return worst;
}
/* Where a ray from the hill's top at angle `theta` meets a closed ring polyline,
   with the direction of the ring's side there. */
function rayMeets(ring,theta){
 const d=[Det.cos(theta),Det.sin(theta)];let best=null;
 for(let i=1;i<ring.length;i++){
  const a=ring[i-1],b=ring[i],sx=b[0]-a[0],sy=b[1]-a[1],den=d[0]*sy-d[1]*sx;if(Math.abs(den)<1e-12)continue;
  const t=(a[0]*sy-a[1]*sx)/den,u=(a[0]*d[1]-a[1]*d[0])/den;
  if(t>0&&u>=0&&u<=1&&(!best||t<best.t))best={t,p:[a[0]+sx*u,a[1]+sy*u],side:[sx,sy],at:i-1+u};
 }
 if(!best)return null;
 // A corner within 7 m of one of the ring's own corners is put on it. The street graph
 // drops any piece of street shorter than three times its snapping distance (6 m), so
 // a crossing that close would cut a piece out of the ring; and since the ring turns at
 // its corner, the ramp must keep its angle to the ring's sides on both hands.
 const n=ring.length-1,j0=Math.floor(best.at),side=j=>{const a=ring[(j+n)%n],b=ring[(j+1+n)%n];return [b[0]-a[0],b[1]-a[1]];};
 for(const j of [j0,j0+1]){const v=ring[j%n];if(Det.hypot(v[0]-best.p[0],v[1]-best.p[1])<7){const p=[v[0],v[1]];p.sides=[side(j-1),side(j)];return p;}}
 const p=best.p;p.sides=[best.side];return p;
}
/* A turn is made just past the ring, so the ramp crosses the ring cleanly and the
   graph joins the two where they cross. A turn exactly on the ring's side can miss it
   by a rounding error, and the graph never joins a street that ends on another's side:
   the ramp would be left hanging beside the ring and pruned as a dead end. The graph
   merges points within 2 m, and a ramp meets a ring at 22 degrees or more, so 0.6 m
   past it leaves the crossing at most 1.6 m from the turn. */
const PAST_RING_M=.6;
function past(q,inward){const r=Det.hypot(...q)||1,k=(inward?-PAST_RING_M:PAST_RING_M)/r,p=[q[0]+q[0]*k,q[1]+q[1]*k];p.sides=q.sides;return p;}
/* The angle in degrees (0 to 90) between a leg and the ring side it meets. A ring
   is drawn with straight sides, so this can be well short of the angle to the
   contour itself, and the street graph merges any two streets meeting at under 18. */
function sideAngle(leg,side){
 const l=Det.hypot(...leg)*Det.hypot(...side);if(!l)return 90;
 return Det.asin(Math.min(1,Math.abs(leg[0]*side[1]-leg[1]*side[0])/l))*180/Math.PI;
}
const SIDE_MIN_DEG=22;
/* The angle at which a polyline first reaches radius `r` from the hill's top. */
function angleAt(pts,r){
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i],ra=Det.hypot(...a),rb=Det.hypot(...b);
  if((ra-r)*(rb-r)<=0&&ra!==rb){const t=(r-ra)/(rb-ra),q=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];return Det.atan2(q[1],q[0]);}
 }
 const far=pts.reduce((best,q)=>Math.abs(Det.hypot(...q)-r)<Math.abs(Det.hypot(...best)-r)?q:best,pts[0]);
 return Det.atan2(far[1],far[0]);
}
/* A ramp from `a` to `b` round the hill: a stretch of logarithmic spiral about its
   top, which crosses every circle about the top at one angle, so the ramp meets
   each contour as squarely as the next, where a straight chord across a wide band
   would cut in toward the top and be steep at one end. */
function polarRamp(a,b){
 const ra=Math.max(1e-3,Det.hypot(...a)),rb=Math.max(1e-3,Det.hypot(...b)),ta=Det.atan2(a[1],a[0]);let dt=Det.atan2(b[1],b[0])-ta;
 dt=((dt%(2*Math.PI))+3*Math.PI)%(2*Math.PI)-Math.PI;
 const n=Math.max(1,Math.ceil(Det.hypot(rb-ra,Math.max(ra,rb)*dt)/24)),out=[];
 for(let i=1;i<n;i++){const t=i/n,r=ra*Det.pow(rb/ra,t),th=ta+dt*t;out.push([r*Det.cos(th),r*Det.sin(th)]);}
 out.push(b);
 return out;
}
/* The steepest leg of a path; and how squarely its least square leg crosses the circles
   about the hill's top, in degrees. */
function pathGrade(height,from,pts){let worst=0,prev=from;for(const q of pts){worst=Math.max(worst,stretchGrade(height,prev,q));prev=q;}return worst;}
function pathCrossing(from,pts){let least=90,prev=from;for(const q of pts){const m=[(prev[0]+q[0])/2,(prev[1]+q[1])/2],r=Det.hypot(...m),dx=q[0]-prev[0],dy=q[1]-prev[1],l=Det.hypot(dx,dy);if(r>1e-6&&l>1e-9)least=Math.min(least,90-Det.acos(Math.min(1,Math.abs((dx*m[0]+dy*m[1])/(l*r))))*180/Math.PI);prev=q;}return least;}

/**
 * One street re-laid as ramps between the hill's contours. `contours` are
 * {r, ring} (ring null past the last street ring). A stretch between two contours
 * that climbs more steeply than `bound` (and, when `longOnly`, is longer than a
 * short lane) is turned round the hill just far enough, alternately one way and
 * the other. Returns the new points, or null when nothing needed turning.
 */
function rampLine(pts,contours,height,bound,sign,longOnly,extra=0,stopAtTop=false){
 const a=pts[0],z=pts.at(-1),ra=Det.hypot(...a),rz=Det.hypot(...z),lo=Math.min(ra,rz),hi=Math.max(ra,rz);
 const list=contours.filter(c=>c.r>lo+2&&c.r<hi-2).sort((p,q)=>ra<rz?p.r-q.r:q.r-p.r);
 const inward=rz<ra,at=(c,theta)=>{if(!c.ring)return [c.r*Det.cos(theta),c.r*Det.sin(theta)];const q=rayMeets(c.ring,theta);return q&&past(q,inward);};
 const out=[a];let prev=a,offset=0,turned=false;
 for(const c of list){
  const theta=angleAt(pts,c.r);
  const straight=at(c,theta+offset);if(!straight)return null;
  let leg=[straight];
  if(stretchGrade(height,prev,straight)>bound*1.05&&(!longOnly||Det.hypot(straight[0]-prev[0],straight[1]-prev[1])>SHORT_LANE_M)){
   // Turn only as far as the grade needs (and `extra` further when asked: another way
   // to lay the same ramp when the first crosses another street awkwardly), never so
   // far that the ramp crosses a contour at less than the least angle, and never where
   // it would meet the ring too obliquely or where another street crosses the ring.
   // Failing every turn clear of the other streets' crossings the band turns anyway:
   // whether the plan still builds a clean graph is checked for the whole street after.
   //
   // Where no turn gets the band down to the bound (the hill is steeper than the bound
   // over the sine of the least crossing angle), `extra` asks instead for another place
   // on the innermost ring: the turns that pass every check, best first, each a few
   // steps round from those before it. There the other streets' crossings leave the
   // ring only short stretches to meet, and the best of them can be one the finished
   // plan cannot join cleanly (a crossing a few metres from where the ramp ends).
   let chosen=null,chosenOver=Infinity;
   for(const clear of [true,false]){
    let pass=null,least=Infinity,met=null;const passed=[];
    for(let d=.02;d<2;d+=.02){
     const q=at(c,theta+offset+sign*d);if(!q)break;
     const ramp=polarRamp(prev,q);if(pathCrossing(prev,ramp)<MIN_CROSSING_DEG)break;
     if(clear&&c.avoid?.some(p=>Det.hypot(p[0]-q[0],p[1]-q[1])<8))continue;
     const first=ramp[0],last=ramp.at(-2)||prev;
     if(prev.sides?.some(side=>sideAngle([first[0]-prev[0],first[1]-prev[1]],side)<SIDE_MIN_DEG))continue;
     if(q.sides?.some(side=>sideAngle([q[0]-last[0],q[1]-last[1]],side)<SIDE_MIN_DEG))continue;
     const grade=pathGrade(height,prev,ramp),over=overGround(height,[prev,...ramp],bound);
     passed.push({d,over,ramp});
     // Where the bound cannot be met, the turn kept is the one that goes least past what
     // the ground allows: on a crag the hill eases towards its top, so the same grade
     // that is fair on the band's outer edge is too steep at its inner one.
     if(over<least){least=over;pass=ramp;}
     if(grade<=bound*1.05){met??=d;if(d>=met+extra-1e-9){pass=ramp;least=over;break;}}
    }
    if(met===null&&extra>0&&c===list.at(-1)&&passed.length>1){
     const ranked=[];
     for(const x of passed.sort((p,q)=>p.over-q.over))if(ranked.every(y=>Math.abs(y.d-x.d)>.05))ranked.push(x);
     ({ramp:pass,over:least}=ranked[Math.round(extra/.06)%ranked.length]);
    }
    if(pass&&least<chosenOver){chosen=pass;chosenOver=least;}
    // A turn clear of the other streets that keeps within what the ground allows is
    // taken. One that cannot is weighed against the turns that pass the other streets'
    // crossings: on a crag with two roads in, the clear stretches of the innermost ring
    // can all lie where the ramp meets it too steeply.
    if(chosen&&(met!==null||chosenOver<=0))break;
   }
   if(chosen)leg=chosen;
   const end=leg.at(-1);end.turn=true;offset=Det.atan2(end[1],end[0])-theta;sign=-sign;turned=true;
  }
  out.push(...leg);prev=leg.at(-1);
 }
 if(!turned)return null;
 // An approach that climbed in ramps ends on the innermost ring street, which takes it
 // round to the top: the last stretch straight up to the summit would be the steepest.
 if(!(stopAtTop&&rz<lo+1&&list.length&&list.at(-1).ring))out.push(z);
 return out;
}

/* A ring street laid on its contour: each corner moved in or out from the hill's
   top to where the ground stands at the ring's own mean height. */
function contourRing(pts,height,reach){
 const target=pts.reduce((sum,q)=>sum+height(q),0)/pts.length;
 return pts.map(q=>{
  const theta=Det.atan2(q[1],q[0]),d=[Det.cos(theta),Det.sin(theta)],h=r=>height([d[0]*r,d[1]*r]);
  let lo=0,hi=reach;if((h(lo)-target)*(h(hi)-target)>0)return q;
  for(let i=0;i<40;i++){const mid=(lo+hi)/2;if((h(mid)-target)*(h(lo)-target)>0)lo=mid;else hi=mid;}
  const r=(lo+hi)/2;return [d[0]*r,d[1]*r];
 });
}

/* The points where one polyline crosses another. */
function crossPoints(pts,other){
 const out=[];
 for(let i=1;i<pts.length;i++){const a=pts[i-1],b=pts[i];for(let j=1;j<other.length;j++){const c=other[j-1],d=other[j],rx=b[0]-a[0],ry=b[1]-a[1],sx=d[0]-c[0],sy=d[1]-c[1],den=rx*sy-ry*sx;if(Math.abs(den)<1e-12)continue;
  const t=((c[0]-a[0])*sy-(c[1]-a[1])*sx)/den,u=((c[0]-a[0])*ry-(c[1]-a[1])*rx)/den;if(t>=0&&t<=1&&u>=0&&u<=1)out.push([a[0]+rx*t,a[1]+ry*t]);}}
 return out;
}
/* Where a street is cut when the graph is built, as distances along it: its own
   corners and every crossing with the others. */
function cutsAlong(pts,others){
 const cuts=[0];let walked=0;
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i],length=Det.hypot(b[0]-a[0],b[1]-a[1]);
  const x0=Math.min(a[0],b[0]),x1=Math.max(a[0],b[0]),y0=Math.min(a[1],b[1]),y1=Math.max(a[1],b[1]);
  for(const q of others)for(let j=1;j<q.length;j++){
   const c=q[j-1],d=q[j];
   if(Math.max(c[0],d[0])<x0||Math.min(c[0],d[0])>x1||Math.max(c[1],d[1])<y0||Math.min(c[1],d[1])>y1)continue;
   const rx=b[0]-a[0],ry=b[1]-a[1],sx=d[0]-c[0],sy=d[1]-c[1],den=rx*sy-ry*sx;if(Math.abs(den)<1e-12)continue;
   const t=((c[0]-a[0])*sy-(c[1]-a[1])*sx)/den,u=((c[0]-a[0])*ry-(c[1]-a[1])*rx)/den;
   if(t>0&&t<1&&u>=0&&u<=1)cuts.push({at:walked+t*length});
  }
  walked+=length;cuts.push({at:walked,corner:i});
 }
 return cuts.map(c=>typeof c==='number'?{at:c,corner:0}:c).sort((p,q)=>p.at-q.at);
}
/* The graph merges points within 2 m and drops any piece of street shorter than 6 m,
   so a piece between two cuts 2.5 to 6.5 m apart would leave a gap in the street. */
const awkwardPairs=cuts=>cuts.filter((c,i)=>i&&c.at-cuts[i-1].at>2.5&&c.at-cuts[i-1].at<6.5).map(c=>[cuts[cuts.indexOf(c)-1],c]);
const awkward=(set,i)=>awkwardPairs(cutsAlong(set[i],set.filter((_,k)=>k!==i))).length;
/* A ramp relieved of the corners that fall awkwardly close to a crossing: its legs
   are gentle arcs, so dropping a corner between two of them barely moves it. Turns
   stay. */
function relieve(pts,others){
 let out=pts;
 for(let round=0;round<24;round++){
  const pairs=awkwardPairs(cutsAlong(out,others));
  const corner=pairs.flatMap(pair=>pair.map(c=>c.corner)).find(i=>i>0&&i<out.length-1&&!out[i].turn);
  if(corner===undefined)break;
  out=out.filter((_,i)=>i!==corner);
 }
 return out;
}
/* Whether putting `trial` in place of lines[index] leaves every street it crosses,
   and itself, with no more awkward cuts than the plan already had. */
function cutsCleanly(lines,index,trial){
 const pts=lines.map((l,i)=>i===index?trial.pts:l.pts),old=lines.map(l=>l.pts);
 if(awkward(pts,index)>awkward(old,index))return false;
 for(let i=0;i<pts.length;i++){
  if(i===index||cutsAlong(pts[i],[trial.pts]).every(c=>c.corner||c.at===0))continue;
  if(awkward(pts,i)>awkward(old,i))return false;
 }
 return true;
}

/* How far a re-laid street's steepest stretch goes past what the ground allows there:
   the bound, or where the hill is too steep for a ramp to reach the bound while it
   crosses the contours at the least angle, the grade a ramp at that least angle has
   there. Zero or less when every stretch keeps within it. (At seven tenths of the
   hill's slope, a ramp at about 45 degrees to it, a town's road in was taken at 1 in 7
   where it could have turned on to 1 in 12.) */
const GROUND_SHARE=Det.sin(MIN_CROSSING_DEG*Math.PI/180);
function overGround(height,pts,bound){
 let worst=-Infinity;
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i],allowed=Math.max(bound,Math.max(slopeAt(height,a),slopeAt(height,b))*GROUND_SHARE)*1.05;
  worst=Math.max(worst,stretchGrade(height,a,b)-allowed);
 }
 return worst;
}

/**
 * The plan's streets laid to the ground: `lines` are the plan's polylines
 * ({pts, cls, width, role}); returns them with the steep ones re-laid, or the very
 * same array when nothing on this ground is steeper than a cart road.
 */
export function conformStreets(lines,ground){
 if(ground?.summit&&ground.prominence<5)return lines;
 if(!(ground?.hill_m||ground?.prominence>5)||!(ground.maxSlope>MAX_ROAD_GRADE*1.05))return lines;
 const height=ground.height,reach=ground.hillRadius*1.5;
 let changed=false;
 const steep=pts=>pts.some((q,i)=>i&&stretchGrade(height,pts[i-1],q)>MAX_ROAD_GRADE*1.05);
 // The rings first: where they run decides where everything else meets them.
 const laid=lines.map(line=>{
  if(line.role!=='ring'||!steep(line.pts))return line;
  changed=true;return {...line,pts:contourRing(line.pts,height,reach),follows_contour:true};
 });
 const rings=laid.filter(l=>l.role==='ring').map(l=>({ring:l.pts,r:l.pts.reduce((sum,q)=>sum+Det.hypot(...q),0)/l.pts.length})).sort((p,q)=>p.r-q.r);
 if(!rings.length)return changed?laid:lines;
 // Past the last ring, circles about the top stand in for the contours, so an
 // approach ramps all the way from the sheet's edge. Inside the first ring the top is
 // nearly level and the spokes gather, so the last stretch runs straight in.
 const spacing=rings.at(-1).r/rings.length,contours=[...rings];
 for(let r=rings.at(-1).r+spacing;r<ground.hillRadius*1.2;r+=spacing)contours.push({r,ring:null});
 // Each street is re-laid in turn and kept only if the plan still makes a clean
 // graph: the graph drops any piece of street shorter than 6 m, so two crossings 2.5 to
 // 6.5 m apart on one street would cut it. Failing one way round, the ramp is tried
 // the other way; failing both, the street keeps its line.
 const out=laid.slice();
 const order=[...out.keys()].filter(i=>out[i].role==='approach').concat([...out.keys()].filter(i=>out[i].role==='spoke'));
 for(const index of order){
  const line=out[index],approach=line.role==='approach';
  let next=line;
  // A spoke too steep for a cart is a cross lane, however the plan classed it.
  if(!approach&&line.cls>=4&&steep(line.pts)){next={...line,cls:3,width:Math.min(line.width,5),steep_spoke:true};changed=true;}
  // Where the other streets cross each ring, for the ramps to keep their turns clear of.
  for(const c of contours)if(c.ring)c.avoid=[];
  for(let k=0;k<out.length;k++){if(k===index||out[k].role==='ring')continue;for(const c of contours)if(c.ring)c.avoid.push(...crossPoints(out[k].pts,c.ring));}
  const tries=[];for(const extra of [0,.06,.12,.2])for(const sign of index%2?[1,-1]:[-1,1])tries.push([sign,extra]);
  // The first clean way is taken. For the approach, the one street carts must climb,
  // only if it keeps within what the ground allows: one with a stretch steeper than that
  // (a band that could not turn) is kept only if no later way does better. A lane
  // steeper than a cart can take is drawn as steps instead.
  const bound=approach?MAX_ROAD_GRADE:LANE_GRADE;let best=null;
  for(const [sign,extra] of tries){
   const pts=rampLine(next.pts,contours,height,bound,sign,!approach,extra,approach);
   if(!pts)break;
   const trial={...next,pts:relieve(pts,out.filter((_,k)=>k!==index).map(l=>l.pts)),follows_contour:true};
   if(!cutsCleanly(out,index,trial))continue;
   const over=overGround(height,trial.pts,bound);
   if(!best||over<best.over)best={trial,over};
   if(over<=0||!approach)break;
  }
  if(best){next=best.trial;changed=true;}
  out[index]=next;
 }
 return changed?out:lines;
}

/**
 * Lanes steeper than 1 in 6 are drawn stepped. Marks the graph's edges in place
 * (a fresh meta for each, since one line's meta is shared by all its edges).
 */
export function markSteppedLanes(graph,ground){
 if(!ground||!(ground.maxSlope>LANE_GRADE))return 0;
 let marked=0;
 for(let e=0;e<graph.edgeCount;e++){
  if(graph.eclass[e]>=4)continue;
  if(stretchGrade(ground.height,graph.point(graph.ea[e]),graph.point(graph.eb[e]))<=LANE_GRADE*1.05)continue;
  graph.emeta[e]={...graph.emeta[e],stepped:true};marked++;
 }
 return marked;
}

function simplifyPath(points,eps){
 if(points.length<3)return points;
 const a=points[0],b=points.at(-1),dx=b[0]-a[0],dy=b[1]-a[1],len=Det.hypot(dx,dy)||1;let best=-1,index=0;
 for(let i=1;i<points.length-1;i++){const d=Math.abs((points[i][0]-a[0])*dy-(points[i][1]-a[1])*dx)/len;if(d>best){best=d;index=i;}}
 return best>eps?[...simplifyPath(points.slice(0,index+1),eps).slice(0,-1),...simplifyPath(points.slice(index),eps)]:[a,b];
}

/* ---- the mountains round an upland town ---------------------------------------- */

/* The height (metres) from which a place in the mountains (biome 'mountain') is upland,
   from which any place is, and the year's mean (degrees) at which it is warm instead. */
const UPLAND_M=1200,HIGH_M=1600,WARM_C=12;
/**
 * Whether a settlement stands high in the mountains: 1,200 m up in the mountains, or
 * 1,600 m anywhere, unless it is warm. The mountains rise round it (uplandFlanks), and
 * its country is farmed as the cold's (cartovox-city-art-vegetation.js farmingFor). A
 * mining camp at 1,500 m stood on a level plain among a lowland's strips and orchards.
 */
export function uplandPlace(s){
 const t=Number(s?.temperature),h=Number(s?.elevation);
 return !(t>=WARM_C)&&(h>=HIGH_M||s?.biome==='mountain'&&h>=UPLAND_M);
}
const clampTo=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const smooth=v=>{const t=clampTo(v,0,1);return t*t*(3-2*t);};
/* An integer hash of a lattice point, the same in every engine. */
function latticeHash(salt,i,j){
 let x=(Math.imul(i|0,0x27d4eb2d)^Math.imul(j|0,0x165667b1)^salt)>>>0;
 x=Math.imul(x^(x>>>15),0x85ebca6b);x=Math.imul(x^(x>>>13),0xc2b2ae35);
 return (x^(x>>>16))>>>0;
}
/* Smooth value noise, about -1 to 1, at lattice coordinates (u, v). */
function valueNoise(salt,u,v){
 const i=Math.floor(u),j=Math.floor(v),a=u-i,b=v-j,su=a*a*(3-2*a),sv=b*b*(3-2*b);
 const at=(p,q)=>(latticeHash(salt,p,q)&0xffff)/32768-1;
 const top=at(i,j)+(at(i+1,j)-at(i,j))*su,bottom=at(i,j+1)+(at(i+1,j+1)-at(i,j+1))*su;
 return top+(bottom-top)*sv;
}
/* Squared distance from (x, y) to segment k of a flat [ax, ay, bx, by, ...] list. */
function segmentGap2(segs,k,x,y){
 const ax=segs[k],ay=segs[k+1],dx=segs[k+2]-ax,dy=segs[k+3]-ay;
 const u=clampTo(((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy||1),0,1),ex=x-ax-u*dx,ey=y-ay-u*dy;
 return ex*ex+ey*ey;
}
function segmentsOf(lines,closed){
 const out=[];
 for(const pts of lines){
  const n=pts.length,m=closed?n:n-1;
  for(let k=0;k<m;k++){const a=pts[k],b=pts[(k+1)%n];out.push(a[0],a[1],b[0],b[1]);}
 }
 return out;
}
function insideRing(x,y,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

/* The mountains' rise: from this far past the town's edge (metres), over this run. */
const FLANK_GAP_M=40,FLANK_RUN_M=550;

/**
 * The rise of the mountain sides round an upland town, in metres over its own ground, or
 * null for a town that is not upland. `footprint` is its built outline (rings, frame
 * metres) and `water` the sheet's water bodies. The sides rise from FLANK_GAP_M past the
 * town's edge, steepest about FLANK_RUN_M/2 further out and still climbing to the sheet's
 * edge; higher on some sides than others, opening into a valley along each high road
 * (`recipe.settlement.roadBearings`) and falling to the water's level along any water.
 * Heights from the town's own: a world town's relief, else its height above 600 m.
 */
export function uplandFlanks(recipe,footprint,water=[]){
 const shape=flankShape(recipe,footprint,water);
 if(!shape)return null;
 const {rings,segs,wet,halfWidths}=shape;
 return (x,y)=>{
  let d2=Infinity;
  for(let k=0;k<segs.length;k+=4){const g=segmentGap2(segs,k,x,y);if(g<d2)d2=g;}
  let d=Math.sqrt(d2);
  if(rings.some(r=>insideRing(x,y,r)))d=0;
  if(d<=FLANK_GAP_M)return 0;
  let w2=Infinity;
  if(wet.length)for(let k=0,i=0;k<wet.length;k+=4,i++){const g=Math.sqrt(segmentGap2(wet,k,x,y))-halfWidths[i];if(g<w2)w2=g;}
  return shape.rise(x,y,d,wet.length?w2:null);
 };
}

/**
 * What uplandFlanks needs of a town, or null for a town that is not upland: its outline's
 * rings and segments, its water's segments and half widths, and `rise(x, y, d, w)`, the
 * mountain sides' height at (x, y), `d` metres past the town's edge and `w` from its water
 * (null without water). A city planned by districts reads d and w from grids instead
 * (cartovox-city-plan.js flankField).
 */
export function flankShape(recipe,footprint,water=[]){
 const s=recipe?.settlement||{};
 if(!uplandPlace(s))return null;
 const rings=(footprint||[]).filter(r=>Array.isArray(r)&&r.length>=3);
 if(!rings.length)return null;
 const relief=Number(recipe?.worldContext?.evidence?.regional_relief_m);
 const H=relief>0?clampTo(relief*.5,60,300):clampTo((Number(s.elevation)-600)*.2,60,260);
 const segs=segmentsOf(rings,true);
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const r of rings)for(const p of r){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 const cx=(x0+x1)/2,cy=(y0+y1)/2,salt=(recipe.seed>>>0)^0x6d1e;
 const p1=(latticeHash(salt,1,0)&0xffff)/65536*2*Math.PI,p2=(latticeHash(salt,2,0)&0xffff)/65536*2*Math.PI;
 // A valley along each road in: compass bearings (x east, y south) as angles from the centre.
 const roads=(Array.isArray(s.roadBearings)?s.roadBearings:[]).filter(Number.isFinite).map(b=>Det.atan2(-Det.cos(b*Math.PI/180),Det.sin(b*Math.PI/180)));
 const wet=segmentsOf((water||[]).map(b=>b.polygon||b.centreline).filter(l=>Array.isArray(l)&&l.length>=2),false);
 const halfWidths=[];
 for(const b of water||[]){const l=b.polygon||b.centreline;if(!Array.isArray(l)||l.length<2)continue;for(let k=0;k<l.length-1;k++)halfWidths.push(b.centreline?(b.width_m||0)/2:0);}
 const rise=(x,y,d,w2)=>{
  if(d<=FLANK_GAP_M)return 0;
  const u=(d-FLANK_GAP_M)/FLANK_RUN_M,ramp=u<1?smooth(u):1+.35*(u-1);
  const a=Det.atan2(y-cy,x-cx);
  // Higher on some sides than others (.35 to 1 of the full rise).
  let side=.35+.65*(.5+.5*(.6*Det.sin(2*a+p1)+.4*Det.sin(3*a+p2)));
  for(const r of roads){
   let off=Math.abs(a-r);
   if(off>Math.PI)off=2*Math.PI-off;
   side*=.2+.8*smooth(off/.6);
  }
  if(w2!==null)side*=smooth((w2-20)/180);
  // Spurs and gullies down the sides.
  const rough=1+.18*valueNoise(salt^0x51,x/180,y/180)+.08*valueNoise(salt^0x52,x/60,y/60);
  return H*side*rough*ramp;
 };
 return {rings,segs,wet,halfWidths,rise};
}
