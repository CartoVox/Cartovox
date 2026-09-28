"""A room drawn in plan, seen in isometric, followed through an edit and exported.

The journey an author takes: draw walls with a height, put a door in them and
furniture inside, switch the view to isometric, and export a PNG. Along the way
it proves the view only reads the document: the saved scene and its recipe are
byte-identical before and after the isometric view is used.
"""
import hashlib
import io

import pytest
from PIL import Image

from conftest import reveal
from test_art_capacity_flow import open_scene
from test_map_structures_flow import read_recipe, open_structures

pytestmark = pytest.mark.e2e


def add(page, kind, fields, no_fill=False):
    """Place a stamp or shape and give it exact properties, as an author would."""
    page.locator('[data-scene-mode="place"]').click()
    page.locator('#render-object-kind').select_option(kind)
    reveal(page, '#btn-object-add')
    page.locator('#btn-object-add').click()
    reveal(page, '#render-object-name')
    for key, value in fields.items():
        page.locator(f'#render-object-{key}').fill(str(value))
    if no_fill:
        page.locator('#render-object-no-fill').check()
    page.locator('#btn-object-apply').click()


def saved_scene(atlas_page):
    root = atlas_page.server.data_root / 'scenes'
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob('*')) if path.is_file()}


def save(page):
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")


def drawn(page, action=None):
    """Do something, then wait for the isometric picture drawn after it.

    Returns the number of pieces in that picture."""
    before = page.locator('#scene-iso-canvas').get_attribute('data-draws') or '0'
    if action:
        action()
    page.wait_for_function(
        "prev => { const c = document.querySelector('#scene-iso-canvas');"
        " return document.querySelector('#scene-iso-status').textContent.startsWith('Drawn')"
        " && Number(c.dataset.draws || 0) > prev; }", arg=int(before), timeout=20000)
    return int(page.locator('#scene-iso-canvas').get_attribute('data-pieces'))


def test_room_with_door_and_furniture_in_isometric_follows_edits_and_exports(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    # A 20 x 28 ft room of 10 ft walls: an outline with no fill stands as walls.
    add(page, 'rectangle', {'name': 'Walls', 'x': 50, 'y': 50, 'size': 20, 'aspect': 1.4, 'width': 8, 'height': 10},
        no_fill=True)
    # A door in the south wall: its leaf lies on the wall line at y = 60%.
    add(page, 'door', {'name': 'Front door', 'x': 50, 'y': 60 - 0.89 * 1.2, 'size': 1.2})
    add(page, 'rectangle', {'name': 'Table', 'x': 42, 'y': 46, 'size': 3, 'aspect': 1.6})
    add(page, 'rectangle', {'name': 'Chest', 'x': 60, 'y': 54, 'size': 1.4, 'aspect': 1.5})
    # And a piece from the interiors kit, which is many flat parts in plan.
    open_structures(page)
    if not page.locator('#render-kit-panel').evaluate('el=>el.open'):
        page.get_by_text('Original artwork kits', exact=True).click()
    page.locator('#render-kit-collection').select_option('interiors')
    page.get_by_role('button', name='Load Linen bed', exact=True).click()
    page.locator('#render-structure-scale').fill('45')
    reveal(page, '#btn-structure-center')
    page.locator('#btn-structure-center').click()
    save(page)

    before_doc, before_recipe = saved_scene(atlas_page), read_recipe(page, tmp_path, 'before.json')
    assert page.locator('#scene-iso').is_hidden()

    pieces = drawn(page, lambda: page.locator('#scene-view-both').check())
    status = page.locator('#scene-iso-status').inner_text()
    assert '1 door' in status and '1 wall' in status and 'kit piece' in status, status
    assert page.locator('#render-object-viewport').is_visible()
    # The door cut its wall: four sides, one of them in two, plus the lintel.
    assert pieces >= 8
    corner = page.locator('#scene-iso-corner').inner_text()
    assert corner.startswith('Seen from the ')
    page.locator('.scene-canvas-column').screenshot(path=str(tmp_path / 'plan-and-isometric.png'))

    page.locator('#scene-view-iso').check()
    assert page.locator('#render-object-viewport').is_hidden()
    page.locator('#scene-iso-turn-right').click()
    page.wait_for_function("c => document.querySelector('#scene-iso-corner').textContent !== c", arg=corner)
    drawn(page, lambda: page.locator('#scene-iso-cutaway').select_option('full'))
    page.locator('#scene-iso').screenshot(path=str(tmp_path / 'isometric.png'))

    page.locator('#scene-iso-size').select_option('4096')
    with page.expect_download() as download:
        page.locator('#scene-iso-export').click()
    path = tmp_path / download.value.suggested_filename
    download.value.save_as(path)
    assert path.name == 'My scene isometric 4096px.png'
    picture = Image.open(io.BytesIO(path.read_bytes()))
    assert max(picture.size) == 4096
    assert picture.getextrema()[0][0] < picture.getextrema()[0][1] - 100, 'the export is not blank'
    assert page.locator('#scene-iso-export-status').inner_text().startswith('Exported 4,096')

    # Using the view changed nothing: the same recipe, the same saved files.
    save(page)
    assert read_recipe(page, tmp_path, 'after.json') == before_recipe
    assert saved_scene(atlas_page) == before_doc

    # And it follows the plan: a new piece of furniture appears without asking.
    pieces = drawn(page, lambda: page.locator('#scene-view-both').check())
    # "Add" places a plain rectangle, which is paint on the floor; naming it
    # Barrel is what stands it up, and the picture follows each step.
    add(page, 'rectangle', {'name': 'Barrel', 'x': 42, 'y': 55, 'size': 1})
    page.wait_for_function("n => Number(document.querySelector('#scene-iso-canvas').dataset.pieces) === n",
                           arg=pieces + 1, timeout=20000)
    page.locator('#scene-view-plan').check()
    assert page.locator('#scene-iso').is_hidden()
