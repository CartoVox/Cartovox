"""Move the real World workbenches around the same saved map."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def choose_panel_menu(page, panel, name, role='menuitemradio', key='click'):
    grip = panel.locator('.map-panel-grip').first
    if key == 'enter':
        grip.focus()
        grip.press('Enter')
    elif key == 'space':
        grip.focus()
        grip.press('Space')
    else:
        grip.click()
    menu = page.locator('.map-panel-menu:visible')
    menu.wait_for(state='visible')
    menu.get_by_role(role, name=name, exact=True).click()
    return menu


def overlaps(a, b):
    return (min(a['x'] + a['width'], b['x'] + b['width']) > max(a['x'], b['x']) + 1
            and min(a['y'] + a['height'], b['y'] + b['height']) > max(a['y'], b['y']) + 1)


def check_panel(page, panel, dock):
    expect(panel).to_have_attribute("data-panel-dock", dock)
    grip = panel.locator(".map-panel-grip").first
    grip.click(trial=True, timeout=5000)
    box = panel.bounding_box()
    assert box['x'] >= -1 and box['y'] >= -1, box
    assert box['x'] + box['width'] <= page.viewport_size['width'] + 1, box
    assert box['y'] + box['height'] <= page.viewport_size['height'] + 1, box
    for selector in ('#world-task-rail', '#map-dock', '#map-dock-readout', '.map-dock-corner'):
        control = page.locator(selector).first
        if control.is_visible():
            assert not overlaps(box, control.bounding_box()), (selector, box, control.bounding_box())
    head = panel.locator('.map-panel-handle').first.bounding_box()
    if head and box['height'] > head['height'] + 28:
        field = panel.locator(
            ':is(button,select,input):enabled:visible:not(.map-panel-handle *):not([type=hidden])'
        ).first
        if field.count():
            field.click(trial=True, timeout=5000)
            grip.scroll_into_view_if_needed()
    return box


@pytest.mark.viewports('desktop', reason='each case sets a concrete window including docked and landscape')
# CartoVox is desktop-only with a 960x640 minimum (owner, 9 Dec); the dock
# menu (DK1/DK2, 14 Dec) is checked at the supported sizes.
@pytest.mark.parametrize('width,height', [(1440, 900), (1280, 800), (960, 640)])
def test_dock_world_workbenches(atlas_page, width, height):
    page = atlas_page.page
    page.set_viewport_size({'width': width, 'height': height})
    atlas_page.open_fixture_world()
    # Panels lie over the map. Opening, docking or closing one never moves
    # or resizes the map (owner, 17 Dec: it re-drew the map each time).
    map_box = page.locator('#map-viewport').bounding_box()
    for opener, panel_id in [
        ('map', 'cell-inspector'), ('btn-open-sculptor', 'editor-toolbar'), ('btn-open-render', 'render-studio'),
        ('btn-climate-lab', 'climate-lab-panel'), ('btn-coast-lab', 'coast-lab-panel'),
        ('btn-erosion-lab', 'erosion-lab-panel'), ('btn-weather-year', 'weather-year-panel'),
        ('overview', 'world-context-panel'), ('layers', 'generated-map-library'),
    ]:
        if opener == 'map':
            atlas_page.wait_for_map_ready()
            page.locator('#active-map-img').dblclick()
            expect(page.locator('#cell-inspector')).to_be_visible()
        elif opener == 'overview':
            atlas_page.open_world_panel()
        elif opener == 'layers':
            atlas_page.open_map_library()
        else:
            atlas_page.open_world_tool(opener)
        panel = page.locator('#' + panel_id)
        grip = panel.locator('.map-panel-grip').first
        expect(grip).to_be_visible()
        if width == 390:
            heights = []
            for option in ('Peek', 'Half height', 'Full height'):
                heights.append(round(check_panel(page, panel, 'bottom')['height']))
                choose_panel_menu(page, panel, option, key='enter')
            assert len(set(heights)) == 3, (panel_id, heights)
        else:
            visited = set()
            bottom_option = 'Bottom left' if width < 1100 else 'Bottom center'
            for option, dock in (('Right', 'right'), (bottom_option, 'bottom'),
                                 ('Float', 'floating'), ('Left', 'left')):
                check_panel(page, panel, panel.get_attribute('data-panel-dock'))
                assert page.locator('#map-viewport').bounding_box() == map_box, panel_id
                visited.add(panel.get_attribute('data-panel-dock'))
                choose_panel_menu(page, panel, option, key='enter')
            check_panel(page, panel, panel.get_attribute('data-panel-dock'))
            visited.add(panel.get_attribute('data-panel-dock'))
            assert visited == {'left', 'right', 'bottom', 'floating'}
        grip.press('Home')
        if panel_id == 'weather-year-panel' and width == 900:
            enlarge = panel.locator('#btn-weather-year-enlarge')
            enlarge.click()
            expect(enlarge).to_have_attribute('aria-pressed', 'true')
            choose_panel_menu(page, panel, 'Float', key='enter')
            expect(enlarge).to_have_attribute('aria-pressed', 'false')
            check_panel(page, panel, 'floating')
            grip.press('Home')
        close = panel.locator('[data-panel-close],.workbench-close').first
        if close.count() and close.is_visible():
            close.click()
        else:
            page.keyboard.press('Escape')


@pytest.mark.viewports('desktop', reason='pointer capture, persistence and orientation in a single session')
def test_drag_reopen_reset_and_stack_panels(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    grip = panel.locator('.map-panel-grip')
    # Sculpt opens floating over the map (owner, 17 Dec), so home is floating.
    home = check_panel(page, panel, 'floating')
    head = grip.bounding_box()
    page.mouse.move(head['x'] + head['width']/2, head['y'] + head['height']/2)
    page.mouse.down()
    page.mouse.move(head['x'] + 45, head['y'] + 15, steps=3)
    right = page.locator('.panel-dock-guides [data-zone=right]')
    expect(right).to_be_visible()
    target = right.bounding_box()
    page.mouse.move(target['x'] + target['width']/2, target['y'] + target['height']/2, steps=5)
    expect(right).to_have_class('active')
    page.screenshot(path=str(tmp_path / 'sculpt-snap-right.png'))
    page.mouse.up()
    check_panel(page, panel, 'right')
    panel.locator(':scope > summary').dblclick(position={'x': 26, 'y': 18})
    check_panel(page, panel, 'floating')
    choose_panel_menu(page, panel, 'Right', key='enter')
    check_panel(page, panel, 'right')
    atlas_page.reload()
    atlas_page.open_fixture_world()
    if not panel.evaluate('el => el.open'):
        atlas_page.open_world_tool('btn-open-sculptor')
    check_panel(page, panel, 'right')
    grip.press('ArrowLeft')
    check_panel(page, panel, 'floating')
    page.set_viewport_size({'width': 390, 'height': 844})
    check_panel(page, panel, 'bottom')
    page.set_viewport_size({'width': 1440, 'height': 900})
    check_panel(page, panel, 'floating')
    zoom = page.context.new_cdp_session(page)
    zoom.send('Emulation.setPageScaleFactor', {'pageScaleFactor': 1.5})
    page.wait_for_function("""() => {
      const r = document.getElementById('editor-toolbar').getBoundingClientRect(), v = visualViewport;
      return v.scale > 1 && r.left >= v.offsetLeft-1 && r.top >= v.offsetTop-1
        && r.right <= v.offsetLeft+v.width+1 && r.bottom <= v.offsetTop+v.height+1;
    }""")
    zoom.send('Emulation.setPageScaleFactor', {'pageScaleFactor': 1})
    page.evaluate('atlasAppSettings.resetAll()')
    assert abs(check_panel(page, panel, 'floating')['x'] - home['x']) < 8
    pin = panel.locator('[data-pin-panel]')
    pin.click()
    atlas_page.open_world_tool('btn-coast-lab')
    coast = page.locator('#coast-lab-panel')
    # A tool opened beside a pinned one never stacks over it as tabs
    # (bbfc415d4): the floating Sculptor leaves the left edge to the Coast Lab.
    assert not overlaps(check_panel(page, coast, 'left'), check_panel(page, panel, 'floating'))
    expect(page.locator('.panel-dock-tabs:visible')).to_have_count(0)
    # Floated, the pinned tool leaves the left edge to the Coast Lab's own dock.
    grip.press('ArrowRight')
    assert not overlaps(check_panel(page, coast, 'left'), check_panel(page, panel, 'floating'))
    coast.locator('.map-panel-grip').press('ArrowRight')
    page.set_viewport_size({'width': 900, 'height': 720})
    assert not overlaps(check_panel(page, coast, 'floating'), check_panel(page, panel, 'floating'))


@pytest.mark.viewports('compact', reason='touch sheet, translated grip and rotation')
def test_touch_sheet_keeps_the_map_and_its_saved_height(atlas_page, tmp_path):
    page = atlas_page.page
    page.set_viewport_size({'width': 390, 'height': 844})
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    page.emulate_media(reduced_motion='reduce')
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'},workspace:{surface:'essentials'}})")
    panel = page.locator('#editor-toolbar')
    grip = panel.locator('.map-panel-grip')
    expect(grip).not_to_have_accessible_name('Move this panel')
    previous = check_panel(page, panel, 'bottom')['height']
    head = grip.bounding_box()
    touch = page.context.new_cdp_session(page)

    def finger(event, x, y):
        touch.send('Input.dispatchTouchEvent', {
            'type': event, 'touchPoints': [] if event == 'touchEnd' else [{'x': x, 'y': y}]})

    x, y = head['x'] + head['width']/2, head['y'] + head['height']/2
    finger('touchStart', x, y)
    finger('touchMove', x, y - 25)
    full = page.locator('.panel-dock-guides [data-zone=full]')
    expect(full).to_be_visible()
    assert full.inner_text() != 'Full height'
    page.screenshot(path=str(tmp_path / 'sculpt-touch-targets.png'))
    target = full.bounding_box()
    finger('touchMove', target['x'] + target['width']/2, target['y'] + target['height']/2)
    finger('touchEnd', 0, 0)
    assert check_panel(page, panel, 'bottom')['height'] > previous
    full_height = panel.bounding_box()['height']
    grip.press('ArrowUp')
    assert check_panel(page, panel, 'bottom')['height'] == full_height
    assert page.locator('#map-viewport').bounding_box()['height'] >= 30
    page.set_viewport_size({'width': 844, 'height': 390})
    check_panel(page, panel, 'right')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert check_panel(page, panel, 'bottom')['height'] > previous


@pytest.mark.viewports('desktop', reason='a native map editor uses the browser top layer')
def test_saved_views_can_move_without_losing_dialog_focus(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-map-views').click()
    panel = page.locator('#saved-map-views')
    grip = panel.locator('.map-panel-grip')
    expect(grip).to_be_visible()
    grip.press('Enter')
    page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemradio', name='Left', exact=True).click()
    check_panel(page, panel, 'left')
    grip.press('Enter')
    page.locator('.map-panel-menu:visible').get_by_role(
        'menuitemradio', name='Right', exact=True).click()
    check_panel(page, panel, 'right')
    assert panel.evaluate("e => e.matches(':modal') && e.contains(document.activeElement)")
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()


@pytest.mark.viewports('desktop', reason='the remaining Tools drawers, including a modeless society dialog')
def test_tools_share_docks_and_keep_their_close_controls(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    for opener, panel_id in [
        ('btn-world-facts', 'world-facts-panel'), ('btn-continents', 'continents-panel'),
        ('btn-regions', 'regions-panel'), ('btn-nations', 'nations-panel'),
        ('btn-director-audit', 'director-audit-panel'), ('btn-planet-advisor', 'planet-advisor-panel'),
        ('btn-deposits', 'deposits-panel'), ('btn-lore-overlay', 'lore-overlay-panel'),
        ('btn-cataclysm-lab', 'cataclysm-lab-panel'), ('btn-ruin-home', 'home-fate-panel'),
        ('btn-trade-flows', 'trade-flows'),
    ]:
        atlas_page.open_world_tool(opener)
        panel = page.locator('#' + panel_id)
        close = panel.locator('[data-panel-close]').first
        grip = panel.locator('.map-panel-grip').first
        expect(grip).to_be_visible()
        for option in ('Right', 'Bottom center', 'Float', 'Left'):
            check_panel(page, panel, panel.get_attribute('data-panel-dock'))
            close.click(trial=True, timeout=5000)
            choose_panel_menu(page, panel, option, key='space')
        check_panel(page, panel, panel.get_attribute('data-panel-dock'))
        close.click()
        expect(panel).to_be_hidden()


@pytest.mark.viewports('compact', reason='an expanded planet card takes a sheet above the phone command bar')
def test_open_planet_card_uses_a_phone_sheet(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    planet = page.locator('#world-planet')
    if not planet.is_visible():
        page.locator('#map-view-menu > summary').click()
        page.locator('#btn-toggle-planet').click()
    if planet.evaluate("el => el.classList.contains('is-folded')"):
        planet.locator('#btn-unfold-planet:visible, #btn-fold-planet:visible').first.click()
    check_panel(page, planet, 'bottom')


@pytest.mark.viewports('desktop', reason='the two map presentations of a local rebuild')
def test_a_local_build_picture_and_its_progress_card_can_move(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    # Supply a checkpoint to the same presenter that receives job updates.
    # Use the saved world's real picture without starting a long rebuild.
    page.evaluate("""() => generationJobsDomain.render({world_id:state.activeWorldId,
      kind:'resimulate', status:'running', progress:30, live_preview:{
        stage:'climate', file:'01_relief.png', label:'Rain and warmth', index:2, count:4}})""")
    picture = page.locator('#map-build-preview')
    choose_panel_menu(page, picture, 'Left', key='enter')
    check_panel(page, picture, 'left')
    picture.locator('#btn-map-build-preview-close').click()
    expect(picture).to_be_hidden()
    page.evaluate("""() => {
      const modal = document.getElementById('generation-modal');
      setBesideMap(modal, true);
      modal.classList.remove('hidden');
    }""")
    progress = page.locator('#generation-modal .modal-content')
    check_panel(page, progress, 'right')
    choose_panel_menu(page, progress, 'Bottom center', key='enter')
    check_panel(page, progress, 'bottom')
    page.evaluate("setBesideMap(document.getElementById('generation-modal'), false)")
    expect(progress.locator('.map-panel-grip')).to_be_hidden()
    expect(progress).not_to_have_attribute('data-panel-dock', 'bottom')


def test_a_tools_heading_leaves_room_for_the_tool_at_the_largest_text(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance: {textScale: 1.25, language: 'de'}})")
    page.locator('#map-tools-menu > summary').click()
    page.locator('#btn-cataclysm-lab').evaluate('node => node.click()')
    head = page.locator('#cataclysm-lab-panel > .explorer-panel-head')
    expect(head).to_be_visible()
    # "Was, wenn hier eine Katastrophe einträfe?" stood a word a line beside the pin.
    page.wait_for_function('''() => {
      const title = document.querySelector('#cataclysm-lab-panel > .explorer-panel-head strong');
      return title.getBoundingClientRect().height < 3.5 * parseFloat(getComputedStyle(title).fontSize) * 1.3;
    }''')
    expect(head.locator('.world-tool-pin')).to_be_visible()
