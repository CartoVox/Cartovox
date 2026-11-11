/* SPDX-License-Identifier: MIT. CartoVox castles, October 2026.
 *
 * A castle is planned from its defences inward, the way one was built: the circuit of
 * its curtain first, towers where the runs turn and at bowshot along them, the gate
 * where the road comes in, the ditch or moat outside, and only then the buildings of the
 * baileys, set against the inside of the wall with the courtyard left open.
 *
 * Four kinds, each to the sizes real castles had (metres):
 *  - motte: an earth mound about 50-70 m across at its foot with a timber keep on top,
 *    its own ditch, and one palisaded bailey of about 220-270 m round;
 *  - keep: a stone keep of 20-26 m inside one curtain of about 270-330 m;
 *  - concentric: an inner curtain of about 210-240 m inside an outer one of about
 *    360-390 m, a donjon in the inner ward and a barbican before the outer gate;
 *  - spur: a long ward along a ridge (about 340-430 m round), cut in two by a cross wall,
 *    the keep at the neck where the ridge joins higher ground, a ditch across the neck.
 *
 * Everything is built in the castle's own frame, gate toward +x, and turned and moved
 * into the sheet by `planCastle`. Nothing here draws or decides where the castle stands;
 * the settlement planner (cartovox-settlement.js) does that.
 */
import {convexHull,pointInRing,ringsOverlap,shoelace,distToSegment} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

export const CASTLE_STYLES=['motte','keep','concentric','spur'];
export const CASTLE_MOATS=['none','dry','wet'];

/**
 * Which planner draws a recipe: 'village', 'city', or 'castle' for a castle standing
 * alone. A castle with a village or town below its walls is drawn by the planner its
 * population chooses, as an automatic plan is.
 */
export function plannerKind(recipe){
 const engine=recipe?.engine,population=Number(recipe?.settlement?.population);
 if(engine==='castle'&&recipe.castle?.town===false)return 'castle';
 if(engine==='village')return 'village';
 if(engine==='city')return 'city';
 if(engine==='auto'||engine==='castle')return population<=1000?'village':'city';
 return 'city';
}
export const villagePlan=recipe=>plannerKind(recipe)==='village';
/** A hamlet: a village of fewer than a hundred people, a cluster of farmsteads with no
    church or green of its own. */
export const hamletPlan=recipe=>villagePlan(recipe)&&Number(recipe?.settlement?.population)<100;
/** People to a hamlet's farmstead: a farming household with its servants and labourers. */
export const FARMSTEAD_PEOPLE=7;

/** The castle a recipe asks for, with its choices still 'auto' where it left them; null for none. */
export function castleRequest(recipe){
 if(recipe?.engine==='castle'){const c=recipe.castle||{};return {style:c.style||'auto',moat:c.moat||'auto',town:c.town!==false,lord:false};}
 if(recipe?.settlement?.castle)return {style:'auto',moat:'auto',town:true,lord:true};
 return null;
}

/**
 * The style and moat an 'auto' choice comes to. A lord's castle is the size of the
 * place it holds: a motte over a hamlet, a stone keep over a town, a concentric castle
 * over a city. A castle of its own takes the high ground's style where the ground is
 * steep, otherwise one the seed chooses.
 */
export function resolveCastle(request,{population=400,relief=0,water=false,seed=0}={}){
 const rng=random(seed^0x0ca571e);
 let style=request.style;
 if(!CASTLE_STYLES.includes(style)){
  if(request.lord)style=population<400?'motte':population<6000?'keep':'concentric';
  else style=relief>300?'spur':['keep','concentric','motte','keep'][Math.floor(rng()*4)];
 }
 let moat=request.moat;
 if(!CASTLE_MOATS.includes(moat))moat=style==='motte'||style==='spur'?'dry':water||style==='concentric'?'wet':rng()<.5?'dry':'none';
 return {style,moat};
}

const round=n=>Math.round(n*1000)/1000;
function random(seed){let a=(seed^0x6d2b79f5)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}
const unit=(x,y)=>{const l=Det.hypot(x,y)||1;return [x/l,y/l];};
/** A w by h rectangle about (cx, cy), its w side along `angle`; corners in ring order. */
function rect(cx,cy,w,h,angle=0){const c=Det.cos(angle),s=Det.sin(angle);return [[-w/2,-h/2],[w/2,-h/2],[w/2,h/2],[-w/2,h/2]].map(([x,y])=>[cx+x*c-y*s,cy+x*s+y*c]);}
function circle(cx,cy,r,count=12){return Array.from({length:count},(_,i)=>[cx+Det.cos(i/count*Math.PI*2)*r,cy+Det.sin(i/count*Math.PI*2)*r]);}

/**
 * A convex ring moved out by `d` (in by a negative `d`): each side shifted along its
 * outward normal and its neighbours met again. Castle circuits are convex by
 * construction (they are hulls), so the sides keep their order.
 */
export function offsetConvex(ring,d){
 const n=ring.length,sign=shoelace(ring)>0?1:-1,lines=[];
 for(let i=0;i<n;i++){
  const a=ring[i],b=ring[(i+1)%n],[ux,uy]=unit(b[0]-a[0],b[1]-a[1]),nx=uy*sign,ny=-ux*sign;
  lines.push({p:[a[0]+nx*d,a[1]+ny*d],u:[ux,uy]});
 }
 return lines.map((line,i)=>{
  const prev=lines[(i-1+n)%n],den=prev.u[0]*line.u[1]-prev.u[1]*line.u[0];
  if(Math.abs(den)<1e-9)return line.p;
  const t=((line.p[0]-prev.p[0])*line.u[1]-(line.p[1]-prev.p[1])*line.u[0])/den;
  return [prev.p[0]+prev.u[0]*t,prev.p[1]+prev.u[1]*t];
 });
}

