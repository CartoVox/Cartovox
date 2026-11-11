/* SPDX-License-Identifier: MIT
 * CartoVox tilted city (Delta V15): the city plan seen from an oblique camera, its
 * ground in relief and its buildings, walls and towers standing at their height.
 *
 * This is Render Studio's oblique camera (world/oblique.py) brought to the city, with the
 * same two decisions behind it:
 *
 *  - The camera tilts the finished, composited plan, not the layers: a street drawn on a
 *    hillside stays on that hillside because it is the same pixel. The plan is drawn by
 *    the tile workers exactly as an export draws it (opsForBox), and beside it a height
 *    sheet of the same pixels: the ground's own height plus, where the plan has them,
 *    each building's storeys and the walls, towers and gatehouses.
 *  - Rows land on whole pixels, so a slope comes out in terraces; projecting into a frame
 *    `over` times taller and averaging back removes them (supersample 3, as Render
 *    Studio's). The ground's height is read smoothly between pixels, a building's
 *    exactly, so a wall is a wall and not a ramp.
 *
 * What the world camera does not need and the city does: the city can be turned (the
 * plan is rotated about its middle before the tilt, on the fly, so no turned copy of the
 * sheet is ever held), and the piece of ground shown stands on a plinth, so the edge of
 * the picture reads as a cut through the ground and not as a curtain to the frame's foot.
 *
 * Painting is front to back, one column at a time, keeping the highest pixel written:
 * far ground shows only where it rises above everything nearer. Each pixel of the tall
 * frame is written at most once, so a column is painted into a small buffer and averaged
 * straight into the picture; nothing the size of the tall frame is ever allocated.
 *
 * sheetPart(view, job) runs in a tile worker (city-tile-worker.js 'oblique'); projectCity
 * runs in city-oblique-worker.js. Neither touches the page.
 */
import {opsForBox,tileDistricts} from './cartovox-city-tiles.js';
import {drawOps} from './cartovox-city-paint.js';
import {query} from './cartovox-city-index.js';
import {styleFor,parseColour,mix} from './cartovox-city-art-styles.js';

/** Straight down to a low, panoramic angle, as Render Studio's camera allows. */
export const MAX_PITCH=75;
export const DEFAULT_PITCH=52;
/** Rows are painted this many times over and averaged back (world/oblique.py). */
export const SUPERSAMPLE=3;
/** How dark the sides of the ground go: the camera's pixels, not the map's. */
export const FACE_SHADE=.62;
/** A building's front: lit a little less than its roof, darker at its foot. */
const FACADE_SHADE=.86,FACADE_FOOT=.72;
/** Heights are carried in half metres in one byte: up to 127.5 m. */
const LIFT_UNIT=.5;
const STOREY_M=3.2,ROOF_M=1.8;
/** From this many metres a pixel the city stands in its blocks (the plan's own overview). */
const MASS_MPP=3;
/** A wall and its works, in metres: no plan says, so these are a town wall's own. */
const WALL_M=8,TOWER_M=12,GATE_M=11;
/** Sky above the highest point, as a share of the picture (world/oblique.py). */
const SKY_SHARE=.05;

/** How tall a building stands, in metres, from its kind, storeys and footprint. */
export function buildingHeight(kind,storeys,areaM2){
 if(kind==='stall')return 2.6;
 // A church's one storey is a nave: its height grows with its floor, to a cathedral's.
 if(kind==='church'||kind==='abbey')return Math.min(38,9+Math.sqrt(Math.max(0,areaM2))*.85);
 return Math.max(1,storeys||1)*STOREY_M+ROOF_M;
}

function ringArea(t,i){
 let s=0;
 const a=t.offsets[i],b=t.offsets[i+1];
 for(let v=a,w=b-1;v<b;w=v++)s+=t.coords[2*w]*t.coords[2*v+1]-t.coords[2*v]*t.coords[2*w+1];
 return Math.abs(s)/2;
}

/* Each block's height when the city stands in blocks: the mean of its buildings'
   heights, weighted by their floor. Buildings in no block are `loose` and stand on their
   own. Worked out once a chunk. */
