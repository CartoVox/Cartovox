"""The city document v1: the chunk codec, stable ids, the fill and the header rules."""
import base64
import gzip

import pytest

from city_node import run
from world import city_document


def test_a_chunk_round_trips_byte_for_byte_and_through_gzip():
    result = run("""
const generated=await city.generateCity(inputFor(5000));
const raw=generated.chunks.get(generated.header.plan.districts[0].id);
const decoded=doc.decodeChunk(raw);
const again=doc.encodeChunk(decoded);
assert.deepEqual([...again],[...raw]);
// A decoded chunk decoded again is the same chunk.
assert.deepEqual([...doc.encodeChunk(doc.decodeChunk(again))],[...raw]);
const back=await doc.gunzip(await doc.gzip(raw));
assert.deepEqual([...back],[...raw]);
assert.equal(await doc.sha256Hex(raw),generated.header.plan.districts[0].sha256);
// A column a later writer added survives a v1 reader.
decoded.extra.push(['buildings.height_dm','i16',new Int16Array(decoded.buildings.count).fill(70)]);
const widened=doc.encodeChunk(decoded);
assert.deepEqual([...doc.encodeChunk(doc.decodeChunk(widened))],[...widened]);
// Damage is refused, not misread.
const bad=raw.slice();bad[0]=0;
assert.throws(()=>doc.decodeChunk(bad),/not a CartoVox city chunk/);
assert.throws(()=>doc.decodeChunk(raw.slice(0,raw.length-8)),/runs past|no column/);
out({buildings:generated.header.stats.buildings,bytes:raw.length});
""")
    assert result['buildings'] > 400


def test_every_feature_has_a_stable_unique_id():
    result = run("""
const generated=await city.generateCity(inputFor(5000));
const ids=new Set();
let features=0;
for(const [district,bytes] of generated.chunks){
const chunk=doc.decodeChunk(bytes);
features+=doc.chunkFeatureCount(chunk);
for(const cls of doc.CLASS_ORDER){
 const t=chunk[cls];
 assert.ok([...t.serial].every(n=>n<chunk.next_serial[cls]));
 for(let i=0;i<t.count;i++){
  const id=doc.featureId(district,cls,t.serial[i]);
  assert.deepEqual(doc.parseFeatureId(id),{district,cls,serial:t.serial[i]});
  ids.add(id);
 }
}
}
assert.equal(doc.parseFeatureId('d1:house:3'),null);
assert.throws(()=>doc.featureId('d1','houses',1));
out({ids:ids.size,features,sample:doc.featureId('d1','buildings',7)});
""")
    assert result['ids'] == result['features']
    assert result['sample'] == 'd1:building:7'


@pytest.mark.parametrize('extra', [{}, {'layout': 'grid'}, {'waterSystem': {'version': 1, 'basis': 'authored', 'surface': 'river', 'bearingDeg': 30}}])
def test_the_whole_town_district_is_todays_town(extra):
    """Same geometry, new container: the fill holds what planTown lays, to Float32."""
    import json
    result = run(f"""
const {{planTown}}=await import('./web/cartovox-settlement-town.js');
const recipe=recipeFor(6000,{json.dumps(extra)});
const filled=fill.fillDistrict({{district:'d1',seed:recipe.seed,recipe,boundary:null,pattern:'auto'}});
const town=planTown(recipe,fill.townOptions(recipe));
const chunk=filled.chunk;
// A market town's fill adds its market house after the town's own buildings, and
// rebuilds a house or two on the high street as its coaching inns.
const kinds=chunk.enums['buildings.kind'],inn=i=>kinds[chunk.buildings.kind[i]]==='inn';
for(const [cls,list] of [['blocks',town.blocks],['lots',town.lots],['buildings',town.buildings]]){{
 assert.equal(chunk[cls].count,list.length+(cls==='buildings'?1:0),cls);
 let worst=0;
 list.forEach((item,i)=>{{
  if(cls==='buildings'&&inn(i))return;
  const ring=doc.ringOf(chunk,cls,i);
  assert.equal(ring.length,item.ring.length);
  ring.forEach((p,k)=>{{worst=Math.max(worst,Math.abs(p[0]-item.ring[k][0]),Math.abs(p[1]-item.ring[k][1]));}});
 }});
 assert.ok(worst<1e-3,cls+' moved '+worst+' m');
}}
const wards=chunk.enums['blocks.ward'];
town.blocks.forEach((b,i)=>assert.equal(wards[chunk.blocks.ward[i]],b.ward));
assert.equal(kinds[chunk.buildings.kind[town.buildings.length]],'hall');
out({{bridges:filled.bridges.length,water:filled.water.length,town_bridges:(town.bridges||[]).length}});
""")
    assert result['bridges'] == result['town_bridges']
    if 'waterSystem' in extra:
        assert result['water'] >= 1


