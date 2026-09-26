"""Property tests for the settlement geometry and randomness primitives.

These modules underpin the block-and-lot pipeline. A quiet error here surfaces much
later as a malformed block, so they are tested directly rather than through a map.
"""
import json
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def node(code):
    if not NODE: pytest.skip('Node is required for the settlement geometry modules')
    script = """
import assert from 'node:assert/strict';
import * as G from './web/cartovox-settlement-geom.js';
import * as R from './web/cartovox-settlement-rng.js';
""" + code
    proc = subprocess.run([NODE, '--input-type=module', '-e', script], cwd=ROOT,
                          text=True, capture_output=True, timeout=180)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def test_license_header_and_no_foreign_engine():
    for name in ['cartovox-settlement-geom.js', 'cartovox-settlement-rng.js']:
        source = (ROOT / 'web' / name).read_text(encoding='utf-8')
        assert 'SPDX-License-Identifier: MIT' in source
        assert 'vendor/settlemaker' not in source and 'GPL-3.0' not in source


def test_shoelace_sign_area_and_centroid():
    node("""
const square=[[0,0],[1,0],[1,1],[0,1]];
// y-down plane: this winding is the positive one, and the face walk depends on it.
assert.ok(G.shoelace(square)>0);
assert.ok(G.shoelace(square.slice().reverse())<0);
assert.equal(G.area(square),1);
assert.equal(G.area(square.slice().reverse()),1);
const c=G.centroid(square);
assert.ok(Math.abs(c[0]-.5)<1e-12&&Math.abs(c[1]-.5)<1e-12);
// A degenerate ring must not return NaN; it falls back to the vertex mean.
const flat=G.centroid([[0,0],[1,0],[2,0]]);
assert.ok(Number.isFinite(flat[0])&&Number.isFinite(flat[1]));
// Signed area of a triangle, checked against the direct formula.
assert.ok(Math.abs(G.shoelace([[0,0],[4,0],[0,3]])-6)<1e-12);
""")


def test_convex_hull_contains_every_point_and_is_convex():
    node("""
const rng=R.streams(7).stream('test');
for(let trial=0;trial<200;trial++){
 const pts=Array.from({length:3+Math.floor(rng()*40)},()=>[rng()*100-50,rng()*100-50]);
 const hull=G.convexHull(pts);
 assert.ok(hull.length>=3||pts.length<3);
 if(hull.length<3)continue;
 assert.ok(G.shoelace(hull)>0,'hull must be counter-clockwise');
 // every input point is inside or on the hull
 for(const p of pts){
  let outside=false;
  for(let i=0;i<hull.length;i++){
   const a=hull[i],b=hull[(i+1)%hull.length];
   if(G.cross(G.sub(b,a),G.sub(p,a))<-1e-9){outside=true;break;}
  }
  assert.ok(!outside,'hull excluded an input point');
 }
 // no reflex vertex
 for(let i=0;i<hull.length;i++){
  const a=hull[i],b=hull[(i+1)%hull.length],c=hull[(i+2)%hull.length];
  assert.ok(G.cross(G.sub(b,a),G.sub(c,b))>=-1e-9,'hull has a reflex vertex');
 }
}
""")


def test_oriented_box_is_tight_and_never_larger_than_the_axis_box():
    node("""
const rng=R.streams(11).stream('obb');
for(let trial=0;trial<150;trial++){
 const pts=Array.from({length:4+Math.floor(rng()*20)},()=>[rng()*60-30,rng()*20-10]);
 const angle=rng()*Math.PI*2,c=Math.cos(angle),s=Math.sin(angle);
 const rot=pts.map(([x,y])=>[x*c-y*s,x*s+y*c]);
 const box=G.orientedBox(rot),bb=G.bbox(rot);
 assert.ok(box.long>=box.short-1e-9);
 // the minimum-area oriented box can never exceed the axis-aligned one
 assert.ok(box.long*box.short<=bb.w*bb.h+1e-6);
 // and it must still cover every point
 const ax=box.axis,ny=[-ax[1],ax[0]];
 for(const p of rot){
  const d=G.sub(p,box.centre);
  assert.ok(Math.abs(G.dot(d,ax))<=box.long/2+1e-6);
  assert.ok(Math.abs(G.dot(d,ny))<=box.short/2+1e-6);
 }
}
""")


