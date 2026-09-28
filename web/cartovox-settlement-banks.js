/* SPDX-License-Identifier: MIT. River and coast banks at settlement scale (F-4e).

   The old sheet drew a river as a ribbon of constant width about a gentle
   sine, and a coast as a straight edge: the same offset either side of a line,
   whatever the river or the shore. Neither is how banks look from a town's
   walls. This draws them the way a survey would find them, from a water mask
   on a grid of a few metres over the sheet, traced along its edge:

   - A river's course is a sine-generated curve (the shape rivers actually
     bend in, Langbein and Leopold 1966) with the down-valley meander wavelength
     of about eleven channel widths, bent as tightly as its channel form asks
     for (the world's own confined, wandering, meandering, braided or
     anastomosing reach, each with its sinuosity), and never wider as a belt
     than the world's floodplain.
   - The channel is wider at each bend than between them, and deeper on the
     outside: the cut bank stands out and the point bar opposite pulls in.
     Banks are scalloped by erosion over a couple of channel widths. A braided
     reach is broad and ragged.
   - A coast is a shoreline with bays and headlands at the town's scale: rocky
     and indented where the land has relief, smooth arcs where it is low.

   Because the water is a mask and the bank is its traced edge, a tight bend
   whose banks would cross as offset lines simply closes up, as the land does.
   The positions stay the plan's own (the river through the town along its
   bearing, the shore at the same distance); only the banks' shape is new. */

const TAU=Math.PI*2,round=v=>Math.round(v*1000)/1000;
function random(seed){let a=(seed^0x2b1a4e7)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}

/* Sinuosity of each channel form, as the world's hydrology assigns them. */
export const FORM_SINUOSITY={confined:1.04,wandering:1.15,meandering:1.5,braided:1.1,anastomosing:1.28,unknown:1.15};
/* Down-valley meander wavelength in channel widths (Leopold and Wolman: 7-15, about 11). */
export const MEANDER_WIDTHS=11;

/* Bessel J0 by its series; ample for the range a meander uses. */
function besselJ0(x){let sum=0,term=1;for(let m=0;m<30;m++){if(m)term*=-(x*x/4)/(m*m);sum+=term;}return sum;}
/* The sine-generated curve's maximum angle for a sinuosity: J0(omega) = 1 / k. */
export function meanderAngle(k){if(!(k>1.0005))return 0;let lo=0,hi=2.4;for(let i=0;i<60;i++){const mid=(lo+hi)/2;if(1/besselJ0(mid)<k)lo=mid;else hi=mid;}return (lo+hi)/2;}

/* Smooth seeded noise along a line, about [-1, 1]. Knots are drawn as the line
   first reaches them, which the single pass along the reach makes reproducible. */
function noise1(rng,wavelength){const knots=new Map(),at=i=>{if(!knots.has(i))knots.set(i,rng()*2-1);return knots.get(i);};
 return s=>{const x=s/wavelength,i=Math.floor(x),t=x-i,u=t*t*(3-2*t);return at(i)*(1-u)+at(i+1)*u;};}
/* Smooth seeded 2-D value noise, about [-1, 1]. */
function noise2(rng,wavelength,cells){const size=cells+3,grid=Float64Array.from({length:size*size},()=>rng()*2-1);
 return (x,y)=>{const gx=x/wavelength,gy=y/wavelength,i=Math.floor(gx),j=Math.floor(gy),tx=gx-i,ty=gy-j,ux=tx*tx*(3-2*tx),uy=ty*ty*(3-2*ty);
  const g=(a,b)=>grid[((((b%size)+size)%size)*size)+(((a%size)+size)%size)];
  return (g(i,j)*(1-ux)+g(i+1,j)*ux)*(1-uy)+(g(i,j+1)*(1-ux)+g(i+1,j+1)*ux)*uy;};}

