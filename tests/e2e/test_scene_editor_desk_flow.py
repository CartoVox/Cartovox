"""Scene Studio's saved-scene editor reviews a scene on a map-first desk.

As the old Settlement Studio's plan did: the wheel
or a pinch zooms the canvas about the pointer with the World map's step and
never scrolls the page, Fullscreen (the button, or F) fills the screen with
the canvas and its tools, Esc leaves, and the tools still fold beside it.
"""
import pytest
from canvas_desk import scene_inspector
from canvas_gestures import check_panning, pinch
from test_standalone_scene_flow import open_empty_scene_library

pytestmark = pytest.mark.e2e

POINT_UNDER = """([x, y]) => {
  const canvas = document.getElementById('render-object-canvas').getBoundingClientRect();
  return {fx: (x - canvas.left) / canvas.width, fy: (y - canvas.top) / canvas.height,
          width: canvas.width};
}"""

SCROLLS = """() => ({page: scrollY, root: document.scrollingElement.scrollTop,
  main: document.querySelector('main')?.scrollTop || 0,
  sidebar: document.getElementById('scene-task-sidebar')?.scrollTop || 0})"""


def _open_scene(atlas_page):
    page = open_empty_scene_library(atlas_page)
    page.locator('#scene-name').fill('Desk check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.locator('#render-object-canvas').wait_for(state='visible')
    return page


def test_the_wheel_zooms_the_canvas_about_the_pointer_and_never_scrolls_the_page(atlas_page, tmp_path):
    page = _open_scene(atlas_page)
    page.locator('[data-scene-quick="tavern"]').click()
    page.wait_for_function("AtlasRenderObjects.debug.drawnIds().length > 0")
    objects = "window.CartoVoxSceneStudio.payload().appearance.objects"
    original = page.evaluate(objects)
    assert any(o['name'] == 'Ground' for o in original)
    scene_inspector(page)
    wheel = page.get_by_role('combobox', name='Scroll wheel')
    assert wheel.get_attribute('data-tip')  # its title, held by the page's tooltip (ui-hints.js)
    page.locator('#btn-object-zoom-fit').click()
    wheel.select_option('pan')
    page.locator('#render-object-canvas').focus()
    page.locator('#render-object-viewport').scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'scene-desk.png'))
    port = page.locator('#render-object-viewport').bounding_box()
    x, y = port['x'] + port['width'] * 0.7, port['y'] + port['height'] * 0.4
    before = page.evaluate(POINT_UNDER, [x, y])
    scrolls = page.evaluate(SCROLLS)
    page.mouse.move(x, y)
    pinch(page, -30)
    page.wait_for_function("Number(document.getElementById('render-object-zoom').value) > 1.3")
    page.wait_for_function("w => document.getElementById('render-object-canvas').getBoundingClientRect().width > w * 1.3", arg=before['width'])
    after = page.evaluate(POINT_UNDER, [x, y])
    zoom = float(page.locator('#render-object-zoom').input_value())
    # One proportional step for 30 px of pinch: 2 ** 0.6.
    assert zoom == pytest.approx(1.52, abs=0.02)
    assert after['width'] == pytest.approx(before['width'] * zoom, rel=0.02)
    # The point under the pointer stays under it (within two pixels).
    assert abs(after['fx'] - before['fx']) * after['width'] < 2.5
    assert abs(after['fy'] - before['fy']) * after['width'] < 2.5
    assert page.evaluate(SCROLLS) == scrolls
    wheel.select_option('auto')
    page.locator('#render-object-canvas').focus()
    check_panning(page, x, y, "document.getElementById('render-object-viewport').scrollLeft")
    assert page.evaluate(objects) == original
    assert float(page.locator('#render-object-zoom').input_value()) == zoom
    assert page.evaluate(SCROLLS) == scrolls
    # Zooming out with the wheel goes back to the whole canvas, not past it.
    pinch(page, 200)
    page.wait_for_function("document.getElementById('render-object-zoom').value === '1'")
    assert page.evaluate(SCROLLS) == scrolls
    # The stock steps still step from a wheel zoom between them.
    pinch(page, -15)
    page.wait_for_function("Number(document.getElementById('render-object-zoom').value) > 1.1")
    view = page.get_by_role('group', name='Canvas view', exact=True)
    view.get_by_role('button', name='Zoom in', exact=True).click()
    assert page.locator('#render-object-zoom').input_value() == '2'
    # The stock steps stay; a sheet taller than its window also offers its
    # Whole sheet fit first (5261a7a9), below 1.
    steps = page.locator('#render-object-zoom option').evaluate_all(
        'nodes => nodes.map(n => n.value)')
    assert steps[-3:] == ['1', '2', '4']
    assert all(float(value) < 1 for value in steps[:-3]) and len(steps) <= 4


