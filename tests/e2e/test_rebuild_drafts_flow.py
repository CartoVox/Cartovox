"""Completed draft review uses actual storage and publication; heavy launch is intercepted."""
import uuid
import json
import shutil
import numpy as np
import pytest
from playwright.sync_api import expect
from world import rebuild_drafts as drafts
from world.manifest import load_manifest, read_json, atomic_write_json
from test_sculpt_protection_flow import open_sculpt as open_fixture_sculpt
from test_sculpt_protection_flow import place, raise_sculptor
from test_sculpt_review_flow import authored_bytes

pytestmark=pytest.mark.e2e


def open_sculpt(atlas_page):
    from world import heraldry

    # The abbreviated fixture omits the arms normally saved by a complete
    # build. Initialize them before opening can race the draft's source stamp.
    heraldry.ensure(str(atlas_page.server.world_dir))
    return open_fixture_sculpt(atlas_page)


def install_ready(atlas_page,identifier=None,overrides=None):
    identifier=identifier or uuid.uuid4().hex
    source=atlas_page.server.world_dir
    shutil.rmtree(source.parent/'.rebuild-drafts',ignore_errors=True)
    revision=load_manifest(str(source))['active_revision']
    folder,state,_=drafts.reserve(source,dict(
        active_revision=revision,override_strategy='append',
        overrides=overrides or {}),identifier)
    target=folder/'world';shutil.copytree(source,target)
    # The compact baseline a real draft keeps beside its rebuilt copy.
    (folder/'before').mkdir();shutil.copy2(source/'world_data.npz',folder/'before'/'world_data.npz')
    with np.load(target/'world_data.npz') as data: fields={key:data[key] for key in data.files}
    fields['elevation']=fields['elevation']+20
    np.savez_compressed(target/'world_data.npz',**fields)
    state.update(status='ready',report=drafts.compare(source,target))
    drafts._write(folder,state)
    return state


def open_panel(page):
    page.locator('#sculpt-open-edits').click()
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
        body=request.request.post_data_json or {}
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
    raise_sculptor(page)
    page.locator('#sculpt-open-edits').click()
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


def test_local_boundary_evidence_survives_in_comparison_draft(atlas_page,tmp_path):
    page=open_sculpt(atlas_page)
    state=install_ready(atlas_page,overrides={'elevation_nudges':[{
        'id':'edit_draft_boundary','mode':'delta','lat':5,'lon':179,
        'radius_km':650,'delta_m':900}]})
    before=authored_bytes(atlas_page.server.world_dir)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    boundary=page.locator('.rebuild-draft-card .local-regeneration-review')
    assert 'full-world rebuild required' in boundary.locator(':scope > summary').inner_text()
    boundary.locator(':scope > summary').click()
    assert 'across the date line' in boundary.inner_text()
    boundary.get_by_text('Why this edit rebuilds the whole world',exact=False).click()
    assert boundary.locator('.local-regeneration-blockers li strong').count()>0
    assert 'choose Keep' in boundary.inner_text()
    with page.expect_download() as saved:
        boundary.get_by_role('button',name='Download boundary evidence',exact=True).click()
    file=tmp_path/saved.value.suggested_filename;saved.value.save_as(file)
    evidence=json.loads(file.read_text())
    assert evidence==state['review']['local_regeneration']
    page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    assert page.locator('.rebuild-draft-card .local-regeneration-review').count()==1
    assert authored_bytes(atlas_page.server.world_dir)==before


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
    # A click on the map reads that cell in both copies.
    section.locator('figure img').click()
    readout=section.locator('.rebuild-cell-readout')
    page.wait_for_function("""() => { const text=document.querySelector('.rebuild-cell-readout')?.textContent||'';
      return text && text!=='Reading the cell…'; }""")
    assert readout.locator('table').count()==1, readout.inner_text()
    assert 'changed: Elevation' in readout.inner_text()
    row=readout.locator('tbody tr').filter(has_text='Elevation')
    assert row.locator('td').last.inner_text()=='+20 m'
    # And the same by typing a place, for a keyboard.
    section.get_by_label('Latitude',exact=True).fill('10')
    section.get_by_label('Longitude',exact=True).fill('-40')
    section.get_by_role('button',name='Read this cell',exact=True).click()
    readout.get_by_text('10.',exact=False).first.wait_for()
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


def test_continuity_search_paging_evidence_download_and_refresh(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page)
    source=atlas_page.server.world_dir
    summary=read_json(str(source/'world_summary.json'))
    summary['cradles']=[{'lat':0,'lon':i*3,'kind':'city','port':False} for i in range(45)]
    summary.setdefault('names',{}).setdefault('cities',{}).update({f'C{i+1}':f'Review place {i+1:02}' for i in range(45)})
    summary.pop('name_registry',None)
    route={'type':'Feature','properties':{'id':'road_1','name':'Review road','type':'Road','endpoints':['C1','C2'],'route_class':'spur','length_km':100},'geometry':{'type':'LineString','coordinates':[[0,0],[3,0]]}}
    (source/'world_features.geojson').write_text(json.dumps({'features':[route]}))
    (source/'world_summary.json').write_text(json.dumps(summary))
    state=install_ready(atlas_page)
    target=drafts._folder(source,state['id'])/'world'
    updated=json.loads(json.dumps(summary));updated['cradles'][1]['lat']=.1
    updated['names']['cities']['C1']='Renamed <place>'
    (target/'world_summary.json').write_text(json.dumps(updated))
    route['properties']['length_km']=120
    route['geometry']['coordinates'][-1]=[3,.1]
    (target/'world_features.geojson').write_text(json.dumps({'features':[route]}))
    state['report']=drafts.compare(source,target);drafts._write(drafts._folder(source,state['id']),state)
    before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    page.get_by_text('Which settlements and routes carried over?',exact=True).click()
    panel=page.locator('.rebuild-continuity')
    panel.get_by_label('Record type',exact=True).select_option('settlement')
    panel.locator('.continuity-result > summary').filter(has_text='Renamed <place>').wait_for()
    possible=panel.get_by_label('Show results',exact=True)
    possible.select_option('possible')
    assert panel.locator('.continuity-result').count()==1
    panel.locator('.continuity-result > summary').click()
    assert 'Site separation:' in panel.inner_text()
    assert 'Possible nearby name match' in panel.inner_text()
    possible.select_option('all')
    assert panel.locator('.continuity-result').count()==20
    panel.get_by_role('button',name='Next results',exact=True).click()
    assert '21–40 shown' in panel.get_by_role('status',name='Correspondence results').inner_text()
    search=panel.get_by_label('Find a place or route',exact=True)
    search.fill('Review place 44')
    assert panel.locator('.continuity-result').count()==1
    search.focus()
    with page.expect_response(lambda response:response.url.endswith('/rebuild-drafts')):
        page.locator('#rebuild-drafts-panel').dispatch_event('toggle')
    assert search.input_value()=='Review place 44' and search.evaluate('el=>el===document.activeElement')
    with page.expect_download() as saved: panel.get_by_role('link',name='Download correspondence JSON').click()
    file=tmp_path/saved.value.suggested_filename;saved.value.save_as(file)
    payload=json.loads(file.read_text());assert payload==drafts.public(source,state)['report']['continuity']
    assert len(payload['rows'])>40
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    search.fill('');possible.select_option('all')
    panel.get_by_label('Record type',exact=True).select_option('route')
    panel.locator('.continuity-result > summary').first.click()
    assert 'Saved endpoints:' in panel.inner_text()
    assert 'Saved route length change: +20.00 km' in panel.inner_text()
    panel.get_by_label('Record type',exact=True).select_option('settlement')
    possible.select_option('possible')
    panel.locator('.continuity-result > summary').click()
    panel.locator('.continuity-result').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'continuity-review.png'))
    assert authored_bytes(source)==before


def test_old_continuity_report_does_not_block_acceptance(atlas_page):
    page=open_sculpt(atlas_page);state=install_ready(atlas_page)
    state['report'].pop('continuity')
    drafts._write(drafts._folder(atlas_page.server.world_dir,state['id']),state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    page.get_by_text('Which settlements and routes carried over?',exact=True).click()
    assert 'Individual correspondence is unavailable' in page.locator('.rebuild-continuity').inner_text()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()


def identity_fixture(atlas_page):
    from test_rebuild_continuity import summary, route
    from world.manifest import read_json
    source=atlas_page.server.world_dir
    data=summary([('Alpha',0,0),('Beta',0,1),('Gamma',0,2)])
    (source/'world_summary.json').write_text(json.dumps(data))
    (source/'world_features.geojson').write_text(json.dumps({'features':[route()]}))
    state=install_ready(atlas_page);target=drafts._folder(source,state['id'])/'world'
    data['cradles'][1]['lat']=.1
    (target/'world_summary.json').write_text(json.dumps(data))
    state['report']=drafts.compare(source,target);drafts._write(drafts._folder(source,state['id']),state)
    return state


def identity_panel(page):
    panel=page.locator('.rebuild-continuity')
    if not panel.evaluate('el=>el.open'): panel.locator(':scope > summary').click()
    panel.get_by_label('Show results',exact=True).select_option('all')
    return panel


def identity_row(panel,name):
    panel.get_by_label('Find a place or route',exact=True).fill(name)
    row=panel.locator('.continuity-result').filter(has_text=name)
    if not row.evaluate('el=>el.open'): row.locator(':scope > summary').click()
    return row


def test_identity_confirmation_dependencies_and_accepted_copy(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page)
    source=atlas_page.server.world_dir;before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=identity_row(panel,'Road')
    assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()
    panel.get_by_label('Find a place or route',exact=True).fill('')
    panel.get_by_label('Record type',exact=True).select_option('settlement')
    row=identity_row(panel,'Gamma');row.get_by_role('button',name='Reject this match',exact=True).click()
    panel.get_by_text('0 confirmed · 1 rejected',exact=True).wait_for()
    panel.get_by_label('Find a place or route',exact=True).fill('')
    panel.get_by_role('button',name='Confirm unchanged pairs on this page (1)',exact=True).click()
    panel.get_by_text('1 confirmed · 1 rejected',exact=True).wait_for()
    row=identity_row(panel,'Gamma');row.get_by_role('button',name='Clear decision',exact=True).click()
    panel.get_by_text('1 confirmed · 0 rejected',exact=True).wait_for()
    panel.get_by_label('Find a place or route',exact=True).fill('')
    panel.get_by_role('button',name='Confirm unchanged pairs on this page (1)',exact=True).click()
    panel.get_by_text('2 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Beta');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('3 confirmed · 0 rejected',exact=True).wait_for()
    panel.get_by_label('Record type',exact=True).select_option('all')
    row=identity_row(panel,'Road');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('4 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Beta');row.get_by_role('button',name='Reject this match',exact=True).click()
    panel.get_by_text('2 confirmed · 1 rejected',exact=True).wait_for()
    row=identity_row(panel,'Road');assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()
    row=identity_row(panel,'Beta');row.get_by_role('button',name='Clear decision',exact=True).click()
    panel.get_by_text('2 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Beta');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('3 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Road');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('4 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Beta');row.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'identity-review.png'))
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    ledger=read_json(str(source.parent/state['target_id']/'entity_identities.json'))['records']
    assert len(ledger)==4 and all(row['origin']=='confirmed' for row in ledger.values())
    assert read_json(str(source.parent/state['target_id']/'identity_review.json'))['report']['review_counts']['confirm']==4
    assert authored_bytes(source)==before and not (source/'entity_identities.json').exists()
    panel=identity_panel(page)
    assert panel.get_by_role('button',name='Confirm same identity',exact=True).count()==0
    assert 'read-only' in panel.inner_text()


