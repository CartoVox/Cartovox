/* SPDX-License-Identifier: MIT
 * CartoVox city terrain (Delta V15): the TerrainField every planning and drawing stage
 * reads the ground through. docs/design/city-builder-v15.md §6B is the written form.
 *
 * A field is a regular grid of heights in whole decimetres (int16, owner decision D4)
 * plus the water bodies and cliffs that stand on it, in the city's frame: metres, x east,
 * y south. Phase 0 makes only flat fields (one height everywhere); world/city_site.py and
 * the author's terrain tools fill real ones through the same interface.
 */

export const FIELD_FORMAT='cartovox-city-terrain';
export const FIELD_VERSION=1;
/** Height in decimetres, so int16 spans -3,276.8 m to 3,276.7 m. */
const DM=10;
const MAX_CELLS=8192;
export const WATER_KINDS=['sea','lake','river','canal','pond'];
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
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}
function boxOf(points,pad=0){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of points){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return [x0-pad,y0-pad,x1+pad,y1+pad];
}

/** Check one water body; returns a clean copy. A body is a polygon, or a centreline with a width. */
export function cleanWaterBody(body){
 if(!body||typeof body!=='object')throw Error('A water body is an object.');
 if(typeof body.id!=='string'||!/^[A-Za-z0-9_.:-]{1,80}$/.test(body.id))throw Error('A water body has a short id.');
 if(!WATER_KINDS.includes(body.kind))throw Error('Water is sea, lake, river, canal or pond.');
 const points=(list,min)=>{
  if(!Array.isArray(list)||list.length<min||list.length>200000)throw Error('A water outline has too few or too many points.');
  return list.map(p=>{if(!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite))throw Error('A water point is two numbers.');return [p[0],p[1]];});
 };
 const out={id:body.id,kind:body.kind,source:typeof body.source==='string'?body.source.slice(0,40):'authored'};
 if(body.polygon!==undefined)out.polygon=points(body.polygon,3);
 if(body.centreline!==undefined){
  out.centreline=points(body.centreline,2);
  if(!(Number.isFinite(body.width_m)&&body.width_m>0&&body.width_m<=10000))throw Error('A river line needs a width in metres.');
  out.width_m=body.width_m;
 }
 if(!out.polygon&&!out.centreline)throw Error('A water body is a polygon or a centreline.');
 if(body.name!==undefined&&body.name!==null){if(typeof body.name!=='string'||body.name.length>80)throw Error('A water name is short text.');out.name=body.name;}
 return out;
}

/**
 * The ground under a city.
 * `height` is Int16Array decimetres, row-major, `rows` × `cols`; cell (0, 0) has its
 * corner at `origin` and its centre half a cell in.
 */
export class TerrainField{
 constructor({cellM,cols,rows,origin,height,water=[],cliffs=[],provenance=[]}){
  if(!(cellM>0&&cellM<=1000))throw Error('A terrain cell is 0-1,000 metres.');
  if(!Number.isInteger(cols)||!Number.isInteger(rows)||cols<1||rows<1||cols>MAX_CELLS||rows>MAX_CELLS)throw Error('A terrain grid is 1 to 8,192 cells a side.');
  if(!(height instanceof Int16Array)||height.length!==cols*rows)throw Error('Terrain heights are one int16 per cell.');
  this.cellM=cellM;this.cols=cols;this.rows=rows;this.origin=[origin[0],origin[1]];this.height=height;
  this.water=water.map(cleanWaterBody);
  this.cliffs=cliffs.map(line=>line.map(p=>[p[0],p[1]]));
  this.provenance=provenance.map(row=>({...row}));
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
  return Math.hypot(gx,gy);
 }
 /** The water body at p, or null. */
 waterAt(p){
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
 isWet(p){return this.waterAt(p)!==null;}
 /** Dry, inside the grid and not too steep to build on. */
 buildable(p){
  const [x,y,w,h]=this.extent;
  if(p[0]<x||p[1]<y||p[0]>x+w||p[1]>y+h)return false;
  return !this.isWet(p)&&this.slopeAt(p)<=BUILDABLE_SLOPE;
 }
 /**
  * The cost of travelling from p to q, in metres of level dry road: the length, plus a
  * grade penalty, and Infinity where the straight line crosses water (bridges are the
  * arterial layer's business, with their own cost). Sampled every cell along the line.
  */
 cost(p,q){
  const length=Math.hypot(q[0]-p[0],q[1]-p[1]);
  if(!length)return 0;
  const steps=Math.max(1,Math.ceil(length/this.cellM));
  let total=0,prior=p,priorH=this.heightAt(p);
  for(let i=1;i<=steps;i++){
   const t=i/steps,r=[p[0]+(q[0]-p[0])*t,p[1]+(q[1]-p[1])*t];
   if(this.isWet(r))return Infinity;
   const h=this.heightAt(r),run=length/steps,grade=Math.abs(h-priorH)/run;
   // A 10% grade costs double; past 25% a cart cannot climb at all.
   total+=grade>.25?run*50:run*(1+10*grade);
   prior=r;priorH=h;
  }
  return total;
 }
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
  water:{format:'cartovox-city-water',version:1,bodies:field.water,cliffs:field.cliffs},
 };
}
export function fieldFromDocument(meta,heightBytes,water){
 const bytes=heightBytes instanceof Uint8Array?heightBytes.slice():new Uint8Array(heightBytes);
 if(bytes.length!==meta.cols*meta.rows*2)throw Error('The terrain heights do not match the grid.');
 return new TerrainField({cellM:meta.cell_m,cols:meta.cols,rows:meta.rows,origin:meta.origin,height:new Int16Array(bytes.buffer),
  water:water?.bodies||[],cliffs:water?.cliffs||[],provenance:meta.provenance||[]});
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
