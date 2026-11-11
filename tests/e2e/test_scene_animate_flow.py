"""An animated battle map films the scene's picture as a loop and downloads it."""
import json

import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_art_capacity_flow import open_scene
from test_map_objects import item

pytestmark = pytest.mark.e2e


def test_an_animated_battle_map_downloads_as_a_video(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    objects = [item(id='fire', kind='brazier', name='Brazier', x=40, y=40, size=2),
               item(id='wall', kind='path', points=[[-1, 0], [1, 0]], x=50, y=60, size=20, height=10)]
    recipe = tmp_path / 'hall.json'
    recipe.write_text(json.dumps(dict(format='atlas-cartography-recipe', version=1, name='Hall', settings=dict(
        base='full', layers=['scene', 'objects'], appearance=dict(objects=objects, scene=dict(
            space='local', canvas='wide', columns=20, cell_size=5, unit='ft'))))))
    page.locator('#render-import-recipe').set_input_files(recipe)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.', exact=False).wait_for()
    reveal(page, '#scene-vtt')
    page.locator('#scene-vtt').evaluate('el => el.open = true')
    page.locator('#scene-vtt-mist').check()
    with page.expect_download(timeout=90000) as event:
        page.locator('#scene-vtt-animate').click()
    name = event.value.suggested_filename
    assert name.endswith('.webm') or name.endswith('.mp4')
    output = tmp_path / name
    event.value.save_as(str(output))
    assert output.stat().st_size > 1000
    expect(page.locator('#scene-vtt-status')).to_contain_text('Animated battle map downloaded')
    expect(page.locator('#scene-vtt-animate')).to_be_enabled()