/** The ring turned so that the side crossing the +x axis runs from its last point to its first. */
function frontFirst(ring){
 for(let i=0;i<ring.length;i++){
  const p=ring[i],q=ring[(i+1)%ring.length];
  if((p[1]<0)===(q[1]<0))continue;
  const x=p[0]+(q[0]-p[0])*p[1]/(p[1]-q[1]);
  if(x>0)return [...ring.slice(i+1),...ring.slice(0,i+1)];
 }
 return ring;
}

/* A D-shaped wall tower at `at` on a curtain whose outward side is `out`: a circle of
   radius r pushed out a third of its radius, cut flat across behind the wall's line. */
function dTower(at,out,r){
 const c=[at[0]+out[0]*r*.35,at[1]+out[1]*r*.35],a=Det.atan2(out[1],out[0]),half=1.9897,pts=[];
 for(let k=0;k<=10;k++){const t=a-half+2*half*k/10;pts.push([c[0]+Det.cos(t)*r,c[1]+Det.sin(t)*r]);}
 return pts;
}

/** A jittered n-sided circuit on an a by b ellipse, convex, front side first. */
function circuit(rng,a,b,n,jitter){
 const pts=[];
 for(let k=0;k<n;k++){const t=Math.PI/n+2*Math.PI*k/n,f=1+(rng()-.5)*jitter;pts.push([Det.cos(t)*a*f,Det.sin(t)*b*f]);}
 return frontFirst(convexHull(pts));
}

/** Where the front side (last point to first) crosses the +x axis, with its direction. */
function frontGate(ring){
 const p=ring.at(-1),q=ring[0],t=p[1]/(p[1]-q[1]),at=[p[0]+(q[0]-p[0])*t,0];
 const e=unit(q[0]-p[0],q[1]-p[1]);let out=[e[1],-e[0]];if(out[0]<0)out=[-out[0],-out[1]];
 return {at,e,out,length:Det.hypot(q[0]-p[0],q[1]-p[1])};
}

/**
 * Everything of one circuit: its curtain (open only across the gatehouse), towers at
 * its corners and along its long runs, the gatehouse and the passage through it.
 */
function defences(ring,{wall,towerR,spacing,gateW,gateD,name,role,material,height,props}){
 const g=frontGate(ring),parts=[],gap=gateW/2-1;
 const centre=[g.at[0]+g.out[0]*gateD*.15,g.at[1]+g.out[1]*gateD*.15];
 const angle=Det.atan2(g.out[1],g.out[0])-Math.PI/2;
 const gatehouse=rect(centre[0],centre[1],gateW,gateD,angle);
 const outer=[centre[0]+g.out[0]*(gateD/2+.3),centre[1]+g.out[1]*(gateD/2+.3)],inner=[centre[0]-g.out[0]*gateD/2,centre[1]-g.out[1]*gateD/2];
 const curtain=[[g.at[0]+g.e[0]*gap,g.at[1]+g.e[1]*gap],...ring,[g.at[0]-g.e[0]*gap,g.at[1]-g.e[1]*gap]];
 const length=ring.reduce((sum,p,i)=>{const q=ring[(i+1)%ring.length];return sum+Det.hypot(q[0]-p[0],q[1]-p[1]);},0);
 parts.push({kind:'wall',line:curtain,props:{...props,castle_part:role==='palisade'?'palisade':'curtain',role:role==='palisade'?'palisade':'curtain-wall',name,width:wall,thickness_m:wall,height_m:height,circuit_m:Math.round(length),material,
  notes:role==='palisade'?'A timber palisade on a bank, broken only at its gate.':'The curtain wall, closed all round and broken only by its gatehouse.'}});
 // Towers where the runs turn, and along any run longer than a bowshot's flanking reach.
 const towers=[],clearOfGate=q=>Det.hypot(q[0]-g.at[0],q[1]-g.at[1])>gateW/2+towerR+1.5;
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],l=Det.hypot(b[0]-a[0],b[1]-a[1]),m=Math.floor(l/spacing);
  if(clearOfGate(a))towers.push(a);
  for(let j=1;j<=m;j++){const t=j/(m+1),q=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];if(clearOfGate(q)&&towers.every(o=>Det.hypot(o[0]-q[0],o[1]-q[1])>towerR*2.6))towers.push(q);}
 }
 // A stone wall's towers are D-shaped: round to the field, flat to the ward, standing out
 // from the curtain so their archers could shoot along it. A palisade's are timber.
 const middle=ring.reduce((m,p)=>[m[0]+p[0]/ring.length,m[1]+p[1]/ring.length],[0,0]);
 const towerRing=t=>role==='palisade'?circle(t[0],t[1],towerR,8):dTower(t,unit(t[0]-middle[0],t[1]-middle[1]),towerR);
 for(const t of towers)parts.push({kind:'tower',polygon:towerRing(t),props:{...props,castle_part:'tower',role:role==='palisade'?'palisade-tower':'wall-tower',name:role==='palisade'?'Timber tower':'Wall tower',height_m:height+(role==='palisade'?3:6),diameter_m:towerR*2,material}});
 // A stone gatehouse is a passage between two drum towers standing out before the gate.
 if(role!=='palisade'){
  const r=gateW*.24,across=gateW/2-r*.3,ahead=gateD/2+r*.1;
  for(const side of [-1,1]){
   const c=[centre[0]+g.e[0]*across*side+g.out[0]*ahead,centre[1]+g.e[1]*across*side+g.out[1]*ahead];
   parts.push({kind:'tower',polygon:circle(c[0],c[1],r,12),props:{...props,castle_part:'gate-tower',role:'gate-tower',name:'Gate tower',height_m:height+6,diameter_m:round(r*2),material}});
  }
 }
 parts.push({kind:'gatehouse',polygon:gatehouse,props:{...props,castle_part:'gatehouse',asset:'gatehouse',angle,name:role==='palisade'?'Gate tower':'Gatehouse',width_m:gateW,depth_m:gateD,height_m:height+(role==='palisade'?2:5),material,notes:'The way in: a passage between two towers, closed by gates and a portcullis.'}});
 parts.push({kind:'gate',polygon:rect(centre[0],centre[1],Math.min(4,gateW*.3),gateD+1,angle),props:{...props,castle_part:'gate-passage',role:'castle-gate',name:'Gate passage'}});
 return {parts,gatehouse,outer,inner,gate:g,towers};
}

