/* SPDX-License-Identifier: MIT
 * CartoVox town workings (Delta V16): a mining town's workings on the slopes round it,
 * and a salt town's pans. (The mountains round an upland town are its ground:
 * cartovox-settlement-terrain.js uplandFlanks.)
 *
 * A town whose market sells what is dug (its recipe's goods: metals, coal, gems and the
 * like) has its workings round it (mineWorkings): adits driven into the slopes and shafts
 * with their headframes on level ground, each with its spoil heap and a track down to
 * the town; and where the goods are metals, an ore yard at the town's edge with a smelter
 * (iron, copper, tin, lead, zinc) or a stamp mill (silver, gold, quicksilver) beside it.
 * A town that sells salt has its salt pans: a block of shallow evaporating pans on level
 * ground, by the sea or a lake where it has one, with the salt house beside them; a town
 * by a salt flat (cartovox-city-terrain.js SALT_KIND) has them cut in the flat's crust at
 * its edge, the salt house on the shore beside them, whatever its market says.
 * Each working carries its name for the map ("Silver Adit", "Salt House": `labels`).
 * The workings are drawn from the document as it is (no saved data), as the fields are.
 */
import {LAYERS,hash32,seeded,mix,darker} from './cartovox-city-art-styles.js';
import {pointInRing,ringArea} from './cartovox-city-art-vegetation.js';

const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));

