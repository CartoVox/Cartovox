/* SPDX-License-Identifier: MIT
 * CartoVox city district filler (Delta V15): today's settlement engine, given a district
 * to fill, writing one district chunk (cartovox-city-doc.js).
 *
 * Phase 0 fills one district equal to the whole town: the same street graph, blocks,
 * lots and buildings planTown() lays for the recipe, set out the way generate() sets out
 * its site water, plan axis and street pieces before it dresses the sheet. Only the
 * container is new. The dressing generate() adds afterwards (castle, wall circuit,
 * fields, woods, landmarks, water sources) belongs to the city engine's Dress stage and
 * is not in a v1 chunk.
 */
import {assignUses,programWards} from './cartovox-city-purpose.js';
import {planTown} from './cartovox-settlement-town.js';
import {townBasin,bankAxis,riverTownLayout,planSite,firstRadius,drawnShoreSite} from './cartovox-settlement-site.js';
import {validateWaterSystem} from './cartovox-settlement-water.js';
import {partitionPathByPolygons,pathLength,trimLooseLane} from './cartovox-settlement-paths.js';
import {convexHull,area,centroid,orientedBox,pointInRing,distToSegment,insetVariable,UniformGrid} from './cartovox-settlement-geom.js';
import {streams,hash32 as rngHash} from './cartovox-settlement-rng.js';
import {simplifyLine,simplifyRing,traceLoops,loopArea} from './cartovox-city-footprint.js';
import {planSeed,chooseArchetype} from './cartovox-settlement-plan.js';
import {fieldFromDocument,townSheet} from './cartovox-city-terrain.js';
import {buildStreetGraph,pruneToCore,dropEnclosed,keepEdges,CLASS} from './cartovox-settlement-graph.js';
import {CORE_COVERAGE,densifyBlocks,buildBlocks,assignWards,tunedWards,tradeQuarters} from './cartovox-settlement-blocks.js';
import {subdivideBlock} from './cartovox-settlement-lots.js';
import {buildingsFor,ringsOverlap,keepSeparateBuildings} from './cartovox-settlement-buildings.js';
import {isWetFace} from './cartovox-settlement-site.js';
import {emptyChunk,packRings,encodeChunk,sha256Hex,specHash,chunkCounts,buildingPlace,NONE,STREET_FLAGS,LOT_FLAGS} from './cartovox-city-doc.js';
import {blankRoadAngles} from './cartovox-settlement-transport.js';
import {carveCitadel,siteTownCitadel,citadelPlan,townCastleKeep,wantsCitadel} from './cartovox-city-citadel.js';
import {siteTerrain} from './cartovox-settlement-terrain.js';
import {FARMSTEAD_PEOPLE,villagePlan} from './cartovox-settlement-castle.js';
import {wealthAt} from './cartovox-city-wealth.js';
import {townWallClearance,wallCircuit} from './cartovox-settlement-outline.js';
import {siteAbbey} from './cartovox-city-abbey.js';
import * as Det from './cartovox-settlement-math.js';
import {layoutOf,houseTradition} from './cartovox-city-layout.js';
import {architecture,streetGrammar,medinaCourts} from './cartovox-city-styles.js';
import {intentSquareRing,squareFrontages,pavedFace} from './cartovox-city-squares.js';
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/* generate()'s seeded draw (cartovox-settlement.js), so the plan axis it takes from the
   seed is the same axis here. */
function random(seed){let a=(seed^0x6d2b79f5)>>>0;return()=>{a=(Math.imul(a,1664525)+1013904223)>>>0;return a/4294967296;};}

const SHAPE_ARCHETYPE={round:'radial',rectangular:'grid',elongated:'linear',twin:'twin',clustered:'organic',organic:'organic',waterside:'harbour',hillside:'hilltop'};

/**
 * The options generate() hands planTown for a recipe: its site water, plan axis,
 * stretch along the waterfront, author water as obstacles and the asked-for plan.
 * Exported so a test can call planTown with exactly what the fill used.
 */
export function townOptions(recipe){
 // A hill town that raises a castle keeps its top for it (cartovox-city-citadel.js).
 const keep=wantsCitadel(recipe)?radius=>townCastleKeep(recipe,radius,rngHash(recipe.seed^0xc17ade1)):null;
 return {...siteOptions(recipe),keep};
}

/* townOptions' site water, axis, stretch and water obstacles. */
function siteOptions(recipe){
 const b=recipe.settlement,rng=random(recipe.seed);
 const angle=rng()*.65-.325+(recipe.worldContext?.design?.orientation_rad||0);
 const waterPlan=validateWaterSystem(recipe.waterSystem);
 const surfaceKind=waterPlan.surface!=='none'?waterPlan.surface:(b.oceanBearing!==undefined&&!b.coastlineGeometry?.length&&!b.waterContext?'coast':'none');
 const requestedShape=recipe.shape&&recipe.shape!=='auto'?recipe.shape:null;
 const requestedPlan=recipe.layout&&recipe.layout!=='auto'?recipe.layout:null;
 const shapes={...SHAPE_ARCHETYPE};
 if(requestedShape==='waterside'&&surfaceKind!=='coast'&&!b.port)shapes.waterside='linear';
 const archetype=requestedPlan||(requestedShape?shapes[requestedShape]:null)||undefined;
 const relief=Number(recipe.worldContext?.evidence?.regional_relief_m);
 const r0=firstRadius(recipe),sheetGuess=r0*1.8*(1.25+Math.max(1,recipe.agriculture?.countrysideDepth??1))+80;
 const siteBearing=surfaceKind==='coast'&&waterPlan.surface!=='coast'?b.oceanBearing:waterPlan.bearingDeg;
 const site=surfaceKind!=='none'?planSite(recipe,{...waterPlan,surface:surfaceKind,bearingDeg:siteBearing},{seed:recipe.seed,relief,sheetHalf:sheetGuess}):null;
 const axis=site?.kind==='river'?(waterPlan.bearingDeg*Math.PI/180-Math.PI/2)+(site.facing||0)+(random(recipe.seed^0x4a11)()-.5)*.3
  :site?(siteBearing*Math.PI/180+Math.PI)+(random(recipe.seed^0x4a11)()-.5)*.3:angle;
 const stretch=site&&!site.island?kind=>['linear','harbour','hilltop'].includes(kind)?null:site.kind==='river'?(site.straddle?[1.15,.87]:[1.3,.78]):[1.25,.8]:null;
 const obstacles=(b.coastlineGeometry||[]).map(polygon=>polygon.map(p=>Array.isArray(p)?[p[0],p[1]]:[p.x,p.y]));
 // A shore drawn by the author (or the world's, on its own ground) with no water of the
 // recipe's own: the town is built down to it where it is drawn (drawnShoreSite).
 if(!site&&obstacles.length){
  const drawn=drawnShoreSite(obstacles,{r0,sheetHalf:sheetGuess,village:villagePlan(recipe),population:b.population});
  if(drawn){
   const at=(...args)=>drawn.at(...args);
   at.drawn=true;
   at.ringRadius=drawn.ringRadius;
   // The plan faces its water and spreads along it, as a laid shore's does.
   const facing=Det.atan2(drawn.toward[1],drawn.toward[0])+1.5*Math.PI+(random(recipe.seed^0x4a11)()-.5)*.3;
   // A town ringing its small island is a ring town in its middle, not a quay row along
   // one shore (a harbour plan) nor stretched along one.
   if(drawn.ringRadius)return {axis:facing,site:at,stretch:null,obstacles,lockedStreets:[],archetype:archetype||'radial'};
   return {axis:facing,site:at,stretch:kind=>['linear','harbour','hilltop'].includes(kind)?null:[1.25,.8],obstacles,lockedStreets:[],archetype};
  }
 }
 const layout=riverTownLayout(site,archetype);
 return {axis:bankAxis(axis,site,layout),site:site?site.at:null,stretch,obstacles,lockedStreets:[],archetype:layout};
}

/* A uniform grid of boxes, for "which rings are near this segment". */
function boxGrid(rings,cell){
 const boxes=rings.map(ring=>{
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
  return [x0,y0,x1,y1];
 });
 const cells=new Map();
 boxes.forEach((b,i)=>{
  for(let y=Math.floor(b[1]/cell);y<=Math.floor(b[3]/cell);y++)for(let x=Math.floor(b[0]/cell);x<=Math.floor(b[2]/cell);x++){
   const key=x+','+y;
   (cells.get(key)||cells.set(key,[]).get(key)).push(i);
  }
 });
 return {near(lo,hi){
  const found=new Set();
  for(let y=Math.floor(lo[1]/cell);y<=Math.floor(hi[1]/cell);y++)for(let x=Math.floor(lo[0]/cell);x<=Math.floor(hi[0]/cell);x++)for(const i of cells.get(x+','+y)||[]){
   const b=boxes[i];
   if(b[0]<=hi[0]&&b[2]>=lo[0]&&b[1]<=hi[1]&&b[3]>=lo[1])found.add(i);
  }
  return [...found].sort((p,q)=>p-q).map(i=>rings[i]);
 }};
}

/* How far past the last house or block a back lane runs before it stops. */
const LANE_REACH_M=15;

/* Whether a lane passes within LANE_REACH_M of any of `rings` (blocks and houses), at
   a point every 8 m along it. */
function frontsAny(line,rings){
 for(let k=1;k<line.length;k++){
  const a=line[k-1],b=line[k],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/8));
  for(let i=0;i<=n;i++){
   const p=[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n];
   for(const ring of rings){
    if(pointInRing(p,ring))return true;
    for(let j=0;j<ring.length;j++)if(distToSegment(p,ring[j],ring[(j+1)%ring.length])<=LANE_REACH_M)return true;
   }
  }
 }
 return false;
}

/* The street pieces generate() draws from a planned town: every graph edge but bridges
   and locked streets, every pruned spur cut where it runs into a block or a house, then
   the bridges. */
function streetPieces(town,village){
 const out=[],g=town.graph;
 // How many streets end at each point, so a lane's end that meets nothing is known.
 const endKey=p=>`${Math.round(p[0]*1000)},${Math.round(p[1]*1000)}`,ends=new Map();
 const count=p=>ends.set(endKey(p),(ends.get(endKey(p))||0)+1);
 for(let e=0;e<g.edgeCount;e++){count(g.point(g.ea[e]));count(g.point(g.eb[e]));}
 for(const spur of town.spurs){count(spur.a);count(spur.b);}
 const looseEnd=p=>ends.get(endKey(p))===1;
 for(let e=0;e<g.edgeCount;e++){
  const meta=g.emeta[e]||{};
  if(meta.role==='bridge'||meta.locked_id)continue;
  const cls=meta.kind||STREET_CLASS[Math.max(0,Math.min(6,g.eclass[e]))];
  out.push({points:[g.point(g.ea[e]),g.point(g.eb[e])],cls,role:meta.role||'street',width:g.ewidth[e],
   flags:(meta.stepped?STREET_FLAGS.stepped:0)|(meta.follows_contour?STREET_FLAGS.followsContour:0)});
 }
 const grid=boxGrid([...town.blocks.map(x=>x.ring),...town.buildings.map(x=>x.ring)],64);
 for(const spur of town.spurs){
  const role=spur.props?.role;
  if(spur.props?.locked_id||role==='bridge')continue;
  const lo=[Math.min(spur.a[0],spur.b[0]),Math.min(spur.a[1],spur.b[1])],hi=[Math.max(spur.a[0],spur.b[0]),Math.max(spur.a[1],spur.b[1])];
  const near=grid.near(lo,hi);
  // A piece cut at a block's edge stops half a metre short of it.
  const cutEnd=(end,next)=>{
   if(Det.hypot(end[0]-spur.a[0],end[1]-spur.a[1])<1e-9||Det.hypot(end[0]-spur.b[0],end[1]-spur.b[1])<1e-9)return end;
   const d=Det.hypot(next[0]-end[0],next[1]-end[1])||1;
   return [end[0]+(next[0]-end[0])/d*.5,end[1]+(next[1]-end[1])/d*.5];
  };
  const parts=near.length?partitionPathByPolygons([spur.a,spur.b],near):null;
  const pieces=parts&&parts.wet.length?parts.dry.filter(piece=>pathLength(piece)>=3).map(piece=>[cutEnd(piece[0],piece.at(-1)),...piece.slice(1,-1),cutEnd(piece.at(-1),piece[0])]):[[spur.a,spur.b]];
  const approach=role==='approach';
  if(role==='quay'&&Det.hypot((spur.a[0]+spur.b[0])/2,(spur.a[1]+spur.b[1])/2)>town.builtRadius*1.05&&Math.min(Det.hypot(...spur.a),Det.hypot(...spur.b))>town.builtRadius)continue;
  if(!approach&&role!=='quay'){
   // A back lane stops a few metres past the last house rather than running on into
   // the fields: an end that meets no other street is cut back to the built ground.
   const rings=grid.near([lo[0]-LANE_REACH_M,lo[1]-LANE_REACH_M],[hi[0]+LANE_REACH_M,hi[1]+LANE_REACH_M]);
   const kept=[];
   for(const piece of pieces){
    const lane=trimLooseLane(piece,[looseEnd(piece[0]),looseEnd(piece.at(-1))],rings,LANE_REACH_M);
    // A lane that passes no block or house anywhere along it (a ring street's stretch
    // left round the fields where the plan built nothing) is not drawn: a crossroads
    // town's outer ring ran on through the fields on one side, between no houses.
    if(lane&&frontsAny(lane,rings))kept.push(lane);
   }
   pieces.splice(0,pieces.length,...kept);
   // A lane dropped whole leaves the lane it ran on from loose in turn (the planner
   // lists a dead end's outer edge before the edge it hangs from).
   if(!kept.length)for(const p of [spur.a,spur.b])ends.set(endKey(p),(ends.get(endKey(p))||1)-1);
  }
  // A back lane cut from an alley stays an alley, its width its rank's.
  const alley=!approach&&role!=='quay'&&(spur.props?.cls??CLASS.LOCAL)<=CLASS.ALLEY;
  for(const piece of pieces)out.push({points:piece,cls:role==='quay'?'town':approach?'main':alley?'alley':'local',role:role==='quay'?'quay':approach?'approach':'lane',
   width:approach?Math.min(spur.props.width||6,village?4:5):role==='quay'?6:alley?3:4,flags:approach?STREET_FLAGS.approachSpur:0});
 }
 for(const bridge of town.bridges||[])out.push({points:[bridge.a,bridge.b],cls:bridge.cls>=6?'royal':bridge.cls>=5?'main':'town',role:'bridge',width:bridge.width,flags:0});
 return out;
}

/* How near a house a quay must pass to be the town's waterfront. */
const QUAY_REACH_M=45;

/* A town's quays only where it fronts the water: a run of quay with no house within
   QUAY_REACH_M of it (round a lake's far shore, through the fields) is not drawn, unless
   it is the only way between two parts of the town. Returns the streets kept. */
function frontedQuays(streets,buildings){
 const grid=boxGrid(buildings.map(b=>b.ring),64);
 const fronts=([a,b])=>{
  const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/8)),r=QUAY_REACH_M;
  for(let k=0;k<=n;k++){
   const m=[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n];
   if(grid.near([m[0]-r,m[1]-r],[m[0]+r,m[1]+r]).some(ring=>ring.some((q,j)=>distToSegment(m,q,ring[(j+1)%ring.length])<=r)))return true;
  }
  return false;
 };
 const lonely=streets.map(s=>s.role==='quay'&&s.points.length===2&&!fronts(s.points));
 if(!lonely.some(Boolean))return streets;
 // Which ends meet: the kept streets join into the town's parts; the lonely pieces into
 // runs, which join through no kept street's end.
 const key=p=>`${Math.round(p[0]*2)},${Math.round(p[1]*2)}`;
 const sets=()=>{
  const up=new Map();
  const find=k=>{let r=k;while(up.has(r)&&up.get(r)!==r)r=up.get(r);up.set(k,r);return r;};
  return {find,join(a,b){const ra=find(a),rb=find(b);up.set(ra,ra);if(ra!==rb)up.set(rb,ra);}};
 };
 const parts=sets(),townKeys=new Set();
 streets.forEach((s,i)=>{
  if(lonely[i])return;
  const ends=s.points.map(key);
  for(const k of ends){townKeys.add(k);parts.join(ends[0],k);}
 });
 const runs=sets(),touches=new Map();
 streets.forEach((s,i)=>{
  if(!lonely[i])return;
  for(const k of s.points.map(key)){
   if(townKeys.has(k)){(touches.get(i)||touches.set(i,new Set()).get(i)).add(parts.find(k));continue;}
   runs.join(`p${i}`,k);
  }
  runs.join(`p${i}`,`p${i}`);
 });
 const byRun=new Map();
 streets.forEach((s,i)=>{
  if(!lonely[i])return;
  const r=runs.find(`p${i}`),run=byRun.get(r)||byRun.set(r,{pieces:[],touches:new Set()}).get(r);
  run.pieces.push(i);
  for(const t of touches.get(i)||[])run.touches.add(t);
 });
 const drop=new Set();
 for(const run of byRun.values())if(run.touches.size<2)for(const i of run.pieces)drop.add(i);
 return streets.filter((s,i)=>!drop.has(i));
}

/* A bridge whose far end meets no street (the quay there fronted no house, so it is not
   drawn) carries a road on over the fields: the start of it, a road in that
   extendApproaches runs on to the sheet's edge. A delta village's bridge led to an empty
   wharf on the far bank. */
function bridgeRoads(streets,village){
 const key=p=>`${Math.round(p[0]*10)},${Math.round(p[1]*10)}`,ends=new Map();
 for(const s of streets)for(const p of [s.points[0],s.points.at(-1)])ends.set(key(p),(ends.get(key(p))||0)+1);
 const out=[];
 for(const s of streets){
  if(s.role!=='bridge')continue;
  const [a,b]=[s.points[0],s.points.at(-1)];
  for(const [end,from] of [[b,a],[a,b]]){
   if(ends.get(key(end))!==1||ends.get(key(from))<2)continue;
   const l=Det.hypot(end[0]-from[0],end[1]-from[1]);
   if(!l)continue;
   const u=[(end[0]-from[0])/l,(end[1]-from[1])/l];
   out.push({points:[end,[end[0]+u[0]*12,end[1]+u[1]*12]],cls:'main',role:'approach',width:village?4:5,flags:STREET_FLAGS.approachSpur,bridgehead:true});
  }
 }
 return out;
}

/* The roads in run on to the edge of the sheet, over dry ground: the town planner stops
   them at the edge of its own plan, which on a city's wider sheet left them ending in
   the fields. A road's loose outer end is carried on, straight; the planner's shorter
   copies of the same road beside it (loose ends on the same bearing) are dropped, so
   one road leaves the town each way. Returns the streets kept. */
