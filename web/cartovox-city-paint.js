/* SPDX-License-Identifier: MIT
 * CartoVox city paint operations (Delta V15): the one art language every city sink
 * draws from. paint() turns a district's features into a short list of operations; the
 * canvas sink here draws them on a tile, and the SVG and PDF sinks
 * (cartovox-city-art-svg.js, -art-pdf.js) write the same list, so a tile and an export
 * carry identical art.
 *
 * An operation is {layer, kind, fill?, stroke?, width?, minPx?, cap?, alpha?, source}
 * with, since Phase 1, the optional fields
 *   texture, textureAngle  a pattern (cartovox-city-art-textures.js) filling a polygon or
 *                          stroking a line, its x axis turned by textureAngle;
 *   offset [dx, dy]        the geometry shifted, in metres (cast shadows);
 *   clip                   a stroke kept inside its own polygons (water towards the shore);
 *   legend                 the map-key entry the operation stands for.
 * Kinds: 'polygons', 'lines', 'ridges' (Phase 0), 'circles' (source points [x, y, r]),
 * 'symbols' ({symbol, sizePx}, source points [x, y]), 'text' ({items}), 'image'
 * ({raster: {width, height, data, box}}) and 'paper' ({texture}, the whole box in screen
 * pixels). width is in metres on the ground; minPx keeps a line visible when zoomed out.
 * source is {chunk, cls, items} (feature indices into a decoded chunk), or {rings},
 * {segments} (Float32Array x0, y0, x1, y1, ...) or {points}, each in frame metres or,
 * with `origin`, relative to it.
 */
import {query} from './cartovox-city-index.js';
import {glyphsAlong} from './cartovox-city-labels.js';
import {STYLES as ART_STYLES,STYLE_IDS as ART_STYLE_IDS,LAYERS as ART_LAYERS,styleFor,darker,mix,hash32} from './cartovox-city-art-styles.js';
import {texture} from './cartovox-city-art-textures.js';
import {paintBuildings,isRuin} from './cartovox-city-art-roofs.js';
import {blockGreenery,yardTrees} from './cartovox-city-art-vegetation.js';
import {treeOps,climateStyle} from './cartovox-city-art-ground.js';
import {chunkHarbour,harbourOps} from './cartovox-city-art-works.js';
export {paintGround} from './cartovox-city-art-ground.js';

/** Level of detail by metres per pixel. The plan's zoom bands (§5.4) by scale rather than
    by tile zoom, because a city's z0 is as wide as the city. */
export const LOD=[
 {id:'overview',minMpp:3},
 {id:'blocks',minMpp:1},
 {id:'buildings',minMpp:.3},
 {id:'full',minMpp:0},
];
export function lodFor(mpp){return LOD.find(band=>mpp>=band.minMpp).id;}

/** Live view only. The mean pitch in metres is the square root of the
    area per building. Labels and printed sheets retain their own scale. */
export function detailFor({mpp,dpr=1,density}){
 const scale=mpp/dpr;
 if(!density)return lodFor(scale);
 if(1000/Math.sqrt(density)>=2.5*scale)return scale<.3?'full':'buildings';
 return scale>=3?'overview':'blocks';
}

export const LAYERS=ART_LAYERS;
export const STYLES=ART_STYLES;
export const STYLE_IDS=ART_STYLE_IDS;

const BLOCK_TEXTURE={guild:'flags',smithy:'dirt',tannery:'dirt',market:'flags',temple:'flags',civic:'flags',university:'flags',docks:'flags',warehouse:'flags',green:'grass',park:'grass',cemetery:'grass',garden:'garden',estate:'garden',slum:'dirt',toft:'dirt',farm:'dirt'};
const PAVED=new Set(['royal','main','town']);

function enumCode(chunk,key,value){return chunk.enums[key].indexOf(value);}

/* Circles [x, y, r, ...] widened by `by` metres. */
function grow(points,by){const out=Float32Array.from(points);for(let k=2;k<out.length;k+=3)out[k]+=by;return out;}

/**
 * The corners where two or more of a chunk's streets (`items`) end together: a disc at
 * each, as wide as the second widest street ending there (chunk-relative [x, y, r, ...]).
 */
function streetJoints(chunk,items){
 const t=chunk.streets,ends=new Map();
 const add=(v,i)=>{
  const key=`${Math.round(t.coords[2*v]*10)},${Math.round(t.coords[2*v+1]*10)}`;
  let end=ends.get(key);
  if(!end)ends.set(key,end={x:t.coords[2*v],y:t.coords[2*v+1],widths:[]});
  end.widths.push(t.width[i]);
 };
 for(const i of items){
  if(t.offsets[i+1]-t.offsets[i]<2)continue;
  add(t.offsets[i],i);add(t.offsets[i+1]-1,i);
 }
 const points=[];
 for(const end of ends.values()){
  if(end.widths.length<2)continue;
  points.push(end.x,end.y,Math.max(1,Math.round(end.widths.sort((a,b)=>b-a)[1]*2)/2)/2);
 }
 return Float32Array.from(points);
}

/** The lamps along a chunk's high and main streets, 24 m apart: [x, y, r, ...] with r
    the pool of light's radius. Chunk-relative. */
function streetLamps(chunk,visible,spacing=24,benches=null){
 if(!spacing)return new Float32Array();
 const t=chunk.streets,classes=chunk.enums['streets.class'],roles=chunk.enums['streets.role'],out=[];
 for(let i=0;i<t.count;i++){
  if(visible&&!visible('streets',i))continue;
  const cls=classes[t.class[i]],role=roles[t.role[i]];
  if(!['royal','main','town'].includes(cls)||role==='approach')continue;
  let carry=spacing/2;
  for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
   const ax=t.coords[2*v],ay=t.coords[2*v+1],bx=t.coords[2*v+2],by=t.coords[2*v+3],L=Math.hypot(bx-ax,by-ay);
   for(;carry<=L;carry+=spacing){
    const f=carry/L,x=ax+(bx-ax)*f,y=ay+(by-ay)*f,r=cls==='town'?4.5:6;
    // Preserve the original light pools in automatic mode. Explicit
    // furniture stands at the kerb, with benches on the opposite side.
    if(!benches||!L){out.push(x,y,r);continue;}
    const u=(bx-ax)/L,v=(by-ay)/L,edge=Math.max(0,t.width[i]/2-.65);
    out.push(x-v*edge,y+u*edge,r);
    if(role==='bridge'||carry<3||L-carry<3||edge<2)continue;
    const a=x+v*edge,b=y-u*edge;
    benches.push(a-u,b-v,a+u,b+v);
   }
   carry-=L;
  }
 }
 return Float32Array.from(out);
}

