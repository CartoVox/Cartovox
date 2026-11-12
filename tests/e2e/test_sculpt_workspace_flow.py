"""Sculpt's settings and history stay usable while the map remains reachable."""
import re

import pytest
from test_sculpt_protection_flow import raise_sculptor, place

pytestmark = pytest.mark.e2e


def map_camera_and_box(page):
    return page.evaluate("""() => ({
      box:document.getElementById('active-map-img').getBoundingClientRect().toJSON(),
      transform:document.getElementById('map-container').style.transform,
      zoom:state.mapZoom, pan:{...state.mapPan},
      scroll:{x:document.getElementById('map-viewport').scrollLeft,
        y:document.getElementById('map-viewport').scrollTop},
      projection:AtlasMapProjection.activeId(), centre:AtlasMapProjection.centreLongitude()
    })""")


def assert_map_layers_registered(page):
    # Test the actual drawing layers, including the transparent edges of
    # shaped projections. A canvas count alone missed the duplicate world.
    page.wait_for_function("""() => {
      const image = document.getElementById('active-map-img');
      const plate = AtlasMapGeometry.geoRectForImage(image, AtlasEditorBridge.currentGeoFrame());
      const layer = document.querySelector('.map-sharp-layer');
      if (!plate || !layer) return false;
      const box = layer.getBoundingClientRect();
      return ['left','top','width','height'].every(key => Math.abs(box[key]-plate[key]) < 2);
    }""", timeout=10000)
    assert page.locator('.map-sharp-layer').count() == 1
    assert page.evaluate("""() => {
      const plate = AtlasMapGeometry.geoRectForImage(document.getElementById('active-map-img'),
        AtlasEditorBridge.currentGeoFrame());
      return ['sculpt-live-canvas','sculpt-result-overlay','sculpt-delta-overlay'].every(id => {
        const el = document.getElementById(id);
        if (el.classList.contains('hidden')) return true;
        const box = el.getBoundingClientRect();
        return ['left','top','width','height'].every(key => Math.abs(box[key]-plate[key]) < 2);
      });
    }""")


def camera_of(view):
    """The author's camera while the Sculptor is docked: pan, projection and
    scroll. Docking keeps the place in the middle at the same size on screen
    (e3d320d6f), so the zoom number follows the stage's width there."""
    return {'pan': {axis: round(view['pan'][axis], 3) for axis in ('x', 'y')},
            'scroll': view['scroll'], 'projection': view['projection'], 'centre': view['centre']}


def assert_view_back(page, before):
    """Closed, the Sculptor gives the map back its view as it was."""
    now = map_camera_and_box(page)
    assert camera_of(now) == camera_of(before)
    assert now['zoom'] == pytest.approx(before['zoom'], rel=1e-6)
    assert all(now['box'][key] == pytest.approx(before['box'][key], abs=0.5) for key in before['box']), now


def assert_map_beside_sculpt(page):
    """The map's frame starts at the docked column's edge, and nothing of a
    zoomed plate shows to its left, above, beside or below the column."""
    seen = page.evaluate("""() => {
      const panel = document.getElementById('editor-toolbar').getBoundingClientRect();
      const stage = document.getElementById('map-viewport').getBoundingClientRect();
      const left = stage.left + document.getElementById('map-container').offsetLeft;
      const showing = [stage.top + 4, (panel.top + panel.bottom) / 2, stage.bottom - 4]
        .map(y => document.elementFromPoint(left - 3, y))
        .filter(hit => hit?.closest('#map-container')).length;
      return {left, panel: panel.toJSON(), showing};
    }""")
    assert seen['left'] >= seen['panel']['right'], seen
    assert seen['showing'] == 0, seen
    return seen['left'], seen['panel']


@pytest.mark.viewports('desktop', 'laptop',
    reason='Docked column regression; Sculpt docks in the stage only from 900 px wide')
