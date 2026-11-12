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
import * as Det from './cartovox-settlement-math.js';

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
 const rdp=(pts)=>{if(pts.length<3)return pts;const a=pts[0],b=pts.at(-1),dx=b[0]-a[0],dy=b[1]-a[1],len=Det.hypot(dx,dy)||1;let best=-1,idx=0;
  for(let i=1;i<pts.length-1;i++){const d=Math.abs((pts[i][0]-a[0])*dy-(pts[i][1]-a[1])*dx)/len;if(d>best){best=d;idx=i;}}
  return best>eps?[...rdp(pts.slice(0,idx+1)).slice(0,-1),...rdp(pts.slice(idx))]:[a,b];};
 // Split at the point farthest from the first, so both halves are open chains.
 let far=0,fd=-1;for(let i=1;i<ring.length;i++){const d=Det.hypot(ring[i][0]-ring[0][0],ring[i][1]-ring[0][1]);if(d>fd){fd=d;far=i;}}
 const one=rdp(ring.slice(0,far+1)),two=rdp([...ring.slice(far),ring[0]]);
 return [...one.slice(0,-1),...two.slice(0,-1)];
}
/* The largest traced ring, mapped from grid units to sheet metres. */
function traced(F,W,H,toSheet,eps){
 const rings=contours(F,W,H);if(!rings.length)return null;
 const best=rings.reduce((a,b)=>Math.abs(ringArea(b))>Math.abs(ringArea(a))?b:a);
 return simplifyRing(best.map(([gx,gy])=>toSheet(gx,gy)),eps).map(p=>p.map(round));
}
/* The largest traced ring and the holes in it (dry ground inside the water), each
   hole at least `minCells` grid cells in area. */
function tracedWithHoles(F,W,H,toSheet,eps,holeEps,minCells){
 const rings=contours(F,W,H);if(!rings.length)return null;
 const best=rings.reduce((a,b)=>Math.abs(ringArea(b))>Math.abs(ringArea(a))?b:a),sign=Math.sign(ringArea(best));
 const holes=rings.filter(r=>r!==best&&Math.sign(ringArea(r))===-sign&&Math.abs(ringArea(r))>=minCells)
  .map(r=>simplifyRing(r.map(([gx,gy])=>toSheet(gx,gy)),holeEps).map(p=>p.map(round))).filter(r=>r.length>=4);
 return {ring:simplifyRing(best.map(([gx,gy])=>toSheet(gx,gy)),eps).map(p=>p.map(round)),holes};
}

/**
 * A river's bank polygon across the sheet. `width` is the bankfull channel
 * width in metres, `bearingDeg` its course (a compass bearing), `form` the
 * channel form, `floodplainM` the world's floodplain width (null if unknown).
 */
export function riverBanks(options){return riverChannel(options).ring;}

/* A braided channel is broad and shallow, split round gravel bars: 2.2 times the
   width of a single-thread channel carrying the same river. */
export const BRAIDED_WIDTH=2.2;
/* An anastomosing reach (a delta's, a fen's) runs in several channels round long islands
   grown over with reed and willow: its belt of channels and islands is 2.6 times one
   channel's width. Before, it was drawn as one channel, as a meandering river is. */
export const ANASTOMOSING_WIDTH=2.6;
/** The width a river's channels take together, in metres, for its channel form. */
export function channelWidth(width,form){
 return width*(form==='braided'?BRAIDED_WIDTH:form==='anastomosing'?ANASTOMOSING_WIDTH:1);
}

/**
 * The river's bank polygon and, in a braided reach, its bars: {ring, bars}, each
 * bar {points, island} (an island is a bar big and old enough to be grown over).
 * Bars are lens-shaped, drawn out along the flow, and always leave a running
 * channel between them and either bank.
 */
