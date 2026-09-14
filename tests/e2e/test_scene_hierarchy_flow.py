"""Scene tree navigation uses saved documents and independent scene backups."""
import pytest
from playwright.sync_api import expect
from test_art_capacity_flow import open_scene
from test_standalone_scene_flow import navigating, open_scene_sections

from conftest import reveal
pytestmark=pytest.mark.e2e


def child(page,name):
    if not page.locator('#scene-child-options').evaluate('el=>el.open'):
        page.get_by_text('Create a child scene',exact=True).click()
    page.locator('#scene-child-name').fill(name)
    (reveal(page,'#scene-child-submit') or page.get_by_role('button',name='Create child scene',exact=True).click())
    page.locator('#scene-title').get_by_text(name,exact=True).wait_for()
    page.locator('#scene-parent-status').get_by_text('Inside',exact=False).wait_for()


def test_nested_navigation_preserves_artwork_and_reparenting(atlas_page,tmp_path):
    page=open_scene(atlas_page)
    page.locator('#btn-object-add').click()
    child(page,'Tavern')
    assert page.locator('#render-object-list option').count()==0
    child(page,'Guest room')
    reveal(page,'#scene-ancestors')
    assert page.locator('#scene-ancestors button').count()==2
    page.get_by_role('button',name='Open scene My scene',exact=True).click()
    page.locator('#scene-title').get_by_text('My scene',exact=True).wait_for()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===1")
    page.get_by_role('button',name='Open scene Tavern',exact=True).click()
    page.locator('#scene-children').get_by_text('Guest room',exact=True).wait_for()
    page.get_by_role('button',name='Open scene Guest room',exact=True).click()
    page.locator('#scene-parent-status').get_by_text('Inside Tavern',exact=True).wait_for()
    if not page.locator('#scene-parent-options').evaluate('el=>el.open'):
        page.get_by_text('Change parent scene',exact=True).click()
    page.locator('#scene-parent').select_option(label='My scene')
    (reveal(page,'#scene-parent-save') or page.get_by_role('button',name='Save parent',exact=True).click())
    page.locator('#scene-parent-status').get_by_text('Inside My scene',exact=True).wait_for()
    assert page.locator('#scene-ancestors button').count()==1
    page.locator('#scene-back').click()
    expect(page.locator('#scene-list article')).to_have_count(3)
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open Guest room',exact=True).click()
    open_scene_sections(page)
    page.locator('#scene-parent-status').get_by_text('Inside My scene',exact=True).wait_for()
    assert page.locator('#scene-navigation').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('#scene-navigation').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'scene-hierarchy.png'))


def test_parent_trash_restore_and_single_scene_import(atlas_page,tmp_path):
    page=open_scene(atlas_page);child(page,'Child')
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'child.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click()
    parent=page.locator('#scene-list article').filter(has=page.get_by_role('button',name='Open My scene',exact=True))
    parent.get_by_role('button',name='Move to trash',exact=True).click()
    page.locator('#scene-confirm').get_by_role('button',name='Move to trash',exact=True).click()
    page.get_by_role('button',name='Open Child',exact=True).click()
    open_scene_sections(page)
    page.locator('#scene-parent-status').get_by_text('unavailable',exact=False).wait_for()
    assert page.locator('#scene-ancestors button').count()==0
    page.locator('#scene-back').click()
    page.get_by_text('Scene trash',exact=True).click()
    page.get_by_role('button',name='Restore My scene',exact=True).click()
    page.get_by_role('button',name='Open Child',exact=True).click()
    open_scene_sections(page)
    page.locator('#scene-parent-status').get_by_text('Inside My scene',exact=True).wait_for()
    page.locator('#scene-back').click()
    page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('Child (Imported)',exact=True).wait_for()
    page.locator('#scene-parent-status').get_by_text('Imported scene:',exact=False).wait_for()
    assert page.locator('#scene-parent-source').inner_text()=='Original parent: My scene'
    assert page.locator('#scene-ancestors button').count()==0
    if not page.locator('#scene-parent-options').evaluate('el=>el.open'):
        page.get_by_text('Change parent scene',exact=True).click()
    page.locator('#scene-parent').select_option(label='My scene')
    page.locator('#scene-parent-save').click()
    page.locator('#scene-parent-status').get_by_text('Inside My scene',exact=True).wait_for()


def test_parent_stale_write_requires_refresh(atlas_page):
    page=open_scene(atlas_page);child(page,'Child')
    token=page.locator('meta[name="atlas-session-token"]').get_attribute('content')
    all_scenes=page.request.get(atlas_page.server.url+'/api/scenes').json()['scenes']
    identifier=next(row['id'] for row in all_scenes if row['name']=='Child')
    response=page.request.post(atlas_page.server.url+f'/api/scenes/{identifier}/hierarchy',
        headers={'X-Atlas-Session':token},data={'revision':0,'parent_id':''})
    assert response.ok
    if not page.locator('#scene-parent-options').evaluate('el=>el.open'):
        page.get_by_text('Change parent scene',exact=True).click()
    page.locator('#scene-parent').select_option('')
    page.locator('#scene-parent-save').click()
    page.locator('#scene-parent-status').get_by_text('changed in another window',exact=False).wait_for()
    atlas_page.failures.console_errors.remove('Failed to load resource: the server responded with a status of 409 (Conflict)')
    page.locator('#scene-parent-refresh').click()
    page.locator('#scene-parent-status').get_by_text('Top-level scene',exact=True).wait_for()
    assert page.locator('#scene-parent').input_value()==''
