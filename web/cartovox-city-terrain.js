/* SPDX-License-Identifier: MIT
 * CartoVox city terrain (Delta V15): the TerrainField every planning and drawing stage
 * reads the ground through. docs/design/city-builder-v15.md §6B is the written form.
 *
 * A field is a regular grid of heights in whole decimetres (int16, owner decision D4)
 * plus the water bodies and cliffs that stand on it, in the city's frame: metres, x east,
 * y south. Phase 0 makes only flat fields (one height everywhere); world/city_site.py and
 * the author's terrain tools fill real ones through the same interface.
 */
import * as Det from './cartovox-settlement-math.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export const FIELD_FORMAT='cartovox-city-terrain';
export const FIELD_VERSION=1;
/** Height in decimetres, so int16 spans -3,276.8 m to 3,276.7 m. */
const DM=10;
const MAX_CELLS=8192;
export const WATER_KINDS=['sea','lake','river','canal','pond','salt'];
/** The kind of a salt flat: a dry pan of white crust, saved with the water but not wet
    (field.salt): walked and driven over, never built on, and no boat comes to it. */
export const SALT_KIND='salt';
/** A world's lake regime (world/hydrology.py LAKE_REGIME_NAMES) that is a salt flat. */
export const SALT_REGIME='seasonal_salt_pan';
/** Gradient (rise over run) above which ground is not built on. */
export const BUILDABLE_SLOPE=.35;

function pointInRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
function segmentDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
 return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}
function boxOf(points,pad=0){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0-pad,y0-pad,x1+pad,y1+pad];
}

/** Check one water body; returns a clean copy. A body is a polygon, or a centreline with a width. */
export function cleanWaterBody(body){
 if(!body||typeof body!=='object')throw Error(t('A water body is an object.'));
 if(typeof body.id!=='string'||!/^[A-Za-z0-9_.:-]{1,80}$/.test(body.id))throw Error(t('A water body has a short id.'));
 if(!WATER_KINDS.includes(body.kind))throw Error(t('Water is sea, lake, river, canal, pond or salt flat.'));
 if(body.kind===SALT_KIND&&body.polygon===undefined)throw Error(t('A salt flat is an outline.'));
 const points=(list,min)=>{
  if(!Array.isArray(list)||list.length<min||list.length>200000)throw Error(t('A water outline has too few or too many points.'));
  return list.map(p=>{if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))throw Error(t('A water point is two numbers.'));return [p[0],p[1]];});
 };
 const out={id:body.id,kind:body.kind,source:typeof body.source==='string'?body.source.slice(0,40):'authored'};
 if(body.polygon!==undefined)out.polygon=points(body.polygon,3);
 if(body.centreline!==undefined){
  out.centreline=points(body.centreline,2);
  if(!(Number.isFinite(body.width_m)&&body.width_m>0&&body.width_m<=10000))throw Error(t('A river line needs a width in metres.'));
  out.width_m=body.width_m;
 }
 if(!out.polygon&&!out.centreline)throw Error(t('A water body is a polygon or a centreline.'));
 if(body.name!==undefined&&body.name!==null){if(typeof body.name!=='string'||body.name.length>80)throw Error(t('A water name is short text.'));out.name=body.name;}
 // Optional measures the site and the author's tools add (v1, additive): a river's
 // depth and discharge, a lake's or canal's water level, a world lake's id, and whether
 // boats can use it. A centreline from a site runs downstream.
 for(const key of ['depth_m','discharge_m3s','level_m','lake_id'])if(Number.isFinite(body[key]))out[key]=body[key];
 // A braided river's bars and its grown-over islands (a site's, cartovox-settlement-banks.js):
 // drawn over its channel, but still its water to the planner, so nothing is built on them.
 if(body.kind==='river')for(const key of ['bars','islands'])if(Array.isArray(body[key])&&body[key].length)out[key]=body[key].slice(0,400).map(ring=>points(ring,3));
 if(body.kind==='sea'&&['ice','lava'].includes(body.sea))out.sea=body.sea;
 // A painted lake's own liquid, depth spread and shore (cartovox-city-terrain-edit.js).
 if(['lava','acid','magic'].includes(body.liquid))out.liquid=body.liquid;
 if(Number.isFinite(body.spread))out.spread=Math.max(0,Math.min(1,body.spread));
 for(const key of ['sand','docks'])if(body[key]===true)out[key]=true;
 if(typeof body.navigable==='boolean')out.navigable=body.navigable;
 return out;
}

