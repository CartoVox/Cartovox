"""Real ring selection and bounded anchor edits across save/export/reload."""
import copy
import json
import os
import shutil
import time
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from playwright.sync_api import expect
from scene_ink import ink, ink_point
from conftest import open_object_panel, reveal
from test_transform_handles_flow import setup
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating
from test_compound_ring_anchors import compound
from test_map_objects import item
from test_compound_booleans import module_call
from world.map_documents import read_document

pytestmark=pytest.mark.e2e


def test_ring_numeric_drag_atomic_refusal_cancel_document_and_recipe(atlas_page,tmp_path):
    original=compound(id='ring_edit',size=30,angle=17,aspect=1.1,flip=True,shear_x=8,
                      name='Shell <script> & islands',fill='#ff0000',stroke='#ff0000',opacity=.4)
    ordinary=item(id='plain',kind='polygon',x=85,size=5,points=[[-1,-1],[1,-1],[1,1],[-1,1]])
    page,_=setup(atlas_page,tmp_path,[original,ordinary],'square')
    canvas=page.locator('#render-object-canvas')
    def controls(ring='1',anchor='0'):
        open_object_panel(page)
        reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('ring_edit')
        page.locator('#render-object-mode').select_option('vertices')
        reveal(page,'#render-curve-anchor')
        summary=page.locator('summary').filter(has_text='Curve and point editing')
        if not summary.evaluate('el=>el.parentElement.open'):summary.click()
        page.locator('#render-curve-ring').select_option(ring)
        page.locator('#render-curve-anchor').select_option(anchor)
    def read(name):
        data=read_recipe(page,tmp_path,name)['objects'];controls();return data
    def move(point):
        at=module_call('render-transforms.js','toSheet',original,point,1000)['result']
        page.locator('#render-anchor-x').fill(str(at['x']/10))
        page.locator('#render-anchor-y').fill(str(at['y']/10))
        page.locator('#btn-anchor-move').click()
    def start_drag(target):
        circle=canvas.locator('[data-ring="1"][data-vertex="0"]')
        circle.scroll_into_view_if_needed()
        coords=circle.evaluate('(el,p)=>{const m=el.getScreenCTM(),a=new DOMPoint(+el.getAttribute("cx"),+el.getAttribute("cy")).matrixTransform(m),b=new DOMPoint(...p).matrixTransform(m);return {a:[a.x,a.y],b:[b.x,b.y]};}',target)
        page.mouse.move(*coords['a']);page.mouse.down();page.mouse.move(*coords['b'],steps=4)
    def stored():
        scene=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
        return read_document(str(scene),page.locator('#map-document-select').input_value())['settings']['appearance']['objects']
    def await_saved(values):
        page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
        assert stored()==values
    controls()
    assert page.locator('#render-curve-ring option').all_text_contents()==[
        'Ring 1 · Outer · 4 anchors','Ring 2 · Hole · 4 anchors','Ring 3 · Island · 4 anchors','Ring 4 · Outer · 4 anchors']
    assert canvas.locator('[data-ring="1"][data-vertex]').count()==4
    for selector in ['#btn-curve-straight','#render-handle-in-x']:
        expect(page.locator(selector)).to_be_disabled()
    for selector in ['#btn-curve-split','#btn-curve-remove']:
        expect(page.locator(selector)).to_be_enabled()
    page.locator('#render-anchor-x').fill('50');page.locator('#render-anchor-x').press('Backspace')
    page.locator('#render-anchor-x').press('Delete')
    assert page.locator('#render-anchor-x').input_value()=='5'
    assert read('numeric-keyboard-unchanged.json')==[original,ordinary]
    target=[-.754321098765432,-.765432109876543];move(target)
    expect(page.locator('#render-curve-status')).to_contain_text('Ring 2 anchor 1 moved')
    edited=read('numeric.json')
    assert edited[1]==ordinary and edited[0]['points']==edited[0]['handles']==[]
    for r in [0,2,3]:assert edited[0]['rings'][r]==original['rings'][r]
    assert edited[0]['rings'][1][0]==pytest.approx(target,abs=3e-15)
    await_saved(edited)
    controls()
    move([-.5,0]);expect(page.locator('#render-curve-status')).to_contain_text('cross or touch')
    typed=page.locator('#render-anchor-x').input_value()
    assert typed and read('invalid.json')==edited
    controls();move([-1.2,0]);expect(page.locator('#render-curve-status')).to_contain_text('local frame')
    assert read('frame-refused.json')==edited
    controls();page.locator('#render-anchor-x').fill('');page.locator('#btn-anchor-move').click()
    expect(page.locator('#render-curve-status')).to_contain_text('finite decimal')
    assert page.locator('#render-anchor-x').input_value()==''
    assert read('blank-refused.json')==edited
    # Failed attempts make no history entry; undo reaches the valid move.
    page.locator('#btn-object-undo').click();assert read('undo-numeric.json')==[original,ordinary]
    page.locator('#btn-object-redo').click();assert read('redo-numeric.json')==edited
    await_saved(edited);controls()
    before_preview = ink(page, 'ring_edit')['path']
    start_drag([-.70,-.70])
    page.wait_for_function("before => AtlasRenderObjects.debug.inkOf('ring_edit')?.path !== before", arg=before_preview)
    expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    assert stored()==edited  # valid preview stays outside debounced autosave
    page.keyboard.press('Escape');page.mouse.up()
    assert read('cancelled.json')==edited
    controls();start_drag([-.70,-.70])
    page.locator('#render-object-canvas').dispatch_event('pointercancel',{'pointerId':1})
    page.mouse.up();assert read('pointercancel.json')==edited
    controls();start_drag([-.70,-.70])
    page.locator('#render-object-mode').select_option('select');page.mouse.up()
    assert read('tool-cancelled.json')==edited
    controls();start_drag([-.5,0]);page.mouse.up()
    expect(page.locator('#render-curve-status')).to_contain_text('cross or touch')
    assert read('invalid-drag.json')==edited
    controls();start_drag([-.70,-.70]);page.mouse.up()
    dragged=read('dragged.json');assert dragged[0]['rings'][1][0]!=edited[0]['rings'][1][0]
    for r in [0,2,3]:assert dragged[0]['rings'][r]==edited[0]['rings'][r]
    page.locator('#btn-object-undo').click();assert read('undo-drag.json')==edited
    page.locator('#btn-object-redo').click();assert read('redo-drag.json')==dragged
    await_saved(dragged)
    controls();page.locator('#render-curve-ring').select_option('2')
    assert canvas.locator('[data-ring="2"][data-vertex]').count()==4
    assert canvas.locator('[data-ring="1"]').count()==0
    # Lock and ordinary drawing behavior keep existing constraints.
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check();reveal(page,'#render-curve-anchor')
    expect(page.locator('#render-curve-ring')).to_be_disabled()
    expect(page.locator('#render-anchor-x')).to_be_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck();controls()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('plain');reveal(page,'#render-curve-anchor')
    expect(page.locator('#render-curve-ring-label')).to_be_hidden()
    expect(page.locator('#btn-curve-split')).to_be_enabled()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('ring_edit');controls()
    page.locator('#render-object-mode').select_option('select');canvas.scroll_into_view_if_needed()
    ink_point(page, 'ring_edit', (-.9, 0))
    points = canvas.evaluate("""el => [-.9,-.7,-.45,.85].map(x => {
      const d = AtlasRenderObjects.debug, p = d.sheetPoint('ring_edit', x, 0);
      const q = new DOMPoint(p.x,p.y).matrixTransform(el.getScreenCTM());
      return {x:q.x, y:q.y, hit:d.objectsAt(p.x,p.y).includes('ring_edit')};
    })""")
    hits=[]
    for point in points:
        if page.evaluate('AtlasRenderObjects.debug.selectedIds().length'):
            canvas.press('Escape')
        page.mouse.click(point['x'], point['y'])
        hits.append('ring_edit' in page.evaluate('AtlasRenderObjects.debug.selectedIds()'))
    assert hits == [point['hit'] for point in points]
    assert hits==[True,False,True,True]
    assert canvas.locator('script').count()==0
    controls()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert page.locator('#render-curve-ring').evaluate('el=>el.getBoundingClientRect().right<=innerWidth+1')
    await_saved(dragged)
    reports=Path(os.environ.get('ATLAS_RING_ANCHORS_EVIDENCE','/tmp/cartovox-ring-anchors'))/atlas_page.viewport['name']
    reports.mkdir(parents=True,exist_ok=True)
    canvas.scroll_into_view_if_needed();canvas.screenshot(path=str(reports/'editor.png'))
    reveal(page,'#render-curve-ring');page.locator('#render-curve-ring-label').screenshot(path=str(reports/'ring-selector.png'))
    saved=read_recipe(page,tmp_path,'saved-recipe.json')['objects'];assert saved==dragged
    shutil.copyfile(tmp_path/'saved-recipe.json',reports/'recipe.json')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    open_object_panel(page);reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('ring_edit')
    assert read('restored.json')==dragged
    page.locator('#render-import-recipe').set_input_files(tmp_path/'saved-recipe.json')
    expect(page.locator('#render-recipe-status')).to_contain_text('Recipe loaded.')
    assert read('imported.json')==dragged
    # Malformed ring imports are refused atomically after reload.
    bad=json.loads((tmp_path/'saved-recipe.json').read_text());bad['settings']['appearance']['objects'][0]['rings'][1][0]=[-1,-.8]
    path=tmp_path/'bad-ring.json';path.write_text(json.dumps(bad))
    page.locator('#render-import-recipe').set_input_files(path)
    expect(page.locator('#render-recipe-status')).to_contain_text('Recipe was not loaded:')
    assert read('after-bad.json')==dragged
    reveal(page,'#render-resolution');page.locator('#render-resolution').select_option('1k')
    reveal(page,'#btn-render-bundle');page.locator('#btn-render-bundle').click()
    page.locator('#scene-output').wait_for(state='visible',timeout=60000)
    scene=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    manifest_path=max(scene.rglob('render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text());assert manifest['appearance']['objects']==dragged
    svg=manifest_path.parent/manifest['object_svg'];tree=ET.parse(svg)
    paths=tree.findall('.//{http://www.w3.org/2000/svg}path')
    assert len(paths)==1 and paths[0].get('fill-rule')=='evenodd' and paths[0].get('d').count(' Z')==4
    assert not list(scene.rglob('*.npz')) and not (scene/'world.json').exists()
    raster=manifest_path.parent/next(layer['file'] for layer in manifest['layers'] if layer['id']=='objects')
    shutil.copyfile(svg,reports/'objects.svg');shutil.copyfile(raster,reports/'objects.png')
    shutil.copyfile(manifest_path,reports/'render_manifest.json')
    page.locator('#scene-output').screenshot(path=str(reports/'export.png'))
    (reports/'receipt.json').write_text(json.dumps({'viewport':atlas_page.viewport,'original':[original,ordinary],
        'numerical':edited,'dragged':dragged,'exact_recipe_reload':True,'exact_document_reload':True,
        'preview_never_autosaved':True,'blank_frame_touch_and_invalid_drag_atomic':True,'tool_change_cancelled':True,'ordinary_unchanged':True,
        'native_hole_and_island_hits':hits,'real_bundle_evenodd_paths':4,'physical_source_files':False,'numeric_keyboard_unchanged':True,'interception':False,'overflow':False},indent=2)+'\n')
