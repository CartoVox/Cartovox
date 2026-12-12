"""Adjust an actual saved artwork bundle and download the resulting camera view."""
import hashlib
import re
from pathlib import Path

from PIL import Image
import pytest
from playwright.sync_api import expect

from world import render_studio

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_oblique_controls_preview_download_reset_and_return(atlas_page, tmp_path, theme):
    world = atlas_page.server.world_dir
    bundle = world / 'renders' / 'Tester artwork'
    render_studio.render(str(world), str(bundle), resolution=768,
        layers=['ocean', 'land', 'relief', 'rivers'],
        appearance={'filter': 'sepia'})
    originals = [world / 'world_data.npz', bundle / 'render_manifest.json',
                 *sorted((bundle / 'layers').glob('*.png'))]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals}
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme(theme)
    atlas_page.open_world_tool('#btn-open-render')
    expect(page.locator('#btn-open-render')).to_contain_text('Render Studio')
    page.locator('#render-task-export').click()
    opener = page.locator('[data-render-oblique="Tester artwork"]')
    opener.click()
    dialog = page.locator('#oblique-dialog')
    expect(dialog).to_be_visible()
    for label in ('Camera tilt', 'Relief height', 'Side shading'):
        expect(dialog.get_by_role('slider', name=re.compile('^' + label))).to_be_visible()
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    page.wait_for_function("document.querySelector('#oblique-image').naturalWidth===768")
    first_src = page.locator('#oblique-image').get_attribute('src')
    # Native ranges support the keyboard, including a completely flat view.
    for name, value in [('pitch', '42'), ('height', '2.5'), ('shade', '65')]:
        page.locator('#oblique-' + name).fill(value)
    expect(page.locator('#oblique-map')).to_be_disabled()
    expect(page.locator('#oblique-download')).to_be_hidden()
    with page.expect_response(lambda response: response.url.endswith('/render-studio/oblique')
                              and response.request.method == 'POST') as response:
        page.locator('#oblique-update').click()
    report = response.value.json()
    assert report['pitch_deg'] == 42
    assert report['relief_share'] == pytest.approx(.55)
    assert report['face_shade'] == pytest.approx(.35)
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    page.wait_for_function("document.querySelector('#oblique-image').complete && document.querySelector('#oblique-image').naturalWidth>0")
    assert page.locator('#oblique-image').get_attribute('src') != first_src
    with page.expect_download() as download:
        page.locator('#oblique-download').click()
    target = tmp_path / 'oblique.png'
    download.value.save_as(target)
    with Image.open(target) as image:
        assert image.size == (report['size']['width'], report['size']['height'])
        assert 'tilted 42 degrees' in image.info['Description']
    # Tab stays in the dialog and wraps. After its last item comes the app's
    # Back, carried into an open dialog (cc385a229); the wrap reaches the
    # head's Move this panel grip (680f80fa3) and then Close. Shift+Tab walks
    # back the same way. Escape restores the original action.
    about = dialog.get_by_text('About this view', exact=True)
    back = dialog.locator('#app-back')
    grip = dialog.locator('.oblique-head .map-panel-grip')
    close = page.locator('#oblique-close')
    expect(back).to_be_enabled()
    about.focus()
    for stop in (back, grip, close):
        page.keyboard.press('Tab')
        expect(stop).to_be_focused()
    for stop in (grip, back, about):
        page.keyboard.press('Shift+Tab')
        expect(stop).to_be_focused()
    bounds = dialog.evaluate('(el)=>({width:el.clientWidth, scroll:el.scrollWidth, height:el.getBoundingClientRect().height})')
    assert bounds['scroll'] <= bounds['width'] + 1
    assert bounds['height'] <= atlas_page.viewport['height']
    artifacts = Path('out/test-artifacts/oblique-controls')
    artifacts.mkdir(parents=True, exist_ok=True)
    dialog.screenshot(path=str(artifacts / f"{atlas_page.viewport['name']}-{theme}.png"))
    if atlas_page.viewport['name'] == 'desktop':
        page.set_viewport_size({'width': 760, 'height': 800})
        assert page.locator('#oblique-stage').bounding_box()['width'] > 650
        dialog.screenshot(path=str(artifacts / f'midwidth-{theme}.png'))
        page.set_viewport_size({key: atlas_page.viewport[key] for key in ('width', 'height')})
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    expect(page.locator('#oblique-height')).to_have_value('2.5')
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    page.locator('#oblique-reset').click()
    expect(page.locator('#oblique-height')).to_have_value('1')
    page.locator('#oblique-height').fill('0')
    page.locator('#oblique-update').click()
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    page.locator('#oblique-map').click()
    expect(dialog).to_be_hidden()
    # dc838d17b names the shown sheet a tilted view, not an oblique.
    expect(page.locator('#active-map-view-title')).to_contain_text('tilted view')
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals} == before