function extendApproaches(streets,field,builtRadius){
 const [ex,ey,ew,eh]=field.extent,step=8,SAME=8*Math.PI/180;
 const key=p=>`${Math.round(p[0]*10)},${Math.round(p[1]*10)}`,ends=new Map();
 for(const street of streets)for(const p of [street.points[0],street.points.at(-1)])ends.set(key(p),(ends.get(key(p))||0)+1);
 const onSheet=p=>p[0]>ex+step&&p[1]>ey+step&&p[0]<ex+ew-step&&p[1]<ey+eh-step;
 const loose=[];
 for(const street of streets){
  if(street.role!=='approach'||street.points.length<2)continue;
  for(const last of [true,false]){
   const pts=street.points,end=last?pts.at(-1):pts[0],before=last?pts.at(-2):pts[1];
   const r=Det.hypot(end[0],end[1]);
   // Only an end that leads outward: a road's inner end can lie past the built edge too
   // (an island's causeway road, cut where it meets the town's first block), and carried
   // on it ran back across the town to the far shore, over its blocks.
   // A bridge's road (bridgeRoads) runs on from its far end wherever that stands.
   if(ends.get(key(end))===1&&(street.bridgehead?last:r>=builtRadius*1.05&&Det.hypot(before[0],before[1])<r))loose.push({street,last,end,before,r,bearing:Det.atan2(end[1],end[0])});
  }
 }
 loose.sort((a,b)=>b.r-a.r);
 const kept=[],dropped=new Set();
 for(const item of loose){
  const turn=b=>Math.abs(((item.bearing-b+3*Math.PI)%(2*Math.PI))-Math.PI);
  if(kept.some(k=>k.street!==item.street&&turn(k.bearing)<SAME)){dropped.add(item.street);continue;}
  kept.push(item);
 }
 for(const {street,last,end,before} of kept){
  if(dropped.has(street))continue;
  const l=Det.hypot(end[0]-before[0],end[1]-before[1]);
  if(!l)continue;
  const way=countryWay(end,Det.atan2(end[1]-before[1],end[0]-before[0]),field,onSheet,step);
  if(way.length<2)continue;
  street.points=last?[...street.points,...way]:[...way.reverse(),...street.points];
 }
 return dropped.size?streets.filter(street=>!dropped.has(street)):streets;
}

/* A site water body's own name: the world's or the author's. The site calls water it has
   no name for by its kind ("lake", "seasonal river", "Coast", with showLabel false); that
   is no name, and the city names the water in its own tongue instead (city-names.js). A
   generated lake was labelled lowercase "lake". */
export function siteName(body){
 if(!body?.name||body.properties?.showLabel===false)return null;
 return String(body.name).slice(0,80);
}

/* A country road's way on from `end` to the sheet's edge or the water, as a carter would
   lay it: steps of `step` metres that hold to the road's bearing but turn, at most 3° a
   step and 30° off it, toward the gentler grade and with a slow swing of their own, so
   the road bends with the land instead of ruling a line across the fields. The swing is
   fixed by where the road leaves the town. Points every third step, the last at the end.
   `aim`, when given, is the way the road is going (a world road's own bearing, frame
   radians): it leaves along `bearing` and swings round to `aim` at the same 3° a step,
   then holds to it as it would to its own. */
export function countryWay(end,bearing,field,onSheet,step,aim=null){
 const TURN=3*Math.PI/180,WIDE=30*Math.PI/180;
 const phase=((Math.round(end[0])*73856093)^(Math.round(end[1])*19349663))>>>0;
 const wave=360+phase%300,swing=(5+phase%4)*Math.PI/180,offset=(phase%628)/100;
 const goal=Number.isFinite(aim)?aim:bearing,wrap=a=>a-2*Math.PI*Math.round(a/(2*Math.PI));
 const out=[];
 let p=end,heading=goal+wrap(bearing-goal),run=0;
 for(let k=0;k<20000;k++){
  const want=goal+swing*Det.sin(offset+run/wave*2*Math.PI);
  const here=field.heightAt(p);
  let best=null;
  for(const turn of [-TURN,-TURN/2,0,TURN/2,TURN]){
   const free=heading+turn;
   const h=Math.abs(heading-goal)<=WIDE?Math.max(goal-WIDE,Math.min(goal+WIDE,free)):free;
   const q=[p[0]+Det.cos(h)*step,p[1]+Det.sin(h)*step];
   // A road climbs as little as it can, but not by wandering off its way.
   const cost=8*Math.abs(field.heightAt(q)-here)/step+.4*Math.abs(h-want);
   if(!best||cost<best.cost)best={q,h,cost};
  }
  if(!onSheet(best.q)||field.isWet(best.q))break;
  p=best.q;heading=best.h;run+=step;
  if(k%3===2)out.push(p);
 }
 if(run<step*2)return [];
 if(out.at(-1)!==p)out.push(p);
 return out;
}

/* The sheet round a town planned whole on open ground (cartovox-city-terrain.js): the
   planner's roads in run to its edge, and cartovox-city.js assembleCity draws on it. */
export {townSheet};

/* The roads out of a town planned on open ground. With no world to say where its roads
   go, the planner lays none, and a village stood in its fields with no way to it. Two
   roads leave a village, three a town and four a larger one, on bearings fixed by the
   seed: each from the street end that stands furthest out that way, on over the fields
   to the sheet's edge (countryWay), never over the site's water. */
/* The line a village's or a hamlet's street runs on, frame radians, or null: from one
   end of its main street to the other. Its roads in and out run on along it. */
function mainStreetAxis(streets){
 const ends=streets.filter(s=>s.role==='main'&&s.points.length>=2).flatMap(s=>[s.points[0],s.points.at(-1)]);
 let best=null,far=30;
 for(let i=0;i<ends.length;i++)for(let j=i+1;j<ends.length;j++){
  const d=Det.hypot(ends[j][0]-ends[i][0],ends[j][1]-ends[i][1]);
  if(d>far){far=d;best=[ends[i],ends[j]];}
 }
 return best?Det.atan2(best[1][1]-best[0][1],best[1][0]-best[0][0]):null;
}

/* `ground`, when given, is the field the town stands on (drawn or a world's): the roads
   run over it to its edge, round its water and up its gentler grades. */
function blankRoads(town,streets,core,recipe,castle=null,angles=null,ground=null){
 // The sheet the town is drawn on (cartovox-city.js assembleCity): its fabric's, kept
 // on the ground's own extent.
 let sheet=townSheet(core);
 if(ground){
  const [gx,gy,gw,gh]=ground.extent,x0=Math.max(sheet[0],gx),y0=Math.max(sheet[1],gy);
  const x1=Math.min(sheet[0]+sheet[2],gx+gw),y1=Math.min(sheet[1]+sheet[3],gy+gh);
  if(x1>x0&&y1>y0)sheet=[x0,y0,x1-x0,y1-y0];
 }
 const [sx,sy,sw,sh]=sheet,step=8;
 const bodies=(town.site?.bodies||[]).map(b=>b.ring).filter(r=>r&&r.length>=3);
 // A town's castle stands in a road's way as its water does.
 if(castle)bodies.push(castle);
 const field=ground?{extent:sheet,heightAt:p=>ground.heightAt(p),isWet:p=>ground.isWet(p)||bodies.some(ring=>pointInRing(p,ring))}
  :{extent:sheet,heightAt:()=>0,isWet:p=>bodies.some(ring=>pointInRing(p,ring))};
 const onSheet=p=>p[0]>sx+step&&p[1]>sy+step&&p[0]<sx+sw-step&&p[1]<sy+sh-step;
 const ends=streets.filter(s=>s.role!=='bridge'&&s.role!=='quay').flatMap(s=>[s.points[0],s.points.at(-1)]);
 const [cx,cy]=[(core[0]+core[2])/2,(core[1]+core[3])/2],out=[];
 // A village's two roads are its street's way on, each end: on seeded bearings a
 // hamlet's one street missed both and stood in its fields with no road to it.
 const count=blankRoadAngles(recipe.seed,recipe.settlement.population).length,axis=!angles&&count===2?mainStreetAxis(streets):null;
 for(const bearing of angles||(axis!==null?[axis,axis+Math.PI]:blankRoadAngles(recipe.seed,recipe.settlement.population))){
  const u=[Det.cos(bearing),Det.sin(bearing)];
  // The street end furthest out along the bearing, within 30 degrees of it, else within
  // 60: a ring town's spokes can all stand between the seeded bearings.
  let best=null,far=-Infinity;
  for(const reach of [.866,.5]){
   for(const p of ends){
    const dx=p[0]-cx,dy=p[1]-cy,r=Det.hypot(dx,dy);
    if(r<1||(dx*u[0]+dy*u[1])/r<reach)continue;
    const along=dx*u[0]+dy*u[1];
    if(along>far){far=along;best=p;}
   }
   if(best)break;
  }
  if(!best||field.isWet(best))continue;
  const way=countryWay(best,bearing,field,onSheet,step);
  if(way.length<2||pathLength([best,...way])<40)continue;
  out.push({points:[best,...way],cls:'main',role:'approach',width:5,flags:STREET_FLAGS.approachSpur});
 }
 return out;
}

/* The recipe's roads in (frame radians) that no road leaving the town carries: a road
   whose way the planner lost, as across a river from its town (the plan keeps only a
   bridgehead on the far bank) or beside the river along its bank. A road leaves the town
   on a road in's line when its loose outer end lies within 30 degrees of it. */
function lostRoads(recipe,streets,core){
 const [cx,cy]=[(core[0]+core[2])/2,(core[1]+core[3])/2],out=[];
 const leaving=streets.filter(s=>s.role==='approach').flatMap(s=>[s.points[0],s.points.at(-1)]).map(p=>Det.atan2(p[1]-cy,p[0]-cx));
 for(const entry of recipe.settlement.roadBearings||[]){
  const bearing=typeof entry==='number'?entry:Number(entry?.bearing_deg),kind=typeof entry==='object'?entry?.kind:null;
  if(!Number.isFinite(bearing)||kind==='sea'||entry?.route_type==='railway'||['mainline','branch'].includes(kind))continue;
  const a=(bearing-90)*Math.PI/180;
  if(!leaving.some(b=>Math.abs(((a-b)%(2*Math.PI)+3*Math.PI)%(2*Math.PI)-Math.PI)<Math.PI/6))out.push(a);
 }
 return out;
}

/* A road's way from its end nearer the town's middle out to where it first leaves the
   sheet ([x, y, w, h]), cut there; [] when that end is off the sheet. */
function withinSheet(points,[x,y,w,h],core){
 const [cx,cy]=[(core[0]+core[2])/2,(core[1]+core[3])/2],inside=p=>p[0]>=x&&p[1]>=y&&p[0]<=x+w&&p[1]<=y+h;
 const pts=Det.hypot(points[0][0]-cx,points[0][1]-cy)<=Det.hypot(points.at(-1)[0]-cx,points.at(-1)[1]-cy)?points:[...points].reverse();
 if(!inside(pts[0]))return [];
 const out=[pts[0]];
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i];
  if(inside(b)){out.push(b);continue;}
  // Where the leg leaves the sheet: the nearest of its crossings of the four edges.
  let t=1;
  for(const [k,edge] of [[0,x],[0,x+w],[1,y],[1,y+h]]){const d=b[k]-a[k];if(Math.abs(d)>1e-12){const u=(edge-a[k])/d;if(u>=0&&u<t)t=u;}}
  out.push([a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]);
  break;
 }
 return points===pts?out:out.reverse();
}

/* How far a quay's middle stands back from a stream: half its width and its kerb. */
const QUAY_SET_BACK_M=5;

/* A water ring moved `d` metres onto the land round it, each corner along the bisector
   of its edges' outward normals (no further than twice `d` at a sharp corner). */
function quayLine(ring,d){
 const n=ring.length;
 if(n<3)return ring;
 // Which side is land: off the middle of the first edge that has a length.
 let k0=0;
 while(k0<n-1&&Det.hypot(ring[k0+1][0]-ring[k0][0],ring[k0+1][1]-ring[k0][1])<1e-6)k0++;
 const a0=ring[k0],b0=ring[(k0+1)%n],l0=Det.hypot(b0[0]-a0[0],b0[1]-a0[1])||1;
 const probe=[(a0[0]+b0[0])/2+(b0[1]-a0[1])/l0*.25,(a0[1]+b0[1])/2-(b0[0]-a0[0])/l0*.25];
 const sign=pointInRing(probe,ring)?-1:1;
 const normal=k=>{
  const a=ring[k],b=ring[(k+1)%n],l=Det.hypot(b[0]-a[0],b[1]-a[1]);
  return l<1e-6?null:[sign*(b[1]-a[1])/l,-sign*(b[0]-a[0])/l];
 };
 return ring.map((p,k)=>{
  const u=normal((k-1+n)%n)||normal(k)||[0,0],v=normal(k)||u;
  let m=[u[0]+v[0],u[1]+v[1]];
  const len=Det.hypot(m[0],m[1]);
  m=len<1e-6?v:[m[0]/len,m[1]/len];
  const cos=Math.max(.5,m[0]*v[0]+m[1]*v[1]);
  return [p[0]+m[0]*d/cos,p[1]+m[1]*d/cos];
 });
}

/* The stretches of a closed ring that lie outside the water (`wet`), each an open line
   ending where the ring meets the water; [] when it never comes out of it, and the
   whole ring, opened at a corner, when it never goes in. */
function dryRuns(ring,wet){
 const pts=[],step=3;
 for(let k=0;k<ring.length;k++){
  const a=ring[k],b=ring[(k+1)%ring.length],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/step));
  for(let s=0;s<n;s++)pts.push({p:[a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n],corner:s===0,wet:wet([a[0]+(b[0]-a[0])*s/n,a[1]+(b[1]-a[1])*s/n])});
 }
 const start=pts.findIndex((x,i)=>!x.wet&&pts[(i-1+pts.length)%pts.length].wet);
 if(start<0)return pts.some(x=>!x.wet)?[[...ring,ring[0]]]:[];
 const runs=[];let run=null;
 for(let i=0;i<pts.length;i++){
  const x=pts[(start+i)%pts.length];
  if(x.wet){if(run){runs.push(run);run=null;}continue;}
  if(!run)run=[x.p];
  else if(x.corner)run.push(x.p);
  const next=pts[(start+i+1)%pts.length];
  if(next.wet&&run.at(-1)!==x.p)run.push(x.p);
 }
 if(run)runs.push(run);
 return runs.filter(r=>r.length>=2);
}

/* Storeys by ward until the city engine accounts for people per building (Phase 1). */
const STOREYS={townhouse:3,craft:2,docks:2,gentry:2,manor:2,residential:2,slum:1,toft:1,temple:1,market:1,tannery:1,smithy:2,shambles:2,guild:2};

function codeFor(chunk,key,value){
 const table=chunk.enums[key];
 let code=table.indexOf(value);
 if(code<0){table.push(value);code=table.length-1;}
 if(code>255)throw Error(t('Too many kinds of {key}.',{key}));
 return code;
}

/**
 * A chunk from planned fabric: streets ({points, cls, role, width, flags}), blocks
 * ({id, ring, ward}), lots ({id, ring, block, frontage}) and buildings ({ring, ranges,
 * lot, roof, angle}). `kind(b)` and `storeys(b)` name each building's kind and height.
 * Serials are given in this order, so the same fabric is always the same bytes.
 */
/* The roof a building takes in a town's climate: in the desert every house, hall and
   barn is roofed flat (a terrace behind a low parapet), as the dry lands build; a church
   or a castle keeps its own. Before, a desert city of 20,000 was gabled in tile like a
   town in the rain. */
export function roofFor(recipe){
 // The desert biome is the desert farming reads too (cartovox-city-art-vegetation.js
 // farmingFor), so the flat roofs and the palm gardens come together. A style may ask
 // for a flat-roofed tradition (the medina), and then the same rule applies everywhere.
 const flat=recipe?.settlement?.biome==='desert'||recipe?.settlement?.flatRoofs;
 if(!flat||architecture(recipe))return null;
 return b=>b.church||b.castle||b.abbey||b.kind==='stall'?b.roof||'gable':'flat';
}

/* A deterministic roof material for a building in the planning stage, without loading
   the art module (the planner must not need its trigonometry). Climate and wealth decide
   the palette; a flat roof is earthen plaster; churches and halls take lead or copper. */
const ROOF_WARDS={
 slum:[.1,0,.7,.2],toft:[.1,0,.65,.25],farm:[.15,0,.6,.25],suburb:[.45,.1,.3,.15],
 residential:[.55,.15,.18,.12],craft:[.55,.12,.18,.15],docks:[.5,.3,.05,.15],warehouse:[.5,.35,0,.15],market:[.6,.2,.05,.15],
 townhouse:[.4,.55,0,.05],gentry:[.3,.65,0,.05],manor:[.3,.65,0,.05],civic:[.3,.7,0,0],university:[.35,.65,0,0],
 temple:[.3,.7,0,0],barracks:[.5,.5,0,0],industry:[.6,.3,0,.1],tannery:[.45,.05,.3,.2],smithy:[.6,.25,0,.15],
 shambles:[.6,.15,.1,.15],guild:[.3,.7,0,0],
};
function roofMaterialFor(b,recipe,i,seed){
 const kind=b.kind||b.ward,climate=recipe?.settlement?.biome==='desert'?'hot':(recipe?.settlement?.temperature>=22?'hot':recipe?.settlement?.biome==='cold'?'cold':'temperate');
 if(kind==='church'||kind==='abbey')return (rngHash((seed^Math.imul(i+1,2654435761))>>>0)%3===0)?'copper':'lead';
 if(kind==='stall')return 'canvas';
 if(b.roof==='flat')return 'plaster';
 if(climate==='hot')return (rngHash((seed^Math.imul(i+1,2246822519))>>>0)&1)?'tile':'plaster';
 if(climate==='cold')return (rngHash((seed^Math.imul(i+1,3266489917))>>>0)&1)?'slate':'shingle';
 const weights=ROOF_WARDS[b.ward]||ROOF_WARDS.residential,u=(rngHash((seed^Math.imul(i+1,668265263))>>>0)%1000)/1000;
 let total=0;for(const w of weights)total+=w;let t=u*total;
 const names=['tile','slate','thatch','shingle'];
 for(let k=0;k<weights.length;k++){t-=weights[k];if(t<0)return names[k];}
 return 'tile';
}