/** Steps across every stepped street: short rungs, a metre apart. Chunk-relative. */
function stepRungs(chunk,visible){
 const t=chunk.streets,out=[];
 for(let i=0;i<t.count;i++){
  if(visible&&!visible('streets',i))continue;
  if(!(t.flags[i]&1))continue;
  const half=t.width[i]/2;
  for(let v=t.offsets[i];v+1<t.offsets[i+1];v++){
   const ax=t.coords[2*v],ay=t.coords[2*v+1],bx=t.coords[2*v+2],by=t.coords[2*v+3],l=Math.hypot(bx-ax,by-ay);
   if(!l)continue;
   const ux=(bx-ax)/l,uy=(by-ay)/l;
   for(let s=.5;s<l;s+=1.1){const x=ax+ux*s,y=ay+uy*s;out.push(x-uy*half,y+ux*half,x+uy*half,y-ux*half);}
  }
 }
 return Float32Array.from(out);
}

/**
 * What stands in the middle of each market square of a chunk: a fountain or a market
 * cross, chosen by the block's serial so it never changes between tiles, at the square's
 * centre (its vertices' mean, when that lies inside it). [{block, at, kind}], chunk-relative.
 */
function squareMonuments(chunk){
 const t=chunk.blocks,market=chunk.enums['blocks.ward'].indexOf('market'),out=[];
 if(market<0)return out;
 for(let i=0;i<t.count;i++){
  if(t.ward[i]!==market)continue;
  const a=t.offsets[i],b=t.offsets[i+1],ring=[];
  for(let v=a;v<b;v++)ring.push([t.coords[2*v],t.coords[2*v+1]]);
  let s=0;for(let k=0;k<ring.length;k++){const p=ring[k],q=ring[(k+1)%ring.length];s+=p[0]*q[1]-q[0]*p[1];}
  if(Math.abs(s)/2<150)continue;
  const at=[ring.reduce((n,p)=>n+p[0],0)/ring.length,ring.reduce((n,p)=>n+p[1],0)/ring.length];
  let inside=false;
  for(let k=0,j=ring.length-1;k<ring.length;j=k++){const p=ring[k],q=ring[j];if((p[1]>at[1])!==(q[1]>at[1])&&at[0]<(q[0]-p[0])*(at[1]-p[1])/(q[1]-p[1])+p[0])inside=!inside;}
  if(!inside)continue;
  out.push({block:i,at,kind:(Math.imul(t.serial[i]+1,0x9e3779b1)>>>16)%2?'fountain':'cross'});
 }
 return out;
}

/* Date palms' dark crowns, as the desert's fields draw them (paintGround). */
// Date palms keep their crowns the year round: no season's blossom or turning leaves.
const palmStyle=style=>({...style,tree:mix(style.tree,style.treeDark,.45),treeTints:null});

/* A desert town's yard trees: those near water, and one in four of the rest, chosen by
   where the tree stands so a tile and an export keep the same ones. */
function oasisYards(trees,origin,field){
 const out=[];
 for(let k=0;k<trees.length;k+=3){
  const x=trees[k]+origin[0],y=trees[k+1]+origin[1];
  const wet=!!field&&[[0,0],[OASIS_M,0],[-OASIS_M,0],[0,OASIS_M],[0,-OASIS_M]].some(([dx,dy])=>field.isWet([x+dx,y+dy]));
  if(wet||(hash32(Math.round(x*4),Math.round(y*4))&0xffff)/65536<DRY_YARD_SHARE)out.push(trees[k],trees[k+1],trees[k+2]);
 }
 return Float32Array.from(out);
}

/**
 * The operations for one district inside `box` [x0, y0, x1, y1] (frame metres).
 * view is an indexed chunk (cartovox-city-index.js). extra (optional): {field, ctx:
 * {climate, core, reach}, mpp, planned} for docks against the water, roof materials by
 * place, and whether the city has a network chunk of its own (`planned`: then only that
 * chunk's roads are drawn from afar).
 */
/* Is a chunk a village's: a green among its blocks, or farmsteads and cottages alone (a
   hamlet)? A town has its market instead, and a city's farmland its farms. */
function villageChunk(chunk){
 const wards=chunk.enums['blocks.ward'],used=new Set();
 for(let i=0;i<chunk.blocks.count;i++)used.add(wards[chunk.blocks.ward[i]]);
 return used.has('green')||used.size>0&&[...used].every(w=>w==='toft'||w==='residential');
}

/* A desert town's open ground is earth, not grass: its greens, churchyards and cottage
   plots are drawn as beaten earth, its gardens kept as plots. */
const DESERT_TEXTURE={green:'dirt',cemetery:'dirt',toft:'dirt'};

/* A desert town's yard trees: palms, in a yard within this many metres of water, and in
   one yard in this many elsewhere. */
const OASIS_M=60,DRY_YARD_SHARE=.25;

