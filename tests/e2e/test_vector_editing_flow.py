"""Shear, the layer tree, clipping masks and reference-line snapping, in a real scene."""
import io
import json
import math

import numpy as np
import pytest
from PIL import Image, ImageDraw
from playwright.sync_api import expect

from test_art_capacity_flow import open_scene
from test_map_objects import item, png_asset
from test_map_structures_flow import read_recipe
from world import map_objects

from conftest import reveal
pytestmark = pytest.mark.e2e


def load(atlas_page, tmp_path, objects, **appearance):
    page = open_scene(atlas_page)
    path = tmp_path / 'vector.json'
    path.write_text(json.dumps(dict(format='atlas-cartography-recipe', version=1, name='Vector', settings=dict(
        base='full', layers=['scene', 'objects'], appearance=dict(objects=objects, assets=[png_asset()],
                                                                    scene=dict(space='local', canvas='square'), **appearance)))))
    page.locator('#render-import-recipe').set_input_files(path)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.', exact=False).wait_for()
    page.locator('#render-object-mode').select_option('select')
    return page


def choose(page, identifier):
    reveal(page, '#render-object-list')
    page.locator('#render-object-list').select_option(identifier)


def centre(box):
    return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2


def test_a_sheared_drawing_keeps_its_vertices_under_the_pointer(atlas_page, tmp_path):
    field = item(id='field', kind='polygon', name='Field', points=[[-1, -1], [1, -1], [1, 1], [-1, 1]],
                 x=45, y=50, size=14, angle=15, fill='#88aa55')
    page = load(atlas_page, tmp_path, [field])
    choose(page, 'field')
    reveal(page, '#render-object-shear_x')
    page.locator('#render-object-shear_x').fill('30')
    page.locator('#render-object-shear_y').fill('-10')
    reveal(page, '#btn-object-apply')
    page.locator('#btn-object-apply').click()
    stage = page.locator('#render-object-canvas')
    drawn = stage.locator('[data-object-id=field] g[transform]').first
    expect(drawn).to_have_attribute('transform', 'translate(450 500) rotate(15) skewX(30) skewY(-10) scale(70 70)')
    # A slanted object keeps its corner and rotation handles; its sides are not the frame's.
    expect(page.locator('[data-transform-handle]')).to_have_count(5)
    expect(page.locator('#render-side-handle-help')).to_contain_text('sheared object')
    saved = read_recipe(page, tmp_path)['objects'][0]
    assert saved['shear_x'] == 30 and saved['shear_y'] == -10
    # The dragged vertex ends exactly where the pointer lets go: the editor's
    # inverse is the inverse of what it draws.
    page.locator('#render-object-mode').select_option('vertices')
    stage.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    x, y = centre(stage.locator('[data-vertex="2"]').bounding_box())
    cx, cy = centre(stage.locator('[data-object-id=field] rect').bounding_box())
    tx, ty = x + (cx - x) * .4, y + (cy - y) * .4
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(tx, ty, steps=6)
    page.mouse.up()
    ax, ay = centre(stage.locator('[data-vertex="2"]').bounding_box())
    assert abs(ax - tx) < 1.5 and abs(ay - ty) < 1.5
    moved = read_recipe(page, tmp_path, 'moved.json')['objects'][0]
    height = 1000
    on_sheet = map_objects.transform_points(moved, moved['points'], 1000, height)
    box = stage.bounding_box()
    assert math.isclose(on_sheet[2][0], (tx - box['x']) / box['width'] * 1000, abs_tol=2)
    reveal(page, '#btn-object-undo')
    page.locator('#btn-object-undo').click()
    page.locator('#btn-object-undo').click()
    assert read_recipe(page, tmp_path, 'undone.json')['objects'][0]['shear_x'] == 0


def tree_keys(page):
    return page.locator('#render-layer-tree [data-tree-key]').evaluate_all('rows=>rows.map(r=>r.dataset.treeKey)')


def drop(page, source, target, where='inside'):
    """A drag in the tree, as the browser sends it: start, hover, release."""
    transfer = page.evaluate_handle('()=>new DataTransfer()')
    rows = page.locator('#render-layer-tree')
    rows.locator(f'[data-tree-key="{source}"]').dispatch_event('dragstart', {'dataTransfer': transfer})
    row = rows.locator(f'[data-tree-key="{target}"]')
    box = row.bounding_box()
    y = box['y'] + box['height'] * {'above': .1, 'inside': .5, 'below': .9}[where]
    for kind in ('dragover', 'drop'):
        row.dispatch_event(kind, {'dataTransfer': transfer, 'clientX': box['x'] + 10, 'clientY': y})


