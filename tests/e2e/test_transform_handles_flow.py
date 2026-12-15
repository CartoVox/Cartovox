"""Direct resize/rotation is preview-only until committed and survives saved maps."""
import json
import math
from contextlib import contextmanager
import pytest
from scene_ink import ink_point
from test_art_capacity_flow import open_scene
from test_map_objects import item,png_asset
from test_map_structures_flow import read_recipe
from test_standalone_scene_flow import navigating

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e

def setup(atlas_page,tmp_path,objects=None,shape='portrait'):
    page=open_scene(atlas_page)
    values=objects or [item(id='floor',kind='rectangle',x=40,y=45,size=8,aspect=1.5,angle=20,group='room',texture='art-1',masks=[dict(mode='erase',points=[[0,0]],width=.2,feather=0,opacity=.5)]),item(id='stamp',kind='art',asset='art-1',x=60,y=50,size=6,group='room')]
    path=tmp_path/'transforms.json';path.write_text(json.dumps(dict(format='atlas-cartography-recipe',version=1,name='Transforms',settings=dict(base='full',layers=['scene','objects'],appearance=dict(objects=values,assets=[png_asset()],scene=dict(space='local',canvas=shape))))))
    page.locator('#render-import-recipe').set_input_files(path)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.',exact=False).wait_for()
    page.locator('#render-object-mode').select_option('select')
    page.locator('#render-object-list').select_option(values[0]['id'])
    return page,values

def grip(page,name):return page.locator(f'[data-transform-handle="{name}"]')
def begin(page,name):
    handle=grip(page,name);handle.scroll_into_view_if_needed();box=handle.bounding_box()
    point=(box['x']+box['width']/2,box['y']+box['height']/2)
    page.mouse.move(*point);page.mouse.down();return point

def status(page,text):page.locator('#render-transform-status').get_by_text(text,exact=False).wait_for()

@contextmanager
def pending_preview_save(page):
    """Retain a real queued save, then acknowledge it while a preview is open.

    A name edit queues ordinary autosave without changing the geometry. Holding
    its fetched response permits the preview to run while a save is in flight;
    the final saved status also covers any subsequent edits queued by mistake.
    """
    held = []
    resumed = False
    pattern = '**/api/scenes/*/map-documents'
    checkpoint = page.locator('#map-document-name').input_value() + ' · preview checkpoint'

    def retain(route):
        if not resumed and route.request.method == 'POST' and route.request.post_data_json.get('name') == checkpoint:
            response = route.fetch()
            assert response.ok
            held.append((route, response))
        else:
            route.continue_()

    page.route(pattern, retain)
    page.expose_function('__previewSaveHeld', lambda: bool(held))

    def finish():
        nonlocal resumed
        assert len(held) == 1
        resumed = True
        route, response = held.pop()
        route.fulfill(response=response)
        page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")

    try:
        reveal(page, '#map-document-name')
        page.locator('#map-document-name').fill(checkpoint)
        page.evaluate("""async () => {
          const deadline = performance.now() + 15000;
          while (!await window.__previewSaveHeld()) {
            if (performance.now() >= deadline) throw Error('The queued document response was not retained');
            await new Promise(resolve => requestAnimationFrame(resolve));
          }
        }""")
        assert len(held) == 1
        yield finish
    finally:
        resumed = True
        for route, response in held:
            route.fulfill(response=response)
        page.unroute(pattern, retain)

def test_resize_rotate_group_undo_reload_and_portable_recipe(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path)
    assert page.locator('[data-transform-handle]').count()==5
    x,y=begin(page,'se');page.mouse.move(x+25,y+35,steps=5);page.mouse.up()
    status(page,'Selection transformed')
    scaled=read_recipe(page,tmp_path)
    factor=scaled['objects'][0]['size']/original[0]['size'];assert factor>1
    assert scaled['objects'][1]['size']/original[1]['size']==pytest.approx(factor)
    assert scaled['objects'][1]['x']-scaled['objects'][0]['x']==pytest.approx(20*factor)
    assert scaled['objects'][0]['masks']==original[0]['masks']
    page.locator('#btn-object-undo').click();assert float(page.locator('#render-object-size').input_value())==8
    page.locator('#btn-object-redo').click()
    handle=grip(page,'rotate');handle.scroll_into_view_if_needed();frame=json.loads(handle.get_attribute('data-frame'))
    canvas=page.locator('#render-object-canvas');box=canvas.bounding_box();height=1500
    x,y=begin(page,'rotate');cx=box['x']+frame['cx']*box['width']/1000;cy=box['y']+frame['cy']*box['height']/height
    a=math.radians(28);dx=x-cx;dy=y-cy
    page.keyboard.down('Shift');page.mouse.move(cx+dx*math.cos(a)-dy*math.sin(a),cy+dx*math.sin(a)+dy*math.cos(a),steps=6);page.mouse.up();page.keyboard.up('Shift')
    status(page,'Selection transformed')
    rotated=read_recipe(page,tmp_path,'rotated.json')
    assert rotated['objects'][0]['angle']==pytest.approx(50) and rotated['objects'][1]['angle']==pytest.approx(30)
    assert rotated['assets']==scaled['assets']
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    if not canvas.is_visible():open_object_panel(page)
    assert read_recipe(page,tmp_path,'reload.json')['objects']==rotated['objects']
    assert page.locator('[data-transform-handle]').count()==0  # reload highlights one member
    page.mouse.click(*ink_point(page, 'stamp'))
    assert len(page.evaluate('AtlasRenderObjects.debug.selectedIds()')) == 2
    assert page.locator('[data-transform-handle]').count()==5  # canvas selection expands its full group
    page.locator('#render-import-recipe').set_input_files(tmp_path/'rotated.json')
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.',exact=False).wait_for()
    assert read_recipe(page,tmp_path,'imported.json')['objects']==rotated['objects']
    page.locator('#render-object-list').select_option('floor')
    canvas.screenshot(path=str(tmp_path/'transformed-canvas.png'))

