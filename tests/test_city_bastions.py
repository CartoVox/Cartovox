"""Bastioned trace (CB1 Phase B2): the star fort's wall is the bastioned outline."""
import math

from city_node import run


def test_the_wall_is_five_corners_a_front_with_bastion_proportions():
    result = run("""
const B=await import('./web/cartovox-city-bastions.js');
const rows=[];
for(const radius of [120,240,480,960]){
 const t=B.bastionedTrace({radius});
 rows.push({fronts:t.fronts,trace:t.trace.length,bastions:t.bastions.length,
  curtains:t.curtains.length,
  bastion:t.bastions.map(b=>({front:b.front_m,projection:b.projection_m,face:b.face_m,
   flank:b.flank_m,point:b.point,ring:b.ring.length})),
  curtain:t.curtains.map(c=>({a:c.a,b:c.b,front:c.length_m}))});
}
out(rows);
""")
    for row in result:
        assert 5 <= row['fronts'] <= 8
        assert row['fronts'] == row['bastions'] == row['curtains']
        assert row['trace'] == 5 * row['fronts']
        for bastion in row['bastion']:
            front = bastion['front']
            assert abs(bastion['projection'] / front - 0.20) < 0.02
            assert abs(bastion['face'] / front - 1 / 3) < 0.02
            assert abs(bastion['flank'] / front - 1 / 6) < 0.02
            assert 0.15 <= bastion['projection'] / front <= 0.28
            assert bastion['ring'] == 5
        assert len(row['curtain']) == row['fronts']


def test_every_salient_stands_beyond_its_curtain_line():
    result = run("""
const B=await import('./web/cartovox-city-bastions.js');
const t=B.bastionedTrace({radius:420,fronts:6});
const dist=p=>{let best=Infinity;for(const c of t.curtains){
 const dx=c.b[0]-c.a[0],dy=c.b[1]-c.a[1],L=Math.hypot(dx,dy)||1;
 const d=Math.abs((p[0]-c.a[0])*dy-(p[1]-c.a[1])*dx)/L;
 best=Math.min(best,d);
}return best;};
out(t.bastions.map(b=>({point:b.point,front:b.front_m,projection:dist(b.point)})));
""")
    for row in result:
        assert 0.15 <= row['projection'] / row['front'] <= 0.28


def test_the_star_fort_wall_plan_is_bastioned_end_to_end():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.layout.walls||[]).find(w=>w.id==='style-star-fort-wall');
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const outer=wall?.ditch?.outer||[];
const bastions=(wall?.bastions||[]).map(b=>b.point);
const ravelins=(wall?.ravelins||[]).flatMap(r=>r.ring);
const ravelinIn=(wall?.ravelins||[]).every(r=>r.ring.every(p=>inside(p,outer)));
const scarp=JSON.stringify(wall?.ring)===JSON.stringify(wall?.ditch?.inner);
const curtain=new Set((wall?.curtains||[]).map(c=>c.id));
out({trace:wall?.trace,fronts:wall?.curtains?.length,tracePoints:wall?.ring?.length,
 bastions:wall?.bastions?.length,gates:wall?.gates?.length,ravelins:wall?.ravelins?.length,
 onCurtain:(wall?.gates||[]).every(g=>curtain.has(g.curtain)),
 inFront:(wall?.ravelins||[]).every(r=>(wall?.gates||[]).some(g=>Math.hypot(r.gate[0]-g.point[0],r.gate[1]-g.point[1])<1)),
 scarp,ravelinIn,contains:bastions.every(p=>inside(p,outer)),
 ditch:wall?.ditch?.width_m,glacis:wall?.glacis?.width_m,front:wall?.bastions?.[0]?.front_m,
 gateT:(wall?.gates||[]).map(g=>{const c=(wall.curtains||[]).find(c=>c.id===g.curtain);if(!c)return null;const dx=c.b[0]-c.a[0],dy=c.b[1]-c.a[1];return ((g.point[0]-c.a[0])*dx+(g.point[1]-c.a[1])*dy)/(dx*dx+dy*dy);})});
