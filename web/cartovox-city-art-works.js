/* SPDX-License-Identifier: MIT
 * CartoVox city works (Delta V15): walls with towers and gatehouses, bridges with
 * parapets and cutwaters, harbour moles, quays with bollards, jetties and moored boats,
 * the arterial roads of the plan, landmark symbols and the survey grid.
 *
 * Walls, harbours, arterials and landmarks are read from the city header through the
 * small adapters below, which accept the shapes the plan (§5.2) allows: a circuit as a
 * list of points or as {ring|circuit|points|polygon}, gates as points or {at}. Where the
 * plan gives a wall no gates, a gate stands wherever a high road or main street crosses
 * it. Quays, jetties and boats come from a chunk's quay streets and the water beside
 * them, so the docks are furnished before the harbour planner lands.
 */
import {isObjectMark} from './cartovox-city-layout.js';
import {query} from './cartovox-city-index.js';
import {ringOf} from './cartovox-city-doc.js';
import {segmentIntersect} from './cartovox-settlement-geom.js';
import {LAYERS,hash32,darker,mix,lightOf} from './cartovox-city-art-styles.js';
import {treeOps} from './cartovox-city-art-ground.js';
import {avenueTrees} from './cartovox-city-art-vegetation.js';

const asPoint=p=>Array.isArray(p)?[+p[0],+p[1]]:p&&typeof p==='object'?(p.at||p.point||p.position?asPoint(p.at||p.point||p.position):[+p.x,+p.y]):null;
const finite=p=>p&&Number.isFinite(p[0])&&Number.isFinite(p[1]);
const meets=(b,box)=>b[0]<=box[2]&&b[2]>=box[0]&&b[1]<=box[3]&&b[3]>=box[1];
function boxOf(points,pad=0){
 let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
 for(const p of points){if(p[0]<a)a=p[0];if(p[1]<b)b=p[1];if(p[0]>c)c=p[0];if(p[1]>d)d=p[1];}
 return [a-pad,b-pad,c+pad,d+pad];
}

/** The plan's wall circuits: [{id, points, closed, gates, width, era}]. A wall that meets an
    older one along part of its circuit (`runs`, cartovox-city-arterials.js) is one open
    line for each stretch it builds itself, so the shared stretch is drawn once. */
export function wallLines(header){
 const out=[];
 (header.plan?.walls||[]).forEach((w,i)=>{
  if(!w||typeof w!=='object')return;
  const gates=(Array.isArray(w.gates)?w.gates:[]).map(asPoint).filter(finite);
  const base={gates,givenGates:Array.isArray(w.gates),width:Number(w.width_m||w.width)||4,era:w.era||null,
   ownTowers:w.towers===false||w.trace==='bastioned',...(w.trace==='bastioned'?{bastioned:true}:{})};
  if(Array.isArray(w.runs)){
   w.runs.forEach((run,k)=>{
    const points=run.map(asPoint).filter(finite);
    if(points.length>=2)out.push({...base,id:`${w.id||`w${i+1}`}${k?`:${k+1}`:''}`,points,closed:false,box:boxOf(points,10)});
   });
   return;
  }
  const raw=Array.isArray(w)?w:w.ring||w.circuit||w.points||w.polygon||w.line||w.path;
  if(!Array.isArray(raw))return;
  const points=raw.map(asPoint).filter(finite);
  if(points.length<2)return;
  const closed=w.closed??!(w.line||w.path);
  out.push({...base,id:String(w.id||`w${i+1}`),points,closed,box:boxOf(points,10)});
 });
 return out;
}

/** The solid works of a bastioned enceinte: its bastion masses and its ravelins. */
export function workMasses(header){
 const out=[];
 for(const w of header.plan?.walls||[]){
  if(w.trace!=='bastioned')continue;
  for(const b of w.bastions||[]){
   const ring=(b.ring||[]).map(asPoint).filter(finite);
   if(ring.length<3)continue;
   const points=value=>(Array.isArray(value)?value:[]).map(asPoint).filter(finite);
   const terreplein=points(b.terreplein),ramp=points(b.ramp),guns=points(b.guns);
   out.push({kind:'bastion',id:String(b.id||'bastion'),wall:String(w.id||''),ring,height_m:8,
    ...(terreplein.length>=3?{terreplein}:{}),...(ramp.length>=3?{ramp}:{}),...(guns.length?{guns}:{})});
  }
  for(const r of w.ravelins||[]){
   const ring=(r.ring||[]).map(asPoint).filter(finite);
   if(ring.length>=3)out.push({kind:'ravelin',id:String(r.id||'ravelin'),wall:String(w.id||''),ring,height_m:5});
  }
 }
 return out;
}

/* The pale glacis band between the counterscarp and its outer edge, as one ring with the
   inner edge wound the other way so the band is a band and not a disc. */
function glacisBand(w){
 const inner=(w.glacis?.inner||[]).map(asPoint).filter(finite);
 const outer=(w.glacis?.outer||[]).map(asPoint).filter(finite);
 if(inner.length<3||outer.length<3)return null;
 return [...outer,...[...inner].reverse()];
}

/**
 * Bridges where the streets cross a river or canal the author drew (a site's own river
 * has its bridges in the plan): one deck along each street that crosses it, from bank to
 * bank and a little over. doc: {header, chunks (indexed views), field}. Kept in `cache`
 * per header, so the tiles of one plan ask once.
 */
export function riverCrossings(doc,cache={}){
 if(cache.riverCrossings?.header===doc.header)return cache.riverCrossings.list;
 const list=[],rivers=(doc.field?.water||[]).filter(b=>b.source==='authored'&&(b.kind==='river'||b.kind==='canal')&&b.centreline?.length>=2);
 for(const river of rivers){
  const line=river.centreline,box=boxOf(line,river.width_m);
  for(const [district,view] of doc.chunks||[]){
   const chunk=view?.chunk;
   if(!chunk?.streets?.count||!view.classes)continue;
   const roles=chunk.enums?.['streets.role']||[];
   for(const i of query(view,'streets',box[0],box[1],box[2],box[3])){
    if(roles[chunk.streets.role[i]]==='bridge')continue;
    const street=ringOf(chunk,'streets',i),width=Math.max(3,chunk.streets.width[i]||5);
    for(let j=1;j<street.length;j++)for(let k=1;k<line.length;k++){
     const hit=segmentIntersect(street[j-1],street[j],line[k-1],line[k]);
     if(hit.kind!=='point')continue;
     const dx=street[j][0]-street[j-1][0],dy=street[j][1]-street[j-1][1],l=Math.hypot(dx,dy);
     if(!l)continue;
     // As long as the water is wide where the street crosses it, slanting or square.
     const rx=line[k][0]-line[k-1][0],ry=line[k][1]-line[k-1][1],rl=Math.hypot(rx,ry)||1;
     const sin=Math.abs((dx*ry-dy*rx)/(l*rl)),half=Math.min(river.width_m*2,river.width_m/2/Math.max(.35,sin))+2;
     const u=[dx/l,dy/l],p=hit.point;
     list.push({id:`river:${river.id}:${district}:${i}:${j}`,a:[p[0]-u[0]*half,p[1]-u[1]*half],b:[p[0]+u[0]*half,p[1]+u[1]*half],width});
    }
   }
  }
 }
 cache.riverCrossings={header:doc.header,list};
 return list;
}

/**
 * Bridges where a street crosses a lake or a painted sea the author drew: the street's
 * own bridge pieces (cartovox-city-shore.js keepStreetsOffWater makes them) whose middle
 * stands in that water. doc: {header, chunks (indexed views), field}; kept in `cache`.
 */