/**
 * The moat or ditch round a circuit, as a closed line, and the drawbridge over it at
 * the gate where there is water or a ditch to cross. `berm` is the level ground left
 * between the wall's foot and the ditch.
 */
function ditch(ring,{wet,width,berm,props,gate,from}){
 const line=offsetConvex(ring,berm+width/2);
 const parts=[{kind:'moat',line:[...line,line[0]],props:{...props,castle_part:'moat',wet,width,width_m:width,depth_m:wet?3:4,name:wet?'Moat':'Dry ditch',notes:wet?'A water-filled moat round the walls.':'A dry ditch round the walls, its spoil thrown up as a bank.'}}];
 const reach=berm+width+1.5,end=[gate.at[0]+gate.out[0]*reach,gate.at[1]+gate.out[1]*reach];
 parts.push({kind:'bridge',line:[from,end],props:{...props,castle_part:'drawbridge',role:'drawbridge',class:'drawbridge',width:4,name:'Drawbridge',span_m:round(Det.hypot(end[0]-from[0],end[1]-from[1])),notes:'A timber bridge over the ditch, its last span raised from the gatehouse.'}});
 return {parts,outer:end,edge:offsetConvex(ring,berm+width)};
}

/* The buildings of a bailey, in the order they are given room. Sizes are the building's
   length along the wall and its depth into the courtyard. */
const BUILDINGS={
 hall:{kind:'hall',asset:'hall',name:'Great hall',size:[24,11],notes:'The lord’s hall, where the household ate and the court sat.'},
 chapel:{kind:'chapel',asset:'chapel',name:'Chapel',size:[13,8],notes:'The castle’s chapel.'},
 kitchen:{kind:'kitchen',asset:'kitchen',name:'Kitchens',size:[12,9],notes:'Kitchens and bakehouse, set against the wall beside the hall.'},
 stable:{kind:'stable',asset:'stable',name:'Stables',size:[22,8],notes:'Stalls for the garrison’s horses, with a hayloft over them.'},
 barracks:{kind:'barracks',asset:'barracks',name:'Barracks',size:[20,9],notes:'Lodging for the garrison.'},
 smithy:{kind:'forge',asset:'forge',name:'Smithy',size:[10,8],notes:'The castle’s smithy and armoury.'},
 granary:{kind:'granary',asset:'granary',name:'Granary and storehouse',size:[14,9],notes:'Grain and stores against a siege.'},
 garden:{kind:'garden',asset:'garden',name:'Gardens',size:[16,10],notes:'Kitchen and herb gardens inside the walls.'},
};

/**
 * Room against the inside of a ward's wall for each building asked for, its back to the
 * wall and its front to the courtyard. A building that finds no room is left out, rather
 * than squeezed over a tower or into the courtyard's middle.
 */
function bailey(rng,ring,{wall,asks,obstacles,ward,props,scale=1,back=true}){
 const usable=offsetConvex(ring,-(wall/2+.8)),placed=[],out=[];
 const sides=usable.map((a,i)=>{const b=usable[(i+1)%usable.length];return {a,b,mid:[(a[0]+b[0])/2,(a[1]+b[1])/2],length:Det.hypot(b[0]-a[0],b[1]-a[1])};});
 // The hall faces the gate across the courtyard; the rest go round from there.
 const order=sides.map((s,i)=>i).sort((i,j)=>back?sides[i].mid[0]-sides[j].mid[0]:sides[j].mid[0]-sides[i].mid[0]);
 const fits=(poly,room)=>poly.every(p=>pointInRing(p,usable))&&![...obstacles,...placed].some(o=>ringsOverlap(o,room));
 for(const ask of asks){
  const spec=BUILDINGS[ask],jitter=.92+rng()*.16;
  let found=null,w0=0,d0=0;
  // A smaller building where the full-sized one finds no room between the towers.
  for(const shrink of [1,.85,.72,.6]){if(found)break;[w0,d0]=spec.size.map(v=>v*scale*jitter*shrink);
  for(const i of order){
   const s=sides[i];if(s.length<w0+2)continue;
   const u=unit(s.b[0]-s.a[0],s.b[1]-s.a[1]),sign=shoelace(usable)>0?1:-1,inward=[-u[1]*sign,u[0]*sign];
   for(let k=0;k<=60&&!found;k++){
    const shift=(k%2?1:-1)*Math.ceil(k/2),along=s.length/2+shift;
    if(along-w0/2<1||along+w0/2>s.length-1)continue;
    const c=[s.a[0]+u[0]*along+inward[0]*d0/2,s.a[1]+u[1]*along+inward[1]*d0/2],angle=Det.atan2(u[1],u[0]);
    const poly=rect(c[0],c[1],w0,d0,angle),room=rect(c[0],c[1],w0+2,d0+2,angle);
    if(fits(poly,room))found={poly,angle};
   }
   if(found)break;
  }}
  if(!found)continue;
  placed.push(found.poly);
  out.push({kind:spec.kind,polygon:found.poly,props:{...props,castle_part:ask,castle_ward:ward,asset:spec.asset,angle:round(found.angle),name:spec.name,length_m:round(w0),depth_m:round(d0),notes:spec.notes,
   ...(ask==='barracks'?{garrison:Math.round(w0*d0/9)}:{}),...(ask==='stable'?{stalls:Math.max(4,Math.round(w0/2.4))}:{}),...(ask==='granary'?{capacity_t:Math.round(w0*d0*.5)}:{})}});
 }
 return {parts:out,placed};
}