@pytest.mark.parametrize('projection', ['equirectangular', 'equal-earth'])
def test_sculpt_docks_beside_the_map_and_keeps_the_camera_and_tiles_registered(atlas_page, projection):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option(projection)
    atlas_page.wait_for_map_ready()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-zoom-in').click()
    page.locator('#btn-zoom-in').click()
    viewport = page.locator('#map-viewport').bounding_box()
    x, y = viewport['x'] + viewport['width'] * .7, viewport['y'] + viewport['height'] * .5
    page.mouse.move(x, y)
    page.mouse.down(button='right')
    page.mouse.move(x - 70, y + 25, steps=3)
    page.mouse.up(button='right')
    atlas_page.wait_for_map_ready()
    before = map_camera_and_box(page)
    assert before['scroll'] == {'x': 0, 'y': 0}
    assert_map_layers_registered(page)
    for _ in range(3):
        # Open: the map refits to the room right of the column; the
        # author's pan and projection stay as they were, and the place in
        # the middle keeps its size on screen.
        raise_sculptor(page)
        _drawing, panel = assert_map_beside_sculpt(page)
        # Explore opens the narrow column (a one-line pane, R02); a column,
        # not the rail.
        assert panel['width'] >= 300
        assert camera_of(map_camera_and_box(page)) == camera_of(before)
        assert_map_layers_registered(page)
        # Folded to its rail the column is one icon wide and the map takes
        # the room back.
        page.locator('#btn-minimize-sculptor').click()
        _drawing, rail = assert_map_beside_sculpt(page)
        assert rail['width'] <= 64, rail
        assert camera_of(map_camera_and_box(page)) == camera_of(before)
        assert_map_layers_registered(page)
        page.locator('#btn-minimize-sculptor').click()
        assert_map_beside_sculpt(page)
        assert camera_of(map_camera_and_box(page)) == camera_of(before)
        page.locator('#btn-close-sculptor').click()
        assert_view_back(page, before)
        assert_map_layers_registered(page)

    # Reopen with a real pending brush and its live preview, then toggle again.
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    page.wait_for_function('window.mapEditor.live?.ready === true')
    place(page)
    assert page.locator('#sculpt-live-canvas').is_visible()
    assert_map_layers_registered(page)
    page.locator('#btn-close-sculptor').click()
    assert page.locator('#sculpt-live-canvas').is_hidden()
    assert_view_back(page, before)
    raise_sculptor(page)
    assert page.locator('#sculpt-live-canvas').is_visible()
    assert camera_of(map_camera_and_box(page)) == camera_of(before)
    assert_map_layers_registered(page)

    # A real resize must refresh the sharp drawing as well as editor overlays.
    original_size = page.viewport_size
    page.set_viewport_size({'width': original_size['width'] - 180, 'height': original_size['height']})
    assert_map_layers_registered(page)
    atlas_page.wait_for_map_ready()
    page.set_viewport_size(original_size)
    assert_map_layers_registered(page)
    atlas_page.wait_for_map_ready()
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 1
    page.locator('#btn-close-sculptor').click()
    assert_map_layers_registered(page)


@pytest.mark.viewports('desktop', 'laptop',
    reason='The rail is the docked column folded; below 900 px Sculpt is a sheet')
