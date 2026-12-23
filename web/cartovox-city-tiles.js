/* SPDX-License-Identifier: MIT
 * CartoVox city tiles (Delta V15): the tile grid over a city document and the tile
 * renderer that runs in the tile workers (city-tile-worker.js).
 *
 * z0 is the whole city in one square tile, the square that holds the frame's extent;
 * each zoom halves the tile's side. Tiles are TILE_PX square. The same operations a
 * tile draws are what an export draws (opsForBox), so a print matches the screen.
 */
import {useColumns} from './cartovox-city-premises.js';
import {decodeChunk,featureId} from './cartovox-city-doc.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';
import {applyTerrainEdits} from './cartovox-city-terrain-edit.js';
import {inkFor,penOps} from './cartovox-city-pen.js';
import {indexChunk,query} from './cartovox-city-index.js';
import {paint,paintGround,drawOps,lodFor,detailFor,LAYERS} from './cartovox-city-paint.js';
import {styleFor,letterBoost} from './cartovox-city-art-styles.js';
import {climateOf} from './cartovox-city-art-roofs.js';
import {farmingFor,fieldRoads} from './cartovox-city-art-vegetation.js';
import {mineWorkings,worksFeatures} from './cartovox-city-upland.js';
import {paintWorks,wallLines,inferGates,landmarkPoints} from './cartovox-city-art-works.js';
import {placeLabels,labelOp,labelsIn,labelKey,labelCovered} from './cartovox-city-labels.js';
import {legendKeys} from './cartovox-city-furniture.js';
import {opsToSvg} from './cartovox-city-art-svg.js';
import {opsToPdf,PX_PT} from './cartovox-city-art-pdf.js';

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
/** The tile zoom whose pixels are nearest `mpp` without being coarser. */
export function zoomFor(header,mpp){
 const side=tileSquare(header)[2];
 return Math.max(0,Math.min(maxZoom(header),Math.ceil(Math.log2(side/(TILE_PX*mpp))-1e-9)));
}

/** The districts whose box meets a tile, and the revision key their revisions make. */
export function tileDistricts(header,box){
 return header.plan.districts.filter(d=>d.bbox[0]<=box[2]&&d.bbox[2]>=box[0]&&d.bbox[1]<=box[3]&&d.bbox[3]>=box[1]);
}
/** Buildings per square kilometre of occupied district bounds. Roads and
    other network-only chunks can span the entire drawing. */
export function buildingDensity(districts,counts){
 let buildings=0,area=0;
 for(const d of districts){
  const n=counts?.[d.id]??d.counts?.buildings;
  if(!n)continue;
  const [x,y,r,b]=d.bbox;
  area+=(r-x)*(b-y);
  buildings+=n;
 }
 return area>0?buildings*1e6/area:0;
}
/** A district's part of a tile key: its revision and the start of its chunk's sha256, so a
    chunk an undo restores at an old revision number still misses the cache. */
export function districtStamp(d){return d.sha256?`${d.id}@${d.revision}#${String(d.sha256).slice(0,12)}`:`${d.id}@${d.revision}`;}
export function tileKey(header,style,z,x,y,districts=tileDistricts(header,tileBox(header,z,x,y).box)){
 return `${style}|${z}/${x}/${y}|${districts.map(districtStamp).join(',')}`;
}

/* Where the town's old centre is and how far it reaches: roof materials by era. */
function placeContext(header){
 const rings=header.plan.footprint||[];
 let reach=0;
 for(const ring of rings)for(const p of ring)reach=Math.max(reach,Math.hypot(p[0],p[1]));
 // A fishing village (a port, or one that lands fish) has a landing for every 160 or so
 // of its people, two to five, along its shore; any other village one.
 const s=header.recipe?.settlement||{},fishing=!!s.port||(Array.isArray(s.goods)&&s.goods.includes('fish'));
 const landings=fishing?Math.max(2,Math.min(5,Math.round((Number(s.population)||0)/160))):1;
 // The harbours' moles and piers, so a quay's timber jetties keep clear of them.
 const works=[];
 for(const h of header.plan?.harbours||[])for(const key of ['moles','piers'])for(const line of Array.isArray(h?.[key])?h[key]:[])if(Array.isArray(line))works.push(line);
 return {climate:climateOf(header.recipe),farming:farmingFor(header),landings,works,core:[0,0],reach:reach||1000};
}

