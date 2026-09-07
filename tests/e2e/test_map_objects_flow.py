"""Author, preserve and export independently editable map decorations."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from test_cartography_flow import _open_render

pytestmark=pytest.mark.e2e


def test_object_editing_roundtrip_and_vector_export(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    page.locator('summary').filter(has_text='Stamps and shapes').click()
    page.locator('#btn-object-background').click()
    page.locator('#render-object-bg-status').get_by_text('Background loaded.',exact=False).wait_for()
    page.locator('#render-object-kind').select_option('castle')
    page.locator('#render-object-mode').select_option('place')
    canvas=page.locator('#render-object-canvas')
    box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*.4,'y':box['height']*.4})
    assert page.locator('#render-object-list option').count()==1
    assert abs(float(page.locator('#render-object-x').input_value())-40)<1
    page.locator('#render-object-name').fill('Keep <North> & South')
    page.locator('#render-object-size').fill('5')
    page.locator('#render-object-angle').fill('30')
    page.locator('#render-object-opacity').fill('0.65')
    page.locator('#btn-object-apply').click()
    page.locator('#btn-object-copy').click()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==1
    page.locator('#btn-object-redo').click()
    assert page.locator('#render-object-list option').count()==2
    selected=page.locator('#render-object-list').input_value()
    page.locator('#render-object-lock').check()
    assert page.locator('#btn-object-delete').is_disabled()
    assert page.locator('#render-object-x').is_disabled()
    page.locator('#render-object-lock').uncheck()
    page.locator('#render-object-mode').select_option('select')
    stamp=canvas.locator(f'[data-object-id="{selected}"] rect')
    canvas.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    bounds=stamp.bounding_box()
    page.mouse.move(bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2)
    page.mouse.down()
    page.mouse.move(bounds['x']+bounds['width']/2+20,bounds['y']+bounds['height']/2+10,steps=4)
    page.mouse.up()
    assert float(page.locator('#render-object-x').input_value())>43
    page.locator('#btn-object-down').click()
    assert page.locator('#render-object-list option').last.get_attribute('value')==selected
    page.locator('#render-object-visible').uncheck()
    page.locator('#btn-object-apply').click()
    assert canvas.locator(f'[data-object-id="{selected}"]').count()==0
    page.locator('#btn-object-undo').click()
    assert canvas.locator(f'[data-object-id="{selected}"]').count()==1
    page.locator('#render-recipe-name').fill('Castles and coast')
    page.locator('#btn-render-save-recipe').click()
    with page.expect_download() as download:
        page.locator('#btn-render-export-recipe').click()
    target=tmp_path/'objects.json'
    download.value.save_as(target)
    recipe=json.loads(target.read_text())
    objects=recipe['settings']['appearance']['objects']
    assert len(objects)==2
    assert objects[0]['id']==selected
    assert objects[0]['angle']==30 and objects[0]['opacity']==.65
    atlas_page.reload()
    page=_open_render(atlas_page)
    assert page.locator('#render-object-list option').count()==2
    page.locator('#render-recipe').select_option('physical')
    assert page.locator('#render-object-list option').count()==0
    page.locator('#render-import-recipe').set_input_files(target)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    assert page.locator('#render-object-list option').count()==2
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')",timeout=60000)
    manifests=list((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'))
    path=max(manifests,key=lambda p:p.stat().st_mtime)
    manifest=json.loads(path.read_text())
    assert manifest['appearance']['objects']==objects
    svg=ET.parse(path.parent/manifest['object_svg'])
    assert len(svg.findall('.//{http://www.w3.org/2000/svg}g[@id]'))==2
    # Capture the actual interactive editor at each supported viewport.
    page.locator('#btn-open-render').click()
    if not canvas.is_visible():
        page.locator('summary').filter(has_text='Stamps and shapes').click()
    artifact=Path('out/test-artifacts/map-objects')/atlas_page.viewport['name']
    artifact.mkdir(parents=True,exist_ok=True)
    page.locator('.render-object-editor').screenshot(path=str(artifact/'editor.png'))
