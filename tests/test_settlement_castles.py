"""Castles in Settlement Studio: the castle planner, a lord's castle, and forts in a world.

Each plan is checked the way a castle is: its circuit closed but for its gates, its
keep inside the inner ward, its gate on a road, nothing standing on anything else,
and the same castle for the same seed.
"""
import json

from test_settlement_generator import STRICT_OVERLAP, worker

CHECKS = STRICT_OVERLAP + """
const SOLID=new Set(['keep','hall','chapel','kitchen','stable','barracks','forge','granary','garden','well']);
const pts=f=>f.geometry.type==='Polygon'?f.geometry.coordinates[0].slice(0,-1):f.geometry.coordinates;
const near=(p,poly)=>within(p,poly)||poly.some((q,i)=>gap(p,q,poly[(i+1)%poly.length])<.6);
function audit(out){
 const features=out.semantic.features,meta=out.source.geojson.metadata.castle,castle=features.filter(f=>f.properties.castle);
 const buildings=castle.filter(f=>SOLID.has(f.properties.kind));
 const fixed=castle.filter(f=>['tower','gatehouse'].includes(f.properties.kind));
 const clashes=[];
 for(let i=0;i<buildings.length;i++){
  for(let j=i+1;j<buildings.length;j++)if(overlap(ring(buildings[i]),ring(buildings[j])))clashes.push(buildings[i].properties.castle_part+'/'+buildings[j].properties.castle_part);
  for(const f of fixed)if(overlap(ring(buildings[i]),ring(f)))clashes.push(buildings[i].properties.castle_part+'/'+f.properties.castle_part);
 }
 // The town's houses gave way to the castle: none stands in a ward, on a castle building or in the ditch.
 const wards=castle.filter(f=>f.properties.kind==='yard'),homes=features.filter(f=>['house','shanty'].includes(f.properties.kind));
 const housesInCastle=homes.filter(h=>[...wards,...buildings,...fixed].some(f=>overlap(ring(h),ring(f)))).length;
 // Every circuit's ends stand in its gatehouse or a gate: the wall is closed but for them.
 const doors=castle.filter(f=>['gatehouse','gate'].includes(f.properties.kind)).map(ring);
 const circuits=castle.filter(f=>f.properties.kind==='wall'&&['curtain','palisade'].includes(f.properties.castle_part));
 const openEnds=circuits.flatMap(w=>[pts(w)[0],pts(w).at(-1)]).filter(p=>!doors.some(d=>near(p,d))).length;
 const keep=castle.find(f=>f.properties.kind==='keep'),inner=castle.find(f=>f.properties.role==='inner-bailey');
 const roads=features.filter(f=>f.properties.kind==='road'&&!f.properties.castle);
 const gateOnRoad=roads.some(r=>[pts(r)[0],pts(r).at(-1)].some(p=>Math.hypot(p[0]-meta.gate[0],p[1]-meta.gate[1])<.6));
 const kinds=[...new Set(castle.map(f=>f.properties.castle_part))].sort();
 // Every artwork the castle uses is defined in its own SVG.
 const symbols=new Set([...out.source.svg.matchAll(/<symbol id="([^"]+)"/g)].map(m=>m[1]));
 const unresolved=[...out.source.svg.matchAll(/<use href="#([^"]+)"/g)].filter(m=>!symbols.has(m[1])).length;
 return {meta,clashes,housesInCastle,openEnds,circuits:circuits.length,
  unresolved,castleArt:symbols.has('cartovox-art-keep-0'),
  keepInside:pts(keep).every(p=>within(p,ring(inner))),keepSide:keep.properties.side_m,gateOnRoad,kinds,
  named:buildings.every(f=>f.properties.name&&f.properties.castle_ward),
  homes:homes.length,townHomes:homes.filter(h=>!h.properties.farm_id).length,ids:features.map(f=>f.id).join(),svg:out.source.svg.length};
}
"""


