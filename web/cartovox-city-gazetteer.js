/* SPDX-License-Identifier: MIT
 * CartoVox city gazetteer (1.0.2): every named street, square, bridge, gate, inn,
 * temple, guild hall and shop of a city, with its address.
 *
 * A town's directory lists its streets and what stands on them, and a house is found by
 * its number. Here every building is numbered along the street it fronts: the street is
 * read from the end nearer the middle of the town (as a town numbered its streets from
 * the market cross out), odd numbers on one side and even on the other, in the order the
 * doors come. A building fronts the nearest street within ADDRESS_REACH_M of its middle.
 *
 * Names are the map's (names.json, else the labels' own placeholders), so the list and
 * the plan agree. Read CB1 premises directly. Older saves without a use
 * column retain their original frontage-based directory. Their signs and their
 * keepers are named by the world in the city's tongue, as everything else is: the names
 * endpoint's `inn` and `keeper` kinds (city-names.js), keyed `<building id>:sign` and
 * `<building id>:keeper`.
 *
 * Runs wherever the tiles do: the tile workers answer 'gazetteer' with cityGazetteer(view).
 * The page lays the list out, searches it and writes it as Markdown or CSV
 * (city-gazetteer.js).
 */
import {featureId} from './cartovox-city-doc.js';
import {streetChains,streetPlaceholders,placeholderName,waterClass} from './cartovox-city-labels.js';
import {wallLines,inferGates,landmarkList,bridgeList} from './cartovox-city-art-works.js';
import {referenceGrid,gridRef} from './cartovox-city-key.js';
import {hashString} from './cartovox-city-art-styles.js';

/** A building fronts the nearest street within this many metres of its middle. */
export const ADDRESS_REACH_M=32;
/** Streets shorter than this are left out of the list (but still number their houses). */
const SHORTEST_M=30;
/** Up to this many buildings, the gazetteer carries every building's address. */
const BOOK_MAX=60000;
/** The most shops and inns a city keeps named: a metropolis lists its own share. */
export const TRADES_MAX=2400;
/* The most a district's quarters keep as shops. */
const TRADES_PER_DISTRICT=80;

/* The share of street-front houses a quarter keeps as shops, and what they sell. */
const SHOP_WARDS={
 market:{share:.55,trades:['grocer','draper','mercer','baker','chandler','apothecary','fishmonger','spicer']},
 craft:{share:.4,trades:['cooper','weaver','cobbler','potter','carpenter','tailor','baker','candlemaker','glover','saddler']},
 smithy:{share:.5,trades:['smith','farrier','cutler']},
 shambles:{share:.6,trades:['butcher']},
 tannery:{share:.5,trades:['tanner','glover']},
 guild:{share:.35,trades:['goldsmith','scrivener','mercer']},
 townhouse:{share:.08,trades:['baker','barber','apothecary','tailor','bookseller']},
 docks:{share:.12,trades:['chandler','fishmonger','ropemaker','sailmaker']},
};
/* Of the street-front houses of these quarters, about one in INN_EVERY is an inn. */
const INN_WARDS=new Set(['market','townhouse','residential','docks','craft']);
const INN_EVERY=60;
/* The least footprint of a house kept as a shop, and as an inn, m². */
const SHOP_M2=24,INN_M2=70;
function footprint(t,i){
 let a=0;
 for(let v=t.offsets[i],w=t.offsets[i+1];v<w;v++){const u=v+1<w?v+1:t.offsets[i];a+=t.coords[2*v]*t.coords[2*u+1]-t.coords[2*u]*t.coords[2*v+1];}
 return Math.abs(a)/2;
}
/** What a trade is called, in the page's words (translated where shown). */
export const TRADE_LABELS={inn:'Inn',guild:'Guild hall',grocer:'Grocer',draper:'Draper',mercer:'Mercer',baker:'Baker',chandler:'Chandler',
 apothecary:'Apothecary',fishmonger:'Fishmonger',spicer:'Spicer',cooper:'Cooper',weaver:'Weaver',cobbler:'Cobbler',potter:'Potter',
 carpenter:'Carpenter',tailor:'Tailor',candlemaker:'Candlemaker',glover:'Glover',saddler:'Saddler',smith:'Smith',farrier:'Farrier',
 cutler:'Cutler',butcher:'Butcher',tanner:'Tanner',goldsmith:'Goldsmith',scrivener:'Scrivener',barber:'Barber',bookseller:'Bookseller',
 ropemaker:'Ropemaker',sailmaker:'Sailmaker',mason:'Mason',brewer:'Brewer',dyer:'Dyer',fuller:'Fuller',
 jeweller:'Jeweller',glazier:'Glazier',wheelwright:'Wheelwright',shipwright:'Shipwright',money_changer:'Money changer',
 scribe:'Scribe',bookbinder:'Bookbinder'};