def test_clip_by_line_conserves_area_and_splits_convex_rings():
    node("""
const rng=R.streams(13).stream('clip');
for(let trial=0;trial<400;trial++){
 const n=3+Math.floor(rng()*12),r=5+rng()*40;
 // clipByLine is specified for convex input, so take a hull rather than hand-rolling
 // a ring: independent per-vertex radii are not convex and would test nothing.
 const ring=G.convexHull(Array.from({length:n},()=>[rng()*2*r-r,rng()*2*r-r]));
 if(ring.length<3||G.area(ring)<1)continue;
 const before=G.area(ring);
 const theta=rng()*Math.PI*2;
 const line={p:[Math.cos(theta)*rng()*r*.6,Math.sin(theta)*rng()*r*.6],n:[Math.cos(theta),Math.sin(theta)]};
 const [pos,neg]=G.clipByLine(ring,line);
 const after=(pos?G.area(pos):0)+(neg?G.area(neg):0);
 assert.ok(Math.abs(after-before)<1e-6*Math.max(1,before),`area drift ${before} -> ${after}`);
 // each side lies wholly on its own side of the line
 for(const q of pos||[])assert.ok(G.dot(G.sub(q,line.p),line.n)>=-1e-6);
 for(const q of neg||[])assert.ok(G.dot(G.sub(q,line.p),line.n)<=1e-6);
}
""")


def test_inset_shrinks_preserves_winding_and_reports_collapse():
    node("""
const square=[[0,0],[40,0],[40,40],[0,40]];
const inset=G.insetVariable(square,[5,5,5,5])?.ring;
assert.ok(inset,'a 40m square inset by 5m must survive');
assert.ok(Math.abs(G.area(inset)-900)<1e-6,'expected a 30x30 core, got '+G.area(inset));
assert.ok(G.shoelace(inset)>0,'inset must keep the winding');
// per-edge distances: a wide street on one side only
const uneven=G.insetVariable(square,[12,4,4,4])?.ring;
assert.ok(uneven);
assert.ok(G.area(uneven)<G.area(inset),'a wider verge must remove more land');
// over-inset must report collapse rather than invert the ring
assert.equal(G.insetVariable(square,[25,25,25,25]),null);
// a thin block collapses instead of becoming a bow tie
assert.equal(G.insetVariable([[0,0],[60,0],[60,6],[0,6]],[5,5,5,5]),null);
""")


def test_inset_edges_stay_on_their_own_street_after_a_collapse():
    node("""
// The short top edge sits between converging sides; offset by these distances it
// reverses and is dropped. Its neighbours must keep their own offset lines and report
// which edge each one came from, or the block is tagged, and shaped, by the wrong street.
const trapezoid=[[0,0],[60,0],[34,30],[26,30]],distances=[5,5,2,5];
const inset=G.insetVariable(trapezoid,distances);
assert.ok(inset,'the trapezoid must survive as a triangle');
assert.deepEqual(inset.source,[0,1,3],'edge 2 collapsed; the others are the sources');
assert.equal(inset.ring.length,inset.source.length);
inset.ring.forEach((p,k)=>{
 const q=inset.ring[(k+1)%inset.ring.length],s=inset.source[k],a=trapezoid[s],b=trapezoid[(s+1)%trapezoid.length];
 for(const x of [p,q]){
  const off=Math.abs(G.cross(G.sub(b,a),G.sub(x,a)))/G.dist(a,b);
  assert.ok(Math.abs(off-distances[s])<1e-6,`edge ${k} must lie ${distances[s]} m off edge ${s}, found ${off}`);
 }
});
// A clean offset reports its edges in order.
assert.deepEqual(G.insetVariable([[0,0],[40,0],[40,40],[0,40]],[5,5,5,5]).source,[0,1,2,3]);
""")


def test_segment_intersection_reports_collinear_overlap():
    node("""
const hit=G.segmentIntersect([0,0],[10,0],[5,-5],[5,5]);
assert.equal(hit.kind,'point');
assert.ok(Math.abs(hit.point[0]-5)<1e-9&&Math.abs(hit.point[1])<1e-9);
assert.equal(G.segmentIntersect([0,0],[10,0],[0,3],[10,3]).kind,'none');
// Collinear overlap is the degeneracy that corrupts a planar embedding: two
// half-edges at one node with identical angles. It must be reported, not missed.
assert.equal(G.segmentIntersect([0,0],[10,0],[4,0],[14,0]).kind,'overlap');
assert.equal(G.segmentIntersect([0,0],[10,0],[12,0],[20,0]).kind,'none');
// touching at an endpoint still counts as a point hit, so the edge gets split
assert.equal(G.segmentIntersect([0,0],[10,0],[10,0],[10,9]).kind,'point');
""")


