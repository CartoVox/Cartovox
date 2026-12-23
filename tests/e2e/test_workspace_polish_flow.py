"""Returning to a destination should restore its controls and input mode."""
import re

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'minimum', 'laptop', 'desktop', reason='Check dock overlap and workspace navigation at desktop sizes')]


def test_dock_choices_and_measure_back_over_grid(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-grid').click()
    if page.locator('#map-view-menu[open]').count():
        page.locator('#map-view-menu > summary').click()
    grid = page.locator('#map-viewport > .map-grid-card:not(.continent-grid)')
    expect(grid).to_be_visible()
    page.locator('#btn-export-dropdown').click()
    choices = page.locator('.export-intent > summary, #export-all-formats > summary')
    expect(choices).to_have_count(6)
    hit = """items => items.every(item => {
        const r = item.getBoundingClientRect();
        return r.width && r.height && item.contains(document.elementFromPoint(
          r.x + r.width / 2, r.y + r.height / 2));
    })"""
    assert choices.evaluate_all(hit)
    for summary in choices.all():
        summary.focus()
        expect(summary).to_be_focused()
    page.keyboard.press('Escape')
    expect(grid).to_be_visible()
    page.locator('#map-tools-menu > summary').click()
    tools = page.locator('#map-tools-menu .world-task-action:visible')
    expect(page.locator('#btn-map-measure')).to_be_visible()
    assert tools.count() > 20
    assert tools.evaluate_all(hit)
    page.locator('#btn-nations').hover()
    tip = page.locator('#ui-tip.is-visible')
    expect(tip).to_be_visible()
    bounds = page.locator('#map-tools-menu .map-dock-tool-list').bounding_box()
    box = tip.bounding_box()
    if bounds['x'] >= box['width'] + 16:
        assert box['x'] + box['width'] <= bounds['x']
    expect(page.locator('#btn-ruin-home')).to_be_visible()
    assert tools.evaluate_all("""items => items.filter(item => {
        const icon = getComputedStyle(item, '::before');
        return icon.content !== 'none' && icon.maskImage === 'none';
    }).map(item => item.id)""") == []
    page.locator('#btn-map-measure').click()
    expect(page.locator('#map-measure-panel')).to_be_visible()
    page.locator('#app-back').click()
    expect(page.locator('#map-measure-panel')).to_be_hidden()
    expect(page.locator('#btn-map-measure')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#map-viewport.is-measuring')).to_have_count(0)
    expect(page.locator('#measure-map-overlay')).to_be_hidden()
    expect(page.locator('.map-measure-paused')).to_be_hidden()


def test_back_pauses_two_points_and_inspection_leaves_them_alone(atlas_page):
    from test_map_measurements_flow import _free_row, _map_click

    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-map-measure')
    row = _free_row(page, [.34, .45, .56], [.3, .35, .4, .45, .5, .55])
    assert row is not None
    _map_click(page, .34, row)
    _map_click(page, .45, row)
    points = page.evaluate('state.mapMeasurePoints')
    assert len(points) == 2
    page.locator('#app-back').click()
    strip = page.locator('.map-measure-paused')
    expect(strip).to_contain_text('2 points')
    _map_click(page, .56, row)
    expect(strip).to_contain_text('2 points')
    page.locator('[data-measure-draft=resume]').click()
    expect(strip).to_be_hidden()
    assert page.evaluate('state.mapMeasurePoints') == points
    page.keyboard.press('Alt+ArrowLeft')
    page.locator('[data-measure-draft=discard]').click()
    expect(strip).to_be_hidden()
    atlas_page.open_world_tool('#btn-map-measure')
    assert page.evaluate('state.mapMeasurePoints') == []
    page.keyboard.press('Escape')
    expect(page.locator('#map-measure-panel')).to_be_hidden()


def test_discover_back_keeps_the_query(atlas_page):
    page = atlas_page.page
    page.locator('#discover-open').click()
    search = page.locator('#discover-search')
    search.fill('island')
    panel = page.locator('#tab-discover')
    result = panel.locator('#discover-grid [data-discover-open], #discover-grid [data-discover-use]').first
    expect(result).to_be_visible()
    for shortcut in (True, False):
        result.focus()
        top = panel.evaluate('el => { el.scrollTop = 340; return el.scrollTop; }')
        assert top > 0
        page.locator('#make-open').click()
        expect(page.locator('#tab-make')).to_be_visible()
        if shortcut:
            page.keyboard.press('Alt+ArrowLeft')
        else:
            page.locator('#app-back').click()
        expect(search).to_be_visible()
        expect(search).to_have_value('island')
        expect(result).to_be_focused()
        assert abs(top - panel.evaluate('el => el.scrollTop')) <= 1


def test_write_choice_opens_a_saved_world_in_place(atlas_page):
    page = atlas_page.page
    page.locator('.workspace-btn[data-workspace=write]').click()
    resume = page.locator('[data-write-open]')
    expect(resume).to_be_visible()
    expect(page.locator('.write-recent strong')).to_have_text('Meridian Test World')
    expect(page.locator('#codex-search')).to_be_hidden()
    page.locator('[data-write-library]').click()
    expect(page.locator('#tab-archive')).to_be_visible()
    page.locator('#app-back').click()
    resume.click()
    expect(page.locator('#codex-search')).to_be_visible(timeout=20000)
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    expect(page.locator('.write-welcome')).to_have_count(0)
    page.locator('#app-back').click()
    expect(page.locator('#tab-archive')).to_be_visible()


def test_back_restores_the_reading_position(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('.workspace-btn[data-workspace=write]').click()
    pane = page.locator('#dossier-content')
    expect(pane).to_be_visible()
    # Give the short test fixture a scrollable reading area at every height.
    page.add_style_tag(content='#app #tab-dossier #dossier-content { max-height: 220px; }')
    pane.evaluate('e => e.scrollTop = 125')
    page.wait_for_function("document.getElementById('dossier-content').scrollTop === 125")
    page.locator('.codex-nav-link[data-view=story_hooks]').click()
    expect(page.locator('.codex-nav-link[data-view=story_hooks]')).to_have_class(
        re.compile(r'\bactive\b'))
    page.keyboard.press('Alt+ArrowLeft')
    page.wait_for_function("document.getElementById('dossier-content').scrollTop === 125")


def test_map_commands_are_reachable_at_both_depths(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    menu = page.locator('#map-tools-menu')
    for depth in ('everything', 'essentials'):
        page.evaluate("surface => atlasAppSettings.set({workspace:{surface}})", depth)
        trigger = menu.locator('summary').first
        trigger.focus()
        trigger.press('Enter')
        reveal = menu.locator('[data-depth-more="tools"]')
        if reveal.is_visible() and reveal.get_attribute('aria-expanded') != 'true':
            reveal.press('Enter')
        expect(menu.locator('#btn-ruin-home')).to_be_visible()
        buttons = menu.locator('button.world-task-action:visible:enabled')
        ids = buttons.evaluate_all("items => items.map(b => b.id)")
        assert len(ids) > 20
        if depth == 'everything':
            complete = set(ids)
        else:
            assert complete == set(ids)
        rows = page.evaluate("""() => AtlasCommand.instance.catalogue()
            .filter(c => c.group === 'Map tool').map(c => [c.id, c.previousId])""")
        # A tile that presses a map aid (Compare maps, Time strip, Detail
        # preview) is that aid's command, listed once under the aid.
        aids = page.evaluate("AtlasWorldWorkspace.TOOL_AIDS")
        assert set(aids) <= set(ids)
        for button in buttons.all():
            key = button.get_attribute('id')
            command = aids.get(key, key)
            assert rows.count(['tool:' + command, 'menu:' + command]) == 1, key
            if key in aids:
                assert not any('tool:' + key in row for row in rows), key
            else:
                assert button.get_attribute('data-map-command') == 'tool:' + key
            button.focus()
            expect(button).to_be_focused()
            button.click(trial=True, timeout=4000)
        page.keyboard.press('Escape')
        expect(menu.locator('#btn-map-measure')).to_be_hidden()


def test_pick_mode_retains_instructions_and_releases_the_pointer(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    leave = page.locator('.map-mode-exit')
    coords = page.locator('#map-mouse-coords')
    for index, name in enumerate(('btn-add-hotspot', 'btn-climate-explain', 'btn-region-lens',
                                  'btn-atlas-rectangle', 'btn-turn-world')):
        button = page.locator('#' + name)
        if index == 0:
            page.evaluate("AtlasCommand.instance.run('menu:btn-add-hotspot')")
        else:
            atlas_page.open_world_tool(name)
        expect(button).to_have_attribute('aria-pressed', 'true')
        expect(leave).to_be_visible()
        stage = page.locator('#map-viewport').bounding_box()
        page.mouse.move(stage['x'] + stage['width'] * .54, stage['y'] + stage['height'] * .55)
        expect(coords).to_contain_text(re.compile('place a pin|climate|preview|corner|turn', re.I))
        if index == 1:
            page.keyboard.press('Escape')
        elif index == 2:
            page.locator('#app-back').click()
        else:
            leave.click()
        expect(button).to_have_attribute('aria-pressed', 'false')
        expect(leave).to_be_hidden()
        expect(page.locator('#tab-studio')).to_be_visible()
    atlas_page.open_world_tool('btn-add-hotspot')
    atlas_page.open_world_tool('btn-atlas-rectangle')
    expect(page.locator('#btn-add-hotspot')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#btn-atlas-rectangle')).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('Escape')
    expect(leave).to_be_hidden()


def test_switching_map_modes_keeps_unfinished_measurements(atlas_page):
    from test_map_measurements_flow import _free_row, _map_click

    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-map-measure')
    row = _free_row(page, [.34, .45], [.3, .35, .4, .45, .5, .55])
    assert row is not None
    _map_click(page, .34, row)
    _map_click(page, .45, row)
    points = page.evaluate('state.mapMeasurePoints')
    assert len(points) == 2
    grip = page.locator('#map-measure-panel .map-panel-grip')
    grip.press('Enter')
    expect(page.locator('.map-panel-menu:visible')).to_be_visible()
    page.keyboard.press('Escape')
    expect(grip).to_be_focused()
    assert page.evaluate('state.mapMeasurePoints') == points
    atlas_page.open_world_tool('#btn-atlas-rectangle')
    expect(page.locator('.map-mode-exit')).to_be_visible()
    expect(page.locator('.map-measure-paused')).to_contain_text('2 points')
    assert not page.evaluate('state.mapMeasureEnabled')
    page.locator('[data-measure-draft=resume]').click()
    expect(page.locator('.map-mode-exit')).to_be_hidden()
    assert not page.evaluate('state.atlasRectangleArmed')
    assert page.evaluate('state.mapMeasurePoints') == points
