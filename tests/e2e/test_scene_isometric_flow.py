"""A room drawn in plan, seen in isometric, followed through an edit and exported.

The journey an author takes: draw walls with a height, put a door in them and
furniture inside, switch the view to isometric, and export a PNG. Along the way
it proves the view only reads the document: the saved scene and its recipe are
byte-identical before and after the isometric view is used.
"""
import hashlib
import io
import json

import pytest
from canvas_desk import scene_inspector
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
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")


def settled_views(atlas_page, ready, patience=10.0, scene='scene_*'):
    """A scene's saved picture settings, once they say what ``ready`` wants
    (they are written a moment after the author stops changing them)."""
    from browser_helpers import wait_until
    seen = {}

    def settled():
        found = sorted((atlas_page.server.data_root / 'scenes').glob(f'{scene}/views.json'))
        seen['value'] = json.loads(found[0].read_text()) if found else None
        return seen['value'] if seen['value'] and ready(seen['value']) else None

    return wait_until(settled, lambda: f"Settled views (last read {seen.get('value')})",
                      timeout=patience)


def drawn(page, action=None, fog=None, *, lamps=None, captions=None):
    """Do something, then wait for the isometric picture drawn after it.

    When a layer is specified, require the completed picture to show that
    state so a queued draw from another action cannot satisfy the wait.
    Returns the number of pieces in that picture."""
    before = page.locator('#scene-iso-canvas').get_attribute('data-draws') or '0'
    if action:
        action()
    layers = {name: state for name, state in (
        ('fog', fog), ('lamps', None if lamps is None else 'shown' if lamps else ''),
        ('captions', None if captions is None else 'shown' if captions else ''),
    ) if state is not None}
    page.wait_for_function(
        "wanted => { const c = document.querySelector('#scene-iso-canvas');"
        " return document.querySelector('#scene-iso-status').textContent.startsWith('Drawn')"
        " && Number(c.dataset.draws || 0) > wanted.before"
        " && Object.entries(wanted.layers).every(([layer, state]) => c.dataset[layer] === state); }",
        arg={'before': int(before), 'layers': layers}, timeout=20000)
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

    # Using the view changed nothing in the scene: the same recipe, the same
    # saved maps. How the picture is set up is kept beside them.
    save(page)
    assert read_recipe(page, tmp_path, 'after.json') == before_recipe
    views = settled_views(atlas_page, lambda value: value['settings'].get('composition', {}).get('cutaway') == 'full')
    after = saved_scene(atlas_page)
    kept = [name for name in after if name.endswith('/views.json')]
    assert {name: digest for name, digest in after.items() if name not in kept} == before_doc
    assert views['viewpoints'] == [] and views['settings']['composition']['cutaway'] == 'full'
    assert views['settings']['composition']['mode'] == 'iso' and views['settings']['composition']['view'] in (0, 1, 2, 3)

    # And it follows the plan: a new piece of furniture appears without asking.
    pieces = drawn(page, lambda: page.locator('#scene-view-both').check())
    # "Add" places a plain rectangle, which is paint on the floor; naming it
    # Barrel is what stands it up, and the picture follows each step.
    add(page, 'rectangle', {'name': 'Barrel', 'x': 42, 'y': 55, 'size': 1})
    page.wait_for_function("n => Number(document.querySelector('#scene-iso-canvas').dataset.pieces) === n",
                           arg=pieces + 1, timeout=20000)
    page.locator('#scene-view-plan').check()
    assert page.locator('#scene-iso').is_hidden()


def lit_tavern():
    """A room with a table and a rug, its lamp lit, a title and a room name."""
    from world import map_documents as docs, map_objects, scene_projects as scenes
    import shutil
    shutil.rmtree(scenes.root(), ignore_errors=True)
    made = scenes.create('The Crooked Oar', 'square')
    folder = scenes.resolve(made['id'])
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    appearance = dict(settings['appearance'])
    base = map_objects.DEFAULT
    appearance['objects'] = [
        {**base, 'id': 'walls', 'kind': 'rectangle', 'name': 'Walls', 'x': 50, 'y': 50, 'size': 40, 'aspect': 1.2,
         'width': 8, 'height': 10, 'fill': 'none'},
        {**base, 'id': 'table', 'kind': 'rectangle', 'name': 'Table', 'x': 42, 'y': 46, 'size': 7, 'aspect': 1.6,
         'height': 3},
        {**base, 'id': 'rug', 'kind': 'rectangle', 'name': 'Rug', 'x': 60, 'y': 58, 'size': 8, 'fill': '#aa3322'}]
    appearance['lighting'] = {'enabled': True, 'darkness': .7, 'shade': '#101830', 'lights': [
        {'id': 'lamp', 'name': 'Hearth', 'x': 58, 'y': 40, 'radius': 12, 'intensity': .9, 'softness': .5,
         'color': '#ffaa55'}]}
    appearance['page_labels'] = [{'text': 'The Crooked Oar', 'role': 'caption', 'x': 50, 'y': 6, 'size': 1.5},
                                 {'text': 'Taproom', 'role': 'region', 'x': 60, 'y': 58}]
    settings['appearance'] = appearance
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': settings})
    return made['id']


