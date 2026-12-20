/* SPDX-License-Identifier: MIT
 * CartoVox city shores (1.3.1): what a lake or a coast the author drew does to the town
 * already standing there. A city edit is the author's own and local (the town is not
 * planned again round new water), so this keeps the town's ways off it and lays its docks.
 *
 *  - A street or a country road that crosses drawn standing water (a lake or a pond of
 *    any liquid, a painted sea) is carried over a narrow crossing on a bridge, led round
 *    a wider one along its shore, or, where the way round is too long (across a sea),
 *    stopped at the shore. Never across open water (keepStreetsOffWater).
 *  - A house standing in it, or on a way led round it, comes down (dropBuildings).
 *  - A lake of water the author allows docks on, and a painted coast, get a docks quarter
 *    where the town meets the water: a quay along the shore (the painter furnishes a
 *    chunk's quays with jetties, bollards and moored boats, cartovox-city-art-works.js),
 *    warehouses behind it, and the blocks behind it turned to docks and stores, as the
 *    blocks behind a planned harbour are (layDocks).
 *
 * Everything works on decoded chunks, in frame metres. The commands keep the plan's
 * record of each docks quarter (`plan.lakeDocks`), so a lake moved or resized takes its
 * docks with it (cartovox-city-commands.js shoreWorks).
 */
import {ringOf,NONE,buildingPlace} from './cartovox-city-doc.js';
import {rowsOf,writeRows,codeOf,rangeFor,insideRing,ringsMeet,ringArea} from './cartovox-city-plots.js';
import {streetClearance} from './cartovox-settlement-locked-streets.js';
import * as Det from './cartovox-settlement-math.js';

/** Metres: the longest crossing a town street (a country road) bridges; how far a way
    led round the water keeps from it beyond its own half-width; the quay's width and how
    far its middle stands back from the water; and how much longer than the water it
    goes round a way led round it may be. */
export const SHORE={bridge:45,countryBridge:90,kerb:2.5,quayWidth:6,quayOff:4,detour:5};

/* Blocks a docks quarter leaves as they are, as a harbour's warehouses do. */
const KEEP_WARDS=new Set(['market','temple','civic','manor','university','barracks','cemetery','park','green']);

const hyp=(a,b)=>Det.hypot(b[0]-a[0],b[1]-a[1]);
function boxOf(points,pad=0){
 let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
 for(const p of points){if(p[0]<a)a=p[0];if(p[1]<b)b=p[1];if(p[0]>c)c=p[0];if(p[1]>d)d=p[1];}
 return [a-pad,b-pad,c+pad,d+pad];
}
const inBox=(p,b)=>p[0]>=b[0]&&p[0]<=b[2]&&p[1]>=b[1]&&p[1]<=b[3];
const meets=(a,b)=>a[0]<=b[2]&&a[2]>=b[0]&&a[1]<=b[3]&&a[3]>=b[1];
const lengthOf=pts=>pts.reduce((s,p,i)=>i?s+hyp(pts[i-1],p):0,0);
function segDist(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],l=dx*dx+dy*dy;
 const t=l?Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l)):0;
 return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}
