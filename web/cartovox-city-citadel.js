/* SPDX-License-Identifier: MIT
 * CartoVox city builder: a capital's citadel in a city planned by districts (Delta V16).
 *
 * A realm's seat, or any city whose recipe asks for a citadel, has its castle on the most
 * defensible ground near its old town: a hill, a river's bend or the old town's high
 * point. The castle is the settlement maker's castle planner's
 * (cartovox-settlement-castle.js), so it has the same keeps, drum towers and gatehouses
 * a castle on its own has.
 *
 * siteCitadel() chooses the site when the city is planned (cartovox-city-plan.js): a
 * lattice of places round the market, each kept only where every cell under the castle
 * and its green is the city's own dry ground, clear of the high roads, the walls and the
 * market. The best is scored as the settlement maker scores a lord's castle: height,
 * then water on several sides, then nearness to the market.
 *
 * carveCitadel() is the fill's half (cartovox-city-fill.js): each district the castle
 * reaches gives up its houses, lots and streets under it, and the district it stands in
 * gets its baileys, keep, towers, halls and paths, and a road from the gate to the
 * nearest street. The curtain walls are the plan's walls and the dry ditch the plan's,
 * so the painter draws them as it draws a castle document's.
 */
import {planCastle,offsetConvex} from './cartovox-settlement-castle.js';
import {pointInRing,distToSegment} from './cartovox-settlement-geom.js';
import {cellOf} from './cartovox-city-footprint.js';
import * as Det from './cartovox-settlement-math.js';

// Leave room for the keep even in a watch post. The remainder of the
// enclosure area grows with its garrison, up to the planner's full size.
export function garrisonScale(people){
 return Math.sqrt(.49+.51*Math.min(1,Math.max(0,people)/1000));
}

/* The open ground kept round a castle and its ditch, in metres. */
const GREEN_M=10;
/* The castle's buildings and what each is drawn as (city-castle.js's list). */
const BUILDING_KINDS=new Set(['keep','tower','gatehouse','hall','kitchen','chapel','stable','barracks','forge','granary']);
/* A motte or castle rock is bare ground, as its baileys are: a green is planted with trees. */
const BLOCK_WARD={yard:'manor',motte:'manor',garden:'garden'};
const STOREY_M=3.5;

const round2=n=>Math.round(n*100)/100;
const roundPoint=p=>[round2(p[0]),round2(p[1])];

/** The castle's name: the city's own where it already names a stronghold. */
export function citadelName(name){
 const text=String(name||'City');
 return (/castle|fort|keep|citadel|tower|hold|burg/i.test(text)?text:`${text} Castle`).slice(0,80);
}

/** Whether the recipe's place has a citadel: a realm's seat, or one it asks for. */
export function wantsCitadel(recipe){
 const b=recipe?.settlement||{};
 return !!(b.citadel||b.capital);
}

/** The castle a citadel record plans (the same castle every time it is asked). */
export function citadelCastle(citadel){
 return planCastle({style:citadel.style,moat:citadel.moat,seed:citadel.seed>>>0,at:citadel.at,facing:citadel.facing,name:citadel.name,scale:citadel.scale});
}

/* Whether segment ab meets ring (an end inside, or crossing a side). */
function segmentMeetsRing(a,b,ring){
 if(pointInRing(a,ring)||pointInRing(b,ring))return true;
 const cross=(o,p,q)=>(p[0]-o[0])*(q[1]-o[1])-(p[1]-o[1])*(q[0]-o[0]);
 for(let i=0;i<ring.length;i++){
  const c=ring[i],d=ring[(i+1)%ring.length];
  const d1=cross(a,b,c),d2=cross(a,b,d),d3=cross(c,d,a),d4=cross(c,d,b);
  if(((d1>0&&d2<0)||(d1<0&&d2>0))&&((d3>0&&d4<0)||(d3<0&&d4>0)))return true;
 }
 return false;
}

