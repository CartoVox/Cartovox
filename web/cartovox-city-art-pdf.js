/* SPDX-License-Identifier: MIT
 * CartoVox city PDF sink (Delta V15): the paint operations written as vector PDF pages,
 * one sheet or a poster cut into A-series pages, so a print carries the art a tile
 * draws. Paths stay paths; textures become tiling patterns anchored to the frame; relief
 * is an image with a soft mask; names use the standard Times and Helvetica faces.
 *
 * Written from the PDF 1.4 object model directly (no library): a catalogue, a page tree,
 * one content stream per page, deflated with the platform's CompressionStream.
 */
import {opOrigin,textureVisible} from './cartovox-city-paint.js';
import {texture} from './cartovox-city-art-textures.js';
import {parseColour} from './cartovox-city-art-styles.js';
import {measureEm,glyphsAlong} from './cartovox-city-labels.js';

const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>name in values?String(values[name]):match);

/** A-series sheets in points, portrait. */
export const PAGE_SIZES={A4:[595.28,841.89],A3:[841.89,1190.55],A2:[1190.55,1683.78],A1:[1683.78,2383.94],A0:[2383.94,3370.39],Letter:[612,792],Tabloid:[792,1224]};
/** A screen pixel on paper: 1/96 inch. */
export const PX_PT=.75;

async function deflate(bytes){
 const stream=new Blob([bytes]).stream().pipeThrough(new CompressionStream('deflate'));
 return new Uint8Array(await new Response(stream).arrayBuffer());
}
/* PDF bytes are bytes: text already in WinAnsi (winAnsi below) is written one byte a
   character. Encoded as UTF-8, a curly apostrophe (0x92) or an é (0xe9) came out as two
   bytes, which a reader shows as "Â’" and "Ã©". */
const enc={encode(text){const out=new Uint8Array(text.length);for(let i=0;i<text.length;i++)out[i]=text.charCodeAt(i)&255;return out;}};
const f=v=>{const r=Math.round(v*1000)/1000;return Object.is(r,-0)?'0':String(r);};
const rgb=c=>{const p=parseColour(c);return [p[0]/255,p[1]/255,p[2]/255,p[3]];};

/* Text in WinAnsi, the encoding the standard fonts carry. */
const WIN={'€':0x80,'‚':0x82,'„':0x84,'…':0x85,'‘':0x91,'’':0x92,'“':0x93,'”':0x94,'•':0x95,'–':0x96,'—':0x97,'™':0x99,'Œ':0x8c,'œ':0x9c,'Š':0x8a,'š':0x9a,'Ž':0x8e,'ž':0x9e,'Ÿ':0x9f};
export function winAnsi(text){
 let out='';
 for(const ch of text){
  let code=WIN[ch]??ch.codePointAt(0);
  if(code>255||(code>=0x80&&code<0xa0&&!Object.values(WIN).includes(code))){
   const plain=ch.normalize('NFD').replace(/[̀-ͯ]/g,'');
   code=plain.length===1&&plain.codePointAt(0)<128?plain.codePointAt(0):0x3f;
  }
  const c=String.fromCharCode(code);
  out+=c==='('||c===')'||c==='\\'?'\\'+c:code<32?' ':c;
 }
 return out;
}

/* ---- the fallback face ---------------------------------------------------
 * The standard Times and Helvetica faces are WinAnsi only. A tongue's or an
 * import's extended-Latin/IPA letter gets a run in DejaVu instead: the subset
 * beside this file was cut from Matplotlib's DejaVu and is embedded as a
 * Type0/Identity-H font, so the text stays selectable. ASCII-only drawings
 * never load or embed it, and keep the exact bytes they had before.
 */
