/* SPDX-License-Identifier: MIT
 * Water-aware path partitioning and deliberate settlement crossing selection.
 */
import * as Det from './cartovox-settlement-math.js';

const EPSILON=1e-7;
const near=(a,b)=>Det.hypot(a[0]-b[0],a[1]-b[1])<.001;
const point=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];

function inside(p,polygon){
 let result=false;
 for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
  const a=polygon[i],b=polygon[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])result=!result;
 }
 return result;
}

function intersection(a,b,c,d){
 const rx=b[0]-a[0],ry=b[1]-a[1],sx=d[0]-c[0],sy=d[1]-c[1],den=rx*sy-ry*sx;
 if(Math.abs(den)<EPSILON)return null;
 const qx=c[0]-a[0],qy=c[1]-a[1],t=(qx*sy-qy*sx)/den,u=(qx*ry-qy*rx)/den;
 return t>EPSILON&&t<1-EPSILON&&u>=-EPSILON&&u<=1+EPSILON?t:null;
}

export function pathLength(points){
 let length=0;
 for(let index=1;index<points.length;index++)length+=Det.hypot(points[index][0]-points[index-1][0],points[index][1]-points[index-1][1]);
 return length;
}

export function pathMidpoint(points){
 const target=pathLength(points)/2;let travelled=0;
 for(let index=1;index<points.length;index++){
  const a=points[index-1],b=points[index],length=Det.hypot(b[0]-a[0],b[1]-a[1]);
  if(travelled+length>=target)return point(a,b,length?(target-travelled)/length:0);
  travelled+=length;
 }
 return points.at(-1)||[0,0];
}

export function partitionPathByPolygons(points,polygons){
 const sections=[];let active=null;
 const blocked=p=>polygons.some(polygon=>inside(p,polygon));
 const append=(wet,start,end)=>{
  if(Det.hypot(end[0]-start[0],end[1]-start[1])<EPSILON)return;
  if(active&&active.wet===wet&&near(active.points.at(-1),start))active.points.push(end);
  else{if(active)sections.push(active);active={wet,points:[start,end]};}
 };
 for(let index=1;index<points.length;index++){
  const a=points[index-1],b=points[index],cuts=[0,1];
  for(const polygon of polygons)for(let edge=0;edge<polygon.length;edge++){
   const t=intersection(a,b,polygon[edge],polygon[(edge+1)%polygon.length]);if(t!==null)cuts.push(t);
  }
  cuts.sort((x,y)=>x-y);
  const unique=cuts.filter((value,cut)=>!cut||value-cuts[cut-1]>EPSILON);
  for(let cut=1;cut<unique.length;cut++){
   const from=unique[cut-1],to=unique[cut],middle=point(a,b,(from+to)/2);
   append(blocked(middle),point(a,b,from),point(a,b,to));
  }
 }
 if(active)sections.push(active);
 return {sections,dry:sections.filter(section=>!section.wet).map(section=>section.points),wet:sections.filter(section=>section.wet).map(section=>section.points)};
}

/* A river wider than one street segment of the town's graph is crossed by a chain of
   segments meeting end to end: one enters the water on a bank, the next carry on
   through it, and the last comes out on the far bank. Each chain is followed from
   the road that enters, taking the straightest continuation (within 35 degrees) at
   each junction in the water, for at most twelve segments. */
function chainedCrossings(roads,riverPolygons,sections){
 const key=p=>p[0].toFixed(2)+','+p[1].toFixed(2),at=new Map(),out=[];
 roads.forEach((road,index)=>{for(const end of [0,road.points.length-1]){const k=key(road.points[end]);if(!at.has(k))at.set(k,[]);at.get(k).push({index,end});}});
 roads.forEach((road,index)=>{
  const first=sections[index];if(first.length<2)return;
  for(const [end,entry] of [[road.points.length-1,first.at(-1)],[0,first[0]]]){
   const before=end?first.at(-2):first[1];
   if(!entry.wet||before?.wet!==false)continue;
   const pts=(end?entry.points:entry.points.slice().reverse()).slice(),used=new Set([index]);
   let here=road.points[end],heading=Det.atan2(pts.at(-1)[1]-pts.at(-2)[1],pts.at(-1)[0]-pts.at(-2)[0]),links=[road];
   for(let step=0;step<12;step++){
    let best=null;
    for(const {index:next,end:joint} of at.get(key(here))||[]){
     if(used.has(next))continue;const other=roads[next],line=joint?other.points.slice().reverse():other.points;
     const turn=Math.abs(((Det.atan2(line[1][1]-line[0][1],line[1][0]-line[0][0])-heading)%(2*Math.PI)+3*Math.PI)%(2*Math.PI)-Math.PI);
     if(turn<=Math.PI*35/180&&(!best||turn<best.turn))best={next,line,turn};
    }
    if(!best)break;
    used.add(best.next);links.push(roads[best.next]);
    const parts=partitionPathByPolygons(best.line,riverPolygons).sections;
    if(!parts.length||!parts[0].wet)break;
    pts.push(...parts[0].points.slice(1));
    if(parts.length>1){out.push({road,links,points:pts});break;}
    here=best.line.at(-1);heading=Det.atan2(best.line.at(-1)[1]-best.line.at(-2)[1],best.line.at(-1)[0]-best.line.at(-2)[0]);
   }
  }
 });
 return out;
}