/** A free-standing well in the courtyard, clear of everything else in it. */
function courtyardWell(ring,{obstacles,ward,props}){
 const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]),cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
 for(let k=0;k<80;k++){
  const a=k*2.39996,r=Math.sqrt(k)*3.2,p=[cx+Det.cos(a)*r,cy+Det.sin(a)*r],poly=rect(p[0],p[1],4.5,4.5);
  if(!poly.every(q=>pointInRing(q,ring))||obstacles.some(o=>ringsOverlap(o,rect(p[0],p[1],7,7))))continue;
  return {kind:'well',polygon:poly,props:{...props,castle_part:'well',castle_ward:ward,asset:'well',angle:0,name:'Castle well',notes:'The castle’s own well, sunk to hold out a siege.'}};
 }
 return null;
}
/** A path across a courtyard, and the strip it keeps clear of buildings. */
function walk(from,to,props,name='Bailey path'){
 // A few decimetres short of the faces at either end, so it meets them and never enters.
 const d=Det.hypot(to[0]-from[0],to[1]-from[1])||1,u=[(to[0]-from[0])/d,(to[1]-from[1])/d];
 const a=[from[0]+u[0]*.3,from[1]+u[1]*.3],b=[to[0]-u[0]*.3,to[1]-u[1]*.3];
 const l=Det.hypot(b[0]-a[0],b[1]-a[1]),angle=Det.atan2(b[1]-a[1],b[0]-a[0]);
 return {part:{kind:'road',line:[a,b],props:{...props,castle_part:'bailey-path',class:'lane',role:'bailey-path',width:3,name}},clear:rect((a[0]+b[0])/2,(a[1]+b[1])/2,Math.max(1,l-1),5,angle)};
}
/*
 * The outline of a stone keep `w` by `h` about (cx, cy): a great square tower with a
 * turret clasping each corner, standing out from both faces (the way the Norman keeps
 * were built), rather than a plain box. Turrets are a fifth of a side across and stand
 * not quite half their width proud.
 */
function turretedKeep(cx,cy,w,h){
 const t=Math.min(w,h)*.22,p=t*.45,X=w/2,H=h/2,q=t-p;
 const local=[
  [X-q,-H],[X-q,-H-p],[X+p,-H-p],[X+p,-H+q],[X,-H+q],
  [X,H-q],[X+p,H-q],[X+p,H+p],[X-q,H+p],[X-q,H],
  [-X+q,H],[-X+q,H+p],[-X-p,H+p],[-X-p,H-q],[-X,H-q],
  [-X,-H+q],[-X-p,-H+q],[-X-p,-H-p],[-X+q,-H-p],[-X+q,-H],
 ];
 return local.map(([x,y])=>[cx+x,cy+y]);
}

/**
 * The keep. `form`: 'turreted', a square keep with corner turrets; 'round', the
 * cylindrical great tower of a concentric castle's inner ward. A timber keep stays a
 * plain square tower on its motte.
 */
function keepPart(at,size,{props,material,ward,asset,form='turreted'}){
 const timber=asset==='timberkeep';
 const poly=timber?rect(at[0],at[1],size,size,0):form==='round'?circle(at[0],at[1],size/2,20):turretedKeep(at[0],at[1],size,size*.92);
 return {kind:'keep',polygon:poly,props:{...props,castle_part:'keep',castle_ward:ward,asset,angle:0,name:timber?'Timber keep':form==='round'?'Great tower':'Keep',side_m:round(size),height_m:timber?12:Math.round(size*1.1),storeys:timber?3:4,material,
  ...(timber?{}:{form}),
  notes:timber?'A timber tower on the motte’s summit, the last refuge.':form==='round'?'A round great tower, with no corner to undermine: the lord’s lodging and the last stronghold.':'The great tower: the lord’s lodging and the castle’s last stronghold, a turret clasping each corner.'}};
}

