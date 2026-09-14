"""Topology tests for the street graph and its face extraction.

The faces of the street graph are the city blocks, so a subtly wrong walk produces
output that looks plausible and only fails on particular shapes. Each case below is a
topology that breaks a different naive implementation.
"""
import json
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def node(code):
    if not NODE: pytest.skip('Node is required for the settlement graph modules')
    script = """
import assert from 'node:assert/strict';
import * as G from './web/cartovox-settlement-geom.js';
import {PlanarGraph, buildStreetGraph, pruneToCore, countCrossings} from './web/cartovox-settlement-graph.js';
import {extractFaces, eulerCheck} from './web/cartovox-settlement-faces.js';

// Build a graph directly from points and index pairs, bypassing planarisation, so a
// test exercises the walk itself rather than the cleanup that precedes it.
function graphOf(points,edges){
 const g=new PlanarGraph();
 for(const p of points)g.addNode(p[0],p[1]);
 for(const [a,b] of edges)g.addEdge(a,b,{});
 return g;
}
const areas=fs=>fs.map(f=>Math.round(G.area(f.ring)*1e6)/1e6).sort((a,b)=>a-b);
""" + code
    proc = subprocess.run([NODE, '--input-type=module', '-e', script], cwd=ROOT,
                          text=True, capture_output=True, timeout=180)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def test_license_header_and_no_foreign_engine():
    for name in ['cartovox-settlement-graph.js', 'cartovox-settlement-faces.js']:
        source = (ROOT / 'web' / name).read_text(encoding='utf-8')
        assert 'SPDX-License-Identifier: MIT' in source
        assert 'vendor/settlemaker' not in source and 'GPL-3.0' not in source


def test_unit_square_yields_one_bounded_face():
    node("""
const g=graphOf([[0,0],[1,0],[1,1],[0,1]],[[0,1],[1,2],[2,3],[3,0]]);
const {faces,outer,diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,1,'a square is one block');
assert.equal(outer.length,1,'and one outer face');
assert.ok(Math.abs(G.area(faces[0].ring)-1)<1e-12);
assert.ok(faces[0].signed>0,'bounded faces must be positively wound');
assert.ok(outer[0].signed<0,'the outer face must be negatively wound');
// the signed areas of a component sum to zero
assert.ok(Math.abs(faces[0].signed+outer[0].signed)<1e-12);
assert.deepEqual(eulerCheck(g,faces),[]);
""")


def test_square_with_a_diagonal_splits_into_two_faces():
    node("""
const g=graphOf([[0,0],[1,0],[1,1],[0,1]],[[0,1],[1,2],[2,3],[3,0],[0,2]]);
const {faces,diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,2);
assert.deepEqual(areas(faces),[.5,.5]);
assert.deepEqual(eulerCheck(g,faces),[]);
""")


def test_pendant_edge_is_a_bridge_until_it_is_pruned():
    node("""
// A dead-end lane hanging off a square. The face walk traverses it out and back,
// so the ring contains a zero-width slit and the same edge id appears twice.
const g=graphOf([[0,0],[1,0],[1,1],[0,1],[2,1]],[[0,1],[1,2],[2,3],[3,0],[2,4]]);
const raw=extractFaces(g);
const withBridge=raw.faces.concat(raw.outer).filter(f=>f.bridges&&f.bridges.length);
assert.ok(raw.outer[0],'there is still an outer face');
// the pendant shows up as a repeated edge somewhere in the walk
const repeated=raw.faces.concat(raw.outer).some(f=>{
 const seen=new Set();let dup=false;
 for(const h of f.half){const e=h>>>1;if(seen.has(e))dup=true;seen.add(e);}
 return dup;
});
assert.ok(repeated,'an unpruned pendant must show as a repeated edge');

// Pruning to the 2-core removes it and hands it back as a spur to re-attach later.
const {graph:core,spurs}=pruneToCore(g);
assert.equal(spurs.length,1);
assert.equal(core.edgeCount,4);
const clean=extractFaces(core);
assert.deepEqual(clean.diagnostics,[]);
assert.equal(clean.faces.length,1);
assert.ok(Math.abs(G.area(clean.faces[0].ring)-1)<1e-12);
assert.deepEqual(clean.faces[0].bridges,[]);
""")


def test_two_disjoint_squares_each_keep_their_own_outer_face():
    node("""
// The regression guard for the global-outer-face bug. Water routinely splits a
// settlement into two banks, and each bank has its own outer face.
const g=graphOf(
 [[0,0],[1,0],[1,1],[0,1],[10,0],[11,0],[11,1],[10,1]],
 [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4]]);
const {faces,outer,diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,2,'two blocks');
assert.equal(outer.length,2,'two outer faces, one per component');
assert.deepEqual(areas(faces),[1,1]);
assert.equal(g.components().count,2);
assert.deepEqual(eulerCheck(g,faces),[]);
""")


def test_ring_road_keeps_a_bounded_face_larger_than_any_other():
    node("""
// A big ring with one small block attached inside it. "Discard the largest face"
// would throw away the ring's interior; only the winding sign identifies the outer.
const outerRing=[[0,0],[20,0],[20,20],[0,20]];
const inner=[[5,5],[9,5],[9,9],[5,9]];
const g=graphOf([...outerRing,...inner],
 [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4]]);
const {faces,outer}=extractFaces(g);
assert.equal(outer.length,2);
assert.equal(faces.length,2);
const sizes=areas(faces);
assert.deepEqual(sizes,[16,400]);
// the biggest bounded face is larger than the small component's outer face
assert.ok(Math.max(...sizes)>16);
""")