export function riverChannel({half,width,bearingDeg,form='unknown',floodplainM=null,seed=0,quay=0,reach:reachM=null,beltMax=null,calmHalf=null,axis=null}){
 const rng=random(seed^0x5ba4c3),anastomosing=form==='anastomosing',braided=form==='braided'||anastomosing;
 const w=channelWidth(width,form),k=FORM_SINUOSITY[form]||FORM_SINUOSITY.unknown;
 const lambda=Math.max(24,MEANDER_WIDTHS*width);
 // The sine-generated curve at this sinuosity, with its belt kept inside the
 // floodplain (and inside the sheet, so the town still has a river beside it).
 const reach=reachM??half*1.42;
 const belt=o=>{const M=lambda/Math.max(.05,besselJ0(o)),n=200;let y=0,lo=0,hi=0;for(let i=0;i<n;i++){y+=Det.sin(o*Det.sin(TAU*(i+.5)/n))*M/n;lo=Math.min(lo,y);hi=Math.max(hi,y);}return hi-lo;};
 const fit=(sinuosity,limit)=>{let o=meanderAngle(sinuosity);while(o>0.02&&belt(o)+w>limit)o*=.92;return o;};
 // With `calmHalf`, the reach beside a town (within that distance of its middle, down the
 // valley) was embanked and bends gently, inside `beltMax`; beyond it the river takes its
 // own channel form's bends, as wide as its floodplain allows. Without it the whole reach
 // keeps to `beltMax`. A town river no longer runs ruler-straight because the town's belt
 // limit, sized to keep a loop from swinging across the town, squeezed every bend out of
 // it: the reach through the town now keeps a gentle sinuosity, and the reach beyond has
 // its full meanders.
 const omegaNear=fit(calmHalf?1+(k-1)*.45:k,Math.min(floodplainM??Infinity,beltMax??half*.5));
 const omegaFar=calmHalf?fit(k,Math.max(Math.min(floodplainM??Infinity,half*.55),beltMax??0)):omegaNear;
 const omega=omegaNear;
 const M=lambda/Math.max(.05,besselJ0(Math.max(omegaNear,omegaFar)*.5+Math.min(omegaNear,omegaFar)*.5));
 // Bends differ: the angle swells and eases along the reach, and the phase is seeded.
 const swell=noise1(rng,M*1.7),phase=rng()*M,bankL=noise1(rng,Math.max(8,w*2)),bankR=noise1(rng,Math.max(8,w*2.3));
 const rough=form==='braided'?.22:.06;
 const angleAt=x=>{if(!calmHalf)return omega;const t=Math.max(0,Math.min(1,(Math.abs(x)-calmHalf)/calmHalf)),u=t*t*(3-2*t);return omegaNear+(omegaFar-omegaNear)*u;};
 // The centreline, stepped finely along its own length, until it has run the reach.
 const step=Math.max(.5,Math.min(w/4,lambda/60)),line=[];
 let x=-reach,y=0,s=0;
 while(x<reach&&line.length<200000){const theta=angleAt(x)*(1+.25*swell(s))*Det.sin(TAU*(s+phase)/M);line.push({x,y,theta,s});x+=Det.cos(theta)*step;y+=Det.sin(theta)*step;s+=step;}
 // The meander belt is centred on the valley axis, which runs through the town: the calm
 // reach's belt, where there is one, so the town's bank is where the plan put it.
 const beside=calmHalf?line.filter(p=>Math.abs(p.x)<=calmHalf*1.2):line;
 const mid=(Math.min(...beside.map(p=>p.y))+Math.max(...beside.map(p=>p.y)))/2;for(const p of line)p.y-=mid;
 // Curvature, normalised to the reach's tightest bend.
 let cmax=1e-9;for(let i=1;i<line.length-1;i++){const c=(line[i+1].theta-line[i-1].theta)/(2*step);line[i].c=c;cmax=Math.max(cmax,Math.abs(c));}
 line[0].c=line[1]?.c||0;line.at(-1).c=line.at(-2)?.c||0;
 // The mask: signed metres inside the channel at each grid node.
 // The mask reaches `quay` metres beyond the banks as well, so the strip of bank a town
 // keeps clear of the water (its quays) is traced from the same field as the water.
 const margin=Math.max(w*1.6+4,quay+8),xs=line.map(p=>p.x),ys=line.map(p=>p.y);
 const x0=Math.min(...xs)-margin,x1=Math.max(...xs)+margin,y0=Math.min(...ys)-margin,y1=Math.max(...ys)+margin;
 // A braided reach is traced twice as finely, fine enough to draw its bars.
 const cell=Math.max(w/(braided?14:7),Math.sqrt((x1-x0)*(y1-y0)/1.2e6),.75);
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,F=new Float64Array(W*H).fill(-margin),D=new Float64Array(W*H).fill(Infinity);
 const S=braided?new Float64Array(W*H):null,O=braided?new Float64Array(W*H):null;
 for(const p of line){
  const bend=Math.abs(p.c)/cmax,outer=p.c>0?1:-1;
  // Wider at the bend; the outer bank cut back, the inner bar built out.
  const left=w/2*(1+.18*bend+(outer<0?.22:-.1)*bend)*(1+rough*bankL(p.s));
  const right=w/2*(1+.18*bend+(outer>0?.22:-.1)*bend)*(1+rough*bankR(p.s));
  p.left=left;p.right=right;
  const R=Math.max(left,right)+quay+2*cell,nx=-Det.sin(p.theta),ny=Det.cos(p.theta);
  for(let i=Math.max(0,Math.floor((p.x-R-x0)/cell));i<=Math.min(W-1,Math.ceil((p.x+R-x0)/cell));i++)
   for(let j=Math.max(0,Math.floor((p.y-R-y0)/cell));j<=Math.min(H-1,Math.ceil((p.y+R-y0)/cell));j++){
    const gx=x0+i*cell,gy=y0+j*cell,d=Det.hypot(gx-p.x,gy-p.y),k2=j*W+i;if(d>=D[k2])continue;D[k2]=d;
    const across=(gx-p.x)*nx+(gy-p.y)*ny,side=across>0?right:left;F[k2]=side-d;
    if(S){S[k2]=p.s;O[k2]=across;}
   }
 }
 const bars=[];
 if(braided){
  // Bars along the reach from their own stream, so nothing else about the river moves:
  // one every two to four channel widths, a lens 1.3 to 2.9 widths long, set off the
  // middle but never nearer a bank than a running channel.
  const barRng=random(seed^0x6b2a17),total=line.at(-1).s,h=w/2;
  for(let at=w*(.4+barRng()*.8);at<total;){
   // An anastomosing reach's islands are long and broad, a channel either side of each
   // about as wide as the river's own; a braided reach's bars are short lenses.
   const L=anastomosing?w*(2.4+barRng()*2.6):w*(1.3+barRng()*1.6),b=h*(anastomosing?.3+barRng()*.12:.2+barRng()*.22);
   const c=(barRng()*2-1)*Math.max(0,h*.62-b);
   bars.push({s:at+L/2,L,b,c});at+=L+w*(anastomosing?.15+barRng()*.3:.3+barRng()*.7);
  }
  for(let k2=0;k2<F.length;k2++){
   if(!(F[k2]>0))continue;
   for(const bar of bars){
    const x=(S[k2]-bar.s)/(bar.L/2);if(Math.abs(x)>=1.2)continue;
    // Tapered at both ends, fullest in the middle.
    const y=(O[k2]-bar.c)/bar.b,q=Det.pow(Math.abs(x),1.5)+y*y,field=(Math.sqrt(q)-1)*bar.b;
    if(field<F[k2])F[k2]=field;
   }
  }
 }
 // The ends run off the sheet: open them to the grid's edge so the ring closes out there.
 for(let j=0;j<H;j++){F[j*W]=-margin;F[j*W+W-1]=-margin;}
 for(let i=0;i<W;i++){F[i]=-margin;F[(H-1)*W+i]=-margin;}
 const angle=bearingDeg*Math.PI/180-Math.PI/2,c=Det.cos(angle),sn=Det.sin(angle);
 // The channel is built along a straight valley axis through the sheet's middle, or, with
 // `axis` ({map(x,y), angle(x)}: cartovox-settlement-site.js courseFrame), along a course
 // the world drew: x down it, y across it, the same bends laid onto that line.
 const place=axis?(x,y)=>axis.map(x,y):(x,y)=>[x*c-y*sn,x*sn+y*c],turn=axis?x=>axis.angle(x):()=>angle;
 // Simplified to about a fourteenth of the channel's width: finer than any drawn bank, and every
 // point of it is paid for again by each dry-ground test in the plan.
 const toSheet=(gx,gy)=>place(x0+gx*cell,y0+gy*cell);
 // The centreline in sheet metres, with the bank on either hand and the way it runs:
 // what a bridge is set square to, and what says which bank a point stands on.
 const extras=()=>{
  if(!quay)return {};
  const every=Math.max(1,Math.round(Math.max(2,w/3)/step)),centre=[];
  for(let i=0;i<line.length;i+=every){const p=line[i];const q=place(p.x,p.y),a=p.theta+turn(p.x);centre.push({p:[round(q[0]),round(q[1])],u:[Det.cos(a),Det.sin(a)],left:p.left,right:p.right,s:p.s});}
  const G=Float64Array.from(F,v=>v+quay);
  // The widened field keeps its closed rim, so the corridor too is one ring off the sheet.
  for(let j=0;j<H;j++){G[j*W]=-1;G[j*W+W-1]=-1;}for(let i=0;i<W;i++){G[i]=-1;G[(H-1)*W+i]=-1;}
  const ys2=beside.map(p=>p.y);
  return {corridor:traced(G,W,H,toSheet,quay*.3),centre,beltHalf:(Math.max(...ys2)-Math.min(...ys2))/2};
 };
 // With quays, both edges are kept to within a third of the quay's setback, so the
 // simplified bank can never cut across the quay street traced beside it.
 const eps=quay?Math.min(Math.max(cell*.5,w*.07),quay*.3):Math.max(cell*.5,w*.07);
 if(!braided)return {ring:traced(F,W,H,toSheet,eps),bars:[],...extras()};
 const out=tracedWithHoles(F,W,H,toSheet,eps,Math.max(cell*.5,w*.025),6);
 if(!out)return {ring:null,bars:[]};
 const barArea=r=>Math.abs(r.reduce((sum,p,i)=>{const q=r[(i+1)%r.length];return sum+p[0]*q[1]-q[0]*p[1];},0)/2);
 return {ring:out.ring,bars:out.holes.map(points=>({points,island:anastomosing||barArea(points)>=w*w*.45})),...extras()};
}

