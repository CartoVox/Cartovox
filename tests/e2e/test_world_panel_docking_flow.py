"""Move the real World workbenches around the same saved map."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def overlaps(a, b):
    return (min(a['x'] + a['width'], b['x'] + b['width']) > max(a['x'], b['x']) + 1
            and min(a['y'] + a['height'], b['y'] + b['height']) > max(a['y'], b['y']) + 1)


def check_panel(page, panel, dock):
    expect(panel).to_have_attribute("data-panel-dock", dock)
    grip = panel.locator(".map-panel-grip").first
    grip.click(trial=True)
    box = panel.bounding_box()
    assert box['x'] >= -1 and box['y'] >= -1, box
    assert box['x'] + box['width'] <= page.viewport_size['width'] + 1, box
    assert box['y'] + box['height'] <= page.viewport_size['height'] + 1, box
    if dock != 'floating':
        assert not overlaps(box, page.locator('#map-viewport').bounding_box()), box
    for selector in ('#world-task-rail', '#map-dock', '.map-dock-corner'):
        control = page.locator(selector).first
        if control.is_visible():
            assert not overlaps(box, control.bounding_box()), (selector, box, control.bounding_box())
    return box


@pytest.mark.viewports('desktop', reason='each case sets a concrete window including docked and landscape')
@pytest.mark.parametrize('width,height', [(1440, 900), (1280, 800), (900, 720), (390, 844), (844, 390)])
def test_dock_world_workbenches(atlas_page, width, height):
    page = atlas_page.page
    page.set_viewport_size({'width': width, 'height': height})
    atlas_page.open_fixture_world()
    for opener, panel_id in [
        ('btn-open-sculptor', 'editor-toolbar'), ('btn-open-render', 'render-studio'),
        ('btn-climate-lab', 'climate-lab-panel'), ('btn-coast-lab', 'coast-lab-panel'),
        ('btn-erosion-lab', 'erosion-lab-panel'), ('btn-weather-year', 'weather-year-panel'),
        ('overview', 'world-context-panel'), ('layers', 'generated-map-library'),
    ]:
        if opener == 'overview':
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
            for _ in range(3):
                heights.append(round(check_panel(page, panel, 'bottom')['height']))
                grip.press('Enter')
            assert len(set(heights)) == 3, (panel_id, heights)
        else:
            visited = set()
            for _ in range(4):
                dock = panel.get_attribute('data-panel-dock')
                check_panel(page, panel, dock)
                visited.add(dock)
                grip.press('Enter')
            assert visited == {'left', 'right', 'bottom', 'floating'}
        grip.press('Home')
        close = panel.locator('[data-panel-close],.workbench-close').first
        if close.count() and close.is_visible():
            close.click()
        else:
            page.keyboard.press('Escape')


@pytest.mark.viewports('desktop', reason='pointer capture, persistence and orientation in a single session')
def test_drag_reopen_reset_and_stack_panels(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('btn-open-sculptor')
    panel = page.locator('#editor-toolbar')
    grip = panel.locator('.map-panel-grip')
    home = check_panel(page, panel, 'left')
    head = grip.bounding_box()
    page.mouse.move(head['x'] + head['width']/2, head['y'] + head['height']/2)
    page.mouse.down()
    page.mouse.move(head['x'] + 45, head['y'] + 15, steps=3)
    right = page.locator('.panel-dock-guides [data-zone=right]')
    expect(right).to_be_visible()
    target = right.bounding_box()
    page.mouse.move(target['x'] + target['width']/2, target['y'] + target['height']/2, steps=5)
    expect(right).to_have_class('active')
    page.mouse.up()
    check_panel(page, panel, 'right')
    atlas_page.reload()
    atlas_page.open_world_tool('btn-open-sculptor')
    check_panel(page, panel, 'right')
    grip.press('ArrowLeft')
    check_panel(page, panel, 'floating')
    page.set_viewport_size({'width': 390, 'height': 844})
    check_panel(page, panel, 'bottom')
    page.set_viewport_size({'width': 1440, 'height': 900})
    check_panel(page, panel, 'floating')
    page.evaluate("""() => { localStorage.removeItem('cartovox.mapPanels');
      dispatchEvent(new Event('atlas:preferences-changed')); }""")
    assert abs(check_panel(page, panel, 'left')['x'] - home['x']) < 8
    pin = panel.locator('[data-pin-panel]')
    pin.click()
    atlas_page.open_world_tool('btn-coast-lab')
    coast = page.locator('#coast-lab-panel')
    check_panel(page, coast, 'left')
    tabs = page.locator('.panel-dock-tabs:visible')
    expect(tabs.get_by_role('button')).to_have_count(2)
    tabs.locator('[data-panel=editor-toolbar]').click()
    check_panel(page, panel, 'left')
    expect(coast).to_be_hidden()
