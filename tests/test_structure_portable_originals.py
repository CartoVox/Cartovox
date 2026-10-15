"""Single structure transfers preserve saved source bytes or refuse explicitly."""
import base64
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import threading

import pytest
from PIL import Image

from world import map_art, map_documents as docs, render_studio, scene_projects as scenes, structure_library as lib
from studio_routes.registry import dispatch_exact_route
from test_map_structures import structure


def with_original(tmp_path, color='navy'):
    data = io.BytesIO(); Image.new('RGBA', (1024, 1024), color).save(data, format='PNG')
    raw = data.getvalue(); name = f'original-{hashlib.sha256(raw).hexdigest()}.png'
    folder = tmp_path / color; folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(raw)
    spec = structure(); spec['assets'][0]['original'] = {'file': name, 'side': 1024}
    return spec, folder, name, raw


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, 'data_root', lambda: tmp_path / 'source')
    return tmp_path


def node(tmp_path, raw, script):
    input_file = tmp_path / 'portable-input.json'
    input_file.write_text(json.dumps({'raw': raw, 'catalog': render_studio.catalog()}))
    run = subprocess.run(['node', '-e', "const fs=require('fs'),assert=require('node:assert/strict'),api=require('./web/render-structures.js');const {raw,catalog}=JSON.parse(fs.readFileSync(process.argv[1]));" + script,
                          str(input_file)], cwd=Path(__file__).parents[1], text=True, capture_output=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout) if run.stdout else None


def test_http_export_clean_library_import_and_actual_placement_keep_exact_bytes(library, monkeypatch):
    spec, folder, name, original = with_original(library)
    saved = lib.create(spec, 'original etching', originals_from=folder)
    response = dispatch_exact_route('GET', '/api/structure-library', query={'id': [saved['id']], 'originals': ['1']})
    assert response.status == 200
    entry = {'structure': response.body['structure'], 'tags': saved['tags'],
             'source': saved['source'], 'originals': response.body['originals']}
    assert base64.b64decode(entry['originals'][name].split(',', 1)[1]) == original
    archive = {'format': lib.ARCHIVE_FORMAT, 'version': 1, 'entries': [entry]}
    placed = node(library, archive, "const p=api.decodePortable(raw,catalog);let id=0;process.stdout.write(JSON.stringify(api.place(p.structure,[],[],{x:50,y:50,height:1000},catalog,()=>`placed-${++id}`)));")
    # A genuinely separate local library/profile has none of the source files.
    destination = library / 'clean'
    monkeypatch.setattr(lib, 'data_root', lambda: destination)
    monkeypatch.setattr(scenes, 'data_root', lambda: destination)
    imported = lib.import_entries([entry])['added'][0]
    assert lib.read(imported['id'])['structure'] == spec
    assert (lib.folder(imported['id']) / name).read_bytes() == original
    scene = scenes.create('Portable destination'); project = scenes.resolve(scene['id'])
    assert lib.adopt_originals(imported['id'], project) == {'copied': 1}
    document = docs.read_document(project, 'composition')
    document['settings']['appearance'].update(placed)
    document['settings']['appearance'].pop('ids', None)
    document['settings']['appearance'].pop('adjusted', None)
    saved_document = docs.save_document(project, document)
    restored = docs.read_document(project, 'composition')
    assert restored == saved_document
    assert restored['settings']['appearance']['assets'][0]['original']['file'] == name
    assert (project / 'map_documents' / name).read_bytes() == original
    assert hashlib.sha256((project / 'map_documents' / name).read_bytes()).hexdigest() == name[9:-4]
    # A large placed stamp actually reads the restored original, rather than
    # quietly drawing its tiny working PNG.
    assets = restored['settings']['appearance']['assets']
    painted = map_art.ArtReader(assets, project / 'map_documents')(assets[0]['id'], 1024)
    assert painted.size == (1024, 1024) and painted.getpixel((500, 500)) == (0, 0, 128, 255)
    assert lib.import_entries([entry]) == {'added': [], 'skipped': [spec['name']]}


@pytest.mark.parametrize('damage', ['missing', 'corrupt', 'symlink', 'wrong-side'])
def test_export_refuses_broken_original_without_changing_saved_entry(library, damage):
    spec, folder, name, raw = with_original(library)
    if damage == 'wrong-side': spec['assets'][0]['original']['side'] = 900
    saved = lib.create(spec, originals_from=folder)
    path = lib.folder(saved['id']) / name
    before = (lib.folder(saved['id']) / 'structure.json').read_bytes()
    if damage == 'missing': path.unlink()
    elif damage == 'corrupt': path.write_bytes(b'not the original PNG')
    elif damage == 'symlink': path.unlink(); path.symlink_to(folder / name)
    response = dispatch_exact_route('GET', '/api/structure-library', query={'id': [saved['id']], 'originals': ['1']})
    assert response.status == 400 and 'original' in response.body['error'].lower()
    assert (lib.folder(saved['id']) / 'structure.json').read_bytes() == before