@pytest.mark.parametrize('uncertain',[False,True])
def test_identity_failed_or_uncertain_save_recovers_with_refresh(atlas_page,uncertain):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=identity_row(panel,'Beta')
    def intercept(route):
        if (route.request.post_data_json or {}).get('action')=='review-identity':
            if uncertain:
                route.fetch();route.fulfill(status=200,body='lost response')
            else: route.fulfill(status=500,json={'error':'Controlled save failure'})
        else: route.continue_()
    page.route('**/rebuild-drafts',intercept)
    row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('Refresh drafts',exact=False).wait_for()
    if not uncertain:
        expected='Failed to load resource: the server responded with a status of 500 (Internal Server Error)'
        assert atlas_page.failures.console_errors.count(expected)==1
        atlas_page.failures.console_errors.remove(expected)
    result=drafts.act(atlas_page.server.world_dir,state['id'],'status')['report']['continuity']
    assert result['review_counts']['confirm']==int(uncertain)
    page.unroute('**/rebuild-drafts');page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    panel=identity_panel(page);row=identity_row(panel,'Beta')
    if uncertain: assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()
    else:
        row.get_by_role('button',name='Confirm same identity',exact=True).click()
        panel.get_by_text('1 confirmed · 0 rejected',exact=True).wait_for()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    assert '1 confirmed · 0 rejected' in panel.inner_text()


def test_older_identity_report_is_readable_without_confirmation_buttons(atlas_page):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page)
    state['report']['continuity'].pop('identity_review_version')
    drafts._write(drafts._folder(atlas_page.server.world_dir,state['id']),state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    assert 'Identity decisions need a new comparison draft' in panel.inner_text()
    assert panel.get_by_role('button',name='Confirm same identity',exact=True).count()==0
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()


def manual_fixture(atlas_page):
    from test_rebuild_continuity import route
    from world.manifest import read_json
    state=identity_fixture(atlas_page);source=atlas_page.server.world_dir
    folder=drafts._folder(source,state['id']);target=folder/'world'
    data=read_json(str(target/'world_summary.json'))
    data['cradles']=[data['cradles'][1]]
    data['towns']=[{'lat':10+i,'lon':20} for i in range(35)]
    data['names']['cities']={'C1':'Beta',**{f't{i+1}':f'Harbour {i+1:02}' for i in range(35)}}
    (target/'world_summary.json').write_text(json.dumps(data))
    road=route();road['properties'].update(id='rebuilt_road',endpoints=['t1','C1'],name='Rebuilt road')
    (target/'world_features.geojson').write_text(json.dumps({'features':[road]}))
    state['report']=drafts.compare(source,target);drafts._write(folder,state)
    return state


def choose_manual(panel,original,candidate):
    panel.get_by_label('Find a place or route',exact=True).fill(original)
    key=panel.locator('.continuity-result').filter(has_text=original).filter(has=panel.page.locator('summary',has_text=' · Unmatched original')).get_attribute('data-key')
    row=panel.locator(f'.continuity-result[data-key="{key}"]')
    if not row.evaluate('el=>el.open'): row.locator(':scope > summary').click()
    picker=row.locator('.continuity-pairing')
    if not picker.evaluate('el=>el.open'): picker.locator(':scope > summary').click()
    picker.get_by_label('Find rebuilt candidates',exact=True).fill(candidate)
    picker.get_by_label('Rebuilt candidate',exact=True).select_option(index=1)
    picker.get_by_role('button',name='Use this pair for review',exact=True).click()
    row.get_by_text('Your decision: not reviewed',exact=True).wait_for()
    panel.get_by_role('status',name='Identity review status').get_by_text('Identity review saved.',exact=False).wait_for()
    return row


def test_manual_pair_search_pages_keyboard_confirmation_and_copy(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page);state=manual_fixture(atlas_page);source=atlas_page.server.world_dir
    before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=identity_row(panel,'Alpha');picker=row.locator('.continuity-pairing')
    picker.locator(':scope > summary').focus();page.keyboard.press('Enter')
    picker.get_by_role('status',name='Rebuilt candidates').get_by_text('35 candidates · 1–20 shown',exact=True).wait_for()
    assert picker.get_by_label('Rebuilt candidate',exact=True).locator('option').count()==21
    picker.get_by_role('button',name='Next candidates',exact=True).click()
    assert '21–35 shown' in picker.get_by_role('status',name='Rebuilt candidates').inner_text()
    search=picker.get_by_label('Find rebuilt candidates',exact=True);search.fill('no such town')
    assert picker.get_by_role('button',name='Use this pair for review',exact=True).is_disabled()
    search.fill('Harbour 01');search.press('Tab');page.keyboard.press('h');page.keyboard.press('Tab')
    picker.get_by_text('Harbour 01 · Town · saved ID t1',exact=True).wait_for()
    assert picker.locator('.continuity-candidate-preview').inner_text().count('Location:')==1
    assert 'proposal' in picker.get_by_role('button',name='Use this pair for review',exact=True).get_attribute('data-tip')
    picker.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'manual-pair-picker.png'))
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    picker.get_by_role('button',name='Use this pair for review',exact=True).focus();page.keyboard.press('Enter')
    row.get_by_role('button',name='Remove manual pair',exact=True).wait_for()
    assert 'Your decision: not reviewed' in row.inner_text()
    assert row.locator(':scope > summary').evaluate('el=>el===document.activeElement')
    assert panel.get_by_role('button',name='Confirm unchanged pairs on this page (0)',exact=True).is_disabled()
    row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('1 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Gamma');row.locator('.continuity-pairing > summary').click()
    row.get_by_label('Find rebuilt candidates',exact=True).fill('Harbour 01')
    assert row.get_by_role('button',name='Use this pair for review',exact=True).is_disabled()
    row=choose_manual(panel,'Road','Rebuilt road')
    assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()
    row=identity_row(panel,'Beta');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('2 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Rebuilt road');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('3 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Alpha');row.get_by_role('button',name='Remove manual pair',exact=True).click()
    panel.get_by_text('1 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Rebuilt road');assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()
    choose_manual(panel,'Alpha','Harbour 01').get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('2 confirmed · 0 rejected',exact=True).wait_for()
    row=identity_row(panel,'Rebuilt road');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_text('3 confirmed · 0 rejected',exact=True).wait_for()
    with page.expect_download() as event: panel.get_by_role('link',name='Download correspondence JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert exported['counts']['manual']==2 and exported['review_counts']['confirm']==3
    row.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'manual-pair-review.png'))
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    accepted=source.parent/state['target_id'];ledger=read_json(str(accepted/'entity_identities.json'))['records']
    assert ledger['settlement:Town:t1']['origin']=='confirmed' and ledger['route:Road:rebuilt_road']['origin']=='confirmed'
    assert authored_bytes(source)==before
    panel=identity_panel(page);panel.get_by_label('Show results',exact=True).select_option('manual')
    assert panel.locator('.continuity-result').count()==2
    assert panel.get_by_role('button',name='Remove manual pair',exact=True).count()==0


