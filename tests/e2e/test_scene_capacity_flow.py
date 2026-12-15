"""A 5,000-object scene with 1,000 artworks stays responsive in the editor.

Every interaction is timed in the page from the event to the frame after it
was painted (the next animation frame, then a task), the way a person waits
for it, with Performance API marks. The p95 of each must stay under 50 ms on
the machine the release is gated on; CARTOVOX_PERF_SLACK widens that for a
loaded machine (default 2, so a regression to the old whole-sheet redraws,
half a second a click, still fails anywhere).
"""
import json
import os
import statistics

import pytest

from scene_ink import ink_point
from test_art_capacity_flow import open_scene
from test_scene_capacity import capacity_appearance
from conftest import reveal

pytestmark = pytest.mark.e2e

BUDGET_MS = 50
SLACK = float(os.environ.get('CARTOVOX_PERF_SLACK', '2'))

MEASURE = r"""async ({kind, rounds}) => {
  const canvas = document.querySelector('#render-object-canvas');
  const port = document.querySelector('#render-object-viewport');
  const frame = () => new Promise(done => requestAnimationFrame(() => setTimeout(done, 0)));
  const times = [];
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  function spot() {
    const view = port.getBoundingClientRect(), box = canvas.getBoundingClientRect();
    const left = Math.max(view.left, box.left), top = Math.max(view.top, box.top);
    const right = Math.min(view.right, box.right), bottom = Math.min(view.bottom, box.bottom);
    return {x: left + 4 + random() * (right - left - 8), y: top + 4 + random() * (bottom - top - 8)};
  }
  function fire(type, at, target, extra = {}) {
    (target || document.elementFromPoint(at.x, at.y) || canvas).dispatchEvent(new PointerEvent(type, {
      bubbles: true, cancelable: true, composed: true, pointerId: 1, pointerType: 'mouse', isPrimary: true,
      clientX: at.x, clientY: at.y, button: type === 'pointermove' ? -1 : 0,
      buttons: type === 'pointerup' ? 0 : extra.buttons ?? 0, ...extra}));
  }
  async function timed(label, action) {
    const start = performance.now();
    performance.mark(label + '-start');
    await action();
    await frame();
    times.push(performance.now() - start);
    performance.measure(label, label + '-start');
  }
  const occupied = at => {
    const p = new DOMPoint(at.x, at.y).matrixTransform(canvas.getScreenCTM().inverse());
    return AtlasRenderObjects.debug.objectsAt(p.x, p.y).length > 0;
  };
  async function onObject() {
    for (let i = 0; i < 400; i++) {
      const at = spot();
      const hit = document.elementFromPoint(at.x, at.y);
      if (canvas.contains(hit) && !hit.closest('[data-transform-handle],[data-transform-pivot]') && occupied(at)) return at;
    }
    throw Error('No object under any sampled point.');
  }
  async function onPaper() {
    for (let i = 0; i < 400; i++) {
      const at = spot(), hit = document.elementFromPoint(at.x, at.y);
      if (canvas.contains(hit) && !hit.closest('[data-transform-handle],[data-transform-pivot]') && !occupied(at)) return at;
    }
    throw Error('No empty paper under any sampled point.');
  }
  // Each kind starts from a settled editor: the save and plan a previous
  // edit scheduled have run.
  const status = () => document.querySelector('#map-document-status').textContent;
  for (let i = 0; i < 200 && !status().startsWith('Saved with'); i++) await new Promise(done => setTimeout(done, 50));
  // The save line is acknowledged before IndexedDB gets the previous
  // revision's undo chain. Finish that separate job between workloads.
  await AtlasPersistentUndo.store().flush();
  // The previous gesture can leave an asynchronous tile decode behind.
  // Settle between series, never between the measured inputs of a series.
  for (let i = 0; i < 200 && canvas.dataset.tileState === 'drawing'; i++) await new Promise(done => setTimeout(done, 50));
  if (canvas.dataset.tileState === 'drawing') throw Error('Tiles did not settle before ' + kind);
  await frame();
  for (let round = 0; round < rounds; round++) {
    if (kind === 'hover') {
      const at = spot();
      await timed('c14-hover', () => fire('pointermove', at));
    } else if (kind === 'click') {
      const at = await onObject();
      await timed('c14-click', () => { fire('pointerdown', at, null, {buttons: 1}); fire('pointerup', at, canvas); });
    } else if (kind === 'drag') {
      const at = await onObject();
      fire('pointerdown', at, null, {buttons: 1}); await frame();
      for (let step = 1; step <= 12; step++) {
        await timed('c14-drag', () => fire('pointermove', {x: at.x + step * 3, y: at.y + step * 2}, canvas, {buttons: 1}));
      }
      await timed('c14-drag', () => fire('pointerup', {x: at.x + 36, y: at.y + 24}, canvas));
    } else if (kind === 'box') {
      const at = await onPaper();
      fire('pointerdown', at, canvas, {buttons: 1}); await frame();
      for (let step = 1; step <= 12; step++) {
        await timed('c14-box', () => fire('pointermove', {x: at.x + step * 8, y: at.y + step * 6}, canvas, {buttons: 1}));
      }
      await timed('c14-box', () => fire('pointerup', {x: at.x + 96, y: at.y + 72}, canvas));
    } else if (kind === 'redraw') {
      const snap = document.querySelector('#render-object-snap');
      await timed('c14-redraw', () => { snap.value = snap.value === '0' ? '5' : '0'; snap.dispatchEvent(new Event('change')); });
    } else if (kind === 'list') {
      const list = document.querySelector('#render-object-list');
      const option = list.options[Math.floor(random() * list.options.length)];
      await timed('c14-list', () => { list.value = option.value; list.dispatchEvent(new Event('change', {bubbles: true})); });
    } else if (kind === 'tree') {
      const tree = document.querySelector('#render-layer-tree');
      tree.scrollTop = Math.floor(random() * tree.scrollHeight);
      await frame();
      const rows = [...tree.querySelectorAll('[data-tree-kind="object"]')];
      const row = rows[Math.floor(random() * rows.length)];
      await timed('c14-tree', () => row.click());
    } else if (kind === 'edit') {
      const x = document.querySelector('#render-object-x');
      await timed('c14-edit', () => { x.value = String(20 + round % 50); document.querySelector('#btn-object-apply').click(); });
    } else if (kind === 'nudge') {
      await timed('c14-nudge', () => canvas.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true, cancelable: true})));
    } else if (kind === 'undo') {
      await timed('c14-undo', () => document.querySelector('#btn-object-undo').click());
    }
  }
  return times;
}"""

