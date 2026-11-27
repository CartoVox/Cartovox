"""Custom origins integrate with map editing while staying transient guides."""
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup,grip,begin,status,pending_preview_save
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def controls(page):
    reveal(page,'#render-pivot-controls')


def exact(page,x,y):
    controls(page)
    reveal(page,'#render-pivot-x')
    page.get_by_label('Pivot from left (%)',exact=True).fill(str(x))
    page.get_by_label('Pivot from top (%)',exact=True).fill(str(y))
    reveal(page,'#btn-pivot-apply');page.get_by_role('button',name='Apply pivot',exact=True).click()
    expect(page.locator('#render-pivot-status')).to_contain_text('Fixed pivot:')


def test_pivot_pick_rotation_numeric_scale_undo_and_reload(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,[item(id='a',kind='rectangle',x=55,y=50,size=8)],'portrait')
    controls(page);reveal(page,'#btn-pivot-pick');page.get_by_role('button',name='Pick pivot on canvas',exact=True).click()
    canvas=page.locator('#render-object-canvas');box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*.4,'y':box['height']*.5})
    expect(page.locator('#render-pivot-status')).to_contain_text('Fixed pivot:')
    assert float(page.locator('#render-pivot-x').input_value())==pytest.approx(40,abs=.5)
    assert float(page.locator('#render-pivot-y').input_value())==pytest.approx(50,abs=.5)
    exact(page,40,50)
    grip(page,'rotate').press('Shift+ArrowRight')
    result=read_recipe(page,tmp_path)['objects'][0]
    import math
    assert result['x']==pytest.approx(40+15*math.cos(math.pi/12))
    assert result['y']==pytest.approx(50+10*math.sin(math.pi/12))
    assert result['angle']==15
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo.json')['objects']==original
    assert page.locator('[data-transform-pivot]').count()==1
    reveal(page,'#render-selection-scale')
    page.locator('#render-selection-scale').fill('1.2')
    page.locator('#render-selection-angle').fill('0')
    reveal(page,'#btn-selection-transform');page.get_by_role('button',name='Transform selection',exact=True).click()
    scaled=read_recipe(page,tmp_path,'scaled.json')['objects'][0]
    assert scaled['x']==pytest.approx(58) and scaled['y']==50 and scaled['size']==pytest.approx(9.6)
    assert 'pivot' not in read_recipe(page,tmp_path,'guide.json')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'pivot.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert page.locator('[data-transform-pivot]').count()==0
    assert read_recipe(page,tmp_path,'restored.json')['objects'][0]==scaled
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===1")
    assert page.locator('[data-transform-pivot]').count()==0
    assert read_recipe(page,tmp_path,'reopen.json')['objects'][0]==scaled


def test_side_pivot_nudge_reset_cancel_and_selection_scope(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=50,y=50,size=8),item(id='b',kind='rectangle',x=75,y=65,size=6)]
    page,_=setup(atlas_page,tmp_path,objects,'square')
    exact(page,40,50)
    grip(page,'e').press('Shift+ArrowUp')
    widened=read_recipe(page,tmp_path)['objects'][0]
    assert widened['x']==pytest.approx(51) and widened['size']==8 and widened['aspect']==pytest.approx(1.1)
    page.get_by_role('button',name='Custom transform pivot',exact=True).press('Shift+ArrowLeft')
    assert float(page.locator('#render-pivot-x').input_value())==38
    assert page.get_by_role('button',name='Custom transform pivot',exact=True).evaluate('el=>el===document.activeElement')
    marker=page.locator('[data-transform-pivot]');anchor=marker.get_attribute('transform')
    shape=page.locator('[data-object-id=a]').first;shape.scroll_into_view_if_needed();box=shape.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.down()
    page.mouse.move(box['x']+box['width']/2+15,box['y']+box['height']/2+10,steps=3)
    assert marker.get_attribute('transform')==anchor
    page.mouse.up();assert marker.get_attribute('transform')==anchor
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    before=read_recipe(page,tmp_path,'before.json')
    controls(page);reveal(page,'#btn-pivot-pick');page.get_by_role('button',name='Pick pivot on canvas',exact=True).click()
    page.keyboard.press('Escape')
    expect(page.locator('#render-pivot-status')).to_contain_text('cancelled')
    assert float(page.locator('#render-pivot-x').input_value())==38
    assert read_recipe(page,tmp_path,'cancel.json')==before
    reveal(page,'#render-object-list')
    page.locator('#render-object-list').select_option('b')
    assert page.locator('[data-transform-pivot]').count()==0
    controls(page);reveal(page,'#btn-pivot-selection');page.get_by_role('button',name='Use selection centre',exact=True).click()
    assert float(page.locator('#render-pivot-x').input_value())==pytest.approx(75)
    reveal(page,'#btn-pivot-canvas');page.get_by_role('button',name='Use canvas centre',exact=True).click()
    assert float(page.locator('#render-pivot-x').input_value())==50
    reveal(page,'#btn-pivot-reset');page.get_by_role('button',name='Reset pivot',exact=True).click()
    assert page.locator('[data-transform-pivot]').count()==0
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    reveal(page,'#btn-pivot-pick')
    expect(page.get_by_role('button',name='Pick pivot on canvas',exact=True)).to_be_disabled()


