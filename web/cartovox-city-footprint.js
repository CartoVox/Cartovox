/* SPDX-License-Identifier: MIT
 * CartoVox city footprint (Delta V15): where a city stands, grown from its centre across
 * the land it is given until its housing holds its people.
 *
 * Today's town planner sizes a disc by one radius and lets water subtract from it, so a
 * peninsula town walked off its spit onto the mainland and a delta town built one island.
 * Here the ground is a grid sampled from the TerrainField (cartovox-city-terrain.js) and
 * the city grows outward from its centre by travel cost: level land first, slopes later,
 * water only at a bridge where the crossing is short. Each cell the growth reaches adds
 * the people its era packs on a hectare, and growth stops when they add up to the
 * population. The order in which cells are reached is the city's history: the first
 * share is the old town, the next its medieval ring, and so on outward (the eras).
 */
import {BUILDABLE_SLOPE} from './cartovox-city-terrain.js';
import * as Det from './cartovox-settlement-math.js';

/** The footprint grid has at most this many cells a side. */
export const GRID_MAX=512;
/** A bridge metre costs this many metres of level road, plus a fixed toll per crossing:
    a city crosses a river it stands on rather than sprawl far out along one bank. */
export const BRIDGE_COST_PER_M=4;
export const BRIDGE_TOLL_M=150;
/** A stair (or a graded ramp in turns) up ground too steep to build on, such as a cliff
    between an upper town and its harbour: the longest run, and what a metre of it, a
    metre of climb and each one cost in metres of level road. */
export const STAIR_MAX_M=160;
export const STAIR_COST_PER_M=8;
export const STAIR_CLIMB_COST=6;
export const STAIR_TOLL_M=120;
/** The longest causeway the growth takes across a lake (B's bridge sites, kind lake). */
export const CAUSEWAY_MAX_M=900;

const DIRS=[[1,0],[0,1],[-1,0],[0,-1],[1,1],[-1,1],[-1,-1],[1,-1]];

/**
 * The eras a city of this size grew through, when the author names none: a share of its
 * people each, oldest first, whether a wall went round it, and whether it is late enough
 * for manufactories. `density` is people on a hectare of built ground, streets included.
 */
export function defaultEras(population){
 // A small town is low and open: cottages and yards, not tenements. Its eras are
 // thinner the smaller it is, so a village of 800 spreads over about 7 ha.
 const thin=Math.max(.4,Math.min(1,Det.pow(population/30000,.2)));
 if(population<=30000)return [
  {id:'e1',name:'Old town',share:.4,walled:population>=2000,industry:false,density:Math.round(300*thin)},
  {id:'e2',name:'Outskirts',share:.6,walled:false,industry:false,density:Math.round(170*thin)},
 ];
 if(population<=150000)return [
  {id:'e1',name:'Old town',share:.15,walled:true,industry:false,density:330},
  {id:'e2',name:'Medieval town',share:.35,walled:true,industry:false,density:250},
  {id:'e3',name:'Suburbs',share:.5,walled:false,industry:true,density:150},
 ];
 return [
  {id:'e1',name:'Old town',share:.06,walled:true,industry:false,density:350},
  {id:'e2',name:'Medieval city',share:.16,walled:true,industry:false,density:270},
  {id:'e3',name:'Early modern city',share:.3,walled:true,industry:true,density:210},
  {id:'e4',name:'Suburbs',share:.48,walled:false,industry:true,density:125},
 ];
}

/** The author's eras made whole: shares that add to one, a density for each. */
export function resolveEras(eras,population){
 const fallback=defaultEras(population);
 if(!Array.isArray(eras)||!eras.length)return fallback;
 const total=eras.reduce((sum,era)=>sum+(Number(era.share)>0?Number(era.share):0),0)||1;
 return eras.map((era,i)=>{
  const like=fallback[Math.min(fallback.length-1,Math.round(i/Math.max(1,eras.length-1)*(fallback.length-1)))];
  return {id:String(era.id||`e${i+1}`),name:String(era.name||like.name).slice(0,80),share:(Number(era.share)>0?Number(era.share):0)/total,
   walled:era.walled??like.walled,industry:era.industry??like.industry,
   density:Number.isFinite(era.density)&&era.density>0?Math.min(1200,era.density):like.density};
 });
}

