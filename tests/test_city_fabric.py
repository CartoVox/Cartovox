"""Measure city fabric from actual encoded buildings, independently of fill targets."""
from city_node import run


def test_fabric_totals_count_lots_once_and_leave_courtyards_and_gardens_open():
    result = run("""
const {fabricStats}=await import('./tools/city_fabric_stats.mjs');
const made=await city.generateCity(inputFor(3000,{cityStyle:'star-fort'}));
const stats=fabricStats(made);
const area=ring=>Math.abs(ring.reduce((s,[x,y],i)=>{
 const [u,v]=ring[(i+1)%ring.length];return s+x*v-y*u;
},0))/2;
const {buildingHole}=await import('./web/cartovox-city-art-roofs.js');
let blocks=0,land=0,roof=0,courts=0,lots=0,filled=0,houses=0;
for(const bytes of made.chunks.values()){
 const c=doc.decodeChunk(bytes),used=new Set();
 blocks+=c.blocks.count;lots+=c.lots.count;
 for(let i=0;i<c.blocks.count;i++)land+=area(doc.ringOf(c,'blocks',i));
 for(let i=0;i<c.buildings.count;i++){
  houses++;
  const l=c.buildings.lot[i];
  if(c.lots.block[l]>=c.blocks.count||l>=c.lots.count)continue;
  used.add(l);
  roof+=area(doc.ringOf(c,'buildings',i));
  const hole=buildingHole(c,i);
  if(hole){courts++;roof-=area(hole);}
 }
 filled+=used.size;
}
assert.ok(courts>0);
assert.equal(Object.values(stats.kinds).reduce((a,b)=>a+b),houses);
for(const by of [stats.wards,stats.eras,stats.districts,stats.rows]){
 const total=k=>Object.values(by).reduce((n,g)=>n+g[k],0);
 assert.equal(total('blocks'),blocks);
 assert.equal(total('lots'),lots);
 assert.equal(total('filled'),filled);
 assert.equal(total('buildings'),houses-stats.unplotted);
 assert.ok(Math.abs(total('built')-roof)<.001);
}
out({coverage:stats.all.coverage,expected:roof/land,fill:stats.all.lotFill,expectedFill:filled/lots});
""")
    assert abs(result['coverage'] - result['expected']) < 1e-8
    assert result['fill'] == result['expectedFill']


def test_built_area_of_the_old_district_includes_gardens_empty_lots_and_courts():
    result = run("""
const {fabricStats}=await import('./tools/city_fabric_stats.mjs');
const scores={};
for(const [style,size] of [['as-grown',60000],['walled-medina',8000]]){
 const rows=scores[style]=[];
 for(let seed=1;seed<=10;seed++){
  const recipe={...recipeFor(size),seed};
  if(style!=='as-grown')recipe.cityStyle=style;
  const {all,districts}=fabricStats(await city.generateCity({version:1,recipe}));
  const g=districts['old-town'];
  assert.ok(g.blocks>0);
  rows.push(g.coverage);
  if(style==='walled-medina')rows.push(all.coverage);
 }
}
out(scores);
""")
    for style, minimum in [('as-grown', .6), ('walled-medina', .8)]:
        assert min(result[style]) >= minimum, result


def test_party_walls_leave_separate_houses_and_the_right_plot_on_both_sides_of_town():
    run("""
const {ringsOverlap}=await import('./web/cartovox-settlement-buildings.js');
const {pointInRing,distToSegment}=await import('./web/cartovox-settlement-geom.js');
for(const seed of [3,42]){
 const made=await city.generateCity(inputFor(8000,{seed}));
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes),seen=[];
  for(let i=0;i<c.buildings.count;i++){
   const ring=doc.ringOf(c,'buildings',i),lot=c.buildings.lot[i];
   if(lot>=c.lots.count)continue;
   const plot=doc.ringOf(c,'lots',lot);
   for(const p of ring)assert.ok(pointInRing(p,plot)||
    plot.some((q,j)=>distToSegment(p,q,plot[(j+1)%plot.length])<.05),[seed,i,lot]);
   for(const other of seen)assert.ok(!ringsOverlap(other,ring),[seed,i,lot]);
   seen.push(ring);
  }
 }
}
""")


def test_a_deep_plot_can_keep_two_houses_with_a_yard_between():
    run("""
const {buildingsFor,ringsOverlap}=await import('./web/cartovox-settlement-buildings.js');
const {streams}=await import('./web/cartovox-settlement-rng.js');
const lot={ring:[[0,0],[7,0],[7,34],[0,34]],rowAxis:[1,0],area:238,
 id:1,ward:'townhouse',builtShare:.7,frontage:{dir:[1,0],mid:[3.5,0]}};
const [front,back]=buildingsFor([lot],streams(12),{backhouses:true});
assert.equal(front.lot,back.lot);
assert.ok(front.frontage&&!back.frontage);
assert.ok(!ringsOverlap(front.ring,back.ring));
assert.ok(Math.abs((front.area+back.area)/lot.area-.7)<.01);
""")
