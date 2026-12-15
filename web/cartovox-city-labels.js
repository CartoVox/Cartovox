/* SPDX-License-Identifier: MIT
 * CartoVox city labels (Delta V15): names for streets, districts, quarters, landmarks,
 * gates and water, placed so that no name sits on another.
 *
 * Placement is done once per tile zoom for the whole city, in a fixed order of
 * importance (water, districts, high roads, main streets, landmarks, gates, the rest),
 * with collision boxes turned to each label's angle. Every tile then draws the labels
 * that touch it, so a name that crosses a tile edge is drawn whole on both sides and the
 * same name never moves between tiles, workers or an export.
 *
 * Text is measured with a fixed table of advances (in ems), the same in Node, every
 * worker and every sink; the canvas sink squeezes a label into its measured width if a
 * font runs wider, so the collision box always holds the text.
 *
 * Names come from the document's names.json (keyed by feature id; workstream E fills it
 * in the culture's tongue). Until a feature has a name there, a placeholder is made from
 * its id, deterministic and in plain English.
 */
import {styleFor,hashString,faceStack,roleCapMm} from './cartovox-city-art-styles.js';
import {featureId,decodeChunk} from './cartovox-city-doc.js';
import {indexChunk} from './cartovox-city-index.js';
import {fieldFromDocument} from './cartovox-city-terrain.js';
import {wallLines,inferGates} from './cartovox-city-art-works.js';
import {pointInRing,distanceToRing,ringArea,fieldRoads} from './cartovox-city-art-vegetation.js';
import {mineWorkings} from './cartovox-city-upland.js';
import {fairOf} from './cartovox-city-art-ground.js';

/* ---- measuring -------------------------------------------------------------- */

const NARROW=new Set([..."il.,:;!|'’`ıìíîïĺļľł"]),SEMI=new Set([..."ftrjI()[]-“”\"/"]),WIDE=new Set([..."mwMW@"]);
/** A text's advance in ems. */
export function measureEm(text,{caps=false,tracking=0,italic=false}={}){
 let em=0;
 for(const ch of text){
  if(ch===' ')em+=.27;
  else if(NARROW.has(ch))em+=.28;
  else if(SEMI.has(ch))em+=.37;
  else if(WIDE.has(ch))em+=.86;
  else if(/[0-9]/.test(ch))em+=.56;
  else if(ch!==ch.toLowerCase()||caps)em+=.7;
  else em+=.53;
 }
 const n=[...text].length;
 return em*(italic?.96:1)+tracking*Math.max(0,n-1);
}

/* ---- placeholder names ------------------------------------------------------ */

const STEMS=['Mill','Bell','Tanner','Cooper','Chandler','Silver','Fish','Wool','Salt','Rope','Candle','Hay','Corn','Mint','Glover','Weaver','Baker','Smith','Thatcher','Mason','Fuller','Dyer','Barrow','Cross','Well','Ash','Elm','Oak','Willow','Thorn','Lantern','Anchor','Crown','Swan','Heron','Raven','Lark','Fox','Hart','Stag','Garlick','Cheap','Pudding','Honey','Pepper','Spice','Copper','Iron','Tin','Lead','Amber','Flint','Chalk','Clay','Brook','Marsh','Moor','Gallows','Abbey','Priory','Chapel','Friars','Cloth','Leather','Horse','Cow','Sheep','Goose','Duck','Stone','Mercer','Vintner','Tallow','Saddler','Cutler','Tile','Brick','Sand','Gravel','Harbour','Pier','Ferry','Sluice','Lock','Weir','Water','Pump','Fountain','Long','Broad','Narrow','Crooked','Steep','High','Low','North','South','East','West','Old','New'];
const SAINTS=['Aldric','Brede','Cuthwin','Dunstan','Edda','Fenna','Gareth','Hild','Ivo','Jorin','Kenna','Leofric','Maud','Nyle','Osric','Petra','Quen','Rowan','Sabine','Tamsin','Ulric','Vala','Wynn','Yseult'];
const SUFFIX={royal:['Way','Road','Gate'],main:['Street','Street','Road'],town:['Street','Row','Hill'],local:['Lane','Lane','Alley','Close','Yard','Walk'],trail:['Track','Path']};

/* A quarter's placeholder: a stem and a word for its kind ("Bell Market", "Ash Hill"). */
const QUARTER_WORD={market:'Market',temple:'Close',docks:'Docks',gentry:'Hill',manor:'Park',craft:'Quarter',townhouse:'Row',slum:'Rookery',toft:'Tofts',industry:'Works',university:'College',civic:'Court',barracks:'Barracks',warehouse:'Wharf',park:'Park',cemetery:'Acre',green:'Green',garden:'Gardens',
 tannery:'Tanyards',smithy:'Forge',shambles:'Shambles',guild:'Hall'};
/* A district's word by its type: "Bell Hill" for gentry, "Salt Wharf" by the water. */
const DISTRICT_WORDS={'old-town':['Cross','Market','Old Town','Minster'],market:['Market','Cross'],residential:['Ward','Side','End','Quarter','Row'],
 town:['Ward','Quarter'],docks:['Docks','Quay','Strand'],warehouse:['Wharf','Stores'],industry:['Works','Foundry','Yards'],slums:['Rookery','Bottoms','Warren'],craft:['Row','Yards','Quarter'],
 wealthy:['Hill','Heights','Park','Mount'],temple:['Close','Minster'],civic:['Court','Hall'],university:['College','Schools'],park:['Park','Gardens'],
 square:['Square','Place','Cross'],green:['Green'],churchyard:['Churchyard'],
 cemetery:['Acre','Rest'],farm:['Fields','Grange'],suburb:['End','Green','Fields','Village'],barracks:['Barracks','Garrison']};
const pick=(list,h)=>list[h%list.length];
/* A salt flat's stems: its whiteness, its salt and its lie, never a harbour's or a mill's. */
const SALT_STEMS=['Salt','White','Bitter','Dry','Long','Broad','Chalk','Sand','Old','Crooked','Low','Great'];
export function placeholderName(kind,id,cls=''){
 const h=hashString(id);
 switch(kind){
  case 'street':return `${pick(STEMS,h)} ${pick(SUFFIX[cls]||SUFFIX.local,h>>>8)}`;
  case 'church':return `St ${pick(SAINTS,h)}’s`;
  case 'abbey':return `St ${pick(SAINTS,h)}’s Abbey`;
  case 'gate':return `${pick(STEMS,h)} Gate`;
  case 'water':
   if(cls==='river')return `River ${pick(SAINTS,h)}`;
   if(cls==='sea')return `${pick(STEMS,h)} Bay`;
   if(cls==='pond')return `${pick(STEMS,h)} Pond`;
   if(cls==='salt')return h%3===0?'The Salt Pan':`${pick(SALT_STEMS,h)} Flats`;
   return h%4===0?'The Mere':`${pick(STEMS,h)} Mere`;
  case 'quarter':return `${pick(STEMS,h)} ${QUARTER_WORD[cls]||'Quarter'}`;
  case 'district':{
   const word=pick(DISTRICT_WORDS[cls]||[QUARTER_WORD[cls]||'Ward'],h>>>9);
   return word==='Old Town'?word:`${pick(STEMS,h)} ${word}`;
  }
  default:return pick(STEMS,h);
 }
}

/* Stems that belong by the water: a harbour's by the sea or a lake, a crossing's or a
   mill race's by any water. "Steep" only on a slope, and a street called a Hill climbs
   one. Before, a level waterfront street was "Hay Hill" and a lane a kilometre inland
   "Harbour Yard", and one placeholder stood on two streets of a city ("Stone Hill"
   twice). */
const SEA_STEMS=new Set(['Harbour','Pier','Anchor']),WATER_STEMS=new Set(['Ferry','Sluice','Lock','Weir']);
const SLOPE_STEMS=new Set(['Steep']);
/* A street along the water most of its length is a quay or a wharf. */
const WATERSIDE_SUFFIX=['Quay','Wharf'];
/* Rise over run, along a street, from which it is named as climbing a hill. */
const HILL_GRADE=.05;
/* How near water a street passes to be named for it, and how near it runs to be named a
   quay, metres. */
