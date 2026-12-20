"""DK1 + DK2: dock sections, content-sized bands and the panel options menu.

The top and bottom dock bands are split into slots so workbenches and
one-line bars stand beside each other; the ☰ grip opens a menu of docking,
size, padding, text, lock, opacity and Keep open choices, remembered per
panel and workspace.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_sculpt_protection_flow import raise_sculptor

pytestmark = pytest.mark.e2e


def _grip(panel):
    return panel.locator('.map-panel-grip').first


def _open_menu(page, panel, how='click'):
    grip = _grip(panel)
    if how == 'enter':
        grip.focus(); grip.press('Enter')
    elif how == 'space':
        grip.focus(); grip.press('Space')
    elif how == 'f10':
        grip.focus(); grip.press('Shift+F10')
    elif how == 'context':
        grip.click(button='right')
    else:
        grip.click()
    menu = page.locator('.map-panel-menu:visible')
    menu.wait_for(state='visible')
    return menu


def _choose(page, panel, name, how='click', role='menuitemradio'):
    menu = _open_menu(page, panel, how)
    menu.get_by_role(role, name=name, exact=True).click()
    page.locator('.map-panel-menu:visible').wait_for(state='hidden')
    return menu


def _box(page, selector):
    return page.locator(selector).bounding_box()


def _overlaps(a, b):
    return (min(a['x'] + a['width'], b['x'] + b['width']) > max(a['x'], b['x']) + 1
            and min(a['y'] + a['height'], b['y'] + b['height']) > max(a['y'], b['y']) + 1)


def _open_coast(page, atlas_page):
    atlas_page.open_world_tool('btn-coast-lab')
    panel = page.locator('#coast-lab-panel')
    panel.wait_for(state='visible')
    return panel


def _clear_menus(page):
    while page.locator('.map-panel-menu:visible').count():
        page.keyboard.press('Escape')


@pytest.mark.viewports('desktop', 'minimum', reason='dock slots and band heights at the desktop sizes')
def test_dock_slots_drag_keyboard_and_content_band(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    editor = page.locator('#editor-toolbar')
    expect(editor).to_be_visible()
    # Keep the sculptor open while the second workbench opens beside it.
    _choose(page, editor, 'Keep open', role='menuitemcheckbox')
    wait = page.wait_for_function("window.pinnedWorldPanel?.() === 'editor-toolbar'")
    coast = _open_coast(page, atlas_page)
    assert editor.is_visible() and coast.is_visible()

    # Drag the Sculptor to a top slot.
    grip = _grip(editor)
    start = grip.bounding_box()
    page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2)
    page.mouse.down()
    page.mouse.move(start['x'] + 45, start['y'] + 15, steps=3)
    target = page.locator('.panel-dock-guides [data-zone="top-left"]')
    target.wait_for(state='visible')
    tb = target.bounding_box()
    page.mouse.move(tb['x'] + tb['width'] / 2, tb['y'] + tb['height'] / 2, steps=5)
    expect(target).to_have_class('active')
    page.mouse.up()
    expect(editor).to_have_attribute('data-panel-dock', 'top')
    expect(editor).to_have_attribute('data-panel-slot', 'left')

    # Dock the Coast Lab to the neighbouring top slot by the keyboard menu.
    _choose(page, coast, 'Top right', how='enter')
    expect(coast).to_have_attribute('data-panel-dock', 'top')
    expect(coast).to_have_attribute('data-panel-slot', 'right')
    eb, cb = editor.bounding_box(), coast.bounding_box()
    mb = _box(page, '#map-viewport')
    assert not _overlaps(eb, cb), (eb, cb)
    assert abs(eb['y'] - cb['y']) <= 1
    assert eb['x'] + eb['width'] <= cb['x'] + 1
    # Panels lie over the map; a top dock sits on the map's top edge.
    assert _overlaps(eb, mb) and _overlaps(cb, mb), (eb, cb, mb)
    assert eb['y'] >= mb['y'] - 1 and cb['y'] >= mb['y'] - 1
    assert eb['y'] < mb['y'] + mb['height'] / 2 and cb['y'] < mb['y'] + mb['height'] / 2
    top_band = eb['height']

    # Both can move to the bottom band: one by keyboard, one by drag.
    _choose(page, coast, 'Bottom right', how='space')
    expect(coast).to_have_attribute('data-panel-dock', 'bottom')
    grip = _grip(editor)
    start = grip.bounding_box()
    page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2)
    page.mouse.down()
    page.mouse.move(start['x'] + 30, start['y'] + 15, steps=3)
    target = page.locator('.panel-dock-guides [data-zone="bottom-left"]')
    target.wait_for(state='visible')
    tb = target.bounding_box()
    page.mouse.move(tb['x'] + tb['width'] / 2, tb['y'] + tb['height'] / 2, steps=5)
    expect(target).to_have_class('active')
    page.mouse.up()
    expect(editor).to_have_attribute('data-panel-dock', 'bottom')
    expect(editor).to_have_attribute('data-panel-slot', 'left')
    eb, cb = editor.bounding_box(), coast.bounding_box()
    mb = _box(page, '#map-viewport')
    assert not _overlaps(eb, cb), (eb, cb)
    assert abs(eb['y'] - cb['y']) <= 1
    assert eb['x'] + eb['width'] <= cb['x'] + 1
    assert _overlaps(eb, mb) and _overlaps(cb, mb), (eb, cb, mb)
    assert eb['y'] + eb['height'] <= mb['y'] + mb['height'] + 1
    assert eb['y'] + eb['height'] > mb['y'] + mb['height'] / 2
    assert eb['height'] > 0 and top_band > 0


@pytest.mark.viewports('desktop', reason='a pending-edit legend line at every supported desktop size')
def test_a_one_line_legend_band_is_thin_and_grows_with_content(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    page.evaluate("window.mapEditor.addElevationNudge(0, 0, 400, 500)")
    page.wait_for_function("window.mapEditor.pendingEdits.elevation_nudges.length === 1")
    bar = page.locator('#sculpt-change-bar')
    bar.wait_for(state='visible')
    _choose(page, bar, 'Bottom left', how='enter')
    expect(bar).to_have_attribute('data-panel-dock', 'bottom')
    thin = bar.bounding_box()['height']
    assert 24 <= thin <= 120, thin
    mb = _box(page, '#map-viewport')
    bb = bar.bounding_box()
    assert _overlaps(bb, mb), (bb, mb)
    assert bb['y'] + bb['height'] <= mb['y'] + mb['height'] + 1
    assert bb['y'] + bb['height'] > mb['y'] + mb['height'] / 2
    editor = page.locator('#editor-toolbar')
    _choose(page, editor, 'Bottom right', how='enter')
    expect(editor).to_have_attribute('data-panel-dock', 'bottom')
    grown = bar.bounding_box()['height']
    assert grown > thin, (thin, grown, bar.bounding_box(), editor.bounding_box())


@pytest.mark.viewports('desktop', reason='every menu action and its saved state')
def test_panel_menu_open_keys_every_action_persistence_and_reset(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    grip = _grip(panel)
    # Every way in opens the same menu, and Escape returns focus to the grip.
    for how in ('click', 'enter', 'space', 'f10', 'context'):
        menu = _open_menu(page, panel, how)
        assert menu.get_by_role('menu').count() == 0  # menu itself is the role=menu
        expect(menu).to_have_attribute('role', 'menu')
        assert menu.get_by_role('menuitemradio', name='Left', exact=True).count() == 1, (how, menu.inner_text())
        page.keyboard.press('Escape')
        expect(menu).to_be_hidden()
        expect(grip).to_be_focused()

    # Dock to every edge and slot, then reset position.
    for name, dock, slot in (('Left', 'left', None), ('Right', 'right', None),
                             ('Top left', 'top', 'left'), ('Bottom center', 'bottom', 'center')):
        _choose(page, panel, name, how='enter')
        expect(panel).to_have_attribute('data-panel-dock', dock)
        if slot:
            expect(panel).to_have_attribute('data-panel-slot', slot)
        else:
            assert panel.get_attribute('data-panel-slot') is None
        box = panel.bounding_box()
        assert box['x'] >= -1 and box['y'] >= -1
        assert box['x'] + box['width'] <= 1441 and box['y'] + box['height'] <= 1001
    # Float, then size presets and the free resize handle.
    _choose(page, panel, 'Float')
    expect(panel).to_have_attribute('data-panel-dock', 'floating')
    sizes = {}
    for name in ('Small window', 'Medium window', 'Large window'):
        _choose(page, panel, name)
        sizes[name] = (round(panel.bounding_box()['width']), round(panel.bounding_box()['height']))
    assert sizes['Small window'][0] < sizes['Medium window'][0] < sizes['Large window'][0]
    handle = panel.locator('.map-panel-resize')
    hb = handle.bounding_box()
    before = panel.bounding_box()
    page.mouse.move(hb['x'] + hb['width'] / 2, hb['y'] + hb['height'] / 2)
    page.mouse.down()
    page.mouse.move(hb['x'] + 90, hb['y'] + 70, steps=5)
    page.mouse.up()
    page.wait_for_timeout(150)
    resized = panel.bounding_box()
    assert resized['width'] > before['width'] + 40 and resized['height'] > before['height'] + 30, (before, resized)

    # Padding, wrapping and colour availability.
    _choose(page, panel, 'Compact padding')
    expect(panel).to_have_attribute('data-panel-padding', 'compact')
    compact = panel.locator('.sculptor-body').evaluate("el => getComputedStyle(el).paddingTop")
    _choose(page, panel, 'Comfortable padding')
    expect(panel).to_have_attribute('data-panel-padding', 'comfortable')
    comfortable = panel.locator('.sculptor-body').evaluate("el => getComputedStyle(el).paddingTop")
    assert compact != comfortable
    _choose(page, panel, 'Scroll text')
    expect(panel).to_have_attribute('data-panel-text', 'scroll')
    assert panel.locator('.sculptor-body').evaluate("el => getComputedStyle(el).whiteSpace") == 'nowrap'
    _choose(page, panel, 'Wrap text')
    expect(panel).to_have_attribute('data-panel-text', 'wrap')
    assert panel.locator('.sculptor-body').evaluate("el => getComputedStyle(el).whiteSpace") != 'nowrap'

    # Opacity applies only while floating.
    menu = _open_menu(page, panel, 'enter')
    menu.locator('input[data-panel-opacity]').fill('60')
    page.wait_for_timeout(100)
    assert panel.evaluate("el => Number(getComputedStyle(el).opacity)") == pytest.approx(0.6, abs=.02)
    _choose(page, panel, 'Left')
    expect(panel).to_have_attribute('data-panel-dock', 'left')
    assert panel.evaluate("el => getComputedStyle(el).opacity") == '1'

    # Lock blocks dragging and resizing; unlocking restores both.
    _choose(page, panel, 'Float')
    _choose(page, panel, 'Lock panel', role='menuitemcheckbox')
    expect(panel).to_have_attribute('data-panel-locked', 'true')
    locked = panel.bounding_box()
    hb = panel.locator('.map-panel-handle').bounding_box()
    page.mouse.move(hb['x'] + 60, hb['y'] + 10)
    page.mouse.down(); page.mouse.move(hb['x'] + 180, hb['y'] + 80, steps=4); page.mouse.up()
    page.wait_for_timeout(150)
    assert panel.is_visible() and panel.bounding_box() == locked
    rh = panel.locator('.map-panel-resize').bounding_box()
    page.mouse.move(rh['x'] + rh['width'] / 2, rh['y'] + rh['height'] / 2)
    page.mouse.down(); page.mouse.move(rh['x'] + 90, rh['y'] + 70, steps=4); page.mouse.up()
    page.wait_for_timeout(150)
    assert panel.bounding_box() == locked
    _choose(page, panel, 'Unlock panel', role='menuitemcheckbox')
    expect(panel).to_have_attribute('data-panel-locked', 'false')

    # Keep open survives another tool opening.
    _choose(page, panel, 'Keep open', role='menuitemcheckbox')
    page.wait_for_function("window.pinnedWorldPanel?.() === 'editor-toolbar'")
    coast = _open_coast(page, atlas_page)
    assert panel.is_visible() and coast.is_visible()
    _open_menu(page, panel, 'enter')
    assert page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemcheckbox', name='Keep open', exact=True).get_attribute('aria-checked') == 'true'
    page.keyboard.press('Escape')

    # Per workspace and after reload: the panel keeps its saved settings.
    _choose(page, panel, 'Float')
    _choose(page, panel, 'Small window')
    _choose(page, panel, 'Compact padding')
    _choose(page, panel, 'Scroll text')
    _choose(page, panel, 'Lock panel', role='menuitemcheckbox')
    menu = _open_menu(page, panel, 'enter')
    menu.locator('input[data-panel-opacity]').fill('60')
    page.keyboard.press('Escape')
    saved = panel.bounding_box()
    page.evaluate("switchTab('explorer')")
    page.wait_for_function("document.body.dataset.activeWorkspace === 'create'")
    page.evaluate("switchTab('studio')")
    page.wait_for_function("document.body.dataset.activeWorkspace === 'world'")
    assert float(panel.evaluate("el => getComputedStyle(el).opacity")) == pytest.approx(0.6, abs=.02)
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    expect(panel).to_be_visible()
    expect(panel).to_have_attribute('data-panel-dock', 'floating')
    expect(panel).to_have_attribute('data-panel-padding', 'compact')
    expect(panel).to_have_attribute('data-panel-text', 'scroll')
    expect(panel).to_have_attribute('data-panel-locked', 'true')
    assert panel.evaluate("el => Number(getComputedStyle(el).opacity)") == pytest.approx(0.6, abs=.02)
    assert abs(panel.bounding_box()['width'] - saved['width']) <= 4
    page.wait_for_function("window.pinnedWorldPanel?.() === 'editor-toolbar'")
    _open_menu(page, panel, 'enter')
    assert page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemcheckbox', name='Keep open', exact=True).get_attribute('aria-checked') == 'true'
    page.keyboard.press('Escape')

    # Reset all panels lives in the layout presets and clears the saved state.
    page.evaluate("atlasLayout.open()")
    drawer = page.locator('#layout-drawer')
    drawer.wait_for(state='visible')
    drawer.locator('[data-layout-reset-panels]').click()
    page.wait_for_timeout(200)
    expect(panel).to_have_attribute('data-panel-dock', 'floating')
    expect(panel).to_have_attribute('data-panel-padding', 'comfortable')
    expect(panel).to_have_attribute('data-panel-text', 'wrap')
    expect(panel).to_have_attribute('data-panel-locked', 'false')
    assert panel.evaluate("el => getComputedStyle(el).opacity") == '1'
    assert page.evaluate("localStorage.getItem('cartovox.mapPanels')") is None


def _ring_world():
    from world.config import PlanetConfig
    from world.flat_world import build
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root

    world_id = 'world_dk_ring_sheet'
    world_dir = Path(worlds_root()) / world_id
    if not (world_dir / 'world_data.npz').exists():
        build(PlanetConfig(width=360, height=90, world_shape='flat', flat_edge='ring', seed=11,
                           ring_landform='many', out_dir=str(world_dir),
                           flat_width_km=24000.0, flat_height_km=6000.0))
        ensure_manifest(str(world_dir), world_id=world_id, seed=11, name=world_id,
                        project_status='completed')
        record_revision(str(world_dir), kind='generate', label='Ring',
                        resolved_config=read_json(str(world_dir / 'world_config.json'), {}))
        rebuild_index()
    return world_dir


@pytest.mark.viewports('desktop', 'minimum', reason='the wide ring sheet stays put while panels dock over it')
def test_a_ringworld_sheet_fits_to_width_and_panels_use_the_freed_band(atlas_page):
    page = atlas_page.page
    _ring_world()
    atlas_page.reload()
    card = page.locator('#archive-grid button.card-media-open[data-world-id="world_dk_ring_sheet"]')
    card.wait_for(state='visible')
    card.click()
    page.locator('#tab-studio.active').wait_for(state='visible', timeout=240_000)
    page.wait_for_function("document.getElementById('active-world-title')?.textContent?.includes('world_dk_ring_sheet')")
    atlas_page.wait_for_map_ready()

    def sheet_rect():
        return page.evaluate("""() => {
          const img = document.getElementById('active-map-img');
          const r = AtlasMapGeometry.geoRectForImage(img, AtlasEditorBridge.currentGeoFrame());
          return r ? {x: r.left, y: r.top, width: r.width, height: r.height} : null;
        }""")

    before_map = _box(page, '#map-viewport')
    before_sheet = sheet_rect()
    assert before_sheet and before_sheet['width'] > before_sheet['height'] * 1.5, before_sheet
    raise_sculptor(page)
    panel = page.locator('#editor-toolbar')
    _choose(page, panel, 'Bottom left', how='enter')
    expect(panel).to_have_attribute('data-panel-dock', 'bottom')
    page.wait_for_timeout(250)
    after_map = _box(page, '#map-viewport')
    after_sheet = sheet_rect()
    pb = panel.bounding_box()
    # Panels lie over the map; docking one never moves or resizes the map.
    assert after_map == before_map, (before_map, after_map)
    assert after_sheet and abs(after_sheet['width'] - before_sheet['width']) <= 2.5, (before_sheet, after_sheet)
    assert abs(after_sheet['y'] - before_sheet['y']) <= 2.5, (before_sheet, after_sheet)
    assert _overlaps(pb, after_map), (pb, after_map)
    assert pb['y'] + pb['height'] <= after_map['y'] + after_map['height'] + 1, (pb, after_map)
    assert pb['y'] + pb['height'] > after_map['y'] + after_map['height'] / 2, (pb, after_map)

    _choose(page, panel, 'Top right', how='enter')
    expect(panel).to_have_attribute('data-panel-dock', 'top')
    page.wait_for_timeout(250)
    top_map = _box(page, '#map-viewport')
    top_sheet = sheet_rect()
    tb = panel.bounding_box()
    assert top_map == before_map, (before_map, top_map)
    assert top_sheet and abs(top_sheet['width'] - before_sheet['width']) <= 2.5
    assert abs(top_sheet['y'] - before_sheet['y']) <= 2.5, (before_sheet, top_sheet)
    assert _overlaps(tb, top_map), (tb, top_map)
    assert tb['y'] >= top_map['y'] - 1
    assert tb['y'] < top_map['y'] + top_map['height'] / 2


@pytest.mark.viewports('desktop', reason='two instruments share one dock slot as tabs')
def test_tab_stacking_is_kept_for_two_instruments_in_one_slot(atlas_page):
    """DK0: the tab-row code still has a journey, so keeping it is verified."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    grid = page.locator('.map-grid-card')
    expect(grid).to_be_visible()
    _choose(page, grid, 'Bottom left', how='enter')
    page.evaluate("document.getElementById('btn-map-minimap').click()")
    mini = page.locator('.map-minimap')
    expect(mini).to_be_visible()
    _choose(page, mini, 'Bottom left', how='enter')
    expect(grid).to_have_attribute('data-panel-dock', 'bottom')
    expect(grid).to_have_attribute('data-panel-slot', 'left')
    expect(mini).to_have_attribute('data-panel-slot', 'left')
    tabs = page.locator('.panel-dock-tabs:visible')
    expect(tabs).to_have_count(1)
    buttons = tabs.locator('button')
    expect(buttons).to_have_count(2)
    rows = tabs.locator('button[aria-pressed="true"]')
    expect(rows).to_have_count(1)
    first = rows.get_attribute('data-panel')
    other = next(button for button in buttons.evaluate_all('els => els.map(e => e.dataset.panel)')
                 if button != first)
    tabs.locator(f'button[data-panel="{other}"]').click()
    page.wait_for_function("key => document.querySelector('.panel-dock-tabs button[aria-pressed=\"true\"]')?.dataset.panel === key", arg=other)
    inactive = page.locator(f'.map-grid-card.panel-dock-inactive, .map-minimap.panel-dock-inactive')
    expect(inactive).to_have_count(1)


