/* SPDX-License-Identifier: MIT
 * CartoVox city paint operations (Delta V15): the one art language every city sink
 * draws from. paint() turns a district's features into a short list of operations; the
 * canvas sink here draws them on a tile, and an SVG sink can write the same list as
 * strings, so a tile and an export carry identical art.
 *
 * An operation is {layer, kind: 'polygons'|'lines', fill?, stroke?, width?, minPx?,
 * cap?, source}. width is in metres on the ground; minPx keeps a line visible when
 * zoomed out. source is {chunk, cls, items} (feature indices into a decoded chunk) or
 * {rings} (arrays of [x, y] in frame metres, for water and the footprint).
 */
import {query} from './cartovox-city-index.js';

/** Level of detail by metres per pixel. The plan's zoom bands (§5.4) by scale rather than
    by tile zoom, because a city's z0 is as wide as the city. */
export const LOD=[
 {id:'overview',minMpp:3},
 {id:'blocks',minMpp:1},
 {id:'buildings',minMpp:.3},
 {id:'full',minMpp:0},
];
export function lodFor(mpp){return LOD.find(band=>mpp>=band.minMpp).id;}

/* Layers, back to front. */
export const LAYERS={ground:0,water:1,blocks:2,lots:3,streetCasing:4,streets:5,buildings:6,roofs:7};

/* Phase 0's one style. Each style is a palette (paper, land, water, road, roof, ink) and
   the tints its blocks take by ward. */
export const STYLES={
 plan:{
  paper:'#ece2c8',land:'#d9d0ae',water:'#8fb2bd',waterEdge:'#5f8894',road:'#f3ead3',roof:'#b07a5a',ink:'#4b3927',
  mass:'#bd9a7a',lot:'#cbbf98',
  wards:{market:'#e8dcb9',green:'#bfc995',garden:'#b8c28d',temple:'#d6c8a4',manor:'#cfc39e'},
 },
};
export const STYLE_IDS=Object.keys(STYLES);

function enumCode(chunk,key,value){return chunk.enums[key].indexOf(value);}

/**
 * The operations for one district inside `box` [x0, y0, x1, y1] (frame metres).
 * view is an indexed chunk (cartovox-city-index.js).
 */
export function paint(view,styleId,lod,box){
 const style=STYLES[styleId]||STYLES.plan,chunk=view.chunk,ops=[];
 const [x0,y0,x1,y1]=box;
 const items=cls=>query(view,cls,x0,y0,x1,y1);
 const blocks=items('blocks');
 if(blocks.length){
  // Blocks grouped by tint: one fill per colour, not one per block.
  const groups=new Map();
  const wards=chunk.enums['blocks.ward'];
  for(const i of blocks){
   const ward=wards[chunk.blocks.ward[i]];
   const fill=lod==='overview'||lod==='blocks'?(style.wards[ward]||style.mass):(style.wards[ward]||style.lot);
   (groups.get(fill)||groups.set(fill,[]).get(fill)).push(i);
  }
  for(const [fill,list] of groups)ops.push({layer:LAYERS.blocks,kind:'polygons',fill,source:{chunk,cls:'blocks',items:Uint32Array.from(list)}});
 }
 const streets=items('streets');
 if(streets.length){
  const classes=chunk.enums['streets.class'];
  const major=new Set(['royal','main'].map(name=>classes.indexOf(name)).filter(c=>c>=0));
  const bridge=enumCode(chunk,'streets.role','bridge');
  const groups=new Map();
  for(const i of streets){
   const isMajor=major.has(chunk.streets.class[i])||chunk.streets.role[i]===bridge;
   if(lod==='overview'&&!isMajor)continue;
   // Widths to the half metre, so a tile strokes a handful of groups.
   const width=Math.max(1,Math.round(chunk.streets.width[i]*2)/2);
   const key=`${width}|${isMajor?1:0}`;
   (groups.get(key)||groups.set(key,{width,isMajor,list:[]}).get(key)).list.push(i);
  }
  for(const {width,isMajor,list} of groups.values()){
   const source={chunk,cls:'streets',items:Uint32Array.from(list)};
   if(lod==='buildings'||lod==='full')ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:style.ink,width:width+.8,minPx:1.5,cap:'round',alpha:.55,source});
   ops.push({layer:LAYERS.streets,kind:'lines',stroke:lod==='overview'?style.ink:style.road,width,minPx:lod==='overview'?(isMajor?1.25:.75):.75,cap:'round',alpha:lod==='overview'?.7:1,source});
  }
 }
 if(lod==='buildings'||lod==='full'){
  const buildings=items('buildings');
  if(buildings.length){
   const source={chunk,cls:'buildings',items:buildings};
   ops.push({layer:LAYERS.buildings,kind:'polygons',fill:style.roof,stroke:style.ink,width:lod==='full'?.35:.25,minPx:.5,source});
   // Simple roofs: a ridge along each roof range's long side.
   if(lod==='full')ops.push({layer:LAYERS.roofs,kind:'ridges',stroke:style.ink,width:.25,minPx:.5,alpha:.6,source});
  }
 }
 return ops;
}

