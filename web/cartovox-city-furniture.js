/* SPDX-License-Identifier: MIT
 * CartoVox city map furniture (Delta V15): the legend, the scale bar, the compass rose
 * and the title cartouche.
 *
 * Furniture is drawn in page pixels, not frame metres, as ordinary paint operations: the
 * view's overlay, a PNG, an SVG and a PDF page all draw the same list. Every word on it
 * is passed in already translated (the page knows the interface language; a worker does
 * not), so this module only lays out.
 */
import {LAYERS,styleFor,mix,lighter,parseColour} from './cartovox-city-art-styles.js';
import {measureEm} from './cartovox-city-labels.js';

/** Map-key entries in the order a key lists them. */
export const LEGEND_ORDER=['arterials','streets','buildings','roof:tile','roof:slate','roof:thatch','roof:shingle','roof:lead','roof:copper','roof:plaster','roof:canvas',
 'landmark','walls','gates','watergates','bridges','quays','water','salt','trees','fields','mines','saltpans','contours','cliffs',
 'ward:market','ward:temple','ward:civic','ward:gentry','ward:manor','ward:townhouse','ward:craft','ward:guild','ward:smithy','ward:tannery','ward:shambles','ward:docks','ward:warehouse','ward:industry','ward:university','ward:slum','ward:green','ward:park','ward:garden','ward:cemetery'];

/** The legend keys used by a list of operations, in key order. */
export function legendKeys(ops){
 const used=new Set(ops.map(op=>op.legend).filter(Boolean));
 return LEGEND_ORDER.filter(k=>used.has(k));
}

const NICE=[1,2,5];
function niceLength(target){
 const p=10**Math.floor(Math.log10(target));
 let best=p;
 for(const m of [...NICE,10])if(m*p<=target)best=m*p;
 return best;
}

function text(t,x,y,size,spec,family,extra={}){
 const w=measureEm(t,{caps:spec.caps,tracking:spec.tracking||0,italic:spec.italic})*size;
 return {text:spec.caps?t.toUpperCase():t,x,y,angle:0,size,width:w,family,weight:spec.weight||400,italic:!!spec.italic,tracking:spec.tracking||0,fill:spec.fill,halo:null,...extra};
}
const rect=(x,y,w,h)=>[[x,y],[x+w,y],[x+w,y+h],[x,y+h]];

/** A scale bar of about `targetPx` pixels at `mpp`, in metric or imperial units. */
export function scaleBar({x,y,mpp,unit=1,units='metric',style,family}){
 const imperial=units==='imperial',metresPer=imperial?.3048:1;
 let length=niceLength(160*unit*mpp/metresPer),label;
 if(imperial&&length>=5280/2){const miles=niceLength(160*unit*mpp/1609.344);length=miles*5280;label=`${miles} mi`;}
 else if(!imperial&&length>=1000)label=`${length/1000} km`;
 else label=`${length} ${imperial?'ft':'m'}`;
 const px=length*metresPer/mpp,h=6*unit,seg=4,ops=[],dark=[],light=[];
 for(let k=0;k<seg;k++)(k%2?light:dark).push(rect(x+px*k/seg,y,px/seg,h));
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,alpha:.85,source:{rings:[rect(x-8*unit,y-22*unit,px+16*unit+measureEm(label)*11*unit,h+30*unit)]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,source:{rings:dark}});
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,stroke:style.ink,width:unit,source:{rings:light}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit,source:{rings:[rect(x,y,px,h)]}});
 const spec={...style.type.small,fill:style.ink};
 ops.push({layer:LAYERS.labels,kind:'text',items:[text('0',x,y-9*unit,11*unit,spec,family),text(label,x+px,y-9*unit,11*unit,spec,family)],source:{rings:[]}});
 return {ops,width:px+measureEm(label)*11*unit,height:h+22*unit};
}

/** The compass a style draws, by its family: an engraver's sixteen-pointed rose with a
    ring of degrees (engraved, old map), a surveyor's plain north arrow (survey, blueprint,
    black and white, plan), an atlas's four-pointed star (atlas, ink and wash, night), and
    the painted eight-pointed rose (the rest). One rose in every style read as a stamp. */
export function compassKind(style){
 const family=style?.family;
 return family==='engraved'?'engraved':family==='survey'||family==='flat'||family==='plan'?'arrow':family==='atlas'||family==='wash'||family==='night'?'star':'rose';
}

