/* SPDX-License-Identifier: MIT
 * CartoVox settlement lots: subdivide a block into plots that face a street.
 *
 * The rule that governs everything here: cuts perpendicular to a frontage make
 * neighbours; cuts parallel to a frontage make a front plot and a backland. Naive
 * longest-edge splitting loses frontage on the second cut, which is why so many
 * generated towns have buildings facing nothing.
 */
import {area, centroid, orientedBox, clipByLine, convexHull, dist, sub, add, unit, dot, lerp, cross, insetVariable, crossesProperly, pointInRing} from './cartovox-settlement-geom.js';
import {vary, gauss, lotId} from './cartovox-settlement-rng.js';
import {WARDS,BURGAGE} from './cartovox-settlement-blocks.js';
import * as Det from './cartovox-settlement-math.js';

/** The longest run of consecutive street-facing edges, which a comb subdivision needs. */
function frontageChain(block){
 const n=block.ring.length;
 let best={start:0,count:0,length:0};
 for(let s=0;s<n;s++){
  let count=0,length=0;
  for(let k=0;k<n;k++){
   const i=(s+k)%n;
   const street=block.streets[i];
   if(!street||street.cls<=0)break;
   count++;length+=dist(block.ring[i],block.ring[(i+1)%n]);
  }
  if(length>best.length)best={start:s,count,length};
 }
 return best;
}

const pointAt=(ring,start,count,d)=>{
 let walked=0;
 for(let k=0;k<count;k++){
  const i=(start+k)%ring.length,a=ring[i],b=ring[(i+1)%ring.length],l=dist(a,b);
  if(walked+l>=d){
   const t=l<1e-9?0:(d-walked)/l;
   return {point:lerp(a,b,t),tangent:unit(sub(b,a)),edge:i};
  }
  walked+=l;
 }
 const i=(start+count-1)%ring.length;
 return {point:ring[(i+1)%ring.length],tangent:unit(sub(ring[(i+1)%ring.length],ring[i])),edge:i};
};

/**
 * Comb (burgage) subdivision: cut across the frontage at intervals.
 * The cut normal is the LOCAL frontage tangent, so plots fan out around a curve the
 * way real burgage plots do. Widths are re-tiled to the exact chain length, which is
 * what removes the runt lot that otherwise appears at the end of every block.
 */
function combSubdivide(block,params,rng){
 const chain=frontageChain(block);
 if(chain.count===0||chain.length<params.minWidth*2)return null;
 const plotWidth=Math.max(params.minWidth,Math.sqrt(params.lot)*.85);
 const widths=[];
 let used=0;
 while(chain.length-used>params.minWidth){
  let w=Math.max(params.minWidth,Math.min(params.maxWidth,vary(rng,plotWidth,params.sigma)));
  if(chain.length-used-w<params.minWidth)w=chain.length-used;
  widths.push(w);used+=w;
 }
 if(widths.length<1)return null;
 const total=widths.reduce((a,b)=>a+b,0),k=chain.length/total;
 for(let i=0;i<widths.length;i++)widths[i]*=k;

 let poly=block.ring.slice(),lots=[],acc=0;
 for(let i=0;i<widths.length-1;i++){
  acc+=widths[i];
  const at=pointAt(block.ring,chain.start,chain.count,acc);
  const line={p:at.point,n:[-at.tangent[0],-at.tangent[1]]};
  const [front,rest]=clipByLine(poly,line);
  if(!front||!rest||area(front)<params.minArea){poly=rest||poly;continue;}
  lots.push(front);poly=rest;
 }
 if(poly&&area(poly)>=params.minArea)lots.push(poly);
 return lots.length?lots:null;
}

/* Plot depth off the street, by ward: how far a house and its yard run back. */
/**
 * The band `depth` deep along edge k of `ring` (k to k+1), cut at each end on the
 * bisector of the corner there, or null where either corner turns against the ring (a
 * reflex corner leaves no mitre) or the band would leave the block.
 */
function mitredBand(ring,k,depth){
 const n=ring.length,a=ring[k],b=ring[(k+1)%n],prev=ring[(k-1+n)%n],next=ring[(k+2)%n];
 const e=unit(sub(b,a)),turn=Math.sign(area2(ring));
 if(!turn||cross(sub(a,prev),e)*turn<=0||cross(e,sub(next,b))*turn<=0)return null;
 const inward=turn>0?[-e[1],e[0]]:[e[1],-e[0]];
 let band=[a,b,add(b,[inward[0]*depth,inward[1]*depth]),add(a,[inward[0]*depth,inward[1]*depth])];
 // On each corner's bisector, the side toward the edge's other end.
 for(const [p,q,other] of [[a,prev,b],[b,next,a]]){
  const bis=unit(add(unit(sub(q,p)),unit(sub(other,p)))),normal=[-bis[1],bis[0]];
  const side=dot(sub(other,p),normal)>=0?normal:[-normal[0],-normal[1]];
  band=band&&clipByLine(band,{p,n:side})[0];
 }
 if(!band||area(band)<1)return null;
 return band.every(q=>pointInRing(q,ring)||ring.some((r,j)=>distTo(q,r,ring[(j+1)%n])<1e-6))?band:null;
}

