"""/api/cities CRUD and the city-site read (studio_routes/cities.py, world/city_document.py)."""
import base64
import copy
import gzip
import hashlib

import pytest

from city_node import run
from studio_routes.cities import dispatch_city_route
from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world


def save_body(population=3000):
    """A generated city as the browser posts it (packForSave)."""
    return run(f"""
const generated=await city.generateCity(inputFor({population}));
out(await doc.packForSave(generated));
""")


@pytest.fixture(scope='module')
def body():
    return save_body()


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    worlds = tmp_path / 'data' / 'worlds'
    worlds.mkdir(parents=True)
    return worlds


def call(method, path, worlds, body=None, query=None):
    return dispatch_city_route(method, path, body=body, query=query or {}, worlds_root=str(worlds))


def test_a_blank_city_is_created_read_saved_and_trashed(library, body):
    created = call('POST', '/api/cities', library, copy.deepcopy(body))
    assert created.status == 201, created.body
    header = created.body['document']
    city_id = header['id']
    assert city_id.startswith('city_') and header['revision'] == 1
    folder = library.parent / 'cities' / city_id
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()) == [
        'city.json', 'districts/d1.cvd.gz', 'names.json', 'terrain/height.i16.gz', 'terrain/water.json']

    listed = call('GET', '/api/cities', library).body['cities']
    assert [row['id'] for row in listed] == [city_id]
    assert listed[0]['population'] == header['population']['placed']

    read = call('GET', f'/api/cities/{city_id}', library).body
    assert read['document'] == header and read['water']['format'] == 'cartovox-city-water'
    chunk = call('GET', f'/api/cities/{city_id}/chunks/d1', library)
    assert chunk.content_type == 'application/gzip'
    assert hashlib.sha256(gzip.decompress(chunk.body)).hexdigest() == header['plan']['districts'][0]['sha256']
    terrain = call('GET', f'/api/cities/{city_id}/terrain', library)
    assert len(gzip.decompress(terrain.body)) == 2 * header['terrain']['cols'] * header['terrain']['rows']
    assert call('GET', f'/api/cities/{city_id}/chunks/d9', library).status == 404

    # A header-only save: the chunks on disk are still the ones it names.
    renamed = {'document': {**header, 'name': 'Renamed'}, 'base_revision': 1}
    saved = call('POST', f'/api/cities/{city_id}', library, renamed)
    assert saved.status == 200, saved.body
    assert saved.body['document']['revision'] == 2 and saved.body['document']['name'] == 'Renamed'
    # Saving over a revision someone else replaced is a conflict.
    stale = call('POST', f'/api/cities/{city_id}', library, renamed)
    assert stale.status == 409
    # A district whose chunk changed must send it.
    changed = copy.deepcopy(saved.body['document'])
    changed['plan']['districts'][0]['sha256'] = 'f' * 64
    refused = call('POST', f'/api/cities/{city_id}', library, {'document': changed, 'base_revision': 2})
    assert refused.status == 400 and 'must be sent' in refused.body['error']

    assert call('POST', f'/api/cities/{city_id}/trash', library, {}).status == 200
    assert call('GET', '/api/cities', library).body['cities'] == []
    assert call('GET', f'/api/cities/{city_id}', library).status == 404


def test_a_save_must_carry_chunks_that_match_their_district(library, body):
    wrong = copy.deepcopy(body)
    raw = bytearray(gzip.decompress(base64.b64decode(wrong['chunks']['d1'])))
    raw[-1] ^= 0xff
    wrong['chunks']['d1'] = base64.b64encode(gzip.compress(bytes(raw))).decode()
    refused = call('POST', '/api/cities', library, wrong)
    assert refused.status == 400 and 'not the one its district records' in refused.body['error']
    missing = copy.deepcopy(body)
    del missing['terrain']
    assert call('POST', '/api/cities', library, missing).status == 400
    bomb = copy.deepcopy(body)
    bomb['terrain']['height'] = base64.b64encode(gzip.compress(b'\0' * (64 << 20))).decode()
    assert 'too large' in call('POST', '/api/cities', library, bomb).body['error']
    assert call('GET', '/api/cities/../../etc', library).status in (400, 404)
    assert call('GET', '/api/cities/city_nothex', library).status == 400
    assert call('GET', '/api/cities', library).body['cities'] == []


def test_a_world_city_lives_in_its_world_under_its_place(tmp_path, monkeypatch, body):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world = build_professionalization_world(tmp_path)
    worlds = world.parent
    created = call('POST', '/api/cities', worlds, {**copy.deepcopy(body), 'world_id': world.name, 'place_id': 'C1'})
    assert created.status == 201, created.body
    assert created.body['document']['id'] == 'C1'
    assert (world / 'cities' / 'C1' / 'city.json').is_file()
    # Nothing was written to the blank-city library.
    assert not (tmp_path / 'data' / 'cities').exists() or not any((tmp_path / 'data' / 'cities').iterdir())
    again = call('POST', '/api/cities', worlds, {**copy.deepcopy(body), 'world_id': world.name, 'place_id': 'C1'})
    assert again.status == 409
    listed = call('GET', '/api/cities', worlds, query={'world_id': [world.name]}).body['cities']
    assert [row['id'] for row in listed] == ['C1']
    assert call('GET', '/api/cities/C1', worlds, query={'world_id': [world.name]}).status == 200
    assert call('GET', '/api/cities/C1', worlds).status == 400  # not a blank city id
    assert call('GET', '/api/cities', worlds, query={'world_id': ['no-such-world']}).status == 404
    bad_place = call('POST', '/api/cities', worlds, {**copy.deepcopy(body), 'world_id': world.name, 'place_id': '../x'})
    assert bad_place.status == 400