/**
 * A sketch's ground (a city drawn on before its first plan, no districts yet): the
 * author's terrain edits the ground does not carry yet are laid on it, so the tiles show
 * drawn water, land and hills whether or not the page sent the edited ground. Ground
 * carries one authored provenance row for each edit already on it (cartovox-city-plan.js
 * cityGround reads the same rule).
 */
function sketchGround(header,field){
 const edits=header.plan?.districts?.length?[]:header.intent?.terrainEdits||[];
 const baked=field.provenance.filter(row=>row.source==='authored'&&row.op).length;
 if(edits.length<=baked)return field;
 try{return applyTerrainEdits(field,edits.slice(baked));}catch{return field;}
}

/**
 * A document as the tile renderer holds it: {header, field, chunks: Map(id → indexed
 * chunk), names, cache}. files: {terrain: {height (raw int16 bytes), water}, chunks:
 * {id: raw chunk bytes}, names?: names.json}.
 */
export function loadDocView(header,files){
 const field=sketchGround(header,fieldFromDocument(header.terrain,files.terrain.height,files.terrain.water));
 const chunks=new Map();
 for(const d of header.plan.districts)chunks.set(d.id,indexChunk(decodeChunk(files.chunks[d.id])));
 const buildingCounts=Object.fromEntries([...chunks].map(([id,index])=>[id,index.chunk.buildings.count]));
 return {header,field,chunks,buildingCounts,names:files.names?.names||{},cache:{},ctx:placeContext(header)};
}

/** The light the city is drawn in ({sun, shadows}, cartovox-city-art-styles.js lightOf),
    or null for the default sun from the north-west. Every sink drawn after reads it. */
export function setLight(view,light){
 view.light=light&&typeof light==='object'?{sun:Number(light.sun),shadows:light.shadows!==false}:null;
}

/** New names (names.json) for a loaded document: labels are placed again. */
export function setNames(view,names){
 view.names=names?.names||names||{};
 view.labelCache={};
 view.cache.labels=new Map();
}

/**
 * One district's chunk replaced after an edit, a regeneration or an undo. `header` (the
 * new header) is optional; without it the district's sha256 is updated in place. Labels,
 * gates and quarters are placed again; the countryside is laid again only when the
 * footprint changed.
 */
export function updateDistrict(view,{districtId,bytes,sha256=null,header=null}){
 if(header){
  const before=JSON.stringify(view.header.plan.footprint||[]);
  view.header=header;
  if(JSON.stringify(header.plan.footprint||[])!==before)delete view.cache.countryside;
  view.ctx=placeContext(header);
 }else if(sha256){
  const d=view.header.plan.districts.find(x=>x.id===districtId);
  if(d)d.sha256=sha256;
 }
 const index=indexChunk(decodeChunk(bytes));
 view.chunks.set(districtId,index);
 view.buildingCounts[districtId]=index.chunk.buildings.count;
 delete view.cache.walls;delete view.cache.masses;delete view.cache.churches;delete view.cache.symbols;delete view.cache.avenues;
 view.cache.labels=new Map();
 view.labelCache={};
}

/* Labels at a scale, placed once per style, scale, lettering size and furniture for the
   whole city. `textScale` grows an export's lettering to its size on paper (exportText). */
function labelsAt(view,mpp,style,avoid=[],textScale=1){
 const cache=view.cache.labels||(view.cache.labels=new Map());
 const author=view.header?.author;
 const marked=author&&(author.lettering||author.labels)?JSON.stringify({l:author.lettering||null,e:author.labels||null}):'';
 const key=`${style}|${mpp.toPrecision(6)}${textScale!==1?'|x'+textScale.toPrecision(4):''}${marked?'|'+marked:''}${avoid.length?'|'+JSON.stringify(avoid):''}`;
 let found=cache.get(key);
 if(!found){
  found=placeLabels(view,mpp,style,{avoid,textScale});
  cache.set(key,found);
  if(cache.size>48)cache.delete(cache.keys().next().value);
 }
 return found;
}

