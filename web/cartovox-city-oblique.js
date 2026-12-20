/* SPDX-License-Identifier: MIT
 * CartoVox isometric & tilted city (TT-5 / Delta V15): the city seen from an isometric
 * 2:1 dimetric camera (sharing the exact projection with Scene Studio's hero render,
 * web/scene-iso.js) or a free oblique camera, with ground relief, purpose-driven
 * building heights (lane D), pitched 3D roofs in each look's forms (lane F), walls,
 * towers and real 3D cast shadows.
 *
 *  - The plan is drawn by the tile workers (opsForBox) in the city's active look
 *    (palette, season, culture and mood), beside decimetre height fields for the ground,
 *    each building's eaves and its 3D roof surface (gable, hip, turf, dome, cone, flat
 *    battlements, courtyard, tent or ruin).
 *  - In isometric mode, pitch is locked to 60 degrees (30 degrees above the ground,
 *    cos 60 = 0.5), turn snaps to 45 + 90*k for the four corners, and vertical lift
 *    uses sin 60 = sqrt(3)/2 so the ratio of vertical lift to diagonal ground step is
 *    sqrt(6)/2 -- identical to web/scene-iso.js.
 *  - A single-pass slanted-wavefront horizon buffer computes 3D cast shadows across
 *    streets, squares, water, lower roofs and neighbouring facades in O(W * H).
 *  - Painting is front to back, one column at a time with supersampling (over = 3),
 *    separating sloped roof surfaces (shaded by 3D roof normal) from vertical facades
 *    (shaded by wall facing, height gradient and 3D cast shadow).
 *
 * sheetPart(view, job) runs in a tile worker (city-tile-worker.js 'oblique'); projectCity
 * runs in city-oblique-worker.js. Neither touches the page.
 */
import {opsForBox,tileDistricts} from './cartovox-city-tiles.js';
import {drawOps,lodFor,LAYERS} from './cartovox-city-paint.js';
import {query} from './cartovox-city-index.js';
import {styleFor,parseColour,mix,darker,hash32,MATERIALS} from './cartovox-city-art-styles.js';
import {buildingHole,paintBuildings,isRuin} from './cartovox-city-art-roofs.js';
import {climateStyle} from './cartovox-city-art-ground.js';
import {FADED,fadeEase,farmingFor} from './cartovox-city-art-vegetation.js';

/** Straight down to a low, panoramic angle, as Render Studio's camera allows. */
export const MAX_PITCH=75;
export const DEFAULT_PITCH=52;
/** Rows are painted this many times over and averaged back (world/oblique.py). */
export const SUPERSAMPLE=3;
/**
 * Shared 2:1 dimetric isometric camera, identical to Scene Studio's hero render
 * (web/scene-iso.js): 30 deg elevation above ground (pitch 60 deg from straight down,
 * cos 60 = 0.5), 45 deg + quarter-turn corners, and vertical lift sin 60 = sqrt(3)/2
 * so screen x = x - y and screen y = (x + y)/2 - z * sqrt(6)/2.
 */
export const ISO_CAMERA=Object.freeze({
 pitch:60,
 elevation:30,
 kz:Math.sqrt(6)/2,
 liftFactor:Math.sqrt(3)/2,
 corners:Object.freeze(['south-east','north-east','north-west','south-west']),
});
/** Quarter-turn plan rotation (degrees) for isometric corner k (0..3 or corner name). */
export function isoCornerTurn(corner=0){
 const idx=typeof corner==='string'?ISO_CAMERA.corners.indexOf(corner):Number(corner);
 const k=idx>=0?((Math.round(idx)%4)+4)%4:0;
 return (45+90*k)%360;
}
/**
 * The quarter-turn corner (0..3) that puts the city's sun at the viewer's front left,
 * identical to web/scene-iso.js bestTurn(azimuth).
 */
export function isoBestCorner(azimuth=315){
 const want=235;
 let best=0,gap=Infinity;
 for(let k=0;k<4;k++){
  const turned=((Number(azimuth)+90*k)%360+360)%360;
  const d=Math.min(Math.abs(turned-want),360-Math.abs(turned-want));
  if(d<gap-1e-9){gap=d;best=k;}
 }
 return best;
}
/** Project a world point (x east, y south, z up) with the shared 2:1 dimetric camera. */
export function isoProjectPoint(x,y,z=0,corner=0){
 const idx=typeof corner==='string'?ISO_CAMERA.corners.indexOf(corner):Number(corner);
 const k=idx>=0?((Math.round(idx)%4)+4)%4:0;
 const c=[1,0,-1,0][k],s=[0,1,0,-1][k];
 const rx=c*x-s*y,ry=s*x+c*y;
 return [rx-ry,(rx+ry)/2-z*ISO_CAMERA.kz];
}

/** The ground's relief an illustrated block opens with: its dry ground's rise (from the
    2nd to the 98th percentile) raised to RELIEF_AIM of the block's diagonal, within
    RELIEF_MIN..RELIEF_MAX times life size, in half steps (the dialog's slider). */
export const RELIEF_MIN=2,RELIEF_MAX=10,RELIEF_AIM=.09,RELIEF_FLAT_M=4;
export function autoRelief(sheet){
 const {width:w,height:h,mpp,ground,wet}=sheet||{};
 if(!ground?.length||!(mpp>0))return RELIEF_MIN;
 const heights=[];
 const step=Math.max(1,Math.floor(Math.sqrt(w*h/40000)));
 for(let y=0;y<h;y+=step)for(let x=0;x<w;x+=step){const i=y*w+x;if(!wet||!wet[i])heights.push(ground[i]);}
 if(heights.length<16)return RELIEF_MIN;
 heights.sort((a,b)=>a-b);
 const rise=heights[Math.floor(heights.length*.98)]-heights[Math.floor(heights.length*.02)];
 // Level ground has nothing to raise: a few metres of rise is a carved channel or a
 // terrace, and raised tenfold it stood as a canyon.
 if(rise<RELIEF_FLAT_M)return RELIEF_MIN;
 const want=RELIEF_AIM*Math.hypot(w,h)*mpp/Math.max(1,rise);
 return Math.max(RELIEF_MIN,Math.min(RELIEF_MAX,Math.round(want*2)/2));
}

/** The warm stone a diorama's town walls, towers and keeps are built of. */
const SANDSTONE='#d8b27a';

/** How dark the sides of the ground go: the camera's pixels, not the map's. */
export const FACE_SHADE=.62;
/** A building's front: lit a little less than its roof, darker at its foot. */
const FACADE_SHADE=.86,FACADE_FOOT=.72;
/** How much lighter a front turned full to the sun is than one turned square to it, and
    one turned away darker, times the cosine of the sun's height (FACING). With no sun or
    under an overcast sky the fronts differ a little (FACING_OVERCAST), lit from the
    north-west as a map's hill shading is (LIGHT_FROM). */
const FACING=.35,FACING_OVERCAST=.1,LIGHT_FROM=315;
/** Legacy 8-bit height step (half metres) for external Uint8Array sheets. */
const LIFT_UNIT=.5;
/** Sheet heightfield step in metres (decimetres in Uint16Array: up to 6,553.5 m). */
export const LIFT_SCALE=.1;
const STOREY_M=3.2,ROOF_M=1.8;
/** From this many metres a pixel the city stands in its blocks (the plan's own overview). */
const MASS_MPP=3;
/** A wall and its works, in metres: no plan says, so these are a town wall's own. */
const WALL_M=8,TOWER_M=15,GATE_M=13;
/** Sky above the highest point, as a share of the picture (world/oblique.py). */
const SKY_SHARE=.05;
/** Default sun altitude (degrees) for 3D cast shadows when no sky preset overrides it (matches scene-iso.js). */
const DEFAULT_SUN_ALT=40;

/** How far one house's roof is lighter or darker than the next (a share), and warmer or
    cooler (a share of red against blue). */
const ROOF_TONE=.15,ROOF_WARMTH=.09;

/** A tower's battlements above its top floor; a hall's or a barn's lofty floor. */
const BATTLEMENT_M=1.6,HALL_STOREY_M=4.4,BARN_STOREY_M=4.8;
/** A castle's keep stands above its curtain wall's towers, whatever floors the plan gave it. */
const KEEP_M=22,KEEP_TURRET_M=3.5;

/** Read a building's Lane D purpose (`buildings.use` extra column) if present, else null. */
export function buildingUse(chunk,i){
 const col=chunk?.extra?.find?.(([name])=>name==='buildings.use');
 const table=chunk?.enums?.['buildings.use'];
 if(!col||!table)return null;
 return table[col[2][i]]||null;
}

/**
 * How tall a building stands, in metres, from its kind, storeys, footprint area and
 * optional Lane D purpose (`use`). When `use` is omitted or null, preserves the exact
 * legacy kind-based heights.
 */
export function buildingHeight(kind,storeys,areaM2,use=null){
 const floors=Math.max(1,storeys||1),floor=Math.sqrt(Math.max(0,areaM2));
 if(use){
  switch(use){
   case 'cathedral':return Math.min(44,14+floor*.95);
   case 'abbey':return Math.min(34,10+floor*.85);
   case 'church':case 'temple':return Math.min(30,9+floor*.8);
   case 'chapel':return Math.min(16,7+floor*.45);
   case 'shrine':return 4.8;
   case 'keep':return Math.max(KEEP_M,floors*3.8+BATTLEMENT_M);
   case 'tower':return Math.max(13,floors*3.4+BATTLEMENT_M);
   case 'gatehouse':return Math.max(GATE_M,floors*3.4+BATTLEMENT_M);
   case 'watch_house':return Math.max(8.5,floors*3.5+BATTLEMENT_M);
   case 'town_hall':return Math.max(11.5,floors*4.6+ROOF_M*1.8);
   case 'guildhall':case 'courthouse':return Math.max(10,floors*4.5+ROOF_M*1.6);
   case 'market_hall':return floors*4.6+ROOF_M*1.7;
   case 'landmark':return Math.max(12,floors*4.8+ROOF_M*1.8);
   case 'barracks':case 'armoury':case 'prison':return floors*4.1+ROOF_M*1.3;
   case 'bathhouse':return floors*4.4+ROOF_M*1.8;
   case 'mint':case 'customs_house':case 'school':case 'hospital':return floors*3.8+ROOF_M*1.4;
   case 'barn':case 'granary':return floors*BARN_STOREY_M+ROOF_M*1.6;
   case 'warehouse':case 'shipyard':case 'works':return floors*4.5+ROOF_M*1.5;
   case 'stable':return floors*4.0+ROOF_M*1.4;
   case 'tannery':case 'dyeworks':case 'ropewalk':return floors*3.8+ROOF_M*1.2;
   case 'mill':return Math.max(2,floors)*3.5+ROOF_M*2.2;
   case 'manor':return Math.max(2,floors)*3.8+ROOF_M*1.6;
   case 'inn':case 'tavern':return floors*3.5+ROOF_M*1.5;
   case 'townhouse':return floors*3.4+ROOF_M*1.2;
   case 'tenement':return floors*3.1+ROOF_M;
   case 'shop':case 'workshop':return floors*3.4+ROOF_M*1.1;
   case 'farmhouse':return floors*3.2+ROOF_M*1.2;
   case 'cottage':return floors*2.9+ROOF_M*1.1;
   case 'hovel':return 2.5+ROOF_M*.7;
   case 'stall':return 2.6;
   case 'ruin':return 2.2;
   case 'empty':return 2.6;
   default:break;
  }
 }
 if(kind==='stall')return 2.6;
 // A church's one storey is a nave: its height grows with its floor, to a cathedral's.
 if(kind==='church'||kind==='abbey'||kind==='temple'||kind==='cathedral')return Math.min(38,9+floor*.85);
 if(kind==='chapel')return Math.min(16,7+floor*.45);
 // A keep and a castle's towers stand to their battlements, above every roof round them.
 if(kind==='keep')return Math.max(KEEP_M,floors*STOREY_M+BATTLEMENT_M);
 if(kind==='tower')return floors*STOREY_M+BATTLEMENT_M;
 if(kind==='gatehouse')return Math.max(GATE_M,floors*STOREY_M+BATTLEMENT_M);
 // A hall, a market hall or a barracks: lofty floors under a steep roof.
 if(kind==='hall'||kind==='market'||kind==='barracks'||kind==='inn')return floors*(kind==='inn'?STOREY_M:HALL_STOREY_M)+ROOF_M*1.5;
 // A barn, a granary, a warehouse or a stable: one tall floor under a big roof.
 if(kind==='barn'||kind==='granary'||kind==='warehouse'||kind==='stable')return floors*BARN_STOREY_M+ROOF_M*1.6;
 // A mill stands above its yard to turn its sails or hold its wheel's gear.
 if(kind==='mill')return Math.max(2,floors)*STOREY_M+ROOF_M*2;
 return floors*STOREY_M+ROOF_M;
}

/* Deterministic weighted pick from a look's `forms.roofs` map. */
function pickLookRoof(dist,serial,district){
 const entries=Object.entries(dist||{}).filter(([,w])=>Number(w)>0);
 if(!entries.length)return null;
 let total=0;
 for(const [,w] of entries)total+=Number(w);
 if(!(total>0))return null;
 let salt=0;
 const label=String(district||'');
 for(let k=0;k<label.length;k++)salt=(salt*31+label.charCodeAt(k))|0;
 const u=(hash32(salt,serial,0x700f)>>>0)/4294967296*total;
 let acc=0;
 for(const [name,w] of entries){acc+=Number(w);if(u<=acc)return name;}
 return entries[entries.length-1][0];
}

/**
 * Resolve a building's 3D roof form from its purpose, chunk roof kind, and the active
 * look's `forms` (lane F: e.g. `forms.roofs` distribution, `forms.towers`, `render.ruin`).
 */
export function resolveRoofForm(chunk,i,styleId='plan',use=null){
 const t=chunk.buildings,style=styleFor(styleId);
 const serial=t.serial[i];
 if(use==='ruin'||(style.render?.ruin&&isRuin(serial,style.render.ruin)))return 'ruin';
 const kind=chunk.enums['buildings.kind']?.[t.kind[i]]||'house';
 const ownRoof=chunk.enums['buildings.roof']?.[t.roof[i]]||'gable';
 const role=use||kind;
 if(role==='stall')return 'tent';
 if(role==='keep'||role==='tower'||role==='gatehouse'||role==='watch_house'){
  if(role==='tower'&&style.forms?.towers==='timber')return 'cone';
  return 'flat';
 }
 if(role==='cathedral'||role==='abbey'||role==='church'||role==='temple'||role==='bathhouse'){
  return ownRoof==='flat'?'flat':'dome';
 }
 if(role==='mill')return 'cone';
 if(ownRoof==='courtyard'||buildingHole(chunk,i))return 'courtyard';
 const lookForm=pickLookRoof(style.forms?.roofs,serial,chunk.district);
 if(lookForm)return lookForm;
 return ownRoof||'gable';
}

