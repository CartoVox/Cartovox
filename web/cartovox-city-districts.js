/* SPDX-License-Identifier: MIT
 * CartoVox city districts (Delta V15): the footprint cut into the pieces the city is
 * filled, stored and edited by.
 *
 * A district is a face of the arterial network, the water and the walls: the footprint's
 * cells, flooded between the roads. A face too big for one fill (more than 1.5 km², or
 * more people than one fill should carry) is split by an avenue through it. Each district
 * then gets a character from where it stands (the old town at the centre, docks on a
 * navigable shore, works downwind and downstream, the well-off upwind and upslope, slums
 * beyond the walls, suburbs at the edge) unless the author painted one, and a street
 * pattern to suit. Its outline runs along the edge of the roads that bound it, so two
 * districts either side of a road meet it at the same line and the same ports.
 */
import {cellCentre,cellOf,traceLoops,loopArea,simplifyIndices,rasterLine,smoothLoop} from './cartovox-city-footprint.js';
import {portsAlong,hash32} from './cartovox-city-arterials.js';
import * as Det from './cartovox-settlement-math.js';
import {valleyAxis} from './cartovox-city-terrain.js';
import {plannedTown} from './cartovox-city-growth-sim.js';

/** District types: today's quarters and the city's own. */
export const DISTRICT_TYPES=['old-town','market','residential','craft','docks','industry','slums','wealthy','temple','civic','university','park','square','green','cemetery','farm','suburb','barracks','warehouse','town'];
/** Street patterns a district can be filled with. */
import {layoutOf,isObjectMark} from './cartovox-city-layout.js';
import {streetGrammar} from './cartovox-city-styles.js';
export const PATTERNS=['grid','organic','radial','mixed','insulae','suburb','contour','linear','avenues'];
/** People a district of each type holds, against a residential one on the same ground. */
export const TYPE_PEOPLE={'old-town':1,market:.9,residential:1,craft:.85,docks:.45,industry:.25,slums:1.5,wealthy:.55,temple:.7,civic:.4,university:.5,
 park:0,square:0,green:0,cemetery:0,farm:.15,suburb:1,barracks:.6,warehouse:.3,town:1};
/** On average a city's mix of districts houses this share of a residential city's people. */
export const MEAN_TYPE_PEOPLE=.9;
/** The most ground and people one district is filled with. */
export const MAX_DISTRICT_M2=1.5e6;
export const MAX_DISTRICT_PEOPLE=28000;
/** A district's outline stands this far from the edge of the road beside it. */
export const VERGE_M=1;
/** The most ground a district is laid out as a cemetery on, in square metres. */
export const CEMETERY_MAX_M2=120000;
/** The most ground a farm district takes (on the city's rim; larger is suburb). */
export const FARM_MAX_M2=400000;
/** The most ground a district is laid out as a park on (larger is houses). */
export const PARK_MAX_M2=200000;
/** Below this many people a town's districts are its centre, its waterside and houses. */
export const SMALL_TOWN=8000;

const isRing=r=>Array.isArray(r)&&r.length>=3&&r.every(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1]));
function inRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

/* Four-connected pieces of `cells` that `ok` accepts, as arrays of cells in scan order. */
function components(grid,cells,ok,label,next){
 const {cols,rows}=grid,out=[];
 for(const s of cells){
  if(label[s]>=0||!ok(s))continue;
  const id=next(),piece=[s];label[s]=id;
  for(let k=0;k<piece.length;k++){
   const i=piece[k],c=i%cols,r=(i-c)/cols;
   if(c>0&&label[i-1]<0&&ok(i-1)){label[i-1]=id;piece.push(i-1);}
   if(c<cols-1&&label[i+1]<0&&ok(i+1)){label[i+1]=id;piece.push(i+1);}
   if(r>0&&label[i-cols]<0&&ok(i-cols)){label[i-cols]=id;piece.push(i-cols);}
   if(r<rows-1&&label[i+cols]<0&&ok(i+cols)){label[i+cols]=id;piece.push(i+cols);}
  }
  piece.sort((p,q)=>p-q);
  out.push({id,cells:piece});
 }
 return out;
}

/* Centroid and principal axis of a set of cells. */
function moments(grid,cells){
 let sx=0,sy=0;
 for(const i of cells){const p=cellCentre(grid,i);sx+=p[0];sy+=p[1];}
 const cx=sx/cells.length,cy=sy/cells.length;
 let xx=0,yy=0,xy=0;
 for(const i of cells){const p=cellCentre(grid,i),dx=p[0]-cx,dy=p[1]-cy;xx+=dx*dx;yy+=dy*dy;xy+=dx*dy;}
 return {centroid:[cx,cy],axis:.5*Det.atan2(2*xy,xx-yy)};
}