// The same class inks and optional highlight go to the canvas, SVG
// and PDF sinks. Batch footprints by colour within a tile, in frame metres.
function purposeOps(index,box,{filter,colours}){
 const c=index.chunk,cols=useColumns(c);
 if(!cols)return [];
 const groups=new Map();
 const role=filter?.startsWith('use:')?filter.slice(4):null;
 const job=filter?.startsWith('trade:')?filter.slice(6):null;
 for(const i of query(index,'buildings',...box)){
  const use=cols.roles[cols.use[i]],trade=cols.jobs?.[cols.trade?.[i]];
  if((role&&role!==use)||(job&&job!==trade))continue;
  const fill=colours[use];
  if(!fill)continue;
  if(!groups.has(fill))groups.set(fill,[]);
  groups.get(fill).push(i);
 }
 return [...groups].map(([fill,items])=>({layer:LAYERS.symbols,kind:'polygons',purpose:true,
  fill,alpha:filter?1:.88,...(filter?{stroke:fill,width:1,minPx:2}:{}),
  source:{chunk:c,cls:'buildings',items:Uint32Array.from(items)}}));
}

/**
 * Every operation that draws `box` at `mpp`, ground first. options: {labels (default
 * true), labelMpp (the scale labels are placed at; a tile's own), relief, avoid (an
 * export's furniture, [x0, y0, x1, y1] in frame metres, that no label sits under),
 * lodMpp (the scale that picks the level of detail, where it is not the drawing's own: a
 * print's dots), textScale (an export's lettering, times the screen's)}.
 */
export function opsForBox(view,box,mpp,style,{labels=true,labelMpp=mpp,relief=true,avoid=[],lodMpp=mpp,textScale=1,lod=lodFor(lodMpp),roofMass=false}={}){
 // Lines reach past a box's edge by their own width; look a little beyond it.
 const pad=Math.max(12,4*mpp),query=[box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad];
 // A CSS pixel is 1/96 inch. PDF mpp already includes PX_PT (72/96).
 const mmPerM=25.4/(96*mpp),ink=inkFor(style,mmPerM);
 const ctx=ink||view.light?{...view.ctx,ink,light:view.light||view.ctx.light}:view.ctx;
 const ops=paintGround(view.field,view.header.plan.footprint||[],style,lod,query,{ink,mpp,header:view.header,cache:view.cache,chunks:view.chunks,relief,light:view.light});
 const doc={header:view.header,chunks:view.chunks,field:view.field,mpp,light:view.light};
 ops.push(...paintWorks(doc,styleFor(style),lod,query,view.cache));
 for(const d of tileDistricts(view.header,query)){
  const chunk=view.chunks.get(d.id);
  if(chunk&&view.purpose)ops.push(...purposeOps(chunk,query,view.purpose));
  if(chunk)ops.push(...paint(chunk,style,lod,query,{roofMass:roofMass?d.bbox:null,field:view.field,ctx,mpp,planned:view.chunks.has('arterials')}));
 }
 if(lod==='overview'||lod==='blocks'){
  const pts=landmarkPoints(doc,mpp,view.cache).filter(p=>p[0]>=query[0]&&p[0]<=query[2]&&p[1]>=query[1]&&p[1]<=query[3]);
  const art=styleFor(style);
  if(pts.length)ops.push({layer:LAYERS.symbols,kind:'symbols',symbol:'church',sizePx:lod==='overview'?9:10,fill:art.ink,stroke:art.paper,legend:'landmark',source:{points:Float32Array.from(pts.flat())}});
 }
 const paper=styleFor(style).textures.paper;
 if(paper==='grain'||paper==='fibre')ops.push({layer:LAYERS.paper,kind:'paper',texture:paper,source:{rings:[]}});
 if(labels){
  const op=labelOp(labelsAt(view,labelMpp,style,avoid,textScale),box,LAYERS.labels);
  if(op)ops.push(op);
 }
 return {ops:penOps(ops,ink,{mmPerM,field:view.field,colour:styleFor(style).ink}),lod};
}

