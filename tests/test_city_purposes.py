"""CB1 buildings are assigned once, in frame coordinates, before ward splitting."""
from city_node import run

READ = """
const read=made=>{
 const uses={},trades={};let n=0,people=0;
 for(const raw of made.chunks.values()){
  const c=doc.decodeChunk(raw),b=c.buildings;
  if(!b.count)continue;
  const col=k=>c.extra.find(([key])=>key==='buildings.'+k)?.[2];
  const u=col('use'),t=col('trade'),a=col('anchor'),flags=col('use_flags'),p=col('people');
  assert.equal(u?.length,b.count);
  globalThis.CartoVoxCityUses.validateChunk(c);
  assert.deepEqual(doc.encodeChunk(c),raw);
  for(let i=0;i<b.count;i++){
   n++;people+=p[i];
   assert.equal(a[i],parseInt(doc.buildingPlace(c,i).anchor,16));
   const id=c.enums['buildings.use'][u[i]],trade=c.enums['buildings.trade'][t[i]];
   uses[id]=(uses[id]||0)+1;
   if(trade)trades[trade]=(trades[trade]||0)+1;
   if(flags[i]&8)assert.equal(p[i],0);
  }
 }
 return {uses,trades,n,people,placed:made.header.plan.districts.reduce((sum,d)=>sum+(d.people||0),0)||made.header.population.placed};
};
"""


def test_the_same_premises_keep_their_roles_and_anchors_in_wards():
    result = run(READ + """
const input=inputFor(8000),whole=read(await wholeTown(input)),wards=read(await city.generateCity(input));
assert.deepEqual(whole,wards);
out(wards);
""")
    assert result['uses']['house'] < result['n'] * .75
    assert result['people'] == result['placed']
    assert result['uses']['inn'] == 9 and result['trades']['smith'] == 5
    assert result['uses']['temple'] == 1


def test_a_worlds_roster_is_shared_by_districts_once():
    result = run(READ + """
const services=[{kind:'inns',count:17},{kind:'smiths',count:9},{kind:'temples',count:3}];
const recipe=recipeFor(60000,{worldContext:{version:1,design:{forest_fraction:0,farm_fraction:0},town_roster:{services}}});
out(read(await city.generateCity({version:1,recipe})));
""")
    assert result['uses']['inn'] == 17
    assert result['trades']['smith'] == 9
    assert result['uses']['temple'] == 3
    assert result['people'] == result['placed']


def test_synchronous_worker_tables_match_the_catalogue():
    assert run("""
const m=await import('./web/cartovox-city-purpose.js');
const {BUILDING_USES,TRADES}=globalThis.CartoVoxCityUses;
assert.deepEqual(m.purposes,BUILDING_USES.map(r=>r.id));
assert.deepEqual(m.trades,['',...TRADES]);
for(const [id,[form,roof]] of Object.entries(m.families)){
 const row=BUILDING_USES.find(x=>x.id===id);
 assert.equal(form,row.footprint[0]);
 assert.equal(roof,row.roof);
}
out(true);
""")


def test_supplies_water_and_the_religion_switch_change_actual_buildings():
    rows = run(READ + """
const rows=[];
for(const goods of [['wool'],['timber','iron'],['hides','dyes']]){
 const recipe=recipeFor(8000,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:40}});
 Object.assign(recipe.settlement,{goods,faith:'none',temple:false});
 rows.push(read(await city.generateCity({version:1,recipe})));
}
out(rows);
""")
    wool, timber, hides = rows
    for row in rows:
        assert row['uses']['mill'] and row['uses']['warehouse']
        assert not row['uses'].keys() & {'temple', 'church', 'shrine', 'chapel', 'abbey'}
    assert hides['uses']['tannery'] and hides['trades']['dyer']
    assert 'tannery' not in wool['uses']
    assert wool['trades']['weaver'] > timber['trades']['weaver']
    assert timber['trades']['carpenter'] > wool['trades']['carpenter']
    assert timber['trades']['smith'] == wool['trades']['smith'] + 1