/**
 * The ground under a city.
 * `height` is Int16Array decimetres, row-major, `rows` × `cols`; cell (0, 0) has its
 * corner at `origin` and its centre half a cell in.
 */
export class TerrainField{
 /* `water` is every body the field holds; its salt flats are kept apart in `salt` (and
    may be given there too), so everything that reads `water` reads only wet water. */
 constructor({cellM,cols,rows,origin,height,water=[],salt=[],cliffs=[],provenance=[],keepClear=[],townEdge=null}){
  if(!(cellM>0&&cellM<=1000))throw Error(t('A terrain cell is 0-1,000 metres.'));
  if(!Number.isInteger(cols)||!Number.isInteger(rows)||cols<1||rows<1||cols>MAX_CELLS||rows>MAX_CELLS)throw Error(t('A terrain grid is 1 to 8,192 cells a side.'));
  if(!(height instanceof Int16Array)||height.length!==cols*rows)throw Error(t('Terrain heights are one int16 per cell.'));
  this.cellM=cellM;this.cols=cols;this.rows=rows;this.origin=[origin[0],origin[1]];this.height=height;
  const bodies=[...water,...salt].map(cleanWaterBody);
  this.water=bodies.filter(body=>body.kind!==SALT_KIND);
  this.salt=bodies.filter(body=>body.kind===SALT_KIND);
  this.cliffs=cliffs.map(line=>line.map(p=>[p[0],p[1]]));
  this.provenance=provenance.map(row=>({...row}));
  // Keep-clear circles and the town edge travel with the field (a Town & Terrain
  // import). Roads and houses stay out of them; the heights stay editable.
  this.keepClear=(Array.isArray(keepClear)?keepClear:[]).filter(circle=>Array.isArray(circle?.point)&&circle.point.length>=2&&Number(circle.radius_m)>0)
   .map(circle=>({point:[circle.point[0],circle.point[1]],radius_m:circle.radius_m}));
  this.townEdge=Array.isArray(townEdge)&&townEdge.length>=3&&townEdge.every(p=>Array.isArray(p)&&p.length>=2)?townEdge.map(p=>[p[0],p[1]]):null;
  // Boxes first: most points are nowhere near most water.
  this._wetBoxes=this.water.map(body=>body.polygon?boxOf(body.polygon):boxOf(body.centreline,body.width_m/2));
 }
 get extent(){return [this.origin[0],this.origin[1],this.cols*this.cellM,this.rows*this.cellM];}
 /** Height in decimetres of cell (col, row), clamped to the grid. */
 cellDm(col,row){
  const c=Math.max(0,Math.min(this.cols-1,col)),r=Math.max(0,Math.min(this.rows-1,row));
  return this.height[r*this.cols+c];
 }
 /** Height in metres, bilinear between cell centres. */
 heightAt(p){
  const fx=(p[0]-this.origin[0])/this.cellM-.5,fy=(p[1]-this.origin[1])/this.cellM-.5;
  const c=Math.floor(fx),r=Math.floor(fy),u=fx-c,v=fy-r;
  const h00=this.cellDm(c,r),h10=this.cellDm(c+1,r),h01=this.cellDm(c,r+1),h11=this.cellDm(c+1,r+1);
  return ((h00*(1-u)+h10*u)*(1-v)+(h01*(1-u)+h11*u)*v)/DM;
 }
 /** Steepest gradient at p, rise over run (0.1 is a 10% grade). */
 slopeAt(p){
  const d=this.cellM;
  const gx=(this.heightAt([p[0]+d,p[1]])-this.heightAt([p[0]-d,p[1]]))/(2*d);
  const gy=(this.heightAt([p[0],p[1]+d])-this.heightAt([p[0],p[1]-d]))/(2*d);
  return Det.hypot(gx,gy);
 }
 /** The water body at p, or null. Cells wholly in or out of water answer from a grid. */
 waterAt(p){
  const grid=this._wet(),c=Math.floor((p[0]-this.origin[0])/this.cellM),r=Math.floor((p[1]-this.origin[1])/this.cellM);
  if(c>=0&&r>=0&&c<this.cols&&r<this.rows){
   const k=grid[r*this.cols+c];
   if(k===DRY)return null;
   if(k>=0)return this.water[k];
  }
  return this._waterExact(p);
 }
 _waterExact(p){
  for(let i=0;i<this.water.length;i++){
   const b=this._wetBoxes[i];
   if(p[0]<b[0]||p[0]>b[2]||p[1]<b[1]||p[1]>b[3])continue;
   const body=this.water[i];
   if(body.polygon&&pointInRing(p,body.polygon))return body;
   if(body.centreline){
    const line=body.centreline;
    for(let k=1;k<line.length;k++)if(segmentDistance(p,line[k-1],line[k])<=body.width_m/2)return body;
   }
  }
  return null;
 }
 /**
  * Per cell: the index of the water body covering the whole cell, DRY for a cell no
  * water touches, MIXED for a cell a shore or bank crosses (answered exactly). Built
  * once, on first use: polygons by scanline at cell centres, then every cell within
  * a cell of an edge marked mixed; river lines by their distance either side.
  */
 _wet(){
  if(this._wetGrid)return this._wetGrid;
  const {cols,rows,cellM}=this,[ox,oy]=this.origin,grid=new Int32Array(cols*rows).fill(DRY);
  const mark=(x,y,reach)=>{
   const c0=Math.max(0,Math.floor((x-reach-ox)/cellM)),c1=Math.min(cols-1,Math.floor((x+reach-ox)/cellM));
   const r0=Math.max(0,Math.floor((y-reach-oy)/cellM)),r1=Math.min(rows-1,Math.floor((y+reach-oy)/cellM));
   for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)grid[r*cols+c]=MIXED;
  };
  const along=(a,b,reach,fn)=>{
   const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/(cellM*.5)));
   for(let i=0;i<=n;i++)fn(a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n,reach);
  };
  this.water.forEach((body,k)=>{
   if(body.polygon){
    const ring=body.polygon,inside=scanRing(ring,cols,rows,ox,oy,cellM);
    for(let i=0;i<inside.length;i++)if(inside[i]&&grid[i]!==MIXED)grid[i]=k;
    for(let i=0;i<ring.length;i++)along(ring[i],ring[(i+1)%ring.length],cellM*.75,mark);
   }else{
    const line=body.centreline,half=body.width_m/2,core=half-cellM*.75;
    for(let i=1;i<line.length;i++){
     const a=line[i-1],b=line[i];
     const c0=Math.max(0,Math.floor((Math.min(a[0],b[0])-half-ox)/cellM)-1),c1=Math.min(cols-1,Math.floor((Math.max(a[0],b[0])+half-ox)/cellM)+1);
     const r0=Math.max(0,Math.floor((Math.min(a[1],b[1])-half-oy)/cellM)-1),r1=Math.min(rows-1,Math.floor((Math.max(a[1],b[1])+half-oy)/cellM)+1);
     for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
      const d=segmentDistance([ox+(c+.5)*cellM,oy+(r+.5)*cellM],a,b),j=r*cols+c;
      if(d<=core){if(grid[j]===DRY)grid[j]=k;}
      else if(d<=half+cellM*.75)grid[j]=MIXED;
     }
    }
   }
  });
  return this._wetGrid=grid;
 }
 isWet(p){return this.waterAt(p)!==null;}
 /** Dry, inside the grid and not too steep to build on. */
 buildable(p){
  const [x,y,w,h]=this.extent;
  if(p[0]<x||p[1]<y||p[0]>x+w||p[1]>y+h)return false;
  return !this.isWet(p)&&!this.isSalt(p)&&this.slopeAt(p)<=BUILDABLE_SLOPE;
 }
 /** The salt flat at p, or null: dry ground, walked and driven over, not built on. */
 saltAt(p){
  for(const body of this.salt)if(pointInRing(p,body.polygon))return body;
  return null;
 }
 isSalt(p){return this.salt.length>0&&this.saltAt(p)!==null;}
 /** 1 where a cell centre is on a salt flat (Uint8Array), or null on a field with none. */
 saltGrid(){
  if(!this.salt.length)return null;
  if(this._saltCells)return this._saltCells;
  const {cols,rows,cellM}=this,[ox,oy]=this.origin,out=new Uint8Array(cols*rows);
  for(const body of this.salt){const inside=scanRing(body.polygon,cols,rows,ox,oy,cellM);for(let i=0;i<out.length;i++)if(inside[i])out[i]=1;}
  return this._saltCells=out;
 }
 /**
  * The cost of travelling from p to q, in metres of level dry road: the length, plus a
  * grade penalty, and Infinity where the straight line crosses water or a cliff
  * (bridges are the arterial layer's business, with their own cost). Sampled every
  * cell along the line.
  */
 cost(p,q){
  const length=Det.hypot(q[0]-p[0],q[1]-p[1]);
  if(!length)return 0;
  if(this.cliffs.length&&this._crossesCliff(p,q))return Infinity;
  const steps=Math.max(1,Math.ceil(length/this.cellM));
  let total=0,priorH=this.heightAt(p);
  for(let i=1;i<=steps;i++){
   const t=i/steps,r=[p[0]+(q[0]-p[0])*t,p[1]+(q[1]-p[1])*t];
   if(this.isWet(r))return Infinity;
   const h=this.heightAt(r),run=length/steps,grade=Math.abs(h-priorH)/run;
   // A 10% grade costs double; past 25% a cart cannot climb at all.
   total+=grade>.25?run*50:run*(1+10*grade);
   priorH=h;
  }
  return total;
 }
 _crossesCliff(p,q){
  const x0=Math.min(p[0],q[0]),x1=Math.max(p[0],q[0]),y0=Math.min(p[1],q[1]),y1=Math.max(p[1],q[1]);
  this._cliffBoxes??=this.cliffs.map(line=>boxOf(line));
  for(let k=0;k<this.cliffs.length;k++){
   const b=this._cliffBoxes[k];
   if(b[2]<x0||b[0]>x1||b[3]<y0||b[1]>y1)continue;
   const line=this.cliffs[k];
   for(let i=1;i<line.length;i++)if(segmentsCross(p,q,line[i-1],line[i]))return true;
  }
  return false;
 }

 /* ---- whole-grid reads, for planners that grow over the field (A's footprint) ---- */

 /** Cell (col, row) centre in frame metres. */
 centre(col,row){return [this.origin[0]+(col+.5)*this.cellM,this.origin[1]+(row+.5)*this.cellM];}
 /** Cell holding p, or null off the grid. */
 cellOf(p){
  const c=Math.floor((p[0]-this.origin[0])/this.cellM),r=Math.floor((p[1]-this.origin[1])/this.cellM);
  return c>=0&&r>=0&&c<this.cols&&r<this.rows?[c,r]:null;
 }
 /** Steepest gradient per cell (central differences on the grid), Float32Array. */
 slopeGrid(){
  if(this._slope)return this._slope;
  const {cols,rows,cellM,height}=this,out=new Float32Array(cols*rows);
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   const l=height[r*cols+Math.max(0,c-1)],rt=height[r*cols+Math.min(cols-1,c+1)];
   const u=height[Math.max(0,r-1)*cols+c],d=height[Math.min(rows-1,r+1)*cols+c];
   const sx=(Math.min(cols-1,c+1)-Math.max(0,c-1))||1,sy=(Math.min(rows-1,r+1)-Math.max(0,r-1))||1;
   out[r*cols+c]=Det.hypot((rt-l)/(sx*cellM*DM),(d-u)/(sy*cellM*DM));
  }
  return this._slope=out;
 }
 /** Water body index per cell centre, or -1 dry (Int32Array). */
 waterGrid(){
  if(this._waterIndex)return this._waterIndex;
  const grid=this._wet(),out=new Int32Array(grid.length);
  for(let i=0;i<grid.length;i++){
   if(grid[i]!==MIXED){out[i]=grid[i]===DRY?-1:grid[i];continue;}
   const body=this._waterExact(this.centre(i%this.cols,Math.floor(i/this.cols)));
   out[i]=body?this.water.indexOf(body):-1;
  }
  return this._waterIndex=out;
 }
 /** Cells marked by a cliff line (Uint8Array, 1 on a cliff). */
 cliffGrid(){
  if(this._cliffCells)return this._cliffCells;
  const {cols,rows,cellM}=this,[ox,oy]=this.origin,out=new Uint8Array(cols*rows);
  for(const line of this.cliffs)for(let i=1;i<line.length;i++){
   const a=line[i-1],b=line[i],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/(cellM*.5)));
   for(let k=0;k<=n;k++){
    const c=Math.floor((a[0]+(b[0]-a[0])*k/n-ox)/cellM),r=Math.floor((a[1]+(b[1]-a[1])*k/n-oy)/cellM);
    if(c>=0&&r>=0&&c<cols&&r<rows)out[r*cols+c]=1;
   }
  }
  return this._cliffCells=out;
 }
 /** 1 where a cell centre is buildable (dry, slope ≤ BUILDABLE_SLOPE, off a cliff). */
 buildableGrid(){
  if(this._buildable)return this._buildable;
  const water=this.waterGrid(),slope=this.slopeGrid(),cliff=this.cliffGrid(),salt=this.saltGrid(),out=new Uint8Array(water.length);
  for(let i=0;i<out.length;i++)out[i]=water[i]<0&&!cliff[i]&&!salt?.[i]&&slope[i]<=BUILDABLE_SLOPE?1:0;
  return this._buildable=out;
 }
 /**
  * Cost per metre of crossing each cell, as `cost` charges a road: 1 + 10 × grade,
  * 50 past a 25% grade, Infinity on water and cliffs. Float32Array.
  */
 costGrid(){
  if(this._costGrid)return this._costGrid;
  const water=this.waterGrid(),slope=this.slopeGrid(),cliff=this.cliffGrid(),out=new Float32Array(water.length);
  for(let i=0;i<out.length;i++)out[i]=water[i]>=0||cliff[i]?Infinity:slope[i]>.25?50:1+10*slope[i];
  return this._costGrid=out;
 }
 /** Forget the grids (after the heights or water change in place). */
 invalidate(){
  this._wetGrid=this._slope=this._waterIndex=this._cliffCells=this._buildable=this._costGrid=this._cliffBoxes=this._saltCells=null;
  this._wetBoxes=this.water.map(body=>body.polygon?boxOf(body.polygon):boxOf(body.centreline,body.width_m/2));
 }
}

