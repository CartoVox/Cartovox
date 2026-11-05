/* SPDX-License-Identifier: MIT
 * CartoVox city spatial index (Delta V15): per-district, per-class boxes in one flat
 * packed grid, for drawing a tile and for picking a feature under the pointer.
 * Built once when a chunk is loaded; nothing here allocates per query but the result.
 */
import {CLASS_ORDER} from './cartovox-city-doc.js';

const CELL_M=64;

/** Boxes (frame metres) of every feature of one class: Float32Array of x0, y0, x1, y1. */
function featureBoxes(chunk,cls){
 const t=chunk[cls],n=t.count,boxes=new Float32Array(n*4),[ox,oy]=chunk.origin;
 for(let i=0;i<n;i++){
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  const a=t.offsets?t.offsets[i]:i,b=t.offsets?t.offsets[i+1]:i+1;
  for(let v=a;v<b;v++){
   const x=t.coords[2*v],y=t.coords[2*v+1];
   if(x<x0)x0=x;if(y<y0)y0=y;if(x>x1)x1=x;if(y>y1)y1=y;
  }
  // A street is a line: its box grows by half its width.
  const pad=cls==='streets'?t.width[i]/2:cls==='props'?(t.size[i]||1)/2:0;
  boxes[4*i]=x0+ox-pad;boxes[4*i+1]=y0+oy-pad;boxes[4*i+2]=x1+ox+pad;boxes[4*i+3]=y1+oy+pad;
 }
 return boxes;
}

/** A packed grid over one class: cell start offsets and the features in each cell. */
function packGrid(boxes,n){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(let i=0;i<n;i++){x0=Math.min(x0,boxes[4*i]);y0=Math.min(y0,boxes[4*i+1]);x1=Math.max(x1,boxes[4*i+2]);y1=Math.max(y1,boxes[4*i+3]);}
 if(!n){x0=y0=0;x1=y1=1;}
 const cols=Math.max(1,Math.ceil((x1-x0)/CELL_M)),rows=Math.max(1,Math.ceil((y1-y0)/CELL_M));
 const cellOf=(v,lo,size)=>Math.max(0,Math.min(size-1,Math.floor((v-lo)/CELL_M)));
 const counts=new Uint32Array(cols*rows+1);
 const cellsOf=(i,visit)=>{
  const c0=cellOf(boxes[4*i],x0,cols),c1=cellOf(boxes[4*i+2],x0,cols),r0=cellOf(boxes[4*i+1],y0,rows),r1=cellOf(boxes[4*i+3],y0,rows);
  for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)visit(r*cols+c);
 };
 // Count, then place: a counting sort into one array.
 for(let i=0;i<n;i++)cellsOf(i,cell=>{counts[cell+1]++;});
 for(let k=1;k<=cols*rows;k++)counts[k]+=counts[k-1];
 const items=new Uint32Array(counts[cols*rows]),fill=counts.slice();
 for(let i=0;i<n;i++)cellsOf(i,cell=>{items[fill[cell]++]=i;});
 return {x0,y0,cols,rows,start:counts,items};
}

/** The index for one decoded chunk. */
export function indexChunk(chunk){
 const classes={};
 for(const cls of CLASS_ORDER){
  const n=chunk[cls].count,boxes=featureBoxes(chunk,cls);
  classes[cls]={boxes,grid:packGrid(boxes,n),stamp:new Uint32Array(n),mark:0};
 }
 return {chunk,classes};
}

/** Features of `cls` whose boxes meet [x0, y0, x1, y1], in feature order. */
export function query(view,cls,x0,y0,x1,y1){
 const c=view.classes[cls],g=c.grid,out=[];
 if(!c.boxes.length)return new Uint32Array(0);
 c.mark=(c.mark+1)>>>0;
 if(c.mark===0){c.stamp.fill(0);c.mark=1;}
 const col=v=>Math.max(0,Math.min(g.cols-1,Math.floor((v-g.x0)/CELL_M))),row=v=>Math.max(0,Math.min(g.rows-1,Math.floor((v-g.y0)/CELL_M)));
 const c0=col(x0),c1=col(x1),r0=row(y0),r1=row(y1),b=c.boxes;
 for(let r=r0;r<=r1;r++)for(let k=c0;k<=c1;k++){
  const cell=r*g.cols+k;
  for(let j=g.start[cell];j<g.start[cell+1];j++){
   const i=g.items[j];
   if(c.stamp[i]===c.mark)continue;
   c.stamp[i]=c.mark;
   if(b[4*i]<=x1&&b[4*i+2]>=x0&&b[4*i+1]<=y1&&b[4*i+3]>=y0)out.push(i);
  }
 }
 out.sort((p,q)=>p-q);
 return Uint32Array.from(out);
}

function inRing(px,py,t,i,ox,oy){
 let inside=false;
 const a=t.offsets[i],b=t.offsets[i+1];
 for(let v=a,w=b-1;v<b;w=v++){
  const xi=t.coords[2*v]+ox,yi=t.coords[2*v+1]+oy,xj=t.coords[2*w]+ox,yj=t.coords[2*w+1]+oy;
  if((yi>py)!==(yj>py)&&px<(xj-xi)*(py-yi)/(yj-yi)+xi)inside=!inside;
 }
 return inside;
}
function nearLine(px,py,t,i,ox,oy,reach){
 for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
  const ax=t.coords[2*v]+ox,ay=t.coords[2*v+1]+oy,bx=t.coords[2*v+2]+ox,by=t.coords[2*v+3]+oy;
  const dx=bx-ax,dy=by-ay,u=Math.max(0,Math.min(1,((px-ax)*dx+(py-ay)*dy)/(dx*dx+dy*dy||1)));
  if(Math.hypot(px-ax-u*dx,py-ay-u*dy)<=reach)return true;
 }
 return false;
}

/** The topmost feature at p: a building, then a street within `reach`, then a lot, then a block. */
export function pick(view,p,reach=2){
 const chunk=view.chunk,[ox,oy]=chunk.origin;
 for(const cls of ['buildings','streets','lots','blocks']){
  const t=chunk[cls],hits=query(view,cls,p[0]-reach,p[1]-reach,p[0]+reach,p[1]+reach);
  for(let k=hits.length-1;k>=0;k--){
   const i=hits[k];
   const hit=cls==='streets'?nearLine(p[0],p[1],t,i,ox,oy,reach+t.width[i]/2):inRing(p[0],p[1],t,i,ox,oy);
   if(hit)return {cls,index:i,serial:t.serial[i]};
  }
 }
 return null;
}