function segmentsOf(lines,closed){
 const out=[];
 for(const pts of lines){
  const n=pts.length,m=closed?n:n-1;
  for(let k=0;k<m;k++){const a=pts[k],b=pts[(k+1)%n];out.push(a[0],a[1],b[0],b[1]);}
 }
 return out;
}
/* The nearest of some segments to (x, y): {d, at} (metres, the point on them). */
function nearestOn(segs,x,y){
 let best=Infinity,at=null;
 for(let k=0;k<segs.length;k+=4){
  const ax=segs[k],ay=segs[k+1],dx=segs[k+2]-ax,dy=segs[k+3]-ay;
  const u=clamp(((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy||1),0,1),px=ax+u*dx,py=ay+u*dy,d=(x-px)**2+(y-py)**2;
  if(d<best){best=d;at=[px,py];}
 }
 return {d:Math.sqrt(best),at};
}

/* ---- the workings ------------------------------------------------------------- */

/* Goods a town's market sells that are dug out of the ground: the ores smelted, those
   crushed in a stamp mill, and the rest (coal, gems and minerals) only mined. */
const SMELTED=new Set(['iron','copper','tin','lead','zinc']);
const STAMPED=new Set(['silver','gold','bullion','mercury']);
const DUG=new Set(['coal','sulphur','alum','mica','saltpetre','rare_minerals','garnet','amethyst','turquoise','opal','jade','emerald','sapphire','ruby','diamond']);
/** What of a market's goods (recipe.settlement.goods) is won from the ground: {smelt,
    stamp, dug} mined, and `salt` from its pans. */
export function minedGoods(goods){
 const list=Array.isArray(goods)?goods.map(String):[];
 return {smelt:list.filter(g=>SMELTED.has(g)),stamp:list.filter(g=>STAMPED.has(g)),dug:list.filter(g=>DUG.has(g)),salt:list.includes('salt')};
}

/* A good's name on the map, where it is not the good's own word capitalised. */
const GOOD_NAME={bullion:'Gold',mercury:'Quicksilver',rare_minerals:'Mineral'};
const goodName=g=>GOOD_NAME[g]||g.charAt(0).toUpperCase()+g.slice(1).replace(/_/g,' ');

/* A salt flat within this far of the town's edge (metres) has its pans. */
const SALT_FLAT_REACH_M=700;

/* Grade (rise over run) from which a working is an adit driven into the hill, not a shaft. */
const ADIT_SLOPE=.1;
/* Grade over which a track zig-zags up rather than running straight. */
const TRACK_GRADE=.12;

/* A rectangle w by d centred at c, its w side along unit u. */
function rect(c,u,w,d){
 const v=[-u[1],u[0]],hw=w/2,hd=d/2;
 return [[c[0]-u[0]*hw-v[0]*hd,c[1]-u[1]*hw-v[1]*hd],[c[0]+u[0]*hw-v[0]*hd,c[1]+u[1]*hw-v[1]*hd],
  [c[0]+u[0]*hw+v[0]*hd,c[1]+u[1]*hw+v[1]*hd],[c[0]-u[0]*hw+v[0]*hd,c[1]-u[1]*hw+v[1]*hd]];
}
/* A heap of radius r round c, its edge wandering a little. */
function heap(c,r,rnd){
 const out=[];
 for(let k=0;k<12;k++){const a=k/12*2*Math.PI,q=r*(.82+.3*rnd());out.push([c[0]+Math.cos(a)*q,c[1]+Math.sin(a)*q]);}
 return out;
}
/* A spoil heap tipped downhill (unit `down`) from an adit's mouth at p: a tongue that
   widens to a rounded end. */
function tongue(p,down,len,w0,w1){
 const side=[-down[1],down[0]],end=[p[0]+down[0]*len,p[1]+down[1]*len],out=[];
 out.push([p[0]+side[0]*w0/2,p[1]+side[1]*w0/2]);
 for(let k=0;k<=8;k++){
  const a=-Math.PI/2+k/8*Math.PI,ca=Math.cos(a),sa=Math.sin(a);
  out.push([end[0]+side[0]*w1/2*-sa+down[0]*w1/2*ca,end[1]+side[1]*w1/2*-sa+down[1]*w1/2*ca]);
 }
 out.push([p[0]-side[0]*w0/2,p[1]-side[1]*w0/2]);
 return out;
}

/**
 * The workings round a mining town, or null for a town whose goods are not dug: {sites:
 * [{kind: 'adit'|'shaft', at, spoil (ring), buildings (rings), frame (segments, a
 * headframe's), mouth (segment, an adit's)}], yard ({ring, piles: [x, y, r, ...]}|null),
 * mills ([{kind: 'smelter'|'stamp', ring, chimney?, slag?}]), pans ({rings, house}|null,
 * a salt town's), tracks (polylines), box}.
 * `footprint` the town's built outline, `roads` its high roads out (polylines).
 */
export function mineWorkings(header,field,footprint,roads=[]){
 const s=header?.recipe?.settlement||{},goods=minedGoods(s.goods);
 const kinds=goods.smelt.length+goods.stamp.length+goods.dug.length;
 const rings=(footprint||[]).filter(r=>Array.isArray(r)&&r.length>=3);
 if(!rings.length||!field?.slopeAt)return null;
 // A salt flat beside the town is worked for its salt whatever the market lists.
 const edgeSegs=segmentsOf(rings,true);
 const flats=(field.salt||[]).filter(body=>body.polygon.some(p=>nearestOn(edgeSegs,p[0],p[1]).d<SALT_FLAT_REACH_M));
 if(!kinds&&!goods.salt&&!flats.length)return null;
 const salt=(header.seed>>>0)^0x3a1b,rnd=seeded(hash32(salt,7));
 const area=rings.reduce((sum,r)=>sum+ringArea(r),0),R=Math.sqrt(area/Math.PI)||200;
 const count=kinds?clamp(1+kinds,2,5)+(Number(s.population)>=5000?1:0):0;
 const reach=clamp(.6*R+180,220,520),apart=Math.max(70,reach*.3);
 const edge=edgeSegs,roadSegs=segmentsOf(roads.filter(l=>l.length>=2),false);
 const [ex,ey,ew,eh]=header.frame.extent,[fx,fy,fw,fh]=field.extent;
 const x0=Math.max(ex,fx)+40,y0=Math.max(ey,fy)+40,x1=Math.min(ex+ew,fx+fw)-40,y1=Math.min(ey+eh,fy+fh)-40;
 const inside=(x,y)=>rings.some(r=>pointInRing(x,y,r));
 const dryAround=(x,y,r)=>!field.isWet([x,y])&&[0,1,2,3,4,5].every(k=>!field.isWet([x+Math.cos(k*Math.PI/3)*r,y+Math.sin(k*Math.PI/3)*r]));
 const downhill=(x,y)=>{
  const e=6,gx=field.heightAt([x+e,y])-field.heightAt([x-e,y]),gy=field.heightAt([x,y+e])-field.heightAt([x,y-e]),l=Math.hypot(gx,gy);
  return l>1e-6?[-gx/l,-gy/l]:null;
 };
 // Candidates on a 10 m lattice in the band round the town: the steeper (an adit's
 // hillside) and the nearer the better.
 const STEP=10,found=[];
 for(let y=Math.ceil(y0/STEP)*STEP;y<=y1;y+=STEP)for(let x=Math.ceil(x0/STEP)*STEP;x<=x1;x+=STEP){
  if(inside(x,y))continue;
  const d=nearestOn(edge,x,y).d;
  if(d<45||d>reach)continue;
  if(roadSegs.length&&nearestOn(roadSegs,x,y).d<22)continue;
  if(!dryAround(x,y,18))continue;
  const slope=field.slopeAt([x,y]);
  const score=(slope>=ADIT_SLOPE?.6+Math.min(slope,.5):slope*2)-.5*d/reach+.2*(hash32(salt,x,y)&0xffff)/65536;
  found.push({x,y,slope,score});
 }
 found.sort((a,b)=>b.score-a.score||a.x-b.x||a.y-b.y);
 const chosen=[];
 for(const c of found){
  if(chosen.length>=count)break;
  if(chosen.some(o=>Math.hypot(o.x-c.x,o.y-c.y)<apart))continue;
  chosen.push(c);
 }
 if(!chosen.length&&!goods.salt&&!flats.length)return null;
 // The ore yard at the town's edge nearest the workings, on gentle dry ground.
 let yard=null,yardAt=null;const mills=[];
 if((goods.smelt.length||goods.stamp.length)&&chosen.length){
  const mx=chosen.reduce((sum,c)=>sum+c.x,0)/chosen.length,my=chosen.reduce((sum,c)=>sum+c.y,0)/chosen.length;
  const spots=[];
  for(let k=0;k<edge.length;k+=4)for(const t of [0,.5]){
   const px=edge[k]+(edge[k+2]-edge[k])*t,py=edge[k+1]+(edge[k+3]-edge[k+1])*t;
   spots.push({p:[px,py],tan:[edge[k+2]-edge[k],edge[k+3]-edge[k+1]],d:Math.hypot(px-mx,py-my)});
  }
  spots.sort((a,b)=>a.d-b.d);
  for(const spot of spots.slice(0,80)){
   const l=Math.hypot(spot.tan[0],spot.tan[1]);
   if(l<1e-6)continue;
   const u=[spot.tan[0]/l,spot.tan[1]/l];
   // Outward: the side of the edge away from the town.
   let o=[-u[1],u[0]];
   if(inside(spot.p[0]+o[0]*6,spot.p[1]+o[1]*6))o=[-o[0],-o[1]];
   const c=[spot.p[0]+o[0]*26,spot.p[1]+o[1]*26];
   const ring=rect(c,u,34,22);
   if(ring.some(p=>inside(p[0],p[1])||p[0]<x0||p[0]>x1||p[1]<y0||p[1]>y1)||!dryAround(c[0],c[1],24)||field.slopeAt(c)>.2)continue;
   if(roadSegs.length&&nearestOn(roadSegs,c[0],c[1]).d<20)continue;
   const piles=[];
   for(let k=0;k<5;k++){const q=[c[0]+u[0]*(-12+k*6)+o[0]*(rnd()*8-4),c[1]+u[1]*(-12+k*6)+o[1]*(rnd()*8-4)];piles.push(q[0],q[1],2.2+rnd()*1.4);}
   yard={ring,piles};yardAt={c,u,o,gate:spot.p};
   // The smelter on one side of the yard, its chimney and its slag tipped beyond; a
   // stamp mill on the other side for the precious ores.
   if(goods.smelt.length){
    const m=[c[0]+u[0]*29,c[1]+u[1]*29];
    mills.push({kind:'smelter',ring:rect(m,u,18,11),chimney:[m[0]+u[0]*7+o[0]*3,m[1]+u[1]*7+o[1]*3,1.6],
     slag:heap([m[0]+u[0]*6+o[0]*16,m[1]+u[1]*6+o[1]*16],7,rnd)});
   }
   if(goods.stamp.length){
    const m=[c[0]-u[0]*27,c[1]-u[1]*27];
    mills.push({kind:'stamp',ring:rect(m,u,15,11)});
   }
   break;
  }
 }
 const target=yardAt?[yardAt.c[0]+yardAt.o[0]*11,yardAt.c[1]+yardAt.o[1]*11]:null;
 // A walled town is reached through its gates, where its roads go out: a track run to the
 // foot of its wall led nowhere.
 const walled=(header.plan?.walls||[]).length>0&&roadSegs.length>0;
 const allSegs=walled?roadSegs:[...edge,...roadSegs];
 const sites=[],tracks=[],labels=[];
 // Each working is named for what it digs, the goods taken in turn: Silver Adit, Iron Shaft.
 const dugGoods=[...goods.stamp,...goods.smelt,...goods.dug];
 for(const c of chosen){
  if(yardAt&&Math.hypot(c.x-yardAt.c[0],c.y-yardAt.c[1])<60)continue;
  const good=dugGoods.length?goodName(dugGoods[sites.length%dugGoods.length]):null;
  const p=[c.x,c.y],u=(hash32(salt,c.x,c.y,9)&0xffff)/65536;
  const down=downhill(c.x,c.y)||[Math.cos(u*2*Math.PI),Math.sin(u*2*Math.PI)],side=[-down[1],down[0]];
  if(c.slope>=ADIT_SLOPE){
   // An adit: its mouth in the hillside, the spoil tipped downhill from it, a hut beside.
   const len=14+10*u;
   sites.push({kind:'adit',at:p,spoil:tongue([p[0]+down[0]*3,p[1]+down[1]*3],down,len,5,10+6*u),
    mouth:[p[0]-side[0]*2.2,p[1]-side[1]*2.2,p[0]+side[0]*2.2,p[1]+side[1]*2.2],
    buildings:[rect([p[0]+side[0]*10,p[1]+side[1]*10],side,6,4)],frame:[]});
  }else{
   // A shaft: its headframe over it, the winding house beside, the spoil heaped by it.
   const h=[p[0]+side[0]*9,p[1]+side[1]*9],head=rect(p,side,5,5);
   sites.push({kind:'shaft',at:p,spoil:heap([p[0]+down[0]*15,p[1]+down[1]*15],9+4*u,rnd),
    buildings:[head,rect(h,side,9,6)],frame:[head[0][0],head[0][1],head[2][0],head[2][1],head[1][0],head[1][1],head[3][0],head[3][1]]});
  }
  // A track from the working down to the yard, or, where the yard is across the town or
  // much further off, to the nearest road or edge of the town.
  const near=nearestOn(allSegs,c.x,c.y);
  const crosses=q=>{const L=Math.hypot(q[0]-p[0],q[1]-p[1]);for(let t=10;t<L-10;t+=10)if(inside(p[0]+(q[0]-p[0])*t/L,p[1]+(q[1]-p[1])*t/L))return true;return false;};
  const to=target&&Math.hypot(target[0]-p[0],target[1]-p[1])<1.8*near.d+60&&!crosses(target)?target:near.at;
  tracks.push(crosses(to)?roundTown(rings,p,to,field):trackLine(field,p,to));
  const site=sites.at(-1);
  site.name=`${good?good+' ':''}${site.kind==='adit'?'Adit':'Shaft'}`;
  // A second working of the same name is the newer.
  if(labels.some(l=>l.text===site.name))site.name=`New ${site.name}`;
  labels.push({text:site.name,at:site.at,kind:site.kind});
 }
 if(yardAt){
  const back=[yardAt.c[0]-yardAt.o[0]*11,yardAt.c[1]-yardAt.o[1]*11];
  tracks.push([back,walled?nearestOn(allSegs,back[0],back[1]).at:yardAt.gate]);
 }
 const taken=[...chosen,...(yardAt?[{x:yardAt.c[0],y:yardAt.c[1]}]:[])];
 const pans=flats.length?flatPans({field,flats,inside,edge,roadSegs,bounds:[x0,y0,x1,y1],salt,taken})
  ||(goods.salt?saltPans({field,rings,inside,edge,roadSegs,reach,bounds:[x0,y0,x1,y1],salt,taken}):null)
  :goods.salt?saltPans({field,rings,inside,edge,roadSegs,reach,bounds:[x0,y0,x1,y1],salt,taken}):null;
 for(const m of mills)labels.push({text:m.kind==='smelter'?'Smelter':'Stamp Mill',at:centreOf(m.ring),kind:m.kind});
 if(pans){
  labels.push({text:'Salt House',at:centreOf(pans.house),kind:'salt-house'},{text:'Salt Pans',at:centreOf(pans.rings.flat()),kind:'salt-pans'});
  const door=pans.door,near=nearestOn(allSegs,door[0],door[1]);
  const crosses=q=>{const L=Math.hypot(q[0]-door[0],q[1]-door[1]);for(let t=10;t<L-10;t+=10)if(inside(door[0]+(q[0]-door[0])*t/L,door[1]+(q[1]-door[1])*t/L))return true;return false;};
  tracks.push(crosses(near.at)?roundTown(rings,door,near.at,field):trackLine(field,door,near.at));
 }
 if(!sites.length&&!yard&&!pans)return null;
 let bx0=Infinity,by0=Infinity,bx1=-Infinity,by1=-Infinity;
 const grow=pts=>{for(const q of pts){bx0=Math.min(bx0,q[0]);by0=Math.min(by0,q[1]);bx1=Math.max(bx1,q[0]);by1=Math.max(by1,q[1]);}};
 for(const site of sites){grow(site.spoil);site.buildings.forEach(grow);}
 if(yard)grow(yard.ring);
 for(const m of mills){grow(m.ring);if(m.slag)grow(m.slag);}
 if(pans){pans.rings.forEach(grow);grow(pans.house);}
 tracks.forEach(grow);
 return {sites,yard,mills,pans,tracks,labels,box:[bx0-10,by0-10,bx1+10,by1+10]};
}

const centreOf=pts=>[pts.reduce((sum,p)=>sum+p[0],0)/pts.length,pts.reduce((sum,p)=>sum+p[1],0)/pts.length];

/* A town's pans on the salt flat beside it: a block of 3 by 4 pans cut in the crust just
   inside the flat's edge, their long side along it, the salt house on dry ground at the
   shore behind them; at the stretch of shore nearest the town that holds them clear of its
   roads and other workings (`taken`). {rings, house, door} or null. */
function flatPans({field,flats,inside,edge,roadSegs,bounds:[x0,y0,x1,y1],salt,taken}){
 const PAN_W=18,PAN_D=12,GAP=3,COLS=4,ROWS=3,W=COLS*PAN_W+(COLS-1)*GAP,D=ROWS*PAN_D+(ROWS-1)*GAP;
 const onFlat=p=>flats.some(body=>pointInRing(p[0],p[1],body.polygon));
 const shore=p=>!onFlat(p)&&!field.isWet(p)&&!inside(p[0],p[1]);
 const spots=[];
 for(const body of flats){
  const ring=body.polygon,n=ring.length;
  for(let k=0;k<n;k++){
   const a=ring[k],b=ring[(k+1)%n],L=Math.hypot(b[0]-a[0],b[1]-a[1]);
   if(L<1e-6)continue;
   const v=[(b[0]-a[0])/L,(b[1]-a[1])/L];
   for(let t=0;t<L;t+=15){
    const p=[a[0]+v[0]*t,a[1]+v[1]*t];
    // Inward: the side of the edge that is the flat.
    let u=[-v[1],v[0]];
    if(!onFlat([p[0]+u[0]*4,p[1]+u[1]*4]))u=[-u[0],-u[1]];
    if(!onFlat([p[0]+u[0]*4,p[1]+u[1]*4]))continue;
    const d=nearestOn(edge,p[0],p[1]).d;
    spots.push({p,u,v,d,score:d+40*(hash32(salt,Math.round(p[0]),Math.round(p[1]),11)&0xffff)/65536});
   }
  }
 }
 spots.sort((a,b)=>a.score-b.score||a.p[0]-b.p[0]||a.p[1]-b.p[1]);
 for(const {p,u,v} of spots.slice(0,300)){
  const c=[p[0]+u[0]*(D/2+5),p[1]+u[1]*(D/2+5)];
  if(c[0]<x0||c[0]>x1||c[1]<y0||c[1]>y1)continue;
  if(taken.some(o=>Math.hypot(o.x-c[0],o.y-c[1])<90))continue;
  const block=rect(c,v,W,D);
  if(!block.every(q=>onFlat(q)&&!field.isWet(q)))continue;
  if(roadSegs.length&&block.some(q=>nearestOn(roadSegs,q[0],q[1]).d<12))continue;
  const h=[p[0]-u[0]*9,p[1]-u[1]*9],house=rect(h,v,14,8);
  if(!house.every(shore))continue;
  if(roadSegs.length&&nearestOn(roadSegs,h[0],h[1]).d<10)continue;
  const out=[];
  for(let i=0;i<COLS;i++)for(let j=0;j<ROWS;j++){
   const along=-W/2+PAN_W/2+i*(PAN_W+GAP),across=-D/2+PAN_D/2+j*(PAN_D+GAP);
   out.push(rect([c[0]+v[0]*along+u[0]*across,c[1]+v[1]*along+u[1]*across],v,PAN_W,PAN_D));
  }
  return {rings:out,house,door:[h[0]-u[0]*6,h[1]-u[1]*6],flat:true};
 }
 return null;
}

/* A salt town's pans: a block of 3 by 4 pans (18 by 12 m, 3 m bunds between) on level dry
   ground in the band round the town, as near standing water (a salt lake's or the sea's
   shore) as it can be, clear of the town, its roads and its other workings (`taken`).
   {rings, house, door} or null. */
function saltPans({field,rings,inside,edge,roadSegs,reach,bounds:[x0,y0,x1,y1],salt,taken}){
 let cx=0,cy=0,n=0;
 for(const r of rings)for(const p of r){cx+=p[0];cy+=p[1];n++;}
 cx/=n;cy/=n;
 const PAN_W=18,PAN_D=12,GAP=3,COLS=4,ROWS=3,W=COLS*PAN_W+(COLS-1)*GAP,D=ROWS*PAN_D+(ROWS-1)*GAP;
 const wetWithin=(x,y)=>{for(const r of [30,60,100,150])for(let k=0;k<8;k++)if(field.isWet([x+Math.cos(k*Math.PI/4)*r,y+Math.sin(k*Math.PI/4)*r]))return r;return Infinity;};
 const STEP=15,found=[];
 for(let y=Math.ceil(y0/STEP)*STEP;y<=y1;y+=STEP)for(let x=Math.ceil(x0/STEP)*STEP;x<=x1;x+=STEP){
  if(inside(x,y)||field.isWet([x,y]))continue;
  const d=nearestOn(edge,x,y).d;
  if(d<60||d>reach)continue;
  if(field.slopeAt([x,y])>.04)continue;
  if(roadSegs.length&&nearestOn(roadSegs,x,y).d<40)continue;
  if(taken.some(c=>Math.hypot(c.x-x,c.y-y)<110))continue;
  const w=wetWithin(x,y);
  found.push({x,y,d,score:(w<Infinity?1.2-w/150:0)-.5*d/reach+.1*(hash32(salt,x,y,5)&0xffff)/65536});
 }
 found.sort((a,b)=>b.score-a.score||a.x-b.x||a.y-b.y);
 for(const c of found.slice(0,200)){
  // The block's long side faces the town.
  const l=Math.hypot(c.x-cx,c.y-cy)||1,u=[(c.x-cx)/l,(c.y-cy)/l],v=[-u[1],u[0]];
  const block=rect([c.x,c.y],v,W,D);
  if(block.some(p=>inside(p[0],p[1])||field.isWet(p)||p[0]<x0||p[0]>x1||p[1]<y0||p[1]>y1))continue;
  if(roadSegs.length&&block.some(p=>nearestOn(roadSegs,p[0],p[1]).d<12))continue;
  const out=[];
  for(let i=0;i<COLS;i++)for(let j=0;j<ROWS;j++){
   const along=-W/2+PAN_W/2+i*(PAN_W+GAP),across=-D/2+PAN_D/2+j*(PAN_D+GAP);
   out.push(rect([c.x+v[0]*along+u[0]*across,c.y+v[1]*along+u[1]*across],v,PAN_W,PAN_D));
  }
  // The salt house on the town's side of the pans, where the salt is boiled and stored.
  const h=[c.x-u[0]*(D/2+9),c.y-u[1]*(D/2+9)];
  return {rings:out,house:rect(h,v,14,8),door:[h[0]-u[0]*6,h[1]-u[1]*6]};
 }
 return null;
}

/* A track from p to q that would cross the town goes round it instead, a little way out
   from its edge (`rings`, the town's outline): along the shorter way round its outline. */
function roundTown(rings,p,q,field){
 const near=(ring,x)=>{let best=0,d=Infinity;ring.forEach((v,k)=>{const e=Math.hypot(v[0]-x[0],v[1]-x[1]);if(e<d){d=e;best=k;}});return {k:best,d};};
 const ring=rings.reduce((a,b)=>near(b,p).d<near(a,p).d?b:a);
 let cx=0,cy=0;for(const v of ring){cx+=v[0]/ring.length;cy+=v[1]/ring.length;}
 const out=k=>{const v=ring[k],l=Math.hypot(v[0]-cx,v[1]-cy)||1;return [v[0]+(v[0]-cx)/l*20,v[1]+(v[1]-cy)/l*20];};
 const a=near(ring,p).k,b=near(ring,q).k,n=ring.length;
 const forward=(b-a+n)%n,step=forward<=n-forward?1:-1,count=Math.min(forward,n-forward),path=[];
 for(let i=0;i<=count;i++)path.push(out((a+step*i+n)%n));
 return [...trackLine(field,p,path[0]),...path.slice(1),q];
}

/* A track from a working at p to q: straight where the climb is gentle, else zig-zagging
   across the slope in legs no steeper than about TRACK_GRADE. */
function trackLine(field,p,q){
 const L=Math.hypot(q[0]-p[0],q[1]-p[1]);
 if(L<1)return [p,q];
 const grade=Math.abs(field.heightAt(q)-field.heightAt(p))/L;
 if(grade<=TRACK_GRADE)return [p,q];
 const n=Math.min(6,Math.ceil(grade/.08)),u=[(q[0]-p[0])/L,(q[1]-p[1])/L],v=[-u[1],u[0]],off=Math.min(22,L/n*.5),out=[p];
 for(let k=1;k<n;k++){const t=k/n,w=off*(k%2?1:-1);out.push([p[0]+u[0]*L*t+v[0]*w,p[1]+u[1]*L*t+v[1]*w]);}
 out.push(q);
 return out;
}

const meets=(a,b)=>a[0]<=b[2]&&a[2]>=b[0]&&a[1]<=b[3]&&a[3]>=b[1];
const closedRing=ring=>[...ring,ring[0]];

/* ---- the fair field ----------------------------------------------------------- */

/* A fair field's size along and across its road (metres), and how far from the town's
   edge it may lie. */
const FAIR_LONG=150,FAIR_WIDE=95,FAIR_NEAR=30,FAIR_FAR=260;

/**
 * A market town where three roads or more meet holds its fair outside its edge: a fair
 * field beside the busiest-looking road out, open grass with rows of booths along its
 * sides and pens for the beasts at its far end, its long side on the road. Drawn from the
 * document as the workings are (no saved data). {ring, booths (rings), pens (rings), at,
 * box} or null. `blocked(x, y)` says where the country's trees stand.
 * Walk: a crossroads fair town of 3,000 had no ground for its fair at all.
 */
export function fairField(header,field,footprint,roads=[],blocked=()=>false){
 const s=header?.recipe?.settlement||{};
 const ways=(Array.isArray(s.roadBearings)?s.roadBearings:[]).filter(Number.isFinite).length;
 if(!s.trade||ways<3||!field?.slopeAt)return null;
 const rings=(footprint||[]).filter(r=>Array.isArray(r)&&r.length>=3);
 if(!rings.length)return null;
 const edge=segmentsOf(rings,true),lines=roads.filter(l=>l.length>=2),roadSegs=segmentsOf(lines,false);
 const inside=(x,y)=>rings.some(r=>pointInRing(x,y,r));
 const [ex,ey,ew,eh]=header.frame.extent;
 const clear=p=>p[0]>ex+20&&p[0]<ex+ew-20&&p[1]>ey+20&&p[1]<ey+eh-20&&!inside(p[0],p[1])&&!field.isWet(p)&&!field.isSalt?.(p)&&field.slopeAt(p)<=.06&&!blocked(p[0],p[1]);
 const found=[];
 for(const line of lines)for(let k=1;k<line.length;k++){
  const a=line[k-1],b=line[k],L=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(L<1e-6)continue;
  const u=[(b[0]-a[0])/L,(b[1]-a[1])/L];
  for(let t=0;t<L;t+=20){
   const p=[a[0]+u[0]*t,a[1]+u[1]*t],d=nearestOn(edge,p[0],p[1]).d;
   if(d<FAIR_NEAR+FAIR_LONG/2||d>FAIR_FAR+FAIR_LONG/2||inside(p[0],p[1]))continue;
   for(const side of [1,-1]){
    const v=[-u[1]*side,u[0]*side],c=[p[0]+v[0]*(FAIR_WIDE/2+10),p[1]+v[1]*(FAIR_WIDE/2+10)];
    found.push({c,u,v,score:d+(hash32(header.seed>>>0,Math.round(c[0]),Math.round(c[1]),17)&0xff)/8});
   }
  }
 }
 found.sort((p,q)=>p.score-q.score||p.c[0]-q.c[0]||p.c[1]-q.c[1]);
 for(const {c,u,v} of found.slice(0,400)){
  const ring=rect(c,u,FAIR_LONG,FAIR_WIDE);
  const probe=[...ring,c,...ring.map(q=>[(q[0]+c[0])/2,(q[1]+c[1])/2])];
  if(!probe.every(clear))continue;
  if(ring.some(q=>nearestOn(roadSegs,q[0],q[1]).d<6)||nearestOn(roadSegs,c[0],c[1]).d<FAIR_WIDE/2)continue;
  // Booths in a row down each long side, facing the green; pens at the end away from the town.
  const booths=[];
  for(const side of [1,-1])for(let i=0;i<11;i++){
   const along=-FAIR_LONG/2+14+i*11,across=side*(FAIR_WIDE/2-7);
   booths.push(rect([c[0]+u[0]*along+v[0]*across,c[1]+u[1]*along+v[1]*across],u,8,5));
  }
  const toTown=nearestOn(edge,c[0],c[1]).at,away=(toTown[0]-c[0])*u[0]+(toTown[1]-c[1])*u[1]>0?-1:1,pens=[];
  for(let j=-2;j<=2;j++)pens.push(rect([c[0]+u[0]*away*(FAIR_LONG/2-12)+v[0]*j*14,c[1]+u[1]*away*(FAIR_LONG/2-12)+v[1]*j*14],u,12,11));
  const xs=ring.map(q=>q[0]),ys=ring.map(q=>q[1]);
  return {ring,booths,pens,at:c,box:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)]};
 }
 return null;
}

