/* SPDX-License-Identifier: MIT
 * CartoVox settlement blocks: densify the street graph, then turn faces into wards.
 *
 * A block is a face of the street graph inset by each bounding street's half-width.
 * Wards then give blocks different characters, and that is where "this quarter looks
 * different from that one" actually comes from: lot size, coverage, setback, building
 * forms and whether frontages align at all.
 */
import {area, centroid, orientedBox, insetVariable, segmentIntersect, dist, sub, dot, unit, bbox, lerp, pointInRing, clipByLine} from './cartovox-settlement-geom.js';
import {extractFaces} from './cartovox-settlement-faces.js';
import {vary, qid} from './cartovox-settlement-rng.js';
import {CLASS} from './cartovox-settlement-graph.js';
import * as Det from './cartovox-settlement-math.js';

/**
 * Ward parameters. This table is the visible difference between quarters.
 * Slums were once `align: false`, so the aligned wards would read as aligned; drawn so,
 * a poor quarter was a scatter of sheds at every angle, which read as a fault in the map.
 * They keep their rows now and differ by plot size and a ragged building line.
 */
// Net roof area / block area, including the ground held open in yards.
export const CORE_COVERAGE={'old-town':.65,medina:.82};
export const WARDS={
 market:    {lot:0,    sigma:0,   coverage:.08, setback:0,  strategy:'none', forms:['stall'],            align:true,  jitter:0,   open:true},
 green:     {lot:0,    sigma:0,   coverage:0,   setback:0,  strategy:'none', forms:[],                   align:true,  jitter:0,   open:true},
 // Gardens and orchards on the edge of a town, where its housing gave out.
 garden:    {lot:0,    sigma:0,   coverage:0,   setback:0,  strategy:'none', forms:[],                   align:true,  jitter:0,   open:true},
 craft:     {lot:130,  sigma:.30, coverage:.62, setback:1,  strategy:'comb', forms:['rect','L'],         align:true,  jitter:.4,  terrace:true},
 townhouse: {block:.6,lot:100,  sigma:.25, coverage:.7,  setback:.5, strategy:'comb', forms:['rect'],             align:true,  jitter:.2,  terrace:true},
 gentry:    {lot:380,  sigma:.35, coverage:.32, setback:4,  strategy:'obb',  forms:['L','U','T'],        align:true,  jitter:0},
 // A rich block's garden estate: a few large plots with their houses well back, the
 // open ground inside the plots green (cartovox-city-paint.js, wealth).
 estate:    {lot:1300, sigma:.22, coverage:.17, setback:7,  strategy:'obb',  forms:['U','T'],            align:true,  jitter:0},
 manor:     {lot:1800, sigma:.2,  coverage:.2,  setback:9,  strategy:'obb',  forms:['U','T'],            align:true,  jitter:0},
 temple:    {lot:800,  sigma:.2,  coverage:.28, setback:6,  strategy:'obb',  forms:['T'],                align:true,  jitter:0},
 docks:     {lot:210,  sigma:.30, coverage:.64, setback:.5, strategy:'comb', forms:['rect','L'],         align:true,  jitter:.3,  terrace:true},
 // A poor quarter is small cottages close-packed along narrow lanes, not a scatter of
 // sheds turned every which way: its rows stay rows, only a little ragged.
 slum:      {lot:60,   sigma:.45, coverage:.72, setback:0,  strategy:'comb', forms:['rect'],             align:true,  jitter:.9},
 // A farmhouse in its croft: a long strip from the street back to the back lane.
 toft:      {lot:900,  sigma:.40, coverage:.07, setback:3,  strategy:'strips',forms:['rect','L'],        align:true,  jitter:1},
 residential:{lot:165, sigma:.35, coverage:.56, setback:1.5,strategy:'comb', forms:['rect','L'],         align:true,  jitter:.5},
 // The city builder's own quarters (cartovox-city-fill.js). The town planner above
 // never assigns them, so a town plans exactly as it did.
 industry:  {lot:900,  sigma:.35, coverage:.55, setback:2,  strategy:'obb',  forms:['rect','L'],         align:true,  jitter:.2},
 warehouse: {lot:420,  sigma:.30, coverage:.72, setback:.5, strategy:'comb', forms:['rect'],             align:true,  jitter:.2,  terrace:true},
 university:{lot:1400, sigma:.2,  coverage:.34, setback:5,  strategy:'obb',  forms:['U','L','T'],        align:true,  jitter:0},
 civic:     {lot:1200, sigma:.2,  coverage:.42, setback:3,  strategy:'obb',  forms:['U','T','rect'],     align:true,  jitter:0},
 barracks:  {lot:2000, sigma:.15, coverage:.4,  setback:4,  strategy:'obb',  forms:['U','rect'],         align:true,  jitter:0},
 suburb:    {block:.3,lot:420,  sigma:.35, coverage:.28, setback:4,  strategy:'comb', forms:['rect','L'],         align:true,  jitter:.6},
 farm:      {lot:2600, sigma:.4,  coverage:.05, setback:6,  strategy:'comb', forms:['rect','L'],         align:true,  jitter:1},
 park:      {lot:0,    sigma:0,   coverage:0,   setback:0,  strategy:'none', forms:[],                   align:true,  jitter:0,   open:true},
 cemetery:  {lot:0,    sigma:0,   coverage:0,   setback:0,  strategy:'none', forms:[],                   align:true,  jitter:0,   open:true},
 // The trades that keep to a quarter of their own (TRADES): tanyards of sheds round their
 // pits, smithies and wheelwrights' yards, the butchers' narrow shambles, guild halls.
 tannery:   {lot:340,  sigma:.30, coverage:.46, setback:1,  strategy:'comb', forms:['rect','L'],         align:true,  jitter:.35},
 smithy:    {lot:170,  sigma:.30, coverage:.58, setback:1,  strategy:'comb', forms:['rect','L'],         align:true,  jitter:.3,  terrace:true},
 shambles:  {lot:90,   sigma:.22, coverage:.74, setback:0,  strategy:'comb', forms:['rect'],             align:true,  jitter:.15, terrace:true},
 guild:     {lot:650,  sigma:.2,  coverage:.48, setback:2,  strategy:'obb',  forms:['rect'],             align:true,  jitter:0},
};

