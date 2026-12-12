/* SPDX-License-Identifier: MIT
 * CartoVox city growth (CB2) for a town planned whole.
 *
 * A town of up to WHOLE_TOWN_MAX people with nothing drawn is planned whole by the
 * settlement planner: one district, no eras, no footprint grid. Where the world's history
 * dates the place (recipe.worldContext.chronicle, world/city_chronicle.py), its growth is
 * not inferred from the finished plan (cartovox-settlement-growth.js) but grown, as a city
 * planned by districts grows (cartovox-city-growth-sim.js): the town's own built ground,
 * read off its buildings onto a grid of TOWN_GROWTH_CELL_M cells, is taken stage by stage
 * from the nucleus its site gives it. The town's fabric is untouched; the plan keeps the
 * stage of every cell, and the growth view shows each building as of the stage its ground
 * was built in. Pure and deterministic: the same town, ground and recipe give the same
 * stages.
 */
import {decodeChunk} from './cartovox-city-doc.js';
import {resolveEras,encodeCells} from './cartovox-city-footprint.js';
import {chooseNucleus,growEras,plannedTown} from './cartovox-city-growth-sim.js';
import * as Det from './cartovox-settlement-math.js';

/** The grid a town planned whole grows on, metres. */
export const TOWN_GROWTH_CELL_M=10;

/** Whether the world's history dates the place: a founding year, or a year it already stood by. */
export function datedPlace(recipe){
 const c=recipe?.worldContext?.chronicle;
 return !!c&&(Number.isFinite(c.founded)||Number.isFinite(c.standing_by));
}

/* Even-odd point in ring. */
function inRing(p,ring){
 let inside=false;
 for(let a=0,b=ring.length-1;a<ring.length;b=a++){
  const [xa,ya]=ring[a],[xb,yb]=ring[b];
  if((ya>p[1])!==(yb>p[1])&&p[0]<xa+(xb-xa)*(p[1]-ya)/(yb-ya))inside=!inside;
 }
 return inside;
}

/* The dry ground at the shore nearest the market, for a port: rays out from [0,0], the
   last dry point before the first water. */
function shoreNear(field,reach=800,step=10){
 let best=null,bestD=Infinity;
 for(let k=0;k<32;k++){
  const a=k*Math.PI/16,u=[Det.cos(a),Det.sin(a)];
  for(let r=step;r<=reach&&r<bestD;r+=step){
   if(field.isWet([u[0]*r,u[1]*r])){
    const d=r-step;
    if(d<bestD){bestD=d;best=[u[0]*d,u[1]*d];}
    break;
   }
  }
 }
 return best;
}

/**
 * How a town planned whole grew: {nucleus, planned, grid, stages, cells} for the plan
 * (plan.growth), or null when its chunk has no buildings. `field` is the town's ground (its
 * water and heights), `bytes` its one district's chunk, `intent` the author's (its eras).
 */
