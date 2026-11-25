/* SPDX-License-Identifier: MIT
 * CartoVox settlement outline: the shape the built blocks actually add up to.
 *
 * The old engine chose a silhouette before it placed anything, which is why every
 * settlement had the same rounded blob. A convex hull of the blocks is no better: it
 * fills in every bay and inlet, so a harbour row and a hilltop ring come out the same
 * convex lozenge.
 *
 * This rasterises the built blocks, closes the gaps between them (dilate then erode, a
 * morphological close), and traces the result. Streets and yards inside the town get
 * bridged; a genuine notch between two quarters survives. No polygon-clipping library.
 */
import {simplify, bbox, dist, convexHull, area as ringArea} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

/** Scanline-fill one ring into the grid. */
function fillRing(grid,cols,rows,x0,y0,cell,ring){
 let minY=Infinity,maxY=-Infinity;
 for(const p of ring){if(p[1]<minY)minY=p[1];if(p[1]>maxY)maxY=p[1];}
 const iy0=Math.max(0,Math.floor((minY-y0)/cell)),iy1=Math.min(rows-1,Math.ceil((maxY-y0)/cell));
 for(let iy=iy0;iy<=iy1;iy++){
  const y=y0+(iy+.5)*cell,xs=[];
  for(let i=0,j=ring.length-1;i<ring.length;j=i++){
   const a=ring[i],b=ring[j];
   if((a[1]>y)!==(b[1]>y))xs.push(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]));
  }
  if(xs.length<2)continue;
  xs.sort((p,q)=>p-q);
  for(let k=0;k+1<xs.length;k+=2){
   const ix0=Math.max(0,Math.floor((xs[k]-x0)/cell)),ix1=Math.min(cols-1,Math.ceil((xs[k+1]-x0)/cell));
   for(let ix=ix0;ix<=ix1;ix++)grid[iy*cols+ix]=1;
  }
 }
}

/**
 * Separable max (dilate) or min (erode) over a square window of `r` cells.
 * Written as two explicit passes: a single generic pass with flipped width and height
 * indexes the wrong array on the vertical sweep, which silently makes dilation shrink.
 */
function morph(grid,cols,rows,r,dilate){
 if(r<=0)return grid;
 const mid=new Uint8Array(grid.length),out=new Uint8Array(grid.length);
 for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
  let value=dilate?0:1;
  for(let k=-r;k<=r;k++){
   const c=x+k,sample=(c<0||c>=cols)?0:grid[y*cols+c];
   value=dilate?(value|sample):(value&sample);
  }
  mid[y*cols+x]=value;
 }
 for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
  let value=dilate?0:1;
  for(let k=-r;k<=r;k++){
   const c=y+k,sample=(c<0||c>=rows)?0:mid[c*cols+x];
   value=dilate?(value|sample):(value&sample);
  }
  out[y*cols+x]=value;
 }
 return out;
}

/**
 * Trace the boundary of the filled region containing `seed`, in cell coordinates.
 * Square tracing with a Jacob stopping condition: follow the edge, turning right on
 * filled cells and left on empty ones.
 */
function traceComponent(grid,cols,rows,visited){
 let start=-1;
 for(let i=0;i<grid.length;i++){
  if(grid[i]&&!visited[i]){start=i;break;}
 }
 if(start<0)return null;
 const sx=start%cols,sy=(start-sx)/cols;
 const filled=(x,y)=>x>=0&&y>=0&&x<cols&&y<rows&&grid[y*cols+x]===1;
 // Moore-neighbourhood boundary following, clockwise from due west.
 const dirs=[[1,0],[1,1],[0,1],[-1,1],[-1,0],[-1,-1],[0,-1],[1,-1]];
 const path=[];
 let cx=sx,cy=sy,dir=6,guard=0;
 const cap=cols*rows*4+64;
 do{
  path.push([cx,cy]);
  visited[cy*cols+cx]=1;
  let moved=false;
  for(let k=0;k<8;k++){
   const d=(dir+6+k)%8,[dx,dy]=dirs[d];
   if(filled(cx+dx,cy+dy)){cx+=dx;cy+=dy;dir=d;moved=true;break;}
  }
  if(!moved)break;
  if(++guard>cap)break;
 }while(!(cx===sx&&cy===sy));
 // mark the whole component so the next call finds a different one
 const stack=[start];visited[start]=2;
 while(stack.length){
  const i=stack.pop(),x=i%cols,y=(i-x)/cols;
  for(const [dx,dy] of dirs){
   const nx=x+dx,ny=y+dy;
   if(!filled(nx,ny))continue;
   const j=ny*cols+nx;
   if(visited[j]===2)continue;
   visited[j]=2;stack.push(j);
  }
 }
 return path;
}