/**
 * The tilted/isometric view's sky and light, as a share of the day: the colours of the
 * sky from its top to the horizon (null: no sky, the picture's ground stands on nothing),
 * the light's colour laid over the picture and how much of it (`tint`, `mix`), how bright
 * the picture is (`light`), how much of its colour it keeps (`colour`), and the sun's
 * height in degrees, which sets both facade lighting and 3D cast shadow length
 * (null: an overcast sky lights every side alike with no cast shadows).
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
 const [r0,g0,b0]=sky.tint,mixK=sky.mix,light=sky.light,keep=sky.colour;
 for(let y=0;y<height;y++){
  const f=height>1?y/(height-1):1,top=sky.sky?.[0],low=sky.sky?.[1];
  const sr=top?top[0]+(low[0]-top[0])*f:0,sg=top?top[1]+(low[1]-top[1])*f:0,sb=top?top[2]+(low[2]-top[2])*f:0;
  for(let x=0;x<width;x++){
   const i=4*(y*width+x),a=rgba[i+3]/255;
   let r=rgba[i],g=rgba[i+1],b=rgba[i+2];
   if(a>0){
    const grey=.3*r+.59*g+.11*b;
    r=(grey+(r-grey)*keep)*(1-mixK+mixK*r0/255)*light;
    g=(grey+(g-grey)*keep)*(1-mixK+mixK*g0/255)*light;
    b=(grey+(b-grey)*keep)*(1-mixK+mixK*b0/255)*light;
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

function pointInRing(x,y,ring){
 let hit=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const xi=ring[i][0],yi=ring[i][1],xj=ring[j][0],yj=ring[j][1];
  if((yi>y)!==(yj>y)&&x<(xj-xi)*(y-yi)/(yj-yi)+xi)hit=!hit;
 }
 return hit;
}

/* Each block's height when the city stands in blocks: the mean of its buildings'
   purpose-driven heights, weighted by their floor. Buildings in no block are `loose`
   and stand on their own. Worked out once a chunk. */
function blockHeights(indexed){
 if(indexed.obliqueBlocks)return indexed.obliqueBlocks;
 const chunk=indexed.chunk,t=chunk.buildings,lots=chunk.lots,kinds=chunk.enums['buildings.kind']||[];
 const sum=new Float64Array(chunk.blocks.count),weight=new Float64Array(chunk.blocks.count),loose=[];
 for(let i=0;i<t.count;i++){
  const lot=t.lot[i],b=lot<lots.count?lots.block[lot]:0xffffffff;
  if(b>=chunk.blocks.count){loose.push(i);continue;}
  const area=ringArea(t,i),use=buildingUse(chunk,i);
  sum[b]+=buildingHeight(kinds[t.kind[i]],t.storeys[i],area,use)*area;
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
   level, so a lake is not drawn as the hollow of its bed; and beside it how deep the water
   stands at each pixel (`wet`, decimetres + 1; 0 on dry ground), which shades the water
   from its shallows to its deeps and shows its depth on the block's cut side. A river
   falls along its course, so it keeps its ground and is given a river's depth. */
const RIVER_DEPTH_M=2.5;
function groundPart(view,box,mpp,pw,ph){
 const field=view.field,ground=new Float32Array(pw*ph),wet=new Uint16Array(pw*ph);
 const grid=field.height,cols=field.cols,rowsN=field.rows,cellM=field.cellM;
 if(grid&&cols&&rowsN&&cellM){
  // field.heightAt's own bilinear between cell centres, with each column's and each row's
  // cells and weights worked out once (cartovox-city-terrain.js; decimetres).
  const cl=new Int32Array(pw),cr=new Int32Array(pw),cu=new Float32Array(pw);
  for(let c=0;c<pw;c++){
   const fx=(box[0]+(c+.5)*mpp-field.origin[0])/cellM-.5,c0=Math.floor(fx);
   cu[c]=fx-c0;cl[c]=Math.max(0,Math.min(cols-1,c0));cr[c]=Math.max(0,Math.min(cols-1,c0+1));
  }
  for(let r=0;r<ph;r++){
   const fy=(box[1]+(r+.5)*mpp-field.origin[1])/cellM-.5,r0=Math.floor(fy),v=fy-r0;
   const top=Math.max(0,Math.min(rowsN-1,r0))*cols,low=Math.max(0,Math.min(rowsN-1,r0+1))*cols;
   for(let c=0;c<pw;c++){
    const u=cu[c],a=cl[c],b=cr[c];
    ground[r*pw+c]=((grid[top+a]*(1-u)+grid[top+b]*u)*(1-v)+(grid[low+a]*(1-u)+grid[low+b]*u)*v)/10;
   }
  }
 }else{
  for(let r=0;r<ph;r++){
   const y=box[1]+(r+.5)*mpp;
   for(let c=0;c<pw;c++)ground[r*pw+c]=field.heightAt([box[0]+(c+.5)*mpp,y]);
  }
 }
 const bodies=[];
 field.water.forEach((body,b)=>{
  const reach=field._wetBoxes?.[b];
  if(!body.polygon?.length&&!body.centreline?.length)return;
  if(reach&&(reach[0]>box[2]||reach[2]<box[0]||reach[1]>box[3]||reach[3]<box[1]))return;
  bodies.push({body,level:standingLevel(body)});
 });
 if(!bodies.length)return {ground,wet};
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.setTransform(1/mpp,0,0,1/mpp,-box[0]/mpp,-box[1]/mpp);
 ctx.lineCap=ctx.lineJoin='round';
 bodies.forEach(({body},k)=>{
  const n=k+1,colour=`rgb(${n%256},${Math.floor(n/256)},255)`;
  ctx.beginPath();
  if(body.polygon?.length){
   body.polygon.forEach((p,j)=>j?ctx.lineTo(p[0],p[1]):ctx.moveTo(p[0],p[1]));
   ctx.closePath();
   ctx.fillStyle=colour;ctx.fill();
  }else{
   body.centreline.forEach((p,j)=>j?ctx.lineTo(p[0],p[1]):ctx.moveTo(p[0],p[1]));
   ctx.strokeStyle=colour;ctx.lineWidth=Math.max(mpp,Number(body.width_m)||mpp);ctx.stroke();
  }
 });
 const raw=ctx.getImageData(0,0,pw,ph).data;
 let river=null;
 for(let i=0;i<pw*ph;i++){
  if(raw[4*i+3]<128)continue;
  const n=raw[4*i]+256*raw[4*i+1];
  if(n<1||n>bodies.length)continue;
  const {body,level}=bodies[n-1];
  const depth=level===null?Math.min(RIVER_DEPTH_M,Math.max(.8,(Number(body.width_m)||40)/16)):Math.max(.5,level-ground[i]);
  // A river's surface stands its depth above the bed the site carved; its banks slope
  // down to it (riverBanks).
  if(level!==null)ground[i]=level;
  else{ground[i]+=depth;(river||=new Uint8Array(pw*ph))[i]=1;}
  wet[i]=Math.min(65535,1+Math.round(depth*10));
 }
 if(river)riverBanks(ground,river,pw,ph,mpp);
 return {ground,wet};
}

/* A river's banks as slopes: dry ground within BANK_M of a river, where it stands above
   the water, eased down to the surface of the nearest river pixel (two chamfer passes).
   A site carves a channel a few metres deep; raised with the relief its far bank stood
   as a cliff whose stair-stepped pixels read as a row of posts. A slope is hill-shaded
   like any other ground instead. In place. */
const BANK_M=9;
function riverBanks(ground,river,pw,ph,mpp){
 const reach=BANK_M/mpp;
 if(reach<1)return;
 const d=new Float32Array(pw*ph),surface=new Float32Array(pw*ph);
 for(let i=0;i<pw*ph;i++){d[i]=river[i]?0:1e9;surface[i]=river[i]?ground[i]:0;}
 const D=Math.SQRT2;
 const take=(i,j,step)=>{if(d[j]+step<d[i]){d[i]=d[j]+step;surface[i]=surface[j];}};
 for(let y=0;y<ph;y++)for(let x=0;x<pw;x++){
  const i=y*pw+x;if(river[i])continue;
  if(x>0)take(i,i-1,1);
  if(y>0){take(i,i-pw,1);if(x>0)take(i,i-pw-1,D);if(x<pw-1)take(i,i-pw+1,D);}
 }
 for(let y=ph-1;y>=0;y--)for(let x=pw-1;x>=0;x--){
  const i=y*pw+x;if(river[i])continue;
  if(x<pw-1)take(i,i+1,1);
  if(y<ph-1){take(i,i+pw,1);if(x<pw-1)take(i,i+pw+1,D);if(x>0)take(i,i+pw-1,D);}
 }
 for(let i=0;i<pw*ph;i++){
  if(river[i]||d[i]>reach||ground[i]<=surface[i])continue;
  const t=(d[i]-.5)/reach,ease=t<=0?0:t*t*(3-2*t);
  ground[i]=surface[i]+(ground[i]-surface[i])*ease;
 }
}

/* Compute eaves height and roof rise (metres) for a building's total height, span and form. */
export function roofProfileHeights(totalH,span,form){
 if(form==='ruin')return {eavesH:Math.min(2.4,Math.max(1.2,totalH*.45)),rise:0};
 if(form==='flat')return {eavesH:Math.max(2.4,totalH),rise:0};
 if(form==='tent')return {eavesH:Math.min(2.2,totalH*.7),rise:Math.max(.8,totalH*.35)};
 const half=Math.max(1.2,span/2);
 const pitch=form==='cone'?.95:form==='turf'?.62:form==='dome'?.55:.52;
 const rise=Math.min(half*pitch,Math.max(1.3,totalH*(form==='cone'?.45:.32)));
 return {eavesH:Math.max(2.4,totalH-rise),rise};
}

/* Rasterize a single building's 3D roof heightfield (gable, hip, turf, dome, cone, flat
   parapet, courtyard, tent or ruin) into decimetre `lift` and `eaves` buffers. */
function rasterizeBuildingRoof(chunk,i,form,totalH,box,mpp,pw,ph,lift,eaves,kind,art,pixels){
 const turfFill=art?.turfFill||null;
 const t=chunk.buildings,[ox,oy]=chunk.origin,angle=t.angle[i];
 const u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
 const hole=buildingHole(chunk,i);
 const rStart=t.range_offsets[i],rEnd=t.range_offsets[i+1];
 if(rEnd<=rStart)return false;
 const code10=m=>Math.max(1,Math.min(65535,Math.round(m/LIFT_SCALE)));
 const role=buildingUse(chunk,i)||chunk.enums['buildings.kind']?.[t.kind[i]]||'house';
 const battlemented=form==='flat'&&(role==='keep'||role==='tower'||role==='gatehouse'||role==='watch_house');
 const serial=t.serial[i];
 let painted=false;
 for(let r=rStart;r<rEnd;r++){
  const rcx=t.ranges[4*r]+ox,rcy=t.ranges[4*r+1]+oy,rw=t.ranges[4*r+2],rd=t.ranges[4*r+3];
  const longU=rw>=rd,along=longU?u:v,across=longU?v:u;
  const L=Math.max(rw,rd)/2,S=Math.min(rw,rd)/2;
  if(L<.3||S<.3)continue;
  const {eavesH,rise}=roofProfileHeights(totalH,S*2,form);
  const eavesCode=code10(eavesH);
  // Tight world-space AABB of this rotated rectangle.
  const hx=Math.abs(along[0])*L+Math.abs(across[0])*S+mpp;
  const hy=Math.abs(along[1])*L+Math.abs(across[1])*S+mpp;
  const c0=Math.max(0,Math.floor((rcx-hx-box[0])/mpp));
  const c1=Math.min(pw-1,Math.ceil((rcx+hx-box[0])/mpp));
  const r0=Math.max(0,Math.floor((rcy-hy-box[1])/mpp));
  const r1=Math.min(ph-1,Math.ceil((rcy+hy-box[1])/mpp));
  if(c0>c1||r0>r1)continue;
  const rLen=Math.max(0,L-S),domeR=Math.max(1,S*.88),domeCx=Math.max(0,L-domeR*.9);
  const margin=.35*mpp;
  for(let row=r0;row<=r1;row++){
   const wy=box[1]+(row+.5)*mpp,dy=wy-rcy;
   for(let col=c0;col<=c1;col++){
    const wx=box[0]+(col+.5)*mpp,dx=wx-rcx;
    const a=dx*along[0]+dy*along[1],b=dx*across[0]+dy*across[1];
    const aa=Math.abs(a),ab=Math.abs(b);
    if(aa>L+margin||ab>S+margin)continue;
    if(hole&&pointInRing(wx,wy,hole))continue;
    let h=eavesH,stone=null;
    if(form==='ruin'){
     const edgeDist=Math.min(L-aa,S-ab);
     if(edgeDist>Math.max(.85,1.2*mpp))continue;
     const seg=Math.floor((a+L)*1.5)+Math.floor((b+S)*1.5)*17;
     if((hash32(serial,seg,0x771)&3)===0)continue;
     h=eavesH*(.65+((hash32(serial,seg,0x331)&7)/14));
    }else if(form==='flat'){
     const rim=battlemented&&(L-aa<Math.max(.9,mpp)||S-ab<Math.max(.9,mpp));
     if(rim){
      const merlon=Math.floor((a+b)*0.65)&1;
      h=eavesH+(merlon?1.0:.45);
     }
     // A keep's corner turrets stand above its parapet, each with its own battlements.
     if(role==='keep'&&S>=3&&L-aa<S*.34&&S-ab<S*.34){
      const edge=L-aa<Math.max(.7,mpp)||S-ab<Math.max(.7,mpp)||L-aa>S*.34-Math.max(.7,mpp)||S-ab>S*.34-Math.max(.7,mpp);
      h=eavesH+KEEP_TURRET_M+(edge&&(Math.floor((a-b)*.7)&1)?1:0);
     }
     if(battlemented&&art?.keepTop)stone=rim||h>eavesH+1.5?art.stone:art.keepTop;
    }else if(form==='gable'||form==='turf'||form==='tent'){
     const frac=Math.max(0,1-ab/Math.max(.4,S));
     h=eavesH+rise*(form==='turf'?Math.sqrt(frac):frac);
    }else if(form==='hip'||form==='courtyard'){
     const da=Math.max(0,aa-rLen),dist=Math.max(da,ab);
     const frac=Math.max(0,1-dist/Math.max(.4,S));
     h=eavesH+rise*frac;
    }else if(form==='cone'){
     const rad=Math.hypot(a/Math.max(.4,L),b/Math.max(.4,S));
     const frac=Math.max(0,1-rad);
     h=eavesH+rise*frac;
    }else if(form==='dome'){
     const frac=Math.max(0,1-ab/Math.max(.4,S));
     h=eavesH+rise*frac;
     const rad=Math.hypot((a-domeCx)/domeR,b/domeR);
     if(rad<1)h=Math.max(h,eavesH+rise*1.45*Math.sqrt(1-rad*rad));
    }
    const idx=row*pw+col,hc=code10(h);
    if(hc>lift[idx]){
     lift[idx]=hc;
     eaves[idx]=eavesCode;
     // A keep's, a tower's or a gatehouse's sides are the town wall's stone (kind 2).
     kind[idx]=battlemented&&art?.fortStone?2:1;
     // A tower's or a keep's leads and parapet in the look's stone, not the plan's pale fill.
     if(stone){const p=4*idx;pixels[p]=stone[0];pixels[p+1]=stone[1];pixels[p+2]=stone[2];pixels[p+3]=255;}
     // Apply look-specific turf roof colour when the look defines `roof.turf`.
     if(turfFill&&form==='turf'){
      const p=4*idx,shade=.88+.2*(b>=0?.5:-.5);
      pixels[p]=Math.min(255,Math.round(turfFill[0]*shade));
      pixels[p+1]=Math.min(255,Math.round(turfFill[1]*shade));
      pixels[p+2]=Math.min(255,Math.round(turfFill[2]*shade));
      pixels[p+3]=255;
     }
    }
    painted=true;
   }
  }
 }
 if(painted&&art?.tone)toneRoof(chunk,i,box,mpp,pw,ph,kind,pixels,art);
 if(painted&&SPIRED.has(role)&&form!=='flat'&&form!=='ruin')raiseSpire(chunk,i,totalH,box,mpp,pw,ph,lift,eaves,kind,art,pixels);
 return painted;
}

/* Every house's roof a shade of its own: a little lighter or darker, warmer or cooler,
   as tiles of one kiln differ from the next, chosen by the house's serial so it keeps
   its shade in every picture. Only the roof's own pixels (kind 1) change, once. */
function toneRoof(chunk,i,box,mpp,pw,ph,kind,pixels,art){
 const t=chunk.buildings,[ox,oy]=chunk.origin,a=t.offsets[i],b=t.offsets[i+1];
 if(b<=a)return;
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(let v=a;v<b;v++){const x=t.coords[2*v]+ox,y=t.coords[2*v+1]+oy;if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y;}
 const c0=Math.max(0,Math.floor((x0-box[0])/mpp)),c1=Math.min(pw-1,Math.ceil((x1-box[0])/mpp));
 const r0=Math.max(0,Math.floor((y0-box[1])/mpp)),r1=Math.min(ph-1,Math.ceil((y1-box[1])/mpp));
 const hash=hash32(t.serial[i],0x7e1e,11)>>>0;
 // One roof in seven is weathered darker: old tiles, moss and soot.
 const light=(1+ROOF_TONE*(((hash&255)/255)*2-1))*(((hash>>>16)&255)<37?.86:1),warm=ROOF_WARMTH*((((hash>>>8)&255)/255)*2-1);
 const fr=light*(1+warm),fg=light,fb=light*(1-warm*1.4);
 const toned=art.toned;
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
  const idx=r*pw+c;
  if(kind[idx]!==1||toned[idx])continue;
  toned[idx]=1;
  const p=4*idx;
  pixels[p]=Math.min(255,pixels[p]*fr);pixels[p+1]=Math.min(255,pixels[p+1]*fg);pixels[p+2]=Math.min(255,pixels[p+2]*fb);
 }
}

/* A church's, a cathedral's, an abbey's or a temple's tower at the far end of its nave
   from the crossing's dome, standing well above every roof of the town and capped by a
   spire in the look's lead or slate, so the town's landmarks read from afar. */
const SPIRED=new Set(['church','cathedral','abbey','temple']);
function raiseSpire(chunk,i,totalH,box,mpp,pw,ph,lift,eaves,kind,art,pixels){
 const t=chunk.buildings,[ox,oy]=chunk.origin,angle=t.angle[i];
 const u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
 let best=null;
 for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++){
  const rw=t.ranges[4*r+2],rd=t.ranges[4*r+3];
  if(!best||rw*rd>best.area)best={area:rw*rd,cx:t.ranges[4*r]+ox,cy:t.ranges[4*r+1]+oy,rw,rd};
 }
 if(!best)return;
 const longU=best.rw>=best.rd,along=longU?u:v,across=longU?v:u;
 const L=Math.max(best.rw,best.rd)/2,S=Math.min(best.rw,best.rd)/2;
 if(L<2||S<1.5)return;
 const half=Math.max(1.6,Math.min(S*.8,6.5,L*.45));
 const at=[best.cx-along[0]*(L-half),best.cy-along[1]*(L-half)];
 const towerTop=totalH*1.3+2.5,spire=Math.min(36,Math.max(half*3.4,totalH*.85));
 const code10=m=>Math.max(1,Math.min(65535,Math.round(m/LIFT_SCALE)));
 const topCode=code10(towerTop),reach=half*Math.SQRT2+mpp;
 const c0=Math.max(0,Math.floor((at[0]-reach-box[0])/mpp)),c1=Math.min(pw-1,Math.ceil((at[0]+reach-box[0])/mpp));
 const r0=Math.max(0,Math.floor((at[1]-reach-box[1])/mpp)),r1=Math.min(ph-1,Math.ceil((at[1]+reach-box[1])/mpp));
 const lead=art?.spire;
 for(let row=r0;row<=r1;row++){
  const dy=box[1]+(row+.5)*mpp-at[1];
  for(let col=c0;col<=c1;col++){
   const dx=box[0]+(col+.5)*mpp-at[0];
   const a=Math.abs(dx*along[0]+dy*along[1]),b=Math.abs(dx*across[0]+dy*across[1]);
   const edge=Math.max(a,b);
   if(edge>half)continue;
   const idx=row*pw+col,hc=code10(towerTop+spire*Math.max(0,1-edge/half));
   if(hc<=lift[idx])continue;
   lift[idx]=hc;eaves[idx]=topCode;kind[idx]=1;
   if(lead){
    const p=4*idx;
    pixels[p]=lead[0];pixels[p+1]=lead[1];pixels[p+2]=lead[2];pixels[p+3]=255;
   }
  }
 }
}