export function lakeCrossings(doc,cache={}){
 if(cache.lakeCrossings?.header===doc.header)return cache.lakeCrossings.list;
 const list=[],lakes=(doc.field?.water||[]).filter(b=>b.source==='authored'&&Array.isArray(b.polygon)&&['lake','pond','sea'].includes(b.kind));
 if(lakes.length)for(const [district,view] of doc.chunks||[]){
  const chunk=view?.chunk,roles=chunk?.enums?.['streets.role']||[],bridge=roles.indexOf('bridge');
  if(bridge<0||!chunk.streets.count)continue;
  for(let i=0;i<chunk.streets.count;i++){
   if(chunk.streets.role[i]!==bridge)continue;
   const line=ringOf(chunk,'streets',i);
   if(line.length<2)continue;
   const a=line[0],b=line.at(-1),m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
   if(!lakes.some(w=>{const box=boxOf(w.polygon);return m[0]>=box[0]&&m[0]<=box[2]&&m[1]>=box[1]&&m[1]<=box[3]&&inRing(m,w.polygon);}))continue;
   const dx=b[0]-a[0],dy=b[1]-a[1],l=Math.hypot(dx,dy)||1,u=[dx/l,dy/l];
   list.push({id:`lake:${district}:${chunk.streets.serial[i]}`,a:[a[0]-u[0]*2,a[1]-u[1]*2],b:[b[0]+u[0]*2,b[1]+u[1]*2],width:Math.max(3,chunk.streets.width[i]||5)});
  }
 }
 cache.lakeCrossings={header:doc.header,list};
 return list;
}
function inRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

/** Bridges in the plan: [{id, a, b, width}]. */
export function bridgeList(header){
 return (header.plan?.bridges||[]).map((b,i)=>({id:b.id||`bridge:${i}`,a:asPoint(b.a),b:asPoint(b.b),width:Number(b.width)||6})).filter(b=>finite(b.a)&&finite(b.b));
}

/** Landmarks the author placed (intent.landmarks), as points with a kind. */
export function landmarkList(header){
 return (header.intent?.landmarks||[]).map((l,i)=>({id:String(l.id||`l${i+1}`),kind:String(l.kind||'landmark'),at:asPoint(l.at||l.point||l.position||l.centre||l.polygon?.[0])})).filter(l=>finite(l.at));
}

function segCross(a,b,c,d){
 const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];
 if(Math.abs(den)<1e-9)return null;
 const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
 return t>=0&&t<=1&&u>=0&&u<=1?[a[0]+r[0]*t,a[1]+r[1]*t]:null;
}

/** Gates where high roads and main streets cross a wall that names none. */
export function inferGates(wall,chunks){
 if(wall.givenGates)return wall.gates;
 const gates=[];
 const n=wall.points.length,edges=wall.closed?n:n-1;
 for(const view of chunks){
  const chunk=view.chunk,t=chunk.streets,[ox,oy]=chunk.origin,classes=chunk.enums['streets.class'];
  const major=new Set(['royal','main'].map(c=>classes.indexOf(c)).filter(c=>c>=0));
  for(let i=0;i<t.count;i++){
   if(!major.has(t.class[i]))continue;
   for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
    const p=[t.coords[2*v]+ox,t.coords[2*v+1]+oy],q=[t.coords[2*v+2]+ox,t.coords[2*v+3]+oy];
    for(let k=0;k<edges;k++){
     const hit=segCross(p,q,wall.points[k],wall.points[(k+1)%n]);
     if(hit&&!gates.some(g=>Math.hypot(g[0]-hit[0],g[1]-hit[1])<25))gates.push(hit);
    }
   }
  }
 }
 return gates;
}

/* How far p stands from the segment a-b. */
function segDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/* The wall's direction at a point near it. */
function wallBearing(wall,p){
 let best=Infinity,angle=0;
 const n=wall.points.length,edges=wall.closed?n:n-1;
 for(let k=0;k<edges;k++){
  const a=wall.points[k],b=wall.points[(k+1)%n],dx=b[0]-a[0],dy=b[1]-a[1];
  const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
  const d=Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
  if(d<best){best=d;angle=Math.atan2(dy,dx);}
 }
 return angle;
}
const rect=(c,angle,l,w)=>{
 const u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
 return [[-l/2,-w/2],[l/2,-w/2],[l/2,w/2],[-l/2,w/2]].map(([a,b])=>[c[0]+u[0]*a+v[0]*b,c[1]+u[1]*a+v[1]*b]);
};

/**
 * A wall where it meets water: a town wall does not run on over a river or a lake, it
 * stops on each bank at a tower, and a chain or boom hung between the two closes the
 * water (the boom towers of Norwich, the chain towers of Hull). Returns the wall's dry
 * runs, as open walls, each carrying the ends that stand on a bank (`boom`), and the
 * crossings [{a, b, chain}] between them (`chain` where one is hung across). A wall that
 * keeps out of the water is returned whole.
 */
/* How far out in the water a wall's stretch stands, metres, past which it crosses the
   water rather than tracing its bank. */
const WALL_IN_WATER_M=15;
/* The longest chain or boom hung between two wall towers across water, metres. */
const CHAIN_MAX_M=160;
export function wallOverWater(wall,field){
 if(!field?.water?.length||!field.isWet)return {runs:[wall],crossings:[]};
 const pts=wall.closed?[...wall.points,wall.points[0]]:wall.points,step=3,seq=[];
 for(let k=1;k<pts.length;k++){
  const a=pts[k-1],b=pts[k],l=Math.hypot(b[0]-a[0],b[1]-a[1]),n=Math.max(1,Math.ceil(l/step));
  for(let s=k===1?0:1;s<=n;s++){const q=[a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n];seq.push({q,wet:field.isWet(q),corner:s===n});}
 }
 if(seq.every(x=>x.wet))return {runs:[],crossings:[]};
 // Only a stretch that crosses the water breaks the wall. A wall traced along a bank
 // dips in and out of the water's edge: its wet stretches stand a few metres off the
 // shore, while a crossing's middle stands half the river's width from either bank.
 const depth=q=>{
  let best=Infinity;
  for(let k=0;k<8;k++){
   const a=k*Math.PI/4;
   for(let d=1;d<best&&d<=200;d+=1)if(!field.isWet([q[0]+Math.cos(a)*d,q[1]+Math.sin(a)*d])){best=d;break;}
  }
  return best;
 };
 const n=seq.length;
 for(let i=0;i<n;i++){
  if(!seq[i].wet||(i>0&&seq[i-1].wet)||(i===0&&wall.closed&&seq[n-1].wet))continue;
  let j=i;
  while(j+1<i+n&&seq[(j+1)%n].wet&&(wall.closed||j+1<n))j++;
  const a=seq[(i-1+n)%n].q,b=seq[(j+1)%n].q,chord=Math.hypot(b[0]-a[0],b[1]-a[1]);
  let deepest=0;
  for(let k=i;k<=j;k+=2)deepest=Math.max(deepest,depth(seq[k%n].q));
  // A wall standing WALL_IN_WATER_M out in the water is in it, however long the stretch:
  // a lake town's circuit cut 350 m down its mere 40 m off the shore, towers and all.
  if(!(chord>=8&&deepest>=Math.max(4,Math.min(.12*chord,WALL_IN_WATER_M))))for(let k=i;k<=j;k++)seq[k%n].wet=false;
 }
 if(!seq.some(x=>x.wet))return {runs:[wall],crossings:[]};
 // A circuit is read from the first place it comes out of the water, so no run is split
 // at the circuit's own seam.
 let order=seq;
 if(wall.closed){
  const start=seq.findIndex((x,i)=>!x.wet&&seq[(i-1+seq.length)%seq.length].wet);
  order=[...seq.slice(start),...seq.slice(0,start)];
 }
 const runs=[],crossings=[];
 let run=null,lastDry=null,wetFrom=null;
 for(const x of order){
  if(x.wet){
   if(run){runs.push(run);run=null;}
   if(lastDry&&!wetFrom)wetFrom=lastDry;
   continue;
  }
  if(!run){
   run={points:[x.q],boom:[]};
   if(wetFrom){crossings.push({a:wetFrom.q,b:x.q});runs.at(-1)?.boom.push(wetFrom.q);run.boom.push(x.q);wetFrom=null;}
  }else if(x.corner)run.points.push(x.q);
  lastDry=x;
 }
 if(run){if(run.points.at(-1)!==lastDry.q)run.points.push(lastDry.q);runs.push(run);}
 // A circuit's last run comes back to the water it first came out of.
 if(wall.closed&&wetFrom){crossings.push({a:wetFrom.q,b:runs[0].points[0]});runs.at(-1).boom.push(wetFrom.q);runs[0].boom.push(runs[0].points[0]);}
 // A run's last point is the last dry sample before the water, kept as its end.
 for(const r of runs)for(const end of r.boom)if(!r.points.includes(end))r.points.push(end);
 const kept=runs.filter(r=>r.points.length>=2).map((r,k)=>({...wall,id:`${wall.id}~${k+1}`,points:r.points,closed:false,boom:r.boom,box:boxOf(r.points,10)}));
 // A chain spans no more than a broad river or a lake's narrow neck (`chain`): wider water
 // is the town's defence itself, its wall ending at a tower on each shore. A lake town's
 // chain ran 370 m down the length of its mere.
 return {runs:kept,crossings:crossings.map(c=>({...c,chain:Math.hypot(c.b[0]-c.a[0],c.b[1]-c.a[1])<=CHAIN_MAX_M}))};
}