/* A segment index over the network, for "which road is nearest this point". */
function lineIndex(lines,bucket){
 const segs=[],cells=new Map();
 lines.forEach((line,li)=>{
  for(let k=1;k<line.points.length;k++){
   const a=line.points[k-1],b=line.points[k],s=segs.length;
   segs.push({a,b,line:li});
   const reach=line.width/2+bucket;
   for(let y=Math.floor((Math.min(a[1],b[1])-reach)/bucket);y<=Math.floor((Math.max(a[1],b[1])+reach)/bucket);y++)
    for(let x=Math.floor((Math.min(a[0],b[0])-reach)/bucket);x<=Math.floor((Math.max(a[0],b[0])+reach)/bucket);x++){
     const key=x*1e6+y,list=cells.get(key);if(list)list.push(s);else cells.set(key,[s]);
    }
  }
 });
 return {segs,near(p){return cells.get(Math.floor(p[0]/bucket)*1e6+Math.floor(p[1]/bucket))||[];}};
}

/* A ring with a point every `step` metres along each edge. */
function densify(ring,step){
 const out=[];
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/step));
  for(let k=0;k<n;k++)out.push([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);
 }
 return out;
}

/**
 * The outline of a district laid along the roads that bound it. Each point of the cell
 * outline within reach of a road moves to that road's edge (its centre line offset by
 * half its width and the verge, on the district's side); the rest stay on the cells.
 * Returns {ring, edges} where edges[i] is 1 when the side from point i to i + 1 runs
 * along a road.
 */
function snapOutline(grid,loop,index,lines){
 const pts=densify(loop,grid.cell/2),n=pts.length,snapped=new Int32Array(n).fill(-1),out=pts.slice();
 const probes=pts.map((p,k)=>{
  const q=pts[(k+1)%n],o=pts[(k-1+n)%n];
  // The district lies on the right of its outline's walk (y south).
  const tx=q[0]-o[0],ty=q[1]-o[1],tl=Det.hypot(tx,ty)||1;
  return [p[0]-ty/tl*grid.cell*.3,p[1]+tx/tl*grid.cell*.3];
 });
 // The nearest point of one road (or of any, line < 0) to p, within reach of its edge.
 const nearest=(p,only)=>{
  let best=null;
  for(const s of index.near(p)){
   const seg=index.segs[s];
   if(only>=0&&seg.line!==only)continue;
   const {a,b}=seg,line=lines[seg.line];
   const dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L2));
   const f=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(p[0]-f[0],p[1]-f[1])-line.width/2;
   if(d>grid.cell*2)continue;
   if(!best||d<best.d)best={d,f,a,b,line:seg.line,t};
  }
  return best;
 };
 const label=new Int32Array(n).fill(-1);
 for(let k=0;k<n;k++){
  const best=nearest(pts[k],-1);
  // Past a road's end the outline keeps to the cells.
  if(best&&!((best.t<=0||best.t>=1)&&best.d>grid.cell*.5))label[k]=best.line;
 }
 // A point or two that went to another road, or to none, between points along one road
 // follows its neighbours: left alone they cut notches into the outline.
 for(let pass=0;pass<2;pass++){
  const next=label.slice();
  for(let k=0;k<n;k++){
   const a=label[(k-1+n)%n],b=label[(k+1)%n],a2=label[(k-2+n)%n],b2=label[(k+2)%n];
   if(a===b&&a!==label[k])next[k]=a;
   else if(a2===b2&&a2===a&&a!==label[k])next[k]=a;
   else if(label[k]>=0&&a!==label[k]&&b!==label[k])next[k]=a===b?a:-1;
  }
  label.set(next);
 }
 for(let k=0;k<n;k++){
  if(label[k]<0)continue;
  const best=nearest(pts[k],label[k]);
  if(!best)continue;
  const L=Det.hypot(best.b[0]-best.a[0],best.b[1]-best.a[1])||1,u=[(best.b[0]-best.a[0])/L,(best.b[1]-best.a[1])/L];
  const side=Math.sign(u[0]*(probes[k][1]-best.a[1])-u[1]*(probes[k][0]-best.a[0]))||1;
  const off=lines[best.line].width/2+VERGE_M;
  out[k]=[best.f[0]-u[1]*side*off,best.f[1]+u[0]*side*off];
  snapped[k]=best.line;
 }
 // Simplify each run along one road (or along none) on its own, so the corners where a
 // run starts and ends are kept and every side knows what it runs beside.
 const starts=[];
 for(let k=0;k<n;k++)if(snapped[k]!==snapped[(k-1+n)%n])starts.push(k);
 if(!starts.length)starts.push(0);
 const ring=[],edges=[];
 for(let r=0;r<starts.length;r++){
  const from=starts[r],to=starts[(r+1)%starts.length];
  const run=[];
  for(let k=from;;k=(k+1)%n){run.push(k);if(k===(to-1+n)%n)break;}
  run.push(to);
  // Along a road the outline is the road's edge; elsewhere (the town's edge, a shore) it
  // is the cells' staircase smoothed into a line that wanders as the ground does.
  const pts2=snapped[from]>=0?run.map(k=>out[k]):smoothLoop(run.map(k=>out[k]),grid.cell,{closed:false});
  const kept=simplifyIndices(pts2,snapped[from]>=0?1.5:grid.cell*.2);
  const along=snapped[from]>=0;
  for(let j=0;j+1<kept.length;j++){
   const last=j+2===kept.length;
   ring.push(pts2[kept[j]]);
   edges.push(along&&(!last||snapped[to]>=0)?1:0);
  }
 }
 // Drop repeated points and spikes (a corner that doubles straight back).
 for(let pass=0;pass<4;pass++){
  let changed=false;
  for(let k=ring.length-1;k>=0&&ring.length>3;k--){
   const a=ring[(k-1+ring.length)%ring.length],p=ring[k],b=ring[(k+1)%ring.length];
   const ux=p[0]-a[0],uy=p[1]-a[1],vx=b[0]-p[0],vy=b[1]-p[1],lu=Det.hypot(ux,uy),lv=Det.hypot(vx,vy);
   if(lu<.5||lv<.5||(ux*vx+uy*vy)/(lu*lv)<-.985){ring.splice(k,1);edges.splice(k,1);changed=true;}
  }
  if(!changed)break;
 }
 return {ring,edges};
}

