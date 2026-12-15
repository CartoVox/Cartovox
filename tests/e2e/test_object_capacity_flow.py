"""Large scenes remain editable, searchable, recoverable and bounded."""
import json
import pytest
from test_scene_capacity_flow import open_capacity_scene
from test_standalone_scene_flow import navigating
from test_object_capacity import thousand_objects
from conftest import reveal

pytestmark=pytest.mark.e2e


def load_objects(page,tmp_path,objects):
    recipe=tmp_path/'objects.json'
    recipe.write_text(json.dumps({'format':'atlas-cartography-recipe','version':1,'name':'Large scene',
        'settings':{'base':'full','layers':['scene','objects'],'appearance':{
        'scene':{'space':'local','canvas':'square'},'objects':objects}}}))
    page.locator('#render-import-recipe').set_input_files(recipe)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.',exact=False).wait_for()


def test_thousand_object_navigation_edit_undo_and_recovery(atlas_page,tmp_path):
    page=open_capacity_scene(atlas_page)
    load_objects(page,tmp_path,thousand_objects())
    assert page.locator('#render-object-list option').count()==200
    assert '1000 / 50000' in page.locator('#render-object-count').inner_text()
    assert len(page.evaluate('AtlasRenderObjects.debug.drawnIds()'))==999
    reveal(page,'#btn-object-next')
    page.locator('#btn-object-next').click()
    assert '201–400 of 1000' in page.locator('#render-object-page').inner_text()
    page.locator('#render-object-search').fill('Tree 12')
    assert page.locator('#render-object-list option').count()==11
    page.locator('#render-object-list').select_option('object-12')
    reveal(page,'#render-object-name')
    page.locator('#render-object-name').fill('Named clearing')
    page.locator('#btn-object-apply').click()
    assert page.locator('#render-object-name').input_value()=='Named clearing'
    page.locator('#btn-object-undo').click()
    assert page.locator('#render-object-name').input_value()=='Tree 12'
    reveal(page,'#render-object-search')
    page.locator('#render-object-search').fill('')
    page.locator('#render-object-filter').select_option('hidden')
    assert page.locator('#render-object-list option').count()==1
    page.locator('#render-object-list').select_option('object-5')
    page.locator('#render-object-filter').select_option('locked')
    page.locator('#render-object-list').select_option('object-6')
    assert page.locator('#render-object-name').is_disabled()
    page.locator('#render-object-filter').select_option('all')
    page.locator('#render-object-search').fill('Tree 999')
    page.locator('#render-object-list').select_option('object-999')
    assert '2 selected' in page.locator('#render-object-count').inner_text()
    # The same group spans the first and last list pages. Keyboard edits act on both.
    canvas=page.locator('#render-object-canvas')
    canvas.focus();page.keyboard.press('ArrowRight')
    assert float(page.locator('#render-object-x').input_value())==96.1
    page.locator('#render-object-search').fill('Tree 0')
    page.locator('#render-object-list').select_option('object-0')
    assert float(page.locator('#render-object-x').input_value())==2.5
    page.locator('#btn-object-undo').click()
    # A thousand objects are well inside the cap: the grove copies, and Undo
    # takes the copy back. The cap itself is met in test_scene_capacity_flow.
    reveal(page,'#btn-object-copy');page.locator('#btn-object-copy').click()
    page.wait_for_function("document.querySelector('#render-object-count').textContent.includes('1002 / 50000')")
    page.locator('#btn-object-undo').click()
    assert '1000 / 50000' in page.locator('#render-object-count').inner_text()
    reveal(page,'#btn-object-reveal');page.locator('#btn-object-reveal').click()
    assert page.locator('#render-object-list').input_value()!=''
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page): page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.wait_for_function("document.querySelector('#render-object-count').textContent.includes('1000 / 50000')")
    assert page.locator('#render-object-list option').count()==200


def drawing_box(canvas):
    # The pointer is in the SVG's drawing coordinates. The CSS border
    # and any letterboxing do not contribute to a percentage of travel.
    return canvas.evaluate("""el => {
      const m = el.getScreenCTM(), box = el.viewBox.baseVal;
      return {x:m.e, y:m.f, width:m.a*box.width, height:m.d*box.height};
    }""")


