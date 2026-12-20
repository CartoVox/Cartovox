/* SPDX-License-Identifier: MIT
 * CartoVox city SVG sink (Delta V15): the paint operations written as SVG, in page
 * pixels, so an export carries exactly the art a tile draws (cartovox-city-paint.js is
 * the canvas sink of the same list). Textures become <pattern>s anchored to the frame,
 * inner strokes become clip paths, relief becomes an embedded PNG.
 */
import {opOrigin,textureVisible,SYMBOL_NAMES} from './cartovox-city-paint.js';
import {texture} from './cartovox-city-art-textures.js';
import {encodePng,base64} from './cartovox-city-art-png.js';
import {mapFaces,LAYERS,FALLBACK_SERIF,FALLBACK_SANS} from './cartovox-city-art-styles.js';
import {curveGuide} from './cartovox-city-labels.js';

/* A style's stack already ends in the bundled fallback. An ASCII-only drawing
   keeps the exact older stack so its SVG stays byte-for-byte the same. */
const needsFallback=text=>[...String(text)].some(ch=>ch.codePointAt(0)>0xFF);
const baseStack=family=>String(family).replace(new RegExp(`,\\s*${FALLBACK_SERIF.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}`),'').replace(new RegExp(`,\\s*${FALLBACK_SANS.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}`),'');

/* The paint layers by name, for the SVG's layer groups. */
const LAYER_NAMES=Object.fromEntries(Object.entries(LAYERS).map(([name,k])=>[k,name]));

const n=v=>{const r=Math.round(v*100)/100;return Object.is(r,-0)?'0':String(r);};
export const escapeXml=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));

/* The path data for an operation, in page pixels. */
function pathData(op,map,scale){
 const s=op.source,closed=op.kind==='polygons'||op.kind==='circles',out=[];
 const [ox,oy]=opOrigin(op),[dx,dy]=op.offset||[0,0],X=x=>n(map.x(x+ox+dx)),Y=y=>n(map.y(y+oy+dy));
 if(s.segments){for(let k=0;k+3<s.segments.length;k+=4)out.push(`M${X(s.segments[k])} ${Y(s.segments[k+1])}L${X(s.segments[k+2])} ${Y(s.segments[k+3])}`);}
 else if(s.points){
  const min=(op.minPx||0)/2;
  for(let k=0;k+2<s.points.length;k+=3){
   const r=Math.max(s.points[k+2]*scale,min),cx=map.x(s.points[k]+ox+dx),cy=map.y(s.points[k+1]+oy+dy);
   out.push(`M${n(cx-r)} ${n(cy)}a${n(r)} ${n(r)} 0 1 0 ${n(2*r)} 0a${n(r)} ${n(r)} 0 1 0 ${n(-2*r)} 0Z`);
  }
 }else if(s.rings){
  for(const ring of s.rings){
   if(ring.length<2)continue;
   out.push('M'+ring.map(p=>`${X(p[0])} ${Y(p[1])}`).join('L')+(closed?'Z':''));
  }
 }else if(op.kind==='ridges'){
  const t=s.chunk.buildings;
  for(const i of s.items){
   const angle=t.angle[i],u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
   for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++){
    const cx=t.ranges[4*r],cy=t.ranges[4*r+1],w=t.ranges[4*r+2],d=t.ranges[4*r+3];
    const along=w>=d?u:v,half=Math.max(0,(Math.max(w,d)-Math.min(w,d))/2);
    out.push(`M${X(cx-along[0]*half)} ${Y(cy-along[1]*half)}L${X(cx+along[0]*half)} ${Y(cy+along[1]*half)}`);
   }
  }
 }else{
  const t=s.chunk[s.cls],o=t.offsets,c=t.coords;
  for(const i of s.items){
   const a=o[i],b=o[i+1];
   if(b-a<2)continue;
   let d=`M${X(c[2*a])} ${Y(c[2*a+1])}`;
   for(let v=a+1;v<b;v++)d+=`L${X(c[2*v])} ${Y(c[2*v+1])}`;
   out.push(closed?d+'Z':d);
  }
 }
 return out.join('');
}

