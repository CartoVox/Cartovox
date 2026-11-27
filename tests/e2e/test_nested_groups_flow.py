"""Nested map groups retain their children through editing and portable saves."""
import pytest
from playwright.sync_api import expect
from test_transform_handles_flow import setup,grip
from test_map_objects import item
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e

def controls(page):
    # The group panel can sit inside an unselected inspector tab, where its summary is
    # present but never clickable. Reveal opens the owning tab and the ancestors first.
    reveal(page,'#render-group-controls')
    if not page.locator('#render-group-controls').evaluate('el=>el.open'):
        page.get_by_text('Nested groups',exact=True).click()

def select(page,id):
    reveal(page,'#render-object-list')
    page.locator('#render-object-list').select_option(id)
def enter(page):controls(page);(reveal(page,'#btn-group-enter') or page.get_by_role('button',name='Edit selected group',exact=True).click())
def parent(page):controls(page);(reveal(page,'#btn-group-parent') or page.get_by_role('button',name='Select parent group',exact=True).click())
def count(page,n):expect(page.locator('#render-object-count')).to_contain_text(f'· {n} selected')

def test_combine_edit_child_ungroup_undo_and_backup(atlas_page,tmp_path):
    original=[item(id='a',kind='rectangle',group='table',x=35,y=40,size=6),item(id='b',kind='rectangle',group='table',x=45,y=40,size=6),item(id='c',kind='rectangle',group='bench',x=60,y=60,size=6),item(id='d',kind='rectangle',group='bench',x=70,y=60,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'square')
    (reveal(page,'#btn-object-select-all') or page.get_by_role('button',name='Select all visible',exact=True).click())
    (reveal(page,'#btn-object-group') or page.get_by_role('button',name='Group selection',exact=True).click());count(page,4)
    grouped=read_recipe(page,tmp_path)['objects'];outer=grouped[0]['group']
    assert all(o['group']==outer for o in grouped)
    assert grouped[0]['group_path']==[outer,'table'] and grouped[2]['group_path']==[outer,'bench']
    select(page,'a');enter(page);count(page,2)
    grip(page,'rotate').press('Shift+ArrowRight')
    rotated=read_recipe(page,tmp_path,'rotated.json')['objects']
    assert [o['angle'] for o in rotated]==[15,15,0,0]
    parent(page);count(page,4)
    reveal(page,'#btn-object-ungroup');(reveal(page,'#btn-object-ungroup') or page.get_by_role('button',name='Ungroup selection',exact=True).click())
    split=read_recipe(page,tmp_path,'split.json')['objects']
    assert [o['group'] for o in split]==['table','table','bench','bench']
    assert all(o['group_path']==[] for o in split)
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo.json')['objects']==rotated
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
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
    reveal(page,'#btn-object-copy');(reveal(page,'#btn-object-copy') or page.get_by_role('button',name='Duplicate object',exact=True).click())
    copies=read_recipe(page,tmp_path)['objects'][3:];assert len(copies)==2
    assert copies[0]['group_path'][0]=='room'
    assert copies[0]['group_path'][1]==copies[1]['group_path'][1]!='table'
    enter(page);count(page,1)
    grip(page,'e').press('Shift+ArrowUp')
    changed=read_recipe(page,tmp_path,'one.json')['objects']
    assert changed[:3]==original
    assert sum(o['aspect']!=1 for o in changed[3:])==1
    (reveal(page,'#btn-object-add') or page.get_by_role('button',name='Add at centre',exact=True).click())
    added=read_recipe(page,tmp_path,'added.json')['objects'][-1]
    assert added['group_path']==copies[0]['group_path']
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert len(read_recipe(page,tmp_path,'undo.json')['objects'])==5
    parent(page);count(page,2)
    (reveal(page,'#btn-group-root') or page.get_by_role('button',name='Return to whole map',exact=True).click());count(page,5)
    # Selecting an outside object exits entered group scope.
    enter(page);select(page,'c');count(page,1)
    reveal(page,'#btn-group-enter')
    expect(page.locator('#btn-group-enter')).to_be_disabled()
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'nested-groups.png'))