ROUNDS = {'hover': 40, 'click': 40, 'drag': 3, 'box': 3, 'redraw': 20, 'list': 40, 'tree': 30,
          'edit': 40, 'nudge': 40, 'undo': 40}


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))]


def open_capacity_scene(atlas_page):
    page = atlas_page.page
    # WebKit reports leaving during the Library's warm fetch as a page
    # error. Let it finish before navigating. Polling can keep the tab busy.
    from playwright.sync_api import TimeoutError
    if page.context.browser.browser_type.name == 'webkit':
        try:
            page.wait_for_load_state('networkidle', timeout=2500)
        except TimeoutError:
            pass
    return open_scene(atlas_page)


def load_recipe(page, tmp_path, appearance):
    recipe = tmp_path / 'capacity.json'
    recipe.write_text(json.dumps({'format': 'atlas-cartography-recipe', 'version': 1, 'name': 'Capacity scene',
        'settings': {'base': 'full', 'layers': ['scene', 'objects', 'captions'], 'appearance': appearance}}))
    page.locator('#render-import-recipe').set_input_files(recipe)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.', exact=False).wait_for(timeout=120000)
    return recipe.stat().st_size


def measure(page, kind):
    times = page.evaluate(MEASURE, {'kind': kind, 'rounds': ROUNDS[kind]})
    return {'n': len(times), 'p50': round(statistics.median(times), 1), 'p95': round(percentile(times, .95), 1),
            'max': round(max(times), 1), 'times': [round(value, 1) for value in times]}


