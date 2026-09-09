"""Nested map groups retain their children through editing and portable saves."""
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup,grip
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

pytestmark=pytest.mark.e2e

def controls(page):
    if not page.locator('#render-group-controls').evaluate('el=>el.open'):
        page.get_by_text('Nested groups',exact=True).click()

def select(page,id):page.locator('#render-object-list').select_option(id)
def enter(page):controls(page);page.get_by_role('button',name='Edit selected group',exact=True).click()
def parent(page):controls(page);page.get_by_role('button',name='Select parent group',exact=True).click()
def count(page,n):expect(page.locator('#render-object-count')).to_contain_text(f'· {n} selected')

def test_combine_edit_child_ungroup_undo_and_backup(atlas_page,tmp_path):
    original=[item(id='a',kind='rectangle',group='table',x=35,y=40,size=6),item(id='b',kind='rectangle',group='table',x=45,y=40,size=6),item(id='c',kind='rectangle',group='bench',x=60,y=60,size=6),item(id='d',kind='rectangle',group='bench',x=70,y=60,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'square')
    page.get_by_role('button',name='Select all visible',exact=True).click()
    page.get_by_role('button',name='Group selection',exact=True).click();count(page,4)
    grouped=read_recipe(page,tmp_path)['objects'];outer=grouped[0]['group']
    assert all(o['group']==outer for o in grouped)
    assert grouped[0]['group_path']==[outer,'table'] and grouped[2]['group_path']==[outer,'bench']
    select(page,'a');enter(page);count(page,2)
    grip(page,'rotate').press('Shift+ArrowRight')
    rotated=read_recipe(page,tmp_path,'rotated.json')['objects']
    assert [o['angle'] for o in rotated]==[15,15,0,0]
    parent(page);count(page,4)
    page.get_by_role('button',name='Ungroup selection',exact=True).click()
    split=read_recipe(page,tmp_path,'split.json')['objects']
    assert [o['group'] for o in split]==['table','table','bench','bench']
    assert all(o['group_path']==[] for o in split)
    page.get_by_role('button',name='Undo object edit',exact=True).click()
    assert read_recipe(page,tmp_path,'undo.json')['objects']==rotated
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'nested.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'restored.json')['objects']==rotated
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===4")
    assert read_recipe(page,tmp_path,'reopened.json')['objects']==rotated


def test_nested_copy_add_and_individual_transform(atlas_page,tmp_path):
    original=[item(id='a',kind='rectangle',group='room',group_path=['room','table'],x=35,y=40,size=6),item(id='b',kind='rectangle',group='room',group_path=['room','table'],x=45,y=40,size=6),item(id='c',kind='rectangle',group='room',x=65,y=65,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'portrait')
    enter(page);count(page,2)
    page.get_by_role('button',name='Duplicate object',exact=True).click()
    copies=read_recipe(page,tmp_path)['objects'][3:];assert len(copies)==2
    assert copies[0]['group_path'][0]=='room'
    assert copies[0]['group_path'][1]==copies[1]['group_path'][1]!='table'
    enter(page);count(page,1)
    grip(page,'e').press('Shift+ArrowUp')
    changed=read_recipe(page,tmp_path,'one.json')['objects']
    assert changed[:3]==original
    assert sum(o['aspect']!=1 for o in changed[3:])==1
    page.get_by_role('button',name='Add at center',exact=True).click()
    added=read_recipe(page,tmp_path,'added.json')['objects'][-1]
    assert added['group_path']==copies[0]['group_path']
    page.get_by_role('button',name='Undo object edit',exact=True).click()
    assert len(read_recipe(page,tmp_path,'undo.json')['objects'])==5
    parent(page);count(page,2)
    page.get_by_role('button',name='Return to whole map',exact=True).click();count(page,5)
    # Selecting an outside object exits entered group scope.
    enter(page);select(page,'c');count(page,1)
    expect(page.get_by_role('button',name='Edit selected group',exact=True)).to_be_disabled()
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'nested-groups.png'))