function planKeep(rng,{wet,moat,props,k=1}){
 const a=(48+rng()*14)*k,b=(38+rng()*10)*k,ring=circuit(rng,a,b,8,.12);
 const d=defences(ring,{wall:3,towerR:5,spacing:45,gateW:16,gateD:13,name:'Curtain wall',role:'curtain',material:'stone',height:10,props});
 const parts=[...d.parts],wards=[{role:'inner-bailey',ring}];
 let outer=d.outer,edge=offsetConvex(ring,4);
 if(moat!=='none'){const m=ditch(ring,{wet,width:wet?12:9,berm:10,props,gate:d.gate,from:d.outer});parts.push(...m.parts);outer=m.outer;edge=m.edge;}
 const xs=ring.map(p=>p[0]),size=(20+rng()*6)*Math.max(.8,k),keepAt=[Math.min(...xs)+1.5+size/2+7,0];
 const keep=keepPart(keepAt,size,{props,material:'stone',ward:'inner',asset:'keep'});
 const path=walk(d.inner,[keepAt[0]+size/2,0],props);
 const obstacles=[...d.towers.map(t=>circle(t[0],t[1],5.5,12)),d.gatehouse,rect(keepAt[0],keepAt[1],size+6,size+6),path.clear];
 const yard=bailey(rng,ring,{wall:3,asks:['hall','kitchen','chapel','stable','barracks','smithy','granary','garden'],obstacles,ward:'inner',props});
 const well=courtyardWell(ring,{obstacles:[...obstacles,...yard.placed],ward:'inner',props});
 parts.push(keep,path.part,...yard.parts,...(well?[well]:[]));
 return {parts,wards,outer,edge,keep:keep.polygon};
}

function planConcentric(rng,{wet,moat,props,k=1}){
 const inner=circuit(rng,(41+rng()*6)*k,(35+rng()*5)*k,8,.08),outerRing=frontFirst(offsetConvex(inner,24));
 const din=defences(inner,{wall:3.5,towerR:6,spacing:40,gateW:15,gateD:13,name:'Inner curtain',role:'curtain',material:'stone',height:13,props});
 const dout=defences(outerRing,{wall:2.5,towerR:4.5,spacing:50,gateW:14,gateD:11,name:'Outer curtain',role:'curtain',material:'stone',height:8,props});
 const parts=[...dout.parts,...din.parts],wards=[{role:'outer-bailey',ring:outerRing},{role:'inner-bailey',ring:inner}];
 const g=dout.gate;
 let gateFace=dout.outer,edge=offsetConvex(outerRing,4);
 const berm=10,width=wet?12:9;
 if(moat!=='none'){const m=ditch(outerRing,{wet,width,berm,props,gate:g,from:dout.outer});parts.push(...m.parts.filter(p=>p.kind==='moat'));edge=m.edge;}
 // The barbican stands before the outer gate (beyond the moat where there is one), its
 // flanking walls running back to the gatehouse; the drawbridge crosses between them.
 const reach=moat!=='none'?berm+width+1.5:Det.hypot(dout.outer[0]-g.at[0],dout.outer[1]-g.at[1])+6;
 const bd=10,bw=13,bc=[g.at[0]+g.out[0]*(reach+bd/2),g.at[1]+g.out[1]*(reach+bd/2)],angle=Det.atan2(g.out[1],g.out[0])-Math.PI/2;
 const barbican=rect(bc[0],bc[1],bw,bd,angle),bInner=[bc[0]-g.out[0]*bd/2,bc[1]-g.out[1]*bd/2],bOuter=[bc[0]+g.out[0]*(bd/2+.3),bc[1]+g.out[1]*(bd/2+.3)];
 parts.push({kind:'gatehouse',polygon:barbican,props:{...props,castle_part:'barbican',role:'barbican',asset:'gatehouse',angle,name:'Barbican',width_m:bw,depth_m:bd,height_m:9,material:'stone',notes:'An outwork before the gate, so an attacker is held in its passage under fire.'}});
 parts.push({kind:'gate',polygon:rect(bc[0],bc[1],4,bd+1,angle),props:{...props,castle_part:'gate-passage',role:'castle-gate',name:'Barbican passage'}});
 if(moat!=='none')parts.push({kind:'bridge',line:[dout.outer,bInner],props:{...props,castle_part:'drawbridge',role:'drawbridge',class:'drawbridge',width:4,name:'Drawbridge',span_m:round(Det.hypot(bInner[0]-dout.outer[0],bInner[1]-dout.outer[1])),notes:'A timber bridge from the barbican over the moat, its last span raised from the gatehouse.'}});
 for(const side of [-1,1]){
  // Each flanking wall runs to the gatehouse's outer corner on its own side.
  const half=bw/2-1,from=[bInner[0]+g.e[0]*half*side,bInner[1]+g.e[1]*half*side];
  const corner=[dout.gatehouse[2],dout.gatehouse[3]].sort((u,v)=>Det.hypot(u[0]-from[0],u[1]-from[1])-Det.hypot(v[0]-from[0],v[1]-from[1]))[0];
  parts.push({kind:'wall',line:[from,corner],props:{...props,castle_part:'barbican-wall',role:'barbican-wall',name:'Barbican wall',width:2,thickness_m:2,height_m:7,material:'stone'}});
 }
 gateFace=bOuter;
 edge=convexHull([...edge,...barbican]);
 const xs=inner.map(p=>p[0]),size=18+rng()*4,keepAt=[Math.min(...xs)+1.75+size/2+6,0];
 const keep=keepPart(keepAt,size,{props,material:'stone',ward:'inner',asset:'keep',form:'round'});
 const outerPath=walk(dout.inner,din.outer,props,'Outer bailey path'),innerPath=walk(din.inner,[keepAt[0]+size/2,0],props,'Inner bailey path');
 const innerBlock=offsetConvex(inner,6.5);
 const innerObstacles=[...din.towers.map(t=>circle(t[0],t[1],6.5,12)),din.gatehouse,rect(keepAt[0],keepAt[1],size+6,size+6),innerPath.clear];
 const innerYard=bailey(rng,inner,{wall:3.5,asks:['hall','kitchen','chapel'],obstacles:innerObstacles,ward:'inner',props});
 const well=courtyardWell(inner,{obstacles:[...innerObstacles,...innerYard.placed],ward:'inner',props});
 const outerObstacles=[...dout.towers.map(t=>circle(t[0],t[1],5,12)),dout.gatehouse,innerBlock,din.gatehouse,outerPath.clear];
 const outerYard=bailey(rng,outerRing,{wall:2.5,asks:['stable','barracks','smithy','granary','garden'],obstacles:outerObstacles,ward:'outer',props,back:false});
 parts.push(keep,outerPath.part,innerPath.part,...innerYard.parts,...(well?[well]:[]),...outerYard.parts);
 return {parts,wards,outer:gateFace,edge,keep:keep.polygon};
}