export function chunkFrom(district,origin,{streets,blocks,lots,buildings,props=[]},{kind,storeys,roof=null,forms=false,climate='temperate',core=[0,0],reach=1000}){
 const chunk=emptyChunk(district,origin);
 // A feature the author locked keeps its serial (`serial`); the rest are numbered in order
 // round them, so no two share one.
 const serials=list=>{
  const used=new Set(list.filter(x=>Number.isInteger(x?.serial)).map(x=>x.serial)),out=new Uint32Array(list.length);
  let next=0;
  list.forEach((x,i)=>{if(Number.isInteger(x?.serial)){out[i]=x.serial;return;}while(used.has(next))next++;out[i]=next++;});
  return out;
 };
 {
  const packed=packRings(streets.map(s=>s.points),origin),n=streets.length;
  Object.assign(chunk.streets,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(streets),
   class:Uint8Array.from(streets,s=>codeFor(chunk,'streets.class',s.cls)),
   role:Uint8Array.from(streets,s=>codeFor(chunk,'streets.role',s.role)),
   flags:Uint8Array.from(streets,s=>s.flags),width:Float32Array.from(streets,s=>s.width)});
 }
 // Blocks, and the index each lot refers to.
 const blockIndex=new Map(blocks.map((b,i)=>[b.id,i]));
 {
  const packed=packRings(blocks.map(b=>b.ring),origin),n=blocks.length;
  Object.assign(chunk.blocks,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(blocks),
   ward:Uint8Array.from(blocks,b=>codeFor(chunk,'blocks.ward',b.ward))});
 }
 const lotIndex=new Map(lots.map((l,i)=>[l.id,i]));
 {
  const packed=packRings(lots.map(l=>l.ring),origin),n=lots.length;
  Object.assign(chunk.lots,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(lots),
   block:Uint32Array.from(lots,l=>blockIndex.get(l.block)??NONE),
   flags:Uint8Array.from(lots,l=>l.frontage?LOT_FLAGS.frontage:0)});
 }
 {
  const list=buildings,n=list.length,packed=packRings(list.map(b=>b.ring),origin);
  const rangeOffsets=new Uint32Array(n+1);
  let total=0;
  list.forEach((b,i)=>{total+=(b.ranges||[]).length;rangeOffsets[i+1]=total;});
  const ranges=new Float32Array(total*4);
  let k=0;
  for(const b of list)for(const r of b.ranges||[]){ranges[k++]=r.cx-origin[0];ranges[k++]=r.cy-origin[1];ranges[k++]=r.w;ranges[k++]=r.d;}
  Object.assign(chunk.buildings,{count:n,offsets:packed.offsets,coords:packed.coords,serial:serials(list),
   lot:Uint32Array.from(list,b=>lotIndex.get(b.lot)??NONE),
   kind:Uint8Array.from(list,b=>codeFor(chunk,'buildings.kind',b.locked?b.kind:kind(b))),
   storeys:Uint8Array.from(list,b=>b.locked?b.storeys:storeys(b)),
   roof:Uint8Array.from(list,b=>codeFor(chunk,'buildings.roof',!b.locked&&roof?roof(b):b.roof||'gable')),
   material:Uint8Array.from(list,b=>b.material?codeFor(chunk,'buildings.material',b.material):0),angle:Float32Array.from(list,b=>b.angle||0),range_offsets:rangeOffsets,ranges});
  if(forms){
   const holes=list.map(b=>Array.isArray(b.hole)&&b.hole.length>=3?b.hole:[]);
   if(holes.some(h=>h.length>=3)){
    const packed=packRings(holes,origin);
    chunk.extra.push(['buildings.hole_offsets','u32',packed.offsets],['buildings.hole_coords','f32',packed.coords]);
   }
   // A final guard at the chunk boundary: no two opt-in footprints share an interior.
   const kept=keepSeparateBuildings(list,ringsOverlap);
   if(kept.length!==list.length){
    const re=packRings(kept.map(b=>b.ring),origin),rangeOffsets2=new Uint32Array(kept.length+1);
    let rr=0;kept.forEach((b,i)=>{rr+=(b.ranges||[]).length;rangeOffsets2[i+1]=rr;});
    const ranges2=new Float32Array(rr*4);let kk=0;
    for(const b of kept)for(const r of b.ranges||[]){ranges2[kk++]=r.cx-origin[0];ranges2[kk++]=r.cy-origin[1];ranges2[kk++]=r.w;ranges2[kk++]=r.d;}
    Object.assign(chunk.buildings,{count:kept.length,offsets:re.offsets,coords:re.coords,serial:serials(kept),
     lot:Uint32Array.from(kept,b=>lotIndex.get(b.lot)??NONE),kind:Uint8Array.from(kept,b=>codeFor(chunk,'buildings.kind',b.locked?b.kind:kind(b))),
     storeys:Uint8Array.from(kept,b=>b.locked?b.storeys:storeys(b)),roof:Uint8Array.from(kept,b=>codeFor(chunk,'buildings.roof',!b.locked&&roof?roof(b):b.roof||'gable')),
     material:Uint8Array.from(kept,b=>b.material?codeFor(chunk,'buildings.material',b.material):0),angle:Float32Array.from(kept,b=>b.angle||0),range_offsets:rangeOffsets2,ranges:ranges2});
    const holes2=kept.map(b=>Array.isArray(b.hole)&&b.hole.length>=3?b.hole:[]);
    if(holes2.some(h=>h.length>=3)){
     const hp=packRings(holes2,origin);
     const he=chunk.extra.find(([n])=>n==='buildings.hole_offsets'),hc=chunk.extra.find(([n])=>n==='buildings.hole_coords');
     if(he)he[2]=hp.offsets;else chunk.extra.push(['buildings.hole_offsets','u32',hp.offsets]);
     if(hc)hc[2]=hp.coords;else chunk.extra.push(['buildings.hole_coords','f32',hp.coords]);
    }
   }
   // The plan form (rect/L/T/U/courtyard/long) is a planning choice, kept beside the
   // building for the Inspector and tests; the roof enum still says how to draw it.
   const final=kept.length!==list.length?kept:list;
   if(!chunk.enums['buildings.form'])chunk.enums['buildings.form']=['rect'];
   chunk.extra.push(['buildings.form','u8',Uint8Array.from(final,b=>codeFor(chunk,'buildings.form',b.form||'rect'))]);
  }
 }
 if(props.length){
  // Wells and the like, each a point and a size.
  Object.assign(chunk.props,{count:props.length,coords:Float32Array.from(props.flatMap(p=>[p.at[0]-origin[0],p.at[1]-origin[1]])),serial:serials(props),
   kind:Uint8Array.from(props,p=>codeFor(chunk,'props.kind',p.kind)),size:Float32Array.from(props,p=>p.size||2)});
 }
 // The bounded fill can propose the same house in a different order.
 // Reserve locked ids first. Never recycle a vanished house's number.
 const registration=buildings.registration;
 if(registration){
  const {anchorSerials,first}=registration,used=new Set();
  const t=chunk.buildings;
  for(const b of buildings)if(b.locked)used.add(b.serial);
  const fixed=new Set(used);
  let next=first;
  for(let i=0;i<t.count;i++){
   if(fixed.has(t.serial[i]))continue;
   const {anchor,at}=buildingPlace(chunk,i);
   const match=anchorSerials.get(anchor)?.find(b=>!used.has(b.serial)&&
    Math.abs(b.at[0]-at[0])<=2&&Math.abs(b.at[1]-at[1])<=2);
   while(used.has(next))next++;
   t.serial[i]=match?match.serial:next++;
   used.add(t.serial[i]);
  }
 }
 for(const cls of ['streets','blocks','lots','buildings','props']){
  const t=chunk[cls];
  let top=-1;for(let i=0;i<t.count;i++)top=Math.max(top,t.serial[i]);
  chunk.next_serial[cls]=Math.max(top+1,cls==='buildings'?registration?.first||0:0);
 }
 return chunk;
}

import {constrainStreetPlan} from './cartovox-settlement-locked-streets.js';

/* Does a building's ring stand on another ring, or within `reach` metres of a line? */
function ringsMeet(a,b){
 for(const p of a)if(pointInRing(p,b))return true;
 for(const p of b)if(pointInRing(p,a))return true;
 for(let i=0;i<a.length;i++)for(let j=0;j<b.length;j++)if(segmentsCross(a[i],a[(i+1)%a.length],b[j],b[(j+1)%b.length]))return true;
 return false;
}
function segmentsCross(p,q,a,b){
 const d=(x,y,z)=>(z[0]-x[0])*(y[1]-x[1])-(z[1]-x[1])*(y[0]-x[0]);
 return d(p,q,a)*d(p,q,b)<0&&d(a,b,p)*d(a,b,q)<0;
}
function nearLine(ring,line,reach){
 for(let k=1;k<line.length;k++){
  for(const p of ring)if(distToSegment(p,line[k-1],line[k])<reach)return true;
  for(let i=0;i<ring.length;i++)if(segmentsCross(ring[i],ring[(i+1)%ring.length],line[k-1],line[k]))return true;
 }
 return false;
}

/**
 * The author's locked features (`spec.locked`, from the chunk a replan replaces,
 * cartovox-city-commands.js) put back into freshly planned fabric: each keeps its
 * geometry and its serial, and a planned building that would stand on a locked building
 * or in a locked street gives way. Frame metres. Changes the lists in place.
 */
export function keepLocked({streets,buildings},locked){
 const keepStreets=locked?.streets||[],keepBuildings=locked?.buildings||[];
 if(locked?.registration)buildings.registration=locked.registration;
 if(locked?.skeleton){
  // Crossing a through street is fine. Discard only a duplicate lane
  // running along it, then join the nearby dead ends to the new fabric.
  const fixed=locked.skeleton.map(f=>({id:f.serial,geometry:{coordinates:f.points},properties:{class:f.cls,width:f.width}}));
  const lanes=streets.filter(s=>!fixed.some(f=>s.points.every(p=>nearLine([p],f.geometry.coordinates,f.properties.width/2))));
  const lines=constrainStreetPlan(lanes.map(s=>({pts:s.points})),fixed,[],10,{seam:true});
  streets.length=0;
  for(const lane of lanes)streets.push(lane);
  for(const line of lines.slice(fixed.length+lanes.length)){
   const link={points:line.pts,width:line.width,role:line.role,cls:'local'};
   streets.push(link);
  }
 }
 if(!keepStreets.length&&!keepBuildings.length)return;
 const boxes=keepBuildings.map(b=>ringBox(b.ring)),lines=keepStreets.map(s=>({s,box:ringBox(s.points)}));
 const clash=b=>{
  const box=ringBox(b.ring);
  for(let k=0;k<keepBuildings.length;k++){const o=boxes[k];if(box.x0<=o.x1&&box.x1>=o.x0&&box.y0<=o.y1&&box.y1>=o.y0&&ringsMeet(b.ring,keepBuildings[k].ring))return true;}
  for(const {s,box:o} of lines){const r=s.width/2+.5;if(box.x0<=o.x1+r&&box.x1>=o.x0-r&&box.y0<=o.y1+r&&box.y1>=o.y0-r&&nearLine(b.ring,s.points,r))return true;}
  return false;
 };
 const kept=buildings.filter(b=>!clash(b));
 buildings.length=0;
 // One by one: a district's buildings can outnumber what a spread may pass.
 for(const b of kept)buildings.push(b);
 for(const b of keepBuildings)buildings.push({...b,locked:true,lot:null});
 for(const s of keepStreets)streets.push({...s,locked:true});
}

function boxOf(rings){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const ring of rings)for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return Number.isFinite(x0)?[x0,y0,x1,y1]:[-50,-50,50,50];
}

/**
 * Fill one district.
 * spec: {district, seed, recipe, boundary, pattern, density, ports}
 *  - recipe: today's settlement recipe v1 (population up to the city cap);
 *  - seed: the district seed; the whole-town district uses the city seed, so Phase 0
 *    plans exactly the town today's engine plans;
 *  - boundary: null for the whole town; a district's outline in the metropolis engine;
 *  - pattern: 'auto' or a planSeed archetype for the whole town; a district pattern
 *    (cartovox-city-districts.js PATTERNS) for a bounded district;
 *  - density, ports, people, type, era, edges, water, plazas, landmarks: a bounded
 *    district's own (cartovox-city-plan.js).
 * A spec with `network` (the arterial lines) fills the network chunk; one with a
 * `boundary` is a district of the metropolis engine, filled by its pattern, density and
 * ports (fillBounded below).
 * Returns {chunk, water, bridges, footprint, bbox, people, report}.
 */
/**
 * A town's built outline, hugging its blocks: the blocks laid on a 5 m grid, the streets
 * between them closed over (a closing of 15 m), a yard's width added round the edge and
 * the cells' outline traced and smoothed. Its gaps between the arms of a town are left
 * open, so the fields reach into them rather than a pale hull standing round the town.
 * Returns the outer rings, largest first.
 */
export function townOutline(rings){
 rings=rings.filter(r=>r.length>=3);
 if(!rings.length)return [];
 const cell=5,close=3,yard=1,pad=(close+yard+2)*cell;
 const [x0,y0,x1,y1]=boxOf(rings);
 const origin=[Math.floor((x0-pad)/cell)*cell,Math.floor((y0-pad)/cell)*cell];
 const cols=Math.ceil((x1+pad-origin[0])/cell)+1,rows=Math.ceil((y1+pad-origin[1])/cell)+1;
 if(cols*rows>4e6)return [convexHull(rings.flat())];
 let cells=new Uint8Array(cols*rows);
 // Each block's cells, by their centres (even-odd scanlines).
 for(const ring of rings){
  const b=boxOf([ring]),r0=Math.max(0,Math.floor((b[1]-origin[1])/cell)),r1=Math.min(rows-1,Math.ceil((b[3]-origin[1])/cell));
  for(let r=r0;r<=r1;r++){
   const y=origin[1]+(r+.5)*cell,xs=[];
   for(let i=0,j=ring.length-1;i<ring.length;j=i++){
    const a=ring[i],c=ring[j];
    if((a[1]>y)!==(c[1]>y))xs.push(a[0]+(y-a[1])*(c[0]-a[0])/(c[1]-a[1]));
   }
   xs.sort((p,q)=>p-q);
   for(let k=0;k+1<xs.length;k+=2){
    const c0=Math.max(0,Math.ceil((xs[k]-origin[0])/cell-.5)),c1=Math.min(cols-1,Math.floor((xs[k+1]-origin[0])/cell-.5));
    for(let c=c0;c<=c1;c++)cells[r*cols+c]=1;
   }
  }
 }
 const disc=radius=>{const out=[];for(let dy=-radius;dy<=radius;dy++)for(let dx=-radius;dx<=radius;dx++)if(dx*dx+dy*dy<=radius*radius+radius)out.push([dx,dy]);return out;};
 const grow=(src,radius)=>{
  const out=new Uint8Array(src.length),offsets=disc(radius);
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   if(!src[r*cols+c])continue;
   for(const [dx,dy] of offsets){const cc=c+dx,rr=r+dy;if(cc>=0&&rr>=0&&cc<cols&&rr<rows)out[rr*cols+cc]=1;}
  }
  return out;
 };
 const shrink=(src,radius)=>{
  const out=new Uint8Array(src.length),offsets=disc(radius);
  for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
   if(!src[r*cols+c])continue;
   let all=true;
   for(const [dx,dy] of offsets){const cc=c+dx,rr=r+dy;if(cc<0||rr<0||cc>=cols||rr>=rows||!src[rr*cols+cc]){all=false;break;}}
   if(all)out[r*cols+c]=1;
  }
  return out;
 };
 cells=grow(shrink(grow(cells,close),close),yard);
 const list=[];
 for(let i=0;i<cells.length;i++)if(cells[i])list.push(i);
 const loops=traceLoops({cols,rows,cell,origin},i=>cells[i]===1,list).filter(loop=>loopArea(loop)>=400);
 loops.sort((p,q)=>loopArea(q)-loopArea(p));
 // Cell steps smoothed off: a simplified, then rounded, outline.
 return loops.map(loop=>{
  let ring=simplifyRing(loop,cell*.6);
  for(let round=0;round<2;round++){
   const next=[];
   for(let k=0;k<ring.length;k++){const a=ring[k],b=ring[(k+1)%ring.length];next.push([.75*a[0]+.25*b[0],.75*a[1]+.25*b[1]],[.25*a[0]+.75*b[0],.25*a[1]+.75*b[1]]);}
   ring=next;
  }
  return ring.map(p=>[Math.round(p[0]*100)/100,Math.round(p[1]*100)/100]);
 });
}

/* The point of a ring deepest inside it, on a 2 m lattice: {at, depth}. */
function deepest(ring){
 const [x0,y0,x1,y1]=boxOf([ring]);
 let best=null;
 for(let x=x0+1;x<x1;x+=2)for(let y=y0+1;y<y1;y+=2){
  if(!pointInRing([x,y],ring))continue;
  let d=Infinity;
  for(let i=0;i<ring.length;i++)d=Math.min(d,distToSegment([x,y],ring[i],ring[(i+1)%ring.length]));
  if(!best||d>best.depth)best={at:[x,y],depth:d};
 }
 return best;
}

/**
 * A town's water in its market place, which had none drawn: its well, or in an oasis
 * town (a desert town with no river, lake or sea) the pool its springs fill, where the
 * place has room for one, the market's well where it has not. A desert oasis town of
 * 4,000 had no water anywhere on its sheet. Stands clear of the market house and the
 * stalls' buildings, on dry ground. Returns the props ({at, kind, size}).
 */
function townWater(town,{wet,oasis}){
 const market=town.blocks.find(b=>b.ward==='market');
 const inner=market&&deepest(market.ring);
 if(!inner)return [];
 const free=(p,clear)=>pointInRing(p,market.ring)&&!wet(p)&&!town.buildings.some(b=>pointInRing(p,b.ring)||b.ring.some((q,i)=>distToSegment(p,q,b.ring[(i+1)%b.ring.length])<clear));
 const round=p=>p.map(x=>Math.round(x*100)/100);
 const edge=p=>Math.min(...market.ring.map((q,i)=>distToSegment(p,q,market.ring[(i+1)%market.ring.length])));
 // Spots from the place's middle outwards, nearest first.
 const spots=[inner.at];
 for(const reach of [6,12,18,24])for(let k=0;k<8;k++)spots.push([inner.at[0]+reach*Det.cos(k*Math.PI/4),inner.at[1]+reach*Det.sin(k*Math.PI/4)]);
 // The pool: as wide as the place holds, up to 20 m, a few metres clear of its edge and
 // of the market house.
 if(oasis)for(let r=Math.min(10,inner.depth-6);r>=4;r--){
  const at=spots.find(p=>edge(p)>=r+4&&free(p,r+2));
  if(at)return [{at:round(at),kind:'pond',size:r*2,oasis:true}];
 }
 const at=spots.find(p=>free(p,2.5));
 return at?[{at:round(at),kind:'well',size:2.4}]:[];
}

/* How far apart a town's wells stand at the least, and its springs, metres; a town
   with more wells than room for them at that spacing has them closer. */
const WELL_APART_M=45,SPRING_APART_M=140;
/* Open places a well stands in, as a market place's does. */
const WELL_PLACES=new Set(['market','green']);

/* The deepest point of a ring at least `clear` metres from every building in `near`,
   or null: the open middle of a place, or the yard of a plot. */