/** A compass rose in `style`'s kind (compassKind); north_rad turns it (0 is north up the sheet). */
export function compassRose({cx,cy,size,northRad=0,style,family,north='N'}){
 const ops=[],dark=[],light=[],kind=compassKind(style);
 const rot=(r,a)=>{const b=a+northRad;return [cx+Math.sin(b)*r,cy-Math.cos(b)*r];};
 const circle=(r,n=64)=>Array.from({length:n},(_,k)=>rot(r,k/n*2*Math.PI));
 // A point of the rose: its left half dark and its right light, or the other way about.
 const point=(a,r,w,flip)=>{
  const tip=rot(r,a),left=rot(w,a-Math.PI/2),right=rot(w,a+Math.PI/2),centre=[cx,cy];
  (flip?light:dark).push([centre,left,tip]);
  (flip?dark:light).push([centre,tip,right]);
 };
 const spec={...style.type.small,weight:700,fill:style.ink};
 const letter=(r,px)=>{const n=rot(r,0);return {layer:LAYERS.labels,kind:'text',items:[{...text(north,n[0],n[1],px,spec,family),angle:northRad}],source:{rings:[]}};};
 const points=()=>{
  ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,source:{rings:dark}});
  ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,stroke:style.ink,width:size*.025,source:{rings:light}});
 };
 if(kind==='arrow'){
  // A needle: north half dark, south half open, through a small ring.
  const tip=rot(size*.95,0),tail=rot(size*.7,Math.PI),l=rot(size*.2,-Math.PI/2),r=rot(size*.2,Math.PI/2),centre=[cx,cy];
  ops.push({layer:LAYERS.labels,kind:'circles',fill:style.paper,alpha:.82,source:{points:Float32Array.of(cx,cy,size*.42)}});
  ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:size*.03,source:{rings:[circle(size*.32)]}});
  ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,stroke:style.ink,width:size*.03,source:{rings:[[centre,l,tail,r]]}});
  ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,stroke:style.ink,width:size*.03,source:{rings:[[centre,l,tip,r]]}});
  ops.push(letter(size*1.2,size*.34));
  return ops;
 }
 if(kind==='star'){
  // Four long points and four short between, in one ring, on a pale disc.
  for(let k=0;k<4;k++)point(k*Math.PI/2,size,size*.2,false);
  for(let k=0;k<4;k++)point(Math.PI/4+k*Math.PI/2,size*.42,size*.12,true);
  ops.push({layer:LAYERS.labels,kind:'circles',fill:style.paper,alpha:.82,source:{points:Float32Array.of(cx,cy,size*1.08)}});
  ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:size*.025,alpha:.8,source:{rings:[circle(size*.72)]}});
  points();
  ops.push(letter(size*1.22,size*.3));
  return ops;
 }
 if(kind==='engraved'){
  // Sixteen points in three lengths inside a double ring ticked every ten degrees.
  for(let k=0;k<16;k++){
   const a=k*Math.PI/8,len=k%4===0?size:k%2===0?size*.66:size*.44,w=k%4===0?size*.15:size*.09;
   point(a,len,w,k%4!==0&&k%2===0);
  }
  const ticks=[];
  for(let k=0;k<36;k++){const a=k/36*2*Math.PI;ticks.push([rot(size*.78,a),rot(size*(k%9===0?.9:.84),a)]);}
  ops.push({layer:LAYERS.labels,kind:'circles',fill:style.paper,alpha:.82,source:{points:Float32Array.of(cx,cy,size*1.12)}});
  ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:size*.03,source:{rings:[circle(size*.78),circle(size*.9)]}});
  ops.push({layer:LAYERS.labels,kind:'lines',stroke:style.ink,width:size*.02,source:{rings:ticks}});
  points();
  ops.push(letter(size*1.22,size*.32));
  return ops;
 }
 for(let k=0;k<8;k++){
  const long=k%2===0;
  point(k*Math.PI/4,long?size:size*.55,long?size*.16:size*.12,!long);
 }
 ops.push({layer:LAYERS.labels,kind:'circles',fill:style.paper,alpha:.82,source:{points:Float32Array.of(cx,cy,size*1.12)}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:size*.03,source:{rings:[circle(size*.62,48)]}});
 points();
 ops.push(letter(size*1.22,size*.3));
 return ops;
}

