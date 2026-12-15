/* SPDX-License-Identifier: MIT
 * CartoVox settlement orchestration: recipe in, blocks and buildings out.
 *
 * Runs the pipeline and calibrates it. Different archetypes pack very differently at
 * the same radius (a street village is a thin strip, a hilltop town fills a disc), so
 * a fixed radius formula cannot serve both. Instead the town is built, counted, and
 * rebuilt at a corrected radius until it carries the housing its population needs.
 */
import {constrainStreetPlan,avoidsLockedStreets,verifyLockedGraph,streetWidth} from './cartovox-settlement-locked-streets.js';
import {plannedTown} from './cartovox-city-growth-sim.js';
import {streams} from './cartovox-settlement-rng.js';
import {roadWidth} from './cartovox-settlement-transport.js';
import {area, centroid, dist, bbox, pointInRing, crossesProperly} from './cartovox-settlement-geom.js';
import {planSeed, hillStreetPlan, chooseArchetype, approachLines, ARCHETYPES} from './cartovox-settlement-plan.js';
import {buildStreetGraph, pruneToCore, dropEnclosed, keepComponentNear, keepEdges} from './cartovox-settlement-graph.js';
import {fitPlanToWater, isWetFace} from './cartovox-settlement-site.js';
import {extractFaces, eulerCheck} from './cartovox-settlement-faces.js';
import {densifyBlocks, buildBlocks, assignWards, tunedWards, WARDS} from './cartovox-settlement-blocks.js';
import {subdivideBlock} from './cartovox-settlement-lots.js';
import {buildingsFor} from './cartovox-settlement-buildings.js';
import {siteTerrain,conformStreets,markSteppedLanes,STEEP_GROUND,HILL_STREET_MAX,MAX_ROAD_GRADE,HILL_CLIMB_DEG} from './cartovox-settlement-terrain.js';
import {villagePlan,hamletPlan,FARMSTEAD_PEOPLE} from './cartovox-settlement-castle.js';
import * as Det from './cartovox-settlement-math.js';
import {note} from './cartovox-settlement-notes.js';
// A figure as the reader's language writes it (web/formatting.js): an
// English interface keeps the device's own, as toLocaleString() wrote it.
const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
  ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/* Plans with a main axis. On a regional slope of 1 in 20 or more that axis is laid
   along the contour, so the main street runs across the slope rather than up it. */
const AXIAL=new Set(['grid','linear','crossroads','organic','twin','boroughs']);
function contourAxis(axis,uphill){
 const along=Det.atan2(uphill[1],uphill[0])+Math.PI/2;
 // Of the two ways along the contour, the one nearer the seeded axis, so the plan's
 // ends and its sides stay the seed's own.
 const turn=a=>Math.abs(((a-axis)%(2*Math.PI)+3*Math.PI)%(2*Math.PI)-Math.PI);
 return turn(along)<=turn(along+Math.PI)?along:along+Math.PI;
}

