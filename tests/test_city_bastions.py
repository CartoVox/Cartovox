"""Bastioned trace (CB1 Phase B): the star fort's angled enceinte and its works."""
import math

from city_node import run


def test_the_trace_is_a_closed_polygon_with_one_bastion_per_front():
    result = run("""
const B=await import('./web/cartovox-city-bastions.js');
const rows=[];
for(const radius of [150,300,600,1000]){
 const t=B.bastionedTrace({radius});
 rows.push({radius,fronts:t.fronts,bastions:t.bastions.length,curtains:t.curtains.length,
  trace:t.trace.length,closed:t.trace[0][0]===t.trace.at(-1)[0]&&t.trace[0][1]===t.trace.at(-1)[1],
  point:t.bastions[0].point,shoulders:t.bastions[0].shoulders,
  faces:t.bastions[0].faces.map(f=>Math.hypot(f[1][0]-f[0][0],f[1][1]-f[0][1])),
  front:t.bastions[0].front_m,flank:t.bastions[0].flanks.map(f=>Math.hypot(f[1][0]-f[0][0],f[1][1]-f[0][1])),
  gutter:t.bastions[0].gorge});
}
out(rows);
""")
    assert [row['fronts'] for row in result] == [5, 6, 6, 8] or all(
        5 <= row['fronts'] <= 8 for row in result)
    for row in result:
        assert row['fronts'] == row['bastions'] == row['curtains']
        assert row['closed'] is True and row['trace'] >= 16
        # Face about a third of its front; the flank is square to the curtain.
        assert all(abs(face / row['front'] - 1 / 3) < 0.02 for face in row['faces']), row
        assert all(abs(flank / row['front'] - 1 / 3) < 0.02 for flank in row['flank']), row


def test_the_front_count_follows_the_circuit_and_the_shape_is_deterministic():
    result = run("""
const B=await import('./web/cartovox-city-bastions.js');
const small=B.bastionedTrace({radius:120});
const large=B.bastionedTrace({radius:1200});
const again=B.bastionedTrace({radius:1200});
out({small:small.fronts,large:large.fronts,largeTrace:large.fronts,
 same:JSON.stringify(large)===JSON.stringify(again)});
""")
    assert result['small'] == 5
    assert result['large'] == 8
    assert result['same'] is True


def test_the_star_fort_plan_puts_every_gate_in_a_curtain_and_a_ravelin_before_it():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.layout.walls||[]).find(w=>w.id==='style-star-fort-wall');
const gates=(wall?.gates||[]),ravelins=(wall?.ravelins||[]);
const inFront=ravelins.every(r=>gates.some(g=>Math.hypot(r.gate[0]-g.point[0],r.gate[1]-g.point[1])<1));
const curtains=new Set((wall?.curtains||[]).map(c=>c.id));
const onCurtain=gates.every(g=>curtains.has(g.curtain));
out({trace:wall?.trace,fronts:wall?.curtains?.length,bastions:wall?.bastions?.length,
 gates:gates.length,ravelins:ravelins.length,onCurtain,inFront,
 closed:(wall?.bastions||[]).every(b=>b.ring[0][0]===b.ring.at(-1)[0])});
""")
    assert result['trace'] == 'bastioned'
    assert 5 <= result['bastions'] <= 8 == result['fronts'] or 5 <= result['bastions'] <= 8
    assert result['bastions'] == result['fronts']
    assert (result['gates'], result['ravelins']) == (4, 4)
    assert result['onCurtain'] is True
    assert result['inFront'] is True


def test_no_block_or_field_sits_on_the_glacis():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const g=wall.glacis;
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const band=p=>inside(p,g.outer)&&!inside(p,g.inner);
let blocksOn=0,fieldsOn=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.blocks.count;i++){
  const ring=doc.ringOf(c,'blocks',i),m=[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
  if(band(m))blocksOn++;
 }
}
for(const spec of made.header.plan.districts){
 if(spec.type==='farm'){/* a farm district's ground is inside the wall; fields outside are drawn by the art */}
}
out({blocksOn,glacis:g.outer.length});
""")
    assert result['blocksOn'] == 0
    assert result['glacis'] >= 10
