/* SPDX-License-Identifier: MIT
 * CartoVox city document, schema v1 (Delta V15): the header, the district chunk codec
 * and the stable feature ids. docs/design/city-builder-v15.md §5.2 is the written form.
 *
 * A city is a header (city.json) plus one chunk per district. A chunk is columnar: a
 * short JSON header and typed arrays, coordinates as Float32 metres from the district's
 * origin. Nothing here is drawn or planned; the engine fills chunks
 * (cartovox-city-fill.js) and the renderer reads them (cartovox-city-paint.js).
 *
 * Byte stability is defined on the raw chunk bytes: decodeChunk then encodeChunk gives
 * the same bytes back, and every district's sha256 is taken over those raw bytes. The
 * gzip layer around them is for storage only, so two engines that compress differently
 * still agree on what a chunk is.
 */

import './cartovox-city-uses.js';
import {bbox,centroid,dist,pointInRing} from './cartovox-settlement-geom.js';

/** The shared CB1 key, always computed in the frame, never in chunk coordinates. */
export function buildingPlace(chunk,i){
 const at=centroid(ringOf(chunk,'buildings',i));
 return {at,anchor:globalThis.CartoVoxCityUses.anchor(at).toString(16).padStart(8,'0')};
}

// Labels, signs and keepers share one physical place. Feature ids remain
// convenient for the live map, but a serial is only local to one ward.
const premises=/^([\w-]+:building:\d+)(:keeper|:sign)?$/;
function renameKeys(table,keys){
 const key=id=>keys.get(id)||id;
 return {...table,names:Object.fromEntries(Object.entries(table.names).map(([id,v])=>[key(id),v])),
  ...(table.locked?{locked:table.locked.map(key)}:{})};
}

function namedPlaces(doc,changed){
 const groups=new Map();
 for(const key of Object.keys(doc.names?.names||{})){
  const m=premises.exec(key);
  if(!m)continue;
  const {district,serial}=parseFeatureId(m[1]);
  if(changed&&!changed.has(district))continue;
  if(!groups.has(district))groups.set(district,new Map());
  const rows=groups.get(district);
  if(!rows.has(serial))rows.set(serial,{id:m[1],keys:[]});
  rows.get(serial).keys.push(key);
 }
 const places=[];
 for(const [id,rows] of groups){
  if(!doc.chunks.has(id))continue;
  const c=decodeChunk(doc.chunks.get(id));
  for(let i=0;i<c.buildings.count;i++){
   const row=rows.get(c.buildings.serial[i]);
   if(row)places.push({...row,...buildingPlace(c,i)});
  }
 }
 return places;
}

function storePlace(places,row,feature){
 // A two-metre bucket (or even its hash) may be shared. Keep both
 // coordinates and disambiguate the key without changing the CB1 hash.
 let key=row.anchor,n=0;
 while(places[key])key=row.anchor+'~'+(++n);
 places[key]={at:row.at,...(feature?{feature}:{})};
 return key;
}

export function namesForSave(doc){
 const table=doc.names||{version:1,names:{}};
 const places={...table.places},keys=new Map();
 for(const row of namedPlaces(doc)){
  const key=storePlace(places,row,row.id);
  for(const id of row.keys)keys.set(id,key+id.slice(row.id.length));
 }
 return keys.size?{...renameKeys(table,keys),places}:table;
}