export function paint(view,styleId,lod,box,extra={}){
 const farming=extra.ctx?.farming||'temperate',desert=farming==='desert';
 const chunk=view.chunk,ops=[],art=view.art||(view.art={});
 const setting=key=>chunk.extra?.find(([name])=>name===key)?.[2][0];
 const surface=setting('cobbles'),spacing=setting('lampSpacing'),planting=(setting('yardPlanting')??100)/100;
 const base=climateStyle(styleFor(styleId),farming);
 const style=surface==null?base:{...base,road:mix(base.road,surface?base.stone:base.track,.55)};
 const [x0,y0,x1,y1]=box,origin=chunk.origin;
 const items=cls=>{
  const list=query(view,cls,x0,y0,x1,y1);
  return extra.visible?list.filter(i=>extra.visible(cls,i)):list;
 };
 const overview=lod==='overview',close=lod==='buildings'||lod==='full',full=lod==='full';
 const shanty=String(chunk.district||'').startsWith('shanty');
 const buildingsOnly=shanty&&!close;
 const blocks=items('blocks');
 if(blocks.length){
  // Blocks grouped by tint: one fill per colour, not one per block.
  const groups=new Map(),detail=new Map();
  const wards=chunk.enums['blocks.ward'];
  // A village's cottages stand in gardens and paddocks, not on a town's yards: its house
  // blocks take the crofts' green, and their grass.
  if(art.village===undefined)art.village=villageChunk(chunk);
  for(const i of blocks){
   const ward=wards[chunk.blocks.ward[i]],cottages=art.village&&ward==='residential';
   const tint=cottages?mix(style.wards.residential||style.lot,style.wards.toft||style.lot,.75):style.wards[ward]||style.lot;
   const fill=overview?mix(tint,style.mass,.35):lod==='blocks'?mix(tint,style.mass,.3):tint;
   (groups.get(fill)||groups.set(fill,{ward,list:[]}).get(fill)).list.push(i);
   const tex=close&&style.textures.ground?(desert?(cottages?'dirt':DESERT_TEXTURE[ward]||BLOCK_TEXTURE[ward]):cottages?'grass':BLOCK_TEXTURE[ward])||(full?'dirt':null):null;
   if(tex)(detail.get(tex)||detail.set(tex,[]).get(tex)).push(i);
  }
  for(const [fill,{ward,list}] of groups){
   const source={chunk,cls:'blocks',items:Uint32Array.from(list)};
   ops.push({layer:LAYERS.blocks,kind:'polygons',fill,stroke:overview?null:darker(fill,.22),width:.4,minPx:.35,alpha:1,legend:'ward:'+ward,source});
  }
  for(const [tex,list] of detail)ops.push({layer:LAYERS.blockDetail,kind:'polygons',texture:tex,alpha:tex==='dirt'?.5:1,source:{chunk,cls:'blocks',items:Uint32Array.from(list)}});
  if(style.textures.hatch&&!close)ops.push({layer:LAYERS.blockDetail,kind:'polygons',texture:'hatch-coarse',source:{chunk,cls:'blocks',items:blocks}});
  if(close){
   // A fountain or a market cross in the middle of each market square.
   if(!art.monuments)art.monuments=squareMonuments(chunk);
   const m=art.monuments,inBox=new Set(blocks),basins=[],spouts=[],steps=[],shafts=[];
   for(const s of m)if(inBox.has(s.block)){
    const [x,y]=s.at;
    if(s.kind==='fountain'){basins.push(x,y,2.4);spouts.push(x,y,.7);continue;}
    for(const h of [1.6,1.05])steps.push([[x-h,y-h],[x+h,y-h],[x+h,y+h],[x-h,y+h]]);
    shafts.push([[x,y-1.5],[x,y+1.5]],[[x-1,y-.6],[x+1,y-.6]]);
   }
   if(basins.length){
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.stone,stroke:style.ink,width:.3,minPx:.4,source:{points:Float32Array.from(basins),origin}});
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.water,stroke:style.ink,width:.15,minPx:.3,source:{points:Float32Array.from(basins.map((v,i)=>i%3===2?v-.55:v)),origin}});
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.stone,stroke:style.ink,width:.12,minPx:.3,source:{points:Float32Array.from(spouts),origin}});
   }
   if(steps.length){
    ops.push({layer:LAYERS.symbols,kind:'polygons',fill:style.stone,stroke:style.ink,width:.15,minPx:.3,source:{rings:steps,origin}});
    ops.push({layer:LAYERS.symbols,kind:'lines',stroke:style.ink,width:.35,minPx:.6,cap:'round',source:{rings:shafts,origin}});
   }
  }
  if(!overview){
   // Park paths, trees, orchards and headstones in the green blocks.
   if(!art.green)art.green=blockGreenery(chunk);
   const g=art.green,paths=[],stones=[];
   let count=0;
   for(const i of blocks)count+=g.offsets[i+1]-g.offsets[i];
   const trees=new Float32Array(count*3);
   let k=0;
   for(const i of blocks){
    trees.set(g.trees.subarray(g.offsets[i]*3,g.offsets[i+1]*3),k);k+=(g.offsets[i+1]-g.offsets[i])*3;
    // Appended one by one: a cemetery district's headstones overflow a spread's arguments.
    if(g.paths.has(i))for(const path of g.paths.get(i))paths.push(path);
    if(g.stones.has(i))for(const v of g.stones.get(i))stones.push(v);
   }
   if(paths.length){
    ops.push({layer:LAYERS.blockDetail,kind:'lines',stroke:style.road,width:3,minPx:.6,cap:'round',source:{rings:paths,origin}});
    if(full&&style.textures.ground)ops.push({layer:LAYERS.blockDetail,kind:'lines',texture:'dirt',width:3,cap:'round',source:{rings:paths,origin}});
   }
   if(stones.length&&close)ops.push({layer:LAYERS.blockDetail,kind:'circles',fill:mix(style.stone,style.ink,.3),source:{points:Float32Array.from(stones),origin}});
   ops.push(...treeOps(desert?palmStyle(style):style,trees,origin,lod,extra.ctx?.light,extra.mpp));
  }
 }
 if(close){
  const lots=items('lots');
  if(lots.length)ops.push({layer:LAYERS.lots,kind:'polygons',stroke:style.ink,width:.15,minPx:.3,alpha:.16,source:{chunk,cls:'lots',items:lots}});
 }
 if(!overview){
  // A village's crofts, the long back plots behind its farmhouses, are hedged as its
  // fields are: without them a croft block read as an empty yard with a house in it.
  const toft=chunk.enums['blocks.ward'].indexOf('toft'),lots=toft<0?[]:items('lots').filter(i=>{const b=chunk.lots.block[i];return b<chunk.blocks.count&&chunk.blocks.ward[b]===toft;});
  if(lots.length)ops.push({layer:LAYERS.lots,kind:'polygons',stroke:style.hedge,width:1.1,minPx:.4,alpha:.7,source:{chunk,cls:'lots',items:Uint32Array.from(lots)}});
 }
 const streets=buildingsOnly?[]:items('streets');
 if(streets.length){
  const classes=chunk.enums['streets.class'],roles=chunk.enums['streets.role'];
  const major=new Set(['royal','main'].map(name=>classes.indexOf(name)).filter(c=>c>=0));
  const bridge=enumCode(chunk,'streets.role','bridge'),quay=enumCode(chunk,'streets.role','quay'),approach=enumCode(chunk,'streets.role','approach');
  const groups=new Map(),quays=[],tracks=[];
  // From afar a city is its high roads, ring roads and bridges: the network's lines. A
  // district's own main streets wander and are left for a closer look.
  const network=chunk.district==='arterials';
  for(const i of streets){
   if(approach>=0&&chunk.streets.role[i]===approach){tracks.push(i);continue;}
   const isMajor=major.has(chunk.streets.class[i])||chunk.streets.role[i]===bridge;
   if(overview&&(network?!isMajor&&classes[chunk.streets.class[i]]!=='town':extra.planned?chunk.streets.role[i]!==bridge:!isMajor))continue;
   if(chunk.streets.role[i]===quay)quays.push(i);
   // Widths to the half metre, so a tile strokes a handful of groups.
   const width=Math.max(1,Math.round(chunk.streets.width[i]*2)/2);
   const paved=surface??(PAVED.has(classes[chunk.streets.class[i]])||roles[chunk.streets.role[i]]==='quay'||roles[chunk.streets.role[i]]==='bridge');
   const key=`${width}|${isMajor?1:0}|${paved?1:0}`;
   (groups.get(key)||groups.set(key,{width,isMajor,paved,list:[]}).get(key)).list.push(i);
  }
  if(quays.length&&!overview){
   const source={chunk,cls:'streets',items:Uint32Array.from(quays)};
   const w=Math.max(...quays.map(i=>chunk.streets.width[i]));
   ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.ink,width:w+5,minPx:2,cap:'butt',source});
   ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.stone,width:w+4,minPx:1.4,cap:'butt',legend:'quays',source});
  }
  if(tracks.length){
   // The roads in, out over the fields: country roads of beaten earth, narrower than
   // the town's streets and with no kerb, not pale paved lines across the farmland.
   // Drawn before the streets, which cover their square ends where they meet them.
   const source={chunk,cls:'streets',items:Uint32Array.from(tracks)};
   // A soft edge under the earth, so the road reads across pale fields at any scale.
   ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:mix(style.track,style.ink,.45),width:5,minPx:close?1.6:3.6,cap:'butt',alpha:.5,source});
   ops.push({layer:LAYERS.streets,kind:'lines',stroke:style.track,width:3.5,minPx:close?1.1:2.4,cap:'butt',alpha:.95,legend:'roads',source});
   if(full&&style.textures.ground)ops.push({layer:LAYERS.streetDetail,kind:'lines',texture:'dirt',width:3.5,cap:'butt',alpha:.6,source});
  }
  // A street ends square: where it meets another its end lies on that street's middle,
  // under its paving, and a lane that stops at a square stops at its edge. A round end
  // stood out past a narrower street it met, or into the square, as a blob. Where
  // street ends share a corner, a disc as wide as the second widest of them closes the
  // wedge two square ends would leave, and no wider than the streets it joins.
  const joints=streetJoints(chunk,[...groups.values()].flatMap(g=>g.list));
  for(const {width,isMajor,paved,list} of groups.values()){
   const source={chunk,cls:'streets',items:Uint32Array.from(list)};
   if(overview){
    // Drawn boldly: a dark casing and a light road at least three and two pixels wide.
    const high=width>=12;
    ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.ink,width:width+4,minPx:isMajor?(high?4:3.2):1.8,cap:'butt',alpha:isMajor?.9:.55,source});
    ops.push({layer:LAYERS.streets,kind:'lines',stroke:style.road,width,minPx:isMajor?(high?2.4:1.8):.9,cap:'butt',legend:'arterials',source});
    continue;
   }
   if(close)ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.roadEdge,width:width+.8,minPx:1.5,cap:'butt',alpha:.7,source});
   ops.push({layer:LAYERS.streets,kind:'lines',stroke:style.road,width,minPx:isMajor?1.1:.75,cap:'butt',legend:isMajor?'arterials':'streets',source});
   if(full&&style.textures.ground)ops.push({layer:LAYERS.streetDetail,kind:'lines',texture:paved?'cobbles':'dirt',width,cap:'butt',alpha:paved?1:.7,source});
  }
  if(joints.length){
   const origin=chunk.origin,at=pts=>({points:pts,origin});
   // As wide on screen as the narrowest street drawn (their least widths in pixels).
   if(overview){
    ops.push({layer:LAYERS.streetCasing,kind:'circles',fill:style.ink,alpha:.55,minPx:1.8,source:at(grow(joints,2))});
    ops.push({layer:LAYERS.streets,kind:'circles',fill:style.road,minPx:.9,source:at(joints)});
   }else{
    if(close)ops.push({layer:LAYERS.streetCasing,kind:'circles',fill:style.roadEdge,alpha:.7,minPx:1.5,source:at(grow(joints,.4))});
    // No paving of their own: drawn over the streets' it doubled it in a ring.
    ops.push({layer:LAYERS.streets,kind:'circles',fill:style.road,minPx:.75,source:at(joints)});
   }
  }
  // By night the lamps of the town's main streets, a pool of light every 24 m.
  if(spacing&&!art.lamps&&(close||style.night)){
   const seats=[];
   art.lamps=streetLamps(chunk,extra.visible,spacing,seats);
   art.benches=Float32Array.from(seats);
  }
  if(full&&art.benches?.length)ops.push({layer:LAYERS.streetDetail,kind:'lines',role:'benches',stroke:style.ink,
   width:.55,minPx:.65,cap:'butt',source:{segments:art.benches,origin}});
  if(spacing&&close&&!style.night){
   if(art.lamps.length)ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.stone,stroke:style.ink,width:.18,minPx:.6,
    source:{points:art.lamps.map((v,k)=>k%3===2?.45:v),origin}});
  }
  if(style.night&&!overview){
   if(!art.lamps)art.lamps=streetLamps(chunk,extra.visible,spacing);
   if(art.lamps.length){
    // Sample the same smooth radial gradient for canvas, SVG and PDF.
    // Place the boundaries halfway between samples. Account for the
    // light already painted by the outer rings when compositing over it.
    // Six metres is the widest radius. Finer samples than the output
    // pixels add bulk on a whole-town sheet without improving the fade.
    const steps=Math.min(20,Math.max(3,Math.ceil(6/(extra.mpp||.3))));
    let previous=0;
    for(let i=1;i<=steps;i++){
     const t=i/steps,opacity=.24*t*t*(3-2*t),share=1-t+.5/steps;
     const points=art.lamps.map((v,k)=>k%3===2?v*share:v);
     ops.push({layer:LAYERS.streetDetail,kind:'circles',fill:style.night.glow,
      alpha:(opacity-previous)/(1-previous),source:{points,origin}});
     previous=opacity;
    }
    ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.night.lamp,minPx:1.2,source:{points:art.lamps.map((v,k)=>k%3===2?.45:v),origin}});
   }
  }
  // From afar the high roads are strings of their lamps.
  else if(style.night&&network){
   if(!art.lamps)art.lamps=streetLamps(chunk,extra.visible,spacing);
   if(art.lamps.length)ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.night.lamp,alpha:1,minPx:2.4,source:{points:art.lamps.map((v,k)=>k%3===2?.5:v),origin}});
  }
  if(full){
   if(!art.rungs)art.rungs=stepRungs(chunk,extra.visible);
   if(art.rungs.length)ops.push({layer:LAYERS.streetDetail,kind:'lines',stroke:style.ink,width:.12,minPx:.3,alpha:.55,source:{segments:art.rungs,origin}});
  }
 }
 // Quays, jetties and boats where a quay street meets water.
 if(!overview&&extra.field){
  if(art.village===undefined)art.village=villageChunk(chunk);
  // A ward with docks (a lake's or a painted coast's docks quarter) has its quays' jetties
  // and boats, however green the rest of it: a village's one landing is for a village.
  if(!art.harbour)art.harbour=chunkHarbour(chunk,extra.field,{village:art.village&&!chunk.enums['blocks.ward'].some((w,k)=>(w==='docks'||w==='warehouse')&&chunk.blocks.ward.includes(k)),
   landings:extra.ctx?.landings||1,works:extra.ctx?.works||[]});
  if(art.harbour.jetties.length||art.harbour.bollards.length){
   // Over water the author drew (which lies over the town's ground), the jetties and the
   // boats are lifted over it with it.
   const drawn=extra.field.water?.some(b=>b.source==='authored'&&Array.isArray(b.polygon));
   for(const op of harbourOps(art.harbour,style,lod,origin))ops.push(drawn&&op.layer===LAYERS.harbour?{...op,layer:LAYERS.drawnHarbour}:op);
  }
 }
 const buildings=close?items('buildings'):null;
 if(close&&buildings.length)ops.push(...paintBuildings(view,buildings,style,lod,extra.ctx||{climate:'temperate'},extra.mpp));
 if(close){
  // A tree in the yard behind some of the houses: most of the gentry's, few of the rows'.
  if(!art.yards)art.yards=desert?oasisYards(yardTrees(chunk,planting),origin,extra.field):yardTrees(chunk,planting);
  const y=art.yards,inBox=[];
  for(let k=0;k<y.length;k+=3){
   const x=y[k]+origin[0],yy=y[k+1]+origin[1];
   if(x>=x0&&x<=x1&&yy>=y0&&yy<=y1)inBox.push(y[k],y[k+1],y[k+2]);
  }
  if(inBox.length)ops.push(...treeOps(desert?palmStyle(style):style,Float32Array.from(inBox),origin,lod,extra.ctx?.light,extra.mpp));
 }
 // One silhouette per loaded chunk. Its art cache lives exactly as long
 // as that revision of the district, including through undo and redraws.
 if(extra.roofMass&&!close&&chunk.buildings.count){
  art.roofMass??={chunk,cls:'buildings',items:Uint32Array.from({length:chunk.buildings.count},(_,i)=>i)};
  const amount=style.render?.ruin;
  let source=art.roofMass;
  if(amount){
   if(art.survivors?.amount!==amount){
    art.survivors={...source,amount,items:source.items.filter(i=>!isRuin(chunk.buildings.serial[i],amount))};
   }
   source=art.survivors;
  }
  if(source.items.length)ops.push({layer:LAYERS.buildings,kind:'polygons',fill:style.roof,source,roofMass:extra.roofMass});
 }
 if(style.night&&(lod==='blocks'||overview)){
  // From afar by night the town is its lights: a point of lamplight at about one house in
  // three (in four from further off), a pixel or so at any scale.
  const t=chunk.buildings,lights=[];
  for(const i of items('buildings')){
   if(isRuin(t.serial[i],style.render?.ruin)||hash32(t.serial[i],0x1a7)%(overview?4:3))continue;
   const a=t.offsets[i];
   lights.push(t.coords[2*a],t.coords[2*a+1],1.6);
  }
  if(lights.length)ops.push({layer:LAYERS.buildings,kind:'circles',fill:style.night.window,alpha:overview?.75:.85,minPx:1.8,source:{points:Float32Array.from(lights),origin}});
 }
 if(!extra.roofMass&&lod==='blocks'&&String(chunk.district||'').startsWith('shanty')){
  // A shanty cluster is small: at the block zoom its huts would vanish into its lanes,
  // so they are drawn as simple dark building masses, as a poor plot's roofs read.
  const t=chunk.buildings,list=items('buildings');
  if(list.length)ops.push({layer:LAYERS.buildings,kind:'polygons',fill:mix(style.ink,style.mass,.28),
   stroke:style.ink,width:.15,minPx:.3,source:{chunk,cls:'buildings',items:Uint32Array.from(list)}});
 }
 if(!extra.roofMass&&lod==='blocks'){
  // Landmarks read at a distance: churches as solid masses (their symbols are placed for
  // the whole city at once, cartovox-city-art-works.js landmarkPoints).
  const church=enumCode(chunk,'buildings.kind','church');
  if(church>=0){
   if(!art.churches){const t=chunk.buildings,list=[];for(let i=0;i<t.count;i++)if(t.kind[i]===church)list.push(i);art.churches=Uint32Array.from(list);}
   const inBox=new Set(items('buildings')),list=[...art.churches].filter(i=>inBox.has(i));
   if(list.length)ops.push({layer:LAYERS.buildings,kind:'polygons',fill:mix(style.ink,style.mass,.35),source:{chunk,cls:'buildings',items:Uint32Array.from(list)}});
  }
 }
 // Props the engine placed: trees and wells.
 const props=chunk.props.count?items('props'):[];
 if(props.length&&!overview){
  const kinds=chunk.enums['props.kind'],trees=[],wells=[],ponds=[],springs=[];
  for(const i of props){
   const x=chunk.props.coords[2*i],y=chunk.props.coords[2*i+1],r=Math.max(.5,(chunk.props.size[i]||4)/2),kind=kinds[chunk.props.kind[i]];
   if(kind==='tree')trees.push(x,y,r);else if(kind==='pond')ponds.push(x,y,r);else if(kind==='spring')springs.push(x,y,r);else if(close)wells.push(x,y,Math.min(r,1.2));
  }
  // A spring: a small pool where it rises, its source marked in its middle.
  if(springs.length){
   ponds.push(...springs);
   if(close)wells.push(...springs.map((v,k)=>k%3===2?.45:v));
  }
  ops.push(...treeOps(style,Float32Array.from(trees),origin,lod,extra.ctx?.light,extra.mpp));
  // A village pond on its green, over the grass and under the trees round it.
  if(ponds.length)ops.push({layer:LAYERS.blockDetail,kind:'circles',fill:style.ice||style.water,stroke:style.iceEdge||style.waterEdge||style.ink,width:.35,minPx:.4,source:{points:Float32Array.from(ponds),origin}});
  if(wells.length)ops.push({layer:LAYERS.symbols,kind:'circles',fill:style.water,stroke:style.ink,width:.25,minPx:.4,source:{points:Float32Array.from(wells),origin}});
 }
 return ops;
}