const WATER_NEAR_M=30,WATER_ALONG_M=16;

/* What a street's ground is: its mean grade, the water it passes (sea or lake, any) and
   whether it runs along the water most of its length. */
function streetSetting(points,field){
 if(!field)return {hilly:false,sea:false,water:false,along:false};
 const samples=[];
 for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/12));
  for(let j=k===1?0:1;j<=n;j++)samples.push([a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n]);
 }
 let rise=0,run=0,sea=false,water=false,alongCount=0;
 for(let k=0;k<samples.length;k++){
  const p=samples[k];
  if(k){const q=samples[k-1];run+=Math.hypot(p[0]-q[0],p[1]-q[1]);rise+=Math.abs(field.heightAt(p)-field.heightAt(q));}
  let near=false;
  for(const r of [WATER_ALONG_M,WATER_NEAR_M])for(let d=0;d<8;d++){
   const body=field.waterAt([p[0]+Math.cos(d*Math.PI/4)*r,p[1]+Math.sin(d*Math.PI/4)*r]);
   if(!body)continue;
   water=true;
   if(body.kind==='sea'||body.kind==='lake'||body.kind==='coast')sea=true;
   if(r===WATER_ALONG_M)near=true;
  }
  if(near)alongCount++;
 }
 return {hilly:run>0&&rise/run>=HILL_GRADE,sea,water,along:samples.length>0&&alongCount/samples.length>=.6};
}

/* Words a city puts before a name it has used already ("Little Bell Lane"). */
const SECOND_WORDS=['Little','Back','Great','Upper','Lower','Middle'];
/* A street's placeholder fitted to its ground (streetSetting): `h` its hash; from the
   `second` try on, with a word before it, as a large city names its second Bell Lane. */
function fittedStreetName(h,cls,setting,second=false){
 const stems=STEMS.filter(stem=>(!SEA_STEMS.has(stem)||setting.sea)&&(!WATER_STEMS.has(stem)||setting.water)&&(!SLOPE_STEMS.has(stem)||setting.hilly));
 const base=SUFFIX[cls]||SUFFIX.local;
 const suffixes=setting.along&&(cls==='town'||cls==='local')?WATERSIDE_SUFFIX:setting.hilly?base:base.filter(word=>word!=='Hill');
 const name=`${pick(stems,h)} ${pick(suffixes.length?suffixes:SUFFIX.local,h>>>8)}`;
 return second?`${pick(SECOND_WORDS,h>>>16)} ${name}`:name;
}

/**
 * Every street's placeholder in the city, none repeated: {first piece's id: name}, for
 * the chains streetChains makes in every chunk. Fitted to each street's ground (no Hill
 * on the level, no Harbour away from the sea), the high roads and the longest streets
 * choosing first; a name names.json gives a street is kept and no placeholder takes it.
 * Cached on the document's label cache, so the labels and the street directory agree.
 */
export function streetPlaceholders(doc){
 const art=doc.labelCache||(doc.labelCache={});
 if(art.streetNames)return art.streetNames;
 const names=doc.names||{},chains=[];
 for(const view of doc.chunks.values()){
  const k='c:'+view.chunk.district;
  if(!art[k])art[k]=streetChains(view);
  chains.push(...art[k]);
 }
 const rank=['royal','main','town','local','alley','trail'];
 const length=c=>{let l=0;for(let k=1;k<c.points.length;k++)l+=Math.hypot(c.points[k][0]-c.points[k-1][0],c.points[k][1]-c.points[k-1][1]);return l;};
 const order=chains.map(c=>({c,len:length(c),r:rank.indexOf(c.cls)})).sort((a,b)=>(a.r<0?9:a.r)-(b.r<0?9:b.r)||b.len-a.len||(a.c.ids[0]<b.c.ids[0]?-1:1));
 const used=new Set(),out={};
 const given=c=>c.ids.map(id=>names[id]).find(n=>typeof n==='string'&&n.trim())?.trim().slice(0,80);
 for(const c of chains){const n=given(c);if(n)used.add(n.toLowerCase());}
 for(const {c} of order){
  if(out[c.ids[0]]!==undefined||given(c))continue;
  const setting=streetSetting(c.points,doc.field);
  let n=fittedStreetName(hashString(c.ids[0]),c.cls,setting);
  for(let k=1;used.has(n.toLowerCase())&&k<80;k++)n=fittedStreetName(hashString(`${c.ids[0]}#${k}`),c.cls,setting,k>=12);
  used.add(n.toLowerCase());
  out[c.ids[0]]=n;
 }
 return art.streetNames=out;
}

/* Still water smaller than this (two hectares) is a pond, named as one. */
const POND_M2=20000;
/** The class a water body is named by: its kind, but a small lake is a pond. */
export function waterClass(body){
 if(body?.kind!=='lake'||!Array.isArray(body.polygon))return body?.kind||'lake';
 let area=0;
 const ring=body.polygon;
 for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];area+=a[0]*b[1]-b[0]*a[1];}
 return Math.abs(area)/2<POND_M2?'pond':'lake';
}

/* District stems and words that belong to their ground, as the streets' do (streetSetting):
   a Marsh on wet low ground, a Brook, Willow, Heron or Duck by water, a Harbour, Pier or
   Anchor by the sea or a lake; a Hill, Heights or Mount on a slope or high ground, Bottoms
   low down; a Strand, Quay, Wharf or Docks by the water. Before, a hill town had a Marsh
   Green on its hillside. */
const WET_LOW_STEMS=new Set(['Marsh']),WATERSIDE_STEMS=new Set(['Brook','Willow','Heron','Duck','Water']);
const HILL_WORDS=new Set(['Hill','Heights','Mount']),LOW_WORDS=new Set(['Bottoms']),WATER_WORDS=new Set(['Strand','Quay','Wharf','Docks']);
/* How near (metres) the water a district's ground or edge comes to be by it. */
const DISTRICT_WATER_M=40;

/* Points over a district's ground: a lattice inside its outline, and its edge. */
function districtSamples(ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 const step=Math.max(10,Math.sqrt((x1-x0)*(y1-y0)/48)),inner=[],edge=[];
 for(let y=y0+step/2;y<y1;y+=step)for(let x=x0+step/2;x<x1;x+=step){
  let inside=false;
  for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;}
  if(inside)inner.push([x,y]);
 }
 for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length],n=Math.max(1,Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/(step*.75)));
  for(let j=0;j<n;j++)edge.push([a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n]);
 }
 return {inner:inner.length?inner:[[(x0+x1)/2,(y0+y1)/2]],edge};
}

/* Each district's ground: {height (mean, metres), slope (mean grade), water, sea}, and the
   city's range of heights over them, from which a district is low or high ground. */
function districtSettings(list,field){
 const out=new Map();
 if(!field)return out;
 for(const d of list){
  const ring=Array.isArray(d.boundary)&&d.boundary.length>=3?d.boundary:null;
  if(!ring)continue;
  const {inner,edge}=districtSamples(ring);
  let h=0,slope=0,water=false,sea=false;
  for(const p of inner){h+=field.heightAt(p);slope+=field.slopeAt(p);}
  for(const p of [...inner,...edge]){
   if(sea)break;
   for(let k=0;k<8;k++){
    const body=field.waterAt([p[0]+Math.cos(k*Math.PI/4)*DISTRICT_WATER_M,p[1]+Math.sin(k*Math.PI/4)*DISTRICT_WATER_M])||field.waterAt(p);
    if(!body)continue;
    water=true;
    if(body.kind==='sea'||body.kind==='lake')sea=true;
   }
  }
  out.set(d.id,{height:h/inner.length,slope:slope/inner.length,water,sea});
 }
 const heights=[...out.values()].map(v=>v.height),lo=Math.min(...heights),range=Math.max(...heights)-lo;
 for(const v of out.values()){
  v.low=v.height-lo<=Math.max(4,.3*range);
  // A slope a street would be named a Hill for, or the city's high ground over real relief.
  v.hilly=v.slope>=HILL_GRADE||range>=15&&v.height-lo>=.6*range;
 }
 return out;
}

