"""Arrangement controls work with grouping, undo, saved scenes and portable art."""
import json
import pytest
from test_transform_handles_flow import setup
from test_map_structures_flow import read_recipe
from test_map_objects import item
from test_standalone_scene_flow import navigating
from world.map_objects import svg_document

from conftest import open_object_panel, reveal
pytestmark=pytest.mark.e2e

def open_arrangement(page):
    # The panel's own summary can sit inside an unselected inspector tab, so clicking it
    # never lands. Reveal opens the owning tab and every ancestor disclosure first.
    reveal(page,'#render-arrange-panel')
    panel=page.locator('#render-arrange-panel')
    if not panel.evaluate('el=>el.open'):panel.locator('summary').click()

def status(page,text):page.locator('#render-arrange-status').get_by_text(text,exact=False).wait_for()

def bounds(objects,height):
    from test_render_transforms import run
    return run(f'process.stdout.write(JSON.stringify(api.units(items,{height})));',objects)

def test_group_alignment_active_anchor_canvas_and_undo(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',group='room',x=20,y=25),item(id='b',kind='rectangle',group='room',x=30,y=30),item(id='c',kind='rectangle',x=65,y=60)]
    page,_=setup(atlas_page,tmp_path,objects);open_arrangement(page)
    assert page.locator('#btn-arrange-top').is_disabled() # one complete group
    reveal(page,'#btn-object-select-all');page.locator('#btn-object-select-all').click()
    reveal(page,'#render-arrange-target')
    page.locator('#render-arrange-target').select_option('active') # last object c
    page.locator('#btn-arrange-top').click();status(page,'Selection arranged')
    after=read_recipe(page,tmp_path);assert after['objects'][2]==objects[2]
    parts=bounds(after['objects'],1500);assert parts[0]['top']==pytest.approx(parts[1]['top'])
    assert after['objects'][1]['y']-after['objects'][0]['y']==pytest.approx(5)
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==objects
    reveal(page,'#render-arrange-target')
    page.locator('#render-arrange-target').select_option('canvas')
    page.locator('#btn-arrange-cx').click();status(page,'Selection arranged')
    centered=read_recipe(page,tmp_path,'center.json')['objects']
    assert centered[1]['x']-centered[0]['x']==pytest.approx(10)
    page.locator('#btn-arrange-cx').click();status(page,'Already arranged')
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'noop-undo.json')['objects']==objects
    assert page.locator('#render-arrange-status').inner_text()==''
    page.locator('#btn-object-redo').click();assert read_recipe(page,tmp_path,'redo.json')['objects']==centered
    panel=page.locator('#render-arrange-panel');panel.scroll_into_view_if_needed()
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path/'arrangement.png'))

def test_equal_gaps_reload_and_export_preserve_art(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=15,y=30,size=5,texture='art-1'),item(id='b',kind='rectangle',x=32,y=55,size=8),item(id='c',kind='rectangle',x=85,y=75,size=12)]
    page,_=setup(atlas_page,tmp_path,objects);open_arrangement(page)
    reveal(page,'#btn-object-select-all');page.locator('#btn-object-select-all').click()
    reveal(page,'#btn-arrange-space-x')
    page.locator('#btn-arrange-space-x').click();status(page,'Selection arranged')
    result=read_recipe(page,tmp_path)
    assert result['objects'][0]==objects[0] and result['objects'][2]==objects[2]
    parts=bounds(result['objects'],1500);assert parts[1]['left']-parts[0]['right']==pytest.approx(parts[2]['left']-parts[1]['right'])
    assert result['objects'][1]['y']==55
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page):page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===3")
    open_object_panel(page)
    recovered=read_recipe(page,tmp_path,'recovered.json');assert recovered['objects']==result['objects'] and recovered['assets']==result['assets']
    page.locator('#render-import-recipe').set_input_files(tmp_path/'recipe.json')
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.',exact=False).wait_for()
    assert read_recipe(page,tmp_path,'imported.json')['objects']==result['objects']
    svg=svg_document(result,400,600);assert 'data:image/png;base64,' in svg and 'render-arrange' not in svg

