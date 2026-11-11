"""Market towns in the city builder (Delta V16): burgage plots on the high street, a
market place of a fair size on it with its market house, and coaching inns."""
from city_node import run


def test_a_market_town_has_burgage_plots_a_market_place_on_its_high_street_and_its_inns():
    result = run("""
const town=await import('./web/cartovox-settlement-town.js');
const look=async(population,settlement,extra={})=>{
 const recipe=recipeFor(population,{seed:15,...extra});
 Object.assign(recipe.settlement,{walls:false},settlement);
 const plan=town.planTown(recipe,fill.townOptions(recipe));
 // The burgage plots: long strips, each fronting its high street.
 const strips=plan.lots.filter(l=>l.burgage).map(l=>{
  const r=l.ring,e=r.map((p,k)=>Math.hypot(r[(k+1)%r.length][0]-p[0],r[(k+1)%r.length][1]-p[1])).sort((a,b)=>b-a);
  return {long:e[0]/Math.max(1,e[Math.min(2,e.length-1)]),cls:l.frontage?.street.cls||0};
 });
 const market=plan.blocks.find(b=>b.ward==='market');
 const g=await city.generateCity({version:1,recipe}),chunk=doc.decodeChunk(g.chunks.get('d1'));
 const kinds=chunk.enums['buildings.kind'],count={};
 for(let i=0;i<chunk.buildings.count;i++){const k=kinds[chunk.buildings.kind[i]];count[k]=(count[k]||0)+1;}
 return {strips:strips.length,long:strips.filter(s=>s.long>=2.5).length,high:strips.filter(s=>s.cls>=4).length,
  market:Math.round(market.area),marketOnHigh:market.streets.some(s=>s.cls>=5),inns:count.inn||0,halls:count.hall||0};
};
out({street:await look(2000,{roadBearings:[10,190]}),coast:await look(3500,{roadBearings:[0,180,250]},{seed:13,waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:90}})});
""", timeout=300)
    street, coast = result['street'], result['coast']
    # The high street's blocks are cut in long strips from the street to the lane behind,
    # each fronting the high street.
    assert street['strips'] >= 15 and street['long'] >= street['strips'] * .7, street
    assert street['high'] == street['strips'], street
    # The market place is a good-sized open place on the high street, not a scrap of a
    # square at a junction (a coastal town of 3,500 had one of 422 square metres).
    for v in (street, coast):
        assert v['market'] >= 1400 and v['marketOnHigh'], result
        # Its coaching inns, and its market house beside the guild halls.
        assert v['inns'] >= 1 and v['halls'] >= 1, result
    assert coast['inns'] >= 2, coast