@pytest.mark.viewports('desktop', reason='all supported desktop sizes, languages and themes are swept in one journey')
def test_panel_menu_fits_every_desktop_size_language_and_theme(atlas_page):
    from clipped_text import format_rows, scan

    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    for language in ('en', 'de', 'fr', 'es', 'pt', 'pl'):
        page.evaluate("lang => atlasAppSettings.set({appearance: {language: lang}})", language)
        page.wait_for_function("lang => document.documentElement.lang === lang", arg=language)
        for theme in ('light', 'dark'):
            atlas_page.set_theme(theme)
            for width, height in ((1440, 1000), (1280, 800), (960, 640)):
                page.set_viewport_size({'width': width, 'height': height})
                menu = _open_menu(page, panel, 'enter')
                box = menu.bounding_box()
                assert box and box['x'] >= 0 and box['y'] >= 0, (language, theme, width, box)
                assert box['x'] + box['width'] <= width + 1, (language, theme, width, box)
                assert box['y'] + box['height'] <= height + 1, (language, theme, width, box)
                text = menu.inner_text()
                assert '...' not in text and '…' not in text
                clipped = [row for row in scan(page)
                           if any(token in row['selector'] for token in (
                               'map-panel-menu', 'editor-toolbar', 'sculpt-'))]
                assert not clipped, (language, theme, width, format_rows(clipped))
                page.keyboard.press('Escape')