/* Even-odd fill of one polygon onto the grid, by cell centres. */
function fillPolygon(grid,ring,value,into){
 const {cell,cols,rows,origin}=grid;
 let y0=Infinity,y1=-Infinity;
 for(const p of ring){if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];}
 const r0=Math.max(0,Math.floor((y0-origin[1])/cell-.5)),r1=Math.min(rows-1,Math.ceil((y1-origin[1])/cell-.5));
 const xs=[];
 for(let r=r0;r<=r1;r++){
  const y=origin[1]+(r+.5)*cell;
  xs.length=0;
  for(let i=0,j=ring.length-1;i<ring.length;j=i++){
   const a=ring[i],b=ring[j];
   if((a[1]>y)!==(b[1]>y))xs.push(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]));
  }
  xs.sort((p,q)=>p-q);
  for(let k=0;k+1<xs.length;k+=2){
   const c0=Math.max(0,Math.ceil((xs[k]-origin[0])/cell-.5)),c1=Math.min(cols-1,Math.floor((xs[k+1]-origin[0])/cell-.5));
   for(let c=c0;c<=c1;c++)into[r*cols+c]=value;
  }
 }
}

/* A river line and its width onto the grid: every cell whose centre is within half the
   width, or within half a cell when the river is narrower than one. */
function fillLine(grid,line,width,value,into){
 const {cell,cols,rows,origin}=grid,half=Math.max(width/2,cell*.5);
 for(let k=1;k<line.length;k++){
  const a=line[k-1],b=line[k],dx=b[0]-a[0],dy=b[1]-a[1],L2=dx*dx+dy*dy||1;
  const c0=Math.max(0,Math.floor((Math.min(a[0],b[0])-half-origin[0])/cell)),c1=Math.min(cols-1,Math.floor((Math.max(a[0],b[0])+half-origin[0])/cell));
  const r0=Math.max(0,Math.floor((Math.min(a[1],b[1])-half-origin[1])/cell)),r1=Math.min(rows-1,Math.floor((Math.max(a[1],b[1])+half-origin[1])/cell));
  for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
   const x=origin[0]+(c+.5)*cell,y=origin[1]+(r+.5)*cell,t=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/L2));
   if(Det.hypot(x-a[0]-t*dx,y-a[1]-t*dy)<=half)into[r*cols+c]=value;
  }
 }
}

/**
 * The ground as the footprint and the districts see it: a grid of at most GRID_MAX
 * cells a side over the field, each with its height, its water body (index + 1, or 0
 * when dry), its slope, and whether it can be built on (dry and no steeper than the
 * field's BUILDABLE_SLOPE, the field's own `buildable` rule).
 */
function ringHas(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}

export function siteGrid(field,{maxCells=GRID_MAX}={}){
 const [x,y,w,h]=field.extent;
 const cell=Math.max(field.cellM,Math.ceil(Math.max(w,h)/maxCells/2)*2);
 const cols=Math.max(1,Math.floor(w/cell)),rows=Math.max(1,Math.floor(h/cell));
 const grid={cell,cols,rows,origin:[x,y],n:cols*rows};
 const height=new Float32Array(grid.n);
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++)height[r*cols+c]=field.heightAt([x+(c+.5)*cell,y+(r+.5)*cell]);
 const water=new Uint16Array(grid.n);
 field.water.forEach((body,i)=>{
  if(body.polygon)fillPolygon(grid,body.polygon,i+1,water);
  if(body.centreline)fillLine(grid,body.centreline,body.width_m,i+1,water);
 });
 const buildable=new Uint8Array(grid.n),slope=new Float32Array(grid.n);
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const i=r*cols+c;
  const gx=(height[r*cols+Math.min(cols-1,c+1)]-height[r*cols+Math.max(0,c-1)])/(cell*((c>0&&c<cols-1)?2:1));
  const gy=(height[Math.min(rows-1,r+1)*cols+c]-height[Math.max(0,r-1)*cols+c])/(cell*((r>0&&r<rows-1)?2:1));
  slope[i]=Det.hypot(gx,gy);
  buildable[i]=!water[i]&&slope[i]<=BUILDABLE_SLOPE?1:0;
 }
 // A town edge and keep-clear circles (a Town & Terrain import) are ground the
 // town does not build on and does not run a street through. The heights stay.
 if(field.townEdge||field.keepClear?.length){
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   const i=r*cols+c;
   if(!buildable[i])continue;
   const px=x+(c+.5)*cell,py=y+(r+.5)*cell;
   if(field.townEdge&&!ringHas([px,py],field.townEdge)){buildable[i]=0;continue;}
   for(const circle of field.keepClear||[]){
    if(Det.hypot(px-circle.point[0],py-circle.point[1])<=circle.radius_m){buildable[i]=0;break;}
   }
  }
 }
 // A salt flat is dry ground the city's roads cross but it never builds on.
 const salt=field.salt?.length?new Uint16Array(grid.n):null;
 if(salt){
  field.salt.forEach(body=>fillPolygon(grid,body.polygon,1,salt));
  for(let i=0;i<grid.n;i++)if(salt[i])buildable[i]=0;
 }
 return Object.assign(grid,{height,water,slope,buildable,bodies:field.water});
}

