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


def artwork(page):
    """Back to Render Studio's Artwork task, where the reference list lives (4dca7974)."""
    page.get_by_role('tab',name='Artwork',exact=True).click()


def pick(page,x,y):
    """Click at a fraction of the drawn sheet. Since 6eb7ace9d the studio reads a
    click through the SVG's screen transform, so a fraction of the element's box
    (border and letterboxing included) lands slightly off at smaller windows."""
    canvas=page.locator('#render-object-canvas');canvas.scroll_into_view_if_needed();box=canvas.bounding_box()
    at=canvas.evaluate('(svg,[x,y])=>{const v=svg.viewBox.baseVal,q=new DOMPoint(v.x+x*v.width,v.y+y*v.height).matrixTransform(svg.getScreenCTM());return [q.x,q.y];}',[x,y])
    canvas.click(position=dict(x=at[0]-box['x'],y=at[1]-box['y']))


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
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");expect(page.locator('#map-document-status')).to_contain_text('Saved with')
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
    # The western landmark at 170°E and the eastern at 170°W: a map across the
    # date line, read from the 180° meridian rather than turned upside down.
    coordinate(page,0,170);coordinate(page,0,-170)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('central meridian 180°')
    expect(page.get_by_role('button',name='Apply reference alignment',exact=True)).to_be_enabled()
    for _ in range(2):reveal(page,'#btn-reference-align-back');page.get_by_role('button',name='Back one alignment point',exact=True).click()
    coordinate(page,0,-80);coordinate(page,0,-45)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Preview:')
    reveal(page,'#btn-reference-align-cancel');page.get_by_role('button',name='Cancel reference alignment',exact=True).click();assert read_recipe(page,tmp_path,'cancel.json')['reference']==original
    begin(page);coordinate(page,0,-45);coordinate(page,0,45)
    name=page.locator('#map-document-name').input_value();reveal(page,'#btn-map-document-copy');page.locator('#btn-map-document-copy').click();expect(page.locator('#map-document-name')).to_have_value(name+' (copy)')
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)
    reveal(page, '#btn-render-export-recipe')
    page.locator('#btn-render-export-recipe').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'copy-recipe-export.png'))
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


def line_file(tmp_path,name='traced.png'):
    """A hand-drawn map to trace: one black meridian down the middle of the image."""
    from PIL import Image,ImageDraw
    image=Image.new('RGB',(1200,600),'white');draw=ImageDraw.Draw(image)
    draw.rectangle((598,0,601,599),fill='black');draw.ellipse((200,150,420,330),outline='#335',width=3)
    path=tmp_path/name;image.save(path);return path


def rows(page):
    return page.locator('#render-reference-list li')


