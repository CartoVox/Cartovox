/* SPDX-License-Identifier: MIT
 * CartoVox settlement orchestration: recipe in, blocks and buildings out.
 *
 * Runs the pipeline and calibrates it. Different archetypes pack very differently at
 * the same radius (a street village is a thin strip, a hilltop town fills a disc), so
 * a fixed radius formula cannot serve both. Instead the town is built, counted, and
 * rebuilt at a corrected radius until it carries the housing its population needs.
 */
import {streams} from './cartovox-settlement-rng.js';
import {area, centroid, dist, bbox} from './cartovox-settlement-geom.js';
import {planSeed, chooseArchetype, approachLines, ARCHETYPES} from './cartovox-settlement-plan.js';
import {buildStreetGraph, pruneToCore, dropEnclosed} from './cartovox-settlement-graph.js';
import {extractFaces, eulerCheck} from './cartovox-settlement-faces.js';
import {densifyBlocks, buildBlocks, assignWards, tunedWards, WARDS} from './cartovox-settlement-blocks.js';
import {subdivideBlock} from './cartovox-settlement-lots.js';
import {buildingsFor} from './cartovox-settlement-buildings.js';
import {siteTerrain,conformStreets,markSteppedLanes,STEEP_GROUND} from './cartovox-settlement-terrain.js';

/* Plans with a main axis. On a regional slope of 1 in 20 or more that axis is laid
   along the contour, so the main street runs across the slope rather than up it. */
const AXIAL=new Set(['linear','crossroads','organic','twin']);
function contourAxis(axis,uphill){
 const along=Math.atan2(uphill[1],uphill[0])+Math.PI/2;
 // Of the two ways along the contour, the one nearer the seeded axis, so the plan's
 // ends and its sides stay the seed's own.
 const turn=a=>Math.abs(((a-axis)%(2*Math.PI)+3*Math.PI)%(2*Math.PI)-Math.PI);
 return turn(along)<=turn(along+Math.PI)?along:along+Math.PI;
}

/** One pass at a given radius. Deterministic in (seed, archetype, radius). */
function attempt(archetype,radius,seed,context){
 const s=streams(seed);
 const block=context.blockSize??46;
 // The ground this plan stands on (cartovox-settlement-terrain.js). On level ground
 // or a gentle slope nothing below changes.
 const ground=context.ground?context.ground(radius,archetype):null;
 const axisFor=ground?.uphill&&ground.tilt>=STEEP_GROUND&&AXIAL.has(archetype)&&Number.isFinite(context.axis)?contourAxis(context.axis,ground.uphill):context.axis;
 const {lines,anchors,axis}=planSeed(archetype,radius,s.stream('plan.seed'),{block,axis:axisFor,lots:context.lots});
 const approaches=approachLines(context.bearings||[],radius,radius*1.55,anchors,s.stream('plan.approach'));
 let graph=buildStreetGraph(conformStreets([...lines,...approaches],ground));
 const core=pruneToCore(graph),pruned=dropEnclosed(core.graph,core.spurs);
 graph=pruned.graph;
 if(!graph.edgeCount)return {graph,blocks:[],lots:[],buildings:[],spurs:[],anchors,axis,diagnostics:['The street plan produced no streets.']};
 const {faces,diagnostics}=densifyBlocks(graph,context.targetBlockArea??1700,s.stream('street.densify'));
 markSteppedLanes(graph,ground);
 const {blocks}=buildBlocks(graph,faces);
 assignWards(blocks,{population:context.population,anchors,water:context.water||[],slumShare:context.slumShare,districts:context.districts});
 const wards=context.wards;
 const lots=blocks.flatMap(b=>subdivideBlock(b,s,{wards}));
 const buildings=buildingsFor(lots,s,{wards});
 return {graph,blocks,lots,buildings,spurs:pruned.spurs,anchors,axis,faces,diagnostics};
}

/**
 * Build a settlement whose housing matches its population.
 * Buildings scale roughly with radius squared, so one corrective step lands close and
 * three converge. Stopping inside a tolerance band rather than on an exact count keeps
 * the plan's own character instead of stretching it to hit a number.
 */
