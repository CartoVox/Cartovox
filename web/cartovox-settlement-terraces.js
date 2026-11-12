/* SPDX-License-Identifier: MIT. Terraced plots on steep ground (F-4d).

   On a slope of 1 in 20 or more a plot whose ground falls 1.5 m or more across it
   is levelled, as builders on a hillside did: the house stands on a level terrace,
   and where the ground beyond it rises or falls another 1.5 m the garden is a
   terrace of its own behind a retaining wall. Neighbouring plots stand at their own
   levels, so where two of them meet along the contour, one above the other, the
   step between them is a retaining wall too. Walls are drawn only along the
   contour (within 35 degrees of it), only where the step is 0.75 m or more, and
   never across a house: a house always stands wholly on its own terrace.

   Each terrace is cut and filled: uphill of where the ground stands at its level the
   hill is dug away, downhill of it the terrace is made up with that spoil, so a
   terrace is drawn as its cut and its fill (`terrace` areas, with their depth and
   volume), and the plan's figures say how much earth was moved.

   The levels come from the sheet's height model (cartovox-settlement-terrain.js),
   so they are as illustrative as it is. */
import {slopeAt,STEEP_GROUND} from './cartovox-settlement-terrain.js';
import * as Det from './cartovox-settlement-math.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
// A figure as the reader's language writes it (web/formatting.js): an
// English interface keeps the device's own, as toLocaleString() wrote it.
const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
  ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

export const TERRACE_MIN_DROP=1.5;
export const TERRACE_STEP=.75;
export const CONTOUR_TOLERANCE_DEG=35;
/* A house's terrace reaches 1.5 m past its walls before a garden wall. */
const HOUSE_MARGIN=1.5;

const signedArea=ring=>{let s=0;for(let i=0,j=ring.length-1;i<ring.length;j=i++)s+=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];return s/2;};
function inside([x,y],ring){let r=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])r=!r;}return r;}
const centroidOf=ring=>{let x=0,y=0;for(const p of ring){x+=p[0];y+=p[1];}return [x/ring.length,y/ring.length];};
const round=v=>Math.round(v*1000)/1000;

/* The pieces of the line {p : (p - c) . g = u} that lie inside a ring. */
function chordAt(ring,c,g,u){
 const t=[-g[1],g[0]],hits=[];
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],ua=(a[0]-c[0])*g[0]+(a[1]-c[1])*g[1]-u,ub=(b[0]-c[0])*g[0]+(b[1]-c[1])*g[1]-u;
  if((ua>0)===(ub>0)||ua===ub)continue;
  const k=ua/(ua-ub),p=[a[0]+(b[0]-a[0])*k,a[1]+(b[1]-a[1])*k];hits.push({p,s:(p[0]-c[0])*t[0]+(p[1]-c[1])*t[1]});
 }
 hits.sort((p,q)=>p.s-q.s);
 const out=[];for(let i=0;i+1<hits.length;i+=2)out.push([hits[i].p,hits[i+1].p]);
 return out;
}

/**
 * Terraces for the plots of a town. `lots` are the plan's plots ({id, ring}),
 * `houses` maps a plot's id to the footprint standing on it, `height` is the
 * sheet's ground height(p). Returns {walls: [{points, drop_m}], terraced, garden}: every wall
 * runs with its lower ground on its right.
 */