const fallbackCache=new Map();
function standardChar(ch){return ch.codePointAt(0)<256||WIN[ch]!==undefined;}
async function fallbackAsset(file){
 const url=new URL('./vendor/fonts/'+file,import.meta.url);
 if(typeof process!=='undefined'&&process.versions?.node){
  const {readFileSync}=await import('node:fs');
  return readFileSync(url);
 }
 const response=await fetch(url);
 if(!response.ok)throw Error(t('The fallback face could not be read.'));
 return new Uint8Array(await response.arrayBuffer());
}
async function loadFallback(sans){
 const family=sans?'Sans':'Serif';
 if(fallbackCache.has(family))return fallbackCache.get(family);
 const issue=(async()=>{
  const bytes=await fallbackAsset(`CartoVoxFallback${family}.ttf`);
  const meta=JSON.parse((await fallbackAsset(`CartoVoxFallback${family}.json`)).toString());
  return {bytes:new Uint8Array(bytes),meta,family:family};
 })();
 fallbackCache.set(family,issue);
 return issue;
}
function fallbackRuns(text,meta){
 const runs=[];
 for(const ch of [...String(text)]){
  const cp=ch.codePointAt(0);
  const isFallback=!standardChar(ch)&&Boolean(meta.chars[String(cp)]);
  if(!runs.length||runs.at(-1).fallback!==isFallback)runs.push({text:ch,fallback:isFallback});
  else runs.at(-1).text+=ch;
 }
 return runs;
}
function fallbackWidth(text,meta,size){
 let width=0;
 for(const ch of text)width+=(meta.chars[String(ch.codePointAt(0))]?.[1]??1000)/1000*size;
 return width;
}
async function fallbackFont(doc,asset){
 const {bytes,meta,family}=asset;
 const compressed=await deflate(bytes);
 const fontFile=doc.add(`<< /Length ${compressed.length} /Length1 ${bytes.length} /Filter /FlateDecode >>`,compressed);
 const descriptor=doc.add(`<< /Type /FontDescriptor /FontName /CartoVoxFallback${family} /Flags 32 /FontBBox [${meta.bbox.join(' ')}] /ItalicAngle 0 /Ascent ${meta.ascent} /Descent ${meta.descent} /CapHeight ${meta.ascent} /StemV 80 /FontFile2 ${fontFile} 0 R >>`);
 const widths=[];
 const byGid=new Map();
 for(const [cp,[gid,width]] of Object.entries(meta.chars)){
  byGid.set(gid,cp);
  widths.push(`${gid} [${width}]`);
 }
 const cid=doc.add(`<< /Type /Font /Subtype /CIDFontType2 /BaseFont /CartoVoxFallback${family} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor ${descriptor} 0 R /DW 1000 /W [${widths.join(' ')}] /CIDToGIDMap /Identity >>`);
 const chars=[...byGid].map(([gid,cp])=>`<${gid.toString(16).padStart(4,'0')}> <${Number(cp).toString(16).padStart(4,'0')}>`);
 const blocks=[];
 for(let i=0;i<chars.length;i+=100)blocks.push(`${chars.slice(i,i+100).length} beginbfchar\n${chars.slice(i,i+100).join('\n')}\nendbfchar`);
 const cmap=enc.encode(`/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def /CMapName /Adobe-Identity-UCS def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n${blocks.join('\n')}\nendcmap CMapName currentdict /CMap defineresource pop end end`);
 const cmapId=doc.add(`<< /Length ${cmap.length} >>`,cmap);
 const type0=doc.add(`<< /Type /Font /Subtype /Type0 /BaseFont /CartoVoxFallback${family} /Encoding /Identity-H /DescendantFonts [${cid} 0 R] /ToUnicode ${cmapId} 0 R >>`);
 return {id:'F7',fontFile,meta,type0};
}

const FONTS=[['F1','Times-Roman'],['F2','Times-Italic'],['F3','Times-Bold'],['F4','Helvetica'],['F5','Helvetica-Oblique'],['F6','Helvetica-Bold']];
function fontId(item,sans){
 const bold=(item.weight||400)>=600;
 if(sans)return bold?'F6':item.italic?'F5':'F4';
 return bold?'F3':item.italic?'F2':'F1';
}

/* One page's content: transformed paths, then page furniture. */
class PageWriter{
 constructor(doc,page){
  this.doc=doc;this.page=page;this.out=[];this.alphas=new Map();this.patterns=new Map();this.xObjects=[];
 }
 alpha(a){
  if(a>=1)return '';
  const key=f(a);
  if(!this.alphas.has(key))this.alphas.set(key,`GS${this.alphas.size}`);
  return `/${this.alphas.get(key)} gs `;
 }
 push(s){this.out.push(s);}
}

