"""Squares and blocks that follow their quarter (Delta V16): an old town's places take the
shapes such places took, a planned quarter's squares are rectangles square to its
streets, and an old quarter's blocks are cut off the middle and off square, so they come
in every size rather than halved into two of a size again and again."""
from city_node import run


def test_old_places_take_several_shapes_and_planned_squares_are_rectangles():
    result = run("""
const rng=await import('./web/cartovox-settlement-rng.js');
const area=r=>Math.abs(r.reduce((n,p,i)=>{const q=r[(i+1)%r.length];return n+p[0]*q[1]-q[0]*p[1];},0))/2;
const aspect=r=>{const xs=r.map(p=>p[0]),ys=r.map(p=>p[1]);const w=Math.max(...xs)-Math.min(...xs),h=Math.max(...ys)-Math.min(...ys);return Math.max(w,h)/Math.min(w,h);};
const old=[],formal=[];
for(let seed=1;seed<=40;seed++){
 const r=fill.oldPlace([0,0],20,rng.streams(seed).stream('district.square'),0);
 old.push({n:r.length,area:area(r),aspect:aspect(r)});
 const f=fill.formalSquare([0,0],20,rng.streams(seed).stream('district.square'),0);
 const right=f.every((p,i)=>{const a=f[(i+3)%4],b=f[(i+1)%4];return Math.abs((a[0]-p[0])*(b[0]-p[0])+(a[1]-p[1])*(b[1]-p[1]))<1e-3;});
 formal.push({n:f.length,area:area(f),aspect:aspect(f),right});
}
out({old,formal});
""")
    old, formal = result['old'], result['formal']
    # The many-sided place, the wedge where a street forks (four corners) and the long
    # street market (six) all occur.
    assert {row['n'] for row in old} >= {4, 6} and any(row['n'] >= 5 and row['aspect'] < 1.6 for row in old), old
    assert any(row['aspect'] > 3 for row in old), old
    # Each the size of a square of its half-width, give or take.
    assert all(700 < row['area'] < 2600 for row in old), old
    for row in formal:
        assert row['n'] == 4 and row['right'] and 1 <= row['aspect'] <= 1.5 + 1e-6, row
        assert abs(row['area'] - 1600) < 1, row


def test_an_old_quarters_blocks_are_cut_unevenly_and_a_planned_ones_square():
    result = run("""
const graph=await import('./web/cartovox-settlement-graph.js');
const blocks=await import('./web/cartovox-settlement-blocks.js');
const rng=await import('./web/cartovox-settlement-rng.js');
const area=r=>Math.abs(r.reduce((n,p,i)=>{const q=r[(i+1)%r.length];return n+p[0]*q[1]-q[0]*p[1];},0))/2;
const row=cut=>{
 const box=[[0,0],[420,0],[420,300],[0,300]];
 const g=graph.buildStreetGraph([{pts:[...box,box[0]],cls:3,width:5,role:'street'}]);
 const {faces}=blocks.densifyBlocks(g,2400,rng.streams(7).stream('street.densify'),9,{cut});
 const areas=faces.map(f=>area(f.ring)).filter(a=>a<100000);
 const mean=areas.reduce((a,b)=>a+b,0)/areas.length,sd=Math.sqrt(areas.reduce((a,b)=>a+(b-mean)**2,0)/areas.length);
 // Corners off square, of every face.
 let skewed=0,corners=0;
 for(const f of faces)for(let i=0;i<f.ring.length;i++){
  const a=f.ring[(i+f.ring.length-1)%f.ring.length],p=f.ring[i],b=f.ring[(i+1)%f.ring.length];
  const u=[a[0]-p[0],a[1]-p[1]],v=[b[0]-p[0],b[1]-p[1]],c=Math.abs(u[0]*v[0]+u[1]*v[1])/Math.hypot(...u)/Math.hypot(...v);
  if(c>.999)continue;corners++;if(c>.08)skewed++;
 }
 // How many sizes of block: areas to the nearest 2% of the mean.
 return {n:areas.length,cv:sd/mean,sizes:new Set(areas.map(a=>Math.round(a/mean*50))).size,skewed:skewed/corners};
};
out({square:row({}),planned:row({offset:.14,skew:0}),old:row({offset:.2,skew:1})});
""")
    square, planned, old = result['square'], result['planned'], result['old']
    assert square['n'] >= 30 and planned['n'] >= 30 and old['n'] >= 30, result
    # Halved again and again, the blocks come in a few sizes; cut off the middle, in many.
    assert planned['sizes'] > 1.3 * square['sizes'] and old['sizes'] > 1.3 * square['sizes'], result
    # A planned quarter's corners stay square; an old one's mostly do not.
    assert square['skewed'] == 0 and planned['skewed'] == 0 and old['skewed'] > .3, result