function boxOf(ring,pad=0){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){x0=Math.min(x0,p[0]);y0=Math.min(y0,p[1]);x1=Math.max(x1,p[0]);y1=Math.max(y1,p[1]);}
 return [x0-pad,y0-pad,x1+pad,y1+pad];
}
const boxesMeet=(a,b)=>a[0]<=b[2]&&a[2]>=b[0]&&a[1]<=b[3]&&a[3]>=b[1];

/* Whether every grid cell under `ring` is the city's own dry, unroaded ground. */
function standsOnDistricts(grid,owner,ring,field){
 const [x0,y0,x1,y1]=boxOf(ring);
 const c0=Math.floor((x0-grid.origin[0])/grid.cell),c1=Math.floor((x1-grid.origin[0])/grid.cell);
 const r0=Math.floor((y0-grid.origin[1])/grid.cell),r1=Math.floor((y1-grid.origin[1])/grid.cell);
 if(c0<0||r0<0||c1>=grid.cols||r1>=grid.rows)return false;
 for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++){
  const p=[grid.origin[0]+(c+.5)*grid.cell,grid.origin[1]+(r+.5)*grid.cell];
  if(!pointInRing(p,ring))continue;
  if(owner[r*grid.cols+c]<0||field.isWet(p))return false;
 }
 return true;
}

/**
 * Choose a citadel's site. Returns null when the recipe asks for none or nowhere fits,
 * else {name, style, moat, seed, scale, at, facing, reason, height_m}: `reason` is
 * 'hill', 'river-bend', 'high-point' (the old town's) or 'old-town' (flat ground beside it).
 *  - market: the old town's market point; cityRadius: the city's built radius;
 *  - grid, owner (planDistricts' cell owners, -1 off the districts and on the high roads);
 *  - walls: the wall rings; avoid: points the castle must not cover (landmarks, trades);
 *  - oldTown: the old town's cells' owner index, for a small preference.
 */
export function siteCitadel({recipe,field,grid,owner,market,cityRadius,walls=[],avoid=[],oldTown=-1,seed=0}){
 if(!wantsCitadel(recipe))return null;
 const b=recipe.settlement,name=citadelName(b.name);
 const capital=!!b.capital;
 const tries=[];
 // A realm's seat builds a concentric castle, a lesser city a stone keep; a castle too
 // big for the ground the high roads leave is tried again smaller.
 for(const style of capital?['concentric','keep']:['keep'])for(const scale of [1,.7])tries.push({style,scale});
 const wallRings=walls.filter(r=>Array.isArray(r)&&r.length>=2);
 for(const {style,scale} of tries){
  const R=planCastle({style,moat:'dry',seed,at:[0,0],facing:0,name,scale}).radius;
  const options=[];
  for(let k=0;k<10;k++)for(let j=0;j<24;j++){
   const a=(j+k*.37)/24*Math.PI*2,d=R+40+R*.45*k,P=[market[0]+Det.cos(a)*d,market[1]+Det.sin(a)*d];
   const facing=Det.atan2(market[1]-P[1],market[0]-P[0]);
   const c=planCastle({style,moat:'dry',seed,at:P,facing,name,scale});
   const clear=offsetConvex(c.footprint,GREEN_M);
   if(!standsOnDistricts(grid,owner,clear,field))continue;
   const box=boxOf(clear);
   if(wallRings.some(ring=>{for(let i=1;i<ring.length+1;i++){const p=ring[i-1],q=ring[i%ring.length];if(boxesMeet(box,boxOf([p,q]))&&segmentMeetsRing(p,q,clear))return true;}return false;}))continue;
   if(avoid.some(p=>pointInRing(p,clear)))continue;
   const wetSides=Array.from({length:12},(_,i)=>[P[0]+Det.cos(i*Math.PI/6)*(R+30),P[1]+Det.sin(i*Math.PI/6)*(R+30)]).filter(p=>field.isWet(p)).length;
   const i=cellOf(grid,P);
   options.push({P,facing,h:field.heightAt(P),wetSides,d:Det.hypot(P[0]-market[0],P[1]-market[1]),old:i>=0&&owner[i]===oldTown});
  }
  if(!options.length)continue;
  const heights=options.map(o=>o.h),low=Math.min(...heights),span=Math.max(...heights)-low;
  const score=o=>(span>.5?2.2*(o.h-low)/span:0)+1.4*Math.min(6,o.wetSides)/6-.8*o.d/Math.max(R,cityRadius)+(o.old?.4:0);
  let best=options[0];
  for(const o of options)if(score(o)>score(best)+1e-9)best=o;
  const sorted=[...heights].sort((p,q)=>p-q),median=sorted[Math.floor(sorted.length/2)];
  const reason=best.wetSides>=4?'river-bend':best.h-median>=8?'hill':span>.5&&best.h-low>=.6*span?'high-point':'old-town';
  // Ground that falls away on three sides holds no water: a hill castle's ditch is dry,
  // and a castle in a river's bend has the river for its moat.
  const askedMoat=b.citadelMoat;
  const moat=askedMoat&&askedMoat!=='auto'?askedMoat:reason==='river-bend'?'none':'dry';
  return {name,style,moat,seed:seed>>>0,scale,at:roundPoint(best.P),facing:Math.round(best.facing*1000)/1000,reason,height_m:round2(best.h)};
 }
 return null;
}