def test_the_layer_tree_restacks_regroups_and_moves_between_layers(atlas_page, tmp_path):
    objects = [item(id='a', name='Table top', kind='rectangle', x=30, y=40, size=6, group='table', group_names=['Table']),
               item(id='b', name='Table leg', kind='rectangle', x=40, y=40, size=6, group='table', group_names=['Table']),
               item(id='c', name='Chair', kind='rectangle', x=60, y=60, size=6),
               item(id='d', name='Roof', kind='rectangle', x=70, y=30, size=6, layer='roofs')]
    layers = [dict(map_objects.LAYER_DEFAULT), {**map_objects.LAYER_DEFAULT, 'id': 'roofs', 'name': 'Roofs'}]
    page = load(atlas_page, tmp_path, objects, object_layers=layers)
    reveal(page, '#render-layer-tree')
    page.wait_for_function("document.querySelectorAll('#render-layer-tree [data-tree-key]').length>0")
    assert tree_keys(page) == ['layer:roofs', 'object:d', 'layer:base', 'object:c', 'group:base:table',
                               'object:b', 'object:a']
    # Onto a group: the chair joins the table, on top of it.
    drop(page, 'object:c', 'group:base:table')
    expect(page.locator('#render-layer-tree-status')).to_contain_text('Chair moved into Table')
    saved = read_recipe(page, tmp_path)
    chair = next(o for o in saved['objects'] if o['id'] == 'c')
    assert chair['group'] == 'table' and chair['group_names'] == ['Table']
    assert [o['id'] for o in saved['objects']] == ['a', 'b', 'c', 'd']
    reveal(page, '#btn-object-undo')
    page.locator('#btn-object-undo').click()
    reveal(page, '#render-layer-tree')
    assert tree_keys(page)[3] == 'object:c'
    # Alt and an arrow move the focused row one place among its neighbours.
    row = page.locator('#render-layer-tree [data-tree-key="object:b"]')
    row.focus()
    row.press('Alt+ArrowDown')
    expect(page.locator('#render-layer-tree-status')).to_contain_text('Table leg moved down')
    assert [o['id'] for o in read_recipe(page, tmp_path, 'nudged.json')['objects']] == ['b', 'a', 'c', 'd']
    # An empty group waits in its layer until something is dropped into it.
    reveal(page, '#render-tree-group-name')
    page.locator('#render-layer-tree [data-tree-key="layer:base"]').click()
    page.locator('#render-tree-group-name').fill('Yard')
    page.locator('#btn-tree-group-add').click()
    expect(page.locator('#render-layer-tree-status')).to_contain_text('Yard added to Base')
    empty = read_recipe(page, tmp_path, 'empty.json')['object_groups']
    (yard, record), = empty.items()
    assert record == {'visible': True, 'locked': False, 'name': 'Yard', 'parents': [], 'layer': 'base'}
    drop(page, 'object:c', f'group:base:{yard}')
    filled = read_recipe(page, tmp_path, 'filled.json')
    chair = next(o for o in filled['objects'] if o['id'] == 'c')
    assert chair['group'] == yard and chair['group_names'] == ['Yard'] and filled['object_groups'] == {}
    # Onto another layer: the chair goes to the top of Roofs, out of any group.
    drop(page, 'object:c', 'layer:roofs')
    moved = next(o for o in read_recipe(page, tmp_path, 'layer.json')['objects'] if o['id'] == 'c')
    assert moved['layer'] == 'roofs' and moved['group'] == ''
    # A layer dragged below another changes the layer order.
    drop(page, 'layer:roofs', 'layer:base', 'below')
    assert [layer['id'] for layer in read_recipe(page, tmp_path, 'order.json')['object_layers']] == ['roofs', 'base']
    assert tree_keys(page)[0] == 'layer:base'


