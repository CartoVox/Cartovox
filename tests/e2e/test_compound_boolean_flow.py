"""Real compound Boolean authoring, refusal, disk reload and native exports."""
import json
import os
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import pytest
from PIL import Image
from scene_ink import ink, ink_point
from test_cartography_flow import _open_render, reach
from test_map_objects import item
from conftest import open_object_panel, open_section

pytestmark=pytest.mark.e2e


def test_compound_hole_transform_cancel_reload_and_exports(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    def export(name):
        with page.expect_download() as saved:reach(page,'#btn-render-export-recipe').click()
        path=tmp_path/name;saved.value.save_as(path)
        return path,json.loads(path.read_text())
    _,recipe=export('baseline.json')
    outer=item(kind='polygon',name='Outer coast',size=40,fill='#ff0000',stroke='#ff0000',opacity=.4,
               points=[[-1,-1],[1,-1],[1,1],[-1,1]])
    inner={**outer,'id':'second','name':'Hole','size':10}
    recipe['settings']['appearance']['objects']=[outer,inner]
    path=tmp_path/'input.json';path.write_text(json.dumps(recipe))
    page.locator('#render-import-recipe').set_input_files(path)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    open_object_panel(page);reach(page,'#btn-object-select-all').click()
    reach(page,'#render-boolean-op').select_option('subtract')
    page.locator('#btn-boolean-shapes').click()
    assert 'holes stay transparent' in page.locator('#render-curve-status').inner_text()
    _,first=export('compound.json')
    compound=first['settings']['appearance']['objects'][0]
    assert compound['points']==[] and compound['handles']==[] and len(compound['rings'])==2
    assert page.locator('#render-object-list option').count()==1
    reach(page,'#btn-object-undo').click()
    assert page.locator('#render-object-list option').count()==2
    reach(page,'#btn-object-redo').click()
    assert export('redo.json')[1]['settings']['appearance']['objects']==[compound]

    open_object_panel(page)
    canvas=reach(page,'#render-object-canvas');canvas.scroll_into_view_if_needed()
    identifier = compound['id']
    assert ink(page, identifier)['rule'] == 'evenodd'
    # Independently check the hit index and real browser pointer dispatch:
    # a transparent hole lets a click reach the empty paper behind it.
    page.locator('#render-object-mode').select_option('select')
    # Empty paper leaves an existing selection alone.
    if page.evaluate('AtlasRenderObjects.debug.selectedIds().length'):
        canvas.press('Escape')
    x, y = ink_point(page, identifier, (.7, 0))
    hole = canvas.evaluate("""(el, id) => {
      const d = AtlasRenderObjects.debug, p = d.sheetPoint(id);
      const q = new DOMPoint(p.x,p.y).matrixTransform(el.getScreenCTM());
      return {x:q.x, y:q.y, hits:d.objectsAt(p.x,p.y)};
    }""", identifier)
    assert hole['hits'] == []
    page.mouse.click(hole['x'], hole['y'])
    assert page.evaluate('AtlasRenderObjects.debug.selectedIds()') == []
    page.mouse.move(x,y);page.mouse.down()
    assert page.evaluate('AtlasRenderObjects.debug.selectedIds()') == [identifier]
    page.mouse.move(x+12,y+8)
    page.keyboard.press('Escape');page.mouse.up()
    assert export('cancelled.json')[1]['settings']['appearance']['objects']==[compound]

    open_object_panel(page)
    for key,value in [('angle','37'),('shear_x','12'),('shear_y','-9'),('size','36')]:
        reach(page,f'#render-object-{key}').fill(value)
    reach(page,'#btn-object-apply').click()
    _,transformed=export('transformed.json')
    final=transformed['settings']['appearance']['objects'][0]
    assert final['rings']==compound['rings'] and final['angle']==37 and final['size']==36
    open_object_panel(page)
    assert page.locator('#btn-curve-split').is_enabled()
    status=page.locator('#render-curve-status').inner_text()
    assert 'Ring 1: straight anchors.' in status and 'Curves preserve holes and islands' in status
    assert 'Split and Remove keep them curved, while Boolean and clipping copies trace them as straight edges' in status
    reach(page,'#btn-clip-save').click()
    assert 'saved from' in page.locator('#render-clip-status').inner_text()
    after_clip=export('clip-refused.json')[1]['settings']['appearance']
    assert after_clip['objects']==[final] and len(after_clip['clip_masks'][0]['rings'])==2
    open_section(page,'Titles and captions');reach(page,'#btn-render-add-caption').click()
    reach(page,page.get_by_label('Caption 1 path and fine tuning',exact=True)).click()
    reach(page,page.get_by_label('Caption 1 drawing path',exact=True)).select_option(final['id'])
    # A compound gives a caption one chosen boundary (its Active ring), never
    # a flattened outline of every ring, and the drawing stays as it was.
    page.get_by_label('Caption 1 use ring 1 boundary',exact=True).click()
    assert 'copied Ring 1 boundary' in page.locator('#render-recipe-status').inner_text()
    copied=export('caption-ring.json')[1]['settings']['appearance']
    path=copied['page_labels'][0]['path']
    assert copied['objects']==[final] and len(path)==len(final['rings'][0])+1 and path[0]==path[-1]
    # Remove the independent temporary caption before the final export.
    reach(page,page.get_by_label('Remove caption 1',exact=True)).click()
    page.locator('#text-input-submit').click()
    page.locator('#text-input-modal').wait_for(state='hidden')
    saved_path,saved=export('saved-compound.json')
    page.locator('#render-import-recipe').set_input_files(saved_path)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert export('reloaded.json')[1]['settings']['appearance']['objects']==[final]
    bad=json.loads(saved_path.read_text())
    bad['settings']['appearance']['objects'][0]['rings'][1][0]=final['rings'][0][0]
    invalid=tmp_path/'touching-rings.json';invalid.write_text(json.dumps(bad))
    page.locator('#render-import-recipe').set_input_files(invalid)
    page.get_by_text('Recipe was not loaded:',exact=False).wait_for()
    assert export('invalid-refused.json')[1]['settings']['appearance']['objects']==[final]
    open_object_panel(page);reach(page,'#btn-object-select-all').click()
    folder=os.environ.get('ATLAS_COMPOUND_EVIDENCE')
    evidence=Path(folder)/atlas_page.viewport['name'] if folder else tmp_path/'evidence'
    evidence.mkdir(parents=True,exist_ok=True)
    reach(page,'#render-object-canvas').scroll_into_view_if_needed()
    page.locator('#render-object-canvas').screenshot(path=str(evidence/'editor.png'))
    shutil.copyfile(saved_path,evidence/'recipe.json')
    reach(page,'#render-resolution').select_option('1k')
    reach(page,'#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    page.locator('#render-preview-img').screenshot(path=str(evidence/'preview.png'))
    reach(page,'#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    manifests=list((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'))
    manifest_path=max(manifests,key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text())
    assert manifest['appearance']['objects']==[final]
    svg=manifest_path.parent/manifest['object_svg']
    tree=ET.parse(svg)
    rings=tree.findall('.//{http://www.w3.org/2000/svg}path')
    assert len(rings)==1 and rings[0].get('fill-rule')=='evenodd' and rings[0].get('d').count(' Z')==2
    layer=next(layer for layer in manifest['layers'] if layer['id']=='objects')
    raster=manifest_path.parent/layer['file']
    image=Image.open(raster).convert('RGBA')
    assert image.getpixel((image.width//2,image.height//2))[3]==0
    assert image.getchannel('A').getextrema()[1]==102
    shutil.copyfile(svg,evidence/'objects.svg');shutil.copyfile(raster,evidence/'objects.png')
    shutil.copyfile(manifest_path,evidence/'render_manifest.json')