/** The drawing operations for a fair field inside `box`: its grass, and close up its booths and pens. */
export function fairOps(fair,style,lod,box){
 if(!fair||!meets(fair.box,box))return [];
 const green=mix(style.land,style.green||style.tree,.35),ops=[];
 ops.push({layer:LAYERS.blocks,kind:'polygons',fill:green,stroke:mix(green,style.ink,.3),width:.8,minPx:.4,group:'fair',source:{rings:[fair.ring]}});
 if(lod==='overview')return ops;
 ops.push({layer:LAYERS.buildings,kind:'polygons',fill:mix(style.roof,'#e9dcc0',.55),stroke:style.ink,width:.35,minPx:.3,group:'fair',source:{rings:fair.booths}});
 ops.push({layer:LAYERS.blockDetail,kind:'polygons',stroke:mix(style.hedge||style.ink,style.ink,.4),width:.6,minPx:.4,group:'fair',source:{rings:fair.pens}});
 return ops;
}

/**
 * A town's workings (mineWorkings) as GeoJSON features in frame metres: each adit or
 * shaft (a point, with its name), its spoil heap and buildings, the ore yard, the smelter
 * and the stamp mill, the salt pans and the salt house, and the tracks, each with its
 * `kind` and `id`. Those that meet `box` only.
 */