// Resolve at in the new fabric. Sort the few named points by x, then
// visit each replacement footprint once, even when a whole city changes.
export function followPlaces(before,after,districts,onMatch){
 const changed=new Set(districts),table=before.names;
 const rows=namedPlaces(before,changed);
 const author=after.header.author?.buildings;
 for(const [anchor,value] of Object.entries(author||{})){
  if(Array.isArray(value?.at))rows.push({anchor,at:value.at,value});
 }
 if(!rows.length)return;
 rows.sort((a,b)=>a.at[0]-b.at[0]);
 for(const district of changed){
  if(!after.chunks.has(district))continue;
  const c=decodeChunk(after.chunks.get(district));
  for(let i=0;i<c.buildings.count;i++){
   const ring=ringOf(c,'buildings',i),box=bbox(ring);
   let lo=0,hi=rows.length;
   while(lo<hi){
    const mid=(lo+hi)>>>1;
    if(rows[mid].at[0]<box.x0-6)lo=mid+1;else hi=mid;
   }
   let place;
   for(let j=lo;j<rows.length&&rows[j].at[0]<=box.x1+6;j++){
    const row=rows[j],y=row.at[1];
    if(y<box.y0-6||y>box.y1+6)continue;
    place??=buildingPlace(c,i);
    const d=dist(place.at,row.at),inside=pointInRing(row.at,ring);
    if(!inside&&d>6)continue;
    const rank=inside?d/(1+d):1+d;
    if(row.rank===undefined||rank<row.rank){
     row.rank=rank;
     row.match={...place,district,index:i,id:featureId(district,'buildings',c.buildings.serial[i])};
    }
   }
  }
 }
 const keys=new Map(),places={...table?.places},used=new Set();
 const overrides={...author};
 for(const row of rows.sort((a,b)=>(a.rank??Infinity)-(b.rank??Infinity))){
  const match=row.match;
  if(row.value){
   if(match)onMatch?.(match.district,match.index,row.value);
   if(match&&match.anchor!==row.anchor&&!overrides[match.anchor]){
    delete overrides[row.anchor];
    overrides[match.anchor]=row.value;
   }
   continue;
  }
  // A vanished house retains its record, never give two innkeepers
  // the same key or attach its name to a newly recycled serial.
  const id=match&&!used.has(match.id)?match.id:storePlace(places,row);
  used.add(id);
  if(id!==row.id)for(const k of row.keys)keys.set(k,id+k.slice(row.id.length));
 }
 if(author)after.header.author={...after.header.author,buildings:overrides};
 if(keys.size)after.names={...renameKeys(table,keys),...(Object.keys(places).length?{places}:{})};
}

export const CITY_FORMAT='cartovox-city';
export const CITY_VERSION=1;
export const CHUNK_FORMAT='cartovox-city-chunk';
export const CHUNK_VERSION=1;
export const ENGINE={id:'cartovox-city',version:'1.0.0'};
const MAGIC=[0x43,0x56,0x44,0x31];// "CVD1"
const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
/* A figure in the reader's groups and decimal mark (web/formatting.js); in English, and
   in a worker without the formatter, as toLocaleString('en') wrote it. */
const shownNumber=n=>globalThis.AtlasFormatting?.localeString?.(n,{},'en')??n.toLocaleString('en');

/** Container limits. They cap the container, never the plan: a city that fits the
    population cap (owner decision D2) always fits these. */
export const LIMITS={
 population:2000000,
 documentFeatures:2500000,
 // A district is at most 1.5 km² and about 28,000 people (cartovox-city-districts.js);
 // a town of up to 30,000 people planned whole is one district too.
 chunkFeatures:100000,
 chunkBytes:64*1024*1024,
 districts:4096,
 name:80,
 // "About this city": a few lines the author writes (author.about).
 about:1000,
};

const DTYPES={u8:Uint8Array,u16:Uint16Array,i16:Int16Array,u32:Uint32Array,i32:Int32Array,f32:Float32Array};

/** The feature classes in a chunk, their id word, and their columns in file order.
    `offsets` count vertices (vertex i is coords[2i], coords[2i+1]); rings are open. */
export const CLASSES={
 streets:{word:'street',columns:[['offsets','u32'],['coords','f32'],['serial','u32'],['class','u8'],['role','u8'],['flags','u8'],['width','f32']]},
 blocks:{word:'block',columns:[['offsets','u32'],['coords','f32'],['serial','u32'],['ward','u8']]},
 lots:{word:'lot',columns:[['offsets','u32'],['coords','f32'],['serial','u32'],['block','u32'],['flags','u8']]},
 buildings:{word:'building',columns:[['offsets','u32'],['coords','f32'],['serial','u32'],['lot','u32'],['kind','u8'],['storeys','u8'],['roof','u8'],['material','u8'],['angle','f32'],['range_offsets','u32'],['ranges','f32']]},
 // Props are points: one coordinate pair each.
 props:{word:'prop',columns:[['coords','f32'],['serial','u32'],['kind','u8'],['size','f32']]},
};
export const CLASS_ORDER=Object.keys(CLASSES);
/** A u32 reference that points at nothing (a lot outside any block, a building on no lot). */
export const NONE=0xffffffff;

/** Street flags. */
export const STREET_FLAGS={stepped:1,followsContour:2,approachSpur:4};
/** Lot flags. */
export const LOT_FLAGS={frontage:1};

