"""Sculpt's settings and history stay usable while the map remains reachable."""
import re

import pytest
from e2e.browser_helpers import sculpt_map_geometry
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


def assert_full_sculpt_stage(page):
    """The map's layout box spans the viewport at every zoom behind the palette."""
    seen = page.evaluate("""() => {
      const map = document.getElementById('map-container');
      const stage = document.getElementById('map-viewport');
      const panel = document.getElementById('editor-toolbar').getBoundingClientRect();
      return {left: map.offsetLeft, width: map.offsetWidth, stage: stage.clientWidth,
              panel: panel.toJSON()};
    }""")
    assert abs(seen['left']) <= 1 and abs(seen['width'] - seen['stage']) <= 2, seen
    return seen['width'], seen['panel']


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
        # The workbench lies over the map (owner, 17 Dec): the map keeps the
        # whole stage and its middle stays free to sculpt.
        room = sculpt_map_geometry(page)
        assert room['canvasEdges'] == pytest.approx(room['stage'], abs=1), room
        assert room['panelOverMap'] and room['usableMap'], room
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
    change_grip = page.locator('#sculpt-change-bar .map-panel-grip')
    assert change_grip.is_visible()
    if page.viewport_size['width'] >= 900:
        change_grip.press('ArrowRight')
        assert page.locator('#sculpt-change-bar').get_attribute('data-panel-dock') == 'floating'
        change_grip.press('Home')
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


@pytest.mark.viewports('desktop', reason='terrace settings, brush gestures and draft history')
def test_terrace_tools_stage_brushes_and_whole_map_passes(atlas_page):
    import numpy as np

    page = atlas_page.page
    world_data = atlas_page.server.world_dir / 'world_data.npz'
    # Give the fixture a wide inland slope that will produce several treads
    # when quantised. Keep its land mask and offshore heights.
    with np.load(world_data) as data:
        fields = {name: data[name] for name in data.files}
    columns = np.arange(fields['elevation'].shape[1])
    slope = 220 + 130 * np.minimum(columns, columns[-1] - columns)
    fields['elevation'] = np.where(fields['land'], slope, fields['elevation']).astype(np.float32)
    np.savez_compressed(world_data, **fields)
    saved = world_data.read_bytes()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    tools = page.get_by_label('Sculpt tool', exact=True)
    tools.select_option('reterrace')
    page.wait_for_function('window.mapEditor.live?.ready')
    step = page.get_by_label('Step height (m)', exact=True)
    step.fill('300')
    step.press('Tab')

    page.evaluate("() => atlasAppSettings.set({appearance: {units: 'imperial'}})")
    step = page.get_by_label('Step height (ft)', exact=True)
    step.fill('1200')
    step.press('Tab')
    page.locator('#editor-terrace-softness').fill('0')
    place(page)
    assert page.evaluate('mapEditor.pendingEdits.elevation_nudges[0].step_m') == pytest.approx(365.76)

    page.get_by_role('button', name='Stage whole-map pass').click()
    page.wait_for_function("mapEditor.pendingEdits.elevation_nudges[1]?.fill === 'whole'")
    page.evaluate('window.terracedGround = Float64Array.from(mapEditor.live.current())')
    tools.select_option('deterrace')
    place(page)
    page.wait_for_function("mapEditor.pendingEdits.elevation_nudges[2]?.tool === 'deterrace'")
    page.locator('#btn-undo-edit').click()
    page.wait_for_function('mapEditor.pendingEdits.elevation_nudges.length === 2')

    page.get_by_role('button', name='Stage whole-map pass').click()
    page.wait_for_function("mapEditor.pendingEdits.elevation_nudges[2]?.fill === 'whole'")
    assert page.evaluate('mapEditor.live.current().some((z, i) => z !== terracedGround[i])')
    page.locator('#btn-undo-edit').click()
    assert page.evaluate('mapEditor.live.current().every((z, i) => z === terracedGround[i])')
    page.locator('#btn-redo-edit').click()
    page.locator('#sculpt-open-edits').click()
    assert 'Deterrace · Whole map' in page.locator('#sculpt-pending-list').inner_text()
    assert world_data.read_bytes() == saved

    atlas_page.reload()
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.wait_for_function("mapEditor.pendingEdits.elevation_nudges.length === 3")
    assert page.evaluate("""mapEditor.pendingEdits.elevation_nudges.map(op =>
      [op.tool, op.fill || 'line', op.softness ?? null])""") == [
        ['reterrace', 'line', 0], ['reterrace', 'whole', 0], ['deterrace', 'whole', None]]