/* Each approach line cut where it first meets one of `lines`, walking in from its entry. */
function clipApproaches(approaches,lines){
 if(!lines.length)return approaches;
 return approaches.map(approach=>{
  const pts=approach.pts;
  for(let i=1;i<pts.length;i++){
   const a=pts[i-1],b=pts[i];let best=null;
   for(const line of lines)for(let j=1;j<line.pts.length;j++){
    const c=line.pts[j-1],d=line.pts[j],r=[b[0]-a[0],b[1]-a[1]],q=[d[0]-c[0],d[1]-c[1]],den=r[0]*q[1]-r[1]*q[0];
    if(Math.abs(den)<1e-12)continue;
    const t=((c[0]-a[0])*q[1]-(c[1]-a[1])*q[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;
    if(t>1e-6&&t<=1&&u>=0&&u<=1&&(!best||t<best.t))best={t,point:[c[0]+q[0]*u,c[1]+q[1]*u]};
   }
   if(best)return {...approach,pts:[...pts.slice(0,i),best.point]};
  }
  return approach;
 });
}

/* The street segments of a plan that close round blocks on dry ground, as polylines:
   its graph pruned of spurs, approaches left out. */
function coreSegments(lines){
 const core=pruneToCore(buildStreetGraph(lines.filter(line=>line.role!=='approach'))).graph,out=[];
 for(let e=0;e<core.edgeCount;e++)out.push({pts:[core.point(core.ea[e]),core.point(core.eb[e])]});
 return out;
}

/* The compass bearing of the first road in that is a road (not the sea or a railway), or null. */
function firstBearing(bearings){
 for(const entry of bearings||[]){
  const bearing=typeof entry==='number'?entry:Number(entry?.bearing_deg),kind=typeof entry==='object'?entry?.kind:null;
  if(Number.isFinite(bearing)&&kind!=='sea'&&entry?.route_type!=='railway'&&!['mainline','branch'].includes(kind))return bearing;
 }
 return null;
}

/* The line of a road through a town, in frame radians (x east, y south): two of its
   roads that leave on opposite bearings, within 35 degrees; else null. */
function throughAxis(bearings){
 const list=(bearings||[]).map(r=>typeof r==='number'?{bearing_deg:r}:r)
  .filter(r=>r&&r.kind!=='sea'&&r.route_type!=='railway'&&!['mainline','branch'].includes(r.kind)&&Number.isFinite(r.bearing_deg)).map(r=>r.bearing_deg);
 for(let i=0;i<list.length;i++)for(let j=i+1;j<list.length;j++){
  if(Math.abs(((list[i]-list[j])%360+540)%360-180)>145)return (list[i]-90)*Math.PI/180;
 }
 return null;
}

/* Does the segment a-b pass into a ring: an end inside it, or across one of its sides? */
function crossesRing(a,b,ring){
 if(pointInRing(a,ring)||pointInRing(b,ring)||pointInRing([(a[0]+b[0])/2,(a[1]+b[1])/2],ring))return true;
 return ring.some((p,i)=>crossesProperly(a,b,p,ring[(i+1)%ring.length]));
}

/* The buildings no street of the graph runs into. */
function clearOfStreets(buildings,graph){
 const cell=40,bins=new Map(),segments=[];
 for(let e=0;e<graph.edgeCount;e++)segments.push([graph.point(graph.ea[e]),graph.point(graph.eb[e])]);
 segments.forEach(([a,b],k)=>{
  for(let x=Math.floor(Math.min(a[0],b[0])/cell);x<=Math.floor(Math.max(a[0],b[0])/cell);x++)
   for(let y=Math.floor(Math.min(a[1],b[1])/cell);y<=Math.floor(Math.max(a[1],b[1])/cell);y++){const key=x+','+y;(bins.get(key)||bins.set(key,[]).get(key)).push(k);}
 });
 return buildings.filter(b=>{
  const box=bbox(b.ring),seen=new Set();
  for(let x=Math.floor(box.x0/cell);x<=Math.floor(box.x1/cell);x++)for(let y=Math.floor(box.y0/cell);y<=Math.floor(box.y1/cell);y++)for(const k of bins.get(x+','+y)||[]){
   if(seen.has(k))continue;seen.add(k);
   if(crossesRing(segments[k][0],segments[k][1],b.ring))return false;
  }
  return true;
 });
}

/** One pass at a given radius. Deterministic in (seed, archetype, radius). */
function attempt(archetype,radius,seed,context){
 const s=streams(seed);
 const block=context.blockSize??46;
 // The ground this plan stands on (cartovox-settlement-terrain.js). On level ground
 // or a gentle slope nothing below changes.
 const ground=context.ground?context.ground(radius,archetype):null;
 // A street village lies along the road through it, its street that road: drawn across
 // it, the village stood broadside to its own road, which met it in the middle of a
 // back lane. A village by water keeps the water's line.
 const through=archetype==='linear'&&!context.site?throughAxis(context.bearings):null;
 const laid=through??context.axis;
 const axisFor=context.valleyAxis??(ground?.uphill&&ground.tilt>=STEEP_GROUND&&AXIAL.has(archetype)&&Number.isFinite(laid)?contourAxis(laid,ground.uphill):laid);
 // A village or a town of up to about 5,000 on its hill winds up it in one street
 // (hillStreetPlan); a larger town on one has its rings, each on its contour.
 const hasHill=ground?.summit?ground.prominence>=5:ground?.hill_m>0;
 const hillStreet=archetype==='hilltop'&&hasHill&&(context.village||context.population<=HILL_STREET_MAX);
 // A larger town on a hill too steep to drive straight up has its main streets wind up
 // it, crossing the contours at the angle that keeps them to a cart's grade on its
 // steepest flank (never at less than HILL_CLIMB_DEG to the ring streets they cross).
 const climb=archetype==='hilltop'&&!hillStreet&&hasHill&&ground.maxSlope>MAX_ROAD_GRADE*1.05
  ?Math.max(HILL_CLIMB_DEG*Math.PI/180,Det.asin(Math.min(1,MAX_ROAD_GRADE*.9/ground.maxSlope))):null;
 // A hill town that raises a castle keeps its top for it (context.keep, cartovox-city-citadel.js).
 const keep=archetype==='hilltop'&&!context.village&&context.keep?context.keep(radius):0;
 const {lines,anchors,axis}=hillStreet?hillStreetPlan(radius,s.stream('plan.seed'),{bearing:firstBearing(context.bearings),depth:context.blockDepth,people:context.village?null:context.population,height:ground.height,summit:ground.summit,keep})
  :planSeed(archetype,radius,s.stream('plan.seed'),{block,depth:context.blockDepth,axis:axisFor,valley:Number.isFinite(context.valleyAxis),lots:context.lots,stretch:context.stretch?context.stretch(archetype):null,climb,roads:context.bearings,keep});
 // An approach road comes in as far as the first street of the plan it meets, and the
 // plan's streets carry it on. Run on to the market it lay alongside a main street for
 // much of its length (a valley road beside a river town's main street); the two met at
 // hair-thin angles, and the graph tidied the main street away. A hill town whose main
 // streets wind up its hill (climb) is entered the same way; one without them keeps the
 // whole line, re-laid in ramps all the way to the top.
 // (Its rings are laid on their contours first, so its roads in end on them as they run.)
 const approaches=clipApproaches(approachLines(context.bearings||[],radius,radius*1.55,anchors,s.stream('plan.approach'),context.field),archetype==='hilltop'&&!hillStreet&&!climb?[]:climb?conformStreets(lines,ground):lines);
 // The site's water is laid down first (cartovox-settlement-site.js): streets stop at its
 // quays and cross only at the bridges the plan builds.
 // A village's water is brought in to the streets it keeps on dry ground: the plan's
 // core, without the spokes and lane ends the graph would prune as spurs. A shore that
 // was drawn stays where it was drawn, and the town is moved down to it (`shift`).
 let planLines=conformStreets([...lines,...approaches],ground);
 const site=context.site?context.site(radius,archetype,context.village||context.site.drawn?coreSegments(planLines):null):null,obstacles=context.obstacles||[];
 if(site?.shift&&(site.shift[0]||site.shift[1])){
  const [dx,dy]=site.shift,move=p=>[p[0]+dx,p[1]+dy];
  for(const a of anchors)a.pt=move(a.pt);
  planLines=conformStreets([...lines,...approaches].map(line=>({...line,pts:line.pts.map(move)})),ground);
 }
 // An island town's road comes in over its causeway, down its middle (causewayRoad).
 const causeway=site?.bodies?.find(body=>body.causeway)?.causeway;
 if(causeway)planLines=causewayRoad(planLines,causeway,radius,ground);
 const wetRings=[...(site?.bodies||[]).map(body=>body.corridor||body.ring).filter(Boolean),...obstacles];
 let fitted=null;
 if(wetRings.length){fitted=fitPlanToWater(planLines,site,{radius,population:context.population,obstacles,toward:anchors.find(a=>a.kind==='market'||a.kind==='green')?.pt||[0,0],centre:site?.shift||[0,0]});planLines=fitted.lines;}
 planLines=constrainStreetPlan(planLines,context.lockedStreets,wetRings,radius);
 let graph=buildStreetGraph(planLines);
 if(fitted){const middle=anchors.find(a=>a.kind==='market'||a.kind==='green')?.pt||[0,0],home=wetRings.some(r=>pointInRing(middle,r))?[0,0]:middle;graph=keepComponentNear(graph,home);
  // A town built on one bank of a river has, across its bridge, a bridgehead suburb and
  // no more: the plan's streets on the far bank are kept only near the bridge's far end.
  // Before, the half of a ring town that fell across the water was kept or dropped
  // whole, so the town either stood back from its river or doubled across it.
  if(site?.bodies?.some(body=>body.kind==='river')&&!site.straddle&&fitted.bridges.length){
   const ends=fitted.bridges.map(b=>site.side(b.a)<0?b.a:b.b),reach=radius*(context.population<600?.2:context.population<2500?.32:.45);
   graph=keepComponentNear(keepEdges(graph,(a,b,meta)=>{const m=[(a[0]+b[0])/2,(a[1]+b[1])/2];return meta.role==='bridge'||site.side(m)>0||ends.some(f=>Det.hypot(m[0]-f[0],m[1]-f[1])<=reach);}),home);
  }
 }
 // A bridge stands where the kept plan reaches it; one stranded with a fragment is not built.
 const onPlan=p=>{for(let v=0;v<graph.nodeCount;v++)if(Det.hypot(graph.x[v]-p[0],graph.y[v]-p[1])<3)return true;return false;};
 const bridges=(fitted?.bridges||[]).filter(b=>onPlan(b.a)||onPlan(b.b));
 const core=pruneToCore(graph),pruned=dropEnclosed(core.graph,core.spurs);
 graph=pruned.graph;
 if(!graph.edgeCount)return {graph,blocks:[],lots:[],buildings:[],spurs:[],bridges:[],shore:[],site,anchors,axis,diagnostics:['The street plan produced no streets.']};
 // A salt flat on the town's ground (its field's, cartovox-city-terrain.js) is crossed by
 // its streets but never built on: a block mostly on its crust is left open.
 const barren=(context.field?.salt||[]).map(body=>body.polygon);
 const skip=wetRings.length||barren.length?face=>isWetFace(face.ring,wetRings)||isWetFace(face.ring,barren):null;
 // A ring town's market place, inside its own ring street, is never cut into lanes. (Its
 // face may take in a corner beyond the ring where two spokes meet it close together.)
 const marketFace=face=>{
  let ring=0,all=0;
  for(const h of face.half){const e=h>>>1,l=Det.hypot(graph.x[graph.ea[e]]-graph.x[graph.eb[e]],graph.y[graph.ea[e]]-graph.y[graph.eb[e]]);all+=l;if(['market-ring','castle-ring'].includes(graph.emeta[e]?.role))ring+=l;}
  return ring>=all*.6;
 };
 const {faces,diagnostics}=densifyBlocks(graph,context.targetBlockArea??1700,s.stream('street.densify'),9,{skip:skip?face=>skip(face)||marketFace(face):marketFace});
 markSteppedLanes(graph,ground);
 const built=buildBlocks(graph,faces,{skip});
 // Dangling fixed streets have no face boundary; reserve their full width as well.
 const blocks=context.lockedStreets.length?built.blocks.filter(b=>avoidsLockedStreets(b.ring,context.lockedStreets)):built.blocks;
 let shorePoints=(fitted?.shore||[]).flat();
 // Which way the river runs (its course is laid downstream), for the trades that use it.
 const course=(site?.bodies||[]).find(body=>body.kind==='river'&&body.centre?.length>=2)?.centre;
 let run=course?[course.at(-1).p[0]-course[0].p[0],course.at(-1).p[1]-course[0].p[1]]:null;
 // On a world's own ground the water is the field's, not a site the plan lays: the wards
 // read its banks and shores within the town's reach, and its river's way downstream. A
 // world river town had no water to read, so no tanyard and no quarter by the water.
 if(!shorePoints.length&&context.field?.water?.length){
  const near=fieldShore(context.field.water,radius*2.5);
  shorePoints=near.points;
  if(!run&&near.flow)run=near.flow;
 }
 const runLength=run?Det.hypot(run[0],run[1]):0;
 // A castle's ground on a hill town's top is open, kept for it; the market goes below.
 const onCastle=b=>{let ring=0,all=0;b.ring.forEach((p,k)=>{const l=dist(p,b.ring[(k+1)%b.ring.length]);all+=l;if(b.streets?.[k]?.role==='castle-ring')ring+=l;});return all>0&&ring>=all*.6;};
 const castleGround=keep?blocks.filter(onCastle):[];
 assignWards(castleGround.length?blocks.filter(b=>!castleGround.includes(b)):blocks,{population:context.population,anchors,water:shorePoints,slumShare:context.slumShare,districts:context.districts,temple:context.temple,templeMax:context.templeMax,goods:context.goods,hamlet:context.hamlet,
  flow:runLength>1?[run[0]/runLength,run[1]/runLength]:null});
 for(const b of castleGround){b.ward='green';b.dCore=0;b.castleGround=true;}
 const wards=context.wards;
 // How built-up the middle of the town is: a village keeps its gardens, a town's core is
 // built up in continuous rows, a city's more so (cartovox-settlement-lots.js).
 // A town at a crossroads is built up the more, as its trade drew people to its market.
 const dense=Math.min(1,(context.population>=5000?1:context.population>=1500?.8:context.population>1000?.55:.25)+context.crossroads);
 const lots=blocks.flatMap(b=>subdivideBlock(b,s,{wards,dense,village:context.village,hamlet:context.hamlet}));
 // A church's length from the place it serves: a chapel of twenty metres in a hamlet, a
 // parish church of forty in a market town, a great church of a hundred in a capital.
 let buildings=buildingsFor(lots,s,{wards,maxAspect:archetype==='boroughs'?3.1:undefined,churchLength:Math.max(18,Math.min(105,12+.85*Math.sqrt(context.population||400))),
  forms:!!context.buildingForms,medina:!!context.medina,flatCourtyard:!!context.flatCourtyard});
 if(context.lockedStreets.length)buildings=buildings.filter(b=>avoidsLockedStreets(b.ring,context.lockedStreets));
 // A street the blocks were not cut round (a hill road's ramp laid over a block's
 // corner) runs over its plots: a house it would run through is not built. (The dead
 // ends the plan pruned are drawn only up to the blocks, so they keep their houses.)
 buildings=clearOfStreets(buildings,graph);
 return {graph,blocks,lots,buildings,spurs:pruned.spurs,bridges,shore:fitted?.shore||[],site,anchors,axis,faces,diagnostics};
}

/**
 * Build a settlement whose housing matches its population.
 * Buildings scale roughly with radius squared, so one corrective step lands close and
 * three converge. Stopping inside a tolerance band rather than on an exact count keeps
 * the plan's own character instead of stretching it to hit a number.
 */
/* The banks and shores of a field's water within `reach` of the town's centre, a point
   every few metres, and the way its nearest river runs downstream (its centreline is
   laid downstream): {points, flow}. */
function fieldShore(water,reach){
 const points=[],step=6;
 let flow=null,best=Infinity;
 for(const body of water){
  let rings=[];
  if(Array.isArray(body.polygon)&&body.polygon.length>=3)rings=[body.polygon];
  else if(Array.isArray(body.centreline)&&body.centreline.length>=2){
   const line=body.centreline,h=(Number(body.width_m)||8)/2,left=[],right=[];
   for(let i=0;i<line.length;i++){
    const a=line[Math.max(0,i-1)],b=line[Math.min(line.length-1,i+1)],L=Det.hypot(b[0]-a[0],b[1]-a[1])||1,n=[-(b[1]-a[1])/L,(b[0]-a[0])/L];
    left.push([line[i][0]+n[0]*h,line[i][1]+n[1]*h]);right.push([line[i][0]-n[0]*h,line[i][1]-n[1]*h]);
   }
   rings=[left,right];
   if(body.kind==='river'){
    const d=Math.min(...line.map(p=>Det.hypot(p[0],p[1])));
    if(d<best){best=d;flow=[line.at(-1)[0]-line[0][0],line.at(-1)[1]-line[0][1]];}
   }
  }
  for(const ring of rings)for(let k=0;k+1<ring.length;k++){
   const a=ring[k],b=ring[k+1],L=Det.hypot(b[0]-a[0],b[1]-a[1]),n=Math.max(1,Math.ceil(L/step));
   for(let j=0;j<n;j++){const p=[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n];if(Det.hypot(p[0],p[1])<=reach)points.push(p);}
  }
 }
 return {points,flow:best<=reach?flow:null};
}

/* How far out (in plan radii) an island town's causeway road runs, toward the mainland
   past the sheet; and how far off the causeway's line (radians) a road in comes over it. */
const CAUSEWAY_ROAD_REACH=4,CAUSEWAY_ROAD_SPREAD=.6;

/*
 * An island town's road in, laid down the middle of its causeway from the mainland to the
 * island's shore and on to the town as the plan's road in from that side ran: a road in
 * laid by its bearing alone wandered off the causeway's thirty-odd metres into the sea and
 * was cut there, leaving the causeway bare out from the island. A town with no road from
 * that side has one laid in over it to the shore.
 */
function causewayRoad(lines,{u,shore},radius,ground){
 const along=line=>{
  const p=line.pts[0],d=Det.hypot(p[0],p[1]);
  return d>shore&&(p[0]*u[0]+p[1]*u[1])/d>Det.cos(CAUSEWAY_ROAD_SPREAD);
 };
 const far=[u[0]*radius*CAUSEWAY_ROAD_REACH,u[1]*radius*CAUSEWAY_ROAD_REACH],root=[u[0]*shore,u[1]*shore];
 let laid=-1;
 const out=lines.map((line,k)=>{
  if(line.role!=='approach'||laid>=0||!along(line))return line;
  laid=k;
  const i=line.pts.findIndex(p=>Det.hypot(p[0],p[1])<=shore*.92);
  return {...line,pts:[far,root,...(i>=0?line.pts.slice(i):[line.pts.at(-1)])]};
 });
 if(laid<0){out.push({pts:[far,root,[u[0]*shore*.8,u[1]*shore*.8]],cls:5,width:roadWidth('main'),role:'approach',kind:'main'});laid=out.length-1;}
 out[laid]=conformStreets([out[laid]],ground)[0];
 return out;
}

export function planTown(recipe,options={}){
 const b=recipe.settlement||{};
 const village=villagePlan(recipe),hamlet=hamletPlan(recipe);
 // A hamlet's homes are farmsteads, each a household of its family and its hands. A
 // town where the world's highways meet (crossroads, below) houses more to a plot: its
 // trade drew people faster than its ground was let.
 const crossroads=Math.max(0,Math.min(.3,Number(recipe.worldContext?.crossroads?.growth)||0));
 const target=Math.max(1,Math.ceil(b.population/(b.urbanDensity||(hamlet?FARMSTEAD_PEOPLE:village?4:8*(1+crossroads/2)))));
 const seed=recipe.seed>>>0;
 const s=streams(seed);
 let archetype=options.archetype||chooseArchetype(recipe,s.stream('plan.archetype'));
 // A hamlet is its farmsteads strung along its road: a ring of lanes or a green round a
 // handful of farms is a village's plan. (By the water or on its hill it keeps its site's.)
 if(hamlet&&!options.archetype&&!['harbour','hilltop'].includes(archetype))archetype='linear';
 // Author plan controls. These are real parameters of the pipeline, not post-hoc
 // adjustments: block size changes where the lanes go, which changes everything after.
 const plan=recipe.townPlan||{};
 // Town blocks big enough to be built round: a ring of house plots about 20 m deep on
 // every street, with yards and gardens inside (cartovox-settlement-lots.js).
 // A village's blocks are a croft deep: the farmhouses' tofts run long and narrow from
 // the street back to the back lane (blockDepth), about 90 m, and its blocks are not
 // cut into a town's lanes until they pass about twice that.
 const baseBlock=village?7000:2800;
 const density=Math.max(.3,Math.min(3,plan.blockScale??1));
 const hillFor=radius=>Math.max(60,radius*1.5);
 const context={
  population:b.population,
  // The world's own ground the town stands on, when it has one (its water, for the wards).
  field:options.field||null,
  // What the town's market credits it with making: its trades' quarters (goodsTrades).
  goods:Array.isArray(b.goods)?b.goods:null,
  bearings:Array.isArray(options.bearings)?options.bearings:Array.isArray(b.roadBearings)?b.roadBearings:[],
  blockSize:(village?40:46)*Math.sqrt(density),
  blockDepth:village?92*Math.sqrt(density):undefined,
  targetBlockArea:baseBlock*density,
  axis:options.axis,valleyAxis:options.valleyAxis,
  site:options.site||null,
  obstacles:options.obstacles||[],
  lockedStreets:options.lockedStreets||[],
  lots:target,
  stretch:Number.isFinite(options.valleyAxis)?()=>[1.35,.88]:options.stretch||null,
  keep:options.keep||null,
  // A town asked for no temple has no churchyard block for one (a village always has its
  // church; a hamlet goes to the next village's). Temples and churches (b.faith) has the
  // last word: none raises no church even in a village, few the principal one alone.
  temple:b.faith!=='none'&&!hamlet&&(village||b.temple!==false),
  ...(b.faith==='few'?{templeMax:1}:{}),
  // A village's houses are cottages, each detached in its garden (tunedWards).
  wards:tunedWards(plan,{village}),
  buildingForms:!!options.buildingForms,
  medina:!!options.medina,
  flatCourtyard:!!options.flatCourtyard,
  village,hamlet,
  // A town where the world's highways meet or cross its river (world/settlement_context.py
  // crossroads_growth): grown by that share, and built up the more for it.
  crossroads,
  slumShare:plan.slumShare,
  districts:plan.districts||[],
  // The regional tilt and, under a hilltop town, its hill; the valley sides (at most
  // 3%) are drawn after the plan, beside water it does not yet know about.
  // A city's own field (web/cartovox-city-terrain.js), when it has one, is the ground.
  ground:(radius,archetype)=>siteTerrain(recipe,{radius,archetype,hillRadius:hillFor(radius),field:options.field||null}),
 };
 // Redrawing a district must not move the rest of the town. Randomness is keyed on
 // position, so unaffected blocks rebuild identically; pinning the radius stops the
 // calibration loop from resizing the settlement because one quarter changed.
 const pinned=Number.isFinite(plan.radius)&&plan.radius>0?plan.radius:null;
 // Bracket, then bisect. A single multiplicative correction assumes buildings scale
 // with radius squared, which fails at the small end: a ring archetype simply cannot
 // form blocks below a certain size, so the count climbs far faster than area there.
 const trace=[];
 let best=null;
 // Score by log ratio, not absolute difference. A plan with a quarter of the housing
 // it needs is worse than one with a fifth too much, and absolute difference says the
 // opposite whenever the target is small.
 // A plan with too many houses past the band has its outermost blocks laid out as
 // gardens below (gardenOutskirts), so it ends near the number; one with too few stays
 // short. Too many therefore counts for half: a river village of 300 people chose a plan
 // of 43 houses (172 people) over one of 158 that gardens down to the number.
 const error=n=>n>0?(n>target?.5:1)*Math.abs(Det.log(n/target)):Infinity;
 const measure=radius=>{
  const result=attempt(archetype,radius,seed,context);
  result.radius=radius;
  const n=result.buildings.length;
  trace.push({radius:Math.round(radius),buildings:n});
  if(!best||error(n)<error(best.buildings.length)){best=result;best.radius=radius;}
  return n;
 };
 // At a trading junction the usual 20% overshoot can swallow the entire
 // density bonus. Refine the radius until the miss is smaller than half
 // the expected gain, within the same bounded number of attempts.
 const tolerance=crossroads&&!village&&!b.urbanDensity?crossroads/4:null;
 const inBand=n=>tolerance===null?n>=target*.85&&n<=target*1.2:Math.abs(n-target)<=target*tolerance;
 // A pass or a valley leads out in both directions along the floor.
 if(Number.isFinite(context.valleyAxis)&&!context.bearings.length)
  context.bearings=[90,270].map(a=>({bearing_deg:a+context.valleyAxis*180/Math.PI,valley:true}));
 // A locked street fixes part of the town's footprint. The calibration may grow
 // around it, but cannot start or shrink to a town that excludes that footprint.
 const minimumRadius=Math.max(context.site?.ringRadius||0,context.lockedStreets.length?context.lockedStreets.reduce((reach,f)=>f.geometry.coordinates.reduce((r,p)=>Math.max(r,Det.hypot(...p)+streetWidth(f)/2),reach),50):0);
 if(context.lockedStreets.length&&minimumRadius>6000)throw Error(t('Cannot re-plan with locked streets: the fixed street footprint exceeds the planner\'s 6,000 metre radius limit. Unlock or shorten the street first.'));
 let radius=pinned??Math.max(70,minimumRadius,Math.sqrt(target)*(village?10:9));
 let n=measure(radius);
 if(pinned){best.radius=pinned;best.archetype=archetype;best.target=target;best.calibration=trace;best.village=village;best.hamlet=hamlet;best.plan=plan;
  // Its outskirts are gardened as the unpinned town's were, so pinning the radius it
  // reported reproduces it.
  if(best.buildings.length>target*1.2)gardenOutskirts(best,target*1.1,{inward:!!context.site?.ringRadius});
  const pinnedLots=best.buildings.length;
  best.band=pinnedLots<=1200?'full':pinnedLots<=2500?'courses':pinnedLots<=9000?'plain':'massed';
  best.notes=[];best.hillRadius=hillFor(pinned);
  const fixedPts=best.buildings.flatMap(x=>x.ring).concat(best.blocks.flatMap(x=>x.ring),context.lockedStreets.flatMap(f=>f.geometry.coordinates));
  best.extent=fixedPts.length?bbox(fixedPts):{x0:-pinned,y0:-pinned,x1:pinned,y1:pinned,w:pinned*2,h:pinned*2};
  best.builtRadius=fixedPts.length?Math.max(Math.abs(best.extent.x0),Math.abs(best.extent.x1),Math.abs(best.extent.y0),Math.abs(best.extent.y1)):pinned;
  verifyLockedGraph(best.graph,best.spurs,context.lockedStreets);
  return best;}
 // A plan can collapse at an unlucky axis and yield nothing at all. Try other radii,
 // then other archetypes, rather than returning an empty settlement.
 if(n===0){
  for(const factor of [1.6,.6,2.4]){n=measure(Math.max(minimumRadius,radius*factor));if(n>0){radius=Math.max(minimumRadius,radius*factor);break;}}
 }
 if(n===0){
  const grid=plannedTown(recipe)||recipe.settlement?.districtPattern==='grid'||options.archetype==='grid';
  for(const alt of ARCHETYPES){
   if(alt===archetype||alt==='grid'&&!grid)continue;
   const trial=attempt(alt,radius,seed,context);
   trace.push({radius:Math.round(radius),buildings:trial.buildings.length,archetype:alt});
   if(trial.buildings.length){best=trial;best.radius=radius;archetype=alt;n=trial.buildings.length;break;}
  }
 }
 if(!inBand(n)&&n>0){
  let lo=radius,hi=radius,loN=n,hiN=n;
  if(n<target){
   // Grow until the target is bracketed, and stop the moment it is. Advancing lo one
   // more time would step the bracket past the answer entirely.
   for(let i=0;i<6;i++){lo=hi;loN=hiN;hi=Math.min(6000,hi*1.4);hiN=measure(hi);if(hiN>=target)break;}
  }else{
   for(let i=0;i<6;i++){hi=lo;hiN=loN;lo=Math.max(50,minimumRadius,lo/1.4);loN=measure(lo);if(loN<=target)break;}
  }
  for(let i=0;i<5&&hi-lo>3;i++){
   if(inBand(best.buildings.length))break;
   const mid=(lo+hi)/2,midN=measure(mid);
   if(inBand(midN))break;
   if(midN<target)lo=mid;else hi=mid;
  }
 }
 // Some plans simply cannot hold some populations: a street village of twenty thousand
 // is a forty-street sprawl, not a street village. Rather than stretch one past sense,
 // try plans that can carry the housing and say plainly that the plan was changed.
 const notes=[];
 if(best.buildings.length<target*.45){
  const asked=archetype;
  let rescued=null;
  for(const alt of ['crossroads','radial','green','organic']){
   if(alt===asked)continue;
   const trial=attempt(alt,Math.max(70,minimumRadius,Math.sqrt(target)*(village?10:9)),seed,context);
   trace.push({radius:Math.round(radius),buildings:trial.buildings.length,archetype:alt});
   if(trial.buildings.length>best.buildings.length*1.5){rescued={result:trial,alt};break;}
  }
  if(rescued){
   notes.push(note('A {asked} plan cannot hold {people} people; this settlement uses a {alt} plan instead. Reduce the population to keep the {asked} plan.',{asked,people:deviceNumber(b.population),alt:rescued.alt}));
   best=rescued.result;best.radius=rescued.result.radius??radius;archetype=rescued.alt;
  }
 }
 radius=best.radius;
 // A plan's building count is not a smooth function of its radius: one more street
 // reaching the water joins a whole quarter to the plan, and a capital went from 784
 // buildings at 494 m to 2,148 at 500 m, so no radius held its 1,500. Past the band, the
 // blocks furthest from the market are laid out as gardens and orchards instead, as the
 // edge of a town often was, until the housing fits.
 // A town ringing its small island (drawnShoreSite) keeps its waterfront and gardens its
 // middle instead.
 if(!pinned&&best.buildings.length>target*1.2)gardenOutskirts(best,target*1.1,{inward:!!context.site?.ringRadius});
 // Scale band. Compute is not the constraint at any size the engine accepts: a city of
 // two hundred thousand plans in a couple of seconds. What actually limits the top band
 // is the browser drawing tens of thousands of shapes, so say that rather than imply a
 // generation limit that does not exist.
 // Named for the roof detail it selects, not for settlement status: this band is about
 // how much artwork each building carries, and the thresholds match the renderer's.
 const lots=best.buildings.length;
 best.band=lots<=1200?'full':lots<=2500?'courses':lots<=9000?'plain':'massed';
 best.hillRadius=hillFor(best.radius);
 if(best.band==='massed')notes.push(note('This plan draws {count} buildings, so roofs are drawn as simple masses. Generation stays quick, but a sheet this dense is slow to display and to open in other software. Reduce the population or raise occupancy for a lighter map.',{count:deviceNumber(lots)}));
 best.notes=notes;
 best.archetype=archetype;
 best.target=target;
 best.calibration=trace;
 best.village=village;best.hamlet=hamlet;
 best.plan=plan;
 const pts=best.buildings.flatMap(x=>x.ring).concat(best.blocks.flatMap(x=>x.ring),context.lockedStreets.flatMap(f=>f.geometry.coordinates));
 best.extent=pts.length?bbox(pts):{x0:-best.radius,y0:-best.radius,x1:best.radius,y1:best.radius,w:best.radius*2,h:best.radius*2};
 best.builtRadius=pts.length?Math.max(
  Math.abs(best.extent.x0),Math.abs(best.extent.x1),Math.abs(best.extent.y0),Math.abs(best.extent.y1)
 ):best.radius;
 verifyLockedGraph(best.graph,best.spurs,context.lockedStreets);
 return best;
}

/* Wards that stay built when the outskirts become gardens: the town's civic and open
   ground, and its waterfront. */
const KEEP_BUILT=new Set(['market','green','temple','manor','docks','garden']);
/** Turn the outermost housing blocks into gardens until at most `limit` buildings stand. */
function gardenOutskirts(town,limit,{inward=false}={}){
 const count=new Map(),blockOf=new Map(town.lots.map(l=>[l.id,l.block]));
 for(const b of town.buildings){const block=blockOf.get(b.lot);if(block!==undefined)count.set(block,(count.get(block)||0)+1);}
 // Inward (a town ringing its island) the band between its market and its waterfront
 // goes first, so both stay built.
 const top=Math.max(0,...town.blocks.map(b=>b.dCore??0));
 const reach=inward?b=>-Math.abs((b.dCore??0)-.55*top):b=>b.dCore??0;
 const outer=town.blocks.filter(b=>!KEEP_BUILT.has(b.ward)).sort((p,q)=>reach(q)-reach(p)||p.id-q.id);
 let n=town.buildings.length;const gone=new Set();
 for(const block of outer){
  if(n<=limit)break;
  const k=count.get(block.id)||0;
  // Never below the band's floor for the sake of one big block.
  if(n-k<limit*.8)continue;
  block.ward='garden';gone.add(block.id);n-=k;
 }
 if(!gone.size)return;
 const lots=new Set(town.lots.filter(l=>gone.has(l.block)).map(l=>l.id));
 town.lots=town.lots.filter(l=>!gone.has(l.block));
 town.buildings=town.buildings.filter(b=>!lots.has(b.lot));
 town.gardened=gone.size;
}

/** Structural report, used by tests and by the generation diagnostics panel. */
export function townReport(town){
 const wards={};
 for(const block of town.blocks)wards[block.ward]=(wards[block.ward]||0)+1;
 const withFrontage=town.lots.filter(l=>l.frontage).length;
 // Blocks meant to be built on that carry no building at all.
 const builtLots=new Set(town.buildings.map(x=>x.lot)),builtBlocks=new Set(town.lots.filter(l=>builtLots.has(l.id)).map(l=>l.block));
 const buildable=town.blocks.filter(x=>!WARDS[x.ward]?.open);
 return {
  archetype:town.archetype,
  centres:town.anchors.filter(a=>a.label).map(a=>({name:a.label,point:a.pt})),
  detail_band:town.band,
  blocks:town.blocks.length,
  lots:town.lots.length,
  buildings:town.buildings.length,
  target:town.target,
  frontage_share:town.lots.length?withFrontage/town.lots.length:1,
  empty_blocks:buildable.filter(x=>!builtBlocks.has(x.id)).length,
  bridges:(town.bridges||[]).length,
  wards,
  built_radius_m:Math.round(town.builtRadius),
  // The plan radius is the input the street skeleton was built from. Pin THIS to
  // rebuild a district without moving the rest; the built radius is an output.
  // Reported unrounded on purpose: the street skeleton is a continuous function of
  // this number, so even a millimetre of rounding reshuffles the whole graph.
  plan_radius_m:town.radius,
  // The hill under a hilltop town, which the sheet's ground model is built from.
  hill_radius_m:town.hillRadius,
  calibration:town.calibration,
 };
}
