/* SPDX-License-Identifier: MIT
 * CartoVox settlement plan seeds: the structural grammar of a settlement.
 *
 * This is what makes two settlements genuinely different rather than differently
 * jittered. The old engine had six "shapes" that changed parameters of one radial
 * blob, so every map had the same silhouette and the same character. An archetype
 * here changes the topology of the street network, which changes the blocks, which
 * changes the lots, the buildings and the outline.
 *
 * Each archetype returns polylines and typed anchors. Everything downstream is shared.
 * Every network must contain loops: a tree of streets encloses nothing, and a
 * settlement with no enclosed blocks has nowhere to put a building.
 */
import {pick, gauss} from './cartovox-settlement-rng.js';
import {dist, unit, sub, add, scale as vscale} from './cartovox-settlement-geom.js';
import {approachPath} from './cartovox-city-terrain.js';
import {roadWidth} from './cartovox-settlement-transport.js';
import * as Det from './cartovox-settlement-math.js';

export const ARCHETYPES=['grid','linear','green','crossroads','radial','organic','harbour','hilltop','twin','boroughs'];

const TAU=Math.PI*2;
const rot=(p,a)=>[p[0]*Det.cos(a)-p[1]*Det.sin(a),p[0]*Det.sin(a)+p[1]*Det.cos(a)];

/** A gently wandering polyline from a to b. Streets are surveyed by feet, not rulers.
    `eased` (the city builder's districts) bends the line rather than kinking it. */
function wander(a,b,rng,segments,amplitude,eased=false){
 const d=sub(b,a),n=[-unit(d)[1],unit(d)[0]];
 // One random offset a vertex. Eased into its neighbours, the street bends rather than
 // zigzags: offsets drawn alone put a V-shaped kink in a long main street every block.
 const raw=[0];
 for(let i=1;i<segments;i++)raw.push(rng()*2-1);
 raw.push(0);
 let bows=raw;
 if(eased)for(let pass=0;pass<6;pass++)bows=bows.map((v,i)=>i===0||i===bows.length-1?0:(bows[i-1]+2*v+bows[i+1])/4);
 // The eased street keeps most of the reach of the widest raw offset.
 const reach=Math.max(...raw.map(Math.abs)),kept=Math.max(...bows.map(Math.abs));
 const gain=kept>1e-9?Math.min(2,reach/kept):0;
 const out=[a];
 for(let i=1;i<segments;i++){
  const t=i/segments,bow=Det.sin(t*Math.PI)*amplitude*bows[i]*gain;
  out.push([a[0]+d[0]*t+n[0]*bow,a[1]+d[1]*t+n[1]*bow]);
 }
 out.push(b);
 return out;
}

/** An irregular closed ring: the village green, a precinct wall, a ring road. */
function ringPath(radius,rng,count,wobble,jitter=1){
 const pts=[];
 const phase=rng()*TAU;
 for(let i=0;i<count;i++){
  const a=i/count*TAU;
  const r=radius*(1+wobble*(Det.sin(a*3+phase)*.6+(rng()-.5)*jitter));
  pts.push([Det.cos(a)*r,Det.sin(a)*r]);
 }
 pts.push(pts[0]);
 return pts;
}

/**
 * Choose the archetype from evidence the recipe already carries, so a settlement on a
 * river reads as a river settlement. Only fall back to a seeded choice when the world
 * says nothing useful.
 */
export function chooseArchetype(recipe,rng){
 if(recipe.layout&&ARCHETYPES.includes(recipe.layout))return recipe.layout;
 const b=recipe.settlement||{},evidence=recipe.worldContext?.evidence||{};
 const water=recipe.waterSystem?.surface,relief=Number(evidence.regional_relief_m)||0;
 const bearings=(Array.isArray(b.roadBearings)?b.roadBearings:[]).map(r=>typeof r==='number'?r:r?.bearing_deg).filter(Number.isFinite);
 // An island town that is no port is planned as the roads into it ask, as a town inland.
 if(b.port||water==='coast'&&recipe.waterSystem?.shoreForm!=='island')return 'harbour';
 if(relief>220)return 'hilltop';
 if(b.population>=12000)return 'boroughs';
 if(bearings.length>=4)return 'radial';
 // Three roads meet at a junction. Two roads meeting at an angle make a crossroads too;
 // opposed ones are one road through the town, a street. `delta` is the angle between
 // the two bearings, 0 to 180 degrees.
 if(bearings.length===3)return 'crossroads';
 if(bearings.length===2){
  const delta=Math.abs(((bearings[0]-bearings[1])%360+540)%360-180);
  return delta>145?'linear':'crossroads';
 }
 if(b.population<=400)return pick(rng,['linear','green','organic']);
 // Keep the other four seed bands stable. Favour a crossing on a river,
 // and an unplanned weave of lanes on open ground.
 return pick(rng,['green','crossroads','organic','radial',water==='river'?'crossroads':'organic']);
}