/* A legend swatch for one key, inside [x, y, w, h]. */
function swatch(key,x,y,w,h,style,unit){
 const box=rect(x,y,w,h),ops=[],L=LAYERS.labels;
 const [kind,name]=key.split(':');
 const line=(stroke,width,alpha=1)=>({layer:L,kind:'lines',stroke,width,alpha,cap:'round',source:{rings:[[[x+2*unit,y+h/2],[x+w-2*unit,y+h/2]]]}});
 switch(kind){
  case 'arterials':ops.push(line(style.ink,h*.7),line(style.road,h*.45));break;
  case 'streets':ops.push(line(style.roadEdge,h*.45),line(style.road,h*.3));break;
  case 'roof':{const m=style.materials[name];ops.push({layer:L,kind:'polygons',fill:m.base,stroke:style.ink,width:unit*.8,source:{rings:[box]}},{layer:L,kind:'polygons',fill:'rgba(26,16,6,.3)',source:{rings:[[[x,y+h/2],[x+w,y+h/2],[x+w,y+h],[x,y+h]]]}});break;}
  case 'buildings':ops.push({layer:L,kind:'polygons',fill:style.buildings==='wash'?style.mass:style.roof,stroke:style.ink,width:unit*.8,source:{rings:[box]}});break;
  case 'landmark':ops.push({layer:L,kind:'symbols',symbol:'church',sizePx:h*.95,fill:style.ink,stroke:style.paper,source:{points:Float32Array.of(x+w/2,y+h/2)}});break;
  case 'walls':ops.push(line(style.wallInk,h*.6),line(style.wall,h*.42));break;
  case 'gates':ops.push(line(style.wallInk,h*.5),line(style.wall,h*.34),{layer:L,kind:'polygons',fill:mix(style.wall,style.ink,.12),stroke:style.wallInk,width:unit*.8,source:{rings:[rect(x+w/2-h*.45,y+h*.12,h*.9,h*.76)]}});break;
  case 'watergates':{const r=h*.42;ops.push({layer:L,kind:'polygons',fill:style.waterDeep,source:{rings:[rect(x+w*.22,y,w*.56,h)]}},line(style.wallInk,unit*.8),{layer:L,kind:'circles',fill:style.wall,stroke:style.wallInk,width:unit*.8,source:{points:Float32Array.of(x+w*.2,y+h/2,r,x+w*.8,y+h/2,r)}});break;}
  case 'bridges':ops.push({layer:L,kind:'polygons',fill:style.waterDeep,source:{rings:[box]}},{layer:L,kind:'polygons',fill:style.stone,stroke:style.ink,width:unit*.8,source:{rings:[rect(x+w*.3,y,w*.4,h)]}});break;
  case 'quays':ops.push({layer:L,kind:'polygons',fill:style.waterDeep,source:{rings:[box]}},{layer:L,kind:'polygons',fill:style.stone,stroke:style.ink,width:unit*.8,source:{rings:[rect(x,y,w,h*.4)]}},{layer:L,kind:'polygons',fill:style.timber,stroke:style.ink,width:unit*.6,source:{rings:[rect(x+w*.4,y+h*.4,w*.16,h*.6)]}});break;
  case 'water':ops.push({layer:L,kind:'polygons',fill:style.waterDeep,stroke:style.waterEdge,width:unit*.8,source:{rings:[box]}});break;
  case 'salt':{const crust=mix(style.land,'#ffffff',.72);ops.push({layer:L,kind:'polygons',fill:crust,stroke:mix(crust,style.ink,.3),width:unit*.8,source:{rings:[box]}},{layer:L,kind:'lines',stroke:mix(crust,style.ink,.25),width:unit*.5,source:{segments:Float32Array.of(x+w*.2,y+h*.3,x+w*.45,y+h*.6,x+w*.45,y+h*.6,x+w*.8,y+h*.4,x+w*.45,y+h*.6,x+w*.5,y+h*.95)}});break;}
  case 'mines':{const spoil=mix(style.land,'#8b8072',.55);ops.push({layer:L,kind:'polygons',fill:spoil,stroke:mix(spoil,style.ink,.3),width:unit*.6,source:{rings:[[[x+w*.15,y+h*.9],[x+w*.5,y+h*.2],[x+w*.85,y+h*.9]]]}},{layer:L,kind:'lines',stroke:style.ink,width:unit*1.4,cap:'round',source:{segments:Float32Array.of(x+w*.42,y+h*.45,x+w*.58,y+h*.45)}});break;}
  case 'saltpans':{const pan=mix(style.waterLight||style.water,'#ffffff',.55),cells=[];for(let i=0;i<3;i++)for(let j=0;j<2;j++)cells.push(rect(x+w*(.04+i*.32),y+h*(.06+j*.47),w*.28,h*.4));ops.push({layer:L,kind:'polygons',fill:mix(style.bank||style.land,style.land,.4),source:{rings:[box]}},{layer:L,kind:'polygons',fill:pan,stroke:style.bank||style.ink,width:unit*.5,source:{rings:cells}});break;}
  case 'trees':ops.push({layer:L,kind:'circles',fill:style.tree,stroke:style.treeDark,width:unit*.6,source:{points:Float32Array.of(x+w*.3,y+h*.55,h*.38,x+w*.62,y+h*.45,h*.42)}});break;
  case 'fields':ops.push({layer:L,kind:'polygons',fill:style.fields[0],source:{rings:[rect(x,y,w/2,h)]}},{layer:L,kind:'polygons',fill:style.fields[2],source:{rings:[rect(x+w/2,y,w/2,h)]}},{layer:L,kind:'polygons',stroke:style.hedge,width:unit,source:{rings:[box]}});break;
  case 'contours':ops.push({layer:L,kind:'lines',stroke:style.relief.contour,width:unit,source:{rings:[[[x,y+h*.75],[x+w*.3,y+h*.35],[x+w*.6,y+h*.55],[x+w,y+h*.2]]]}});break;
  case 'cliffs':{const segs=[];for(let k=0;k<6;k++){const px=x+w*(k+.5)/6;segs.push(px,y+h*.3,px,y+h*.8);}ops.push(line(style.ink,unit*1.2),{layer:L,kind:'lines',stroke:style.ink,width:unit*.7,source:{segments:Float32Array.from(segs)}});break;}
  case 'ward':ops.push({layer:L,kind:'polygons',fill:style.wards[name]||style.lot,stroke:mix(style.wards[name]||style.lot,style.ink,.4),width:unit*.8,source:{rings:[box]}});break;
  default:ops.push({layer:L,kind:'polygons',stroke:style.ink,width:unit,source:{rings:[box]}});
 }
 return ops;
}

/* Ward grounds nearer than this in colour (0-255 a channel, straight-line) read as one. */
const LIKE_WARDS=10;

/* The key's wards whose ground the map draws in colours the eye cannot tell apart, as one
   row with all their names: a key of four pale swatches, Manors, Town houses, Workshops
   and Poor quarter, matched no block on the map to one of them. */
function likeWards(entries,style){
 const out=[],shown=[];
 for(const e of entries){
  const [kind,name]=e.key.split(':');
  if(kind!=='ward'){out.push({...e,parts:[e.label]});continue;}
  const c=parseColour(style.wards[name]||style.lot);
  const same=shown.find(s=>Math.hypot(s.c[0]-c[0],s.c[1]-c[1],s.c[2]-c[2])<LIKE_WARDS);
  if(same){same.entry.label=`${same.entry.label}, ${e.label}`;same.entry.parts.push(e.label);continue;}
  const entry={...e,parts:[e.label]};
  shown.push({c,entry});out.push(entry);
 }
 return out;
}

