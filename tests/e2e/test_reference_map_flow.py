"""Full-detail reference images remain independent from editable map artwork."""
import json
import pytest
from PIL import Image,ImageDraw
from playwright.sync_api import expect
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e

def image_file(tmp_path,name='reference.png',size=(1200,600)):
    image=Image.new('RGB',size,'#c5d5dd');draw=ImageDraw.Draw(image)
    draw.polygon([(100,100),(850,70),(1100,400),(700,550),(200,400)],fill='#879c69')
    path=tmp_path/name;image.save(path);return path

def panel(page):
    reveal(page,'#render-reference-controls')
    if not page.locator('#render-reference-controls').evaluate('el=>el.open'):
        page.get_by_text('Reference map image',exact=True).click()

def imported(page,path):
    panel(page);page.locator('#render-reference-import').set_input_files(path)
    expect(page.locator('#render-reference-status')).to_contain_text('imported at full pixel dimensions')

def exact(page):
    panel(page)
    reveal(page,'#render-reference-x')


def test_reference_full_dimensions_place_save_backup_and_recipe(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path))
    exact(page);page.locator('#render-reference-rotation').fill('37');reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    spec=read_recipe(page,tmp_path)['reference'];assert spec['rotation']==37
    assert (spec['width'],spec['height'])==(1200,600) and spec['export'] is False
    expect(page.locator('#render-reference-info')).to_contain_text('1200 × 600 pixels retained')
    reveal(page,'#btn-reference-place');page.get_by_role('button',name='Place reference centre',exact=True).click()
    canvas=page.locator('#render-object-canvas');box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*.4,'y':box['height']*.6})
    moved=read_recipe(page,tmp_path,'placed.json')['reference']
    assert moved['x']==pytest.approx(40,abs=.5) and moved['y']==pytest.approx(60,abs=.5)
    panel(page);page.locator('#render-reference-export').check();page.locator('#render-reference-visible').uncheck()
    reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    assert page.locator('[data-reference-map]').count()==0
    saved=read_recipe(page,tmp_path,'saved.json')['reference'];assert saved['export'] and not saved['visible']
    reveal(page,'#btn-render-preview');page.get_by_role('button',name='Preview composition',exact=True).click()
    page.wait_for_function("document.querySelector('#render-preview-img')?.naturalWidth>0")
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with page.expect_download() as download:page.locator('#scene-backup').click()
    backup=tmp_path/'reference.atlas-scene';download.value.save_as(backup)
    page.locator('#scene-back').click();page.locator('#scene-import').set_input_files(backup)
    page.locator('#scene-title').get_by_text('My scene (Imported)',exact=True).wait_for()
    assert read_recipe(page,tmp_path,'restored.json')['reference']==saved
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene (Imported)',exact=True).click()
    assert read_recipe(page,tmp_path,'reload.json')['reference']==saved
    page.locator('#render-import-recipe').set_input_files(tmp_path/'saved.json')
    expect(page.locator('#render-recipe-status')).to_contain_text('Recipe loaded.')
    assert read_recipe(page,tmp_path,'recipe-restored.json')['reference']==saved


def test_jpeg_replacement_undo_fit_invalid_and_remove(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path,'reference.jpg'))
    original=read_recipe(page,tmp_path)['reference'];assert original['source_format']=='jpeg'
    imported(page,image_file(tmp_path,'portrait.png',(600,1200)))
    replacement=read_recipe(page,tmp_path,'replacement.json')['reference']
    assert replacement['width_percent']==50  # square scene contains portrait image
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo.json')['reference']==original
    reveal(page,'#btn-object-redo');page.locator('#btn-object-redo').click()
    exact(page);page.locator('#render-reference-width').fill('180');page.locator('#render-reference-opacity').fill('0.8')
    reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    reveal(page,'#btn-reference-fit');page.get_by_role('button',name='Fit reference to canvas',exact=True).click()
    fitted=read_recipe(page,tmp_path,'fit.json')['reference'];assert fitted['width_percent']==50 and fitted['opacity']==.8
    page.locator('#render-reference-x').fill('101');reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    expect(page.locator('#render-reference-status')).to_contain_text('Invalid reference x')
    assert read_recipe(page,tmp_path,'invalid.json')['reference']==fitted
    bad=tmp_path/'bad.png';bad.write_bytes(b'not an image');page.locator('#render-reference-import').set_input_files(bad)
    expect(page.locator('#render-reference-status')).not_to_contain_text('Reading')
    assert read_recipe(page,tmp_path,'bad.json')['reference']==fitted
    reveal(page,'#btn-reference-place');page.get_by_role('button',name='Place reference centre',exact=True).click();page.keyboard.press('Escape')
    expect(page.locator('#render-reference-status')).to_contain_text('cancelled')
    panel(page);reveal(page,'#btn-reference-remove');page.get_by_role('button',name='Remove reference',exact=True).click()
    assert read_recipe(page,tmp_path,'removed.json')['reference'] is None
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'restored.json')['reference']==fitted
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'reference-map.png'))


