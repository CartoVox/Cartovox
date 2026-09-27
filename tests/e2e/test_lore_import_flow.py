"""Lore reviews, source retention and reversible imports in the real Codex."""
import json
import pytest
from playwright.sync_api import expect
pytestmark=pytest.mark.e2e


def open_import(atlas_page):
    atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier')
    page=atlas_page.page;page.locator('.codex-nav-link[data-view="lore_import"]').click()
    expect(page.locator('#lore-import-status')).to_have_text('Import history refreshed.')
    return page


def test_csv_review_selection_links_download_and_restore(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'places.csv';file.write_text('title,kind,body,aliases,links,extra\nHarbor,place,Busy quay.,Port,[[Watch]],original\nWatch,faction,Guards the quay.,,,\n,place,Bad row,,,\n',encoding='utf-8')
    page.get_by_label('Choose lore files').set_input_files(file)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    expect(page.get_by_role('checkbox',name='Import row 3: Untitled')).to_be_disabled()
    page.get_by_role('button',name='Preview row 1',exact=True).click()
    page.locator('#lore-import-page .wikilink').click()
    expect(page.locator('#lore-import-page h3')).to_have_text('Watch')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    with page.expect_download() as download:page.get_by_role('button',name='Download source places.csv',exact=True).click()
    downloaded=tmp_path/'source.csv';download.value.save_as(downloaded);assert downloaded.read_bytes()==file.read_bytes()
    with page.expect_download() as download:page.get_by_role('button',name='Download preservation report',exact=True).click()
    report=tmp_path/'report.json';download.value.save_as(report);data=json.loads(report.read_text());assert data['selected']==['1','2'] and len(data['pages'])==3
    page.get_by_role('button',name='Move lore batch to trash',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('moved to trash')
    page.get_by_role('button',name='Restore lore batch',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('restored')
    atlas_page.reload();atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier');page.locator('.codex-nav-link[data-view="lore_import"]').click()
    page.get_by_role('button',name='Open places.csv',exact=True).click()
    page.get_by_role('button',name='Read Harbor',exact=True).click()
    expect(page.locator('#lore-import-page')).to_contain_text('Busy quay.')
    page.screenshot(path=str(tmp_path/'lore-import.png'))


def test_csv_columns_can_be_given_their_roles_before_import(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'people.csv'
    file.write_text('Who,Group,Story,Secret\nMara,faction,Keeps the ford.,hidden-one\nTeo,faction,Rows the ferry.,hidden-two\n',encoding='utf-8')
    page.get_by_label('Choose lore files').set_input_files(file)
    status=page.locator('#lore-import-status')
    expect(status).to_contain_text('Choose the column that holds each page’s title in people.csv')
    review=page.get_by_role('region',name='Lore import review')
    expect(review.get_by_role('group',name='Columns in people.csv')).to_contain_text('Choose the column')
    expect(page.get_by_role('button',name='Import selected lore pages',exact=True)).to_be_disabled()
    page.get_by_label('Role of column Who in people.csv').select_option('title')
    expect(page.get_by_role('checkbox',name='Import row 1: Mara')).to_be_checked()
    expect(page.get_by_label('Role of column Who in people.csv')).to_be_focused()
    page.get_by_label('Role of column Group in people.csv').select_option('kind')
    page.get_by_label('Role of column Story in people.csv').select_option('body')
    page.get_by_label('Role of column Secret in people.csv').select_option('skip')
    expect(review).to_contain_text('Teo · faction')
    # Title is one column: giving it to another moves it there.
    page.get_by_label('Role of column Story in people.csv').select_option('title')
    expect(page.get_by_label('Role of column Who in people.csv')).to_have_value('field')
    expect(review).to_contain_text('Keeps the ford. · faction')
    page.get_by_label('Role of column Who in people.csv').select_option('title')
    page.get_by_label('Role of column Story in people.csv').select_option('body')
    expect(review).to_contain_text('Mara · faction')
    page.get_by_role('button',name='Preview row 1',exact=True).click()
    expect(page.locator('#lore-import-page')).to_contain_text('Keeps the ford.')
    expect(page.locator('#lore-import-page')).not_to_contain_text('hidden-one')
    review.get_by_role('group',name='Columns in people.csv').screenshot(path=str(tmp_path/'lore-columns.png'))
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(status).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Mara',exact=True).click()
    expect(page.locator('#lore-import-page')).to_contain_text('Keeps the ford.')
    expect(page.locator('#lore-import-page')).not_to_contain_text('hidden-one')


def test_markdown_duplicates_failed_replacement_and_discard(atlas_page,tmp_path):
    page=open_import(atlas_page)
    one=tmp_path/'one.md';one.write_text('# Shared Name\n<script>window.loreAttack=true</script>\n[[Missing]]',encoding='utf-8')
    two=tmp_path/'two.md';two.write_text('# Shared Name\nSecond page',encoding='utf-8')
    page.get_by_label('Choose lore files').set_input_files([one,two])
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('Duplicate title')
    page.get_by_role('button',name='Preview row 1',exact=True).click()
    assert page.evaluate('window.loreAttack') is None
    assert page.locator('#lore-import-page script').count()==0
    bad=tmp_path/'bad.csv';bad.write_text('title,title\nA,B')
    page.get_by_label('Choose lore files').set_input_files(bad)
    expect(page.locator('#lore-import-status')).to_contain_text('headers must be unique')
    expected='Failed to load resource: the server responded with a status of 400 (Bad Request)'
    assert atlas_page.failures.console_errors.count(expected)==1
    atlas_page.failures.console_errors.remove(expected)
    expect(page.get_by_role('checkbox',name='Import row 1: Shared Name')).to_be_checked()
    page.get_by_role('checkbox',name='Import row 2: Shared Name').uncheck()
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    page.get_by_label('Choose lore files').set_input_files(two)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    page.get_by_role('button',name='Discard review',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('No pages saved.')
    expect(page.get_by_role('button',name='Move lore batch to trash',exact=True)).to_have_count(1)


def test_commit_retry_after_lost_response_creates_one_batch(atlas_page,tmp_path):
    page=open_import(atlas_page)
    source=tmp_path/'retry.md';source.write_text('# Retry note\nKeep me once.')
    page.get_by_label('Choose lore files').set_input_files(source)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    interrupted=[]
    def lose_reply(route):
        payload=route.request.post_data_json
        if payload.get('action')=='commit' and not interrupted:
            response=route.fetch();assert response.ok
            interrupted.append(True)
            route.fulfill(status=503,content_type='application/json',body=json.dumps({'error':'Simulated lost response; retry the reviewed import.'}))
        else:route.continue_()
    page.route('**/lore-import',lose_reply)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Simulated lost response')
    expected='Failed to load resource: the server responded with a status of 503 (Service Unavailable)'
    assert atlas_page.failures.console_errors.count(expected)==1
    atlas_page.failures.console_errors.remove(expected)
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('already imported')
    expect(page.get_by_role('button',name='Move lore batch to trash',exact=True)).to_have_count(1)
    page.get_by_role('button',name='Read Retry note',exact=True).click()
    expect(page.locator('#lore-import-page')).to_contain_text('Keep me once.')



def import_locatable_note(atlas_page,tmp_path):
    page=open_import(atlas_page)
    file=tmp_path/'located.md';file.write_text('# Located harbor\nAn author note.')
    page.get_by_label('Choose lore files').set_input_files(file)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Located harbor',exact=True).click()
    return page


def test_note_map_placement_navigation_and_geojson(atlas_page,tmp_path):
    page=import_locatable_note(atlas_page,tmp_path)
    page.get_by_role('button',name='Place note on world map',exact=True).click()
    expect(page.locator('[data-location-status]')).to_contain_text('Click the map',timeout=30000)
    canvas=page.get_by_role('application',name='Place imported note on world map')
    box=canvas.bounding_box();canvas.click(position={'x':box['width']*.25,'y':box['height']*.6})
    page.get_by_role('button',name='Save note location',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('latitude')
    with page.expect_download() as download:page.get_by_role('button',name='Export note locations (GeoJSON)',exact=True).click()
    exported=tmp_path/'locations.geojson';download.value.save_as(exported);feature=json.loads(exported.read_text())['features'][0]
    assert feature['geometry']['coordinates']==pytest.approx([-90,-18],abs=max(360/box['width'],180/box['height'])+.01)
    page.get_by_role('button',name='Show note on world map',exact=True).click()
    expect(page.locator('#lore-feature-card')).to_contain_text('Located harbor')
    page.locator('#lore-feature-card').get_by_role('button',name='Open in Lore',exact=True).click()
    expect(page.locator('#lore-import-page h3')).to_have_text('Located harbor')
    expect(page.locator('[data-location-saved]')).to_contain_text('latitude')
    atlas_page.reload();atlas_page.open_fixture_world();atlas_page.open_workspace('write','dossier');page.locator('.codex-nav-link[data-view="lore_import"]').click()
    page.get_by_role('button',name='Open located.md',exact=True).click();page.get_by_role('button',name='Read Located harbor',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('latitude')
    page.screenshot(path=str(tmp_path/'note-location.png'))


def test_note_keyboard_cancel_remove_and_history(atlas_page,tmp_path):
    page=import_locatable_note(atlas_page,tmp_path)
    def choose():
        page.get_by_role('button',name='Place note on world map',exact=True).click()
        expect(page.locator('[data-location-status]')).to_contain_text('Click the map',timeout=30000)
        return page.get_by_role('application',name='Place imported note on world map')
    canvas=choose();canvas.press('Shift+ArrowUp');canvas.press('ArrowRight');canvas.press('Escape')
    expect(page.locator('[data-location-saved]')).to_contain_text('no world location')
    canvas=choose();canvas.press('Shift+ArrowUp');canvas.press('ArrowRight');canvas.press('Enter')
    expect(page.locator('[data-location-saved]')).to_contain_text('10.0000° latitude, 1.0000° longitude')
    page.get_by_role('button',name='Remove note location',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('no world location')
    page.get_by_role('button',name='Undo note location change',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('10.0000°')
    page.get_by_role('button',name='Redo note location change',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('no world location')
    page.get_by_role('button',name='Undo note location change',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('10.0000°')
    page.get_by_role('button',name='Move lore batch to trash',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('moved to trash')
    page.get_by_role('button',name='Restore lore batch',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('restored')
    page.get_by_role('button',name='Open located.md',exact=True).click();page.get_by_role('button',name='Read Located harbor',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('10.0000°')


def test_note_exact_coordinates_when_background_fails(atlas_page,tmp_path):
    page=import_locatable_note(atlas_page,tmp_path)
    page.route('**/render-studio/preview',lambda route:route.fulfill(status=503,content_type='application/json',body=json.dumps({'error':'Map unavailable'})))
    page.get_by_role('button',name='Place note on world map',exact=True).click()
    expect(page.locator('[data-location-status]')).to_contain_text('Map unavailable')
    error='Failed to load resource: the server responded with a status of 503 (Service Unavailable)'
    assert atlas_page.failures.console_errors.count(error)==1;atlas_page.failures.console_errors.remove(error)
    page.get_by_text('Exact note coordinates (optional)',exact=True).click()
    page.get_by_label('Note latitude',exact=True).fill('91');page.get_by_label('Note longitude',exact=True).fill('20')
    page.get_by_role('button',name='Use note coordinates',exact=True).click()
    expect(page.locator('[data-location-status]')).to_contain_text('Enter latitude')
    page.get_by_label('Note latitude',exact=True).fill('-90');page.get_by_label('Note longitude',exact=True).fill('180')
    page.get_by_role('button',name='Use note coordinates',exact=True).click();page.get_by_role('button',name='Save note location',exact=True).click()
    expect(page.locator('[data-location-saved]')).to_contain_text('-90.0000° latitude, 180.0000° longitude')


def test_a_note_is_pinned_in_several_places_and_each_pin_is_shown(atlas_page,tmp_path):
    page=import_locatable_note(atlas_page,tmp_path)
    def place(button,lat,lon,save):
        page.get_by_role('button',name=button,exact=True).click()
        expect(page.locator('[data-location-status]')).to_contain_text('Click the map',timeout=30000)
        page.get_by_text('Exact note coordinates (optional)',exact=True).click()
        page.get_by_label('Note latitude',exact=True).fill(str(lat));page.get_by_label('Note longitude',exact=True).fill(str(lon))
        page.get_by_role('button',name='Use note coordinates',exact=True).click()
        page.get_by_role('button',name=save,exact=True).click()
        expect(page.locator('#lore-import-status')).to_contain_text('Note locations saved')
    place('Place note on world map',12,34,'Save note location')
    place('Pin this note in another place',-5,60,'Save the new pin')
    place('Pin this note in another place',40,-100,'Save the new pin')
    section=page.get_by_role('region',name='Imported note location')
    expect(section).to_contain_text('Also pinned in 2 more places')
    expect(section.get_by_role('list',name='Other pins for this note')).to_contain_text('-5.0000°, 60.0000°')
    with page.expect_download() as download:page.get_by_role('button',name='Export note locations (GeoJSON)',exact=True).click()
    exported=tmp_path/'pins.geojson';download.value.save_as(exported)
    features=json.loads(exported.read_text())['features']
    assert [f['geometry']['coordinates'] for f in features]==[[34,12],[60,-5],[-100,40]]
    page.get_by_role('button',name='Show pin 3 on world map',exact=True).click()
    expect(page.locator('#lore-feature-card')).to_contain_text('Located harbor')
    page.locator('#lore-feature-card').get_by_role('button',name='Open in Lore',exact=True).click()
    page.get_by_role('button',name='Remove pin 2',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Note locations saved')
    expect(section).to_contain_text('Also pinned in 1 more place')
    expect(section).to_contain_text('40.0000°, -100.0000°')
    page.get_by_role('button',name='Undo note location change',exact=True).click()
    expect(section).to_contain_text('Also pinned in 2 more places')


def test_an_embedded_image_travels_with_its_page_and_shows_after_import(atlas_page,tmp_path):
    from PIL import Image
    page=open_import(atlas_page)
    note=tmp_path/'harbour.md';note.write_text('# The Harbour\n\n![[harbour map.png]]\n\nThe quay.\n',encoding='utf-8')
    image=tmp_path/'harbour map.png';Image.new('RGB',(40,30),(180,60,40)).save(image)
    page.get_by_label('Choose lore files').set_input_files([note,image])
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    expect(page.get_by_role('region',name='Lore import review')).to_contain_text('harbour map.png (embedded by 1 page)')
    page.get_by_role('button',name='Preview row 1',exact=True).click()
    expect(page.locator('#lore-import-page')).to_contain_text('shown here after import')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    expect(page.locator('#lore-import-status')).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read The Harbour',exact=True).click()
    figure=page.locator('#lore-import-page figure.codex-figure img')
    expect(figure).to_have_count(1)
    page.wait_for_function("() => { const img = document.querySelector('#lore-import-page figure.codex-figure img'); return img && img.complete && img.naturalWidth === 40; }")


def test_an_imported_page_is_edited_in_place_and_the_edit_can_be_undone(atlas_page,tmp_path):
    page=open_import(atlas_page)
    note=tmp_path/'harbor.md';note.write_text('# Harbor\nThe old quay.\n',encoding='utf-8')
    page.get_by_label('Choose lore files').set_input_files(note)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    status=page.locator('#lore-import-status');expect(status).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Harbor',exact=True).click()
    view=page.locator('#lore-import-page')
    page.get_by_role('button',name='Edit page text',exact=True).click()
    editor=page.get_by_label('Page text for Harbor')
    expect(editor).to_be_focused();expect(editor).to_have_value('# Harbor\nThe old quay.\n')
    editor.fill('# Harbor\nThe new quay, rebuilt after the flood.\n')
    page.get_by_role('button',name='Save page text',exact=True).click()
    expect(status).to_contain_text('Page text saved.')
    expect(view).to_contain_text('rebuilt after the flood')
    expect(view).to_contain_text('Edited here.')
    expect(page.get_by_role('button',name='Edit page text',exact=True)).to_be_focused()
    # The source as imported is untouched.
    with page.expect_download() as download:page.get_by_role('button',name='Download source harbor.md',exact=True).click()
    saved=tmp_path/'source.md';download.value.save_as(saved);assert saved.read_bytes()==note.read_bytes()
    page.get_by_role('button',name='Undo page edit',exact=True).click()
    expect(status).to_contain_text('Page edit undone.')
    page.get_by_role('button',name='Read Harbor',exact=True).click()
    expect(view).to_contain_text('The old quay.');expect(view).not_to_contain_text('Edited here.')
    page.get_by_role('button',name='Redo page edit',exact=True).click()
    expect(status).to_contain_text('Page edit redone.')
    page.get_by_role('button',name='Read Harbor',exact=True).click()
    expect(view).to_contain_text('rebuilt after the flood')
    # Cancelling keeps the saved text.
    page.get_by_role('button',name='Edit page text',exact=True).click()
    page.get_by_label('Page text for Harbor').fill('# Harbor\nnot kept\n')
    page.get_by_role('button',name='Cancel editing',exact=True).click()
    expect(view).not_to_contain_text('not kept')


def test_an_imported_page_is_merged_with_the_worlds_own_realm(atlas_page,tmp_path):
    page=open_import(atlas_page)
    note=tmp_path/'westreach.md';note.write_text('# Westreach\nThe harbour council keeps its charter in a salt chest.\n',encoding='utf-8')
    page.get_by_label('Choose lore files').set_input_files(note)
    expect(page.locator('#lore-import-status')).to_contain_text('Review ready')
    page.get_by_role('button',name='Import selected lore pages',exact=True).click()
    status=page.locator('#lore-import-status');expect(status).to_contain_text('Lore imported.')
    page.get_by_role('button',name='Read Westreach',exact=True).click()
    page.get_by_role('button',name='Find it in the world',exact=True).click()
    expect(status).to_contain_text('Choose what this page is in the world.')
    page.get_by_role('button',name='This is Westreach · Realm',exact=True).click()
    expect(status).to_contain_text('Merged with Westreach')
    expect(page.locator('#lore-import-page')).to_contain_text('The world’s own: Westreach')
    dossier=page.evaluate("fetch('/api/worlds/world_professionalization/gazetteer/entry?id=realms:C1').then(r => r.json())")
    section=next(row for row in dossier['sections'] if row['id']=='imported')
    assert 'salt chest' in section['paragraphs'][0]
    page.get_by_role('button',name='Undo merge',exact=True).click()
    expect(status).to_contain_text('Merge undone.')
