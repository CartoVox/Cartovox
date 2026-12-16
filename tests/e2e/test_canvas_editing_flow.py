"""Shared city and scene editing, using both sizes of drawing desk."""
import pytest
from scene_ink import ink_point
from test_city_builder_flow import tiles_settled
from test_city_builder_tools import BUILDER, INTENT, generate, idle, open_builder, view_box
from test_scene_editor_desk_flow import _open_scene

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop', 'minimum')]


def city(atlas_page, people=3000):
    page = open_builder(atlas_page)
    generate(page, people)
    return page


def drag(page, element, dx, dy):
    # Naming can replace the overlay between resolving a handle and asking
    # Playwright for its box. Measure the current SVG grip in one page call.
    box = element.evaluate('el => el.getBoundingClientRect().toJSON()')
    x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    page.mouse.move(x, y)
    page.keyboard.down('Alt')
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()
    page.keyboard.up('Alt')


def test_city_handles_adopt_a_plan_and_resize_a_square(atlas_page):
    page = city(atlas_page, 60000)
    page.evaluate(f"""() => {{
      const b = {BUILDER}, d = b.state.doc.header.plan.districts.find(d => d.boundary?.length);
      b.editor.select({{kind:'planned', id:d.id}});
    }}""")
    handles = page.locator('[data-handle^="planned:"]')
    assert handles.count() >= 3
    drag(page, handles.first, 10, 8)
    page.wait_for_function(f"{INTENT}.districts.some(d=>d.polygon?.length)")
    idle(page)
    page.locator('#city-undo').click()
    page.wait_for_function(f"!{INTENT}.districts.length")
    idle(page)
    page.locator('body').press('p')
    _, x, y = view_box(page)
    page.mouse.click(x, y)
    page.wait_for_function(f"{INTENT}.plazas.length === 1")
    idle(page)
    page.locator('body').press('v')
    tiles_settled(page)
    before = page.evaluate(f'{INTENT}.plazas[0].size')
    drag(page, page.locator('[data-handle^="plazas:"]').first, -22, -18)
    page.wait_for_function(f"{INTENT}.plazas[0].size !== {before}")
    idle(page)
    page.locator('body').press('?')
    assert 'Alt' in page.locator('#city-shortcuts').inner_text()


def test_layer_visibility_filters_city_tiles(atlas_page):
    page = city(atlas_page)
    tiles_settled(page)
    canvas = page.locator('#city-view canvas').first
    before = canvas.evaluate('c => c.toDataURL()')
    for visible in (False, True):
        page.locator('.canvas-options').click()
        page.locator('[data-canvas-layer="Buildings"]').set_checked(visible)
        page.keyboard.press('Escape')
        tiles_settled(page)
        assert (canvas.evaluate('c => c.toDataURL()') == before) == visible


def test_layer_visibility_edits_scene_layers(atlas_page):
    page = _open_scene(atlas_page)
    page.keyboard.press("Shift+l")
    page.locator('[data-canvas-layer="base"]').uncheck()
    assert not page.locator('#render-layer-visible').is_checked()
    page.keyboard.press('Escape')
    page.locator('.canvas-options').click()
    assert not page.locator('[data-canvas-layer="base"]').is_checked()
    page.locator('.canvas-options-panel button').first.click()
    assert 'Shift + L' in page.locator('.canvas-shortcuts').inner_text()