export const cellOf=(grid,p)=>{
 const c=Math.floor((p[0]-grid.origin[0])/grid.cell),r=Math.floor((p[1]-grid.origin[1])/grid.cell);
 return c<0||r<0||c>=grid.cols||r>=grid.rows?-1:r*grid.cols+c;
};
export const cellCentre=(grid,i)=>[grid.origin[0]+(i%grid.cols+.5)*grid.cell,grid.origin[1]+(Math.floor(i/grid.cols)+.5)*grid.cell];

/** The buildable cell nearest p (searched outward ring by ring), or -1. */
export function nearestBuildable(grid,p,reach=64){
 const c0=Math.floor((p[0]-grid.origin[0])/grid.cell),r0=Math.floor((p[1]-grid.origin[1])/grid.cell);
 for(let k=0;k<=reach;k++){
  let best=-1,bestD=Infinity;
  for(let r=r0-k;r<=r0+k;r++)for(let c=c0-k;c<=c0+k;c++){
   if(Math.max(Math.abs(r-r0),Math.abs(c-c0))!==k||c<0||r<0||c>=grid.cols||r>=grid.rows)continue;
   const i=r*grid.cols+c;
   if(!grid.buildable[i])continue;
   const q=cellCentre(grid,i),d=Det.hypot(q[0]-p[0],q[1]-p[1]);
   if(d<bestD){bestD=d;best=i;}
  }
  if(best>=0)return best;
 }
 return -1;
}

/* A binary heap of (key, cell), keyed on Float64 travel cost. */
class Heap{
 constructor(){this.keys=[];this.items=[];}
 get size(){return this.items.length;}
 push(key,item){
  const k=this.keys,v=this.items;let i=v.length;k.push(key);v.push(item);
  while(i>0){const p=(i-1)>>1;if(k[p]<=key)break;k[i]=k[p];v[i]=v[p];i=p;}
  k[i]=key;v[i]=item;
 }
 pop(){
  const k=this.keys,v=this.items,top=v[0],lastK=k.pop(),lastV=v.pop(),n=v.length;
  if(n){
   let i=0;
   for(;;){let c=2*i+1;if(c>=n)break;if(c+1<n&&k[c+1]<k[c])c++;if(k[c]>=lastK)break;k[i]=k[c];v[i]=v[c];i=c;}
   k[i]=lastK;v[i]=lastV;
  }
  return top;
 }
}

/** The cost of the step between two neighbouring cells: the field's cost rule (length,
    doubled by a 10% grade, fifty-fold past 25%) on the grid's heights. */
function stepCost(grid,a,b,length){
 const grade=Math.abs(grid.height[b]-grid.height[a])/length;
 return grade>.25?length*50:length*(1+10*grade);
}

/**
 * Travel cost from `sources` ([{cell, start}]) over buildable cells, crossing water only
 * as a straight span of at most `maxSpan` metres from shore to shore, or along one of
 * `links` ([{a, b, span, cost}], cells: a causeway B's bridgeSites offers), and ground
 * too steep to build on only as a straight stair of at most `maxStair` metres. Returns
 * {cost: Float64Array, pred: Int32Array, bridge: Map(cell → {from, span}), stair:
 * Map(cell → {from, span})} where pred is the cell each was reached from.
 * `limit(cell, order)` returning true stops the search.
 */
