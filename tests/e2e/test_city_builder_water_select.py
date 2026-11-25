"""Drawn water is selectable in the city builder (1.0.1): a lake cut on blank ground is
picked with the Select tool, made a pond in the Inspector, dragged to a new place,
deleted and brought back with undo. Before, a click on it selected nothing."""
import pytest

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import open_builder, view_box

pytestmark = pytest.mark.e2e

INTENT = f'{BUILDER}.editor.intent'
SELECTED = f'{BUILDER}.editor.selection'


@pytest.mark.viewports('desktop', reason='drawing on the map; the phone layout is scanned inside the journey')
def test_a_drawn_lake_is_selected_changed_moved_deleted_and_undone(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    page.locator('#city-name').fill('Mere')
    page.locator('#city-population').fill('2000')
    page.get_by_role('button', name='Draw the ground first', exact=True).click()
    status(page, 'Draw the ground first')
    page.wait_for_function(f"{BUILDER}.editor.tool==='terrain'")
    _box, cx, cy = view_box(page)
    options = page.locator('#city-tool-options')

    options.get_by_role('button', name='Cut water', exact=True).click()
    options.get_by_role('button', name='Lake', exact=True).click()
    for dx, dy in ((-150, -120), (150, -120), (150, 120), (-150, 120)):
        page.mouse.click(cx + dx, cy + dy)
    page.keyboard.press('Enter')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    lake = page.evaluate(f'{INTENT}.terrainEdits[0]')
    assert lake['op'] == 'water' and lake['kind'] == 'lake'

    # The Select tool: a click inside the lake picks it.
    page.locator('[data-tool="select"]').click()
    page.mouse.click(cx + 40, cy + 30)
    page.wait_for_function(f"{SELECTED}?.kind==='terrainEdits'&&{SELECTED}.id==='{lake['id']}'")
    inspector = page.locator('#city-inspector')
    assert inspector.locator('h3').text_content() == 'Lake'
    assert page.locator('.city-ov-selected').count() == 1
    entry = inspector.locator(f'[data-ground-edit="{lake["id"]}"]')
    assert entry.get_attribute('aria-pressed') == 'true'
    page.screenshot(path=str(tmp_path / 'lake-selected.png'))

    # A pond instead: one terrain edit, on the ground at once.
    inspector.get_by_role('combobox', name='Water').select_option('pond')
    page.wait_for_function(f"{INTENT}.terrainEdits[0].kind==='pond'")
    page.wait_for_function(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.id==='{lake['id']}'&&b.kind==='pond')")
    assert inspector.locator('h3').text_content() == 'Pond'

    # Dragged 80 px east and 40 px south: every point moves by the same metres.
    mpp = page.evaluate(f'{BUILDER}.view.mpp')
    page.mouse.move(cx + 40, cy + 30)
    page.mouse.down()
    page.mouse.move(cx + 120, cy + 70, steps=10)
    page.mouse.up()
    page.wait_for_function(f"{INTENT}.terrainEdits[0].polygon[0][0]!=={lake['polygon'][0][0]}")
    moved = page.evaluate(f'{INTENT}.terrainEdits[0]')
    for a, b in zip(lake['polygon'], moved['polygon']):
        assert abs(b[0] - a[0] - 80 * mpp) < 1 and abs(b[1] - a[1] - 40 * mpp) < 1, (a, b, mpp)
    assert page.evaluate(f"{SELECTED}?.id") == lake['id']
    assert page.evaluate(f'{BUILDER}.history.list().map(e=>e.label)')[-2:] == ['Change the water', 'Move a terrain change']
    tiles_settled(page)
    page.screenshot(path=str(tmp_path / 'pond-moved.png'))

    # Delete, then undo: the moved pond comes back as it was.
    page.keyboard.press('Delete')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===0')
    page.keyboard.press('Control+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    assert page.evaluate(f'{INTENT}.terrainEdits[0]') == moved

    # The Inspector's list picks it by keyboard too, and Backspace deletes it.
    page.keyboard.press('Escape')
    page.wait_for_function(f'{SELECTED}===null')
    entry = inspector.locator(f'[data-ground-edit="{lake["id"]}"]')
    entry.focus()
    page.keyboard.press('Enter')
    page.wait_for_function(f"{SELECTED}?.id==='{lake['id']}'")
    assert page.evaluate('document.activeElement?.dataset?.groundEdit') == lake['id']
    assert scan(page) == [], format_rows(scan(page))
    page.set_viewport_size({'width': 390, 'height': 844})
    if page.locator('#city-inspection-panel').is_hidden():
        page.locator('#city-inspection-reopen').click()
    page.locator('#city-inspection-panel').wait_for()
    entry.scroll_into_view_if_needed()
    assert scan(page) == [], format_rows(scan(page))
    page.screenshot(path=str(tmp_path / 'pond-phone.png'))
    page.set_viewport_size({'width': 1440, 'height': 900})
    entry.focus()
    page.keyboard.press('Backspace')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===0')

    # On the planned city too: undo, generate, and a click on the pond picks it, not the
    # district or block round it.
    page.keyboard.press('Control+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    page.get_by_role('button', name='Generate city', exact=True).click()
    status(page, 'Planned ', timeout=180000)
    tiles_settled(page)
    page.keyboard.press('Escape')
    page.wait_for_function(f'{SELECTED}===null')
    box = page.locator('#city-view').bounding_box()
    x, y = page.evaluate(f"""() => {{
      // Near its west shore, which the city's view shows beside the town.
      const ring = {INTENT}.terrainEdits[0].polygon, xs = ring.map(p => p[0]), ys = ring.map(p => p[1]);
      const west = Math.min(...xs), east = Math.max(...xs);
      return {BUILDER}.view.toScreen([west + (east - west) * .1, (Math.min(...ys) + Math.max(...ys)) / 2]);
    }}""")
    page.mouse.click(box['x'] + x, box['y'] + y)
    page.wait_for_function(f"{SELECTED}?.kind==='terrainEdits'&&{SELECTED}.id==='{lake['id']}'")
    # The city names its water: the heading is the pond's name now, its kind still a pond.
    assert inspector.get_by_role('combobox', name='Water').input_value() == 'pond'
    page.screenshot(path=str(tmp_path / 'pond-planned.png'))