@pytest.mark.viewports('desktop', reason='A live language switch in the open Sculpt catalogue')
def test_sculpt_catalogue_and_picker_follow_the_interface_language(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator('#sculpt-browse-tools').click()
    catalogue = page.locator('#sculpt-tool-catalogue')
    search = catalogue.locator('input[type=search]')
    search.fill('nonexistent')
    for language in ('de', 'fr', 'es', 'pt', 'pl', 'en'):
        page.evaluate('lang => atlasAppSettings.set({appearance: {language: lang}})', language)
        page.wait_for_function('lang => document.documentElement.lang === lang', arg=language)
        expected = page.evaluate("""() => ({
          heading: AtlasInterfaceLanguage.t('{count} matching tools', {count: 0}),
          groups: [...document.querySelectorAll('.sculpt-tool-group > span[data-i18n]')]
            .map(span => AtlasInterfaceLanguage.t(span.dataset.i18n))
        })""")
        assert catalogue.locator('.sculpt-catalogue-head strong').inner_text() == expected['heading']
        assert page.locator('#sculpt-tool-select optgroup').evaluate_all(
            'groups => groups.map(group => group.label)') == expected['groups']
        assert search.input_value() == 'nonexistent'
    page.evaluate("atlasAppSettings.set({appearance: {language: 'pt'}})")
    catalogue.locator('button').first.click()
    assert page.locator('.sculpt-task-nav button').evaluate_all(
        'buttons => buttons.every(b => b.scrollWidth <= b.clientWidth + 1)')


@pytest.mark.viewports('compact', reason='German tool names must fit beside the settings at phone width')
def test_translated_sculpt_choices_fit_the_picker_and_inspector(atlas_page):
    from clipped_text import format_rows, scan

    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    page.wait_for_function("document.documentElement.lang === 'de'")
    picker = page.locator('#sculpt-tool-select')
    for tool in ('level', 'settlement', 'measured', 'river-line', 'road'):
        picker.select_option(tool)
        clipped = [row for row in scan(page)
                   if row['selector'] in ('#sculpt-tool-select', '#editor-settlement-tier',
                                          '#editor-landform', '#editor-river-line-mode')
                   or row['selector'].startswith('#editor-road-source')]
        assert not clipped, format_rows(clipped)


@pytest.mark.viewports('desktop', reason='The narrow desktop dock must display the selected biome')
def test_docked_biome_field_fits_its_names(atlas_page):
    from clipped_text import format_rows, scan

    page = atlas_page.page
    page.set_viewport_size({'width': 900, 'height': 720})
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    page.locator('#sculpt-tool-select').select_option('biome')
    field = page.locator('#editor-biome-kind')
    field.scroll_into_view_if_needed()
    for biome in ('temperate_forest', 'mediterranean'):
        field.select_option(biome)
        clipped = [row for row in scan(page) if row['selector'] == '#editor-biome-kind']
        assert not clipped, format_rows(clipped)


@pytest.mark.viewports('desktop', reason='Check the expanded side dock at all three desktop sizes')
def test_side_docked_sculpt_tools_fit_two_per_row(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    raise_sculptor(page)
    palette = page.locator('#editor-toolbar .sculpt-palette')
    raise_tool = palette.locator('[data-tool="raise"]')
    lower_tool = palette.locator('[data-tool="lower"]')
    grip = page.locator('#editor-toolbar .map-panel-grip')
    for language, dock, theme in (('en', 'left', 'light'), ('de', 'right', 'dark')):
        atlas_page.set_theme(theme)
        page.evaluate('lang => atlasAppSettings.set({appearance: {language: lang}})', language)
        page.wait_for_function('lang => document.documentElement.lang === lang', arg=language)
        # Sculpt opens floating over the map; dock it to the side under test.
        grip.press('Enter')
        page.locator(f'.map-panel-menu:visible [data-panel-menu-action="dock:{dock}"]').click()
        assert page.locator('#editor-toolbar').get_attribute('data-panel-dock') == dock
        for width, height, scale in ((1440, 900, 1), (1280, 800, 1), (960, 640, 1), (960, 640, 1.25)):
            page.set_viewport_size({'width': width, 'height': height})
            page.evaluate('value => atlasAppSettings.set({appearance: {textScale: value}})', scale)
            # The sticky picker must leave tools reachable, even at the largest text size.
            lower_tool.click(trial=True, timeout=5000)
            if scale == 1:
                first, second = raise_tool.bounding_box(), lower_tool.bounding_box()
                assert second['y'] == pytest.approx(first['y'], abs=1), (width, language, first, second)
                assert second['x'] >= first['x'] + first['width'] - 1
            clipped = palette.locator('.editor-tool-btn:visible').evaluate_all("""buttons => buttons.flatMap(button => {
              const label = button.querySelector('span');
              const range = document.createRange();
              range.selectNodeContents(label);
              const box = button.getBoundingClientRect();
              return [...range.getClientRects()].some(r => r.left < box.left - 1 || r.right > box.right + 1 ||
                r.top < box.top - 1 || r.bottom > box.bottom + 1) ? [label.textContent] : [];
            })""")
            assert not clipped, (width, language, scale, clipped)