function openSpot(ring,near,clear){
 const inner=deepest(ring);
 if(!inner||inner.depth<1.5)return null;
 const free=p=>pointInRing(p,ring)&&!near.some(b=>pointInRing(p,b.ring)||b.ring.some((q,i)=>distToSegment(p,q,b.ring[(i+1)%b.ring.length])<clear));
 const spots=[inner.at];
 for(const reach of [3,6,10])for(let k=0;k<8;k++)spots.push([inner.at[0]+reach*Det.cos(k*Math.PI/4),inner.at[1]+reach*Det.sin(k*Math.PI/4)]);
 const at=spots.find(free);
 return at?at.map(x=>Math.round(x*100)/100):null;
}

/* The candidates, chosen one at a time, each the furthest from every one chosen before,
   none nearer another than `apart` (then half of it, when that leaves too few): water
   points spread over a town as its streets were. Ties go to the earlier candidate. */
function spread(candidates,taken,count,apart){
 const out=[];
 for(const gap of [apart,apart/2]){
  while(out.length<count){
   let best=null,bestD=-1;
   candidates.forEach((c,k)=>{
    if(c.used)return;
    const d=Math.min(Infinity,...[...taken,...out].map(p=>Det.hypot(p[0]-c.at[0],p[1]-c.at[1])));
    // Places first, then the yards: a place's well wins over any yard's.
    const score=(c.place?1e6:0)+Math.min(d,1e5);
    if(d>=gap&&score>bestD){best=k;bestD=score;}
   });
   if(best===null)break;
   candidates[best].used=true;
   out.push(candidates[best].at);
  }
 }
 return out;
}

/**
 * The recipe's wells (waterSystem.wellCount), one by one: those the town has already (its
 * market's, a village's on its green or the pond there) count, and the rest stand in its open places (its
 * greens and other market places), then in the yards of its plots, spread over the town.
 * Before, a town of a world with 12 wells in its water plan drew one, in its market.
 * Returns the props ({at, kind: 'well', size}).
 */
function townWells(town,props,{wet,count,streets}){
 // A village's pond on its green is the water its first well would be.
 const have=props.filter(p=>p.kind==='well'||p.kind==='pond'&&!p.oasis).map(p=>p.at);
 const want=count-have.length;
 if(want<=0)return [];
 const byLot=new Map();
 for(const b of town.buildings)if(b.lot!==undefined)(byLot.get(b.lot)||byLot.set(b.lot,[]).get(b.lot)).push(b);
 const offStreet=p=>streets.every(s=>s.points.every((q,i)=>!i||distToSegment(p,s.points[i-1],q)>(s.width||4)/2+1.5));
 const candidates=[];
 const taken=new Set(props.map(p=>`${Math.round(p.at[0])},${Math.round(p.at[1])}`));
 for(const b of town.blocks){
  if(!WELL_PLACES.has(b.ward))continue;
  const at=openSpot(b.ring,town.buildings,2.5);
  if(at&&!wet(at)&&!taken.has(`${Math.round(at[0])},${Math.round(at[1])}`)&&offStreet(at))candidates.push({at,place:true});
 }
 // The yards: at most a few hundred plots looked at, evenly through the town's.
 const lots=town.lots.filter(l=>byLot.has(l.id)&&!WELL_PLACES.has(l.ward));
 const stride=Math.max(1,Math.ceil(lots.length/300));
 for(let k=0;k<lots.length;k+=stride){
  const at=openSpot(lots[k].ring,byLot.get(lots[k].id),2);
  if(at&&!wet(at)&&offStreet(at))candidates.push({at,place:false});
 }
 return spread(candidates,have,want,WELL_APART_M).map(at=>({at,kind:'well',size:2.4}));
}

/**
 * The recipe's springs (waterSystem.springCount), one by one, where springs rise: at the
 * foot of a slope, where the ground that climbs behind it levels out, or at the water's
 * edge; on level ground with no water, at the town's lowest open ground. Never in a
 * building, a street or the water; an oasis town's pool counts as one. Before, a town's
 * springs were not drawn at all. Returns the props ({at, kind: 'spring', size}).
 */
function townSprings(town,props,{wet,height,count,streets}){
 const want=count-props.filter(p=>p.kind==='pond'&&p.oasis).length;
 if(want<=0||!town.blocks.length)return [];
 const box=boxOf(town.blocks.map(b=>b.ring)),pad=Math.max(40,(box[2]-box[0]+box[3]-box[1])*.12);
 const [x0,y0,x1,y1]=[box[0]-pad,box[1]-pad,box[2]+pad,box[3]+pad],step=Math.max(8,(x1-x0+y1-y0)/120);
 const dirs=Array.from({length:8},(_,k)=>[Det.cos(k*Math.PI/4),Det.sin(k*Math.PI/4)]);
 const scored=[];
 for(let x=x0;x<=x1;x+=step)for(let y=y0;y<=y1;y+=step){
  const p=[x,y];
  if(wet(p))continue;
  const h=height(p);
  // The ground behind: how steeply it climbs in the steepest direction, 25 m out; here
  // the ground must be gentler than that (the foot, not the face).
  let climb=0,local=0,water=false,lower=0;
  for(const d of dirs){
   climb=Math.max(climb,(height([x+d[0]*25,y+d[1]*25])-h)/25);
   local=Math.max(local,Math.abs(height([x+d[0]*5,y+d[1]*5])-h)/5);
   if(wet([x+d[0]*10,y+d[1]*10]))water=true;
   lower+=height([x+d[0]*40,y+d[1]*40])-h;
  }
  // Level, dry ground: the hollows, then (on ground with none) the open ground nearest
  // the town's middle.
  const foot=climb>=.08&&local<=climb*.5;
  const score=foot?1+climb:water?1:lower>0?.01+Math.min(.5,lower/400):.001/(1+Det.hypot(x,y)/200);
  scored.push({at:[Math.round(x*100)/100,Math.round(y*100)/100],score});
 }
 scored.sort((a,b)=>b.score-a.score||a.at[0]-b.at[0]||a.at[1]-b.at[1]);
 const clearOf=springGround(town,streets);
 const out=[],near=props.map(p=>p.at);
 for(const gap of [SPRING_APART_M,SPRING_APART_M/2]){
  for(const c of scored){
   if(out.length>=want)break;
   if([...near,...out].some(q=>Det.hypot(q[0]-c.at[0],q[1]-c.at[1])<gap)||!clearOf(c.at))continue;
   out.push(c.at);
  }
 }
 return out.map(at=>({at,kind:'spring',size:5}));
}

/* Whether a spring may rise at a point: clear of houses by 4 m and of streets by 3 m past
   their kerbs, and in no block but an open one (a green, a park, a garden, a market), or
   with `yards` in any block's yard. */
function springGround(town,streets,{yards=false,clearance=4}={}){
 return p=>!town.buildings.some(b=>pointInRing(p,b.ring)||b.ring.some((q,i)=>distToSegment(p,q,b.ring[(i+1)%b.ring.length])<clearance))
  &&streets.every(s=>s.points.every((q,i)=>!i||distToSegment(p,s.points[i-1],q)>(s.width||4)/2+3))
  &&(yards||!town.blocks.some(b=>!['green','park','garden','market'].includes(b.ward)&&pointInRing(p,b.ring)));
}

/* A city district's springs: each where the plan read the ground for one (spec.springs),
   on the nearest open ground within 60 m inside the district, searched ring by ring, else
   (a quarter built wall to wall) in the nearest yard. */
function districtSprings(town,points,{wet,streets,boundary}){
 const out=[];
 const nearest=([x,y],clearOf,step=4)=>{
  for(let r=0;r<=60;r+=step){
   const n=r?Math.ceil(2*Math.PI*r/step):1;
   for(let k=0;k<n;k++){
    const p=[Math.round((x+r*Det.cos(2*Math.PI*k/n))*100)/100,Math.round((y+r*Det.sin(2*Math.PI*k/n))*100)/100];
    if(pointInRing(p,boundary)&&!wet(p)&&clearOf(p))return p;
   }
  }
  return null;
 };
 const open=springGround(town,streets),yard=springGround(town,streets,{yards:true});
 for(const point of points){
  // A walled yard may be only a little wider than the spring's
  // five-metre basin. Look between grid samples before giving up.
  const at=nearest(point,open)||nearest(point,yard)||
   nearest(point,springGround(town,streets,{yards:true,clearance:2.6}),1);
  if(at)out.push({at,kind:'spring',size:5});
 }
 return out;
}

/**
 * A village's heart, as villages had them: a pond on the green where the green has
 * room for one, else a well by the green or the market; and on a river or stream its
 * mill, the house that stands nearest the water, turned to a mill (`mill: true`, kind
 * 'mill'). Returns the props ({at, kind, size}: a pond's size is its width); marks the
 * mill in `town.buildings`.
 */
function villageHeart(town,{rivers,wet,streets,dry=false}){
 const props=[];
 const greens=town.blocks.filter(b=>b.ward==='green'||b.ward==='market');
 const heart=greens.map(b=>({b,in:deepest(b.ring)})).filter(g=>g.in)
  .sort((p,q)=>Det.hypot(...p.in.at)-Det.hypot(...q.in.at)||p.b.id-q.b.id)[0];
 if(heart){
  const r=Math.min(10,heart.in.depth-6),[cx,cy]=heart.in.at;
  const at=[Math.round(cx*100)/100,Math.round(cy*100)/100];
  // A village in dry country draws its water from its well, not a pond on its green.
  if(heart.b.ward==='green'&&r>=4&&!wet(at)&&!dry)props.push({at,kind:'pond',size:Math.round(r*20)/10});
  else props.push({at,kind:'well',size:2.4});
 }else{
  // A hamlet's well: by its lane where the lane comes nearest its middle, at the
  // lane's side.
  let best=null;
  for(const s of streets)for(let i=1;i<s.points.length;i++){
   const a=s.points[i-1],b=s.points[i],L=Det.hypot(b[0]-a[0],b[1]-a[1]);
   if(L<8||s.role==='approach')continue;
   const m=[(a[0]+b[0])/2,(a[1]+b[1])/2],d=Det.hypot(m[0],m[1]);
   if(!best||d<best.d)best={d,m,n:[-(b[1]-a[1])/L,(b[0]-a[0])/L],w:s.width||5};
  }
  if(best){
   const off=best.w/2+2.5,at=[best.m[0]+best.n[0]*off,best.m[1]+best.n[1]*off].map(x=>Math.round(x*100)/100);
   if(!wet(at)&&!town.buildings.some(b=>pointInRing(at,b.ring)))props.push({at,kind:'well',size:2.4});
  }
 }
 if(rivers.length){
  let mill=null,best=30;
  for(const b of town.buildings){
   if(b.church||b.castle||b.locked)continue;
   const c=centroid(b.ring);
   for(const ring of rivers)for(let i=0;i<ring.length;i++){
    const d=distToSegment(c,ring[i],ring[(i+1)%ring.length]);
    if(d<best){best=d;mill=b;}
   }
  }
  if(mill){mill.mill=true;mill.kind='mill';}
 }
 return props;
}

/* A hamlet's road and the ways into it: its main street, its roads in and its bridges
   and landing, each road in carried on to the main street where the back lane it met is
   gone. */
function hamletLanes(streets){
 const kept=streets.filter(s=>['main','approach','bridge','quay'].includes(s.role));
 const main=kept.filter(s=>s.role==='main');
 if(!main.length)return streets;
 // A road in already carried on by another piece of itself is left as it is.
 const touches=(p,own)=>kept.some(s=>s!==own&&s.points.some((q,i)=>i&&distToSegment(p,s.points[i-1],q)<3));
 for(const s of kept){
  if(s.role!=='approach')continue;
  const inner=Det.hypot(...s.points[0])<Det.hypot(...s.points.at(-1))?0:s.points.length-1,p=s.points[inner];
  if(touches(p,s))continue;
  let best=null;
  for(const m of main)for(let i=1;i<m.points.length;i++){
   const a=m.points[i-1],b=m.points[i],d=[b[0]-a[0],b[1]-a[1]],l2=d[0]*d[0]+d[1]*d[1]||1;
   const t=Math.max(0,Math.min(1,((p[0]-a[0])*d[0]+(p[1]-a[1])*d[1])/l2)),q=[a[0]+d[0]*t,a[1]+d[1]*t],g=Det.hypot(q[0]-p[0],q[1]-p[1]);
   if(!best||g<best.g)best={g,q};
  }
  if(!best||best.g>160)continue;
  s.points=inner?[...s.points,best.q]:[best.q,...s.points];
 }
 return kept;
}

/* A rectangle w (along u) by d (along v) about c, as a ring. */
function frameRect(c,u,v,w,d){
 return [[-w/2,-d/2],[w/2,-d/2],[w/2,d/2],[-w/2,d/2]].map(([a,b])=>[c[0]+u[0]*a+v[0]*b,c[1]+u[1]*a+v[1]*b]);
}

/**
 * A farmhouse's farmstead: its barn across a yard behind it and, where its close has the
 * room, a byre or a cart shed down one side of the yard, each standing clear of the
 * close's hedges. A croft with its farmhouse alone read as a cottage in a long garden.
 * Returns the new buildings ({kind: 'barn'}), which house no one.
 */
function farmsteads(town,seed){
 const lots=new Map(town.lots.map(l=>[l.id,l])),out=[];
 for(const b of town.buildings){
  if(b.ward!=='toft'||b.church||b.castle)continue;
  const lot=lots.get(b.lot);
  if(!lot||lot.glebe)continue;
  const rnd=random((seed^Math.imul(lot.id>>>0,0x9e3779b1))>>>0);
  const u=[Det.cos(b.angle),Det.sin(b.angle)],h=centroid(b.ring),l=centroid(lot.ring);
  let v=[-u[1],u[0]];
  // Back from the lane: away from the frontage's street, else into the close.
  const away=lot.frontage?[l[0]-lot.frontage.mid[0],l[1]-lot.frontage.mid[1]]:[l[0]-h[0],l[1]-h[1]];
  if(away[0]*v[0]+away[1]*v[1]<0)v=[-v[0],-v[1]];
  let u0=Infinity,u1=-Infinity,v1=-Infinity;
  for(const p of b.ring){const du=(p[0]-h[0])*u[0]+(p[1]-h[1])*u[1],dv=(p[0]-h[0])*v[0]+(p[1]-h[1])*v[1];u0=Math.min(u0,du);u1=Math.max(u1,du);v1=Math.max(v1,dv);}
  const clear=ring=>ring.every(p=>pointInRing(p,lot.ring)&&lot.ring.every((q,j)=>distToSegment(p,q,lot.ring[(j+1)%lot.ring.length])>=1.5))
   &&!ring.some(p=>pointInRing(p,b.ring));
  const at=(du,dv)=>[h[0]+u[0]*du+v[0]*dv,h[1]+u[1]*du+v[1]*dv];
  const yard=5+rnd()*4,shift=(rnd()-.5)*(u1-u0)*.4;
  let barn=null;
  for(const k of [1,.8,.62]){
   const w=(13+rnd()*7)*k,d=6.5+rnd()*1.5,ring=frameRect(at(shift,v1+yard+d/2),u,v,w,d);
   if(clear(ring)){barn={ring,c:at(shift,v1+yard+d/2),w,d};break;}
  }
  if(!barn)continue;
  out.push({ring:barn.ring,ranges:[{cx:barn.c[0],cy:barn.c[1],w:barn.w,d:barn.d}],roof:'gable',ward:'toft',lot:lot.id,angle:b.angle,area:barn.w*barn.d,frontage:false,kind:'barn'});
  // The byre down one side of the yard, beside the house and up to the barn's front,
  // so house, byre and barn close three sides of the yard.
  if(lot.area<1300)continue;
  const side=rnd()<.5?-1:1,len=yard+3,wide=5+rnd()*1.5;
  for(const s of [side,-side]){
   const c=at(s>0?u1+1.5+wide/2:u0-1.5-wide/2,v1-4+len/2),ring=frameRect(c,u,v,wide,len);
   if(clear(ring)&&!ring.some(p=>pointInRing(p,barn.ring))){
    out.push({ring,ranges:[{cx:c[0],cy:c[1],w:wide,d:len}],roof:'gable',ward:'toft',lot:lot.id,angle:b.angle,area:wide*len,frontage:false,kind:'barn'});
    break;
   }
  }
 }
 return out;
}

/* Towns up to this size have their coaching inns and market house laid by marketTown. */
const MARKET_TOWN_MAX=30000;
/* The streets a coaching inn stands on: the town's high streets and its roads in. */
const INN_STREETS=new Set(['main','spoke','approach','bridge-street']);
/* The quarters whose house plots an inn may take: the town's own houses, not a manor's. */
const INN_WARDS=new Set(['townhouse','residential','craft','docks']);

/**
 * A market town's coaching inns and its market house. The inns stand on the high street
 * where the roads come in and by the market: each takes a house plot on it, its front
 * range across the plot's frontage with the carriage way through it, and a stable range
 * down one side of the long yard behind. The market house, an open hall on posts with a
 * room over it, stands at one end of the market place. Replaces the houses the inns take
 * (in place) and returns the market house ({kind}); the market house houses no one.
 */
function marketTown(town,streets,{seed,population}){
 const out=[];
 const lots=new Map(town.lots.map(l=>[l.id,l]));
 const market=town.blocks.find(b=>b.ward==='market');
 const middle=market?market.centroid:[0,0];
 // Where the roads come into the town: the inner ends of its roads in.
 const entries=streets.filter(s=>s.role==='approach').map(s=>{
  const a=s.points[0],z=s.points.at(-1);
  return Det.hypot(a[0]-middle[0],a[1]-middle[1])<Det.hypot(z[0]-middle[0],z[1]-middle[1])?a:z;
 });
 const homes=town.buildings.filter(b=>{
  const lot=lots.get(b.lot);
  if(!lot?.frontage||b.church||b.kind||b.castle||!INN_WARDS.has(b.ward))return false;
  const street=lot.frontage.street;
  return street.cls>=CLASS.TOWN&&(INN_STREETS.has(street.role)||street.cls>=CLASS.MAIN&&street.role!=='quay');
 });
 const count=Math.max(1,Math.min(5,Math.round(population/1500)));
 const inns=[];
 for(const target of [middle,...entries]){
  if(inns.length>=count)break;
  // The nearest house on the high street with the room behind it for the yard.
  const near=homes.map(b=>{const c=centroid(b.ring);return {b,c,d:Det.hypot(c[0]-target[0],c[1]-target[1])};})
   .filter(x=>x.d<=160&&!x.b.kind&&!inns.some(inn=>Det.hypot(inn.c[0]-x.c[0],inn.c[1]-x.c[1])<70)).sort((p,q)=>p.d-q.d);
  for(const {b,c} of near){
   const inn=innOn(b,lots.get(b.lot),seed);
   if(!inn)continue;
   Object.assign(b,inn);
   inns.push({c});
   break;
  }
 }
 // The market house at one end of the market place, along its length.
 if(market&&market.area>=900){
  const box=market.box||orientedBox(market.ring),u=box.axis,v=[-u[1],u[0]];
  const w=Math.min(22,box.long*.3),d=Math.min(9,box.short*.3);
  for(const along of [.28,-.28,.15,-.15]){
   const c=[box.centre[0]+u[0]*box.long*along,box.centre[1]+u[1]*box.long*along],ring=frameRect(c,u,v,w,d);
   if(w<10||!ring.every(p=>pointInRing(p,market.ring)))continue;
   out.push({ring,ranges:[{cx:c[0],cy:c[1],w,d}],roof:'hip',ward:'market',lot:null,angle:Det.atan2(u[1],u[0]),area:w*d,frontage:false,kind:'hall'});
   break;
  }
 }
 return out;
}