/* Marching squares at level 0 over a node grid; returns closed rings in grid units. */
function contours(F,W,H){
 const segs=new Map(),key=(x,y)=>`${Math.round(x*1e4)},${Math.round(y*1e4)}`;
 const edge=(ax,ay,bx,by)=>{const fa=F[ay*W+ax],fb=F[by*W+bx],t=fa/(fa-fb);return [ax+(bx-ax)*t,ay+(by-ay)*t];};
 const add=(a,b)=>{const k=key(...a);if(!segs.has(k))segs.set(k,[]);segs.get(k).push([a,b]);};
 for(let y=0;y<H-1;y++)for(let x=0;x<W-1;x++){
  const a=F[y*W+x]>0,b=F[y*W+x+1]>0,c=F[(y+1)*W+x+1]>0,d=F[(y+1)*W+x]>0,code=(a?8:0)|(b?4:0)|(c?2:0)|(d?1:0);
  if(!code||code===15)continue;
  const top=()=>edge(x,y,x+1,y),right=()=>edge(x+1,y,x+1,y+1),bottom=()=>edge(x,y+1,x+1,y+1),left=()=>edge(x,y,x,y+1);
  // Water kept on the left of each segment, so rings come out consistently wound.
  switch(code){
   case 1:add(left(),bottom());break;case 2:add(bottom(),right());break;case 3:add(left(),right());break;
   case 4:add(right(),top());break;case 6:add(bottom(),top());break;case 7:add(left(),top());break;
   case 8:add(top(),left());break;case 9:add(top(),bottom());break;case 11:add(top(),right());break;
   case 12:add(right(),left());break;case 13:add(right(),bottom());break;case 14:add(bottom(),left());break;
   case 5:case 10:{const centre=(F[y*W+x]+F[y*W+x+1]+F[(y+1)*W+x+1]+F[(y+1)*W+x])/4>0;
    if(code===5){if(centre){add(left(),top());add(right(),bottom());}else{add(left(),bottom());add(right(),top());}}
    else{if(centre){add(top(),right());add(bottom(),left());}else{add(top(),left());add(bottom(),right());}}break;}
  }
 }
 const rings=[];
 while(segs.size){
  const [k0,list]=segs.entries().next().value,[a,b]=list.pop();if(!list.length)segs.delete(k0);
  const ring=[a];let cur=b;
  for(let guard=0;guard<1e6;guard++){const k=key(...cur);if(k===k0){break;}ring.push(cur);const next=segs.get(k);if(!next)break;const [,to]=next.pop();if(!next.length)segs.delete(k);cur=to;}
  if(ring.length>=3)rings.push(ring);
 }
 return rings;
}
function ringArea(r){let s=0;for(let i=0,j=r.length-1;i<r.length;j=i++)s+=r[j][0]*r[i][1]-r[i][0]*r[j][1];return s/2;}
/* Ramer-Douglas-Peucker on a closed ring. */
function simplifyRing(ring,eps){
 const rdp=(pts)=>{if(pts.length<3)return pts;const a=pts[0],b=pts.at(-1),dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1;let best=-1,idx=0;
  for(let i=1;i<pts.length-1;i++){const d=Math.abs((pts[i][0]-a[0])*dy-(pts[i][1]-a[1])*dx)/len;if(d>best){best=d;idx=i;}}
  return best>eps?[...rdp(pts.slice(0,idx+1)).slice(0,-1),...rdp(pts.slice(idx))]:[a,b];};
 // Split at the point farthest from the first, so both halves are open chains.
 let far=0,fd=-1;for(let i=1;i<ring.length;i++){const d=Math.hypot(ring[i][0]-ring[0][0],ring[i][1]-ring[0][1]);if(d>fd){fd=d;far=i;}}
 const one=rdp(ring.slice(0,far+1)),two=rdp([...ring.slice(far),ring[0]]);
 return [...one.slice(0,-1),...two.slice(0,-1)];
}
/* The largest traced ring, mapped from grid units to sheet metres. */
function traced(F,W,H,toSheet,eps){
 const rings=contours(F,W,H);if(!rings.length)return null;
 const best=rings.reduce((a,b)=>Math.abs(ringArea(b))>Math.abs(ringArea(a))?b:a);
 return simplifyRing(best.map(([gx,gy])=>toSheet(gx,gy)),eps).map(p=>p.map(round));
}