/**
 * Build the primary street skeleton for an archetype.
 * `radius` is the intended built radius; the real outline emerges from the blocks.
 */
/* A ring plan's spoke directions (radians in the plan's own frame, before its `axis`
   turns it) with its roads in on spokes of their own: each road's line is a main spoke,
   and the rest of the `count` spokes fill the widest gaps between them, every other one
   a main spoke. Null with fewer than two roads (compass bearings) or more roads than
   spokes. [{a, main}] in turn order. */
function spokeAngles(roads,axis,count){
 const lines=[];
 for(const entry of roads||[]){
  const bearing=typeof entry==='number'?entry:Number(entry?.bearing_deg);
  if(!Number.isFinite(bearing)||typeof entry==='object'&&(entry?.kind==='sea'||entry?.route_type==='railway'))continue;
  const a=((((bearing-90)*Math.PI/180-axis)%TAU)+TAU)%TAU;
  if(!lines.some(b=>Math.abs(((a-b)%TAU+TAU+Math.PI)%TAU-Math.PI)<.2))lines.push(a);
 }
 if(lines.length<2||lines.length>count)return null;
 const out=lines.map(a=>({a,main:true}));
 while(out.length<count){
  out.sort((p,q)=>p.a-q.a);
  let gap=-1,at=0;
  for(let k=0;k<out.length;k++){const next=k+1<out.length?out[k+1].a:out[0].a+TAU,g=next-out[k].a;if(g>gap){gap=g;at=k;}}
  // A spoke between two main ones is a lesser street; one beside a lesser one, main.
  const next=at+1<out.length?out[at+1]:out[0];
  out.push({a:(out[at].a+gap/2)%TAU,main:!(out[at].main&&next.main)});
 }
 return out.sort((p,q)=>p.a-q.a);
}