/**
 * How a market town's high street blocks are cut and built (a block's `burgage`): its
 * town houses on burgage plots, narrow strips (`width` metres of frontage) running back
 * from the street to the lane behind, a house wall to wall across the front of each and
 * its yard and long garden behind. Built round every street as a city's blocks are, a
 * town of three thousand was a grid of courtyard blocks.
 */
export const BURGAGE={...WARDS.townhouse,lot:420,sigma:.22,coverage:.22,setback:0,strategy:'strips',jitter:.1,width:8};

/** The trades a town keeps to their own quarters, each where its work had to be: tanners
    and dyers downstream on the river, smiths and wheelwrights by the gates, the butchers'
    shambles away from the market square, the guild halls by it. */
export const TRADES=['tannery','smithy','shambles','guild'];
/* The wards a trade's quarter may take over: ordinary houses and workshops, never the
   market, a church, a manor or open ground (and a tanyard, works too). */
const TRADE_FROM=new Set(['residential','craft','townhouse','slum','docks','warehouse','suburb']);

/**
 * Trade quarters about given places (the city builder plans them city-wide,
 * cartovox-city-plan.js): each anchor {trade, point, reach, most, wet?} takes up to `most`
 * of the ordinary blocks within `reach` metres of its point, nearest first; `wet`, the
 * most metres a block may stand from the water (`water`, shore points). Deterministic:
 * distance, then the block's own id, decide.
 */
export function tradeQuarters(blocks,anchors,water=[]){
 const shore=b=>b.dWater??(water.length?Math.min(...water.map(w=>dist(b.centroid,w))):Infinity);
 for(const a of anchors){
  const near=[];
  for(const b of blocks){
   // A tanyard is a works itself: on a riverside of works it takes one of their blocks.
   if(!(TRADE_FROM.has(b.ward)||(a.trade==='tannery'&&b.ward==='industry'))||b.area<150)continue;
   const d=dist(b.centroid,a.point);
   if(d<=a.reach&&!(a.wet&&shore(b)>a.wet))near.push({b,d});
  }
  near.sort((p,q)=>p.d-q.d||p.b.id-q.b.id);
  for(const {b} of near.slice(0,a.most))b.ward=a.trade;
 }
 return blocks;
}

/* The goods of a market (the world's Markets, world/markets.py ids) each trade works up. */
const TRADE_GOODS={
 // Tanners and dyers: the wet, foul trades by the river.
 tannery:['hides','furs','dyes','purple_dye','dyed_cloth'],
 smithy:['iron','steel','copper','tin','bronze','lead','zinc','silver','gold','bullion'],
 shambles:['livestock','dairy','horses'],
};
/* Goods made up by a craft with a guild of its own (the town services sheet's guilds),
   rather than sold as they came off the land. */
const GUILD_GOODS=new Set(['wool','flax','linen','textiles','dyed_cloth','silk','cotton','hemp_rope','beer','wine','spirits','cider','mead',
 'rice_wine','paper','dressed_marble','lumber','pitch','oil','sugar','iron','steel','copper','tin','bronze','silver','gold','bullion','pearls',
 'shells','coral','ivory','incense','furs','purple_dye','dyes','salt']);

/**
 * How many more (or fewer) of each trade's quarters a town has for what its market
 * credits it with making (`goods`, its market's own goods ids, recipe.settlement.goods):
 * a tanyard only where hides, furs or dyes come to market, and one more for each
 * further such good; a smithy more for each metal worked there; shambles only where
 * cattle, dairy or horses are sold (one more where two of them are); a guild hall more
 * for every three crafted goods.
 * Without goods (a city on blank ground) every trade is as the town's size gives it.
 * {tannery, smithy, shambles, guild}: blocks to add, or -Infinity for none at all.
 */
