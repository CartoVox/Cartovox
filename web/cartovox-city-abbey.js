/* SPDX-License-Identifier: MIT
 * CartoVox village abbey (Delta V16): a village within a day's ride of its faith's seat
 * (the lore's sacred site, world/settlement_context.py faith_seat_near) has an abbey
 * just outside it: a walled precinct with its abbey church laid east to west, the
 * cloister's three ranges round their garth on the church's south side, an infirmary,
 * a great barn and a gatehouse on the side towards the village, and a lane from the
 * gate to the village's nearest street.
 */
import {pointInRing,crossesProperly} from './cartovox-settlement-geom.js';
import {unionRanges} from './cartovox-settlement-buildings.js';
import {qid,lotId} from './cartovox-settlement-rng.js';
import * as Det from './cartovox-settlement-math.js';

/* The precinct, west to east and north to south, in metres. */
const WIDE=110,DEEP=86;

/* The abbey's buildings in the precinct's own metres from its north-west corner: each a
   list of ranges {x, y, w, d} (centre, width west to east, depth north to south). */
const PLAN=[
 // The church: nave, transepts at the crossing, chancel to the east.
 {kind:'abbey',storeys:1,ranges:[{x:38,y:17,w:40,d:11},{x:63,y:17,w:10,d:30},{x:75,y:17,w:14,d:9}]},
 // The cloister's east range (chapter house and dorter over it), its south range (the
 // refectory) and its west range (the cellarer's), round the garth.
 {kind:'hall',storeys:2,ranges:[{x:52,y:43.5,w:8,d:42}]},
 {kind:'hall',storeys:2,ranges:[{x:31,y:60.5,w:34,d:8}]},
 {kind:'hall',storeys:2,ranges:[{x:18,y:39.5,w:8,d:34}]},
 // The infirmary east of the cloister, and the great barn in the precinct's far corner.
 {kind:'hall',storeys:1,ranges:[{x:72,y:45,w:16,d:10}]},
 {kind:'barn',storeys:1,ranges:[{x:87,y:73,w:30,d:10}]},
];

const U=[1,0],V=[0,1];

/* Does the segment a-b meet the box [x0, y0, x1, y1]? */
function meetsBox(a,b,[x0,y0,x1,y1]){
 const inside=p=>p[0]>=x0&&p[0]<=x1&&p[1]>=y0&&p[1]<=y1;
 if(inside(a)||inside(b))return true;
 const c=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]];
 return c.some((p,i)=>crossesProperly(a,b,p,c[(i+1)%4]));
}

/**
 * The abbey by a village, or null where no side of the village has dry, open ground for
 * its precinct. `streets`: every street and road of the village ({points}); `wet(p)`:
 * water. Returns {block, lot, buildings, lane}: the precinct as a block of ward
 * 'temple' and its one lot, the abbey's buildings (kinds 'abbey', 'hall', 'barn',
 * 'gatehouse'), and the lane from its gate to the village (a street, or null).
 */