export function travel(grid,sources,{maxSpan=200,allowed=null,limit=null,maxStair=STAIR_MAX_M,links=[],rough=null}={}){
 const {cols,rows,cell}=grid,n=grid.n;
 const cost=new Float64Array(n).fill(Infinity),pred=new Int32Array(n).fill(-1),done=new Uint8Array(n);
 const bridge=new Map(),stair=new Map(),heap=new Heap(),order=[];
 const ok=allowed||(i=>grid.buildable[i]===1);
 for(const {cell:i,start=0} of sources)if(i>=0&&ok(i)&&start<cost[i]){cost[i]=start;heap.push(start,i);}
 const spanSteps=Math.max(2,Math.floor(maxSpan/cell)),stairSteps=Math.floor(maxStair/cell);
 const linked=new Map();
 for(const link of links)for(const [x,y] of [[link.a,link.b],[link.b,link.a]]){if(!linked.has(x))linked.set(x,[]);linked.get(x).push({to:y,span:link.span,cost:link.cost});}
 while(heap.size){
  const u=heap.pop();
  if(done[u])continue;
  done[u]=1;order.push(u);
  if(limit&&limit(u,order.length))break;
  const c=u%cols,r=(u-c)/cols;
  for(let d=0;d<8;d++){
   const [dx,dy]=DIRS[d],cc=c+dx,rr=r+dy;
   if(cc<0||rr<0||cc>=cols||rr>=rows)continue;
   const v=rr*cols+cc,len=d<4?cell:cell*Math.SQRT2;
   if(ok(v)){
    const k=cost[u]+stepCost(grid,u,v,len)*(rough?rough[v]:1);
    if(k<cost[v]){cost[v]=k;pred[v]=u;bridge.delete(v);stair.delete(v);heap.push(k,v);}
    continue;
   }
   if(!grid.water[v]){
    // Up a cliff or a bank too steep to build on: a straight stair over the steep
    // ground only, to the first cell beyond it that can be built on.
    if(grid.buildable[v]||stairSteps<2)continue;
    for(let s=2;s<=stairSteps;s++){
     const c2=c+dx*s,r2=r+dy*s;
     if(c2<0||r2<0||c2>=cols||r2>=rows)break;
     const w=r2*cols+c2;
     if(grid.water[w])break;
     if(!grid.buildable[w])continue;
     if(ok(w)){
      const span=s*len,k=cost[u]+span*STAIR_COST_PER_M+Math.abs(grid.height[w]-grid.height[u])*STAIR_CLIMB_COST+STAIR_TOLL_M;
      if(k<cost[w]){cost[w]=k;pred[w]=u;bridge.delete(w);stair.set(w,{from:u,span});heap.push(k,w);}
     }
     break;
    }
    continue;
   }
   // Out across the water, straight, to the first dry cell within a span.
   for(let s=2;s<=spanSteps;s++){
    const c2=c+dx*s,r2=r+dy*s;
    if(c2<0||r2<0||c2>=cols||r2>=rows)break;
    const w=r2*cols+c2;
    if(grid.water[w])continue;
    if(ok(w)){
     const span=s*len,k=cost[u]+span*BRIDGE_COST_PER_M+BRIDGE_TOLL_M;
     if(k<cost[w]){cost[w]=k;pred[w]=u;stair.delete(w);bridge.set(w,{from:u,span});heap.push(k,w);}
    }
    break;
   }
  }
  for(const link of linked.get(u)||[]){
   const w=link.to;
   if(!ok(w))continue;
   const k=cost[u]+link.cost;
   if(k<cost[w]){cost[w]=k;pred[w]=u;stair.delete(w);bridge.set(w,{from:u,span:link.span,causeway:true});heap.push(k,w);}
  }
 }
 return {cost,pred,bridge,stair,order,done};
}

/**
 * Causeways across lakes too wide for the growth's own spans: B's bridge sites
 * (cartovox-city-water.js) of kind lake up to CAUSEWAY_MAX_M, joining two pieces of land,
 * as links between footprint grid cells, dearer by the metre than a bridge.
 */
export function causewayLinks(grid,sites,minSpan){
 const out=[];
 for(const site of sites){
  if(site.span<=minSpan||site.landmasses[0]===site.landmasses[1])continue;
  const a=nearestBuildable(grid,site.a,3),b=nearestBuildable(grid,site.b,3);
  if(a<0||b<0||a===b)continue;
  out.push({a,b,span:site.span,cost:site.span*BRIDGE_COST_PER_M*1.5+BRIDGE_TOLL_M*2});
 }
 return out;
}

/** The widest water a city of this size bridges, in metres. */
export function bridgeSpan(population){return Math.round(120+.35*Math.sqrt(population));}

/**
 * How much dearer or cheaper each cell is to build out to, 0.6 to 1.4: a smooth noise
 * a few hundred metres across, from the city's seed. Growth by travel cost alone on a
 * grid of eight directions comes out as an octagon; with it the edge wanders in and out
 * as a town's does, along the lanes that happened to fill first.
 */
