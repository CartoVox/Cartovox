"""Shared artwork reuse, recovery, undo and asynchronous navigation safety."""
import json
import shutil
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe
from test_map_objects import png_asset, item
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e

def open_library(page):
    """Reveal the artwork library controls.

    Opening by ancestry rather than by panel name: "Stamps and shapes" became "Draw and
    arrange" when the scene canvas and inspector were unified, and clicking a summary
    toggles it, so calling this twice used to close what the first call opened.
    """
    page.wait_for_selector('#artwork-library-refresh',state='attached')
    # The library sits in the Tool tab of the unified scene inspector, and creating a
    # scene deselects that tab, so the panel is display:none however open its details are.
    tab=page.get_by_role('tab',name='Tool',exact=True)
    if tab.count() and tab.first.get_attribute('aria-selected')!='true':tab.first.click()
    # In the world editor's Render Studio it sits in the Artwork task (0.9.8), so
    # select whichever task tab owns it as well as opening its disclosures.
    page.evaluate("""() => {
      for (const id of ['artwork-library-search', 'artwork-library-refresh', 'render-art-import']) {
        let node = document.getElementById(id);
        while (node) {
          if (node.tagName === 'DETAILS') node.open = true;
          if (node.getAttribute('role') === 'tabpanel' && node.id) {
            const tab = document.querySelector(`[role="tab"][aria-controls="${node.id}"]`);
            if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
          }
          node = node.parentElement;
        }
      }
    }""")
    page.wait_for_function("!document.querySelector('#artwork-library-refresh').disabled")


def setup(atlas_page,tmp_path):
    shutil.rmtree(atlas_page.server.data_root/'artwork-library',ignore_errors=True)
    page=open_scene(atlas_page);open_library(page)
    path=tmp_path/'one-art.json';path.write_text(json.dumps(dict(format='cartovox-art-pack',version=1,assets=[{**png_asset(),'name':'Moss tile','pack':'Nature','tags':'green'}])))
    page.locator('#render-art-import').set_input_files(path)
    page.locator('#render-art-status').get_by_text('Art pack imported.',exact=False).wait_for()
    page.locator('#artwork-library-save').click()
    page.locator('#artwork-library-status').get_by_text('Saved Moss tile',exact=False).wait_for()
    return page

def new_scene(page,name):
    page.locator('#scene-back').click();page.locator('#scene-name').fill(name)
    page.get_by_role('button',name='Create scene',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    open_library(page)

def status(page,text):
    reveal(page,'#artwork-library-status')
    page.locator('#artwork-library-status').get_by_text(text,exact=False).wait_for()

def test_cross_scene_stamps_textures_undo_reload_and_export(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path);new_scene(page,'Artwork destination')
    page.locator('#artwork-library-search').fill('Nature')
    assert page.locator('#artwork-library-list option').count()==1
    page.wait_for_function("document.querySelector('#artwork-library-preview').naturalWidth>0")
    page.locator('#artwork-library-stamp').click();status(page,'Placed saved artwork')
    assert page.locator('#render-object-list option').count()==1 and page.locator('#render-art-list option').count()==1
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==0 and page.locator('#render-art-list option').count()==0
    page.locator('#btn-object-redo').click()
    page.locator('#render-art-name').fill('Local moss');page.locator('#btn-art-update').click()
    page.locator('#artwork-library-add').click();status(page,'already in this map')
    assert page.locator('#render-art-name').input_value()=='Local moss'
    # The unified scene workspace has no kind picker; "Add at center" places an object
    # directly. These tests are about the artwork library, not about object kinds.
    reveal(page,'#btn-object-add');page.locator('#btn-object-add').click()
    page.locator('#artwork-library-texture').click();status(page,'Textured selected shapes')
    before=read_recipe(page,tmp_path)
    assert len(before['assets'])==1 and len(before['objects'])==2
    assert before['objects'][1]['texture']==before['assets'][0]['id']
    page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo.json')['objects'][1]['texture']==''
    page.locator('#btn-object-redo').click()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Artwork destination',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    open_library(page)
    recovered=read_recipe(page,tmp_path,'reload.json');assert recovered['objects']==before['objects'] and recovered['assets']==before['assets']
    reveal(page,'#artwork-library-export')
    with page.expect_download() as download:page.locator('#artwork-library-export').click()
    path=tmp_path/'export.json';download.value.save_as(path)
    exported=json.loads(path.read_text());assert exported['format']=='cartovox-art-pack' and exported['assets'][0]['name']=='Moss tile'
    assert exported['assets'][0]['pack']=='Nature' and exported['assets'][0]['tags']=='green'
    panel=page.locator('#artwork-library-panel');panel.scroll_into_view_if_needed()
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'artwork-library.png'))