/**
 * A river's bank polygon across the sheet. `width` is the bankfull channel
 * width in metres, `bearingDeg` its course (a compass bearing), `form` the
 * channel form, `floodplainM` the world's floodplain width (null if unknown).
 */
export function riverBanks({half,width,bearingDeg,form='unknown',floodplainM=null,seed=0}){
 const rng=random(seed^0x5ba4c3),braided=form==='braided';
 const w=width*(braided?1.6:1),k=FORM_SINUOSITY[form]||FORM_SINUOSITY.unknown;
 const lambda=Math.max(24,MEANDER_WIDTHS*width);
 // The sine-generated curve at this sinuosity, with its belt kept inside the
 // floodplain (and inside the sheet, so the town still has a river beside it).
 let omega=meanderAngle(k);
 const reach=half*1.42,beltLimit=Math.min(floodplainM??Infinity,half*.5);
 const belt=o=>{const M=lambda/Math.max(.05,besselJ0(o)),n=200;let y=0,lo=0,hi=0;for(let i=0;i<n;i++){y+=Math.sin(o*Math.sin(TAU*(i+.5)/n))*M/n;lo=Math.min(lo,y);hi=Math.max(hi,y);}return hi-lo;};
 while(omega>0.02&&belt(omega)+w>beltLimit)omega*=.92;
 const M=lambda/Math.max(.05,besselJ0(omega));
 // Bends differ: the angle swells and eases along the reach, and the phase is seeded.
 const swell=noise1(rng,M*1.7),phase=rng()*M,bankL=noise1(rng,Math.max(8,w*2)),bankR=noise1(rng,Math.max(8,w*2.3));
 const rough=braided?.22:.06;
 // The centreline, stepped finely along its own length, until it has run the reach.
 const step=Math.max(.5,Math.min(w/4,lambda/60)),line=[];
 let x=-reach,y=0,s=0;
 while(x<reach&&line.length<200000){const theta=omega*(1+.25*swell(s))*Math.sin(TAU*(s+phase)/M);line.push({x,y,theta,s});x+=Math.cos(theta)*step;y+=Math.sin(theta)*step;s+=step;}
 // The meander belt is centred on the valley axis, which runs through the town.
 const mid=(Math.min(...line.map(p=>p.y))+Math.max(...line.map(p=>p.y)))/2;for(const p of line)p.y-=mid;
 // Curvature, normalised to the reach's tightest bend.
 let cmax=1e-9;for(let i=1;i<line.length-1;i++){const c=(line[i+1].theta-line[i-1].theta)/(2*step);line[i].c=c;cmax=Math.max(cmax,Math.abs(c));}
 line[0].c=line[1]?.c||0;line.at(-1).c=line.at(-2)?.c||0;
 // The mask: signed metres inside the channel at each grid node.
 const margin=w*1.6+4,xs=line.map(p=>p.x),ys=line.map(p=>p.y);
 const x0=Math.min(...xs)-margin,x1=Math.max(...xs)+margin,y0=Math.min(...ys)-margin,y1=Math.max(...ys)+margin;
 const cell=Math.max(w/7,Math.sqrt((x1-x0)*(y1-y0)/1.2e6),.75);
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,F=new Float64Array(W*H).fill(-margin),D=new Float64Array(W*H).fill(Infinity);
 for(const p of line){
  const bend=Math.abs(p.c)/cmax,outer=p.c>0?1:-1;
  // Wider at the bend; the outer bank cut back, the inner bar built out.
  const left=w/2*(1+.18*bend+(outer<0?.22:-.1)*bend)*(1+rough*bankL(p.s));
  const right=w/2*(1+.18*bend+(outer>0?.22:-.1)*bend)*(1+rough*bankR(p.s));
  const R=Math.max(left,right)+2*cell,nx=-Math.sin(p.theta),ny=Math.cos(p.theta);
  for(let i=Math.max(0,Math.floor((p.x-R-x0)/cell));i<=Math.min(W-1,Math.ceil((p.x+R-x0)/cell));i++)
   for(let j=Math.max(0,Math.floor((p.y-R-y0)/cell));j<=Math.min(H-1,Math.ceil((p.y+R-y0)/cell));j++){
    const gx=x0+i*cell,gy=y0+j*cell,d=Math.hypot(gx-p.x,gy-p.y),k2=j*W+i;if(d>=D[k2])continue;D[k2]=d;
    const side=(gx-p.x)*nx+(gy-p.y)*ny>0?right:left;F[k2]=side-d;
   }
 }
 // The ends run off the sheet: open them to the grid's edge so the ring closes out there.
 for(let j=0;j<H;j++){F[j*W]=-margin;F[j*W+W-1]=-margin;}
 for(let i=0;i<W;i++){F[i]=-margin;F[(H-1)*W+i]=-margin;}
 const angle=bearingDeg*Math.PI/180-Math.PI/2,c=Math.cos(angle),sn=Math.sin(angle);
 // Simplified to about a fourteenth of the channel's width: finer than any drawn bank, and every
 // point of it is paid for again by each dry-ground test in the plan.
 return traced(F,W,H,(gx,gy)=>{const lx=x0+gx*cell,ly=y0+gy*cell;return [lx*c-ly*sn,lx*sn+ly*c];},Math.max(cell*.5,w*.07));
}

