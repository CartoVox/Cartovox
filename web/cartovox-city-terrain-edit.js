/* SPDX-License-Identifier: MIT
 * CartoVox city terrain edits (Delta V15, Workstream B): the author's ground.
 * docs/design/city-builder-v15.md §6B.2 is the written form.
 *
 * An edit is plain data kept in the city document (`intent.terrainEdits`); applying the
 * list in order to the site's field (a world's, or a flat one for a blank city) gives
 * the field every stage plans on. Nothing here touches a document: C wraps each op as
 * a tool and a command, A replans the districts `editBounds` says it reached.
 *
 * Ops (every coordinate in frame metres, x east, y south):
 *  - land     {polygon}: make dry ground (cuts standing water; lifts sunken ground)
 *  - water    {polygon, kind: sea|lake|pond, name?, level_m?, liquid?, depth_m?, spread?,
 *             sand?, docks?}: add standing water. A lake the Lake tool paints may hold
 *             lava, acid or magic (`liquid`), sink to `depth_m` at its deepest, with
 *             `spread` (0-1) saying how far from its shore that depth reaches, and keep
 *             sand banks or docks on its shore (cartovox-city-art-ground.js draws them)
 *  - river    {line, width_m, depth_m?, name?, reverse?}: a river, carved, downstream
 *             along `line` (or against it with `reverse`)
 *  - canal    {line, width_m, depth_m?, name?}: a canal in level pounds (locks where
 *             the ground steps; cartovox-city-water.js canalLocks)
 *  - raise / lower {centre, radius, amount_m, falloff?: smooth|linear|flat}: hill or hollow
 *  - ridge / valley {line, radius, amount_m}: a raised or sunken line
 *  - flatten  {polygon} or {centre, radius}; level_m? (default the mean), strength? 0-1
 *  - contour  {line, level_m, width_m?, falloff_m?}: set the ground to a level along a line
 *  - cliff    {line, drop_m, side: left|right}: a step down on one side of a line
 *  - heightmap {extent: [x, y, w, h], cols, rows, values, low_m, high_m, mode?: replace|add}
 *  - fill     {mode: sea|flood, level_m, kind?, point? (flood)}: standing water up to a
 *             height on the ground as the edits before it left it (fillCells)
 *
 * Presets build the polygons the coast tools offer: islandRing, peninsulaRing.
 */
import {TerrainField,cleanWaterBody,scanRing} from './cartovox-city-terrain.js';
import {hash32} from './cartovox-settlement-rng.js';
import * as Det from './cartovox-settlement-math.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export const EDIT_OPS=['land','water','river','canal','raise','lower','ridge','valley','flatten','contour','cliff','heightmap','fill','stroke'];
const STANDING=['sea','lake','pond','salt'];
/** What a painted lake holds. Water is the default and is never written down. */
export const LIQUIDS=['water','lava','acid','magic'];
const DM=10;
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));

/* ---- checking an edit ------------------------------------------------------ */

function pointList(list,min,what){
 if(!Array.isArray(list)||list.length<min||list.length>100000)throw Error(t('{label} needs at least {min} points.',{label:what,min}));
 return list.map(p=>{if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))throw Error(t('A {label} point is two numbers.',{label:what.toLowerCase()}));return [p[0],p[1]];});
}
function finite(value,lo,hi,what){if(!Number.isFinite(value)||value<lo||value>hi)throw Error(t('{label} must be {low} to {high}.',{label:what,low:lo,high:hi}));return value;}