@pytest.mark.viewports('desktop', reason='one crowded sheet on the gated machine is the point; layouts are covered elsewhere')
@pytest.mark.solo
def test_five_thousand_objects_stay_under_fifty_milliseconds(atlas_page, tmp_path):
    page = open_capacity_scene(atlas_page)
    size = load_recipe(page, tmp_path, capacity_appearance(5000))
    page.wait_for_function("document.querySelector('#render-object-count').textContent.startsWith('5000 / 50000')")
    reveal(page, '#render-object-mode')
    page.locator('#render-object-mode').select_option('select')
    page.locator('#render-object-canvas').scroll_into_view_if_needed()
    # The whole sheet is in and around the view at this zoom, so every
    # visible object on the shown floor is drawn, each exactly once.
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    drawn = page.evaluate("() => AtlasRenderObjects.debug.drawnIds()")
    assert page.evaluate("AtlasRenderObjects.debug.layerOf('o-2')") == 'buildings'
    assert len(drawn) == len(set(drawn)) == 5000
    assert page.locator('#render-object-canvas defs image[id^=editor-art-]').count() == 0
    # Open the layer tree: 5,000 rows, drawn only where it is scrolled.
    page.evaluate("""() => { const tree = document.querySelector('#render-layer-tree-controls');
      tree.open = true; tree.dispatchEvent(new Event('toggle')); }""")
    page.wait_for_function("document.querySelector('#render-layer-tree').dataset.virtual !== undefined")
    assert page.locator('#render-layer-tree [role=treeitem]').count() < 200
    reveal(page, '#render-object-list')
    page.locator('#render-object-list').select_option(index=0)
    atlas_page.context.tracing.stop()
    try:
        rows = {kind: measure(page, kind) for kind in ROUNDS}
    finally:
        atlas_page.context.tracing.start(screenshots=True, snapshots=True, sources=False)
    heap = page.evaluate('() => performance.memory ? performance.memory.usedJSHeapSize : 0')
    started = page.evaluate('() => performance.now()')
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')", timeout=120000)
    rows['save'] = {'ms': round(page.evaluate('() => performance.now()') - started)}
    report = {'objects': 5000, 'assets': 1000, 'recipe_bytes': size, 'heap_bytes': heap, 'slack': SLACK, 'interactions': rows}
    (tmp_path / 'scene-capacity.json').write_text(json.dumps(report, indent=2))
    if os.environ.get('C14_MEASURE_OUT'):
        with open(os.environ['C14_MEASURE_OUT'], 'w') as handle:
            json.dump(report, handle, indent=2)
    slow = {kind: row['p95'] for kind, row in rows.items() if 'p95' in row and row['p95'] > BUDGET_MS * SLACK}
    assert not slow, f'p95 over {BUDGET_MS * SLACK:g} ms: {slow}'
    assert rows['save']['ms'] < 20000