/* A ring without its corners that hardly turn (under about four degrees). */
function straightened(ring){
 let out=ring;
 for(let pass=0;pass<4;pass++){
  const keep=out.filter((p,i)=>{
   const a=out[(i-1+out.length)%out.length],b=out[(i+1)%out.length];
   const u=unit(sub(p,a)),v=unit(sub(b,p));
   return Math.abs(cross(u,v))>.07||dot(u,v)<0;
  });
  if(keep.length===out.length||keep.length<3)break;
  out=keep;
 }
 return out;
}

/* A ring without the sides too short to hold a plot's corner (under STUB_M): where two
   streets meet at a block's corner its ring can turn twice within a metre, and the inset
   of a ring with such a stub fails, so a three-sided block's houses were cut from one
   side only (a smithy block's rest: three plots of 400 to 700 m2). The corner that
   starts the stub goes, so the side before it runs on to the next and keeps its street. */
const STUB_M=1.5;
function withoutStubs(ring){
 const out=ring.filter((p,i)=>dist(p,ring[(i+1)%ring.length])>=STUB_M);
 return out.length>=3?out:ring;
}

/* Twice the signed area of a ring (positive when counter-clockwise). */
function area2(ring){let s=0;for(let i=0;i<ring.length;i++){const a=ring[i],b=ring[(i+1)%ring.length];s+=a[0]*b[1]-b[0]*a[1];}return s;}

const PLOT_DEPTH={townhouse:17,craft:21,docks:23,residential:23,slum:13,smithy:22,shambles:16,tannery:28};

/**
 * Perimeter (burgage) subdivision: plots on EVERY street side of the block, each running
 * back from its own street to a common backland in the middle.
 *
 * The comb above uses the block's single longest street frontage and cuts the whole
 * block across it, so a block had houses on one side only and three sides of blank
 * backs: the "empty blocks, thin street net" look. A town block in fact is built round
 * its edge, a continuous row of houses along every street, gardens and yards inside.
 * The band between the block and its inset is cut into plots square to each street; the
 * inset itself is left as backland. Returns null where the block is too small to hold a
 * band all round, and the comb serves instead.
 */
