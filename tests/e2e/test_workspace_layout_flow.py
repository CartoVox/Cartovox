"""Rearrange the workspace: move a piece of the World map, keep it, reset it.

Started from the fork's F9 layout editor (owner, 19 Dec: "port for
everyone"). A piece rides along the top or bottom edge of the map, never off
it and never under another piece; the place is the author's, so it is there
again after a reload, and Reset to default layout sends it home.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

PIECES = ('#world-task-rail', '#map-dock-readout', '#map-viewport .map-dock-corner', '#map-dock')


def _box(page, selector):
    return page.locator(selector).first.bounding_box()


def _overlaps(a, b):
    return (min(a['x'] + a['width'], b['x'] + b['width']) > max(a['x'], b['x']) + 1
            and min(a['y'] + a['height'], b['y'] + b['height']) > max(a['y'], b['y']) + 1)


def _tags_clear_of_pieces(page):
    view = page.viewport_size
    tags = page.locator('.workspace-arrange-name')
    expect(tags.first).to_be_visible()
    for index in range(tags.count()):
        tag = tags.nth(index)
        if not tag.is_visible():
            continue
        piece = tag.locator('xpath=ancestor::*[@data-arrange-piece][1]')
        tag_box = tag.bounding_box()
        piece_box = piece.bounding_box()
        assert tag_box and piece_box, (tag.inner_text(), tag_box, piece_box)
        assert tag_box['width'] > 8 and tag_box['height'] > 8, tag_box
        assert not _overlaps(tag_box, piece_box), (tag.inner_text(), tag_box, piece_box)
        assert tag_box['x'] >= -1 and tag_box['y'] >= -1, tag_box
        assert tag_box['x'] + tag_box['width'] <= view['width'] + 1, tag_box
        assert tag_box['y'] + tag_box['height'] <= view['height'] + 1, tag_box
        colour = tag.evaluate('el => getComputedStyle(el).color')
        background = tag.evaluate('el => getComputedStyle(el).backgroundColor')
        assert colour and background and colour != background, (colour, background)


def _laid_out_cleanly(page):
    view = page.viewport_size
    boxes = {selector: _box(page, selector) for selector in PIECES}
    for selector, box in boxes.items():
        assert box, selector
        assert box['x'] >= -1 and box['y'] >= -1, (selector, box)
        assert box['x'] + box['width'] <= view['width'] + 1, (selector, box)
        assert box['y'] + box['height'] <= view['height'] + 1, (selector, box)
    names = list(boxes)
    for index, first in enumerate(names):
        for second in names[index + 1:]:
            assert not _overlaps(boxes[first], boxes[second]), (first, second, boxes)
    return boxes


def _back_on_the_map(atlas_page):
    page = atlas_page.page
    if not page.locator('#tab-studio.active').count():
        atlas_page.open_fixture_world()
    else:
        atlas_page.wait_for_map_ready()


@pytest.mark.viewports('desktop', 'minimum')
def test_move_a_piece_keep_it_and_reset_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    home = _laid_out_cleanly(page)
    corner = '#map-viewport .map-dock-corner'

    # F9 on the map opens the mode: every piece outlined, Done and Reset.
    page.locator('#map-viewport').focus()
    page.keyboard.press('F9')
    mode = page.locator('#workspace-arrange')
    expect(mode).to_be_visible()
    expect(mode.get_by_role('button', name='Done', exact=True)).to_be_visible()
    expect(mode.get_by_role('button', name='Reset to default layout', exact=True)).to_be_visible()
    handle = mode.locator('[data-arrange-piece="corner"]')
    expect(handle).to_be_visible()
    _tags_clear_of_pieces(page)

    # Drag the view controls to the top of the map, a little left of middle.
    start = handle.bounding_box()
    viewport = _box(page, '#map-viewport')
    page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2)
    page.mouse.down()
    page.mouse.move(viewport['x'] + viewport['width'] * 0.45, viewport['y'] + 30, steps=10)
    page.mouse.up()
    mode.get_by_role('button', name='Done', exact=True).click()
    expect(mode).to_be_hidden()

    moved = _laid_out_cleanly(page)
    assert moved[corner]['y'] < viewport['y'] + viewport['height'] / 2, moved[corner]
    assert abs(moved[corner]['y'] - home[corner]['y']) > 40, (home[corner], moved[corner])
    saved = page.evaluate(
        "JSON.parse(localStorage.getItem('cartovox.appPreferences.v1')).workspace.layout")
    assert saved['pieces']['corner']['band'] == 'top', saved

    # Panels that open keep clear of the piece where it now stands.
    atlas_page.open_world_panel()
    panel = _box(page, '#world-context-panel')
    assert not _overlaps(panel, _box(page, corner)), (panel, _box(page, corner))

    # The place is the author's: a reload opens the map with it.
    atlas_page.reload()
    _back_on_the_map(atlas_page)
    page.wait_for_function("() => document.body.classList.contains('has-arranged-workspace')")
    again = _laid_out_cleanly(page)
    assert abs(again[corner]['y'] - moved[corner]['y']) <= 2, (moved[corner], again[corner])
    assert abs(again[corner]['x'] - moved[corner]['x']) <= 2, (moved[corner], again[corner])

    # Reset to default layout sends every piece home.
    page.locator('#map-viewport').focus()
    page.keyboard.press('F9')
    expect(mode).to_be_visible()
    mode.get_by_role('button', name='Reset to default layout', exact=True).click()
    page.keyboard.press('Escape')
    expect(mode).to_be_hidden()
    page.wait_for_function("() => !document.body.classList.contains('has-arranged-workspace')")
    reset = _laid_out_cleanly(page)
    assert abs(reset[corner]['y'] - home[corner]['y']) <= 2, (home[corner], reset[corner])
    assert abs(reset[corner]['x'] - home[corner]['x']) <= 2, (home[corner], reset[corner])


@pytest.mark.viewports('desktop', reason='the keyboard path is the same at every size')
def test_settings_and_the_keyboard_arrange_too(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    home = _box(page, '#map-dock-readout')
    # Settings > Customise is a way in as well as F9.
    page.locator('#app-settings-launcher').click()
    page.locator('[data-settings-section="customise"]').click()
    page.locator('[data-customise-arrange]').click()
    mode = page.locator('#workspace-arrange')
    expect(mode).to_be_visible()
    expect(page.locator('#app-settings')).to_be_hidden()
    # Arrow keys move a focused piece: Up takes the readout to the top.
    handle = mode.locator('[data-arrange-piece="readout"]')
    handle.focus()
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowRight')
    page.wait_for_function("() => document.body.classList.contains('has-arranged-workspace')")
    moved = _laid_out_cleanly(page)
    assert moved['#map-dock-readout']['y'] < home['y'] - 40, (home, moved['#map-dock-readout'])
    # Home on the piece sends it back.
    handle.focus()
    page.keyboard.press('Home')
    page.wait_for_function("() => !document.body.classList.contains('has-arranged-workspace')")
    page.keyboard.press('F9')
    expect(mode).to_be_hidden()
    back = _box(page, '#map-dock-readout')
    assert abs(back['y'] - home['y']) <= 2, (home, back)


@pytest.mark.viewports('minimum', reason='name tags at 960 x 640, German, light and dark')
def test_arrange_name_tags_stay_clear_in_german_and_both_lights(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#app-settings-launcher').click()
    page.locator('#app-settings #interface-language').select_option('de')
    expect(page.locator('html')).to_have_attribute('lang', 'de')
    page.locator('[data-app-settings-close]').click()
    page.locator('#map-viewport').focus()
    page.keyboard.press('F9')
    expect(page.locator('#workspace-arrange')).to_be_visible()
    for theme in ('atlas-light', 'atlas-dark'):
        page.evaluate(
            "theme => document.documentElement.setAttribute('data-app-theme', theme)",
            theme)
        expect(page.locator('html')).to_have_attribute('data-app-theme', theme)
        _tags_clear_of_pieces(page)
    page.keyboard.press('Escape')