def test_depth_limit_and_locked_descendants(atlas_page,tmp_path):
    path=['root']+[f'level{i}' for i in range(7)]
    original=[item(id='a',group='root',group_path=path,x=40,size=6),item(id='b',group='root',group_path=path,x=55,size=6),item(id='outside',x=80,size=6)]
    page,_=setup(atlas_page,tmp_path,original,'square')
    (reveal(page,'#btn-object-select-all') or page.get_by_role('button',name='Select all visible',exact=True).click())
    (reveal(page,'#btn-object-group') or page.get_by_role('button',name='Group selection',exact=True).click())
    assert read_recipe(page,tmp_path)['objects']==original
    select(page,'a')
    count(page,2);controls(page)
    expect(page.locator('#render-group-tree [aria-level="8"]')).to_have_count(1)
    assert page.locator('#render-group-tree').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    for level in range(8):
        expect(page.get_by_role('button',name='Edit selected group',exact=True)).to_be_enabled()
        enter(page)
        expect(page.locator('#render-group-status')).to_contain_text(f'level {level+1}')
    count(page,1);expect(page.get_by_role('button',name='Edit selected group',exact=True)).to_be_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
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
    page.locator('[data-group-id=table]').click();count(page,2)
    expect(page.locator('#render-group-status')).to_contain_text('Great hall')
    page.get_by_label('Selected group name',exact=True).fill('Banquet tables');(reveal(page,'#btn-group-name') or page.get_by_role('button',name='Rename selected group',exact=True).click())
    result=read_recipe(page,tmp_path)['objects'];assert result[0]['group_names']==['Great hall','Banquet tables']
    assert result[2]['group_names']==['Great hall']
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo-name.json')['objects']==named_items()
    reveal(page,'#btn-object-redo');page.locator('#btn-object-redo').click()
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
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
    expect(page.locator('#render-group-tree [role=treeitem]')).to_have_count(1)
    expect(page.locator('#render-group-tree [role=treeitem]')).to_contain_text('1 hidden · 1 locked')
    page.locator('[data-group-id=table]').click();count(page,2)
    assert page.locator('[data-transform-handle]').count()==0
    page.get_by_label('Selected group name',exact=True).fill('Locked tables');page.get_by_label('Selected group name',exact=True).press('Enter')
    renamed=read_recipe(page,tmp_path)['objects'];assert renamed[1]['locked'] and not renamed[1]['visible']
    assert renamed[0]['group_names'][1]=='Locked tables'
    page.get_by_label('Find artwork groups',exact=True).fill('no match')
    expect(page.locator('#render-group-list-status')).to_contain_text('No matching groups')
    page.get_by_label('Find artwork groups',exact=True).fill('')
    page.locator('[data-group-id=table]').click()
    enter(page);select(page,'a');count(page,1)
    # Additions inside a named group inherit its full name path.
    (reveal(page,'#btn-object-add') or page.get_by_role('button',name='Add at centre',exact=True).click())
    added=read_recipe(page,tmp_path,'named-add.json')['objects'][-1]
    assert added['group_names']==['Great hall','Locked tables']
    controls(page)
    page.locator('#render-group-controls').screenshot(path=str(tmp_path/'named-groups.png'))


def test_group_pagination_and_name_search(atlas_page,tmp_path):
    values=[item(id=f'o{i}',group=f'g{i}',group_names=[f'Room {i:03d}'],x=50,size=1) for i in range(105)]
    page,_=setup(atlas_page,tmp_path,values,'square');controls(page)
    expect(page.locator('#render-group-tree [role=treeitem]')).to_have_count(100)
    (reveal(page,'#btn-group-next') or page.get_by_role('button',name='Next groups',exact=True).click())
    expect(page.locator('#render-group-tree [role=treeitem]')).to_have_count(5)
    page.locator('[data-group-id=g104]').click();count(page,1)
    page.get_by_label('Selected group name',exact=True).fill('Upper tower');(reveal(page,'#btn-group-name') or page.get_by_role('button',name='Rename selected group',exact=True).click())
    page.get_by_label('Find artwork groups',exact=True).fill('Upper tower')
    expect(page.locator('#render-group-tree [role=treeitem]')).to_have_count(1)
    expect(page.locator('#render-group-tree [role=treeitem]')).to_contain_text('Upper tower')
    assert read_recipe(page,tmp_path)['objects'][104]['group_names']==['Upper tower']


