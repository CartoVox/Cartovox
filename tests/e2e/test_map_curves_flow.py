"""Author native cubic drawings, edit anchors, and share curves with captions."""
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import pytest
from test_cartography_flow import _open_render, reach

from conftest import open_object_panel, open_section, reveal
pytestmark=pytest.mark.e2e


def test_bezier_editing_recipes_and_exports(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    page.locator('#render-object-mode').select_option('curve')
    canvas=page.locator('#render-object-canvas')
    for x,y in [(.2,.5),(.5,.25),(.8,.55)]:
        canvas.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        box=canvas.bounding_box();canvas.click(position={'x':box['width']*x,'y':box['height']*y})
    page.locator('#btn-object-finish').click()
    identifier=page.locator('#render-object-list').input_value()
    artwork=canvas.locator(f'[data-object-id="{identifier}"] path')
    assert artwork.get_attribute('d').count('C')==2
    page.locator('summary').filter(has_text='Curve and point editing').click()
    page.locator('#render-object-mode').select_option('vertices')
    assert canvas.locator('[data-curve-handle]').count()==4
    canvas.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    handle=canvas.locator('[data-curve-anchor="1"][data-curve-handle="1"]');box=handle.bounding_box()
    before=artwork.get_attribute('d')
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.down()
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2+25,steps=4);page.mouse.up()
    assert artwork.get_attribute('d')!=before
    reach(page,'#btn-object-undo').click()
    assert artwork.get_attribute('d')==before
    page.locator('#btn-object-redo').click()
    page.locator('#render-curve-anchor').select_option('0')
    page.locator('#btn-curve-split').click()
    assert page.locator('#render-curve-anchor option').count()==4
    assert artwork.get_attribute('d').count('C')==3
    page.locator('#render-curve-anchor').select_option('1')
    page.locator('#btn-curve-remove').click()
    assert page.locator('#render-curve-anchor option').count()==3
    page.locator('#btn-object-undo').click()
    page.locator('#btn-curve-straight').click()
    assert artwork.count()==0
    page.locator('#btn-curve-smooth').click()
    assert artwork.count()==1
    page.locator('#btn-object-undo').click()
    assert artwork.count()==0
    page.locator('#btn-object-undo').click()
    assert artwork.count()==1
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check()
    assert page.locator('#btn-curve-smooth').is_disabled()
    assert page.locator('#btn-curve-split').is_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    page.locator('#render-object-angle').fill('20')
    page.locator('#render-object-shadow').fill('0.4')
    page.locator('#btn-object-apply').click()
    open_section(page,'Titles and captions')
    page.locator('#btn-render-add-caption').click()
    page.get_by_label('Caption 1 caption',exact=True).fill('The winding road')
    page.get_by_label('Caption 1 caption',exact=True).press('Tab')
    page.get_by_label('Caption 1 path and fine tuning',exact=True).click()
    page.get_by_label('Caption 1 drawing path',exact=True).select_option(identifier)
    page.get_by_role('button',name='Caption 1 use drawing path',exact=True).click()
    with page.expect_download() as downloaded:reach(page,'#btn-render-export-recipe').click()
    recipe_file=tmp_path/'curves.json';downloaded.value.save_as(recipe_file)
    recipe=json.loads(recipe_file.read_text());appearance=recipe['settings']['appearance']
    assert len(appearance['objects'][0]['handles'])==4
    assert 4<len(appearance['page_labels'][0]['path'])<=256
    bad=json.loads(recipe_file.read_text());bad['settings']['appearance']['objects'][0]['handles'][0][0][0]=2
    bad_file=tmp_path/'invalid.json';bad_file.write_text(json.dumps(bad))
    page.locator('#render-import-recipe').set_input_files(bad_file)
    page.locator('#render-recipe-status').get_by_text('Recipe was not loaded:',exact=False).wait_for()
    assert artwork.count()==1
    page.locator('#render-recipe').select_option('physical')
    page.locator('#render-import-recipe').set_input_files(recipe_file)
    page.get_by_text('Recipe loaded. Save it to keep a named copy on this device.',exact=True).wait_for()
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress a[download]')",timeout=60000)
    manifest_path=max((atlas_page.server.world_dir/'renders').glob('*/render_manifest.json'),key=lambda p:p.stat().st_mtime)
    manifest=json.loads(manifest_path.read_text())
    assert manifest['appearance']['objects']==appearance['objects']
    svg=ET.parse(manifest_path.parent/'objects.svg')
    assert svg.find('.//{http://www.w3.org/2000/svg}path').get('d').count('C')==3
    if not page.locator('#render-studio').evaluate('panel => panel.open'):
        atlas_page.open_world_tool('#btn-open-render')
    if not canvas.is_visible():
        open_object_panel(page)
    assert artwork.is_visible()
    captures = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', 'out/test-artifacts'))
    artifact = captures / 'map-curves' / atlas_page.viewport['name']
    artifact.mkdir(parents=True, exist_ok=True)
    canvas.screenshot(path=str(artifact / 'canvas.png'))


def test_an_anchor_moves_to_an_exact_place_on_the_sheet(atlas_page,tmp_path):
    from test_transform_handles_flow import setup
    from test_map_structures_flow import read_recipe
    from test_map_objects import item
    objects=[item(id='line',kind='path',points=[[-1,0],[0,0.5],[1,0]],x=50,y=50,size=20,angle=30)]
    page,_=setup(atlas_page,tmp_path,objects,'square')
    reveal(page,'#render-curve-anchor')
    summary=page.locator('summary').filter(has_text='Curve and point editing')
    if not summary.evaluate('el=>el.parentElement.open'):summary.click()
    page.locator('#render-curve-anchor').select_option('1')
    x=float(page.locator('#render-anchor-x').input_value());y=float(page.locator('#render-anchor-y').input_value())
    # The middle anchor of a rotated path, read back through the same transform the map draws with.
    assert 0<x<100 and 0<y<100
    page.locator('#render-anchor-x').fill('55');page.locator('#render-anchor-y').fill('45')
    page.locator('#btn-anchor-move').click()
    page.locator('#render-curve-status').get_by_text('Anchor 2 moved',exact=False).wait_for()
    assert float(page.locator('#render-anchor-x').input_value())==pytest.approx(55,abs=.01)
    assert float(page.locator('#render-anchor-y').input_value())==pytest.approx(45,abs=.01)
    moved=read_recipe(page,tmp_path)['objects'][0]['points']
    assert moved[0]==[-1,0] and moved[2]==[1,0] and moved[1]!=[0,0.5]
    page.locator('#render-anchor-x').fill('99');page.locator('#render-anchor-y').fill('1')
    page.locator('#btn-anchor-move').click()
    page.locator('#render-curve-status').get_by_text('as far as the drawing',exact=False).wait_for()