/* A town's blocks no castle stands on: its market and greens, its church and manor. */
const TOWN_KEEPS=new Set(['market','green','park','cemetery','temple','manor']);
/* Streets a castle in a town planned whole keeps off: the roads in and out, the high
   street and the bridges. The lanes under it are cleared (carveCitadel). */
const keepsRoad=s=>s.role==='approach'||s.role==='bridge'||s.cls==='royal'||s.cls==='main';

/* The castle a town planned whole raises, by its people and its radius: a motte over a
   hamlet, a keep, a concentric castle over a realm's seat of 12,000 or more. */
function townCastle(recipe,radius){
 const b=recipe.settlement,population=Number(b.population)||0;
 return {style:b.capital&&population>=12000?'concentric':population<500?'motte':'keep',scale:Math.max(.7,Math.min(1,Math.max(60,radius)/300)),
  moat:b.citadelMoat&&b.citadelMoat!=='auto'?b.citadelMoat:'dry'};
}

/**
 * The radius a hill town keeps clear on its top for its castle and the green round it,
 * at a plan radius (planTown's `keep`), or 0 when the town raises none. The plan lays its
 * streets round that ground, so the castle takes the town's high point.
 */
export function townCastleKeep(recipe,radius,seed=0){
 if(!wantsCitadel(recipe))return 0;
 const {style,scale}=townCastle(recipe,radius);
 return planCastle({style,moat:'dry',seed,at:[0,0],facing:0,name:'',scale}).radius+GREEN_M+6;
}

/**
 * Choose the citadel of a town planned whole (WHOLE_TOWN_MAX people or fewer, one
 * district: cartovox-city-fill.js), as the settlement maker places a lord's castle: at
 * the town's edge, on its most defensible ground. It is sized to the town: a motte
 * over a hamlet, a stone keep over a village or a market town (smaller the smaller the
 * town), and a concentric castle over a realm's seat of 12,000 or more.
 *  - town: planTown's plan (builtRadius, blocks, buildings); streets: the town's pieces;
 *  - height(p): the ground the town stands on; wet(p): its water.
 * Returns what siteCitadel returns, or null.
 */