/** The least ground an open place left between the roads is kept for (smaller is road). */
export const SLIVER_MIN_M2=300;

/* Whether a piece of ground is closed in by the roads: most of the cells round it are
   road (rather than the town's edge or the water). */
function enclosed(grid,cells,barrier,foot){
 const {cols,rows}=grid;
 let road=0,other=0;
 const own=new Set(cells);
 for(const i of cells){
  const c=i%cols,r=(i-c)/cols;
  for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1]]){
   const cc=c+dx,rr=r+dy;
   if(cc<0||rr<0||cc>=cols||rr>=rows){other++;continue;}
   const j=rr*cols+cc;
   if(own.has(j))continue;
   if(barrier[j]&&foot.inside[j])road++;else other++;
  }
 }
 return road>=.75*(road+other);
}

/**
 * The open place a sliver between the roads becomes, as an old city kept them: in the
 * old town a paved square where the streets meet, or (on the larger ones) a churchyard;
 * further out a green or garden, now and then a churchyard. Each reads only the
 * sliver's own era, size and id.
 */
/** The district type each open place is: a paved square, a green, a churchyard's cemetery. */
export const PLACE_TYPE={square:'square',garden:'green',churchyard:'cemetery'};
export function sliverPlace(d,{lastWalled,faith='auto'}){
 const h=hash32(d.id+':place'),inner=d.era===0||d.era<=lastWalled;
 // A city asked for few or no temples keeps no churchyard between its roads: a green.
 const yard=faith==='auto'?'churchyard':'garden';
 if(inner)return d.area_m2<1500||h%3===0?'square':h%3===1?yard:'garden';
 return d.area_m2>=1500&&h%4===0?yard:'garden';
}

/** How many temples a recipe asks for (Temples and churches, recipe.settlement.faith):
    'auto' as the city would have them, 'few' (its principal temple alone) or 'none'. */
export function faithOf(recipe){
 const faith=recipe?.settlement?.faith;
 return faith==='few'||faith==='none'?faith:'auto';
}
/** Landmark kinds that are houses of prayer, which a city with no temples does not raise. */
export const WORSHIP_LANDMARKS=new Set(['cathedral','temple','church','abbey','chapel','shrine','mosque','monastery']);

/* Fraction along a direction of a point from the centre, -1 to 1 across the city. */
const along=(p,centre,u,reach)=>((p[0]-centre[0])*u[0]+(p[1]-centre[1])*u[1])/(reach||1);

