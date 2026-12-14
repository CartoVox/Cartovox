"""The room tool lays rooms and their walls on the grid, puts a door in a
wall, furnishes a room for its use, and the tabletop export reads it all."""
import json
import shutil

import pytest

from conftest import reveal
from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def test_rooms_doors_and_furniture_reach_the_universal_vtt_export(atlas_page, tmp_path):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    canvas = page.locator('#render-object-canvas')
    canvas.focus()
    page.keyboard.press('r')
    page.wait_for_function("document.getElementById('render-object-mode').value === 'room'")
    page.locator('#render-room-use').select_option('library')
    canvas.scroll_into_view_if_needed()
    columns = int(page.locator('#render-scene-columns').input_value())

    def at(c, r):
        # Quick start leaves once the first room exists. The grid moves up.
        box = canvas.bounding_box()
        cell = box['width'] / columns
        return box['x'] + c * cell, box['y'] + r * cell

    def lay(c0, r0, c1, r1):
        page.mouse.move(*at(c0 + .5, r0 + .5))
        page.mouse.down()
        page.mouse.move(*at(c1 + .5, r1 + .5), steps=4)
        page.mouse.up()

    objects = "parseInt(document.getElementById('render-object-count').textContent)"
    # A second drag can finish before the first furnishing request returns.
    # Hold the library reply while the author draws a bedroom next door.
    held = []
    page.route('**/api/scenes/floorplan', lambda route: held.append(route), times=1)
    with page.expect_request('**/api/scenes/floorplan'):
        lay(2, 2, 9, 7)
    page.locator('#render-room-use').select_option('bedroom')
    lay(12, 2, 16, 5)
    held[0].continue_()
    kinds = "CartoVoxSceneStudio.payload().appearance.objects.map(o => o.kind)"
    page.wait_for_function(f"{kinds}.includes('bed') && {kinds}.includes('bookshelf')", timeout=5000)
    page.locator('#btn-object-undo').click()
    page.wait_for_function(f"!{kinds}.includes('bed') && {kinds}.includes('bookshelf')")
    # A floor, its walls and the library's shelves.
    page.wait_for_function(f"{objects} > 3")
    furnished = page.evaluate(objects)
    page.locator('#render-room-use').select_option('')
    lay(10, 4, 14, 5)  # a corridor beside it: a room of its own, walled off
    page.wait_for_function(f"{objects} > {furnished}")
    walled = page.evaluate(objects)
    page.mouse.click(*at(10, 4.5))  # the shared wall takes a door
    page.wait_for_function("document.getElementById('render-recipe-status').textContent.startsWith('Door added')")
    # A drag along the room's lower wall puts a door in each side it passes;
    # Undo takes the four back, and the shared wall keeps its one.
    doored = page.evaluate(objects)
    page.mouse.move(*at(3.2, 8))
    page.mouse.down()
    page.mouse.move(*at(6.8, 8), steps=6)
    page.mouse.up()
    page.wait_for_function("document.getElementById('render-recipe-status').textContent"
                           ".startsWith('4 doors added along the wall')")
    page.locator('#btn-object-undo').click()
    page.wait_for_function(f"{objects} === {doored}")
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) b.click(); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    reveal(page, '#scene-vtt')
    if not page.locator('#scene-vtt').evaluate('el => el.open'):
        page.locator('#scene-vtt > summary').click()
    with page.expect_download(timeout=60_000) as download:
        page.locator('#scene-vtt-dd2vtt').click()
    target = tmp_path / download.value.suggested_filename
    download.value.save_as(target)
    document = json.loads(target.read_text())
    assert len(document['portals']) == 1
    assert len(document['line_of_sight']) >= 2
    # Undo takes the door out again: the walls are as they were.
    page.locator('#btn-object-undo').click()
    page.wait_for_function(f"{objects} === {walled}")
    assert walled > furnished