def test_pending_reference_import_cannot_replace_another_map(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path))
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    # Hold the asynchronous decode while a different document becomes active.
    page.evaluate("""() => {const decode=window.createImageBitmap;window.createImageBitmap=async (...args)=>{window.referenceWaiting=true;await new Promise(resolve=>window.releaseReference=resolve);const bitmap=await decode(...args);window.referenceFinished=true;return bitmap;};}""")
    panel(page);page.locator('#render-reference-import').set_input_files(image_file(tmp_path,'late.png',(600,1200)))
    page.wait_for_function('window.referenceWaiting')
    page.locator('#map-document-name').fill('Other map');page.locator('#btn-map-document-copy').click()
    page.wait_for_function("document.querySelector('#map-document-name').value==='Other map (copy)'")
    page.evaluate('window.releaseReference()')
    page.wait_for_function('window.referenceFinished')
    result=read_recipe(page,tmp_path)['reference'];assert (result['width'],result['height'])==(1200,600)
    assert 'late' not in result['name']



def canvas_point(page,x,y):
    canvas=page.locator('#render-object-canvas');canvas.scroll_into_view_if_needed();box=canvas.bounding_box()
    canvas.click(position={'x':box['width']*x,'y':box['height']*y})


def test_reference_landmark_preview_apply_undo_and_reload(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path))
    original=read_recipe(page,tmp_path)['reference']
    reveal(page,'#btn-reference-align');page.get_by_role('button',name='Align reference landmarks',exact=True).click()
    for x,y in [(.25,.5),(.75,.5),(.5,.25),(.5,.75)]:canvas_point(page,x,y)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Preview:')
    assert read_recipe(page,tmp_path,'preview.json')['reference']==original
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(1)
    reveal(page,'#btn-reference-align-apply');page.get_by_role('button',name='Apply reference alignment',exact=True).click()
    expect(page.locator('#render-reference-status')).to_contain_text('Reference aligned')
    aligned=read_recipe(page,tmp_path,'aligned.json')['reference']
    assert aligned['rotation']==pytest.approx(90,abs=1)
    assert aligned['width_percent']==pytest.approx(100,abs=2)
    assert aligned['data']==original['data']
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)
    reveal(page,'#btn-object-undo');page.locator('#btn-object-undo').click()
    assert read_recipe(page,tmp_path,'undo-alignment.json')['reference']==original
    reveal(page,'#btn-object-redo');page.locator('#btn-object-redo').click()
    assert read_recipe(page,tmp_path,'redo-alignment.json')['reference']==aligned
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()");page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    assert read_recipe(page,tmp_path,'reload-alignment.json')['reference']==aligned
    open_object_panel(page)
    page.locator('#render-object-canvas').screenshot(path=str(tmp_path/'aligned-reference.png'))


def test_reference_rotation_fit_and_alignment_cancel(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path))
    original=read_recipe(page,tmp_path)['reference']
    reveal(page,'#btn-reference-right');page.get_by_role('button',name='Rotate reference right 90°',exact=True).click()
    assert read_recipe(page,tmp_path,'right.json')['reference']['rotation']==90
    reveal(page,'#btn-reference-left');page.get_by_role('button',name='Rotate reference left 90°',exact=True).click()
    assert read_recipe(page,tmp_path,'left.json')['reference']==original
    exact(page);page.locator('#render-reference-rotation').fill('37');reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    reveal(page,'#btn-reference-fit');page.get_by_role('button',name='Fit reference to canvas',exact=True).click()
    fitted=read_recipe(page,tmp_path,'rotated-fit.json')['reference'];assert fitted['rotation']==37
    page.locator('#render-reference-rotation').fill('181');reveal(page,'#btn-reference-apply');page.get_by_role('button',name='Apply reference settings',exact=True).click()
    expect(page.locator('#render-reference-status')).to_contain_text('Invalid reference rotation')
    reveal(page,'#btn-reference-align');page.get_by_role('button',name='Align reference landmarks',exact=True).click()
    canvas=page.locator('#render-object-canvas');canvas.press('Enter');canvas.press('Shift+ArrowRight');canvas.press('Enter');canvas.press('Shift+ArrowDown');canvas.press('Enter');canvas.press('Shift+ArrowDown');canvas.press('Enter')
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Preview:')
    canvas.press('Escape')
    expect(page.locator('#render-reference-status')).to_contain_text('cancelled')
    assert read_recipe(page,tmp_path,'cancel.json')['reference']==fitted
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)


def test_reference_alignment_rejects_repeated_points_and_clears_on_map_switch(atlas_page,tmp_path):
    page=open_scene(atlas_page);imported(page,image_file(tmp_path))
    original=read_recipe(page,tmp_path)['reference']
    reveal(page,'#btn-reference-align');page.get_by_role('button',name='Align reference landmarks',exact=True).click()
    canvas_point(page,.5,.1)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('inside the reference')
    canvas_point(page,.5,.5);canvas_point(page,.5,.5)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('different second landmark')
    canvas_point(page,.75,.5);canvas_point(page,.5,.25);canvas_point(page,.5,.25)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('distinct landmarks')
    expect(page.get_by_role('button',name='Apply reference alignment',exact=True)).to_be_disabled()
    reveal(page,'#btn-reference-align-back');page.get_by_role('button',name='Back one alignment point',exact=True).click();canvas_point(page,.5,.75)
    expect(page.locator('#render-reference-alignment-status')).to_contain_text('Preview:')
    page.locator('#map-document-name').fill('Alignment copy');page.locator('#btn-map-document-copy').click()
    page.wait_for_function("document.querySelector('#map-document-name').value==='Alignment copy (copy)'")
    assert read_recipe(page,tmp_path,'different-map.json')['reference']==original
    expect(page.locator('[data-reference-alignment-guide]')).to_have_count(0)
