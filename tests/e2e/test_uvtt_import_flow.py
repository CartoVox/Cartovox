"""A Universal VTT battle map (.dd2vtt) brought into Scene Studio (CS-VTT).

The author picks "Add a VTT battle map" where map images are added, gets a
scene with the file's grid, walls, doors and lights, imports a second map as
a child of it from Scene navigation, and a damaged file is refused in the
reader's language without making a scene.
"""
import json

import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_standalone_scene_flow import navigating
from test_uvtt_import import dungeondraft

pytestmark = pytest.mark.e2e


def scenes(page):
    return page.evaluate("async () => (await (await fetch('/api/scenes')).json()).scenes")


def test_a_dd2vtt_map_becomes_a_scene_and_a_child_scene_and_a_damaged_one_is_refused(atlas_page, tmp_path):
    page = atlas_page.page
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    expect(page.locator('#scene-create-submit')).to_be_enabled()
    button = page.locator('label:has(#scene-vtt-import)')
    expect(button).to_be_visible()
    expect(button).to_contain_text('Add a VTT battle map')
    # The label reads whole at every window size, 960 x 640 included.
    assert button.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1')

    crypt = tmp_path / 'Sunken crypt.dd2vtt'
    crypt.write_text(json.dumps(dungeondraft()), encoding='utf-8')
    page.locator('#scene-vtt-import').set_input_files(crypt)
    expect(page.locator('#scene-title')).to_have_text('Sunken crypt', timeout=60000)
    expect(page.locator('#scene-transfer-status')).to_contain_text(
        'Walls: 2, low walls: 1, doors: 3, lights: 2, grid: 20 × 12 squares')
    rows = scenes(page)
    crypt_scene = next(row for row in rows if row['name'] == 'Sunken crypt')
    assert crypt_scene['imported_map']

    # A second battle map under the open scene, as a site's lower level.
    reveal(page, '#scene-child-vtt-import')
    child_button = page.locator('label:has(#scene-child-vtt-import)')
    child_button.scroll_into_view_if_needed()
    expect(child_button).to_be_visible()
    assert child_button.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1')
    cellar = tmp_path / 'Cellar.uvtt'
    cellar.write_text(json.dumps(dungeondraft(format=0.2)), encoding='utf-8')
    page.locator('#scene-child-vtt-import').set_input_files(cellar)
    expect(page.locator('#scene-title')).to_have_text('Cellar', timeout=60000)
    child = next(row for row in scenes(page) if row['name'] == 'Cellar')
    assert child['parent']['id'] == crypt_scene['id']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

    # A damaged file, read in German: refused, and nothing is made.
    before = len(scenes(page))
    page.locator('#scene-back').click()
    page.evaluate("""dispatchEvent(new CustomEvent('atlas:preferences-changed',
        {detail: {preferences: {appearance: {language: 'de'}}}}))""")
    page.wait_for_function("window.__atlasInterfaceLanguage?.language() === 'de'")
    broken = tmp_path / 'Broken.dd2vtt'
    broken.write_text('{"resolution": {"map_size": {"x": 0, "y": 4}, "pixels_per_grid": 70}}', encoding='utf-8')
    page.locator('#scene-vtt-import').set_input_files(broken)
    expect(page.locator('#scene-status')).to_contain_text('Diese Kampfkarte hat kein brauchbares Raster', timeout=30000)
    assert len(scenes(page)) == before
    refused = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
    assert atlas_page.failures.console_errors.count(refused) == 1
    atlas_page.failures.console_errors.remove(refused)