/**
 * Towers along a wall: at its real corners (a turn of more than about 25 degrees) and
 * otherwise every `spacing` metres along it, clear of its gates. A wall traced along a
 * shore or the cells of its ground has a vertex every few metres; a tower on each would
 * stand the towers shoulder to shoulder, so a corner gets one only when the last tower
 * is at least a third of the spacing back.
 */
function towersOf(wall,gates,spacing){
 const pts=wall.points,n=pts.length,out=[];
 if(n<2)return out;
 const clear=p=>gates.every(g=>Math.hypot(g[0]-p[0],g[1]-p[1])>wall.width*3);
 const edges=wall.closed?n:n-1;
 const turn=k=>{
  const a=pts[(k-1+n)%n],b=pts[k],c=pts[(k+1)%n];
  const u=Math.atan2(b[1]-a[1],b[0]-a[0]),v=Math.atan2(c[1]-b[1],c[0]-b[0]);
  return Math.abs(((v-u+3*Math.PI)%(2*Math.PI))-Math.PI);
 };
 const place=p=>{if(clear(p))out.push(p);};
 // An open wall starts with a tower; a circuit's first corner may take one.
 let since=wall.closed?spacing:0;
 if(!wall.closed)place(pts[0]);
 for(let k=0;k<edges;k++){
  const a=pts[k],b=pts[(k+1)%n],l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if((wall.closed||k>0)&&turn(k)>.44&&since>=spacing/3){place(a);since=0;}
  // Every `spacing` metres along the edge, counting on from the last tower.
  let s=spacing-since;
  while(s<l){place([a[0]+(b[0]-a[0])*s/l,a[1]+(b[1]-a[1])*s/l]);s+=spacing;}
  since=l-(s-spacing);
 }
 if(!wall.closed&&since>=spacing/3)place(pts[n-1]);
 return out;
}

/**
 * Landmark symbols for the whole city at `mpp`: the churches every district holds and
 * the author's landmarks, the most important first (the author's, then the largest
 * churches), each kept only where no kept symbol stands within about 70 pixels. Chosen
 * once for the whole document at each scale, so a symbol is the same on every tile and
 * stands on its own building, never in a row along a district's edge. [[x, y], ...].
 */
export function landmarkPoints(doc,mpp,cache){
 const memo=cache.symbols||(cache.symbols=new Map()),key=mpp.toPrecision(4);
 if(memo.has(key))return memo.get(key);
 if(!cache.churches){
  const list=[];
  for(const view of doc.chunks.values()){
   const chunk=view.chunk,t=chunk.buildings,code=chunk.enums['buildings.kind'].indexOf('church'),abbey=chunk.enums['buildings.kind'].indexOf('abbey'),[ox,oy]=chunk.origin;
   if(code<0&&abbey<0)continue;
   for(let i=0;i<t.count;i++){
    if(t.kind[i]!==code&&t.kind[i]!==abbey)continue;
    let x=0,y=0,a=0;const v0=t.offsets[i],v1=t.offsets[i+1];
    for(let v=v0;v<v1;v++){
     x+=t.coords[2*v];y+=t.coords[2*v+1];
     const w=v+1<v1?v+1:v0;a+=t.coords[2*v]*t.coords[2*w+1]-t.coords[2*w]*t.coords[2*v+1];
    }
    list.push({x:x/(v1-v0)+ox,y:y/(v1-v0)+oy,weight:Math.abs(a)/2,id:`${chunk.district}:${t.serial[i]}`});
   }
  }
  list.sort((p,q)=>q.weight-p.weight||(p.id<q.id?-1:1));
  cache.churches=list;
 }
 const gap=70*mpp,cells=new Map(),kept=[];
 const near=(x,y)=>{
  const cx=Math.floor(x/gap),cy=Math.floor(y/gap);
  for(let j=cy-1;j<=cy+1;j++)for(let i=cx-1;i<=cx+1;i++)for(const p of cells.get(`${i}|${j}`)||[])if(Math.hypot(p[0]-x,p[1]-y)<gap)return true;
  return false;
 };
 const take=(x,y,keep)=>{const k=`${Math.floor(x/gap)}|${Math.floor(y/gap)}`;(cells.get(k)||cells.set(k,[]).get(k)).push([x,y]);if(keep)kept.push([x,y]);};
 for(const l of landmarkList(doc.header))if(!isObjectMark(l))take(l.at[0],l.at[1],false);
 for(const c of cache.churches)if(!near(c.x,c.y))take(c.x,c.y,true);
 memo.set(key,kept);
 if(memo.size>24)memo.delete(memo.keys().next().value);
 return kept;
}

/* Ticks down both banks of a ditch, every couple of metres, pointing into it. */
function ditchTicks(line,width){
 const out=[],gap=Math.max(1.6,width*.28),len=width*.3;
 for(let k=1;k<line.length;k++){
  const a=line[k-1],b=line[k],l=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(!l)continue;
  const u=[(b[0]-a[0])/l,(b[1]-a[1])/l],n=[-u[1],u[0]];
  for(let s=gap/2;s<l;s+=gap){
   const p=[a[0]+u[0]*s,a[1]+u[1]*s];
   for(const side of [1,-1]){
    const e=[p[0]+n[0]*side*width/2,p[1]+n[1]*side*width/2];
    out.push(e[0],e[1],e[0]-n[0]*side*len,e[1]-n[1]*side*len);
   }
  }
 }
 return out;
}

/** A castle's dry ditches (city-castle.js), or a city's citadel's
    (cartovox-city-citadel.js): a hollow with its banks' edges ticked. */
export function ditchOps(header,style,lod,box){
 const moat=header.plan?.moat;
 const ditches=[...(header.plan?.castle?.ditches||[]),...(header.plan?.citadel?.ditches||[])]
  .map(d=>({line:(d.line||[]).map(asPoint).filter(finite),width:Number(d.width_m)||9,wet:!!d.wet}))
  .concat(moat?.kind==='dry'&&Array.isArray(moat.line)?[{line:moat.line.map(asPoint).filter(finite),width:Number(moat.width_m)||10,wet:false}]:[])
  .filter(d=>d.line.length>=2&&meets(boxOf(d.line,d.width),box));
 if(!ditches.length)return [];
 const ops=[];
 for(const d of ditches){
  const source={rings:[d.line]};
  if(d.wet){
   // A water-filled moat reads as water, not as a dry bank: the same colour and edge
   // the city's river, lake and shore use, so a castle town's castle sits in its moat.
   ops.push({layer:LAYERS.water,kind:'lines',stroke:style.waterEdge,width:d.width+1.4,minPx:1.6,cap:'round',source});
   ops.push({layer:LAYERS.water,kind:'lines',stroke:style.water,width:d.width,minPx:1,cap:'round',legend:'water',source});
   continue;
  }
  ops.push({layer:LAYERS.banks,kind:'lines',stroke:mix(style.land,style.ink,.4),width:d.width+1,minPx:1.4,cap:'round',source});
  ops.push({layer:LAYERS.banks,kind:'lines',stroke:mix(style.land,style.road,.5),width:d.width,minPx:1,cap:'round',source});
  if(lod!=='overview')ops.push({layer:LAYERS.banks,kind:'lines',stroke:mix(style.land,style.ink,.3),width:.3,minPx:.5,alpha:.85,source:{segments:Float32Array.from(ditchTicks(d.line,d.width))}});
 }
 return ops;
}

/**
 * Ships riding at anchor in each harbour's basin, all swung the same way to the wind as
 * ships at anchor are: out from the harbour's shore along its heading, a few to a small
 * port and more to a great one, each on open water clear of the moles. Frame metres;
 * `box` bounds them all.
 */
