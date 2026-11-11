/* SPDX-License-Identifier: MIT
 * CartoVox settlement roofs, drawn from a building's own ranges.
 *
 * The old path stamped one of six 64x64 drawings through a non-uniform matrix, so a
 * 9x22 m house got a roof squashed to 2.4:1 and every house on a street was the same
 * picture at a different stretch. Buildings planned by the block planner carry the
 * frame-aligned rectangles they were composed from, so the roof can be constructed in
 * the same coordinate space as the footprint instead of fitted to it.
 *
 * Style follows the Illustrated adventure atlas direction in world/cartography.py:
 * warm brown ink, warm fills, a sunlit slope and a shaded one, soft offset shadow.
 */
import {mix} from './cartovox-settlement-art.js';
import * as Det from './cartovox-settlement-math.js';

const n=v=>Math.round(v*100)/100;
const pts=list=>list.map(([x,y])=>`${n(x)},${n(y)}`).join(' ');
const poly=(points,fill,stroke='none',width=.7)=>`<polygon points="${pts(points)}" fill="${fill}"${stroke==='none'?'':` stroke="${stroke}" stroke-width="${n(width)}" stroke-linejoin="round"`}/>`;
const line=(points,stroke,width)=>`<polyline points="${pts(points)}" fill="none" stroke="${stroke}" stroke-width="${n(width)}" stroke-linecap="round" stroke-linejoin="round"/>`;

/** Roof palette for one building, derived from the map's tokens. */
export function roofPaint(p){
 return {
  // Strong sun/shade separation is what makes a pitched roof read at map scale. The
  // previous 0.26/0.2 split left a town looking like one dark mass.
  sun:mix(p.roof,p.paper,.42),
  shade:mix(p.roof,p.ink,.26),
  ridge:mix(p.roof,p.ink,.55),
  wall:mix(p.roof,p.paper,.6),
  ink:p.ink,
  eave:mix(p.roof,p.ink,.4),
 };
}

/**
 * Draw one range as a pitched roof.
 * The ridge follows the range's longer side, which is what a builder would do and what
 * keeps a terrace reading as a row of separate houses rather than one long shed.
 */