/* ---- the canvas sink ------------------------------------------------------ */

// Keep only the last overview scale and colour of each loaded district.
// Rasterise once, aligned to the city's tile grid so adjacent tiles agree.
// A sparse district at a high zoom must never allocate a city-sized bitmap.
const silhouettes=new WeakMap();
function drawRoofMass(ctx,op,box,scale){
 const [x,y,r,b]=op.roofMass;
 const w=Math.ceil((r-x)*scale)+2,h=Math.ceil((b-y)*scale)+2;
 if(w*h>Math.min(512*512,32*op.source.items.length)||typeof OffscreenCanvas==='undefined')return false;
 const left=(x-box[0])*scale,top=(y-box[1])*scale;
 const dx=Math.floor(left)-1,dy=Math.floor(top)-1;
 let cached=silhouettes.get(op.source);
 if(!cached||cached.scale!==scale||cached.fill!==op.fill){
  const image=new OffscreenCanvas(w,h),mask=image.getContext('2d');
  const [ox,oy]=opOrigin(op);
  mask.setTransform(scale,0,0,scale,(ox-box[0])*scale-dx,(oy-box[1])*scale-dy);
  // Filling closes the polygons implicitly. Explicit closePath on each
  // house repeatedly computes the bounds of the entire growing path.
  traceSource(mask,op,false);
  mask.fillStyle=op.fill;
  mask.fill();
  cached?.image.close();
  cached={scale,fill:op.fill,image:image.transferToImageBitmap()};
  silhouettes.set(op.source,cached);
 }
 ctx.setTransform(1,0,0,1,0,0);
 ctx.drawImage(cached.image,dx,dy);
 return true;
}