function perimeterSubdivide(block,ward,params,rng){
 // A street that runs straight on past a junction is one frontage: the inset folds the
 // two pieces of it into one edge and left the other without a plot, so a third of a
 // block's side could stand blank.
 // The close-built quarters (town houses, a poor quarter's cottages, the shambles) are
 // built round the whole block, its corners and small closes too; a street of detached
 // houses keeps its yards.
 const plotDepth=params.depth||PLOT_DEPTH[ward]||22,rows=plotDepth<=17;
 // A village's cottages face its streets and its green, not the back lane behind their
 // gardens where they have a street in front, nor the alleys between (params.village):
 // built along every lane, a village was a town's grid of little rows. Their street's
 // pieces are one frontage too: taken one by one, most were too short for a plot.
 const choosy=params.village&&!rows;
 const ring=withoutStubs(rows||choosy?straightened(block.ring):block.ring),n=ring.length;
 const best=Math.min(3,Math.max(0,...block.streets.map(s=>s?.cls||0)));
 // A block whose streets in front are only its short ends (a block between the back lane
 // and the next lane in, with no street of its own along it) faces its back lane too: a
 // forest village of 300 had two such blocks of 5,700 m2 in its middle holding two and
 // three cottages at their ends.
 const sideOf=k=>dist(block.ring[k],block.ring[(k+1)%block.ring.length]);
 let fronting=0,sides=0;
 block.streets.forEach((st,k)=>{if(!st||!st.cls)return;sides+=sideOf(k);if(st.role!=='back'&&st.cls>=best)fronting+=sideOf(k);});
 const ahead=fronting>=.35*sides&&block.streets.some(s=>s&&s.role!=='back'&&s.cls>=best);
 const streetOf=k=>block.streets[block.ring.indexOf(ring[k])];
 const front=k=>!choosy||(streetOf(k)?.cls||0)>=best&&!(ahead&&streetOf(k)?.role==='back');
 if(n<3||block.area<(rows?350:700))return null;
 // As deep as the ward's plots run, but never past four tenths of the block's short
 // side: a small block keeps a strip of backland rather than collapsing to nothing.
 // In the core the plots run deeper and the backland closes up.
 const core=block.core||0;
 const base=Math.min(plotDepth*(.9+rng()*.2)*(1+.35*core),(block.box?.short??orientedBox(ring).short)*(.42+.03*core));
 if(base<params.minWidth*1.6)return null;
 // Shallower bands where the full depth folds the block's inset: a narrow or pointed
 // block was otherwise cut from one street only and stood blank on its other sides.
 // A three-cornered or pointed block's inset closes up long before four tenths of its
 // short side: an equilateral block of 1,800 m2 has no inset 18 m in, so it was cut by
 // the comb into four plots of up to 680 m2. Its last tries are as deep as its own
 // inscribed circle allows (twice its area over its perimeter, exact for a triangle).
 let perimeter=0;for(let k=0;k<n;k++)perimeter+=dist(ring[k],ring[(k+1)%n]);
 const inscribed=Math.abs(area2(ring))/Math.max(1e-9,perimeter);
 const narrow=[inscribed*.7,inscribed*.55].filter(d=>d<base*.8&&d>=Math.max(7,params.minWidth*1.2));
 for(const depth of [...[base,base*.8,base*.62,base*.48].filter((d,i)=>i<2||rows&&d>=Math.max(7,params.minWidth*1.6)),...narrow]){
  const offset=insetVariable(ring,ring.map(()=>depth),Math.max(12,params.minArea*.3));
  if(!offset)continue;
  // A clean band: each inner edge runs along one street edge, in the ring's own order.
  // A short street edge whose offset collapsed simply has no plots (a corner yard).
  const source=offset.source,m=source.length;
  let turns=0;for(let j=0;j<m;j++)if(source[(j+1)%m]<=source[j])turns++;
  if(turns!==1||new Set(source).size!==m)continue;
  const inner=offset.ring,plotWidth=Math.max(params.minWidth,params.lot/depth),lots=[];
  for(let j=0;j<m;j++){
   const k=source[j],a=ring[k],b=ring[(k+1)%n],c=inner[(j+1)%m],d=inner[j],edge=dist(a,b);
   if(edge<params.minWidth*1.1)continue;
   if(!front(k))continue;
   // The band along this street must be a band: its inner corners about one plot depth
   // back and not run far past the street's ends (a hairpin corner's offsets meet far
   // off, and a plot to there would be a sliver seventy metres long).
   let band=[a,b,c,d];
   {const e=unit(sub(b,a)),back=q=>Math.abs(cross(e,sub(q,a))),along=q=>dot(e,sub(q,a));
    if([c,d].some(q=>back(q)>depth*1.35||along(q)<-depth*1.2||along(q)>edge+depth*1.2)){
     // At a sharp corner the offsets meet far off; the street is still built up. Its band
     // is then the strip one plot deep, mitred on the corners' bisectors, where both
     // corners turn the block's own way.
     band=rows?mitredBand(ring,k,depth):null;
     if(!band)continue;
    }}
   // Widths re-tiled to the exact edge, so there is no runt plot at the corner.
   const widths=[];let used=0;
   while(edge-used>params.minWidth){let w=Math.max(params.minWidth,Math.min(params.maxWidth,vary(rng,plotWidth,params.sigma)));if(edge-used-w<params.minWidth)w=edge-used;widths.push(w);used+=w;}
   const total=widths.reduce((s,w)=>s+w,0)||1,u=unit(sub(b,a));
   // Cut square to the street, not toward the inner edge, so every plot but the two at
   // the corners is a true rectangle; the corner plots take the band's own ends.
   let piece=band,s0=0;
   for(let i=0;i<widths.length&&piece;i++){
    s0+=widths[i]/total*edge;
    let plot=piece;
    // A corner's mitre leaves the end plots small; one too small to keep is part of its
    // neighbour, so the corner is built rather than left as a notch of open ground.
    if(i<widths.length-1){
     const [rest,front]=clipByLine(piece,{p:[a[0]+u[0]*s0,a[1]+u[1]*s0],n:u}),small=q=>!q||area(q)<params.minArea*.6;
     if(rows&&small(front))continue;
     if(rows&&i===widths.length-2&&small(rest))piece=null;
     else{plot=front;piece=rest;}
    }
    else piece=null;
    if(plot&&area(plot)>=params.minArea*.6)lots.push(plot);
   }
  }
  return lots.length?untangled(lots):null;
 }
 return null;
}