function range(r,u,v,paint,form,detail){
 const hw=r.w/2,hd=r.d/2;
 const at=(a,b)=>[r.cx+u[0]*a+v[0]*b,r.cy+u[1]*a+v[1]*b];
 const along=r.w>=r.d;
 const out=[];
 if(form==='technological'){
  const corners=[at(-hw,-hd),at(hw,-hd),at(hw,hd),at(-hw,hd)];
  return poly(corners,paint.shade,paint.ink,.7)
   +poly([at(-hw*.8,-hd*.8),at(hw*.8,-hd*.8),at(hw*.8,hd*.8),at(-hw*.8,hd*.8)],paint.sun,paint.ink,.5)
   +(detail?line([at(-hw*.6,-hd*.6),at(hw*.6,-hd*.6),at(hw*.6,hd*.6)],paint.ridge,.9):'');
 }
 if(form==='crystal'){
  const corners=[at(-hw,-hd),at(hw,-hd),at(hw,hd),at(-hw,hd)];
  return corners.map((q,i)=>poly([q,corners[(i+1)%4],[r.cx,r.cy]],i%2?paint.sun:paint.shade,paint.ink,.6)).join('');
 }
 if(form==='adobe'){
  const corners=[at(-hw,-hd),at(hw,-hd),at(hw,hd),at(-hw,hd)];
  const inset=[at(-hw*.8,-hd*.8),at(hw*.8,-hd*.8),at(hw*.8,hd*.8),at(-hw*.8,hd*.8)];
  return poly(corners,paint.wall,paint.ink,.8)+poly(inset,paint.sun,paint.shade,.6)
   +(detail?line([at(-hw*.55,-hd),at(-hw*.55,-hd*.75)],paint.ridge,1.2):'');
 }
 if(form==='pavilion'){
  const corners=[at(-hw,-hd),at(hw,-hd),at(hw,hd),at(-hw,hd)];
  const middle=r.w>=r.d?[at(-hw*.75,0),at(hw*.75,0)]:[at(0,-hd*.75),at(0,hd*.75)];
  return poly(corners,paint.shade,paint.ink,.7)
   +poly([corners[0],corners[1],at(hw*.72,-hd*.6),at(-hw*.72,-hd*.6)],paint.sun)
   +line(middle,paint.ridge,1.1)
   +(detail?corners.map(([x,y])=>line([[x,y],[r.cx+(x-r.cx)*.72,r.cy+(y-r.cy)*.72]],paint.eave,.5)).join(''):'');
 }
 if(along){
  // ridge runs along u; hips pull it in from both ends
  const inset=form==='hip'?Math.min(hd,hw*.55):0;
  const ridgeA=at(-hw+inset,0),ridgeB=at(hw-inset,0);
  const c1=at(-hw,-hd),c2=at(hw,-hd),c3=at(hw,hd),c4=at(-hw,hd);
  out.push(poly([c1,c2,ridgeB,ridgeA],paint.sun,paint.ink,.7));
  out.push(poly([c4,c3,ridgeB,ridgeA],paint.shade,paint.ink,.7));
  if(inset>0){
   out.push(poly([c1,ridgeA,c4],paint.shade,paint.ink,.6));
   out.push(poly([c2,ridgeB,c3],paint.sun,paint.ink,.6));
  }
  out.push(line([ridgeA,ridgeB],paint.ridge,Math.max(.5,Math.min(1.4,r.d*.06))));
  if(detail){
   const courses=Math.min(5,Math.max(1,Math.round(r.d/2.4)));
   for(let i=1;i<courses;i++){
    const t=i/courses;
    out.push(line([at(-hw+inset*t*.5,-hd*(1-t)),at(hw-inset*t*.5,-hd*(1-t))],paint.eave,.28));
    out.push(line([at(-hw+inset*t*.5,hd*(1-t)),at(hw-inset*t*.5,hd*(1-t))],paint.eave,.28));
   }
  }
 }else{
  const inset=form==='hip'?Math.min(hw,hd*.55):0;
  const ridgeA=at(0,-hd+inset),ridgeB=at(0,hd-inset);
  const c1=at(-hw,-hd),c2=at(-hw,hd),c3=at(hw,hd),c4=at(hw,-hd);
  out.push(poly([c1,c2,ridgeB,ridgeA],paint.sun,paint.ink,.7));
  out.push(poly([c4,c3,ridgeB,ridgeA],paint.shade,paint.ink,.7));
  if(inset>0){
   out.push(poly([c1,ridgeA,c4],paint.sun,paint.ink,.6));
   out.push(poly([c2,ridgeB,c3],paint.shade,paint.ink,.6));
  }
  out.push(line([ridgeA,ridgeB],paint.ridge,Math.max(.5,Math.min(1.4,r.w*.06))));
  if(detail){
   const courses=Math.min(5,Math.max(1,Math.round(r.w/2.4)));
   for(let i=1;i<courses;i++){
    const t=i/courses;
    out.push(line([at(-hw*(1-t),-hd+inset*t*.5),at(-hw*(1-t),hd-inset*t*.5)],paint.eave,.28));
    out.push(line([at(hw*(1-t),-hd+inset*t*.5),at(hw*(1-t),hd-inset*t*.5)],paint.eave,.28));
   }
  }
 }
 return out.join('');
}

/**
 * Full building artwork from its ranges.
 * `variant` only adds a chimney or a porch; it never changes the roof geometry, so a
 * decoration change cannot alter how a building reads on the street.
 */