export function goodsTrades(goods){
 const out={tannery:0,smithy:0,shambles:0,guild:0};
 if(!Array.isArray(goods)||!goods.length)return out;
 const has=new Set(goods.map(String));
 for(const trade of ['tannery','smithy','shambles']){
  const made=TRADE_GOODS[trade].filter(good=>has.has(good)).length;
  out[trade]=trade==='smithy'?Math.min(2,made):!made?-Infinity:Math.min(trade==='shambles'?1:2,made-1);
 }
 out.guild=Math.min(2,Math.floor([...has].filter(good=>GUILD_GOODS.has(good)).length/3));
 return out;
}

/* A whole town's trades, from its own plan: `flow` the river's direction downstream,
   `goods` what its market credits it with (goodsTrades). */
function townTrades(blocks,{population,median,flow,goods}){
 const more=goodsTrades(goods),count=(trade,n)=>Math.max(0,n+more[trade]);
 const free=b=>TRADE_FROM.has(b.ward)&&b.area>=median*.5;
 const byId=(p,q)=>p.id-q.id;
 const take=(list,n,trade,apart=0)=>{
  const chosen=[];
  for(const b of list){
   if(chosen.length>=n)break;
   if(!free(b)||chosen.some(c=>dist(c.centroid,b.centroid)<apart))continue;
   b.ward=trade;chosen.push(b);
  }
 };
 const far=Math.max(...blocks.map(b=>b.dCore))||1;
 // The guild halls round the market, the nearest blocks to it.
 take([...blocks].sort((p,q)=>p.dCore-q.dCore||byId(p,q)),count('guild',population<8000?1:population<30000?2:3),'guild');
 // Tanners and dyers on the river's bank below the town, where their water ran away
 // from it: the bank blocks furthest downstream.
 // The blocks by the water: within 70 m of it, or of the nearest block to it where the
 // town stands back from its shore (a world town's sea a street or two off).
 const wet=Math.max(70,Math.min(...blocks.map(b=>b.dWater??Infinity))+60);
 if(flow){
  const along=b=>b.centroid[0]*flow[0]+b.centroid[1]*flow[1];
  take(blocks.filter(b=>b.dWater<=wet&&b.dCore>=.3).sort((p,q)=>along(q)-along(p)||byId(p,q)),count('tannery',population<5000?1:2),'tannery');
 }else if(Array.isArray(goods)&&goods.length&&more.tannery>-Infinity){
  // A shore town whose market sells hides or dyes (a coast's purple dyers) works them at
  // the water's edge furthest from its market, where the stink went out with the tide.
  take(blocks.filter(b=>b.dWater<=wet&&b.dCore>=.3).sort((p,q)=>q.dCore-p.dCore||byId(p,q)),count('tannery',population<5000?1:2),'tannery');
 }
 // Smiths and wheelwrights where the roads come in: the outermost blocks on a through
 // street, a main street's first, apart from one another.
 const through=blocks.filter(b=>free(b)&&b.access>=CLASS.TOWN);
 // On two banks the farthest block can be on a quiet lane. Follow each
 // through road as far as there are still plots available for a forge.
 const roadEnd=Math.max(0,...through.map(b=>b.dCore));
 const outer=through.filter(b=>b.dCore>=.6*far);
 const edge=outer.length?outer:through.filter(b=>b.dCore>=.6*roadEnd);
 const spread=Math.max(...blocks.map(b=>dist(b.centroid,[0,0])))*.35;
 take(edge.sort((p,q)=>(q.access>=CLASS.MAIN)-(p.access>=CLASS.MAIN)||q.dCore-p.dCore||byId(p,q)),count('smithy',population<5000?2:population<20000?3:4),'smithy',spread);
 // The butchers' shambles off a through street, halfway out: kept away from the market
 // square for its blood and its smell.
 if(population>=3000){
  const mid=b=>Math.abs(b.dCore/far-.45);
  take(blocks.filter(b=>b.access>=CLASS.TOWN&&b.dCore>=.3*far&&b.dCore<=.65*far).sort((p,q)=>mid(p)-mid(q)||byId(p,q)),count('shambles',population<20000?1:2),'shambles',spread);
 }
}

/* A village or a small town whose market deals in metals (a mining camp's silver and
   lead) has its smithies, `count` of them, on the blocks furthest out along the road in:
   only a town of 1,500 had any, so a mining village of 600 had no forge at all. */
function metalSmithies(blocks,count){
 if(!(count>0))return;
 const free=blocks.filter(b=>(b.ward==='residential'||b.ward==='toft')&&b.area>=150);
 free.sort((p,q)=>(q.access>=CLASS.TOWN)-(p.access>=CLASS.TOWN)||q.dCore-p.dCore||p.id-q.id);
 const chosen=[],apart=Math.max(...blocks.map(b=>dist(b.centroid,[0,0])))*.35;
 for(const b of free){
  if(chosen.length>=count)break;
  if(chosen.some(c=>dist(c.centroid,b.centroid)<apart))continue;
  b.ward='smithy';chosen.push(b);
 }
}

/* A village's own houses: cottages, each detached in a garden plot about 14 m wide and
   32 m deep, set back from the lane on a loose line, not a town's row of houses wall to
   wall. Its farmhouses' crofts are cut as strips from the street to the back lane. */