def test_each_castle_style_alone_is_closed_seeded_and_overlap_free():
    result = worker(CHECKS + """
const out={};
for(const style of ['motte','keep','concentric','spur'])for(const moat of ['none','wet']){
 const r=structuredClone(recipe);r.engine='castle';r.castle={style,moat,town:false};r.seed=7;
 const a=await generate(r),b=await generate(r);
 assert.deepEqual(a.semantic.features,b.semantic.features);
 out[style+'-'+moat]={...audit(a),kind:a.diagnostics.kind};
}
console.log(JSON.stringify(out));
""")
    for name, row in result.items():
        assert row['kind'] == 'castle', name
        assert row['clashes'] == [] and row['openEnds'] == 0 and row['circuits'] >= 1, name
        assert row['keepInside'] and 15 <= row['keepSide'] <= 30, name
        assert row['unresolved'] == 0 and row['castleArt'], name
        # Alone, it has no town: the only houses are the farms' out in its fields.
        assert row['gateOnRoad'] and row['named'] and row['townHomes'] == 0, name
        assert all(150 <= m <= 600 for m in row['meta']['circuits_m']), (name, row['meta'])
        assert {'keep', 'gatehouse', 'tower', 'hall', 'inner-bailey'} <= set(row['kinds']), (name, row['kinds'])
    # A moat and its drawbridge where one is asked for, and none where it is not.
    assert 'drawbridge' in result['keep-wet']['kinds'] and 'moat' in result['keep-wet']['kinds']
    assert 'moat' not in result['keep-none']['kinds'] and 'drawbridge' not in result['keep-none']['kinds']
    assert {'barbican', 'outer-bailey'} <= set(result['concentric-none']['kinds'])
    assert {'motte', 'postern', 'motte-bridge'} <= set(result['motte-none']['kinds'])
    assert {'crag', 'cross-wall', 'outer-bailey'} <= set(result['spur-none']['kinds'])
    # High ground holds no water: a spur's ditch is dry whatever was asked.
    assert result['spur-wet']['meta']['moat'] == 'dry'


def test_a_castle_above_its_town_and_a_lords_castle_in_one_take_ground_the_houses_give_up():
    result = worker(CHECKS + """
const out={};
const above=structuredClone(recipe);above.engine='castle';above.castle={style:'keep',moat:'dry',town:true};above.settlement.population=600;
const lordVillage=structuredClone(recipe);lordVillage.settlement.castle=true;lordVillage.settlement.population=300;
const lordCity=structuredClone(recipe);lordCity.engine='city';lordCity.settlement.castle=true;lordCity.settlement.population=6000;lordCity.seed=11;
const plain=structuredClone(recipe);plain.settlement.population=600;
for(const [name,r] of Object.entries({above,lordVillage,lordCity})){const a=await generate(r),b=await generate(r);assert.equal(a.source.svg,b.source.svg);out[name]={...audit(a),kind:a.diagnostics.kind};}
out.plainHasNoCastle=!(await generate(plain)).semantic.features.some(f=>f.properties.castle);
console.log(JSON.stringify(out));
""")
    assert result['plainHasNoCastle']
    for name in ('above', 'lordVillage', 'lordCity'):
        row = result[name]
        assert row['meta'], name
        assert row['clashes'] == [] and row['openEnds'] == 0 and row['keepInside'], name
        assert row['housesInCastle'] == 0 and row['homes'] > 0, name
        assert row['gateOnRoad'], name
    assert result['above']['kind'] == 'village' and result['above']['meta']['lord'] is False
    # A lord's castle is the size of the place it holds: a motte over a hamlet, a
    # concentric castle over a city.
    assert result['lordVillage']['meta']['style'] == 'motte' and result['lordVillage']['meta']['lord'] is True
    assert result['lordCity']['meta']['style'] == 'concentric' and result['lordCity']['kind'] == 'settlement'