@pytest.mark.viewports('desktop', reason='restore a large window on a smaller display and use the panel from the keyboard')
def test_panel_options_traverse_resize_and_reset_only_this_panel(atlas_page):
    page = atlas_page.page
    page.evaluate("""() => localStorage.setItem('cartovox.mapPanels', JSON.stringify({
      'editor-toolbar': {dock:'floating', x:5000, y:-2000, size:{w:1480,h:1000}},
      'weather-year-panel': {dock:'left', padding:'compact'}
    }))""")
    page.set_viewport_size({'width': 960, 'height': 640})
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    expect(panel).to_have_attribute('data-panel-dock', 'floating')
    for item in (panel, _grip(panel), panel.locator('.map-panel-resize')):
        expect(item).to_be_in_viewport(ratio=.99)
    menu = _open_menu(page, panel, 'enter')
    page.keyboard.press('ArrowRight')
    expect(menu.get_by_role('menuitemradio', name='Small window')).to_be_focused()
    page.keyboard.press('ArrowLeft')
    expect(menu.get_by_role('menuitemradio', name='Left', exact=True)).to_be_focused()
    page.keyboard.press('End')
    expect(menu.locator('input[data-panel-opacity]')).to_be_focused()
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(_grip(panel)).to_be_focused()
    _choose(page, panel, 'Small window')
    resize = panel.locator('.map-panel-resize')
    assert resize.evaluate('el => el.tabIndex') == 0
    resize.focus()
    before = panel.bounding_box()['width']
    page.keyboard.press('ArrowRight')
    assert panel.bounding_box()['width'] > before
    page.keyboard.press('ArrowLeft')
    assert abs(panel.bounding_box()['width'] - before) <= 1
    _choose(page, panel, 'Lock panel', role='menuitemcheckbox')
    assert resize.evaluate('el => el.tabIndex') == -1
    _choose(page, panel, 'Reset this panel', role='menuitem')
    expect(panel).to_have_attribute('data-panel-locked', 'false')
    saved = page.evaluate("JSON.parse(localStorage.getItem('cartovox.mapPanels')).workspaces.world")
    assert 'editor-toolbar' not in saved
    assert saved['weather-year-panel'] == {'dock': 'left', 'padding': 'compact'}