def test_the_same_input_gives_the_same_document():
    result = run("""
const a=await city.generateCity(inputFor(8000)),b=await city.generateCity(inputFor(8000));
assert.deepEqual(a.header,b.header);
const other=await city.generateCity({...inputFor(8000),recipe:{...recipeFor(8000),seed:43}});
out({same:a.header.plan.districts[0].sha256===b.header.plan.districts[0].sha256,
 differs:a.header.plan.districts[0].sha256!==other.header.plan.districts[0].sha256});
""")
    assert result == {'same': True, 'differs': True}


def test_python_reads_what_the_engine_writes(tmp_path):
    result = run("""
const generated=await city.generateCity(inputFor(5000));
out({header:generated.header,chunks:[...generated.chunks.values()].map(doc.toBase64)});
""")
    header = city_document.validate_header(result['header'])
    chunks = [base64.b64decode(c) for c in result['chunks']]
    heads = [city_document.check_chunk(c, d) for c, d in zip(chunks, header['plan']['districts'], strict=True)]
    assert sum(h['counts']['buildings'] for h in heads) == header['stats']['buildings']
    raw = chunks[0]
    # A chunk that is not its district's is refused.
    with pytest.raises(ValueError, match='not the one its district records'):
        city_document.check_chunk(raw, {**header['plan']['districts'][0], 'sha256': '0' * 64})
    with pytest.raises(ValueError, match='not a CartoVox city chunk'):
        city_document.check_chunk(b'NOPE' + raw[4:])
    assert gzip.decompress(gzip.compress(raw)) == raw
    # The header rules: the same mistakes are refused in Python as in JavaScript.
    for change, message in [({'format': 'other'}, 'city document v1'),
                            ({'population': {'target': 2_000_001, 'placed': 0}}, 'people'),
                            ({'revision': -1}, 'revision')]:
        with pytest.raises(ValueError, match=message):
            city_document.validate_header({**header, **change})


def test_the_population_cap_is_two_million_and_nothing_else_caps_it():
    result = run("""
const ok=plan.planCity(inputFor(2000000));
// Two million people are planned by districts, each small enough for one chunk.
assert.ok(ok.districts.length>60);
assert.equal(ok.districts[0].district,'arterials');
assert.equal(ok.districts[1].recipe.settlement.population,2000000);
const asked=ok.districts.reduce((n,d)=>n+(d.people||0),0);
assert.ok(Math.abs(asked-2000000)<=ok.districts.length,String(asked));
const refused=[];
for(const population of [0,2000001,1.5]){try{plan.planCity(inputFor(population));}catch(error){refused.push(error.message);}}
let castle='';
try{plan.planCity({version:1,recipe:{...recipeFor(200),engine:'castle'}});}catch(error){castle=error.message;}
out({refused,castle,limits:doc.LIMITS});
""")
    assert len(result['refused']) == 3 and all('2,000,000' in m for m in result['refused'])
    assert 'castle' in result['castle']
    assert result['limits']['population'] == city_document.MAX_POPULATION == 2_000_000
    assert result['limits']['documentFeatures'] == city_document.MAX_DOCUMENT_FEATURES
    assert result['limits']['chunkFeatures'] == city_document.MAX_CHUNK_FEATURES
    # A district is at most 1.5 km² and about 28,000 people: one chunk holds it.
    assert city_document.MAX_CHUNK_FEATURES == 100_000


def test_the_schema_fixture_names_what_both_validators_require():
    import json
    from pathlib import Path
    schema = json.loads((Path(__file__).parent / 'fixtures/city/schema-v1.json').read_text())
    assert schema['properties']['format']['const'] == city_document.FORMAT
    assert schema['properties']['version']['const'] == city_document.VERSION
    assert set(schema['required']) == {'format', 'version', 'id', 'name', 'seed', 'engine', 'population',
                                       'frame', 'terrain', 'intent', 'plan', 'revision'}
    district = schema['$defs']['district']
    assert set(district['required']) >= {'id', 'chunk', 'sha256', 'revision', 'bbox', 'counts'}
    assert set(district['properties']['counts']['required']) == set(city_document.CLASSES)


# ---- the metropolis engine (Phase 1) -------------------------------------

RIVER = {'waterSystem': {'version': 1, 'basis': 'authored', 'surface': 'river', 'bearingDeg': 30, 'riverWidthM': 60}}