/** Every operation a tile draws, ground first; with labels false, no names. */
export function tileOps(view,z,x,y,style,{labels=true,lod}={}){
 const {box,mpp}=tileBox(view.header,z,x,y);
 // A self-contained, lettered tile is a sheet and must match its SVG.
 // The live camera draws names separately and sends its screen band.
 const live=!labels||lod!=null;
 lod??=live?detailFor({mpp,density:buildingDensity(tileDistricts(view.header,box),view.buildingCounts)}):lodFor(mpp);
 const {ops}=opsForBox(view,box,mpp,style,{labels,lod,roofMass:live});
 return {ops,box,mpp,lod};
}

/**
 * Draw one tile. Returns an ImageBitmap (in a worker, from an OffscreenCanvas). The live
 * view draws its names itself over the tiles (liveLabels), so asks for none.
 */
export function renderTile(view,z,x,y,style='plan',{size=TILE_PX,labels=true,lod}={}){
 const {ops,box}=tileOps(view,z,x,y,style,{labels,lod});
 const canvas=new OffscreenCanvas(size,size),ctx=canvas.getContext('2d');
 ctx.fillStyle=styleFor(style).paper;
 ctx.fillRect(0,0,size,size);
 drawOps(ctx,ops,{box,scale:size/(box[2]-box[0]),style,tile:true});
 return canvas.transferToImageBitmap();
}

/**
 * The names the live view draws over its tiles at zoom `z`: those of the whole city at the
 * tiles' own scale (the names a tile would carry) that touch `box`, but none under the
 * view's furniture (`avoid`, [x0, y0, x1, y1] in frame metres). A name the furniture
 * covers is placed again around the others, as an export places it: a street's at another
 * spot along it, a district's on other ground of the district. Names clear of the
 * furniture never move, so panning moves only the few the furniture meets.
 * Returns {labels, mpp}, labels in frame metres.
 */
export function liveLabels(view,{z,style='plan',box,avoid=[]}){
 const {mpp}=tileBox(view.header,z,0,0),all=labelsAt(view,mpp,style);
 const shown=labelsIn(all,box);
 if(!avoid.length)return {labels:shown,mpp};
 const covered=new Set(shown.filter(l=>labelCovered(l,avoid)));
 if(!covered.size)return {labels:shown,mpp};
 const fixed=all.filter(l=>!covered.has(l));
 const again=placeLabels(view,mpp,style,{avoid,fixed,only:new Set([...covered].map(labelKey))});
 return {labels:[...shown.filter(l=>!covered.has(l)),...labelsIn(again,box)],mpp};
}

/**
 * Draw any part of a page for an export: the page shows `area` (frame metres) at
 * `width` × `height` pixels; this draws the pixels [px, py, pw, ph] of it, with the
 * page's furniture operations (page pixels) on top. Returns RGBA bytes.
 */
export function renderPagePart(view,{area,width,height,style='plan',part,furniture=[],avoid=[],textScale=1,labels=true}){
 const [px,py,pw,ph]=part,mpp=(area[2]-area[0])/width;
 const box=[area[0]+px*mpp,area[1]+py*mpp,area[0]+(px+pw)*mpp,area[1]+(py+ph)*mpp];
 const {ops}=opsForBox(view,box,mpp,style,{labelMpp:mpp,avoid,textScale,labels});
 const canvas=new OffscreenCanvas(pw,ph),ctx=canvas.getContext('2d',{willReadFrequently:true});
 ctx.fillStyle=styleFor(style).paper;
 ctx.fillRect(0,0,pw,ph);
 drawOps(ctx,ops,{box,scale:1/mpp,style});
 if(furniture.length)drawOps(ctx,furniture,{box:[px,py,px+pw,py+ph],scale:1,style});
 return ctx.getImageData(0,0,pw,ph).data;
}

/* ---- exports, worker side ---------------------------------------------------- */

/** The map-key entries an area at `mpp` would draw. */
export function legendFor(view,area,mpp,style){
 const {ops}=opsForBox(view,area,mpp,style,{labels:false,relief:false});
 return legendKeys(ops);
}

