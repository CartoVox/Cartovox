"""The library's Caves starter: a cave of the chosen kind on five-foot squares (CS-3)."""
import shutil

import pytest
from clipped_text import format_rows, scan
from test_standalone_scene_flow import navigating

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


def test_the_caves_starter_lays_a_cave_of_the_chosen_kind(atlas_page, tmp_path):
    page = atlas_page.page
    shutil.rmtree(atlas_page.server.data_root / 'scenes', ignore_errors=True)
    with navigating(atlas_page):
        page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    card = page.locator('.scene-starter').filter(has=page.get_by_role('heading', name='Caves', exact=True))
    for width, height in ((1440, 900), (960, 640)):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_timeout(300)
        assert card.is_visible() and card.locator('svg.scene-starter-picture *').count() > 10
        # The canvas-shape picker above is measured as clipped on main too
        # (a 62px tile in a 32px row); this checks the starters.
        rows = [row for row in scan(page) if row['selector'] != '#scene-canvas']
        assert rows == [], format_rows(rows)
    card.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'caves-starter-960.png'))

    card.get_by_label('Kind of cave', exact=True).select_option('lava-tube')
    card.get_by_role('button', name='Generate a cave', exact=True).click()
    page.locator('#scene-title').get_by_text('Lava tube', exact=True).wait_for()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with this scene · version 2')")
    scene = page.evaluate("""() => {const p = window.CartoVoxSceneStudio.payload();
      return {objects: p.appearance.objects.length, rooms: p.appearance.objects.filter(o => o.id.startsWith('roomfloor-')).length,
        background: p.appearance.scene.background, columns: p.appearance.scene.columns, cell: p.appearance.scene.cell_size};}""")
    assert scene['objects'] > 20 and scene['rooms'] > 0, scene
    assert scene['background'] == '#2b2824' and scene['columns'] == 40 and scene['cell'] == 5, scene
    page.screenshot(path=str(tmp_path / 'caves-lava-tube.png'))