const DRY=-1,MIXED=-2;

/** Which cell centres lie inside a ring (even-odd), as a Uint8Array over the grid. */
export function scanRing(ring,cols,rows,ox,oy,cellM){
 const out=new Uint8Array(cols*rows),rowsOf=new Map();
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length];
  if(a[1]===b[1])continue;
  const lo=Math.min(a[1],b[1]),hi=Math.max(a[1],b[1]);
  const r0=Math.max(0,Math.ceil((lo-oy)/cellM-.5)),r1=Math.min(rows-1,Math.ceil((hi-oy)/cellM-.5)-1);
  for(let r=r0;r<=r1;r++){
   const y=oy+(r+.5)*cellM;
   if(!rowsOf.has(r))rowsOf.set(r,[]);
   rowsOf.get(r).push(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]));
  }
 }
 for(const [r,xs] of rowsOf){
  xs.sort((p,q)=>p-q);
  for(let k=0;k+1<xs.length;k+=2){
   const c0=Math.max(0,Math.ceil((xs[k]-ox)/cellM-.5)),c1=Math.min(cols,Math.ceil((xs[k+1]-ox)/cellM-.5));
   for(let c=c0;c<c1;c++)out[r*cols+c]^=1;
  }
 }
 return out;
}

function segmentsCross(p,q,a,b){
 const d=(u,v,w)=>(v[0]-u[0])*(w[1]-u[1])-(v[1]-u[1])*(w[0]-u[0]);
 const d1=d(a,b,p),d2=d(a,b,q),d3=d(p,q,a),d4=d(p,q,b);
 return (d1>0)!==(d2>0)&&(d3>0)!==(d4>0)&&d1!==0&&d2!==0;
}

