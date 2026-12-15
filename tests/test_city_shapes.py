"""The city shape suite through the real engine (docs/design/city-builder-v15.md §4, §8).

Each fixture in tests/fixtures/city-shapes/ is generated at its own populations (50,000
and 300,000 people) by generateCity on the fixture's ground and drawn edits, and held to
its `checks.engine` rules and the invariants every city keeps
(tests/fixtures/city-shapes/engine.mjs). The million-person runs are a bench:
``node tools/city_shapes_bench.mjs 1000000``.
"""
import json

import pytest

from city_node import ROOT, run

SHAPES = sorted(p.stem for p in (ROOT / 'tests' / 'fixtures' / 'city-shapes').glob('*.json'))


@pytest.fixture(scope='module')
def results():
    """Every shape at every population it names, in one Node run."""
    rows = run("""
const engine=await import('./tests/fixtures/city-shapes/engine.mjs');
const shapes=await import('./tests/fixtures/city-shapes/shapes.mjs');
const rows=[];
for(const name of shapes.names())for(const population of shapes.load(name).populations){
 const r=await engine.runShape(name,population);
 rows.push({shape:name,population,failures:r.failures,metrics:r.metrics});
}
out(rows);
""", timeout=600)
    return {(row['shape'], row['population']): row for row in rows}


def test_the_suite_covers_every_shape(results):
    assert SHAPES == ['cliff-harbour', 'confluence', 'crescent-bay', 'delta', 'island', 'lake-causeway', 'peninsula', 'valley']
    assert {shape for shape, _ in results} == set(SHAPES)
    assert {population for _, population in results} == {50000, 300000}


@pytest.mark.parametrize('shape', SHAPES)
@pytest.mark.parametrize('population', [50000, 300000])
def test_every_shape_passes_its_engine_rules(results, shape, population):
    row = results[(shape, population)]
    assert row['failures'] == [], json.dumps(row['metrics'])
    metrics = row['metrics']
    # No trial collapses; nothing in the water; nothing unterraced past the slope limit.
    assert metrics['buildings'] > 1000
    assert metrics['wet_buildings'] == metrics['wet_blocks'] == metrics['steep_buildings'] == 0


def test_the_shapes_use_the_ground_as_drawn(results):
    """The particular joins: a causeway, stairs to the shelf, bridges to every island."""
    lake = results[('lake-causeway', 300000)]['metrics']
    assert lake['causeways'] >= 1 and lake['centre_on_island'] and lake['island_filled_share'] >= .9
    cliff = results[('cliff-harbour', 300000)]['metrics']
    assert cliff['below_cliff'] > 0 and cliff['stairs'] >= 1 and cliff['streets_up_the_cliff'] == 0 and cliff['harbours'] >= 1
    delta = results[('delta', 300000)]['metrics']
    assert delta['landmasses_in_footprint'] >= 2 and delta['landmasses_bridged'] == delta['landmasses_in_footprint']
    bay = results[('crescent-bay', 50000)]['metrics']
    assert bay['bay_shore_fronted_share'] >= .6 and bay['harbours'] >= 1
    assert results[('island', 50000)]['metrics']['quay_m'] > 0
    assert results[('peninsula', 50000)]['metrics']['on_spit_share'] >= .9
    assert 'hilltop' not in results[('valley', 300000)]['metrics']['patterns']


@pytest.mark.parametrize('seed,hill_before,valley_before', [(42, .617, .723), (27, .622, .693), (71, .634, .723)])
def test_drawn_hill_and_valley_streets_follow_the_contours(seed, hill_before, valley_before):
    # Same line and hill on 67075d46a, before the town read the field's summit and valley axis.
    rows = run(f"const seed={seed};" + """
const {readCity,contourAlignment}=await import('./tests/fixtures/city-shapes/engine.mjs');
const result=[];
for(const edit of [{op:'raise',centre:[0,0]},{op:'valley',line:[[-950,-490],[950,490]]}]){
 const made=await city.generateCity({...inputFor(3000,{seed}),intent:{terrainEdits:[{...edit,radius:400,amount_m:40}]}});
 const cityView=readCity({centre:[0,0]},made);
 const span=(x,y)=>{
  const points=cityView.buildings.map(b=>b.centre[0]*x+b.centre[1]*y);
  return Math.max(...points)-Math.min(...points);
 };
 result.push({...contourAlignment(made.terrain,cityView.segments),count:cityView.buildings.length,
  pattern:made.header.plan.districts[0].pattern,aspect:span(950,490)/span(-490,950)});
}
out(result);
""")
    hill, valley = rows
    assert all(r['count'] > 300 and r['sloping_segments'] > 40 for r in rows), rows
    assert hill['pattern'] == 'hilltop' and hill['contour_alignment'] >= hill_before + .15, hill
    assert valley['pattern'] == 'linear' and valley['aspect'] > 2, valley
    assert valley['contour_alignment'] >= valley_before + .15, valley