const lineDist=(p,line)=>{let d=Infinity;for(let k=1;k<line.length;k++)d=Math.min(d,segDist(p,line[k-1],line[k]));return d;};
const centreOf=ring=>[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
const r2=p=>[Math.round(p[0]*100)/100,Math.round(p[1]*100)/100];

/** The standing water the author drew that a town keeps its ways off: lakes and ponds of
    any liquid, and painted seas (a salt flat is dry ground and is crossed). */
export function drawnStanding(water){
 return (water||[]).filter(b=>b.source==='authored'&&Array.isArray(b.polygon)&&b.polygon.length>=3&&['lake','pond','sea'].includes(b.kind));
}
/** Whether a drawn body has a docks quarter: a lake of water the author allowed docks on,
    or a painted coast (not a frozen or a molten sea). */
export function hasDocks(body){
 return body.kind==='sea'?!body.sea:body.docks===true&&!body.liquid;
}

/** A test of which of `rings` a point stands in: its index, or -1 on dry ground. */
export function waterTest(rings){
 const boxes=rings.map(r=>boxOf(r));
 return p=>{for(let k=0;k<rings.length;k++)if(inBox(p,boxes[k])&&insideRing(p,rings[k]))return k;return -1;};
}

/** `ring` grown out by `d` metres: each corner moved along its two sides' outward normals. */
export function offsetRing(ring,d){
 const n=ring.length;
 let s=0;
 for(let i=0;i<n;i++){const a=ring[i],b=ring[(i+1)%n];s+=a[0]*b[1]-b[0]*a[1];}
 const o=s>=0?1:-1,normals=[];
 for(let i=0;i<n;i++){
  const a=ring[i],b=ring[(i+1)%n],l=hyp(a,b)||1;
  normals.push([o*(b[1]-a[1])/l,-o*(b[0]-a[0])/l]);
 }
 return ring.map((p,i)=>{
  const m=normals[(i-1+n)%n],q=normals[i];
  let x=m[0]+q[0],y=m[1]+q[1];const l=Det.hypot(x,y)||1;x/=l;y/=l;
  // A sharp corner is moved out further, so both its sides keep `d` from the water.
  const k=Math.min(2,1/Math.max(.5,x*q[0]+y*q[1]));
  return [p[0]+x*d*k,p[1]+y*d*k];
 });
}

/* A polyline cut where it goes in and out of water: [{k, pts}], k the ring it is in (-1
   on dry ground), the shore points found to a few centimetres. */
function wetRuns(line,wetAt){
 const runs=[];
 let cur=null;
 const at=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
 for(let j=0;j<line.length;j++){
  if(j===0){cur={k:wetAt(line[0]),pts:[line[0]]};continue;}
  const a=line[j-1],b=line[j],n=Math.max(1,Math.ceil(hyp(a,b)/2));
  for(let s=1;s<=n;s++){
   const p=s===n?b:at(a,b,s/n),k=wetAt(p);
   if(k!==cur.k){
    // Where between the last sample and this one the shore lies.
    let lo=(s-1)/n,hi=s/n;
    for(let it=0;it<14;it++){const mid=(lo+hi)/2;if(wetAt(at(a,b,mid))===cur.k)lo=mid;else hi=mid;}
    const shore=at(a,b,(lo+hi)/2);
    cur.pts.push(shore);runs.push(cur);
    cur={k,pts:[shore]};
   }
   if(s===n)cur.pts.push(b);
  }
 }
 runs.push(cur);
 return runs.filter(r=>r.pts.length>=2&&lengthOf(r.pts)>.01);
}

/* The way round the water of `ring` from `a` to `b` (both on its shore), `d` out from it:
   the shorter way that stays dry, as the corners it turns, or null. */
function roundShore(ring,a,b,d,wetAt){
 const n=ring.length,O=offsetRing(ring,d);
 const nearest=p=>{let best=0,bd=Infinity;for(let i=0;i<n;i++){const v=segDist(p,ring[i],ring[(i+1)%n]);if(v<bd){bd=v;best=i;}}return best;};
 const ia=nearest(a),ib=nearest(b);
 const forward=[],backward=[];
 for(let i=(ia+1)%n,k=0;k<(ib-ia+n)%n;i=(i+1)%n,k++)forward.push(O[i]);
 for(let i=ia,k=0;k<(ia-ib+n)%n;i=(i-1+n)%n,k++)backward.push(O[i]);
 const dry=path=>path.length>0&&path.every((p,i)=>wetAt(p)<0&&(i===0||wetAt([(p[0]+path[i-1][0])/2,(p[1]+path[i-1][1])/2])<0));
 const ways=[forward,backward].filter(dry).sort((p,q)=>lengthOf([a,...p,b])-lengthOf([a,...q,b]));
 return ways[0]||null;
}

/* A chunk's rows written back, its buildings' anchors kept in step with them. */
function store(chunk,cls,rows){
 writeRows(chunk,cls,rows);
 if(cls!=='buildings')return;
 const anchors=chunk.extra.find(([name])=>name==='buildings.anchor')?.[2];
 if(anchors)for(let i=0;i<anchors.length;i++)anchors[i]=Number.parseInt(buildingPlace(chunk,i).anchor,16);
}

/**
 * Keep a chunk's streets and country roads off drawn standing water (`rings`, frame
 * metres). A crossing no longer than SHORE.bridge (SHORE.countryBridge on a country road)
 * becomes a bridge, a piece of street of its own; a wider one is led round the shore,
 * SHORE.kerb beyond the street's half-width, when the way round is no more than
 * SHORE.detour times as long and stays dry; otherwise the street stops at both shores. A
 * street that runs out into the water stops at its shore. The street keeps its serial
 * (its first piece does); the pieces it is cut into are new streets.
 * Returns {changed, detours: [{points, width}] (frame metres), bridges}.
 */
export function keepStreetsOffWater(chunk,rings){
 const out={changed:false,detours:[],bridges:0};
 if(!rings.length||!chunk.streets.count)return out;
 const [ox,oy]=chunk.origin,local=rings.map(r=>r.map(p=>[p[0]-ox,p[1]-oy]));
 const wetAt=waterTest(local),boxes=local.map(r=>boxOf(r));
 const roles=chunk.enums['streets.role']||[],classes=chunk.enums['streets.class']||[];
 const rows=rowsOf(chunk,'streets'),kept=[];
 for(const row of rows){
  const role=roles[row.cols.role];
  const box=boxOf(row.ring);
  if(role==='bridge'||!boxes.some(b=>meets(b,box))){kept.push(row);continue;}
  const runs=wetRuns(row.ring,wetAt);
  if(!runs.some(r=>r.k>=0)){kept.push(row);continue;}
  out.changed=true;
  const country=role==='approach'||classes[row.cols.class]==='trail';
  const most=country?SHORE.countryBridge:SHORE.bridge,half=Math.max(1,row.cols.width/2);
  const lines=[];
  let cur=null;
  runs.forEach((run,i)=>{
   if(run.k<0){if(cur)cur.push(...run.pts.slice(1));else cur=run.pts.slice();return;}
   // A street that runs out into the water ends at its shore.
   if(i===0||i===runs.length-1){if(cur)lines.push({pts:cur});cur=null;return;}
   const entry=run.pts[0],exit=run.pts.at(-1),span=lengthOf(run.pts);
   if(span<=most){
    if(cur)lines.push({pts:cur});
    lines.push({pts:[entry,exit],bridge:true});
    cur=[exit];
    return;
   }
   const way=roundShore(local[run.k],entry,exit,half+SHORE.kerb,wetAt);
   if(way&&cur&&lengthOf([entry,...way,exit])<=SHORE.detour*span){
    // Off the water before it turns: the street's last metres on the shore are dropped.
    while(cur.length>1&&hyp(cur.at(-1),entry)<half+SHORE.kerb&&wetAt(cur.at(-2))<0&&hyp(cur.at(-2),entry)<half+SHORE.kerb)cur.pop();
    cur.push(...way);
    // It goes on from the far corner of the way round (the next dry piece's first
    // point, at the water's edge, is not kept).
    out.detours.push({points:way.map(p=>[p[0]+ox,p[1]+oy]),width:row.cols.width});
    return;
   }
   if(cur)lines.push({pts:cur});
   cur=null;
  });
  if(cur)lines.push({pts:cur});
  let first=true;
  for(const line of lines){
   const pts=line.pts.filter((p,i,all)=>!i||hyp(p,all[i-1])>.05);
   if(pts.length<2||lengthOf(pts)<(line.bridge?1:3))continue;
   const cols={...row.cols};
   if(line.bridge){cols.role=codeOf(chunk,'streets.role','bridge');out.bridges++;}
   if(!first||line.bridge)cols.serial=chunk.next_serial.streets++;
   if(!line.bridge)first=false;
   kept.push({ring:pts.map(r2),cols,extra:{...row.extra}});
  }
 }
 if(out.changed)store(chunk,'streets',kept);
 return out;
}

/** Take down the buildings `test(ring)` (frame metres) says go, never a locked one
    (`locked(serial)`). Returns how many came down. */
export function dropBuildings(chunk,test,locked=()=>false){
 const rows=rowsOf(chunk,'buildings'),[ox,oy]=chunk.origin;
 const kept=rows.filter(row=>locked(row.cols.serial)||!test(row.ring.map(p=>[p[0]+ox,p[1]+oy])));
 if(kept.length===rows.length)return 0;
 store(chunk,'buildings',kept);
 return rows.length-kept.length;
}

/** Whether a building stands in drawn standing water: any corner, or its middle. */
export function wetFootprint(ring,wetAt){
 return wetAt(centreOf(ring))>=0||ring.some(p=>wetAt(p)>=0);
}

/* A street as streetClearance reads it. */
const asStreet=(points,width)=>({properties:{width},geometry:{coordinates:points}});

/**
 * The docks quarter of a drawn body (a lake with docks allowed, a painted coast) where
 * the town meets it. `near`: [{id, chunk, ward}] the decoded chunks round its shore
 * (`ward` the plan's district entry, with its boundary, or null for the network).
 * `wetAt(p)`: whether frame point p is in any water. Returns {district, quay (frame
 * points), streets: [serials], buildings: [serials], removed, touched: [chunk ids]} and
 * changes the chunks, or
 * null when no town stands near enough the water to keep docks.
 *
 * The quay runs along the shore SHORE.quayOff out from it, centred where most houses
 * stand within 70 m of it, as far as the built shore goes (at least 60 m, at most 40%
 * of the shore and 260 m); a lake out in the fields within 300 m of the town has a short
 * landing quay on its side nearest the houses. Warehouses, about one for every 45 m of
 * quay (one to five), stand behind it where no street, water or locked building is; the
 * houses under the quay and the warehouses come down; the blocks fronting it or whose
 * middle is within 70 m of it are docks, those the warehouses stand in stores.
 */
export function layDocks(body,near,{wetAt,locked=()=>false}){
 const ring=body.polygon,O=offsetRing(ring,SHORE.quayOff),n=O.length;
 const homes=[];
 for(const {chunk} of near)for(let i=0;i<chunk.buildings.count;i++)homes.push(centreOf(ringOf(chunk,'buildings',i)));
 if(!homes.length)return null;
 const cell=35,grid=new Map(),key=(x,y)=>`${x}|${y}`;
 for(const p of homes){const k=key(Math.floor(p[0]/cell),Math.floor(p[1]/cell));grid.set(k,(grid.get(k)||[]).concat([p]));}
 const within=(p,r)=>{
  let count=0;const cx=Math.floor(p[0]/cell),cy=Math.floor(p[1]/cell),k=Math.ceil(r/cell);
  for(let dy=-k;dy<=k;dy++)for(let dx=-k;dx<=k;dx++)for(const q of grid.get(key(cx+dx,cy+dy))||[])if(hyp(p,q)<=r)count++;
  return count;
 };
 const lake=waterTest([ring]);
 // A corner of the quay is good ground when it is dry and off the body's own water.
 const dry=p=>!wetAt(p)&&lake(p)<0;
 const built=O.map(p=>dry(p)?within(p,70):-1);
 let anchor=-1;
 for(let i=0;i<n;i++)if(built[i]>0&&(anchor<0||built[i]>built[anchor]))anchor=i;
 if(anchor<0){
  // Out in the fields: the corner nearest the town, within 300 m of a house.
  let best=300;
  for(let i=0;i<n;i++){if(built[i]<0)continue;for(const h of homes){const d=hyp(O[i],h);if(d<best){best=d;anchor=i;}}}
  if(anchor<0)return null;
 }
 const perimeter=lengthOf([...O,O[0]]),cap=Math.max(40,Math.min(260,perimeter*.4)),least=Math.min(60,cap);
 let lo=anchor,hi=anchor,length=0;
 for(let step=0;step<n-1&&length<cap;step++){
  const a=(lo-1+n)%n,b=(hi+1)%n;
  const ga=built[a]>=0?built[a]:-1,gb=built[b]>=0?built[b]:-1;
  if(ga<0&&gb<0)break;
  // Along the shore the town fronts first; on open shore only to the least length.
  if(Math.max(ga,gb)===0&&length>=least)break;
  if(gb>ga||gb===ga&&hyp(O[hi],O[b])<=hyp(O[lo],O[a])){length+=hyp(O[hi],O[b]);hi=b;}
  else{length+=hyp(O[lo],O[a]);lo=a;}
 }
 const quay=[];
 for(let i=lo;;i=(i+1)%n){quay.push(r2(O[i]));if(i===hi)break;}
 if(quay.length<2||lengthOf(quay)<20)return null;
 // The ward it belongs to: the one the quay's middle stands in, else the one with the
 // most houses by it.
 const middle=quay[Math.floor(quay.length/2)],wards=near.filter(x=>x.ward);
 let owner=wards.find(x=>Array.isArray(x.ward.boundary)&&insideRing(middle,x.ward.boundary));
 if(!owner){
  let most=-1;
  for(const x of wards){
   let count=0;
   for(let i=0;i<x.chunk.buildings.count;i++)if(lineDist(centreOf(ringOf(x.chunk,'buildings',i)),quay)<90)count++;
   if(count>most){most=count;owner=x;}
  }
 }
 if(!owner)return null;
 const quayStreet=asStreet(quay,SHORE.quayWidth);
 // Every street round it, as streetClearance reads them.
 const box=boxOf(quay,120),streets=[];
 for(const {chunk} of near)for(let i=0;i<chunk.streets.count;i++){
  const line=ringOf(chunk,'streets',i);
  if(meets(boxOf(line),box))streets.push(asStreet(line,chunk.streets.width[i]||5));
 }
 // Warehouses behind the quay, the long side along it.
 const total=lengthOf(quay),count=Math.max(1,Math.min(5,Math.round(total/45))),stores=[];
 const pointAt=s=>{
  for(let k=1;k<quay.length;k++){
   const l=hyp(quay[k-1],quay[k]);
   if(s<=l||k===quay.length-1){const t=l?Math.min(1,s/l):0;return {p:[quay[k-1][0]+(quay[k][0]-quay[k-1][0])*t,quay[k-1][1]+(quay[k][1]-quay[k-1][1])*t],u:[(quay[k][0]-quay[k-1][0])/(l||1),(quay[k][1]-quay[k-1][1])/(l||1)]};}
   s-=l;
  }
  return null;
 };
 const lockedRings=[];
 for(const {chunk} of near)for(let i=0;i<chunk.buildings.count;i++)if(locked(chunk,chunk.buildings.serial[i]))lockedRings.push(ringOf(chunk,'buildings',i));
 for(let k=0;k<count;k++){
  const at=pointAt((k+.5)*total/count);
  if(!at)continue;
  // The side away from the water.
  let nl=[-at.u[1],at.u[0]];
  if(lake([at.p[0]+nl[0]*(SHORE.quayOff+2),at.p[1]+nl[1]*(SHORE.quayOff+2)])>=0)nl=[-nl[0],-nl[1]];
  // Behind the quay, or behind a road along the shore behind it.
  for(const [L,D,more] of [[22,12,0],[22,12,7],[16,10,0],[16,10,7],[22,12,14],[11,8,0],[11,8,10]]){
   const back=SHORE.quayWidth/2+2+D/2+more,c=[at.p[0]+nl[0]*back,at.p[1]+nl[1]*back];
   const rect=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>r2([c[0]+at.u[0]*a*L/2+nl[0]*b*D/2,c[1]+at.u[1]*a*L/2+nl[1]*b*D/2]));
   if(![...rect,c].every(dry))continue;
   if(streets.some(s=>streetClearance(rect,s)<.5)||streetClearance(rect,quayStreet)<1)continue;
   if(stores.some(s=>ringsMeet(s,rect)||lineDist(c,s)<3)||lockedRings.some(r=>ringsMeet(r,rect)))continue;
   stores.push(rect);
   break;
  }
 }
 // What stands where the quay and its warehouses go comes down.
 let removed=0;
 const touched=new Set([owner.id]);
 for(const {id,chunk} of near){
  const gone=dropBuildings(chunk,r=>streetClearance(r,quayStreet)<.5||stores.some(s=>ringsMeet(s,r)),serial=>locked(chunk,serial));
  if(gone){removed+=gone;touched.add(id);}
 }
 const c=owner.chunk,[ox,oy]=c.origin,local=p=>[p[0]-ox,p[1]-oy];
 const streetRows=rowsOf(c,'streets'),serial=c.next_serial.streets++;
 const extra=cls=>Object.fromEntries(c.extra.filter(([name,,values])=>name.startsWith(cls+'.')&&values.length===c[cls].count).map(([name])=>[name,0]));
 streetRows.push({ring:quay.map(local),cols:{serial,class:codeOf(c,'streets.class','town'),role:codeOf(c,'streets.role','quay'),flags:0,width:SHORE.quayWidth},extra:extra('streets')});
 store(c,'streets',streetRows);
 const buildingRows=rowsOf(c,'buildings'),made=[];
 for(const rect of stores){
  const ring=rect.map(local),oriented=ringArea(ring)<0?[...ring].reverse():ring;
  const angle=Det.atan2(ring[1][1]-ring[0][1],ring[1][0]-ring[0][0]),row={ring:oriented,ranges:[rangeFor(oriented,angle)],
   cols:{serial:c.next_serial.buildings++,lot:NONE,kind:codeOf(c,'buildings.kind','warehouse'),storeys:2,roof:codeOf(c,'buildings.roof','gable'),material:0,angle},extra:extra('buildings')};
  if(c.enums['buildings.use']){
   row.extra['buildings.use']=codeOf(c,'buildings.use','warehouse');
   row.extra['buildings.trade']=codeOf(c,'buildings.trade','');
   row.extra['buildings.use_flags']=1;
  }
  buildingRows.push(row);made.push(row.cols.serial);
 }
 if(made.length)store(c,'buildings',buildingRows);
 // The blocks behind the quay are docks, those the warehouses stand in stores.
 if(c.blocks.count){
  const docks=codeOf(c,'blocks.ward','docks'),depot=codeOf(c,'blocks.ward','warehouse'),wards=c.enums['blocks.ward'];
  for(let i=0;i<c.blocks.count;i++){
   if(KEEP_WARDS.has(wards[c.blocks.ward[i]]))continue;
   const b=ringOf(c,'blocks',i),m=centreOf(b);
   // A block fronting the quay, or whose middle is near it.
   if(stores.some(s=>insideRing(centreOf(s),b)))c.blocks.ward[i]=depot;
   else if(lineDist(m,quay)<70||b.some(p=>lineDist(p,quay)<25))c.blocks.ward[i]=docks;
  }
 }
 return {district:owner.id,quay,streets:[serial],buildings:made,removed,touched:[...touched]};
}

/** Take a docks quarter (layDocks's record) back out of its chunk: its quay and its
    warehouses. Returns whether anything was there. */
export function removeDocks(chunk,entry){
 const streets=new Set(entry.streets||[]),buildings=new Set(entry.buildings||[]);
 const s=rowsOf(chunk,'streets'),b=rowsOf(chunk,'buildings');
 const ks=s.filter(r=>!streets.has(r.cols.serial)),kb=b.filter(r=>!buildings.has(r.cols.serial));
 if(ks.length!==s.length)store(chunk,'streets',ks);
 if(kb.length!==b.length)store(chunk,'buildings',kb);
 return ks.length!==s.length||kb.length!==b.length;
}

/** Whether a chunk still holds every street of a docks quarter. */
export function docksStand(chunk,entry){
 const have=new Set(chunk.streets.serial);
 return (entry.streets||[]).every(s=>have.has(s));
}