@pytest.mark.viewports('desktop', reason='pointer geometry is the same at every layout')
def test_box_selection_selects_what_it_meets_and_escape_cancels(atlas_page, tmp_path):
    page = open_capacity_scene(atlas_page)
    load_recipe(page, tmp_path, capacity_appearance(1200, 40))
    reveal(page, '#render-object-mode')
    page.locator('#render-object-mode').select_option('select')
    canvas = page.locator('#render-object-canvas')
    canvas.scroll_into_view_if_needed()
    box = canvas.bounding_box()
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    corner = page.evaluate("""([x, y]) => {
      const canvas = document.querySelector('#render-object-canvas'), m = canvas.getScreenCTM().inverse();
      // WebKit rounds pointer positions to whole pixels. Probe the
      // position it will receive, including at fractional sheet origins.
      x = Math.round(x); y = Math.round(y);
      for (let dx = 0; dx < 80; dx += 2) for (let dy = 0; dy < 80; dy += 2) {
        const hit = document.elementFromPoint(x + dx, y + dy);
        const p = new DOMPoint(x+dx, y+dy).matrixTransform(m);
        if (canvas.contains(hit) && !AtlasRenderObjects.debug.objectsAt(p.x,p.y).length) return [x + dx, y + dy]; } return null; }""",
        [box['x'] + box['width'] * .3, box['y'] + box['height'] * .1])
    assert corner, 'no empty paper near the corner'
    end = [corner[0] + box['width'] * .15, corner[1] + box['height'] * .12]
    page.mouse.move(*corner)
    page.mouse.down()
    page.mouse.move(*end, steps=5)
    assert canvas.locator('[data-selection-box]').count() == 1
    page.mouse.up()
    assert canvas.locator('[data-selection-box]').count() == 0
    # What the box clearly met (by more than half a pixel), worked out from
    # the recipe, independently of the index (turned corners on screen
    # against the box), and what is shown selected: the first is inside the
    # second, which adds only group mates.
    result = page.evaluate("""([x0, y0, x1, y1]) => {
      const canvas = document.querySelector('#render-object-canvas');
      const met = [], chosen = AtlasRenderObjects.debug.selectedIds();
      const frames = canvas.querySelector('[data-selection-frames]')?.getAttribute('d') || '';
      if (chosen.length > 16 && frames.split('M').length !== chosen.length)
        throw Error('Expected one active stamp and an outline around every other selected stamp');
      const screen = canvas.getScreenCTM();
      for (const {id,x,y,size,aspect,angle} of CartoVoxSceneStudio.payload().appearance.objects) {
        const m = screen.translate(x*10,y*10).rotate(angle).scale(size*5*aspect,size*5);
        const quad = [[-1.1,-1.1],[1.1,-1.1],[1.1,1.1],[-1.1,1.1]].map(([u,v]) =>
          [m.a * u + m.c * v + m.e, m.b * u + m.d * v + m.f]);
        const box = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
        const apart = (a, b) => [a, b].some(shape => shape.some((p, i) => {
          const q = shape[(i + 1) % 4], nx = p[1] - q[1], ny = q[0] - p[0];
          const span = s => s.map(([u, v]) => u * nx + v * ny);
          const sa = span(a), sb = span(b);
          return Math.max(...sa) < Math.min(...sb) + .5 || Math.max(...sb) < Math.min(...sa) + .5;
        }));
        if (!apart(quad, box)) met.push(id);
      }
      return {met, chosen};
    }""", [corner[0], corner[1], end[0], end[1]])
    met, chosen = set(result['met']), set(result['chosen'])
    assert met and met <= chosen, (sorted(met - chosen), len(chosen))
    assert f"{len(chosen)} selected" in page.locator('#render-object-count').inner_text()
    # Escape during a box leaves the selection as it was.
    count = page.locator('#render-object-count').inner_text()
    page.mouse.move(*corner)
    page.mouse.down()
    page.mouse.move(end[0] + 40, end[1] + 40, steps=3)
    canvas.press('Escape')
    page.mouse.up()
    assert page.locator('#render-object-count').inner_text() == count
    # A click on empty paper changes nothing.
    page.mouse.click(*corner)
    assert page.locator('#render-object-count').inner_text() == count
    # Every chosen stamp moves with a bulk nudge. The live selection
    # follows the keys while the underlying tiles coalesce the repeats.
    positions = "CartoVoxSceneStudio.payload().appearance.objects.map(o => [o.id, o.x])"
    before = dict(page.evaluate(positions))
    canvas.press('ArrowRight')
    canvas.press('ArrowRight')
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    after = dict(page.evaluate(positions))
    assert {key for key in before if before[key] != after[key]} == chosen
    for _ in range(2):
        page.locator('#btn-object-undo').evaluate('button => button.click()')
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    assert dict(page.evaluate(positions)) == before


