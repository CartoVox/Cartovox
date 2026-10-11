/* SPDX-License-Identifier: MIT
 * Bounded illustrated paint inside editable features. Streets, footprints and
 * source measurements stay in their ground coordinates.
 */
import {mix} from './cartovox-settlement-art.js';
const n=x=>Math.round(x*100)/100;
const points=p=>p.map(q=>q.map(n).join(',')).join(' ');
const polygon=(p,fill,ink,width=.5)=>`<polygon points="${points(p)}" fill="${fill}" stroke="${ink}" stroke-width="${width}"/>`;
export function illustrationDefinitions(p){
 return `<pattern id="cartovox-water-tooth" patternUnits="userSpaceOnUse" width="23" height="19"><path d="M2 4q4-2 8 0m4 9q3-1 6 0" fill="none" stroke="${mix(p.water,p.paper,.65)}" stroke-width=".45" opacity=".38"/></pattern>`;
}
export function wallArtwork(pts,width,p){
 const face=pts.map(([x,y])=>[x,y+Math.min(3,width*.8)]);
 return `<g data-wall-depth="true"><polyline points="${points(face)}" fill="none" stroke="${mix(p.paper,p.ink,.5)}" stroke-width="${n(width+1.4)}" stroke-linejoin="round"/>`
  +`<polyline points="${points(pts)}" fill="none" stroke="${p.ink}" stroke-width="${n(width+1)}" stroke-linejoin="round"/>`
  +`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.22)}" stroke-width="${n(width)}" stroke-linejoin="round"/>`
  +`<polyline points="${points(pts)}" fill="none" stroke="${mix(p.paper,p.ink,.4)}" stroke-width="${n(Math.max(.3,width*.3))}" stroke-dasharray="${n(width*.7)} ${n(width*.9)}"/></g>`;
}
/** Planting, a pool and walks, clipped to the civic parcel by the caller. */
export function precinctArtwork(poly,p,garden=true){
 const xs=poly.map(q=>q[0]),ys=poly.map(q=>q[1]);
 const x0=Math.min(...xs),y0=Math.min(...ys),w=Math.max(...xs)-x0,h=Math.max(...ys)-y0;
 if(w<15||h<15)return '';
 const cx=x0+w/2,cy=y0+h/2,out=[];
 for(const dx of (garden?[-.29,.29]:[]))for(const dy of [-.29,.29]){
  const x=cx+dx*w,y=cy+dy*h,bw=w*.12,bh=h*.1;
  out.push(polygon([[x-bw,y-bh],[x+bw,y-bh],[x+bw,y+bh],[x-bw,y+bh]],mix(p.land,p.ink,.15),mix(p.land,p.ink,.4),.7));
 }
 out.push(`<path d="M${n(cx)} ${n(y0+3)}V${n(y0+h-3)}M${n(x0+3)} ${n(cy)}H${n(x0+w-3)}" stroke="${mix(p.road,p.paper,.45)}" stroke-width="${n(Math.min(4,w*.05))}"/>`);
 out.push(`<ellipse cx="${n(cx)}" cy="${n(cy)}" rx="${n(w*.085)}" ry="${n(h*.075)}" fill="${p.water}" stroke="${mix(p.paper,p.ink,.2)}" stroke-width="1.4"/>`);
 return `<g data-civic-garden="true">${out.join('')}</g>`;
}