function markPath(mark,k,shift){
 if(mark.kind==='circles')return mark.points.map(([x,y,r])=>`M${n((x-r+shift[0])*k)} ${n((y+shift[1])*k)}a${n(r*k)} ${n(r*k)} 0 1 0 ${n(2*r*k)} 0a${n(r*k)} ${n(r*k)} 0 1 0 ${n(-2*r*k)} 0Z`).join('');
 return mark.rings.map(ring=>'M'+ring.map(p=>`${n((p[0]+shift[0])*k)} ${n((p[1]+shift[1])*k)}`).join('L')+(mark.kind==='polygons'?'Z':'')).join('');
}

/* One <pattern> for a texture at a page scale and angle. */
function patternDef(id,tex,scale,angle,box){
 const k=tex.screen?1:scale,S=tex.size*k,shifts=[];
 for(const a of [-tex.size,0,tex.size])for(const b of [-tex.size,0,tex.size])shifts.push([a,b]);
 const marks=tex.marks.map(mark=>{
  const d=shifts.map(s=>markPath(mark,k,s)).join('');
  const paint=mark.fill?`fill="${mark.fill}"`:`fill="none" stroke="${mark.stroke}" stroke-width="${n(mark.width*k)}" stroke-linecap="round"`;
  return `<path d="${d}" ${paint} opacity="${mark.alpha??1}"/>`;
 }).join('');
 const transform=tex.screen?'':` patternTransform="translate(${n(-box[0]*scale)} ${n(-box[1]*scale)}) rotate(${n(angle*180/Math.PI)})"`;
 return `<pattern id="${id}" patternUnits="userSpaceOnUse" width="${n(S)}" height="${n(S)}"${transform}>${marks}</pattern>`;
}

const SYMBOL_PATHS={
 church:s=>`M${n(s*.5)} 0a${n(s*.5)} ${n(s*.5)} 0 1 0 ${n(-s)} 0a${n(s*.5)} ${n(s*.5)} 0 1 0 ${n(s)} 0ZM0 ${n(-s*.32)}L0 ${n(s*.32)}M${n(-s*.22)} ${n(-s*.08)}L${n(s*.22)} ${n(-s*.08)}`,
 landmark:s=>`M0 ${n(-s*.55)}L${n(s*.42)} 0L0 ${n(s*.55)}L${n(-s*.42)} 0Z`,
 gate:s=>`M${n(-s*.45)} ${n(-s*.3)}h${n(s*.9)}v${n(s*.6)}h${n(-s*.9)}Z`,
};
if(SYMBOL_NAMES.some(name=>!SYMBOL_PATHS[name]))throw Error('Every symbol needs an SVG path.');

/**
 * Operations as an SVG document of `width` × `height` pixels showing `box` (frame
 * metres). pageOps are drawn on top in page pixels (furniture). Resolves to a string; with
 * `fragment`, only its defs and drawing, with no paper, for another SVG to carry.
 */