function blockHeights(indexed){
 if(indexed.obliqueBlocks)return indexed.obliqueBlocks;
 const chunk=indexed.chunk,t=chunk.buildings,lots=chunk.lots,kinds=chunk.enums['buildings.kind']||[];
 const sum=new Float64Array(chunk.blocks.count),weight=new Float64Array(chunk.blocks.count),loose=[];
 for(let i=0;i<t.count;i++){
  const lot=t.lot[i],b=lot<lots.count?lots.block[lot]:0xffffffff;
  if(b>=chunk.blocks.count){loose.push(i);continue;}
  const area=ringArea(t,i);
  sum[b]+=buildingHeight(kinds[t.kind[i]],t.storeys[i],area)*area;
  weight[b]+=area;
 }
 const block=new Float32Array(chunk.blocks.count);
 for(let b=0;b<block.length;b++)if(weight[b])block[b]=sum[b]/weight[b];
 return indexed.obliqueBlocks={block,loose};
}

/* The level standing water lies at: the level the site or the author gave it, the sea's
   datum otherwise (world/city_site.py keeps the sea floor below it and every lake below
   its own level). A river has no one level -- it falls along its course -- so it keeps
   the ground it runs on. */
function standingLevel(body){
 if(Number.isFinite(body.level_m))return body.level_m;
 return body.kind==='sea'?0:null;
}

/* The ground's height at each pixel of a part, with standing water laid flat at its
   level, so a lake is not drawn as the hollow of its bed. The water is found by drawing
   its outlines onto the part (body number in red and green), not by testing every
   pixel against every shore. */
function groundPart(view,box,mpp,pw,ph){
 const field=view.field,ground=new Float32Array(pw*ph);
 for(let r=0;r<ph;r++){
  const y=box[1]+(r+.5)*mpp;
  for(let c=0;c<pw;c++)ground[r*pw+c]=field.heightAt([box[0]+(c+.5)*mpp,y]);
 }
 const standing=[];
 field.water.forEach((body,b)=>{
  const level=standingLevel(body),reach=field._wetBoxes?.[b];
  if(level===null||!body.polygon?.length)return;
  if(reach&&(reach[0]>box[2]||reach[2]<box[0]||reach[1]>box[3]||reach[3]<box[1]))return;
  standing.push({body,level});
 });
 if(!standing.length)return ground;
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.setTransform(1/mpp,0,0,1/mpp,-box[0]/mpp,-box[1]/mpp);
 standing.forEach(({body},k)=>{
  const n=k+1;
  ctx.fillStyle=`rgb(${n%256},${Math.floor(n/256)},255)`;
  ctx.beginPath();
  body.polygon.forEach((p,j)=>j?ctx.lineTo(p[0],p[1]):ctx.moveTo(p[0],p[1]));
  ctx.closePath();
  ctx.fill();
 });
 const raw=ctx.getImageData(0,0,pw,ph).data;
 for(let i=0;i<pw*ph;i++){
  if(raw[4*i+3]<128)continue;
  const n=raw[4*i]+256*raw[4*i+1];
  if(n>=1&&n<=standing.length)ground[i]=standing[n-1].level;
 }
 return ground;
}

/**
 * One part of the tilted view's sheet, in a tile worker: the plan drawn as an export
 * draws it and the height of every pixel. job: {area (frame metres), width, height (the
 * sheet's pixels), style, part: [x, y, w, h], labels}. Returns {pixels (RGBA), ground
 * (Float32 metres), lift (Uint8, half metres above the ground), kind (Uint8: 0 ground,
 * 1 building, 2 wall)}, every array transferable.
 */