def test_metadata_trash_restore_purge_preserves_map(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path)
    for field,value in [('name','Forest floor'),('pack','Woodland'),('tags','mossy')]:page.locator('#artwork-library-'+field).fill(value)
    page.locator('#artwork-library-metadata').click();status(page,'Saved library details')
    page.locator('#artwork-library-search').fill('missing');assert page.locator('#artwork-library-list option').count()==0
    page.locator('#artwork-library-search').fill('woodland');assert page.locator('#artwork-library-list option').count()==1
    original=read_recipe(page,tmp_path)
    open_library(page)
    page.locator('#artwork-library-trash').click();status(page,'Moved to artwork trash')
    page.locator('#artwork-library-filter').select_option('trash')
    page.locator('#artwork-library-restore').click();status(page,'Restored.')
    page.locator('#artwork-library-filter').select_option('active')
    assert page.locator('#artwork-library-name').input_value()=='Forest floor'
    page.locator('#artwork-library-trash').click();status(page,'Moved to artwork trash')
    page.locator('#artwork-library-filter').select_option('trash')
    page.locator('#artwork-library-delete').click();page.locator('#scene-confirm').get_by_role('button',name='Cancel',exact=True).click()
    assert page.locator('#artwork-library-list option').count()==1
    page.locator('#artwork-library-delete').click();page.locator('#scene-confirm').get_by_role('button',name='Remove permanently',exact=True).click()
    status(page,'Artwork entry permanently removed')
    after=read_recipe(page,tmp_path,'after.json');assert after['assets']==original['assets'] and after['objects']==original['objects']

def test_late_texture_load_does_not_follow_selection(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path)
    # The unified scene workspace has no kind picker; "Add at center" places an object
    # directly. These tests are about the artwork library, not about object kinds.
    reveal(page,'#btn-object-add');page.locator('#btn-object-add').click()
    first=page.locator('#render-object-list').input_value()
    page.locator('#btn-object-add').click();second=page.locator('#render-object-list').input_value()
    assert first!=second
    pending=[];page.route('**/api/artwork-library?id=*',lambda route:pending.append(route))
    # Hold the actual read before changing selection, regardless of how quickly
    # this browser schedules fetch. The retained route is the race's proof.
    with page.expect_request('**/api/artwork-library?id=*'):
        page.locator('#artwork-library-texture').click()
    assert len(pending)==1
    reveal(page,'#render-object-list')
    page.locator('#render-object-list').select_option(first)
    pending[0].continue_();status(page,'selection changed during loading')
    page.unroute('**/api/artwork-library?id=*')
    assert all(not row['texture'] for row in read_recipe(page,tmp_path)['objects'])

def test_capacity_and_locked_layer_reject_without_partial_import(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path);new_scene(page,'Protected destination')
    # Lock the destination drawing layer: stamp must not import artwork as a side effect.
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check()
    reveal(page,'#artwork-library-stamp')
    page.locator('#artwork-library-stamp').click();status(page,'Artwork was not added')
    assert page.locator('#render-art-list option').count()==0 and page.locator('#render-object-list option').count()==0
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    # 1,000 distinct IDs/images are valid; a new saved image must fail atomically.
    from test_scene_capacity import capacity_assets
    pack=tmp_path/'full.json';pack.write_text(json.dumps(dict(format='cartovox-art-pack',version=1,assets=capacity_assets())))
    reveal(page,'#render-art-import')
    page.locator('#render-art-import').set_input_files(pack)
    page.locator('#render-art-status').get_by_text('Art pack imported.',exact=False).wait_for()
    page.wait_for_function("document.querySelectorAll('#render-art-list option').length===1000")
    reveal(page,'#artwork-library-stamp')
    page.locator('#artwork-library-stamp').click();status(page,'at most 1000')
    assert page.locator('#render-art-list option').count()==1000 and page.locator('#render-object-list option').count()==0

