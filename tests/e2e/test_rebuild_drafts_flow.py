"""Completed draft review uses actual storage and publication; heavy launch is intercepted."""
import uuid
import json
import shutil
import numpy as np
import pytest
from world import rebuild_drafts as drafts
from world.manifest import load_manifest
from test_sculpt_protection_flow import open_sculpt, place
from test_sculpt_review_flow import authored_bytes

pytestmark=pytest.mark.e2e


def install_ready(atlas_page,identifier=None):
    identifier=identifier or uuid.uuid4().hex
    source=atlas_page.server.world_dir
    shutil.rmtree(source.parent/'.rebuild-drafts',ignore_errors=True)
    revision=load_manifest(str(source))['active_revision']
    folder,state,_=drafts.reserve(source,dict(active_revision=revision,override_strategy='append',overrides={}),identifier)
    target=folder/'world';shutil.copytree(source,target)
    with np.load(target/'world_data.npz') as data: fields={key:data[key] for key in data.files}
    fields['elevation']=fields['elevation']+20
    np.savez_compressed(target/'world_data.npz',**fields)
    state.update(status='ready',report=drafts.compare(source,target))
    drafts._write(folder,state)
    return state


def open_panel(page):
    page.locator('#rebuild-drafts-panel > summary').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()


def test_compare_and_accept_copy_keeps_source_and_pending_edits(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);place(page)
    state=install_ready(atlas_page)
    before=authored_bytes(atlas_page.server.world_dir)
    open_panel(page)
    page.locator('.rebuild-draft-card > summary').click()
    assert 'Elevation' in page.locator('.rebuild-draft-card table').inner_text()
    page.get_by_text('Compare map thumbnails',exact=True).click()
    assert page.locator('.rebuild-draft-images img').count()==len(state['report']['images'])*2
    assert len(state['report']['images'])>=2
    page.screenshot(path=str(tmp_path/'rebuild-draft-review.png'))
    assert page.locator('#rebuild-drafts-panel').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    assert (atlas_page.server.world_dir.parent/state['target_id']/'world_data.npz').exists()
    assert authored_bytes(atlas_page.server.world_dir)==before
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')==1


def test_stale_and_discard_recovery(atlas_page):
    page=open_sculpt(atlas_page);state=install_ready(atlas_page)
    source=atlas_page.server.world_dir
    (source/'authored-note.txt').write_text('New source edit')
    before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_disabled()
    assert 'source changed' in page.locator('.rebuild-draft-card > summary').inner_text()
    page.get_by_role('button',name='Discard draft',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Discard draft',exact=True).click()
    page.get_by_text('No comparison drafts yet.',exact=False).wait_for()
    assert not (source.parent/'.rebuild-drafts'/state['id']/'world').exists()
    assert authored_bytes(source)==before


def test_confirmed_start_keeps_exact_pending_batch_and_cancel_starts_nothing(atlas_page):
    page=open_sculpt(atlas_page);place(page)
    shutil.rmtree(atlas_page.server.world_dir.parent/'.rebuild-drafts',ignore_errors=True)
    sent=[]
    def route(request):
        body=request.request.post_data_json
        if body.get('action')=='start':
            sent.append(body);request.fulfill(status=200,json={'status':'started','draft_id':body['id']})
        else:request.continue_()
    page.route('**/rebuild-drafts',route)
    open_panel(page)
    page.locator('#btn-build-draft').click()
    page.locator('#text-input-modal .modal-foot').get_by_role('button',name='Cancel',exact=True).click()
    assert not sent
    expected=page.evaluate('window.mapEditor.rebuildSubmission()')
    page.locator('#btn-build-draft').click()
    page.locator('#text-input-modal').get_by_role('button',name='Build comparison draft',exact=True).click()
    page.wait_for_function("document.querySelector('#rebuild-draft-status').textContent.includes('Draft started')")
    assert len(sent)==1 and sent[0]['overrides']==expected['overrides']
    assert sent[0]['active_revision']==expected['active_revision']
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')==1


def test_saved_review_survives_reload_and_failed_refresh_can_retry(atlas_page):
    page=open_sculpt(atlas_page);install_ready(atlas_page)
    open_panel(page)
    atlas_page.reload();atlas_page.open_fixture_world()
    if not page.locator('#editor-toolbar').evaluate('el=>el.open'):
        page.locator('#btn-open-sculptor').click()
    if not page.locator('#rebuild-drafts-panel').evaluate('el=>el.open'):
        page.locator('#rebuild-drafts-panel > summary').click()
    page.locator('.rebuild-draft-card > summary').wait_for()
    page.locator('.rebuild-draft-card > summary').click()
    page.get_by_role('button',name='Save rebuilt copy',exact=True).focus()
    with page.expect_response(lambda response:response.url.endswith('/rebuild-drafts')):
        page.locator('#rebuild-drafts-panel').dispatch_event('toggle')
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).evaluate('el=>el===document.activeElement')
    page.route('**/rebuild-drafts',lambda route:route.fulfill(status=200,body='invalid response'))
    page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Could not refresh drafts',exact=False).wait_for()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_visible()
    page.unroute('**/rebuild-drafts');page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_visible()


def test_spatial_map_selection_download_and_refresh_preserve_review(atlas_page,tmp_path):
    import base64
    from PIL import Image
    page=open_sculpt(atlas_page);state=install_ready(atlas_page)
    before=authored_bytes(atlas_page.server.world_dir)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    page.get_by_text('Where did things change?',exact=True).click()
    section=page.locator('.rebuild-change-maps')
    selector=section.get_by_label('Map changes in',exact=True)
    assert selector.locator('option').count()==len(state['report']['change_maps'])
    selector.select_option('land')
    section.get_by_role('status').get_by_text('Land / sea:',exact=False).wait_for()
    assert 'Became land' in section.locator('ul').inner_text()
    assert 'not surface area' in section.inner_text()
    selector.focus();selector.press('e');selector.press('Tab')
    section.get_by_role('status').get_by_text('Elevation:',exact=False).wait_for()
    selector.focus()
    with page.expect_response(lambda response:response.url.endswith('/rebuild-drafts')):
        page.locator('#rebuild-drafts-panel').dispatch_event('toggle')
    assert selector.evaluate('el=>el===document.activeElement && el.value==="elevation"')
    link=section.get_by_role('link',name='Download change map PNG',exact=True)
    with page.expect_download() as downloaded: link.click()
    output=tmp_path/downloaded.value.suggested_filename;downloaded.value.save_as(output)
    expected=state['report']['change_maps'][0]['png'].split(',')[1]
    assert output.read_bytes()==base64.b64decode(expected)
    with Image.open(output) as image: assert image.width>=640 and image.height>270
    assert section.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'rebuild-spatial-map.png'))
    assert authored_bytes(atlas_page.server.world_dir)==before


def test_older_saved_report_has_clear_spatial_map_fallback(atlas_page):
    page=open_sculpt(atlas_page);state=install_ready(atlas_page)
    state['report'].pop('change_maps')
    drafts._write(drafts._folder(atlas_page.server.world_dir,state['id']),state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    page.get_by_text('Where did things change?',exact=True).click()
    assert 'Spatial maps are unavailable for this saved comparison.' in page.locator('.rebuild-change-maps').inner_text()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()
    assert page.get_by_role('link',name='Download change map PNG',exact=True).count()==0
