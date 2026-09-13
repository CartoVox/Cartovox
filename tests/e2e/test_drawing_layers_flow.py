"""Layer controls persist across saves and portable file transfers."""
import json
import pytest
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe, open_structures
from test_standalone_scene_flow import navigating, open_scene_sections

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
    inspector(page, 'Tool')
    page.locator('#btn-object-add').click()
    second = page.locator('#render-object-list').input_value()
    inspector(page, 'Look')
    page.locator('#render-object-x').fill('80'); page.locator('#btn-object-apply').click()
    canvas = page.locator('#render-object-canvas')
    assert canvas.locator('[data-object-id]').evaluate_all('els=>els.map(e=>e.dataset.objectId)') == [first,second]
    inspector(page, 'Layers')
    page.locator('#btn-layer-down').click()
    assert canvas.locator('[data-object-id]').evaluate_all('els=>els.map(e=>e.dataset.objectId)') == [second,first]
    page.locator('#btn-object-undo').click()
    page.locator('#render-layer-visible').uncheck()
    assert canvas.locator('[data-object-id]').count() == 1
    inspector(page, 'Tool')
    page.locator('#btn-object-add').click()  # rejected without hidden surprise objects
    assert page.locator('#render-object-list option').count() == 2
    inspector(page, 'Layers')
    page.locator('#render-layer-visible').check()
    page.locator('#render-layer-locked').check()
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
    canvas.locator(f'[data-object-id="{first}"] rect').last.click()
    assert page.locator('#btn-layer-move').is_enabled()
    inspector(page, 'Look')
    assert page.locator('#render-object-x').is_enabled()
    inspector(page, 'Objects')
    page.locator('#render-object-list').select_option(second)
    inspector(page, 'Layers')
    page.locator('#render-drawing-layer').select_option(roof)
    page.locator('#render-layer-locked').uncheck()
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
    page.locator('#btn-map-document-save').click()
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
    page.locator('#render-layer-locked').check()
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
    page.locator('#btn-structure-center').click()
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
    page.screenshot(path=str(tmp_path/'drawing-layers.png'))