export async function opsToSvg(ops,{box,width,height,style='plan',paper='#ffffff',pageOps=[],title='',description='',fragment=false}){
 const scale=width/(box[2]-box[0]);
 const frameMap={x:x=>(x-box[0])*scale,y:y=>(y-box[1])*scale},pageMap={x:x=>x,y:y=>y};
 const defs=[],body=[],patternIds=new Map();
 let clipCount=0;
 const sorted=list=>list.map((op,k)=>[op,k]).sort((p,q)=>p[0].layer-q[0].layer||p[1]-q[1]).map(([op])=>op);
 const emit=async(op,map,k)=>{
  if(op.texture&&op.kind!=='paper'&&!textureVisible(style,op.texture,k))return;
  const alpha=op.alpha??1,opacity=alpha<1?` opacity="${n(alpha)}"`:'';
  if(op.kind==='text'){
   for(const item of op.items){
    const px=item.size*k;
    if(px<4)continue;
    const x=map.x(item.x),y=map.y(item.y),deg=(item.angle||0)*180/Math.PI;
    const family=needsFallback(item.text)?item.family:baseStack(item.family);
    const font=`font-family="${escapeXml(family)}" font-size="${n(px)}"${item.italic?' font-style="italic"':''} font-weight="${item.weight||400}"${item.tracking?` letter-spacing="${n(item.tracking*px)}"`:''}`;
    const halo=item.halo?` stroke="${item.halo}" stroke-width="${n((item.haloPx||2.5)*Math.min(1.6,Math.max(.8,px/12)))}" stroke-linejoin="round" paint-order="stroke"`:'';
    if(item.curve&&item.path?.length>1){
     const guide=curveGuide(item.path,item.along??.5);
     if(guide){
      const id=`lp${clipCount++}`;
      defs.push(`<path id="${id}" d="M${guide.points.map(p=>`${n(map.x(p[0]))} ${n(map.y(p[1]))}`).join('L')}" fill="none"/>`);
      let shadow='';
      if(item.shadow){
       if(!defs.some(row=>row.includes('id="label-shadow"')))defs.push(`<filter id="label-shadow" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0.6" dy="0.8" stdDeviation="0.3" flood-color="${item.shadow}" flood-opacity="1"/></filter>`);
       shadow=' filter="url(#label-shadow)"';
      }
      body.push(`<text ${font} dominant-baseline="central" fill="${item.fill}"${halo}${opacity}${shadow}><textPath href="#${id}" startOffset="${n(guide.offset*100)}%" text-anchor="middle">${escapeXml(item.text)}</textPath></text>`);
      continue;
     }
    }
    const shadow=item.shadow?` filter="url(#label-shadow)"`:'';
    if(item.shadow&&!defs.some(row=>row.includes('id="label-shadow"')))defs.push(`<filter id="label-shadow" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0.6" dy="0.8" stdDeviation="0.3" flood-color="${item.shadow}" flood-opacity="1"/></filter>`);
    body.push(`<text x="${n(x)}" y="${n(y)}"${deg?` transform="rotate(${n(deg)} ${n(x)} ${n(y)})"`:''} ${font} text-anchor="${item.align==='left'?'start':'middle'}" dominant-baseline="central" fill="${item.fill}"${halo}${shadow}${opacity}>${escapeXml(item.text)}</text>`);
   }
   return;
  }
  if(op.kind==='image'){
   const r=op.raster,png=await encodePng(r.width,r.height,r.data);
   body.push(`<image href="data:image/png;base64,${base64(png)}" x="${n(map.x(r.box[0]))}" y="${n(map.y(r.box[1]))}" width="${n((r.box[2]-r.box[0])*k)}" height="${n((r.box[3]-r.box[1])*k)}" preserveAspectRatio="none"${opacity}/>`);
   return;
  }
  if(op.kind==='symbols'){
   const p=op.source.points,[ox,oy]=opOrigin(op),shape=SYMBOL_PATHS[op.symbol]||SYMBOL_PATHS.landmark,size=op.sizePx||10;
   for(let i=0;i+1<p.length;i+=2){
    const d=shape(size),t=`translate(${n(map.x(p[i]+ox))} ${n(map.y(p[i+1]+oy))})`;
    if(op.stroke)body.push(`<path transform="${t}" d="${d}" fill="none" stroke="${op.stroke}" stroke-width="2.4" stroke-linejoin="round"${opacity}/>`);
    body.push(op.symbol==='landmark'?`<path transform="${t}" d="${d}" fill="${op.fill}"${opacity}/>`:`<path transform="${t}" d="${d}" fill="none" stroke="${op.fill}" stroke-width="1.3"${opacity}/>`);
   }
   return;
  }
  const patternUrl=()=>{
   const angle=op.textureAngle||0,key=`${op.texture}|${n(angle)}`;
   let id=patternIds.get(key);
   if(!id){id=`t${patternIds.size}`;patternIds.set(key,id);defs.push(patternDef(id,texture(style,op.texture),k,angle,box));}
   return `url(#${id})`;
  };
  if(op.kind==='paper'){body.push(`<rect width="${width}" height="${height}" fill="${patternUrl()}"${opacity}/>`);return;}
  let d=pathData(op,map,k);
  if(op.holes?.length)d+=pathData({kind:'polygons',source:{rings:op.holes}},map,k);
  if(!d)return;
  let clip='';
  if(op.mask){
   const id=`c${clipCount++}`;
   const md=pathData({kind:'polygons',source:{rings:op.mask.rings}},map,k);
   defs.push(`<clipPath id="${id}"><path d="${md}" clip-rule="evenodd"/></clipPath>`);
   clip=` clip-path="url(#${id})"`;
  }else if(op.clip){const id=`c${clipCount++}`;defs.push(`<clipPath id="${id}"><path d="${d}"/></clipPath>`);clip=` clip-path="url(#${id})"`;}
  const width_=Math.max((op.width||0)*k,op.minPx||0);
  const cap=op.cap||'butt',join=op.cap==='round'||op.kind==='circles'?'round':'miter';
  let paint;
  if(op.texture){
   paint=op.kind==='lines'?`fill="none" stroke="${patternUrl()}" stroke-width="${n(width_)}" stroke-linecap="${cap}" stroke-linejoin="round"`:`fill="${patternUrl()}"`;
  }else{
   paint=`fill="${op.fill||'none'}"`;
   if(op.holes?.length)paint+=' fill-rule="evenodd"';
   if(op.stroke)paint+=` stroke="${op.stroke}" stroke-width="${n(width_)}" stroke-linecap="${cap}" stroke-linejoin="${join}"`;
  }
  // What the path draws, as a class a vector editor selects it by: the workings round a
  // mining town, a salt flat (op.group).
  const cls=op.group?` class="${escapeXml(op.group)}"`:'';
  body.push(`<path d="${d}" ${paint}${opacity}${clip}${cls}/>`);
 };
 // Each paint layer is a group of its own, an Inkscape layer in a whole document: the
 // ground, the fields, the water, the streets, the buildings, the names.
 const group=(id,label)=>fragment?`<g id="${id}">`:`<g id="${id}" inkscape:groupmode="layer" inkscape:label="${label}">`;
 let open=null;
 for(const op of sorted(ops)){
  if(op.layer!==open){
   if(open!==null)body.push('</g>');
   open=op.layer;
   const name=LAYER_NAMES[open]||`layer-${open}`;
   body.push(group(`layer-${name}`,name));
  }
  await emit(op,frameMap,scale);
 }
 if(open!==null)body.push('</g>');
 if(pageOps.length){
  body.push(group('layer-furniture','furniture'));
  for(const op of sorted(pageOps))await emit(op,pageMap,1);
  body.push('</g>');
 }
 // The bundled faces the names are lettered in go with the drawing, only those it uses,
 // so a viewer without them letters the sheet as the map does.
 const stacks=new Set();
 for(const op of [...ops,...pageOps])if(op.kind==='text')for(const item of op.items)stacks.add(needsFallback(item.text)?String(item.family):baseStack(item.family));
 const faces=mapFaces([...stacks]);
 if(faces.length)defs.unshift(`<style>${faces.map(face=>`@font-face{font-family:'${face.family}';font-style:${face.style};font-weight:${face.weight};src:url(data:font/woff2;base64,${base64(face.bytes)}) format('woff2');}`).join('')}</style>`);
 // A fragment: the drawing alone, no paper under it, for another SVG to carry.
 if(fragment)return `<defs>${defs.join('')}</defs>${body.join('')}`;
 return `<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`+
  (title?`<title>${escapeXml(title)}</title>`:'')+(description?`<desc>${escapeXml(description)}</desc>`:'')+`<defs>${defs.join('')}</defs><rect width="${width}" height="${height}" fill="${paper}"/>${body.join('')}</svg>\n`;
}