/* ---- a min-heap of cells, for the geodesic reads ---------------------------- */
class CellHeap{
 constructor(){this.keys=[];this.cells=[];}
 get size(){return this.keys.length;}
 push(key,cell){
  const k=this.keys,c=this.cells;let i=k.length;k.push(key);c.push(cell);
  while(i>0){const p=(i-1)>>1;if(k[p]<=key)break;k[i]=k[p];c[i]=c[p];i=p;}
  k[i]=key;c[i]=cell;
 }
 pop(){
  const k=this.keys,c=this.cells,top=c[0],lastK=k.pop(),lastC=c.pop();
  if(k.length){
   let i=0;const n=k.length;
   for(;;){let m=2*i+1;if(m>=n)break;if(m+1<n&&k[m+1]<k[m])m++;if(k[m]>=lastK)break;k[i]=k[m];c[i]=c[m];i=m;}
   k[i]=lastK;c[i]=lastC;
  }
  return top;
 }
}

/**
 * Travel cost from `sources` (frame points) to every cell, over the cost grid with
 * eight neighbours, in metres of level road (Float64Array, Infinity where it cannot
 * reach). `bridges` [{a, b, cost}] join the cells holding a and b at that cost, so
 * water is crossed only where a bridge is offered. `maxCost` stops the search.
 * Pass an Int32Array filled with -1 as parents to trace a road back to a source.
 * This is the geodesic the footprint grows by (docs/design/city-builder-v15.md §5.1).
 */
