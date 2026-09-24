"""Reviewed world calibration, author recovery and local-scene boundaries."""
import pytest
from playwright.sync_api import expect
from test_cartography_flow import _open_render
from test_reference_map_flow import image_file,imported,exact
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating
from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e


def prepare(atlas_page,tmp_path):
    page=_open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    open_object_panel(page)
    imported(page,image_file(tmp_path));return page


def pick(page,x,y):
    canvas=page.locator('#render-object-canvas');canvas.scroll_into_view_if_needed();box=canvas.bounding_box();canvas.click(position=dict(x=x*box['width'],y=y*box['height']))


def begin(page):
    reveal(page,'#btn-reference-geographic');page.get_by_role('button',name='Calibrate reference to world',exact=True).click();pick(page,.25,.5);pick(page,.75,.5)


def coordinate(page,lat,lon):
    page.get_by_label('Destination latitude',exact=True).fill(str(lat));page.get_by_label('Destination longitude',exact=True).fill(str(lon));reveal(page,'#btn-reference-geographic-point');page.get_by_role('button',name='Use world coordinates',exact=True).click()


def test_calibrate_review_apply_history_export_and_reopen(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);original=read_recipe(page,tmp_path)['reference']
    begin(page);coordinate(page,0,-45);coordinate(page,0,45)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Plate Carrée controls')
    assert read_recipe(page,tmp_path,'preview.json')['reference']==original
    reveal(page,'#btn-reference-align-apply');page.get_by_role('button',name='Apply reference alignment',exact=True).click()
    expect(page.locator('#render-reference-status')).to_contain_text('geographically calibrated')
    saved=read_recipe(page,tmp_path,'saved.json')['reference'];assert saved['width_percent']==pytest.approx(50,abs=.5) and saved['calibration']['points'][1]['lon']==pytest.approx(45)
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['reference']==original
    reveal(page,'#btn-object-redo');page.locator('#btn-object-redo').click();assert read_recipe(page,tmp_path,'redo.json')['reference']==saved
    page.locator('#btn-map-document-save').click();expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    atlas_page.reload();page=_open_render(atlas_page);assert read_recipe(page,tmp_path,'reopened.json')['reference']==saved
    open_object_panel(page);exact(page)
    page.locator('#render-reference-opacity').fill('0.7');reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    assert read_recipe(page,tmp_path,'opacity.json')['reference']['calibration']==saved['calibration']
    reveal(page,'#btn-reference-right');page.get_by_role('button',name='Rotate reference right 90°',exact=True).click();assert 'calibration' not in read_recipe(page,tmp_path,'rotated.json')['reference']
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click();expect(page.locator('#render-reference-geographic-info')).to_contain_text('Saved Plate Carrée')
    reveal(page,'#btn-reference-clear-geographic');page.get_by_role('button',name='Clear geographic calibration',exact=True).click();cleared=read_recipe(page,tmp_path,'cleared.json')['reference'];assert 'calibration' not in cleared and cleared['width_percent']==saved['width_percent']
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'restored.json')['reference']['calibration']==saved['calibration']


def test_more_control_points_fit_the_image_and_say_how_well(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);begin(page);coordinate(page,0,-45);coordinate(page,0,45)
    status=page.locator('#render-reference-alignment-status')
    expect(status).to_contain_text('add a third control point')
    add=page.get_by_role('button',name='Add another control point',exact=True)
    reveal(page,'#btn-reference-align-add');add.click()
    expect(status).to_contain_text('Choose landmark 3 on the reference image')
    expect(page.get_by_role('button',name='Apply reference alignment',exact=True)).to_be_disabled()
    # Changing one's mind before choosing it keeps the two-point preview.
    reveal(page,'#btn-reference-align-back');page.get_by_role('button',name='Back one alignment point',exact=True).click()
    expect(status).to_contain_text('add a third control point')
    reveal(page,'#btn-reference-align-add');add.click()
    pick(page,.5,.3);expect(status).to_contain_text('for landmark 3')
    coordinate(page,25,5)
    expect(status).to_contain_text('Fitted to 3 points by least squares')
    expect(status).to_contain_text('RMS')
    expect(page.locator('[data-reference-alignment-guide] text')).to_have_count(6)
    page.locator('#render-reference-alignment').screenshot(path=str(tmp_path/'three-points.png'))
    reveal(page,'#btn-reference-align-apply');page.get_by_role('button',name='Apply reference alignment',exact=True).click()
    expect(page.locator('#render-reference-status')).to_contain_text('geographically calibrated')
    saved=read_recipe(page,tmp_path,'three.json')['reference']
    assert len(saved['calibration']['points'])==3 and saved['calibration']['points'][2]['lat']==pytest.approx(25)
    expect(page.locator('#render-reference-geographic-info')).to_contain_text('Fitted to 3 points')


def test_coordinate_validation_date_line_cancel_and_map_switch(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);original=read_recipe(page,tmp_path)['reference'];begin(page)
    coordinate(page,91,0);expect(page.locator('#render-reference-alignment-status')).to_contain_text('Enter latitude')
    coordinate(page,0,-170);coordinate(page,0,170)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('date line')
    expect(page.get_by_role('button',name='Apply reference alignment',exact=True)).to_be_disabled()
    reveal(page,'#btn-reference-align-back');page.get_by_role('button',name='Back one alignment point',exact=True).click();coordinate(page,0,-80)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Preview:')
    reveal(page,'#btn-reference-align-cancel');page.get_by_role('button',name='Cancel reference alignment',exact=True).click();assert read_recipe(page,tmp_path,'cancel.json')['reference']==original
    begin(page);coordinate(page,0,-45);coordinate(page,0,45)
    name=page.locator('#map-document-name').input_value();page.locator('#btn-map-document-copy').click();expect(page.locator('#map-document-name')).to_have_value(name+' (copy)')
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)
    assert read_recipe(page,tmp_path,'copy.json')['reference']==original


def test_map_picking_keyboard_cancel_and_local_scene_exclusion(atlas_page,tmp_path):
    page=prepare(atlas_page,tmp_path);begin(page);pick(page,.375,.5);pick(page,.625,.5)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Plate Carrée controls')
    page.locator('#render-object-canvas').press('Escape');expect(page.locator('#render-reference-status')).to_contain_text('cancelled')
    reveal(page,'#btn-reference-geographic');page.get_by_role('button',name='Calibrate reference to world',exact=True).click()
    canvas=page.locator('#render-object-canvas');canvas.press('ArrowLeft');canvas.press('Enter');canvas.press('ArrowRight');canvas.press('ArrowRight');canvas.press('Enter')
    expect(page.get_by_role('button',name='Use world coordinates',exact=True)).to_be_visible()
    page.get_by_label('Destination latitude',exact=True).press('Escape');expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)
    assert page.locator('#render-reference-controls').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    # Navigate directly: reloading the world desk first starts unrelated resume fetches.
    with navigating(atlas_page):page.goto(atlas_page.server.url.rstrip('/')+'/scene-studio.html')
    page.get_by_role('button',name='Create scene',exact=True).click();expect(page.locator('#map-document-status')).to_contain_text('Saved with')
    page.get_by_role('button',name='Draw & arrange',exact=True).click()
    page.get_by_role('tab',name='Layers',exact=True).click();imported(page,image_file(tmp_path,'local.png'))
    expect(page.get_by_role('button',name='Calibrate reference to world',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='Align reference landmarks',exact=True)).to_be_enabled()
    expect(page.locator('#render-reference-geographic-info')).to_contain_text('local scenes')
