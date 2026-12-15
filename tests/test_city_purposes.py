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


def test_author_use_replans_with_the_place_and_exports_from_its_chunk():
    assert run("""
const tiles=await import('./web/cartovox-city-tiles.js');
const city0=await city.generateCity(inputFor(60000));
const d=city0.header.plan.districts.find(d=>d.counts.buildings>100);
const b=doc.decodeChunk(city0.chunks.get(d.id)),i=3;
const key=doc.buildingPlace(b,i).anchor,id=doc.featureId(d.id,'buildings',b.buildings.serial[i]);
const edit=await commands.apply(city0,{type:'building-use',id,use:'workshop',trade:'smith'});
const undo=await commands.apply(edit.doc,edit.inverse);
assert.deepEqual(undo.doc.chunks.get(d.id),city0.chunks.get(d.id));
const again=await commands.apply(edit.doc,{type:'regenerate-district',district:d.id,seed:d.seed});
for(const made of [edit.doc,again.doc]){
 const row=made.header.author.buildings[key];
 assert.equal(row.trade,'smith');
 const view=tiles.loadDocView(made.header,{terrain:made.terrainFiles,chunks:Object.fromEntries(made.chunks)});
 const [x,y]=row.at,box=[x-15,y-15,x+15,y+15];
 const props=tiles.areaFeatures(view,box).features.find(f=>f.properties.id===id).properties;
 assert.equal(props.use,'workshop');assert.equal(props.trade,'smith');assert.ok(Number.isInteger(props.people));
 const style={filter:'trade:smith',colours:{workshop:'#b78239'}};
 const {ops}=tiles.opsForBox({...view,purpose:style},box,.25,'plan');
 assert.ok(ops.some(op=>op.purpose&&op.fill==='#b78239'));
 const svg=await tiles.areaSvg({...view,purpose:style},{area:box,width:512,height:512,style:'plan'});
 assert.match(svg,/#b78239/);
}
out(true);
""")


def test_earlier_wards_gain_uses_once_on_their_original_footprints():
    assert run("""
const {upgradeUses}=await import('./web/cartovox-city-legacy-uses.js');
const {header,chunks,terrainFiles}=await city.generateCity(inputFor(8000));
for(const [id,raw] of chunks){
 const c=doc.decodeChunk(raw);
 c.extra=c.extra.filter(([k])=>!['buildings.use','buildings.trade','buildings.people','buildings.anchor','buildings.use_flags'].includes(k));
 delete c.enums['buildings.use'];delete c.enums['buildings.trade'];
 chunks.set(id,doc.encodeChunk(c));
}
const input={header,chunks,names:{},water:terrainFiles.water.bodies};
const next=await upgradeUses(input);
assert.ok(next.length);
for(const d of next){
 const old=doc.decodeChunk(chunks.get(d.id)),fresh=doc.decodeChunk(d.bytes);
 assert.deepEqual(fresh.buildings,old.buildings);
 assert.equal(await doc.sha256Hex(d.bytes),d.sha256);
 globalThis.CartoVoxCityUses.validateChunk(fresh);
 chunks.set(d.id,d.bytes);
}
assert.equal((await upgradeUses(input)).length,0);
out(true);
""")


def test_floor_plan_and_street_links_follow_the_building_without_freezing_its_use():
    assert run("""
const {applyCommand}=await import('./web/city-editor.js');
const {settlementSource}=await import('./web/city-sheet.js');
const town=await city.generateCity(inputFor(60000));
const ward=town.header.plan.districts.find(d=>d.counts.buildings>100);
const chunk=doc.decodeChunk(town.chunks.get(ward.id)), i=3;
const place=doc.buildingPlace(chunk,i), id=doc.featureId(ward.id,'buildings',chunk.buildings.serial[i]);
const [x,y]=place.at, plans='scene_'+'1'.repeat(32),street='scene_'+'2'.repeat(32);
const link=(slot,scene)=>({type:'building.scene',place,slot,scene});
const edit=await applyCommand(town,link('plans',plans));
assert.deepEqual((await applyCommand(edit.doc,edit.inverse)).doc.header,town.header);
assert.strictEqual(edit.doc.chunks,town.chunks);
const both=await applyCommand(edit.doc,link('street',street));
const again=await commands.apply(both.doc,{type:'regenerate-district',district:ward.id,seed:ward.seed});
const row=again.doc.header.author.buildings[place.anchor];
assert.deepEqual(row,{at:place.at,scenes:{plans,street}});
const src=settlementSource(again.doc,[x-15,y-15,x+15,y+15]);
const props=src.geojson.features.find(f=>f.properties.anchor===place.anchor).properties;
assert.equal(props.anchor,place.anchor);
assert.equal(props.cellar,!!(chunk.extra.find(([k])=>k==='buildings.use_flags')[2][i]&2));
await assert.rejects(applyCommand(town,link('plans','bad-id')));
out(true);
""")