@pytest.mark.parametrize('damage', ['base64', 'hash', 'wrong-side', 'truncated', 'unreferenced', 'animated'])
def test_import_refuses_original_loss_before_any_entry_is_written(library, damage):
    spec, folder, name, raw = with_original(library)
    encoded = {name: map_art.PREFIX + base64.b64encode(raw).decode()}
    if damage == 'base64': encoded[name] = map_art.PREFIX + '!!invalid!!'
    elif damage == 'hash': encoded[name] = map_art.PREFIX + base64.b64encode(raw + b'changed').decode()
    elif damage == 'wrong-side': spec['assets'][0]['original']['side'] = 900
    elif damage == 'truncated':
        truncated = raw[:80]
        changed = f'original-{hashlib.sha256(truncated).hexdigest()}.png'
        spec['assets'][0]['original']['file'] = changed
        encoded = {changed: map_art.PREFIX + base64.b64encode(truncated).decode()}
    elif damage == 'unreferenced': spec['assets'][0].pop('original')
    elif damage == 'animated':
        stream = io.BytesIO()
        Image.new('RGBA', (1024, 1024), 'red').save(stream, format='PNG', save_all=True,
            append_images=[Image.new('RGBA', (1024, 1024), 'blue')], duration=100, loop=0)
        animated = stream.getvalue(); changed = f'original-{hashlib.sha256(animated).hexdigest()}.png'
        spec['assets'][0]['original']['file'] = changed
        encoded = {changed: map_art.PREFIX + base64.b64encode(animated).decode()}
    with pytest.raises(ValueError, match='original'):
        lib.import_entries([{'structure': structure()}, {'structure': spec, 'originals': encoded}])
    assert not list(lib.root().glob('structure_*'))


def test_a_file_without_its_originals_brings_working_copies(library):
    """A plain structure file names an original it does not carry (an export
    from before structures carried them, or a library archive missing one): it
    loads into a map and imports into a library as ordinary artwork."""
    spec, folder, name, raw = with_original(library)
    plain = deepcopy(spec); del plain['assets'][0]['original']
    decoded = node(library, spec, 'process.stdout.write(JSON.stringify(api.decodePortable(JSON.parse(api.encode(api.validate(raw,catalog))),catalog)));')
    assert decoded == {'structure': plain, 'originals': {}}
    archive = {'format': lib.ARCHIVE_FORMAT, 'version': 1, 'entries': [{'structure': spec, 'originals': {}}]}
    assert node(library, archive, 'process.stdout.write(JSON.stringify(api.decodePortable(raw,catalog)));') == decoded
    added = lib.import_entries([{'structure': spec}, {'structure': {**spec, 'name': 'Archived'}, 'originals': {}}])['added']
    assert [lib.read(entry['id'])['structure']['assets'] for entry in added] == [plain['assets']] * 2
    assert not [path for entry in added for path in lib.folder(entry['id']).glob('original-*.png')]


def test_map_export_carries_the_originals_it_holds(library):
    """The map's own Export structure writes the originals beside the artwork
    that names them, as a one-entry archive both import doors read; one the
    map no longer holds leaves that artwork as its working copy."""
    spec, folder, name, raw = with_original(library)
    other, _, missing, _ = with_original(library, 'red')
    spec['assets'].append({**other['assets'][0], 'id': 'other-art'})
    spec['objects'].append({**spec['objects'][1], 'id': 'other-object', 'asset': 'other-art'})
    data = map_art.PREFIX + base64.b64encode(raw).decode()
    exported = node(library, {'spec': spec, 'originals': {name: data}}, """
      const value=api.validate(raw.spec,catalog);
      const out=api.encodePortable(value,raw.originals,catalog);assert.equal(out.archive,true);
      const portable=api.decodePortable(JSON.parse(out.text),catalog);
      assert.deepEqual(Object.keys(portable.originals),[Object.keys(raw.originals)[0]]);
      assert.equal(api.encodePortable(value,{},catalog).archive,false);
      process.stdout.write(out.text);""")
    entry = exported['entries'][0]
    assert entry['structure']['assets'][0]['original']['file'] == name
    assert 'original' not in entry['structure']['assets'][1] and missing not in entry['originals']
    imported = lib.import_entries([entry])['added'][0]
    assert (lib.folder(imported['id']) / name).read_bytes() == raw