def test_custom_pivot_preview_cancel_and_invalid_values(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,[item(id='a',kind='rectangle',x=50,y=50,size=10)],'square')
    exact(page,35,40)
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    from world import map_documents as docs
    folder=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    with pending_preview_save(page) as finish:
        before=docs.read_document(folder,'composition')
        x,y=begin(page,'se');page.mouse.move(x+20,y+25,steps=4);status(page,'Selection size')
        finish();assert docs.read_document(folder,'composition')==before
    page.keyboard.press('Escape');page.mouse.up();status(page,'Transform cancelled')
    assert read_recipe(page,tmp_path,'cancel.json')['objects']==original
    reveal(page,'#render-pivot-x')
    page.get_by_label('Pivot from left (%)',exact=True).fill('201')
    reveal(page,'#btn-pivot-apply');page.get_by_role('button',name='Apply pivot',exact=True).click()
    expect(page.locator('#render-pivot-status')).to_contain_text('within one sheet of the canvas')
    page.get_by_label('Pivot from left (%)',exact=True).fill('')
    reveal(page,'#btn-pivot-apply');page.get_by_role('button',name='Apply pivot',exact=True).click()
    expect(page.locator('#render-pivot-status')).to_contain_text('Enter both')
    # An invalid draft does not change the active origin.
    grip(page,'rotate').press('ArrowUp')
    assert read_recipe(page,tmp_path,'rotated.json')['objects'][0]['angle']==5
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'custom-pivot.png'))



def test_a_pivot_off_the_canvas_can_be_kept_across_selections(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=60,y=50,size=6),item(id='b',kind='rectangle',x=80,y=50,size=6)]
    page,_=setup(atlas_page,tmp_path,objects,'square')
    exact(page,-50,50)
    expect(page.locator('#render-pivot-status')).to_contain_text('off the canvas')
    assert page.locator('[data-transform-pivot][data-off-canvas]').count()==1
    grip(page,'rotate').press('ArrowUp')
    turned=read_recipe(page,tmp_path,'turned.json')['objects']
    # Turned about a point a sheet-width to the left, the stall moves, not only spins.
    assert turned[0]['angle']==5 and turned[0]['y']!=pytest.approx(50)
    controls(page);reveal(page,'#render-pivot-keep');page.get_by_label('Keep this pivot when the selection changes',exact=True).check()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('b')
    expect(page.locator('[data-transform-pivot]')).to_have_count(1)
    grip(page,'rotate').press('ArrowUp')
    again=read_recipe(page,tmp_path,'again.json')['objects']
    assert again[1]['angle']==5 and again[1]['y']!=pytest.approx(50)
    controls(page);page.get_by_label('Keep this pivot when the selection changes',exact=True).uncheck()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('a')
    expect(page.locator('[data-transform-pivot]')).to_have_count(0)
