"""Paint with a pen, scatter trees, undo, save, reload and export the same painting."""
from contextlib import contextmanager
import json

import numpy as np
import pytest
from PIL import Image
from test_cartography_flow import _open_render

from conftest import open_object_panel, open_section
pytestmark = pytest.mark.e2e

PEN = """([points, pressures]) => {
  const el = document.querySelector('#render-object-canvas'), box = el.getBoundingClientRect();
  const at = (i, type) => new PointerEvent(type, {bubbles: true, cancelable: true, pointerId: 41, pointerType: 'pen',
    isPrimary: true, button: type === 'pointermove' ? -1 : 0, buttons: type === 'pointerup' ? 0 : 1, pressure: pressures[i],
    clientX: box.left + box.width * points[i][0], clientY: box.top + box.height * points[i][1]});
  el.dispatchEvent(at(0, 'pointerdown'));
  for (let i = 1; i < points.length; i++) el.dispatchEvent(at(i, 'pointermove'));
  el.dispatchEvent(at(points.length - 1, 'pointerup'));
}"""

#: Coverage of the painting on a coarse grid, from the editor's own canvas.
EDITOR_GRID = """([columns, rows]) => {
  const el = document.querySelector('[data-paint-canvas="base"]');
  const data = el.getContext('2d').getImageData(0, 0, el.width, el.height).data, grid = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < columns; c++) {
    let best = 0;
    const y0 = Math.floor(r * el.height / rows), y1 = Math.floor((r + 1) * el.height / rows);
    const x0 = Math.floor(c * el.width / columns), x1 = Math.floor((c + 1) * el.width / columns);
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) best = Math.max(best, data[(y * el.width + x) * 4 + 3]);
    grid.push(best);
  }
  return grid;
}"""


