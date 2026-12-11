"""Planned squares (CB1 Phase E): a paved square with no building or street through it."""
from city_node import run

STYLES = ['star-fort', 'walled-medina', 'castle-town', 'roman-castrum', 'grid-capital']
SEEDS = [3, 17, 42, 991, 20260914]


def test_no_building_or_street_centre_lies_in_a_planned_square():
    result = run("""
const styles=%s,seeds=%s,rows=[];
const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
for(const style of styles)for(const seed of seeds){
 const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:style,seed})});
 const squares=made.header.plan.squares||[];
 let buildings=0,streets=0;
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes);
  for(let i=0;i<c.buildings.count;i++){
   const ring=doc.ringOf(c,'buildings',i),p=[ring.reduce((s,q)=>s+q[0],0)/ring.length,ring.reduce((s,q)=>s+q[1],0)/ring.length];
   if(squares.some(s=>inside(p,s.ring)))buildings++;
  }
  for(let i=0;i<c.streets.count;i++){
   const ring=doc.ringOf(c,'streets',i);
   for(let k=1;k<ring.length;k++){const p=[(ring[k-1][0]+ring[k][0])/2,(ring[k-1][1]+ring[k][1])/2];if(squares.some(s=>inside(p,s.ring)))streets++;}
  }
 }
 rows.push({style,seed,squares:squares.length,buildings,streets});
}
out(rows);
""" % (STYLES, SEEDS))
    assert len(result) == len(STYLES) * len(SEEDS)
    for row in result:
        assert row['squares'] >= 1, row
        assert row['buildings'] == 0 and row['streets'] == 0, row


def test_as_grown_author_square_is_cleared_like_a_style_square():
    result = run("""
const recipe=recipeFor(3000,{});
const intent={eras:[],arterials:[],districts:[],walls:[],plazas:[{id:'p1',point:[30,0],size:70}],landmarks:[],terrainEdits:[]};
const made=await city.generateCity({version:1,recipe,intent});
const square=(made.header.plan.squares||[])[0];
const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
let buildings=0,streets=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.buildings.count;i++){const ring=doc.ringOf(c,'buildings',i),p=[ring.reduce((s,q)=>s+q[0],0)/ring.length,ring.reduce((s,q)=>s+q[1],0)/ring.length];if(inside(p,square.ring))buildings++;}
 for(let i=0;i<c.streets.count;i++){const ring=doc.ringOf(c,'streets',i);for(let k=1;k<ring.length;k++){const p=[(ring[k-1][0]+ring[k][0])/2,(ring[k-1][1]+ring[k][1])/2];if(inside(p,square.ring))streets++;}}
}
out({square:square.ring.length,buildings,streets});
""")
    assert result['square'] >= 3
    assert result['buildings'] == 0 and result['streets'] == 0


STYLE_RANGES = {
    'star-fort': [(1800, 3000), (5000, 7000), (10000, 13000)],
    'walled-medina': [(700, 1100), (1600, 2400), (3500, 4500)],
    'castle-town': [(1400, 2200), (3500, 4500), (7500, 9000)],
    'roman-castrum': [(1800, 2600), (4000, 5000), (8000, 10000)],
    'grid-capital': [(4000, 5000), (9000, 11000), (20000, 24000)],
}
PEOPLES = [3000, 20000, 200000]


def test_square_area_is_sized_for_the_style_and_its_people():
    result = run("""
const styles=__STYLES__,peoples=__PEOPLES__,rows=[];
const area=ring=>Math.abs(ring.reduce((sum,p,i)=>{const q=ring[(i+1)%ring.length];return sum+p[0]*q[1]-q[0]*p[1];},0))/2;
for(const style of styles)for(const population of peoples){
 const made=plan.planCity({version:1,recipe:recipeFor(population,{cityStyle:style})});
 rows.push({style,population,squares:(made.layout.squares||[]).map(s=>({kind:s.kind,market:!!s.market,
  area:Math.round(area(s.ring)),width:s.width,length:s.length}))});
}
out(rows);
""".replace("__STYLES__",repr(list(STYLE_RANGES))).replace("__PEOPLES__",repr(PEOPLES)))
    by = {(row['style'], row['population']): row['squares'] for row in result}
    for style, ranges in STYLE_RANGES.items():
        areas = []
        for population, (lo, hi) in zip(PEOPLES, ranges):
            squares = by[(style, population)]
            assert squares, (style, population)
            main = squares[0]
            assert lo <= main['area'] <= hi, (style, population, main)
            areas.append(main['area'])
            if style == 'castle-town':
                assert main['length'] / main['width'] >= 3, (style, population, main)
            else:
                assert main['length'] / main['width'] <= 1.5, (style, population, main)
        assert areas == sorted(areas) and len(set(areas)) == 3, (style, areas)


