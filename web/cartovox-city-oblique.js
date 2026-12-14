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
import {drawOps,lodFor,LAYERS} from './cartovox-city-paint.js';
import {query} from './cartovox-city-index.js';
import {styleFor,parseColour,mix} from './cartovox-city-art-styles.js';
import {buildingHole,paintBuildings} from './cartovox-city-art-roofs.js';
import {climateStyle} from './cartovox-city-art-ground.js';

/** Straight down to a low, panoramic angle, as Render Studio's camera allows. */
export const MAX_PITCH=75;
export const DEFAULT_PITCH=52;
/** Rows are painted this many times over and averaged back (world/oblique.py). */
export const SUPERSAMPLE=3;
/** How dark the sides of the ground go: the camera's pixels, not the map's. */
export const FACE_SHADE=.62;
/** A building's front: lit a little less than its roof, darker at its foot. */
const FACADE_SHADE=.86,FACADE_FOOT=.72;
/** How much lighter a front turned full to the sun is than one turned square to it, and
    one turned away darker, times the cosine of the sun's height (FACING). With no sun or
    under an overcast sky the fronts differ a little (FACING_OVERCAST), lit from the
    north-west as a map's hill shading is (LIGHT_FROM). */
const FACING=.35,FACING_OVERCAST=.1,LIGHT_FROM=315;
/** Heights are carried in half metres in one byte: up to 127.5 m. */
const LIFT_UNIT=.5;
const STOREY_M=3.2,ROOF_M=1.8;
/** From this many metres a pixel the city stands in its blocks (the plan's own overview). */
const MASS_MPP=3;
/** A wall and its works, in metres: no plan says, so these are a town wall's own. */
const WALL_M=8,TOWER_M=12,GATE_M=11;
/** Sky above the highest point, as a share of the picture (world/oblique.py). */
const SKY_SHARE=.05;

/** A tower's battlements above its top floor; a hall's or a barn's lofty floor. */
const BATTLEMENT_M=1.6,HALL_STOREY_M=4.4,BARN_STOREY_M=4.8;

/** How tall a building stands, in metres, from its kind, storeys and footprint. */
export function buildingHeight(kind,storeys,areaM2){
 const floors=Math.max(1,storeys||1),floor=Math.sqrt(Math.max(0,areaM2));
 if(kind==='stall')return 2.6;
 // A church's one storey is a nave: its height grows with its floor, to a cathedral's.
 if(kind==='church'||kind==='abbey'||kind==='temple'||kind==='cathedral')return Math.min(38,9+floor*.85);
 if(kind==='chapel')return Math.min(16,7+floor*.45);
 // A keep and a castle's towers stand to their battlements, above every roof round them.
 if(kind==='keep'||kind==='tower')return floors*STOREY_M+BATTLEMENT_M;
 if(kind==='gatehouse')return Math.max(GATE_M,floors*STOREY_M+BATTLEMENT_M);
 // A hall, a market hall or a barracks: lofty floors under a steep roof.
 if(kind==='hall'||kind==='market'||kind==='barracks'||kind==='inn')return floors*(kind==='inn'?STOREY_M:HALL_STOREY_M)+ROOF_M*1.5;
 // A barn, a granary, a warehouse or a stable: one tall floor under a big roof.
 if(kind==='barn'||kind==='granary'||kind==='warehouse'||kind==='stable')return floors*BARN_STOREY_M+ROOF_M*1.6;
 // A mill stands above its yard to turn its sails or hold its wheel's gear.
 if(kind==='mill')return Math.max(2,floors)*STOREY_M+ROOF_M*2;
 return floors*STOREY_M+ROOF_M;
}

/**
 * The tilted view's sky and light, as a share of the day: the colours of the sky from
 * its top to the horizon (null: no sky, the picture's ground stands on nothing), the
 * light's colour laid over the picture and how much of it (`tint`, `mix`), how bright the
 * picture is (`light`), how much of its colour it keeps (`colour`), and the sun's height
 * in degrees, which sets how much a front turned to it is lit over one turned away
 * (null: an overcast sky lights every side alike).
 */