def _grid(alpha, columns, rows):
    height, width = alpha.shape
    return np.array([[alpha[r * height // rows:(r + 1) * height // rows, c * width // columns:(c + 1) * width // columns].max()
                      for c in range(columns)] for r in range(rows)])


@contextmanager
def _document(page):
    """Reach Undo, Redo and Save, then fold them away again.

    Since 0.9.8 they sit in Render Studio's closed "Map document & saved versions"
    disclosure. On a narrow screen the open disclosure leaves the task below it a
    sliver, so an author opens it to undo or save and closes it to draw on.
    """
    summary = page.locator('summary').filter(has_text='Map document & saved versions').first
    was_open = summary.evaluate('el => el.parentElement.open')
    open_section(page, summary)
    yield
    if not was_open and summary.evaluate('el => el.parentElement.open'):
        summary.click()


def _painting(page, tmp_path, name):
    # Recipes sit in Render Studio's Look task (0.9.8); come back to the task the author was in.
    task = page.locator('#render-studio [role="tab"][aria-selected="true"]').get_attribute('id')
    page.get_by_role('tab', name='Look', exact=True).click()
    with page.expect_download() as downloaded:
        page.locator('#btn-render-export-recipe').click()
    page.locator(f'#{task}').click()
    target = tmp_path / name
    downloaded.value.save_as(target)
    return json.loads(target.read_text())['settings']['appearance']['painting']


def _open_painting(page):
    open_object_panel(page)
    page.locator('#render-object-mode').select_option('paint')
    panel = page.locator('details.render-painting')
    if not panel.evaluate('el => el.open'):
        panel.locator('summary').click()
    page.locator('#render-object-canvas').evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")


def test_paint_with_pressure_scatter_trees_undo_save_reload_and_export(atlas_page, tmp_path):
    page = _open_render(atlas_page)
    page.locator('#render-recipe').select_option('landmass')
    _open_painting(page)
    status = page.locator('#render-paint-status')

    # A pen stroke that presses harder as it goes.
    page.locator('#render-paint-tool').select_option('brush')
    page.locator('#render-paint-color').fill('#b0302a')
    page.locator('#render-paint-size').fill('3')
    page.locator('#render-paint-hardness').fill('50')
    points = [[.15 + .05 * i, .3 + .01 * (i % 2)] for i in range(10)]
    page.evaluate(PEN, [points, [round(.1 + .1 * i, 2) for i in range(10)]])
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Painted')")
    assert page.locator('[data-paint-layer="base"] canvas').count() == 1

    # Trees scattered along a mouse drag.
    page.locator('#render-paint-tool').select_option('stamp')
    page.locator('#render-paint-stamp').select_option('forest')
    assert page.locator('#render-paint-spacing').input_value() == '0.22'
    page.locator('#render-paint-stamp-size').fill('1.2')
    page.locator('#render-paint-seed').fill('77')
    page.locator('#render-object-canvas').evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    box = page.locator('#render-object-canvas').bounding_box()
    page.mouse.move(box['x'] + box['width'] * .3, box['y'] + box['height'] * .62)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * .7, box['y'] + box['height'] * .72, steps=12)
    page.mouse.up()
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Scattered stamps')")
    assert page.locator('#render-paint-seed').input_value() == '78'

    # An eraser stroke, undone through the editor's own history.
    page.locator('#render-paint-tool').select_option('erase')
    page.mouse.move(box['x'] + box['width'] * .3, box['y'] + box['height'] * .2)
    page.mouse.down()
    page.mouse.move(box['x'] + box['width'] * .32, box['y'] + box['height'] * .45, steps=6)
    page.mouse.up()
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Erased')")
    with _document(page):
        undo = page.locator('#btn-object-undo')
        assert undo.inner_text() == 'Undo erase paint'
        undo.click()
        assert page.locator('#btn-object-redo').inner_text() == 'Redo erase paint'

    # The colour picker reads the map as shown, paint included.
    page.locator('#render-paint-tool').select_option('pick')
    page.locator('#render-object-canvas').evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    box = page.locator('#render-object-canvas').bounding_box()
    page.mouse.click(box['x'] + box['width'] * .58, box['y'] + box['height'] * .305)
    page.wait_for_function("document.querySelector('#render-paint-status').textContent.startsWith('Picked')")
    picked = page.locator('#render-paint-color').input_value()
    red, green, blue = (int(picked[i:i + 2], 16) for i in (1, 3, 5))
    assert red > green + 60 and red > blue + 60, picked
    assert page.locator('#render-paint-tool').input_value() == 'brush'

    painted = _painting(page, tmp_path, 'painted.json')
    assert [stroke['tool'] for stroke in painted] == ['brush', 'stamp']
    pressures = [point[2] for point in painted[0]['points']]
    assert pressures[0] < .3 and pressures[-1] == 1 and len(set(pressures)) > 5
    assert painted[1]['stamp'] == 'forest' and painted[1]['seed'] == 77 and painted[1]['size'] == 1.2
    page.wait_for_function("document.querySelector('[data-paint-canvas=\"base\"]')?.dataset.complete === 'true'")
    before = page.evaluate(EDITOR_GRID, [32, 16])
    assert sum(1 for value in before if value) > 20

    # Saved with the map document and back after a reload with no local copy.
    with _document(page):
        page.locator('#btn-map-document-save').click()
        page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.evaluate("localStorage.removeItem('atlas.renderRecipes.v1');localStorage.removeItem('atlas.renderArt.v1')")
    atlas_page.reload()
    page = _open_render(atlas_page)
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    _open_painting(page)
    assert _painting(page, tmp_path, 'reloaded.json') == painted
    # Stamp art decodes after the page opens, then the layer repaints.
    page.wait_for_function("document.querySelector('[data-paint-canvas=\"base\"]')?.dataset.complete === 'true'")
    after = page.evaluate(EDITOR_GRID, [32, 16])
    assert after == before

    # The export draws the same painting the editor shows.
    page.get_by_role('tab', name='Look', exact=True).click()
    page.locator('#render-resolution').select_option('1k')
    page.locator('#btn-render-bundle').click()
    page.wait_for_function("document.querySelector('#render-progress').textContent.includes('Written to renders/')", timeout=90000)
    manifest_path = max((atlas_page.server.world_dir / 'renders').glob('*/render_manifest.json'), key=lambda p: p.stat().st_mtime)
    manifest = json.loads(manifest_path.read_text())
    assert manifest['appearance']['painting'] == painted
    layer = next(item for item in manifest['layers'] if item['id'] == 'objects')
    alpha = np.asarray(Image.open(manifest_path.parent / layer['file']).convert('RGBA'))[..., 3]
    exported = _grid(alpha, 32, 16).ravel() > 0
    shown = np.array(after) > 0
    agreement = (exported & shown).sum() / max((exported | shown).sum(), 1)
    assert agreement > .85, agreement