def test_square_furniture_stays_inside_and_clear_of_the_landmark():
    result = run("""
const styles=__STYLES__,peoples=__PEOPLES__,rows=[];
const inside=(p,r)=>{let odd=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])odd=!odd;}return odd;};
const disc=(p,r,ring)=>[0,1,2,3,4,5,6,7].every(k=>inside([p[0]+Math.cos(k*Math.PI/4)*r,p[1]+Math.sin(k*Math.PI/4)*r],ring));
for(const style of styles)for(const population of peoples){
 const made=plan.planCity({version:1,recipe:recipeFor(population,{cityStyle:style})});
 const marks=(made.intent.landmarks||[]).map(m=>m.point);
 for(const square of made.layout.squares||[]){
  const f=square.furniture,ring=square.ring;
  const points=[f.fountain.point,...(f.trees||[]).map(t=>t.point),...(f.stalls||[]).map(t=>t.point)];
  const landmark=marks.length?Math.min(...points.flatMap(p=>marks.map(m=>Math.hypot(m[0]-p[0],m[1]-p[1])))):999;
  rows.push({style,population,kind:square.kind,market:!!square.market,
   fountainInside:disc(f.fountain.point,f.fountain.radius,ring),landmark,
   trees:f.trees.length,treesInside:f.trees.every(t=>disc(t.point,t.radius,ring)),
   stalls:f.stalls.length,stallsInside:f.stalls.every(s=>disc(s.point,Math.max(s.width,s.depth)/2,ring)),
   paving:f.paving,marketDay:f.marketDay});
 }
}
out(rows);
""".replace("__STYLES__",repr(list(STYLE_RANGES))).replace("__PEOPLES__",repr(PEOPLES)))
    for row in result:
        assert row['fountainInside'], row
        assert row['landmark'] > 8, row
        assert row['trees'] >= 2 and row['treesInside'], row
        assert row['paving'] in ('flags', 'cobbles'), row
        if row['market']:
            assert row['marketDay'] and row['stalls'] >= 2 and row['stallsInside'], row


def test_canvas_ops_draw_paving_a_fountain_trees_and_market_stalls():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'castle-town'})});
const {loadDocView,opsForBox}=await import('./web/cartovox-city-tiles.js');
const view=loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const rows=[];
for(const mpp of [1.76,.12]){
 const {ops}=opsForBox(view,[-300,-300,300,300],mpp,'plan',{labels:false,relief:false});
 const of=role=>ops.filter(op=>op.role===role);
 rows.push({mpp,paving:of('square-paving').map(op=>op.texture),
  fountain:of('square-fountain').length,stalls:of('square-stalls').reduce((n,op)=>n+(op.source?.rings||[]).length,0),
  trees:of('square-trees').reduce((n,op)=>n+(op.source?.points?.length||0)/3,0),
  treeKinds:of('square-trees').map(op=>op.kind)});
}
out(rows);
""")
    for row in result:
        assert row['paving'] and row['paving'][0] in ('flags', 'cobbles'), row
        assert row['fountain'] >= 1, row
        assert row['stalls'] >= 2, row
        assert row['trees'] >= 2, row
    assert result[0]['treeKinds'] == ['circles'], result[0]
    assert result[1]['trees'] >= 4, result[1]


def test_the_glb_carries_the_square_paving_trees_and_stalls_as_simple_forms():
    result = run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const glb=await import('./web/cartovox-city-glb.js');
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'castle-town'})});
const view=tiles.loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
const [x,y,w,h]=made.header.frame.extent;
const model=glb.cityGlb(view,{box:[x,y,x+w,y+h]});
const bytes=new Uint8Array(model.bytes),length=new DataView(bytes.buffer).getUint32(12,true);
const json=JSON.parse(new TextDecoder().decode(bytes.slice(20,20+length)));
out({nodes:json.nodes.map(n=>n.name).filter(n=>/Square/.test(n)),materials:json.materials.map(m=>m.name),
 triangles:model.triangles});
""", timeout=300)
    assert result['nodes'] == ['Square furniture']
    for name in ('Square paving', 'Tree', 'Market stall'):
        assert name in result['materials'], result['materials']
    assert result['triangles'] > 0


def test_the_star_forts_place_d_armes_is_small_enough_for_its_roads_to_reach_it():
    result = run("""
const rows=[];
for(const population of [3000,20000,200000]){
 const made=plan.planCity({version:1,recipe:recipeFor(population,{cityStyle:'star-fort'})});
 const square=made.layout.squares[0],half=square.width/2;
 const radial=made.layout.arterials.edges.filter(e=>e.kind==='radial');
 const reach=radial.map(e=>Math.min(...e.points.map(p=>Math.hypot(p[0]-square.point[0],p[1]-square.point[1]))));
 rows.push({population,half,reach:reach.filter(d=>d<half+20),all:reach.length});
}
out(rows);
""")
    for row in result:
        assert row['reach'], row
        assert all(abs(d - row['half']) <= 1 for d in row['reach']), row
        assert len(row['reach']) >= 4, row