const VILLAGE_WARDS={
 residential:{lot:440,  sigma:.35, coverage:.18, setback:4,  strategy:'comb', forms:['rect','rect','L'],  align:true,  jitter:2.2, depth:32, detached:true},
};

/**
 * Apply the author's plan controls to the ward table; a village's (`village`) has its
 * cottages in place of a town's houses.
 * Returns a fresh table so two settlements in one session cannot affect each other.
 */
export function tunedWards(plan={},{village=false}={}){
 const lot=Math.max(.25,Math.min(4,plan.lotScale??1));
 const cover=Math.max(.3,Math.min(1.8,plan.coverage??1));
 const rough=Math.max(0,Math.min(3,plan.irregularity??1));
 const out={};
 for(const [name,own] of Object.entries(WARDS)){
  const ward=village&&VILLAGE_WARDS[name]||own;
  out[name]={...ward,
   ...(!village&&['townhouse','residential','craft','slum','docks','smithy'].includes(name)
    ?{streetTarget:(ward.block||CORE_COVERAGE['old-town'])*cover}:{}),
   lot:ward.lot*lot,
   coverage:Math.min(.92,ward.coverage*cover),
   sigma:Math.min(1.2,ward.sigma*(.5+rough*.5)),
   jitter:(ward.jitter||0)*rough,
  };
 }
 return out;
}

/** Split an edge at a point, appending a node and an edge. Existing indices stay valid. */
function splitEdge(graph,e,point){
 const b=graph.eb[e];
 const v=graph.addNode(point[0],point[1]);
 graph.eb[e]=v;
 graph.addEdge(v,b,graph.emeta[e]);
 graph.eclass[graph.edgeCount-1]=graph.eclass[e];
 graph.ewidth[graph.edgeCount-1]=graph.ewidth[e];
 graph.csr=null;
 return v;
}

/**
 * Pick a chord across a face, perpendicular to its long axis.
 * The chord runs between two consecutive crossings of the face boundary with the
 * inside of the face between them, so it cannot cross any other edge and planarity is
 * preserved without re-planarising the whole graph. On a concave face the cut line
 * leaves and re-enters the face; joining its first crossing to its last would run
 * outside the face and across other streets, and the blocks either side would overlap.
 */
function chooseChord(graph,face,rng,{offset=0,skew=0}={}){
 const ring=face.ring;
 if(ring.length<4)return null;
 const box=orientedBox(ring),c=centroid(ring);
 // A cut may land off the middle (`offset`, up to that share of the block's length
 // either side) and off square (`skew`, up to 14 degrees at 1), so a block is not halved
 // into two of a size again and again: an old quarter's lanes ran where its owners'
 // boundaries did, and even a planned quarter's blocks were let in lots of every size.
 const turn=skew?(rng()-.5)*.5*skew:0;
 const axis=box.axis,cut=turn?[-(axis[1]*Det.cos(turn)+axis[0]*Det.sin(turn)),axis[0]*Det.cos(turn)-axis[1]*Det.sin(turn)]:[-axis[1],axis[0]];
 const far=Math.max(box.long,box.short)*2;
 // Retry across offsets. A single attempt often lands both hits within a few metres
 // of a corner, and rejecting those outright leaves long blocks undivided.
 for(let attempt=0;attempt<7;attempt++){
  const spread=attempt===0?(offset?(rng()-.5)*2*offset*box.long:0):(rng()-.5)*box.long*.5;
  const origin=[c[0]+axis[0]*spread,c[1]+axis[1]*spread];
  const p0=[origin[0]-cut[0]*far,origin[1]-cut[1]*far],p1=[origin[0]+cut[0]*far,origin[1]+cut[1]*far];
  const hits=[];
  for(let i=0;i<face.half.length;i++){
   const a=ring[i],b=ring[(i+1)%ring.length];
   const hit=segmentIntersect(p0,p1,a,b);
   if(hit.kind!=='point')continue;
   // Keep the cut clear of existing corners: a cut that lands on one makes a sliver.
   // An absolute margin is the meaningful test, not a fraction of a varying edge.
   const edgeLength=dist(a,b);
   const clear=hit.u*edgeLength>=3.5&&(1-hit.u)*edgeLength>=3.5;
   hits.push({half:face.half[i],edge:face.half[i]>>>1,point:hit.point,t:hit.t,clear});
  }
  hits.sort((p,q)=>p.t-q.t);
  // A cut through a corner meets both of its edges at one point; count it once.
  const crossings=hits.filter((h,i)=>!i||h.t-hits[i-1].t>1e-9);
  // The stretch through the face's centre, or failing that the longest one inside.
  let span=null;
  for(let i=0;i+1<crossings.length;i++){
   const a=crossings[i],b=crossings[i+1];
   if(!pointInRing(lerp(a.point,b.point,.5),ring))continue;
   const next={a,b,central:a.t<=.5&&b.t>=.5,length:b.t-a.t};
   if(!span||next.central&&!span.central||next.central===span.central&&next.length>span.length)span=next;
  }
  if(!span||!span.a.clear||!span.b.clear)continue;
  const first=span.a,last=span.b;
  if(first.edge===last.edge)continue;
  if(dist(first.point,last.point)<11)continue;
  return {a:first,b:last};
 }
 return null;
}

