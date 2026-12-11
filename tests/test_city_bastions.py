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

def test_each_bastion_has_a_terreplein_guns_and_a_gorge_ramp():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const wall=(made.layout.walls||[]).find(w=>w.id==='style-star-fort-wall');
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const nearFace=(p,faces)=>Math.min(...faces.flatMap(([a,b])=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1;const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));return Math.hypot(p[0]-a[0]-dx*t,p[1]-a[1]-dy*t);}));
out((wall.bastions||[]).map(b=>{
 const gorge=[(b.gorge[0][0]+b.gorge[1][0])/2,(b.gorge[0][1]+b.gorge[1][1])/2];
 return {id:b.id,terreplein:b.terreplein?.length||0,ramp:b.ramp?.length||0,guns:b.guns?.length||0,
  terrepleinIn:(b.terreplein||[]).every(p=>inside(p,b.ring)),
  rampIn:(b.ramp||[]).some(p=>inside(p,b.ring)),
  rampAtGorge:Math.min(...(b.ramp||[]).map(p=>Math.hypot(p[0]-gorge[0],p[1]-gorge[1])))<5,
  gunIn:(b.guns||[]).every(p=>inside(p,b.ring)),gunFace:(b.guns||[]).every(p=>nearFace(p,b.faces)<6)};
}));
""")
    assert len(result) == 5
    for row in result:
        assert row['terreplein'] >= 3 and row['ramp'] >= 3 and row['guns'] >= 4, row
        assert row['terrepleinIn'] and row['rampIn'] and row['rampAtGorge'], row
        assert row['gunIn'] and row['gunFace'], row


def test_blocks_zoom_keeps_the_terreplein_quiet_and_close_zoom_shows_guns():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const {LAYERS,styleFor,mix}=await import('./web/cartovox-city-art-styles.js');
const style=styleFor('plan');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const read=(mpp)=>{const {ops}=opsForBox(view,[-400,-400,400,400],mpp,'plan',{labels:false,relief:false});
 const walls=ops.filter(op=>op.layer===LAYERS.walls);
 return {tops:walls.filter(op=>op.kind==='polygons'&&op.fill===mix(style.land,style.paper,.35)).reduce((n,op)=>n+(op.source?.rings||[]).length,0),
  ramps:walls.filter(op=>op.kind==='polygons'&&op.fill===style.road).reduce((n,op)=>n+(op.source?.rings||[]).length,0),
  guns:walls.filter(op=>op.kind==='circles'&&op.source?.points).reduce((n,op)=>n+op.source.points.length/3,0)};};
out({blocks:read(1.76),close:read(.12)});
""")
    assert result['blocks']['tops'] >= 5 and result['blocks']['ramps'] >= 5
    assert result['blocks']['guns'] == 0
    assert result['close']['guns'] == 20


def test_as_grown_has_no_bastion_terreplein():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{})});
out({walls:(made.layout?.walls||[]).length,bastions:(made.layout?.walls||[]).flatMap(w=>w.bastions||[]).length});
""")
    assert result['walls'] == 0 and result['bastions'] == 0


def test_no_field_is_farmed_on_the_glacis():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView}=await import('./web/cartovox-city-tiles.js');
const {countryside}=await import('./web/cartovox-city-art-vegetation.js');
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const land=countryside(view.field,made.header.plan.footprint||[],made.header.frame.extent,made.header.seed||0,[],'temperate',0,null,[wall.glacis.outer]);
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
let plots=0,vertices=0;
for(const p of land.plots){const c=[p.ring.reduce((s,q)=>s+q[0],0)/p.ring.length,p.ring.reduce((s,q)=>s+q[1],0)/p.ring.length];if(inside(c,wall.glacis.outer))plots++;for(const q of p.ring)if(inside(q,wall.glacis.outer))vertices++;}
out({plots,vertices,glacis:wall.glacis.outer.length});
""")
    assert result['plots'] == 0 and result['vertices'] == 0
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

def test_the_rendered_wall_is_one_closed_bastioned_path():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView,areaSvg}=await import('./web/cartovox-city-tiles.js');
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const svg=await areaSvg(view,{area:[-400,-400,400,400],width:800,height:800,style:'plan'});
const layer=svg.match(/<g id="layer-walls"[^>]*>([\\s\\S]*?)<\/g>/)[1];
const path=[...layer.matchAll(/<path d="([^"]+)"([^>]*)>/g)].map(m=>({d:m[1],attrs:m[2]}))
 .find(p=>p.attrs.includes('stroke-width="5.6"')&&p.attrs.includes('fill="none"'));