/** Building boxes in frame metres that meet `area`, for a PDF map key to keep off. */
export function buildingBoxes(view,area){
 const boxes=[];
 for(const chunk of view.chunks.values()){
  const packed=chunk.classes.buildings.boxes;
  for(const i of query(chunk,'buildings',...area))
   boxes.push([packed[4*i],packed[4*i+1],packed[4*i+2],packed[4*i+3]]);
 }
 return boxes;
}

/** An area as an SVG document of `width` × `height` pixels, furniture on top. */
export async function areaSvg(view,{area,width,height,style='plan',furniture=[],avoid=[],title='',description='',textScale=1}){
 const mpp=(area[2]-area[0])/width;
 const {ops}=opsForBox(view,area,mpp,style,{labelMpp:mpp,avoid,textScale});
 return opsToSvg(ops,{box:area,width,height,style,paper:styleFor(style).paper,pageOps:furniture,title,description});
}

/** The map's place on a sheet or poster: points per metre and the map's size. */
export function posterLayout(area,{sheet,margin=28,cols=1,rows=1}){
 const [W,H]=sheet,inner=[W-2*margin,H-2*margin],total=[inner[0]*cols,inner[1]*rows];
 const aw=area[2]-area[0],ah=area[3]-area[1],k=Math.min(total[0]/aw,total[1]/ah);
 return {inner,total,k,map:[(total[0]-aw*k)/2,(total[1]-ah*k)/2,aw*k,ah*k]};
}

/** The dots an inch a print's detail is chosen for. */
export const PRINT_DPI=300;
/** A print of more buildings than this is drawn at the blocks' detail, so a PDF of a city
    of a million on a 4 × 4 poster stays a file a printer takes: about 100 bytes each. */
export const PRINT_MAX_BUILDINGS=400000;

/**
 * The scale that picks a print's level of detail: metres a dot at PRINT_DPI on paper at
 * `k` points a metre. Picking by the page's points (1/72 inch) drew a whole town on A3 at
 * 2.25 m a point, the blocks' detail, so the sheet had no buildings although 300 dpi
 * shows a house as a dozen dots. Past PRINT_MAX_BUILDINGS the blocks' detail stands.
 */
export function printDetailMpp(view,area,k){
 const dot=72/PRINT_DPI/k;
 if(lodFor(dot)!=='buildings'&&lodFor(dot)!=='full')return dot;
 let count=0;
 for(const d of tileDistricts(view.header,area)){
  const chunk=view.chunks.get(d.id);
  if(chunk)count+=query(chunk,'buildings',...area).length;
  if(count>PRINT_MAX_BUILDINGS)return Math.max(dot,1);
 }
 return dot;
}

/**
 * An area as a PDF: one sheet, or a poster of cols × rows sheets. sheet: [w, h] points;
 * margin in points; the map keeps its proportions inside the sheets. furniture is laid
 * out on the whole poster, in points from the top left of its printed area. Lettering is
 * grown from the screen's so a street capital holds its millimetre size; the detail is
 * chosen for a 300 dpi print (printDetailMpp).
 */
export async function areaPdf(view,{area,sheet,margin=28,cols=1,rows=1,style='plan',furniture=[],avoid=[],title='',description='',extraPages=[]}){
 const {inner,k,map}=posterLayout(area,{sheet,margin,cols,rows}),[left,top]=map;
 const mpp=PX_PT/k,lodMpp=printDetailMpp(view,area,k);
 const pages=[];
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  // This sheet's slice of the poster, in frame metres, and what draws it: a poster's sheet
  // carries its own part of the city, not the whole of it clipped (names are placed for the
  // whole city, so a name across two sheets is the same name on both).
  const sx=c*inner[0],sy=r*inner[1];
  const box=[area[0]+(sx-left)/k,area[1]+(sy-top)/k,area[0]+(sx-left+inner[0])/k,area[1]+(sy-top+inner[1])/k];
  const shown=[Math.max(box[0],area[0]),Math.max(box[1],area[1]),Math.min(box[2],area[2]),Math.min(box[3],area[3])];
  const {ops}=opsForBox(view,cols*rows>1?shown:area,mpp,style,{labelMpp:mpp,avoid,lodMpp,textScale:letterBoost(style)});
  pages.push({size:sheet,map:[margin,margin,inner[0],inner[1]],box,ops,paper:styleFor(style).paper,pageOps:furniture,pageOffset:[sx-margin,sy-margin]});
 }
 // Pages of text after the map (a city key, a street directory): furniture only, in points.
 for(const page of extraPages)pages.push({size:page.size||sheet,map:[0,0,1,1],box:[0,0,1,1],ops:[],pageOps:page.ops||[]});
 return opsToPdf(pages,{style,title,description,sans:styleFor(style).type.pdf==='sans'});
}

