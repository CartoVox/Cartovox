"""City maps can be deferred, and an author's own map nests in a child map."""
import pytest
from PIL import Image
from playwright.sync_api import expect

from test_child_map_workspace_flow import create_map, open_child_maps
from test_standalone_scene_flow import studio_frame

pytestmark = pytest.mark.e2e


def test_city_map_choice_survives_reloading_the_build_sheet(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.locator('[data-route-choice="generate"]').click()
    page.get_by_role('button', name='Writing and world building').click()
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('60613')
    page.locator('#create-step-build').click()
    expect(page.locator('#header-city-maps')).to_be_checked()
    page.locator('#header-city-maps').uncheck()
    page.locator('label.create-make-option:has(#create-make-full)').click()
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.generationOptions')).cityMaps") is False
    page.wait_for_function('state.createPreflight?.city_maps === false')
    page.screenshot(path=str(tmp_path / 'city-maps-deferred.png'))
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    expect(page.locator('#header-city-maps')).not_to_be_checked()
    expect(page.locator('#create-make-full')).to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_own_city_map_import_keeps_world_and_child_map_context(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    project = create_map(page, 'My city district')
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = archive.stat().st_mtime_ns
    open_child_maps(page)
    page.get_by_role('tab', name='Connections', exact=True).click()
    page.locator('#region-project-import-map').click()
    scene = studio_frame(atlas_page)
    scene.locator('#scene-image-import').wait_for(state='attached')
    image = tmp_path / 'My own city.png'
    Image.new('RGB', (640, 480), '#aeb799').save(image)
    scene.locator('#scene-image-import').set_input_files(str(image))
    expect(scene.locator('#scene-editor')).to_be_visible()
    expect(scene.locator('#scene-title')).to_have_text('My own city')
    expect(scene.locator('#scene-link-status')).to_contain_text('My city district')
    listing = page.request.get(f'{atlas_page.server.url}/api/scenes?world_id=world_professionalization&region_id={project["id"]}').json()
    identifier = next(row['id'] for row in listing['scenes'] if row['name'] == 'My own city')
    data = page.request.get(f'{atlas_page.server.url}/api/scenes/{identifier}/map-documents?id=composition').json()['document']
    assert data['settings']['appearance']['reference']['width'] == 640
    assert data['settings']['appearance']['reference']['height'] == 480
    scene.locator('#scene-back-world').click()
    expect(page.locator('#region-project-heading')).to_have_text('My city district')
    page.get_by_role('tab', name='Connections', exact=True).click()
    page.locator('#region-project-scenes-refresh').click()
    expect(page.locator('#region-project-linked-scenes')).to_contain_text('My own city')
    saved = page.request.get(f'{atlas_page.server.url}/api/scenes/{identifier}/link').json()
    assert saved['link']['world_id'] == 'world_professionalization'
    assert saved['link']['region_id'] == project['id']
    assert archive.stat().st_mtime_ns == before
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=str(tmp_path / 'own-city-map-connections.png'))


def test_standard_build_solves_seasons_in_spare_memory_and_survives_reload(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.locator('[data-route-choice="generate"]').click()
    page.get_by_role('button', name='Writing and world building').click()
    page.locator('#create-step-build').click()
    page.locator('#header-seed-input').fill('60613')
    page.locator('#create-step-build').click()
    page.locator('label.create-make-option:has(#create-make-full)').click()
    # Fast was folded into Standard: every run uses spare memory for the seasons.
    options = page.locator('#header-memory-profile option')
    assert options.evaluate_all('rows => rows.map(row => row.value)') == ['standard', 'low_memory']
    expect(page.locator('#header-memory-profile')).to_have_value('standard')
    expect(page.locator('#create-make-full')).to_be_checked()
    page.wait_for_function('state.createPreflight?.shape?.grid?.width === 1440'
                           ' && !!state.createPreflight?.performance')
    expect(page.locator('#header-memory-profile-note')).to_contain_text('Climate seasons')
    report = page.evaluate('state.createPreflight')
    assert report['memory_profile'] == 'standard'
    assert 1 <= report['performance']['workers'] <= 4
    assert report['shape']['climate_workers'] == report['performance']['workers']
    page.screenshot(path=str(tmp_path / 'standard-build-performance.png'))
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    expect(page.locator('#header-memory-profile')).to_have_value('standard')
    expect(page.locator('#create-make-full')).to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