/**
 * Insert lanes until no block is larger than its target, in rounds.
 * Rounds rather than one-at-a-time: face extraction is O(E) and a handful of rounds
 * is far cheaper than re-extracting after every single cut.
 */
export function densifyBlocks(graph,targetArea,rng,rounds=9,{skip=null,cut={}}={}){
 for(let round=0;round<rounds;round++){
  const {faces,diagnostics}=extractFaces(graph);
  if(diagnostics.length)return {faces,diagnostics};
  // Water enclosed by the plan (a river between two bridges) is never cut into lanes.
  const oversize=faces.filter(f=>area(f.ring)>targetArea*1.9&&!(skip&&skip(f)));
  if(!oversize.length)return {faces,diagnostics};
  oversize.sort((p,q)=>area(q.ring)-area(p.ring));
  const touched=new Set();
  let cuts=0;
  for(const face of oversize){
   const chord=chooseChord(graph,face,rng,cut);
   if(!chord)continue;
   if(touched.has(chord.a.edge)||touched.has(chord.b.edge))continue;
   touched.add(chord.a.edge);touched.add(chord.b.edge);
   const va=splitEdge(graph,chord.a.edge,chord.a.point);
   const vb=splitEdge(graph,chord.b.edge,chord.b.point);
   graph.addEdge(va,vb,{cls:CLASS.ALLEY,width:4,role:'lane'});
   cuts++;
  }
  if(!cuts)break;
 }
 const final=extractFaces(graph);
 return {faces:final.faces,diagnostics:final.diagnostics};
}

/**
 * Turn faces into blocks: inset by each bounding street's half-width plus a verge,
 * and remember which street each surviving edge came from. That tag is what carries
 * frontage through every later subdivision.
 */
export function buildBlocks(graph,faces,options={}){
 const verge=options.verge??1.5,minArea=options.minArea??45;
 const blocks=[],dropped=[];
 for(const face of faces){
  if(face.bridges&&face.bridges.length){dropped.push('self-touching face');continue;}
  if(options.skip&&options.skip(face)){dropped.push('water');continue;}
  const ring=face.ring;
  const distances=ring.map((_,i)=>{
   const e=face.half[i]>>>1;
   return graph.ewidth[e]/2+verge;
  });
  const offset=insetVariable(ring,distances,minArea);
  if(!offset){dropped.push('collapsed');continue;}
  // re-tag frontage: each inset edge fronts the street it was offset from, which is not
  // the edge at the same position once a short edge has collapsed or the ring untangled
  const inset=offset.ring;
  const streets=offset.source.map(k=>{
   const e=face.half[k]>>>1;
   return {edge:e,cls:graph.eclass[e],width:graph.ewidth[e],role:graph.emeta[e]?.role||''};
  });
  const c=centroid(inset);
  blocks.push({
   id:qid(c[0],c[1]),ring:inset,streets,centroid:c,area:area(inset),
   box:orientedBox(inset),face,ward:'residential',
  });
 }
 return {blocks,dropped};
}

/** Towns up to this size are market towns: their high streets are lined with burgage plots. */
export const BURGAGE_TOWN_MAX=8000;
const BURGAGE_MIN_DEPTH_M=40;
/* The streets a town's high streets are: its main streets (a harbour's is the street
   behind its quay) and the spokes that carry its roads in to the market (a ring plan
   has no main street of its own). */
const HIGH_STREETS=new Set(['main','spoke','approach','bridge-street']);
/* The high street a block fronts, as {front: the index of its longest edge on it, depth:
   how far the block runs back from it}, or null when it fronts none, or two (a corner
   block between two high streets is built round both, not cut in strips from one with
   the other left blank). */
function burgageFront(block){
 const ring=block.ring,n=ring.length;
 const high=k=>{const street=block.streets[k];return !!street&&street.cls>=CLASS.TOWN&&(HIGH_STREETS.has(street.role)||street.cls>=CLASS.MAIN&&street.role!=='quay');};
 let best=null,runs=0;
 for(let k=0;k<n;k++){
  if(!high(k))continue;
  // One street's run along the block may be several edges of it.
  if(!high((k+n-1)%n))runs++;
  const a=ring[k],length=dist(a,ring[(k+1)%n]);
  if(!best||length>best.length)best={front:k,length};
 }
 if(runs!==1||best.length<30)return null;
 const a=ring[best.front],u=unit(sub(ring[(best.front+1)%n],a)),v=[-u[1],u[0]];
 let depth=0;
 for(const p of ring)depth=Math.max(depth,Math.abs(dot(sub(p,a),v)));
 return {front:best.front,depth};
}

/* The longest edge of a block on a ring town's market place (its ring street), at least
   12 m of it, or -1. */
function marketRingFront(block){
 let best=-1,length=12;
 block.ring.forEach((p,k)=>{
  const l=dist(p,block.ring[(k+1)%block.ring.length]);
  if(block.streets[k]?.role==='market-ring'&&l>=length){best=k;length=l;}
 });
 return best;
}