/* The plots of a band with any that overlaps one already kept left out. At a sharp
   corner of a block the bands along its two streets can meet across the corner, and
   the corner plots of both then claim the same ground. */
function untangled(lots){
 const tol=1e-3,next=(r,i)=>r[(i+1)%r.length],kept=[];
 const meets=(p,q)=>p.some((a,i)=>q.some((c,j)=>crossesProperly(a,next(p,i),c,next(q,j),tol)))
  ||p.some(a=>pointInRing(a,q)&&q.every((c,j)=>distTo(a,c,next(q,j))>tol))||q.some(a=>pointInRing(a,p)&&p.every((c,j)=>distTo(a,c,next(p,j))>tol));
 // Plots whose boxes are a metre apart can neither cross nor hold one another, so
 // only plots near each other are tested edge by edge.
 const boxes=new Map(),boxOf=r=>{let b=boxes.get(r);if(!b){b=[Infinity,Infinity,-Infinity,-Infinity];for(const a of r){b[0]=Math.min(b[0],a[0]);b[1]=Math.min(b[1],a[1]);b[2]=Math.max(b[2],a[0]);b[3]=Math.max(b[3],a[1]);}boxes.set(r,b);}return b;};
 const apart=(p,q)=>{const a=boxOf(p),b=boxOf(q);return a[0]>b[2]+1||b[0]>a[2]+1||a[1]>b[3]+1||b[1]>a[3]+1;};
 for(const lot of lots)if(!kept.some(other=>!apart(lot,other)&&meets(lot,other)))kept.push(lot);
 return kept;
}
const distTo=(p,a,b)=>{const d=sub(b,a),l2=dot(d,d)||1e-12,t=Math.max(0,Math.min(1,dot(sub(p,a),d)/l2));return dist(p,[a[0]+d[0]*t,a[1]+d[1]*t]);};

/**
 * A village's crofts: the block cut into strips square to its best street, each running
 * from that street right back to the lane behind, as tofts and crofts were laid out.
 * The comb cut along every side of a deep block, so a croft block came out as one long
 * plot and a scatter of little squares. The best street is the highest class the block
 * fronts, a back lane only where it fronts nothing else; on equal class, the longest.
 */
function stripSubdivide(block,params,rng){
 const ring=block.ring,n=ring.length;
 // A burgage block's strips run back from its high street (assignWards found it).
 let best=Number.isInteger(params.front)?{k:params.front}:null;
 for(let k=0;k<n&&!Number.isInteger(params.front);k++){
  const street=block.streets[k];
  if(!street||street.cls<=0)continue;
  const score=(street.role==='back'?0:10000)+street.cls*1000+dist(ring[k],ring[(k+1)%n]);
  if(!best||score>best.score)best={score,k};
 }
 if(!best)return null;
 const a=ring[best.k],u=unit(sub(ring[(best.k+1)%n],a));
 let lo=Infinity,hi=-Infinity;
 for(const p of ring){const s=dot(sub(p,a),u);lo=Math.min(lo,s);hi=Math.max(hi,s);}
 const span=hi-lo,plotWidth=params.width??Math.max(params.minWidth,Math.sqrt(params.lot)*.7);
 if(span<params.minWidth*2)return null;
 const widths=[];let used=0;
 while(span-used>params.minWidth){let w=Math.max(params.minWidth,Math.min(params.maxWidth,vary(rng,plotWidth,params.sigma*.6)));if(span-used-w<params.minWidth)w=span-used;widths.push(w);used+=w;}
 const total=widths.reduce((t,w)=>t+w,0)||1;
 let piece=ring,s0=lo;const lots=[];
 for(let i=0;i<widths.length-1&&piece;i++){
  s0+=widths[i]/total*span;
  const [rest,strip]=clipByLine(piece,{p:add(a,[u[0]*s0,u[1]*s0]),n:u});
  if(strip&&area(strip)>=params.minArea)lots.push(strip);
  piece=rest;
 }
 if(piece&&area(piece)>=params.minArea)lots.push(piece);
 return lots.length?lots:null;
}

/* How far back from its high street a burgage plot runs, and the depth of block past
   which the rest is built as a block of its own. A ring town's wedges between its
   market's back lane and its second ring ran 60 to 100 m back from one spoke to the
   lane on their other side, and stood half empty: a quarter to a third of their ground
   was more than 15 m from any house. */
const BURGAGE_REACH_M=34,BURGAGE_SPLIT_M=54;
/* A deep burgage block's back: {line, back}, the line BURGAGE_REACH_M behind its high
   street and the block behind it (with the streets it fronts), or null for a block
   shallow enough to be strips throughout, or whose back fronts no street. */
