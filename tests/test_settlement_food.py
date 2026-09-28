"""Bread and water for a settlement (F-4i): granaries, mills and irrigation channels."""
from test_settlement_generator import STRICT_OVERLAP, worker

WATER = """const water=s=>({version:1,basis:'authored',surface:s,bearingDeg:120,riverWidthM:14,riverRegime:'unknown',lakeRegime:'unknown',pondCount:1,pondKind:'reservoir',springCount:0,wellCount:2,cisternCount:1,showAquifer:false,aquiferId:null,aquiferName:null,groundwaterDepthM:null,groundwaterYieldM3Day:null,renewable:null,dailyLitresPerPerson:90,notes:[]});
"""


def test_a_town_stores_and_grinds_its_grain_and_the_rest_of_the_plan_is_untouched():
    result = worker(STRICT_OVERLAP + WATER + """
import {foodPlan,foodSummary,GRANARY_T} from './web/cartovox-settlement-food.js';
const town=structuredClone(recipe);town.settlement.population=6000;town.seed=7;
const out=await generate(town),features=out.semantic.features,meta=out.source.geojson.metadata;
const food=features.filter(f=>['granary','windmill','watermill','channel'].includes(f.properties.kind));
const first=features.findIndex(f=>food.includes(f));
const solid=features.filter(f=>f.geometry.type==='Polygon'&&['house','shanty','temple','hall','citadel','market','field','water','tree','granary','windmill','watermill'].includes(f.properties.kind));
const clashes=food.filter(f=>f.geometry.type==='Polygon').flatMap(f=>solid.filter(o=>o!==f&&overlap(ring(f),ring(o))).map(o=>o.properties.kind));
const riverTown=structuredClone(recipe);riverTown.settlement.population=3000;riverTown.seed=21;riverTown.waterSystem=water('river');
const river=(await generate(riverTown)).semantic.features;
const small=structuredClone(recipe);small.settlement.population=80;
console.log(JSON.stringify({
  plan:foodPlan(town),report:meta.food,summary:foodSummary(meta.food),
  // Only the town's public water (fountains, wells, conduits) is drawn after them.
  last:features.slice(first+food.length).every(f=>['conduit','fountain'].includes(f.properties.kind)||['square-well','conduit-head'].includes(f.properties.role)),clashes,
  kinds:food.map(f=>f.properties.kind),
  riverMills:river.filter(f=>f.properties.kind==='watermill').length,riverWindmills:river.filter(f=>f.properties.kind==='windmill').length,
  wetChannels:river.filter(f=>f.properties.kind==='channel').length,
  smallFood:(await generate(small)).semantic.features.filter(f=>['granary','windmill','watermill'].includes(f.properties.kind)).length,
  capacity:GRANARY_T}));
""")
    plan, report = result["plan"], result["report"]
    assert plan["granaries"] == 2 and plan["granarySize"] == "great" and plan["mills"] == 4 and plan["dry"] is False
    assert report["granaries"] == 2 and report["storage_tonnes"] == 800 and report["months_stored"] >= 6
    assert report["windmills"] == 4 and report["mills_needed"] == 24 and report["irrigation_channels"] == 0
    assert "2 granaries hold about 800 t" in result["summary"] and "not measured yields" in result["summary"]
    # Drawn last, on free ground: every feature before them is as it was.
    assert result["last"] and result["clashes"] == []
    # A river turns a watermill; a temperate town waters its fields from the sky.
    assert result["riverMills"] >= 1 and result["riverWindmills"] == 0 and result["wetChannels"] == 0
    assert result["smallFood"] == 0


def test_a_dry_land_waters_its_farms_along_their_lanes_and_edits_are_counted():
    result = worker(WATER + """
import {isDry} from './web/cartovox-settlement-food.js';
const town=structuredClone(recipe);town.settlement.population=3000;town.seed=21;town.settlement.biome='desert';town.settlement.walls=false;town.waterSystem=water('river');
const out=await generate(town),scene=out.semantic,meta=out.source.geojson.metadata;
const channels=scene.features.filter(f=>f.properties.kind==='channel');
const waters=scene.features.filter(f=>f.properties.kind==='water').map(f=>f.geometry.coordinates[0]);
const startsInWater=channels.every(c=>waters.some(poly=>poly.some(q=>q[0]===c.geometry.coordinates[0][0]&&q[1]===c.geometry.coordinates[0][1])));
const homes=scene.features.filter(f=>['house','shanty','temple','hall','granary','windmill','watermill'].includes(f.properties.kind)).map(f=>f.geometry.coordinates[0]);
const cross=(p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
const meets=(a,b,c,d)=>cross(a,b,c)*cross(a,b,d)<0&&cross(c,d,a)*cross(c,d,b)<0;
const hits=c=>c.geometry.coordinates.slice(1).some((q,i)=>homes.some(ringPts=>ringPts.slice(1).some((r,j)=>meets(c.geometry.coordinates[i],q,ringPts[j],r))));
const edited=structuredClone(scene);edited.features=edited.features.filter(f=>f.properties.kind!=='granary');
const after=await call('edit-scene',{scene:edited,metadata:meta});
const wet=structuredClone(recipe);wet.worldContext={evidence:{precip_annual:1200}};wet.settlement.biome='desert';
const dry=structuredClone(recipe);dry.worldContext={evidence:{precip_annual:300}};
console.log(JSON.stringify({dry:meta.food.dry,channels:channels.length,farms:meta.food.irrigated_farms,startsInWater,
  clear:!channels.some(hits),
  rainy:isDry(wet),arid:isDry(dry),afterGranaries:after.source.geojson.metadata.food.granaries,afterMonths:after.source.geojson.metadata.food.months_stored}));
""")
    assert result["dry"] is True and 0 < result["channels"] <= 16 and result["farms"] == result["channels"]
    assert result["startsInWater"] and result["clear"]
    # No channel runs through a building.
    # Rain measured by the world outweighs the landscape's name.
    assert result["rainy"] is False and result["arid"] is True
    assert result["afterGranaries"] == 0 and result["afterMonths"] == 0