export function travelField(field,sources,{bridges=[],maxCost=Infinity,parents=null}={}){
 const {cols,rows,cellM}=field,cost=field.costGrid(),out=new Float64Array(cols*rows).fill(Infinity),heap=new CellHeap();
 const links=new Map();
 for(const bridge of bridges){
  const a=field.cellOf(bridge.a),b=field.cellOf(bridge.b);
  if(!a||!b)continue;
  const ia=a[1]*cols+a[0],ib=b[1]*cols+b[0],c=Number.isFinite(bridge.cost)?bridge.cost:Det.hypot(bridge.b[0]-bridge.a[0],bridge.b[1]-bridge.a[1]);
  for(const [x,y] of [[ia,ib],[ib,ia]]){if(!links.has(x))links.set(x,[]);links.get(x).push([y,c]);}
 }
 for(const p of sources){
  const cell=field.cellOf(p);
  if(!cell)continue;
  const i=cell[1]*cols+cell[0];
  if(!Number.isFinite(cost[i]))continue;
  out[i]=0;heap.push(0,i);
 }
 const D=Math.SQRT2;
 while(heap.size){
  const i=heap.pop(),here=out[i];
  if(here>maxCost)break;
  const c=i%cols,r=(i-c)/cols,ci=cost[i];
  for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++){
   if(!dr&&!dc)continue;
   const nc=c+dc,nr=r+dr;
   if(nc<0||nr<0||nc>=cols||nr>=rows)continue;
   const j=nr*cols+nc,cj=cost[j];
   if(!Number.isFinite(cj))continue;
   // A traced road cannot squeeze diagonally between two blocked cells.
   if(parents&&dc&&dr&&(!Number.isFinite(cost[i+dc])||!Number.isFinite(cost[i+dr*cols])))continue;
   const step=(dr&&dc?D:1)*cellM*(ci+cj)/2,next=here+step;
   if(next<out[j]){if(parents)parents[j]=i;out[j]=next;heap.push(next,j);}
  }
  const extra=links.get(i);
  if(extra)for(const [j,step] of extra){const next=here+step;if(next<out[j]){if(parents)parents[j]=i;out[j]=next;heap.push(next,j);}}
 }
 return out;
}