/** A clean copy of one terrain edit, or an error saying what is wrong. */
export function cleanTerrainEdit(edit){
 if(!edit||typeof edit!=='object')throw Error(t('A terrain edit is an object.'));
 if(!EDIT_OPS.includes(edit.op))throw Error(t('Unknown terrain edit: {edit}',{edit:edit.op}));
 const out={op:edit.op};
 if(edit.id!==undefined){if(typeof edit.id!=='string'||!/^[A-Za-z0-9_.:-]{1,64}$/.test(edit.id))throw Error(t('A terrain edit has a short id.'));out.id=edit.id;}
 switch(edit.op){
  case 'stroke':
   if(!BRUSHES.includes(edit.brush))throw Error(t('Choose a terrain brush.'));
   out.brush=edit.brush;
   out.line=pointList(edit.line,1,t('A brush'));
   out.radius=finite(edit.radius,1,500,t('A brush radius'));
   out.strength=finite(edit.strength,.01,1,t('A strength'));
   out.hardness=finite(edit.hardness,0,1,t('Hardness'));
   out.seed=edit.seed>>>0;
   out.coastLock=!!edit.coastLock;
   break;
  case 'land':out.polygon=pointList(edit.polygon,3,t('Land'));break;
  case 'water':
   out.polygon=pointList(edit.polygon,3,t('Water'));
   out.kind=edit.kind??'lake';if(!STANDING.includes(out.kind))throw Error(t('Drawn standing water is sea, lake, pond or salt flat.'));
   if(out.kind==='sea'&&['ice','lava'].includes(edit.sea))out.sea=edit.sea;
   if(edit.level_m!==undefined)out.level_m=finite(edit.level_m,-1000,3000,t('A water level'));
   if(edit.liquid!==undefined&&edit.liquid!=='water'){
    if(!LIQUIDS.includes(edit.liquid))throw Error(t('A lake holds water, lava, acid or magic.'));
    out.liquid=edit.liquid;
   }
   if(edit.depth_m!==undefined)out.depth_m=finite(edit.depth_m,.2,200,t('A depth'));
   if(edit.spread!==undefined)out.spread=finite(edit.spread,0,1,t('A depth spread'));
   if(edit.sand)out.sand=true;
   if(edit.docks)out.docks=true;
   break;
  case 'river':case 'canal':
   out.line=pointList(edit.line,2,edit.op==='river'?t('A river'):t('A canal'));
   out.width_m=finite(edit.width_m,1,2000,t('A width'));
   if(edit.depth_m!==undefined)out.depth_m=finite(edit.depth_m,.2,60,t('A depth'));
   if(edit.reverse)out.reverse=true;
   break;
  case 'raise':case 'lower':
   out.centre=pointList([edit.centre],1,t('A brush'))[0];
   out.radius=finite(edit.radius,1,20000,t('A brush radius'));
   out.amount_m=finite(edit.amount_m,0,3000,t('A height'));
   out.falloff=edit.falloff??'smooth';if(!['smooth','linear','flat'].includes(out.falloff))throw Error(t('A falloff is smooth, linear or flat.'));
   break;
  case 'ridge':case 'valley':
   out.line=pointList(edit.line,2,'A '+edit.op);
   out.radius=finite(edit.radius,1,20000,t('A width'));
   out.amount_m=finite(edit.amount_m,0,3000,t('A height'));
   break;
  case 'flatten':
   if(edit.polygon!==undefined)out.polygon=pointList(edit.polygon,3,t('Flat ground'));
   else{out.centre=pointList([edit.centre],1,t('A brush'))[0];out.radius=finite(edit.radius,1,20000,t('A brush radius'));}
   if(edit.level_m!==undefined)out.level_m=finite(edit.level_m,-1000,3000,t('A level'));
   out.strength=edit.strength===undefined?1:finite(edit.strength,0,1,t('A strength'));
   break;
  case 'contour':
   out.line=pointList(edit.line,2,t('A contour'));
   out.level_m=finite(edit.level_m,-1000,3000,t('A contour level'));
   if(edit.width_m!==undefined)out.width_m=finite(edit.width_m,1,2000,t('A contour width'));
   if(edit.falloff_m!==undefined)out.falloff_m=finite(edit.falloff_m,0,5000,t('A contour falloff'));
   break;
  case 'cliff':
   out.line=pointList(edit.line,2,t('A cliff'));
   out.drop_m=finite(edit.drop_m,.5,1500,t('A cliff drop'));
   out.side=edit.side??'right';if(!['left','right'].includes(out.side))throw Error(t('A cliff falls to the left or the right.'));
   break;
  case 'heightmap':{
   if(!Array.isArray(edit.extent)||edit.extent.length!==4||!edit.extent.every(Number.isFinite)||edit.extent[2]<=0||edit.extent[3]<=0)throw Error(t('A heightmap covers [x, y, width, height].'));
   out.extent=[...edit.extent];
   out.cols=finite(edit.cols,2,4096,t('Heightmap columns'));out.rows=finite(edit.rows,2,4096,t('Heightmap rows'));
   if(!Number.isInteger(out.cols)||!Number.isInteger(out.rows))throw Error(t('A heightmap is whole cells.'));
   const values=edit.values;
   if(!values||values.length!==out.cols*out.rows)throw Error(t('A heightmap has one value per cell.'));
   out.values=Array.from(values,v=>{if(!Number.isFinite(v))throw Error(t('A heightmap value is a number.'));return v;});
   out.low_m=finite(edit.low_m??0,-1000,3000,t('The low height'));out.high_m=finite(edit.high_m??100,-1000,3000,t('The high height'));
   out.mode=edit.mode??'replace';if(!['replace','add'].includes(out.mode))throw Error(t('A heightmap replaces or adds.'));
   break;
  }
  case 'fill':
   out.mode=edit.mode??'sea';if(!['sea','flood'].includes(out.mode))throw Error(t('Water fills to a sea level or floods from a point.'));
   out.level_m=finite(edit.level_m,-1000,3000,t('A water height'));
   out.kind=edit.kind??(out.mode==='sea'?'sea':'lake');if(!STANDING.includes(out.kind))throw Error(t('Drawn standing water is sea, lake, pond or salt flat.'));
   if(out.mode==='flood'){
    const p=edit.point;
    if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))throw Error(t('Water floods from a point: two numbers.'));
    out.point=[p[0],p[1]];
   }
   break;
 }
 if(edit.name!==undefined&&edit.name!==null){if(typeof edit.name!=='string'||edit.name.length>80)throw Error(t('A name is short text.'));out.name=edit.name;}
 return out;
}

function cliffReach(edit,cellM=10){return Math.max(cellM*4,edit.drop_m*3);}

/* Where a fill can reach: anywhere on the sheet, so every district is planned again. */
export const EVERYWHERE=[-1e9,-1e9,1e9,1e9];

/** The frame box [x0, y0, x1, y1] an edit can change: the districts to replan. */
export function editBounds(edit,cellM=10){
 if(edit.op==='fill')return [...EVERYWHERE];
 const contourWidth=edit.width_m??cellM*3;
 const pad=edit.op==='stroke'&&edit.brush==='river'?edit.radius+Math.max(edit.strength*24,cellM*2):
  edit.op==='cliff'?2*cliffReach(edit,cellM):
  edit.op==='river'||edit.op==='canal'?edit.width_m/2+Math.max((edit.depth_m??6)*4,cellM*2):
  edit.op==='contour'?contourWidth/2+(edit.falloff_m??contourWidth*3):
  edit.radius??0;
 const points=edit.polygon??edit.line??(edit.centre?[edit.centre]:null);
 if(edit.op==='heightmap'){const [x,y,w,h]=edit.extent;return [x,y,x+w,y+h];}
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 return [x0-pad,y0-pad,x1+pad,y1+pad];
}

/* ---- presets ---------------------------------------------------------------- */

function rng(seed){let s=(seed>>>0)||1;return ()=>{s^=s<<13;s^=s>>>17;s^=s<<5;return (s>>>0)/4294967296;};}

/** An island's outline: a round of `radius` with a seeded, rough shore. */
export function islandRing({centre=[0,0],radius=600,roughness=.18,seed=1,points=96}={}){
 const r=rng(seed),waves=[1,2,3,5,8].map(k=>({k,a:(r()-.5)*2*roughness/Math.sqrt(k),p:r()*Math.PI*2}));
 return Array.from({length:points},(_,i)=>{
  const t=i/points*Math.PI*2,f=1+waves.reduce((s,w)=>s+w.a*Det.sin(w.k*t+w.p),0);
  return [centre[0]+Det.cos(t)*radius*f,centre[1]+Det.sin(t)*radius*f];
 });
}

/**
 * A peninsula's outline: from `base` (on the mainland side) to `tip`, `width` across,
 * with a rounded tip; overlap it with the mainland so it joins.
 */
export function peninsulaRing({base,tip,width=600,points=24}){
 const dx=tip[0]-base[0],dy=tip[1]-base[1],len=Det.hypot(dx,dy)||1,ux=dx/len,uy=dy/len,nx=-uy,ny=ux,half=width/2,out=[];
 out.push([base[0]+nx*half,base[1]+ny*half]);
 const shaft=tip.map((v,i)=>v-(i?uy:ux)*half);
 out.push([shaft[0]+nx*half,shaft[1]+ny*half]);
 for(let k=1;k<points;k++){const a=Math.PI*k/points;out.push([shaft[0]+(nx*Det.cos(a)+ux*Det.sin(a))*half,shaft[1]+(ny*Det.cos(a)+uy*Det.sin(a))*half]);}
 out.push([shaft[0]-nx*half,shaft[1]-ny*half]);
 out.push([base[0]-nx*half,base[1]-ny*half]);
 return out;
}