def test_uniform_grid_recall_matches_brute_force():
    node("""
const rng=R.streams(17).stream('grid');
const bounds={x0:-500,y0:-500,x1:500,y1:500};
const boxes=Array.from({length:1500},()=>{
 const x=rng()*900-450,y=rng()*900-450,w=1+rng()*25,h=1+rng()*25;
 return {x0:x,y0:y,x1:x+w,y1:y+h};
});
const grid=new G.UniformGrid(30,bounds);
boxes.forEach((b,i)=>grid.insert(i,b));
for(let q=0;q<300;q++){
 const x=rng()*900-450,y=rng()*900-450,w=1+rng()*60,h=1+rng()*60;
 const probe={x0:x,y0:y,x1:x+w,y1:y+h};
 const expected=new Set(boxes.map((b,i)=>G.boxesOverlap(b,probe)?i:-1).filter(i=>i>=0));
 const got=grid.query(probe);
 // The grid may over-report (that is fine, callers re-test exactly) but it must
 // never miss: a missed pair is a building placed on top of another.
 for(const id of expected)assert.ok(got.has(id),'grid missed overlapping box '+id);
}
""")


def test_pseudo_angle_orders_identically_to_atan2():
    node("""
const rng=R.streams(19).stream('angle');
let checked=0;
for(let i=0;i<1000000;i++){
 const ax=rng()*2-1,ay=rng()*2-1,bx=rng()*2-1,by=rng()*2-1;
 if(Math.hypot(ax,ay)<1e-6||Math.hypot(bx,by)<1e-6)continue;
 const pa=R.pseudoAngle(ax,ay),pb=R.pseudoAngle(bx,by);
 const ta=Math.atan2(ay,ax),tb=Math.atan2(by,bx);
 if(Math.abs(ta-tb)<1e-9)continue;
 assert.equal(pa<pb,ta<tb,`order disagreed at (${ax},${ay}) vs (${bx},${by})`);
 checked++;
}
assert.ok(checked>900000,'expected most samples to be comparable, got '+checked);
// The documented anchors, in atan2 order: east 0, north 1, west 2, south -1.
assert.equal(R.pseudoAngle(1,0),0);
assert.equal(R.pseudoAngle(0,1),1);
assert.equal(R.pseudoAngle(0,-1),-1);
// Exactly axis-aligned edges are what a grid produces constantly, and dy === +0 is
// the case random sampling never reaches. Due west must sort above north, not below east.
assert.equal(R.pseudoAngle(-1,0),2);
assert.ok(R.pseudoAngle(-1,0)>R.pseudoAngle(0,1),'due west must be the top of the order');
assert.ok(R.pseudoAngle(0,-1)<R.pseudoAngle(1,0),'due south must be the bottom');
// The four cardinals must come back in the same cyclic order atan2 gives.
const dirs=[[1,0],[0,1],[-1,0],[0,-1],[1,1],[-1,1],[-1,-1],[1,-1]];
const byPseudo=dirs.slice().sort((a,b)=>R.pseudoAngle(a[0],a[1])-R.pseudoAngle(b[0],b[1]));
const byAtan=dirs.slice().sort((a,b)=>Math.atan2(a[1],a[0])-Math.atan2(b[1],b[0]));
assert.deepEqual(byPseudo,byAtan);
""")


