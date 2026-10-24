"""Reuse authored structures across canvas shapes with real file transfers."""
import json
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures import structure
from test_standalone_scene_flow import navigating

from conftest import reveal, open_object_panel
pytestmark=pytest.mark.e2e


def structure_file(tmp_path):
    file=tmp_path/'structure.json';file.write_text(json.dumps(structure()));return file


def open_structures(page):
    # Reveal by control rather than by panel wording: the summary can sit inside an
    # unselected inspector tab, where a click never lands however correct the text is.
    reveal(page,'#render-structure-name')


def read_recipe(page,tmp_path,name='recipe.json'):
    # Export moved behind an inspector tab when the scene workspace was unified.
    reveal(page,'#btn-render-export-recipe')
    with page.expect_download() as download:page.locator('#btn-render-export-recipe').click()
    path=tmp_path/name;download.value.save_as(path);return json.loads(path.read_text())['settings']['appearance']


def test_structure_copy_between_scenes_keeps_images_masks_and_undo(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_structures(page)
    page.locator('#render-structure-import').set_input_files(structure_file(tmp_path))
    page.locator('#render-structure-status').get_by_text('Tower courtyard',exact=False).wait_for()
    assert page.locator('#render-object-list option').count()==0
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==2
    assert page.locator('#render-art-list option').count()==1
    page.locator('#render-structure-name').fill('Saved courtyard')
    with page.expect_download() as download:page.locator('#btn-structure-export').click()
    exported=tmp_path/'courtyard.json';download.value.save_as(exported)
    pack=json.loads(exported.read_text())
    assert len(pack['objects'])==2 and len(pack['assets'])==1
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==4
    assert page.locator('#render-art-list option').count()==1
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==0
    assert page.locator('#render-art-list option').count()==0
    page.locator('#btn-object-redo').click()
    original=read_recipe(page,tmp_path)
    assert len(original['objects'])==2
    # A new wide scene must not inherit a staged structure from the old editor.
    page.locator('#scene-back').click()
    page.locator('#scene-name').fill('Wide courtyard')
    page.locator('#scene-canvas').select_option('wide')
    page.get_by_role('button',name='Create scene',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    if not page.locator('#render-object-canvas').is_visible():
        open_object_panel(page)
    open_structures(page)
    assert page.locator('#btn-structure-center').is_disabled()
    page.locator('#render-structure-import').set_input_files(exported)
    page.locator('#render-structure-status').get_by_text('Saved courtyard',exact=False).wait_for()
    page.locator('#render-structure-group').uncheck()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    result=read_recipe(page,tmp_path,'placed.json')
    before=original['objects'];after=result['objects']
    assert [o['y'] for o in after]==[10,90]
    assert (before[1]['y']-before[0]['y'])*1000==(after[1]['y']-after[0]['y'])*500
    assert after[0]['id']!=before[0]['id'] and after[0]['group']!=before[0]['group']
    assert after[0]['masks']==before[0]['masks'] and after[1]['locked'] and not after[1]['visible']
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Wide courtyard',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    recovered=read_recipe(page,tmp_path,'recovered.json')
    assert recovered['objects']==after and recovered['assets']==result['assets']


def test_structure_direct_placement_cancel_and_bad_file_recovery(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_structures(page)
    file=structure_file(tmp_path)
    value=structure();value['objects'][1].update(visible=True,locked=False)
    file.write_text(json.dumps(value))
    page.locator('#render-structure-import').set_input_files(file)
    page.locator('#render-structure-status').get_by_text('Tower courtyard',exact=False).wait_for()
    page.locator('#render-structure-scale').fill('10')
    page.locator('#btn-structure-place').click()
    assert page.locator('#render-object-mode').input_value()=='structure'
    canvas=page.locator('#render-object-canvas');canvas.focus();page.keyboard.press('Escape')
    assert page.locator('#render-object-mode').input_value()=='select'
    assert page.locator('#render-object-list option').count()==0
    page.locator('#btn-structure-place').click()
    canvas.click(position={'x':50,'y':50})
    assert page.locator('#render-object-list option').count()==2
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-art-list option').count()==0
    bad=tmp_path/'bad.json';bad.write_text('{broken')
    page.locator('#render-structure-import').set_input_files(bad)
    page.locator('#render-structure-status').get_by_text('Previously loaded structure is still available.',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#btn-structure-clear').click()
    assert page.locator('#btn-structure-center').is_disabled()
    assert page.locator('#render-object-mode').input_value()=='select'
    assert page.locator('#render-object-list option').count()==2
    # Capture the controls at each responsive size for visual review.
    page.locator('#render-structure-name').scroll_into_view_if_needed()
    assert page.locator('.render-selection-actions').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert page.locator('.render-structures').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'structure-controls.png'))
