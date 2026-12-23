/* SPDX-License-Identifier: MIT
 * CartoVox city exports (Delta V15): the whole city or what is on screen as a PNG at a
 * chosen scale (one PNG, written a band of rows at a time, past the old 32,768 pixel
 * canvas cap and never watermarked), an SVG drawing, a PDF sheet or A-series poster, a printed city key or street
 * directory (city-key-sheet.js), a Universal VTT battle map with walls and doors, a
 * square battle map picture named with its grid, GeoJSON, or a 3D model (GLB) of its
 * buildings, walls and ground (cartovox-city-glb.js).
 *
 * Everything is drawn by the tile workers from the same paint operations the map shows
 * (cartovox-city-tiles.js), so an export looks like the screen at its own scale. The
 * dialog opens from the city view's Export button (city-view.js).
 */
import {pngWriter,encodePng,zipStored,base64} from './cartovox-city-art-png.js';
import {furnitureOps,furnitureBoxes,legend,placePdfMapKey,PRINTABLE_PT,MARKER_PX} from './cartovox-city-furniture.js';
import {PAGE_SIZES,PX_PT} from './cartovox-city-art-pdf.js';
import {posterLayout,legendFor,buildingBoxes as cityBuildingBoxes} from './cartovox-city-tiles.js';
import {styleFor,letterBoost} from './cartovox-city-art-styles.js';
import {legendEntries} from './city-view.js';
import {animationFormat} from './city-animate.js';
import {cityAbout} from './city-about.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

const t=(key,values={})=>{
 const live=globalThis.__atlasInterfaceLanguage;
 // A key with a context ("Clear|weather") reads as its word alone.
 return live?live.t(key,values):key.replace(/\|[a-z][a-z0-9-]*$/,'').replace(/\{(\w+)\}/g,(whole,name)=>name in values?String(values[name]):whole);
};
const number=v=>Math.round(v).toLocaleString(document.documentElement.lang||undefined);

/** One PNG's side, the writer's own limit (2^31−1). A picture past the old canvas
 *  cap of 32,768 pixels is still this one image, streamed a band of rows at a time. */
export const PNG_MAX_SIDE=2**31-1;
/** A PNG part drawn by one worker job. */
const PART=2048;
/** The white edge, in points, a printed picture is fitted inside (the PDF's own margin). */
const PRINT_MARGIN=28;
/** A capital letter's height, in ems, in the map faces (about 0.7 in the serif and sans). */
export const CAP_EM=.7;
/** The tabletop map's own limits: squares a side, and its picture's pixels a side. */
const VTT_MAX_SQUARES=200,VTT_MAX_PX=4096;
const GRIDS={'5ft':1.524,'10ft':3.048,'1m':1,'2m':2};
export const DETAIL_MPP=[4,2,1,.5,.25,.1];

