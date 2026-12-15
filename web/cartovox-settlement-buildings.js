/* SPDX-License-Identifier: MIT
 * CartoVox settlement buildings: footprints fitted into lots, aligned to their street.
 *
 * Two rules do almost all the visible work:
 *
 * 1. Every building fronting the same street edge puts its front face on ONE shared
 *    line, plus a ward-scoped jitter. That single constraint is the difference between
 *    a street and a scatter of boxes.
 * 2. The footprint is shrunk to the ward's coverage while PINNING the front edge, so
 *    open space ends up behind the building where a yard belongs, not around it.
 *
 * Footprints are composed from one to three frame-aligned ranges rather than drawn as
 * one box. That yields L, U and T plans, and it lets the renderer draw a roof from the
 * ranges instead of stretching a 64x64 symbol to fit whatever rectangle it was given.
 */
import {area, centroid, orientedBox, clipByLine, dist, sub, add, unit, dot, lerp, pointInRing, distToSegment, crossesProperly, bbox, boxesOverlap, UniformGrid} from './cartovox-settlement-geom.js';
import {vary, gauss, pick} from './cartovox-settlement-rng.js';
import {WARDS,BURGAGE} from './cartovox-settlement-blocks.js';
import * as Det from './cartovox-settlement-math.js';

/** Largest axis-aligned rectangle in the lot frame, by an eight-step depth sweep. */
function fitRectangle(ring,origin,u,v,maxDepth){
 const local=ring.map(p=>{const d=sub(p,origin);return [dot(d,u),dot(d,v)];});
 let vLo=Infinity,vHi=-Infinity;
 for(const p of local){if(p[1]<vLo)vLo=p[1];if(p[1]>vHi)vHi=p[1];}
 vLo=Math.max(vLo,0);
 vHi=Math.min(vHi,maxDepth);
 if(vHi<=vLo)return null;
 let best=null;
 for(let k=1;k<=8;k++){
  const depth=vLo+(vHi-vLo)*k/8;
  // u-interval common to every depth up to here, so the rectangle stays inside
  let lo=-Infinity,hi=Infinity;
  for(let s=1;s<=k;s++){
   const d=vLo+(vHi-vLo)*s/8;
   const span=spanAt(local,d);
   if(!span)return best;
   lo=Math.max(lo,span[0]);hi=Math.min(hi,span[1]);
  }
  if(hi-lo<1.5)continue;
  const a=(hi-lo)*(depth-vLo);
  if(!best||a>best.area)best={lo,hi,depth:depth-vLo,base:vLo,area:a};
 }
 return best;
}

/** Horizontal extent of a polygon at a given depth, in the local frame. */
function spanAt(local,depth){
 const xs=[];
 for(let i=0;i<local.length;i++){
  const a=local[i],b=local[(i+1)%local.length];
  if((a[1]>depth)!==(b[1]>depth)){
   const t=(depth-a[1])/(b[1]-a[1]);
   xs.push(a[0]+(b[0]-a[0])*t);
  }
 }
 if(xs.length<2)return null;
 xs.sort((p,q)=>p-q);
 return [xs[0],xs[xs.length-1]];
}

/** Does a footprint stand inside a lot, to the millimetre: no corner out, no side crossing? */
function fitsWithin(footprint,ring){
 const tol=1e-3,next=(r,i)=>r[(i+1)%r.length];
 for(let i=0;i<footprint.length;i++)for(let j=0;j<ring.length;j++){
  if(crossesProperly(footprint[i],next(footprint,i),ring[j],next(ring,j),tol))return false;
 }
 return footprint.every(p=>pointInRing(p,ring)||ring.some((q,j)=>distToSegment(p,q,next(ring,j))<=tol));
}

/**
 * The room a lot really has for a footprint spanning depths from..to around `centre`.
 * The eight-sample fit is a good estimate of how big a building can be, not of where
 * the lot's edges are: it never looks at the front line, and on a concave lot it spans
 * the gap between two pieces. The sides are straight between corners, so the front, the
 * back and both sides of every corner depth between them bound the room exactly.
 */
function roomFor(ring,origin,u,v,from,to,centre){
 const local=ring.map(p=>{const d=sub(p,origin);return [dot(d,u),dot(d,v)];});
 const step=1e-6,depths=[from+step,to-step];
 for(const p of local)if(p[1]>from&&p[1]<to)depths.push(p[1]-step,p[1]+step);
 let lo=-Infinity,hi=Infinity;
 for(const depth of depths){
  const xs=[];
  for(let i=0;i<local.length;i++){
   const a=local[i],b=local[(i+1)%local.length];
   if((a[1]>depth)!==(b[1]>depth))xs.push(a[0]+(b[0]-a[0])*(depth-a[1])/(b[1]-a[1]));
  }
  xs.sort((p,q)=>p-q);
  // the piece of the lot the footprint stands on, not the hull of every piece
  let piece=null,miss=Infinity;
  for(let i=0;i+1<xs.length;i+=2){
   const off=xs[i]>centre?xs[i]-centre:xs[i+1]<centre?centre-xs[i+1]:0;
   if(off<miss){miss=off;piece=[xs[i],xs[i+1]];}
  }
  if(!piece)return null;
  lo=Math.max(lo,piece[0]);hi=Math.min(hi,piece[1]);
 }
 return hi>lo?[lo,hi]:null;
}