export function selectBridgeCrossings(roads,riverPolygons,{limit=2,minSeparation=40,bars=[]}={}){
 if(!riverPolygons.length||limit<1)return [];
 const rank={royal:0,main:0,market:4,town:12,local:28,'farm-spine':42,'farm-access':48,trail:60,foot:60,footpath:60};
 const candidates=[],sections=[];
 for(const road of roads){
  const result=partitionPathByPolygons(road.points,riverPolygons);sections.push(result.sections);
  for(let index=0;index<result.sections.length;index++){
   const section=result.sections[index];
   if(!section.wet||result.sections[index-1]?.wet!==false||result.sections[index+1]?.wet!==false)continue;
   const length=pathLength(section.points),midpoint=pathMidpoint(section.points),priority=rank[road.class]??36;
   candidates.push({road,points:section.points,length,midpoint,score:length+priority-road.width*1.5});
  }
 }
 // A chain ranks by its least important street, and pays for each extra segment.
 for(const chain of chainedCrossings(roads,riverPolygons,sections)){
  const length=pathLength(chain.points),priority=Math.max(...chain.links.map(road=>rank[road.class]??36)),width=Math.min(...chain.links.map(road=>road.width));
  candidates.push({road:chain.road,points:chain.points,length,midpoint:pathMidpoint(chain.points),score:length+priority-width*1.5+4*(chain.links.length-1)});
 }
 // In a braided river a crossing that can rest on bars has less open water to span,
 // and each metre of it on a bar counts half.
 if(bars.length)for(const candidate of candidates)candidate.score-=partitionPathByPolygons(candidate.points,bars).wet.reduce((sum,piece)=>sum+pathLength(piece),0)*.5;
 candidates.sort((a,b)=>a.score-b.score||a.road.id.localeCompare(b.road.id));
 const selected=[],roadsUsed=new Set();
 for(const candidate of candidates){
  if(selected.length>=limit)break;
  if(roadsUsed.has(candidate.road.id)||selected.some(other=>Det.hypot(other.midpoint[0]-candidate.midpoint[0],other.midpoint[1]-candidate.midpoint[1])<minSeparation))continue;
  selected.push(candidate);roadsUsed.add(candidate.road.id);
 }
 return selected;
}

/* How far p stands from the nearest edge of any of `rings`. */
function ringGap(p,rings){
 let best=Infinity;
 for(const ring of rings)for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[j],b=ring[i],dx=b[0]-a[0],dy=b[1]-a[1],l2=dx*dx+dy*dy;
  const t=l2?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l2)):0;
  const ex=a[0]+dx*t-p[0],ey=a[1]+dy*t-p[1],d=ex*ex+ey*ey;
  if(d<best)best=d;
 }
 return Math.sqrt(best);
}

/* The polyline cut back from its last point to the last place, walking in from that end,
   that stands within `reach` of `rings`; null when none does. */
function cutBack(points,rings,reach,step){
 for(let k=points.length-1;k>0;k--){
  const a=points[k-1],b=points[k],l=Det.hypot(b[0]-a[0],b[1]-a[1]);
  const n=Math.max(1,Math.ceil(l/step));
  for(let s=n;s>=0;s--){
   const q=point(a,b,s/n);
   if(ringGap(q,rings)<=reach)return s===n&&k===points.length-1?points:[...points.slice(0,k),q];
  }
 }
 return null;
}

/**
 * A lane that runs on past the town into open country, cut back to within `reach`
 * metres of the built ground. The planner rules its lanes on past the last back street
 * and prunes the overshoot as a dead end; drawn whole, those ends ran a hundred metres and
 * more into the fields, side by side, and stopped there. `loose` says which ends dangle
 * ([start, end]); `rings` are the blocks and buildings round the lane. Returns the points
 * kept (shorter than 3 m is none), or null.
 */
export function trimLooseLane(points,loose,rings,reach=15){
 let kept=points;
 if(loose[1])kept=cutBack(kept,rings,reach,2);
 if(kept&&loose[0]){
  const back=cutBack(kept.slice().reverse(),rings,reach,2);
  kept=back&&back.reverse();
 }
 return kept&&pathLength(kept)>=3?kept:null;
}
