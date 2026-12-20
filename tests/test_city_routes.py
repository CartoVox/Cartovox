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
        'city.json', *sorted(d['chunk'] for d in header['plan']['districts']), 'names.json', 'terrain/height.i16.gz', 'terrain/water.json']

    listed = call('GET', '/api/cities', library).body['cities']
    assert [row['id'] for row in listed] == [city_id]
    assert listed[0]['population'] == header['population']['placed']

    read = call('GET', f'/api/cities/{city_id}', library).body
    assert read['document'] == header and read['water']['format'] == 'cartovox-city-water'
    first = header['plan']['districts'][0]['id']
    chunk = call('GET', f'/api/cities/{city_id}/chunks/{first}', library)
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
    first = next(iter(wrong['chunks']))
    raw = bytearray(gzip.decompress(base64.b64decode(wrong['chunks'][first])))
    raw[-1] ^= 0xff
    wrong['chunks'][first] = base64.b64encode(gzip.compress(bytes(raw))).decode()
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
    assert call('GET', '/api/cities/C1', worlds, query={'world_id': [world.name]}).status == 404
    optional = {'world_id': [world.name], 'missing': ['empty']}
    first_open = call('GET', '/api/cities/C1', worlds, query=optional)
    assert first_open.status == 200 and first_open.body == {'document': None}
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
    recent = call('GET', '/api/cities', worlds, query={'recent': ['1']}).body['cities']
    assert recent == [dict(listed[0], world_id=world.name)]
    assert call('GET', '/api/cities', worlds).body['cities'] == []
    assert call('GET', '/api/cities/C1', worlds, query={'world_id': [world.name]}).status == 200
    assert call('GET', '/api/cities/C1', worlds, query=optional).body['document'] == created.body['document']
    assert call('GET', '/api/cities/C1', worlds).status == 400  # not a blank city id
    assert call('GET', '/api/cities', worlds, query={'world_id': ['no-such-world']}).status == 404
    bad_place = call('POST', '/api/cities', worlds, {**copy.deepcopy(body), 'world_id': world.name, 'place_id': '../x'})
    assert bad_place.status == 400


def _saved(world):
    from world.kept_answers import KEPT_DIR
    return {p.relative_to(world): p.read_bytes() for p in world.rglob('*')
            if p.is_file() and p.relative_to(world).parts[0] != KEPT_DIR}


def test_the_city_site_reads_real_ground_and_the_browser_decodes_it(tmp_path):
    world = build_professionalization_world(tmp_path)
    before = _saved(world)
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
    # A read: the world is untouched (its answer is kept beside it).
    assert before == _saved(world)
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
    [lock] = header['author']['locks']
    assert lock.endswith(':building:2') and lock.split(':')[0] in body['chunks']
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



def _site(world, extent_m=None, cell_m=None):
    query = {}
    if extent_m:
        query['extent_m'] = [str(extent_m)]
    if cell_m:
        query['cell_m'] = [str(cell_m)]
    answer = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site', query=query,
                                       worlds_root=str(world.parent))
    assert answer.status == 200, answer.body
    return answer.body


def test_a_world_city_site_read_wider_is_the_same_ground_round_the_place(tmp_path):
    """A city grown past its site has the site read wider: centred on the same place, with
    the same ground where the two overlap, so what was drawn on the first stays put."""
    import numpy as np
    world = build_professionalization_world(tmp_path)
    small, wide = _site(world, 2000, 10), _site(world, 9000, 10)
    heights = []
    for site in (small, wide):
        t = site['terrain']
        heights.append(np.frombuffer(gzip.decompress(base64.b64decode(t['height']['data'])), '<i2')
                       .reshape(t['rows'], t['cols']) / 10)
        assert t['origin'] == [-t['cols'] * t['cell_m'] / 2] * 2
    assert wide['terrain']['cols'] == 900 and small['terrain']['cols'] == 200
    # The small sheet's cells sit 350 cells in from the wide sheet's edge.
    inner = heights[1][350:550, 350:550]
    assert np.median(np.abs(inner - heights[0])) < 2.0
    assert wide['site']['place_id'] == small['site']['place_id'] and wide['site']['lonlat'] == small['site']['lonlat']
    assert any(b['kind'] == 'sea' for b in wide['terrain']['water'])