export function roughness(grid,seed){
 const out=new Float32Array(grid.n),span=Math.max(160,grid.cell*5);
 const h=(i,j,k)=>{let x=(Math.imul(i,0x27d4eb2d)^Math.imul(j,0x165667b1)^Math.imul(k+1,0x9e3779b1)^(seed>>>0))>>>0;x=Math.imul(x^(x>>>15),0x2c1b3c6d)>>>0;x=Math.imul(x^(x>>>12),0x297a2d39)>>>0;return ((x^(x>>>15))>>>0)/4294967296*2-1;};
 const noise=(x,y,s,k)=>{
  const fx=x/s,fy=y/s,i=Math.floor(fx),j=Math.floor(fy),u=fx-i,v=fy-j,su=u*u*(3-2*u),sv=v*v*(3-2*v);
  const a=h(i,j,k),b=h(i+1,j,k),c=h(i,j+1,k),d=h(i+1,j+1,k);
  return a+(b-a)*su+(c-a)*sv+(a-b-c+d)*su*sv;
 };
 for(let r=0;r<grid.rows;r++)for(let c=0;c<grid.cols;c++){
  const x=grid.origin[0]+(c+.5)*grid.cell,y=grid.origin[1]+(r+.5)*grid.cell;
  out[r*grid.cols+c]=1+.3*noise(x,y,span,0)+.12*noise(x,y,span/2.7,1);
 }
 return out;
}

/**
 * Grow the city. `centres` are frame points with a head start in metres of travel (the
 * main centre 0; a village the city later swallows starts later). `eras` from
 * resolveEras; `share` is the part of the population the footprint must house before
 * the districts' own mix is counted (parks, docks and works hold fewer people).
 * Returns {inside: Uint8Array, era: Int8Array (-1 outside), capacity: Float32Array
 * (people per cell at its era's density), cost, pred, bridge, order, placed, reached}.
 */
export function growFootprint(grid,{centres,population,eras,gross=1,links=[],seed=0}){
 const cellHa=grid.cell*grid.cell/10000;
 const need=population*gross;
 const cuts=[];let sum=0;
 for(const era of eras){sum+=era.share;cuts.push(sum*need);}
 const era=new Int8Array(grid.n).fill(-1),capacity=new Float32Array(grid.n),inside=new Uint8Array(grid.n);
 let placed=0,current=0;
 const sources=centres.map(c=>({cell:nearestBuildable(grid,c.point),start:c.start||0})).filter(s=>s.cell>=0);
 const result=travel(grid,sources,{maxSpan:bridgeSpan(population),links,rough:roughness(grid,seed),limit:i=>{
  while(current<eras.length-1&&placed>=cuts[current])current++;
  inside[i]=1;era[i]=current;
  capacity[i]=eras[current].density*cellHa;
  placed+=capacity[i];
  return placed>=need;
 }});
 return {...result,inside,era,capacity,placed,reached:placed>=need*.995,need};
}

/**
 * Join every centre the growth started from to the main one. A harbour quarter or a
 * swallowed village grows from its own centre; where its growth never met the town's,
 * the cheapest way between them over buildable ground (crossing water and steep ground
 * as the growth does) joins the footprint as a road's ribbon of cells, so the arterials
 * reach it. Changes `foot` in place; returns the number of cells added.
 */
export function joinCentres(grid,foot,centres,{population,links=[],eras}){
 const cells=centres.map(c=>nearestBuildable(grid,c.point)).filter(i=>i>=0);
 if(cells.length<2)return 0;
 const root=cells[0],cellHa=grid.cell*grid.cell/10000,last=eras.length-1;
 const inside=travel(grid,[{cell:root}],{maxSpan:Infinity,allowed:i=>foot.inside[i]===1,links});
 let added=0,way=null;
 for(const i of cells.slice(1)){
  if(!foot.inside[i]||Number.isFinite(inside.cost[i]))continue;
  way??=travel(grid,[{cell:root}],{maxSpan:bridgeSpan(population),links});
  if(!Number.isFinite(way.cost[i]))continue;
  for(let at=i,guard=0;at>=0&&guard<grid.n;at=way.pred[at],guard++){
   if(foot.inside[at])continue;
   foot.inside[at]=1;foot.era[at]=last;foot.capacity[at]=eras[last].density*cellHa;added++;
  }
 }
 return added;
}

/* ---- outlines of cell regions -------------------------------------------- */