@pytest.mark.parametrize("studio", ["city", "scene"])
def test_minimap_redraws_and_recentres(atlas_page, studio):
    page = city(atlas_page) if studio == 'city' else _open_scene(atlas_page)
    if studio == 'scene':
        page.locator('[data-scene-quick="tavern"]').click()
    page.keyboard.press('Shift+m')
    page.wait_for_function("""() => {
        const c = document.querySelector('.canvas-minimap canvas');
        return c.width !== 300 && c.getContext('2d').getImageData(0,0,c.width,c.height).data.some(n=>n);
    }""", timeout=8000)
    if studio == 'city':
        page.locator('#city-zoom-in').click()
        before = page.evaluate(f"{BUILDER}.view.centre")
    else:
        page.locator('#render-object-zoom').select_option('2')
    mini = page.locator('.canvas-minimap')
    box = mini.bounding_box()
    mini.click(position={'x': box['width']*.8, 'y': box['height']*.7})
    if studio == 'city':
        assert page.evaluate(f"{BUILDER}.view.centre") != before
    else:
        assert page.locator('#render-object-viewport').evaluate('p=>p.scrollLeft') > 0
    page.keyboard.press('Shift+m')
    assert mini.is_hidden()


@pytest.mark.parametrize("studio", ["city", "scene"])
def test_rulers_measure_the_pointer_in_map_units(atlas_page, studio):
    page = city(atlas_page) if studio == 'city' else _open_scene(atlas_page)
    if studio == 'scene':
        page.locator('[data-scene-quick="tavern"]').click()
    page.keyboard.press('Shift+r')
    page.locator('.canvas-ruler-x span').first.wait_for(timeout=4000)
    out = page.locator('.canvas-rulers output')
    assert ' m' in out.inner_text()
    assert ('squares' in out.inner_text() and ' ft' in out.inner_text()) == (studio == 'scene')
    previous = out.inner_text()
    port = page.locator('#city-view' if studio == 'city' else '#render-object-viewport')
    port.hover(position={'x': 120, 'y': 123}, timeout=4000)
    page.wait_for_function("old=>document.querySelector('.canvas-rulers output').textContent!==old", arg=previous, timeout=3500)
    page.keyboard.press('Shift+r')
    assert out.is_hidden()


def selected_item(atlas_page, studio):
    if studio == 'city':
        page = city(atlas_page)
        page.keyboard.press('p')
        _, x, y = view_box(page)
        page.mouse.click(x, y)
        page.wait_for_function(f"{INTENT}.plazas.length === 1")
        idle(page)
        page.keyboard.press('v')
        page.locator('[data-handle^="plazas:"]').first.wait_for(timeout=4000)
    else:
        page = _open_scene(atlas_page)
        page.locator('#btn-object-add').click(timeout=4000)
        page.keyboard.press('v')
        page.locator('[data-transform-overlay]').first.wait_for(timeout=4000)
    return page


@pytest.mark.parametrize("studio", ["city", "scene"])
def test_zoom_to_selection_and_fit(atlas_page, studio):
    page = selected_item(atlas_page, studio)
    zoom = f"1/{BUILDER}.view.mpp" if studio == 'city' else "+document.querySelector('#render-object-zoom').value"
    before = page.evaluate(zoom)
    page.keyboard.press('Shift+2')
    assert page.evaluate(zoom) > before
    page.keyboard.press('Shift+1')
    assert page.evaluate(zoom) <= before + .01


@pytest.mark.parametrize("studio", ["city", "scene"])
def test_copy_paste_duplicate_rotate_cut(atlas_page, studio):
    page = selected_item(atlas_page, studio)
    items = f"{INTENT}.plazas" if studio == 'city' else 'CartoVoxSceneStudio.payload().appearance.objects'

    def press(key, count):
        page.keyboard.press(key)
        page.wait_for_function(f'{items}.length==={count}', timeout=4500)
        if studio == 'city':
            idle(page)

    press('ControlOrMeta+c', 1)
    press('ControlOrMeta+v', 2)
    press('ControlOrMeta+d', 3)
    press(']', 3)
    angle = f"{items}[2].angle"
    page.wait_for_function(f'{angle}>0', timeout=4000)
    previous = page.evaluate(angle)
    press('Shift+[', 3)
    page.wait_for_function(f'{angle} < {previous} && {angle} > 0', timeout=4000)
    press('ControlOrMeta+x', 2)
    press('ControlOrMeta+v', 3)
    assert len({item['id'] for item in page.evaluate(items)}) == 3


