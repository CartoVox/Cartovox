/* SPDX-License-Identifier: MIT
 * CartoVox city roofs (Delta V15): what each building is roofed with, and how its roof
 * is drawn at each level of detail.
 *
 * A chunk's `buildings.material` names a material when the engine chose one; until it
 * does ('default'), the material follows the building's kind, its ward (wealth), how
 * far it stands from the old centre (era) and the climate of the place. The choice is
 * a hash of the building's serial, so it never changes between tiles or sessions.
 *
 * Roof shapes come from each building's roof ranges (cx, cy, w, d along the building's
 * angle): a gable is two planes either side of a ridge, a hip four planes, a flat roof
 * a parapet. Planes facing away from the sun (from the north-west unless the view sets it,
 * ctx.light, cartovox-city-art-styles.js lightOf) are shaded. Churches
 * carry a lead or copper dome at the end of their nave; market stalls a striped awning.
 */
import {MATERIALS,LAYERS,hash32,rgba,darker,mix,lightOf} from './cartovox-city-art-styles.js';
import {farmingFor} from './cartovox-city-art-vegetation.js';

const NONE=0xffffffff;

/* Lit windows in each building's roof (dormers and the windows of its upper rooms, seen
   from above: a hash of the building and the window says which are lit), a row a third
   of the way in from each long wall. Shops and halls are lit more often than houses. */
const WINDOW_SHARE={house:.4,barn:.04,townhouse:.45,hall:.6,church:.55,palace:.65,keep:.35,tower:.3,gatehouse:.3,shop:.6,inn:.75};
function litWindows(chunk,items,style,full,origin){
 const t=chunk.buildings,kinds=chunk.enums['buildings.kind'],panes=[];
 const size=full?.6:.9,step=full?3:4.2;
 for(const i of items){
  const share=WINDOW_SHARE[kinds[t.kind[i]]]??.35,a=t.offsets[i],b=t.offsets[i+1];
  if(b-a<3)continue;
  let cx=0,cy=0;
  for(let v=a;v<b;v++){cx+=t.coords[2*v];cy+=t.coords[2*v+1];}
  cx/=b-a;cy/=b-a;
  for(let v=a;v<b;v++){
   const w=v+1<b?v+1:a,x0=t.coords[2*v],y0=t.coords[2*v+1],x1=t.coords[2*w],y1=t.coords[2*w+1],L=Math.hypot(x1-x0,y1-y0);
   if(L<step)continue;
   const u=[(x1-x0)/L,(y1-y0)/L],n=Math.floor(L/step);
   for(let k=0;k<n;k++){
    if(hash32(t.serial[i],v-a,k,0x11f)%1000>=share*1000)continue;
    // A pane a third of the way from the wall to the middle of the roof: a dormer lit within.
    const m=[x0+u[0]*L*(k+.5)/n,y0+u[1]*L*(k+.5)/n];
    const c=[m[0]+(cx-m[0])*.34,m[1]+(cy-m[1])*.34],s=size/2;
    panes.push([[c[0]-u[0]*s-u[1]*s*.6,c[1]-u[1]*s+u[0]*s*.6],[c[0]+u[0]*s-u[1]*s*.6,c[1]+u[1]*s+u[0]*s*.6],[c[0]+u[0]*s+u[1]*s*.6,c[1]+u[1]*s-u[0]*s*.6],[c[0]-u[0]*s+u[1]*s*.6,c[1]-u[1]*s-u[0]*s*.6]]);
   }
  }
 }
 const ops=[];
 if(panes.length)ops.push({layer:LAYERS.roofDetail,kind:'polygons',fill:style.night.window,minPx:.35,source:{rings:panes,origin}});
 return ops;
}

/* The castle's buildings that stand behind battlements. */
const BATTLEMENTED=new Set(['keep','tower','gatehouse']);

/* A roof's battlements: merlons (squares 0.7 m across, 1.5 m apart) along each side of
   its outline, a little inside it, and the wall-walk a metre in. Chunk-relative rings. */