/**
 * The type and pattern a district takes from where it stands. Each rule reads only the
 * district's own place (its era, its shore, its side of the city), never a ranking among
 * its neighbours, so redrawing one district never retypes another.
 */
export function autoType(d,{eras,lastWalled,population,industryAllowed,faith='auto'}){
 const h=hash32(d.id);
 if(d.hasCentre)return 'old-town';
 // A city of one era (a style's planned town) is old town throughout, but its quarters
 // still have their characters: before, every one of a star fort's or a medina's
 // districts was an old town, and each was named "Old" something.
 const single=d.era===0&&eras.length===1;
 if(d.era===0&&!single)return 'old-town';
 if(d.hasSatellite)return 'market';
 const era=eras[d.era]||eras.at(-1),outside=d.era>lastWalled,inner=d.era===1||single;
 // A small town has its centre, its waterside and its houses; no quarters of gentry,
 // temples, works or slums of its own.
 if(population<SMALL_TOWN)return d.shoreShare>=.1&&d.navigable&&h%3===0?'docks':single?'old-town':'residential';
 if(d.shoreShare>=.1&&d.navigable){
  if(era.industry&&industryAllowed&&(d.downstream>.15||d.downwind>.3)&&h%3===0)return 'industry';
  return h%4===3?'warehouse':'docks';
 }
 if(era.industry&&industryAllowed&&d.downwind>.35&&h%3===0)return 'industry';
 if(outside&&d.edge>.15&&population>=60000&&h%6===1)return 'slums';
 // A planned town of one era keeps its gentry to a quarter or so, not half its wards.
 if((d.upwind>.3||d.upslope>.35)&&d.era<=2&&h%(single?4:2)===0)return 'wealthy';
 if(inner&&h%9===0)return 'civic';
 // A city asked for few or no temples has no temple quarter: its precinct is the city's
 // offices, or houses.
 if(inner&&h%9===1)return faith==='auto'?'temple':h%2?'civic':single?'old-town':'residential';
 if(population>=200000&&inner&&h%13===2)return 'university';
 if(single)return 'old-town';
 // A park is a few hectares of a city's newer ground: a coastal capital of 80,000 had
 // a whole outer district of 80 hectares as a wood with paths, more than its old town.
 if(d.era>=2&&h%19===3&&d.area_m2<=PARK_MAX_M2)return 'park';
 // A city's burial ground is a few hectares at its edge: a whole outer district of fifty
 // hectares of graves (a city of 60,000 had one) is houses, as its neighbours are.
 if(d.edge>.2&&h%17===4&&d.area_m2<=CEMETERY_MAX_M2)return 'cemetery';
 if(population>=300000&&d.era===eras.length-1&&h%23===5)return 'barracks';
 // A farm district is a few fields and farmsteads on the city's rim: one of 140 hectares
 // stood among a river city's newest quarters, houses all round it.
 if(d.era===eras.length-1&&eras.length>=3)return h%11===0&&d.edge>=.3&&d.area_m2<=FARM_MAX_M2?'farm':'suburb';
 return 'residential';
}
// Compare the median with 2% in one pass. For a split down the middle
// the two nearest values straddling the threshold decide the mean.
function flatWard(d,grid){
 if(!grid||!d.cells?.length)return d.slope<.02;
 let below=0,lo=-Infinity,hi=Infinity;
 for(const i of d.cells){
  const s=grid.slope[i];
  if(s<.02){below++;lo=Math.max(lo,s);}else hi=Math.min(hi,s);
 }
 return below*2===d.cells.length?lo+hi<.04:below*2>d.cells.length;
}

// Score actual street frontages, not the order of blocks in a chunk.
// Bearings below are radians, opposed directions count as one axis.
export function frontageBearings(boundary=[],edges=[]){
 const lengths=new Float64Array(12);
 for(let i=0;i<boundary.length;i++){
  if(edges.length&&!edges[i])continue;
  const [x,y]=boundary[i],[u,v]=boundary[(i+1)%boundary.length];
  const bin=(Math.round(12*Det.atan2(v-y,u-x)/Math.PI)+12)%12;
  lengths[bin]+=Det.hypot(u-x,v-y);
 }
 // A bend of one bin is still a street, not a new approach.
 const selected=[],longest=Math.max(...lengths);
 while(selected.length<4){
  const max=Math.max(...lengths);
  if(max<Math.max(15,longest*.24))break;
  const i=lengths.indexOf(max);
  selected.push(i*Math.PI/12);
  lengths[(i+11)%12]=lengths[i]=lengths[(i+1)%12]=0;
 }
 return selected;
}