/* A stadium the author placed (the plan's squares of kind 'stadium'): its arena floor
   left as drawn, tiers of seats rising round it and an arcaded outer wall (kind 4). */
const STADIUM_FLOOR=.74,STADIUM_WALL=.93,STADIUM_TIERS=4,STADIUM_SEAT_M=3.2,STADIUM_WALL_M=17;
function raiseStadiums(header,box,mpp,pw,ph,lift,eaves,kind,pixels,art){
 const squares=(header?.plan?.squares||[]).filter(q=>q.kind==='stadium'&&Array.isArray(q.ring)&&q.ring.length>=3&&Array.isArray(q.point));
 if(!squares.length)return;
 const code10=m=>Math.max(1,Math.min(65535,Math.round(m/LIFT_SCALE)));
 for(const square of squares){
  const ring=square.ring,[cx,cy]=square.point;
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of ring){if(p[0]<x0)x0=p[0];if(p[0]>x1)x1=p[0];if(p[1]<y0)y0=p[1];if(p[1]>y1)y1=p[1];}
  if(x0>box[2]||x1<box[0]||y0>box[3]||y1<box[1])continue;
  const c0=Math.max(0,Math.floor((x0-box[0])/mpp)),c1=Math.min(pw-1,Math.ceil((x1-box[0])/mpp));
  const r0=Math.max(0,Math.floor((y0-box[1])/mpp)),r1=Math.min(ph-1,Math.ceil((y1-box[1])/mpp));
  // The ring's reach from its centre by bearing, in 180 steps, so each pixel's share of
  // the way out is one lookup.
  const STEPS=180,reach=new Float32Array(STEPS);
  for(let k=0;k<STEPS;k++){
   const a=2*Math.PI*k/STEPS,dx=Math.cos(a),dy=Math.sin(a);
   let far=0;
   for(let j=0,m=ring.length-1;j<ring.length;m=j++){
    const ax=ring[m][0]-cx,ay=ring[m][1]-cy,bx=ring[j][0]-cx,by=ring[j][1]-cy;
    const ex=bx-ax,ey=by-ay,den=dx*ey-dy*ex;
    if(Math.abs(den)<1e-9)continue;
    const tt=(ax*ey-ay*ex)/den,ss=(ax*dy-ay*dx)/den;
    if(tt>0&&ss>=0&&ss<=1&&tt>far)far=tt;
   }
   reach[k]=far;
  }
  const seat=art.stone,step=art.stoneDark;
  for(let row=r0;row<=r1;row++){
   const dy=box[1]+(row+.5)*mpp-cy;
   for(let col=c0;col<=c1;col++){
    const dx=box[0]+(col+.5)*mpp-cx;
    let a=Math.atan2(dy,dx);if(a<0)a+=2*Math.PI;
    const R=reach[Math.round(a/(2*Math.PI)*STEPS)%STEPS];
    if(!(R>0))continue;
    const share=Math.hypot(dx,dy)/R;
    if(share>1||share<STADIUM_FLOOR)continue;
    const idx=row*pw+col,p=4*idx;
    if(share>=STADIUM_WALL){
     const hc=code10(STADIUM_WALL_M);
     if(hc>lift[idx]){lift[idx]=eaves[idx]=hc;kind[idx]=4;}
     if(seat){pixels[p]=seat[0];pixels[p+1]=seat[1];pixels[p+2]=seat[2];pixels[p+3]=255;}
     continue;
    }
    // Tiers: each a step up from the arena floor to the wall's top.
    const f=(share-STADIUM_FLOOR)/(STADIUM_WALL-STADIUM_FLOOR),tier=Math.min(STADIUM_TIERS-1,Math.floor(f*STADIUM_TIERS));
    const h=STADIUM_SEAT_M+(STADIUM_WALL_M-STADIUM_SEAT_M-1.5)*(tier+f*STADIUM_TIERS-tier)/STADIUM_TIERS;
    const hc=code10(h);
    if(hc>lift[idx]){lift[idx]=hc;eaves[idx]=code10(STADIUM_SEAT_M);kind[idx]=1;}
    if(seat){
     // Rows of seats: a darker riser every metre and a half, darker still at each tier.
     const metres=f*(STADIUM_WALL-STADIUM_FLOOR)*R,rowEdge=(metres%1.5)<Math.max(.35,mpp*.5);
     const c=rowEdge||(f*STADIUM_TIERS%1)<.06?step:seat;
     pixels[p]=c[0];pixels[p+1]=c[1];pixels[p+2]=c[2];pixels[p+3]=255;
    }
   }
  }
 }
}

/* Trees standing up: each crown of the plan's trees, orchards and avenues raised as a
   rounded canopy (kind 3) over the ground it shades; never over a building or a wall. */
const TREE_MIN_M=3,TREE_MAX_M=15;
function raiseTrees(ops,box,mpp,pw,ph,lift,eaves,kind,skip=null,wet=null){
 const code10=m=>Math.max(1,Math.min(65535,Math.round(m/LIFT_SCALE)));
 for(const op of ops){
  if(op.kind!=='circles'||op.alpha!=null||(op.layer!==LAYERS.trees&&op.layer!==LAYERS.fields))continue;
  const pts=op.source?.points;
  if(!pts?.length)continue;
  const [ox,oy]=op.source.origin||[0,0];
  for(let k=0;k+2<pts.length;k+=3){
   if(skip&&!op.source.origin&&skip.has(pts[k]*65536+pts[k+1]))continue;
   const x=pts[k]+ox,y=pts[k+1]+oy,r=Math.max(pts[k+2],.55*mpp);
   if(!(r>0)||x+r<box[0]||x-r>box[2]||y+r<box[1]||y-r>box[3])continue;
   const H=Math.min(TREE_MAX_M,Math.max(TREE_MIN_M,1.6+2.2*pts[k+2]));
   const c0=Math.max(0,Math.floor((x-r-box[0])/mpp)),c1=Math.min(pw-1,Math.floor((x+r-box[0])/mpp));
   const r0=Math.max(0,Math.floor((y-r-box[1])/mpp)),r1=Math.min(ph-1,Math.floor((y+r-box[1])/mpp));
   for(let row=r0;row<=r1;row++){
    const dy=(box[1]+(row+.5)*mpp-y)/r;
    for(let col=c0;col<=c1;col++){
     const dx=(box[0]+(col+.5)*mpp-x)/r,d2=dx*dx+dy*dy;
     if(d2>1)continue;
     const idx=row*pw+col,what=kind[idx];
     if(what===1||what===2||what===4||wet&&wet[idx])continue;
     const hc=code10(H*(.5+.5*Math.sqrt(1-d2)));
     if(hc>lift[idx]){lift[idx]=eaves[idx]=hc;kind[idx]=3;}
    }
   }
  }
 }
}

/**
 * One part of the isometric/tilted view's sheet, in a tile worker: the plan drawn in
 * the city's look and its decimetre height fields. job: {area (frame metres), width,
 * height (the sheet's pixels), style, part: [x, y, w, h], labels, planShadows (the plan's
 * flat shadows, for a viewer that lays the sheet flat under its own models)}.
 * Returns {pixels (RGBA), ground (Float32 metres), lift (Uint16, decimetres above the
 * ground), eaves (Uint16, decimetres to wall top), kind (Uint8: 0 ground, 1 building,
 * 2 wall), liftScale}, every typed array transferable.
 */