function token(){return document.querySelector('meta[name="atlas-session-token"]')?.content||'';}
function safeName(name){return (String(name||'City').replace(/[\\/:*?"<>|]+/g,' ').trim().slice(0,80))||'City';}

/** Save a Blob under a file name, as the app's other exports do. */
export function saveBlob(blob,filename){
 const url=URL.createObjectURL(blob),link=document.createElement('a');
 link.href=url;link.download=filename;
 document.body.append(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}

/** The ground an export covers: [x0, y0, x1, y1] in frame metres. */
export function exportArea(view,which){
 if(which==='view')return view.viewport.box;
 const [x,y,w,h]=view.header.frame.extent;
 return [x,y,x+w,y+h];
}

/** The PNG side the export dialog's first detail keeps a whole city within. */
export const DEFAULT_PNG_SIDE=8192;
/** The finest detail of DETAIL_MPP at which `area` is a PNG at most DEFAULT_PNG_SIDE a side. */
export function defaultDetail(area){
 const fits=mpp=>{const {width,height}=pngSize(area,mpp);return Math.max(width,height)<=DEFAULT_PNG_SIDE;};
 return [...DETAIL_MPP].reverse().find(fits)??DETAIL_MPP[0];
}

/** A sheet of `paper` turned `landscape` or not: [width, height] in points. */
function sheetOf(paper,landscape){
 const [a,b]=PAGE_SIZES[paper]||PAGE_SIZES.A3;
 return landscape?[Math.max(a,b),Math.min(a,b)]:[Math.min(a,b),Math.max(a,b)];
}

/** Points a pixel of a `width` × `height` picture printed as large as `paper` holds it. */
export function printPointsPerPixel(width,height,{paper='A3',landscape=true}={}){
 const [W,H]=sheetOf(paper,landscape);
 return Math.min((W-2*PRINT_MARGIN)/width,(H-2*PRINT_MARGIN)/height);
}

/**
 * The lettering of a `width` × `height` picture that will be printed on `paper`, as times
 * the screen's: its names grow until a screen pixel of type is PX_PT (three quarters of a
 * point) on the sheet, the size the PDF letters at, then grown so a street name's capitals
 * hold the street's millimetre size (about 3.4 mm). A picture small for its paper is never
 * shrunk below that size. Paper 'screen' (a picture for a screen or a virtual tabletop)
 * keeps the screen's own lettering.
 */
export function exportText(width,height,print={},style='plan'){
 if(print.paper==='screen')return 1;
 return Math.max(1,PX_PT/printPointsPerPixel(width,height,print))*letterBoost(style);
}

/** How tall a street name's capitals print, in millimetres. */
export function streetCapMm(style,textScale,pointsPerPixel){
 return styleFor(style).type.street.size*textScale*CAP_EM*pointsPerPixel*25.4/72;
}

/** Pixel size of a PNG of `area` at `mpp`, and whether it must be cut into tiles. */
export function pngSize(area,mpp){
 const width=Math.max(1,Math.round((area[2]-area[0])/mpp)),height=Math.max(1,Math.round((area[3]-area[1])/mpp));
 return {width,height,tiled:Math.max(width,height)>PNG_MAX_SIDE};
}

async function legendKeys(view,area,mpp){
 try{return await view.pool.run('legend',{area,mpp:Math.max(mpp,.25),style:view.style},{priority:5});}
 catch{return [];}
}

/* The ground a page's furniture covers, in frame metres, for the map's names to keep off. */
export function furnitureAvoid(ops,area,mpp){
 return furnitureBoxes(ops).map(([x0,y0,x1,y1])=>[area[0]+x0*mpp,area[1]+y0*mpp,area[0]+x1*mpp,area[1]+y1*mpp]);
}

/* Furniture laid out for a page of width × height units at `mpp` metres a unit. */
export async function furnitureFor(view,area,width,height,mpp,show,unit){
 // A style drawn in a frame (the old map) keeps it on every page, with or without the rest.
 if(!Object.values(show).some(Boolean)&&!styleFor(view.style).border)return [];
 if(show.legend)view.legendKeys=await legendKeys(view,area,mpp);
 // The numbered places of the area exported, on the page's own scale.
 let places=[],inset=null;
 if(show.places){try{({places,inset}=await view.pool.run('places',{area,marker:MARKER_PX*unit*mpp},{priority:5}));}catch{places=[];}}
 const project=p=>[(p[0]-area[0])/mpp,(p[1]-area[1])/mpp];
 const spec={...view.furnitureSpec({unit,show,places,inset,project}),legend:show.legend?legendEntries(view.legendKeys):[]};
 return furnitureOps(spec,view.style,width,height,mpp);
}

/* Draw a page's pixels [x, y, w, h] through the tile workers. */
function renderPart(view,job,part,signal){
 const request=view.pool.submit('render',{...job,part},{priority:-10});
 signal.cancels.add(request.cancel);
 return request.promise.finally(()=>signal.cancels.delete(request.cancel));
}

/**
 * A PNG of `area` at `mpp`, written a band of rows at a time. Resolves to Blob parts.
 * onProgress(done, total) counts drawn parts.
 */
export async function exportPng(view,{area,mpp,show={},print={},onProgress=()=>{},signal={cancels:new Set()}}){
 const {width,height,tiled}=pngSize(area,mpp);
 const furniture=await furnitureFor(view,area,width,height,mpp,show,Math.max(1,Math.min(width,height)/1100));
 const job={area,width,height,style:view.style,furniture,avoid:furnitureAvoid(furniture,area,mpp),textScale:exportText(width,height,print,view.style)};
 const cols=Math.ceil(width/PART);
 if(!tiled){
  const writer=pngWriter(width,height);
  const band=Math.max(64,Math.min(PART,Math.floor(96e6/(width*4))));
  const bands=Math.ceil(height/band),total=bands*cols;
  let done=0;
  const drawBand=b=>{
   const y=b*band,h=Math.min(band,height-y);
   return Promise.all(Array.from({length:cols},(_,c)=>{
    const x=c*PART,w=Math.min(PART,width-x);
    return renderPart(view,job,[x,y,w,h],signal).then(r=>{onProgress(++done,total);return {x,w,pixels:r.pixels};});
   })).then(parts=>{
    const rows=new Uint8Array(width*h*4);
    for(const {x,w,pixels} of parts)for(let r=0;r<h;r++)rows.set(pixels.subarray(r*w*4,(r+1)*w*4),(r*width+x)*4);
    return {rows,h};
   });
  };
  // Draw the next band while this one is compressed.
  let next=drawBand(0);
  for(let b=0;b<bands;b++){
   if(signal.cancelled)throw Object.assign(Error(t('Cancelled.')),{cancelled:true});
   const {rows,h}=await next;
   if(b+1<bands)next=drawBand(b+1);
   await writer.writeRows(rows,h);
  }
  return {parts:await writer.finish(),width,height,type:'image/png',ext:'png'};
 }
 // Only a side the PNG format itself cannot store is cut into tiles. A picture
 // of 40,000 pixels is still the one image above, never a zip and never watermarked.
 const side=8192,tcols=Math.ceil(width/side),trows=Math.ceil(height/side),files=[];
 const total=Math.ceil(side/PART)**2*tcols*trows;
 let done=0;
 for(let r=0;r<trows;r++)for(let c=0;c<tcols;c++){
  const x0=c*side,y0=r*side,w=Math.min(side,width-x0),h=Math.min(side,height-y0),writer=pngWriter(w,h);
  for(let y=0;y<h;y+=PART){
   if(signal.cancelled)throw Object.assign(Error(t('Cancelled.')),{cancelled:true});
   const bh=Math.min(PART,h-y),rows=new Uint8Array(w*bh*4);
   await Promise.all(Array.from({length:Math.ceil(w/PART)},(_,k)=>{
    const x=k*PART,pw=Math.min(PART,w-x);
    return renderPart(view,job,[x0+x,y0+y,pw,bh],signal).then(({pixels})=>{
     onProgress(++done,total);
     for(let q=0;q<bh;q++)rows.set(pixels.subarray(q*pw*4,(q+1)*pw*4),(q*w+x)*4);
    });
   }));
   await writer.writeRows(rows,bh);
  }
  const bytes=new Blob(await writer.finish());
  files.push({name:`row-${String(r+1).padStart(2,'0')}-col-${String(c+1).padStart(2,'0')}.png`,bytes:new Uint8Array(await bytes.arrayBuffer())});
 }
 return {parts:zipStored(files),width,height,type:'application/zip',ext:'zip',tiles:files.length};
}

/** An SVG drawing of `area` at `mpp` metres a pixel, lettered to print on `print.paper`. */
export async function exportSvg(view,{area,mpp,show={},print={}}){
 const {width,height}=pngSize(area,mpp);
 const furniture=await furnitureFor(view,area,width,height,mpp,show,Math.max(1,Math.min(width,height)/1100));
 const {svg}=await view.pool.run('svg',{area,width,height,style:view.style,furniture,avoid:furnitureAvoid(furniture,area,mpp),
  title:view.header.name||'',description:cityAbout(view.header),textScale:exportText(width,height,print,view.style)},{priority:5});
 return {parts:[svg],type:'image/svg+xml',ext:'svg',width,height};
}

async function pdfBuildingBoxes(view,area){
 if(view.chunks)return cityBuildingBoxes(view,area);
 try{return await view.pool.run('building-boxes',{area},{priority:5});}
 catch{return [];}
}

function pdfLegendEntries(view){
 return legendEntries(view.legendKeys||[]);
}

function innerAvoid(furniture,area,map,mpp){
 const [left,top]=map;
 return furnitureBoxes(furniture).map(([x0,y0,x1,y1])=>[
  area[0]+(x0-left)*mpp,area[1]+(y0-top)*mpp,area[0]+(x1-left)*mpp,area[1]+(y1-top)*mpp]);
}

const boxesOverlap=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];

function opBox(op){
 const boxes=furnitureBoxes([op]);
 return boxes[0]||null;
}

/** Slide title, scale or compass off the map key when the only empty ground is under them. */
function moveFurnitureOffKey(ops,keyBox,page){
 const [x0,y0,x1,y1]=page,pad=6;
 const hitting=ops.filter(op=>{const box=opBox(op);return box&&boxesOverlap(box,keyBox);});
 if(!hitting.length)return ops;
 let u=[Infinity,Infinity,-Infinity,-Infinity];
 for(const op of hitting){
  const box=opBox(op);
  u=[Math.min(u[0],box[0]),Math.min(u[1],box[1]),Math.max(u[2],box[2]),Math.max(u[3],box[3])];
 }
 const deltas=[
  [keyBox[2]+pad-u[0],0],[keyBox[0]-pad-u[2],0],[0,keyBox[3]+pad-u[1]],[0,keyBox[1]-pad-u[3]],
 ];
 let chosen=null;
 for(const [dx,dy] of deltas){
  const moved=[u[0]+dx,u[1]+dy,u[2]+dx,u[3]+dy];
  if(moved[0]<x0-1e-6||moved[1]<y0-1e-6||moved[2]>x1+1e-6||moved[3]>y1+1e-6)continue;
  if(boxesOverlap(moved,keyBox))continue;
  chosen=[dx,dy];break;
 }
 if(!chosen)return ops;
 const hit=new Set(hitting);
 return ops.map(op=>hit.has(op)?shift(op,chosen[0],chosen[1]):op);
}

/**
 * Furniture for a PDF poster: title, scale and compass stay on the map; the map
 * key sits in an empty margin when one holds it, else on the map corner that
 * covers the fewest buildings. Coordinates are poster inner points.
 */
export async function layoutPdfFurniture(view,{area,paper='A3',landscape=true,cols=1,rows=1,show={}}){
 const sheet=sheetOf(paper,landscape);
 const margin=PRINT_MARGIN,{map,total}=posterLayout(area,{sheet,margin,cols,rows});
 const [left,top,mw,mh]=map,mppPt=(area[2]-area[0])/mw;
 const unit=Math.max(PX_PT,Math.min(mw,mh)/1100);
 const style=view.style||'plan';
 if(show.legend){
  if(view.chunks)view.legendKeys=legendFor(view,area,Math.max(mppPt,.25),style);
  else view.legendKeys=await legendKeys(view,area,mppPt);
 }
 const rest={...show,legend:false};
 const onMap=await furnitureFor(view,area,mw,mh,mppPt,rest,unit);
 const furniture=onMap.map(op=>shift(op,left,top));
 let keyBox=null;
 const entries=show.legend?pdfLegendEntries(view):[];
 if(entries.length){
  const styleObj=styleFor(style),family=styleObj.type.family;
  const buildings=(await pdfBuildingBoxes(view,area)).map(([x0,y0,x1,y1])=>[
   left+(x0-area[0])/mppPt,top+(y0-area[1])/mppPt,left+(x1-area[0])/mppPt,top+(y1-area[1])/mppPt]);
  const occupied=furnitureBoxes(furniture);
  const heading=(view.furnitureSpec?view.furnitureSpec({unit,show}).legendHeading:null)||'Map key';
  // A city that fills a small sheet may leave no room for the key at full size:
  // a somewhat smaller one is better than one over the houses.
  let placed=null,keyUnit=unit;
  for(const size of [1,.88,.76]){
   const measured=legend({x:0,y:0,entries,heading,style:styleObj,family,unit:unit*size,anchor:'top-left'});
   const spot=placePdfMapKey({inner:total,map,size:[measured.width,measured.height],buildings,occupied,pad:8*unit,margin});
   if(!placed||(spot.hits||0)<placed.hits){placed={...spot,hits:spot.hits||0};keyUnit=unit*size;}
   if(!placed.hits)break;
  }
  const moved=moveFurnitureOffKey(furniture,placed.box,[-margin+PRINTABLE_PT,-margin+PRINTABLE_PT,total[0]+margin-PRINTABLE_PT,total[1]+margin-PRINTABLE_PT]);
  furniture.length=0;furniture.push(...moved);
  furniture.push(...legend({x:placed.x,y:placed.y,entries,heading,style:styleObj,family,unit:keyUnit,anchor:'top-left'}).ops);
  keyBox=placed.box;
 }
 return {furniture,keyBox,mapBox:[left,top,left+mw,top+mh],inner:total,map,mppPt,sheet,margin,avoid:innerAvoid(furniture,area,map,mppPt)};
}

/** A PDF of `area`: one sheet or a poster of cols × rows sheets of `paper`. */
export async function exportPdf(view,{area,paper='A3',landscape=true,cols=1,rows=1,show={}}){
 const laid=await layoutPdfFurniture(view,{area,paper,landscape,cols,rows,show});
 const {bytes}=await view.pool.run('pdf',{area,sheet:laid.sheet,margin:laid.margin,cols,rows,style:view.style,furniture:laid.furniture,avoid:laid.avoid,
  title:view.header.name||'',description:cityAbout(view.header)},{priority:5});
 return {parts:[bytes],type:'application/pdf',ext:'pdf',pages:cols*rows};
}

/**
 * A picture of `area` at `width` × `height` pixels in `style`, as RGBA bytes, drawn by the
 * tile workers a part at a time (the animated export's ground, city-animate.js).
 */
export async function drawPicture(view,{area,width,height,style=view.style,labels=true,signal={cancels:new Set()},onProgress=()=>{}}){
 const job={area,width,height,style,furniture:[],labels};
 const rgba=new Uint8Array(width*height*4),parts=[];
 for(let y=0;y<height;y+=PART)for(let x=0;x<width;x+=PART)parts.push([x,y,Math.min(PART,width-x),Math.min(PART,height-y)]);
 let done=0;
 await Promise.all(parts.map(part=>renderPart(view,job,part,signal).then(({pixels})=>{
  const [x,y,w,h]=part;
  for(let r=0;r<h;r++)rgba.set(pixels.subarray(r*w*4,(r+1)*w*4),((y+r)*width+x)*4);
  onProgress(++done,parts.length);
 })));
 if(signal.cancelled)throw Object.assign(Error(t('Cancelled.')),{cancelled:true});
 return rgba;
}

/** The battle map's picture of the middle of `area`: whole squares of `grid`, up to 200 a side. */
async function battlePicture(view,{area,grid='5ft',signal={cancels:new Set()}}){
 const square=GRIDS[grid]||GRIDS['5ft'],cx=(area[0]+area[2])/2,cy=(area[1]+area[3])/2;
 const half=[Math.min(area[2]-area[0],VTT_MAX_SQUARES*square)/2,Math.min(area[3]-area[1],VTT_MAX_SQUARES*square)/2];
 const nx=Math.max(1,Math.floor(half[0]*2/square)),ny=Math.max(1,Math.floor(half[1]*2/square));
 const box=[cx-nx*square/2,cy-ny*square/2,cx+nx*square/2,cy+ny*square/2];
 const ppg=Math.max(20,Math.min(100,Math.floor(VTT_MAX_PX/Math.max(nx,ny))));
 const width=nx*ppg,height=ny*ppg,job={area:box,width,height,style:view.style,furniture:[]};
 const rgba=new Uint8Array(width*height*4);
 const parts=[];
 for(let y=0;y<height;y+=PART)for(let x=0;x<width;x+=PART)parts.push([x,y,Math.min(PART,width-x),Math.min(PART,height-y)]);
 await Promise.all(parts.map(part=>renderPart(view,job,part,signal).then(({pixels})=>{
  const [x,y,w,h]=part;
  for(let r=0;r<h;r++)rgba.set(pixels.subarray(r*w*4,(r+1)*w*4),((y+r)*width+x)*4);
 })));
 return {png:await encodePng(width,height,rgba),box,squares:[nx,ny],width,height};
}

/** Name a square battle map's picture the way Owlbear Rodeo and Roll20 read its grid:
 * columns × rows of squares at the end, e.g. `Harbour_49x28.png`. */
export function battleMapName(name,[columns,rows]){
 return `${name}_${columns}x${rows}`;
}

/** A square battle map picture of the middle of `area`, its grid in its name. */
export async function exportBattlePng(view,{area,grid='5ft',signal={cancels:new Set()}}){
 const {png,squares,width,height}=await battlePicture(view,{area,grid,signal});
 return {parts:[png],type:'image/png',ext:'png',squares,width,height};
}

/** A Universal VTT battle map of the middle of `area`: walls from buildings, doors to the street. */
export async function exportVtt(view,{area,grid='5ft',signal={cancels:new Set()}}){
 const {png,box,squares:[nx,ny]}=await battlePicture(view,{area,grid,signal});
 const all=await view.pool.run('features',{box,doors:true,classes:['buildings']},{priority:5});
 // Only what lies wholly on the map, so the walls sit on the picture; the frame's corners
 // fix the map to the picture's own edges.
 const within=f=>(f.geometry.type==='Polygon'?f.geometry.coordinates[0]:f.geometry.coordinates).every(p=>p[0]>=box[0]&&p[0]<=box[2]&&p[1]>=box[1]&&p[1]<=box[3]);
 const features=all.features.filter(f=>f.properties.kind!=='water'&&within(f));
 features.push({type:'Feature',geometry:{type:'LineString',coordinates:[[box[0],box[1]],[box[2],box[3]]]},properties:{kind:'frame'}});
 const response=await fetch('/api/vtt-export',{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':token()},
  body:JSON.stringify({format:'dd2vtt',geojson:{type:'FeatureCollection',features},name:view.header.name||'City',grid,image_data_url:'data:image/png;base64,'+base64(png)})});
 const answer=await response.json();
 if(!response.ok)throw Error(answer.error||t('The tabletop map could not be made.'));
 const bytes=Uint8Array.from(atob(answer.data_url.split(',')[1]),c=>c.charCodeAt(0));
 return {parts:[bytes],type:'application/json',ext:'dd2vtt',squares:[nx,ny],doors:features.filter(f=>f.properties.kind==='door').length,walls:features.filter(f=>f.geometry.type==='LineString'&&f.properties.kind!=='door'&&f.properties.kind!=='frame').length};
}

/** GeoJSON of `area`: water, blocks, streets and buildings with their ids and names. */
export async function exportGeojson(view,{area}){
 const collection=await view.pool.run('features',{box:area,doors:false,classes:['buildings','streets','blocks']},{priority:5});
 const head=JSON.stringify({type:'FeatureCollection',name:view.header.name||'City',...(cityAbout(view.header)?{description:cityAbout(view.header)}:{}),crs_note:'Metres in the city frame: x east, y south, origin at the town centre.'}).slice(0,-1)+',"features":[';
 const parts=[head];
 collection.features.forEach((f,k)=>parts.push((k?',':'')+JSON.stringify(f)));
 parts.push(']}\n');
 return {parts,type:'application/geo+json',ext:'geojson',features:collection.features.length};
}

export function shift(op,dx,dy){
 const s=op.source;
 if(op.kind==='text')return {...op,items:op.items.map(i=>({...i,x:i.x+dx,y:i.y+dy}))};
 if(s.points){const p=Float32Array.from(s.points),step=op.kind==='symbols'?2:3;for(let k=0;k<p.length;k+=step){p[k]+=dx;p[k+1]+=dy;}return {...op,source:{...s,points:p}};}
 if(s.segments){const p=Float32Array.from(s.segments);for(let k=0;k<p.length;k+=2){p[k]+=dx;p[k+1]+=dy;}return {...op,source:{...s,segments:p}};}
 return {...op,source:{...s,rings:s.rings.map(r=>r.map(([x,y])=>[x+dx,y+dy]))}};
}

/** A 3D model of `area` (cartovox-city-glb.js): buildings by their storeys and roofs,
    walls and towers, water and ground, its districts and lots as named nodes. */
export async function exportGlb(view,{area}){
 const model=await view.pool.run('glb',{box:area,style:view.style||'plan'},{priority:5});
 return {parts:[model.bytes],type:'model/gltf-binary',ext:'glb',label:t('3D model'),
  buildings:model.buildings,lots:model.lots,triangles:model.triangles,style:view.style||'plan'};
}

/* ---- the dialog --------------------------------------------------------------- */

function el(tag,attrs={},...children){
 const node=document.createElement(tag);
 for(const [k,v] of Object.entries(attrs)){
  if(k==='text'){node.textContent=t(v);node.dataset.i18n=v;}
  else if(k==='html')node.innerHTML=v;
  else if(v===true)node.setAttribute(k,'');
  else if(v!==false&&v!=null)node.setAttribute(k,v);
 }
 node.append(...children);
 return node;
}
function option(value,label,values){const o=el('option',{value});o.textContent=t(label,values);if(!values)o.dataset.i18n=label;return o;}

let dialog=null;

/* Formats another module adds to the dialog (the page's illustrated sheet, city-panels.js):
   {id, label, choiceLabel, choices: [{value, label}], note() → text, furniture (it carries
    the title, key, scale, compass and places the dialog's "On the map" asks for),
    run(view, {area, which, choice, show}) → {parts, type, ext, label?}}. */
const ADDED=new Map();
/** Offer a format of another module's in the export dialog; the last one of an id counts. */
export function addExportFormat(format){ADDED.set(format.id,format);}
// The town as a short film or GIF (TT-7).
addExportFormat(animationFormat({drawPicture,safeName}));

/* The dialog's last choices come back the next time, as the vector map's do. */
const CHOICES_KEY='cartovox.cityExportChoices.v1';
function savedChoices(){
 try{const saved=JSON.parse(globalThis.localStorage?.getItem(CHOICES_KEY)||'null');return saved&&typeof saved==='object'?saved:null;}
 catch{return null;}
}
function rememberChoices(choices){
 try{globalThis.localStorage?.setItem(CHOICES_KEY,JSON.stringify(choices));}catch{/* a full or blocked store just forgets */}
}

/** Open the export dialog for a city view. */
export function openExportDialog(view,{opener=null}={}){
 if(!view.header)return null;
 dialog?.remove();
 const format=el('select',{id:'city-export-format'},
  option('png','PNG image'),option('iso-png','Isometric picture (4K PNG)'),option('svg','SVG drawing'),option('pdf','PDF for print'),option('city-key','City key (PDF)'),option('street-directory','Street directory (PDF)'),
  option('dd2vtt','Universal VTT battle map'),option('battle-png','Battle map picture (Owlbear, Roll20)'),option('geojson','GeoJSON data'),option('glb','3D model (GLB)'));
 for(const added of ADDED.values())format.append(option(added.id,added.label));
 const choice=el('select',{id:'city-export-choice'});
 // An added format's own controls (the animation's), made for this dialog.
 const extras=new Map();
 for(const added of ADDED.values())if(added.controls)extras.set(added.id,added.controls(view,{el,option}));
 const extra=el('div',{id:'city-export-extra'},...extras.values());
 const choiceName=el('span');
 const area=el('select',{id:'city-export-area'},option('city','The whole city'),option('view','What is on screen'));
 const detail=el('select',{id:'city-export-detail'});
 for(const mpp of DETAIL_MPP)detail.append(option(String(mpp),'{metres} m a pixel',{metres:mpp}));
 // The finest detail that keeps the whole city one picture of a sensible size: one metre
 // a pixel made a village 600 pixels wide and a city of two million 17,640.
 detail.value=String(defaultDetail(exportArea(view,'city')));
 const paper=el('select',{id:'city-export-paper'});
 for(const name of Object.keys(PAGE_SIZES))paper.append(option(name,name,{}));
 // A picture for a screen keeps the screen's lettering; a PDF is always on paper.
 const onScreen=option('screen','As on screen');
 paper.append(onScreen);
 paper.value='A3';
 // A picture keeps the screen's lettering until the author picks a paper to print it on.
 let paperChosen=false;
 paper.addEventListener('change',()=>{paperChosen=true;});
 const orientation=el('select',{id:'city-export-orientation'},option('landscape','Landscape'),option('portrait','Portrait'));
 const sheets=el('select',{id:'city-export-sheets'},option('1','One sheet'),option('2','A poster of 2 × 2 sheets'),option('3','A poster of 3 × 3 sheets'),option('4','A poster of 4 × 4 sheets'));
 const grid=el('select',{id:'city-export-grid'},option('5ft','5 ft squares'),option('10ft','10 ft squares'),option('1m','1 m squares'),option('2m','2 m squares'));
 const checks={};
 const check=(key,label,on)=>{const box=el('input',{type:'checkbox',id:`city-export-${key}`});box.checked=on;checks[key]=box;return el('label',{class:'city-export-check'},box,el('span',{text:label}));};
 const note=el('p',{class:'city-export-note',id:'city-export-note',role:'status'});
 const progress=el('progress',{id:'city-export-progress',max:'1',value:'0',hidden:true,'aria-labelledby':'city-export-title'});
 const go=el('button',{type:'submit',class:'btn btn-primary',id:'city-export-go',text:'Export'});
 const stop=el('button',{type:'button',class:'btn btn-ghost',id:'city-export-stop',text:'Stop',disabled:true});
 const close=el('button',{type:'button',class:'btn btn-ghost','data-panel-close':true,'aria-label':t('Close export'),'data-i18n-attrs':'aria-label',html:'&times;'});
 const sheetsRow=el('label',{},el('span',{text:'Sheets'}),sheets);
 const orientationRow=el('label',{},el('span',{text:'Orientation'}),orientation);
 const rows={
  detail:el('label',{},el('span',{text:'Detail'}),detail),
  paper:el('div',{class:'city-export-row'},el('label',{},el('span',{text:'Paper'}),paper),orientationRow,sheetsRow),
  orientation:orientationRow,
  sheets:sheetsRow,
  grid:el('label',{},el('span',{text:'Grid'}),grid),
  choice:el('label',{},choiceName,choice),
  furniture:el('fieldset',{},el('legend',{text:'On the map'}),el('div',{class:'city-export-row'},check('title','Title',true),check('legend','Map key',true),check('scale','Scale bar',true),check('compass','Compass',true),check('places','Numbered places',false))),
 };
 const form=el('form',{method:'dialog'},
  el('div',{class:'city-export-head'},el('h2',{id:'city-export-title',text:'Export the city'}),close),
  el('div',{class:'city-export-row'},el('label',{},el('span',{text:'Format'}),format),el('label',{},el('span',{text:'Area'}),area)),
  rows.detail,rows.paper,rows.grid,rows.choice,extra,rows.furniture,
  el('p',{class:'city-export-note',id:'city-export-style'}),
  note,progress,
  el('div',{class:'city-export-actions'},stop,go));
 dialog=el('dialog',{class:'city-export','aria-labelledby':'city-export-title',id:'city-export'},form);
 document.body.append(dialog);
 const signal={cancels:new Set(),cancelled:false};
 let busy=false;

 let choiceOf=null;
 const describe=()=>{
  const kind=format.value,box=exportArea(view,area.value),mpp=Number(detail.value),added=ADDED.get(kind);
  rows.detail.hidden=!(kind==='png'||kind==='svg');
  const sheetsOf=kind==='city-key'||kind==='street-directory';
  // A picture's paper is the one its lettering is sized to print on.
  const picture=kind==='png'||kind==='svg';
  rows.paper.hidden=kind!=='pdf'&&!sheetsOf&&!picture;
  rows.sheets.hidden=sheetsOf||picture;
  onScreen.hidden=onScreen.disabled=!picture;
  if(picture&&!paperChosen)paper.value='screen';
  if(!picture&&paper.value==='screen')paper.value='A3';
  rows.orientation.hidden=paper.value==='screen';
  const battle=kind==='dd2vtt'||kind==='battle-png';
  rows.grid.hidden=!battle;
  rows.choice.hidden=!added?.choices;
  for(const [id,node] of extras)node.hidden=id!==kind;
  extra.hidden=!extras.has(kind);
  rows.furniture.hidden=battle||kind==='geojson'||kind==='glb'||kind==='iso-png'||sheetsOf||!!added&&!added.furniture;
  area.disabled=battle||sheetsOf;
  if(battle)area.value='view';
  if(sheetsOf)area.value='city';
  if(added?.choices&&choiceOf!==added){
   // The added format's own choices (the illustrated sheet's styles).
   choiceOf=added;
   choiceName.textContent=t(added.choiceLabel);choiceName.dataset.i18n=added.choiceLabel;
   choice.replaceChildren(...added.choices.map(c=>option(c.value,c.label)));
   if(added.choice)choice.value=added.choice;
  }
  const styleNote=dialog.querySelector('#city-export-style');
  // A model or a data file is not drawn in any style (fresh-eyes walk, Delta V16).
  styleNote.hidden=!!added||kind==='geojson';
  styleNote.textContent=t('Drawn in the {style} style, as the map shows it.',{style:t(styleFor(view.style).label)});
  if(added){
   note.textContent=added.note(view);
  }else if(kind==='png'||kind==='svg'){
   const size=pngSize(box,mpp),print={paper:paper.value,landscape:orientation.value==='landscape'};
   const lettering=paper.value==='screen'?t('Names at the size the map shows them.')
    :t('Names sized to print on {paper}: street names {mm} mm tall.',{paper:paper.value,
     mm:decimalText(streetCapMm(view.style,exportText(size.width,size.height,print,view.style),printPointsPerPixel(size.width,size.height,print)).toFixed(1))});
   note.textContent=(size.tiled?t('{width} × {height} pixels: too large for one image, so it comes as a zip of tiles of 8,192 pixels.',{width:number(size.width),height:number(size.height)})
    :t('{width} × {height} pixels.',{width:number(size.width),height:number(size.height)}))+' '+lettering;
  }else if(kind==='pdf'){
   note.textContent=t('Vector pages: every street and roof stays sharp at any print size.');
  }else if(kind==='city-key'){
   note.textContent=t('The whole city with a lettered grid and its numbered places, then pages listing the places, the districts and their trades, the town’s services and notable people, and its history by era.');
  }else if(kind==='street-directory'){
   note.textContent=t('The whole city with a lettered grid, then every named street in alphabetical order with the squares it passes through.');
  }else if(kind==='dd2vtt'){
   note.textContent=t('The middle of the screen, up to 200 squares a side, with walls from every building and a door on the side facing the street.');
  }else if(kind==='battle-png'){
   note.textContent=t('The middle of the screen in whole squares, up to 200 a side. The file name ends in its columns and rows (as in 49x28), which Owlbear Rodeo and Roll20 read to lay their grid on it.');
  }else if(kind==='iso-png'){
   note.textContent=t('True 2:1 isometric 4K picture (4,096 pixels across), with building heights by purpose, roofs in the city’s look and 3D cast shadows.');
  }else if(kind==='glb'){
   note.textContent=t('Every building raised by its purpose and storeys under its own roof in the city’s look, the town walls and towers, water and the ground, in metres. Districts and lots are named parts of the model.');
  }else note.textContent=t('Water, blocks, streets and buildings in metres, with their ids and names.');
 };
 // Only a value a select still offers comes back.
 const saved=savedChoices();
 if(saved){
  for(const [select,value] of [[format,saved.format],[detail,saved.detail],[paper,saved.paper],[orientation,saved.orientation],[sheets,saved.sheets],[grid,saved.grid]]){
   if(typeof value==='string'&&[...select.options].some(o=>o.value===value))select.value=value;
  }
  for(const [key,box] of Object.entries(checks))if(typeof saved.show?.[key]==='boolean')box.checked=saved.show[key];
 }
 for(const control of [format,area,detail,paper,orientation,sheets,grid,choice])control.addEventListener('change',describe);
 extra.addEventListener('change',describe);extra.addEventListener('input',describe);
 describe();

 // Export is disabled while it works and Stop is the one thing to press; the
 // focus moves between them so it never falls to the page.
 const refocus=()=>{if(!dialog?.open)return;const held=document.activeElement;if(!held||held===document.body||held===stop||held.disabled)go.focus();};
 const finish=()=>{busy=false;go.disabled=false;stop.disabled=true;progress.hidden=true;for(const c of [format,area,detail,paper,orientation,sheets,grid,choice,...extras.values()])c.disabled=false;describe();refocus();};
 stop.addEventListener('click',()=>{signal.cancelled=true;for(const cancel of signal.cancels)cancel();note.textContent=t('Stopped.');});
 close.addEventListener('click',()=>{if(busy)stop.click();dialog.close();});
 dialog.addEventListener('close',()=>{dialog.remove();dialog=null;opener?.focus();});
 form.addEventListener('submit',async event=>{
  event.preventDefault();
  if(busy)return;
  busy=true;signal.cancelled=false;go.disabled=true;stop.disabled=false;
  for(const c of [format,area,detail,paper,orientation,sheets,grid,choice,...extras.values()])c.disabled=true;
  stop.focus();
  progress.hidden=false;progress.value=0;
  const kind=format.value,box=exportArea(view,area.value),mpp=Number(detail.value);
  const show={title:checks.title.checked,legend:checks.legend.checked,scale:checks.scale.checked,compass:checks.compass.checked,places:checks.places.checked};
  rememberChoices({format:kind,detail:detail.value,paper:paper.value,orientation:orientation.value,sheets:sheets.value,grid:grid.value,show});
  const name=safeName(view.header.name);
  const started=performance.now();
  try{
   note.textContent=t('Drawing the export…');
   let out;
   const print={paper:paper.value,landscape:orientation.value==='landscape'};
   if(kind==='png')out=await exportPng(view,{area:box,mpp,show,print,signal,onProgress:(d,n)=>{progress.value=d/n;}});
   else if(kind==='svg')out=await exportSvg(view,{area:box,mpp,show,print});
   else if(kind==='pdf'){const n=Number(sheets.value);out=await exportPdf(view,{area:box,paper:paper.value,landscape:orientation.value==='landscape',cols:n,rows:n,show});}
   else if(kind==='city-key'||kind==='street-directory'){
    const sheets=await import('./city-key-sheet.js');
    const make=kind==='city-key'?sheets.exportCityKey:sheets.exportStreetDirectory;
    out=await make(view,{area:box,paper:paper.value,landscape:orientation.value==='landscape'});
   }
   else if(kind==='dd2vtt')out=await exportVtt(view,{area:box,grid:grid.value,signal});
   else if(kind==='battle-png')out=await exportBattlePng(view,{area:box,grid:grid.value,signal});
   else if(kind==='iso-png'){
    const {exportIsometricPng}=await import('./city-oblique.js');
    out=await exportIsometricPng(view,{area:box,side:4096,signal});
   }
   else if(kind==='glb')out=await exportGlb(view,{area:box});
   else if(ADDED.has(kind))out=await ADDED.get(kind).run(view,{area:box,which:area.value,choice:choice.value,show,signal,
    onProgress:(d,n)=>{progress.value=d/n;},setNote:text=>{note.textContent=text;}});
   else out=await exportGeojson(view,{area:box});
   let filename,bytes;
   if(out.url){
    // Written by the export job: saved from its address, never held whole here.
    filename=out.filename;bytes=out.bytes||0;
    const link=document.createElement('a');
    link.href=out.url;link.download=filename;document.body.append(link);link.click();link.remove();
   }else{
    const blob=new Blob(out.parts,{type:out.type});
    filename=kind==='battle-png'?`${battleMapName(name,out.squares)}.${out.ext}`:`${name} (${out.label||t(styleFor(view.style).label)}).${out.ext}`;
    bytes=blob.size;
    saveBlob(blob,filename);
   }
   view.lastExport={kind,bytes,ms:Math.round(performance.now()-started),...Object.fromEntries(Object.entries(out).filter(([k])=>k!=='parts'))};
   note.textContent=t('Saved {name} ({size} MB) in {seconds} s.',{name:filename,size:decimalText((bytes/1e6).toFixed(1)),seconds:decimalText(((performance.now()-started)/1000).toFixed(1))});
   busy=false;go.disabled=false;stop.disabled=true;progress.hidden=true;
   for(const c of [format,area,detail,paper,orientation,sheets,grid,choice,...extras.values()])c.disabled=false;
   area.disabled=kind==='dd2vtt'||kind==='battle-png'||kind==='city-key'||kind==='street-directory';
   refocus();
  }catch(error){
   finish();
   note.textContent=error.cancelled?t('Stopped.'):t('The export could not be made: {error}',{error:error.message||String(error)});
  }
 });
 dialog.showModal();
 return dialog;
}
