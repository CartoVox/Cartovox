"""TT-3. Layout controls must affect the saved geometry."""
from city_node import run


def test_main_square_shapes_reserve_their_actual_ground():
    run("""
const {area,centroid,pointInRing}=await import('./web/cartovox-settlement-geom.js');
const areas=[];
for(const [square,n] of Object.entries({square:4,round:40,rectangle:4,oval:40,octagon:8,diamond:4})){
 const input=inputFor(8000);
 input.recipe.settlement.layoutOptions={square};
 const made=await city.generateCity(input);
 const {ring}=made.header.plan.squares.find(s=>s.id==='layout-square');
 assert.equal(ring.length,n,square);
 areas.push(Math.round(area(ring)));
 for(const bytes of made.chunks.values()){
  const c=doc.decodeChunk(bytes);
  for(let i=0;i<c.buildings.count;i++)
   assert.ok(!pointInRing(centroid(doc.ringOf(c,'buildings',i)),ring),square);
 }
}
assert.equal(new Set(areas).size,6);
""")