@pytest.mark.parametrize('uncertain',[False,True])
def test_manual_pair_failed_response_refresh_reload_and_remove(atlas_page,uncertain):
    page=open_sculpt(atlas_page);state=manual_fixture(atlas_page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=identity_row(panel,'Alpha');row.locator('.continuity-pairing > summary').click()
    row.get_by_label('Find rebuilt candidates',exact=True).fill('Harbour 01')
    row.get_by_label('Rebuilt candidate',exact=True).select_option(index=1)
    def intercept(route):
        if (route.request.post_data_json or {}).get('decision')=='pair':
            if uncertain: route.fetch();route.fulfill(status=200,body='lost response')
            else: route.fulfill(status=200,json={'error':'Controlled pairing failure'})
        else: route.continue_()
    page.route('**/rebuild-drafts',intercept)
    row.get_by_role('button',name='Use this pair for review',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('Refresh drafts',exact=False).wait_for()
    assert row.get_by_label('Find rebuilt candidates',exact=True).input_value()=='Harbour 01'
    assert row.get_by_label('Rebuilt candidate',exact=True).input_value()
    saved=drafts.act(atlas_page.server.world_dir,state['id'],'status')['report']['continuity']
    assert saved['counts'].get('manual',0)==int(uncertain)
    page.unroute('**/rebuild-drafts');page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    panel=identity_panel(page)
    if not uncertain: choose_manual(panel,'Alpha','Harbour 01')
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=identity_row(panel,'Alpha');row.get_by_role('button',name='Remove manual pair',exact=True).click()
    row.locator('.continuity-pairing > summary').wait_for()
    saved=drafts.act(atlas_page.server.world_dir,state['id'],'status')['report']['continuity']
    assert saved['counts'].get('manual',0)==0


def reassignment_row(panel,key):
    panel.get_by_label('Find a place or route',exact=True).fill('')
    panel.get_by_label('Show results',exact=True).select_option('all')
    row=panel.locator(f'.continuity-result[data-key="{key}"]')
    if not row.evaluate('el=>el.open'): row.locator(':scope > summary').click()
    return row


def release_row(panel,key):
    row=reassignment_row(panel,key)
    row.locator('.continuity-reassignment > summary').click()
    row.get_by_role('button',name='Release both records for pairing',exact=True).click()
    row.locator('.continuity-pairing > summary').wait_for()
    return row


def test_reassignment_swap_restore_keyboard_and_saved_copy(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page);source=atlas_page.server.world_dir
    original=authored_bytes(source)
    keys={r['before']['id']:r['review_key'] for r in state['report']['continuity']['rows']}
    origins={r['before']['id']:r['source_identity']['entity_id'] for r in state['report']['continuity']['rows']}
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=reassignment_row(panel,keys['C1'])
    assert row.locator('.continuity-reassignment').count()==0
    row.get_by_role('button',name='Reject this match',exact=True).click()
    panel.get_by_text('0 confirmed · 1 rejected',exact=True).wait_for()
    panel.get_by_label('Show results',exact=True).select_option('reject')
    row.locator('.continuity-reassignment > summary').focus();page.keyboard.press('Enter')
    assert 'two unmatched records' in row.locator('.continuity-reassignment').inner_text()
    row.locator('.continuity-reassignment').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'reassign-review.png'))
    row.get_by_role('button',name='Release both records for pairing',exact=True).focus();page.keyboard.press('Enter')
    row.locator('.continuity-pairing > summary').wait_for()
    assert panel.get_by_label('Show results',exact=True).input_value()=='all'
    assert row.locator(':scope > summary').evaluate('el=>el===document.activeElement')
    row=reassignment_row(panel,keys['C3']);row.get_by_role('button',name='Reject this match',exact=True).click()
    row.locator('.continuity-reassignment > summary').wait_for();release_row(panel,keys['C3'])
    choose_manual(panel,'Alpha','Gamma');choose_manual(panel,'Gamma','Alpha')
    row=reassignment_row(panel,keys['C1']);row.locator('.continuity-reassignment > summary').click()
    assert row.get_by_role('button',name='Restore rejected proposal',exact=True).is_disabled()
    row.get_by_role('button',name='Remove manual pair',exact=True).click()
    row.locator('.continuity-pairing > summary').wait_for()
    row.locator('.continuity-reassignment > summary').click()
    assert row.get_by_role('button',name='Restore rejected proposal',exact=True).is_disabled()
    row=reassignment_row(panel,keys['C3']);row.get_by_role('button',name='Remove manual pair',exact=True).click()
    row.locator('.continuity-pairing > summary').wait_for()
    row=reassignment_row(panel,keys['C1']);row.locator('.continuity-reassignment > summary').click()
    row.get_by_role('button',name='Restore rejected proposal',exact=True).click()
    row.get_by_text('Your decision: rejected match',exact=True).wait_for()
    release_row(panel,keys['C1']);choose_manual(panel,'Alpha','Gamma');choose_manual(panel,'Gamma','Alpha')
    for key in ['C1','C3']:
        row=reassignment_row(panel,keys[key]);row.get_by_role('button',name='Confirm same identity',exact=True).click()
        row.get_by_text('Your decision: confirmed identity',exact=True).wait_for()
    row.locator('.continuity-reassignment > summary').click();row.locator('.continuity-reassignment').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'reassigned-evidence.png'))
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event: panel.get_by_role('link',name='Download correspondence JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert len([r for r in exported['rows'] if r.get('released_proposal')])==2
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    ledger=read_json(str(source.parent/state['target_id']/'entity_identities.json'))['records']
    assert ledger['settlement:Capital:C3']['entity_id']==origins['C1']
    assert ledger['settlement:Capital:C1']['entity_id']==origins['C3']
    assert authored_bytes(source)==original
    panel=identity_panel(page);row=reassignment_row(panel,keys['C1'])
    row.locator('.continuity-reassignment > summary').click()
    assert 'read-only evidence' in row.locator('.continuity-reassignment').inner_text()
    assert row.get_by_role('button',name='Restore rejected proposal',exact=True).count()==0


@pytest.mark.parametrize('uncertain',[False,True])
def test_reassignment_failed_release_refresh_and_reload(atlas_page,uncertain):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page)
    key=next(r['review_key'] for r in state['report']['continuity']['rows'] if r['before']['id']=='C1')
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=reassignment_row(panel,key);row.get_by_role('button',name='Reject this match',exact=True).click()
    row.locator('.continuity-reassignment > summary').wait_for();row.locator('.continuity-reassignment > summary').click()
    def intercept(route):
        if (route.request.post_data_json or {}).get('decision')=='release':
            if uncertain: route.fetch();route.fulfill(status=200,body='lost response')
            else: route.fulfill(status=200,body='failed response')
        else: route.continue_()
    page.route('**/rebuild-drafts',intercept)
    row.get_by_role('button',name='Release both records for pairing',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('Refresh drafts',exact=False).wait_for()
    saved=drafts.act(atlas_page.server.world_dir,state['id'],'status')['report']['continuity']
    assert any(r.get('released_proposal') for r in saved['rows'])==uncertain
    page.unroute('**/rebuild-drafts');page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    panel=identity_panel(page)
    if not uncertain: release_row(panel,key)
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    row=reassignment_row(panel,key);row.locator('.continuity-reassignment > summary').click()
    row.get_by_role('button',name='Restore rejected proposal',exact=True).click()
    row.get_by_text('Your decision: rejected match',exact=True).wait_for()


def test_reassignment_reveals_exact_record_across_pages_with_duplicate_names(atlas_page):
    from test_rebuild_continuity import summary
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    data=summary([('Port "North"',i,0) for i in range(25)])
    (source/'world_summary.json').write_text(json.dumps(data))
    state=install_ready(atlas_page)
    key=next(r['review_key'] for r in state['report']['continuity']['rows'] if r.get('before',{}).get('id')=='C25')
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    panel.get_by_role('button',name='Next results',exact=True).click()
    row=panel.locator(f'.continuity-result[data-key="{key}"]');row.locator(':scope > summary').click()
    row.get_by_role('button',name='Reject this match',exact=True).click()
    row.locator('.continuity-reassignment > summary').wait_for()
    panel.get_by_label('Show results',exact=True).select_option('reject')
    row.locator('.continuity-reassignment > summary').click()
    row.get_by_role('button',name='Release both records for pairing',exact=True).click()
    row.locator('.continuity-pairing > summary').wait_for()
    assert panel.get_by_role('status',name='Correspondence results').inner_text().endswith('21–26 shown')
    assert row.locator(':scope > summary').evaluate('el=>el===document.activeElement')
    row.locator('.continuity-reassignment > summary').click()
    row.get_by_role('button',name='Restore rejected proposal',exact=True).click()
    row.get_by_text('Your decision: rejected match',exact=True).wait_for()
    assert panel.get_by_role('status',name='Correspondence results').inner_text().endswith('21–25 shown')
    assert row.locator(':scope > summary').evaluate('el=>el===document.activeElement')


def reference_panel(panel):
    refs=panel.locator('.rebuild-reference-impact')
    if not refs.evaluate('el=>el.open'): refs.locator(':scope > summary').click()
    return refs


def test_reference_review_paging_decisions_download_and_saved_copy(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    campaigns={'campaigns':[{'id':f'quest-{i}','name':f'Quest {i:02}',
                            'revealed_feature_ids':['C1']} for i in range(25)]}
    (source/'campaigns.json').write_text(json.dumps(campaigns))
    state=identity_fixture(atlas_page);before=(source/'campaigns.json').read_bytes()
    keys={r['before']['id']:r['review_key'] for r in state['report']['continuity']['rows']}
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    refs=panel.locator('.rebuild-reference-impact')
    assert not refs.evaluate('el=>el.open')
    refs.locator(':scope > summary').focus();page.keyboard.press('Enter')
    explanation=refs.inner_text()
    assert 'Selected campaign/regional references' in explanation
    assert 'eligible settlement names' in explanation
    refs.get_by_role('status',name='Reference results').get_by_text('25 references · 1–20 shown',exact=True).wait_for()
    refs.get_by_role('button',name='Next references',exact=True).click()
    assert refs.locator('.reference-result').count()==5
    refs.get_by_label('Find a reference',exact=True).fill('unknown reference')
    assert 'No matching references' in refs.inner_text()
    refs.get_by_label('Find a reference',exact=True).fill('Quest 24')
    refs.locator('.reference-result > summary').click()
    assert 'Confirm the intended entity' in refs.locator('.reference-result').inner_text()
    row=reassignment_row(panel,keys['C1']);row.get_by_role('button',name='Confirm same identity',exact=True).click()
    row.get_by_text('Your decision: confirmed identity',exact=True).wait_for()
    assert 'No matching references' in refs.inner_text()
    refs.get_by_label('Reference outcome',exact=True).select_option('same_id')
    assert 'Confirmed ID retained' in refs.locator('.reference-result').inner_text()
    row.get_by_role('button',name='Clear decision',exact=True).click()
    row.get_by_text('Your decision: not reviewed',exact=True).wait_for()
    assert refs.locator('.reference-result').count()==0
    for key in ['C1','C3']:
        row=reassignment_row(panel,keys[key]);row.get_by_role('button',name='Reject this match',exact=True).click()
        row.locator('.continuity-reassignment > summary').wait_for();release_row(panel,keys[key])
    row=choose_manual(panel,'Alpha','Gamma');row.get_by_role('button',name='Confirm same identity',exact=True).click()
    row.get_by_text('Your decision: confirmed identity',exact=True).wait_for()
    refs.get_by_label('Reference outcome',exact=True).select_option('retarget')
    refs.locator('.reference-result > summary').click()
    assert 'Gamma (C3)' in refs.locator('.reference-result').inner_text()
    assert 'campaigns.json#/campaigns/24/revealed_feature_ids/0' in refs.inner_text()
    refs.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'reference-review.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event: refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert exported['counts']=={'retarget':25}
    assert all(r['target_feature_id']=='C3' for r in exported['rows'])
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert (source/'campaigns.json').read_bytes()==before
    assert (target/'campaigns.json').read_bytes()==before
    assert read_json(str(target/'identity_review.json'))['report']['reference_impact']==exported
    refs=reference_panel(identity_panel(page))
    assert '25 checked references' in refs.get_by_role('status',name='Reference coverage').inner_text()


@pytest.mark.parametrize('legacy',[False,True])
def test_reference_review_missing_coverage_and_reload(atlas_page,legacy):
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    if not legacy: (source/'world_lore.json').write_text('{broken')
    state=identity_fixture(atlas_page)
    if legacy:
        state['report'].pop('references');drafts._write(drafts._folder(source,state['id']),state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page))
    notice=refs.get_by_role('status',name='Reference coverage')
    assert ('older report' if legacy else 'world_lore.json: unavailable or malformed') in notice.inner_text()
    assert refs.get_by_label('Find a reference',exact=True).is_visible()!=legacy
    assert refs.get_by_role('link',name='Download reference review JSON',exact=True).is_visible()!=legacy
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page))
    assert ('older report' if legacy else 'coverage is incomplete') in refs.get_by_role('status',name='Reference coverage').inner_text()