def test_late_add_does_not_cross_maps_and_library_works_in_world_editor(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path)
    pending=[];page.route('**/api/artwork-library?id=*',lambda route:pending.append(route))
    with page.expect_request('**/api/artwork-library?id=*'):
        page.locator('#artwork-library-add').click()
    assert len(pending)==1
    # Navigation stays available while a read is pending. Avoid waiting for library idle.
    page.locator('#scene-back').click();page.locator('#scene-name').fill('Late-load destination')
    page.get_by_role('button',name='Create scene',exact=True).click()
    # The scene left behind still says "Saved with" until the destination opens,
    # so wait for the destination's own document before releasing the read.
    page.wait_for_function("document.querySelector('#scene-title').textContent==='Late-load destination'"
                           "&&document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    pending[0].continue_()
    # Creating the destination returns the inspector to its default tab. Reopen
    # the library before requiring its retained stale-load warning to be visible.
    open_library(page);status(page,'Map or selection changed during loading')
    assert page.locator('#render-art-list option').count()==0
    # A read that lands on the scene list, after Back and before any map opens,
    # is not added to the map just left (it was, unsaved, and reported as added).
    pending.clear();reveal(page,'#artwork-library-add')
    with page.expect_request('**/api/artwork-library?id=*'):
        page.locator('#artwork-library-add').click()
    assert len(pending)==1
    page.locator('#scene-back').click()
    reopen=page.get_by_role('button',name='Open Late-load destination',exact=True);reopen.wait_for()
    pending[0].continue_()
    page.wait_for_function("!document.querySelector('#artwork-library-refresh').disabled")
    reopen.click();open_library(page);status(page,'Map or selection changed during loading')
    page.unroute('**/api/artwork-library?id=*')
    assert page.locator('#render-art-list option').count()==0
    from test_cartography_flow import _open_render
    with navigating(atlas_page):page.goto(atlas_page.server.url,wait_until='domcontentloaded')
    page=_open_render(atlas_page);open_library(page)
    page.locator('#artwork-library-search').fill('Moss tile')
    assert page.locator('#artwork-library-list option').count()==1
    count=page.locator('#render-object-list option').count()
    page.locator('#artwork-library-stamp').click();status(page,'Placed saved artwork')
    assert page.locator('#render-object-list option').count()==count+1
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert list((atlas_page.server.world_dir/'map_documents').glob('art-*.png'))


def test_the_whole_library_travels_as_one_file_and_imports_once(atlas_page,tmp_path):
    page=setup(atlas_page,tmp_path)
    reveal(page,'#artwork-library-export-all')
    with page.expect_download() as download:page.locator('#artwork-library-export-all').click()
    path=tmp_path/'cartovox-artwork-library.json';download.value.save_as(path)
    archive=json.loads(path.read_text())
    assert archive['format']=='cartovox-artwork-library' and archive['version']==1
    assert [(e['artwork']['name'],e['artwork']['pack'],e['artwork']['tags']) for e in archive['entries']]==[('Moss tile','Nature','green')]
    status(page,'Exported 1 saved artwork entry')
    page.locator('#artwork-library-import').set_input_files(path)
    status(page,'Imported 0 artwork entries; 1 already in the library were skipped')
    # Gone from this device, back from the file.
    page.locator('#artwork-library-trash').click();status(page,'Moved to artwork trash')
    page.locator('#artwork-library-filter').select_option('trash')
    page.locator('#artwork-library-delete').click();page.locator('#scene-confirm').get_by_role('button',name='Remove permanently',exact=True).click()
    status(page,'Artwork entry permanently removed')
    page.locator('#artwork-library-import').set_input_files(path);status(page,'Imported 1 artwork entry.')
    assert page.locator('#artwork-library-filter').input_value()=='active'
    assert page.locator('#artwork-library-list option').count()==1
    assert page.locator('#artwork-library-name').input_value()=='Moss tile'
    bad=tmp_path/'not-art.json';bad.write_text('{"format":"something-else"}')
    page.locator('#artwork-library-import').set_input_files(bad);status(page,'not a CartoVox artwork library or art pack')
