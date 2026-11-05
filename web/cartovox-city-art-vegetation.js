/* SPDX-License-Identifier: MIT
 * CartoVox city vegetation and fields (Delta V15): trees in clumps with their shadows,
 * parks with paths, orchard rows and cemeteries inside the town's green blocks, and the
 * countryside round it as strip fields, enclosures, allotments, pasture, orchards and
 * woods with hedgerows and furrows.
 *
 * All of it is laid out from hashes of fixed lattice positions and feature serials, so
 * a tile draws the same trees and the same furrows as its neighbour and as an export.
 * Nothing here is saved in the city document: the Dress stage may later lay real fields
 * and trees as props, and props win (a chunk's `props` of kind 'tree' draw as trees).
 */
import {hash32,seeded} from './cartovox-city-art-styles.js';

export function pointInRing(x,y,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
export function distanceToRing(x,y,ring){
 let best=Infinity;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[j],b=ring[i],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
  best=Math.min(best,Math.hypot(x-a[0]-t*dx,y-a[1]-t*dy));
 }
 return best;
}
export function ringBox(ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0,y0,x1,y1];
}
export function ringArea(ring){
 let a=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)a+=(ring[j][0]-ring[i][0])*(ring[j][1]+ring[i][1]);
 return Math.abs(a)/2;
}

/* ---- trees in the town's green blocks --------------------------------------- */

const GREEN=new Set(['green','park','garden','cemetery']);

function blockRing(chunk,i){
 const t=chunk.blocks,ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v],t.coords[2*v+1]]);
 return ring;
}

/**
 * Trees, park paths and headstones for every green block of a chunk, in chunk-relative
 * metres: {offsets (per block, into trees), trees: Float32Array [x, y, r, ...],
 * paths: Map(block → [[a, b]]), stones: Map(block → Float32Array)}.
 */
export function blockGreenery(chunk){
 const t=chunk.blocks,n=t.count,wards=chunk.enums['blocks.ward'];
 const offsets=new Uint32Array(n+1),trees=[],paths=new Map(),stones=new Map();
 for(let i=0;i<n;i++){
  offsets[i]=trees.length/3;
  const ward=wards[t.ward[i]];
  if(!GREEN.has(ward))continue;
  const ring=blockRing(chunk,i),[x0,y0,x1,y1]=ringBox(ring),area=ringArea(ring);
  const rnd=seeded(hash32(t.serial[i],0x7ee5));
  // The longest edge sets the block's grain.
  let best=0,grain=0;
  for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length],l=Math.hypot(b[0]-a[0],b[1]-a[1]);if(l>best){best=l;grain=Math.atan2(b[1]-a[1],b[0]-a[0]);}}
  const inside=(x,y,margin)=>pointInRing(x,y,ring)&&distanceToRing(x,y,ring)>margin;
  if(ward==='garden'){
   // Orchard rows along the block's grain.
   const c=Math.cos(grain),s=Math.sin(grain),cx=(x0+x1)/2,cy=(y0+y1)/2,R=Math.hypot(x1-x0,y1-y0)/2;
   for(let a=-R;a<=R;a+=6)for(let b=-R;b<=R;b+=6){
    const x=cx+a*c-b*s,y=cy+a*s+b*c;
    if(inside(x,y,2.5))trees.push(x,y,1.7+rnd()*.5);
   }
   continue;
  }
  let lanes=[];
  if((ward==='green'||ward==='park')&&area>2500&&ring.length>=4){
   // Two paths crossing the park, edge to edge through its middle.
   const mid=k=>{const a=ring[k%ring.length],b=ring[(k+1)%ring.length];return [(a[0]+b[0])/2,(a[1]+b[1])/2];};
   const half=Math.floor(ring.length/2);
   lanes=[[mid(0),mid(half)],[mid(Math.floor(half/2)),mid(half+Math.floor(half/2))]];
   paths.set(i,lanes);
  }
  const nearLane=(x,y)=>lanes.some(([a,b])=>{
   const dx=b[0]-a[0],dy=b[1]-a[1],u=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
   return Math.hypot(x-a[0]-u*dx,y-a[1]-u*dy)<5;
  });
  if(ward==='cemetery'){
   const list=[];
   for(let y=y0+3;y<y1;y+=3.2)for(let x=x0+2;x<x1;x+=2.2)if(inside(x,y,2)&&rnd()<.8)list.push(x,y,.45);
   stones.set(i,Float32Array.from(list));
  }
  // Trees in clumps: a jittered lattice thinned by a slow noise, so groves and glades.
  const step=ward==='cemetery'?14:9;
  for(let y=y0+step/2;y<y1;y+=step)for(let x=x0+step/2;x<x1;x+=step){
   const px=x+(rnd()-.5)*step*.8,py=y+(rnd()-.5)*step*.8,r=2.6+rnd()*2.2;
   const clump=Math.sin(px*.021+t.serial[i])*Math.cos(py*.017)+rnd()*.6;
   if(clump<.05)continue;
   if(inside(px,py,r*.6)&&!nearLane(px,py))trees.push(px,py,r);
  }
 }
 offsets[n]=trees.length/3;
 return {offsets,trees:Float32Array.from(trees),paths,stones};
}

