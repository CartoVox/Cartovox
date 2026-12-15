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
const WALL_M=8,TOWER_M=12,GATE_M=11;
/** Sky above the highest point, as a share of the picture (world/oblique.py). */
const SKY_SHARE=.05;
/** Default sun altitude (degrees) for 3D cast shadows when no sky preset overrides it (matches scene-iso.js). */
const DEFAULT_SUN_ALT=40;

/** A tower's battlements above its top floor; a hall's or a barn's lofty floor. */
const BATTLEMENT_M=1.6,HALL_STOREY_M=4.4,BARN_STOREY_M=4.8;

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
   case 'keep':return Math.max(15,floors*3.5+BATTLEMENT_M);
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
   level, so a lake is not drawn as the hollow of its bed. */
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
function rasterizeBuildingRoof(chunk,i,form,totalH,box,mpp,pw,ph,lift,eaves,kind,turfFill,pixels){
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
    let h=eavesH;
    if(form==='ruin'){
     const edgeDist=Math.min(L-aa,S-ab);
     if(edgeDist>Math.max(.85,1.2*mpp))continue;
     const seg=Math.floor((a+L)*1.5)+Math.floor((b+S)*1.5)*17;
     if((hash32(serial,seg,0x771)&3)===0)continue;
     h=eavesH*(.65+((hash32(serial,seg,0x331)&7)/14));
    }else if(form==='flat'){
     if(battlemented&&(L-aa<Math.max(.9,mpp)||S-ab<Math.max(.9,mpp))){
      const merlon=Math.floor((a+b)*0.65)&1;
      h=eavesH+(merlon?1.0:.45);
     }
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
     kind[idx]=1;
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
 return painted;
}

/**
 * One part of the isometric/tilted view's sheet, in a tile worker: the plan drawn in
 * the city's look and its decimetre height fields. job: {area (frame metres), width,
 * height (the sheet's pixels), style, part: [x, y, w, h], labels, shadows3d}.
 * Returns {pixels (RGBA), ground (Float32 metres), lift (Uint16, decimetres above the
 * ground), eaves (Uint16, decimetres to wall top), kind (Uint8: 0 ground, 1 building,
 * 2 wall), liftScale}, every typed array transferable.
 */
export function sheetPart(view,{area,width,style='plan',part,labels=false,shadows3d=false}){
 const [px,py,pw,ph]=part,mpp=(area[2]-area[0])/width;
 const box=[area[0]+px*mpp,area[1]+py*mpp,area[0]+(px+pw)*mpp,area[1]+(py+ph)*mpp];
 // When real 3D heightfield shadows will be cast in projectCity, suppress flat 2D plan
 // building shadows so roofs and streets do not carry double shadows.
 const planView=shadows3d?{...view,light:{...(view.light||{}),shadows:false}}:view;
 const {ops,lod}=opsForBox(planView,box,mpp,style,{labels,labelMpp:mpp});
 const afar=lod==='overview'||lod==='blocks';
 if(afar)ops.push(...roofsAt(planView,box,style));
 const drawn=afar?ops.filter(op=>!(op.layer===LAYERS.buildings&&op.source?.cls==='buildings'&&!op.detail)):ops;
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 const look=styleFor(style);
 ctx.fillStyle=look.paper;
 ctx.fillRect(0,0,pw,ph);
 drawOps(ctx,drawn,{box,scale:1/mpp,style});
 const pixels=ctx.getImageData(0,0,pw,ph).data;

 const ground=groundPart(view,box,mpp,pw,ph);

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
 // Layer exact 3D pitched roof profiles (gable, hip, turf, dome, cone, parapet, ruin) on top.
 const turfFill=look.materials?.turf?parseColour(look.materials.turf.base).slice(0,3):null;
 for(const b of detailedBuildings){
  rasterizeBuildingRoof(b.chunk,b.i,b.form,b.h,box,mpp,pw,ph,lift,eaves,kind,turfFill,pixels);
 }
 return {pixels,ground,lift,eaves,kind,liftScale:LIFT_SCALE};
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
 const wall=flat?rgb(mix(s.paper,s.ink,.38)):rgb(wallCol);
 const earth=flat?rgb(mix(s.paper,s.ink,.48)):dark?rgb(mix(s.land,'#080c1a',.55)):rgb(mix(s.land,'#3a2d20',.5));
 const shadowCol=parseColour(s.shadow||s.relief?.shadow||'#1b1a17');
 const shadow=shadowCol.slice(0,3);
 const shadowAlpha=Math.max(.26,Math.min(.52,(shadowCol[3]??.34)*1.25));
 const windowGlow=s.night?.window?rgb(s.night.window):null;
 return {facade,wall,earth,shadow,shadowAlpha,windowGlow};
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

/**
 * The isometric or tilted picture of a sheet.
 * sheet: {width, height, mpp, pixels, ground, lift, eaves?, kind, liftScale?, faces}.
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
 const eaves=sheet.eaves||lift;
 const liftUnit=Number.isFinite(sheet.liftScale)?sheet.liftScale:LIFT_UNIT;
 const iso=camera==='isometric';
 const resolvedCorner=iso?(corner==='auto'?isoBestCorner(Number.isFinite(sun)?sun:LIGHT_FROM)
  :(typeof corner==='string'?Math.max(0,ISO_CAMERA.corners.indexOf(corner)):((Math.round(Number(corner)||0)%4)+4)%4)):null;
 const effPitch=iso?ISO_CAMERA.pitch:Math.min(MAX_PITCH,Math.max(0,pitch));
 const effTurn=iso?(Number.isFinite(turn)&&corner==='explicit'?turn:isoCornerTurn(resolvedCorner)):turn;
 const tilt=effPitch*Math.PI/180,cos=Math.cos(tilt);
 const a=((effTurn%360)+360)%360*Math.PI/180,ca=Math.cos(a),sa=Math.sin(a);
 over=Math.max(1,Math.min(4,Math.round(over)));
 // The turned plan's frame, the sheet's corners turned about its middle.
 const W=Math.max(1,Math.ceil(Math.abs(w*ca)+Math.abs(h*sa))),H=Math.max(1,Math.ceil(Math.abs(w*sa)+Math.abs(h*ca)));
 let low=Infinity,high=-Infinity,tallest=0;
 for(let i=0;i<w*h;i++){const g=ground[i];if(g<low)low=g;if(g>high)high=g;if(lift[i]>tallest)tallest=lift[i];}
 if(!Number.isFinite(low))low=high=0;
 // Vertical screen lift per metre: isometric mode uses exact sin(60 deg) = sqrt(3)/2 so
 // rise / ground diagonal === sqrt(6)/2 === web/scene-iso.js KZ.
 const liftScale=iso?ISO_CAMERA.liftFactor:1;
 const k=over*liftScale/mpp,riseMax=((high-low)*relief+tallest*liftUnit*raise)*k;
 const depth=plinth?Math.max(4*over,.05*H*over*cos):0;
 const rows=H*over,yLow=-riseMax,yHigh=rows*cos+depth;
 const sky=Math.ceil((yHigh-yLow)*SKY_SHARE),top=Math.floor(yLow)-sky;
 const tallRows=Math.ceil(yHigh-top)+1,outRows=Math.ceil(tallRows/over);
 const out=new Uint8ClampedArray(W*outRows*4);
 const column=new Uint8ClampedArray(tallRows*4),written=new Uint8Array(tallRows);
 const facade=faces?.facade||[200,190,170],wallFace=faces?.wall||[170,160,140],earth=faces?.earth||[110,90,66];
 const shadowRgb=faces?.shadow||[27,26,23],shadowAlpha=faces?.shadowAlpha??.36;
 const windowGlow=faces?.windowGlow||null;
 const skySpec=SKIES[skyId]||SKIES.none;
 const sunHeight=skySpec.sun;
 const effSun=Number.isFinite(sun)?sun:null;
 const lit=frontLight(((effTurn%360)+360)%360,effSun??NaN,sunHeight??NaN);
 // 3D cast shadows: active in isometric mode by default when sun & sky allow, or when explicitly requested.
 const castOn=shadows===null?(iso&&effSun!==null&&sunHeight!==null):(!!shadows&&effSun!==null&&sunHeight!==null);
 const shadowAlt=skyId==='none'?DEFAULT_SUN_ALT:(sunHeight??DEFAULT_SUN_ALT);
 const shadowH=castOn?castShadowField(ground,lift,w,h,mpp,low,relief,raise,liftUnit,effSun,shadowAlt):null;
 const shadowEps=Math.max(.35,mpp*.45),penumbra=Math.max(.65,mpp*1.3);
 const bearing=(effSun??LIGHT_FROM)*Math.PI/180,towardX=Math.sin(bearing),towardY=-Math.cos(bearing);
 const sunAltRad=(shadowAlt*Math.PI)/180,cosAlt=Math.cos(sunAltRad),sinAlt=Math.sin(sunAltRad);
 const facingK=effSun!==null&&sunHeight!=null?FACING*Math.cos(sunHeight*Math.PI/180):FACING_OVERCAST;
 // Wall outward normal from a 5x5 smoothed gradient of the eaves heightfield,
 // eliminating staircase normal jitter on diagonal and curved street facades.
 const facing=i=>{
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
  return n?1+facingK*(-(gx*towardX+gy*towardY)/n):lit;
 };
 // 3D roof slope normal shading for pitched roof pixels (lift > eaves).
 const roofShade=(i,hasSlope)=>{
  if(!hasSlope)return 1;
  const x=i%w,y=(i-x)/w;
  const at=(c,r)=>{
   const idx=Math.min(h-1,Math.max(0,r))*w+Math.min(w-1,Math.max(0,c));
   return kind[idx]===1?lift[idx]*liftUnit*raise:lift[i]*liftUnit*raise;
  };
  const dzdx=(at(x+1,y)-at(x-1,y))/(2*mpp),dzdy=(at(x,y+1)-at(x,y-1))/(2*mpp);
  const inv=1/Math.hypot(dzdx,dzdy,1);
  // Normal (-dzdx, -dzdy, 1) * inv dotted with sun vector (towardX*cosAlt, towardY*cosAlt, sinAlt).
  const ndl=(-dzdx*towardX*cosAlt-dzdy*towardY*cosAlt+sinAlt)*inv;
  return .78+.34*Math.max(0,Math.min(1,ndl));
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
   const fx=Math.min(w-1.001,Math.max(0,sx-.5)),fy=Math.min(h-1.001,Math.max(0,sy-.5));
   const c0=Math.floor(fx),r0=Math.floor(fy),fu=fx-c0,fv=fy-r0,j=r0*w+c0;
   const g=(ground[j]*(1-fu)+ground[j+1]*fu)*(1-fv)+(ground[j+w]*(1-fu)+ground[j+w+1]*fu)*fv;
   const gRel=(g-low)*relief;
   const liftM=lift[i]*liftUnit*raise,eavesM=eaves[i]*liftUnit*raise;
   const base=r*cos-top,floor=base-gRel*k;
   const y=Math.round(floor-liftM*k);
   if(y>=ceiling||y<0)continue;
   const p=4*i,what=kind[i],hasSlope=what===1&&lift[i]>eaves[i];
   const rs=roofShade(i,hasSlope);
   // Shadow factor on the top surface pixel.
   let shTop=0;
   if(shadowH){
    const diff=shadowH[i]-(gRel+liftM+shadowEps);
    if(diff>0)shTop=Math.min(1,diff/penumbra)*shadowAlpha;
   }
   const topR=pixels[p]*rs*(1-shTop)+shadowRgb[0]*shTop;
   const topG=pixels[p+1]*rs*(1-shTop)+shadowRgb[1]*shTop;
   const topB=pixels[p+2]*rs*(1-shTop)+shadowRgb[2]*shTop;
   column[4*y]=topR;column[4*y+1]=topG;column[4*y+2]=topB;column[4*y+3]=pixels[p+3];
   written[y]=1;
   const foot=Math.min(ceiling,Math.round(base+depth)+1);
   if(y+1<foot){
    const standing=Math.round(floor),lowest=Math.round(base);
    const yEaves=what===1?Math.min(standing,Math.round(floor-eavesM*k)):y;
    const wallRun=Math.max(1,standing-yEaves);
    const front=what?facing(i):lit;
    const sH=shadowH?shadowH[i]:-1e9;
    for(let q=y+1;q<foot;q++){
     let cr,cg,cb;
     if(what===1&&q<=yEaves){
      // Sloped 3D roof face between ridge and eaves: roof colour with 3D slope shading.
      cr=topR;cg=topG;cb=topB;
     }else if(what===1&&q<=standing){
      // Vertical building facade from eaves down to the ground, with 3D shadow reception.
      const frac=Math.min(1,(q-yEaves)/wallRun);
      const s=(FACADE_SHADE-(FACADE_SHADE-FACADE_FOOT)*frac)*front;
      cr=facade[0]*s;cg=facade[1]*s;cb=facade[2]*s;
      if(shadowH){
       const zQ=gRel+(standing-q)/k;
       const diff=sH-(zQ+shadowEps);
       if(diff>0){
        const sh=Math.min(1,diff/penumbra)*shadowAlpha;
        cr=cr*(1-sh)+shadowRgb[0]*sh;cg=cg*(1-sh)+shadowRgb[1]*sh;cb=cb*(1-sh)+shadowRgb[2]*sh;
       }
      }
      // Subtle lit facade windows in night looks.
      if(windowGlow&&wallRun>=4*over){
       const zM=(standing-q)/k,floorIdx=Math.floor(zM/STOREY_M),inFloor=zM-floorIdx*STOREY_M;
       if(inFloor>1.0&&inFloor<2.1&&((Math.floor(sx)+Math.floor(sy))%3===0)&&((hash32(Math.floor(sx),Math.floor(sy),floorIdx)&3)===0)){
        cr=windowGlow[0];cg=windowGlow[1];cb=windowGlow[2];
       }
      }
     }else if(what===2&&q<=standing){
      const s=FACE_SHADE*front;
      cr=wallFace[0]*s;cg=wallFace[1]*s;cb=wallFace[2]*s;
      if(shadowH){
       const zQ=gRel+(standing-q)/k;
       const diff=sH-(zQ+shadowEps);
       if(diff>0){
        const sh=Math.min(1,diff/penumbra)*shadowAlpha;
        cr=cr*(1-sh)+shadowRgb[0]*sh;cg=cg*(1-sh)+shadowRgb[1]*sh;cb=cb*(1-sh)+shadowRgb[2]*sh;
       }
      }
     }else if(what===0&&q<=lowest){
      const s=FACE_SHADE*lit;
      cr=pixels[p]*s;cg=pixels[p+1]*s;cb=pixels[p+2]*s;
     }else{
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
 return {...picture,ms:performance.now()-started,camera:iso?'isometric':'oblique',pitch:effPitch,turn:effTurn,
  corner:iso?ISO_CAMERA.corners[resolvedCorner]:null};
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
