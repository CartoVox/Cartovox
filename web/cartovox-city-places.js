/* SPDX-License-Identifier: MIT
 * CartoVox city places (Delta V16): the numbered places of a city's key.
 *
 * A printed town plan keys its sights by number: a small circled figure on the map and
 * a list beside it ("1 St Aldric's, 2 the Market, 3 North Gate"), so the plan stays
 * readable where the names would not fit. The places are the landmarks the author
 * placed, a capital's citadel, the squares, the market places, the largest churches,
 * the gates, the harbours and the bridges, most important first, kept apart so no two
 * figures sit on each other, and numbered in reading order (north to south, west to
 * east) so a figure is easy to find from the list.
 *
 * Names are the ones the labels use (names.json, else the same placeholders), so the
 * key and the map agree. Runs wherever the tiles do: the tile workers answer 'places'.
 */
import {featureId} from './cartovox-city-doc.js';
import {wallLines,inferGates,landmarkList,bridgeList} from './cartovox-city-art-works.js';
import {placeholderName} from './cartovox-city-labels.js';

/** At most this many places are keyed. */
export const PLACES_MAX=24;

/* The most places of one kind a key lists. */
const KIND_MAX={gate:6,church:8,bridge:3,market:2,harbour:2};

/* A landmark kind as the key words it ("harbour-fort" → "Harbour fort"). */
const kindWord=kind=>{const w=String(kind||'landmark').replace(/[-_]/g,' ');return w.charAt(0).toUpperCase()+w.slice(1);};

/**
 * The author's choice of what the key lists (header.author.keyPlaces), or null for the
 * town's sights as they are chosen: {only: 'mine'|'all', omit: [{id, kind, at}],
 * add: [{id, kind, at}]}. 'mine' keys the landmarks the author placed or stamped and the
 * places added; omit leaves a place out whatever the setting. `at` lets a place whose id
 * moves in a replan be found again (rebindKeyPlaces).
 */
export function keyChoice(header){
 const raw=header?.author?.keyPlaces;
 if(!raw||typeof raw!=='object')return null;
 const ids=list=>new Set((Array.isArray(list)?list:[]).map(e=>String(e?.id??e)));
 return {only:raw.only==='mine'?'mine':'all',omit:ids(raw.omit),add:ids(raw.add)};
}

/* The buildings the author stamped on a plot (cartovox-city-plots.js stamp-building):
   locked when made, their use the author's own. Keyed only when the key lists the
   author's places, so a town with no choice saved keys exactly what it did. */
function stampedPlaces(view,names){
 const locks=new Set(view.header.author?.locks||[]),out=[];
 if(!locks.size)return out;
 for(const v of view.chunks.values()){
  const chunk=v.chunk,b=chunk.buildings,[ox,oy]=chunk.origin;
  const flags=chunk.extra?.find(([k])=>k==='buildings.use_flags')?.[2];
  if(!flags)continue;
  const kinds=chunk.enums['buildings.kind']||[];
  for(let i=0;i<b.count;i++){
   if(!(flags[i]&1))continue;
   const id=featureId(chunk.district,'buildings',b.serial[i]);
   if(!locks.has(id))continue;
   const c=centre(b,i),name=typeof names[id]==='string'&&names[id].trim()?names[id].trim().slice(0,80):kindWord(kinds[b.kind[i]]);
   out.push({id,kind:'landmark',x:c.x+ox,y:c.y+oy,weight:900,name});
  }
 }
 return out;
}

/** Every place the key may list, as the key's own choice would (for the Inspector). */
export function placeCandidates(view){
 const list=candidates(view);
 if(keyChoice(view.header)?.only!=='mine')return list;
 const known=new Set(list.map(p=>p.id));
 return [...list,...stampedPlaces(view,view.names||{}).filter(p=>!known.has(p.id))];
}