def test_collapsing_search_and_reveal_keep_selection_and_saved_artwork(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path,named_items(),'square');controls(page)
    tree=page.get_by_role('tree',name='Artwork group hierarchy',exact=True)
    page.locator('[data-group-id=table]').click();count(page,2)
    before=read_recipe(page,tmp_path,'before-tree.json')
    undo=page.locator('#btn-object-undo').is_enabled()
    page.locator('[data-group-id=room] [data-group-toggle]').click()
    expect(tree.get_by_role('treeitem')).to_have_count(1);count(page,2)
    expect(page.locator('#render-group-selection-status')).to_contain_text('Show selected group')
    page.get_by_label('Find artwork groups',exact=True).fill('Dining')
    expect(tree.get_by_role('treeitem')).to_have_count(1)
    expect(page.locator('[data-group-id=table]')).to_have_attribute('aria-selected','true')
    expect(page.get_by_role('button',name='Expand all groups',exact=True)).to_be_disabled()
    page.get_by_label('Find artwork groups',exact=True).fill('')
    expect(tree.get_by_role('treeitem')).to_have_count(1)
    (reveal(page,'#btn-group-reveal') or page.get_by_role('button',name='Show selected group',exact=True).click())
    expect(tree.get_by_role('treeitem')).to_have_count(2)
    expect(page.locator('[data-group-id=table]')).to_be_focused();count(page,2)
    (reveal(page,'#btn-group-collapse') or page.get_by_role('button',name='Collapse all groups',exact=True).click())
    assert read_recipe(page,tmp_path,'collapsed.json')==before
    assert page.locator('#btn-object-undo').is_enabled()==undo
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===3")
    if not page.locator('#render-group-controls').is_visible():open_object_panel(page)
    controls(page)
    expect(page.get_by_role('treeitem')).to_have_count(2)
    assert read_recipe(page,tmp_path,'tree-reload.json')['objects']==before['objects']


def test_tree_keyboard_focus_is_separate_from_selection(atlas_page,tmp_path):
    values=named_items();values[1]['locked']=True;values[1]['visible']=False
    page,_=setup(atlas_page,tmp_path,values,'portrait');controls(page)
    root=page.locator('[data-group-id=room]');child=page.locator('[data-group-id=table]')
    root.click();count(page,3)
    root.press('ArrowLeft');expect(root).to_have_attribute('aria-expanded','false');count(page,3)
    root.press('ArrowRight');expect(root).to_have_attribute('aria-expanded','true')
    root.press('ArrowRight');expect(child).to_be_focused();count(page,3)
    expect(child).to_have_attribute('aria-selected','false')
    child.press('Enter');expect(child).to_have_attribute('aria-selected','true');count(page,2)
    assert page.locator('[data-transform-handle]').count()==0
    child.press('ArrowLeft');expect(root).to_be_focused();count(page,2)
    root.press('End');expect(child).to_be_focused()
    child.press('Home');expect(root).to_be_focused()
    root.press('ArrowDown');expect(child).to_be_focused()
    child.press('ArrowUp');expect(root).to_be_focused()
    root.press('Space');count(page,3)
    expect(page.locator('#render-group-selection-status')).to_contain_text('1 hidden · 1 locked')
    assert page.locator('#render-group-tree').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert page.locator('#render-group-tree [tabindex="0"]').count()==1
    assert read_recipe(page,tmp_path)['objects']==values
    page.locator('#render-group-controls').screenshot(path=str(tmp_path/'collapsible-groups.png'))


