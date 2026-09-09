"""Scene context selection, hierarchy navigation and portable links."""
import json
import shutil
import zipfile

import pytest
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def test_link_scene_to_world_region_and_place(atlas_page, tmp_path):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root/'scenes', ignore_errors=True)
    world = atlas_page.server.world_dir
    (world/'regional_projects.json').write_text(json.dumps({'projects': [{
        'id': 'regional_test', 'title': 'Keep district', 'center': {'lat': 5, 'lon': 10}}]}))
    atlas_page.open_fixture_world()
    with navigating(atlas_page):
        page.locator('#world-scenes').click()
        page.wait_for_url('**/scene-studio.html?world_id=*')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.locator('#scene-name').fill('Linked keep')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#scene-link-region').options.length > 1")
    page.locator('#scene-link-region').select_option('regional_test')
    options = page.locator('#scene-link-feature option').evaluate_all('rows => rows.map(row => ({id:row.value,name:row.textContent}))')
    feature = next(row for row in options if row['id'])
    page.locator('#scene-link-feature').select_option(feature['id'])
    page.locator('#scene-link-save').click()
    page.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district → ' + feature['name'], exact=True).wait_for()
    # Explicitly saving unchanged choices must reconfirm the current identity/revision.
    with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/link')) as confirmed:
        page.locator('#scene-link-save').click()
    assert confirmed.value.json()['revision'] == 2
    page.screenshot(path=str(tmp_path/'scene-links.png'), full_page=True)
    with navigating(atlas_page):
        page.locator('#scene-link-open').click()
        page.locator('#lore-feature-name').get_by_text(feature['name'], exact=True).wait_for()
    # The place card takes us back to scenes in this world.
    with navigating(atlas_page):
        page.locator('#lore-feature-card').get_by_role('link', name='Linked scenes').click()
        page.wait_for_url('**/scene-studio.html?world_id=*&feature_id=*')
    page.get_by_role('button', name='Open Linked keep', exact=True).click()
    page.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district → ' + feature['name'], exact=True).wait_for()
    # Change context to the regional map and return there with no feature selected.
    page.locator('#scene-link-feature').select_option('')
    page.locator('#scene-link-save').click()
    page.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district', exact=True).wait_for()
    with navigating(atlas_page):
        page.locator('#scene-link-open').click()
        page.locator('#tab-region-project.active').wait_for()
    assert page.locator('#region-project-select').input_value() == 'regional_test'
    with navigating(atlas_page):
        page.locator('#region-project-scenes').click()
        page.wait_for_url('**/scene-studio.html?world_id=*&region_id=*')
    page.get_by_role('button', name='Open Linked keep', exact=True).click()
    page.locator('#scene-link-status').get_by_text('Meridian Test World → Keep district', exact=True).wait_for()
    with page.expect_download() as download:
        page.locator('#scene-backup').click()
    exported = tmp_path/'keep.atlas-scene'; download.value.save_as(exported)
    with zipfile.ZipFile(exported) as archive:
        saved = json.loads(archive.read('scene.json'))
        assert saved['link']['region_id'] == 'regional_test'
    page.locator('#scene-back').click()
    page.locator('#scene-import').set_input_files(exported)
    page.locator('#scene-title').get_by_text('Linked keep (Imported)', exact=True).wait_for()
    page.get_by_text('Imported scene: choose a world to reconnect its saved context', exact=True).wait_for()
    assert page.locator('#scene-link-world').input_value() == ''
    assert not page.locator('#scene-link-open').is_visible()
    assert page.locator('#scene-link-source').text_content() == 'Original context: Meridian Test World → Keep district'