export function townGrowth(field,bytes,recipe,intent=null){
 const chunk=decodeChunk(bytes),b=chunk.buildings;
 if(!b?.count)return null;
 const [ox,oy]=chunk.origin,rings=[];
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(let i=0;i<b.count;i++){
  const ring=[];
  for(let v=b.offsets[i];v<b.offsets[i+1];v++){
   const p=[b.coords[2*v]+ox,b.coords[2*v+1]+oy];
   ring.push(p);
   x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);
  }
  if(ring.length>=3)rings.push(ring);
 }
 if(!rings.length)return null;
 const cell=TOWN_GROWTH_CELL_M,margin=3*cell;
 const origin=[Math.floor(x0-margin),Math.floor(y0-margin)];
 const cols=Math.ceil((x1-x0+2*margin)/cell),rows=Math.ceil((y1-y0+2*margin)/cell),n=cols*rows;
 const grid={cols,rows,cell,n,origin,buildable:new Uint8Array(n),water:new Uint16Array(n),height:new Float32Array(n)};
 const centre=i=>{const c=i%cols,r=(i-c)/cols;return [origin[0]+(c+.5)*cell,origin[1]+(r+.5)*cell];};
 for(let i=0;i<n;i++){
  const p=centre(i),wet=field.isWet(p);
  grid.water[i]=wet?1:0;grid.buildable[i]=wet?0:1;grid.height[i]=field.heightAt(p);
 }
 // The built ground: every cell a building stands in (its centre covered, or the
 // building's own middle in it), and the yards and streets between them (two cells
 // either side), so the town is one piece where its streets join it. Buildings, not
 // blocks: a quay apron or a square is a block with nothing on it, and a town did not
 // begin there.
 const built=new Uint8Array(n),weight=new Float32Array(n);
 for(const ring of rings){
  let rx0=Infinity,ry0=Infinity,rx1=-Infinity,ry1=-Infinity;
  for(const p of ring){rx0=Math.min(rx0,p[0]);ry0=Math.min(ry0,p[1]);rx1=Math.max(rx1,p[0]);ry1=Math.max(ry1,p[1]);}
  const c0=Math.max(0,Math.floor((rx0-origin[0])/cell)),c1=Math.min(cols-1,Math.floor((rx1-origin[0])/cell));
  const r0=Math.max(0,Math.floor((ry0-origin[1])/cell)),r1=Math.min(rows-1,Math.floor((ry1-origin[1])/cell));
  for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){const i=r*cols+c;if(!built[i]&&inRing(centre(i),ring))built[i]=1;}
  const mc=Math.floor(((rx0+rx1)/2-origin[0])/cell),mr=Math.floor(((ry0+ry1)/2-origin[1])/cell);
  if(mc>=0&&mr>=0&&mc<cols&&mr<rows){built[mr*cols+mc]=1;weight[mr*cols+mc]++;}
 }
 let inside=built;
 for(let pass=0;pass<2;pass++){
  const next=inside.slice();
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   const i=r*cols+c;
   if(inside[i]||!grid.buildable[i])continue;
   for(let dr=-1;dr<=1&&!next[i];dr++)for(let dc=-1;dc<=1;dc++){
    const rr=r+dr,cc=c+dc;
    if(rr>=0&&cc>=0&&rr<rows&&cc<cols&&inside[rr*cols+cc]){next[i]=1;break;}
   }
  }
  inside=next;
 }
 let total=0;
 for(let i=0;i<n;i++)if(inside[i]&&grid.buildable[i])total+=weight[i];else inside[i]=0;
 if(!total)return null;
 // Each era's buildings: as many as its ground holds, its people at its density (a
 // stage's share is counted in buildings, so the hamlet is houses, not yards).
 const population=recipe.settlement.population,eras=resolveEras(intent?.eras,population);
 const share=eras.map(e=>e.share/Math.max(1,e.density)),sum=share.reduce((a,w)=>a+w,0)||1;
 const counts=share.map(w=>Math.round(total*w/sum));
 counts[counts.length-1]=total-counts.slice(0,-1).reduce((a,c)=>a+c,0);
 const port=recipe.settlement.port?shoreNear(field):null;
 const nucleus=chooseNucleus({recipe,field,grid,harbour:port?{point:port}:null});
 const planned=plannedTown(recipe);
 const foot=growEras(grid,{nucleus,population,eras,seed:recipe.seed>>>0,recipe,planned,footprint:{inside,counts,need:0},weight});
 const cells=foot.stages.map(()=>0);
 for(let i=0;i<n;i++)if(foot.inside[i]&&foot.stage[i]>=0)cells[foot.stage[i]]++;
 const round=v=>Math.round(v*100)/100;
 return {nucleus:{kind:nucleus.kind,point:[round(nucleus.point[0]),round(nucleus.point[1])],why:nucleus.why},planned,
  grid:{cell_m:cell,cols,rows,origin},
  stages:foot.stages.map((st,s)=>({id:st.id,name:st.name,era:eras[st.era].id,cells:cells[s]})),
  cells:encodeCells({inside:foot.inside,era:foot.stage},n)};
}