GROW = """
const editor=await import('./web/city-editor.js');
const {readFileSync,existsSync}=await import('node:fs');
const first=JSON.parse(readFileSync(%(first)s,'utf8'));
const files=terrain.fieldToDocument(await terrain.fieldFromSite(first));
const made=await city.generateCity({version:1,recipe:first.recipe,name:first.recipe.settlement.name,site:first.site,
 terrain:{meta:files.meta,height:files.height,water:files.water}});
let cur={...made,names:editor.namesTable(null)};
// A building the author locked and a hill they drew.
const ringOf=(c,k)=>{const t=c.buildings,o=c.origin,pts=[];for(let v=t.offsets[k];v<t.offsets[k+1];v++)pts.push([+(t.coords[2*v]+o[0]).toFixed(1),+(t.coords[2*v+1]+o[1]).toFixed(1)]);return pts;};
const ward=cur.header.plan.districts.find(d=>d.counts.buildings>=6).id;
const chunk=doc.decodeChunk(cur.chunks.get(ward)),serial=chunk.buildings.serial[5],lockedRing=ringOf(chunk,5);
cur=(await editor.applyCommand(cur,{type:'feature.lock',ids:[ward+':building:'+serial],locked:true})).doc;
cur=(await editor.applyCommand(cur,{type:'intent.add',collection:'terrainEdits',item:{id:'t1',op:'raise',centre:[-300,-300],radius:200,amount_m:25}})).doc;
const asked=[];
const ground=await editor.widerGround(cur,1000000,{runner:city.inlineRunner,readSite:async(extent,cell)=>{
 asked.push([extent,cell]);
 const path=%(sites)s+'/'+extent+'-'+cell+'.json';
 if(!existsSync(path))throw Error('need '+extent+' '+cell);
 return JSON.parse(readFileSync(path,'utf8'));
}});
const grown=await editor.applyCommand(cur,{type:'city.set',changes:{population:1000000,ground}},{runner:city.inlineRunner});
const after=grown.doc,h=after.header;
// Where the locked building stands now.
let found=null;
for(const lock of h.author?.locks||[]){
 const [district,,n]=lock.split(':');
 if(!after.chunks.has(district))continue;
 const c=doc.decodeChunk(after.chunks.get(district)),k=c.buildings.serial.indexOf(Number(n));
 if(k>=0)found=ringOf(c,k);
}
const back=await editor.applyCommand(after,grown.inverse);
out({asked,placed:h.population.placed,target:h.population.target,cols:h.terrain.cols,cell:h.terrain.cell_m,
 origin:h.terrain.origin,site:h.frame.site.place_id,edits:h.intent.terrainEdits.map(e=>e.id),locks:h.author?.locks||[],
 lockedRing,found,diagnostics:h.diagnostics,districts:[...after.chunks.keys()].slice(0,5),undoCols:back.doc.header.terrain.cols,undoPlaced:back.doc.header.population.placed});
"""


def test_a_coastal_world_capital_asked_for_a_million_spreads_over_wider_ground(tmp_path):
    """People in this city on a world city: past what its site holds, the site is read
    wider and the city planned on it reaches about the people asked for, with the
    author's locked building and drawn hill where they were, and undo puts it back."""
    import json
    world = build_professionalization_world(tmp_path)
    first = _site(world)
    sites = tmp_path / 'sites'
    sites.mkdir()
    (tmp_path / 'first.json').write_text(json.dumps(first))
    result = None
    # The wider sites are read as the page asks for them.
    for _ in range(4):
        try:
            result = run(GROW % {'first': json.dumps(str(tmp_path / 'first.json')), 'sites': json.dumps(str(sites))},
                         timeout=300)
            break
        except AssertionError as error:
            need = [line for line in str(error).splitlines() if 'Error: need ' in line]
            assert need, error
            extent, cell = need[-1].split('need ')[1].split()[:2]
            (sites / f'{extent}-{cell}.json').write_text(json.dumps(_site(world, extent, cell)))
    assert result, 'the wider ground was never read'
    assert result['asked'][0][0] > first['terrain']['cols'] * first['terrain']['cell_m']
    assert result['cell'] == 10 and result['origin'] == [-result['cols'] * 5] * 2
    # Near the million asked for, on the coast it stands on.
    assert result['target'] == 1000000 and result['placed'] >= 950000, result['diagnostics']
    assert result['site'] == 'C1' and result['edits'] == ['t1']
    assert result['locks'] and result['found'] == result['lockedRing']
    # Undo puts the city back on its own ground.
    assert result['undoCols'] == first['terrain']['cols'] and result['undoPlaced'] < 100000