// Share the four cubic arcs of a unit disc, including outlined crowns.
// The form inherits the current colours. Compensate for its radius so
// differently sized trees share one pen width.
function discs(w,op,frame,unit,minR,width){
 const id=op.stroke?'Crown':'Dot';
 if(!w.xObjects.some(([name])=>name===id)){
  const path=tracePath(1,{source:{points:[0,0,1]}},true,0);
  const data=enc.encode(path+(op.stroke?' B':' f'));
  const form=w.doc.add('<< /Type /XObject /Subtype /Form /BBox [-2 -2 2 2] /Resources << >> /Length __ >>',data);
  w.xObjects.push([id,form]);
 }
 const p=op.source.points,[ox,oy]=opOrigin(op),[dx,dy]=op.offset||[0,0];
 const [r,g,b,a]=rgb(op.fill);
 w.push(`q ${frame} cm ${w.alpha((op.alpha??1)*a)}${f(r)} ${f(g)} ${f(b)} rg`);
 if(op.stroke)w.push(rgb(op.stroke).slice(0,3).map(f).join(' ')+' RG');
 for(let i=0;i<p.length;i+=3){
  const radius=Math.max(1,Math.round(8*Math.max(minR,p[i+2])*unit))/8;
  const x=Math.round((p[i]+ox+dx)*unit),y=Math.round((p[i+1]+oy+dy)*unit);
  const pen=op.stroke?f(width/radius)+' w ':'';
  w.push(`q ${radius} 0 0 ${radius} ${x} ${y} cm ${pen}/${id} Do Q`);
 }
 w.push('Q');
}

function tracePath(unit,op,closed,minR){
 const s=op.source,[ox,oy]=opOrigin(op),[dx,dy]=op.offset||[0,0],X=x=>Math.round((x+ox+dx)*unit),Y=y=>Math.round((y+oy+dy)*unit),parts=[];
 if(s.segments){for(let k=0;k+3<s.segments.length;k+=4)parts.push(`${X(s.segments[k])} ${Y(s.segments[k+1])} m ${X(s.segments[k+2])} ${Y(s.segments[k+3])} l`);}
 else if(s.points){
  const K=.5523;
  for(let k=0;k+2<s.points.length;k+=3){
   const x=(s.points[k]+ox+dx)*unit,y=(s.points[k+1]+oy+dy)*unit,r=Math.max(s.points[k+2],minR)*unit,c=r*K;
   parts.push(`${f(x+r)} ${f(y)} m ${f(x+r)} ${f(y+c)} ${f(x+c)} ${f(y+r)} ${f(x)} ${f(y+r)} c ${f(x-c)} ${f(y+r)} ${f(x-r)} ${f(y+c)} ${f(x-r)} ${f(y)} c ${f(x-r)} ${f(y-c)} ${f(x-c)} ${f(y-r)} ${f(x)} ${f(y-r)} c ${f(x+c)} ${f(y-r)} ${f(x+r)} ${f(y-c)} ${f(x+r)} ${f(y)} c h`);
  }
 }else if(s.rings){
  for(const ring of s.rings){
   if(ring.length<2)continue;
   parts.push(`${X(ring[0][0])} ${Y(ring[0][1])} m `+ring.slice(1).map(p=>`${X(p[0])} ${Y(p[1])} l`).join(' ')+(closed?' h':''));
  }
 }else if(op.kind==='ridges'){
  const t=s.chunk.buildings;
  for(const i of s.items){
   const angle=t.angle[i],u=[Math.cos(angle),Math.sin(angle)],v=[-u[1],u[0]];
   for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++){
    const cx=t.ranges[4*r],cy=t.ranges[4*r+1],ww=t.ranges[4*r+2],d=t.ranges[4*r+3];
    const along=ww>=d?u:v,half=Math.max(0,(Math.max(ww,d)-Math.min(ww,d))/2);
    parts.push(`${X(cx-along[0]*half)} ${Y(cy-along[1]*half)} m ${X(cx+along[0]*half)} ${Y(cy+along[1]*half)} l`);
   }
  }
 }else{
  const t=s.chunk[s.cls],o=t.offsets,c=t.coords;
  for(const i of s.items){
   const a=o[i],b=o[i+1];
   if(b-a<2)continue;
   let d=`${X(c[2*a])} ${Y(c[2*a+1])} m`;
   for(let v=a+1;v<b;v++)d+=` ${X(c[2*v])} ${Y(c[2*v+1])} l`;
   parts.push(closed?d+' h':d);
  }
 }
 return parts.join('\n');
}