export function anchoredShips(header,field){
 const out={hulls:[],decks:[],masts:[],yards:[],box:[0,0,0,0]};
 const people=header.population?.target||header.population?.placed||0;
 const many=people>=100000?6:people>=40000?4:people>=10000?3:2;
 const moleLines=[];
 for(const h of header.plan?.harbours||[])for(const key of ['moles','piers'])for(const m of h[key]||[])if(Array.isArray(m))moleLines.push(m.map(asPoint).filter(finite));
 const clearOfMoles=p=>moleLines.every(line=>line.every((q,i)=>!i||segDistance(p,line[i-1],q)>9));
 const all=[];
 for(const h of header.plan?.harbours||[]){
  const at=asPoint(h.point),heading=Number(h.heading_rad);
  if(!finite(at)||!Number.isFinite(heading))continue;
  const d=[Math.cos(heading),Math.sin(heading)],side=[-d[1],d[0]],wind=heading+.5;
  const along=[Math.cos(wind),Math.sin(wind)];
  // Ships tied up along each pier, bow out, one to a side where the water holds them.
  for(const [k,pier] of (h.piers||[]).entries()){
   const a=asPoint(pier[0]),b=asPoint(pier[1]);
   if(!finite(a)||!finite(b))continue;
   const l=Math.hypot(b[0]-a[0],b[1]-a[1]);
   if(l<30)continue;
   const u=[(b[0]-a[0])/l,(b[1]-a[1])/l],v=[-u[1],u[0]];
   for(const s of [1,-1]){
    const r=hash32(k,s+2,Math.round(a[0]),0x91e5);
    if(r%4===3)continue;
    const len=Math.min(l*.7,16+r%12),w=len*.27,off=(Number(h.mole_m)||8)*.35+w/2+1.5,t=l*(.45+((r>>8)%20)/100);
    const c=[a[0]+u[0]*t+v[0]*s*off,a[1]+u[1]*t+v[1]*s*off];
    if(!field.isWet([c[0]+u[0]*len/2,c[1]+u[1]*len/2])||!field.isWet([c[0]-u[0]*len/2,c[1]-u[1]*len/2]))continue;
    all.push(c);
    vessel(out,c,u,len,w,1+(len>=20)+(len>=24));
   }
  }
  let made=0;
  for(let k=0;k<many*4&&made<many;k++){
   const r=hash32(k,Math.round(at[0]),Math.round(at[1]),0x5a11);
   const out_=18+(r%60),cross=((r>>8)%61)-30,c=[at[0]+d[0]*out_+side[0]*cross,at[1]+d[1]*out_+side[1]*cross];
   const len=16+(r>>16)%12,w=len*.27;
   const ends=[[c[0]+along[0]*len*.6,c[1]+along[1]*len*.6],[c[0]-along[0]*len*.6,c[1]-along[1]*len*.6],[c[0]+along[1]*w,c[1]-along[0]*w],[c[0]-along[1]*w,c[1]+along[0]*w]];
   if(!ends.every(p=>field.isWet(p))||!clearOfMoles(c)||all.some(q=>Math.hypot(q[0]-c[0],q[1]-c[1])<len*1.2))continue;
   all.push(c);made++;
   vessel(out,c,along,len,w,1+(len>=20)+(len>=24));
  }
 }
 if(all.length)out.box=boxOf(all,40);
 return out;
}

/**
 * Operations for the plan's own works inside `box`: walls, towers, gates, bridges,
 * harbour moles, arterials and landmark symbols. doc: {header, chunks (indexed views)}.
 */