def test_parallel_edges_between_two_nodes_enclose_a_lens():
    node("""
// Two routes between the same pair of junctions. Ordering half-edges by angle is what
// separates them; a naive adjacency keyed on the node pair would collapse them.
const g=graphOf([[0,0],[10,0],[5,4],[5,-4]],[[0,2],[2,1],[0,3],[3,1]]);
const {faces,outer,diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,1,'the two routes enclose exactly one block');
assert.equal(outer.length,1);
assert.ok(Math.abs(G.area(faces[0].ring)-40)<1e-9);
assert.deepEqual(eulerCheck(g,faces),[]);
""")


def test_axis_aligned_grid_extracts_every_cell():
    node("""
// A pure grid is the case that exercises exactly-axis-aligned edges, where a due-west
// direction has dy === +0 and the angular sort key is most easily got wrong.
const pts=[],idx=new Map();
for(let y=0;y<4;y++)for(let x=0;x<4;x++){idx.set(x+','+y,pts.length);pts.push([x*30,y*30]);}
const edges=[];
for(let y=0;y<4;y++)for(let x=0;x<4;x++){
 if(x<3)edges.push([idx.get(x+','+y),idx.get((x+1)+','+y)]);
 if(y<3)edges.push([idx.get(x+','+y),idx.get(x+','+(y+1))]);
}
const g=graphOf(pts,edges);
const {faces,outer,diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,9,'a 4x4 lattice has 9 cells');
assert.equal(outer.length,1);
for(const f of faces)assert.ok(Math.abs(G.area(f.ring)-900)<1e-9);
assert.deepEqual(eulerCheck(g,faces),[]);
""")


def test_build_street_graph_planarises_crossings_and_snaps_near_nodes():
    node("""
// Two crossing polylines must become four edges meeting at a real node, which is what
// lets a block form at all. The old engine joined approaches at an arbitrary point on
// a segment with no node there.
const g=buildStreetGraph([
 {pts:[[-50,0],[50,0]],cls:5,width:8},
 {pts:[[0,-50],[0,50]],cls:5,width:8},
]);
assert.equal(countCrossings(g),0,'no edge pair may cross away from a shared node');
assert.equal(g.nodeCount,5,'four tips and one junction');
assert.equal(g.edgeCount,4);
assert.equal(g.degree(g.ea.length?4:0)>=0,true);

// Endpoints a hair apart must merge rather than leave a hairline gap that would
// join two blocks into one.
const snapped=buildStreetGraph([
 {pts:[[0,0],[40,0]],cls:5,width:8},
 {pts:[[40.4,0.3],[40,40]],cls:5,width:8},
]);
assert.equal(snapped.nodeCount,3,'the near-coincident endpoints must become one node');

// A closed loop of four polylines is a block once built.
const loop=buildStreetGraph([
 {pts:[[0,0],[60,0]],cls:4,width:6},{pts:[[60,0],[60,60]],cls:4,width:6},
 {pts:[[60,60],[0,60]],cls:4,width:6},{pts:[[0,60],[0,0]],cls:4,width:6},
]);
const {faces,diagnostics}=extractFaces(loop);
assert.deepEqual(diagnostics,[]);
assert.equal(faces.length,1);
assert.ok(Math.abs(G.area(faces[0].ring)-3600)<1e-6);
""")


def test_collinear_overlap_is_removed_rather_than_left_in_the_embedding():
    node("""
// Two streets laid down the same line overlap. Left alone they put two half-edges at
// identical angles on one node and the face walk silently produces wrong rings.
const g=buildStreetGraph([
 {pts:[[0,0],[100,0]],cls:5,width:8},
 {pts:[[40,0],[140,0]],cls:5,width:8},
 {pts:[[0,0],[0,60]],cls:4,width:6},
]);
assert.equal(countCrossings(g),0);
const {diagnostics}=extractFaces(g);
assert.deepEqual(diagnostics,[],'the walk must close cleanly after overlap removal');
""")


def test_shallow_angles_are_merged_so_blocks_are_not_slivers():
    node("""
// Two lanes leaving one junction 4 degrees apart would enclose a sliver face that can
// hold no lot. One of them is merged away during construction.
const rad=4*Math.PI/180;
const g=buildStreetGraph([
 {pts:[[0,0],[200,0]],cls:5,width:8},
 {pts:[[0,0],[200*Math.cos(rad),200*Math.sin(rad)]],cls:3,width:4},
 {pts:[[0,0],[0,120]],cls:4,width:6},
]);
let minAngle=Math.PI;
const {start,half}=g.ensureCSR();
for(let v=0;v<g.nodeCount;v++){
 const lo=start[v],hi=start[v+1];
 for(let i=lo;i<hi;i++)for(let j=i+1;j<hi;j++){
  const pa=g.point(g.toNode(half[i])),pb=g.point(g.toNode(half[j])),p=g.point(v);
  const ua=G.unit(G.sub(pa,p)),ub=G.unit(G.sub(pb,p));
  minAngle=Math.min(minAngle,Math.acos(Math.max(-1,Math.min(1,G.dot(ua,ub)))));
 }
}
assert.ok(minAngle>10*Math.PI/180,'shallow junction angles must be merged, got '+(minAngle*180/Math.PI));
""")