/**
 * A coast's water polygon: the sea beyond a shoreline `shore` metres from the
 * centre toward `bearingDeg`, with bays and headlands at the town's scale.
 * `relief` is the regional relief in metres (null if unknown).
 */
export function coastShore({half,radius,shore,bearingDeg,relief=null,seed=0,bay=0}){
 const rng=random(seed^0x3c0a57);
 const rocky=Number.isFinite(relief)&&relief>150;
 // Rocky shores are indented at the scale of headlands and coves, not of single metres:
 // four octaves down to a tenth of the town's radius drew a coast of little stairs round a
 // straight line. Three octaves from the radius itself, the finest a quarter of it.
 const amp=radius*(rocky?.26:.12),base=Math.max(60,radius*(rocky?1:1.3));
 const x0=shore-amp*2.5-bay,x1=half*1.7,y0=-half*1.6,y1=half*1.6;
 const octaves=(rocky?[1,.45,.2]:[1,.35]).map((weight,o)=>({weight,field:noise2(rng,base/Det.pow(2,o),Math.ceil((x1-x0+y1-y0)/(base/Det.pow(2,o)))+2)}));
 const total=octaves.reduce((s,o)=>s+o.weight,0);
 const cell=Math.max(2,Math.sqrt((x1-x0)*(y1-y0)/6e5));
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,F=new Float64Array(W*H);
 // `bay`: the town stands at the head of a bay this deep, the shore running out to
 // headlands either side of it (a harbour's natural shelter).
 const bayWidth=radius*1.3;
 for(let j=0;j<H;j++)for(let i=0;i<W;i++){const x=x0+i*cell,y=y0+j*cell;let n=0;for(const o of octaves)n+=o.weight*o.field(x-x0,y-y0);F[j*W+i]=(x-shore)-bay*(1-Det.exp(-(Det.pow(y/bayWidth,2))))+amp*n/total*1.5;}
 // The grid's rim is closed off, well beyond the sheet, so the sea is one closed ring.
 for(let j=0;j<H;j++){F[j*W]=Math.min(F[j*W],-1);F[j*W+W-1]=Math.min(F[j*W+W-1],-1);}
 for(let i=0;i<W;i++){F[i]=Math.min(F[i],-1);F[(H-1)*W+i]=Math.min(F[(H-1)*W+i],-1);}
 const angle=bearingDeg*Math.PI/180-Math.PI/2,c=Det.cos(angle),sn=Det.sin(angle);
 return traced(F,W,H,(gx,gy)=>{const lx=x0+gx*cell,ly=y0+gy*cell;return [lx*c-ly*sn,lx*sn+ly*c];},Math.max(cell*.8,radius*.01));
}

