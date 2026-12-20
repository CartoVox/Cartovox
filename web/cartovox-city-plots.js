/* SPDX-License-Identifier: MIT
 * CartoVox city plots (1.0.2): the author's hand on one plot or one building.
 *
 * The planner lays a district's plots and houses; an author often wants one changed
 * without planning anything again: a plot split in two where two houses should stand,
 * two plots joined for a merchant's yard, a corner pulled out to the street, a house
 * pulled down, or a landmark of their own (a round temple, a guildhall with its wings)
 * stamped where the houses stood. Each is an edit of one chunk, made by the engine's
 * feature commands (cartovox-city-commands.js), so it is undone exactly and leaves
 * every other district byte for byte:
 *
 *   split-lot       {id, line: [[x, y], [x, y]]}  the plot cut along the line; a house
 *                   standing across it is cut too, and its people shared by floor area
 *   merge-lots      {id, with}                   two plots sharing a side become one
 *   reshape-lot     {id, ring}                   the plot's outline as drawn; a house
 *                   left standing outside it is pulled down
 *   delete-building {id}                         one building pulled down, its people gone
 *   stamp-building  {lot?, ring, kind, storeys?} a footprint of the author's own: the
 *                   buildings it covers are pulled down, and it is locked, so a replan of
 *                   its district keeps it (cartovox-city-fill.js keepLocked)
 *
 * A building the author locked is never cut, moved off its plot or pulled down here: the
 * edit is refused, and says so. Everything is in frame metres; the chunk stores metres
 * from its own origin, and rows an edit does not touch keep their exact bytes.
 */
import {CLASSES,NONE,featureId,parseFeatureId,buildingPlace} from './cartovox-city-doc.js';
import {clipByLine} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';
const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export const PLOT_COMMANDS=['split-lot','merge-lots','reshape-lot','delete-building','stamp-building'];
/** What a stamped landmark can be, as the chunk's building kinds. */
export const STAMP_KINDS=['church','hall','inn','warehouse','works','house'];
/** The smallest piece of a plot or a building an edit leaves, m². */
export const MIN_PIECE_M2=6;
/** Building kinds people live in: the rest (a church, a hall, works) house no one. */
const HOMES=new Set(['house','inn','townhouse','cottage','farmhouse','shanty']);

/* ---- geometry ------------------------------------------------------------------- */

export function ringArea(ring){
 let a=0;
 for(let i=0;i<ring.length;i++){const p=ring[i],q=ring[(i+1)%ring.length];a+=p[0]*q[1]-q[0]*p[1];}
 return a/2;
}
const area=ring=>Math.abs(ringArea(ring));
export function insideRing(p,ring){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];
  if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside;
}
function centreOf(ring){
 let x=0,y=0;
 for(const p of ring){x+=p[0];y+=p[1];}
 return [x/ring.length,y/ring.length];
}
function segmentsCross(a,b,c,d){
 const o=(p,q,r)=>Math.sign((q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]));
 return o(a,b,c)*o(a,b,d)<0&&o(c,d,a)*o(c,d,b)<0;
}
/** Whether a ring is simple: no two of its sides cross. */
export function simpleRing(ring){
 const n=ring.length;
 for(let i=0;i<n;i++)for(let j=i+1;j<n;j++){
  if(j===i+1||(i===0&&j===n-1))continue;
  if(segmentsCross(ring[i],ring[(i+1)%n],ring[j],ring[(j+1)%n]))return false;
 }
 return true;
}
export function ringsMeet(a,b){
 if(insideRing(a[0],b)||insideRing(b[0],a)||insideRing(centreOf(a),b))return true;
 for(let i=0;i<a.length;i++)for(let j=0;j<b.length;j++)if(segmentsCross(a[i],a[(i+1)%a.length],b[j],b[(j+1)%b.length]))return true;
 return false;
}
/* A ring with no repeated corners. */
function tidy(ring){
 const out=[];
 for(const p of ring){const q=out.at(-1);if(!q||Det.hypot(p[0]-q[0],p[1]-q[1])>.01)out.push(p);}
 while(out.length>2&&Det.hypot(out[0][0]-out.at(-1)[0],out[0][1]-out.at(-1)[1])<=.01)out.pop();
 return out;
}