export function sheetPart(view,{area,width,style='plan',part,labels=false,planShadows=false}){
 const [px,py,pw,ph]=part,mpp=(area[2]-area[0])/width;
 const box=[area[0]+px*mpp,area[1]+py*mpp,area[0]+(px+pw)*mpp,area[1]+(py+ph)*mpp];
 // A raised picture casts its shadows itself (projectCity), so the plan's flat shadows,
 // drawn beside each footprint as seen from straight above, are never drawn under it:
 // they stood detached from the walls that cast them.
 const planView=planShadows?view:{...view,light:{...(view.light||{}),shadows:false}};
 const look=styleFor(style),diorama=look.family!=='flat';
 // A raised block shows the land's shape itself: the plan's hill shading, contours and
 // hachures are left off it (they drew a hill's slope as marks across its face).
 const {ops,lod}=opsForBox(planView,box,mpp,style,{labels,labelMpp:mpp,relief:!diorama});
 const afar=lod==='overview'||lod==='blocks';
 if(afar)ops.push(...roofsAt(planView,box,style));
 let drawn=afar?ops.filter(op=>!(op.layer===LAYERS.buildings&&op.source?.cls==='buildings'&&!op.detail)):ops;
 if(diorama){
  drawn=drawn.filter(op=>!(op.layer===LAYERS.relief||(op.layer===LAYERS.contours&&op.legend!=='cliffs')
   ||(op.layer===LAYERS.fields&&op.kind==='lines'&&op.source?.segments)));
  if(!look.night)drawn=softTracks(drawn,look);
 }
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.fillStyle=look.paper;
 ctx.fillRect(0,0,pw,ph);
 drawOps(ctx,drawn,{box,scale:1/mpp,style});
 const pixels=ctx.getImageData(0,0,pw,ph).data;

 const {ground,wet}=groundPart(view,box,mpp,pw,ph);
 // Water the plan draws that no body of the site holds (a moat, a pond, a canal):
 // marked now, made water once the buildings are known (they are never water).
 const drawnWater=diorama?planWater(look,pixels,wet,pw,ph):null;
 const town=diorama?paintCountry(view,look,box,mpp,pw,ph,pixels,wet):null;

 // Footprint mask + wall rasterization (for blocks/masses, non-range footprints and walls).
 const stand=new OffscreenCanvas(pw,ph),sctx=stand.getContext('2d',{willReadFrequently:true});
 sctx.fillStyle='#000';
 sctx.fillRect(0,0,pw,ph);
 sctx.globalCompositeOperation='lighten';
 sctx.setTransform(1/mpp,0,0,1/mpp,-box[0]/mpp,-box[1]/mpp);
 const code8=m=>Math.max(1,Math.min(255,Math.round(m/LIFT_UNIT)));
 const byHeight=new Map();
 const ring=(chunk,t,i,ox,oy,h)=>{
  let path=byHeight.get(h);
  if(!path)byHeight.set(h,path=new Path2D());
  const a=t.offsets[i],b=t.offsets[i+1];
  path.moveTo(t.coords[2*a]+ox,t.coords[2*a+1]+oy);
  for(let v=a+1;v<b;v++)path.lineTo(t.coords[2*v]+ox,t.coords[2*v+1]+oy);
  path.closePath();
  const hole=t===chunk.buildings?buildingHole(chunk,i):null;
  if(hole){
   path.moveTo(hole[hole.length-1][0],hole[hole.length-1][1]);
   for(let k=hole.length-2;k>=0;k--)path.lineTo(hole[k][0],hole[k][1]);
   path.closePath();
  }
 };
 const masses=mpp>=MASS_MPP,pad=40;
 const detailedBuildings=[];
 for(const d of tileDistricts(view.header,[box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad])){
  const indexed=view.chunks.get(d.id);
  if(!indexed)continue;
  const chunk=indexed.chunk,t=chunk.buildings,[ox,oy]=chunk.origin;
  if(masses){
   const {block,loose}=blockHeights(indexed);
   for(const i of query(indexed,'blocks',box[0],box[1],box[2],box[3]))if(block[i])ring(chunk,chunk.blocks,i,ox,oy,code8(block[i]));
   for(const i of loose)ring(chunk,t,i,ox,oy,code8(buildingHeight(chunk.enums['buildings.kind']?.[t.kind[i]],t.storeys[i],ringArea(t,i),buildingUse(chunk,i))));
   continue;
  }
  const kinds=chunk.enums['buildings.kind']||[];
  for(const i of query(indexed,'buildings',box[0],box[1],box[2],box[3])){
   const use=buildingUse(chunk,i),h=buildingHeight(kinds[t.kind[i]],t.storeys[i],ringArea(t,i),use);
   const form=resolveRoofForm(chunk,i,style,use);
   detailedBuildings.push({chunk,i,form,h});
   if(form!=='ruin'){
    const {eavesH}=roofProfileHeights(h,6,form);
    ring(chunk,t,i,ox,oy,code8(eavesH));
   }
  }
 }
 for(const [h,path] of byHeight){sctx.fillStyle=`rgb(${h},255,0)`;sctx.fill(path);}
 // Town walls, towers, gatehouses and bastions.
 for(const wall of view.cache.walls||[]){
  if(wall.box[0]>box[2]+pad||wall.box[2]<box[0]-pad||wall.box[1]>box[3]+pad||wall.box[3]<box[1]-pad)continue;
  sctx.strokeStyle=`rgb(${code8(WALL_M)},0,255)`;
  sctx.lineWidth=Math.max(wall.width,1.2*mpp);
  sctx.lineJoin='round';
  sctx.beginPath();
  wall.points.forEach((p,k)=>k?sctx.lineTo(p[0],p[1]):sctx.moveTo(p[0],p[1]));
  if(wall.closed)sctx.closePath();
  sctx.stroke();
  const round=(points,radius,metres)=>{
   if(!points?.length)return;
   sctx.fillStyle=`rgb(${code8(metres)},0,255)`;
   sctx.beginPath();
   for(const p of points){sctx.moveTo(p[0]+radius,p[1]);sctx.arc(p[0],p[1],radius,0,2*Math.PI);}
   sctx.fill();
  };
  round(wall.towers,Math.max(wall.width*1.05,mpp),TOWER_M);
  round(wall.gateAt,Math.max(wall.width*1.5,mpp),GATE_M);
 }
 for(const mass of view.cache.masses||[]){
  if(!mass.ring?.length)continue;
  sctx.fillStyle=`rgb(${code8(mass.height_m||WALL_M)},0,255)`;
  sctx.beginPath();
  mass.ring.forEach((p,k)=>k?sctx.lineTo(p[0],p[1]):sctx.moveTo(p[0],p[1]));
  sctx.closePath();
  sctx.fill();
 }
 const raw=sctx.getImageData(0,0,pw,ph).data;
 const lift=new Uint16Array(pw*ph),eaves=new Uint16Array(pw*ph),kind=new Uint8Array(pw*ph);
 const scaleRatio=Math.round(LIFT_UNIT/LIFT_SCALE); // 5 decimetres per half-metre
 for(let i=0;i<pw*ph;i++){
  const g=raw[4*i+1],b=raw[4*i+2];
  const cover=g>127?g:b>127?b:0;
  kind[i]=g>127?1:b>127?2:0;
  const h8=cover?Math.min(255,Math.round(raw[4*i]*255/cover)):0;
  lift[i]=eaves[i]=h8*scaleRatio;
 }
 // Clean anti-aliased eaves edge pixels from the footprint mask.
 for(let r=0;r<ph;r++)for(let c=0;c<pw;c++){
  const i=r*pw+c,cover=Math.max(raw[4*i+1],raw[4*i+2]);
  if(!kind[i]||cover>=250)continue;
  let best=-1;
  for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++){
   const rr=r+dr,cc=c+dc,j=rr*pw+cc;
   if(rr<0||cc<0||rr>=ph||cc>=pw||(!dr&&!dc))continue;
   if(Math.max(raw[4*j+1],raw[4*j+2])>=250&&raw[4*j]>best)best=raw[4*j];
  }
  if(best>=0)lift[i]=eaves[i]=best*scaleRatio;
 }
 // Layer exact 3D pitched roof profiles (gable, hip, turf, dome, cone, parapet, ruin) on top,
 // then the stadiums' tiers and the trees.
 const painted=look.family!=='flat',rgb=c=>parseColour(c).slice(0,3);
 const art={
  turfFill:look.materials?.turf?parseColour(look.materials.turf.base).slice(0,3):null,
  tone:painted,toned:painted?new Uint8Array(pw*ph):null,
  spire:painted?rgb(mix(look.materials?.lead?.base||look.roof,'#5f6873',.45)):rgb(mix(look.paper,look.ink,.45)),
  stone:rgb(mix(look.stone||look.wall,look.paper,.25)),stoneDark:rgb(mix(look.stone||look.wall,look.ink,.22)),
  keepTop:painted?rgb(mix(look.stone||look.wall,look.ink,.3)):null,fortStone:painted,
 };
 for(const b of detailedBuildings){
  rasterizeBuildingRoof(b.chunk,b.i,b.form,b.h,box,mpp,pw,ph,lift,eaves,kind,art,pixels);
 }
 raiseStadiums(view.header,box,mpp,pw,ph,lift,eaves,kind,pixels,art);
 if(drawnWater)for(let i=0;i<pw*ph;i++)if(drawnWater[i]&&!kind[i])wet[i]=1+PLAN_WATER_DM;
 if(diorama){
  battlements(view,look,box,mpp,pw,ph,lift,eaves,kind,pixels,code8(TOWER_M)*scaleRatio);
  const woods=countryTrees(view,look,box,mpp,pw,ph,lift,eaves,kind,pixels,wet,town);
  raiseTrees(drawn,box,mpp,pw,ph,lift,eaves,kind,woods.skip,wet);
  forestFloor(pw,ph,kind,wet,pixels);
 }else raiseTrees(drawn,box,mpp,pw,ph,lift,eaves,kind);
 return {pixels,ground,lift,eaves,kind,wet,liftScale:LIFT_SCALE};
}

/* The plan's own water colour where no site water lies (moats, ponds, canals), within
   PLAN_WATER_NEAR of it: 1 in the returned mask, or null where there is none. They are
   taken as PLAN_WATER_DM decimetres deep. */
const PLAN_WATER_NEAR=14,PLAN_WATER_DM=6;
function planWater(look,pixels,wet,pw,ph){
 const [r0,g0,b0]=parseColour(look.water).slice(0,3);
 let mask=null;
 for(let i=0;i<pw*ph;i++){
  if(wet[i])continue;
  const p=4*i;
  if(Math.abs(pixels[p]-r0)<=PLAN_WATER_NEAR&&Math.abs(pixels[p+1]-g0)<=PLAN_WATER_NEAR&&Math.abs(pixels[p+2]-b0)<=PLAN_WATER_NEAR){
   (mask||=new Uint8Array(pw*ph))[i]=1;
  }
 }
 return mask;
}

/* ---- The diorama's countryside: painted ground, fields, woods, hedgerows, walls ---- */

/** Open land takes the look's green in soft patches (MEADOW share, MEADOW_PATCH_M across)
    mottled at MOTTLE_M with a fine grain, a little richer in colour than the plan's
    (COUNTRY_SATURATE); a ploughed field's furrows run FURROW_M apart along its own
    angle, each field a tone of its own (FIELD_TONE). */
const MEADOW=.55,MEADOW_PATCH_M=60,MOTTLE_M=12,GRAIN=.03,COUNTRY_SATURATE=1.32,TOWN_SATURATE=1.08;
const FURROW_M=7,FURROW=.065,FIELD_TONE=.08;
const FURROWED=new Set(['strips','enclosure','terrace','allotments','vineyard']);

/* The country's tracks with a soft verge of beaten earth either side and their dark
   casing faint, so a road reads as a worn path across the fields, not a drawn line. */
function softTracks(ops,look){
 const tracks=new Set(ops.filter(op=>op.legend==='roads'&&op.layer===LAYERS.streets).map(op=>op.source));
 if(!tracks.size)return ops;
 const verge=mix(look.track||look.road,look.countryside||look.land,.45),out=[];
 for(const op of ops){
  if(op.layer===LAYERS.streetCasing&&tracks.has(op.source)&&op.kind==='lines'){
   out.push({...op,stroke:verge,width:(op.width||5)*2.2,minPx:(op.minPx||2)*1.6,alpha:.34});
   out.push({...op,alpha:(op.alpha??1)*.45});
  }else out.push(op);
 }
 return out;
}

/* The open land, fields and the town's ground as an illustrated model's: meadow in soft
   patches over the bare land, a mottle and a grain over all the country, each field's
   own tone and its furrows, the country's colours a little richer. In place on the
   part's pixels; returns the town's footprint at a quarter of the part's pixels. */
function paintCountry(view,look,box,mpp,pw,ph,pixels,wet){
 const header=view.header,rgb=c=>parseColour(c).slice(0,3),night=!!look.night;
 const land=rgb(look.land),wild=rgb(look.countryside||look.land),green=rgb(mix(look.green||look.land,look.tree||look.land,.22));
 // The town's footprint at a quarter of the sheet's pixels: its edge wants no finer.
 const Q=4,qw=Math.ceil(pw/Q),qh=Math.ceil(ph/Q);
 const town=new OffscreenCanvas(qw,qh),tctx=town.getContext('2d',{willReadFrequently:true});
 tctx.setTransform(1/(mpp*Q),0,0,1/(mpp*Q),-box[0]/(mpp*Q),-box[1]/(mpp*Q));
 tctx.fillStyle='#fff';
 for(const ring of header?.plan?.footprint||[]){
  if(!Array.isArray(ring)||ring.length<3)continue;
  tctx.beginPath();
  ring.forEach((p,j)=>j?tctx.lineTo(p[0],p[1]):tctx.moveTo(p[0],p[1]));
  tctx.closePath();
  tctx.fill();
 }
 const inside=tctx.getImageData(0,0,qw,qh).data;
 const mask={inside,qw,Q};
 // Each field's id in a part-sized buffer: its tone and furrows are its own.
 const country=view.cache?.countryside,plots=[];
 for(const plot of country?.plots||[]){
  const b=plot.box;
  if(!b||b[0]>box[2]||b[2]<box[0]||b[1]>box[3]||b[3]<box[1]||plot.frayed)continue;
  const weight=1-fadeEase(plot.fade||0);
  if(weight<=.05)continue;
  plots.push(plot);
 }
 let ids=null;
 const field=[];
 if(plots.length){
  const fc=new OffscreenCanvas(pw,ph),fctx=fc.getContext('2d',{willReadFrequently:true});
  fctx.setTransform(1/mpp,0,0,1/mpp,-box[0]/mpp,-box[1]/mpp);
  plots.forEach((plot,k)=>{
   const n=k+1;
   fctx.fillStyle=`rgb(${n&255},${n>>8},255)`;
   fctx.beginPath();
   plot.ring.forEach((p,j)=>j?fctx.lineTo(p[0],p[1]):fctx.moveTo(p[0],p[1]));
   fctx.closePath();fctx.fill();
   const h=hash32(Math.round(plot.box[0]),Math.round(plot.box[1]),0xf1e1d);
   const a=plot.angle||0,period=Math.max(FURROW_M,3.2*mpp);
   field.push({
    tone:1+FIELD_TONE*(((h&255)/255)*2-1),warm:.04*((((h>>>8)&255)/255)*2-1),
    furrow:FURROWED.has(plot.kind)?FURROW*(1-fadeEase(plot.fade||0)):0,
    ca:Math.cos(a)/period,sa:Math.sin(a)/period,
    wood:plot.kind==='wood',
   });
  });
  ids=fctx.getImageData(0,0,pw,ph).data;
 }
 // Soft patches and a mottle: value noise on grids laid on the frame, so they run on
 // across parts.
 const seed=(header?.seed>>>0)||0;
 const grid=(cellM,salt)=>{
  const cell=cellM/mpp,ox=box[0]/mpp,oy=box[1]/mpp;
  const gx0=Math.floor(ox/cell),gy0=Math.floor(oy/cell),gw=Math.ceil((ox+pw)/cell)-gx0+2,gh=Math.ceil((oy+ph)/cell)-gy0+2;
  const g=new Float32Array(gw*gh);
  for(let b=0;b<gh;b++)for(let a=0;a<gw;a++)g[b*gw+a]=(hash32(seed^salt,gx0+a,gy0+b)&1023)/1023;
  return (x,y)=>{
   const fx0=(x+ox)/cell-gx0,fy0=(y+oy)/cell-gy0,ix=fx0|0,iy=fy0|0,fx=fx0-ix,fy=fy0-iy,j=iy*gw+ix;
   const sx=fx*fx*(3-2*fx),sy=fy*fy*(3-2*fy);
   return (g[j]*(1-sx)+g[j+1]*sx)*(1-sy)+(g[j+gw]*(1-sx)+g[j+gw+1]*sx)*sy;
  };
 };
 const patches=grid(MEADOW_PATCH_M,0),mottle=grid(MOTTLE_M,0x5eed);
 const sat=night?1:COUNTRY_SATURATE,grain=night?GRAIN*.5:GRAIN;
 const wx0=box[0],wy0=box[1];
 for(let r=0;r<ph;r++){
  // The noises are metres across: read every fourth pixel (every other for the mottle).
  let n=0,nAt=-9,m=0,mAt=-9;
  const wy=wy0+(r+.5)*mpp,qrow=(r>>2)*qw;
  for(let c=0;c<pw;c++){
   const i=r*pw+c,p=4*i;
   if(wet[i])continue;
   let R=pixels[p],G=pixels[p+1],B=pixels[p+2];
   const inTown=inside[4*(qrow+(c>>2))+3]>8;
   if(inTown){
    // The town's own ground a touch richer, so its yards and streets are not grey.
    const L=.3*R+.59*G+.11*B;
    pixels[p]=L+(R-L)*TOWN_SATURATE;pixels[p+1]=L+(G-L)*TOWN_SATURATE;pixels[p+2]=L+(B-L)*TOWN_SATURATE;
    continue;
   }
   if(c-nAt>=4){n=patches(c,r);nAt=c;}
   if(c-mAt>=2){m=mottle(c,r);mAt=c;}
   // Meadow over the bare land.
   const near=Math.min(Math.max(Math.abs(R-land[0]),Math.abs(G-land[1]),Math.abs(B-land[2])),
    Math.max(Math.abs(R-wild[0]),Math.abs(G-wild[1]),Math.abs(B-wild[2])));
   if(near<=22&&!night){
    const f=MEADOW*(.7+.6*n)*(1-near/22);
    R+=(green[0]-R)*f;G+=(green[1]-G)*f;B+=(green[2]-B)*f;
   }
   let shade=.95+.1*n+.08*(m-.5)+grain*((((c*73856093)^(r*19349663)^seed)>>>0&255)/255-.5)*2;
   let fr=1,fb=1;
   if(ids&&ids[p+3]>=128){
    const k=ids[p]+256*ids[p+1]-1,f=field[k];
    if(f){
     shade*=f.tone;fr=1+f.warm;fb=1-f.warm;
     if(f.furrow){
      // A triangle wave across the furrows: a cheap, soft ridge and trough.
      const wx=wx0+(c+.5)*mpp,ph0=wx*f.ca+wy*f.sa,t=ph0-Math.floor(ph0);
      shade*=1+f.furrow*(Math.abs(t-.5)*4-1);
     }else if(f.wood)shade*=.86;
    }
   }
   R*=shade*fr;G*=shade;B*=shade*fb;
   const L=.3*R+.59*G+.11*B;
   pixels[p]=L+(R-L)*sat;pixels[p+1]=L+(G-L)*sat;pixels[p+2]=L+(B-L)*sat;
  }
 }
 return mask;
}