/*
 * A merged row's names ("Manors, Town houses, Poor quarter") as lines no wider than
 * `limit` (page units at `size`), broken between names; one name is never broken.
 */
function wrapNames(parts,limit,size){
 const lines=[];
 for(const part of parts){
  const last=lines.length-1,joined=last>=0?`${lines[last]}, ${part}`:null;
  if(joined&&measureEm(`${joined},`)*size<=limit)lines[last]=joined;
  else{if(last>=0)lines[last]+=',';lines.push(part);}
 }
 return lines;
}

/** A map key: entries [{key, label}] under a heading, in up to two columns. */
export function legend({x,y,entries,heading,style,family,unit=1,anchor='bottom-right'}){
 entries=likeWards(entries,style);
 const row=20*unit,line=size=>size*1.3,sw=24*unit,pad=12*unit,size=11.5*unit,spec={...style.type.small,fill:style.ink};
 const rows=entries.length>12?Math.ceil(entries.length/2):entries.length,cols=entries.length>12?2:1;
 // A row of grounds that share one colour carries all their names, and as one line its
 // names widened the whole key: they wrap, between names, to the width the key's other
 // words (and its longest single name) need.
 const single=entries.filter(e=>e.parts.length<2).map(e=>measureEm(e.label)*size);
 const limit=Math.max(...single,...entries.flatMap(e=>e.parts.map(n=>measureEm(`${n},`)*size)));
 const lines=entries.map(e=>e.parts.length<2?[e.label]:wrapNames(e.parts,limit,size));
 const tall=k=>row+(lines[k].length-1)*line(size);
 // Each column as wide as its own longest words (a key's two columns differ).
 const colW=[...Array(cols).keys()].map(c=>sw+10*unit+Math.max(40*unit,...lines.slice(c*rows,(c+1)*rows).flat().map(l=>measureEm(l)*size)));
 const colH=[...Array(cols).keys()].map(c=>lines.slice(c*rows,(c+1)*rows).reduce((sum,_,k)=>sum+tall(c*rows+k),0));
 const w=pad*2+colW.reduce((a,b)=>a+b,0)+(cols-1)*14*unit,h=pad*2+(heading?row*1.2:0)+Math.max(...colH);
 const bx=anchor.endsWith('right')?x-w:x,by=anchor.startsWith('bottom')?y-h:y,ops=[],items=[];
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,alpha:.94,source:{rings:[rect(bx,by,w,h)]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit*1.2,source:{rings:[rect(bx,by,w,h),rect(bx+3*unit,by+3*unit,w-6*unit,h-6*unit)]}});
 let top=by+pad;
 if(heading){items.push(text(heading,bx+w/2,top+row*.45,13*unit,{...spec,weight:700,caps:true,tracking:.12},family));top+=row*1.2;}
 const down=new Array(cols).fill(0);
 entries.forEach((e,k)=>{
  const c=Math.floor(k/rows),cx=bx+pad+colW.slice(0,c).reduce((a,b)=>a+b+14*unit,0),cy=top+down[c];
  down[c]+=tall(k);
  ops.push(...swatch(e.key,cx,cy+3*unit,sw,row-7*unit,style,unit));
  // Started at the swatch, not centred on a width the font may not keep: centred, the
  // key's words began a few points apart down the column.
  lines[k].forEach((words,i)=>items.push(text(words,cx+sw+10*unit,cy+row/2-unit+i*line(size),size,spec,family,{align:'left'})));
 });
 ops.push({layer:LAYERS.labels,kind:'text',items,source:{rings:[]}});
 return {ops,width:w,height:h};
}

/** The title cartouche: the city's name and a line under it, in a double frame. */
export function cartouche({x,y,title,subtitle,style,family,unit=1}){
 const t=style.type.title,size=t.size*unit,sub=12*unit;
 const tw=measureEm(title,{caps:t.caps,tracking:t.tracking})*size,sw=subtitle?measureEm(subtitle,{italic:true})*sub:0;
 const w=Math.max(tw,sw)+48*unit,h=size*1.5+(subtitle?sub*2:0)+22*unit,ops=[];
 // An engraver's frame: the outer line with its corners cut, a fine line inside with a
 // lozenge at each corner and the middle of each long side, lifted off the map by a
 // faint shadow.
 const cut=7*unit,inner=rect(x+5*unit,y+5*unit,w-10*unit,h-10*unit);
 const outer=[[x+cut,y],[x+w-cut,y],[x+w,y+cut],[x+w,y+h-cut],[x+w-cut,y+h],[x+cut,y+h],[x,y+h-cut],[x,y+cut]];
 const lozenge=(cx,cy,r)=>[[cx,cy-r],[cx+r,cy],[cx,cy+r],[cx-r,cy]];
 const studs=[[x+5*unit,y+5*unit],[x+w-5*unit,y+5*unit],[x+w-5*unit,y+h-5*unit],[x+5*unit,y+h-5*unit],[x+w/2,y+5*unit],[x+w/2,y+h-5*unit]].map(([cx,cy])=>lozenge(cx,cy,3.2*unit));
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,alpha:.16,offset:[2.5*unit,2.5*unit],source:{rings:[outer]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:lighter(style.paper,.15),alpha:.96,source:{rings:[outer]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit*1.6,source:{rings:[outer]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit*.7,source:{rings:[inner]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,stroke:style.ink,width:unit*.8,source:{rings:studs}});
 const items=[text(title,x+w/2,y+11*unit+size*.7,size,{...t,fill:style.ink},t.family||family)];
 if(subtitle)items.push(text(subtitle,x+w/2,y+11*unit+size*1.45+sub*.6,sub,{italic:true,fill:mix(style.ink,style.paper,.2)},family));
 // A rule between the name and its line, parted by a small lozenge.
 if(subtitle){
  const ry=y+11*unit+size*1.22,gap=5*unit;
  ops.push({layer:LAYERS.labels,kind:'lines',stroke:style.ink,width:unit*.8,source:{rings:[[[x+w*.28,ry],[x+w/2-gap,ry]],[[x+w/2+gap,ry],[x+w*.72,ry]]]}});
  ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,source:{rings:[lozenge(x+w/2,ry,2.4*unit)]}});
 }
 ops.push({layer:LAYERS.labels,kind:'text',items,source:{rings:[]}});
 return {ops,width:w,height:h,y};
}