// Backtrack the cheapest approach to the town. Even on an 8192² height
// field only search a corridor around this road. The smaller grid uses the
// field's own slopes, cliffs and water and keeps no whole-map parent array.
export function approachPath(field,entry,target){
 if(!field?.cellOf||!field.cellOf(target))return null;
 let start=entry;
 if(!field.cellOf(start)){
  // A road can come from beyond the surveyed ground. Begin at its edge.
  let t=1;
  for(let i=0;i<2;i++){
   const d=entry[i]-target[i],edge=field.origin[i]+(d>0?(i?field.rows:field.cols)*field.cellM:0);
   if(d)t=Math.min(t,(edge-target[i])/d);
  }
  start=target.map((v,i)=>v+(entry[i]-v)*t*.999999);
 }
 const [x,y]=field.cellOf(start),[u,v]=field.cellOf(target);
 const pad=Math.max(6,Math.ceil(Det.hypot(x-u,y-v)*.35));
 const x0=Math.max(0,Math.min(x,u)-pad),y0=Math.max(0,Math.min(y,v)-pad);
 const w=Math.min(field.cols,Math.max(x,u)+pad+1)-x0,h=Math.min(field.rows,Math.max(y,v)+pad+1)-y0;
 const stride=Math.ceil(Math.max(w,h)/384),cols=Math.ceil(w/stride),rows=Math.ceil(h/stride);
 const index=(c,r)=>[Math.floor((c-x0)/stride),Math.floor((r-y0)/stride)];
 const cellOf=p=>index(...field.cellOf(p));
 const centre=i=>field.centre(x0+Math.min(w-1,i%cols*stride+(stride>>1)),y0+Math.min(h-1,Math.floor(i/cols)*stride+(stride>>1)));
 const cost=new Float32Array(cols*rows),parents=new Int32Array(cols*rows).fill(-1);
 const cliffs=field.cliffs?.length?field.cliffGrid():null;
 for(let i=0;i<cost.length;i++){
  const p=centre(i);
  if(field.isWet(p)){cost[i]=Infinity;continue;}
  if(cliffs){
   const [c,r]=field.cellOf(p);
   if(cliffs[r*field.cols+c]){cost[i]=Infinity;continue;}
  }
  const grade=field.slopeAt(p);
  cost[i]=grade>.25?50:1+10*grade;
 }
 const distances=travelField({cols,rows,cellM:field.cellM*stride,cellOf,costGrid:()=>cost},[target],{parents});
 const [c,r]=cellOf(start);
 let i=r*cols+c;
 if(!Number.isFinite(distances[i]))return null; // disconnected banks use the bridge planner
 const path=[start];
 let direction=0;
 while(parents[i]>=0){
  const next=parents[i],step=next-i;
  if(direction&&step!==direction)path.push(centre(i));
  i=next;direction=step;
 }
 path.push(target);
 return path;
}

