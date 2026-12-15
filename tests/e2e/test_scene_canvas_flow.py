"""Use non-world scene proportions through the visible editor and export."""
import json
import pytest
from PIL import Image
from test_cartography_flow import _open_render

from conftest import open_object_panel, open_section, reveal
pytestmark=pytest.mark.e2e


def test_portrait_scene_roundtrip_and_export(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    open_object_panel(page)
    open_section(page,'Scenes and encounter layouts')
    page.locator('#btn-scene-create').click()
    page.locator('#render-scene-canvas').select_option('tall')
    page.locator('#btn-scene-apply').click()
    canvas=page.locator('#render-object-canvas')
    assert canvas.get_attribute('viewBox')=='0 0 1000 2000'
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    page.locator('#render-object-y').fill('75')
    page.locator('#btn-object-apply').click()
    selected=page.locator('#render-object-list').input_value()
    assert page.evaluate("id => AtlasRenderObjects.debug.sheetPoint(id).y", selected) == 1500
    assert selected in page.evaluate("AtlasRenderObjects.debug.drawnIds()")
    # Render Studio sorts its sections into task tabs (4dca7974): export layers are under Layers.
    page.get_by_role('tab',name='Layers',exact=True).click()
    page.locator('[data-render-layer="scene"]').uncheck()
    page.locator('[data-render-layer="scene_grid"]').uncheck()
    assert canvas.get_attribute('viewBox')=='0 0 1000 2000'
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert page.locator('#render-scene-canvas').input_value()=='tall'
    assert page.locator('#render-object-canvas').get_attribute('viewBox')=='0 0 1000 2000'
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    assert page.locator('#render-preview-img').evaluate('el=>el.naturalHeight/el.naturalWidth')==2
    reveal(page,'#btn-render-export-recipe')
    with page.expect_download() as download:page.locator('#btn-render-export-recipe').click()
    recipe=tmp_path/'scene.json';download.value.save_as(recipe)
    assert json.loads(recipe.read_text())['settings']['appearance']['scene']['canvas']=='tall'
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    manifest_path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text())
    assert manifest['coordinates']['space']=='local'
    assert manifest['resolution']=={'width':512,'height':1024}
    assert Image.open(manifest_path.parent/manifest['layers'][0]['file']).size==(512,1024)


def test_a_scene_of_any_proportion_between_one_to_two_and_two_to_one(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    open_object_panel(page)
    open_section(page,'Scenes and encounter layouts')
    page.locator('#btn-scene-create').click()
    page.locator('#render-scene-canvas').select_option('custom')
    ratio=page.locator('#render-scene-ratio');ratio.wait_for(state='visible')
    ratio.fill('16:9');page.locator('#btn-scene-apply').click()
    canvas=page.locator('#render-object-canvas')
    page.wait_for_function("document.querySelector('#render-object-canvas').getAttribute('viewBox')==='0 0 1000 562.5'")
    assert '16:9 canvas' in page.locator('#render-scene-status').inner_text()
    ratio.fill('5:1');page.locator('#btn-scene-apply').click()
    page.locator('#render-scene-status').get_by_text('between 1:2 and 2:1',exact=False).wait_for()
    assert canvas.get_attribute('viewBox')=='0 0 1000 562.5', 'a refused ratio changes nothing'
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert page.locator('#render-scene-canvas').input_value()=='custom'
    assert page.locator('#render-scene-ratio').input_value()=='16:9'
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    assert abs(page.locator('#render-preview-img').evaluate('el=>el.naturalHeight/el.naturalWidth')-9/16)<0.01