/**
 * A coast's water polygon: the sea beyond a shoreline `shore` metres from the
 * centre toward `bearingDeg`, with bays and headlands at the town's scale.
 * `relief` is the regional relief in metres (null if unknown).
 */
export function coastShore({half,radius,shore,bearingDeg,relief=null,seed=0}){
 const rng=random(seed^0x3c0a57);
 const rocky=Number.isFinite(relief)&&relief>150;
 const amp=radius*(rocky?.22:.12),base=Math.max(60,radius*(rocky?.7:1.3));
 const x0=shore-amp*2.5,x1=half*1.7,y0=-half*1.6,y1=half*1.6;
 const octaves=(rocky?[1,.6,.4,.25]:[1,.35]).map((weight,o)=>({weight,field:noise2(rng,base/2**o,Math.ceil((x1-x0+y1-y0)/(base/2**o))+2)}));
 const total=octaves.reduce((s,o)=>s+o.weight,0);
 const cell=Math.max(2,Math.sqrt((x1-x0)*(y1-y0)/6e5));
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,F=new Float64Array(W*H);
 for(let j=0;j<H;j++)for(let i=0;i<W;i++){const x=x0+i*cell,y=y0+j*cell;let n=0;for(const o of octaves)n+=o.weight*o.field(x-x0,y-y0);F[j*W+i]=(x-shore)+amp*n/total*1.5;}
 // The grid's rim is closed off, well beyond the sheet, so the sea is one closed ring.
 for(let j=0;j<H;j++){F[j*W]=Math.min(F[j*W],-1);F[j*W+W-1]=Math.min(F[j*W+W-1],-1);}
 for(let i=0;i<W;i++){F[i]=Math.min(F[i],-1);F[(H-1)*W+i]=Math.min(F[(H-1)*W+i],-1);}
 const angle=bearingDeg*Math.PI/180-Math.PI/2,c=Math.cos(angle),sn=Math.sin(angle);
 return traced(F,W,H,(gx,gy)=>{const lx=x0+gx*cell,ly=y0+gy*cell;return [lx*c-ly*sn,lx*sn+ly*c];},Math.max(cell*.8,radius*.01));
}