/**
 * The built-up outline of a settlement.
 * `rings` are the built block polygons. Returns one ring per connected built area,
 * largest first; water can legitimately split a town into two banks.
 */
export function builtOutline(rings,options={}){
 const usable=rings.filter(r=>Array.isArray(r)&&r.length>=3);
 if(!usable.length)return [];
 const cell=options.cell??4;
 const close=options.close??12;   // bridge streets and yards this wide
 const open=options.open??8;      // pull back, leaving a modest skirt
 const pad=close+cell*4;
 const box=bbox(usable.flat());
 const x0=box.x0-pad,y0=box.y0-pad;
 const cols=Math.max(4,Math.ceil((box.w+pad*2)/cell)+1);
 const rows=Math.max(4,Math.ceil((box.h+pad*2)/cell)+1);
 if(cols*rows>6e6)return [];// refuse to allocate an absurd raster; caller falls back
 let grid=new Uint8Array(cols*rows);
 for(const ring of usable)fillRing(grid,cols,rows,x0,y0,cell,ring);
 grid=morph(grid,cols,rows,Math.round(close/cell),true);
 grid=morph(grid,cols,rows,Math.round(open/cell),false);

 const visited=new Uint8Array(grid.length),out=[];
 for(let guard=0;guard<24;guard++){
  const path=traceComponent(grid,cols,rows,visited);
  if(!path||path.length<8)break;
  const world=path.map(([ix,iy])=>[x0+(ix+.5)*cell,y0+(iy+.5)*cell]);
  const ring=simplify(world,options.epsilon??3);
  if(ring.length>=4)out.push(ring);
 }
 out.sort((a,b)=>span(b)-span(a));
 return out;
}

const span=ring=>{const b=bbox(ring);return b.w*b.h;};

/** Every traced component of a raster, as rings in sheet metres, largest first. */
function traceAll(grid,cols,rows,x0,y0,cell,epsilon){
 const visited=new Uint8Array(grid.length),out=[];
 for(let guard=0;guard<32;guard++){
  const path=traceComponent(grid,cols,rows,visited);
  if(!path)break;
  if(path.length<8)continue;
  const ring=simplify(path.map(([ix,iy])=>[x0+(ix+.5)*cell,y0+(iy+.5)*cell]),epsilon);
  if(ring.length>=4)out.push(ring);
 }
 return out.sort((a,b)=>span(b)-span(a));
}

/**
 * A ring grown outward by `grow` metres: the land a waterside street keeps back from a
 * lake or the sea. Only the part inside `window` (a half-width about the origin) is
 * rasterised, which is all a plan can reach; the far shore is left as it was.
 */
export function grownRing(ring,{grow,cell=2,window=Infinity}){
 if(!ring||ring.length<3)return null;
 const b=bbox(ring),pad=grow+cell*3;
 const x0=Math.max(b.x0,-window)-pad,y0=Math.max(b.y0,-window)-pad,x1=Math.min(b.x1,window)+pad,y1=Math.min(b.y1,window)+pad;
 if(x1<=x0||y1<=y0)return null;
 cell=Math.max(cell,Math.sqrt((x1-x0)*(y1-y0)/3e6));
 const cols=Math.ceil((x1-x0)/cell)+1,rows=Math.ceil((y1-y0)/cell)+1;
 let grid=new Uint8Array(cols*rows);
 fillRing(grid,cols,rows,x0,y0,cell,ring);
 grid=morph(grid,cols,rows,Math.max(1,Math.round(grow/cell)),true);
 const outer=traceAll(grid,cols,rows,x0,y0,cell,cell*.6)[0]||null;
 return outer&&keyholed(outer,grid,cols,rows,x0,y0,cell);
}

/* Dry ground the grown water closes round and does not cover (an island, its shore
   grown in by the quay's margin): pockets of at least this many square metres. */
const GROWN_ISLAND_MIN_M2=2000;

/* `outer` (a grown ring's traced outline) with each island the grown grid closes round
   cut back out of it as a keyhole: in along a zero-width slit, round the island, and
   back, so the point-in-ring test leaves it dry. The outline alone covered its islands:
   a town on a small drawn island stood wholly in its sea's quay margin and placed no one. */
