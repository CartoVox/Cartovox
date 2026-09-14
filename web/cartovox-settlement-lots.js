/* SPDX-License-Identifier: MIT
 * CartoVox settlement lots: subdivide a block into plots that face a street.
 *
 * The rule that governs everything here: cuts perpendicular to a frontage make
 * neighbours; cuts parallel to a frontage make a front plot and a backland. Naive
 * longest-edge splitting loses frontage on the second cut, which is why so many
 * generated towns have buildings facing nothing.
 */
import {area, centroid, orientedBox, clipByLine, convexHull, dist, sub, add, unit, dot, lerp, cross} from './cartovox-settlement-geom.js';
import {vary, gauss, lotId} from './cartovox-settlement-rng.js';
import {WARDS} from './cartovox-settlement-blocks.js';

/** The longest run of consecutive street-facing edges, which a comb subdivision needs. */
function frontageChain(block){
 const n=block.ring.length;
 let best={start:0,count:0,length:0};
 for(let s=0;s<n;s++){
  let count=0,length=0;
  for(let k=0;k<n;k++){
   const i=(s+k)%n;
   const street=block.streets[i];
   if(!street||street.cls<=0)break;
   count++;length+=dist(block.ring[i],block.ring[(i+1)%n]);
  }
  if(length>best.length)best={start:s,count,length};
 }
 return best;
}

const pointAt=(ring,start,count,d)=>{
 let walked=0;
 for(let k=0;k<count;k++){
  const i=(start+k)%ring.length,a=ring[i],b=ring[(i+1)%ring.length],l=dist(a,b);
  if(walked+l>=d){
   const t=l<1e-9?0:(d-walked)/l;
   return {point:lerp(a,b,t),tangent:unit(sub(b,a)),edge:i};
  }
  walked+=l;
 }
 const i=(start+count-1)%ring.length;
 return {point:ring[(i+1)%ring.length],tangent:unit(sub(ring[(i+1)%ring.length],ring[i])),edge:i};
};

/**
 * Comb (burgage) subdivision: cut across the frontage at intervals.
 * The cut normal is the LOCAL frontage tangent, so plots fan out around a curve the
 * way real burgage plots do. Widths are re-tiled to the exact chain length, which is
 * what removes the runt lot that otherwise appears at the end of every block.
 */
function combSubdivide(block,params,rng){
 const chain=frontageChain(block);
 if(chain.count===0||chain.length<params.minWidth*2)return null;
 const plotWidth=Math.max(params.minWidth,Math.sqrt(params.lot)*.85);
 const widths=[];
 let used=0;
 while(chain.length-used>params.minWidth){
  let w=Math.max(params.minWidth,Math.min(params.maxWidth,vary(rng,plotWidth,params.sigma)));
  if(chain.length-used-w<params.minWidth)w=chain.length-used;
  widths.push(w);used+=w;
 }
 if(widths.length<1)return null;
 const total=widths.reduce((a,b)=>a+b,0),k=chain.length/total;
 for(let i=0;i<widths.length;i++)widths[i]*=k;

 let poly=block.ring.slice(),lots=[],acc=0;
 for(let i=0;i<widths.length-1;i++){
  acc+=widths[i];
  const at=pointAt(block.ring,chain.start,chain.count,acc);
  const line={p:at.point,n:[-at.tangent[0],-at.tangent[1]]};
  const [front,rest]=clipByLine(poly,line);
  if(!front||!rest||area(front)<params.minArea){poly=rest||poly;continue;}
  lots.push(front);poly=rest;
 }
 if(poly&&area(poly)>=params.minArea)lots.push(poly);
 return lots.length?lots:null;
}

/** Split across the oriented long axis. Used for planned wards and frontage-less pieces. */
function obbSubdivide(poly,params,rng,depth=0){
 const a=area(poly);
 const target=Math.max(params.minArea,vary(rng,params.lot,params.sigma));
 if(a<target*1.4||depth>=14)return [poly];
 const box=orientedBox(poly),c=centroid(poly);
 const axis=box.axis;
 const t=(rng()-.5)*box.long*.18;
 const line={p:[c[0]+axis[0]*t,c[1]+axis[1]*t],n:axis};
 const [p,q]=clipByLine(poly,line);
 if(!p||!q)return [poly];
 if(area(p)<params.minArea||area(q)<params.minArea)return [poly];
 return [...obbSubdivide(p,params,rng,depth+1),...obbSubdivide(q,params,rng,depth+1)];
}

/** Which edge of a lot faces the best street, and where its frontage line lies. */
function designateFrontage(lot,block){
 let best=null;
 for(let i=0;i<lot.length;i++){
  const a=lot[i],b=lot[(i+1)%lot.length];
  const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  // match against the block's street edges by proximity
  for(let k=0;k<block.ring.length;k++){
   const street=block.streets[k];
   if(!street)continue;
   const sa=block.ring[k],sb=block.ring[(k+1)%block.ring.length];
   const d=pointToSegment(mid,sa,sb);
   if(d>3.5)continue;
   const score=street.cls*1000-d+dist(a,b);
   if(!best||score>best.score)best={score,index:i,street,a,b};
  }
 }
 if(!best)return null;
 return {index:best.index,street:best.street,a:best.a,b:best.b,
         dir:unit(sub(best.b,best.a)),mid:[(best.a[0]+best.b[0])/2,(best.a[1]+best.b[1])/2]};
}

function pointToSegment(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],d=dx*dx+dy*dy;
 const t=d<1e-12?0:Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/d));
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/**
 * Subdivide one block. Falls back from comb to OBB, and re-runs with comb if too many
 * lots came out landlocked: a block full of buildings facing nothing is the failure
 * this whole design exists to avoid.
 */
export function subdivideBlock(block,streams,options={}){
 const table=options.wards||WARDS;
 const ward=table[block.ward]||table.residential;
 if(ward.open||!ward.lot)return [];
 const params={
  lot:ward.lot,sigma:ward.sigma,
  minArea:Math.max(18,ward.lot*.3),
  minWidth:Math.max(3.5,Math.sqrt(ward.lot)*.42),
  maxWidth:Math.sqrt(ward.lot)*2.2,
 };
 const rng=streams.streamFor('lot.split',block.id);
 let rings=null;
 if(ward.strategy==='comb')rings=combSubdivide(block,params,rng);
 if(!rings)rings=obbSubdivide(block.ring,params,rng);
 let lots=rings.filter(r=>r&&r.length>=3&&area(r)>=params.minArea).map((ring,k)=>({
  ring,block:block.id,ward:block.ward,
  id:lotId(block.id,centroid(ring)[0],centroid(ring)[1]),
  area:area(ring),index:k,
 }));
 for(const lot of lots)lot.frontage=designateFrontage(lot.ring,block);
 const landlocked=lots.filter(l=>!l.frontage).length;
 if(lots.length&&landlocked/lots.length>.15&&ward.strategy!=='comb'){
  const retry=combSubdivide(block,params,streams.streamFor('lot.split.retry',block.id));
  if(retry){
   const alt=retry.filter(r=>r&&r.length>=3&&area(r)>=params.minArea).map((ring,k)=>({
    ring,block:block.id,ward:block.ward,
    id:lotId(block.id,centroid(ring)[0],centroid(ring)[1]),area:area(ring),index:k,
   }));
   for(const lot of alt)lot.frontage=designateFrontage(lot.ring,block);
   if(alt.filter(l=>!l.frontage).length/Math.max(1,alt.length)<landlocked/lots.length)lots=alt;
  }
 }
 return lots;
}
