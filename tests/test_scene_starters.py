"""Scene Studio's ready-made first scenes: tavern, market, castle, harbour and battlefield."""
from city_node import run


def test_each_ready_made_scene_lays_its_key_pieces():
    result = run("""
const tools=(await import('./web/render-scenes.js')).default;
const defaults={kind:'mountain',name:'Mountain',x:50,y:50,size:2,aspect:1,angle:0,flip:false,opacity:1,
 visible:true,locked:false,stroke:'#493d30',fill:'#eee0bb',width:1.5,points:[],asset:'',texture:'',group:'',
 group_path:[],group_names:[],layer:'base',dash:'solid',cap:'auto',join:'round',door_state:'closed',shadow:0,
 shadow_blur:2,shadow_x:3,shadow_y:3,shadow_color:'#000000',blur:0,blend:'normal',masks:[],handles:[],height:0};
const rows=[];
for(const id of ['tavern','market','gate','harbour','battlefield']){
 const objects=tools.layout(id,defaults,2);
 rows.push({id,count:objects.length,kinds:[...new Set(objects.map(x=>x.kind))],names:objects.map(x=>x.name)});
}
out(rows);
""")
    by = {row['id']: row for row in result}
    assert by['tavern']['count'] >= 20 and {'path', 'house_roof', 'brazier', 'chair'} <= set(by['tavern']['kinds'])
    assert by['market']['count'] >= 15 and {'rectangle', 'market_stall', 'well', 'palm_canopy'} <= set(by['market']['kinds'])
    assert by['gate']['count'] >= 10 and {'line', 'castle', 'banner'} <= set(by['gate']['kinds'])
    assert by['harbour']['count'] >= 12 and {'rectangle', 'path', 'ship', 'house_roof'} <= set(by['harbour']['kinds'])
    assert by['battlefield']['count'] >= 15 and {'tent_top', 'campfire', 'standing_stone'} <= set(by['battlefield']['kinds'])


def test_a_scene_relief_layer_can_be_saved_in_a_standalone_scene():
    from world.scene_projects import require_local
    require_local({'layers': ['scene', 'objects', 'scene_relief'], 'appearance': {'scene': {'space': 'local'}}})


def test_a_city_scene_keeps_the_citys_style_roofs_and_squares():
    result = run("""
const made=await city.generateCity({version:1,recipe:recipeFor(3000,{cityStyle:'star-fort'})});
const sheet=await import('./web/city-sheet.js');
const [x,y,w,h]=made.header.frame.extent,source=sheet.settlementSource(made,[x,y,x+w,y+h],{});
const features=source.geojson.features;
out({style:source.geojson.metadata.cartovox_generator.recipe.cityStyle,
 roofs:features.filter(f=>f.properties?.roof?.ranges?.length).length,
 squares:features.filter(f=>f.properties?.kind==='market'||f.properties?.role==='market-place').length,
 buildings:features.filter(f=>f.properties?.kind==='house').length});
""", timeout=300)
    assert result['style'] == 'star-fort'
    assert result['buildings'] > 100 and result['roofs'] > 0 and result['squares'] > 0, result