/* Is a ring convex (no turn against the others)? */
function convex(ring){
 let sign=0;
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],c=ring[(i+2)%ring.length];
  const z=(b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]);
  if(Math.abs(z)<1e-9)continue;
  if(sign&&Math.sign(z)!==sign)return false;
  sign=Math.sign(z);
 }
 return true;
}

/* A ring's longest side over its shortest. */
function aspect(ring){
 const sides=ring.map((p,i)=>dist(p,ring[(i+1)%ring.length]));
 return Math.max(...sides)/Math.max(.1,Math.min(...sides));
}

/* A ring without the stubs a clip leaves where a corner sits near the line: points
   closer than `near` to the last kept are dropped. */
function tidy(ring,near=.6){
 const out=[];
 for(const p of ring)if(!out.length||dist(p,out.at(-1))>near)out.push(p);
 while(out.length>3&&dist(out[0],out.at(-1))<=near)out.pop();
 return out.length>=3?out:ring;
}

const rectRing=(cx,cy,w,d,u,v)=>{
 const hw=w/2,hd=d/2;
 return [[-hw,-hd],[hw,-hd],[hw,hd],[-hw,hd]].map(([a,b])=>[cx+u[0]*a+v[0]*b,cy+u[1]*a+v[1]*b]);
};

/**
 * Compose a footprint from frame-aligned ranges.
 * U keeps a gateway gap rather than closing into a courtyard, because the scene schema
 * allows one ring with no holes, and a gated yard is the historically correct form too.
 */
function compose(form,cx,cy,w,d,u,v,rng,family){
 // Use the specialist range if the plot can carry it. Never discard an
 // established enclosed court to force a different footprint onto it.
 if(family&&form!=='courtyard')form=family[0];
 const ranges=[{cx,cy,w,d}];
 if(form==='courtyard'&&w>=6&&d>=6){
  const wall=Math.max(1.6,Math.min(w,d)*.16),iw=w-wall*2,id=d-wall*2;
  if(iw>=2.2&&id>=2.2){
   const ring=rectRing(cx,cy,w,d,u,v),hole=rectRing(cx,cy,iw,id,u,v);
   const fd=wall,sd=(d-wall)/2;
   const front={cx:cx,cy:cy-v[1]*(d-wall)/2,w,d:fd};
   const back={cx:cx,cy:cy+v[1]*(d-wall)/2,w,d:fd};
   const left={cx:cx-u[0]*(w-wall)/2,cy:cy-u[1]*(w-wall)/2,w:wall,d:sd*2};
   const right={cx:cx+u[0]*(w-wall)/2,cy:cy+u[1]*(w-wall)/2,w:wall,d:sd*2};
   return {ring,hole,ranges:[front,back,left,right],form:'courtyard'};
  }
 }
 if(form==='long'&&w>=7&&d>=7){
  return {ring:rectRing(cx,cy,w,d,u,v),ranges,form:'hip'};
 }
 if(form==='rect'||w<7||d<7)return {ring:rectRing(cx,cy,w,d,u,v),ranges,form:'gable'};
 if(form==='L'){
  const aw=w*(.5+rng()*.18),ad=d;
  const bw=w-aw,bd=d*(.42+rng()*.18);
  const ax=cx+u[0]*(aw-w)/2+v[0]*0,ay=cy+u[1]*(aw-w)/2;
  const bx=cx+u[0]*(w-bw)/2+v[0]*(d-bd)/2,by=cy+u[1]*(w-bw)/2+v[1]*(d-bd)/2;
  const ring=unionRanges([{cx:ax,cy:ay,w:aw,d:ad},{cx:bx,cy:by,w:bw,d:bd}],u,v);
  return {ring,ranges:[{cx:ax,cy:ay,w:aw,d:ad},{cx:bx,cy:by,w:bw,d:bd}],form:'gable'};
 }
 if(form==='T'){
  const fw=w,fd=d*(.46+rng()*.14);
  const wingW=w*(.36+rng()*.16),wingD=d-fd;
  const fx=cx-v[0]*(d-fd)/2,fy=cy-v[1]*(d-fd)/2;
  const gx=cx+v[0]*fd/2,gy=cy+v[1]*fd/2;
  const r=[{cx:fx,cy:fy,w:fw,d:fd},{cx:gx,cy:gy,w:wingW,d:wingD}];
  return {ring:unionRanges(r,u,v),ranges:r,form:'hip'};
 }
 // U: a front range with two wings running back, open at the rear
 const fw=w,fd=d*(.34+rng()*.1),wingW=w*(.26+rng()*.08),wingD=d-fd;
 const fx=cx-v[0]*(d-fd)/2,fy=cy-v[1]*(d-fd)/2;
 const off=(fw-wingW)/2;
 const r=[
  {cx:fx,cy:fy,w:fw,d:fd},
  {cx:cx-u[0]*off+v[0]*fd/2,cy:cy-u[1]*off+v[1]*fd/2,w:wingW,d:wingD},
  {cx:cx+u[0]*off+v[0]*fd/2,cy:cy+u[1]*off+v[1]*fd/2,w:wingW,d:wingD},
 ];
 return {ring:unionRanges(r,u,v),ranges:r,form:'hip'};
}