/* ---- tracing a water mask (marching squares, keyholed islands) --------------- */

/**
 * Closed rings where `values` (one per cell centre, wet above zero) cross zero, in frame
 * metres, each body one ring: an island is a keyhole cut (in along a zero-width slit,
 * round, and back), so even-odd, non-zero and the point-in-ring test all leave it dry.
 * Matches world/city_site.py's `water_polygons`.
 */
export function traceWater(values,cols,rows,origin,cellM,{tolerance=.25,minCells=0}={}){
 const W=cols+2,H=rows+2,v=new Float64Array(W*H).fill(-1);
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++)v[(r+1)*W+c+1]=values[r*cols+c];
 const pts=new Map(),links=new Map();
 const hid=(r,c)=>(r*W+c)*2,vid=(r,c)=>(r*W+c)*2+1;
 const point=e=>{
  if(pts.has(e))return;
  const cell=e>>1,r=Math.floor(cell/W),c=cell%W;
  if(e&1){const p=v[r*W+c],q=v[(r+1)*W+c];pts.set(e,[c,r+p/(p-q)]);}
  else{const p=v[r*W+c],q=v[r*W+c+1];pts.set(e,[c+p/(p-q),r]);}
 };
 const link=(a,b)=>{point(a);point(b);(links.get(a)??links.set(a,[]).get(a)).push(b);(links.get(b)??links.set(b,[]).get(b)).push(a);};
 for(let r=0;r<H-1;r++)for(let c=0;c<W-1;c++){
  const a=v[r*W+c],b=v[r*W+c+1],cc=v[(r+1)*W+c+1],d=v[(r+1)*W+c];
  const k=(a>0)+(b>0)*2+(cc>0)*4+(d>0)*8;
  if(k===0||k===15)continue;
  const top=hid(r,c),right=vid(r,c+1),bottom=hid(r+1,c),left=vid(r,c);
  if(k===1||k===14)link(left,top);
  else if(k===2||k===13)link(top,right);
  else if(k===4||k===11)link(right,bottom);
  else if(k===8||k===7)link(bottom,left);
  else if(k===3||k===12)link(left,right);
  else if(k===6||k===9)link(top,bottom);
  else{const centre=(a+b+cc+d)/4>0;if((k===5)===centre){link(left,bottom);link(top,right);}else{link(left,top);link(right,bottom);}}
 }
 const seen=new Set(),rings=[];
 for(const start of links.keys()){
  if(seen.has(start))continue;
  const ring=[start];seen.add(start);let here=start;
  for(;;){const next=links.get(here).find(e=>!seen.has(e));if(next===undefined)break;seen.add(next);ring.push(next);here=next;}
  if(ring.length>=3)rings.push({ids:ring,pts:ring.map(e=>{const p=pts.get(e);return [p[0]-1,p[1]-1];})});
 }
 const area=ring=>{let s=0;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];s+=a[0]*b[1]-a[1]*b[0];}return s/2;};
 const inRing=(p,ring)=>{let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;}return inside;};
 const wetAt=(c,r)=>c>=0&&r>=0&&c<cols&&r<rows&&values[r*cols+c]>0;
 const outers=[],holes=[];
 for(const {ids,pts:ring} of rings){
  const e=ids[0],cell=e>>1,r=Math.floor(cell/W)-1,c=cell%W-1;
  const pa=[c,r],pb=e&1?[c,r+1]:[c+1,r];
  const wetPoint=wetAt(...pa)?pa:pb;
  (inRing(wetPoint,ring)?outers:holes).push(simplify(ring,tolerance));
 }
 outers.sort((a,b)=>Math.abs(area(a))-Math.abs(area(b)));
 const assigned=outers.map(()=>[]);
 for(const hole of holes){const i=outers.findIndex(o=>inRing(hole[0],o));if(i>=0)assigned[i].push(hole);}
 return outers.map((outer,i)=>{
  let ring=area(outer)>0?outer:[...outer].reverse();
  for(const h of assigned[i].sort((a,b)=>Math.min(...a.map(p=>p[0]))-Math.min(...b.map(p=>p[0])))){
   const hole=area(h)<0?h:[...h].reverse();
   let best=Infinity,bi=0,bj=0;
   for(let a=0;a<ring.length;a++)for(let b=0;b<hole.length;b++){const d=(ring[a][0]-hole[b][0])**2+(ring[a][1]-hole[b][1])**2;if(d<best){best=d;bi=a;bj=b;}}
   ring=[...ring.slice(0,bi+1),...hole.slice(bj),...hole.slice(0,bj+1),...ring.slice(bi)];
  }
  return ring.map(p=>[origin[0]+(p[0]+.5)*cellM,origin[1]+(p[1]+.5)*cellM]);
 }).filter(ring=>Math.abs(area(ring))>=minCells*cellM*cellM);
}

/* A water ring with its islands' keyholes (traceWater: in
   along a slit, round the island, back along it) opened into an outer ring and one ring
   per island, oppositely wound, so a non-zero fill is the same; read once a ring. */
const keyholes=new WeakMap();
export function openKeyholes(ring){
 let parts=keyholes.get(ring);
 if(parts)return parts;
 const key=p=>p[0]+','+p[1],n=ring.length,edges=new Set();
 for(let i=0;i<n;i++)edges.add(key(ring[i])+'>'+key(ring[(i+1)%n]));
 // A slit is an edge the ring runs both ways; the rest close into loops at its ends.
 const kept=[],out=new Map();
 for(let i=0;i<n;i++){
  const a=key(ring[i]),b=key(ring[(i+1)%n]);
  if(a===b||edges.has(b+'>'+a))continue;
  const edge={i,a,b,used:false};
  kept.push(edge);
  (out.get(a)??out.set(a,[]).get(a)).push(edge);
 }
 if(kept.length===n)parts=[ring];
 else{
  parts=[];
  for(const start of kept){
   if(start.used)continue;
   const loop=[];
   for(let edge=start;edge&&!edge.used;edge=out.get(edge.b)?.find(e=>!e.used)){edge.used=true;loop.push(ring[edge.i]);}
   if(loop.length>=3)parts.push(loop);
  }
 }
 keyholes.set(ring,parts);
 return parts;
}