export function buildingArtwork(footprint,roof,angle,p,options={}){
 const paint=roofPaint(p);
 const a=Number.isFinite(angle)?angle:0;
 const u=[Det.cos(a),Det.sin(a)],v=[-Det.sin(a),Det.cos(a)];
 const ranges=(roof&&Array.isArray(roof.ranges)?roof.ranges:[]).filter(r=>r&&Number.isFinite(r.cx)&&r.w>0&&r.d>0);
 if(!ranges.length)return null;
 const detail=options.detail!==false;
 const out=[];
 if(options.simple){
  // Largest cities only: one massed shape with a ridge. At that zoom a building is a
  // few pixels, and full roof geometry costs more than the 48 MiB source budget allows.
  out.push(poly(footprint,paint.sun,paint.ink,.6));
  const main=ranges.reduce((a,b)=>a.w*a.d>=b.w*b.d?a:b);
  const along=main.w>=main.d,h=along?main.w/2:main.d/2;
  const at=(a,b)=>[main.cx+u[0]*a+v[0]*b,main.cy+u[1]*a+v[1]*b];
  if(options.style==='adobe')out.push(poly(footprint.map(([x,y])=>[main.cx+(x-main.cx)*.8,main.cy+(y-main.cy)*.8]),paint.wall,paint.shade,.5));
  else out.push(line(along?[at(-h,0),at(h,0)]:[at(0,-h),at(0,h)],paint.shade,.5));
  return out.join('');
 }
 // A single ground shape under everything keeps the silhouette clean where ranges meet.
 out.push(poly(footprint,paint.wall,paint.ink,.8));
 const ordered=[...ranges].sort((x,y)=>y.w*y.d-x.w*x.d);
 const lift=Math.max(0,Math.min(5,options.lift??2));
 // Decorative bird's-eye elevation; the editable ground footprint stays put.
 for(const r of ordered){
  const at=(x,y)=>[r.cx+u[0]*x+v[0]*y,r.cy+u[1]*x+v[1]*y];
  const corners=[at(-r.w/2,-r.d/2),at(r.w/2,-r.d/2),at(r.w/2,r.d/2),at(-r.w/2,r.d/2)];
  if(lift)for(let i=0;i<4;i++){
   const a=corners[i],b=corners[(i+1)%4];
   if(b[0]-a[0]>0)continue;
   out.push(poly([a,b,[b[0],b[1]-lift],[a[0],a[1]-lift]],paint.wall,paint.eave,.35));
  }
 }
 out.push(`<g data-roof-elevation="${n(lift)}" transform="translate(0 ${n(-lift)})">`);
 for(const r of ordered)out.push(range(r,u,v,paint,['adobe','pavilion','technological','crystal'].includes(options.style)?options.style:roof.form||'gable',detail));
 if(detail&&options.chimney){
  const main=ordered[0],hw=main.w/2,hd=main.d/2;
  const along=main.w>=main.d;
  const cx=main.cx+u[0]*(along?hw*.55:0)+v[0]*(along?0:hd*.55);
  const cy=main.cy+u[1]*(along?hw*.55:0)+v[1]*(along?0:hd*.55);
  const s=Math.max(.7,Math.min(1.7,Math.min(main.w,main.d)*.13));
  out.push(poly([
   [cx-u[0]*s-v[0]*s,cy-u[1]*s-v[1]*s],[cx+u[0]*s-v[0]*s,cy+u[1]*s-v[1]*s],
   [cx+u[0]*s+v[0]*s,cy+u[1]*s+v[1]*s],[cx-u[0]*s+v[0]*s,cy-u[1]*s+v[1]*s],
  ],paint.ridge,paint.ink,.5));
 }
 if(options.landmark&&['medieval','pavilion'].includes(options.style||'medieval')){
  const main=ordered[0],x=main.cx,y=main.cy,r=Math.max(.8,Math.min(4,Math.min(main.w,main.d)*.23));
  const metal=mix(p.road,p.roof,.2),sun=mix(metal,p.paper,.45);
  out.push(`<g data-civic-crown="${options.landmark}"><ellipse cx="${n(x)}" cy="${n(y-r*.6)}" rx="${n(r)}" ry="${n(r*.58)}" fill="${paint.wall}" stroke="${paint.ink}" stroke-width=".5"/>`
   +`<path d="M${n(x-r)} ${n(y-r*.6)}Q${n(x-r*.9)} ${n(y-r*2.5)} ${n(x)} ${n(y-r*2.5)}Q${n(x+r*.9)} ${n(y-r*2.5)} ${n(x+r)} ${n(y-r*.6)}Z" fill="${metal}" stroke="${paint.ink}" stroke-width=".5"/>`
   +`<path d="M${n(x-r*.65)} ${n(y-r*.65)}Q${n(x-r*.6)} ${n(y-r*2)} ${n(x)} ${n(y-r*2.2)}" fill="none" stroke="${sun}" stroke-width="${n(r*.3)}"/>`
   +`<path d="M${n(x)} ${n(y-r*2.5)}v${n(-r*.5)}" stroke="${paint.ink}" stroke-width=".6"/></g>`);
 }
 out.push('</g>');
 return out.join('');
}