/**
 * Outline of a set of axis-aligned ranges in the local frame, as one ring.
 * Marching the local-frame rectangles keeps the result a simple polygon, which the
 * scene schema requires.
 */
export function unionRanges(ranges,u,v){
 const pts=[];
 for(const r of ranges)pts.push(...rectRing(r.cx,r.cy,r.w,r.d,u,v));
 // A convex hull of the ranges loses the notch that makes an L an L, so walk the
 // local-frame silhouette instead: sample the outline on a fine grid of range edges.
 const local=pts.map(p=>[dot(p,u),dot(p,v)]);
 const xs=[...new Set(local.map(p=>Math.round(p[0]*1e4)/1e4))].sort((a,b)=>a-b);
 const cells=[];
 for(let i=0;i+1<xs.length;i++){
  const mx=(xs[i]+xs[i+1])/2;
  let lo=Infinity,hi=-Infinity;
  for(const r of ranges){
   const rc=[dot([r.cx,r.cy],u),dot([r.cx,r.cy],v)];
   if(mx<rc[0]-r.w/2-1e-6||mx>rc[0]+r.w/2+1e-6)continue;
   lo=Math.min(lo,rc[1]-r.d/2);hi=Math.max(hi,rc[1]+r.d/2);
  }
  if(lo<hi)cells.push({x0:xs[i],x1:xs[i+1],lo,hi});
 }
 if(!cells.length)return rectRing(ranges[0].cx,ranges[0].cy,ranges[0].w,ranges[0].d,u,v);
 const top=[],bottom=[];
 for(const c of cells){top.push([c.x0,c.lo],[c.x1,c.lo]);bottom.push([c.x0,c.hi],[c.x1,c.hi]);}
 const ring=[...top,...bottom.reverse()];
 const dedup=ring.filter((p,i)=>i===0||Math.abs(p[0]-ring[i-1][0])>1e-6||Math.abs(p[1]-ring[i-1][1])>1e-6);
 return dedup.map(([a,b])=>[u[0]*a+v[0]*b,u[1]*a+v[1]*b]);
}

/**
 * Place a building in each lot.
 * `frontLines` memoises one line per (street edge, side) so every building on that side
 * of that street lands on the same line. This is the alignment.
 */
/**
 * A church on its block: nave, chancel and transepts, laid east to west where the block
 * allows (the altar at the east end), else along the block. `length` is the whole
 * church's length; it shrinks until the church stands clear of the block's edges.
 */
export function churchFor(lot,length){
 const ring=lot.ring;
 // Round the churchyard's middle; a churchyard bent round a corner has its middle off
 // its own ground, and then the church stands on the ground deepest inside it.
 return churchAt(lot,length,centroid(ring))||churchAt(lot,length,deepestPoint(ring));
}

/* The point deepest inside a ring, on a 2 m lattice (null for a ring too thin for one). */
function deepestPoint(ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 let best=null,depth=0;
 for(let x=x0+1;x<x1;x+=2)for(let y=y0+1;y<y1;y+=2){
  if(!pointInRing([x,y],ring))continue;
  let d=Infinity;
  for(let i=0;i<ring.length;i++)d=Math.min(d,distToSegment([x,y],ring[i],ring[(i+1)%ring.length]));
  if(d>depth){depth=d;best=[x,y];}
 }
 return best;
}

function churchAt(lot,length,c){
 if(!c)return null;
 const ring=lot.ring;
 const fits=poly=>poly.every(p=>pointInRing(p,ring)&&ring.every((q,j)=>distToSegment(p,q,ring[(j+1)%ring.length])>=2.5));
 const axes=[[1,0],lot.church?.axis||orientedBox(ring).axis];
 for(let k=0;k<12;k++){
  const L=length*Det.pow(.88,k);if(L<12)break;
  for(const u of axes){
   const v=[-u[1],u[0]],W=Math.max(6,L*.3);
   const nave=L*.7,chancel=L-nave;
   const at=(a,b)=>[c[0]+u[0]*a+v[0]*b,c[1]+u[1]*a+v[1]*b];
   const [nx,ny]=at(-L/2+nave/2,0),[cx,cy]=at(L/2-chancel/2,0),[tx,ty]=at(-L/2+nave*.9,0);
   const ranges=[{cx:nx,cy:ny,w:nave,d:W},{cx,cy,w:chancel,d:W*.78}];
   if(L>=30)ranges.push({cx:tx,cy:ty,w:W*.9,d:W*2.3});
   const poly=unionRanges(ranges,u,v);
   if(fits(poly))return {ring:poly,ranges,roof:'gable',angle:Det.atan2(u[1],u[0])};
  }
 }
 return null;
}

/* Do two building rings share an interior area? A shared party wall does not count: only
   a vertex standing inside the other, or edges crossing, does. */