export function sheetPart(view,{area,width,style='plan',part,labels=false}){
 const [px,py,pw,ph]=part,mpp=(area[2]-area[0])/width;
 const box=[area[0]+px*mpp,area[1]+py*mpp,area[0]+(px+pw)*mpp,area[1]+(py+ph)*mpp];
 const {ops}=opsForBox(view,box,mpp,style,{labels,labelMpp:mpp});
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.fillStyle=styleFor(style).paper;
 ctx.fillRect(0,0,pw,ph);
 drawOps(ctx,ops,{box,scale:1/mpp,style});
 const pixels=ctx.getImageData(0,0,pw,ph).data;

 const ground=groundPart(view,box,mpp,pw,ph);

 // What stands on the ground, drawn as one colour per height: red the height in half
 // metres, green a building, blue a wall. 'lighten' keeps the taller of two that meet.
 const stand=new OffscreenCanvas(pw,ph),sctx=stand.getContext('2d',{willReadFrequently:true});
 sctx.fillStyle='#000';
 sctx.fillRect(0,0,pw,ph);
 sctx.globalCompositeOperation='lighten';
 sctx.setTransform(1/mpp,0,0,1/mpp,-box[0]/mpp,-box[1]/mpp);
 const code=m=>Math.max(1,Math.min(255,Math.round(m/LIFT_UNIT)));
 const byHeight=new Map();
 const ring=(t,i,ox,oy,h)=>{
  let path=byHeight.get(h);
  if(!path)byHeight.set(h,path=new Path2D());
  const a=t.offsets[i],b=t.offsets[i+1];
  path.moveTo(t.coords[2*a]+ox,t.coords[2*a+1]+oy);
  for(let v=a+1;v<b;v++)path.lineTo(t.coords[2*v]+ox,t.coords[2*v+1]+oy);
  path.closePath();
 };
 // Where a building is under a few pixels the city stands in its blocks, each at the
 // mean height of its buildings: as many paths as blocks rather than as houses, which
 // is what keeps a metropolis seen whole to a fraction of a second.
 const masses=mpp>=MASS_MPP,pad=40;
 for(const d of tileDistricts(view.header,[box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad])){
  const indexed=view.chunks.get(d.id);
  if(!indexed)continue;
  const chunk=indexed.chunk,t=chunk.buildings,[ox,oy]=chunk.origin;
  if(masses){
   const {block,loose}=blockHeights(indexed);
   for(const i of query(indexed,'blocks',box[0],box[1],box[2],box[3]))if(block[i])ring(chunk.blocks,i,ox,oy,code(block[i]));
   for(const i of loose)ring(t,i,ox,oy,code(buildingHeight(chunk.enums['buildings.kind']?.[t.kind[i]],t.storeys[i],ringArea(t,i))));
   continue;
  }
  const kinds=chunk.enums['buildings.kind']||[];
  for(const i of query(indexed,'buildings',box[0],box[1],box[2],box[3]))ring(t,i,ox,oy,code(buildingHeight(kinds[t.kind[i]],t.storeys[i],ringArea(t,i))));
 }
 for(const [h,path] of byHeight){sctx.fillStyle=`rgb(${h},255,0)`;sctx.fill(path);}
 // The walls the plan's works drew (opsForBox filled the cache), at least a pixel wide.
 for(const wall of view.cache.walls||[]){
  if(wall.box[0]>box[2]+pad||wall.box[2]<box[0]-pad||wall.box[1]>box[3]+pad||wall.box[3]<box[1]-pad)continue;
  sctx.strokeStyle=`rgb(${code(WALL_M)},0,255)`;
  sctx.lineWidth=Math.max(wall.width,1.2*mpp);
  sctx.lineJoin='round';
  sctx.beginPath();
  wall.points.forEach((p,k)=>k?sctx.lineTo(p[0],p[1]):sctx.moveTo(p[0],p[1]));
  if(wall.closed)sctx.closePath();
  sctx.stroke();
  const round=(points,radius,metres)=>{
   if(!points?.length)return;
   sctx.fillStyle=`rgb(${code(metres)},0,255)`;
   sctx.beginPath();
   for(const p of points){sctx.moveTo(p[0]+radius,p[1]);sctx.arc(p[0],p[1],radius,0,2*Math.PI);}
   sctx.fill();
  };
  round(wall.towers,Math.max(wall.width*1.05,mpp),TOWER_M);
  round(wall.gateAt,Math.max(wall.width*1.5,mpp),GATE_M);
 }
 const raw=sctx.getImageData(0,0,pw,ph).data,lift=new Uint8Array(pw*ph),kind=new Uint8Array(pw*ph);
 for(let i=0;i<pw*ph;i++){
  // An edge pixel the canvas half covered carries half the height: it is the thing
  // standing there at its whole height when more than half covered, ground otherwise.
  const g=raw[4*i+1],b=raw[4*i+2];
  const cover=g>127?g:b>127?b:0;
  kind[i]=g>127?1:b>127?2:0;
  lift[i]=cover?Math.min(255,Math.round(raw[4*i]*255/cover)):0;
 }
 // Reading a height back from a half-covered byte is off by up to one step, which at a
 // street's scale is a spike above the eaves: an edge takes the height of the whole
 // pixels beside it when it has any.
 for(let r=0;r<ph;r++)for(let c=0;c<pw;c++){
  const i=r*pw+c,cover=Math.max(raw[4*i+1],raw[4*i+2]);
  if(!kind[i]||cover>=250)continue;
  let best=-1;
  for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++){
   const rr=r+dr,cc=c+dc,j=rr*pw+cc;
   if(rr<0||cc<0||rr>=ph||cc>=pw||(!dr&&!dc))continue;
   if(Math.max(raw[4*j+1],raw[4*j+2])>=250&&raw[4*j]>best)best=raw[4*j];
  }
  if(best>=0)lift[i]=best;
 }
 return {pixels,ground,lift,kind};
}

