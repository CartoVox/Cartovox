"""Layer controls persist across saves and portable file transfers."""
import json
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe, open_structures
from test_standalone_scene_flow import navigating, open_scene_sections

from conftest import reveal
pytestmark = pytest.mark.e2e


def inspector(page, name):
    page.get_by_role('tab', name=name, exact=True).click()


def test_layer_organizing_locks_visibility_undo_and_reload(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    page.locator('#btn-object-add').click()
    first = page.locator('#render-object-list').input_value()
    inspector(page, 'Look')
    page.locator('#render-object-x').fill('20'); page.locator('#btn-object-apply').click()
    inspector(page, 'Layers')
    page.locator('#btn-layer-add').click()
    roof = page.locator('#render-drawing-layer').input_value()
    page.locator('#render-layer-name').fill('Roofs')
    page.locator('#btn-layer-rename').click()
    page.locator('#render-layer-appearance').get_by_text('Layer appearance and mask', exact=True).click()
    page.locator('#render-layer-opacity').fill('0.65'); page.locator('#render-layer-opacity').press('Enter')
    page.locator('#render-layer-blend').select_option('multiply')
    inspector(page, 'Tool')
    page.locator('#btn-object-add').click()
    second = page.locator('#render-object-list').input_value()
    inspector(page, 'Look')
    page.locator('#render-object-x').fill('80'); page.locator('#btn-object-apply').click()
    canvas = page.locator('#render-object-canvas')
    assert page.evaluate('AtlasRenderObjects.debug.drawnIds()') == [first,second]
    assert page.evaluate('id => AtlasRenderObjects.debug.layerOf(id)', second) == roof
    # Opacity, blend and the mask are properties of the vector preview itself.
    roof_group = canvas.locator(f'[data-drawing-layer="{roof}"]')
    assert roof_group.get_attribute('opacity') == '0.65'
    assert 'mix-blend-mode:multiply' in roof_group.get_attribute('style')
    page.locator('#render-object-mode').select_option('layer-mask-erase')
    canvas.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    box = canvas.bounding_box(); assert box
    page.mouse.move(box['x'] + box['width'] * .45, box['y'] + box['height'] * .45)
    page.mouse.down(); page.mouse.move(box['x'] + box['width'] * .55, box['y'] + box['height'] * .55, steps=8); page.mouse.up()
    assert canvas.locator(f'[data-drawing-layer="{roof}"]').get_attribute('mask').startswith('url(#paint-layer-mask-')
    assert '1 / 32 mask strokes' in page.locator('#render-layer-mask-status').text_content()
    inspector(page, 'Layers')
    page.locator('#btn-layer-down').click()
    assert page.evaluate('AtlasRenderObjects.debug.drawnIds()') == [second,first]
    page.locator('#btn-object-undo').click()
    page.locator('#render-layer-visible').uncheck()
    assert page.evaluate('AtlasRenderObjects.debug.drawnIds()') == [first]
    inspector(page, 'Tool')
    page.locator('#btn-object-add').click()  # rejected without hidden surprise objects
    assert page.locator('#render-object-list option').count() == 2
    inspector(page, 'Layers')
    page.locator('#render-layer-visible').check()
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check()
    inspector(page, 'Look')
    assert page.locator('#render-object-x').is_disabled()
    assert page.locator('#render-object-lock').is_disabled()
    assert page.locator('#btn-object-copy').is_disabled()
    assert page.locator('#btn-layer-move').is_disabled()
    canvas.focus(); page.keyboard.press('ArrowRight')
    before = read_recipe(page,tmp_path)
    assert before['objects'][1]['x'] == 80 and not before['objects'][1]['locked']
    inspector(page, 'Layers')
    page.locator('#render-drawing-layer').select_option('base')
    page.locator('#render-object-mode').select_option('select')
    canvas.scroll_into_view_if_needed()
    x, y = canvas.evaluate('''(el, id) => {
        const v = el.viewBox.baseVal, x = .2*v.width, y = .5*v.height;
        if (AtlasRenderObjects.debug.objectsAt(x,y)[0] !== id) throw Error('Missing base stamp');
        const q = new DOMPoint(x,y).matrixTransform(el.getScreenCTM());
        return [q.x,q.y];
    }''', first)
    page.mouse.click(x, y)
    assert page.locator('#btn-layer-move').is_enabled()
    inspector(page, 'Look')
    assert page.locator('#render-object-x').is_enabled()
    inspector(page, 'Objects')
    page.locator('#render-object-list').select_option(second)
    inspector(page, 'Layers')
    page.locator('#render-drawing-layer').select_option(roof)
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').uncheck()
    page.locator('#render-drawing-layer').select_option('base')
    page.locator('#btn-layer-move').click()
    moved = read_recipe(page,tmp_path,'moved.json')
    assert all(o['layer'] == 'base' for o in moved['objects'])
    page.locator('#btn-object-undo').click()
    page.locator('#render-drawing-layer').select_option(roof)
    page.locator('#btn-layer-remove').click()
    assert page.locator('#render-drawing-layer option').count() == 1
    assert page.locator('#render-object-list option').count() == 2
    page.locator('#btn-object-undo').click()
    final = read_recipe(page,tmp_path,'final.json')
    assert final['objects'][1]['layer'] == roof
    assert final['object_layers'][1]['name'] == 'Roofs'
    assert final['object_layers'][1]['opacity'] == .65
    assert final['object_layers'][1]['blend'] == 'multiply'
    assert len(final['object_layers'][1]['masks']) == 1
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    with navigating(atlas_page): page.reload(wait_until='domcontentloaded')
    page.get_by_role('button',name='Open My scene',exact=True).click()
    page.wait_for_function("document.querySelectorAll('#render-object-list option').length===2")
    open_scene_sections(page)
    recovered = read_recipe(page,tmp_path,'recovered.json')
    assert recovered['object_layers'] == final['object_layers'] and recovered['objects'] == final['objects']


def test_layers_recipe_recovery_structure_and_compact_controls(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    inspector(page, 'Layers')
    page.locator('#btn-layer-add').click()
    layer = page.locator('#render-drawing-layer').input_value()
    inspector(page, 'Tool')
    page.locator('#btn-object-add').click()
    inspector(page, 'Layers')
    reveal(page,'#render-layer-locked');page.locator('#render-layer-locked').check()
    inspector(page, 'Arrange')
    open_structures(page)
    with page.expect_download() as download: page.locator('#btn-structure-export').click()
    path = tmp_path/'structure.json'; download.value.save_as(path)
    structure = json.loads(path.read_text())
    assert structure['objects'][0]['layer'] == 'base' and structure['objects'][0]['locked']
    inspector(page, 'Layers')
    page.locator('#render-drawing-layer').select_option('base')
    inspector(page, 'Arrange')
    page.locator('#render-structure-import').set_input_files(path)
    page.locator('#render-structure-status').get_by_text('Ready to place.',exact=False).wait_for()
    reveal(page,'#btn-structure-center');page.locator('#btn-structure-center').click()
    assert page.locator('#render-object-list option').count() == 2
    appearance = read_recipe(page,tmp_path)
    assert appearance['objects'][1]['layer'] == 'base'
    # Missing references must leave the current composition intact.
    recipe = json.loads((tmp_path/'recipe.json').read_text())
    recipe['settings']['appearance']['object_layers'] = [appearance['object_layers'][0]]
    bad = tmp_path/'bad.json'; bad.write_text(json.dumps(recipe))
    page.locator('#render-import-recipe').set_input_files(bad)
    page.locator('#render-recipe-status').get_by_text('missing layer',exact=False).wait_for()
    assert page.locator('#render-object-list option').count() == 2
    page.locator('#render-import-recipe').set_input_files(tmp_path/'recipe.json')
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.',exact=False).wait_for()
    restored = read_recipe(page,tmp_path,'restored.json')
    assert restored['object_layers'] == appearance['object_layers']
    inspector(page, 'Layers')
    page.locator('#render-drawing-layer').select_option(layer)
    assert page.locator('#render-layer-locked').is_checked()
    controls = page.locator('.render-drawing-layers'); controls.scroll_into_view_if_needed()
    assert controls.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.locator('#render-layer-appearance').get_by_text('Layer appearance and mask', exact=True).click()
    # The blend's own options say what they do now ("Multiply — darken"),
    # so its spoken help was cut (Delta V5). What must hold is that no
    # control here points a screen reader at a description that is gone.
    dangling = controls.evaluate("""el=>[...el.querySelectorAll('[aria-describedby]')].flatMap(node=>
      node.getAttribute('aria-describedby').split(/\\s+/).filter(id=>id&&!document.getElementById(id)).map(id=>node.id+' -> '+id))""")
    assert not dangling, dangling
    overflow = controls.evaluate("""el=>[...el.querySelectorAll('*')].map(node=>({id:node.id,tag:node.tagName,width:Math.round(node.getBoundingClientRect().width),scroll:node.scrollWidth,client:node.clientWidth})).filter(row=>row.scroll>row.client+1)""")
    assert not overflow, overflow
    assert controls.locator('xpath=ancestor::*[@data-scene-inspector-panel]').evaluate('el=>el.scrollLeft===0')
    scrolled = controls.evaluate("""el=>{const rows=[];for(let node=el;node;node=node.parentElement)if(node.scrollLeft)rows.push({id:node.id,tag:node.tagName,left:node.scrollLeft,scroll:node.scrollWidth,client:node.clientWidth});return rows}""")
    assert not scrolled, scrolled
    assert page.evaluate('window.scrollX===0')
    page.screenshot(path=str(tmp_path/'drawing-layers.png'))