/* The country's woods and hedgerows standing up as crowns, each its own: woods packed
   in clusters of crowns of many sizes, heights and greens, jostled off the plan's rows;
   hedgerows as broken lines of trees along the fields' edges. Orchards, olives and palms
   keep their rows (raiseTrees). Returns {skip}: the plan's wood trees, raised here. */
const WOOD_SPREAD=1.25,HEDGE_STEP_M=6.5,HEDGE_SHARE=.5;
function countryTrees(view,look,box,mpp,pw,ph,lift,eaves,kind,pixels,wet,town){
 const skip=new Set(),country=view.cache?.countryside;
 if(!country)return {skip};
 const rgb=c=>parseColour(c).slice(0,3),tree=look.tree||look.green,dark=look.treeDark||tree;
 const palette=[rgb(tree),rgb(mix(tree,dark,.3)),rgb(mix(tree,dark,.55)),rgb(mix(tree,'#9fb04e',.25)),rgb(mix(tree,'#5f7a3a',.35)),rgb(mix(tree,dark,.15))];
 const hedgeCol=[rgb(mix(tree,dark,.4)),rgb(mix(tree,dark,.6)),rgb(mix(tree,'#7a8f45',.3))];
 const sun=(Number.isFinite(view.light?.sun)?view.light.sun:LIGHT_FROM)*Math.PI/180,tx=Math.sin(sun),ty=-Math.cos(sun);
 const code10=m=>Math.max(1,Math.min(65535,Math.round(m/LIFT_SCALE)));
 const inTown=(x,y)=>{
  if(!town)return false;
  const c=Math.floor((x-box[0])/mpp)>>2,r=Math.floor((y-box[1])/mpp)>>2;
  return c>=0&&r>=0&&c<town.qw&&town.inside[4*(r*town.qw+c)+3]>8;
 };
 const crown=(x,y,R,H,tint)=>{
  if(x+R<box[0]||x-R>box[2]||y+R<box[1]||y-R>box[3])return;
  R=Math.max(R,.55*mpp);
  const c0=Math.max(0,Math.floor((x-R-box[0])/mpp)),c1=Math.min(pw-1,Math.floor((x+R-box[0])/mpp));
  const r0=Math.max(0,Math.floor((y-R-box[1])/mpp)),r1=Math.min(ph-1,Math.floor((y+R-box[1])/mpp));
  for(let row=r0;row<=r1;row++){
   const dy=(box[1]+(row+.5)*mpp-y)/R;
   for(let col=c0;col<=c1;col++){
    const dx=(box[0]+(col+.5)*mpp-x)/R,d2=dx*dx+dy*dy;
    if(d2>1)continue;
    const idx=row*pw+col,what=kind[idx];
    if(what===1||what===2||what===4||wet[idx])continue;
    const dome=Math.sqrt(1-d2),hc=code10(H*(.5+.5*dome));
    if(hc<=lift[idx])continue;
    lift[idx]=eaves[idx]=hc;kind[idx]=3;
    // Lit on the side turned to the sun, darker toward its rim.
    const s=(.88+.14*dome)*(1+.16*(dx*tx+dy*ty)),p=4*idx;
    pixels[p]=Math.min(255,tint[0]*s);pixels[p+1]=Math.min(255,tint[1]*s);pixels[p+2]=Math.min(255,tint[2]*s);pixels[p+3]=255;
   }
  }
 };
 const pad=12;
 // An orchard's, an olive grove's or a palm grove's trees stand in their rows, low and
 // round, each a shade of the grove's own colour.
 const groves={orchard:rgb(look.blossom||tree),olive:rgb(mix(tree,'#b4b49a',.35)),palm:rgb(mix(tree,dark,.45))};
 for(const t of country.trees||[]){
  const b=t.box;
  if(b&&(b[0]>box[2]+pad||b[2]<box[0]-pad||b[1]>box[3]+pad||b[3]<box[1]-pad))continue;
  const pts=t.points;
  if(t.kind){
   const base=groves[t.kind]||groves.orchard;
   for(let k=0;k+2<pts.length;k+=3){
    const x0=pts[k],y0=pts[k+1],r0=pts[k+2];
    skip.add(x0*65536+y0);
    if(x0+r0*2<box[0]||x0-r0*2>box[2]||y0+r0*2<box[1]||y0-r0*2>box[3])continue;
    const h=hash32(Math.round(x0*8),Math.round(y0*8),0x0c4a),v=.92+.16*((h&255)/255);
    crown(x0,y0,r0*1.15,(t.kind==='palm'?5:2.6)+1.2*r0,[base[0]*v,base[1]*v,base[2]*v]);
   }
   continue;
  }
  for(let k=0;k+2<pts.length;k+=3){
   const x0=pts[k],y0=pts[k+1],r0=pts[k+2];
   skip.add(x0*65536+y0);
   if(x0+r0*2<box[0]||x0-r0*2>box[2]||y0+r0*2<box[1]||y0-r0*2>box[3])continue;
   const h=hash32(Math.round(x0*8),Math.round(y0*8),0x7ee5);
   const u=(h&1023)/1023,v=((h>>>10)&1023)/1023,w=((h>>>20)&1023)/1023;
   const x=x0+(u-.5)*r0*.8,y=y0+(v-.5)*r0*.8,R=r0*WOOD_SPREAD*(.8+.45*w);
   crown(x,y,R,Math.min(TREE_MAX_M+3,Math.max(5,(4.5+2.3*r0)*(.75+.5*u))),palette[h%palette.length]);
   // A second, smaller crown in the gap beside it: the canopy closes.
   if(v<.55){
    const a=w*2*Math.PI,d=r0*1.05;
    crown(x0+Math.cos(a)*d,y0+Math.sin(a)*d,R*.72,Math.max(4,(3.5+2*r0)*(.7+.5*v)),palette[(h>>>7)%palette.length]);
   }
  }
 }
 // Hedgerows: broken lines of trees along half the fields' edges.
 const farming=view.header?farmingFor(view.header):'temperate';
 if(farming!=='steppe'&&farming!=='tundra'){
  for(const parcel of country.parcels||[]){
   const b=parcel.box;
   if(!b||b[0]>box[2]+pad||b[2]<box[0]-pad||b[1]>box[3]+pad||b[3]<box[1]-pad||parcel.fade>=FADED)continue;
   const ring=parcel.ring;
   for(let j=0;j<ring.length;j++){
    const a=ring[j],z=ring[(j+1)%ring.length],len=Math.hypot(z[0]-a[0],z[1]-a[1]);
    if(len<HEDGE_STEP_M)continue;
    const mx=Math.round((a[0]+z[0])/2),my=Math.round((a[1]+z[1])/2),h0=hash32(mx,my,0x4ed6e);
    if((h0&1023)/1023>=HEDGE_SHARE)continue;
    const nx=-(z[1]-a[1])/len,ny=(z[0]-a[0])/len,steps=Math.floor(len/HEDGE_STEP_M);
    for(let q=1;q<steps;q++){
     const f=q/steps,x=a[0]+(z[0]-a[0])*f,y=a[1]+(z[1]-a[1])*f;
     if(x<box[0]-6||x>box[2]+6||y<box[1]-6||y>box[3]+6)continue;
     const h=hash32(Math.round(x*4),Math.round(y*4),0x4ed6f);
     if((h&255)<70||inTown(x,y))continue;
     const off=(((h>>>8)&255)/255-.5)*1.6,R=2.1+1.4*(((h>>>16)&255)/255);
     crown(x+nx*off,y+ny*off,R,4+2.2*R*(.8+.4*(((h>>>24)&255)/255)),hedgeCol[h%hedgeCol.length]);
    }
   }
  }
 }
 return {skip};
}

/* The ground round a tree's foot and between the crowns of a wood in their shade, so a
   wood reads as a mass with a dark floor, not crowns stood on a lawn. */
function forestFloor(pw,ph,kind,wet,pixels){
 for(let r=1;r<ph-1;r++)for(let c=1;c<pw-1;c++){
  const i=r*pw+c;
  if(kind[i]||wet[i])continue;
  const n=(kind[i-1]===3)+(kind[i+1]===3)+(kind[i-pw]===3)+(kind[i+pw]===3);
  if(!n)continue;
  const s=1-.07*n,p=4*i;
  pixels[p]*=s;pixels[p+1]*=s;pixels[p+2]*=s*.97;
 }
}

/* A town wall's or a castle's curtain in warm stone, its wall-walk toothed with merlons
   and each tower's top ringed with them: the wall pixels (kind 2) on the edge of their
   run take a merlon or an embrasure by turns. In place. */
