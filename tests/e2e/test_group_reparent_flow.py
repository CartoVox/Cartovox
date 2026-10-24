"""Tree reparenting preserves authored geometry and portable hierarchy."""
import pytest
from playwright.sync_api import expect
from test_nested_groups_flow import controls,named_items,count
from test_transform_handles_flow import setup
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import reveal
pytestmark=pytest.mark.e2e


def values():return named_items()+[item(id='wing-object',kind='rectangle',group='wing',group_names=['East wing'],x=75,y=65,size=6)]
def row(page,id):
    selector=f'[data-group-id="{id}"]'
    reveal(page,selector)
    return page.locator(selector)
def drag(page,source,target):
    # Start the drag before Playwright scrolls the destination into view. Its
    # drag_to can scroll beneath the held pointer before native dragstart.
    source.scroll_into_view_if_needed();box=source.bounding_box()
    x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+8,y,steps=4)
    target.hover();target.hover();page.mouse.up()

def picker(page):
    reveal(page,'#render-group-move-controls')
def move(page,parent):
    picker(page);page.get_by_label('New parent group',exact=True).select_option('group:'+parent if parent else 'root:')
    reveal(page,'#btn-group-move');page.get_by_role('button',name='Move group',exact=True).click()


def test_picker_hidden_members_undo_backup_and_noop(atlas_page,tmp_path):
    original=values();original[1]['visible']=False
    page,_=setup(atlas_page,tmp_path,original,'portrait');controls(page)
    row(page,'table').click();count(page,2);move(page,'wing')
    expect(page.locator('#render-group-move-status')).to_contain_text('Group moved')
    count(page,2);expect(row(page,'table')).to_be_focused()
    changed=read_recipe(page,tmp_path)['objects']
    assert changed[0]['group_path']==['wing','table']
    assert changed[0]['group_names']==['East wing','Dining tables']
    assert not changed[1]['visible']
    for before,after in zip(original,changed):
        assert {k:v for k,v in before.items() if k not in ('group','group_path','group_names')}=={k:v for k,v in after.items() if k not in ('group','group_path','group_names')}
    move(page,'wing');expect(page.locator('#render-group-move-status')).to_contain_text('already has that parent')
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==original
    page.locator('#btn-object-redo').click();assert read_recipe(page,tmp_path,'redo.json')['objects']==changed
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'reparent.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'backup.json')['objects']==changed
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===4")
    assert read_recipe(page,tmp_path,'reload.json')['objects']==changed


def test_drag_drop_root_cycle_cancel_and_locked_destination(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,values(),'square');controls(page)
    drag(page,row(page,'table'),row(page,'wing'))
    expect(page.locator('#render-group-move-status')).to_contain_text('Group moved')
    assert read_recipe(page,tmp_path)['objects'][0]['group_path']==['wing','table']
    drag(page,row(page,'table'),page.locator('#render-group-root-drop'))
    result=read_recipe(page,tmp_path,'root.json')['objects'];assert result[0]['group']=='table' and result[0]['group_path']==[]
    page.locator('#btn-object-undo').click()
    # An invalid drop does not commit; the dragover reports the cycle.
    drag(page,row(page,'wing'),row(page,'table'))
    assert read_recipe(page,tmp_path,'cycle.json')['objects'][0]['group_path']==['wing','table']
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'before.json')['objects']==original
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('wing-object');reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    row(page,'table').click();move(page,'wing')
    expect(page.locator('#render-group-move-status')).to_contain_text('Unlock')
    assert read_recipe(page,tmp_path,'locked.json')['objects'][0]['group_path']==['room','table']
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check();move(page,'')
    expect(page.locator('#render-group-move-status')).to_contain_text('drawing layers')
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    # Starting a native drag and pressing Escape must not change ancestry.
    source=row(page,'table');source.scroll_into_view_if_needed();box=source.bounding_box()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.down();page.mouse.move(box['x']+box['width']/2+30,box['y']+box['height']/2+10,steps=4);page.keyboard.press('Escape');page.mouse.up()
    assert read_recipe(page,tmp_path,'cancel.json')['objects'][0]['group_path']==['room','table']
    page.locator('#render-group-controls').screenshot(path=str(tmp_path/'reparent.png'))


def test_parent_search_beyond_page_depth_and_keyboard(atlas_page,tmp_path):
    chain=[f'd{i}' for i in range(8)]
    original=values()+[item(id=f'o{i}',group=f'g{i}',group_names=[f'Annex {i:03}'],size=1) for i in range(105)]+[item(id='deep',group='d0',group_path=chain)]
    page,_=setup(atlas_page,tmp_path,original,'square');controls(page);row(page,'table').click();picker(page)
    expect(page.locator('#render-group-parent option')).to_have_count(102)
    page.get_by_label('Find parent groups',exact=True).fill('Annex 104')
    expect(page.locator('#render-group-parent option')).to_have_count(3)
    page.get_by_label('New parent group',exact=True).select_option('group:g104')
    page.get_by_role('button',name='Move group',exact=True).focus();page.keyboard.press('Enter')
    count(page,2);expect(row(page,'table')).to_be_focused()
    assert read_recipe(page,tmp_path)['objects'][0]['group_path']==['g104','table']
    page.get_by_label('Find parent groups',exact=True).fill('')
    # Search by the deepest group's automatic number to reach it past the cap.
    page.get_by_label('Find artwork groups',exact=True).fill('')
    page.get_by_label('Find parent groups',exact=True).fill('Group')
    page.get_by_label('New parent group',exact=True).select_option('group:d7')
    reveal(page,'#btn-group-move');page.get_by_role('button',name='Move group',exact=True).click()
    expect(page.locator('#render-group-move-status')).to_contain_text('eight group levels')
    assert read_recipe(page,tmp_path,'depth.json')['objects'][0]['group_path']==['g104','table']
    assert page.locator('#render-group-controls').evaluate('el=>el.scrollWidth<=el.clientWidth+1')


def test_external_and_stale_drops_do_not_change_ancestry(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,values(),'square');controls(page)
    transfer=page.evaluate_handle("()=>{const data=new DataTransfer();data.setData('application/x-atlas-artwork-group','table');return data;}")
    row(page,'wing').dispatch_event('drop',{'dataTransfer':transfer})
    assert read_recipe(page,tmp_path,'external.json')['objects']==original
    # Controlled drag events allow an intervening real UI edit, which a native
    # drag normally blocks, to exercise the stale-composition recovery boundary.
    row(page,'table').dispatch_event('dragstart',{'dataTransfer':transfer})
    reveal(page,'#render-object-list');page.locator('#render-object-list').select_option('wing-object');reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    edited=read_recipe(page,tmp_path,'edited.json')['objects']
    row(page,'wing').dispatch_event('drop',{'dataTransfer':transfer})
    expect(page.locator('#render-group-move-status')).to_contain_text('Artwork changed during this drag')
    assert read_recipe(page,tmp_path,'stale.json')['objects']==edited
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo-stale.json')['objects']==original
    transfer.dispose()