function battlements(ring,merlons,walks){
 let cx=0,cy=0;
 for(const p of ring){cx+=p[0];cy+=p[1];}
 cx/=ring.length;cy/=ring.length;
 const inset=(p,d)=>{const dx=cx-p[0],dy=cy-p[1],l=Math.hypot(dx,dy)||1;return [p[0]+dx/l*Math.min(d,l*.4),p[1]+dy/l*Math.min(d,l*.4)];};
 walks.push([...ring.map(p=>inset(p,1.1)),inset(ring[0],1.1)]);
 for(let k=0;k<ring.length;k++){
  const a=inset(ring[k],.45),b=inset(ring[(k+1)%ring.length],.45),L=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(L<1)continue;
  const u=[(b[0]-a[0])/L,(b[1]-a[1])/L],v=[-u[1],u[0]],n=Math.max(1,Math.floor(L/1.5)),s=.35;
  for(let j=0;j<n;j++){
   const m=[a[0]+u[0]*L*(j+.5)/n,a[1]+u[1]*L*(j+.5)/n];
   merlons.push([[m[0]-u[0]*s-v[0]*s,m[1]-u[1]*s-v[1]*s],[m[0]+u[0]*s-v[0]*s,m[1]+u[1]*s-v[1]*s],[m[0]+u[0]*s+v[0]*s,m[1]+u[1]*s+v[1]*s],[m[0]-u[0]*s+v[0]*s,m[1]-u[1]*s+v[1]*s]]);
  }
 }
}

/**
 * The climate a recipe's roofs are built for, read from the same climate its country is
 * farmed in (cartovox-city-art-vegetation.js farmingFor), so a town's roofs and fields
 * agree: 'hot' (the desert, and anywhere 22 degrees or warmer), 'tropical', 'warm' (the
 * vineyards' and olive groves' country), 'cold' (the tundra, a year's mean of 5 degrees
 * or under, high mountains) or 'temperate'. Before, a mountain fortress farmed as cold
 * country was roofed in tile, a town among olive groves in slate and thatch, and a
 * tropical town in a desert's tile and plaster with no thatch.
 */
export function climateOf(recipe){
 const t=Number(recipe?.settlement?.temperature);
 switch(farmingFor({recipe})){
  case 'desert':return 'hot';
  case 'tropical':return 'tropical';
  case 'cold':case 'tundra':return 'cold';
  case 'mediterranean':return t>=22?'hot':'warm';
  default:return t>=22?'hot':'temperate';
 }
}

/** Material weights by ward in a temperate place: [tile, slate, thatch, shingle]. */
const WARD_WEIGHTS={
 slum:[.1,0,.7,.2],toft:[.1,0,.65,.25],farm:[.15,0,.6,.25],suburb:[.45,.1,.3,.15],
 residential:[.55,.15,.18,.12],craft:[.55,.12,.18,.15],docks:[.5,.3,.05,.15],warehouse:[.5,.35,0,.15],market:[.6,.2,.05,.15],
 townhouse:[.4,.55,0,.05],gentry:[.3,.65,0,.05],manor:[.3,.65,0,.05],civic:[.3,.7,0,0],university:[.35,.65,0,0],
 temple:[.3,.7,0,0],barracks:[.5,.5,0,0],industry:[.6,.3,0,.1],
 tannery:[.45,.05,.3,.2],smithy:[.6,.25,0,.15],shambles:[.6,.15,.1,.15],guild:[.3,.7,0,0],
};

function pickWeighted(weights,u){
 let total=0;for(const w of weights)total+=w;
 let t=u*total;
 for(let i=0;i<weights.length;i++){t-=weights[i];if(t<0)return i;}
 return weights.length-1;
}

/**
 * A material index (into MATERIALS) for every building in a chunk, chosen once.
 * ctx: {climate, core: [x, y], reach} with reach the built radius in metres.
 */