export function paintWorks(doc,style,lod,box,cache={}){
 const header=doc.header,ops=[],overview=lod==='overview',close=lod==='buildings'||lod==='full';
 // Arterials the plan carries as their own lines, under the streets.
 // (A city planned by districts draws them from its network chunk, cartovox-city-paint.js.)
 const art=doc.chunks?.has?.('arterials')?null:header.plan?.arterials;
 if(art&&Array.isArray(art.edges)&&art.edges.length){
  const nodes=art.nodes||[];
  const lines=art.edges.map(e=>Array.isArray(e.points)?e.points.map(asPoint):[asPoint(nodes[e.a]),asPoint(nodes[e.b])]).filter(l=>l.length>=2&&l.every(finite)&&meets(boxOf(l,20),box));
  if(lines.length){
   ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.roadEdge,width:9,minPx:2.4,cap:'round',source:{rings:lines}});
   ops.push({layer:LAYERS.streets,kind:'lines',stroke:style.road,width:7,minPx:1.6,cap:'round',legend:'arterials',source:{rings:lines}});
  }
 }

 if(!cache.walls){
  const walls=[],crossings=[];
  for(const whole of wallLines(header)){
   const gates=inferGates(whole,[...doc.chunks.values()]);
   // A bastioned wall's ditch is its own water; cutting the wall at the moat would
   // break one continuous trace into dashes. Keep the whole outline.
   const split=whole.bastioned?{runs:[whole],crossings:[]}:wallOverWater(whole,doc.field);
   crossings.push(...split.crossings.map(c=>({...c,width:whole.width})));
   for(const wall of split.runs){
    // Each run keeps the gates on its own line; a gate in the water is no gate.
    wall.gateAt=split.runs.length===1&&wall===whole?gates:gates.filter(g=>!doc.field?.isWet?.(g)&&wall.points.some((p,k)=>k&&segDistance(g,wall.points[k-1],p)<wall.width*2));
    wall.towers=wall.ownTowers?[]:towersOf(wall,wall.gateAt,65);
    // A tower on each bank, where the wall meets the water.
    for(const end of wall.boom||[])if(!wall.towers.some(t=>Math.hypot(t[0]-end[0],t[1]-end[1])<wall.width*2))wall.towers.push(end);
    walls.push(wall);
   }
  }
  cache.walls=walls;
  cache.waterGates=crossings;
 }
 ops.push(...ditchOps(header,style,lod,box));
 // The bastioned enceinte is the wall line itself; its bastions are solid masses and
 // its ravelins filled triangles in the ditch. The glacis is a pale open band beyond
 // the counterscarp, with no field or block on it.
 const masses=workMasses(header);
 cache.masses=masses;
 const bands=[];
 for(const w of header.plan?.walls||[])if(w.trace==='bastioned'){
  const band=glacisBand(w);
  if(band)bands.push(band);
 }
 if(bands.length){
  ops.push({layer:LAYERS.fields,kind:'polygons',fill:mix(style.land,style.paper,.55),source:{rings:bands}});
  const edge=[];for(const w of header.plan?.walls||[])if(w.trace==='bastioned'&&w.glacis?.outer)edge.push(w.glacis.outer);
  if(edge.length)ops.push({layer:LAYERS.fields,kind:'lines',stroke:mix(style.land,style.ink,.18),width:.5,minPx:.55,alpha:.8,source:{rings:edge}});
 }
 const bastions=masses.filter(m=>m.kind==='bastion');
 const bastionMasses=bastions.map(m=>m.ring).filter(r=>meets(boxOf(r,10),box));
 const ravelinMasses=masses.filter(m=>m.kind==='ravelin').map(m=>m.ring).filter(r=>meets(boxOf(r,10),box));
 if(bastionMasses.length)ops.push({layer:LAYERS.walls,kind:'polygons',fill:style.wall,source:{rings:bastionMasses}});
 // The top of each bastion is an earth terreplein, reached from the town by a short
 // ramp at the gorge. At Blocks the platform and ramp stay quiet flat fills; the guns
 // are marks for the closer views only.
 const terrepleins=bastions.map(m=>m.terreplein).filter(r=>r&&meets(boxOf(r,10),box));
 const ramps=bastions.map(m=>m.ramp).filter(r=>r&&meets(boxOf(r,10),box));
 if(terrepleins.length)ops.push({layer:LAYERS.walls,kind:'polygons',fill:mix(style.land,style.paper,.35),source:{rings:terrepleins}});
 if(ramps.length&&!overview){
  ops.push({layer:LAYERS.walls,kind:'polygons',fill:style.road,source:{rings:ramps}});
  ops.push({layer:LAYERS.walls,kind:'polygons',stroke:style.wallInk,width:.35,minPx:.5,alpha:.7,source:{rings:ramps}});
 }
 if(close){
  const points=[];
  for(const m of bastions)for(const p of m.guns||[]){
   if(!meets(boxOf([p],8),box))continue;
   points.push(p[0],p[1],1.5);
  }
  if(points.length)ops.push({layer:LAYERS.walls,kind:'circles',fill:style.wallInk,stroke:style.ink,width:.25,minPx:.35,source:{points:Float32Array.from(points)}});
 }
 if(ravelinMasses.length)ops.push({layer:LAYERS.walls,kind:'polygons',fill:style.wall,stroke:style.wallInk,width:.7,minPx:.8,source:{rings:ravelinMasses}});
 const walls=cache.walls.filter(w=>meets(w.box,box));
 if(walls.length){
  const forms=style.forms||{};
  const closed=walls.filter(w=>w.closed).map(w=>w.points),open=walls.filter(w=>!w.closed).map(w=>w.points);
  for(const [kind,rings] of [['polygons',closed],['lines',open]]){
   if(!rings.length)continue;
   const width=walls[0].width*({palisade:.65,earth:1.5,hedge:1.2}[forms.walls]||1);
   const sun=lightOf(doc.light);
   if(close&&sun.shadows){
    const d=Math.min(4,3*(doc.mpp||1));
    ops.push({layer:LAYERS.shadows,kind,stroke:style.shadow,width:width+3,alpha:.72,source:{rings}});
    ops.push({layer:LAYERS.shadows,kind,stroke:style.shadow,width:width+2,alpha:.65,
     offset:sun.cast.map(v=>d*v),source:{rings}});
   }
   ops.push({layer:LAYERS.walls,kind,stroke:style.wallInk,width:width+1.6,minPx:overview?3.4:3,source:{rings}});
   ops.push({layer:LAYERS.walls,kind,stroke:style.wall,width,minPx:overview?1.8:1.8,legend:'walls',source:{rings}});
  }
  if(!overview){
   const towers=[],gates=[],passages=[],posts=[];
   for(const wall of walls){
    const w=wall.width;
    for(const p of wall.towers){
     if(forms.towers==='square'||forms.towers==='timber'){
      const side=w*(forms.towers==='timber'?1.55:2.1);
      gates.push(rect(p,wallBearing(wall,p),side,side));
     }else towers.push(p[0],p[1],w*1.05);
    }
    if(close&&forms.walls==='palisade'){
     // Each run starts at its post, independent of the visible tile.
     for(let i=0;i<wall.points.length-(wall.closed?0:1);i++){
      const p=wall.points[i],q=wall.points[(i+1)%wall.points.length];
      const n=Math.ceil(Math.hypot(q[0]-p[0],q[1]-p[1])/1.6);
      for(let j=0;j<n;j++)posts.push(p[0]+(q[0]-p[0])*j/n,p[1]+(q[1]-p[1])*j/n,.58);
     }
    }
    for(const g of wall.gateAt){
     const a=wallBearing(wall,g);
     const gate=forms.gates;
     if(gate==='twin'||gate==='timber'){
      const side=gate==='twin'?2.2:1.35;
      for(const sign of [-1,1]){
       const d=sign*w*(side+1)/2;
       gates.push(rect([g[0]+d*Math.cos(a),g[1]+d*Math.sin(a)],a,w*side,w*side));
      }
     }else if(gate==='pavilion'){
      gates.push(rect(g,a,w*5,w*1.9),rect(g,a,w*3.6,w*2.7));
     }else if(gate==='lintel')gates.push(rect(g,a,w*3.8,w*1.2));
     else gates.push(rect(g,a,w*3.4,w*2.6));
     passages.push(rect(g,a+Math.PI/2,wall.width*2.8,Math.max(3,wall.width*.8)));
    }
   }
   if(posts.length)ops.push({layer:LAYERS.walls,kind:'circles',fill:style.wallInk,source:{points:Float32Array.from(posts)}});
   if(towers.length)ops.push({layer:LAYERS.walls,kind:'circles',fill:style.wall,stroke:style.wallInk,width:.7,minPx:.8,source:{points:Float32Array.from(towers)}});
   // Where a wall meets the water: a broad tower on each bank and, across a river or a
   // narrow neck of a lake, the chain hung between them.
   const booms=[],links=[],chains=[];
   for(const c of cache.waterGates||[]){
    if(!meets(boxOf([c.a,c.b],20),box))continue;
    booms.push(c.a[0],c.a[1],c.width*1.7,c.b[0],c.b[1],c.width*1.7);
    if(!c.chain)continue;
    chains.push([c.a,c.b]);
    const l=Math.hypot(c.b[0]-c.a[0],c.b[1]-c.a[1]),n=Math.max(2,Math.floor(l/2.2));
    for(let k=1;k<n;k++)links.push(c.a[0]+(c.b[0]-c.a[0])*k/n,c.a[1]+(c.b[1]-c.a[1])*k/n,.55);
   }
   if(chains.length){
    ops.push({layer:LAYERS.walls,kind:'lines',stroke:style.wallInk,width:.3,minPx:.6,alpha:.8,legend:'watergates',source:{rings:chains}});
    if(close)ops.push({layer:LAYERS.walls,kind:'circles',stroke:style.wallInk,width:.25,minPx:.4,source:{points:Float32Array.from(links)}});
   }
   if(booms.length)ops.push({layer:LAYERS.walls,kind:'circles',fill:style.wall,stroke:style.wallInk,width:.9,minPx:1,source:{points:Float32Array.from(booms)}});
   if(gates.length){
    ops.push({layer:LAYERS.walls,kind:'polygons',fill:darker(style.wall,.12),stroke:style.wallInk,width:.7,minPx:.8,legend:'gates',source:{rings:gates}});
    ops.push({layer:LAYERS.walls,kind:'polygons',fill:style.road,source:{rings:passages}});
   }
   // A bastioned gate's road crosses the ditch and the ravelin on a causeway.
   const causeways=[];
   for(const wall of header.plan?.walls||[]){
    if(wall.trace!=='bastioned')continue;
    for(const gate of wall.gates||[]){
     const at=asPoint(gate.point),curtain=(wall.curtains||[]).find(c=>c.id===gate.curtain);
     if(!finite(at)||!curtain?.outward)continue;
     const span=Number(wall.ditch?.width_m)||16;
     causeways.push([at,[at[0]+curtain.outward[0]*span,at[1]+curtain.outward[1]*span]]);
    }
   }
   if(causeways.length)ops.push({layer:LAYERS.walls,kind:'lines',stroke:style.road,width:5,minPx:2,cap:'round',source:{rings:causeways}});
  }
 }

 // Bridges: a deck on piers, cutwaters upstream and down, parapets close up.
 const bridges=[...bridgeList(header),...riverCrossings(doc,cache),...lakeCrossings(doc,cache)].filter(b=>meets(boxOf([b.a,b.b],b.width+10),box));
 if(bridges.length){
  const decks=[],cut=[],parapets=[];
  for(const b of bridges){
   const dx=b.b[0]-b.a[0],dy=b.b[1]-b.a[1],l=Math.hypot(dx,dy);
   if(!l)continue;
   const angle=Math.atan2(dy,dx),mid=[(b.a[0]+b.b[0])/2,(b.a[1]+b.b[1])/2],w=b.width+2.4;
   decks.push(rect(mid,angle,l+4,w));
   const u=[dx/l,dy/l],v=[-u[1],u[0]];
   for(const side of [-1,1]){
    const off=side*(w/2-.5);
    parapets.push([[b.a[0]-u[0]*2+v[0]*off,b.a[1]-u[1]*2+v[1]*off],[b.b[0]+u[0]*2+v[0]*off,b.b[1]+u[1]*2+v[1]*off]]);
   }
   const piers=Math.max(1,Math.floor(l/14));
   for(let k=1;k<=piers;k++){
    const t=k/(piers+1),c=[b.a[0]+dx*t,b.a[1]+dy*t];
    for(const side of [-1,1]){
     const base=w/2,tip=w/2+2.6;
     cut.push([[c[0]+u[0]*1.4+v[0]*side*base,c[1]+u[1]*1.4+v[1]*side*base],[c[0]+v[0]*side*tip,c[1]+v[1]*side*tip],[c[0]-u[0]*1.4+v[0]*side*base,c[1]-u[1]*1.4+v[1]*side*base]]);
    }
   }
  }
  if(!overview)ops.push({layer:LAYERS.bridges,kind:'polygons',fill:style.stone,stroke:style.ink,width:.4,minPx:.5,source:{rings:cut}});
  ops.push({layer:LAYERS.bridges,kind:'polygons',fill:style.stone,stroke:style.ink,width:.5,minPx:.8,legend:'bridges',source:{rings:decks}});
  if(close)ops.push({layer:LAYERS.streetDetail,kind:'lines',stroke:style.ink,width:.35,minPx:.5,source:{rings:parapets}});
 }

 // Harbour moles and breakwaters, as wide as the harbour's own (mole_m); the stone
 // piers out into its basin a little narrower; the quay wall along its shore; and the
 // lighthouse on the head of its longer mole, a round tower with its lantern.
 for(const h of header.plan?.harbours||[]){
  const lines=keys=>{
   const out=[];
   for(const key of keys)for(const shape of Array.isArray(h?.[key])?h[key]:[]){
    const pts=(Array.isArray(shape)?shape:shape.points||shape.polygon||[]).map(asPoint).filter(finite);
    if(pts.length>=2&&meets(boxOf(pts,20),box))out.push(pts);
   }
   return out;
  };
  const wide=Number(h?.mole_m)||6,moles=lines(['moles','breakwaters']),piers=lines(['piers']),quays=lines(['quays']);
  if(quays.length&&!overview){
   ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.ink,width:3.4,minPx:1.2,cap:'round',source:{rings:quays}});
   ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.stone,width:2.6,minPx:.8,cap:'round',source:{rings:quays}});
  }
  for(const [set,w] of [[moles,wide],[piers,Math.max(5,wide*.6)]]){
   if(!set.length)continue;
   ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.ink,width:w+1.2,minPx:2.2,cap:'round',source:{rings:set}});
   ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.stone,width:w,minPx:1.4,cap:'round',legend:'quays',source:{rings:set}});
  }
  const light=asPoint(h?.light);
  if(finite(light)&&light[0]>=box[0]-20&&light[0]<=box[2]+20&&light[1]>=box[1]-20&&light[1]<=box[3]+20){
   const r=Math.max(4,wide*.45),rays=[];
   for(let k=0;k<8;k++){
    const a=k*Math.PI/4,c=Math.cos(a),s=Math.sin(a);
    rays.push([[light[0]+c*r*1.35,light[1]+s*r*1.35],[light[0]+c*r*2.1,light[1]+s*r*2.1]]);
   }
   if(close)ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.ink,width:.6,minPx:.6,cap:'round',alpha:.8,source:{rings:rays}});
   ops.push({layer:LAYERS.harbour,kind:'circles',fill:style.wall||style.stone,stroke:style.wallInk||style.ink,width:.9,minPx:1,source:{points:Float32Array.of(light[0],light[1],r)}});
   ops.push({layer:LAYERS.harbour,kind:'circles',fill:style.ink,source:{points:Float32Array.of(light[0],light[1],r*.38)}});
  }
 }
 if(!overview&&doc.field){
  const key='anchored',ships=cache[key]||(cache[key]=anchoredShips(header,doc.field));
  if(ships.hulls.length&&meets(ships.box,box))ops.push(...vesselOps(ships,style));
 }

 // Rows of trees down the avenues, the boulevards on old wall lines and the high roads
 // out through the newer town (cartovox-city-art-vegetation.js avenueTrees).
 if(!overview){
  if(!cache.avenues)cache.avenues=avenueTrees(header,doc.field);
  const all=cache.avenues,shown=[];
  for(let k=0;k<all.length;k+=3)if(all[k]>=box[0]&&all[k]<=box[2]&&all[k+1]>=box[1]&&all[k+1]<=box[3])shown.push(all[k],all[k+1],all[k+2]);
  if(shown.length)ops.push(...treeOps(style,Float32Array.from(shown),null,lod,doc.light,doc.mpp));
 }

 // The plan's squares: their paving, fountain or well, trees and market stalls. The
 // plan header carries the furniture, so the canvas and the 3D model use one truth.
 if(!overview){
  const squares=(header.plan?.squares||[]).filter(q=>q.furniture&&Array.isArray(q.ring)
   &&q.ring.length>=3&&meets(boxOf(q.ring,20),box));
  if(squares.length){
   const stalls=[],basins=[],spouts=[],trees=[];
   for(const square of squares){
    if(square.kind==='stadium'){
     // The running track and pitch follow the edited outline and rotation.
     const [x,y]=square.point;
     for(const [scale,fill] of [[1,style.track],[.8,style.wards.park||style.tree]]){
      const ring=square.ring.map(([u,v])=>[x+(u-x)*scale,y+(v-y)*scale]);
      ops.push({layer:LAYERS.streetDetail,kind:'polygons',role:'stadium',fill,stroke:style.paper,width:.6,minPx:.6,source:{rings:[ring]}});
     }
     continue;
    }
    const f=square.furniture;
    if(f.paving){
     ops.push({layer:LAYERS.blockDetail,kind:'polygons',role:'square-paving',fill:style.wards.market,texture:f.paving,
      alpha:.9,source:{rings:[square.ring]}});
    }
    if(f.fountain?.point){
     const [x,y]=f.fountain.point,r=Math.max(1.4,Number(f.fountain.radius)||2.2);
     basins.push(x,y,r);spouts.push(x,y,.55);
    }
    for(const tree of f.trees||[])if(meets(boxOf([tree.point],12),box))trees.push(tree.point[0],tree.point[1],tree.radius);
    for(const stall of f.stalls||[])if(meets(boxOf([stall.point],16),box))
     stalls.push(rect(stall.point,stall.angle||0,stall.width,stall.depth));
   }
   if(basins.length){
    ops.push({layer:LAYERS.symbols,kind:'circles',role:'square-fountain',fill:style.stone,stroke:style.ink,width:.25,minPx:.35,source:{points:Float32Array.from(basins)}});
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.water,stroke:style.ink,width:.15,minPx:.25,source:{points:Float32Array.from(basins.map((v,i)=>i%3===2?v*.42:v))}});
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.stone,stroke:style.ink,width:.1,minPx:.2,source:{points:Float32Array.from(spouts)}});
   }
   if(stalls.length)ops.push({layer:LAYERS.blockDetail,kind:'polygons',role:'square-stalls',fill:style.roof,stroke:style.ink,
    width:.22,minPx:.3,alpha:.92,source:{rings:stalls}});
   if(trees.length)for(const op of treeOps(style,Float32Array.from(trees),null,lod,doc.light,doc.mpp))ops.push({...op,role:'square-trees'});
  }
 }

 // Landmarks the author placed, as symbols.
 for(const l of header.intent?.landmarks||[]){
  if(!isObjectMark(l)||!l.point||!meets(boxOf([l.point],14),box))continue;
  const [x,y]=l.point;
  if(l.kind==='tree')ops.push(...treeOps(style,Float32Array.of(x,y,4),null,lod,doc.light,doc.mpp));
  else ops.push({layer:LAYERS.symbols,kind:'circles',role:l.kind,fill:style.water,stroke:l.kind==='pond'?style.waterEdge:style.stone,
   width:.6,minPx:1,source:{points:Float32Array.of(x,y,l.kind==='pond'?8:1.5)}});
 }
 const marks=landmarkList(header).filter(l=>!isObjectMark(l)).filter(l=>l.at[0]>=box[0]&&l.at[0]<=box[2]&&l.at[1]>=box[1]&&l.at[1]<=box[3]);
 if(marks.length)ops.push({layer:LAYERS.symbols,kind:'symbols',symbol:'landmark',sizePx:11,fill:style.ink,stroke:style.paper,legend:'landmark',source:{points:Float32Array.from(marks.flatMap(l=>l.at))}});

 // The survey style's grid, at a round number of metres.
 if(style.textures.paper==='grid'){
  const mpp=doc.mpp||1,steps=[25,50,100,250,500,1000,2500,5000],g=steps.find(s=>s/mpp>=90)||5000,lines=[];
  for(let x=Math.ceil(box[0]/g)*g;x<=box[2];x+=g)lines.push([[x,box[1]],[x,box[3]]]);
  for(let y=Math.ceil(box[1]/g)*g;y<=box[3];y+=g)lines.push([[box[0],y],[box[2],y]]);
  if(lines.length)ops.push({layer:LAYERS.grid,kind:'lines',stroke:'#3b78a0',width:0,minPx:.6,alpha:.28,source:{rings:lines}});
 }
 return ops;
}