def reference_application_fixture(atlas_page,swap=False):
    source=atlas_page.server.world_dir
    (source/'campaigns.json').write_text(json.dumps({'campaigns':[{'id':'quest','name':'Quest',
        'revealed_feature_ids':['C1','C3'] if swap else ['C1']}]}))
    (source/'regional_projects.json').write_text(json.dumps({'projects':[{'id':'region','title':'Regional map','inherited_feature_ids':['C1']}]}))
    state=identity_fixture(atlas_page)
    from test_rebuild_reassignment import reassign
    from test_rebuild_identity import decide
    from test_rebuild_manual_pairs import pair,target_key
    for key in ['C1','C3']: decide(source,state,key,'reject');reassign(source,state,key)
    gamma=target_key(source,state,'Gamma');alpha=target_key(source,state,'Alpha')
    pair(source,state,'C1',gamma)
    if swap: pair(source,state,'C3',alpha)
    decide(source,state,'C1')
    if swap: decide(source,state,'C3')
    return state


def application_row(refs,location):
    row=refs.locator(f'.reference-result[data-location="{location}"]')
    if not row.evaluate('el=>el.open'): row.locator(':scope > summary').click()
    return row


def include_reference(refs,location):
    row=application_row(refs,location)
    row.get_by_role('button',name='Include change when saving copy',exact=True).click()
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    refs.get_by_role('status',name='Reference selection status').get_by_text('Reference selection saved.',exact=False).wait_for()
    return row


def test_reference_application_collision_clear_keyboard_and_saved_copy(atlas_page,tmp_path):
    from world.manifest import read_json
    page=open_sculpt(atlas_page);state=reference_application_fixture(atlas_page,True);source=atlas_page.server.world_dir
    originals={name:(source/name).read_bytes() for name in ['campaigns.json','regional_projects.json']}
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);refs=reference_panel(panel)
    campaign='campaigns.json#/campaigns/0/revealed_feature_ids/'
    region='regional_projects.json#/projects/0/inherited_feature_ids/0'
    row=application_row(refs,campaign+'0');row.get_by_role('button',name='Include change when saving copy',exact=True).focus();page.keyboard.press('Enter')
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    assert 'duplicate destinations' in refs.get_by_role('status',name='Reference selections').inner_text()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_disabled()
    row.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'reference-collision.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    include_reference(refs,campaign+'1');include_reference(refs,region)
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()
    assert '3 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    identity_row(panel,'Beta').get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('3 reference selections cleared',exact=False).wait_for()
    assert '0 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    for location in [campaign+'0',campaign+'1',region]: include_reference(refs,location)
    refs.get_by_label('Reference outcome',exact=True).select_option('selected')
    assert refs.locator('.reference-result').count()==3
    with page.expect_download() as event: refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert exported['selection_count']==3 and exported['applied_count']==0
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    assert '3 selected campaign/regional reference changes will be applied' in page.locator('#text-input-modal').inner_text()
    page.locator('#text-input-modal .modal-foot').get_by_role('button',name='Cancel',exact=True).click()
    assert all((drafts._folder(source,state['id'])/'world'/name).read_bytes()==raw for name,raw in originals.items())
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert read_json(str(target/'campaigns.json'))['campaigns'][0]['revealed_feature_ids']==['C3','C1']
    assert read_json(str(target/'regional_projects.json'))['projects'][0]['inherited_feature_ids']==['C3']
    assert all((source/name).read_bytes()==raw for name,raw in originals.items())
    refs=reference_panel(identity_panel(page));refs.get_by_label('Reference outcome',exact=True).select_option('applied')
    assert refs.locator('.reference-result').count()==3
    assert '3 reference changes applied' in refs.get_by_role('status',name='Reference selections').inner_text()
    assert refs.get_by_role('button',name='Remove selected change',exact=True).count()==0
    refs.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'references-applied.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')


@pytest.mark.parametrize('uncertain',[False,True])
def test_reference_application_failed_selection_refresh_reload(atlas_page,uncertain):
    page=open_sculpt(atlas_page);state=reference_application_fixture(atlas_page)
    source=atlas_page.server.world_dir;location='campaigns.json#/campaigns/0/revealed_feature_ids/0'
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    def intercept(route):
        if (route.request.post_data_json or {}).get('action')=='review-reference':
            if uncertain: route.fetch();route.fulfill(status=200,body='lost response')
            else: route.fulfill(status=409,json={'error':'Controlled reference selection failure'})
        else: route.continue_()
    page.route('**/rebuild-drafts',intercept)
    application_row(refs,location).get_by_role('button',name='Include change when saving copy',exact=True).click()
    refs.get_by_role('status',name='Reference selection status').get_by_text('Refresh drafts',exact=False).wait_for()
    if not uncertain:
        expected='Failed to load resource: the server responded with a status of 409 (Conflict)'
        assert atlas_page.failures.console_errors.count(expected)==1
        atlas_page.failures.console_errors.remove(expected)
    assert drafts.act(source,state['id'],'status')['report']['continuity']['reference_impact']['selection_count']==int(uncertain)
    page.unroute('**/rebuild-drafts')
    held=[]
    page.route('**/rebuild-drafts', lambda route: held.append(route))
    page.locator('#btn-refresh-drafts').click()
    page.locator('#rebuild-draft-status').get_by_text('Updating draft…', exact=True).wait_for()
    assert len(held) == 1
    held[0].continue_()
    page.unroute('**/rebuild-drafts')
    page.locator('#rebuild-draft-status').get_by_text('Drafts refreshed.',exact=False).wait_for()
    assert refs.evaluate('el => el.open && el.closest(".rebuild-continuity").open')
    if not uncertain: include_reference(refs,location)
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    assert '1 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    refs.get_by_label('Reference outcome',exact=True).select_option('selected')
    application_row(refs,location).get_by_role('button',name='Remove selected change',exact=True).click()
    refs.get_by_role('status',name='Reference selections').get_by_text('0 selected',exact=False).wait_for()
    assert refs.locator('.reference-result').count()==0


