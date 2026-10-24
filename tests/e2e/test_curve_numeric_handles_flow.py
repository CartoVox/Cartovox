"""Numeric cubic edits and linked policy through actual undo, save and scene reload."""
import copy
import json
import math
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect
from conftest import open_object_panel, reveal
from test_transform_handles_flow import setup
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating
from test_curve_numeric_handles import drawing

pytestmark = pytest.mark.e2e


def test_numeric_handles_link_break_undo_and_saved_reload(atlas_page,tmp_path):
    original=drawing(id='numeric_curve',size=30,angle=31,aspect=1.5,flip=True,shear_x=12)
    page,_=setup(atlas_page,tmp_path,[original],'square')
    canvas=page.locator('#render-object-canvas')
    path=canvas.locator('[data-object-id="numeric_curve"] path')
    def controls():
        page.locator('#render-object-mode').select_option('vertices')
        reveal(page,'#render-curve-anchor')
        summary=page.locator('summary').filter(has_text='Curve and point editing')
        if not summary.evaluate('el=>el.parentElement.open'):summary.click()
        page.locator('#render-curve-anchor').select_option('1')
    def set_out(x,y):
        page.get_by_label('Outgoing handle X',exact=True).fill(str(x))
        page.get_by_label('Outgoing handle Y',exact=True).fill(str(y))
        page.locator('#btn-handle-out-apply').click()
    def read(name):
        data=read_recipe(page,tmp_path,name)['objects'][0]
        controls()
        return data
    controls()
    precise=[.123456789012345,-.234567890123456]
    set_out(*precise)
    expect(page.locator('#render-curve-status')).to_contain_text('Outgoing handle moved')
    assert page.get_by_label('Outgoing handle X',exact=True).input_value()==str(precise[0])
    independent=read('independent.json')
    assert independent['handles'][1][1]==precise
    assert independent['handles'][1][0]==original['handles'][1][0]
    before_link=path.get_attribute('d')
    page.locator('#render-handle-link').check()
    assert path.get_attribute('d')==before_link
    set_out(.3,.4)
    linked=read('linked.json')
    assert linked['linked_handles']==[False,True,False]
    assert linked['handles'][1][0]==pytest.approx([-.12,-.16])
    assert math.hypot(*linked['handles'][1][0])==pytest.approx(.2)
    page.locator('#btn-object-undo').click()
    assert read('undo_move.json')['handles']==independent['handles']
    page.locator('#btn-object-undo').click()
    assert not page.locator('#render-handle-link').is_checked()
    assert 'linked_handles' not in read('undo_link.json')
    page.locator('#btn-object-redo').click();page.locator('#btn-object-redo').click()
    assert read('redone.json')==linked
    handle=canvas.locator('[data-curve-anchor="1"][data-curve-handle="1"]')
    handle.scroll_into_view_if_needed();box=handle.bounding_box()
    x,y=box['x']+box['width']/2,box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+12,y+10,steps=4);page.mouse.up()
    dragged=read('linked_drag.json')
    assert dragged['handles']!=linked['handles']
    assert math.hypot(*dragged['handles'][1][0])==pytest.approx(.2,abs=1e-12)
    a,b=dragged['handles'][1]
    assert a[0]*b[1]-a[1]*b[0]==pytest.approx(0,abs=1e-12)
    page.locator('#btn-object-undo').click();assert read('undo_drag.json')==linked
    page.locator('#render-handle-link').uncheck()
    set_out(.1,.2)
    broken=read('broken.json')
    assert 'linked_handles' not in broken
    assert broken['handles'][1][0]==linked['handles'][1][0]
    page.locator('#btn-object-undo').click()  # undo move, retain independent policy
    page.locator('#render-handle-link').check()
    assert read('relinked.json')==linked
    # Bounds errors leave geometry/history untouched and the typed value
    # available for correction; they do not silently clamp or shorten.
    set_out(2,.4)
    expect(page.locator('#render-curve-status')).to_contain_text('from -1 to 1')
    assert page.get_by_label('Outgoing handle X',exact=True).input_value()=='2'
    assert read('after_invalid.json')==linked
    reveal(page,'#render-object-lock')
    page.locator('#render-object-lock').check()
    expect(page.get_by_label('Incoming handle X',exact=True)).to_be_disabled()
    page.locator('#render-object-lock').uncheck()
    controls()
    reports=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-curve-handles-browser'))
    reports.mkdir(parents=True,exist_ok=True);name=atlas_page.viewport['name']
    panel=page.locator('#render-curve-handle-fields')
    expect(panel).to_be_visible()
    # Native numeric editors may scroll a full-precision decimal internally;
    # the actual fields and panel must stay within their available layout.
    assert panel.locator('input[type=number]').evaluate_all('(nodes)=>nodes.every(n=>{const r=n.getBoundingClientRect(),p=n.parentElement.getBoundingClientRect();return r.left>=p.left-1&&r.right<=p.right+1&&r.right<=innerWidth+1;})')
    panel.screenshot(path=str(reports/f'{name}-controls.png'))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    # Observe the real stored document before the explicit Save action: the
    # ordinary change notification must have completed its debounced autosave.
    from world.map_documents import read_document
    scene=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    document_id=page.locator('#map-document-select').input_value()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    autosaved=read_document(str(scene),document_id)['settings']['appearance']['objects']
    assert autosaved==[linked]
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===1")
    open_object_panel(page)
    page.locator('#render-object-list').select_option('numeric_curve');controls()
    assert page.locator('#render-handle-link').is_checked()
    restored=read('restored.json');assert restored==linked
    # A malformed saved policy is refused through the actual recipe importer.
    bad=json.loads((tmp_path/'restored.json').read_text())
    bad['settings']['appearance']['objects'][0]['linked_handles']=[1,True,False]
    bad_file=tmp_path/'invalid_link.json';bad_file.write_text(json.dumps(bad))
    page.locator('#render-import-recipe').set_input_files(bad_file)
    expect(page.locator('#render-recipe-status')).to_contain_text('Recipe was not loaded:')
    assert read('after_bad_recipe.json')==linked
    canvas.scroll_into_view_if_needed();canvas.screenshot(path=str(reports/f'{name}-canvas.png'))
    (reports/f'{name}.json').write_text(json.dumps({'viewport':atlas_page.viewport,'original':original,
        'independent':independent,'linked':linked,'broken':broken,'restored':restored,
        'autosaved_before_explicit_save':autosaved,'interception':False,'document_overflow':False,'boolean_shapes':'still open'},indent=2)+'\n')
