"""Saved structures work across scenes, reloads, trash and portable transfer."""
import json
import shutil
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import open_structures, structure_file, read_recipe
from test_standalone_scene_flow import navigating

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e


def open_library(page):
    open_structures(page)
    reveal(page,'#btn-library-refresh')
    page.wait_for_function("!document.querySelector('#btn-library-refresh').disabled")


def setup(atlas_page):
    shutil.rmtree(atlas_page.server.data_root/'structure-library',ignore_errors=True)
    page=open_scene(atlas_page);open_library(page);return page


def test_saved_structure_cross_scene_reload_and_portable_export(atlas_page,tmp_path):
    page=setup(atlas_page)
    page.locator('#render-structure-import').set_input_files(structure_file(tmp_path))
    page.locator('#render-structure-status').get_by_text('Tower courtyard',exact=False).wait_for()
    page.locator('#structure-library-save-tags').fill('fortress, courtyard')
    page.locator('#btn-library-save-loaded').click()
    page.locator('#structure-library-status').get_by_text('Saved Tower courtyard',exact=False).wait_for()
    assert page.locator('#render-object-list option').count()==0
    page.wait_for_function("document.querySelector('#structure-library-preview').naturalWidth>0")
    assert 'Loaded structure: Tower courtyard' in page.locator('#structure-library-info').inner_text()
    page.locator('#scene-back').click();page.locator('#scene-name').fill('Library destination')
    page.get_by_role('button',name='Create scene',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    if not page.locator('#render-object-canvas').is_visible():open_object_panel(page)
    open_library(page)
    assert page.locator('#btn-structure-center').is_disabled()
    page.locator('#structure-library-search').fill('fortress')
    assert page.locator('#structure-library-list option').count()==1
    page.locator('#btn-library-load').click()
    page.locator('#structure-library-status').get_by_text('Loaded Tower courtyard',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    before=read_recipe(page,tmp_path)
    assert len(before['objects'])==2 and len(before['assets'])==1
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Library destination',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    if not page.locator('#render-object-canvas').is_visible():open_object_panel(page)
    open_library(page)
    page.wait_for_function("document.querySelectorAll('#structure-library-list option').length===1")
    with page.expect_download() as download:page.locator('#btn-library-export').click()
    exported=tmp_path/'saved-structure.json';download.value.save_as(exported)
    value=json.loads(exported.read_text());assert value['format']=='atlas-map-structure' and len(value['assets'])==1
    assert value['objects'][1]['locked'] and not value['objects'][1]['visible']
    recovered=read_recipe(page,tmp_path,'recovered.json')
    assert recovered['objects']==before['objects'] and recovered['assets']==before['assets']


def test_selection_metadata_trash_restore_delete_leave_map_unchanged(atlas_page,tmp_path):
    page=setup(atlas_page);page.locator('#btn-object-add').click()
    page.locator('#render-structure-name').fill('Watchtower')
    page.locator('#btn-library-save-selection').click()
    page.locator('#structure-library-status').get_by_text('Saved Watchtower',exact=False).wait_for()
    page.locator('#structure-library-name').fill('Hill keep')
    page.locator('#structure-library-tags').fill('defence, mountain')
    page.locator('#btn-library-metadata').click()
    page.locator('#structure-library-status').get_by_text('Saved library name and tags.',exact=False).wait_for()
    page.locator('#structure-library-search').fill('missing');assert page.locator('#structure-library-list option').count()==0
    page.locator('#structure-library-search').fill('defence');assert page.locator('#structure-library-list option').count()==1
    page.locator('#btn-library-load').click()
    page.locator('#structure-library-status').get_by_text('Loaded Hill keep',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    original=read_recipe(page,tmp_path)
    page.locator('#btn-library-trash').click()
    page.locator('#structure-library-status').get_by_text('Moved to library trash.',exact=False).wait_for()
    assert page.locator('#structure-library-list option').count()==0
    page.locator('#structure-library-filter').select_option('trash')
    assert page.locator('#structure-library-list option').count()==1
    page.locator('#btn-library-restore').click()
    page.locator('#structure-library-status').get_by_text('Restored.',exact=False).wait_for()
    page.locator('#structure-library-filter').select_option('active')
    assert page.locator('#structure-library-name').input_value()=='Hill keep'
    page.locator('#btn-library-trash').click()
    page.locator('#structure-library-status').get_by_text('Moved to library trash.',exact=False).wait_for()
    page.locator('#structure-library-filter').select_option('trash')
    page.locator('#btn-library-delete').click()
    page.locator('#scene-confirm').get_by_role('button',name='Cancel',exact=True).click()
    assert page.locator('#structure-library-list option').count()==1
    page.locator('#btn-library-delete').click()
    page.locator('#scene-confirm').get_by_role('button',name='Remove permanently',exact=True).click()
    page.locator('#structure-library-status').get_by_text('Library entry permanently removed.',exact=False).wait_for()
    assert page.locator('#structure-library-list option').count()==0
    after=read_recipe(page,tmp_path,'after.json')
    assert after['objects']==original['objects'] and after['assets']==original['assets']
    assert page.locator('#btn-structure-center').is_enabled()  # loaded copy independent of library deletion
    panel=page.locator('#structure-library-panel');panel.scroll_into_view_if_needed()
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'structure-library.png'))


def test_late_library_load_cannot_replace_a_newly_loaded_file(atlas_page,tmp_path):
    page=setup(atlas_page);page.locator('#btn-object-add').click()
    page.locator('#render-structure-name').fill('Older saved tower')
    page.locator('#btn-library-save-selection').click()
    page.locator('#structure-library-status').get_by_text('Saved Older saved tower',exact=False).wait_for()
    pending=[]
    page.route('**/api/structure-library?id=*',lambda route:pending.append(route))
    # Change the loaded file only after the library read is genuinely in flight.
    with page.expect_request('**/api/structure-library?id=*'):
        page.locator('#btn-library-load').click()
    assert len(pending)==1
    page.locator('#render-structure-import').set_input_files(structure_file(tmp_path))
    page.locator('#render-structure-status').get_by_text('Tower courtyard',exact=False).wait_for()
    pending[0].continue_()
    page.locator('#structure-library-status').get_by_text('changed during loading',exact=False).wait_for()
    assert 'Tower courtyard' in page.locator('#render-structure-status').inner_text()
    page.unroute('**/api/structure-library?id=*')
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==3


def test_the_whole_structure_library_travels_as_one_file_and_imports_once(atlas_page,tmp_path):
    page=setup(atlas_page)
    page.locator('#render-structure-import').set_input_files(structure_file(tmp_path))
    page.locator('#render-structure-status').get_by_text('Tower courtyard',exact=False).wait_for()
    page.locator('#structure-library-save-tags').fill('fortress, courtyard')
    page.locator('#btn-library-save-loaded').click()
    page.locator('#structure-library-status').get_by_text('Saved Tower courtyard',exact=False).wait_for()
    reveal(page,'#btn-library-export-all')
    with page.expect_download() as download:page.locator('#btn-library-export-all').click()
    path=tmp_path/'cartovox-structure-library.json';download.value.save_as(path)
    archive=json.loads(path.read_text())
    assert archive['format']=='cartovox-structure-library' and len(archive['entries'])==1
    assert archive['entries'][0]['tags']=='fortress, courtyard' and archive['entries'][0]['structure']['name']=='Tower courtyard'
    status=page.locator('#structure-library-status')
    status.get_by_text('Exported 1 saved structure',exact=False).wait_for()
    page.locator('#structure-library-import').set_input_files(path)
    status.get_by_text('Imported 0 structures; 1 already in the library were skipped',exact=False).wait_for()
    page.locator('#btn-library-trash').click();status.get_by_text('Moved to library trash',exact=False).wait_for()
    page.locator('#structure-library-filter').select_option('trash')
    page.locator('#btn-library-delete').click();page.locator('#scene-confirm').get_by_role('button',name='Remove permanently',exact=True).click()
    status.get_by_text('Library entry permanently removed',exact=False).wait_for()
    page.locator('#structure-library-import').set_input_files(path)
    status.get_by_text('Imported 1 structure.',exact=False).wait_for()
    assert page.locator('#structure-library-list option').count()==1
    assert page.locator('#structure-library-tags').input_value()=='fortress, courtyard'
    # A single structure file comes in the same way.
    page.locator('#structure-library-import').set_input_files(structure_file(tmp_path))
    status.get_by_text('Imported 1 structure.',exact=False).wait_for()
    assert page.locator('#structure-library-list option').count()==2