@pytest.mark.parametrize("studio", ["city", "scene"])
def test_context_menu_targets_hit_and_supports_keys(atlas_page, studio):
    page = selected_item(atlas_page, studio)
    if studio == 'city':
        # The overlay redraws the plaza several times just after it is
        # placed. A locator resolves the node and then measures it in a
        # second call, so a redraw in between measures a detached path
        # (zero rect, or no box at all). Find and measure in one call.
        box = page.evaluate(
            "document.querySelector('[data-plaza]').getBoundingClientRect().toJSON()")
        assert box['width'] > 0 and box['height'] > 0, box
        x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    else:
        identifier, = page.evaluate('AtlasRenderObjects.debug.drawnIds()')
        x, y = ink_point(page, identifier)
    page.keyboard.press('Escape')
    page.mouse.click(x, y, button='right')
    panel = page.locator('.canvas-context')
    panel.locator('[data-canvas-action="duplicate"]').click(timeout=4000)
    items = f"{INTENT}.plazas" if studio == 'city' else 'CartoVoxSceneStudio.payload().appearance.objects'
    page.wait_for_function(f'{items}.length === 2', timeout=5000)
    if studio == 'city':
        idle(page)
    page.keyboard.press('Shift+F10')
    panel.wait_for(timeout=3500)
    page.keyboard.press('End')
    assert panel.locator(':focus').get_attribute('data-canvas-action') == 'fit'
    page.keyboard.press('Escape')
    assert panel.is_hidden()


@pytest.mark.parametrize('studio', ['city', 'scene'])
def test_canvas_tools_and_shortcuts_fit_in_german(atlas_page, studio):
    page = selected_item(atlas_page, studio)
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    page.wait_for_function("document.documentElement.lang==='de'")
    page.keyboard.press('Shift+m')
    page.keyboard.press('Shift+r')
    page.keyboard.press('Shift+l')
    controls = page.locator('.canvas-options-panel')
    assert controls.is_visible()
    assert all(word in controls.inner_text() for word in ('Minikarte', 'Kartenlineale', 'Zeichenebenen'))
    page.wait_for_function("document.querySelector('.canvas-minimap canvas').width !== 300", timeout=5000)
    fits = "p=>p.clientWidth > 0 && p.scrollWidth <= p.clientWidth + 1"
    assert controls.evaluate(fits)
    controls.locator('button').first.click()
    panel = page.locator('#city-shortcuts' if studio == 'city' else '.canvas-shortcuts')
    assert panel.evaluate(fits)
    assert 'Shift + F10' in panel.inner_text()
    page.keyboard.press('Escape')
    assert panel.is_hidden()


def test_dragging_a_planned_wall_keeps_its_circuit_undoable(atlas_page):
    page = city(atlas_page, 30000)
    page.locator('body').press('w')
    page.locator('#city-tool-options').get_by_role('button', name='Plan a circuit for me', exact=True).click()
    page.wait_for_function(f'{INTENT}.walls.length === 1')
    idle(page)
    page.locator('body').press('v')
    page.evaluate(f"{BUILDER}.editor.select({{kind:'walls',id:{INTENT}.walls[0].id}})")
    tiles_settled(page)
    handles = page.locator('[data-handle^="walls:"]')
    assert 3 <= handles.count() < 100
    # Some circuits extend beyond the viewport or under map furniture.
    pick = handles.evaluate_all("""handles=>handles.findIndex(g=>{
        const r=g.getBoundingClientRect();
        return g.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
    })""")
    assert pick >= 0
    drag(page, handles.nth(pick), 10, 8)
    page.wait_for_function(f"Array.isArray({INTENT}.walls[0].circuit)", timeout=4500)
    idle(page)
    page.locator('#city-undo').click()
    page.wait_for_function(f"{INTENT}.walls[0].circuit === 'auto'", timeout=4500)