def test_two_references_one_mercator_one_warped_residuals_lock_and_snap(atlas_page,tmp_path):
    import math
    from world import reference_warp as warp, map_objects
    page=_open_render(atlas_page);page.locator('#render-recipe').select_option('landmass');open_object_panel(page)
    imported(page,line_file(tmp_path))
    # A second reference goes above the first and becomes the one being edited.
    page.locator('#render-reference-add').set_input_files(image_file(tmp_path,'mercator.png'))
    expect(page.locator('#render-reference-status')).to_contain_text('Reference added above the others')
    expect(rows(page)).to_have_count(2);expect(page.locator('#render-reference-info')).to_contain_text('Reference 2 of 2')
    expect(page.locator('[data-reference-map]')).to_have_count(2)
    status=page.locator('#render-reference-alignment-status')
    add=page.get_by_role('button',name='Add another control point',exact=True)
    apply=page.get_by_role('button',name='Apply reference alignment',exact=True)

    # The top one is a scanned Mercator map.
    reveal(page,'#btn-reference-geographic');page.get_by_role('button',name='Calibrate reference to world',exact=True).click()
    page.locator('#render-reference-projection').select_option('mercator')
    pick(page,.25,.5);pick(page,.75,.5);coordinate(page,0,-45);coordinate(page,0,45)
    expect(status).to_contain_text('Mercator (central meridian 0°) controls')
    reveal(page,'#btn-reference-align-add');add.click();pick(page,.5,.4);coordinate(page,20,3)
    expect(status).to_contain_text('Fitted to 3 points by least squares');expect(status).to_contain_text('Largest miss')
    expect(page.locator('[data-reference-residual]')).to_have_count(3)
    reveal(page,'#btn-reference-align-apply');apply.click()
    expect(page.locator('#render-reference-status')).to_contain_text('geographically calibrated')
    saved=read_recipe(page,tmp_path,'mercator.json')
    top=saved['extra_references'][0]['calibration']
    assert (top['version'],top['projection'],top['method'],len(top['points']))==(2,'mercator','fit',3)
    assert 'calibration' not in saved['reference']
    expect(page.locator('#render-reference-geographic-info')).to_contain_text('Saved Mercator (central meridian 0°) calibration')
    # Drawn onto the sheet through its projection.
    page.wait_for_function("[...document.querySelectorAll('[data-reference-map]')].some(el=>el.getAttribute('href').startsWith('blob:'))")

    # The bottom one is hand-drawn: warp it through six points.
    artwork(page);page.locator('[data-reference-choose="0"]').click()
    expect(page.locator('#render-reference-info')).to_contain_text('Reference 1 of 2')
    reveal(page,'#btn-reference-geographic');page.get_by_role('button',name='Calibrate reference to world',exact=True).click()
    expect(page.locator('#render-reference-projection')).to_have_value('plate-carree')
    page.locator('#render-reference-method').select_option('warp')
    marks=[(.2,.3),(.8,.7),(.5,.5),(.3,.75),(.7,.25),(.45,.2)]
    wobble=[(2,-1),(-1.5,2),(1,1),(-2,-1.5),(1.5,.5),(0,2)]
    places=[(round(90-fy*180+dy,4),round(fx*360-180+dx,4)) for (fx,fy),(dx,dy) in zip(marks,wobble)]
    pick(page,*marks[0]);pick(page,*marks[1]);coordinate(page,*places[0]);coordinate(page,*places[1])
    expect(status).to_contain_text('add 2 more control points to warp it');expect(apply).to_be_disabled()
    for i in range(2,6):
        reveal(page,'#btn-reference-align-add');add.click();pick(page,*marks[i]);coordinate(page,*places[i])
    expect(status).to_contain_text('Warped through all 6 points');expect(status).to_contain_text('checked against the warp the others make')
    expect(status).to_contain_text('Largest miss')
    expect(page.locator('[data-reference-residual]')).to_have_count(6)
    page.locator('#render-reference-alignment').screenshot(path=str(tmp_path/'warp-residuals.png'))
    expect(apply).to_be_enabled();reveal(page,'#btn-reference-align-apply');apply.click()
    expect(page.locator('#render-reference-status')).to_contain_text('geographically calibrated')
    saved=read_recipe(page,tmp_path,'warped.json');bottom=saved['reference']['calibration']
    assert (bottom['version'],bottom['method'],len(bottom['points']))==(2,'warp',6)
    for point,(lat,lon) in zip(bottom['points'],places):assert (point['lat'],point['lon'])==(pytest.approx(lat),pytest.approx(lon))
    expect(page.locator('#render-reference-geographic-info')).to_contain_text('Warped through 6 points')

    # Lock the warped one in place; hide the Mercator one while tracing.
    artwork(page);page.locator('#render-reference-list [data-reference-flag="locked"][data-reference-index="0"]').check()
    expect(page.get_by_role('button',name='Remove reference',exact=True)).to_be_disabled()
    page.locator('#render-reference-list [data-reference-flag="visible"][data-reference-index="1"]').uncheck()
    saved=read_recipe(page,tmp_path,'locked.json')
    assert saved['reference']['locked'] is True and saved['extra_references'][0]['visible'] is False
    expect(page.locator('[data-reference-map]')).to_have_count(1)

    # Points drawn near the warped meridian settle on it, as the warp shows it.
    reveal(page,'#render-object-reference-snap');page.locator('#render-object-reference-snap').check()
    expect(page.locator('#render-art-snap-status')).to_contain_text('Reference lines ready')
    spec=saved['reference'];m=warp.model(spec,spec['calibration'])
    stage=page.locator('#render-object-canvas');stage.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})");box=stage.bounding_box()
    reach=6000/box['width']
    page.locator('#render-object-mode').select_option('polygon')
    for v in (.3,.5,.7):
        lon,lat=warp.to_world(m,.5,v);x,y=(lon+180)/360*1000,(90-lat)/180*500
        stage.click(position={'x':(x+reach*.6)*box['width']/1000,'y':y*box['height']/500})
    page.locator('#btn-object-finish').click()
    drawing=read_recipe(page,tmp_path,'traced.json')['objects'][0]
    for x,y in map_objects.transform_points(drawing,drawing['points'],1000,500):
        u,_=warp.to_image(m,x/1000*360-180,90-y/500*180)
        assert abs(u-.5)<=3/1024,(x,y,u)
