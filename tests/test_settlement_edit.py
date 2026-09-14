import json
from test_settlement_generator import worker


def test_all_shapes_are_distinct_and_repeatable():
    worker("""
const results=new Set();
for(const shape of ['organic','rectangular','elongated','twin','round']){
 recipe.shape=shape;const a=await generate(),b=await generate();assert.equal(a.source.svg,b.source.svg);assert.equal(a.source.geojson.metadata.layout_shape,shape);
 results.add(JSON.stringify(a.source.geojson.features.filter(f=>f.properties.kind==='wall')));
}assert.equal(results.size,5);
""")


def test_edit_history_and_worker_exports_use_edited_geometry():
    source=worker("""
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
const generated=await generate(),model=new SettlementEdits(generated.semantic),house=model.scene.features.find(f=>f.properties.kind==='house'),prior=structuredClone(house);
const move=model.propose({action:'transform',id:house.id,dx:20,dy:10,angle:30,scale:1.2});move.commit();
const changed=await call('edit-scene',{scene:model.scene,metadata:generated.source.geojson.metadata});assert.equal(changed.error,undefined);
assert.equal(changed.source.geojson.metadata.authoring.revision,1);assert.notDeepEqual(changed.source.geojson.features.find(f=>f.id===house.id).geometry,prior.geometry);
assert.equal((await call('tile',{z:0,x:0,y:0})).svg.includes('data-map-feature'),true);
model.undo().commit();assert.deepEqual(model.scene.features.find(f=>f.id===house.id),prior);model.redo().commit();
model.propose({action:'properties',id:house.id,properties:{name:'Copper House',showLabel:true,colors:{roof:'#dd2233'},locked:true}}).commit();
assert.throws(()=>model.propose({action:'delete',id:house.id}),/Unlock/);
model.propose({action:'properties',id:house.id,properties:{locked:false}}).commit();
const art=await call('edit-scene',{scene:model.scene,metadata:changed.source.geojson.metadata});assert.equal(art.error,undefined);assert.ok(art.source.svg.includes('Copper House'));
// A planned building's roof is constructed, not stamped, so a colour override
// recolours it directly instead of defining a custom symbol. The contract is that
// the override visibly changes the drawing.
assert.notEqual(art.source.svg,changed.source.svg);
const invalid=structuredClone(model.scene);invalid.features.push(invalid.features[0]);assert.match((await call('edit-scene',{scene:invalid})).error,/unique/);
model.propose({action:'delete',id:house.id}).commit();model.undo().commit();assert.ok(model.scene.features.some(f=>f.id===house.id));
console.log(JSON.stringify(art.source));
""")
    from world.settlement_source import clean
    assert clean(source)==source


def test_world_design_changes_farms_foliage_and_season_without_mutating_snapshot():
    worker("""
recipe.worldContext={version:1,season:'midwinter',source:{world_id:'world_test'},evidence:{is_river:true},design:{forest_fraction:0,farm_fraction:0,orientation_rad:0,season_temperature_c:-10,illustrate_river:false}};
const dry=await generate();assert.equal(dry.semantic.features.filter(f=>f.properties.kind==='field').length,0);
recipe.worldContext.design.farm_fraction=1;recipe.worldContext.design.forest_fraction=1;recipe.worldContext.design.illustrate_river=true;
const rich=await generate();assert.ok(rich.semantic.features.filter(f=>f.properties.kind==='tree').length>dry.semantic.features.filter(f=>f.properties.kind==='tree').length);
assert.ok(rich.semantic.features.some(f=>f.properties.kind==='water'));assert.deepEqual(rich.source.geojson.metadata.cartovox_generator.recipe.worldContext,recipe.worldContext);
""")


def test_theme_edit_is_valid_without_a_preexisting_skin_and_undo_restores_recipe():
    worker("""
import {SettlementEdits} from './web/cartovox-settlement-edit.js';
const generated=await generate(),model=new SettlementEdits(generated.semantic);
model.propose({action:'theme',colors:{land:'#bbaacc'}}).commit();
const painted=await call('edit-scene',{scene:model.scene});assert.equal(painted.error,undefined);assert.ok(painted.source.svg.includes('#bbaacc'));
model.undo().commit();assert.deepEqual(model.scene.recipe,recipe);
""")
