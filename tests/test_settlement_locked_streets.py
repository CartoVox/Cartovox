"""Re-plan constraints, measured independently of the engine's clearance predicate."""
import gzip
import json
import math
import os
from pathlib import Path

import pytest
from test_settlement_generator import worker

FIXTURE = Path(__file__).resolve().parent / 'fixtures/delta-v9/locked-streets'


def distance(point, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    t = max(0, min(1, ((point[0]-a[0])*dx+(point[1]-a[1])*dy)/(dx*dx+dy*dy or 1)))
    return math.hypot(point[0]-a[0]-t*dx, point[1]-a[1]-t*dy)


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def segment_gap(a, b, c, d):
    if cross(a,b,c)*cross(a,b,d) <= 0 and cross(c,d,a)*cross(c,d,b) <= 0:
        if max(min(a[0],b[0]),min(c[0],d[0])) <= min(max(a[0],b[0]),max(c[0],d[0])) and max(min(a[1],b[1]),min(c[1],d[1])) <= min(max(a[1],b[1]),max(c[1],d[1])):
            return 0
    return min(distance(a,c,d), distance(b,c,d), distance(c,a,b), distance(d,a,b))


def inside(point, ring):
    hits = 0
    for a,b in zip(ring,ring[1:]+ring[:1]):
        if (a[1]>point[1]) != (b[1]>point[1]):
            hits += point[0] < a[0]+(b[0]-a[0])*(point[1]-a[1])/(b[1]-a[1])
    return hits % 2 == 1


def clearance(ring, street):
    line = street['geometry']['coordinates']
    half = street['properties'].get('width',6)/2
    if any(inside(p,ring) for p in line):
        return -half
    return min(segment_gap(a,b,c,d) for a,b in zip(line,line[1:]) for c,d in zip(ring,ring[1:]+ring[:1]))-half


def metrics(features, street):
    cover={'aquifer','woodland','meadow','field','water','bar','plaza','yard'}
    footprints=[f for f in features if f['geometry']['type']=='Polygon' and f['properties']['kind'] not in cover]
    gaps={f['id']:clearance(f['geometry']['coordinates'][0],street) for f in footprints}
    pts=street['geometry']['coordinates']
    joins=[]
    for f in features:
        if f['id']==street['id'] or f['properties']['kind']!='road':continue
        for p in [f['geometry']['coordinates'][0],f['geometry']['coordinates'][-1]]:
            if min(distance(p,a,b) for a,b in zip(pts,pts[1:]))<=.01:
                joins.append({'id':f['id'],'point':p})
    return {'footprint_count':len(footprints),'collision_ids':[key for key,gap in gaps.items() if gap<-.01], 'minimum_clearance_m':min(gaps.values(),default=None),'joined_road_endpoints':joins}


def write_packet(name, value):
    """ATLAS_LOCKED_STREETS_PACKET names the folder to write the evidence packet to."""
    if os.environ.get('ATLAS_LOCKED_STREETS_PACKET'):
        packet=Path(os.environ['ATLAS_LOCKED_STREETS_PACKET']);packet.mkdir(parents=True,exist_ok=True)
        payload=(json.dumps(value,indent=2)+'\n').encode()
        if name.endswith('-witness.json'):
            (packet/(name+'.gz')).write_bytes(gzip.compress(payload,mtime=0))
        else:
            (packet/name).write_bytes(payload)


@pytest.mark.parametrize('case',[1,2,3])
def test_saved_no_lock_baselines_remain_identical(case):
    before=json.loads(gzip.decompress((FIXTURE/f'baseline-{case}-before.json.gz').read_bytes()))
    after=worker(f"const r=await generate({json.dumps(before['recipe'])});delete r.source.geojson.metadata.generated_at;console.log(JSON.stringify(r.source));")
    assert after==before['source']
    paired=json.loads(gzip.decompress((FIXTURE/f'baseline-{case}-after.json.gz').read_bytes()))
    assert paired==before


@pytest.mark.parametrize('width',[4,14,30])
def test_authored_bent_street_constrains_faces_lots_and_connections(width):
    data=worker(f"""
import {{SettlementEdits}} from './web/cartovox-settlement-edit.js';
import {{keepLocked}} from './web/cartovox-settlement-keep.js';
import {{planTown}} from './web/cartovox-settlement-town.js';
const r={{...recipe,layout:'crossroads',townPlan:{{radius:175}},settlement:{{...recipe.settlement,population:500}}}};
const first=await generate(r),edit=new SettlementEdits(first.semantic);
const street={{type:'Feature',id:'author:surveyed-street',properties:{{kind:'road',width:{width},name:'Bent Market Street',notes:'Drawn by the author, not selected from the generated plan',locked:true,showLabel:true,freeform:true}},geometry:{{type:'LineString',coordinates:[[-130,-30],[0,20],[150,-20]]}}}};
edit.propose({{action:'add',feature:street}}).commit();
const next={{...r,seed:77}};
const replanned=await call('generate',{{recipe:next,previousScene:edit.scene}});assert.equal(replanned.error,undefined);
const merged=keepLocked(edit.scene,replanned.semantic);
const raw=planTown(next,{{axis:0,archetype:'crossroads',lockedStreets:[street]}});
const unbound=planTown(next,{{axis:0,archetype:'crossroads'}});
console.log(JSON.stringify({{street,features:merged.scene.features,blocks:raw.blocks.map(b=>b.ring),buildings:raw.buildings.map(b=>b.ring),unboundBlocks:unbound.blocks.map(b=>b.ring),gaveWay:merged.gaveWay,kept:merged.kept,calibration:raw.calibration}}));
""")
    street=data['street']
    assert next(f for f in data['features'] if f['id']==street['id'])==street
    assert len({f['id'] for f in data['features']})==len(data['features'])
    assert data['blocks']!=data['unboundBlocks']
    assert data['blocks'] and data['buildings']
    assert all(clearance(r,street)>=-.01 for r in data['blocks']+data['buildings'])
    measured=metrics(data['features'],street)
    assert measured['collision_ids']==[]
    assert len(measured['joined_road_endpoints'])>=2
    write_packet(f'authored-width-{width}-witness.json',data)
    write_packet(f'authored-width-{width}-metrics.json',measured)


def test_incompatible_context_classic_water_and_malformed_lock_are_declined():
    data=worker("""
const r={...recipe,layout:'crossroads',townPlan:{radius:175},settlement:{...recipe.settlement,population:500}};
const previous=(await generate(r)).semantic;
const beforeTile=(await call('tile',{z:0,x:0,y:0})).svg;
const street={type:'Feature',id:'author:fixed',properties:{kind:'road',width:14,locked:true},geometry:{type:'LineString',coordinates:[[-100,0],[100,0]]}};
previous.features.push(street);
const cases=[{...r,planner:'classic',layout:'organic'},{...r,worldContext:{version:1,source:{world_id:'changed',settlement_id:'C9'},design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0}}},{...r,settlement:{...r.settlement,coastlineGeometry:[[{x:-30,y:-300},{x:30,y:-300},{x:30,y:300},{x:-30,y:300}]]}}];
const errors=[];for(const next of cases)errors.push((await call('generate',{recipe:next,previousScene:previous})).error);
const bad=structuredClone(previous);bad.features.at(-1).geometry.coordinates[0]=[NaN,0];errors.push((await call('generate',{recipe:r,previousScene:bad})).error);
console.log(JSON.stringify({errors,unchanged:JSON.stringify(previous.features.at(-1))===JSON.stringify(street),tileUnchanged:(await call('tile',{z:0,x:0,y:0})).svg===beforeTile}));
""")
    assert data['unchanged'] and data['tileUnchanged']
    assert all(data['errors'])
    assert 'blocks planner' in data['errors'][0]
    assert 'selected world place' in data['errors'][1]
    assert 'water' in data['errors'][2]
    assert 'Coordinate' in data['errors'][3]
    write_packet('declined-contexts.json',data)


def test_locked_generated_street_and_tempered_slope_preserve_exact_features():
    data=worker("""
const r={...recipe,layout:'linear',settlement:{...recipe.settlement,population:1000},worldContext:{version:1,source:{world_id:'same',settlement_id:'C1'},evidence:{regional_relief_m:3000,uphill_angle_rad:.4,grid_cell_km:{north_south:27.8,east_west:22}},design:{forest_fraction:.2,farm_fraction:.5,orientation_rad:0}}};
const first=await generate(r),road=first.semantic.features.find(f=>f.properties.kind==='road'&&f.properties.class==='main');road.properties.locked=true;
const refreshed={...r,seed:183,worldContext:{...r.worldContext,season:'winter',source:{settlement_name:'Renamed',captured_at:'2026-10-13T17:00:00Z',archive_sha256:'refreshed',settlement_id:'C1',world_id:'same'}}};
const result=await call('generate',{recipe:refreshed,previousScene:first.semantic});assert.equal(result.error,undefined);
console.log(JSON.stringify({road,kept:result.semantic.features.find(f=>f.id===road.id),features:result.semantic.features}));
""")
    assert data['kept']==data['road']
    assert metrics(data['features'],data['road'])['collision_ids']==[]


def test_two_crossing_authored_streets_retain_both_exact_identities():
    data=worker("""
const r={...recipe,layout:'crossroads',townPlan:{radius:180},settlement:{...recipe.settlement,population:650}};
const first=await generate(r);
const streets=[{type:'Feature',id:'author:west-east',properties:{kind:'road',width:12,locked:true,name:'West to East'},geometry:{type:'LineString',coordinates:[[-145,-20],[135,35]]}},
 {type:'Feature',id:'author:north-south',properties:{kind:'road',width:7,locked:true,name:'North to South'},geometry:{type:'LineString',coordinates:[[-50,-135],[35,140]]}}];
first.semantic.features.push(...streets);
const result=await call('generate',{recipe:{...r,seed:991},previousScene:first.semantic});assert.equal(result.error,undefined);
console.log(JSON.stringify({streets,features:result.semantic.features}));
""")
    for street in data['streets']:
        assert next(f for f in data['features'] if f['id']==street['id'])==street
        measured=metrics(data['features'],street)
        assert measured['collision_ids']==[] and measured['joined_road_endpoints']
    write_packet('two-crossing-streets-witness.json',data)


def test_a_short_locked_edge_is_not_erased_by_normal_graph_tidy():
    data=worker("""
import {buildStreetGraph} from './web/cartovox-settlement-graph.js';
const fixed={pts:[[0,0],[1,0],[5,0]],cls:5,width:9,locked_id:'author:short',role:'locked-street'};
const graph=buildStreetGraph([fixed,{pts:[[-20,1],[20,1]],width:4,cls:3},{pts:[[1,-20],[1,20]],width:4,cls:3}]);
console.log(JSON.stringify({edges:graph.ea.map((a,e)=>({a:graph.point(a),b:graph.point(graph.eb[e]),id:graph.emeta[e]?.locked_id})),points:graph.x.map((x,i)=>[x,graph.y[i]])}));
""")
    fixed=[e for e in data['edges'] if e.get('id')=='author:short']
    assert all(abs(p[1])<1e-7 for e in fixed for p in [e['a'],e['b']])
    assert math.isclose(sum(math.dist(e['a'],e['b']) for e in fixed),5,abs_tol=1e-6)
    assert [0,0] in data['points'] and [1,0] in data['points'] and [5,0] in data['points']



def test_locked_ids_can_reserve_both_generated_and_fallback_identity():
    data=worker("""
import {validateEditableScene} from './web/cartovox-settlement-edit.js';
const r={...recipe,seed:77,layout:'crossroads',townPlan:{radius:175},settlement:{...recipe.settlement,population:500}};
const first=await generate({...r,seed:42});
const streets=['cartovox:77:1','cartovox:77:1~new'].map((id,i)=>({type:'Feature',id,properties:{kind:'road',width:4,locked:true},geometry:{type:'LineString',coordinates:[[-90,i?20:-20],[90,i?20:-20]]}}));
first.semantic.features.push(...streets);
const output=await call('generate',{recipe:r,previousScene:first.semantic});assert.equal(output.error,undefined);validateEditableScene(output.semantic);
console.log(JSON.stringify({streets,features:output.semantic.features}));
""")
    features=data['features']
    assert len({f['id'] for f in features})==len(features)
    assert any(f['id']=='cartovox:77:1~new2' for f in features)
    for street in data['streets']:
        assert next(f for f in features if f['id']==street['id'])==street
        assert metrics(features,street)['collision_ids']==[]
    write_packet('reserved-fallback-ids-witness.json',data)



def test_landmark_merge_cannot_reuse_a_locked_street_or_incoming_fallback_id():
    data=worker("""
import {keepLocked} from './web/cartovox-settlement-keep.js';
const road=id=>({type:'Feature',id,properties:{kind:'road',width:4,locked:true},geometry:{type:'LineString',coordinates:[[0,0],[100,0]]}});
const house=id=>({type:'Feature',id,properties:{kind:'house',locked:true},geometry:{type:'Polygon',coordinates:[[[0,30],[10,30],[10,40],[0,40],[0,30]]]}});
const previous={features:[house('shared'),road('shared~new')]};
const next={features:[{type:'Feature',id:'shared',properties:{kind:'aquifer'},geometry:{type:'Polygon',coordinates:[[[-200,-200],[200,-200],[200,200],[-200,200],[-200,-200]]]}}, {...road('shared~new2'),properties:{kind:'road',width:4}}]};
const result=keepLocked(previous,next,{reconnect:false});
console.log(JSON.stringify({previous,features:result.scene.features}));
""")
    assert [f['id'] for f in data['features']]==['shared~new3','shared~new2','shared','shared~new']
    for f in data['previous']['features']:
        assert next(row for row in data['features'] if row['id']==f['id'])==f