function traceSource(ctx,op,closed){
 const source=op.source;
 if(source.segments){
  const s=source.segments;
  for(let k=0;k+3<s.length;k+=4){ctx.moveTo(s[k],s[k+1]);ctx.lineTo(s[k+2],s[k+3]);}
  return;
 }
 if(source.rings){
  for(const ring of source.rings){
   if(ring.length<2)continue;
   ctx.moveTo(ring[0][0],ring[0][1]);
   for(let k=1;k<ring.length;k++)ctx.lineTo(ring[k][0],ring[k][1]);
   if(closed)ctx.closePath();
  }
  return;
 }
 if(source.points){
  const p=source.points,min=op.minR||0;
  for(let k=0;k+2<p.length;k+=3){const r=Math.max(p[k+2],min);ctx.moveTo(p[k]+r,p[k+1]);ctx.arc(p[k],p[k+1],r,0,2*Math.PI);}
  return;
 }
 const t=source.chunk[source.cls],o=t.offsets,c=t.coords;
 for(const i of source.items){
  const a=o[i],b=o[i+1];
  if(b-a<2)continue;
  ctx.moveTo(c[2*a],c[2*a+1]);
  for(let v=a+1;v<b;v++)ctx.lineTo(c[2*v],c[2*v+1]);
  if(closed)ctx.closePath();
 }
}

