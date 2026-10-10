"""Paint, erase, restore, transform and export through the visible editor."""
import json
from pathlib import Path
import pytest
from test_cartography_flow import _open_render
from test_render_painting_flow import _document

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e


def test_soft_paint_masks_and_erasers_roundtrip(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    target=page.locator('#render-object-list').input_value()
    page.locator('#render-object-size').fill('45')
    page.locator('#render-object-fill').fill('#df9b39')
    page.locator('#render-object-blur').fill('3')
    page.locator('#render-object-blend').select_option('multiply')
    page.locator('#btn-object-apply').click()
    page.locator('summary').filter(has_text='Object mask brush').click()
    page.locator('#render-mask-width').fill('45')
    canvas=page.locator('#render-object-canvas')
    def paint(mode,start=(.42,.5),end=(.6,.6),cancel=False):
        page.locator('#render-object-mode').select_option(mode)
        canvas.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        box=canvas.bounding_box()
        page.mouse.move(box['x']+box['width']*start[0],box['y']+box['height']*start[1])
        page.mouse.down()
        if end:page.mouse.move(box['x']+box['width']*end[0],box['y']+box['height']*end[1],steps=8)
        if cancel:canvas.dispatch_event('pointercancel', {'pointerId':1})
        page.mouse.up()
    paint('mask-erase')
    assert page.locator('#render-mask-status').inner_text().startswith('1 / 32')
    assert canvas.locator(f'mask[id="paint-mask-{target}"]').count()==1
    paint('mask-restore',start=(.5,.5),end=None)
    assert page.locator('#render-mask-status').inner_text().startswith('2 / 32')
    paint('mask-erase',cancel=True)
    assert page.locator('#render-mask-status').inner_text().startswith('2 / 32')
    # Undo and Redo sit in the closed "Map document & saved versions" since 0.9.8.
    with _document(page):page.locator('#btn-object-undo').click()
    assert page.locator('#render-mask-status').inner_text().startswith('1 / 32')
    with _document(page):page.locator('#btn-object-redo').click()
    assert page.locator('#render-mask-status').inner_text().startswith('2 / 32')
    page.locator('#btn-mask-clear').click()
    page.locator('#text-input-modal').get_by_role(
        'button', name='Clear masks', exact=True).click()
    assert canvas.locator(f'mask[id="paint-mask-{target}"]').count()==0
    with _document(page):page.locator('#btn-object-undo').click()
    page.locator('#render-object-angle').fill('35')
    page.locator('#render-object-flip').check()
    page.locator('#btn-object-apply').click()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    paint('mask-erase')
    assert page.locator('#render-mask-status').inner_text().startswith('2 / 32')
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    page.locator('#render-brush-blur').fill('4')
    page.locator('#render-object-brush-width').fill('20')
    paint('brush',start=(.2,.7),end=(.7,.7))
    assert page.locator('#render-object-list option').count()==2
    assert page.locator('#render-object-blur').input_value()=='4'
    brush=page.locator('#render-object-list').input_value()
    def displayed_stroke():return float(canvas.locator(f'[data-object-id="{brush}"] polyline').get_attribute('stroke-width'))
    initial=displayed_stroke()
    assert abs(initial-20*canvas.bounding_box()['width']/1000)<.01
    page.locator('#render-object-zoom').select_option('2')
    assert abs(displayed_stroke()-initial*2)<.1
    page.locator('#render-object-zoom').select_option('1')
    paint('eraser',start=(.6,.4),end=(.6,.8))
    eraser=page.locator('#render-object-list').input_value()
    assert page.locator('#render-object-blend').input_value()=='erase'
    assert canvas.locator(f'mask[id="paint-erase-{eraser}"]').count()==1
    page.locator('#render-object-visible').uncheck()
    page.locator('#btn-object-apply').click()
    assert canvas.locator(f'mask[id="paint-erase-{eraser}"]').count()==0
    with _document(page):page.locator('#btn-object-undo').click()
    # A click with no drag also creates a usable dab.
    paint('brush',start=(.2,.3),end=None)
    assert page.locator('#render-object-list option').count()==4
    # Recipes are in Render Studio's Look task (0.9.8).
    page.get_by_role('tab',name='Look',exact=True).click()
    with page.expect_download() as downloaded:page.locator('#btn-render-export-recipe').click()
    path=tmp_path/'paint.json';downloaded.value.save_as(path)
    recipe=json.loads(path.read_text());objects=recipe['settings']['appearance']['objects']
    assert len(objects[0]['masks'])==2
    assert objects[0]['masks'][1]['mode']=='restore'
    assert objects[0]['angle']==35 and objects[0]['flip']
    assert objects[2]['blend']=='erase' and objects[3]['kind']=='ellipse'
    page.locator('#render-recipe').select_option('physical')
    page.locator('#render-import-recipe').set_input_files(path)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    assert page.locator('#render-object-list option').count()==4
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')",timeout=60000)
    manifest_path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text())
    assert manifest['appearance']['objects']==objects
    svg=(manifest_path.parent/'objects.svg').read_text()
    assert 'mask-'+target in svg and 'erase-'+eraser in svg and 'feGaussianBlur' in svg
    artifact=Path('out/test-artifacts/map-paint')/atlas_page.viewport['name'];artifact.mkdir(parents=True,exist_ok=True)
    atlas_page.open_world_tool('#btn-open-render')
    if not canvas.is_visible():open_object_panel(page)
    canvas.screenshot(path=str(artifact/'canvas.png'))