/** The ground under every district: paper, the footprint and the water. */
export function paintGround(field,footprint,styleId,lod,box){
 const style=STYLES[styleId]||STYLES.plan,ops=[];
 const [x0,y0,x1,y1]=box;
 const meets=ring=>{
  let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
  for(const p of ring){if(p[0]<a)a=p[0];if(p[1]<b)b=p[1];if(p[0]>c)c=p[0];if(p[1]>d)d=p[1];}
  return a<=x1&&c>=x0&&b<=y1&&d>=y0;
 };
 const land=footprint.filter(meets);
 if(land.length)ops.push({layer:LAYERS.ground,kind:'polygons',fill:style.land,source:{rings:land}});
 const polygons=field.water.filter(body=>body.polygon&&meets(body.polygon)).map(body=>body.polygon);
 if(polygons.length)ops.push({layer:LAYERS.water,kind:'polygons',fill:style.water,stroke:style.waterEdge,width:1,minPx:.75,source:{rings:polygons}});
 for(const body of field.water)if(body.centreline&&meets(body.centreline))ops.push({layer:LAYERS.water,kind:'lines',stroke:style.water,width:body.width_m,minPx:1,cap:'round',source:{rings:[body.centreline]}});
 return ops;
}

/* ---- the canvas sink ------------------------------------------------------ */

function traceRings(ctx,source,closed){
 if(source.rings){
  for(const ring of source.rings){
   ctx.moveTo(ring[0][0],ring[0][1]);
   for(let k=1;k<ring.length;k++)ctx.lineTo(ring[k][0],ring[k][1]);
   if(closed)ctx.closePath();
  }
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

/**
 * Draw operations on a 2D context whose pixels show `box` at `scale` pixels per metre.
 * Operations are drawn in layer order; within a layer, in the order given.
 */
export function drawOps(ctx,ops,{box,scale}){
 const sorted=ops.map((op,k)=>[op,k]).sort((p,q)=>p[0].layer-q[0].layer||p[1]-q[1]).map(([op])=>op);
 for(const op of sorted){
  // Chunk geometry is relative to the chunk's origin; frame rings are absolute.
  const [ox,oy]=op.source.chunk?op.source.chunk.origin:[0,0];
  ctx.setTransform(scale,0,0,scale,(ox-box[0])*scale,(oy-box[1])*scale);
  ctx.globalAlpha=op.alpha??1;
  ctx.beginPath();
  if(op.kind==='ridges')traceRidges(ctx,op.source);
  else traceRings(ctx,op.source,op.kind==='polygons');
  if(op.fill){ctx.fillStyle=op.fill;ctx.fill();}
  if(op.stroke){
   ctx.strokeStyle=op.stroke;
   ctx.lineWidth=Math.max(op.width||0,(op.minPx||0)/scale);
   ctx.lineCap=op.cap||'butt';
   ctx.lineJoin=op.cap==='round'?'round':'miter';
   ctx.stroke();
  }
 }
 ctx.globalAlpha=1;
 ctx.setTransform(1,0,0,1,0,0);
}