export function planSeed(archetype,radius,rng,context={}){
 const lines=[],anchors=[];
 const axis=context.axis??rng()*TAU;
 const block=context.block??46;
 // `stretch` draws the plan out along its axis and in across it ([along, across]): a
 // town beside a river or a shore grows along the bank, not out into the fields.
 const [sx,sy]=context.stretch||[1,1];
 const place=p=>rot([p[0]*sx,p[1]*sy],axis);
 const add2=(pts,cls,width,role)=>lines.push({pts:pts.map(place),cls,width,role});

 const main=Math.max(6,Math.round(radius*2/block));

 if(archetype==='grid'){
  // Two surveyed axes divide the town into rectangular blocks. Both outside
  // streets close the last blocks, including the plots at the four corners.
  const halfX=radius*.95,halfY=radius*.74;
  const columns=Math.max(2,Math.round(halfX/(block*1.2)));
  const rows=Math.max(2,Math.round(halfY/block));
  for(let i=-columns;i<=columns;i++){
   const x=i*halfX/columns;
   add2([[x,-halfY],[x,halfY]],i===0?5:3,i===0?9:5,i===0?'main':'lane');
  }
  for(let j=-rows;j<=rows;j++){
   const y=j*halfY/rows;
   add2([[-halfX,y],[halfX,y]],j===0?5:3,j===0?9:5,j===0?'main':'lane');
  }
  anchors.push({kind:'market',pt:place([halfX/columns/2,halfY/rows/2]),importance:1});
 }else if(archetype==='boroughs'){
  // Three centres that grew together. Their streets share one planar graph: the
  // connections and intersections are real streets, not overlapping town drawings.
  const centres=[[-radius*.38,-radius*.2],[radius*.38,-radius*.16],[0,radius*.43]];
  const names=['Old quarter','Chartered quarter','Garden quarter'];
  const R=radius*.55;
  centres.forEach(([cx,cy],k)=>{
   const local=p=>[p[0]+cx,p[1]+cy];
   if(k===1){
    const turn=.18+rng()*.22,step=Math.max(block*1.3,R/3.5);
    for(let t=-R;t<=R;t+=step){
     add2([local(rot([-R,t],turn)),local(rot([R,t],turn))],3,5,'borough-lane');
     add2([local(rot([t,-R],turn)),local(rot([t,R],turn))],3,5,'borough-lane');
    }
   }else{
    for(const fraction of [.4,.72,1])add2(ringPath(R*fraction,rng,10+k*2,k?.21:.1).map(local),3,5,'borough-loop');
    for(let i=0;i<5;i++){
     const a=(i+.3)/5*TAU;
     add2([local([0,0]),local([Det.cos(a)*R*1.15,Det.sin(a)*R*1.15])],i===0?4:3,i===0?7:5,'borough-lane');
    }
   }
   anchors.push({kind:'market',pt:place([cx,cy]),importance:k?.8:1,label:names[k]});
  });
  for(let i=0;i<3;i++)add2(wander(centres[i],centres[(i+1)%3],rng,5,radius*.035),5,9,'main');
 }else if(archetype==='linear'){
  // A street village: one through road with back lanes and cross connectors. The
  // ladder is what encloses blocks; a lone street would enclose nothing.
  //
  // Tiers grow with the settlement. Without that a large population only stretches the
  // street, and a town of thousands comes out as a thread of houses several kilometres
  // long rather than a place.
  const tiers=Math.max(1,Math.min(9,Math.round(Math.sqrt((context.lots??60)/90))));
  // A village's back lane stands a croft's length behind its street (context.depth),
  // so its farmhouses' tofts run long and narrow back to it; a town's a house plot's.
  const L=radius*Math.max(.55,1.9-tiers*.16),depth=(context.depth??block)*(.85+rng()*.4);
  // The spine bends once a block along its own length, eased like a district's main
  // street. Counted across the whole town's width and drawn raw, a short spine of a
  // large town kinked every dozen metres by up to a tenth of the town's radius.
  const spine=wander([-L/2,0],[L/2,0],rng,Math.max(6,Math.round(L/block)),radius*.09,true);
  add2(spine,5,9,'main');
  // Each back lane stands one block deep beyond the lane inside it, and the cross
  // streets join a lane to that same inner lane. Measured from the spine with a wobble
  // that grew with the tier, lanes five or more deep crossed their neighbours and the
  // inner lane was drawn again from fresh numbers, so a town of thousands folded into
  // slivers and slanted cross streets.
  for(const side of [-1,1]){
   let inner=spine,reach=spine.map(()=>0);
   for(let tier=1;tier<=tiers;tier++){
    reach=reach.map((r,i)=>r+depth*(1+.12*Det.sin(i+tier)));
    // On a valley side stagger successive terraces so the connecting
    // lanes climb obliquely. Reverse the climb at each turn.
    const offset=context.valley&&tier%2?side*depth*.68:0;
    const lane=spine.map(([x,y],i)=>[x*(.92-rng()*.04-tier*.03)+offset,y+side*reach[i]]);
    add2(lane,3,5,'back');
    // A village's cross lanes are fewer, a croft's run apart or more.
    const steps=Math.max(2,Math.round(spine.length/(context.depth?3:2)));
    for(let k=1;k<steps;k++){
     const i=Math.round(k*(spine.length-1)/steps);
     add2([inner[i],lane[i]],3,4.5,'cross');
    }
    // close the ladder at both tips, so the end blocks are enclosed rather than open
    add2([inner[0],lane[0]],3,4,'cross');
    add2([inner[inner.length-1],lane[lane.length-1]],3,4,'cross');
    inner=lane;
   }
  }
  anchors.push({kind:'green',pt:place([L*.08,0]),importance:.7},{kind:'church',pt:place([-L*.22,depth*.5]),importance:.8});
 }else if(archetype==='green'){
  // Houses face a commons. The green itself is a face that is never subdivided.
  const green=radius*(.3+rng()*.12);
  add2(ringPath(green,rng,7+Math.floor(rng()*3),.14),4,7,'green-ring');
  add2(ringPath(radius*.95,rng,11+Math.floor(rng()*4),.12),3,6,'outer-ring');
  const spokes=5+Math.floor(rng()*3);
  for(let i=0;i<spokes;i++){
   const a=i/spokes*TAU+rng()*.3;
   // Overshoot both rings. They wobble, so a spoke aimed at the nominal radius
   // often stops short, dangles, and is pruned away as a spur.
   add2([[Det.cos(a)*green*.55,Det.sin(a)*green*.55],[Det.cos(a)*radius*1.14,Det.sin(a)*radius*1.14]],3,5,'spoke');
  }
  anchors.push({kind:'green',pt:[0,0],importance:1},{kind:'church',pt:place([green*1.4,green*.3]),importance:.85});
 }else if(archetype==='crossroads'){
  const L=radius*1.95;
  add2(wander([-L/2,0],[L/2,0],rng,main,radius*.06),5,9,'main');
  add2(wander([0,-L/2],[0,L/2],rng,main,radius*.06),5,8,'main');
  add2(ringPath(radius*.55,rng,9,.13),4,6,'inner-ring');
  add2(ringPath(radius*.95,rng,13,.1),3,5,'outer-ring');
  const spokes=4+Math.floor(rng()*4);
  for(let i=0;i<spokes;i++){
   // Offset every spoke off the cardinals. A spoke landing exactly on a main street is
   // a collinear overlap, and removing those cascades until the plan has no blocks left.
   const a=(i+.5)/spokes*TAU+.16+rng()*.22;
   add2([[Det.cos(a)*radius*.34,Det.sin(a)*radius*.34],[Det.cos(a)*radius*1.14,Det.sin(a)*radius*1.14]],3,5,'spoke');
  }
  anchors.push({kind:'market',pt:[0,0],importance:1});
 }else if(archetype==='radial'||archetype==='hilltop'){
  const rings=archetype==='hilltop'?4:3+Math.floor(rng()*2);
  // A ring town's market place is the open middle inside its own ring street, its size
  // a market town's (as cartovox-settlement-blocks.js asks of a high street's market)
  // inside the 5 m its street and verge take, the houses on that ring fronting it and
  // only its main spokes ending at it. Before, the spokes ran on to the middle and cut it
  // in wedges, and the market was one of them, a sliver of 800 m2 with streets on every
  // side. (Its radius is at most seven tenths of a ring's spacing: a compact town of
  // 3,000 on four rings had a market of 1,300 m2 at six tenths.)
  const people=(context.lots??60)*8;
  // A hill town that raises its castle on its top (context.keep, the radius of the
  // castle's ground) keeps it for it as a ring town keeps its market place.
  const keep=archetype==='hilltop'&&context.keep>0?context.keep:0;
  const market=keep||(archetype==='radial'?Math.min(radius/rings*.72,Math.sqrt(Math.max(1500,Math.min(6000,1200+.4*people))/Math.PI)+5):0);
  // A lane a plot's depth behind the market's ring makes a row of blocks round the market
  // place, each built along it. Without it the spokes' blocks met the market only at
  // their tips, and lanes cut through them toward it made more tips. The first ring is
  // let go where it would stand within a block's depth of that lane.
  const row=market?market+34:0;
  let first=market&&radius/rings<row+40?2:1;
  // Round a castle's ground every ring that would stand within a block's depth of it goes.
  if(keep)while(first<rings&&radius*first/rings<row+40)first++;
  for(let k=first;k<=rings;k++){
   const r=radius*Det.pow(.97,0)*(k/rings);
   // Where main streets wind across them the rings are drawn with sides of about 20 m,
   // so a street meeting one at its corner does not meet a side at too fine an angle.
   // Their corners' own jitter is scaled down to match, or the ring came out a saw edge
   // wherever the hill was too gentle for it to be laid on its contour.
   const count=context.climb?Math.max(8+k*3,Math.ceil(TAU*r/20)):8+k*3;
   add2(ringPath(r,rng,count,archetype==='hilltop'?.09:.13,(8+k*3)/count),k===rings?3:4,k===rings?5:6,'ring');
  }
  if(market){
   add2(ringPath(market,rng,8,.06),5,7,keep?'castle-ring':'market-ring');
   add2(ringPath(row,rng,12,.05),3,4.5,'market-back');
  }
  const spokes=6+Math.floor(rng()*4);
  // On a hill too steep for a cart to go straight up (context.climb, the angle to the
  // contours its streets may climb at), the main streets wind up it: each runs out from
  // the first ring round the hill as a spiral crossing every ring at that angle, all
  // turning the same way so none crosses another. They are the town's cart roads, and
  // its ring streets and lanes are cut round them. Before, the road in was re-laid in
  // ramps after the plan was drawn, over the blocks between the rings, at up to 1 in 7.
  const turn=archetype==='hilltop'&&context.climb?(rng()<.5?-1:1)/Det.tan(context.climb):0;
  // A ring town the roads cross (a crossroads market town) has its main spokes on the
  // roads' own lines, so each road runs on into the market as its street: laid evenly
  // round it, the roads came in between the spokes and reached the market by side lanes.
  const roadSpokes=archetype==='radial'&&!turn?spokeAngles(context.roads,axis,spokes):null;
  for(let i=0;i<spokes;i++){
   const jitter=rng()*.18,a=roadSpokes?roadSpokes[i].a:i/spokes*TAU+jitter;
   const minor=roadSpokes?!roadSpokes[i].main:i%2;
   // not every spoke reaches the centre, which is what stops a wheel pattern
   let from=rng()<.45?radius/rings*first*.85:0;
   // Round a market place only the main spokes reach it, each stopping just inside its
   // ring (the stub past the ring is pruned), so the houses between them front it.
   if(market)from=minor?radius/rings*first*.85:market*.9-8;
   if(turn&&!(i%2)){
    // Straight up the hill's nearly level top to the first ring, then the spiral.
    // A corner every 16 m or so along it, so no chord cuts in up the hill.
    // (Round a castle's ground, from its ring street.)
    const r0=keep?Math.max(radius/rings,keep+20):radius/rings,out=keep?[[Det.cos(a)*keep,Det.sin(a)*keep]]:[[0,0]],dr=16/Det.hypot(1,turn);
    for(let r=r0;;r=Math.min(radius*1.16,r+dr)){
     const th=a+turn*Det.log(r/r0);
     out.push([Det.cos(th)*r,Det.sin(th)*r]);
     if(r>=radius*1.16)break;
    }
    add2(out,4,7,'main');
    continue;
   }
   add2([[Det.cos(a)*from,Det.sin(a)*from],[Det.cos(a)*radius*1.16,Det.sin(a)*radius*1.16]],minor?3:4,minor?5:7,'spoke');
  }
  anchors.push({kind:archetype==='hilltop'?'citadel':'market',pt:[0,0],importance:1,...(keep?{keep}:{})});
 }else if(archetype==='harbour'){
  // Burgage morphology: a quay, a back street, and cross lanes. Blocks come out
  // 45-70 m deep and 35-60 m wide without being told to.
  const shore=radius*.85,L=radius*2.05;
  add2(wander([-L/2,shore],[L/2,shore],rng,main,radius*.05),4,8,'quay');
  // A large port has neighbourhoods inland of its waterfront, rather than endlessly
  // repeating quay rows. They all feed the same graph and the same water fitting.
  const large=(context.lots??60)>1500;
  if(large){
   const quarters=planSeed('boroughs',radius*.86,rng,{...context,axis:0,stretch:[1,1]});
   const shift=shore-radius*.95;
   for(const line of quarters.lines)add2(line.pts.map(([x,y])=>[x,y+shift]),line.cls,line.width,line.role);
   for(const anchor of quarters.anchors){
    const pt=[anchor.pt[0],anchor.pt[1]+shift];
    anchors.push({...anchor,pt:place(pt)});
    add2([pt,[pt[0],shore+block*.2]],4,7,'main');
   }
  }
  const backs=large?3:Math.max(2,Math.min(7,2+Math.round(Math.sqrt((context.lots??60)/70))));
  for(let k=1;k<=backs;k++){
   const y=shore-k*block*(1.05+rng()*.3);
   add2(wander([-L/2*(1-k*.06),y],[L/2*(1-k*.06),y],rng,main,radius*.05),k===1?5:3,k===1?8:5,'back');
  }
  const lanes=Math.max(3,Math.round(L/(block*1.15)));
  for(let i=0;i<=lanes;i++){
   const x=-L/2+i*L/lanes;
   add2([[x*.95,shore+block*.3],[x*.9,shore-(backs+.6)*block*1.5]],3,4.5,'lane');
  }
  anchors.push({kind:'quay',pt:place([0,shore]),importance:1},{kind:'market',pt:place([0,shore-block]),importance:.9,...(large?{label:'Harbour quarter'}:{})});
 }else if(archetype==='twin'){
  // Two neighbourhoods that grew together: each has its own loop and centre, joined by
  // a single link road. The join is usually the narrowest part of the built-up area.
  const sep=radius*(.78+rng()*.2);
  const centres=[[-sep/2,0],[sep/2,(rng()-.5)*radius*.3]];
  const link=wander(centres[0],centres[1],rng,5,radius*.12);
  add2(link,5,9,'main');
  centres.forEach((centre,k)=>{
   const r=radius*(k?.52:.6)*(.85+rng()*.3);
   const loop=ringPath(r,rng,8+Math.floor(rng()*4),.16).map(([x,y])=>[x+centre[0],y+centre[1]]);
   add2(loop,k?3:4,k?5:6,'loop');
   const spokes=3+Math.floor(rng()*3);
   for(let i=0;i<spokes;i++){
    const a=i/spokes*TAU+rng()*.4;
    add2([[centre[0],centre[1]],[centre[0]+Det.cos(a)*r*1.25,centre[1]+Det.sin(a)*r*1.25]],3,5,'spoke');
   }
  });
  anchors.push({kind:'market',pt:place(centres[0]),importance:1},{kind:'church',pt:place(centres[1]),importance:.8});
 }else{
  // organic: a wandering spine with lanes that reconnect, so loops form naturally.
  // The spine must overshoot the outer ring, or it never crosses it and the town
  // breaks into disconnected fragments on unlucky seeds.
  const L=radius*2.3;
  const spine=wander([-L/2,rng()*radius*.2-radius*.1],[L/2,rng()*radius*.2-radius*.1],rng,main+2,radius*.16,!!context.eased);
  add2(spine,5,9,'main');
  const loops=5+Math.floor(rng()*4);
  for(let k=0;k<loops;k++){
   const i=1+Math.floor(rng()*(spine.length-3)),j=Math.min(spine.length-1,i+2+Math.floor(rng()*3));
   const side=rng()<.5?-1:1,bulge=block*(1+rng()*1.2)*side;
   const mid=[(spine[i][0]+spine[j][0])/2,(spine[i][1]+spine[j][1])/2+bulge];
   add2([spine[i],[mid[0]-block*.5,mid[1]],[mid[0]+block*.5,mid[1]],spine[j]],3,5,'loop');
  }
  add2(ringPath(radius*.92,rng,12,.18),3,5,'outer-ring');
  anchors.push({kind:'market',pt:place([spine[Math.floor(spine.length/2)][0],spine[Math.floor(spine.length/2)][1]]),importance:1});
 }
 return {archetype,lines,anchors,axis};
}