/** The colours the sides of buildings and walls, and the cut ground under the picture,
    take in a style: [r, g, b] each. */
export function faceColours(style){
 const s=styleFor(style),rgb=c=>parseColour(c).slice(0,3);
 return {facade:rgb(mix(s.paper,s.wall,.45)),wall:rgb(s.wall),earth:rgb(mix(s.land,'#3a2d20',.5))};
}

/**
 * The tilted picture of a sheet. sheet: {width, height, mpp, pixels, ground, lift, kind,
 * faces: {facade, wall}}. options: {pitch (degrees from straight down), turn (degrees,
 * the plan turned clockwise), relief (the ground's height times life size), raise (what
 * stands on it, times its height), over (supersample), plinth (true: the cut ground
 * stands on its own depth)}. Returns {rgba, width, height, ms}.
 */
export function projectCity(sheet,{pitch=DEFAULT_PITCH,turn=0,relief=1,raise=1,over=SUPERSAMPLE,plinth=true}={}){
 const started=performance.now();
 const {width:w,height:h,mpp,pixels,ground,lift,kind,faces}=sheet;
 const tilt=Math.min(MAX_PITCH,Math.max(0,pitch))*Math.PI/180,cos=Math.cos(tilt);
 const a=((turn%360)+360)%360*Math.PI/180,ca=Math.cos(a),sa=Math.sin(a);
 over=Math.max(1,Math.min(4,Math.round(over)));
 // The turned plan's frame, the sheet's corners turned about its middle.
 const W=Math.max(1,Math.ceil(Math.abs(w*ca)+Math.abs(h*sa))),H=Math.max(1,Math.ceil(Math.abs(w*sa)+Math.abs(h*ca)));
 let low=Infinity,high=-Infinity,tallest=0;
 for(let i=0;i<w*h;i++){const g=ground[i];if(g<low)low=g;if(g>high)high=g;if(lift[i]>tallest)tallest=lift[i];}
 if(!Number.isFinite(low))low=high=0;
 // Screen pixels (of the tall frame) a metre of height lifts.
 const k=over/mpp,riseMax=((high-low)*relief+tallest*LIFT_UNIT*raise)*k;
 // The plinth: a slab under the ground a twentieth of the picture's depth, at least 4 px.
 const depth=plinth?Math.max(4*over,.05*H*over*cos):0;
 const rows=H*over,yLow=-riseMax,yHigh=rows*cos+depth;
 const sky=Math.ceil((yHigh-yLow)*SKY_SHARE),top=Math.floor(yLow)-sky;
 const tallRows=Math.ceil(yHigh-top)+1,outRows=Math.ceil(tallRows/over);
 const out=new Uint8ClampedArray(W*outRows*4);
 const column=new Uint8ClampedArray(tallRows*4),written=new Uint8Array(tallRows);
 const facade=faces?.facade||[200,190,170],wallFace=faces?.wall||[170,160,140],earth=faces?.earth||[110,90,66];
 const cx=w/2,cy=h/2,ux=W/2,uy=H/2;
 for(let u=0;u<W;u++){
  column.fill(0);written.fill(0);
  let ceiling=tallRows;
  const dx=u+.5-ux;
  for(let r=rows-1;r>=0;r--){
   const dy=(r+.5)/over-uy;
   const sx=cx+ca*dx+sa*dy,sy=cy-sa*dx+ca*dy;
   if(sx<0||sy<0||sx>=w||sy>=h)continue;
   const i=Math.floor(sy)*w+Math.floor(sx);
   // The ground read smoothly between pixels; what stands on it exactly.
   const fx=Math.min(w-1.001,Math.max(0,sx-.5)),fy=Math.min(h-1.001,Math.max(0,sy-.5));
   const c0=Math.floor(fx),r0=Math.floor(fy),fu=fx-c0,fv=fy-r0,j=r0*w+c0;
   const g=(ground[j]*(1-fu)+ground[j+1]*fu)*(1-fv)+(ground[j+w]*(1-fu)+ground[j+w+1]*fu)*fv;
   const base=r*cos-top,floor=base-(g-low)*relief*k;
   const y=Math.round(floor-lift[i]*LIFT_UNIT*raise*k);
   if(y>=ceiling||y<0)continue;
   const p=4*i;
   column[4*y]=pixels[p];column[4*y+1]=pixels[p+1];column[4*y+2]=pixels[p+2];column[4*y+3]=pixels[p+3];
   written[y]=1;
   // The side this pixel shows, down to whatever this column last showed, or to the
   // foot of the plinth at the cut edge of the ground.
   const foot=Math.min(ceiling,Math.round(base+depth)+1);
   if(y+1<foot){
    // Down this column: the front of what stands here to the ground under it, the side
    // of the ground (a hill's face) to the lowest ground in the picture, then the plinth.
    const what=kind[i],standing=Math.round(floor),lowest=Math.round(base),run=Math.max(1,standing-y);
    for(let q=y+1;q<foot;q++){
     let cr,cg,cb;
     if(what===1&&q<=standing){
      // A front lit from above: lighter at the eaves than at the foot.
      const s=FACADE_SHADE-(FACADE_SHADE-FACADE_FOOT)*Math.min(1,(q-y)/run);
      cr=facade[0]*s;cg=facade[1]*s;cb=facade[2]*s;
     }else if(what===2&&q<=standing){cr=wallFace[0]*FACE_SHADE;cg=wallFace[1]*FACE_SHADE;cb=wallFace[2]*FACE_SHADE;}
     else if(what===0&&q<=lowest){cr=pixels[p]*FACE_SHADE;cg=pixels[p+1]*FACE_SHADE;cb=pixels[p+2]*FACE_SHADE;}
     else{
      // The cut ground, darker with depth.
      const s=1-.35*Math.min(1,(q-Math.min(standing,lowest))/Math.max(1,depth));
      cr=earth[0]*s;cg=earth[1]*s;cb=earth[2]*s;
     }
     column[4*q]=cr;column[4*q+1]=cg;column[4*q+2]=cb;column[4*q+3]=pixels[p+3];
     written[q]=1;
    }
   }
   ceiling=y;
  }
  // Averaged back down to the picture's rows (alpha-weighted, so the sky blends).
  for(let o=0;o<outRows;o++){
   let sr=0,sg=0,sb=0,sw=0;
   for(let q=o*over;q<Math.min(tallRows,(o+1)*over);q++){
    if(!written[q])continue;
    const al=column[4*q+3];
    sr+=column[4*q]*al;sg+=column[4*q+1]*al;sb+=column[4*q+2]*al;sw+=al;
   }
   if(!sw)continue;
   const at=4*(o*W+u);
   out[at]=sr/sw;out[at+1]=sg/sw;out[at+2]=sb/sw;out[at+3]=sw/over;
  }
 }
 return {...trim(out,W,outRows),ms:performance.now()-started};
}

/* The picture cut to what was painted, with a pixel of sky round it. */
function trim(rgba,W,H){
 let x0=W,y0=H,x1=-1,y1=-1;
 for(let y=0;y<H;y++)for(let x=0;x<W;x++){
  if(!rgba[4*(y*W+x)+3])continue;
  if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y;
 }
 if(x1<0)return {rgba:new Uint8ClampedArray(4),width:1,height:1};
 x0=Math.max(0,x0-1);y0=Math.max(0,y0-1);x1=Math.min(W-1,x1+1);y1=Math.min(H-1,y1+1);
 const width=x1-x0+1,height=y1-y0+1,cut=new Uint8ClampedArray(width*height*4);
 for(let y=0;y<height;y++)cut.set(rgba.subarray(4*((y0+y)*W+x0),4*((y0+y)*W+x1+1)),4*y*width);
 return {rgba:cut,width,height};
}
