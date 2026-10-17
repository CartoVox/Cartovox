"""Tree export/import carries nested maps through the real browser workflow."""
import pytest
from playwright.sync_api import expect
from test_art_capacity_flow import open_scene
from test_scene_hierarchy_flow import child
from test_standalone_scene_flow import navigating, open_scene_sections

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('operation', ['navigation', 'hierarchy'])
def test_scene_tree_transfers_wait_for_scene_operations(atlas_page, operation):
    """An early transfer click must wait for the scene operation it guards."""
    page = open_scene(atlas_page)
    expect(page.locator('#scene-create button')).to_have_text('Create scene')
    scenes = page.request.get(atlas_page.server.url.rstrip('/') + '/api/scenes').json()['scenes']
    root_id = next(scene['id'] for scene in scenes if scene['name'] == 'My scene')
    if operation == 'navigation':
        child(page, 'Held child')
        expect(page.locator('#scene-child-submit')).to_have_text('Create child scene')
        trigger = page.get_by_role('button', name='Open scene My scene', exact=True)
    else:
        page.get_by_text('Change parent scene', exact=True).click()
        trigger = page.locator('#scene-parent-save')
    handle = trigger.element_handle()
    held = []

    def hold(route):
        wanted = 'GET' if operation == 'navigation' else 'POST'
        if route.request.method == wanted:
            held.append(route)
            page.evaluate("window.__testHeldSceneHierarchy = true")
        else:
            route.continue_()

    page.route(f'**/api/scenes/{root_id}/hierarchy', hold)
    observed = None
    try:
        with page.expect_request(lambda request: request.url.endswith(f'/api/scenes/{root_id}/hierarchy')
                                 and request.method == ('GET' if operation == 'navigation' else 'POST')):
            trigger.click()
        page.wait_for_function("window.__testHeldSceneHierarchy === true")
        assert len(held) == 1
        observed = {
            'export': page.locator('#scene-tree-backup').is_disabled(),
            'import': page.locator('#scene-tree-import').is_disabled(),
        }
    finally:
        for route in held:
            route.continue_()
        page.unroute(f'**/api/scenes/{root_id}/hierarchy', hold)
    # Await the operation's actual initiating control, including a detached
    # ancestor button, before asserting; teardown must not cancel its reads.
    page.wait_for_function('button => !button.disabled', arg=handle, timeout=5_000)
    expect(page.locator('#scene-tree-backup')).to_be_enabled()
    expect(page.locator('#scene-tree-import')).to_be_enabled()
    assert observed == {'export': True, 'import': True}


def test_tree_download_upload_and_recovered_children(atlas_page,tmp_path):
    page=open_scene(atlas_page);page.locator('#btn-object-add').click()
    child(page,'Tavern');child(page,'Room')
    page.locator('#btn-object-add').click()
    page.get_by_role('button',name='Open scene My scene',exact=True).click()
    page.locator('#scene-title').get_by_text('My scene',exact=True).wait_for()
    with page.expect_download() as download:page.locator('#scene-tree-backup').click()
    path=tmp_path/'tree.atlas-scene-tree';download.value.save_as(path)
    page.locator('#scene-transfer-status').get_by_text('Scene tree exported',exact=False).wait_for()
    page.locator('#scene-back').click()
    page.locator('#scene-tree-import').set_input_files(path)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    page.locator('#scene-transfer-status').get_by_text('Imported 3 scenes',exact=False).wait_for()
    expect(page.locator('#render-object-list option')).to_have_count(1)
    page.get_by_role('button',name='Open scene Tavern',exact=True).click()
    page.locator('#scene-title').get_by_text('Tavern',exact=True).wait_for()
    page.get_by_role('button',name='Open scene Room',exact=True).click()
    page.locator('#scene-title').get_by_text('Room',exact=True).wait_for()
    expect(page.locator('#render-object-list option')).to_have_count(1)
    # The breadcrumb is drawn when the scene's hierarchy read answers.
    expect(page.locator('#scene-ancestors')).to_contain_text('My scene (Imported)')
    page.locator('#scene-back').click();expect(page.locator('#scene-list article')).to_have_count(6)
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    open_scene_sections(page)
    page.locator('#scene-children').get_by_text('Tavern',exact=True).wait_for()
    # The scene's title bar became the persistent document bar above the canvas (80197054).
    assert page.locator('#scene-editor .scene-header.scene-document-bar').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'scene-tree.png'))


def test_bad_tree_import_keeps_library_and_can_retry(atlas_page,tmp_path):
    page=open_scene(atlas_page)
    with page.expect_download() as download:page.locator('#scene-tree-backup').click()
    good=tmp_path/'good.atlas-scene-tree';download.value.save_as(good)
    page.locator('#scene-back').click()
    bad=tmp_path/'bad.atlas-scene-tree';bad.write_bytes(b'not a zip file')
    page.locator('#scene-tree-import').set_input_files(bad)
    page.locator('#scene-status').get_by_text('File is not a zip file',exact=True).wait_for()
    atlas_page.failures.console_errors.remove('Failed to load resource: the server responded with a status of 400 (Bad Request)')
    expect(page.locator('#scene-list article')).to_have_count(1)
    assert page.locator('#scene-tree-import').is_enabled()
    page.locator('#scene-tree-import').set_input_files(good)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    page.locator('#scene-transfer-status').get_by_text('Imported 1 scene',exact=False).wait_for()