function battlements(view,look,box,mpp,pw,ph,lift,eaves,kind,pixels,towerCode){
 const form=look.forms?.walls,stone=!(form==='palisade'||form==='hedge'||form==='earth'||look.forms?.towers==='timber');
 const sand=parseColour(stone?mix(look.wall,SANDSTONE,.5):look.wall).slice(0,3);
 const top=look.night?sand.map(v=>v*.55):sand;
 const period=Math.max(2,Math.round(2.6/mpp)),merlon=Math.max(1,Math.round(1.1/LIFT_SCALE));
 for(let r=0;r<ph;r++)for(let c=0;c<pw;c++){
  const i=r*pw+c;
  if(kind[i]!==2)continue;
  const p=4*i,v=.93+.1*((((c>>1)*374761393+(r>>1)*668265263)>>>0&255)/255);
  pixels[p]=top[0]*v;pixels[p+1]=top[1]*v;pixels[p+2]=top[2]*v;pixels[p+3]=255;
  if(!stone)continue;
  const edge=c===0||r===0||c===pw-1||r===ph-1||kind[i-1]!==2||kind[i+1]!==2||kind[i-pw]!==2||kind[i+pw]!==2;
  if(edge&&(((c+r)/period|0)&1)){lift[i]+=merlon;}
  // A tower's top: its leads a darker stone inside its parapet.
  else if(!edge&&lift[i]>=towerCode){pixels[p]*=.82;pixels[p+1]*=.82;pixels[p+2]*=.84;}
 }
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

/**
 * The colours the sides of buildings and walls, the cut ground plinth, and cast shadows
 * take in a look: follows flat palettes (blueprint, bw), night palettes, and culture
 * wall forms (e.g. timber palisades) so the isometric/tilted view always matches the city.
 */
export function faceColours(style){
 const s=styleFor(style),rgb=c=>parseColour(c).slice(0,3);
 const flat=s.family==='flat',dark=!!s.night;
 const facade=flat?rgb(mix(s.paper,s.ink,.2))
  :dark?rgb(mix(s.wall,s.paper,.35))
  :rgb(mix(s.paper,s.wall,.45));
 const wallForm=s.forms?.walls;
 const wallCol=wallForm==='palisade'||s.forms?.towers==='timber'?s.timber
  :wallForm==='hedge'?s.hedge
  :wallForm==='earth'?mix(s.land,s.wall,.5)
  :s.wall;
 // Stone walls, towers and keeps in a warm sandstone; timber, hedge and earth keep theirs.
 const wall=flat?rgb(mix(s.paper,s.ink,.38)):wallCol===s.wall?rgb(mix(wallCol,dark?'#8a7350':SANDSTONE,.45)):rgb(wallCol);
 const earth=flat?rgb(mix(s.paper,s.ink,.48)):dark?rgb(mix(s.land,'#080c1a',.55)):rgb(mix(s.land,'#3a2d20',.5));
 const shadowCol=parseColour(s.shadow||s.relief?.shadow||'#1b1a17');
 const shadow=shadowCol.slice(0,3);
 const shadowAlpha=Math.max(.26,Math.min(.52,(shadowCol[3]??.34)*1.25));
 const windowGlow=s.night?.window?rgb(s.night.window):null;
 // The diorama's finish (an illustrated block): water from pale shallows at the shore to
 // its deeps, the block's cut sides in layers of soil and rock, warm sunlit fronts and
 // cool shade, and fine warm outlines. A flat look (blueprint, black and white) keeps its
 // own two colours: its water flat, its outlines its ink, its light without hue.
 const water=rgb(s.water);
 // Turquoise shallows and a deep blue offshore: an illustrated model's sea, in the look's own water.
 const shallow=flat?null:dark?rgb(mix(s.waterLight||s.water,'#2f8a8c',.45)):rgb(mix(s.waterLight||s.water,'#4fc8c0',.68));
 const deep=flat?null:dark?rgb(darker(mix(s.waterDeep||s.water,'#1d4d7a',.4),.25)):rgb(mix(s.waterDeep||s.water,'#1a5288',.74));
 const column=flat?rgb(mix(s.water,s.ink,.25)):dark?rgb(darker(s.waterDeep||s.water,.45)):rgb(mix(s.waterDeep||s.water,'#123a60',.7));
 const strataBase=flat?[mix(s.paper,s.ink,.42),mix(s.paper,s.ink,.5),mix(s.paper,s.ink,.46),mix(s.paper,s.ink,.56)]
  :[mix(s.land,'#8a6a46',.62),mix(s.land,'#6f5238',.7),mix(s.land,'#9a7f5c',.6),mix(s.land,'#5c4532',.74),mix(s.land,'#7d6650',.66)];
 const strata=strataBase.map(c=>rgb(dark?darker(c,.45):c));
 const soil=rgb(flat?mix(s.paper,s.ink,.6):dark?darker(mix(s.land,'#3b2a1c',.75),.45):mix(s.land,'#4a3524',.78));
 const outline=flat?rgb(s.ink):dark?[10,12,22]:[78,54,36];
 const warmCool=!flat;
 const shadowTint=flat?shadow:dark?shadow:shadow.map((v,k)=>Math.round(v*.55+[46,58,98][k]*.45));
 return {facade,wall,earth,shadow:shadowTint,shadowAlpha,windowGlow,water,shallow,deep,column,strata,soil,outline,
  outlineAlpha:flat?.6:dark?.5:.42,warmCool,dark};
}

/**
 * Single-pass slanted-wavefront 3D shadow height buffer in O(W * H): for every pixel of
 * the sheet, returns the height (in metres above `low`) of the tallest sun-blocking ray
 * arriving from the sun direction (`sunAzimuth`, `sunAltDeg`). A surface point below
 * `shadowH[i]` lies in cast shadow.
 */
export function castShadowField(ground,lift,w,h,mpp,low,relief,raise,liftUnit,sunAzimuth,sunAltDeg){
 const shadowH=new Float32Array(w*h);
 shadowH.fill(-1e9);
 if(!Number.isFinite(sunAzimuth)||!Number.isFinite(sunAltDeg)||sunAltDeg<=1||sunAltDeg>=89)return shadowH;
 const az=sunAzimuth*Math.PI/180;
 // Direction light travels across the plan (away from sun: x east, y south).
 const lx=-Math.sin(az),ly=Math.cos(az);
 const ax=Math.abs(lx),ay=Math.abs(ly);
 if(ax<1e-6&&ay<1e-6)return shadowH;
 const slope=Math.tan(sunAltDeg*Math.PI/180);
 const horizon=new Float32Array(w*h);
 horizon.fill(-1e9);
 const sx=lx>=0?1:-1,sy=ly>=0?1:-1;
 if(ax>=ay){
  const t=ay/ax,drop=(mpp/ax)*slope;
  const cStart=sx>0?0:w-1,cEnd=sx>0?w:-1;
  const rStart=sy>0?0:h-1,rEnd=sy>0?h:-1;
  for(let c=cStart;c!==cEnd;c+=sx){
   const pc=c-sx,hasPrevC=pc>=0&&pc<w;
   for(let r=rStart;r!==rEnd;r+=sy){
    const idx=r*w+c;
    let inc=-1e9;
    if(hasPrevC){
     const pr=r-sy,h0=horizon[r*w+pc];
     const h1=pr>=0&&pr<h?horizon[pr*w+pc]:h0;
     inc=(1-t)*h0+t*h1-drop;
    }
    const H=(ground[idx]-low)*relief+lift[idx]*liftUnit*raise;
    shadowH[idx]=inc;
    horizon[idx]=H>inc?H:inc;
   }
  }
 }else{
  const t=ax/ay,drop=(mpp/ay)*slope;
  const rStart=sy>0?0:h-1,rEnd=sy>0?h:-1;
  const cStart=sx>0?0:w-1,cEnd=sx>0?w:-1;
  for(let r=rStart;r!==rEnd;r+=sy){
   const pr=r-sy,hasPrevR=pr>=0&&pr<h;
   for(let c=cStart;c!==cEnd;c+=sx){
    const idx=r*w+c;
    let inc=-1e9;
    if(hasPrevR){
     const pc=c-sx,h0=horizon[pr*w+c];
     const h1=pc>=0&&pc<w?horizon[pr*w+pc]:h0;
     inc=(1-t)*h0+t*h1-drop;
    }
    const H=(ground[idx]-low)*relief+lift[idx]*liftUnit*raise;
    shadowH[idx]=inc;
    horizon[idx]=H>inc?H:inc;
   }
  }
 }
 return shadowH;
}

/** How far out from the shore water goes from its shallows to its deeps (metres, the
    e-folding distance), and the distances its soft depth lines are drawn at. */
const WATER_FALL_M=300,DEPTH_LINES_M=[18,55,120,220,360,540];
/** How deep the water shown on the cut side gets far out from its shore (metres). */
const SEA_SHELF_M=12,WATER_RELIEF=2.5,WATER_SINK_M=.5;
/** How strongly the ground's own slopes are lit or shaded by the sun (hill shading). */
const HILL_SHADE=1.15;
/** Valleys and hollows shaded as the sky reaches them less (ambient occlusion): the
    ground's depth below its neighbourhood's mean within AO_RADIUS_M, AO_DEPTH_M of it
    (raised by the relief) to the full AO_SHADE; a crest a little lighter (AO_CREST). */
const AO_RADIUS_M=70,AO_DEPTH_M=30,AO_SHADE=.3,AO_CREST=.06;
/** The block's cut side: its turf lip and topsoil (sub-rows), then bands of rock. */
const LIP_ROWS=1.5,SOIL_SHARE=.16,STRATA_BANDS=5;
/** A sample this many sub-rows below the drawn ceiling (by its own pixel's ground) is
    hidden whatever its neighbours' ground, and is skipped before interpolating it. */
const OCCLUDED_ROWS=3;
/** How deep the block is cut below its lowest ground, as a share of the picture's rows. */
const BLOCK_SHARE=.075;
/** Warm sunlit fronts and cool shaded ones: red, green and blue factors at full turn. */
const WARM=[1.1,1.02,.86],COOL=[.88,.95,1.1],WARMTH=2.4;
/** Windows on a front from a storey this many sub-rows tall (a band per floor), single
    panes from WINDOW_PANES picture rows a storey; how dark each is. */
const WINDOW_ROWS=3,WINDOW_PANES=3,WINDOW_BAND=.9,WINDOW_PANE=.66;

/* The water's finish, worked out once a sheet: each water pixel's distance from its shore
   (two chamfer passes), its colour from the pale shallows to the deeps keeping the plan's
   own ripples and anything drawn on the water (bridges, boats, jetties), and soft depth
   lines. In place on the sheet's pixels; returns the deepest water in metres. */
function finishWater(sheet){
 if(sheet._water)return sheet._water;
 const {width:w,height:h,mpp,pixels,wet,faces}=sheet;
 const result={deepest:0,edge:new Map(),sunk:null};
 sheet._water=result;
 if(!wet)return result;
 let any=false;
 for(let i=0;i<w*h;i++)if(wet[i]){any=true;break;}
 if(!any)return result;
 // How far each pixel is set down below its ground: water fully, the dry pixel beside it
 // by half, so the bank is a bevel and not a step stair-cased along the pixels.
 const sunk=result.sunk=new Uint8Array(w*h);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const i=y*w+x;
  sunk[i]=wet[i]?2:(x>0&&wet[i-1])||(x<w-1&&wet[i+1])||(y>0&&wet[i-w])||(y<h-1&&wet[i+w])?1:0;
 }
 // Only water at the block's edge shows its depth on the cut side: its own depth, or
 // deeper the farther out from its shore it lies (the ground under the sea is not
 // modelled, so the shelf is), in metres by pixel.
 const perimeter=[];
 for(let x=0;x<w;x++){perimeter.push(x,(h-1)*w+x);}
 for(let y=1;y<h-1;y++){perimeter.push(y*w,y*w+w-1);}
 const keep=(i,d)=>{result.edge.set(i,d);if(d>result.deepest)result.deepest=d;};
 if(!faces?.shallow||!faces?.deep){for(const i of perimeter)if(wet[i])keep(i,(wet[i]-1)/10);return result;}
 // Distance from the shore in pixels, worked out on a grid of a quarter of the sheet's
 // pixels each way (two chamfer passes) and read back bilinear: the shallows and their
 // lines want no finer. A quarter cell is water only when all its pixels are.
 const G=4,hw=Math.ceil(w/G),hh=Math.ceil(h/G),BIG=1e9,half=new Float32Array(hw*hh).fill(BIG);
 for(let y=0;y<h;y++){const row=(y/G|0)*hw;for(let x=0;x<w;x++)if(!wet[y*w+x])half[row+(x/G|0)]=0;}
 const D=Math.SQRT2;
 for(let y=0;y<hh;y++)for(let x=0;x<hw;x++){
  const i=y*hw+x;if(!half[i])continue;
  let v=half[i];
  if(x>0&&half[i-1]+1<v)v=half[i-1]+1;
  if(y>0){const j=i-hw;if(half[j]+1<v)v=half[j]+1;if(x>0&&half[j-1]+D<v)v=half[j-1]+D;if(x<hw-1&&half[j+1]+D<v)v=half[j+1]+D;}
  half[i]=v;
 }
 for(let y=hh-1;y>=0;y--)for(let x=hw-1;x>=0;x--){
  const i=y*hw+x;if(!half[i])continue;
  let v=half[i];
  if(x<hw-1&&half[i+1]+1<v)v=half[i+1]+1;
  if(y<hh-1){const j=i+hw;if(half[j]+1<v)v=half[j]+1;if(x<hw-1&&half[j+1]+D<v)v=half[j+1]+D;if(x>0&&half[j-1]+D<v)v=half[j-1]+D;}
  half[i]=v;
 }
 for(const i of perimeter){
  if(!wet[i])continue;
  const x=i%w,y=(i/w)|0,cell=Math.min(hh-1,(y/G)|0)*hw+Math.min(hw-1,(x/G)|0);
  const out=Math.max(0,G*half[cell]-G/2)*mpp;
  keep(i,Math.max((wet[i]-1)/10,SEA_SHELF_M*(1-Math.exp(-out/WATER_FALL_M))));
 }
 const base=faces.water,shallow=faces.shallow,deep=faces.deep;
 const baseLuma=Math.max(1,.3*base[0]+.59*base[1]+.11*base[2]);
 const lineHalf=Math.max(.55*mpp,1.2),dark=!!faces.dark;
 // Tables, so a pixel costs lookups: the share of the way to the deeps by distance out
 // (quarter metres) and by depth (decimetres), the curve on their sum, and the lines.
 const STEP=4,far=Math.ceil(DEPTH_LINES_M[DEPTH_LINES_M.length-1]+lineHalf+1)*STEP,reachN=Math.max(far,Math.ceil(WATER_FALL_M*6*STEP));
 const byReach=new Float32Array(reachN),lineAt=new Float32Array(far);
 for(let m=0;m<reachN;m++)byReach[m]=.78*(1-Math.exp(-(m/STEP)/WATER_FALL_M));
 for(let m=0;m<far;m++){
  for(const line of DEPTH_LINES_M){const gap=Math.abs(m/STEP-line);if(gap<lineHalf){lineAt[m]=(dark?.12:.3)*(1-gap/lineHalf);break;}}
 }
 const byDepth=new Float32Array(4096);
 for(let d=0;d<4096;d++)byDepth[d]=.42*(1-Math.exp(-(d/10)/5));
 const curve=new Float32Array(257);
 for(let j=0;j<=256;j++)curve[j]=Math.pow(j/256,.8);
 const lip=dark?.14:.5,foam=dark?.06:.2;
 for(let y=0;y<h;y++){
  // A full pixel's distance: the quarter grid's, bilinear, in full pixels.
  const fy=Math.max(0,Math.min(hh-1.001,(y+.5)/G-.5)),iy=fy|0,v=fy-iy,row=iy*hw,next=iy+1<hh?row+hw:row;
  for(let x=0;x<w;x++){
  const i=y*w+x;
  if(!wet[i])continue;
  const p=4*i,r=pixels[p],g=pixels[p+1],b=pixels[p+2];
  // How much of this pixel is the water's own paint (ripples included), not a bridge.
  const off=Math.max(Math.abs(r-base[0]),Math.abs(g-base[1]),Math.abs(b-base[2]));
  if(off>=66)continue;
  const own=off<=26?1:1-(off-26)/40;
  const fx=Math.max(0,Math.min(hw-1.001,(x+.5)/G-.5)),ix=fx|0,uu=fx-ix,ir=ix+1<hw?ix+1:ix;
  const di=G*((half[row+ix]*(1-uu)+half[row+ir]*uu)*(1-v)+(half[next+ix]*(1-uu)+half[next+ir]*uu)*v);
  const m=Math.max(0,di-G/2)*mpp*STEP|0;
  const t=Math.min(1,byReach[m<reachN?m:reachN-1]+byDepth[Math.min(4095,wet[i]-1)]);
  const kk=curve[(t*256)|0];
  let cr=shallow[0]+(deep[0]-shallow[0])*kk,cg=shallow[1]+(deep[1]-shallow[1])*kk,cb=shallow[2]+(deep[2]-shallow[2])*kk;
  // The plan's ripples kept as light and shade on the new colour.
  const lum=(.3*r+.59*g+.11*b)/baseLuma,tex=lum<.82?.82:lum>1.2?1.2:lum;
  cr*=tex;cg*=tex;cb*=tex;
  // A pale lip at the water's edge, and soft lines at set distances out from the shore.
  // The lip: a water pixel beside dry ground (the sheet's edge is not a shore).
  const shore=(x>0&&!wet[i-1])||(x<w-1&&!wet[i+1])||(y>0&&!wet[i-w])||(y<h-1&&!wet[i+w]);
  // A fainter wash of foam a pixel further out.
  const near=!shore&&((x>1&&!wet[i-2])||(x<w-2&&!wet[i+2])||(y>1&&!wet[i-2*w])||(y<h-2&&!wet[i+2*w]));
  const f=shore?lip:near?foam:m<far?lineAt[m]:0;
  if(f){cr+=(255-cr)*f;cg+=(255-cg)*f;cb+=(255-cb)*f;}
  pixels[p]=r+(cr-r)*own;pixels[p+1]=g+(cg-g)*own;pixels[p+2]=b+(cb-b)*own;
  }
 }
 return result;
}