/* Whether a district placeholder's stem and word suit its ground (districtSettings). */
function fitsGround(name,setting){
 const [stem,...rest]=name.split(' '),word=rest.join(' ');
 if(SEA_STEMS.has(stem)&&!setting.sea||WATER_STEMS.has(stem)&&!setting.water||SLOPE_STEMS.has(stem)&&!setting.hilly)return false;
 if(WET_LOW_STEMS.has(stem)&&!(setting.water&&setting.low)||WATERSIDE_STEMS.has(stem)&&!setting.water)return false;
 return !(HILL_WORDS.has(word)&&!setting.hilly||LOW_WORDS.has(word)&&!setting.low||WATER_WORDS.has(word)&&!setting.water);
}
/* A district's placeholder fitted to its ground: its own draw when that suits the ground,
   else the next draw that does (as placeholderName without the ground). */
function fittedDistrictName(id,cls,setting){
 let n=placeholderName('district',id,cls);
 if(!setting)return n;
 for(let k=1;!fitsGround(n,setting)&&k<40;k++)n=placeholderName('district',`${id}~${k}`,cls);
 return fitsGround(n,setting)?n:`${pick(STEMS.filter(stem=>fitsGround(`${stem} Ward`,setting)),hashString(id))} Ward`;
}

/* District words that name the one thing of their kind a city has: a city of 25,000 had
   five quarters of its old town called a Minster (Gallows, Cheap, Mint, Barrow and Stone
   Minster). One placeholder may end in each. */
const ONCE_WORDS=['Minster'];
/* A district name's stem ("Fuller" of Fuller Side), and how many draws a placeholder has
   to find one no other quarter has before it takes a stem again. */
const stemOf=name=>name==='Old Town'?name:name.split(' ')[0].toLowerCase();
const STEM_TRIES=20;

/**
 * Every district's name, none repeated within the city: the name names.json gives it
 * (or the plan's own), else a placeholder; a name another district already has (the
 * larger districts choose first), or a second Minster, is replaced by another
 * placeholder, as is, while another can be found, one whose stem a quarter has. With the
 * city's ground (`field`), each placeholder fits its district's (districtSettings).
 * {districtId: name}.
 */
export function districtNames(header,names={},field=null){
 const list=header.plan.districts.filter(d=>d.type&&d.type!=='network'&&d.type!=='town');
 const ground=districtSettings(list,field);
 const area=d=>Number.isFinite(d.area_m2)?d.area_m2:(d.bbox[2]-d.bbox[0])*(d.bbox[3]-d.bbox[1]);
 list.sort((a,b)=>area(b)-area(a)||(a.id<b.id?-1:1));
 const used=new Set(),once=new Set(),stems=new Set(),out={};
 // A castle planned on its own is labelled with its own name, not a ward's.
 const given=d=>{const n=names[d.id]??d.name??(d.type==='castle'?header.name:null);return typeof n==='string'&&n.trim()?n.trim().slice(0,80):null;};
 // Names the author or the world gave are kept first; placeholders fit round them.
 const takeOnce=n=>{for(const word of ONCE_WORDS)if(n.endsWith(' '+word))once.add(word);};
 for(const d of list){const n=given(d);if(n&&!used.has(n.toLowerCase())){used.add(n.toLowerCase());out[d.id]=n;takeOnce(n);if(!d.place)stems.add(stemOf(n));}}
 for(const d of list){
  if(out[d.id])continue;
  // A churchyard is a cemetery named for its church's yard.
  const cls=d.place==='churchyard'?'churchyard':d.type;
  const setting=ground.get(d.id)||null;
  let n=fittedDistrictName(d.id,cls,setting);
  // Nor, while another can be found, a stem a quarter already has: a hill capital had a
  // Fuller Side and a Fuller Ward. (The open places between the roads carry no label.)
  const taken=(name,k)=>used.has(name.toLowerCase())||ONCE_WORDS.some(word=>name.endsWith(' '+word)&&once.has(word))
   ||!d.place&&k<STEM_TRIES&&stems.has(stemOf(name));
  for(let k=1;taken(n,k)&&k<60;k++)n=fittedDistrictName(`${d.id}#${k}`,cls,setting);
  used.add(n.toLowerCase());out[d.id]=n;takeOnce(n);
  if(!d.place)stems.add(stemOf(n));
 }
 return out;
}

/* ---- street chains ---------------------------------------------------------- */

/**
 * Street pieces joined into longer lines: at each node a street carries on along the
 * piece of its own class that turns least, if it turns less than 35°. Frame metres.
 * Returns [{points, cls, ids, width}] (ids: the feature ids of its pieces, first first;
 * width the first piece's, metres).
 */
export function streetChains(view){
 const chunk=view.chunk,t=chunk.streets,[ox,oy]=chunk.origin,classes=chunk.enums['streets.class'],roles=chunk.enums['streets.role'];
 const key=(x,y)=>`${Math.round(x*2)}|${Math.round(y*2)}`;
 const ends=new Map(),pieces=[];
 for(let i=0;i<t.count;i++){
  const role=roles[t.role[i]];
  if(role==='bridge'||role==='approach'||t.offsets[i+1]-t.offsets[i]<2)continue;
  const pts=[];
  for(let v=t.offsets[i];v<t.offsets[i+1];v++)pts.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
  const piece={i,pts,cls:classes[t.class[i]],used:false};
  pieces.push(piece);
  for(const p of [pts[0],pts.at(-1)]){const k=key(p[0],p[1]);(ends.get(k)||ends.set(k,[]).get(k)).push(piece);}
 }
 const chains=[];
 const extend=(chain,forward)=>{
  for(;;){
   const pts=chain.points,tip=forward?pts.at(-1):pts[0],prev=forward?pts.at(-2):pts[1];
   const dir=Math.atan2(tip[1]-prev[1],tip[0]-prev[0]);
   let best=null,turn=.61;
   for(const p of ends.get(key(tip[0],tip[1]))||[]){
    if(p.used||p.cls!==chain.cls)continue;
    const startHere=Math.hypot(p.pts[0][0]-tip[0],p.pts[0][1]-tip[1])<1;
    const seq=startHere?p.pts:[...p.pts].reverse();
    const a=Math.atan2(seq[1][1]-seq[0][1],seq[1][0]-seq[0][0]);
    const d=Math.abs(((a-dir+3*Math.PI)%(2*Math.PI))-Math.PI);
    if(d<turn){turn=d;best={p,seq};}
   }
   if(!best)return;
   best.p.used=true;chain.ids.push(best.p.i);
   if(forward)chain.points.push(...best.seq.slice(1));
   else chain.points.unshift(...best.seq.slice(1).reverse());
  }
 };
 for(const piece of pieces){
  if(piece.used)continue;
  piece.used=true;
  const chain={points:[...piece.pts],cls:piece.cls,ids:[piece.i],width:t.width[piece.i]};
  extend(chain,true);extend(chain,false);
  chain.ids=chain.ids.map(i=>featureId(chunk.district,'streets',t.serial[i]));
  chains.push(chain);
 }
 return chains;
}

/* ---- collision -------------------------------------------------------------- */

/** The four corners of a label's box, turned to its angle. */
export function labelCorners(x,y,w,h,angle){
 const c=Math.cos(angle),s=Math.sin(angle),hw=w/2,hh=h/2;
 return [[-hw,-hh],[hw,-hh],[hw,hh],[-hw,hh]].map(([a,b])=>[x+a*c-b*s,y+a*s+b*c]);
}
/** Separating-axis test for two convex quadrilaterals. */
export function boxesOverlap(p,q){
 for(const poly of [p,q])for(let i=0;i<4;i++){
  const a=poly[i],b=poly[(i+1)%4],nx=a[1]-b[1],ny=b[0]-a[0];
  let pMin=Infinity,pMax=-Infinity,qMin=Infinity,qMax=-Infinity;
  for(const v of p){const d=v[0]*nx+v[1]*ny;if(d<pMin)pMin=d;if(d>pMax)pMax=d;}
  for(const v of q){const d=v[0]*nx+v[1]*ny;if(d<qMin)qMin=d;if(d>qMax)qMax=d;}
  if(pMax<qMin||qMax<pMin)return false;
 }
 return true;
}

