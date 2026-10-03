"""Cross-batch navigation, stale reviews and recovery at three viewport sizes."""

from compendium_helpers import open_compendium_section
import base64
import pytest
from playwright.sync_api import expect
from test_lore_relationships_flow import prepare
from test_typed_lore_import_flow import download
pytestmark=pytest.mark.e2e


def call(atlas_page,**body):
    page=atlas_page.page
    url=atlas_page.server.url.rstrip('/')+'/api/worlds/'+atlas_page.server.world_dir.name+'/lore-import'
    response=page.request.post(url,headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},data=body)
    assert response.ok, response.text()
    return response.json()


def prepare_cross(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path)
    files=[dict(name='destinations.csv',data=base64.b64encode(b'title,aliases\nWatch,Guard\nPort,Harbor\nPort,Harbor').decode())]
    conversion={str(i):dict(type='faction' if i==1 else 'place',coordinates=False) for i in range(1,4)}
    proposal=call(atlas_page,action='preview',files=files,conversion=conversion)
    target=call(atlas_page,action='commit',files=files,conversion=conversion,token=proposal['token'],selected=list(conversion))
    page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Relationship targets refreshed')
    page.get_by_label('Target import batch',exact=True).select_option(target['report']['id'])
    return page,target


def preview_cross(page):
    page.get_by_label('Relationship type',exact=True).select_option('member_of')
    page.get_by_label('Relationship target',exact=True).select_option('1')
    page.get_by_role('button',name='Review relationship',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Relationship review ready')
    expect(page.locator('[data-relationship-review]')).to_contain_text('destinations.csv')


def test_cross_batch_search_review_export_navigation_history_reload(atlas_page,tmp_path):
    page,target=prepare_cross(atlas_page,tmp_path)
    page.get_by_label('Relationship type',exact=True).select_option('located_in')
    page.get_by_label('Find relationship target',exact=True).fill('Harbor')
    expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(3)
    page.get_by_label('Find relationship target',exact=True).fill('')
    preview_cross(page)
    page.get_by_label('Target import batch',exact=True).select_option(index=0)
    expect(page.get_by_role('button',name='Save reviewed relationship',exact=True)).to_have_count(0)
    page.get_by_label('Target import batch',exact=True).select_option(target['report']['id']);preview_cross(page)
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    exported=download(page,'Export typed lore records (JSON)',tmp_path/'cross.json')
    assert len(exported['records'])==5 and exported['relationships'][0]['target']==target['entities'][0]['id']
    assert exported['relationship_targets'][0]['status']=='active'
    page.get_by_role('button',name='Open related record 1: Watch',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('incoming link is owned by its source batch')
    expect(page.get_by_role('button',name='Remove relationship 1 → 1 (Member of)',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Open related record 1: Mira',exact=True).click()
    page.get_by_role('button',name='Undo relationship change',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert download(page,'Export typed lore records (JSON)',tmp_path/'undo.json')['relationships']==[]
    page.get_by_role('button',name='Redo relationship change',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert page.locator('.lore-relationships').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    atlas_page.reload();atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier');open_compendium_section(page, 'lore_import');page.get_by_role('button',name='Open relations.csv',exact=True).click()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'reload.json')['relationships']==exported['relationships']


def test_trashed_target_readonly_restore_and_missing_identity(atlas_page,tmp_path):
    page,target=prepare_cross(atlas_page,tmp_path);preview_cross(page)
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    call(atlas_page,action='trash',id=target['report']['id'],revision=target['revision'])
    page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Watch: trashed')
    assert download(page,'Export typed lore records (JSON)',tmp_path/'trash.json')['relationship_targets'][0]['status']=='trashed'
    page.get_by_role('button',name='Open related record 1: Watch',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Restore this batch')
    expect(page.get_by_role('button',name='Review relationship',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Open related record 1: Mira',exact=True).click()
    call(atlas_page,action='restore',id=target['report']['id'],revision=target['revision'])
    page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).not_to_contain_text('Watch: trashed')
    # Simulate an incomplete externally restored backup, without changing saved links.
    folder=atlas_page.server.world_dir/'codex'/'Imported lore'/target['report']['id'];offline=tmp_path/'offline-batch';folder.rename(offline)
    try:
        page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
        expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Watch: missing')
        expect(page.get_by_role('button',name='Open related record 1: Watch',exact=True)).to_be_disabled()
        page.get_by_role('button',name='Remove relationship 1 → 1 (Member of)',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
        page.get_by_role('button',name='Undo relationship change',exact=True).click()
        expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Watch: missing')
    finally:offline.rename(folder)
    page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
    expect(page.get_by_role('button',name='Open related record 1: Watch',exact=True)).to_be_enabled()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'restored.json')['relationship_targets'][0]['status']=='active'


def test_target_changes_after_review_need_new_review(atlas_page,tmp_path):
    page,target=prepare_cross(atlas_page,tmp_path);preview_cross(page)
    call(atlas_page,action='location',id=target['report']['id'],revision=target['revision'],page_id='2',point=dict(lat=2,lon=3))
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Target batch changed')
    expected='Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected)==1;atlas_page.failures.console_errors.remove(expected)
    page.get_by_role('button',name='Refresh relationship targets',exact=True).click()
    expect(page.get_by_role('button',name='Save reviewed relationship',exact=True)).to_have_count(0)
    page.get_by_label('Target import batch',exact=True).select_option(target['report']['id']);preview_cross(page)
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert len(download(page,'Export typed lore records (JSON)',tmp_path/'after.json')['relationships'])==1