def test_an_island_asked_for_more_than_it_holds_plans_what_fits_and_stops_widening():
    """Wider ground cannot add land to an island: the sheet widens to its limit, and the
    plan says the land ran out (the page tells the author how many it holds)."""
    result = run("""
const editor=await import('./web/city-editor.js');
const zlib=await import('node:zlib');
// An island 2.4 km across in open sea, read at any extent.
const asked=[];
const readSite=async(extent,cell)=>{
 asked.push(extent);
 const half=extent/2,isle=1200,sea=[[[-half,-half],[half,-half],[half,-isle],[-half,-isle]],[[-half,isle],[half,isle],[half,half],[-half,half]],
  [[-half,-isle],[-isle,-isle],[-isle,isle],[-half,isle]],[[isle,-isle],[half,-isle],[half,isle],[isle,isle]]];
 const field=terrain.flatField({extent:[-half,-half,extent,extent],cellM:cell,heightM:5,
  water:sea.map((polygon,i)=>({id:'sea-'+i,kind:'sea',polygon,source:'site'}))});
 const files=terrain.fieldToDocument(field);
 return {terrain:{cell_m:cell,origin:files.meta.origin,cols:files.meta.cols,rows:files.meta.rows,provenance:[],
  height:{data:zlib.gzipSync(Buffer.from(files.height)).toString('base64')},water:files.water.bodies,cliffs:[]}};
};
const first=terrain.fieldToDocument(await terrain.fieldFromSite(await readSite(3000,5)));
const site={world_id:'w',place_id:'C1',region_id:null,level:'world',lonlat:[0,0],north_rad:0,source_cell_m:null};
const made=await city.generateCity({version:1,recipe:recipeFor(5000),site,terrain:{meta:first.meta,height:first.height,water:first.water}});
asked.length=0;
const ground=await editor.widerGround({...made,names:editor.namesTable(null)},400000,{runner:city.inlineRunner,readSite});
const grown=await editor.applyCommand({...made,names:editor.namesTable(null)},{type:'city.set',changes:{population:400000,ground}},{runner:city.inlineRunner});
out({asked,placed:grown.doc.header.population.placed,cols:grown.doc.header.terrain.cols,ran:grown.doc.header.diagnostics.some(d=>d.startsWith('The ground ran out'))});
""", timeout=300)
    # Wider and wider, to the 40 km limit at most, then planned on what the island holds.
    assert len(result['asked']) == 3 and result['asked'] == sorted(result['asked']) and result['asked'][-1] <= 40000
    assert result['ran'] and result['placed'] <= 400000


def test_a_city_site_is_kept_and_read_back_as_it_was_sent(tmp_path, monkeypatch):
    """Kept by the saved files it is drawn from (world/kept_answers.py): the
    second read builds nothing and sends the same body, its reading stamped
    with the time it is read."""
    import json
    import re
    import world.city_site as city_site
    from world.manifest import json_safe
    world = build_professionalization_world(tmp_path)

    def read():
        answer = dispatch_world_read_route(f'/api/worlds/{world.name}/places/C1/city-site',
                                           query={'cell_m': ['20'], 'extent_m': ['2000']},
                                           worlds_root=str(tmp_path))
        assert answer.status == 200, answer.body
        return answer.body

    def sent(site):
        return re.sub(r'"captured_at": "[^"]*"', '"captured_at": ""',
                      json.dumps(json_safe(site), allow_nan=False))
    first = read()
    stamped = first['recipe']['worldContext']['source']['captured_at']
    monkeypatch.setattr(city_site, 'city_site', lambda *_a, **_k: pytest.fail('the kept site was built again'))
    second = read()
    assert sent(second) == sent(first)
    assert second['recipe']['worldContext']['source']['captured_at'] >= stamped
    monkeypatch.undo()
    (world / 'world_summary.json').write_bytes((world / 'world_summary.json').read_bytes() + b' ')
    calls = []
    real = city_site.city_site
    monkeypatch.setattr(city_site, 'city_site', lambda *a, **k: calls.append(1) or real(*a, **k))
    read()
    read()
    assert calls == [1]


def test_saved_house_sign_and_keeper_share_a_place_and_legacy_names_still_read(library):
    import json

    body = run("""
const made=await city.generateCity(inputFor(8000));
const first=doc.decodeChunk(made.chunks.values().next().value);
const id=doc.featureId(first.district,'buildings',first.buildings.serial[0]);
made.names={version:1,names:{[id]:'Hall',[id+':keeper']:'Jon',[id+':sign']:'Fox',market:'Square'},locked:[id]};
const saved=await doc.packForSave(made);
out({saved,names:made.names,place:doc.buildingPlace(first,0)});
""")
    for table in (body['saved']['names'], body['names']):
        saved = {**body['saved'], 'names': table}
        result = call('POST', '/api/cities', library, saved)
        assert result.status == 201, result.body
        city_id = result.body['document']['id']
        folder = library.parent / 'cities' / city_id
        raw = json.loads((folder / 'names.json').read_text())
        if 'places' in table:
            key = body['place']['anchor']
            assert raw['places'][key]['at'] == body['place']['at']
            assert raw['names'] == {key: 'Hall', key + ':keeper': 'Jon', key + ':sign': 'Fox', 'market': 'Square'}
            assert raw['locked'] == [key]
        assert call('GET', f'/api/cities/{city_id}', library).body['names'] == body['names']
