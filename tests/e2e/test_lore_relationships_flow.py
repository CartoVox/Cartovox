"""Exact target review and persistent relationship editing across viewport sizes."""

from compendium_helpers import open_compendium_section
import base64
import json
import pytest
from playwright.sync_api import expect
from test_lore_import_flow import open_import
from test_typed_lore_import_flow import convert,download
pytestmark=pytest.mark.e2e


def prepare(atlas_page,tmp_path):
    page=open_import(atlas_page);file=tmp_path/'relations.csv';file.write_text('title,kind,body,aliases\nMira,character,[[Port]],Captain\nWatch,faction,,Guard\nPort,place,,Harbor\nPort,place,,Harbor\nTide,event,,\n')
    page.get_by_label('Choose lore files').set_input_files(file);expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    for i,kind in enumerate(['character','faction','place','place','event'],1):convert(page,i,kind)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Mira',exact=True).click();return page


def review(page,kind,target):
    page.get_by_label('Relationship type',exact=True).select_option(kind)
    page.get_by_label('Relationship target',exact=True).select_option(target)
    page.get_by_role('button',name='Review relationship',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Relationship review ready')


def test_exact_duplicate_target_preview_incoming_remove_undo_backup(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path)
    page.get_by_label('Relationship type',exact=True).select_option('located_in')
    page.get_by_label('Find relationship target',exact=True).fill('Harbor')
    expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(3)
    page.get_by_label('Relationship target',exact=True).select_option('4')
    page.get_by_role('button',name='Review relationship',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Port (place, record 4)')
    assert download(page,'Export typed lore records (JSON)',tmp_path/'before.json')['relationships']==[]
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    data=download(page,'Export typed lore records (JSON)',tmp_path/'saved.json');assert data['relationships'][0]['target']==data['records'][3]['id']
    page.get_by_role('button',name='Open related record 4: Port',exact=True).click();expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Mira (record 1) — located in → Port (record 4)')
    page.get_by_role('button',name='Remove relationship 1 → 4 (Located in)',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert download(page,'Export typed lore records (JSON)',tmp_path/'removed.json')['relationships']==[]
    page.get_by_role('button',name='Undo relationship change',exact=True).click();expect(page.get_by_role('button',name='Remove relationship 1 → 4 (Located in)',exact=True)).to_be_visible()
    page.get_by_role('button',name='Redo relationship change',exact=True).click();expect(page.get_by_role('button',name='Remove relationship 1 → 4 (Located in)',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Undo relationship change',exact=True).click();expect(page.get_by_role('button',name='Remove relationship 1 → 4 (Located in)',exact=True)).to_be_visible()
    page.get_by_role('button',name='Move lore batch to trash',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('moved to trash')
    page.get_by_role('button',name='Open relations.csv',exact=True).click();page.get_by_role('button',name='Read Mira',exact=True).click();expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('Restore this batch')
    expect(page.get_by_role('button',name='Review relationship',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Restore lore batch',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('restored')
    atlas_page.reload();atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier');open_compendium_section(page, 'lore_import');page.get_by_role('button',name='Open relations.csv',exact=True).click()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'reloaded.json')['relationships']==data['relationships']


def test_type_constraints_mentions_cancel_and_changed_review(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path)
    page.get_by_label('Relationship type',exact=True).select_option('member_of')
    expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(2)
    review(page,'member_of','2')
    page.get_by_label('Relationship type',exact=True).select_option('participated_in')
    expect(page.get_by_role('button',name='Save reviewed relationship',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='Review relationship',exact=True)).to_be_disabled()
    review(page,'participated_in','5');page.get_by_role('button',name='Cancel relationship review',exact=True).click()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'cancel.json')['relationships']==[]
    page.get_by_label('Relationship type',exact=True).select_option('located_in')
    page.get_by_text('Find targets mentioned in source wiki links',exact=True).click();page.get_by_role('button',name='Find target Port',exact=True).click()
    expect(page.get_by_label('Relationship target',exact=True)).to_have_value('')
    expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(3)
    page.get_by_label('Relationship target',exact=True).select_option('3');page.get_by_role('button',name='Review relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationship review ready')
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert page.locator('.lore-relationships').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('.lore-relationships').screenshot(path=str(tmp_path/'relationships.png'))


def test_retry_after_saved_response_is_lost(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);review(page,'member_of','2');interrupted=[]
    def lose_reply(route):
        body=route.request.post_data_json
        if body.get('action')=='relationship' and not interrupted:
            response=route.fetch();assert response.ok;interrupted.append(True);route.fulfill(status=200,content_type='application/json',body='{')
        else:route.continue_()
    page.route('**/lore-import',lose_reply)
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.get_by_role('button',name='Save reviewed relationship',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('already saved')
    assert len(download(page,'Export typed lore records (JSON)',tmp_path/'retry.json')['relationships'])==1
    page.get_by_role('button',name='Undo relationship change',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    assert download(page,'Export typed lore records (JSON)',tmp_path/'undo.json')['relationships']==[]


def test_search_reaches_targets_beyond_first_hundred(atlas_page,tmp_path):
    page=open_import(atlas_page)
    # Fixture setup via the same reviewed API avoids 111 repetitive type selections.
    source='title\nMira\n'+'\n'.join(f'Harbor {i:03}' for i in range(110))
    files=[dict(name='many.csv',data=base64.b64encode(source.encode()).decode())]
    conversion={str(i):dict(type='character' if i==1 else 'place',coordinates=False) for i in range(1,112)}
    url=atlas_page.server.url.rstrip('/')+'/api/worlds/'+atlas_page.server.world_dir.name+'/lore-import'
    response=page.request.post(url,headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},data=dict(action='preview',files=files,conversion=conversion));assert response.ok;data=response.json()
    response=page.request.post(url,headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},data=dict(action='commit',files=files,conversion=conversion,token=data['token'],selected=list(conversion)));assert response.ok
    page.get_by_role('button',name='Refresh import history',exact=True).click();expect(page.locator('#lore-import-status')).to_have_text('Import history refreshed.')
    page.get_by_role('button',name='Open many.csv',exact=True).click();page.get_by_role('button',name='Read Mira',exact=True).click()
    expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(101)
    page.get_by_label('Find relationship target',exact=True).fill('Harbor 109');expect(page.get_by_label('Relationship target',exact=True).locator('option')).to_have_count(2)
    review(page,'located_in','111');page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    result=download(page,'Export typed lore records (JSON)',tmp_path/'many.json');assert result['relationships'][0]['target']==result['records'][-1]['id']


def test_stale_review_reports_error_and_preserves_concurrent_edit(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);review(page,'member_of','2')
    # A second client changes a pin after this browser reviewed a relationship.
    snapshot=download(page,'Export typed lore records (JSON)',tmp_path/'identity.json');identifier=snapshot['records'][0]['source']['batch_id']
    url=atlas_page.server.url.rstrip('/')+'/api/worlds/'+atlas_page.server.world_dir.name+'/lore-import'
    response=page.request.post(url,headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},data=dict(action='read',id=identifier));assert response.ok;saved=response.json()
    response=page.request.post(url,headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')},data=dict(action='location',id=identifier,revision=saved['revision'],page_id='3',point=dict(lat=12,lon=34)));assert response.ok
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click()
    expect(page.get_by_role('region',name='Typed record relationships')).to_contain_text('This batch changed. Reopen it')
    expected='Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected)==1;atlas_page.failures.console_errors.remove(expected)
    page.get_by_role('button',name='Open relations.csv',exact=True).click()
    result=download(page,'Export typed lore records (JSON)',tmp_path/'concurrent.json')
    assert result['relationships']==[] and result['records'][2]['location']==dict(lat=12,lon=34)


def test_a_relationship_keeps_its_dates_and_note_and_they_can_be_changed(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path)
    page.get_by_label('Relationship type',exact=True).select_option('member_of')
    page.get_by_label('Relationship target',exact=True).select_option('2')
    page.get_by_label('Relationship since',exact=True).fill('Year 312')
    page.get_by_label('Relationship until',exact=True).fill('the Long Winter')
    page.get_by_label('Relationship note',exact=True).fill('Sworn at the harbour.')
    page.get_by_role('button',name='Review relationship',exact=True).click()
    region=page.get_by_role('region',name='Typed record relationships')
    expect(region).to_contain_text('since Year 312, until the Long Winter. No link has been saved')
    expect(region).to_contain_text('Note: Sworn at the harbour.')
    page.get_by_role('button',name='Save reviewed relationship',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    expect(region).to_contain_text('Mira (record 1) — member of → Watch (record 2) · since Year 312, until the Long Winter')
    record=download(page,'Export typed lore records (JSON)',tmp_path/'dated.json')['relationships'][0]
    assert (record['since'],record['until'],record['note'])==('Year 312','the Long Winter','Sworn at the harbour.')
    page.get_by_role('button',name='Dates and note for 1 → 2',exact=True).click()
    page.get_by_label('Until of this relationship',exact=True).fill('')
    page.get_by_label('Since of this relationship',exact=True).fill('Year 313')
    page.get_by_role('button',name='Save dates and note',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    expect(region).to_contain_text('member of → Watch (record 2) · since Year 313')
    expect(region).not_to_contain_text('until the Long Winter')
    page.get_by_role('button',name='Undo relationship change',exact=True).click()
    expect(region).to_contain_text('since Year 312, until the Long Winter')


def test_the_records_a_page_mentions_are_related_in_one_step(atlas_page,tmp_path):
    page=open_import(atlas_page);file=tmp_path/'mentions.csv'
    file.write_text('title,kind,body\nMira,character,"Sworn to [[Watch]] at [[Harbor]], rival of [[Nobody]]."\nWatch,faction,\nHarbor,place,\n')
    page.get_by_label('Choose lore files').set_input_files(file);expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    for i,kind in enumerate(['character','faction','place'],1):convert(page,i,kind)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Mira',exact=True).click()
    page.get_by_role('button',name='Relate the records this page mentions',exact=True).click()
    region=page.get_by_role('region',name='Typed record relationships')
    expect(region).to_contain_text('Mira — related to → Watch (faction, record 2), Harbor (place, record 3)')
    expect(region).to_contain_text('Nobody (unresolved)')
    page.get_by_role('button',name='Save 2 relationships',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Relationships saved')
    records=download(page,'Export typed lore records (JSON)',tmp_path/'mentions.json')['relationships']
    assert [r['type'] for r in records]==['related_to','related_to']
    page.get_by_role('button',name='Undo relationship change',exact=True).click()
    expect(page.get_by_role('button',name='Remove relationship 1 → 2 (Related to)',exact=True)).to_have_count(0)