def test_streams_are_independent_and_position_keyed_draws_are_stable():
    node("""
const s=R.streams(1234);
// Two streams from one seed must not track each other. The previous engine derived
// streams by XORing the seed, which leaves them visibly correlated.
const a=s.stream('lot.split'),b=s.stream('decor.trees');
const xs=[],ys=[];
for(let i=0;i<4096;i++){xs.push(a());ys.push(b());}
const mx=xs.reduce((p,q)=>p+q)/xs.length,my=ys.reduce((p,q)=>p+q)/ys.length;
let num=0,da=0,db=0;
for(let i=0;i<xs.length;i++){num+=(xs[i]-mx)*(ys[i]-my);da+=(xs[i]-mx)**2;db+=(ys[i]-my)**2;}
const r=num/Math.sqrt(da*db);
assert.ok(Math.abs(r)<.05,'streams correlate at r='+r);
assert.ok(Math.abs(mx-.5)<.02&&Math.abs(my-.5)<.02,'stream mean is off centre');

// A named stream is reproducible, and naming is what isolates stages.
const again=R.streams(1234).stream('lot.split');
for(let i=0;i<100;i++)assert.equal(again(),xs[i]);

// Position-keyed draws do not depend on visit order, so a stage can be re-run over
// a subset without moving anything already placed.
const ids=[101,7,55,900,3];
const inOrder=ids.map(id=>s.streamFor('lot.form',id)());
const shuffled=[...ids].reverse().map(id=>s.streamFor('lot.form',id)());
assert.deepEqual(shuffled,[...inOrder].reverse());

// Neighbouring positions must not collide after quantisation, and must be stable
// against the float noise an inset or a snap introduces.
assert.notEqual(R.qid(10,20),R.qid(10.5,20));
assert.equal(R.qid(10,20),R.qid(10+1e-9,20-1e-9));
""")


def outline_node(code):
    if not NODE: pytest.skip('Node is required for the settlement outline module')
    script = """
import assert from 'node:assert/strict';
import * as G from './web/cartovox-settlement-geom.js';
import {builtOutline, surveyedWall} from './web/cartovox-settlement-outline.js';
""" + code
    proc = subprocess.run([NODE, '--input-type=module', '-e', script], cwd=ROOT,
                          text=True, capture_output=True, timeout=180)
    assert proc.returncode == 0, proc.stderr


def test_outline_bridges_streets_but_keeps_real_gaps_and_concavity():
    outline_node("""
const block=(x,y,w,h)=>[[x,y],[x+w,y],[x+w,y+h],[x,y+h]];
// Two quarters separated by a street must read as one town.
const near=builtOutline([block(0,0,80,60),block(92,0,80,60)],{close:20});
assert.equal(near.length,1,'a street-width gap must be bridged');
assert.ok(G.bbox(near[0]).w>150,'the bridged outline spans both quarters');

// Two banks separated by a river must NOT be fused into one blob.
const far=builtOutline([block(0,0,80,60),block(160,0,80,60)],{close:8});
assert.equal(far.length,2,'a real gap must survive, got '+far.length);

// A concave plan must stay concave: hulling it away is what made every settlement
// come out as the same convex lozenge.
const cShape=[block(0,0,120,30),block(0,30,30,60),block(0,90,120,30)];
const traced=builtOutline(cShape,{close:10});
assert.equal(traced.length,1);
const ring=traced[0],hull=G.convexHull(ring);
assert.ok(G.area(ring)<G.area(hull)*.85,'the notch was filled in: '+G.area(ring)+' vs hull '+G.area(hull));

// Dilation must never shrink the covered area. A separable pass that flips its own
// width and height indexes the wrong array and quietly erodes instead.
const solid=builtOutline([block(0,0,100,100)],{close:16,open:0});
assert.equal(solid.length,1);
assert.ok(G.bbox(solid[0]).w>100,'closing must grow the region, got '+G.bbox(solid[0]).w);
""")


def test_surveyed_wall_is_a_short_circuit_of_straight_runs_around_the_town():
    outline_node("""
// A wall is built to a plan, so it should not trace every wobble of the built edge.
const wobbly=[];
for(let i=0;i<160;i++){
 const a=i/160*Math.PI*2,r=200+Math.sin(a*9)*14;
 wobbly.push([Math.cos(a)*r,Math.sin(a)*r]);
}
const wall=surveyedWall(wobbly,{standoff:25,maxRuns:24,minRuns:10});
assert.ok(wall,'a wall must be produced');
assert.ok(wall.length<=24&&wall.length>=6,'expected a surveyed circuit, got '+wall.length+' runs');
assert.ok(wall.length<wobbly.length/4,'the wall must be far simpler than the outline it guards');
// It must stand outside the town, never cut through it.
for(const p of wall)assert.ok(Math.hypot(p[0],p[1])>190,'a wall run fell inside the built edge');
// Too few points cannot make a circuit.
assert.equal(surveyedWall([[0,0],[1,0]]),null);
""")