export function ringsOverlap(a,b){
 const tol=1e-3,next=(r,i)=>r[(i+1)%r.length];
 if(a.some(p=>pointInRing(p,b)&&b.every((q,j)=>distToSegment(p,q,next(b,j))>tol)))return true;
 if(b.some(p=>pointInRing(p,a)&&a.every((q,j)=>distToSegment(p,q,next(a,j))>tol)))return true;
 for(let i=0;i<a.length;i++)for(let j=0;j<b.length;j++)if(crossesProperly(a[i],next(a,i),b[j],next(b,j),tol))return true;
 return false;
}

/** In plan order, leave the later plot open when two footprints conflict. */
export function keepSeparateBuildings(buildings, overlaps){
 if(buildings.length<2)return buildings;
 const boxes=buildings.map(building=>bbox(building.ring));
 const bounds={...boxes[0]};
 for(const box of boxes){
  bounds.x0=Math.min(bounds.x0,box.x0);bounds.y0=Math.min(bounds.y0,box.y0);
  bounds.x1=Math.max(bounds.x1,box.x1);bounds.y1=Math.max(bounds.y1,box.y1);
 }
 const grid=new UniformGrid(32,bounds),kept=[];
 for(const [index,building] of buildings.entries()){
  const box=boxes[index];
  let conflict=false;
  for(const other of grid.query(box)){
   if(boxesOverlap(box,boxes[other])&&overlaps(building.ring,buildings[other].ring)){
    conflict=true;
    break;
   }
  }
  if(!conflict){
   kept.push(building);
   grid.insert(index,box);
  }
 }
 return kept;
}

/* A plot's front edge turned off its street by more than 5 degrees is cut on the slant. */
const SLANT_COS=Det.cos(5*Math.PI/180);

// Leave a court open to the rear between two wings. Start from a real
// back wall, so the recess never cuts a party wall or the street front.
function rearCourt(ring,middle,v,want){
 let edge=-1,best=0;
 for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length];
  const score=Math.min(dot(sub(a,middle),v),dot(sub(b,middle),v))*dist(a,b);
  if(score>best){best=score;edge=k;}
 }
 if(edge<0)return null;
 const a=ring[edge],b=ring[(edge+1)%ring.length],length=dist(a,b);
 if(length<7)return null;
 // The open part is a trapezium within the triangle to the centroid.
 const fraction=Math.min(.58,want/area([a,b,middle])/.84);
 if(fraction*length<2)return null;
 const p=lerp(a,b,(1-fraction)/2),q=lerp(b,a,(1-fraction)/2);
 const wing=ring.slice();
 wing.splice(edge+1,0,p,lerp(p,middle,.6),lerp(q,middle,.6),q);
 return wing;
}

// Roof planes are rectangles, even when the party walls taper. Trim
// each range to the room common to all its sections. On a closed court
// reserve the full span of the opening between the two side roofs.
function rowRoofs(ring,hole,middle,u,v){
 const ranges=[];
 const span=(path,axis)=>{
  let lo=Infinity,hi=-Infinity;
  for(const p of path){
   const d=dot(p,axis)-dot(middle,axis);
   lo=Math.min(lo,d);hi=Math.max(hi,d);
  }
  return [lo,hi];
 };
 const [near,far]=span(ring,v);
 function range(start,end,left=-Infinity,right=Infinity){
  if(end-start<1.4)return;
  const across=roomFor(ring,middle,u,v,start,end,0);
  if(!across)return;
  const lo=Math.max(left,across[0]),hi=Math.min(right,across[1]);
  if(hi-lo<1.4)return;
  const x=(lo+hi)/2,y=(start+end)/2;
  ranges.push({cx:middle[0]+x*u[0]+y*v[0],cy:middle[1]+x*u[1]+y*v[1],w:hi-lo,d:end-start});
 }
 if(hole){
  const [a,b]=span(hole,v),[x,y]=span(hole,u);
  range(near,a);range(b,far);
  range(a,b,-Infinity,x);range(a,b,y);
 }else if(far-near>15){
  range(near,0);range(0,far);
 }else range(near,far);
 // A triangular end plot can have no ridge spanning its entire depth.
 if(!ranges.length&&!hole)range(near*.68,far*.68);
 return ranges;
}

/* A row is built from the street inward. Keep the actual party walls,
   even on trapezoidal plots. A rear wing can close on itself round an
   open court. Its hole counts against the quota just as a yard does. */
