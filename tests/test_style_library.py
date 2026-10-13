"""Saved artwork styles keep their values, refuse bad ones, and never touch a map."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from studio_routes.registry import dispatch_exact_route
from world import style_library as lib

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def values(**changes):
    base = {'stroke': '#2F4858', 'fill': 'none', 'width': 2.5, 'dash': 'dashed',
            'opacity': 0.8, 'blur': 0, 'shadow': 0.3, 'shadow_blur': 4,
            'shadow_x': 2, 'shadow_y': 3, 'shadow_color': '#101010', 'blend': 'multiply',
            'cap': 'square', 'join': 'bevel'}
    base.update(changes)
    return base


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, 'data_root', lambda: tmp_path)
    return tmp_path / 'style-library'


def test_the_saved_fields_are_the_fields_copy_style_carries():
    # One list in Python, one in the browser; a style saved from one must be
    # usable by the other, so they are held equal here.
    source = (ROOT / 'web' / 'render-object-style.js').read_text(encoding='utf-8')
    fields = re.search(r"const FIELDS=(\{.*?\});", source).group(1)
    names = re.findall(r"'([a-z_]+)'", fields.split(':', 1)[1])
    browser = [name for name in names if name not in ('colors', 'lines', 'opacity', 'effects', 'blend')
               or name in ('opacity', 'blend')]
    assert sorted(set(browser)) == sorted(lib.STYLE_FIELDS)


def test_save_list_rename_trash_restore_and_remove(library):
    saved = lib.create('Coastal ink', values(), 'coast, rivers')
    assert saved['values']['stroke'] == '#2f4858', 'colours are normalised the way map objects are'
    listed = lib.listing()
    assert listed['entries'] == [saved] and listed['count'] == 1
    renamed = lib.update({'action': 'metadata', 'id': saved['id'], 'revision': 1,
                          'name': 'Coast, inked', 'tags': 'coast'})['entry']
    assert (renamed['name'], renamed['revision']) == ('Coast, inked', 2)
    assert renamed['values'] == saved['values']
    trashed = lib.update({'action': 'trash', 'id': saved['id'], 'revision': 2})['entry']
    assert trashed['trashed'] and lib.listing()['count'] == 1, 'trash still counts'
    restored = lib.update({'action': 'restore', 'id': saved['id'], 'revision': 3})['entry']
    assert not restored['trashed']
    with pytest.raises(ValueError, match='trash before'):
        lib.update({'action': 'delete', 'id': saved['id'], 'revision': 4})
    lib.update({'action': 'trash', 'id': saved['id'], 'revision': 4})
    assert lib.update({'action': 'delete', 'id': saved['id'], 'revision': 5}) == {'ok': True}
    assert lib.listing()['entries'] == [] and not list(library.iterdir())


@pytest.mark.parametrize('bad', [
    {'stroke': 'red'}, {'width': 0}, {'width': 41}, {'opacity': True}, {'dash': 'wavy'},
    {'blend': 'overlay'}, {'shadow_x': 31}, {'fill': '#12345'},
    {'cap': 'triangle'}, {'join': 'sharp'},
])
def test_a_value_a_map_would_refuse_is_refused_here(library, bad):
    with pytest.raises(ValueError):
        lib.create('Bad', values(**bad))
    assert not library.exists() or not list(library.iterdir())


def test_a_style_carries_appearance_only(library):
    with pytest.raises(ValueError, match='exactly'):
        lib.create('Placed', {**values(), 'x': 10})
    with pytest.raises(ValueError, match='exactly'):
        lib.create('Partial', {k: v for k, v in values().items() if k != 'blend'})
    with pytest.raises(ValueError, match='Style name'):
        lib.create('  ', values())


def test_line_geometry_roundtrips_and_old_library_files_remain_readable(library):
    saved = lib.create('Square and bevel', values())
    assert saved['version'] == 2
    assert lib.listing()['entries'][0]['values']['cap'] == 'square'
    exported = lib.export_document()
    assert exported['version'] == 2
    added = lib.import_document(exported)[0]
    assert added['values'] == saved['values']

    path = library / f"{saved['id']}.json"
    legacy = {**saved, 'version': 1,
              'values': {key: saved['values'][key] for key in lib.LEGACY_STYLE_FIELDS}}
    path.write_text(json.dumps(legacy), encoding='utf-8')
    original = path.read_bytes()
    restored = next(row for row in lib.listing()['entries'] if row['id'] == saved['id'])
    assert (restored['values']['cap'], restored['values']['join']) == ('auto', 'round')
    assert path.read_bytes() == original, 'listing must not rewrite old library files'
    old_export = {'format': lib.EXPORT_FORMAT, 'version': 1,
                  'styles': [{'name': 'Legacy', 'tags': '', 'values': legacy['values']}]}
    old_import = lib.import_document(old_export)[0]
    assert (old_import['values']['cap'], old_import['values']['join']) == ('auto', 'round')
    updated = lib.update({'id': saved['id'], 'revision': 1, 'action': 'metadata',
                          'name': 'Legacy renamed'})['entry']
    assert updated['version'] == 2
    assert next(row for row in lib.listing()['entries'] if row['id'] == saved['id']) == updated


def test_current_styles_cannot_silently_drop_line_geometry(library):
    saved = lib.create('Current', values())
    path = library / f"{saved['id']}.json"
    saved['values'].pop('cap')
    path.write_text(json.dumps(saved), encoding='utf-8')
    assert lib.listing()['damaged'] == [saved['id']]
    with pytest.raises(ValueError, match='exactly'):
        lib.import_document({'format': lib.EXPORT_FORMAT, 'version': 2,
                             'styles': [{'name': 'Incomplete', 'tags': '', 'values': saved['values']}]})


def test_stale_edits_conflict_and_unknown_ids_are_refused(library):
    saved = lib.create('Old', values())
    lib.update({'action': 'metadata', 'id': saved['id'], 'revision': 1, 'name': 'New'})
    with pytest.raises(lib.Conflict):
        lib.update({'action': 'trash', 'id': saved['id'], 'revision': 1})
    with pytest.raises(ValueError, match='Invalid'):
        lib.update({'action': 'trash', 'id': '../escape', 'revision': 1})
    with pytest.raises(FileNotFoundError):
        lib.update({'action': 'trash', 'id': 'style_' + '0' * 32, 'revision': 1})


def test_export_carries_saved_styles_and_import_adds_all_or_nothing(library):
    kept = lib.create('River ink', values(stroke='#1d4e89'), 'rivers')
    gone = lib.create('Discarded', values())
    lib.update({'action': 'trash', 'id': gone['id'], 'revision': 1})
    exported = lib.export_document()
    assert exported['format'] == 'cartovox-style-presets'
    assert exported['styles'] == [{'name': 'River ink', 'tags': 'rivers', 'values': kept['values']}]

    # A file with one bad style adds nothing at all.
    broken = json.loads(json.dumps(exported))
    broken['styles'].append({'name': 'Broken', 'tags': '', 'values': values(width=99)})
    before = sorted(path.name for path in library.iterdir())
    with pytest.raises(ValueError, match='Style 2'):
        lib.import_document(broken)
    assert sorted(path.name for path in library.iterdir()) == before

    added = lib.import_document(exported)
    assert [entry['name'] for entry in added] == ['River ink']
    assert added[0]['id'] != kept['id'], 'an import is a new entry, never an overwrite'
    names = [entry['name'] for entry in lib.listing()['entries'] if not entry['trashed']]
    assert names == ['River ink', 'River ink']
    with pytest.raises(ValueError, match='saved styles file'):
        lib.import_document({'format': 'atlas-map-structure', 'version': 1, 'styles': []})


def test_the_library_has_a_ceiling_that_includes_trash(library, monkeypatch):
    monkeypatch.setattr(lib, 'MAX_ENTRIES', 2)
    lib.create('One', values())
    lib.create('Two', values())
    with pytest.raises(ValueError, match='full'):
        lib.create('Three', values())
    with pytest.raises(ValueError, match='full'):
        lib.import_document(lib.export_document())


def test_a_damaged_file_is_reported_not_removed(library):
    saved = lib.create('Fine', values())
    damaged = library / ('style_' + 'a' * 32 + '.json')
    damaged.write_text('{"not": "a style"}', encoding='utf-8')
    listed = lib.listing()
    assert [row['id'] for row in listed['entries']] == [saved['id']]
    assert listed['damaged'] == ['style_' + 'a' * 32]
    assert damaged.exists()


def test_the_library_moves_with_the_save_folder(library, monkeypatch, tmp_path):
    from world import paths
    saved = lib.create('Moves', values())
    old_root = library.parent
    monkeypatch.setattr(paths, 'data_root', lambda: old_root)
    monkeypatch.setattr(paths, 'storage_preference_path', lambda: old_root / 'storage-pref.json')
    target = tmp_path / 'new-location'
    paths.set_data_root_preference(target)
    moved = target / 'style-library' / f"{saved['id']}.json"
    assert moved.read_bytes() == (library / f"{saved['id']}.json").read_bytes()


def test_http_routes_save_list_export_import_and_conflict(library):
    url = '/api/style-library'
    saved = dispatch_exact_route('POST', url, body={'action': 'save', 'name': 'Route ink', 'values': values()})
    assert saved.status == 201
    identifier = saved.body['entry']['id']
    assert dispatch_exact_route('GET', url).body['count'] == 1
    exported = dispatch_exact_route('GET', url, query={'export': ['1']}).body
    assert exported['styles'][0]['name'] == 'Route ink'
    imported = dispatch_exact_route('POST', url, body={'action': 'import', 'document': exported})
    assert imported.status == 201 and len(imported.body['entries']) == 1
    assert dispatch_exact_route('POST', url, body={'action': 'trash', 'id': identifier, 'revision': 9}).status == 409
    assert dispatch_exact_route('POST', url, body={'action': 'save', 'name': 'x', 'values': {}}).status == 400


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_using_a_saved_style_hands_its_values_to_copy_style_and_changes_nothing_else():
    module = (ROOT / 'web' / 'render-style-library.js').as_posix()
    script = f"""
      const api=require({json.dumps(module)});
      const nodes=new Map();
      function el(id){{if(!nodes.has(id)){{const listeners={{}};nodes.set(id,{{id,value:'',hidden:false,disabled:false,
        textContent:'',open:false,files:[],children:[],
        addEventListener(e,fn){{listeners[e]=fn;}},removeEventListener(){{}},
        replaceChildren(){{this.children=[];}},append(c){{this.children.push(c);}},
        fire(e,arg){{return listeners[e]&&listeners[e](arg||{{target:this}});}}}});}}return nodes.get(id);}}
      el('style-library-filter').value='active';
      const document={{getElementById:el,createElement:()=>({{}}),body:{{append(){{}}}}}};
      const entry={{id:'style_'+'1'.repeat(32),revision:1,name:'Coastal ink',tags:'coast',trashed:false,
        values:{{stroke:'#2f4858',fill:'none',width:2.5,dash:'dashed',opacity:0.8,blur:0,shadow:0.3,
        shadow_blur:4,shadow_x:2,shadow_y:3,shadow_color:'#101010',blend:'multiply'}}}};
      const requests=[];
      const request=async(url,options)=>{{requests.push([url,options?.method||'GET']);
        return {{ok:true,async json(){{return {{entries:[entry],damaged:[],count:1,max_entries:500}};}}}};}};
      const used=[];
      const library=api.create({{document,request,URL:{{}},copied:()=>null,onUse:s=>used.push(s),confirm:null}});
      library.init();
      el('style-library-panel').open=true;
      el('style-library-panel').fire('toggle');
      setTimeout(()=>{{
        el('btn-style-library-use').fire('click');
        process.stdout.write(JSON.stringify({{used,requests,info:el('style-library-info').textContent,
          saveDisabled:el('btn-style-library-save').disabled}}));
      }},20);
    """
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=60, check=True)
    out = json.loads(result.stdout)
    assert out['requests'] == [['/api/style-library', 'GET']], 'using a style sends nothing to the server'
    assert out['used'] == [{'name': 'Coastal ink', 'saved': True, 'values': {
        'stroke': '#2f4858', 'fill': 'none', 'width': 2.5, 'dash': 'dashed', 'opacity': 0.8,
        'blur': 0, 'shadow': 0.3, 'shadow_blur': 4, 'shadow_x': 2, 'shadow_y': 3,
        'shadow_color': '#101010', 'blend': 'multiply'}}]
    assert out['info'].startswith('Ink #2f4858, no fill, 2.5 px dashed line, 80% opacity')
    assert out['saveDisabled'] is True, 'nothing is copied, so there is nothing to save'