def test_castle_recipes_are_checked_and_castle_scenes_edit_render_and_reach():
    result = worker("""
import {navigabilityReport} from './web/cartovox-settlement-navigability.js';
import {CATALOG} from './web/cartovox-settlement.js';
import {assetsForKind} from './web/cartovox-settlement-art.js';
const errors=[];
for(const bad of [{engine:'auto',castle:{style:'keep'}},{engine:'castle',castle:{style:'tower'}},{engine:'castle',castle:{moat:'lava'}},{engine:'castle',castle:{town:'yes'}}]){
 const r={...structuredClone(recipe),...bad};const reply=await call('generate',{recipe:r});errors.push(reply.error||null);
}
const r=structuredClone(recipe);r.engine='castle';r.castle={style:'concentric',moat:'wet',town:false};r.assetSet='schematic';r.seed=3;
const out=await generate(r),scene=structuredClone(out.semantic);
// An edit: the keep renamed and moved, a stable placed by hand, a moat drawn.
const keep=scene.features.find(f=>f.properties.kind==='keep');keep.properties.name='The Old Tower';
scene.features.push({type:'Feature',id:'author:stable',properties:{kind:'stable',name:'New stables'},geometry:{type:'Polygon',coordinates:[[[300,300],[318,300],[318,308],[300,308],[300,300]]]}});
scene.features.push({type:'Feature',id:'author:moat',properties:{kind:'moat',wet:true,width:10},geometry:{type:'LineString',coordinates:[[320,320],[360,320]]}});
const edited=await call('edit-scene',{scene,metadata:out.source.geojson.metadata});
const report=navigabilityReport(out.semantic);
console.log(JSON.stringify({errors,editError:edited.error||null,kept:edited.semantic?.features.find(f=>f.id===keep.id)?.properties.name,
 schematic:out.source.svg.includes('data-water-kind="moat"'),editedSvg:edited.source?.svg.includes('New stables')||edited.source?.svg.length>0,
 castleUnreachable:report.unreachable.filter(u=>out.semantic.features.find(f=>f.id===u.id)?.properties.castle).length,
 crossings:report.crossings.length,
 slots:['keep','motte','moat','barracks','stable','kitchen'].every(k=>CATALOG.slots.includes(k)),
 assets:['keep','barracks','stable','kitchen'].map(k=>assetsForKind(k).map(a=>a.id)),
 geojson:out.source.geojson}));
""")
    assert all(result['errors']), result['errors']
    assert result['editError'] is None and result['kept'] == 'The Old Tower' and result['editedSvg']
    assert result['schematic'] and result['slots']
    assert result['castleUnreachable'] == 0 and result['crossings'] == 0
    assert result['assets'][0][:2] == ['keep', 'timberkeep'] and result['assets'][1] == ['barracks']
    # The tabletop export reads the keep, the barracks and the curtain as walls, and the
    # gate passages as doors.
    from world.vtt_export import universal_vtt
    document = universal_vtt(result['geojson'], grid='5ft')
    assert len(document['line_of_sight']) > 50 and document['portals']


def test_a_held_pass_is_a_fort_the_studio_plans_with_its_castle_planner(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.settlement_context import catalog, settlement_context, settlement_records
    world = build_professionalization_world(tmp_path)
    path = world / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['passes'] = [{'row': 12, 'col': 9, 'elev_m': 1450.0, 'climb_m': 600.0, 'name': 'Kestrel Pass'}]
    path.write_text(json.dumps(summary))
    forts = catalog(str(world), tier='Fort')['settlements']
    assert [(row['id'], row['name'], row['tier']) for row in forts] == [('f1', 'Kestrel Pass', 'Fort')]
    # The world's own readers count its towns without the forts.
    assert not any(row['tier'] == 'Fort' for row in settlement_records(str(world))[1])
    recipe = settlement_context(str(world), world.name, 'f1')['recipe']
    assert recipe['engine'] == 'castle' and recipe['castle']['town'] is False
    assert recipe['settlement']['population'] == 120 and recipe['settlement']['walls'] is False