function rowHouse(lot,rng,options){
 const front=lot.frontage,u=front?.dir||lot.rowAxis,c=centroid(lot.ring);
 const v=[-u[1],u[0]];
 if(front&&dot(sub(c,front.mid),v)<0){v[0]*=-1;v[1]*=-1;}
 let from=Infinity,to=-Infinity;
 for(const p of lot.ring){
  const depth=dot(p,v);
  from=Math.min(from,depth);to=Math.max(to,depth);
 }
 const depth=to-from,width=lot.area/depth;
 if(depth<2.5||width<2.5)return null;
 const rich=['estate','manor','gentry','civic','guild'].includes(lot.ward);
 const regular=convex(lot.ring),room=regular&&lot.area>=110&&width>6&&depth>7;
 const court=options.forms&&room&&(rich||options.medina&&rng()<.65);
 const wings=!court&&room&&width>11&&depth<width*1.5&&rng()<.45&&lot.ward!=='suburb';
 // Deep plots can fit a second, separately roofed house across a
 // service yard. Keep single-owner burgages clear for coaching inns.
 const back=options.backhouses&&room&&!court&&!wings&&depth>21&&lot.builtShare>.58&&lot.builtShare<.88;
 const yard=1-lot.builtShare;
 const hollow=court?Math.min(.29,yard*.85):0;
 const recess=back?2/depth:wings?Math.min(.08,yard*.42):0;
 // Detached suburban houses leave garden on all four sides.
 const inset=lot.ward==='suburb'?.8:.997;
 const share=Math.min(.999,lot.builtShare/(1-hollow)/(inset*inset)+recess);
 let ring=lot.ring;
 // Solve depth against area, not the bounding rectangle. Most street
 // plots are nearly rectangular and converge on the first cut.
 let a=0,b=1,lo=from,hi=to;
 for(let pass=0;pass<3;pass++){
  const d=lo+(hi-lo)*(share-a)/(b-a);
  const slice=clipByLine(lot.ring,{p:[d*v[0],d*v[1]],n:v})[1];
  if(!slice)return null;
  if(!regular&&slice.filter(p=>Math.abs(dot(p,v)-d)<1e-7).length>2)return null;
  ring=slice;
  const fraction=area(slice)/lot.area;
  if(Math.abs(fraction-share)<.006)break;
  if(fraction<share){lo=d;a=fraction;}else{hi=d;b=fraction;}
 }
 const middle=centroid(ring);
 if(!pointInRing(middle,ring))return null;
 // Pull party walls a few centimetres apart before the Float32 pack.
 const scale=k=>ring.map(p=>lerp(middle,p,k));
 if(!convex(ring)&&!fitsWithin(scale(inset),lot.ring))return null;
 const hole=court?scale(Math.sqrt(hollow)):null;
 ring=scale(inset);
 const wing=wings&&rearCourt(ring,middle,v,lot.area*recess);
 // A tiny clipped corner or a pencil-thin strip reads as a shard
 // in settlement outlines. Fit a conventional range on those plots.
 if(!options.backhouses&&aspect(ring)>3.25)return null;
 if(wing&&(options.backhouses||aspect(wing)<=3.25))ring=wing;
 const angle=Det.atan2(u[1],u[0]);
 if(back){
  const mid=dot(middle,v);
  const face=clipByLine(ring,{p:v.map(x=>x*(mid+1)),n:v})[1];
  const rear=clipByLine(ring,{p:v.map(x=>x*(mid+3)),n:v})[0];
  if(face&&rear&&area(rear)>=25){
   const house=(ring,frontage)=>({ring,ranges:rowRoofs(ring,null,centroid(ring),u,v),angle,
    roof:'gable',form:'rect',ward:lot.ward,lot:lot.id,area:area(ring),frontage});
   return [house(face,!!front),house(rear,false)];
  }
 }
 const ranges=rowRoofs(ring,hole,middle,u,v);
 const roof=court&&options.flatCourtyard?'flat':rich?'hip':'gable';
 return {ring,...(hole?{hole}:{}),ranges,angle,roof,form:court?'courtyard':ring===wing?'U':'rect',ward:lot.ward,
  lot:lot.id,area:area(ring)-(hole?area(hole):0),frontage:!!front};
}

// Optional lane F distributions are independent of the plot RNG.
function localForm(weights,rng,fallback){
 if(!weights)return fallback;
 let pick=rng();
 for(const [name,weight] of Object.entries(weights))if((pick-=weight)<0)return name;
 return fallback;
}