def test_depth_limit_and_locked_descendants(atlas_page,tmp_path):
    path=['root']+[f'level{i}' for i in range(7)]
    original=[item(id='a',group='root',group_path=path,x=40,size=6),item(id='b',group='root',group_path=path,x=55,size=6),item(id='outside',x=80,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'square')
    page.get_by_role('button',name='Select all visible',exact=True).click()
    page.get_by_role('button',name='Group selection',exact=True).click()
    assert read_recipe(page,tmp_path)['objects']==original
    select(page,'a')
    count(page,2);controls(page)
    for level in range(8):
        expect(page.get_by_role('button',name='Edit selected group',exact=True)).to_be_enabled()
        enter(page)
        expect(page.locator('#render-group-status')).to_contain_text(f'level {level+1}')
    count(page,1);expect(page.get_by_role('button',name='Edit selected group',exact=True)).to_be_disabled()
    page.locator('#render-object-lock').check()
    parent(page);count(page,2)
    assert page.locator('[data-transform-handle]').count()==0
    # Entering lets an unlocked child be edited without modifying the locked sibling.
    enter(page);select(page,'b');assert page.locator('[data-transform-handle]').count()==9
    grip(page,'rotate').press('ArrowRight')
    rotated=read_recipe(page,tmp_path,'locked.json')['objects']
    assert rotated[0]['angle']==0 and rotated[1]['angle']==5
    select(page,'outside');expect(page.locator('#render-group-status')).to_contain_text('Whole map')
    count(page,1)



def named_items():
    return [item(id='a',kind='rectangle',group='room',group_path=['room','table'],group_names=['Great hall','Dining tables'],x=35,y=40,size=6),item(id='b',kind='rectangle',group='room',group_path=['room','table'],group_names=['Great hall','Dining tables'],x=45,y=40,size=6),item(id='c',kind='rectangle',group='room',group_names=['Great hall'],x=65,y=65,size=6)]


def test_group_navigator_rename_history_and_backup(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path,named_items(),'square');controls(page)
    page.get_by_label('Artwork group hierarchy',exact=True).select_option('table');count(page,2)
    expect(page.locator('#render-group-status')).to_contain_text('Great hall')
    page.get_by_label('Selected group name',exact=True).fill('Banquet tables');page.get_by_role('button',name='Rename selected group',exact=True).click()
    result=read_recipe(page,tmp_path)['objects'];assert result[0]['group_names']==['Great hall','Banquet tables']
    assert result[2]['group_names']==['Great hall']
    page.get_by_role('button',name='Undo object edit',exact=True).click()
    assert read_recipe(page,tmp_path,'undo-name.json')['objects']==named_items()
    page.get_by_role('button',name='Redo object edit',exact=True).click()
    page.locator('#btn-map-document-save').click();page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'named.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'named-backup.json')['objects']==result
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    assert read_recipe(page,tmp_path,'named-reload.json')['objects']==result


def test_group_search_locked_feedback_and_independent_duplicate(atlas_page,tmp_path):
    values=named_items();values[1]['locked']=True;values[1]['visible']=False
    page,_=setup(atlas_page,tmp_path,values,'portrait');controls(page)
    page.get_by_label('Find artwork groups',exact=True).fill('Dining')
    expect(page.locator('#render-group-tree option')).to_have_count(1)
    expect(page.locator('#render-group-tree option')).to_contain_text('1 hidden · 1 locked')
    page.get_by_label('Artwork group hierarchy',exact=True).select_option('table');count(page,2)
    assert page.locator('[data-transform-handle]').count()==0
    page.get_by_label('Selected group name',exact=True).fill('Locked tables');page.get_by_label('Selected group name',exact=True).press('Enter')
    renamed=read_recipe(page,tmp_path)['objects'];assert renamed[1]['locked'] and not renamed[1]['visible']
    assert renamed[0]['group_names'][1]=='Locked tables'
    page.get_by_label('Find artwork groups',exact=True).fill('no match')
    expect(page.locator('#render-group-list-status')).to_contain_text('No matching groups')
    page.get_by_label('Find artwork groups',exact=True).fill('')
    page.get_by_label('Artwork group hierarchy',exact=True).select_option('table')
    enter(page);select(page,'a');count(page,1)
    # Additions inside a named group inherit its full name path.
    page.get_by_role('button',name='Add at center',exact=True).click()
    added=read_recipe(page,tmp_path,'named-add.json')['objects'][-1]
    assert added['group_names']==['Great hall','Locked tables']
    page.locator('#render-group-controls').screenshot(path=str(tmp_path/'named-groups.png'))


def test_group_pagination_and_name_search(atlas_page,tmp_path):
    values=[item(id=f'o{i}',group=f'g{i}',group_names=[f'Room {i:03d}'],x=50,size=1) for i in range(105)]
    page,_=setup(atlas_page,tmp_path,values,'square');controls(page)
    expect(page.locator('#render-group-tree option')).to_have_count(100)
    page.get_by_role('button',name='Next groups',exact=True).click()
    expect(page.locator('#render-group-tree option')).to_have_count(5)
    page.get_by_label('Artwork group hierarchy',exact=True).select_option('g104');count(page,1)
    page.get_by_label('Selected group name',exact=True).fill('Upper tower');page.get_by_role('button',name='Rename selected group',exact=True).click()
    page.get_by_label('Find artwork groups',exact=True).fill('Upper tower')
    expect(page.locator('#render-group-tree option')).to_have_count(1)
    expect(page.locator('#render-group-tree option')).to_contain_text('Upper tower')
    assert read_recipe(page,tmp_path)['objects'][104]['group_names']==['Upper tower']