/** Enumerations a chunk starts from. Each chunk writes its own tables, so a value added
    later is additive: a reader maps codes through the chunk's table, never this one. */
export const ENUMS={
 'streets.class':['royal','main','town','local','trail','alley'],
 'streets.role':['street','lane','quay','bridge','approach'],
 'blocks.ward':['residential','market','green','garden','craft','townhouse','gentry','manor','temple','docks','slum','toft'],
 'buildings.kind':['house','church','stall'],
 'buildings.roof':['gable','hip','flat'],
 'buildings.material':['default'],
 'props.kind':['tree','well','pond'],
};

/** The stable id of a feature: `district:class:serial`. A serial is given once and never
    reused within its district, so deleting a feature leaves every other id alone. */
export function featureId(district,cls,serial){
 const word=CLASSES[cls]?.word;
 if(!word)throw Error('Unknown feature class: '+cls);
 return `${district}:${word}:${serial}`;
}
export function parseFeatureId(id){
 const match=/^([A-Za-z0-9_-]{1,64}):(street|block|lot|building|prop):(\d{1,10})$/.exec(String(id));
 if(!match)return null;
 const cls=CLASS_ORDER.find(name=>CLASSES[name].word===match[2]);
 return {district:match[1],cls,serial:Number(match[3])};
}

const DISTRICT_ID=/^[A-Za-z0-9_-]{1,64}$/;
export function validDistrictId(id){return typeof id==='string'&&DISTRICT_ID.test(id);}

/** A chunk with no features, ready to be filled column by column. */
export function emptyChunk(district,origin=[0,0]){
 if(!validDistrictId(district))throw Error(uiText('A district id is 1-64 letters, digits, - or _.'));
 const chunk={format:CHUNK_FORMAT,version:CHUNK_VERSION,district,origin:[origin[0],origin[1]],
  enums:JSON.parse(JSON.stringify(ENUMS)),next_serial:{},extra:[]};
 for(const cls of CLASS_ORDER){
  chunk.next_serial[cls]=0;
  const table={count:0};
  for(const [name,type] of CLASSES[cls].columns)table[name]=new DTYPES[type](name==='offsets'||name==='range_offsets'?1:0);
  chunk[cls]=table;
 }
 return chunk;
}

/**
 * Pack polygons or polylines (arrays of [x, y] in frame metres) into offsets and coords
 * relative to `origin`. Used by the fill and by tests; the renderer reads the arrays.
 */
export function packRings(rings,origin){
 let vertices=0;
 for(const ring of rings)vertices+=ring.length;
 const offsets=new Uint32Array(rings.length+1),coords=new Float32Array(vertices*2);
 let v=0;
 rings.forEach((ring,i)=>{
  for(const p of ring){coords[2*v]=p[0]-origin[0];coords[2*v+1]=p[1]-origin[1];v++;}
  offsets[i+1]=v;
 });
 return {offsets,coords};
}

/** Feature i of a class as an array of [x, y] in frame metres. */
export function ringOf(chunk,cls,i){
 const t=chunk[cls],o=chunk.origin,out=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)out.push([t.coords[2*v]+o[0],t.coords[2*v+1]+o[1]]);
 return out;
}

// Copy variable-width records without decoding and repacking the coordinates.
// A ward shares the original origin, so even the low bits of a roof stay put.
function spans(rows,data,offsets,width){
 const index=new Uint32Array(rows.length+1);
 for(let i=0;i<rows.length;i++)index[i+1]=index[i]+offsets[rows[i]+1]-offsets[rows[i]];
 const values=new data.constructor(index[rows.length]*width);
 for(let i=0;i<rows.length;i++){
  const a=offsets[rows[i]]*width,b=offsets[rows[i]+1]*width;
  for(let k=a,j=index[i]*width;k<b;k++)values[j++]=data[k];
 }
 return [index,values];
}