/* A tiling pattern for a texture, its matrix mapping pattern metres onto the page. */
function patternObject(doc,tex,matrix){
 const shifts=[];for(const a of [-tex.size,0,tex.size])for(const b of [-tex.size,0,tex.size])shifts.push([a,b]);
 const gs=new Map(),body=[];
 for(const mark of tex.marks){
  const a=mark.alpha??1,key=f(a);
  if(!gs.has(key))gs.set(key,`GS${gs.size}`);
  const [r,g,b]=rgb(mark.fill||mark.stroke);
  let path='';
  for(const [sx,sy] of shifts){
   if(mark.kind==='circles'){const K=.5523;for(const [x0,y0,rr] of mark.points){const x=x0+sx,y=y0+sy,c=rr*K;path+=`${f(x+rr)} ${f(y)} m ${f(x+rr)} ${f(y+c)} ${f(x+c)} ${f(y+rr)} ${f(x)} ${f(y+rr)} c ${f(x-c)} ${f(y+rr)} ${f(x-rr)} ${f(y+c)} ${f(x-rr)} ${f(y)} c ${f(x-rr)} ${f(y-c)} ${f(x-c)} ${f(y-rr)} ${f(x)} ${f(y-rr)} c ${f(x+c)} ${f(y-rr)} ${f(x+rr)} ${f(y-c)} ${f(x+rr)} ${f(y)} c h\n`;}}
   else for(const ring of mark.rings)path+=`${f(ring[0][0]+sx)} ${f(ring[0][1]+sy)} m `+ring.slice(1).map(p=>`${f(p[0]+sx)} ${f(p[1]+sy)} l`).join(' ')+(mark.kind==='polygons'?' h':'')+'\n';
  }
  body.push(`/${gs.get(key)} gs `+(mark.fill?`${f(r)} ${f(g)} ${f(b)} rg\n${path}f`:`${f(r)} ${f(g)} ${f(b)} RG ${f(mark.width)} w 1 J 1 j\n${path}S`));
 }
 const states=[...gs].map(([a,id])=>`/${id} << /ca ${a} /CA ${a} >>`).join(' ');
 const content=enc.encode(body.join('\n'));
 return doc.add(`<< /Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 ${f(tex.size)} ${f(tex.size)}] /XStep ${f(tex.size)} /YStep ${f(tex.size)} /Resources << /ExtGState << ${states} >> >> /Matrix [${matrix.map(f).join(' ')}] /Length ${content.length} >>`,content);
}

class PdfDocument{
 constructor(){this.objects=[];}
 /** Reserve an object number; fill it later with set(). */
 reserve(){this.objects.push(null);return this.objects.length;}
 set(id,dict,stream=null){this.objects[id-1]={dict,stream};}
 add(dict,stream=null){const id=this.reserve();this.set(id,dict,stream);return id;}
 bytes(root,info){
  const parts=[enc.encode('%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')],offsets=[];
  let at=parts[0].length;
  this.objects.forEach((o,i)=>{
   offsets.push(at);
   const head=enc.encode(`${i+1} 0 obj\n${o.dict}\n`);parts.push(head);at+=head.length;
   if(o.stream){const s=enc.encode('stream\n');parts.push(s,o.stream);const e=enc.encode('\nendstream\n');parts.push(e);at+=s.length+o.stream.length+e.length;}
   const end=enc.encode('endobj\n');parts.push(end);at+=end.length;
  });
  const xref=`xref\n0 ${this.objects.length+1}\n0000000000 65535 f \n`+offsets.map(o=>`${String(o).padStart(10,'0')} 00000 n \n`).join('');
  parts.push(enc.encode(xref+`trailer\n<< /Size ${this.objects.length+1} /Root ${root} 0 R /Info ${info} 0 R >>\nstartxref\n${at}\n%%EOF\n`));
  return parts;
 }
}

/* Text items, centred on their point (or starting at it, `align: 'left'`), in page points
   through `toPage`. With a fallback face, an extended-Latin run is set in DejaVu while
   the ASCII runs keep the style's standard face; an ASCII-only item takes the old path
   and writes the same bytes as before. */