class Collider{
 constructor(cell){this.cell=cell;this.grid=new Map();}
 _cells(corners,visit){
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of corners){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
  for(let j=Math.floor(y0/this.cell);j<=Math.floor(y1/this.cell);j++)for(let i=Math.floor(x0/this.cell);i<=Math.floor(x1/this.cell);i++)if(visit(`${i}|${j}`)===false)return false;
  return true;
 }
 free(corners){return this._cells(corners,k=>!(this.grid.get(k)||[]).some(other=>boxesOverlap(other,corners)));}
 add(corners){this._cells(corners,k=>{(this.grid.get(k)||this.grid.set(k,[]).get(k)).push(corners);});}
}

/* ---- placement -------------------------------------------------------------- */

const upright=a=>{let r=((a+Math.PI)%(2*Math.PI)+2*Math.PI)%(2*Math.PI)-Math.PI;if(r>Math.PI/2)r-=Math.PI;if(r<-Math.PI/2)r+=Math.PI;return r;};
const readingLeft=a=>{let r=((a+Math.PI)%(2*Math.PI)+2*Math.PI)%(2*Math.PI)-Math.PI;return r>Math.PI/2||r<-Math.PI/2;};

/** Cumulative length of a polyline, in the same units as its points. */
export function pathLength(points){
 const cum=[0];
 for(let k=1;k<points.length;k++)cum.push(cum[k-1]+Math.hypot(points[k][0]-points[k-1][0],points[k][1]-points[k-1][1]));
 return cum;
}
function pointOnPath(points,cum,s){
 const total=cum[cum.length-1]||0,u=Math.max(0,Math.min(total,s));
 let k=1;while(k<cum.length-1&&cum[k]<u)k++;
 const span=(cum[k]-cum[k-1])||1,t=(u-cum[k-1])/span,a=points[k-1],b=points[k];
 return {x:a[0]+(b[0]-a[0])*t,y:a[1]+(b[1]-a[1])*t,angle:Math.atan2(b[1]-a[1],b[0]-a[0])};
}
/** A path oriented so its middle reads left to right, and where that middle sits (0–1). */
export function curveGuide(points,along=0.5){
 if(!points||points.length<2)return null;
 const cum=pathLength(points),total=cum[cum.length-1]||0;
 if(!(total>0))return null;
 const at=Math.max(0,Math.min(1,along))*total;
 if(!readingLeft(pointOnPath(points,cum,at).angle))return {points,offset:Math.max(0,Math.min(1,along))};
 return {points:points.slice().reverse(),offset:1-Math.max(0,Math.min(1,along))};
}
/**
 * One glyph per character along `points`, centred at fraction `along`.
 * Letters stay upright: a run whose middle points left is read the other way.
 */
export function glyphsAlong(text,points,{size=1,tracking=0,italic=false,caps=false,along=0.5}={}){
 const chars=[...String(text||'')];
 if(!chars.length||!points||points.length<2||!(size>0))return [];
 const cum=pathLength(points),total=cum[cum.length-1]||0;
 if(!(total>0))return [];
 const advances=chars.map(ch=>Math.max(.2,measureEm(ch,{caps,italic}))*size);
 const gap=(tracking||0)*size;
 const width=advances.reduce((sum,w)=>sum+w,0)+gap*Math.max(0,chars.length-1);
 let start=along*total-width/2;
 if(start<0)start=0;
 if(start+width>total)start=Math.max(0,total-width);
 // A path that runs right to left would letter backwards and upside down. Walk back
 // along it and turn each letter round, so the first character stays on the left.
 const reverse=readingLeft(pointOnPath(points,cum,start+width/2).angle);
 const glyphs=[];
 let cursor=reverse?start+width:start;
 for(let i=0;i<chars.length;i++){
  const w=advances[i],at=reverse?cursor-w/2:cursor+w/2;
  const p=pointOnPath(points,cum,Math.max(0,Math.min(total,at)));
  glyphs.push({ch:chars[i],x:p.x,y:p.y,angle:upright(p.angle+(reverse?Math.PI:0))});
  cursor+=reverse?-(w+gap):(w+gap);
 }
 return glyphs;
}
/** The same 8-hex anchor a building edit uses (cartovox-city-uses.js), for a label's place. */
export function labelAnchor(at){
 let h=0x811c9dc5;
 for(const coord of at){
  h=Math.imul(h^Math.round(coord/2),0x01000193);
  h^=h>>>15;
  h=Math.imul(h,0x2c1b3c6d);
  h^=h>>>12;
 }
 return (h>>>0).toString(16).padStart(8,'0');
}
/** The label whose corners hold `point`, the topmost one first. */
export function labelAtPoint(labels,point){
 if(!Array.isArray(labels)||!Array.isArray(point))return null;
 for(let i=labels.length-1;i>=0;i--){
  const corners=labels[i]?.corners;
  if(!corners||corners.length<4)continue;
  let sign=0,inside=true;
  for(let k=0;k<corners.length;k++){
   const a=corners[k],b=corners[(k+1)%corners.length];
   const cross=(b[0]-a[0])*(point[1]-a[1])-(b[1]-a[1])*(point[0]-a[0]);
   if(cross===0)continue;
   const s=cross>0?1:-1;
   if(!sign)sign=s;else if(s!==sign){inside=false;break;}
  }
  if(inside)return labels[i];
 }
 return null;
}

