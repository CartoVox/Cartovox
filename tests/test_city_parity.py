"""What Settlement Studio gave city builders, read from a city document (Delta V15): the
city as the settlement maker's features, its illustrated sheet and scene source, a castle
or keep on its own, how it grew, its food and fields, and its water network."""
import math
from xml.etree import ElementTree

import pytest

from city_node import run
from world.city_document import validate_header
from world.map_scene import fitted_scale
from world.settlement_source import clean
from world import scene_interiors

PANELS = """
const sheet=await import('./web/city-sheet.js');
const supply=await import('./web/city-supply.js');
const growth=await import('./web/city-growth.js');
const castle=await import('./web/city-castle.js');
const river=population=>city.generateCity({version:1,recipe:recipeFor(population,{waterSystem:{version:1,basis:'authored',surface:'river',bearingDeg:30}})});
const extentBox=h=>{const [x,y,w,hh]=h.frame.extent;return [x,y,x+w,y+hh];};
"""


def test_the_city_reads_as_settlement_features_and_a_valid_scene_source():
    result = run(PANELS + """
const town=await river(4000),box=extentBox(town.header);
const features=sheet.cityFeatures(town,box,{fields:true});
const kinds={};for(const f of features)kinds[f.properties.kind]=(kinds[f.properties.kind]||0)+1;
const first=cls=>[...town.chunks].some(([id,bytes])=>doc.decodeChunk(bytes)[cls].serial.includes(0)&&ids.has(doc.featureId(id,cls,0)));
// Every building and street of the chunk, by its own id.
const ids=new Set(features.map(f=>f.id));
const source=sheet.settlementSource(town,box,{city:{city_id:'city_'+'0'.repeat(32),viewport:{centre:[0,0],mpp:1}}});
out({kinds,buildings:town.header.stats.buildings,unique:ids.size===features.length,
 hasFirst:first('buildings')&&first('streets'),source,
 limited:(()=>{try{sheet.cityFeatures(town,box,{limit:10});return false;}catch(e){return !!e.tooMuch;}})()});
""")
    kinds = result['kinds']
    # A town's guild hall and its tanyards' works read as a hall and a forge (Delta V16),
    # its coaching inns as inns.
    assert sum(kinds.get(k, 0) for k in ('house', 'temple', 'hall', 'forge', 'inn')) == result['buildings']
    assert kinds['road'] > 50 and kinds['water'] >= 1 and kinds['field'] >= 1
    assert result['unique'] and result['hasFirst'] and result['limited']
    # The scene's source is the settlement maker's interchange, its SVG well formed.
    assert clean(result['source']) == result['source']
    assert result['source']['geojson']['metadata']['city']['viewport'] == {'centre': [0, 0], 'mpp': 1}


def test_a_point_of_the_city_lands_where_scene_interiors_reads_it():
    result = run(PANELS + """
const box=[-130,-90,110,150],square=sheet.squareBox(box),side=square[2]-square[0];
out({side,square,points:[[0,0],[-100,40],[95,-60]].map(p=>({p,at:sheet.scenePercent(p,box,sheet.sceneSheetMetres(side))})),
 sheet:sheet.sceneSheetMetres(side)});
""")
    _scale, sheet_m = fitted_scale(result['side'])
    assert math.isclose(result['sheet'], sheet_m, rel_tol=1e-9)
    x0, y0, x1, y1 = result['square']
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}"></svg>'
    appearance = {'scene': {'canvas': 'square'}, 'reference': {'data': 'x', 'rotation': 0, 'x': 50, 'y': 50,
                  'width': 2048, 'height': 2048, 'width_percent': 100 * result['side'] / sheet_m}}
    for row in result['points']:
        back = scene_interiors._source_point(appearance, {'svg': svg}, *row['at'])
        assert all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(back, row['p'])), row