def test_the_market_stands_on_the_drawn_summit_off_centre():
    run("""
const {fieldTerrain}=await import('./web/cartovox-settlement-terrain.js');
const {applyTerrainEdits}=await import('./web/cartovox-city-terrain-edit.js');
const {hillStreetPlan}=await import('./web/cartovox-settlement-plan.js');
const centre=[72,45];
const ground=applyTerrainEdits(terrain.flatField({extent:[-500,-500,1000,1000],cellM:5}),
 [{op:'raise',centre,radius:400,amount_m:40}]);
const {hill_m,summit,prominence}=fieldTerrain(ground);
assert.ok(hill_m>0&&prominence>8);
assert.ok(Math.hypot(summit[0]-72,summit[1]-45)<12);
const layout=hillStreetPlan(200,()=>.4,{people:3000,summit});
assert.deepEqual(layout.anchors.find(a=>a.kind==='market').pt,summit);
out({});
""")


def test_unplanned_towns_have_no_lottery_grid_and_flat_outskirts_can_be_planned():
    run("""
const {chooseArchetype}=await import('./web/cartovox-settlement-plan.js');
const {streams}=await import('./web/cartovox-settlement-rng.js');
const {autoPattern}=await import('./web/cartovox-city-districts.js');
const d={cells:[0,1,2,3],era:2,id:'outer',slope:.031};
const ward=(recipe,slope)=>autoPattern('residential',d,[0,1,2],recipe,{slope});
for(const population of [50,400,1500,3000])for(let seed=0;seed<200;seed++){
 const recipe={seed,settlement:{population}};
 assert.notEqual(chooseArchetype(recipe,streams(seed).stream('plan.archetype')),'grid');
 assert.notEqual(ward(recipe,[0,.01,.03,.04]),'grid');
 assert.equal(ward(recipe,[0,.01,.02,.094])==='grid',population>=3000);
 assert.equal(ward({...recipe,layout:'grid'},[0,.03,.04,.05]),'grid');
}
out({});
""")


def test_town_sites_are_repeatable_editable_sheets_with_a_dry_centre():
    run("""
const {site,SITES}=await import('./web/cartovox-city-sites.js');
const {applyTerrainEdits}=await import('./web/cartovox-city-terrain-edit.js');
const base=terrain.flatField({extent:[-1500,-1500,3000,3000],cellM:15});
assert.equal(new Set(SITES).size,21);
assert.throws(()=>site("island",{extentM:0}),RangeError);
for(const id of SITES){
 const options={seed:42,extentM:3000,cellM:15,sea:'lava'};
 const edits=site(id,options).terrainEdits;
 assert.deepEqual(site(id,options).terrainEdits,edits);
 assert.equal(new Set(edits.map(e=>e.id)).size,edits.length);
 const field=applyTerrainEdits(base,JSON.parse(JSON.stringify(edits)));
 assert.ok(!field.isWet([0,0]),id);
 for(const body of field.water)if(body.kind==='sea')assert.equal(body.sea,'lava');
 assert.equal(base.water.length,0);
 assert.equal(site(id,{river:true}).water.river,true);
}
const coast=options=>site('coast',options).terrainEdits[0].polygon;
assert.notDeepEqual(coast({seed:8}),coast({seed:9}));
assert.deepEqual(coast({seaSide:'east'}),coast({}).map(([x,y])=>[y,-x]));
assert.notDeepEqual(coast({roughness:0}),coast({roughness:1}));
out({});
""")


def test_world_site_reshape_keeps_the_original_ground_and_world_reference():
    run("""
const editor=await import('./web/city-editor.js');
const {siteCommand}=await import('./web/city-tools-sites.js');
const recipe=recipeFor(3000);
const base=editor.blankGround(3000,13);
const reference={world_id:'w1',place_id:'town1'};
const initial=await city.generateCity({version:1,recipe,site:reference,terrain:base});
const original=initial.terrainFiles.height.slice();
const {doc:changed,inverse}=await editor.applyCommand(initial,siteCommand(initial.header,'hill',{}));
assert.deepEqual(changed.header.frame.site,reference);
assert.notDeepEqual(changed.terrainFiles.height,original);
assert.deepEqual(initial.terrainFiles.height,original);
const undone=await editor.applyCommand(changed,inverse);
assert.deepEqual(undone.doc.header.frame.site,reference);
assert.deepEqual(undone.doc.terrainFiles.height,original);
out({});
""")


def test_ward_pattern_scores_follow_the_ground_and_approaches():
    run("""
const {scorePattern}=await import('./web/cartovox-city-districts.js');
const ward={type:'residential',late:1,allowGrid:true};
assert.equal(scorePattern(ward,{slope:.12}),'contour');
assert.equal(scorePattern(ward,{slope:.12,valleyAxis:0}),'linear');
assert.equal(scorePattern(ward,{water:.4}),'linear');
assert.equal(scorePattern(ward,{style:'grid',water:.4}),'grid');
assert.equal(scorePattern({type:'market'},{bearings:[0,1,2]}),'radial');
assert.equal(scorePattern({type:'market'},{bearings:[0]}),'organic');
assert.notEqual(scorePattern({...ward,allowGrid:false},{}),'grid');
out({});
""")