const unit=(id,salt)=>(hashString(`${salt}|${id}`)>>>0)/4294967296;
const round=v=>Math.round(v*10)/10;

function ringAt(t,i,ox,oy){
 const ring=[];
 for(let v=t.offsets[i];v<t.offsets[i+1];v++)ring.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
 return ring;
}
function middle(ring){
 let x=0,y=0;
 for(const p of ring){x+=p[0];y+=p[1];}
 return [x/ring.length,y/ring.length];
}

/**
 * The inns, shops and guild halls of one chunk: [{index, id, kind: 'inn'|'shop'|'guild',
 * trade}]. A pure function of the chunk, so the names asked for and the list agree.
 */
export function tradeBuildings(chunk){
 const b=chunk.buildings,kinds=chunk.enums['buildings.kind']||[],wards=chunk.enums['blocks.ward']||[];
 const lots=chunk.lots,out=[];
 const use=chunk.extra.find(([k])=>k==='buildings.use')?.[2];
 if(use){
  const jobs=chunk.extra.find(([k])=>k==='buildings.trade')?.[2];
  for(let i=0;i<b.count;i++){
   const role=chunk.enums['buildings.use'][use[i]],job=jobs&&chunk.enums['buildings.trade'][jobs[i]];
   const kind=role==='inn'?'inn':role==='guildhall'?'guild':job||role==='shop'||role==='workshop'?'shop':null;
   if(kind)out.push({index:i,id:featureId(chunk.district,'buildings',b.serial[i]),kind,trade:job||kind});
  }
  return out;
 }
 let shops=0;
 for(let i=0;i<b.count;i++){
  const kind=kinds[b.kind[i]],id=featureId(chunk.district,'buildings',b.serial[i]);
  const lot=b.lot[i]<lots.count?b.lot[i]:-1,block=lot>=0&&lots.block[lot]<chunk.blocks.count?lots.block[lot]:-1;
  const ward=block>=0?wards[chunk.blocks.ward[block]]:null,front=lot>=0&&(lots.flags[lot]&1)===1;
  if(kind==='inn'){out.push({index:i,id,kind:'inn',trade:'inn'});continue;}
  if(kind==='hall'&&ward==='guild'){out.push({index:i,id,kind:'guild',trade:'guild'});continue;}
  if(kind!=='house'||!front||shops>=TRADES_PER_DISTRICT)continue;
  // A shop wants a shop front, and an inn a house of some size.
  const floor=footprint(b,i);
  if(floor<SHOP_M2)continue;
  if(INN_WARDS.has(ward)&&floor>=INN_M2&&unit(id,'inn')<1/INN_EVERY){out.push({index:i,id,kind:'inn',trade:'inn'});shops++;continue;}
  const shop=SHOP_WARDS[ward];
  if(shop&&unit(id,'shop')<shop.share){
   out.push({index:i,id,kind:'shop',trade:shop.trades[Math.floor(unit(id,'trade')*shop.trades.length)]});
   shops++;
  }
 }
 return out;
}

/** The names-endpoint rows an inn's sign and the keepers of a chunk's trades are named by. */
export function tradeNameRows(chunk){
 const rows=[];
 for(const t of tradeBuildings(chunk)){
  if(t.kind==='inn')rows.push({id:`${t.id}:sign`,kind:'inn'});
  rows.push({id:`${t.id}:keeper`,kind:'keeper',type:t.trade});
 }
 return rows;
}

/* ---- streets and their numbers -------------------------------------------------------- */

/* A grid over street segments, for the nearest street to a building. */
class SegmentGrid{
 constructor(cell){this.cell=cell;this.cells=new Map();}
 add(seg){
  const c=this.cell,x0=Math.floor(Math.min(seg.a[0],seg.b[0])/c),x1=Math.floor(Math.max(seg.a[0],seg.b[0])/c);
  const y0=Math.floor(Math.min(seg.a[1],seg.b[1])/c),y1=Math.floor(Math.max(seg.a[1],seg.b[1])/c);
  for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){const k=`${x}|${y}`;(this.cells.get(k)||this.cells.set(k,[]).get(k)).push(seg);}
 }
 nearest(p,reach){
  const c=this.cell,gx=Math.floor(p[0]/c),gy=Math.floor(p[1]/c),r=Math.ceil(reach/c);
  let best=null;
  for(let y=gy-r;y<=gy+r;y++)for(let x=gx-r;x<=gx+r;x++)for(const seg of this.cells.get(`${x}|${y}`)||[]){
   const dx=seg.b[0]-seg.a[0],dy=seg.b[1]-seg.a[1],L=dx*dx+dy*dy;
   const t=L?Math.max(0,Math.min(1,((p[0]-seg.a[0])*dx+(p[1]-seg.a[1])*dy)/L)):0;
   const qx=seg.a[0]+t*dx,qy=seg.a[1]+t*dy,d=Math.hypot(p[0]-qx,p[1]-qy);
   // The nearer street, a wider one on a tie (a corner house fronts the main street).
   if(d<=reach&&(!best||d<best.d-.5||(Math.abs(d-best.d)<=.5&&seg.width>best.seg.width)))best={seg,t,d,cross:dx*(p[1]-seg.a[1])-dy*(p[0]-seg.a[0])};
  }
  return best;
 }
}