// Keep the usual plot, purpose, street bearing and front line. Cut the
// tradition's outline and matching roof planes inside that plot. The choices
// stay local, so work in another ward cannot reroll them.
function traditionalHouse(lot,streams,culture,fit,origin,u,v,coverage,form,roof){
 const draw=(key)=>streams.streamFor(key,lot.id);
 const materials=Object.keys(culture.materials).map(k=>k.slice(5)).filter(k=>k!=='turf');
 const material=roof==='turf'?'turf':materials[Math.floor(draw('roof.material')()*materials.length)];
 let width=fit.hi-fit.lo,depth=fit.depth;
 const scale=Math.min(.99,Math.sqrt(lot.area*coverage/(width*depth)));
 width*=scale;depth*=scale;
 if(form==='long'){
  if(width>depth)depth=Math.min(depth,width/2.1);
  else width=Math.min(width,depth/2.1);
 }else if(form==='rect'){
  width=Math.min(width,depth*1.7);depth=Math.min(depth,width*1.7);
 }else if(form==='round-hut')width=depth=Math.min(width,depth);
 const mid=(fit.lo+fit.hi)/2;
 for(const k of [1,.9,.8,.7,.6]){
  const w=width*k,d=depth*k;
  if(Math.min(w,d)<1.6)break;
  const setback=fit.base+fit.depth*(1-k)/2+d/2;
  const cx=origin[0]+u[0]*mid+v[0]*setback,cy=origin[1]+u[1]*mid+v[1]*setback;
  const point=(x,y)=>[cx+x*u[0]+y*v[0],cy+x*u[1]+y*v[1]];
  const range=(x,y,w,d)=>{const [cx,cy]=point(x,y);return {cx,cy,w,d};};
  let ring=rectRing(cx,cy,w,d,u,v),hole,ranges=[{cx,cy,w,d}];
  if(!fitsWithin(ring,lot.ring))continue;
  if(form==='court'){
   const t=Math.min(w,d)*.29;
   hole=rectRing(cx,cy,w-2*t,d-2*t,u,v);
   ranges=[range(0,(t-d)/2,w,t),range(0,(d-t)/2,w,t),
    range((t-w)/2,0,t,d-2*t),range((w-t)/2,0,t,d-2*t)];
  }else if(form==='wing'){
   ring=[point(-w/2,-d/2),point(w/2,-d/2),point(w/2,.08*d),
    point(.04*w,.08*d),point(.04*w,d/2),point(-w/2,d/2)];
   ranges=[range(0,-.21*d,w,.58*d),range(-.23*w,.29*d,.54*w,.42*d)];
  }else if(form==='warped'){
   // Alternate recessed eaves and offset corners. The whole fan remains
   // inside the fitted rectangle, so its edges cannot cross a party wall.
   const jitter=draw('form.warp');
   ring=Array.from({length:8},(_,i)=>{
    const a=i*Math.PI/4;
    const r=i%2?.57+.125*jitter():.36+.12*jitter();
    return point(w*Det.cos(a)*r,d*Det.sin(a)*r);
   });
  }else if(form==='round-hut'){
   ring=Array.from({length:16},(_,i)=>point(w/2*Det.cos(i*Math.PI/8),d/2*Det.sin(i*Math.PI/8)));
  }
  return {ring,...(hole?{hole}:{}),ranges,roof,material,form,ward:lot.ward,lot:lot.id,
   angle:Det.atan2(u[1],u[0]),area:area(ring)-(hole?area(hole):0),frontage:!!lot.frontage};
 }
 return null;
}