PICTURE = """() => {const c = document.querySelector('#scene-iso-canvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  let sum = 0, h = 0; for (let i = 0; i < d.length; i += 4) { sum += d[i] + d[i + 1] + d[i + 2]; h = (h * 31 + d[i] + d[i + 1] * 7 + d[i + 2] * 13) >>> 0; }
  return {mean: sum / (d.length / 4) / 3, hash: h};}"""


def test_lamps_captions_a_click_and_the_corner_all_come_through_in_isometric(atlas_page, tmp_path):
    from test_standalone_scene_flow import navigating, open_scene_sections
    identifier = lit_tavern()
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/scene-studio.html?scene={identifier}')
    page.locator('#scene-title').get_by_text('The Crooked Oar', exact=True).wait_for()
    open_scene_sections(page)
    drawn(page, lambda: page.locator('#scene-view-iso').check(), lamps=True, captions=True)
    lit = page.evaluate(PICTURE)
    page.locator('#scene-iso').screenshot(path=str(tmp_path / 'lamps-and-captions.png'))
    # The lamps and the dark: without them the picture is lighter.
    drawn(page, lambda: page.locator('#scene-iso-lamps').uncheck(), lamps=False)
    unlit = page.evaluate(PICTURE)
    assert unlit['mean'] > lit['mean'] + 10, (lit, unlit)
    # The captions are lettered on it: without them it is another picture.
    drawn(page, lambda: page.locator('#scene-iso-captions').uncheck(), captions=False)
    assert page.evaluate(PICTURE)['hash'] != unlit['hash']
    drawn(page, lambda: page.locator('#scene-iso-captions').check(), captions=True)
    assert page.evaluate(PICTURE)['hash'] == unlit['hash']

    # The dark comes through an export at the largest size too.
    drawn(page, lambda: page.locator('#scene-iso-lamps').check(), lamps=True)
    page.locator('#scene-iso-size').select_option('8192')
    with page.expect_download(timeout=120000) as download:
        page.locator('#scene-iso-export').click()
    path = tmp_path / 'lit-8k.png'; download.value.save_as(path)
    big = Image.open(path).convert('RGB')
    assert max(big.size) == 8192
    assert page.locator('#scene-iso-export-status').inner_text().startswith('Exported 8,192')
    drawn(page, lambda: page.locator('#scene-iso-lamps').uncheck(), lamps=False)
    # A click on the table in the picture selects it in the plan.
    point = page.evaluate("""async () => {
      const iso = window.AtlasSceneIso, canvas = document.querySelector('#scene-iso-canvas');
      const catalog = await renderStudioDomain.load();
      const model = iso.model(renderStudioDomain.payload(), catalog, {view: 'auto', lamps: false});
      const u = model.units.find(v => v.object === 'table');
      const c = u.poly.reduce((a, p) => [a[0] + p[0] / u.poly.length, a[1] + p[1] / u.poly.length], [0, 0]);
      const [x0, y0, x1, y1] = iso.extent(model), w = canvas.width, h = canvas.height;
      const pad = Math.round(Math.min(w, h) * 0.04);
      const s = Math.min((w - pad * 2) / (x1 - x0), (h - pad * 2) / (y1 - y0));
      const ox = (w - (x1 - x0) * s) / 2 - x0 * s, oy = (h - (y1 - y0) * s) / 2 - y0 * s;
      const [sx, sy] = iso.project(c[0], c[1], u.z1);
      const box = canvas.getBoundingClientRect();
      return {x: (sx * s + ox) * box.width / w, y: (sy * s + oy) * box.height / h};
    }""")
    drawn(page, lambda: page.locator('#scene-iso-canvas').click(position=point))
    assert page.locator('#scene-iso-canvas').get_attribute('data-selected') == 'table'
    assert page.locator('#scene-iso-status').inner_text().startswith('Drawn')
    scene_inspector(page)
    page.get_by_role('tab', name='Look', exact=True).click()
    assert page.locator('#render-object-name').input_value() == 'Table'
    page.locator('#scene-iso').screenshot(path=str(tmp_path / 'selected-table.png'))

    # The corner and the choices are kept with the map, and come back.
    page.locator('#scene-iso-turn-right').click()
    page.wait_for_function("document.querySelector('#scene-iso-canvas').dataset.corner && true")
    settled_views(atlas_page, lambda value: value['settings'].get('composition', {}).get('view') in (0, 1, 2, 3)
                  and value['settings']['composition'].get('lamps') is False, scene=identifier)
    corner = page.locator('#scene-iso-corner').inner_text()
    with navigating(atlas_page):
        page.reload()
    page.locator('#scene-title').get_by_text('The Crooked Oar', exact=True).wait_for()
    page.wait_for_function("c => document.querySelector('#scene-iso-corner').textContent === c", arg=corner,
                           timeout=20000)
    assert page.locator('#scene-view-iso').is_checked()
    assert not page.locator('#scene-iso-lamps').is_checked()