export const SKIES=Object.freeze({
 none:{label:'No sky',sky:null,tint:[255,255,255],mix:0,light:1,colour:1,sun:50},
 day:{label:'Clear day',sky:[[104,152,212],[214,228,240]],tint:[255,252,244],mix:.04,light:1.02,colour:1,sun:55},
 morning:{label:'Morning',sky:[[132,160,206],[250,214,172]],tint:[255,214,168],mix:.14,light:1.02,colour:1,sun:16},
 evening:{label:'Evening',sky:[[64,72,132],[246,158,104]],tint:[255,166,112],mix:.22,light:.9,colour:.95,sun:7},
 overcast:{label:'Overcast',sky:[[146,152,162],[206,210,214]],tint:[204,210,218],mix:.16,light:.94,colour:.75,sun:null},
 night:{label:'Moonlit night',sky:[[8,12,30],[38,46,84]],tint:[96,116,176],mix:.5,light:.5,colour:.6,sun:30},
});
export const SKY_IDS=Object.keys(SKIES);
/** How much more a front turned to a low sun is lit than one turned away. */
const SUN_SIDE=.24;

/* How a front facing the camera is lit, as a multiplier: `turn` the plan's turn, `sun`
   the sun's compass bearing (null: no side lit more), `height` the sun's height. The
   front faces the camera, which looks up the turned plan; the plan's y runs south. */
export function frontLight(turn,sun,height){
 if(!Number.isFinite(sun)||!Number.isFinite(height))return 1;
 const a=turn*Math.PI/180,b=sun*Math.PI/180;
 // The front's outward normal, x east and y south, and the way to the sun.
 const nx=Math.sin(a),ny=Math.cos(a),toward=nx*Math.sin(b)-ny*Math.cos(b);
 return 1+SUN_SIDE*toward*Math.cos(height*Math.PI/180);
}

/* The picture under a sky: the light's colour and brightness over what was painted,
   and the sky's gradient behind it. In place; `rgba` is the trimmed picture. */