const d=path.d,num=[...d.matchAll(/-?\d+(?:\.\d+)?/g)].map(m=>Number(m[0]));
let length=0;for(let i=2;i+1<num.length;i+=2)length+=Math.hypot(num[i]-num[i-2],num[i+1]-num[i-1]);
length+=Math.hypot(num[0]-num[num.length-2],num[1]-num[num.length-1]);
let perimeter=0;for(let i=0;i<wall.ring.length;i++){const a=wall.ring[i],b=wall.ring[(i+1)%wall.ring.length];perimeter+=Math.hypot(b[0]-a[0],b[1]-a[1]);}
out({one:(d.match(/M/g)||[]).length===1,closed:d.trim().endsWith('Z'),dashed:/stroke-dasharray/.test(path.attrs),length,perimeter});
""")
    assert result['one'] is True and result['closed'] is True
    assert result['dashed'] is False
    assert result['length'] >= .95 * result['perimeter'], result


def test_the_glacis_is_one_smooth_fixed_width_band():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const w=made.layout.walls.find(w=>w.id==='style-star-fort-wall');
const outer=w.glacis.outer,inner=w.glacis.inner;
const dist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1;const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));return Math.hypot(p[0]-a[0]-dx*t,p[1]-a[1]-dy*t);};
let crossings=0;
const cross=(a,b,c,d)=>{const r=[b[0]-a[0],b[1]-a[1]],s=[d[0]-c[0],d[1]-c[1]],den=r[0]*s[1]-r[1]*s[0];if(Math.abs(den)<1e-9)return false;const t=((c[0]-a[0])*s[1]-(c[1]-a[1])*s[0])/den,u=((c[0]-a[0])*r[1]-(c[1]-a[1])*r[0])/den;return t>0&&t<1&&u>0&&u<1;};
for(let i=0;i<outer.length;i++)for(let j=i+2;j<outer.length;j++){if(i===0&&j===outer.length-1)continue;if(cross(outer[i],outer[(i+1)%outer.length],outer[j],outer[(j+1)%outer.length]))crossings++;}
let min=1e9,max=0;
for(const p of outer){let d=1e9;for(let i=0;i<inner.length;i++)d=Math.min(d,dist(p,inner[i],inner[(i+1)%inner.length]));min=Math.min(min,d);max=Math.max(max,d);}
out({points:outer.length,crossings,min,max,width:w.glacis.width_m});
""")
    assert result['points'] >= 100
    assert result['crossings'] == 0
    assert abs(result['min'] - result['width']) <= 2, result
    assert abs(result['max'] - result['width']) <= 2, result


def test_the_medina_kasbah_is_a_closed_walled_precinct():
    result = run("""
const made=plan.planCity({version:1,recipe:recipeFor(3000,{cityStyle:'walled-medina'})});
const main=(made.layout.walls||[]).find(w=>!w.kasbah);
const k=(made.layout.walls||[]).find(w=>w.kasbah);
const inside=(p,ring)=>{let odd=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const marks=made.intent.landmarks||[],castle=marks.find(m=>m.kind==='castle');
const onWall=(k.ring||[]).filter(p=>main.ring.some(q=>Math.hypot(p[0]-q[0],p[1]-q[1])<0.01)).length;
const plaza=made.intent.plazas?.[0],half=(plaza?.size||0)/2;
const xs=k.ring.map(p=>p[0]),ys=k.ring.map(p=>p[1]);
const overlaps=!!plaza&&Math.min(...xs)<plaza.point[0]+half&&Math.max(...xs)>plaza.point[0]-half&&Math.min(...ys)<plaza.point[1]+half&&Math.max(...ys)>plaza.point[1]-half;
out({ringLength:k.ring.length,closed:k.closed===true,onWall,landmark:!!castle&&inside(castle.point,k.ring),overlaps});
""")
    assert result['ringLength'] >= 3 and result['closed'] is True
    assert result['onWall'] >= 3
    assert result['landmark'] is True
    assert result['overlaps'] is False

def test_canvas_ops_draw_the_full_wall_and_shanty_masses():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const {LAYERS}=await import('./web/cartovox-city-art-styles.js');
const wall=(made.header.plan.walls||[]).find(w=>w.id==='style-star-fort-wall');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const {ops}=opsForBox(view,[-400,-400,400,400],1.76,'plan',{labels:false,relief:false});
const walls=ops.filter(op=>op.layer===LAYERS.walls);
const rings=(op)=>op.source?.rings||[];
const full=walls.find(op=>op.kind==='polygons'&&rings(op).some(r=>r.length===wall.ring.length));
const fullRing=full&&rings(full).find(r=>r.length===wall.ring.length);
const length=r=>{let s=0;for(let i=0;i<r.length;i++){const a=r[i],b=r[(i+1)%r.length];s+=Math.hypot(b[0]-a[0],b[1]-a[1]);}return s;};
const shanty=made.header.plan.shanties?.[0];
const shantyView=made.chunks.get(shanty.id)?doc.decodeChunk(made.chunks.get(shanty.id)):null;
const masses=ops.filter(op=>op.layer===LAYERS.buildings&&String(op.source?.chunk?.district||'').startsWith('shanty'));
out({full:!!full,length:fullRing?length(fullRing):0,perimeter:length(wall.ring),towerCircles:walls.filter(op=>op.kind==='circles').length,dashed:!!full?.dash,
 shanty:shanty?.id||null,shantyBlocks:shantyView?.blocks?.count||0,shantyMasses:masses.length});
""")
    assert result['full'] is True and result['length'] >= .95 * result['perimeter']
    assert result['towerCircles'] == 0
    assert result['dashed'] is False
    assert result['shanty'] and result['shantyBlocks'] > 0
    assert result['shantyMasses'] > 0

    med = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'walled-medina'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const {LAYERS}=await import('./web/cartovox-city-art-styles.js');
const k=(made.header.plan.walls||[]).find(w=>w.kasbah);
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const {ops}=opsForBox(view,[-260,-260,260,260],1.4,'plan',{labels:false,relief:false});
out({wall:ops.filter(op=>op.layer===LAYERS.walls&&op.kind==='polygons')
 .some(op=>(op.source?.rings||[]).some(r=>r.length===k.ring.length))});
""")
    assert med['wall'] is True