export function scorePattern(ward,{slope=0,valleyAxis=null,water=0,bearings=[],style=null}={}){
 // Explicit plans win. A slope or a valley (9–10) then outweighs a
 // quarter's ordinary trade (4–6). The shore can lead a ward along the
 // bank (7). Three or more converging axes favour a radial centre (7).
 const {type,late=0}=ward;
 if(PATTERNS.includes(style))return style;
 const scores={organic:3,radial:0,mixed:0,insulae:0,suburb:0,grid:0,linear:0,contour:0};
 switch(type){
  case 'town':
   if(PATTERNS.includes(ward.pattern))scores[ward.pattern]=5;
   if(bearings.length>=3)scores.radial=7;
   break;
  case 'old-town':case 'slums':case 'craft':scores.organic=6;break;
  case 'market':case 'temple':case 'civic':
   scores.radial=bearings.length>=3?7:2;break;
  case 'suburb':scores[bearings.length>=3?'mixed':'suburb']=5;break;
  case 'farm':scores.suburb=5;break;
  case 'wealthy':scores.radial=bearings.length>=3?7:2;scores.grid=5;break;
  case 'residential':
   if(late>=.67)scores.grid=5;
   else if(late>=.34)scores[bearings.length===2&&ward.flat?'insulae':'mixed']=4;
   break;
  default:scores.grid=6;
 }
 // Above 15% the floor narrows to terraces. A straight strip along
 // the valley can lose half the housing even beside the river.
 if(slope>.08)scores.contour=slope>=.15?11:9;
 if(Number.isFinite(valleyAxis))scores.linear=10;
 if(water>.18&&!['warehouse','docks','industry'].includes(type))scores.linear=Math.max(7,scores.linear);
 if(!ward.allowGrid)scores.grid=scores.insulae=0;
 let best='organic';
 for(const k of PATTERNS)if(scores[k]>scores[best])best=k;
 return best;
}

export function autoPattern(type,d,eras,recipe,grid,field){
 const preferred=streetGrammar(recipe)?.pattern;
 if(PATTERNS.includes(preferred))return preferred;
 const planned=plannedTown(recipe),flat=flatWard(d,grid);
 // A requested rectangular style is surveyed even on rising ground.
 // An ordinary grid layout still terraces steep residential streets.
 const style=recipe.settlement?.districtPattern||(d.slope>.08?null:recipe.layout);
 const explicit=style==='grid'||planned&&d.era===0&&type==='old-town'?'grid':
  style==='organic'&&d.era===0?'organic':null;
 const axis=field&&d.centroid?valleyAxis(field,Math.min(400,Math.max(120,Math.sqrt(d.area_m2))),d.centroid):null;
 return scorePattern({type,late:d.era/Math.max(1,eras.length-1),flat,
  allowGrid:planned||recipe.settlement?.population>=3000&&flat},
  {slope:d.slope,valleyAxis:axis,water:d.shoreShare,bearings:frontageBearings(d.boundary,d.edges),style:explicit});
}

/**
 * Cut the footprint into districts. `net` is planArterials' answer; its `lines` gain the
 * avenues that split the larger faces. Returns {districts, ports}: each district
 * {id, cells, boundary, edges, centroid, area_m2, era, type, pattern, density, raw,
 *  ports: [{id, point, dir}], plazas, landmarks, locked, seed?}.
 */