def test_reference_application_older_inventory_is_read_only(atlas_page):
    page=open_sculpt(atlas_page);state=reference_application_fixture(atlas_page);source=atlas_page.server.world_dir
    folder=drafts._folder(source,state['id']);state=drafts._read(folder);state['report']['references'].pop('targets');drafts._write(folder,state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    assert 'Build a new comparison draft to enable checked' in refs.inner_text()
    assert refs.get_by_role('button',name='Include change when saving copy',exact=True).count()==0
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()


def name_review_fixture(atlas_page,swap=False):
    from world.rebuild_name_review import capture
    source=atlas_page.server.world_dir
    (source/'name_choices.json').write_text(json.dumps({'entities':{'cities:C1':{'selected':'Alpha','locked':True}}}))
    (source/'lore_overrides.json').write_text(json.dumps({'renames':{'cities':{'C1':'Alpha'}}}))
    if swap:
        atomic_write_json(str(source/'name_choices.json'), {'entities':{'cities:C1':{'selected':'Alpha','locked':True}, 'cities:C3':{'selected':'Gamma','locked':False}}})
        atomic_write_json(str(source/'lore_overrides.json'), {'renames':{'cities':{'C1':'Alpha','C3':'Gamma'}}})
    state=reference_application_fixture(atlas_page,swap)
    folder=drafts._folder(source,state['id'])
    (folder/'world'/'name_registry.json').write_text(json.dumps({'records':[{'type':'cities','feature_id':'C1','generated':'Copper'}]}))
    state=drafts._read(folder);state['report']['references']['name_evidence']=capture(folder/'world');drafts._write(folder,state)
    return state


def name_row(refs):
    refs.get_by_label('Reference outcome',exact=True).select_option('author_names')
    return application_row(refs,'name_choices.json#/entities/cities:C1')


def test_name_preview_keyboard_search_download_and_saved_copy(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=name_review_fixture(atlas_page);source=atlas_page.server.world_dir
    before={name:(source/name).read_bytes() for name in ['name_choices.json','lore_overrides.json']}
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    row=name_row(refs);preview=row.locator('.name-transfer-preview')
    assert not preview.evaluate('el=>el.open')
    preview.locator(':scope > summary').focus();page.keyboard.press('Enter')
    assert 'Authored name: Alpha' in preview.inner_text()
    assert 'C3 · Gamma → Alpha' in preview.inner_text() and 'C1 · Alpha → Copper' in preview.inner_text()
    assert 'does not transfer author names' in preview.inner_text()
    assert refs.get_by_role('button',name='Include change when saving copy',exact=True).count()==0
    preview.get_by_text('Related saved name records',exact=True).click()
    assert 'lore_overrides.json#/renames/cities/C1' in preview.inner_text()
    refs.get_by_label('Find a reference',exact=True).fill('no matching author name')
    assert refs.locator('.reference-result').count()==0
    refs.get_by_label('Find a reference',exact=True).fill('Alpha');row=name_row(refs);preview=row.locator('.name-transfer-preview')
    if not preview.evaluate('el=>el.open'): preview.locator(':scope > summary').click()
    preview.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'name-transfer-preview.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event: refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    names=[r for r in exported['rows'] if r['kind']=='author_name']
    assert len(names)==2 and all(r['name_review']['generated_fallback']=='Copper' for r in names)
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert all((source/name).read_bytes()==raw and (target/name).read_bytes()==raw for name,raw in before.items())
    refs=reference_panel(identity_panel(page));row=name_row(refs);row.locator('.name-transfer-preview > summary').click()
    assert 'C3 · Gamma → Alpha' in row.inner_text()
    assert refs.get_by_role('button',name='Include change when saving copy',exact=True).count()==0


def test_name_preview_conflicts_and_identity_clear(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=name_review_fixture(atlas_page);source=atlas_page.server.world_dir
    folder=drafts._folder(source,state['id']);data=drafts._read(folder);evidence=data['report']['references']['name_evidence']
    evidence['cities']['C2']='ALPHA';evidence['choices']['C3']={'selected':'Other owner','locked':True}
    data['report']['references']['rows'][0]['author_name']='Different';drafts._write(folder,data)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);refs=reference_panel(panel)
    row=name_row(refs);preview=row.locator('.name-transfer-preview');preview.locator(':scope > summary').click()
    assert 'saved name choice and rename override disagree' in preview.inner_text()
    assert 'locked authored name' in preview.inner_text() and 'Text references would be ambiguous' in preview.inner_text()
    preview.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'name-transfer-conflicts.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    key=next(r['review_key'] for r in state['report']['continuity']['rows'] if r.get('before',{}).get('id')=='C1')
    reassignment_row(panel,key).get_by_role('button',name='Clear decision',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('Identity review saved.',exact=False).wait_for()
    assert 'Confirm the intended settlement identity' in preview.inner_text()
    assert 'C3 · Gamma → Alpha' not in preview.inner_text()


def test_name_preview_legacy_evidence_and_reload(atlas_page):
    page=open_sculpt(atlas_page);state=name_review_fixture(atlas_page);source=atlas_page.server.world_dir
    folder=drafts._folder(source,state['id']);state=drafts._read(folder);state['report']['references'].pop('name_evidence');drafts._write(folder,state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    assert 'unavailable for this older report' in row.inner_text()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    assert 'unavailable for this older report' in row.inner_text()


@pytest.mark.parametrize('valid', [True, False])
def test_name_generation_baseline_evidence(atlas_page, tmp_path, valid):
    from world.lore_override import save_generated_names, save_generated_lore
    from world.rebuild_name_review import capture
    page=open_sculpt(atlas_page);state=name_review_fixture(atlas_page)
    source=atlas_page.server.world_dir;folder=drafts._folder(source,state['id']);target=folder/'world'
    raw={'cities':{'C1':'Fresh Copper','C2':'Beta','C3':'Gamma'}}
    chosen={'cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    save_generated_names(str(target),raw)
    save_generated_lore(str(target),{'world_name':'Test'},generated_names=raw,names_used=chosen)
    if not valid: (target/'world_lore.generated.json').write_text('{}')
    state=drafts._read(folder);state['report']['references']['name_evidence']=capture(target);drafts._write(folder,state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    row=name_row(refs);preview=row.locator('.name-transfer-preview');preview.locator(':scope > summary').click()
    if valid:
        assert 'Verified generated fallback for C1: Fresh Copper' in preview.inner_text()
        assert 'Name used when generating lore for C1: Alpha' in preview.inner_text()
    else:
        assert 'Verified generated fallback' not in preview.inner_text()
        assert 'No unique generated name' in preview.inner_text()
    coverage=preview.locator('.name-transfer-coverage')
    assert not coverage.evaluate('el=>el.open')
    coverage.locator(':scope > summary').focus();page.keyboard.press('Enter')
    assert ('Verified generation baseline' if valid else 'Generation baseline is incomplete') in coverage.inner_text()
    assert ('Optional transfer' if valid else 'does not transfer author names') in preview.inner_text()
    preview.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'generation-name-baseline.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event: refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert exported['name_evidence']['generation_baseline']['status']==('verified' if valid else 'invalid')



def name_transfer_fixture(atlas_page,swap=False,keep_realms=True):
    from world.lore_override import save_generated_names, save_generated_lore
    from world.rebuild_name_review import capture
    state=name_review_fixture(atlas_page,swap);folder=drafts._folder(atlas_page.server.world_dir,state['id']);target=folder/'world'
    raw={'world':'Test','cities':{'C1':'Copper','C2':'Beta','C3':'Gamma'}}
    if swap: raw['cities']['C3']='Gold'
    chosen={'world':'Test','cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    # Keep the copy's realm records: since Delta V7 the history rebuilt with
    # the transferred names refuses a realm map whose owners have no record.
    realms=read_json(str(target/'world_lore.json')).get('realms') or [] if keep_realms else []
    lore={'world_name':'Test','realms':realms,'story_hooks':[{'title':'Road','synopsis':'Alpha trades with Gamma.'}]}
    save_generated_names(str(target),raw);save_generated_lore(str(target),lore,generated_names=raw,names_used=chosen)
    summary=read_json(str(target/'world_summary.json'));summary.update(names=chosen,lore=lore)
    atomic_write_json(str(target/'world_summary.json'),summary);atomic_write_json(str(target/'world_lore.json'),lore)
    (target/'WORLDBOOK.md').write_text('Alpha trades with Gamma.')
    state=drafts._read(folder);state['report']['references']['name_evidence']=capture(target);drafts._write(folder,state)
    return state


def test_name_transfer_selection_reload_export_acceptance(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page);source=atlas_page.server.world_dir
    original=(source/'name_choices.json').read_bytes()
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    assert 'Optional transfer' in row.inner_text()
    include=row.get_by_role('button',name='Include change when saving copy',exact=True)
    include.scroll_into_view_if_needed();page.mouse.move(0,0)
    include.hover()
    page.get_by_role('tooltip').filter(has_text='temporary world copy').wait_for()
    include.focus();page.keyboard.press('Enter')
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    assert '1 name transfer' in refs.get_by_role('status',name='Reference selections').inner_text()
    assert '2 saved records' in refs.get_by_role('status',name='Reference selections').inner_text()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    row.locator('.name-transfer-preview > summary').click();row.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'name-transfer-selected.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event: refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    downloaded=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert downloaded['name_transfer_count']==1 and downloaded['selection_count']==2
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal')
    assert 'temporary full-world copy' in modal.inner_text() and '1 settlement name transfer' in modal.inner_text()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert (source/'name_choices.json').read_bytes()==original
    assert read_json(str(target/'name_choices.json'))['entities']['cities:C3']['selected']=='Alpha'
    assert read_json(str(target/'world_lore.json'))['story_hooks'][0]['synopsis']=='Copper trades with Alpha.'
    assert (target/'WORLDBOOK.md').read_text()=='Copper trades with Alpha.'
    refs=reference_panel(identity_panel(page));row=name_row(refs)
    assert 'Transferred the coupled authored name records' in row.inner_text()
    row.locator('.name-transfer-preview > summary').click()
    assert 'Name transfer applied' in row.inner_text()
    assert not refs.get_by_role('button',name='Include change when saving copy',exact=True).count()


def test_a_background_save_that_fails_says_so_and_keeps_the_draft(atlas_page):
    # Without realm records the history rebuilt with the transferred names
    # refuses the copy's realm map, so the background save fails part-way.
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page,keep_realms=False);source=atlas_page.server.world_dir
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    row.get_by_role('button',name='Include change when saving copy',exact=True).click()
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    status=page.locator('#rebuild-draft-status')
    expect(status).to_contain_text('The rebuilt copy was not saved',timeout=90000)
    expect(status).to_contain_text('The draft is still here to retry')
    assert not (source.parent/state['target_id']/'world_config.json').exists()
    expect(page.get_by_role('button',name='Save rebuilt copy',exact=True)).to_be_visible()


def test_name_transfer_remove_coupled_records_and_identity_clear(atlas_page):
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);refs=reference_panel(panel)
    row=name_row(refs);row.get_by_role('button',name='Include change when saving copy',exact=True).click()
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    coupled=application_row(refs,'lore_overrides.json#/renames/cities/C1')
    coupled.get_by_role('button',name='Remove selected change',exact=True).click()
    row.get_by_role('button',name='Include change when saving copy',exact=True).wait_for()
    refs.get_by_role('status',name='Reference selections').get_by_text('0 selected',exact=False).wait_for()
    row.get_by_role('button',name='Include change when saving copy',exact=True).click()
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    key=next(r['review_key'] for r in state['report']['continuity']['rows'] if r.get('before',{}).get('id')=='C1')
    reassignment_row(panel,key).get_by_role('button',name='Clear decision',exact=True).click()
    refs.get_by_role('status',name='Reference selections').get_by_text('0 selected',exact=False).wait_for()


def test_name_transfer_changed_files_preserves_draft(atlas_page):
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page);source=atlas_page.server.world_dir
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.get_by_role('button',name='Include change when saving copy',exact=True).click()
    row.get_by_role('button',name='Remove selected change',exact=True).wait_for()
    target=drafts._folder(source,state['id'])/'world';path=target/'WORLDBOOK.md';path.write_text('An external edit')
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_text('The copied world changed since name comparison.',exact=False).first.wait_for()
    assert path.read_text()=='An external edit' and not (source.parent/state['target_id']).exists()
    errors=[message for message in atlas_page.failures.console_errors if '409' in message]
    assert len(errors)==1
    atlas_page.failures.console_errors.remove(errors[0])


def test_name_group_preview_keyboard_remove_reload_and_accept(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page,True);source=atlas_page.server.world_dir
    original=(source/'name_choices.json').read_bytes()
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    assert 'Alpha (locked): C1 → C3' in row.inner_text()
    assert 'Gamma: C3 → C1' in row.inner_text()
    assert 'Name the destination: C1 · Alpha → Gamma' in row.inner_text()
    assert 'Release the old saved ID' not in row.inner_text()
    include=row.get_by_role('button',name='Include 2 related name moves',exact=True)
    include.scroll_into_view_if_needed();page.mouse.move(0,0)
    include.hover();page.get_by_role('tooltip').filter(has_text='lock settings').wait_for()
    include.focus();page.keyboard.press('Enter')
    row.get_by_role('button',name='Remove related name moves',exact=True).wait_for()
    assert '4 saved records' in refs.get_by_role('status',name='Reference selections').inner_text()
    assert '2 name transfers' in refs.get_by_role('status',name='Reference selections').inner_text()
    other=application_row(refs,'lore_overrides.json#/renames/cities/C3')
    other.get_by_role('button',name='Remove related name moves',exact=True).click()
    row.get_by_role('button',name='Include 2 related name moves',exact=True).wait_for()
    assert '0 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    row.get_by_role('button',name='Include 2 related name moves',exact=True).click()
    row.get_by_role('button',name='Remove related name moves',exact=True).wait_for()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.get_by_role('button',name='Remove related name moves',exact=True).wait_for()
    row.locator('.name-transfer-preview > summary').click();row.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'name-group-selected.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event:refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    report=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert report['name_transfer_count']==2 and report['selection_count']==4
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal');assert '2 settlement name transfers' in modal.inner_text()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert (source/'name_choices.json').read_bytes()==original
    assert read_json(str(target/'world_summary.json'))['names']['cities']=={'C1':'Gamma','C2':'Beta','C3':'Alpha'}
    assert read_json(str(target/'world_lore.json'))['story_hooks'][0]['synopsis']=='Gamma trades with Alpha.'
    assert (target/'WORLDBOOK.md').read_text()=='Gamma trades with Alpha.'


def test_name_group_unconfirmed_owner_explained(atlas_page):
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page,True)
    from test_rebuild_identity import decide
    decide(atlas_page.server.world_dir,state,'C3','clear')
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click()
    assert 'confirm destination first' in row.inner_text()
    assert 'Review and confirm every related name owner' in row.inner_text()
    assert not row.get_by_role('button',name='Include 2 related name moves',exact=True).count()


def location_view(row):
    view=row.locator(':scope > .continuity-location-maps')
    view.locator(':scope > summary').click()
    view.locator('svg').first.wait_for()
    return view


def test_location_maps_keyboard_pan_zoom_download_and_saved_review(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page);source=atlas_page.server.world_dir
    before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);row=identity_row(panel,'Beta');view=location_view(row)
    plots=view.locator('figure > svg');assert plots.count()==2
    assert plots.nth(0).get_attribute('viewBox')==plots.nth(1).get_attribute('viewBox')
    initial=plots.first.get_attribute('viewBox');plots.first.focus();page.keyboard.press('+')
    zoomed=plots.first.get_attribute('viewBox');assert zoomed!=initial
    page.keyboard.press('ArrowRight');assert plots.first.get_attribute('viewBox')!=zoomed
    assert plots.first.get_attribute('viewBox')==plots.nth(1).get_attribute('viewBox')
    page.keyboard.press('Home');assert plots.first.get_attribute('viewBox')==initial
    view.get_by_role('button',name='Whole world',exact=True).click();assert plots.first.get_attribute('viewBox')=='-180 -90 360 180'
    view.get_by_role('button',name='Fit locations',exact=True).click()
    view.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'location-comparison.png'))
    assert view.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event:view.get_by_role('link',name='Download location comparison SVG',exact=True).click()
    from pathlib import Path
    text=Path(event.value.path()).read_text();assert 'data:image/png;base64,' in text and 'Original: Beta' in text and 'Rebuilt: Beta' in text
    assert 'Proximity is not identity' in text
    assert authored_bytes(source)==before
    row.get_by_role('button',name='Confirm same identity',exact=True).click()
    panel.get_by_role('status',name='Identity review status').get_by_text('Identity review saved.',exact=False).wait_for()
    assert row.locator('.continuity-location-maps').evaluate('el=>el.open')
    assert row.locator('figure > svg').first.get_attribute('viewBox')==initial
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click();page.locator('#text-input-modal').get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    row=identity_row(identity_panel(page),'Beta');view=location_view(row)
    assert view.locator('figure > svg').count()==2
    assert not row.get_by_role('button',name='Confirm same identity',exact=True).count()
    assert authored_bytes(source)==before


