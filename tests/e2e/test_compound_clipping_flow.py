"""Native compound mask creation and object/group clipping with disk persistence."""
import json
import os
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import pytest
from PIL import Image
from test_cartography_flow import _open_render, reach
from test_map_objects import item
from conftest import open_object_panel

pytestmark=pytest.mark.e2e


def test_boolean_mask_object_group_undo_document_recipe_exports(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    def export(name):
        with page.expect_download() as saved:reach(page,'#btn-render-export-recipe').click()
        path=tmp_path/name;saved.value.save_as(path)
        return path,json.loads(path.read_text())
    def load(recipe,name):
        path=tmp_path/name;path.write_text(json.dumps(recipe))
        page.locator('#render-import-recipe').set_input_files(path)
        page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
        open_object_panel(page)
    _,recipe=export('baseline.json')
    outer=item(kind='polygon',name='Shell',size=60,points=[[-1,-1],[1,-1],[1,1],[-1,1]])
    inner={**outer,'id':'hole','name':'Hole','size':30}
    recipe['settings']['appearance']['objects']=[outer,inner]
    load(recipe,'two-shapes.json')
    reach(page,'#btn-object-select-all').click();reach(page,'#render-boolean-op').select_option('subtract');reach(page,'#btn-boolean-shapes').click()
    assert 'holes stay transparent' in page.locator('#render-curve-status').inner_text()
    _,recipe=export('boolean-result.json')
    compound=recipe['settings']['appearance']['objects'][0]
    island={**outer,'id':'island','name':'Nested island','size':6}
    recipe['settings']['appearance']['objects'].append(island)
    load(recipe,'with-island.json')
    reach(page,'#btn-object-select-all').click();reach(page,'#render-boolean-op').select_option('union');reach(page,'#btn-boolean-shapes').click()
    _,recipe=export('nested-boolean.json');compound=recipe['settings']['appearance']['objects'][0]
    assert len(compound['rings'])==3
    open_object_panel(page)
    reach(page,'#render-clip-name').fill('Boolean shell, hole and island');reach(page,'#btn-clip-save').click()
    assert 'saved from' in page.locator('#render-clip-status').inner_text()
    _,saved=export('saved-mask.json');mask=saved['settings']['appearance']['clip_masks'][0]
    assert len(mask['rings'])==3 and 'points' not in mask
    assert saved['settings']['appearance']['objects']==[compound]
    open_object_panel(page);reach(page,'#btn-object-undo').click()
    assert not export('mask-undo.json')[1]['settings']['appearance']['clip_masks']
    open_object_panel(page);reach(page,'#btn-object-redo').click()
    assert export('mask-redo.json')[1]['settings']['appearance']['clip_masks']==[mask]
    # Actual editor object clipping, then group clipping with its own opacity.
    artwork=item(id='artwork',kind='rectangle',name='Transformed clipped art',fill='#ff0000',stroke='#ff0000',size=100,opacity=.6,angle=37,shear_x=12,shear_y=-9,flip=True,group='g')
    saved['settings']['appearance']['objects']=[artwork]
    saved['settings']['appearance']['object_groups']={'g':{'visible':True,'locked':False,'opacity':.5}}
    load(saved,'artwork.json');reach(page,'#btn-object-select-all').click();reach(page,'#btn-clip-objects').click()
    assert export('object-clipped.json')[1]['settings']['appearance']['objects'][0]['clip']==mask['id']
    open_object_panel(page);reach(page,'#btn-object-undo').click()
    assert export('object-undo.json')[1]['settings']['appearance']['objects'][0]['clip']==''
    open_object_panel(page);reach(page,'#btn-object-redo').click()
    assert export('object-redo.json')[1]['settings']['appearance']['objects'][0]['clip']==mask['id']
    open_object_panel(page);reach(page,'#btn-clip-release').click();reach(page,'#btn-clip-group').click()
    final_path,final=export('final.json');appearance=final['settings']['appearance']
    assert appearance['objects'][0]['clip']=='' and appearance['object_groups']['g']['clip']==mask['id']
    assert appearance['clip_masks']==[mask]
    # Malformed rings must leave the composition byte-for-byte unchanged.
    bad=json.loads(json.dumps(final));bad['settings']['appearance']['clip_masks'][0]['rings'][1][0]=mask['rings'][0][0]
    path=tmp_path/'bad-mask.json';path.write_text(json.dumps(bad));page.locator('#render-import-recipe').set_input_files(path)
    page.get_by_text('Recipe was not loaded:',exact=False).wait_for()
    assert export('refused.json')[1]['settings']['appearance']==appearance
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    atlas_page.reload();page=_open_render(atlas_page)
    assert export('reloaded.json')[1]['settings']['appearance']==appearance
    folder=os.environ.get('ATLAS_COMPOUND_CLIPS_EVIDENCE')
    evidence=Path(folder)/atlas_page.viewport['name'] if folder else tmp_path/'evidence';evidence.mkdir(parents=True,exist_ok=True)
    open_object_panel(page);reach(page,'#btn-object-select-all').click()
    reach(page,'#render-object-canvas').scroll_into_view_if_needed()
    assert page.locator('clipPath path[clip-rule="evenodd"]').count()==1
    assert page.locator('g[data-composite-group="g"][clip-path]').count()>=1
    assert page.evaluate('AtlasRenderObjects.debug.drawnIds()') == ['artwork']
    # The group clip, unlike the source shape, must suppress browser hits in the hole.
    hits=page.evaluate("""() => {
      const svg=document.querySelector('#render-object-canvas'),clip=svg.querySelector('clipPath path');
      const at=(x,y)=>{const q=new DOMPoint(x,y).matrixTransform(clip.getScreenCTM());return !!document.elementFromPoint(q.x,q.y)?.closest('[data-composite-group="g"]');};
      return {island:at(500,250),hole:at(600,250),shell:at(750,250)};
    }""")
    assert hits=={'island':True,'hole':False,'shell':True}
    page.locator('#render-object-canvas').screenshot(path=str(evidence/'editor.png'))
    (evidence/'browser-truth.json').write_text(json.dumps({'viewport':atlas_page.viewport,'clip_hits':hits,'saved_mask':mask},indent=2)+'\n')
    shutil.copyfile(final_path,evidence/'recipe.json')
    reach(page,'#render-resolution').select_option('1k');reach(page,'#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible');page.locator('#render-preview-img').screenshot(path=str(evidence/'preview.png'))
    reach(page,'#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    manifest_path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text());assert manifest['appearance']['clip_masks']==[mask]
    svg=manifest_path.parent/manifest['object_svg'];tree=ET.parse(svg)
    clip=tree.find('.//{http://www.w3.org/2000/svg}clipPath/{http://www.w3.org/2000/svg}path')
    assert clip.get('clip-rule')==clip.get('fill-rule')=='evenodd' and clip.get('d').count(' Z')==3
    raster=manifest_path.parent/next(layer for layer in manifest['layers'] if layer['id']=='objects')['file']
    image=Image.open(raster).convert('RGBA');w,h=image.size
    assert image.getpixel((w//2,h//2))[3]>0 and image.getpixel((int(w*.6),h//2))[3]==0 and image.getpixel((int(w*.75),h//2))[3]>0
    assert image.getchannel('A').getextrema()[1]==76
    for source in [svg,raster,manifest_path]:shutil.copyfile(source,evidence/source.name)