/* A house on a high street plot rebuilt as a coaching inn (the fields to assign to it),
   or null where the plot has no room for its yard. */
function innOn(house,lot,seed){
 if(!lot)return null;
 const rnd=random((seed^Math.imul((lot.id>>>0)+7,0x85ebca6b))>>>0);
 const u=[Det.cos(house.angle),Det.sin(house.angle)],h=centroid(house.ring),l=centroid(lot.ring);
 let v=[-u[1],u[0]];
 if((l[0]-lot.frontage.mid[0])*v[0]+(l[1]-lot.frontage.mid[1])*v[1]<0)v=[-v[0],-v[1]];
 // The house's own frontage: its extent along the street and its front wall.
 let u0=Infinity,u1=-Infinity,v0=Infinity;
 for(const p of house.ring){const du=(p[0]-h[0])*u[0]+(p[1]-h[1])*u[1],dv=(p[0]-h[0])*v[0]+(p[1]-h[1])*v[1];u0=Math.min(u0,du);u1=Math.max(u1,du);v0=Math.min(v0,dv);}
 const width=u1-u0;
 if(width<7)return null;
 const at=(du,dv)=>[h[0]+u[0]*du+v[0]*dv,h[1]+u[1]*du+v[1]*dv];
 const front=Math.min(11,Math.max(8,width*.6)),side=Math.min(6,width*.42),flip=rnd()<.5;
 // The stable range down the yard's far side, as long as the plot allows.
 for(const length of [30,24,18,13,9]){
  const s0=flip?u0:u1-side,s1=flip?u0+side:u1;
  const local=[[u0,v0],[u1,v0],[u1,v0+front],...(flip?[[s1,v0+front],[s1,v0+front+length],[s0,v0+front+length]]
   :[[s1,v0+front+length],[s0,v0+front+length],[s0,v0+front]]),[u0,v0+front]];
  const ring=local.map(([du,dv])=>at(du,dv));
  if(!ring.every(p=>pointInRing(p,lot.ring)||lot.ring.some((q,j)=>distToSegment(p,q,lot.ring[(j+1)%lot.ring.length])<.6)))continue;
  const fc=at((u0+u1)/2,v0+front/2),sc=at((s0+s1)/2,v0+front+length/2);
  return {ring,ranges:[{cx:fc[0],cy:fc[1],w:width,d:front},{cx:sc[0],cy:sc[1],w:side,d:length}],roof:'gable',area:width*front+side*length,kind:'inn'};
 }
 // A plot too shallow for a stable range: the house itself, if it is broad enough to have
 // a carriage way through it, is the inn, its yard behind it.
 return width>=9?{kind:'inn'}:null;
}

import {scorePattern,frontageBearings} from './cartovox-city-districts.js';
import {valleyAxis} from './cartovox-city-terrain.js';
import {fieldTerrain} from './cartovox-settlement-terrain.js';

export function fillDistrict(spec){
 if(spec.network)return fillNetwork(spec);
 if(spec.boundary){
  // A whole-town ward already has its primary streets. On local refill
  // inherit a supported pattern, but never turn an unsupported parent
  // archetype (crossroads, hilltop, harbour...) into the default grid.
  if(spec.type==='town'){
   const bearings=frontageBearings(spec.boundary,spec.edges);
   const inherited=spec.pattern;
   const pattern=scorePattern({type:'town',pattern:inherited,allowGrid:inherited==='grid'},
    {bearings,water:inherited==='harbour'?1:0,slope:inherited==='hilltop'?.1:0,
     style:spec.recipe?.settlement?.districtPattern||inherited});
   return fillBounded({...spec,pattern});
  }
  return fillBounded(spec);
 }
 const recipe={...spec.recipe,seed:spec.seed>>>0};
 if(spec.pattern&&spec.pattern!=='auto')recipe.layout=spec.pattern;
 // spec.density and spec.ports are read once districts carry their own density and
 // share ports along arterials (Phase 1); the whole-town district has neither.
 const options=townOptions(recipe);
 options.buildingForms=!!recipe.settlement?.buildingForms;
 options.medina=recipe.cityStyle==='walled-medina';
 options.flatCourtyard=!!recipe.settlement?.flatRoofs;
 if(spec.ground){
  // Real or drawn ground: the plan stands on the field's heights, and is a hilltop
  // plan exactly when the field puts a summit under the town (§6B.3).
  options.field=fieldFromDocument(spec.ground.meta,spec.ground.height,spec.ground.water);
  const chosen=options.archetype||chooseArchetype(recipe,streams(recipe.seed>>>0).stream('plan.archetype'));
  if(chosen==='hilltop'&&spec.site_form!=='summit')options.archetype='organic';
  if(!recipe.layout&&!options.site){
   const relief=fieldTerrain(options.field,{radius:200});
   if(relief.prominence>=8&&relief.hill_m<=relief.prominence)options.archetype='hilltop';
   else if(spec.site_form==='valley'){
    const axis=valleyAxis(options.field);
    if(axis!==null){options.archetype='linear';options.valleyAxis=axis;}
   }
  }
  if(spec.site_form==='summit'&&!recipe.layout)options.archetype='hilltop';
 }
 const town=planTown(recipe,options);
 const village=town.village;
 let streets=frontedQuays(streetPieces(town,village),town.buildings);
 streets.push(...bridgeRoads(streets,village));
 // A hamlet's farmsteads stand in their closes off its road and a lane or two: the
 // back lanes, loops and alleys a village's plan lays round them are its closes' hedges
 // and the fields' edge, not lanes.
 if(town.hamlet)streets=hamletLanes(streets);
 if(options.field)streets=extendApproaches(streets,options.field,town.builtRadius);
 keepLocked({streets,buildings:town.buildings},spec.locked);
 // The roads out of a town with none of its own, first as the town alone would lay them:
 // on open ground, and on ground drawn or given with no road to it (a hill town drawn on
 // blank ground had its streets stop at its edge).
 const roadsOut=!streets.some(s=>s.role==='approach');
 // The town itself, before any road out over the fields: the sheet is laid round it. On
 // open ground that is without the planner's roads in, which start half as far again out
 // as its plan's radius: a port of 6,000 drawn out along its shore had a sheet 1.8 km
 // across for a town 400 m wide, its fields a patch in one corner of it.
 // (A village's sheet keeps them: its woods and assarts beyond the clearing need the room.)
 // On given ground its roads run on to the ground's edge, which a terrain edit can put
 // kilometres off: a town of 3,500 on a volcano's flank had a sheet 2.1 by 2.8 km with
 // the town crammed against its east edge, its roads' far ends in the west.
 const own=s=>village||s.role!=='approach';
 let fabric=[...town.blocks.map(b=>b.ring),...town.buildings.map(b=>b.ring),...streets.filter(own).map(s=>s.points)];
 let core=boxOf(fabric);
 // A town whose planner kept none of its roads in has them laid from it: on its recipe's
 // bearings where it has some (a river town of 3,000 with roads from the north, east and
 // south had two roads on seeded bearings instead), else on bearings fixed by its seed.
 const asked=lostRoads(recipe,[],core);
 let out=roadsOut?blankRoads(town,streets,core,recipe,null,asked.length?asked:null,options.field||null):[];
 // The roads in run on over the fields to the sheet's edge: the planner stops them a
 // short way out, and on open ground they ended in a field two hundred metres short.
 if(!options.field&&!roadsOut){
  const bodies=(town.site?.bodies||[]).map(body=>body.ring).filter(ring=>ring?.length>=3);
  streets=extendApproaches(streets,{extent:townSheet(core),heightAt:()=>0,isWet:p=>bodies.some(ring=>pointInRing(p,ring))||options.obstacles.some(ring=>pointInRing(p,ring))},town.builtRadius);
 }
 // A realm's seat (or a town that asks for one) raises its castle on the town's most
 // defensible ground, clear of those roads, clearing the houses and lanes there
 // (cartovox-city-citadel.js). The sheet takes it in, and the roads out are laid again
 // round it, so they still reach the sheet's edge.
 const bodies=(town.site?.bodies||[]).map(body=>body.ring).filter(ring=>ring?.length>=3);
 const wet=options.field?p=>options.field.isWet(p):p=>bodies.some(ring=>pointInRing(p,ring))||options.obstacles.some(ring=>pointInRing(p,ring));
 let citadel=null,castle=[];
 const ground=siteTerrain(recipe,{radius:town.radius,archetype:town.archetype,hillRadius:Math.max(60,town.radius*1.5),field:options.field||null});
 {
  const site=siteTownCitadel(recipe,{town,streets:[...streets,...out],height:p=>ground.height(p),wet,seed:rngHash(recipe.seed^0xc17ade1)});
  if(site){
   castle=carveCitadel(site,{owner:true,streets,blocks:town.blocks,lots:town.lots,buildings:town.buildings});
   const {plan,walls}=citadelPlan(site);
   citadel={plan:{...plan,district:spec.district},walls};
   fabric=[...town.blocks.map(b=>b.ring),...town.buildings.map(b=>b.ring),...castle.map(b=>b.ring),...streets.filter(own).map(s=>s.points)];
   core=boxOf(fabric);
   if(roadsOut)out=blankRoads(town,streets.filter(s=>!s.castle),core,recipe,plan.footprint,asked.length?asked:null,options.field||null);
  }
 }
 const homes=town.buildings.length;
 // A village's heart: its pond on the green, or its well; and its mill by the water.
 const heart=village?villageHeart(town,{rivers:options.field?options.field.water.filter(w=>w.kind==='river'&&w.polygon).map(w=>w.polygon)
  :(town.site?.bodies||[]).filter(body=>body.kind==='river'&&body.ring?.length>=3).map(body=>body.ring),wet,streets,dry:['desert','steppe'].includes(recipe.settlement.biome)}):[];
 // The farmhouses' barns and byres round their yards: they house no one.
 if(village)town.buildings.push(...farmsteads(town,recipe.seed>>>0));
 // A market town's coaching inns on its high street, and its market house.
 else if(recipe.settlement.population<=MARKET_TOWN_MAX)town.buildings.push(...marketTown(town,streets,{seed:recipe.seed>>>0,population:recipe.settlement.population}));
 // A town's well in its market place; an oasis town's spring-fed pool there.
 const waterPlan=validateWaterSystem(recipe.waterSystem);
 if(!village)heart.push(...townWater(town,{wet,oasis:recipe.settlement.biome==='desert'&&waterPlan.surface==='none'&&!options.field?.water?.length}));
 // A village within a day's ride of its faith's seat has its abbey by it, and a lane
 // from the abbey's gate to the village.
 let abbey=null;
 if(village&&!town.hamlet&&recipe.worldContext?.faith_seat){
  abbey=faithOf(recipe)!=='auto'?null:siteAbbey(town,{streets:[...streets,...out],wet,seed:rngHash(recipe.seed^0xabbe7)});
  if(abbey){
   town.blocks.push(abbey.block);town.lots.push(abbey.lot);town.buildings.push(...abbey.buildings);
   if(abbey.lane)streets.push(abbey.lane);
   fabric.push(abbey.block.ring);
  }
 }
 town.buildings.push(...castle);
 // The rest of the recipe's wells and springs, each drawn where it belongs, clear of the
 // castle and the abbey.
 heart.push(...townWells(town,heart,{wet,count:waterPlan.wellCount,streets}));
 heart.push(...townSprings(town,heart,{wet,height:p=>ground.height(p),count:waterPlan.springCount,streets:[...streets,...out]}));
 // Every road in reaches the sheet's edge: one the plan lost (across the river from the
 // town, say) leaves from the street end furthest out its way. A market town by a river
 // had one of its three roads; the road over its bridge stopped at the bridgehead.
 if(!options.field&&!roadsOut){
  const lost=lostRoads(recipe,streets,core);
  if(lost.length)out.push(...blankRoads(town,streets.filter(s=>!s.castle),core,recipe,citadel?.plan?.footprint||null,lost));
  // The planner's roads in stop at the sheet's edge.
  const sheet=townSheet(core);
  streets=streets.map(s=>s.role==='approach'?{...s,points:withinSheet(s.points,sheet,core)}:s).filter(s=>s.points.length>=2);
 }
 streets.push(...out);
 const sea=town.site?.bodies?.findIndex(body=>body.kind==='coast'&&body.ring?.length>=3);
 const basin=!village&&sea>=0&&townBasin(town.shore,{polygon:town.site.bodies[sea].ring,id:`site-${sea+1}`},streets,options.field);
 const bbox=boxOf([...fabric,...streets.map(s=>s.points),...heart.map(p=>[p.at])]);
 const origin=[Math.round((bbox[0]+bbox[2])/2),Math.round((bbox[1]+bbox[3])/2)];
 // Nothing stands in water the author drew: a river or a lake drawn over the town's
 // middle takes the church or the hall that stood where it now runs.
 // (A river's own grid is coarser than its banks: a drawn river is measured from its line.)
 if(options.field?.water?.some(w=>w.source==='authored')){
  const rivers=options.field.water.filter(w=>w.source==='authored'&&w.centreline?.length>=2&&w.width_m>0);
  const inRiver=p=>rivers.some(w=>{for(let k=1;k<w.centreline.length;k++)if(distToSegment(p,w.centreline[k-1],w.centreline[k])<w.width_m/2)return true;return false;});
  town.buildings=town.buildings.filter(b=>!wet(centroid(b.ring))&&!b.ring.some(inRiver));
 }
 if(recipe.settlement?.buildingForms)for(const [i,b] of town.buildings.entries())b.material=roofMaterialFor(b,recipe,i,recipe.seed>>>0);
 const chunk=chunkFrom(spec.district,origin,{streets,blocks:town.blocks,lots:town.lots,buildings:town.buildings,props:heart},
  {kind:b=>worldly(b.kind,recipe)||(b.church?'church':BUILDING_KIND[b.ward]||'house'),storeys:b=>b.castle||b.abbey?b.storeys:b.church||b.kind==='barn'?1:STOREYS[b.ward]||1,roof:roofFor(recipe),
   forms:!!recipe.settlement?.buildingForms,
   core:[0,0],reach:Math.max(300,town.builtRadius||1000)});

 // The site water the plan stood beside, and water the author drew.
 const water=[];
 // A braided or anastomosing river keeps its bars and islands, as a city's does
 // (cartovox-city-plan.js siteWater): a town's dropped them, so a delta village's river
 // of several channels round its islands was drawn as one broad channel.
 const bars=(town.site?.bars||[]).filter(bar=>!bar.lake&&bar.points?.length>=3);
 const rings=list=>list.map(bar=>bar.points.map(p=>[p[0],p[1]]));
 for(const [i,body] of (town.site?.bodies||[]).entries()){
  const ring=body.ring;
  if(!ring||ring.length<3)continue;
  const kind=body.kind==='coast'?'sea':body.kind==='lake'?'lake':'river';
  const split=kind==='river'&&bars.length?{bars:rings(bars.filter(bar=>!bar.island)),islands:rings(bars.filter(bar=>bar.island))}:{};
  for(const key of Object.keys(split))if(!split[key].length)delete split[key];
  water.push({id:`site-${i+1}`,kind,polygon:ring.map(p=>[p[0],p[1]]),source:'site',...split,...(siteName(body)?{name:siteName(body)}:{})});
 }
 options.obstacles.forEach((ring,i)=>water.push({id:`authored-${i+1}`,kind:'lake',polygon:ring,source:'authored'}));
 const bridges=(town.bridges||[]).map((bridge,i)=>({id:`${spec.district}:bridge:${i}`,a:[bridge.a[0],bridge.a[1]],b:[bridge.b[0],bridge.b[1]],width:bridge.width}));
 const outline=townOutline(town.blocks.map(b=>b.ring));
 const footprint=outline[0]||[];
 // A walled town's wall: one circuit of straight runs standing off its built edge, as
 // Settlement Studio builds it (cartovox-settlement-outline.js); the painter stops it at
 // the water and gates it where the roads cross. Before, a town the city builder planned
 // whole had no wall at all, a capital of 14,000 among them, only its castle's curtain.
 // A village asked for walls (a frontier village, a fort's) is closed with a palisade,
 // a timber fence on a bank with no towers, round its crofts: before, a frontier fort's
 // village of 800 asked for walls and had none.
 const walls=[];
 if(recipe.settlement.walls===true&&!town.hamlet&&town.blocks.length){
  const R=town.radius,round=([x,y])=>[Math.round(x*100)/100,Math.round(y*100)/100];
  // The wall hugs the built town: the blocks with houses on them and its open places,
  // not blocks left empty round the castle's site or gardened at the outskirts, which
  // drew a capital's wall out round its castle and a field beside it.
  const homes=new Set(town.buildings.filter(b=>!b.castle&&!b.abbey).map(b=>b.lot));
  const built=new Set(town.lots.filter(l=>homes.has(l.id)).map(l=>l.block));
  let walled=town.blocks.filter(b=>built.has(b.id)||['market','temple','green'].includes(b.ward));
  if(!walled.length)walled=town.blocks;
  // By a river, as Settlement Studio builds it: a town built on both banks (or a quarter of
  // its blocks across the river) is walled round both, the river let in only along the
  // reach between them; one built on one bank is walled round that bank, and the river is
  // its defence on that side. Before, a town on one bank had its wall carried over the
  // river and round a strip of the far bank's fields.
  const site=town.site,river=(site?.bodies||[]).find(body=>body.kind==='river'&&body.ring?.length>=3);
  let fill=[],fillWithin=null,clear=null,oneBank=false;
  if(river&&site.side){
   const across=walled.filter(b=>site.side(b.centroid)<0).length;
   if(site.straddle||across>=walled.length*.25){
    const hull=convexHull(walled.flatMap(b=>b.ring));
    fill=[river.ring];fillWithin=p=>pointInRing(p,hull);
   }else{
    walled=walled.filter(b=>site.side(b.centroid)>0);
    clear=p=>site.side(p)<0;oneBank=true;
   }
  }
  // When the town wraps round a lake, defend the shore as one stretch.
  // Closing only on the blocks draws a wall down the strand, with chains
  // across little inlets. The lake itself closes the gap between the arms.
  const lake=site?.bodies?.find(body=>body.kind==='lake'&&body.ring?.length>=3);
  if(lake&&!river){
   const hull=convexHull(walled.flatMap(b=>b.ring));
   fill=[lake.ring];fillWithin=p=>pointInRing(p,hull);
  }
  // A town's castle stands within its wall, the circuit carried round its ditch: sited on
  // the town's edge, it stood outside a walled border town of 5,000, its gate on the
  // fields. A neck of ground joins it to the nearest houses, so the wall runs round the
  // two as one rather than round the hull of both and the fields between.
  const keep=[];
  const fort=citadel?.plan?.footprint;
  // (A castle on a hill town's top, within its streets, is walled with them.)
  const within=fort?.length>=3&&pointInRing(centroid(fort),convexHull(walled.flatMap(b=>b.ring)));
  if(fort?.length>=3&&!within&&!(oneBank&&clear(centroid(fort)))){
   let near=null;
   for(const p of fort)for(const b of walled)for(const q of b.ring){const d=Det.hypot(p[0]-q[0],p[1]-q[1]);if(!near||d<near.d)near={d,p,q};}
   if(near&&near.d<=R*.5){
    keep.push(fort);
    const {p,q,d}=near,half=Math.min(30,Math.max(12,R*.08));
    if(d>1){const n=[-(q[1]-p[1])/d*half,(q[0]-p[0])/d*half];keep.push([[p[0]+n[0],p[1]+n[1]],[q[0]+n[0],q[1]+n[1]],[q[0]-n[0],q[1]-n[1]],[p[0]-n[0],p[1]-n[1]]]);}
   }
  }
  // A patrol lane has a fixed width. Scaling it with the city radius, then
  // convexifying the perimeter, put entire fields inside the outer curtain.
  const broad=R>300;
  const ring=walled.length?wallCircuit([...walled.map(b=>b.ring),...keep],{
   cell:Math.min(4,Math.max(2.5,R/110)),close:Math.max(22,Math.min(27,R*.09)),
   standoff:broad?10:townWallClearance(R,fill.length>0),fill,fillWithin,clear,
   maxRuns:broad?60:30,hull:!broad&&!keep.length,
  }):null;
  if(ring&&ring.length>=3){
   const wall=village?{id:`${spec.district}:palisade`,ring:ring.map(round),width_m:1.5,era:null,name:'Palisade',towers:false}
    :{id:`${spec.district}:town-wall`,ring:ring.map(round),width_m:3,era:null,name:'Town wall'};
   // A one-bank town's circuit closes along the river: only its runs on dry ground are
   // built, each ending at the bank.
   if(oneBank){
    const runs=dryRuns(ring,p=>pointInRing(p,river.ring));
    if(runs.length)wall.runs=runs.map(run=>run.map(round));
    // Where a bridge leaves the town over the river, a gate stands at its foot.
    for(const [k,bridge] of (town.bridges||[]).entries()){
     const foot=site.side(bridge.a)>0?bridge.a:bridge.b,far=foot===bridge.a?bridge.b:bridge.a;
     const l=Det.hypot(far[0]-foot[0],far[1]-foot[1]);
     if(!l||site.side(foot)<=0)continue;
     const n=[-(far[1]-foot[1])/l,(far[0]-foot[0])/l],half=(bridge.width||6)/2+5;
     walls.push({id:`${spec.district}:bridge-gate-${k+1}`,line:[[foot[0]-n[0]*half,foot[1]-n[1]*half],[foot[0]+n[0]*half,foot[1]+n[1]*half]].map(round),gates:[round(foot)],width_m:3,era:null,name:'Bridge gate',towers:false});
    }
   }
   walls.unshift(wall);
  }
 }
 // People to a house: the planner's own (its town's people over the houses it aimed
 // for: more at a crossroads, where it planned more to a plot).
 const population=recipe.settlement.population,density=Number.isFinite(town.target)&&town.target>0?population/town.target
  :recipe.settlement.urbanDensity||(town.hamlet?FARMSTEAD_PEOPLE:village?4:8);
 // The planner stops within a band of the houses a town needs (from 85%), so a plan keeps
 // its own shape rather than being stretched to a count; a plan a little short has its
 // houses a little fuller, up to a sixth more each, rather than leaving the rest of the
 // town's people out (a market town of 3,000 placed 2,744). A plan the ground held well
 // short still says so.
 const fuller=Number.isFinite(town.target)&&homes>0?Math.max(1,Math.min(7/6,town.target/homes)):1;
 const placed=Math.min(population,Math.round(homes*density*fuller));
 assignUses(chunk,{spec,town,streets,water,people:placed});
 return {
  ...(basin?{harbours:[basin]}:{}),
  chunk,water,bridges,footprint,outline,bbox,core,...(citadel?{citadel}:{}),...(walls.length?{walls}:{}),
  people:placed,
  report:{archetype:town.archetype,detail_band:town.band,plan_radius_m:town.radius,built_radius_m:Math.round(town.builtRadius),
   calibration:town.calibration,notes:town.notes||[],gardened_blocks:town.gardened||0},
 };
}