/** Select rows of a chunk, preserving serials, optional columns and parent links. */
export function selectChunk(source,district,rows){
 const chunk={...source,district,next_serial:{...source.next_serial},extra:[]};
 const byRow=(array,which,width=1)=>{
  const out=new array.constructor(which.length*width);
  for(let i=0;i<which.length;i++)for(let j=0;j<width;j++)out[i*width+j]=array[which[i]*width+j];
  return out;
 };
 for(const cls of CLASS_ORDER){
  const t=source[cls],which=rows[cls],out=chunk[cls]={count:which.length};
  if(t.offsets)[out.offsets,out.coords]=spans(which,t.coords,t.offsets,2);
  if(t.ranges)[out.range_offsets,out.ranges]=spans(which,t.ranges,t.range_offsets,4);
  for(const [key] of CLASSES[cls].columns)if(!out[key])out[key]=byRow(t[key],which,key==='coords'?2:1);
 }
 for(const [parent,child,key] of [['blocks','lots','block'],['lots','buildings','lot']]){
  const indices=new Uint32Array(source[parent].count).fill(NONE);
  rows[parent].forEach((i,j)=>{indices[i]=j;});
  const links=chunk[child][key];
  for(let i=0;i<links.length;i++)links[i]=indices[links[i]]??NONE;
 }
 const holes=source.extra.find(([key])=>key==='buildings.hole_offsets');
 if(holes){
  const coords=source.extra.find(([key])=>key==='buildings.hole_coords');
  const [offsets,points]=spans(rows.buildings,coords[2],holes[2],2);
  chunk.extra.push([holes[0],holes[1],offsets],[coords[0],coords[1],points]);
 }
 for(const [key,type,data] of source.extra){
  if(key==='buildings.hole_offsets'||key==='buildings.hole_coords')continue;
  const cls=key.split('.')[0];
  chunk.extra.push([key,type,rows[cls]&&data.length===source[cls].count?byRow(data,rows[cls]):data]);
 }
 return chunk;
}

/** The number of features a chunk carries, every class together. */
export function chunkFeatureCount(chunk){
 return CLASS_ORDER.reduce((n,cls)=>n+chunk[cls].count,0);
}

const align8=n=>(n+7)&~7;

/** Check the column lengths agree with the counts; throws a plain-English error. */
export function checkChunk(chunk){
 if(chunk.format!==CHUNK_FORMAT||chunk.version!==CHUNK_VERSION)throw Error(uiText('Use a CartoVox city chunk v1.'));
 if(!validDistrictId(chunk.district))throw Error(uiText('A chunk names its district with a short id.'));
 if(!Array.isArray(chunk.origin)||chunk.origin.length!==2||!chunk.origin.every(Number.isFinite))throw Error(uiText('A chunk origin is two numbers.'));
 let features=0;
 for(const cls of CLASS_ORDER){
  const t=chunk[cls],n=t.count;
  if(!Number.isInteger(n)||n<0)throw Error(uiText('The {kind} count is not a whole number.',{kind:cls}));
  features+=n;
  for(const [name,type] of CLASSES[cls].columns){
   const a=t[name];
   if(!(a instanceof DTYPES[type]))throw Error(uiText('{column} must be a {type} array.',{column:`${cls}.${name}`,type}));
  }
  if(t.offsets){
   if(t.offsets.length!==n+1||t.offsets[0]!==0)throw Error(uiText('{column} must hold one more entry than features.',{column:`${cls}.offsets`}));
   for(let i=0;i<n;i++)if(t.offsets[i+1]<t.offsets[i])throw Error(uiText('{column} must not fall.',{column:`${cls}.offsets`}));
   if(t.coords.length!==2*t.offsets[n])throw Error(uiText('{column} must hold two numbers per vertex.',{column:`${cls}.coords`}));
  }else if(t.coords.length!==2*n)throw Error(uiText('{column} must hold one point per feature.',{column:`${cls}.coords`}));
  for(const [name] of CLASSES[cls].columns){
   if(['offsets','coords','range_offsets','ranges'].includes(name))continue;
   if(t[name].length!==n)throw Error(uiText('{column} must hold one value per feature.',{column:`${cls}.${name}`}));
  }
  if(t.range_offsets){
   if(t.range_offsets.length!==n+1||t.range_offsets[0]!==0)throw Error(uiText('{column} must hold one more entry than features.',{column:`${cls}.range_offsets`}));
   for(let i=0;i<n;i++)if(t.range_offsets[i+1]<t.range_offsets[i])throw Error(uiText('{column} must not fall.',{column:`${cls}.range_offsets`}));
   if(t.ranges.length!==4*t.range_offsets[n])throw Error(uiText('{column} must hold four numbers per roof range.',{column:`${cls}.ranges`}));
  }
  if(!Number.isInteger(chunk.next_serial?.[cls])||chunk.next_serial[cls]<0)throw Error(uiText('The next {kind} serial is missing.',{kind:cls}));
  for(let i=0;i<n;i++)if(t.serial[i]>=chunk.next_serial[cls])throw Error(uiText('A {kind} serial is not below the next serial.',{kind:cls}));
 }
 if(features>LIMITS.chunkFeatures)throw Error(uiText('A district holds at most {count} features.',{count:shownNumber(LIMITS.chunkFeatures)}));
 return chunk;
}