/**
 * One vessel's drawing at centre c, bow toward `along`: a hull pointed at the bow and
 * square at the stern, and for a ship a lighter deck, its masts and their furled yards.
 * Added to `out` ({hulls, decks, masts, yards}). A fishing boat (len under 11 m) has a
 * single thwart amidships instead.
 */
function vessel(out,c,along,len,w,masts){
 const across=[-along[1],along[0]];
 const P=(x,y)=>[c[0]+along[0]*x+across[0]*y,c[1]+along[1]*x+across[1]*y];
 const h=len/2,b=w/2;
 // Flared bow, full beam amidships and a narrow transom. The row
 // benches and gunwales face the same way as their berth.
 out.hulls.push([P(-h,-b*.62),P(-h*.57,-b*.93),P(h*.26,-b),P(h*.73,-b*.58),P(h,0),
  P(h*.73,b*.58),P(h*.26,b),P(-h*.57,b*.93),P(-h,b*.62)]);
 if(len<11){
  out.decks.push([P(-h*.8,-b*.54),P(h*.26,-b*.68),P(h*.8,0),P(h*.26,b*.68),P(-h*.8,b*.54)]);
  for(const x of [-.44,0,.38])out.yards.push([P(h*x,-b*.8),P(h*x,b*.8)]);
  return;
 }
 out.decks.push([P(-h+.8,-b*.55),P(h-len*.3,-b*.62),P(h-1.4,0),P(h-len*.3,b*.62),P(-h+.8,b*.55)]);
 for(let k=0;k<masts;k++){
  const x=masts===1?len*.05:-h+len*(.3+.38*k/(masts-1));
  out.masts.push(...P(x,0),Math.max(.35,w*.09));
  out.yards.push([P(x,-b*1.15),P(x,b*1.15)]);
 }
}