/**
 * Assign wards. Priority with quotas, then a majority smoothing pass so districts are
 * contiguous rather than salt-and-pepper.
 */
export function assignWards(blocks,context={}){
 if(!blocks.length)return blocks;
 const {population=400,anchors=[],water=[],walls=null,village=population<=1000,hamlet=false}=context;
 const areas=blocks.map(b=>b.area).sort((a,b)=>a-b);
 const median=areas[Math.floor(areas.length/2)]||1;
 const centre=anchors.find(a=>a.kind==='market'||a.kind==='green')?.pt||[0,0];
 const centres=anchors.filter(a=>a.label&&a.kind==='market');
 const far=Math.max(...blocks.map(b=>dist(b.centroid,centre)))||1;

 for(const b of blocks){
  b.dCore=(centres.length?Math.min(...centres.map(a=>dist(b.centroid,a.pt))):dist(b.centroid,centre))/far;
  if(centres.length)b.district=centres.reduce((a,c)=>dist(b.centroid,a.pt)<=dist(b.centroid,c.pt)?a:c).label;
  b.access=Math.max(...b.streets.map(s=>s.cls),1);
  b.dWater=water.length?Math.min(...water.map(w=>dist(b.centroid,w))):Infinity;
  b.ward='residential';
 }
 const byCore=[...blocks].sort((p,q)=>p.dCore-q.dCore||p.id-q.id);

 // open ground at the centre: a market for a town, a green for a village
 // A hamlet has none: it is its farmsteads, each in its close.
 const openCount=hamlet?0:Math.max(1,Math.round(1+population/15000));
 let opened=0;
 for(const anchor of centres){
  const nearest=byCore.filter(b=>b.ward==='residential'&&b.area>=120).sort((a,b)=>dist(a.centroid,anchor.pt)-dist(b.centroid,anchor.pt)||a.id-b.id)[0];
  if(nearest){nearest.ward='market';opened++;}
 }
 // A village's green is a block of a fair size by its middle, not a sliver at a
 // junction: a small one in the middle left the big block beside it a churchyard.
 // So is a market town's market place: a coastal town of 3,500 had its market on a
 // 20 m square at a junction.
 // A ring town's is the open middle inside its own ring street (cartovox-settlement-plan.js).
 const onRing=b=>{
  let ring=0,all=0;
  b.ring.forEach((p,k)=>{const l=dist(p,b.ring[(k+1)%b.ring.length]);all+=l;if(b.streets[k]?.role==='market-ring')ring+=l;});
  return all>0&&ring>=all*.6;
 };
 const ringMarket=village?null:byCore.find(b=>b.ward==='residential'&&onRing(b));
 if(ringMarket&&opened<openCount){ringMarket.ward='market';opened++;}
 const floor=village?median*.8:population<=BURGAGE_TOWN_MAX&&context.burgage!==false?Math.min(median*.8,1200+.4*population):120;
 for(const b of byCore){
  if(opened>=openCount)break;
  if(b.area<floor)continue;
  b.ward=village?'green':'market';opened++;
 }
 if(!opened&&openCount)for(const b of byCore)if(b.area>=120){b.ward=village?'green':'market';opened++;break;}
 // The principal church by the market; a large town's parish churches out among its
 // quarters, spread apart. Before, a capital's three temple blocks were the three blocks
 // next to the market, and its core was half churchyards.
 // `templeMax` caps them (a city asked for few temples keeps its principal church alone).
 const templeTarget=context.temple===false?0:Math.min(Number.isFinite(context.templeMax)?Math.max(0,context.templeMax):Infinity,Math.max(1,Math.round(1+population/8000)));
 const temples=[];
 for(const b of byCore){
  if(!templeTarget)break;
  if(b.ward!=='residential'||b.area<median*.7)continue;
  b.ward='temple';b.principal=true;temples.push(b);break;
 }
 while(temples.length&&temples.length<templeTarget){
  let best=null,bestGap=0;
  for(const b of byCore){
   if(b.ward!=='residential'||b.dCore<.3||b.dCore>.85||b.area<median*.6||b.area>median*1.6)continue;
   const gap=Math.min(...temples.map(t=>dist(t.centroid,b.centroid)));
   if(gap>bestGap){bestGap=gap;best=b;}
  }
  if(!best)break;
  best.ward='temple';temples.push(best);
 }
 if(!village){
  const manor=[...blocks].filter(b=>b.ward==='residential').sort((p,q)=>q.area-p.area||p.id-q.id)[0];
  if(manor)manor.ward='manor';
 }
 for(const b of blocks){
  if(b.ward!=='residential')continue;
  // Warehouses and wharves front the quay itself, not every block within sight of water.
  // A village's quay is its landing, with cottages along it, not a row of warehouses.
  if(b.streets.some(s=>s.role==='quay')){if(!village)b.ward='docks';continue;}
  // A village is cottages round its green and farmhouses in their crofts, the long back
  // plots running out to the fields, at its edge: no terraced rows of craftsmen, no
  // gentry's quarter. (Crofts only at the edge: a village of crofts throughout spread to
  // twice its ground, and its planner laid a town's worth of lanes across it.)
  if(village){if(hamlet||b.dCore>.7&&b.area>median*.8)b.ward='toft';continue;}
  // A market town's high street is lined with burgage plots: the blocks on its main
  // street deep enough to run a plot back to the lane behind. Built round every street
  // like a city's blocks, a town of three thousand was a grid of courtyard blocks.
  // (A city's districts, which the city builder fills, are not market towns: burgage:false.)
  // A block on a ring town's market place is built round, so it has houses fronting the
  // market too: cut in strips from a spoke, it turned its plots' ends to the market.
  const onMarket=marketRingFront(b)>=0;
  const high=!onMarket&&context.burgage!==false&&population<=BURGAGE_TOWN_MAX&&b.dCore<.85?burgageFront(b):null;
  if(high&&high.depth>=BURGAGE_MIN_DEPTH_M){b.ward='townhouse';b.burgage={front:high.front};continue;}
  if(b.access>=CLASS.TOWN&&b.dCore<.45){b.ward='craft';continue;}
  if(b.dCore<.35&&b.area>median*1.6){b.ward='gentry';continue;}
  if(b.dCore<.55&&b.area<median*.9){b.ward='townhouse';continue;}
 }
 // Poor quarters are capped because unlimited unaligned building is the confetti look
 // the rewrite exists to remove. The author can raise the cap, but not past half a town.
 //
 // They are grown as one contiguous district from the worst block outward, not sprinkled.
 // Scattered singles read as noise and, worse, the majority filter below erases them, so
 // an explicit author request would quietly produce nothing.
 const neighbours=blockNeighbours(blocks);
 const asked=context.slumShare!==undefined;
 const share=Math.max(0,Math.min(.5,context.slumShare??(village?0:.18)));
 const slumCap=Math.floor(blocks.length*share);
 if(slumCap>0){
  const score=b=>b.dCore*2+(median/Math.max(1,b.area))*.6-b.access*.25;
  // The edge of the town, reached by its back streets rather than a main one; with big
  // blocks built round, the outer blocks front local streets more often than alleys.
  const eligible=blocks.filter(b=>b.ward==='residential'&&(asked||b.dCore>.72&&b.access<=CLASS.LOCAL||b.area<median*.4));
  const ranked=[...eligible].sort((p,q)=>score(q)-score(p)||p.id-q.id);
  const claimed=new Set();
  while(claimed.size<slumCap&&ranked.length){
   const seed=ranked.find(b=>!claimed.has(b));
   if(!seed)break;
   const frontier=[seed];
   while(frontier.length&&claimed.size<slumCap){
    frontier.sort((p,q)=>score(q)-score(p)||p.id-q.id);
    const b=frontier.shift();
    if(claimed.has(b)||b.ward!=='residential')continue;
    claimed.add(b);b.ward='slum';
    for(const other of neighbours.get(b)||[])if(!claimed.has(other)&&other.ward==='residential')frontier.push(other);
   }
   if(!frontier.length&&claimed.size<slumCap){
    const next=ranked.find(b=>!claimed.has(b)&&b.ward==='residential');
    if(!next)break;
   }
  }
 }
 // The trades in their quarters, once the town's own quarters are laid. The city
 // builder's districts are given theirs city-wide instead (tradeQuarters).
 if(!village&&context.trades!==false&&population>=1500)townTrades(blocks,{population,median,flow:context.flow||null,goods:context.goods});
 else if(context.trades!==false)metalSmithies(blocks,goodsTrades(context.goods).smithy);
 smoothWards(blocks,neighbours);
 if(!village&&context.burgage!==false&&population<=BURGAGE_TOWN_MAX)marketStreet(blocks);
 // Author districts are applied last and are never smoothed away: drawing a boundary
 // and naming it is an explicit decision, not a suggestion the generator may overrule.
 for(const district of context.districts||[]){
  if(!WARDS[district.ward]||!Array.isArray(district.ring)||district.ring.length<3)continue;
  // A block the author drew over is theirs: its middle inside the quarter, or half of it.
  for(const b of blocks)if(pointInRing(b.centroid,district.ring)||coveredShare(b.ring,district.ring)>=.5)b.ward=district.ward;
 }
 return blocks;
}