def test_step_inside_hits_the_saved_outline_even_when_the_centre_is_in_the_yard():
    result = run(PANELS + """
// Saltmere's seven-corner inn, a courtyard, and a centre on a wall.
const rings=[
 [[-.91,-118.52],[-4.32,-112.1],[-11.38,-115.85],[-9.41,-119.57],[-30.6,-130.83],[-29.17,-133.53],[-7.98,-122.27]],
 [[0,0],[16,0],[16,18],[13,18],[13,4],[3,4],[3,18],[0,18]],
 [[0,0],[12,0],[12,6],[6,6],[6,12],[0,12]],
];
const town=await river(4000);
const features=sheet.cityFeatures(town,extentBox(town.header));
for(const f of features)if(f.id.includes(':building:'))rings.push(f.geometry.coordinates[0]);
out(rings.map(ring=>{
 const centre=[0,1].map(k=>{const a=ring.map(p=>p[k]);return (Math.min(...a)+Math.max(...a))/2;});
 return {ring,centre,point:sheet.buildingScenePoint(ring,centre)};
}));
""")
    assert len(result) > 300
    assert not scene_interiors._inside(result[0]['centre'], result[0]['ring'])
    for row in result:
        assert scene_interiors._inside(row['point'], row['ring']), row


@pytest.mark.parametrize('moat', ['wet', 'dry', 'none'])
def test_every_castle_style_plans_into_a_city_document_and_a_valid_sheet(moat):
    result = run(PANELS + f"""
const rows=[];
for(const style of castle.CASTLE_STYLES){{
 const recipe=castle.castleRecipe({{version:1,engine:'auto',seed:9,settlement:{{name:'Ravensgarth',population:5000}}}},{{style,moat:'{moat}'}});
 const doc=await castle.castleCity({{recipe}});
 const h=doc.header,box=extentBox(h);
 const source=sheet.settlementSource(doc,box,{{castle:castle.castleParts(h)}});
 rows.push({{style,header:h,people:h.population.placed,type:h.plan.districts[0].type,walls:h.plan.walls.length,
  moats:doc.terrain.water.filter(w=>w.source==='castle').length,kinds:[...new Set(source.geojson.features.map(f=>f.properties.kind))],source,
  isCastle:castle.isCastle(doc)}});
}}
out(rows);
""")
    for row in result:
        validate_header(row['header'])
        assert row['type'] == 'castle' and row['isCastle'] and row['walls'] >= 1
        # A castle holds its household, never a town's thousands.
        assert row['people'] == 1000
        assert {'keep', 'wall', 'road'} <= set(row['kinds']), row['kinds']
        # A wet moat (a motte has two, its mound's and its bailey's) is the city's water;
        # a spur's ditch is always dry.
        assert (row['moats'] >= 1) == (moat == 'wet' and row['style'] != 'spur'), row['style']
        assert clean(row['source']) == row['source']


def test_a_castle_is_planned_again_and_undone_through_the_editor():
    result = run(PANELS + """
const editor=await import('./web/city-editor.js');
const recipe=castle.castleRecipe(recipeFor(200),{style:'concentric',moat:'wet'});
const keep={...(await castle.castleCity({recipe})),names:editor.namesTable(null)};
const changed=await editor.applyCommand(keep,{type:'castle.set',changes:{style:'motte',moat:'dry'}});
const back=await editor.applyCommand(changed.doc,changed.inverse);
const again=await editor.applyCommand(keep,{type:'district.regenerate',id:'d1'});
let refused=null;
try{await editor.applyCommand(keep,{type:'intent.add',collection:'plazas',item:{id:'s1',point:[0,0],size:60}});}catch(e){refused=e.message;}
out({after:changed.doc.header.plan.castle,moats:changed.doc.terrain.water.length,whole:changed.patch.whole,
 back:back.doc.header.plan.castle,same:back.doc.header.plan.districts[0].sha256===keep.header.plan.districts[0].sha256,
 reseeded:again.doc.header.seed!==keep.header.seed,refused});
""")
    after = result['after']
    assert (after['style'], after['moat']) == ('motte', 'dry') and after['ditches'] and result['moats'] == 0
    assert result['whole']
    assert result['back'] == {'style': 'concentric', 'moat': 'wet', 'scale': pytest.approx(.592 ** .5)} and result['same']
    assert result['reseeded']
    assert result['refused'].startswith('A castle on its own is planned from its walls inward')


