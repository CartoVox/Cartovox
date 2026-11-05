"""The city document v1: the chunk codec, stable ids, the fill and the header rules."""
import base64
import gzip

import pytest

from city_node import run
from world import city_document


def test_a_chunk_round_trips_byte_for_byte_and_through_gzip():
    result = run("""
const generated=await city.generateCity(inputFor(5000));
const raw=generated.chunks.get('d1');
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
out({buildings:decoded.buildings.count,bytes:raw.length});
""")
    assert result['buildings'] > 400


def test_every_feature_has_a_stable_unique_id():
    result = run("""
const generated=await city.generateCity(inputFor(5000));
const chunk=doc.decodeChunk(generated.chunks.get('d1'));
const ids=new Set();
for(const cls of doc.CLASS_ORDER){
 const t=chunk[cls];
 assert.equal(chunk.next_serial[cls],t.count);
 for(let i=0;i<t.count;i++){
  const id=doc.featureId('d1',cls,t.serial[i]);
  assert.deepEqual(doc.parseFeatureId(id),{district:'d1',cls,serial:t.serial[i]});
  ids.add(id);
 }
}
assert.equal(doc.parseFeatureId('d1:house:3'),null);
assert.throws(()=>doc.featureId('d1','houses',1));
out({ids:ids.size,features:doc.chunkFeatureCount(chunk),sample:doc.featureId('d1','buildings',7)});
""")
    assert result['ids'] == result['features']
    assert result['sample'] == 'd1:building:7'


@pytest.mark.parametrize('extra', [{}, {'waterSystem': {'version': 1, 'basis': 'authored', 'surface': 'river', 'bearingDeg': 30}}])
def test_the_whole_town_district_is_todays_town(extra):
    """Same geometry, new container: the fill holds what planTown lays, to Float32."""
    import json
    result = run(f"""
const {{planTown}}=await import('./web/cartovox-settlement-town.js');
const recipe=recipeFor(6000,{json.dumps(extra)});
const filled=fill.fillDistrict({{district:'d1',seed:recipe.seed,recipe,boundary:null,pattern:'auto'}});
const town=planTown(recipe,fill.townOptions(recipe));
const chunk=filled.chunk;
for(const [cls,list] of [['blocks',town.blocks],['lots',town.lots],['buildings',town.buildings]]){{
 assert.equal(chunk[cls].count,list.length,cls);
 let worst=0;
 list.forEach((item,i)=>{{
  const ring=doc.ringOf(chunk,cls,i);
  assert.equal(ring.length,item.ring.length);
  ring.forEach((p,k)=>{{worst=Math.max(worst,Math.abs(p[0]-item.ring[k][0]),Math.abs(p[1]-item.ring[k][1]));}});
 }});
 assert.ok(worst<1e-3,cls+' moved '+worst+' m');
}}
const wards=chunk.enums['blocks.ward'];
town.blocks.forEach((b,i)=>assert.equal(wards[chunk.blocks.ward[i]],b.ward));
out({{bridges:filled.bridges.length,water:filled.water.length,town_bridges:(town.bridges||[]).length}});
""")
    assert result['bridges'] == result['town_bridges']
    if extra:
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
out({header:generated.header,chunk:doc.toBase64(generated.chunks.get('d1'))});
""")
    header = city_document.validate_header(result['header'])
    raw = base64.b64decode(result['chunk'])
    head = city_document.check_chunk(raw, header['plan']['districts'][0])
    assert head['counts']['buildings'] == header['stats']['buildings']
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
assert.equal(ok.districts.length,1);
assert.equal(ok.districts[0].recipe.settlement.population,2000000);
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
    # A million people is about 270,000 features: one district holds it.
    assert city_document.MAX_CHUNK_FEATURES >= 300_000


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