@pytest.mark.parametrize('legacy',[False,True])
def test_location_route_paths_and_missing_evidence(atlas_page,legacy):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page);source=atlas_page.server.world_dir
    if legacy:
        state['report']['continuity'].pop('location_maps');drafts._write(drafts._folder(source,state['id']),state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);row=identity_row(panel,'Road');view=location_view(row)
    if legacy:
        assert 'older report' in view.inner_text() and 'No endpoint shortcut is drawn' in view.inner_text()
        assert view.locator('polyline').count()==0
    else:
        assert view.locator('polyline[data-location-side="before"]').count()>0
        assert view.locator('polyline[data-location-side="after"]').count()>0
    assert row.get_by_role('button',name='Confirm same identity',exact=True).is_disabled()


def test_location_candidate_map_does_not_confirm_pair(atlas_page):
    page=open_sculpt(atlas_page);state=manual_fixture(atlas_page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);row=identity_row(panel,'Alpha');picker=row.locator('.continuity-pairing')
    original_view=location_view(row);original_box=original_view.locator('figure > svg').first.get_attribute('viewBox')
    picker.locator(':scope > summary').click();picker.get_by_label('Find rebuilt candidates',exact=True).fill('Harbour 01');picker.get_by_label('Rebuilt candidate',exact=True).select_option(index=1)
    view=picker.locator('.continuity-location-maps');view.locator(':scope > summary').click()
    assert 'Original: Alpha (C1)' in view.inner_text() and 'Rebuilt: Harbour 01 (t1)' in view.inner_text()
    assert view.locator('figure > svg').count()==2
    assert '0 confirmed' in panel.inner_text()
    picker.get_by_role('button',name='Use this pair for review',exact=True).click()
    row.get_by_text('Your decision: not reviewed',exact=True).wait_for()
    assert '0 confirmed' in panel.inner_text()
    assert row.locator(':scope > .continuity-location-maps').evaluate('el=>el.open')
    assert row.locator(':scope > .continuity-location-maps figure > svg').first.get_attribute('viewBox')!=original_box


def test_location_dateline_wrapping_drag_and_reset(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page);source=atlas_page.server.world_dir;folder=drafts._folder(source,state['id'])
    for directory,longitude in [(source,179.8),(folder/'world',-179.8)]:
        data=read_json(str(directory/'world_summary.json'));data['cradles'][0]['lon']=longitude;atomic_write_json(str(directory/'world_summary.json'),data)
    state['source_signature']=drafts.signature(source);state['report']=drafts.compare(source,folder/'world');drafts._write(folder,state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();row=identity_row(identity_panel(page),'Alpha');view=location_view(row);svg=view.locator('figure > svg').first
    box=[float(value) for value in svg.get_attribute('viewBox').split()];assert box[2]==2
    assert svg.evaluate("el=>{const v=el.viewBox.baseVal;return [...el.querySelectorAll('[data-location-side]')].filter(n=>{const b=n.getBBox();return b.x>=v.x&&b.x+b.width<=v.x+v.width;}).length}")==2
    view.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'location-dateline.png'))
    # Drag the figure where it actually is. The workbench is a scrolling
    # column, and bringing the pair of maps into view does not promise that
    # the first one is: the map-browser drag below already scrolls to its own
    # figure for the same reason.
    svg.scroll_into_view_if_needed()
    bounds=svg.bounding_box();x=bounds['x']+bounds['width']/2;y=bounds['y']+bounds['height']/2
    initial=svg.get_attribute('viewBox');page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+30,y+10,steps=4);page.mouse.up()
    assert svg.get_attribute('viewBox')!=initial
    assert svg.get_attribute('viewBox')==view.locator('figure > svg').nth(1).get_attribute('viewBox')
    view.get_by_role('button',name='Fit locations',exact=True).click();assert svg.get_attribute('viewBox')==initial
    assert 'Your decision: not reviewed' in row.inner_text()


def crowded_map_fixture(atlas_page):
    state=manual_fixture(atlas_page);source=atlas_page.server.world_dir;folder=drafts._folder(source,state['id']);target=folder/'world'
    summary=read_json(str(target/'world_summary.json'))
    for town in summary['towns']:town.update(lat=10,lon=20)
    atomic_write_json(str(target/'world_summary.json'),summary)
    state['report']=drafts.compare(source,target);drafts._write(folder,state)
    return state


def map_marker_for(browser,key):return browser.locator(f'[data-map-marker~="{key}"]')


def test_map_browser_opens_off_page_result_and_filters(atlas_page,tmp_path):
    page=open_sculpt(atlas_page);state=crowded_map_fixture(atlas_page);source=atlas_page.server.world_dir;before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page)
    browser=panel.locator(':scope > .continuity-map-browser');browser.locator(':scope > summary').click()
    key=next(row['review_key'] for row in state['report']['continuity']['rows'] if row.get('after',{}).get('name')=='Harbour 35')
    marker=map_marker_for(browser,key);marker.focus();page.keyboard.press('Enter')
    assert '36 records at this marker' in browser.get_by_role('status',name='Map selection').inner_text()
    browser.get_by_role('button',name='Next map records',exact=True).click()
    browser.get_by_role('button',name='Review Harbour 35 · t35 · Town',exact=True).click()
    row=panel.locator(f'.continuity-result[data-key="{key}"]');assert row.evaluate('el=>el.open')
    assert page.evaluate('document.activeElement.parentElement.dataset.key')==key
    assert '21–' in panel.get_by_role('status',name='Correspondence results').inner_text()
    assert authored_bytes(source)==before
    panel.get_by_label('Find a place or route',exact=True).fill('Harbour 35')
    assert '1 of 1 filtered results' in browser.get_by_role('status',name='Map result coverage').inner_text()
    browser.get_by_label('Map geography',exact=True).select_option('before')
    assert '0 of 1' in browser.get_by_role('status',name='Map result coverage').inner_text()
    assert not browser.get_by_role('button',name='Next map records',exact=True).is_visible()
    assert browser.locator('[data-map-marker]').count()==0
    browser.get_by_label('Map geography',exact=True).select_option('after')
    browser.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'map-browser.png'))
    assert browser.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert '0 confirmed' in panel.inner_text()


def test_map_candidate_pick_crosses_dropdown_page_without_saving(atlas_page):
    page=open_sculpt(atlas_page);state=crowded_map_fixture(atlas_page);source=atlas_page.server.world_dir;folder=drafts._folder(source,state['id'])
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);row=identity_row(panel,'Alpha');picker=row.locator('.continuity-pairing')
    picker.locator(':scope > summary').click();browser=picker.locator('.continuity-map-browser');browser.locator(':scope > summary').click()
    key=next(row['review_key'] for row in state['report']['continuity']['rows'] if row.get('after',{}).get('name')=='Harbour 35')
    before=drafts._read(folder)
    assert not browser.get_by_label('Map geography',exact=True).is_visible()
    map_marker_for(browser,key).click();browser.get_by_role('button',name='Next map records',exact=True).click()
    browser.get_by_role('button',name='Preview Harbour 35 · t35 · Town',exact=True).click()
    assert picker.get_by_label('Rebuilt candidate',exact=True).input_value()==key
    assert '21–35 shown' in picker.get_by_role('status',name='Rebuilt candidates').inner_text()
    assert 'Selected rebuilt record' in picker.locator('.continuity-candidate-preview').inner_text()
    after=drafts._read(folder)
    assert after==before and '0 confirmed' in panel.inner_text()
    query=picker.get_by_label('Find rebuilt candidates',exact=True)
    query.fill('Harbour 35');assert '1 of 1 filtered candidates' in browser.inner_text()
    query.fill('missing harbour');assert '0 of 0 filtered candidates' in browser.inner_text()
    assert browser.locator('[data-map-marker]').count()==0
    query.fill('Harbour 35');map_marker_for(browser,key).focus();page.keyboard.press('Space')
    browser.get_by_role('button',name='Preview Harbour 35 · t35 · Town',exact=True).click()
    assert picker.get_by_label('Rebuilt candidate',exact=True).input_value()==key
    assert drafts._read(folder)==before
    picker.get_by_role('button',name='Use this pair for review',exact=True).click()
    row.get_by_text('Your decision: not reviewed',exact=True).wait_for()
    assert '0 confirmed' in panel.inner_text()
    assert row.get_by_role('button',name='Confirm same identity',exact=True).is_enabled()