// Find the lowest through route with rising land on both sides. The
// opposing samples cancel a gentle tilt along the floor. A bowl has
// no preferred axis and a hillside has only one high bank.
export function valleyAxis(field,radius=300,[cx,cy]=[0,0]){
 const h=field.heightAt([cx,cy]);
 let best=Infinity,axis=null;
 for(let i=0;i<48;i++){
  const a=i*Math.PI/48,x=radius*Det.cos(a),y=radius*Det.sin(a);
  const through=(field.heightAt([cx+x,cy+y])+field.heightAt([cx-x,cy-y]))/2;
  const banks=Math.min(field.heightAt([cx-y,cy+x]),field.heightAt([cx+y,cy-x]));
  if(banks-Math.max(h,through)>=8&&through<best){axis=a;best=through;}
 }
 return axis;
}

/**
 * What kind of ground p stands on, read from the field rather than from relief alone,
 * so a valley floor is never taken for a hill (§6B.3). Compares the mean height within
 * `radius`/3 of p with a ring of sixteen samples at `radius`:
 *  - summit: higher than every sample by `rise` metres or more;
 *  - ridge: higher than both ends of the lowest cross-section;
 *  - valley: lower than both ends of the highest cross-section by `rise`;
 *  - basin: lower than every sample;
 *  - slope or flat otherwise (flat under a 2% mean grade).
 * A wide floor reads flat or sloping at the town's own radius; it is read again at
 * twice the radius, and a valley or basin there is the answer (a knoll on the floor
 * stays a summit). Returns {form, relief_m, grade, uphill_rad, radius}.
 */
export function siteForm(field,p,{radius=300,rise=8}={}){
 const near=formAt(field,p,radius,rise);
 if(near.form!=='flat'&&near.form!=='slope')return near;
 const wide=formAt(field,p,radius*2,rise);
 return wide.form==='valley'||wide.form==='basin'?wide:near;
}

function formAt(field,p,radius,rise){
 const centre=[];
 for(let k=0;k<9;k++){const a=k*Math.PI/4.5,r=k?radius/3:0;centre.push(field.heightAt([p[0]+Det.cos(a)*r,p[1]+Det.sin(a)*r]));}
 const here=centre.reduce((s,v)=>s+v,0)/centre.length,ring=[];
 for(let k=0;k<16;k++){const a=k*Math.PI/8;ring.push(field.heightAt([p[0]+Det.cos(a)*radius,p[1]+Det.sin(a)*radius]));}
 const lo=Math.min(...ring),hi=Math.max(...ring),relief=hi-lo;
 let gx=0,gy=0;
 for(let k=0;k<16;k++){const a=k*Math.PI/8;gx+=Det.cos(a)*ring[k];gy+=Det.sin(a)*ring[k];}
 const grade=Det.hypot(gx,gy)/(8*radius),uphill=Det.atan2(gy,gx);
 // Cross-sections: opposite pairs of the ring.
 let lowPair=Infinity,highPair=-Infinity;
 for(let k=0;k<8;k++){const m=Math.min(ring[k],ring[k+8]);lowPair=Math.min(lowPair,Math.max(ring[k],ring[k+8]));highPair=Math.max(highPair,m);}
 let form;
 if(here>=hi+rise)form='summit';
 else if(here<=lo-rise/2)form='basin';
 else if(here<=highPair-rise)form='valley';
 else if(here>=lowPair+rise)form='ridge';
 else form=grade<.02?'flat':'slope';
 return {form,relief_m:Math.round(relief*10)/10,grade:Math.round(grade*1e4)/1e4,uphill_rad:uphill,radius};
}