/** A numbered place's figure's radius, in page units of one `unit`. */
export const MARKER_PX=8.5;

/**
 * The numbered places' figures on the map: a small paper disc with its number, at the
 * place or at the spot off the walls and streets it was moved to ({mx, my}, page units);
 * one moved off its place (`leader`) has a fine line back to a dot on it.
 */
export function placeMarkers({places,style,family,unit=1}){
 const r=MARKER_PX*unit,discs=[],items=[],leaders=[],dots=[],spec={weight:700,fill:style.ink};
 for(const p of places){
  const x=Number.isFinite(p.mx)?p.mx:p.px,y=Number.isFinite(p.my)?p.my:p.py;
  if(p.leader){
   const d=Math.hypot(p.px-x,p.py-y)||1;
   leaders.push([[x+(p.px-x)/d*r,y+(p.py-y)/d*r],[p.px,p.py]]);
   dots.push(p.px,p.py,1.8*unit);
  }
  discs.push(x,y,r);
  items.push(text(String(p.n),x,y+r*.36,10*unit,spec,family));
 }
 if(!discs.length)return [];
 return [
  ...(leaders.length?[{layer:LAYERS.labels,kind:'lines',stroke:style.ink,width:unit*.9,cap:'round',source:{rings:leaders}},
   {layer:LAYERS.labels,kind:'circles',fill:style.ink,source:{points:Float32Array.from(dots)}}]:[]),
  {layer:LAYERS.labels,kind:'circles',fill:style.paper,stroke:style.ink,width:unit*1.3,source:{points:Float32Array.from(discs)}},
  {layer:LAYERS.labels,kind:'text',items,source:{rings:[]}},
 ];
}

/** The key of numbered places: "1 St Aldric's" a row, under a heading, in up to two columns. */
export function placesKey({x,y,places,heading,style,family,unit=1,maxHeight=Infinity}){
 const row=17*unit,pad=12*unit,size=11*unit,spec={...style.type.small,fill:style.ink},num=22*unit;
 const head=heading?row*1.25:0;
 // Two columns once one would run past the room the page gives it.
 const cols=pad*2+head+places.length*row>maxHeight&&places.length>6?2:1,rows=Math.ceil(places.length/cols);
 const colW=num+Math.max(60*unit,...places.map(p=>measureEm(p.name)*size));
 const w=pad*2+cols*colW+(cols-1)*14*unit,h=pad*2+head+rows*row,ops=[],items=[];
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,alpha:.94,source:{rings:[rect(x,y,w,h)]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit*1.2,source:{rings:[rect(x,y,w,h),rect(x+3*unit,y+3*unit,w-6*unit,h-6*unit)]}});
 let top=y+pad;
 if(heading){items.push(text(heading,x+w/2,top+row*.5,12.5*unit,{...spec,weight:700,caps:true,tracking:.12},family));top+=head;}
 places.forEach((p,k)=>{
  const c=Math.floor(k/rows),r=k%rows,cx=x+pad+c*(colW+14*unit),cy=top+r*row+row*.68;
  const figure=text(String(p.n),0,cy,size,{...spec,weight:700},family);
  figure.x=cx+num-6*unit-figure.width/2;
  const name=text(p.name,cx+num,cy,size,spec,family,{align:'left'});
  items.push(figure,name);
 });
 ops.push({layer:LAYERS.labels,kind:'text',items,source:{rings:[]}});
 return {ops,width:w,height:h};
}

/**
 * An inset plan of one building, drawn large in its own frame: its footprint, its number
 * from the key, its name and a scale bar of its own. inset: {n, heading, ring (frame
 * metres)}; the inset is `size` units square, its top-left at (x, y).
 */