/** Douglas-Peucker on a closed ring, tolerance in the ring's units. */
function simplify(ring,tolerance){
 if(ring.length<=8)return ring;
 const keep=new Uint8Array(ring.length);keep[0]=1;
 // Split at the farthest point from the first, so the ring's two halves are simplified.
 let far=0,fd=-1;for(let i=1;i<ring.length;i++){const d=(ring[i][0]-ring[0][0])**2+(ring[i][1]-ring[0][1])**2;if(d>fd){fd=d;far=i;}}
 keep[far]=1;
 const stack=[[0,far],[far,ring.length]];
 while(stack.length){
  const [i,j]=stack.pop(),a=ring[i],b=ring[j%ring.length];
  let best=-1,bi=-1;
  for(let k=i+1;k<j;k++){
   const p=ring[k],dx=b[0]-a[0],dy=b[1]-a[1],t=clamp(((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1),0,1);
   const d=Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
   if(d>best){best=d;bi=k;}
  }
  if(best>tolerance){keep[bi]=1;stack.push([i,bi],[bi,j]);}
 }
 const out=ring.filter((_,i)=>keep[i]);
 return out.length>=3?out:ring;
}

/* ---- filling water to a height --------------------------------------------------- */

/* The smallest pool or island a fill keeps, m²: anything smaller is the grain of the
   ground, not a shore, and goes with what surrounds it (dry, or under the water). */
export const FILL_MIN_AREA_M2=1000;
/* At most this many bodies and islands in one fill; the smallest past them go too. */
const FILL_MAX_BODIES=64,FILL_MAX_ISLANDS=400;

/* The 4-connected regions of cells where mask equals `want`: a label per cell (-1
   elsewhere), each region's size, and whether it touches the sheet's edge. */
function regions(mask,want,cols,rows){
 const label=new Int32Array(mask.length).fill(-1),sizes=[],edge=[],stack=[];
 for(let s=0;s<mask.length;s++){
  if(mask[s]!==want||label[s]>=0)continue;
  const k=sizes.length;
  let n=0,border=false;
  label[s]=k;stack.push(s);
  while(stack.length){
   const i=stack.pop(),c=i%cols,r=(i-c)/cols;
   n++;
   if(c===0||r===0||c===cols-1||r===rows-1)border=true;
   for(const j of [c>0?i-1:-1,c<cols-1?i+1:-1,r>0?i-cols:-1,r<rows-1?i+cols:-1]){
    if(j>=0&&mask[j]===want&&label[j]<0){label[j]=k;stack.push(j);}
   }
  }
  sizes.push(n);edge.push(border);
 }
 return {label,sizes,edge};
}
/* The ids of the regions to keep: the largest `most` of those with `min` cells or more. */
function largest(sizes,ids,min,most){
 return new Set(ids.filter(k=>sizes[k]>=min).sort((a,b)=>sizes[b]-sizes[a]||a-b).slice(0,most));
}

/**
 * The cells a fill puts under water, on heights `h` (metres, one per cell of the grid
 * {cols, rows, origin, cellM}): with mode 'sea' all ground at or below `level_m` that
 * joins the sheet's edge, so higher ground is land, an island too, and a hollow inland
 * stays dry; with 'flood' the basin at or below it that holds `point`, stopping at
 * higher ground. Heights compare in whole decimetres, as the field keeps them, so
 * ground read back from its document fills the same. Pools and islands under
 * FILL_MIN_AREA_M2 go. Returns a Uint8Array, 1 where it fills.
 */
export function fillCells(h,{cols,rows,origin,cellM},spec){
 const level=Math.round(spec.level_m*DM),mask=new Uint8Array(cols*rows),stack=[];
 const seed=i=>{if(!mask[i]&&Math.round(h[i]*DM)<=level){mask[i]=1;stack.push(i);}};
 if(spec.mode==='flood'){
  const c=Math.floor((spec.point[0]-origin[0])/cellM),r=Math.floor((spec.point[1]-origin[1])/cellM);
  if(c>=0&&r>=0&&c<cols&&r<rows)seed(r*cols+c);
 }else{
  for(let c=0;c<cols;c++){seed(c);seed((rows-1)*cols+c);}
  for(let r=0;r<rows;r++){seed(r*cols);seed(r*cols+cols-1);}
 }
 while(stack.length){
  const i=stack.pop(),c=i%cols,r=(i-c)/cols;
  if(c>0)seed(i-1);
  if(c<cols-1)seed(i+1);
  if(r>0)seed(i-cols);
  if(r<rows-1)seed(i+cols);
 }
 const min=Math.max(1,Math.ceil(FILL_MIN_AREA_M2/(cellM*cellM)));
 const wet=regions(mask,1,cols,rows),bodies=largest(wet.sizes,wet.sizes.map((_,k)=>k),min,FILL_MAX_BODIES);
 for(let i=0;i<mask.length;i++)if(mask[i]&&!bodies.has(wet.label[i]))mask[i]=0;
 // Dry ground the water closes round on every side is an island.
 const dry=regions(mask,0,cols,rows),islands=dry.sizes.map((_,k)=>k).filter(k=>!dry.edge[k]);
 const kept=largest(dry.sizes,islands,min,FILL_MAX_ISLANDS);
 for(let i=0;i<mask.length;i++)if(!mask[i]&&!dry.edge[dry.label[i]]&&!kept.has(dry.label[i]))mask[i]=1;
 return mask;
}

/* The outlines of a fill's cells (traceWater), on its shore where the ground crosses
   the water's height: in frame metres, each body one ring, islands keyholed. */
function fillRings(h,mask,{cols,rows,origin,cellM},level){
 const values=new Float32Array(mask.length);
 for(let i=0;i<mask.length;i++){
  const above=level-Math.round(h[i]*DM)/DM;
  values[i]=mask[i]?clamp(above,.05,1):clamp(above,-1,-.05);
 }
 return traceWater(values,cols,rows,origin,cellM,{tolerance:.35});
}

/**
 * What a fill would put under water on `field` as it stands, for a preview: its
 * outlines and the share of the sheet. Read on a coarser grid when the field is larger
 * than `maxCells`, so it can follow a slider.
 */
export function fillPreview(field,spec,{maxCells=200000}={}){
 const step=Math.max(1,Math.ceil(Math.sqrt(field.cols*field.rows/maxCells)));
 const cols=Math.ceil(field.cols/step),rows=Math.ceil(field.rows/step),half=Math.floor(step/2),h=new Float64Array(cols*rows);
 for(let r=0;r<rows;r++){
  const fr=Math.min(field.rows-1,r*step+half);
  for(let c=0;c<cols;c++)h[r*cols+c]=field.height[fr*field.cols+Math.min(field.cols-1,c*step+half)]/DM;
 }
 const grid={cols,rows,origin:field.origin,cellM:field.cellM*step},mask=fillCells(h,grid,spec);
 let wet=0;
 for(const v of mask)wet+=v;
 return {rings:wet?fillRings(h,mask,grid,spec.level_m):[],share:wet/mask.length};
}

/* ---- applying edits ------------------------------------------------------------ */

function segmentDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],t=clamp(((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1),0,1);
 return [Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy),t];
}
/** Distance from p to a polyline, the segment and where along it, and which side. */
function lineDistance(p,line){
 let best=Infinity,seg=0,along=0;
 for(let i=1;i<line.length;i++){const [d,t]=segmentDistance(p,line[i-1],line[i]);if(d<best){best=d;seg=i;along=t;}}
 const a=line[seg-1],b=line[seg];
 const side=Math.sign((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]));
 return {d:best,seg,along,side};
}
function falloff(kind,t){
 if(t>=1)return 0;
 if(kind==='flat')return 1;
 if(kind==='linear')return 1-t;
 return (1+Det.cos(Math.PI*t))/2;
}
function boxCells(field,box){
 const {cols,rows,cellM}=field,[ox,oy]=field.origin;
 return [Math.max(0,Math.floor((box[0]-ox)/cellM)),Math.max(0,Math.floor((box[1]-oy)/cellM)),
  Math.min(cols-1,Math.floor((box[2]-ox)/cellM)),Math.min(rows-1,Math.floor((box[3]-oy)/cellM))];
}