@pytest.mark.viewports('desktop', 'minimum', reason='static stamps and their live handles share the sheet at both sizes')
def test_hover_click_and_drag_the_ink_of_a_tiled_triangle(atlas_page, tmp_path):
    from world import map_objects

    page = open_capacity_scene(atlas_page)
    scene = capacity_appearance(1100, 40)
    # Two stamps in one frame. The upper one's empty corners must let
    # a click through to the one below, even before either has SVG nodes.
    for name, points in [('Floor', [[-1,-1],[1,-1],[1,1],[-1,1]]),
                         ('Peak', [[-1,1],[0,-1],[1,1]])]:
        scene['objects'].append(dict(map_objects.DEFAULT, id=name, name=name, kind='polygon',
                                     x=50, y=50, size=20, layer='detail', points=points))
    load_recipe(page, tmp_path, scene)
    reveal(page, '#render-object-mode')
    page.locator('#render-object-mode').select_option('select')
    canvas = page.locator('#render-object-canvas')
    canvas.scroll_into_view_if_needed()
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    # This assertion specifically guards rasterisation. A passing hit test
    # alone would also pass if we fell back to an SVG node for every stamp.
    assert canvas.locator('[data-object-id="Peak"]').count() == 0
    assert page.evaluate('AtlasRenderObjects.debug.objectsAt(500,500).slice(0,2)') == ['Peak', 'Floor']
    corner = ink_point(page, 'Floor', (-.75, -.55))
    page.mouse.move(*corner)
    page.locator('.canvas-hover span').filter(has_text='Floor').first.wait_for()
    page.mouse.click(*corner)
    assert page.evaluate('AtlasRenderObjects.debug.selectedIds()') == ['Floor']
    canvas.press('Escape')
    cx, cy = ink_point(page, 'Peak')
    dx = canvas.evaluate('el => 125 * el.getScreenCTM().a')
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + dx, cy, steps=8)
    page.mouse.up()
    assert page.evaluate('AtlasRenderObjects.debug.selectedIds()') == ['Peak']
    # A move on a crowded sheet shares the static layer, including through
    # history. Both the hit grid and property editor follow the active stamp.
    x = page.locator('#render-object-x')
    before = float(x.input_value())
    canvas.press('ArrowRight')
    after = float(x.input_value())
    assert after > before
    page.locator('#btn-object-undo').evaluate('button => button.click()')
    assert float(x.input_value()) == before
    page.locator('#btn-object-redo').evaluate('button => button.click()')
    assert float(x.input_value()) == after
    page.locator('#btn-object-undo').evaluate('button => button.click()')
    canvas.press('Escape')
    page.wait_for_selector('#render-object-canvas[data-tile-state=ready]')
    assert page.evaluate('AtlasRenderObjects.debug.objectsAt(500,500)[0]') == 'Floor'
    assert page.evaluate('AtlasRenderObjects.debug.objectsAt(625,500)[0]') == 'Peak'


@pytest.mark.viewports('desktop', reason='one save and reopen at the scene ceiling')
@pytest.mark.solo
def test_fifty_thousand_stamps_save_reopen_and_refuse_one_more(atlas_page, tmp_path):
    from test_standalone_scene_flow import navigating

    page = open_capacity_scene(atlas_page)
    objects = [{'id': f'tree-{i}', 'name': f'Tree {i}', 'kind': 'tree', 'size': .25,
                'x': .2+(i%250)*.4, 'y': .25+(i//250)*.5, 'angle': i%180} for i in range(50000)]
    atlas_page.context.tracing.stop()
    try:
        load_recipe(page, tmp_path, {'scene': {'space':'local','canvas':'square'}, 'objects': objects})
        page.wait_for_function("document.querySelector('#render-object-count').textContent.startsWith('50000 / 50000')")
        reveal(page, '#btn-object-add')
        page.locator('#btn-object-add').click()
        page.get_by_text('A composition can contain up to 50000 objects.', exact=True).wait_for()
        reveal(page, '#render-object-list')
        assert page.locator('#render-object-list option').count() == 500
        page.locator('#render-object-list').select_option(index=0)
        reveal(page, '#btn-object-copy')
        page.locator('#btn-object-copy').click()
        page.get_by_text('Copying this selection would exceed 50000 objects.', exact=True).wait_for()
        page.wait_for_function("document.querySelector('#map-document-status').dataset.saveState==='saved'", timeout=120000)
        with navigating(atlas_page):
            page.reload(wait_until='domcontentloaded')
        page.get_by_role('button', name='Open My scene', exact=True).click(timeout=60000)
        page.wait_for_function("CartoVoxSceneStudio.payload()?.appearance?.objects?.length===50000", timeout=90000)
        page.wait_for_selector('#render-object-canvas[data-tile-state=ready]', timeout=90000)
        assert page.evaluate('AtlasRenderObjects.debug.drawnIds().length') == 50000
    finally:
        atlas_page.context.tracing.start(screenshots=True, snapshots=True, sources=False)