/** Raw chunk bytes (.cvd). Deterministic: the same chunk always gives the same bytes. */
export function encodeChunk(chunk){
 checkChunk(chunk);
 const arrays=[];
 for(const cls of CLASS_ORDER)for(const [name,type] of CLASSES[cls].columns)arrays.push([`${cls}.${name}`,type,chunk[cls][name]]);
 // Columns a later writer added: kept, in their own order, so a v1 reader round-trips them.
 for(const [name,type,values] of chunk.extra||[])arrays.push([name,type,values]);
 const counts=Object.fromEntries(CLASS_ORDER.map(cls=>[cls,chunk[cls].count]));
 const head={format:CHUNK_FORMAT,version:CHUNK_VERSION,district:chunk.district,origin:chunk.origin,counts,
  enums:chunk.enums,next_serial:chunk.next_serial,arrays:arrays.map(([name,type,values])=>[name,type,values.length])};
 const json=new TextEncoder().encode(JSON.stringify(head));
 const start=align8(8+json.length);
 let total=start;
 for(const [,,values] of arrays)total=align8(total+values.byteLength);
 if(total>LIMITS.chunkBytes*4)throw Error(uiText('This district is too large to store.'));
 const out=new Uint8Array(total);
 out.set(MAGIC,0);
 new DataView(out.buffer).setUint32(4,json.length,true);
 out.set(json,8);
 out.fill(0x20,8+json.length,start);
 let at=start;
 for(const [,,values] of arrays){
  out.set(littleEndianBytes(values),at);
  at=align8(at+values.byteLength);
 }
 return out;
}

const LITTLE=new Uint8Array(new Uint16Array([1]).buffer)[0]===1;
function littleEndianBytes(values){
 const bytes=new Uint8Array(values.buffer,values.byteOffset,values.byteLength);
 if(LITTLE||values.BYTES_PER_ELEMENT===1)return bytes;
 const swapped=new Uint8Array(bytes.length),k=values.BYTES_PER_ELEMENT;
 for(let i=0;i<bytes.length;i+=k)for(let j=0;j<k;j++)swapped[i+j]=bytes[i+k-1-j];
 return swapped;
}

/** Read raw chunk bytes. The typed arrays are views on one copy of the bytes. */
export function decodeChunk(input){
 const bytes=input instanceof Uint8Array?input:new Uint8Array(input);
 if(bytes.length<8||MAGIC.some((b,i)=>bytes[i]!==b))throw Error(uiText('This is not a CartoVox city chunk.'));
 if(!LITTLE)throw Error('City chunks are read on little-endian machines only.');
 const own=bytes.slice();// one aligned copy, so every view starts on its own boundary
 const length=new DataView(own.buffer).getUint32(4,true);
 if(8+length>own.length)throw Error(uiText('The chunk header runs past the chunk.'));
 let head;
 try{head=JSON.parse(new TextDecoder().decode(own.subarray(8,8+length)));}catch{throw Error(uiText('The chunk header is not readable.'));}
 if(head.format!==CHUNK_FORMAT||head.version!==CHUNK_VERSION)throw Error(uiText('Use a CartoVox city chunk v1.'));
 const chunk={format:head.format,version:head.version,district:head.district,origin:head.origin,
  enums:head.enums,next_serial:head.next_serial,extra:[]};
 for(const cls of CLASS_ORDER)chunk[cls]={count:head.counts?.[cls]??0};
 let at=align8(8+length);
 for(const [name,type,count] of head.arrays||[]){
  const Type=DTYPES[type];
  if(!Type||!Number.isInteger(count)||count<0)throw Error(uiText('The chunk lists a column it cannot read.'));
  const size=count*Type.BYTES_PER_ELEMENT;
  if(at+size>own.length)throw Error(uiText('A chunk column runs past the chunk.'));
  const values=new Type(own.buffer,at,count);
  at=align8(at+size);
  const dot=name.indexOf('.'),cls=name.slice(0,dot),column=name.slice(dot+1);
  if(CLASSES[cls]?.columns.some(([c,t])=>c===column&&t===type))chunk[cls][column]=values;
  else chunk.extra.push([name,type,values]);
 }
 if(at!==own.length)throw Error(uiText('The chunk has bytes no column accounts for.'));
 return checkChunk(chunk);
}

