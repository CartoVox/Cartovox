"""A grass area is drawn with its own tiling texture, a light stops at the
walls, and deleting a door by hand closes its wall again."""
import io
import shutil

import numpy as np
import pytest
from PIL import Image

from test_standalone_scene_flow import navigating

pytestmark = pytest.mark.e2e


def test_textured_area_walled_light_and_a_deleted_door(atlas_page):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    canvas = page.locator('#render-object-canvas')
    columns = int(page.locator('#render-scene-columns').input_value())

    def at(c, r):
        # Read afresh: choosing a tool can move the canvas on a small screen.
        box = canvas.bounding_box()
        cell = box['width'] / columns
        return box['x'] + c * cell, box['y'] + r * cell

    def tool(key, mode):
        canvas.focus()
        page.keyboard.press(key)
        page.wait_for_function(f"document.getElementById('render-object-mode').value === '{mode}'")
        canvas.scroll_into_view_if_needed()

    objects = "parseInt(document.getElementById('render-object-count').textContent)"
    walls = ("[...document.getElementById('render-object-list').options]"
             ".filter(o => o.textContent.includes('Room wall')).length")

    # Two rooms side by side, a wall between them.
    tool('r', 'room')
    for c0, r0, c1, r1 in ((2, 2, 6, 6), (7, 2, 10, 6)):
        count = page.evaluate(objects)
        page.mouse.move(*at(c0 + .5, r0 + .5))
        page.mouse.down()
        page.mouse.move(*at(c1 + .5, r1 + .5), steps=4)
        page.mouse.up()
        page.wait_for_function(f"{objects} > {count}")
    closed = page.evaluate(walls)
    page.mouse.click(*at(7, 4.5))
    page.wait_for_function("document.getElementById('render-recipe-status').textContent.startsWith('Door added')")
    page.wait_for_function(f"{walls} > {closed}")

    # A grass area: it is filled with the grass texture, tiled on the grid.
    tool('a', 'polygon')
    page.locator('#render-area-kind').select_option('grass')
    canvas.scroll_into_view_if_needed()
    for point in ((12, 2), (16, 2), (16, 6), (12, 6)):
        page.mouse.click(*at(*point))
    count = page.evaluate(objects)
    # The tool drawer folds away while drawing on smaller screens.
    finish = page.locator('#btn-object-finish')
    if finish.is_visible():
        finish.click()
    else:
        page.keyboard.press('Enter')
    page.wait_for_function(f"{objects} > {count}")
    pattern = page.locator('#render-object-canvas pattern[id^="object-texture-"]').first
    # Four distinct courses per tile. Each still spans two grid squares.
    assert float(pattern.get_attribute('width')) == pytest.approx(4 * 2 * 1000 / columns, rel=1e-3)
    assert pattern.get_attribute('patternTransform').startswith('matrix(')

    # Sample inside cells only. Grid lines, selection and the outline
    # still have contrast even if WebKit has flattened the entire fill.
    green = np.asarray(Image.open(io.BytesIO(canvas.screenshot(scale="css"))))[:, :, 1].astype(float)
    cell = green.shape[1] / columns
    patches = [green[round((y+.25)*cell):round((y+.75)*cell),
                     round((x+.25)*cell):round((x+.75)*cell)]
               for y in range(2, 6) for x in range(12, 16)]
    grain = np.concatenate([np.diff(patch, axis=1).ravel() for patch in patches])
    assert np.mean(np.abs(grain)) > .5, "Grass lost its blades between the grid lines"

    # A light in the first room is cut to what it can see.
    page.locator('#render-lighting-enabled').evaluate("el => { el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true})); }")
    page.wait_for_function("document.querySelector('[data-scene-lighting]')")
    page.locator('#btn-light-add').evaluate('el => el.click()')
    page.wait_for_function("!document.getElementById('render-light-x').disabled")
    height = page.evaluate("document.querySelector('#render-object-canvas').viewBox.baseVal.height")
    page.evaluate("""([x, y]) => {
      document.getElementById('render-light-x').value = x;
      document.getElementById('render-light-y').value = y;
      document.getElementById('btn-light-apply').click();
    }""", [4.5 * 100 / columns, 4.5 * (1000 / columns) / height * 100])
    page.wait_for_function("document.querySelector('[data-scene-lighting] circle[clip-path]')")

    # The door deleted by hand: its wall closes again.
    door = page.evaluate("[...document.getElementById('render-object-list').options].findIndex(o => o.textContent.includes('Door'))")
    assert door >= 0
    page.locator('#render-object-list').evaluate("""(list, index) => {
      list.selectedIndex = index;
      list.dispatchEvent(new Event('change', {bubbles: true}));
    }""", door)
    opened = page.evaluate(walls)
    canvas.focus()
    # Moved off the wall by hand, the door leaves no gap behind it; Undo
    # puts it back with its opening.
    page.keyboard.press('Shift+ArrowRight')
    page.wait_for_function(f"{walls} === {closed}")
    page.locator('#btn-object-undo').click()
    page.wait_for_function(f"{walls} === {opened}")
    # Deleted by hand, the same.
    canvas.focus()
    page.keyboard.press('Delete')
    page.wait_for_function(f"{walls} === {closed}")

    # A dungeon from a sentence, in place of the rooms; again, in place of that.
    tool('r', 'room')
    page.locator('#render-dungeon-brief').fill('a flooded crypt of four rooms')
    page.locator('#btn-dungeon-generate').click()
    page.wait_for_function("document.getElementById('render-recipe-status').textContent.startsWith('Laid 4 rooms: crypt')")
    names = "[...document.getElementById('render-object-list').options].map(o => o.textContent)"
    first = page.evaluate(names)
    assert sum('Shallow water' in name for name in first) == 2
    assert any('Sarcophagus' in name for name in first)
    # The water stays square inside its room: a shallows area is smoothed
    # into curves, which bulged past the walls (CS-3).
    water = page.evaluate("""() => window.CartoVoxSceneStudio.payload().appearance.objects
      .filter(o => o.name === 'Shallow water').map(o => ({curved: (o.handles || []).some(Boolean), width: o.width}))""")
    assert water and not any(item['curved'] for item in water), water
    # A list of rooms is laid whole, and what is not acted on is said.
    page.locator('#render-dungeon-brief').fill('a ruined dwarven mine with a forge, barracks and a throne room')
    page.locator('#btn-dungeon-generate').click()
    page.wait_for_function("document.getElementById('render-recipe-status').textContent.startsWith('Laid 4 rooms: mine gallery, forge, guard room, throne room.')")
    assert page.locator('#render-recipe-status').text_content().endswith('Not acted on: dwarven.')
    page.locator('#render-dungeon-brief').fill('a flooded crypt of four rooms')
    page.locator('#btn-dungeon-generate').click()
    page.wait_for_function(f"{names}.length !== {len(first)} || {names}.join() !== {first!r}.join()")
    assert sum('Shallow water' in name for name in page.evaluate(names)) == 2