/**
 * The outlines of a set of cells, traced along cell edges. `member(i)` says whether cell
 * i belongs; `cells` lists them. Returns loops of frame points with the region on the
 * right of the walk (y south): outer loops have positive shoelace area, holes negative.
 * Where two cells of the region touch only at a corner the walk turns right, so a loop
 * never crosses itself and regions joined only diagonally trace apart.
 */
export function traceLoops(grid,member,cells){
 const {cols,rows,cell,origin}=grid,W=cols+1;
 const out=new Map();
 const emit=(a,b,dir)=>{const list=out.get(a);if(list)list.push({b,dir,used:false});else out.set(a,[{b,dir,used:false}]);};
 for(const i of cells){
  const c=i%cols,r=(i-c)/cols;
  if(r===0||!member(i-cols))emit(r*W+c,r*W+c+1,0);
  if(c===cols-1||!member(i+1))emit(r*W+c+1,(r+1)*W+c+1,1);
  if(r===rows-1||!member(i+cols))emit((r+1)*W+c+1,(r+1)*W+c,2);
  if(c===0||!member(i-1))emit((r+1)*W+c,r*W+c,3);
 }
 const loops=[];
 const starts=[...out.keys()].sort((p,q)=>p-q);
 for(const start of starts){
  for(const first of out.get(start)){
   if(first.used)continue;
   const corners=[start];let edge=first,at=start,guard=0;
   const dirs=[];
   for(;;){
    edge.used=true;dirs.push(edge.dir);at=edge.b;
    if(at===start)break;
    const list=out.get(at)||[];
    let next=null;
    for(const turn of [1,0,3]){next=list.find(e=>!e.used&&e.dir===(edge.dir+turn)%4);if(next)break;}
    if(!next||++guard>4*cells.length+8)break;
    corners.push(at);edge=next;
   }
   // Keep only the corners where the walk turns.
   const pts=[];
   for(let k=0;k<corners.length;k++){
    if(dirs[k]===dirs[(k-1+dirs.length)%dirs.length])continue;
    const v=corners[k];pts.push([origin[0]+(v%W)*cell,origin[1]+Math.floor(v/W)*cell]);
   }
   if(pts.length>=3)loops.push(pts);
  }
 }
 return loops;
}

/** Shoelace area, positive for a loop traced with its inside on the right (y south). */
export function loopArea(ring){
 let s=0;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++)s+=ring[j][0]*ring[i][1]-ring[i][0]*ring[j][1];
 return s/2;
}

/* ---- polylines ------------------------------------------------------------- */

/** Douglas-Peucker on an open polyline; returns the kept indices. */
export function simplifyIndices(points,epsilon){
 const keep=new Uint8Array(points.length);
 keep[0]=keep[points.length-1]=1;
 const stack=[[0,points.length-1]];
 while(stack.length){
  const [i,j]=stack.pop();
  if(j<=i+1)continue;
  const a=points[i],b=points[j],dx=b[0]-a[0],dy=b[1]-a[1],L=Det.hypot(dx,dy);
  let best=-1,at=-1;
  for(let k=i+1;k<j;k++){
   const p=points[k];
   const d=L<1e-9?Det.hypot(p[0]-a[0],p[1]-a[1]):Math.abs((p[0]-a[0])*dy-(p[1]-a[1])*dx)/L;
   if(d>best){best=d;at=k;}
  }
  if(best>epsilon){keep[at]=1;stack.push([i,at],[at,j]);}
 }
 const out=[];
 for(let k=0;k<points.length;k++)if(keep[k])out.push(k);
 return out;
}
export const simplifyLine=(points,epsilon)=>points.length<3?points.slice():simplifyIndices(points,epsilon).map(k=>points[k]);

/** A closed ring simplified, split at its two most distant corners so both halves keep their ends. */
export function simplifyRing(ring,epsilon){
 if(ring.length<5)return ring.slice();
 let far=0,best=-1;
 for(let k=1;k<ring.length;k++){const d=Det.hypot(ring[k][0]-ring[0][0],ring[k][1]-ring[0][1]);if(d>best){best=d;far=k;}}
 const a=simplifyLine(ring.slice(0,far+1),epsilon),b=simplifyLine([...ring.slice(far),ring[0]],epsilon);
 return [...a.slice(0,-1),...b.slice(0,-1)];
}