/* ---- bounded districts (the metropolis engine) ---------------------------- */

/* Ground a block of each kind of district is laid out on, in square metres. A denser
   district has smaller blocks. */
export const BLOCK_M2={'old-town':1700,market:2000,residential:2600,craft:2200,town:2600,docks:3600,warehouse:3800,industry:9000,slums:1400,wealthy:5200,
 temple:3000,civic:4600,university:7000,park:40000,square:40000,green:40000,cemetery:22000,farm:30000,suburb:6500,barracks:9000};
/* Storeys a house of each kind of district stands, lowest and highest. */
export const STOREY_RANGE={'old-town':[3,5],market:[2,4],residential:[2,4],craft:[2,3],town:[2,3],docks:[2,3],warehouse:[2,4],industry:[1,2],slums:[2,4],
 wealthy:[2,3],temple:[2,3],civic:[2,3],university:[2,3],park:[1,1],square:[1,1],green:[1,1],cemetery:[1,1],farm:[1,1],suburb:[1,2],barracks:[2,3]};
/* How much of a building's floor people live on, by ward. */
const DWELLING={market:0,temple:0,industry:.1,warehouse:.1,civic:.2,university:.5,park:0,cemetery:0,tannery:.4,smithy:.6,shambles:.6,guild:.2};
/* The fewest square metres of floor a person lives on, and the floor a district is
   built up to before it is that crowded. */
export const MIN_FLOOR_M2=8;
const COMFORT_FLOOR_M2=14;
const LOW_RISE=new Set(['suburb','farm','park','square','green','cemetery']);
/** The most storeys a town of this size builds: a village is cottages, a market town two
    or three floors, and only a city above 30,000 people builds higher. */
export function townStoreys(population){return population<3000?2:population<12000?3:population<30000?4:Infinity;}
/* How built-up a district's blocks are, by era: the old town roofed over, the suburbs open. */
const DENSE_BY_ERA=[1,.94,.78,.5,.35];

// The core's quota includes its squares, gardens and churchyards. Keep
// those open, sharing their shortfall between the built streets.
function blockTargets(blocks,wards,spec,dense){
 if(!dense||spec.shanty)return;
 const medina=spec.recipe?.cityStyle==='walled-medina';
 const core=spec.type==='old-town'||medina&&['temple','civic','residential','wealthy'].includes(spec.type);
 const scale=spec.recipe?.cityStyle?1:Math.min(1.5,spec.recipe?.townPlan?.coverage??1);
 let total=0,buildable=0;
 for(const b of blocks){
  total+=b.area;
  const ward=wards[b.ward];
  if(b.fringe||!ward?.lot||b.ward==='temple'||b.ward==='farm'||b.ward==='toft')continue;
  if(core)buildable+=b.area;
  else if(ward.block)b.builtTarget=ward.block*scale*(b.ward==='suburb'?1:.8+.2*dense);
 }
 if(!buildable)return;
 const quota=CORE_COVERAGE[medina?'medina':'old-town']*scale;
 // Allow for tapering plots, gaps between party walls, and plots
 // removed later at a square, water edge or citadel. The medina
 // has extra frontage at every fork and open courts behind it.
 const target=Math.min(.975,quota*total/buildable+(medina?.11:.045));
 for(const b of blocks){
  if(b.fringe||!wards[b.ward]?.lot||b.ward==='temple'||b.ward==='farm'||b.ward==='toft')continue;
  const rich=['estate','manor','gentry'].includes(b.ward);
  b.builtTarget=target-(rich?(medina?.04:.1):0);
 }
}
/* A district's ward mix, by type: [ward, share] picked per block by its hash. Types left
   out use the town planner's own ward assignment. */
const WARD_MIX={
 docks:[['docks',.7],['warehouse',.2],['craft',.1]],
 warehouse:[['warehouse',.75],['docks',.1],['craft',.15]],
 industry:[['industry',.75],['warehouse',.15],['slum',.1]],
 slums:[['slum',.85],['craft',.15]],
 craft:[['craft',.66],['smithy',.1],['guild',.08],['townhouse',.16]],
 wealthy:[['gentry',.7],['townhouse',.22],['manor',.08]],
 university:[['university',.5],['townhouse',.35],['temple',.15]],
 civic:[['civic',.45],['townhouse',.4],['temple',.15]],
 park:[['park',1]],
 square:[['market',1]],
 green:[['green',1]],
 cemetery:[['cemetery',1]],
 farm:[['farm',.85],['toft',.15]],
 suburb:[['suburb',.88],['residential',.12]],
 barracks:[['barracks',.65],['residential',.35]],
};
/* A graph edge's rank (cartovox-settlement-graph.js CLASS) as the chunk's street class. */
const STREET_CLASS=['trail','trail','alley','local','town','main','royal'];
const LANDMARK_WARD={cathedral:'temple',temple:'temple',church:'temple',mosque:'temple',chapel:'temple',abbey:'temple',monastery:'temple',shrine:'temple',mansion:'manor',palace:'manor',castle:'manor',university:'university',arena:'civic',
 'harbour-fort':'barracks',fort:'barracks',barracks:'barracks',aqueduct:'civic',cemetery:'cemetery',park:'park',market:'market',hall:'civic'};

/* Temples and churches (recipe.settlement.faith): 'auto', 'few' or 'none'
   (cartovox-city-districts.js faithOf). */
const faithOf=recipe=>{const faith=recipe?.settlement?.faith;return faith==='few'||faith==='none'?faith:'auto';};
/* A castle's chapel is its hall in a city with no temples at all. */
const worldly=(kind,recipe)=>kind==='chapel'&&faithOf(recipe)==='none'?'hall':kind;

const unit01=(seed,id)=>rngHash((seed^Math.imul(id>>>0,0x9e3779b1))>>>0)/4294967296;

function ringBox(ring){
 let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
 for(const p of ring){if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];}
 return {x0,y0,x1,y1};
}

/* The direction of the longest stretch of road along the outline, or of its longest side. */
function frontAngle(boundary,edges){
 let best=-1,angle=0;
 for(let pass=0;pass<2&&best<0;pass++)for(let i=0;i<boundary.length;i++){
  if(!pass&&!edges[i])continue;
  const a=boundary[i],b=boundary[(i+1)%boundary.length],L=Det.hypot(b[0]-a[0],b[1]-a[1]);
  if(L>best){best=L;angle=Det.atan2(b[1]-a[1],b[0]-a[0]);}
 }
 return angle;
}

/* Two families of straight streets, `along` apart one way and `across` the other. */
function gridLines(centre,angle,R,along,across,rng,{mainEvery=4,vary=.22}={}){
 const u=[Det.cos(angle),Det.sin(angle)],v=[-u[1],u[0]],out=[];
 // A planned quarter was laid out by line but let and built in lots of every size: the
 // gap to the next street is the step give or take `vary` of it (a Roman grid's insulae
 // stay one size), so its blocks are rectangles of a few sizes rather than one.
 const family=(dir,normal,step,width)=>{
  let k=0;
  for(let t=-R+rng()*step;t<=R;t+=step*(vary?1-vary+2*vary*rng():1),k++){
   const j=t+(rng()-.5)*step*.08,main=k%mainEvery===0;
   const p=[centre[0]+normal[0]*j,centre[1]+normal[1]*j];
   out.push({pts:[[p[0]-dir[0]*R,p[1]-dir[1]*R],[p[0]+dir[0]*R,p[1]+dir[1]*R]],cls:main?CLASS.TOWN:CLASS.LOCAL,width:main?8:width,role:'street'});
  }
 };
 family(u,v,across,6);
 family(v,u,along,5);
 return out;
}

/* How a district's oversize blocks are cut (cartovox-settlement-blocks.js chooseChord):
   an old quarter's lanes off the middle and off square, so its blocks are of every size
   and few are rectangles; a planned quarter's square to its streets but off the middle,
   so its blocks run in rectangles of a few sizes rather than one. */
const BLOCK_CUT={organic:{offset:.2,skew:1},radial:{offset:.18,skew:.8},mixed:{offset:.16,skew:.6},contour:{offset:.14,skew:.4},
 grid:{offset:.14,skew:0},insulae:{offset:.08,skew:0},linear:{offset:.14,skew:0},suburb:{offset:.12,skew:.2}};

/* A planSeed archetype's skeleton laid about the district's centre. */
function seedLines(archetype,centre,angle,R,block,rng){
 // A district's spine is eased: across a district a main street bends, never kinks.
 const {lines}=planSeed(archetype,R,rng,{block,axis:angle,lots:Math.round(R*R/400),eased:true});
 return lines.map(line=>({...line,pts:line.pts.map(p=>[p[0]+centre[0],p[1]+centre[1]])}));
}

/** The street skeleton of a pattern over a district. */
function patternLines(pattern,{centre,angle,R,blockM2,rng,uphill}){
 const side=Math.sqrt(blockM2);
 switch(pattern){
  case 'organic':return seedLines('organic',centre,angle,R,side*.9,rng);
  case 'radial':return seedLines('radial',centre,angle,R*.95,side*.9,rng);
  case 'linear':return gridLines(centre,angle,R,side*4.2,side*.8,rng,{mainEvery:6});
  case 'insulae':return gridLines(centre,angle,R,side*1.05,side*1.05,rng,{mainEvery:5,vary:0});
  case 'suburb':return gridLines(centre,angle,R,side*3.4,side*.95,rng,{mainEvery:5});
  case 'contour':{
   const a=Number.isFinite(uphill)?uphill+Math.PI/2:angle;
   return gridLines(centre,a,R,side*2.6,side*.7,rng,{mainEvery:6});
  }
  case 'avenues':return gridLines(centre,angle,R,side*1.7,side,rng,{mainEvery:2,vary:.04})
   .map(line=>line.cls===CLASS.TOWN?{...line,cls:CLASS.MAIN,width:14}:line);
  case 'mixed':return [...seedLines('organic',centre,angle,R*.7,side*.9,rng),...gridLines(centre,angle+.18,R,side*2.4,side*1.5,rng,{mainEvery:3})];
  default:return gridLines(centre,angle,R,side*1.3,side*.78,rng);
 }
}

/* Segments of the roads along a district's outline, bucketed for distance queries. */
function frontIndex(boundary,edges){
 const segs=[];
 for(let i=0;i<boundary.length;i++)if(edges[i])segs.push([boundary[i],boundary[(i+1)%boundary.length]]);
 if(!segs.length)return null;
 const box=ringBox(segs.flat()),grid=new UniformGrid(64,{x0:box.x0-200,y0:box.y0-200,x1:box.x1+200,y1:box.y1+200});
 segs.forEach((s,i)=>grid.insert(i,ringBox(s)));
 return {within(p,d){
  for(const i of grid.query({x0:p[0]-d,y0:p[1]-d,x1:p[0]+d,y1:p[1]+d}))if(distToSegment(p,segs[i][0],segs[i][1])<d)return true;
  return false;
 }};
}

/* A line kept only where it stands at least `margin` from the roads along the outline,
   and out of the water. */
/* A piece run on 1.5 m at each end, so where it was cut at the outline it still crosses
   it and the graph joins the two there. */
function overhang(pts){
 const ext=(a,b)=>{const L=Det.hypot(a[0]-b[0],a[1]-b[1])||1;return [a[0]+(a[0]-b[0])/L*1.5,a[1]+(a[1]-b[1])/L*1.5];};
 return [ext(pts[0],pts[1]),...pts.slice(1,-1),ext(pts.at(-1),pts.at(-2))];
}

function trimLine(line,front,margin,wet,boundary){
 let pieces=partitionPathByPolygons(line.pts,[boundary]).wet.filter(p=>pathLength(p)>=4).map(overhang);
 if(wet.length)pieces=pieces.flatMap(p=>partitionPathByPolygons(p,wet).dry);
 if(!front)return pieces.filter(p=>pathLength(p)>=4).map(pts=>({...line,pts}));
 const out=[];
 for(const pts of pieces){
  let run=null;
  for(let k=1;k<pts.length;k++){
   const a=pts[k-1],b=pts[k],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/8));
   for(let j=0;j<n;j++){
    const p=[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n],q=[a[0]+(b[0]-a[0])*(j+1)/n,a[1]+(b[1]-a[1])*(j+1)/n];
    const keep=!front.within([(p[0]+q[0])/2,(p[1]+q[1])/2],margin);
    if(keep){if(!run)run=[p,q];else run.push(q);}
    else if(run){out.push(run);run=null;}
   }
  }
  if(run)out.push(run);
 }
 // The trimmed runs were walked in 8 m steps; their straight stretches go back to single
 // segments, or the street graph cannot find where two of them cross near a step.
 return out.filter(p=>pathLength(p)>=6).map(pts=>({...line,pts:simplifyLine(pts,.05)}));
}

/* Wards a harbour's warehouses leave as they are. */
const HARBOUR_KEEPS=new Set(['market','temple','civic','manor','university','barracks','cemetery','park','green']);

/* The blocks behind a harbour's quays become warehouses: those whose middle stands within
   the basin's half-width along its shore and no more than `depth_m` inland of it. */
function harbourWarehouses(blocks,harbour){
 const n=[Det.cos(harbour.heading_rad),Det.sin(harbour.heading_rad)],s=harbour.shore;
 for(const b of blocks){
  if(HARBOUR_KEEPS.has(b.ward)||b.principal)continue;
  const dx=b.centroid[0]-s[0],dy=b.centroid[1]-s[1],out=dx*n[0]+dy*n[1],along=Math.abs(-dx*n[1]+dy*n[0]);
  if(out<=10&&out>=-harbour.depth_m&&along<=harbour.span*1.1)b.ward='warehouse';
 }
}

/* Wards for a district's blocks: the town planner's own mix for the town-like types,
   a fixed mix for the rest; then the author's plazas and landmarks. */
