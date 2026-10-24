"""Browse original artwork, then place, customize and recover portable copies."""
import json
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import open_structures,read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def open_kit(page):
    open_structures(page)
    if not page.locator('#render-kit-panel').evaluate('el=>el.open'):
        page.get_by_text('Original artwork kits',exact=True).click()
    page.locator('#render-kit-collection').select_option('village')
    page.locator('#render-kit-category').select_option('all')
    page.locator('[data-kit-id="cottage"]').wait_for()


def test_kit_browsing_placement_palette_undo_and_library(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_kit(page)
    assert page.locator('.render-kit-card').count()==8
    assert page.locator('#render-object-list option').count()==0
    page.locator('#render-kit-category').select_option('buildings')
    assert page.locator('.render-kit-card').count()==4
    page.locator('#render-kit-palette').select_option('slate')
    page.get_by_role('button',name='Load Timber cottage',exact=True).click()
    assert page.locator('#btn-structure-center').is_enabled()
    assert page.locator('#render-object-list option').count()==0
    page.locator('#render-kit-palette').select_option('moss')
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    first=read_recipe(page,tmp_path)
    assert len(first['objects'])==10 and not first['assets']
    assert any(o['fill']=='#586e7b' for o in first['objects'])
    assert not any(o['fill']=='#647857' for o in first['objects'])
    assert len(set(o['group'] for o in first['objects']))==1
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==0
    page.locator('#btn-object-redo').click()
    page.get_by_role('button',name='Load Timber cottage',exact=True).click()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    second=read_recipe(page,tmp_path,'two.json')
    assert len(second['objects'])==20
    assert second['objects'][:10]==first['objects']
    assert any(o['fill']=='#647857' for o in second['objects'][10:])
    page.get_by_text('Saved structure library',exact=True).click()
    page.locator('#btn-library-save-loaded').click()
    page.locator('#structure-library-status').get_by_text('Saved Timber cottage',exact=False).wait_for()
    page.locator('#btn-structure-clear').click()
    page.locator('#btn-library-load').click()
    page.locator('#structure-library-status').get_by_text('Loaded Timber cottage',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==30
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    saved=read_recipe(page,tmp_path,'saved.json')
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===30")
    assert read_recipe(page,tmp_path,'reload.json')['objects']==saved['objects']


def test_kit_direct_placement_export_import_and_responsive_previews(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_kit(page)
    page.locator('#render-kit-category').select_option('street')
    assert page.locator('.render-kit-card').count()==3
    page.get_by_role('button',name='Load Market stall',exact=True).focus()
    page.keyboard.press('Enter')
    page.locator('#render-structure-scale').fill('50')
    page.locator('#btn-structure-place').click()
    canvas=page.locator('#render-object-canvas')
    canvas.focus();page.keyboard.press('Escape')
    assert page.locator('#render-object-list option').count()==0
    page.locator('#btn-structure-place').click()
    canvas.click(position={'x':120,'y':100})
    original=read_recipe(page,tmp_path)
    assert len(original['objects'])==9
    page.locator('#render-structure-name').fill('My market variant')
    with page.expect_download() as download:page.locator('#btn-structure-export').click()
    path=tmp_path/'market.json';download.value.save_as(path)
    assert json.loads(path.read_text())['objects']==original['objects']
    page.locator('#render-structure-import').set_input_files(path)
    page.locator('#render-structure-status').get_by_text('My market variant',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==18
    page.locator('#render-kit-category').select_option('all')
    for svg in page.locator('.render-kit-card svg').all():
        assert 'NaN' not in svg.get_attribute('viewBox')
        assert svg.locator('polygon,polyline').count()>0
    page.locator('#render-kit-panel').scroll_into_view_if_needed()
    assert page.locator('#render-kit-grid').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'village-kit.png'))


def test_kit_locked_layer_blocks_placement_without_editing_map(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_kit(page)
    page.get_by_role('button',name='Load Stone well',exact=True).click()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==0
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count()==9
    reveal(page,'#btn-object-ungroup');page.locator('#btn-object-ungroup').click()
    page.locator('#render-object-list').select_option(label='✓ Well water [Base]')
    reveal(page,'#render-object-fill')
    page.locator('#render-object-fill').fill('#ffcc00')
    page.locator('#btn-object-apply').click()
    edited=read_recipe(page,tmp_path)
    assert any(o['fill']=='#ffcc00' for o in edited['objects'])
    assert all(not o['group'] for o in edited['objects'])