function keyholed(outer,grid,cols,rows,x0,y0,cell){
 // Empty cells the sheet's edge cannot reach without crossing water are islands.
 const open=new Uint8Array(grid.length),stack=[];
 const reach=i=>{if(!grid[i]&&!open[i]){open[i]=1;stack.push(i);}};
 for(let x=0;x<cols;x++){reach(x);reach((rows-1)*cols+x);}
 for(let y=0;y<rows;y++){reach(y*cols);reach(y*cols+cols-1);}
 while(stack.length){
  const i=stack.pop(),x=i%cols,y=(i-x)/cols;
  if(x>0)reach(i-1);
  if(x<cols-1)reach(i+1);
  if(y>0)reach(i-cols);
  if(y<rows-1)reach(i+cols);
 }
 const island=new Uint8Array(grid.length);
 let any=false;
 for(let i=0;i<grid.length;i++)if(!grid[i]&&!open[i]){island[i]=1;any=true;}
 if(!any)return outer;
 const holes=traceAll(island,cols,rows,x0,y0,cell,cell*.6).filter(ring=>Math.abs(ringArea(ring))>=GROWN_ISLAND_MIN_M2);
 let ring=outer;
 for(const hole of holes){
  let best=Infinity,bi=0,bj=0;
  for(let a=0;a<ring.length;a++)for(let b=0;b<hole.length;b++){
   const d=(ring[a][0]-hole[b][0])**2+(ring[a][1]-hole[b][1])**2;
   if(d<best){best=d;bi=a;bj=b;}
  }
  ring=[...ring.slice(0,bi+1),...hole.slice(bj),...hole.slice(0,bj+1),...ring.slice(bi)];
 }
 return ring;
}

/**
 * The low ground along a river: every point within `grow` metres of its water, inside
 * the sheet (`half`), and outside each `exclude` ring (the town). Returns rings, largest
 * first. The water meadows and pasture of the floodplain are drawn on it, and the plough
 * keeps off it.
 */
export function floodplainRings(ring,{grow,half,exclude=[],cell=null}){
 if(!ring||ring.length<3||!(grow>0))return [];
 const span=2*half+2*grow;
 cell=Math.max(cell??Math.max(3,grow/6),span/2000);
 const x0=-half-grow,y0=-half-grow,C=Math.ceil(span/cell)+1,R=C;
 let grid=new Uint8Array(C*R);
 fillRing(grid,C,R,x0,y0,cell,ring);
 // Grown by a disc, not a square: a square window drew the floodplain as a band of
 // right angles wherever the river ran along a grid axis.
 {const r=Math.max(1,Math.round(grow/cell)),disc=[];for(let dy=-r;dy<=r;dy++)for(let dx=-r;dx<=r;dx++)if(dx*dx+dy*dy<=r*r+r*.5)disc.push([dx,dy]);
  const out=new Uint8Array(grid.length);
  for(let iy=0;iy<R;iy++)for(let ix=0;ix<C;ix++){if(!grid[iy*C+ix])continue;
   // Only the river's edge cells need stamping: an interior cell's disc is covered.
   if(ix>0&&ix<C-1&&iy>0&&iy<R-1&&grid[iy*C+ix-1]&&grid[iy*C+ix+1]&&grid[(iy-1)*C+ix]&&grid[(iy+1)*C+ix]){out[iy*C+ix]=1;continue;}
   for(const [dx,dy] of disc){const x=ix+dx,y=iy+dy;if(x>=0&&y>=0&&x<C&&y<R)out[y*C+x]=1;}}
  grid=out;}
 if(exclude.length){const mask=new Uint8Array(C*R);for(const r of exclude)if(r&&r.length>=3)fillRing(mask,C,R,x0,y0,cell,r);for(let k=0;k<grid.length;k++)if(mask[k])grid[k]=0;}
 // Clipped to the sheet, so a ring never runs far off it.
 for(let iy=0;iy<R;iy++)for(let ix=0;ix<C;ix++){const x=x0+(ix+.5)*cell,y=y0+(iy+.5)*cell;if(Math.abs(x)>half||Math.abs(y)>half)grid[iy*C+ix]=0;}
 return traceAll(grid,C,R,x0,y0,cell,cell*.8).filter(r=>Math.abs(ringArea(r))>grow*grow);
}

/** A wall crossing a river follows each bank's houses with a 12 m margin.
 * The span from one quarter to the other includes the channel: scaling
 * clearance to that span would enclose fields outside both quarters. */
export function townWallClearance(radius,crossesRiver){
 return crossesRiver?12:Math.max(12,radius*.05);
}

/**
 * A town wall as one surveyed circuit round the built blocks.
 *
 * The blocks are rasterised with any `fill` rings (the river between two walled banks),
 * closed over their streets and yards, and grown by `standoff`: a true offset of the
 * town's edge, so the wall never folds back on itself the way pushing each corner away
 * from the middle did. `clear(p)` empties ground the wall may not stand on (the far bank
 * of a river the town does not cross). The largest traced circuit is then simplified to
 * a small number of straight runs, as a wall is built.
 */