/**
 * Two rings that share a side joined into one, or null when they share none. Each ring's
 * corners that lie on the other's sides are added to them first, so a plot whose side
 * runs along two of its neighbour's still meets it; then the sides the two share run
 * opposite ways and cancel, and what is left is walked into one outline.
 */
export function joinRings(a,b,tol=.35){
 const ccw=r=>ringArea(r)<0?[...r].reverse():r;
 const split=(ring,other)=>{
  const out=[];
  for(let i=0;i<ring.length;i++){
   const p=ring[i],q=ring[(i+1)%ring.length],dx=q[0]-p[0],dy=q[1]-p[1],L=dx*dx+dy*dy;
   out.push(p);
   if(!L)continue;
   const on=[];
   for(const c of other){
    const t=((c[0]-p[0])*dx+(c[1]-p[1])*dy)/L;
    if(t<=1e-6||t>=1-1e-6)continue;
    const x=p[0]+t*dx,y=p[1]+t*dy;
    if(Det.hypot(c[0]-x,c[1]-y)<=tol)on.push([t,[x,y]]);
   }
   on.sort((m,n)=>m[0]-n[0]);
   for(const [,x] of on)out.push(x);
  }
  return tidy(out);
 };
 const ra=split(ccw(a),b),rb=split(ccw(b),a);
 const same=(p,q)=>Det.hypot(p[0]-q[0],p[1]-q[1])<=tol;
 const sides=[];
 for(const r of [ra,rb])for(let i=0;i<r.length;i++)sides.push([r[i],r[(i+1)%r.length]]);
 const gone=new Set();
 let shared=0;
 for(let i=0;i<sides.length;i++){
  if(gone.has(i))continue;
  for(let j=i+1;j<sides.length;j++){
   if(gone.has(j))continue;
   if(same(sides[i][0],sides[j][1])&&same(sides[i][1],sides[j][0])){gone.add(i);gone.add(j);shared++;break;}
  }
 }
 if(!shared)return null;
 const left=sides.filter((_s,i)=>!gone.has(i));
 if(left.length<3)return null;
 const ring=[left[0][0]],used=new Set([0]);
 let tip=left[0][1];
 while(!same(tip,ring[0])){
  const k=left.findIndex((s,i)=>!used.has(i)&&same(s[0],tip));
  if(k<0)return null;
  used.add(k);ring.push(tip);tip=left[k][1];
  if(ring.length>left.length+1)return null;
 }
 // A pair of rings that leaves a second loop (a hole, or two plots touching at a corner
 // only) is not one plot.
 if(used.size!==left.length)return null;
 return tidy(ring);
}

/** One roof range covering a footprint, along the building's own angle: {cx, cy, w, d}. */
export function rangeFor(ring,angle){
 const ca=Det.cos(angle),sa=Det.sin(angle);
 let u0=Infinity,u1=-Infinity,v0=Infinity,v1=-Infinity;
 for(const p of ring){
  const u=p[0]*ca+p[1]*sa,v=-p[0]*sa+p[1]*ca;
  if(u<u0)u0=u;if(u>u1)u1=u;if(v<v0)v0=v;if(v>v1)v1=v;
 }
 const cu=(u0+u1)/2,cv=(v0+v1)/2;
 return [cu*ca-cv*sa,cu*sa+cv*ca,u1-u0,v1-v0];
}
/** The direction of a ring's longest side, radians. */
export function principalAngle(ring){
 let best=0,angle=0;
 for(let i=0;i<ring.length;i++){
  const p=ring[i],q=ring[(i+1)%ring.length],l=Det.hypot(q[0]-p[0],q[1]-p[1]);
  if(l>best){best=l;angle=Det.atan2(q[1]-p[1],q[0]-p[0]);}
 }
 return angle;
}

/* ---- chunk rows ------------------------------------------------------------------ */