export function planTown(recipe,options={}){
 const b=recipe.settlement||{};
 const village=recipe.engine==='village'||(recipe.engine==='auto'&&b.population<=1000);
 const target=Math.max(1,Math.ceil(b.population/(b.urbanDensity||(village?4:8))));
 const seed=recipe.seed>>>0;
 const s=streams(seed);
 let archetype=options.archetype||chooseArchetype(recipe,s.stream('plan.archetype'));
 // Author plan controls. These are real parameters of the pipeline, not post-hoc
 // adjustments: block size changes where the lanes go, which changes everything after.
 const plan=recipe.townPlan||{};
 const baseBlock=village?1500:1800;
 const density=Math.max(.3,Math.min(3,plan.blockScale??1));
 const context={
  population:b.population,
  bearings:Array.isArray(b.roadBearings)?b.roadBearings:[],
  blockSize:(village?40:46)*Math.sqrt(density),
  targetBlockArea:baseBlock*density,
  axis:options.axis,
  water:options.water||[],
  lots:target,
  wards:tunedWards(plan),
  slumShare:plan.slumShare,
  districts:plan.districts||[],
  // The regional tilt and, under a hilltop town, its hill; the valley sides (at most
  // 3%) are drawn after the plan, beside water it does not yet know about.
  ground:(radius,archetype)=>siteTerrain(recipe,{radius,archetype}),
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
 const error=n=>n>0?Math.abs(Math.log(n/target)):Infinity;
 const measure=radius=>{
  const result=attempt(archetype,radius,seed,context);
  result.radius=radius;
  const n=result.buildings.length;
  trace.push({radius:Math.round(radius),buildings:n});
  if(!best||error(n)<error(best.buildings.length)){best=result;best.radius=radius;}
  return n;
 };
 const inBand=n=>n>=target*.85&&n<=target*1.2;
 let radius=pinned??Math.max(70,Math.sqrt(target)*(village?13:14.5));
 let n=measure(radius);
 if(pinned){best.radius=pinned;best.archetype=archetype;best.target=target;best.calibration=trace;best.village=village;best.plan=plan;
  const pinnedLots=best.buildings.length;
  best.band=pinnedLots<=1200?'full':pinnedLots<=2500?'courses':pinnedLots<=9000?'plain':'massed';
  best.notes=[];best.hillRadius=Math.max(60,pinned*1.5);
  const fixedPts=best.buildings.flatMap(x=>x.ring).concat(best.blocks.flatMap(x=>x.ring));
  best.extent=fixedPts.length?bbox(fixedPts):{x0:-pinned,y0:-pinned,x1:pinned,y1:pinned,w:pinned*2,h:pinned*2};
  best.builtRadius=fixedPts.length?Math.max(Math.abs(best.extent.x0),Math.abs(best.extent.x1),Math.abs(best.extent.y0),Math.abs(best.extent.y1)):pinned;
  return best;}
 // A plan can collapse at an unlucky axis and yield nothing at all. Try other radii,
 // then other archetypes, rather than returning an empty settlement.
 if(n===0){
  for(const factor of [1.6,.6,2.4]){n=measure(radius*factor);if(n>0){radius*=factor;break;}}
 }
 if(n===0){
  for(const alt of ARCHETYPES){
   if(alt===archetype)continue;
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
   for(let i=0;i<6;i++){hi=lo;hiN=loN;lo=Math.max(50,lo/1.4);loN=measure(lo);if(loN<=target)break;}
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
   const trial=attempt(alt,Math.max(70,Math.sqrt(target)*(village?13:14.5)),seed,context);
   trace.push({radius:Math.round(radius),buildings:trial.buildings.length,archetype:alt});
   if(trial.buildings.length>best.buildings.length*1.5){rescued={result:trial,alt};break;}
  }
  if(rescued){
   notes.push(`A ${asked} plan cannot hold ${b.population.toLocaleString()} people; this settlement uses a ${rescued.alt} plan instead. Reduce the population to keep the ${asked} plan.`);
   best=rescued.result;best.radius=rescued.result.radius??radius;archetype=rescued.alt;
  }
 }
 radius=best.radius;
 // Scale band. Compute is not the constraint at any size the engine accepts: a city of
 // two hundred thousand plans in a couple of seconds. What actually limits the top band
 // is the browser drawing tens of thousands of shapes, so say that rather than imply a
 // generation limit that does not exist.
 // Named for the roof detail it selects, not for settlement status: this band is about
 // how much artwork each building carries, and the thresholds match the renderer's.
 const lots=best.buildings.length;
 best.band=lots<=1200?'full':lots<=2500?'courses':lots<=9000?'plain':'massed';
 best.hillRadius=Math.max(60,best.radius*1.5);
 if(best.band==='massed')notes.push(`This plan draws ${lots.toLocaleString()} buildings, so roofs are drawn as simple masses. Generation stays quick, but a sheet this dense is slow to display and to open in other software. Reduce the population or raise occupancy for a lighter map.`);
 best.notes=notes;
 best.archetype=archetype;
 best.target=target;
 best.calibration=trace;
 best.village=village;
 best.plan=plan;
 const pts=best.buildings.flatMap(x=>x.ring).concat(best.blocks.flatMap(x=>x.ring));
 best.extent=pts.length?bbox(pts):{x0:-best.radius,y0:-best.radius,x1:best.radius,y1:best.radius,w:best.radius*2,h:best.radius*2};
 best.builtRadius=pts.length?Math.max(
  Math.abs(best.extent.x0),Math.abs(best.extent.x1),Math.abs(best.extent.y0),Math.abs(best.extent.y1)
 ):best.radius;
 return best;
}

/** Structural report, used by tests and by the generation diagnostics panel. */
export function townReport(town){
 const wards={};
 for(const block of town.blocks)wards[block.ward]=(wards[block.ward]||0)+1;
 const withFrontage=town.lots.filter(l=>l.frontage).length;
 return {
  archetype:town.archetype,
  detail_band:town.band,
  blocks:town.blocks.length,
  lots:town.lots.length,
  buildings:town.buildings.length,
  target:town.target,
  frontage_share:town.lots.length?withFrontage/town.lots.length:1,
  wards,
  built_radius_m:Math.round(town.builtRadius),
  // The plan radius is the input the street skeleton was built from. Pin THIS to
  // rebuild a district without moving the rest; the built radius is an output.
  // Reported unrounded on purpose: the street skeleton is a continuous function of
  // this number, so even a millimetre of rounding reshuffles the whole graph.
  plan_radius_m:town.radius,
  calibration:town.calibration,
 };
}