def test_map_browser_pan_zoom_and_missing_route_do_not_choose(atlas_page):
    page=open_sculpt(atlas_page);state=identity_fixture(atlas_page);source=atlas_page.server.world_dir;folder=drafts._folder(source,state['id'])
    state['report']['continuity'].pop('location_maps');drafts._write(folder,state)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();panel=identity_panel(page);browser=panel.locator(':scope > .continuity-map-browser');browser.locator(':scope > summary').click()
    assert 'No land backdrop' in browser.inner_text()
    svg=browser.locator(':scope > svg');initial=svg.get_attribute('data-geo-view');svg.focus();page.keyboard.press('+');page.keyboard.press('ArrowRight')
    assert svg.get_attribute('data-geo-view')!=initial
    browser.get_by_role('button',name='Whole world',exact=True).click();assert svg.get_attribute('data-geo-view')==initial
    svg.scroll_into_view_if_needed();box=svg.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+40,y+20,steps=4);page.mouse.up()
    assert svg.get_attribute('data-geo-view')!=initial and browser.locator('[data-map-record]').count()==0
    panel.get_by_label('Record type',exact=True).select_option('route')
    assert '0 of 1' in browser.get_by_role('status',name='Map result coverage').inner_text()
    assert not browser.locator('[data-map-marker]').count()
    assert '0 confirmed' in panel.inner_text()


def test_name_owner_release_preview_keep_reload_export_and_accept(atlas_page,tmp_path):
    from test_rebuild_identity import decide
    page=open_sculpt(atlas_page);state=name_transfer_fixture(atlas_page,True);source=atlas_page.server.world_dir
    original=(source/'name_choices.json').read_bytes();decide(source,state,'C3','clear')
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page))
    refs.get_by_label('Reference outcome',exact=True).select_option('author_names')
    owner=application_row(refs,'name_choices.json#/entities/cities:C3')
    owner.get_by_role('button',name='Review release of copied name',exact=True).focus();page.keyboard.press('Enter')
    owner.get_by_role('button',name='Keep copied name instead',exact=True).wait_for()
    assert '0 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    row=name_row(refs);row.locator('.name-transfer-preview > summary').click()
    assert 'Gamma: C3 → archive copied name' in row.inner_text()
    assert 'C3 · Gamma → Alpha' in row.inner_text() and 'C1 · Alpha → Copper' in row.inner_text()
    row.get_by_role('button',name='Include 2 related name changes',exact=True).click()
    row.get_by_role('button',name='Remove related name moves',exact=True).wait_for()
    assert '1 released' in refs.get_by_role('status',name='Reference selections').inner_text()
    owner=application_row(refs,'name_choices.json#/entities/cities:C3')
    owner.get_by_role('button',name='Keep copied name instead',exact=True).click()
    owner.get_by_role('button',name='Review release of copied name',exact=True).wait_for()
    assert '0 selected' in refs.get_by_role('status',name='Reference selections').inner_text()
    owner.get_by_role('button',name='Review release of copied name',exact=True).click()
    owner.get_by_role('button',name='Keep copied name instead',exact=True).wait_for()
    name_row(refs).get_by_role('button',name='Include 2 related name changes',exact=True).click()
    name_row(refs).get_by_role('button',name='Remove related name moves',exact=True).wait_for()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=name_row(refs)
    row.locator('.name-transfer-preview > summary').click();row.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'reviewed-name-owner-release.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    with page.expect_download() as event:refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    report=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert report['name_release_count']==1 and report['selection_count']==4
    assert any(r.get('name_resolution')=='release' for r in report['rows'])
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal');assert '1 included name release archives the copied authored records' in modal.inner_text()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for()
    target=source.parent/state['target_id']
    assert (source/'name_choices.json').read_bytes()==original
    assert read_json(str(target/'world_summary.json'))['names']['cities']=={'C1':'Copper','C2':'Beta','C3':'Alpha'}
    assert read_json(str(target/'world_name_reconciliation.json'))['released_names'][0]['name']=='Gamma'
    assert (target/'WORLDBOOK.md').read_text()=='Copper trades with Alpha.'


def test_accepted_rebuild_scene_reconnection_preview_and_explicit_save(atlas_page,tmp_path):
    from world import scene_projects as scenes, rebuild_references as refs
    from test_rebuild_identity import decide
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    atomic_write_json(str(source/'regional_projects.json'),{'projects':[{'id':'regional_keep','title':'Keep district','center':{'lat':0,'lon':0}}]})
    state=identity_fixture(atlas_page);folder=drafts._folder(source,state['id'])
    scene=scenes.create('Rebuild citadel interior');path=scenes.resolve(scene['id'])/'scene.json'
    item=read_json(str(path));manifest=load_manifest(str(source))
    item.update(link_revision=1,link=dict(world_id=source.name,world_created_at=manifest['created_at'],
        world_revision=manifest['active_revision'],world_name=manifest['name'],region_id='regional_keep',
        region_name='Keep district',feature_id='C1',feature_name='Alpha'))
    atomic_write_json(str(path),item);before=path.read_bytes();source_before=authored_bytes(source)
    state=drafts._read(folder);state['report']['references']=refs.capture(source);drafts._write(folder,state)
    decide(source,state,'C1');drafts.act(source,state['id'],'accept')
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    panel=reference_panel(identity_panel(page));panel.get_by_label('Reference outcome',exact=True).select_option('all')
    row=application_row(panel,f"scene:{scene['id']}/link")
    review=row.get_by_role('button',name='Review scene reconnection',exact=True)
    review.focus();page.keyboard.press('Enter')
    row.get_by_text('Nothing has changed.',exact=False).wait_for()
    assert path.read_bytes()==before
    save=row.get_by_role('button',name='Reconnect this scene',exact=True)
    assert save.is_disabled()
    row.get_by_label('Regional map after reconnecting',exact=True).select_option('retain')
    assert save.is_enabled()
    assert row.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'scene-reconnection-review.png'))
    save.click();row.get_by_text('Scene reconnected:',exact=False).wait_for()
    current=read_json(str(path));assert current['link']['world_id']==state['target_id']
    assert current['link']['region_id']=='regional_keep' and current['source_link']==item['link']
    assert authored_bytes(source)==source_before
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page)
    page.locator('.rebuild-draft-card > summary').click()
    panel=reference_panel(identity_panel(page));panel.get_by_label('Reference outcome',exact=True).select_option('all')
    row=application_row(panel,f"scene:{scene['id']}/link")
    row.get_by_role('button',name='Review scene reconnection',exact=True).click()
    row.get_by_text('Already reconnected:',exact=False).wait_for()
    assert read_json(str(path))==current


def test_realm_canon_preview_remove_reload_and_accept(atlas_page,tmp_path):
    from world.lore_override import save_generated_names,save_generated_lore
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    atomic_write_json(str(source/'lore_overrides.json'),{'realms':{'realm_1':{'motto':'We endure','ruler':{'name':'Queen Author'},'custom_lore':'Keep separate'}}})
    state=identity_fixture(atlas_page);folder=drafts._folder(source,state['id']);target=folder/'world'
    names={'world':'Test','cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    lore={'world_name':'Test','realms':[dict(id=f'realm_{i}',name=f'Realm {i}',capital=capital,government_type='Monarchy',strategic_strength='Walls',strategic_vulnerability='Imports',motto=f'Generated {i}',ruler={'name':f'Ruler {i}'}) for i,capital in enumerate(['Alpha','Beta','Gamma'],1)]}
    save_generated_names(str(target),names);save_generated_lore(str(target),lore,generated_names=names,names_used=names)
    summary=read_json(str(target/'world_summary.json'));summary.update(names=names,lore=lore);atomic_write_json(str(target/'world_summary.json'),summary)
    atomic_write_json(str(target/'world_lore.json'),lore)
    state=drafts._read(folder);state['report']=drafts.compare(source,target);drafts._write(folder,state)
    source_before=authored_bytes(source);copied=(target/'lore_overrides.json').read_bytes()
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page));location='lore_overrides.json#/realms/realm_1'
    row=application_row(refs,location)
    row.get_by_label('Find a destination realm',exact=True).fill('Realm 3')
    row.get_by_label('Destination realm',exact=True).select_option('realm_3')
    row.get_by_text('Queen Author',exact=False).wait_for()
    assert (target/'lore_overrides.json').read_bytes()==copied
    row.get_by_role('button',name='Include realm canon transfer',exact=True).focus();page.keyboard.press('Enter')
    row.get_by_role('button',name='Keep canon at copied realm',exact=True).wait_for()
    assert '1 realm canon transfers' in refs.get_by_role('status',name='Reference selections').inner_text()
    row.get_by_role('button',name='Keep canon at copied realm',exact=True).click()
    row.get_by_label('Destination realm',exact=True).select_option('realm_3')
    row.get_by_role('button',name='Include realm canon transfer',exact=True).click()
    row.get_by_role('button',name='Keep canon at copied realm',exact=True).wait_for()
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click();refs=reference_panel(identity_panel(page));row=application_row(refs,location)
    assert row.get_by_label('Destination realm',exact=True).input_value()=='realm_3'
    assert row.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    row.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'realm-canon-review.png'))
    with page.expect_download() as event:refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    downloaded=json.loads(__import__('pathlib').Path(event.value.path()).read_text());assert downloaded['canon_transfer_count']==1
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal');assert 'realm canon transfers are included' in modal.inner_text()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for(timeout=30000)
    result=source.parent/state['target_id'];saved=read_json(str(result/'world_lore.json'))
    assert saved['realms'][0]['motto']=='Generated 1' and saved['realms'][2]['motto']=='We endure'
    assert saved['realms'][2]['ruler']['name']=='Queen Author'
    assert authored_bytes(source)==source_before