def test_oblique_names_stand_upright_when_asked(atlas_page):
    world = atlas_page.server.world_dir
    bundle = world / 'renders' / 'Named artwork'
    render_studio.render(str(world), str(bundle), resolution=768,
        layers=['ocean', 'land', 'relief', 'labels'])
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-render')
    page.locator('#render-task-export').click()
    page.locator('[data-render-oblique="Named artwork"]').click()
    dialog = page.locator('#oblique-dialog')
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    upright = dialog.get_by_role('checkbox', name='Stand names upright')
    expect(upright).to_be_visible()
    expect(upright).not_to_be_checked()
    upright.check()
    expect(page.locator('#oblique-status')).to_have_text('Settings changed. Update the preview to see them.')
    with page.expect_response(lambda response: response.url.endswith('/render-studio/oblique')
                              and response.request.method == 'POST') as response:
        page.locator('#oblique-update').click()
    assert response.value.request.post_data_json['upright_labels'] is True
    report = response.value.json()
    assert set(report['upright_labels']) == {'standing', 'hidden', 'crowded', 'off_frame'}
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    expect(page.locator('#oblique-details')).to_contain_text('Names stand upright')


@pytest.mark.viewports("desktop", reason="camera positions use normalized sheet coordinates")
def test_cinematic_flyover_uses_the_camera_path(atlas_page, tmp_path):
    import zipfile
    world = atlas_page.server.world_dir
    render_studio.render(str(world), str(world / 'renders' / 'Flight'), resolution=512,
                         layers=['ocean', 'land', 'relief'])
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-open-render')
    page = atlas_page.page
    page.locator('#render-task-export').click()
    page.locator('[data-render-oblique="Flight"]').click()
    expect(page.locator('#oblique-status')).to_have_text('Preview is up to date.')
    artifacts = tmp_path / 'flyover'
    artifacts.mkdir()
    page.locator('#oblique-stage').screenshot(path=str(artifacts / 'tilted.png'))
    page.locator('#oblique-flight summary').click()
    art = page.locator('#oblique-flight-map')
    art.focus()
    art.press('Enter')
    for _ in range(6):
        art.press('ArrowRight')
    art.press('Enter')
    expect(page.locator('#oblique-flight-status')).to_contain_text('2/8')
    compare_feature(atlas_page, "render-flyover-keyframes", locator=page.locator("#oblique-flight"))
    page.locator('#oblique-flight-play').click()
    expect(page.locator('#oblique-flight-preview')).to_be_visible(timeout=60_000)
    page.locator('#oblique-flight-preview').screenshot(path=str(artifacts / 'playback.png'))
    page.locator('#oblique-flight-format').select_option('zip')
    with page.expect_download() as download:
        page.locator('#oblique-flight-save').click()
    archive = tmp_path / 'frames.zip'
    download.value.save_as(archive)
    with zipfile.ZipFile(archive) as frames:
        assert len(frames.namelist()) == 11
        assert frames.read('frame-0001.png') != frames.read('frame-0011.png')