/**
 * A traced cell outline (closed) or a road's run of cell centres (open) smoothed by what
 * lies near each point only: resampled every half cell, averaged over two cells either
 * side (three passes; an open line keeps its ends), and thinned to the points where it
 * crosses a lattice of lines a cell apart. Unlike a simplification that picks the
 * farthest corner of a long stretch, an edit to the line in one place moves the smoothed
 * line there and nowhere else. `cell` is the grid's cell in metres.
 */
export function smoothLoop(loop,cell,{closed=true}={}){
 const pts=[],segs=closed?loop.length:loop.length-1;
 for(let i=0;i<segs;i++){
  const a=loop[i],b=loop[(i+1)%loop.length],n=Math.max(1,Math.round(Det.hypot(b[0]-a[0],b[1]-a[1])/(cell/2)));
  for(let k=0;k<n;k++)pts.push([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);
 }
 if(!closed)pts.push(loop.at(-1));
 const n=pts.length,R=4;
 if(n<2*R+2)return loop.slice();
 const at=i=>closed?(i+n)%n:Math.max(0,Math.min(n-1,i));
 let cur=pts;
 for(let pass=0;pass<3;pass++){
  const next=new Array(n);
  for(let i=0;i<n;i++){
   // An open line's ends stay put, and its window narrows towards them.
   const r=closed?R:Math.min(R,i,n-1-i);
   let x=0,y=0;
   for(let k=-r;k<=r;k++){const p=cur[at(i+k)];x+=p[0];y+=p[1];}
   next[i]=[x/(2*r+1),y/(2*r+1)];
  }
  cur=next;
 }
 const out=closed?[]:[pts[0]];
 for(let i=0;i<(closed?n:n-1);i++){
  const a=cur[i],b=cur[at(i+1)],axis=Math.abs(b[0]-a[0])>=Math.abs(b[1]-a[1])?0:1;
  if(Math.floor(a[axis]/cell)!==Math.floor(b[axis]/cell)&&(closed||i+1<n-1))out.push([Math.round(b[0]*100)/100,Math.round(b[1]*100)/100]);
 }
 if(!closed)out.push(pts[n-1]);
 return out.length>=(closed?3:2)?out:cur;
}

/** Chaikin corner cutting; an open line keeps its two ends. */
export function chaikin(points,{closed=false,rounds=1}={}){
 let pts=points;
 for(let round=0;round<rounds;round++){
  const out=closed?[]:[pts[0]],n=pts.length,last=closed?n:n-1;
  for(let i=0;i<last;i++){
   const a=pts[i],b=pts[(i+1)%n];
   out.push([.75*a[0]+.25*b[0],.75*a[1]+.25*b[1]],[.25*a[0]+.75*b[0],.25*a[1]+.75*b[1]]);
  }
  if(!closed)out.push(pts[n-1]);
  pts=out;
 }
 return pts;
}

export function lineLength(points){
 let s=0;
 for(let i=1;i<points.length;i++)s+=Det.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]);
 return s;
}

/** The point and unit tangent at arc length s along a polyline. */
export function pointAlong(points,s){
 let walked=0;
 for(let i=1;i<points.length;i++){
  const a=points[i-1],b=points[i],L=Det.hypot(b[0]-a[0],b[1]-a[1]);
  if(walked+L>=s||i===points.length-1){
   const t=L?Math.max(0,Math.min(1,(s-walked)/L)):0;
   return {point:[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t],tangent:L?[(b[0]-a[0])/L,(b[1]-a[1])/L]:[1,0]};
  }
  walked+=L;
 }
 return {point:points[0],tangent:[1,0]};
}

/**
 * Mark every cell a polyline passes through (a supercover, so the cells form a
 * four-connected wall that a four-connected flood cannot slip through), and every cell
 * whose centre is within half the line's width of it.
 */