export function siteAbbey(town,{streets,wet,seed=0}){
 const rings=town.blocks.map(b=>b.ring),points=rings.flat();
 if(!points.length)return null;
 const segments=streets.flatMap(s=>s.points.slice(1).map((q,i)=>[s.points[i],q]));
 // The gate in the middle of the precinct's side towards the village.
 const gateOf=([x0,y0,x1,y1])=>[[[x0,y0],[x1,y0],[0,1]],[[x1,y0],[x1,y1],[-1,0]],[[x1,y1],[x0,y1],[0,-1]],[[x0,y1],[x0,y0],[1,0]]]
  .map(([p,q,inward])=>({mid:[(p[0]+q[0])/2,(p[1]+q[1])/2],inward})).sort((p,q)=>Det.hypot(...p.mid)-Det.hypot(...q.mid))[0];
 // The lane from the gate to the village's nearest street: dry, and not through its gardens.
 const laneFrom=from=>{
  let lane=null,reach=Infinity;
  for(const [p,q] of segments){
   const dx=q[0]-p[0],dy=q[1]-p[1],l2=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((from[0]-p[0])*dx+(from[1]-p[1])*dy)/l2));
   const to=[p[0]+dx*t,p[1]+dy*t],g=Det.hypot(to[0]-from[0],to[1]-from[1]);
   if(g>=reach||g>160)continue;
   if(rings.some(r=>r.some((a,i)=>crossesProperly(from,to,a,r[(i+1)%r.length]))))continue;
   let wetLane=false;
   for(let k=1;k<8&&!wetLane;k++)wetLane=wet([from[0]+(to[0]-from[0])*k/8,from[1]+(to[1]-from[1])*k/8]);
   if(wetLane)continue;
   reach=g;lane={points:[from,to],cls:'local',role:'street',width:4,flags:0};
  }
  return lane;
 };
 let best=null;
 for(let k=0;k<16;k++){
  const a=(k+((seed>>>0)%997)/997)*Math.PI/8,u=[Det.cos(a),Det.sin(a)];
  // Just past the village's edge this way, the precinct's near side a lane's width off.
  let out=-Infinity;
  for(const p of points)out=Math.max(out,p[0]*u[0]+p[1]*u[1]);
  const half=Math.abs(u[0])*WIDE/2+Math.abs(u[1])*DEEP/2,d=out+14+half;
  const c=[u[0]*d,u[1]*d],box=[c[0]-WIDE/2,c[1]-DEEP/2,c[0]+WIDE/2,c[1]+DEEP/2];
  const near=[box[0]-4,box[1]-4,box[2]+4,box[3]+4];
  // Dry ground, clear of every street and of the village's blocks.
  let dry=true,water=Infinity;
  for(let x=box[0]-60;x<=box[2]+60&&dry;x+=10)for(let y=box[1]-60;y<=box[3]+60;y+=10){
   const inBox=x>=near[0]&&x<=near[2]&&y>=near[1]&&y<=near[3];
   if(!wet([x,y]))continue;
   if(inBox){dry=false;break;}
   water=Math.min(water,Math.max(box[0]-x,x-box[2],box[1]-y,y-box[3]));
  }
  if(!dry)continue;
  if(segments.some(([p,q])=>meetsBox(p,q,near)))continue;
  if(points.some(p=>p[0]>=near[0]&&p[0]<=near[2]&&p[1]>=near[1]&&p[1]<=near[3]))continue;
  const corners=[[near[0],near[1]],[near[2],near[1]],[near[2],near[3]],[near[0],near[3]]];
  if(rings.some(r=>corners.some(p=>pointInRing(p,r))))continue;
  // Nearest the village, and by water where there is water to be by (an abbey had its
  // mill and its fishponds on its stream); on the village's side of it, with a dry lane
  // from its gate.
  const gate=gateOf(box),lane=laneFrom([gate.mid[0]-gate.inward[0],gate.mid[1]-gate.inward[1]]);
  const score=d+(water<60?-60:0)+(lane?0:150);
  if(!best||score<best.score)best={score,box,c,gate,lane};
 }
 if(!best)return null;
 const [x0,y0,x1,y1]=best.box,c=best.c;
 const ring=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]];
 const block={id:qid(c[0],c[1]),ring,ward:'temple',area:WIDE*DEEP,streets:[],abbey:true};
 const lot={id:lotId(block.id,c[0],c[1]),ring,block:block.id,ward:'temple',area:WIDE*DEEP,frontage:null};
 const at=r=>({cx:x0+r.x,cy:y0+r.y,w:r.w,d:r.d});
 const buildings=PLAN.map(b=>{
  const ranges=b.ranges.map(at);
  const outline=ranges.length>1?unionRanges(ranges,U,V):[[ranges[0].cx-ranges[0].w/2,ranges[0].cy-ranges[0].d/2],[ranges[0].cx+ranges[0].w/2,ranges[0].cy-ranges[0].d/2],
   [ranges[0].cx+ranges[0].w/2,ranges[0].cy+ranges[0].d/2],[ranges[0].cx-ranges[0].w/2,ranges[0].cy+ranges[0].d/2]];
  return {ring:outline,ranges,roof:'gable',ward:'temple',lot:lot.id,angle:0,area:ranges.reduce((s,r)=>s+r.w*r.d,0),frontage:false,kind:b.kind,storeys:b.storeys,abbey:true};
 });
 // The gatehouse in the middle of the side towards the village.
 const gate=best.gate,g=[gate.mid[0]+gate.inward[0]*4,gate.mid[1]+gate.inward[1]*4],across=Math.abs(gate.inward[0])>.5;
 const house={cx:g[0],cy:g[1],w:across?6:9,d:across?9:6};
 // The cloister's west range or the barn may stand where the gate falls: then no gatehouse.
 if(!buildings.some(b=>b.ranges.some(r=>Math.abs(r.cx-house.cx)<(r.w+house.w)/2+1&&Math.abs(r.cy-house.cy)<(r.d+house.d)/2+1))){
  buildings.push({ring:[[house.cx-house.w/2,house.cy-house.d/2],[house.cx+house.w/2,house.cy-house.d/2],[house.cx+house.w/2,house.cy+house.d/2],[house.cx-house.w/2,house.cy+house.d/2]],
   ranges:[house],roof:'gable',ward:'temple',lot:lot.id,angle:0,area:house.w*house.d,frontage:false,kind:'gatehouse',storeys:2,abbey:true});
 }
 return {block,lot,buildings,lane:best.lane};
}