def test_the_fog_and_a_dragged_piece_come_through_in_isometric(atlas_page, tmp_path):
    """With the fog shown the picture is the players' view; a piece dragged in
    it moves on the plan by the step the pointer took across its floor."""
    from test_standalone_scene_flow import navigating, open_scene_sections
    from world import scene_fog
    identifier = lit_tavern()
    # The party has seen the west half of the taproom, round the table.
    scene_fog.save(identifier, {'document': 'composition', 'revision': 0, 'action': 'reveal',
                                'points': [[30, 35], [50, 35], [50, 60], [30, 60]]})
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + f'/scene-studio.html?scene={identifier}')
    page.locator('#scene-title').get_by_text('The Crooked Oar', exact=True).wait_for()
    open_scene_sections(page)
    # The scene has read its fog (and its saved picture settings, in the same load)
    # before the view is switched: a settings read landing later puts the plan back.
    page.wait_for_function("document.querySelector('#fog-status').textContent.includes('revealed')")
    everything = drawn(page, lambda: page.locator('#scene-view-iso').check())
    assert page.locator('#render-object-view-controls').is_hidden()
    fogged = drawn(page, lambda: page.locator('#fog-show').check(), fog='shown')
    assert page.locator('#scene-iso-canvas').get_attribute('data-fog') == 'shown'
    assert 'As the players see it' in page.locator('#scene-iso-status').inner_text()
    assert 0 < fogged < everything, (fogged, everything)
    page.locator('#scene-iso').screenshot(path=str(tmp_path / 'fog-in-isometric.png'))
    assert drawn(page, lambda: page.locator('#fog-show').uncheck(), fog='') == everything

    # Drag the table 60 pixels right and 20 down across the picture.
    lamps = page.locator('#scene-iso-lamps')
    if lamps.is_checked():
        drawn(page, lambda: lamps.uncheck())
    found = page.evaluate("""async () => {
      const iso = window.AtlasSceneIso, canvas = document.querySelector('#scene-iso-canvas');
      const catalog = await renderStudioDomain.load();
      const model = iso.model(renderStudioDomain.payload(), catalog, {view: 'auto', lamps: false});
      const ring = iso.outline(model, {width: canvas.width, height: canvas.height}, 'table')[0];
      const c = ring.reduce((a, p) => [a[0] + p[0] / ring.length, a[1] + p[1] / ring.length], [0, 0]);
      const box = canvas.getBoundingClientRect(), k = box.width / canvas.width;
      const move = iso.dragDelta(model, {width: canvas.width, height: canvas.height}, 60 / k, 20 / k);
      const table = renderStudioDomain.payload().appearance.objects.find(o => o.id === 'table');
      return {x: box.left + c[0] * k, y: box.top + c[1] * k, move, before: [table.x, table.y]};
    }""")
    page.mouse.move(found['x'], found['y'])
    page.mouse.down()
    page.mouse.move(found['x'] + 30, found['y'] + 10, steps=3)
    page.mouse.move(found['x'] + 60, found['y'] + 20, steps=3)
    assert 'is-dragging' in (page.locator('#scene-iso-canvas').get_attribute('class') or '')
    page.mouse.up()
    page.wait_for_function("document.querySelector('#scene-iso-status').textContent.startsWith('Moved Table')")
    after = page.evaluate("renderStudioDomain.payload().appearance.objects.find(o => o.id === 'table')")
    expected = [found['before'][0] + found['move']['x'], found['before'][1] + found['move']['y']]
    assert abs(after['x'] - expected[0]) <= .06 and abs(after['y'] - expected[1]) <= .06, (after, expected)
    assert abs(found['move']['x']) + abs(found['move']['y']) > 1
    assert page.locator('#scene-iso-canvas').get_attribute('data-selected') == 'table'
    # One undo step takes it back.
    page.keyboard.press('Control+z' if 'darwin' not in __import__('sys').platform else 'Meta+z')
    page.wait_for_function("(() => { const t = renderStudioDomain.payload().appearance.objects.find(o => o.id === 'table');"
                           f" return Math.abs(t.x - {found['before'][0]}) < 1e-9 && Math.abs(t.y - {found['before'][1]}) < 1e-9; }})()")