export function worksFeatures(works,box){
 if(!works||!meets(works.box,box))return [];
 const out=[],near=pts=>{let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;for(const p of pts){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}return meets([x0,y0,x1,y1],box);};
 const polygon=(ring,properties)=>{if(near(ring))out.push({type:'Feature',geometry:{type:'Polygon',coordinates:[closedRing(ring)]},properties});};
 works.sites.forEach((site,k)=>{
  const id=`works:${site.kind}:${k}`;
  if(near([site.at]))out.push({type:'Feature',geometry:{type:'Point',coordinates:site.at},properties:{kind:site.kind==='adit'?'mine_adit':'mine_shaft',id,...(site.name?{name:site.name}:{})}});
  polygon(site.spoil,{kind:'spoil_heap',id:`${id}:spoil`});
  site.buildings.forEach((ring,j)=>polygon(ring,{kind:j===0&&site.kind==='shaft'?'headframe':'mine_building',id:`${id}:building:${j}`}));
 });
 if(works.yard)polygon(works.yard.ring,{kind:'ore_yard',id:'works:yard'});
 works.mills.forEach((m,k)=>{
  polygon(m.ring,{kind:m.kind==='smelter'?'smelter':'stamp_mill',id:`works:${m.kind}:${k}`,name:m.kind==='smelter'?'Smelter':'Stamp Mill'});
  if(m.slag)polygon(m.slag,{kind:'slag_heap',id:`works:${m.kind}:${k}:slag`});
 });
 if(works.pans){
  works.pans.rings.forEach((ring,k)=>polygon(ring,{kind:'salt_pan',id:`works:salt-pan:${k}`}));
  polygon(works.pans.house,{kind:'salt_house',id:'works:salt-house',name:'Salt House'});
 }
 works.tracks.forEach((line,k)=>{if(near(line))out.push({type:'Feature',geometry:{type:'LineString',coordinates:line},properties:{kind:'track',id:`works:track:${k}`}});});
 return out;
}