/** Every cell centre in `box`, with its index: fn(i, x, y). */
function eachCell(field,box,fn){
 const [c0,r0,c1,r1]=boxCells(field,box),{cols,cellM}=field,[ox,oy]=field.origin;
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)fn(r*cols+c,ox+(c+.5)*cellM,oy+(r+.5)*cellM);
}

// Sampling distance belongs to the sheet, never the screen. Residual
// distance carries across events, so coalescing a straight drag is neutral.
export const BRUSHES=['raise','lower','smooth','roughen','flatten','land','water','forest','river','marsh','farm'];
export function groundStroke(start,radius){
 const step=Math.max(1,radius/3);
 const snap=p=>p.map(v=>Math.round(v*10)/10);
 const line=[snap(start)];
 let prev=start,remaining=step;
 function move(p){
  const dx=p[0]-prev[0],dy=p[1]-prev[1],len=Det.hypot(dx,dy);
  for(;remaining<=len&&line.length<100000;remaining+=step)
   line.push(snap([prev[0]+dx*remaining/len,prev[1]+dy*remaining/len]));
  remaining-=len;prev=p;
 }
 return {line,move,finish(p){
  move(p);
  const end=snap(p),last=line.at(-1);
  if(line.length<100000&&(last[0]!==end[0]||last[1]!==end[1]))line.push(end);
  return line;
 }};
}

// One maximum influence per cell. A fast drag, a loop or a pause all
// raise the ground by the same amount. Rasterise each short segment
// only inside its reach, including after a vertex has been moved.
export function strokeMask(field,edit){
 const [x0,y0,x1,y1]=boxCells(field,editBounds(edit));
 const cols=x1-x0+1,rows=y1-y0+1;
 if(cols<=0||rows<=0)return null;
 const {line,radius,hardness}=edit,{cellM}=field;
 const origin=[field.origin[0]+x0*cellM,field.origin[1]+y0*cellM];
 const weights=new Float32Array(cols*rows);
 const box={cols,rows,origin,cellM};
 for(let j=0;j<line.length;j++){
  const [a,b]=line[j],[c,d]=line[j+1]||line[j];
  const dx=c-a,dy=d-b,len2=dx*dx+dy*dy;
  eachCell(box,[Math.min(a,c)-radius,Math.min(b,d)-radius,Math.max(a,c)+radius,Math.max(b,d)+radius],(i,x,y)=>{
   if(weights[i]===1)return;
   const k=len2?clamp(((x-a)*dx+(y-b)*dy)/len2,0,1):0;
   const dist=Det.hypot(x-a-dx*k,y-b-dy*k)/radius;
   if(dist>=1)return;
   const w=dist<=hardness?1:falloff('smooth',(dist-hardness)/(1-hardness));
   weights[i]=Math.max(weights[i],w);
  });
  if(j+2>=line.length)break;
 }
 return {...box,x0,y0,weights};
}

function paintStroke(ctx,edit,id,water){
 const {field,h,cellM}=ctx,{brush,radius,strength,hardness,line}=edit;
 const coast=edit.coastLock?water.filter(b=>b.kind==='sea'&&b.polygon).flatMap(b=>openKeyholes(b.polygon)):[];
 if(brush==='forest'||brush==='marsh'||brush==='farm')return water; // drawn by paintGround
 if(brush==='river'){
  const width_m=radius*(1+hardness),depth_m=Math.max(.2,6*strength);
  const drawn=line.length===1?[line[0],[line[0][0]+.1,line[0][1]]]:line;
  const open=water.filter(b=>b.polygon&&(b.kind==='sea'||b.kind==='lake')).map(b=>b.polygon);
  const channel=open.length?endAtShore(drawn,open,0):drawn;
  carveChannel(ctx,channel,width_m,depth_m,false,coast);
  water.push({id,kind:'river',source:'authored',centreline:channel,width_m,depth_m,navigable:width_m>=8});
  return water;
 }
 const mask=strokeMask(field,edit);
 if(!mask)return water;
 const {cols,rows,origin,x0,y0,weights}=mask;
 if(coast.length){
  const locked=new Uint8Array(weights.length);
  for(const ring of coast){
   const inside=scanRing(ring,cols,rows,...origin,cellM);
   for(let i=0;i<locked.length;i++)locked[i]^=inside[i];
  }
  for(let i=0;i<weights.length;i++)if(locked[i])weights[i]=0;
 }
 const index=i=>(y0+Math.floor(i/cols))*field.cols+x0+i%cols;
 const standing=brush==='land'||brush==='water';
 const source=brush==='smooth'?new Float32Array(weights.length):null;
 if(source)for(let i=0;i<source.length;i++)source[i]=h[index(i)];
 const start=field.cellOf(line[0]);
 const flat=start?h[start[1]*field.cols+start[0]]:field.heightAt(line[0]);
 for(let i=0;i<weights.length;i++){
  const w=weights[i]*strength;
  if(standing)weights[i]=weights[i]>.25?1:-1;
  if(!w)continue;
  const j=index(i);
  switch(brush){
   case 'raise':case 'lower':h[j]+=(brush==='raise'?1:-1)*w*radius*.25;break;
   case 'roughen':h[j]+=w*cellM*(hash32(j^edit.seed)/2147483648-1);break;
   case 'flatten':h[j]+=(flat-h[j])*w;break;
   case 'smooth':{
    const x=i%cols,y=Math.floor(i/cols);
    let sum=0,n=0;
    for(let dy=-1;dy<=1;dy++)for(let dx=-1;dx<=1;dx++){
     if(x+dx<0||x+dx>=cols||y+dy<0||y+dy>=rows)continue;
     sum+=source[i+dy*cols+dx];n++;
    }
    h[j]+=(sum/n-h[j])*w;break;
   }
   case 'land':if(weights[i]>0)h[j]=Math.max(h[j],Math.max(1,w*6));break;
   case 'water':if(weights[i]>0)h[j]=Math.min(h[j],flat-w*6);break;
  }
 }
 if(standing){
  const rings=traceWater(weights,cols,rows,origin,cellM,{tolerance:.2});
  rings.forEach((polygon,k)=>{
   if(brush==='land')water=cutWater(ctx,water,polygon,true);
   else water.push({id:k?id+'.'+k:id,kind:'lake',source:'authored',polygon,level_m:flat});
  });
 }
 return water;
}