/** A class's rows as plain objects, in chunk-local metres: {ring, ranges?, cols, extra}. */
export function rowsOf(chunk,cls){
 const t=chunk[cls],rows=[];
 const extras=chunk.extra.filter(([name,,values])=>name.startsWith(cls+'.')&&values.length===t.count);
 for(let i=0;i<t.count;i++){
  const row={ring:[],cols:{},extra:{}};
  for(let v=t.offsets[i];v<t.offsets[i+1];v++)row.ring.push([t.coords[2*v],t.coords[2*v+1]]);
  if(t.range_offsets){row.ranges=[];for(let r=t.range_offsets[i];r<t.range_offsets[i+1];r++)row.ranges.push([t.ranges[4*r],t.ranges[4*r+1],t.ranges[4*r+2],t.ranges[4*r+3]]);}
  for(const [name] of CLASSES[cls].columns)if(!['offsets','coords','range_offsets','ranges'].includes(name))row.cols[name]=t[name][i];
  for(const [name,,values] of extras)row.extra[name]=values[i];
  rows.push(row);
 }
 return rows;
}
/** Write rows back into a class's columns (and its added columns). */
export function writeRows(chunk,cls,rows){
 const t=chunk[cls],types=Object.fromEntries(CLASSES[cls].columns);
 const DT={u8:Uint8Array,u16:Uint16Array,u32:Uint32Array,f32:Float32Array};
 const n=rows.length,vertices=rows.reduce((s,r)=>s+r.ring.length,0);
 t.offsets=new Uint32Array(n+1);t.coords=new Float32Array(2*vertices);
 let v=0;
 rows.forEach((r,i)=>{for(const p of r.ring){t.coords[2*v]=p[0];t.coords[2*v+1]=p[1];v++;}t.offsets[i+1]=v;});
 if(types.range_offsets){
  const total=rows.reduce((s,r)=>s+(r.ranges||[]).length,0);
  t.range_offsets=new Uint32Array(n+1);t.ranges=new Float32Array(4*total);
  let k=0;
  rows.forEach((r,i)=>{for(const g of r.ranges||[]){t.ranges.set(g,4*k);k++;}t.range_offsets[i+1]=k;});
 }
 for(const [name,type] of CLASSES[cls].columns){
  if(['offsets','coords','range_offsets','ranges'].includes(name))continue;
  t[name]=DT[type].from(rows,r=>r.cols[name]);
 }
 chunk.extra=chunk.extra.map(([name,type,values])=>{
  if(!name.startsWith(cls+'.')||values.length!==t.count)return [name,type,values];
  return [name,type,values.constructor.from(rows,r=>r.extra[name]??0)];
 });
 t.count=n;
}
export const codeOf=(chunk,table,value)=>{
 const list=chunk.enums[table]||(chunk.enums[table]=[]);
 let k=list.indexOf(value);
 if(k<0){list.push(value);k=list.length-1;}
 return k;
};

/**
 * Give a chunk its people column when it has none (a town planned whole), sharing
 * `people` among its homes by floor area, the largest remainders first, so an edit can
 * say how many lived in what it changed.
 */