async function pipe(bytes,stream){
 const out=new Response(new Blob([bytes]).stream().pipeThrough(stream));
 return new Uint8Array(await out.arrayBuffer());
}
/** gzip for storage and transfer. */
export function gzip(bytes){return pipe(bytes,new CompressionStream('gzip'));}
export function gunzip(bytes){return pipe(bytes,new DecompressionStream('gzip'));}

/** JSON with its keys sorted, so the same value always writes the same text. */
export function canonicalJSON(value){
 if(Array.isArray(value))return '['+value.map(canonicalJSON).join(',')+']';
 if(value&&typeof value==='object')return '{'+Object.keys(value).sort().filter(k=>value[k]!==undefined).map(k=>JSON.stringify(k)+':'+canonicalJSON(value[k])).join(',')+'}';
 return JSON.stringify(value);
}
/**
 * The digest of a fill spec: a district whose spec hashes the same need not be filled
 * again. A spec's `ground` (the field in document form, typed arrays) is stood for by its
 * `ground_hash`.
 */
export function specHash(spec){
 const {ground,...rest}=spec;
 return sha256Hex(new TextEncoder().encode(canonicalJSON(rest)));
}

export async function sha256Hex(bytes){
 const digest=await crypto.subtle.digest('SHA-256',bytes);
 return [...new Uint8Array(digest)].map(b=>b.toString(16).padStart(2,'0')).join('');
}

/* ---- the header (city.json) --------------------------------------------- */

const isObject=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const finite=(v,label)=>{if(!Number.isFinite(v))throw Error(uiText('{label} must be a number.',{label}));return v;};
const box4=(v,label)=>{if(!Array.isArray(v)||v.length!==4||!v.every(Number.isFinite))throw Error(uiText('{label} must be four numbers.',{label}));return v;};

/** Validate a city.json header. Python's world/city_document.py validates the same rules. */
const LABEL_FACE_IDS=new Set(['serif','capitals','sans','legible','script']);
function validateTownLettering(author){
 if(!author)return;
 if(author.lettering!==undefined){
  const lettering=author.lettering;
  if(!isObject(lettering))throw Error(uiText('Town lettering is an object.'));
  if(lettering.face!==undefined&&!LABEL_FACE_IDS.has(lettering.face))throw Error(uiText('Choose one of the bundled faces.'));
  if(lettering.halo!==undefined&&typeof lettering.halo!=='boolean')throw Error(uiText('Town lettering is an object.'));
  if(lettering.shadow!==undefined&&typeof lettering.shadow!=='boolean')throw Error(uiText('Town lettering is an object.'));
  if(lettering.tracking!==undefined&&(!Number.isFinite(lettering.tracking)||lettering.tracking<-.2||lettering.tracking>1))throw Error(uiText('Town lettering is an object.'));
 }
 if(author.labels===undefined)return;
 const labels=author.labels;
 if(!isObject(labels)||Array.isArray(labels)||Object.keys(labels).length>200)throw Error(uiText('Label edits are an object of at most 200 names.'));
 for(const [id,edit] of Object.entries(labels)){
  if(!/^[0-9a-f]{8}$/.test(id)||!isObject(edit)||!Array.isArray(edit.at)||edit.at.length!==2||edit.at.some(v=>!Number.isFinite(v))||typeof edit.kind!=='string'||!edit.kind)
   throw Error(uiText('A label edit needs its anchor, its place and its kind.'));
  if(edit.text!==undefined&&(typeof edit.text!=='string'||edit.text.length>80))throw Error(uiText('A label edit needs its anchor, its place and its kind.'));
  if(edit.sizeMm!==undefined&&(!Number.isFinite(edit.sizeMm)||edit.sizeMm<=0||edit.sizeMm>40))throw Error(uiText('A label edit needs its anchor, its place and its kind.'));
  if(edit.along!==undefined&&(!Number.isFinite(edit.along)||edit.along<0||edit.along>1))throw Error(uiText('A label edit needs its anchor, its place and its kind.'));
  if(edit.hide!==undefined&&typeof edit.hide!=='boolean')throw Error(uiText('A label edit needs its anchor, its place and its kind.'));
  if(edit.face!==undefined&&!LABEL_FACE_IDS.has(edit.face))throw Error(uiText('Choose one of the bundled faces.'));
 }
}
/* The key's choice of places (cartovox-city-places.js keyChoice). Python's
   world/city_document.py checks the same. */
