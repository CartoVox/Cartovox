"""TT-4. Measure finished roofs and actual outlines, including the dense rows."""
from city_node import run


def test_all_traditions_shape_the_built_city():
    run(r"""
const {CITY_CULTURES,architecture}=await import('./web/cartovox-city-styles.js');
const {buildingHole}=await import('./web/cartovox-city-art-roofs.js');
const {orientedBox}=await import('./web/cartovox-settlement-geom.js');
assert.equal(CITY_CULTURES.length,15);
for(const {id} of CITY_CULTURES){
 const input=inputFor(8000);input.recipe.settlement.culture=id;
 const g=await city.generateCity(input),cult=architecture(input.recipe);
 let count=0;const counts={roofs:{},footprints:{},materials:{}};
 for(const [key,bytes] of g.chunks){
  if(key==='arterials')continue;
  const c=doc.decodeChunk(bytes),t=c.buildings;
  for(let i=0;i<t.count;i++){
   const r=doc.ringOf(c,'buildings',i),b=orientedBox(r);
   const f=buildingHole(c,i)?.length?'court':r.length===16?'round-hut':r.length===6?'wing':r.length!==4?'other':b.long/b.short>1.85?'long':'rect';
   for(const [obj,name] of [[counts.roofs,c.enums['buildings.roof'][t.roof[i]]],[counts.footprints,f],[counts.materials,c.enums['buildings.material'][t.material[i]]]])obj[name]=(obj[name]||0)+1;
   count++;
  }
 }

 assert.ok(count>400,id);
 assert.equal(g.header.style.palette,'plan~'+id);
 assert.equal(g.header.culture.tongue_id,cult.tongue_hint);
 assert.equal(g.header.intent.landmarks[0].kind,cult.plan.landmark);
 assert.equal(g.header.plan.walls.length>0,cult.forms.walls!=='open');
 for(const family of ['roofs','footprints']){
  const target=cult.forms[family];
  for(const key of new Set([...Object.keys(counts[family]),...Object.keys(target)])){
   const actual=(counts[family][key]||0)/count;
   // Relative error, including rare 10% families. Specialist buildings
   // such as the castle keep can contribute other shapes.
   const tolerance=target[key] ? target[key]*.1 : .05;
   assert.ok(Math.abs(actual-(target[key]||0))<tolerance,[id,family,key,actual,target[key]]);
  }
 }
 for(const key of Object.keys(cult.materials))assert.ok(counts.materials[key.slice(5)]>0,[id,key]);
}
""")


def test_a_world_uses_its_own_names_and_one_tradition_per_people():
    from world.settlement_context import _city_architecture
    from world.looks import ready

    assert _city_architecture({}) is None
    assert _city_architecture({'culture': 'Dwarven hold', 'tongue_id': 'shen'}) == 'dwarven'
    people = {'culture_id': 'folk-4', 'tongue_id': 'qadir'}
    key = _city_architecture(dict(people, realm_id='C1'))
    assert key == _city_architecture(dict(people, realm_id='C2'))
    assert ready()['cultures'][key]['tongue_hint'] == 'qadir'
    run("""
const input=inputFor(8000,{worldContext:{version:1,design:{farm_fraction:0,forest_fraction:0},culture:{people:'River folk',tongue_id:'qadir'}}});
input.recipe.settlement.culture='norse';
const {header}=await city.generateCity(input);
assert.equal(header.culture.people,'River folk');
assert.equal(header.culture.tongue_id,'qadir');
assert.equal(header.culture.architecture,'norse');
const grid=inputFor(8000);
Object.assign(grid.recipe.settlement,{culture:'imperial',targetAreaKm2:1.7});
const town=await city.generateCity(grid);
assert.ok(Math.abs(town.header.plan.area_km2-1.7)<.12);
assert.ok(town.header.plan.walls.length);
""")


def test_a_river_through_the_middle_moves_the_square_and_hall_ashore():
    """A Norse town whose site has a river in the middle was given its hall and
    its square in the river, outside the walls."""
    run("""
const input=inputFor(6300,{settlement:{name:'Saltmere',population:6300,walls:true,culture:'norse',
 coastlineGeometry:[[[-1500,-90],[1500,-90],[1500,50],[-1500,50]]]}});
const {header}=await city.generateCity(input);
const marks=[...header.intent.plazas,...header.intent.landmarks].filter(m=>m.id.startsWith('style-'));
assert.equal(marks.length,2);
for(const m of marks)assert.ok(m.point[1]< -90||m.point[1]>50,JSON.stringify(m));
const [square]=header.plan.squares;
assert.ok(square.ring.every(p=>p[1]< -90||p[1]>50));
// A dry town's are where they always were.
const dry=await city.generateCity(inputFor(6300,{settlement:{name:'Dry',population:6300,walls:true,culture:'norse'}}));
assert.deepEqual(dry.header.intent.plazas[0].point,[0,0]);
""")