def test_the_city_site_reads_real_ground_and_the_browser_decodes_it(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = {p.relative_to(world): p.read_bytes() for p in world.rglob('*') if p.is_file()}
    answer = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site',
                                       query={'cell_m': ['20'], 'extent_m': ['2000']}, worlds_root=str(tmp_path))
    assert answer.status == 200, answer.body
    site = answer.body
    assert site['format'] == 'cartovox-city-site' and site['version'] == 1
    assert site['site']['world_id'] == world.name and site['site']['place_id'] == 'C1'
    assert site['site']['level'] == 'world' and site['site']['source_cell_m'] > 1000
    terrain = site['terrain']
    assert terrain['cols'] == terrain['rows'] == 100 and terrain['cell_m'] == 20
    heights = gzip.decompress(base64.b64decode(terrain['height']['data']))
    # Real ground now (world/city_site.py), not one constant height.
    assert len(heights) == 2 * 100 * 100
    assert site['recipe']['settlement']['name'] == 'Westhaven'
    # A read: the world is untouched.
    assert before == {p.relative_to(world): p.read_bytes() for p in world.rglob('*') if p.is_file()}
    # The browser reads the same field back through TerrainField.
    import json
    decoded = run(f"""
const field=await terrain.fieldFromSite({json.dumps(site)});
const zlib=await import('node:zlib');
const raw=new Int16Array(Uint8Array.from(Buffer.from(zlib.gunzipSync(Buffer.from({json.dumps(terrain['height']['data'])},'base64')))).buffer);
const c=field.cols>>1, r=field.rows>>1;
const near=[raw[(r-1)*field.cols+c-1],raw[(r-1)*field.cols+c],raw[r*field.cols+c-1],raw[r*field.cols+c]].map(v=>v/10);
out({{cols:field.cols,decoded:field.heightAt([0,0]),low:Math.min(...near),high:Math.max(...near)}});
""")
    assert decoded['cols'] == 100
    # The centre lies between the four middle cells of the stored grid
    # (int16 decimetres); the field interpolates among them.
    assert decoded['low'] - 1e-6 <= decoded['decoded'] <= decoded['high'] + 1e-6
    refused = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site',
                                        query={'extent_m': ['100']}, worlds_root=str(tmp_path))
    assert refused.status == 400
    missing = dispatch_world_read_route(f'/api/worlds/{world.name}/places/nowhere/city-site',
                                        query={}, worlds_root=str(tmp_path))
    assert missing.status == 400


def test_a_city_of_districts_saves_only_the_district_an_edit_changed(library):
    """A metropolis is many chunks; after one district is regenerated only its chunk is sent."""
    result = run("""
const generated=await city.generateCity(inputFor(45000));
const target=generated.header.plan.districts.find(d=>d.type!=='network');
const edited=await commands.apply(generated,{type:'regenerate-district',district:target.id});
const changed=await doc.packForSave(edited.doc,{districts:edited.patch.districts});
out({first:await doc.packForSave(generated),changed,patch:edited.patch.districts});
""")
    created = call('POST', '/api/cities', library, result['first'])
    assert created.status == 201, created.body
    header = created.body['document']
    assert len(header['plan']['districts']) > 2
    folder = library.parent / 'cities' / header['id']
    assert len(list((folder / 'districts').iterdir())) == len(header['plan']['districts'])
    body = result['changed']
    assert sorted(body['chunks']) == result['patch'] and len(result['patch']) == 1
    del body['terrain']
    body['document']['id'] = header['id']
    saved = call('POST', f"/api/cities/{header['id']}", library, {**body, 'base_revision': header['revision']})
    assert saved.status == 200, saved.body
    district = next(d for d in saved.body['document']['plan']['districts'] if d['id'] == result['patch'][0])
    chunk = call('GET', f"/api/cities/{header['id']}/chunks/{district['id']}", library)
    assert hashlib.sha256(gzip.decompress(chunk.body)).hexdigest() == district['sha256'] and district['revision'] == 1


def test_a_city_with_drawn_ground_saves_the_ground_under_its_edits(library):
    """terrain/base.i16.gz and water.json's base round-trip; the author's locks are kept."""
    result = run("""
const intent={terrainEdits:[{op:'raise',centre:[200,0],radius:250,amount_m:30}]};
const made=await city.generateCity({...inputFor(4000),terrain:null,intent,author:{locks:['d1:building:2']}});
out({body:await doc.packForSave(made),base:[...made.terrainFiles.base.height.slice(0,8)]});
""")
    body = result['body']
    assert body['document']['terrain']['base'] == 'terrain/base.i16.gz' and body['terrain']['water']['base']['bodies'] == []
    created = call('POST', '/api/cities', library, body)
    assert created.status == 201, created.body
    header = created.body['document']
    assert header['author'] == {'locks': ['d1:building:2']}
    base = call('GET', f"/api/cities/{header['id']}/terrain", library, query={'layer': ['base']})
    assert base.status == 200 and list(gzip.decompress(base.body)[:8]) == result['base']
    edited = gzip.decompress(call('GET', f"/api/cities/{header['id']}/terrain", library).body)
    assert edited != gzip.decompress(base.body)
    read = call('GET', f"/api/cities/{header['id']}", library)
    assert read.body['water']['base']['format'] == 'cartovox-city-water'
    # A save that claims edited ground must carry it.
    broken = copy.deepcopy(body)
    del broken['terrain']['base']
    refused = call('POST', '/api/cities', library, broken)
    assert refused.status == 400