export function terracePlots(lots,ground,{houses=new Map()}={}){
 // Neighbouring plots share their corners, so each point's height is taken once.
 const known=new Map(),height=p=>{const k=Math.round(p[0]*100)+','+Math.round(p[1]*100);let h=known.get(k);if(h===undefined){h=ground(p);known.set(k,h);}return h;};
 const plots=[];
 for(const lot of lots){
  const ring=lot.ring;if(!ring||ring.length<3)continue;
  const c=centroidOf(ring),slope=slopeAt(height,c);
  if(slope<STEEP_GROUND)continue;
  const heights=ring.map(height),drop=Math.max(...heights)-Math.min(...heights);
  if(drop<TERRACE_MIN_DROP)continue;
  // Uphill, from the ground at the plot's middle.
  const dx=height([c[0]+1,c[1]])-height([c[0]-1,c[1]]),dy=height([c[0],c[1]+1])-height([c[0],c[1]-1]),l=Det.hypot(dx,dy)||1,g=[dx/l,dy/l];
  const u=p=>(p[0]-c[0])*g[0]+(p[1]-c[1])*g[1],us=ring.map(u),lo=Math.min(...us),hi=Math.max(...us);
  const house=houses.get(lot.id);
  const band=house?[Math.min(...house.map(u))-HOUSE_MARGIN,Math.max(...house.map(u))+HOUSE_MARGIN]:[lo,hi];
  const level=house?house.reduce((s,p)=>s+height(p),0)/house.length:height(c);
  // The garden above or below the house is its own terrace where the ground there
  // stands another 1.5 m from the house's level.
  const cuts=[];
  const along=v=>height([c[0]+g[0]*v,c[1]+g[1]*v]);
  if(house&&band[1]<hi&&along((band[1]+hi)/2)-level>=TERRACE_MIN_DROP)cuts.push({at:band[1],level:along((band[1]+hi)/2)});
  if(house&&band[0]>lo&&level-along((band[0]+lo)/2)>=TERRACE_MIN_DROP)cuts.push({at:band[0],level:along((band[0]+lo)/2),below:true});
  plots.push({lot,ring,c,g,u,band,level,cuts,lo,hi,along,ground:height,ccw:signedArea(ring)>0,
   levelAt:p=>{const v=u(p);for(const cut of cuts){if(cut.below?v<cut.at:v>cut.at)return cut.level;}return level;}});
 }
 if(!plots.length)return {walls:[],terraced:0,garden:0,earthworks:[]};
 const byId=new Map(plots.map(p=>[p.lot.id,p]));
 // Every plot, terraced or not, can be the neighbour across a wall.
 const CELL=24,grid=new Map(),key=(i,j)=>i+','+j;
 for(const lot of lots){if(!lot.ring||lot.ring.length<3)continue;const xs=lot.ring.map(p=>p[0]),ys=lot.ring.map(p=>p[1]);
  for(let i=Math.floor(Math.min(...xs)/CELL);i<=Math.floor(Math.max(...xs)/CELL);i++)for(let j=Math.floor(Math.min(...ys)/CELL);j<=Math.floor(Math.max(...ys)/CELL);j++){const k=key(i,j);if(!grid.has(k))grid.set(k,[]);grid.get(k).push(lot);}}
 const plotAt=(p,not)=>(grid.get(key(Math.floor(p[0]/CELL),Math.floor(p[1]/CELL)))||[]).find(lot=>lot!==not&&inside(p,lot.ring));
 const walls=[];let garden=0;
 const tolerance=Det.sin(CONTOUR_TOLERANCE_DEG*Math.PI/180);
 for(const plot of plots){
  const {ring,g,ccw}=plot;
  for(let i=0;i<ring.length;i++){
   const a=ring[i],b=ring[(i+1)%ring.length],len=Det.hypot(b[0]-a[0],b[1]-a[1]);if(len<1)continue;
   const d=[(b[0]-a[0])/len,(b[1]-a[1])/len];
   if(Math.abs(d[0]*g[0]+d[1]*g[1])>tolerance)continue;
   // Outward: to the right of a counter-clockwise ring's sides.
   const n=ccw?[d[1],-d[0]]:[-d[1],d[0]];
   const steps=Math.max(1,Math.round(len/2)),run=[];
   const flush=()=>{if(run.length<2)return;const first=run[0],last=run.at(-1);
    const from=Math.max(0,first.t-.5/steps),to=Math.min(1,last.t+.5/steps),p0=[a[0]+(b[0]-a[0])*from,a[1]+(b[1]-a[1])*from],p1=[a[0]+(b[0]-a[0])*to,a[1]+(b[1]-a[1])*to];
    walls.push({points:[p0,p1],drop_m:Math.abs(run.reduce((s,x)=>s+x.step,0)/run.length)});run.length=0;};
   for(let k=0;k<steps;k++){
    const t=(k+.5)/steps,q=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t],probe=[q[0]+n[0]*.75,q[1]+n[1]*.75];
    const other=plotAt(probe,plot.lot),terraced=other&&byId.get(other.id);
    let step=null;
    if(other){const mine=plot.levelAt([q[0]-n[0]*.75,q[1]-n[1]*.75]),theirs=terraced?terraced.levelAt(probe):height(probe);step=mine-theirs;
     // Each wall once: drawn by the upper of two terraced plots.
     if(Math.abs(step)<TERRACE_STEP||terraced&&step<0)step=null;}
    if(step===null){flush();continue;}
    run.push({t,step});
   }
   flush();
  }
  // The garden terraces' own walls, across the plot along the contour.
  for(const cut of plot.cuts){
   for(const points of chordAt(ring,plot.c,g,cut.at)){walls.push({points,drop_m:Math.abs(cut.level-plot.level)});garden++;}
  }
 }
 // Terraces step down with the ground, so each wall is turned to have the lower
 // ground on its right (the side its ticks are drawn on).
 for(const w of walls){const [p,q]=w.points,l=Det.hypot(q[0]-p[0],q[1]-p[1])||1,m=[(p[0]+q[0])/2,(p[1]+q[1])/2],r=[(q[1]-p[1])/l,-(q[0]-p[0])/l];
  if(height([m[0]+r[0],m[1]+r[1]])>height([m[0]-r[0],m[1]-r[1]]))w.points=[q,p];}
 return {walls:chain(walls),terraced:plots.length,garden,earthworks:plots.flatMap(earthworks)};
}

