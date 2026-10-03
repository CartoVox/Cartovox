"""Reviewed typed imports through the real Codex, map exports and recovery UI."""

from compendium_helpers import open_compendium_section
import json
import pytest
from playwright.sync_api import expect
from test_lore_import_flow import open_import
pytestmark=pytest.mark.e2e


def convert(page,row,kind):
    page.get_by_label(f'Record type for row {row}',exact=True).select_option(kind)
    expect(page.locator('#lore-import-status')).to_contain_text('Conversion review updated')
    expect(page.get_by_label(f'Record type for row {row}',exact=True)).to_have_value(kind)


def download(page,name,path):
    with page.expect_download() as pending:page.get_by_role('button',name=name,exact=True).click()
    pending.value.save_as(path);return json.loads(path.read_text())


def test_typed_csv_locations_filter_export_reopen_and_restore(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'typed.csv';file.write_text('title,kind,body,aliases,latitude,longitude\nHarbor,place,Old quay.,Port,12.5,-45\nWatch,faction,Guards the quay.,The Watch,,\nDraft,note,Keep as a note.,,,\n')
    page.get_by_label('Choose lore files').set_input_files(file)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    expect(page.get_by_label('Record type for row 1',exact=True)).to_have_value('note')
    convert(page,1,'place');page.get_by_label('Use source coordinates for row 1',exact=True).check()
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('Place location to import: 12.5° latitude, -45° longitude.')
    convert(page,2,'faction');page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    records=download(page,'Export typed lore records (JSON)',tmp_path/'records.json')['records']
    assert [x['type'] for x in records]==['place','faction'] and records[0]['location']=={'lat':12.5,'lon':-45}
    assert records[0]['aliases']==['Port'] and records[0]['source']['file']=='typed.csv'
    page.get_by_label('Show imported record type',exact=True).select_option('faction')
    expect(page.get_by_role('button',name='Read Harbor',exact=True)).to_have_count(0)
    page.get_by_role('button',name='Read Watch',exact=True).click();expect(page.locator('#lore-import-page')).to_contain_text('Record type: faction')
    page.get_by_label('Show imported record type',exact=True).select_option('place')
    page.get_by_role('button',name='Read Harbor',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('12.5000° latitude')
    page.get_by_role('button',name='Undo note location change',exact=True).click()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'undone.json')['records'][0]['location'] is None
    page.get_by_role('button',name='Redo note location change',exact=True).click()
    geo=download(page,'Export note locations (GeoJSON)',tmp_path/'pins.json')
    assert geo['features'][0]['properties']['entity_type']=='place' and geo['features'][0]['geometry']['coordinates']==[-45,12.5]
    page.get_by_role('button',name='Move lore batch to trash',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('moved to trash')
    page.get_by_role('button',name='Restore lore batch',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('restored')
    atlas_page.reload();atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier');open_compendium_section(page, 'lore_import')
    page.get_by_role('button',name='Open typed.csv',exact=True).click()
    assert download(page,'Export typed lore records (JSON)',tmp_path/'reopened.json')['records']==records
    assert page.locator('.lore-import-view').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('.lore-import-view').screenshot(path=str(tmp_path/'typed-import.png'))


def test_coordinate_rejection_manual_markdown_types_and_recovery(atlas_page,tmp_path):
    page=open_import(atlas_page)
    bad=tmp_path/'coords.csv';bad.write_text('title,latitude,longitude\nBad point,91,0')
    md=tmp_path/'character.md';md.write_text('# Captain\n[[Bad point]]\n<script>window.typedAttack=true</script>')
    event=tmp_path/'event.md';event.write_text('# Storm\nThe old storm.')
    page.get_by_label('Choose lore files').set_input_files([bad,md,event]);expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    convert(page,1,'place');page.get_by_label('Use source coordinates for row 1',exact=True).check()
    expect(page.get_by_role('checkbox',name='Import row 1: Bad point',exact=True)).to_be_disabled()
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('Turn off source coordinates')
    page.get_by_label('Use source coordinates for row 1',exact=True).uncheck()
    expect(page.get_by_role('checkbox',name='Import row 1: Bad point',exact=True)).to_be_enabled()
    page.get_by_role('checkbox',name='Import row 1: Bad point',exact=True).check()
    convert(page,2,'character');convert(page,3,'event')
    page.get_by_role('button',name='Preview row 2',exact=True).click();assert page.evaluate('window.typedAttack') is None
    expect(page.locator('#lore-import-page script')).to_have_count(0)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click();expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    records=download(page,'Export typed lore records (JSON)',tmp_path/'typed.json')['records']
    assert [r['type'] for r in records]==['place','character','event'] and all(r['location'] is None for r in records)
    assert '91' in records[0]['markdown'] and '[[Bad point]]' in records[1]['markdown']


def test_typed_retry_keeps_one_identity(atlas_page,tmp_path):
    page=open_import(atlas_page);file=tmp_path/'retry-event.md';file.write_text('# Flood\nA remembered flood.')
    page.get_by_label('Choose lore files').set_input_files(file);expect(page.locator('#lore-import-status')).to_contain_text('Review ready');convert(page,1,'event')
    interrupted=[]
    def lose_reply(route):
        body=route.request.post_data_json
        if body.get('action')=='commit' and not interrupted:
            response=route.fetch();assert response.ok;interrupted.append(True);route.fulfill(status=200,content_type='application/json',body='{')
        else:route.continue_()
    page.route('**/lore-import',lose_reply)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.get_by_role('button',name='Import selected lore pages',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('already imported')
    expect(page.get_by_role('button',name='Move lore batch to trash',exact=True)).to_have_count(1)
    assert len(download(page,'Export typed lore records (JSON)',tmp_path/'retry.json')['records'])==1


def test_exported_records_come_back_with_their_types_chosen(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'roundtrip.csv';file.write_text('title,kind,body,aliases,latitude,longitude\nLighthouse,place,On the point.,The Lamp,10,20\nKeepers,faction,Tend the lamp.,,,\n')
    page.get_by_label('Choose lore files').set_input_files(file)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    convert(page,1,'place');page.get_by_label('Use source coordinates for row 1',exact=True).check()
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('Place location to import: 10° latitude, 20° longitude.')
    convert(page,2,'faction');page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    exported=tmp_path/'atlas-lore-records.json'
    first=download(page,'Export typed lore records (JSON)',exported)['records']

    page.get_by_label('Choose lore files').set_input_files(exported)
    expect(page.locator('#lore-import-status')).to_contain_text('Record types and locations from the file are chosen')
    expect(page.get_by_label('Record type for row 1',exact=True)).to_have_value('place')
    expect(page.get_by_label('Record type for row 2',exact=True)).to_have_value('faction')
    expect(page.get_by_label('Use source coordinates for row 1',exact=True)).to_be_checked()
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('becomes a new record with its own ID')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    second=download(page,'Export typed lore records (JSON)',tmp_path/'again.json')['records']
    assert [(r['type'],r['name'],r['aliases'],r['location']) for r in second]==\
        [(r['type'],r['name'],r['aliases'],r['location']) for r in first]
    assert {r['id'] for r in second}.isdisjoint({r['id'] for r in first})


def test_geojson_features_come_in_as_places_with_their_pins(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'places.geojson';file.write_text(json.dumps({'type':'FeatureCollection','features':[
        {'type':'Feature','geometry':{'type':'Point','coordinates':[20,10]},'properties':{'name':'Lighthouse','description':'On the point.'}},
        {'type':'Feature','geometry':{'type':'MultiPoint','coordinates':[[1,1],[3,3]]},'properties':{'name':'Twin fords'}}]}))
    page.get_by_label('Choose lore files').set_input_files(file)
    expect(page.locator('#lore-import-status')).to_contain_text('Record types and locations from the file are chosen')
    expect(page.get_by_label('Record type for row 1',exact=True)).to_have_value('place')
    expect(page.get_by_label('Use source coordinates for row 2',exact=True)).to_be_checked()
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    records=download(page,'Export typed lore records (JSON)',tmp_path/'geo.json')['records']
    assert records[0]['location']=={'lat':10,'lon':20}
    assert [pin['lon'] for pin in records[1]['locations']]==[1,3]
    page.get_by_role('button',name='Read Twin fords',exact=True).click()
    expect(page.get_by_role('region',name='Imported note location')).to_contain_text('Also pinned in 1 more place')
