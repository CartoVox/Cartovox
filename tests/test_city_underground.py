"""The level beneath a city (web/cartovox-city-underground.js): sewers that only fall towards
their outfalls, cisterns, catacombs and tunnels, the same for the same city every time."""
from city_node import run

UNDERGROUND = """
const ug=await import('./web/cartovox-city-underground.js');
const river={waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30,riverWidthM:60}};
"""


def test_sewers_fall_to_outfalls_on_the_water_and_every_run_reaches_one():
    result = run(UNDERGROUND + """
const town=await city.generateCity(inputFor(3000,river));
const u=ug.planUnderground(town);
const outs=new Set(u.outfalls.map(o=>o.id));
// Every run ends at a junction with another run or at its outfall, whose floor is lowest.
const ends=u.sewers.map(s=>s.points.at(-1).join(','));
const starts=new Set(u.sewers.flatMap(s=>s.points.slice(0,-1).map(p=>p.join(','))));
const mouths=new Set(u.outfalls.map(o=>o.point.join(',')));
out({falls:ug.sewersFall(u),runs:u.sewers.length,into:[...new Set(u.outfalls.map(o=>o.into))],
 named:u.sewers.every(s=>outs.has(s.outfall)),ends:ends.every(e=>starts.has(e)||mouths.has(e)),
 below:u.sewers.every(s=>s.inverts.every(z=>z<=0-ug.MIN_COVER_M+1e-6)),
 lowest:u.outfalls.every(o=>u.sewers.filter(s=>s.outfall===o.id).every(s=>s.inverts.every(z=>z>=o.invert-1e-6))),
 stats:u.stats,parts:[u.cisterns.length,u.catacombs.length]});
""")
    assert result['falls'] and result['runs'] > 3 and result['named'] and result['ends']
    assert result['into'] == ['river']
    assert result['below'] and result['lowest']
    assert result['stats']['sewer_m'] > 500 and result['stats']['manholes'] > 0
    assert result['parts'][0] >= 1 and result['parts'][1] >= 1


def test_a_dry_town_drains_to_ditches_and_the_level_is_deterministic():
    result = run(UNDERGROUND + """
const a=await city.generateCity(inputFor(8000));
const b=await city.generateCity(inputFor(8000));
const u=ug.planUnderground(a),v=ug.planUnderground(b);
const fresh=ug.undergroundFresh({...a.header,underground:u});
const other=await city.generateCity({version:1,recipe:{...recipeFor(8000),seed:7}});
out({same:JSON.stringify(u)===JSON.stringify(v),into:[...new Set(u.outfalls.map(o=>o.into))],falls:ug.sewersFall(u),fresh,
 differs:ug.undergroundKey(other.header)!==u.plan_key,stale:!ug.undergroundFresh({...other.header,underground:u})});
""")
    assert result['same'] and result['falls'] and result['fresh']
    assert result['into'] == ['ditch']
    assert result['differs'] and result['stale']


def test_hidden_parts_are_left_out_with_their_ways_down():
    result = run(UNDERGROUND + """
const town=await city.generateCity(inputFor(3000,river));
const u=ug.planUnderground(town);
const shown=ug.shownUnderground(u,new Set(['sewers','catacombs']));
out({sewers:shown.sewers.length,outfalls:shown.outfalls.length,catacombs:shown.catacombs.length,cisterns:shown.cisterns.length,
 links:[...new Set(shown.links.map(l=>l.part))].sort()});
""")
    assert result['sewers'] == 0 and result['outfalls'] == 0 and result['catacombs'] == 0
    assert result['cisterns'] >= 1 and 'sewers' not in result['links'] and 'catacombs' not in result['links']


def test_opposite_banks_can_drain_within_the_usual_outlet_spacing():
    run(UNDERGROUND + """
for(const riverWidthM of [22,60]){
 const input=inputFor(3000,{waterSystem:{...river.waterSystem,riverWidthM}});
 const town=await city.generateCity(input),split=ug.planUnderground(town);
 const whole=ug.planUnderground(await wholeTown(input));
 assert.deepEqual(split.outfalls,whole.outfalls);
 assert.ok(ug.sewersFall(split));
 for(const outlet of split.outfalls){
  assert.equal(outlet.into,'river');
  assert.ok(outlet.body);
 }
 const mouths=new Set(split.outfalls.map(o=>o.id));
 assert.ok(split.sewers.every(s=>mouths.has(s.outfall)));
 assert.ok(split.outfalls.some(({point:[x,y]},i)=>split.outfalls.slice(i+1)
  .some(({point:[u,v]})=>Math.hypot(x-u,y-v)<160)));
}
out({});
""")