/**
 * A village or a small town on its hill: one street that winds up round the hill from
 * where the road arrives to the top, a croft's depth (`depth`) higher at each turn for a
 * village, two blocks' for a town, and stepped lanes straight up the slope between its
 * turns. A village's blocks are the strips between one turn and the next, so its cottages
 * stand along the climbing street on both sides, and a green is on its top. A town
 * (`people` given) has a back street along the contour halfway between the turns, its
 * blocks a plot deep on either side, and its market place on the top inside its own ring
 * street. Laid in the frame (the first road's `bearing`, a compass bearing, is where the
 * street starts), not turned by the plan's axis.
 *
 * Before, a hill village or town was concentric rings with the road re-laid in ramps
 * across them: it zigzagged through the blocks and over the ring lanes to the top.
 */
/* How far a street runs on past one it crosses, so the two cross cleanly: the street
   graph never joins a street that ends on another's side, and drops a short stub past a
   street's last crossing, so a crossing nearer than 6 m to a street's end leaves a gap. */
const PAST_M=8;
/* The steepest a hill's winding street climbs, where the hill allows its turns. */
const HILL_STREET_GRADE=.04;
export function hillStreetPlan(radius,rng,{bearing=null,depth=92,people=null,height=null,keep=0,summit=null}={}){
 const lines=[],anchors=[],town=Number.isFinite(people);
 const start=Number.isFinite(bearing)?(bearing-90)*Math.PI/180:rng()*TAU;
 const sign=rng()<.5?1:-1;
 // Stepped lanes up the fall line round the foot, about a hundred metres apart in a
 // village and eighty-five in a town.
 const count=Math.max(town?6:4,Math.round(radius*TAU/(town&&!summit?85:110))),step=TAU/count;
 summit??=[0,0];
 // The green or the market place on the top, and the turns from the foot up to it: a
 // whole number of steps between the lanes, so the street ends across one of them, half
 // a turn's depth below the top. A town's market place is a market town's (as the ring
 // town's in planSeed), inside the 5 m its street and verge take.
 // A town that raises its castle on its hill (`keep`, the radius of the castle's ground)
 // keeps the top for it, and its market goes below the castle's gate.
 const castle=town&&keep>0;
 const top=castle?keep:town?Math.min(radius*.3,Math.sqrt(Math.max(1500,Math.min(6000,1200+.4*people))/Math.PI)+5):Math.max(26,radius*.2);
 const spacing=town?Math.min(100,Math.max(56,(radius-top)/1.5)):Math.min(depth*.9,Math.max(36,(radius-top)/1.5));
 const lead=Math.min(.25,24/radius),angleAt=t=>start+sign*(t-lead);
 const atAngle=(a,r)=>[summit[0]+Det.cos(a)*r,summit[1]+Det.sin(a)*r];
 const at=(t,r)=>atAngle(angleAt(t),r);
 // The street with its turns `k` lane steps round in all: how far it stands from the top
 // at `t`, and a spiral `offset` inside it from `from` to `to`, its corners between the
 // lanes. A town's stand 4 m from where each lane crosses it and no more than 12 m apart:
 // every 16 m or more, as a village's (at least 8 m from each lane), its chords cut in
 // toward the top and back, and on a hill of 1 in 3 near a town's top that was a climb of
 // 1 in 14 on a street laid at 1 in 30. (Closer than about 9 m, the plots along it, each
 // square to one edge of its block, found no edge long enough.)
 const radiusFor=k=>{const g=(radius-top)/(k/count+.5);return t=>radius-(radius-top-g*.5)*Math.max(0,t-lead)/(k*step);};
 const spiralFor=(radiusAt,from,to,offset)=>{
  const pts=[];
  for(let t0=from;t0<to-1e-9;t0+=step){
   const r=radiusAt(t0)-offset,length=step*r;
   if(!town){
    const m=Math.max(1,Math.floor(length/16));
    for(let j=0;j<m;j++){const t=t0+(j+.5)/m*step;pts.push(at(t,radiusAt(t)-offset));}
    continue;
   }
   const m=length<=20?1:Math.ceil((length-8)/12)+1;
   for(let j=0;j<m;j++){const t=t0+(m===1?step/2:(4+j*(length-8)/(m-1))/r);pts.push(at(t,radiusAt(t)-offset));}
  }
  return pts;
 };
 // On a steep hill a town's street takes more turns, each a lane's step more, until it
 // climbs no more than 1 in 25 anywhere on the ground (`height`), graded every 5 m as a
 // stretch of street is (stretchGrade), or its turns would stand closer than a block's
 // depth apart. A town of 1,500 on a hill of 57 m climbed at up to 1 in 12 in one turn.
 // (A village's turns, a croft deep, already climb gently.)
 let steps=Math.max(count,Math.round(((radius-top)/spacing-.5)*count));
 const grade=k=>{
  const pts=spiralFor(radiusFor(k),lead,k*step+lead,0);
  let worst=0;
  for(let i=1;i<pts.length;i++){
   const a=pts[i-1],b=pts[i],n=Math.max(1,Math.ceil(Det.hypot(b[0]-a[0],b[1]-a[1])/5));
   let prior=height(a);
   for(let j=1;j<=n;j++){
    const q=[a[0]+(b[0]-a[0])*j/n,a[1]+(b[1]-a[1])*j/n],h=height(q);
    worst=Math.max(worst,Math.abs(h-prior)/(Det.hypot(b[0]-a[0],b[1]-a[1])/n));prior=h;
   }
  }
  return worst;
 };
 if(town&&height)while(grade(steps)>HILL_STREET_GRADE&&(radius-top)/((steps+1)/count+.5)>=44)steps++;
 const turns=steps/count;
 const gap=(radius-top)/(turns+.5),climb=turns*TAU;
 // The street begins a little short of where the road meets it (`lead`), so the road
 // arrives on its first turn and carries straight on up the slope as steps; the stub is
 // pruned.
 const sweep=climb+lead,radiusAt=radiusFor(steps);
 const spiral=(from,to,offset)=>spiralFor(radiusAt,from,to,offset);
 // The street ends a little past the last lane it reaches.
 lines.push({pts:[at(0,radius),...spiral(lead,sweep,0),at(sweep+PAST_M/radiusAt(sweep),radiusAt(sweep))],cls:5,width:7,role:'main'});
 // A town's back street, halfway between the turns along the contour, from just before
 // the first lane to just past the last one where it still stands clear of the top.
 if(town){
  let back=0;
  while(back<count*turns&&radiusAt(lead+(back+1)*step)-gap*.5>=top+gap*.35)back++;
  if(back>=1){
   const end=lead+back*step,r0=radiusAt(lead)-gap*.5,r1=radiusAt(end)-gap*.5;
   lines.push({pts:[at(lead-PAST_M/r0,r0),...spiral(lead,end,gap*.5),at(end+PAST_M/r1,r1)],cls:3,width:5,role:'back'});
  }
 }
 // Each lane runs from the street at the foot up to the top, or, every other one, only
 // up across the next turn where there is one above it: the turns close in toward the
 // top, and the lane the street ends on goes on up to it.
 const reach=[];
 for(let i=0;i<count;i++){
  const t=lead+i*step,turnsLeft=(sweep-t)/TAU,last=Math.abs(turnsLeft-Math.round(turnsLeft))<1e-6;
  const short=i%2===1&&!last&&turnsLeft>=1-1e-9,inner=short?radiusAt(t+TAU)-(town?PAST_M:gap*.4):top-PAST_M;
  const a=angleAt(t),outer=radiusAt(t)+PAST_M;
  if(!short)reach.push(a);
  lines.push({pts:[atAngle(a,inner),atAngle(a,outer)],cls:3,width:4,role:'steps'});
 }
 // The top's edge, its corners halfway between the lanes that reach it.
 const corners=reach.map(a=>(a%TAU+TAU)%TAU).sort((p,q)=>p-q),edge=[];
 corners.forEach((a,k)=>{
  const next=k+1<corners.length?corners[k+1]:corners[0]+TAU,mid=(a+next)/2,r=top*(.96+rng()*.08);
  edge.push(atAngle(mid,r));
 });
 edge.push(edge[0]);
 if(castle)lines.push({pts:edge,cls:5,width:7,role:'castle-ring'});
 else if(town)lines.push({pts:edge,cls:5,width:7,role:'market-ring'});
 else lines.push({pts:edge,cls:4,width:6,role:'green-ring'});
 if(castle)anchors.push({kind:'citadel',pt:summit.slice(),importance:1,keep});
 else anchors.push({kind:town?'market':'green',pt:summit.slice(),importance:1});
 anchors.push({kind:'church',pt:at(sweep-step*.5,radiusAt(sweep)),importance:.85});
 return {archetype:'hilltop',lines,anchors,axis:start};
}

