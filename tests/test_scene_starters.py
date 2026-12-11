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
 rows.push({id,count:objects.length,kinds:[...new Set(objects.map(x=>x.kind))],names:objects.map(x=>x.name),
   textures:objects.filter(x=>x.texture).map(x=>x.texture),
   windows:objects.filter(x=>x.kind==='window').length,doors:objects.filter(x=>x.kind==='door').length,
   ridges:objects.filter(x=>x.name==='Roof ridge').length,hips:objects.filter(x=>x.name==='Roof hip').length,
   roofFills:[...new Set(objects.filter(x=>/roof, /.test(x.name)).map(x=>x.fill))],
   banners:objects.filter(x=>x.kind==='banner').map(x=>x.fill)});
}
out(rows);
""")
    by = {row['id']: row for row in result}
    # The starters are lived-in places now: city-plan roofs, doors, windows,
    # textured ground and the props a scene needs to read at a glance.
    assert by['tavern']['count'] >= 80 and {'polygon', 'path', 'window', 'door', 'campfire', 'wagon'} <= set(by['tavern']['kinds'])
    assert by['tavern']['doors'] >= 4 and by['tavern']['windows'] >= 8
    assert by['tavern']['ridges'] >= 4 and by['tavern']['hips'] >= 8 and len(by['tavern']['roofFills']) >= 2
    assert all(any(name.startswith(label) for name in by['tavern']['names']) for label in ('Tavern', 'Stable', 'Smithy', 'Houses'))
    assert {'scene-texture-grass', 'scene-texture-cobbles'} <= set(by['tavern']['textures'])
    assert by['market']['count'] >= 80 and {'polygon', 'path', 'market_stall', 'well', 'window', 'door'} <= set(by['market']['kinds'])
    assert by['market']['doors'] >= 6 and by['market']['windows'] >= 10
    assert by['market']['ridges'] >= 6 and len(by['market']['roofFills']) >= 2
    assert {'scene-texture-dirt', 'scene-texture-flagstones'} <= set(by['market']['textures'])
    assert by['gate']['count'] >= 40 and {'polygon', 'path', 'castle', 'tent_top', 'campfire', 'door'} <= set(by['gate']['kinds'])
    assert by['gate']['doors'] >= 3 and by['gate']['windows'] >= 4
    assert {'scene-texture-grass', 'scene-texture-cobbles'} <= set(by['gate']['textures'])
    assert by['harbour']['count'] >= 70 and {'polygon', 'path', 'ship', 'window', 'door', 'pillar'} <= set(by['harbour']['kinds'])
    assert by['harbour']['doors'] >= 4 and by['harbour']['windows'] >= 8
    assert by['harbour']['ridges'] >= 4 and len(by['harbour']['roofFills']) >= 2
    assert {'Quay edge', 'Mooring line', 'Gangplank', 'Quay piling', 'Crane jib', 'Drying net'} <= set(by['harbour']['names'])
    assert any(name.startswith('Warehouse') for name in by['harbour']['names']) and any(name.startswith('Harbour office') for name in by['harbour']['names'])
    assert {'scene-texture-water', 'scene-texture-cobbles', 'scene-texture-flagstones'} <= set(by['harbour']['textures'])
    assert by['battlefield']['count'] >= 45 and {'path', 'tent_top', 'campfire', 'standing_stone', 'banner'} <= set(by['battlefield']['kinds'])
    assert {'Ford stream', 'Stream bank', 'Churned ground', 'Low rise'} <= set(by['battlefield']['names'])
    assert {'scene-texture-grass', 'scene-texture-dirt'} <= set(by['battlefield']['textures'])
    assert by['battlefield']['banners'].count('#8a3b34') >= 4 and by['battlefield']['banners'].count('#35536b') >= 4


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