function traceRidges(ctx,source){
 const t=source.chunk.buildings;
 for(const i of source.items){
  const angle=t.angle[i],u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
  for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++){
   const cx=t.ranges[4*r],cy=t.ranges[4*r+1],w=t.ranges[4*r+2],d=t.ranges[4*r+3];
   // The ridge runs along the longer side, inset by half the shorter one (a hip's ends).
   const along=w>=d?u:v,half=Math.max(0,(Math.max(w,d)-Math.min(w,d))/2);
   ctx.moveTo(cx-along[0]*half,cy-along[1]*half);
   ctx.lineTo(cx+along[0]*half,cy+along[1]*half);
  }
 }
}

/** The origin an operation's geometry is relative to. */
export function opOrigin(op){
 const s=op.source;
 return s.chunk?s.chunk.origin:s.origin||[0,0];
}

/** Whether a texture is worth drawing at `scale` px a metre: a repeat of at least 10 px. */
export function textureVisible(styleId,id,scale){
 const tex=texture(styleId,id);
 return tex.screen||tex.size*scale>=10;
}

function makeCanvas(w,h){
 if(typeof OffscreenCanvas!=='undefined')return new OffscreenCanvas(w,h);
 const c=document.createElement('canvas');c.width=w;c.height=h;return c;
}