/** A field at one height everywhere, covering `extent` [x, y, w, h] in frame metres. */
export function flatField({extent,cellM=10,heightM=0,water=[],cliffs=[],provenance=null}){
 const cols=Math.max(1,Math.min(MAX_CELLS,Math.ceil(extent[2]/cellM))),rows=Math.max(1,Math.min(MAX_CELLS,Math.ceil(extent[3]/cellM)));
 // A grid capped at 8,192 cells a side widens its cells instead of shrinking the frame.
 const cell=Math.max(cellM,extent[2]/cols,extent[3]/rows);
 const dm=Math.max(-32768,Math.min(32767,Math.round((Number(heightM)||0)*DM)));
 return new TerrainField({cellM:cell,cols,rows,origin:[extent[0],extent[1]],height:new Int16Array(cols*rows).fill(dm),water,cliffs,
  provenance:provenance||[{layer:'height',source:'flat',height_m:dm/DM}]});
}

/* ---- the field inside a city document ------------------------------------ */

/** The header's `terrain` entry and the two terrain files (raw int16 bytes, water JSON). */
export function fieldToDocument(field){
 return {
  meta:{cell_m:field.cellM,origin:[...field.origin],cols:field.cols,rows:field.rows,height:'terrain/height.i16.gz',water:'terrain/water.json',provenance:field.provenance},
  height:new Uint8Array(field.height.buffer.slice(field.height.byteOffset,field.height.byteOffset+field.height.byteLength)),
  water:{format:'cartovox-city-water',version:1,bodies:[...field.water,...field.salt],cliffs:field.cliffs,
   ...(field.keepClear?.length?{keep_clear:field.keepClear}:{}),...(field.townEdge?{town_edge:field.townEdge}:{})},
 };
}
export function fieldFromDocument(meta,heightBytes,water){
 const bytes=heightBytes instanceof Uint8Array?heightBytes.slice():new Uint8Array(heightBytes);
 if(bytes.length!==meta.cols*meta.rows*2)throw Error(t('The terrain heights do not match the grid.'));
 return new TerrainField({cellM:meta.cell_m,cols:meta.cols,rows:meta.rows,origin:meta.origin,height:new Int16Array(bytes.buffer),
  water:water?.bodies||[],cliffs:water?.cliffs||[],provenance:meta.provenance||[],
  keepClear:water?.keep_clear||[],townEdge:water?.town_edge||null});
}

/**
 * A field from the site endpoint (GET /api/worlds/{id}/places/{pid}/city-site): its
 * `terrain` entry carries the heights as base64 of gzipped int16 decimetres.
 */
export async function fieldFromSite(site){
 const t=site.terrain,raw=atob(t.height.data),gz=new Uint8Array(raw.length);
 for(let i=0;i<raw.length;i++)gz[i]=raw.charCodeAt(i);
 const bytes=new Uint8Array(await new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
 return fieldFromDocument({cell_m:t.cell_m,origin:t.origin,cols:t.cols,rows:t.rows,provenance:t.provenance},bytes,{bodies:t.water||[],cliffs:t.cliffs||[]});
}

/** The sheet a town planned whole is drawn on: its fabric [x0, y0, x1, y1] and a
    margin of country round it, as [x, y, width, height]. */
export function townSheet(fabric){
 const pad=Math.max(200,.15*Math.max(fabric[2]-fabric[0],fabric[3]-fabric[1]));
 // A long, thin town (a harbour row along its shore, a street village) has a sheet no
 // more than SHEET_ASPECT times as long as it is wide: its country runs on either side.
 // Cut to the town, a port of 8,000 strung along its shore was a strip of map 0.8 km
 // across and 1.4 km long, its fields sheared off a few fields back from the houses.
 const w=fabric[2]-fabric[0]+2*pad,h=fabric[3]-fabric[1]+2*pad;
 const px=pad+Math.max(0,h/SHEET_ASPECT-w)/2,py=pad+Math.max(0,w/SHEET_ASPECT-h)/2;
 return [Math.floor(fabric[0]-px),Math.floor(fabric[1]-py),Math.ceil(fabric[2]-fabric[0]+2*px),Math.ceil(fabric[3]-fabric[1]+2*py)];
}
const SHEET_ASPECT=1.25;
