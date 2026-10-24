"""Exact independent-axis handles integrate with history, pointer and saved map flows."""
import json
import math
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup,grip,begin,status,pending_preview_save
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def test_rotated_group_side_resize_undo_reopen_and_backup(atlas_page,tmp_path):
    original=[item(id='a',kind='rectangle',x=43,y=43,size=8,aspect=1.2,angle=30,group='room'),
              item(id='b',kind='rectangle',x=57,y=53,size=6,aspect=.8,angle=120,group='room')]
    page,_=setup(atlas_page,tmp_path,original,'portrait')
    assert page.locator('[data-transform-handle]').count()==9
    x,y=begin(page,'e');page.mouse.move(x+25*math.cos(math.pi/6),y+25*math.sin(math.pi/6),steps=5);page.mouse.up()
    status(page,'Selection transformed')
    resized=read_recipe(page,tmp_path)
    a,b=resized['objects'];factor=a['aspect']/original[0]['aspect']
    assert factor>1 and a['size']==original[0]['size']
    assert b['size']==pytest.approx(original[1]['size']*factor)
    assert b['aspect']==pytest.approx(original[1]['aspect']/factor)
    assert [a['angle'],b['angle']]==[30,120]
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==original
    page.locator('#btn-object-redo').click()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'stretched.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'restored.json')['objects']==resized['objects']
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    assert read_recipe(page,tmp_path,'reopened.json')['objects']==resized['objects']


def test_side_keyboard_opposite_edge_limits_and_cancel(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,[item(id='one',kind='rectangle',x=50,y=50,size=8,aspect=2,angle=35)],'square')
    for handle in ['e','s']:
        grip(page,handle).focus();page.keyboard.press('ArrowUp')
        assert grip(page,handle).evaluate('el=>el===document.activeElement')
        result=read_recipe(page,tmp_path,handle+'.json')['objects'][0]
        if handle=='e':
            assert result['size']==8 and result['aspect']==pytest.approx(2.1)
        else:
            assert result['size']==pytest.approx(8.4) and result['aspect']==pytest.approx(2/1.05)
        assert result['angle']==35
        page.locator('#btn-object-undo').click()
        assert read_recipe(page,tmp_path,'un-'+handle+'.json')['objects']==original
    from world import map_documents as docs
    folder=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with pending_preview_save(page) as finish:
        before=docs.read_document(folder,'composition')
        x,y=begin(page,'s');page.mouse.move(x-15,y+25,steps=3);status(page,'Height:')
        finish()
        assert docs.read_document(folder,'composition')==before
    page.keyboard.press('Escape');page.mouse.up();status(page,'Transform cancelled')
    assert read_recipe(page,tmp_path,'cancel.json')['objects']==original
    x,y=begin(page,'e');page.mouse.move(x+30,y+20,steps=3)
    page.evaluate("document.querySelector('#render-object-canvas').dispatchEvent(new PointerEvent('pointercancel',{pointerId:1,bubbles:true}))")
    page.mouse.up();status(page,'Transform cancelled')
    assert read_recipe(page,tmp_path,'pointer.json')['objects']==original
    # Bounds are reached as a shared factor, without flips or a partial application.
    for _ in range(20):grip(page,'e').press('Shift+ArrowUp')
    assert float(page.locator('#render-object-aspect').input_value())==pytest.approx(4)
    grip(page,'e').press('Shift+ArrowUp');status(page,'limit reached')
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'side-handles.png'))


def test_mixed_angles_and_partial_or_locked_groups_do_not_offer_side_handles(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path)
    assert page.locator('[data-transform-handle]').count()==5
    expect(page.locator('#render-side-handle-help')).to_contain_text('mixes rotations')
    reveal(page,'#render-object-angle');page.locator('#render-object-angle').fill('0');(reveal(page,'#btn-object-apply') or page.get_by_role('button',name='Apply object changes',exact=True).click())
    assert page.locator('[data-transform-handle]').count()==9
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    assert page.locator('[data-transform-handle]').count()==0
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    reveal(page,'#render-layer-visible');page.locator('#render-layer-visible').uncheck()
    assert page.locator('[data-transform-handle]').count()==0
    reveal(page,'#render-layer-visible')
    page.locator('#render-layer-visible').check()
    reveal(page,'#render-object-zoom')
    page.locator('#render-object-zoom').select_option('2')
    page.wait_for_function("Math.abs((document.querySelector('[data-transform-handle=e]')?.getBoundingClientRect().width||0)-26)<2")