function validateKeyPlaces(author){
 const key=author?.keyPlaces;
 if(key===undefined)return;
 const bad=()=>{throw Error(uiText('The places in the key are a choice and two lists of at most 200 places.'));};
 if(!isObject(key)||Array.isArray(key)||(key.only!==undefined&&key.only!=='all'&&key.only!=='mine'))bad();
 for(const name of ['omit','add']){
  const list=key[name];
  if(list===undefined)continue;
  if(!Array.isArray(list)||list.length>200)bad();
  for(const e of list)if(!isObject(e)||typeof e.id!=='string'||!e.id||e.id.length>120||typeof e.kind!=='string'||!e.kind||e.kind.length>40
   ||!Array.isArray(e.at)||e.at.length!==2||!e.at.every(Number.isFinite))bad();
 }
}
export function validateHeader(header){
 if(!isObject(header))throw Error(uiText('A city document is an object.'));
 if(header.format!==CITY_FORMAT||header.version!==CITY_VERSION)throw Error(uiText('Use a CartoVox city document v1.'));
 if(typeof header.id!=='string'||!/^[A-Za-z0-9_.-]{1,80}$/.test(header.id))throw Error(uiText('A city id is 1-80 letters, digits, ., - or _.'));
 if(typeof header.name!=='string'||!header.name.trim()||header.name.length>LIMITS.name)throw Error(uiText('A city name is 1-80 characters.'));
 if(!Number.isInteger(header.seed)||header.seed<0||header.seed>2147483647)throw Error(uiText('The city seed must be a whole number.'));
 if(!isObject(header.engine)||header.engine.id!==ENGINE.id||typeof header.engine.version!=='string')throw Error(uiText('The city names the engine that planned it.'));
 const people=header.population;
 if(!isObject(people)||!Number.isInteger(people.target)||people.target<1||people.target>LIMITS.population)throw Error(uiText('A city holds 1 to {count} people.',{count:shownNumber(LIMITS.population)}));
 if(!Number.isInteger(people.placed)||people.placed<0)throw Error(uiText('The placed population must be a whole number.'));
 const frame=header.frame;
 if(!isObject(frame)||frame.units!=='m'||frame.axes!=='x-east-y-south')throw Error(uiText('A city frame is in metres, x east and y south.'));
 box4(frame.extent,uiText('The frame extent'));
 if(!(frame.extent[2]>0&&frame.extent[3]>0))throw Error(uiText('The frame extent must have a size.'));
 if(frame.site!==null&&!isObject(frame.site))throw Error(uiText('A city site is an object or null.'));
 const terrain=header.terrain;
 if(!isObject(terrain))throw Error(uiText('A city carries its terrain index.'));
 finite(terrain.cell_m,uiText('The terrain cell size'));
 if(!(terrain.cell_m>0))throw Error(uiText('The terrain cell size must be positive.'));
 if(!Array.isArray(terrain.origin)||terrain.origin.length!==2||!terrain.origin.every(Number.isFinite))throw Error(uiText('The terrain origin is two numbers.'));
 for(const key of ['cols','rows'])if(!Number.isInteger(terrain[key])||terrain[key]<1||terrain[key]>8192)throw Error(uiText('The terrain grid is 1 to 8,192 cells a side.'));
 if(terrain.height!=='terrain/height.i16.gz'||terrain.water!=='terrain/water.json')throw Error(uiText('The terrain files have fixed names.'));
 if(terrain.base!==undefined&&terrain.base!=='terrain/base.i16.gz')throw Error(uiText('The terrain files have fixed names.'));
 if(header.author!==undefined&&!isObject(header.author))throw Error(uiText('A city\'s author settings are an object.'));
 if(header.author?.locks!==undefined&&!Array.isArray(header.author.locks))throw Error(uiText('Locked features are a list of ids.'));
 validateTownLettering(header.author);validateKeyPlaces(header.author);
 if(header.author?.about!==undefined&&(typeof header.author.about!=='string'||header.author.about.length>LIMITS.about))throw Error(uiText('A city’s description is at most {count} characters.',{count:shownNumber(LIMITS.about)}));
 if(!isObject(header.intent))throw Error(uiText('A city carries its intent.'));
 const plan=header.plan;
 // A sketch (drawn ground and intent, not yet planned) has no districts.
 if(!isObject(plan)||!Array.isArray(plan.districts))throw Error(uiText('A city plan lists its districts.'));
 if(plan.districts.length>LIMITS.districts)throw Error(uiText('A city has at most {count} districts.',{count:LIMITS.districts}));
 const seen=new Set();
 let features=0;
 for(const d of plan.districts){
  if(!isObject(d)||!validDistrictId(d.id))throw Error(uiText('Each district has a short id.'));
  if(seen.has(d.id))throw Error(uiText('District ids must be unique.'));
  seen.add(d.id);
  if(d.chunk!==`districts/${d.id}.cvd.gz`)throw Error(uiText('A district chunk is stored as {path}.',{path:'districts/<id>.cvd.gz'}));
  if(typeof d.sha256!=='string'||!/^[0-9a-f]{64}$/.test(d.sha256))throw Error(uiText('Each district records the sha256 of its chunk.'));
  if(!Number.isInteger(d.revision)||d.revision<0)throw Error(uiText('Each district has a revision.'));
  box4(d.bbox,uiText('A district box'));
  if(!isObject(d.counts))throw Error(uiText('Each district counts its features.'));
  for(const cls of CLASS_ORDER){if(!Number.isInteger(d.counts[cls])||d.counts[cls]<0)throw Error(uiText('Each district counts its features.'));features+=d.counts[cls];}
 }
 if(features>LIMITS.documentFeatures)throw Error(uiText('A city holds at most {count} features.',{count:shownNumber(LIMITS.documentFeatures)}));
 if(!Number.isInteger(header.revision)||header.revision<0)throw Error(uiText('A city has a revision.'));
 return header;
}

