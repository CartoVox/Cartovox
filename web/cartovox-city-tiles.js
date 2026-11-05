/* SPDX-License-Identifier: MIT
 * CartoVox city tiles (Delta V15): the tile grid over a city document and the tile
 * renderer that runs in the tile workers (city-tile-worker.js).
 *
 * z0 is the whole city in one square tile, the square that holds the frame's extent;
 * each zoom halves the tile's side. Tiles are TILE_PX square.
 */
import {decodeChunk} from './cartovox-city-doc.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';
import {indexChunk} from './cartovox-city-index.js';
import {paint,paintGround,drawOps,lodFor,STYLES} from './cartovox-city-paint.js';

export const TILE_PX=512;
/** The finest tile: about 4 cm a pixel, past full roof detail. */
const FINEST_MPP=.04;

/** The square the tiles cover: [x, y, side] in frame metres. */
export function tileSquare(header){
 const [x,y,w,h]=header.frame.extent,side=Math.max(w,h);
 return [x-(side-w)/2,y-(side-h)/2,side];
}
export function maxZoom(header){
 const side=tileSquare(header)[2];
 return Math.max(0,Math.ceil(Math.log2(side/(TILE_PX*FINEST_MPP))));
}
/** The ground a tile shows: [x0, y0, x1, y1], and its metres per pixel. */
export function tileBox(header,z,x,y){
 const [sx,sy,side]=tileSquare(header),size=side/2**z;
 return {box:[sx+x*size,sy+y*size,sx+(x+1)*size,sy+(y+1)*size],mpp:size/TILE_PX};
}

/** The districts whose box meets a tile, and the revision key their revisions make. */
export function tileDistricts(header,box){
 return header.plan.districts.filter(d=>d.bbox[0]<=box[2]&&d.bbox[2]>=box[0]&&d.bbox[1]<=box[3]&&d.bbox[3]>=box[1]);
}
export function tileKey(header,style,z,x,y){
 const {box}=tileBox(header,z,x,y);
 return `${style}|${z}/${x}/${y}|${tileDistricts(header,box).map(d=>`${d.id}@${d.revision}`).join(',')}`;
}

/**
 * A document as the tile renderer holds it: {header, field, chunks: Map(id → indexed chunk)}.
 * files: {terrain: {height (raw int16 bytes), water}, chunks: {id: raw chunk bytes}}.
 */
export function loadDocView(header,files){
 const field=fieldFromDocument(header.terrain,files.terrain.height,files.terrain.water);
 const chunks=new Map();
 for(const d of header.plan.districts)chunks.set(d.id,indexChunk(decodeChunk(files.chunks[d.id])));
 return {header,field,chunks};
}

/** Every operation a tile draws, ground first. */
export function tileOps(view,z,x,y,style){
 const {box,mpp}=tileBox(view.header,z,x,y),lod=lodFor(mpp);
 // Lines reach past a tile's edge by their own width; look a little beyond it.
 const pad=Math.max(12,4*mpp),query=[box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad];
 const ops=paintGround(view.field,view.header.plan.footprint||[],style,lod,query);
 for(const d of tileDistricts(view.header,query)){
  const chunk=view.chunks.get(d.id);
  if(chunk)ops.push(...paint(chunk,style,lod,query));
 }
 return {ops,box,mpp,lod};
}

/** Draw one tile. Returns an ImageBitmap (in a worker, from an OffscreenCanvas). */
export function renderTile(view,z,x,y,style='plan',{size=TILE_PX}={}){
 const {ops,box}=tileOps(view,z,x,y,style);
 const canvas=new OffscreenCanvas(size,size),ctx=canvas.getContext('2d');
 ctx.fillStyle=(STYLES[style]||STYLES.plan).paper;
 ctx.fillRect(0,0,size,size);
 drawOps(ctx,ops,{box,scale:size/(box[2]-box[0])});
 return canvas.transferToImageBitmap();
}