export function planDistricts(grid,foot,net,{eras,population,intent,centre,satellites=[],field,recipe,quay=null,relief=null,groundPerLot=1}){
 const {cols}=grid,cellM2=grid.cell*grid.cell,faith=faithOf(recipe);
 const crossroads=Math.max(0,Math.min(.3,Number(recipe?.worldContext?.crossroads?.growth)||0));
 const landings=crossroads?(net.bridges||[]).flatMap(b=>[b.a,b.b]):[];
 const barrier=new Uint8Array(grid.n);
 for(const line of net.lines)if(line.kind!=='bridge')rasterLine(grid,line.points,line.width,i=>{barrier[i]=1;});
 const label=new Int32Array(grid.n).fill(-1);
 let next=0;
 const cells=[];
 for(let i=0;i<grid.n;i++)if(foot.inside[i])cells.push(i);
 const free=i=>foot.inside[i]===1&&!barrier[i];
 // The smallest district: half a hectare, or a twelfth of a small town's ground.
 const minCells=Math.max(4,Math.ceil(Math.min(5000,cells.length*cellM2/12)/cellM2));
 // A piece smaller than that, closed in by the roads (a triangle where high roads, ring
 // roads and the river meet), is not left bare: it is an open place of its own (sliver).
 const slivers=[];
 const keep=pieces=>pieces.filter(r=>{
  if(r.cells.length>=minCells)return true;
  if(r.cells.length*cellM2>=SLIVER_MIN_M2&&enclosed(grid,r.cells,barrier,foot))slivers.push({...r,sliver:true});
  return false;
 });
 let queue=keep(components(grid,cells,free,label,()=>next++));
 const capacity=r=>r.cells.reduce((s,i)=>s+foot.capacity[i],0);
 const mark=new Int32Array(grid.n);
 let stamp=0;
 const regions=[];
 // Split the faces too large for one fill with avenues, until every one fits.
 for(let guard=0;queue.length&&guard<4000;guard++){
  const r=queue.shift();
  const member=i=>label[i]===r.id;
  const loops=traceLoops(grid,member,r.cells);
  const holes=loops.filter(l=>loopArea(l)<0);
  const big=r.cells.length*cellM2>MAX_DISTRICT_M2*Math.max(1,groundPerLot)||capacity(r)>MAX_DISTRICT_PEOPLE;
  if((!big&&!holes.length)||r.cells.length<minCells*4||r.splits>=8){r.loops=loops;regions.push(r);continue;}
  const m=moments(grid,r.cells);
  // Across the long axis through the middle; through a hole, to open the ring.
  let through=m.centroid,angle=m.axis+Math.PI/2;
  if(holes.length&&!big){const h=holes[0];through=h.reduce((s,p)=>[s[0]+p[0]/h.length,s[1]+p[1]/h.length],[0,0]);angle=m.axis;}
  const u=[Det.cos(angle),Det.sin(angle)];
  let reach=0;for(const i of r.cells){const p=cellCentre(grid,i);reach=Math.max(reach,Det.hypot(p[0]-through[0],p[1]-through[1]));}
  // The cut runs where the cut line crosses this face, in pieces.
  const pieces=[];let run=null;
  for(let t=-reach-grid.cell;t<=reach+grid.cell;t+=grid.cell/3){
   const p=[through[0]+u[0]*t,through[1]+u[1]*t],i=cellOf(grid,p),on=i>=0&&member(i);
   if(on){if(!run)run=[p];else run[1]=p;}
   else if(run){pieces.push(run);run=null;}
  }
  if(run)pieces.push(run);
  let cut=0;
  for(const [k,piece] of pieces.entries()){
   if(piece.length<2)continue;
   // Run on to the road or water that bounds the face.
   const a=[piece[0][0]-u[0]*grid.cell,piece[0][1]-u[1]*grid.cell],b=[piece[1][0]+u[0]*grid.cell,piece[1][1]+u[1]*grid.cell];
   const id=`v${r.cells[0].toString(36)}-${(r.splits||0)}${k?'-'+k:''}`;
   net.lines.push({id,points:[a,b],class:'town',width:9,kind:'avenue'});
   rasterLine(grid,[a,b],9,i=>{if(member(i)){barrier[i]=1;cut++;}});
  }
  if(!cut){r.splits=8;queue.push(r);continue;}
  // Flood again within this face only.
  stamp++;
  for(const i of r.cells){label[i]=-1;mark[i]=stamp;}
  const parts=keep(components(grid,r.cells,i=>mark[i]===stamp&&!barrier[i],label,()=>next++));
  for(const p of parts){p.splits=(r.splits||0)+1;queue.push(p);}
 }
 for(const r of slivers){r.loops=traceLoops(grid,i=>label[i]===r.id,r.cells);regions.push(r);}

 // Ids: the author's painted district, or the face's first cell.
 const painted=(intent.districts||[]).filter(d=>isRing(d.polygon));
 const byId=new Map((intent.districts||[]).filter(d=>!isRing(d.polygon)&&d.id).map(d=>[String(d.id),d]));
 regions.sort((p,q)=>p.cells[0]-q.cells[0]);
 const used=new Map();
 // Bridges and stairs cross ground no district stands on: no outline follows them and no
 // street meets them part way.
 const roads=net.lines.filter(l=>l.kind!=='bridge'&&l.kind!=='stair');
 const index=lineIndex(roads,grid.cell*4);
 const layout=layoutOf(recipe);
 const walls=(net.walls||[]).filter(w=>w.closed!==false&&w.ring?.length>=3&&!w.citadel);
 const lastWalled=eras.reduce((k,era,i)=>era.walled?i:k,-1);
 // A loop, not Math.max(...cells): a large city has more cells than a call takes arguments.
 let reachAll=1;
 for(const i of cells){const p=cellCentre(grid,i);reachAll=Math.max(reachAll,Det.hypot(p[0]-centre[0],p[1]-centre[1]));}
 const windTo=Number.isFinite(recipe.worldContext?.evidence?.prevailing_wind_deg)?[Det.sin((recipe.worldContext.evidence.prevailing_wind_deg+180)*Math.PI/180),-Det.cos((recipe.worldContext.evidence.prevailing_wind_deg+180)*Math.PI/180)]:[1,0];
 const flow=recipe.waterSystem?.surface==='river'&&Number.isFinite(recipe.waterSystem.bearingDeg)?[Det.sin(recipe.waterSystem.bearingDeg*Math.PI/180),-Det.cos(recipe.waterSystem.bearingDeg*Math.PI/180)]:null;
 const centreCell=cellOf(grid,centre),hCentre=field.heightAt(centre);
 // The heights the quarters are judged against: the city's own, or those its first plan
 // found (a replan), so a hill drawn in one place does not make another quarter 'upslope'.
 let hMin=Infinity,hMax=-Infinity;for(const i of cells){hMin=Math.min(hMin,grid.height[i]);hMax=Math.max(hMax,grid.height[i]);}
 if(relief)[hMin,hMax]=relief;
 const districts=[];
 for(const r of regions){
  const m=moments(grid,r.cells);
  const paint=painted.find(d=>inRing(m.centroid,d.polygon));
  let id=paint?String(paint.id):`d${r.cells[0].toString(36)}`;
  const n=used.get(id)||0;used.set(id,n+1);
  if(n)id=`${id}-${n+1}`;
  const outer=r.loops.filter(l=>loopArea(l)>0).sort((p,q)=>loopArea(q)-loopArea(p))[0];
  if(!outer)continue;
  const {ring,edges}=snapOutline(grid,outer,index,roads);
  if(ring.length<3)continue;
  // Where the district stands.
  const tally=new Map();let shore=0,navigable=false,edge=0,h=0,slope=0;
  for(const i of r.cells){
   tally.set(foot.era[i],(tally.get(foot.era[i])||0)+1);
   h+=grid.height[i];slope+=grid.slope[i];
   const c=i%cols,row=(i-c)/cols;
   let wet=false,out=false;
   for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1],[2,0],[-2,0],[0,2],[0,-2]]){
    const cc=c+dx,rr=row+dy;
    if(cc<0||rr<0||cc>=cols||rr>=grid.rows){out=true;continue;}
    const j=rr*cols+cc,b=grid.water[j];
    // Rivers and canals are navigable along their banks; a sea or lake only where its
    // shore is one a boat can come to (`quay`, from B's shore classes), not a cliff.
    if(b){wet=true;const kind=grid.bodies[b-1].kind;if(kind==='river'||kind==='canal'||(kind==='sea'||kind==='lake')&&(!quay||quay[i]))navigable=true;}
    else if(!foot.inside[j])out=true;
   }
   if(wet)shore++;if(out)edge++;
  }
  const era=[...tally].sort((p,q)=>q[1]-p[1]||p[0]-q[0])[0][0];
  const perimeterCells=Math.max(1,Math.sqrt(r.cells.length)*4);
  const d={id,cells:r.cells,boundary:ring,edges,centroid:m.centroid,area_m2:r.cells.length*cellM2,era,
   hasCentre:r.cells.includes(centreCell),hasSatellite:satellites.some(p=>r.cells.some(i=>{const q=cellCentre(grid,i);return Det.hypot(q[0]-p[0],q[1]-p[1])<grid.cell*3;})),
   shoreShare:shore/perimeterCells,navigable,edge:edge/perimeterCells,
   downwind:along(m.centroid,centre,windTo,reachAll),upwind:-along(m.centroid,centre,windTo,reachAll),
   downstream:flow?along(m.centroid,centre,flow,reachAll):0,
   upslope:hMax>hMin+5?(h/r.cells.length-hCentre)/(hMax-hMin):0,slope:slope/r.cells.length,
   capacity:capacity(r)};
  const over=byId.get(id)||paint||{};
  // A sliver's open place: a paved square, a churchyard or a garden (sliverPlace), of
  // its own type (PLACE_TYPE); a churchyard is a cemetery that keeps its own name.
  const place=r.sliver&&!DISTRICT_TYPES.includes(over.type)?sliverPlace(d,{lastWalled,faith}):null;
  if(place)d.place=place;
  d.type=DISTRICT_TYPES.includes(over.type)?over.type:place?PLACE_TYPE[place]:autoType(d,{eras,lastWalled,population,industryAllowed:true,faith});
  // Use the circuit on the map, including walls placed by hand. In an
  // open town the first era is the core and later growth is outside it.
  const inside=walls.length?walls.some(w=>inRing(d.centroid,w.ring)):d.era===0;
  const preferred=inside?layout.inside:layout.outside;
  d.pattern=PATTERNS.includes(over.pattern)?over.pattern:preferred||autoPattern(d.type,d,eras,recipe,grid,field);
  d.density=Number.isFinite(over.density)?Math.max(.2,Math.min(3,over.density)):1;
  // A city where the world's highways meet or cross its river (world/settlement_context.py
  // crossroads_growth) is built up the more at the meeting: its centre's districts and
  // those at the high roads' bridges hold that share more people for their ground.
  if(crossroads&&!Number.isFinite(over.density)&&(d.hasCentre||landings.some(p=>r.cells.some(i=>{const q=cellCentre(grid,i);return Det.hypot(q[0]-p[0],q[1]-p[1])<grid.cell*3;}))))d.density*=1+crossroads;
  d.locked=!!over.locked;
  if(Number.isInteger(over.seed))d.seed=over.seed>>>0;
  if(over.name)d.name=String(over.name).slice(0,80);
  d.raw=d.capacity*TYPE_PEOPLE[d.type]*d.density;
  d.ports=[];d.plazas=[];d.landmarks=[];
  districts.push(d);
 }
 // The district each cell belongs to, for ports, plazas and landmarks.
 const owner=new Int32Array(grid.n).fill(-1);
 districts.forEach((d,k)=>{for(const i of d.cells)owner[i]=k;});
 const ownerNear=(p,rings=3)=>{
  const i=cellOf(grid,p);
  if(i<0)return -1;
  if(owner[i]>=0)return owner[i];
  const c=i%cols,r=(i-c)/cols;
  for(let k=1;k<=rings;k++)for(let dy=-k;dy<=k;dy++)for(let dx=-k;dx<=k;dx++){
   const cc=c+dx,rr=r+dy;
   if(cc<0||rr<0||cc>=cols||rr>=grid.rows)continue;
   const o=owner[rr*cols+cc];if(o>=0)return o;
  }
  return -1;
 };
 const ports=[];
 for(const line of roads){
  for(const port of portsAlong(line)){
   const n=[-port.tangent[1],port.tangent[0]],sides=[];
   for(const side of [1,-1]){
    let k=-1;
    for(const reach of [line.width/2+grid.cell*.6,line.width/2+grid.cell*1.2]){
     const i=cellOf(grid,[port.point[0]+n[0]*side*reach,port.point[1]+n[1]*side*reach]);
     if(i>=0&&owner[i]>=0){k=owner[i];break;}
    }
    sides.push(k);
    if(k<0)continue;
    const off=line.width/2+VERGE_M;
    districts[k].ports.push({id:port.id,point:[port.point[0]+n[0]*side*off,port.point[1]+n[1]*side*off],dir:[n[0]*side,n[1]*side]});
   }
   if(sides.some(k=>k>=0))ports.push({id:port.id,arterial:line.id,s:port.s,point:port.point,districts:sides.map(k=>k>=0?districts[k].id:null)});
  }
 }
 for(const plaza of intent.plazas||[]){
  if(!Array.isArray(plaza.point))continue;
  const k=ownerNear(plaza.point);
  if(k<0)continue;
  const kept={id:String(plaza.id),point:[plaza.point[0],plaza.point[1]],size:Math.max(20,Math.min(400,Number(plaza.size)||60))};
  for(const key of ['shape','width','length','angle','kind','market','marketDay','paving'])if(plaza[key]!==undefined)kept[key]=plaza[key];
  districts[k].plazas.push(kept);
 }
 for(const mark of intent.landmarks||[]){
  if(!Array.isArray(mark.point)||isObjectMark(mark))continue;
  // A city with no temples raises none of the houses of prayer a style lays; one the
  // author placed by hand is theirs, and is built.
  if(faith==='none'&&WORSHIP_LANDMARKS.has(String(mark.kind||'cathedral'))&&String(mark.id).startsWith('style-'))continue;
  const k=ownerNear(mark.point);
  if(k>=0)districts[k].landmarks.push({id:String(mark.id),point:[mark.point[0],mark.point[1]],kind:String(mark.kind||'cathedral'),size:Number(mark.size)||null});
 }
 return {districts,ports,barrier,owner,relief:[Math.round(hMin*100)/100,Math.round(hMax*100)/100]};
}