// From a shelf above the floodplain, follow the valley out of the
// settlement. Where the floor rises to a pass, start the climb early:
// a diagonal traverse of the flank avoids the steep head of the valley.
// Only probe the line of the road, even on a multi-kilometre sheet.
function valleyRoad(field,a,radius,reach){
 const x=Det.cos(a),y=Det.sin(a),offset=Math.min(90,.42*radius);
 const at=(r,h)=>[x*r-y*h,y*r+x*h];
 const [x0,y0,w,h]=field.extent;
 const inside=([u,v])=>u>x0+8&&u<x0+w-8&&v>y0+8&&v<y0+h-8;
 const start=radius*.8,base=field.heightAt(at(0,0)),step=Math.max(25,field.cellM*3);
 let riseAt=Infinity;
 for(let r=start;r<reach*10&&inside(at(r,0));r+=step){
  if(field.heightAt(at(r,0))>base+6){riseAt=r;break;}
 }
 const turn=Math.max(start,riseAt-900),pts=[at(0,offset)];
 let side=offset,level=false;
 for(let r=start;r<reach*10;r+=step){
  if(r>=turn&&!level){
   side+=step*.34;
   level=field.slopeAt(at(r,side))<.025&&field.heightAt(at(r,side))>base+6;
  }
  const p=at(r,side);
  if(!inside(p)||field.isWet(p))break;
  pts.push(p);
 }
 return pts.reverse();
}

