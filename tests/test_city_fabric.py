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