export function ensurePeople(chunk,people){
 if(chunk.extra.some(([name])=>name==='buildings.people'))return;
 const b=chunk.buildings,kinds=chunk.enums['buildings.kind']||[],floor=new Float64Array(b.count);
 let total=0;
 for(let i=0;i<b.count;i++){
  if(!HOMES.has(kinds[b.kind[i]]))continue;
  let a=0;
  for(let v=b.offsets[i],w=b.offsets[i+1];v<w;v++){const u=v+1<w?v+1:b.offsets[i];a+=b.coords[2*v]*b.coords[2*u+1]-b.coords[2*u]*b.coords[2*v+1];}
  floor[i]=Math.abs(a)/2*Math.max(1,b.storeys[i]);total+=floor[i];
 }
 const values=new Uint16Array(b.count),want=Math.max(0,Math.round(people||0));
 if(total>0&&want>0){
  // Stable largest remainder. Partition just the tied bin on each
  // successive byte of the fraction. No per-home pair or town-wide sort.
  let left=want,n=0;
  const order=new Uint32Array(b.count),bins=new Uint32Array(256);
  for(let i=0;i<b.count;i++)if(floor[i]){
   const share=want*floor[i]/total;
   left-=values[i]=Math.min(65535,Math.floor(share));
   if(values[i]<65535){floor[i]=share-values[i];order[n++]=i;}
  }
  while(n>left&&left>0){
   bins.fill(0);
   for(let j=0;j<n;j++)bins[Math.floor(floor[order[j]]*256)]++;
   let threshold=255,take=left;
   while(take>bins[threshold])take-=bins[threshold--];
   let tied=0,more=false;
   for(let j=0;j<n;j++){
    const i=order[j],x=floor[i]*256,k=Math.floor(x);
    if(k>threshold){values[i]++;left--;}
    else if(k===threshold){order[tied++]=i;floor[i]=x-k;if(x>k)more=true;}
   }
   n=tied;
   if(!more)break;
  }
  for(let i=0;i<Math.min(n,left);i++)values[order[i]]++;
 }
 chunk.extra.push(['buildings.people','u16',values]);
}
/** The people a chunk's buildings house (its people column), or null without one. */
export function chunkPeople(chunk){
 const column=chunk.extra.find(([name])=>name==='buildings.people');
 if(!column)return null;
 let n=0;for(const v of column[2])n+=v;
 return n;
}

/* ---- the edits ---------------------------------------------------------------------- */

const local=(chunk,p)=>[p[0]-chunk.origin[0],p[1]-chunk.origin[1]];
function lotIndex(chunk,ref){
 const k=chunk.lots.serial.indexOf(ref.serial);
 if(ref.cls!=='lots'||k<0)throw Error(uiText('That plot is no longer in the city.'));
 return k;
}
function refuseLocked(chunk,district,buildings,locks){
 for(const row of buildings)if(locks.has(featureId(district,'buildings',row.cols.serial)))
  throw Error(uiText('A building on this plot is locked. Unlock it to change it.'));
}
const PEOPLE='buildings.people';

/**
 * Apply one plot command to a decoded chunk, in place. `locks` is the set of feature ids
 * the author locked. Returns {created: [featureId], removed: [featureId], locks: [featureId]
 * to add}.
 */