export function rasterLine(grid,points,width,mark){
 const {cell,cols,rows,origin}=grid,half=width/2;
 for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k];
  let x=(a[0]-origin[0])/cell,y=(a[1]-origin[1])/cell;
  const x1=(b[0]-origin[0])/cell,y1=(b[1]-origin[1])/cell;
  let c=Math.floor(x),r=Math.floor(y);
  const c1=Math.floor(x1),r1=Math.floor(y1),dx=x1-x,dy=y1-y;
  const sx=Math.sign(dx),sy=Math.sign(dy);
  const tdx=sx?Math.abs(1/dx):Infinity,tdy=sy?Math.abs(1/dy):Infinity;
  let tx=sx>0?(c+1-x)*tdx:sx<0?(x-c)*tdx:Infinity,ty=sy>0?(r+1-y)*tdy:sy<0?(y-r)*tdy:Infinity;
  for(let guard=0;guard<4*(cols+rows);guard++){
   if(c>=0&&r>=0&&c<cols&&r<rows)mark(r*cols+c);
   if(c===c1&&r===r1)break;
   // Past the segment's end, stop: a walk that missed the end's cell by a rounding (an end
   // on a cell's edge) ran on in a straight line across the whole grid, and a city of a
   // million had long empty strips cut through its districts where no road ran.
   if(Math.min(tx,ty)>1)break;
   if(tx<ty){tx+=tdx;c+=sx;}else{ty+=tdy;r+=sy;}
  }
  if(half>cell*.5){
   const ex=b[0]-a[0],ey=b[1]-a[1],L2=ex*ex+ey*ey||1;
   const cc0=Math.max(0,Math.floor((Math.min(a[0],b[0])-half-origin[0])/cell)),cc1=Math.min(cols-1,Math.floor((Math.max(a[0],b[0])+half-origin[0])/cell));
   const rr0=Math.max(0,Math.floor((Math.min(a[1],b[1])-half-origin[1])/cell)),rr1=Math.min(rows-1,Math.floor((Math.max(a[1],b[1])+half-origin[1])/cell));
   for(let rr=rr0;rr<=rr1;rr++)for(let cc=cc0;cc<=cc1;cc++){
    const px=origin[0]+(cc+.5)*cell,py=origin[1]+(rr+.5)*cell,t=Math.max(0,Math.min(1,((px-a[0])*ex+(py-a[1])*ey)/L2));
    if(Det.hypot(px-a[0]-t*ex,py-a[1]-t*ey)<=half)mark(rr*cols+cc);
   }
  }
 }
}

/* ---- the footprint a replan keeps ------------------------------------------- */

/** A footprint's eras as text: runs of one character per cell, '.' outside and 'a' + era
    index inside, each followed by its length ("a12.300b4"). The plan keeps it, so a
    replan can stand on the same ground. */
export function encodeCells(foot,n){
 let out='',code=null,run=0;
 for(let i=0;i<n;i++){
  const c=foot.inside[i]?String.fromCharCode(97+foot.era[i]):'.';
  if(c===code){run++;continue;}
  if(code!==null)out+=code+run;
  code=c;run=1;
 }
 return code===null?'':out+code+run;
}

/** The eras encodeCells wrote, as an Int8Array (-1 outside), or null when the text does
    not cover exactly `n` cells. */
export function decodeCells(text,n){
 if(typeof text!=='string')return null;
 const era=new Int8Array(n).fill(-1);
 let at=0;
 for(const [,c,count] of text.matchAll(/([.a-z])(\d+)/g)){
  const k=Number(count),v=c==='.'?-1:c.charCodeAt(0)-97;
  if(at+k>n)return null;
  if(v>=0)era.fill(v,at,at+k);
  at+=k;
 }
 return at===n?era:null;
}

/**
 * A replan's footprint: the previous one, cell for cell, except inside `boxes` (the frame
 * boxes of the terrain edits that changed, with a margin). There ground the edit drowned
 * or made too steep drops out, and buildable ground that `foot` (the footprint grown
 * afresh on the new ground) takes comes in at its era, so taking an edit away again gives
 * back the footprint it was drawn on. Changes `foot` in place.
 */
export function pinFootprint(grid,foot,previous,{boxes,eras}){
 const cellHa=grid.cell*grid.cell/10000,{cols,rows}=grid;
 const inBox=new Uint8Array(grid.n);
 for(const [x0,y0,x1,y1] of boxes){
  const c0=Math.max(0,Math.floor((x0-grid.origin[0])/grid.cell)),c1=Math.min(cols-1,Math.floor((x1-grid.origin[0])/grid.cell));
  const r0=Math.max(0,Math.floor((y0-grid.origin[1])/grid.cell)),r1=Math.min(rows-1,Math.floor((y1-grid.origin[1])/grid.cell));
  for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)inBox[r*cols+c]=1;
 }
 for(let i=0;i<grid.n;i++){
  let e=Math.min(previous[i],eras.length-1);
  if(inBox[i])e=!grid.buildable[i]?-1:e>=0?e:foot.inside[i]?foot.era[i]:-1;
  foot.inside[i]=e>=0?1:0;foot.era[i]=e;foot.capacity[i]=e>=0?eras[e].density*cellHa:0;
 }
 return foot;
}