/* Pattern tiles, by texture and pixel size; shared by every context that draws them. */
const patterns=new Map();
function patternFor(ctx,styleId,id,pxPerMetre){
 const tex=texture(styleId,id);
 const R=tex.screen?tex.size:Math.max(8,Math.min(512,2**Math.round(Math.log2(tex.size*pxPerMetre))));
 // The large patterns share the bounded material LRU. Rasterise the
 // print sink's exact marks. The transform below still uses frame metres.
 if(!tex.screen&&tex.size*pxPerMetre>=24){
  const tile=globalThis.CartoVoxMaterials.raster(id,{look:styleFor(styleId),texture:tex,pxPerM:R/tex.size});
  return {pattern:ctx.createPattern(tile.canvas,'repeat'),unit:tile.periodM/tile.sizePx,screen:false};
 }
 const key=`${tex.key}|${R}`;
 let hit=patterns.get(key);
 if(!hit){
  const canvas=makeCanvas(R,R),c=canvas.getContext('2d'),k=R/tex.size;
  for(const mark of tex.marks){
   c.globalAlpha=mark.alpha??1;
   c.beginPath();
   for(const dx of [-tex.size,0,tex.size])for(const dy of [-tex.size,0,tex.size]){
    c.setTransform(k,0,0,k,dx*k,dy*k);
    if(mark.kind==='circles')for(const [x,y,r] of mark.points){c.moveTo(x+r,y);c.arc(x,y,r,0,2*Math.PI);}
    else for(const ring of mark.rings){c.moveTo(ring[0][0],ring[0][1]);for(let i=1;i<ring.length;i++)c.lineTo(ring[i][0],ring[i][1]);if(mark.kind==='polygons')c.closePath();}
   }
   c.setTransform(k,0,0,k,0,0);
   if(mark.fill){c.fillStyle=mark.fill;c.fill();}
   if(mark.stroke){c.strokeStyle=mark.stroke;c.lineWidth=mark.width;c.lineCap='round';c.stroke();}
  }
  hit={canvas,unit:tex.size/R,screen:tex.screen};
  patterns.set(key,hit);
  if(patterns.size>400)patterns.delete(patterns.keys().next().value);
 }
 return {pattern:ctx.createPattern(hit.canvas,'repeat'),unit:hit.unit,screen:hit.screen};
}

const SYMBOLS={
 // Each symbol as a path in a unit box, centred on its point.
 church:(c,s)=>{c.moveTo(s*.5,0);c.arc(0,0,s*.5,0,2*Math.PI);c.moveTo(0,-s*.32);c.lineTo(0,s*.32);c.moveTo(-s*.22,-s*.08);c.lineTo(s*.22,-s*.08);},
 landmark:(c,s)=>{c.moveTo(0,-s*.55);c.lineTo(s*.42,0);c.lineTo(0,s*.55);c.lineTo(-s*.42,0);c.closePath();},
 gate:(c,s)=>{c.rect(-s*.45,-s*.3,s*.9,s*.6);},
};
export const SYMBOL_NAMES=Object.keys(SYMBOLS);

/** A label's font as a CSS font string, px tall. */
export function fontFor(item,px){
 return `${item.italic?'italic ':''}${item.weight||400} ${px.toFixed(2)}px ${item.family}`;
}

/**
 * Draw operations on a 2D context whose pixels show `box` at `scale` pixels per metre.
 * Operations are drawn in layer order; within a layer, in the order given.
 * options.style names the style textures are drawn in (default 'plan').
 */
export function drawOps(ctx,ops,{box,scale,style='plan',tile=false}){
 const sorted=ops.map((op,k)=>[op,k]).sort((p,q)=>p[0].layer-q[0].layer||p[1]-q[1]).map(([op])=>op);
 for(const op of sorted){
  if(op.texture&&op.kind!=='paper'&&!textureVisible(style,op.texture,scale))continue;
  // Chunk geometry is relative to the chunk's origin; frame rings are absolute.
  const [ox,oy]=opOrigin(op),[dx,dy]=op.offset||[0,0];
  const tx=(ox+dx-box[0])*scale,ty=(oy+dy-box[1])*scale;
  ctx.setTransform(scale,0,0,scale,tx,ty);
  ctx.globalAlpha=op.alpha??1;
  if(op.roofMass&&drawRoofMass(ctx,op,box,scale))continue;
  if(op.kind==='text'){drawText(ctx,op,box,scale);continue;}
  if(op.kind==='image'){drawImage(ctx,op,box,scale);continue;}
  if(op.kind==='symbols'){drawSymbols(ctx,op,box,scale);continue;}
  if(op.kind==='paper'){
   const {pattern}=patternFor(ctx,style,op.texture,1);
   ctx.setTransform(1,0,0,1,0,0);
   ctx.fillStyle=pattern;
   ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height);
   continue;
  }
  if(op.mask){
   ctx.save();
   ctx.beginPath();
   traceSource(ctx,{source:{rings:op.mask.rings}},true);
   ctx.clip('evenodd');
  }
  ctx.beginPath();
  let path;
  if(tile&&op.kind==='polygons'&&op.stroke&&op.source.chunk&&op.source.items.subarray&&op.source.items.length>128
    &&!op.texture&&!op.holes&&!op.clip&&typeof Path2D!=='undefined'){
   // A stroked ring needs its closing join. Bound closePath's work by
   // appending short runs to one path, so overlaps still get one coat.
   path=new Path2D();
   const {items}=op.source;
   for(let i=0;i<items.length;i+=64){
    const part=new Path2D();
    traceSource(part,{source:{...op.source,items:items.subarray(i,i+64)}},true);
    path.addPath(part);
   }
  }else if(op.kind==='ridges')traceRidges(ctx,op.source);
  else{
   if(op.kind==='circles')op.minR=(op.minPx||0)/2/scale;
   traceSource(ctx,op,(!tile||!!op.stroke)&&(op.kind==='polygons'||op.kind==='circles'));
  }
  if(op.holes?.length)traceSource(ctx,{source:{rings:op.holes}},true);
  if(op.clip){ctx.save();ctx.clip();}
  if(op.texture){
   const {pattern,unit}=patternFor(ctx,style,op.texture,scale),a=op.textureAngle||0;
   // Rotate the sampler alone. WebKit can clip part of a
   // rotated fill differently on two canvas sizes. Keep the frame origin.
   const c=unit*Math.cos(a),s=unit*Math.sin(a);
   ctx.setTransform(scale,0,0,scale,-box[0]*scale,-box[1]*scale);
   pattern.setTransform({a:c,b:s,c:-s,d:c});
   if(op.kind==='lines'){
    ctx.strokeStyle=pattern;
    ctx.lineWidth=Math.max(op.width||0,(op.minPx||0)/scale);
    ctx.lineCap=op.cap||'butt';ctx.lineJoin='round';
    ctx.stroke();
   }else{ctx.fillStyle=pattern;ctx.fill();}
  }else{
   if(op.fill){ctx.fillStyle=op.fill;if(path)ctx.fill(path);else ctx.fill(op.holes?.length?'evenodd':'nonzero');}
   if(op.stroke){
    ctx.strokeStyle=op.stroke;
    ctx.lineWidth=Math.max(op.width||0,(op.minPx||0)/scale);
    ctx.lineCap=op.cap||'butt';
    ctx.lineJoin=op.cap==='round'||op.kind==='circles'?'round':'miter';
    if(path)ctx.stroke(path);else ctx.stroke();
   }
  }
  if(op.clip)ctx.restore();
  if(op.mask)ctx.restore();
 }
 ctx.globalAlpha=1;
 ctx.setTransform(1,0,0,1,0,0);
}