function burgageBack(block){
 const ring=block.ring,n=ring.length,k=block.burgage.front,a=ring[k],u=unit(sub(ring[(k+1)%n],a));
 let v=[-u[1],u[0]];
 if(dot(sub(centroid(ring),a),v)<0)v=[-v[0],-v[1]];
 let depth=0;
 for(const p of ring)depth=Math.max(depth,dot(sub(p,a),v));
 if(depth<BURGAGE_SPLIT_M)return null;
 const line={p:add(a,[v[0]*BURGAGE_REACH_M,v[1]*BURGAGE_REACH_M]),n:v};
 const [back,front]=clipByLine(ring,line);
 if(!back||!front||back.length<3||area(back)<500)return null;
 // Each side of the back that lies along one of the block's own sides fronts its street.
 const streets=back.map((p,i)=>{
  const q=back[(i+1)%back.length],m=[(p[0]+q[0])/2,(p[1]+q[1])/2];
  for(let j=0;j<n;j++)if(pointToSegment(m,ring[j],ring[(j+1)%n])<.5)return block.streets[j];
  return null;
 });
 if(!streets.some(street=>street&&street.cls>0))return null;
 return {line,back:{...block,ring:back,streets,area:area(back),box:orientedBox(back),burgage:null}};
}

/* The ground a trade's yard or a manor and its grounds use, square metres: a block of
   much more is cut in two (specialPart), the use at its best street's end, houses round
   the rest. A 3,000 market town's manor block of 3,838 m2 held two manor houses and a
   smithy block of 3,101 m2 five plots, one of them 2,650 m2 round a 122 m2 forge. */
const SPECIAL_USE_M2={manor:2000,smithy:1300,tannery:1800,guild:1300};

/* A special block cut across its long axis into the part its use takes (about
   SPECIAL_USE_M2) and the rest, {use, rest}, each a block whose sides along the block's
   own sides front its streets; null for a block too small to cut. */
function specialPart(block,want){
 const ring=block.ring,n=ring.length,box=block.box||orientedBox(ring),u=box.axis;
 if(block.area<want*1.6||block.area-want<500)return null;
 const along=ring.map(p=>dot(sub(p,box.centre),u)),lo=Math.min(...along),hi=Math.max(...along);
 const streetsOf=part=>part.map((p,i)=>{
  const q=part[(i+1)%part.length],m=[(p[0]+q[0])/2,(p[1]+q[1])/2];
  for(let j=0;j<n;j++)if(pointToSegment(m,ring[j],ring[(j+1)%n])<.5)return block.streets[j];
  return null;
 });
 const best=streets=>Math.max(0,...streets.map(st=>st&&st.cls>0?(st.role==='back'?0:10000)+st.cls*1000:0));
 let pick=null;
 for(const end of [1,-1]){
  // The cut that leaves the use about `want`, found by halving along the axis.
  let a=0,b=hi-lo,cut=null;
  for(let k=0;k<24;k++){
   const t=(a+b)/2,p=add(box.centre,[u[0]*(end>0?hi-t:lo+t),u[1]*(end>0?hi-t:lo+t)]);
   const [pos,neg]=clipByLine(ring,{p,n:[u[0]*end,u[1]*end]});
   if(!pos||!neg){if(!pos)a=t;else b=t;continue;}
   cut={use:pos,rest:neg};
   if(area(pos)<want)a=t;else b=t;
  }
  if(!cut||area(cut.rest)<500)continue;
  const streets=streetsOf(cut.use),score=best(streets);
  if(!score)continue;
  if(!pick||score>pick.score)pick={score,cut,streets};
 }
 if(!pick)return null;
 const part=(r,streets,ward)=>({...block,ring:r,streets,area:area(r),box:orientedBox(r),burgage:null,ward});
 return {use:part(pick.cut.use,pick.streets,block.ward),rest:part(pick.cut.rest,streetsOf(pick.cut.rest),'residential')};
}

/* A village churchyard: the block cut along its best street about 45 m back, {front,
   back}; null for a block too small to cut. */
function churchyardOf(block){
 if(block.area<3600)return null;
 const ring=block.ring,n=ring.length;
 let best=null;
 for(let k=0;k<n;k++){
  const street=block.streets[k];
  if(!street||street.cls<=0)continue;
  const score=(street.role==='back'?0:10000)+street.cls*1000+dist(ring[k],ring[(k+1)%n]);
  if(!best||score>best.score)best={score,k};
 }
 if(!best)return null;
 const a=ring[best.k],b=ring[(best.k+1)%n],u=unit(sub(b,a)),c=centroid(ring);
 let v=[-u[1],u[0]];
 if(dot(sub(c,a),v)<0)v=[-v[0],-v[1]];
 const [back,front]=clipByLine(ring,{p:add(a,[v[0]*45,v[1]*45]),n:v});
 if(!front||!back||area(front)<1500||area(back)<900)return null;
 return {front,back};
}