export function siteTownCitadel(recipe,{town,streets,height=()=>0,wet=()=>false,seed=0}){
 if(!wantsCitadel(recipe))return null;
 const b=recipe.settlement,name=citadelName(b.name),population=Number(b.population)||0;
 // A hill town's top kept for its castle before its streets were laid (townCastleKeep):
 // the castle stands there, on the town's high point inside its streets, its gate toward
 // the market below it.
 const top=town.anchors?.find(a=>a.kind==='citadel'&&a.keep>0);
 if(top){
  const {style,scale,moat}=townCastle(recipe,town.radius);
  const market=town.blocks.filter(x=>x.ward==='market').map(x=>x.centroid).filter(Boolean)
   .sort((p,q)=>Det.hypot(p[0]-top.pt[0],p[1]-top.pt[1])-Det.hypot(q[0]-top.pt[0],q[1]-top.pt[1]))[0];
  const facing=market?Det.atan2(market[1]-top.pt[1],market[0]-top.pt[0]):0;
  return {name,style,moat,seed:seed>>>0,scale,at:roundPoint(top.pt),facing:Math.round(facing*1000)/1000,reason:'hill',height_m:round2(height(top.pt))};
 }
 const radius=Math.max(60,town.builtRadius||0);
 const {style,scale,moat}=townCastle(recipe,radius);
 const R=planCastle({style,moat:'dry',seed,at:[0,0],facing:0,name,scale}).radius;
 const kept=town.blocks.filter(x=>TOWN_KEEPS.has(x.ward)).map(x=>x.ring);
 const locked=town.buildings.filter(x=>x.locked).map(x=>x.ring);
 const roads=streets.filter(keepsRoad),ways=streets.filter(s=>s.role!=='bridge');
 const middle=ring=>[ring.reduce((n,p)=>n+p[0],0)/ring.length,ring.reduce((n,p)=>n+p[1],0)/ring.length];
 const houses=town.buildings.map(x=>({m:middle(x.ring),box:boxOf(x.ring)}));
 const options=[];
 for(const k of [.3,.5,.7,.9,1.1,1.35])for(let j=0;j<24;j++){
  const a=(j+k*.37)/24*Math.PI*2,d=radius*k+R*.4,P=[Det.cos(a)*d,Det.sin(a)*d];
  const facing=Det.atan2(-P[1],-P[0]);
  const c=planCastle({style,moat:'dry',seed,at:P,facing,name,scale});
  const clear=offsetConvex(c.footprint,GREEN_M),box=boxOf(clear);
  // Dry under all of it: its corners, and a 10 m lattice across it.
  let dry=clear.every(p=>!wet(p));
  for(let x=box[0];dry&&x<=box[2];x+=10)for(let y=box[1];dry&&y<=box[3];y+=10)if(pointInRing([x,y],clear)&&wet([x,y]))dry=false;
  if(!dry)continue;
  if(kept.some(ring=>boxesMeet(boxOf(ring),box)&&ringsOverlap(ring,clear)))continue;
  if(locked.some(ring=>boxesMeet(boxOf(ring),box)&&ringsOverlap(ring,clear)))continue;
  if(roads.some(s=>s.points.some((p,i)=>i>0&&boxesMeet(boxOf([s.points[i-1],p]),box)&&segmentMeetsRing(s.points[i-1],p,clear))))continue;
  // The castle road: a street the gate reaches, leaving away from the walls, that the
  // castle's ground does not take.
  const G=c.gate;let road=Infinity;
  for(const s of ways){
   if(s.points.some((p,i)=>i>0&&boxesMeet(boxOf([s.points[i-1],p]),box)&&segmentMeetsRing(s.points[i-1],p,clear)))continue;
   for(let i=1;i<s.points.length;i++){
    const p=s.points[i-1],q=s.points[i],dx=q[0]-p[0],dy=q[1]-p[1];
    const t=Math.max(0,Math.min(1,((G[0]-p[0])*dx+(G[1]-p[1])*dy)/(dx*dx+dy*dy||1)));
    const J=[p[0]+dx*t,p[1]+dy*t],dist=Det.hypot(J[0]-G[0],J[1]-G[1]);
    if((J[0]-G[0])*c.out[0]+(J[1]-G[1])*c.out[1]<dist*.25)continue;
    road=Math.min(road,dist);
   }
  }
  if(!(road<R*3))continue;
  const wetSides=Array.from({length:12},(_,i)=>[P[0]+Det.cos(i*Math.PI/6)*(R+30),P[1]+Det.sin(i*Math.PI/6)*(R+30)]).filter(wet).length;
  const lost=houses.filter(h=>boxesMeet(h.box,box)&&pointInRing(h.m,clear)).length;
  options.push({P,facing,h:height(P),wetSides,edge:Math.abs(Det.hypot(P[0],P[1])-radius),lost,road});
 }
 if(!options.length)return null;
 const heights=options.map(o=>o.h),low=Math.min(...heights),span=Math.max(...heights)-low;
 // High ground, then water round it, then the town's edge; and as few houses pulled
 // down (a few cottages are a hamlet's whole street) and as short a road to the town
 // as the ground allows.
 const score=o=>(span>.5?2.2*(o.h-low)/span:0)+1.4*Math.min(6,o.wetSides)/6-.6*Math.abs(o.edge-R*.2)/R-.6*o.lost/Math.max(8,houses.length*.04)-.3*o.road/R;
 let best=options[0];
 for(const o of options)if(score(o)>score(best)+1e-9)best=o;
 const sorted=[...heights].sort((p,q)=>p-q),median=sorted[Math.floor(sorted.length/2)];
 const reason=best.wetSides>=4?'river-bend':best.h-median>=8?'hill':span>.5&&best.h-low>=.6*span?'high-point':'old-town';
 const askedMoat=b.citadelMoat;
 const finalMoat=askedMoat&&askedMoat!=='auto'?askedMoat:reason==='river-bend'?'none':'dry';
 return {name,style,moat:finalMoat,seed:seed>>>0,scale,at:roundPoint(best.P),facing:Math.round(best.facing*1000)/1000,reason,height_m:round2(best.h)};
}