def test_occupied_realm_canon_guides_and_applies_atomic_swap(atlas_page,tmp_path):
    from world.lore_override import save_generated_names,save_generated_lore
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    atomic_write_json(str(source/'lore_overrides.json'),{'realms':{
        'realm_1':{'motto':'We endure','ruler':{'name':'Queen Author'}},
        'realm_3':{'motto':'Stars guide us'}}})
    state=identity_fixture(atlas_page);folder=drafts._folder(source,state['id']);target=folder/'world'
    names={'world':'Test','cities':{'C1':'Alpha','C2':'Beta','C3':'Gamma'}}
    lore={'world_name':'Test','realms':[dict(id=f'realm_{i}',name=f'Realm {i}',capital=capital,
        government_type='Monarchy',strategic_strength='Walls',strategic_vulnerability='Imports',
        motto=f'Generated {i}',ruler={'name':f'Ruler {i}'})
        for i,capital in enumerate(['Alpha','Beta','Gamma'],1)]}
    save_generated_names(str(target),names)
    save_generated_lore(str(target),lore,generated_names=names,names_used=names)
    summary=read_json(str(target/'world_summary.json'));summary.update(names=names,lore=lore)
    atomic_write_json(str(target/'world_summary.json'),summary)
    atomic_write_json(str(target/'world_lore.json'),lore)
    state=drafts._read(folder);state['report']=drafts.compare(source,target);drafts._write(folder,state)
    source_before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page))
    first=application_row(refs,'lore_overrides.json#/realms/realm_1')
    first.get_by_label('Destination realm',exact=True).select_option('realm_3')
    first.get_by_text('Also move realm_3',exact=False).wait_for()
    first.get_by_role('button',name='Include realm canon transfer',exact=True).click()
    first=application_row(refs,'lore_overrides.json#/realms/realm_1')
    plan=first.locator('.canon-transfer-plan');plan.locator(':scope > summary').click()
    plan.get_by_text('At least one selected destination still owns',exact=False).wait_for()
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_disabled()
    plan.get_by_role('button',name='Review realm_3 canon',exact=True).click()
    second=application_row(refs,'lore_overrides.json#/realms/realm_3')
    assert second.locator(':scope > summary').evaluate('el=>el===document.activeElement')
    second.get_by_label('Destination realm',exact=True).select_option('realm_1')
    second.get_by_role('button',name='Include realm canon transfer',exact=True).click()
    second=application_row(refs,'lore_overrides.json#/realms/realm_3')
    plan=second.locator('.canon-transfer-plan');plan.locator(':scope > summary').click()
    plan.get_by_text('Realm 1 → Realm 3',exact=False).wait_for()
    plan.get_by_text('Realm 3 → Realm 1',exact=False).wait_for()
    status=refs.get_by_role('status',name='Reference selections').inner_text()
    assert '2 realm canon transfers' in status and '2 moves use occupied slots' in status
    assert page.get_by_role('button',name='Save rebuilt copy',exact=True).is_enabled()
    second.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'realm-canon-swap-review.png'))
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal')
    assert 'vacated and refilled atomically' in modal.inner_text()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for(timeout=30000)
    result=source.parent/state['target_id'];saved=read_json(str(result/'world_lore.json'))
    assert saved['realms'][0]['motto']=='Stars guide us'
    assert saved['realms'][2]['motto']=='We endure'
    assert saved['realms'][2]['ruler']['name']=='Queen Author'
    assert authored_bytes(source)==source_before


def test_culture_faith_and_place_canon_review_and_accept(atlas_page,tmp_path):
    from tests.test_rebuild_canon import broader_overrides,install_broader_lore
    page=open_sculpt(atlas_page);source=atlas_page.server.world_dir
    atomic_write_json(str(source/'lore_overrides.json'),broader_overrides())
    state=identity_fixture(atlas_page);target=drafts._folder(source,state['id'])/'world'
    install_broader_lore(target)
    state=drafts._read(drafts._folder(source,state['id']));state['report']=drafts.compare(source,target)
    drafts._write(drafts._folder(source,state['id']),state);source_before=authored_bytes(source)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page))
    choices=[
        ('lore_overrides.json#/cultures/culture_1','culture','Culture · Culture 1','culture_3','Environment 3','Hearth: Hearth 3'),
        ('lore_overrides.json#/religions/religion_1','faith','Faith · Faith 1','religion_2','Faith 2','Sacred site: Site 2'),
        ('lore_overrides.json#/places_of_power/poi_1','place of power','Place of power · Power 1','poi_3','kind 3','Location: 3.0°N'),
    ]
    for location,singular,heading,target,query,anchor in choices:
        row=application_row(refs,location)
        assert heading in row.locator(':scope > summary').inner_text()
        row.get_by_label(f'Find a destination {singular}',exact=True).fill(query)
        row.get_by_label(f'Destination {singular}',exact=True).select_option(target)
        row.get_by_text(anchor,exact=False).wait_for()
        row.get_by_role('button',name=f'Include {singular} canon transfer',exact=True).click()
        application_row(refs,location).get_by_role(
            'button',name=f'Keep canon at copied {singular}',exact=True).wait_for()
    status=refs.get_by_role('status',name='Reference selections').inner_text()
    assert '3 canon transfers' in status and '1 culture' in status
    assert '1 faith' in status and '1 place of power' in status
    with page.expect_download() as event:
        refs.get_by_role('link',name='Download reference review JSON',exact=True).click()
    exported=json.loads(__import__('pathlib').Path(event.value.path()).read_text())
    assert exported['canon_transfer_counts']=={
        'cultures':1,'religions':1,'places_of_power':1}
    atlas_page.reload();atlas_page.open_fixture_world()
    raise_sculptor(page)
    open_panel(page);page.locator('.rebuild-draft-card > summary').click()
    refs=reference_panel(identity_panel(page));row=application_row(
        refs,'lore_overrides.json#/places_of_power/poi_1')
    assert row.get_by_label('Destination place of power',exact=True).input_value()=='poi_3'
    assert not row.locator('.canon-field-preview').evaluate('el=>el.open')
    row.scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'broader-canon-review.png'))
    assert refs.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    modal=page.locator('#text-input-modal')
    assert '3 reviewed canon transfers are included' in modal.inner_text()
    assert 'generated and measured anchors stay with their entities' in modal.inner_text().lower()
    modal.get_by_role('button',name='Save rebuilt copy',exact=True).click()
    page.get_by_role('link',name='Open rebuilt copy',exact=True).wait_for(timeout=30000)
    result=source.parent/state['target_id'];saved=read_json(str(result/'world_lore.json'))
    assert saved['cultures'][2]['architecture'].startswith('Courtyards')
    assert saved['cultures'][2]['primary_hearth']=='Hearth 3'
    assert saved['religions'][1]['commandment'].startswith('Return a light')
    assert saved['religions'][1]['sacred_site']=='Site 2'
    assert saved['places_of_power'][2]['rumored_relic']=='The upstream key'
    assert saved['places_of_power'][2]['system']['source']=='generated source 3'
    assert authored_bytes(source)==source_before


def test_replace_the_world_in_place_then_put_the_original_back(atlas_page):
    page=open_sculpt(atlas_page)
    state=install_ready(atlas_page)
    source=atlas_page.server.world_dir
    folder=source.parent/'.rebuild-drafts'/state['id']
    with np.load(source/'world_data.npz') as data: original=data['elevation'].copy()
    world_id=load_manifest(str(source))['id']
    try:
        open_panel(page)
        page.locator('.rebuild-draft-card > summary').click()
        page.get_by_role('button',name='Replace this world',exact=True).click()
        page.locator('#text-input-modal').get_by_role('button',name='Replace this world',exact=True).click()
        page.get_by_role('button',name='Put the original back',exact=True).wait_for()
        assert 'replaced by the rebuilt draft' in page.locator('.rebuild-draft-card').first.inner_text()
        # Same world, same place in the Library, rebuilt heights.
        assert load_manifest(str(source))['id']==world_id
        with np.load(source/'world_data.npz') as data: assert np.allclose(data['elevation']-original,20)
        assert not (source.parent/state['target_id']).exists()
        page.get_by_role('button',name='Put the original back',exact=True).click()
        page.locator('#text-input-modal').get_by_role('button',name='Put the original back',exact=True).click()
        page.locator('#rebuild-draft-status').get_by_text('The original world is back.',exact=False).wait_for()
        with np.load(source/'world_data.npz') as data: assert np.array_equal(data['elevation'],original)
    finally:
        if (folder/drafts.REPLACED).is_dir():
            drafts.act(source,state['id'],'restore-original')


def test_background_replacement_reloads_even_with_review_closed(atlas_page):
    page=open_sculpt(atlas_page);state=install_ready(atlas_page)
    source=atlas_page.server.world_dir
    folder=source.parent/'.rebuild-drafts'/state['id']
    pending=False;polls=0
    world_id=load_manifest(str(source))['id']
    with np.load(source/'world_data.npz') as data:original=data['elevation'].copy()

    def route(request):
        nonlocal pending,polls
        action=(request.request.post_data_json or {}).get('action')
        if action=='adopt':
            # Bound only the heavy job launch; the polled completion below
            # performs the real file swap and loads its real catalogue.
            pending=True
            request.fulfill(status=200,json={'status':'started','draft_id':state['id']})
        elif request.request.method=='GET' and pending:
            polls+=1
            if polls==1:
                request.fulfill(status=200,json={'drafts':[{**drafts.public(source,state),'status':'saving'}]})
            else:
                saved=drafts.act(source,state['id'],'adopt');pending=False
                request.fulfill(status=200,json={'drafts':[saved]})
        else:request.continue_()

    page.route('**/rebuild-drafts',route)
    try:
        open_panel(page);page.locator('.rebuild-draft-card > summary').click()
        page.get_by_role('button',name='Replace this world',exact=True).click()
        with page.expect_response(lambda response:response.url.endswith(f'/api/worlds/{world_id}') and response.request.method=='GET') as reopened:
            page.locator('#text-input-modal').get_by_role('button',name='Replace this world',exact=True).click()
            page.locator('#rebuild-draft-status').get_by_text('Replacing the world in the background.',exact=False).wait_for()
            page.locator('#rebuild-drafts-panel > summary').click()
            assert not page.locator('#rebuild-drafts-panel').evaluate('el=>el.open')
            # Its status remains in the closed disclosure; completion should
            # update that text without reopening the author's review panel.
            page.locator('#rebuild-draft-status').get_by_text('World replaced by its rebuilt draft.',exact=False).wait_for(state='attached')
        assert reopened.value.json()['id']==world_id
        with np.load(source/'world_data.npz') as data:assert np.allclose(data['elevation']-original,20)
        open_panel(page)
        if not page.locator('.rebuild-draft-card').evaluate('el=>el.open'):
            page.locator('.rebuild-draft-card > summary').click()
        page.get_by_role('button',name='Put the original back',exact=True).click()
        page.locator('#text-input-modal').get_by_role('button',name='Put the original back',exact=True).click()
        page.locator('#rebuild-draft-status').get_by_text('The original world is back.',exact=False).wait_for()
    finally:
        page.unroute('**/rebuild-drafts')
        if (folder/drafts.REPLACED).is_dir():drafts.act(source,state['id'],'restore-original')