function districtWards(blocks,spec,centre,water){
 const type=spec.type,faith=faithOf(spec.recipe);
 // Temples and churches (recipe.settlement.faith): as the city would have them; few, the
 // principal church of each old-town quarter alone; none, no temple, church or
 // churchyard anywhere. A temple ward in a civic quarter's mix is a town house then.
 const mix=faith==='auto'?WARD_MIX[type]:WARD_MIX[type]?.map(([ward,share])=>[ward==='temple'?'townhouse':ward,share]);
 if(!mix){
  const slum={'old-town':.05,residential:.08,market:.03,town:.12}[type]??0;
  const temple=faith==='auto'||faith==='few'&&(type==='old-town'||type==='temple');
  assignWards(blocks,{population:Math.max(1500,spec.people||0),anchors:[{kind:'market',pt:centre,importance:1,label:spec.district}],water,slumShare:slum,temple,
   ...(faith==='few'?{templeMax:1}:{}),trades:false,burgage:false});
  // A city's old town is built wall to wall: its houses are town houses in rows, roofed
  // over most of their plots, all but at its outer edge. Planned as a town's ordinary
  // houses, with side yards, a metropolis's old town was roofed over a third of its ground.
  if(type==='old-town')for(const b of blocks)if(b.ward==='residential'&&b.dCore<.8)b.ward='townhouse';
  if(type==='temple'||type==='civic'){
   const near=[...blocks].sort((p,q)=>Det.hypot(p.centroid[0]-centre[0],p.centroid[1]-centre[1])-Det.hypot(q.centroid[0]-centre[0],q.centroid[1]-centre[1])||p.id-q.id);
   const pick=near.find(b=>b.ward!=='market'&&b.area>=600);
   if(pick){pick.ward=type==='temple'&&faith!=='none'?'temple':'civic';pick.principal=true;}
  }
 }else{
  for(const b of blocks){
   const r=unit01(spec.seed,b.id);
   let acc=0,ward=mix[mix.length-1][0];
   for(const [name,share] of mix){acc+=share;if(r<acc){ward=name;break;}}
   b.ward=ward;
   b.dCore=Math.min(1,Det.hypot(b.centroid[0]-centre[0],b.centroid[1]-centre[1])/600);
  }
  // Docks front the water; their back blocks are stores.
  if(type==='docks'&&water.length)for(const b of blocks){
   const d=Math.min(...water.map(w=>Det.hypot(w[0]-b.centroid[0],w[1]-b.centroid[1])));
   b.ward=d<90?'docks':b.ward==='docks'?'warehouse':b.ward;
  }
 }
 // Behind a harbour's quays, as far along its shore as its basin and a block or two
 // deep, the warehouses its trade fills (the plan's spec.harbour). Before, a capital of
 // 80,000 had houses down to its harbour's water and its warehouses elsewhere.
 if(spec.harbour)harbourWarehouses(blocks,spec.harbour);
 // The trades' quarters the plan placed city-wide (tannery, smithy, shambles, guild).
 if(spec.trades?.length)tradeQuarters(blocks,spec.trades,water);
 // The plan's wealth field decides the ordinary blocks: rich ground takes a few large
 // garden estates, poor ground narrow close-packed cottages. Block-specific trades,
 // squares and landmarks keep their own wards.
 if(spec.wealth){
  const ordinary=new Set(['residential','craft','townhouse','slum','suburb']);
  for(const b of blocks){
   const w=wealthAt(spec.wealth,b.centroid,{upslope:spec.upslope||0,shoreShare:spec.shoreShare||0});
   b.wealth=w;
   if(!ordinary.has(b.ward)||b.principal)continue;
   if(w>=.62)b.ward='estate';
   else if(w>=.53)b.ward='gentry';
   else if(w<=.44)b.ward='slum';
   else if(w<=.5&&b.ward==='residential')b.ward='townhouse';
  }
 }
 for(const plaza of spec.plazas||[])for(const b of blocks)if(pointInRing(b.centroid,plaza.ring))b.ward='market';
 for(const mark of spec.landmarks||[]){
  let best=null,bestD=Infinity;
  for(const b of blocks){const d=pointInRing(mark.point,b.ring)?0:Det.hypot(b.centroid[0]-mark.point[0],b.centroid[1]-mark.point[1]);if(d<bestD){bestD=d;best=b;}}
  if(best){best.ward=LANDMARK_WARD[mark.kind]||'civic';best.principal=true;best.landmark=mark.id;}
 }
 // A medina's branching courts share the local mosque. A civic block
 // split by three lanes must not become four independent temple grounds.
 if(spec.recipe?.cityStyle==='walled-medina'&&type==='civic'){
  const temples=blocks.filter(b=>b.ward==='temple');
  const mosque=temples.find(b=>b.principal)||temples.sort((a,b)=>b.area-a.area)[0];
  for(const b of temples)if(b!==mosque&&!b.principal)b.ward='civic';
 }
 // No temple at all, whatever laid one: only a landmark the author placed keeps its own.
 if(faith==='none')for(const b of blocks)if(b.ward==='temple'&&!b.landmark)b.ward=b.principal?'civic':'townhouse';
}

/* An open place's ground (planDistricts' slivers between the roads): a square paved
   over, a churchyard round its church (its largest block; the rest graves), a green. */
function placeWards(blocks,place,faith='auto'){
 const largest=blocks.reduce((best,b)=>!best||b.area>best.area?b:best,null);
 // A city with few or no temples keeps its churchyards as greens.
 if(place==='churchyard'&&faith!=='auto')place='garden';
 for(const b of blocks){
  b.ward=place==='square'?'market':place==='churchyard'?(b===largest?'temple':'cemetery'):'green';
  b.principal=false;
 }
}

/* Each building's storeys and the people who live in it. The district's people are
   shared over its dwelling floor; where the floor is too little, fewer are placed. */
function housePeople(buildings,spec){
 const top=townStoreys(spec.recipe?.settlement?.population??spec.people??0);
 const [lo,hi]=(STOREY_RANGE[spec.type]||[1,3]).map(n=>Math.min(n,top));
 const storeys=buildings.map(b=>{
  if(b.locked)return b.storeys;
  if(b.church)return 1;
  const r=rngHash((spec.seed^rngHash(Math.round(b.ring[0][0]*4)^Math.imul(Math.round(b.ring[0][1]*4),0x9e3779b1)))>>>0)%(hi-lo+1);
  // A small town is mostly one floor lower than its highest.
  return Math.min(255,lo+(top<4&&r&&r===hi-lo&&(r&1)?r-1:r));
 });
 let floor=buildings.map((b,i)=>b.church?0:area(b.ring)*storeys[i]*(DWELLING[b.ward]??1));
 let total=floor.reduce((s,f)=>s+f,0);
 // Too little floor for the district's people: its houses are built higher, up to the
 // most its kind of district ever stands (a suburb stays low).
 const want=(spec.people||0)*COMFORT_FLOOR_M2;
 // On deliberately compact ground build up to house the quarter's share.
 // Storeys are encoded as u8. Ordinary cities keep their historic height bands.
 const cap=spec.groundPerLot<1?255:Math.min(top,Math.max(hi,LOW_RISE.has(spec.type)?3:6));
 if(total>0&&total<want){
  const k=want/total;
  for(let i=0;i<storeys.length;i++)if(!buildings[i].church&&!buildings[i].locked)storeys[i]=Math.min(cap,Math.max(storeys[i],Math.ceil(storeys[i]*k)));
  floor=buildings.map((b,i)=>b.church?0:area(b.ring)*storeys[i]*(DWELLING[b.ward]??1));
  total=floor.reduce((s,f)=>s+f,0);
 }
 const placed=Math.min(spec.people||0,Math.floor(total/MIN_FLOOR_M2));
 // How many more people the district could house in comfort with its houses built up to
 // the most its kind stands: a city whose narrow districts fall short moves them here.
 const roomy=buildings.reduce((sum,b,i)=>sum+(b.church?0:area(b.ring)*(b.locked?storeys[i]:Math.max(storeys[i],cap))*(DWELLING[b.ward]??1)),0);
 const room=Math.max(0,Math.floor(roomy/COMFORT_FLOOR_M2)-(spec.people||0));
 const people=new Uint16Array(buildings.length);
 if(placed>0&&total>0){
  // Largest remainder, so the shares add up to exactly the people placed.
  const exact=floor.map(f=>f/total*placed),order=[];
  let given=0;
  exact.forEach((x,i)=>{const n=Math.min(65535,Math.floor(x));people[i]=n;given+=n;order.push(i);});
  order.sort((p,q)=>(exact[q]-Math.floor(exact[q]))-(exact[p]-Math.floor(exact[p]))||p-q);
  for(let k=0;given<placed&&k<order.length;k++){if(people[order[k]]<65535){people[order[k]]++;given++;}}
 }
 let sum=0;for(const n of people)sum+=n;
 return {storeys,people,placed:sum,room};
}

/* The district types that open a market square where their streets meet. */
const SQUARED=new Set(['old-town','market']);
/* The patterns laid out by line, whose squares were laid out with them, and the types
   of district that open one in its middle when laid out so: a civic or a college square,
   a wealthy quarter's garden square, and one planned residential quarter in two. */
const PLANNED=new Set(['grid','insulae','linear']);
const FORMAL=new Set(['market','civic','university','wealthy','residential']);

/**
 * A square's outline: an irregular five to seven sided place about `point`, `half`
 * metres to its sides on the whole, each corner pushed in or out and turned a little, as
 * a square grew where streets met and was built round piecemeal, never laid out by line.
 */
export function squareRing(point,half,rng,angle=0){
 const n=5+Math.floor(rng()*3),step=2*Math.PI/n,ring=[];
 for(let k=0;k<n;k++){
  const a=angle+step*(k+(rng()-.5)*.6),r=half*(.78+rng()*.36);
  ring.push([Math.round((point[0]+Det.cos(a)*r)*100)/100,Math.round((point[1]+Det.sin(a)*r)*100)/100]);
 }
 return ring;
}

/*
 * An old town's place where its streets meet, in one of the shapes such places took: the
 * many-sided place round a crossing (squareRing), a wedge where a street forks, widest
 * where the two go their ways, or a street market, the main street widened along its
 * length for the stalls. Each about the area of a squareRing `half` metres to its sides.
 */
export function oldPlace(point,half,rng,angle){
 const form=rng();
 if(form<.45)return squareRing(point,half,rng,angle);
 const u=[Det.cos(angle),Det.sin(angle)],v=[-u[1],u[0]];
 const at=(a,b)=>[Math.round((point[0]+u[0]*a+v[0]*b)*100)/100,Math.round((point[1]+u[1]*a+v[1]*b)*100)/100];
 if(form<.75){
  // A wedge: its point up the street the fork leaves, its wide side where the two ways part.
  const L=half*(1.5+rng()*.3),W=half*(1.15+rng()*.25),lean=(rng()-.5)*.3*W;
  return [at(-L*.66,lean*.3),at(L*.34,-W),at(L*.4,lean),at(L*.34,W)];
 }
 // A street market: long and narrow, its sides bowed out a little at the middle.
 const L=half*(2.1+rng()*.4),W=half*(.42+rng()*.1),bow=1.12+rng()*.12;
 return [at(-L,-W*.7),at(0,-W*bow),at(L,-W*.7),at(L,W*.7),at(0,W*bow),at(-L,W*.7)];
}

/* A planned square: a rectangle square to the quarter's streets, its sides 1 to 1.5 to
   each other, the area of a square `half` metres to its sides. */
export function formalSquare(point,half,rng,angle){
 const aspect=1+rng()*.5,a=half*Math.sqrt(aspect),b=half/Math.sqrt(aspect);
 const u=[Det.cos(angle),Det.sin(angle)],v=[-u[1],u[0]];
 return [[-a,-b],[a,-b],[a,b],[-a,b]].map(([x,y])=>[Math.round((point[0]+u[0]*x+v[0]*y)*100)/100,Math.round((point[1]+u[1]*x+v[1]*y)*100)/100]);
}

/**
 * The squares a district opens: the author's (each `size` across) and, in an old town or
 * a market quarter the author gave none, a market square at the district's centre where
 * its streets meet, larger in a larger city and never more than a third of the district
 * across. Each is {id, point, size, ring}.
 */
function districtSquares(spec,boundary,centre,angle,s){
 // A quarter laid out by line has its squares laid out with it, square to its streets.
 const planned=PLANNED.has(spec.pattern||'grid');
 const shape=planned?formalSquare:squareRing;
 const out=(spec.plazas||[]).map(p=>({...p,planned:true,ring:intentSquareRing(p)}));
 const formal=planned&&FORMAL.has(spec.type)&&(spec.type!=='residential'||rngHash(spec.seed>>>0)%2===0);
 if(out.length||!(SQUARED.has(spec.type)||formal)||!pointInRing(centre,boundary))return out;
 if((spec.water||[]).some(ring=>pointInRing(centre,ring)))return out;
 const population=spec.recipe?.settlement?.population||spec.people||1000;
 const half=Math.min(Math.max(14,10+3.2*Det.log2(Math.max(1,population/1000))),36,Math.sqrt(area(boundary))/6);
 if(half<12)return out;
 const rng=s.stream('district.square');
 const ring=planned?formalSquare(centre,half,rng,angle):oldPlace(centre,half,rng,angle);
 // Clear of the district's edge, so the square opens on its own streets.
 if(!ring.every(p=>pointInRing(p,boundary)))return out;
 return [{id:'market',point:centre,size:half*2,ring}];
}

const BUILDING_KIND={industry:'works',warehouse:'warehouse',civic:'hall',university:'hall',barracks:'hall',market:'stall',tannery:'works',guild:'hall'};

/**
 * Fill a district bounded by its outline (the metropolis engine). The pattern's streets
 * stop short of the roads along the outline, which local streets meet only at the
 * district's ports, so the district beside it meets the road at the same places; blocks
 * then front the road directly. Returns what fillDistrict returns.
 */