def test_fullscreen_fills_the_screen_with_the_canvas_and_its_tools(atlas_page, tmp_path):
    page = _open_scene(atlas_page)
    full = page.locator('#scene-fullscreen')
    assert full.is_visible() and full.get_attribute('aria-pressed') == 'false'
    full.click()
    page.wait_for_function("document.getElementById('scene-fullscreen').getAttribute('aria-pressed') === 'true'")
    page.screenshot(path=str(tmp_path / 'scene-fullscreen.png'))
    box = page.evaluate("""() => {
      const r = document.getElementById('scene-authoring-workspace').getBoundingClientRect();
      return {left: r.left, top: r.top, right: r.right, bottom: r.bottom, w: innerWidth, h: innerHeight};
    }""")
    assert box['left'] <= 0.5 and box['top'] <= 0.5
    assert box['right'] >= box['w'] - 0.5 and box['bottom'] >= box['h'] - 0.5
    assert page.locator('#render-object-canvas').is_visible()
    assert full.inner_text() == 'Exit fullscreen'
    # The tools fold beside it and come back.
    scene_inspector(page)
    toggle = page.locator('#scene-inspector-toggle')
    assert toggle.is_visible() and page.locator('#scene-task-sidebar').is_visible()
    width = page.locator('#render-object-viewport').bounding_box()['width']
    toggle.click()
    assert page.locator('#scene-task-sidebar').is_hidden()
    if page.viewport_size['width'] >= 900:
        assert page.locator('#render-object-viewport').bounding_box()['width'] > width + 200
    toggle.click()
    assert page.locator('#scene-task-sidebar').is_visible()
    # Esc leaves; F from the canvas comes back; Esc again.
    page.keyboard.press('Escape')
    page.wait_for_function("document.getElementById('scene-fullscreen').getAttribute('aria-pressed') === 'false'")
    assert not page.locator('#scene-authoring-workspace').evaluate("el => el.classList.contains('is-fullscreen')")
    page.locator('#render-object-canvas').focus()
    page.keyboard.press('f')
    page.wait_for_function("document.getElementById('scene-fullscreen').getAttribute('aria-pressed') === 'true'")
    page.keyboard.press('Escape')
    page.wait_for_function("document.getElementById('scene-fullscreen').getAttribute('aria-pressed') === 'false'")
    # Typing an F into a field is a letter, not Fullscreen.
    page.locator('#scene-tool-search').fill('')
    page.locator('#scene-tool-search').type('f')
    assert full.get_attribute('aria-pressed') == 'false'
    # Back to the library leaves a fullscreen behind.
    full.click()
    page.wait_for_function("document.getElementById('scene-fullscreen').getAttribute('aria-pressed') === 'true'")
    page.locator('#scene-back').evaluate('el => el.click()')
    page.locator('#scene-library').wait_for(state='visible')
    assert not page.evaluate("document.body.classList.contains('scene-canvas-fullscreen')")