""")
    assert result['trace'] == 'bastioned'
    assert result['fronts'] == result['bastions']
    assert result['tracePoints'] == 5 * result['fronts']
    assert (result['gates'], result['ravelins']) == (4, 4)
    assert result['onCurtain'] is True and result['inFront'] is True
    assert result['scarp'] is True and result['contains'] is True and result['ravelinIn'] is True
    assert result['glacis'] == 110
    assert 22 <= result['ditch'] <= 55
    assert 0.12 <= result['ditch'] / result['front'] <= 0.19
    assert all(0.3 <= t <= 0.7 for t in result['gateT']), result['gateT']


def test_each_gate_road_runs_out_to_the_plan_edge():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.layout.walls||[]).find(w=>w.id==='style-star-fort-wall');
const [ex,ey,ew,eh]=made.layout.extent;
const edge=p=>Math.min(p[0]-ex,ex+ew-p[0],p[1]-ey,ey+eh-p[1]);
const edges=made.layout.arterials.edges;
const country=edges.filter(e=>e.kind==='country');
out({gates:wall.gates.map(g=>{
 const near=country.filter(e=>Math.hypot(e.points[0][0]-g.point[0],e.points[0][1]-g.point[1])<160);
 return {gate:g.point,country:near.length,far:near.map(e=>edge(e.points.at(-1))).sort((a,b)=>a-b)[0]??null};
}),count:country.length});
""")
    assert result['count'] >= 4
    for gate in result['gates']:
        assert gate['country'] >= 1, gate
        assert gate['far'] is not None and gate['far'] <= 30, gate


def test_blocks_fill_the_enceinte_to_its_gorges_and_streets():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const centroids=[];
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 if(String(c.district||'').startsWith('shanty'))continue;
 for(let i=0;i<c.blocks.count;i++){
  const ring=doc.ringOf(c,'blocks',i);
  centroids.push([ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length]);
 }
}
let outside=0;
for(const p of centroids)if(!inside(p,wall.ring))outside++;
const nearest=p=>Math.min(...centroids.map(q=>Math.hypot(q[0]-p[0],q[1]-p[1])));
const gorge=(wall.bastions||[]).map(b=>nearest([(b.gorge[0][0]+b.gorge[1][0])/2,(b.gorge[0][1]+b.gorge[1][1])/2]));
const curtain=(wall.curtains||[]).map(c=>nearest([(c.a[0]+c.b[0])/2,(c.a[1]+c.b[1])/2]));
out({blocks:centroids.length,outside,gorge:Math.max(...gorge),curtain:Math.max(...curtain)});
""")
    assert result['blocks'] >= 40
    assert result['outside'] == 0
    assert result['gorge'] < 50 and result['curtain'] < 45, result


def test_the_works_are_masses_not_extra_wall_strokes():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const art=await import('./web/cartovox-city-art-works.js');
const lines=art.wallLines(made.header).filter(w=>!String(w.id).startsWith('arterials'));
const masses=art.workMasses(made.header);
out({lines:lines.map(w=>w.id),massKinds:masses.map(m=>m.kind),
 bastions:masses.filter(m=>m.kind==='bastion').length,
 ravelins:masses.filter(m=>m.kind==='ravelin').length});
""")
    assert result['lines'] == ['style-star-fort-wall']
    assert result['bastions'] == 5 and result['ravelins'] == 4
    assert result['massKinds'].count('bastion') == 5

def test_no_field_is_farmed_on_the_glacis():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView}=await import('./web/cartovox-city-tiles.js');
const {countryside}=await import('./web/cartovox-city-art-vegetation.js');
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const land=countryside(view.field,made.header.plan.footprint||[],made.header.frame.extent,made.header.seed||0,[],'temperate',0,null,[wall.glacis.outer]);
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
let plots=0;
for(const p of land.plots){const c=[p.ring.reduce((s,q)=>s+q[0],0)/p.ring.length,p.ring.reduce((s,q)=>s+q[1],0)/p.ring.length];if(inside(c,wall.glacis.outer))plots++;}
out({plots,glacis:wall.glacis.outer.length});
""")
    assert result['plots'] == 0
    assert result['glacis'] >= 10

def test_the_fields_are_masked_to_the_glacis_edge():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const {ops}=opsForBox(view,[-400,-400,400,400],1,'plan',{labels:false,relief:false});
out({masked:ops.filter(op=>op.mask).length,outer:wall.glacis.outer.length});
""")
    assert result['masked'] > 0
    assert result['outer'] >= 10