/**
 * How far under its level each cell of a painted lake's bed lies, metres (0 outside):
 * `under` at the shore, `depth` where the depth has spread to. The distance to the shore
 * is a chamfer pass over the lake's own box; `spread` 0 keeps the depth to the middle,
 * 1 brings it to within a cell or two of the shore.
 */
export function lakeBed(inside,{cols,rows,cellM},depth,spread,under=1){
 let c0=cols,c1=-1,r0=rows,r1=-1;
 for(let i=0;i<inside.length;i++)if(inside[i]){const c=i%cols,r=(i-c)/cols;if(c<c0)c0=c;if(c>c1)c1=c;if(r<r0)r0=r;if(r>r1)r1=r;}
 const out=new Float32Array(inside.length);
 if(c1<0)return out;
 const w=c1-c0+3,hgt=r1-r0+3,d=new Float32Array(w*hgt).fill(0),D=Math.SQRT2;
 for(let r=0;r<hgt;r++)for(let c=0;c<w;c++){
  const gc=c0+c-1,gr=r0+r-1;
  d[r*w+c]=gc>=0&&gr>=0&&gc<cols&&gr<rows&&inside[gr*cols+gc]?1e9:0;
 }
 for(let r=1;r<hgt-1;r++)for(let c=1;c<w-1;c++){const i=r*w+c;if(d[i])d[i]=Math.min(d[i],d[i-1]+1,d[i-w]+1,d[i-w-1]+D,d[i-w+1]+D);}
 for(let r=hgt-2;r>0;r--)for(let c=w-2;c>0;c--){const i=r*w+c;if(d[i])d[i]=Math.min(d[i],d[i+1]+1,d[i+w]+1,d[i+w+1]+D,d[i+w-1]+D);}
 let far=0;for(const v of d)if(v>far&&v<1e9)far=v;
 const reach=Math.max(1,far*(1-.9*clamp(spread,0,1)));
 const deep=Math.max(under,depth);
 for(let r=1;r<hgt-1;r++)for(let c=1;c<w-1;c++){
  const v=d[r*w+c];
  if(!v)continue;
  const s=clamp((v-.5)/reach,0,1),k=s*s*(3-2*s);
  out[(r0+r-1)*cols+(c0+c-1)]=under+(deep-under)*k;
 }
 return out;
}

/**
 * The field with `edits` applied in order: a new TerrainField (the given one is not
 * changed). Its provenance gains one row per edit. Water a `land` edit cuts is traced
 * again at the field's cells; everything else keeps its drawn shape exactly.
 */