def test_a_castles_dry_ditch_is_drawn_on_the_tiles_and_its_towers_once():
    result = run(PANELS + """
const works=await import('./web/cartovox-city-art-works.js');
const styles=await import('./web/cartovox-city-art-styles.js');
const recipe=castle.castleRecipe(recipeFor(200),{style:'keep',moat:'dry'});
const fort=await castle.castleCity({recipe}),box=extentBox(fort.header);
const ops=works.paintWorks({header:fort.header,chunks:new Map()},styles.styleFor('plan'),'full',box,{});
const banks=ops.filter(op=>op.layer===styles.LAYERS.banks);
const {svg}=sheet.illustratedSvg(fort,box,{palette:'adventure',castle:castle.castleParts(fort.header)});
const labels=await import('./web/cartovox-city-labels.js'),cityNames=await import('./web/city-names.js');
out({label:labels.districtNames(fort.header,{}).d1,asked:cityNames.namedFeatures(fort).filter(f=>f.kind==='district').length,
 ditches:fort.header.plan.castle.ditches.length,banks:banks.length,
 ticks:banks.filter(op=>op.source.segments).reduce((n,op)=>n+op.source.segments.length/4,0),
 painterTowers:ops.filter(op=>op.layer===styles.LAYERS.walls&&op.kind==='circles').length,
 castleTowers:castle.castleParts(fort.header).filter(f=>f.properties.kind==='tower').length,svg});
""")
    assert result['ditches'] >= 1 and result['banks'] >= 3 and result['ticks'] > 50
    # The castle planner's towers stand on its curtain; the painter adds none of its own.
    assert result['painterTowers'] == 0 and result['castleTowers'] >= 4
    # A castle on its own is labelled with its own name, not a ward's the world drew.
    assert result['label'] == 'Testford' and result['asked'] == 0
    # Each element carries each attribute once, so the sheet parses as SVG.
    ElementTree.fromstring(result['svg'])


def test_a_city_grows_through_its_eras_and_a_town_through_four_phases():
    result = run(PANELS + """
const big=await city.generateCity(inputFor(80000)),town=await city.generateCity(inputFor(4000));
const read=g=>({kind:g.kind,steps:g.steps.map(s=>({buildings:s.buildings,people:s.people,walls:s.walls.length})),total:g.total,
 later:g.steps.map((s,k)=>{const l=g.later(k);return [l.rings.length,l.lines.length];}),inferred:!!g.inferred});
out({big:read(growth.growthSteps(big)),town:read(growth.growthSteps(town)),eras:big.header.plan.eras.length});
""")
    for key in ('big', 'town'):
        g = result[key]
        buildings = [s['buildings'] for s in g['steps']]
        assert buildings == sorted(buildings) and buildings[-1] == g['total'] and buildings[0] > 0
        # Nothing is later than the city today.
        assert g['later'][-1] == [0, 0] and g['later'][0][0] > 0
    big, town = result['big'], result['town']
    # A city grows through stages finer than its eras (CB2): a hamlet first, unwalled,
    # each walled era's circuit standing by the era's last stage.
    assert big['kind'] == 'stages' and len(big['steps']) > result['eras'] and not big['inferred']
    walls = [s['walls'] for s in big['steps']]
    assert walls == sorted(walls) and walls[0] == 0 and walls[-1] >= 1
    assert town['kind'] == 'phases' and len(town['steps']) == 4 and town['inferred']