export function insetPlan({x,y,size,inset,style,family,unit=1}){
 const ring=inset.ring;
 if(!Array.isArray(ring)||ring.length<3)return [];
 const pad=12*unit,head=20*unit,foot=24*unit,inner=size-2*pad;
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 const k=Math.min(inner/(x1-x0||1),(inner-head-foot)/(y1-y0||1));
 const ox=x+pad+(inner-(x1-x0)*k)/2,oy=y+pad+head+(inner-head-foot-(y1-y0)*k)/2;
 const shape=ring.map(p=>[ox+(p[0]-x0)*k,oy+(p[1]-y0)*k]),ops=[],items=[];
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.paper,alpha:.96,source:{rings:[rect(x,y,size,size)]}});
 ops.push({layer:LAYERS.labels,kind:'polygons',stroke:style.ink,width:unit*1.2,source:{rings:[rect(x,y,size,size),rect(x+3*unit,y+3*unit,size-6*unit,size-6*unit)]}});
 // The walls of the building as a plan draws them: solid ink, its floor hatched pale.
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:mix(style.paper,style.ink,.12),stroke:style.ink,width:unit*2.4,source:{rings:[shape]}});
 const title=inset.heading||'';
 const words=text(title,x+size/2,y+pad+head*.55,11*unit,{...style.type.small,italic:true,fill:style.ink},family);
 // A long name is set smaller rather than run past the frame.
 if(words.width>size-2*pad){const s=(size-2*pad)/words.width;words.size*=s;words.width*=s;}
 items.push(words);
 // Its own scale: a round number of metres about a third of the inset across.
 const metres=niceLength(inner/3/k),bar=metres*k,by=y+size-pad-6*unit,bx=x+pad;
 ops.push({layer:LAYERS.labels,kind:'polygons',fill:style.ink,source:{rings:[rect(bx,by,bar,3*unit)]}});
 items.push(text(`${metres} m`,bx+bar+6*unit+measureEm(`${metres} m`)*9*unit/2,by+4*unit,9*unit,{fill:style.ink},family));
 ops.push({layer:LAYERS.labels,kind:'text',items,source:{rings:[]}});
 return ops;
}

/**
 * The ground each piece of furniture covers, [x0, y0, x1, y1] in page units: every
 * outline, line and word of `ops`, so the map's names keep clear of the key, the
 * cartouche, the scale bar, the compass and the numbered places.
 */
export function furnitureBoxes(ops){
 const boxes=[];
 const add=points=>{
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const [x,y] of points){if(x<x0)x0=x;if(y<y0)y0=y;if(x>x1)x1=x;if(y>y1)y1=y;}
  if(x0<=x1&&y0<=y1)boxes.push([x0,y0,x1,y1]);
 };
 for(const op of ops){
  if(op.frame)continue;
  for(const ring of op.source?.rings||[])add(ring);
  const segments=op.source?.segments;
  if(segments)for(let k=0;k+3<segments.length;k+=4)add([[segments[k],segments[k+1]],[segments[k+2],segments[k+3]]]);
  // Discs are x, y, radius; a symbol is drawn about its point.
  const points=op.source?.points;
  if(points&&op.kind==='circles')for(let k=0;k+2<points.length;k+=3)add([[points[k]-points[k+2],points[k+1]-points[k+2]],[points[k]+points[k+2],points[k+1]+points[k+2]]]);
  if(points&&op.kind==='symbols')for(let k=0;k+1<points.length;k+=2)add([[points[k]-op.sizePx/2,points[k+1]-op.sizePx/2],[points[k]+op.sizePx/2,points[k+1]+op.sizePx/2]]);
  if(op.kind==='text')for(const item of op.items||[]){const x0=item.align==='left'?item.x:item.x-item.width/2;add([[x0,item.y-item.size*.7],[x0+item.width,item.y+item.size*.7]]);}
 }
 // What lies inside another piece (a key's swatches and words inside its frame) adds nothing.
 const area=b=>(b[2]-b[0])*(b[3]-b[1]),kept=[];
 for(const b of boxes.sort((p,q)=>area(q)-area(p))){
  if(!kept.some(k=>b[0]>=k[0]&&b[1]>=k[1]&&b[2]<=k[2]&&b[3]<=k[3]))kept.push(b);
 }
 return kept;
}

/**
 * The frame an old map is drawn in: the paper margin, a heavy outer rule and a light
 * inner one, and in each corner a bracket ending in curls, a fan of two quarter arcs and
 * a lozenge on the diagonal (the World map sheets' 'corners' border, world/map_furniture.py,
 * drawn the same way in page pixels). Its operations are marked `frame`: a name may sit
 * anywhere inside it, so furnitureBoxes leaves them out.
 */
export function mapBorder({width,height,style,unit=1}){
 const L=LAYERS.labels,band=12*unit,weight=Math.max(.8,unit*1.05),ink=style.ink,ops=[];
 const m=band*.7,a0=m,b0=m,a1=width-m,b1=height-m;
 ops.push({layer:L,kind:'polygons',fill:style.paper,frame:true,source:{rings:[rect(0,0,width,m),rect(0,height-m,width,m),rect(0,0,m,height),rect(width-m,0,m,height)]}});
 const frame=(off,w)=>({layer:L,kind:'polygons',stroke:ink,width:w,frame:true,source:{rings:[rect(a0+off,b0+off,a1-a0-2*off,b1-b0-2*off)]}});
 ops.push(frame(0,weight*2.2),frame(band*.5,weight*.7));
 const lines=[],curls=[],lozenges=[],dots=[],reach=band*4,g=band*.45;
 for(const [cx,cy,sx,sy] of [[a0,b0,1,1],[a1,b0,-1,1],[a0,b1,1,-1],[a1,b1,-1,-1]]){
  const ix=cx+sx*band*.5,iy=cy+sy*band*.5,at=(dx,dy)=>[ix+sx*dx,iy+sy*dy];
  // A bracket inside the corner, ending in small curls.
  lines.push([at(reach,g),at(g,g),at(g,reach)]);
  curls.push(...at(reach+band*.22,g),band*.22,...at(g,reach+band*.22),band*.22);
  // A fan of quarter arcs about the corner, and a lozenge on its diagonal.
  for(const r of [band*2.1,band*2.5]){
   const arc=[];
   for(let k=0;k<=16;k++){const t=k/16*Math.PI/2;arc.push([ix+sx*r*Math.cos(t),iy+sy*r*Math.sin(t)]);}
   lines.push(arc);
  }
  const d=band*.32,[mx,my]=at(band*1.05,band*1.05);
  lozenges.push([[mx,my-d],[mx+d,my],[mx,my+d],[mx-d,my]]);
  dots.push(...at(band*2.25,band*2.25),band*.14);
 }
 ops.push({layer:L,kind:'lines',stroke:ink,width:weight*1.2,cap:'round',frame:true,source:{rings:lines}});
 ops.push({layer:L,kind:'circles',stroke:ink,width:weight*.8,frame:true,source:{points:Float32Array.from(curls)}});
 ops.push({layer:L,kind:'polygons',fill:ink,frame:true,source:{rings:lozenges}});
 ops.push({layer:L,kind:'circles',fill:ink,frame:true,source:{points:Float32Array.from(dots)}});
 return {ops,inset:m+band*.5};
}