function fillBounded(spec){
 const s=streams(spec.seed>>>0);
 const boundary=spec.boundary.map(p=>[p[0],p[1]]),edges=spec.edges||boundary.map(()=>0);
 const density=Math.max(.2,Math.min(3,spec.density||1));
 // A small district has small blocks: at least eight to its ground, as a village has.
 const grammar=streetGrammar(spec.recipe);
 const layout=layoutOf(spec.recipe);
 const blockScale={small:.55,large:1.9}[layout.blocks]||1;
 const blockM2=blockScale*(grammar?.streets==='medina'?1.6:1)*Math.max(500,Math.min((BLOCK_M2[spec.type]||2600)*(spec.groundPerLot??1)/Math.sqrt(density),area(boundary)/8));
 const box=ringBox(boundary);
 const plaza=(spec.plazas||[])[0];
 const centre=plaza?plaza.point:spec.centre||centroid(boundary);
 let R=0;for(const p of boundary)R=Math.max(R,Det.hypot(p[0]-centre[0],p[1]-centre[1]));
 R*=1.05;
 const angle=Number.isFinite(spec.angle)?spec.angle:frontAngle(boundary,edges);
 const pattern=spec.pattern;
 const squares=squareFrontages(districtSquares(spec,boundary,centre,angle,s),spec.squares);
 const wet=(spec.water||[]).filter(ring=>{const b=ringBox(ring);return b.x0<=box.x1&&b.x1>=box.x0&&b.y0<=box.y1&&b.y1>=box.y0;});
 const front=frontIndex(boundary,edges);
 const margin=Math.max(14,Math.min(45,.55*Math.sqrt(blockM2)));
 // A square or a green the author painted is laid out as the planner's own open places.
 const place=spec.place||{square:'square',green:'garden'}[spec.type]||null;
 const open=spec.type==='park'||spec.type==='cemetery'||!!place;
 const lines=[];
 // The outline: along a road it is the road's edge (no street of its own); along a port's
 // waterfront a quay (spec.quays, the sides the plan found on water a boat can come to);
 // elsewhere a lane.
 const quays=new Set(spec.quays||[]);
 for(let i=0;i<boundary.length;i++){
  const a=boundary[i],b=boundary[(i+1)%boundary.length];
  // Held fixed (`locked_id`), as a locked street is: the graph neither snaps its corners
  // nor drops a short side of it where a street meets it at a shallow angle.
  lines.push(edges[i]?{pts:[a,b],cls:CLASS.LOCAL,width:1,role:'frontage',boundary:true,locked_id:'outline'}
   :quays.has(i)?{pts:[a,b],cls:CLASS.TOWN,width:6,role:'quay',boundary:true,locked_id:'outline'}
    :{pts:[a,b],cls:CLASS.LOCAL,width:4,role:'lane',boundary:true,locked_id:'outline'});
 }
 let inset=null;
 if(!open){
  // A back lane behind the plots along each road, which the pattern's streets end on:
  // the outline inset by the margin along the roads (and not at all elsewhere).
  inset=front?insetVariable(boundary,edges.map(e=>e?margin:0),blockM2*.5):null;
  if(inset){
   let run=null;
   const flush=()=>{if(run&&run.length>=2&&pathLength(run)>=20)lines.push({pts:run,cls:CLASS.LOCAL,width:4,role:'lane'});run=null;};
   inset.source.forEach((k,j)=>{
    const a=inset.ring[j],b=inset.ring[(j+1)%inset.ring.length];
    if(!edges[k]){flush();return;}
    if(run&&Det.hypot(run.at(-1)[0]-a[0],run.at(-1)[1]-a[1])<.01)run.push(b);
    else{flush();run=[a,b];}
   });
   flush();
  }
  // The district's streets stop at the edge of its squares, which they open on to.
  const openOn=line=>squares.length?partitionPathByPolygons(line.pts,squares.map(q=>q.ring)).dry.filter(pts=>pathLength(pts)>=4).map(pts=>({...line,pts:overhang(pts)})):[line];
  for(const line of patternLines(pattern,{centre,angle:pattern==='insulae'?0:angle,R,blockM2,rng:s.stream('district.pattern'),uphill:spec.uphill}))lines.push(...trimLine(line,inset?front:null,margin*(inset?.6:0),[],boundary).flatMap(openOn));
  // Ports: where the local streets meet the roads.
  const depth=margin+.8*Math.sqrt(blockM2);
  for(const port of spec.ports||[]){
   const a=[port.point[0]-port.dir[0]*2,port.point[1]-port.dir[1]*2],b=[port.point[0]+port.dir[0]*depth,port.point[1]+port.dir[1]*depth];
   const pts=wet.length?partitionPathByPolygons([a,b],wet).dry[0]:[a,b];
   if(pts&&pathLength(pts)>8)lines.push({pts,cls:CLASS.TOWN,width:7,role:'street',port:port.id});
  }
 }
 // The water's edge is a quay: it splits the ground from the water, so a block is dry or
 // wet as a whole rather than built half into the river. Along a stream or a narrow
 // river (spec.streams) it runs on the bank, its kerb at the water: laid on the
 // waterline itself, a quay on each bank covered the stream. Wide water keeps it on the
 // line, where its edge is lost in the width.
 const onStream=new Set((spec.streams||[]).map(i=>spec.water[i]));
 for(const ring of wet){
  const quay=onStream.has(ring)?quayLine(ring,QUAY_SET_BACK_M):ring;
  lines.push({pts:[...quay,quay[0]],cls:CLASS.TOWN,width:6,role:'quay',locked_id:'water'});
 }
 for(const p of squares)lines.push({pts:[...p.ring,p.ring[0]],cls:CLASS.TOWN,width:6,role:'street',plaza:p.id,...(p.planned?{intentPlaza:p.id}:{})});
 // Snap within a metre or two: the long pattern lines would otherwise set a snapping
 // distance of tens of metres and fold the outline's short sides together.
 const wetAt=p=>wet.some(ring=>pointInRing(p,ring));
 const build=list=>keepEdges(buildStreetGraph(list,{eps:1.5}),(a,b,meta)=>{
  const m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  if(meta.boundary)return !wetAt(m);
  return pointInRing(m,boundary)&&(meta.role==='quay'||!wetAt(m));
 });
 let graph=build(lines);
 // A piece of the pattern the trimming left standing on its own is joined to the rest
 // by a lane from its nearest corner: left apart, the graph keeps one part or the other.
 const joins=connectors(pruneToCore(graph).graph);
 if(joins.length)graph=build([...lines,...joins]);
 const core=pruneToCore(graph);
 graph=dropEnclosed(core.graph,core.spurs).graph;
 const skip=wet.length||squares.length?face=>isWetFace(face.ring,wet)||pavedFace(face,squares):null;
 const {faces,diagnostics}=densifyBlocks(graph,blockM2,s.stream('street.densify'),open?2:9,{skip,cut:BLOCK_CUT[pattern]||BLOCK_CUT.grid});
 let blocks=buildBlocks(graph,faces,{skip}).blocks;
 const courts=!open&&pattern==='organic'&&grammar?.streets==='medina'?medinaCourts(blocks,graph):null;
 if(courts)blocks=courts.parts;
 const shore=wet.flatMap(ring=>ring);
 districtWards(blocks,{...spec,plazas:squares},centre,shore);
 if(place)placeWards(blocks,place,faithOf(spec.recipe));
 // The lanes run up to the medina wall. Its gardens are inside the houses.
 if(!open&&layout.gardens!=='off'&&(layout.gardens||spec.recipe?.cityStyle!=='walled-medina'))fringeGardens(blocks,boundary,edges,wet,spec);
 const wards=tunedWards(spec.recipe?.townPlan||{});
 programWards(wards);
 if(spec.groundPerLot){
  // A sprawling quarter has wider plots with more open ground around each home.
  for(const ward of Object.values(wards)){
   ward.lot*=Math.max(.3,spec.groundPerLot);
   ward.coverage=Math.min(.9,ward.coverage/Math.max(1,spec.groundPerLot));
  }
 }
 const dense=open?0:spec.type==='suburb'||spec.type==='farm'?.2:DENSE_BY_ERA[Math.min(DENSE_BY_ERA.length-1,spec.era??0)];
 blockTargets(blocks,wards,spec,dense);
 if(layout.density){
  const scale=layout.density==='tight'?1.28:.68;
  for(const ward of Object.values(wards))ward.coverage=Math.min(.975,ward.coverage*scale);
  for(const b of blocks)if(b.builtTarget)b.builtTarget=Math.min(.975,b.builtTarget*scale);
 }
 const lots=blocks.flatMap(b=>b.fringe?[]:subdivideBlock(b,s,{wards,dense,bounded:true}));
 const population=spec.recipe?.settlement?.population||spec.people||1000;
 const culture=!spec.shanty&&houseTradition(spec.recipe,architecture(spec.recipe));
 let buildings=buildingsFor(lots,s,{wards,backhouses:true,culture,look:spec.forms,churchLength:Math.max(18,Math.min(105,12+.85*Math.sqrt(Math.min(population,200000)))),
  forms:!spec.shanty&&!!spec.recipe?.settlement?.buildingForms,medina:spec.recipe?.cityStyle==='walled-medina',flatCourtyard:!!spec.recipe?.settlement?.flatRoofs});
 // A changed form can leave a sliver across a neighbour's party wall: keep the first
 // footprint and leave the later plot's ground open rather than overlap it.
 if(spec.shanty||spec.recipe?.settlement?.buildingForms){
  for(const [i,b] of buildings.entries())b.material??=roofMaterialFor(b,spec.recipe,i,spec.seed>>>0);
  const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
  const cross=(a,b,c,d)=>{const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];if(Math.abs(den)<1e-9)return false;const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;return t>1e-4&&t<1-1e-4&&u>1e-4&&u<1-1e-4;};
  const clash=(a,b)=>a.some(p=>inside(p,b))||b.some(p=>inside(p,a))||a.some((p,k)=>b.some((q,m)=>cross(p,a[(k+1)%a.length],q,b[(m+1)%b.length])));
  buildings=keepSeparateBuildings(buildings,clash);
  if(spec.shanty)buildings=buildings.map(b=>{const c=centroid(b.ring),k=.98;return {...b,ring:b.ring.map(p=>[c[0]+(p[0]-c[0])*k,c[1]+(p[1]-c[1])*k])};});
 }
 // No house stands in the water, nor unterraced on ground past the slope limit (the
 // field's steep cells, spec.steep).
 const steep=(spec.steep||[]).map(ring=>({ring,box:ringBox(ring)}));
 // The plan's rings hold the steep ground's holes too: steep inside an odd number.
 const onSteep=c=>steep.reduce((odd,{ring,box:b})=>c[0]>=b.x0&&c[0]<=b.x1&&c[1]>=b.y0&&c[1]<=b.y1&&pointInRing(c,ring)?!odd:odd,false);
 buildings=buildings.filter(b=>{const c=centroid(b.ring);return pointInRing(c,boundary)&&!(wet.length&&wet.some(r=>pointInRing(c,r)))&&!(steep.length&&onSteep(c));});
 const keptLots=new Set(buildings.map(b=>b.lot));
 // Streets: every edge of the graph but the road's edge along the outline.
 let streets=courts?.alleys||[];
 for(let e=0;e<graph.edgeCount;e++){
  const meta=graph.emeta[e]||{};
  if(meta.role==='frontage'||meta.intentPlaza)continue;
  const a=graph.point(graph.ea[e]),b=graph.point(graph.eb[e]);
  // A street over ground too steep to build on is a stair or a ramp in turns.
  let stepped=false;
  if(layout.steps!=='off'&&steep.length){
   const n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/4));
   for(let k=0;k<=n&&!stepped;k++)stepped=onSteep([a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);
  }
  const mouths=courts?.mouths.get(e)||[];
  const distance=p=>Det.hypot(p[0]-a[0],p[1]-a[1]);
  const path=[a,...mouths.sort((p,q)=>distance(p)-distance(q)),b];
  for(let j=1;j<path.length;j++)streets.push({points:[path[j-1],path[j]],cls:STREET_CLASS[Math.max(0,Math.min(6,graph.eclass[e]))],
   role:['lane','street','quay'].includes(meta.role)?meta.role:'street',width:graph.ewidth[e],flags:stepped?STREET_FLAGS.stepped:0});
 }
 // A planned square has frontage, not streets running through it. The high roads were
 // clipped at the plan stage; a local edge left with its middle inside the paved square
 // stops at its edge instead.
 {
  const planned=spec.squares?.length?spec.squares:squares.filter(q=>q.planned);
  if(planned.length){
   const inside=p=>planned.some(q=>pointInRing(p,q.ring));
   const kept=[];
   for(const line of streets){
    let run=[];
    for(let k=0;k<line.points.length;k++){
     const p=line.points[k],inSquare=inside(p);
     if(!inSquare)run.push(p);
     else if(run.length>=2){kept.push({...line,points:run});run=[];}
     else run=[]; // a single point inside is not a street
    }
    if(run.length>=2)kept.push({...line,points:run});
   }
   streets=kept;
  }
 }
 keepLocked({streets,buildings},spec.locked);
 // housed in the town's houses rather than counted into the castle's halls.
 const castle=spec.citadel?carveCitadel(spec.citadel,{owner:!!spec.citadel.owner,streets,blocks,lots,buildings,
  roads:boundary.flatMap((p,i)=>edges[i]?[[p,boundary[(i+1)%boundary.length]]]:[])}):[];
 const {storeys,people:housed,placed,room}=housePeople(buildings,spec);
 buildings.forEach((b,i)=>{if(!b.locked)b.storeys=storeys[i];});
 let people=housed;
 if(castle.length){buildings.push(...castle);people=new Uint16Array(buildings.length);people.set(housed);}
 const fabricBox=boxOf([boundary,...buildings.map(b=>b.ring)]);
 const origin=[Math.round((box.x0+box.x1)/2),Math.round((box.y0+box.y1)/2)];
 // The final clearance after castle/citadel streets and halls have been added: the
 // planned square is paved to its frontage and nothing stands or runs through it. The
 // square's own edge is left as the frontage line (distance 0 from the ring).
 {
  const planned=spec.squares?.length?spec.squares:squares.filter(q=>q.planned);
  if(planned.length){
   const distance=(p,ring)=>{let best=Infinity;for(let i=0;i<ring.length;i++)best=Math.min(best,distToSegment(p,ring[i],ring[(i+1)%ring.length]));return best;};
   const inside=(p,ring)=>pointInRing(p,ring)&&distance(p,ring)>.05;
   const inSquare=p=>planned.some(q=>inside(p,q.ring));
   const centre=b=>{const c=centroid(b.ring),avg=[0,0];for(const q of b.ring){avg[0]+=q[0]/b.ring.length;avg[1]+=q[1]/b.ring.length;}return {c,avg};};
   buildings=buildings.filter(b=>{const p=centre(b);return !inSquare(p.c)&&!inSquare(p.avg);});
   const kept=[];
   for(const line of streets){
    let run=[];
    for(let k=1;k<line.points.length;k++){
     const a=line.points[k-1],b=line.points[k],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
     if(!inSquare(m)){if(!run.length)run=[a];run.push(b);}
     else if(run.length>=2){kept.push({...line,points:run});run=[];}
     else run=[];
    }
    if(run.length>=2)kept.push({...line,points:run});
   }
   streets=kept;
  }
 }
 // Nothing stands in the water: a river or a lake the author drew over a town's middle
 // takes the church or the hall that stood where it now runs (they are planned again
 // round it as the houses are).
 if(wet.length)buildings=buildings.filter(b=>{const c=centroid(b.ring);return !wet.some(ring=>pointInRing(c,ring));});
 // The district's share of the city's wells (waterSystem.wellCount), by its people, in
 // its open places and yards as a town's are.
 const cityPeople=Number(spec.recipe?.settlement?.population)||0;
 // The plan apportions them whole (spec.wells); a spec without the count rounds its own.
 const wellShare=Number.isInteger(spec.wells)?spec.wells:cityPeople>0?Math.round(validateWaterSystem(spec.recipe?.waterSystem).wellCount*(spec.people||0)/cityPeople):0;
 const props=wellShare>0?townWells({blocks,lots,buildings},[],{wet:wetAt,count:wellShare,streets}):[];
 // The springs the plan found this district's ground suits.
 if(spec.springs?.length)props.push(...districtSprings({blocks,buildings},spec.springs,{wet:wetAt,streets,boundary}));
 const chunk=chunkFrom(spec.district,origin,{streets,blocks,lots,buildings,props},
  {kind:b=>b.castle?worldly(b.kind,spec.recipe):b.church?'church':BUILDING_KIND[b.ward]||'house',storeys:b=>b.storeys,roof:roofFor(spec.recipe),
   forms:!spec.shanty&&!!spec.recipe?.settlement?.buildingForms,
   core:[0,0],reach:Math.max(300,...boundary.map(p=>Det.hypot(p[0],p[1])))});
 streetDetails(chunk,spec.recipe);
 chunk.extra.push(['buildings.people','u16',people]);
 assignUses(chunk,{spec,town:{blocks,lots},streets,people:placed});
 return {
  chunk,water:[],bridges:[],footprint:boundary,bbox:fabricBox,people:placed,
  report:{archetype:spec.pattern,type:spec.type,detail_band:'district',people_asked:spec.people||0,people_placed:placed,people_room:room,
   lots_unbuilt:lots.length-keptLots.size,notes:diagnostics||[]},
 };
}

/* Wards a city's frayed edge keeps for itself. */
const KEEP_WARD=new Set(['market','temple','civic','manor','university','barracks','docks','warehouse']);

/**
 * The city's edge frays rather than stopping at a hard line: a block near a side of the
 * district's outline that is the edge of the town (no road along it, no water beside it)
 * is a garden or paddock instead of houses, the more often the nearer it stands. Its
 * people live in the district's other houses.
 */
function fringeGardens(blocks,boundary,edges,wet,spec){
 const sides=[];
 for(let i=0;i<boundary.length;i++){
  if(edges[i])continue;
  const a=boundary[i],b=boundary[(i+1)%boundary.length],m=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  if(wet.some(ring=>pointInRing(m,ring)||ring.some((p,k)=>distToSegment(m,p,ring[(k+1)%ring.length])<20)))continue;
  sides.push([a,b]);
 }
 if(!sides.length)return;
 // A village is all edge: its gardens are fewer, or it would have no houses left.
 // How deep the fraying runs grows with the city: about 90 m at a market town, 200 m at
 // a million people, half as deep again in the suburbs.
 const people=spec.recipe?.settlement?.population??0,most=layoutOf(spec.recipe).gardens==='more'?(people<3000?.45:.98):people<3000?0:people<8000?.3:.75;
 const W=Math.max(90,Math.min(260,40+.2*Math.sqrt(people)))*(spec.type==='suburb'||spec.type==='farm'?1.5:1);
 for(const b of blocks){
  if(KEEP_WARD.has(b.ward)||b.principal||b.landmark)continue;
  let d=Infinity;
  for(const [p,q] of sides)d=Math.min(d,distToSegment(b.centroid,p,q));
  if(d>=W)continue;
  if(most&&unit01(spec.seed^0x5eed,b.id)<most*Det.pow(1-d/W,1.2)){b.ward=unit01(spec.seed^0x9a7d,b.id)<.5?'garden':'farm';b.fringe=true;}
 }
}

/* Lanes joining every other part of a graph to its largest part, each from the pair of
   corners nearest each other. */
function connectors(graph){
 const {label,count}=graph.components();
 if(count<2)return [];
 const size=new Int32Array(count);
 for(let e=0;e<graph.edgeCount;e++)size[label[graph.ea[e]]]++;
 let main=0;for(let c=1;c<count;c++)if(size[c]>size[main])main=c;
 const mainNodes=[];for(let v=0;v<graph.nodeCount;v++)if(label[v]===main)mainNodes.push(v);
 const out=[];
 for(let c=0;c<count;c++){
  if(c===main||size[c]<2)continue;
  let best=null;
  for(let v=0;v<graph.nodeCount;v++){
   if(label[v]!==c)continue;
   for(const u of mainNodes){
    const d=Det.hypot(graph.x[v]-graph.x[u],graph.y[v]-graph.y[u]);
    if(!best||d<best.d)best={d,a:graph.point(v),b:graph.point(u)};
   }
  }
  if(!best||best.d<=.5)continue;
  out.push({pts:[best.a,best.b],cls:CLASS.LOCAL,width:5,role:'lane'});
  // A second lane from the part's far side, so neither lane is a bridge between two
  // parts: a face that touches itself across one is not a block.
  let far=null;
  for(let v=0;v<graph.nodeCount;v++){
   if(label[v]!==c)continue;
   const d=Det.hypot(graph.x[v]-best.a[0],graph.y[v]-best.a[1]);
   if(!far||d>far.d)far={d,v};
  }
  if(!far||far.d<20)continue;
  let second=null;
  for(const u of mainNodes){
   const d=Det.hypot(graph.x[far.v]-graph.x[u],graph.y[far.v]-graph.y[u]);
   if(!second||d<second.d)second={d,b:graph.point(u)};
  }
  if(second)out.push({pts:[graph.point(far.v),second.b],cls:CLASS.LOCAL,width:5,role:'lane'});
 }
 return out;
}

// Each chunk can be painted on its own, including in a print worker.
// Lengths are metres, planting is a percentage of the usual share.
function streetDetails(chunk,recipe){
 const {greenery,paving,scenery}=layoutOf(recipe);
 const scalar=(key,value)=>chunk.extra.push([key,'u8',Uint8Array.of(value)]);
 if(greenery)scalar('yardPlanting',{off:0,few:40,more:200}[greenery]);
 if(scenery)scalar('lampSpacing',{off:0,few:48,more:15}[scenery]);
 if(paving)scalar('cobbles',Number(paving==='cobbles'));
}

/** The network chunk: the arterials, ring roads and bridges every district is cut from. */
function fillNetwork(spec){
 const ramps=layoutOf(spec.recipe).steps==='off';
 const streets=[];
 for(const line of spec.network){
  // A country road out over the fields is drawn as one, of beaten earth (paint 'tracks').
  if(line.kind==='country'){streets.push({points:line.points,cls:line.class,role:'approach',width:line.width,flags:STREET_FLAGS.approachSpur});continue;}
  const street=(points,stepped)=>streets.push({points,cls:line.class,role:line.kind==='bridge'||line.crossing==='bridge'?'bridge':'street',width:line.width,flags:stepped?STREET_FLAGS.stepped:0});
  if(ramps||!line.steps?.length){street(line.points,!ramps&&line.kind==='stair');continue;}
  // A road stepped where it climbs too steeply: one piece per run of stepped or level segments.
  const steps=new Set(line.steps);
  let from=0;
  for(let k=1;k<line.points.length;k++){
   const next=k<line.points.length-1&&steps.has(k)===steps.has(k-1);
   if(next)continue;
   street(line.points.slice(from,k+1),steps.has(k-1));
   from=k;
  }
 }
 const pts=streets.flatMap(s=>s.points);
 const bbox=boxOf([pts]);
 const origin=[Math.round((bbox[0]+bbox[2])/2),Math.round((bbox[1]+bbox[3])/2)];
 const chunk=chunkFrom(spec.district,origin,{streets,blocks:[],lots:[],buildings:[]},{kind:()=>'house',storeys:()=>1});
 streetDetails(chunk,spec.recipe);
 return {chunk,water:[],bridges:[],footprint:[],bbox,people:0,report:{archetype:'network',type:'network',notes:[]}};
}

/**
 * Fill one district and encode its chunk: what a worker hands back. `bytes` is the raw
 * chunk (transferable), `sha256` its digest, `input_hash` the digest of the spec, so a
 * district whose inputs did not change need not be filled again.
 */
export async function fillDistrictBytes(spec){
 const result=fillDistrict(spec);
 const bytes=encodeChunk(result.chunk);
 const {chunk,...rest}=result;
 return {...rest,district:spec.district,bytes,sha256:await sha256Hex(bytes),
  input_hash:await specHash(spec),counts:chunkCounts(chunk)};
}