export function chunkMaterials(chunk,ctx){
 const t=chunk.buildings,n=t.count,out=new Uint8Array(n);
 const mats=chunk.enums['buildings.material'],kinds=chunk.enums['buildings.kind'],roofs=chunk.enums['buildings.roof'];
 const wards=chunk.enums['blocks.ward'],[ox,oy]=chunk.origin,salt=hash32(...[...chunk.district].map(c=>c.charCodeAt(0)));
 const index=name=>MATERIALS.indexOf(name);
 const [cx,cy]=ctx.core||[0,0],reach=Math.max(100,ctx.reach||1000);
 for(let i=0;i<n;i++){
  const own=mats[t.material[i]];
  if(MATERIALS.includes(own)){out[i]=index(own);continue;}
  const kind=kinds[t.kind[i]],roof=roofs[t.roof[i]],h=hash32(salt,t.serial[i]);
  // A street was roofed by its builders a run at a time: most houses take their block's
  // draw, a third their own, so tile and slate lie in runs rather than a checkerboard.
  const lotOf=t.lot[i],blockOf=lotOf!==NONE?chunk.lots.block[lotOf]:NONE;
  const single=(h&0xffff)/65536,shared=blockOf!==NONE?(hash32(salt,0xb10c,chunk.blocks.serial[blockOf])&0xffff)/65536:single;
  const u=((h>>>20)&15)<11?shared:single;
  if(kind==='church'||kind==='abbey'){out[i]=index(h%3===0?'copper':'lead');continue;}
  if(kind==='stall'){out[i]=index('canvas');continue;}
  const lot=t.lot[i],block=lot!==NONE?chunk.lots.block[lot]:NONE,ward=block!==NONE?wards[chunk.blocks.ward[block]]:'residential';
  if(roof==='flat'){out[i]=index(ctx.flatPlaster?'plaster':ctx.climate==='hot'?'plaster':u<.7?'lead':'plaster');continue;}
  if(roof==='courtyard'){out[i]=index(ctx.climate==='hot'?'plaster':u<.55?'tile':'slate');continue;}
  if(ctx.climate==='hot'){out[i]=index(u<.82?'tile':'plaster');continue;}
  // The old core is roofed in tile and slate; thatch grows towards the edge of town.
  const a=t.offsets[i],x=t.coords[2*a]+ox-cx,y=t.coords[2*a+1]+oy-cy,r=Math.hypot(x,y)/reach;
  const w=[...(WARD_WEIGHTS[ward]||WARD_WEIGHTS.residential)];
  if(r<.35){w[1]+=w[2]*.8;w[2]*=.2;}
  else if(r>.75&&t.storeys[i]<=1){w[2]+=w[0]*.4;w[0]*=.6;}
  // Cold country roofs in slate and shingle that bear the snow; warm country in tile,
  // the olive and vine country's; the tropics in tile at the core and thatch round it.
  if(ctx.climate==='cold'){w[1]+=w[0]*.5;w[3]+=w[0]*.3+w[2]*.5;w[0]*=.2;w[2]*=.5;}
  else if(ctx.climate==='warm'){w[0]+=w[1]*.7+w[2]*.8+w[3]*.6;w[1]*=.3;w[2]*=.2;w[3]*=.4;}
  else if(ctx.climate==='tropical'){w[0]+=w[1]+w[3]*.7;w[2]*=1.5;w[1]=0;w[3]*=.3;}
  out[i]=index(['tile','slate','thatch','shingle'][pickWeighted(w,u)]);
 }
 return out;
}

/** The open courtyard of building i, in frame metres, or null. */
export function buildingHole(chunk,i){
 const holes=chunk.extra?.find?.(([name])=>name==='buildings.hole_offsets');
 const coords=chunk.extra?.find?.(([name])=>name==='buildings.hole_coords');
 if(!holes||!coords)return null;
 const offsets=holes[2], xy=coords[2], a=offsets[i], b=offsets[i+1];
 if(b-a<3)return null;
 const [ox,oy]=chunk.origin,out=[];
 for(let v=a;v<b;v++)out.push([xy[2*v]+ox,xy[2*v+1]+oy]);
 return out;
}

/** A building's outer ring, in frame metres. */
export function buildingRing(chunk,i){
 const t=chunk.buildings,[ox,oy]=chunk.origin,out=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)out.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 return out;
}

/** The ward of each building's block, as the block tint a 'tint' style paints it in. */
function wardOf(chunk,i){
 const lot=chunk.buildings.lot[i],block=lot!==NONE?chunk.lots.block[lot]:NONE;
 return block!==NONE?chunk.enums['blocks.ward'][chunk.blocks.ward[block]]:'residential';
}