def test_escape_pointer_cancel_and_keyboard_handles(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,[item(id='one',kind='rectangle',size=8,x=50,y=50)],'square')
    canvas=page.locator('#render-object-canvas')
    for cancel in ('escape','pointer'):
        x,y=begin(page,'se');page.mouse.move(x+25,y+20,steps=3)
        status(page,'Selection size')
        if cancel=='escape':page.keyboard.press('Escape')
        else:page.evaluate("document.querySelector('#render-object-canvas').dispatchEvent(new PointerEvent('pointercancel',{pointerId:1,bubbles:true}))")
        page.mouse.up();status(page,'Transform cancelled')
        assert read_recipe(page,tmp_path,cancel+'.json')['objects']==original
    grip(page,'se').focus();page.keyboard.press('ArrowUp')
    assert float(page.locator('#render-object-size').input_value())==pytest.approx(8.4)
    assert grip(page,'se').evaluate('el=>el===document.activeElement')
    grip(page,'rotate').focus();page.keyboard.press('Shift+ArrowRight')
    assert float(page.locator('#render-object-angle').input_value())==15
    page.locator('#btn-object-undo').click();assert float(page.locator('#render-object-angle').input_value())==0
    # A no-movement handle click must not create an undo item.
    page.locator('#btn-object-undo').click();assert float(page.locator('#render-object-size').input_value())==8
    next_undo=page.locator('#btn-object-undo').get_attribute('aria-label')
    x,y=begin(page,'se');page.mouse.up();status(page,'No transform applied')
    assert page.locator('#btn-object-undo').get_attribute('aria-label')==next_undo

def test_locked_hidden_members_and_other_canvas_modes_hide_handles(atlas_page,tmp_path):
    page,_=setup(atlas_page,tmp_path)
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check();assert page.locator('[data-transform-handle]').count()==0
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck();assert page.locator('[data-transform-handle]').count()==5
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check();assert page.locator('[data-transform-handle]').count()==0
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck();assert page.locator('[data-transform-handle]').count()==5
    reveal(page,'#render-layer-visible');page.locator('#render-layer-visible').uncheck();assert page.locator('[data-transform-handle]').count()==0
    reveal(page,'#render-layer-visible')
    page.locator('#render-layer-visible').check()
    reveal(page,'#render-object-mode')
    page.locator('#render-object-mode').select_option('vertices');assert page.locator('[data-transform-handle]').count()==0
    page.locator('#render-object-mode').select_option('select');assert page.locator('[data-transform-handle]').count()==5
    reveal(page,'#render-object-zoom')
    page.locator('#render-object-zoom').select_option('2')
    page.wait_for_function("Math.abs((document.querySelector('[data-transform-handle=se]')?.getBoundingClientRect().width||0)-26)<2")
    page.locator('#render-object-zoom').select_option('1')
    page.wait_for_function("Math.abs((document.querySelector('[data-transform-handle=se]')?.getBoundingClientRect().width||0)-26)<2")

def test_unreleased_preview_does_not_autosave_and_selection_change_cancels(atlas_page,tmp_path):
    page,original=setup(atlas_page,tmp_path,[item(id='one',kind='rectangle',x=40,y=40,size=8),item(id='two',kind='rectangle',x=65,y=65,size=6)],'square')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    from world import map_documents as docs
    folder=next((atlas_page.server.data_root/'scenes').glob('scene_*'))
    with pending_preview_save(page) as finish:
        before=docs.read_document(folder,'composition')
        x,y=begin(page,'se');page.mouse.move(x+30,y+20,steps=3)
        status(page,'Selection size')
        finish()
        assert docs.read_document(folder,'composition')==before
    page.locator('#render-object-list').select_option('two')
    page.mouse.up();status(page,'Transform cancelled')
    assert read_recipe(page,tmp_path)['objects']==original
    assert page.locator('#render-object-list').input_value()=='two'


def test_a_side_handle_snaps_to_a_neighbours_edge_with_snap_to_artwork_on(atlas_page,tmp_path):
    # Close enough that the stretch stays inside the aspect limit.
    objects=[item(id='box',kind='rectangle',x=30,y=40,size=6),item(id='wall',kind='rectangle',x=45,y=40,size=6)]
    page,_=setup(atlas_page,tmp_path,objects)
    reveal(page,'#render-object-art-snap');page.locator('#render-object-art-snap').check()
    canvas=page.locator('#render-object-canvas');box=canvas.bounding_box()
    from test_render_transforms import run
    wall=run('process.stdout.write(JSON.stringify(api.bounds([items[1]],1500)))',objects)
    x,y=begin(page,'e');box=canvas.bounding_box()
    # The stretch follows pointer travel from where the grip was pressed, so
    # aim the pointer where the stretched edge lands a unit past the wall.
    start=(x-box['x'])*1000/box['width']
    aim=270+(wall['left']+1-270)*(start-270)/60
    page.mouse.move(box['x']+aim*box['width']/1000,y,steps=6)
    # The preview redraws on the next frame; the guide shows while the edge is held there.
    page.locator('[data-snap-guides] line').first.wait_for(state='attached',timeout=5000)
    assert page.locator('[data-snap-guides] line').count()==1
    page.mouse.up();status(page,'Selection transformed')
    result=read_recipe(page,tmp_path)['objects']
    stretched=run('process.stdout.write(JSON.stringify(api.bounds([items[0]],1500)))',result)
    assert stretched['right']==pytest.approx(wall['left'],abs=1e-6)
    assert page.locator('[data-snap-guides]').count()==0