/** Split across the oriented long axis. Used for planned wards and frontage-less pieces. */
function obbSubdivide(poly,params,rng,depth=0){
 const a=area(poly);
 const target=Math.max(params.minArea,vary(rng,params.lot,params.sigma));
 if(a<target*1.4||depth>=14)return [poly];
 const box=orientedBox(poly),c=centroid(poly);
 const axis=box.axis;
 const t=(rng()-.5)*box.long*.18;
 const line={p:[c[0]+axis[0]*t,c[1]+axis[1]*t],n:axis};
 const [p,q]=clipByLine(poly,line);
 if(!p||!q)return [poly];
 if(area(p)<params.minArea||area(q)<params.minArea)return [poly];
 return [...obbSubdivide(p,params,rng,depth+1),...obbSubdivide(q,params,rng,depth+1)];
}

/* Two rows back to back share a rear boundary. A comb of constant depth
   round all four streets loses the middle of a large block and leaves
   wedges at the corners. Cut the block itself, never its bounding box.
   Reject a cut which would join two separate pieces across a re-entrant
   angle. This also keeps every lot in the street frame for its roof. */
function rowCut(ring,p,n,min){
 let crossings=0,last=0,first=0;
 for(const a of ring){
  const d=(a[0]-p[0])*n[0]+(a[1]-p[1])*n[1];
  if(Math.abs(d)<1e-7)continue;
  if(d*last<0)crossings++;
  if(!first)first=d;
  last=d;
 }
 if(crossings+(last*first<0)!==2)return null;
 const [back,front]=clipByLine(ring,{p,n});
 return back&&front&&area(back)>=min&&area(front)>=min?[front,back]:null;
}

function frontagePlots(block,ward,streams,target){
 const {axis,centre,long,short}=block.box||orientedBox(block.ring);
 const across=[-axis[1],axis[0]],rng=streams.streamFor('lot.rows',block.id);
 const step=Math.sqrt(ward.lot)*(.72+.22*(block.wealth??.5));
 const min=Math.max(20,Math.min(75,ward.lot*.27));
 const offset=(rng()-.5)*.16*short;
 const split=short>Math.max(15,1.4*step)&&rowCut(block.ring,add(centre,across.map(v=>v*offset)),across,min);
 const plots=[];
 for(const row of split||[block.ring]){
  // A narrow end plot belongs to the last house. It is never discarded.
  let rest=row;
  const count=Math.max(1,Math.min(Math.round(long/step),Math.floor(area(row)/min)));
  for(let k=1;k<count;k++){
   const x=long*((k+(rng()-.5)*.42)/count-.5);
   const cut=rowCut(rest,[centre[0]+axis[0]*x,centre[1]+axis[1]*x],axis,min);
   if(cut){plots.push(cut[0]);rest=cut[1];}
  }
  plots.push(rest);
 }
 const lots=plots.map((ring,index)=>{
  const c=centroid(ring);
  return {ring,block:block.id,ward:block.ward,id:lotId(block.id,c[0],c[1]),area:area(ring),index,
   frontage:designateFrontage(ring,block),rowAxis:axis};
 });
 return apportionFronts(lots,block,target,rng);
}

function apportionFronts(lots,block,target,rng){
 // Different front depths on adjoining lots, balancing the area over
 // the entire block. Reserve plot land for backhouses and courts.
 let ground=area(block.ring),remaining=ground*target;
 for(const lot of lots){
  const share=remaining/Math.max(1,ground);
  lot.rowAxis??=block.box?.axis||orientedBox(block.ring).axis;
  lot.builtShare=Math.max(.16,Math.min(.984,share+(ground>lot.area+1?(rng()-.5)*.14:0)));
  ground-=lot.area;remaining-=lot.builtShare*lot.area;
 }
 return lots;
}