function writeGlyph(w,item,font,str,size,x,y,angle,alpha,mode){
 const a=-angle,c=Math.cos(a),s=Math.sin(a);
 const bx=x+s*size*.34,by=y-c*size*.34;
 const tc=(item.tracking||0)*size,tm=`${f(c)} ${f(s)} ${f(-s)} ${f(c)} ${f(bx)} ${f(by)} Tm`;
 if(mode==='shadow'&&item.shadow){
  const [r,g,b]=rgb(item.shadow);
  w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} rg BT /${font} ${f(size)} Tf ${f(tc)} Tc 0 Tr ${f(c)} ${f(s)} ${f(-s)} ${f(c)} ${f(bx+size*.06)} ${f(by-size*.08)} Tm (${str}) Tj ET Q`);
  return;
 }
 if(mode==='halo'&&item.halo){
  const [r,g,b]=rgb(item.halo),hw=(item.haloPx||2.5)*PX_PT*Math.min(1.6,Math.max(.8,size/9));
  w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} RG ${f(hw)} w 1 j BT /${font} ${f(size)} Tf ${f(tc)} Tc 1 Tr ${tm} (${str}) Tj ET Q`);
  return;
 }
 const [r,g,b]=rgb(item.fill);
 w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} rg BT /${font} ${f(size)} Tf ${f(tc)} Tc 0 Tr ${tm} (${str}) Tj ET Q`);
}
function writeText(w,items,toPage,k,sans,alpha,fallback=null){
 for(const item of items){
  const size=item.size*k;
  if(size<3)continue;
  if(item.curve&&item.path?.length>1&&!(fallback&&fallbackRuns(item.text,fallback.meta).some(run=>run.fallback))){
   const glyphs=glyphsAlong(item.text,item.path,{size:item.size,tracking:item.tracking||0,italic:!!item.italic,along:item.along??.5});
   if(glyphs.length>1){
    const font=fontId(item,sans);
    for(const glyph of glyphs){
     const [X,Y]=toPage(glyph.x,glyph.y),str=winAnsi(glyph.ch);
     if(item.shadow)writeGlyph(w,item,font,str,size,X,Y,glyph.angle,alpha,'shadow');
     if(item.halo)writeGlyph(w,item,font,str,size,X,Y,glyph.angle,alpha,'halo');
     writeGlyph(w,item,font,str,size,X,Y,glyph.angle,alpha,'fill');
    }
    continue;
   }
  }
  const [X,Y]=toPage(item.x,item.y),a=-(item.angle||0),c=Math.cos(a),s=Math.sin(a);
  const tracking=item.tracking||0;
  const runs=fallback?fallbackRuns(item.text,fallback.meta):[{text:item.text,fallback:false}];
  if(!runs.some(run=>run.fallback)){
   const width=measureEm(item.text,{caps:false,tracking,italic:item.italic})*size;
   const lead=item.align==='left'?0:-width/2;
   const bx=X+c*lead-s*(-size*.34),by=Y+s*lead+c*(-size*.34);
   const font=fontId(item,sans),str=winAnsi(item.text),tc=tracking*size;
   const tm=`${f(c)} ${f(s)} ${f(-s)} ${f(c)} ${f(bx)} ${f(by)} Tm`;
   if(item.shadow){
    const [r,g,b]=rgb(item.shadow);
    w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} rg BT /${font} ${f(size)} Tf ${f(tc)} Tc 0 Tr ${f(c)} ${f(s)} ${f(-s)} ${f(c)} ${f(bx+size*.06)} ${f(by-size*.08)} Tm (${str}) Tj ET Q`);
   }
   if(item.halo){
    const [r,g,b]=rgb(item.halo),hw=(item.haloPx||2.5)*PX_PT*Math.min(1.6,Math.max(.8,size/9));
    w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} RG ${f(hw)} w 1 j BT /${font} ${f(size)} Tf ${f(tc)} Tc 1 Tr ${tm} (${str}) Tj ET Q`);
   }
   const [r,g,b]=rgb(item.fill);
   w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} rg BT /${font} ${f(size)} Tf ${f(tc)} Tc 0 Tr ${tm} (${str}) Tj ET Q`);
   continue;
  }
  const len=run=>[...run.text].length;
  const runWidth=run=>run.fallback
   ? fallbackWidth(run.text,fallback.meta,size)+tracking*size*Math.max(0,len(run)-1)
   : measureEm(run.text,{caps:false,tracking,italic:item.italic})*size;
  const width=runs.reduce((sum,run)=>sum+runWidth(run),0);
  let cursor=item.align==='left'?0:-width/2;
  for(const run of runs){
   const bx=X+c*cursor-s*(-size*.34),by=Y+s*cursor+c*(-size*.34);
   const font=run.fallback?fallback.id:fontId(item,sans);
   const str=run.fallback?`<${[...run.text].map(ch=>fallback.meta.chars[String(ch.codePointAt(0))][0].toString(16).padStart(4,'0')).join('')}>`:`(${winAnsi(run.text)})`;
   const tc=tracking*size,tm=`${f(c)} ${f(s)} ${f(-s)} ${f(c)} ${f(bx)} ${f(by)} Tm`;
   if(item.halo){
    const [r,g,b]=rgb(item.halo),hw=(item.haloPx||2.5)*PX_PT*Math.min(1.6,Math.max(.8,size/9));
    w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} RG ${f(hw)} w 1 j BT /${font} ${f(size)} Tf ${f(tc)} Tc 1 Tr ${tm} ${str} Tj ET Q`);
   }
   const [r,g,b]=rgb(item.fill);
   w.push(`q ${w.alpha(alpha)}${f(r)} ${f(g)} ${f(b)} rg BT /${font} ${f(size)} Tf ${f(tc)} Tc 0 Tr ${tm} ${str} Tj ET Q`);
   cursor+=runWidth(run);
  }
 }
}

async function writeOps(doc,w,ops,{toPage,k,cm,style,sans,fallback}){
 // Quarter-point integer coordinates keep whole towns compact. At close
 // scales keep fine nib detail. Round in frame space across poster seams.
 const grid=k<1?.25:1/32,unit=k/grid,frame=[grid,0,0,-grid,f(cm[4]),f(cm[5])].join(' ');
 const sorted=ops.map((op,i)=>[op,i]).sort((p,q)=>p[0].layer-q[0].layer||p[1]-q[1]).map(([op])=>op);
 for(const op of sorted){
  if(op.texture&&op.kind!=='paper'&&!textureVisible(style,op.texture,k/PX_PT))continue;
  const alpha=op.alpha??1;
  if(op.kind==='text'){writeText(w,op.items,toPage,k,sans,alpha,fallback);continue;}
  if(op.kind==='image'){
   const r=op.raster,n=r.width*r.height,colour=new Uint8Array(n*3),mask=new Uint8Array(n);
   for(let i=0;i<n;i++){colour[3*i]=r.data[4*i];colour[3*i+1]=r.data[4*i+1];colour[3*i+2]=r.data[4*i+2];mask[i]=r.data[4*i+3];}
   const smask=doc.add(`<< /Type /XObject /Subtype /Image /Width ${r.width} /Height ${r.height} /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length __ >>`,await deflate(mask));
   const img=doc.add(`<< /Type /XObject /Subtype /Image /Width ${r.width} /Height ${r.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /SMask ${smask} 0 R /Filter /FlateDecode /Length __ >>`,await deflate(colour));
   const id=`Im${w.xObjects.length}`;w.xObjects.push([id,img]);
   const [x0,y1]=toPage(r.box[0],r.box[3]),[x1,y0]=toPage(r.box[2],r.box[1]);
   w.push(`q ${w.alpha(alpha)}${f(x1-x0)} 0 0 ${f(y0-y1)} ${f(x0)} ${f(y1)} cm /${id} Do Q`);
   continue;
  }
  if(op.kind==='symbols'){
   const p=op.source.points,[ox,oy]=opOrigin(op),s=(op.sizePx||10)*PX_PT;
   const [fr,fg,fb]=rgb(op.fill);
   for(let i=0;i+1<p.length;i+=2){
    const [X,Y]=toPage(p[i]+ox,p[i+1]+oy);
    if(op.symbol==='landmark')w.push(`q ${w.alpha(alpha)}${f(fr)} ${f(fg)} ${f(fb)} rg ${f(X)} ${f(Y+s*.55)} m ${f(X+s*.42)} ${f(Y)} l ${f(X)} ${f(Y-s*.55)} l ${f(X-s*.42)} ${f(Y)} l h f Q`);
    else{
     const r=s*.5,c=r*.5523;
     w.push(`q ${w.alpha(alpha)}${f(fr)} ${f(fg)} ${f(fb)} RG 1 w ${f(X+r)} ${f(Y)} m ${f(X+r)} ${f(Y+c)} ${f(X+c)} ${f(Y+r)} ${f(X)} ${f(Y+r)} c ${f(X-c)} ${f(Y+r)} ${f(X-r)} ${f(Y+c)} ${f(X-r)} ${f(Y)} c ${f(X-r)} ${f(Y-c)} ${f(X-c)} ${f(Y-r)} ${f(X)} ${f(Y-r)} c ${f(X+c)} ${f(Y-r)} ${f(X+r)} ${f(Y-c)} ${f(X+r)} ${f(Y)} c S ${f(X)} ${f(Y+s*.32)} m ${f(X)} ${f(Y-s*.32)} l ${f(X-s*.22)} ${f(Y+s*.08)} m ${f(X+s*.22)} ${f(Y+s*.08)} l S Q`);
    }
   }
   continue;
  }
  if(op.kind==='paper')continue;
  const minR=(op.minPx||0)*PX_PT/2/k,lw=unit*Math.max(op.width||0,2*minR);
  if(op.kind==='circles'&&op.fill&&!op.texture&&!op.mask&&!op.clip&&op.source.points.length>=24){
   discs(w,op,frame,unit,minR,lw);
   continue;
  }
  const closed=op.kind==='polygons'||op.kind==='circles';
  let path=tracePath(unit,op,closed,minR);
  // On a line of its own: run on after the outline's closing 'h', a hole's first figure
  // read as part of that operator ('h-103.8') and the hole was lost.
  if(op.holes?.length){const holes=tracePath(unit,{kind:'polygons',source:{rings:op.holes}},true,0);if(holes)path=path?path+'\n'+holes:holes;}
  if(!path)continue;
  const cap=op.cap==='round'?1:0,join=op.cap==='round'||op.kind==='circles'?1:0;
  let paint='';
  if(op.texture){
   const tex=texture(style,op.texture),a=op.textureAngle||0,c=Math.cos(a),s=Math.sin(a);
   // Pattern space → page: the frame's transform after the texture's turn.
   const key=`${op.texture}|${f(a)}`;
   let id=w.patterns.get(key);
   if(!id){
    const m=[cm[0]*c+cm[2]*s,cm[1]*c+cm[3]*s,-cm[0]*s+cm[2]*c,-cm[1]*s+cm[3]*c,cm[4],cm[5]];
    id=`P${w.patterns.size}`;w.patterns.set(key,id);w.patternObjects=(w.patternObjects||[]);w.patternObjects.push([id,patternObject(doc,tex,m)]);
   }
   paint=op.kind==='lines'?`/Pattern CS /${id} SCN ${f(lw)} w ${cap} J 1 j\n${path}\nS`:`/Pattern cs /${id} scn\n${path}\nf`;
  }else{
   let set='',verb='';
   if(op.fill){const [r,g,b]=rgb(op.fill);set+=`${f(r)} ${f(g)} ${f(b)} rg `;verb=op.holes?.length?'f*':'f';}
   if(op.stroke){const [r,g,b]=rgb(op.stroke);set+=`${f(r)} ${f(g)} ${f(b)} RG ${f(lw)} w ${cap} J ${join} j `;verb=verb?(op.holes?.length?'B*':'B'):'S';}
   if(!verb)continue;
   // An rgba() colour carries its own alpha.
   const own=op.fill?rgb(op.fill)[3]:rgb(op.stroke)[3];
   paint=`${w.alpha(alpha*own)}${set}\n${path}\n${verb}`;
  }
  const prefix=op.texture?w.alpha(alpha):'';
  const mask=op.mask?tracePath(unit,{kind:'polygons',source:{rings:op.mask.rings}},true,(op.minPx||0)*PX_PT/2/k):'';
  w.push(`q ${frame} cm ${prefix}\n${mask?`${mask}\nW* n\n`:''}${op.clip?`${path}\nW n\n`:''}${paint}\nQ`);
 }
}

/**
 * A PDF of `pages`, each {size: [w, h] points, map: [x, y, w, h] points from the top
 * left, box (frame metres the map shows), ops (frame), pageOps (in points from the top
 * left), pageOffset ([x, y] of this page on a poster)}. Resolves to an array of byte parts.
 */
export async function opsToPdf(pages,{style='plan',title='',description='',sans=false}={}){
 const doc=new PdfDocument();
 const catalog=doc.reserve(),tree=doc.reserve();
 const needsFallback=pages.some(page=>[...(page.ops||[]),...(page.pageOps||[])]
  .some(op=>op.kind==='text'&&op.items.some(item=>[...String(item.text)].some(ch=>!standardChar(ch)))));
 const fallback=needsFallback?await fallbackFont(doc,await loadFallback(sans)):null;
 const fonts=FONTS.map(([id,name])=>[id,doc.add(`<< /Type /Font /Subtype /Type1 /BaseFont /${name} /Encoding /WinAnsiEncoding >>`)]);
 if(fallback)fonts.push([fallback.id,fallback.type0]);
 const kids=[];
 for(const page of pages){
  const [W,H]=page.size,[mx,my,mw,mh]=page.map,box=page.box,k=mw/(box[2]-box[0]);
  const w=new PageWriter(doc,page);
  // Frame metres → page points (y up): x' = mx + (x - x0)k, y' = H - my - (y - y0)k.
  const cm=[k,0,0,-k,mx-box[0]*k,H-my+box[1]*k];
  const toPage=(x,y)=>[mx+(x-box[0])*k,H-my-(y-box[1])*k];
  w.push(`q ${f(mx)} ${f(H-my-mh)} ${f(mw)} ${f(mh)} re W n`);
  if(page.paper){const [r,g,b]=rgb(page.paper);w.push(`${f(r)} ${f(g)} ${f(b)} rg ${f(mx)} ${f(H-my-mh)} ${f(mw)} ${f(mh)} re f`);}
  await writeOps(doc,w,page.ops,{toPage,k,cm,style,sans,fallback});
  w.push('Q');
  if(page.pageOps?.length){
   // Furniture is laid out on the whole poster; a page shows its own part of it.
   const [px,py]=page.pageOffset||[0,0],pm=[1,0,0,-1,-px,H+py];
   await writeOps(doc,w,page.pageOps,{toPage:(x,y)=>[x-px,H-(y-py)],k:1,cm:pm,style,sans,fallback});
  }
  const content=await deflate(enc.encode(w.out.join('\n')));
  const contentId=doc.add(`<< /Length ${content.length} /Filter /FlateDecode >>`,content);
  const states=[...w.alphas].map(([a,id])=>`/${id} << /ca ${a} /CA ${a} >>`).join(' ');
  const patterns=(w.patternObjects||[]).map(([id,obj])=>`/${id} ${obj} 0 R`).join(' ');
  const images=w.xObjects.map(([id,obj])=>`/${id} ${obj} 0 R`).join(' ');
  const resources=`<< /Font << ${fonts.map(([id,obj])=>`/${id} ${obj} 0 R`).join(' ')} >> /ExtGState << ${states} >> /Pattern << ${patterns} >> /XObject << ${images} >> /ProcSet [/PDF /Text /ImageB /ImageC] >>`;
  kids.push(doc.add(`<< /Type /Page /Parent ${tree} 0 R /MediaBox [0 0 ${f(W)} ${f(H)}] /Resources ${resources} /Contents ${contentId} 0 R >>`));
 }
 doc.set(tree,`<< /Type /Pages /Kids [${kids.map(id=>`${id} 0 R`).join(' ')}] /Count ${kids.length} >>`);
 doc.set(catalog,`<< /Type /Catalog /Pages ${tree} 0 R >>`);
 const info=doc.add(`<< /Title (${winAnsi(title||'City')})${description?` /Subject (${winAnsi(description)})`:''} /Producer (CartoVox) >>`);
 // Image objects were added before their length was known: fill it in now.
 for(const o of doc.objects)if(o.stream&&o.dict.includes('/Length __'))o.dict=o.dict.replace('/Length __',`/Length ${o.stream.length}`);
 return doc.bytes(catalog,info);
}
