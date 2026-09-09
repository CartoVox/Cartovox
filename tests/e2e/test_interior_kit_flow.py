"""Interior collections use the established portable structure workflows."""
import pytest
from playwright.sync_api import expect
from test_art_capacity_flow import open_scene
from test_village_kit_flow import open_kit
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

pytestmark=pytest.mark.e2e


def test_collection_filter_palette_loaded_snapshot_and_library(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_kit(page)
    page.get_by_role('combobox',name='Kit category',exact=True).select_option('buildings')
    page.get_by_role('combobox',name='Artwork kit',exact=True).select_option('interiors')
    assert page.locator('#render-kit-category').input_value()=='all'
    assert page.locator('.render-kit-card').count()==8
    page.locator('#render-kit-category').select_option('furniture')
    assert page.locator('.render-kit-card').count()==3
    page.locator('#render-kit-palette').select_option('slate')
    page.get_by_role('button',name='Load Linen bed',exact=True).click()
    assert page.locator('#render-object-list option').count()==0
    page.locator('#render-kit-collection').select_option('village')
    assert page.locator('#render-kit-category').input_value()=='all'
    page.locator('#render-kit-palette').select_option('moss')
    page.locator('#btn-structure-center').click()
    first=read_recipe(page,tmp_path)
    assert len(first['objects'])==11
    assert any(o['fill']=='#586e7b' for o in first['objects'])
    assert all('kit-' not in o['id'] for o in first['objects'])
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==0
    page.locator('#btn-object-redo').click()
    page.get_by_text('Saved structure library',exact=True).click()
    page.locator('#btn-library-save-loaded').click()
    expect(page.locator('#structure-library-status')).to_contain_text('Saved Linen bed')
    page.locator('#btn-structure-clear').click();page.locator('#btn-library-load').click()
    expect(page.locator('#structure-library-status')).to_contain_text('Loaded Linen bed')
    page.locator('#btn-structure-center').click()
    second=read_recipe(page,tmp_path,'two.json')
    assert len(second['objects'])==22 and second['objects'][:11]==first['objects']
    assert second['objects'][0]['group']!=second['objects'][-1]['group']
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===22")
    assert read_recipe(page,tmp_path,'reload.json')['objects']==second['objects']


def test_interior_keyboard_placement_backup_and_preview_gallery(atlas_page,tmp_path):
    page=open_scene(atlas_page);open_kit(page)
    page.locator('#render-kit-collection').select_option('interiors')
    page.locator('#render-kit-category').select_option('decor')
    assert page.locator('.render-kit-card').count()==2
    page.get_by_role('button',name='Load Woven rug',exact=True).focus();page.keyboard.press('Enter')
    page.locator('#btn-structure-place').click()
    canvas=page.locator('#render-object-canvas');canvas.focus();page.keyboard.press('Escape')
    assert page.locator('#render-object-list option').count()==0
    page.locator('#btn-structure-place').click();canvas.click(position={'x':120,'y':100})
    original=read_recipe(page,tmp_path)
    assert len(original['objects'])==17 and not original['assets']
    page.locator('#render-kit-category').select_option('storage')
    assert page.locator('.render-kit-card').count()==3
    page.get_by_role('button',name='Load Travel chest',exact=True).click()
    page.locator('#render-layer-locked').check();page.locator('#btn-structure-center').click()
    assert read_recipe(page,tmp_path,'locked.json')['objects']==original['objects']
    page.locator('#render-layer-locked').uncheck()
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'interior.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'restored.json')['objects']==original['objects']
    if not canvas.is_visible():page.locator('summary').filter(has_text='Stamps and shapes').click()
    open_kit(page);page.locator('#render-kit-collection').select_option('interiors')
    assert page.locator('.render-kit-card').count()==8
    for svg in page.locator('.render-kit-card svg').all():
        assert 'NaN' not in svg.get_attribute('viewBox')
        assert svg.locator('polygon,polyline').count()>0
    page.locator('#render-kit-panel').scroll_into_view_if_needed()
    assert page.locator('#render-kit-grid').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'interior-kit.png'))