/**
 * All the furniture for a page of `width` × `height` pixels showing the map at `mpp`.
 * spec: {show: {title, legend, scale, compass, places, border}, title, subtitle, legend: [{key, label}],
 * legendHeading, places: [{n, name, px, py, mx?, my?, leader?}] (page units), placesHeading, units, northRad,
 * north, unit}. styleId: a city style's id or a style object of that shape.
 */
export function furnitureOps(spec,styleId,width,height,mpp){
 // A style's id, or a style of its own (the illustrated sheet's, city-sheet.js sheetStyle).
 const style=typeof styleId==='object'?styleId:styleFor(styleId),family=style.type.family,unit=spec.unit||1,ops=[],show=spec.show||{};
 // A style drawn in a frame (the old map) has it round every page and view, and the
 // rest of the furniture stands inside it.
 const framed=style.border&&show.border!==false?mapBorder({width,height,style,unit}):null;
 if(framed)ops.push(...framed.ops);
 const m=18*unit+(framed?framed.inset:0);
 let below=m,titleBox=null;
 if(show.title&&spec.title){
  // Below whatever stands in the top corner (`clear`: the view's tool strip) when the
  // cartouche would reach under it, so the city's name is never hidden.
  // A long name on a narrow view is lettered smaller, so the cartouche fits across it
  // (every measure of the cartouche grows with its unit).
  const at=(y,size=unit)=>cartouche({x:m,y,title:spec.title,subtitle:spec.subtitle,style,family,unit:size});
  let c=at(m);
  const fit=c.width>width-2*m?unit*(width-2*m)/c.width:unit;
  if(fit!==unit)c=at(m,fit);
  if(spec.clear&&m+c.width>spec.clear.x)c=at(spec.clear.bottom+m/2,fit);
  ops.push(...c.ops);below=c.y+c.height+10*unit;
  titleBox=[m,c.y,m+c.width,c.y+c.height];
 }
 // The numbered places: their figures on the map, and their key down the left side.
 if(show.places&&spec.places?.length){
  ops.push(...placeMarkers({places:spec.places,style,family,unit}));
  const key=placesKey({x:m,y:below,places:spec.places,heading:spec.placesHeading,style,family,unit,maxHeight:height-below-60*unit});
  ops.push(...key.ops);
  // The greatest building's own plan under the key, where the page has room for it.
  const size=Math.min(180*unit,key.width);
  if(spec.inset&&below+key.height+10*unit+size<height-60*unit&&size>=110*unit)ops.push(...insetPlan({x:m,y:below+key.height+10*unit,size,inset:spec.inset,style,family,unit}));
 }
 // Right-hand chrome (the city builder's Inspector panel) reserves `clearRight`
 // pixels on screen so the map key and compass stay visible beside it.
 const rightEdge=Math.max(m+120*unit,width-m-(spec.clearRight||0));
 if(show.compass){
  // `compassDrop` lowers the rose under a strip of tools along the view's top. Beside a
  // long name on a narrow view the rose would sit on the cartouche: it goes under it.
  const size=34*unit,cx=rightEdge-size*1.2;
  let cy=m+size*1.4+(spec.compassDrop||0);
  if(titleBox&&cx-size*1.12<titleBox[2]+8*unit&&cy-size*1.22<titleBox[3]+8*unit)cy=titleBox[3]+8*unit+size*1.22;
  ops.push(...compassRose({cx,cy,size,northRad:spec.northRad||0,style,family,north:spec.north||'N'}));
 }
 const bar=show.scale?scaleBar({x:m+8*unit,y:height-m-14*unit,mpp,unit,units:spec.units,style,family}):null;
 if(bar)ops.push(...bar.ops);
 if(show.legend&&spec.legend?.length){
  const keyAt=(x,y)=>legend({x,y,entries:spec.legend,heading:spec.legendHeading,style,family,unit});
  // The key keeps its whole width on the page: where the reserved edge leaves too little
  // room, it stands as far right as it must (under a panel's edge, never off the left),
  // and lifts above the scale bar when the two would meet.
  let key=keyAt(rightEdge,height-m);
  const right=Math.min(width-m,Math.max(rightEdge,m+key.width));
  const barRight=bar?m+16*unit+bar.width:-Infinity,lift=bar&&right-key.width<barRight?bar.height+22*unit:0;
  if(right!==rightEdge||lift)key=keyAt(right,height-m-lift);
  ops.push(...key.ops);
 }
 return ops;
}