def test_legacy_no_original_file_remains_raw_and_compatible(library):
    saved = lib.create(structure())
    assert lib.read_portable(saved['id'])['originals'] == {}
    decoded = node(library, structure(), 'process.stdout.write(JSON.stringify(api.decodePortable(raw,catalog)));')
    assert decoded == {'structure': structure(), 'originals': {}}


def test_duplicate_import_cannot_report_success_when_existing_original_is_missing(library):
    spec, folder, name, raw = with_original(library)
    saved = lib.create(spec, originals_from=folder)
    exported = lib.read_portable(saved['id'])
    (lib.folder(saved['id']) / name).unlink()
    with pytest.raises(ValueError, match='Nothing was imported'):
        lib.import_entries([{'structure': {**structure(), 'name': 'New entry'}},
                            {'structure': exported['structure'], 'originals': exported['originals']}])
    assert lib.listing()['count'] == 1


def test_direct_chooser_refuses_multistructure_archive_instead_of_dropping_entries(library):
    archive = {'format': lib.ARCHIVE_FORMAT, 'version': 1,
               'entries': [{'structure': structure()}, {'structure': structure()}]}
    node(library, archive, "assert.throws(()=>api.decodePortable(raw,catalog),/Import library/);")


def test_placement_does_not_lose_source_when_working_copy_matches_a_lower_resolution_asset(library):
    spec, folder, name, raw = with_original(library)
    value = node(library, spec, """
      const old={...raw.assets[0],id:'old-working-copy'};delete old.original;
      let id=0;const result=api.place(raw,[],[old],{x:50,y:50,height:1000},catalog,()=>`new-${++id}`);
      assert.equal(result.assets.length,2);
      const used=result.assets.find(a=>a.id===result.objects[0].texture);
      assert.deepEqual(used.original,raw.assets[0].original);
      process.stdout.write(JSON.stringify(result));
    """)
    assert value['assets'][1]['original']['file'] == name


def test_export_snapshot_cannot_mix_concurrent_replacement_sources(library, monkeypatch):
    spec, folder, name, raw = with_original(library)
    replacement, next_folder, next_name, _ = with_original(library, 'red')
    saved = lib.create(spec, originals_from=folder)
    snapshot_read, proceed, writer_started, writer_done = [threading.Event() for _ in range(4)]
    original_read = lib.read
    def pause(identifier):
        result = original_read(identifier)
        if threading.current_thread().name == 'portable-reader':
            snapshot_read.set(); assert proceed.wait(3)
        return result
    monkeypatch.setattr(lib, 'read', pause)
    result, errors = [], []
    def read():
        try: result.append(lib.read_portable(saved['id']))
        except BaseException as error: errors.append(error)
    def write():
        writer_started.set()
        try: lib.update({'action': 'replace', 'id': saved['id'], 'revision': 1,
                         'structure': replacement, 'originals_from': next_folder})
        except BaseException as error: errors.append(error)
        finally: writer_done.set()
    reader = threading.Thread(target=read, name='portable-reader'); reader.start()
    assert snapshot_read.wait(3)
    writer = threading.Thread(target=write); writer.start(); assert writer_started.wait(3)
    assert not writer_done.wait(.03)
    proceed.set(); reader.join(3); writer.join(3)
    assert not errors and not reader.is_alive() and not writer.is_alive()
    assert result[0]['structure']['assets'][0]['original']['file'] == name
    assert list(result[0]['originals']) == [name]
    assert base64.b64decode(result[0]['originals'][name].split(',', 1)[1]) == raw
    assert lib.read(saved['id'])['structure']['assets'][0]['original']['file'] == next_name


def test_a_file_a_map_loads_fits_one_library_import_request():
    """Loading into a map and importing into a library share one size limit:
    the largest portable structure file still fits a single import request."""
    from studio_routes.request import MAX_STRUCTURE_LIBRARY_BODY_BYTES
    from world.endpoint_contract import endpoint_contracts
    run = subprocess.run(['node', '-e', "process.stdout.write(String(require('./web/render-structures.js').PORTABLE_FILE_BYTES))"],
                         cwd=Path(__file__).parents[1], text=True, capture_output=True, timeout=30, check=True)
    assert int(run.stdout) + 1024 < MAX_STRUCTURE_LIBRARY_BODY_BYTES
    route = next(row for row in endpoint_contracts() if row['id'] == 'POST /api/structure-library')
    assert route['request']['max_body_bytes'] == MAX_STRUCTURE_LIBRARY_BODY_BYTES