/* Every candidate place in the document: {id, kind, x, y, weight, name}. */
function candidates(view){
 const header=view.header,names=view.names||{},out=[];
 const nameOf=(id,fallback)=>typeof names[id]==='string'&&names[id].trim()?names[id].trim().slice(0,80):fallback;
 for(const l of landmarkList(header))out.push({id:l.id,kind:'landmark',x:l.at[0],y:l.at[1],weight:1000,name:nameOf(l.id,kindWord(l.kind))});
 // A capital's citadel (cartovox-city-citadel.js), by its own name.
 const citadel=header.plan?.citadel;
 if(Array.isArray(citadel?.at))out.push({id:'citadel',kind:'castle',x:citadel.at[0],y:citadel.at[1],weight:950,name:nameOf('citadel',citadel.name||'Castle')});
 for(const [i,p] of (header.intent?.plazas||[]).entries()){
  const at=p.point||p.at;
  if(!Array.isArray(at))continue;
  const id=String(p.id||`square${i+1}`);
  out.push({id,kind:'square',x:at[0],y:at[1],weight:600+(Number(p.size)||0),name:nameOf(id,`${placeholderName('square',id)} Square`)});
 }
 for(const h of header.plan?.harbours||[]){
  const at=h.point||h.at||h.mouth||h.centre;
  if(!Array.isArray(at))continue;
  out.push({id:String(h.id),kind:'harbour',x:at[0],y:at[1],weight:500,name:nameOf(String(h.id),'Harbour')});
 }
 const chunks=[...view.chunks.values()];
 for(const v of chunks){
  const chunk=v.chunk,[ox,oy]=chunk.origin;
  // The market places: each market block, at its middle, by its ground.
  const wards=chunk.enums['blocks.ward']||[],market=wards.indexOf('market'),bl=chunk.blocks;
  if(market>=0)for(let i=0;i<bl.count;i++){
   if(bl.ward[i]!==market)continue;
   const c=centre(bl,i);
   if(c.area<400)continue;
   const id=featureId(chunk.district,'blocks',bl.serial[i]);
   out.push({id,kind:'market',x:c.x+ox,y:c.y+oy,weight:400+Math.min(199,c.area/100),name:nameOf(id,'Market place')});
  }
  // A village's mill.
  const kindsOf=chunk.enums['buildings.kind']||[],mill=kindsOf.indexOf('mill');
  if(mill>=0)for(let i=0;i<chunk.buildings.count;i++){
   if(chunk.buildings.kind[i]!==mill)continue;
   const c=centre(chunk.buildings,i),id=featureId(chunk.district,'buildings',chunk.buildings.serial[i]);
   out.push({id,kind:'mill',x:c.x+ox,y:c.y+oy,weight:150,name:nameOf(id,'Mill')});
  }
  // The churches, the largest first, and a village's abbey.
  const kinds=chunk.enums['buildings.kind']||[],church=kinds.indexOf('church'),abbey=kinds.indexOf('abbey'),b=chunk.buildings;
  if(church>=0||abbey>=0)for(let i=0;i<b.count;i++){
   if(b.kind[i]!==church&&b.kind[i]!==abbey)continue;
   const c=centre(b,i),id=featureId(chunk.district,'buildings',b.serial[i]);
   out.push({id,kind:'church',x:c.x+ox,y:c.y+oy,weight:200+Math.min(199,c.area/20),area:c.area,name:nameOf(id,placeholderName(b.kind[i]===abbey?'abbey':'church',id)),
    ring:()=>{const ring=[];for(let v=b.offsets[i];v<b.offsets[i+1];v++)ring.push([b.coords[2*v]+ox,b.coords[2*v+1]+oy]);return ring;}});
  }
 }
 for(const wall of wallLines(header))inferGates(wall,chunks).forEach((g,k)=>{
  const id=`${wall.id}:gate:${k}`;
  out.push({id,kind:'gate',x:g[0],y:g[1],weight:300,name:nameOf(id,placeholderName('gate',id))});
 });
 for(const bridge of bridgeList(header)){
  const id=String(bridge.id);
  out.push({id,kind:'bridge',x:(bridge.a[0]+bridge.b[0])/2,y:(bridge.a[1]+bridge.b[1])/2,weight:100,name:nameOf(id,`${placeholderName('bridge',id)} Bridge`)});
 }
 return out;
}

/* A ring's middle (the mean of its corners) and its area, from a chunk table. */
function centre(table,i){
 const a=table.offsets[i],b=table.offsets[i+1];
 let x=0,y=0,area=0;
 for(let v=a;v<b;v++){
  const w=v+1<b?v+1:a;
  x+=table.coords[2*v];y+=table.coords[2*v+1];
  area+=table.coords[2*v]*table.coords[2*w+1]-table.coords[2*w]*table.coords[2*v+1];
 }
 return {x:x/Math.max(1,b-a),y:y/Math.max(1,b-a),area:Math.abs(area)/2};
}