/* Places along a line where a label of length `need` lies straight enough. */
function lineSpots(points,need,bend,spacing){
 const cum=[0];
 for(let k=1;k<points.length;k++)cum.push(cum[k-1]+Math.hypot(points[k][0]-points[k-1][0],points[k][1]-points[k-1][1]));
 const total=cum.at(-1),spots=[];
 if(total<need*1.05)return spots;
 const at=s=>{
  let k=1;while(k<cum.length-1&&cum[k]<s)k++;
  const t=(s-cum[k-1])/((cum[k]-cum[k-1])||1),a=points[k-1],b=points[k];
  return [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 };
 const count=Math.max(1,Math.floor(total/spacing)),tries=[];
 for(let c=0;c<count;c++){
  const centre=total*(c+.5)/count;
  for(const shift of [0,-.2,.2,-.35,.35])tries.push({c,s:centre+shift*Math.min(spacing,total)});
 }
 const taken=new Set();
 for(const {c,s} of tries){
  if(taken.has(c)||s-need/2<0||s+need/2>total)continue;
  const a=at(s-need/2),b=at(s+need/2),mid=at(s);
  // Straight enough: the line's middle stays near the chord.
  const chordMid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  let worst=Math.hypot(mid[0]-chordMid[0],mid[1]-chordMid[1]);
  for(const q of [.25,.75]){const p=at(s-need/2+need*q),r=[a[0]+(b[0]-a[0])*q,a[1]+(b[1]-a[1])*q];worst=Math.max(worst,Math.hypot(p[0]-r[0],p[1]-r[1]));}
  if(worst>bend)continue;
  taken.add(c);
  spots.push({x:mid[0],y:mid[1],angle:upright(Math.atan2(b[1]-a[1],b[0]-a[0])),along:s/total});
 }
 return spots;
}

/* The point inside a polygon farthest from its edge, on a coarse grid; with `all`, every
   point of the grid inside it too, deepest first ({at, depth}). */
function innerPoint(ring,clip,all=null){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 if(clip){x0=Math.max(x0,clip[0]);y0=Math.max(y0,clip[1]);x1=Math.min(x1,clip[2]);y1=Math.min(y1,clip[3]);}
 let best=null,depth=-1;
 for(let j=0;j<=14;j++)for(let i=0;i<=14;i++){
  const x=x0+(x1-x0)*i/14,y=y0+(y1-y0)*j/14;
  if(!pointInRing(x,y,ring))continue;
  const d=distanceToRing(x,y,ring);
  if(all)all.push({at:[x,y],depth:d});
  if(d>depth){depth=d;best=[x,y];}
 }
 if(all)all.sort((a,b)=>b.depth-a.depth);
 return best?{at:best,depth}:null;
}

/* The direction a polygon is longest in (its principal axis). */
function principalAngle(ring){
 let mx=0,my=0;for(const p of ring){mx+=p[0];my+=p[1];}
 mx/=ring.length;my/=ring.length;
 let xx=0,yy=0,xy=0;for(const p of ring){const dx=p[0]-mx,dy=p[1]-my;xx+=dx*dx;yy+=dy*dy;xy+=dx*dy;}
 return .5*Math.atan2(2*xy,xx-yy);
}

/* A long water polygon's course (a river drawn by its banks): the middle of its channel
   at stations along its principal axis, each station's channel the one nearest the last.
   Null when the polygon is not much longer than it is wide. */
function courseOf(ring,angle){
 const ux=Math.cos(angle),uy=Math.sin(angle),along=p=>p[0]*ux+p[1]*uy,across=p=>p[1]*ux-p[0]*uy;
 let lo=Infinity,hi=-Infinity;
 for(const p of ring){const d=along(p);if(d<lo)lo=d;if(d>hi)hi=d;}
 const stations=32,course=[];
 let last=null,widest=0;
 for(let k=0;k<=stations;k++){
  const s=lo+(hi-lo)*(.02+.96*k/stations),cuts=[];
  for(let i=0;i<ring.length;i++){
   const a=ring[i],b=ring[(i+1)%ring.length],da=along(a)-s,db=along(b)-s;
   if((da<0)===(db<0)||da===db)continue;
   const f=da/(da-db);
   cuts.push(across(a)+(across(b)-across(a))*f);
  }
  cuts.sort((x,y)=>x-y);
  let best=null;
  for(let i=0;i+1<cuts.length;i+=2){
   const mid=(cuts[i]+cuts[i+1])/2,width=cuts[i+1]-cuts[i];
   const score=last===null?-width:Math.abs(mid-last);
   if(!best||score<best.score)best={mid,width,score};
  }
  if(!best)continue;
  last=best.mid;widest=Math.max(widest,best.width);
  course.push([s*ux-best.mid*uy,s*uy+best.mid*ux]);
 }
 return course.length>=2&&hi-lo>widest*4?course:null;
}

/* Quarters: neighbouring blocks of one ward, clustered, in frame metres. A town planned
   whole is labelled by these, and city-names.js asks the world to name them. */
/* The trades' own grounds are its workshop quarter's, with its craft rows: the guild
   halls, smiths, shambles and tanyards beside them. Counted ward by ward, a town of 9,000
   had its workshops in four small pieces, none of them a quarter. */
const QUARTER_FAMILY={guild:'craft',smithy:'craft',shambles:'craft',tannery:'craft'};
export function quarters(view){
 const chunk=view.chunk,t=chunk.blocks,[ox,oy]=chunk.origin,wards=chunk.enums['blocks.ward'];
 const named=new Set(['market','temple','docks','gentry','manor','craft','slum','industry','university','civic','barracks','warehouse','park','cemetery','green']);
 // An abbey's precinct carries its abbey's own name, not a quarter's: joined to the
 // village's churchyard it was labelled "Mill Close" under "St Osric's Abbey".
 const abbey=chunk.enums['buildings.kind']?.indexOf('abbey')??-1,precincts=new Set();
 if(abbey>=0&&chunk.lots?.count)for(let k=0;k<chunk.buildings.count;k++){
  if(chunk.buildings.kind[k]!==abbey)continue;
  const lot=chunk.buildings.lot[k];
  if(lot<chunk.lots.count)precincts.add(chunk.lots.block[lot]);
 }
 const cells=new Map(),info=[];
 for(let i=0;i<t.count;i++){
  const ward=QUARTER_FAMILY[wards[t.ward[i]]]||wards[t.ward[i]];
  if(!named.has(ward)||precincts.has(i))continue;
  const ring=[];for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
  let x=0,y=0;for(const p of ring){x+=p[0];y+=p[1];}
  const c=[x/ring.length,y/ring.length],area=ringArea(ring),k=`${Math.floor(c[0]/150)}|${Math.floor(c[1]/150)}`;
  info.push({i,ward,c,area,parent:info.length});
  (cells.get(k)||cells.set(k,[]).get(k)).push(info.length-1);
 }
 const find=a=>{while(info[a].parent!==a){info[a].parent=info[info[a].parent].parent;a=info[a].parent;}return a;};
 info.forEach((b,a)=>{
  const gx=Math.floor(b.c[0]/150),gy=Math.floor(b.c[1]/150);
  for(let j=gy-1;j<=gy+1;j++)for(let i=gx-1;i<=gx+1;i++)for(const o of cells.get(`${i}|${j}`)||[]){
   const ob=info[o];
   if(o!==a&&ob.ward===b.ward&&Math.hypot(ob.c[0]-b.c[0],ob.c[1]-b.c[1])<170){const ra=find(a),rb=find(o);if(ra!==rb)info[rb].parent=ra;}
  }
 });
 const groups=new Map();
 for(const [a,b] of info.entries()){const r=find(a);(groups.get(r)||groups.set(r,[]).get(r)).push(b);}
 const out=[];
 for(const members of groups.values()){
  const area=members.reduce((s,m)=>s+m.area,0);
  if(area<12000||members.length<2)continue;
  const x=members.reduce((s,m)=>s+m.c[0]*m.area,0)/area,y=members.reduce((s,m)=>s+m.c[1]*m.area,0)/area;
  const first=members.reduce((a,b)=>a.i<b.i?a:b);
  out.push({ward:first.ward,at:[x,y],area,id:featureId(chunk.district,'blocks',t.serial[first.i])});
 }
 return out;
}

/**
 * Every label at metres-per-pixel `mpp` (a tile zoom's scale) for the whole document.
 * doc: {header, chunks: Map(id → indexed view), field, names?: {featureId: name}}.
 * Returns [{text, x, y, angle, size, width, family, weight, italic, tracking, fill, halo,
 * haloPx, kind, corners}] in frame metres, none overlapping another.
 *
 * options: avoid (furniture, [x0, y0, x1, y1] in frame metres, that no name sits under);
 * fixed (labels already standing, which nothing placed now may overlap) and only (a set of
 * labelKey()s: just these names are placed) re-place a few names around the others;
 * offWalls keeps every name but a gate's off the town walls, not only the streets';
 * textScale letters an export larger than the screen, every kind of name alike, so it
 * prints at a size in millimetres (city-export.js exportText).
 *
 * header.author.lettering ({face, halo, shadow, tracking}) letters every name. Absent,
 * the style's own face, halo and tracking stand, with no shadow. header.author.labels
 * edits one name by its anchor: text, sizeMm (cap height), face, along, hide.
 */
export function placeLabels(doc,mpp,styleId,{avoid=[],fixed=null,only=null,offWalls=false,textScale=1}={}){
 const style=styleFor(styleId),names=doc.names||{},header=doc.header;
 const scaled=textScale===1?style.type:Object.fromEntries(Object.entries(style.type).map(([kind,spec])=>
  [kind,spec&&typeof spec==='object'&&Number.isFinite(spec.size)?{...spec,size:spec.size*textScale,...(Number.isFinite(spec.haloPx)?{haloPx:spec.haloPx*textScale}:{})}:spec]));
 const lettering=header.author?.lettering;
 const type=!lettering||typeof lettering!=='object'?scaled:Object.fromEntries(Object.entries(scaled).map(([kind,spec])=>{
  if(!spec||typeof spec!=='object'||!Number.isFinite(spec.size))return [kind,kind==='family'&&lettering.face&&faceStack(lettering.face)?faceStack(lettering.face):spec];
  const copy={...spec};
  const face=lettering.face?faceStack(lettering.face):'';
  if(face)copy.family=face;
  if(lettering.halo===false){copy.halo=null;copy.haloPx=0;}
  if(lettering.shadow)copy.shadow='#5a4636';
  if(Number.isFinite(lettering.tracking))copy.tracking=(copy.tracking||0)+lettering.tracking;
  return [kind,copy];
 }));
 const lod=mpp>=3?'overview':mpp>=1?'blocks':mpp>=.3?'buildings':'full';
 const collider=new Collider(Math.max(40,260*mpp)),placed=[];
 // An export's furniture (its key, cartouche, scale bar, compass and numbered places, in
 // frame metres) is ground no name may sit under.
 for(const [x0,y0,x1,y1] of avoid)collider.add([[x0,y0],[x1,y0],[x1,y1],[x0,y1]]);
 for(const label of fixed||[])collider.add(label.corners);
 // Whether a name is one of those being placed, before any work is spent on it.
 const want=(kind,text,spec)=>!only||only.has(`${kind}|${spec.caps?text.toUpperCase():text}`);
 const [ex,ey,ew,eh]=header.frame.extent,frame=[ex,ey,ex+ew,ey+eh];
 const art=doc.labelCache||(doc.labelCache={});
 const make=(kind,text,spec,x,y,angle,scale=1)=>{
  const px=spec.size*scale,size=px*mpp,shown=spec.caps?text.toUpperCase():text;
  const width=measureEm(shown,{caps:spec.caps,tracking:spec.tracking,italic:spec.italic})*size;
  const pad=size*.28,corners=labelCorners(x,y,width+2*pad,size*1.25+pad,angle);
  return {text:shown,x,y,angle,size,width,family:spec.family||type.family,weight:spec.weight,italic:spec.italic,tracking:spec.tracking,fill:spec.fill,halo:spec.halo,haloPx:spec.haloPx,kind,corners};
 };
 const inFrame=corners=>corners.every(p=>p[0]>=frame[0]&&p[0]<=frame[2]&&p[1]>=frame[1]&&p[1]<=frame[3]);
 // A street's name is not written over a town wall: a ring street under its wall had its
 // name across the wall's line and towers. (Gates' names stand on their walls.)
 if(!art.walls){art.walls=wallLines(header);for(const w of art.walls)w.gateAt=inferGates(w,[...doc.chunks.values()]);}
 const walled=new Collider(Math.max(40,260*mpp));
 for(const wall of art.walls){
  const pts=wall.closed?[...wall.points,wall.points[0]]:wall.points,h=wall.width/2+1;
  for(let k=1;k<pts.length;k++){
   const a=pts[k-1],b=pts[k],L=Math.hypot(b[0]-a[0],b[1]-a[1]);
   if(L<1e-6)continue;
   const n=[-(b[1]-a[1])/L*h,(b[0]-a[0])/L*h];
   walled.add([[a[0]+n[0],a[1]+n[1]],[b[0]+n[0],b[1]+n[1]],[b[0]-n[0],b[1]-n[1]],[a[0]-n[0],a[1]-n[1]]]);
  }
 }
 // A landmark's marker is a symbol of its own: no name but its own is set over it,
 // and that name stands below the marker.
 const symbols=new Collider(Math.max(40,260*mpp));
 for(const mark of header.intent?.landmarks||[])if(Array.isArray(mark.point)){
  const r=Math.max(6,11*mpp),p=mark.point;
  symbols.add([[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]]);
 }
 // A square's marker likewise: only the square's own name may stand on it (a district's,
 // or the castle town's own name, sat across one).
 const squareMarks=[];
 for(const plaza of header.intent?.plazas||[]){
  const p=plaza.point||plaza.at;
  if(!Array.isArray(p))continue;
  const r=Math.max(6,11*mpp);
  squareMarks.push({id:plaza.id,corners:[[p[0]-r,p[1]-r],[p[0]+r,p[1]-r],[p[0]+r,p[1]+r],[p[0]-r,p[1]+r]]});
 }
 const claimed=new Set();
 const tryPlace=(label,own=null)=>{
  const claim=label.claim;
  const release=()=>{if(claim)claimed.delete(claim);return false;};
  if(only&&!only.has(labelKey(label)))return release();
  if(!inFrame(label.corners)||!collider.free(label.corners)||!symbols.free(label.corners))return release();
  if(squareMarks.some(mark=>mark.id!==own&&boxesOverlap(mark.corners,label.corners)))return release();
  // No name is written across a town wall, a gate's included: a gate's name moves off
  // the wall to the first side that is clear.
  if(!walled.free(label.corners))return release();
  delete label.claim;
  collider.add(label.corners);placed.push(label);return true;
 };
 const nameOf=(id,fallback)=>typeof names[id]==='string'&&names[id].trim()?names[id].trim().slice(0,80):fallback;
 const edits=header.author?.labels;
 const matchEdit=(kind,x,y)=>{
  if(!edits||typeof edits!=='object')return null;
  const near=(edit,id)=>edit&&!claimed.has(id)&&edit.kind===kind&&Array.isArray(edit.at)&&Math.hypot(edit.at[0]-x,edit.at[1]-y)<=80;
  const key=labelAnchor([x,y]),exact=edits[key];
  if(near(exact,key))return {key,edit:exact};
  // An edit whose anchor still sits on its saved place belongs to that place alone.
  // A neighbour within 80 m must not take it. After a replan the anchor stays and
  // `at` moves, so the nearest name of its kind may claim it.
  let best=null,bestD=80;
  for(const [id,edit] of Object.entries(edits)){
   if(!near(edit,id)||labelAnchor(edit.at)===id)continue;
   const d=Math.hypot(edit.at[0]-x,edit.at[1]-y);
   if(d<bestD){bestD=d;best={key:id,edit};}
  }
  return best;
 };
 let naming=null;
 const named=(id,place)=>{naming=id;try{return place();}finally{naming=null;}};
 const roleOf=(kind,spec)=>spec===type.arterial?'arterial':spec===type.water?'water':spec===type.district?'district':spec===type.landmark?'landmark':spec===type.street?'street':kind;
 const finish=(kind,text,spec,x,y,angle,scale=1,extra={})=>{
  const hit=matchEdit(kind,x,y),edit=hit?.edit;
  if(edit?.hide){claimed.add(hit.key);return null;}
  let shown=text,used=spec,sc=scale,along=extra.along,curve=!!extra.curve,px=x,py=y,pa=angle;
  if(edit){
   if(typeof edit.text==='string'&&edit.text.trim())shown=edit.text.trim().slice(0,80);
   if(edit.face){const stack=faceStack(edit.face);if(stack)used={...spec,family:stack};}
   if(Number.isFinite(edit.sizeMm)&&edit.sizeMm>0){
    const cap=roleCapMm(styleId,extra.role||roleOf(kind,spec));
    if(cap>0)sc=scale*(edit.sizeMm/cap);
   }
   if(Number.isFinite(edit.along)&&extra.path){along=Math.min(1,Math.max(0,edit.along));curve=true;}
  }
  if(extra.path&&curve&&Number.isFinite(along)){
   const cum=pathLength(extra.path);
   const p=pointOnPath(extra.path,cum,along*(cum[cum.length-1]||1));
   px=p.x;py=p.y;pa=upright(p.angle);
  }
  const label=make(kind,shown,used,px,py,pa,sc);
  if(used.shadow)label.shadow=used.shadow;
  if(extra.path){label.path=extra.path;label.along=Number.isFinite(along)?along:extra.along??.5;if(curve)label.curve=true;}
  label.anchor=hit?.key||labelAnchor([x,y]);
  label.role=extra.role||roleOf(kind,spec);
  // The id its name is kept under (names.json), so renaming the label renames the place.
  if(naming)label.feature=naming;
  if(hit){label.claim=hit.key;claimed.add(hit.key);}
  return label;
 };
 const placeAt=(kind,text,spec,x,y,angle=0,scale=1,own=null)=>{
  const label=finish(kind,text,spec,x,y,angle,scale,{role:roleOf(kind,spec)});
  return !!label&&tryPlace(label,own);
 };
 const layLine=(kind,text,spec,points,need,bend,spacing,scale,role,{tight=null}={})=>{
  const run=(b,space,curve)=>{
   let named=false;
   for(const spot of lineSpots(points,need,b,space)){
    const label=finish(kind,text,spec,spot.x,spot.y,spot.angle,scale,{path:points,along:spot.along,curve,role});
    if(label&&tryPlace(label))named=true;
   }
   return named;
  };
  if(run(bend,spacing,false))return;
  if(tight&&run(bend,tight,false))return;
  run(bend*2,tight||need*1.5,true);
 };

 // The author's landmarks and squares first: they are what the place is known by.
 if(lod!=='overview'){
  for(const mark of header.intent?.landmarks||[]){
   if(!Array.isArray(mark.point))continue;
   const text=nameOf(mark.id);
   if(!text)continue;
   const gap=(type.landmark.size*1.4+24)*mpp;
   named(mark.id,()=>{for(const dy of [gap,-gap])if(placeAt('landmark',text,type.landmark,mark.point[0],mark.point[1]+dy,0))break;});
  }
  for(const plaza of header.intent?.plazas||[]){
   if(!Array.isArray(plaza.point))continue;
   const text=nameOf(plaza.id);
   if(!text)continue;
   const size=Number(plaza.width)||Number(plaza.size)||60;
   named(plaza.id,()=>{for(const [dx,dy] of [[0,0],[0,size*.34],[0,-size*.34],[0,size*.72],[0,-size*.72],[0,size*1.4],[0,-size*1.4],[0,size*1.85],[0,-size*1.85],[size*1.5,0],[-size*1.5,0]]){
    if(placeAt('square',text,type.district,plaza.point[0]+dx,plaza.point[1]+dy,0,.82,plaza.id))break;
   }});
  }
 }

 // Water first: it is the widest and the least movable.
 // A salt flat is named as its water is.
 for(const body of [...doc.field.water,...(doc.field.salt||[])]){
  const text=nameOf(body.id,body.name||placeholderName('water',body.id,waterClass(body)));
  naming=null;
  if(!want('water',text,type.water))continue;
  naming=body.id;
  if(body.polygon){
   const inner=innerPoint(body.polygon,frame),angle=principalAngle(body.polygon);
   const label=make('water',text,type.water,inner?.at[0]??0,inner?.at[1]??0,upright(angle));
   if(inner){
    const big=inner.depth>120;
    // How far the water runs along its own length, for a long river or a canal.
    let lo=Infinity,hi=-Infinity;
    for(const p of body.polygon){const d=(p[0]-inner.at[0])*Math.cos(angle)+(p[1]-inner.at[1])*Math.sin(angle);if(d<lo)lo=d;if(d>hi)hi=d;}
    const within=make('water',text,type.water,inner.at[0],inner.at[1],big?0:upright(angle),big?1.35:1);
    const fits=big||within.width<inner.depth*2.6||(within.size<inner.depth*2.2&&within.width<(hi-lo)*.5);
    if(fits&&placeAt('water',text,type.water,inner.at[0],inner.at[1],big?0:upright(angle),big?1.35:1))continue;
    // A sea that runs off the sheet is deepest at the sheet's edge, where its name does not
    // fit: it had no name to read or to click. Its deepest ground a name's size inside the
    // sheet, tried only when the first place failed, so every name that stood stays.
    const mx=within.width/2+within.size,my=within.size*1.5;
    const inset=[frame[0]+mx,frame[1]+my,frame[2]-mx,frame[3]-my];
    const again=big&&inset[0]<inset[2]&&inset[1]<inset[3]?innerPoint(body.polygon,inset):null;
    if(again&&again.depth>120&&placeAt('water',text,type.water,again.at[0],again.at[1],0,1.35))continue;
   }
   if(body.kind==='river'||body.kind==='canal'){
    // Too narrow for its name between its banks (a whole town in view), or its widest
    // reach taken: the name runs along its course, as a river drawn by its centreline's
    // does. A river town seen whole in a laptop's window had no name on it at all.
    if(!art.courses)art.courses=new Map();
    if(!art.courses.has(body.id))art.courses.set(body.id,courseOf(body.polygon,angle));
    const course=art.courses.get(body.id);
    if(!course)continue;
    const need=label.width*1.1,bend=type.water.size*mpp*.8;
    layLine('water',text,type.water,course,need,bend,900*mpp,1,'water',{tight:need*1.5});
   }
  }else if(body.centreline){
   const em=measureEm(text,type.water)*type.water.size*mpp;
   layLine('water',text,type.water,body.centreline,em*1.1,type.water.size*mpp*.8,900*mpp,1,'water');
  }
 }

 naming=null;
 // A capital's citadel (cartovox-city-citadel.js): no name sits over the castle, and its
 // own name stands beside it, under its walls first, from the street plan's scale in.
 const citadel=header.plan?.citadel;
 const castle=Array.isArray(citadel?.footprint)&&citadel.footprint.length>=3?citadel.footprint:null;
 if(castle){
  collider.add(castle);
  const text=nameOf('citadel',citadel.name||'Castle');
  if(lod!=='overview'&&want('landmark',text,type.landmark)){
   let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
   for(const p of castle){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
   const probe=make('landmark',text,type.landmark,0,0,0,1.25),gap=probe.size*.9,cx=(x0+x1)/2,cy=(y0+y1)/2;
   named('citadel',()=>{for(const [x,y] of [[cx,y1+gap],[cx,y0-gap],[x1+gap+probe.width/2,cy],[x0-gap-probe.width/2,cy]])
    if(placeAt('landmark',text,type.landmark,x,y,0,1.25))break;});
  }
 }

 // Landmarks and gates, close up.
 if(lod==='buildings'||lod==='full'){
  for(const view of doc.chunks.values()){
   // Churches, a village's mill and its abbey (cartovox-city-fill.js).
   const chunk=view.chunk,t=chunk.buildings,kinds=chunk.enums['buildings.kind'],church=kinds.indexOf('church'),mill=kinds.indexOf('mill'),abbey=kinds.indexOf('abbey'),[ox,oy]=chunk.origin;
   if(church<0&&mill<0&&abbey<0)continue;
   for(let i=0;i<t.count;i++){
    if(t.kind[i]!==church&&t.kind[i]!==mill&&t.kind[i]!==abbey)continue;
    let x=0,y=0,y1=-Infinity;const a=t.offsets[i],b=t.offsets[i+1];
    for(let v=a;v<b;v++){x+=t.coords[2*v];y+=t.coords[2*v+1];y1=Math.max(y1,t.coords[2*v+1]);}
    const id=featureId(chunk.district,'buildings',t.serial[i]);
    const text=nameOf(id,t.kind[i]===mill?'Mill':placeholderName(t.kind[i]===abbey?'abbey':'church',id));
    const cx=x/(b-a)+ox,cy=y1+oy+type.landmark.size*mpp*1.1;
    named(id,()=>placeAt('landmark',text,type.landmark,cx,cy,0));
   }
  }
  // A mining town's workings and a salt town's pans by their names: Silver Adit, Smelter,
  // Salt House (cartovox-city-upland.js), each under what it names. The same workings the
  // ground draws (the view's cache, when it has one).
  const cache=doc.cache||art;
  if(cache.mines===undefined&&doc.field?.slopeAt){
   if(!cache.fieldRoads)cache.fieldRoads=fieldRoads(header,id=>doc.chunks?.get(id)?.chunk);
   cache.mines=mineWorkings(header,doc.field,header.plan?.footprint||[],cache.fieldRoads);
  }
  const fair=doc.field?.slopeAt?fairOf(header,doc.field,header.plan?.footprint||[],cache,doc.chunks):null;
  if(fair?.at)placeAt('landmark','Fair Field',type.landmark,cache.fair.at[0],cache.fair.at[1],0,.95);
  for(const w of cache.mines?.labels||[]){
   const id=`works:${w.kind}:${Math.round(w.at[0])}:${Math.round(w.at[1])}`;
   named(id,()=>placeAt('landmark',nameOf(id,w.text),type.landmark,w.at[0],w.at[1]+type.landmark.size*mpp*1.2,0,.85));
  }
  for(const wall of art.walls)wall.gateAt.forEach((g,k)=>{
   const id=`${wall.id}:gate:${k}`,gap=type.landmark.size*mpp*2.4;
   named(id,()=>{for(const [dx,dy] of [[0,-gap],[0,gap],[gap,0],[-gap,0],[0,-gap*1.8],[0,gap*1.8]]){
    if(placeAt('gate',nameOf(id,placeholderName('gate',id)),type.landmark,g[0]+dx,g[1]+dy,0))break;
   }});
  });
 }
 // Districts, or the quarters of a one-district town, while the view is wide.
 if(lod!=='full'){
  // An open place between the roads (a square, a churchyard, a green) is too small to
  // carry a district's name across the city.
  const districts=header.plan.districts.filter(d=>d.type&&d.type!=='town'&&d.type!=='network'&&!d.place);
  if(!art.districtNames)art.districtNames=districtNames(header,names,doc.field);
  const spots=districts.length?districts.filter(d=>want('district',art.districtNames[d.id],type.district)).map(d=>{
   const ring=d.boundary||d.polygon||header.intent?.districts?.find(x=>x.id===d.id)?.polygon;
   // The name moves off a landmark's marker or a wall to the deepest other ground of
   // its district when its first place is taken.
   const others=[];
   const inner=Array.isArray(ring)&&ring.length>=3?innerPoint(ring,null,others):null;
   const at=inner?inner.at:[(d.bbox[0]+d.bbox[2])/2,(d.bbox[1]+d.bbox[3])/2];
   return {id:d.id,text:art.districtNames[d.id],at,others,area:(d.bbox[2]-d.bbox[0])*(d.bbox[3]-d.bbox[1])};
  }):[...doc.chunks.values()].flatMap(view=>{
   if(!art['q:'+view.chunk.district])art['q:'+view.chunk.district]=quarters(view);
   return art['q:'+view.chunk.district].map(q=>({id:q.id,ward:q.ward,text:nameOf(q.id,placeholderName('quarter',q.id,q.ward)),at:q.at,area:q.area}));
  });
  if(!districts.length){
   // A town's quarters are named once each, too.
   const used=new Set();
   for(const q of [...spots].sort((a,b)=>b.area-a.area||(a.id<b.id?-1:1))){
    for(let k=1;used.has(q.text.toLowerCase())&&k<60;k++)q.text=placeholderName('quarter',`${q.id}#${k}`,q.ward);
    used.add(q.text.toLowerCase());
   }
  }
  spots.sort((a,b)=>b.area-a.area);
  for(const s of spots){
   naming=s.id||null;
   // A district's name is no wider than its ground and no smaller than readable.
   const side=Math.sqrt(s.area)/mpp,scale=Math.max(.8,Math.min(1.5,side/260));
   const label=finish('district',s.text,type.district,s.at[0],s.at[1],0,scale,{role:'district'});
   if(!label)continue;
   if(label.width>=Math.sqrt(s.area)*1.4){if(label.claim)claimed.delete(label.claim);continue;}
   if(tryPlace(label))continue;
   // Kept off the furniture, the name moves to the deepest other ground of its district
   // still at least half its own height inside it.
   let named=false;
   for(const spot of s.others||[]){
    if(spot.depth<label.size*.6)break;
    if(placeAt('district',s.text,type.district,spot.at[0],spot.at[1],0,scale)){named=true;break;}
   }
   // Still unplaced (a one-district town whose heart is a square's marker): just clear of
   // the marker, above or below it, before the name is given up.
   const step=label.size*1.25+Math.max(6,11*mpp)*2,across=label.width/2+Math.max(6,11*mpp)*2;
   for(const [dx,dy] of named?[]:[[0,step],[0,-step],[across,0],[-across,0],[across,step],[-across,step],[across,-step],[-across,-step],[0,2*step],[0,-2*step]])
    if(placeAt('district',s.text,type.district,s.at[0]+dx,s.at[1]+dy,0,scale))break;
  }
  naming=null;
 }

 // Streets, the high roads first, then by length.
 const classes=lod==='overview'?['royal']:lod==='blocks'?(mpp<2?['royal','main','town']:['royal','main']):['royal','main','town','local','alley'];
 if(classes.length){
  const chains=[];
  for(const view of doc.chunks.values()){
   const k='c:'+view.chunk.district;
   if(!art[k])art[k]=streetChains(view);
   for(const c of art[k])if(classes.includes(c.cls))chains.push(c);
  }
  const rank=c=>classes.indexOf(c.cls);
  const length=c=>{let l=0;for(let k=1;k<c.points.length;k++)l+=Math.hypot(c.points[k][0]-c.points[k-1][0],c.points[k][1]-c.points[k-1][1]);return l;};
  chains.forEach(c=>{c._len=c._len??length(c);});
  chains.sort((a,b)=>rank(a)-rank(b)||b._len-a._len);
  for(const c of chains){
   if(c._len/mpp<60)continue;
   const spec=c.cls==='royal'||c.cls==='main'?type.arterial:type.street;
   const fallback=streetPlaceholders(doc)[c.ids[0]]||placeholderName('street',c.ids[0],c.cls);
   const text=c.ids.map(id=>names[id]).find(n=>typeof n==='string'&&n.trim())?.trim().slice(0,80)||fallback;
   naming=null;
   if(!want('street',text,spec))continue;
   naming=c.ids.find(id=>typeof names[id]==='string'&&names[id].trim())||c.ids[0];
   // Close up, on screen, a street's name grows with the street, to about three fifths
   // of its width. A print already letters at the role's millimetre size.
   const grow=textScale!==1?1:lod==='full'||lod==='buildings'?Math.max(1,Math.min(1.7,(c.width||0)/mpp*.6/spec.size)):1;
   const em=measureEm(text,spec)*spec.size*grow*mpp;
   layLine('street',text,spec,c.points,em*1.08,spec.size*grow*mpp*.45,Math.max(em*3,700*mpp),grow,spec===type.arterial?'arterial':'street');
  }
  naming=null;
 }

 return placed;
}

/**
 * After a replan, keep each label edit's anchor and move its `at` onto the name's new
 * place (the same anchor, or the nearest name of its kind within 80 m). The old edits
 * stand if placement cannot run.
 */
export function rebindLabelEdits(doc){
 const edits=doc?.header?.author?.labels;
 if(!edits||typeof edits!=='object'||!Object.keys(edits).length)return doc;
 try{
  const chunks=new Map();
  for(const [id,value] of doc.chunks||[]){
   if(value?.chunk&&value.classes)chunks.set(id,value);
   else if(value)chunks.set(id,indexChunk(decodeChunk(value)));
  }
  let field=doc.field?.water?doc.field:doc.terrain?.water?doc.terrain:null;
  if(!field&&doc.terrainFiles?.height&&doc.header?.terrain){
   try{field=fieldFromDocument(doc.header.terrain,doc.terrainFiles.height,doc.terrainFiles.water);}catch{field=null;}
  }
  if(!field)field={water:[],salt:[]};
  const names=doc.names?.names||doc.names||{};
  const style=doc.header.style?.palette||'plan';
  const bare={header:{...doc.header,author:{...(doc.header.author||{}),labels:undefined}},chunks,field,names,labelCache:{}};
  const placed=placeLabels(bare,.4,style);
  const next={...edits},used=new Set(),taken=new Set();
  const snap=(key,label)=>{
   next[key]={...next[key],at:[Math.round(label.x*10)/10,Math.round(label.y*10)/10]};
   used.add(key);taken.add(label);
  };
  for(const label of placed){
   const key=label.anchor;
   if(next[key]&&!used.has(key)&&next[key].kind===label.kind)snap(key,label);
  }
  for(const [key,edit] of Object.entries(next)){
   if(used.has(key)||!Array.isArray(edit?.at))continue;
   let best=null,bestD=80;
   for(const label of placed){
    if(taken.has(label)||label.kind!==edit.kind)continue;
    const d=Math.hypot(label.x-edit.at[0],label.y-edit.at[1]);
    if(d<bestD){bestD=d;best=label;}
   }
   if(best)snap(key,best);
  }
  return {...doc,header:{...doc.header,author:{...doc.header.author,labels:next}}};
 }catch{return doc;}
}

/** What names a placed label, for placeLabels' `only`: its kind and its words as shown. */
export function labelKey(label){return `${label.kind}|${label.text}`;}

/** The labels of `labels` that touch `box`. */
export function labelsIn(labels,box){
 return labels.filter(l=>{
  const r=l.width/2+l.size*2;
  return l.x+r>=box[0]&&l.x-r<=box[2]&&l.y+r>=box[1]&&l.y-r<=box[3];
 });
}

/** Labels that touch `box`, as one text operation. */
export function labelOp(labels,box,layer){
 const items=labelsIn(labels,box);
 return items.length?{layer,kind:'text',items,source:{rings:[]}}:null;
}

/** Whether a label lies over any of `boxes` ([x0, y0, x1, y1], in its own units). */
export function labelCovered(label,boxes){
 return boxes.some(([x0,y0,x1,y1])=>boxesOverlap(label.corners,[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]));
}

