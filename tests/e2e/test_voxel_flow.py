"""Real WebGL/worker voxel navigation, exports, recovery and responsive layout."""
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def ready(page):
    expect(page.locator('#voxel-dialog')).to_have_attribute('data-ready', 'true', timeout=30_000)
    expect(page.locator('#voxel-export')).to_be_enabled()


def test_voxel_exploration_layers_region_export_and_reopen(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-open-voxels').click()
    ready(page)
    assert '48 × 24' in page.locator('#voxel-stats').inner_text()
    assert page.locator('#voxel-dialog').evaluate('(e) => e.scrollWidth <= e.clientWidth')
    page.locator('#voxel-mode').select_option('temperature')
    ready(page)
    expect(page.locator('#voxel-legend')).to_contain_text('−30 °C')
    page.locator('#voxel-mode').select_option('biomes')
    page.locator('#voxel-camera').select_option('orthographic')
    ready(page)
    page.locator('#voxel-top').click()
    canvas = page.locator('#voxel-canvas')
    box = canvas.bounding_box()
    canvas.click(position={'x': box['width'] * .47, 'y': box['height'] * .48})
    expect(page.locator('#voxel-region')).to_be_enabled()
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    page.locator('#voxel-region').click()
    ready(page)
    expect(page.locator('#voxel-stats')).to_contain_text('Regional view')
    page.locator('#voxel-whole').click()
    ready(page)
    page.locator('#voxel-opacity').fill('0')
    page.locator('#voxel-grid').uncheck()
    page.locator('#voxel-light').select_option('sunset')
    page.locator('#voxel-reset').click()
    with page.expect_download() as download:
        page.locator('#voxel-export').click()
    output = tmp_path / 'voxels.png'
    download.value.save_as(output)
    from PIL import Image, ImageStat
    image = Image.open(output).convert('RGB')
    assert image.width > 250 and image.height > 200
    assert max(ImageStat.Stat(image).stddev) > 10  # meaningful rendered terrain, not a blank canvas
    artifact = Path('out/test-artifacts/voxels')
    artifact.mkdir(parents=True, exist_ok=True)
    # Return to the stage after the narrow layout's settings scroll.
    canvas.scroll_into_view_if_needed()
    page.screenshot(path=str(artifact / f"viewer-{atlas_page.viewport['name']}.png"))
    page.locator('#voxel-close').click()
    expect(page.locator('#voxel-dialog')).not_to_be_visible()
    expect(page.locator('#btn-open-voxels')).to_be_focused()
    page.locator('#btn-open-voxels').click()
    ready(page)
    canvas.focus()
    page.keyboard.press('ArrowLeft')
    page.keyboard.press('+')
    page.keyboard.press('Home')
    page.keyboard.press('Escape')
    expect(page.locator('#voxel-dialog')).not_to_be_visible()


def test_voxel_worker_rebuild_and_close_cannot_install_stale_result(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-open-voxels').click()
    ready(page)
    page.locator('#voxel-detail').select_option('256')
    ready(page)
    # Rapidly supersede worker builds before the main thread can consume them.
    page.evaluate('''() => {
      const mode = document.querySelector('#voxel-mode');
      for (const value of ['elevation','temperature','rainfall','realms']) {
        mode.value=value; mode.dispatchEvent(new Event('change'));
      }
    }''')
    ready(page)
    expect(page.locator('#voxel-legend')).to_contain_text('Each territory')
    page.locator('#voxel-retry').click()
    ready(page)
    page.locator('#voxel-close').click()
    expect(page.locator('#voxel-export')).to_be_disabled()
    assert page.locator('#voxel-dialog').get_attribute('open') is None


def test_voxel_keyboard_inspection_and_graphics_recovery(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-open-voxels').click()
    ready(page)
    page.locator('#voxel-camera').select_option('orthographic')
    page.locator('#voxel-top').click()
    page.locator('#voxel-canvas').focus()
    page.keyboard.press('Enter')
    expect(page.locator('#voxel-inspection')).to_contain_text('latitude')
    expect(page.locator('#voxel-region')).to_be_enabled()
    # Exercise the actual WebGL context recovery event, not just a stubbed error.
    page.evaluate('''() => {
      const c=document.querySelector('#voxel-canvas');
      const gl=c.getContext('webgl2') || c.getContext('webgl');
      gl.getExtension('WEBGL_lose_context').loseContext();
    }''')
    expect(page.locator('#voxel-status')).to_contain_text('graphics context was lost')
    expect(page.locator('#voxel-export')).to_be_disabled()
    page.locator('#voxel-retry').click()
    ready(page)
    # Revision reloads close the modal and discard any selection and scene.
    page.evaluate("voxelViewer.syncWorld({id: 'another_world'})")
    expect(page.locator('#voxel-dialog')).not_to_be_visible()


def test_voxel_invalid_response_is_recoverable(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    def incomplete(route):
        route.fulfill(json={'schema_version': 1, 'world_id': 'world_professionalization',
                            'active_revision': 'r0001'})
    page.route('**/voxels?*', incomplete)
    page.locator('#btn-open-voxels').click()
    expect(page.locator('#voxel-status')).to_contain_text('Invalid voxel grid')
    expect(page.locator('#voxel-export')).to_be_disabled()
    page.unroute('**/voxels?*', incomplete)
    page.locator('#voxel-retry').click()
    ready(page)
    page.locator('#voxel-close').click()