/* A per-pixel table kept on the sheet while `key` holds, 0 where not yet worked out. */
function sheetCache(sheet,name,key,size){
 const held=sheet[name];
 if(held?.key===key)return held.values;
 const values=new Float32Array(size);
 sheet[name]={key,values};
 return values;
}

/* The ground's hill shading for one relief and one sun, kept on the sheet while they
   hold: 1 on level ground, lighter on slopes turned to the sun, darker on those away. */
function hillShade(sheet,relief,towardX,towardY,cosAlt,sinAlt){
 const key=`${relief}|${towardX.toFixed(4)}|${towardY.toFixed(4)}|${sinAlt.toFixed(4)}`;
 if(sheet._hill?.key===key)return sheet._hill.shade;
 const {width:w,height:h,mpp,ground}=sheet,wet=sheet.wet,shade=new Float32Array(w*h);
 const k=relief/(2*mpp),hollow=occlusion(sheet,relief);
 for(let y=0;y<h;y++){
  const up=y>0?-w:0,down=y<h-1?w:0;
  for(let x=0;x<w;x++){
   const i=y*w+x;
   const ao=hollow&&!(wet&&wet[i])?hollow(x,y,ground[i]):1;
   const gx=(ground[i+(x<w-1?1:0)]-ground[i-(x>0?1:0)])*k,gy=(ground[i+down]-ground[i+up])*k;
   if(!gx&&!gy){shade[i]=ao;continue;}
   const ndl=(-gx*towardX*cosAlt-gy*towardY*cosAlt+sinAlt)/Math.hypot(gx,gy,1);
   shade[i]=ao*Math.max(.5,Math.min(1.35,1+HILL_SHADE*(ndl-sinAlt)));
  }
 }
 sheet._hill={key,shade};
 return shade;
}

/* The ground's ambient occlusion at (x, y) for a pixel whose ground is `g`: the
   ground's mean within AO_RADIUS_M, worked out on a grid a quarter of the sheet's
   pixels each way (two box blurs, near a Gaussian), read back bilinear. Null on level
   ground. */
function occlusion(sheet,relief){
 const {width:w,height:h,mpp,ground}=sheet,G=4,qw=Math.ceil(w/G),qh=Math.ceil(h/G);
 const {low,high}=sheet._range||{low:0,high:0};
 if(!((high-low)*relief>1))return null;
 let a=new Float32Array(qw*qh),b=new Float32Array(qw*qh);
 for(let y=0;y<qh;y++)for(let x=0;x<qw;x++){
  const sx=Math.min(w-1,x*G+1),sy=Math.min(h-1,y*G+1);
  a[y*qw+x]=ground[sy*w+sx];
 }
 const R=Math.max(1,Math.round(AO_RADIUS_M/(mpp*G)/2));
 const blur=(src,dst,n,m,stride,step)=>{
  // A running box sum of 2R+1 along each of n lines of m samples.
  for(let line=0;line<n;line++){
   const base=line*stride;
   let sum=0;
   for(let j=-R;j<=R;j++)sum+=src[base+Math.min(m-1,Math.max(0,j))*step];
   for(let j=0;j<m;j++){
    dst[base+j*step]=sum/(2*R+1);
    sum+=src[base+Math.min(m-1,j+R+1)*step]-src[base+Math.max(0,j-R)*step];
   }
  }
 };
 for(let pass=0;pass<2;pass++){
  blur(a,b,qh,qw,qw,1);
  blur(b,a,qw,qh,1,qw);
 }
 const mean=a,scale=relief/AO_DEPTH_M;
 return (x,y,g)=>{
  const fx=Math.max(0,Math.min(qw-1.001,(x+.5)/G-.5)),fy=Math.max(0,Math.min(qh-1.001,(y+.5)/G-.5));
  const ix=fx|0,iy=fy|0,u=fx-ix,v=fy-iy,j=iy*qw+ix,r=ix+1<qw?1:0,d=iy+1<qh?qw:0;
  const m=(mean[j]*(1-u)+mean[j+r]*u)*(1-v)+(mean[j+d]*(1-u)+mean[j+d+r]*u)*v;
  const c=(m-g)*scale;
  return c>0?1-AO_SHADE*(c>1?1:c*(2-c)):1+AO_CREST*(c<-1?1:-c);
 };
}

/**
 * The isometric or tilted picture of a sheet.
 * sheet: {width, height, mpp, pixels, ground, lift, eaves?, kind, wet?, liftScale?, faces}.
 * kind: 0 ground, 1 building, 2 wall, 3 tree, 4 arcaded wall (a stadium's).
 * options: {camera: 'oblique'|'isometric', corner: 'auto'|0..3, pitch, turn, relief,
 * raise, over, plinth, sky, sun, shadows}.
 * Returns {rgba, width, height, ms, camera, pitch, turn, corner}.
 */
