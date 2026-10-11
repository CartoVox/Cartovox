"""Illustrated settlement composition preserves geometric and storage contracts."""
import json
from test_settlement_generator import worker


def test_large_city_has_connected_distinct_quarters_and_editable_precincts():
    worker("""
import {planTown} from './web/cartovox-settlement-town.js';
import {eulerCheck} from './web/cartovox-settlement-faces.js';
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
Object.assign(recipe.settlement,{population:18000,capital:true,citadel:true,trade:true});
const first=await generate(),second=await generate();
assert.equal(first.source.svg,second.source.svg);
assert.equal(first.diagnostics.metadata.town.archetype,'boroughs');
assert.equal(first.diagnostics.metadata.town.centres.length,3);
const scene=first.semantic,plan=planTown(recipe);
assert.equal(plan.graph.components().count,1);
assert.deepEqual(eulerCheck(plan.graph,plan.faces),[]);
assert.equal(new Set(scene.features.filter(f=>f.properties.district).map(f=>f.properties.district)).size,3);
assert.equal(navigabilityReport(scene).crossings.length,0);
const yards=scene.features.filter(f=>f.properties.role==='civic-precinct');
assert.ok(yards.length>=2);
const ids=new Set(scene.features.map(f=>f.id));
assert.ok(yards.every(f=>ids.has(f.properties.precinct_for)));
const model=new SettlementEdits(scene),yard=yards[0],before=JSON.stringify(yard.geometry);
model.propose({action:'transform',id:yard.id,dx:10,dy:5}).commit();
assert.notEqual(JSON.stringify(model.scene.features.find(f=>f.id===yard.id).geometry),before);
model.undo().commit();assert.equal(JSON.stringify(model.scene.features.find(f=>f.id===yard.id).geometry),before);
const house=scene.features.find(f=>f.properties.kind==='house'&&f.properties.roof);
const original=JSON.stringify(house),ranges=house.properties.roof.ranges;
model.proposeMany({action:'transform-many',ids:[house.id],dx:25,dy:-10}).commit();
const moved=model.scene.features.find(f=>f.id===house.id);
assert.deepEqual(moved.properties.roof.ranges.map(r=>[r.cx,r.cy]),ranges.map(r=>[r.cx+25,r.cy-10]));
model.undo().commit();assert.equal(JSON.stringify(model.scene.features.find(f=>f.id===house.id)),original);
""")


def test_large_harbour_keeps_its_waterfront_and_compact_source():
    source=worker("""
Object.assign(recipe.settlement,{population:60000,port:true,oceanBearing:90,capital:true,citadel:true});
recipe.palette='adventure';
const result=await generate();
assert.equal(result.diagnostics.metadata.town.archetype,'harbour');
assert.ok(result.diagnostics.metadata.building_capacity.placed>=6000);
assert.ok(result.semantic.features.some(f=>f.properties.kind==='dock'));
assert.ok(result.source.svg.includes('data-wall-depth'));
assert.ok(result.source.svg.includes('data-roof-elevation'));
console.log(JSON.stringify(result.source));
""")
    from world.settlement_source import clean
    assert clean(source)==source


def test_zoom_and_tiles_restore_detail_without_changing_source_or_geometry():
    worker("""
import {tile} from './web/cartovox-settlement-io.js';
import {renderScene} from './web/cartovox-settlement.js';
Object.assign(recipe.settlement,{population:90000,capital:true});
const result=await generate(),saved=JSON.stringify(result);
const house=result.semantic.features.find(f=>f.properties.roof&&f.properties.kind==='house');
const pts=house.geometry.coordinates[0],cx=pts.reduce((s,p)=>s+p[0],0)/pts.length,cy=pts.reduce((s,p)=>s+p[1],0)/pts.length;
const detailed=renderScene(result.semantic,{detailViewport:[cx-30,cy-30,60,60]});
assert.notEqual(detailed,result.source.svg);
assert.ok(detailed.includes('data-roof-elevation'));
const bounds=result.semantic.bounds,z=5,edge=bounds.width/2**z;
const x=Math.max(0,Math.min(31,Math.floor((cx-bounds.x)/edge))),y=Math.max(0,Math.min(31,Math.floor((cy-bounds.y)/edge)));
const zoom=tile(result.source,z,x,y,result.semantic);
assert.ok(zoom.svg.includes('data-map-feature="'+house.id+'"'));
assert.ok(zoom.svg.includes('data-roof-elevation'));
assert.ok(zoom.svg.length<result.source.svg.length);
assert.equal(JSON.stringify(result),saved);
assert.throws(()=>renderScene(result.semantic,{detailViewport:[0,0,-1,10]}),/positive rectangle/);
""")


def test_capital_quarters_partition_the_ground_and_keep_world_context():
    from tests.test_city_plans import _site,_fields
    from world.city_plans import plan_city,terrain_context
    from world.city_fabric import polygon_area
    fields,at=_fields(coast=False,river=False)
    site=_site(port=False,**at)
    plan=plan_city(site,terrain_context(site,fields),seed=42)
    assert len(plan['districts'])==3
    assert abs(sum(polygon_area(d['polygon']) for d in plan['districts'])-polygon_area(plan['walls']))<1e-9
    assert len({d['pattern'] for d in plan['districts']})==3
    assert plan['name']==site['name'] and plan['government']==site['government']
    assert plan['regional_port'] is False and plan['river'] is None
    assert json.dumps(plan,allow_nan=False)


def test_quarter_and_harbour_cohort_keeps_streets_clear_of_buildings():
    worker("""
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
for(const seed of [1,7,42,61,137])for(const setting of ['inland','river','harbour']){
 const input=structuredClone(recipe);input.seed=seed;
 Object.assign(input.settlement,{population:setting==='harbour'?60000:18000,port:setting==='harbour',capital:true,citadel:true});
 if(setting==='harbour')input.settlement.oceanBearing=90;
 if(setting==='river')input.waterSystem={version:1,surface:'river',riverWidthM:50,riverForm:'meandering'};
 const result=await generate(input),report=navigabilityReport(result.semantic);
 assert.deepEqual(report.crossings,[],`${setting} seed ${seed}: street through a building`);
 assert.ok(result.diagnostics.metadata.building_capacity.placed>0);
 assert.ok(result.source.svg.length+JSON.stringify(result.source.geojson).length<48*1024*1024);
}
""")