function drawSymbols(ctx,op,box,scale){
 const p=op.source.points,[ox,oy]=opOrigin(op),size=op.sizePx||10,shape=SYMBOLS[op.symbol]||SYMBOLS.landmark;
 for(let k=0;k+1<p.length;k+=2){
  ctx.setTransform(1,0,0,1,(p[k]+ox-box[0])*scale,(p[k+1]+oy-box[1])*scale);
  ctx.beginPath();shape(ctx,size);
  if(op.stroke){ctx.strokeStyle=op.stroke;ctx.lineWidth=2.4;ctx.lineJoin='round';ctx.stroke();}
  ctx.strokeStyle=op.fill;ctx.lineWidth=1.3;
  if(op.symbol==='landmark'){ctx.fillStyle=op.fill;ctx.fill();}else ctx.stroke();
 }
}

function drawImage(ctx,op,box,scale){
 const r=op.raster;
 if(!r._canvas){
  const canvas=makeCanvas(r.width,r.height);
  canvas.getContext('2d').putImageData(new ImageData(r.data,r.width,r.height),0,0);
  r._canvas=canvas;
 }
 ctx.setTransform(1,0,0,1,0,0);
 ctx.imageSmoothingEnabled=true;
 ctx.drawImage(r._canvas,(r.box[0]-box[0])*scale,(r.box[1]-box[1])*scale,(r.box[2]-r.box[0])*scale,(r.box[3]-r.box[1])*scale);
}

function drawText(ctx,op,box,scale){
 for(const item of op.items){
  const px=item.size*scale;
  if(px<4)continue;
  if(item.curve&&item.path?.length>1){
   const glyphs=glyphsAlong(item.text,item.path,{size:item.size,tracking:item.tracking||0,italic:!!item.italic,along:item.along??.5});
   if(glyphs.length>1){
    ctx.font=fontFor(item,px);
    ctx.textAlign='center';ctx.textBaseline='middle';
    if('letterSpacing' in ctx)ctx.letterSpacing='0px';
    const haloW=(item.haloPx||2.5)*Math.min(1.6,Math.max(.8,px/12));
    for(const glyph of glyphs){
     ctx.setTransform(1,0,0,1,(glyph.x-box[0])*scale,(glyph.y-box[1])*scale);
     ctx.rotate(glyph.angle||0);
     if(item.shadow){ctx.fillStyle=item.shadow;ctx.fillText(glyph.ch,px*.06,px*.08);}
     if(item.halo){ctx.strokeStyle=item.halo;ctx.lineWidth=haloW;ctx.lineJoin='round';ctx.strokeText(glyph.ch,0,0);}
     ctx.fillStyle=item.fill;
     ctx.fillText(glyph.ch,0,0);
    }
    continue;
   }
  }
  ctx.setTransform(1,0,0,1,(item.x-box[0])*scale,(item.y-box[1])*scale);
  ctx.rotate(item.angle||0);
  ctx.font=fontFor(item,px);
  // A key's words start at their point (`align: 'left'`), so a column of them lines up
  // whatever the font's widths; a map's names are centred on theirs.
  ctx.textAlign=item.align==='left'?'left':'center';ctx.textBaseline='middle';
  if('letterSpacing' in ctx)ctx.letterSpacing=`${((item.tracking||0)*px).toFixed(2)}px`;
  // A font that runs wider than the label's measured width is squeezed into it here,
  // not by fillText's maxWidth: WebKit draws nothing at all for spaced text given a
  // maxWidth once its centre is off the canvas, so a spaced name crossing a tile edge
  // (a quarter's name) was cut off at the edge of the tile its centre was in.
  const max=item.width*scale*1.02,wide=ctx.measureText(item.text).width;
  if(wide>max)ctx.scale(max/wide,1);
  if(item.shadow){ctx.fillStyle=item.shadow;ctx.fillText(item.text,px*.06,px*.08);}
  if(item.halo){
   ctx.strokeStyle=item.halo;ctx.lineWidth=(item.haloPx||2.5)*Math.min(1.6,Math.max(.8,px/12));ctx.lineJoin='round';
   ctx.strokeText(item.text,0,0);
  }
  ctx.fillStyle=item.fill;
  ctx.fillText(item.text,0,0);
 }
 if('letterSpacing' in ctx)ctx.letterSpacing='0px';
}