/* The town walls and the streets near `box`, as bands: {a, b, half} (frame metres). */
function bandsNear(view,box){
 const out=[],meets=(x0,y0,x1,y1)=>x1>=box[0]&&x0<=box[2]&&y1>=box[1]&&y0<=box[3];
 for(const wall of wallLines(view.header)){
  const pts=wall.closed?[...wall.points,wall.points[0]]:wall.points;
  for(let k=1;k<pts.length;k++){
   const a=pts[k-1],b=pts[k];
   if(meets(Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])))out.push({a,b,half:wall.width/2});
  }
 }
 for(const v of view.chunks.values()){
  const s=v.chunk.streets,[ox,oy]=v.chunk.origin;
  for(let i=0;i<s.count;i++){
   const half=(s.width?.[i]||6)/2;
   for(let q=s.offsets[i]+1;q<s.offsets[i+1];q++){
    const a=[s.coords[2*q-2]+ox,s.coords[2*q-1]+oy],b=[s.coords[2*q]+ox,s.coords[2*q+1]+oy];
    if(meets(Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])))out.push({a,b,half});
   }
  }
 }
 return out;
}

/* How far p is from the segment a-b. */
function segmentDistance(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy;
 const t=L?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L)):0;
 return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/**
 * Where each place's figure (a disc `radius` metres across the middle) is drawn: on the
 * place, or where that would sit on a town wall or a street (a gate's figure sat on its
 * wall's line), at the nearest spot off them within five radii, clear of the figures
 * already set. Adds {mx, my} to a place it moves, and `leader` when the figure no longer
 * covers the place, so a line is drawn from the figure to it.
 */
export function placeMarkers(view,places,radius){
 if(!(radius>0)||!places.length)return places;
 const set=[],reach=radius*5;
 return places.map(p=>{
  const at=[p.x,p.y],bands=bandsNear(view,[p.x-reach-radius-20,p.y-reach-radius-20,p.x+reach+radius+20,p.y+reach+radius+20]);
  // How far a figure at q stays clear of the walls, the streets and the figures set
  // (negative: it overlaps one by that much).
  const room=q=>Math.min(...bands.map(s=>segmentDistance(q,s.a,s.b)-s.half-radius*1.15),...set.map(m=>Math.hypot(m[0]-q[0],m[1]-q[1])-radius*2.3),Infinity);
  let spot=at,best=room(at);
  // Rings outward, a half radius apart, sixteen spots a ring: the nearest clear one, else
  // (a gate among the citadel's walls) the one with the most room.
  for(let k=1;best<0&&k<=10;k++){
   const d=k*radius/2;
   for(let j=0;j<16&&best<0;j++){
    const a=j*Math.PI/8,q=[p.x+Math.cos(a)*d,p.y+Math.sin(a)*d],r=room(q);
    if(r>best){spot=q;best=r;}
   }
  }
  if(spot===at){set.push(at);return p;}
  set.push(spot);
  const moved=Math.hypot(spot[0]-p.x,spot[1]-p.y);
  return {...p,mx:Math.round(spot[0]*10)/10,my:Math.round(spot[1]*10)/10,...(moved>radius*1.2?{leader:true}:{})};
 });
}

/**
 * The numbered places inside `area` ([x0, y0, x1, y1] in frame metres; the whole sheet
 * when null): [{n, id, kind, x, y, name}], at most `limit`, no two closer than `gap`
 * metres (a twentieth of the area's shorter side when not given). With `marker` (the
 * figure's radius on the page, in frame metres), a figure that would sit on a wall or a
 * street carries the spot it is drawn at instead (placeMarkers: mx, my, leader).
 */