/**
 * What the plan keeps of a citadel (header.plan.citadel): its record, the footprint, the
 * gate, and its dry ditches; and its curtain walls as plan walls (city-castle.js's form).
 */
export function citadelPlan(citadel){
 const castle=citadelCastle(citadel);
 const walls=[],ditches=[];
 for(const part of castle.parts){
  const props=part.props||{};
  if(part.kind==='wall'&&part.line){
   walls.push({id:`citadel-wall-${walls.length+1}`,line:part.line.map(roundPoint),width_m:Number(props.width)||3,gates:[],era:null,name:props.name||'Wall',towers:false,citadel:true});
  }else if(part.kind==='moat'&&part.line){
   ditches.push({line:part.line.map(roundPoint),width_m:Number(props.width_m||props.width)||9,...(props.wet?{wet:true}:{})});
  }
 }
 return {plan:{...citadel,footprint:castle.footprint.map(roundPoint),gate:roundPoint(castle.gate),
  towers:castle.parts.filter(part=>part.kind==='tower').length,...(ditches.length?{ditches}:{})},walls};
}

/* The rectangle a building's roof covers, along its own angle (city-castle.js's). */
function roofRange(ring,angle){
 const c=Det.cos(angle),s=Det.sin(angle);
 let a0=Infinity,a1=-Infinity,b0=Infinity,b1=-Infinity;
 for(const [x,y] of ring){const u=x*c+y*s,v=-x*s+y*c;a0=Math.min(a0,u);a1=Math.max(a1,u);b0=Math.min(b0,v);b1=Math.max(b1,v);}
 const mu=(a0+a1)/2,mv=(b0+b1)/2;
 return {cx:mu*c-mv*s,cy:mu*s+mv*c,w:a1-a0,d:b1-b0};
}

/* Whether a ring and a convex ring overlap (a corner of either inside the other, or sides crossing). */
function ringsOverlap(ring,convex){
 if(ring.some(p=>pointInRing(p,convex))||convex.some(p=>pointInRing(p,ring)))return true;
 for(let i=0;i<ring.length;i++)if(segmentMeetsRing(ring[i],ring[(i+1)%ring.length],convex))return true;
 return false;
}

/**
 * Clear a district's fabric under the citadel, and, in the district it stands in
 * (`owner`), raise it. Changes `streets`, `blocks`, `lots` and `buildings` in place;
 * returns the castle's own buildings (kind and storeys set, `castle: true`) for the fill
 * to add after it has housed its people, or [] in a district it only reaches. `roads`:
 * the high roads along the district's outline, which the castle road may run out to.
 */