function planMotte(rng,{wet,moat,props,k=1}){
 const base=(26+rng()*6)*k,top=12.5*k,ditchW=8,mc=[0,0];
 const a=(40+rng()*10)*k,b=(28+rng()*6)*k,shift=base+ditchW+3+a;
 const ring=circuit(rng,a,b,7,.1).map(([x,y])=>[x+shift,y]);
 const d=defences(ring,{wall:1.5,towerR:3,spacing:45,gateW:10,gateD:8,name:'Palisade',role:'palisade',material:'timber',height:5,props});
 const parts=[];
 // The mound, its ditch, and the palisade round its summit with a gap where the bridge lands.
 parts.push({kind:'motte',polygon:circle(mc[0],mc[1],base,28),props:{...props,castle_part:'motte',role:'motte',name:'Motte',diameter_m:round(base*2),summit_m:round(top*2),height_m:Math.round(base*.4),notes:'An earth mound raised from its own ditch, the keep on its summit.'}});
 const ditchR=base+ditchW/2;
 parts.push({kind:'moat',line:[...circle(mc[0],mc[1],ditchR,28),[mc[0]+ditchR,mc[1]]],props:{...props,castle_part:'moat',role:'motte-ditch',wet,width:ditchW,width_m:ditchW,depth_m:wet?2.5:3.5,name:wet?'Motte moat':'Motte ditch',notes:'The ditch the motte was dug from.'}});
 const gapA=Det.asin(2.5/top);
 const summit=Array.from({length:15},(_,i)=>{const t=gapA+(Math.PI*2-2*gapA)*i/14;return [mc[0]+Det.cos(t)*top,mc[1]+Det.sin(t)*top];});
 parts.push({kind:'wall',line:summit,props:{...props,castle_part:'palisade',role:'palisade',name:'Summit palisade',width:1.2,thickness_m:1.2,height_m:4,material:'timber'}});
 parts.push({kind:'gate',polygon:rect(mc[0]+top,mc[1],5.6,4,Math.PI/2),props:{...props,castle_part:'gate-passage',role:'castle-gate',name:'Summit gate'}});
 const keep=keepPart([mc[0]-1,mc[1]],15*k,{props,material:'timber',ward:'inner',asset:'timberkeep'});
 parts.push(keep);
 // The bailey's palisade, its gate toward the approach and a postern toward the motte.
 parts.push(...d.parts);
 const xs=ring.map(p=>p[0]),back=Math.min(...xs);
 const backSide=ring.map((p,i)=>[p,ring[(i+1)%ring.length]]).find(([p,q])=>(p[1]<0)!==(q[1]<0)&&p[0]+q[0]<shift*2);
 const postern=backSide?[backSide[0][0]+(backSide[1][0]-backSide[0][0])*backSide[0][1]/(backSide[0][1]-backSide[1][1]),0]:[back,0];
 // The palisade is cut at the postern: split its one line in two.
 const curtain=parts.find(p=>p.props.castle_part==='palisade'&&p.line.length>3);
 const cut=curtain.line.findIndex(p=>p===backSide?.[1]);
 if(cut>0){
  const head=curtain.line.slice(0,cut),tail=curtain.line.slice(cut);
  const pu=unit(backSide[1][0]-backSide[0][0],backSide[1][1]-backSide[0][1]);
  head.push([postern[0]-pu[0]*1.6,postern[1]-pu[1]*1.6]);tail.unshift([postern[0]+pu[0]*1.6,postern[1]+pu[1]*1.6]);
  curtain.line=head;parts.push({...curtain,line:tail,props:{...curtain.props}});
 }
 parts.push({kind:'gate',polygon:rect(postern[0],postern[1],3.4,3,Math.PI/2),props:{...props,castle_part:'postern',role:'castle-gate',name:'Postern'}});
 parts.push({kind:'bridge',line:[[postern[0]-.5,0],[mc[0]+top,0]],props:{...props,castle_part:'motte-bridge',role:'drawbridge',class:'drawbridge',width:3,name:'Motte bridge',span_m:round(postern[0]-top),notes:'A timber bridge climbing from the bailey over the ditch to the motte’s summit.'}});
 let outer=d.outer,edge=convexHull([...offsetConvex(ring,4),...circle(mc[0],mc[1],base+ditchW+2,16)]);
 if(moat!=='none'){
  // The bailey's ditch runs into the motte's: the stretch of it inside the motte ditch's
  // ring is not dug twice, so the line stops where it meets that ditch.
  const m=ditch(ring,{wet,width:7,berm:8,props,gate:d.gate,from:d.outer}),loop=m.parts[0].line.slice(0,-1),dense=[];
  for(let i=0;i<loop.length;i++){const p=loop[i],q=loop[(i+1)%loop.length],k=Math.max(1,Math.ceil(Det.hypot(q[0]-p[0],q[1]-p[1])/3));for(let j=0;j<k;j++)dense.push([p[0]+(q[0]-p[0])*j/k,p[1]+(q[1]-p[1])*j/k]);}
  const clear=p=>Det.hypot(p[0]-mc[0],p[1]-mc[1])>ditchR,start=dense.findIndex((p,i)=>clear(p)&&!clear(dense[(i-1+dense.length)%dense.length]));
  m.parts[0].line=start<0?[...loop,loop[0]]:[...dense.slice(start),...dense.slice(0,start)].filter(clear);
  parts.push(...m.parts);outer=m.outer;edge=convexHull([...m.edge,...edge]);
 }
 const path=walk(d.inner,[postern[0]+.5,0],props);
 const obstacles=[...d.towers.map(t=>circle(t[0],t[1],3.5,8)),d.gatehouse,path.clear,rect(postern[0]+3,0,6,6)];
 const yard=bailey(rng,ring,{wall:1.5,asks:['hall','kitchen','chapel','stable','barracks','smithy','granary','garden'],obstacles,ward:'outer',props,scale:.82,back:false});
 const well=courtyardWell(ring,{obstacles:[...obstacles,...yard.placed],ward:'outer',props});
 parts.push(path.part,...yard.parts,...(well?[well]:[]));
 return {parts,wards:[{role:'inner-bailey',ring:circle(mc[0],mc[1],top,16)},{role:'outer-bailey',ring}],outer,edge,keep:keep.polygon};
}