def test_locks_hidden_groups_and_insufficient_space_keep_map(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=40,y=50,size=20),item(id='b',kind='rectangle',x=50,y=50,size=20),item(id='c',kind='rectangle',x=60,y=50,size=20)]
    page,_=setup(atlas_page,tmp_path,objects);open_arrangement(page)
    reveal(page,'#btn-object-select-all');page.locator('#btn-object-select-all').click()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check();assert page.locator('#btn-arrange-left').is_disabled()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').check();assert page.locator('#btn-arrange-left').is_disabled()
    reveal(page,'#render-object-lock');page.locator('#render-object-lock').uncheck()
    reveal(page,'#render-layer-visible');page.locator('#render-layer-visible').uncheck()
    reveal(page,'#btn-arrange-left');assert page.locator('#btn-arrange-left').is_disabled()
    reveal(page,'#render-layer-visible');page.locator('#render-layer-visible').check()
    reveal(page,'#btn-arrange-space-x')
    page.locator('#btn-arrange-space-x').click();status(page,'Not enough space')
    assert read_recipe(page,tmp_path)['objects']==objects


def test_fixed_gap_and_equal_center_spacing_from_the_panel(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=15,y=30,size=5),item(id='b',kind='rectangle',x=32,y=55,size=8),item(id='c',kind='rectangle',x=85,y=75,size=12)]
    page,_=setup(atlas_page,tmp_path,objects);open_arrangement(page)
    reveal(page,'#btn-object-select-all');page.locator('#btn-object-select-all').click()
    reveal(page,'#btn-arrange-centers-x')
    page.locator('#btn-arrange-centers-x').click();status(page,'Selection arranged')
    spaced=read_recipe(page,tmp_path,'centers.json')['objects']
    parts=sorted(bounds(spaced,1500),key=lambda part:part['cx'])
    assert parts[1]['cx']-parts[0]['cx']==pytest.approx(parts[2]['cx']-parts[1]['cx'])
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==objects
    reveal(page,'#render-arrange-gap');page.locator('#render-arrange-gap').fill('3')
    page.locator('#btn-arrange-gap-x').click();status(page,'Selection arranged')
    lined=read_recipe(page,tmp_path,'gap.json')['objects']
    parts=sorted(bounds(lined,1500),key=lambda part:part['left'])
    assert parts[1]['left']-parts[0]['right']==pytest.approx(30) and parts[2]['left']-parts[1]['right']==pytest.approx(30)
    assert lined[0]==objects[0] and [o['y'] for o in lined]==[o['y'] for o in objects]


def test_spread_overlapping_items_apart_from_the_panel(atlas_page,tmp_path):
    objects=[item(id='a',kind='rectangle',x=40,y=40,size=6),item(id='b',kind='rectangle',x=42,y=41,size=6),item(id='far',kind='rectangle',x=85,y=80,size=4)]
    page,_=setup(atlas_page,tmp_path,objects);open_arrangement(page)
    reveal(page,'#btn-object-select-all');page.locator('#btn-object-select-all').click()
    reveal(page,'#render-arrange-gap');page.locator('#render-arrange-gap').fill('1')
    reveal(page,'#btn-arrange-spread');page.locator('#btn-arrange-spread').click()
    status(page,'Overlapping items moved apart')
    spread=read_recipe(page,tmp_path,'spread.json')['objects']
    a,b,far=bounds(spread,1500)
    assert min(a['right'],b['right'])-max(a['left'],b['left'])<=-10+1e-3 or min(a['bottom'],b['bottom'])-max(a['top'],b['top'])<=-10+1e-3
    assert spread[2]==objects[2]
    page.locator('#btn-object-undo').click();assert read_recipe(page,tmp_path,'undo.json')['objects']==objects