def test_scroll_wheel_choice_follows_the_author_between_editors(atlas_page, tmp_path):
    from test_city_builder_tools import BUILDER, generate, open_builder, view_box

    atlas_page.page.evaluate("atlasAppSettings.set({appearance:{theme:'cartovox-dark'}})")
    page = _open_scene(atlas_page)
    page.emulate_media(reduced_motion='reduce')
    scene_inspector(page)
    wheel = page.locator('.canvas-wheel-control select')
    wheel.select_option('zoom')

    def german_control(editor):
        page.evaluate("""() => __atlasInterfaceLanguage.set('de')""")
        page.wait_for_function("document.documentElement.lang==='de'")
        page.get_by_role('combobox', name='Mausrad').wait_for()
        page.wait_for_function("(document.querySelector('.canvas-wheel-control select').dataset.tip || '').includes('Leertaste')")
        wheel.scroll_into_view_if_needed()
        assert wheel.evaluate("""s => {
          const r=s.getBoundingClientRect();
          return r.top>=0 && r.bottom<=innerHeight && r.left>=0 && r.right<=innerWidth &&
                 document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===s;
        }""")
        page.screenshot(path=tmp_path / f'{editor}-wheel-de.png')

    german_control('scene')
    page.evaluate("""() => __atlasInterfaceLanguage.set('en')""")
    page.wait_for_function("document.documentElement.lang==='en'")
    open_builder(atlas_page)
    generate(page, 800)
    page.locator('#city-view-more').click()
    assert wheel.input_value() == 'zoom'
    german_control('city')
    page.locator('#city-view-more').click()
    _, x, y = view_box(page)
    before = page.evaluate(f'{BUILDER}.view.mpp')
    page.mouse.move(x, y)
    # A small smooth scroll normally pans. The author's setting wins.
    page.mouse.wheel(0, -12)
    page.wait_for_function(f'{BUILDER}.view.mpp < {before}')

@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_scene_desk_reserves_the_drawing_width(atlas_page):
    page = _open_scene(atlas_page)
    width = page.viewport_size['width']
    page.set_viewport_size({'width': width, 'height': {960: 640, 1280: 800, 1440: 900}[width]})
    canvas = page.locator('#render-object-canvas').bounding_box()
    port = page.locator('#render-object-viewport').bounding_box()
    assert port['y'] + 260 <= page.viewport_size['height'], port
    if width <= 1280:
        assert canvas['width'] >= .70 * width, canvas
    assert page.locator('#scene-task-sidebar').is_hidden() == (width <= 1280)
    assert page.evaluate("performance.getEntriesByType('resource').some(r => r.name.endsWith('/scene-editor.html'))")
    assert page.locator('.scene-tool-rail kbd').all_inner_texts() == list('VSRWABE')
    scene_inspector(page)
    page.locator('[data-scene-inspector="selection"]').press('ArrowRight')
    assert page.locator('#scene-inspector-arrange').is_visible()
    page.locator('#scene-inspector-toggle').click()
    assert page.locator('#scene-inspector-reopen').bounding_box()['width'] == 40
    assert page.locator('#render-object-canvas').bounding_box()['width'] >= .70 * width