const RANK={royal:0,main:1,town:2,local:3,alley:4,trail:5};

/**
 * Every street by its name, with its houses numbered. Returns {streets: [{id, name, cls,
 * points: [line], x, y, length_m, odd, even}], addresses: Map(building id → {street,
 * number})}. `centre` is where numbering starts from (the town's middle).
 */
export function numberStreets(view,centre=[0,0]){
 const names=view.names||{},art=view.labelCache||(view.labelCache={}),byName=new Map();
 const placeholders=streetPlaceholders(view);
 for(const v of view.chunks.values()){
  const k='c:'+v.chunk.district;
  const chains=art[k]||(art[k]=streetChains(v));
  for(const c of chains){
   const given=c.ids.map(id=>names[id]).find(n=>typeof n==='string'&&n.trim());
   const name=(given||placeholders[c.ids[0]]||placeholderName('street',c.ids[0],c.cls)).trim().slice(0,80);
   const key=name.toLowerCase();
   const entry=byName.get(key)||byName.set(key,{name,cls:c.cls,chains:[],named:!!given}).get(key);
   if((RANK[c.cls]??9)<(RANK[entry.cls]??9))entry.cls=c.cls;
   entry.named||=!!given;
   entry.chains.push(c);
  }
 }
 const grid=new SegmentGrid(48),streets=[];
 for(const entry of byName.values()){
  // Each piece read from its end nearer the middle, the nearest piece first.
  const far=p=>Math.hypot(p[0]-centre[0],p[1]-centre[1]);
  const pieces=entry.chains.map(c=>far(c.points[0])<=far(c.points.at(-1))?c.points:[...c.points].reverse())
   .sort((p,q)=>far(p[0])-far(q[0])||p[0][0]-q[0][0]||p[0][1]-q[0][1]);
  let s=0;
  const street={name:entry.name,cls:entry.cls,id:entry.chains.map(c=>c.ids[0]).sort()[0],lines:pieces,houses:[],length_m:0};
  for(const line of pieces){
   for(let k=1;k<line.length;k++){
    const a=line[k-1],b=line[k],len=Math.hypot(b[0]-a[0],b[1]-a[1]);
    if(len<.01)continue;
    grid.add({a,b,s0:s,len,street,width:entry.chains[0].width||6});
    s+=len;
   }
  }
  street.length_m=s;
  streets.push(street);
 }
 const addresses=new Map();
 for(const v of view.chunks.values()){
  const chunk=v.chunk,b=chunk.buildings,[ox,oy]=chunk.origin;
  for(let i=0;i<b.count;i++){
   const at=middle(ringAt(b,i,ox,oy)),hit=grid.nearest(at,ADDRESS_REACH_M);
   if(!hit)continue;
   hit.seg.street.houses.push({id:featureId(chunk.district,'buildings',b.serial[i]),s:hit.seg.s0+hit.t*hit.seg.len,odd:hit.cross>0});
  }
 }
 for(const street of streets){
  let odd=-1,even=0;
  street.houses.sort((p,q)=>p.s-q.s||(p.id<q.id?-1:1));
  for(const h of street.houses){
   const number=h.odd?(odd+=2):(even+=2);
   addresses.set(h.id,{street:street.name,number});
  }
  street.odd=odd>0?odd:0;street.even=even;
 }
 return {streets,addresses};
}

/* ---- the whole list -------------------------------------------------------------------- */

/**
 * The gazetteer of a loaded document view ({header, chunks: Map(id → {chunk}), names,
 * field?}): {entries: [{id, kind, name, x, y, ref, address?, trade?, keeper?, numbers?,
 * length_m?}], grid, counts}, sorted by kind and then name. Kinds: street, square,
 * market, bridge, gate, harbour, landmark, temple, inn, guild, shop.
 */