export function underSky(rgba,width,height,skyId){
 const sky=SKIES[skyId]||SKIES.none;
 if(skyId==='none'||!SKIES[skyId])return rgba;
 const [r0,g0,b0]=sky.tint,mix=sky.mix,light=sky.light,keep=sky.colour;
 for(let y=0;y<height;y++){
  const f=height>1?y/(height-1):1,top=sky.sky?.[0],low=sky.sky?.[1];
  const sr=top?top[0]+(low[0]-top[0])*f:0,sg=top?top[1]+(low[1]-top[1])*f:0,sb=top?top[2]+(low[2]-top[2])*f:0;
  for(let x=0;x<width;x++){
   const i=4*(y*width+x),a=rgba[i+3]/255;
   let r=rgba[i],g=rgba[i+1],b=rgba[i+2];
   if(a>0){
    const grey=.3*r+.59*g+.11*b;
    r=(grey+(r-grey)*keep)*(1-mix+mix*r0/255)*light;
    g=(grey+(g-grey)*keep)*(1-mix+mix*g0/255)*light;
    b=(grey+(b-grey)*keep)*(1-mix+mix*b0/255)*light;
   }
   if(top){
    rgba[i]=r*a+sr*(1-a);rgba[i+1]=g*a+sg*(1-a);rgba[i+2]=b*a+sb*(1-a);rgba[i+3]=255;
   }else{rgba[i]=r;rgba[i+1]=g;rgba[i+2]=b;}
  }
 }
 return rgba;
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
 const {ops,lod}=opsForBox(view,box,mpp,style,{labels,labelMpp:mpp});
 // From afar the plan draws a city as its blocks, and the tilted city stood as boxes
 // all of one beige. Its roofs are drawn as a closer look draws them, by material, on the
 // ground drawn for the sheet's own scale.
 const afar=lod==='overview'||lod==='blocks';
 if(afar)ops.push(...roofsAt(view,box,style));
 const drawn=afar?ops.filter(op=>!(op.layer===LAYERS.buildings&&op.source?.cls==='buildings'&&!op.detail)):ops;
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.fillStyle=styleFor(style).paper;
 ctx.fillRect(0,0,pw,ph);
 drawOps(ctx,drawn,{box,scale:1/mpp,style});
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
  // A courtyard is open to the sky: wind its hole the other way so the non-zero fill
  // leaves it as ground.
  const hole=buildingHole(t,i);
  if(hole){
   path.moveTo(hole[hole.length-1][0],hole[hole.length-1][1]);
   for(let k=hole.length-2;k>=0;k--)path.lineTo(hole[k][0],hole[k][1]);
   path.closePath();
  }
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
 // The bastions and ravelins are solid earthworks, lifted with the wall.
 for(const mass of view.cache.masses||[]){
  if(!mass.ring?.length)continue;
  sctx.fillStyle=`rgb(${code(mass.height_m||WALL_M)},0,255)`;
  sctx.beginPath();
  mass.ring.forEach((p,k)=>k?sctx.lineTo(p[0],p[1]):sctx.moveTo(p[0],p[1]));
  sctx.closePath();
  sctx.fill();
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

/* Every building's roof in `box` as the plan draws it close up ('buildings'), marked
   `detail` so the plan's own masses of churches and huts can be told from them. */
function roofsAt(view,box,styleId){
 const ops=[],lod=lodFor(.5),ctx=view.light?{...view.ctx,light:view.light}:view.ctx;
 const style=climateStyle(styleFor(styleId),ctx?.farming||'temperate');
 for(const d of tileDistricts(view.header,box)){
  const indexed=view.chunks.get(d.id);
  if(!indexed)continue;
  const items=query(indexed,'buildings',box[0],box[1],box[2],box[3]);
  if(items.length)for(const op of paintBuildings(indexed,items,style,lod,ctx||{climate:'temperate'},null))ops.push({...op,detail:true});
 }
 return ops;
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
 * stands on its own depth), sky (a SKIES id: the sky behind and the light over the
 * picture), sun (the sun's compass bearing, lighting the fronts turned to it; null: every
 * front alike)}. Returns {rgba, width, height, ms}.
 */
export function projectCity(sheet,{pitch=DEFAULT_PITCH,turn=0,relief=1,raise=1,over=SUPERSAMPLE,plinth=true,sky:skyId='none',sun=null}={}){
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
 // The fronts turned to the sun lit more, those turned away less (an overcast sky alike).
 const sunHeight=(SKIES[skyId]||SKIES.none).sun;
 const lit=frontLight(((turn%360)+360)%360,Number.isFinite(sun)?sun:NaN,sunHeight??NaN);
 // A building's or a wall's front is lit by the way it faces, each front its own: the
 // way down its height read across the sheet round the pixel at its eaves. One shade
 // for every front made a city of uniform boxes.
 const bearing=(Number.isFinite(sun)?sun:LIGHT_FROM)*Math.PI/180,towardX=Math.sin(bearing),towardY=-Math.cos(bearing);
 const facingK=Number.isFinite(sun)&&sunHeight!=null?FACING*Math.cos(sunHeight*Math.PI/180):FACING_OVERCAST;
 const facing=i=>{
  const x=i%w,y=(i-x)/w,at=(c,r)=>lift[Math.min(h-1,Math.max(0,r))*w+Math.min(w-1,Math.max(0,c))];
  const gx=at(x+1,y-1)+2*at(x+1,y)+at(x+1,y+1)-at(x-1,y-1)-2*at(x-1,y)-at(x-1,y+1);
  const gy=at(x-1,y+1)+2*at(x,y+1)+at(x+1,y+1)-at(x-1,y-1)-2*at(x,y-1)-at(x+1,y-1);
  const n=Math.hypot(gx,gy);
  // The front faces down its height: against the gradient.
  return n?1+facingK*(-(gx*towardX+gy*towardY)/n):lit;
 };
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
    const front=what?facing(i):lit;
    for(let q=y+1;q<foot;q++){
     let cr,cg,cb;
     if(what===1&&q<=standing){
      // A front lit from above: lighter at the eaves than at the foot.
      const s=(FACADE_SHADE-(FACADE_SHADE-FACADE_FOOT)*Math.min(1,(q-y)/run))*front;
      cr=facade[0]*s;cg=facade[1]*s;cb=facade[2]*s;
     }else if(what===2&&q<=standing){const s=FACE_SHADE*front;cr=wallFace[0]*s;cg=wallFace[1]*s;cb=wallFace[2]*s;}
     else if(what===0&&q<=lowest){const s=FACE_SHADE*lit;cr=pixels[p]*s;cg=pixels[p+1]*s;cb=pixels[p+2]*s;}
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
 const picture=trim(out,W,outRows);
 underSky(picture.rgba,picture.width,picture.height,skyId);
 return {...picture,ms:performance.now()-started};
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