/* A town's jetties stand this far apart along its quays, and reach the water across a
   strand up to STRAND_M from the quay street's middle. */
const JETTY_EVERY_M=34,STRAND_M=16;
/* A quay has its jetties, bollards and boats where a building stands this near it. */
const BUILT_M=45;
/* The least distance between two segments (0 where they cross). */
function segGap(a,b,c,d){
 const cross=(p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
 if(cross(a,b,c)*cross(a,b,d)<0&&cross(c,d,a)*cross(c,d,b)<0)return 0;
 return Math.min(segDistance(a,c,d),segDistance(b,c,d),segDistance(c,a,b),segDistance(d,a,b));
}

/**
 * Quays, bollards, jetties and boats along one chunk's quay streets, laid once per
 * chunk against the water the terrain field holds. Chunk-relative metres.
 */
export function chunkHarbour(chunk,field,{village=false,landings=1,works=[]}={}){
 const t=chunk.streets,[ox,oy]=chunk.origin,roles=chunk.enums['streets.role'],quay=roles.indexOf('quay');
 const out={bollards:[],jetties:[],hulls:[],decks:[],masts:[],yards:[]};
 if(quay<0)return out;
 const wet=(x,y)=>field.isWet([x+ox,y+oy]);
 if(village)return villageLanding(chunk,wet,quay,out,landings);
 // A jetty is laid from the water's edge (a metre or so up the strand) out into the
 // water, every JETTY_EVERY_M along each quay street as a whole (counted on round its
 // corners, and never nearer than seven tenths of that to another quay's), and only
 // where it stands in open water its whole length, clear of the jetties already laid
 // and of the bridges. Before, a jetty was looked for just 4 m
 // past the quay's edge: a sea quay stands back from its shore behind a strand, so no
 // port on a coast had one; and each straight piece of a river quay started its own
 // count, so its jetties were spaced by its corners.
 const bridge=roles.indexOf('bridge'),spans=[];
 for(let i=0;i<t.count;i++)if(t.role[i]===bridge)for(let v=t.offsets[i];v+1<t.offsets[i+1];v++)spans.push([[t.coords[2*v],t.coords[2*v+1]],[t.coords[2*v+2],t.coords[2*v+3]]]);
 // A harbour's moles and stone piers (frame metres) are kept clear like the bridges.
 const stone=[];
 for(const line of works)for(let k=1;k<line.length;k++){
  const a=asPoint(line[k-1]),b=asPoint(line[k]);
  if(finite(a)&&finite(b))stone.push([[a[0]-ox,a[1]-oy],[b[0]-ox,b[1]-oy]]);
 }
 const laid=[];
 const clear=(p,q)=>laid.every(([c,d])=>segGap(p,q,c,d)>4)&&spans.every(([c,d])=>segGap(p,q,c,d)>6)&&stone.every(([c,d])=>segGap(p,q,c,d)>12);
 // A quay works where the town stands behind it: a lake town's quay round the far shore
 // of its mere, through the fields, had a jetty every 34 m and boats tied up along it.
 // Buildings by 20 m cells; a point is built up with a building's corner within BUILT_M.
 const built=new Set(),b=chunk.buildings,cellOf=(x,y)=>`${Math.floor(x/20)}|${Math.floor(y/20)}`;
 for(let i=0;i<(b?.count||0);i++){const v=b.offsets[i];built.add(cellOf(b.coords[2*v],b.coords[2*v+1]));}
 const town=p=>{
  const cx=Math.floor(p[0]/20),cy=Math.floor(p[1]/20),r=Math.ceil(BUILT_M/20);
  for(let dy=-r;dy<=r;dy++)for(let dx=-r;dx<=r;dx++)if(built.has(`${cx+dx}|${cy+dy}`))return true;
  return false;
 };
 for(let i=0;i<t.count;i++){
  if(t.role[i]!==quay)continue;
  const half=t.width[i]/2;
  let walked=0;
  for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
   const a=[t.coords[2*v],t.coords[2*v+1]],b=[t.coords[2*v+2],t.coords[2*v+3]],l=Math.hypot(b[0]-a[0],b[1]-a[1]);
   const from=walked;walked+=l;
   if(l<6)continue;
   const u=[(b[0]-a[0])/l,(b[1]-a[1])/l];
   // The side the water is on, and how far out from the street's middle it begins.
   const shore=(c,n)=>{for(let e=half;e<=half+STRAND_M;e+=.5)if(wet(c[0]+n[0]*e,c[1]+n[1]*e))return e;return null;};
   const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
   let n=[-u[1],u[0]];
   if(shore(mid,n)===null){n=[-n[0],-n[1]];if(shore(mid,n)===null)continue;}
   if(!town(a)&&!town(mid)&&!town(b))continue;
   for(let s=4;s<l;s+=9)out.bollards.push(a[0]+u[0]*s+n[0]*(half+.9),a[1]+u[1]*s+n[1]*(half+.9),.38);
   for(let k=Math.ceil((from-14)/JETTY_EVERY_M);14+k*JETTY_EVERY_M<from+l;k++){
    const s=14+k*JETTY_EVERY_M-from;
    if(s<3||s+3>l)continue;
    const h=hash32(t.serial[i],k);
    const c=[a[0]+u[0]*s,a[1]+u[1]*s],edge=shore(c,n);
    if(edge===null)continue;
    // Out a third of the open water at most: a river's jetties reached most of the way
    // across it.
    let water=0;
    while(water<60&&wet(c[0]+n[0]*(edge+water+2),c[1]+n[1]*(edge+water+2)))water+=2;
    const reach=Math.min(14+(h%7),water/3);
    if(reach<6)continue;
    let open=true;
    for(let d=edge+1;d<=edge+reach+4&&open;d+=2)open=wet(c[0]+n[0]*d,c[1]+n[1]*d);
    const root=Math.max(half,edge-1.5),p=[c[0]+n[0]*root,c[1]+n[1]*root],q=[c[0]+n[0]*(edge+reach),c[1]+n[1]*(edge+reach)];
    if(!open||!clear(p,q)||laid.some(([r])=>Math.hypot(r[0]-p[0],r[1]-p[1])<JETTY_EVERY_M*.7))continue;
    laid.push([p,q]);
    const length=edge+reach-root,base=[c[0]+n[0]*(root+length/2),c[1]+n[1]*(root+length/2)],tip=[c[0]+n[0]*(edge+reach/2),c[1]+n[1]*(edge+reach/2)],angle=Math.atan2(n[1],n[0]);
    out.jetties.push(rect(base,angle,length,2.6));
    // A boat tied up beside most jetties, bow out, and now and then one each side.
    if(h%3!==2){
     const side=(h>>3)%2?1:-1,len=6+(h>>5)%5;
     vessel(out,[tip[0]+u[0]*side*3,tip[1]+u[1]*side*3],n,len,2.3+((h>>9)%3)*.2,0);
     if(h%5===0)vessel(out,[tip[0]-u[0]*side*3,tip[1]-u[1]*side*3],n,len-1,2.2,0);
    }
   }
   // Moored alongside the quay between the jetties: fishing boats and, where the water is
   // wide enough, a ship of one to three masts, bow and stern lines to the bollards.
   for(let s=31;s+9<l;s+=34){
    const h=hash32(t.serial[i],v,Math.round(s),0xb0a7);
    if(h%4===3)continue;
    const ship=h%3===0,len=ship?14+(h>>4)%11:6+(h>>4)%4,w=ship?len*.27:2.2+((h>>8)%3)*.2;
    if(s+len/2>l||s-len/2<0)continue;
    const at=[a[0]+u[0]*s,a[1]+u[1]*s],edge=shore(at,n);
    if(edge===null)continue;
    const off=edge+w/2+.5,c=[at[0]+n[0]*off,at[1]+n[1]*off];
    if(!wet(c[0]+n[0]*(w/2+(ship?6:2)),c[1]+n[1]*(w/2+(ship?6:2)))||!wet(c[0]+u[0]*len/2,c[1]+u[1]*len/2)||!wet(c[0]-u[0]*len/2,c[1]-u[1]*len/2))continue;
    if(!clear([c[0]-u[0]*len/2,c[1]-u[1]*len/2],[c[0]+u[0]*len/2,c[1]+u[1]*len/2]))continue;
    const dir=(h>>12)%2?u:[-u[0],-u[1]];
    vessel(out,c,dir,len,w,ship?1+(len>=18)+(len>=22):0);
   }
  }
 }
 return out;
}