export function cityGazetteer(view){
 const header=view.header,names=view.names||{},[ex,ey,ew,eh]=header.frame.extent;
 const grid=referenceGrid([ex,ey,ex+ew,ey+eh]);
 const nameOf=(id,fallback)=>typeof names[id]==='string'&&names[id].trim()?names[id].trim():fallback;
 const {streets,addresses}=numberStreets(view,[0,0]);
 const entries=[];
 const add=(row)=>entries.push({...row,x:round(row.x),y:round(row.y),ref:gridRef(grid,[row.x,row.y])});
 for(const s of streets){
  if(!s.length_m||(s.length_m<SHORTEST_M&&!s.houses.length))continue;
  // Lanes are listed where they have houses or a name; every high road and street is.
  if(!s.houses.length&&(RANK[s.cls]??9)>2)continue;
  const line=s.lines[0],mid=line[Math.floor(line.length/2)];
  add({id:s.id,kind:'street',name:s.name,x:mid[0],y:mid[1],length_m:Math.round(s.length_m),numbers:{odd:s.odd,even:s.even},houses:s.houses.length,
   box:boxOfLines(s.lines)});
 }
 for(const [i,p] of (header.intent?.plazas||[]).entries()){
  const at=p.point||p.at;
  if(!Array.isArray(at))continue;
  const id=String(p.id||`square${i+1}`);
  add({id,kind:'square',name:nameOf(id,`${placeholderName('square',id)} Square`),x:at[0],y:at[1]});
 }
 for(const l of landmarkList(header)){
  const word=String(l.kind).replace(/[-_]/g,' ');
  add({id:l.id,kind:l.kind==='cathedral'||l.kind==='temple'?'temple':'landmark',name:nameOf(l.id,word.charAt(0).toUpperCase()+word.slice(1)),x:l.at[0],y:l.at[1],landmark:l.kind});
 }
 for(const h of header.plan?.harbours||[]){
  const at=h.point||h.at;
  if(Array.isArray(at))add({id:String(h.id),kind:'harbour',name:nameOf(String(h.id),'Harbour'),x:at[0],y:at[1]});
 }
 // The seas, lakes and rivers the map names, by the same names (names.json first), at
 // the middle of their water within the sheet.
 const frame=[ex,ey,ex+ew,ey+eh];
 for(const body of view.field?.water||[]){
  const at=waterMiddle(body,frame);
  if(!at)continue;
  add({id:String(body.id),kind:'water',name:nameOf(String(body.id),body.name||placeholderName('water',body.id,waterClass(body))),x:at[0],y:at[1]});
 }
 const views=[...view.chunks.values()];
 for(const wall of wallLines(header))inferGates(wall,views).forEach((g,k)=>{
  const id=`${wall.id}:gate:${k}`;
  add({id,kind:'gate',name:nameOf(id,placeholderName('gate',id)),x:g[0],y:g[1]});
 });
 for(const bridge of bridgeList(header)){
  const id=String(bridge.id);
  add({id,kind:'bridge',name:nameOf(id,`${placeholderName('bridge',id)} Bridge`),x:(bridge.a[0]+bridge.b[0])/2,y:(bridge.a[1]+bridge.b[1])/2});
 }
 // Index only author-kept people. Opening the gazetteer never forges
 // a population or asks for a card for each house.
 const residents=new Map();
 for(const [anchor,row] of Object.entries(header.author?.buildings||{})){
  const kept=Object.values(row.occupants||{}).filter(p=>p.keep&&p.name).map(p=>p.name);
  if(kept.length)residents.set(parseInt(anchor,16),kept);
 }
 let trades=0;
 for(const v of views){
  const chunk=v.chunk,[ox,oy]=chunk.origin,kinds=chunk.enums['buildings.kind']||[],wards=chunk.enums['blocks.ward']||[],b=chunk.buildings;
  // The market places, by their block.
  const market=wards.indexOf('market');
  if(market>=0)for(let i=0;i<chunk.blocks.count;i++){
   if(chunk.blocks.ward[i]!==market)continue;
   const ring=ringAt(chunk.blocks,i,ox,oy),at=middle(ring),id=featureId(chunk.district,'blocks',chunk.blocks.serial[i]);
   add({id,kind:'market',name:nameOf(id,'Market place'),x:at[0],y:at[1]});
  }
  const use=chunk.extra.find(([k])=>k==='buildings.use')?.[2];
  for(let i=0;i<b.count;i++){
   const kind=kinds[b.kind[i]],role=use?chunk.enums['buildings.use'][use[i]]:kind;
   if(role!=='temple'&&role!=='church'&&role!=='abbey')continue;
   const id=featureId(chunk.district,'buildings',b.serial[i]),at=middle(ringAt(b,i,ox,oy)),address=addresses.get(id);
   add({id,kind:'temple',name:nameOf(id,placeholderName(kind,id)),x:at[0],y:at[1],...(address?{address}:{})});
  }
  for(const t of tradeBuildings(chunk)){
   if(trades>=TRADES_MAX&&!names[t.id]&&!names[t.id+':sign']&&!names[t.id+':keeper'])continue;
   trades++;
   const at=middle(ringAt(b,t.index,ox,oy)),address=addresses.get(t.id),keeper=nameOf(`${t.id}:keeper`,'');
   const sign=t.kind==='inn'?nameOf(`${t.id}:sign`,nameOf(t.id,`The ${placeholderName('inn',t.id)}`)):nameOf(t.id,'');
   add({id:t.id,kind:t.kind,trade:t.trade,name:sign,x:at[0],y:at[1],...(address?{address}:{}),...(keeper?{keeper}:{})});
  }
  if(residents.size){
   const anchors=chunk.extra.find(([key])=>key==='buildings.anchor')?.[2];
   for(let i=0;anchors&&i<b.count;i++){
    const people=residents.get(anchors[i]);
    if(!people)continue;
    const id=featureId(chunk.district,'buildings',b.serial[i]);
    const found=entries.find(e=>e.id===id);
    if(found){found.people=people;continue;}
    const at=middle(ringAt(b,i,ox,oy)),address=addresses.get(id);
    add({id,kind:'landmark',name:nameOf(id,people[0]),x:at[0],y:at[1],people,...(address?{address}:{})});
   }
  }
  // The buildings the author named themselves (a stamped landmark, a house of note).
  for(let i=0;i<b.count;i++){
   const id=featureId(chunk.district,'buildings',b.serial[i]);
   if(typeof names[id]!=='string'||!names[id].trim()||entries.some(e=>e.id===id))continue;
   const kind=kinds[b.kind[i]],at=middle(ringAt(b,i,ox,oy)),address=addresses.get(id);
   add({id,kind:kind==='church'?'temple':'landmark',name:names[id].trim().slice(0,80),x:at[0],y:at[1],...(address?{address}:{})});
  }
 }
 const ORDER=['street','square','market','bridge','gate','harbour','water','landmark','temple','inn','guild','shop'];
 entries.sort((p,q)=>ORDER.indexOf(p.kind)-ORDER.indexOf(q.kind)||p.name.localeCompare(q.name,'en',{sensitivity:'base'})||(p.id<q.id?-1:p.id>q.id?1:0));
 const counts={};
 for(const e of entries)counts[e.kind]=(counts[e.kind]||0)+1;
 // Every building's address, for the inspector, while the city is small enough to send them all.
 const book=addresses.size<=BOOK_MAX?Object.fromEntries([...addresses].map(([id,a])=>[id,a])):null;
 return {entries,grid,counts,addresses:addresses.size,...(book?{book}:{})};
}