/* The ring clipped to the band a <= u <= b across the plot (u measured uphill). */
function slab(ring,u,a,b){
 const clip=(pts,keep,cross)=>{const out=[];for(let i=0;i<pts.length;i++){const p=pts[i],q=pts[(i+1)%pts.length],kp=keep(p),kq=keep(q);
  if(kp)out.push(p);if(kp!==kq)out.push(cross(p,q));}return out;};
 const at=v=>(p,q)=>{const up=u(p),uq=u(q),k=(v-up)/(uq-up);return [p[0]+(q[0]-p[0])*k,p[1]+(q[1]-p[1])*k];};
 return clip(clip(ring,p=>u(p)>=a,at(a)),p=>u(p)<=b,at(b));
}
function areaCentroid(ring){
 let s=0,x=0,y=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){const k=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];s+=k;x+=(ring[j][0]+ring[i][0])*k;y+=(ring[j][1]+ring[i][1])*k;}
 return s?{area:Math.abs(s/2),c:[x/(3*s),y/(3*s)]}:{area:0,c:centroidOf(ring)};
}
/* Below this a cut or a fill is not drawn: the ground was only smoothed. */
export const EARTHWORK_MIN_DEPTH=.25;

/**
 * Cut and fill for one terraced plot. Each of its terraces (the house's, and a garden's
 * above or below it) is levelled where the ground stands at its level: uphill of that line
 * the hill is cut away down to the terrace, downhill of it the terrace is made up with the
 * spoil. Returns [{ring, role: 'cut'|'fill', level_m, depth_m, volume_m3}]: depth is the
 * mean depth of the cut or of the made ground, and volume is that times its area (the
 * ground under a plot is near enough a plane for the mean to sit at the centroid).
 */
function earthworks(plot){
 const {ring,u,lo,hi,along,cuts,level,ground}=plot,out=[];
 const above=cuts.find(x=>!x.below),below=cuts.find(x=>x.below);
 const terraces=[[below?below.at:lo,above?above.at:hi,level]];
 if(above)terraces.push([above.at,hi,above.level]);
 if(below)terraces.push([lo,below.at,below.level]);
 for(const [a,b,height] of terraces){
  if(!(b>a))continue;
  // Where the ground meets the terrace's level: the ground rises with u.
  let x=a,y=b;
  if(along(a)>=height)y=a;else if(along(b)<=height)x=b;
  else for(let k=0;k<24;k++){const m=(x+y)/2;if(along(m)<height)x=m;else y=m;}
  const line=(x+y)/2;
  for(const [role,from,to] of [['fill',a,line],['cut',line,b]]){
   if(!(to-from>.05))continue;
   const piece=slab(ring,u,from,to);if(piece.length<3)continue;
   const {area,c}=areaCentroid(piece),depth=Math.abs(ground(c)-height);
   if(area*depth<1||depth<EARTHWORK_MIN_DEPTH)continue;
   out.push({ring:piece.map(p=>[round(p[0]),round(p[1])]),role,level_m:Math.round(height*100)/100,depth_m:Math.round(depth*100)/100,volume_m3:Math.round(area*depth)});
  }
 }
 return out;
}