def test_a_city_is_planned_by_districts_and_houses_its_people():
    import json
    result = run(f"""
const generated=await city.generateCity(inputFor(200000,{json.dumps(RIVER)}));
const h=generated.header,districts=h.plan.districts.filter(d=>d.type!=='network');
let stable=true,features=0,ids=new Set();
for(const [id,bytes] of generated.chunks){{
 const chunk=doc.decodeChunk(bytes);
 stable&&=doc.encodeChunk(chunk).every((b,i)=>b===bytes[i]);
 features=Math.max(features,doc.chunkFeatureCount(chunk));
 const people=chunk.extra.find(([name])=>name==='buildings.people');
 if(id!=='arterials'){{assert.ok(people,'every district counts its people');assert.equal(people[2].reduce((n,v)=>n+v,0),h.plan.districts.find(d=>d.id===id).people);}}
 for(let i=0;i<chunk.buildings.count;i++)ids.add(doc.featureId(id,'buildings',chunk.buildings.serial[i]));
}}
out({{placed:h.population.placed,target:h.population.target,districts:districts.length,types:[...new Set(districts.map(d=>d.type))],
 patterns:[...new Set(districts.map(d=>d.pattern))],walls:h.plan.walls.length,bridges:h.plan.bridges.length,eras:h.plan.eras.length,
 arterials:h.plan.arterials.edges.length,ports:h.plan.arterials.ports.length,stable,features,ids:ids.size,buildings:h.stats.buildings,
 outlines:districts.every(d=>d.boundary.length>=3),header:h,network:h.plan.districts.find(d=>d.id==='arterials').counts.streets}});
""")
    assert abs(result['placed'] - result['target']) <= 0.03 * result['target']
    assert result['districts'] >= 12 and result['outlines']
    assert 'old-town' in result['types'] and len(result['types']) >= 4
    assert len(result['patterns']) >= 3
    assert result['eras'] >= 3 and result['walls'] >= 2
    assert result['bridges'] >= 1, 'the city crosses its river'
    assert result['network'] == result['arterials'] > 4 and result['ports'] > 50
    assert result['stable'] and result['features'] <= 100_000
    assert result['ids'] == result['buildings']
    city_document.validate_header(result['header'])


def test_a_million_people_read_as_a_metropolis():
    result = run("""
const p=plan.planCity(inputFor(1000000));
const d=p.districts.filter(s=>s.boundary);
out({districts:d.length,types:[...new Set(d.map(s=>s.type))],centres:p.layout.centres.length,walls:p.layout.walls.length,
 roads:p.layout.arterials.edges.filter(e=>e.kind==='radial').length,most:Math.max(...d.map(s=>s.people)),
 asked:d.reduce((n,s)=>n+s.people,0),extent:p.layout.extent});
""")
    # An old town, its rings, suburbs and works, swallowed villages: more than one centre.
    assert result['districts'] >= 40 and result['centres'] >= 2 and result['walls'] >= 3
    assert {'old-town', 'residential', 'suburb'} <= set(result['types']) and len(result['types']) >= 6
    assert result['roads'] >= 8
    assert result['most'] <= 40000 and abs(result['asked'] - 1_000_000) < 200
    # No disc ceiling: the sheet is as large as the city needs.
    assert result['extent'][2] > 9000


def test_the_footprint_fills_a_peninsula_lengthways():
    result = run("""
// A spit 1.2 km wide running 6 km north from the mainland, the centre on it.
const sea=[{id:'w',kind:'sea',polygon:[[-9000,-9000],[-600,-9000],[-600,6000],[-9000,6000]]},
 {id:'e',kind:'sea',polygon:[[600,-9000],[9000,-9000],[9000,6000],[600,6000]]},
 {id:'n',kind:'sea',polygon:[[-600,-9000],[600,-9000],[600,-6000],[-600,-6000]]}];
const field=terrain.flatField({extent:[-8000,-8000,16000,16000],cellM:10,water:sea});
const generated=await city.generateCity({version:1,recipe:recipeFor(50000),terrain:terrain.fieldToDocument(field)});
let on=0,all=0;
for(const [id,bytes] of generated.chunks){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.buildings.count;i++){const r=doc.ringOf(c,'buildings',i),x=r[0][0],y=r[0][1];all++;if(Math.abs(x)<600&&y<6000)on++;}
}
out({on,all,placed:generated.header.population.placed});
""")
    assert result['all'] > 1000
    assert result['on'] >= 0.9 * result['all'], result
    assert result['placed'] >= 0.95 * 50000


def test_ports_on_a_shared_road_match_from_both_sides():
    result = run("""
const p=plan.planCity(inputFor(120000));
const specs=new Map(p.districts.map(s=>[s.district,s]));
let shared=0,checked=0,worst=0;
for(const port of p.layout.arterials.ports){
 if(!port.districts[0]||!port.districts[1])continue;
 shared++;
 const a=specs.get(port.districts[0]).ports.find(q=>q.id===port.id),b=specs.get(port.districts[1]).ports.find(q=>q.id===port.id);
 assert.ok(a&&b,'both districts hold the port '+port.id);
 // The two ends face each other across the road, square to it.
 const mid=[(a.point[0]+b.point[0])/2,(a.point[1]+b.point[1])/2];
 worst=Math.max(worst,Math.hypot(mid[0]-port.point[0],mid[1]-port.point[1]));
 assert.ok(a.dir[0]*b.dir[0]+a.dir[1]*b.dir[1]<-.99);
 checked++;
}
out({shared,checked,worst});
""")
    assert result['shared'] > 30 and result['checked'] == result['shared']
    assert result['worst'] < 0.05