/* A water body's middle within `frame`: its points' mean, or its centreline's middle. */
function waterMiddle(body,frame){
 const pts=(Array.isArray(body.polygon)?body.polygon:Array.isArray(body.centreline)?body.centreline:[])
  .filter(p=>p[0]>=frame[0]&&p[0]<=frame[2]&&p[1]>=frame[1]&&p[1]<=frame[3]);
 if(!pts.length)return null;
 if(!body.polygon)return pts[Math.floor(pts.length/2)];
 let x=0,y=0;for(const p of pts){x+=p[0];y+=p[1];}
 return [x/pts.length,y/pts.length];
}

function boxOfLines(lines){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const line of lines)for(const p of line){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 return [round(x0),round(y0),round(x1),round(y1)];
}

/** The address of one building ("12 Mill Street"), or null where it fronts no street. */
export function addressOf(view,id){
 const cache=view.labelCache||(view.labelCache={});
 if(!cache.addresses)cache.addresses=numberStreets(view).addresses;
 return cache.addresses.get(id)||null;
}

/** Whether a gazetteer entry matches what was typed: its name, address, keeper or trade. */
export function entryMatches(entry,query,label=t=>t){
 const words=String(query||'').toLowerCase().split(/\s+/).filter(Boolean);
 if(!words.length)return true;
 const text=[entry.name,entry.keeper,...(entry.people||[]),entry.address?`${entry.address.number} ${entry.address.street}`:'',entry.trade?label(TRADE_LABELS[entry.trade]||entry.trade):'',entry.ref]
  .filter(Boolean).join(' ').toLowerCase();
 return words.every(w=>text.includes(w));
}