def test_saved_masks_clip_objects_and_groups_and_are_reused(atlas_page, tmp_path):
    objects = [item(id='floor', name='Floor', kind='rectangle', x=50, y=50, size=40, fill='#aa8866'),
               item(id='lens', name='Lens', kind='ellipse', x=50, y=50, size=15),
               item(id='a', name='Table top', kind='rectangle', x=40, y=50, size=6, group='table'),
               item(id='b', name='Table leg', kind='rectangle', x=60, y=50, size=6, group='table')]
    page = load(atlas_page, tmp_path, objects)
    stage = page.locator('#render-object-canvas')
    choose(page, 'lens')
    reveal(page, '#btn-clip-save')
    page.locator('#render-clip-name').fill('Lens window')
    page.locator('#btn-clip-save').click()
    expect(page.locator('#render-clip-status')).to_contain_text('Lens window saved from Lens')
    mask = read_recipe(page, tmp_path)['clip_masks'][0]
    assert mask['name'] == 'Lens window' and len(mask['points']) == 64
    choose(page, 'floor')
    reveal(page, '#btn-clip-objects')
    page.locator('#btn-clip-objects').click()
    expect(page.locator('#render-clip-status')).to_contain_text('1 object cut to Lens window')
    expect(stage.locator(f'clipPath#editor-clip-{mask["id"]}')).to_have_count(1)
    expect(stage.locator(f'[data-object-id=floor] g[clip-path="url(#editor-clip-{mask["id"]})"]')).to_have_count(1)
    # One mask, reused: the table group is cut to it as one picture.
    choose(page, 'a')
    reveal(page, '#btn-clip-group')
    page.locator('#btn-clip-group').click()
    expect(stage.locator(f'[data-composite-group=table][clip-path="url(#editor-clip-{mask["id"]})"]')).to_have_count(1)
    reveal(page, '#render-clip-outline')
    page.locator('#render-clip-outline').check()
    expect(stage.locator('[data-clip-outline]')).to_have_count(1)
    saved = read_recipe(page, tmp_path, 'clipped.json')
    assert next(o for o in saved['objects'] if o['id'] == 'floor')['clip'] == mask['id']
    assert saved['object_groups'] == {'table': {'visible': True, 'locked': False, 'clip': mask['id']}}
    expect(page.locator('#render-clip-mask option')).to_have_text(['Lens window · clips 2'])
    # Deleting the mask draws everything whole again; Undo brings it all back.
    reveal(page, '#btn-clip-delete')
    page.locator('#btn-clip-delete').click()
    expect(page.locator('#render-clip-status')).to_contain_text('2 clipped items are drawn whole again')
    whole = read_recipe(page, tmp_path, 'whole.json')
    assert whole['clip_masks'] == [] and all(o['clip'] == '' for o in whole['objects']) and whole['object_groups'] == {}
    expect(stage.locator('clipPath')).to_have_count(0)
    reveal(page, '#btn-object-undo')
    page.locator('#btn-object-undo').click()
    assert read_recipe(page, tmp_path, 'back.json') == saved


def line_png(path):
    image = Image.new('RGB', (400, 200), 'white')
    ImageDraw.Draw(image).rectangle((199, 0, 200, 199), fill='black')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    path.write_bytes(buffer.getvalue())
    return path


def test_drawing_points_and_vertices_settle_on_the_reference_maps_lines(atlas_page, tmp_path):
    page = load(atlas_page, tmp_path, [])
    reveal(page, '#render-reference-import')
    page.locator('#render-reference-import').set_input_files(line_png(tmp_path / 'line.png'))
    expect(page.locator('#render-reference-status')).to_contain_text('Reference imported')
    reveal(page, '#render-object-reference-snap')
    page.locator('#render-object-reference-snap').check()
    expect(page.locator('#render-art-snap-status')).to_contain_text('Reference lines ready')
    stage = page.locator('#render-object-canvas')
    stage.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    box = stage.bounding_box()
    # The line runs down the middle of the sheet (the reference is fitted to it).
    reach = 6000 / box['width']
    to_screen = lambda sx, sy: {'x': sx * box['width'] / 1000, 'y': sy * box['height'] / 1000}
    page.locator('#render-object-mode').select_option('polygon')
    for sy in (300, 500, 700):
        stage.click(position=to_screen(500 + reach * .7, sy))
    # Alt places a point freely, off the line.
    stage.click(position=to_screen(560, 600), modifiers=['Alt'])
    page.locator('#btn-object-finish').click()
    drawing = read_recipe(page, tmp_path)['objects'][0]
    points = map_objects.transform_points(drawing, drawing['points'], 1000, 1000)
    assert np.all(np.abs(points[:3, 0] - 500) <= 4), points
    # Within a screen pixel of where it was clicked (a pixel is several sheet units on a phone).
    assert abs(points[3, 0] - 560) < 1000 / box['width'] + 1
    # A dragged vertex settles on the line too.
    page.locator('#render-object-mode').select_option('vertices')
    stage.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
    box = stage.bounding_box()
    x, y = centre(stage.locator('[data-vertex="3"]').bounding_box())
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(box['x'] + (500 - reach * .6) * box['width'] / 1000, y, steps=6)
    expect(page.locator('#render-art-snap-status')).to_contain_text('On a line of the reference map')
    page.mouse.up()
    drawing = read_recipe(page, tmp_path, 'vertex.json')['objects'][0]
    points = map_objects.transform_points(drawing, drawing['points'], 1000, 1000)
    assert abs(points[3, 0] - 500) <= 4, points