function planSpur(rng,{moat,props,k=1}){
 // A ridge narrowing toward its tip (+x, where the gate is); its neck at -x.
 const a=(70+rng()*20)*k,b0=(28+rng()*6)*k,n=5,pts=[];
 for(let k=0;k<=n;k++){const x=-a+2*a*k/n,b=b0*(1-.35*(x+a)/(2*a))*(1+(rng()-.5)*.12);pts.push([x,-b],[x,b]);}
 const ring=frontFirst(convexHull(pts.map(([x,y],i)=>i<2?[x,y*.85]:i>=pts.length-2?[x+4,y*.55]:[x,y])));
 const d=defences(ring,{wall:3,towerR:5,spacing:45,gateW:14,gateD:12,name:'Curtain wall',role:'curtain',material:'stone',height:9,props});
 const parts=[...d.parts];
 // The cross wall between the outer ward and the inner ward at the neck, with its own gate.
 const cutX=-a*.2,hits=[];
 for(let i=0;i<ring.length;i++){const p=ring[i],q=ring[(i+1)%ring.length];if((p[0]<cutX)!==(q[0]<cutX)){const t=(cutX-p[0])/(q[0]-p[0]);hits.push([cutX,p[1]+(q[1]-p[1])*t]);}}
 hits.sort((u,v)=>u[1]-v[1]);
 const [top,bottom]=[hits[0],hits.at(-1)],gw=11,gd=10;
 parts.push({kind:'wall',line:[top,[cutX,-gw/2+1]],props:{...props,castle_part:'cross-wall',role:'cross-wall',name:'Cross wall',width:3,thickness_m:3,height_m:10,material:'stone'}});
 parts.push({kind:'wall',line:[[cutX,gw/2-1],bottom],props:{...props,castle_part:'cross-wall',role:'cross-wall',name:'Cross wall',width:3,thickness_m:3,height_m:10,material:'stone'}});
 const innerGate=rect(cutX,0,gw,gd,Math.PI/2);
 parts.push({kind:'gatehouse',polygon:innerGate,props:{...props,castle_part:'gatehouse',role:'inner-gatehouse',asset:'gatehouse',angle:round(Math.PI/2),name:'Inner gatehouse',width_m:gw,depth_m:gd,height_m:13,material:'stone'}});
 parts.push({kind:'gate',polygon:rect(cutX,0,3.5,gd+1,Math.PI/2),props:{...props,castle_part:'gate-passage',role:'castle-gate',name:'Inner gate passage'}});
 const [outerWard,innerWard]=[ring.filter(p=>p[0]>=cutX),ring.filter(p=>p[0]<=cutX)].map((side,k)=>frontFirst(convexHull([...side,top,bottom].map(p=>[p[0],p[1]])))) ;
 const xs=ring.map(p=>p[0]),size=19+rng()*5,keepAt=[Math.min(...xs)+1.5+size/2+5,0];
 const keep=keepPart(keepAt,size,{props,material:'stone',ward:'inner',asset:'keep'});
 const outerPath=walk(d.inner,[cutX+gd/2,0],props,'Outer ward path'),innerPath=walk([cutX-gd/2,0],[keepAt[0]+size/2,0],props,'Inner ward path');
 const towerRings=d.towers.map(t=>circle(t[0],t[1],5.5,12));
 const innerObstacles=[...towerRings,innerGate,rect(keepAt[0],keepAt[1],size+6,size+6),innerPath.clear];
 const innerYard=bailey(rng,innerWard,{wall:3,asks:['hall','kitchen','chapel'],obstacles:innerObstacles,ward:'inner',props,back:false});
 const well=courtyardWell(innerWard,{obstacles:[...innerObstacles,...innerYard.placed],ward:'inner',props});
 const outerObstacles=[...towerRings,d.gatehouse,innerGate,outerPath.clear];
 const outerYard=bailey(rng,outerWard,{wall:3,asks:['stable','barracks','smithy','granary','garden'],obstacles:outerObstacles,ward:'outer',props,back:false});
 parts.push(keep,outerPath.part,innerPath.part,...innerYard.parts,...(well?[well]:[]),...outerYard.parts);
 // The rock the castle stands on, and a ditch cut across the neck of the ridge.
 const crag=offsetConvex(ring,12);
 parts.unshift({kind:'motte',polygon:crag,props:{...props,castle_part:'crag',role:'crag',name:'Castle rock',notes:'The high ground of the spur, falling away on three sides.'}});
 let edge=crag;
 if(moat!=='none'){
  const x=Math.min(...xs)-14,span=b0+18;
  parts.push({kind:'moat',line:[[x,-span],[x,span]],props:{...props,castle_part:'moat',role:'neck-ditch',wet:false,width:10,width_m:10,depth_m:6,name:'Neck ditch',notes:'A rock-cut ditch across the neck of the ridge; high ground holds no water, so it is dry.'}});
  edge=convexHull([...crag,[x-6,-span],[x-6,span]]);
 }
 return {parts,wards:[{role:'outer-bailey',ring:outerWard},{role:'inner-bailey',ring:innerWard}],outer:d.outer,edge,keep:keep.polygon};
}