/* The planes of one roof range, each with the outward direction it faces. */
function rangePlanes(cx,cy,w,d,u,v,form){
 const longU=w>=d,along=longU?u:v,across=longU?v:u,L=Math.max(w,d)/2,S=Math.min(w,d)/2;
 const P=(a,b)=>[cx+along[0]*a+across[0]*b,cy+along[1]*a+across[1]*b];
 const corners=[P(-L,-S),P(L,-S),P(L,S),P(-L,S)];
 if(form==='flat')return {planes:[],ridge:[],corners,along,L,S};
 if(form==='hip'||form==='courtyard'){
  const r=Math.max(0,L-S),r0=P(-r,0),r1=P(r,0);
  return {planes:[
   {ring:[corners[0],corners[1],r1,r0],dir:[-across[0],-across[1]]},
   {ring:[corners[3],corners[2],r1,r0],dir:across},
   {ring:[corners[0],r0,corners[3]],dir:[-along[0],-along[1]]},
   {ring:[corners[1],r1,corners[2]],dir:along},
  ],ridge:[[r0,r1],[corners[0],r0],[corners[3],r0],[corners[1],r1],[corners[2],r1]],corners,along,L,S};
 }
 const r0=P(-L,0),r1=P(L,0);
 return {planes:[
  {ring:[corners[0],corners[1],r1,r0],dir:[-across[0],-across[1]]},
  {ring:[r0,r1,corners[2],corners[3]],dir:across},
 ],ridge:[[r0,r1]],corners,along,L,S};
}

/* Where along its ridge a chimney stands, from the middle (0) to the gable (1): from
   CHIMNEY_AT to CHIMNEY_AT + CHIMNEY_SPREAD; and the half-length past which a house may
   have a stack at each end. */
const CHIMNEY_AT=.62,CHIMNEY_SPREAD=.2,CHIMNEY_PAIR_L=5;

// The ordering belongs to the house, never to the tile, zoom or camera.
// Turning up ruin keeps the same shells and exposes additional ones.
export const isRuin=(serial,amount)=>amount>0&&(hash32(serial,0xd3ca)>>>0)<amount*4294967296;

function ruins(chunk,fallen,style,full,ops){
 const walls=[],rubble=[],moss=[];
 for(const i of fallen){
  const ring=buildingRing(chunk,i);
  const seed=chunk.buildings.serial[i];
  for(let j=0;j<ring.length;j++){
   const [x,y]=ring[j],[u,v]=ring[(j+1)%ring.length],h=hash32(seed,j,741);
   const dx=u-x,dy=v-y,f=.35+(h&255)/640;
   walls.push(x,y,x+dx*f,y+dy*f);
   if(!full&&j%2)continue;
   const a=x+dx*f,b=y+dy*f;
   const size=.36+(h>>>8&255)/500;
   rubble.push([[a-size,b],[a,b-size],[a+size,b+size*.5],[a,b+size]]);
   if(full)rubble.push([[a+size,b-size],[a+size*2,b-size*.45],[a+size*1.4,b]]);
   if(h&0x10000)moss.push(x,y,.55+size*style.render.ruin);
  }
 }
 const layer=LAYERS.buildings;
 ops.push({layer,kind:'polygons',fill:mix(style.land,style.tree,.22),source:{chunk,cls:'buildings',items:Uint32Array.from(fallen)}},
  {layer,kind:'lines',stroke:mix(style.ink,style.land,.26),width:.7,minPx:.8,source:{segments:Float32Array.from(walls)}},
  {layer,kind:'polygons',fill:mix(style.ink,style.paper,.55),stroke:style.ink,width:.11,source:{rings:rubble}});
 if(moss.length)ops.push({layer,kind:'circles',fill:style.tree,alpha:.8,source:{points:Float32Array.from(moss)}});
}

/**
 * The operations for buildings `items` of an indexed chunk view at `lod`
 * ('buildings' or 'full'). ctx: {climate, core, reach, light}. `mpp`, the scale drawn at,
 * keeps the cast shadows short and light close up.
 */