/* ---- the countryside ---------------------------------------------------------- */

const CELL=220;

/**
 * Fields round the town: parcels on a jittered lattice that stay off the built
 * footprint and the water. Returns {parcels: [{ring, box, kind}], plots: [{ring, box,
 * colour, angle, kind}], trees: [{box, points: Float32Array [x, y, r, ...]}]}, frame metres.
 */
export function countryside(field,footprint,extent,seed){
 const [ex,ey,ew,eh]=extent,salt=seed>>>0;
 const i0=Math.floor(ex/CELL)-1,i1=Math.ceil((ex+ew)/CELL)+1,j0=Math.floor(ey/CELL)-1,j1=Math.ceil((ey+eh)/CELL)+1;
 const jitter=(i,j)=>{const h=hash32(salt,i,j);return [i*CELL+((h&1023)/1023-.5)*CELL*.38,j*CELL+(((h>>10)&1023)/1023-.5)*CELL*.38];};
 const rings=footprint.filter(r=>r.length>=3);
 const outside=(x,y)=>!rings.some(r=>pointInRing(x,y,r));
 const gap=(x,y)=>rings.length?Math.min(...rings.map(r=>distanceToRing(x,y,r))):1e9;
 const fx=field.extent;
 const onGrid=(x,y)=>x>=fx[0]&&y>=fx[1]&&x<=fx[0]+fx[2]&&y<=fx[1]+fx[3];
 const parcels=[],plots=[],trees=[];
 const lerp=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 for(let j=j0;j<j1;j++)for(let i=i0;i<i1;i++){
  const c=[jitter(i,j),jitter(i+1,j),jitter(i+1,j+1),jitter(i,j+1)];
  const centre=[(c[0][0]+c[2][0])/2,(c[0][1]+c[2][1])/2];
  const tests=[...c,centre,lerp(c[0],c[1],.5),lerp(c[1],c[2],.5),lerp(c[2],c[3],.5),lerp(c[3],c[0],.5)];
  if(!tests.every(p=>onGrid(p[0],p[1])&&outside(p[0],p[1])&&!field.isWet(p)))continue;
  const d=gap(centre[0],centre[1]);
  if(d<CELL*.4)continue;
  const h=hash32(salt,i,j,77),u=(h&0xffff)/65536,rnd=seeded(h);
  const near=d<420,far=d>1300;
  const kind=near?(u<.4?'allotments':u<.62?'orchard':'strips')
   :far?(u<.35?'enclosure':u<.62?'pasture':u<.82?'wood':'strips')
   :(u<.55?'strips':u<.78?'enclosure':u<.9?'pasture':'wood');
  const box=ringBox(c);
  parcels.push({ring:c,box,kind});
  const axis=(h>>17)&1,[a0,a1,a2,a3]=axis?[c[1],c[2],c[3],c[0]]:c;
  const furrow=Math.atan2(a3[1]-a0[1],a3[0]-a0[0]);
  if(kind==='strips'||kind==='enclosure'||kind==='allotments'){
   const n=kind==='strips'?5+Math.floor(rnd()*5):kind==='enclosure'?2:6,m=kind==='allotments'?4:1;
   for(let k=0;k<n;k++)for(let q=0;q<m;q++){
    const s0=k/n,s1=(k+1)/n,t0=q/m,t1=(q+1)/m;
    const P=(s,t)=>lerp(lerp(a0,a1,s),lerp(a3,a2,s),t);
    const ring=[P(s0,t0),P(s1,t0),P(s1,t1),P(s0,t1)];
    plots.push({ring,box:ringBox(ring),colour:Math.floor(rnd()*4),angle:kind==='allotments'?furrow+Math.PI/2:furrow,kind});
   }
  }else plots.push({ring:c,box,colour:kind==='pasture'?4:kind==='orchard'?4:2,angle:furrow,kind});
  if(kind==='wood'||kind==='orchard'){
   const points=[],step=kind==='wood'?7:8;
   for(let y=box[1];y<box[3];y+=step)for(let x=box[0];x<box[2];x+=step){
    const px=kind==='wood'?x+(rnd()-.5)*step:x,py=kind==='wood'?y+(rnd()-.5)*step:y;
    if(pointInRing(px,py,c)&&distanceToRing(px,py,c)>3&&(kind==='orchard'||rnd()<.85))points.push(px,py,kind==='wood'?3+rnd()*2.4:2);
   }
   if(points.length)trees.push({box,points:Float32Array.from(points)});
  }
 }
 return {parcels,plots,trees};
}