/** Which edge of a lot faces the best street, and where its frontage line lies. */
function designateFrontage(lot,block,front=null){
 let best=null;
 for(let i=0;i<lot.length;i++){
  const a=lot[i],b=lot[(i+1)%lot.length];
  const mid=[(a[0]+b[0])/2,(a[1]+b[1])/2];
  // match against the block's street edges by proximity
  for(let k=0;k<block.ring.length;k++){
   const street=block.streets[k];
   if(!street)continue;
   const sa=block.ring[k],sb=block.ring[(k+1)%block.ring.length];
   const d=pointToSegment(mid,sa,sb);
   if(d>3.5)continue;
   // A burgage plot fronts its high street (`front`), whatever else its ends touch.
   const score=(k===front?1e6:0)+street.cls*1000-d+dist(a,b);
   if(!best||score>best.score)best={score,index:i,street,a,b,sa,sb};
  }
 }
 if(!best)return null;
 // The street's own line at the plot: a plot cut on the slant at a block's corner has a
 // front edge turned off the street, and its house was built square to that edge.
 const dir=unit(sub(best.b,best.a));
 let tangent=unit(sub(best.sb,best.sa));
 if(dot(tangent,dir)<0)tangent=[-tangent[0],-tangent[1]];
 return {index:best.index,street:best.street,a:best.a,b:best.b,
         dir,tangent,mid:[(best.a[0]+best.b[0])/2,(best.a[1]+best.b[1])/2]};
}

function pointToSegment(p,a,b){
 const dx=b[0]-a[0],dy=b[1]-a[1],d=dx*dx+dy*dy;
 const t=d<1e-12?0:Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/d));
 return Det.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);
}

/**
 * Subdivide one block. Falls back from comb to OBB, and re-runs with comb if too many
 * lots came out landlocked: a block full of buildings facing nothing is the failure
 * this whole design exists to avoid.
 */