/*
 * A village's landing on its lake or sea: a village has no harbour, but where its strand
 * runs nearest its middle (its green, else its blocks' middle) a stone slipway runs down
 * into the water with a short timber landing stage beside it, a boat or two tied up at
 * the stage and a few more drawn up on the strand either side, bows to the water. The
 * quays every 34 m a town's waterfront has, jetty after jetty along the whole strand,
 * were a port's.
 */
function villageLanding(chunk,wet,quay,out,landings=1){
 const t=chunk.streets,b=chunk.blocks,wards=chunk.enums['blocks.ward'],green=wards.indexOf('green');
 let sx=0,sy=0,n=0;
 for(const only of [true,false]){
  for(let i=0;i<b.count;i++){
   if(only&&b.ward[i]!==green)continue;
   for(let v=b.offsets[i];v<b.offsets[i+1];v++){sx+=b.coords[2*v];sy+=b.coords[2*v+1];n++;}
  }
  if(n)break;
 }
 if(!n)return out;
 const middle=[sx/n,sy/n];
 // The stretch of strand nearest the middle with open water off it (and, in a fishing
 // village, the next nearest ones apart from it: a landing for each part of its shore).
 const stretches=[];
 for(let i=0;i<t.count;i++){
  if(t.role[i]!==quay)continue;
  const half=t.width[i]/2;
  for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
   const a=[t.coords[2*v],t.coords[2*v+1]],z=[t.coords[2*v+2],t.coords[2*v+3]],l=Math.hypot(z[0]-a[0],z[1]-a[1]);
   if(l<10)continue;
   const u=[(z[0]-a[0])/l,(z[1]-a[1])/l],mid=[(a[0]+z[0])/2,(a[1]+z[1])/2];
   let nrm=[-u[1],u[0]];
   if(!wet(mid[0]+nrm[0]*(half+20),mid[1]+nrm[1]*(half+20))){nrm=[-nrm[0],-nrm[1]];if(!wet(mid[0]+nrm[0]*(half+20),mid[1]+nrm[1]*(half+20)))continue;}
   const d=Math.hypot(mid[0]-middle[0],mid[1]-middle[1]);
   stretches.push({d,mid,u,n:nrm,half,l,h:hash32(t.serial[i],v),order:stretches.length});
  }
 }
 stretches.sort((p,q)=>p.d-q.d||p.order-q.order);
 const chosen=[];
 for(const c of stretches){
  if(chosen.length>=landings)break;
  if(chosen.every(o=>Math.hypot(o.mid[0]-c.mid[0],o.mid[1]-c.mid[1])>=LANDING_APART_M))chosen.push(c);
 }
 for(const best of chosen)landing(best,wet,out);
 return out;
}

/* Landings in a fishing village stand at least this far apart along its shore. */
const LANDING_APART_M=70;

/* One village landing on a stretch of strand: a slipway, a stage with boats tied up at
   it, boats drawn up on the strand. */
function landing(best,wet,out){
 const {mid,u,n:nrm,half,l,h}=best,angle=Math.atan2(nrm[1],nrm[0]);
 // Where the water begins off the strand.
 let edge=half;while(edge<half+14&&!wet(mid[0]+nrm[0]*edge,mid[1]+nrm[1]*edge))edge+=.5;
 const at=(along,off)=>[mid[0]+u[0]*along+nrm[0]*off,mid[1]+u[1]*along+nrm[1]*off];
 // The slipway: from the street's edge down into the water.
 const slip=edge-half+6;
 out.jetties.push(rect(at(0,half+slip/2),angle,slip,4.2));
 // The landing stage beside it, out to a boat's depth of water.
 const side=h%2?1:-1,reach=10+(h>>3)%6;
 out.jetties.push(rect(at(side*7,edge+reach/2-1),angle,reach,2.4));
 // A boat tied up each side of it.
 for(const s of [side,-side]){
  const c=at(side*7+s*2.6,edge+reach*.6);
  if(wet(c[0],c[1]))vessel(out,c,nrm,5.5+(h>>(7+s))%3,2.1,0);
 }
 // Boats drawn up on the strand, half out of the water, a few metres apart.
 const spots=[-side*6.5,-side*11,side*12.5,side*17].filter(s=>Math.abs(s)+3<l/2+12);
 for(const [k,s] of spots.entries()){
  if((h>>(10+k))%4===3)continue;
  const len=4.6+((h>>(14+k))%3)*.5,c=at(s,edge+.4);
  if(!wet(c[0]+nrm[0]*len*.45,c[1]+nrm[1]*len*.45))continue;
  vessel(out,c,nrm,len,1.9,0);
 }
 for(const s of [-2.6,2.6])out.bollards.push(...at(s,half+.9),.38);
 return out;
}

/* The operations that draw vessels ({hulls, decks, masts, yards}), relative to `origin`. */
function vesselOps(v,style,origin=[0,0]){
 const ops=[];
 if(!v.hulls.length)return ops;
 ops.push({layer:LAYERS.harbour,kind:'polygons',stroke:style.waterLight,width:.65,alpha:.65,source:{rings:v.hulls,origin}});
 ops.push({layer:LAYERS.harbour,kind:'polygons',fill:style.boat,stroke:style.ink,width:.25,minPx:.4,source:{rings:v.hulls,origin}});
 if(v.decks.length)ops.push({layer:LAYERS.harbour,kind:'polygons',fill:mix(style.boat,style.timber,.55),source:{rings:v.decks,origin}});
 if(v.yards.length)ops.push({layer:LAYERS.harbour,kind:'lines',stroke:style.ink,width:.3,minPx:.4,cap:'round',alpha:.8,source:{rings:v.yards,origin}});
 if(v.masts.length)ops.push({layer:LAYERS.harbour,kind:'circles',fill:style.ink,source:{points:Float32Array.from(v.masts),origin}});
 return ops;
}

export function harbourOps(harbour,style,lod,origin){
 const ops=[];
 if(lod==='overview')return ops;
 if(harbour.jetties.length)ops.push({layer:LAYERS.harbour,kind:'polygons',fill:style.timber,stroke:style.ink,width:.3,minPx:.5,legend:'quays',source:{rings:harbour.jetties,origin}});
 if(lod!=='blocks')ops.push(...vesselOps(harbour,style,origin));
 if(harbour.bollards.length&&lod==='full')ops.push({layer:LAYERS.streetDetail,kind:'circles',fill:mix(style.ink,style.stone,.3),source:{points:Float32Array.from(harbour.bollards),origin}});
 return ops;
}