def test_folded_rail_keeps_every_tool_named_and_is_remembered(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator('#btn-minimize-sculptor').click()
    rail = page.locator('#editor-toolbar')
    assert rail.bounding_box()['width'] <= 64
    assert page.get_by_label('Sculpt tool', exact=True).is_hidden()
    assert page.locator('#btn-apply-resimulate').is_hidden()
    # The Crater tool (cc03e1de7) makes 36; Plate motion (d572b427c) and
    # Mountain guide (2a432e05f) make 38; Wear (d8657c272), River carve
    # (7da9971cc), Erode (9fa50e7bf) and Smooth coast (83c47c0e5) make 42;
    # the heightmap Stamp makes 43.
    tools = page.locator('.sculpt-palette [data-tool]')
    assert tools.count() == 43
    # Icons alone, each named for assistive technology and in its tooltip.
    assert tools.evaluate_all("""buttons => buttons.filter(button => {
      const box = button.getBoundingClientRect(), icon = button.querySelector('svg').getBoundingClientRect();
      return !button.dataset.tipName || box.width > 56 || icon.width < 16;
    }).map(button => button.dataset.tool)""") == []
    raise_tool = page.locator('.sculpt-palette').get_by_role('button', name='Raise', exact=True)
    raise_tool.hover()
    tip = page.locator('#ui-tip.is-visible')
    tip.wait_for(state='visible')
    assert tip.locator('strong').inner_text() == 'Raise'
    # A tool chosen on the rail paints on the map beside it.
    raise_tool.click()
    assert page.evaluate('window.mapEditor.activeTool') == 'raise'
    assert_map_beside_sculpt(page)
    page.wait_for_function('window.mapEditor.live?.ready === true')
    place(page)
    page.keyboard.press('ControlOrMeta+z')
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    # The fold control is an icon with its name in its tooltip; folded is
    # remembered when Sculpt closes, across a reload, and back again.
    fold = page.locator('#btn-minimize-sculptor')
    assert fold.get_attribute('aria-pressed') == 'true'
    assert fold.get_attribute('data-tip-name') == 'Show controls'
    page.locator('#btn-close-sculptor').click()
    raise_sculptor(page)
    assert rail.evaluate("el => el.classList.contains('is-minimized')")
    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    assert rail.evaluate("el => el.classList.contains('is-minimized')")
    assert rail.bounding_box()['width'] <= 64
    fold.click()
    assert page.get_by_label('Sculpt tool', exact=True).is_visible()
    assert fold.get_attribute('data-tip-name') is None
    page.locator('#btn-close-sculptor').click()
    raise_sculptor(page)
    assert not rail.evaluate("el => el.classList.contains('is-minimized')")
    assert page.evaluate("localStorage.getItem('cartovox.sculptFolded')") == 'false'


def controls_in_view(page):
    seen = page.evaluate("""() => {
      const panel = document.querySelector('#editor-toolbar').getBoundingClientRect();
      return ['sculpt-tool-select','sculpt-browse-tools','sculpt-open-settings',
        'sculpt-open-preview','btn-undo-edit','btn-redo-edit','btn-apply-resimulate',
        'btn-close-sculptor'].map(id => {
          const element = document.getElementById(id), r = element.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return {id, bounds: r.toJSON(), hit: hit?.id || hit?.className,
            visible: r.width > 0 && r.top >= panel.top && r.bottom <= panel.bottom + 1
            && r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth
            && !!hit && (element === hit || element.contains(hit))};
        });
    }""")
    assert all(row['visible'] for row in seen), seen
    assert page.locator('#btn-apply-resimulate').evaluate("""el => {
      const range = document.createRange(); range.selectNodeContents(el);
      const box = el.getBoundingClientRect();
      return [...range.getClientRects()].every(r => r.left >= box.left && r.right <= box.right
        && r.top >= box.top && r.bottom <= box.bottom);
    }"""), 'The complete review label fits inside its button at enlarged text sizes'
    content = page.locator('.sculpt-scroll-content').bounding_box()
    actions = page.locator('.sculpt-document-actions').bounding_box()
    assert content['height'] >= 60
    assert content['y'] + content['height'] <= actions['y']
    if page.viewport_size['width'] >= 900:
        # Docked: the map starts at the Sculpt column's edge, never under it.
        drawing = page.locator('#active-map-img').bounding_box()
        panel = page.locator('#editor-toolbar').bounding_box()
        assert drawing['x'] >= panel['x'] + panel['width'], (drawing, panel)
    if page.viewport_size['width'] < 900:
        # All latitudes fit the reserved drawing band, including with enlarged
        # text; checking only its centre misses a plate hidden under the desk.
        drawing = page.locator('#active-map-img').bounding_box()
        panel = page.locator('#editor-toolbar').bounding_box()
        assert drawing['y'] + drawing['height'] <= panel['y'], (drawing, panel)
    if page.viewport_size['width'] <= 620:
        # The band is the plate's alone: Saved views and Find places step aside
        # while the Sculptor is open (their row once left the world 50 px tall).
        assert page.locator('#btn-map-views').is_hidden()
        assert drawing['height'] >= 80, drawing


@pytest.mark.parametrize('density', ['compact', 'comfortable'])
def test_tool_discovery_and_persistent_actions(atlas_page, tmp_path, density):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.set_theme('light')
    page.evaluate("density => atlasAppSettings.set({appearance:{density,textScale:1.25}})", density)
    raise_sculptor(page)
    palette = page.locator('.sculpt-palette')
    assert palette.locator('[data-tool]').count() == 43
    assert palette.locator('[data-tool] svg').count() == 43
    palette.get_by_role('button', name='Raise', exact=True).click()
    assert page.evaluate('window.mapEditor.activeTool') == 'raise'
    assert page.locator('.sculpt-selected-icon svg').is_visible()
    assert page.locator('#sculpt-tool-catalogue').is_hidden()
    assert palette.locator('[data-tool] > span').count() == 43
    assert palette.locator('[data-tool] > span').evaluate_all('''labels => labels.every(label => {
      const text = label.getBoundingClientRect();
      const icon = label.previousElementSibling.getBoundingClientRect();
      return getComputedStyle(label).display !== 'none' && text.width > 0 && text.top >= icon.bottom;
    })'''), 'Every tool keeps its name underneath its icon'
    assert palette.locator('[data-tool] > span').evaluate_all(r'''labels => labels.filter(label => {
      const text = label.firstChild;
      if (!text || text.nodeType !== Node.TEXT_NODE) return false;
      return [...text.textContent.matchAll(/\S+/g)].some(word => {
        const range = document.createRange();
        range.setStart(text, word.index); range.setEnd(text, word.index + word[0].length);
        return range.getClientRects().length > 1;
      });
    }).map(label => label.textContent)''') == [], 'Tool names wrap at spaces, not within words'
    picker = page.get_by_label('Sculpt tool', exact=True)
    for tool, title in [('raise','Raise'), ('land','Add island'), ('ridge','Draw a range'),
                        ('protect','Protect'), ('region','Describe a region'), ('road','Draw a road')]:
        picker.select_option(tool)
        assert page.evaluate('window.mapEditor.activeTool') == tool
        assert page.locator('#sculpt-tool-name').inner_text().startswith(title)
        controls_in_view(page)
        assert page.locator('.sculpt-scroll-content').evaluate('el => el.scrollWidth <= el.clientWidth + 1'), tool
    # Every original tool's form must fit beside the illustrated palette.
    for tool in picker.locator('option').evaluate_all('options => options.map(option => option.value)'):
        if tool == 'plate-motion':
            # The fixture world saves no plates: Plate motion (d572b427c)
            # asks for them, is refused and says so in its panel.
            expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
            with page.expect_console_message(lambda message: expected in message.text):
                palette.locator(f'[data-tool="{tool}"]').click()
            page.wait_for_function("window.mapEditor.plateMotion?.loading === false")
            assert 'no saved plates' in page.evaluate('window.mapEditor.plateMotion.error')
            atlas_page.failures.console_errors.remove(expected)
        else:
            palette.locator(f'[data-tool="{tool}"]').click()
        assert page.evaluate('window.mapEditor.activeTool') == tool
        assert page.locator('#sculpt-task-settings').is_visible()
        assert page.locator('#sculpt-task-preview').is_hidden()
        assert page.locator('#sculpt-task-edits').is_hidden()
        assert page.locator('.sculpt-scroll-content').evaluate('el => el.scrollWidth <= el.clientWidth + 1'), tool
    picker.select_option('raise')
    assert page.locator('#editor-radius-slider').is_visible()
    controls_in_view(page)
    page.screenshot(path=str(tmp_path / 'sculpt-settings.png'))

    # Catalogue and native selector both reach the same original tool actions.
    page.get_by_role('button', name='Browse tools', exact=True).click()
    search = page.get_by_role('searchbox', name='Find a Sculpt tool', exact=True)
    search.fill('no-such-terrain-tool')
    assert page.locator('.sculpt-catalogue-head strong').inner_text() == '0 matching tools'
    search.fill('forest')
    catalogue = page.get_by_role('region', name='Browse Sculpt tools', exact=True)
    catalogue.get_by_role('button', name='Clearing', exact=True).click()
    assert picker.input_value() == 'clearing'
    assert catalogue.is_hidden()
    assert palette.locator('[data-tool]').count() == 43
    assert palette.locator('[data-tool="clearing"]').evaluate('''button => {
      const tool = button.getBoundingClientRect(), pane = button.closest('.sculpt-palette').getBoundingClientRect();
      return tool.top >= pane.top && tool.bottom <= pane.bottom;
    }''')
    page.get_by_role('button', name='Browse tools', exact=True).click()
    search.press('Escape')
    assert catalogue.is_hidden()
    assert page.locator('#editor-toolbar').evaluate('el => el.open')
    assert picker.evaluate('el => el === document.activeElement')

    # Nothing pending is nothing to compare: the Compare bar steps aside.
    assert page.locator('#sculpt-open-compare').is_hidden()
    picker.select_option('raise')
    place(page)
    for task in ['Preview','Edits','Compare','Help','Shape']:
        if task in ['Compare', 'Help']:
            if task == 'Compare':
                page.locator('#sculpt-open-edits').click()
            page.locator('#sculpt-open-' + task.lower()).click()
        else:
            # With an edit placed, the Edits tab also says how many are pending.
            page.get_by_role('tablist', name='Sculpt tasks').get_by_role(
                'tab', name=re.compile(rf'^{task}(\s*\d+)?$')).click()
        controls_in_view(page)
    assert page.locator('#sculpt-quick-look').evaluate('el => el.open')
    assert page.locator('#rebuild-drafts-panel').evaluate('el => el.open')
    assert page.locator('#sculpt-shortcuts').evaluate('el => el.open')
    page.locator('#btn-minimize-sculptor').click()
    assert picker.is_hidden()
    page.locator('#btn-minimize-sculptor').click()
    controls_in_view(page)
    page.locator('#btn-close-sculptor').click()
    assert page.evaluate('window.mapEditor.activeTool') == 'view'
    raise_sculptor(page)
    assert palette.locator('[data-tool="view"]').evaluate('''button => {
      const b = button.getBoundingClientRect(), p = button.closest('.sculpt-palette').getBoundingClientRect();
      return b.top >= p.top && b.bottom <= p.bottom;
    }''')


def test_pending_edit_can_be_previewed_and_undone_without_losing_controls(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain')
    page.locator('#editor-radius-slider').fill('800')
    place(page)
    assert page.evaluate('document.activeElement.id') == 'map-container'
    page.keyboard.press('ControlOrMeta+z')
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    assert page.locator('#btn-undo-edit').is_disabled()
    page.keyboard.press('ControlOrMeta+Shift+z')
    page.wait_for_function("window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    assert page.locator('#sculpt-pending-list li').count() == 1
    page.locator('#sculpt-open-preview').click()
    controls_in_view(page)
    page.locator('#sculpt-view-change').click()
    assert page.locator('#sculpt-view-change').get_attribute('aria-pressed') == 'true'
    assert 'changed' in page.locator('#sculpt-preview-summary').inner_text()
    controls_in_view(page)
    page.screenshot(path=str(tmp_path / 'sculpt-preview.png'))
    page.locator('#sculpt-open-edits').click()
    assert page.locator('#sculpt-pending-list').inner_text()
    controls_in_view(page)
    page.locator('#btn-undo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'idle' && !window.mapEditor._previewAbort")
    assert page.locator('#btn-undo-edit').is_disabled()
    assert page.locator('#btn-redo-edit').is_enabled()
    page.locator('#btn-redo-edit').click()
    page.wait_for_function("window.mapEditor.previewStatus === 'ready' && !window.mapEditor._previewAbort")
    assert page.locator('#sculpt-pending-list li').count() == 1
    controls_in_view(page)


def test_task_tabs_preserve_settings_and_all_original_controls(atlas_page):
    from html.parser import HTMLParser
    from pathlib import Path

    class SculptIDs(HTMLParser):
        def __init__(self):
            super().__init__()
            self.collect = False
            self.ids = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if attrs.get('id') == 'editor-toolbar':
                self.collect = True
            if attrs.get('id') == 'render-studio':
                self.collect = False
            if self.collect and attrs.get('id'):
                self.ids.append(attrs['id'])

    source = SculptIDs()
    source.feed((Path(__file__).resolve().parents[2] / 'web/index.html').read_text())
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    assert page.evaluate("""ids => ids.filter(id =>
      document.querySelectorAll(`[id="${id}"]`).length !== 1)
    """, source.ids) == [], 'Mounting must retain every original control exactly once'
    page.locator('.sculpt-palette [data-tool="raise"]').click()
    page.locator('#editor-radius-slider').fill('731')
    page.locator('#editor-intensity-slider').fill('650')
    page.locator('#editor-hardness-slider').fill('0.6')
    page.locator('#editor-keep-coast').check()
    before = page.evaluate("""() => [mapEditor.brushRadiusKm, mapEditor.brushIntensityM,
      mapEditor.brushHardness, mapEditor.brushKeepCoast]""")
    page.locator('#sculpt-open-preview').click()
    assert page.locator('#sculpt-task-settings').is_hidden()
    assert page.locator('#sculpt-quick-look > summary').is_visible()
    page.locator('#btn-sculpt-quick-look').scroll_into_view_if_needed()
    assert page.locator('#btn-sculpt-quick-look').is_visible()
    page.locator('#sculpt-open-edits').click()
    assert page.locator('#sculpt-task-preview').is_hidden()
    assert page.locator('#sculpt-open-compare').is_hidden()
    assert page.locator('#rebuild-drafts-panel').is_hidden()
    place(page)
    page.locator('#sculpt-open-compare').click()
    assert page.locator('#rebuild-drafts-panel').evaluate('el => el.open')
    page.locator('#sculpt-open-help').click()
    assert page.locator('#sculpt-shortcuts').evaluate('el => el.open')
    assert page.locator('#sculpt-task-settings').is_visible()
    page.locator('#sculpt-open-settings').click()
    assert page.evaluate("""() => [mapEditor.brushRadiusKm, mapEditor.brushIntensityM,
      mapEditor.brushHardness, mapEditor.brushKeepCoast]""") == before
    # Keyboard tab navigation never removes the palette or persistent actions.
    tab = page.locator('#sculpt-open-settings')
    tab.focus()
    page.keyboard.press('ArrowRight')
    assert page.locator('#sculpt-open-preview').get_attribute('aria-selected') == 'true'
    assert page.locator('#sculpt-task-preview').is_visible()
    page.keyboard.press('End')
    assert page.locator('#sculpt-task-edits').is_visible()
    page.keyboard.press('Home')
    assert page.locator('#sculpt-task-settings').is_visible()
    controls_in_view(page)
    # Selecting the already active icon from Preview still returns to Shape.
    page.locator('#sculpt-open-preview').click()
    page.locator('.sculpt-palette [data-tool="raise"]').click()
    assert page.locator('#sculpt-task-settings').is_visible()
    assert page.locator('#editor-radius-slider').input_value() == '731'


def test_quick_look_runs_and_comparison_switches_keep_the_pending_edit(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    before = (atlas_page.server.world_dir / 'world_data.npz').read_bytes()
    page.locator('.sculpt-palette [data-tool="mountain"]').click()
    page.locator('#editor-radius-slider').fill('800')
    place(page)
    page.locator('#sculpt-open-preview').click()
    with page.expect_response('**/sculpt-quick-look', timeout=90000) as response:
        page.locator('#btn-sculpt-quick-look').click()
    assert response.value.ok
    page.wait_for_function("document.querySelector('#sculpt-quick-look-result img')?.complete")
    for side in ('before', 'after'):
        page.locator(f'[data-quick-look-side="{side}"]').click()
        assert page.locator(f'[data-quick-look-side="{side}"]').get_attribute('aria-pressed') == 'true'
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length') == 1
    assert (atlas_page.server.world_dir / 'world_data.npz').read_bytes() == before
    controls_in_view(page)