export function paintBuildings(view,items,style,lod,ctx,mpp=null){
 const chunk=view.chunk,t=chunk.buildings,ops=[];
 if(!items.length)return ops;
 if(style.render?.ruin){
  const fallen=[],standing=[];
  for(const i of items)(isRuin(t.serial[i],style.render.ruin)?fallen:standing).push(i);
  if(fallen.length)ruins(chunk,fallen,style,lod==='full',ops);
  if(!standing.length)return ops;
  items=standing;
 }
 const art=view.art||(view.art={});
 if(!art.materials)art.materials=chunkMaterials(chunk,ctx);
 const forms=chunk.extra?.find(([name])=>name==='buildings.form')?.[2];
 const mats=art.materials,full=lod==='full',mode=style.buildings,origin=chunk.origin;
 const kinds=chunk.enums['buildings.kind'],roofs=chunk.enums['buildings.roof'];
 const source=list=>({chunk,cls:'buildings',items:Uint32Array.from(list)});
 const light=lightOf(ctx.light),SUN=light.toward,[castX,castY]=light.cast;

 // Cast shadows, longer for taller buildings. Close up the roofs read first: a shadow
 // casts no more than a few pixels past its building (about 3 for a cottage, 6 for a
 // tower) and grows lighter, so a street's roofs are not each doubled by a dark slab.
 // They fall away from the sun, and not at all when the view turns shadows off.
 if(mode!=='outline'&&light.shadows){
  const soft=Number.isFinite(mpp)?mpp<.25:full;
  if(soft)ops.push({layer:LAYERS.shadows,kind:'polygons',stroke:style.shadow,
   width:Math.min(1.2,4*(mpp||1)),alpha:.65,source:source(items)});
  const byStoreys=new Map();
  for(const i of items){const s=Math.min(6,Math.max(1,t.storeys[i]));(byStoreys.get(s)||byStoreys.set(s,[]).get(s)).push(i);}
  const alpha=Number.isFinite(mpp)?Math.max(.55,Math.min(1,.55+.45*mpp)):1;
  for(const [s,list] of byStoreys){
   let d=Math.min(9,1.1+s*1.25)*.7;
   if(Number.isFinite(mpp))d=Math.min(d,(2.5+.6*s)*mpp);
   const faces=source(list);
   // Soften the outer edge with three weighted sun distances. Reuse
   // the footprints. At block scale the penumbra is below one pixel.
   for(const [reach,share] of soft?[[1,.22],[.78,.38],[.53,.48]]:[[1,1]]){
    ops.push({layer:LAYERS.shadows,kind:'polygons',fill:style.shadow,offset:[d*reach*castX,d*reach*castY],
     alpha:alpha*share,source:faces});
   }
  }
 }

 // By night a house's lit windows: warm panes in its roof, about two in five lit.
 if(style.night)ops.push(...litWindows(chunk,items,style,full,origin));

 // The roof's own colour: by material, or by ward for a tinted style.
 const groups=new Map(),holes=[];
 const add=(key,i)=>(groups.get(key)||groups.set(key,[]).get(key)).push(i);
 for(const i of items){
  if(buildingHole(chunk,i)){holes.push(i);continue;}
  if(mode==='tint')add('w:'+wardOf(chunk,i),i);
  else if(mode==='outline'||mode==='wash')add('m:'+(kinds[t.kind[i]]==='church'||kinds[t.kind[i]]==='abbey'?'church':'house'),i);
  // Three tones of each material, by the house: old tiles and new, weathered slate.
  else add('m:'+MATERIALS[mats[i]]+'|'+hash32(t.serial[i],0x70e)%3,i);
 }
 const lineWidth=full?.3:.22;
 for(const [key,list] of groups){
  const name=key.slice(2);
  let fill,stroke;
  if(mode==='tint'){const tint=style.wards[name]||style.lot;fill=darker(tint,.16);stroke=darker(tint,.5);}
  else if(mode==='outline'){fill=name==='church'?mix(style.roof,style.ink,.25):style.roof;stroke=style.ink;}
  else if(mode==='wash'){fill=name==='church'?mix(style.mass,style.ink,.35):style.mass;stroke=style.ink;}
  else{
   const [material,tone]=name.split('|'),m=style.materials[material]||style.materials.thatch;
   fill=tone==='1'?darker(m.base,.08):tone==='2'?mix(m.base,'#fff4dc',.1):m.base;stroke=mix(m.line,style.ink,.5);
  }
  ops.push({layer:LAYERS.buildings,kind:'polygons',fill,stroke,width:lineWidth,minPx:.5,legend:mode==='roofs'?'roof:'+name.split('|')[0]:'buildings',source:source(list)});
 }
 for(const i of holes){
  let fill,stroke;
  if(mode==='tint'){const tint=style.wards[wardOf(chunk,i)]||style.lot;fill=darker(tint,.16);stroke=darker(tint,.5);}
  else if(mode==='outline'){fill=style.roof;stroke=style.ink;}
  else if(mode==='wash'){fill=style.mass;stroke=style.ink;}
  else{const m=style.materials[MATERIALS[mats[i]]]||style.materials.thatch;fill=m.base;stroke=mix(m.line,style.ink,.5);}
  ops.push({layer:LAYERS.buildings,kind:'polygons',fill,stroke,width:lineWidth,minPx:.5,
   source:{rings:[buildingRing(chunk,i)]},holes:[buildingHole(chunk,i)]});
 }

 // Planes, ridges, domes and chimneys, from each building's roof ranges.
 const directions=full&&ctx.ink?[]:null;
 const tones=Array.from({length:13},()=>[]),dark=[],ridges=[],domes=[],ribs=[],chimneys=[],chimneyShadows=[],merlons=[],walks=[];
 const textures=new Map();
 for(const i of items){
  const angle=t.angle[i],u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
  const form=roofs[t.roof[i]],kind=kinds[t.kind[i]],h=hash32(t.serial[i],0x5eed);
  let best=null;
  for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++){
   const cx=t.ranges[4*r],cy=t.ranges[4*r+1],w=t.ranges[4*r+2],d=t.ranges[4*r+3];
   const planes=rangePlanes(cx,cy,w,d,u,v,form);
   // The round house has a single circular eave. Shade to its real
   // perimeter in chunk coordinates, never the corners of its range.
   const shape=forms&&chunk.enums['buildings.form']?.[forms[i]];
   if((shape==='round-hut'||shape==='warped')&&form!=='flat'){
    const count=t.offsets[i+1]-t.offsets[i];
    const at=j=>{const k=2*(t.offsets[i]+j%count);return [t.coords[k],t.coords[k+1]];};
    planes.ridge=[];
    planes.planes=Array.from({length:count},(_,j)=>{
     const a=at(j),b=at(j+1);
     return {ring:[a,b,[cx,cy]],dir:[(a[0]+b[0]-2*cx)/w,(a[1]+b[1]-2*cy)/d]};
    });
   }
   if(!best||w*d>best.area)best={...planes,cx,cy,area:w*d};
   for(const plane of planes.planes){
    const k=plane.dir[0]*SUN[0]+plane.dir[1]*SUN[1];
    // Bucket by incidence, once per plane. Keep pen hatching on the
    // same shaded slopes, independent of colour and print resolution.
    if(directions&&k<-.3){dark.push(plane.ring);directions.push(plane.dir);}
    if(full||k<-.12)tones[Math.max(0,Math.min(12,Math.round(6+6*k)))].push(plane.ring);
   }
   if(full)for(const line of planes.ridge)ridges.push(line);
  }
  if(!best)continue;
  if(full&&style.textures.roofs&&mode==='roofs'){
   const m=style.materials[MATERIALS[mats[i]]]||style.materials.thatch;
   // Courses run along the ridge: one operation per material and 15° of ridge bearing.
   const bearing=Math.atan2(best.along[1],best.along[0]),bucket=((Math.round(bearing/(Math.PI/12))%12)+12)%12;
   const key=m.texture+'|'+bucket;
   (textures.get(key)||textures.set(key,{texture:m.texture,angle:bucket*Math.PI/12,list:[]}).get(key)).list.push(i);
  }
  if(full&&(kind==='church'||kind==='abbey')&&form!=='flat'){
   const r=best.S*.85,at=[best.cx+best.along[0]*(best.L-r*.9),best.cy+best.along[1]*(best.L-r*.9)];
   domes.push(at[0],at[1],r);
   for(let k=0;k<8;k++){const a=k*Math.PI/4;ribs.push([at,[at[0]+Math.cos(a)*r,at[1]+Math.sin(a)*r]]);}
  }
  // A castle's keep, towers and gatehouses are roofed flat behind battlements: a parapet
  // of merlons round the edge of the roof and the wall-walk inside it.
  if(full&&form==='flat'&&BATTLEMENTED.has(kind)){
   const ring=[];
   for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v],t.coords[2*v+1]]);
   battlements(ring,merlons,walks);
  }
  if(full&&kind==='house'&&form!=='flat'&&h%3===0&&best.L>2.5){
   // A chimney stack stands towards a gable end, on the ridge or a little down one slope,
   // turned with the house; a long house has one at each end. One square at the
   // middle of every roof read as a map's pin.
   const side=(h>>4)%2?1:-1,across=[-best.along[1],best.along[0]],s=.45;
   const ends=best.L>CHIMNEY_PAIR_L&&(h>>6)%2?[side,-side]:[side];
   for(const end of ends){
    const k=end*best.L*(CHIMNEY_AT+((h>>8)&7)/7*CHIMNEY_SPREAD),off=((h>>12)%3-1)*best.S*.28;
    const c=[best.cx+best.along[0]*k+across[0]*off,best.cy+best.along[1]*k+across[1]*off];
    const sq=(dx,dy)=>[[-s,-s],[s,-s],[s,s],[-s,s]].map(([a,b])=>[c[0]+best.along[0]*a+across[0]*b+dx,c[1]+best.along[1]*a+across[1]*b+dy]);
    if(light.shadows)chimneyShadows.push(sq(.7*castX,.7*castY));
    chimneys.push(sq(0,0));
   }
  }
 }
 const rings=list=>({rings:list,origin});
 const shadeLayer=full?LAYERS.roofs:LAYERS.buildings;
 if(mode!=='outline'){
  const strength=mode==='tint'?.5:1;
  tones.forEach((planes,i)=>{
   if(!planes.length)return;
   const incidence=(i-6)/6,shade=.1-incidence*.25;
   const colour=shade>0?style.relief.shadow:style.relief.light;
   ops.push({layer:shadeLayer,kind:'polygons',fill:rgba(colour,Math.abs(shade)*strength),source:rings(planes)});
  });
 }
 if(full){
  for(const {texture,angle,list} of textures.values())ops.push({layer:LAYERS.roofDetail,kind:'polygons',texture,textureAngle:angle,source:source(list)});
  if(directions?.length)ops.push({layer:LAYERS.roofDetail,kind:'polygons',source:rings(dark),pen:{hatch:{by:'roof',directions}}});
  if(mode==='wash'&&!directions)ops.push({layer:LAYERS.roofDetail,kind:'polygons',texture:'hatch',textureAngle:0,source:source(items)});
  if(ridges.length)ops.push({layer:LAYERS.roofDetail,kind:'lines',stroke:style.ink,width:.2,minPx:.4,alpha:mode==='outline'?.35:.5,cap:'round',source:rings(ridges)});
  if(chimneys.length){
   if(chimneyShadows.length)ops.push({layer:LAYERS.roofDetail,kind:'polygons',fill:style.shadow,source:rings(chimneyShadows)});
   ops.push({layer:LAYERS.roofDetail,kind:'polygons',fill:mix(style.stone,style.roof,.3),stroke:style.ink,width:.12,minPx:.3,source:rings(chimneys)});
  }
  if(merlons.length){
   ops.push({layer:LAYERS.roofDetail,kind:'lines',stroke:style.ink,width:.12,minPx:.3,alpha:.45,source:rings(walks)});
   ops.push({layer:LAYERS.roofDetail,kind:'polygons',fill:mix(style.stone,style.paper,.25),stroke:style.ink,width:.07,minPx:.25,source:rings(merlons)});
  }
  if(domes.length){
   const m=style.materials.copper,lead=style.materials.lead;
   ops.push({layer:LAYERS.roofDetail,kind:'circles',fill:mode==='roofs'?mix(m.base,lead.base,.4):style.roof,stroke:style.ink,width:.25,minPx:.4,legend:'landmark',source:{points:Float32Array.from(domes),origin}});
   ops.push({layer:LAYERS.roofDetail,kind:'lines',stroke:style.ink,width:.12,minPx:.3,alpha:.6,source:rings(ribs)});
  }
 }
 return ops;
}