function ringOf(t,i,ox,oy){
 const ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 return ring;
}
function nearestOnSegment(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/**
 * The city's features inside `box` as GeoJSON in frame metres, for a tabletop or a GIS.
 * With `doors`, each building's outline is left open where a door faces its nearest
 * street and the door is its own feature, so a tabletop can open it; town walls are cut
 * at their gates the same way.
 */
export function areaFeatures(view,box,{doors=false,classes=['buildings','streets','blocks'],limit=200000}={}){
 const features=[],names=view.names||{};
 const add=(geometry,properties)=>{if(features.length<limit)features.push({type:'Feature',geometry,properties});};
 const inside=b=>b[0]<=box[2]&&b[2]>=box[0]&&b[1]<=box[3]&&b[3]>=box[1];
 for(const water of view.field.water){
  const pts=water.polygon||water.centreline;
  let b=[Infinity,Infinity,-Infinity,-Infinity];
  for(const p of pts)b=[Math.min(b[0],p[0]),Math.min(b[1],p[1]),Math.max(b[2],p[0]),Math.max(b[3],p[1])];
  if(!inside(b))continue;
  const props={kind:'water',water:water.kind,id:water.id,...(water.name?{name:water.name}:{})};
  if(water.polygon)add({type:'Polygon',coordinates:[[...water.polygon,water.polygon[0]]]},props);
  else add({type:'LineString',coordinates:water.centreline},{...props,width_m:water.width_m});
 }
 // Salt flats: dry crust, not water.
 for(const flat of view.field.salt||[]){
  let b=[Infinity,Infinity,-Infinity,-Infinity];
  for(const p of flat.polygon)b=[Math.min(b[0],p[0]),Math.min(b[1],p[1]),Math.max(b[2],p[0]),Math.max(b[3],p[1])];
  if(inside(b))add({type:'Polygon',coordinates:[[...flat.polygon,flat.polygon[0]]]},{kind:'salt_flat',id:flat.id,...(flat.name||names[flat.id]?{name:flat.name||names[flat.id]}:{})});
 }
 // A mining town's workings and a salt town's pans, as the map draws them.
 const cache=view.cache||{};
 if(cache.mines===undefined&&view.field?.slopeAt){
  if(!cache.fieldRoads)cache.fieldRoads=fieldRoads(view.header,id=>view.chunks?.get(id)?.chunk);
  cache.mines=mineWorkings(view.header,view.field,view.header?.plan?.footprint||[],cache.fieldRoads);
 }
 for(const f of worksFeatures(cache.mines,box))add(f.geometry,f.properties);
 // A square, a green or a churchyard between the roads says so on its blocks, with its name.
 const places=new Map((view.header?.plan?.districts||[]).filter(d=>d.place).map(d=>[d.id,{place:d.place,...(names[d.id]?{name:names[d.id]}:{})}]));
 for(const [district,chunk] of view.chunks){
  const c=chunk.chunk,[ox,oy]=c.origin,e=c.enums,place=places.get(district);
  if(classes.includes('blocks'))for(const i of query(chunk,'blocks',...box)){
   const ring=ringOf(c.blocks,i,ox,oy);
   add({type:'Polygon',coordinates:[[...ring,ring[0]]]},{kind:'block',id:featureId(district,'blocks',c.blocks.serial[i]),ward:e['blocks.ward'][c.blocks.ward[i]],...place});
  }
  const streets=query(chunk,'streets',...box);
  if(classes.includes('streets'))for(const i of streets){
   const id=featureId(district,'streets',c.streets.serial[i]);
   add({type:'LineString',coordinates:ringOf(c.streets,i,ox,oy)},{kind:'street',id,class:e['streets.class'][c.streets.class[i]],role:e['streets.role'][c.streets.role[i]],width_m:c.streets.width[i],...(names[id]?{name:names[id]}:{})});
  }
  if(!classes.includes('buildings'))continue;
  const lines=Array.from(streets,i=>ringOf(c.streets,i,ox,oy));
  const cols=useColumns(c);
  for(const i of query(chunk,'buildings',...box)){
   const ring=ringOf(c.buildings,i,ox,oy),id=featureId(district,'buildings',c.buildings.serial[i]);
   const kind=e['buildings.kind'][c.buildings.kind[i]];
   const props={kind,id,storeys:c.buildings.storeys[i],roof:e['buildings.roof'][c.buildings.roof[i]],...(names[id]?{name:names[id]}:{})};
   if(cols){
    props.use=cols.roles[cols.use[i]];
    props.trade=cols.jobs?.[cols.trade?.[i]]||null;
    props.people=cols.people?.[i]??null;
    if(props.use==='inn'&&names[id+':sign'])props.name=names[id+':sign'];
   }
   if(!doors||ring.length<3){add({type:'Polygon',coordinates:[[...ring,ring[0]]]},props);continue;}
   // The door: the middle of the side nearest a street, if a street is near.
   let best=-1,dist=25;
   for(let k=0;k<ring.length;k++){
    const a=ring[k],b=ring[(k+1)%ring.length];
    if(Math.hypot(b[0]-a[0],b[1]-a[1])<2.2)continue;
    const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
    for(const line of lines)for(let v=1;v<line.length;v++){const d=nearestOnSegment(mid,line[v-1],line[v]);if(d<dist){dist=d;best=k;}}
   }
   if(best<0){add({type:'Polygon',coordinates:[[...ring,ring[0]]]},props);continue;}
   const a=ring[best],b=ring[(best+1)%ring.length],l=Math.hypot(b[0]-a[0],b[1]-a[1]),u=[(b[0]-a[0])/l,(b[1]-a[1])/l],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
   const d0=[m[0]-u[0]*.6,m[1]-u[1]*.6],d1=[m[0]+u[0]*.6,m[1]+u[1]*.6];
   add({type:'LineString',coordinates:[d1,...ring.slice(best+1),...ring.slice(0,best+1),d0]},props);
   add({type:'LineString',coordinates:[d0,d1]},{kind:'door',of:id});
  }
 }
 // Town walls, open at their gates; the gates are doors of their own.
 for(const wall of wallLines(view.header)){
  if(!inside(wall.box))continue;
  const gates=inferGates(wall,[...view.chunks.values()]),pts=wall.closed?[...wall.points,wall.points[0]]:wall.points;
  const half=Math.max(2,wall.width*.9);
  let run=[pts[0]];
  for(let k=1;k<pts.length;k++){
   const a=pts[k-1],b=pts[k],l=Math.hypot(b[0]-a[0],b[1]-a[1]),u=[(b[0]-a[0])/(l||1),(b[1]-a[1])/(l||1)];
   const cuts=gates.map(g=>({g,t:(g[0]-a[0])*u[0]+(g[1]-a[1])*u[1]})).filter(({g,t})=>t>0&&t<l&&nearestOnSegment(g,a,b)<wall.width*2).sort((p,q)=>p.t-q.t);
   for(const {t} of cuts){
    const s0=[a[0]+u[0]*(t-half),a[1]+u[1]*(t-half)],s1=[a[0]+u[0]*(t+half),a[1]+u[1]*(t+half)];
    run.push(s0);
    if(run.length>=2)add({type:'LineString',coordinates:run},{kind:'wall',id:wall.id});
    add({type:'LineString',coordinates:[s0,s1]},{kind:'gate',of:wall.id});
    run=[s1];
   }
   run.push(b);
  }
  if(run.length>=2)add({type:'LineString',coordinates:run},{kind:'wall',id:wall.id});
 }
 return {type:'FeatureCollection',features,truncated:features.length>=limit};
}
