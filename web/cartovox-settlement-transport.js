/* Saved transport keeps its own alignment and identity at town scale. */
import * as Det from './cartovox-settlement-math.js';
import {hash32} from './cartovox-settlement-rng.js';
export const ROAD_KINDS=['royal','main','market','town','local','trail','footpath','road','foot','roads','trails','trunk','spur','track','cart','pass','causeway','old'];
export const RAIL_KINDS=['mainline','branch'];
export const isRail=record=>record?.route_type==='railway'||RAIL_KINDS.includes(record?.kind);
export const roadWidth=kind=>['trail','foot','footpath','trails','track'].includes(kind)?3:kind==='royal'?11:['local','town','cart'].includes(kind)?6:kind==='old'?4:8;
/**
 * The roads out of a town on open ground, where no world says where its roads go: two
 * leave a village, three a town and four a larger one, evenly spaced on a turn fixed by
 * the seed. Angles in radians, in the plan's own frame (the city builder's blank towns
 * and the settlement planner lay the same roads).
 */
export function blankRoadAngles(seed,population){
 const count=population<600?2:population<5000?3:4;
 const phase=hash32((seed>>>0)^0x5bd1e995)%360*Math.PI/180;
 return Array.from({length:count},(_,k)=>phase+k*2*Math.PI/count);
}
export function clippedLines(line,half){
 const pieces=[];let current=[];
 for(let i=1;i<line.length;i++){
  const a=line[i-1],b=line[i],dx=b[0]-a[0],dy=b[1]-a[1];let t0=0,t1=1,ok=true;
  for(const [p,q] of [[-dx,a[0]+half],[dx,half-a[0]],[-dy,a[1]+half],[dy,half-a[1]]]){
   if(Math.abs(p)<1e-12){if(q<0){ok=false;break;}continue;}
   const t=q/p;if(p<0)t0=Math.max(t0,t);else t1=Math.min(t1,t);
   if(t0>t1){ok=false;break;}
  }
  if(!ok){if(current.length>1)pieces.push(current);current=[];continue;}
  const start=[a[0]+dx*t0,a[1]+dy*t0],end=[a[0]+dx*t1,a[1]+dy*t1];
  if(!current.length||Det.hypot(current.at(-1)[0]-start[0],current.at(-1)[1]-start[1])>1e-5){if(current.length>1)pieces.push(current);current=[start];}
  current.push(end);
  if(t1<1){pieces.push(current);current=[];}
 }
 if(current.length>1)pieces.push(current);
 return pieces;
}
export function railSvg(pts,props,ink,round){
 const points=pts.map(p=>p.map(round).join(',')).join(' '),branch=props.class==='branch';
 let ties='',carry=branch?7:5;
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],z=pts[i],dx=z[0]-a[0],dy=z[1]-a[1],l=Det.hypot(dx,dy);if(!l)continue;
  const ux=dx/l,uy=dy/l,h=branch?2.2:3;
  let at=carry;for(;at<=l;at+=branch?14:10){const x=a[0]+ux*at,y=a[1]+uy*at;ties+=`M${round(x-uy*h)} ${round(y+ux*h)}L${round(x+uy*h)} ${round(y-ux*h)}`;}carry=at-l;
 }
 return `${props.crossing==='river'?`<polyline points="${points}" fill="none" stroke="${ink}" stroke-opacity=".3" stroke-width="7"/>`:''}<g data-railway="${branch?'branch':'mainline'}"><polyline points="${points}" fill="none" stroke="${ink}" stroke-width="${branch?1:1.4}"/><path d="${ties}" fill="none" stroke="${ink}" stroke-width=".8"/></g>`;
}