export function carveCitadel(citadel,{owner,streets,blocks,lots,buildings,roads=[]}){
 const castle=citadelCastle(citadel);
 const clear=offsetConvex(castle.footprint,GREEN_M),box=boxOf(clear);
 const under=ring=>boxesMeet(boxOf(ring),box)&&ringsOverlap(ring,clear);
 const keepIf=(list,test)=>{let k=0;for(const x of list)if(test(x))list[k++]=x;list.length=k;};
 keepIf(buildings,b=>b.locked||!under(b.ring));
 // A lot goes when it is mostly under the castle; one it only clips keeps its house,
 // which stands clear of the castle or went above.
 const middle=ring=>[ring.reduce((n,p)=>n+p[0],0)/ring.length,ring.reduce((n,p)=>n+p[1],0)/ring.length];
 keepIf(lots,l=>!(boxesMeet(boxOf(l.ring),box)&&pointInRing(middle(l.ring),clear)));
 const lotIds=new Set(lots.map(l=>l.id));
 keepIf(buildings,b=>b.locked||b.lot==null||lotIds.has(b.lot));
 // A block mostly under the castle goes; one it only clips keeps the ground beside it.
 keepIf(blocks,b=>!(b.centroid?pointInRing(b.centroid,clear):b.ring.every(p=>pointInRing(p,clear))));
 keepIf(streets,s=>s.locked||!s.points.some((p,i)=>i>0&&boxesMeet(boxOf([s.points[i-1],p]),box)&&segmentMeetsRing(s.points[i-1],p,clear)));
 if(!owner)return [];
 // The castle road: from the gate to the nearest street it reaches, leaving away from the walls.
 const G=castle.gate;
 let J=null,bestD=Infinity;
 for(const s of [...streets,...roads.map(points=>({points,role:'road'}))]){
  if(s.role==='bridge')continue;
  for(let k=1;k<s.points.length;k++){
   const a=s.points[k-1],z=s.points[k],dx=z[0]-a[0],dy=z[1]-a[1];
   const t=Math.max(0,Math.min(1,((G[0]-a[0])*dx+(G[1]-a[1])*dy)/(dx*dx+dy*dy||1)));
   const p=[a[0]+dx*t,a[1]+dy*t],d=Det.hypot(p[0]-G[0],p[1]-G[1]);
   if(pointInRing(p,clear)||(p[0]-G[0])*castle.out[0]+(p[1]-G[1])*castle.out[1]<d*.25)continue;
   if(d<bestD){bestD=d;J=p;}
  }
 }
 if(J&&bestD>.5&&bestD<castle.radius*3){
  const road={points:[roundPoint(G),roundPoint(J)],cls:'town',role:'street',width:5,flags:0,castle:true};
  const [a,z]=road.points,reach=road.width/2+1;
  keepIf(buildings,b=>b.locked||!(segmentMeetsRing(a,z,b.ring)||b.ring.some(p=>distToSegment(p,a,z)<reach)));
  streets.push(road);
 }
 // Its baileys, rock and gardens. The ground cleared round it is left open: a block
 // there (a green) is planted as a park, and hid the castle and its ditch in trees.
 const own=[];
 castle.parts.forEach((part,i)=>{
  const props=part.props||{};
  if(BLOCK_WARD[part.kind]&&part.polygon){
   blocks.push({id:`citadel:${i}`,ring:part.polygon,ward:BLOCK_WARD[part.kind]});
  }else if((part.kind==='road'||part.kind==='bridge')&&part.line){
   streets.push({points:part.line,cls:part.kind==='bridge'?'local':'alley',role:part.kind==='bridge'?'bridge':'lane',width:part.kind==='bridge'?4:3,flags:0,castle:true});
  }else if(BUILDING_KINDS.has(part.kind)&&part.polygon){
   const angle=Number(props.angle)||0;
   own.push({ring:part.polygon,ranges:[roofRange(part.polygon,angle)],angle,kind:part.kind,lot:null,castle:true,
    storeys:Math.max(1,Math.min(8,Math.round((Number(props.height_m)||STOREY_M*2)/STOREY_M))),roof:part.kind==='tower'||part.kind==='keep'?'flat':'gable'});
  }
 });
 return own;
}
