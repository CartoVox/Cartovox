"""Use non-world scene proportions through the visible editor and export."""
import json
import pytest
from PIL import Image
from test_cartography_flow import _open_render

pytestmark=pytest.mark.e2e


def test_portrait_scene_roundtrip_and_export(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('summary').filter(has_text='Stamps and shapes').click()
    page.locator('summary').filter(has_text='Scenes and encounter layouts').click()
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
    assert '1500' in canvas.locator(f'[data-object-id="{selected}"] g[transform]').first.get_attribute('transform')
    page.locator('[data-render-layer="scene"]').uncheck()
    page.locator('[data-render-layer="scene_grid"]').uncheck()
    assert canvas.get_attribute('viewBox')=='0 0 1000 2000'
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert page.locator('#render-scene-canvas').input_value()=='tall'
    assert page.locator('#render-object-canvas').get_attribute('viewBox')=='0 0 1000 2000'
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    assert page.locator('#render-preview-img').evaluate('el=>el.naturalHeight/el.naturalWidth')==2
    with page.expect_download() as download:page.locator('#btn-render-export-recipe').click()
    recipe=tmp_path/'scene.json';download.value.save_as(recipe)
    assert json.loads(recipe.read_text())['settings']['appearance']['scene']['canvas']=='tall'
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')",timeout=60000)
    manifest_path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text())
    assert manifest['coordinates']['space']=='local'
    assert manifest['resolution']=={'width':512,'height':1024}
    assert Image.open(manifest_path.parent/manifest['layers'][0]['file']).size==(512,1024)