/** The drawing operations for a town's workings (mineWorkings) inside `box`. From afar
    only their heaps, yard and tracks; close up their buildings, headframes and adits' mouths. */
export function mineOps(works,style,lod,box){
 if(!works||!meets(works.box,box))return [];
 // One group in a vector drawing (cartovox-city-art-svg.js): the workings.
 return workingsOps(works,style,lod).map(op=>({...op,group:'workings'}));
}
function workingsOps(works,style,lod){
 const ops=[],overview=lod==='overview';
 const spoil=mix(style.land,'#8b8072',.55),slag=mix(style.ink,'#3c3833',.5);
 if(works.tracks.length){
  const source={rings:works.tracks};
  ops.push({layer:LAYERS.streetCasing,kind:'lines',stroke:mix(style.track,style.ink,.45),width:3.6,minPx:overview?2.4:1.3,cap:'round',alpha:.45,source});
  ops.push({layer:LAYERS.streets,kind:'lines',stroke:style.track,width:2.4,minPx:overview?1.6:.9,cap:'round',alpha:.95,source});
 }
 const heaps=works.sites.map(site=>site.spoil);
 if(heaps.length){
  ops.push({layer:LAYERS.blocks,kind:'polygons',fill:spoil,legend:'mines',source:{rings:heaps}});
  ops.push({layer:LAYERS.blocks,kind:'polygons',stroke:darker(spoil,.3),width:.6,minPx:.4,alpha:.7,source:{rings:heaps}});
 }
 const slags=works.mills.filter(m=>m.slag).map(m=>m.slag);
 if(slags.length)ops.push({layer:LAYERS.blocks,kind:'polygons',fill:slag,source:{rings:slags}});
 if(works.pans){
  // Brine drying white in its pans, between their earthen bunds.
  ops.push({layer:LAYERS.blocks,kind:'polygons',fill:mix(style.waterLight,'#ffffff',.55),stroke:style.bank,width:1.2,minPx:.4,legend:'saltpans',source:{rings:works.pans.rings}});
 }
 if(works.yard){
  ops.push({layer:LAYERS.blocks,kind:'polygons',fill:mix(style.road,style.land,.4),stroke:style.roadEdge,width:.6,minPx:.4,legend:'mines',source:{rings:[works.yard.ring]}});
  if(!overview)ops.push({layer:LAYERS.blockDetail,kind:'circles',fill:mix('#7d6b58',style.land,.3),source:{points:Float32Array.from(works.yard.piles)}});
 }
 if(overview)return ops;
 const roofs=[...works.sites.flatMap(site=>site.buildings),...works.mills.map(m=>m.ring),...(works.pans?[works.pans.house]:[])];
 if(roofs.length)ops.push({layer:LAYERS.buildings,kind:'polygons',fill:darker(style.roof,.12),stroke:style.ink,width:.4,minPx:.4,source:{rings:roofs}});
 const frames=works.sites.flatMap(site=>site.frame);
 if(frames.length)ops.push({layer:LAYERS.roofDetail,kind:'lines',stroke:style.ink,width:.5,minPx:.5,source:{segments:Float32Array.from(frames)}});
 const mouths=works.sites.filter(site=>site.mouth).flatMap(site=>site.mouth);
 if(mouths.length)ops.push({layer:LAYERS.roofDetail,kind:'lines',stroke:style.ink,width:1.8,minPx:1.2,cap:'round',source:{segments:Float32Array.from(mouths)}});
 const chimneys=works.mills.filter(m=>m.chimney).flatMap(m=>m.chimney);
 if(chimneys.length)ops.push({layer:LAYERS.roofDetail,kind:'circles',fill:style.ink,source:{points:Float32Array.from(chimneys)}});
 return ops;
}