export function wallCircuit(rings,{cell=4,close=24,standoff=18,fill=[],fillWithin=null,clear=null,maxRuns=30,minRuns=7,hull:hullRule=true}={}){
 const usable=rings.filter(r=>Array.isArray(r)&&r.length>=3);
 if(!usable.length)return null;
 const pad=close+standoff+cell*4,box=bbox(usable.flat());
 const x0=box.x0-pad,y0=box.y0-pad;
 const cols=Math.max(4,Math.ceil((box.w+pad*2)/cell)+1),rows=Math.max(4,Math.ceil((box.h+pad*2)/cell)+1);
 if(cols*rows>6e6)return null;
 let grid=new Uint8Array(cols*rows);
 for(const ring of usable)fillRing(grid,cols,rows,x0,y0,cell,ring);
 // Fill (the river between two walled banks) only where `fillWithin` allows: the reach
 // inside the town, not the whole river across the sheet.
 if(fill.length){
  const extra=new Uint8Array(cols*rows);
  for(const ring of fill)if(ring&&ring.length>=3)fillRing(extra,cols,rows,x0,y0,cell,ring);
  for(let k=0;k<extra.length;k++)if(extra[k]&&!grid[k]){const ix=k%cols,iy=(k-ix)/cols;if(!fillWithin||fillWithin([x0+(ix+.5)*cell,y0+(iy+.5)*cell]))grid[k]=1;}
 }
 grid=morph(grid,cols,rows,Math.round((close+standoff)/cell),true);
 grid=morph(grid,cols,rows,Math.round(close/cell),false);
 // A town wall is laid out as a near-convex circuit: where the grown town is already
 // most of its own hull, the wall takes the hull, so a missing corner block does not
 // leave a square notch in the defences.
 {
  const pts=[];let filled=0;
  for(let iy=0;iy<rows;iy++)for(let ix=0;ix<cols;ix++)if(grid[iy*cols+ix]){filled++;
   const left=ix===0||!grid[iy*cols+ix-1],right=ix===cols-1||!grid[iy*cols+ix+1];if(left||right)pts.push([x0+(ix+.5)*cell,y0+(iy+.5)*cell]);}
  const hull=convexHull(pts);
  // (Not round a castle the circuit takes in at one side: its hull walled the fields
  // between the castle and the town.)
  if(hullRule&&hull.length>=3&&filled*cell*cell>=ringArea(hull)*.88){grid=new Uint8Array(cols*rows);fillRing(grid,cols,rows,x0,y0,cell,hull);}
 }
 if(clear)for(let iy=0;iy<rows;iy++)for(let ix=0;ix<cols;ix++){const k=iy*cols+ix;if(grid[k]&&clear([x0+(ix+.5)*cell,y0+(iy+.5)*cell]))grid[k]=0;}
 const outline=traceAll(grid,cols,rows,x0,y0,cell,cell*.75)[0];
 if(!outline)return null;
 let epsilon=Math.max(cell*1.5,standoff*.35),runs=simplify(outline,epsilon);
 // Straight runs, but never cut back into the glacis by more than most of it: a coarser
 // circuit ran its corners through the houses of a concave town.
 const most=Math.max(cell*1.5,standoff*.8);
 for(let i=0;i<10&&runs.length>maxRuns&&epsilon*1.35<=most;i++){epsilon*=1.35;runs=simplify(outline,epsilon);}
 for(let i=0;i<8&&runs.length<minRuns&&epsilon>cell;i++){epsilon/=1.35;runs=simplify(outline,epsilon);}
 if(runs.length>=2&&dist(runs[0],runs[runs.length-1])<epsilon)runs.pop();
 return runs.length>=3?runs:null;
}

/**
 * A surveyed wall line around an outline.
 * A wall is built to a plan, not grown, so it reads as a small number of straight runs
 * with corners rather than following every wobble of the built edge.
 */
export function surveyedWall(outline,options={}){
 if(!outline||outline.length<4)return null;
 const standoff=options.standoff??26;
 const centre=outline.reduce((acc,p)=>[acc[0]+p[0]/outline.length,acc[1]+p[1]/outline.length],[0,0]);
 const pushed=outline.map(([x,y])=>{
  const dx=x-centre[0],dy=y-centre[1],len=Det.hypot(dx,dy)||1;
  return [x+dx/len*standoff,y+dy/len*standoff];
 });
 // Simplify hard until the wall is a surveyed circuit rather than a traced edge.
 let epsilon=options.epsilon??10,runs=simplify(pushed,epsilon);
 const maxRuns=options.maxRuns??24,minRuns=options.minRuns??12;
 for(let i=0;i<8&&runs.length>maxRuns;i++){epsilon*=1.4;runs=simplify(pushed,epsilon);}
 for(let i=0;i<8&&runs.length<minRuns&&epsilon>1.5;i++){epsilon/=1.4;runs=simplify(pushed,epsilon);}
 if(runs.length>=2&&dist(runs[0],runs[runs.length-1])<epsilon)runs.pop();
 return runs.length>=3?runs:null;
}