const boxesOverlap=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
const boxHits=(box,others)=>others.reduce((n,other)=>n+(boxesOverlap(box,other)?1:0),0);

/** How near the paper's edge a printer still prints, in points (5 mm). */
export const PRINTABLE_PT=14;

/**
 * Where a PDF map key of `size` [w, h] sits on a poster of `inner` [w, h] points,
 * with the city drawn at `map` [x, y, w, h]. The empty margin around the map is
 * tried first, including the sheet's print `margin`; if none holds the key, the
 * map corner that covers the fewest buildings, then any slot that covers none.
 * `buildings` and `occupied` are boxes in the same poster points.
 */
export function placePdfMapKey({inner,map,size,buildings=[],occupied=[],pad=8,margin=0,inset=PRINTABLE_PT}){
 const [iw,ih]=inner,[mx,my,mw,mh]=map,[kw,kh]=size;
 const x0=-margin+inset,y0=-margin+inset,x1=iw+margin-inset,y1=ih+margin-inset;
 const onPage=(x,y)=>x>=x0-1e-6&&y>=y0-1e-6&&x+kw<=x1+1e-6&&y+kh<=y1+1e-6;
 const boxAt=(x,y)=>[x,y,x+kw,y+kh];
 const clear=box=>boxHits(box,occupied)===0;
 const empty=box=>clear(box)&&boxHits(box,buildings)===0;
 const clamp=(x,y)=>[Math.max(x0,Math.min(x1-kw,x)),Math.max(y0,Math.min(y1-kh,y))];
 const right=mx+mw,bottom=my+mh;
 const gaps=[
  {side:'right',gap:x1-right,fit:x1-right>=kw},
  {side:'left',gap:mx-x0,fit:mx-x0>=kw},
  {side:'bottom',gap:y1-bottom,fit:y1-bottom>=kh},
  {side:'top',gap:my-y0,fit:my-y0>=kh},
 ].filter(row=>row.fit).sort((a,b)=>b.gap-a.gap);
 for(const {side,gap} of gaps){
  const slots=[];
  if(side==='right'||side==='left'){
   const slack=Math.max(0,gap-kw),away=Math.min(pad,slack);
   const x=side==='right'?right+away:mx-away-kw;
   slots.push([x,bottom-kh],[x,my+(mh-kh)/2],[x,my],[x,y0],[x,y1-kh]);
  }else{
   const slack=Math.max(0,gap-kh),away=Math.min(pad,slack);
   const y=side==='bottom'?bottom+away:my-away-kh;
   slots.push([right-kw,y],[mx+(mw-kw)/2,y],[mx,y],[x0,y],[x1-kw,y]);
  }
  for(const [sx,sy] of slots){
   const [x,y]=clamp(sx,sy);
   if(!onPage(x,y))continue;
   const box=boxAt(x,y);
   if(empty(box))return {x,y,box,where:'margin'};
  }
 }
 const corners=[[mx+pad,my+pad],[right-kw-pad,my+pad],[mx+pad,bottom-kh-pad],[right-kw-pad,bottom-kh-pad]];
 let best=null;
 const consider=(x,y,where)=>{
  const [cx,cy]=clamp(x,y);
  if(!onPage(cx,cy))return null;
  const box=boxAt(cx,cy),hits=boxHits(box,buildings),busy=clear(box)?0:1;
  // Covering a building is worse than sitting on other furniture: the furniture can move.
  const score=hits*1e6+busy;
  if(!best||score<best.score)best={x:cx,y:cy,box,where,score,hits};
  return hits===0?best:null;
 };
 for(const [x,y] of corners){
  const found=consider(x,y,'corner');
  if(found)return found;
 }
 // No corner is empty: walk the sheet for a slot that covers no building. The
 // buildings are marked on a fine grid once and summed, so a slot is one look
 // however many thousand buildings a large sheet holds.
 const cell=Math.max(2,Math.sqrt((x1-x0)*(y1-y0)/2e6));
 const nx=Math.ceil((x1-x0)/cell),ny=Math.ceil((y1-y0)/cell),row=nx+1;
 const sum=new Int32Array(row*(ny+1));
 for(const b of buildings){
  const c0=Math.max(0,Math.floor((b[0]-x0)/cell)),c1=Math.min(nx-1,Math.floor((b[2]-x0)/cell));
  const r0=Math.max(0,Math.floor((b[1]-y0)/cell)),r1=Math.min(ny-1,Math.floor((b[3]-y0)/cell));
  for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)sum[(r+1)*row+c+1]=1;
 }
 for(let r=1;r<=ny;r++)for(let c=1;c<=nx;c++)sum[r*row+c]+=sum[(r-1)*row+c]+sum[r*row+c-1]-sum[(r-1)*row+c-1];
 const wide=Math.ceil(kw/cell),high=Math.ceil(kh/cell);
 let least=null;
 for(let r=0;r+high<=ny;r++)for(let c=0;c+wide<=nx;c++){
  const covered=sum[(r+high)*row+c+wide]-sum[r*row+c+wide]-sum[(r+high)*row+c]+sum[r*row+c];
  if(!least||covered<least.covered)least={r,c,covered};
  if(!covered)return consider(x0+c*cell,y0+r*cell,'empty')||best;
 }
 if(least)consider(x0+least.c*cell,y0+least.r*cell,'empty');
 if(best)return best;
 const [x,y]=clamp(right-kw-pad,bottom-kh-pad);
 return {x,y,box:boxAt(x,y),where:'corner'};
}
