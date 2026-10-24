"""Native Atlas download, edited collection import and recoverable source UI."""
import json
import zipfile

import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_map_objects import item
from test_transform_handles_flow import setup
from test_atlas_vtt import native_bundle, opened, rewrite
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def test_scene_download_and_atlas_import_keep_editable_data_and_original(atlas_page, tmp_path):
    page, _ = setup(atlas_page, tmp_path, [
        item(id='wall', kind='path', points=[[-1, 0], [1, 0]], x=50, y=50, size=30, height=10),
        item(id='door', kind='door', x=30, y=40, size=5, door_state='locked'),
    ], 'wide')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    reveal(page, '#scene-vtt'); page.locator('#scene-vtt').evaluate('el => el.open = true')
    with page.expect_download(timeout=60000) as event:
        page.locator('#scene-vtt-atlas').click()
    output = tmp_path / event.value.suggested_filename; event.value.save_as(output)
    assert output.name.endswith('.atlas-collection.zip')
    _, native, _ = opened(output.read_bytes())
    assert len(native['objects']['walls']) == 2 and native['grid']['unitType'] == 'feet'
    assert any(wall.get('locked') for wall in native['objects']['walls'].values())
    expect(page.locator('#scene-vtt-status')).to_contain_text('Import collection')
    page.locator('#scene-back').click()
    original = native_bundle(); incoming = tmp_path / 'edited.atlas-collection.zip'; incoming.write_bytes(original)
    page.locator('#scene-atlas-import').set_input_files(incoming)
    expect(page.locator('#scene-title')).to_have_text('Vault cave', timeout=30000)
    reveal(page, '#scene-connections'); page.locator('#scene-connections').evaluate('el => el.open = true')
    expect(page.locator('#scene-atlas-source')).to_be_visible()
    page.locator('#scene-atlas-source').evaluate('el => el.open = true')
    note = page.locator('#scene-atlas-notes details'); note.evaluate('el => el.open = true')
    expect(note).to_contain_text('Do not wake the wyrm')
    with page.expect_download() as event:
        page.locator('#scene-atlas-original').click()
    assert open(event.value.path(), 'rb').read() == original
    page.locator('#scene-atlas-source').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'atlas-import-notes.png'))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    rows = page.evaluate("async () => (await (await fetch('/api/scenes')).json()).scenes")
    assert len(rows) == 2
    imported = next(row for row in rows if row.get('atlas_vtt_source'))
    documents = page.evaluate("async id => (await (await fetch('/api/scenes/' + id + '/map-documents')).json())", imported['id'])
    assert documents['documents']


def test_multi_scene_collection_offers_a_choice_before_saving(atlas_page, tmp_path):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    expect(page.locator('#scene-create-submit')).to_be_enabled()
    before = page.evaluate("async () => (await (await fetch('/api/scenes')).json()).scenes")
    raw = native_bundle()
    def add_second(files):
        manifest = json.loads(files['manifest.json'])
        first = next(row for row in manifest['files'] if row['role'] == 'scene-map')
        path = first['vaultPath'].replace('map.atlasmap', 'second.atlasmap')
        files['files/' + path] = files['files/' + first['vaultPath']]
        manifest['files'].append({**first, 'vaultPath': path})
        scene = next(asset for asset in manifest['assets'] if asset['type'] == 'scene')
        manifest['assets'].append({**scene, 'id': 'second-scene', 'name': 'Lower caves', 'data': {'mapPath': path}})
        files['manifest.json'] = json.dumps(manifest).encode()
    incoming = tmp_path / 'two-scenes.atlas-collection.zip'; incoming.write_bytes(rewrite(raw, add_second))
    page.locator('#scene-atlas-import').set_input_files(incoming)
    expect(page.locator('#scene-atlas-choices')).to_be_visible(timeout=30000)
    rows = page.evaluate("async () => (await (await fetch('/api/scenes')).json()).scenes")
    assert rows == before
    page.locator('#scene-atlas-choice').select_option(label='Lower caves')
    page.locator('#scene-atlas-import-selected').click()
    expect(page.locator('#scene-title')).to_have_text('Lower caves', timeout=30000)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_settlement_studio_exports_native_atlas_collection(atlas_page, tmp_path):
    from test_settlement_import_flow import open_import, files
    from test_settlement_source import payload
    page = open_import(atlas_page)
    value = payload(); value['geojson']['features'][0]['properties']['kind'] = 'house'
    files(page, tmp_path, value)
    page.get_by_role('button', name='Review settlement', exact=True).click()
    expect(page.locator('#settlement-review')).to_be_visible()
    reveal(page, '#settlement-export-atlas')
    with page.expect_download(timeout=30000) as event:
        page.locator('#settlement-export-atlas').click()
    _, native, _ = opened(open(event.value.path(), 'rb').read())
    assert len(native['objects']['walls']) == 3 and native['background'].endswith('.png')
    assert next(iter(native['objects']['walls'].values()))['p1'] == dict(x=0., y=512.)
    assert native['grid']['unitType'] == 'feet' and native['grid']['unitDistanceOverride'] == pytest.approx(5.)
    expect(page.locator('#settlement-status')).to_contain_text('Import collection')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