/* Walls that meet end to start are drawn as one line. */
function chain(walls){
 const k=p=>round(p[0])+','+round(p[1]),starts=new Map(),used=new Set(),out=[];
 walls.forEach((w,i)=>{const s=k(w.points[0]);if(!starts.has(s))starts.set(s,[]);starts.get(s).push(i);});
 const hasPrior=new Set(walls.map(w=>k(w.points.at(-1))));
 const order=[...walls.keys()].sort((p,q)=>(hasPrior.has(k(walls[p].points[0]))?1:0)-(hasPrior.has(k(walls[q].points[0]))?1:0)||p-q);
 for(const i of order){
  if(used.has(i))continue;used.add(i);
  const points=[...walls[i].points];let drop=walls[i].drop_m;
  for(;;){const next=(starts.get(k(points.at(-1)))||[]).find(j=>!used.has(j));if(next===undefined)break;used.add(next);points.push(...walls[next].points.slice(1));drop=Math.max(drop,walls[next].drop_m);}
  out.push({points:points.map(p=>[round(p[0]),round(p[1])]),drop_m:Math.round(drop*10)/10});
 }
 return out;
}

/** What a plan's steep ground amounts to, from its features: null on level ground. */
export function terraceReport(features){
 let walls=0,metres=0,stepped=0,cut=0,fill=0;
 for(const f of features||[]){
  const p=f.properties||{};if(p.hidden)continue;
  if(p.kind==='terrace-wall'&&f.geometry?.type==='LineString'){walls++;const c=f.geometry.coordinates;for(let i=1;i<c.length;i++)metres+=Det.hypot(c[i][0]-c[i-1][0],c[i][1]-c[i-1][1]);}
  else if(p.kind==='road'&&p.stepped)stepped++;
  else if(p.kind==='terrace'&&Number.isFinite(p.volume_m3)){if(p.role==='cut')cut+=p.volume_m3;else if(p.role==='fill')fill+=p.volume_m3;}
 }
 if(!walls&&!stepped&&!cut&&!fill)return null;
 return {version:1,terrace_walls:walls,wall_metres:Math.round(metres),stepped_lanes:stepped,cut_m3:Math.round(cut),fill_m3:Math.round(fill)};
}

/** One plain sentence for the generator's summary, or '' on level ground. */
// Its report in the reader's language (web/interface-language.js), English in a worker.
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)??key.replace(/\{(\w+)\}/g,(match,name)=>name in values?String(values[name]):match);
export function terraceSummary(report){
 if(!report)return '';
 const n=(count,one,many)=>count===1?t(one):t(many,{count:deviceNumber(count)});
 const length=report.wall_metres<1000?`${report.wall_metres} m`:`${decimalText((report.wall_metres/1000).toFixed(1))} km`;
 const walls=report.terrace_walls?t('{walls} ({length}) level the plots',{walls:n(report.terrace_walls,'1 terrace wall','{count} terrace walls'),length}):'';
 const earth=report.cut_m3||report.fill_m3?t('{cut} m³ cut from the hill makes {fill} m³ of terrace below',{cut:deviceNumber((report.cut_m3||0)),fill:deviceNumber((report.fill_m3||0))}):'';
 const lanes=report.stepped_lanes?n(report.stepped_lanes,'1 lane steeper than 1 in 6 climbs in steps','{count} lanes steeper than 1 in 6 climb in steps'):'';
 const parts=[walls,earth,lanes].filter(Boolean);
 return t('Steep ground: {parts}.',{parts:parts.length>1?t('{first}, and {last}',{first:parts.slice(0,-1).join(', '),last:parts.at(-1)}):parts[0]});
}