/**
 * The sea round an island town: everything beyond a shore `shore` metres from the
 * centre, indented as a coast is, but for a causeway `neck` metres wide running from
 * the island to the mainland, away from `bearingDeg` (the open sea's side). With the
 * causeway the sea is one ring round three sides of the island and both sides of it,
 * not a ring with a hole, which nothing downstream draws or reads.
 */
export function islandShore({half,radius,shore,bearingDeg,relief=null,seed=0,neck=20}){
 const rng=random(seed^0x15a1d);
 const rocky=Number.isFinite(relief)&&relief>150;
 const amp=radius*(rocky?.12:.06),base=Math.max(50,radius*.7);
 // The shore is traced on a grid a little wider than the island, at the island's own
 // scale; the sea's rim on that grid's edge is then carried out to the sheet's (below).
 const reach=shore+amp*3+Math.max(60,shore*.6),far=Math.max(half*1.7,reach*1.5);
 const x0=-reach,x1=reach,y0=-reach,y1=reach;
 const octaves=(rocky?[1,.45,.2]:[1,.35]).map((weight,o)=>({weight,field:noise2(rng,base/Det.pow(2,o),Math.ceil((x1-x0+y1-y0)/(base/Det.pow(2,o)))+2)}));
 const total=octaves.reduce((s,o)=>s+o.weight,0);
 const cell=Math.max(2,radius/40);
 const W=Math.ceil((x1-x0)/cell)+1,H=Math.ceil((y1-y0)/cell)+1,F=new Float64Array(W*H);
 for(let j=0;j<H;j++)for(let i=0;i<W;i++){
  const x=x0+i*cell,y=y0+j*cell;let n=0;
  for(const o of octaves)n+=o.weight*o.field(x-x0,y-y0);
  let f=Det.hypot(x,y)-shore+amp*n/total*1.5;
  // The causeway, on the landward side (local -x), standing out of the water.
  if(x<0)f=Math.min(f,Math.abs(y)-neck/2);
  F[j*W+i]=f;
 }
 for(let j=0;j<H;j++){F[j*W]=Math.min(F[j*W],-1);F[j*W+W-1]=Math.min(F[j*W+W-1],-1);}
 for(let i=0;i<W;i++){F[i]=Math.min(F[i],-1);F[(H-1)*W+i]=Math.min(F[(H-1)*W+i],-1);}
 const angle=bearingDeg*Math.PI/180-Math.PI/2,c=Det.cos(angle),sn=Det.sin(angle);
 // A point on the grid's rim (the sea's edge there) is carried straight out to the sheet's
 // rim, so the causeway runs on at its own width and the sea's corners stay square.
 const edge=reach-cell*1.5;
 return traced(F,W,H,(gx,gy)=>{
  let lx=x0+gx*cell,ly=y0+gy*cell;
  if(Math.abs(lx)>=edge)lx=Math.sign(lx)*far;
  if(Math.abs(ly)>=edge)ly=Math.sign(ly)*far;
  return [lx*c-ly*sn,lx*sn+ly*c];
 },Math.max(cell*.8,radius*.01));
}