/**
 * Approach roads from the world, routed to the most fitting anchor.
 * The old engine joined an approach to the nearest point on any street, which left a
 * T-junction at an arbitrary place with no node there; the planariser now makes the
 * junction real because the approach is inserted before the graph is built.
 */
export function approachLines(bearings,radius,reach,anchors,rng,field=null){
 const lines=[];
 const merged=[];
 for(const entry of bearings){
  const bearing=typeof entry==='number'?entry:Number(entry?.bearing_deg);
  if(!Number.isFinite(bearing))continue;
  const kind=(typeof entry==='object'&&entry?.kind)||'main';
  if(kind==='sea'||entry?.route_type==='railway'||['mainline','branch'].includes(kind))continue;
  // fold near-identical bearings together so 64 adversarial approaches cannot
  // produce 64 parallel roads down one corridor. (This once read the difference the
  // wrong way round and folded opposite roads: a town whose roads came in from the
  // east and the west kept only one, and kept two down the same corridor.)
  if(merged.some(m=>Math.abs(((m.bearing-bearing)%360+540)%360-180)<6))continue;
  const identity=typeof entry==='object'?Object.fromEntries(['route_id','route_type','name','endpoints'].filter(key=>entry[key]!==undefined).map(key=>[key,entry[key]])):{};
  merged.push({bearing,kind,valley:entry?.valley,...identity});
 }
 for(const {bearing,kind,valley,...identity} of merged){
  const a=(bearing-90)*Math.PI/180;
  if(valley&&field){
   // Continue each shelf out along the valley, above the floodplain.
   // The two roads enter on opposite banks, tangent to the contours.
   const pts=valleyRoad(field,a,radius,reach);
   if(pts.length<2)continue;
   lines.push({pts,cls:5,width:roadWidth(kind),role:'approach',kind});continue;
  }
  const entry=[Det.cos(a)*reach,Det.sin(a)*reach];
  let target=[Det.cos(a)*radius*.35,Det.sin(a)*radius*.35];
  let best=-Infinity;
  for(const anchor of anchors){
   const toward=Det.cos(Det.atan2(anchor.pt[1],anchor.pt[0])-a);
   const score=(anchor.importance||.5)+toward*.35;
   if(score>best){best=score;target=anchor.pt;}
  }
  const width=roadWidth(kind);
  const fallback=wander(entry,target,rng,4,radius*.08);
  const pts=approachPath(field,entry,target)??fallback;
  lines.push({pts,cls:kind==='royal'?6:5,width,role:'approach',kind,...identity});
 }
 return lines;
}
