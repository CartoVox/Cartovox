"""Clickable scene pins on real rendered maps, with portable navigation."""
import pytest
from playwright.sync_api import expect
from clipped_text import format_rows, scan
from test_art_capacity_flow import open_scene
from test_scene_hierarchy_flow import child
from test_standalone_scene_flow import navigating, open_scene_sections

from conftest import reveal
pytestmark=pytest.mark.e2e


def setup(page):
    child(page,'Tavern')
    page.get_by_role('button',name='Open scene My scene',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin',exact=False).wait_for()
    page.get_by_text('Add or edit a hotspot',exact=True).click()
    page.get_by_label('Hotspot label',exact=True).fill('Tavern door')
    page.get_by_label('Destination scene',exact=True).select_option(label='Tavern')


def save(page):
    page.get_by_role('button',name='Save hotspot',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Hotspot saved',exact=False).wait_for()


def preview(page):
    reveal(page,'#scene-map-open');page.get_by_role('button',name='Open scene map',exact=True).click()
    expect(page.locator('#render-preview-img')).to_be_visible()
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth>0")


def test_place_navigate_reload_undo_and_tree_import(atlas_page,tmp_path):
    page=open_scene(atlas_page); setup(page)
    preview(page)
    page.get_by_role('button',name='Place on preview',exact=True).click()
    image=page.locator('#render-preview-img'); box=image.bounding_box()
    image.click(position={'x':box['width']*.3,'y':box['height']*.65})
    assert abs(float(page.locator('#hotspot-x').input_value())-30)<1
    assert abs(float(page.locator('#hotspot-y').input_value())-65)<1
    save(page)
    expect(page.get_by_role('button',name='Open hotspot Tavern door',exact=True)).to_be_visible()
    assert page.locator('#scene-hotspots').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('.hotspot-stage').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path/'scene-hotspots.png'))
    page.get_by_role('button',name='Open hotspot Tavern door',exact=True).focus()
    page.keyboard.press('Enter')
    page.locator('#scene-title').get_by_text('Tavern',exact=True).wait_for()
    expect(page.locator('#render-preview-img')).to_be_visible()
    page.get_by_role('button',name='Open scene My scene',exact=True).click()
    page.get_by_role('button',name='Remove Tavern door',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Hotspot removed',exact=False).wait_for()
    page.get_by_role('button',name='Undo hotspot change',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Previous hotspot state restored',exact=False).wait_for()
    with page.expect_download() as download:page.locator('#scene-tree-backup').click()
    backup=tmp_path/'tree.atlas-scene-tree';download.value.save_as(backup)
    page.locator('#scene-back').click()
    page.locator('#scene-tree-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    page.get_by_role('button',name='Go to Tavern door',exact=True).click()
    page.locator('#scene-title').get_by_text('Tavern',exact=True).wait_for()
    expect(page.locator('#scene-ancestors')).to_contain_text('My scene (Imported)')
    page.locator('#scene-back').click()
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    open_scene_sections(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()


def test_named_map_draft_guard_reconnect_and_stale_retry(atlas_page,tmp_path):
    page=open_scene(atlas_page);setup(page)
    # Keyboard alternative works without a preview, and draft edits block navigation.
    page.get_by_text('Exact position (optional)',exact=True).click()
    page.locator('#hotspot-x').fill('90')
    page.locator('#hotspot-y').fill('10')
    page.locator('#scene-back').click()
    expect(page.locator('#scene-title')).to_have_text('My scene')
    save(page)
    page.locator('#btn-map-document-copy').click()
    page.wait_for_function("document.querySelector('#map-document-select').selectedOptions[0].textContent.includes('(copy)')")
    expect(page.locator('#hotspot-list')).to_contain_text('No hotspots')
    page.locator('#map-document-select').select_option('composition')
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_visible()
    token=page.locator('meta[name="atlas-session-token"]').get_attribute('content')
    scenes=page.request.get(atlas_page.server.url+'/api/scenes').json()['scenes']
    identifier=next(row['id'] for row in scenes if row['name']=='My scene')
    url=atlas_page.server.url+f'/api/scenes/{identifier}/hotspots'
    existing=page.request.get(url).json()
    pins=[{key:value for key,value in row.items() if key!='available'} for row in existing['pins']]
    assert page.request.post(url,headers={'X-Atlas-Session':token},data={'revision':existing['revision'],'pins':pins}).ok
    page.get_by_role('button',name='Edit Tavern door',exact=True).click()
    page.get_by_label('Hotspot label',exact=True).fill('Changed door')
    page.get_by_role('button',name='Save hotspot',exact=True).click()
    page.locator('#hotspot-status').get_by_text('changed in another window',exact=False).wait_for()
    atlas_page.failures.console_errors.remove('Failed to load resource: the server responded with a status of 409 (Conflict)')
    page.get_by_role('button',name='Cancel hotspot edit',exact=True).click()
    page.get_by_role('button',name='Reload hotspots',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin',exact=False).wait_for()
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'single.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_disabled()
    page.get_by_role('button',name='Edit Tavern door',exact=True).click()
    expect(page.locator('#hotspot-status')).to_contain_text('Original destination: Tavern')
    page.get_by_label('Destination scene',exact=True).select_option(label='Tavern');save(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()


def test_trashed_destination_restore_and_unavailable_undo(atlas_page):
    page=open_scene(atlas_page);setup(page);save(page)
    page.locator('#scene-back').click()
    card=page.locator('#scene-list article').filter(has=page.get_by_role('button',name='Open Tavern',exact=True))
    card.get_by_role('button',name='Move to trash',exact=True).click()
    page.locator('#scene-confirm').get_by_role('button',name='Move to trash',exact=True).click()
    page.get_by_role('button',name='Open My scene',exact=True).click()
    open_scene_sections(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_disabled()
    page.get_by_role('button',name='Remove Tavern door',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Hotspot removed',exact=False).wait_for()
    page.get_by_role('button',name='Undo hotspot change',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Previous hotspot state restored',exact=False).wait_for()
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_disabled()
    page.locator('#scene-back').click();page.get_by_text('Scene trash',exact=True).click()
    page.get_by_role('button',name='Restore Tavern',exact=True).click()
    page.get_by_role('button',name='Open My scene',exact=True).click()
    open_scene_sections(page)
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()
    page.get_by_role('button',name='Go to Tavern door',exact=True).click()
    page.locator('#scene-title').get_by_text('Tavern',exact=True).wait_for()


def test_failed_hotspot_load_keeps_other_maps_usable_and_can_retry(atlas_page):
    page=open_scene(atlas_page);setup(page);save(page)
    scenes=page.request.get(atlas_page.server.url+'/api/scenes').json()['scenes']
    target=next(row['id'] for row in scenes if row['name']=='Tavern')
    broken=atlas_page.server.data_root/'scenes'/target/'hotspots.json'
    broken.write_text('{broken')
    page.get_by_role('button',name='Open scene Tavern',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Reload hotspots to retry',exact=False).wait_for()
    assert page.locator('#hotspot-list button').count()==0
    expect(page.locator('#hotspot-save')).to_be_disabled()
    atlas_page.failures.console_errors.remove('Failed to load resource: the server responded with a status of 400 (Bad Request)')
    broken.unlink()
    page.get_by_role('button',name='Reload hotspots',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin',exact=False).wait_for()
    expect(page.locator('#hotspot-save')).to_be_enabled()
    page.get_by_role('button',name='Open scene My scene',exact=True).click()
    expect(page.get_by_role('button',name='Go to Tavern door',exact=True)).to_be_enabled()


def test_a_hotspot_note_is_kept_for_the_game_master(atlas_page):
    page=open_scene(atlas_page);setup(page)
    page.get_by_label('Note',exact=True).fill('The guard knows the password.\nAsk for Mara.')
    save(page)
    expect(page.locator('#hotspot-list')).to_contain_text('The guard knows the password.')
    page.get_by_role('button',name='Reload hotspots',exact=True).click()
    page.locator('#hotspot-status').get_by_text('Choose a numbered pin',exact=False).wait_for()
    expect(page.locator('#hotspot-list')).to_contain_text('Ask for Mara.')
    for width, height in ((1440, 900), (960, 640)):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_timeout(300)
        issues = scan(page)
        assert issues == [], (width, format_rows(issues))