export function subdivideBlock(block,streams,options={}){
 const table=options.wards||WARDS;
 // A high street's town houses stand on burgage plots (BURGAGE), unless a trade has
 // taken the block since.
 const burgage=!!block.burgage&&block.ward==='townhouse';
 let ward=burgage?BURGAGE:table[block.ward]||table.residential;
 if(ward.open||!ward.lot)return [];
 if(block.builtTarget)return frontagePlots(block,ward,streams,block.builtTarget);
 // At full town density terrace the core. A bounded district
 // apportions its own area above, including its open squares.
 const urban=!options.bounded&&options.dense===1;
 if(urban&&ward.streetTarget&&block.dCore<.72){
  return frontagePlots(block,ward,streams,ward.streetTarget+.05);
 }
 // A church stands in its churchyard, which is the whole block (cartovox-settlement-
 // buildings.js raises the church in it). Cut into plots it was one small T among houses.
 if(block.ward==='temple'){
  // A village's churchyard is the front of a croft-deep block, on its street; behind it
  // is the glebe, the parson's own croft with his house (churchyardOf). Whole, the block
  // was a churchyard of a hectare round a chapel.
  const yard=options.village?churchyardOf(block):null,ring=yard?yard.front:block.ring,c=centroid(ring);
  const church={ring,block:block.id,ward:'temple',id:lotId(block.id,c[0],c[1]),area:area(ring),index:0,frontage:null,church:{principal:!!block.principal,axis:block.box?.axis||orientedBox(block.ring).axis}};
  if(!yard)return [church];
  const g=centroid(yard.back),glebe={ring:yard.back,block:block.id,ward:'toft',id:lotId(block.id,g[0],g[1]),area:area(yard.back),index:1,glebe:true};
  glebe.frontage=designateFrontage(glebe.ring,block);
  return [church,glebe];
 }
 // A manor or a trade's yard in a block much bigger than its use takes the end of it
 // on its best street, and the rest is built up with houses round its streets.
 const special=SPECIAL_USE_M2[block.ward]&&!block.special?specialPart(block,SPECIAL_USE_M2[block.ward]):null;
 if(special){
  // The side the block was cut along is no street: a plot along it alone faced the
  // other part's yard, and its house stood off every street. Its ground is backland.
  return [...subdivideBlock({...special.use,special:true},streams,options),...subdivideBlock({...special.rest,special:true},streams,options)]
   .filter(lot=>lot.frontage).map((lot,k)=>({...lot,index:k}));
 }
 // Wealthed ground takes larger plots with more open garden, poor ground smaller ones
 // with less; the ward's own lot and coverage are the middle of the range.
 if(!burgage&&Number.isFinite(block.wealth)){
  const w=Math.max(0,Math.min(1,block.wealth));
  ward={...ward,lot:ward.lot*(.7+.8*w),coverage:Math.min(.92,ward.coverage*(1.25-.65*w))};
 }
 // A ward that sets its plots' frontage (`width`, the burgage's) keeps to it.
 const params={
  lot:ward.lot,sigma:ward.sigma,width:ward.width,
  minArea:Math.max(18,ward.lot*.3),
  minWidth:ward.width?ward.width*.7:Math.max(3.5,Math.sqrt(ward.lot)*.42),
  maxWidth:ward.width?ward.width*1.5:Math.sqrt(ward.lot)*2.2,
  depth:ward.depth,village:!!options.village,front:burgage?block.burgage.front:undefined,
 };
 const rng=streams.streamFor('lot.split',block.id);
 // How near the heart of the town the block stands (1 in the core, 0 from about seven
 // tenths of the way out), scaled by how dense the place is as a whole. A medieval core
 // is roofed over most of its ground; the edge keeps its yards and gardens. Before, a
 // capital's core was roofed over a third of its block ground, the same as its edge.
 block.core=Math.max(0,Math.min(1,(.72-(block.dCore??1))/.5))*(options.dense??0);
 // A burgage block deeper than its plots run is two: the strips along its high street,
 // and behind them a block of town houses round its other streets (burgageBack).
 const split=burgage?burgageBack(block):null;
 if(split){
  const lots=[];
  const strips=(stripSubdivide(block,params,rng)||[]).map(strip=>clipByLine(strip,split.line)[1]);
  for(const ring of strips)if(ring&&ring.length>=3&&area(ring)>=params.minArea)lots.push({ring,burgage:true});
  const town=table.townhouse||WARDS.townhouse;
  const rows={lot:town.lot,sigma:town.sigma,minArea:Math.max(18,town.lot*.3),minWidth:Math.max(3.5,Math.sqrt(town.lot)*.42),maxWidth:Math.sqrt(town.lot)*2.2,depth:town.depth};
  const back=perimeterSubdivide(split.back,'townhouse',rows,streams.streamFor('lot.perimeter',block.id))||combSubdivide(split.back,rows,rng)||[];
  for(const ring of back)if(ring&&ring.length>=3&&area(ring)>=rows.minArea)lots.push({ring,burgage:false});
  const plots=lots.map((lot,k)=>{
   const c=centroid(lot.ring);
   return {ring:lot.ring,block:block.id,ward:block.ward,id:lotId(block.id,c[0],c[1]),area:area(lot.ring),index:k,...(lot.burgage?{burgage:true}:{}),
    frontage:designateFrontage(lot.ring,block,lot.burgage?block.burgage.front:null),core:block.core};
  });
  return urban&&town.streetTarget?apportionFronts(plots,block,town.streetTarget,rng):plots;
 }
 let rings=null;
 // Town quarters are built round every street of the block; a toft keeps its long
 // crofts cut across the block from one lane.
 if(ward.strategy==='comb'&&PLOT_DEPTH[block.ward])rings=perimeterSubdivide(block,block.ward,params,streams.streamFor('lot.perimeter',block.id));
 // A hamlet's farmsteads stand each in a close of its own, cut every which way, not in
 // a village's row of crofts.
 if(options.hamlet&&block.ward==='toft')rings=obbSubdivide(block.ring,{...params,lot:2400,minArea:900},rng);
 else if(ward.strategy==='strips')rings=stripSubdivide(block,params,rng);
 if(!rings&&(ward.strategy==='comb'||ward.strategy==='strips'))rings=combSubdivide(block,params,rng);
 if(!rings)rings=obbSubdivide(block.ring,params,rng);
 let lots=rings.filter(r=>r&&r.length>=3&&area(r)>=params.minArea).map((ring,k)=>({
  ring,block:block.id,ward:block.ward,
  id:lotId(block.id,centroid(ring)[0],centroid(ring)[1]),
  area:area(ring),index:k,...(burgage?{burgage:true}:{}),
 }));
 for(const lot of lots){lot.frontage=designateFrontage(lot.ring,block,burgage?block.burgage.front:null);lot.core=block.core;}
 const landlocked=lots.filter(l=>!l.frontage).length;
 if(lots.length&&landlocked/lots.length>.15&&ward.strategy==='obb'){
  const retry=combSubdivide(block,params,streams.streamFor('lot.split.retry',block.id));
  if(retry){
   const alt=retry.filter(r=>r&&r.length>=3&&area(r)>=params.minArea).map((ring,k)=>({
    ring,block:block.id,ward:block.ward,
    id:lotId(block.id,centroid(ring)[0],centroid(ring)[1]),area:area(ring),index:k,
   }));
   for(const lot of alt)lot.frontage=designateFrontage(lot.ring,block);
   if(alt.filter(l=>!l.frontage).length/Math.max(1,alt.length)<landlocked/lots.length)lots=alt;
  }
 }
 // Retain the narrow high street strips even where the neighbouring
 // streets share a rear plot line.
 if(urban&&burgage&&table.townhouse?.streetTarget)return apportionFronts(lots,block,table.townhouse.streetTarget,rng);
 return lots;
}