def test_drag_retains_nodes_and_cancel_and_effects_redraw(atlas_page,tmp_path):
    page=open_capacity_scene(atlas_page)
    objects=thousand_objects()
    objects[-1].update(group='',x=50,y=50,size=5)
    load_objects(page,tmp_path,objects)
    reveal(page,'#render-object-mode')
    page.locator('#render-object-mode').select_option('select')
    reveal(page,'#render-object-search')
    page.locator('#render-object-search').fill('no matching object')
    assert page.locator('#render-object-list option').count()==0
    canvas=page.locator('#render-object-canvas');canvas.locator('[data-object-id="object-999"] rect').scroll_into_view_if_needed()
    # Actual browser pointer capture, then inspect identity after multiple frames.
    box=drawing_box(canvas);x=box['x']+box['width']*.5;y=box['y']+box['height']*.5
    page.mouse.move(x,y);page.mouse.down()
    assert page.locator('#render-object-list').input_value()=='object-999'
    page.evaluate("""() => {
      window.heldNode=document.querySelector('[data-object-id="object-999"]');
      window.otherNode=document.querySelector('[data-object-id="object-100"]');
      window.dragMutations=[];
      window.dragObserver=new MutationObserver(rows=>window.dragMutations.push(...rows.map(r=>r.type)));
      window.dragObserver.observe(document.querySelector('#render-object-canvas'),{childList:true,subtree:true});
    }""")
    # WebKit delivers whole-pixel pointer events. Travel the nearest
    # whole pixel to 8% and check its exact distance in sheet units.
    travel = round(box['width']*.08)
    for i in range(1,5):
        page.mouse.move(x+travel*i/4,y+box['height']*.01*i)
        page.evaluate('() => new Promise(requestAnimationFrame)')
    evidence=page.evaluate("""() => ({same:heldNode===document.querySelector('[data-object-id="object-999"]'),
      other:otherNode===document.querySelector('[data-object-id="object-100"]'),
      transform:heldNode.getAttribute('transform'),childChanges:dragMutations.length})""")
    assert evidence['same'] and evidence['other'] and evidence['childChanges']==0
    assert evidence['transform'].startswith('translate(') and evidence['transform']!='translate(0 0)'
    page.evaluate('() => dragObserver.disconnect()')
    page.mouse.up()
    assert float(page.locator('#render-object-x').input_value())==pytest.approx(50+100*travel/box['width'])
    page.locator('#btn-object-undo').click()
    assert float(page.locator('#render-object-x').input_value())==50
    # Cancel a queued translation before the next frame; it must never return later.
    canvas.locator('[data-object-id="object-999"] rect').scroll_into_view_if_needed();box=drawing_box(canvas)
    x=box['x']+box['width']*.5;y=box['y']+box['height']*.5
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+box['width']*.1,y)
    page.evaluate("""() => document.querySelector('#render-object-canvas').dispatchEvent(
      new PointerEvent('pointercancel',{pointerId:1,bubbles:true}))""")
    page.mouse.up();page.evaluate('() => new Promise(requestAnimationFrame)')
    assert float(page.locator('#render-object-x').input_value())==50
    # A masked object takes the full redraw path so absolute mask geometry travels too.
    objects[-1]['masks']=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=1)]
    load_objects(page,tmp_path,objects)
    canvas.locator('[data-object-id="object-999"] rect').scroll_into_view_if_needed();box=drawing_box(canvas)
    x=box['x']+box['width']*.5;y=box['y']+box['height']*.5
    page.mouse.move(x,y);page.mouse.down()
    before=float(canvas.locator('#paint-mask-object-999 circle').get_attribute('cx'))
    travel = round(box['width']*.05)
    page.mouse.move(x+travel,y)
    page.evaluate('() => new Promise(requestAnimationFrame)')
    after=float(canvas.locator('#paint-mask-object-999 circle').get_attribute('cx'))
    assert after==pytest.approx(before+1000*travel/box['width'],abs=1)
    page.mouse.up()
    page.locator('#btn-object-undo').click()
    assert float(page.locator('#render-object-x').input_value())==50
    (tmp_path/'drag-evidence.json').write_text(json.dumps(evidence,indent=2))