/** The counts a district entry records for its chunk. */
export function chunkCounts(chunk){
 return Object.fromEntries(CLASS_ORDER.map(cls=>[cls,chunk[cls].count]));
}

/** The tile index: which districts touch each `tile_m` square of the frame. */
export function tileIndex(districts,tileM=512){
 const tiles={};
 for(const d of districts){
  const [x0,y0,x1,y1]=d.bbox;
  for(let ty=Math.floor(y0/tileM);ty<=Math.floor(y1/tileM);ty++)for(let tx=Math.floor(x0/tileM);tx<=Math.floor(x1/tileM);tx++){
   const key=`${tx}:${ty}`;
   (tiles[key]||(tiles[key]=[])).push(d.id);
  }
 }
 return {tile_m:tileM,tiles};
}

/* ---- transfer ------------------------------------------------------------ */

function toBase64(bytes){
 let text='';
 for(let i=0;i<bytes.length;i+=0x8000)text+=String.fromCharCode.apply(null,bytes.subarray(i,i+0x8000));
 return btoa(text);
}
function fromBase64(text){
 const raw=atob(text),out=new Uint8Array(raw.length);
 for(let i=0;i<raw.length;i++)out[i]=raw.charCodeAt(i);
 return out;
}
export {toBase64,fromBase64};

/**
 * The body POST /api/cities and POST /api/cities/{id} take: the header, the terrain and
 * the chunks named in `districts` (all of them when omitted), each gzipped and base64.
 */
export async function packForSave(doc,{districts=null}={}){
 const {height,water,base}=doc.terrainFiles;
 const chunks={};
 for(const [id,raw] of doc.chunks)if(!districts||districts.includes(id))chunks[id]=toBase64(await gzip(raw));
 const terrain={height:toBase64(await gzip(height)),water};
 // The ground under the author's terrain edits: its heights a file of their own, its
 // water inside water.json.
 if(base&&doc.header.terrain.base){
  terrain.water={...water,base:base.water};
  terrain.base=toBase64(await gzip(base.height));
 }
 return {document:doc.header,terrain,chunks,names:namesForSave(doc)};
}
