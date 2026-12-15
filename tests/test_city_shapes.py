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


def test_a_town_on_a_drawn_coast_near_its_middle_steps_inland_and_houses_everyone():
    """The quick town's coast and cliff-top sites put the shore about 90 m from the
    town's middle. A drawn shore could only pull a town toward it, so every wider plan
    fell half into the sea and a market town of 3,000 stopped at 1,615 to 2,231."""
    result = run("""
const editor=await import('./web/city-editor.js');
const {siteEditsFor}=await import('./web/city-tools-sites.js');
const rows=[];
for(const [id,people,seed] of [['coast',3000,7],['coast',800,42],['cliff-top',800,7],['island',8000,7]]){
 const recipe={version:1,engine:'auto',seed,settlement:{name:'Shore',population:people,temple:true,plaza:true,port:true}};
 const sheet=editor.blankGround(people);
 const made=await city.generateCity({version:1,recipe,terrain:{meta:sheet.meta,height:sheet.height,water:sheet.water},
  intent:{terrainEdits:siteEditsFor(recipe,id)}});
 rows.push({id,people,placed:made.header.population.placed,wet:made.terrain.isWet([0,0])});
}
out(rows);
""")
    for row in result:
        assert row['placed'] >= .97 * row['people'] and not row['wet'], row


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
assert.equal(scorePattern(ward,{slope:.2,water:.4,valleyAxis:0}),'contour');
assert.equal(scorePattern(ward,{style:'grid',water:.4}),'grid');
assert.equal(scorePattern({type:'market'},{bearings:[0,1,2]}),'radial');
assert.equal(scorePattern({type:'market'},{bearings:[0]}),'organic');
assert.notEqual(scorePattern({...ward,allowGrid:false},{}),'grid');
out({});
""")


def test_town_approach_turns_around_a_lake_on_the_way_to_market():
    run("""
const {approachLines}=await import('./web/cartovox-settlement-plan.js');
const lake={id:'lake',kind:'lake',polygon:[[45,-20],[90,-20],[90,20],[45,20]]};
const field=terrain.flatField({extent:[-160,-160,320,320],cellM:4,water:[lake]});
const [road]=approachLines([90],100,155,[{pt:[0,0]}],()=>.5,field);
assert.deepEqual(road.pts[0],[155,0]);
assert.deepEqual(road.pts.at(-1),[0,0]);
for(let i=1;i<road.pts.length;i++){
 assert.ok(Number.isFinite(field.cost(road.pts[i-1],road.pts[i])),JSON.stringify(road));
}
out({});
""")


def test_coast_town_has_a_sheltered_basin_with_working_piers():
    run("""
const input=inputFor(3000,{waterSystem:{version:1,basis:'authored',surface:'coast',bearingDeg:30}});
const g=await city.generateCity(input),[h]=g.header.plan.harbours;
const field=terrain.fieldFromDocument(g.header.terrain,g.terrainFiles.height,g.terrainFiles.water);
assert.equal(h.moles.length,2);
assert.equal(h.piers.length,4);
assert.deepEqual(h.light,h.moles[0].at(-1));
assert.ok(field.isWet(h.point));
for(const line of [...h.moles,...h.piers])for(let j=1;j<line.length;j++){
 const a=line[j-1],b=line[j];
 for(let i=0;i<=20;i++)assert.ok(field.isWet(a.map((v,k)=>v+(b[k]-v)*i/20)));
}
const {site}=await import('./web/cartovox-city-sites.js');
for(const sea of ['water','lava','ice']){
 const intent={terrainEdits:site('coast',{sea}).terrainEdits};
 const coast=await city.generateCity({...inputFor(3000),intent});
 assert.equal(coast.header.plan.harbours.length,sea==='water'?1:0);
}
out({});
""")


def test_standalone_keep_grows_with_its_garrison():
    run("""
const {castleCity,castleRecipe,castleParts}=await import('./web/city-castle.js');
let last=0;
for(const people of [10,100,500,1000]){
 const recipe=castleRecipe(recipeFor(people),{style:'keep',moat:'dry'});
 const made=await castleCity({recipe});
 const walls=made.header.plan.walls.flatMap(w=>w.line);
 const span=Math.max(...walls.map(p=>p[0]))-Math.min(...walls.map(p=>p[0]));
 assert.ok(span>last,[people,span,last]);
 const parts=castleParts(made.header);
 delete made.header.plan.castle.scale;
 const original=castleParts(made.header);
 if(people===1000)assert.deepEqual(parts,original);
 else assert.notDeepEqual(parts,original);
 last=span;
}
out({});
""")


def test_outer_wall_stays_within_a_patrol_lane_of_the_built_town():
    run("""
const {readCity}=await import('./tests/fixtures/city-shapes/engine.mjs');
const {distToSegment}=await import('./web/cartovox-settlement-geom.js');
for(let seed=0;seed<10;seed++){
 const recipe=recipeFor(30000,{seed});
 recipe.settlement.walls=true;
 const made=await city.generateCity({version:1,recipe});
 const {buildings}=readCity({centre:[0,0]},made);
 const {ring}=made.header.plan.walls.find(w=>w.ring&&!w.citadel);
 // Sample along each run, rather than just at towers. Even a clear stretch
 // of field at mid-span counts against the mean.
 let sum=0,count=0;
 for(let i=0;i<ring.length;i++){
  const [x,y]=ring[i],[u,v]=ring[(i+1)%ring.length],steps=Math.ceil(Math.hypot(x-u,y-v)/12);
  for(let k=0;k<steps;k++){
   const p=[x+(u-x)*k/steps,y+(v-y)*k/steps];
   let gap=Infinity;
   for(const {ring:b} of buildings){
    for(let j=0;j<b.length;j++)gap=Math.min(gap,distToSegment(p,b[j],b[(j+1)%b.length]));
   }
   sum+=gap;count++;
  }
 }
 assert.ok(sum/count<=25,JSON.stringify({seed,gap:sum/count}));
}
out({});
""")