def test_eras_and_wall_circuits_are_inputs():
    result = run("""
const intent={eras:[{id:'founding',name:'Founding',share:.1,walled:true},{id:'growth',share:.3,walled:true},{id:'late',share:.6,walled:false}]};
const p=plan.planCity({...inputFor(80000),intent});
const custom=plan.planCity({...inputFor(80000),intent:{...intent,walls:[{id:'keep',era:'founding',circuit:'auto'}]}});
out({eras:p.layout.eras.map(e=>e.id),walls:p.layout.walls.map(w=>w.era),gates:p.layout.walls.map(w=>w.gates.length),
 custom:custom.layout.walls.map(w=>w.id),rings:p.layout.arterials.edges.filter(e=>e.kind==='ring').length});
""")
    assert result['eras'] == ['founding', 'growth', 'late']
    assert set(result['walls']) == {'founding', 'growth'} and all(g >= 2 for g in result['gates'])
    assert result['rings'] == len(result['walls'])
    assert result['custom'] == ['keep']


def test_a_city_planned_twice_is_the_same_city():
    result = run("""
const a=await city.generateCity(inputFor(60000)),b=await city.generateCity(inputFor(60000));
out({same:JSON.stringify(a.header)===JSON.stringify(b.header),districts:a.header.plan.districts.length});
""")
    assert result['same'] and result['districts'] > 3


def test_python_reads_a_district_chunk_with_its_people_column():
    result = run("""
const generated=await city.generateCity(inputFor(40000));
const d=generated.header.plan.districts.find(x=>x.type!=='network');
out({header:generated.header,id:d.id,chunk:doc.toBase64(generated.chunks.get(d.id))});
""")
    header = city_document.validate_header(result['header'])
    district = next(d for d in header['plan']['districts'] if d['id'] == result['id'])
    head = city_document.check_chunk(base64.b64decode(result['chunk']), district)
    assert ['buildings.people', 'u16', head['counts']['buildings']] in head['arrays']


def test_a_delta_city_builds_and_bridges_its_islands():
    result = run("""
// Three channels 150 m wide run north to south; the centre is on the westernmost bank.
const channel=(x0,id)=>({id,kind:'river',polygon:[[x0,-9000],[x0+150,-9000],[x0+150,9000],[x0,9000]]});
const water=[channel(400,'a'),channel(1600,'b'),channel(2800,'c')];
const field=terrain.flatField({extent:[-8000,-8000,16000,16000],cellM:10,water});
const generated=await city.generateCity({version:1,recipe:recipeFor(300000),terrain:terrain.fieldToDocument(field)});
const h=generated.header,banks=[[-1e9,400],[550,1600],[1750,2800],[2950,1e9]],built=[0,0,0,0];
for(const [id,bytes] of generated.chunks){
 const c=doc.decodeChunk(bytes);
 for(let i=0;i<c.buildings.count;i++){const x=doc.ringOf(c,'buildings',i)[0][0];banks.forEach(([a,b],k)=>{if(x>a&&x<b)built[k]++;});}
}
const wet=p=>water.some(w=>p[0]>w.polygon[0][0]&&p[0]<w.polygon[1][0]);
const roads=h.plan.arterials.edges.filter(e=>e.kind!=='bridge');
const reached=banks.map(([a,b])=>roads.some(e=>e.points.some(p=>p[0]>a&&p[0]<b)));
// No building stands in a channel.
let inWater=0;
for(const [id,bytes] of generated.chunks){const c=doc.decodeChunk(bytes);for(let i=0;i<c.buildings.count;i++){const r=doc.ringOf(c,'buildings',i);const m=r.reduce((s,p)=>[s[0]+p[0]/r.length,s[1]+p[1]/r.length],[0,0]);if(wet(m))inWater++;}}
out({built,reached,bridges:h.plan.bridges.length,inWater,placed:h.population.placed});
""")
    # The city crosses onto the island beside it, and every bank it builds on has a road
    # over a bridge (§4: an island inside the footprint is built and bridged).
    assert result['built'][0] > 200 and result['built'][1] > 200, result
    assert all(reached for built, reached in zip(result['built'], result['reached']) if built), result
    assert result['bridges'] >= sum(1 for built in result['built'][1:] if built)
    assert result['inWater'] == 0
    assert result['placed'] >= 0.95 * 300000