/**
 * Plan a castle at `at` (sheet metres) with its gate turned toward `facing` (radians,
 * y down). Returns its parts as {kind, polygon|line, props} in sheet metres, its
 * `footprint` (everything it holds, its ditch and a margin, as a convex ring), the
 * `gate` the road meets (outside any drawbridge or barbican) and the way out from it,
 * its `wards`, its `keep` and its `radius` from `at`.
 */
// A castle's own plan depends only on its style, moat, seed and name; siting one tries it
// at many places and turns, so the plan is made once and only moved.
const PLANS=new Map();
function localPlan(style,moat,seed,name,k){
 const key=JSON.stringify([style,moat,seed,name,k]);
 if(PLANS.has(key))return PLANS.get(key);
 const rng=random(seed^0x5ca57e),wet=moat==='wet'&&style!=='spur';
 const props={castle:name||'Castle',castle_style:style};
 const plan=style==='motte'?planMotte(rng,{wet,moat,props,k}):style==='concentric'?planConcentric(rng,{wet,moat,props,k}):style==='spur'?planSpur(rng,{moat,props,k}):planKeep(rng,{wet,moat,props,k});
 // The baileys' own ground, over the mound or rock and under everything in them: the
 // outer ward first, so an inner ward inside it is drawn over it.
 const wardName=role=>style==='motte'?(role==='inner-bailey'?'Motte summit':'Bailey'):style==='keep'?'Bailey':role==='inner-bailey'?'Inner bailey':'Outer bailey';
 const yards=plan.wards.map(w=>({kind:'yard',polygon:w.ring,props:{...props,castle_part:w.role,role:w.role,name:wardName(w.role),notes:'The open courtyard inside the walls.'}}));
 plan.parts=[...plan.parts.filter(part=>part.kind==='motte'),...yards,...plan.parts.filter(part=>part.kind!=='motte')];
 // The parts are centred on what they cover, so a castle's `at` is its own middle.
 const hull=convexHull([...plan.edge,plan.outer]),xs=hull.map(p=>p[0]),ys=hull.map(p=>p[1]);
 plan.hull=hull;plan.mid=[(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2];
 if(PLANS.size>16)PLANS.clear();
 PLANS.set(key,plan);
 return plan;
}

export function planCastle({style='keep',moat='dry',seed=0,at=[0,0],facing=0,name=null,scale=1}={}){
 if(!CASTLE_STYLES.includes(style))throw Error(t('Choose a supported castle style.'));
 if(!CASTLE_MOATS.includes(moat))throw Error(t('Choose no moat, a dry ditch or a wet moat.'));
 const k=Math.max(.7,Math.min(1,Number(scale)||1)),plan=localPlan(style,moat,seed,name,k),{hull,mid}=plan;
 const c=Det.cos(facing),s=Det.sin(facing),move=([x,y])=>{const u=x-mid[0],v=y-mid[1];return [round(at[0]+u*c-v*s),round(at[1]+u*s+v*c)];};
 const parts=plan.parts.map(part=>{
  const props={...part.props};
  if(Number.isFinite(props.angle))props.angle=round(props.angle+facing);
  return part.polygon?{kind:part.kind,polygon:part.polygon.map(move),props}:{kind:part.kind,line:part.line.map(move),props};
 });
 const footprint=offsetConvex(hull,3).map(move);
 const gate=move(plan.outer),out=[c,s];
 const radius=Math.max(...footprint.map(p=>Det.hypot(p[0]-at[0],p[1]-at[1])));
 return {style,moat:style==='spur'&&moat==='wet'?'dry':moat,parts,footprint,gate,out,wards:plan.wards.map(w=>({role:w.role,ring:w.ring.map(move)})),keep:plan.keep.map(move),radius};
}

/** Whether a segment from `a` to `b` enters a convex ring (touching it at `a` aside). */
export function entersRing(a,b,ring){
 const l=Det.hypot(b[0]-a[0],b[1]-a[1]);if(l<1e-9)return pointInRing(a,ring);
 const steps=Math.max(2,Math.ceil(l/2));
 for(let i=1;i<=steps;i++){const t=i/steps,p=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];if(pointInRing(p,ring))return true;}
 return false;
}
/** Distance from a point to a ring's outline. */
export function ringDistance(p,ring){let best=Infinity;for(let i=0;i<ring.length;i++)best=Math.min(best,distToSegment(p,ring[i],ring[(i+1)%ring.length]));return best;}
