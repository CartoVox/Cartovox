"""Artwork alignment previews preserve whole groups and commit only on release."""
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def start(page,x=31.5,y=30):
    canvas=page.locator('#render-object-canvas');canvas.scroll_into_view_if_needed();box=canvas.bounding_box()
    at=lambda x,y:(box['x']+box['width']*x/100,box['y']+box['height']*y/100)
    page.mouse.move(*at(x,y));page.mouse.down();return at,box


def values(mask=False):
    return [item(id='a',kind='rectangle',x=30,y=30,size=8,group='moving',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=.5)] if mask else []),item(id='b',kind='rectangle',x=40,y=30,size=8,group='moving'),item(id='target',kind='rectangle',x=70,y=60,size=8,locked=True)]


@pytest.mark.parametrize('masked',[False,True])
def test_snap_group_preview_undo_and_backup(atlas_page,tmp_path,masked):
    page,original=setup(atlas_page,tmp_path,values(masked),'portrait')
    reveal(page,'#render-object-art-snap')
    page.get_by_label('Snap to artwork',exact=True).check()
    at,box=start(page)
    # Group center moves from (35,30) to target (70,60); miss by 3 screen pixels.
    page.mouse.move(at(66.5,60)[0]-3,at(66.5,60)[1]-3,steps=4)
    expect(page.locator('[data-snap-guides] line')).to_have_count(2)
    expect(page.locator('#render-art-snap-status')).to_contain_text('Aligned')
    # A keyboard-triggered export while the pointer is held sees committed positions.
    reveal(page,'#btn-render-export-recipe')
    with page.expect_download() as download:page.locator('#btn-render-export-recipe').press('Enter')
    saved=tmp_path/'pending.json';download.value.save_as(saved)
    import json
    assert json.loads(saved.read_text())['settings']['appearance']['objects']==original
    page.mouse.up()
    expect(page.locator('[data-snap-guides]')).to_have_count(0)
    result=read_recipe(page,tmp_path)['objects']
    assert result[0]['x']==pytest.approx(65);assert result[1]['x']==pytest.approx(75)
    assert result[0]['y']==pytest.approx(60);assert result[1]['y']==pytest.approx(60)
    assert result[2]==original[2]
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==original
    page.locator('#btn-object-redo').click();assert read_recipe(page,tmp_path,'redo.json')['objects']==result
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'snap.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'backup.json')['objects']==result
    expect(page.get_by_label('Snap to artwork',exact=True)).not_to_be_checked()


def test_snap_cancel_bypass_hidden_targets_and_selection_change(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,values(),'square');reveal(page,'#render-object-art-snap');page.get_by_label('Snap to artwork',exact=True).check()
    for method in ['escape','pointer','capture','selection']:
        reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('a');at,box=start(page)
        page.mouse.move(at(66.5,60)[0]-3,at(66.5,60)[1]-3,steps=3)
        expect(page.locator('[data-snap-guides] line')).to_have_count(2)
        if method=='escape':page.keyboard.press('Escape')
        elif method=='selection':reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('target')
        else:page.locator('#render-object-canvas').dispatch_event('pointercancel' if method=='pointer' else 'lostpointercapture',{'pointerId':1})
        page.mouse.up();assert read_recipe(page,tmp_path,method+'.json')['objects']==original
        expect(page.locator('[data-snap-guides]')).to_have_count(0)
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('a');at,box=start(page)
    page.keyboard.down('Alt');page.mouse.move(at(66.5,60)[0]-3,at(66.5,60)[1]-3,steps=3)
    expect(page.locator('[data-snap-guides]')).to_have_count(0)
    page.mouse.up();page.keyboard.up('Alt')
    result=read_recipe(page,tmp_path,'bypass.json')['objects'];assert result[0]['x']!=pytest.approx(65)
    page.locator('#btn-object-undo').click()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('target');reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    page.locator('#render-object-visible').uncheck();page.locator('#btn-object-apply').click()
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('a');at,box=start(page)
    page.mouse.move(at(66.5,60)[0]-3,at(66.5,60)[1]-3,steps=3)
    expect(page.locator('[data-snap-guides]')).to_have_count(0)
    page.keyboard.press('Escape');page.mouse.up()


def test_snap_zoom_and_grid_priority(atlas_page,tmp_path):
    original=[item(id='a',kind='rectangle',x=16,y=20,size=6),item(id='target',kind='rectangle',x=39.8,y=40,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'square')
    reveal(page,'#render-object-art-snap')
    page.get_by_label('Snap to artwork',exact=True).check()
    page.locator('#render-object-zoom').select_option('2')
    # Clear selection so the tiny zoomed artwork cannot be covered by a resize handle.
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('target')
    at,box=start(page,16,20)
    page.mouse.move(at(39.8,40)[0]-3,at(39.8,40)[1]-3,steps=3)
    expect(page.locator('[data-snap-guides] line')).to_have_count(2)
    page.mouse.up();result=read_recipe(page,tmp_path)['objects'];assert result[0]['x']==pytest.approx(39.8)
    page.locator('#btn-object-undo').click();reveal(page,'#render-object-zoom');page.locator('#render-object-zoom').select_option('1')
    # Zoom moved beside the scene viewport (0.9.8); grid snap stayed with the drawing settings.
    reveal(page,'#render-object-snap');page.locator('#render-object-snap').fill('2')
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('target');at,box=start(page,16,20)
    # The grid proposes x=40; the target at 39.8 is within six screen pixels.
    page.mouse.move(*at(39.2,40.2),steps=3)
    expect(page.locator('[data-snap-guides]')).to_have_count(1)
    page.mouse.up();assert read_recipe(page,tmp_path,'grid.json')['objects'][0]['x']==pytest.approx(39.8)
