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

const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
function edgeDistance(p,ring){let best=Infinity;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length],dx=b[0]-a[0],dy=b[1]-a[1],t=clamp(((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1),0,1);best=Math.min(best,Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy));}return best;}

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
 * Returns {height(p), tilt, uphill, hill_m, rivers, basis}.
 */
export function siteTerrain(recipe,{radius=200,archetype=null,waters=[]}={}){
 const evidence=recipe?.worldContext?.evidence||{},basis=[];
 const relief=Number(evidence.regional_relief_m),angle=Number(evidence.uphill_angle_rad);
 const cell=evidence.grid_cell_km||{},cellKm=[Number(cell.north_south),Number(cell.east_west)].filter(v=>Number.isFinite(v)&&v>0);
 // Relief is the spread over a 3×3 patch, so it is reached across two cells.
 const span=(cellKm.length?cellKm.reduce((a,b)=>a+b,0)/cellKm.length:20)*2000;
 let tilt=0,uphill=null;
 if(Number.isFinite(relief)&&relief>0&&Number.isFinite(angle)){
  tilt=clamp(relief/span,0,MAX_TILT);uphill=[Math.cos(angle),Math.sin(angle)];
  basis.push(`regional slope ${(tilt*100).toFixed(2)}% from the saved relief and uphill direction`);
 }
 const hill_m=archetype==='hilltop'?clamp(Number.isFinite(relief)&&relief>0?relief*.25:20,12,60):0;
 const hillRadius=Math.max(60,radius*1.5);
 if(hill_m)basis.push(`a hill about ${Math.round(hill_m)} m high under the town`);
 const rivers=waters.filter(w=>w.water_kind==='river').map(w=>w.points);
 const shores=waters.filter(w=>['lake','coast'].includes(w.water_kind)).map(w=>w.points);
 // The flow direction of the plan's own river (a compass bearing, as the water
 // system records it); an authored river says nothing about which way it runs.
 const flowBearing=recipe?.waterSystem?.surface==='river'?Number(recipe.waterSystem.bearingDeg):NaN;
 const flow=rivers.length&&Number.isFinite(flowBearing)?[Math.sin(flowBearing*Math.PI/180),-Math.cos(flowBearing*Math.PI/180)]:null;
 if(rivers.length)basis.push('valley sides rising from the river');
 if(shores.length)basis.push('ground rising from the shore');
 const boxes=list=>list.map(ring=>{const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]);return {ring,x0:Math.min(...xs),x1:Math.max(...xs),y0:Math.min(...ys),y1:Math.max(...ys)};});
 const riverBoxes=boxes(rivers),shoreBoxes=boxes(shores);
 const near=(p,list)=>{let best=Infinity;for(const b of list){
  // Past the valley's reach the exact distance no longer matters.
  const gap=Math.hypot(Math.max(b.x0-p[0],0,p[0]-b.x1),Math.max(b.y0-p[1],0,p[1]-b.y1));if(gap>=Math.min(best,VALLEY_REACH_M))continue;
  best=Math.min(best,inside(p,b.ring)?0:edgeDistance(p,b.ring));}return Math.min(best,VALLEY_REACH_M);};
 const height=p=>{
  let h=0;
  if(uphill)h+=tilt*(p[0]*uphill[0]+p[1]*uphill[1]);
  // A bell: flat on top, steepest halfway down, easing out at its foot.
  if(hill_m){const r=Math.min(1,Math.hypot(p[0],p[1])/hillRadius);h+=hill_m*(1+Math.cos(Math.PI*r))/2;}
  if(riverBoxes.length)h+=VALLEY_SIDE.river*near(p,riverBoxes);
  if(shoreBoxes.length)h+=VALLEY_SIDE.shore*near(p,shoreBoxes);
  if(flow)h-=RIVER_FALL*(p[0]*flow[0]+p[1]*flow[1]);
  return h;
 };
 if(!basis.length)basis.push('level ground: the world records no slope here');
 return {height,tilt,uphill,hill_m,flow,rivers:rivers.length,basis};
}

/* A cart road: about 1 in 12 is as steep as a laden cart was driven up. */
export const MAX_ROAD_GRADE=.08;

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
 const gradeOf=(a,b)=>Math.abs(height(b)-height(a))/(Math.hypot(b[0]-a[0],b[1]-a[1])||1e-9);
 const out=[from];let p=from,side=0;
 for(let n=0;n<maxSteps;n++){
  const dx=to[0]-p[0],dy=to[1]-p[1],left=Math.hypot(dx,dy);
  if(left<=step){if(gradeOf(p,to)<=maxGrade*1.05){out.push(to);return taut(out);}}
  const aim=Math.atan2(dy,dx),leg=Math.min(step,Math.max(left,step*.5));
  // Each leg is judged over both its halves, so it cannot hop a crease in the ground.
  const at=(sign,k)=>{const turn=aim+sign*k*Math.PI/36,m=[p[0]+Math.cos(turn)*leg/2,p[1]+Math.sin(turn)*leg/2],q=[p[0]+Math.cos(turn)*leg,p[1]+Math.sin(turn)*leg];return {q,sign,grade:Math.max(gradeOf(p,m),gradeOf(m,q))};};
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
  const keeps=(a,b)=>{const n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/2));for(let s=1;s<=n;s++){const u=[a[0]+(b[0]-a[0])*(s-1)/n,a[1]+(b[1]-a[1])*(s-1)/n],v=[a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n];if(gradeOf(u,v)>maxGrade*1.05)return false;}return true;};
  const out=[points[0]];let i=0;
  while(i<points.length-1){let j=Math.min(points.length-1,i+40);while(j>i+1&&!keeps(points[i],points[j]))j--;out.push(points[j]);i=j;}
  return out;
 }
}
function simplifyPath(points,eps){
 if(points.length<3)return points;
 const a=points[0],b=points.at(-1),dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1;let best=-1,index=0;
 for(let i=1;i<points.length-1;i++){const d=Math.abs((points[i][0]-a[0])*dy-(points[i][1]-a[1])*dx)/len;if(d>best){best=d;index=i;}}
 return best>eps?[...simplifyPath(points.slice(0,index+1),eps).slice(0,-1),...simplifyPath(points.slice(index),eps)]:[a,b];
}