export function buildingsFor(lots,streams,options={}){
 const out=[];
 const table=options.wards||WARDS;
 const urban=!options.backhouses&&lots.some(lot=>lot.builtShare);
 // The coordinate hash can coincide for plots opposite one another
 // across the origin. Resolve before fitting, or a house can end up
 // pointing at the other side of town on the encoded sheet.
 if(urban||options.backhouses){
  const seen=new Set();
  for(const lot of lots){
   while(seen.has(lot.id))lot.id=(lot.id+1)>>>0;
   seen.add(lot.id);
  }
 }
 // Stratify the draws in each ward. Independent coin flips leave some
 // small quarters without the rarer forms. Ranking the lot's own draw
 // keeps the distribution even without depending on traversal order.
 const choices=(key,weights,fallback)=>{
  const draws=lots.filter(lot=>!lot.church).map(lot=>[lot,streams.streamFor(key,lot.id)()]);
  draws.sort(([a,x],[b,y])=>x-y||a.id-b.id);
  return new Map(draws.map(([lot],i)=>[lot,localForm(weights,()=>(i+.5)/draws.length,fallback)]));
 };
 const forms=options.culture&&choices('form.local',options.culture.forms.footprints,'rect');
 const roofs=options.culture&&choices('roof.local',options.culture.forms.roofs,'gable');
 const frontLines=new Map();
 for(const lot of lots){
  if(lot.church){
   const church=churchFor(lot,(options.churchLength||30)*(lot.church.principal?1:.62));
   if(church)out.push({ring:church.ring,ranges:church.ranges,roof:church.roof,ward:lot.ward,lot:lot.id,angle:church.angle,area:area(church.ring),frontage:false,church:true});
   continue;
  }
  const ward=lot.burgage?BURGAGE:table[lot.ward]||table.residential;
  if(!ward.coverage||!ward.forms||!ward.forms.length)continue;
  const rng=streams.streamFor('building.fit',lot.id);
  if(lot.builtShare&&!options.culture){
   const row=rowHouse(lot,rng,options);
   if(row){if(Array.isArray(row))out.push(...row);else out.push(row);continue;}
  }
  const front=lot.frontage;
  let u,v,origin,fit,forward=0;
  const maxDepth=Math.sqrt(lot.area)*2.4;
  if(front){
   const c=centroid(lot.ring);
   const key=front.street.edge;
   let setback=frontLines.get(key);
   if(setback===undefined){
    setback=ward.setback;
    frontLines.set(key,setback);
   }
   const jitter=ward.align?(rng()*2-1)*(ward.jitter||0):(rng()*2-1)*(ward.jitter||0)+ward.jitter*.5;
   // A town house on a narrow street plot stands on the building line, at the street's
   // edge with its neighbours, half a metre back at most: set back a metre and a half
   // and more, each by its own jitter, the houses of a hill town's curving outer streets
   // stood off them in a ragged line (72% within 3 m of a street). It is fitted where its
   // ward sets it and then moved forward (below), so its shape is the one it had.
   if(!ward.detached&&(ward.strategy==='comb'||ward.terrace&&ward.width)&&dist(front.a,front.b)<=18)forward=Math.max(0,setback+jitter-.5);
   // Square to the street itself, not to the plot's front edge: a plot cut on the slant
   // at a block's corner (its edge turned more than 5 degrees off the street) turned its
   // house off the street with it. Where the plot is too skewed to hold a house square
   // to the street, it keeps to its own front edge.
   const frame=fu=>{
    const fv0=[-fu[1],fu[0]],fv=dot(sub(c,front.mid),fv0)<0?[-fv0[0],-fv0[1]]:fv0;
    const o=[front.mid[0]+fv[0]*(setback+jitter),front.mid[1]+fv[1]*(setback+jitter)];
    return {u:fu,v:fv,origin:o,fit:fitRectangle(lot.ring,o,fu,fv,maxDepth)};
   };
   let f=front.tangent&&Math.abs(dot(front.tangent,front.dir))<SLANT_COS?frame(front.tangent):null;
   if(!f?.fit||f.fit.hi-f.fit.lo<2.5||f.fit.depth<2.5)f=frame(front.dir);
   ({u,v,origin,fit}=f);
  }else{
   const box=orientedBox(lot.ring);
   u=box.axis;v=[-u[1],u[0]];
   origin=[box.centre[0]-u[0]*box.long/2,box.centre[1]-u[1]*box.long/2];
   origin=[box.centre[0]-v[0]*box.short/2,box.centre[1]-v[1]*box.short/2];
   fit=fitRectangle(lot.ring,origin,u,v,maxDepth);
  }
  if(!fit)continue;
  let w=fit.hi-fit.lo,d=fit.depth;
  if(w<2.5||d<2.5)continue;
  if(options.culture){
   const coverage=lot.builtShare||Math.min(.95,ward.coverage*(1+.5*(lot.core||0)));
   const house=traditionalHouse(lot,streams,options.culture,fit,origin,u,v,coverage,forms.get(lot),roofs.get(lot));
   if(house){out.push(house);continue;}
  }
  // shrink to the ward's coverage, pinning the front edge so the yard goes behind
  // In the core a house takes more of its plot: rear ranges and back buildings fill the
  // yard (cartovox-settlement-lots.js sets `core`).
  const core=lot.core||0;
  const want=lot.area*Math.min(.95,ward.coverage*(1+.5*core));
  const have=w*d;
  // A house on a street plot of a town is built across the whole of its frontage, wall
  // to wall with its neighbours, and only as deep as a range of rooms: the yard, the
  // workshop and the garden lie behind it. Shrinking both sides to the ward's coverage
  // instead left narrow plots with narrower houses, a street of free-standing slivers.
  // Detached quarters keep a little side yard; the ward's coverage is met in depth.
  // A burgage's house is a row house too, across its narrow frontage.
  const row=front&&(ward.strategy==='comb'||ward.terrace&&ward.width)&&w<=18&&!ward.detached;
  // A cottage or a farmhouse stands detached in its plot, broadside to the lane, a range
  // of rooms deep, with its garden or its croft round it: shrunk evenly to the ward's
  // coverage it was a narrow house running back from the lane down a long croft.
  const detached=front&&ward.detached||ward.strategy==='strips'&&!row;
  if(detached){
   const depth=Math.min(d,6.5+rng()*2.5),width=Math.min(w*.78,Math.max(depth*1.2,want/depth));
   fit.lo+=(w-width)*(.5+(rng()-.5)*.5);fit.hi=fit.lo+width;w=width;d=depth;
  }else if(row){
   const side=(ward.terrace||ward.align===false?0:Math.min(w*.14,1.4)*(.6+rng()*.8))*(1-core);
   const nw=Math.max(2.5,w-side*2),depth=Math.max(Math.min(d,7),Math.min(d,17+9*core,Math.max(7,want/nw)));
   fit.lo+=(w-nw)/2;fit.hi-=(w-nw)/2;w=nw;d=depth;
  }else if(have>want){
   const k=Math.sqrt(want/have);
   const nw=Math.max(2.5,w*k),nd=Math.max(2.5,d*k);
   fit.lo+=(w-nw)/2;fit.hi-=(w-nw)/2;w=nw;d=nd;
  }
  // Cap the proportion. A narrow street frontage running deep is the correct burgage
  // form, but past about 3:1 a dwelling stops reading as one and becomes a wall.
  // A terraced row in the core runs deeper: front and back ranges on a narrow burgage plot.
  const CAP=options.maxAspect??(3.2+(row?Math.max(0,core-.5)*2.4:0)),span=fit.hi-fit.lo;
  if(d>w*CAP){
   const widened=Math.min(span,d/CAP);
   if(widened>w){const grow=widened-w;fit.lo-=grow/2;fit.hi+=grow/2;w=widened;}
   d=Math.min(d,w*CAP);
  }else if(w>d*CAP){
   const trimmed=d*CAP;
   fit.lo+=(w-trimmed)/2;fit.hi-=(w-trimmed)/2;w=trimmed;
  }
  const centreOf=()=>{const cu=(fit.lo+fit.hi)/2,cv=fit.base+d/2;return [origin[0]+u[0]*cu+v[0]*cv,origin[1]+u[1]*cu+v[1]*cv];};
  let [cx,cy]=centreOf();
  let form=pick(streams.streamFor('lot.form',lot.id),ward.forms);
  if(options.forms){
   const rich=['estate','gentry','manor'].includes(lot.ward);
   const courtyard=(rich||(options.medina&&['residential','townhouse','craft'].includes(lot.ward)))&&w>=6&&d>=6&&rng()<.7;
   if(courtyard)form='courtyard';
   else if(lot.ward==='warehouse'||lot.ward==='industry')form='long';
   else if(['slum','toft','farm','suburb'].includes(lot.ward))form='rect';
  }
  if(form==='stall')continue;
  if(options.look?.footprints&&!ward.family){
   const local=localForm(options.look.footprints,streams.streamFor('form.local',lot.id),form);
   if(['rect','L','T','U','long'].includes(local))form=local;
  }
  let built=compose(form,cx,cy,w,d,u,v,rng,ward.family);
  // A footprint the lot cannot hold stands on the neighbour's plot, so it is narrowed
  // to the room the lot actually has. One that already fits is left exactly as it was.
  if(!fitsWithin(built.ring,lot.ring)){
   const room=roomFor(lot.ring,origin,u,v,fit.base,fit.base+d,(fit.lo+fit.hi)/2);
   if(!room)continue;
   fit.lo=Math.max(fit.lo,room[0]);fit.hi=Math.min(fit.hi,room[1]);w=fit.hi-fit.lo;
   if(w<2.5)continue;
   d=Math.min(d,w*CAP);
   [cx,cy]=centreOf();
   built=compose(form,cx,cy,w,d,u,v,rng,ward.family);
  }
  if(!built.ring||built.ring.length<3)continue;
  if(forward>0){
   const step=[-v[0]*forward,-v[1]*forward],moved=built.ring.map(p=>add(p,step));
   if(fitsWithin(moved,lot.ring)){
    built={...built,ring:moved,hole:built.hole?.map(p=>add(p,step)),ranges:built.ranges.map(r=>({...r,cx:r.cx+step[0],cy:r.cy+step[1]}))};
    fit.base-=forward;
   }
  }
  // A terraced house is built to its plot's own side lines, not to a square inside them:
  // its party walls are its neighbours'. Fitted as the largest square box, a plot cut on
  // the slant at a block's corner or on a bending street kept a wedge of open ground at
  // each side, and half an old town's frontage stood open. The footprint is the plot's
  // strip between the building line and the back of the house; the roof keeps the box.
  if(row&&ward.terrace&&built.ranges.length===1&&convex(lot.ring)){
   const at=s=>[origin[0]+v[0]*s,origin[1]+v[1]*s];
   const back=clipByLine(lot.ring,{p:at(fit.base+d),n:[-v[0],-v[1]]})[0];
   const strip=back&&clipByLine(back,{p:at(fit.base),n:v})[0];
   const ring=strip&&tidy(strip);
   // Not where the strip would be a wedge with a stub of a side, drawn as a sliver: the
   // box reads better there.
   if(ring&&area(ring)>=area(built.ring)*.98&&aspect(ring)<=Math.max(3.3,aspect(built.ring)))built={...built,ring};
  }
  // A shed of a few square metres left in the corner of a plot is not a building a town
  // map shows: it read as litter at the inner corners of every block.
  if(area(built.ring)<(front?9:4))continue;
  // A millimetre-scale gap at the party walls of a terrace: opt-in forms (courtyards,
  // wings) can leave a sliver where two neighbours' strips meet, and a town's buildings
  // must not overlap even by a finger's width. The change is invisible at map scale.
  if(options.forms||urban){
   const c=centroid(built.ring),k=.997;
   built={...built,ring:built.ring.map(p=>[c[0]+(p[0]-c[0])*k,c[1]+(p[1]-c[1])*k]),
    hole:built.hole?.map(p=>[c[0]+(p[0]-c[0])*k,c[1]+(p[1]-c[1])*k])};
  }
  const ringArea=area(built.ring)-(built.hole?area(built.hole):0);
  out.push({
   ring:built.ring,...(built.hole?{hole:built.hole}:{}),ranges:built.ranges,
   roof:built.form==='courtyard'&&options.flatCourtyard?'flat':ward.family?.[1]||
    (options.look?.roofs?localForm(options.look.roofs,streams.streamFor('roof.local',lot.id),built.form):built.form),
   form:built.form,ward:lot.ward,lot:lot.id,
   angle:Det.atan2(u[1],u[0]),area:ringArea,
   frontage:!!front,
  });
 }
 // An opt-in form can touch a neighbour's party wall, but its interior must not stand
 // on another building. Drop the later of a clashing pair; the lot stays open.
 if(options.forms||urban){
  return keepSeparateBuildings(out,ringsOverlap);
 }
 return out;
}