def test_tree_cross_page_parent_and_reveal(atlas_page,tmp_path):
    values=[item(id=f'o{i}',group=f'g{i}',group_names=[f'Room {i:03d}'],size=1) for i in range(99)]
    values+=named_items()
    page,_=setup(atlas_page,tmp_path,values,'square');controls(page)
    root=page.locator('[data-group-id=room]')
    root.click();root.press('ArrowRight')
    child=page.locator('[data-group-id=table]');expect(child).to_be_focused()
    expect(page.locator('#render-group-list-status')).to_contain_text('101–101')
    child.press('Enter');count(page,2)
    child.press('ArrowLeft');expect(root).to_be_focused()
    expect(page.locator('#render-group-list-status')).to_contain_text('1–100')
    (reveal(page,'#btn-group-collapse') or page.get_by_role('button',name='Collapse all groups',exact=True).click());count(page,2)
    (reveal(page,'#btn-group-reveal') or page.get_by_role('button',name='Show selected group',exact=True).click())
    expect(child).to_be_focused();count(page,2)
    (reveal(page,'#btn-group-prev') or page.get_by_role('button',name='Previous groups',exact=True).click())
    page.get_by_label('Find artwork groups',exact=True).fill('nothing matches')
    expect(page.get_by_role('tree',name='Artwork group hierarchy')).to_have_attribute('tabindex','0')
    (reveal(page,'#btn-group-reveal') or page.get_by_role('button',name='Show selected group',exact=True).click());expect(child).to_be_focused()


def test_hide_and_lock_a_whole_group_keep_members_own_flags(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path,named_items(),'square');controls(page)
    page.locator('[data-group-id=table]').click();count(page,2)
    stage=page.locator('#render-object-canvas')
    drawn=lambda:stage.evaluate("el=>[...el.querySelectorAll('[data-object-id]')].map(n=>n.dataset.objectId).sort()")
    before=drawn()
    reveal(page,'#render-group-hidden');page.get_by_label('Hide this group',exact=True).check()
    expect(page.locator('#render-group-name-status')).to_contain_text('hidden as a whole')
    page.wait_for_function("()=>!document.querySelector('#render-object-canvas [data-object-id=a]')")
    assert 'c' in drawn() and 'a' not in drawn() and 'b' not in drawn()
    saved=read_recipe(page,tmp_path)
    assert saved['object_groups']=={'table':{'visible':False,'locked':False}}
    assert [o['visible'] for o in saved['objects']]==[True,True,True]
    expect(page.locator('[data-group-id=table] .group-row-detail')).to_contain_text('2 hidden')
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    page.wait_for_function("()=>!!document.querySelector('#render-object-canvas [data-object-id=a]')")
    assert drawn()==before
    # Locking the outer group locks everything in it, inner groups included.
    controls(page);page.locator('[data-group-id=room]').click();count(page,3)
    reveal(page,'#render-group-locked');page.get_by_label('Lock this group',exact=True).check()
    expect(page.locator('[data-group-id=table] .group-row-detail')).to_contain_text('2 locked')
    locked=read_recipe(page,tmp_path,'locked.json')
    assert locked['object_groups']=={'room':{'visible':True,'locked':True}}
    assert all(not o['locked'] for o in locked['objects'])


def test_a_group_can_be_drawn_translucent_and_blended_as_one_picture(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path,named_items(),'square');controls(page)
    page.locator('[data-group-id=table]').click();count(page,2)
    stage=page.locator('#render-object-canvas')
    reveal(page,'#render-group-opacity')
    page.get_by_label('Group opacity (%)',exact=True).fill('40')
    page.get_by_label('Group opacity (%)',exact=True).dispatch_event('change')
    expect(page.locator('#render-group-name-status')).to_contain_text('40% opacity')
    page.get_by_label('Group blend',exact=True).select_option('multiply')
    expect(page.locator('#render-group-name-status')).to_contain_text('blended by multiply')
    group=stage.locator('[data-composite-group=table]')
    expect(group).to_have_attribute('opacity','0.4')
    assert 'mix-blend-mode:multiply' in group.get_attribute('style')
    assert sorted(group.evaluate("g=>[...g.querySelectorAll('[data-object-id]')].map(n=>n.dataset.objectId)"))==['a','b']
    saved=read_recipe(page,tmp_path,'look.json')
    assert saved['object_groups']=={'table':{'visible':True,'locked':False,'opacity':0.4,'blend':'multiply'}}
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    expect(group).to_have_attribute('style','isolation:isolate')