export function cityPlaces(view,{area=null,limit=PLACES_MAX,gap=null,marker=0}={}){
 const [ex,ey,ew,eh]=view.header.frame.extent,box=area||[ex,ey,ex+ew,ey+eh];
 const spacing=gap??Math.min(box[2]-box[0],box[3]-box[1])/20;
 const inside=p=>p.x>=box[0]&&p.x<=box[2]&&p.y>=box[1]&&p.y<=box[3];
 const choice=keyChoice(view.header);
 let list=(choice?placeCandidates(view):candidates(view)).filter(p=>Number.isFinite(p.x)&&Number.isFinite(p.y)&&inside(p));
 if(choice){
  // The author's choice (keyChoice): a place left out never shows; with 'mine' only
  // their own landmarks and the places they added; an added place goes first and is
  // kept even past its kind's share or beside another figure.
  list=list.filter(p=>!choice.omit.has(p.id)&&(choice.only!=='mine'||p.kind==='landmark'||choice.add.has(p.id)));
  for(const p of list)if(choice.add.has(p.id)){p.weight+=10000;p.chosen=true;}
 }
 list.sort((p,q)=>q.weight-p.weight||(p.id<q.id?-1:p.id>q.id?1:0));
 const kept=[],names=new Set(),byKind=new Map();
 for(const p of list){
  if(kept.length>=limit)break;
  // No one kind fills the key: a walled city's gates leave room for its churches.
  if(!p.chosen&&(byKind.get(p.kind)||0)>=(KIND_MAX[p.kind]??limit))continue;
  if(!p.chosen&&kept.some(k=>Math.hypot(k.x-p.x,k.y-p.y)<spacing))continue;
  // A name keyed once: a city's second "Market place" is left to the map.
  const key=p.name.toLowerCase();
  if(names.has(key))continue;
  names.add(key);kept.push(p);
  byKind.set(p.kind,(byKind.get(p.kind)||0)+1);
 }
 // Reading order: in bands a sixth of the area tall, then west to east.
 const band=(box[3]-box[1])/6||1;
 kept.sort((p,q)=>Math.floor((p.y-box[1])/band)-Math.floor((q.y-box[1])/band)||p.x-q.x);
 const numbered=kept.map((p,i)=>({n:i+1,id:p.id,kind:p.kind,x:Math.round(p.x*10)/10,y:Math.round(p.y*10)/10,name:p.name,...(p.ring?{area:p.area,ring:p.ring}:{})}));
 return placeMarkers(view,numbered,marker);
}

/**
 * The numbered places and, for the key's inset, the plan of the greatest building among
 * them (the largest church or temple): {places, inset: {n, name, ring, area_m2} | null}.
 * A town plan often gave its minster a plan of its own in a corner, drawn large.
 */
export function placesWithInset(view,options={}){
 const list=cityPlaces(view,options);
 let best=null;
 for(const p of list)if(p.ring&&(!best||p.area>best.area))best=p;
 const inset=best?{n:best.n,name:best.name,ring:best.ring().map(q=>[Math.round(q[0]*100)/100,Math.round(q[1]*100)/100]),area_m2:Math.round(best.area)}:null;
 return {places:list.map(({ring,area,...rest})=>rest),inset};
}

/**
 * After a replan, keep the key's choices on their places: an omitted or added place
 * whose id is gone is found again as the nearest place of its kind within 40 m of where
 * it stood. A choice whose place is nowhere near stays as it is (it may come back).
 * `view` is an indexed document view ({header, chunks, names}).
 */
export function rebindKeyPlaces(view){
 const raw=view?.header?.author?.keyPlaces;
 if(!raw||typeof raw!=='object')return null;
 const places=placeCandidates(view),byId=new Map(places.map(p=>[p.id,p]));
 let moved=false;
 const follow=list=>(Array.isArray(list)?list:[]).map(entry=>{
  if(byId.has(entry.id)||!Array.isArray(entry.at))return entry;
  let best=null,bestD=40;
  for(const p of places){
   if(p.kind!==entry.kind)continue;
   const d=Math.hypot(p.x-entry.at[0],p.y-entry.at[1]);
   if(d<bestD){bestD=d;best=p;}
  }
  if(!best)return entry;
  moved=true;
  return {id:best.id,kind:best.kind,at:[Math.round(best.x*10)/10,Math.round(best.y*10)/10]};
 });
 const next={...raw,...(raw.omit?{omit:follow(raw.omit)}:{}),...(raw.add?{add:follow(raw.add)}:{})};
 return moved?next:null;
}