/* The ground falls to a lake at 2% (the valley side the height model gives a shore). */
export const LAKE_SHORE_RISE=.02;

/**
 * A lake traced from its basin. The ground is modelled as a bowl about the lake's
 * middle, rising 2% from where the plan puts its shore, roughened by the regional
 * relief (more where the land is high, as a coast is) and lifted under the town so
 * the town stands above its water. The shore is where that ground meets the water
 * level, so bays reach up the low ground between spurs, headlands follow the spurs,
 * and a knoll inside the bowl stands out of the water as an island. The lake's
 * middle, reach and orientation are the plan's own: `radius * .82` from the town
 * toward `bearingDeg`, half the radius across toward the town and 0.78 of it along
 * the shore. Returns {ring, islands, basin(p), maxSlope}: basin(p) is the ground's
 * height above the water in metres (negative under it).
 */
export function lakeShore({radius,bearingDeg,relief=null,seed=0}){
 const rng=random(seed^0x1a7e5b);
 const angle=bearingDeg*Math.PI/180-Math.PI/2,u=[Det.cos(angle),Det.sin(angle)],v=[-u[1],u[0]],centre=[u[0]*radius*.82,u[1]*radius*.82];
 const across=radius*.5,along=radius*.78,mean=Math.sqrt(across*along);
 const rocky=Number.isFinite(relief)&&relief>150;
 const base=Math.max(40,radius*(rocky?.35:.55)),reach=Math.max(across,along)*1.75;
 const octaves=(rocky?[1,.6,.4,.25]:[1,.5,.25]).map((weight,o)=>({weight,field:noise2(rng,base/Det.pow(2,o),Math.ceil(reach*2/(base/Det.pow(2,o)))+2)}));
 const total=octaves.reduce((sum,o)=>sum+o.weight,0),amp=LAKE_SHORE_RISE*mean*(rocky?.45:.35);
 const basin=p=>{
  const dx=p[0]-centre[0],dy=p[1]-centre[1],a=(dx*u[0]+dy*u[1])/across,b=(dx*v[0]+dy*v[1])/along,rho=Det.hypot(a,b);
  let n=0;for(const o of octaves)n+=o.weight*o.field(dx+reach,dy+reach);
  // The town's own ground stands clear of the water whatever the noise does.
  const knoll=Math.max(0,1-Det.hypot(p[0],p[1])/(radius*.5))*LAKE_SHORE_RISE*mean*1.2;
  return LAKE_SHORE_RISE*mean*(rho-1)+amp*n/total+knoll;
 };
 const cell=Math.max(1.5,reach/110),W=Math.ceil(reach*2/cell)+1,H=W,F=new Float64Array(W*H);
 let maxSlope=0;
 for(let j=0;j<H;j++)for(let i=0;i<W;i++){const x=centre[0]-reach+i*cell,y=centre[1]-reach+j*cell;F[j*W+i]=-basin([x,y]);}
 for(let j=1;j<H;j++)for(let i=1;i<W;i++){const k=j*W+i;maxSlope=Math.max(maxSlope,Det.hypot(F[k]-F[k-1],F[k]-F[k-W])/cell);}
 // The grid's rim is dry, so the lake is one closed ring.
 for(let j=0;j<H;j++){F[j*W]=Math.min(F[j*W],-1);F[j*W+W-1]=Math.min(F[j*W+W-1],-1);}
 for(let i=0;i<W;i++){F[i]=Math.min(F[i],-1);F[(H-1)*W+i]=Math.min(F[(H-1)*W+i],-1);}
 const toSheet=(gx,gy)=>[centre[0]-reach+gx*cell,centre[1]-reach+gy*cell];
 const out=tracedWithHoles(F,W,H,toSheet,Math.max(cell*.8,radius*.01),Math.max(cell*.6,radius*.006),8);
 basin.maxSlope=maxSlope;
 return {ring:out?.ring||null,islands:out?.holes||[],basin,maxSlope};
}
