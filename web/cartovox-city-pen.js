/* SPDX-License-Identifier: MIT
 * The city pen works once in frame metres, before canvas, SVG or PDF.
 * Never seed a stroke by its position in the list of visible features.
 */
import './cartovox-look.js';
import {hash32} from './cartovox-city-art-styles.js';

// The style's flat ink is a colour. Pen settings live on the source look
// (web/looks/<id>.json "ink"), copied here because the desktop app's WebKit
// neither loads JSON modules nor delivers a module worker's first messages
// while a top-level await is pending. tests/test_city_pen.py holds the copy
// to the JSON.
export const PEN_INKS=new Map([
 ["engraved",{"line":"double","wobble_mm":0.065,"double_mm":0.54,"nib_mm":0.21,"spacing_mm":0.96}],
 ["old-map",{"line":"double","wobble_mm":0.115,"double_mm":0.68,"nib_mm":0.21,"spacing_mm":1.28}],
 ["ink-and-wash",{"line":"wobble","wobble_mm":0.17,"double_mm":0.55,"nib_mm":0.21,"spacing_mm":1.6}]
]);
const pens=PEN_INKS;
export function inkFor(style,mmPerM=1){
 // At town scale the spacing would swallow a whole roof.
 if(!style||mmPerM<.8)return;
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
  for(const [i,ring] of source.rings.entries()){
   if(!ring.length)continue;
   const path=ring.map(([x,y])=>[ox+x,oy+y]);
   visit(path,hash32(path[0][0]*1000,path[0][1]*1000),i);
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
   const half=taper?op.width/2:(ink.double_mm||.55)/(2*mmPerM);
   const [a,b]=sides(points,closed,half,taper);
   if(taper)rings.push(a.concat(b.reverse()));
   else rings.push(a,b);
  }else rings.push(points);
 });
 if(closed&&op.fill)out.push({...op,stroke:null});
 if(closed)for(const ring of rings)ring.push(ring[0]);
 const stroke={...op,kind:'lines',source:{rings},cap:closed?'round':op.cap,fill:null};
 if(double){stroke.width=(ink.nib_mm||.21)/mmPerM;stroke.minPx=0;}
 if(taper){stroke.fill=op.stroke;stroke.stroke=null;stroke.kind='polygons';}
 out.push(stroke);
}

// Scan each roof plane in its own downhill basis. Anchor the lattice to the
// frame origin and count a vertex only on the edge that rises from it.
function shade(op,ink,mmPerM,colour){
 const {hatch,stipple}=op.pen,marks=[];
 const step=Math.max(.35,stipple?.densityMm||hatch?.spacingMm||ink.spacing_mm||1)/mmPerM;
 const radius=(ink.nib_mm||.21)/2/mmPerM,angle=hatch?.angle||0;
 eachPath(op.source,(path,seed,i)=>{
  const [dx,dy]=hatch?.directions?.[i]||[Math.cos(angle),Math.sin(angle)];
  const uv=path.map(([x,y])=>[x*dx+y*dy,y*dx-x*dy]);
  let low=Infinity,high=-Infinity;
  for(const [,v] of uv){low=Math.min(low,v);high=Math.max(high,v);}
  for(let j=Math.ceil(low/step-.5);(j+.5)*step<high;j++){
   const v=(j+.5)*step,cuts=[];
   let a=uv.at(-1);
   for(const b of uv){
    if((a[1]>v)!==(b[1]>v))cuts.push(a[0]+(b[0]-a[0])*(v-a[1])/(b[1]-a[1]));
    a=b;
   }
   cuts.sort((a,b)=>a-b);
   for(let k=1;k<cuts.length;k+=2){
    const l=cuts[k-1]+radius,r=cuts[k]-radius;
    if(r<=l)continue;
    if(stipple){
     for(let n=Math.ceil(l/step);n*step<r;n++){
      const u=(n+hash32(seed,j,n)/4294967296)*step;
      if(u<=r)marks.push(u*dx-v*dy,u*dy+v*dx,radius);
     }
    }else marks.push(l*dx-v*dy,l*dy+v*dx,r*dx-v*dy,r*dy+v*dx);
   }
  }
 });
 const base={layer:op.layer,alpha:.55};
 return stipple?{...base,kind:'circles',fill:colour,source:{points:Float32Array.from(marks)}}:
  {...base,kind:'lines',stroke:colour,width:2*radius,source:{segments:Float32Array.from(marks)}};
}

// The ground pass already chose dry sites and the local fall line. Split
// each broad mark into finer cuts, denser where the terrain is steeper.
function slopes(op,field,ink,mmPerM){
 const grid=field.slopeGrid(),marks=[],step=(ink.spacing_mm||1)/mmPerM;
 eachPath(op.source,([[x,y],[u,v]])=>{
  const c=Math.floor(((x+u)/2-field.origin[0])/field.cellM);
  const r=Math.floor(((y+v)/2-field.origin[1])/field.cellM);
  const d=Math.hypot(u-x,v-y);
  if(!d||c<0||c>=field.cols||r<0||r>=field.rows)return;
  const n=Math.min(4,Math.floor(grid[r*field.cols+c]*10));
  for(let i=-n;i<=n;i++){
   const a=i*step/d,b=Math.abs(i)*.05,dx=a*(y-v)+b*(u-x),dy=a*(u-x)+b*(v-y);
   marks.push(x+dx,y+dy,u+dx-2*b*(u-x),v+dy-2*b*(v-y));
  }
 });
 return {...op,width:(ink.nib_mm||.21)/mmPerM,source:{segments:Float32Array.from(marks)}};
}

export function penOps(ops,ink,{mmPerM,field,colour='#34281d'}){
 if(!ink||!Object.keys(ink).length)return ops;
 const out=[];
 for(const op of ops){
  const cls=op.source?.cls,pen=op.pen;
  if(pen?.hatch?.by==='slope'){
   out.push(field?slopes(op,field,ink,mmPerM):op);
   continue;
  }
  // The paving and both edges of a road share exactly the same centreline.
  const line=pen?.line||(cls==='streets'&&op.kind==='lines'?'wobble':
   cls==='buildings'&&op.stroke?ink.line:null);
  if(line)lineOps(out,op,line,ink,mmPerM);
  else if(!pen?.hatch||op.fill||op.stroke)out.push(op);
  if(pen?.hatch||pen?.stipple)out.push(shade(op,ink,mmPerM,colour));
 }
 return out;
}