export function editPlot(chunk,command,{locks=new Set()}={}){
 const district=chunk.district,ref=parseFeatureId(command.id??command.lot);
 const lots=rowsOf(chunk,'lots'),buildings=rowsOf(chunk,'buildings');
 const created=[],removed=[],locked=[];
 const newSerial=cls=>chunk.next_serial[cls]++;
 const onLot=k=>buildings.filter(b=>b.cols.lot===k);
 const newBuilding=(from,ring)=>{
  const row={ring,ranges:[rangeFor(ring,from.cols.angle)],cols:{...from.cols,serial:newSerial('buildings')},extra:{...from.extra}};
  created.push(featureId(district,'buildings',row.cols.serial));
  return row;
 };
 if(command.type==='split-lot'){
  const k=lotIndex(chunk,ref),lot=lots[k],held=onLot(k);
  refuseLocked(chunk,district,held,locks);
  const [a,b]=(command.line||[]).map(p=>local(chunk,p));
  if(!a||!b||Det.hypot(b[0]-a[0],b[1]-a[1])<.5)throw Error(uiText('Draw the line to split the plot along.'));
  const line={p:a,n:[-(b[1]-a[1]),b[0]-a[0]]};
  const [pos,neg]=clipByLine(lot.ring,line).map(r=>r&&tidy(r));
  if(!pos||!neg||area(pos)<MIN_PIECE_M2||area(neg)<MIN_PIECE_M2)throw Error(uiText('The line does not cut this plot in two.'));
  // The piece with more of the plot's buildings keeps its id; the other is a new plot.
  const side=ring=>held.reduce((s,h)=>s+(insideRing(centreOf(h.ring),ring)?area(h.ring):0),0);
  const keep=side(pos)>=side(neg)||(side(pos)===side(neg)&&area(pos)>=area(neg))?pos:neg,other=keep===pos?neg:pos;
  lot.ring=keep;
  const next={ring:other,cols:{...lot.cols,serial:newSerial('lots')},extra:{...lot.extra}};
  lots.push(next);
  const nextIndex=lots.length-1;
  created.push(featureId(district,'lots',next.cols.serial));
  for(const h of held){
   const [hp,hn]=clipByLine(h.ring,line).map(r=>r&&tidy(r));
   const pieces=[[hp,keep===pos?k:nextIndex],[hn,keep===pos?nextIndex:k]].filter(([r])=>r&&area(r)>=MIN_PIECE_M2);
   if(pieces.length<2){
    // Wholly on one side: it stands on that side's plot.
    const inKeep=insideRing(centreOf(h.ring),keep);
    h.cols.lot=inKeep?k:nextIndex;
    continue;
   }
   // Cut in two: each half a house of its own, the people shared by floor area.
   const total=h.extra[PEOPLE]||0,[first,second]=pieces,share=area(first[0])/(area(first[0])+area(second[0]));
   const extra=newBuilding(h,second[0]);
   h.ring=first[0];h.ranges=[rangeFor(first[0],h.cols.angle)];h.cols.lot=first[1];
   extra.cols.lot=second[1];
   // The new half has a separate address. Do not duplicate a named
   // business, guild or author override onto it.
   if('buildings.use' in extra.extra){
    extra.extra['buildings.use']=codeOf(chunk,'buildings.use','house');
    extra.extra['buildings.trade']=codeOf(chunk,'buildings.trade','');
    extra.extra['buildings.use_flags']=0;
   }
   if(PEOPLE in h.extra){h.extra[PEOPLE]=Math.round(total*share);extra.extra[PEOPLE]=total-h.extra[PEOPLE];}
   buildings.push(extra);
  }
 }else if(command.type==='merge-lots'){
  const k=lotIndex(chunk,ref),other=parseFeatureId(command.with);
  if(!other||other.district!==district)throw Error(uiText('Choose a plot beside this one, in the same district.'));
  const j=lotIndex(chunk,other);
  if(j===k)throw Error(uiText('Choose a plot beside this one, in the same district.'));
  const ring=joinRings(lots[k].ring,lots[j].ring);
  if(!ring||area(ring)<MIN_PIECE_M2)throw Error(uiText('These plots do not share a side.'));
  lots[k].ring=ring;
  // The neighbour's buildings stand on the joined plot; plots after it move up one.
  for(const h of buildings){
   if(h.cols.lot===j)h.cols.lot=k;
   if(h.cols.lot!==NONE&&h.cols.lot>j)h.cols.lot--;
  }
  removed.push(featureId(district,'lots',lots[j].cols.serial));
  lots.splice(j,1);
 }else if(command.type==='reshape-lot'){
  const k=lotIndex(chunk,ref),held=onLot(k);
  refuseLocked(chunk,district,held,locks);
  const ring=tidy((command.ring||[]).map(p=>local(chunk,p)));
  if(ring.length<3||area(ring)<MIN_PIECE_M2||!simpleRing(ring))throw Error(uiText('A plot needs an outline of three or more corners that does not cross itself.'));
  lots[k].ring=ring;
  // A building left standing outside its plot is pulled down.
  for(const h of held)if(!insideRing(centreOf(h.ring),ring)){h.gone=true;removed.push(featureId(district,'buildings',h.cols.serial));}
 }else if(command.type==='delete-building'){
  if(ref?.cls!=='buildings')throw Error(uiText('Choose a building to pull down.'));
  const h=buildings.find(b=>b.cols.serial===ref.serial);
  if(!h)throw Error(uiText('That building is no longer in the city.'));
  if(locks.has(command.id))throw Error(uiText('This building is locked. Unlock it to pull it down.'));
  h.gone=true;removed.push(command.id);
 }else if(command.type==='stamp-building'){
  const kind=STAMP_KINDS.includes(command.kind)?command.kind:'hall';
  const ring=tidy((command.ring||[]).map(p=>local(chunk,p)));
  if(ring.length<3||area(ring)<MIN_PIECE_M2||!simpleRing(ring))throw Error(uiText('A landmark needs an outline of three or more corners that does not cross itself.'));
  const oriented=ringArea(ring)<0?[...ring].reverse():ring;
  const k=ref?.cls==='lots'?lotIndex(chunk,ref):-1;
  // What it is built over comes down, but never a locked building.
  const covered=buildings.filter(h=>ringsMeet(h.ring,oriented));
  refuseLocked(chunk,district,covered,locks);
  for(const h of covered){h.gone=true;removed.push(featureId(district,'buildings',h.cols.serial));}
  const angle=principalAngle(oriented);
  const storeys=Math.max(1,Math.min(12,Math.round(Number(command.storeys)||(kind==='church'?1:2))));
  const row={ring:oriented,ranges:[rangeFor(oriented,angle)],cols:{serial:newSerial('buildings'),lot:k>=0?k:NONE,kind:codeOf(chunk,'buildings.kind',kind),
   storeys,roof:codeOf(chunk,'buildings.roof',command.shape==='rectangle'?'gable':'hip'),material:0,angle},extra:{}};
  for(const [name] of chunk.extra)if(name.startsWith('buildings.'))row.extra[name]=0;
  if(chunk.enums['buildings.use']){
   row.extra['buildings.use']=codeOf(chunk,'buildings.use',kind==='hall'?'town_hall':kind);
   row.extra['buildings.trade']=codeOf(chunk,'buildings.trade','');
   row.extra['buildings.use_flags']=1;
  }
  buildings.push(row);
  const id=featureId(district,'buildings',row.cols.serial);
  created.push(id);locked.push(id);
 }else throw Error(uiText('Unknown city command: {command}',{command:command.type}));
 writeRows(chunk,'lots',lots);
 writeRows(chunk,'buildings',buildings.filter(h=>!h.gone));
 const anchors=chunk.extra.find(([name])=>name==='buildings.anchor')?.[2];
 if(anchors)for(let i=0;i<anchors.length;i++)anchors[i]=Number.parseInt(buildingPlace(chunk,i).anchor,16);
 return {created,removed,locks:locked};
}