export function applyTerrainEdits(field,edits){
 const h=Float64Array.from(field.height,v=>v/DM);
 let water=[...field.water,...field.salt].map(b=>({...b})),cliffs=field.cliffs.map(l=>l.map(p=>[...p]));
 const provenance=[...field.provenance];
 let serial=0;
 const ctx={field,h,cols:field.cols,rows:field.rows,cellM:field.cellM,origin:field.origin};
 for(const raw of edits){
  const edit=cleanTerrainEdit(raw),id=edit.id??`edit-${++serial}`;
  switch(edit.op){
   case 'stroke':water=paintStroke(ctx,edit,id,water);break;
   case 'land':{
    water=cutWater(ctx,water,edit.polygon);
    // Ground under the old water comes up to dry land beside it.
    const inside=scanRing(edit.polygon,ctx.cols,ctx.rows,ctx.origin[0],ctx.origin[1],ctx.cellM);
    for(let i=0;i<inside.length;i++)if(inside[i]&&h[i]<1)h[i]=1;
    break;
   }
   case 'water':{
    const inside=scanRing(edit.polygon,ctx.cols,ctx.rows,ctx.origin[0],ctx.origin[1],ctx.cellM);
    let lo=Infinity;for(let i=0;i<inside.length;i++)if(inside[i])lo=Math.min(lo,h[i]);
    const level=edit.level_m??(edit.kind==='sea'?0:Number.isFinite(lo)?lo:0);
    // A salt flat is the dry floor of its basin, dead level at its lowest ground; water
    // stands a metre or two under its shore.
    const under=edit.kind==='salt'?0:edit.kind==='sea'?2:1;
    // A painted lake's bed falls from its shore to its depth: a bowl when the depth
    // spreads little, flat-bottomed under steep banks when it spreads far.
    const bed=edit.depth_m!==undefined&&edit.kind!=='salt'?lakeBed(inside,ctx,edit.depth_m,edit.spread??.5,under):null;
    for(let i=0;i<inside.length;i++)if(inside[i])h[i]=edit.kind==='salt'?level:Math.min(h[i],level-(bed?bed[i]:under));
    water.push({id,kind:edit.kind,source:'authored',polygon:edit.polygon,...(edit.sea?{sea:edit.sea}:{}),...(edit.kind==='sea'?{}:{level_m:level}),...(edit.name?{name:edit.name}:{}),
     ...(edit.liquid?{liquid:edit.liquid}:{}),...(edit.depth_m!==undefined?{depth_m:edit.depth_m}:{}),...(edit.spread!==undefined?{spread:edit.spread}:{}),
     ...(edit.sand?{sand:true}:{}),...(edit.docks?{docks:true}:{})});
    break;
   }
   case 'fill':{
    const mask=fillCells(h,ctx,edit),rings=fillRings(h,mask,ctx,edit.level_m),level=edit.level_m;
    // The ground under it as drawn water lies (the 'water' op): a sea's two metres
    // down, a lake's or a pond's one, a salt flat's dead level at the height.
    const under=edit.kind==='sea'?2:1;
    for(let i=0;i<mask.length;i++)if(mask[i])h[i]=edit.kind==='salt'?level:Math.min(h[i],level-under);
    rings.forEach((ring,k)=>water.push({id:rings.length>1?`${id}.${k+1}`:id,kind:edit.kind,source:'authored',polygon:ring,
     ...(edit.kind==='sea'?{}:{level_m:level}),...(edit.name?{name:edit.name}:{})}));
    break;
   }
   case 'river':case 'canal':{
    // Its channel is cut only as far as the shore of any sea or lake already drawn.
    const drawn=edit.reverse?[...edit.line].reverse():edit.line;
    const open=water.filter(b=>b.polygon&&(b.kind==='sea'||b.kind==='lake')).map(b=>b.polygon);
    const line=open.length?endAtShore(drawn,open,0):drawn;
    const depth=edit.depth_m??Math.max(.8,Math.min(6,edit.width_m/15));
    carveChannel(ctx,line,edit.width_m,depth,edit.op==='canal');
    water.push({id,kind:edit.op,source:'authored',centreline:drawn,width_m:edit.width_m,depth_m:depth,navigable:edit.width_m>=8,...(edit.name?{name:edit.name}:{})});
    break;
   }
   case 'raise':case 'lower':{
    const sign=edit.op==='raise'?1:-1,{centre,radius}=edit;
    eachCell(field,[centre[0]-radius,centre[1]-radius,centre[0]+radius,centre[1]+radius],(i,x,y)=>{
     h[i]+=sign*edit.amount_m*falloff(edit.falloff,Det.hypot(x-centre[0],y-centre[1])/radius);
    });
    break;
   }
   case 'ridge':case 'valley':{
    const sign=edit.op==='ridge'?1:-1;
    eachCell(field,editBounds(edit,field.cellM),(i,x,y)=>{h[i]+=sign*edit.amount_m*falloff('smooth',lineDistance([x,y],edit.line).d/edit.radius);});
    break;
   }
   case 'flatten':{
    if(edit.polygon){
     // A plain may cover the entire sheet. Keep just the scan mask,
     // without allocating a pair of JS values per terrain cell.
     const mask=scanRing(edit.polygon,ctx.cols,ctx.rows,ctx.origin[0],ctx.origin[1],ctx.cellM);
     let sum=0,count=0;
     for(let i=0;i<mask.length;i++)if(mask[i]){sum+=h[i];count++;}
     if(!count)break;
     const level=edit.level_m??sum/count;
     for(let i=0;i<mask.length;i++)if(mask[i])h[i]+=(level-h[i])*edit.strength;
     break;
    }
    const cells=[];
    eachCell(field,editBounds(edit,field.cellM),(i,x,y)=>{const w=falloff('smooth',Math.max(0,Det.hypot(x-edit.centre[0],y-edit.centre[1])/edit.radius*1.25-.25));if(w>0)cells.push([i,w]);});
    if(!cells.length)break;
    const level=edit.level_m??cells.reduce((s,[i])=>s+h[i],0)/cells.length;
    for(const [i,w] of cells)h[i]+=(level-h[i])*w*edit.strength;
    break;
   }
   case 'contour':{
    const width=edit.width_m??field.cellM*3,fall=edit.falloff_m??width*3;
    eachCell(field,editBounds(edit,field.cellM),(i,x,y)=>{
     const d=lineDistance([x,y],edit.line).d,w=d<=width/2?1:falloff('smooth',(d-width/2)/Math.max(fall,1e-9));
     h[i]+=(edit.level_m-h[i])*w;
    });
    break;
   }
   case 'cliff':{
    const want=edit.side==='right'?1:-1,reach=cliffReach(edit,field.cellM);
    // In frame axes (y south) a positive cross product is to the right of the line.
    // The low side drops the whole height for `reach`, then eases back over as much
    // again, so the step stands at the line and nowhere else.
    eachCell(field,editBounds(edit,field.cellM),(i,x,y)=>{
     const {d,side,seg,along}=lineDistance([x,y],edit.line);
     const atEnd=(seg===1&&along<=0)||(seg===edit.line.length-1&&along>=1);
     if(side!==want||atEnd)return;
     h[i]-=edit.drop_m*(d<=reach?1:falloff('smooth',(d-reach)/reach));
    });
    cliffs.push(edit.line.map(p=>[...p]));
    break;
   }
   case 'heightmap':{
    const [x0,y0,w,hgt]=edit.extent;
    let lo=Infinity,hi=-Infinity;for(const v of edit.values){if(v<lo)lo=v;if(v>hi)hi=v;}
    const span=hi-lo||1;
    eachCell(field,[x0,y0,x0+w,y0+hgt],(i,x,y)=>{
     const fx=clamp((x-x0)/w*edit.cols-.5,0,edit.cols-1),fy=clamp((y-y0)/hgt*edit.rows-.5,0,edit.rows-1);
     const c=Math.min(edit.cols-2,Math.floor(fx)),r=Math.min(edit.rows-2,Math.floor(fy)),u=fx-c,v=fy-r,g=(cc,rr)=>edit.values[rr*edit.cols+cc];
     const t=((g(c,r)*(1-u)+g(c+1,r)*u)*(1-v)+(g(c,r+1)*(1-u)+g(c+1,r+1)*u)*v-lo)/span;
     const m=edit.low_m+t*(edit.high_m-edit.low_m);
     h[i]=edit.mode==='add'?h[i]+m:m;
    });
    break;
   }
  }
  provenance.push({layer:['land','water','fill','river','canal'].includes(edit.brush??edit.op)?'water':'height',source:'authored',op:edit.op,id});
 }
 const height=new Int16Array(h.length);
 for(let i=0;i<h.length;i++)height[i]=clamp(Math.round(h[i]*DM),-32768,32767);
 // A river drawn on past the shore ends there (a little under the open water, so its
 // mouth meets the shore): its course over the sea or a lake was drawn as river.
 const open=water.filter(b=>b.polygon&&(b.kind==='sea'||b.kind==='lake')).map(b=>b.polygon);
 if(open.length)water=water.map(b=>b.centreline&&(b.kind==='river'||b.kind==='canal')?{...b,centreline:endAtShore(b.centreline,open,b.width_m)}:b);
 return new TerrainField({cellM:field.cellM,cols:field.cols,rows:field.rows,origin:field.origin,height,
  water:water.map(cleanWaterBody),cliffs,provenance,keepClear:field.keepClear,townEdge:field.townEdge});
}

function insideRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
/* Where segment a-b first meets a ring's edge, as a share of the way from a (1 if not). */
function firstCrossing(a,b,rings){
 let best=1;
 for(const ring of rings)for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const c=ring[j],d=ring[i],rx=b[0]-a[0],ry=b[1]-a[1],sx=d[0]-c[0],sy=d[1]-c[1],den=rx*sy-ry*sx;
  if(Math.abs(den)<1e-12)continue;
  const t=((c[0]-a[0])*sy-(c[1]-a[1])*sx)/den,u=((c[0]-a[0])*ry-(c[1]-a[1])*rx)/den;
  if(t>=0&&t<=1&&u>=0&&u<=1&&t<best)best=t;
 }
 return best;
}
/**
 * A river's line with the stretches at either end that run out over open water (`rings`,
 * the sea's and lakes' outlines) cut off where it meets their shore, carried on `width`
 * metres under the water so its mouth closes on the shore at any angle. A line wholly
 * over the water, or never on it, is kept as it is.
 */
export function endAtShore(line,rings,width){
 const wet=line.map(p=>rings.some(r=>insideRing(p,r)));
 if(!wet[0]&&!wet[wet.length-1]||wet.every(Boolean))return line;
 const cut=(pts,flags)=>{
  if(!flags[flags.length-1])return pts;
  let k=flags.length-1;
  while(k>0&&flags[k])k--;
  const a=pts[k],b=pts[k+1],L=Det.hypot(b[0]-a[0],b[1]-a[1])||1,t=Math.min(1,firstCrossing(a,b,rings)+width/L);
  return [...pts.slice(0,k+1),[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]];
 };
 const tail=cut(line,wet),tailWet=tail.map((p,i)=>i<tail.length-1?wet[i]:false);
 return cut([...tail].reverse(),[...tailWet].reverse()).reverse();
}

/** Standing water with `polygon` made dry: each body it touches traced again. */
function cutWater(ctx,water,polygon,channels=false){
 const {cols,rows,cellM,origin}=ctx,land=scanRing(polygon,cols,rows,origin[0],origin[1],cellM),out=[];
 let lx0=Infinity,ly0=Infinity,lx1=-Infinity,ly1=-Infinity;
 for(const p of polygon){lx0=Math.min(lx0,p[0]);ly0=Math.min(ly0,p[1]);lx1=Math.max(lx1,p[0]);ly1=Math.max(ly1,p[1]);}
 for(const body of water){
  // A painted land bridge cuts channels as well as standing water.
  // Rasterise just the channel footprint and keep the untouched line
  // unless the brush actually intersects it.
  if(!body.polygon&&channels&&body.centreline){
   const mask=strokeMask(ctx.field,{line:body.centreline,radius:body.width_m/2,hardness:1});
   if(mask){
    const {cols:w,rows:h,x0,y0,weights}=mask;
    let cut=false;
    for(let i=0;i<weights.length;i++){
     const erase=land[(y0+Math.floor(i/w))*cols+x0+i%w];
     if(erase&&weights[i])cut=true;
     weights[i]=!erase&&weights[i]?1:-1;
    }
    if(cut){
     const rings=traceWater(weights,w,h,mask.origin,cellM);
     const {centreline,...rest}=body;
     rings.forEach((ring,k)=>out.push({...rest,id:k?body.id+'.'+k:body.id,polygon:ring}));
     continue;
    }
   }
  }
  if(!body.polygon){out.push(body);continue;}
  let bx0=Infinity,by0=Infinity,bx1=-Infinity,by1=-Infinity;
  for(const p of body.polygon){bx0=Math.min(bx0,p[0]);by0=Math.min(by0,p[1]);bx1=Math.max(bx1,p[0]);by1=Math.max(by1,p[1]);}
  if(bx1<lx0||bx0>lx1||by1<ly0||by0>ly1){out.push(body);continue;}
  const wet=scanRing(body.polygon,cols,rows,origin[0],origin[1],cellM),values=new Float32Array(cols*rows);
  let any=false,changed=false;
  for(let i=0;i<values.length;i++){
   const w=wet[i]&&!land[i];
   if(wet[i]&&land[i])changed=true;
   if(w)any=true;
   values[i]=w?1:-1;
  }
  if(!changed){out.push(body);continue;}
  if(!any)continue;
  const rings=traceWater(values,cols,rows,origin,cellM,{minCells:2});
  rings.forEach((ring,k)=>out.push({...body,id:rings.length>1?`${body.id}.${k+1}`:body.id,polygon:ring}));
 }
 return out;
}

/**
 * A channel cut along `line`: its water level falls downstream (a river) or holds in
 * level pounds that step only where the ground beside it does (a canal), the bed a
 * depth below, banks rising at 1 in 2 to meet the ground.
 */
function carveChannel(ctx,line,width,depth,pounds,locked=null){
 const {field,h,cellM}=ctx,samples=[];
 // Ground levels along the line, every cell.
 const along=[];let s=0;
 for(let i=0;i<line.length;i++){
  if(i)s+=Det.hypot(line[i][0]-line[i-1][0],line[i][1]-line[i-1][1]);
  along.push(s);
 }
 const ground=p=>{const c=field.cellOf(p);return c?h[c[1]*ctx.cols+c[0]]:field.heightAt(p);};
 // The ground is read on both banks, a little beyond the water, so a channel cut
 // earlier (a river this one leaves or joins) does not sink its level.
 const reach=width/2+cellM*2;
 const levels=line.map((p,i)=>{
  const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],len=Det.hypot(b[0]-a[0],b[1]-a[1])||1;
  const nx=-(b[1]-a[1])/len,ny=(b[0]-a[0])/len;
  return Math.min(ground([p[0]+nx*reach,p[1]+ny*reach]),ground([p[0]-nx*reach,p[1]-ny*reach]))-.6;
 });
 for(let i=1;i<levels.length;i++){
  if(pounds){if(Math.abs(levels[i]-levels[i-1])<=2)levels[i]=levels[i-1];}
  else levels[i]=Math.min(levels[i],levels[i-1]);
 }
 const half=width/2,box=[Infinity,Infinity,-Infinity,-Infinity],bank=half+Math.max(depth*4,cellM*2);
 for(const p of line){box[0]=Math.min(box[0],p[0]-bank);box[1]=Math.min(box[1],p[1]-bank);box[2]=Math.max(box[2],p[0]+bank);box[3]=Math.max(box[3],p[1]+bank);}
 eachCell(field,box,(i,x,y)=>{
  if(locked?.length&&locked.reduce((wet,ring)=>wet!==insideRing([x,y],ring),false))return;
  const {d,seg,along:t}=lineDistance([x,y],line);
  if(d>bank)return;
  const level=levels[seg-1]+(levels[seg]-levels[seg-1])*t;
  const floor=d<=half?level-depth:level+.5*(d-half)/1;
  if(floor<h[i])h[i]=floor;
  samples.push(i);
 });
 return samples.length;
}
