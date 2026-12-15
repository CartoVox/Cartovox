/* SPDX-License-Identifier: MIT
 * The city pen works once in frame metres, before canvas, SVG or PDF.
 * Never seed a stroke by its position in the list of visible features.
 */
import './cartovox-look.js';
import engraved from './looks/engraved.json' with {type:'json'};
import oldMap from './looks/old-map.json' with {type:'json'};
import wash from './looks/ink-and-wash.json' with {type:'json'};
import {hash32} from './cartovox-city-art-styles.js';

// The style's flat ink is a colour. Pen settings live on the source look.
const pens=new Map([engraved,oldMap,wash].map(look=>[look.id,look.ink]));
export function inkFor(style){
 return pens.get(globalThis.CartoVoxLook.parseKey(style).look);
}

// Read an entire feature even if the current tile shows only its middle.
function eachPath(source,visit){
 const [ox,oy]=source.chunk?.origin||source.origin||[0,0];
 if(source.chunk){
  const t=source.chunk[source.cls];
  for(const i of source.items){
   const path=[];
   for(let k=t.offsets[i];k<t.offsets[i+1];k++)path.push([ox+t.coords[2*k],oy+t.coords[2*k+1]]);
   visit(path,t.serial[i]);
  }
 }else if(source.rings){
  for(const ring of source.rings){
   if(!ring.length)continue;
   const path=ring.map(([x,y])=>[ox+x,oy+y]);
   visit(path,hash32(path[0][0]*1000,path[0][1]*1000));
  }
 }else if(source.segments){
  const a=source.segments;
  for(let i=0;i<a.length;i+=4){
   visit([[ox+a[i],oy+a[i+1]],[ox+a[i+2],oy+a[i+3]]],hash32(a[i]*1000,a[i+1]*1000));
  }
 }
}

function wobble(path,serial,closed,mmPerM,amount){
 const out=[];
 for(let i=0;i<path.length;i++){
  const a=path[i],b=path[(i+1)%path.length];
  const dx=b[0]-a[0],dy=b[1]-a[1];
  const count=!closed&&i===path.length-1?1:Math.min(96,Math.ceil(Math.hypot(dx,dy)*mmPerM/1.8));
  const seed=hash32(serial,i);
  for(let j=0;j<count;j++){
   const h=j?hash32(seed,j):seed;
   const x=((h&65535)/32767.5-1)*amount/mmPerM,y=((h>>>16)/32767.5-1)*amount/mmPerM;
   out.push([a[0]+dx*j/count+x,a[1]+dy*j/count+y]);
  }
 }
 return out;
}

// Offset the two sides along the angle bisector. Bound the mitre at sharp turns.
function sides(path,closed,width,taper){
 const left=[],right=[],n=path.length;
 const normal=(a,b)=>{
  const x=b[0]-a[0],y=b[1]-a[1],d=Math.hypot(x,y)||1;
  return [-y/d,x/d];
 };
 let prev=closed?normal(path[n-1],path[0]):normal(path[0],path[1]);
 for(let i=0;i<n;i++){
  const [x,y]=path[i],next=closed||i<n-1?normal(path[i],path[(i+1)%n]):prev;
  const k=(taper?1-i/(n-1):1)*width/Math.max(.5,1+prev[0]*next[0]+prev[1]*next[1]);
  const dx=(prev[0]+next[0])*k,dy=(prev[1]+next[1])*k;
  left.push([x+dx,y+dy]);right.push([x-dx,y-dy]);
  prev=next;
 }
 return [left,right];
}

function lineOps(out,op,line,ink,mmPerM){
 const closed=op.kind==='polygons',rings=[];
 const taper=line==='taper',double=line==='double';
 eachPath(op.source,(path,serial)=>{
  if(path.length<2)return;
  const points=wobble(path,serial,closed,mmPerM,ink.wobble_mm||0);
  if(points.length<2)return;
  if(taper||double){
   const half=taper?op.width/2:ink.double_mm/(2*mmPerM);
   const [a,b]=sides(points,closed,half,taper);
   if(taper)rings.push(a.concat(b.reverse()));
   else rings.push(a,b);
  }else rings.push(points);
 });
 if(closed&&op.fill)out.push({...op,stroke:null});
 if(closed)for(const ring of rings)ring.push(ring[0]);
 const stroke={...op,kind:'lines',source:{rings},cap:closed?'round':op.cap,fill:null};
 if(double){stroke.width=ink.nib_mm/mmPerM;stroke.minPx=0;}
 if(taper){stroke.fill=op.stroke;stroke.stroke=null;stroke.kind='polygons';}
 out.push(stroke);
}

export function penOps(ops,ink,{mmPerM}){
 if(!ink?.wobble_mm||mmPerM<.8)return ops;
 const out=[];
 for(const op of ops){
  const cls=op.source?.cls;
  // The paving and both edges of a road share exactly the same centreline.
  const line=op.pen?.line||(cls==='streets'&&op.kind==='lines'?'wobble':
   cls==='buildings'&&op.stroke?ink.line:null);
  if(line)lineOps(out,op,line,ink,mmPerM);
  else out.push(op);
 }
 return out;
}