/* ---- footprints to stamp ------------------------------------------------------------ */

/** The landmark shapes offered, besides a polygon the author draws. */
export const STAMP_SHAPES=['rectangle','round','cross','ell','octagon'];

/**
 * A stamp's footprint centred on `at`, `size` metres across, turned by `angle`: a
 * rectangle (a hall), a round (a rotunda or a tower), a cross (a church with its
 * transepts), an L (a range with a wing) or an octagon (a chapter house). Frame metres.
 */
export function stampFootprint(shape,at,size,angle=0){
 const s=Math.max(4,Math.min(200,Number(size)||20))/2;
 let ring;
 if(shape==='round')ring=Array.from({length:20},(_,i)=>[s*Det.cos(i*Math.PI/10),s*Det.sin(i*Math.PI/10)]);
 else if(shape==='octagon')ring=Array.from({length:8},(_,i)=>[s*Det.cos((i+.5)*Math.PI/4),s*Det.sin((i+.5)*Math.PI/4)]);
 else if(shape==='cross'){const a=s,b=s*.32;ring=[[-b,-a],[b,-a],[b,-b],[a,-b],[a,b],[b,b],[b,a],[-b,a],[-b,b],[-a,b],[-a,-b],[-b,-b]];}
 else if(shape==='ell'){const a=s,b=s*.1;ring=[[-a,-a],[b,-a],[b,b],[a,b],[a,a],[-a,a]];}
 else ring=[[-s,-s*.6],[s,-s*.6],[s,s*.6],[-s,s*.6]];
 const ca=Det.cos(angle),sa=Det.sin(angle);
 return ring.map(([u,v])=>[Math.round((at[0]+u*ca-v*sa)*100)/100,Math.round((at[1]+u*sa+v*ca)*100)/100]);
}