def test_food_fields_and_the_water_network_of_a_town():
    result = run(PANELS + """
const town=await river(4000);
const food=supply.foodAndFields(town),water=supply.waterNetwork(town);
const kinds={};for(const f of water.features)kinds[f.properties.kind+':'+(f.properties.role||'')]=(kinds[f.properties.kind+':'+(f.properties.role||'')]||0)+1;
out({land:food.land,grain:food.food,fields:food.fields.length,report:water.report,kinds});
""")
    land, grain, report = result['land'], result['grain'], result['report']
    assert land['required_hectares'] > land['drawn_hectares'] > 0 and result['fields'] > 0
    assert land['estimated_supported_people'] + land['regional_supply_people'] == land['population']
    assert grain['granaries_needed'] >= 1 and grain['mills_needed'] == math.ceil(land['population'] / 250)
    assert report['outlets_needed'] >= 1 and report['fountains'] + report['square_wells'] == report['outlets_needed']
    assert report['fountains'] == result['kinds'].get('fountain:public-fountain', 0)
    assert report['conduits'] == sum(v for k, v in result['kinds'].items() if k.startswith('conduit:'))


def test_the_illustrated_sheet_carries_its_title_key_scale_and_names_off_the_key_and_walls():
    result = run(PANELS + """
const tiles=await import('./web/cartovox-city-tiles.js');
const labels=await import('./web/cartovox-city-labels.js');
const furniture=await import('./web/cartovox-city-furniture.js');
const works=await import('./web/cartovox-city-art-works.js');
const town=await city.generateCity(inputFor(4000,{settlement:{name:'Testford',population:4000,temple:true,plaza:true,walls:true}}));
const square=sheet.squareBox(extentBox(town.header)),size=sheet.sheetPixels(square[2]-square[0]),mpp=(square[2]-square[0])/size;
const scene=sheet.illustratedScene(town,square,{palette:'engraved'});
const keys=sheet.sheetLegendKeys(scene),style=sheet.sheetStyle('engraved');
const ops=furniture.furnitureOps({show:{title:true,legend:true,scale:true,compass:true},title:'Testford',subtitle:'4,000 people',
 legend:keys.map(key=>({key,label:key})),legendHeading:'Map key',units:'metric',north:'N',unit:Math.max(1,size/1100)},style,size,size,mpp);
const avoid=furniture.furnitureBoxes(ops).map(([x0,y0,x1,y1])=>[square[0]+x0*mpp,square[1]+y0*mpp,square[0]+x1*mpp,square[1]+y1*mpp]);
const view=tiles.loadDocView(town.header,{terrain:{height:town.terrainFiles.height,water:town.terrainFiles.water},chunks:Object.fromEntries(town.chunks)});
const placed=labels.labelsIn(labels.placeLabels(view,mpp,'plan',{avoid,offWalls:true}),square);
const overlay=await sheet.sheetOverlay({square,size,labels:sheet.sheetLabels(placed,'engraved'),furniture:ops});
const svg=sheet.sceneSvg(scene,{palette:'engraved',overlay});
// No two names overlap, none lies under the furniture, none but a gate's on a wall.
const overlapping=placed.filter((a,i)=>placed.some((b,j)=>j>i&&labels.boxesOverlap(a.corners,b.corners))).length;
const covered=placed.filter(l=>labels.labelCovered(l,avoid)).length;
const near=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1,t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);};
const walls=works.wallLines(town.header);
const onWall=placed.filter(l=>l.kind!=='gate'&&walls.some(w=>{const pts=w.closed?[...w.points,w.points[0]]:w.points;
 return pts.slice(1).some((b,k)=>near([l.x,l.y],pts[k],b)<w.width/2+1);})).length;
out({keys,kinds:[...new Set(placed.map(l=>l.kind))],count:placed.length,overlapping,covered,onWall,walls:walls.length,
 svg,overlayAt:svg.indexOf('data-sheet-furniture'),ink:style.ink,roof:style.roof});
""")
    svg = result['svg']
    ElementTree.fromstring(svg)
    assert 0 < result['overlayAt'] < len(svg)
    # The cartouche, the key's heading and the scale bar's figures are on the sheet.
    assert 'TESTFORD' in svg and 'MAP KEY' in svg and '>0</text>' in svg
    assert {'buildings', 'streets'} <= set(result['keys']), result['keys']
    # The key's swatch for buildings is the sheet's own roof colour.
    assert result['roof'] in svg
    assert result['count'] >= 5 and 'street' in result['kinds'], result['kinds']
    assert result['overlapping'] == 0 and result['covered'] == 0 and result['onWall'] == 0, result