/* A market town's market place is its high street widened: the market block, where it
   fronts one high street and runs deep enough, is cut along that street, its front a
   long market place beside the street and its back a row of burgage plots whose houses
   front the market. Left whole, the market was a block-sized square island with streets
   all round it and the houses across them, the leftover shape of whatever block stood
   in the middle. Adds the back block to `blocks`. */
const MARKET_DEPTH_M=[20,34];
const MARKET_GROUND=new Set(['townhouse','residential','craft']);
function marketStreet(blocks){
 const square=blocks.find(b=>b.ward==='market');
 if(!square)return;
 // A ring town's market place is already its open middle, its ring street's houses
 // fronting it (cartovox-settlement-plan.js).
 if(square.streets.some(s=>s.role==='market-ring'))return;
 // The market block itself where it runs deep enough from its high street, else the
 // nearest block to the middle on a high street that does: the old square is then built.
 const deep=b=>{if(!convexRing(b.ring))return null;const high=burgageFront(b);return high&&high.depth>=48?high:null;};
 let market=square,high=deep(square);
 if(!high){
  for(const b of [...blocks].sort((p,q)=>p.dCore-q.dCore||p.id-q.id)){
   if(b.dCore>.5)break;
   if(!MARKET_GROUND.has(b.ward))continue;
   high=deep(b);
   if(high){market=b;break;}
  }
  if(!high)return;
  square.ward='townhouse';delete square.burgage;
  market.ward='market';delete market.burgage;
 }
 const ring=market.ring,n=ring.length,a=ring[high.front],u=unit(sub(ring[(high.front+1)%n],a));
 let v=[-u[1],u[0]];
 if(dot(sub(market.centroid,a),v)<0)v=[-v[0],-v[1]];
 const cut=Math.max(MARKET_DEPTH_M[0],Math.min(MARKET_DEPTH_M[1],high.depth*.4));
 const [back,front]=clipByLine(ring,{p:[a[0]+v[0]*cut,a[1]+v[1]*cut],n:v});
 // Keep the whole square when a market strip would leave too little room
 // for stalls and the market house, even though the rear plots would fit.
 if(!back||!front||area(back)<900||area(front)<1400)return;
 // Each piece's edges front the streets the block's did; the cut fronts the market.
 const onMarket={edge:-1-market.id,cls:CLASS.MAIN,width:0,role:'market'};
 const streetsOf=piece=>piece.map((p,i)=>{
  const q=piece[(i+1)%piece.length];
  for(let k=0;k<n;k++){const r=ring[k],t=ring[(k+1)%n];if(distToSeg(p,r,t)<.05&&distToSeg(q,r,t)<.05)return market.streets[k];}
  return onMarket;
 });
 const c=centroid(back);
 const row={...market,id:qid(c[0],c[1]),ring:back,streets:streetsOf(back),centroid:c,area:area(back),box:orientedBox(back),ward:'townhouse',principal:false};
 const across=back.findIndex((p,i)=>row.streets[i]===onMarket);
 if(across>=0)row.burgage={front:across};
 Object.assign(market,{ring:front,streets:streetsOf(front),centroid:centroid(front),area:area(front),box:orientedBox(front)});
 blocks.push(row);
}
const distToSeg=(p,a,b)=>{const d=sub(b,a),l=dot(d,d)||1e-12,t=Math.max(0,Math.min(1,dot(sub(p,a),d)/l));return dist(p,[a[0]+d[0]*t,a[1]+d[1]*t]);};
function convexRing(ring){
 let sign=0;
 for(let i=0;i<ring.length;i++){
  const a=ring[i],b=ring[(i+1)%ring.length],c=ring[(i+2)%ring.length],z=(b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]);
  if(Math.abs(z)<1e-9)continue;
  if(sign&&Math.sign(z)!==sign)return false;
  sign=Math.sign(z);
 }
 return true;
}