export function projectCity(sheet,{
 camera='oblique',corner='auto',pitch=DEFAULT_PITCH,turn=0,relief=1,raise=1,
 over=SUPERSAMPLE,plinth=true,sky:skyId='none',sun=null,shadows=null,
}={}){
 const started=performance.now();
 const {width:w,height:h,mpp,pixels,ground,lift,kind,faces}=sheet;
 const eaves=sheet.eaves||lift,wet=sheet.wet||null;
 const liftUnit=Number.isFinite(sheet.liftScale)?sheet.liftScale:LIFT_UNIT;
 const iso=camera==='isometric';
 const resolvedCorner=iso?(corner==='auto'?isoBestCorner(Number.isFinite(sun)?sun:LIGHT_FROM)
  :(typeof corner==='string'?Math.max(0,ISO_CAMERA.corners.indexOf(corner)):((Math.round(Number(corner)||0)%4)+4)%4)):null;
 const effPitch=iso?ISO_CAMERA.pitch:Math.min(MAX_PITCH,Math.max(0,pitch));
 const effTurn=iso?(Number.isFinite(turn)&&corner==='explicit'?turn:isoCornerTurn(resolvedCorner)):turn;
 const tilt=effPitch*Math.PI/180,cos=Math.cos(tilt);
 const a=((effTurn%360)+360)%360*Math.PI/180,ca=Math.cos(a),sa=Math.sin(a);
 over=Math.max(1,Math.min(4,Math.round(over)));
 const water=finishWater(sheet),sunk=water.sunk||null;
 // The turned plan's frame, the sheet's corners turned about its middle.
 const W=Math.max(1,Math.ceil(Math.abs(w*ca)+Math.abs(h*sa))),H=Math.max(1,Math.ceil(Math.abs(w*sa)+Math.abs(h*ca)));
 if(!sheet._range){
  let low=Infinity,high=-Infinity,tallest=0;
  for(let i=0;i<w*h;i++){const g=ground[i];if(g<low)low=g;if(g>high)high=g;if(lift[i]>tallest)tallest=lift[i];}
  if(!Number.isFinite(low))low=high=0;
  sheet._range={low,high,tallest};
 }
 const {low,high,tallest}=sheet._range;
 // Vertical screen lift per metre: isometric mode uses exact sin(60 deg) = sqrt(3)/2 so
 // rise / ground diagonal === sqrt(6)/2 === web/scene-iso.js KZ.
 const liftScale=iso?ISO_CAMERA.liftFactor:1;
 const k=over*liftScale/mpp,riseMax=((high-low)*relief+tallest*liftUnit*raise)*k;
 // The block: cut a share of the picture below its lowest ground, and deeper by its
 // deepest water so the sea's cut side shows its depth above the rock.
 // The water's depth on the cut side raised no more than WATER_RELIEF times: a raised
 // ground's hills read, a sea as deep as a cliff would not.
 const waterRelief=Math.min(relief,WATER_RELIEF);
 const depth=plinth?Math.max(4*over,BLOCK_SHARE*H*over*cos)+water.deepest*waterRelief*k:0;
 const rows=H*over,yLow=-riseMax,yHigh=rows*cos+depth;
 const sky=Math.ceil((yHigh-yLow)*SKY_SHARE),top=Math.floor(yLow)-sky;
 const tallRows=Math.ceil(yHigh-top)+1,outRows=Math.ceil(tallRows/over);
 const out=new Uint8ClampedArray(W*outRows*4),tags=new Uint32Array(W*outRows);
 const column=new Uint8ClampedArray(tallRows*4),written=new Uint8Array(tallRows),ctag=new Uint32Array(tallRows);
 const facade=faces?.facade||[200,190,170],wallFace=faces?.wall||[170,160,140],earth=faces?.earth||[110,90,66];
 const shadowRgb=faces?.shadow||[27,26,23],shadowAlpha=faces?.shadowAlpha??.36;
 const windowGlow=faces?.windowGlow||null,strata=faces?.strata||null,soil=faces?.soil||earth;
 const waterColumn=faces?.column||null,warmCool=!!faces?.warmCool;
 const skySpec=SKIES[skyId]||SKIES.none;
 const sunHeight=skySpec.sun;
 const effSun=Number.isFinite(sun)?sun:null;
 const lit=frontLight(((effTurn%360)+360)%360,effSun??NaN,sunHeight??NaN);
 // 3D cast shadows: active in isometric mode by default when sun & sky allow, or when explicitly requested.
 const castOn=shadows===null?(iso&&effSun!==null&&sunHeight!==null):(!!shadows&&effSun!==null&&sunHeight!==null);
 const shadowAlt=skyId==='none'?DEFAULT_SUN_ALT:(sunHeight??DEFAULT_SUN_ALT);
 const castKey=`${relief}|${raise}|${effSun}|${shadowAlt}`;
 // The shadows fall the same whichever way the camera turns: kept on the sheet.
 const shadowH=castOn?(sheet._cast?.key===castKey?sheet._cast.field
  :(sheet._cast={key:castKey,field:castShadowField(ground,lift,w,h,mpp,low,relief,raise,liftUnit,effSun,shadowAlt)}).field):null;
 const shadowEps=Math.max(.35,mpp*.45),penumbra=Math.max(1.1,mpp*1.8);
 const bearing=(effSun??LIGHT_FROM)*Math.PI/180,towardX=Math.sin(bearing),towardY=-Math.cos(bearing);
 const sunAltRad=(shadowAlt*Math.PI)/180,cosAlt=Math.cos(sunAltRad),sinAlt=Math.sin(sunAltRad);
 const facingK=effSun!==null&&sunHeight!=null?FACING*Math.cos(sunHeight*Math.PI/180):FACING_OVERCAST;
 const hill=hillShade(sheet,relief,towardX,towardY,cosAlt,sinAlt);
 // Wall outward normal from a 5x5 smoothed gradient of the eaves heightfield,
 // eliminating staircase normal jitter on diagonal and curved street facades.
 // A front's light and a roof's slope light do not change as the camera turns: each
 // pixel's is worked out once a sheet, sun and height, the first time it is seen.
 const fronts=sheetCache(sheet,'_fronts',`${effSun}|${facingK}`,w*h),slopes=sheetCache(sheet,'_slopes',`${raise}|${bearing}|${shadowAlt}`,w*h);
 const facing=i=>{
  const known=fronts[i];
  if(known)return known>0?known:lit;
  const x=i%w,y=(i-x)/w;
  const at=(c,r)=>eaves[Math.min(h-1,Math.max(0,r))*w+Math.min(w-1,Math.max(0,c))];
  let gx=0,gy=0;
  for(let dy=-2;dy<=2;dy++){
   const wy=3-Math.abs(dy);
   for(let dx=-2;dx<=2;dx++){
    if(!dx&&!dy)continue;
    const v=at(x+dx,y+dy),wx=3-Math.abs(dx);
    gx+=dx*wy*v;
    gy+=dy*wx*v;
   }
  }
  const n=Math.hypot(gx,gy);
  // 0 is not yet worked out; a level patch (no way it faces) is held as -1.
  fronts[i]=n?Math.max(.01,1+facingK*(-(gx*towardX+gy*towardY)/n)):-1;
  return n?fronts[i]:lit;
 };
 // 3D slope shading for pitched roofs (lift > eaves) and tree crowns, from the surface's
 // own normal; warm on the slopes turned to the sun and cool on the others.
 const roofShade=(i,what)=>{
  if(slopes[i])return slopes[i];
  const x=i%w,y=(i-x)/w;
  const at=(c,r)=>{
   const idx=Math.min(h-1,Math.max(0,r))*w+Math.min(w-1,Math.max(0,c));
   return kind[idx]===what?lift[idx]*liftUnit*raise:(what===3?0:lift[i]*liftUnit*raise);
  };
  const dzdx=(at(x+1,y)-at(x-1,y))/(2*mpp),dzdy=(at(x,y+1)-at(x,y-1))/(2*mpp);
  const inv=1/Math.hypot(dzdx,dzdy,1);
  // Normal (-dzdx, -dzdy, 1) * inv dotted with sun vector (towardX*cosAlt, towardY*cosAlt, sinAlt).
  const ndl=(-dzdx*towardX*cosAlt-dzdy*towardY*cosAlt+sinAlt)*inv;
  return slopes[i]=.7+.48*Math.max(0,Math.min(1,ndl));
 };
 // The block's faces lit by the way each is turned: west, east, north, south.
 const blockLight=[[-1,0],[1,0],[0,-1],[0,1]].map(([nx,ny])=>.8+.28*Math.max(0,nx*towardX+ny*towardY));
 const bandM=depth>0?Math.max(2,(depth/k)/STRATA_BANDS):1,STRATA_N=strata?strata.length:1;
 const cx=w/2,cy=h/2,ux=W/2,uy=H/2;
 // A storey in sub-rows, and the windows' spacing across a front in the picture's columns.
 const storeyM=STOREY_M*raise,storeyRows=storeyM*k,paneCols=storeyRows>=WINDOW_PANES*over?Math.max(3,Math.round(2.8/mpp)):0;
 for(let u=0;u<W;u++){
  let ceiling=tallRows,deepest=-1;
  const dx=u+.5-ux;
  // Only the rows whose samples fall on the sheet: sx and sy run straight down a column.
  const ax=cx+ca*dx,ay=cy-sa*dx;
  let rLo=0,rHi=rows-1;
  for(const [o,d,lim] of [[ax,sa,w],[ay,ca,h]]){
   // o + d*((r+.5)/over-uy) in [0, lim): bound r on both sides.
   if(Math.abs(d)<1e-12){if(o<0||o>=lim){rLo=1;rHi=0;}continue;}
   const r1=((0-o)/d+uy)*over-.5,r2=((lim-o)/d+uy)*over-.5;
   rLo=Math.max(rLo,Math.floor(Math.min(r1,r2))-1);rHi=Math.min(rHi,Math.ceil(Math.max(r1,r2))+1);
  }
  for(let r=rHi;r>=rLo;r--){
   const dy=(r+.5)/over-uy;
   const sx=ax+sa*dy,sy=ay+ca*dy;
   if(sx<0||sy<0||sx>=w||sy>=h)continue;
   const i=Math.floor(sy)*w+Math.floor(sx);
   const liftM=lift[i]*liftUnit*raise,base=r*cos-top;
   // Hidden behind what is already drawn by more than the ground can rise between two
   // pixels: skip it before the ground's interpolation.
   if(base-((ground[i]-low)*relief+liftM)*k>=ceiling+OCCLUDED_ROWS)continue;
   const fx=Math.min(w-1.001,Math.max(0,sx-.5)),fy=Math.min(h-1.001,Math.max(0,sy-.5));
   const c0=Math.floor(fx),r0=Math.floor(fy),fu=fx-c0,fv=fy-r0,j=r0*w+c0;
   // Water lies level to its edge: its own pixel's height, not one leaned up the bank.
   const g=wet&&wet[i]?ground[i]:(ground[j]*(1-fu)+ground[j+1]*fu)*(1-fv)+(ground[j+w]*(1-fu)+ground[j+w+1]*fu)*fv;
   // Water lies a little below its banks whatever the relief: a river in its bed, a
   // shore standing up from the sea.
   const gRel=(g-low)*relief-(sunk?sunk[i]*WATER_SINK_M/2:0);
   const eavesM=eaves[i]*liftUnit*raise,floor=base-gRel*k;
   const y=Math.round(floor-liftM*k);
   if(y>=ceiling||y<0)continue;
   const p=4*i,what=kind[i],hasSlope=(what===1&&lift[i]>eaves[i])||what===3;
   const rs=hasSlope?roofShade(i,what):what?1:hill[i];
   // Shadow factor on the top surface pixel.
   let shTop=0;
   if(shadowH){
    const diff=shadowH[i]-(gRel+liftM+shadowEps);
    if(diff>0)shTop=Math.min(1,diff/penumbra)*shadowAlpha;
   }
   let tr=rs,tg=rs,tb=rs;
   if(warmCool&&(hasSlope||(!what&&rs!==1))){
    const turned=(rs-(hasSlope?.98:1))*.9,amount=Math.min(1,Math.abs(turned)*WARMTH),side=turned>0?WARM:COOL;
    tr*=1+amount*(side[0]-1);tg*=1+amount*(side[1]-1);tb*=1+amount*(side[2]-1);
   }
   const keep=1-shTop;
   const topR=pixels[p]*tr*keep+shadowRgb[0]*shTop;
   const topG=pixels[p+1]*tg*keep+shadowRgb[1]*shTop;
   const topB=pixels[p+2]*tb*keep+shadowRgb[2]*shTop;
   const topTag=what?((what*4)<<16)|eaves[i]:1;
   column[4*y]=topR;column[4*y+1]=topG;column[4*y+2]=topB;column[4*y+3]=pixels[p+3];
   written[y]=1;ctag[y]=topTag;
   const foot=Math.min(ceiling,Math.round(base+depth)+1);
   if(foot-1>deepest)deepest=foot-1;
   if(y>deepest)deepest=y;
   if(y+1<foot){
    const standing=Math.round(floor),lowest=Math.round(base);
    const yEaves=what===1?Math.min(standing,Math.round(floor-eavesM*k)):y;
    const wallRun=Math.max(1,standing-yEaves);
    const front=what===1||what===2||what===4?facing(i):lit;
    let fr=front,fg=front,fb=front;
    if(warmCool&&front!==1){
     const amount=Math.min(1,Math.abs(front-1)*WARMTH),side=front>1?WARM:COOL;
     fr*=1+amount*(side[0]-1);fg*=1+amount*(side[1]-1);fb*=1+amount*(side[2]-1);
    }
    // A front's sub-row q is in shadow by shadeAt + q/k metres (below the sun's line).
    const sH=shadowH?shadowH[i]:-1e9,shadeAt=sH-gRel-shadowEps-standing/k;
    const alpha=pixels[p+3];
    let q=y+1;
    if(what===1){
     // Sloped 3D roof face between ridge and eaves: roof colour with 3D slope shading.
     for(;q<foot&&q<=yEaves;q++){column[4*q]=topR;column[4*q+1]=topG;column[4*q+2]=topB;column[4*q+3]=alpha;written[q]=1;ctag[q]=topTag;}
     // Vertical building facade from eaves down to the ground, with 3D shadow reception.
     const tag=((4+1)<<16)|eaves[i];
     for(;q<foot&&q<=standing;q++){
      const frac=Math.min(1,(q-yEaves)/wallRun);
      const s=FACADE_SHADE-(FACADE_SHADE-FACADE_FOOT)*frac;
      let cr=facade[0]*s*fr,cg=facade[1]*s*fg,cb=facade[2]*s*fb;
      // Each floor's row of windows: a darker band at a distance, single panes close up.
      if(storeyRows>=WINDOW_ROWS&&!windowGlow){
       const zM=(standing-q)/k,inFloor=zM%storeyM;
       if(zM>.8*raise&&inFloor>.32*storeyM&&inFloor<.66*storeyM&&(paneCols<3||(u%paneCols)<paneCols*.45)){
        const d=paneCols<3?WINDOW_BAND:WINDOW_PANE;
        cr*=d;cg*=d;cb*=d*1.04;
       }
      }
      const diff=shadeAt+q/k;
      if(diff>0){const sh=Math.min(1,diff/penumbra)*shadowAlpha;cr=cr*(1-sh)+shadowRgb[0]*sh;cg=cg*(1-sh)+shadowRgb[1]*sh;cb=cb*(1-sh)+shadowRgb[2]*sh;}
      // Subtle lit facade windows in night looks.
      if(windowGlow&&wallRun>=4*over){
       const zM=(standing-q)/k,floorIdx=Math.floor(zM/STOREY_M),inFloor=zM-floorIdx*STOREY_M;
       if(inFloor>1.0&&inFloor<2.1&&((Math.floor(sx)+Math.floor(sy))%3===0)&&((hash32(Math.floor(sx),Math.floor(sy),floorIdx)&3)===0)){
        cr=windowGlow[0];cg=windowGlow[1];cb=windowGlow[2];
       }
      }
      column[4*q]=cr;column[4*q+1]=cg;column[4*q+2]=cb;column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
     }
    }else if(what===2||what===4){
     const tag=((what*4+1)<<16)|eaves[i],pitchPx=5/mpp;
     for(;q<foot&&q<=standing;q++){
      let cr=wallFace[0]*FACE_SHADE*fr,cg=wallFace[1]*FACE_SHADE*fg,cb=wallFace[2]*FACE_SHADE*fb;
      if(what===4){
       // An arcade: two storeys of round-headed arches, a pier between each.
       const zM=(standing-q)/(k*raise),storey=Math.floor(zM/7),inStorey=zM-storey*7;
       if(storey<2&&pitchPx>=3){
        const across=((u%pitchPx)+pitchPx)%pitchPx/pitchPx-.5,open=.3*(inStorey>4.4?Math.sqrt(Math.max(0,1-((inStorey-4.4)/1.6)**2)):1);
        if(inStorey>1&&inStorey<6&&Math.abs(across)<open){cr*=.42;cg*=.42;cb*=.46;}
       }
       if(Math.abs(zM-7)<.35||Math.abs(zM-14)<.35){cr*=.82;cg*=.82;cb*=.82;}
      }
      const diff=shadeAt+q/k;
      if(diff>0){const sh=Math.min(1,diff/penumbra)*shadowAlpha;cr=cr*(1-sh)+shadowRgb[0]*sh;cg=cg*(1-sh)+shadowRgb[1]*sh;cb=cb*(1-sh)+shadowRgb[2]*sh;}
      column[4*q]=cr;column[4*q+1]=cg;column[4*q+2]=cb;column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
     }
    }else if(what===3){
     // A tree's crown seen from the side: its own green, darker below.
     const run=Math.max(1,standing-y);
     for(;q<foot&&q<=standing;q++){
      const s=.86-.24*Math.min(1,(q-y)/run);
      let cr=topR*s,cg=topG*s,cb=topB*s;
      const diff=shadeAt+q/k;
      if(diff>0){const sh=Math.min(1,diff/penumbra)*shadowAlpha;cr=cr*(1-sh)+shadowRgb[0]*sh;cg=cg*(1-sh)+shadowRgb[1]*sh;cb=cb*(1-sh)+shadowRgb[2]*sh;}
      column[4*q]=cr;column[4*q+1]=cg;column[4*q+2]=cb;column[4*q+3]=alpha;written[q]=1;ctag[q]=topTag;
     }
    }
    if(q<foot&&ceiling<tallRows){
     // Behind the column's front: the gap down to what is drawn in front is this
     // sample's own slope rising toward the camera, not a cut side (drawn as soil and
     // rock, it striped a steep hillside and the streets on it).
     const last=q>y+1?4*(q-1):4*y,sr=column[last],sg=column[last+1],sb=column[last+2],alpha=pixels[p+3];
     for(;q<foot;q++){column[4*q]=sr;column[4*q+1]=sg;column[4*q+2]=sb;column[4*q+3]=alpha;written[q]=1;ctag[q]=topTag;}
    }else if(q<foot){
     // The cut side: below the ground (or a building's foot), a lip of turf, topsoil,
     // then bands of rock; where the sample is water, the water's depth stands above it.
     const ex=Math.min(sx,w-sx),ey=Math.min(sy,h-sy);
     const face=ex<ey?(sx<w/2?0:1):(sy<h/2?2:3),light=blockLight[face],tag=2+face;
     const waterM=wet&&wet[i]?(water.edge.get(i)??(wet[i]-1)/10)*waterRelief:0;
     const lipEnd=what===0&&!waterM?standing+LIP_ROWS*over:standing;
     for(;q<foot&&q<=lipEnd;q++){
      const s=FACE_SHADE*lit;
      column[4*q]=pixels[p]*s;column[4*q+1]=pixels[p+1]*s;column[4*q+2]=pixels[p+2]*s;column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
     }
     if(waterM){
      const col=waterColumn||earth,end=standing+waterM*k;
      for(;q<foot&&q<end;q++){
       const f=(q-standing)/(waterM*k),s=(1-.35*f)*light,keep=.35*(1-f);
       column[4*q]=(col[0]+(pixels[p]-col[0])*keep)*s;column[4*q+1]=(col[1]+(pixels[p+1]-col[1])*keep)*s;column[4*q+2]=(col[2]+(pixels[p+2]-col[2])*keep)*s;
       column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
      }
     }
     const rockTop=standing+waterM*k,lastRow=Math.max(1,depth);
     if(strata){
      const soilEnd=rockTop+bandM*SOIL_SHARE*k,lift0=(base+depth)/k+Math.sin((sx+sy)*mpp*.021)*bandM*.18;
      for(;q<foot;q++){
       const band=Math.max(0,Math.floor((lift0-q/k)/bandM));
       const c=q<soilEnd?soil:strata[band%STRATA_N];
       const fade=q>lowest?1-.3*Math.min(1,(q-lowest)/lastRow):1;
       const s=light*fade*(1+.04*((((u*7919)^(q*40503))&255)/255-.5));
       column[4*q]=c[0]*s;column[4*q+1]=c[1]*s;column[4*q+2]=c[2]*s;column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
      }
     }else{
      for(;q<foot;q++){
       let cr,cg,cb;
       if(what===0&&q<=lowest){const s=FACE_SHADE*lit;cr=pixels[p]*s;cg=pixels[p+1]*s;cb=pixels[p+2]*s;}
       else{const s=1-.35*Math.min(1,(q-Math.min(standing,lowest))/lastRow);cr=earth[0]*s;cg=earth[1]*s;cb=earth[2]*s;}
       column[4*q]=cr;column[4*q+1]=cg;column[4*q+2]=cb;column[4*q+3]=alpha;written[q]=1;ctag[q]=tag;
      }
     }
    }
   }
   ceiling=y;
  }
  // Averaged back down to the picture's rows (alpha-weighted, so the sky blends): only
  // the rows this column painted, from its top (the last ceiling) to its deepest foot.
  const oLo=Math.floor(ceiling/over),oHi=Math.min(outRows-1,Math.floor(deepest/over));
  for(let o=oLo;o<=oHi;o++){
   let sr=0,sg=0,sb=0,sw=0,tg=0;
   const qEnd=Math.min(tallRows,(o+1)*over);
   for(let q=o*over;q<qEnd;q++){
    if(!written[q])continue;
    const al=column[4*q+3];
    sr+=column[4*q]*al;sg+=column[4*q+1]*al;sb+=column[4*q+2]*al;sw+=al;
    if(!tg)tg=ctag[q];
   }
   if(!sw)continue;
   const at=4*(o*W+u);
   out[at]=sr/sw;out[at+1]=sg/sw;out[at+2]=sb/sw;out[at+3]=sw/over;
   tags[o*W+u]=tg;
  }
  if(deepest>=ceiling)written.fill(0,ceiling,deepest+1);
 }
 outline(out,tags,W,outRows,faces);
 const picture=trim(out,W,outRows);
 underSky(picture.rgba,picture.width,picture.height,skyId);
 return {...picture,ms:performance.now()-started,camera:iso?'isometric':'oblique',pitch:effPitch,turn:effTurn,
  corner:iso?ISO_CAMERA.corners[resolvedCorner]:null};
}

/* Fine outlines where one standing thing meets another or the ground, and where the
   block's top meets its cut side: one pixel, in the look's warm dark (its ink in a flat
   look), so roofs, fronts, walls and trees read without a heavy black line. */
function outline(out,tags,W,H,faces){
 const colour=faces?.outline;
 if(!colour)return;
 const alpha=faces.outlineAlpha??.42,STAND=1<<16,TREE=(3*4)<<16;
 for(let y=0;y<H-1;y++){
  for(let x=0;x<W-1;x++){
   const i=y*W+x,t=tags[i];
   if(!t)continue;
   const r=tags[i+1],d=tags[i+W];
   if(r===t&&d===t)continue;
   const edge=(r!==t&&r&&(t>=STAND||r>=STAND||(t===1)!==(r===1)))||(d!==t&&d&&(t>=STAND||d>=STAND||(t===1)!==(d===1)));
   if(!edge)continue;
   const soft=(t&0xffff0000)===TREE||((r&0xffff0000)===TREE&&(d&0xffff0000)===TREE)?.5:1;
   const f=alpha*soft,p=4*i;
   out[p]+=(colour[0]-out[p])*f;out[p+1]+=(colour[1]-out[p+1])*f;out[p+2]+=(colour[2]-out[p+2])*f;
  }
 }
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