@pytest.mark.viewports('desktop', 'minimum')
def test_hover_identifies_a_feature_without_selecting_it_on_either_desk(atlas_page):
    from test_city_builder_tools import BUILDER, generate, open_builder, view_box

    page = _open_scene(atlas_page)
    page.locator('[data-scene-quick="tavern"]').click()
    page.wait_for_function("AtlasRenderObjects.debug.drawnIds().length > 0")
    port = page.locator('#render-object-viewport')
    target = port.evaluate("""el => {
      const r = el.getBoundingClientRect(), canvas = document.querySelector('#render-object-canvas');
      const inv = canvas.getScreenCTM().inverse();
      const items = new Map(CartoVoxSceneStudio.payload().appearance.objects.map(o => [o.id, o]));
      const topFirst = AtlasRenderObjects.debug.drawnIds().reverse().map(id => items.get(id));
      for (let y = r.top + 10; y < r.bottom; y += 10) {
        for (let x = r.left + 10; x < r.right; x += 10) {
          if (!canvas.contains(document.elementFromPoint(x, y))) continue;
          const p = new DOMPoint(x,y).matrixTransform(inv);
          // Choose visible ink away from another stamp's enlarged pick
          // rectangle. A roof hip and the eave beneath it overlap here.
          const hit = topFirst.find(o => AtlasRenderSpatial.hits(o, p.x, p.y, canvas.viewBox.baseVal.height));
          if (!hit || hit.name === 'Ground') continue;
          if (AtlasRenderObjects.debug.objectsAt(p.x,p.y)[0] === hit.id) return {x, y, name:hit.name};
        }
      }
    }""")
    assert target
    saved = page.evaluate('CartoVoxSceneStudio.payload().appearance.objects')
    page.mouse.move(target['x'], target['y'])
    chip = port.locator('.canvas-hover span')
    chip.wait_for()
    assert chip.inner_text() == target['name']
    assert port.locator('.canvas-hover path').get_attribute('d').endswith('Z')
    page.mouse.move(1, 1)
    chip.wait_for(state='hidden')
    assert page.evaluate('CartoVoxSceneStudio.payload().appearance.objects') == saved

    page.wait_for_function("document.querySelector('#map-document-status').dataset.saveState === 'saved'")
    open_builder(atlas_page)
    generate(page, 3000)
    _, x, y = view_box(page)
    page.evaluate(f"""() => {{
      const view = {BUILDER}.view;
      window.picks = 0;
      const run = view.pool.run.bind(view.pool);
      view.pool.run = (action, ...args) => {{
        if (action === 'pick') window.picks++;
        return run(action, ...args);
      }};
      const canvas = view.canvas, rect = canvas.getBoundingClientRect();
      for (let i = 0; i < 20; i++) canvas.dispatchEvent(new PointerEvent('pointermove',
        {{clientX: rect.x + rect.width / 2 + i, clientY: rect.y + rect.height / 2}}));
    }}""")
    chip = page.locator('#city-view .canvas-hover span')
    chip.wait_for()
    assert page.evaluate('window.picks') == 1
    assert chip.inner_text()
    assert page.locator('#city-view .canvas-hover path').get_attribute('d').startswith('M')
    assert not page.evaluate(f'{BUILDER}.editor.selection')
    page.mouse.move(x, y)
    page.mouse.move(1, 1)
    chip.wait_for(state='hidden')


@pytest.mark.viewports('desktop', 'minimum')
def test_starters_before_blank_and_a_pinned_inspector_survives_tool_changes(atlas_page):
    from playwright.sync_api import expect
    page = open_empty_scene_library(atlas_page)
    starter = page.locator('[data-starter=tavern]')
    expect(starter).to_be_visible()
    previews = page.locator('#scene-starter-choices button canvas')
    expect(previews).to_have_count(6)
    assert previews.evaluate_all('items => new Set(items.map(c => c.toDataURL())).size') == 6
    assert starter.bounding_box()['y'] < page.locator('#scene-blank-setup').bounding_box()['y']
    page.locator('#scene-choose-blank').click()
    expect(page.locator('#scene-name')).to_be_focused()
    page.locator('#scene-name').fill('The Duck')
    starter.click()
    expect(page.locator('#scene-title')).to_have_text('The Duck')
    page.wait_for_function("window.CartoVoxSceneStudio.payload().appearance.objects.length > 10")
    expect(page.locator('#scene-save-state')).to_have_attribute('data-save-state', 'saved')
    scene_inspector(page)
    page.locator('[data-scene-mode=place]').click()
    tool = page.locator('[data-scene-inspector=tool]')
    expect(tool).to_have_attribute('aria-selected', 'true')
    page.locator('#scene-pin-tab').click()
    page.locator('[data-scene-mode=select]').click()
    expect(tool).to_have_attribute('aria-selected', 'true')
    page.locator('#scene-pin-tab').click()
    page.locator('[data-scene-mode=path]').click()
    canvas = page.locator('#render-object-canvas')
    before = page.evaluate('CartoVoxSceneStudio.payload().appearance.objects.length')
    canvas.click(position={'x': 60, 'y': 40})
    canvas.click(position={'x': 120, 'y': 70})
    page.keyboard.press('Escape')
    page.keyboard.press('Enter')
    assert page.evaluate('CartoVoxSceneStudio.payload().appearance.objects.length') == before
    expect(page.locator('#scene-editor')).to_be_visible()
    expect(page.locator('#scene-time-of-day')).to_have_attribute(
        'data-tip', 'Changes the light in this scene. The campaign clock stays where it is.')