/* Share of a ring's interior inside another ring, on a coarse sample grid. */
function coveredShare(ring,cover){
 const box=bbox(ring);let inside=0,hit=0;
 for(let i=0;i<7;i++)for(let j=0;j<7;j++){const p=[box.x0+(i+.5)/7*box.w,box.y0+(j+.5)/7*box.h];if(!pointInRing(p,ring))continue;inside++;if(pointInRing(p,cover))hit++;}
 return inside?hit/inside:0;
}

/** Neighbour lookup over a coarse grid of block centroids. */
function blockNeighbours(blocks){
 const grid=new Map(),map=new Map();
 for(const b of blocks){
  const key=Math.round(b.centroid[0]/60)+','+Math.round(b.centroid[1]/60);
  if(grid.has(key))grid.get(key).push(b);else grid.set(key,[b]);
 }
 for(const b of blocks){
  const out=[];
  const ix=Math.round(b.centroid[0]/60),iy=Math.round(b.centroid[1]/60);
  for(let dx=-1;dx<=1;dx++)for(let dy=-1;dy<=1;dy++)for(const o of grid.get((ix+dx)+','+(iy+dy))||[])if(o!==b)out.push(o);
  map.set(b,out);
 }
 return map;
}

/** Two majority passes over block neighbours, keeping the singleton wards fixed. */
function smoothWards(blocks,neighbours){
 // Poor quarters are deliberate once grown as a district, so smoothing leaves them be.
 const fixed=new Set(['market','green','garden','manor','temple','docks','slum',...TRADES]);
 const near=b=>neighbours.get(b)||[];
 for(let pass=0;pass<2;pass++){
  const next=new Map();
  for(const b of blocks){
   if(fixed.has(b.ward)||b.burgage)continue;
   const tally=new Map();
   for(const o of near(b))tally.set(o.ward,(tally.get(o.ward)||0)+1);
   let best=null,count=0;
   for(const [ward,n] of tally)if(n>count||(n===count&&best&&ward<best)){best=ward;count=n;}
   if(best&&!fixed.has(best)&&count>=3&&best!==b.ward)next.set(b,best);
  }
  for(const [b,ward] of next)b.ward=ward;
 }
}
